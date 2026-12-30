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

import pytest
from playwright.sync_api import Locator, Page, expect

from e2e_playwright.conftest import (
    ImageCompareFunction,
    build_app_url,
    wait_for_app_loaded,
    wait_for_app_run,
    wait_until,
)
from e2e_playwright.shared.app_utils import (
    click_button,
    click_checkbox,
    expect_prefixed_markdown,
    get_element_by_key,
    goto_app,
)


def main_heading(app: Page) -> Locator:
    return app.get_by_test_id("stHeading").nth(0)


def page_heading(app: Page) -> Locator:
    return app.get_by_test_id("stHeading").nth(1)


def check_field(
    app: Page,
    *,
    hide_sidebarnav: bool = False,
    dynamic_pages: bool = False,
    add_sidebar_elements: bool = False,
) -> None:
    if hide_sidebarnav:
        click_checkbox(app, "Hide sidebar")

    if dynamic_pages:
        click_checkbox(app, "Change navigation dynamically")

    if add_sidebar_elements:
        click_checkbox(app, "Show sidebar elements")


expected_page_order = [
    "page 2",
    "Different Title",
    "page 4",
    "page 5",
    "slow page",
    "page 7",
    "page 8",
    "page 9",
    "page 10",
    "page 11",
    "page 12",
    "Págé_Wíth_Spêcîãl_Chäracters",
    "page 14",
]


def get_page_link(
    app: Page, page_name: str, page_order: list[str] = expected_page_order
) -> Locator:
    return (
        app.get_by_test_id("stSidebarNav").locator("a").nth(page_order.index(page_name))
    )


def expect_page_order(app: Page, page_order: list[str] = expected_page_order):
    """Test that the page order is correct."""
    nav = app.get_by_test_id("stSidebarNav")
    for i, title in enumerate(page_order):
        expect(nav.locator("a").nth(i)).to_contain_text(title)


def test_loads_main_script_on_initial_page_load(app: Page):
    """Test that the main script is loaded on initial page load."""
    expect(main_heading(app)).to_contain_text("Main Page")


def test_renders_sidebar_nav_correctly(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the sidebar nav is rendered correctly."""
    assert_snapshot(themed_app.get_by_test_id("stSidebarNav"), name="mpa-sidebar_nav")


def test_can_switch_between_pages_by_clicking_on_sidebar_links(app: Page):
    """Test that we can switch between pages by clicking on sidebar links."""
    get_page_link(app, "Different Title").click()
    wait_for_app_run(app)
    expect(page_heading(app)).to_contain_text("Page 3")


@pytest.mark.performance
def test_switching_pages_performance(app: Page):
    """Test that we can switch between pages by clicking on sidebar links."""
    get_page_link(app, "Different Title").click()
    wait_for_app_run(app)
    expect(page_heading(app)).to_contain_text("Page 3")


def test_main_script_persists_across_page_changes(app: Page):
    """Test that we can switch between pages and content from main script persists."""
    get_page_link(app, "Different Title").click()
    wait_for_app_run(app)
    expect(main_heading(app)).to_contain_text("Main Page")


def test_main_script_widgets_persist_across_page_changes(app: Page):
    """Test that we can switch between pages and widgets from main script persists."""
    slider = app.get_by_test_id("stSlider").get_by_role("slider")
    slider.press("ArrowRight")
    wait_for_app_run(app, wait_delay=500)

    get_page_link(app, "page 5").click()
    wait_for_app_run(app)
    expect(app.get_by_test_id("stMarkdown").nth(0)).to_contain_text("x is 1")


def test_context_url(app: Page, app_base_url: str):
    """Test that the page url_path is correct."""

    expected_url = build_app_url(app_base_url)
    expect_prefixed_markdown(app, "Context URL:", expected_url)

    get_page_link(app, "Different Title").click()
    wait_for_app_run(app)
    new_expected_url = build_app_url(app_base_url, path="/page_3")
    expect_prefixed_markdown(app, "Context URL:", new_expected_url)


def test_supports_navigating_to_page_directly_via_url(app: Page, app_base_url: str):
    """Test that we can navigate to a page directly via URL."""
    goto_app(app, build_app_url(app_base_url, path="/page_5"))

    expect(page_heading(app)).to_contain_text("Page 5")


def test_supports_navigating_to_page_directly_via_url_path(
    app: Page, app_base_url: str
):
    """Test that we can navigate to a page directly via URL. using the url_path."""
    goto_app(app, build_app_url(app_base_url, path="/my_url_path"))
    expect(app).to_have_url(build_app_url(app_base_url, path="/my_url_path"))
    expect(page_heading(app)).to_contain_text("Page 8")


def test_can_switch_between_pages_and_edit_widgets(app: Page):
    """Test that we can switch between pages and page widgets do not persist."""
    get_page_link(app, "Different Title").click()
    wait_for_app_run(app, wait_delay=1000)

    slider = app.get_by_test_id("stSlider").get_by_role("slider").nth(1)
    slider.press("ArrowRight")
    wait_for_app_run(app)
    expect(app.get_by_test_id("stMarkdown").nth(1)).to_contain_text("x is 1")

    get_page_link(app, "page 2").click()
    wait_for_app_run(app, wait_delay=1000)

    get_page_link(app, "Different Title").click()
    wait_for_app_run(app, wait_delay=1000)

    expect(app.get_by_test_id("stMarkdown").nth(1)).to_contain_text("x is 0")


def test_titles_are_set_correctly(app: Page):
    """Test that page titles work as expected."""
    expect_page_order(app)


def test_page_titles_support_markdown(app: Page):
    """Test that page titles render markdown formatting."""
    nav = app.get_by_test_id("stSidebarNav")

    # Verify bold rendering for "**Different** Title"
    bold_link = nav.locator("a").filter(has_text="Different Title")
    expect(bold_link.locator("strong")).to_have_text("Different")

    # Verify italic rendering for "*slow* page"
    italic_link = nav.locator("a").filter(has_text="slow page")
    expect(italic_link.locator("em")).to_have_text("slow")

    # Verify inline code rendering for "page `11`"
    code_link = nav.locator("a").filter(has_text="page 11")
    expect(code_link.locator("code")).to_have_text("11")


def test_section_headers_support_markdown(app: Page):
    """Test that section headers render markdown formatting."""
    click_checkbox(app, "Test Markdown Section Headers")
    wait_for_app_run(app)

    nav = app.get_by_test_id("stSidebarNav")

    # Verify bold rendering for "**Bold** Section"
    bold_section = nav.get_by_test_id("stNavSectionHeader").filter(
        has_text="Bold Section"
    )
    expect(bold_section.locator("strong")).to_have_text("Bold")

    # Verify italic rendering for "*Italic* Section"
    italic_section = nav.get_by_test_id("stNavSectionHeader").filter(
        has_text="Italic Section"
    )
    expect(italic_section.locator("em")).to_have_text("Italic")

    # Verify material icon rendering for ":material/settings: Icon Section"
    icon_section = nav.get_by_test_id("stNavSectionHeader").filter(
        has_text="Icon Section"
    )
    # The StreamlitMarkdown component renders material icons as <span role="img">
    # with aria-label containing the icon name
    expect(icon_section.get_by_role("img", name="settings icon")).to_be_visible()


def test_dynamic_pages(themed_app: Page, assert_snapshot: ImageCompareFunction):
    """Test that dynamic pages are defined."""
    check_field(themed_app, dynamic_pages=True)
    wait_for_app_run(themed_app)

    nav = themed_app.get_by_test_id("stSidebarNav")
    expect_page_order(themed_app, ["page 2", "Different Title", "page 5", "page 9"])

    assert_snapshot(nav, name="dynamic-pages")


def test_show_not_found_dialog(app: Page, app_base_url: str):
    """Test that we show a not found dialog if the page doesn't exist."""
    goto_app(app, build_app_url(app_base_url, path="/not_a_page"))

    expect(app.locator('[role="dialog"]')).to_contain_text("Page not found")


def test_section_headers_can_be_collapsed_and_expanded(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that section headers can be collapsed and expanded, and chevron shows on hover."""
    section_headers = themed_app.get_by_test_id("stNavSectionHeader")
    section_1_header = section_headers.nth(0)
    expect(section_1_header).to_contain_text("Section 1")

    # Screenshot test for chevron on hover
    section_1_header.hover()
    assert_snapshot(section_1_header, name="mpa-section-header-hover")
    # move mouse away to avoid flakiness
    themed_app.mouse.move(0, 0)

    page_links = themed_app.get_by_test_id("stSidebarNav").locator("a")
    expect(page_links).to_have_count(13)

    # Collapse Section 1
    section_1_header.click()
    expect(page_links).to_have_count(11)
    expect(
        themed_app.get_by_test_id("stSidebarNav").get_by_text("page 2", exact=True)
    ).not_to_be_visible()
    expect(
        themed_app.get_by_test_id("stSidebarNav").get_by_text(
            "Different Title", exact=True
        )
    ).not_to_be_visible()

    # Expand Section 1
    section_1_header.click()
    expect(page_links).to_have_count(13)
    expect(
        themed_app.get_by_test_id("stSidebarNav").get_by_text("page 2", exact=True)
    ).to_be_visible()
    expect(
        themed_app.get_by_test_id("stSidebarNav").get_by_text(
            "Different Title", exact=True
        )
    ).to_be_visible()


def test_sidebar_nav_section_and_view_button_keyboard_operable(app: Page):
    """Test that section toggles and the View more button work from the keyboard
    and show a focus indicator.
    """
    check_field(app, add_sidebar_elements=True)
    wait_for_app_run(app)

    nav = app.get_by_test_id("stSidebarNav")
    page_links = nav.locator("a")
    expect(page_links).to_have_count(10)

    section_1_toggle = nav.get_by_role("button", name="Section 1")
    expect(section_1_toggle).to_have_attribute("aria-expanded", "true")

    # Tab to each control so it gets keyboard (focus-visible) focus. Browsers
    # differ on which links and scroll areas are tab stops, so don't assume a
    # count.
    def tab_to(target: Locator, max_presses: int) -> None:
        for _ in range(max_presses):
            app.keyboard.press("Tab")
            if target.evaluate("el => el === document.activeElement"):
                break
        expect(target).to_be_focused()

    app.get_by_role("button", name="Collapse sidebar").focus()
    tab_to(section_1_toggle, 4)
    expect(section_1_toggle).not_to_have_css("box-shadow", "none")
    chevron = section_1_toggle.locator("> span").last
    expect(chevron).to_have_css("visibility", "visible")

    app.keyboard.press("Enter")
    expect(section_1_toggle).to_have_attribute("aria-expanded", "false")
    expect(nav.get_by_text("page 2", exact=True)).not_to_be_visible()

    app.keyboard.press("Space")
    expect(section_1_toggle).to_have_attribute("aria-expanded", "true")
    expect(nav.get_by_text("page 2", exact=True)).to_be_visible()

    view_button = app.get_by_test_id("stSidebarNavViewButton")
    expect(view_button).to_have_text("View 3 more")
    tab_to(view_button, 20)
    expect(view_button).not_to_have_css("box-shadow", "none")

    app.keyboard.press("Enter")
    expect(view_button).to_have_text("View less")
    expect(page_links).to_have_count(13)


def test_handles_expand_collapse_of_mpa_nav_correctly(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that we handle expand/collapse of MPA nav correctly."""

    check_field(themed_app, add_sidebar_elements=True)
    wait_for_app_run(themed_app)

    view_button = themed_app.get_by_test_id("stSidebarNavViewButton")

    expect(view_button).to_be_visible()

    # Expand the nav
    view_button.click(force=True)
    expect(view_button).to_have_text("View less")
    # move the mouse out of the way to avoid hover effects
    themed_app.mouse.move(0, 0)
    assert_snapshot(
        themed_app.get_by_test_id("stSidebarNav"), name="mpa-sidebar_nav_expanded"
    )

    # Collapse the nav
    view_button.click(force=True)
    expect(view_button).to_have_text("View 3 more")
    # move the mouse out of the way to avoid hover effects
    themed_app.mouse.move(0, 0)
    assert_snapshot(
        themed_app.get_by_test_id("stSidebarNav"), name="mpa-sidebar_nav_collapsed"
    )

    # Expand the nav again
    view_button.click(force=True)
    expect(view_button).to_have_text("View less")
    # move the mouse out of the way to avoid hover effects
    themed_app.mouse.move(0, 0)
    assert_snapshot(
        themed_app.get_by_test_id("stSidebarNav"), name="mpa-sidebar_nav_expanded"
    )


def test_handles_expanded_navigation_parameter_correctly(app: Page):
    """Test that we handle expanded param of st.navigation nav correctly."""

    click_checkbox(app, "Show sidebar elements")
    wait_for_app_run(app)

    # By default, the navigation is collapsed
    view_button = app.get_by_test_id("stSidebarNavViewButton")
    expect(view_button).to_be_visible()

    links = app.get_by_test_id("stSidebarNav").locator("a")
    expect(links).to_have_count(10)

    # Forced expansion removes the View less button and shows all links
    click_checkbox(app, "Expand navigation")
    wait_for_app_run(app)

    view_button = app.get_by_test_id("stSidebarNavViewButton")

    expect(view_button).not_to_be_visible()
    links = app.get_by_test_id("stSidebarNav").locator("a")
    expect(links).to_have_count(13)

    # Removing forced expansion shows the View less button but remains expanded
    click_checkbox(app, "Expand navigation")
    wait_for_app_run(app)
    view_button = app.get_by_test_id("stSidebarNavViewButton")

    expect(view_button).to_be_visible()
    links = app.get_by_test_id("stSidebarNav").locator("a")
    expect(links).to_have_count(13)


def test_preserves_navigation_expansion_user_preference(app: Page, app_base_url: str):
    """Test that the navigation expansion state is preserved across page changes."""
    click_checkbox(app, "Show sidebar elements")
    wait_for_app_run(app)

    # verify the default setting is collapsed
    view_more_button = app.get_by_test_id("stSidebarNavViewButton")
    expect(view_more_button).to_be_visible()
    links = app.get_by_test_id("stSidebarNav").locator("a")
    expect(links).to_have_count(10)

    # User clicks View more which preserves the setting
    view_more_button.click()

    # Verify navigation is expanded
    view_less_button = app.get_by_test_id("stSidebarNavViewButton")
    expect(view_less_button).to_have_text("View less")
    links = app.get_by_test_id("stSidebarNav").locator("a")
    expect(links).to_have_count(13)

    # Reload the page and ensure elements are in the sidebar
    goto_app(app, app_base_url)

    click_checkbox(app, "Show sidebar elements")
    wait_for_app_run(app)

    # Verify navigation remains expanded
    links = app.get_by_test_id("stSidebarNav").locator("a")
    expect(links).to_have_count(13)
    view_less_button = app.get_by_test_id("stSidebarNavViewButton")
    expect(view_less_button).to_have_text("View less")

    # Undo the setting (eliminating the preference)
    view_less_button.click()

    # Verify navigation is collapsed
    view_less_button = app.get_by_test_id("stSidebarNavViewButton")
    expect(view_less_button).to_have_text("View 3 more")
    links = app.get_by_test_id("stSidebarNav").locator("a")
    expect(links).to_have_count(10)

    # Reload the page and ensure elements are in the sidebar
    goto_app(app, app_base_url)

    click_checkbox(app, "Show sidebar elements")
    wait_for_app_run(app)

    links = app.get_by_test_id("stSidebarNav").locator("a")
    expect(links).to_have_count(10)
    expect(app.get_by_test_id("stSidebarNavViewButton")).to_have_text("View 3 more")


def test_switch_page_by_path(app: Page):
    """Test that we can switch between pages by triggering st.switch_page with a path."""

    click_button(app, "page 5")

    expect(page_heading(app)).to_contain_text("Page 5")


def test_switch_page_by_st_page(app: Page):
    """Test that we can switch between pages by triggering st.switch_page with st.Page."""

    click_button(app, "page 9")

    expect(page_heading(app)).to_contain_text("Page 9")


def test_removes_query_params_with_st_switch_page(app: Page, app_base_url: str):
    """Test that query params are removed when navigating via st.switch_page."""

    # Start at main page with query params
    goto_app(app, build_app_url(app_base_url, query="foo=bar"))
    expect(app).to_have_url(build_app_url(app_base_url, query="foo=bar"))

    # Trigger st.switch_page
    click_button(app, "page 5")
    # Use Playwright's wait_for_url - page_5 without any query params
    # Note: The URL should NOT have query params after navigation
    app.wait_for_url("**/page_5", timeout=15000)

    # Verify the URL doesn't have the old query params
    assert "foo=bar" not in app.url, f"URL still has old query params: {app.url}"

    # Now verify the page content loaded correctly
    expect(app.get_by_role("heading", name="Page 5")).to_be_visible()
    # Check page_5 specific query params display shows empty (unique prefix)
    expect_prefixed_markdown(app, "Page 5 Query Params:", "{}")


def test_switch_page_with_query_params(app: Page):
    """Test that st.switch_page applies provided query params."""

    click_button(app, "Navigate with query params")
    # Use Playwright's wait_for_url which is optimized for URL navigation detection
    # Wait for URL to contain the path and query params (glob pattern)
    app.wait_for_url("**/page_5?team=streamlit", timeout=15000)

    # Now verify the page content loaded correctly
    expect(app.get_by_role("heading", name="Page 5")).to_be_visible()
    # Check page_5 specific query params display (unique prefix to avoid collision)
    expect_prefixed_markdown(app, "Page 5 Query Params:", "{'team': 'streamlit'}")


def test_switch_page_from_callback_by_st_page(app: Page):
    """Test that a callback can navigate with an st.Page object."""

    click_button(app, "callback nav by object")

    expect(page_heading(app)).to_contain_text("Page 9")


def test_switch_page_from_callback_applies_query_params(app: Page):
    """Test that query params passed from a callback reach the URL and the new page."""

    click_button(app, "callback nav with params")
    app.wait_for_url("**/page_5?team=streamlit", timeout=15000)

    expect(app.get_by_role("heading", name="Page 5")).to_be_visible()
    expect_prefixed_markdown(app, "Page 5 Query Params:", "{'team': 'streamlit'}")


def test_switch_page_from_fragment_callback(app: Page):
    """Test that a callback on a fragment widget can still navigate.

    The interaction is fragment-scoped but the navigation it requests is app-wide, so
    this checks that fragment scoping does not suppress the page switch.
    """

    get_page_link(app, "page 10").click()
    wait_for_app_loaded(app)
    expect(page_heading(app)).to_contain_text("Page 10")

    click_button(app, "callback nav from fragment")

    expect(page_heading(app)).to_contain_text("Page 5")


def test_switch_page_from_callback_does_not_navigate_again(app: Page):
    """Test that a callback's navigation is not replayed when the user navigates away."""

    click_button(app, "callback nav by path")
    expect(page_heading(app)).to_contain_text("Page 5")

    get_page_link(app, "page 2").click()
    wait_for_app_loaded(app)

    expect(page_heading(app)).to_contain_text("Page 2")


def test_removes_query_params_when_clicking_link(app: Page, app_base_url: str):
    """Test that query params are removed when swapping pages by clicking on a link."""

    goto_app(app, build_app_url(app_base_url, path="/page_7", query="foo=bar"))
    expect(app).to_have_url(
        build_app_url(app_base_url, path="/page_7", query="foo=bar")
    )

    get_page_link(app, "page 4").click()
    wait_for_app_loaded(app)
    expect(app).to_have_url(build_app_url(app_base_url, path="/page_4"))


def test_removes_non_embed_query_params_when_swapping_pages(
    app: Page, app_base_url: str
):
    """Test that non-embed query params are removed when swapping pages."""

    goto_app(
        app,
        build_app_url(
            app_base_url,
            path="/page_7",
            query="foo=bar&embed=True&embed_options=show_toolbar&embed_options=show_colored_line",
        ),
    )
    expect(app).to_have_url(
        build_app_url(
            app_base_url,
            path="/page_7",
            query="foo=bar&embed=True&embed_options=show_toolbar&embed_options=show_colored_line",
        )
    )

    get_page_link(app, "page 4").click()
    wait_for_app_loaded(app)

    expect(app).to_have_url(
        build_app_url(
            app_base_url,
            path="/page_4",
            query="embed=true&embed_options=show_toolbar&embed_options=show_colored_line",
        )
    )


def test_preserves_query_params_on_browser_back_navigation(
    app: Page, app_base_url: str
):
    """Test that query params are preserved on first script run after browser back button.

    Regression test for https://github.com/streamlit/streamlit/issues/9279
    """
    # Navigate to main page with query params
    goto_app(app, build_app_url(app_base_url, query="mykey=myvalue"))
    expect(app).to_have_url(build_app_url(app_base_url, query="mykey=myvalue"))

    # Verify query params are displayed
    expect_prefixed_markdown(app, "Query Params:", "{'mykey': 'myvalue'}")

    # Navigate to another page via sidebar (this clears query params)
    get_page_link(app, "page 4").click()
    wait_for_app_loaded(app)
    expect(app).to_have_url(build_app_url(app_base_url, path="/page_4"))

    # Use browser back button to return to main page with query params
    app.go_back()
    wait_for_app_loaded(app)

    # Verify query params are preserved on the first script run after back navigation
    expect(app).to_have_url(build_app_url(app_base_url, query="mykey=myvalue"))
    expect_prefixed_markdown(app, "Query Params:", "{'mykey': 'myvalue'}")


def test_renders_logos(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that logos display properly in sidebar and main sections."""

    # Go to logo page & wait short moment for logo to appear
    get_page_link(app, "page 8").click()
    wait_for_app_loaded(app)

    assert_snapshot(app.get_by_test_id("stSidebar"), name="sidebar-logo")


def test_logo_navigates_to_home_page(app: Page):
    """Test that clicking the logo navigates to the home page in multi-page apps."""

    # Navigate to a different page first
    get_page_link(app, "page 8").click()
    wait_for_app_loaded(app)
    expect(page_heading(app)).to_contain_text("Page 8")

    # The logo should be a clickable button (not an external link) when no link is provided
    logo_button = app.get_by_test_id("stSidebarHeader").get_by_test_id("stLogoLink")
    expect(logo_button).to_be_visible()
    # Verify it's a button, not an anchor tag
    expect(logo_button).to_have_attribute("aria-label", "Navigate to home page")

    # Click the logo to navigate to the home page
    logo_button.click()
    wait_for_app_loaded(app)

    # Verify we're on the main page (home)
    expect(main_heading(app)).to_contain_text("Main Page")


def test_page_link_with_path(app: Page):
    """Test st.page_link works with a path."""

    app.get_by_test_id("stPageLink-NavLink").filter(has_text="page 5 page link").click()
    wait_for_app_loaded(app)

    expect(page_heading(app)).to_contain_text("Page 5")


def test_page_link_with_st_file(app: Page):
    """Test st.page_link works with a st.Page."""

    app.get_by_test_id("stPageLink-NavLink").filter(has_text="page 9 page link").click()
    wait_for_app_loaded(app)

    expect(page_heading(app)).to_contain_text("Page 9")


def test_page_link_with_query_params(app: Page, app_base_url: str):
    """Test st.page_link with query params works."""

    page_link = app.get_by_test_id("stPageLink-NavLink").filter(
        has_text="page 9 with query params"
    )
    expect(page_link).to_be_visible()
    expect(page_link).to_have_attribute("href", "page_9?foo=bar&baz=1&baz=2")

    page_link.click()
    wait_for_app_loaded(app)

    expect(page_heading(app)).to_contain_text("Page 9")
    expect(app).to_have_url(
        build_app_url(app_base_url, path="/page_9", query="foo=bar&baz=1&baz=2")
    )
    expect_prefixed_markdown(app, "Query Params:", "{'foo': 'bar', 'baz': ['1', '2']}")


def test_hidden_navigation(app: Page):
    """Test position=hidden hides the navigation."""

    expect(app.get_by_test_id("stSidebarNav")).to_be_visible()
    check_field(app, add_sidebar_elements=True)
    wait_for_app_run(app)

    check_field(app, hide_sidebarnav=True)
    wait_for_app_run(app)

    nav_exists = app.get_by_test_id("stSidebarNav")
    expect(nav_exists).not_to_be_attached()


def test_set_default_navigation(app: Page, app_base_url: str):
    """Test the default page set will be shown on initial load."""

    expect(page_heading(app)).to_contain_text("Page 2")
    wait_for_app_run(app)

    goto_app(app, build_app_url(app_base_url, query="default=True"))

    expect(page_heading(app)).to_contain_text("Page 7")


def test_page_url_path_appears_in_url(app: Page, app_base_url: str):
    """Test that st.Page's url_path is included in the URL."""
    link = get_page_link(app, "page 8")

    expect(link).to_have_attribute(
        "href", build_app_url(app_base_url, path="/my_url_path")
    )
    link.click()
    wait_for_app_loaded(app)
    expect(app).to_have_url(build_app_url(app_base_url, path="/my_url_path"))


def test_sidebar_mixed_empty_and_named_sections(app: Page):
    """Test sidebar navigation with mixed empty and named sections.

    When an empty section name is mixed with named sections, the pages
    in the empty section should appear as standalone items at the root level.
    """
    # Enable mixed sections test mode
    click_checkbox(app, "Test Mixed Empty/Named Sections")
    wait_for_app_run(app)

    sidebar_nav = app.get_by_test_id("stSidebarNav")

    # Check that pages from empty section appear at root level
    page_2_link = sidebar_nav.locator("a").filter(has_text="page 2")
    page_3_link = sidebar_nav.locator("a").filter(has_text="Different Title")
    expect(page_2_link).to_be_visible()
    expect(page_3_link).to_be_visible()

    # Check that "Admin" section header is visible
    admin_section = sidebar_nav.get_by_text("Admin", exact=True)
    expect(admin_section).to_be_visible()

    # Check that pages under Admin are visible
    page_4_link = sidebar_nav.locator("a").filter(has_text="page 4")
    page_5_link = sidebar_nav.locator("a").filter(has_text="page 5")
    expect(page_4_link).to_be_visible()
    expect(page_5_link).to_be_visible()

    # Check that "Reports" section header is visible
    reports_section = sidebar_nav.get_by_text("Reports", exact=True)
    expect(reports_section).to_be_visible()

    # Check that page under Reports is visible
    page_6_link = sidebar_nav.locator("a").filter(has_text="slow page")
    expect(page_6_link).to_be_visible()

    # Test navigation to standalone page
    page_2_link.click()
    wait_for_app_run(app)
    expect(page_heading(app)).to_contain_text("Page 2")

    # Test navigation to page in named section
    page_4_link.click()
    wait_for_app_run(app)
    expect(page_heading(app)).to_contain_text("Page 4")


def test_sidebar_empty_section_in_middle(app: Page):
    """Test sidebar navigation with empty section in the middle of named sections.

    This tests the specific scenario where an empty section appears between
    named sections, ensuring proper rendering and navigation structure.
    """
    # Enable empty middle test mode
    click_checkbox(app, "Test Empty Section in Middle")
    wait_for_app_run(app)

    sidebar_nav = app.get_by_test_id("stSidebarNav")

    # Check Section A is visible
    section_a = sidebar_nav.get_by_text("Section A", exact=True)
    expect(section_a).to_be_visible()

    # Check pages under Section A
    page_2_link = sidebar_nav.locator("a").filter(has_text="page 2")
    page_3_link = sidebar_nav.locator("a").filter(has_text="Different Title")
    expect(page_2_link).to_be_visible()
    expect(page_3_link).to_be_visible()

    # Check standalone pages from empty section
    page_4_link = sidebar_nav.locator("a").filter(has_text="page 4")
    page_5_link = sidebar_nav.locator("a").filter(has_text="page 5")
    expect(page_4_link).to_be_visible()
    expect(page_5_link).to_be_visible()

    # Check Section B is visible
    section_b = sidebar_nav.get_by_text("Section B", exact=True)
    expect(section_b).to_be_visible()

    # Check pages under Section B
    page_6_link = sidebar_nav.locator("a").filter(has_text="slow page")
    page_7_link = sidebar_nav.locator("a").filter(has_text="page 7")
    expect(page_6_link).to_be_visible()
    expect(page_7_link).to_be_visible()

    # Check Section C is visible
    section_c = sidebar_nav.get_by_text("Section C", exact=True)
    expect(section_c).to_be_visible()

    # Check pages under Section C
    page_8_link = sidebar_nav.locator("a").filter(has_text="page 8")
    page_9_link = sidebar_nav.locator("a").filter(has_text="page 9")
    expect(page_8_link).to_be_visible()
    expect(page_9_link).to_be_visible()

    # Test navigation to standalone page from empty section
    page_4_link.click()
    wait_for_app_run(app)
    expect(page_heading(app)).to_contain_text("Page 4")

    # Test navigation to page in Section B
    page_6_link.click()
    wait_for_app_run(app)
    expect(page_heading(app)).to_contain_text("Page 6")


def test_sidebar_mixed_sections_visual_regression(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Visual regression test for sidebar with mixed empty and named sections."""
    # Test mixed empty/named sections
    click_checkbox(themed_app, "Test Mixed Empty/Named Sections")
    wait_for_app_run(themed_app)

    sidebar_nav = themed_app.get_by_test_id("stSidebarNav")
    assert_snapshot(sidebar_nav, name="mpa-sidebar_nav_mixed_sections")

    # Test empty section in middle
    click_checkbox(themed_app, "Test Mixed Empty/Named Sections")  # Uncheck first
    wait_for_app_run(themed_app)
    click_checkbox(themed_app, "Test Empty Section in Middle")
    wait_for_app_run(themed_app)

    assert_snapshot(sidebar_nav, name="mpa-sidebar_nav_empty_middle")


def test_widgets_maintain_state_in_fragment(app: Page):
    """Test that widgets maintain state in a fragment."""
    get_page_link(app, "page 10").click()

    input_el = app.get_by_test_id("stTextInput").locator("input").first
    input_el.fill("Hello")
    input_el.blur()
    wait_for_app_run(app)

    expect(input_el).to_have_value("Hello")


def test_widget_state_reset_on_page_switch(app: Page):
    # Regression test for GH issue 7338 for MPAv2

    slider = app.get_by_test_id("stSlider").get_by_role("slider")
    slider.press("ArrowRight")
    wait_for_app_run(app, wait_delay=500)
    expect(app.get_by_text("x is 1")).to_be_attached()

    get_page_link(app, "slow page").click()

    # Wait for the view container and main menu to appear (like in wait_for_app_loaded),
    # but don't wait for the script to finish running.
    app.wait_for_selector(
        "[data-testid='stAppViewContainer']", timeout=30000, state="attached"
    )
    app.wait_for_selector("[data-testid='stMainMenu']", timeout=20000, state="attached")

    # Back to page 2
    get_page_link(app, "page 2").click()
    wait_for_app_run(app, wait_delay=500)

    # Slider reset
    expect(app.get_by_text("x is 1")).to_be_attached()


def test_rapid_fire_interaction(app: Page):
    """Check that the number input can handle rapid fire clicks in an Multipage app."""
    get_page_link(app, "page 14").click()

    number_input = get_element_by_key(app, "mynum")
    step_up_btn = number_input.get_by_test_id("stNumberInputStepUp")

    # we need to have the clicking last a long enough time
    for _ in range(30):
        step_up_btn.click()

    wait_for_app_run(app)

    expect(number_input.locator("input")).to_have_value("31")


def test_rapid_fire_interaction_in_fragment(app: Page):
    """Check that the number input in a fragment can handle rapid fire clicks in an Multipage app."""
    get_page_link(app, "page 14").click()

    number_input = get_element_by_key(app, "mynum2")
    step_up_btn = number_input.get_by_test_id("stNumberInputStepUp")

    # we need to have the clicking last a long enough time
    for _ in range(30):
        step_up_btn.click()

    wait_for_app_run(app)

    expect(number_input.locator("input")).to_have_value("31")


@pytest.mark.performance
def test_sidebar_interaction_performance(app: Page):
    """
    Test the performance of the sidebar interaction.
    As of writing, there is a re-rendering issue in the Sidebar where every
    option is re-rendered in the sidebar when something is hovered. This
    performance test gives us a way to measure performance improvements.
    """
    sidebar = app.get_by_test_id("stSidebar")
    options = sidebar.locator("li")
    for option in options.all():
        option.hover()


def test_logo_source_errors(app: Page, app_base_url: str):
    """Test that logo source errors are logged."""
    app.route(
        build_app_url(app_base_url, path="/media/**"),
        lambda route: route.fulfill(
            status=404, headers={"Content-Type": "text/plain"}, body="Not Found"
        ),
    )

    # Capture console messages
    messages = []
    app.on("console", lambda msg: messages.append(msg.text))

    # Navigate to the app
    goto_app(app, app_base_url)

    # Wait until the expected error is logged, indicating CLIENT_ERROR was sent
    wait_until(
        app,
        lambda: any(
            "Client Error: Sidebar Logo source error" in message for message in messages
        ),
    )
    expect(app.get_by_test_id("stSidebarContent")).to_be_visible()
    app.get_by_test_id("stSidebarContent").hover()
    expect(
        app.get_by_test_id("stSidebarCollapseButton").locator("button")
    ).to_be_visible()
    app.get_by_test_id("stSidebarCollapseButton").locator("button").click()

    # Wait until the expected error is logged, indicating CLIENT_ERROR was sent
    wait_until(
        app,
        lambda: any(
            "Client Error: Header Logo source error" in message for message in messages
        ),
    )


def test_browser_back_forward_with_unicode_url_path(app: Page):
    """Test browser Back/Forward navigation works with Unicode URL paths.

    Regression test for https://github.com/streamlit/streamlit/issues/15267.
    Browsers encode Unicode in URLs (e.g., "Págé" becomes "P%C3%A1g%C3%A9").
    The frontend must decode the pathname before matching against page routes.
    """
    unicode_page_title = "Págé_Wíth_Spêcîãl_Chäracters"

    # Navigate to the Unicode page via sidebar
    app.get_by_test_id("stSidebarNav").get_by_role(
        "link", name=unicode_page_title
    ).click()
    wait_for_app_loaded(app)
    expect(app.get_by_role("heading", name=unicode_page_title)).to_be_visible()

    # Browser Back should return to main page
    app.go_back()
    wait_for_app_loaded(app)
    expect(main_heading(app)).to_contain_text("Main Page")

    # Browser Forward should restore the Unicode page (not fall back to main)
    app.go_forward()
    wait_for_app_loaded(app)
    expect(app.get_by_role("heading", name=unicode_page_title)).to_be_visible()
    expect(main_heading(app)).not_to_contain_text(unicode_page_title)
