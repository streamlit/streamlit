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

import asyncio
import base64
import json
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest

from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.proto.WidgetStates_pb2 import WidgetState
from streamlit.runtime.agent import view
from streamlit.runtime.agent.errors import AgentRequestError
from streamlit.runtime.media_file_storage import MediaFileKind
from streamlit.runtime.memory_media_file_storage import MemoryFile

if TYPE_CHECKING:
    from pathlib import Path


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
        client=SimpleNamespace(messages=messages or [], viewer=None),
        busy=False,
        last_used=0.0,
        view_changes=0,
        element_states={"x": 1},
    )


def _app_session(states: list[WidgetState] | None = None) -> Any:
    app_session = MagicMock()
    app_session.session_state.get_widget_states.return_value = states or []
    return app_session


def _encoded(back_msg: BackMsg) -> str:
    return base64.b64encode(back_msg.SerializeToString()).decode()


def _rerun(*, with_widgets: bool) -> BackMsg:
    back_msg = BackMsg()
    back_msg.rerun_script.query_string = ""
    if with_widgets:
        widget = back_msg.rerun_script.widget_states.widgets.add()
        widget.id = "w"
        widget.int_value = 3
    return back_msg


def test_tools_split_between_the_model_and_the_view() -> None:
    tools = {tool["name"]: tool for tool in view.build_tools()}

    assert tuple(tools) == view.VIEW_TOOL_NAMES
    assert tools["show_view"]["_meta"]["ui"] == {"resourceUri": view.VIEW_RESOURCE_URI}
    for name in ("view_poll", "view_send", "view_asset"):
        # A host renders a view for each call of a tool that names the resource.
        assert tools[name]["_meta"]["ui"] == {"visibility": ["app"]}


def test_the_view_resource_is_listed_and_serves_the_built_document(
    tmp_path: Path,
) -> None:
    (tmp_path / "view.html").write_text("<html>the view</html>", encoding="utf-8")

    with patch.object(view.file_util, "get_static_dir", return_value=str(tmp_path)):
        [listed] = view.list_resources()["resources"]
        [content] = view.read_resource()["contents"]

    assert listed["uri"] == content["uri"] == view.VIEW_RESOURCE_URI
    assert content["mimeType"] == view.VIEW_MIME_TYPE
    assert content["text"] == "<html>the view</html>"


def test_a_build_without_the_view_serves_a_page_that_says_so(tmp_path: Path) -> None:
    with patch.object(view.file_util, "get_static_dir", return_value=str(tmp_path)):
        [content] = view.read_resource()["contents"]

    assert "make frontend-fast" in content["text"]


def _assets(tmp_path: Path) -> Path:
    assets = tmp_path / "view-assets"
    assets.mkdir()
    return assets


def test_an_asset_script_is_returned_as_text(tmp_path: Path) -> None:
    (_assets(tmp_path) / "vega.js").write_text("window.vega = 1", encoding="utf-8")

    with patch.object(view.file_util, "get_static_dir", return_value=str(tmp_path)):
        asset = json.loads(view.read_asset("vega.js"))

    assert asset == {
        "name": "vega.js",
        "mime_type": "text/javascript",
        "encoding": "text",
        "part": 0,
        "parts": 1,
        "data": "window.vega = 1",
    }


@pytest.mark.parametrize(
    ("name", "mime_type"),
    [
        ("serif.woff2", "font/woff2"),
        ("balloon.png", "image/png"),
        ("fireworks.gif", "image/gif"),
    ],
)
def test_a_binary_asset_is_returned_as_base64(
    tmp_path: Path, name: str, mime_type: str
) -> None:
    (_assets(tmp_path) / name).write_bytes(b"\x00\x01bytes")

    with patch.object(view.file_util, "get_static_dir", return_value=str(tmp_path)):
        asset = json.loads(view.read_asset(name))

    assert asset["mime_type"] == mime_type
    assert asset["encoding"] == "base64"
    assert base64.b64decode(asset["data"]) == b"\x00\x01bytes"


def test_a_large_asset_comes_in_parts_that_join_to_the_asset(tmp_path: Path) -> None:
    script = "0123456789abcdefghij"
    (_assets(tmp_path) / "big.js").write_text(script, encoding="utf-8")

    with (
        patch.object(view.file_util, "get_static_dir", return_value=str(tmp_path)),
        patch.object(view, "ASSET_PART_CHARACTERS", 8),
    ):
        parts = [json.loads(view.read_asset("big.js", part)) for part in range(3)]

    assert [part["parts"] for part in parts] == [3, 3, 3]
    assert "".join(part["data"] for part in parts) == script


def test_a_part_the_asset_does_not_have_is_refused(tmp_path: Path) -> None:
    (_assets(tmp_path) / "vega.js").write_text("window.vega = 1", encoding="utf-8")

    with (
        patch.object(view.file_util, "get_static_dir", return_value=str(tmp_path)),
        pytest.raises(AgentRequestError, match="no part 1"),
    ):
        view.read_asset("vega.js", 1)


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

    with patch.object(view, "ASSET_PART_CHARACTERS", 1_000):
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


@pytest.mark.parametrize(
    "name",
    [
        "../view.html",
        "sub/vega.js",
        "..",
        "",
        ".hidden.js",
        "vega.html",  # not a type of asset
        "missing.js",
    ],
)
def test_a_name_that_is_not_an_asset_is_refused(tmp_path: Path, name: str) -> None:
    (tmp_path / "view.html").write_text("the view", encoding="utf-8")
    assets = _assets(tmp_path)
    (assets / "vega.html").write_text("not served", encoding="utf-8")
    (assets / ".hidden.js").write_text("not served", encoding="utf-8")

    with (
        patch.object(view.file_util, "get_static_dir", return_value=str(tmp_path)),
        pytest.raises(AgentRequestError) as raised,
    ):
        view.read_asset(name)

    assert raised.value.code == "invalid_request"


def test_an_asset_over_the_size_limit_is_refused(tmp_path: Path) -> None:
    (_assets(tmp_path) / "big.js").write_text("x" * 20, encoding="utf-8")

    with (
        patch.object(view.file_util, "get_static_dir", return_value=str(tmp_path)),
        patch.object(view, "MAX_ASSET_BYTES", 10),
        pytest.raises(AgentRequestError, match="too large"),
    ):
        view.read_asset("big.js")


@pytest.mark.anyio
async def test_a_poll_without_a_cursor_replays_the_session_in_browser_order() -> None:
    new_session, finished = ForwardMsg(), ForwardMsg()
    new_session.new_session.SetInParent()
    finished.script_finished = ForwardMsg.FINISHED_SUCCESSFULLY
    # The buffer holds them out of order.
    session = _session([_delta("a"), finished, new_session, _delta("b")])

    result = await view.poll(session, _app_session(), None, wait=0)

    assert result.state == "live"
    assert [_kind(msg) for msg in _decode(result.messages)] == [
        "new_session",
        "delta",
        "delta",
        "script_finished",
    ]
    assert result.cursor is not None
    assert result.cursor.endswith(".4")


@pytest.mark.anyio
async def test_a_replayed_widget_carries_the_sessions_value() -> None:
    state = WidgetState()
    state.id = "s"
    state.double_array_value.data.append(7.0)
    session = _session([_slider("s", 1.0)])

    result = await view.poll(session, _app_session([state]), None, wait=0)

    [msg] = _decode(result.messages)
    slider = msg.delta.new_element.slider
    assert list(slider.value) == [7.0]
    assert slider.set_value is True
    assert msg.delta.new_element.has_one_shot_effect is True


@pytest.mark.anyio
async def test_a_poll_returns_what_came_after_its_cursor() -> None:
    session = _session([_delta("first")])
    app_session = _app_session()
    first = await view.poll(session, app_session, None, wait=0)

    session.client.viewer.send(_delta("second"))
    second = await view.poll(session, app_session, first.cursor, wait=0)
    third = await view.poll(session, app_session, second.cursor, wait=0)

    assert [m.delta.new_element.text.body for m in _decode(second.messages)] == [
        "second"
    ]
    assert third.state == "live"
    assert third.messages == []
    assert third.cursor == second.cursor


@pytest.mark.anyio
async def test_polling_keeps_the_session_in_use() -> None:
    session = _session()
    app_session = _app_session()
    assert session.last_used == 0.0

    first = await view.poll(session, app_session, None, wait=0)
    after_attaching = session.last_used
    await view.poll(session, app_session, first.cursor, wait=0)

    assert after_attaching > 0
    assert session.last_used >= after_attaching


@pytest.mark.anyio
async def test_a_poll_waits_for_the_next_message() -> None:
    session = _session()
    app_session = _app_session()
    first = await view.poll(session, app_session, None, wait=0)

    waiting = asyncio.ensure_future(
        view.poll(session, app_session, first.cursor, wait=5)
    )
    await asyncio.sleep(0)
    assert not waiting.done()
    session.client.viewer.send(_delta("late"))
    result = await asyncio.wait_for(waiting, timeout=1)

    assert len(result.messages) == 1


@pytest.mark.anyio
async def test_a_new_viewer_replaces_the_old_one() -> None:
    session = _session([_delta("a")])
    app_session = _app_session()
    old = await view.poll(session, app_session, None, wait=0)
    new = await view.poll(session, app_session, None, wait=0)
    stale = await view.poll(session, app_session, old.cursor, wait=0)

    assert stale.state == "replaced"
    assert stale.messages == []
    assert new.state == "live"
    assert new.cursor != old.cursor


@pytest.mark.anyio
async def test_a_poll_without_a_viewer_is_lost() -> None:
    result = await view.poll(_session(), _app_session(), "abc.3", wait=0)

    assert result.state == "lost"


@pytest.mark.anyio
async def test_a_viewer_that_stopped_polling_is_dropped_by_the_session() -> None:
    session = _session()
    await view.poll(session, _app_session(), None, wait=0)

    with (
        patch.object(view, "VIEWER_TIMEOUT_SECONDS", -1.0),
        pytest.raises(view.ViewerGone),
    ):
        session.client.viewer.send(_delta())


@pytest.mark.anyio
async def test_a_viewer_too_far_behind_must_start_over() -> None:
    session = _session()
    app_session = _app_session()
    first = await view.poll(session, app_session, None, wait=0)

    with patch.object(view, "MAX_PENDING_BYTES", 10):
        session.client.viewer.send(_delta("a message longer than ten bytes"))
    result = await view.poll(session, app_session, first.cursor, wait=0)
    restarted = await view.poll(session, app_session, None, wait=0)

    assert result.state == "lost"
    assert session.client.viewer is not None
    assert restarted.state == "live"


@pytest.mark.anyio
async def test_a_poll_batches_by_size_and_still_sends_one_large_message() -> None:
    session = _session([_delta("x" * 100), _delta("y" * 100), _delta("z" * 100)])
    app_session = _app_session()

    with patch.object(view, "MAX_POLL_CHARACTERS", 150):
        first = await view.poll(session, app_session, None, wait=0)
        second = await view.poll(session, app_session, first.cursor, wait=0)
        third = await view.poll(session, app_session, second.cursor, wait=0)

    assert [len(r.messages) for r in (first, second, third)] == [1, 1, 1]


@pytest.mark.parametrize(
    "cursor", ["", "nodot", "abc.", ".3", "abc.-1", "abc.x", "abc.\u0661"]
)
@pytest.mark.anyio
async def test_a_malformed_cursor_is_an_invalid_request(cursor: str) -> None:
    with pytest.raises(AgentRequestError) as raised:
        await view.poll(_session(), _app_session(), cursor, wait=0)

    assert raised.value.code == "invalid_request"


def test_send_passes_an_allowed_message_to_the_app() -> None:
    handled: list[BackMsg] = []
    session = _session()

    view.send(session, handled.append, _encoded(_rerun(with_widgets=False)))

    assert [_kind(m) for m in handled] == ["rerun_script"]
    assert session.last_used > 0
    assert session.view_changes == 0
    assert session.element_states == {"x": 1}


def test_a_widget_change_is_counted_and_forgets_the_models_reads() -> None:
    handled: list[BackMsg] = []
    session = _session()

    view.send(session, handled.append, _encoded(_rerun(with_widgets=True)))

    assert len(handled) == 1
    assert session.view_changes == 1
    assert session.element_states == {}


def test_send_refuses_while_the_model_interacts() -> None:
    handled: list[BackMsg] = []
    session = _session()
    session.busy = True

    with pytest.raises(AgentRequestError) as raised:
        view.send(session, handled.append, _encoded(_rerun(with_widgets=True)))

    assert raised.value.code == "session_busy"
    assert handled == []
    assert session.view_changes == 0


def test_send_refuses_a_type_a_browser_keeps() -> None:
    back_msg = BackMsg()
    back_msg.clear_cache = True

    with pytest.raises(AgentRequestError) as raised:
        view.send(_session(), lambda _: None, _encoded(back_msg))

    assert raised.value.code == "invalid_request"
    assert "rerun_script" in raised.value.message


@pytest.mark.parametrize("message", ["not base64!", "////", _encoded(BackMsg())])
def test_send_refuses_what_is_not_a_backmsg(message: str) -> None:
    with pytest.raises(AgentRequestError) as raised:
        view.send(_session(), lambda _: None, message)

    assert raised.value.code == "invalid_request"


def test_send_refuses_a_message_over_the_widget_state_limit() -> None:
    with (
        patch(
            "streamlit.runtime.runtime_util.get_max_widget_state_size_bytes",
            return_value=100,
        ),
        pytest.raises(AgentRequestError) as raised,
    ):
        view.send(_session(), lambda _: None, "A" * 1000)

    assert raised.value.code == "request_too_large"
