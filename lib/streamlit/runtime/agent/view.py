# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2026)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Showing an agent session to the user in an MCP Apps host.

With ``server.enableAgentView`` on, the MCP endpoint also serves:

- ``show_view(session_id)``, a tool the model calls to show the user an agent
  session. Its ``_meta.ui.resourceUri`` names the view, so a host that supports
  MCP Apps renders the view in the conversation.
- ``view_poll(session_id, cursor)`` and ``view_send(session_id, message)``,
  app-only tools the view calls through the host. ``view_poll`` is how the view
  receives the session's messages, and ``view_send`` is how it sends the user's
  actions. The model never sees them.
- the view itself, ``ui://streamlit/view``.

Everything between the view and the session travels as tool calls on the
model's MCP connection, so the view needs no address or credentials of its own.
"""

from __future__ import annotations

import asyncio
import base64
import binascii
import json
import secrets
import time
from typing import TYPE_CHECKING, Any, Final, Literal, NamedTuple

from streamlit.logger import get_logger
from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.runtime.agent.errors import AgentRequestError

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
    from streamlit.proto.WidgetStates_pb2 import WidgetState
    from streamlit.runtime.agent.interaction import AgentSession
    from streamlit.runtime.app_session import AppSession

_LOGGER: Final = get_logger(__name__)

VIEW_TOOL_NAMES: Final = ("show_view", "view_poll", "view_send")
VIEW_RESOURCE_URI: Final = "ui://streamlit/view"
VIEW_MIME_TYPE: Final = "text/html;profile=mcp-app"

# How long a `view_poll` waits for a message before it answers with none, so
# the view asks again. Shorter than the request timeouts of MCP hosts.
POLL_WAIT_SECONDS: Final = 20.0

# How long a viewer may go without polling before the session stops keeping
# messages for it.
VIEWER_TIMEOUT_SECONDS: Final = 60.0

# A poll result stops taking messages once its encoded messages pass this many
# characters. The rest are in the next poll. One larger message is still sent
# alone.
MAX_POLL_CHARACTERS: Final = 4_000_000

# The most encoded message bytes the session holds for a viewer that has not
# collected them yet. A viewer further behind than this must start over.
MAX_PENDING_BYTES: Final = 64_000_000

# The `view_send` message types. They are what a browser sends to run the app
# and to interact with an element; the rest stay with the browser.
_VIEW_MESSAGE_TYPES: Final = frozenset(
    {"rerun_script", "stop_script", "backend_operation_request", "app_heartbeat"}
)

# Which widget state kinds can be pushed to a widget element's `value`.
_SCALAR_VALUE_KINDS: Final = frozenset(
    {"bool_value", "double_value", "int_value", "string_value"}
)
_ARRAY_VALUE_KINDS: Final = frozenset(
    {"double_array_value", "int_array_value", "string_array_value"}
)

_SHOW_VIEW_DESCRIPTION: Final = (
    "Shows the user the app, as it is in the session `session_id`, inside the "
    "conversation. Call it after `interact` when seeing the app helps the user, "
    "such as to check a chart or adjust a filter. It changes nothing in the "
    "session. What the user changes in the view is part of the same session, so "
    "your next `interact` call reports it. A client that cannot display apps "
    "shows nothing, and this tool says so in its result."
)
_VIEW_POLL_DESCRIPTION: Final = (
    "Used by the view to receive an app's messages. The model does not call it."
)
_VIEW_SEND_DESCRIPTION: Final = (
    "Used by the view to send the user's action in the app. The model does not call it."
)

_VIEW_HTML: Final = """\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Streamlit app</title>
<style>
  body { margin: 12px; font: 14px system-ui, sans-serif; }
  .slider { margin: 10px 0; }
  .slider label { display: block; margin-bottom: 4px; }
  .slider input { width: 100%; }
  #text { margin: 12px 0; white-space: pre-wrap; }
  #status { color: #888; font-size: 12px; }
</style>
</head>
<body>
<div id="sliders"></div>
<div id="text"></div>
<div id="status" role="status">Connecting to the app\u2026</div>
<script>
(function () {
  var nextId = 1;
  var pending = {};
  var started = false;
  var received = 0;
  var sent = 0;
  var sessionId = null;
  var status = document.getElementById("status");
  var slidersBox = document.getElementById("sliders");
  var textBox = document.getElementById("text");
  var sliders = {};

  function post(message) {
    window.parent.postMessage(Object.assign({ jsonrpc: "2.0" }, message), "*");
  }
  function request(method, params) {
    var id = nextId++;
    return new Promise(function (resolve, reject) {
      pending[id] = { resolve: resolve, reject: reject };
      post({ id: id, method: method, params: params });
    });
  }
  function call(name, args) {
    return request("tools/call", { name: name, arguments: args }).then(
      function (result) {
        var text = result.content && result.content[0] && result.content[0].text;
        var body = JSON.parse(text);
        if (result.isError) {
          var error = new Error(body.error.message);
          error.code = body.error.code;
          throw error;
        }
        return body;
      }
    );
  }
  function show() {
    status.textContent = "Following the app. Received: " + received +
      " messages. Sent: " + sent + " changes.";
  }

  // A minimal protobuf reader and writer: just what this view needs.
  function bytesOf(base64) {
    var binary = atob(base64);
    var bytes = new Uint8Array(binary.length);
    for (var i = 0; i < binary.length; i++) { bytes[i] = binary.charCodeAt(i); }
    return bytes;
  }
  function fields(bytes) {
    var out = [];
    var i = 0;
    function varint() {
      var value = 0;
      var scale = 1;
      for (;;) {
        var b = bytes[i++];
        value += (b & 127) * scale;
        if (b < 128) { return value; }
        scale *= 128;
      }
    }
    while (i < bytes.length) {
      var key = varint();
      var number = Math.floor(key / 8);
      var wire = key % 8;
      if (wire === 0) {
        out.push({ n: number, v: varint() });
      } else if (wire === 1) {
        out.push({ n: number, b: bytes.subarray(i, i + 8) });
        i += 8;
      } else if (wire === 2) {
        var length = varint();
        out.push({ n: number, b: bytes.subarray(i, i + length) });
        i += length;
      } else if (wire === 5) {
        out.push({ n: number, b: bytes.subarray(i, i + 4) });
        i += 4;
      } else {
        break;
      }
    }
    return out;
  }
  function first(list, number) {
    for (var i = 0; i < list.length; i++) {
      if (list[i].n === number) { return list[i]; }
    }
    return null;
  }
  function text(field) { return field ? new TextDecoder().decode(field.b) : ""; }
  function double(bytes) {
    return new DataView(bytes.buffer, bytes.byteOffset, 8).getFloat64(0, true);
  }
  // A field at its default, such as a minimum of 0, is absent on the wire.
  function number(list, id) {
    var field = first(list, id);
    return field ? double(field.b) : 0;
  }
  function doubles(list, number) {
    var out = [];
    list.forEach(function (field) {
      if (field.n !== number) { return; }
      if (field.b.length === 8) { out.push(double(field.b)); return; }
      for (var o = 0; o + 8 <= field.b.length; o += 8) {
        out.push(double(field.b.subarray(o, o + 8)));
      }
    });
    return out;
  }
  function lengthDelimited(number, payload) {
    var head = [];
    var key = number * 8 + 2;
    function varint(value) {
      while (value >= 128) { head.push((value % 128) + 128); value = Math.floor(value / 128); }
      head.push(value);
    }
    varint(key);
    varint(payload.length);
    var out = new Uint8Array(head.length + payload.length);
    out.set(head, 0);
    out.set(payload, head.length);
    return out;
  }
  function sliderChange(id, value) {
    var encodedId = new TextEncoder().encode(id);
    var data = new Uint8Array(8);
    new DataView(data.buffer).setFloat64(0, value, true);
    // BackMsg.rerun_script(11).widget_states(2).widgets(1) { id(1), double_array_value(7).data(1) }
    var widget = new Uint8Array([].concat(
      Array.from(lengthDelimited(1, encodedId)),
      Array.from(lengthDelimited(7, lengthDelimited(1, data)))
    ));
    var message = lengthDelimited(11, lengthDelimited(2, lengthDelimited(1, widget)));
    var binary = "";
    message.forEach(function (b) { binary += String.fromCharCode(b); });
    return btoa(binary);
  }

  // Slider elements are drawn from the messages; a rerun resends them with
  // their default, which only replaces what the user set when `set_value` says
  // the app wants it to.
  function onMessage(base64) {
    var delta = first(fields(bytesOf(base64)), 5);
    var element = delta && first(fields(delta.b), 3);
    if (!element) { return; }
    var kinds = fields(element.b);
    var slider = first(kinds, 21);
    var markdown = first(kinds, 29);
    if (markdown) {
      textBox.textContent = text(first(fields(markdown.b), 1));
    }
    if (slider) { onSlider(fields(slider.b)); }
  }
  function onSlider(f) {
    var id = text(first(f, 1));
    var label = text(first(f, 3));
    var min = number(f, 7);
    var max = number(f, 8);
    var step = number(f, 9);
    var setValue = first(f, 11) && first(f, 11).v === 1;
    var value = doubles(f, setValue ? 10 : 6)[0] || 0;
    var entry = sliders[id];
    if (!entry) {
      var box = document.createElement("div");
      box.className = "slider";
      var title = document.createElement("label");
      var input = document.createElement("input");
      input.type = "range";
      box.appendChild(title);
      box.appendChild(input);
      slidersBox.appendChild(box);
      entry = sliders[id] = { title: title, input: input, label: label, sending: false, dirty: false };
      input.addEventListener("input", function () {
        entry.dirty = true;
        draw(entry);
        flush(id);
      });
      setValue = true;
    }
    entry.label = label;
    entry.input.min = min;
    entry.input.max = max;
    entry.input.step = step;
    if (setValue && !entry.dirty) { entry.input.value = value; }
    draw(entry);
  }
  function draw(entry) {
    entry.title.textContent = entry.label + ": " + entry.input.value;
  }

  // One change in flight per slider. A drag that moves on meanwhile sends only
  // its latest value afterwards.
  function flush(id) {
    var entry = sliders[id];
    if (entry.sending || !entry.dirty) { return; }
    entry.sending = true;
    entry.dirty = false;
    call("view_send", { session_id: sessionId, message: sliderChange(id, Number(entry.input.value)) })
      .then(function () { sent += 1; show(); })
      .catch(function (error) {
        entry.dirty = true;
        if (error.code !== "session_busy") { status.textContent = "Could not send: " + error.message; }
      })
      .then(function () {
        entry.sending = false;
        if (entry.dirty) { setTimeout(function () { flush(id); }, 300); }
      });
  }

  async function follow(id) {
    if (started) { return; }
    started = true;
    sessionId = id;
    var cursor = null;
    try {
      for (;;) {
        var args = { session_id: sessionId };
        if (cursor !== null) { args.cursor = cursor; }
        var poll = await call("view_poll", args);
        if (poll.state === "replaced") {
          status.textContent = "This view moved to a newer one.";
          return;
        }
        if (poll.state === "lost") {
          cursor = null;
          continue;
        }
        cursor = poll.cursor;
        received += poll.messages.length;
        poll.messages.forEach(onMessage);
        show();
      }
    } catch (error) {
      status.textContent = "Could not show the app: " + error.message;
    }
  }

  window.addEventListener("message", function (event) {
    if (event.source !== window.parent) { return; }
    var message = event.data;
    if (!message || message.jsonrpc !== "2.0") { return; }
    if (message.method === undefined) {
      var entry = pending[message.id];
      if (!entry) { return; }
      delete pending[message.id];
      if (message.error) {
        entry.reject(new Error(message.error.message));
      } else {
        entry.resolve(message.result);
      }
      return;
    }
    if (message.id !== undefined) {
      // A request from the host, such as a teardown or a ping.
      post({ id: message.id, result: {} });
      return;
    }
    if (message.method === "ui/notifications/tool-input") {
      var args = (message.params && message.params.arguments) || {};
      if (typeof args.session_id === "string") { follow(args.session_id); }
    }
  });

  request("ui/initialize", {
    protocolVersion: "2026-01-26",
    clientInfo: { name: "streamlit-view", version: "0" },
    appCapabilities: {}
  }).then(function () {
    post({ method: "ui/notifications/initialized", params: {} });
  }).catch(function (error) {
    status.textContent = "The host did not accept the view: " + error.message;
  });
})();
</script>
</body>
</html>
"""


def build_tools() -> list[dict[str, Any]]:
    """The ``show_view``, ``view_poll``, and ``view_send`` tools, for ``tools/list``."""
    session_id = {
        "type": "string",
        "description": "The `session_id` of an `interact` result.",
    }
    # No `resourceUri`: a host renders a view for every call of a tool that
    # names one, and these tools are the view's own calls.
    app_only = {"ui": {"visibility": ["app"]}}
    return [
        {
            "name": "show_view",
            "description": _SHOW_VIEW_DESCRIPTION,
            "inputSchema": {
                "type": "object",
                "properties": {"session_id": session_id},
                "required": ["session_id"],
                "additionalProperties": False,
            },
            "annotations": {
                "readOnlyHint": True,
                "destructiveHint": False,
                "idempotentHint": True,
                "openWorldHint": False,
            },
            "_meta": {"ui": {"resourceUri": VIEW_RESOURCE_URI}},
        },
        {
            "name": "view_poll",
            "description": _VIEW_POLL_DESCRIPTION,
            "inputSchema": {
                "type": "object",
                "properties": {
                    "session_id": session_id,
                    "cursor": {
                        "type": "string",
                        "description": (
                            "The `cursor` of the previous result. Omit it to "
                            "start from what the session shows now."
                        ),
                    },
                },
                "required": ["session_id"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "view_send",
            "description": _VIEW_SEND_DESCRIPTION,
            "inputSchema": {
                "type": "object",
                "properties": {
                    "session_id": session_id,
                    "message": {
                        "type": "string",
                        "description": "A base64-encoded `BackMsg`.",
                    },
                },
                "required": ["session_id", "message"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
    ]


def list_resources() -> dict[str, Any]:
    """The ``resources/list`` result: the view is the only resource."""
    return {
        "resources": [
            {
                "uri": VIEW_RESOURCE_URI,
                "name": "streamlit_view",
                "title": "Streamlit app view",
                "mimeType": VIEW_MIME_TYPE,
            }
        ]
    }


def read_resource() -> dict[str, Any]:
    """The ``resources/read`` result for the view: its HTML, and the metadata a
    host builds the view's Content Security Policy from.

    The view declares no domains, so it can load nothing from outside itself.
    """
    return {
        "contents": [
            {
                "uri": VIEW_RESOURCE_URI,
                "mimeType": VIEW_MIME_TYPE,
                "text": _VIEW_HTML,
                "_meta": {"ui": {"prefersBorder": True}},
            }
        ]
    }


def shown_text() -> str:
    """The text of a ``show_view`` result."""
    return (
        "The app is shown to the user, if their client displays apps. Their "
        "changes in it are part of this session: your next `interact` call "
        "reports them."
    )


class PollResult(NamedTuple):
    """What ``poll`` answers: the view's state and what it has not seen."""

    state: Literal["live", "replaced", "lost"]
    # The cursor for the next call. None unless ``state`` is "live".
    cursor: str | None
    # The messages after the call's cursor, base64-encoded.
    messages: list[str]


class Viewer:
    """A view attached to an agent session: the messages it has not collected.

    Everything runs on the runtime's event loop, like the registry.
    """

    def __init__(self, widget_states: Callable[[], dict[str, WidgetState]]) -> None:
        self.id = secrets.token_hex(8)
        self._widget_states = widget_states
        # Encoded messages not yet acknowledged, and the position of the first.
        self._pending: list[bytes] = []
        self._first = 0
        self._pending_bytes = 0
        self._wake = asyncio.Event()
        self._last_polled = time.monotonic()
        self._lost = False
        self.replaced = False

    @property
    def lost(self) -> bool:
        """Whether the viewer fell too far behind to be caught up from here."""
        return self._lost

    def send(self, msg: ForwardMsg) -> None:
        """Keep a message the session produced for the next poll.

        Raises
        ------
        ViewerGone
            When the view has not polled for ``VIEWER_TIMEOUT_SECONDS``, so the
            session stops keeping messages for it.
        """
        if time.monotonic() - self._last_polled > VIEWER_TIMEOUT_SECONDS:
            self._lost = True
            self._wake.set()
            raise ViewerGone
        if self._lost:
            return
        self._add(_with_widget_values(msg, self._widget_states))

    def replay(
        self, messages: list[ForwardMsg], states: dict[str, WidgetState]
    ) -> None:
        """Keep what the session has rendered, in the order a browser gets it,
        with the widget values ``states`` holds.
        """
        for msg in _in_browser_order(messages):
            self._add(_with_widget_values(msg, lambda: states))

    def _add(self, msg: ForwardMsg) -> None:
        data = msg.SerializeToString()
        self._pending.append(data)
        self._pending_bytes += len(data)
        if self._pending_bytes > MAX_PENDING_BYTES:
            self._lost = True
            self._pending.clear()
            self._pending_bytes = 0
        self._wake.set()

    def supersede(self) -> None:
        """End this viewer because a newer one took over the session."""
        self.replaced = True
        self._wake.set()

    async def collect(self, after: int, wait: float) -> tuple[list[str], int]:
        """The messages from position ``after``, waiting up to ``wait`` seconds
        for the first, and the position to ask for next.

        Messages before ``after`` are released: the view has them.
        """
        deadline = time.monotonic() + wait
        while True:
            self._last_polled = time.monotonic()
            self._release(after)
            if (
                self._lost
                or self.replaced
                or after < self._first + len(self._pending)
                or (remaining := deadline - time.monotonic()) <= 0
            ):
                break
            self._wake.clear()
            try:
                await asyncio.wait_for(self._wake.wait(), timeout=remaining)
            except TimeoutError:
                break
        batch: list[str] = []
        characters = 0
        position = max(after, self._first)
        for data in self._pending[position - self._first :]:
            encoded = base64.b64encode(data).decode("ascii")
            if batch and characters + len(encoded) > MAX_POLL_CHARACTERS:
                break
            batch.append(encoded)
            characters += len(encoded)
        return batch, position + len(batch)

    def _release(self, after: int) -> None:
        drop = min(max(after - self._first, 0), len(self._pending))
        if drop:
            self._pending_bytes -= sum(len(data) for data in self._pending[:drop])
            del self._pending[:drop]
            self._first += drop


class ViewerGone(Exception):  # noqa: N818 - a signal, not an error
    """Raised by a viewer that no longer wants the session's messages."""


async def poll(
    session: AgentSession,
    app_session: AppSession,
    cursor: str | None,
    *,
    wait: float | None = None,
) -> PollResult:
    """Answer ``view_poll``: the messages the view has not seen.

    Without a ``cursor`` the call attaches a new viewer, which replaces the
    session's earlier one, and starts from what the session shows now. The
    replay comes from the buffer the agent session already keeps to build its
    snapshot, so the session does not rerun.

    Raises
    ------
    AgentRequestError
        ``invalid_request`` for a cursor this server did not issue.
    """

    def widget_states() -> dict[str, WidgetState]:
        return {
            state.id: state for state in app_session.session_state.get_widget_states()
        }

    # A view that keeps polling is open, so the session is in use: it must not
    # expire while someone is looking at it.
    session.last_used = time.monotonic()
    if cursor is None:
        viewer = Viewer(widget_states)
        # One lookup for the whole replay, since each widget element needs it.
        viewer.replay(session.client.messages, widget_states())
        previous = session.client.viewer
        if isinstance(previous, Viewer):
            previous.supersede()
        session.client.viewer = viewer
        position = 0
    else:
        viewer_id, position = _parse_cursor(cursor)
        current = session.client.viewer
        if not isinstance(current, Viewer):
            return PollResult("lost", None, [])
        if current.id != viewer_id:
            return PollResult("replaced", None, [])
        viewer = current

    messages, position = await viewer.collect(
        position, POLL_WAIT_SECONDS if wait is None else wait
    )
    if viewer.replaced:
        return PollResult("replaced", None, [])
    if viewer.lost:
        if session.client.viewer is viewer:
            session.client.viewer = None
        return PollResult("lost", None, [])
    session.last_used = time.monotonic()
    return PollResult("live", f"{viewer.id}.{position}", messages)


def _parse_cursor(cursor: str) -> tuple[str, int]:
    viewer_id, _, position = cursor.partition(".")
    if not viewer_id or not position.isascii() or not position.isdigit():
        raise AgentRequestError(
            "invalid_request",
            "`cursor` must be the `cursor` of a `view_poll` result.",
        )
    return viewer_id, int(position)


def send(
    session: AgentSession, handle_backmsg: Callable[[BackMsg], None], message: str
) -> None:
    """Answer ``view_send``: apply one action of the user's, as a browser's
    message.

    ``handle_backmsg`` hands the message to the session's app, as the
    runtime does for a browser.

    Raises
    ------
    AgentRequestError
        ``invalid_request`` for a message that is not a base64-encoded
        ``BackMsg`` of an allowed type, and ``session_busy`` while the model's
        ``interact`` call runs, as for a second ``interact``.
    """
    back_msg = _parse_back_message(message)
    if session.busy:
        raise AgentRequestError(
            "session_busy",
            "The session is running an interaction. Retry in a moment.",
        )
    session.last_used = time.monotonic()
    if back_msg.WhichOneof("type") == "rerun_script" and (
        back_msg.rerun_script.widget_states.widgets
    ):
        # A change the model has not read. Its next snapshot reports it, and
        # what the model knew of the page no longer holds.
        session.view_changes += 1
        session.element_states = {}
    handle_backmsg(back_msg)


def _parse_back_message(message: str) -> BackMsg:
    from streamlit.runtime.runtime_util import get_max_widget_state_size_bytes

    limit = get_max_widget_state_size_bytes()
    # Base64 spends four characters on three bytes.
    if len(message) > limit * 4 // 3 + 4:
        raise AgentRequestError(
            "request_too_large",
            f"`message` is larger than {limit} bytes, the limit "
            "`server.maxWidgetStateSize` sets.",
        )
    try:
        data = base64.b64decode(message, validate=True)
    except (binascii.Error, ValueError):
        raise AgentRequestError(
            "invalid_request", "`message` must be a base64-encoded `BackMsg`."
        ) from None
    back_msg = BackMsg()
    try:
        back_msg.ParseFromString(data)
    except Exception:
        raise AgentRequestError(
            "invalid_request", "`message` must be a base64-encoded `BackMsg`."
        ) from None
    if back_msg.WhichOneof("type") not in _VIEW_MESSAGE_TYPES:
        raise AgentRequestError(
            "invalid_request",
            "`message` must be a `BackMsg` of type "
            + ", ".join(f"`{name}`" for name in sorted(_VIEW_MESSAGE_TYPES))
            + ".",
        )
    return back_msg


def _in_browser_order(messages: list[ForwardMsg]) -> list[ForwardMsg]:
    """The buffer's messages in the order a browser receives a run: the new
    session first, the end of the run last.
    """

    def rank(msg: ForwardMsg) -> int:
        msg_type = msg.WhichOneof("type")
        if msg_type == "new_session":
            return 0
        if msg_type == "script_finished":
            return 3
        return 2 if msg_type == "delta" else 1

    return sorted(messages, key=rank)


def _with_widget_values(
    msg: ForwardMsg, widget_states: Callable[[], dict[str, WidgetState]]
) -> ForwardMsg:
    """``msg``, or a copy that tells the browser the widget's current value.

    A widget the agent set shows its default in a browser that never held the
    value, because only a write from app code sets ``set_value``. So a widget
    element carries the session's value for its id, for the common widgets
    whose element has ``set_value`` and a ``value`` or ``raw_value``.
    """
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

    if msg.WhichOneof("type") != "delta" or msg.delta.WhichOneof("type") != (
        "new_element"
    ):
        return msg
    kind = msg.delta.new_element.WhichOneof("type")
    if kind is None:
        return msg
    fields = getattr(msg.delta.new_element, kind).DESCRIPTOR.fields_by_name
    # Selectbox and radio carry the chosen option's text in `raw_value`.
    value_field = "value" if "value" in fields else "raw_value"
    if not {"id", value_field, "set_value"} <= set(fields):
        return msg
    state = widget_states().get(getattr(msg.delta.new_element, kind).id)
    value_kind = state.WhichOneof("value") if state is not None else None
    if state is None or value_kind not in _SCALAR_VALUE_KINDS | _ARRAY_VALUE_KINDS:
        return msg

    pushed = ForwardMsg()
    pushed.CopyFrom(msg)
    element = getattr(pushed.delta.new_element, kind)
    value = getattr(state, str(value_kind))
    try:
        if value_kind in _ARRAY_VALUE_KINDS:
            getattr(element, value_field)[:] = list(value.data)
        else:
            setattr(element, value_field, value)
        element.set_value = True
        # Without this the frontend reuses the widget's earlier payload, which
        # still holds the old value, because the element hash is unchanged.
        pushed.delta.new_element.has_one_shot_effect = True
    except (TypeError, ValueError):
        # The element's value has another type than the state. Show its default.
        return msg
    return pushed


def poll_text(result: PollResult) -> str:
    """The text of a ``view_poll`` result."""
    return json.dumps(
        {
            "state": result.state,
            "cursor": result.cursor,
            "messages": result.messages,
        },
        separators=(",", ":"),
    )
