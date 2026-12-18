---
author: raethlein
created: 2026-12-18
---

# MCP Apps view: tool-call relay and the published frontend

## Summary

This tech spec describes how the [product spec](./product-spec.md)'s view reaches the app.
The real Streamlit frontend runs inside the MCP Apps view, and every message in both
directions travels as a tool call through the host, with no nested frame or WebSocket of
its own. The view document is a small server-generated HTML shell that loads the frontend
from the static assets Streamlit publishes for each version, the way a browser loads it
from the server. Nothing is built or packaged for the view, and no loader, vendor list, or
asset tool is needed.

It is an alternative to [MCP Apps view: tool-call relay and a shared
frontend](../2026-12-07-agent-app-mcp-apps/tech-spec.md), which builds a self-contained
view document of 5 MB and serves the heavy libraries through a `view_asset` tool. The
server tools and `McpBridgeConnection` are the same in both, except that this spec's view is a snapshot. This spec
replaces the view build, the vendor loading, and `view_asset`.

## Problem

### The nested frame needs its own credentials

The proof of concept loads the app at `server.agentViewUrl` in a nested frame, and that
frame opens a WebSocket with a single-use token. That works for a local app, but not where
the app's origin requires authentication, as in Streamlit in Snowflake. Inside a chat host,
nothing posts the token. The one channel that carries the MCP connection's identity is the
host's proxied tool call, so the view makes no direct request to the app.

### The frontend is large, and the host's sandbox is strict

The frontend build is 316 JavaScript files, 23 MB minified. The earlier design inlined the
core into the view document and shipped the libraries as separate scripts through a tool,
because the sandbox, as measured in Cursor 3.33, allows only inline scripts from tool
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

The removal of the token and the nested frame is the same as in the earlier tech spec's
[Server](../2026-12-07-agent-app-mcp-apps/tech-spec.md#server) section and is not
repeated here. The first version is read-only, so it has no `view_send`, no `busy` rule for
the user's actions, and no change report in `interact` snapshots. It is also a snapshot,
so it has no outbox and no viewer on the session: `view_load` reads the messages the
session already buffers for its snapshot, orders them as a browser receives them, sets
each widget's current value, and returns them in results of at most 4 million characters.
The `cursor` of a result is the position of the next message, and the last result has
none. The call needs no lock, because it runs no app code. What differs:

#### The view resource

`resources/read` for `ui://streamlit/view` returns a document of about 1 KB, generated
from a template:

```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="utf-8" />
    <title>Streamlit</title>
    <link rel="stylesheet" href="{assets}static/css/index.css" />
  </head>
  <body>
    <div id="root"></div>
    <script>
      globalThis.__stMcpView = true
      globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE = "{assets}"
    </script>
    <script type="module" src="{assets}static/js/index.js"></script>
  </body>
</html>
```

`{assets}` is the assets URL with a trailing slash. The result's `_meta.ui` carries:

- `prefersBorder: true`
- `csp.resourceDomains`: the assets URL's origin and the map host
- `csp.connectDomains`: the map host, whose tiles the map fetches

The CDN's files are the browser build, so the frontend renders the app in the view by the
same code path as in a browser. The shell sets `__stMcpView` so the entry point can tell
it from a browser page.

#### The assets URL

`server.agentViewAssetsUrl` is a string option, empty by default. Empty means
`https://app.snowflake.com/static/streamlit/<version>/`, with the running version from
`STREAMLIT_VERSION_STRING`. Any other value is used as given, with a trailing slash
added. The files at that URL must be the output of a frontend build made with
`OVERRIDE_PUBLIC_PATH=1 OMIT_HASH_FROM_MAIN_FILES=1`, and the server must send CORS
headers for module scripts, `fetch` and fonts. A deployment without access to the CDN
copies the files from the release and serves them itself, and a developer who changes the
frontend builds them locally:

```shell
OVERRIDE_PUBLIC_PATH=1 OMIT_HASH_FROM_MAIN_FILES=1 yarn workspace @streamlit/app vite build --outDir /tmp/assets/dev
# serve /tmp/assets with CORS, then:
streamlit run app.py --server.agentViewAssetsUrl http://localhost:8600/dev
```

Nightly builds and release candidates are not on the CDN, so they need the option as well.

#### `view_media(session_id, name, part)`

An app-only tool that replaces `view_asset`. `name` is the URL of a media file of the
session, as the frontend requests it. The server resolves it in the session's media file
manager, which already enforces what the session owns, and returns `{mime_type, part,
parts, data}` with the file as base64, in parts of at most 1,000,000 characters. A file
over `MAX_MEDIA_BYTES` is refused with an error. Nothing else is served through it: not
the frontend, fonts, or icons, which load from the assets URL.

### Frontend

#### Starting the view

`index.tsx` renders the app as before, unless `globalThis.__stMcpView` is true. Then it
first imports `agent/view/startMcpView`, which is a separate chunk that a browser never loads,
runs it, and renders. `startMcpView` does these things, in this order, before the app
creates its `ConnectionManager`:

1. `connectToMcpViewHost()` completes the MCP Apps handshake, and `registerMcpViewHost`
   makes the host available to `ConnectionManager`, which then connects through
   `McpBridgeConnection` and not a WebSocket. The bridge calls `view_load` until the last result, reports connected
   then, and has the base URI `http://streamlit-view.invalid/`. It drops
   every message the app sends, and `ConnectionManager.isReadOnly()` is true for it.
   `App` then passes `widgetsDisabled`, the flag that disables the widgets when the app
   is disconnected, so the user sees the widgets, and cannot change them.
2. `overrideEmbedSearch("?embed=true")` makes the app embedded, because the view's frame
   has no URL to carry the option.
3. `overrideMapStyle(rasterBasemap)` swaps the default basemap, see [Maps](#maps).
4. `reportSize` tells the host the document's height with `ui/notifications/size-changed`.
5. `showNoticeWhenSessionEnds` shows a notice and disables the app when a tool call
   reports `unknown_session`.
6. `loadBlobImagesAsDataUrls` gives a `data:` URL to an image that fails to load from a
   `blob:` URL of an SVG, which the sandbox blocks.
7. `loadMediaThroughHost` takes the media files.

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
an element asks. `data:` images and audio were verified in Cursor.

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

Elements that cannot work in the sandbox degrade where they already can: GraphViz
(WebAssembly), custom components v1 (nested frames from the app's origin), and
bidirectional components (module URLs from the app's origin). Uploads, `st.login`, and
page navigation need paths the view does not have yet. The earlier spec's
capability-flag design applies if these need a visible note, and is not part of this
change.

### What normal browser mode gets

Nothing changes: the build is the same, the extra chunk is not loaded unless the shell
sets the flag, and the two lib overrides default to the current behavior.

### Rollout

1. **Spec.**
2. **Server tools and resource:** the setting, the tools including `view_media`, the shell
   and its CSP, `server.agentViewAssetsUrl`.
3. **Bridge:** `McpBridgeConnection` and the host protocol in `@streamlit/connection`.
4. **View:** `startMcpView`, `view_media` in the frontend, session end, blob images,
   embed override.
5. **Maps:** the raster basemap.
6. **Interactivity** is a follow-up: `view_send`, its busy rule, the report of the user's
   changes to the model, and enabled widgets, as in the earlier spec.

## Alternatives Considered

### Let the user change the app in the first version

The earlier spec's `view_send` applies the frontend's own `BackMsg`s. It needs a busy rule
while the model's `interact` runs, a retry in the bridge, and a report of the user's
changes to the model in the next snapshot. That is the part of the design with the most
open questions, and a view that shows the app exactly as the model left it is useful on
its own, so it follows later.

### Build a self-contained view document

The [earlier design](../2026-12-07-agent-app-mcp-apps/tech-spec.md) inlines the Streamlit
core into the document (5.3 MB, 1.7 MB gzipped) and ships the vendor libraries, fonts and
images as assets through a tool. It works without any outside host, and with every host
that allows inline scripts. It needs a second Vite build with plugins that rewrite the
lazy imports, a list of vendors, loaders for fonts and images, and a tool that serves
them in parts, and the document is parsed on every mount. This spec drops all of that, at
the price of depending on the CDN and the host's honoring the declared domains.

### Load the frontend from the app's own origin

The view would declare the app's origin. This is the proof of concept's problem: the files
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
