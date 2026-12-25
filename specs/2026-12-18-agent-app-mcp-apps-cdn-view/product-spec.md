---
author: raethlein
created: 2026-12-18
---

# MCP Apps view for Streamlit apps

## Summary

[MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview) lets an MCP tool
declare an HTML UI that the chat application renders in a sandboxed frame inside the
conversation. This spec adds one model-visible tool, `show_view`, to the
[MCP endpoint](../2026-10-15-agent-app-mcp-endpoint/product-spec.md). When a chat host
supports MCP Apps, the tool shows the user the real Streamlit app in the chat, as the
agent session the model is driving looks when the view opens. A view is a snapshot: later
`interact` calls do not change it, and the model calls `show_view` again to show the new
state. The first version is read-only: the user sees the app, with its widgets disabled,
and changes it only by asking the model. All of the view's traffic travels as tool calls
over the model's MCP connection, so the view needs no address or credentials of its own.
The view's code is Streamlit's published frontend, which the view loads from the static
assets of the running Streamlit version. Hosts without MCP Apps support see a text-only
tool, and apps that do not opt in see no change. It is the reverse of the
[WebMCP spec](https://github.com/streamlit/streamlit/pull/17593): that one brings an agent
to the app's page, this one brings the app into the agent's chat. The
[tech spec](./tech-spec.md) covers the implementation. This spec is an alternative to the
MCP Apps view spec in [#18262](https://github.com/streamlit/streamlit/pull/18262), which
packages the frontend into the view resource and serves its libraries through a tool.

## Problem

### A chat shows a Streamlit app as text

Through the MCP endpoint, a person can ask Claude or ChatGPT "which region's net revenue
fell last quarter?" and get an answer. The model sets the filters, reads the snapshot, and
reports numbers. What the user does not get is the app: the chart, the table with its
sorting and selection, the layout the author designed. The answer is a sentence about a
view the user cannot look at.

The workarounds each give something up:

- **Open the app in a browser.** It starts a new session at the app's defaults, not at the
  filters the model set, so the user sees a different view than the one the answer
  describes. The agent API's
  [follow-up #12](../2026-08-28-agent-app-interface/product-spec.md#follow-ups) adds a
  link that restores bound parameters, but not state behind a trigger, session state set by
  code, or open dialogs.
- **Have the model paste numbers or a table into the chat.** The chat shows a Markdown
  table of the model's choosing. Charts, maps, and the author's own formatting are lost.
- **Write an MCP Apps server for the app.** Each author builds a second UI next to the
  Streamlit one and keeps the two in step. This is what Streamlit exists to avoid.

### What MCP Apps offers

A tool names a `ui://` resource in `_meta.ui.resourceUri`. A host that supports the
extension fetches the resource with `resources/read` and renders its HTML in a sandboxed
iframe, then sends the view the tool's input and result. The view calls the server's tools
through the host and can update the model's context
([specification](https://github.com/modelcontextprotocol/ext-apps/blob/main/specification/2026-01-26/apps.mdx)):

- **The view is a document the server supplies**, with a Content Security Policy built from
  its declared `connectDomains`, `resourceDomains`, and `frameDomains`. With none declared,
  it can load nothing outside itself and open no nested frame. A host that does not support
  the extension ignores the metadata, and the tool works as text.
- **Tools can be app-only.** `visibility: ["app"]` hides a tool from the model and lets the
  view call it, through the host, on the same server connection, with the same credentials.
- **`ui/update-model-context`** lets the view tell the model what changed. Support is
  optional, and the host may hold the update until the next user message.
- **Hosts differ.** Which of them render views, what their sandbox allows, and how large a
  tool result may be are theirs to decide and change often, so the design does not
  depend on any one host's behavior.

### The view has to be the real frontend, without its own connection

The agent API already rules out "a standalone semantic renderer" of the snapshot. It would
duplicate every element's rendering and could only ever approximate the app. So the view
runs Streamlit's own frontend.

That frontend normally loads its bundle, media, and WebSocket from the app's origin. A
chat host's sandbox can reach none of them with the user's credentials. The bundle does
not need them: every release of Streamlit publishes the same files to static assets that
need no credentials, such as `https://app.snowflake.com/static/streamlit/1.68.0/`.
Where an app's origin requires authentication, nothing in a chat host can supply it. In
Streamlit in Snowflake, for example, the host page posts a token into the app's frame.
The one channel that already carries an identity is the host's proxied tool call on the
model's MCP connection.
The view therefore has to talk to the session through tool calls only.

### Use cases

1. **Show me what you found.** After answering "why did net revenue fall?", the model shows
   the app at the filters it used. The user sees the real chart and table, not a summary.
2. **Let me ask for a change.** The user looks at the chart and asks the model for another
   quarter. The model changes the filter with `interact` and shows the app again, and the
   new view has the updated widgets and chart.
3. **Check the model's steps.** While the views stay on screen, each keeps the app as it
   was when it opened, normally right after the model showed it, so the user can follow
   how the filters the model set led to the answer.

## Proposal

### Turning it on

```toml
# .streamlit/config.toml
[server]
enableAgentApi = true
enableAgentMcpApps = true
```

`server.enableAgentMcpApps` is `false` by default, which turns the feature off. When it is
`true`, the MCP endpoint lists the tools in the next section and serves the view resource.
It follows the agent API's rules: it requires `server.enableAgentApi`, it belongs to the
deployment, and `st.set_option` cannot change it. With `server.enableAgentApi` off, the
MCP endpoint refuses every request with `not_available`, so `server.enableAgentMcpApps`
has no effect: Streamlit starts normally and logs a warning that the setting needs
`server.enableAgentApi`, as it does for other options that have no effect. The view
loads nothing from the app's origin, so no address of the app is needed. The option is
experimental, like the agent API, and may change or be removed.

`server.agentViewAssetsUrl` names where the view loads Streamlit's frontend from. It is
empty by default, which means the static assets of the running version on Snowflake's
CDN. A deployment that cannot reach the CDN, or runs a build the CDN does not have, such
as a nightly or a local build, points it at its own copy of the files, which must be
served with `Access-Control-Allow-Origin: *`: the view's requests come from the host's
sandbox origin, which is host-specific or `null`, so a list of allowed origins does not
work. The URL must use `https`, because a chat host served over `https` blocks scripts
from a plain `http` origin as mixed content. Only a loopback host (`localhost`,
`127.0.0.1`, or `[::1]`) may use `http`, for local development with hosts that allow
it. The URL must not contain credentials, a query string, or a fragment. Streamlit
refuses to start with any other value.

The setting, not the connecting client, decides the tool list. The MCP revision
`2026-07-28` forbids a tool list that varies by connection, and the endpoint is stateless.
So hosts without MCP Apps support see the tools too, and the text of each result says what
the tool did, so the model can tell the user when the view is not displayed.

### The tools

All are in addition to `interact` and `get_data`, which are unchanged except that they are
marked `visibility: ["model"]`, so a host does not let a view call them.

#### `show_view`

```text
show_view(session_id)
```

- **Model-visible.** It names an agent session the caller's identity created, as
  `get_data` does, and shows it. The description tells the model to use it after `interact`
  when the user would benefit from seeing the app, and that it changes nothing in the
  session.
- **Linked to the view.** `_meta.ui.resourceUri` is `ui://streamlit/view`. A host with MCP
  Apps support renders the view when the tool is called. The view reads `session_id` from
  the tool's input, so nothing app-authored passes through the tool's result.
- **The result is fixed Streamlit text**: "The app is shown to the user, if their client
  displays apps. The user can look at it but not change it." The server cannot tell
  whether the host rendered the view, so the text does not claim it. A host that does not
  render views shows only that text.
- **`readOnlyHint: true`.** The call runs no app code. The view shows the session's last
  result without rerunning it, as [How the view attaches](#how-the-view-attaches) explains.
- **Errors** are the agent API's: `unknown_session` for a session that does not exist, has
  expired, or belongs to another identity. `show_view` cannot restart a session, so the
  model starts a new one with `interact` and shows that. While the setting is off, the
  tool is not listed and a call names an unknown tool.

#### App-only tools

Two tools have `visibility: ["app"]`, so a host that supports MCP Apps hides them from
the model. A client without that support lists them like any other tool, so each
description says that the view uses it and the model does not call it. The view calls
them through the host. Each checks the session against the caller's identity, as
`show_view` does:

- **`view_load(session_id, cursor)`** returns the messages that show the session as it is
  now. A large session comes in several results, each with the `cursor` of the next, and
  the last has none. The view calls it when it opens and never again, so it is a snapshot
  of the session when the view opened.
  A cursor belongs to the run the load started from: if a run of the session finishes
  between two results, the next call is refused and the view shows the error, so it never
  mixes two runs. A password `st.text_input` comes back empty, because the agent API never
  reports a password.
- **`view_media(session_id, name, part)`** returns one image, audio or video file of the
  session, which the view cannot fetch because nothing in the host serves the app's
  `/media/` paths. Large files come in parts: `part` defaults to the first, and each
  result reports its `part` and the number of `parts`, so the view asks for the rest
  until it has them all.

The MCP endpoint cannot enforce `visibility`, because the host does. A host that ignores it
lets the model call these tools, and the model already holds the session. See
[Security](#security).

### The view resource

`ui://streamlit/view` is a small HTML document that loads Streamlit's frontend. It is the
same document for every app, served by `resources/read`, contains no app content, and
changes only with Streamlit's version and the assets URL.

- **Declared metadata:** `resourceDomains` and `connectDomains` both list the origin of
  the assets URL and the host of the default map's tiles, so the frontend can load and
  fetch its files and the map its tiles. There are no `frameDomains` and no
  `permissions`. `prefersBorder` is `true`, so the host marks the boundary between the
  chat and the app.
- **What the document does:** it loads the frontend's script and stylesheet from the
  assets URL. The frontend, which loads its other files from there on demand as it does
  in a browser, completes the MCP Apps handshake, reads the session from the tool's
  input, and runs with a transport that uses `view_load` instead of a WebSocket. It
  disables the app's widgets, because the view is read-only. Media comes through `view_media`.

### How the view attaches

1. **Loading.** The view's `view_load` calls return the messages the session already
   holds for its snapshot, with the session's current widget values. Nothing reruns, so
   the view shows the model's last result exactly.
2. **The snapshot is taken when the view opens**, at its first `view_load`, not when the
   model calls `show_view`. The two are normally moments apart. If the host mounts the
   view late, or the model finishes another `interact` before the view loads, the view
   shows that newer state. `show_view` is not bound to a run of the session.
3. **A view stays as it was.** The view receives nothing after it loaded. When the model
   calls `interact` again, or shows another view, earlier views in the chat keep what they
   showed, and only a view shown afterwards has the new state. The conversation then reads
   as a history of what the app looked like when each view opened. Timers, such as
   `st.fragment(run_every=...)`, do not run in a view. A host that renders a view again,
   for example when the chat reloads, loads the session as it is then.
4. **The user cannot change the app.** The view only shows the session. Its widgets are
   disabled, and nothing the user does in it reaches the session.

A session can have any number of views, and the server keeps nothing for them: each
`view_load` reads the session as it is. A view that is open does not keep the session
alive, so a session ends after `server.agentSessionTTL` as any agent session does, and the
view then keeps showing what it loaded. Only media the view has already fetched stays
available. A file can go away while the session is still active, because a later
`interact` that replaces an image prunes the old file, and a slow view may not have
fetched it yet. Its media requests also fail once the session is gone. A media element
whose file could not be fetched shows the browser's broken-image or media-error state.

The view shows the agent session's identity, not the user's: `st.user` is whatever the
agent session has, which is anonymous unless a proxy maps identity into the agent API.
Signing the agent in is the agent API's follow-up #10.

Because the view is read-only, only the model's `interact` calls change the session, so
the model never needs a report of changes made in the view.

### What the user sees

- **The app inside the chat**, as Streamlit's frontend in embedded mode, with the app's own
  theme. Widgets are shown, and disabled.
- **A frame that fits the app.** The view tells the host the height of its content with
  `ui/notifications/size-changed`, and the host decides how tall the frame is and whether
  it scrolls. A view does not change after it loaded, so it does not push the chat around
  later. An expand control that asks for full screen is a follow-up.
- **Maps with a raster basemap.** The sandbox does not let the view start the web worker
  that decodes vector map tiles, so the default basemap of `st.map` and `st.pydeck_chart`
  is drawn from raster tiles of the same Carto style. A map with a basemap from another
  provider needs that provider's host declared, which this version does not do.
  `st.plotly_chart` map traces (`scatter_map`, `choropleth_map`, `density_map`, and the
  `*mapbox` traces Streamlit rewrites to them) are not covered. Plotly draws both their
  basemap and their data through MapLibre, which needs the blocked worker, so they
  degrade and are expected to show an empty map.
- **Elements the sandbox blocks fail in place.** The host's sandbox blocks some things a
  browser allows, and the rest of the app keeps working. In the first release this
  covers `st.graphviz_chart`, which needs WebAssembly; custom components, which load
  their own frames and scripts from the app's origin; and `st.file_uploader`, `st.login`,
  and page navigation, which need paths the view does not have. They fail as they would in
  a browser that blocks them. A note in their place is a follow-up.
- **External links may not open.** Markdown links, `st.link_button`, and link cells of
  `st.dataframe` open a new tab or window. A host whose sandbox does not allow popups
  blocks that without a message, so a click does nothing. The view does not route links
  through the host's `ui/open-link` in v1.
- **Large media files load slowly.** A media file comes in parts of about 750 KB, one
  tool call each, so a large video or audio file takes many calls before it plays.
- **Lazy dataframes show their first rows.** A lazy `st.dataframe` shows the rows it sent
  with the page. In v1, scrolling or sorting it cannot fetch more rows, because that
  request needs the session and the read-only view drops it. Rows past the first chunk
  show loading cells for up to two minutes, the frontend's timeout for a chunk request,
  and then "Failed to load data" error cells. This is a known limitation
  ([open question 8](#open-questions)).
- **A clear note** when the session has expired and the view needs it for something it did
  not load yet, such as a media file. The model starts a new session with `interact` and
  shows that.
- **An error instead of a blank frame.** If the frontend's files fail to load, the view
  shows a short static note that names the assets URL, which points at a missing build
  or a host that blocks the URL. If the host keeps failing the view's `view_load` calls,
  for example because a result is over its size limit, the view stops after five
  attempts in a row and shows the connection error.

Accessibility: the view's document starts with the title `Streamlit`, and the frontend
replaces it with the app's page title, as it does in a browser. The notice that the
session has ended is announced to screen readers.

### Platforms and embedding

The view reaches the app only through the MCP connection, so it works wherever the model
can reach the MCP endpoint:

- **Local apps** work with hosts that run on the user's machine. Hosted chat apps cannot
  reach a local MCP endpoint at all.
- **Deployed apps** need nothing beyond what the MCP endpoint needs, plus a view that can
  reach the assets URL. The host's sandbox, not the server, loads the files, so a server
  without internet access works when the host's machine has it.
- **SiS** works where its MCP endpoint is reachable, because every request from the view
  carries the MCP connection's credentials and none needs the token SiS posts into its own
  frame.
- **Multiple replicas** need session affinity for the MCP endpoint already, and the view's
  calls are MCP calls for the same session, so they need nothing more.

### Which clients render the view

MCP Apps is an optional extension. The
[client support matrix](https://modelcontextprotocol.io/extensions/client-matrix) lists
Claude (web and Desktop), VS Code GitHub Copilot, Microsoft 365 Copilot, Goose, ChatGPT,
Cursor, Postman, MCPJam, and Archestra.AI among the clients that support it, and some
entries are partial. The matrix is community-maintained and changes, so check it, and each
host's own sandbox, before promising a client. Cursor currently shows the view only for
servers in the user's global MCP configuration, not for servers configured per project.
A client without support ignores the view's metadata and uses the tool's text result,
which is why `show_view` always returns text.

### Security

What is new is that a chat host's view reads an agent session's messages. It sends nothing
into the session.

- **Opt-in.** Nothing changes until an author sets `server.enableAgentMcpApps`, and
  `st.set_option` cannot set it.
- **No new credential.** Every request is an MCP tool call, authenticated as the MCP
  connection is. There is no token, no extra endpoint, and no WebSocket to protect.
- **Read-only.** The view receives the messages a browser session of that app receives and
  has no tool that changes the session. `interact` and `get_data` are marked
  `visibility: ["model"]`, so a host that follows the MCP Apps rules refuses them to the
  view. A host that ignores visibility lets the view call them, and the model holds the
  same session through `interact` already. Password inputs are replayed empty, and so
  are the server's script path and installation IDs, which the frontend only hashes,
  for metrics and to tell apps apart. Streamlit's page profile telemetry and the agent
  API's per-element descriptions are not replayed. Hosts can log tool results.
- **App-authored scripts can post chat messages as the user. This is a known risk that
  needs explicit security sign-off.** Scripts in app content, such as `st.html` with
  `unsafe_allow_javascript` or `st.markdown` with `unsafe_allow_html`, run in the view's
  frame as in a browser. A script there can post every MCP Apps message the view can,
  including `ui/message` and `ui/update-model-context`. The MCP Apps spec tells hosts to
  add a `ui/message` to the conversation with the role it names and leaves asking the
  user optional. A conforming host can therefore put app-authored text into the chat as
  a `role: "user"` message. `ui/update-model-context` puts app-authored text into the
  model's context in the same way, without a message the user sees. That is not the
  same as app content in an `interact` result: the model reads a tool result as
  untrusted data, but a user message as the user's instruction. Mitigations are a host
  setting that asks the user before a view's message or context update is sent, and a
  possible follow-up that stops app scripts from running in the view
  ([open question 7](#open-questions)).
- **Little loads from outside.** The view declares the origin of the assets URL and the
  default basemap's host, so the host's policy lets it load from nothing else. The
  frontend comes from the version-pinned path of the assets URL, which Streamlit's
  release process publishes, as a browser's `index.html` would load it from the server.
  Snowflake's CDN receives the viewer's IP address and the requested Streamlit version
  when the view loads. When the app draws the default basemap, Carto receives the
  viewer's IP address and the requested tile URLs. A deployment that distrusts the CDN
  sets `server.agentViewAssetsUrl` to its own copy.
- **Media by file ID.** `view_media` serves a media file by its ID, the lookup that the
  app's `/media/` paths and `get_data` use. It does not check which session holds the
  file, and a file's ID is derived from its content, so a caller can name only a file it
  already knows.
- **Tool results stay untrusted.** The view tools' text is Streamlit's own, and the
  model reads app content in tool results only through `interact` and `get_data`. App
  scripts that post `ui/message` or `ui/update-model-context` are the exception
  described above.

### Rollout

The first version lands as five pull requests, which merge in order:

1. **Specs.**
2. **Server.** The setting, resources support in the MCP endpoint, `show_view`,
   `view_load`, `view_media`, and the view document.
3. **Bridge.** The connection that loads the session through the host.
4. **View.** The frontend's start as a view, its media, the session-ended notice, and the
   end-to-end tests.
5. **Maps.** The raster basemap.

The setting is experimental and off by default, so a merged step changes nothing for
anyone who has not set it. The view is announced in a release once all five have merged,
so no release promises tools whose view cannot render. Follow-ups, each on its own: the
expand control, notes in place of elements the view cannot show, and paths for uploads,
login and navigation.

End-to-end tests drive a stub host page that implements the MCP Apps host side (a sandbox
frame with the host's default CSP, the handshake, and tool proxying) in Playwright, since
CI has no chat host. They cannot load the CDN, which has only released frontends and not
the pull request's code. CI builds the frontend once more with the flags of the CDN's
build, serves it with CORS, and points `server.agentViewAssetsUrl` at it, as the
[tech spec](./tech-spec.md#the-assets-url) describes. A manual pass uses the hosts that
support MCP Apps at the time ([open question 1](#open-questions)).

## Key design decisions

### What the view shows

**Option 1: The real frontend, loaded from the version's static assets and talking to the session through tool calls** ✅ PREFERRED

- Pros: It is the app, with its elements, theme, and interactions as authored. It needs no
  address, nested frame, or credential beyond the MCP connection, so it works where the
  app's origin requires authentication. The view document is a few kilobytes and the
  release build produces nothing new. Only CI's end-to-end tests build the frontend a
  second time, with the CDN's flags (see [Rollout](#rollout)). The frontend's own lazy
  loading brings in each library when an element needs it, so no list of libraries,
  loader, or asset tool is needed. Browser and view run the same frontend code from the
  same release.
- Cons: The frontend needs a second transport, and elements that load from the app's
  origin or need WebAssembly or a web worker cannot render in the host's sandbox. A view
  does not update after it loaded, so an app that changes on its own, such as a timer,
  shows one moment. The view depends on a CDN and on the host honoring the declared
  domains, and a build the CDN does not have needs `server.agentViewAssetsUrl`. Cursor
  honors the domains for scripts, modules, styles, fonts, images and `fetch`.

**Option 2: The real frontend, packaged into the view document**

This is the design of [#18262](https://github.com/streamlit/streamlit/pull/18262).

- Pros: The view needs no outside host, and works with every host that allows inline
  scripts, whether or not it honors declared domains.
- Cons: A second Vite build that rewrites the frontend's lazy imports, a list of vendor
  libraries with loaders for them, fonts and images, and a tool that serves them in parts.
  The document is about 5 MB and is parsed every time a view mounts.

**Option 3: The real frontend in a nested frame at the app's address, with its own WebSocket**

- Pros: The frontend runs unchanged on its own origin, with every element.
- Cons: Every request from the frame needs credentials a chat host cannot provide, which
  rules out SiS and other authenticated deployments. It needs an address the author
  configures, a host that allows nested frames, and a token to attach.

**Option 4: A standalone renderer of the snapshot in the view**

- Pros: No frontend bundle, no transport, and it works with the host's strictest policy.
- Cons: The parent spec rules it out: a second renderer for every element that can only
  approximate the app, with no interaction beyond what the agent API exposes.

### Which tool carries the view

**Option 1: A separate `show_view` tool** ✅ PREFERRED

- Pros: The model decides when the user needs the app, so a long task does not render a
  view per call. `interact` and `get_data` stay as they are.
- Cons: A third tool in the list for every client, whether or not it renders views.

**Option 2: `_meta.ui` on `interact`**

- Pros: No new tool, and every result shows the view.
- Cons: A host renders a view for each call. Six calls give six views of one session, and
  the model cannot choose.

### Whether the user can change the app in the view

**Option 1: Read-only, with the widgets disabled** ✅ PREFERRED

- Pros: No tool that changes the session, no busy rule, no report of the user's changes
  to the model, and no question of what the user's change means while the model works.
  The first version is smaller and cannot surprise the model.
- Cons: The user must ask the model for every change.

**Option 2: The view sends the frontend's own messages through `view_send`**

- Pros: The view can do everything a browser can, including what the agent API cannot
  drive, such as selecting dataframe rows. No translation between the frontend's widget
  IDs and the agent API's keys, and no full snapshot per click.
- Cons: One more app-only tool, a busy rule, a way to tell the model what changed, and
  values that skip the agent API's own checks, as a browser's do. It is a follow-up.

**Option 3: The view calls `interact`**

- Pros: No new tool, and the agent API's value checks apply.
- Cons: The view is limited to what the agent API can drive. Each click waits for the run
  and returns a full snapshot that `view_load` already delivers, and the view would need
  the agent API's key mapping.

### How the view loads

**Option 1: Replay the messages the session already holds** ✅ PREFERRED

- Pros: The view matches the model's last run exactly, and nothing reruns, so no side
  effect runs twice. The session already keeps these messages to build its snapshot, so
  nothing new is stored.
- Cons: The replay carries each widget's current value, so the server must set it on the
  widget messages, as it does for a widget the app sets from code. Widgets whose messages
  have no settable value show their defaults.

**Option 2: Rerun the script on attach, without callbacks**

- Pros: Needs nothing stored beyond what the session has. It is the same first run an
  agent session gets.
- Cons: Side effects in the script run again, and so does a `run_every` fragment's first
  run. The user sees what the script produces now, which may differ from the model's last
  result if the data moved.

## Out of scope

- **Changing the app in the view.** The widgets are disabled. A later version can add
  `view_send` to apply the frontend's own messages, with a rule for the model's runs and
  a report of the user's changes to the model, and `ui/update-model-context` where hosts
  support it.
- **Showing `get_data` results or other tools in a view.** Only a session has a view.
- **The user's own identity in the view.** It follows agent sign-in
  ([follow-up #10](../2026-08-28-agent-app-interface/product-spec.md#follow-ups)).
- **Theming the view from the host's context.** The app keeps its own theme.
- **A view that follows the session**, and a view that survives a chat reload past the
  session's lifetime.
- **Uploads, login, page navigation, and custom components in the view.** Each needs its
  own path through tool calls and can follow once the view ships.
- **Messages from the view to the chat**, such as an "ask about this chart" control that
  sends `ui/message`. Streamlit's view sends none, though app scripts can, see
  [Security](#security).
- **Hosts' own approval flows for views and tools**, which are theirs to define.
- **Usage counters for views**, such as whether a view was shown and attached. They need
  new agent API usage fields and their own sign-off, and can follow.
- **Other MCP Apps content types** than `text/html;profile=mcp-app`.
- **WebMCP.** It is a separate spec and does not depend on this one.

## Open questions

1. **Does the view work in each host's sandbox?** Cursor's honors the declared domains for
   scripts, modules, styles, fonts, images and `fetch`, and blocks `blob:` workers,
   `eval`, and WebAssembly. Other hosts may ignore the declaration, restrict it, or not
   support it, and their tool result size limits need checking by hand, as does whether
   their sandbox allows popups, which external links need.
2. **Should a view follow the session?** A view is a snapshot, so it never shows a later
   state of the app. A view that follows the model's changes would show timers and
   `run_every` fragments, but the earlier views in the chat would change with it.
3. **Should a disabled widget say why?** The widgets look as they do when the app is
   disconnected. A note that the model changes the app would tell the user what to do.
4. **Which widgets need their value set on replay?** The replay sets the value for widgets
   whose message has a settable value. A widget with another shape would show its default
   until it is covered.
5. **Which versions does the CDN have?** Releases are published there. Nightly builds and
   release candidates are not, so their users set `server.agentViewAssetsUrl`. A fallback
   to the latest release would hide a version mismatch between the frontend and the server,
   so the view does not do it. A source or editable install reports the version in
   `lib/pyproject.toml`, which is the last release, so it loads that release's frontend
   against its own, possibly newer, protos unless the option is set.
6. **Does `show_view` earn a place in every tool list?** The MCP Apps spec says servers
   should check the client's `io.modelcontextprotocol/ui` capability before registering UI
   tools. The revision rule against a per-connection tool list rules that out, so the tools
   are always listed, and a client without support gets only the text result.
7. **Is the `ui/message` and `ui/update-model-context` risk acceptable for v1?** App
   scripts in the view can post a message that a conforming host adds to the chat as
   the user's, or text it adds to the model's context, see [Security](#security). This
   needs a decision by the maintainers and a security sign-off: accept it with the
   host's consent setting as the mitigation, or stop app scripts from running in the
   view, which would also break apps whose HTML needs them. Until this is resolved, the
   spec is not an approved contract, and the view is not announced.
8. **What should a lazy dataframe show in the view?** Rows past its first chunk show
   loading cells and then error cells, see [What the user sees](#what-the-user-sees). A
   labeled preview that turns off scrolling past the loaded rows and sorting, or a note
   that the view shows only the first rows, would be clearer. It is not part of v1.

## Checklist

| Item                       | ✅ or comment                                                                                                                                                                                                                                                |
| -------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Works on SiS, Cloud, etc?  | ⚠️ Wherever the MCP endpoint is reachable, since the view uses only the MCP connection. Each host's sandbox decides which elements render ([open question 1](#open-questions)).                                                                             |
| No breaking API changes    | ✅ Additive: two config options, three MCP tools, and one resource. No `st.*` changes. With the setting off, nothing changes for the MCP endpoint, the agent API, or browsers.                                                                               |
| No new dependencies        | ✅ None. The endpoint is written by hand, as the MCP endpoint spec decided, and the view reuses the frontend's published files.                                                                                                                              |
| Metrics collected          | None in v1. Usage counters for views are a follow-up, see [Out of scope](#out-of-scope).                                                                                                                                                                    |
| Any security/legal impact? | ⚠️ See [Security](#security). The view reads an agent session's messages, authenticated as the MCP connection, and cannot change the session. App scripts in it can post chat messages, which needs security sign-off ([open question 7](#open-questions)). |
| Any docs changes needed?   | A guide to showing an app in a chat: the setting, which hosts support it, the identity limit, and the elements the view cannot show. The MCP endpoint docs gain `show_view` and the resource.                                                               |
