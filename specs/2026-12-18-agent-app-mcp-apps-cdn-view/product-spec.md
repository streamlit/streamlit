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
supports MCP Apps, the tool shows the user the real Streamlit app in the chat, attached
to the agent session the model is driving. The model's `interact` calls update the view
as they happen. The first version is read-only: the user sees the app, with its widgets
disabled, and changes it only by asking the model. All of the
view's traffic travels as tool calls over the model's MCP connection, so the view needs no
address or credentials of its own. The view's code is Streamlit's published frontend,
which the view loads from the static assets of the running Streamlit version. Hosts without MCP Apps support see a text-only tool,
and apps that do not opt in see no change. It is the reverse of the
[WebMCP spec](https://github.com/streamlit/streamlit/pull/17593): that one brings an agent
to the app's page, this one brings the app into the agent's chat. The
[tech spec](./tech-spec.md) covers the implementation. This spec is an alternative to
[MCP Apps view for Streamlit apps](../2026-12-07-agent-app-mcp-apps/product-spec.md), which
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
  tool result may be are theirs to decide and change often, so this spec names none.

### The view has to be the real frontend, without its own connection

The agent API already rules out "a standalone semantic renderer" of the snapshot. It would
duplicate every element's rendering and could only ever approximate the app. So the view
runs Streamlit's own frontend.

That frontend normally loads its bundle, media, and WebSocket from the app's origin. A
chat host's sandbox can reach none of them with the user's credentials. The bundle does
not need them: every release of Streamlit publishes the same files to static assets that
need no credentials, such as `https://app.snowflake.com/static/streamlit/1.68.0/`. Where an app's
origin requires authentication, as in Streamlit in Snowflake, where the host page posts a
token into the app's frame, nothing in a chat host can supply it. The one channel that
already carries an identity is the host's proxied tool call on the model's MCP connection.
The view therefore has to talk to the session through tool calls only.

### Use cases

1. **Show me what you found.** After answering "why did net revenue fall?", the model shows
   the app at the filters it used. The user sees the real chart and table, not a summary.
2. **Let me ask for a change.** The user looks at the chart, asks the model for another
   quarter, and watches the widgets and chart update in the view.
3. **Watch the model work.** The model sets Region to Europe and the widgets change in the
   chat as it does, so the user can check the model's steps.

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
deployment, and `st.set_option` cannot change it. The view loads nothing from the app's
origin, so no address of the app is needed. The option is experimental, like the agent API,
and may change or be removed.

`server.agentViewAssetsUrl` names where the view loads Streamlit's frontend from. It is
empty by default, which means the static assets of the running version on Snowflake's
CDN. A deployment that cannot reach the CDN, or runs a build the CDN does not have, such
as a nightly or a local build, points it at its own copy of the files, which must be
served with CORS headers.

The setting, not the connecting client, decides the tool list. The MCP revision
`2026-07-28` forbids a tool list that varies by connection, and the endpoint is stateless.
So hosts without MCP Apps support see the tools too, and the text of each result says what
the tool did, so the model can tell the user when the view is not displayed.

### The tools

All are in addition to `interact` and `get_data`, which are unchanged except for the change
report in [Keeping the model informed](#keeping-the-model-informed).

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
- **The result is fixed Streamlit text**, such as "The app is shown to the user, for session
  s_7f3a." A host that does not render views shows only that text.
- **`readOnlyHint: true`.** The call runs no app code. The view shows the session's last
  result without rerunning it, as [How the view attaches](#how-the-view-attaches) explains.
- **Errors** are the agent API's: `unknown_session`, and `session_expired` once the session
  has ended. A call while the setting is off is refused as the disabled agent API is.

#### App-only tools

Two tools have `visibility: ["app"]`, so the model never sees them. The view calls them
through the host. Each checks the session against the caller's identity, as `show_view`
does:

- **`view_load(session_id, cursor)`** returns the messages that show the session as it is
  now. A large session comes in several results, each with the `cursor` of the next, and
  the last has none. The view calls it when it opens and never again, so it is a snapshot.
- **`view_media(session_id, name)`** returns one image, audio or video file of the
  session, which the view cannot fetch because nothing in the host serves the app's
  `/media/` paths. Large files come in parts.

The MCP endpoint cannot enforce `visibility`, because the host does. A host that ignores it
lets the model call these tools, and the model already holds the session. See
[Security](#security).

### The view resource

`ui://streamlit/view` is a small HTML document that loads Streamlit's frontend. It is the
same document for every app, served by `resources/read`, contains no app content, and
changes only with Streamlit's version and the assets URL.

- **Declared metadata:** `resourceDomains` lists the origin of the assets URL and the
  host of the default map's tiles. `connectDomains` lists the map host, which the map
  fetches from. There are no `frameDomains` and no `permissions`. `prefersBorder` is
  `true`, so the host marks the boundary between the chat and the app.
- **What the document does:** it loads the frontend's script and stylesheet from the
  assets URL. The frontend, which loads its other files from there on demand as it does
  in a browser, completes the MCP Apps handshake, reads the session from the tool's
  input, and runs with a transport that uses `view_load` instead of a WebSocket. It
  disables the app's widgets, because the view is read-only. Media comes through `view_media`.

### How the view attaches

1. **Loading.** The view's `view_load` calls return the messages the session already
   holds for its snapshot, with the session's current widget values. Nothing reruns, so
   the view shows the model's last result exactly.
2. **A view stays as it was.** The view receives nothing after it loaded. When the model
   calls `interact` again, or shows another view, earlier views in the chat keep what they
   showed, and only a view shown afterwards has the new state. The conversation then reads
   as a history of what the app looked like when the model showed it.
3. **The user cannot change the app.** The view only shows the session. Its widgets are
   disabled, and nothing the user does in it reaches the session.

A session can have any number of views, and the server keeps nothing for them: each
`view_load` reads the session as it is. A view that is open does not keep the session
alive, so a session ends after `server.agentSessionTTL` as any agent session does, and the
view then keeps showing what it loaded. Its media requests fail once the session is gone.

The view shows the agent session's identity, not the user's: `st.user` is whatever the
agent session has, which is anonymous unless a proxy maps identity into the agent API.
Signing the agent in is the agent API's follow-up #10.

### Keeping the model informed

The view is read-only, so the model's state of the session is always the session's
state. The model changes the app with `interact` and the view shows the result.

### What the user sees

- **The app inside the chat**, as Streamlit's frontend in embedded mode, with the app's own
  theme. Widgets are shown, and disabled.
- **A fixed starting height with an expand control** that asks the host for full screen
  where it supports `ui/request-display-mode`. Streamlit pages vary in height, and a view
  that resizes itself to its content would push the chat around, so how tall the frame is
  and how it grows is for the design review.
- **Maps with a raster basemap.** The sandbox does not let the view start the web worker
  that decodes vector map tiles, so the default basemap of `st.map` and `st.pydeck_chart`
  is drawn from raster tiles of the same Carto style. A map with a basemap from another
  provider needs that provider's host declared, which this version does not do.
- **A short note in place of an element the view cannot show.** The host's sandbox blocks
  some things a browser allows. The rest of the app keeps working. In the first release
  this covers:
  - `st.graphviz_chart`, which needs WebAssembly
  - custom components, which load their own frames and scripts from the app's origin
  - `st.file_uploader`, `st.login`, and page navigation, which need paths the view does not
    have yet
- **A clear note** when the session has expired and the view needs it for something it did
  not load yet, such as a media file: the model's next `show_view` starts again.

Accessibility: the view's document has a `title` that names the app, the expand control is
a button with an accessible name on the keyboard path, and the dead-state message and the
unsupported-element notes are text the screen reader announces.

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
servers in the user's global MCP configuration, not for servers configured per project. A client without
support ignores the view's metadata and uses the tool's text result, which is why
`show_view` always returns text.

### Security

What is new is that a chat host's view reads an agent session's messages. It sends nothing
into the session.

- **Opt-in.** Nothing changes until an author sets `server.enableAgentMcpApps`, and
  `st.set_option` cannot set it.
- **No new credential.** Every request is an MCP tool call, authenticated as the MCP
  connection is. There is no token, no extra endpoint, and no WebSocket to protect.
- **Read-only.** The view receives the messages a browser session of that app receives and
  has no tool that changes the session. The model holds the same session through
  `interact` already.
- **Little loads from outside.** The view declares the origin of the assets URL and the
  default basemap's host, so the host's policy lets it load from nothing else. The
  frontend comes from the version-pinned path of the assets URL, which Streamlit's
  release process publishes, as a browser's `index.html` would load it from the server.
  `view_media` serves only the session's own media files. A deployment that distrusts the
  CDN sets `server.agentViewAssetsUrl` to its own copy.
- **Results stay untrusted.** The tools' text is Streamlit's own, the model reads app content only from `interact`.

### Rollout

Three steps, each shipping on its own. A step's tools are listed only once it has shipped.

1. **Attach.** The setting, resources support in the MCP endpoint, `show_view`,
   `view_load`, and the replay. The view renders
   text, disabled widgets, metrics, and dataframes.
   This is the first step worth releasing.
2. **Frontend and media.** The view document that loads the frontend from the assets URL,
   `view_media`, and the raster basemap.
3. **Interactivity.** `view_send`, the report of the user's changes to the model, and the
   expand control, sizing, and the unsupported elements that can get a path.

End-to-end tests drive a stub host page that implements the MCP Apps host side (a sandbox
frame with the host's default CSP, the handshake, and tool proxying) in Playwright, since
CI has no chat host. A manual pass uses the hosts that support MCP Apps at the time
([open question 1](#open-questions)).

## Key design decisions

### What the view shows

**Option 1: The real frontend, loaded from static assets and talking to the session through tool calls** ✅ PREFERRED

- Pros: It is the app, with its elements, theme, and interactions as authored. It needs no
  address, nested frame, or credential beyond the MCP connection, so it works where the
  app's origin requires authentication.
- Cons: The frontend needs a second transport, and elements that load from the app's
  origin or need WebAssembly or a web worker cannot render in the host's sandbox. A view
  does not update after it loaded, so an app that changes on its own, such as a timer,
  shows one moment.

**Option 2: The real frontend in a nested frame at the app's address, with its own WebSocket**

- Pros: The frontend runs unchanged on its own origin, with every element.
- Cons: Every request from the frame needs credentials a chat host cannot provide, which
  rules out SiS and other authenticated deployments. It needs an address the author
  configures, a host that allows nested frames, and a token to attach.

**Option 3: The real frontend, loaded from the version's static assets** (this spec)

- Pros: The view document is a few kilobytes and the build produces nothing new. The
  frontend's own lazy loading brings in each library when an element needs it, so no
  list of libraries, loader, or asset tool is needed. Browser and view run the same files.
- Cons: The view depends on a CDN and on the host honoring the declared domains, and a
  build the CDN does not have needs `server.agentViewAssetsUrl`. Cursor honors the domains
  for scripts, modules, styles, fonts, images and `fetch`.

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
  sends `ui/message`.
- **Hosts' own approval flows for views and tools**, which are theirs to define.
- **Other MCP Apps content types** than `text/html;profile=mcp-app`.
- **WebMCP.** It is a separate spec and does not depend on this one.

## Open questions

1. **Does the view work in each host's sandbox?** Cursor's honors the declared domains for
   scripts, modules, styles, fonts, images and `fetch`, and blocks `blob:` workers,
   `eval`, and WebAssembly. Other hosts may ignore the declaration, restrict it, or not
   support it, and their tool result size limits need checking by hand.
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
   so the view does not do it.
6. **Does `show_view` earn a place in every tool list?** The MCP Apps spec says servers
   should check the client's `io.modelcontextprotocol/ui` capability before registering UI
   tools. The revision rule against a per-connection tool list rules that out, so the tools
   are always listed, and a client without support gets only the text result.

## Checklist

| Item                       | ✅ or comment                                                                                                                                                                                 |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Works on SiS, Cloud, etc?  | ⚠️ Wherever the MCP endpoint is reachable, since the view uses only the MCP connection. Each host's sandbox decides which elements render ([open question 1](#open-questions)).               |
| No breaking API changes    | ✅ Additive: two config options, three MCP tools, and one resource. No `st.*` changes. With the setting off, nothing changes for the MCP endpoint, the agent API, or browsers.                |
| No new dependencies        | ✅ None. The endpoint is written by hand, as the MCP endpoint spec decided, and the view reuses the frontend's published files.                                                               |
| Metrics collected          | The agent API's counts gain whether a view was shown and attached, without content.                                                                                                           |
| Any security/legal impact? | ⚠️ See [Security](#security). A chat host's view reads an agent session's messages, authenticated as the MCP connection. It cannot change the session.                                        |
| Any docs changes needed?   | A guide to showing an app in a chat: the setting, which hosts support it, the identity limit, and the elements the view cannot show. The MCP endpoint docs gain `show_view` and the resource. |
