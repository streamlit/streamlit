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

"""Tests for `streamlit.runtime.agent.view`."""

from __future__ import annotations

import base64
import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.runtime.agent import view
from streamlit.runtime.agent.errors import AgentRequestError
from streamlit.runtime.media_file_storage import MediaFileKind
from streamlit.runtime.memory_media_file_storage import MemoryFile
from streamlit.version import STREAMLIT_VERSION_STRING


def _delta(label: str = "") -> ForwardMsg:
    msg = ForwardMsg()
    msg.delta.new_element.text.body = label
    return msg


def _slider(widget_id: str, value: float) -> ForwardMsg:
    msg = ForwardMsg()
    msg.delta.new_element.slider.id = widget_id
    msg.delta.new_element.slider.value.append(value)
    return msg


def _kind(msg: ForwardMsg) -> str | None:
    return msg.WhichOneof("type")


def _decode(encoded: list[str]) -> list[ForwardMsg]:
    messages = []
    for item in encoded:
        msg = ForwardMsg()
        msg.ParseFromString(base64.b64decode(item))
        messages.append(msg)
    return messages


def _session(messages: list[ForwardMsg] | None = None) -> Any:
    return SimpleNamespace(
        client=SimpleNamespace(messages=messages or []),
        busy=False,
        last_used=0.0,
    )


def _app_session(states: list[WidgetState] | None = None) -> Any:
    app_session = MagicMock()
    app_session.session_state.get_widget_states.return_value = states or []
    return app_session


def test_tools_split_between_the_model_and_the_view() -> None:
    tools = {tool["name"]: tool for tool in view.build_tools()}

    assert tuple(tools) == view.VIEW_TOOL_NAMES
    assert tools["show_view"]["_meta"]["ui"] == {"resourceUri": view.VIEW_RESOURCE_URI}
    for name in ("view_load", "view_media"):
        # A host renders a view for each call of a tool that names the resource.
        assert tools[name]["_meta"]["ui"] == {"visibility": ["app"]}


def test_the_view_resource_is_listed_and_readable() -> None:
    [listed] = view.list_resources()["resources"]
    [content] = view.read_resource("https://cdn.example/static/")["contents"]

    assert listed["uri"] == content["uri"] == view.VIEW_RESOURCE_URI
    assert content["mimeType"] == view.VIEW_MIME_TYPE
    assert content["text"].count("https://cdn.example/static/static/js/index.js") == 1
    assert "https://cdn.example/static/static/css/index.css" in content["text"]
    csp = content["_meta"]["ui"]["csp"]
    assert csp["resourceDomains"][0] == "https://cdn.example"
    # The default basemap's host, for a map, which fetches its tiles.
    assert "https://basemaps.cartocdn.com" in csp["resourceDomains"]
    assert "https://basemaps.cartocdn.com" in csp["connectDomains"]


def test_the_view_loads_from_the_cdn_folder_of_this_release_by_default() -> None:
    url = view.assets_url("")

    assert url == (
        f"https://app.snowflake.com/static/streamlit/{STREAMLIT_VERSION_STRING}/"
    )


@pytest.mark.parametrize(
    ("configured", "expected"),
    [
        ("http://localhost:9000/dev", "http://localhost:9000/dev/"),
        ("http://localhost:9000/dev/", "http://localhost:9000/dev/"),
    ],
)
def test_a_configured_assets_url_ends_with_a_slash(
    configured: str, expected: str
) -> None:
    assert view.assets_url(configured) == expected


def test_the_assets_url_cannot_break_out_of_the_view_document() -> None:
    [content] = view.read_resource('https://x.example/"><script>1</script>/')[
        "contents"
    ]

    assert "<script>1</script>" not in content["text"]


_MEDIA_ID = "0123456789abcdef0123456789abcdef"


def _media(content: bytes, mimetype: str = "audio/wav") -> MagicMock:
    stored = MemoryFile(
        content=content, mimetype=mimetype, kind=MediaFileKind.MEDIA, filename=None
    )
    manager = MagicMock()
    manager.read_file.side_effect = lambda file_id: (
        stored if file_id == _MEDIA_ID else None
    )
    return manager


def test_a_media_file_is_returned_as_base64_by_its_url() -> None:
    media = _media(b"\x00\x01sound")

    result = json.loads(view.read_media(media, f"../../media/{_MEDIA_ID}.wav"))

    assert result["mime_type"] == "audio/wav"
    assert (result["part"], result["parts"]) == (0, 1)
    assert base64.b64decode(result["data"]) == b"\x00\x01sound"


def test_a_large_media_file_comes_in_parts_that_join_to_the_file() -> None:
    content = bytes(range(256)) * 13
    media = _media(content)

    with patch.object(view, "MEDIA_PART_CHARACTERS", 1_000):
        parts = [
            json.loads(view.read_media(media, _MEDIA_ID, part)) for part in range(5)
        ]

    assert {part["parts"] for part in parts} == {5}
    joined = b"".join(base64.b64decode(part["data"]) for part in parts)
    assert joined == content


@pytest.mark.parametrize(
    ("url", "part"),
    [
        ("../../media/missing.png", 0),
        (f"https://example.com/other/{_MEDIA_ID}.wav", 0),
        (_MEDIA_ID, 1),
        (_MEDIA_ID, -1),
    ],
)
def test_media_that_is_not_there_or_a_part_it_lacks_is_refused(
    url: str, part: int
) -> None:
    with pytest.raises(AgentRequestError) as raised:
        view.read_media(_media(b"data"), url, part)

    assert raised.value.code == "invalid_request"


def test_a_media_file_over_the_size_limit_is_refused() -> None:
    with (
        patch.object(view, "MAX_MEDIA_BYTES", 3),
        pytest.raises(AgentRequestError, match="too large"),
    ):
        view.read_media(_media(b"four"), _MEDIA_ID)


def _load(
    session: Any, app_session: Any = None, cursor: str | None = None
) -> dict[str, Any]:
    return json.loads(view.load_text(session, app_session or _app_session(), cursor))


def test_a_load_without_a_cursor_returns_the_session_in_browser_order() -> None:
    new_session, finished = ForwardMsg(), ForwardMsg()
    new_session.new_session.SetInParent()
    finished.script_finished = ForwardMsg.FINISHED_SUCCESSFULLY
    # The buffer holds them out of order.
    session = _session([_delta("a"), finished, new_session, _delta("b")])

    result = _load(session)

    assert [_kind(msg) for msg in _decode(result["messages"])] == [
        "new_session",
        "delta",
        "delta",
        "script_finished",
    ]
    assert result["cursor"] is None


def test_a_loaded_widget_carries_the_sessions_value() -> None:
    state = WidgetState()
    state.id = "s"
    state.double_array_value.data.append(7.0)
    session = _session([_slider("s", 1.0)])

    result = _load(session, _app_session([state]))

    [msg] = _decode(result["messages"])
    slider = msg.delta.new_element.slider
    assert list(slider.value) == [7.0]
    assert slider.set_value is True
    assert msg.delta.new_element.has_one_shot_effect is True


def test_a_view_does_not_follow_what_the_session_does_later() -> None:
    session = _session([_delta("first")])
    loaded = _load(session)

    session.client.messages.append(_delta("second"))

    assert [m.delta.new_element.text.body for m in _decode(loaded["messages"])] == [
        "first"
    ]
    assert loaded["cursor"] is None


def test_loading_keeps_the_session_in_use() -> None:
    session = _session()
    assert session.last_used == 0.0

    _load(session)

    assert session.last_used > 0


def test_a_large_snapshot_comes_in_batches_and_one_large_message_alone() -> None:
    session = _session([_delta("x" * 100), _delta("y" * 100), _delta("z" * 100)])

    with patch.object(view, "MAX_LOAD_CHARACTERS", 150):
        first = _load(session)
        second = _load(session, cursor=first["cursor"])
        third = _load(session, cursor=second["cursor"])

    assert [len(r["messages"]) for r in (first, second, third)] == [1, 1, 1]
    assert [first["cursor"], second["cursor"], third["cursor"]] == ["1", "2", None]


@pytest.mark.parametrize("cursor", ["", "abc", "-1", "1.5", "\u0661"])
def test_a_malformed_cursor_is_an_invalid_request(cursor: str) -> None:
    with pytest.raises(AgentRequestError) as raised:
        _load(_session(), cursor=cursor)

    assert raised.value.code == "invalid_request"
