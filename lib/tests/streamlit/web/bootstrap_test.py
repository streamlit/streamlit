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

import asyncio
import importlib
import os
import os.path
import sys
import threading
import types
from contextlib import contextmanager
from io import StringIO
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase
from unittest.mock import Mock, mock_open, patch

import pytest
from starlette.middleware.sessions import SessionMiddleware

from streamlit import config
from streamlit.runtime.runtime import Runtime
from streamlit.runtime.secrets import Secrets
from streamlit.web import bootstrap
from streamlit.web.server.starlette.starlette_app import create_streamlit_middleware
from tests import testutil
from tests.testutil import patch_config_options


class BootstrapPrintTest(IsolatedAsyncioTestCase):
    """Test bootstrap.py's printing functions.

    (We use `IsolatedAsyncioTestCase` to ensure that an asyncio event loop
    exists in tests that implicitly rely on one.)
    """

    def setUp(self):
        self.orig_stdout = sys.stdout
        sys.stdout = StringIO()

    def tearDown(self):
        sys.stdout.close()  # sys.stdout is a StringIO at this point.
        sys.stdout = self.orig_stdout

    def test_print_hello_message(self):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": True}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {"browser.serverAddress": "the-address"}
        )

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(True)

        out = sys.stdout.getvalue()
        assert "Welcome to Streamlit. Check out our demo in your browser." in out
        assert "URL: http://the-address" in out

    def test_print_url_hidden_when_config_set(self):
        """Test that _print_url outputs nothing when logger.hideWelcomeMessage is True."""
        with patch_config_options({"logger.hideWelcomeMessage": True}):
            bootstrap._print_url(True)

        out = sys.stdout.getvalue()
        assert out == ""

    def test_print_urls_configured(self):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": True}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {"browser.serverAddress": "the-address"}
        )

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "You can now view your Streamlit app in your browser." in out
        assert "URL: http://the-address" in out

    @patch("streamlit.net_util.get_external_ip")
    @patch("streamlit.net_util.get_internal_ip")
    def test_print_urls_remote(self, mock_get_internal_ip, mock_get_external_ip):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {"server.headless": True}
        )

        mock_get_internal_ip.return_value = "internal-ip"
        mock_get_external_ip.return_value = "external-ip"

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: http://localhost" in out
        assert "Network URL: http://internal-ip" in out
        assert "External URL: http://external-ip" in out

    @patch("streamlit.net_util.get_external_ip")
    @patch("streamlit.net_util.get_internal_ip")
    def test_print_urls_remote_no_external(
        self, mock_get_internal_ip, mock_get_external_ip
    ):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {"server.headless": True}
        )

        mock_get_internal_ip.return_value = "internal-ip"
        mock_get_external_ip.return_value = None

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: http://localhost" in out
        assert "Network URL: http://internal-ip" in out
        assert "External URL: http://external-ip" not in out

    @patch("streamlit.net_util.get_external_ip")
    @patch("streamlit.net_util.get_internal_ip")
    def test_print_urls_remote_no_internal(
        self, mock_get_internal_ip, mock_get_external_ip
    ):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {"server.headless": True}
        )

        mock_get_internal_ip.return_value = None
        mock_get_external_ip.return_value = "external-ip"

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: http://localhost" in out
        assert "Network URL: http://internal-ip" not in out
        assert "External URL: http://external-ip" in out

    @patch("streamlit.net_util.get_internal_ip")
    def test_print_urls_local(self, mock_get_internal_ip):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {"server.headless": False}
        )

        mock_get_internal_ip.return_value = "internal-ip"

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: http://localhost" in out
        assert "Network URL: http://internal-ip" in out

    @patch("streamlit.net_util.get_internal_ip")
    def test_print_urls_port(self, mock_get_internal_ip):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {
                "server.headless": False,
                "server.port": 9988,
                "global.developmentMode": False,
            }
        )

        mock_get_internal_ip.return_value = "internal-ip"

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: http://localhost:9988" in out
        assert "Network URL: http://internal-ip:9988" in out

    @patch("streamlit.net_util.get_internal_ip")
    def test_print_urls_base(self, mock_get_internal_ip):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {
                "server.headless": False,
                "server.baseUrlPath": "foo",
                "server.port": 8501,
                "global.developmentMode": False,
            }
        )

        mock_get_internal_ip.return_value = "internal-ip"

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: http://localhost:8501/foo" in out
        assert "Network URL: http://internal-ip:8501/foo" in out

    @patch("streamlit.net_util.get_internal_ip")
    def test_print_urls_base_no_internal(self, mock_get_internal_ip):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {
                "server.headless": False,
                "server.baseUrlPath": "foo",
                "server.port": 8501,
                "global.developmentMode": False,
            }
        )

        mock_get_internal_ip.return_value = None

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: http://localhost:8501/foo" in out
        assert "Network URL: http://internal-ip:8501/foo" not in out

    @patch("streamlit.net_util.get_internal_ip", return_value="internal-ip")
    def test_print_urls_ssl(self, mock_get_internal_ip):
        with patch_config_options(
            {
                "server.headless": False,
                "server.port": 9988,
                "global.developmentMode": False,
                "server.sslCertFile": "/tmp/aa",
                "server.sslKeyFile": "/tmp/aa",
            }
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: https://localhost:9988" in out
        assert "Network URL: https://internal-ip:9988" in out

    def test_print_socket(self):
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False}
        )

        mock_get_option = testutil.build_mock_config_get_option(
            {
                "server.address": "unix://mysocket.sock",
                "global.developmentMode": False,
            }
        )

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Unix Socket: unix://mysocket.sock" in out

    @patch("streamlit.net_util.get_internal_ip")
    def test_print_urls_with_wildcard_address(self, mock_get_internal_ip):
        """Verify 0.0.0.0 shows both Local URL and Network URL like default."""
        mock_get_internal_ip.return_value = "internal-ip"
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False, "server.address": True}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {
                "server.address": "0.0.0.0",
                "server.port": 8501,
                "global.developmentMode": False,
                "server.headless": False,
            }
        )

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: http://localhost:8501" in out
        assert "Network URL: http://internal-ip:8501" in out
        # The raw 0.0.0.0 address should not appear in the URL
        assert "0.0.0.0" not in out
        # Should not show generic "URL:" label (that's for specific addresses)
        # Using regex to match "URL:" that is NOT preceded by "Local " or "Network "
        import re

        assert not re.search(r"(?<!Local )(?<!Network )URL:", out)

    @patch("streamlit.net_util.get_internal_ip")
    def test_print_urls_with_ipv6_wildcard(self, mock_get_internal_ip):
        """Verify :: (IPv6 wildcard) shows both Local URL and Network URL like default."""
        mock_get_internal_ip.return_value = "internal-ip"
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False, "server.address": True}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {
                "server.address": "::",
                "server.port": 8501,
                "global.developmentMode": False,
                "server.headless": False,
            }
        )

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "Local URL: http://localhost:8501" in out
        assert "Network URL: http://internal-ip:8501" in out
        # The raw :: address should not appear in the URL
        assert "http://::" not in out
        # Should not show generic "URL:" label (that's for specific addresses)
        # Using regex to match "URL:" that is NOT preceded by "Local " or "Network "
        import re

        assert not re.search(r"(?<!Local )(?<!Network )URL:", out)

    @patch("streamlit.web.bootstrap.asyncio.get_running_loop", Mock())
    @patch.object(Secrets, "_parse", Mock())
    @patch("streamlit.web.bootstrap._maybe_print_skills_recommendation", Mock())
    @patch("streamlit.web.bootstrap._update_global_skills_in_background", Mock())
    @patch("streamlit.web.bootstrap._maybe_print_static_folder_warning")
    def test_maybe_print_static_folder_warning_called_once_on_server_start(
        self, mock_maybe_print_static_folder_warning
    ):
        """We should trigger _maybe_print_static_folder_warning on server start."""
        bootstrap._on_server_start(Mock())
        mock_maybe_print_static_folder_warning.assert_called_once()

    @patch("os.path.isdir", Mock(return_value=False))
    @patch("click.secho")
    def test_maybe_print_static_folder_warning_if_folder_doesnt_exist(self, mock_echo):
        """We should print a warning when static folder does not exist."""

        with testutil.patch_config_options({"server.enableStaticServing": True}):
            bootstrap._maybe_print_static_folder_warning("app_root/main_script_path")
            mock_echo.assert_called_once_with(
                "WARNING: Static file serving is enabled, but no static folder found "
                f"at {os.path.abspath('app_root/static')}. To disable static file "
                f"serving, set server.enableStaticServing to false.",
                fg="yellow",
            )

    @patch("os.path.isdir", Mock(return_value=True))
    @patch(
        "streamlit.file_util.get_directory_size",
        Mock(return_value=(2 * bootstrap.MAX_APP_STATIC_FOLDER_SIZE)),
    )
    @patch("click.secho")
    def test_maybe_print_static_folder_warning_if_folder_is_too_large(self, mock_echo):
        """
        We should print a warning and disable static files serving when static
        folder total size is too large.
        """

        with (
            testutil.patch_config_options({"server.enableStaticServing": True}),
            patch.object(config, "set_option") as mock_set_option,
        ):
            bootstrap._maybe_print_static_folder_warning("app_root/main_script_path")
            mock_echo.assert_called_once_with(
                "WARNING: Static folder size is larger than 1GB. "
                "Static file serving has been disabled.",
                fg="yellow",
            )
            mock_set_option.assert_called_once_with("server.enableStaticServing", False)

    @patch("streamlit.web.skills.are_skills_installed", Mock(return_value=False))
    def test_skills_recommendation_shown_when_not_installed(self):
        """Recommend installing skills when they are not yet installed."""
        with patch_config_options(
            {"server.headless": False, "logger.hideWelcomeMessage": False}
        ):
            bootstrap._maybe_print_skills_recommendation()

        out = sys.stdout.getvalue()
        assert "Help agents write better Streamlit apps?" in out
        assert "streamlit skills" in out
        assert "Install the official Streamlit skills" in out

    @patch("streamlit.web.skills.are_skills_installed", Mock(return_value=True))
    def test_skills_recommendation_hidden_when_installed(self):
        """Don't recommend installing skills when they are already installed."""
        with patch_config_options(
            {"server.headless": False, "logger.hideWelcomeMessage": False}
        ):
            bootstrap._maybe_print_skills_recommendation()

        assert sys.stdout.getvalue() == ""

    @patch("streamlit.web.skills.are_skills_installed", Mock(return_value=False))
    @patch("streamlit.env_util.IS_LINUX_OR_BSD", True)
    def test_skills_recommendation_hidden_in_headless_mode_on_linux(self):
        """Don't recommend installing skills to deployed apps."""
        with patch_config_options(
            {"server.headless": True, "logger.hideWelcomeMessage": False}
        ):
            bootstrap._maybe_print_skills_recommendation()

        assert sys.stdout.getvalue() == ""

    @patch("streamlit.web.skills.are_skills_installed")
    def test_skills_recommendation_hidden_when_welcome_message_hidden(
        self, mock_are_skills_installed
    ):
        """Don't recommend skills when the welcome message is hidden."""
        with patch_config_options(
            {"server.headless": False, "logger.hideWelcomeMessage": True}
        ):
            bootstrap._maybe_print_skills_recommendation()

        assert sys.stdout.getvalue() == ""
        # Should short-circuit before checking installation status.
        mock_are_skills_installed.assert_not_called()

    @patch("streamlit.config.get_config_options")
    def test_load_config_options(self, patched_get_config_options):
        """Test that bootstrap.load_config_options parses the keys properly and
        passes down the parameters.
        """

        flag_options = {
            "server_port": 3005,
            "server_headless": True,
            "browser_serverAddress": "localhost",
            "logger_level": "error",
            # global_minCachedMessageSize shouldn't be set below since it's None.
            "global_minCachedMessageSize": None,
        }

        bootstrap.load_config_options(flag_options)

        patched_get_config_options.assert_called_once_with(
            force_reparse=True,
            options_from_flags={
                "server.port": 3005,
                "server.headless": True,
                "browser.serverAddress": "localhost",
                "logger.level": "error",
            },
        )

    @patch("streamlit.web.bootstrap.asyncio.get_running_loop", Mock())
    @patch("streamlit.web.bootstrap._maybe_print_static_folder_warning", Mock())
    @patch("streamlit.web.bootstrap._maybe_print_skills_recommendation", Mock())
    @patch("streamlit.web.bootstrap._update_global_skills_in_background", Mock())
    @patch.object(Secrets, "_parse")
    def test_load_secrets(self, mock_load_secrets):
        """We should load secrets.toml on startup."""
        bootstrap._on_server_start(Mock())
        mock_load_secrets.assert_called_once()

    @patch("streamlit.web.bootstrap.asyncio.get_running_loop", Mock())
    @patch("streamlit.web.bootstrap._maybe_print_static_folder_warning", Mock())
    @patch("streamlit.web.bootstrap._maybe_print_skills_recommendation", Mock())
    @patch("streamlit.web.bootstrap._update_global_skills_in_background", Mock())
    @patch("streamlit.web.bootstrap._LOGGER.exception")
    @patch.object(Secrets, "_parse")
    def test_log_secret_load_error(self, mock_load_secrets, mock_log_exception):
        """If secrets throws an error on startup, we catch and log it."""
        mock_exception = Exception("Secrets exploded!")
        mock_load_secrets.side_effect = mock_exception

        bootstrap._on_server_start(Mock())
        mock_log_exception.assert_called_once_with("Failed to load secrets.toml file")

    @patch("streamlit.config.get_config_options")
    @patch("streamlit.web.bootstrap.watch_file")
    def test_install_config_watcher(
        self, patched_watch_file: Mock, patched_get_config_options: Mock
    ) -> None:
        """Test that config watchers are installed for all config file locations."""
        bootstrap._install_config_watchers(flag_options={"server_port": 8502})

        # watch_file should be called for each config file location (2 locations)
        assert patched_watch_file.call_count == 2

        # Verify watch_file was called with poll watcher and allow_nonexistent=True
        _args, kwargs = patched_watch_file.call_args_list[0]
        assert kwargs["watcher_type"] == "poll"
        assert kwargs["allow_nonexistent"] is True

        args, _kwargs = patched_watch_file.call_args_list[0]
        on_config_changed = args[1]

        # Simulate a config file change being detected.
        on_config_changed("/unused/nonexistent/file/path")

        patched_get_config_options.assert_called_once_with(
            force_reparse=True,
            options_from_flags={
                "server.port": 8502,
            },
        )


class BootstrapSecretsLoadTest(TestCase):
    """Eager secrets loading in ``prepare_streamlit_environment``."""

    MOCK_SECRETS_PATH = "/mock/secrets.toml"

    def setUp(self) -> None:
        self._prev_environ = dict(os.environ)
        self.secrets = Secrets()

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._prev_environ)

    @contextmanager
    def _secrets_patches(self, contents: str | None):
        """Patch startup so ``contents`` is the secrets file. ``None`` means the file is absent."""
        open_patch = (
            patch("builtins.open", mock_open(read_data=contents))
            if contents is not None
            else patch("builtins.open", side_effect=FileNotFoundError())
        )
        with (
            patch.object(bootstrap, "secrets", self.secrets),
            patch(
                "streamlit.web.server.server_util.secrets_singleton",
                self.secrets,
            ),
            patch_config_options(
                {
                    "secrets.files": [self.MOCK_SECRETS_PATH],
                    "server.cookieSecret": "from-config",
                }
            ),
            patch("streamlit.watcher.path_watcher.watch_file"),
            patch.object(bootstrap, "_initialize_mimetypes"),
            patch.object(bootstrap, "_fix_pydeck_mapbox_api_warning"),
            patch.object(bootstrap, "_maybe_print_static_folder_warning"),
            open_patch,
        ):
            yield

    def _prepare_with_secrets_file(self, contents: str | None) -> None:
        with self._secrets_patches(contents):
            bootstrap.prepare_streamlit_environment("app.py")

    def test_absent_secrets_file_is_non_fatal(self) -> None:
        """Missing secrets.toml must not log an error or prevent startup."""
        with patch.object(bootstrap._LOGGER, "exception") as mock_log:
            self._prepare_with_secrets_file(contents=None)
        mock_log.assert_not_called()
        assert os.environ.get("SMTP_PASSWORD") is None

    def test_malformed_secrets_toml_logs_and_continues(self) -> None:
        """Malformed TOML logs once and does not abort ``prepare_streamlit_environment``."""
        with self.assertLogs(bootstrap._LOGGER, level="ERROR") as logs:
            self._prepare_with_secrets_file(
                'SMTP_PASSWORD = "synthetic-secret-value"\nSMTP_PORT = ---\n'
            )

        assert len(logs.records) == 1
        record = logs.records[0]
        assert "Failed to load secrets:" in record.getMessage()
        assert "Error parsing secrets file" in record.getMessage()

    def test_malformed_secrets_do_not_abort_middleware_construction(self) -> None:
        """Malformed secrets.toml uses the config cookie secret, then startup logs the parse error."""

        malformed = 'SMTP_PASSWORD = "synthetic-secret-value"\nSMTP_PORT = ---\n'
        with self._secrets_patches(malformed):
            middleware_list = create_streamlit_middleware()
            session_middleware = next(
                mw for mw in middleware_list if mw.cls is SessionMiddleware
            )
            assert session_middleware.kwargs["secret_key"] == "from-config"

            with self.assertLogs(bootstrap._LOGGER, level="ERROR") as logs:
                bootstrap.prepare_streamlit_environment("app.py")

        assert len(logs.records) == 1
        record = logs.records[0]
        assert "Failed to load secrets:" in record.getMessage()
        assert "Error parsing secrets file" in record.getMessage()

    def test_valid_top_level_secrets_are_promoted_to_environ(self) -> None:
        """Valid scalar secrets are still copied into ``os.environ`` at startup."""
        with patch.object(bootstrap._LOGGER, "exception") as mock_log:
            self._prepare_with_secrets_file(
                'SMTP_PASSWORD = "synthetic-secret-value"\nSMTP_PORT = 587\n'
            )
        mock_log.assert_not_called()
        assert os.environ["SMTP_PASSWORD"] == "synthetic-secret-value"
        assert os.environ["SMTP_PORT"] == "587"


def test_prepare_streamlit_environment_rejects_invalid_env_var(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Startup fails with the `streamlit run` message for an invalid env var."""
    monkeypatch.setenv("STREAMLIT_SERVER_MAX_UPLOAD_SIZE", "abc")

    with (
        patch.object(bootstrap, "_initialize_mimetypes") as initialize_mimetypes,
        pytest.raises(
            RuntimeError,
            match=(
                r"Invalid value for '--server\.maxUploadSize' "
                r"\(env var: 'STREAMLIT_SERVER_MAX_UPLOAD_SIZE'\): "
                r".*not a valid integer"
            ),
        ),
    ):
        bootstrap.prepare_streamlit_environment("app.py")

    initialize_mimetypes.assert_not_called()


def test_prepare_streamlit_environment_configures_deprecation_warnings() -> None:
    """Both ``streamlit run`` and ``st.App`` rely on this to report deprecations."""
    with patch.object(
        bootstrap, "configure_server_deprecation_warnings"
    ) as configure_warnings:
        bootstrap.prepare_streamlit_environment("app.py")

    configure_warnings.assert_called_once_with()


@pytest.mark.parametrize("click_loaded", [True, False])
def test_prepare_streamlit_environment_reraises_other_validation_errors(
    click_loaded: bool,
) -> None:
    """An error from env var validation that isn't a Click error propagates as is.

    Without click loaded, as on hosts that don't install it, the handler
    doesn't import it either.
    """
    error = OSError("unexpected")

    with (
        patch.dict(sys.modules),
        patch.object(bootstrap.config, "_validate_env_vars", side_effect=error),
        patch.object(bootstrap, "_initialize_mimetypes") as initialize_mimetypes,
    ):
        if click_loaded:
            importlib.import_module("click")
        else:
            sys.modules.pop("click", None)

        with pytest.raises(OSError, match="unexpected") as exc_info:
            bootstrap.prepare_streamlit_environment("app.py")

        assert ("click" in sys.modules) is click_loaded

    assert exc_info.value is error
    initialize_mimetypes.assert_not_called()


class BootstrapRunTest(IsolatedAsyncioTestCase):
    def tearDown(self):
        #  Reset the Runtime._instance for subsequent test runs. Otherwise we will get
        # a "Runtime already exists" error.
        Runtime._instance = None

    def test_bootstrap_run(self):
        """Bootstrap run starts server and exits immediately for testing."""
        with testutil.patch_config_options({"server.headless": True}):
            bootstrap.run("", False, [], {}, stop_immediately_for_testing=True)

    async def test_bootstrap_run_in_existing_event_loop(self):
        """Bootstrap run works within an existing event loop."""
        with testutil.patch_config_options({"server.headless": True}):
            bootstrap.run("", False, [], {}, stop_immediately_for_testing=True)
            # When a loop is already running, run() schedules the server and
            # returns. Await that task so serve_with_signal is not leaked.
            bootstrap_tasks = [
                task
                for task in asyncio.all_tasks()
                if task.get_name() == "bootstrap.run_server"
            ]
            assert bootstrap_tasks
            await asyncio.gather(*bootstrap_tasks)

    def test_bootstrap_run_without_existing_event_loop(self):
        """Bootstrap run creates event loop when none exists."""
        import asyncio

        # Remove the existing event loop
        asyncio.set_event_loop(None)

        with testutil.patch_config_options({"server.headless": True}):
            bootstrap.run("", False, [], {}, stop_immediately_for_testing=True)


class BootstrapUvloopTest(TestCase):
    def test_returns_uvloop_factory_when_available(self):
        """uvloop's new_event_loop is used as the asyncio loop factory."""
        fake_uvloop = types.ModuleType("uvloop")
        fake_uvloop.new_event_loop = Mock(name="new_event_loop")

        with (
            patch.object(bootstrap.env_util, "IS_WINDOWS", False),
            patch.dict("sys.modules", {"uvloop": fake_uvloop}),
        ):
            factory = bootstrap._get_uvloop_loop_factory()

        assert factory is fake_uvloop.new_event_loop

    def test_returns_none_on_windows(self):
        """uvloop is not used on Windows."""
        fake_uvloop = types.ModuleType("uvloop")
        fake_uvloop.new_event_loop = Mock()

        with (
            patch.object(bootstrap.env_util, "IS_WINDOWS", True),
            patch.dict("sys.modules", {"uvloop": fake_uvloop}),
        ):
            assert bootstrap._get_uvloop_loop_factory() is None

    def test_returns_none_when_uvloop_missing(self):
        """Missing uvloop yields no loop factory."""
        with (
            patch.object(bootstrap.env_util, "IS_WINDOWS", False),
            patch.dict("sys.modules", {"uvloop": None}),
        ):
            assert bootstrap._get_uvloop_loop_factory() is None

    def test_returns_none_when_new_event_loop_missing(self):
        """An older uvloop without ``new_event_loop`` yields no loop factory."""
        fake_uvloop = types.ModuleType("uvloop")

        with (
            patch.object(bootstrap.env_util, "IS_WINDOWS", False),
            patch.dict("sys.modules", {"uvloop": fake_uvloop}),
        ):
            assert bootstrap._get_uvloop_loop_factory() is None

    def test_run_server_loop_uses_runner_loop_factory(self):
        """When uvloop can build a loop, the server uses loop_factory=uvloop."""
        fake_loop = Mock(name="uvloop")
        fake_factory = Mock(name="uvloop_factory", return_value=fake_loop)
        mock_runner = Mock()
        mock_runner.__enter__ = Mock(return_value=mock_runner)
        mock_runner.__exit__ = Mock(return_value=False)
        coro = Mock(name="main_coro")

        with (
            patch.object(
                bootstrap, "_get_uvloop_loop_factory", return_value=fake_factory
            ),
            patch(
                "streamlit.web.bootstrap.asyncio.Runner",
                return_value=mock_runner,
                create=True,
            ) as mock_runner_cls,
        ):
            bootstrap._run_server_loop(coro)

        fake_factory.assert_called_once_with()
        mock_runner_cls.assert_called_once()
        assert mock_runner_cls.call_args.kwargs["loop_factory"]() is fake_loop
        mock_runner.run.assert_called_once_with(coro)

    def test_run_server_loop_falls_back_when_factory_fails(self):
        """A failing uvloop factory falls back to the default loop."""
        coro = Mock(name="main_coro")
        fake_factory = Mock(name="uvloop_factory", side_effect=RuntimeError("boom"))

        with (
            patch.object(
                bootstrap, "_get_uvloop_loop_factory", return_value=fake_factory
            ),
            patch(
                "streamlit.web.bootstrap.asyncio.Runner",
                create=True,
            ) as mock_runner_cls,
            patch.object(bootstrap, "_try_install_uvloop") as mock_install,
            patch("streamlit.web.bootstrap.asyncio.run") as mock_run,
            patch.object(bootstrap._LOGGER, "warning") as mock_warning,
        ):
            bootstrap._run_server_loop(coro)

        mock_runner_cls.assert_not_called()
        mock_install.assert_not_called()
        mock_run.assert_called_once_with(coro)
        mock_warning.assert_called_once()

    def test_run_server_loop_falls_back_to_asyncio_run(self):
        """Without uvloop, the server uses the stdlib event loop."""
        coro = Mock(name="main_coro")

        with (
            patch.object(bootstrap, "_get_uvloop_loop_factory", return_value=None),
            patch.object(bootstrap, "_try_install_uvloop") as mock_install,
            patch("streamlit.web.bootstrap.asyncio.run") as mock_run,
        ):
            bootstrap._run_server_loop(coro)

        mock_install.assert_called_once()
        mock_run.assert_called_once_with(coro)

    def test_try_install_uvloop_skips_when_install_missing(self):
        """uvloop without install() does not raise or warn."""
        fake_uvloop = types.ModuleType("uvloop")

        with (
            patch.object(bootstrap.env_util, "IS_WINDOWS", False),
            patch.dict("sys.modules", {"uvloop": fake_uvloop}),
            patch.object(bootstrap._LOGGER, "warning") as mock_warning,
        ):
            bootstrap._try_install_uvloop()

        mock_warning.assert_not_called()


class BootstrapAsgiTest(IsolatedAsyncioTestCase):
    """Test bootstrap functions for ASGI app mode."""

    @patch("streamlit.web.bootstrap._update_global_skills_in_background", Mock())
    @patch("streamlit.web.bootstrap.report_watchdog_availability")
    @patch("streamlit.web.bootstrap._install_config_watchers")
    @patch("streamlit.web.bootstrap._fix_sys_argv")
    @patch("streamlit.web.bootstrap._fix_sys_path")
    def test_run_asgi_app_calls_bootstrap_functions(
        self,
        mock_fix_sys_path,
        mock_fix_sys_argv,
        mock_install_watchers,
        mock_report_watchdog,
    ):
        """Test that run_asgi_app calls the expected bootstrap functions."""
        with (
            testutil.patch_config_options(
                {"server.address": "localhost", "server.port": 8501}
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server.UvicornRunner"
            ) as mock_uvicorn_runner_cls,
        ):
            bootstrap.run_asgi_app(
                main_script_path="/path/to/main.py",
                app_import_string="myapp:app",
                args=["--arg1", "value1"],
                flag_options={"server_port": 8501},
            )

        # Verify process-level setup was called
        mock_fix_sys_path.assert_called_once_with("/path/to/main.py")
        mock_fix_sys_argv.assert_called_once_with(
            "/path/to/main.py", ["--arg1", "value1"]
        )
        mock_install_watchers.assert_called_once_with({"server_port": 8501})
        mock_report_watchdog.assert_called_once()

        # Verify UvicornRunner was called with the app import string
        mock_uvicorn_runner_cls.assert_called_once_with("myapp:app")
        mock_uvicorn_runner_cls.return_value.run.assert_called_once_with()

    def test_run_asgi_app_raises_without_uvicorn(self):
        """Test that run_asgi_app raises RuntimeError if uvicorn is not installed."""
        with patch.dict("sys.modules", {"uvicorn": None}):
            with pytest.raises(RuntimeError) as cm:
                bootstrap.run_asgi_app(
                    main_script_path="/path/to/main.py",
                    app_import_string="myapp:app",
                    args=[],
                    flag_options={},
                )
            assert "uvicorn is required" in str(cm.value)


class BootstrapSignalHandlerTest(TestCase):
    """Tests for _set_up_signal_handler."""

    def test_signal_handler_stops_server(self):
        """SIGTERM/SIGINT handlers call server.stop()."""
        mock_server = Mock()
        captured_handlers: dict[int, object] = {}

        def fake_signal(signum: int, handler: object) -> None:
            captured_handlers[signum] = handler

        with patch.object(bootstrap.signal, "signal", side_effect=fake_signal):
            bootstrap._set_up_signal_handler(mock_server)

        # SIGTERM and SIGINT are registered on all platforms.
        assert bootstrap.signal.SIGTERM in captured_handlers
        assert bootstrap.signal.SIGINT in captured_handlers

        # Invoking the SIGTERM handler should stop the server.
        captured_handlers[bootstrap.signal.SIGTERM](bootstrap.signal.SIGTERM, None)  # type: ignore[operator]
        mock_server.stop.assert_called_once()

    def test_signal_handler_defers_stop_to_running_event_loop(self):
        """The handler schedules server.stop() on the running loop instead of
        calling it inline, which would risk reentrant console writes."""
        mock_server = Mock()
        captured_handlers: dict[int, object] = {}

        def fake_signal(signum: int, handler: object) -> None:
            captured_handlers[signum] = handler

        with patch.object(bootstrap.signal, "signal", side_effect=fake_signal):
            bootstrap._set_up_signal_handler(mock_server)

        async def invoke_handler() -> None:
            captured_handlers[bootstrap.signal.SIGINT](bootstrap.signal.SIGINT, None)  # type: ignore[operator]
            # The stop call must not run inline inside the handler; it runs
            # as a callback on the next loop iteration.
            mock_server.stop.assert_not_called()
            await asyncio.sleep(0)

        asyncio.run(invoke_handler())
        mock_server.stop.assert_called_once()

    def test_uses_sigbreak_on_windows(self):
        """SIGBREAK is registered on Windows instead of SIGQUIT."""
        registered: list[int] = []

        def fake_signal(signum: int, _handler: object) -> None:
            registered.append(signum)

        # Inject a fake SIGBREAK constant since it doesn't exist on Linux.
        fake_sigbreak = 21  # arbitrary, distinct from SIGQUIT
        signal_module = bootstrap.signal
        with (
            patch.object(bootstrap.sys, "platform", "win32"),
            patch.object(signal_module, "signal", side_effect=fake_signal),
            patch.object(signal_module, "SIGBREAK", fake_sigbreak, create=True),
        ):
            bootstrap._set_up_signal_handler(Mock())

        assert fake_sigbreak in registered

    @pytest.mark.skipif(
        sys.platform == "win32",
        reason="signal.SIGQUIT does not exist on Windows",
    )
    def test_uses_sigquit_on_non_windows(self):
        """SIGQUIT is registered on non-Windows platforms."""
        registered: list[int] = []

        def fake_signal(signum: int, _handler: object) -> None:
            registered.append(signum)

        with (
            patch.object(bootstrap.sys, "platform", "linux"),
            patch.object(bootstrap.signal, "signal", side_effect=fake_signal),
        ):
            bootstrap._set_up_signal_handler(Mock())

        assert bootstrap.signal.SIGQUIT in registered


class BootstrapPydeckMapboxTest(TestCase):
    """Tests for _fix_pydeck_mapbox_api_warning."""

    def test_sets_mapbox_env_var_when_missing(self):
        """Sets MAPBOX_API_KEY to empty when it is unset."""
        with patch.dict(os.environ):
            os.environ.pop("MAPBOX_API_KEY", None)
            bootstrap._fix_pydeck_mapbox_api_warning()
            assert os.environ["MAPBOX_API_KEY"] == ""

    def test_does_not_overwrite_existing_mapbox_env_var(self):
        """Preserves an externally-set MAPBOX_API_KEY value."""
        with patch.dict(os.environ, {"MAPBOX_API_KEY": "external"}):
            bootstrap._fix_pydeck_mapbox_api_warning()
            assert os.environ["MAPBOX_API_KEY"] == "external"


@patch("streamlit.web.bootstrap.prepare_streamlit_environment", Mock())
@patch("streamlit.web.bootstrap._print_url", Mock())
@patch("streamlit.web.bootstrap._maybe_print_skills_recommendation", Mock())
@patch("streamlit.web.bootstrap._update_global_skills_in_background", Mock())
@patch("streamlit.web.bootstrap.cli_util.open_browser")
class BootstrapOnServerStartBrowserTest(IsolatedAsyncioTestCase):
    """Tests for the maybe_open_browser path inside _on_server_start."""

    async def _run_on_server_start(self) -> None:
        # prepare_streamlit_environment is mocked at the class level to avoid
        # leaking changes to os.environ (MAPBOX_API_KEY) and the global
        # mimetypes registry across tests.
        bootstrap._on_server_start(Mock(is_running_hello=False))
        # Yield to the event loop so the call_soon callback runs.
        await asyncio.sleep(0)

    async def test_does_not_open_browser_in_headless_mode(self, mock_open_browser):
        """The scheduled callback skips opening a browser when headless=True."""
        with testutil.patch_config_options({"server.headless": True}):
            await self._run_on_server_start()

        mock_open_browser.assert_not_called()

    async def test_opens_browser_for_manually_set_server_address(
        self, mock_open_browser
    ):
        """Opens a browser using the configured non-socket server.address."""
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False, "server.address": True}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {
                "server.headless": False,
                "server.address": "10.0.0.5",
                "server.port": 8501,
                "global.developmentMode": False,
            }
        )

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            await self._run_on_server_start()

        mock_open_browser.assert_called_once()
        url = mock_open_browser.call_args.args[0]
        assert "10.0.0.5" in url

    async def test_skips_browser_for_unix_socket_server_address(
        self, mock_open_browser
    ):
        """Does not open a browser when the server is bound to a unix socket."""
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False, "server.address": True}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {
                "server.headless": False,
                "server.address": "unix:///tmp/streamlit.sock",
                "global.developmentMode": False,
            }
        )

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            await self._run_on_server_start()

        mock_open_browser.assert_not_called()

    async def test_opens_browser_at_localhost_when_nothing_configured(
        self, mock_open_browser
    ):
        """Opens a browser at localhost when no explicit address is configured."""
        with testutil.patch_config_options(
            {
                "server.headless": False,
                "server.port": 8501,
                "global.developmentMode": False,
            }
        ):
            await self._run_on_server_start()

        mock_open_browser.assert_called_once()
        url = mock_open_browser.call_args.args[0]
        assert "localhost" in url


class BootstrapPrintUrlSpecificAddressTest(IsolatedAsyncioTestCase):
    """Tests for the manually-set non-wildcard server.address branch in _print_url."""

    def setUp(self):
        self.orig_stdout = sys.stdout
        sys.stdout = StringIO()

    def tearDown(self):
        sys.stdout.close()
        sys.stdout = self.orig_stdout

    def test_prints_single_url_for_specific_address(self):
        """A specific non-wildcard server.address should produce a single 'URL: ...' entry."""
        mock_is_manually_set = testutil.build_mock_config_is_manually_set(
            {"browser.serverAddress": False, "server.address": True}
        )
        mock_get_option = testutil.build_mock_config_get_option(
            {
                "server.address": "10.0.0.5",
                "server.port": 8501,
                "global.developmentMode": False,
                "server.headless": False,
            }
        )

        with (
            patch.object(config, "get_option", new=mock_get_option),
            patch.object(config, "is_manually_set", new=mock_is_manually_set),
        ):
            bootstrap._print_url(False)

        out = sys.stdout.getvalue()
        assert "URL: http://10.0.0.5:8501" in out
        # Should not also show the localhost/network URLs.
        assert "Local URL" not in out
        assert "Network URL" not in out


@patch("streamlit.web.bootstrap.asyncio.get_running_loop", Mock())
@patch("streamlit.web.bootstrap.prepare_streamlit_environment", Mock())
@patch("streamlit.web.bootstrap._print_url", Mock())
@patch("streamlit.web.bootstrap._maybe_print_skills_recommendation", Mock())
@patch("streamlit.web.bootstrap._update_global_skills_in_background")
def test_on_server_start_updates_global_skills(mock_update: Mock) -> None:
    """Starting the server kicks off the background global skills update."""
    bootstrap._on_server_start(Mock())

    mock_update.assert_called_once_with()


@patch("streamlit.web.bootstrap.report_watchdog_availability", Mock())
@patch("streamlit.web.bootstrap._install_config_watchers", Mock())
@patch("streamlit.web.bootstrap._fix_sys_argv", Mock())
@patch("streamlit.web.bootstrap._fix_sys_path", Mock())
@patch("streamlit.web.bootstrap._update_global_skills_in_background")
def test_asgi_app_run_context_updates_global_skills(mock_update: Mock) -> None:
    """Launching an st.App from the CLI also kicks off the global skills update."""
    with patch.object(config, "_server_mode", None):
        bootstrap._prepare_asgi_app_run_context("/path/to/main.py", [], {})

    mock_update.assert_called_once_with()


@patch_config_options({"server.headless": False})
def test_global_skills_update_runs_in_a_daemon_thread() -> None:
    """The update runs in a daemon thread, so it neither delays startup nor
    blocks the process from exiting.
    """
    threads: list[threading.Thread] = []
    real_thread = threading.Thread

    def make_thread(*args: Any, **kwargs: Any) -> threading.Thread:
        thread = real_thread(*args, **kwargs)
        threads.append(thread)
        return thread

    with (
        patch("streamlit.web.skills.update_global_skills") as mock_update,
        patch.object(bootstrap.threading, "Thread", side_effect=make_thread),
    ):
        bootstrap._update_global_skills_in_background()
        assert len(threads) == 1
        threads[0].join(timeout=10)

    assert threads[0].daemon
    mock_update.assert_called_once_with()


@patch_config_options({"server.headless": True})
def test_headless_start_skips_global_skills_update() -> None:
    """Headless starts, such as deployments and CI, never start the update."""
    with patch.object(bootstrap.threading, "Thread") as mock_thread:
        bootstrap._update_global_skills_in_background()

    mock_thread.assert_not_called()


@patch_config_options({"server.headless": False})
def test_global_skills_update_errors_never_escape() -> None:
    """Neither a failing update nor a thread that cannot start reaches the caller
    or the thread exception hook.
    """
    with (
        patch(
            "streamlit.web.skills.update_global_skills",
            side_effect=RuntimeError("boom"),
        ),
        patch.object(threading, "excepthook") as mock_excepthook,
    ):
        bootstrap._update_global_skills_in_background()
        for thread in threading.enumerate():
            if thread.name == "GlobalSkillsUpdate":
                thread.join(timeout=10)

    mock_excepthook.assert_not_called()

    with (
        patch.object(
            bootstrap.threading, "Thread", side_effect=RuntimeError("can't start")
        ),
        patch.object(bootstrap, "_LOGGER") as mock_logger,
    ):
        bootstrap._update_global_skills_in_background()

    mock_logger.debug.assert_called_once_with(
        "Could not start the global skills update", exc_info=True
    )


@pytest.mark.parametrize(
    ("is_windows", "uvloop_installed"),
    [(True, True), (False, False)],
    ids=["windows", "uvloop_missing"],
)
def test_try_install_uvloop_skips_install(
    is_windows: bool, uvloop_installed: bool
) -> None:
    """uvloop is not installed on Windows or when the package is missing."""
    fake_install = Mock(name="install")
    fake_uvloop = types.ModuleType("uvloop")
    fake_uvloop.install = fake_install

    with (
        patch.object(bootstrap.env_util, "IS_WINDOWS", is_windows),
        patch.dict(
            "sys.modules", {"uvloop": fake_uvloop if uvloop_installed else None}
        ),
        patch.object(bootstrap._LOGGER, "warning") as mock_warning,
    ):
        bootstrap._try_install_uvloop()

    fake_install.assert_not_called()
    mock_warning.assert_not_called()


@pytest.mark.parametrize(
    ("install_side_effect", "expect_warning"),
    [(None, False), (RuntimeError("boom"), True)],
    ids=["success", "install_fails"],
)
def test_try_install_uvloop_calls_install(
    install_side_effect: Exception | None, expect_warning: bool
) -> None:
    """uvloop.install() is called, and a failure falls back with a warning."""
    fake_uvloop = types.ModuleType("uvloop")
    fake_uvloop.install = Mock(name="install", side_effect=install_side_effect)

    with (
        patch.object(bootstrap.env_util, "IS_WINDOWS", False),
        patch.dict("sys.modules", {"uvloop": fake_uvloop}),
        patch.object(bootstrap._LOGGER, "warning") as mock_warning,
    ):
        bootstrap._try_install_uvloop()

    fake_uvloop.install.assert_called_once_with()
    assert mock_warning.called is expect_warning


@patch("streamlit.web.bootstrap.prepare_streamlit_environment", Mock())
@patch("streamlit.web.bootstrap._print_url", Mock())
@patch("streamlit.web.bootstrap._maybe_print_skills_recommendation", Mock())
@patch("streamlit.web.bootstrap._update_global_skills_in_background", Mock())
@patch("streamlit.web.bootstrap.report_watchdog_availability", Mock())
@patch("streamlit.web.bootstrap.cli_util.open_browser")
@patch("streamlit.web.bootstrap.asyncio.get_running_loop")
def test_on_server_start_opens_browser_at_browser_server_address(
    mock_get_running_loop: Mock, mock_open_browser: Mock
) -> None:
    """A manually set browser.serverAddress takes precedence over server.address."""
    mock_is_manually_set = testutil.build_mock_config_is_manually_set(
        {"browser.serverAddress": True, "server.address": True}
    )
    mock_get_option = testutil.build_mock_config_get_option(
        {
            "server.headless": False,
            "browser.serverAddress": "my-app.example.com",
            "server.address": "10.0.0.5",
            "browser.serverPort": 8501,
            "server.baseUrlPath": "",
            "server.sslCertFile": None,
            "global.developmentMode": False,
        }
    )

    with (
        patch.object(config, "get_option", new=mock_get_option),
        patch.object(config, "is_manually_set", new=mock_is_manually_set),
    ):
        bootstrap._on_server_start(Mock(is_running_hello=False))
        maybe_open_browser = mock_get_running_loop.return_value.call_soon.call_args[0][
            0
        ]
        maybe_open_browser()

    mock_open_browser.assert_called_once_with("http://my-app.example.com:8501")


def test_print_url_omits_agent_api_when_disabled(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """When server.enableAgentApi is False, startup output omits agent endpoints."""
    with (
        patch("streamlit.net_util.get_internal_ip", return_value="internal-ip"),
        patch_config_options(
            {
                "server.enableAgentApi": False,
                "server.headless": False,
                "server.port": 8501,
                "global.developmentMode": False,
            }
        ),
    ):
        bootstrap._print_url(False)

    out = capsys.readouterr().out
    assert "Local URL: http://localhost:8501" in out
    assert "Agent API:" not in out
    assert "MCP Server:" not in out
    assert "_stcore/agent/" not in out


@pytest.mark.parametrize(
    ("config_options", "manually_set", "expected_base"),
    [
        pytest.param(
            {"server.headless": False, "server.port": 8501},
            {"browser.serverAddress": False, "server.address": False},
            "http://localhost:8501",
            id="default-local",
        ),
        pytest.param(
            {"server.headless": True, "server.port": 8501},
            {"browser.serverAddress": False, "server.address": False},
            "http://localhost:8501",
            id="default-headless",
        ),
        pytest.param(
            {
                "server.headless": True,
                "server.address": "127.0.0.1",
                "server.port": 8766,
            },
            {"browser.serverAddress": False, "server.address": True},
            "http://127.0.0.1:8766",
            id="specific-address-headless",
        ),
        pytest.param(
            {
                "server.headless": False,
                "server.baseUrlPath": "myapp",
                "server.port": 9988,
                "server.sslCertFile": "/tmp/cert.pem",
                "server.sslKeyFile": "/tmp/key.pem",
            },
            {"browser.serverAddress": False, "server.address": False},
            "https://localhost:9988/myapp",
            id="base-url-path-and-ssl",
        ),
        pytest.param(
            {"browser.serverAddress": "app.example.com", "server.port": 8501},
            {"browser.serverAddress": True, "server.address": False},
            "http://app.example.com:8501",
            id="configured-browser-server-address",
        ),
    ],
)
def test_print_url_includes_agent_api_when_enabled(
    capsys: pytest.CaptureFixture[str],
    config_options: dict[str, Any],
    manually_set: dict[str, bool],
    expected_base: str,
) -> None:
    """When server.enableAgentApi is True, startup output prints OpenAPI and MCP URLs."""
    mock_is_manually_set = testutil.build_mock_config_is_manually_set(manually_set)

    with (
        patch("streamlit.net_util.get_internal_ip", return_value="internal-ip"),
        patch("streamlit.net_util.get_external_ip", return_value="external-ip"),
        patch.object(config, "is_manually_set", new=mock_is_manually_set),
        patch_config_options(
            {
                "server.enableAgentApi": True,
                "global.developmentMode": False,
                **config_options,
            }
        ),
    ):
        bootstrap._print_url(False)

    out = capsys.readouterr().out
    assert f"Agent API: {expected_base}/_stcore/agent/openapi.json" in out
    assert f"MCP Server: {expected_base}/_stcore/agent/mcp" in out
    # Agent endpoints print once for the primary URL, not for each Network or External URL.
    assert out.count("_stcore/agent/openapi.json") == 1
    assert out.count("_stcore/agent/mcp") == 1


@pytest.mark.parametrize(
    ("base_url_path", "expected_prefix"),
    [
        pytest.param("", "", id="no-base-path"),
        pytest.param("myapp", "/myapp", id="with-base-path"),
    ],
)
def test_print_url_uses_relative_agent_api_paths_for_unix_socket(
    capsys: pytest.CaptureFixture[str],
    base_url_path: str,
    expected_prefix: str,
) -> None:
    """Print root-relative agent API paths for a Unix socket without a configured browser address."""
    mock_is_manually_set = testutil.build_mock_config_is_manually_set(
        {"browser.serverAddress": False, "server.address": True}
    )

    with (
        patch.object(config, "is_manually_set", new=mock_is_manually_set),
        patch_config_options(
            {
                "server.enableAgentApi": True,
                "server.address": "unix://mysocket.sock",
                "server.baseUrlPath": base_url_path,
                "global.developmentMode": False,
            }
        ),
    ):
        bootstrap._print_url(False)

    out = capsys.readouterr().out
    assert "Unix Socket: unix://mysocket.sock" in out
    assert f"Agent API: {expected_prefix}/_stcore/agent/openapi.json" in out
    assert f"MCP Server: {expected_prefix}/_stcore/agent/mcp" in out
    assert "unix://mysocket.sock/_stcore/agent/" not in out


def test_print_url_omits_agent_api_when_welcome_message_hidden(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """logger.hideWelcomeMessage suppresses agent API lines along with the banner."""
    with patch_config_options(
        {
            "logger.hideWelcomeMessage": True,
            "server.enableAgentApi": True,
        }
    ):
        bootstrap._print_url(False)

    assert capsys.readouterr().out == ""
