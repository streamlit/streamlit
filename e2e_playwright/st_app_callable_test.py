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

"""E2E tests for single-file callable entrypoints with st.App(main)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from playwright.sync_api import expect

from e2e_playwright.conftest import build_app_url, wait_for_app_run
from e2e_playwright.shared.app_utils import get_button, get_text_input

if TYPE_CHECKING:
    from playwright.sync_api import Page


def test_callable_app_scenario(app: Page, app_base_url: str) -> None:
    """Verify single-file callable st.App UI, reruns, fragments, navigation, routes, static, and health."""
    # === Part 1: Initial render & no __main__ re-entry ===
    expect(app.get_by_text("Callable st.App Test")).to_be_visible()
    expect(app.get_by_text("Main runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Main guard entered: False", exact=True)).to_be_visible()
    expect(app.get_by_text("Counter: 0", exact=True)).to_be_visible()
    expect(app.get_by_text("Fragment counter: 0", exact=True)).to_be_visible()

    # Negative assertion: no exception should be rendered.
    expect(app.get_by_test_id("stException")).to_have_count(0)

    # === Part 2: Widget interactions trigger full callable reruns ===
    get_button(app, "Increment main").click()
    wait_for_app_run(app)
    expect(app.get_by_text("Counter: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Main runs: 2", exact=True)).to_be_visible()

    name_input = get_text_input(app, "Enter name").locator("input").first
    name_input.fill("Streamlit")
    name_input.press("Enter")
    wait_for_app_run(app)
    expect(app.get_by_text("Hello, Streamlit!", exact=True)).to_be_visible()
    expect(app.get_by_text("Main runs: 3", exact=True)).to_be_visible()

    # === Part 3: Fragment rerun does NOT re-invoke top-level main() ===
    get_button(app, "Increment fragment").click()
    wait_for_app_run(app)
    expect(app.get_by_text("Fragment counter: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Main runs: 3", exact=True)).to_be_visible()

    # === Part 4: Multipage st.navigation created inside main() ===
    app.get_by_test_id("stSidebarNav").get_by_text("Details", exact=True).click()
    wait_for_app_run(app)
    expect(app.get_by_text("Details Page")).to_be_visible()
    expect(
        app.get_by_text("Rendered from callable multipage navigation")
    ).to_be_visible()
    expect(app.get_by_test_id("stException")).to_have_count(0)

    # === Part 5: Custom ASGI route, static serving, and script health check ===
    ping_response = app.request.get(build_app_url(app_base_url, path="/api/ping"))
    assert ping_response.status == 200
    assert ping_response.json() == {"status": "ok", "mode": "callable"}

    static_response = app.request.get(
        build_app_url(app_base_url, path="/app/static/test.css")
    )
    assert static_response.status == 200
    assert static_response.headers.get("x-content-type-options") == "nosniff"

    health_response = app.request.get(
        build_app_url(app_base_url, path="/_stcore/script-health-check")
    )
    assert health_response.status == 200
    assert health_response.text() == "ok"
