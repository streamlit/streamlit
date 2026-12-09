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
`server.enableAgentView` is on.
"""

from __future__ import annotations

import base64
import json
from typing import TYPE_CHECKING, Any, Final
from unittest.mock import MagicMock, patch

import pytest

from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.runtime.agent import interaction, view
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

_ON: Final = {"server.enableAgentView": True}
_SCRIPT: Final = """
    import streamlit as st

    checked = st.checkbox("Check me")
    st.write("checked" if checked else "unchecked")
"""


def _list(client: TestClient, method: str, params: Any = None) -> dict[str, Any]:
    response = client.post(_MCP_PATH, json=_message(method, params))
    assert response.status_code == 200, response.text
    result: dict[str, Any] = response.json()["result"]
    return result


def _tool_names(client: TestClient) -> list[str]:
    return [tool["name"] for tool in _list(client, "tools/list")["tools"]]


def _messages(polled: dict[str, Any]) -> list[ForwardMsg]:
    messages = []
    for encoded in polled["messages"]:
        msg = ForwardMsg()
        msg.ParseFromString(base64.b64decode(encoded))
        messages.append(msg)
    return messages


def _checkbox_toggle(widget_id: str) -> str:
    back_msg = BackMsg()
    widget = back_msg.rerun_script.widget_states.widgets.add()
    widget.id = widget_id
    widget.bool_value = True
    return base64.b64encode(back_msg.SerializeToString()).decode()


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

    assert on_tools[-len(view.VIEW_TOOL_NAMES) :] == list(view.VIEW_TOOL_NAMES)
    assert off_tools == ["interact", "get_data"]
    assert "resources" in capabilities
    assert "resources" not in off_capabilities
    assert resources["resources"][0]["uri"] == view.VIEW_RESOURCE_URI
    assert read["contents"][0]["mimeType"] == view.VIEW_MIME_TYPE
    assert "error" in refused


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
        ("view_poll", {"session_id": 3}),
        ("view_poll", {"session_id": "s", "cursor": 3}),
        ("view_send", {"session_id": "s"}),
        ("view_asset", {}),
        ("view_asset", {"name": 3}),
        ("view_asset", {"name": "vega.js", "part": "0"}),
        ("view_asset", {"session_id": "s"}),
        ("view_asset", {"session_id": "s", "name": "abc", "part": "0"}),
    ],
)
def test_a_view_tool_with_a_wrong_argument_is_an_invalid_request(
    tool: str, arguments: dict[str, Any]
) -> None:
    with _client(MagicMock(), **_ON) as client:
        result = _call(client, tool, arguments)

    assert result["isError"] is True
    assert _text(result)["error"]["code"] == "invalid_request"


def test_an_asset_needs_no_session_and_an_unknown_one_is_refused(
    tmp_path: Path,
) -> None:
    assets = tmp_path / "view-assets"
    assets.mkdir()
    (assets / "vega.js").write_text("window.vega = 1", encoding="utf-8")

    with (
        patch.object(view.file_util, "get_static_dir", return_value=str(tmp_path)),
        _client(MagicMock(), **_ON) as client,
    ):
        found = _call(client, "view_asset", {"name": "vega.js"})
        unknown = _call(client, "view_asset", {"name": "nope.js"})

    assert found["isError"] is False
    assert _text(found)["data"] == "window.vega = 1"
    assert unknown["isError"] is True
    assert _text(unknown)["error"]["code"] == "invalid_request"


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
        read = _call(client, "view_asset", {"session_id": session_id, "name": url})
        refused = _call(
            client, "view_asset", {"session_id": session_id, "name": "../../media/nope"}
        )
        no_session = _call(client, "view_asset", {"session_id": "nobody", "name": url})

    assert read["isError"] is False
    media = _text(read)
    assert media["mime_type"] == "audio/wav"
    assert base64.b64decode(media["data"]) == b"RIFFsound"
    assert refused["isError"] is True
    assert _text(refused)["error"]["code"] == "invalid_request"
    assert _text(no_session)["error"]["code"] == "unknown_session"


def test_a_view_tool_needs_an_existing_session() -> None:
    with _client(MagicMock(), **_ON) as client:
        result = _call(client, "view_poll", {"session_id": "nobody"})

    assert result["isError"] is True
    error = _text(result)["error"]
    assert error["code"] == "unknown_session"
    assert "`get_data` cannot start a session" in error["message"]


def test_a_view_follows_a_session_and_the_model_hears_of_its_changes(
    tmp_path: Path,
) -> None:
    """The view replays the app, sends a widget change that reruns it, and
    receives the rerun's messages. The model's next `interact` says the user
    changed the app, once.
    """
    with (
        patch.object(view, "POLL_WAIT_SECONDS", 5.0),
        agent_served_app.served_app(tmp_path, _SCRIPT, dict(_ON)) as client,
    ):
        snapshot = _text(_call(client, "interact", {}))
        session_id = snapshot["session_id"]
        shown = _call(client, "show_view", {"session_id": session_id})
        replay = _text(_call(client, "view_poll", {"session_id": session_id}))
        [checkbox] = [
            msg.delta.new_element.checkbox
            for msg in _messages(replay)
            if msg.WhichOneof("type") == "delta"
            and msg.delta.WhichOneof("type") == "new_element"
            and msg.delta.new_element.WhichOneof("type") == "checkbox"
        ]
        sent = _call(
            client,
            "view_send",
            {"session_id": session_id, "message": _checkbox_toggle(checkbox.id)},
        )
        update = _text(
            _call(
                client,
                "view_poll",
                {"session_id": session_id, "cursor": replay["cursor"]},
            )
        )
        reported = _text(_call(client, "interact", {"session_id": session_id}))
        again = _text(_call(client, "interact", {"session_id": session_id}))

    assert shown["isError"] is False
    assert replay["state"] == "live"
    assert replay["cursor"] is not None
    kinds = [msg.WhichOneof("type") for msg in _messages(replay)]
    assert kinds[0] == "new_session"
    assert "script_finished" in kinds
    assert sent["isError"] is False
    assert update["state"] == "live"
    assert update["messages"]
    assert reported["notices"] == [interaction.VIEW_CHANGED_NOTICE]
    assert "notices" not in again


def test_a_second_view_replaces_the_first(tmp_path: Path) -> None:
    with agent_served_app.served_app(tmp_path, _SCRIPT, dict(_ON)) as client:
        session_id = _text(_call(client, "interact", {}))["session_id"]
        first = _text(_call(client, "view_poll", {"session_id": session_id}))
        _text(_call(client, "view_poll", {"session_id": session_id}))
        stale = _text(
            _call(
                client,
                "view_poll",
                {"session_id": session_id, "cursor": first["cursor"]},
            )
        )

    assert stale == {"state": "replaced", "cursor": None, "messages": []}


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
            "view_poll",
            {"session_id": session_id},
            headers={"X-Email": "a@example.com"},
        )
        other = _call(
            client,
            "view_poll",
            {"session_id": session_id},
            headers={"X-Email": "b@example.com"},
        )

    assert own["isError"] is False
    assert other["isError"] is True
    assert _text(other)["error"]["code"] == "unknown_session"
    assert json.loads(own["content"][0]["text"])["state"] == "live"
