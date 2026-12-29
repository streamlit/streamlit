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

With ``server.enableAgentMcpApps`` on, the MCP endpoint also serves:

- ``show_view(session_id)``, a tool the model calls to show the user an agent
  session. Its ``_meta.ui.resourceUri`` names the view, so a host that supports
  MCP Apps renders the view in the conversation.
- ``view_load(session_id, cursor)``, an app-only tool the view calls through the
  host to load the session's messages. The model never sees it. A view is a
  snapshot of the session when it opened, so it stays as it is when the model
  changes the session or shows another view. It is also read-only: the user
  cannot change the app in it.
- ``view_media(session_id, name, part)``, an app-only tool that returns a media
  file of the session, in parts, for the view to show an image, audio or video
  of the app. The view cannot reach the server's media URLs itself.
- the view itself, ``ui://streamlit/view``: a small document that loads the
  app's own build from the CDN folder of this release
  (``server.agentViewAssetsUrl``), whose origin the view declares to the host.

Everything between the view and the session travels as tool calls on the
model's MCP connection, so the view needs no address or credentials of its own.
"""

from __future__ import annotations

import base64
import json
from copy import deepcopy
from html import escape as html_escape
from typing import TYPE_CHECKING, Any, Final
from urllib.parse import urlsplit

from streamlit.logger import get_logger
from streamlit.runtime.agent.errors import AgentRequestError, ReadRefusedError
from streamlit.version import STREAMLIT_VERSION_STRING

if TYPE_CHECKING:
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
    from streamlit.runtime.media_file_manager import MediaFileManager
    from streamlit.runtime.state.session_state import SessionState

_LOGGER: Final = get_logger(__name__)

VIEW_TOOL_NAMES: Final = ("show_view", "view_load", "view_media")
VIEW_RESOURCE_URI: Final = "ui://streamlit/view"
VIEW_MIME_TYPE: Final = "text/html;profile=mcp-app"

# A ``view_load`` result stops taking messages once its encoded messages pass
# this many characters. The rest are in the next result. One larger message is
# still sent alone.
MAX_LOAD_CHARACTERS: Final = 4_000_000

# The most characters of a media file's data one ``view_media`` result holds. A
# larger file comes in parts, since a host may refuse a result of several
# megabytes. A multiple of 4, so each part of base64 data decodes on its own.
MEDIA_PART_CHARACTERS: Final = 1_000_000

# The most bytes of a media file ``view_media`` returns, in parts of
# ``MEDIA_PART_CHARACTERS`` base64 characters each.
MAX_MEDIA_BYTES: Final = 200_000_000

# Which widget value types can be pushed to a widget element's value field.
_SCALAR_VALUE_KINDS: Final = frozenset(
    {"bool_value", "double_value", "int_value", "string_value"}
)
_ARRAY_VALUE_KINDS: Final = frozenset(
    {"double_array_value", "int_array_value", "string_array_value"}
)
_STRING_VALUE_KINDS: Final = frozenset({"string_value", "string_array_value"})

_SHOW_VIEW_DESCRIPTION: Final = (
    "Shows the user the app, as it is in the session `session_id`, inside the "
    "conversation. Call it after `interact` when seeing the app helps the user, "
    "such as to check a chart. It changes nothing in the session. The user can "
    "look at the app but not change it, so keep using `interact` to change it. "
    "A client that cannot display apps shows nothing, and this tool says so in "
    "its result."
)
_VIEW_LOAD_DESCRIPTION: Final = (
    "Used by the view to load what an app shows. The model does not call it."
)
_VIEW_MEDIA_DESCRIPTION: Final = (
    "Used by the view to load an image, audio or video file of the app. The "
    "model does not call it."
)

# The version of Streamlit whose static files the view loads, as a folder of the
# CDN that hosts them for each release.
_DEFAULT_ASSETS_URL: Final = "https://app.snowflake.com/static/streamlit/{version}"

# The host of the basemap that `st.map` and `st.pydeck_chart` draw by default,
# as raster tiles. A host lets the view load from the domains it declares only.
# A map with another basemap needs its provider declared the same way, which
# this does not do.
_MAP_DOMAINS: Final = ("https://basemaps.cartocdn.com",)

# The document of the view. It carries no app code: it points the page at the
# app's own build, which runs the app as it does in a browser and finds the
# host that embeds it (`__stMcpView`). `__WEBPACK_PUBLIC_PATH_OVERRIDE` is where
# the build looks for the files it loads later. Both files are the build's
# main files, which a CDN folder serves under fixed names.
#
# The inline script comes first, so its capture-phase `error` listener sees
# either file fail to load (a 404, a network error or a CSP block) and shows
# static text that names the assets URL, in place of a blank frame. Only the two
# elements marked `data-st-shell` count, so a lazy chunk that fails once the app
# runs fails in place, as in a browser. The text is set with `textContent`, so
# the URL cannot add markup.
_VIEW_HTML: Final = """\
<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Streamlit</title>
</head>
<body>
<div id="root"></div>
<script>
globalThis.__stMcpView = true;
globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE = {assets_url_json};
addEventListener("error", event => {{
  if (event.target instanceof Element && event.target.hasAttribute("data-st-shell")) {{
    document.getElementById("root").textContent =
      "Streamlit could not load its frontend from " +
      globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE;
  }}
}}, true);
</script>
<link rel="stylesheet" href="{assets_url}static/css/index.css" data-st-shell>
<script type="module" src="{assets_url}static/js/index.js" data-st-shell></script>
</body>
</html>
"""


def build_tools() -> list[dict[str, Any]]:
    """The view's tools, for ``tools/list``."""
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
            "name": "view_load",
            "description": _VIEW_LOAD_DESCRIPTION,
            "inputSchema": {
                "type": "object",
                "properties": {
                    "session_id": session_id,
                    "cursor": {
                        "type": "string",
                        "description": (
                            "The `cursor` of the previous result. Omit it to "
                            "start from the first message."
                        ),
                    },
                },
                "required": ["session_id"],
                "additionalProperties": False,
            },
            "_meta": app_only,
        },
        {
            "name": "view_media",
            "description": _VIEW_MEDIA_DESCRIPTION,
            "inputSchema": {
                "type": "object",
                "properties": {
                    "session_id": session_id,
                    "name": {
                        "type": "string",
                        "description": "The URL of a media file of the app.",
                    },
                    "part": {
                        "type": "integer",
                        "minimum": 0,
                        "description": (
                            "Which part of a large file to return, from 0. "
                            "The result says how many parts there are."
                        ),
                    },
                },
                "required": ["session_id", "name"],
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


def assets_url(configured: str) -> str:
    """The folder that the view loads the app's build from, with a trailing
    slash: ``configured`` (``server.agentViewAssetsUrl``), or the folder of
    this release on the CDN that hosts them.
    """
    url = configured or _DEFAULT_ASSETS_URL.format(version=STREAMLIT_VERSION_STRING)
    return url if url.endswith("/") else url + "/"


def read_resource(assets: str) -> dict[str, Any]:
    """The ``resources/read`` result for the view: its HTML, and the metadata a
    host builds the view's Content Security Policy from.

    The view declares the origin of ``assets``, the folder it loads the app's
    build from, and the hosts of the default basemap, and no others. It
    declares them for `fetch` too: the map fetches its tiles, and a host may
    allow `fetch` only from `connectDomains`.
    """
    parts = urlsplit(assets)
    domains = [f"{parts.scheme}://{parts.netloc}", *_MAP_DOMAINS]
    html = _VIEW_HTML.format(
        assets_url=html_escape(assets, quote=True),
        # `</` must not end the script that holds the value.
        assets_url_json=json.dumps(assets).replace("</", "<\\/"),
    )
    return {
        "contents": [
            {
                "uri": VIEW_RESOURCE_URI,
                "mimeType": VIEW_MIME_TYPE,
                "text": html,
                "_meta": {
                    "ui": {
                        "prefersBorder": True,
                        "csp": {
                            "resourceDomains": domains,
                            "connectDomains": list(domains),
                        },
                    }
                },
            }
        ]
    }


def read_media(media: MediaFileManager, url: str, part: int = 0) -> str:
    """Answer ``view_media``: the JSON text of part ``part`` of the media file
    ``url`` names.

    The result has the file's ``mime_type``, the ``part`` and the number of
    ``parts``, and the part's base64 ``data``. Joining the data of all parts
    gives the file. The file is read from memory, but a caller on the event
    loop runs this in a thread, since a large file takes a while to encode.

    Raises
    ------
    ReadRefusedError
        ``unknown_file`` for a URL that is no media URL, or names a file the
        app no longer stores, ``result_too_large`` for a file over
        ``MAX_MEDIA_BYTES``, and ``read_unsupported`` when the deployment's
        media storage cannot return files. They are the codes of ``get_data``.
    AgentRequestError
        ``invalid_request`` for a part the file does not have.
    """
    # Imported here, since the module that holds it does not import this one.
    from streamlit.runtime.agent.mcp import media_file_id

    if not media.can_read_files:
        raise ReadRefusedError(
            "read_unsupported", "This server cannot show the app's media in a view."
        )
    file_id = media_file_id(url)
    if file_id is None:
        raise ReadRefusedError("unknown_file", "That is not a media URL.")
    stored = media.read_file(file_id)
    if stored is None:
        raise ReadRefusedError(
            "unknown_file", "The app no longer stores that media file."
        )
    if len(stored.content) > MAX_MEDIA_BYTES:
        raise ReadRefusedError(
            "result_too_large", "That file is too large for a view to load."
        )
    # A part is a multiple of 4 characters, so each decodes on its own.
    part_bytes = MEDIA_PART_CHARACTERS // 4 * 3
    parts = max(1, -(-len(stored.content) // part_bytes))
    if not 0 <= part < parts:
        raise AgentRequestError(
            "invalid_request", f"That file has no part {part}; it has {parts}."
        )
    start = part * part_bytes
    return json.dumps(
        {
            "mime_type": stored.mimetype,
            "part": part,
            "parts": parts,
            "data": base64.b64encode(stored.content[start : start + part_bytes]).decode(
                "ascii"
            ),
        }
    )


def shown_text() -> str:
    """The text of a ``show_view`` result."""
    return (
        "The app is shown to the user, if their client displays apps. The user "
        "can look at it but not change it."
    )


def load_text(
    messages: list[ForwardMsg],
    session_state: SessionState,
    *,
    finished_at: float,
    cursor: str | None,
) -> str:
    """Answer ``view_load``: the JSON text of the next messages of the view.

    ``messages`` are what the session shows now, which a caller on the event
    loop reads there, where the runtime writes them, before it runs this in a
    thread. A widget's value is read from ``session_state`` here, in that
    thread, with the session's script context: serializing it can call app
    code, such as the ``format_func`` of an ``st.selectbox``, which may read
    ``st.session_state``. ``finished_at`` is when the session's last run
    finished. The messages are returned in the order a browser gets them. The
    view is a snapshot: it never receives what the session does later, so a
    later ``show_view`` leaves it as it is. A large snapshot comes in several
    results, each with the ``cursor`` of the next, and a ``cursor`` of ``null``
    ends it.

    Raises
    ------
    AgentRequestError
        ``invalid_request`` for a cursor this server did not issue, or one
        issued before the session's last run finished, whose position would
        mix two runs.
    """
    run = repr(finished_at)
    position = _parse_cursor(cursor, run)
    # The page profile is Streamlit's usage telemetry, which a view does not
    # need and a host could log.
    ordered = _in_browser_order(
        [msg for msg in messages if msg.WhichOneof("type") != "page_profile"]
    )
    batch: list[str] = []
    characters = 0
    while position < len(ordered):
        replayed = _with_widget_values(
            _without_server_details(ordered[position]), session_state
        )
        encoded = base64.b64encode(replayed.SerializeToString()).decode("ascii")
        if batch and characters + len(encoded) > MAX_LOAD_CHARACTERS:
            break
        batch.append(encoded)
        characters += len(encoded)
        position += 1
    return json.dumps(
        {
            "messages": batch,
            "cursor": f"{run}:{position}" if position < len(ordered) else None,
        },
        separators=(",", ":"),
    )


def _parse_cursor(cursor: str | None, run: str) -> int:
    """The position a ``cursor`` names, if it was issued during ``run``."""
    if cursor is None:
        return 0
    cursor_run, _, position = cursor.rpartition(":")
    if not cursor_run or not position.isascii() or not position.isdigit():
        raise AgentRequestError(
            "invalid_request",
            "`cursor` must be the `cursor` of a `view_load` result.",
        )
    if cursor_run != run:
        raise AgentRequestError(
            "invalid_request",
            "The app changed while the view was loading. Ask the assistant to "
            "show it again.",
        )
    return int(position)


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


def _session_value(
    session_state: SessionState, widget_id: str
) -> tuple[str, Any] | None:
    """The value type and serialized value of widget ``widget_id``, as a browser
    would send them, or None for a widget without a value the view can show.
    A cleared widget has the serialized value ``None``.

    The value is the one the app sees: a write through ``st.session_state``,
    such as a callback correcting what the agent sent, wins, and a value the
    agent set in an earlier interaction is kept.
    """
    metadata = session_state.get_widget_metadata(widget_id)
    if metadata is None or metadata.value_type not in (
        _SCALAR_VALUE_KINDS | _ARRAY_VALUE_KINDS
    ):
        return None
    try:
        value = session_state.get_widget_value(widget_id)
    except KeyError:
        return None
    try:
        # The serializer can call the app's `format_func`. A copy keeps a
        # formatter that edits its argument from changing the stored value.
        serialized = metadata.serializer(deepcopy(value))
    except Exception:
        _LOGGER.warning(
            "Could not serialize the value of %s for a view.",
            widget_id,
            exc_info=True,
        )
        return None
    # A serialized `None` is a cleared widget, such as a `st.selectbox` without a
    # choice, which the browser shows as empty.
    return metadata.value_type, serialized


def _without_server_details(msg: ForwardMsg) -> ForwardMsg:
    """``msg``, or a copy changed to show a full-app load of the session, and
    without what the view does not need.

    A view starts as a full-app load, so a run's fragment IDs, which make the
    frontend skip the setup of a full run, are cleared on ``new_session`` and
    ``script_finished``, as is the delivery on ``script_finished``, and a
    fragment run's end is reported as a full run's. A ``new_session`` also loses
    the script's full path and the installation IDs, which the frontend only
    hashes, and a delta loses ``agent_props``, which only the agent API reads.
    A host can log tool results. The copy leaves the session's buffered message,
    which other consumers read, as it is.
    """
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

    msg_type = msg.WhichOneof("type")
    if msg_type == "delta":
        if not msg.metadata.HasField("agent_props"):
            return msg
        changed = ForwardMsg()
        changed.CopyFrom(msg)
        changed.metadata.ClearField("agent_props")
        return changed
    if msg_type not in {"new_session", "script_finished"}:
        return msg
    changed = ForwardMsg()
    changed.CopyFrom(msg)
    changed.metadata.run.ClearField("fragment_ids")
    if msg_type == "script_finished":
        changed.metadata.ClearField("delivery")
        if changed.script_finished == ForwardMsg.FINISHED_FRAGMENT_RUN_SUCCESSFULLY:
            changed.script_finished = ForwardMsg.FINISHED_SUCCESSFULLY
        return changed
    changed.new_session.ClearField("main_script_path")
    user_info = changed.new_session.initialize.user_info
    user_info.ClearField("installation_id")
    user_info.ClearField("installation_id_v3")
    user_info.ClearField("installation_id_v4")
    return changed


def _with_widget_values(msg: ForwardMsg, session_state: SessionState) -> ForwardMsg:
    """``msg``, or a copy that tells the browser the widget's current value.

    A widget the agent set shows its default in a browser that never held the
    value, because only a write from app code sets ``set_value``. So a widget
    element carries the session's value for its id, for the common widgets
    whose element has ``set_value`` and a ``value``, ``raw_value`` or
    ``raw_values``. A password input carries neither its value nor its
    default, which the agent API never reports: the host can log tool results.
    """
    from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
    from streamlit.proto.TextInput_pb2 import TextInput

    if msg.WhichOneof("type") != "delta" or msg.delta.WhichOneof("type") != (
        "new_element"
    ):
        return msg
    kind = msg.delta.new_element.WhichOneof("type")
    if kind is None:
        return msg
    if kind == "text_input" and msg.delta.new_element.text_input.type == (
        TextInput.PASSWORD
    ):
        blanked = ForwardMsg()
        blanked.CopyFrom(msg)
        blanked.delta.new_element.text_input.ClearField("default")
        blanked.delta.new_element.text_input.ClearField("value")
        blanked.delta.new_element.text_input.set_value = False
        return blanked
    fields = getattr(msg.delta.new_element, kind).DESCRIPTOR.fields_by_name
    if not {"id", "set_value"} <= set(fields):
        return msg
    resolved = _session_value(session_state, getattr(msg.delta.new_element, kind).id)
    if resolved is None:
        return msg
    value_kind, value = resolved
    # Selectbox, radio and select slider carry the chosen options' texts in
    # `raw_value`, and multiselect, pills and segmented control in
    # `raw_values`. A select slider also has a numeric `value`, which does not
    # take texts.
    candidates = (
        ("raw_value", "raw_values", "value")
        if value_kind in _STRING_VALUE_KINDS
        else ("value",)
    )
    value_field = next((name for name in candidates if name in fields), None)
    if value_field is None:
        return msg

    pushed = ForwardMsg()
    pushed.CopyFrom(msg)
    element = getattr(pushed.delta.new_element, kind)
    try:
        if value is None:
            element.ClearField(value_field)
        elif value_kind in _ARRAY_VALUE_KINDS:
            getattr(element, value_field)[:] = list(value)
        else:
            setattr(element, value_field, value)
        element.set_value = True
        # Without this the frontend reuses the widget's earlier payload, which
        # still holds the old value, because the element hash is unchanged.
        pushed.delta.new_element.has_one_shot_effect = True
    except (AttributeError, TypeError, ValueError):
        # The element's value has another shape than the state. Show its default.
        return msg
    return pushed
