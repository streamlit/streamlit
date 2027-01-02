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

import linecache
import logging
import threading
import unittest
import warnings
from typing import TYPE_CHECKING, Any
from unittest.mock import Mock, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit import deprecation_util
from streamlit.deprecation_util import (
    _shown_warnings,
    configure_server_deprecation_warnings,
    deprecate_func_name,
    deprecate_obj_name,
    make_use_container_width_warning,
    show_deprecation_warning,
)
from streamlit.errors import StreamlitDeprecationWarning
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    SCRIPT_RUN_CONTEXT_ATTR_NAME,
)
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.testutil import patch_config_options

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


@pytest.fixture(autouse=True)
def _isolate_from_other_tests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop server state and a script run context that other tests left behind."""
    monkeypatch.setattr(deprecation_util, "_reported_call_sites", None)
    monkeypatch.setattr(deprecation_util, "_server_filter", None)
    monkeypatch.delattr(
        threading.current_thread(), SCRIPT_RUN_CONTEXT_ATTR_NAME, raising=False
    )


class DeprecationUtilTest(unittest.TestCase):
    @patch("streamlit.deprecation_util._warn_at_caller")
    @patch("streamlit.warning")
    def test_show_deprecation_warning(self, mock_warning: Mock, mock_warn: Mock):
        """show_deprecation_warning always emits a Python warning, and prints to the browser only
        if config.client.showErrorDetails is True.
        """
        message = (
            "We regret the bother, but it's been fated:\n"
            "the function you called is DEPRECATED."
        )

        # config.client.showErrorDetails=True: warn AND show in browser
        with patch_config_options({"client.showErrorDetails": True}):
            show_deprecation_warning(message)
            mock_warn.assert_called_once_with(message)
            mock_warning.assert_called_once_with(message)

        mock_warn.reset_mock()
        mock_warning.reset_mock()

        # config.client.showErrorDetails=False: warn, but DON'T show in browser
        with patch_config_options({"client.showErrorDetails": False}):
            show_deprecation_warning(message)
            mock_warn.assert_called_once_with(message)
            mock_warning.assert_not_called()

    @parameterized.expand(
        [
            ("full",),
            (True,),
            ("true",),
            ("True",),
        ]
    )
    @patch("streamlit.deprecation_util._warn_at_caller")
    @patch("streamlit.warning")
    def test_show_deprecation_warning_with_full_details(
        self,
        show_error_details_value: str | bool,
        mock_warning: Mock,
        mock_warn: Mock,
    ):
        """Test that deprecation warnings are shown in browser when showErrorDetails
        is set to "full" or legacy True variations.
        """
        message = "This feature is deprecated."

        with patch_config_options(
            {"client.showErrorDetails": show_error_details_value}
        ):
            show_deprecation_warning(message)
            mock_warn.assert_called_once_with(message)
            mock_warning.assert_called_once_with(message)

    @parameterized.expand(
        [
            ("stacktrace",),
            ("type",),
            ("none",),
            (False,),
            ("false",),
            ("False",),
        ]
    )
    @patch("streamlit.deprecation_util._warn_at_caller")
    @patch("streamlit.warning")
    def test_show_deprecation_warning_with_reduced_details(
        self,
        show_error_details_value: str | bool,
        mock_warning: Mock,
        mock_warn: Mock,
    ):
        """Test that deprecation warnings are NOT shown in browser when showErrorDetails
        is set to "stacktrace", "type", "none", or legacy False variations.
        """
        message = "This feature is deprecated."

        with patch_config_options(
            {"client.showErrorDetails": show_error_details_value}
        ):
            show_deprecation_warning(message)
            mock_warn.assert_called_once_with(message)
            mock_warning.assert_not_called()

    @patch("streamlit.deprecation_util._warn_at_caller")
    @patch("streamlit.warning")
    def test_show_deprecation_warning_respects_show_in_browser_parameter(
        self, mock_warning: Mock, mock_warn: Mock
    ):
        """Test that show_in_browser=False always prevents browser warnings,
        regardless of config setting.
        """
        message = "This feature is deprecated."

        # Even with "full" setting, show_in_browser=False should suppress browser warning
        with patch_config_options({"client.showErrorDetails": "full"}):
            show_deprecation_warning(message, show_in_browser=False)
            mock_warn.assert_called_once_with(message)
            mock_warning.assert_not_called()

    @patch("streamlit.deprecation_util.show_deprecation_warning")
    def test_deprecate_func_name(self, mock_show_warning: Mock):
        def multiply(a, b):
            return a * b

        beta_multiply = deprecate_func_name(multiply, "beta_multiply")

        assert beta_multiply(3, 2) == 6

        expected_warning = (
            "`st.beta_multiply` is deprecated and will be removed in a future release. "
            "Use `st.multiply` instead."
        )
        mock_show_warning.assert_called_once_with(
            expected_warning, show_in_browser=True, show_once=False
        )

    @patch("streamlit.deprecation_util.show_deprecation_warning")
    def test_deprecate_func_name_with_override(self, mock_show_warning: Mock):
        def multiply(a, b):
            return a * b

        beta_multiply = deprecate_func_name(
            multiply, "beta_multiply", name_override="mul"
        )

        assert beta_multiply(3, 2) == 6

        expected_warning = (
            "`st.beta_multiply` is deprecated and will be removed in a future release. "
            "Use `st.mul` instead."
        )
        mock_show_warning.assert_called_once_with(
            expected_warning, show_in_browser=True, show_once=False
        )

    @patch("streamlit.deprecation_util.show_deprecation_warning")
    def test_deprecate_func_name_no_st_prefix(self, mock_show_warning: Mock):
        """Test deprecate_func_name with include_st_prefix=False."""

        def multiply(a, b):
            return a * b

        beta_multiply = deprecate_func_name(
            multiply, "beta_multiply", include_st_prefix=False
        )

        assert beta_multiply(3, 2) == 6

        expected_warning = (
            "`beta_multiply` is deprecated and will be removed in a future release. "
            "Use `multiply` instead."
        )
        mock_show_warning.assert_called_once_with(
            expected_warning, show_in_browser=True, show_once=False
        )

    @patch("streamlit.deprecation_util.show_deprecation_warning")
    def test_deprecate_func_name_show_in_browser_false(self, mock_show_warning: Mock):
        """Test deprecate_func_name with show_in_browser=False."""

        def multiply(a, b):
            return a * b

        beta_multiply = deprecate_func_name(
            multiply, "beta_multiply", show_in_browser=False
        )

        assert beta_multiply(3, 2) == 6

        expected_warning = (
            "`st.beta_multiply` is deprecated and will be removed in a future release. "
            "Use `st.multiply` instead."
        )
        mock_show_warning.assert_called_once_with(
            expected_warning, show_in_browser=False, show_once=False
        )

    @patch("streamlit.deprecation_util.show_deprecation_warning")
    def test_deprecate_func_name_show_once_true(self, mock_show_warning: Mock):
        """Test deprecate_func_name with show_once=True."""

        def multiply(a, b):
            return a * b

        beta_multiply = deprecate_func_name(multiply, "beta_multiply", show_once=True)

        assert beta_multiply(3, 2) == 6

        expected_warning = (
            "`st.beta_multiply` is deprecated and will be removed in a future release. "
            "Use `st.multiply` instead."
        )
        mock_show_warning.assert_called_once_with(
            expected_warning, show_in_browser=True, show_once=True
        )

    @patch("streamlit.deprecation_util.show_deprecation_warning")
    def test_deprecate_obj_name(self, mock_show_warning: Mock):
        """Test that we override dunder methods."""

        class DictClass(dict):
            pass

        beta_dict = deprecate_obj_name(DictClass(), "beta_dict", "my_dict")

        beta_dict["foo"] = "bar"
        assert beta_dict["foo"] == "bar"
        assert len(beta_dict) == 1
        assert list(beta_dict) == ["foo"]

        expected_warning = (
            "`st.beta_dict` is deprecated and will be removed in a future release. "
            "Use `st.my_dict` instead."
        )

        # We only show the warning a single time for a given object.
        mock_show_warning.assert_called_once_with(expected_warning)

    @patch("streamlit.deprecation_util.show_deprecation_warning")
    def test_deprecate_obj_name_no_st_prefix(self, mock_show_warning: Mock):
        class DictClass(dict):
            pass

        beta_dict = deprecate_obj_name(
            DictClass(),
            "beta_dict",
            "my_dict",
            include_st_prefix=False,
        )

        beta_dict["foo"] = "bar"
        assert beta_dict["foo"] == "bar"
        assert len(beta_dict) == 1
        assert list(beta_dict) == ["foo"]

        expected_warning = (
            "`beta_dict` is deprecated and will be removed in a future release. "
            "Use `my_dict` instead."
        )

        # We only show the warning a single time for a given object.
        mock_show_warning.assert_called_once_with(expected_warning)

    @patch("streamlit.deprecation_util._warn_at_caller")
    @patch("streamlit.warning")
    def test_show_deprecation_warning_show_once(
        self, mock_warning: Mock, mock_warn: Mock
    ):
        """Test that show_once=True only shows the warning once per unique message."""
        # Clear any previously shown warnings from other tests
        _shown_warnings.clear()

        message = "This feature is deprecated (show_once test)."

        with patch_config_options({"client.showErrorDetails": "full"}):
            # First call should show the warning
            show_deprecation_warning(message, show_once=True)
            assert mock_warn.call_count == 1
            assert mock_warning.call_count == 1

            # Second call with same message should NOT show the warning
            show_deprecation_warning(message, show_once=True)
            assert mock_warn.call_count == 1  # Still 1
            assert mock_warning.call_count == 1  # Still 1

            # Third call with same message should still NOT show the warning
            show_deprecation_warning(message, show_once=True)
            assert mock_warn.call_count == 1  # Still 1
            assert mock_warning.call_count == 1  # Still 1

            # Different message should show a new warning
            different_message = "A different deprecation warning."
            show_deprecation_warning(different_message, show_once=True)
            assert mock_warn.call_count == 2
            assert mock_warning.call_count == 2

    @patch("streamlit.deprecation_util._warn_at_caller")
    @patch("streamlit.warning")
    def test_show_deprecation_warning_without_show_once(
        self, mock_warning: Mock, mock_warn: Mock
    ):
        """Test that show_once=False (default) shows the warning every time."""
        message = "This feature is deprecated (multiple times)."

        with patch_config_options({"client.showErrorDetails": "full"}):
            # Each call should show the warning
            show_deprecation_warning(message)
            assert mock_warn.call_count == 1
            assert mock_warning.call_count == 1

            show_deprecation_warning(message)
            assert mock_warn.call_count == 2
            assert mock_warning.call_count == 2

            show_deprecation_warning(message)
            assert mock_warn.call_count == 3
            assert mock_warning.call_count == 3

    @patch("streamlit.deprecation_util.show_deprecation_warning")
    def test_deprecate_obj_name_getattr_delegates_and_warns(
        self, mock_show_warning: Mock
    ):
        """Accessing a non-magic attribute delegates to the wrapped object and warns.

        Regular attribute and method access goes through the wrapper's
        ``__getattr__`` (unlike the dunder methods, which are proxied as
        properties), so this exercises the delegation path.
        """

        class Thing:
            def __init__(self) -> None:
                self.value = 42

            def greet(self) -> str:
                return "hi"

        wrapped = deprecate_obj_name(Thing(), "beta_thing", "thing")

        assert wrapped.value == 42
        assert wrapped.greet() == "hi"
        # The warning is only shown a single time for a given object.
        mock_show_warning.assert_called_once()


@pytest.fixture
def recorded_warnings(
    monkeypatch: pytest.MonkeyPatch,
) -> Iterator[list[warnings.WarningMessage]]:
    """Record warnings under Python's default filters and undo filter changes."""
    monkeypatch.setattr("sys.warnoptions", [])
    with warnings.catch_warnings(record=True) as recorded:
        warnings.resetwarnings()
        warnings.filterwarnings("ignore", category=DeprecationWarning)
        warnings.filterwarnings(
            "default", category=DeprecationWarning, module="__main__"
        )
        yield recorded


def _run_app(code: str, module_name: str = "__main__") -> None:
    """Execute code in a new module, like a script rerun does."""
    namespace: dict[str, Any] = {"__name__": module_name, "st": st}
    exec(compile(code, "/app/my_app.py", "exec"), namespace)


_APP = "x = 1\nst.button('Hello', use_container_width=True)\n"


def test_warning_points_at_the_calling_line() -> None:
    """The warning names the user's file and line, not Streamlit's."""
    with pytest.warns(StreamlitDeprecationWarning) as recorded:
        _run_app(_APP)

    assert len(recorded) == 1
    assert (recorded[0].filename, recorded[0].lineno) == ("/app/my_app.py", 2)


def test_warnings_repeat_outside_a_server(
    recorded_warnings: list[warnings.WarningMessage],
) -> None:
    """Without a server, a second test running the same app still sees the warning."""
    _run_app(_APP)
    _run_app(_APP)

    assert len(recorded_warnings) == 2


def test_server_shows_helper_module_warnings_once_per_call_site(
    recorded_warnings: list[warnings.WarningMessage],
) -> None:
    """A server covers helper modules, and reruns don't repeat a warning."""
    _run_app(_APP, module_name="helpers")
    assert recorded_warnings == []

    configure_server_deprecation_warnings()
    for _ in range(3):
        _run_app(_APP, module_name="helpers")
        # Clears Python's warning registry, so that only the server's own
        # deduplication is tested.
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
    assert [w.lineno for w in recorded_warnings] == [2]

    _run_app("\n" + _APP, module_name="helpers")
    assert [w.lineno for w in recorded_warnings] == [2, 3]


def test_error_filter_raises_only_outside_a_server(
    recorded_warnings: list[warnings.WarningMessage],
) -> None:
    """An "error" filter fails tests, but a server logs the warning instead."""
    warnings.filterwarnings("error", category=StreamlitDeprecationWarning)
    with pytest.raises(StreamlitDeprecationWarning):
        _run_app(_APP)

    configure_server_deprecation_warnings()
    warnings.filterwarnings("error", category=StreamlitDeprecationWarning)
    with patch.object(deprecation_util._LOGGER, "warning") as mock_log:
        _run_app(_APP)
        _run_app(_APP)

    mock_log.assert_called_once()
    assert mock_log.call_args.args[1:3] == ("/app/my_app.py", 2)
    assert recorded_warnings == []


def test_warning_shows_the_current_source_line(tmp_path: Path) -> None:
    """The printed source line is up to date after the app file was edited."""
    script = tmp_path / "app.py"
    script.write_text("x = 1\n")
    assert linecache.getline(str(script), 1) == "x = 1\n"

    script.write_text("st.button('Hello', use_container_width=True)\n")
    with pytest.warns(StreamlitDeprecationWarning) as recorded:
        exec(compile(script.read_text(), str(script), "exec"), {"st": st})

    assert "st.button('Hello'" in warnings.formatwarning(
        recorded[0].message,
        recorded[0].category,
        recorded[0].filename,
        recorded[0].lineno,
    )


def test_server_keeps_user_warning_options(
    recorded_warnings: list[warnings.WarningMessage], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Filters from ``-W`` or ``PYTHONWARNINGS`` are not overridden."""
    monkeypatch.setattr("sys.warnoptions", ["ignore"])
    warnings.simplefilter("ignore")

    configure_server_deprecation_warnings()
    _run_app(_APP)

    assert recorded_warnings == []


def test_server_respects_logger_level(
    recorded_warnings: list[warnings.WarningMessage], caplog: pytest.LogCaptureFixture
) -> None:
    """A ``logger.level`` above "warning" silences deprecation warnings."""
    caplog.set_level(logging.ERROR, logger=deprecation_util._LOGGER.name)

    configure_server_deprecation_warnings()
    _run_app(_APP)

    assert recorded_warnings == []


@pytest.mark.parametrize(
    ("use_container_width", "false_keeps_width", "expected_fix"),
    [
        (True, False, 'Use `width="stretch"` instead of `use_container_width=True`.'),
        (True, True, 'Use `width="stretch"` instead of `use_container_width=True`.'),
        (False, False, 'Use `width="content"` instead of `use_container_width=False`.'),
        (False, True, "Remove `use_container_width=False`, which has no effect here."),
    ],
    ids=["true", "true_keeps_width", "false", "false_keeps_width"],
)
def test_make_use_container_width_warning(
    use_container_width: bool, false_keeps_width: bool, expected_fix: str
) -> None:
    """The message suggests the exact replacement for the passed value."""
    message = make_use_container_width_warning(
        use_container_width, false_keeps_width=false_keeps_width
    )

    assert message == (
        "`use_container_width` is deprecated and will be removed in a future "
        f"release. {expected_fix}"
    )


class UseContainerWidthDeprecationTest(DeltaGeneratorTestCase):
    @parameterized.expand(
        [
            ("st.button('a', use_container_width=True)", "Use"),
            ("st.download_button('a', 'b', use_container_width=True)", "Use"),
            ("st.link_button('a', 'https://a.b', use_container_width=True)", "Use"),
            (
                "st.page_link('https://a.b', label='a', use_container_width=True)",
                "Use",
            ),
            ("st.form('f').form_submit_button(use_container_width=True)", "Use"),
            ("st.popover('a', use_container_width=False)", "Use"),
            ("st.line_chart([1], use_container_width=False)", "Use"),
            ("st.line_chart([1], width=200, use_container_width=False)", "Remove"),
            ("st.dataframe([1], width=200, use_container_width=False)", "Remove"),
            ("st.map(use_container_width=False)", "Remove"),
            ("st.pydeck_chart(use_container_width=False)", "Remove"),
        ]
    )
    def test_warns_once_without_browser_output(
        self, code: str, expected_fix: str
    ) -> None:
        """Commands emit one Python warning with the right fix and no ``st.warning``."""
        with (
            patch("streamlit.warning") as mock_st_warning,
            pytest.warns(StreamlitDeprecationWarning) as recorded,
        ):
            _run_app(code)

        messages = [
            str(w.message)
            for w in recorded
            if issubclass(w.category, StreamlitDeprecationWarning)
        ]
        assert len(messages) == 1
        assert f"release. {expected_fix} `" in messages[0]
        mock_st_warning.assert_not_called()
