---
author: raethlein
created: 2026-12-07
---

# MCP Apps view for Streamlit apps

## Summary

[MCP Apps](https://modelcontextprotocol.io/extensions/apps/overview) lets an MCP tool
declare an HTML UI that the chat application renders in a sandboxed frame inside the
conversation. This spec adds one model-visible tool, `show_view`, to the
[MCP endpoint](../2026-10-15-agent-app-mcp-endpoint/product-spec.md). When a chat host
supports MCP Apps, the tool shows the user the real Streamlit app in the chat, attached
to the agent session the model is driving. The model's `interact` calls update the view
as they happen, and what the user does in the view is part of the same session. All of the
view's traffic travels as tool calls over the model's MCP connection, so the view needs no
address or credentials of its own. Hosts without MCP Apps support see a text-only tool,
and apps that do not opt in see no change. It is the reverse of the
[WebMCP spec](https://github.com/streamlit/streamlit/pull/17593): that one brings an agent
to the app's page, this one brings the app into the agent's chat. The
[tech spec](./tech-spec.md) covers the implementation.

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
  table of the model's choosing. Charts, maps, and the author's own formatting are lost,
  and the user cannot adjust a filter and see the result.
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
chat host's sandbox can reach none of them with the user's credentials. Where an app's
origin requires authentication, as in Streamlit in Snowflake, where the host page posts a
token into the app's frame, nothing in a chat host can supply it. The one channel that
already carries an identity is the host's proxied tool call on the model's MCP connection.
The view therefore has to talk to the session through tool calls only.

### Use cases

1. **Show me what you found.** After answering "why did net revenue fall?", the model shows
   the app at the filters it used. The user sees the real chart and table, not a summary.
2. **Let me adjust it.** The user changes the quarter in the view. The model is told that
   the view changed, reads the new state, and continues from there.
3. **Watch the model work.** The model sets Region to Europe and the widgets change in the
   chat as it does, so the user can check the model's steps.

## Proposal

### Turning it on

```toml
# .streamlit/config.toml
[server]
enableAgentApi = true
enableAgentView = true
```

`server.enableAgentView` is `false` by default, which turns the feature off. When it is
`true`, the MCP endpoint lists the tools in the next section and serves the view resource.
It follows the agent API's rules: it requires `server.enableAgentApi`, it belongs to the
deployment, and `st.set_option` cannot change it. No address is needed, because the view
loads nothing from the app's origin.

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

Three tools have `visibility: ["app"]`, so the model never sees them. The view calls them
through the host. Each checks the session against the caller's identity, as `show_view`
does:

- **`view_poll(session_id, cursor)`** returns the session's messages after `cursor`,
  waiting briefly when there are none. The first call, without a cursor, returns everything
  the view needs to show the session as it is now.
- **`view_send(session_id, message)`** applies one user action from the view, such as a
  widget change, to the session.
- **`view_asset(name)`** returns the source of one of Streamlit's packaged frontend
  libraries, from a fixed list, so the view loads heavy chart libraries only when the
  session uses them.

The MCP endpoint cannot enforce `visibility`, because the host does. A host that ignores it
lets the model call these tools, and the model already holds the session. See
[Security](#security).

### The view resource

`ui://streamlit/view` is Streamlit's frontend built for the view. It is the same document
for every app, served by `resources/read`, contains no app content, and changes only with
Streamlit's version.

- **Declared metadata:** no `connectDomains`, `resourceDomains`, or `frameDomains`, and no
  `permissions`. The view loads nothing outside itself. `prefersBorder` is `true`, so the
  host marks the boundary between the chat and the app.
- **What the document does:** it completes the MCP Apps handshake, reads the session from
  the tool's input, and runs the frontend with a transport that uses `view_poll` and
  `view_send` instead of a WebSocket. Media, fonts, and heavy chart libraries come through
  `view_asset`.

### How the view attaches

1. **Catching up.** The view's first `view_poll` returns the messages the session already
   holds for its snapshot, with the session's current widget values. Nothing reruns, so
   the view shows the model's last result exactly.
2. **The model's calls show up.** An `interact` call runs in the session as it does today,
   and its messages also go to the view's next `view_poll`, so the widgets change in the
   chat as the model acts.
3. **The user's input counts.** A widget change in the view reaches the session through
   `view_send`, as it would from a browser. The next `interact` call from the model runs
   against the session as the user left it.
4. **One writer at a time.** `view_send` follows the same rule as `interact`: one run in
   flight per session. A user action during the model's run is refused with
   `session_busy`, and the view retries it once the run ends.

A session has at most one viewer. A first `view_poll` from a new view replaces the old
one, whose next poll returns a terminal state that says the view moved. A viewer ends when
it stops polling for longer than a short timeout. After that the session is a plain agent
session again and ends after `server.agentSessionTTL`. Polling counts as use, so a session
the user is looking at does not expire under them, and a closed chat leaves it to expire.

The view shows the agent session's identity, not the user's: `st.user` is whatever the
agent session has, which is anonymous unless a proxy maps identity into the agent API.
Signing the agent in is the agent API's follow-up #10.

### Keeping the model informed

The server records which changes came from the view. The model's next `interact` result
for the session says, in fixed Streamlit text, that the user changed the app since the
model's last call, and the snapshot shows the current state. This works in every host,
because it needs nothing from the host. A model that never calls again sees no change,
which is the same as any browser user changing an app the model is not watching.

Where the host supports `ui/update-model-context`, the view also sends a fixed notice when
a user's run settles: the view for session `s_7f3a` has changed, and `interact` with only
that `session_id` reads it. The notice carries no widget names or values. Those are app
content, which the model should read only through the tool whose results are marked
untrusted.

### What the user sees

- **The app inside the chat**, as Streamlit's frontend in embedded mode, with the app's own
  theme.
- **A fixed starting height with an expand control** that asks the host for full screen
  where it supports `ui/request-display-mode`. Streamlit pages vary in height, and a view
  that resizes itself to its content would push the chat around, so how tall the frame is
  and how it grows is for the design review.
- **A short note in place of an element the view cannot show.** The host's sandbox blocks
  some things a browser allows. The rest of the app keeps working. In the first release
  this covers:
  - `st.graphviz_chart`, which needs WebAssembly
  - custom components, which load their own frames and scripts from the app's origin
  - `st.file_uploader`, `st.login`, and page navigation, which need paths the view does not
    have yet
- **A clear dead state** when the session has expired or moved to a newer view: the app is
  replaced by a short message and the model's next `show_view` starts again. The view never
  presents a stale app as live.

Accessibility: the view's document has a `title` that names the app, the expand control is
a button with an accessible name on the keyboard path, and the dead-state message and the
unsupported-element notes are text the screen reader announces.

### Platforms and embedding

The view reaches the app only through the MCP connection, so it works wherever the model
can reach the MCP endpoint:

- **Local apps** work with hosts that run on the user's machine. Hosted chat apps cannot
  reach a local MCP endpoint at all.
- **Deployed apps** need nothing beyond what the MCP endpoint needs.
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

What is new is that a chat host's view sends user actions into an agent session and reads
its messages.

- **Opt-in.** Nothing changes until an author sets `server.enableAgentView`, and
  `st.set_option` cannot set it.
- **No new credential.** Every request is an MCP tool call, authenticated as the MCP
  connection is. There is no token, no extra endpoint, and no WebSocket to protect.
- **No broader than a browser.** The view receives the messages a browser session of that
  app receives, and `view_send` gives it the authority a browser has over its own session.
  It does not get the agent API's value checks, because it carries the frontend's own
  messages, which the server validates as it does for any browser. The model holds the same
  session through `interact` already.
- **Nothing loads from outside.** The view declares no domains, so it can fetch nothing but
  tool results. `view_asset` serves only Streamlit's own packaged files, by name from a
  fixed list.
- **Results stay untrusted.** The tools' text is Streamlit's own, the update to the model's
  context carries no app content, and the model reads app content only from `interact`.

### Rollout

Three steps, each shipping on its own. A step's tools are listed only once it has shipped.

1. **Attach.** The setting, resources support in the MCP endpoint, `show_view`,
   `view_poll`, `view_send`, the replay, one viewer per session, the dead states, and the
   change report in `interact`. The view renders text, widgets, metrics, and dataframes.
   This is the first step worth releasing.
2. **Charts and media.** `view_asset` for heavy chart libraries, fonts, and media.
3. **Close the loop.** The model-context update where hosts support it, the expand control,
   sizing, and the unsupported elements that can get a path.

End-to-end tests drive a stub host page that implements the MCP Apps host side (a sandbox
frame with the host's default CSP, the handshake, and tool proxying) in Playwright, since
CI has no chat host. A manual pass uses the hosts that support MCP Apps at the time
([open question 1](#open-questions)).

## Key design decisions

### What the view shows

**Option 1: The real frontend in the view, talking to the session through tool calls** ✅ PREFERRED

- Pros: It is the app, with its elements, theme, and interactions as authored. It needs no
  address, nested frame, or credential beyond the MCP connection, so it works where the
  app's origin requires authentication.
- Cons: The frontend needs a second transport, and elements that load from the app's
  origin or need WebAssembly cannot render in the host's sandbox. Updates arrive by
  polling, which feels less immediate than a WebSocket.

**Option 2: The real frontend in a nested frame at the app's address, with its own WebSocket**

- Pros: The frontend runs unchanged on its own origin, with every element.
- Cons: Every request from the frame needs credentials a chat host cannot provide, which
  rules out SiS and other authenticated deployments. It needs an address the author
  configures, a host that allows nested frames, and a token to attach.

**Option 3: A standalone renderer of the snapshot in the view**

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
- Cons: A host renders a view for each call. Six calls give six views on one session, and
  with one viewer per session, five of them go dead. The model cannot choose.

### How the user's actions reach the session

**Option 1: `view_send` carries the frontend's own message** ✅ PREFERRED

- Pros: The view can do everything a browser can, including what the agent API cannot
  drive, such as selecting dataframe rows. No translation between the frontend's widget
  IDs and the agent API's keys, and no full snapshot per click.
- Cons: One more app-only tool, and the values skip the agent API's own checks, as a
  browser's do.

**Option 2: The view calls `interact`**

- Pros: No new tool, and the agent API's value checks apply.
- Cons: The view is limited to what the agent API can drive. Each click waits for the run
  and returns a full snapshot that `view_poll` already delivers, and the view would need
  the agent API's key mapping.

### How the viewer catches up

**Option 1: Replay the messages the session already holds** ✅ PREFERRED

- Pros: The viewer matches the model's last run exactly, and nothing reruns, so no side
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

### How the model learns about the user's changes

**Option 1: The next `interact` result reports them, with the host's context update as an addition** ✅ PREFERRED

- Pros: Works in every host, including those without `ui/update-model-context`, and keeps
  app content in the tool whose results are marked untrusted.
- Cons: The model learns only when it next calls `interact`.

**Option 2: Only `ui/update-model-context` from the view**

- Pros: The model can learn before its next call.
- Cons: Optional for hosts, and some, such as Cursor, do not support it. Hosts may also
  hold it until the next user message.

## Out of scope

- **Showing `get_data` results or other tools in a view.** Only a session has a view.
- **The user's own identity in the view.** It follows agent sign-in
  ([follow-up #10](../2026-08-28-agent-app-interface/product-spec.md#follow-ups)).
- **Theming the view from the host's context.** The app keeps its own theme.
- **More than one viewer per session**, and a view that survives a chat reload past the
  session's lifetime.
- **Uploads, login, page navigation, and custom components in the view.** Each needs its
  own path through tool calls and can follow once the view ships.
- **Messages from the view to the chat**, such as an "ask about this chart" control that
  sends `ui/message`.
- **Hosts' own approval flows for views and tools**, which are theirs to define.
- **Other MCP Apps content types** than `text/html;profile=mcp-app`.
- **WebMCP.** It is a separate spec and does not depend on this one.

## Open questions

1. **Does the view work in each host's sandbox?** Cursor's allows inline scripts from tool
   results and blocks `eval`, WebAssembly, and direct requests. Other hosts' policies, tool
   result size limits, and handling of a frequent poll need checking by hand.
2. **How live does polling feel?** Every update is a round trip through the host. Slider
   drags and `run_every` fragments may need throttling, and a slow host may make the view
   lag behind the model.
3. **Should the widgets be disabled while the model's call runs?** `view_send` refuses
   actions during a run and retries them. Disabling the widgets, as the WebMCP spec does
   for the tab, would show the user why instead.
4. **Should the model-context update carry the snapshot?** Fixed text keeps app content out
   of the model's context until it asks, at the cost of one more call. Sending the
   snapshot saves the call, but puts app content where the model treats it as trusted.
5. **Which widgets need their value set on replay?** The replay sets the value for widgets
   whose message has a settable value. A widget with another shape would show its default
   until it is covered.
6. **Should a new viewer replace the old one?** It keeps a re-rendered view working after a
   chat reload, and kills an older view the user may still be looking at.
7. **Does `show_view` earn a place in every tool list?** The MCP Apps spec says servers
   should check the client's `io.modelcontextprotocol/ui` capability before registering UI
   tools. The revision rule against a per-connection tool list rules that out, so the tools
   are always listed, and a client without support gets only the text result.

## Checklist

| Item                       | ✅ or comment                                                                                                                                                                                                               |
| -------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Works on SiS, Cloud, etc?  | ⚠️ Wherever the MCP endpoint is reachable, since the view uses only the MCP connection. Each host's sandbox decides which elements render ([open question 1](#open-questions)).                                              |
| No breaking API changes    | ✅ Additive: one config option, four MCP tools, one resource, and a note in `interact` results after a user change. No `st.*` changes. With the setting off, nothing changes for the MCP endpoint, the agent API, or browsers. |
| No new dependencies        | ✅ None. The endpoint is written by hand, as the MCP endpoint spec decided, and the view reuses the frontend's existing libraries.                                                                                            |
| Metrics collected          | The agent API's counts gain whether a view was shown and attached, without content.                                                                                                                                          |
| Any security/legal impact? | ⚠️ See [Security](#security). A chat host's view reads an agent session's messages and sends user actions into it, authenticated as the MCP connection.                                                                     |
| Any docs changes needed?   | A guide to showing an app in a chat: the setting, which hosts support it, the identity limit, and the elements the view cannot show. The MCP endpoint docs gain `show_view` and the resource.                               |
