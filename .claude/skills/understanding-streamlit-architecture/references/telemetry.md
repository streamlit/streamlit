# Telemetry

What Streamlit records about running apps, how it reaches its destination, and the rules for adding to it.

There are two channels:

| Channel | Who receives it | Scope | Off switch |
|---|---|---|---|
| **Usage stats**: the `pageProfile` metrics event and a few page-load and UI events | Streamlit, from the browser (or the host page, see below) | One `pageProfile` event per script run | `browser.gatherUsageStats = false` stops the server from building page profiles and the browser from sending anything. A host `metricsUrl` of `"off"` only stops the browser from sending. |
| **Server metrics** at `/_stcore/metrics` | Whoever scrapes the endpoint, usually the hosting platform. Streamlit never sends it anywhere. | Per server process: cumulative counters and current gauges | None. Counters are always kept, but nothing leaves the server unless something scrapes the endpoint. |

## Usage stats

### Page profile

At the end of every script run, full or fragment-only, `script_runner.py` calls `create_page_profile_message` (`lib/streamlit/runtime/metrics_util.py`) and enqueues a `PageProfile` ForwardMsg (`proto/streamlit/proto/PageProfile.proto`). This happens only when `ctx.gather_usage_stats` is set, which comes from `browser.gatherUsageStats`. Runs cut short by `st.stop()` still send one. Runs that fail to compile don't. A run cut short by a rerun request, from `st.rerun()` or a user interaction, also enqueues one, but the next run clears the forward message queue when it starts (`AppSession._clear_queue`), which doesn't keep `page_profile` messages. So that profile usually never reaches the browser.

The proto field comments are the source of truth for each field's meaning. The fields by group:

| Group | Fields | What they hold |
|---|---|---|
| Commands | `commands` | Tracked `st.*` commands in call order: name, arguments (keyword, type name, position, and `len:<n>` or `val:<bool>` metadata) and time. See [Command tracking](#command-tracking). |
| Run timing | `exec_time`, `prep_time` | Microseconds. See [Run timing](#run-timing). |
| Run type | `is_fragment_run` | Whether the run was fragment-only. |
| | `fragment_rerun` | In a fragment-only run, the fragment ID of each fragment that ran. Unset for full runs. See [Fragment reruns](#fragment-reruns). |
| Cache | `cache_usage` | For `st.cache_data` and `st.cache_resource` separately: hits, misses, stale hits, compute, wait, and overhead time, the longest miss's compute time, and how many misses had expired or been evicted, with their compute time. Also the run's total cache time across both. See [Cache totals](#cache-totals) and [Cache miss reasons](#cache-miss-reasons). |
| Parallel fragments | `parallel_fragment_usage` | Each `parallel=True` fragment run's fragment ID and its start, wall-clock, CPU, command, cache, and query times, including that run's longest query, and how long the script thread waited. Also the main script's longest cache miss and query. Unset when none ran. See [Parallel fragments](#parallel-fragments). |
| CPU time | `script_cpu_time`, `command_cpu_time`, `parallel_fragment_cpu_time`, `process_cpu_time` | Microseconds of CPU time of the script thread, listed commands, parallel fragment runs and the whole process. `optional`, so 0 is still sent. See [CPU time](#cpu-time). |
| Queries | `query_usage` | The run's query count across the Snowflake connector, SQLAlchemy, and Snowpark; their time, including time inside listed commands and cached functions; and the longest timed query. Unset when no query was recorded. See [Query totals](#query-totals). |
| | `snowflake_queries` | The run's first 50 Snowflake query IDs, each with where it ran and its hashed app source locations. Present in the `PageProfile` sent to each browser, and forwarded only to a host that receives metrics by `postMessage`. See [Snowflake queries](#snowflake-queries). |
| Data size | `arrow_bytes` | Bytes of the Arrow data the run serialized for dataframes, data editors, tables, Arrow-backed charts and custom component dataframe arguments. `optional`, so 0 is still sent. See [Data size](#data-size). |
| Server process | `server_uptime_seconds` | Seconds since the runtime started, read at the start of the run. `optional`, so 0 is still sent. |
| | `agent_api_usage` | Agent API counts since the process started. Unset while every count is zero. |
| Errors | `uncaught_exception` | The exception type name, with a suffix only from fixed categories (see `format_uncaught_exception`). |
| Configuration | `config` | Names of config options set explicitly, never their values. `<name>:default` when set to the default value. |
| Dependencies | `attributions` | Modules from `_ATTRIBUTIONS_TO_CHECK` that are imported in the process. |
| Environment | `os`, `timezone`, `headless`, `server_mode`, `installed_skills`, `installed_agents` | Where and how the app runs, and which agent harnesses and Streamlit skills are installed. |

### The `pageProfile` event

`handlePageProfileMsg` in `frontend/app/src/App.tsx` spreads `PageProfile.toObject()` into a `pageProfile` event and adds browser-side values: `numPages`, `pageScriptHash`, `activeTheme`, `browserInfo`, `totalLoadTime`, `receivedMessages`, `isEmbed`, `embedOptions`, `isOembed` and `pageUrlLength`. `totalLoadTime` is in microseconds, from handling the run's `NewSession` message to handling its `PageProfile` message. `receivedMessages` covers the same messages (see [Data size](#data-size)). `isEmbed` is true when the app runs inside an iframe (`isInChildFrame()`), whether or not `?embed=true` is set. `embedOptions` (the recognized `?embed_options=` values) is read from the URL on each event, and `isOembed` (`?utm_medium=oembed`) is read once when the app loads. `pageUrlLength` is the length of the full browser URL, including the query string and fragment that the page context fields drop, so it shows how close apps get to browsers' URL length limits.

`MetricsManager.buildEventProto` (`frontend/app/src/MetricsManager.ts`) adds fields that every event carries, including:

- **IDs**: the anonymous ID cookie, machine IDs, `reportHash` (a hash of the installation ID and main script path), `appId` and `sessionId`.
- **Versions and environment**: `source` (`"browser"`), the Streamlit and Python versions, the server OS, `isHello`, `hasDisplay`, `isWebdriver` and `dev`.
- **Host metadata**, when the host provides it: `hostedAt`, `owner`, `repo`, `branch`, `mainModule` and `creatorId`.
- **Page context**: URL, title, path, referrer, locale and user agent. `MetricsManager` always drops the query string and fragment from the URL and referrer, because they can carry tokens or user IDs, and caps both at `MAX_CONTEXT_URL_LENGTH` and the title at `MAX_CONTEXT_TITLE_LENGTH`.

The event schema is `proto/streamlit/proto/MetricsEvent.proto`. Each page profile field is mirrored there under the same name ("Same as PageProfile.x"), because the event is built by spreading the page profile.

Other usage events are `viewReport` (once per page load), `updateReport` (each `NewSession`) and `menuClick` (with `label` and an optional `surface`).

### Delivery

`MetricsManager.initialize` sends events only if `gatherUsageStats` (from the `NewSession` config) is true and the host's `metricsUrl` isn't `"off"`. Events enqueued before then are held until initialization. The host config's `metricsUrl` selects the destination:

- **Unset or `""`**: the HTTPS destinations listed in the JSON file at `DEFAULT_METRICS_CONFIG`, cached in `localStorage`.
- **`"postMessage"`**: each event goes to the host window as a `METRICS_EVENT` message.
- **An HTTPS URL**: that URL instead of the defaults. A non-HTTPS URL is rejected, which turns sending off.

`buildEventProto` drops `snowflakeQueries` from the `pageProfile` event unless `metricsUrl` is `"postMessage"`, so query IDs are forwarded only to the host window, never to an HTTP destination. The server still sends them to every browser viewing the app, in the `PageProfile` message, because it doesn't know where the browser sends metrics.

Dev builds of the frontend (`IS_DEV_ENV`) log events to the console instead of sending them. `make debug` passes `--browser.gatherUsageStats=false`, so it produces no page profiles. To check new fields end to end, run the app with `uv run streamlit run` and inspect the `page_profile` ForwardMsg or the event. A source checkout runs in development mode, which rejects `--server.port`, so also pass `--global.developmentMode=false` to choose a port.

## Run timing

All server times are wall-clock times in microseconds, except the CPU times (see [CPU time](#cpu-time)). `exec_time` and `prep_time` are measured on the script thread, and each command's time on the thread that called it:

- **`exec_time`** runs from the start of the run until the page profile is built. That includes widget callbacks, the script or fragments, and joining parallel fragment workers.
- **`prep_time`** is the part of `exec_time` before the script starts: resolving the page, cleaning up widget state and compiling the script. Callbacks run after it.
- **Command times** are the `time` of each entry in `commands`.
- **User code time** isn't sent. Analysis derives it from `exec_time - prep_time`, minus listed command time and cache time (`cache_usage.time`). When parallel fragments ran, also subtract `parallel_fragment_usage.wait_time`, and subtract the fragments' command and cache times from the top-level totals to get the main script's share. See [Cache totals](#cache-totals) and [Parallel fragments](#parallel-fragments). It's approximate:
  - Command times from parallel fragment workers and other attached threads are summed, so they can exceed the wall-clock time they overlap. `parallel_fragment_usage` reports the parallel fragments' share, so it can be subtracted. See [Parallel fragments](#parallel-fragments).
  - Commands past the tracking limits aren't listed, and a command that raises anything other than a rerun request is listed with time 0. Both stay inside `exec_time` and aren't subtracted, so their time counts as user code.
  - Work that happens inside a command counts as command time, for example a lazy Snowpark DataFrame passed to `st.dataframe` runs its query inside the command, and `st.write_stream` consumes its generator.
  - Cached function calls count as user code, except the cache write, which is tracked as a command (`_cache_data_object` or `_cache_resource_object`). Their times are reported separately in `cache_usage` and leave out listed command time, so subtracting them as well leaves the time spent outside the cache. Like command times, cache times from threads that ran at the same time are added together, so they can exceed wall-clock time. See [Cache totals](#cache-totals).
  - Queries count as user code too: `st.connection` times only creating or fetching the connection. Recorded query times are reported separately in `query_usage`, which says how much of each time is already inside listed command time or cache time. See [Query totals](#query-totals).

`totalLoadTime` is an optimistic lower bound on what the user waits for. It leaves out loading the page and JavaScript, opening the WebSocket, the time between a widget interaction and the run starting, and drawing after the `PageProfile` message arrives.

## Command tracking

`gather_metrics` (`metrics_util.py`) wraps public commands. For each call on a thread with a `ScriptRunContext` that gathers usage stats, it:

- Builds a `Command` from the function name and arguments. Commands defined outside Streamlit are named `external:<module>:<name>`. Custom components are named `component:<name>` (v1) and `component_v2:<name>` (v2).
- Adds it with `SharedRunState.track_command`, which enforces `_MAX_TRACKED_COMMANDS` (400 per run) and `_MAX_TRACKED_PER_COMMAND` (25 per name). Calls past the per-name limit increment an internal counter that isn't sent, and are left out of `commands`. Once `commands` holds 400 entries, further calls are ignored.
- Sets `command_tracking_deactivated` in `ThreadState` while the command runs, so commands nested inside it aren't tracked. Threads attached with `add_script_run_ctx` and parallel fragment workers start with tracking on, so a helper thread's top-level commands are tracked.
- Sets `in_listed_command` in `ThreadState` while a listed command runs, and reports the command's time to the run's cache totals when it ends. See [Cache totals](#cache-totals).
- Swallows any telemetry error, logging it at debug level, so telemetry can't break the app.

`SharedRunState` (`lib/streamlit/runtime/scriptrunner_utils/shared_run_state.py`) holds the per-run telemetry state shared by the script thread and its workers. `reset()` clears that state at the start of each run, before any parallel fragment workers start, and workers keep the same `SharedRunState`. It replaces `stats` with a new `RunStats`, and `parallel_fragments` with a new `ParallelFragmentUsageStats`, so a cached call, query or fragment still running from the previous run finishes into that run's totals.

## Cache totals

`CachedFunc` (`lib/streamlit/runtime/caching/cache_utils.py`) times each `st.cache_data` and `st.cache_resource` call with a `CacheCallTimer` (`cache_call_timer.py`). The timer updates the function's server metrics on every call. It adds the call to the run's `cache_usage` only if no other recorded time already covers it. A new lookup or compute path in `CachedFunc` needs the same timer calls, or its calls are missing from both. The module docstring lists the rules. In short, a call is recorded when it:

- Runs on a thread attached to a run that gathers usage stats. Background refreshes and `st.App` lifespan tasks run outside a script run, so cached calls made from them aren't recorded. A refresh itself isn't a lookup: the call that finds the stale value counts as a stale hit, and the refresh's compute time appears only in the server metrics.
- Is the outermost cached call on its thread. A nested call's time is in the outer call's time. That includes calls from a `hash_funcs` function while the outer call hashes its arguments. Threads that a cached function attaches with `add_script_run_ctx` record their cached calls as their own, so that time is counted twice: in those calls and in the outer call's compute time.
- Isn't inside a listed command, such as the `st.cache_resource` inside `st.connection`. A cached call inside a command past the tracking limits is recorded, because that command's time isn't listed.
- Finishes before the page profile is built.

A hit returned a stored value, including one another caller computed while this call waited. A miss ran the function. `cache_lookups` in the server metrics uses the same rule. The two differ only in which calls they cover: the server metrics count every call over the life of the process.

A recorded call's times leave out listed commands that run on its thread during it. Listed commands on threads that a cached function attaches stay in its compute time.

Async cached calls awaited concurrently on one event loop each count the wall-clock time they share. `ThreadCacheStats` groups overlapping calls, and when a group closes, adds how much the calls' times exceed the wall-clock time it spans, minus listed command time, to `async_overlap_time`. That value isn't sent: `RunCacheTotals.time` subtracts it from the compute, wait and overhead times to give the cache time sent as `cache_usage.time`.

The overlap is measured only within one thread. Times from different threads are added together, so when cached calls on several threads run at the same time, the totals can exceed the time the run took. `parallel_fragment_usage` reports the parallel fragments' share. Other threads the app attaches have no such breakdown, so subtracting their cache times from `exec_time` can give a negative user code time.

`longest_compute_time`, on `cache_data` and on `cache_resource`, is the compute time of the run's longest single miss of that type. Next to `compute_time`, it shows whether the run's miss time came from one slow call or from several. It's measured the same way as `compute_time`: listed commands during the miss are left out, and a nested cached call counts as part of the outer miss. `CacheTotals.add` keeps the max across threads, including parallel fragment workers, so it's never more than `compute_time`. For the fragments' and the main script's longest misses, see [Parallel fragments](#parallel-fragments).

Each thread records into its own `ThreadRunStats` (`lib/streamlit/runtime/scriptrunner_utils/run_stats.py`) without a lock, which keeps a cache hit's added cost to one or two microseconds. The record holds the thread's listed command time, its `ThreadCacheStats` and its `QueryTotals`, and new per-thread values belong there too. A thread takes `RunStats`'s lock only once per run, to register, and a parallel fragment once per fragment run. `create_page_profile_message` combines the threads' totals. A thread the script doesn't join can still be adding to its totals while they're read, so its calls can be partly included.

### Cache miss reasons

`expired_misses` and `evicted_misses` split a cache type's misses by why the function ran, so analysis can estimate what a longer `ttl`, a stale window or more cache space would save. The rest are new: `misses - expired_misses - evicted_misses`.

How a miss is classified:

- **The removal record.** Each in-memory function cache keeps a `RemovedKeyLog` (`lib/streamlit/runtime/caching/cache_miss_reason.py`) of keys it removed, each with the reason and expiry timestamp, never the value. A ttl cleanup records an expiry. `max_entries`, `max_size`, the global memory budget and a failed `validate` record an eviction. Writing the key again or clearing that key drops its record. Clearing the whole cache invalidates the log's records, so later misses are new, and leaves them in the shared store until they expire or the cap drops them.
- **The miss.** A miss looks up its key once, before computing. An entry still stored but past its ttl, which the cleanup pass hasn't removed yet, also counts as expired. So does an evicted entry missed after the time it would have been removed by ttl, since more cache space wouldn't have saved that miss. Hits never read the record.
- **Record lifetime.** A record classifies misses until its entry is `RECORD_LIFETIME_TTLS` (16) of the decorator's `ttl` past expiry, the last bucket edge, and a later miss is new. Evictions get the same lifetime, measured from when the entry would have expired. Records from caches without a `ttl` never expire, like their entries. Like `TTLCache.expire()`, each lookup drops expired records from the oldest end and stops at the first live one, or after `MAX_DROPS_PER_LOOKUP` (500) so one miss doesn't spend long under its cache lock. It collects them in one pass before popping, because each new dict iterator skips the deleted slots at the front again. Functions with different ttls share the records, so an expired record can wait behind a live one until that one expires or the cap drops it.
- **Always new.** Misses on keys that were never cached or were explicitly cleared, misses past the record lifetime or whose record fell past the cap, misses in `persist="disk"` caches, which keep no record, and the first misses after a process restart.
- **Cost.** A record is about 330 bytes. All cached functions in the process share `REMOVAL_RECORD_CAP` (4096) records, about 1.3 MB at most however many functions there are. Past the cap the oldest record in the process is dropped, whichever function it belongs to, so heavy churn costs accuracy rather than memory. Writes, cleanups, evictions and misses each add a few dict operations on the shared records, which take no lock of their own, so caches never wait on each other for telemetry. A concurrent change can drop a record early or let the cap briefly overshoot, which only costs accuracy. With `browser.gatherUsageStats` off, or before the runtime exists (such as in a plain Python script or notebook), caches keep no records. A miss is classified only when the page profile records the call. An error while recording or classifying is logged at debug level, and the miss counts as new.

Expired misses also measure staleness: how long past expiry the entry was, in multiples of the decorator's `ttl`. With `refresh_mode="background"`, the cache stores each entry until a hard expiry later than the `ttl`, so staleness is measured from when the entry stopped being fresh, not from when it was removed. `expired_miss_compute_time_by_staleness` splits expired misses' compute time into buckets of up to 1, 2, 4, 8 and 16 ttls past expiry (`EXPIRED_STALENESS_BUCKETS` in `cache_run_stats.py`). Misses later than that are new, because their records have expired. The buckets add up to all expired-miss compute time, so the buckets up to a bound give the compute a stale window of that many ttls would have moved off the request path into a background refresh. For a cache without background refresh, the first bucket alone is what the default background window would have saved. The bucket edges are part of the field's meaning, so changing them needs a new field.

`evicted_miss_compute_time` and the staleness buckets are parts of `compute_time`, and like it leave out listed command time. `parallel_fragment_usage.cache_usage` has the same fields for the fragments' share. The server metrics don't report miss reasons.

## Fragment reruns

`fragment_rerun` lists, in run order, the IDs of the fragments a fragment-only run reran: the same IDs as `Delta.fragment_id` and the parallel fragment entries. `_make_fragment_identity` (`fragment.py`) hashes the function's module and qualified name with its delta path, so each rendered position has its own ID, including each call in a loop. The ID stays the same across sessions until the function is renamed or an element is added or removed before its call.

`wrapped_fragment` appends the ID to `SharedRunState.fragment_rerun_ids` only when the script runner runs the fragment as a queued rerun. A fragment that its parent runs inline isn't listed, and neither is a queued fragment that's skipped because it no longer exists or its ancestor already ran. The first `_MAX_FRAGMENT_RERUN_IDS` (25) are listed, and `dropped` counts the rest.

## Parallel fragments

Fragments with `parallel=True` run on worker threads alongside the main script, and only in full runs. When the run gathers usage stats, `_run_parallel_fragment` (`fragment.py`) records each one with `ParallelFragmentUsageStats.recording_run` (`lib/streamlit/runtime/scriptrunner_utils/parallel_fragment_stats.py`). For each fragment run, `parallel_fragment_usage` reports:

- Its fragment ID, as in [Fragment reruns](#fragment-reruns). The combined `overflow` entry has none.
- When it started, measured from the start of the script run, and its wall-clock time. A run still going when the page profile is built counts up to then.
- Its listed-command time, its cache time, and its query time, including the parts inside recorded cached calls and listed commands. `RunStats.recording_into` gives the worker thread the fragment run's own `ThreadRunStats` while the fragment runs, because one worker thread can run several fragments one after another. Threads the fragment attaches get their own records, so only the worker counts toward the fragment.
- `longest_query_time`: the time of its longest timed query, measured the same way as `query_time`.
- Its worker thread's CPU time. See [CPU time](#cpu-time).

The first `_MAX_PARALLEL_FRAGMENT_RUNS` (25) runs to start are listed individually. Later runs are combined into `overflow`, which sums their times, except `longest_query_time`, which is the longest across those runs. `run_count` and `cache_usage` cover every run, so each `longest_compute_time` in that `cache_usage` is the longest miss across all fragment runs. `wait_time` is how long the script thread waited for the fragments after the script ended. Normally that's `ParallelFragmentCoordinator.join()`. When the script ends early, for example with `st.stop()`, a rerun or an uncaught exception, it's `drain()`. If `join()` itself raises, both count, because `drain()` runs after it.

The fragments' commands, cached calls and queries are also in the top-level `commands`, `cache_usage` and `query_usage`. A fragment's user code time is its `exec_time` minus its command and cache times. Its `query_time - query_time_in_cache - query_time_in_commands` is the part of that spent in queries. The main script's is `exec_time - prep_time - wait_time`, minus the top-level command and cache times less the fragments'. Threads that a fragment attaches with `add_script_run_ctx` count toward the main script. Their time usually overlaps `wait_time`, while the script thread waits for the fragment, so subtracting both can make the main script's user code time negative. A nested parallel fragment is a run of its own, and its parent doesn't wait for it.

The page-level longest times include the fragment workers. A total minus the fragments' part gives the main script's total, but that doesn't work for a longest time, so `ParallelFragmentUsage` reports the main script's longest times directly:

- `main_cache_data_longest_compute_time` and `main_cache_resource_longest_compute_time`: its longest miss of each cache type.
- `main_longest_query_time`: its longest timed query.

`_fill_parallel_fragment_usage` takes each max over every thread except the fragment workers, so threads a fragment attaches with `add_script_run_ctx` count toward the main script. When no parallel fragment ran, `parallel_fragment_usage` is unset, and the page-level longest times are the main script's.

## Query totals

`lib/streamlit/connections/query_telemetry.py` records queries into each thread's `QueryTotals` (`lib/streamlit/runtime/scriptrunner_utils/query_run_stats.py`), like the cache totals. It never changes the cursors, engines or sessions an app gets, so it records only these paths (its module docstring has the details):

- **Snowflake connector**: `SnowflakeConnection.query()`, timed around its own `execute` call. The connector has no query hook, so queries on the app's own cursors, such as from `.cursor()`, `raw_connection` or `write_pandas`, aren't recorded.
- **SQLAlchemy**: execute events on the `SQLConnection` engine. Engines the app creates aren't recorded.
- **Snowpark**: a query listener on sessions from `SnowflakeConnection.session()` and the active session. It's notified only after a query finishes, so these queries are counted but not timed. It's added only when thread-safe sessions are on (the `PYTHON_SNOWPARK_ENABLE_THREAD_SAFE_SESSION` parameter), because otherwise Snowpark's listener lock does nothing and adding a listener could break a query another thread is running.

How queries are counted:

- **What's timed**: only the driver's execute call, not fetching results.
- **Longest query**: `longest_time` is the time of the run's longest single timed query. Next to `time`, it shows whether the run's query time came from one slow query or from several. `QueryTotals.add` keeps the max across threads, including parallel fragment workers, so it's never more than `time`. Untimed Snowpark queries don't affect it. For the fragments' and the main script's longest queries, see [Parallel fragments](#parallel-fragments).
- **Cache hits and retries**: a cache hit runs no query, so nothing is recorded for it. Each retry counts as its own query.
- **Overlap with commands and cache**: each timed query's time also counts toward at most one overlap total: `time_in_commands` if it ran inside a listed command, otherwise `time_in_cache` if a recorded cached call was open on its thread (`ThreadCacheStats.is_in_call`). That's the test command time uses, so it matches everything the call's times include: its computation, the cache's own work such as `hash_funcs`, and in async code, other tasks' queries while it awaits. Analysis can then subtract query time without counting it twice.
- **Failed commands**: the overlap is decided when the query runs. A listed command that raises is listed with time 0, and its time stays in user code, but its queries' time still counts in `time_in_commands`. In runs where a command fails, part of the user code time can be query time.
- **Snowpark**: a Snowpark query counts toward the run that's current when it finishes, so one still running on an attached thread across a rerun counts toward the next run. The active session is watched from the start of a run, so a session the script creates or first gets with Snowpark directly, rather than through `SnowflakeConnection.session()`, is watched only from the next run.
- **Attached threads**: threads a cached function attaches with `add_script_run_ctx` record their queries as their own, so those are counted twice: as queries and in the outer call's compute time.
- **Usage stats off**: nothing is installed when `browser.gatherUsageStats` is off.

## Snowflake queries

`snowflake_queries` lists the run's Snowflake query IDs and where each one ran. The recorded queries are the same ones as the totals, including failed queries, except Snowpark's describe queries. Each location is a line number and a hash of the whole file, not a path or a function name. The hash is SHA-256 of the file's bytes, not `calc_hash`, so it can be reproduced from the file. The proto comments and `query_telemetry.py` define the fields and which queries are listed.

## CPU time

The CPU times split a run's time into computing and waiting on queries, APIs, sleeps or locks. All four run fields cover the same span as `exec_time - prep_time`, so user code CPU time is `script_cpu_time + parallel_fragment_cpu_time - command_cpu_time`, which lines up with user code wall time. Comparing a parallel fragment run's `cpu_time` with its `exec_time` splits that run the same way.

How they're recorded:

- **The run.** `script_runner.py` calls `read_cpu_clocks` (`metrics_util.py`) when prep ends, which reads `time.thread_time()` and `time.process_time()` on the script thread. It reads both again when `exec_time` is measured, before building the profile, so building it isn't counted. `create_page_profile_message` reads the script thread's `ThreadRunStats`, so it must run on the script thread.
- **Commands.** `gather_metrics` reads the thread's clock around each listed command and adds the difference to the thread's `ThreadRunStats.command_cpu_time`. The CPU span starts after the command's argument telemetry is built, while its wall time starts before, so that work counts toward the command's wall time but toward user code CPU time. With at most 400 listed commands, this is a few milliseconds at most.
- **Parallel fragments.** `recording_run` reads the worker's clock when a fragment starts and ends, and stores the difference on its `ParallelFragmentRunStats`. The worker stores it before it returns, so the time is complete once `join()` or `drain()` returns. `parallel_fragment_cpu_time` is the sum across runs, including those combined into `overflow`.

What counts:

- **Commands.** `command_cpu_time` adds up only the script thread's `ThreadRunStats` and each parallel fragment run's. Threads attached with `add_script_run_ctx` are only in `process_cpu_time`, including their commands, because their CPU time isn't in `script_cpu_time` and subtracting it would make user code CPU time too low. Commands without a listed time, because they're past the tracking limits or raise anything other than a rerun request, count as user code, as their wall time does. Nested commands count toward the outer command.
- **Fragments.** Fragment-only runs run on the script thread, so their CPU time is in `script_cpu_time` and `parallel_fragment_cpu_time` is 0. A fragment nested in a parallel fragment counts toward that fragment's run.
- **The process.** `process_cpu_time` also counts library thread pools (for example NumPy, Polars or DuckDB), the server itself and, on a shared server, other sessions.
- **The GIL.** Waiting for it doesn't advance a thread's CPU clock, so it counts as waiting. Contention between parallel fragments shows up as their `cpu_time` values adding up to about the wall time they overlap.

Limits:

- The four run fields are set together. They're all unset when the platform has no per-thread CPU clock or a clock read fails. Every read is guarded, and a failed one marks its value as missing instead of raising. A fragment run with a failed read has no `cpu_time`, and neither does `overflow` if it includes that run.
- On Windows, CPU clocks advance in steps of about 15.6 ms, so short spans often read 0 and only aggregates are meaningful.
- A listed command adds about 0.4 µs: two clock reads and an add. While usage stats are off, the only clock read is one at import that checks the platform supports `time.thread_time()`.

## Data size

Two values describe how much data a run sends, each measured where it's already known:

- **`arrow_bytes`, on the server**, is the Arrow data the run serialized for dataframes, data editors, tables, Arrow-backed charts and custom component dataframe arguments. Plotly and pydeck charts send JSON, so they aren't included. `convert_arrow_table_to_arrow_bytes` (`lib/streamlit/dataframe_util.py`) serializes every Arrow payload and adds its size to the calling thread's `ThreadRunStats`. It counts a payload even if the browser already has it, so it measures what the run puts on the page rather than what's transferred.
- **`receivedMessages`, in the browser**, is the bytes of the ForwardMsgs received from the run's `NewSession` through its `PageProfile`. `WebsocketConnection` passes each message's encoded size to `onMessage`, plus the cached copy's size for a cache reference, and `ReceivedMessagesTracker` (`frontend/app/src/util/ReceivedMessagesTracker.ts`) adds them up. It's measured in the browser because only the browser knows which references it resolved from its cache.

Both are encoded sizes before WebSocket compression, so the bytes transferred can be fewer. Neither side counts anything while usage stats are off. What counts toward a run:

- **Fragment-only runs** count only the fragment's own data and messages.
- **Parallel fragments and attached threads:** parallel fragments and threads attached with `add_script_run_ctx` record Arrow payloads into their own `ThreadRunStats`, which count toward the run. Their messages arrive within the run's window, so `receivedMessages` counts them too.
- **Runs that end early** with `st.rerun()`, `st.stop()`, `st.switch_page()` or an uncaught exception count what they serialized and sent before they ended.
- **Messages after the `PageProfile`**, such as `ScriptFinished`, count toward no run.
- **Not counted by `arrow_bytes`:** elements replayed by an `st.cache_data` hit, which aren't serialized again. `receivedMessages` still counts them.
- **Not counted by either:** lazy dataframe chunks after the first, which are serialized without a `ScriptRunContext` and fetched over HTTP; and media files.
- **Static app replay** (`StaticConnection`) passes no message sizes, so `receivedMessages` reports zeros.

## Server metrics

`/_stcore/metrics` (`ROUTE_METRICS` in `lib/streamlit/web/server/starlette/starlette_routes.py`) serves stats from providers registered with the runtime's `StatsManager` (`lib/streamlit/runtime/stats.py`). The response is OpenMetrics text, or protobuf if the `Accept` header asks for `application/x-protobuf`. `?families=<name>` filters the families returned.

| Family | Source |
|---|---|
| `cache_memory_bytes` | Memory held by caches, session state, uploaded files and media files. With `server.enableExpensiveMemoryStats` off (the default), `st.cache_resource` and session state report entry and key counts instead of bytes. It's the only family the endpoint caches briefly, because it's costly to compute. |
| `session_events`, `session_duration_seconds`, `active_sessions` | Session lifecycle |
| `user_session_events` | Session events labeled with `st.user` attributes, only when `server.unsafeMetricsUserAttributes` is set |
| `cache_lookups`, `cache_compute_duration_seconds`, `cache_wait_duration_seconds`, `cache_evictions`, `cache_background_refreshes` | Per cached function, from `FunctionCacheMetrics` (`lib/streamlit/runtime/caching/cache_metrics.py`) |

Unlike the page profile, server metrics are labeled with app content, for example the `cache` label is the cached function's display name. Streamlit doesn't send them anywhere, but the endpoint has no authentication, so deployments must restrict access to it when labels hold private data.

## Adding telemetry

Choose the channel first. The page profile is for understanding how apps behave across many deployments, so it must be anonymous. Server metrics are for the operator of one deployment, and can name things in the app.

Rules for new page profile fields:

- **Anonymous.** Record counts, durations, values from a small fixed set, and identifiers that carry no content, such as a random ID or a Snowflake query ID. Snowflake assigns a UUID to each query. That ID is not a name, a path, or the SQL, and it identifies the query only for someone allowed to read that account's query history. Hashes of code identifiers are also fine: function, module and page names or paths, as in a fragment ID or `pageScriptHash`, and whole files' bytes. Prefer an ID Streamlit already uses. Never record names, keys, labels, paths, argument values or query text, and never hashes of keys, labels, argument values, query text or other data the app's users enter or see, because keys and labels can embed that data and it can be personal. The component and `external:` names in `commands` predate this rule. Keep them as they are, and don't copy them for new fields.
- **Fixed size per run.** Prefer per-run totals. If a list is needed, cap it and document what happens past the cap.
- **Only what varies between real apps.** Record values that depend on the app, its data, its hosting, the network, the device or how people use it. Costs that are fixed for a given input, such as how long one element type takes to draw, belong in the performance suite (`.github/workflows/performance.yml`).
- **Measure where the value is already known.** Don't add a serialization pass or a lock to the hot path to get a number. Keep overhead negligible next to the work being measured, for example a cache hit's argument hashing.
- **Respect `browser.gatherUsageStats`.** Collect nothing when it's off, on the server and in the browser.
- **Never affect the app.** Catch and log telemetry errors, as `gather_metrics` does, and don't change behavior to make something measurable.
- **Say how it adds up.** Document in this file how a new time relates to `exec_time`, `prep_time` and command times, which threads count, and how it avoids counting the same time twice. Keep the proto comment to what the field represents.
- **Keep existing meanings.** Don't change the meaning of an existing field or rename event keys. `MetricsManager.send` notes that the event schema changes only when the data team asks.

Plumbing for a new field:

1. Add it to `PageProfile.proto`. Use `optional` when 0 is a meaningful value (see `server_uptime_seconds`), and a submessage left unset when it has no data (see `agent_api_usage`).
2. Mirror it in `MetricsEvent.proto` with the same name, then run `make protobuf`.
3. Set it where the value is already known, usually in `create_page_profile_message`, and cover that with a Python unit test.
4. Extend the `pageProfile` case in `frontend/app/src/MetricsManager.test.ts` so the field is checked through `buildEventProto`.
