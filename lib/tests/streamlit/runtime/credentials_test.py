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

"""streamlit.runtime.credentials unit test."""

from __future__ import annotations

import os
import re
import textwrap
import unittest
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, call, mock_open, patch

import pytest
import requests_mock
from testfixtures import tempdir

from streamlit import file_util
from streamlit.runtime.credentials import (
    _TELEMETRY_HEADLESS_TEXT,
    Credentials,
    _Activation,
    _parse_metrics_destinations,
    _verify_email,
    check_credentials,
    email_prompt,
)
from tests.testutil import patch_config_options

if TYPE_CHECKING:
    from collections.abc import Iterator

PROMPT = "click.prompt"
MOCK_PATH = "/mock/home/folder/.streamlit/credentials.toml"

mock_get_path = MagicMock(return_value=MOCK_PATH)


class CredentialsClassTest(unittest.TestCase):
    """Credentials Class Unittest class."""

    def setUp(self):
        """Setup."""
        # Credentials._singleton should be None here, but a mis-behaving
        # test may have left it intact.
        Credentials._singleton = None

    def tearDown(self) -> None:
        Credentials._singleton = None

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_constructor(self):
        """Test Credentials constructor."""
        c = Credentials()

        assert c._conf_file == MOCK_PATH
        assert c.activation is None

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_get_current(self):
        """Test Credentials.get_current."""

        Credentials._singleton = None
        c = Credentials.get_current()

        assert Credentials._singleton == c

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_constructor_runs_twice(self):
        """Test Credentials constructor runs twice."""
        Credentials._singleton = None
        Credentials()
        with pytest.raises(RuntimeError) as e:
            Credentials()
        assert (
            str(e.value)
            == "Credentials already initialized. Use .get_current() instead"
        )

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_load(self):
        """Test Credentials.load()."""
        data = (
            textwrap.dedent(
                """
            [general]
            email = "user@domain.com"
        """
            )
            .strip()
            .encode()
        )
        m = mock_open(read_data=data)
        with patch("streamlit.runtime.credentials.open", m, create=True):
            c = Credentials.get_current()
            c.load()
            assert c.activation.email == "user@domain.com"

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_load_empty(self):
        """Test Credentials.load() with empty email"""
        data = (
            textwrap.dedent(
                """
            [general]
            email = ""
        """
            )
            .strip()
            .encode()
        )
        m = mock_open(read_data=data)
        with patch("streamlit.runtime.credentials.open", m, create=True):
            c = Credentials.get_current()
            c.load()
            assert c.activation.email == ""

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_load_twice(self):
        """Test Credentials.load() called twice."""
        c = Credentials.get_current()
        c.activation = _Activation("some_email", True)
        with patch("streamlit.runtime.credentials._LOGGER") as p:
            c.load()
            p.error.assert_called_once_with(
                "Credentials already loaded. Not rereading file."
            )

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_load_file_not_found(self):
        """Test Credentials.load() with FileNotFoundError."""
        with patch("streamlit.runtime.credentials.open") as m:
            m.side_effect = FileNotFoundError()
            c = Credentials.get_current()
            c.activation = None
            with pytest.raises(RuntimeError) as e:
                c.load()
            assert (
                str(e.value)
                == 'Credentials not found. Please run "streamlit activate".'
            )

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_load_permission_denied(self):
        """Test Credentials.load() with Perission denied."""
        with patch("streamlit.runtime.credentials.open") as m:
            m.side_effect = PermissionError(
                "[Errno 13] Permission denied: ~/.streamlit/credentials.toml"
            )
            c = Credentials.get_current()
            c.activation = None
            expected_msg = (
                f"\nUnable to load credentials from {MOCK_PATH}.\n"
                'Run "streamlit reset" and try again.\n'
            )
            with pytest.raises(RuntimeError, match=re.escape(expected_msg)):
                c.load()

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_check_activated_already_loaded(self):
        """Test Credentials.check_activated() already loaded."""
        c = Credentials.get_current()
        c.activation = _Activation("some_email", True)
        with patch("streamlit.runtime.credentials._exit") as p:
            c._check_activated(auto_resolve=False)
            p.assert_not_called()

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_check_activated_false(self):
        """Test Credentials.check_activated() not activated."""
        c = Credentials.get_current()
        c.activation = _Activation("some_email", False)
        with patch("streamlit.runtime.credentials._exit") as p:
            c._check_activated(auto_resolve=False)
            p.assert_called_once_with("Activation email not valid.")

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_check_activated_error(self):
        """Test Credentials.check_activated() has an error."""
        c = Credentials.get_current()
        c.activation = _Activation("some_email", True)
        with (
            patch.object(c, "load", side_effect=Exception("Some error")),
            patch("streamlit.runtime.credentials._exit") as p,
        ):
            c._check_activated(auto_resolve=False)
            p.assert_called_once_with("Some error")

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_save(self):
        """Test Credentials.save()."""
        c = Credentials.get_current()
        c.activation = _Activation("some_email", True)
        truth = textwrap.dedent(
            """
            [general]
            email = "some_email"
        """
        ).lstrip()

        streamlit_root_path = os.path.join(
            "/mock/home/folder", file_util.CONFIG_FOLDER_NAME
        )

        # patch streamlit.*.os.makedirs instead of os.makedirs for py35 compat
        with (
            patch(
                "streamlit.runtime.credentials.open", mock_open(), create=True
            ) as file_open,
            patch("streamlit.runtime.credentials.os.makedirs") as make_dirs,
        ):
            c.save()

            make_dirs.assert_called_once_with(streamlit_root_path, exist_ok=True)
            file_open.return_value.write.assert_called_once_with(truth)

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_activate_already_activated(self):
        """Test Credentials.activate() already activated."""
        c = Credentials.get_current()
        c.activation = _Activation("some_email", True)
        with patch("streamlit.runtime.credentials._LOGGER") as p:
            with pytest.raises(SystemExit):
                c.activate()
            assert p.error.call_count == 2
            assert p.error.call_args_list[1] == call("Already activated")

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_activate_already_activated_not_valid(self):
        """Test Credentials.activate() already activated but not valid."""
        c = Credentials.get_current()
        c.activation = _Activation("some_email", False)
        with patch("streamlit.runtime.credentials._LOGGER") as p:
            with pytest.raises(SystemExit):
                c.activate()
            assert p.error.call_count == 2
            assert str(p.error.call_args_list[1])[0:27] == "call('Activation not valid."

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_activate(self):
        """Test Credentials.activate()"""
        c = Credentials.get_current()
        c.activation = None

        with (
            patch.object(c, "load", side_effect=RuntimeError("Some error")),
            patch.object(c, "save") as patched_save,
            patch(PROMPT) as patched_prompt,
        ):
            patched_prompt.side_effect = ["user@domain.com"]
            c.activate()
            patched_save.assert_called_once()

            assert c.activation.email == "user@domain.com"
            assert c.activation.is_valid

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_reset(self):
        """Test Credentials.reset()."""
        c = Credentials.get_current()

        with patch("streamlit.runtime.credentials.os.remove") as p:
            Credentials.reset()
            p.assert_called_once_with(MOCK_PATH)

        assert c == Credentials.get_current()

    @patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path", mock_get_path
    )
    def test_Credentials_reset_error(self):
        """Test Credentials.reset() with error."""
        with (
            patch(
                "streamlit.runtime.credentials.os.remove",
                side_effect=OSError("some error"),
            ),
            patch("streamlit.runtime.credentials._LOGGER") as p,
        ):
            Credentials.reset()
            p.exception.assert_called_once_with("Error removing credentials file.")

    @tempdir()
    def test_email_send(self, temp_dir):
        """Test that saving a new Credential sends an email"""

        with requests_mock.mock() as m:
            m.get(
                "https://data.streamlit.io/metrics.json",
                status_code=200,
                json={"url": "https://www.example.com"},
            )
            m.post("https://www.example.com", status_code=200)
            creds: Credentials = Credentials.get_current()  # type: ignore
            creds._conf_file = str(Path(temp_dir.path) / "config.toml")
            creds.activation = _verify_email("email@example.com")
            creds.save()
            # Check that metrics url fetched
            first_request = m.request_history[0]
            assert first_request.method == "GET"
            assert first_request.url == "https://data.streamlit.io/metrics.json"
            # Check that email sent to the url fetched
            last_request = m.request_history[-1]
            assert last_request.method == "POST"
            assert last_request.url == "https://www.example.com/"
            assert '"userId": "email@example.com"' in last_request.text

    @tempdir()
    def test_email_send_posts_to_all_configured_destinations(self, temp_dir):
        """Saving credentials posts ``submittedEmail`` to every configured destination."""

        with requests_mock.mock() as m:
            m.get(
                "https://data.streamlit.io/metrics.json",
                status_code=200,
                json={
                    "urls": [
                        "https://www.example.com/a",
                        "https://www.example.com/b",
                    ]
                },
            )
            m.post("https://www.example.com/a", status_code=200)
            m.post("https://www.example.com/b", status_code=200)
            creds: Credentials = Credentials.get_current()  # type: ignore
            creds._conf_file = str(Path(temp_dir.path) / "config.toml")
            creds.activation = _verify_email("email@example.com")
            creds.save()

            post_urls = [req.url for req in m.request_history if req.method == "POST"]
            assert set(post_urls) == {
                "https://www.example.com/a",
                "https://www.example.com/b",
            }

    @tempdir()
    def test_email_send_still_posts_when_one_destination_fails(self, temp_dir):
        """A failed destination still posts to the others, then save logs the error."""

        with requests_mock.mock() as m:
            m.get(
                "https://data.streamlit.io/metrics.json",
                status_code=200,
                json={
                    "urls": [
                        "https://www.example.com/a",
                        "https://www.example.com/b",
                    ]
                },
            )
            m.post("https://www.example.com/a", status_code=500)
            m.post("https://www.example.com/b", status_code=200)
            creds: Credentials = Credentials.get_current()  # type: ignore
            creds._conf_file = str(Path(temp_dir.path) / "config.toml")
            creds.activation = _verify_email("email@example.com")
            with self.assertLogs(
                "streamlit.runtime.credentials", level="ERROR"
            ) as mock_logger:
                creds.save()
                post_urls = [
                    req.url for req in m.request_history if req.method == "POST"
                ]
                assert set(post_urls) == {
                    "https://www.example.com/a",
                    "https://www.example.com/b",
                }
                assert len(mock_logger.output) == 1
                assert "Error saving email" in mock_logger.output[0]

    @tempdir()
    def test_email_failed_metrics_fetch(self, temp_dir):
        """Test that saving a new Credential does not send an email if metrics fetch fails"""

        with requests_mock.mock() as m:
            m.get("https://data.streamlit.io/metrics.json", status_code=404)
            creds: Credentials = Credentials.get_current()
            creds._conf_file = str(Path(temp_dir.path) / "config.toml")
            creds.activation = _verify_email("email@example.com")
            with self.assertLogs(
                "streamlit.runtime.credentials", level="ERROR"
            ) as mock_logger:
                creds.save()
                assert len(m.request_history) == 1
                assert len(mock_logger.output) == 1
                assert "Failed to fetch metrics config" in mock_logger.output[0]

    @tempdir()
    def test_email_not_send(self, temp_dir):
        """
        Test that saving a new Credential does not send an email if the email is invalid
        """

        with requests_mock.mock() as m:
            m.get(
                "https://data.streamlit.io/metrics.json",
                status_code=200,
                json={"url": "https://www.example.com"},
            )
            m.post("https://www.example.com", status_code=200)
            creds: Credentials = Credentials.get_current()  # type: ignore
            creds._conf_file = str(Path(temp_dir.path) / "config.toml")
            creds.activation = _verify_email("some_email")
            creds.save()
            assert len(m.request_history) == 0
            # Invalid activations are not written. activate() only saves valid ones.
            assert not Path(creds._conf_file).exists()

    @tempdir()
    def test_email_send_exception_handling(self, temp_dir):
        """
        Test that saving a new Credential catches and logs failures from the segment
        endpoint
        """
        with requests_mock.mock() as m:
            m.get(
                "https://data.streamlit.io/metrics.json",
                status_code=200,
                json={"url": "https://www.example.com"},
            )
            m.post("https://www.example.com", status_code=403)
            creds: Credentials = Credentials.get_current()  # type: ignore
            creds._conf_file = str(Path(temp_dir.path) / "config.toml")
            creds.activation = _verify_email("email@example.com")
            with self.assertLogs(
                "streamlit.runtime.credentials", level="ERROR"
            ) as mock_logger:
                creds.save()
                assert len(mock_logger.output) == 1
                assert "Error saving email" in mock_logger.output[0]


class ParseMetricsDestinationsTest(unittest.TestCase):
    """Unit tests for ``_parse_metrics_destinations``."""

    def test_uses_urls_when_https_entries_present(self) -> None:
        """HTTPS ``urls`` entries win over legacy ``url``."""

        assert _parse_metrics_destinations(
            {
                "urls": [
                    "https://a.example.com",
                    "http://insecure.example.com",
                    "https://a.example.com",
                    "https://b.example.com",
                ],
                "url": "https://legacy.example.com",
            }
        ) == ["https://a.example.com", "https://b.example.com"]

    def test_falls_back_to_url_when_urls_empty_or_invalid(self) -> None:
        """Empty or non-HTTPS ``urls`` fall back to legacy ``url``."""

        assert _parse_metrics_destinations(
            {"urls": [], "url": "https://legacy.example.com"}
        ) == ["https://legacy.example.com"]
        assert _parse_metrics_destinations(
            {
                "urls": ["http://insecure.example.com"],
                "url": "https://legacy.example.com",
            }
        ) == ["https://legacy.example.com"]

    def test_returns_empty_for_invalid_payloads(self) -> None:
        """Non-dict and invalid URL shapes yield no destinations."""

        assert _parse_metrics_destinations(None) == []
        assert _parse_metrics_destinations({}) == []
        assert _parse_metrics_destinations({"url": "not-a-url"}) == []


class CredentialsModulesTest(unittest.TestCase):
    """Credentials Module Unittest class."""

    def test_verify_email(self):
        """Test _verify_email."""
        assert _verify_email("user@domain.com").is_valid
        assert _verify_email("").is_valid
        assert not _verify_email("missing_at_sign").is_valid

    def test_show_emojis(self):
        assert "👋" in email_prompt()

    @patch("streamlit.runtime.credentials.env_util.IS_WINDOWS", new=True)
    @patch.dict(os.environ, {"WT_SESSION": ""}, clear=False)
    def test_show_emojis_windows(self):
        assert "👋" not in email_prompt()


@pytest.fixture
def credentials_file(tmp_path: Path) -> Iterator[Path]:
    """Point the credentials file at a path in ``tmp_path`` and reset the
    ``Credentials`` singleton around the test.
    """
    path = tmp_path / ".streamlit" / "credentials.toml"
    Credentials._singleton = None
    with patch(
        "streamlit.runtime.credentials.file_util.get_streamlit_file_path",
        return_value=str(path),
    ):
        yield path
    Credentials._singleton = None


def test_credentials_repr_shows_set_fields(credentials_file: Path) -> None:
    """The repr names the class and the credentials file, omitting unset fields."""
    assert repr(Credentials.get_current()) == (
        f"Credentials(_conf_file={str(credentials_file)!r})"
    )


def test_send_email_skips_posting_without_https_destinations(
    credentials_file: Path,
) -> None:
    """A metrics config without HTTPS destinations sends no email anywhere."""
    with requests_mock.mock() as m:
        m.get(
            "https://data.streamlit.io/metrics.json",
            status_code=200,
            json={"url": "http://insecure.example.com"},
        )
        creds = Credentials.get_current()
        creds.activation = _verify_email("email@example.com")
        creds.save()

        assert [req.method for req in m.request_history] == ["GET"]
    assert credentials_file.is_file()


def test_load_without_general_section_raises(credentials_file: Path) -> None:
    """A credentials file without a ``[general]`` section is an error."""
    credentials_file.parent.mkdir(parents=True)
    credentials_file.write_text(
        '[other]\nemail = "user@domain.com"\n', encoding="utf-8"
    )
    creds = Credentials.get_current()

    with pytest.raises(RuntimeError, match="Unable to load credentials"):
        creds.load()

    assert creds.activation is None


@pytest.mark.parametrize(
    ("file_content", "expect_reset"),
    [
        pytest.param(None, False, id="missing-file"),
        pytest.param('[other]\nemail = ""\n', True, id="no-general-section"),
    ],
)
def test_load_with_auto_resolve_activates_without_instructions(
    credentials_file: Path, file_content: str | None, expect_reset: bool
) -> None:
    """With ``auto_resolve``, a missing file activates directly, and an unreadable
    one is reset first; neither shows the getting-started instructions nor raises.
    """
    if file_content is not None:
        credentials_file.parent.mkdir(parents=True)
        credentials_file.write_text(file_content, encoding="utf-8")
    creds = Credentials.get_current()

    with (
        patch.object(Credentials, "reset") as reset,
        patch.object(creds, "activate") as activate,
    ):
        creds.load(auto_resolve=True)

    activate.assert_called_once_with(show_instructions=False)
    assert reset.called is expect_reset


@pytest.mark.parametrize(
    ("file_exists", "headless", "show_email_prompt", "expect_check"),
    [
        pytest.param(True, True, False, True, id="file-exists-headless"),
        pytest.param(False, True, True, False, id="no-file-headless"),
        pytest.param(False, False, False, False, id="no-file-no-email-prompt"),
        pytest.param(False, False, True, True, id="no-file-email-prompt"),
    ],
)
def test_check_credentials_checks_activation_only_when_needed(
    credentials_file: Path,
    file_exists: bool,
    headless: bool,
    show_email_prompt: bool,
    expect_check: bool,
) -> None:
    """Activation is checked when a credentials file exists or the email prompt
    can be shown, and skipped otherwise.
    """
    if file_exists:
        credentials_file.parent.mkdir(parents=True)
        credentials_file.write_text('[general]\nemail = ""\n', encoding="utf-8")

    with (
        patch_config_options(
            {"server.headless": headless, "server.showEmailPrompt": show_email_prompt}
        ),
        patch.object(Credentials, "_check_activated") as check_activated,
        patch("streamlit.runtime.credentials.cli_util.print_to_cli"),
    ):
        check_credentials()

    assert check_activated.called is expect_check


@pytest.mark.parametrize("gather_usage_stats_set", [True, False])
@pytest.mark.usefixtures("credentials_file")
def test_check_credentials_headless_telemetry_notice(
    gather_usage_stats_set: bool,
) -> None:
    """A headless start without credentials prints the usage stats notice
    unless ``browser.gatherUsageStats`` was set explicitly.
    """
    with (
        patch_config_options({"server.headless": True}),
        patch(
            "streamlit.runtime.credentials.config.is_manually_set",
            side_effect=lambda key: (
                key == "browser.gatherUsageStats" and gather_usage_stats_set
            ),
        ),
        patch("streamlit.runtime.credentials.cli_util.print_to_cli") as print_to_cli,
    ):
        check_credentials()

    if gather_usage_stats_set:
        print_to_cli.assert_not_called()
    else:
        print_to_cli.assert_called_once_with(_TELEMETRY_HEADLESS_TEXT)
