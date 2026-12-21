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

"""Unit tests for starlette_server module."""

from __future__ import annotations

import asyncio
import errno
import select
import socket
from importlib.metadata import PackageNotFoundError
from typing import TYPE_CHECKING
from unittest import mock
from unittest.mock import AsyncMock, patch

import pytest
import uvicorn
import websockets
from starlette.routing import Mount
from websockets.typing import Subprotocol

if TYPE_CHECKING:
    from collections.abc import Coroutine, Iterator
    from pathlib import Path
    from typing import Any

    from starlette.types import Receive, Scope, Send

import streamlit as st
from streamlit import config, file_util
from streamlit.components.v2.component_manager import BidiComponentManager
from streamlit.config_option import ConfigOption
from streamlit.runtime import Runtime
from streamlit.web.server.server import Server
from streamlit.web.server.starlette.starlette_server import (
    _UVICORN_STARTUP_FAILURE_EXIT_CODE,
    RetriesExceededError,
    UvicornRunner,
    _bind_server_socket,
    _bind_socket,
    _get_bind_address,
    _get_uvicorn_config_kwargs,
    _get_websocket_settings,
    _is_port_manually_set,
    _maybe_warn_uvicorn_websockets_mismatch,
    _server_address_is_unix_socket,
)
from streamlit.web.server.starlette.starlette_server_config import (
    MAX_PORT_SEARCH_RETRIES,
)
from tests.testutil import patch_config_options


class TestBindSocket:
    """Tests for _bind_socket function."""

    def test_creates_ipv4_socket(self) -> None:
        """Test that IPv4 address creates AF_INET socket."""

        mock_sock = mock.MagicMock()
        with patch("socket.socket", return_value=mock_sock) as mock_socket_cls:
            result = _bind_socket("127.0.0.1", 8501, 100)

            mock_socket_cls.assert_called_once_with(family=socket.AF_INET)
            mock_sock.bind.assert_called_once_with(("127.0.0.1", 8501))
            mock_sock.listen.assert_called_once_with(100)
            mock_sock.setblocking.assert_called_once_with(False)
            mock_sock.set_inheritable.assert_called_once_with(True)
            assert result == mock_sock

    @pytest.mark.parametrize("address", ["127.0.0.1", "::"])
    def test_sets_reuseaddr_on_non_windows_platforms(self, address: str) -> None:
        """Test that SO_REUSEADDR is set on platforms other than Windows."""

        mock_sock = mock.MagicMock()
        with (
            patch("socket.socket", return_value=mock_sock),
            patch("os.name", "posix"),
        ):
            _bind_socket(address, 8501, 100)

            mock_sock.setsockopt.assert_any_call(
                socket.SOL_SOCKET, socket.SO_REUSEADDR, 1
            )

    @pytest.mark.parametrize("address", ["127.0.0.1", "::"])
    def test_skips_reuseaddr_on_windows(self, address: str) -> None:
        """Test that SO_REUSEADDR is not set on Windows.

        On Windows the option lets a second socket bind a port that another live
        socket is already listening on, which hides port conflicts from the
        caller's free-port search (see #16296). "::" is the default bind address,
        so it is the family the conflict actually surfaces on.
        """

        mock_sock = mock.MagicMock()
        with (
            patch("socket.socket", return_value=mock_sock),
            patch("os.name", "nt"),
        ):
            _bind_socket(address, 8501, 100)

            assert (
                mock.call(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                not in mock_sock.setsockopt.call_args_list
            )

    def test_sets_ipv6_v6only_on_windows(self) -> None:
        """Test that Windows still gets IPV6_V6ONLY even though SO_REUSEADDR is skipped."""

        mock_sock = mock.MagicMock()
        with (
            patch("socket.socket", return_value=mock_sock),
            patch("os.name", "nt"),
        ):
            _bind_socket("::", 8501, 100)

            mock_sock.setsockopt.assert_any_call(
                socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0
            )

    def test_creates_ipv6_socket(self) -> None:
        """Test that IPv6 address creates AF_INET6 socket."""

        mock_sock = mock.MagicMock()
        with patch("socket.socket", return_value=mock_sock) as mock_socket_cls:
            result = _bind_socket("::", 8501, 100)

            mock_socket_cls.assert_called_once_with(family=socket.AF_INET6)
            # Should set IPV6_V6ONLY to 0
            mock_sock.setsockopt.assert_any_call(
                socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0
            )
            assert result == mock_sock

    def test_detects_ipv6_by_colon(self) -> None:
        """Test that addresses with colons are treated as IPv6."""

        mock_sock = mock.MagicMock()
        with patch("socket.socket", return_value=mock_sock) as mock_socket_cls:
            _bind_socket("::1", 8501, 100)

            mock_socket_cls.assert_called_once_with(family=socket.AF_INET6)

    def test_closes_socket_on_bind_failure(self) -> None:
        """Test that socket is closed when bind raises an exception."""

        mock_sock = mock.MagicMock()
        mock_sock.bind.side_effect = OSError(errno.EADDRINUSE, "Address already in use")
        with patch("socket.socket", return_value=mock_sock):
            with pytest.raises(OSError, match="Address already in use"):
                _bind_socket("127.0.0.1", 8501, 100)

            mock_sock.close.assert_called_once()

    def test_closes_socket_on_listen_failure(self) -> None:
        """Test that socket is closed when listen raises an exception."""

        mock_sock = mock.MagicMock()
        mock_sock.listen.side_effect = OSError("Listen failed")
        with patch("socket.socket", return_value=mock_sock):
            with pytest.raises(OSError, match="Listen failed"):
                _bind_socket("127.0.0.1", 8501, 100)

            mock_sock.close.assert_called_once()

    def test_raises_eaddrinuse_for_port_that_is_already_listening(self) -> None:
        """Test that binding a port another socket listens on raises EADDRINUSE.

        The caller's free-port search only advances when bind() fails here. If it
        silently succeeds, every Streamlit process lands on the same port
        (see #16296). This runs against the host platform's real bind semantics,
        so it pins that _bind_socket propagates the underlying errno rather than
        wrapping or swallowing it. It does not cover the Windows SO_REUSEADDR
        branch, which test_skips_reuseaddr_on_windows pins instead.
        """

        with socket.socket() as occupied_sock:
            occupied_sock.bind(("127.0.0.1", 0))
            occupied_sock.listen(1)
            occupied_port = occupied_sock.getsockname()[1]

            # Message wording differs per platform, so match only the word they
            # share. The errno assertion below is the real check.
            with pytest.raises(OSError, match=r"(?i)address") as exc_info:
                _bind_socket("127.0.0.1", occupied_port, 100)

            assert exc_info.value.errno == errno.EADDRINUSE


class TestGetBindAddress:
    """Tests for _get_bind_address function."""

    def test_uses_ipv6_wildcard_for_default_address_when_available(self) -> None:
        """Test that wildcard binds accept IPv6 localhost when possible."""
        with (
            patch("socket.has_ipv6", True),
            patch("streamlit.config.is_manually_set", return_value=False),
        ):
            assert _get_bind_address("0.0.0.0") == "::"

    def test_uses_ipv4_wildcard_for_default_address_without_ipv6(self) -> None:
        """Test that the default bind address falls back without IPv6 support."""
        with (
            patch("socket.has_ipv6", False),
            patch("streamlit.config.is_manually_set", return_value=False),
        ):
            assert _get_bind_address("0.0.0.0") == "0.0.0.0"

    def test_preserves_manually_configured_ipv4_wildcard_address(self) -> None:
        """Test that explicit IPv4 wildcard configuration stays IPv4-only."""
        with (
            patch("socket.has_ipv6", True),
            patch("streamlit.config.is_manually_set", return_value=True),
        ):
            assert _get_bind_address("0.0.0.0") == "0.0.0.0"

    def test_preserves_specific_address(self) -> None:
        """Test that explicitly configured non-wildcard addresses are preserved."""
        with (
            patch("socket.has_ipv6", True),
            patch("streamlit.config.is_manually_set", return_value=True),
        ):
            assert _get_bind_address("127.0.0.1") == "127.0.0.1"


class TestBindServerSocket:
    """Tests for _bind_server_socket function."""

    def test_falls_back_to_server_address_when_ipv6_unavailable(self) -> None:
        """Test that default wildcard binding falls back if IPv6 is unavailable."""
        mock_socket = mock.MagicMock(spec=socket.socket)

        with patch(
            "streamlit.web.server.starlette.starlette_server._bind_socket",
            side_effect=[
                OSError(errno.EAFNOSUPPORT, "Address family not supported"),
                mock_socket,
            ],
        ) as bind_socket:
            result, actual_bind_address = _bind_server_socket(
                "0.0.0.0", "::", 8501, 100
            )

        assert result == mock_socket
        assert actual_bind_address == "0.0.0.0"
        assert bind_socket.call_args_list[0][0] == ("::", 8501, 100)
        assert bind_socket.call_args_list[1][0] == ("0.0.0.0", 8501, 100)

    def test_reraises_port_conflict_for_bind_address(self) -> None:
        """Test that bind conflicts are not hidden by IPv4 fallback."""
        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                side_effect=OSError(errno.EADDRINUSE, "Address already in use"),
            ),
            pytest.raises(OSError, match="Address already in use") as exc_info,
        ):
            _bind_server_socket("0.0.0.0", "::", 8501, 100)

        assert exc_info.value.errno == errno.EADDRINUSE

    @pytest.mark.skipif(not socket.has_ipv6, reason="IPv6 is not available")
    def test_default_wildcard_socket_accepts_ipv4_and_ipv6_loopback(
        self,
    ) -> None:
        """Test that the implicit default bind accepts both localhost families."""
        server_socket, actual_bind_address = _bind_server_socket(
            "0.0.0.0", "::", 0, 100
        )
        assert actual_bind_address == "::"

        if server_socket.family != socket.AF_INET6:
            server_socket.close()
            pytest.skip("IPv6 dual-stack bind is not available")

        port = server_socket.getsockname()[1]

        try:
            assert (
                server_socket.getsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY) == 0
            )

            for host in ("127.0.0.1", "::1"):
                with socket.create_connection((host, port), timeout=1):
                    readable, _, _ = select.select([server_socket], [], [], 1)
                    assert readable
                    conn, _ = server_socket.accept()
                    conn.close()
        finally:
            server_socket.close()


class TestGetWebsocketSettings:
    """Tests for _get_websocket_settings function."""

    @patch_config_options({"server.websocketPingInterval": None})
    def test_default_settings(self) -> None:
        """Test that default settings are returned when not configured."""

        interval, timeout = _get_websocket_settings()

        assert interval == 30
        assert timeout == 30

    @patch_config_options({"server.websocketPingInterval": 45})
    def test_custom_interval(self) -> None:
        """Test that custom interval is respected."""

        interval, timeout = _get_websocket_settings()

        assert interval == 45
        assert timeout == 45

    @patch_config_options({"server.websocketPingInterval": 10})
    def test_low_interval_accepted(self) -> None:
        """Test that low interval values are accepted."""

        interval, timeout = _get_websocket_settings()

        assert interval == 10
        assert timeout == 10


class TestGetUvicornConfigKwargs:
    """Tests for _get_uvicorn_config_kwargs function."""

    @patch_config_options(
        {
            "server.sslCertFile": None,
            "server.sslKeyFile": None,
            "server.websocketPingInterval": None,
            "server.enableWebsocketCompression": True,
        }
    )
    def test_uses_auto_websocket_protocol(self) -> None:
        """Streamlit's uvicorn config lets uvicorn pick the WebSocket implementation, matching uvicorn.run(app)."""
        kwargs = _get_uvicorn_config_kwargs()

        assert kwargs["ws"] == "auto"

    @patch_config_options(
        {
            "server.sslCertFile": None,
            "server.sslKeyFile": None,
            "server.websocketPingInterval": None,
            "server.enableWebsocketCompression": True,
        }
    )
    def test_uvicorn_accepts_config_kwargs(self) -> None:
        """Test that uvicorn.Config accepts the kwargs without raising.

        This is a smoke test that verifies the kwargs dict structure is valid.
        The actual protocol resolution and validation happens lazily in
        uvicorn.Config.load(), not in __init__.
        """
        kwargs = _get_uvicorn_config_kwargs()

        # Verify uvicorn.Config accepts these kwargs without raising
        uvicorn_config = uvicorn.Config(app="test:app", **kwargs)
        assert uvicorn_config.ws == "auto"

    @patch_config_options(
        {
            "server.sslCertFile": "/path/to/cert.pem",
            "server.sslKeyFile": "/path/to/key.pem",
            "server.websocketPingInterval": 45,
            "server.enableWebsocketCompression": False,
        }
    )
    def test_returns_all_expected_keys(self) -> None:
        """Test that all expected configuration keys are returned."""
        kwargs = _get_uvicorn_config_kwargs()

        expected_keys = {
            "ssl_certfile",
            "ssl_keyfile",
            "ws",
            "ws_ping_interval",
            "ws_ping_timeout",
            "ws_max_size",
            "ws_per_message_deflate",
            "use_colors",
            "access_log",
        }
        assert set(kwargs.keys()) == expected_keys

    @patch_config_options(
        {
            "server.sslCertFile": "/path/to/cert.pem",
            "server.sslKeyFile": "/path/to/key.pem",
            "server.websocketPingInterval": 45,
            "server.enableWebsocketCompression": False,
        }
    )
    def test_returns_configured_values(self) -> None:
        """Test that configured values are properly passed through."""
        kwargs = _get_uvicorn_config_kwargs()

        assert kwargs["ssl_certfile"] == "/path/to/cert.pem"
        assert kwargs["ssl_keyfile"] == "/path/to/key.pem"
        assert kwargs["ws_ping_interval"] == 45
        assert kwargs["ws_ping_timeout"] == 45
        assert kwargs["ws_per_message_deflate"] is False
        assert kwargs["use_colors"] is False
        assert kwargs["access_log"] is False


class TestWarnUvicornWebsocketsMismatch:
    """Tests for _maybe_warn_uvicorn_websockets_mismatch."""

    @pytest.mark.parametrize(
        ("websockets_version", "uvicorn_version", "expect_warning"),
        [
            ("17.0.0", "0.51.0", True),
            ("16.1", "0.51.0", True),
            ("17.0.0", "0.52.0", False),
            ("16.0.0", "0.51.0", False),
            ("16.1.1", "0.51.0", False),
        ],
    )
    def test_warns_only_for_affected_version_pairs(
        self,
        websockets_version: str,
        uvicorn_version: str,
        expect_warning: bool,
    ) -> None:
        """Warn only for websockets 16.1 or 17+ with uvicorn < 0.52.0."""

        def fake_version(name: str) -> str:
            return {"websockets": websockets_version, "uvicorn": uvicorn_version}[name]

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._package_version",
                side_effect=fake_version,
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._LOGGER.warning"
            ) as mock_warning,
        ):
            _maybe_warn_uvicorn_websockets_mismatch()

        if not expect_warning:
            mock_warning.assert_not_called()
            return

        mock_warning.assert_called_once()
        message, logged_websockets, logged_uvicorn = mock_warning.call_args.args
        assert "abort" in message
        assert "/_stcore/stream" in message
        assert "0.52.0" in message
        assert "16.1.1" in message
        assert logged_websockets == websockets_version
        assert logged_uvicorn == uvicorn_version

    def test_does_not_warn_when_metadata_lookup_fails(self) -> None:
        """Do not warn if either package is missing from metadata."""

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._package_version",
                side_effect=PackageNotFoundError("websockets"),
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._LOGGER.warning"
            ) as mock_warning,
        ):
            _maybe_warn_uvicorn_websockets_mismatch()

        mock_warning.assert_not_called()

    def test_does_not_warn_when_version_string_is_invalid(self) -> None:
        """Do not warn (or raise) if a package version is not PEP 440."""

        def fake_version(name: str) -> str:
            return {"websockets": "not-a-version", "uvicorn": "0.51.0"}[name]

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._package_version",
                side_effect=fake_version,
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._LOGGER.warning"
            ) as mock_warning,
        ):
            _maybe_warn_uvicorn_websockets_mismatch()

        mock_warning.assert_not_called()

    @patch_config_options(
        {
            "server.sslCertFile": None,
            "server.sslKeyFile": None,
            "server.websocketPingInterval": None,
            "server.enableWebsocketCompression": True,
        }
    )
    def test_uvicorn_config_kwargs_invokes_mismatch_warning(self) -> None:
        """Warn from _get_uvicorn_config_kwargs when versions are incompatible."""

        def fake_version(name: str) -> str:
            return {"websockets": "17.0.0", "uvicorn": "0.51.0"}[name]

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._package_version",
                side_effect=fake_version,
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._LOGGER.warning"
            ) as mock_warning,
        ):
            _get_uvicorn_config_kwargs()

        mock_warning.assert_called_once()


class TestServerPortIsManuallySet:
    """Tests for _is_port_manually_set function."""

    def test_returns_true_when_manually_set(self) -> None:
        """Test that True is returned when port is manually configured."""

        with patch("streamlit.config.is_manually_set", return_value=True):
            result = _is_port_manually_set()

        assert result is True

    def test_returns_false_when_default(self) -> None:
        """Test that False is returned when port is not manually configured."""

        with patch("streamlit.config.is_manually_set", return_value=False):
            result = _is_port_manually_set()

        assert result is False


class TestServerAddressIsUnixSocket:
    """Tests for _server_address_is_unix_socket function."""

    @patch_config_options({"server.address": "unix:///tmp/streamlit.sock"})
    def test_returns_true_for_unix_socket(self) -> None:
        """Test that True is returned for Unix socket address."""

        result = _server_address_is_unix_socket()

        assert result is True

    @patch_config_options({"server.address": "127.0.0.1"})
    def test_returns_false_for_ip_address(self) -> None:
        """Test that False is returned for IP address."""

        result = _server_address_is_unix_socket()

        assert result is False

    @patch_config_options({"server.address": None})
    def test_returns_false_for_none(self) -> None:
        """Test that False is returned when address is None."""

        result = _server_address_is_unix_socket()

        assert result is False

    @patch_config_options({"server.address": ""})
    def test_returns_false_for_empty_string(self) -> None:
        """Test that False is returned for empty string."""

        result = _server_address_is_unix_socket()

        assert result is False


class TestSslConfiguration:
    """Tests for SSL configuration validation in StarletteServer."""

    def setUp(self) -> None:
        """Set up test fixtures."""
        Runtime._instance = None
        self.original_port = config.get_option("server.port")
        config.set_option("server.port", 8650)
        self.loop = asyncio.new_event_loop()

    def tearDown(self) -> None:
        """Tear down test fixtures."""
        Runtime._instance = None
        config.set_option("server.port", self.original_port)
        self.loop.close()

    @pytest.fixture(autouse=True)
    def setup_and_teardown(self) -> None:
        """Pytest fixture for setup and teardown."""
        self.setUp()
        yield
        self.tearDown()

    def _create_server(self) -> Server:
        """Create a Server instance for testing."""
        server = Server("mock/script/path", is_hello=False)
        server._runtime._eventloop = self.loop
        return server

    def _run_async(self, coro: Coroutine[Any, Any, None]) -> None:
        """Run an async coroutine in the test event loop."""
        self.loop.run_until_complete(coro)

    @patch_config_options(
        {"server.sslCertFile": "/tmp/cert.pem", "server.sslKeyFile": None}
    )
    def test_exits_when_only_cert_file_set(self) -> None:
        """Test that server exits when only sslCertFile is set without sslKeyFile."""
        server = self._create_server()

        with pytest.raises(SystemExit):
            self._run_async(server.start())

    @patch_config_options(
        {"server.sslCertFile": None, "server.sslKeyFile": "/tmp/key.pem"}
    )
    def test_exits_when_only_key_file_set(self) -> None:
        """Test that server exits when only sslKeyFile is set without sslCertFile."""
        server = self._create_server()

        with pytest.raises(SystemExit):
            self._run_async(server.start())

    @patch_config_options({"server.sslCertFile": None, "server.sslKeyFile": None})
    def test_no_ssl_when_neither_option_set(self) -> None:
        """Test that server starts without SSL when neither option is set."""
        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Config") as uvicorn_config_cls,
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

            # Verify uvicorn.Config was called with ssl_certfile=None, ssl_keyfile=None
            uvicorn_config_cls.assert_called_once()
            call_kwargs = uvicorn_config_cls.call_args[1]
            assert call_kwargs["ssl_certfile"] is None
            assert call_kwargs["ssl_keyfile"] is None

    @patch_config_options(
        {"server.sslCertFile": "/tmp/cert.pem", "server.sslKeyFile": "/tmp/key.pem"}
    )
    def test_ssl_options_passed_to_uvicorn(self) -> None:
        """Test that SSL options are passed to uvicorn when both are set."""
        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Config") as uvicorn_config_cls,
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

            # Verify uvicorn.Config was called with the correct SSL options
            uvicorn_config_cls.assert_called_once()
            call_kwargs = uvicorn_config_cls.call_args[1]
            assert call_kwargs["ssl_certfile"] == "/tmp/cert.pem"
            assert call_kwargs["ssl_keyfile"] == "/tmp/key.pem"


class TestStartStarletteServer:
    """Integration tests for the Server.start() method."""

    def setUp(self) -> None:
        """Set up test fixtures."""
        Runtime._instance = None
        self.original_port = config.get_option("server.port")
        config.set_option("server.port", 8600)
        self.loop = asyncio.new_event_loop()

    def tearDown(self) -> None:
        """Tear down test fixtures."""
        Runtime._instance = None
        config.set_option("server.port", self.original_port)
        self.loop.close()

    @pytest.fixture(autouse=True)
    def setup_and_teardown(self) -> None:
        """Pytest fixture for setup and teardown."""

        self.setUp()
        yield
        self.tearDown()

    def _create_server(self) -> Server:
        """Create a Server instance for testing."""

        server = Server("mock/script/path", is_hello=False)
        server._runtime._eventloop = self.loop
        return server

    def _run_async(self, coro: Coroutine[Any, Any, None]) -> None:
        """Run an async coroutine in the test event loop."""

        self.loop.run_until_complete(coro)

    def test_retries_on_port_in_use(self) -> None:
        """Test that server retries the next port when the first is busy."""

        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                side_effect=[OSError(errno.EADDRINUSE, "busy"), mock_socket],
            ) as bind_socket,
            patch(
                "streamlit.web.server.starlette.starlette_server._is_port_manually_set",
                return_value=False,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

        assert bind_socket.call_count == 2
        uvicorn_instance.startup.assert_awaited_once()
        assert config.get_option("server.port") == 8601

    def test_honors_manual_port_setting(self) -> None:
        """Test that server exits when manual port is busy."""

        server = self._create_server()

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                side_effect=OSError(errno.EADDRINUSE, "busy"),
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._is_port_manually_set",
                return_value=True,
            ),
        ):
            with pytest.raises(SystemExit):
                self._run_async(server.start())

    def test_raises_on_max_retries_exceeded(self) -> None:
        """Test that RetriesExceededError is raised after max retries."""

        server = self._create_server()

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                side_effect=OSError(errno.EADDRINUSE, "busy"),
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._is_port_manually_set",
                return_value=False,
            ),
        ):
            with pytest.raises(RetriesExceededError):
                self._run_async(server.start())

    def test_raises_on_unix_socket(self) -> None:
        """Test that RuntimeError is raised for Unix socket addresses."""

        server = self._create_server()

        with patch_config_options({"server.address": "unix:///tmp/streamlit.sock"}):
            with pytest.raises(RuntimeError, match="Unix sockets are not supported"):
                self._run_async(server.start())

    def test_retries_on_permission_denied(self) -> None:
        """Test that server retries on EACCES (permission denied) errors.

        On Windows, system-reserved ports return EACCES instead of EADDRINUSE.
        See: https://github.com/streamlit/streamlit/issues/13521
        """
        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                side_effect=[OSError(errno.EACCES, "permission denied"), mock_socket],
            ) as bind_socket,
            patch(
                "streamlit.web.server.starlette.starlette_server._is_port_manually_set",
                return_value=False,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

        assert bind_socket.call_count == 2
        uvicorn_instance.startup.assert_awaited_once()
        assert config.get_option("server.port") == 8601

    def test_propagates_non_retryable_errors(self) -> None:
        """Test that non-retryable errors (not EADDRINUSE/EACCES) are propagated."""
        server = self._create_server()

        with patch(
            "streamlit.web.server.starlette.starlette_server._bind_socket",
            side_effect=OSError(errno.ENOENT, "no such file"),
        ):
            with pytest.raises(OSError, match="no such file") as exc_info:
                self._run_async(server.start())

            assert exc_info.value.errno == errno.ENOENT

    def test_uses_default_bind_address_when_not_configured(self) -> None:
        """Test that the default address binds dual-stack when possible."""

        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch("socket.has_ipv6", True),
            patch("streamlit.config.is_manually_set", return_value=False),
            patch_config_options({"server.address": None}),
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ) as bind_socket,
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

        bind_socket.assert_called_once()
        call_args = bind_socket.call_args[0]
        assert call_args[0] == "::"

    def test_updates_uvicorn_host_after_default_bind_fallback(self) -> None:
        """Test that uvicorn logs/config reflect the fallback address."""

        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch("socket.has_ipv6", True),
            patch("streamlit.config.is_manually_set", return_value=False),
            patch_config_options({"server.address": None}),
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                side_effect=[
                    OSError(errno.EAFNOSUPPORT, "Address family not supported"),
                    mock_socket,
                ],
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

        uvicorn_config = uvicorn_server_cls.call_args[0][0]
        assert uvicorn_config.host == "0.0.0.0"

    def test_uses_configured_address(self) -> None:
        """Test that configured address is used."""

        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch_config_options({"server.address": "192.168.1.100"}),
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ) as bind_socket,
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

        bind_socket.assert_called_once()
        call_args = bind_socket.call_args[0]
        assert call_args[0] == "192.168.1.100"


class TestDynamicPort:
    """Tests for server.port=0 (ephemeral port) support in UvicornServer."""

    def setUp(self) -> None:
        """Set up test fixtures."""
        Runtime._instance = None
        self.original_port = config.get_option("server.port")
        config.set_option("server.port", 0)
        self.loop = asyncio.new_event_loop()

    def tearDown(self) -> None:
        """Tear down test fixtures."""
        Runtime._instance = None
        config.set_option("server.port", self.original_port)
        self.loop.close()

    @pytest.fixture(autouse=True)
    def setup_and_teardown(self) -> None:
        """Pytest fixture for setup and teardown."""
        self.setUp()
        yield
        self.tearDown()

    def _create_server(self) -> Server:
        """Create a Server instance for testing."""
        server = Server("mock/script/path", is_hello=False)
        server._runtime._eventloop = self.loop
        return server

    def _run_async(self, coro: Coroutine[Any, Any, None]) -> None:
        """Run an async coroutine in the test event loop."""
        self.loop.run_until_complete(coro)

    def test_updates_config_port_when_binding_to_zero(self) -> None:
        """Test that config is updated with the actual port when port=0."""
        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)
        mock_socket.getsockname.return_value = ("127.0.0.1", 54321)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

        assert config.get_option("server.port") == 54321
        uvicorn_config = uvicorn_server_cls.call_args[0][0]
        assert uvicorn_config.port == 54321

    def test_does_not_call_getsockname_for_nonzero_port(self) -> None:
        """Test that getsockname is not called when a specific port is configured."""
        config.set_option("server.port", 8501)
        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

        mock_socket.getsockname.assert_not_called()
        assert config.get_option("server.port") == 8501


class TestServerLifecycle:
    """Tests for server lifecycle behavior required by bootstrap.

    These tests verify that the Starlette server correctly implements
    the lifecycle semantics that bootstrap.py depends on:
    - start() returns after server is ready (doesn't block forever)
    - stop() signals graceful shutdown
    - stopped property completes after shutdown
    """

    def setUp(self) -> None:
        """Set up test fixtures."""
        Runtime._instance = None
        self.original_port = config.get_option("server.port")
        config.set_option("server.port", 8700)
        self.loop = asyncio.new_event_loop()

    def tearDown(self) -> None:
        """Tear down test fixtures."""
        Runtime._instance = None
        config.set_option("server.port", self.original_port)
        self.loop.close()

    @pytest.fixture(autouse=True)
    def setup_and_teardown(self) -> None:
        """Pytest fixture for setup and teardown."""
        self.setUp()
        yield
        self.tearDown()

    def _create_server(self) -> Server:
        """Create a Server instance for testing."""
        server = Server("mock/script/path", is_hello=False)
        server._runtime._eventloop = self.loop
        return server

    def _run_async(self, coro: Coroutine[Any, Any, None]) -> None:
        """Run an async coroutine in the test event loop."""
        self.loop.run_until_complete(coro)

    def test_start_returns_after_server_ready(self) -> None:
        """Test that start() returns after server is ready, not after shutdown.

        This is critical for bootstrap.py which expects to run _on_server_start()
        and set up signal handlers after start() returns.
        """
        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)
        start_returned = False

        async def verify_start_returns() -> None:
            nonlocal start_returned
            await server.start()
            # If we get here, start() returned (didn't block forever)
            start_returned = True

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(verify_start_returns())

        assert start_returned, "start() should return after server is ready"
        uvicorn_instance.startup.assert_awaited_once()

    def test_stop_signals_server_shutdown(self) -> None:
        """Test that stop() signals the uvicorn server to exit."""
        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

            # Verify server is stored and can be stopped
            assert server._starlette_server is not None
            server.stop()

            # Verify should_exit was set to True
            assert uvicorn_instance.should_exit is True

    def test_stopped_property_returns_awaitable(self) -> None:
        """Test that stopped property returns an awaitable for Starlette mode."""
        import inspect

        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

            # Verify stopped returns an awaitable
            stopped = server.stopped
            assert stopped is not None
            # Should be a coroutine or awaitable
            assert inspect.iscoroutine(stopped) or hasattr(stopped, "__await__")

            # Close the coroutine to avoid warning
            if inspect.iscoroutine(stopped):
                stopped.close()

    def test_starlette_server_stored_on_server_instance(self) -> None:
        """Test that StarletteServer is stored on Server instance, not global."""
        server1 = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.main_loop = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False
            uvicorn_server_cls.return_value = uvicorn_instance

            # Before start, _starlette_server should be None
            assert server1._starlette_server is None

            self._run_async(server1.start())

            # After start, _starlette_server should be set
            assert server1._starlette_server is not None

            # Verify it's instance-specific (not a module global)
            from streamlit.web.server.starlette.starlette_server import UvicornServer

            assert isinstance(server1._starlette_server, UvicornServer)

    def test_raises_on_startup_failure(self) -> None:
        """Test that RuntimeError is raised when uvicorn startup fails."""
        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            # Simulate startup failure by setting should_exit to True after startup
            uvicorn_instance.should_exit = True
            uvicorn_server_cls.return_value = uvicorn_instance

            with pytest.raises(RuntimeError, match="Server startup failed"):
                self._run_async(server.start())

    def test_stopped_event_set_after_main_loop_completes(self) -> None:
        """Test that stopped event is set after the server main loop completes."""
        from streamlit.web.server.starlette.starlette_server import UvicornServer

        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.startup = AsyncMock()
            uvicorn_instance.shutdown = AsyncMock()
            uvicorn_instance.should_exit = False

            # Make main_loop complete immediately
            uvicorn_instance.main_loop = AsyncMock(return_value=None)
            uvicorn_server_cls.return_value = uvicorn_instance

            self._run_async(server.start())

            starlette_server: UvicornServer = server._starlette_server  # type: ignore
            assert starlette_server is not None

            # Give the background task time to complete
            self._run_async(asyncio.sleep(0.1))

            # The stopped event should be set after main_loop completes
            assert starlette_server.stopped.is_set()

    def test_no_deadlock_on_task_cancellation(self) -> None:
        """Test that start() doesn't deadlock if task is cancelled during startup.

        This tests a fix for a potential deadlock where CancelledError (which is
        a BaseException, not Exception) would bypass the exception handler that
        sets startup_complete, causing start() to hang forever on await
        startup_complete.wait().

        The fix ensures startup_complete is set in the finally block.
        """
        from streamlit.web.server.starlette.starlette_server import UvicornServer

        server = self._create_server()
        mock_socket = mock.MagicMock(spec=socket.socket)

        async def test_cancellation() -> None:
            with (
                patch(
                    "streamlit.web.server.starlette.starlette_server._bind_socket",
                    return_value=mock_socket,
                ),
                patch("uvicorn.Server") as uvicorn_server_cls,
            ):
                uvicorn_instance = mock.MagicMock()
                uvicorn_instance.shutdown = AsyncMock()
                uvicorn_instance.should_exit = False

                # Make startup raise CancelledError to simulate task cancellation
                uvicorn_instance.startup = AsyncMock(
                    side_effect=asyncio.CancelledError()
                )
                uvicorn_server_cls.return_value = uvicorn_instance

                starlette_server = UvicornServer(server._runtime)

                # This should raise CancelledError, not deadlock
                with pytest.raises(asyncio.CancelledError):
                    await asyncio.wait_for(starlette_server.start(), timeout=2.0)

                # The stopped event should still be set (cleanup happened)
                assert starlette_server.stopped.is_set()

        self._run_async(test_cancellation())


class TestUvicornRunner:
    """Tests for UvicornRunner class (sync blocking runner for st.App mode)."""

    @pytest.fixture(autouse=True)
    def _mock_print_url(self) -> Iterator[mock.MagicMock]:
        """Avoid real URL/network probing in runner unit tests."""
        with patch("streamlit.web.bootstrap._print_url") as print_url:
            yield print_url

    @pytest.fixture(autouse=True)
    def _mock_skills_tip(self) -> Iterator[mock.MagicMock]:
        """Keep the startup skills tip (and its home-dir scan) out of runner tests."""
        with patch("streamlit.web.bootstrap._maybe_print_skills_recommendation") as tip:
            yield tip

    def test_run_starts_uvicorn_server_with_bound_socket(
        self, _mock_print_url: mock.MagicMock, _mock_skills_tip: mock.MagicMock
    ) -> None:
        """Test that run() starts uvicorn with a Streamlit-bound socket."""
        mock_socket = mock.MagicMock(spec=socket.socket)

        async def asgi_app(_scope: object, _receive: object, _send: object) -> None:
            pass

        with (
            patch("socket.has_ipv6", True),
            patch("streamlit.config.is_manually_set", return_value=False),
            patch_config_options({"server.address": None, "server.port": 8502}),
            patch(
                "streamlit.web.server.starlette.starlette_server._get_uvicorn_config_kwargs",
                return_value={"ssl_certfile": None, "ssl_keyfile": None},
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ) as bind_socket,
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_server_cls.return_value = uvicorn_instance

            runner = UvicornRunner(asgi_app)
            runner.run()

            bind_socket.assert_called_once()
            assert bind_socket.call_args[0][0] == "::"
            assert bind_socket.call_args[0][1] == 8502
            uvicorn_config = uvicorn_server_cls.call_args[0][0]
            assert uvicorn_config.app is asgi_app
            assert uvicorn_config.host == "::"
            assert uvicorn_config.port == 8502
            _mock_print_url.assert_called_once_with(is_running_hello=False)
            # st.App launchers print the same startup tip as `streamlit run`.
            _mock_skills_tip.assert_called_once_with()
            uvicorn_instance.run.assert_called_once_with(sockets=[mock_socket])
            mock_socket.close.assert_called_once()

    def test_run_preserves_manually_configured_ipv4_wildcard_address(self) -> None:
        """Test that explicit 0.0.0.0 remains an IPv4-only bind."""
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch("socket.has_ipv6", True),
            patch("streamlit.config.is_manually_set", return_value=True),
            patch_config_options({"server.address": "0.0.0.0", "server.port": 8502}),
            patch(
                "streamlit.web.server.starlette.starlette_server._get_uvicorn_config_kwargs",
                return_value={},
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ) as bind_socket,
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_server_cls.return_value = uvicorn_instance

            runner = UvicornRunner("myapp:app")
            runner.run()

        assert bind_socket.call_args[0][0] == "0.0.0.0"
        uvicorn_config = uvicorn_server_cls.call_args[0][0]
        assert uvicorn_config.host == "0.0.0.0"

    def test_run_updates_uvicorn_host_after_default_bind_fallback(self) -> None:
        """Test that uvicorn runner config reflects the fallback address."""
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch("socket.has_ipv6", True),
            patch("streamlit.config.is_manually_set", return_value=False),
            patch_config_options({"server.address": None, "server.port": 8502}),
            patch(
                "streamlit.web.server.starlette.starlette_server._get_uvicorn_config_kwargs",
                return_value={},
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                side_effect=[
                    OSError(errno.EAFNOSUPPORT, "Address family not supported"),
                    mock_socket,
                ],
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_server_cls.return_value = uvicorn_instance

            runner = UvicornRunner("myapp:app")
            runner.run()

        uvicorn_config = uvicorn_server_cls.call_args[0][0]
        assert uvicorn_config.host == "0.0.0.0"
        uvicorn_instance.run.assert_called_once_with(sockets=[mock_socket])
        mock_socket.close.assert_called_once()

    def test_run_retries_on_port_in_use(self) -> None:
        """Test that run() retries on EADDRINUSE."""
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch_config_options({"server.address": "127.0.0.1", "server.port": 8501}),
            patch(
                "streamlit.web.server.starlette.starlette_server._get_uvicorn_config_kwargs",
                return_value={},
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._is_port_manually_set",
                return_value=False,
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                side_effect=[
                    OSError(errno.EADDRINUSE, "Address already in use"),
                    mock_socket,
                ],
            ) as bind_socket,
            patch("uvicorn.Server") as uvicorn_server_cls,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_server_cls.return_value = uvicorn_instance

            runner = UvicornRunner("myapp:app")
            runner.run()

            assert bind_socket.call_count == 2
            assert bind_socket.call_args_list[0][0][1] == 8501
            assert bind_socket.call_args_list[1][0][1] == 8502
            uvicorn_instance.run.assert_called_once_with(sockets=[mock_socket])

    def test_run_exits_when_server_does_not_start(self) -> None:
        """Test that run() exits if uvicorn returns without starting."""
        mock_socket = mock.MagicMock(spec=socket.socket)

        with (
            patch_config_options({"server.address": "127.0.0.1", "server.port": 8501}),
            patch(
                "streamlit.web.server.starlette.starlette_server._get_uvicorn_config_kwargs",
                return_value={},
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                return_value=mock_socket,
            ),
            patch("uvicorn.Server") as uvicorn_server_cls,
            pytest.raises(SystemExit) as exc_info,
        ):
            uvicorn_instance = mock.MagicMock()
            uvicorn_instance.started = False
            uvicorn_server_cls.return_value = uvicorn_instance

            runner = UvicornRunner("myapp:app")
            runner.run()

        assert exc_info.value.code == _UVICORN_STARTUP_FAILURE_EXIT_CODE
        mock_socket.close.assert_called_once()

    def test_run_exits_when_port_manually_set_and_unavailable(self) -> None:
        """Test that run() exits when port is manually set and unavailable."""
        with (
            patch_config_options({"server.address": "127.0.0.1", "server.port": 8501}),
            patch(
                "streamlit.web.server.starlette.starlette_server._get_uvicorn_config_kwargs",
                return_value={},
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._is_port_manually_set",
                return_value=True,
            ),
            patch(
                "streamlit.web.server.starlette.starlette_server._bind_socket",
                side_effect=OSError(errno.EADDRINUSE, "Address already in use"),
            ),
            pytest.raises(SystemExit),
        ):
            runner = UvicornRunner("myapp:app")
            runner.run()

    def test_run_rejects_unix_sockets(self) -> None:
        """Test that run() raises for Unix socket addresses."""
        with (
            patch_config_options({"server.address": "unix://test.sock"}),
            patch(
                "streamlit.web.server.starlette.starlette_server._get_uvicorn_config_kwargs",
                return_value={},
            ),
        ):
            runner = UvicornRunner("myapp:app")
            with pytest.raises(RuntimeError, match="Unix sockets are not supported"):
                runner.run()


@pytest.fixture
def runner_env() -> Iterator[mock.MagicMock]:
    """Isolate UvicornRunner from startup output, uvicorn kwargs, and config writes.

    Yields the mock that replaces ``config.set_option`` so tests can assert on
    port updates without leaking them into other tests.
    """
    with (
        patch("streamlit.web.bootstrap._print_url"),
        patch("streamlit.web.bootstrap._maybe_print_skills_recommendation"),
        patch(
            "streamlit.web.server.starlette.starlette_server._get_uvicorn_config_kwargs",
            return_value={},
        ),
        patch.object(config, "set_option") as mock_set_option,
    ):
        yield mock_set_option


@patch_config_options({"server.address": "127.0.0.1", "server.port": 0})
def test_uvicorn_runner_uses_os_assigned_port_for_port_zero(
    runner_env: mock.MagicMock,
) -> None:
    """With server.port=0, the runner stores the port the OS assigned."""
    mock_socket = mock.MagicMock(spec=socket.socket)
    mock_socket.getsockname.return_value = ("127.0.0.1", 54321)

    with (
        patch(
            "streamlit.web.server.starlette.starlette_server._bind_socket",
            return_value=mock_socket,
        ),
        patch("uvicorn.Server") as uvicorn_server_cls,
    ):
        UvicornRunner("myapp:app").run()

    uvicorn_config = uvicorn_server_cls.call_args[0][0]
    assert uvicorn_config.port == 54321
    runner_env.assert_called_once_with(
        "server.port", 54321, ConfigOption.STREAMLIT_DEFINITION
    )


@patch_config_options({"server.address": "127.0.0.1", "server.port": 8501})
def test_uvicorn_runner_exits_when_no_free_port_found(
    runner_env: mock.MagicMock,
) -> None:
    """The runner logs an error and exits once every retry port is busy."""
    with (
        patch(
            "streamlit.web.server.starlette.starlette_server._is_port_manually_set",
            return_value=False,
        ),
        patch(
            "streamlit.web.server.starlette.starlette_server._bind_socket",
            side_effect=OSError(errno.EADDRINUSE, "Address already in use"),
        ) as bind_socket,
        patch("uvicorn.Config"),
        patch("streamlit.web.server.starlette.starlette_server._LOGGER") as mock_logger,
        pytest.raises(SystemExit) as exc_info,
    ):
        UvicornRunner("myapp:app").run()

    assert exc_info.value.code == 1
    assert bind_socket.call_count == MAX_PORT_SEARCH_RETRIES + 1
    mock_logger.error.assert_called_once()
    assert "unable to find a free port" in mock_logger.error.call_args[0][0]


@patch_config_options({"server.address": "127.0.0.1", "server.port": 8501})
def test_uvicorn_runner_propagates_non_retryable_bind_errors(
    runner_env: mock.MagicMock,
) -> None:
    """Bind errors other than a busy or reserved port are raised without retrying."""
    with (
        patch(
            "streamlit.web.server.starlette.starlette_server._bind_socket",
            side_effect=OSError(errno.EADDRNOTAVAIL, "Cannot assign address"),
        ) as bind_socket,
        pytest.raises(OSError, match="Cannot assign address") as exc_info,
    ):
        UvicornRunner("myapp:app").run()

    assert exc_info.value.errno == errno.EADDRNOTAVAIL
    bind_socket.assert_called_once()


class TestServerProperties:
    """Lightweight Server helpers that do not require a live uvicorn bind."""

    @pytest.fixture(autouse=True)
    def _isolate_runtime(self) -> Iterator[None]:
        """Reset the Runtime singleton and skip component file watching."""
        Runtime._instance = None
        with patch.object(BidiComponentManager, "discover_and_register_components"):
            yield
        runtime = Runtime._instance
        if runtime is not None:
            runtime.bidi_component_registry.stop_file_watching()
        Runtime._instance = None

    def test_repr_includes_class_name(self) -> None:
        """repr() includes the class name."""
        server = Server("mock/script/path", is_hello=False)
        assert "Server" in repr(server)

    def test_browser_is_connected_is_false_before_sessions(self) -> None:
        """No connected sessions means the browser is not connected."""
        server = Server("mock/script/path", is_hello=False)
        assert server.browser_is_connected is False

    def test_is_running_hello_when_script_is_hello_app(self) -> None:
        """Hello detection matches the hello app script path."""
        from streamlit.hello import streamlit_app

        hello_server = Server(streamlit_app.__file__, is_hello=False)
        assert hello_server.is_running_hello is True

    def test_is_running_hello_ignores_is_hello_flag(self) -> None:
        """The is_hello constructor flag does not control is_running_hello."""
        other_server = Server("mock/script/path", is_hello=True)
        assert other_server.is_running_hello is False

    def test_stop_without_starlette_server_stops_runtime(self) -> None:
        """If uvicorn was never started, stop() still shuts down the runtime."""
        server = Server("mock/script/path", is_hello=False)
        with patch.object(server._runtime, "stop") as mock_stop:
            server.stop()
            mock_stop.assert_called_once()


@patch_config_options(
    {
        "server.baseUrlPath": "",
        "global.developmentMode": False,
        "server.enableXsrfProtection": False,
        "server.sslCertFile": None,
        "server.sslKeyFile": None,
        "server.websocketPingInterval": None,
        "server.enableWebsocketCompression": True,
    }
)
def test_mounted_asgi_app_receives_separate_websocket_subprotocols(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Smoke-test that a mounted ASGI WebSocket app receives split subprotocols.

    Exercises `st.App` served with Streamlit's uvicorn config over a live
    WebSocket connection.
    """
    script = tmp_path / "page.py"
    script.write_text('import streamlit as st\nst.write("Hello")\n')

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>test</html>")
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))
    # Snapshot module-level config state so monkeypatch restores it after st.App mutates it.
    monkeypatch.setattr(config, "_server_mode", config._server_mode)
    monkeypatch.setattr(config, "_main_script_path", config._main_script_path)
    monkeypatch.setattr(
        BidiComponentManager,
        "discover_and_register_components",
        lambda _self: None,
    )

    received_subprotocols: list[str] = []

    async def subprotocol_recording_asgi(
        scope: Scope, receive: Receive, send: Send
    ) -> None:
        if scope["type"] != "websocket":
            return
        event = await receive()
        assert event["type"] == "websocket.connect"
        received_subprotocols.extend(scope.get("subprotocols", []))
        await send({"type": "websocket.accept", "subprotocol": "bokeh"})
        await send({"type": "websocket.close", "code": 1000})

    app = st.App(script, routes=[Mount("/sub", app=subprotocol_recording_asgi)])

    async def run_server_and_connect() -> str | None:
        sock = _bind_socket("127.0.0.1", 0, 100)
        port = sock.getsockname()[1]
        uvicorn_config = uvicorn.Config(
            app,
            host="127.0.0.1",
            port=port,
            **_get_uvicorn_config_kwargs(),
        )
        server = uvicorn.Server(uvicorn_config)
        started = False
        try:
            # Initialize config and lifespan manually since startup() bypasses _serve().
            if not server.config.loaded:
                server.config.load()
            server.lifespan = server.config.lifespan_class(server.config)
            await server.startup(sockets=[sock])
            started = True
            assert not server.should_exit

            async with websockets.connect(
                f"ws://127.0.0.1:{port}/sub/ws",
                subprotocols=[Subprotocol("bokeh"), Subprotocol("token123")],
                open_timeout=5,
            ) as ws:
                await asyncio.wait_for(ws.wait_closed(), timeout=5)
                return ws.subprotocol
        finally:
            if started:
                await server.shutdown(sockets=[sock])
            if Runtime._instance is not None:
                Runtime._instance.bidi_component_registry.stop_file_watching()
                await asyncio.wait_for(Runtime._instance.stopped, timeout=5)
            sock.close()

    Runtime._instance = None
    try:
        negotiated = asyncio.run(run_server_and_connect())
    finally:
        Runtime._instance = None

    assert negotiated == "bokeh"
    assert received_subprotocols == ["bokeh", "token123"]
