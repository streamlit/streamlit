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

"""Unit tests for the Streamlit CLI."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from unittest.mock import MagicMock, patch

import pytest
import requests
import requests_mock
from click.testing import CliRunner
from parameterized import parameterized
from requests.adapters import HTTPAdapter, Retry
from testfixtures import tempdir

import streamlit.web.bootstrap
from streamlit import config
from streamlit.config_option import ConfigOption
from streamlit.runtime.credentials import Credentials
from streamlit.web import cli
from streamlit.web.cli import _convert_config_option_to_click_option
from tests import testutil

_SENSITIVE_CONFIG_OPTIONS = [
    key for key, opt in config._config_options_template.items() if opt.sensitive
]


class CliTest(unittest.TestCase):
    """Unit tests for the cli."""

    def setUp(self):
        # Credentials._singleton should be None here, but a mis-behaving
        # test may have left it intact.
        Credentials._singleton = None

        cli.name = "streamlit"
        self.runner = CliRunner()

        self.patches = [
            patch.object(config._on_config_parsed, "send"),
            # Make sure the calls to `streamlit run` in this file don't unset
            # the config options loaded in conftest.py.
            patch.object(streamlit.web.bootstrap, "load_config_options"),
        ]

        for p in self.patches:
            p.start()

    def tearDown(self):
        Credentials._singleton = None

        for p in self.patches:
            p.stop()

    def test_run_no_file_argument_but_default_exists(self):
        """streamlit run should succeed when run with no arguments and the default file exists."""
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.cli._main_run") as mock_main_run,
            patch("pathlib.Path.exists", return_value=True),
        ):
            result = self.runner.invoke(cli, ["run"])
        assert result.exit_code == 0

        mock_main_run.assert_called_once()
        positional_args = mock_main_run.call_args[0]
        assert positional_args[0] == "streamlit_app.py"

    def test_run_no_file_argument_and_default_doesnt_exist(self):
        """streamlit run should fail if run with no arguments and default file doesn't exist."""
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.cli._main_run"),
            patch("pathlib.Path.exists", return_value=False),
        ):
            result = self.runner.invoke(cli, ["run", "file_name.py"])
        assert result.exit_code != 0

    def test_run_existing_file_argument(self):
        """streamlit run succeeds if an existing file is passed."""
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.cli._main_run") as mock_main_run,
            patch("pathlib.Path.exists", return_value=True),
        ):
            result = self.runner.invoke(cli, ["run", "file_name.py"])
        assert result.exit_code == 0

        mock_main_run.assert_called_once()
        positional_args = mock_main_run.call_args[0]
        assert positional_args[0] == "file_name.py"

    def test_run_existing_path_argument(self):
        """streamlit run succeeds if an existing path is passed."""
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.cli._main_run") as mock_main_run,
            patch("pathlib.Path.exists", return_value=True),
            patch("pathlib.Path.is_dir", return_value=True),
        ):
            result = self.runner.invoke(cli, ["run", "foo/bar"])
        assert result.exit_code == 0

        mock_main_run.assert_called_once()
        positional_args = mock_main_run.call_args[0]
        assert positional_args[0] == "foo/bar/streamlit_app.py"

    def test_run_non_existing_file_argument(self):
        """streamlit run should fail if a non existing file is passed."""

        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.cli._main_run"),
            patch("pathlib.Path.exists", return_value=False),
        ):
            result = self.runner.invoke(cli, ["run", "file_name.py"])
        assert result.exit_code != 0
        assert "File does not exist" in result.output

    def test_run_not_allowed_file_extension(self):
        """streamlit run should fail if a not allowed file extension is passed."""

        result = self.runner.invoke(cli, ["run", "file_name.doc"])

        assert result.exit_code != 0
        assert "Streamlit requires raw Python (.py) files, not .doc." in result.output

    @tempdir()
    def test_run_valid_url(self, temp_dir):
        """streamlit run succeeds if an existing url is passed."""

        with (
            patch("streamlit.url_util.is_url", return_value=True),
            patch("streamlit.web.cli._main_run"),
            requests_mock.mock() as m,
        ):
            file_content = b"content"
            m.get("http://url/app.py", content=file_content)
            with patch("streamlit.temporary_directory.TemporaryDirectory") as mock_tmp:
                mock_tmp.return_value.__enter__.return_value = temp_dir.path
                result = self.runner.invoke(cli, ["run", "http://url/app.py"])
                with open(os.path.join(temp_dir.path, "app.py"), "rb") as f:
                    assert file_content == f.read()

        assert result.exit_code == 0

    @tempdir()
    def test_run_non_existing_url(self, temp_dir):
        """streamlit run should fail if a non existing but valid
        url is passed.
        """

        with (
            patch("streamlit.url_util.is_url", return_value=True),
            patch("streamlit.web.cli._main_run"),
            requests_mock.mock() as m,
        ):
            m.get("http://url/app.py", exc=requests.exceptions.RequestException)
            with patch("streamlit.temporary_directory.TemporaryDirectory") as mock_tmp:
                mock_tmp.return_value.__enter__.return_value = temp_dir.path
                result = self.runner.invoke(cli, ["run", "http://url/app.py"])

        assert result.exit_code != 0
        assert "Unable to fetch" in result.output

    def test_run_arguments(self):
        """The correct command line should be passed downstream."""
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("pathlib.Path.exists", return_value=True),
            patch("streamlit.web.cli._main_run") as mock_main_run,
        ):
            result = self.runner.invoke(
                cli,
                [
                    "run",
                    "some script.py",
                    "argument with space",
                    "argument with another space",
                ],
            )
        mock_main_run.assert_called_once()
        positional_args = mock_main_run.call_args[0]
        assert positional_args[0] == "some script.py"
        assert positional_args[1] == (
            "argument with space",
            "argument with another space",
        )
        assert result.exit_code == 0

    def test_run_command_with_flag_config_options(self):
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.bootstrap.run"),
            patch("pathlib.Path.exists", return_value=True),
            patch("streamlit.web.cli.check_credentials"),
        ):
            result = self.runner.invoke(
                cli, ["run", "file_name.py", "--server.port=8502"]
            )

        streamlit.web.bootstrap.load_config_options.assert_called_once()
        _args, kwargs = streamlit.web.bootstrap.load_config_options.call_args
        assert kwargs["flag_options"]["server_port"] == 8502
        assert result.exit_code == 0

    def test_run_command_with_multiple_secrets_path_single_value(self):
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.bootstrap.run"),
            patch("pathlib.Path.exists", return_value=True),
            patch("streamlit.web.cli.check_credentials"),
        ):
            result = self.runner.invoke(
                cli, ["run", "file_name.py", "--secrets.files=secrets1.toml"]
            )

        streamlit.web.bootstrap.load_config_options.assert_called_once()
        _args, kwargs = streamlit.web.bootstrap.load_config_options.call_args
        assert kwargs["flag_options"]["secrets_files"] == ("secrets1.toml",)
        assert result.exit_code == 0

    def test_run_command_with_multiple_secrets_path_multiple_value(self):
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.bootstrap.run"),
            patch("pathlib.Path.exists", return_value=True),
            patch("streamlit.web.cli.check_credentials"),
        ):
            result = self.runner.invoke(
                cli,
                [
                    "run",
                    "file_name.py",
                    "--secrets.files=secrets1.toml",
                    "--secrets.files=secrets2.toml",
                ],
            )

        streamlit.web.bootstrap.load_config_options.assert_called_once()
        _args, kwargs = streamlit.web.bootstrap.load_config_options.call_args
        assert kwargs["flag_options"]["secrets_files"] == (
            "secrets1.toml",
            "secrets2.toml",
        )
        assert result.exit_code == 0

    def test_sensitive_config_options_are_registered(self) -> None:
        """Fail if parameterization of sensitive CLI flags would expand to no cases."""
        assert _SENSITIVE_CONFIG_OPTIONS

    @parameterized.expand([(key,) for key in _SENSITIVE_CONFIG_OPTIONS])
    def test_run_command_with_sensitive_option_as_flag(
        self, sensitive_option: str
    ) -> None:
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.cli._main_run"),
            patch("pathlib.Path.exists", return_value=True),
        ):
            result = self.runner.invoke(
                cli, ["run", "file_name.py", f"--{sensitive_option}=TESTSECRET"]
            )

        assert "option using the CLI flag is not allowed" in result.output
        assert result.exit_code == 1

    def test_get_command_line(self):
        """Test that _get_command_line_as_string correctly concatenates values
        from click.
        """
        mock_context = MagicMock()
        mock_context.parent.command_path = "streamlit"
        with patch("click.get_current_context", return_value=mock_context):
            with patch.object(sys, "argv", ["", "os_arg1", "os_arg2"]):
                result = cli._get_command_line_as_string()
                assert result == "streamlit os_arg1 os_arg2"

    def test_get_command_line_without_parent_context(self):
        """Test that _get_command_line_as_string correctly returns None when
        there is no context parent
        """
        mock_context = MagicMock()
        mock_context.parent = None
        with patch("click.get_current_context", return_value=mock_context):
            result = cli._get_command_line_as_string()
            assert result is None

    def test_convert_config_option_to_click_option(self):
        """Test that configurator_options adds dynamic commands based on a
        config lists.
        """
        config_option = ConfigOption(
            "server.customKey",
            description="Custom description.\n\nLine one.",
            deprecated=False,
            type_=int,
        )

        result = _convert_config_option_to_click_option(config_option)

        assert result["option"] == "--server.customKey"
        assert result["param"] == "server_customKey"
        assert result["type"] == config_option.type
        assert result["description"] == config_option.description
        assert result["envvar"] == "STREAMLIT_SERVER_CUSTOM_KEY"

    def test_convert_depecated_config_option_to_click_option(self):
        """Test that configurator_options adds extra deprecation information
        to config option's description
        """
        config_option = ConfigOption(
            "deprecated.customKey",
            description="Custom description.\n\nLine one.",
            deprecated=True,
            deprecation_text="Foo",
            expiration_date="Bar",
            type_=int,
        )

        result = _convert_config_option_to_click_option(config_option)

        assert result["description"] == "Custom description.\n\nLine one.\n Foo - Bar"

    def test_credentials_headless_no_config(self):
        """If headless mode and no config is present,
        activation should be None."""
        with testutil.patch_config_options({"server.headless": True}):
            with (
                patch("streamlit.url_util.is_url", return_value=False),
                patch("streamlit.web.bootstrap.run"),
                patch("pathlib.Path.exists", return_value=True),
                patch(
                    "streamlit.runtime.credentials._check_credential_file_exists",
                    return_value=False,
                ),
            ):
                result = self.runner.invoke(cli, ["run", "some script.py"])
            from streamlit.runtime.credentials import Credentials

            credentials = Credentials.get_current()
            assert credentials.activation is None
            assert result.exit_code == 0

    @parameterized.expand([(True,), (False,)])
    def test_credentials_headless_with_config(self, headless_mode):
        """If headless, but a config file is present, activation should be
        defined.
        So we call `_check_activated`.
        """
        with testutil.patch_config_options({"server.headless": headless_mode}):
            with (
                patch("streamlit.url_util.is_url", return_value=False),
                patch("streamlit.web.bootstrap.run"),
                patch("pathlib.Path.exists", return_value=True),
                mock.patch(
                    "streamlit.runtime.credentials.Credentials._check_activated"
                ) as mock_check,
                patch(
                    "streamlit.runtime.credentials._check_credential_file_exists",
                    return_value=True,
                ),
            ):
                result = self.runner.invoke(cli, ["run", "some script.py"])
            assert mock_check.called
            assert result.exit_code == 0

    @parameterized.expand([(True,), (False,)])
    def test_headless_telemetry_message(self, headless_mode):
        """If headless mode, show a message about usage metrics gathering."""

        with testutil.patch_config_options({"server.headless": headless_mode}):
            with (
                patch("streamlit.url_util.is_url", return_value=False),
                patch("pathlib.Path.exists", return_value=True),
                patch("streamlit.config.is_manually_set", return_value=False),
                patch(
                    "streamlit.runtime.credentials._check_credential_file_exists",
                    return_value=False,
                ),
                patch("streamlit.web.bootstrap.run"),
            ):
                result = self.runner.invoke(cli, ["run", "file_name.py"])

            assert ("Collecting usage statistics" in result.output) == headless_mode, (
                f"Telemetry message mode is {headless_mode} "
                f"yet output is: {result.output}"
            )

    @parameterized.expand([(False, False), (False, True), (True, False), (True, True)])
    def test_prompt_welcome_message(self, prompt_mode, headless_mode):
        """If prompt is true, show a welcome prompt, unless headless."""

        with testutil.patch_config_options(
            {"server.showEmailPrompt": prompt_mode, "server.headless": headless_mode}
        ):
            with (
                patch("streamlit.url_util.is_url", return_value=False),
                patch("pathlib.Path.exists", return_value=True),
                patch("streamlit.config.is_manually_set", return_value=False),
                patch(
                    "streamlit.runtime.credentials._check_credential_file_exists",
                    return_value=False,
                ),
                patch("streamlit.web.bootstrap.run"),
            ):
                result = self.runner.invoke(cli, ["run", "file_name.py"])

            assert (prompt_mode and not headless_mode) == (
                "like to receive helpful onboarding emails, news, offers, promotions,"
                in result.output
            ), (
                f"Welcome message mode is {prompt_mode} "
                f"and headless mode is {headless_mode} "
                f"yet output is: {result.output}"
            )

    def test_streamlit_folder_not_created_when_show_email_prompt_false(self):
        """Test that ~/.streamlit directory is not created when server.showEmailPrompt=False."""
        with testutil.patch_config_options(
            {"server.showEmailPrompt": False, "server.headless": False}
        ):
            with (
                patch("streamlit.url_util.is_url", return_value=False),
                patch("pathlib.Path.exists", return_value=True),
                patch("streamlit.config.is_manually_set", return_value=False),
                patch(
                    "streamlit.runtime.credentials._check_credential_file_exists",
                    return_value=False,
                ),
                patch("streamlit.runtime.credentials.os.makedirs") as mock_makedirs,
                patch("streamlit.web.bootstrap.run"),
            ):
                result = self.runner.invoke(cli, ["run", "file_name.py"])

            # Assert that makedirs was never called to create ~/.streamlit directory
            mock_makedirs.assert_not_called()
            assert result.exit_code == 0

    def test_streamlit_folder_created_when_show_email_prompt_true(self):
        """Test that ~/.streamlit directory is created when server.showEmailPrompt=True."""
        with testutil.patch_config_options(
            {"server.showEmailPrompt": True, "server.headless": False}
        ):
            with (
                patch("streamlit.url_util.is_url", return_value=False),
                patch("pathlib.Path.exists", return_value=True),
                patch("streamlit.config.is_manually_set", return_value=False),
                patch(
                    "streamlit.runtime.credentials._check_credential_file_exists",
                    return_value=False,
                ),
                patch("streamlit.runtime.credentials.os.makedirs") as mock_makedirs,
                patch("streamlit.web.bootstrap.run"),
                patch("click.prompt", return_value="test@example.com") as mock_prompt,
                patch(
                    "streamlit.runtime.credentials.open", mock.mock_open(), create=True
                ),
                patch("streamlit.runtime.credentials._send_email"),
            ):
                result = self.runner.invoke(cli, ["run", "file_name.py"])

            # Assert that makedirs was called to create ~/.streamlit directory
            mock_makedirs.assert_called_once()
            # Assert that the email prompt was shown
            mock_prompt.assert_called_once()
            assert result.exit_code == 0

    def test_help_command(self):
        """Tests the help command redirects to using the --help flag"""
        with patch.object(sys, "argv", ["streamlit", "help"]) as args:
            self.runner.invoke(cli, ["help"])
            assert args[1] == "--help"

    def test_version_command(self):
        """Tests the version command redirects to using the --version flag"""
        with patch.object(sys, "argv", ["streamlit", "version"]) as args:
            self.runner.invoke(cli, ["version"])
            assert args[1] == "--version"

    def test_docs_command(self):
        """Tests the docs command without an argument opens the browser"""
        with patch("streamlit.cli_util.open_browser") as mock_open_browser:
            self.runner.invoke(cli, ["docs"])
            mock_open_browser.assert_called_once_with("https://docs.streamlit.io")

    @parameterized.expand(
        [
            ("st.number_input",),
            ("number_input",),
            ("streamlit.number_input",),
        ]
    )
    def test_docs_command_lookup_notations(self, command: str):
        """Tests the docs command looks up a command across all notations."""
        with patch("streamlit.cli_util.open_browser") as mock_open_browser:
            result = self.runner.invoke(cli, ["docs", command])

        assert result.exit_code == 0
        # The signature header is normalized to the ``st.`` prefix.
        assert "st.number_input(" in result.output
        # The docstring is included.
        assert "Display a numeric input widget." in result.output
        # Looking up a command should never open the browser.
        mock_open_browser.assert_not_called()

    def test_docs_command_namespace_member(self):
        """Tests the docs command resolves nested namespace members."""
        result = self.runner.invoke(cli, ["docs", "st.column_config.NumberColumn"])

        assert result.exit_code == 0
        assert "st.column_config.NumberColumn(" in result.output
        assert "Configure a number column" in result.output

    def test_docs_command_dynamic_container_member(self):
        """Tests the docs command resolves public members exposed dynamically."""
        result = self.runner.invoke(cli, ["docs", "st.bottom.button"])

        assert result.exit_code == 0
        assert "st.bottom.button(" in result.output
        assert "Display a button widget." in result.output

    def test_docs_command_property_member_does_not_evaluate_property(self):
        """Tests the docs command resolves property docs without calling the property."""
        with patch("streamlit.runtime.context.get_script_run_ctx") as mock_get_ctx:
            result = self.runner.invoke(cli, ["docs", "st.context.headers"])

        assert result.exit_code == 0
        assert result.output.startswith("st.context.headers")
        assert "A read-only, dict-like object containing headers" in result.output
        assert "A Mapping is a generic container" not in result.output
        mock_get_ctx.assert_not_called()

    def test_docs_command_rejects_nested_lookup_through_property(self) -> None:
        """A property can only be the final lookup segment."""
        result = self.runner.invoke(cli, ["docs", "st.context.headers.foo"])
        assert result.exit_code != 0
        assert "No public Streamlit command found" in result.output

    def test_test_prog_name_command_succeeds(self) -> None:
        """The hidden ``test prog_name`` command succeeds under ``streamlit test``."""
        result = self.runner.invoke(cli, ["test", "prog_name"])
        assert result.exit_code == 0

    def test_docs_command_namespace(self):
        """Tests the docs command returns the docstring of a namespace."""
        result = self.runner.invoke(cli, ["docs", "st.column_config"])

        assert result.exit_code == 0
        assert result.output.startswith("st.column_config")
        assert "Column types that can be configured" in result.output

    def test_docs_command_unknown_command(self):
        """Tests the docs command errors out for unknown commands."""
        result = self.runner.invoke(cli, ["docs", "not_a_real_command"])

        assert result.exit_code != 0
        assert "No public Streamlit command found" in result.output

    @parameterized.expand([("",), ("   ",), ("st.",)])
    def test_docs_command_empty_argument(self, command: str):
        """Tests the docs command errors out for empty/prefix-only arguments."""
        with patch("streamlit.cli_util.open_browser") as mock_open_browser:
            result = self.runner.invoke(cli, ["docs", command])

        assert result.exit_code != 0
        assert "No public Streamlit command found" in result.output
        mock_open_browser.assert_not_called()

    def test_docs_command_nested_lookup_does_not_crash(self):
        """Tests that traversing into objects with custom __getattr__ fails gracefully."""
        # st.secrets.<key> raises a non-AttributeError; it should yield the
        # friendly error instead of an uncaught traceback.
        result = self.runner.invoke(cli, ["docs", "st.secrets.does_not_exist"])

        assert result.exit_code != 0
        assert "No public Streamlit command found" in result.output

    def test_docs_command_rejects_private_attribute(self):
        """Tests the docs command does not expose private attributes."""
        result = self.runner.invoke(cli, ["docs", "st._main"])

        assert result.exit_code != 0
        assert "No public Streamlit command found" in result.output

    def test_docs_command_rejects_synthesized_placeholder(self):
        """Tests that unknown members on DeltaGenerator do not resolve falsely.

        ``DeltaGenerator.__getattr__`` synthesizes a placeholder callable for
        unknown names, so ``st.sidebar.not_a_real_command`` must error instead
        of printing a generic ``(*args, **kwargs)`` signature.
        """
        result = self.runner.invoke(cli, ["docs", "st.sidebar.not_a_real_command"])

        assert result.exit_code != 0
        assert "No public Streamlit command found" in result.output

    def test_hello_command(self):
        """Tests the hello command runs the hello script in streamlit"""
        from streamlit.hello import streamlit_app

        with patch("streamlit.web.cli._main_run") as mock_main_run:
            self.runner.invoke(cli, ["hello"])

            mock_main_run.assert_called_once()
            positional_args = mock_main_run.call_args[0]
            assert positional_args[0] == streamlit_app.__file__

    @patch("streamlit.logger.get_logger")
    def test_hello_command_with_logs(self, get_logger):
        """Tests setting log level using --log_level prints a warning."""

        with patch("streamlit.web.cli._main_run"):
            self.runner.invoke(cli, ["--log_level", "error", "hello"])

            mock_logger = get_logger()
            mock_logger.warning.assert_called_once()

    def test_hello_command_with_flag_config_options(self):
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.bootstrap.run"),
            patch("pathlib.Path.exists", return_value=True),
            patch("streamlit.web.cli.check_credentials"),
        ):
            result = self.runner.invoke(cli, ["hello", "--server.port=8502"])

        streamlit.web.bootstrap.load_config_options.assert_called_once()
        _args, kwargs = streamlit.web.bootstrap.load_config_options.call_args
        assert kwargs["flag_options"]["server_port"] == 8502
        assert result.exit_code == 0

    def test_config_show_command(self):
        """Tests the config show command calls the corresponding method in
        config
        """
        with patch("streamlit.config.show_config") as mock_config:
            self.runner.invoke(cli, ["config", "show"])
            mock_config.assert_called()

    def test_config_show_command_with_flag_config_options(self):
        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("streamlit.web.cli._main_run"),
            patch("pathlib.Path.exists", return_value=True),
        ):
            result = self.runner.invoke(cli, ["config", "show", "--server.port=8502"])

        streamlit.web.bootstrap.load_config_options.assert_called_once()
        _args, kwargs = streamlit.web.bootstrap.load_config_options.call_args
        assert kwargs["flag_options"]["server_port"] == 8502
        assert result.exit_code == 0

    @patch(
        "streamlit.runtime.caching.storage.local_disk_cache_storage.LocalDiskCacheStorageManager.clear_all"
    )
    @patch("streamlit.runtime.caching.cache_resource.clear")
    def test_cache_clear_all_caches(self, clear_resource_caches, clear_data_caches):
        """cli.clear_cache should clear st.cache_data and st.cache_resource"""
        self.runner.invoke(cli, ["cache", "clear"])
        clear_resource_caches.assert_called_once()
        clear_data_caches.assert_called_once()

    def test_activate_command(self):
        """Tests activating a credential"""
        mock_credential = MagicMock()
        with mock.patch(
            "streamlit.runtime.credentials.Credentials.get_current",
            return_value=mock_credential,
        ):
            self.runner.invoke(cli, ["activate"])
            mock_credential.activate.assert_called()

    def test_activate_without_command(self):
        """Tests that it doesn't activate the credential when not specified"""
        mock_credential = MagicMock()
        with mock.patch(
            "streamlit.runtime.credentials.Credentials.get_current",
            return_value=mock_credential,
        ):
            self.runner.invoke(cli)
            mock_credential.activate.assert_not_called()

    def test_reset_command(self):
        """Tests resetting a credential"""
        mock_credential = MagicMock()
        with mock.patch(
            "streamlit.runtime.credentials.Credentials.get_current",
            return_value=mock_credential,
        ):
            self.runner.invoke(cli, ["activate", "reset"])
            mock_credential.reset.assert_called()

    def test_init_command(self):
        """Test creating a new project in current directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            orig_dir = os.getcwd()
            os.chdir(tmpdir)
            try:
                result = self.runner.invoke(cli, ["init"], input="n\n")

                # Check command output
                assert result.exit_code == 0

                # Check created files
                assert Path(tmpdir, "requirements.txt").exists()
                assert Path(tmpdir, "streamlit_app.py").exists()

                # Check file contents
                assert "streamlit" in Path(tmpdir, "requirements.txt").read_text(
                    encoding="utf-8"
                )
                assert "import streamlit as st" in Path(
                    tmpdir, "streamlit_app.py"
                ).read_text(encoding="utf-8")
            finally:
                os.chdir(orig_dir)

    def test_init_command_with_directory(self):
        """Test creating a new project in specified directory."""
        with tempfile.TemporaryDirectory() as tmpdir:
            orig_dir = os.getcwd()
            os.chdir(tmpdir)
            try:
                result = self.runner.invoke(cli, ["init", "new-project"], input="n\n")

                # Check command output
                assert result.exit_code == 0

                # Check created files
                project_dir = Path(tmpdir) / "new-project"
                assert (project_dir / "requirements.txt").exists()
                assert (project_dir / "streamlit_app.py").exists()
            finally:
                os.chdir(orig_dir)

    def test_run_detects_st_app_and_calls_asgi_bootstrap(self):
        """Test that _main_run detects st.App and calls run_asgi_app."""
        from streamlit.web.server.app_discovery import AppDiscoveryResult

        mock_discovery_result = AppDiscoveryResult(
            is_asgi_app=True,
            app_name="app",
            import_string="mymodule:app",
        )

        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("pathlib.Path.exists", return_value=True),
            patch("streamlit.web.cli.check_credentials"),
            patch(
                "streamlit.web.server.app_discovery.discover_asgi_app",
                return_value=mock_discovery_result,
            ),
            patch("streamlit.web.bootstrap.run_asgi_app") as mock_run_asgi,
            patch("streamlit.web.bootstrap.run") as mock_run,
        ):
            result = self.runner.invoke(cli, ["run", "mymodule.py"])

        # Should call run_asgi_app, not run
        mock_run_asgi.assert_called_once()
        mock_run.assert_not_called()
        assert result.exit_code == 0

    def test_run_uses_regular_bootstrap_for_non_st_app(self):
        """Test that _main_run uses regular bootstrap for non-st.App scripts."""
        from streamlit.web.server.app_discovery import AppDiscoveryResult

        mock_discovery_result = AppDiscoveryResult(
            is_asgi_app=False,
            app_name=None,
            import_string=None,
        )

        with (
            patch("streamlit.url_util.is_url", return_value=False),
            patch("pathlib.Path.exists", return_value=True),
            patch("streamlit.web.cli.check_credentials"),
            patch(
                "streamlit.web.server.app_discovery.discover_asgi_app",
                return_value=mock_discovery_result,
            ),
            patch("streamlit.web.bootstrap.run_asgi_app") as mock_run_asgi,
            patch("streamlit.web.bootstrap.run") as mock_run,
        ):
            result = self.runner.invoke(cli, ["run", "regular_script.py"])

        # Should call run, not run_asgi_app
        mock_run.assert_called_once()
        mock_run_asgi.assert_not_called()
        assert result.exit_code == 0


def test_run_no_extension_raises_helpful_message() -> None:
    """``streamlit run`` errors when the file argument has no extension at all."""
    result = CliRunner().invoke(cli.main, ["run", "no_extension"])

    assert result.exit_code != 0
    assert "no extension" in result.output


def test_convert_deprecated_config_option_with_no_description() -> None:
    """A deprecated config option without a description starts from an empty string."""
    config_option = ConfigOption(
        "deprecated.noDescriptionKey",
        description=None,
        deprecated=True,
        deprecation_text="Foo",
        expiration_date="Bar",
        type_=int,
    )

    result = _convert_config_option_to_click_option(config_option)

    assert result["description"] == "\n Foo - Bar"


def test_get_command_line_raises_for_streamlit_cli_invocation() -> None:
    """Calling Streamlit via ``python -m streamlit.cli`` is unsupported and raises."""
    mock_context = MagicMock()
    mock_context.parent.command_path = "python -m streamlit.cli run"
    with (
        patch("click.get_current_context", return_value=mock_context),
        pytest.raises(RuntimeError, match=r"streamlit\.cli"),
    ):
        cli._get_command_line_as_string()


def test_main_run_handles_none_flag_options() -> None:
    """``_main_run`` accepts ``flag_options=None`` and forwards empty ``args``/``flag_options`` to ``bootstrap.run``."""
    from streamlit.web.server.app_discovery import AppDiscoveryResult

    discovery = AppDiscoveryResult(is_asgi_app=False, app_name=None, import_string=None)

    with (
        patch("streamlit.web.bootstrap.load_config_options"),
        patch("streamlit.web.cli.check_credentials"),
        patch(
            "streamlit.web.server.app_discovery.discover_asgi_app",
            return_value=discovery,
        ),
        patch("streamlit.web.bootstrap.run") as mock_run,
        patch("streamlit.web.cli._get_command_line_as_string", return_value=None),
    ):
        cli._main_run("script.py", args=None, flag_options=None)

    # bootstrap.run is called as run(main_script_path, is_hello, args, flag_options).
    mock_run.assert_called_once()
    _, _, args_, flag_opts = mock_run.call_args.args
    assert args_ == []
    assert flag_opts == {}


@pytest.mark.parametrize(
    "static_error",
    [RuntimeError("boom"), AttributeError("missing")],
    ids=["getattr_static_error", "getattr_static_attribute_error"],
)
def test_resolve_streamlit_command_returns_none_when_attribute_lookup_fails(
    static_error: Exception,
) -> None:
    """Failed static or dynamic attribute lookups resolve to an unknown command."""
    with (
        patch("inspect.getattr_static", side_effect=static_error),
        patch("builtins.getattr", side_effect=RuntimeError("boom")),
    ):
        assert cli._resolve_streamlit_command("button") is None


def test_resolve_streamlit_command_returns_none_on_getattr_error() -> None:
    """Unexpected getattr failures after a static lookup are treated as unknown."""
    real_getattr = getattr

    def _boom_getattr(obj: object, name: str, *args: object) -> object:
        if name == "button":
            raise RuntimeError("boom")
        return real_getattr(obj, name, *args)

    with patch("builtins.getattr", side_effect=_boom_getattr):
        assert cli._resolve_streamlit_command("button") is None


def test_resolve_streamlit_command_returns_none_when_dynamic_getattr_fails() -> None:
    """Dynamic ``__getattr__`` failures for listed attributes resolve to ``None``."""

    class _BrokenDynamicNamespace:
        def __dir__(self) -> list[str]:
            return ["broken"]

        def __getattr__(self, name: str) -> object:
            raise RuntimeError(f"cannot resolve {name}")

    with patch.object(streamlit, "broken_ns", _BrokenDynamicNamespace(), create=True):
        assert cli._resolve_streamlit_command("st.broken_ns.broken") is None


def test_format_command_docs_omits_blank_docstring() -> None:
    """Objects without a docstring render as a header only."""

    def _undocumented() -> None:
        pass

    formatted = cli._format_command_docs("st.undocumented", _undocumented)
    assert formatted.startswith("st.undocumented")
    assert "\n\n" not in formatted


def test_init_command_runs_app_when_user_confirms(tmp_path: Path) -> None:
    """``streamlit init`` invokes ``_main_run`` when the user confirms 'Run the app now?'."""
    runner = CliRunner()
    with patch("streamlit.web.cli._main_run") as mock_main_run:
        result = runner.invoke(cli.main, ["init", str(tmp_path)], input="y\n")

    assert result.exit_code == 0
    mock_main_run.assert_called_once()
    assert "streamlit_app.py" in mock_main_run.call_args.args[0]


def test_init_command_raises_click_exception_on_oserror(tmp_path: Path) -> None:
    """``streamlit init <dir>`` surfaces ``OSError`` as a Click exception."""
    runner = CliRunner()
    with patch("pathlib.Path.mkdir", side_effect=OSError("disk full")):
        result = runner.invoke(cli.main, ["init", str(tmp_path / "some-dir")])

    assert result.exit_code != 0
    assert "Failed to create directory" in result.output


class HTTPServerIntegrationTest(unittest.TestCase):
    def tearDown(self) -> None:
        from streamlit.watcher.event_based_path_watcher import EventBasedPathWatcher

        EventBasedPathWatcher.close_all()

    def get_http_session(self) -> requests.Session:
        http_session = requests.Session()
        http_session.mount(
            "https://", HTTPAdapter(max_retries=Retry(total=10, backoff_factor=0.2))
        )
        http_session.mount("http://", HTTPAdapter(max_retries=None))
        return http_session

    @unittest.skipIf(
        "win32" in sys.platform, "openssl not present on windows by default"
    )
    def test_ssl(self):
        with contextlib.ExitStack() as exit_stack:
            tmp_home = exit_stack.enter_context(tempfile.TemporaryDirectory())
            (Path(tmp_home) / ".streamlit").mkdir()
            (Path(tmp_home) / ".streamlit" / "credentials.toml").write_text(
                '[general]\nemail = ""', encoding="utf-8"
            )
            cert_file = Path(tmp_home) / "cert.cert"
            key_file = Path(tmp_home) / "key.key"
            pem_file = Path(tmp_home) / "public.pem"

            subprocess.check_call(
                [
                    "openssl",
                    "req",
                    "-x509",
                    "-newkey",
                    "rsa:4096",
                    "-keyout",
                    str(key_file),
                    "-out",
                    str(cert_file),
                    "-sha256",
                    "-days",
                    "365",
                    "-nodes",
                    "-subj",
                    "/CN=localhost",
                    # sublectAltName is required by modern browsers
                    # See: https://github.com/urllib3/urllib3/issues/497
                    "-addext",
                    "subjectAltName = DNS:localhost",
                ]
            )
            subprocess.check_call(
                [
                    "openssl",
                    "x509",
                    "-inform",
                    "PEM",
                    "-in",
                    str(cert_file),
                    "-out",
                    str(pem_file),
                ]
            )
            https_session = exit_stack.enter_context(self.get_http_session())
            proc = exit_stack.enter_context(
                subprocess.Popen(
                    [
                        sys.executable,
                        "-m",
                        "streamlit",
                        "hello",
                        "--global.developmentMode=False",
                        "--server.sslCertFile",
                        str(cert_file),
                        "--server.sslKeyFile",
                        str(key_file),
                        "--server.headless",
                        "true",
                        "--server.port=8510",
                    ],
                    env={**os.environ, "HOME": tmp_home},
                )
            )
            try:
                response = https_session.get(
                    "https://localhost:8510/_stcore/health",
                    verify=str(pem_file),
                )
                response.raise_for_status()
                assert response.text == "ok"
                # HTTP traffic is restricted
                with pytest.raises(requests.exceptions.ConnectionError):
                    response = https_session.get("http://localhost:8510/_stcore/health")
                    response.raise_for_status()
            finally:
                proc.kill()


class CloudDeployTest(unittest.TestCase):
    """Tests for the cloud deploy command."""

    def setUp(self):
        self.runner = CliRunner()

    def test_cloud_deploy_with_git_repo_and_streamlit_app(self):
        """Test cloud deploy opens browser with prefilled git info when streamlit_app.py exists."""
        with patch("streamlit.cli_util.open_browser") as mock_open_browser:
            with patch(
                "streamlit.git_util.GitRepo.get_repo_info",
                return_value=("owner/repo", "main", "streamlit_app.py"),
            ):
                with patch("pathlib.Path.is_dir", return_value=True):
                    with patch("pathlib.Path.exists", return_value=True):
                        result = self.runner.invoke(cli, ["cloud", "deploy"])

        assert result.exit_code == 0
        mock_open_browser.assert_called_once()
        url = mock_open_browser.call_args[0][0]
        assert "https://share.streamlit.io/deploy" in url
        assert "repository=owner%2Frepo" in url
        assert "branch=main" in url
        assert "mainModule=streamlit_app.py" in url

    def test_cloud_deploy_without_git_repo(self):
        """Test cloud deploy shows error when not in a GitHub repo."""
        with patch("streamlit.cli_util.open_browser") as mock_open_browser:
            with patch("streamlit.git_util.GitRepo.get_repo_info", return_value=None):
                with patch("pathlib.Path.is_dir", return_value=False):
                    with patch("pathlib.Path.exists", return_value=True):
                        result = self.runner.invoke(cli, ["cloud", "deploy"])

        assert result.exit_code != 0
        mock_open_browser.assert_not_called()
        assert (
            "Deploying to Community Cloud requires the code to be pushed to GitHub"
            in result.output
        )

    def test_cloud_deploy_directory_without_streamlit_app(self):
        """Test cloud deploy omits mainModule when no streamlit_app.py exists in directory."""
        with patch("streamlit.cli_util.open_browser") as mock_open_browser:
            with patch(
                "streamlit.git_util.GitRepo.get_repo_info",
                return_value=("owner/repo", "main", "."),
            ):
                with patch("pathlib.Path.is_dir", return_value=True):
                    with patch("pathlib.Path.exists", return_value=False):
                        result = self.runner.invoke(cli, ["cloud", "deploy"])

        assert result.exit_code == 0
        mock_open_browser.assert_called_once()
        url = mock_open_browser.call_args[0][0]
        assert "https://share.streamlit.io/deploy" in url
        assert "repository=owner%2Frepo" in url
        assert "branch=main" in url
        # mainModule should NOT be in the URL
        assert "mainModule" not in url
        assert "not specified - please select on Cloud page" in result.output

    def test_cloud_deploy_with_target_path(self):
        """Test cloud deploy with an explicit target file path."""
        with patch("streamlit.cli_util.open_browser") as mock_open_browser:
            with patch(
                "streamlit.git_util.GitRepo.get_repo_info",
                return_value=("owner/repo", "develop", "app/main.py"),
            ):
                with patch("pathlib.Path.is_dir", return_value=False):
                    with patch("pathlib.Path.exists", return_value=True):
                        result = self.runner.invoke(
                            cli, ["cloud", "deploy", "app/main.py"]
                        )

        assert result.exit_code == 0
        mock_open_browser.assert_called_once()
        url = mock_open_browser.call_args[0][0]
        assert "https://share.streamlit.io/deploy" in url
        assert "mainModule=app%2Fmain.py" in url

    def test_cloud_deploy_nonexistent_file_shows_error(self):
        """Test cloud deploy shows error when specified file doesn't exist."""
        with patch("streamlit.cli_util.open_browser") as mock_open_browser:
            with patch("pathlib.Path.is_dir", return_value=False):
                with patch("pathlib.Path.exists", return_value=False):
                    result = self.runner.invoke(
                        cli, ["cloud", "deploy", "nonexistent.py"]
                    )

        assert result.exit_code != 0
        assert "File does not exist: nonexistent.py" in result.output
        assert "streamlit cloud deploy <your_script.py>" in result.output
        mock_open_browser.assert_not_called()

    def test_cloud_deploy_output_messages(self):
        """Test cloud deploy outputs the correct information."""
        with patch("streamlit.cli_util.open_browser"):
            with patch(
                "streamlit.git_util.GitRepo.get_repo_info",
                return_value=("myorg/myrepo", "feature-branch", "src/app.py"),
            ):
                with patch("pathlib.Path.is_dir", return_value=False):
                    with patch("pathlib.Path.exists", return_value=True):
                        result = self.runner.invoke(
                            cli, ["cloud", "deploy", "src/app.py"]
                        )

        assert "Opening Streamlit Community Cloud deploy page" in result.output
        assert "Repository: myorg/myrepo" in result.output
        assert "Branch: feature-branch" in result.output
        assert "Main script: src/app.py" in result.output

    def test_cloud_deploy_removes_git_suffix(self):
        """Test cloud deploy removes .git suffix from repository name."""
        with patch("streamlit.cli_util.open_browser") as mock_open_browser:
            with patch(
                "streamlit.git_util.GitRepo.get_repo_info",
                return_value=("owner/repo.git", "main", "app.py"),
            ):
                with patch("pathlib.Path.is_dir", return_value=False):
                    with patch("pathlib.Path.exists", return_value=True):
                        result = self.runner.invoke(cli, ["cloud", "deploy", "app.py"])

        assert result.exit_code == 0
        url = mock_open_browser.call_args[0][0]
        # Should have owner/repo without .git suffix
        assert "repository=owner%2Frepo" in url
        assert ".git" not in url
