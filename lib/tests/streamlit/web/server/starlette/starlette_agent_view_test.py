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

"""Tests for the agent API's view tools, served on `/_stcore/agent/mcp` when
`server.enableAgentMcpApps` is on.
"""

from __future__ import annotations

import base64
import json
from typing import TYPE_CHECKING, Any, Final
from unittest.mock import MagicMock

import pytest

from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.runtime.agent import view
from tests.streamlit.web.server.starlette import agent_served_app
from tests.streamlit.web.server.starlette.starlette_agent_mcp_test import (
    _MCP_PATH,
    _call,
    _client,
    _message,
    _text,
)

if TYPE_CHECKING:
    from pathlib import Path

    from starlette.testclient import TestClient

_ON: Final = {"server.enableAgentMcpApps": True}
_SCRIPT: Final = """
    import streamlit as st

    checked = st.checkbox("Check me", key="check")
    st.write("checked" if checked else "unchecked")
"""


def _list(client: TestClient, method: str, params: Any = None) -> dict[str, Any]:
    response = client.post(_MCP_PATH, json=_message(method, params))
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()["result"]
    return result


def _tool_names(client: TestClient) -> list[str]:
    return [tool["name"] for tool in _list(client, "tools/list")["tools"]]


def _messages(loaded: dict[str, Any]) -> list[ForwardMsg]:
    messages = []
    for encoded in loaded["messages"]:
        msg = ForwardMsg()
        msg.ParseFromString(base64.b64decode(encoded))
        messages.append(msg)
    return messages


def test_the_view_tools_and_resource_are_served_only_when_enabled() -> None:
    with _client(MagicMock(), **_ON) as client:
        on_tools = _tool_names(client)
        capabilities = _list(client, "initialize", {"protocolVersion": "2025-06-18"})[
            "capabilities"
        ]
        resources = _list(client, "resources/list")
        read = _list(client, "resources/read", {"uri": view.VIEW_RESOURCE_URI})
    with _client(MagicMock()) as client:
        off_tools = _tool_names(client)
        off_capabilities = _list(
            client, "initialize", {"protocolVersion": "2025-06-18"}
        )["capabilities"]
        refused = client.post(
            _MCP_PATH,
            json=_message("resources/read", {"uri": view.VIEW_RESOURCE_URI}),
        ).json()

    assert on_tools[-3:] == list(view.VIEW_TOOL_NAMES)
    assert off_tools == ["interact", "get_data"]
    assert "resources" in capabilities
    assert "resources" not in off_capabilities
    assert resources["resources"][0]["uri"] == view.VIEW_RESOURCE_URI
    assert read["contents"][0]["mimeType"] == view.VIEW_MIME_TYPE
    assert "error" in refused


def test_the_model_tools_are_model_only_when_the_view_is_on() -> None:
    with _client(MagicMock(), **_ON) as client:
        on = {tool["name"]: tool for tool in _list(client, "tools/list")["tools"]}
    with _client(MagicMock()) as client:
        off = {tool["name"]: tool for tool in _list(client, "tools/list")["tools"]}

    for name in ("interact", "get_data"):
        assert on[name]["_meta"] == {"ui": {"visibility": ["model"]}}
        assert "_meta" not in off[name]


def test_an_unknown_resource_is_refused() -> None:
    with _client(MagicMock(), **_ON) as client:
        body = client.post(
            _MCP_PATH, json=_message("resources/read", {"uri": "ui://other"})
        ).json()

    assert "error" in body
    assert "result" not in body


@pytest.mark.parametrize(
    ("tool", "arguments"),
    [
        ("show_view", {}),
        ("view_load", {"session_id": 3}),
        ("view_load", {"session_id": "s", "cursor": 3}),
        ("view_media", {"session_id": "s"}),
        ("view_media", {"session_id": "s", "name": "abc", "part": "0"}),
    ],
)
def test_a_view_tool_with_a_wrong_argument_is_an_invalid_request(
    tool: str, arguments: dict[str, Any]
) -> None:
    with _client(MagicMock(), **_ON) as client:
        result = _call(client, tool, arguments)

    assert result["isError"] is True
    assert _text(result)["error"]["code"] == "invalid_request"


def test_the_view_reads_a_media_file_of_its_session(tmp_path: Path) -> None:
    script = """
        import streamlit as st

        st.audio(b"RIFFsound", format="audio/wav")
    """
    with agent_served_app.served_app(tmp_path, script, dict(_ON)) as client:
        snapshot = _text(_call(client, "interact", {}))
        session_id = snapshot["session_id"]
        [audio] = [
            element
            for element in snapshot["tree"]["children"][0]["children"]
            if element["type"] == "audio"
        ]
        url = audio["props"]["url"]
        read = _call(client, "view_media", {"session_id": session_id, "name": url})
        refused = _call(
            client, "view_media", {"session_id": session_id, "name": "../../media/nope"}
        )
        no_session = _call(client, "view_media", {"session_id": "nobody", "name": url})

    assert read["isError"] is False
    media = _text(read)
    assert media["mime_type"] == "audio/wav"
    assert base64.b64decode(media["data"]) == b"RIFFsound"
    assert refused["isError"] is True
    assert _text(refused)["error"]["code"] == "invalid_request"
    assert _text(no_session)["error"]["code"] == "unknown_session"


def test_a_view_tool_needs_an_existing_session() -> None:
    with _client(MagicMock(), **_ON) as client:
        result = _call(client, "view_load", {"session_id": "nobody"})

    assert result["isError"] is True
    error = _text(result)["error"]
    assert error["code"] == "unknown_session"
    assert "`get_data` cannot start a session" in error["message"]


def _checkbox_values(loaded: dict[str, Any]) -> list[bool]:
    return [
        msg.delta.new_element.checkbox.value
        for msg in _messages(loaded)
        if msg.WhichOneof("type") == "delta"
        and msg.delta.new_element.WhichOneof("type") == "checkbox"
    ]


def test_a_view_stays_as_it_was_when_the_model_changes_the_session(
    tmp_path: Path,
) -> None:
    """A view loads the app as it is when the view opens. A later `interact`
    changes what a view opened after it shows, and leaves the first as it is.
    """
    with agent_served_app.served_app(tmp_path, _SCRIPT, dict(_ON)) as client:
        session_id = _text(_call(client, "interact", {}))["session_id"]
        shown = _call(client, "show_view", {"session_id": session_id})
        first = _text(_call(client, "view_load", {"session_id": session_id}))
        interacted = _call(
            client,
            "interact",
            {"session_id": session_id, "widget_state": {"check": True}},
        )
        second = _text(_call(client, "view_load", {"session_id": session_id}))

    assert shown["isError"] is False
    assert "but not change it" in shown["content"][0]["text"]
    kinds = [msg.WhichOneof("type") for msg in _messages(first)]
    assert kinds[0] == "new_session"
    assert "script_finished" in kinds
    assert first["cursor"] is None
    assert interacted["isError"] is False
    assert _checkbox_values(first) == [False]
    assert _checkbox_values(second) == [True]


def _elements(loaded: dict[str, Any], kind: str) -> list[Any]:
    return [
        getattr(msg.delta.new_element, kind)
        for msg in _messages(loaded)
        if msg.WhichOneof("type") == "delta"
        and msg.delta.new_element.WhichOneof("type") == kind
    ]


def test_a_view_shows_a_value_the_model_set_in_an_earlier_interaction(
    tmp_path: Path,
) -> None:
    script = """
        import streamlit as st

        st.checkbox("Check me", key="check")
        st.text_input("Name", key="name")
    """
    with agent_served_app.served_app(tmp_path, script, dict(_ON)) as client:
        session_id = _text(_call(client, "interact", {}))["session_id"]
        for widget_state in ({"check": True}, {"name": "Ada"}):
            _call(
                client,
                "interact",
                {"session_id": session_id, "widget_state": widget_state},
            )
        loaded = _text(_call(client, "view_load", {"session_id": session_id}))

    assert _checkbox_values(loaded) == [True]
    [name] = _elements(loaded, "text_input")
    assert name.value == "Ada"


def test_a_view_shows_the_value_a_callback_corrected(tmp_path: Path) -> None:
    script = """
        import streamlit as st

        def clamp():
            st.session_state.level = min(st.session_state.level, 50)

        st.slider("Level", 0, 100, key="level", on_change=clamp)
    """
    with agent_served_app.served_app(tmp_path, script, dict(_ON)) as client:
        session_id = _text(_call(client, "interact", {}))["session_id"]
        _call(
            client,
            "interact",
            {"session_id": session_id, "widget_state": {"level": 80}},
        )
        loaded = _text(_call(client, "view_load", {"session_id": session_id}))

    [slider] = _elements(loaded, "slider")
    assert list(slider.value) == [50]


def test_a_view_formats_a_choice_with_a_format_func_that_reads_session_state(
    tmp_path: Path,
) -> None:
    script = """
        import streamlit as st

        st.session_state.setdefault("prefix", "#")
        st.selectbox(
            "Pick",
            ["a", "b"],
            key="pick",
            format_func=lambda option: st.session_state.prefix + option,
        )
    """
    with agent_served_app.served_app(tmp_path, script, dict(_ON)) as client:
        session_id = _text(_call(client, "interact", {}))["session_id"]
        interacted = _call(
            client,
            "interact",
            {"session_id": session_id, "widget_state": {"pick": "#b"}},
        )
        loaded = _text(_call(client, "view_load", {"session_id": session_id}))

    assert interacted["isError"] is False
    [selectbox] = _elements(loaded, "selectbox")
    assert selectbox.raw_value == "#b"
    assert selectbox.set_value is True


def test_only_the_identity_that_created_the_session_can_use_its_view(
    tmp_path: Path,
) -> None:
    overrides = {**_ON, "server.trustedUserHeaders": {"X-Email": "email"}}
    with agent_served_app.served_app(tmp_path, _SCRIPT, overrides) as client:
        session_id = _text(
            _call(client, "interact", {}, headers={"X-Email": "a@example.com"})
        )["session_id"]
        own = _call(
            client,
            "view_load",
            {"session_id": session_id},
            headers={"X-Email": "a@example.com"},
        )
        other = _call(
            client,
            "view_load",
            {"session_id": session_id},
            headers={"X-Email": "b@example.com"},
        )

    assert own["isError"] is False
    assert other["isError"] is True
    assert _text(other)["error"]["code"] == "unknown_session"
    assert json.loads(own["content"][0]["text"])["cursor"] is None
