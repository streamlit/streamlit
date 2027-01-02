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
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import MagicMock, patch

import pytest

from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.proto.TextInput_pb2 import TextInput
from streamlit.runtime.agent import view
from streamlit.runtime.agent.errors import AgentRequestError, ReadRefusedError
from streamlit.runtime.media_file_storage import MediaFileKind
from streamlit.runtime.memory_media_file_storage import MemoryFile
from streamlit.version import STREAMLIT_VERSION_STRING

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.runtime.state.session_state import SessionState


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
    # Fetched as well: the map's tiles, and the frontend's own files.
    assert csp["connectDomains"] == csp["resourceDomains"]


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


def test_the_shell_script_precedes_the_files_it_watches() -> None:
    [content] = view.read_resource("https://cdn.example/static/")["contents"]
    text = content["text"]

    inline = text.index("<script>")
    stylesheet = text.index('<link rel="stylesheet"')
    entry = text.index('<script type="module"')
    assert text.index("<body>") < inline < stylesheet < entry
    # Only the two files of the shell are watched, not lazy chunks.
    assert text.count("data-st-shell") == 3  # the listener's check and both tags
    assert (
        'href="https://cdn.example/static/static/css/index.css" data-st-shell' in text
    )
    assert (
        'src="https://cdn.example/static/static/js/index.js" data-st-shell></script>'
        in text
    )
    assert 'addEventListener("error"' in text
    assert "}, true);" in text
    assert (
        '"Streamlit could not load its frontend from " +\n'
        "      globalThis.__WEBPACK_PUBLIC_PATH_OVERRIDE" in text
    )
    # The failure text is set as text, never as markup.
    assert "innerHTML" not in text


def test_the_assets_url_in_the_shell_script_cannot_end_the_script() -> None:
    [content] = view.read_resource("https://x.example/</script><b>/")["contents"]

    assert content["text"].count("</script>") == 2
    assert '"https://x.example/<\\/script><b>/"' in content["text"]


_MEDIA_ID = "0123456789abcdef0123456789abcdef"


def _media(content: bytes, mimetype: str = "audio/wav") -> MagicMock:
    stored = MemoryFile(
        content=content, mimetype=mimetype, kind=MediaFileKind.MEDIA, filename=None
    )
    manager = MagicMock()
    manager.can_read_files = True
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
        (_MEDIA_ID, 1),
        (_MEDIA_ID, -1),
    ],
)
def test_a_part_the_file_lacks_is_an_invalid_request(url: str, part: int) -> None:
    with pytest.raises(AgentRequestError) as raised:
        view.read_media(_media(b"data"), url, part)

    assert raised.value.code == "invalid_request"


@pytest.mark.parametrize(
    "url",
    [
        # A file the app no longer stores.
        "../../media/missing.png",
        # Not a media URL.
        f"https://example.com/other/{_MEDIA_ID}.wav",
    ],
)
def test_media_that_is_not_there_is_an_unknown_file(url: str) -> None:
    with pytest.raises(ReadRefusedError) as raised:
        view.read_media(_media(b"data"), url)

    assert raised.value.code == "unknown_file"


def test_media_is_unsupported_when_the_storage_cannot_return_files() -> None:
    media = _media(b"data")
    media.can_read_files = False

    with pytest.raises(ReadRefusedError) as raised:
        view.read_media(media, _MEDIA_ID)

    assert raised.value.code == "read_unsupported"
    media.read_file.assert_not_called()


def test_a_media_file_over_the_size_limit_is_too_large() -> None:
    with (
        patch.object(view, "MAX_MEDIA_BYTES", 3),
        pytest.raises(ReadRefusedError, match="too large") as raised,
    ):
        view.read_media(_media(b"four"), _MEDIA_ID)

    assert raised.value.code == "result_too_large"


class _SessionState:
    """What a view reads of a `SessionState`: each widget's value type and
    value, serialized by ``serializer``.
    """

    def __init__(
        self,
        widgets: dict[str, tuple[str, Any]] | None = None,
        serializer: Callable[[Any], Any] = lambda value: value,
    ) -> None:
        self._widgets = widgets or {}
        self._serializer = serializer

    def get_widget_metadata(self, widget_id: str) -> SimpleNamespace | None:
        if widget_id not in self._widgets:
            return None
        return SimpleNamespace(
            value_type=self._widgets[widget_id][0], serializer=self._serializer
        )

    def get_widget_value(self, widget_id: str) -> Any:
        return self._widgets[widget_id][1]


def _load(
    messages: list[ForwardMsg],
    widgets: dict[str, tuple[str, Any]] | None = None,
    *,
    finished_at: float = 1.0,
    cursor: str | None = None,
) -> dict[str, Any]:
    session_state = cast("SessionState", _SessionState(widgets))
    return json.loads(
        view.load_text(messages, session_state, finished_at=finished_at, cursor=cursor)
    )


def test_a_load_without_a_cursor_returns_the_session_in_browser_order() -> None:
    new_session, finished = ForwardMsg(), ForwardMsg()
    new_session.new_session.SetInParent()
    finished.script_finished = ForwardMsg.FINISHED_SUCCESSFULLY
    # The buffer holds them out of order.
    result = _load([_delta("a"), finished, new_session, _delta("b")])

    assert [_kind(msg) for msg in _decode(result["messages"])] == [
        "new_session",
        "delta",
        "delta",
        "script_finished",
    ]
    assert result["cursor"] is None


def test_a_loaded_widget_carries_the_sessions_value() -> None:
    result = _load([_slider("s", 1.0)], {"s": ("double_array_value", [7.0])})

    [msg] = _decode(result["messages"])
    slider = msg.delta.new_element.slider
    assert list(slider.value) == [7.0]
    assert slider.set_value is True
    assert msg.delta.new_element.has_one_shot_effect is True


def test_a_view_does_not_follow_what_the_session_does_later() -> None:
    messages = [_delta("first")]
    loaded = _load(messages)

    messages.append(_delta("second"))

    assert [m.delta.new_element.text.body for m in _decode(loaded["messages"])] == [
        "first"
    ]
    assert loaded["cursor"] is None


def test_a_large_snapshot_comes_in_batches_and_one_large_message_alone() -> None:
    messages = [_delta("x" * 100), _delta("y" * 100), _delta("z" * 100)]

    with patch.object(view, "MAX_LOAD_CHARACTERS", 150):
        first = _load(messages)
        second = _load(messages, cursor=first["cursor"])
        third = _load(messages, cursor=second["cursor"])

    assert [len(r["messages"]) for r in (first, second, third)] == [1, 1, 1]
    assert third["cursor"] is None
    assert [_decode(r["messages"])[0] for r in (first, second, third)] == messages


def test_a_cursor_from_before_the_last_run_finished_is_refused() -> None:
    messages = [_delta("x" * 100), _delta("y" * 100)]
    with patch.object(view, "MAX_LOAD_CHARACTERS", 150):
        first = _load(messages, finished_at=1.0)

        with pytest.raises(AgentRequestError, match="changed") as raised:
            _load(messages, finished_at=2.0, cursor=first["cursor"])

    assert raised.value.code == "invalid_request"


@pytest.mark.parametrize("cursor", ["", "abc", "1.0:-1", "1.0:1.5", "1.0:\u0661", ":1"])
def test_a_malformed_cursor_is_an_invalid_request(cursor: str) -> None:
    with pytest.raises(AgentRequestError) as raised:
        _load([], cursor=cursor)

    assert raised.value.code == "invalid_request"


def test_a_password_is_replayed_without_its_default_or_value() -> None:
    msg = ForwardMsg()
    password = msg.delta.new_element.text_input
    password.id = "pw"
    password.type = TextInput.PASSWORD
    password.default = "app-default"

    result = _load([msg], {"pw": ("string_value", "typed-by-the-agent")})

    [replayed] = _decode(result["messages"])
    assert not replayed.delta.new_element.text_input.HasField("default")
    assert not replayed.delta.new_element.text_input.HasField("value")
    assert "typed-by-the-agent" not in json.dumps(result)
    assert "app-default" not in json.dumps(result)


def _new_session_with_identifiers() -> ForwardMsg:
    msg = ForwardMsg()
    new_session = msg.new_session
    new_session.name = "app.py"
    new_session.main_script_path = "/home/someone/projects/app.py"
    new_session.page_script_hash = "page-hash"
    new_session.main_script_hash = "main-hash"
    new_session.config.gather_usage_stats = True
    new_session.custom_theme.primary_color = "#ff0000"
    new_session.app_pages.add(page_script_hash="page-hash", page_name="app")
    user_info = new_session.initialize.user_info
    user_info.installation_id = "install-id"
    user_info.installation_id_v3 = "install-id-v3"
    user_info.installation_id_v4 = "install-id-v4"
    new_session.initialize.environment_info.streamlit_version = "1.2.3"
    return msg


def test_the_new_session_is_replayed_without_its_path_and_installation_ids() -> None:
    original = _new_session_with_identifiers()
    buffered = ForwardMsg()
    buffered.CopyFrom(original)

    result = _load([buffered])

    [replayed] = _decode(result["messages"])
    new_session = replayed.new_session
    user_info = new_session.initialize.user_info
    assert new_session.main_script_path == ""
    assert user_info.installation_id == ""
    assert user_info.installation_id_v3 == ""
    assert user_info.installation_id_v4 == ""
    for secret in ("/home/someone", "install-id"):
        assert secret not in json.dumps(result)
        assert secret.encode() not in replayed.SerializeToString()
    # What the frontend renders from stays.
    assert new_session.name == "app.py"
    assert new_session.page_script_hash == "page-hash"
    assert new_session.main_script_hash == "main-hash"
    assert new_session.config == original.new_session.config
    assert new_session.custom_theme == original.new_session.custom_theme
    assert new_session.app_pages == original.new_session.app_pages
    assert (
        new_session.initialize.environment_info
        == original.new_session.initialize.environment_info
    )
    # The session's buffered message is shared with other consumers.
    assert buffered == original


def test_a_cleared_widget_is_replayed_empty_not_with_its_default() -> None:
    selectbox, number = ForwardMsg(), ForwardMsg()
    selectbox.delta.new_element.selectbox.id = "sel"
    selectbox.delta.new_element.selectbox.default = 1
    selectbox.delta.new_element.selectbox.raw_value = "stale"
    number.delta.new_element.number_input.id = "num"
    number.delta.new_element.number_input.default = 5.0
    number.delta.new_element.number_input.value = 6.0

    result = _load(
        [selectbox, number],
        {"sel": ("string_value", None), "num": ("double_value", None)},
    )

    replayed_selectbox, replayed_number = _decode(result["messages"])
    selectbox_element = replayed_selectbox.delta.new_element.selectbox
    number_element = replayed_number.delta.new_element.number_input
    assert selectbox_element.set_value is True
    assert not selectbox_element.HasField("raw_value")
    assert number_element.set_value is True
    assert not number_element.HasField("value")


def _fragment_run_messages() -> tuple[ForwardMsg, ForwardMsg, ForwardMsg]:
    """The buffer after a ``@st.fragment`` rerun: its ``new_session`` and
    ``script_finished`` carry the run's fragment IDs, and the delta its
    ``agent_props``.
    """
    new_session, finished, delta = ForwardMsg(), ForwardMsg(), _delta("a")
    new_session.new_session.page_script_hash = "page-hash"
    new_session.metadata.run.fragment_ids.append("frag")
    new_session.metadata.run.script_run_id = "run-1"
    finished.script_finished = ForwardMsg.FINISHED_FRAGMENT_RUN_SUCCESSFULLY
    finished.metadata.run.fragment_ids.append("frag")
    finished.metadata.run.script_run_id = "run-1"
    finished.metadata.delivery.dropped_fragment_ids.append("frag")
    delta.metadata.agent_props = '{"type": "text"}'
    return new_session, finished, delta


def test_a_replay_after_a_fragment_rerun_is_a_full_app_load() -> None:
    new_session, finished, delta = _fragment_run_messages()
    buffered = [new_session, finished, delta]
    before = [msg.SerializeToString() for msg in buffered]

    replayed_new_session, replayed_delta, replayed_finished = _decode(
        _load(buffered)["messages"]
    )

    assert list(replayed_new_session.metadata.run.fragment_ids) == []
    assert replayed_new_session.new_session.page_script_hash == "page-hash"
    assert list(replayed_finished.metadata.run.fragment_ids) == []
    assert not replayed_finished.metadata.HasField("delivery")
    assert replayed_finished.script_finished == ForwardMsg.FINISHED_SUCCESSFULLY
    assert not replayed_delta.metadata.HasField("agent_props")
    assert replayed_delta.delta.new_element.text.body == "a"
    # The session's buffered messages are shared with other consumers.
    assert [msg.SerializeToString() for msg in buffered] == before
    assert finished.script_finished == ForwardMsg.FINISHED_FRAGMENT_RUN_SUCCESSFULLY
    assert delta.metadata.agent_props == '{"type": "text"}'


def test_a_full_run_replays_its_other_finish_states_and_identity() -> None:
    finished = ForwardMsg()
    finished.script_finished = ForwardMsg.FINISHED_EARLY_FOR_RERUN
    finished.metadata.run.script_run_id = "run-1"

    [replayed] = _decode(_load([finished])["messages"])

    assert replayed.script_finished == ForwardMsg.FINISHED_EARLY_FOR_RERUN
    assert replayed.metadata.run.script_run_id == "run-1"


def test_the_page_profile_is_not_replayed() -> None:
    profile, delta = ForwardMsg(), _delta("a")
    profile.page_profile.SetInParent()

    result = _load([profile, delta])

    assert [_kind(msg) for msg in _decode(result["messages"])] == ["delta"]
    assert result["cursor"] is None


def test_a_multiselect_carries_the_sessions_choices() -> None:
    msg = ForwardMsg()
    msg.delta.new_element.multiselect.id = "m"
    msg.delta.new_element.multiselect.raw_values.append("a")

    result = _load([msg], {"m": ("string_array_value", ["b", "c"])})

    [replayed] = _decode(result["messages"])
    multiselect = replayed.delta.new_element.multiselect
    assert list(multiselect.raw_values) == ["b", "c"]
    assert multiselect.set_value is True


def test_a_select_slider_carries_the_sessions_choice_as_its_text() -> None:
    msg = ForwardMsg()
    select_slider = msg.delta.new_element.slider
    select_slider.id = "ss"
    select_slider.options.extend(["low", "mid", "high"])
    select_slider.value.append(0)

    result = _load([msg], {"ss": ("string_array_value", ["high"])})

    [replayed] = _decode(result["messages"])
    slider = replayed.delta.new_element.slider
    assert list(slider.raw_value) == ["high"]
    assert list(slider.value) == [0]
    assert slider.set_value is True


@pytest.mark.parametrize(
    "widgets",
    [
        pytest.param({}, id="no_widget"),
        pytest.param({"m": ("string_value", "one")}, id="value_of_another_shape"),
        pytest.param({"m": ("json_value", ["a"])}, id="unsupported_value_type"),
    ],
)
def test_a_widget_without_a_value_that_fits_stays_at_its_default(
    widgets: dict[str, tuple[str, Any]],
) -> None:
    msg = ForwardMsg()
    msg.delta.new_element.multiselect.id = "m"

    [replayed] = _decode(_load([msg], widgets)["messages"])

    assert replayed == msg


def test_a_widget_whose_value_cannot_be_read_or_serialized_stays_at_its_default() -> (
    None
):
    msg = ForwardMsg()
    msg.delta.new_element.multiselect.id = "m"

    class _NoValue(_SessionState):
        def get_widget_value(self, widget_id: str) -> Any:
            raise KeyError(widget_id)

    def failing_serializer(value: Any) -> Any:
        raise ValueError("The app's format_func failed.")

    loaded = [
        _decode(
            json.loads(
                view.load_text(
                    [msg],
                    cast("SessionState", session_state),
                    finished_at=1.0,
                    cursor=None,
                )
            )["messages"]
        )
        for session_state in (
            _NoValue({"m": ("string_array_value", ["a"])}),
            _SessionState({"m": ("string_array_value", ["a"])}, failing_serializer),
        )
    ]

    assert loaded == [[msg], [msg]]
