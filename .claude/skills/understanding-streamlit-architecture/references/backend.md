# Backend architecture

Deep dive into Streamlit's Python backend.

## Execution hierarchy

```mermaid
flowchart TB
    Runtime["Runtime (singleton)"]
    SM[SessionManager]
    AS1[AppSession 1]
    AS2[AppSession 2]

    Runtime --> SM
    SM --> AS1
    SM --> AS2

    subgraph Session["Per Browser Tab"]
        SR[ScriptRunner]
        SS[SessionState]
        FMQ[ForwardMsgQueue]
        FS[FragmentStorage]
        PM[PagesManager]
    end

    AS1 --> SR
    AS1 --> SS
    AS1 --> FMQ
    AS1 --> FS
    AS1 --> PM
```

## Runtime (`lib/streamlit/runtime/runtime.py`)

Singleton managing the application lifecycle. Access via `Runtime.instance()`.

**Core responsibilities**:
- Runs the main asyncio event loop (`_loop_coroutine`) that flushes ForwardMsg queues to clients
- Manages subsystems: SessionManager, MediaFileManager, UploadedFileManager, ScriptCache, ComponentRegistry
- Coordinates thread-safe communication between script threads and the event loop via `asyncio.call_soon_threadsafe()`

**Message flush cycle**: Script threads enqueue ForwardMsgs and signal via `_enqueued_some_message()` callback → main loop wakes, iterates sessions, calls `flush_browser_queue()` → sends to clients via `SessionClient`

## AppSession (`lib/streamlit/runtime/app_session.py`)

Represents a single browser tab or agent API session.

**Lifecycle (browser)**:
1. WebSocket connects -> `Runtime.connect_session()`
2. Creates `AppSession` (ScriptRunner starts when the first `rerun_script` BackMsg arrives)
3. Widget interaction -> `handle_backmsg()` -> `request_rerun()`
4. Script produces ForwardMsgs -> queued -> flushed to browser
5. WebSocket disconnects -> script run stopped, session stored for reconnect and shut down if the browser doesn't return in time (see [Session reconnection](#session-reconnection))

An agent API session uses the same `AppSession`. Its client buffers messages instead of sending them, and `POST /_stcore/agent/interact` calls `request_rerun()` directly and waits for the settle signal below. The rerun's client state carries the request's widget states, which `runtime/agent/widget_writes.py` checks first: what a request may address and each value's JSON type come from the session's last snapshot, and each encoded value then passes the boundary check a browser value passes (see SessionState below). When every widget the request sets is in one fragment, it reruns only that fragment, as the browser would. The session's copies of its table and chart data live in media storage beside its images, so they are released the same way: at the end of a full run that no longer renders them, and on shutdown.

**File watchers**: Monitors script, config.toml, secrets.toml, pages/ for changes. For callable entrypoints (`st.App(main)`), `AppSession` registers only the config.toml and secrets.toml listeners. It skips `LocalSourcesWatcher` because the session holds the callable for the process lifetime, so reloading its module on edit would rerun the stale function. It also disables `allow_run_on_save` in session config and legacy `pages/` detection on `PagesManager`.

**Script event loop**: Owns one non-running asyncio loop for the script thread, reused across `ScriptRunner` instances and closed on session shutdown. On Emscripten (Pyodide), it reuses the host's running loop instead and never closes it.

**Settle signal**: `is_settled` is true when no `ScriptRunner` exists or is queued and every message of the last run chain has been sent to the client. A run chain is one `ScriptRunner`'s work: callback reruns, `st.rerun()`, `st.switch_page`, and queued fragment runs. Only sessions that call `track_settling()` (agent sessions) keep it.

- Creating a runner clears the signal.
- The runner's `SHUTDOWN` marks a settle as pending and requests a flush cycle. After sending a session's flushed batch, the Runtime loop calls `on_flushed_messages_sent()`, which settles the session once its queue is empty.
- `await wait_until_settled()` has no timeout of its own, so callers wrap it in `asyncio.timeout`.

## Session bootstrap ordering

Initial session creation and first script run are intentionally decoupled:

1. Backend WebSocket handler accepts connection and calls `Runtime.connect_session()`
2. Runtime/SessionManager creates (or reconnects) `AppSession`
3. Frontend transitions to `CONNECTED` and immediately sends `BackMsg.rerun_script` via `WidgetStateManager.sendUpdateWidgetsMessage()`
4. `AppSession.request_rerun()` creates/starts `ScriptRunner` for the first script execution

This ordering explains why `connect_session()` alone does not start user code execution.

## ScriptRunner (`lib/streamlit/runtime/scriptrunner/script_runner.py`)

Executes user scripts in isolated thread.

**Execution flow**:
1. Compile script to bytecode (cached via ScriptCache)
2. Create fake `__main__` module
3. Attach `ScriptRunContext` to thread
4. Execute with `exec()` in modified sys.path
5. Process widget callbacks before execution
6. Handle fragments for partial reruns

For `st.App(callable)` entrypoints (`script_entrypoint` on `ScriptData` / `ScriptRunner`), full runs skip compiling the script, creating the fake `__main__` module, and `modified_sys_path`, invoking the callable directly via `_invoke_script_entrypoint` (rejecting awaitable/generator return values). Fragment reruns still invoke only the fragment without re-entering the top-level callable.

**Script events**:
- `SCRIPT_STARTED`
- `SCRIPT_STOPPED_WITH_SUCCESS`
- `SCRIPT_STOPPED_WITH_COMPILE_ERROR`
- `SCRIPT_STOPPED_FOR_RERUN` (st.rerun() called)
- `FRAGMENT_STOPPED_WITH_SUCCESS`
- `SCRIPT_STOPPED_IN_CALLBACKS` (a `StopException`, such as `st.stop()` in a widget callback, ended the run before its body; sent as `FINISHED_IN_CALLBACKS`, which keeps the existing elements)
- `SHUTDOWN` (the ScriptRunner is exiting)

**Finish handling**: The browser (`handleScriptFinished` in `frontend/app/src/App.tsx`) and the agent session client (`AgentSessionClient` in `runtime/agent/interaction.py`) decide from the `script_finished` status which elements from earlier runs to drop. AppTest's `LocalScriptRunner` makes that choice from the events it records. A new finish event or status needs handling in all three.

**Interrupt points**: Most `st.*` commands check for stop/rerun requests and raise `RerunException` or `StopException`.

## ScriptRunContext (`lib/streamlit/runtime/scriptrunner_utils/script_run_context.py`)

Thread-local context during script execution.

**Key fields**:
- `session_id`: Unique session identifier
- `session_state`: SafeSessionState wrapper
- `query_string`: URL query parameters
- `page_script_hash`: Current page identifier
- `widget_ids_this_run`: Widgets seen in current run
- `cursors`: Delta path cursors for element positioning
- `fragment_storage`: Storage for @st.fragment functions

**Access**: `get_script_run_ctx()` from any code during script execution.

## DeltaGenerator (`lib/streamlit/delta_generator.py`)

The `st` object users interact with.

**Mixin pattern**: Composes many mixins (one per element category) for all `st.*` API methods. See `lib/streamlit/delta_generator.py` for the full list.

**Cursor system**:
- `RunningCursor`: Moves forward as elements added
- `LockedCursor`: Fixed position for updating elements
- Delta path: `[0, 2, 3]` uniquely identifies element position

**Block delta paths**: `_block()` does not always write to the position that the parent cursor points to.

- It can redirect the write into one or more outside-container wrapper blocks, so the new block lands deeper in the tree (see the fragment system section below).
- Blocks that re-send their own proto later, such as `st.status` and `st.dialog`, must read `DeltaGenerator._block_delta_path` after `_block()` returns. Do not read `delta_path` from the parent cursor.
- A stored path that points at a wrapper instead of the block makes the update overwrite the wrapper and blank the app.

**Element creation**:
```
st.button("Click")
  -> ButtonMixin.button()
  -> _enqueue("button", ButtonProto(...), agent_props=...)
  -> ForwardMsg with delta path; agent_props on metadata when set
  -> ScriptRunContext.enqueue()
```

`agent_props` is JSON describing the command that emitted the delta: the public command name, its parameters, and a widget's value schema. Only a session the agent API created attaches it (`agent_spec.is_recording()`); a browser session passes `None`. See [communication.md](communication.md#agent-command-descriptions).

## SessionState (`lib/streamlit/runtime/state/session_state.py`)

Dictionary-like object for state persistence.

**Contents**:
- Widget values (automatic via `register_widget()`)
- User variables (`st.session_state.my_var = 123`)
- Query params integration (`st.query_params`)

**Widget registration**:
```python
register_widget(
    element_id,
    on_change_handler=callback,
    deserializer=serde.deserialize,
    serializer=serde.serialize,
    value_type="trigger_value",  # Maps to WidgetState proto field
)
```

**Lifecycle hooks**:
- `on_script_will_rerun()`: Store the widget states a client sent, check them (see the boundary check below), and run the callbacks of the accepted changes
- `on_script_finished()`: Reset trigger widgets. Drop stale widgets not seen this run, except on `SCRIPT_STOPPED_FOR_RERUN`: `st.rerun()` can interrupt before later widgets register, so stale cleanup is deferred until the next completed run.

**Client value boundary check** (`runtime/state/widget_checks.py`): `on_script_will_rerun()` checks the last `WidgetState` a client sent for each widget ID with registered metadata before any callback runs, against the metadata of the run that rendered the widget. A refused value is dropped and logged without the value.

- **Check order.** `check_client_value` applies these in order and reports the first violation without acting on it:
  1. The wire field is one the widget accepts (`wrong_type`). That is the registered `value_type`, apart from Components v1, which also accepts bytes and Arrow.
  2. The deserializer can read it (`unreadable`).
  3. An unchanged value passes.
  4. The widget is not `disabled` (`disabled`), judged by its latest registration, even if the client still shows an older run, so a widget that disables itself in its own callback keeps the change, and a self-disabling button returns `True`. A `st.dialog` with `dismissible=False` registers its dismiss trigger as disabled.
  5. The widget's own `WidgetMetadata.validator`, usually the serde's `validate` method. Components v1 uses one to read a changed Arrow table, which its deserializer leaves as a proto.
- **What validators check.**
  - Option widgets check membership, `max_selections`, and repeats with `widget_checks.one_of` / `items_of`. A label several options share (`ambiguous_option`) is accepted for a browser and refused by the agent API. `st.pills` and `st.segmented_control` compare the label the browser sends (`_sent_label` in `button_group.py`).
  - Numbers, dates, ranges, colors, and text check bounds, whole numbers, item counts and order, the exact layout the browser sends, and `max_chars`, which counts characters as `len()` does on every client. Shared checks such as `within`, `item_count`, `ordered`, and `text_length` are in `widget_checks`; a rule one widget family needs stays with it, such as the date layouts in `time_widgets.py`. An `st.chat_input` message needs text unless it carries a file or audio.
  - A deserializer converts, as `int()` does, but never replaces a refused value with the default. It passes a label that names no option through, so it never reads as the stored value and the validator refuses it. The exceptions: keyed `st.pills` and `st.segmented_control` recover a stale label from their held selection, and `st.menu_button` reads an unknown label as no click.
  - Because nothing falls back, a keyed widget whose parameters change without changing its ID can hold a value its validator now refuses, such as a range after `value` switched to one number. Widgets with such parameters call `reset_refused_held_value` (`runtime/state/widgets.py`) after registering, which resets that value to the default unless app code assigned it in this run.
  - Every client is held to a float `st.slider`'s bounds as written. React Aria rounds a thumb to the step's precision, which can land just past a bound (`min_value=0.123`, `step=0.1` gives `0.12`) or reverse a range, so the frontend's `Slider` clamps each value to the bounds and orders a range before it commits.
- **Refusals.** The widget keeps its previous value and no callback runs. Its next registration sets `value_changed`, so a widget that can receive a value from the server shows the server's value in the browser. `_call_callbacks()` runs single callbacks for the changed IDs from the check, in the order each ID first appears in the message. Components v2 per-key callbacks diff every stored value after those, so a state a single callback set through `st.session_state` still runs its key's callback. Replay capture leaves refused triggers out.
- **Logging and the parity gate.** Protocol errors are logged at warning level once per widget per session, and race kinds (`disabled`, `not_an_option`, `too_many_items`, `out_of_range`, `unavailable`) at debug level. Under `global.e2eTest` every refusal is logged at warning level, and the e2e conftest fails the test (the browser parity gate); a test that provokes one on purpose carries `@pytest.mark.allow_refused_widget_values`.
- **Reconnects.** A value or trigger for a widget this session never registered (a browser's map resent to a new session, with the trigger of its first interaction) is not checked before callbacks. It is checked when the widget registers, against that run's metadata. An accepted trigger is returned without its callback, and an entry whose widget never registers is dropped at the end of the run without a log line.
- **URL seeding.** A disabled bound widget ignores its URL parameter, and the server removes or rewrites the parameter, again if the widget then resets its value (`reset_state_value`), such as when its options drop it. An enabled one checks a seeded URL value with its validator. The widget's own `url_repairer`, the serde's `repair`, can fix a refused value (an unknown `st.select_slider` label falls back to that end's default, a reversed `st.slider` range is sorted, and text past `max_chars` is cut); otherwise the parameter is cleared, as for a reversed `st.date_input` range.
- **URL writes.** When the server writes a bound widget's parameter, such as for a value set through `st.session_state` or a corrected URL value, the widget's `url_formatter`, the serde's `format_for_url`, writes it the way the frontend does (a date, time, or datetime `st.slider` writes ISO strings, not microseconds). Without one, the server writes the serialized value as text.
- **Other sources.** Programmatic `st.session_state` assignments are trusted and still honored, apart from text past `max_chars`, which `st.text_input` and `st.text_area` cut when they register, as they cut a default, and `st.chat_input` cuts before pushing it to the browser. The agent API runs the same check on its encoded writes (`runtime/agent/widget_writes.py`), comparing wire values.

## Caching (`lib/streamlit/runtime/caching/`)

**@st.cache_data** (`cache_data_api.py`):
- Pickle-based caching for data (DataFrames, lists)
- In-memory + optional disk persistence
- TTL support, max entries limit

**@st.cache_resource** (`cache_resource_api.py`):
- Stores singleton resources (DB connections, ML models)
- No serialization (stores objects directly)
- Cleanup hooks on cache clear

Cached calls report to telemetry through a `CacheCallTimer`, so changes to how `CachedFunc` looks up or computes values must keep its hooks. See [telemetry.md](telemetry.md#cache-totals).

Replay of a cached element or block message copies its stored `agent_props` only when the replaying session is recording. The stored value is the description from the session that filled the entry. Media recorded with an element is registered again on replay. A replayed description whose `data` has a `url` registers its Arrow copy again from the element's payload, under the replayed element's delta path; the entry stores no copy of its own.

## Web server (`lib/streamlit/web/server/`)

**Key endpoints**:
- `/_stcore/stream`: WebSocket for bidirectional messages
- `/_stcore/health`: Health check
- `/_stcore/upload_file/<session>/<file>`: File uploads
- `/media/*`: Media files (images, videos)
- `/component/*`: Custom component v1 resources
- `/_stcore/bidi-components/*`: v2 bidi component resources
- `/_stcore/agent/interact`: Agent API (POST only; off unless `server.enableAgentApi` is set)
- `/_stcore/agent/openapi.json`: The agent API's OpenAPI document (GET; always served, and with the API off it only reports that the API is disabled, via `info.x-streamlit-agent-api`)
- `/_stcore/agent/mcp`: The agent API as a remote MCP server (POST only, JSON-RPC; same switch and checks as the interact route, but answers 400 rather than 403 while the API is off)

**WebSocket handler** (`starlette/starlette_websocket.py`):
```
Browser connects -> Runtime.connect_session()
                 -> Create AppSession
                 -> Browser sends first rerun request
                 -> Start ScriptRunner
                 -> Messages flow bidirectionally
                 -> Browser disconnects -> Runtime.disconnect_session()
```

When the browser or network closes the connection with a code other than 1001 (page left) or 1012 (server restart) while a script run is in progress, the handler logs a warning, because `disconnect_session()` stops that run.

**Agent sessions** (`runtime/agent/interaction.py`, `starlette/starlette_agent_routes.py`): `POST /_stcore/agent/interact` drives the app without a browser. An agent session is an ordinary `AppSession` whose `AgentSessionClient` buffers ForwardMsgs instead of sending them. Each request becomes a `request_rerun()` call, made directly rather than through `handle_backmsg()` so a failure to start the run surfaces as `internal_error`; the route then waits for `wait_until_settled()` up to `server.agentWaitTimeout` and builds the snapshot JSON off the event loop. A run past the timeout answers 202 `wait_timed_out` and keeps going, so a retry with only `session_id` collects it. `AgentSessionRegistry` hands out opaque `s_<hex>` handles, allows one interaction in flight per session, caps sessions at `server.agentMaxSessions`, and reclaims them after `server.agentSessionTTL` idle. The route applies the WebSocket's Host allow-list and trusted identity headers, refuses any `Origin` not in `server.corsAllowedOrigins`, and never reads cookies. `GET /_stcore/agent/openapi.json` serves the OpenAPI document `runtime/agent/protocol.py` builds from the error catalog and the request validator; with the API off, it only reports that.

`POST /_stcore/agent/mcp` (`runtime/agent/mcp.py`) serves the same protocol over MCP's Streamable HTTP transport, with no MCP session. Its `interact` tool runs the interact route's code path and returns that route's response body as the tool result's text. Its `get_data` tool reads stored media files (table pages as JSON rows) through `MediaFileManager.read_file` after the registry's identity check, and does not take the in-flight lock. `protocol.py` holds both tool descriptions and the inlined input schema. While `browser.gatherUsageStats` is on, `runtime/agent/usage.py` counts each `interact()` call on the counter of the route it came from, HTTP or MCP, each session created, and, with the API off, each POST to either route that passes the Host, Origin, and content-type checks. The next page profile a browser session reports carries the counts. Every response from any of the three routes carries `Link: <openapi.json>; rel="service-desc"`, and the app's `index.html` links the document too.

## Key abstractions

| Interface | Purpose | Default Implementation |
|-----------|---------|------------------------|
| SessionManager | Session lifecycle | WebsocketSessionManager |
| SessionStorage | Session persistence | MemorySessionStorage |
| UploadedFileManager | File uploads | MemoryUploadedFileManager |
| MediaFileStorage | Media files | MemoryMediaFileStorage |
| CacheStorageManager | Cache backend | LocalDiskCacheStorageManager |

`MemoryUploadedFileManager` keeps uploads in memory. Its `get_file_path`, which backs `UploadedFile.path`, also writes a copy of an upload into a private directory under a temporary root on first read. `remove_file`, a re-upload under the same file ID in `add_file`, and `remove_session_files` (called from `AppSession.shutdown()`) delete the copy, and an `atexit` handler removes the root at interpreter exit. `UploadedFile.path` raises unless the runtime's manager is a `MemoryUploadedFileManager`, so host-provided managers don't support it.

## Fragment system (`@st.fragment`)

Fragments enable partial reruns of specific UI sections without re-executing the entire script.

**Key files**:
- `lib/streamlit/runtime/fragment.py`: Fragment decorator and execution logic
- `lib/streamlit/runtime/scriptrunner/script_runner.py`: Fragment-aware execution

**How fragments work**:

```mermaid
sequenceDiagram
    participant User
    participant Widget as Widget in Fragment
    participant WSM as WidgetStateManager
    participant Session as AppSession
    participant Runner as ScriptRunner
    participant Fragment as @st.fragment function

    User->>Widget: Interaction
    Widget->>WSM: setXxxValue(element, value, { fragmentId })
    WSM->>Session: BackMsg with fragment_id
    Session->>Runner: request_rerun(fragment_id)
    Note over Runner: Only executes the fragment function
    Runner->>Fragment: Execute fragment code
    Note over Fragment: Only this section re-renders
    Fragment-->>User: Updated UI (fragment only)
```

**Fragment storage** (`FragmentStorage`):
- Each `AppSession` has a `FragmentStorage` instance
- Stores registered fragment functions by `fragment_id`
- Preserves fragment state across partial reruns

**Fragment identification**:
- Each fragment gets a unique `fragment_id` (hash of function identity + delta-path context)
- Frontend tracks `fragmentIdsThisRun` to know which fragments are active
- Delta messages include `fragment_id` for proper tree updates
- `@st.fragment(key=...)` also indexes that `fragment_id` under the user-facing name in `FragmentStorage` (`"app"` and `"fragment"` are reserved and cannot be used as keys)

**Keyed / event-scoped reruns**:
- `st.rerun("<key>")` or `st.rerun(["k1", "k2"])` from a widget callback (`on_click` / `on_change`) resolves those names to fragment ids and reruns only those fragments, replacing the interaction's default rerun.
- This form is only valid from a callback. Calling it from the main script body or a fragment body raises `StreamlitAPIException`.
- When the interaction's default rerun is app-wide (the widget lives in the main script, not inside a fragment), a sibling callback that returns normally or calls `st.rerun()` escalates the result to a full-app rerun. Interactions originating inside a fragment keep the targeted scope unless a sibling explicitly calls plain `st.rerun()`; a pending `st.switch_page()` is exempt.
- A full-app run prunes `FragmentStorage` down to the fragments that actually executed during it, so a fragment skipped by a `False` conditional loses its key.

**Staleness with fragments**:
- Elements track both `scriptRunId` and `fragmentId`
- During fragment reruns, stale cleanup uses `scriptRunId` + `fragmentIdsThisRun` to prune affected subtrees while preserving unrelated nodes
- Main script elements are preserved during fragment-only reruns

**Outside-container writes**:
- A fragment can write into a container that the script declares outside the fragment body.
- The first such write creates a layout-transparent wrapper block inside that container. See `_needs_outside_wrapper()` and `_get_or_create_outside_wrapper()` in `lib/streamlit/delta_generator.py`.
- The wrapper isolates the writes of one fragment, so repeated fragment reruns overwrite in place instead of appending past the end of the outside container.
- `FragmentStorage` caches each wrapper as an `OutsideContainerWrapper` (`lib/streamlit/runtime/outside_container_wrapper.py`), keyed by fragment and container.
- Before a fragment reruns, the runtime evicts the wrappers whose outside containers this fragment rebuilds, then re-emits and resets the wrappers that survive (`_reset_outside_wrappers()` in `lib/streamlit/runtime/fragment.py`). A full script run clears all wrappers.
- Each wrapper adds a level to the delta path. Code that stores a delta path for a later update must use the path that the write actually reached. See `_block_delta_path` in the `DeltaGenerator` section above.

**Script events for fragments**:
- `FRAGMENT_STOPPED_WITH_SUCCESS`: Fragment completed successfully
- Interrupted fragment runs can still emit `SCRIPT_STOPPED_FOR_RERUN`

## Session reconnection

Sessions can survive temporary disconnections via `SessionStorage`.

**Disconnect vs close**:
- **Disconnect**: WebSocket closes but session preserved in storage (default 2 min TTL)
- **Close**: Session explicitly terminated and cleaned up

**Reconnection flow**:

```mermaid
sequenceDiagram
    participant Browser
    participant WS as WebSocket
    participant SM as SessionManager
    participant Storage as SessionStorage
    participant Session as AppSession

    Note over Browser,Session: Initial connection
    Browser->>WS: Connect
    WS->>SM: connect_session()
    SM->>Session: Create new AppSession
    Session-->>Browser: Session established

    Note over Browser,Session: Temporary disconnect
    Browser->>WS: Disconnect (network issue)
    WS->>SM: disconnect_session()
    SM->>Storage: Mark session inactive
    Note over Storage: Session preserved (TTL: 2 min default)

    Note over Browser,Session: Reconnection
    Browser->>WS: Reconnect with session token
    WS->>SM: connect_session(existing_session_id)
    SM->>Storage: get(existing_session_id)
    Storage-->>SM: Return existing AppSession
    SM-->>Browser: Session restored (state intact)

    Note over Browser,Session: TTL expiration
    Note over Storage: After 2 min without reconnect
    Storage->>Session: shutdown()
    Note over Browser,Session: A later connect creates a new AppSession
```

**Reconnecting to a still-active session**:

An unclean WebSocket close can leave a session still marked active when a new
connection arrives reusing the same `existing_session_id` (before the previous
connection's cleanup runs). In this case `WebsocketSessionManager.connect_session()`
disconnects the stale active session first (moving it to storage) and then
reconnects the new client to it, preserving state instead of creating a brand-new
session and discarding the previous state.

To keep the old and new connections from interfering during this handoff,
`Runtime.disconnect_session()`, `Runtime.handle_backmsg()`, and
`Runtime.handle_backmsg_deserialization_exception()` accept an optional `client`.
When provided, the call is a no-op if the session's current client is no longer
that client, so the old connection's late cleanup or in-flight BackMsgs cannot
disrupt the newly reconnected client.

**Key components**:
- `WebsocketSessionManager` (`lib/streamlit/runtime/websocket_session_manager.py`): Manages session lifecycle
- `MemorySessionStorage` (`lib/streamlit/runtime/memory_session_storage.py`): Default in-memory storage with TTL
- `SessionStorage` interface: Allows custom storage backends

**What's preserved on reconnect**:
- `SessionState` (all user variables and widget values)
- `FragmentStorage` (registered fragments)
- Uploaded files (via `UploadedFileManager`)
- Media files (via `MediaFileManager`)
- Session-scoped caches (`st.cache_data` / `st.cache_resource` with `scope="session"`)

**What's NOT preserved**:
- WebSocket connection state
- Transport-level delivery guarantees during the disconnect window
- Script execution state: `disconnect_session()` asks a run in progress to stop. After reconnecting, the browser reruns the script from the beginning, without any trigger value (such as a button click) that started the run

**Configuration**:
- TTL is set by `server.disconnectedSessionTTL` (default 120 seconds), which the server passes to `MemorySessionStorage`
- `MemorySessionStorage` wraps `TTLCleanupCache` (`runtime/caching/ttl_cleanup_cache.py`), a `TTLCache` subclass whose release hook collects each session the cache drops on its own. `TTLCache` reads skip expired entries without removing them, so the storage schedules an event-loop `call_later` timer for the earliest expiration, and `MemorySessionStorage.get()` removes expired sessions when a lookup misses. `MemorySessionStorage` calls `AppSession.shutdown()` on each session it drops, on TTL expiry or least-recently-used eviction once it holds 128 sessions. The shutdown releases the session's uploaded files, media references, and session-scoped caches.
- Custom `SessionStorage` implementations can use alternative storage strategies

## Media file management (`lib/streamlit/runtime/media_file_manager.py`)

Media files (images, audio, video, and an agent session's Arrow data copies from `elements/lib/agent_data.py`) are managed separately from the protobuf element tree.

**Flow**:
1. `st.image(data)` -> `MediaFileManager.add()` registers file with unique ID
2. File stored in `MediaFileStorage` (default: in-memory)
3. Element proto contains URL: `/media/<file_id>.<ext>`
4. Frontend fetches media via HTTP GET (not WebSocket)
5. Garbage collection removes unused files after script runs

**Key concepts**:
- **Coordinates**: Each file tracks its location in the app (delta path) to handle replacements (e.g., animation frames)
- **Session tracking**: Files are associated with sessions; removed when no sessions reference them
- **Session refs**: A full run moves the session's file references aside when it starts (`hold_session_refs`), keyed by its script runner, so a replaced runner that is still finishing releases only its own hold. Held references still count as in use, so another session's cleanup can't delete files the page shows while the run's callbacks run. Before the run's orphan cleanup, `release_held_refs` drops them, or puts them back when the run stopped in its widget callbacks, because the page keeps showing those elements. `remove_orphaned_files` deletes unreferenced files after any run whose body ran or that stopped in its callbacks (once held refs are restored). `DataframeSourceManager` follows the same lifecycle for lazy `st.dataframe` sources, except that a fragment run holds only the sources of its fragments.
- **Deferred callables**: `st.download_button` with callable data uses `DeferredCallableEntry` for lazy evaluation
- **Reads**: `read_file` returns a stored file for the agent API's MCP `get_data` tool. Only the built-in `MemoryMediaFileStorage` supports it (`can_read_files`); `MediaFileStorage` has no read method, so a host-provided storage serves its files itself

**Multi-server considerations**:
- Media requests may hit different servers than the WebSocket connection
- Solutions: session affinity (sticky sessions) or base64-encode media into element protos

## Custom components (`lib/streamlit/components/`)

Custom components extend Streamlit with custom frontend UI. v1 components run inside isolated iframes (`postMessage`), while v2 components mount directly in the DOM, inside a Shadow DOM root by default (`isolate_styles=True`) for style isolation only.

**Two API versions**:
- **v1 (legacy)** (`lib/streamlit/components/v1/`): Original `declare_component()` API, assets served via `/component/*`
- **v2 (current)** (`lib/streamlit/components/v2/`): Bidirectional components with improved state management, assets via `/_stcore/bidi-components/*`

**Communication flow (v1)**:
```mermaid
sequenceDiagram
    participant Script as User Script
    participant ST as Streamlit Backend
    participant WS as WebSocket
    participant FE as Frontend
    participant IFrame as Component IFrame

    Script->>ST: component_instance(args)
    ST->>WS: ForwardMsg with ComponentInstance proto
    WS->>FE: Render iframe
    FE->>IFrame: postMessage(args)
    Note over IFrame: Component renders with args
    IFrame->>FE: Streamlit.setComponentValue(data)
    FE->>WS: BackMsg with component value
    WS->>ST: Update widget state
    ST->>Script: Trigger rerun, return new value
```

**Key files**:
- `lib/streamlit/components/v1/custom_component.py`: v1 component registration
- `lib/streamlit/components/v2/bidi_component/`: v2 bidirectional implementation
- `frontend/component-lib/`: NPM package for v1 components (`streamlit-component-lib`)
- `frontend/component-v2-lib/`: NPM package for v2 components (`@streamlit/component-v2-lib`)
