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

from playwright.sync_api import Page, expect

from e2e_playwright.conftest import wait_for_app_run
from e2e_playwright.shared.app_utils import click_button, expect_markdown


def test_st_stop_stops_script(app: Page):
    expect(app.get_by_test_id("stText")).to_have_count(1)

    expect(app.get_by_test_id("stText")).to_have_text("Text before stop")


def test_st_stop_in_callback_keeps_page_without_rerun(app: Page) -> None:
    """st.stop() in a callback runs the callback but doesn't rerun the app."""
    expect_markdown(app, "App runs: 1")

    click_button(app, "Count without rerun")
    # The page stays instead of going blank, and the script didn't rerun.
    expect(app.get_by_test_id("stText")).to_have_text("Text before stop")
    expect_markdown(app, "App runs: 1")
    expect_markdown(app, "Clicks: 0")

    click_button(app, "Open dialog without rerun")
    dialog = app.get_by_role("dialog")
    expect(dialog.get_by_text("Opened without a rerun")).to_be_visible()
    expect(app.get_by_text("App runs: 1", exact=True)).to_be_attached()

    app.keyboard.press("Escape")
    expect(dialog).not_to_be_attached()
    wait_for_app_run(app)
    expect(app.get_by_test_id("stText")).to_have_text("Text before stop")

    # The next rerun shows what the stopped callback stored.
    click_button(app, "Refresh")
    expect_markdown(app, "App runs: 2")
    expect_markdown(app, "Clicks: 1")

    # A fragment's stopping callback that fills a placeholder in it keeps the
    # rest of the fragment.
    click_button(app, "Fill fragment without rerun")
    expect_markdown(app, "Filled without rerun")
    expect_markdown(app, "Fragment content")
    expect(
        app.get_by_role("button", name="Fill fragment without rerun")
    ).to_be_visible()
    expect_markdown(app, "App runs: 2")
