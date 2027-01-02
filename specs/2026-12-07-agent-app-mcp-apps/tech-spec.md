---
author: raethlein
created: 2026-12-07
---

# MCP Apps view: tool-call relay and a shared frontend

## Summary

This tech spec describes how the [product spec](./product-spec.md)'s view reaches the app.
The real Streamlit frontend runs inside the MCP Apps view, and every message in both
directions travels as a tool call through the host, with no nested frame or WebSocket of
its own. On the frontend, the same element code serves the browser and the view:
the view is a build mode plus three injected implementations (transport, endpoints, and
vendor loading), not a second package.

## Problem

### The nested frame needs its own credentials

The proof of concept loads the app at `server.agentViewUrl` in a nested frame, and that
frame opens a WebSocket with a single-use token. That works for a local app, but not where the
app's origin requires authentication. In Streamlit in Snowflake, the host page posts an
auth token into the app's iframe to authenticate the WebSocket. Inside a chat host,
nothing does that. The same applies to the frontend bundle, `/media/...` files, uploads,
and component assets, which the frame fetches over HTTP.

The one channel that already carries the MCP connection's identity is the host's proxied
tool call. If the view makes no direct HTTP or WebSocket request to the server, it needs no
credentials of its own.

### What Cursor's sandbox allows

Two throwaway spikes ran in Cursor 3.33.23's MCP Apps
sandbox, whose CSP is `script-src 'self' 'unsafe-inline'` with no `connect-src` to the
server:

| Test                                                                     | Result                         |
| ------------------------------------------------------------------------ | ------------------------------ |
| Script source from a tool result, injected as an inline classic `<script>` | Works                          |
| Inline module `<script>`                                                 | Works                          |
| `import()` of `blob:` or `data:` URLs, `<script src=blob:>`              | Blocked                        |
| `eval`, `new Function`                                                   | Blocked                        |
| `WebAssembly.compile`                                                    | Blocked (`wasm-eval`)          |
| `fetch()` to the server's origin                                         | Blocked                        |
| 1, 4, and 12 MB tool results                                             | Delivered and run              |
| Plotly 4.3 (`plotly.min.js`, 4.8 MB), via tool call and inline script    | Renders, no CSP violations     |
| ECharts 6.1 (1.1 MB)                                                     | Renders                        |
| Vega with `vega-interpreter`, built by Rolldown as one IIFE (0.8 MB)     | Renders                        |
| Vega without the interpreter                                             | Fails, `eval` blocked          |

Cursor's reported host capabilities were `openLinks`, `serverTools`, `serverResources`,
`logging`, and `sandbox`, without `updateModelContext` or `message`.

Other hosts set their own CSPs, so these results are for Cursor only.

### Constraints that follow

- **Runtime code loading** works only as inline classic or module scripts whose source
  arrived in a tool result.
- **Code that needs `eval` or WebAssembly fails.** A static read of the built chunks found
  one element that depends on it: GraphViz, through `@hpcc-js/wasm`, with no JavaScript
  fallback. deck.gl's Draco mesh decoder and Basis texture transcoder also need WebAssembly,
  but only for compressed glTF meshes and textures. `long.js` in the protobuf chunk catches
  the failure and falls back.
- **The bundle is too big to inline.** The existing frontend build is 316 JS files,
  23.2 MB minified. The largest chunks are third-party: Plotly 4.7 MB, deck.gl 3.2 MB, the
  syntax highlighter 1.6 MB, elk 1.5 MB, ECharts 1.2 MB, and Vega 0.8 MB.
- **Rolldown 1.2.19 has no `system` output format**, so a code-split ES module graph cannot
  be loaded through a custom loader without rewriting the chunks.

## Proposal

```mermaid
sequenceDiagram
    participant U as User
    participant F as Streamlit frontend (view build)
    participant H as MCP host
    participant S as Streamlit MCP endpoint
    participant A as Agent session

    F->>H: ui/initialize
    F->>H: tools/call view_poll(session, cursor=none)
    H->>S: proxied call (MCP auth applies)
    S-->>F: replay of the session's messages + cursor
    U->>F: changes a widget
    F->>H: tools/call view_send(session, BackMsg)
    H->>S: same auth, same busy rule as interact
    S->>A: rerun with the widget change
    F->>H: tools/call view_poll(session, cursor)
    S-->>F: new ForwardMsgs + element kinds not yet loaded
    F->>H: tools/call view_asset("plotly")
    S-->>F: vendor script source
```

### Server

#### `view_poll(session_id, cursor)`

An app-only tool (`visibility: ["app"]`). The first call, without a cursor, returns the
replay that `view.attach` builds today: the session's messages in browser order with the
current widget values. Later calls long-poll for messages past the cursor and return them
with the next cursor. A per-session outbox replaces today's push to the viewer's
WebSocket.

##### Why polling is separate from `view_send`

`view_send` only carries the user's actions to the server, and its response is empty. The
messages the app produces need a channel of their own, because an MCP tool call can only
be started by the view, and hosts do not reliably forward server-initiated notifications
to an app. `view_poll` is that channel: a long poll that the server holds open until a
message exists, and that the view repeats. It is the downstream half of what the WebSocket
does today.

Returning the new messages in the `view_send` response would cover a click that reruns
the script and nothing else:

- **Changes the view did not start:** the model's `interact` call, a
  `st.fragment(run_every=...)`, a background thread, or `st.rerun` update the app while no
  `view_send` is in flight.
- **Progressive output:** `st.write_stream`, spinners, progress bars, and long scripts emit
  messages over seconds. One response would wait for the run to end, or hit the host's
  tool-call timeout.
- **Reconnect and replay:** a view that reloads or falls behind resumes from a cursor,
  which works only if one channel owns delivery.

Each poll is a tool call through the host, so latency is one round trip per batch. A poll
that finds no message returns empty after `POLL_WAIT_SECONDS`, so the view's request stays
under host timeouts. A later step could return messages that are already ready in the
`view_send` response as a latency shortcut, if the round trip proves too slow. It needs
logic to avoid delivering a message twice.

Messages travel as base64 protobuf. The 12 MB spike result shows the host carries large
results. The endpoint's own 5 MB cap (`MAX_RESULT_BYTES`) is raised for this tool, and
replacing oversized fields with stored-blob references waits until real payloads need it.

#### `view_send(session_id, back_msg)`

An app-only tool that applies one `BackMsg` to the session, as `_serve_viewer` does today.
It checks the session against the caller's identity and follows the same per-session
`busy` rule as `interact`. A user change during an agent run returns `session_busy`, and
the view retries.

It carries the frontend's own message rather than reusing `interact`, for three reasons:

- **Coverage:** the frontend can do what the agent API marks `action_unsupported`, such as
  selecting dataframe rows.
- **No key translation:** `interact` takes agent keys and JSON values, while the frontend
  holds widget IDs and protobuf values.
- **Cost:** `interact` waits for the run and returns a full snapshot, which `view_poll`
  already delivers.

It does not get the agent API's value validation, only MCP auth and the `busy` check. That
is the same authority a browser has over its own session.

#### Telling the model about user changes

The server records which run each change came from. The next `interact` snapshot for the
session states what the user changed since the model's last call. This works in every host.
`ui/update-model-context` is an addition for hosts that support it, and Cursor does not.

#### `view_asset(name)`

An app-only tool that returns a vendor script's source from the packaged build, by name
from a fixed list. It is not session data, so it does not go through `get_data`, but it
reuses the same encoding and size-limit helpers.

#### Media

`get_data` already returns session media files whole, as image, audio, text, or a base64
resource. The view fetches media through it, so the media endpoint needs no change. A raw
range mode on `get_data`, which would keep Arrow bytes intact and read large files in parts,
is added only if a real payload needs it.

The implementation took another path. See [Findings](#findings-from-the-first-implementation).

#### What goes away

`open_view`, the token store (`mint_token`, `claim_token`), `_serve_viewer` in
`starlette_websocket.py`, `AgentSessionClient.viewer`, and the `agent_view` fragment in
`WebsocketConnection` are removed. Nothing loads from the app's origin, so
`server.agentViewUrl` is replaced by a boolean `server.enableAgentView`, as the product spec
describes.

### Frontend: one codebase, two modes

Most elements need no change. They render from protobuf data and send widget changes
through `WidgetStateManager` and the connection, so they don't depend on how messages
travel. The view differs from the browser at four seams.

#### 1. Transport

`ConnectionManager.connect()` already chooses between `WebsocketConnection` and a static,
WebSocket-free connection (`establishStaticConnection`, selected by `?staticAppId`). The
view adds a third branch, `McpBridgeConnection`, with the same callbacks (`onMessage`,
connection state) and `sendMessage(BackMsg)`. It runs the `view_poll` loop and calls
`view_send`. `App.tsx` and the elements do not change.

The bridge only moves bytes. The view bundles the generated `ForwardMsg` and `BackMsg`
classes, so the bridge decodes and encodes with them and holds no protobuf code of its
own. Rendering and widget state stay in the elements and `WidgetStateManager`. The bridge
is responsible for:

- **Host handshake:** the JSON-RPC client over `postMessage`, `ui/initialize`, and the
  host's pings and teardown.
- **Tool calls:** a `tools/call` helper that turns an `isError` result into an error with
  its `code`.
- **Receiving:** the `view_poll` loop with its cursor and the `live`, `replaced` and `lost`
  states. It base64-decodes each message and passes it to `onMessage`.
- **Sending:** `sendMessage(BackMsg)` encodes and calls `view_send`, one call at a time and
  in order. It retries on `session_busy`. It may replace a queued `rerun_script` with a
  newer one, since each carries the full widget state, and it never drops another message
  type such as `stop_script` or `backend_operation_request`.

#### 2. Server URLs

`StreamlitEndpoints` is already injected: `App.tsx` creates `DefaultStreamlitEndpoints` and
passes it through context. The view supplies `McpStreamlitEndpoints`.

`buildMediaURL` and `buildDownloadUrl` return URL strings synchronously, but in the view
the bytes arrive through an asynchronous tool call. Elements therefore read media URLs
through a hook, following the existing `useDownloadUrl`:

- **Browser:** the hook returns the same URL immediately, so rendering doesn't change.
- **View:** the hook resolves to a `data:` or `blob:` URL after `get_data` returns.

The implementation avoids the hook, see the
[findings](#findings-from-the-first-implementation). About ten element files would change: `ImageList`, `Video`, `Audio`, `AudioInput`, the
`ChatMessage` avatar, `Favicon`, `DownloadButton`, `CameraInput` (which calls `fetch(url)`
directly), and the component registry. `uploadFileUploaderFile` is already asynchronous
and only needs a view implementation once uploads are supported.

#### 3. Vendor loading

The code splits along one boundary:

- **Streamlit code** is built into the view as one module graph, with
  `inlineDynamicImports`. React contexts, `WidgetStateManager`, and the theme stay single
  instances, which separate per-element bundles would break.
- **Heavy third-party libraries** are built as separate self-contained IIFE scripts. Each
  registers itself on a global, with React external where the library needs it. The view
  loads them on demand through `view_asset` as inline scripts, which the spike confirmed
  for Plotly, ECharts, and Vega. They hold no Streamlit context, so separate bundles are
  safe.

To keep the swap mechanical, every heavy library loads through a `loadX()` wrapper inside
its element's folder, as `loadVegaEmbed` and `loadWaveSurferModules` already do. Plotly
(through `reactPlotlyCompat`), deck.gl, ECharts, mermaid and elk, the syntax highlighter,
and KaTeX get wrappers too.

- **Browser build:** each wrapper is a plain dynamic `import()`, so the chunks stay the same.
- **View build:** a build plugin, with an explicit list of vendor names, replaces only those
  imports with a call that loads the script through `view_asset`.

#### 4. Capabilities

A small flag set in the lib config context tells elements what the current mode cannot do.
Shared code only exposes the flags, and each element decides how to degrade, with a visible
note rather than a broken frame (`$43`, `$44`):

- GraphViz (WebAssembly)
- Custom components v1, which load iframes from server URLs
- Bidirectional components, which `import()` module URLs
- External resources the host's CSP blocks, such as map tiles
- Uploads, `st.login`, and page navigation, until each has a view implementation

#### The view build

The view build is a second entry in the `app` package, reusing the full `App` in embedded
mode. It is produced next to the normal build and served by `resources/read` as one HTML
document, with the vendor scripts packaged for `view_asset`. The browser build and its
output are unchanged.

### What normal browser mode gets

- **Neutral:** the transport branch and the endpoints implementation.
- **Mild cleanup:** consistent `loadX()` wrappers for heavy libraries, one hook for media
  URLs instead of URL building in each element, and explicit capability boundaries.

It is not a performance change for browser users, and no browser-visible behavior changes.

### Rollout

1. **Server tools:** `view_poll`, `view_send`, the outbox with replay, the `busy` rule, and
   the change report in `interact` snapshots, with unit tests. Remove the token and nested
   frame path.
2. **Bridge spike:** the view build with `McpBridgeConnection` and the inlined Streamlit
   core, rendering markdown, metrics, widgets, and dataframes. Measure the core's size.
3. **Vendor loading:** the `loadX()` wrappers, the build plugin, and `view_asset`.
4. **Media:** the media hook and `McpStreamlitEndpoints` through `get_data`. Uploads follow
   once a write path is designed.
5. **Large payloads:** blob references and a raw range mode on `get_data`, only if real
   payloads need them.

## Alternatives Considered

### Keep the nested frame and its WebSocket

The proof of concept's design. It works for local apps, but every request from the frame needs
credentials the chat host cannot provide, which rules out authenticated deployments such
as SiS.

### Render the agent snapshot with a small custom renderer

There would be no bundle, protobuf, or media problem. It would duplicate every element's
rendering and only approximate the app, which the agent API spec already rules out.

### Inline the whole frontend in the view resource

This needs no loader. It is about 23 MB, parsed on every mount, and the host may cache the
resource per server. It is also no simpler to build than the split, since the vendor
libraries would still have to work under the same CSP.

### Separate bundles per element

Each heavy element would be built as its own script. Streamlit internals would be
duplicated into each bundle, giving separate React context objects, so providers and
consumers would not match.

### Rewrite ES chunks into a custom module registry

This would keep the existing code splitting. Without a `system` format, it means rewriting
imports and exports at build time or at runtime, which is fragile with circular chunk
imports and live bindings.

### Reuse `interact` instead of `view_send`

This means one tool fewer, but limits the view to what the agent API can drive. It also
needs a key mapping and returns a full snapshot per click. See [`view_send`](#view_sendsession_id-back_msg).

### Return messages in the `view_send` response instead of polling

This means one tool fewer, but the view then updates only after its own actions. It misses
changes the model or the app start, and long runs wait for a single response. See
[Why polling is separate from `view_send`](#why-polling-is-separate-from-view_send).

### Push the user's changes to the model with `ui/update-model-context`

The view would send its widget values to the model whenever they change, so the model
needs no `interact` call to learn about them. Cursor doesn't declare this capability, so
it works only in hosts that do. Where it works, the values still arrive on the model's
next turn, are unvalidated content from the view, and grow with the number of widgets, and
the model still needs `interact` for a current snapshot before it writes. See
[Telling the model about user changes](#telling-the-model-about-user-changes).

## Findings from the first implementation

What the implementation changed or settled, compared with the plan above:

- **Everything except the Streamlit core is an asset.** `view_asset` serves the vendor
  libraries (Mermaid, Plotly, ECharts, Graphviz, Vega, KaTeX, WaveSurfer), the emoji data,
  the fonts, and the images the app's effects use (balloons, snow, fireworks). The build
  leaves them out of the view document, which shrinks `view.html` from 13 MB to 5.3 MB
  (1.7 MB gzipped). Large assets travel in parts of at most 1,000,000 characters. A library
  loads when an element first needs it, so there is no preload list in `view_poll`.
- **Fonts** are registered from their bytes with `FontFace`, because the sandbox's CSP
  blocks `data:` fonts. The icon font loads first, and the view hides Material icons until
  it is registered. The serif fonts load when an element uses them.
- **Media** goes through `view_asset` with the `session_id`, not through `get_data`: the
  `name` is the media URL, and the bytes come back as base64 in parts. One app-only tool
  now carries all of the view's raw bytes. The view needs no per-element hook for it. A
  `MutationObserver` rewrites the `src` and `poster` of images, audio, and video to `data:`
  URLs, which the sandbox allows, where it blocks `blob:`. Images and audio were verified in
  Cursor.
- **Maps show a warning.** The sandbox blocks network requests, so a map has no basemap.
  The build swaps the deck.gl element for a notice that says maps are not supported in MCP
  Apps, instead of a capability flag that every map-related element would read.
- **The session can end while the view is open.** A view that keeps polling keeps the
  session alive. A host that stops a view for a while lets the session expire after
  `server.agentSessionTTL`, or a server restart ends it. When any tool call reports
  `unknown_session`, the view shows a notice above the app, which it disables, and tells the
  user to ask the assistant to show the app again. A view cannot resume an ended session.
- **Known limits:** the PNG download of a Mermaid diagram does not work in the view, and
  the time zone data covers only 1970 to 2030.

## Open questions

1. **What do other hosts allow?** Their CSPs, result size limits, and handling of a
   long-lived poll may differ from Cursor's.
2. **Does WebGL work in the sandbox?** CSP doesn't govern it, but deck.gl and Plotly's
   `scattergl` and `gl3d` traces depend on it. This is untested.
3. ~~How large is the inlined Streamlit core?~~ About 5.3 MB, see the findings above.
4. ~~How do fonts and CSS assets load?~~ Through `view_asset`, see the findings above.
5. **How should uploads travel?** `get_data` is read-only, and uploads need a write path
   with its own size limits.
6. **How should polling feel live?** Every event is a host round trip, so slider drags and
   `run_every` fragments need throttling.
