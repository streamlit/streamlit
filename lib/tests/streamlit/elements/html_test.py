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

import pathlib
from unittest.mock import patch

import pytest

import streamlit as st
from streamlit.elements.html import _is_file
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitMissingRequiredParameterError,
)
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import WidthConfigFields


def test_is_file_with_long_string() -> None:
    """Test that _is_file short-circuits for very long strings (likely HTML)."""
    long_html = "x" * 5000
    assert _is_file(long_html) is False


def test_is_file_with_html_tag_substring() -> None:
    """Test that _is_file short-circuits for strings containing '<'."""
    assert _is_file("not<a>file") is False


@pytest.mark.parametrize(
    "error",
    [OSError("broken"), ValueError("null byte"), TypeError("bad")],
    ids=["oserror", "valueerror", "typeerror"],
)
def test_is_file_returns_false_on_filesystem_error(error: Exception) -> None:
    """Path.is_file errors are treated as 'not a file'."""
    with patch("streamlit.elements.html.Path") as mock_path:
        mock_path.return_value.is_file.side_effect = error
        assert _is_file("shortpath") is False


def test_is_file_skips_windows_network_paths() -> None:
    """On Windows, _is_file never checks network paths on the filesystem."""
    with (
        patch("streamlit.env_util.IS_WINDOWS", True),
        patch("streamlit.elements.html.Path") as mock_path,
    ):
        assert _is_file(r"\\host\share\page.html") is False

    mock_path.assert_not_called()


def test_is_file_checks_network_style_paths_on_non_windows() -> None:
    """Outside Windows, network-style paths are ordinary paths and still checked."""
    with (
        patch("streamlit.env_util.IS_WINDOWS", False),
        patch("streamlit.elements.html.Path") as mock_path,
    ):
        mock_path.return_value.is_file.return_value = True
        assert _is_file("//host/share/page.html") is True

    mock_path.assert_called_once_with("//host/share/page.html")


def test_st_html_rejects_windows_network_path_objects() -> None:
    """On Windows, st.html rejects network Path objects before opening them."""
    with (
        patch("streamlit.env_util.IS_WINDOWS", True),
        patch("streamlit.elements.html.open", create=True) as mock_open,
        pytest.raises(StreamlitAPIException, match="Network paths"),
    ):
        st.html(pathlib.Path("//host/share/page.html"))

    mock_open.assert_not_called()


class StHtmlAPITest(DeltaGeneratorTestCase):
    """Test st.html API."""

    def test_unsafe_allow_javascript_default_false(self):
        """By default JS execution is disabled (flag False)."""
        st.html("<div>Hi</div>")
        el = self.get_delta_from_queue().new_element
        assert el.html.body == "<div>Hi</div>"
        assert el.html.unsafe_allow_javascript is False

    def test_unsafe_allow_javascript_true(self):
        """When enabled, the flag is serialized as True."""
        st.html("<div>Hi</div>", unsafe_allow_javascript=True)
        el = self.get_delta_from_queue().new_element
        assert el.html.body == "<div>Hi</div>"
        assert el.html.unsafe_allow_javascript is True

    def test_unsafe_allow_javascript_style_only_ignores_flag(self):
        """Style-only HTML ignores the JS flag since no scripts can execute."""
        css = "<style>body{background:red}</style>"
        st.html(css, unsafe_allow_javascript=True)
        # First message routes the style-only tag to the event container; then
        # the element
        _ = self.get_message_from_queue()
        style_el = self.get_delta_from_queue().new_element
        assert style_el.html.body == css
        assert style_el.html.unsafe_allow_javascript is False

    def test_st_html(self):
        """Test st.html."""
        st.html("<i> This is a i tag </i>")

        el = self.get_delta_from_queue().new_element
        assert el.html.body == "<i> This is a i tag </i>"

    def test_st_html_empty_body_throws_error(self):
        """Test st.html with empty body throws error."""
        with pytest.raises(StreamlitMissingRequiredParameterError):
            st.html("")

    def test_st_html_with_style_tag_only(self):
        """Test st.html with only a style tag."""
        st.html("<style>.stHeading h3 { color: purple; }</style>")

        # The style tag should be enqueued to the event delta generator
        style_msg = self.get_message_from_queue()
        assert style_msg.metadata.delta_path == [2, 0]

        # Check that html body is the expected style tag
        style_el = self.get_delta_from_queue().new_element
        assert style_el.html.body == "<style>.stHeading h3 { color: purple; }</style>"

    def test_st_html_with_style_tag_only_case_insensitive(self):
        """Test st.html with only a style tag (case insensitive)."""
        st.html("<STYLE>.stHeading h3 { color: purple; }</STYLE>")

        # The style tag should be enqueued to the event delta generator
        style_msg = self.get_message_from_queue()
        assert style_msg.metadata.delta_path == [2, 0]

        # Check that html body is the expected STYLE tag
        style_el = self.get_delta_from_queue().new_element
        assert style_el.html.body == "<STYLE>.stHeading h3 { color: purple; }</STYLE>"

    def test_st_html_with_comments(self):
        """Test st.html with comments."""
        # Check comment at start of string
        st.html("<!-- HTML Comment --> <style>.stMarkdown h4 { color: blue; }</style>")
        # The style tag should be enqueued to the event delta generator (comment & its location don't matter)
        style_msg = self.get_message_from_queue()
        assert style_msg.metadata.delta_path == [2, 0]
        style_el = self.get_delta_from_queue().new_element
        assert (
            style_el.html.body
            == "<!-- HTML Comment --> <style>.stMarkdown h4 { color: blue; }</style>"
        )

        # Check comment at end of string
        st.html("<style>.stMarkdown h4 { color: blue; }</style> <!-- HTML Comment -->")
        style_msg = self.get_message_from_queue()
        assert style_msg.metadata.delta_path == [2, 1]
        style_el = self.get_delta_from_queue().new_element
        assert (
            style_el.html.body
            == "<style>.stMarkdown h4 { color: blue; }</style> <!-- HTML Comment -->"
        )

    def test_st_html_with_style_and_other_tags(self):
        """Test st.html with style and other tags."""
        st.html("<style>.stHeading h3 { color: purple; }</style><h1>Hello, World!</h1>")

        # Since there's a mix of style and other tags, html is enqueued to the main delta generator
        msg = self.get_message_from_queue()
        assert msg.metadata.delta_path == [0, 0]
        el = self.get_delta_from_queue().new_element
        assert (
            el.html.body
            == "<style>.stHeading h3 { color: purple; }</style><h1>Hello, World!</h1>"
        )

    def test_st_html_with_css_file(self):
        """Test st.html with CSS file."""
        st.html(pathlib.Path(__file__).parent / "test_html.css")

        el = self.get_delta_from_queue().new_element
        # Check that the CSS file contents are wrapped in a style tag
        assert (
            el.html.body
            == "<style>h1 {\n  color: red;\n}\n\nh2 {\n  color: blue;\n}\n</style>"
        )

    def test_st_html_with_file(self):
        """Test st.html with a file."""
        st.html(pathlib.Path(__file__).parent / "test_html.js")

        el = self.get_delta_from_queue().new_element
        assert el.html.body.strip() == "<button>Corgi</button>"

    def test_st_html_with_string_file_path(self):
        """Test st.html warns and doesn't read a string file path."""
        file_path = str(pathlib.Path(__file__).parent / "test_html.js")

        with (
            patch(
                "streamlit.elements.html.show_deprecation_warning"
            ) as mock_show_warning,
            patch("streamlit.elements.html.open") as mock_open,
        ):
            st.html(file_path)

        mock_show_warning.assert_called_once_with(
            "Passing a local file path as a string to `st.html` is no longer "
            "supported. To load a local file, pass a `pathlib.Path` object instead."
        )
        mock_open.assert_not_called()
        el = self.get_delta_from_queue().new_element
        assert el.html.body == file_path

    def test_st_html_with_path(self):
        """Test st.html with path."""
        st.html(pathlib.Path(__file__).parent / "test_html.js")

        el = self.get_delta_from_queue().new_element
        assert el.html.body.strip() == "<button>Corgi</button>"

    def test_st_html_with_dunderstr(self):
        """Test st.html with __str__."""

        class MyClass:
            def __str__(self):
                return "mystr"

        obj = MyClass()

        st.html(obj)

        el = self.get_delta_from_queue().new_element
        assert el.html.body == "mystr"

    def test_st_html_with_repr_html(self):
        """Test st.html with _repr_html_."""

        class MyClass:
            def _repr_html_(self):
                return "<div>html</div>"

        obj = MyClass()

        st.html(obj)

        el = self.get_delta_from_queue().new_element
        assert el.html.body == "<div>html</div>"

    def test_st_html_with_repr_html_and_dunderstr(self):
        """Test st.html with _repr_html_ and dunderstr: html should win."""

        class MyClass:
            def __str__(self):
                return "mystr"

            def _repr_html_(self):
                return "<div>html</div>"

        obj = MyClass()

        st.html(obj)

        el = self.get_delta_from_queue().new_element
        assert el.html.body == "<div>html</div>"

    def test_st_html_with_width(self):
        """Test st.html with different width types."""
        test_cases = [
            (500, WidthConfigFields.PIXEL_WIDTH.value, "pixel_width", 500),
            ("stretch", WidthConfigFields.USE_STRETCH.value, "use_stretch", True),
            ("content", WidthConfigFields.USE_CONTENT.value, "use_content", True),
        ]

        for width_value, expected_width_spec, field_name, field_value in test_cases:
            with self.subTest(width_value=width_value):
                st.html("<p>test html</p>", width=width_value)

                el = self.get_delta_from_queue().new_element
                assert el.html.body == "<p>test html</p>"

                assert el.width_config.WhichOneof("width_spec") == expected_width_spec
                assert getattr(el.width_config, field_name) == field_value

    def test_st_html_with_invalid_width(self):
        """Test st.html with invalid width values."""
        test_cases = [
            (
                "invalid",
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
            (
                -100,
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
            (
                0,
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
            (
                100.5,
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
        ]

        for width_value, expected_error_message in test_cases:
            with self.subTest(width_value=width_value):
                with pytest.raises(StreamlitAPIException) as exc:
                    st.html("<p>test html</p>", width=width_value)

                assert expected_error_message in str(exc.value)

    def test_st_html_default_width(self):
        """Test that st.html defaults to stretch width."""
        st.html("<p>test html</p>")

        el = self.get_delta_from_queue().new_element
        assert el.html.body == "<p>test html</p>"
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert el.width_config.use_stretch is True

    def test_st_html_style_only_no_width_config(self):
        """Test that st.html with only style tags doesn't apply width configuration."""
        st.html("<style>.test { color: red; }</style>", width=300)

        # The style tag should be enqueued to the event delta generator
        style_msg = self.get_message_from_queue()
        assert style_msg.metadata.delta_path == [2, 0]

        # Check that html body is the expected style tag
        style_el = self.get_delta_from_queue().new_element
        assert style_el.html.body == "<style>.test { color: red; }</style>"

        # Verify that no width configuration is applied for style-only HTML
        assert not style_el.HasField("width_config")

    def test_st_html_with_nonhtml_filelike_str(self):
        """Test st.html with a string that's neither HTML-like nor a real file."""
        with patch(
            "streamlit.elements.html.show_deprecation_warning"
        ) as mock_show_warning:
            st.html("foo/fake.html")

        # A string that doesn't resolve to a file must not trigger the warning.
        mock_show_warning.assert_not_called()
        el = self.get_delta_from_queue().new_element
        assert el.html.body == "foo/fake.html"
