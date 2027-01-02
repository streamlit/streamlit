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

"""Unit tests for starlette_routes module."""

from __future__ import annotations

import asyncio
import os
import string
import time
from email.message import EmailMessage
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request as StarletteRequest
from starlette.responses import Response
from starlette.testclient import TestClient

from streamlit.runtime.media_file_storage import MediaFileKind
from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
from streamlit.runtime.stats import CACHE_MEMORY_FAMILY, CacheStat
from streamlit.web.server.starlette.starlette_routes import (
    _ensure_xsrf_cookie,
    _ExpensiveStatsCache,
    _set_cors_headers,
    _set_unquoted_cookie,
    _stats_to_proto,
    _stats_to_text,
    _with_base,
    create_app_static_serving_routes,
    create_bidi_component_routes,
    create_component_routes,
    create_health_routes,
    create_media_routes,
    create_metrics_routes,
    create_script_health_routes,
    create_upload_routes,
)
from streamlit.web.server.starlette.starlette_server_config import XSRF_COOKIE_NAME
from tests.testutil import patch_config_options

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from starlette.routing import BaseRoute
    from starlette.types import Message, Scope


def _client_for(routes: list[BaseRoute]) -> TestClient:
    """Build a TestClient serving only the given routes."""
    return TestClient(Starlette(routes=routes))


def _content_disposition_for(filename: str) -> str:
    """Return the Content-Disposition the media endpoint emits for a download name."""
    storage = MemoryMediaFileStorage("/media")
    file_id = storage.load_and_get_id(
        b"payload", "text/plain", MediaFileKind.DOWNLOADABLE, filename
    )
    response = _client_for(create_media_routes(storage, "")).get(f"/media/{file_id}")

    assert response.status_code == 200
    return response.headers["content-disposition"]


def _filename_from_header(header: str) -> str | None:
    """Recover the filename a conforming client would read from the header."""
    message = EmailMessage()
    message["Content-Disposition"] = header
    return message.get_filename()


def _endpoint_for(routes: list[BaseRoute], method: str) -> Callable[..., Any]:
    """Return the handler of the first route that accepts the given HTTP method."""
    for route in routes:
        if method in (getattr(route, "methods", None) or set()):
            return route.endpoint  # type: ignore[attr-defined]
    raise AssertionError(f"No route found for method {method}")


def _request_with_path(path: str) -> MagicMock:
    """Return a mock request whose only path parameter is ``path``."""
    request = MagicMock()
    request.path_params = {"path": path}
    return request


def _component_registry(component_root: str | None) -> MagicMock:
    """Return a mock component registry that resolves to ``component_root``."""
    registry = MagicMock()
    registry.get_component_path.return_value = component_root
    return registry


def _bidi_manager(component_root: str | None) -> MagicMock:
    """Return a mock manager for a registered bidi component at ``component_root``."""
    manager = MagicMock()
    manager.get.return_value = object()
    manager.get_component_path.return_value = component_root
    return manager


def _upload_routes() -> list[BaseRoute]:
    """Return upload routes backed by a runtime that treats every session as active."""
    runtime = MagicMock()
    runtime.is_active_session.return_value = True
    return create_upload_routes(
        runtime, MemoryUploadedFileManager("/_stcore/upload_file"), ""
    )


def _multipart_body(
    file_bytes: bytes,
    *,
    field_name: str = "file",
    filename: str = "foo.txt",
    boundary: str = "testboundary",
) -> tuple[bytes, str]:
    """Build a minimal multipart/form-data body carrying a single file part."""
    body = b"".join(
        [
            f"--{boundary}\r\n".encode(),
            (
                f'Content-Disposition: form-data; name="{field_name}"; '
                f'filename="{filename}"\r\n'
            ).encode(),
            b"Content-Type: application/octet-stream\r\n\r\n",
            file_bytes,
            f"\r\n--{boundary}--\r\n".encode(),
        ]
    )
    return body, boundary


def _make_upload_request(
    body_messages: list[dict[str, Any]],
    *,
    boundary: str,
    session_id: str = "session123",
    file_id: str = "fileid",
    on_receive: Callable[[], None] | None = None,
) -> StarletteRequest:
    """Build a real PUT Request whose ASGI ``receive`` yields the given body
    messages one at a time (optionally invoking ``on_receive`` per call)."""
    scope = {
        "type": "http",
        "method": "PUT",
        "path": f"/_stcore/upload_file/{session_id}/{file_id}",
        "headers": [
            (b"content-type", f"multipart/form-data; boundary={boundary}".encode())
        ],
        "query_string": b"",
        "path_params": {"session_id": session_id, "file_id": file_id},
    }
    messages = iter(body_messages)

    async def receive() -> dict[str, Any]:
        if on_receive is not None:
            on_receive()
        return next(messages)

    return StarletteRequest(scope, receive)


class TestWithBase:
    """Tests for _with_base function."""

    @patch_config_options({"server.baseUrlPath": ""})
    def test_no_base_url(self) -> None:
        """Test path with no base URL configured."""
        result = _with_base("_stcore/health")

        assert result == "/_stcore/health"

    @patch_config_options({"server.baseUrlPath": ""})
    def test_no_base_url_with_leading_slash(self) -> None:
        """Test path with leading slash and no base URL."""
        result = _with_base("/_stcore/health")

        assert result == "/_stcore/health"

    @patch_config_options({"server.baseUrlPath": "myapp"})
    def test_with_base_url(self) -> None:
        """Test path with base URL configured."""
        result = _with_base("_stcore/health")

        assert result == "/myapp/_stcore/health"

    @patch_config_options({"server.baseUrlPath": "/myapp/"})
    def test_strips_slashes_from_base(self) -> None:
        """Test that slashes are stripped from base URL."""
        result = _with_base("_stcore/health")

        assert result == "/myapp/_stcore/health"

    @patch_config_options({"server.baseUrlPath": "shouldbeignored"})
    def test_explicit_base_url_overrides_config(self) -> None:
        """Test that explicit base_url parameter overrides config."""
        result = _with_base("_stcore/health", base_url="custom")

        assert result == "/custom/_stcore/health"

    @patch_config_options({"server.baseUrlPath": "shouldbeignored"})
    def test_explicit_empty_base_url(self) -> None:
        """Test that explicit empty base_url works."""
        result = _with_base("_stcore/health", base_url="")

        assert result == "/_stcore/health"

    @patch_config_options({"server.baseUrlPath": "fromconfig"})
    def test_explicit_none_base_url_uses_config(self) -> None:
        """Test that explicit None uses config."""
        result = _with_base("_stcore/health", base_url=None)

        assert result == "/fromconfig/_stcore/health"


class TestSetCorsHeaders:
    """Tests for _set_cors_headers function."""

    @patch_config_options({"server.enableCORS": False})
    def test_allows_all_when_cors_disabled(self) -> None:
        """Test that all origins are allowed when CORS is disabled."""

        request = MagicMock()
        response = MagicMock()
        response.headers = {}

        asyncio.run(_set_cors_headers(request, response))

        assert response.headers["Access-Control-Allow-Origin"] == "*"

    @patch_config_options({"global.developmentMode": True, "server.enableCORS": True})
    def test_allows_all_in_dev_mode(self) -> None:
        """Test that all origins are allowed in development mode."""
        request = MagicMock()
        response = MagicMock()
        response.headers = {}

        asyncio.run(_set_cors_headers(request, response))

        assert response.headers["Access-Control-Allow-Origin"] == "*"

    @patch_config_options(
        {
            "server.enableCORS": True,
            "global.developmentMode": False,
        }
    )
    def test_no_header_when_origin_not_allowed(self) -> None:
        """Test that no header is set when origin is not in allowed list."""
        request = MagicMock()
        request.headers = MagicMock()
        # This origin won't be in any allowed list by default
        request.headers.get.return_value = "http://random-untrusted-origin.com"
        response = MagicMock()
        response.headers = {}

        asyncio.run(_set_cors_headers(request, response))

        assert "Access-Control-Allow-Origin" not in response.headers

    @patch_config_options(
        {
            "server.enableCORS": True,
            "global.developmentMode": False,
        }
    )
    def test_no_header_when_no_origin(self) -> None:
        """Test that no header is set when request has no Origin header."""
        request = MagicMock()
        request.headers = MagicMock()
        request.headers.get.return_value = None
        response = MagicMock()
        response.headers = {}

        asyncio.run(_set_cors_headers(request, response))

        assert "Access-Control-Allow-Origin" not in response.headers

    @patch_config_options(
        {
            "server.enableCORS": True,
            "global.developmentMode": False,
            "server.corsAllowedOrigins": ["http://allowed.example.com"],
        }
    )
    def test_allows_configured_origin(self) -> None:
        """Test that configured allowed origins are permitted."""
        request = MagicMock()
        request.headers = MagicMock()
        request.headers.get.return_value = "http://allowed.example.com"
        response = MagicMock()
        response.headers = {}

        asyncio.run(_set_cors_headers(request, response))

        assert (
            response.headers["Access-Control-Allow-Origin"]
            == "http://allowed.example.com"
        )


class TestEnsureXsrfCookie:
    """Tests for _ensure_xsrf_cookie function."""

    @patch_config_options({"server.enableXsrfProtection": False})
    def test_no_cookie_when_xsrf_disabled(self) -> None:
        """Test that no cookie is set when XSRF protection is disabled."""
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        cookie_headers = [
            value
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 0

    @patch_config_options(
        {"server.enableXsrfProtection": True, "server.sslCertFile": None}
    )
    def test_generates_new_token_when_no_cookie(self) -> None:
        """Test that a new XSRF token is generated when no cookie exists."""
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert cookie_headers[0].startswith(f"{XSRF_COOKIE_NAME}=2|")
        assert "SameSite=Lax" in cookie_headers[0]
        assert "Secure" not in cookie_headers[0]

    @patch_config_options(
        {"server.enableXsrfProtection": True, "server.sslCertFile": "/path/to/cert"}
    )
    def test_sets_secure_flag_with_ssl(self) -> None:
        """Test that Secure flag is added when SSL is configured."""
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "Secure" in cookie_headers[0]

    @patch_config_options(
        {"server.enableXsrfProtection": True, "server.sslCertFile": None}
    )
    @patch(
        "streamlit.web.server.starlette.starlette_routes.starlette_app_utils.decode_xsrf_token_string"
    )
    @patch(
        "streamlit.web.server.starlette.starlette_routes.starlette_app_utils.generate_xsrf_token_string"
    )
    def test_preserves_existing_token(
        self, mock_generate: MagicMock, mock_decode: MagicMock
    ) -> None:
        """Test that existing token bytes and timestamp are preserved."""
        existing_token = b"existing_token_bytes"
        existing_timestamp = 1234567890
        mock_decode.return_value = (existing_token, existing_timestamp)
        mock_generate.return_value = "2|mocked|token|1234567890"

        request = MagicMock()
        request.cookies = {XSRF_COOKIE_NAME: "existing_cookie_value"}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        mock_decode.assert_called_once_with("existing_cookie_value")
        mock_generate.assert_called_once_with(existing_token, existing_timestamp)

    @patch_config_options(
        {
            "server.enableXsrfProtection": True,
            "server.sslCertFile": None,
            "server.xsrfCookieSameSite": "none",
        }
    )
    def test_same_site_none_forces_secure(self) -> None:
        """SameSite=None must force the Secure flag even without SSL configured.

        Browsers reject ``SameSite=None`` cookies that are not also ``Secure``,
        so omitting Secure here would silently break cross-origin embedding.
        """
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "SameSite=None" in cookie_headers[0]
        assert "Secure" in cookie_headers[0]

    @patch_config_options(
        {
            "server.enableXsrfProtection": True,
            "server.sslCertFile": "/path/to/cert",
            "server.xsrfCookieSameSite": "none",
        }
    )
    def test_same_site_none_with_ssl_is_secure(self) -> None:
        """SameSite=None combined with SSL still yields a single Secure flag."""
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "SameSite=None" in cookie_headers[0]
        assert cookie_headers[0].count("Secure") == 1

    @patch_config_options(
        {
            "server.enableXsrfProtection": True,
            "server.sslCertFile": None,
            "server.xsrfCookieSameSite": "strict",
        }
    )
    def test_same_site_strict_does_not_force_secure(self) -> None:
        """SameSite=Strict is reflected in the cookie without forcing Secure."""
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "SameSite=Strict" in cookie_headers[0]
        assert "Secure" not in cookie_headers[0]

    @patch_config_options(
        {
            "server.enableXsrfProtection": True,
            "server.sslCertFile": None,
            "server.xsrfCookieSameSite": None,
        }
    )
    def test_non_string_same_site_falls_back_to_lax(self) -> None:
        """A non-string SameSite value falls back to Lax without forcing Secure.

        This guards against a None config (e.g. TOML null) being coerced into
        SameSite=None with a forced Secure flag.
        """
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "SameSite=Lax" in cookie_headers[0]
        assert "Secure" not in cookie_headers[0]

    @patch_config_options(
        {
            "server.enableXsrfProtection": True,
            "server.sslCertFile": None,
            "server.xsrfCookieSameSite": "none",
            "server.xsrfCookiePartitioned": True,
        }
    )
    def test_partitioned_adds_attribute_and_secure(self) -> None:
        """The Partitioned attribute is added, together with Secure."""
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "SameSite=None" in cookie_headers[0]
        assert "Secure" in cookie_headers[0]
        assert cookie_headers[0].endswith("; Partitioned")

    @patch_config_options(
        {
            "server.enableXsrfProtection": True,
            "server.sslCertFile": None,
            "server.xsrfCookieSameSite": "none",
        }
    )
    def test_partitioned_is_off_by_default(self) -> None:
        """Without the option, the cookie is not partitioned."""
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "Partitioned" not in cookie_headers[0]

    @patch_config_options(
        {
            "server.enableXsrfProtection": False,
            "server.xsrfCookieSameSite": "none",
            "server.xsrfCookiePartitioned": True,
        }
    )
    def test_partitioned_does_not_set_cookie_when_xsrf_disabled(self) -> None:
        """Partitioned does not cause a cookie to be set when XSRF is off."""
        request = MagicMock()
        request.cookies = {}
        response = Response()

        _ensure_xsrf_cookie(request, response)

        assert not [
            name for name, _ in response.raw_headers if name.lower() == b"set-cookie"
        ]


class TestSetUnquotedCookie:
    """Tests for _set_unquoted_cookie function."""

    def test_sets_partitioned_attribute(self) -> None:
        """Partitioned is appended after Secure when requested."""

        response = Response()

        _set_unquoted_cookie(
            response,
            "test_cookie",
            "value",
            same_site="None",
            secure=True,
            partitioned=True,
        )

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert cookie_headers == [
            "test_cookie=value; Path=/; SameSite=None; Secure; Partitioned"
        ]

    def test_partitioned_without_secure_raises(self) -> None:
        """Browsers drop a non-Secure partitioned cookie, so refuse to emit one."""

        response = Response()

        with pytest.raises(ValueError, match="must also be Secure"):
            _set_unquoted_cookie(
                response, "test_cookie", "value", secure=False, partitioned=True
            )

    def test_sets_cookie_without_quoting(self) -> None:
        """Test that cookie value is set without URL encoding or quoting."""

        response = Response()
        cookie_value = "2|abcd1234|efgh5678|1234567890"

        _set_unquoted_cookie(response, "test_cookie", cookie_value, secure=False)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert cookie_headers[0].startswith(f"test_cookie={cookie_value};")
        assert "Path=/" in cookie_headers[0]
        assert "SameSite=Lax" in cookie_headers[0]
        assert "Secure" not in cookie_headers[0]

    def test_sets_custom_same_site(self) -> None:
        """A custom SameSite value is reflected in the Set-Cookie header."""

        response = Response()

        _set_unquoted_cookie(
            response, "test_cookie", "value", same_site="None", secure=True
        )

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "SameSite=None" in cookie_headers[0]
        assert "Secure" in cookie_headers[0]

    def test_sets_secure_flag_when_requested(self) -> None:
        """Test that Secure flag is added when secure=True."""

        response = Response()

        _set_unquoted_cookie(response, "test_cookie", "value", secure=True)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "Secure" in cookie_headers[0]

    def test_replaces_existing_cookie_with_same_name(self) -> None:
        """Test that setting a cookie replaces any existing cookie with the same name."""

        response = Response()
        response.set_cookie("test_cookie", "old_value")

        _set_unquoted_cookie(response, "test_cookie", "new_value", secure=False)

        cookie_headers = [
            value.decode("latin-1")
            for name, value in response.raw_headers
            if name.lower() == b"set-cookie"
        ]
        assert len(cookie_headers) == 1
        assert "new_value" in cookie_headers[0]
        assert "old_value" not in cookie_headers[0]


def test_stats_to_proto_skips_empty_families() -> None:
    """Families without any stats are omitted from the generated MetricSet."""
    metric_set = _stats_to_proto({"empty_family": []})

    assert len(metric_set.metric_families) == 0


def test_stats_to_text_skips_empty_families() -> None:
    """``_stats_to_text`` omits families without stats from OpenMetrics text output."""
    text = _stats_to_text(
        {
            "empty_family": [],
            CACHE_MEMORY_FAMILY: [CacheStat("test_cache", "", 42)],
        }
    )

    assert "empty_family" not in text
    assert f"# TYPE {CACHE_MEMORY_FAMILY} gauge" in text
    assert text.endswith("# EOF\n")


@pytest.mark.anyio
async def test_expensive_stats_cache_logs_and_clears_inflight_on_error() -> None:
    """A failing stats computation logs an error, clears inflight, and allows retry."""
    expected = {CACHE_MEMORY_FAMILY: [CacheStat("test_cache", "", 42)]}
    stats_mgr = MagicMock()
    stats_mgr.get_stats.side_effect = [RuntimeError("boom"), expected]
    cache = _ExpensiveStatsCache(stats_mgr)

    with patch(
        "streamlit.web.server.starlette.starlette_routes._LOGGER"
    ) as mock_logger:
        with pytest.raises(RuntimeError, match="boom"):
            await cache.get()

    mock_logger.error.assert_called_once()
    assert mock_logger.error.call_args.args[1] == CACHE_MEMORY_FAMILY
    assert cache._inflight is None
    assert cache._result is None

    result = await cache.get()
    assert result == expected
    assert stats_mgr.get_stats.call_count == 2


@pytest.mark.anyio
async def test_expensive_stats_cache_clears_inflight_when_shared_task_cancelled() -> (
    None
):
    """Cancelling the shared inflight task clears the marker without caching or logging."""
    started = asyncio.Event()
    never = asyncio.Event()

    async def _blocking_run_in_threadpool(*_args: Any, **_kwargs: Any) -> Any:
        started.set()
        await never.wait()
        return {}

    cache = _ExpensiveStatsCache(MagicMock())

    with (
        patch(
            "starlette.concurrency.run_in_threadpool",
            side_effect=_blocking_run_in_threadpool,
        ),
        patch("streamlit.web.server.starlette.starlette_routes._LOGGER") as mock_logger,
    ):
        waiter = asyncio.create_task(cache.get())
        try:
            await asyncio.wait_for(started.wait(), timeout=1.0)

            shared_task = cache._inflight
            assert shared_task is not None
            shared_task.cancel()

            with pytest.raises(asyncio.CancelledError):
                await waiter
        finally:
            waiter.cancel()
            await asyncio.gather(waiter, return_exceptions=True)
            if cache._inflight is not None:
                cache._inflight.cancel()
                await asyncio.gather(cache._inflight, return_exceptions=True)

    assert cache._inflight is None
    assert cache._result is None
    mock_logger.error.assert_not_called()


def test_metrics_endpoint_expensive_family_only_skips_cheap_fetch() -> None:
    """Requesting only cache_memory_bytes skips querying cheap stat families."""
    runtime = MagicMock()
    runtime.stats_mgr.registered_families.return_value = [
        CACHE_MEMORY_FAMILY,
        "active_sessions",
    ]
    runtime.stats_mgr.get_stats.return_value = {
        CACHE_MEMORY_FAMILY: [CacheStat("test_cache", "", 128)]
    }

    routes = create_metrics_routes(runtime, "")
    response = _client_for(routes).get(
        f"/_stcore/metrics?families={CACHE_MEMORY_FAMILY}"
    )

    assert response.status_code == 200
    assert CACHE_MEMORY_FAMILY in response.text
    assert "active_sessions" not in response.text
    runtime.stats_mgr.get_stats.assert_called_once_with(
        family_names=[CACHE_MEMORY_FAMILY]
    )


def test_health_options_returns_no_content() -> None:
    """The health OPTIONS handler responds 204 with a no-cache header."""
    routes = create_health_routes(MagicMock(), "")
    response = _client_for(routes).options("/_stcore/health")

    assert response.status_code == 204
    assert response.headers["Cache-Control"] == "no-cache"


def test_script_health_options_returns_no_content() -> None:
    """The script-health OPTIONS handler responds 204 with a no-cache header."""
    routes = create_script_health_routes(MagicMock(), "")
    response = _client_for(routes).options("/_stcore/script-health-check")

    assert response.status_code == 204
    assert response.headers["Cache-Control"] == "no-cache"


def test_metrics_options_advertises_allowed_methods() -> None:
    """The metrics OPTIONS handler responds 204 and advertises GET/OPTIONS."""
    routes = create_metrics_routes(MagicMock(), "")
    response = _client_for(routes).options("/_stcore/metrics")

    assert response.status_code == 204
    assert response.headers["Access-Control-Allow-Methods"] == "GET, OPTIONS"
    assert response.headers["Access-Control-Allow-Headers"] == "Accept"


def test_media_endpoint_missing_file_returns_404() -> None:
    """Requesting an unknown media file yields a 404 response."""
    routes = create_media_routes(MemoryMediaFileStorage("/media"), "")
    response = _client_for(routes).get("/media/does-not-exist")

    assert response.status_code == 404


@pytest.mark.anyio
@pytest.mark.parametrize("method", ["GET", "HEAD"])
async def test_media_endpoint_sends_large_ranges_in_bounded_chunks(method: str) -> None:
    """Send large ranges in bounded chunks and omit the body for HEAD."""
    chunk_size = 64 * 1024
    content = b"".join(bytes([value]) * chunk_size for value in range(3))
    range_end = 150_000
    storage = MemoryMediaFileStorage("/media")
    file_id = storage.load_and_get_id(content, "video/mp4", MediaFileKind.MEDIA)
    app = Starlette(routes=create_media_routes(storage, ""))
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.4"},
        "method": method,
        "path": storage.get_url(file_id),
        "headers": [(b"range", f"bytes=1-{range_end}".encode())],
    }
    messages: list[Message] = []

    async def receive() -> Message:
        return {"type": "http.request"}

    async def send(message: Message) -> None:
        messages.append(message)

    await app(scope, receive, send)

    response_start, *body_messages = messages
    assert response_start["status"] == 206
    headers = dict(response_start["headers"])
    assert headers[b"content-range"] == f"bytes 1-{range_end}/{len(content)}".encode()
    assert headers[b"content-length"] == str(range_end).encode()
    assert headers[b"content-type"] == b"video/mp4"
    chunks = [message.get("body", b"") for message in body_messages]
    assert all(len(chunk) <= chunk_size for chunk in chunks)
    assert b"".join(chunks) == (content[1 : range_end + 1] if method == "GET" else b"")


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("pause_write", "max_chunks_sent"),
    [(True, 1), (False, 2)],
    ids=["paused", "unpaused"],
)
async def test_media_endpoint_stops_streaming_range_after_disconnect(
    pause_write: bool, max_chunks_sent: int
) -> None:
    """Stop sending range chunks when the client disconnects during a write."""
    storage = MemoryMediaFileStorage("/media")
    file_id = storage.load_and_get_id(
        b"x" * (256 * 1024), "video/mp4", MediaFileKind.MEDIA
    )
    app = Starlette(routes=create_media_routes(storage, ""))
    scope: Scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "method": "GET",
        "path": storage.get_url(file_id),
        "headers": [(b"range", b"bytes=1-")],
    }
    disconnected = asyncio.Event()
    write_resumed = asyncio.Event()
    chunks_sent = 0

    async def receive() -> Message:
        await disconnected.wait()
        return {"type": "http.disconnect"}

    async def send(message: Message) -> None:
        nonlocal chunks_sent
        if message["type"] == "http.response.body" and message.get("body"):
            chunks_sent += 1
            if chunks_sent == 1:
                # Uvicorn wakes receive() and resumes a paused send() in the same turn.
                loop = asyncio.get_running_loop()
                loop.call_soon(disconnected.set)
                if pause_write:
                    loop.call_soon(write_resumed.set)
                    await write_resumed.wait()

    await app(scope, receive, send)

    assert 1 <= chunks_sent <= max_chunks_sent


def test_media_endpoint_downloadable_without_filename_uses_default() -> None:
    """A downloadable file without a filename gets a generated default name."""
    storage = MemoryMediaFileStorage("/media")
    file_id = storage.load_and_get_id(
        b"payload", "text/plain", MediaFileKind.DOWNLOADABLE, None
    )
    routes = create_media_routes(storage, "")

    response = _client_for(routes).get(f"/media/{file_id}")

    assert response.status_code == 200
    assert "streamlit_download" in response.headers["content-disposition"]


@pytest.mark.parametrize(
    "filename",
    [
        # A double quote closes the quoted parameter early, so everything after it
        # becomes stray tokens. Inch marks in a name are enough to hit this.
        '5" x 7" print.jpg',
        # A backslash is the quoted-string escape character, so it silently drops.
        "a\\b.txt",
        # Latin-1 encodable but not ASCII, so it must be percent-encoded to be
        # decoded reliably.
        "café.pdf",
        # Not encodable as latin-1, so the header must carry it percent-encoded.
        "文件.txt",
        # A slash is not an RFC 5987 attr-char, so leaving it raw in the encoded form
        # truncates the name at the slash.
        "café/x.pdf",
    ],
)
def test_media_endpoint_downloadable_filename_survives_round_trip(
    filename: str,
) -> None:
    """A name unsafe in the quoted form reaches the client intact."""
    header = _content_disposition_for(filename)

    assert _filename_from_header(header) == filename
    # Pin the branch too. The round-trip alone does not: a quoted
    # `filename="café.pdf"` also recovers `café.pdf` from this parser, so without
    # this the latin-1 non-ASCII case could pass while staying on the quoted path.
    assert "filename*=utf-8''" in header


@pytest.mark.parametrize(
    "filename",
    [
        "report.pdf",
        # A space is legal inside a quoted string, so it must not force encoding.
        "quarterly report.pdf",
        # So is a semicolon: the parameter delimiter only applies outside the quotes.
        "a;b.txt",
    ],
)
def test_media_endpoint_downloadable_safe_filename_stays_quoted(
    filename: str,
) -> None:
    """A name that needs no escaping keeps the readable quoted form."""
    header = _content_disposition_for(filename)

    assert header == f'attachment; filename="{filename}"'


def test_media_endpoint_downloadable_filename_cannot_inject_headers() -> None:
    """A CR or LF in the name is encoded rather than emitted into the header."""
    filename = "a\r\nX-Evil: 1.txt"

    header = _content_disposition_for(filename)

    # The name still has to arrive intact; a header that merely looks clean because a
    # client stack split or dropped the injected line would satisfy the checks below.
    assert _filename_from_header(header) == filename
    assert "\r" not in header
    assert "\n" not in header


def test_media_options_returns_no_content() -> None:
    """The media OPTIONS handler responds 204."""
    routes = create_media_routes(MemoryMediaFileStorage("/media"), "")
    response = _client_for(routes).options("/media/anything")

    assert response.status_code == 204


def test_upload_options_advertises_allowed_methods() -> None:
    """The upload OPTIONS handler responds 204 and advertises PUT/OPTIONS/DELETE."""
    routes = _upload_routes()
    with patch_config_options({"server.enableXsrfProtection": False}):
        response = _client_for(routes).options("/_stcore/upload_file/s/f")

    assert response.status_code == 204
    assert response.headers["Access-Control-Allow-Methods"] == "PUT, OPTIONS, DELETE"


def test_upload_put_wrong_file_count_returns_400() -> None:
    """A form that does not contain exactly one file is rejected with 400."""
    routes = _upload_routes()

    with patch_config_options({"server.enableXsrfProtection": False}):
        response = _client_for(routes).put(
            "/_stcore/upload_file/session123/fileid", data={"not_a_file": "value"}
        )

    assert response.status_code == 400
    assert "Expected 1 file" in response.text


def test_upload_put_invalid_content_length_returns_400() -> None:
    """A non-numeric Content-Length header is rejected with 400."""
    endpoint = _endpoint_for(_upload_routes(), "PUT")

    request = MagicMock()
    request.headers = {"content-length": "not-a-number"}
    request.cookies = {}
    request.path_params = {"session_id": "session123", "file_id": "fileid"}

    with patch_config_options({"server.enableXsrfProtection": False}):
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(endpoint(request))

    assert exc_info.value.status_code == 400
    assert "Invalid Content-Length" in exc_info.value.detail


def test_upload_put_oversized_content_length_returns_413() -> None:
    """A Content-Length header exceeding the max upload size is rejected early."""
    endpoint = _endpoint_for(_upload_routes(), "PUT")

    request = MagicMock()
    request.headers = {"content-length": str(500 * 1024 * 1024)}
    request.cookies = {}
    request.path_params = {"session_id": "session123", "file_id": "fileid"}

    with patch_config_options(
        {"server.enableXsrfProtection": False, "server.maxUploadSize": 200}
    ):
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(endpoint(request))

    assert exc_info.value.status_code == 413


def test_upload_put_oversized_body_returns_413() -> None:
    """A parsed file larger than the configured max upload size is rejected 413.

    Uses a body with no Content-Length so the fast-fail header check is skipped
    and the post-parse size check is exercised.
    """
    endpoint = _endpoint_for(_upload_routes(), "PUT")

    body, boundary = _multipart_body(b"x" * 100)
    request = _make_upload_request(
        [{"type": "http.request", "body": body, "more_body": False}],
        boundary=boundary,
    )

    with patch_config_options(
        {"server.enableXsrfProtection": False, "server.maxUploadSize": 0}
    ):
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(endpoint(request))

    assert exc_info.value.status_code == 413


def test_upload_put_chunked_body_capped_before_full_read() -> None:
    """A chunked upload without Content-Length is aborted mid-stream once it
    exceeds the size limit, instead of being fully buffered first.

    Regression test for SNOW-3688979: a chunked PUT bypasses the Content-Length
    gate, so the handler must enforce the limit while streaming rather than
    buffering the whole (potentially multi-GB) body into RAM before checking.
    """
    endpoint = _endpoint_for(_upload_routes(), "PUT")

    boundary = "boundary"
    part_header = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="file"; filename="big.bin"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode()
    chunk = b"x" * 1024
    num_chunks = 100

    messages: list[dict[str, Any]] = [
        {"type": "http.request", "body": part_header, "more_body": True}
    ]
    messages += [
        {"type": "http.request", "body": chunk, "more_body": True}
        for _ in range(num_chunks)
    ]
    messages.append(
        {
            "type": "http.request",
            "body": f"\r\n--{boundary}--\r\n".encode(),
            "more_body": False,
        }
    )

    receive_calls = 0

    def _count_receive() -> None:
        nonlocal receive_calls
        receive_calls += 1

    request = _make_upload_request(
        messages, boundary=boundary, on_receive=_count_receive
    )

    with (
        patch_config_options(
            {"server.enableXsrfProtection": False, "server.maxUploadSize": 0}
        ),
        patch(
            "streamlit.web.server.starlette.starlette_routes"
            "._MAX_UPLOAD_MULTIPART_OVERHEAD_BYTES",
            4096,
        ),
        patch("streamlit.web.server.starlette.starlette_routes._LOGGER") as mock_logger,
    ):
        with pytest.raises(HTTPException) as exc_info:
            asyncio.run(endpoint(request))

    assert exc_info.value.status_code == 413
    # The handler must abort well before consuming the entire body, proving the
    # body is not fully buffered before the size check runs. With a 4 KiB cap and
    # ~1 KiB chunks, the limit is crossed after the part header plus ~4 chunks, so
    # only a handful of the 102 messages are ever read.
    assert receive_calls < len(messages)
    assert receive_calls <= 6
    # The streaming cap logs a warning so operators can diagnose whether a
    # misconfigured maxUploadSize is rejecting legitimate uploads.
    mock_logger.warning.assert_called_once()


def test_upload_put_succeeds_when_middleware_cached_body() -> None:
    """An upload succeeds after a middleware cached the request body.

    Regression test for #16697.
    """
    endpoint = _endpoint_for(_upload_routes(), "PUT")

    body, boundary = _multipart_body(b"hello world")
    receive_calls = 0

    def _count_receive() -> None:
        nonlocal receive_calls
        receive_calls += 1

    request = _make_upload_request(
        [{"type": "http.request", "body": body, "more_body": False}],
        boundary=boundary,
        on_receive=_count_receive,
    )

    async def read_body_then_upload() -> Response:
        # Stand in for the middleware: populates Starlette's cached body and
        # exhausts the underlying ASGI channel.
        await request.body()
        return await endpoint(request)

    with patch_config_options({"server.enableXsrfProtection": False}):
        response = asyncio.run(read_body_then_upload())

    assert response.status_code == 204
    # The middleware's read is the only trip to the raw ASGI channel. Any further
    # call would mean the handler is reading a drained channel again, which is
    # what hung before the fix.
    assert receive_calls == 1


@pytest.mark.parametrize(
    "include_intermediate_empty_chunk",
    [
        pytest.param(False, id="contiguous_chunks"),
        pytest.param(True, id="with_intermediate_empty_chunk"),
    ],
)
def test_upload_put_parses_multi_chunk_body(
    include_intermediate_empty_chunk: bool,
) -> None:
    """A body delivered across several ASGI messages parses and is stored.

    The handler rebuilds ASGI framing from ``stream()`` chunks, so a multi-message
    body must still parse; the pre-existing chunked test only covers the oversized
    abort path. Regression test for #16697.
    """
    runtime = MagicMock()
    runtime.is_active_session.return_value = True
    upload_mgr = MemoryUploadedFileManager("/_stcore/upload_file")
    endpoint = _endpoint_for(
        create_upload_routes(runtime, upload_mgr, ""),
        "PUT",
    )

    body, boundary = _multipart_body(b"chunked payload", filename="chunked.txt")
    split_at = len(body) // 2
    messages: list[dict[str, Any]] = [
        {"type": "http.request", "body": body[:split_at], "more_body": True}
    ]
    if include_intermediate_empty_chunk:
        # An empty message mid-body must not truncate the parse.
        messages.append({"type": "http.request", "body": b"", "more_body": True})
    messages.append(
        {"type": "http.request", "body": body[split_at:], "more_body": False}
    )

    request = _make_upload_request(messages, boundary=boundary)

    with patch_config_options({"server.enableXsrfProtection": False}):
        response = asyncio.run(endpoint(request))

    assert response.status_code == 204
    stored = upload_mgr.get_files("session123", ["fileid"])
    assert len(stored) == 1
    assert stored[0].name == "chunked.txt"
    assert stored[0].data == b"chunked payload"


def test_upload_put_enforces_size_cap_on_cached_body() -> None:
    """The streaming size cap still applies when the body came from the cache.

    Guards against trading the #16697 hang for a lost size limit: reading the
    cached body must still count bytes against ``server.maxUploadSize``.
    """
    endpoint = _endpoint_for(_upload_routes(), "PUT")

    body, boundary = _multipart_body(b"x" * 100)
    request = _make_upload_request(
        [{"type": "http.request", "body": body, "more_body": False}],
        boundary=boundary,
    )

    async def read_body_then_upload() -> Response:
        await request.body()
        return await endpoint(request)

    with (
        patch_config_options(
            {"server.enableXsrfProtection": False, "server.maxUploadSize": 0}
        ),
        patch(
            "streamlit.web.server.starlette.starlette_routes"
            "._MAX_UPLOAD_MULTIPART_OVERHEAD_BYTES",
            8,
        ),
        pytest.raises(HTTPException) as exc_info,
    ):
        asyncio.run(read_body_then_upload())

    assert exc_info.value.status_code == 413


def test_upload_put_body_consumed_without_caching_returns_400() -> None:
    """A body streamed away without being cached is rejected 400, not hung.

    Regression test for #16697.
    """
    endpoint = _endpoint_for(_upload_routes(), "PUT")

    body, boundary = _multipart_body(b"hello world")
    request = _make_upload_request(
        [{"type": "http.request", "body": body, "more_body": False}],
        boundary=boundary,
    )

    async def stream_body_then_upload() -> Response:
        # Consumes the stream without populating the cached body.
        async for _ in request.stream():
            pass
        return await endpoint(request)

    with (
        patch_config_options({"server.enableXsrfProtection": False}),
        patch("streamlit.web.server.starlette.starlette_routes._LOGGER") as mock_logger,
        pytest.raises(HTTPException) as exc_info,
    ):
        asyncio.run(stream_body_then_upload())

    assert exc_info.value.status_code == 400
    assert "already consumed" in exc_info.value.detail
    # The client only sees the status code, so the cause must reach the logs for
    # whoever has to fix the offending middleware.
    mock_logger.warning.assert_called_once()


def test_upload_put_unrelated_runtime_error_is_not_reported_as_400() -> None:
    """A ``RuntimeError`` from the ASGI channel keeps its 500 rather than becoming 400.

    Only Starlette's "Stream consumed" means the body is unrecoverable.
    """
    endpoint = _endpoint_for(_upload_routes(), "PUT")

    body, boundary = _multipart_body(b"hello world")
    # `more_body=True` with nothing following: the helper's ``receive`` raises
    # StopIteration, which asyncio surfaces as an unrelated RuntimeError.
    request = _make_upload_request(
        [{"type": "http.request", "body": body, "more_body": True}],
        boundary=boundary,
    )

    with (
        patch_config_options({"server.enableXsrfProtection": False}),
        pytest.raises(RuntimeError) as exc_info,
    ):
        asyncio.run(endpoint(request))

    assert "StopIteration" in str(exc_info.value)


def test_upload_put_stores_file_and_returns_204() -> None:
    """A valid single-file upload is stored and the handler returns 204."""
    runtime = MagicMock()
    runtime.is_active_session.return_value = True
    upload_mgr = MemoryUploadedFileManager("/_stcore/upload_file")
    routes = create_upload_routes(runtime, upload_mgr, "")

    with patch_config_options({"server.enableXsrfProtection": False}):
        response = _client_for(routes).put(
            "/_stcore/upload_file/session123/fileid",
            files={"file": ("foo.txt", b"hello world", "text/plain")},
        )

    assert response.status_code == 204
    stored = upload_mgr.get_files("session123", ["fileid"])
    assert len(stored) == 1
    assert stored[0].data == b"hello world"
    assert stored[0].name == "foo.txt"


def test_upload_put_max_size_file_succeeds() -> None:
    """A file of exactly ``maxUploadSize`` is accepted, not rejected by the cap.

    The streaming cap allows ``maxUploadSize`` plus a framing margin so that the
    multipart overhead of a legitimate max-size file does not trip the limit. This
    patches the margin down to a small value (proving the margin - not a large
    default - is what lets the framing through) and sends no Content-Length so the
    header fast-fail is skipped and the streaming cap is the gate under test.
    """
    runtime = MagicMock()
    runtime.is_active_session.return_value = True
    upload_mgr = MemoryUploadedFileManager("/_stcore/upload_file")
    endpoint = _endpoint_for(create_upload_routes(runtime, upload_mgr, ""), "PUT")

    max_size_bytes = 1024 * 1024  # server.maxUploadSize is in megabytes
    file_bytes = b"x" * max_size_bytes
    body, boundary = _multipart_body(file_bytes, filename="big.bin")
    request = _make_upload_request(
        [{"type": "http.request", "body": body, "more_body": False}],
        boundary=boundary,
    )

    with (
        patch_config_options(
            {"server.enableXsrfProtection": False, "server.maxUploadSize": 1}
        ),
        patch(
            "streamlit.web.server.starlette.starlette_routes"
            "._MAX_UPLOAD_MULTIPART_OVERHEAD_BYTES",
            4096,
        ),
    ):
        response = asyncio.run(endpoint(request))

    assert response.status_code == 204
    stored = upload_mgr.get_files("session123", ["fileid"])
    assert len(stored) == 1
    assert stored[0].data == file_bytes


def test_component_endpoint_empty_path_returns_404() -> None:
    """An empty component path is rejected with 404."""
    endpoint = _endpoint_for(create_component_routes(MagicMock(), ""), "GET")

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(endpoint(_request_with_path("")))

    assert exc_info.value.status_code == 404


def test_component_endpoint_unknown_component_returns_404() -> None:
    """A request for an unregistered component yields 404."""
    routes = create_component_routes(_component_registry(None), "")

    response = _client_for(routes).get("/component/unknown/index.html")

    assert response.status_code == 404


def test_component_endpoint_unsafe_path_returns_400(tmp_path: Path) -> None:
    """A component path with an unsafe pattern is rejected with 400."""
    routes = create_component_routes(_component_registry(str(tmp_path)), "")
    endpoint = _endpoint_for(routes, "GET")

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(endpoint(_request_with_path("comp/\x00evil")))

    assert exc_info.value.status_code == 400


def test_component_endpoint_directory_returns_404(tmp_path: Path) -> None:
    """Reading a component path that points at a directory yields 404."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    (comp_dir / "sub").mkdir()
    routes = create_component_routes(_component_registry(str(comp_dir)), "")

    response = _client_for(routes).get("/component/comp/sub")

    assert response.status_code == 404


def test_component_endpoint_serves_html_as_no_cache(tmp_path: Path) -> None:
    """An HTML component asset is served with a no-cache header."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    (comp_dir / "index.html").write_text("<html></html>")
    routes = create_component_routes(_component_registry(str(comp_dir)), "")

    response = _client_for(routes).get("/component/comp/index.html")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-cache"


def test_component_endpoint_serves_non_html_asset_as_no_cache(tmp_path: Path) -> None:
    """A non-HTML component asset revalidates; URLs are not content-hashed."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    (comp_dir / "bundle.js").write_text("console.log('hi');")
    routes = create_component_routes(_component_registry(str(comp_dir)), "")

    response = _client_for(routes).get("/component/comp/bundle.js")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-cache"


def test_component_options_returns_no_content() -> None:
    """The component OPTIONS handler responds 204."""
    routes = create_component_routes(MagicMock(), "")
    response = _client_for(routes).options("/component/comp/index.html")

    assert response.status_code == 204


def test_bidi_component_empty_name_returns_404() -> None:
    """An empty bidi component name yields a 404 text response."""
    endpoint = _endpoint_for(create_bidi_component_routes(MagicMock(), ""), "GET")

    response = asyncio.run(endpoint(_request_with_path("")))

    assert response.status_code == 404
    assert response.body == b"not found"


def test_bidi_component_unregistered_returns_404() -> None:
    """A bidi component that is not registered yields 404."""
    manager = MagicMock()
    manager.get.return_value = None
    routes = create_bidi_component_routes(manager, "")

    response = _client_for(routes).get("/_stcore/bidi-components/unknown/main.js")

    assert response.status_code == 404


def test_bidi_component_missing_root_returns_404() -> None:
    """A registered bidi component without a resolvable root yields 404."""
    routes = create_bidi_component_routes(_bidi_manager(None), "")

    response = _client_for(routes).get("/_stcore/bidi-components/comp/main.js")

    assert response.status_code == 404


def test_bidi_component_empty_filename_returns_404(tmp_path: Path) -> None:
    """A bidi component request without a filename yields 404."""
    routes = create_bidi_component_routes(_bidi_manager(str(tmp_path)), "")

    response = _client_for(routes).get("/_stcore/bidi-components/comp")

    assert response.status_code == 404


def test_bidi_component_unsafe_path_returns_400(tmp_path: Path) -> None:
    """A bidi component path with an unsafe pattern is rejected with 400."""
    routes = create_bidi_component_routes(_bidi_manager(str(tmp_path)), "")
    endpoint = _endpoint_for(routes, "GET")

    response = asyncio.run(endpoint(_request_with_path("comp/\x00evil")))

    assert response.status_code == 400
    assert response.body == b"Bad Request"


def test_bidi_component_directory_returns_404(tmp_path: Path) -> None:
    """A bidi component path that points at a directory yields 404."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    (comp_dir / "sub").mkdir()
    routes = create_bidi_component_routes(_bidi_manager(str(comp_dir)), "")

    response = _client_for(routes).get("/_stcore/bidi-components/comp/sub")

    assert response.status_code == 404


def test_bidi_component_read_error_returns_404(tmp_path: Path) -> None:
    """A bidi component asset that cannot be read yields a 404 text response."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    routes = create_bidi_component_routes(_bidi_manager(str(comp_dir)), "")

    response = _client_for(routes).get("/_stcore/bidi-components/comp/missing.js")

    assert response.status_code == 404
    assert response.text == "read error"


def test_bidi_component_serves_non_html_asset_as_no_cache(tmp_path: Path) -> None:
    """A non-HTML bidi component asset revalidates; URLs are not content-hashed."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    (comp_dir / "bundle.js").write_text("console.log('hi');")
    routes = create_bidi_component_routes(_bidi_manager(str(comp_dir)), "")

    response = _client_for(routes).get("/_stcore/bidi-components/comp/bundle.js")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-cache"


def test_bidi_component_serves_html_as_no_cache(tmp_path: Path) -> None:
    """An HTML bidi component asset is served with a no-cache header."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    (comp_dir / "index.html").write_text("<html></html>")
    routes = create_bidi_component_routes(_bidi_manager(str(comp_dir)), "")

    response = _client_for(routes).get("/_stcore/bidi-components/comp/index.html")

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-cache"


def test_bidi_component_options_returns_no_content() -> None:
    """The bidi component OPTIONS handler responds 204."""
    routes = create_bidi_component_routes(MagicMock(), "")
    response = _client_for(routes).options("/_stcore/bidi-components/comp/main.js")

    assert response.status_code == 204


def _component_asset_cases() -> list[tuple[str, Any, str]]:
    """Return (id, route factory, url) pairs for v1 and v2 component file routes."""
    return [
        (
            "v1",
            lambda root: create_component_routes(_component_registry(root), ""),
            "/component/comp/bundle.js",
        ),
        (
            "v2",
            lambda root: create_bidi_component_routes(_bidi_manager(root), ""),
            "/_stcore/bidi-components/comp/bundle.js",
        ),
    ]


@pytest.mark.parametrize(
    ("_label", "create_routes", "url"),
    _component_asset_cases(),
    ids=["v1", "v2"],
)
def test_component_asset_sends_etag_and_last_modified(
    tmp_path: Path,
    _label: str,
    create_routes: Callable[[str], list[BaseRoute]],
    url: str,
) -> None:
    """A component file response includes ETag and Last-Modified validators."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    (comp_dir / "bundle.js").write_text("console.log('hi');")
    client = _client_for(create_routes(str(comp_dir)))

    response = client.get(url)

    assert response.status_code == 200
    assert response.headers["etag"]
    assert response.headers["last-modified"]
    assert response.headers["Access-Control-Allow-Origin"] == "*"


@pytest.mark.parametrize(
    ("_label", "create_routes", "url"),
    _component_asset_cases(),
    ids=["v1", "v2"],
)
def test_component_asset_returns_304_for_matching_etag(
    tmp_path: Path,
    _label: str,
    create_routes: Callable[[str], list[BaseRoute]],
    url: str,
) -> None:
    """A matching If-None-Match is answered with 304 and CORS headers."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    (comp_dir / "bundle.js").write_text("console.log('hi');")
    client = _client_for(create_routes(str(comp_dir)))

    first = client.get(url)
    response = client.get(url, headers={"If-None-Match": first.headers["etag"]})

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["etag"] == first.headers["etag"]
    assert response.headers["Cache-Control"] == "no-cache"
    assert response.headers["Access-Control-Allow-Origin"] == "*"


@pytest.mark.parametrize(
    ("_label", "create_routes", "url"),
    _component_asset_cases(),
    ids=["v1", "v2"],
)
def test_component_asset_returns_304_for_matching_if_modified_since(
    tmp_path: Path,
    _label: str,
    create_routes: Callable[[str], list[BaseRoute]],
    url: str,
) -> None:
    """A matching If-Modified-Since is answered with 304."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    (comp_dir / "bundle.js").write_text("console.log('hi');")
    client = _client_for(create_routes(str(comp_dir)))

    first = client.get(url)
    response = client.get(
        url, headers={"If-Modified-Since": first.headers["last-modified"]}
    )

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["last-modified"] == first.headers["last-modified"]
    assert response.headers["Access-Control-Allow-Origin"] == "*"


@pytest.mark.parametrize(
    ("_label", "create_routes", "url"),
    _component_asset_cases(),
    ids=["v1", "v2"],
)
def test_component_asset_returns_new_content_after_file_changes(
    tmp_path: Path,
    _label: str,
    create_routes: Callable[[str], list[BaseRoute]],
    url: str,
) -> None:
    """After the file changes, a stale validator is answered with 200 and new bytes."""
    comp_dir = tmp_path / "comp"
    comp_dir.mkdir()
    bundle = comp_dir / "bundle.js"
    bundle.write_text("console.log('old');")
    client = _client_for(create_routes(str(comp_dir)))

    first = client.get(url)
    bundle.write_text("console.log('new-and-longer');")
    later = time.time() + 5
    os.utime(bundle, (later, later))

    by_etag = client.get(url, headers={"If-None-Match": first.headers["etag"]})
    by_mtime = client.get(
        url, headers={"If-Modified-Since": first.headers["last-modified"]}
    )

    assert by_etag.status_code == 200
    assert by_etag.text == "console.log('new-and-longer');"
    assert by_etag.headers["etag"] != first.headers["etag"]
    assert by_mtime.status_code == 200
    assert by_mtime.text == "console.log('new-and-longer');"


def test_app_static_serves_existing_file(tmp_path: Path) -> None:
    """An existing app static file is served with permissive CORS/nosniff headers."""
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "data.txt").write_text("hello")
    routes = create_app_static_serving_routes(str(tmp_path / "app.py"), "")

    response = _client_for(routes).get("/app/static/data.txt")

    assert response.status_code == 200
    assert response.text == "hello"
    assert response.headers["Access-Control-Allow-Origin"] == "*"
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_app_static_without_root_returns_404() -> None:
    """When no main script path is configured, app static requests yield 404."""
    routes = create_app_static_serving_routes(None, "")
    response = _client_for(routes).get("/app/static/data.txt")

    assert response.status_code == 404


def test_app_static_unsafe_path_returns_400(tmp_path: Path) -> None:
    """An app static path with an unsafe pattern is rejected with 400."""
    routes = create_app_static_serving_routes(str(tmp_path / "app.py"), "")
    endpoint = _endpoint_for(routes, "GET")

    with pytest.raises(HTTPException) as exc_info:
        asyncio.run(endpoint(_request_with_path("\x00bad")))

    assert exc_info.value.status_code == 400


def test_app_static_missing_file_returns_404(tmp_path: Path) -> None:
    """A request for a nonexistent app static file yields 404."""
    (tmp_path / "static").mkdir()
    routes = create_app_static_serving_routes(str(tmp_path / "app.py"), "")

    response = _client_for(routes).get("/app/static/missing.txt")

    assert response.status_code == 404


def test_app_static_oversized_file_returns_404(tmp_path: Path) -> None:
    """An app static file larger than the size limit yields 404."""
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "big.txt").write_text(string.digits)
    routes = create_app_static_serving_routes(str(tmp_path / "app.py"), "")

    with patch(
        "streamlit.web.server.starlette.starlette_routes.MAX_APP_STATIC_FILE_SIZE",
        5,
    ):
        response = _client_for(routes).get("/app/static/big.txt")

    assert response.status_code == 404


def test_app_static_options_advertises_allowed_methods(tmp_path: Path) -> None:
    """The app static OPTIONS handler responds 204 and advertises GET/OPTIONS."""
    routes = create_app_static_serving_routes(str(tmp_path / "app.py"), "")
    response = _client_for(routes).options("/app/static/data.txt")

    assert response.status_code == 204
    assert response.headers["Access-Control-Allow-Methods"] == "GET, OPTIONS"
