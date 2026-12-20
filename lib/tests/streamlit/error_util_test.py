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

import contextlib
import io
import unittest
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from streamlit.error_util import (
    _log_uncaught_app_exception,
    _print_rich_exception,
    handle_uncaught_app_exception,
    show_uncaught_app_exception,
)
from streamlit.errors import StreamlitAPIException
from tests import testutil

if TYPE_CHECKING:
    from collections.abc import Iterator


class ErrorUtilTest(unittest.TestCase):
    def test_handle_print_rich_exception(self):
        """Test if the print rich exception method is working fine."""

        with io.StringIO() as buf:
            # Capture stdout logs (rich logs to stdout)
            with contextlib.redirect_stdout(buf):
                _print_rich_exception(Exception("boom!"))
            # Capture the stdout output
            captured_output = buf.getvalue()

            assert "Exception:" in captured_output
            assert "boom!" in captured_output

    def test_handle_uncaught_app_exception_with_rich(self):
        """Test if the exception is logged with rich enabled and disabled."""
        exc = Exception("boom!")
        # The default is to use rich if rich is installed:
        with io.StringIO() as buf:
            # Capture stdout logs (rich logs to stdout)
            with contextlib.redirect_stdout(buf):
                handle_uncaught_app_exception(exc)
            # Capture the stdout output
            captured_output = buf.getvalue()

            assert "Exception:" in captured_output
            assert "boom!" in captured_output
            # Uncaught app exception is only used by the non-rich exception logging
            assert "Uncaught app exception" not in captured_output

        with (
            testutil.patch_config_options({"logger.enableRich": False}),
            io.StringIO() as buf,
        ):
            # Capture stdout logs
            with contextlib.redirect_stdout(buf):
                handle_uncaught_app_exception(exc)
            # Capture the stdout output
            captured_output = buf.getvalue()

            # With rich deactivated, the exception is not logged to stdout
            assert "Exception:" not in captured_output
            assert "boom!" not in captured_output

    def test_handle_uncaught_app_exception_with_rich_doesnt_call_logger(self):
        """Test that if rich is enabled, the logger error is not used."""
        # The default is to use rich if rich is installed (which is the case in the
        # test environment):
        with patch("streamlit.error_util._LOGGER.error") as mock_logger:
            handle_uncaught_app_exception(Exception("boom!"))
            mock_logger.assert_not_called()

        # Test if it is explicitly enabled:
        with (
            testutil.patch_config_options({"logger.enableRich": True}),
            patch("streamlit.error_util._LOGGER.error") as mock_logger,
        ):
            handle_uncaught_app_exception(Exception("boom!"))
            mock_logger.assert_not_called()

        # Test if it is explicitly disabled:
        with (
            testutil.patch_config_options({"logger.enableRich": False}),
            patch("streamlit.error_util._LOGGER.error") as mock_logger,
        ):
            handle_uncaught_app_exception(Exception("boom!"))
            mock_logger.assert_called_once()

    def test_handle_uncaught_app_exception_falls_back_when_rich_fails(self) -> None:
        """Rich formatting failures fall back to the standard logger."""
        with (
            testutil.patch_config_options({"logger.enableRich": True}),
            patch(
                "streamlit.error_util._print_rich_exception",
                side_effect=RuntimeError("rich failed"),
            ),
            patch("streamlit.error_util._LOGGER.error") as mock_logger,
        ):
            handle_uncaught_app_exception(Exception("boom!"))
            mock_logger.assert_called_once()

    @patch(
        "streamlit.error_util.exception._exception",
        side_effect=RuntimeError("display failed"),
    )
    def test_show_uncaught_app_exception_swallows_display_errors(
        self, mock_display: MagicMock
    ) -> None:
        """UI display failures must not replace the original exception."""
        show_uncaught_app_exception(RuntimeError("original"))
        mock_display.assert_called_once()


@pytest.fixture
def skills_recommendation_unchecked() -> Iterator[None]:
    """Reset the once-per-process skills tip flag for the test."""
    with patch("streamlit.error_util._skills_recommendation_checked", False):
        yield


@pytest.mark.usefixtures("skills_recommendation_unchecked")
def test_uncaught_streamlit_error_recommends_skills_once() -> None:
    """The first uncaught Streamlit error logs the skills tip; later ones don't."""
    with (
        testutil.patch_config_options({"logger.enableRich": False}),
        patch(
            "streamlit.web.skills.should_recommend_skills_in_console",
            return_value=True,
        ) as mock_should_recommend,
        patch("streamlit.error_util._LOGGER") as mock_logger,
    ):
        _log_uncaught_app_exception(StreamlitAPIException("boom!"))
        _log_uncaught_app_exception(StreamlitAPIException("boom again!"))

    mock_should_recommend.assert_called_once()
    mock_logger.info.assert_called_once()
    assert "streamlit skills" in mock_logger.info.call_args.args[0]


@pytest.mark.usefixtures("skills_recommendation_unchecked")
def test_other_errors_do_not_use_up_the_skills_recommendation() -> None:
    """Errors outside Streamlit's API neither log the tip nor stop a later one."""
    with (
        testutil.patch_config_options({"logger.enableRich": False}),
        patch(
            "streamlit.web.skills.should_recommend_skills_in_console",
            return_value=True,
        ),
        patch("streamlit.error_util._LOGGER") as mock_logger,
    ):
        _log_uncaught_app_exception(ZeroDivisionError("boom!"))
        mock_logger.info.assert_not_called()

        _log_uncaught_app_exception(StreamlitAPIException("boom!"))
        mock_logger.info.assert_called_once()


@pytest.mark.usefixtures("skills_recommendation_unchecked")
@pytest.mark.parametrize(
    "check",
    [
        pytest.param({"return_value": False}, id="not_recommended"),
        pytest.param({"side_effect": OSError("unreadable")}, id="check_fails"),
    ],
)
def test_skills_recommendation_skipped(check: dict[str, object]) -> None:
    """No tip when the console check says no, and a failing check never raises."""
    with (
        testutil.patch_config_options({"logger.enableRich": False}),
        patch("streamlit.web.skills.should_recommend_skills_in_console", **check),
        patch("streamlit.error_util._LOGGER") as mock_logger,
    ):
        _log_uncaught_app_exception(StreamlitAPIException("boom!"))

    mock_logger.info.assert_not_called()
    mock_logger.error.assert_called_once()
