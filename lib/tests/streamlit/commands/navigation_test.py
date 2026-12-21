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
import threading
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

import streamlit as st
from streamlit.commands.navigation import convert_to_streamlit_page
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidParameterTypeError,
    StreamlitMissingRequiredParameterError,
    StreamlitPageNotFoundError,
    StreamlitValueError,
)
from streamlit.navigation.page import Page, StreamlitPage
from streamlit.proto.Navigation_pb2 import Navigation as NavigationProto
from streamlit.runtime.pages_manager import PagesManager
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    SCRIPT_RUN_CONTEXT_ATTR_NAME,
    ScriptRunContext,
    add_script_run_ctx,
    get_script_run_ctx,
)
from streamlit.runtime.state import SafeSessionState, SessionState
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.testutil import patch_config_options


@patch("pathlib.Path.is_file", MagicMock(return_value=True))
class NavigationTest(DeltaGeneratorTestCase):
    """Test st.navigation"""

    def test_no_pages(self):
        """Test that an error is thrown with no pages"""
        with pytest.raises(StreamlitMissingRequiredParameterError) as exc:
            st.navigation([])
        assert "Provide at least one `st.Page`" in str(exc.value)

    def test_single_page(self):
        """Test that a single page is returned"""
        single_page = st.Page("page1.py")
        page = st.navigation([single_page])
        assert page is single_page
        assert type(page) is Page
        assert isinstance(page, StreamlitPage)

    def test_single_page_with_path(self):
        """Test that a single page is returned with a Path object"""
        single_page = st.Page(Path("page1.py"))
        page = st.navigation([single_page])
        assert page == single_page

    def test_first_page_is_default(self):
        """Test that the first page is returned if there are multiple pages and no default"""
        single_page = st.Page("page1.py")
        page = st.navigation([single_page, st.Page("page2.py"), st.Page("page3.py")])
        assert page == single_page
        assert page._default

    def test_default_page_returned_if_specified(self):
        """Test that the first page is returned if there are multiple pages and no default"""
        default_page = st.Page("page3.py", default=True)
        page = st.navigation([st.Page("page1.py"), st.Page("page2.py"), default_page])
        assert page == default_page
        assert page._default

    def test_multiple_defaults_raises_APIException(self):
        """Test that an error is thrown if multiple defaults are specified"""
        with pytest.raises(StreamlitAPIException):
            st.navigation(
                [st.Page("page1.py", default=True), st.Page("page2.py", default=True)]
            )

    def test_same_url_paths_raises_APIException(self):
        """Test that an error is thrown if same url_paths are specified"""
        with pytest.raises(StreamlitAPIException):
            st.navigation(
                [
                    st.Page("page1.py", url_path="foo"),
                    st.Page("page2.py", url_path="foo"),
                ]
            )

    def test_same_inferred_url_paths_raises_APIException(self):
        """Test that an error is thrown if the same inferred url_paths are specified"""
        with pytest.raises(StreamlitAPIException):
            st.navigation(
                [
                    st.Page("page1.py", url_path="foo"),
                    st.Page("foo.py"),
                ]
            )

    def test_duplicate_url_path_across_sections_names_both_pages(self) -> None:
        """Test that a cross-section collision names both page files and sections."""
        with pytest.raises(StreamlitAPIException) as exc:
            st.navigation(
                {
                    "": [st.Page("home.py")],
                    "Admin": [st.Page("admin/settings.py")],
                    "User": [st.Page("user/settings.py")],
                }
            )

        message = str(exc.value)
        assert exc.value.error_id == "navigation-duplicate-url-pathname"
        assert f'`{Path("admin/settings.py")}` (section "Admin")' in message
        assert f'`{Path("user/settings.py")}` (section "User")' in message
        assert "Two pages resolve to the URL pathname `/settings`:" in message
        assert "including pages in different sections" in message
        assert "default page" not in message

    def test_duplicate_url_path_with_hidden_page_names_both_pages(self) -> None:
        """Test that a hidden page colliding with a callable page is identified."""

        def foo() -> None:
            pass

        with pytest.raises(StreamlitAPIException) as exc:
            st.navigation(
                [
                    st.Page("home.py"),
                    st.Page("foo.py", visibility="hidden"),
                    st.Page(foo),
                ]
            )

        message = str(exc.value)
        assert '`foo.py` (hidden) and callable titled "foo"' in message
        assert "Two pages resolve to the URL pathname `/foo`:" in message

    def test_duplicate_url_path_with_lambdas_uses_titles(self) -> None:
        """Test that lambdas sharing the inferred pathname are identified by title."""
        with pytest.raises(StreamlitAPIException) as exc:
            st.navigation(
                [
                    st.Page("home.py"),
                    st.Page(lambda: None, title="Alpha"),
                    st.Page(lambda: None, title="Beta"),
                ]
            )

        message = str(exc.value)
        assert 'callable titled "Alpha" and callable titled "Beta"' in message
        assert "callable `<lambda>`" not in message

    def test_duplicate_url_path_outside_entrypoint_dir_shows_absolute_path(
        self,
    ) -> None:
        """Test that a page file outside the entrypoint directory stays absolute."""
        outside_page = Path("/abs/elsewhere/settings.py")

        with pytest.raises(StreamlitAPIException) as exc:
            st.navigation(
                [
                    st.Page("home.py"),
                    st.Page(outside_page),
                    st.Page("settings.py"),
                ]
            )

        assert f"`{outside_page.resolve()}` and `settings.py`" in str(exc.value)

    def test_duplicate_url_path_with_later_default_page_shows_reserved_pathname(
        self,
    ) -> None:
        """Test that a default page collision shows the pathname it reserves."""
        with pytest.raises(StreamlitAPIException) as exc:
            st.navigation(
                [
                    st.Page("page1.py", url_path="home"),
                    st.Page("home.py", default=True),
                ]
            )

        message = str(exc.value)
        assert "`page1.py` and `home.py` (default page)" in message
        assert "Two pages resolve to the URL pathname `/home`:" in message
        assert "still reserves this pathname" in message

    def test_duplicate_url_path_with_implicit_default_page_shows_reservation(
        self,
    ) -> None:
        """Test that the implicit first default page is labeled in a collision."""
        with pytest.raises(StreamlitAPIException) as exc:
            st.navigation([st.Page("admin/settings.py"), st.Page("user/settings.py")])

        message = str(exc.value)
        assert (
            f"`{Path('admin/settings.py')}` (default page) and "
            f"`{Path('user/settings.py')}`. Each page"
        ) in message
        assert "Two pages resolve to the URL pathname `/settings`:" in message
        assert "still reserves this pathname" in message

    def test_page_found_by_hash(self):
        found_page = st.Page("page2.py")
        self.script_run_ctx.pages_manager.set_script_intent(found_page._script_hash, "")
        page = st.navigation([st.Page("page1.py"), found_page, st.Page("page3.py")])
        assert page == found_page

    def test_page_found_by_name(self):
        found_page = st.Page("page2.py")
        self.script_run_ctx.pages_manager.set_script_intent("", "page2")
        page = st.navigation([st.Page("page1.py"), found_page, st.Page("page3.py")])
        assert page == found_page
        assert self.script_run_ctx.page_script_hash == found_page._script_hash

    def test_page_not_found_by_name(self):
        default_page = st.Page("page1.py")
        self.script_run_ctx.pages_manager.set_script_intent("", "bad_page")
        page = st.navigation([default_page, st.Page("page2.py"), st.Page("page3.py")])
        c = self.get_message_from_queue(-2)
        assert c.HasField("page_not_found")
        assert page == default_page
        assert self.script_run_ctx.page_script_hash == default_page._script_hash

    def test_page_not_found_by_hash_returns_default(self):
        default_page = st.Page("page1.py")
        self.script_run_ctx.pages_manager.set_script_intent("bad_hash", "")
        page = st.navigation([default_page, st.Page("page2.py"), st.Page("page3.py")])
        assert page == default_page
        assert self.script_run_ctx.page_script_hash == default_page._script_hash

    def test_navigation_message(self):
        st.navigation(
            {
                "Section 1": [st.Page("page1.py")],
                "Section 2": [st.Page("page2.py"), st.Page("page3.py")],
            }
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].section_header == "Section 1"
        assert c.app_pages[1].section_header == "Section 2"
        assert c.app_pages[2].section_header == "Section 2"
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default
        assert not c.app_pages[2].is_default
        assert c.position == NavigationProto.Position.SIDEBAR
        assert not c.expanded
        assert c.sections == ["Section 1", "Section 2"]

    def test_navigation_message_with_position(self):
        st.navigation(
            [st.Page("page1.py"), st.Page("page2.py"), st.Page("page3.py")],
            position="hidden",
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].section_header == ""
        assert c.app_pages[1].section_header == ""
        assert c.app_pages[2].section_header == ""
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default
        assert not c.app_pages[2].is_default
        assert c.position == NavigationProto.Position.HIDDEN
        assert not c.expanded
        assert c.sections == [""]

    @patch_config_options({"client.showSidebarNavigation": False})
    def test_navigation_message_with_sidebar_nav_config(self):
        st.navigation(
            [st.Page("page1.py"), st.Page("page2.py"), st.Page("page3.py")],
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].section_header == ""
        assert c.app_pages[1].section_header == ""
        assert c.app_pages[2].section_header == ""
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default
        assert not c.app_pages[2].is_default
        assert c.position == NavigationProto.Position.HIDDEN
        assert not c.expanded
        assert c.sections == [""]

    def test_navigation_message_with_expanded(self):
        st.navigation(
            [st.Page("page1.py"), st.Page("page2.py"), st.Page("page3.py")],
            expanded=True,
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].section_header == ""
        assert c.app_pages[1].section_header == ""
        assert c.app_pages[2].section_header == ""
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default
        assert not c.app_pages[2].is_default
        assert c.position == NavigationProto.Position.SIDEBAR
        assert c.expanded
        assert not c.HasField("visible_items")
        assert c.sections == [""]

    def test_navigation_message_with_expanded_int(self):
        """Test that expanded with an integer sets visible_items correctly"""
        st.navigation(
            [st.Page("page1.py"), st.Page("page2.py"), st.Page("page3.py")],
            expanded=5,
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.position == NavigationProto.Position.SIDEBAR
        assert not c.expanded
        assert c.visible_items == 5
        assert c.sections == [""]

    def test_navigation_message_with_expanded_zero(self):
        """Test that expanded=0 behaves like expanded=False (use defaults)"""
        st.navigation(
            [st.Page("page1.py"), st.Page("page2.py"), st.Page("page3.py")],
            expanded=0,
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.position == NavigationProto.Position.SIDEBAR
        assert not c.expanded
        assert not c.HasField("visible_items")
        assert c.sections == [""]

    def test_navigation_message_with_expanded_negative_raises(self):
        """Test that negative expanded values raise an error."""
        with pytest.raises(StreamlitValueError) as exc:
            st.navigation(
                [st.Page("page1.py"), st.Page("page2.py")],
                expanded=-1,
            )
        assert "a non-negative integer" in str(exc.value)
        assert "Provided value: -1" in str(exc.value)

    def test_navigation_message_with_expanded_invalid_type_raises(self):
        """Test that invalid expanded type raises an error."""
        with pytest.raises(StreamlitInvalidParameterTypeError) as exc:
            st.navigation(
                [st.Page("page1.py"), st.Page("page2.py")],
                expanded="invalid",  # type: ignore[arg-type]
            )
        assert "Invalid `expanded` type" in str(exc.value)

    def test_convert_to_streamlit_page_with_string(self):
        """Test converting string path to Page."""
        page = convert_to_streamlit_page("page1.py")
        assert type(page) is Page
        assert isinstance(page._page, Path)
        assert str(page._page) == str(Path("page1.py").absolute())

    def test_convert_to_streamlit_page_with_function(self):
        """Test converting function to Page."""

        def test_page():
            pass

        page = convert_to_streamlit_page(test_page)
        assert type(page) is Page
        assert page._page == test_page

    def test_convert_to_streamlit_page_with_streamlit_page(self):
        """Test passing Page directly."""
        original_page = st.Page("page1.py")
        page = convert_to_streamlit_page(original_page)
        assert page is original_page
        assert isinstance(page, StreamlitPage)

    def test_convert_to_streamlit_page_invalid_type(self):
        """Test that invalid types raise exception"""
        with pytest.raises(StreamlitInvalidParameterTypeError) as exc_info:
            convert_to_streamlit_page(123)
        assert exc_info.value.exec_kwargs["parameter"] == "pages"

    def test_navigation_with_string_list(self):
        """Test navigation with list of strings"""
        pages = ["page1.py", "page2.py", "page3.py"]
        page = st.navigation(pages)
        assert type(page) is Page
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default
        assert not c.app_pages[2].is_default

    def test_navigation_with_function_list(self):
        """Test navigation with list of functions"""

        def page1():
            pass

        def page2():
            pass

        pages = [page1, page2]
        page = st.navigation(pages)
        assert type(page) is Page
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 2
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default

    def test_navigation_with_mixed_list(self):
        """Test navigation with mixed list of strings, functions, and Pages."""

        def page2():
            pass

        pages = ["page1.py", page2, st.Page("page3.py")]
        page = st.navigation(pages)
        assert type(page) is Page
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default
        assert not c.app_pages[2].is_default

    def test_navigation_with_sections_and_mixed_types(self):
        """Test navigation with sections containing mixed types"""

        def page2():
            pass

        pages = {"Section 1": ["page1.py", page2], "Section 2": [st.Page("page3.py")]}
        st.navigation(pages)
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].section_header == "Section 1"
        assert c.app_pages[1].section_header == "Section 1"
        assert c.app_pages[2].section_header == "Section 2"

    def test_navigation_duplicate_paths_with_mixed_types(self):
        """Test that duplicate paths raise exception with mixed types"""

        def foo():
            pass

        with pytest.raises(StreamlitAPIException):
            st.navigation(
                [
                    "foo.py",
                    foo,  # This should create same URL path as foo.py
                ]
            )

    def test_convert_to_streamlit_page_with_pathlib_path(self):
        """Test converting pathlib.Path to Page."""
        page = convert_to_streamlit_page(Path("page1.py"))
        assert type(page) is Page
        assert isinstance(page._page, Path)
        assert str(page._page) == str(Path("page1.py").absolute())

    def test_navigation_with_pathlib_path_list(self):
        """Test navigation with list of pathlib.Path"""
        pages = [Path("page1.py"), Path("page2.py"), Path("page3.py")]
        page = st.navigation(pages)
        assert type(page) is Page
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default
        assert not c.app_pages[2].is_default

    def test_navigation_with_mixed_list_including_pathlib_path(self):
        """Test navigation with mixed list including pathlib.Path"""

        def page2():
            pass

        pages = [Path("page1.py"), page2, st.Page("page3.py")]
        page = st.navigation(pages)
        assert type(page) is Page
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default
        assert not c.app_pages[2].is_default

    def test_navigation_with_sections_and_mixed_types_including_pathlib_path(self):
        """Test navigation with sections containing mixed types, including pathlib.Path"""

        def page2():
            pass

        pages = {
            "Section 1": [Path("page1.py"), page2],
            "Section 2": [st.Page("page3.py")],
        }
        st.navigation(pages)
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.app_pages[0].section_header == "Section 1"
        assert c.app_pages[1].section_header == "Section 1"
        assert c.app_pages[2].section_header == "Section 2"

    def test_navigation_sends_prefixed_emoji_icons(self):
        """Test navigation with pages with emoji icons prefix them correctly"""

        page = st.navigation(
            [
                st.Page("page1.py", icon="🚀"),
                st.Page("page2.py", icon=":material/settings:"),
            ]
        )
        assert type(page) is Page
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 2
        assert c.app_pages[0].icon == "emoji:🚀"
        assert c.app_pages[1].icon == ":material/settings:"

    def test_navigation_duplicate_paths_with_mixed_types_including_pathlib_path(
        self,
    ):
        """Test that duplicate paths raise exception with mixed types, including pathlib.Path"""

        def foo():
            pass

        with pytest.raises(StreamlitAPIException):
            st.navigation(
                [
                    Path("foo.py"),
                    foo,  # This should create same URL path as foo.py
                ]
            )

    def test_navigation_with_path_and_string_same_name(self):
        with pytest.raises(StreamlitAPIException):
            st.navigation(
                [
                    Path("foo.py"),
                    "foo.py",
                ]
            )

    def test_navigation_with_top_position(self):
        """Test that position="top" produces NavigationProto.Position.TOP"""
        st.navigation(
            [st.Page("page1.py"), st.Page("page2.py"), st.Page("page3.py")],
            position="top",
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert c.position == NavigationProto.Position.TOP
        assert c.app_pages[0].is_default
        assert not c.app_pages[1].is_default
        assert not c.app_pages[2].is_default

    def test_navigation_with_invalid_position(self):
        """Test that invalid position value raises appropriate error"""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.navigation(
                [st.Page("page1.py"), st.Page("page2.py")],
                position="foo",  # Invalid position
            )
        assert "Invalid `position` value" in str(exc_info.value)

    def test_navigation_top_position_no_fallback_with_config(self):
        """Test that position="top" remains TOP even when client.showSidebarNavigation=False"""
        with patch_config_options({"client.showSidebarNavigation": False}):
            st.navigation(
                [st.Page("page1.py"), st.Page("page2.py"), st.Page("page3.py")],
                position="top",
            )
            c = self.get_message_from_queue().navigation
            assert (
                c.position == NavigationProto.Position.TOP
            )  # Should remain TOP, not fallback to HIDDEN

    def test_navigation_with_sidebar_position_explicit(self):
        """Test that position="sidebar" produces NavigationProto.Position.SIDEBAR"""
        st.navigation(
            [st.Page("page1.py"), st.Page("page2.py")],
            position="sidebar",
        )
        c = self.get_message_from_queue().navigation
        assert c.position == NavigationProto.Position.SIDEBAR

    def test_navigation_with_hidden_position_explicit(self):
        """Test that position="hidden" produces NavigationProto.Position.HIDDEN"""
        st.navigation(
            [st.Page("page1.py"), st.Page("page2.py")],
            position="hidden",
        )
        c = self.get_message_from_queue().navigation
        assert c.position == NavigationProto.Position.HIDDEN

    def test_navigation_top_position_with_sections(self):
        """Test top navigation with sections"""
        st.navigation(
            {
                "Section 1": [st.Page("page1.py"), st.Page("page2.py")],
                "Section 2": [st.Page("page3.py"), st.Page("page4.py")],
            },
            position="top",
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 4
        assert c.position == NavigationProto.Position.TOP
        assert c.app_pages[0].section_header == "Section 1"
        assert c.app_pages[1].section_header == "Section 1"
        assert c.app_pages[2].section_header == "Section 2"
        assert c.app_pages[3].section_header == "Section 2"
        assert c.sections == ["Section 1", "Section 2"]

    def test_navigation_position_parameter_type(self):
        """Test that position parameter only accepts valid literal values"""
        # Test with valid positions - should not raise
        for pos in ["sidebar", "hidden", "top"]:
            st.navigation([st.Page("page1.py")], position=pos)
            self.get_message_from_queue()  # Clear queue

        # Test with invalid type
        with pytest.raises(StreamlitAPIException):
            st.navigation([st.Page("page1.py")], position=123)  # type: ignore

    def test_navigation_message_with_hidden_pages(self):
        """Test that is_hidden field is correctly set in proto message"""
        st.navigation(
            [
                st.Page("page1.py"),
                st.Page("page2.py", visibility="hidden"),
                st.Page("page3.py", visibility="visible"),
            ]
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert not c.app_pages[0].is_hidden  # default is visible
        assert c.app_pages[1].is_hidden  # explicitly hidden
        assert not c.app_pages[2].is_hidden  # explicitly visible

    def test_navigation_with_all_hidden_pages(self):
        """Test navigation where all pages are hidden except default"""
        st.navigation(
            [
                st.Page("page1.py"),
                st.Page("page2.py", visibility="hidden"),
                st.Page("page3.py", visibility="hidden"),
            ]
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 3
        assert not c.app_pages[0].is_hidden
        assert c.app_pages[1].is_hidden
        assert c.app_pages[2].is_hidden

    def test_hidden_page_can_be_default(self):
        """Test that a hidden page can be set as the default page"""
        default_page = st.Page("page1.py", default=True, visibility="hidden")
        page = st.navigation([default_page, st.Page("page2.py"), st.Page("page3.py")])
        assert page == default_page
        c = self.get_message_from_queue().navigation
        assert c.app_pages[0].is_hidden
        assert c.app_pages[0].is_default

    def test_hidden_page_in_sections(self):
        """Test that hidden pages work correctly within sections"""
        st.navigation(
            {
                "Section 1": [
                    st.Page("page1.py"),
                    st.Page("page2.py", visibility="hidden"),
                ],
                "Section 2": [
                    st.Page("page3.py", visibility="hidden"),
                    st.Page("page4.py"),
                ],
            }
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 4
        assert not c.app_pages[0].is_hidden
        assert c.app_pages[1].is_hidden
        assert c.app_pages[2].is_hidden
        assert not c.app_pages[3].is_hidden

    def test_hidden_page_found_by_hash(self):
        """Test that hidden pages can still be navigated to via URL hash"""
        hidden_page = st.Page("page2.py", visibility="hidden")
        self.script_run_ctx.pages_manager.set_script_intent(
            hidden_page._script_hash, ""
        )
        page = st.navigation([st.Page("page1.py"), hidden_page, st.Page("page3.py")])
        assert page == hidden_page

    def test_all_external_pages_raises_error(self):
        """Test that navigation with only external pages raises an error,
        because at least one non-external page is required for default."""
        with pytest.raises(StreamlitAPIException) as exc_info:
            st.navigation(
                [
                    st.Page("https://example.com", title="Example"),
                    st.Page("https://docs.streamlit.io", title="Docs"),
                ]
            )
        assert "non-external page" in str(exc_info.value)

    def test_mixed_internal_external_default_is_first_internal(self):
        """Test that when mixing internal and external pages without explicit default,
        the first internal page becomes the default (external pages are skipped)."""
        external_page = st.Page("https://example.com", title="Example")
        internal_page = st.Page("page1.py")
        page = st.navigation([external_page, internal_page])
        assert page == internal_page
        assert page._default

    def test_external_page_proto_fields(self):
        """Test that external_url is set for external pages and absent for internal."""
        st.navigation(
            [
                st.Page("page1.py"),
                st.Page("https://docs.streamlit.io", title="Docs"),
            ]
        )
        c = self.get_message_from_queue().navigation
        assert len(c.app_pages) == 2
        # Internal page has no external_url
        assert not c.app_pages[0].HasField("external_url")
        # External page has external_url set
        assert c.app_pages[1].HasField("external_url")
        assert c.app_pages[1].external_url == "https://docs.streamlit.io"

    def test_page_help_is_sent_and_registered(self):
        """Page help reaches the nav message and the page registry for visible,
        hidden, and external pages. Pages without help send none."""
        pages = [
            st.Page("page1.py", help="  Net revenue by **region**."),
            st.Page("page2.py"),
            st.Page("page3.py", visibility="hidden", help="A hidden page."),
            st.Page("https://docs.streamlit.io", title="Docs", help="The docs."),
        ]
        st.navigation(pages)
        expected_help = [
            "Net revenue by **region**.",
            "",
            "A hidden page.",
            "The docs.",
        ]

        c = self.get_message_from_queue().navigation
        assert [p.help for p in c.app_pages] == expected_help

        registry = self.script_run_ctx.pages_manager.get_pages()
        assert [registry[page._script_hash]["help"] for page in pages] == expected_help

    def test_direct_url_to_external_page_falls_back_to_default(self):
        """Test that when a user navigates directly to an external page's URL path,
        the default non-external page is returned instead of the external page."""
        external_page = st.Page("https://example.com", title="Example")
        internal_page = st.Page("page1.py")
        # Simulate direct URL access to the external page's url_path
        self.script_run_ctx.pages_manager.set_script_intent(
            external_page._script_hash, ""
        )
        page = st.navigation([external_page, internal_page])
        assert page == internal_page

    def test_external_and_internal_duplicate_url_path_raises(self):
        """Test that duplicate url_path between external and internal pages raises."""
        with pytest.raises(StreamlitAPIException) as exc:
            st.navigation(
                [
                    st.Page("page1.py"),
                    st.Page("https://example.com", title="foo", url_path="foo"),
                    st.Page("page2.py", url_path="foo"),
                ]
            )

        message = str(exc.value)
        assert "external URL `https://example.com` and `page2.py`" in message
        assert "Two pages resolve to the URL pathname `/foo`:" in message

    def test_two_external_pages_duplicate_url_path_raises(self):
        """Test that duplicate url_path between two external pages raises."""
        with pytest.raises(
            StreamlitAPIException,
            match="Two pages resolve to the URL pathname `/shared`:",
        ):
            st.navigation(
                [
                    st.Page("page1.py"),
                    st.Page("https://example.com", title="My Page", url_path="shared"),
                    st.Page("https://other.com", title="Other Page", url_path="shared"),
                ]
            )


def _make_callable_app_script_run_ctx(main_script_path: str) -> ScriptRunContext:
    """Build a ScriptRunContext with legacy pages/ directory detection disabled."""
    return ScriptRunContext(
        session_id="test",
        _enqueue=MagicMock(),
        query_string="",
        session_state=SafeSessionState(SessionState(), lambda: None),
        uploaded_file_mgr=MagicMock(),
        main_script_path=main_script_path,
        user_info={},
        fragment_storage=MagicMock(),
        pages_manager=PagesManager(main_script_path, disable_pages_directory=True),
        script_requests=MagicMock(),
    )


def _restore_script_run_ctx(original_ctx: ScriptRunContext | None) -> None:
    """Restore or clear the current thread's ScriptRunContext."""
    thread = threading.current_thread()
    if original_ctx is None:
        if hasattr(thread, SCRIPT_RUN_CONTEXT_ATTR_NAME):
            delattr(thread, SCRIPT_RUN_CONTEXT_ATTR_NAME)
    else:
        add_script_run_ctx(ctx=original_ctx)


def test_import_time_page_raises_helpful_error_in_script_run() -> None:
    """st.Page created outside a script run raises page-created-outside-script-run."""

    def page_fn() -> None:
        return None

    # Create Page outside any ScriptRunContext (simulates module import time).
    original_ctx = get_script_run_ctx(suppress_warning=True)
    try:
        with (
            patch("streamlit.navigation.page.get_script_run_ctx", return_value=None),
            patch(
                "streamlit.commands.navigation.get_script_run_ctx", return_value=None
            ),
        ):
            import_time_page = st.Page(page_fn, title="Overview")
            import_time_default_page = st.Page(page_fn, title="Home", default=True)

            # Bare-mode metadata properties that were never initialized raise immediately.
            for prop_name in ("title", "icon", "url_path"):
                with pytest.raises(StreamlitAPIException) as exc_info:
                    getattr(import_time_page, prop_name)
                assert exc_info.value.error_id == "page-created-outside-script-run"

            with pytest.raises(StreamlitAPIException) as exc_info:
                _ = import_time_default_page.url_path
            assert exc_info.value.error_id == "page-created-outside-script-run"

            # Calling .run() directly without st.navigation raises the specific guard.
            with pytest.raises(StreamlitAPIException) as exc_info:
                import_time_page.run()
            assert exc_info.value.error_id == "page-created-outside-script-run"

            # Bare-mode st.navigation([st.Page(...)]).run() remains a no-op outside a run.
            bare_page = st.Page(page_fn, title="Bare")
            selected = st.navigation([bare_page])
            selected.run()
            selected_for_run_ctx = st.navigation([st.Page(page_fn, title="Bare2")])

        # Inside an active ScriptRunContext, all navigation entrypoints and
        # external metadata checks reject the import-time Page.
        add_script_run_ctx(ctx=_make_callable_app_script_run_ctx("/tmp/app.py"))

        with pytest.raises(StreamlitAPIException) as exc_info:
            selected_for_run_ctx.run()
        assert exc_info.value.error_id == "page-created-outside-script-run"

        with pytest.raises(StreamlitAPIException) as exc_info:
            st.navigation([import_time_page])
        assert exc_info.value.error_id == "page-created-outside-script-run"

        with pytest.raises(StreamlitAPIException) as exc_info:
            st.switch_page(import_time_page)
        assert exc_info.value.error_id == "page-created-outside-script-run"

        with pytest.raises(StreamlitAPIException) as exc_info:
            st.page_link(import_time_page)
        assert exc_info.value.error_id == "page-created-outside-script-run"

        with pytest.raises(StreamlitAPIException) as exc_info:
            import_time_page.run()
        assert exc_info.value.error_id == "page-created-outside-script-run"

        with pytest.raises(StreamlitAPIException) as exc_info:
            _ = import_time_page.is_external
        assert exc_info.value.error_id == "page-created-outside-script-run"

        with pytest.raises(StreamlitAPIException) as exc_info:
            _ = import_time_page.external_url
        assert exc_info.value.error_id == "page-created-outside-script-run"
    finally:
        _restore_script_run_ctx(original_ctx)


def test_switch_page_and_page_link_use_navigation_hint_when_pages_dir_disabled(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Missing page errors mention st.navigation when disable_pages_directory=True."""
    script_file = tmp_path / "app.py"
    script_file.write_text("")
    (tmp_path / "pages").mkdir()

    original_ctx = get_script_run_ctx(suppress_warning=True)
    monkeypatch.setattr(PagesManager, "uses_pages_directory", True)
    try:
        add_script_run_ctx(ctx=_make_callable_app_script_run_ctx(str(script_file)))

        with pytest.raises(StreamlitPageNotFoundError) as switch_exc:
            st.switch_page("missing.py")
        assert "st.navigation" in str(switch_exc.value)
        assert "pages/" not in str(switch_exc.value)

        with pytest.raises(StreamlitPageNotFoundError) as link_exc:
            st.page_link("missing.py", label="Missing")
        assert "st.navigation" in str(link_exc.value)
        assert "pages/" not in str(link_exc.value)
        assert PagesManager.uses_pages_directory is True
    finally:
        _restore_script_run_ctx(original_ctx)
