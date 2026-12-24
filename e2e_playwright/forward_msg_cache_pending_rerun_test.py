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
from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import expect

from e2e_playwright.conftest import build_app_url, wait_until
from e2e_playwright.shared.app_utils import click_button, expect_markdown, goto_app
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg

if TYPE_CHECKING:
    from playwright.sync_api import Page, WebSocketRoute


def test_cached_message_survives_while_a_newer_rerun_is_pending(
    page: Page, app_base_url: str
):
    """A cached message that a pending rerun may still reference isn't removed when
    an earlier run finishes (#17265).

    Server messages are held back to make sure that the browser receives the finish of
    run 2, which expires the dataframe, only after it has requested run 3, which shows
    the dataframe again.
    """
    held_messages: list[str | bytes] = []
    sockets: list[WebSocketRoute] = []
    is_holding = False
    finished_runs = 0

    def on_web_socket(ws: WebSocketRoute) -> None:
        sockets.append(ws)

        def on_server_message(message: str | bytes) -> None:
            nonlocal finished_runs
            if is_holding:
                held_messages.append(message)
            else:
                ws.send(message)
            assert isinstance(message, bytes)
            if ForwardMsg.FromString(message).WhichOneof("type") == "script_finished":
                finished_runs += 1

        ws.connect_to_server().on_message(on_server_message)

    page.route_web_socket(lambda url: "_stcore/stream" in url, on_web_socket)
    goto_app(page, build_app_url(app_base_url, path="/"))
    expect(page.get_by_test_id("stDataFrame")).to_be_visible()
    wait_until(page, lambda: finished_runs == 1)

    click_button(page, "Rerun")
    expect_markdown(page, "Run: 1")
    expect(page.get_by_test_id("stDataFrame")).not_to_be_attached()
    wait_until(page, lambda: finished_runs == 2)

    is_holding = True
    rerun_button = page.get_by_role("button", name="Rerun")
    # Don't use click_button here: it waits for the run to finish in the browser.
    rerun_button.click()
    wait_until(page, lambda: finished_runs == 3)
    rerun_button.click()
    wait_until(page, lambda: finished_runs == 4)

    is_holding = False
    # The dataframe is sent as a reference to the cached message.
    assert any(
        ForwardMsg.FromString(message).WhichOneof("type") == "ref_hash"
        for message in held_messages
        if isinstance(message, bytes)
    )
    for message in held_messages:
        sockets[0].send(message)

    expect_markdown(page, "Run: 3")
    expect(page.get_by_test_id("stDataFrame")).to_be_visible()
    expect(page.get_by_role("dialog")).not_to_be_attached()
