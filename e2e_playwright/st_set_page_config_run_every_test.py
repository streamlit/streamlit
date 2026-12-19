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

from playwright.sync_api import Locator, Page, expect

from e2e_playwright.shared.app_utils import (
    click_button,
    click_checkbox,
    expect_no_exception,
    get_element_by_key,
    select_radio_option,
)


def _expect_counter_advances(counter: Locator, times: int = 1) -> None:
    """Wait for a counter container's text to change ``times`` times."""
    current = counter.text_content()
    assert current is not None
    for _ in range(times):
        expect(counter).not_to_have_text(current, timeout=10000)
        current = counter.text_content()
        assert current is not None


def _expect_counter_unchanged(app: Page, counter: Locator, wait_ms: int = 2500) -> None:
    """Assert a counter container's text does not change over ``wait_ms``."""
    initial_text = counter.text_content()
    assert initial_text is not None
    app.wait_for_timeout(wait_ms)
    expect(counter).to_have_text(initial_text)


def test_page_run_every_lifecycle_and_fragments(app: Page) -> None:
    """Verify ticking, additive preservation, interval changes, disabling, and fragment composition."""
    page_counter = get_element_by_key(app, "page_counter")
    expect(page_counter).to_be_visible()

    # Initially "Off": counter must stay constant without user interaction.
    _expect_counter_unchanged(app, page_counter, wait_ms=1800)

    # Enable 1s auto-rerun and verify it ticks automatically multiple times.
    select_radio_option(app, option="1s", label="Auto-rerun mode")
    _expect_counter_advances(page_counter, times=2)

    # Subsequent chrome-only set_page_config(page_title=...) must keep run_every active.
    select_radio_option(app, option="Preserved chrome", label="Auto-rerun mode")
    expect(app).to_have_title("Preserved Title")
    _expect_counter_advances(page_counter, times=2)

    # Change interval to 3s and compose with @st.fragment(run_every=0.5).
    select_radio_option(app, option="3s", label="Auto-rerun mode")
    click_checkbox(app, "Enable auto fragment")

    fragment_counter = get_element_by_key(app, "fragment_counter")
    expect(fragment_counter).to_be_visible()

    # A scheduled fragment tick advances fragment_counter while page_counter stays unchanged.
    page_text_before_fragment_tick = page_counter.text_content()
    assert page_text_before_fragment_tick is not None
    _expect_counter_advances(fragment_counter, times=1)
    expect(page_counter).to_have_text(page_text_before_fragment_tick)

    # The slower full-page timer still advances page_counter on its own schedule.
    _expect_counter_advances(page_counter, times=1)

    # Triggering a fragment-only rerun must not cancel the page-level timer.
    click_button(app, "Trigger fragment")
    _expect_counter_advances(page_counter, times=1)

    # Explicit run_every=None disables page auto-rerun.
    click_checkbox(app, "Enable auto fragment")
    select_radio_option(app, option="Off", label="Auto-rerun mode")
    _expect_counter_unchanged(app, page_counter, wait_ms=3500)
    expect_no_exception(app)


def test_page_run_every_dialogs_and_multipage_navigation(app: Page) -> None:
    """Verify st.dialog pause/resume, About dialog non-pause, and multipage timer cleanup."""
    page_counter = get_element_by_key(app, "page_counter")

    select_radio_option(app, option="1s", label="Auto-rerun mode")
    _expect_counter_advances(page_counter, times=1)

    # Open user st.dialog: page auto-rerun must pause while it is open.
    click_button(app, "Open dialog")
    dialog = app.get_by_test_id("stDialog")
    expect(dialog).to_be_visible()
    expect(dialog).to_contain_text("User Modal")

    _expect_counter_unchanged(app, page_counter)
    expect(dialog).to_be_visible()

    # Close user dialog: auto-rerun resumes automatically.
    dialog.get_by_role("button", name="Close").click()
    expect(dialog).not_to_be_attached()
    _expect_counter_advances(page_counter, times=1)

    # Open app-chrome About dialog: page auto-rerun must NOT pause.
    app.get_by_test_id("stMainMenu").click()
    app.get_by_test_id("stMainMenuList").get_by_text("About").click()
    about_dialog = app.get_by_test_id("stDialog")
    expect(about_dialog).to_be_visible()
    expect(about_dialog).to_contain_text("Test about section")

    _expect_counter_advances(page_counter, times=1)
    expect(about_dialog).to_be_visible()
    about_dialog.get_by_role("button", name="Close").click()
    expect(about_dialog).not_to_be_attached()

    # Switch to the static page via st.switch_page: previous page's timer is cleared.
    click_button(app, "Switch to static page")
    static_counter = get_element_by_key(app, "static_counter")
    expect(static_counter).to_be_visible()

    _expect_counter_unchanged(app, static_counter)
    expect_no_exception(app)
