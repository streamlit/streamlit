---
author: raethlein
created: 2026-12-18
---

# MCP Apps view: tool-call relay and the published frontend

## Summary

This tech spec describes how the [product spec](./product-spec.md)'s view reaches the app.
The real Streamlit frontend runs inside the MCP Apps view, and the session's messages
reach it as tool call results through the host, with no nested frame or WebSocket of its
own. The view document is a small server-generated HTML shell that loads the frontend
from the static assets Streamlit publishes for each version, the way a browser loads it
from the server. Nothing is built or packaged for the view, and no loader, vendor list, or
asset tool is needed.

It is an alternative to the tech spec in
[#18262](https://github.com/streamlit/streamlit/pull/18262), which builds a self-contained
view document of 5 MB and serves the heavy libraries through a `view_asset` tool. This
spec's view is a read-only snapshot, and it replaces that design's view build, vendor
loading, and `view_asset`.

## Problem

### A nested frame needs its own credentials

Loading the app at its own address in a nested frame means that frame opens a WebSocket,
which needs a token the server issues. That works for a local app, but not where the
app's origin requires authentication, as in Streamlit in Snowflake. Inside a chat host,
nothing posts the token. The one channel that carries the MCP connection's identity is the
host's proxied tool call, so the view makes no direct request to the app.

### The frontend is large, and the host's sandbox is strict

The frontend build is 316 JavaScript files, 23 MB minified. The design of
[#18262](https://github.com/streamlit/streamlit/pull/18262) inlines the core into the
view document and ships the libraries as separate scripts through a tool, because the
sandbox, as measured in Cursor 3.33, allows only inline scripts from tool
results. A second look found that the host does honor the CSP domains that an MCP Apps
resource declares in `_meta.ui.csp`, and Streamlit already publishes every release's files
to a CDN at `https://app.snowflake.com/static/streamlit/<version>/`.

A probe MCP server, which opened a view that declared the CDN as a resource domain, ran
these checks in Cursor:

| Test, from a view that declares the CDN in `resourceDomains`          | Result                         |
| --------------------------------------------------------------------- | ------------------------------ |
| `import()` of a module on the CDN                                     | Works                          |
| `<script type="module" src>` and `<link rel="stylesheet">` on the CDN | Work                           |
| `FontFace` from a CDN `woff2` file                                    | Works                          |
| `<img>` from the CDN, from a declared map host, and from `data:`      | Work                           |
| `<audio>` from `data:`                                                | Works                          |
| `fetch()` to the CDN, with CORS, and to a declared `connectDomains`   | Works                          |
| `Worker` from a `blob:` URL                                           | Blocked                        |
| `Worker` from a CDN URL (a cross-origin worker)                       | Blocked                        |
| `blob:` images, `data:` fonts, `eval`, WebAssembly                    | Blocked, as in the first spike |

The CDN serves each version's files without content hashes for the entry points
(`static/js/index.js`, `static/css/index.css`) and with `Access-Control-Allow-Origin: *`
and immutable caching. The bundle resolves its chunks against
`window.__WEBPACK_PUBLIC_PATH_OVERRIDE` when the build sets `OVERRIDE_PUBLIC_PATH`, so a
page at any origin can load it.

Other hosts set their own policies, so these results are for Cursor.

### Constraints that follow

- **Code loads from declared origins**, as modules, scripts and styles, so the frontend
  can load its chunks on demand, as it does in a browser.
- **Nothing may start a worker.** Code that needs one has to work without it or degrade.
  The default map is the one common case, see [Maps](#maps).
- **Code that needs `eval` or WebAssembly fails**: GraphViz, through `@hpcc-js/wasm`, has
  no JavaScript fallback. deck.gl's Draco and Basis decoders need WebAssembly only for
  compressed meshes and textures.
- **`blob:` images fail**, so images that the app creates as `blob:` URLs need a
  `data:` copy. The frontend does this for rendered SVG, such as Mermaid.

## Proposal

```mermaid
sequenceDiagram
    participant H as MCP host
    participant V as View (sandboxed frame)
    participant C as Static assets (CDN)
    participant S as Streamlit MCP endpoint

    H->>S: resources/read ui://streamlit/view
    S-->>H: the shell + _meta.ui.csp (assets origin, map host)
    H->>V: render the shell with that CSP
    V->>C: static/css/index.css, static/js/index.js
    V->>H: ui/initialize, then ui/notifications/initialized
    H-->>V: ui/notifications/tool-input (session_id)
    V->>H: tools/call view_load
    H->>S: proxied call (MCP auth applies)
    S-->>V: the session's messages, as they are now
    V->>C: chunks for the elements shown (Plotly, deck.gl, ...)
    V->>H: tools/call view_media
    S-->>V: base64 file of the session
```

### Server

The first version is read-only, so it has no `view_send`, no `busy` rule for the user's
actions, and no change report in `interact` snapshots. It is also a snapshot, so it has no
outbox and no viewer on the session.

#### The MCP endpoint with the setting on

`server.enableAgentMcpApps` is read once when the routes are created, like
`server.enableAgentApi`, so the tool list does not change during a connection. With it
on:

- `initialize` advertises `capabilities.resources` next to `capabilities.tools`. This
  extends the [MCP endpoint spec](../2026-10-15-agent-app-mcp-endpoint/product-spec.md),
  which advertises tools only and keeps `resources/list` out of scope. With the setting
  off, the endpoint still advertises tools only.
- `tools/list` adds `show_view`, `view_load` and `view_media`. `show_view` has
  `_meta.ui.resourceUri: "ui://streamlit/view"` and the read-only annotations. The two
  app-only tools have `_meta.ui.visibility: ["app"]` and no `resourceUri`, since a host
  renders a view for every call of a tool that names one. A client without MCP Apps
  support ignores `_meta` and lists them like any other tool, so their descriptions say
  that the view uses them and the model does not call them. `interact` and `get_data` gain
  `_meta.ui.visibility: ["model"]`, so a host that follows the MCP Apps rules refuses them
  to the view.
- `resources/list` returns the view as the only resource, and `resources/read` returns it
  for `ui://streamlit/view`. Another URI is refused with `-32602`, including the
  `urn:streamlit:media:<id>` URI of a file `get_data` returns as an embedded resource.
  That URI only names the file, which `get_data` itself serves.
- Each view tool checks `session_id` against the caller's identity, as `get_data` does,
  and refuses with `unknown_session` for a session that does not exist, has expired, or
  belongs to another identity. A malformed argument is `invalid_request`.

With the setting off, nothing changes: the tools are not listed, a call to one names an
unknown tool, and `resources/list` and `resources/read` are refused with `-32601`. The
setting counts as on only when `server.enableAgentApi` is on too. With the agent API off,
the endpoint refuses every request with `not_available` as before. Streamlit still
starts, and the startup config checks (`_check_conflicts` in `config.py`) log a warning
that `server.enableAgentMcpApps` has no effect without `server.enableAgentApi`, as they
do for `server.xsrfCookieSameSite="none"` without XSRF protection.

#### `view_load(session_id, cursor)`

`view_load` reads the messages the session already buffers for its snapshot, orders them
as a browser receives them, and returns them base64-encoded in results of at most 4
million characters. A single message larger than that, such as a very large eager
dataframe, comes alone in its own result. The limit is four times that of a
[`view_media`](#view_mediasession_id-name-part) part, because messages cannot be cut and
each result is a round trip through the host, so a large app loads in a few results. A
media file can be cut at any byte, so its parts stay small. A host that refuses a result
fails the call, which the bridge retries a bounded number of times before it shows the
connection error, see [Starting the view](#starting-the-view).

- **Widget values.** A browser that never held a value the agent set shows the widget's
  default, so each widget element whose proto has `set_value` and a `value`, `raw_value`
  or `raw_values` field carries the session's current value for its ID. Other widgets show
  their defaults.
- **What is sent.** The session's buffer holds the latest message of each standing kind,
  such as `new_session`, the page config, the page list, session events and
  `script_finished`, and the deltas of the current page. `view_load` sends these,
  unchanged except for the widget values above and the changes below.
  - The view starts as a full-app load. After a `@st.fragment` rerun, the buffered
    `new_session` and `script_finished` are the fragment run's, and a `new_session` with
    `metadata.run.fragment_ids` makes `App.handleNewSession` skip the full-run setup:
    the theme, the config, and the page state. So `view_load` clears
    `metadata.run.fragment_ids` on both, clears `metadata.delivery` on
    `script_finished`, and reports a `FINISHED_FRAGMENT_RUN_SUCCESSFULLY` as
    `FINISHED_SUCCESSFULLY`. No other buffered message carries run metadata.

  Tool results can be logged by the host, so `view_load` also leaves out or blanks what
  the view does not need:
  - `page_profile` is not sent. The session buffers it while
    `browser.gatherUsageStats` is on, the default. It is Streamlit's usage telemetry,
    such as installed agents and skills, the OS, the timezone, Snowflake query records
    and the agent API's usage counts, and the frontend uses it only for metrics.
  - `metadata.agent_props` is cleared on every delta. It is the JSON description of the
    element that the agent API builds its snapshots from, and the frontend never reads
    it. Clearing it costs one copy of each delta in the worker thread, which encoding
    already copies twice (serialized and base64).
  - A password `st.text_input` is replayed without its `default` and value, as the
    agent API never reports a password.
  - `new_session` is replayed without `main_script_path` and the installation IDs in
    `initialize.user_info` (`installation_id`, `installation_id_v3`,
    `installation_id_v4`). The frontend only hashes them, for metrics and to tell apps
    apart, and a view receives a single `new_session`. The rest of `new_session` stays,
    because the frontend renders from it: the script's file name, the config, the
    theme, the pages, the page and script hashes, the `AppSession` ID, and the
    environment info and session status a browser gets as well.
- **Cursor.** The `cursor` of a result names the position of the next message and the run
  the load started from, which is when the session's last run finished. If a run finishes
  between two calls, the next call is refused with `invalid_request`, and the view shows
  the error rather than mixing two runs. A load that overlaps a run that has not finished
  yet shows what a browser shows during that run. The first call fixes the snapshot, so
  the view shows the session as it was when the view opened. If the model finishes
  another `interact` between `show_view` and that call, the view shows the newer state,
  because `show_view` is not bound to a run. A host that renders the view again starts a
  new load, which shows the session as it is then.
- **No lock and no app code on the event loop.** The call runs no script and no
  callback, so it takes no lock. It reads the buffered messages on the event loop, where
  the runtime writes them. It reads the widget values and encodes everything in a worker
  thread, because serializing a widget's value can call app code, such as the
  `format_func` of an `st.selectbox`, and a slow one must not hold up other sessions.

#### The view resource

`resources/read` for `ui://streamlit/view` returns a document of under 2 KB, generated
from a template:

```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <title>Streamlit</title>
  </head>
  <body>
    <div id="root"></div>
    <script>
      globalThis.__stMcpView = true
      globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE = {assets_json}
      addEventListener(
        "error",
        event => {
          if (event.target instanceof Element && event.target.hasAttribute("data-st-shell")) {
            document.getElementById("root").textContent =
              "Streamlit could not load its frontend from " +
              globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE
          }
        },
        true
      )
    </script>
    <link rel="stylesheet" href="{assets}static/css/index.css" data-st-shell />
    <script type="module" src="{assets}static/js/index.js" data-st-shell></script>
  </body>
</html>
```

`{assets}` is the assets URL with a trailing slash, HTML-escaped for the attributes.
`{assets_json}` is the same URL as a JSON string, with `</` escaped so it cannot end the
script. The result is `{"contents": [{"uri", "mimeType", "text", "_meta"}]}`, with the
view as its only content item, `mimeType` `text/html;profile=mcp-app`, and the shell as
`text`. Hosts read the view's metadata from that item, not from the result, so
`result.contents[0]._meta.ui` carries:

- `prefersBorder: true`
- `csp.resourceDomains`: the assets URL's origin and the map host
- `csp.connectDomains`: the same two. The map fetches its tiles, and a host whose policy
  maps only `connectDomains` to `connect-src` would otherwise block a `fetch` of the
  frontend's own files.

The CDN's files are the browser build, so the frontend renders the app in the view by the
same code path as in a browser. The shell sets `__stMcpView` so the entry point can tell
it from a browser page. The title is `Streamlit` for every app, and the frontend sets the
app's page title once it runs, as in a browser.

The inline script comes before the stylesheet and the entry script, so its capture-phase
`error` listener sees either fail: a 404, a network error, or a CSP block. It then shows
static text that names the assets URL in place of a blank frame, which points at a
missing build or a host that blocks the URL. The text is set with `textContent` from the
JSON string, so the URL cannot add markup. The listener reacts only to the two elements
marked `data-st-shell`, so a lazy chunk that fails once the app runs fails in place, as
in a browser. The entry script's own import of the view's code reports a failure the
same way, see [Starting the view](#starting-the-view).

#### The assets URL

`server.agentViewAssetsUrl` is a string option, empty by default. Empty means
`https://app.snowflake.com/static/streamlit/<version>/`, with the running version from
`STREAMLIT_VERSION_STRING`. Any other value must be an absolute `https` URL, or an `http`
URL whose host is `localhost`, `127.0.0.1`, or `[::1]`, and it must have no userinfo
(`user:pass@`), query string, or fragment. Streamlit checks this at startup, with its
other config checks, and refuses to start otherwise. A chat host served over `https`
blocks module scripts and stylesheets from a plain `http` origin as mixed content, even
with valid CORS and CSP, so an `http` mirror on another host could never load. The
shell appends `static/js/index.js` and the like to the URL, which a query string or
fragment would break, and userinfo would put credentials into the shell that
`resources/read` returns. The value is used as given, with a trailing slash added.

The files at that URL must be the output of a frontend build made with
`OVERRIDE_PUBLIC_PATH=1 OMIT_HASH_FROM_MAIN_FILES=1`, and the server must send
`Access-Control-Allow-Origin: *` for module scripts, `fetch` and fonts, as the CDN does.
The view's requests come from the host's sandbox origin, which is a host-specific domain
or `null` for an opaque sandbox, so a mirror that allows a list of origins fails. The
requests carry no credentials, so `*` is enough. The wheel's `lib/streamlit/static/` does
not qualify: `make frontend` builds it without those flags, so its entry files carry
content hashes, such as `static/js/index.<hash>.js`, which the shell cannot name. A
deployment without access to the CDN mirrors the CDN's folder for its version,
`https://app.snowflake.com/static/streamlit/<version>/`, or builds the frontend with the
flags. A developer who changes the frontend builds it locally:

```shell
OVERRIDE_PUBLIC_PATH=1 OMIT_HASH_FROM_MAIN_FILES=1 yarn workspace @streamlit/app vite build --outDir /tmp/assets/dev
# serve /tmp/assets with CORS, then:
streamlit run app.py --server.agentViewAssetsUrl http://localhost:8600/dev
```

Nightly builds and release candidates are not on the CDN, so they need the option as
well. The end-to-end tests do the same in CI, because the CDN has only released
frontends: they build the frontend with these flags, serve the build with CORS on a
loopback port, and set `server.agentViewAssetsUrl` to it.

#### `view_media(session_id, name, part)`

An app-only tool that takes the place of `view_asset`, for the session's media files
only. `name` is the URL of a media file of the session, as the frontend requests it. The
server takes the file ID from it and reads the file from the media file manager, the
lookup that the `/media/` route and `get_data` use, and returns
`{mime_type, part, parts, data}` with the file as base64, in parts of at most 1,000,000
characters, since a host may refuse a result of several megabytes. `part` is 0-based:
it defaults to `0`, and a part outside `0` to `parts - 1` is refused with
`invalid_request`. The lookup does not check which session holds the file. A file ID
is derived from the file's content, so a caller can only name a file it already knows,
as with the `/media/` route. Refusals reuse the codes of `get_data` on the same
endpoint, each with a message of its own:

- `result_too_large` for a file over `MAX_MEDIA_BYTES`, a new constant of 200,000,000
  bytes.
- `read_unsupported` for any file when a deployment plugs in its own media storage,
  which cannot return files.
- `unknown_file` for a `name` that is not a media URL, or names a file the app no
  longer stores.

A large file takes many calls: 200 MB is about 267 parts of 750,000 bytes each. The
view reads the parts of one file in parallel, with no budget across files, and a large
video or audio file loads slowly. That is a known limitation of v1.
Nothing else is served through it: not the frontend, fonts, or icons, which load from the
assets URL.

### Frontend

#### Starting the view

`index.tsx` renders the app as before, unless `globalThis.__stMcpView` is true. Then it
first imports `agent/view/startMcpView`, which is a separate chunk that a browser never
loads, runs it, and renders. If that import fails, the entry point catches the error and
shows the same static text as the shell's `error` listener, since a rejected import
fires no `error` event on the shell's elements. `startMcpView` does these things, in
this order, before the app creates its `ConnectionManager`:

1. `connectToMcpViewHost()` completes the MCP Apps handshake, and `registerMcpViewHost`
   makes the host available to `ConnectionManager`, which then connects through
   `McpBridgeConnection` and not a WebSocket. The bridge calls `view_load` until the last
   result, reports connected then, and has the base URI `http://streamlit-view.invalid/`.
   It drops every message the app sends, and `ConnectionManager.isReadOnly()` is true for
   it.
   A tool error, such as `unknown_session` or a refused cursor, ends the load at once. A
   call the host fails on its own, such as a result over the host's size limit, is
   retried after 1, 2, 4 and 8 seconds. After five failed calls in a row, the bridge
   stops and reports the connection error, so such a result fails visibly instead of
   loading forever.
   `App` then passes `widgetsDisabled`, the flag that disables the widgets when the app
   is disconnected, so the user sees the widgets, and cannot change them. While the
   connection is read-only, `App` also arms no auto-rerun timer, neither a fragment's
   `AutoRerun` from `st.fragment(run_every=...)` nor the page's `run_every` from
   `st.set_page_config`, since every rerun it would request is dropped.
2. `overrideEmbedSearch("?embed=true")` makes the app embedded, because the view's frame
   has no URL to carry the option. For the same reason, `startMcpView` replaces
   `window.history.pushState` and `replaceState` with functions that do nothing, so the
   app keeps its page and query params in its own state only. A frame such as
   `about:srcdoc` cannot rewrite its URL, and `App.tsx`'s URL updates
   (`maybeUpdatePageUrl`, `applyQueryStringToUrl`) and widgets bound to query params
   would otherwise throw a `SecurityError`.
3. `overrideMapStyle(rasterBasemap)` swaps the default basemap, see [Maps](#maps).
4. `reportSize` tells the host the content's height with `ui/notifications/size-changed`,
   and the host sizes the frame from it. The product spec's expand control is a
   follow-up.
5. `showNoticeWhenSessionEnds` dims the app and puts a notice above it when a tool call
   reports `unknown_session`. The notice has `role="alert"`, so screen readers announce
   it when it appears.
6. `loadBlobImagesAsDataUrls` gives a `data:` URL to an image that fails to load from a
   `blob:` URL of an SVG, which the sandbox blocks.
7. `loadMediaThroughHost` fetches app media with `view_media` and replaces the original
   media URLs with `data:` URLs, see [Media](#media).

The two lib-level overrides, `overrideEmbedSearch` and `overrideMapStyle`, are small
setters in `@streamlit/lib` that an embedder can call. The element code only reads them
and has no knowledge of the view.

#### Media

The app builds media URLs on the base URI the bridge reports, so `<img src>` and the like
name `http://streamlit-view.invalid/media/<file>`, where nothing is served. A
`MutationObserver` finds `img`, `audio`, `video`, `source` and `track` elements, and the
`poster` of `video`, whose URL starts with that prefix, reads the file with `view_media`,
and sets the attribute to a `data:` URL. A media element is told to load again when its
`source` changes. Reads are cached by URL, and a failed read is tried again the next time
an element asks. Only files the view has already read stay available to it. A later
`interact` that replaces a file prunes the old one from media storage, possibly before a
slow view reads it, and an expired session takes its files with it. The read then
fails, and the element keeps its unreachable URL, so it shows the browser's
broken-image or media-error state. `data:` images and audio were verified in Cursor.

This means no element changes for media, and no `useDownloadUrl`-style hook.

#### Maps

The default basemap of `st.map` and `st.pydeck_chart` is a Carto vector style. Decoding
vector tiles needs a web worker that the library creates from a `blob:` URL, which the
sandbox blocks, so the map draws overlays on a black background. In the view, the style
is replaced with an inline MapLibre raster style that draws the same Carto basemap from
`https://basemaps.cartocdn.com/{dark_all,light_all,rastertiles/voyager}/{z}/{x}/{y}.png`,
with the Streamlit Carto key as `api_key`, because the keyless tiles are a placeholder.
Raster tiles are fetched as images, so the declared `basemaps.cartocdn.com` is enough.
Styles of other providers pass through unchanged and need their hosts declared, which
this version does not do. A map whose app asks for a `mapbox` style also needs a token and
the Mapbox hosts.

#### Capabilities

Elements that cannot work in the sandbox fail as they do in a browser that blocks them:
GraphViz (WebAssembly), custom components v1 (nested frames from the app's origin), and
bidirectional components (module URLs from the app's origin). Uploads, `st.login`, and
page navigation need paths the view does not have yet. External links, from Markdown,
`st.link_button` and `LinkColumn` cells, open a new browsing context with
`target="_blank"` or `window.open`, which a host sandbox without `allow-popups` blocks
without a message. v1 does not route them through `ui/open-link`. Plotly map traces
(`scattermap`, `choroplethmap`, `densitymap`, and the `*mapbox` traces that
`mapboxCompat.ts` rewrites to them) draw their Carto vector basemap and their data
through plotly.js's bundled MapLibre. That needs the blocked worker, and
`overrideMapStyle` reaches only `DeckGlJsonChart`, so these traces degrade and are
expected to show an empty map. A lazy `st.dataframe` shows its initial chunk. The
chunks it requests while scrolling or sorting go out as backend operations that the
bridge drops, so those rows show loading cells until the chunk request times out after
120 seconds (`DATAFRAME_CHUNK_REQUEST_TIMEOUT_MS` in `BackendOperationClient`) and then
"Failed to load data" error cells. v1 accepts this as a known limitation (product spec
open question 8). A visible note in place of these elements, as the
capability flags of [#18262](https://github.com/streamlit/streamlit/pull/18262) would
give, is a follow-up, as the product spec says.

### What normal browser mode gets

Nothing changes: the build is the same, the extra chunk is not loaded unless the shell
sets the flag, and the two lib overrides default to the current behavior.

### Rollout

One pull request per step, merged in order, as the product spec's rollout lists:

1. **Spec.**
2. **Server tools and resource:** the setting, the tools including `view_media`, the shell
   and its CSP, `server.agentViewAssetsUrl`.
3. **Bridge:** `McpBridgeConnection` and the host protocol in `@streamlit/connection`.
4. **View:** `startMcpView`, `view_media` in the frontend, session end, blob images,
   embed override, and the Playwright tests with the stub host and a frontend built for
   `server.agentViewAssetsUrl`.
5. **Maps:** the raster basemap.

The setting is experimental and off by default, so each merge changes nothing for an app
that has not set it, and the view is announced once all five have merged. Changing the
app in the view (`view_send`, its busy rule, and the report of the user's changes to the
model) is out of scope, see the alternative below.

## Alternatives Considered

### Let the user change the app in the first version

The `view_send` of [#18262](https://github.com/streamlit/streamlit/pull/18262) applies
the frontend's own `BackMsg`s. It needs a busy rule
while the model's `interact` runs, a retry in the bridge, and a report of the user's
changes to the model in the next snapshot. That is the part of the design with the most
open questions, and a view that shows the app exactly as the model left it is useful on
its own, so it follows later.

### Build a self-contained view document

The design of [#18262](https://github.com/streamlit/streamlit/pull/18262) inlines the Streamlit
core into the document (5.3 MB, 1.7 MB gzipped) and ships the vendor libraries, fonts and
images as assets through a tool. It works without any outside host, and with every host
that allows inline scripts. It needs a second Vite build with plugins that rewrite the
lazy imports, a list of vendors, loaders for fonts and images, and a tool that serves
them in parts, and the document is parsed on every mount. This spec drops all of that, at
the price of depending on the CDN and the host's honoring the declared domains.

### Load the frontend from the app's own origin

The view would declare the app's origin. This has the nested frame's problem: the files
may need credentials, which a chat host does not have, and the app may not be reachable
from the host at all. The static assets need neither.

### Fall back to the inlined build when the CDN is not allowed

Two builds and a way to choose between them double the maintenance for hosts that may
not exist. A deployment that needs it can run its own assets URL.

### Keep the vector map and allow its worker

The sandbox blocks workers from `blob:` and from other origins, and no CSP the server
can declare changes that. An alternative is a vector map without a worker, which MapLibre
does not offer.

## Open questions

1. **What do other hosts allow?** Whether they honor `resourceDomains` and
   `connectDomains`, allow module scripts from them, and how large a tool result they accept.
2. **Does WebGL work in the sandbox?** deck.gl and Plotly's WebGL traces use it. The map's
   overlays render in Cursor, so it does there.
3. **Should the CDN be the default?** It is Snowflake's, though the files are the open
   source build. A version of the files at a neutral address would remove the question.
4. **How should a nightly or a local build get its files?** Through the option today.
   Automatic publishing of nightly assets would remove the step.
5. **How should uploads travel?** `get_data` is read-only, and uploads need a write path
   with its own size limits.
6. **Should a view follow the session?** A view that receives later messages shows timers
   and `run_every` fragments, and needs a viewer on the session with its outbox.
