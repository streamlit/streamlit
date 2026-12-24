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

import importlib
import os
import pathlib
import sys
import threading
import types
import unittest
from contextlib import contextmanager
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, PropertyMock, call, patch

import pytest

import streamlit as st
from streamlit.connections import (
    SnowflakeCallersRightsConnection,
    SnowflakeConnection,
    snowflake_connection,
)
from streamlit.connections import retry_util as snowflake_retry_util
from streamlit.connections.snowflake_connection import SNOWPARK_USER_TOKEN_HEADER_NAME
from streamlit.errors import StreamlitAPIException
from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx
from streamlit.runtime.secrets import AttrDict
from tests.testutil import (
    create_mock_script_run_ctx,
    retry_without_sleep,
    script_run_ctx_and_cleared_cache,
)

if TYPE_CHECKING:
    from collections.abc import Callable, Generator, Iterator
    from pathlib import Path


class SomeError(Exception):
    def __init__(self, message, **kwargs):
        self.__dict__.update(kwargs)
        super().__init__(self, message)


def _snowflake_connector_modules() -> dict[str, types.ModuleType]:
    snowflake_mod = types.ModuleType("snowflake")
    connector_mod = types.ModuleType("snowflake.connector")
    connector_mod.Error = type("SnowflakeError", (Exception,), {})
    connector_mod.connect = MagicMock()
    constants_mod = types.ModuleType("snowflake.connector.constants")
    constants_mod.CONNECTIONS_FILE = pathlib.Path("/nonexistent/connections.toml")
    constants_mod.CONFIG_FILE = pathlib.Path("/nonexistent/config.toml")
    connector_mod.constants = constants_mod
    version_mod = types.ModuleType("snowflake.connector.version")
    version_mod.VERSION = (3, 11, 0, None)
    connector_mod.version = version_mod
    snowflake_mod.connector = connector_mod
    return {
        "snowflake": snowflake_mod,
        "snowflake.connector": connector_mod,
        "snowflake.connector.constants": constants_mod,
        "snowflake.connector.version": version_mod,
    }


@contextmanager
def _patched_sis(active_session: object) -> Generator[types.ModuleType, None, None]:
    """Patch Snowflake modules and treat the process as running in Streamlit in Snowflake."""
    modules = _snowflake_connector_modules()
    context_mod = types.ModuleType("snowflake.snowpark.context")
    snowpark_mod = types.ModuleType("snowflake.snowpark")
    context_mod.get_active_session = MagicMock(return_value=active_session)
    modules["snowflake.snowpark"] = snowpark_mod
    modules["snowflake.snowpark.context"] = context_mod
    with (
        patch.dict(sys.modules, modules),
        patch(
            "streamlit.connections.snowflake_connection.running_in_sis",
            return_value=True,
        ),
    ):
        yield modules["snowflake.connector"]


@contextmanager
def _patched_snowpark(
    *, in_sis: bool
) -> Generator[tuple[types.ModuleType, types.ModuleType], None, None]:
    """Install fake Snowpark modules and control ``running_in_sis``.

    Used by ``session()`` tests that should not import the Snowflake extra.
    """
    context_mod = types.ModuleType("snowflake.snowpark.context")
    session_mod = types.ModuleType("snowflake.snowpark.session")
    snowpark_mod = types.ModuleType("snowflake.snowpark")
    snowflake_mod = types.ModuleType("snowflake")
    context_mod.get_active_session = MagicMock(return_value="active-session")
    session_mod.Session = MagicMock()
    session_mod._remove_session = MagicMock()
    session_mod._session_management_lock = threading.RLock()
    with (
        patch.dict(
            sys.modules,
            {
                "snowflake": snowflake_mod,
                "snowflake.snowpark": snowpark_mod,
                "snowflake.snowpark.context": context_mod,
                "snowflake.snowpark.session": session_mod,
            },
        ),
        patch(
            "streamlit.connections.snowflake_connection.running_in_sis",
            return_value=in_sis,
        ),
    ):
        yield context_mod, session_mod


class TestSnowflakeConnectionConfiguration:
    """Tests for Snowflake configuration selection without the Snowflake dependency."""

    @pytest.fixture(autouse=True)
    def _clear_container_env(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Keep the developer's own Snowflake environment out of these tests."""
        for name in (
            "SNOWFLAKE_CONNECTIONS",
            "SNOWFLAKE_ACCOUNT",
            "SNOWFLAKE_HOST",
            "SNOWFLAKE_DATABASE",
            "SNOWFLAKE_SCHEMA",
            "SNOWFLAKE_PROTOCOL",
            "SNOWFLAKE_PORT",
        ):
            monkeypatch.delenv(name, raising=False)

    @staticmethod
    @contextmanager
    def _patched_snowflake(
        secrets: dict[str, str] | None = None,
    ) -> Generator[types.ModuleType, None, None]:
        """Patch the Snowflake connector and Streamlit secrets, yielding the connector module."""
        modules = _snowflake_connector_modules()
        with (
            patch.dict(sys.modules, modules),
            patch(
                "streamlit.connections.snowflake_connection.running_in_sis",
                MagicMock(return_value=False),
            ),
            patch(
                "streamlit.connections.snowflake_connection.SnowflakeConnection._secrets",
                PropertyMock(return_value=AttrDict(secrets or {})),
            ),
        ):
            yield modules["snowflake.connector"]

    @pytest.mark.parametrize(
        ("connection_name", "kwargs", "expected_connect_kwargs"),
        [
            ("my_connection", {}, {"connection_name": "my_connection"}),
            ("my_connection", {"account": "my_account"}, {"account": "my_account"}),
            ("snowflake", {}, {}),
            ("", {}, {}),
        ],
        ids=[
            "custom_name_uses_named_configuration",
            "custom_name_with_kwargs_keeps_kwargs_behavior",
            "snowflake_name_uses_default_configuration",
            "empty_name_uses_default_configuration",
        ],
    )
    def test_connect_selects_expected_configuration(
        self,
        connection_name: str,
        kwargs: dict[str, str],
        expected_connect_kwargs: dict[str, str],
    ) -> None:
        """Test that connect() is called with the configuration implied by name and kwargs."""
        with self._patched_snowflake() as connector:
            SnowflakeConnection(connection_name, **kwargs)
            connector.connect.assert_called_once_with(**expected_connect_kwargs)

    def test_failing_named_connection_raises_friendly_error(self) -> None:
        """Test that a failing named connection without config raises a friendly error."""
        with self._patched_snowflake() as connector:
            connector.connect.side_effect = connector.Error("connection not found")

            with pytest.raises(StreamlitAPIException, match="Missing Snowflake"):
                SnowflakeConnection("unknown_connection")

    def test_connect_uses_streamlit_secrets_when_present(self) -> None:
        """Non-empty Streamlit secrets are forwarded to ``connector.connect``."""
        with self._patched_snowflake({"account": "acct", "user": "alice"}) as connector:
            SnowflakeConnection("snowflake", warehouse="wh")
        connector.connect.assert_called_once_with(
            account="acct", user="alice", warehouse="wh"
        )

    @staticmethod
    @contextmanager
    def _patched_container_env(
        tmp_path: Path,
        *,
        extra_env: dict[str, str] | None = None,
        token_file_exists: bool = True,
    ) -> Generator[Path, None, None]:
        """Patch the container env vars and the service token file path.

        Yields the token file path. The file only exists if ``token_file_exists``
        is true.
        """
        token_file = tmp_path / "token"
        if token_file_exists:
            token_file.write_text("service-token\n", encoding="utf-8")
        env = {
            "SNOWFLAKE_ACCOUNT": "acct",
            "SNOWFLAKE_HOST": "acct.example.com",
            **(extra_env or {}),
        }
        with (
            patch.dict(os.environ, env),
            patch(
                "streamlit.connections.snowflake_connection.SNOWPARK_CONNECTION_TOKEN_FILE",
                str(token_file),
            ),
        ):
            yield token_file

    def test_connect_falls_back_to_container_env_without_connections_file(
        self, tmp_path: Path
    ) -> None:
        """Without connections.toml, env vars and the service token file build the connection."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(
                tmp_path, extra_env={"SNOWFLAKE_DATABASE": "db"}
            ) as token_file,
        ):
            SnowflakeConnection("snowflake")
        connector.connect.assert_called_once_with(
            authenticator="oauth",
            ocsp_fail_open=True,
            client_session_keep_alive=True,
            account="acct",
            host="acct.example.com",
            database="db",
            token_file_path=str(token_file),
        )

    def test_container_fallback_kwargs_override_env_params(
        self, tmp_path: Path
    ) -> None:
        """Keyword arguments are forwarded and override the env-derived parameters."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(
                tmp_path, extra_env={"SNOWFLAKE_DATABASE": "db"}
            ) as token_file,
        ):
            SnowflakeConnection("snowflake", warehouse="wh", database="other")
        kwargs = connector.connect.call_args.kwargs
        assert kwargs["warehouse"] == "wh"
        assert kwargs["database"] == "other"
        assert kwargs["token_file_path"] == str(token_file)
        assert "token" not in kwargs

    @pytest.mark.parametrize("constant_name", ["CONNECTIONS_FILE", "CONFIG_FILE"])
    def test_connect_ignores_container_env_when_connector_config_file_exists(
        self, tmp_path: Path, constant_name: str
    ) -> None:
        """An existing connections.toml or config.toml takes precedence over the fallback."""
        config_file = tmp_path / "connector_config.toml"
        config_file.write_text("", encoding="utf-8")
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path),
            patch.object(
                sys.modules["snowflake.connector.constants"],
                constant_name,
                config_file,
            ),
        ):
            SnowflakeConnection("snowflake")
        connector.connect.assert_called_once_with()

    @pytest.mark.parametrize(
        ("snowflake_connections", "uses_fallback"),
        [("{}", False), (None, True)],
        ids=["set_skips_fallback", "unset_uses_fallback"],
    )
    def test_snowflake_connections_env_var_controls_container_fallback(
        self, tmp_path: Path, snowflake_connections: str | None, uses_fallback: bool
    ) -> None:
        """SNOWFLAKE_CONNECTIONS takes precedence over the container env fallback."""
        extra_env = (
            {}
            if snowflake_connections is None
            else {"SNOWFLAKE_CONNECTIONS": snowflake_connections}
        )
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path, extra_env=extra_env) as token_file,
        ):
            SnowflakeConnection("snowflake")
        if uses_fallback:
            assert connector.connect.call_args.kwargs["token_file_path"] == str(
                token_file
            )
        else:
            connector.connect.assert_called_once_with()

    @pytest.mark.parametrize("empty_var", ["SNOWFLAKE_ACCOUNT", "SNOWFLAKE_HOST"])
    def test_connect_ignores_container_env_when_required_var_is_empty(
        self, tmp_path: Path, empty_var: str
    ) -> None:
        """An empty required env var counts as unset and does not trigger the fallback."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path, extra_env={empty_var: ""}),
        ):
            SnowflakeConnection("snowflake")
        connector.connect.assert_called_once_with()

    @pytest.mark.parametrize(
        ("skip_reason", "expected_message"),
        [
            ("snowflake_connections", "SNOWFLAKE_CONNECTIONS"),
            ("config_file", "configuration file exists"),
            ("old_connector", "3.11.0 or later is required"),
        ],
    )
    def test_skipped_container_fallback_logs_reason(
        self, tmp_path: Path, skip_reason: str, expected_message: str
    ) -> None:
        """When the container env is present but the fallback is skipped, the reason is logged."""
        config_file = tmp_path / "config.toml"
        config_file.write_text("", encoding="utf-8")
        extra_env = (
            {"SNOWFLAKE_CONNECTIONS": "{}"}
            if skip_reason == "snowflake_connections"
            else {}
        )
        with (
            self._patched_snowflake(),
            self._patched_container_env(tmp_path, extra_env=extra_env),
            patch("streamlit.connections.snowflake_connection._LOGGER") as logger,
            patch.object(
                sys.modules["snowflake.connector.constants"],
                "CONFIG_FILE",
                config_file if skip_reason == "config_file" else tmp_path / "missing",
            ),
            patch.object(
                sys.modules["snowflake.connector.version"],
                "VERSION",
                (3, 10, 9, None) if skip_reason == "old_connector" else (5, 2, 0, None),
            ),
        ):
            SnowflakeConnection("snowflake")
        messages = [call.args[0] % call.args[1:] for call in logger.info.call_args_list]
        assert any(expected_message in message for message in messages)

    def test_container_fallback_not_logged_outside_container(
        self, tmp_path: Path
    ) -> None:
        """Without the container env, no message about skipping the fallback is logged."""
        with (
            self._patched_snowflake(),
            patch(
                "streamlit.connections.snowflake_connection.SNOWPARK_CONNECTION_TOKEN_FILE",
                str(tmp_path / "missing"),
            ),
            patch("streamlit.connections.snowflake_connection._LOGGER") as logger,
        ):
            SnowflakeConnection("snowflake")
        messages = [call.args[0] % call.args[1:] for call in logger.info.call_args_list]
        assert not any("Not using the container environment" in m for m in messages)

    def test_container_fallback_warns_when_token_kwarg_conflicts_with_token_file(
        self, tmp_path: Path
    ) -> None:
        """A `token` kwarg is still forwarded, and a warning says the token file wins."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path) as token_file,
            patch("streamlit.connections.snowflake_connection._LOGGER") as logger,
        ):
            SnowflakeConnection("snowflake", token="my-token")
        kwargs = connector.connect.call_args.kwargs
        assert kwargs["token"] == "my-token"
        assert kwargs["token_file_path"] == str(token_file)
        logger.warning.assert_called_once()
        assert "ignores `token`" in logger.warning.call_args.args[0]

    def test_container_fallback_does_not_warn_without_token_kwarg(
        self, tmp_path: Path
    ) -> None:
        """No warning is logged when only the token file is used."""
        with (
            self._patched_snowflake(),
            self._patched_container_env(tmp_path),
            patch("streamlit.connections.snowflake_connection._LOGGER") as logger,
        ):
            SnowflakeConnection("snowflake", warehouse="wh")
        logger.warning.assert_not_called()

    def test_connect_ignores_container_env_without_token_file(
        self, tmp_path: Path
    ) -> None:
        """Env vars alone, without the service token file, do not trigger the fallback."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path, token_file_exists=False),
        ):
            SnowflakeConnection("snowflake")
        connector.connect.assert_called_once_with()

    def test_container_fallback_reraises_original_connector_error(
        self, tmp_path: Path
    ) -> None:
        """A connector failure on the container fallback is not reported as missing config."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path),
        ):
            connector.connect.side_effect = connector.Error("token rejected")
            with pytest.raises(connector.Error, match="token rejected"):
                SnowflakeConnection("snowflake")

    def test_secrets_take_precedence_over_container_env(self, tmp_path: Path) -> None:
        """Streamlit secrets are used even when the container fallback could run."""
        with (
            self._patched_snowflake(
                {"account": "secret-acct", "user": "alice"}
            ) as connector,
            self._patched_container_env(tmp_path),
        ):
            SnowflakeConnection("snowflake")
        connector.connect.assert_called_once_with(account="secret-acct", user="alice")

    def test_named_connection_ignores_container_env(self, tmp_path: Path) -> None:
        """A connection name other than "snowflake" never uses the container fallback."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path),
        ):
            SnowflakeConnection("my_connection")
        connector.connect.assert_called_once_with(connection_name="my_connection")

    def test_kwargs_still_ignored_when_config_file_exists(self, tmp_path: Path) -> None:
        """With a connector config file, "snowflake" keeps ignoring keyword arguments."""
        connections_file = tmp_path / "connections.toml"
        connections_file.write_text("", encoding="utf-8")
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path),
            patch.object(
                sys.modules["snowflake.connector.constants"],
                "CONNECTIONS_FILE",
                connections_file,
            ),
        ):
            SnowflakeConnection("snowflake", warehouse="wh")
        connector.connect.assert_called_once_with()

    def test_connector_without_config_constants_keeps_default_path(
        self, tmp_path: Path
    ) -> None:
        """If the connector lacks the config-file constants, the fallback is skipped."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path),
        ):
            del sys.modules["snowflake.connector.constants"].CONFIG_FILE
            SnowflakeConnection("snowflake")
        connector.connect.assert_called_once_with()

    @pytest.mark.parametrize(
        ("version", "uses_fallback"),
        [((3, 10, 9, None), False), ((3, 11, 0, None), True), ((5, 2, 0, None), True)],
        ids=["3.10_keeps_default_path", "3.11_uses_fallback", "5.2_uses_fallback"],
    )
    def test_fallback_requires_connector_with_token_file_path(
        self, tmp_path: Path, version: tuple[int, int, int, None], uses_fallback: bool
    ) -> None:
        """Connectors older than 3.11, which lack token_file_path, keep the default path."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path) as token_file,
            patch.object(
                sys.modules["snowflake.connector.version"], "VERSION", version
            ),
        ):
            SnowflakeConnection("snowflake")
        if uses_fallback:
            assert connector.connect.call_args.kwargs["token_file_path"] == str(
                token_file
            )
        else:
            connector.connect.assert_called_once_with()

    def test_missing_token_file_keeps_friendly_config_error(
        self, tmp_path: Path
    ) -> None:
        """Without the token file, a failed default connection still raises the friendly error."""
        with (
            self._patched_snowflake() as connector,
            self._patched_container_env(tmp_path, token_file_exists=False),
        ):
            connector.connect.side_effect = connector.Error("no default connection")
            with pytest.raises(StreamlitAPIException, match="Missing Snowflake"):
                SnowflakeConnection("snowflake")

    def test_connect_reraises_connector_error_when_config_is_present(self) -> None:
        """A connector error is re-raised when kwargs provide configuration."""
        with self._patched_snowflake() as connector:
            connector.connect.side_effect = connector.Error("auth failed")
            with pytest.raises(connector.Error, match="auth failed"):
                SnowflakeConnection("my_connection", account="acct")


@pytest.mark.require_integration
class SnowflakeConnectionTest(unittest.TestCase):
    def tearDown(self) -> None:
        st.cache_data.clear()

    @patch(
        "snowflake.snowpark.context.get_active_session",
    )
    @patch(
        "streamlit.connections.snowflake_connection.running_in_sis",
        MagicMock(return_value=True),
    )
    def test_uses_active_session_if_in_sis(self, patched_get_active_session):
        active_session_mock = MagicMock()
        active_session_mock.connection = "some active session"
        patched_get_active_session.return_value = active_session_mock

        conn = SnowflakeConnection("my_snowflake_connection")
        assert conn._instance == "some active session"

    @patch(
        "streamlit.connections.snowflake_connection.SnowflakeConnection._secrets",
        PropertyMock(
            return_value=AttrDict({"account": "some_val_1", "some_key": "some_val_2"})
        ),
    )
    @patch("snowflake.connector.connect")
    def test_uses_streamlit_secrets_if_available(self, patched_connect):
        SnowflakeConnection("my_snowflake_connection")
        patched_connect.assert_called_once_with(
            account="some_val_1", some_key="some_val_2"
        )

    @patch("snowflake.connector.connect")
    def test_uses_config_manager_if_available(self, patched_connect):
        SnowflakeConnection("snowflake", some_kwarg="some_value")

        patched_connect.assert_called_once_with()

    def test_throws_friendly_error_if_no_config_set(self):
        with pytest.raises(StreamlitAPIException) as e:
            SnowflakeConnection("snowflake")

        assert "Missing Snowflake connection configuration." in str(e.value)

    @patch(
        "streamlit.connections.snowflake_connection.SnowflakeConnection._connect",
        MagicMock(),
    )
    def test_query_caches_value(self):
        # Caching functions rely on an active script run ctx
        add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())

        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(return_value="i am a dataframe")
        conn = SnowflakeConnection("my_snowflake_connection")
        conn._instance.cursor.return_value = mock_cursor

        assert conn.query("SELECT 1;") == "i am a dataframe"
        assert conn.query("SELECT 1;") == "i am a dataframe"

        conn._instance.cursor.assert_called_once()
        mock_cursor.execute.assert_called_once_with("SELECT 1;", params=None)

    @patch(
        "streamlit.connections.snowflake_connection.SnowflakeConnection._connect",
        MagicMock(),
    )
    def test_query_caches_separately_for_different_params(self):
        """Test that different params values create separate cache entries."""
        # Caching functions rely on an active script run ctx
        add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())

        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(return_value="i am a dataframe")
        conn = SnowflakeConnection("my_snowflake_connection_params")
        conn._instance.cursor.return_value = mock_cursor

        # Call with different params - should result in separate cache entries
        conn.query("SELECT * FROM t WHERE status = ?", params=["active"])
        conn.query("SELECT * FROM t WHERE status = ?", params=["inactive"])
        # Call again with same params - should hit cache
        conn.query("SELECT * FROM t WHERE status = ?", params=["active"])
        conn.query("SELECT * FROM t WHERE status = ?", params=["inactive"])

        # Should have been called twice (once for each unique params value)
        assert conn._instance.cursor.call_count == 2
        assert mock_cursor.execute.call_count == 2
        # Verify execute was called with the correct params
        mock_cursor.execute.assert_any_call(
            "SELECT * FROM t WHERE status = ?", params=["active"]
        )
        mock_cursor.execute.assert_any_call(
            "SELECT * FROM t WHERE status = ?", params=["inactive"]
        )

    @patch(
        "streamlit.connections.snowflake_connection.SnowflakeConnection._connect",
        MagicMock(),
    )
    def test_does_not_reset_cache_when_ttl_changes(self):
        # Caching functions rely on an active script run ctx
        add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())

        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(return_value="i am a dataframe")
        conn = SnowflakeConnection("my_snowflake_connection")
        conn._instance.cursor.return_value = mock_cursor

        conn.query("SELECT 1;", ttl=10)
        conn.query("SELECT 2;", ttl=20)
        conn.query("SELECT 1;", ttl=10)
        conn.query("SELECT 2;", ttl=20)

        assert conn._instance.cursor.call_count == 2
        assert mock_cursor.execute.call_count == 2

    @patch(
        "streamlit.connections.snowflake_connection.SnowflakeConnection._connect",
        MagicMock(),
    )
    def test_scopes_caches_by_connection_name(self):
        # Caching functions rely on an active script run ctx
        add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())
        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(return_value="i am a dataframe")

        conn1 = SnowflakeConnection("my_snowflake_connection1", host="host1")
        conn2 = SnowflakeConnection("my_snowflake_connection1", host="another_host")
        conn3 = SnowflakeConnection("my_snowflake_connection2")

        conn1._instance.cursor.return_value = mock_cursor
        assert conn1._instance.cursor is conn2._instance.cursor
        assert conn2._instance.cursor is conn3._instance.cursor

        conn1.query("SELECT 1;")
        assert mock_cursor.execute.call_count == 1
        conn1.query("SELECT 1;")
        assert mock_cursor.execute.call_count == 1
        conn2.query("SELECT 1;")
        assert mock_cursor.execute.call_count == 2
        conn2.query("SELECT 1;")
        assert mock_cursor.execute.call_count == 2
        conn3.query("SELECT 1;")
        assert mock_cursor.execute.call_count == 3
        conn3.query("SELECT 1;")
        assert mock_cursor.execute.call_count == 3

    @patch(
        "streamlit.connections.snowflake_connection.SnowflakeConnection._connect",
        MagicMock(),
    )
    def test_retry_behavior(self):
        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(
            side_effect=SomeError("oh no", sqlstate="08001")
        )

        conn = SnowflakeConnection("my_snowflake_connection")
        conn._instance.cursor.return_value = mock_cursor

        with patch.object(conn, "reset", wraps=conn.reset) as wrapped_reset:
            with pytest.raises(SomeError):
                conn.query("SELECT 1;")

            # Our connection should have been reset after each failed attempt to call
            # query.
            assert wrapped_reset.call_count == 3

        # conn._connect should have been called three times: once in the initial
        # connection, then once each after the second and third attempts to call
        # query.
        assert conn._connect.call_count == 3

    @patch(
        "streamlit.connections.snowflake_connection.SnowflakeConnection._connect",
        MagicMock(),
    )
    def test_retry_fails_fast_for_programming_errors_with_wrong_sqlstate(self):
        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(
            side_effect=SomeError("oh no", sqlstate="42")
        )

        conn = SnowflakeConnection("my_snowflake_connection")
        conn._instance.cursor.return_value = mock_cursor

        with pytest.raises(SomeError):
            conn.query("SELECT 1;")

        # conn._connect should have just been called once when first creating the
        # connection.
        assert conn._connect.call_count == 1

    @patch(
        "streamlit.connections.snowflake_connection.SnowflakeConnection._connect",
        MagicMock(),
    )
    def test_retry_fails_fast_for_general_snowflake_errors(self):
        from snowflake.connector.errors import Error as SnowflakeError

        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(side_effect=SnowflakeError("oh no"))

        conn = SnowflakeConnection("my_snowflake_connection")
        conn._instance.cursor.return_value = mock_cursor

        with pytest.raises(SnowflakeError):
            conn.query("SELECT 1;")

        # conn._connect should have just been called once when first creating the
        # connection.
        assert conn._connect.call_count == 1

    @patch(
        "streamlit.connections.snowflake_connection.SnowflakeConnection._connect",
        MagicMock(),
    )
    def test_retry_fails_fast_for_other_errors(self):
        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(side_effect=Exception("oh no"))

        conn = SnowflakeConnection("my_snowflake_connection")
        conn._instance.cursor.return_value = mock_cursor

        with pytest.raises(Exception, match="oh no"):
            conn.query("SELECT 1;")

        # conn._connect should have just been called once when first creating the
        # connection.
        assert conn._connect.call_count == 1


class TestSnowflakeConnectionClose:
    """Tests for SnowflakeConnection.close() method (no integration required)."""

    def test_close_resets_raw_instance(self) -> None:
        """Tests that close() closes the connection and resets _raw_instance.

        After close() is called, the next access to _instance should create a new
        connection, not return the closed one.
        """
        mock_connection = MagicMock()
        second_mock_connection = MagicMock()

        with patch(
            "streamlit.connections.snowflake_connection.SnowflakeConnection._connect"
        ) as mock_connect:
            mock_connect.side_effect = [mock_connection, second_mock_connection]

            conn = SnowflakeConnection("my_snowflake_connection")

            # First access creates the connection
            assert conn._instance is mock_connection
            mock_connect.assert_called_once()

            # Close the connection
            conn.close()
            mock_connection.close.assert_called_once()

            # _raw_instance should be None after close
            assert conn._raw_instance is None

            # Next access to _instance should create a new connection
            assert conn._instance is second_mock_connection
            assert mock_connect.call_count == 2

    def test_close_is_noop_when_not_connected(self) -> None:
        """Tests that close() doesn't fail when _raw_instance is None."""
        with patch(
            "streamlit.connections.snowflake_connection.SnowflakeConnection._connect"
        ) as mock_connect:
            mock_connect.return_value = MagicMock()

            conn = SnowflakeConnection("my_snowflake_connection")
            # Reset the connection to simulate it not being connected
            conn._raw_instance = None

            # close() should not raise when _raw_instance is None
            conn.close()

            # _raw_instance should still be None
            assert conn._raw_instance is None


class TestSnowflakeCallersRightsConnection:
    def test_get_connection_params_errors_on_missing_env(self):
        """Tests that _get_connection_params handles missing environment variables."""

        env_var_names = [
            "SNOWFLAKE_ACCOUNT",
            "SNOWFLAKE_HOST",
        ]

        for missing_var in env_var_names:

            def fake_getenv(key: str) -> str | None:
                if key == missing_var:  # noqa: B023 (deliberately capturing loop var)
                    return None
                return "exists"

            with patch.object(os, "getenv", new=fake_getenv):
                with pytest.raises(
                    StreamlitAPIException, match=f"Environment variable.*{missing_var}"
                ):
                    SnowflakeCallersRightsConnection._get_connection_params()

    def test_get_connection_params_missing_file(self):
        """Tests that a missing token file produces an error."""

        with patch.object(os, "getenv"):
            with pytest.raises(StreamlitAPIException, match=r"Token file.*not found"):
                SnowflakeCallersRightsConnection._get_connection_params()

    def test_get_connection_params_missing_headers(self):
        """Tests that a missing token header produces an error."""

        with (
            patch.object(os, "getenv"),
            patch.object(os.path, "exists"),
            patch.object(SnowflakeCallersRightsConnection, "_read_token_file"),
            patch.object(st, "context") as mock_context,
        ):
            mock_context.headers = {}
            with pytest.raises(StreamlitAPIException, match="Token header not found"):
                SnowflakeCallersRightsConnection._get_connection_params()

    @pytest.mark.parametrize(
        ("extra_env", "expected_extra"),
        [
            pytest.param(
                {
                    "SNOWFLAKE_DATABASE": "my_database",
                    "SNOWFLAKE_SCHEMA": "streamlit_schema",
                    "SNOWFLAKE_PROTOCOL": "http",
                    "SNOWFLAKE_PORT": "8082",
                },
                {
                    "database": "my_database",
                    "schema": "streamlit_schema",
                    "protocol": "http",
                    "port": "8082",
                },
                id="optional-env-set",
            ),
            pytest.param({}, {}, id="optional-env-unset"),
        ],
    )
    def test_get_connection_params_includes_optional_env_only_when_set(
        self, extra_env: dict[str, str], expected_extra: dict[str, str]
    ) -> None:
        """The connection includes optional environment variables only when the container sets them."""

        fake_env_values = {
            "SNOWFLAKE_ACCOUNT": "my-account",
            "SNOWFLAKE_HOST": "account.snowf.com",
            **extra_env,
        }

        def fake_getenv(key: str) -> str | None:
            return fake_env_values.get(key)

        fake_file_token = "ondisk.service.jwt"
        fake_header_token = "header_secret"
        fake_headers = {SNOWPARK_USER_TOKEN_HEADER_NAME: fake_header_token}

        with (
            patch.object(os, "getenv", new=fake_getenv),
            patch.object(os.path, "exists"),
            patch.object(
                SnowflakeCallersRightsConnection, "_read_token_file"
            ) as mock_read_token_file,
            patch.object(st, "context") as mock_context,
        ):
            mock_read_token_file.return_value = fake_file_token
            mock_context.headers = fake_headers
            got_params = SnowflakeCallersRightsConnection._get_connection_params()

        assert got_params == {
            "authenticator": "oauth",
            "ocsp_fail_open": True,
            "client_session_keep_alive": True,
            "account": "my-account",
            "host": "account.snowf.com",
            **expected_extra,
            "token": f"{fake_file_token}.{fake_header_token}",
        }

    @pytest.mark.require_integration
    def test_connect(self):
        """Tests that _connect works."""

        fake_params = {"account": "from_env", "token": "its_a_token"}

        with (
            script_run_ctx_and_cleared_cache(),
            patch("snowflake.connector") as mock_connector,
            patch.object(
                SnowflakeCallersRightsConnection, "_get_connection_params"
            ) as mock_get_connection_params,
        ):
            mock_get_connection_params.return_value = fake_params

            SnowflakeCallersRightsConnection(
                "snowflake-callers-rights",
                account="account_override",
                some_kwarg="some_value",
            )

            assert mock_connector.paramstyle == "qmark"
            mock_connector.connect.assert_called_once_with(
                account="account_override", token="its_a_token", some_kwarg="some_value"
            )


class TestSnowflakeConnectionMethods:
    """SnowflakeConnection methods that can be exercised without the Snowflake extra."""

    @pytest.fixture(autouse=True)
    def _script_run_ctx_and_connect(self) -> Iterator[None]:
        """Mock ``_connect``, attach a script-run context, and clear cache_data."""
        with (
            script_run_ctx_and_cleared_cache(),
            patch(
                "streamlit.connections.snowflake_connection.SnowflakeConnection._connect",
                MagicMock(),
            ),
        ):
            yield

    def test_query_returns_dataframe(self) -> None:
        """``.query()`` executes SQL on a cursor and returns ``fetch_pandas_all``."""
        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(return_value="i am a dataframe")
        conn = SnowflakeConnection("my_snowflake_connection")
        conn._instance.cursor.return_value = mock_cursor

        assert conn.query("SELECT 1;") == "i am a dataframe"
        mock_cursor.execute.assert_called_once_with("SELECT 1;", params=None)

    def test_query_retries_connection_not_established(self) -> None:
        """SQLSTATE 08001 errors reset the connection and are retried."""
        mock_cursor = MagicMock()
        mock_cursor.fetch_pandas_all = MagicMock(
            side_effect=SomeError("oh no", sqlstate="08001")
        )
        with patch.object(snowflake_retry_util, "retry", retry_without_sleep):
            conn = SnowflakeConnection("my_snowflake_connection")
            conn._instance.cursor.return_value = mock_cursor
            with (
                patch.object(conn, "reset", wraps=conn.reset) as wrapped_reset,
                pytest.raises(SomeError),
            ):
                conn.query("SELECT 1;")
            assert wrapped_reset.call_count == 3

    def test_write_pandas_delegates_to_connector(self) -> None:
        """``write_pandas`` forwards the live connection and returns the connector tuple."""
        pandas_tools_mod = types.ModuleType("snowflake.connector.pandas_tools")
        pandas_tools_mod.write_pandas = MagicMock(return_value=(True, 2, 10, "extra"))
        modules = _snowflake_connector_modules()
        modules["snowflake.connector.pandas_tools"] = pandas_tools_mod
        df = MagicMock(name="df")

        with patch.dict(sys.modules, modules):
            conn = SnowflakeConnection("my_snowflake_connection")
            result = conn.write_pandas(
                df, "my_table", database="db", schema="public", chunk_size=5
            )

        assert result == (True, 2, 10)
        pandas_tools_mod.write_pandas.assert_called_once_with(
            conn=conn._instance,
            df=df,
            table_name="my_table",
            database="db",
            schema="public",
            chunk_size=5,
        )

    def test_cursor_and_raw_connection(self) -> None:
        """``cursor`` and ``raw_connection`` expose the underlying connector objects."""
        conn = SnowflakeConnection("my_snowflake_connection")
        assert conn.cursor() is conn._instance.cursor.return_value
        assert conn.raw_connection is conn._instance

    def test_session_uses_active_session_in_sis(self) -> None:
        """In SiS, ``session()`` returns the Snowpark active session."""
        with _patched_snowpark(in_sis=True) as (context_mod, session_mod):
            conn = SnowflakeConnection("my_snowflake_connection")
            assert conn.session() == "active-session"
        context_mod.get_active_session.assert_called_once()
        session_mod.Session.builder.configs.assert_not_called()

    def test_session_builds_snowpark_session_outside_sis(self) -> None:
        """Outside SiS, ``session()`` builds a Snowpark session from the connector."""
        created_session = MagicMock(name="created-session")
        with _patched_snowpark(in_sis=False) as (context_mod, session_mod):
            session_mod.Session.builder.configs.return_value.create.return_value = (
                created_session
            )
            conn = SnowflakeConnection("my_snowflake_connection")
            assert conn.session() is created_session
        session_mod.Session.builder.configs.assert_called_once_with(
            {"connection": conn._instance}
        )
        context_mod.get_active_session.assert_not_called()


def _fake_connector(**_: object) -> MagicMock:
    """Stand in for ``_connect``: return an open mock connector."""
    connector = MagicMock(name="connector")
    connector.is_closed.return_value = False
    return connector


def _fake_snowpark_session(
    connection: MagicMock, *, thread_safe: bool = True
) -> MagicMock:
    """Return a mock Snowpark session built on ``connection``."""
    session = MagicMock(name="snowpark-session")
    session.connection = connection
    session._conn._thread_safe_session_enabled = thread_safe
    return session


@contextmanager
def _patched_session_builder(
    *,
    in_sis: bool = False,
    session_factory: Callable[[MagicMock], MagicMock] = _fake_snowpark_session,
) -> Generator[tuple[MagicMock, MagicMock, MagicMock], None, None]:
    """Patch Snowpark's builder to return a new mock session on each ``create()`` call.

    ``session_factory`` receives the connection passed to ``Session.builder.configs``.
    Yields the ``get_active_session`` mock, the ``Session.builder.configs`` mock
    (called once per created session), and the ``watch_snowpark_session`` mock.
    """
    with (
        _patched_snowpark(in_sis=in_sis) as (context_mod, session_mod),
        patch(
            "streamlit.connections.snowflake_connection.query_telemetry.watch_snowpark_session"
        ) as watch,
    ):

        def build(config: dict[str, MagicMock]) -> MagicMock:
            builder = MagicMock(name="builder")
            builder.create.side_effect = lambda: session_factory(config["connection"])
            return builder

        configs = session_mod.Session.builder.configs
        configs.side_effect = build
        yield context_mod.get_active_session, configs, watch


class TestSnowflakeConnectionSessionReuse:
    """``session()`` reuses one Snowpark session per connection when it is thread-safe."""

    @pytest.fixture(autouse=True)
    def _script_run_ctx_and_connect(self) -> Iterator[None]:
        """Attach a script-run context and make each ``_connect()`` call return a new open mock connector."""
        with (
            script_run_ctx_and_cleared_cache(),
            patch.object(
                SnowflakeConnection, "_connect", MagicMock(side_effect=_fake_connector)
            ),
            patch.object(
                SnowflakeCallersRightsConnection,
                "_connect",
                MagicMock(side_effect=_fake_connector),
            ),
        ):
            yield

    def test_repeated_calls_return_same_session(self) -> None:
        """Later calls return the first session and watch it for telemetry on every call."""
        with _patched_session_builder() as (_, configs, watch):
            conn = SnowflakeConnection("my_snowflake_connection")
            first = conn.session()
            assert conn.session() is first
            assert conn.session() is first

        configs.assert_called_once()
        assert watch.call_args_list == [call(first)] * 3

    @pytest.mark.parametrize(
        "after_reset",
        [pytest.param(False, id="first_calls"), pytest.param(True, id="after_reset")],
    )
    def test_concurrent_calls_create_one_session(self, after_reset: bool) -> None:
        """Threads calling ``session()`` at the same time share one connection and session."""
        thread_count = 8
        barrier = threading.Barrier(thread_count)
        results: list[object] = []

        # Give other threads time to reach ``session()`` while this one connects
        # and creates the session.
        def slow_connect(**kwargs: object) -> MagicMock:
            threading.Event().wait(0.05)
            return _fake_connector(**kwargs)

        def slow_session(connection: MagicMock) -> MagicMock:
            threading.Event().wait(0.05)
            return _fake_snowpark_session(connection)

        with _patched_session_builder(session_factory=slow_session) as (
            _,
            configs,
            _watch,
        ):
            conn = SnowflakeConnection("my_snowflake_connection")
            if after_reset:
                conn.session()
                conn.reset()
            connect_calls_before = SnowflakeConnection._connect.call_count
            configs_calls_before = configs.call_count
            SnowflakeConnection._connect.side_effect = slow_connect

            def call_session() -> None:
                barrier.wait(5)
                results.append(conn.session())

            threads = [
                threading.Thread(target=call_session, daemon=True)
                for _ in range(thread_count)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(5)
            assert not any(thread.is_alive() for thread in threads)

            connect_calls = (
                SnowflakeConnection._connect.call_count - connect_calls_before
            )

        assert connect_calls == (1 if after_reset else 0)
        assert configs.call_count - configs_calls_before == 1
        assert len(results) == thread_count
        assert all(result is results[0] for result in results)

    def test_closed_session_reconnects(self) -> None:
        """Closing the shared session closes its connection, so the next call reconnects."""
        with _patched_session_builder() as (_, configs, watch):
            conn = SnowflakeConnection("my_snowflake_connection")
            first = conn.session()
            first_connection = conn._instance
            # Snowpark's ``Session.close()`` also closes the connector it was built on.
            first_connection.is_closed.return_value = True

            second = conn.session()
            assert conn.session() is second

        assert second is not first
        assert conn._instance is not first_connection
        assert second.connection is conn._instance
        assert configs.call_count == 2
        assert watch.call_args_list == [call(first), call(second), call(second)]

    def test_close_closes_connection_then_session(self) -> None:
        """``close()`` closes the connector, then the session; the next call starts over.

        Closing the connector first stops Snowpark from cancelling running queries.
        """
        with _patched_session_builder() as (_, configs, _watch):
            conn = SnowflakeConnection("my_snowflake_connection")
            first = conn.session()
            first_connection = conn._instance
            closed: list[str] = []
            first_connection.close.side_effect = lambda: closed.append("connection")
            first.close.side_effect = lambda: closed.append("session")

            conn.close()
            assert closed == ["connection", "session"]

            second = conn.session()

        assert second is not first
        assert second.connection is not first_connection
        assert configs.call_count == 2

    def test_close_ignores_session_close_failure(self) -> None:
        """A failing ``Session.close()`` doesn't make ``close()`` raise."""
        with _patched_session_builder() as (_, _configs, _watch):
            conn = SnowflakeConnection("my_snowflake_connection")
            session = conn.session()
            connection = conn._instance
            session.close.side_effect = RuntimeError("session close failed")

            conn.close()

        connection.close.assert_called_once()
        assert conn._raw_instance is None

    def test_close_closes_session_when_connection_close_fails(self) -> None:
        """The shared session is still closed when closing the connector raises."""
        with _patched_session_builder() as (_, _configs, _watch):
            conn = SnowflakeConnection("my_snowflake_connection")
            session = conn.session()
            conn._instance.close.side_effect = RuntimeError("connector close failed")

            with pytest.raises(RuntimeError, match="connector close failed"):
                conn.close()

        session.close.assert_called_once()
        assert conn._shared_session is None
        assert conn._raw_instance is None

    def test_close_leaves_session_from_before_reset_open(self) -> None:
        """``close()`` doesn't close a session built on a connection replaced by ``reset()``."""
        with _patched_session_builder() as (_, _configs, _watch):
            conn = SnowflakeConnection("my_snowflake_connection")
            first = conn.session()
            conn.reset()
            new_connection = conn._instance

            conn.close()

        first.close.assert_not_called()
        new_connection.close.assert_called_once()

    def test_session_waits_for_close_to_finish(self) -> None:
        """A ``session()`` call during ``close()`` waits, then builds on a new connection."""
        with _patched_session_builder() as (_, configs, _watch):
            conn = SnowflakeConnection("my_snowflake_connection")
            first = conn.session()
            first_connection = conn._instance

            closing = threading.Event()
            release_close = threading.Event()

            def slow_session_close() -> None:
                closing.set()
                release_close.wait(5)

            first.close.side_effect = slow_session_close
            results: list[MagicMock] = []
            closer = threading.Thread(target=conn.close, daemon=True)
            caller = threading.Thread(
                target=lambda: results.append(conn.session()), daemon=True
            )

            closer.start()
            assert closing.wait(5)
            caller.start()
            # Give the caller time to reach session() while close() is still running.
            caller.join(0.1)
            assert caller.is_alive(), "session() should wait for close() to finish"
            release_close.set()
            closer.join(5)
            caller.join(5)
            assert not closer.is_alive()
            assert not caller.is_alive()

        assert len(results) == 1
        second = results[0]
        assert second is not first
        assert second.connection is not first_connection
        assert conn._shared_session is second
        assert configs.call_count == 2

    def test_reset_creates_new_session_and_leaves_old_one_open(self) -> None:
        """After ``conn.reset()``, the next call uses a new connection; the old session stays open."""
        with _patched_session_builder() as (_, configs, _watch):
            conn = SnowflakeConnection("my_snowflake_connection")
            first = conn.session()
            first_connection = conn._instance

            conn.reset()
            second = conn.session()

        first.close.assert_not_called()
        assert second is not first
        assert conn._instance is not first_connection
        assert [c.args[0] for c in configs.call_args_list] == [
            {"connection": first_connection},
            {"connection": conn._instance},
        ]

    @pytest.mark.parametrize(
        "thread_safe_flag",
        [
            pytest.param(False, id="disabled"),
            pytest.param(None, id="missing_attribute"),
        ],
    )
    def test_without_thread_safe_sessions_each_call_creates_session(
        self, thread_safe_flag: bool | None
    ) -> None:
        """Without thread-safe sessions, every call creates and watches a new session."""

        def create_session(connection: MagicMock) -> MagicMock:
            session = _fake_snowpark_session(connection, thread_safe=False)
            if thread_safe_flag is None:
                # Snowpark before 1.24.0 has no thread-safe session attribute.
                del session._conn._thread_safe_session_enabled
            return session

        with _patched_session_builder(session_factory=create_session) as (
            _,
            configs,
            watch,
        ):
            conn = SnowflakeConnection("my_snowflake_connection")
            sessions = [conn.session() for _ in range(3)]

        assert len({id(session) for session in sessions}) == 3
        assert configs.call_count == 3
        assert watch.call_count == 3

    def test_warehouse_sis_returns_active_session(self) -> None:
        """In warehouse SiS, every call returns ``get_active_session()``."""
        with _patched_session_builder(in_sis=True) as (
            get_active_session,
            configs,
            watch,
        ):
            conn = SnowflakeConnection("my_snowflake_connection")
            assert conn.session() == "active-session"
            assert conn.session() == "active-session"

        assert get_active_session.call_count == 2
        configs.assert_not_called()
        assert watch.call_count == 2

    def test_callers_rights_connection_reuses_session_for_owner(self) -> None:
        """A caller's rights connection reuses its session within the owner session."""
        with _patched_session_builder() as (_, configs, _watch):
            conn = SnowflakeCallersRightsConnection("snowflake-callers-rights")
            first = conn.session()
            assert conn.session() is first

        configs.assert_called_once()

    def test_callers_rights_session_is_not_shared_with_other_sessions(self) -> None:
        """Another Streamlit session can't get the owner's cached Snowpark session."""
        with _patched_session_builder() as (_, configs, _watch):
            conn = SnowflakeCallersRightsConnection("snowflake-callers-rights")
            conn.session()

            _set_current_session_id("other_session_id")
            with pytest.raises(StreamlitAPIException) as exc_info:
                conn.session()

        assert (
            exc_info.value.error_id == "snowflake-callers-rights-shared-across-sessions"
        )
        configs.assert_called_once()

    def test_callers_rights_sessions_stay_out_of_snowpark_registry(self) -> None:
        """Viewers' sessions are never the one ``get_active_session()`` would return.

        Snowpark's process-wide lookup returns the only registered session without
        checking its owner, so a registered caller's rights session would let other
        viewers run queries as that viewer.
        """
        registry: set[MagicMock] = set()

        def create_registered_session(connection: MagicMock) -> MagicMock:
            session = _fake_snowpark_session(connection)
            registry.add(session)
            session.close.side_effect = lambda: registry.discard(session)
            return session

        with _patched_session_builder(session_factory=create_registered_session):
            sys.modules["snowflake.snowpark.session"]._remove_session = registry.discard

            _set_current_session_id("viewer_a")
            viewer_a = SnowflakeCallersRightsConnection("snowflake-callers-rights")
            viewer_a_session = viewer_a.session()
            assert viewer_a.session() is viewer_a_session
            assert registry == set()

            _set_current_session_id("viewer_b")
            viewer_b = SnowflakeCallersRightsConnection("snowflake-callers-rights")
            viewer_b.session()
            viewer_b.close()
            assert registry == set()

            standard = SnowflakeConnection("my_snowflake_connection")
            assert registry == {standard.session()}

    def test_callers_rights_session_is_unregistered_under_snowpark_lock(self) -> None:
        """Snowpark's lookups can't see the session between creating and unregistering it."""
        events: list[str] = []

        class RecordingLock:
            def __enter__(self) -> None:
                events.append("lock")

            def __exit__(self, *_: object) -> None:
                events.append("unlock")

        def create_session(connection: MagicMock) -> MagicMock:
            events.append("create")
            return _fake_snowpark_session(connection)

        with _patched_session_builder(session_factory=create_session):
            snowpark_session_mod = sys.modules["snowflake.snowpark.session"]
            snowpark_session_mod._session_management_lock = RecordingLock()
            snowpark_session_mod._remove_session = lambda _: events.append("remove")

            SnowflakeCallersRightsConnection("snowflake-callers-rights").session()

        assert events == ["lock", "create", "remove", "unlock"]

    def test_callers_rights_close_without_script_run_context(self) -> None:
        """``close()`` works without the owner's context, as when a viewer disconnects."""
        with _patched_session_builder() as (_, _configs, _watch):
            conn = SnowflakeCallersRightsConnection("snowflake-callers-rights")
            session = conn.session()
            connection = conn._instance
            errors: list[BaseException] = []

            def close_without_context() -> None:
                try:
                    conn.close()
                except BaseException as ex:
                    errors.append(ex)

            closer = threading.Thread(target=close_without_context, daemon=True)
            closer.start()
            closer.join(5)

        assert not closer.is_alive()
        assert errors == []
        connection.close.assert_called_once()
        session.close.assert_called_once()


class TestSnowflakeConnectInSis:
    """Test ``_connect`` for Streamlit in Snowflake without the optional dependency."""

    def test_uses_session_connection_attr(self) -> None:
        """SiS prefers ``session.connection`` when the attribute exists."""
        active_session = MagicMock()
        active_session.connection = "sis-connection"
        with _patched_sis(active_session) as connector:
            conn = SnowflakeConnection("my_snowflake_connection")
        assert conn._instance == "sis-connection"
        connector.connect.assert_not_called()

    def test_falls_back_to_internal_conn_without_connection_attr(self) -> None:
        """Older Snowpark sessions expose the connector via ``session._conn._conn``."""
        active_session = MagicMock(spec=["_conn"])
        active_session._conn._conn = "legacy-sis-connection"
        with _patched_sis(active_session):
            conn = SnowflakeConnection("my_snowflake_connection")
        assert conn._instance == "legacy-sis-connection"


class TestSnowflakeCallersRightsConnectionUnit:
    """Caller's-rights helpers that do not require the Snowflake extra."""

    @pytest.fixture(autouse=True)
    def _script_run_ctx(self) -> Iterator[None]:
        """Attach a script-run context and clear cache_data."""
        with script_run_ctx_and_cleared_cache():
            yield

    def test_scope_is_session(self) -> None:
        """Caller's-rights connections are session-scoped."""
        assert SnowflakeCallersRightsConnection.scope() == "session"

    def test_read_token_file(self, tmp_path: Path) -> None:
        """The Snowpark token file is read as UTF-8 text."""
        token_path = tmp_path / "token"
        token_path.write_text("login-token", encoding="utf-8")
        with patch(
            "streamlit.connections.snowflake_connection.SNOWPARK_CONNECTION_TOKEN_FILE",
            str(token_path),
        ):
            assert SnowflakeCallersRightsConnection._read_token_file() == "login-token"

    @pytest.mark.parametrize(
        ("login_token", "user_token", "expected"),
        [
            # Snowpark Container Services: a dotted service token is combined with
            # the user token.
            ("service.jwt.token", "user-token", "service.jwt.token.user-token"),
            # Surrounding whitespace is dropped before the tokens are combined.
            ("service.jwt.token\n", "user-token", "service.jwt.token.user-token"),
            # Serverless: an opaque service token means the user token is complete.
            ("opaque-service-token", "user-token", "user-token"),
            ("opaque-service-token\n", "user-token", "user-token"),
            # A complete serverless user token may itself contain dots.
            ("opaque-service-token", "header.payload.sig", "header.payload.sig"),
        ],
    )
    def test_build_callers_rights_token(
        self, login_token: str, user_token: str, expected: str
    ) -> None:
        """A dotted service token is joined to the user token; an opaque one is not."""
        assert (
            SnowflakeCallersRightsConnection._build_callers_rights_token(
                login_token, user_token
            )
            == expected
        )

    def test_connect_merges_generated_params_with_kwargs(self) -> None:
        """``_connect`` sets qmark paramstyle and lets kwargs override generated params."""
        modules = _snowflake_connector_modules()
        connector_mod = modules["snowflake.connector"]
        connector_mod.connect = MagicMock(return_value="callers-conn")
        fake_params = {"account": "from_env", "token": "its_a_token"}

        with (
            patch.dict(sys.modules, modules),
            patch.object(
                SnowflakeCallersRightsConnection,
                "_get_connection_params",
                return_value=fake_params,
            ),
        ):
            conn = SnowflakeCallersRightsConnection(
                "snowflake-callers-rights",
                account="account_override",
                some_kwarg="some_value",
            )

        assert connector_mod.paramstyle == "qmark"
        connector_mod.connect.assert_called_once_with(
            account="account_override", token="its_a_token", some_kwarg="some_value"
        )
        assert conn._instance == "callers-conn"


def _set_current_session_id(session_id: str) -> None:
    """Make the current thread's script-run context report ``session_id``."""
    ctx = get_script_run_ctx()
    assert ctx is not None
    ctx.session_id = session_id


class TestSnowflakeCallersRightsConnectionSessionBinding:
    """Caller's-rights connections are bound to the session that created them."""

    @pytest.fixture(autouse=True)
    def mock_connect(self) -> Iterator[MagicMock]:
        """Attach a script-run context, clear cache_data, and mock ``_connect``."""
        with (
            script_run_ctx_and_cleared_cache(),
            patch.object(
                SnowflakeCallersRightsConnection, "_connect", MagicMock()
            ) as mock_connect,
        ):
            yield mock_connect

    def test_creation_outside_session_raises(self, mock_connect: MagicMock) -> None:
        """Creating a connection without a script-run context raises before connecting."""
        result: list[StreamlitAPIException] = []

        def create_connection() -> None:
            try:
                SnowflakeCallersRightsConnection("snowflake-callers-rights")
            except StreamlitAPIException as e:
                result.append(e)

        thread = threading.Thread(target=create_connection)
        thread.start()
        thread.join()

        assert len(result) == 1
        assert result[0].error_id == "snowflake-callers-rights-outside-session"
        mock_connect.assert_not_called()

    def test_owner_session_can_use_connection(self) -> None:
        """The creating session can use the cursor, raw connection, and query."""
        conn = SnowflakeCallersRightsConnection("snowflake-callers-rights")
        conn._instance.cursor.return_value.fetch_pandas_all.return_value = "df"

        assert conn.raw_connection is conn._instance
        assert conn.query("SELECT 1;") == "df"

    @pytest.mark.parametrize(
        "use_connection",
        [
            pytest.param(lambda conn: conn.cursor(), id="cursor"),
            pytest.param(lambda conn: conn.raw_connection, id="raw_connection"),
            pytest.param(lambda conn: conn.query("SELECT 1;"), id="cached_query"),
        ],
    )
    def test_other_session_cannot_use_connection(
        self, use_connection: Callable[[SnowflakeCallersRightsConnection], object]
    ) -> None:
        """Another session can't reach the connection, even through a cached query."""
        conn = SnowflakeCallersRightsConnection("snowflake-callers-rights")
        mock_cursor = conn._instance.cursor.return_value
        mock_cursor.fetch_pandas_all.return_value = "owner's data"
        conn.query("SELECT 1;")

        _set_current_session_id("other_session_id")
        with pytest.raises(StreamlitAPIException) as exc_info:
            use_connection(conn)

        assert (
            exc_info.value.error_id == "snowflake-callers-rights-shared-across-sessions"
        )
        mock_cursor.execute.assert_called_once()

    def test_other_session_cannot_reconnect_after_reset(
        self, mock_connect: MagicMock
    ) -> None:
        """A reset connection is not reopened with another session's user token."""
        conn = SnowflakeCallersRightsConnection("snowflake-callers-rights")
        conn.reset()

        _set_current_session_id("other_session_id")
        with pytest.raises(StreamlitAPIException):
            conn.cursor()

        mock_connect.assert_called_once()

    def test_query_results_are_session_scoped(self) -> None:
        """Caller's-rights query results use a session-scoped cache."""
        conn = SnowflakeCallersRightsConnection("snowflake-callers-rights")
        conn._instance.cursor.return_value.fetch_pandas_all.return_value = "df"
        with patch(
            "streamlit.connections.snowflake_connection.cache_data",
            wraps=snowflake_connection.cache_data,
        ) as wrapped_cache_data:
            conn.query("SELECT 1;")

        assert wrapped_cache_data.call_args.kwargs["scope"] == "session"

    def test_owner_session_shared_through_global_cache_raises(self) -> None:
        """A connection leaked through a global ``st.cache_resource`` is not reusable."""

        @st.cache_resource
        def get_connection() -> SnowflakeCallersRightsConnection:
            return st.connection("snowflake-callers-rights")

        try:
            get_connection().cursor()

            _set_current_session_id("other_session_id")
            with pytest.raises(StreamlitAPIException):
                get_connection().cursor()
        finally:
            st.cache_resource.clear()

    @pytest.mark.parametrize(
        "module_source",
        [
            pytest.param(
                '_caller_conn = st.connection("snowflake-callers-rights")\n',
                id="module_level_connection",
            ),
            pytest.param(
                '_cursor = st.connection("snowflake-callers-rights").cursor()\n',
                id="module_level_cursor",
            ),
        ],
    )
    def test_creation_during_module_import_raises(
        self,
        module_source: str,
        mock_connect: MagicMock,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Creating a connection at the top level of an imported module raises."""
        (tmp_path / "rcr_helpers.py").write_text(
            "import streamlit as st\n" + module_source, encoding="utf-8"
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, "rcr_helpers", raising=False)

        try:
            with pytest.raises(StreamlitAPIException) as exc_info:
                importlib.import_module("rcr_helpers")
        finally:
            sys.modules.pop("rcr_helpers", None)
            st.cache_resource.clear()

        assert exc_info.value.error_id == "snowflake-callers-rights-during-import"
        mock_connect.assert_not_called()

    def test_cached_connection_during_module_import_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A cached connection isn't handed out while a module is being imported.

        Apps create the connection at the top of the script, so a helper module that
        calls ``st.connection`` at import time usually hits the session's cache.
        """
        st.connection("snowflake-callers-rights")
        (tmp_path / "rcr_cached_helpers.py").write_text(
            "import streamlit as st\n"
            '_cursor = st.connection("snowflake-callers-rights").cursor()\n',
            encoding="utf-8",
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, "rcr_cached_helpers", raising=False)

        try:
            with pytest.raises(StreamlitAPIException) as exc_info:
                importlib.import_module("rcr_cached_helpers")
        finally:
            sys.modules.pop("rcr_cached_helpers", None)
            st.cache_resource.clear()

        assert exc_info.value.error_id == "snowflake-callers-rights-during-import"

    def test_creation_during_lazy_import_raises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A module imported inside a function still runs its top level only once."""
        (tmp_path / "rcr_lazy_helpers.py").write_text(
            "import streamlit as st\n"
            '_caller_conn = st.connection("snowflake-callers-rights")\n',
            encoding="utf-8",
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, "rcr_lazy_helpers", raising=False)

        def load_helpers() -> None:
            import rcr_lazy_helpers  # noqa: F401

        try:
            with pytest.raises(StreamlitAPIException) as exc_info:
                load_helpers()
        finally:
            sys.modules.pop("rcr_lazy_helpers", None)
            st.cache_resource.clear()

        assert exc_info.value.error_id == "snowflake-callers-rights-during-import"

    def test_function_in_imported_module_can_create_connection(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A function defined in an imported module creates connections when called."""
        (tmp_path / "rcr_function_helpers.py").write_text(
            "import streamlit as st\n"
            "def get_caller_conn():\n"
            '    return st.connection("snowflake-callers-rights")\n',
            encoding="utf-8",
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        monkeypatch.delitem(sys.modules, "rcr_function_helpers", raising=False)

        try:
            helpers = importlib.import_module("rcr_function_helpers")
            conn = helpers.get_caller_conn()
            assert isinstance(conn, SnowflakeCallersRightsConnection)
        finally:
            sys.modules.pop("rcr_function_helpers", None)
            st.cache_resource.clear()

    def test_creation_in_exec_script_is_allowed(self) -> None:
        """Code run with ``exec``, as Streamlit runs app scripts, isn't an import."""
        namespace: dict[str, object] = {"st": st}
        exec(
            compile(
                'conn = st.connection("snowflake-callers-rights")',
                "streamlit_app.py",
                "exec",
            ),
            namespace,
        )
        try:
            assert isinstance(namespace["conn"], SnowflakeCallersRightsConnection)
        finally:
            st.cache_resource.clear()
