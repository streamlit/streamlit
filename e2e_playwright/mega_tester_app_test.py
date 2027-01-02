# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

import re
from typing import TYPE_CHECKING

import pytest
from playwright.sync_api import FilePayload, Page, expect

from e2e_playwright.conftest import IframedPage, rerun_app, wait_for_app_run, wait_until
from e2e_playwright.shared.app_utils import (
    click_button,
    click_checkbox,
    click_toggle,
    expect_no_skeletons,
    fill_number_input,
    get_checkbox,
    get_element_by_key,
    get_number_input,
    get_text_input,
    open_popover,
    select_radio_option,
    select_selectbox_option,
)

if TYPE_CHECKING:
    from playwright.sync_api import ConsoleMessage, FrameLocator

    from e2e_playwright.shared.app_target import AppTarget


def is_expected_error(
    msg: ConsoleMessage, browser_name: str, *, uses_csp: bool
) -> bool:
    """Check if a console error is expected and should be ignored."""

    # Mapbox error is expected and should be ignored:
    if (
        msg.text == "Failed to load resource: net::ERR_CONNECTION_REFUSED"
        and "events.mapbox.com" in msg.location["url"]
    ):
        return True

    # There is an expected error with pydeck and firefox related to WebGL rendering
    # This seems to be an issue with firefox used with playwright:
    if re.search(r"deck:.*is null undefined", msg.text) and browser_name == "firefox":
        return True

    # deck.gl's luma.gl 9.3+ logs an error when WebGL2 is unavailable (headless Firefox CI):
    if (
        re.search(r"deck:.*Failed to create WebGL context", msg.text)
        and browser_name == "firefox"
    ):
        return True

    # TODO(lukasmasuch): Investigate why firefox is running into this eval issue:
    if (
        (
            "settings blocked a JavaScript eval (script-src) from being executed"
            in msg.text
        )
        and browser_name == "firefox"
        and uses_csp
    ):
        return True

    # TODO(lukasmasuch): Investigate why webkit is running into this blob: issue:
    return bool(
        msg.text == "Failed to load resource"
        and re.match(r"blob:https?://", msg.location["url"]) is not None
        and browser_name == "webkit"
        and uses_csp
    )


@pytest.fixture(scope="module")
def app_server_extra_args() -> list[str]:
    # Only used for local e2e server startup. In external SiS/host mode, the
    # local server is not started and the platform host-config must provide the
    # real allowed host origin.
    return ["--client.allowedOrigins", "http://localhost"]


def _send_host_message(
    app_target: AppTarget, external_iframe_selector: str, message: dict[str, object]
) -> None:
    # stCommVersion must match the frontend HOST_COMM_VERSION constant
    # (frontend/lib/src/hostComm/HostCommunicationManager.tsx); bump this if
    # that version ever changes.
    payload = {"stCommVersion": 1, **message}

    if app_target.mode == "external_host":
        iframe = app_target.page.locator(external_iframe_selector).first
        iframe.evaluate(
            "(iframe, payload) => iframe.contentWindow.postMessage(payload, '*')",
            payload,
        )
        return

    app_target.page.evaluate(
        "payload => window.postMessage(payload, window.location.origin)",
        payload,
    )


@pytest.mark.external_test(upload_test_assets=True)
def test_no_console_errors(app_target: AppTarget, browser_name: str) -> None:
    """Test that the app does not log any console errors."""
    console_errors = []

    def on_console_message(msg: ConsoleMessage) -> None:
        # Possible message types: "log", "debug", "info", "error", "warning", ...
        if msg.type == "error" and not is_expected_error(
            msg, browser_name, uses_csp=False
        ):
            # Each console message has text, location, etc.
            console_errors.append(
                {
                    "message": msg.text,
                    "url": msg.location["url"],
                    "line": msg.location["lineNumber"],
                    "column": msg.location["columnNumber"],
                }
            )

    app_target.page.on("console", on_console_message)

    # Make sure that all elements are rendered and no skeletons are shown:
    expect_no_skeletons(app_target.locator_context, timeout=25000)

    # There should be only one exception in the app:
    expect(app_target.get_by_test_id("stException")).to_have_count(1)

    # Check that title is visible:
    expect(app_target.get_by_text("🎈 Mega tester app", exact=True)).to_be_visible()

    # There should be no unexpected console errors:
    assert not console_errors, "Console errors were logged " + str(console_errors)


def test_mega_tester_app_in_iframe(iframed_app: IframedPage, browser_name: str) -> None:
    """Test that the mega tester app can be loaded within an iframe with CSP."""
    console_errors = []

    def on_console_message(msg: ConsoleMessage) -> None:
        # Possible message types: "log", "debug", "info", "error", "warning", ...
        if msg.type == "error" and not is_expected_error(
            msg, browser_name, uses_csp=True
        ):
            # Each console message has text, location, etc.
            console_errors.append(
                {
                    "message": msg.text,
                    "url": msg.location["url"],
                    "line": msg.location["lineNumber"],
                    "column": msg.location["columnNumber"],
                }
            )

    page: Page = iframed_app.page
    page.on("console", on_console_message)

    frame_locator: FrameLocator = iframed_app.open_app(None)

    wait_for_app_run(frame_locator)
    page.wait_for_load_state()

    # Make sure that all elements are rendered and no skeletons are shown:
    expect_no_skeletons(frame_locator, timeout=25000)

    # Check that title is visible:
    expect(frame_locator.get_by_text("🎈 Mega tester app", exact=True)).to_be_visible()
    expect(frame_locator.get_by_test_id("stException")).to_have_count(1)

    # Check that there are no dialogs (e.g. with errors) visible:
    expect(frame_locator.get_by_test_id("stDialog")).to_have_count(0)

    # There should be no unexpected console errors:
    assert not console_errors, "Console errors were logged " + str(console_errors)


@pytest.mark.performance
@pytest.mark.repeat(5)  # only repeat 5 times since otherwise it would take too long
def test_mega_tester_app_rendering_performance(app: Page) -> None:
    """Test the performance of the mega tester app rendering."""
    # Rerun the app 5 times:
    for _ in range(5):
        rerun_app(app)


@pytest.mark.external_test
def test_mega_tester_app_uploads_small_file(app_target: AppTarget) -> None:
    """A small file uploads end to end and reaches a settled, error-free state.

    This is the only coverage that drives the ``/_stcore/upload_file`` route
    against a hosted app; the other external tests assert rendering, console
    errors, and host messaging. Uploads are a separate round trip that hosting
    can break on its own — via XSRF handling, session affinity, proxy body
    limits, or path rewriting — without anything else looking wrong.

    The payload is only a few hundred bytes, so a failure points at the upload
    round trip itself rather than at a hosting body-size limit.
    """
    uploader = app_target.locator(".st-key-file_input")

    # Below the md breakpoint (768px), e.g. in a narrow preview iframe, an expanded
    # sidebar opens as an overlay and marks `stMain` inert, blocking the uploader.
    # Check width and sidebar state rather than `inert` directly: the frontend only
    # applies `inert` after measuring its width, so it could be missing right away.
    # A saved browser state can leave the sidebar collapsed, so check that too.
    main = app_target.get_by_test_id("stMain")
    is_narrow = app_target.locator("body").evaluate("() => window.innerWidth < 768")
    sidebar_expanded = (
        app_target.get_by_test_id("stSidebar").get_attribute("data-collapsed")
        == "false"
    )
    if is_narrow and sidebar_expanded:
        try:
            expect(main).to_have_attribute("inert", "", timeout=5000)
        except AssertionError:
            # Apps that predate the modal overlay sidebar never mark `stMain` inert,
            # and there the click on the uploader itself closes the sidebar.
            pass
        else:
            # Press Escape rather than clicking: `press` focuses the button
            # directly, so host chrome covering the iframe can't intercept it.
            app_target.get_by_test_id("stSidebarCollapseButton").get_by_role(
                "button"
            ).press("Escape")
    expect(main).not_to_have_attribute("inert", "")

    uploader.scroll_into_view_if_needed()

    with app_target.page.expect_file_chooser() as file_chooser_info:
        uploader.get_by_test_id("stFileUploaderDropzone").click()

    file_chooser_info.value.set_files(
        files=[
            FilePayload(
                name="upload_probe.csv",
                mimeType="text/csv",
                buffer=b"col_a,col_b\n" + b"1,2\n" * 40,
            )
        ]
    )

    app_target.wait_for_run()

    expect(uploader.get_by_test_id("stFileChipName")).to_have_text(
        "upload_probe.csv", use_inner_text=True
    )
    # The chip name alone renders while the PUT is still in flight, so assert the
    # terminal state: the spinner exists only during upload, and the alert only on
    # error. Together these fail a stalled or rejected round trip.
    expect(uploader.get_by_test_id("stFileChipIconSpinner")).to_have_count(0)
    expect(uploader.get_by_role("alert")).to_have_count(0)


@pytest.mark.external_test(upload_test_assets=True)
def test_mega_tester_app_renders_expected_content(app_target: AppTarget) -> None:
    expect_no_skeletons(app_target.locator_context, timeout=25000)

    expect(app_target.get_by_text("🎈 Mega tester app", exact=True)).to_be_visible()
    mandatory_headings = [
        "Packages and magic",
        "Map and media elements",
        "Data display elements",
        "Chart elements",
        "Custom UI elements",
        "Input widgets",
        "Text elements",
        "Block elements",
        "Navigation elements",
        "Streamlit context",
        "Utility elements",
        "Stop behavior",
    ]
    for heading in mandatory_headings:
        expect(
            app_target.get_by_role("heading", name=heading, exact=True)
        ).to_be_visible()

    authentication_heading = app_target.get_by_role(
        "heading", name="Authentication", exact=True
    )
    wait_until(
        app_target.page,
        lambda: authentication_heading.count() in {0, 1},
        timeout=10000,
    )
    if authentication_heading.count() == 1:
        expect(authentication_heading).to_be_visible()

    # Packages + magic: verify semantic content, not just section presence.
    expect(app_target.get_by_test_id("stDataFrame").first).to_contain_text("Python")
    expect(app_target.get_by_test_id("stDataFrame").first).to_contain_text("Streamlit")
    expect(
        app_target.get_by_test_id("stCode").filter(has_text="Abracowdabra")
    ).to_be_visible()
    expect(app_target.get_by_text("Magic bare expression", exact=True)).to_be_visible()

    # Media and data display.
    expect(app_target.get_by_text("Generated image", exact=True)).to_be_visible()
    expect(app_target.get_by_test_id("stImage").first).to_be_visible()
    expect(app_target.get_by_test_id("stAudio").first).to_be_visible()
    expect(
        app_target.get_by_role("button", name="Download data as CSV", exact=True)
    ).to_be_visible()
    expect(
        app_target.get_by_role("heading", name="Paginated sample rows", exact=True)
    ).to_be_visible()
    expect(
        app_target.locator(".st-key-mega_sample_pagination")
        .get_by_test_id("stPagination")
        .first
    ).to_be_visible()
    expect(app_target.get_by_text("Showing page 1 of 5", exact=True)).to_be_visible()
    column_config_heading = app_target.get_by_role(
        "heading", name="Column config matrix", exact=True
    )
    if column_config_heading.count() == 1:
        expect(column_config_heading).to_be_visible()
        # Column headers can be virtualized/off-screen; assert presence rather than visibility.
        expect(app_target.get_by_text("TextColumn", exact=True)).to_have_count(1)
        expect(app_target.get_by_test_id("stTable")).to_be_visible()
    metric_cards = app_target.get_by_test_id("stMetric")
    expect(metric_cards.first).to_contain_text("Metric")
    expect(metric_cards.first).to_contain_text("42")
    expect(metric_cards.first).to_contain_text("2")
    expect(metric_cards.filter(has_text="Metric positive")).to_have_count(1)
    expect(metric_cards.filter(has_text="Metric negative")).to_have_count(1)
    expect(metric_cards.filter(has_text="Metric neutral")).to_have_count(1)
    expect(
        app_target.get_by_test_id("stJson").filter(has_text="timezone").first
    ).to_be_visible()

    # Charts: ensure multiple concrete chart outputs rendered.
    # The mega tester app always renders at least four Vega charts.
    vega_charts = app_target.get_by_test_id("stVegaLiteChart")
    expect(vega_charts.nth(3)).to_be_visible()
    expect(vega_charts.first).to_be_visible()
    plotly_charts = app_target.get_by_test_id("stPlotlyChart")
    wait_until(
        app_target.page,
        lambda: plotly_charts.count() in {0, 1},
        timeout=10000,
    )
    if plotly_charts.count() == 1:
        expect(plotly_charts.first).to_be_visible()
    else:
        expect(plotly_charts).to_have_count(0)
    expect(app_target.get_by_test_id("stGraphVizChart").first).to_be_visible()
    expect(app_target.get_by_test_id("stMermaidChart").first).to_be_visible()
    expect(app_target.get_by_test_id("stEChartsChart").first).to_be_visible()
    expect(app_target.get_by_test_id("stEChartsChartError")).to_have_count(0)

    # Custom UI: verify HTML component iframe and unsafe markdown output.
    custom_html_iframe = app_target.locator(
        "iframe[srcdoc*='Bold green HTML text']"
    ).first
    expect(custom_html_iframe).to_be_visible()
    expect(custom_html_iframe).to_have_attribute(
        "srcDoc", re.compile(r"Bold green HTML text|Click me")
    )
    expect(app_target.get_by_text("Unsafe markdown HTML", exact=True)).to_be_visible()

    # Text elements should render concrete messages.
    expect(
        app_target.get_by_role("heading", name="Title with tooltip", exact=True)
    ).to_be_visible()
    expect(app_target.get_by_text("Warning", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Warning with icon", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Error", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Error with icon", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Info", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Info with icon", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Success", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Success with icon", exact=True)).to_be_visible()
    expect(
        app_target.get_by_text("Loading generated summary...", exact=True)
    ).to_be_visible()
    expect(app_target.locator(".stMarkdownShimmer").first).to_be_visible()
    expect(
        app_target.get_by_role("heading", name="Header with blue divider", exact=True)
    ).to_be_visible()
    expect(
        app_target.get_by_role(
            "heading", name="Header with rainbow divider", exact=True
        )
    ).to_be_visible()
    expect(app_target.get_by_test_id("stException")).to_contain_text(
        "Example exception"
    )
    expect(
        app_target.get_by_role("link", name="Link button", exact=True)
    ).to_be_visible()

    # Inputs + blocks + utility content.
    expect(app_target.get_by_text("Textbox", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Number", exact=True)).to_be_visible()
    expect(
        app_target.get_by_role("button", name=re.compile(r"Button primary"))
    ).to_be_visible()
    expect(
        app_target.get_by_role("button", name=re.compile(r"Button tertiary"))
    ).to_be_visible()
    expect(
        app_target.get_by_test_id("stMenuButton").filter(has_text="Menu button").first
    ).to_be_visible()
    expect(app_target.get_by_text("Accept new options", exact=True)).to_be_visible()
    file_uploader_mode = app_target.get_by_text("File uploader mode", exact=True)
    if file_uploader_mode.count() == 1:
        expect(file_uploader_mode).to_be_visible()
    expect(app_target.get_by_text("Dialog width", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Dialog dismissible", exact=True)).to_be_visible()
    show_camera_input = app_target.get_by_text("Show camera input", exact=True)
    if show_camera_input.count() == 1:
        expect(show_camera_input).to_be_visible()
    wide_mode = app_target.get_by_text("Wide mode", exact=True)
    if wide_mode.count() == 1:
        expect(wide_mode).to_be_visible()
    expect(app_target.get_by_text("Sidebar widgets", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Sidebar expander", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Sidebar write API", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Selectbox", exact=True)).to_be_visible()
    expect(app_target.get_by_role("tab", name="Tab A", exact=True)).to_be_visible()
    expect(app_target.get_by_role("tab", name="Tab B", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Expander", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Bordered left column", exact=True)).to_be_visible()
    expect(
        app_target.get_by_text("Bordered container content", exact=True)
    ).to_be_visible()
    expect(app_target.get_by_text("Echo", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Text before stop", exact=True)).to_be_visible()
    expect(app_target.get_by_text("Text after stop", exact=True)).to_be_visible()

    # Negatives for initial state.
    expect(app_target.get_by_test_id("stDialog")).to_have_count(0)
    expect(app_target.get_by_text("Form submitted", exact=True)).to_have_count(0)

    if app_target.get_by_role("heading", name="PDF element", exact=True).count() == 1:
        pdf_container = app_target.get_by_test_id("pdf-container").first
        expect(pdf_container).to_be_visible(timeout=30000)
        expect(pdf_container.get_by_test_id("pdf-loading")).to_be_hidden(timeout=30000)
        expect(pdf_container.locator('[data-index="0"]').first).to_be_visible(
            timeout=30000
        )


@pytest.mark.external_test(upload_test_assets=True)
def test_host_communication_can_disable_and_enable_inputs(
    app_target: AppTarget, external_iframe_selector: str
) -> None:
    if app_target.mode == "external_direct":
        pytest.skip(
            "Host communication requires a host page or same-window local mode."
        )

    button = app_target.locator(".st-key-button").get_by_role("button").first
    button.scroll_into_view_if_needed()
    expect(button).to_be_enabled()

    _send_host_message(
        app_target,
        external_iframe_selector,
        {"type": "SET_INPUTS_DISABLED", "disabled": True},
    )
    expect(button).to_be_disabled()

    _send_host_message(
        app_target,
        external_iframe_selector,
        {"type": "SET_INPUTS_DISABLED", "disabled": False},
    )
    expect(button).to_be_enabled()


@pytest.mark.external_test(upload_test_assets=True)
def test_scoped_container_themes_follow_host_theme(
    app_target: AppTarget, external_iframe_selector: str
) -> None:
    """Scoped container themes resolve against a theme pushed by the host."""
    if app_target.mode == "external_direct":
        pytest.skip(
            "Host communication requires a host page or same-window local mode."
        )

    app_target.wait_for_loaded()
    mode_aware = app_target.locator(".st-key-scoped_theme_mode_aware")
    # Skip only when the app reports that its Streamlit version predates
    # `st.container(theme=...)`. Otherwise a missing scope is a failure.
    if app_target.get_by_text("Scoped container themes are not supported.").count() > 0:
        pytest.skip("The app under test does not support `st.container(theme=...)`.")
    expect(mode_aware).to_be_visible()
    mode_aware.scroll_into_view_if_needed()
    # Older apps under test may not support `st.card(theme=...)`. Otherwise the
    # card is required.
    card = app_target.locator(".st-key-scoped_theme_card_mode_aware").get_by_test_id(
        "stCard"
    )
    card_supported = (
        app_target.get_by_text("Scoped card themes are not supported.").count() == 0
    )
    if card_supported:
        expect(card).to_be_visible()

    def push_host_theme(base: int, background: str, text: str) -> None:
        _send_host_message(
            app_target,
            external_iframe_selector,
            {
                "type": "SET_CUSTOM_THEME_CONFIG",
                "themeInfo": {
                    "primaryColor": "#1ED760",
                    "backgroundColor": background,
                    "textColor": text,
                    "base": base,
                },
            },
        )

    # A mode-aware scope follows the host's mode in both directions. Explicit
    # `base` precedence depends on the app's config, so `hostframe_app_test.py`
    # covers it with a fixture that controls that config.
    push_host_theme(1, "#121212", "#FFFFFF")
    expect(app_target.get_by_test_id("stApp")).to_have_css(
        "background-color", "rgb(18, 18, 18)"
    )
    expect(mode_aware).to_have_css("background-color", "rgb(76, 5, 25)")
    if card_supported:
        expect(card).to_have_css("background-color", "rgb(76, 5, 25)")

    push_host_theme(0, "#FAFAFA", "#111111")
    expect(app_target.get_by_test_id("stApp")).to_have_css(
        "background-color", "rgb(250, 250, 250)"
    )
    expect(mode_aware).to_have_css("background-color", "rgb(255, 228, 230)")
    if card_supported:
        expect(card).to_have_css("background-color", "rgb(255, 228, 230)")


def test_mega_tester_app_interactions_validate_behavior(app: Page) -> None:
    textbox = get_text_input(app, "Textbox")
    textbox.locator("input").first.fill("Ada")
    textbox.locator("input").first.press("Enter")
    wait_for_app_run(app)
    expect(textbox.locator("input").first).to_have_value("Ada")

    fill_number_input(app, "Number", 7)
    number_input = get_number_input(app, "Number")
    expect(number_input.locator("input").first).to_have_value(re.compile(r"7"))

    click_checkbox(app, "Checkbox")
    expect(get_checkbox(app, "Checkbox").locator("input").first).to_be_checked()

    select_radio_option(app, option="dog", label="Radio")
    expect(
        app.get_by_test_id("stRadio")
        .filter(has_text="Radio")
        .get_by_role("radio", name="dog", exact=True)
    ).to_be_checked()

    click_toggle(app, "Accept new options")
    wait_for_app_run(app)
    select_selectbox_option(app, "Selectbox", "dog")
    # The selected value lives in the input element's value attribute (not text
    # content) because we use a ComboBox <input> instead of a display div.
    expect(
        app.get_by_test_id("stSelectbox").filter(has_text="Selectbox").locator("input")
    ).to_have_value("dog")

    form_text = get_text_input(app, "Form text")
    form_text.locator("input").first.fill("hello")
    app.get_by_role("button", name="Submit form").first.click()
    wait_for_app_run(app)
    expect(app.get_by_text("Form submitted", exact=True)).to_be_visible()

    click_button(app, "Write stream")
    expect(app.get_by_text("lorem ipsum", exact=False)).to_be_visible()
    expect(app.get_by_text("dolor sit amet", exact=False)).to_be_visible()

    app.get_by_role("button", name=re.compile(r"Button primary")).first.click()
    wait_for_app_run(app)
    expect(
        app.get_by_text("You pressed the primary button", exact=True)
    ).to_be_visible()
    app.get_by_role("button", name=re.compile(r"Button tertiary")).first.click()
    wait_for_app_run(app)
    expect(
        app.get_by_text("You pressed the tertiary button", exact=True)
    ).to_be_visible()

    menu_button = (
        app.get_by_test_id("stMenuButton").filter(has_text="Menu button").first
    )
    menu_button.get_by_test_id("stMenuButtonButton").first.click()
    menu_body = app.get_by_test_id("stMenuButtonBody")
    expect(menu_body).to_be_visible()
    menu_body.get_by_text("Export CSV", exact=True).click()
    wait_for_app_run(app)
    expect(
        app.get_by_text("Menu button selected: Export CSV", exact=True)
    ).to_be_visible()

    pagination = get_element_by_key(app, "mega_sample_pagination").get_by_test_id(
        "stPagination"
    )
    expect(pagination).to_be_visible()
    pagination.get_by_test_id("stPaginationNext").click()
    wait_for_app_run(app)
    expect(app.get_by_text("Showing page 2 of 5", exact=True)).to_be_visible()

    # Expander should hide content until opened.
    expect(app.get_by_text("Expander content", exact=True)).to_be_hidden()
    app.get_by_text("Expander", exact=True).click()
    expect(app.get_by_text("Expander content", exact=True)).to_be_visible()
    expect(app.get_by_text("Sidebar expander content", exact=True)).to_be_hidden()
    app.get_by_text("Sidebar expander", exact=True).click()
    expect(app.get_by_text("Sidebar expander content", exact=True)).to_be_visible()

    # Popover content should only appear when opened.
    expect(app.get_by_test_id("stPopoverBody")).to_have_count(0)
    popover_container = open_popover(app, "Popover")
    expect(popover_container).to_contain_text("Popover content")

    # Tab content should switch when selecting tabs.
    expect(app.get_by_text("Tab A content", exact=True)).to_be_visible()
    app.get_by_role("tab", name="Tab B", exact=True).click()
    expect(app.get_by_text("Tab B content", exact=True)).to_be_visible()

    click_button(app, "Open dialog item 1")
    expect(app.get_by_test_id("stDialog")).to_have_count(1)
    dialog_reason = get_text_input(app, "Dialog reason")
    dialog_reason.locator("input").first.fill("because")
    click_button(app, "Submit dialog")
    expect(
        app.get_by_text("Dialog result item=1 reason=because", exact=True)
    ).to_be_visible()
    expect(app.get_by_test_id("stDialog")).to_have_count(0)

    select_selectbox_option(app, "Navigation position", "hidden")
    expect(app.get_by_text("Home page", exact=True)).to_be_visible()
    expect(app.get_by_test_id("stSidebarNav")).not_to_be_visible()
    expect(app.get_by_test_id("stTopNavLink")).to_have_count(0)

    select_selectbox_option(app, "Navigation position", "sidebar")
    expect(app.get_by_test_id("stSidebarNav")).to_be_visible()
    app.get_by_test_id("stSidebarNavLink").filter(has_text="About").first.click()
    wait_for_app_run(app)
    expect(app.get_by_text("About page", exact=True)).to_be_visible()
    app.get_by_test_id("stSidebarNavLink").filter(has_text="Contact").first.click()
    wait_for_app_run(app)
    expect(app.get_by_text("Contact page", exact=True)).to_be_visible()

    click_toggle(app, "Many pages")
    expect(
        app.get_by_test_id("stSidebarNavLink").filter(has_text="About")
    ).to_have_count(0)
    # Flatten sections so Logs is always directly clickable.
    click_toggle(app, "Navigation sections")
    app.get_by_test_id("stSidebarNavLink").filter(
        has_text="Data visualizations"
    ).first.click()
    wait_for_app_run(app)
    expect(app.get_by_text("Data visualizations page", exact=True)).to_be_visible()

    select_selectbox_option(app, "Navigation position", "top")
    expect(app.get_by_test_id("stSidebarNav")).not_to_be_visible()
    top_nav_items = app.locator(
        '[data-testid="stTopNavLink"], [data-testid="stTopNavSection"]'
    )
    expect(top_nav_items.first).to_be_visible()

    expect(app.get_by_test_id("stChatInput")).to_have_count(1)
    click_toggle(app, "Show chat input at bottom")
    wait_for_app_run(app)
    expect(app.get_by_test_id("stChatInput")).to_have_count(1)

    expect(app.get_by_text("Text after stop", exact=True)).to_be_visible()
    click_button(app, "Run st.stop")
    expect(app.get_by_text("Text before stop", exact=True)).to_be_visible()
    # Negative: content after st.stop should not be rendered after button click.
    expect(app.get_by_text("Text after stop", exact=True)).to_have_count(0)

    click_toggle(app, "Disable widgets")
    expect(get_text_input(app, "Textbox").locator("input").first).to_be_disabled()
