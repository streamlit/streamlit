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

import base64
import importlib.util
import json
import random
import secrets
import sys
import unittest
import warnings
from datetime import date
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qsl, urlparse

import pytest

from streamlit import auth_util
from streamlit.auth_util import (
    COOKIE_HEADER_SEPARATOR,
    MAX_COOKIE_BYTES,
    AuthCache,
    _plan_cookie,
    generate_default_provider_section,
    get_cookie_with_chunks,
    get_expose_tokens_config,
    get_redirect_uri,
    get_signing_secret,
    get_tokens_to_store,
    is_authlib_installed,
    set_cookie_with_chunks,
    validate_auth_credentials,
)
from streamlit.errors import StreamlitAuthError
from streamlit.runtime.secrets import AttrDict
from streamlit.web.server.starlette.starlette_app_utils import create_signed_value

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping

# ``joserfc`` is a transitive dependency of ``Authlib>=1.7`` but is not yet
# declared directly by the ``streamlit[auth]`` extra. The affected tests
# below assert behavior that only holds on the ``joserfc`` decode/encode path
# (warning suppression and Streamlit's own claim-validation error messages),
# so we skip them when only the Authlib fallback is available.
_JOSERFC_AVAILABLE = importlib.util.find_spec("joserfc") is not None
_REQUIRES_JOSERFC = pytest.mark.skipif(
    not _JOSERFC_AVAILABLE,
    reason="requires joserfc; Authlib fallback path uses different error/warning text",
)

# Simulates realistic cookie signing overhead (~100 bytes for signature, timestamp, etc.)
MOCK_SIGNING_OVERHEAD = 100
TEST_COOKIE_ATTR_SIZE = len("; Path=/; HttpOnly")
TEST_COOKIE_HEADER_LIMIT = 8192 - 512


def create_realistic_signed_value(name: str, value: str) -> bytes:
    """Mock that simulates realistic cookie signing behavior.

    Returns base64-encoded value plus a fixed overhead to simulate signing.
    """
    base64_value = base64.b64encode(value.encode()).decode()
    # Simulate: "2|1:0|10:timestamp|{name_len}:{name}|{val_len}:{base64_value}||{signature}" noqa: ERA001
    overhead = "x" * MOCK_SIGNING_OVERHEAD
    return f"{overhead}{base64_value}".encode()


CONFIG_MOCK: dict[str, Any] = {}

SECRETS_MOCK = {
    "redirect_uri": "http://localhost:8501/oauth2callback",
    "cookie_secret": "your_cookie_secret_here",
    "google": {
        "client_id": "CLIENT_ID",
        "client_secret": "CLIENT_SECRET",
        "server_metadata_url": "https://accounts.google.com/.well-known/openid-configuration",
    },
    "microsoft": {
        "client_id": "CLIENT_ID",
        "client_secret": "CLIENT_SECRET",
        "server_metadata_url": "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration",
    },
    "auth0": {
        "client_id": "CLIENT_ID",
        "client_secret": "CLIENT_SECRET",
        "server_metadata_url": "https://YOUR_DOMAIN/.well-known/openid-configuration",
    },
}


def _create_test_provider_token(claims: dict[str, Any]) -> str:
    """Create a provider token with the joserfc backend used by guarded tests."""
    header = {"alg": "HS256"}
    from joserfc import jwt

    return jwt.encode(header, claims, auth_util._get_joserfc_signing_key())


class AuthUtilTest(unittest.TestCase):
    """Test auth utils."""

    def test_auth_cache(self):
        """Test AuthCache basic functionality."""
        cache = AuthCache()
        cache.set("key1", "value1", 3600)
        assert cache.get("key1") == "value1"
        cache.delete("key1")
        assert cache.get("key1") is None

    @patch(
        "streamlit.auth_util.secrets_singleton",
        MagicMock(
            load_if_toml_exists=MagicMock(return_value=True),
            get=MagicMock(return_value=SECRETS_MOCK),
        ),
    )
    @patch(
        "streamlit.auth_util.config",
        MagicMock(
            get_option=MagicMock(return_value="CONFIG_COOKIE_SECRET"),
        ),
    )
    def test_get_signing_secret(self):
        """Get the cookie signing secret from the configuration or secrets.toml."""
        x = get_signing_secret()
        assert x == "your_cookie_secret_here"

    def test_get_redirect_uri_verbatim(self):
        """Test get_redirect_uri returns the existing redirect_uri when present."""
        auth_section = AttrDict({"redirect_uri": "https://example.com/callback"})
        result = get_redirect_uri(auth_section)
        assert result == "https://example.com/callback"

    @patch(
        "streamlit.auth_util.config",
        MagicMock(
            get_option=MagicMock(return_value=8502),
        ),
    )
    def test_get_redirect_uri_with_port_placeholder(self):
        """Test get_redirect_uri substitutes {port} in redirect_uri when present."""
        auth_section = AttrDict(
            {"redirect_uri": "http://localhost:{port}/oauth2callback"}
        )
        result = get_redirect_uri(auth_section)
        assert result == "http://localhost:8502/oauth2callback"

    def test_get_redirect_uri_not_present(self):
        """Test get_redirect_uri returns None when redirect_uri is not in auth_section."""
        auth_section = AttrDict({"client_id": "some_client_id"})
        result = get_redirect_uri(auth_section)
        assert result is None


class ExposeTokensConfigTest(unittest.TestCase):
    """Test expose_tokens configuration parsing."""

    def test_expose_tokens_string_config(self):
        """Test expose_tokens as a string."""
        with patch(
            "streamlit.auth_util.secrets_singleton",
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value={
                        "redirect_uri": "http://localhost:8501/oauth2callback",
                        "cookie_secret": "test_cookie_secret",
                        "expose_tokens": "id",
                    }
                ),
            ),
        ):
            result = get_expose_tokens_config()
            assert result == ["id"]

    def test_expose_tokens_list_config(self):
        """Test expose_tokens as a list."""
        with patch(
            "streamlit.auth_util.secrets_singleton",
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value={
                        "redirect_uri": "http://localhost:8501/oauth2callback",
                        "cookie_secret": "test_cookie_secret",
                        "expose_tokens": ["id", "access"],
                    }
                ),
            ),
        ):
            result = get_expose_tokens_config()
            assert result == ["id", "access"]

    def test_expose_tokens_no_config(self):
        """Test when expose_tokens is not configured."""
        with patch(
            "streamlit.auth_util.secrets_singleton",
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value={
                        "redirect_uri": "http://localhost:8501/oauth2callback",
                        "cookie_secret": "test_cookie_secret",
                    }
                ),
            ),
        ):
            result = get_expose_tokens_config()
            assert result == []

    def test_expose_tokens_invalid_type(self):
        """Test expose_tokens with invalid type."""
        with patch(
            "streamlit.auth_util.secrets_singleton",
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value={
                        "redirect_uri": "http://localhost:8501/oauth2callback",
                        "cookie_secret": "test_cookie_secret",
                        "expose_tokens": 123,  # Invalid type
                    }
                ),
            ),
        ):
            result = get_expose_tokens_config()
            assert result == []

    def test_expose_tokens_invalid_value_raises_error(self):
        """Test expose_tokens with invalid token value raises StreamlitAuthError."""
        with patch(
            "streamlit.auth_util.secrets_singleton",
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value={
                        "redirect_uri": "http://localhost:8501/oauth2callback",
                        "cookie_secret": "test_cookie_secret",
                        "expose_tokens": ["id", "invalid"],  # Invalid token value
                    }
                ),
            ),
        ):
            with pytest.raises(StreamlitAuthError) as exc_info:
                get_expose_tokens_config()
            assert (
                "Invalid expose_tokens configuration. Only 'id' and 'access' are allowed."
                in str(exc_info.value)
            )


@pytest.mark.parametrize(
    ("expose_tokens_config", "token_payload", "expected"),
    [
        (
            None,
            {"id_token": "test-id-token", "access_token": "test-access-token"},
            {"id_token": "test-id-token"},
        ),
        (
            ["access"],
            {"id_token": "test-id-token", "access_token": "test-access-token"},
            {"id_token": "test-id-token", "access_token": "test-access-token"},
        ),
        (
            None,
            {},
            {},
        ),
        (
            ["access"],
            {"access_token": "test-access-token"},
            {"access_token": "test-access-token"},
        ),
        (
            ["access"],
            {"id_token": None, "access_token": 12345},
            {},
        ),
    ],
    ids=[
        "default_keeps_only_id_token",
        "access_exposed_keeps_both",
        "empty_payload_returns_empty",
        "only_access_token_in_payload",
        "non_string_tokens_ignored",
    ],
)
def test_get_tokens_to_store(
    expose_tokens_config: list[str] | None,
    token_payload: dict[str, Any],
    expected: dict[str, str],
) -> None:
    """Verify tokens are stored based on expose_tokens configuration and payload."""
    secrets_config: dict[str, Any] = {
        "redirect_uri": "http://localhost:8501/oauth2callback",
        "cookie_secret": "test_cookie_secret",
    }
    if expose_tokens_config is not None:
        secrets_config["expose_tokens"] = expose_tokens_config

    with patch(
        "streamlit.auth_util.secrets_singleton",
        MagicMock(
            load_if_toml_exists=MagicMock(return_value=True),
            get=MagicMock(return_value=secrets_config),
        ),
    ):
        result = get_tokens_to_store(token_payload)

    assert result == expected


class CookieChunkingTest(unittest.TestCase):
    """Test cookie chunking functionality."""

    def test_set_cookie_with_chunks_small_cookie(self):
        """Test that small cookies are set without chunking."""
        cookies: dict[str, str] = {}

        def mock_set_cookie(name: str, value: str) -> None:
            cookies[name] = value

        small_data = {"key": "value"}
        set_cookie_with_chunks(
            mock_set_cookie,
            create_realistic_signed_value,
            "test_cookie",
            small_data,
            cookie_attr_size=TEST_COOKIE_ATTR_SIZE,
            max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
        )

        # Should only have the main cookie, no chunks
        assert "test_cookie" in cookies
        assert "test_cookie_count" not in cookies
        assert "test_cookie_0" not in cookies
        assert json.loads(cookies["test_cookie"]) == small_data

    def test_set_cookie_with_chunks_large_cookie(self):
        """Store a large compressible cookie in one compressed cookie instead of splitting it."""
        cookies: dict[str, str] = {}

        def mock_set_cookie(name: str, value: str) -> None:
            cookies[name] = value

        large_data = {"key": "x" * 5000}
        set_cookie_with_chunks(
            mock_set_cookie,
            create_realistic_signed_value,
            "test_cookie",
            large_data,
            cookie_attr_size=TEST_COOKIE_ATTR_SIZE,
            max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
        )

        # The repeating payload compresses below the per-cookie limit, so one
        # compressed cookie holds it.
        assert set(cookies) == {"test_cookie"}
        assert cookies["test_cookie"].startswith("z:")

    def test_set_cookie_with_chunks_respects_cookie_attr_size(self):
        """Larger cookie attributes switch a cookie from plain JSON to compressed storage sooner."""
        cookie_name = "test_cookie"
        larger_cookie_attr_size = TEST_COOKIE_ATTR_SIZE + 32
        payload_size = 1

        while True:
            data = {"key": "x" * payload_size}
            serialized = json.dumps(data)
            signed_value = create_realistic_signed_value(cookie_name, serialized)
            default_size = (
                len(cookie_name) + 1 + len(signed_value) + TEST_COOKIE_ATTR_SIZE
            )
            larger_size = (
                len(cookie_name) + 1 + len(signed_value) + larger_cookie_attr_size
            )

            if default_size <= auth_util.MAX_COOKIE_BYTES < larger_size:
                break

            payload_size += 1
            if payload_size > 5000:  # pragma: no cover - defensive
                raise AssertionError("Could not find boundary payload size")

        default_cookies: dict[str, str] = {}

        def mock_set_default_cookie(name: str, value: str) -> None:
            default_cookies[name] = value

        set_cookie_with_chunks(
            mock_set_default_cookie,
            create_realistic_signed_value,
            cookie_name,
            data,
            cookie_attr_size=TEST_COOKIE_ATTR_SIZE,
            max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
        )

        assert json.loads(default_cookies[cookie_name]) == data

        larger_cookies: dict[str, str] = {}

        def mock_set_larger_cookie(name: str, value: str) -> None:
            larger_cookies[name] = value

        set_cookie_with_chunks(
            mock_set_larger_cookie,
            create_realistic_signed_value,
            cookie_name,
            data,
            cookie_attr_size=larger_cookie_attr_size,
            max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
        )

        assert larger_cookies[cookie_name].startswith("z:")

    def test_set_cookie_with_chunks_does_not_log_split_at_info(self) -> None:
        """Splitting a cookie happens on routine logins, so it logs below INFO."""
        cookies: dict[str, str] = {}

        def mock_set_cookie(name: str, value: str) -> None:
            cookies[name] = value

        with self.assertNoLogs(auth_util._LOGGER, level="INFO"):
            set_cookie_with_chunks(
                mock_set_cookie,
                create_realistic_signed_value,
                "test_cookie",
                {"token": secrets.token_urlsafe(3000)},
                cookie_attr_size=TEST_COOKIE_ATTR_SIZE,
                max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
            )

        assert cookies["test_cookie"].startswith("chunks-")

    def test_get_cookie_with_chunks_single_cookie(self):
        """Test retrieving a single (non-chunked) cookie."""
        cookies: dict[str, bytes] = {
            "test_cookie": b'{"key": "value"}',
        }

        def mock_get_cookie(name: str) -> bytes | None:
            return cookies.get(name)

        result = get_cookie_with_chunks(mock_get_cookie, "test_cookie")
        assert result == b'{"key": "value"}'

    def test_get_cookie_with_chunks_chunked_cookie(self):
        """Test retrieving a chunked cookie."""
        original_value = '{"key": "value123"}'
        chunk1 = '{"key": '  # Main cookie contains first chunk
        chunk2 = '"value123"}'

        cookies: dict[str, bytes] = {
            "test_cookie": b"chunks-2",
            "test_cookie_1": chunk1.encode(),  # Main cookie is first chunk
            "test_cookie_2": chunk2.encode(),
        }

        def mock_get_cookie(name: str) -> bytes | None:
            return cookies.get(name)

        result = get_cookie_with_chunks(mock_get_cookie, "test_cookie")
        assert result == original_value.encode()

    def test_get_cookie_with_chunks_missing_cookie(self):
        """Test retrieving a non-existent cookie."""

        def mock_get_cookie(name: str) -> bytes | None:
            return None

        result = get_cookie_with_chunks(mock_get_cookie, "test_cookie")
        assert result is None

    def test_get_cookie_with_chunks_missing_chunk(self):
        """Test retrieving a chunked cookie with a missing chunk."""
        cookies: dict[str, bytes] = {
            "test_cookie": b"chunks-3",
            "test_cookie_1": b"chunk0",  # Main cookie is first chunk
            # test_cookie_2 is missing
            "test_cookie_3": b"chunk2",
        }

        def mock_get_cookie(name: str) -> bytes | None:
            return cookies.get(name)

        result = get_cookie_with_chunks(mock_get_cookie, "test_cookie")
        assert result is None

    def test_get_cookie_with_chunks_invalid_count(self):
        """Test retrieving a chunked cookie with invalid count."""
        cookies: dict[str, bytes] = {
            "test_cookie": b"chunks-invalid",
        }

        def mock_get_cookie(name: str) -> bytes | None:
            return cookies.get(name)

        result = get_cookie_with_chunks(mock_get_cookie, "test_cookie")
        assert result == b"chunks-invalid"

    def test_round_trip_small_cookie(self):
        """Test setting and getting a small cookie."""
        cookies: dict[str, bytes] = {}

        def mock_set_cookie(name: str, value: str) -> None:
            cookies[name] = value.encode()

        def mock_get_cookie(name: str) -> bytes | None:
            return cookies.get(name)

        data = {"user": "john", "email": "john@example.com"}

        # Set the cookie
        set_cookie_with_chunks(
            mock_set_cookie,
            create_realistic_signed_value,
            "auth_cookie",
            data,
            cookie_attr_size=TEST_COOKIE_ATTR_SIZE,
            max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
        )

        # Get the cookie
        result = get_cookie_with_chunks(mock_get_cookie, "auth_cookie")
        assert result is not None
        assert json.loads(result) == data

    def test_round_trip_large_cookie(self):
        """Round-trip a large cookie that compresses below the per-cookie limit."""
        cookies: dict[str, bytes] = {}

        def mock_set_cookie(name: str, value: str) -> None:
            cookies[name] = value.encode()

        def mock_get_cookie(name: str) -> bytes | None:
            return cookies.get(name)

        # Large enough to exceed one cookie as plain JSON
        data = {"token": "x" * 5000}

        set_cookie_with_chunks(
            mock_set_cookie,
            create_realistic_signed_value,
            "auth_cookie",
            data,
            cookie_attr_size=TEST_COOKIE_ATTR_SIZE,
            max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
        )

        assert "auth_cookie" in cookies

        result = get_cookie_with_chunks(mock_get_cookie, "auth_cookie")
        assert result is not None
        assert json.loads(result) == data


def _jwt_like_token(groups: list[str], salt: str) -> str:
    """Build a JWT-shaped token with a full-size RS256 signature segment."""
    header = "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9"
    payload = {
        "iss": "https://authentik.example.com/application/o/streamlit/",
        "sub": "user-123",
        "aud": "streamlit",
        "email": "user@example.com",
        "groups": groups,
        "salt": salt,
    }
    payload_b64 = (
        base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")
    )
    # Distinct per-token signature bytes, so compression can't reuse one across tokens.
    signature_bytes = random.Random(salt).randbytes(256)
    signature = base64.urlsafe_b64encode(signature_bytes).decode().rstrip("=")
    return f"{header}.{payload_b64}.{signature}"


def test_compressible_oidc_tokens_stay_under_websocket_header_limit() -> None:
    """Large, compressible OIDC tokens are stored in one compressed cookie.

    Signing raw JSON slices separately would lose the redundancy between the two
    tokens, so the compressed cookie is what keeps the identity and tokens
    cookies together within the Cookie header limit.
    """
    secret = "test-cookie-secret"
    cookie_name = "_streamlit_user_tokens"
    cookie_attr_size = len("; Path=/; HttpOnly; SameSite=lax; Max-Age=2592000")
    groups = [f"authentik-group-{i:03d}-aaaaaaaaaaaaaaaa" for i in range(580)]
    tokens = {
        "id_token": _jwt_like_token(groups, "id"),
        "access_token": _jwt_like_token(groups, "access"),
    }

    cookies: dict[str, str] = {}

    def set_cookie(name: str, value: str) -> None:
        cookies[name] = value

    def sign(name: str, value: str) -> bytes:
        return create_signed_value(secret, name, value)

    plain_cookie = _plan_cookie(sign, cookie_name, json.dumps(tokens))
    assert plain_cookie.size + cookie_attr_size > MAX_COOKIE_BYTES

    user_bytes = set_cookie_with_chunks(
        set_cookie,
        sign,
        "_streamlit_user",
        {
            "email": "user@example.com",
            "name": "User",
            "origin": "http://localhost:8501",
            "is_logged_in": True,
            "provider": "default",
        },
        cookie_attr_size=cookie_attr_size,
        max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
    )
    separator_bytes = len(COOKIE_HEADER_SEPARATOR)
    tokens_bytes = set_cookie_with_chunks(
        set_cookie,
        sign,
        cookie_name,
        tokens,
        cookie_attr_size=cookie_attr_size,
        max_header_bytes=TEST_COOKIE_HEADER_LIMIT - user_bytes - separator_bytes,
    )

    cookie_header = COOKIE_HEADER_SEPARATOR.join(
        f"{name}={sign(name, raw).decode()}" for name, raw in cookies.items()
    )
    assert len(cookie_header) == user_bytes + separator_bytes + tokens_bytes
    assert len(cookie_header) <= TEST_COOKIE_HEADER_LIMIT
    assert cookies[cookie_name].startswith("z:")
    assert set(cookies) == {"_streamlit_user", cookie_name}

    def get_unsigned(name: str) -> bytes | None:
        raw = cookies.get(name)
        return None if raw is None else raw.encode()

    result = get_cookie_with_chunks(get_unsigned, cookie_name)
    assert result is not None
    assert json.loads(result) == tokens


def test_incompressible_payload_is_compressed_and_chunked() -> None:
    """A random payload that stays over 4KiB after compression is split and round-trips."""
    cookies: dict[str, str] = {}

    def mock_set_cookie(name: str, value: str) -> None:
        cookies[name] = value

    def mock_get_cookie(name: str) -> bytes | None:
        raw = cookies.get(name)
        return None if raw is None else raw.encode()

    data = {"token": secrets.token_urlsafe(3000)}
    header_bytes = set_cookie_with_chunks(
        mock_set_cookie,
        create_realistic_signed_value,
        "test_cookie",
        data,
        cookie_attr_size=TEST_COOKIE_ATTR_SIZE,
        max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
    )

    assert set(cookies) == {"test_cookie", "test_cookie_1", "test_cookie_2"}
    assert cookies["test_cookie"] == "chunks-2"
    assert cookies["test_cookie_1"].startswith("z:")
    assert header_bytes == len(
        "; ".join(
            f"{name}={create_realistic_signed_value(name, value).decode()}"
            for name, value in cookies.items()
        )
    )
    result = get_cookie_with_chunks(mock_get_cookie, "test_cookie")
    assert result is not None
    assert json.loads(result) == data


def test_invalid_compressed_cookie_returns_none() -> None:
    """A corrupted compressed cookie payload is treated as missing."""

    def mock_get_cookie(_name: str) -> bytes | None:
        return b"z:not-valid-base64!!!"

    assert get_cookie_with_chunks(mock_get_cookie, "c") is None


class GenerateDefaultProviderSectionTest(unittest.TestCase):
    """Test generate_default_provider_section function."""

    def test_generates_section_with_all_fields(self):
        """Test generating a default provider section with all fields present."""
        auth_section = AttrDict(
            {
                "client_id": "test_client_id",
                "client_secret": "test_client_secret",
                "server_metadata_url": "https://example.com/.well-known/openid-configuration",
                "client_kwargs": AttrDict({"scope": "openid email profile"}),
                "expose_tokens": ["id", "access"],
                "issuer": "https://issuer.example.com",
                "encode_client_credentials": False,
            }
        )

        result = generate_default_provider_section(auth_section)

        assert result["client_id"] == "test_client_id"
        assert result["client_secret"] == "test_client_secret"
        assert (
            result["server_metadata_url"]
            == "https://example.com/.well-known/openid-configuration"
        )
        assert result["client_kwargs"] == {"scope": "openid email profile"}
        assert result["expose_tokens"] == ["id", "access"]
        assert result["issuer"] == "https://issuer.example.com"
        assert result["encode_client_credentials"] is False

    def test_ignores_provider_named_issuer(self):
        """Test that an [auth.issuer] table isn't used as the default issuer."""
        auth_section = AttrDict(
            {
                "client_id": "test_client_id",
                "issuer": {"client_id": "other_id", "client_secret": "other_secret"},
            }
        )

        result = generate_default_provider_section(auth_section)

        assert result == {"client_id": "test_client_id"}

    def test_generates_section_with_minimal_fields(self):
        """Test generating a default provider section with only client_id."""
        auth_section = AttrDict({"client_id": "test_client_id"})

        result = generate_default_provider_section(auth_section)

        assert result == {"client_id": "test_client_id"}

    def test_generates_empty_section_with_no_fields(self):
        """Test generating a default provider section with no fields."""
        auth_section = AttrDict({})

        result = generate_default_provider_section(auth_section)

        assert result == {}


@pytest.mark.parametrize(
    ("get_section", "expected"),
    [
        (lambda: None, None),
        (lambda: AttrDict({}), None),
        (lambda: AttrDict({"client_id": "abc"}), None),
        (
            lambda: AttrDict({"redirect_uri": "http://localhost:8501/callback"}),
            None,
        ),
        (
            lambda: AttrDict({"redirect_uri": "http://localhost:8501/oauth2callback"}),
            "http://localhost:8501/oauth2callback",
        ),
    ],
    ids=[
        "no_section",
        "no_redirect_uri",
        "section_without_redirect_uri",
        "wrong_suffix",
        "valid_callback",
    ],
)
def test_get_validated_redirect_uri(
    get_section: Callable[[], AttrDict | None],
    expected: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Return None unless ``redirect_uri`` ends with ``/oauth2callback``."""
    monkeypatch.setattr(auth_util, "get_secrets_auth_section", get_section)
    assert auth_util.get_validated_redirect_uri() == expected


@patch(
    "streamlit.auth_util.config",
    MagicMock(get_option=MagicMock(return_value=9999)),
)
def test_get_validated_redirect_uri_substitutes_port_placeholder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Substitute ``{port}`` in ``redirect_uri`` using the configured server port."""
    monkeypatch.setattr(
        auth_util,
        "get_secrets_auth_section",
        lambda: AttrDict({"redirect_uri": "http://localhost:{port}/oauth2callback"}),
    )
    assert (
        auth_util.get_validated_redirect_uri() == "http://localhost:9999/oauth2callback"
    )


@pytest.mark.parametrize(
    ("get_section", "expected"),
    [
        (lambda: None, None),
        (lambda: AttrDict({}), None),
        (lambda: AttrDict({"client_id": "abc"}), None),
        (
            lambda: AttrDict({"redirect_uri": "https://example.com/oauth2callback"}),
            "https://example.com",
        ),
        (
            lambda: AttrDict({"redirect_uri": "http://localhost:8501/oauth2callback"}),
            "http://localhost:8501",
        ),
    ],
    ids=[
        "no_section",
        "no_redirect_uri",
        "section_without_redirect_uri",
        "https_host",
        "localhost_port",
    ],
)
def test_get_origin_from_redirect_uri(
    get_section: Callable[[], AttrDict | None],
    expected: str | None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Parse scheme/host[/port] from ``redirect_uri``, or None if missing."""
    monkeypatch.setattr(auth_util, "get_secrets_auth_section", get_section)
    assert auth_util.get_origin_from_redirect_uri() == expected


@patch(
    "streamlit.auth_util.config",
    MagicMock(get_option=MagicMock(return_value=7777)),
)
def test_get_origin_from_redirect_uri_substitutes_port_placeholder(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Substitute ``{port}`` before parsing the origin."""
    monkeypatch.setattr(
        auth_util,
        "get_secrets_auth_section",
        lambda: AttrDict({"redirect_uri": "http://localhost:{port}/oauth2callback"}),
    )
    assert auth_util.get_origin_from_redirect_uri() == "http://localhost:7777"


@pytest.mark.parametrize(
    ("post_logout_redirect_uri", "id_token", "must_contain", "must_not_contain"),
    [
        (
            "https://myapp.com/oauth2callback",
            None,
            [
                "https://provider.com/logout",
                "client_id=test-client-id",
                "post_logout_redirect_uri",
                "myapp.com",
            ],
            ["id_token_hint"],
        ),
        (
            "https://myapp.com/oauth2callback",
            "eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9",
            ["id_token_hint=eyJhbGciOiJSUzI1NiIsInR5cCI6IkpXVCJ9"],
            [],
        ),
        (
            "http://localhost:8501/oauth2callback",
            None,
            ["http%3A%2F%2Flocalhost%3A8501%2Foauth2callback"],
            [],
        ),
    ],
    ids=["basic", "with_id_token", "url_encoding"],
)
def test_build_logout_url(
    post_logout_redirect_uri: str,
    id_token: str | None,
    must_contain: list[str],
    must_not_contain: list[str],
) -> None:
    """Build logout URLs with correct query encoding and optional ``id_token_hint``."""
    kwargs: dict[str, Any] = {
        "end_session_endpoint": "https://provider.com/logout",
        "client_id": "test-client-id",
        "post_logout_redirect_uri": post_logout_redirect_uri,
    }
    if id_token is not None:
        kwargs["id_token"] = id_token
    result = auth_util.build_logout_url(**kwargs)
    for fragment in must_contain:
        assert fragment in result
    for fragment in must_not_contain:
        assert fragment not in result


def test_build_logout_url_preserves_existing_query() -> None:
    """Append new parameters with ``&`` when the endpoint already has a query."""
    result = auth_util.build_logout_url(
        end_session_endpoint="https://provider.com/logout?existing=value",
        client_id="test-client-id",
        post_logout_redirect_uri="https://myapp.com/oauth2callback",
    )
    assert "existing=value" in result
    assert "client_id=test-client-id" in result
    assert "?existing=value" in result or "existing=value&" in result
    assert result.count("?") == 1


@pytest.mark.parametrize(
    ("auth_section", "provider", "expected"),
    [
        pytest.param(AttrDict({"client_id": "cid"}), "default", {}, id="not_set"),
        pytest.param(
            AttrDict(
                {"client_id": "cid", "logout_params": {"logout_hint": "{login_hint}"}}
            ),
            "default",
            {"logout_hint": "{login_hint}"},
            id="default_provider_uses_auth_table",
        ),
        pytest.param(
            AttrDict(
                {"logout_params": {"federated": "true"}, "okta": {"client_id": "cid"}}
            ),
            "okta",
            {"federated": "true"},
            id="named_provider_falls_back_to_auth_table",
        ),
        pytest.param(
            AttrDict(
                {
                    "logout_params": {"federated": "true"},
                    "cognito": {"logout_params": {"logout_uri": "{client_id}"}},
                }
            ),
            "cognito",
            {"logout_uri": "{client_id}"},
            id="provider_table_replaces_auth_table",
        ),
        pytest.param(
            AttrDict(
                {
                    "logout_params": {"federated": "true"},
                    "cognito": {"logout_params": {}},
                }
            ),
            "cognito",
            {},
            id="empty_provider_table_disables_fallback",
        ),
        pytest.param(
            AttrDict(
                {
                    "logout_params": ["not", "a", "table"],
                    "cognito": {"logout_params": {"federated": "true"}},
                }
            ),
            "cognito",
            {"federated": "true"},
            id="inapplicable_invalid_auth_table_is_ignored",
        ),
        pytest.param(
            AttrDict(
                {
                    "logout_params": {
                        "federated": True,
                        "legacy": False,
                        "max_age": 3,
                        "ratio": 1.5,
                        "id_token_hint": "",
                    }
                }
            ),
            "default",
            {
                "federated": "true",
                "legacy": "false",
                "max_age": "3",
                "ratio": "1.5",
                "id_token_hint": "",
            },
            id="scalars_become_text",
        ),
        pytest.param(
            {"logout_params": {"federated": "true"}},
            "default",
            {"federated": "true"},
            id="plain_dict_section",
        ),
    ],
)
def test_get_logout_params(
    auth_section: Mapping[str, Any], provider: str, expected: dict[str, str]
) -> None:
    """Resolve the ``logout_params`` table that applies to a provider."""
    assert auth_util.get_logout_params(auth_section, provider) == expected


@pytest.mark.parametrize(
    ("auth_section", "provider", "expected_fragments"),
    [
        pytest.param(
            AttrDict({"logout_params": "secret-like"}),
            "default",
            ["in the [auth] section", "it is not a table"],
            id="table_is_string",
        ),
        pytest.param(
            AttrDict({"logout_params": ["secret-like"]}),
            "default",
            ["in the [auth] section", "it is not a table"],
            id="table_is_array",
        ),
        pytest.param(
            AttrDict({"cognito": {"logout_params": {"scopes": ["secret-like"]}}}),
            "cognito",
            ["in the [auth.cognito] section", '"scopes"'],
            id="value_is_array",
        ),
        pytest.param(
            AttrDict(
                {"cognito": {"logout_params": {"extra": {"inner": "secret-like"}}}}
            ),
            "cognito",
            ["in the [auth.cognito] section", '"extra"'],
            id="value_is_nested_table",
        ),
        pytest.param(
            AttrDict({"logout_params": {"since": date(2026, 1, 1)}}),
            "default",
            ["in the [auth] section", '"since"'],
            id="value_is_date",
        ),
    ],
)
def test_get_logout_params_rejects_invalid_table(
    auth_section: AttrDict, provider: str, expected_fragments: list[str]
) -> None:
    """Raise a ``StreamlitAuthError`` that names the section and key, not the value."""
    with pytest.raises(StreamlitAuthError) as exc_info:
        auth_util.get_logout_params(auth_section, provider)

    message = str(exc_info.value)
    assert '"logout_params"' in message
    assert 'logout_params = { logout_hint = "{login_hint}" }' in message
    for fragment in expected_fragments:
        assert fragment in message
    assert "secret-like" not in message
    assert "2026" not in message


@pytest.mark.parametrize(
    ("value", "field_values", "expected_text", "expected_missing"),
    [
        pytest.param(
            "https://x.com/a?b=1", {}, "https://x.com/a?b=1", [], id="literal"
        ),
        pytest.param(
            "user-{sub}/{email}",
            {"sub": "123", "email": "a@b.com"},
            "user-123/a@b.com",
            [],
            id="text_and_fields",
        ),
        pytest.param(
            "{verified}-{admin}-{count}-{ratio}",
            {"verified": True, "admin": False, "count": 0, "ratio": 1.5},
            "true-false-0-1.5",
            [],
            id="booleans_and_numbers",
        ),
        pytest.param(
            "{email}-{tenant}-{groups}-{address}-{nickname}-{email}",
            {"email": "", "groups": ["a"], "address": {"city": "x"}, "nickname": None},
            "-----",
            ["email", "tenant", "groups", "address", "nickname"],
            id="missing_fields_listed_once_in_order",
        ),
        pytest.param(
            "{0.__class__}{email.__class__}{email!r}{email:>20}{weird-key}{}{émail}",
            {"email": "a@b.com", "émail": "x"},
            "{0.__class__}{email.__class__}{email!r}{email:>20}{weird-key}{}{émail}",
            [],
            id="non_placeholders_stay_literal",
        ),
        pytest.param(
            "{{email}}-{cognito:username}",
            {"email": "a@b.com", "cognito:username": "x"},
            "{a@b.com}-{cognito:username}",
            [],
            id="no_escape_syntax_and_colon_names_stay_literal",
        ),
        pytest.param(
            "{name}",
            {"name": "{client_id}", "client_id": "cid"},
            "{client_id}",
            [],
            id="substituted_text_not_expanded",
        ),
    ],
)
def test_resolve_logout_param_template(
    value: str,
    field_values: dict[str, Any],
    expected_text: str,
    expected_missing: list[str],
) -> None:
    """Substitute plain-name placeholders and report the missing fields."""
    assert auth_util._resolve_logout_param_template(value, field_values) == (
        expected_text,
        expected_missing,
    )


_LOGOUT_ENDPOINT = "https://provider.com/logout"
_LOGOUT_CLIENT_ID = "test-client-id"
_LOGOUT_REDIRECT_URI = "https://myapp.com/oauth2callback"
_LOGOUT_DEFAULTS = {
    "client_id": _LOGOUT_CLIENT_ID,
    "post_logout_redirect_uri": _LOGOUT_REDIRECT_URI,
}


@pytest.mark.parametrize(
    ("end_session_endpoint", "id_token", "logout_params", "user_claims", "expected"),
    [
        pytest.param(
            _LOGOUT_ENDPOINT,
            "test-id-token",
            {
                "post_logout_redirect_uri": "",
                "id_token_hint": "",
                "logout_uri": "{post_logout_redirect_uri}",
            },
            None,
            {"client_id": _LOGOUT_CLIENT_ID, "logout_uri": _LOGOUT_REDIRECT_URI},
            id="cognito_rename",
        ),
        pytest.param(
            _LOGOUT_ENDPOINT,
            None,
            {"logout_hint": "{login_hint}"},
            {"login_hint": "hint-123", "email": "a@b.com"},
            {**_LOGOUT_DEFAULTS, "logout_hint": "hint-123"},
            id="entra_logout_hint_from_claim",
        ),
        pytest.param(
            _LOGOUT_ENDPOINT,
            None,
            {"federated": "true", "client_id": "other-client"},
            None,
            {**_LOGOUT_DEFAULTS, "client_id": "other-client", "federated": "true"},
            id="static_param_and_override",
        ),
        pytest.param(
            _LOGOUT_ENDPOINT,
            None,
            {"client_id": ""},
            None,
            {"post_logout_redirect_uri": _LOGOUT_REDIRECT_URI},
            id="remove_default",
        ),
        pytest.param(
            _LOGOUT_ENDPOINT,
            None,
            {"client_id": "{tenant}", "audience": "{tenant}"},
            {"email": "a@b.com"},
            _LOGOUT_DEFAULTS,
            id="skipped_entries_keep_defaults_and_add_nothing",
        ),
        pytest.param(
            _LOGOUT_ENDPOINT,
            None,
            {"x": "{client_id}", "y": "{id_token_hint}"},
            {"client_id": "evil", "id_token_hint": "leaked"},
            {**_LOGOUT_DEFAULTS, "x": _LOGOUT_CLIENT_ID},
            id="default_values_shadow_claims",
        ),
        pytest.param(
            f"{_LOGOUT_ENDPOINT}?id_token_hint=stale&keep=1",
            None,
            {"id_token_hint": ""},
            None,
            {"keep": "1", **_LOGOUT_DEFAULTS},
            id="removal_clears_endpoint_param",
        ),
        pytest.param(
            f"{_LOGOUT_ENDPOINT}?audience=api",
            None,
            {"audience": "{tenant}"},
            None,
            {"audience": "api", **_LOGOUT_DEFAULTS},
            id="skipped_entry_keeps_endpoint_param",
        ),
        pytest.param(
            _LOGOUT_ENDPOINT,
            None,
            {"x": "{0.__class__}{email!r}"},
            {"email": "a@b.com"},
            {**_LOGOUT_DEFAULTS, "x": "{0.__class__}{email!r}"},
            id="format_string_sent_literally",
        ),
    ],
)
def test_build_logout_url_with_logout_params(
    end_session_endpoint: str,
    id_token: str | None,
    logout_params: dict[str, str],
    user_claims: dict[str, Any] | None,
    expected: dict[str, str],
) -> None:
    """Apply ``logout_params`` on top of the default logout query parameters."""
    result = auth_util.build_logout_url(
        end_session_endpoint=end_session_endpoint,
        client_id=_LOGOUT_CLIENT_ID,
        post_logout_redirect_uri=_LOGOUT_REDIRECT_URI,
        id_token=id_token,
        logout_params=logout_params,
        user_claims=user_claims,
    )

    parsed = urlparse(result)
    assert parsed._replace(query="").geturl() == _LOGOUT_ENDPOINT
    assert dict(parse_qsl(parsed.query, keep_blank_values=True)) == expected


def test_build_logout_url_warns_on_skipped_entry() -> None:
    """Log one warning per skipped entry, naming fields but no claim values."""
    with patch.object(auth_util._LOGGER, "warning") as mock_warning:
        result = auth_util.build_logout_url(
            end_session_endpoint=_LOGOUT_ENDPOINT,
            client_id=_LOGOUT_CLIENT_ID,
            post_logout_redirect_uri=_LOGOUT_REDIRECT_URI,
            id_token="test-id-token",
            logout_params={
                "logout_hint": "{email}-{tenant}-{groups}",
                "federated": "true",
            },
            user_claims={"email": "user@example.com", "groups": ["a"]},
        )

    mock_warning.assert_called_once()
    message = mock_warning.call_args.args[0] % mock_warning.call_args.args[1:]
    assert '"logout_hint"' in message
    assert '"tenant", "groups"' in message
    assert "user@example.com" not in message
    assert "test-id-token" not in message

    query = dict(parse_qsl(urlparse(result).query, keep_blank_values=True))
    assert query["federated"] == "true"
    assert "logout_hint" not in query


def test_auth_cache_get_dict() -> None:
    """Verify ``AuthCache.get_dict`` returns the internal cache dictionary."""
    cache = AuthCache()
    cache.set("k1", "v1")
    cache.set("k2", "v2")
    result = cache.get_dict()
    assert result == {"k1": "v1", "k2": "v2"}
    # Verify the returned dict reflects cache contents without relying on identity
    assert isinstance(result, dict)


def test_is_authlib_installed_old_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """``is_authlib_installed`` returns False when Authlib is older than 1.3.2."""
    fake_authlib = MagicMock()
    fake_authlib.__version__ = "1.3.1"
    monkeypatch.setitem(sys.modules, "authlib", fake_authlib)
    assert is_authlib_installed() is False


@_REQUIRES_JOSERFC
def test_provider_token_round_trip_suppresses_auth_warnings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Round-trip provider tokens without surfacing Authlib or key-size warnings."""
    monkeypatch.setattr(auth_util, "get_signing_secret", lambda: "short-secret")

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        token = auth_util.encode_provider_token("google")
        payload = auth_util.decode_provider_token(token)

    assert payload["provider"] == "google"
    assert isinstance(payload["exp"], int)
    assert caught == []


@_REQUIRES_JOSERFC
def test_get_joserfc_signing_key_logs_weak_secret_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Emit a single Streamlit-level log for sub-112-bit ``cookie_secret``s."""
    monkeypatch.setattr(auth_util, "get_signing_secret", lambda: "short-secret")
    auth_util._warn_short_signing_secret_once.cache_clear()

    with patch.object(auth_util._LOGGER, "warning") as mock_warning:
        auth_util._get_joserfc_signing_key()
        auth_util._get_joserfc_signing_key()

    assert mock_warning.call_count == 1
    assert "112 bits" in mock_warning.call_args.args[0]

    # A long-enough secret on a fresh flag must not log.
    auth_util._warn_short_signing_secret_once.cache_clear()
    monkeypatch.setattr(
        auth_util, "get_signing_secret", lambda: "this-secret-is-long-enough"
    )
    with patch.object(auth_util._LOGGER, "warning") as mock_warning:
        auth_util._get_joserfc_signing_key()
    assert mock_warning.call_count == 0


@_REQUIRES_JOSERFC
def test_ensure_joserfc_security_warning_suppressed_is_idempotent() -> None:
    """``_ensure_joserfc_security_warning_suppressed`` does not duplicate filters."""
    from joserfc.errors import SecurityWarning

    with warnings.catch_warnings():
        warnings.resetwarnings()
        auth_util._ensure_joserfc_security_warning_suppressed()
        auth_util._ensure_joserfc_security_warning_suppressed()
        matching = [
            f for f in warnings.filters if f[0] == "ignore" and f[2] is SecurityWarning
        ]
        assert len(matching) == 1


def test_decode_provider_token_expired_raises_streamlit_auth_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject provider tokens whose ``exp`` claim is already in the past."""
    monkeypatch.setattr(auth_util, "get_signing_secret", lambda: "short-secret")
    monkeypatch.setattr(
        auth_util, "_get_provider_token_expiration_timestamp", lambda: 1
    )

    token = auth_util.encode_provider_token("google")

    with pytest.raises(StreamlitAuthError, match="expired"):
        auth_util.decode_provider_token(token)


@_REQUIRES_JOSERFC
@pytest.mark.parametrize(
    ("claims", "expected_message"),
    [
        pytest.param(
            {"exp": 9999999999},
            "provider claim is missing",
            id="missing_provider",
        ),
        pytest.param(
            {"provider": "", "exp": 9999999999},
            "provider claim is empty",
            id="empty_provider",
        ),
        pytest.param(
            {"provider": "google"},
            "exp claim",
            id="missing_exp",
        ),
        pytest.param(
            {"provider": "google", "exp": "bad"},
            "exp claim",
            id="invalid_exp_type",
        ),
    ],
)
def test_decode_provider_token_invalid_claims_raise_streamlit_auth_error(
    claims: dict[str, Any],
    expected_message: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Reject provider tokens when required claims are missing or malformed."""
    monkeypatch.setattr(auth_util, "get_signing_secret", lambda: "short-secret")
    token = _create_test_provider_token(claims)

    with pytest.raises(StreamlitAuthError, match=expected_message):
        auth_util.decode_provider_token(token)


def test_authlib_provider_token_round_trip(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Exercise the real Authlib provider-token helpers end to end."""
    pytest.importorskip("authlib")
    from authlib.deprecate import AuthlibDeprecationWarning

    monkeypatch.setattr(auth_util, "get_signing_secret", lambda: "short-secret")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", AuthlibDeprecationWarning)
        token = auth_util._encode_provider_token_with_authlib("google")
        payload = auth_util._decode_provider_token_with_authlib(token)

    assert payload["provider"] == "google"
    assert isinstance(payload["exp"], int)


def test_encode_provider_token_falls_back_to_authlib(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use the Authlib encoder when ``joserfc`` is unavailable."""
    recorded_providers: list[str] = []

    def mock_encode_with_authlib(provider: str) -> str:
        recorded_providers.append(provider)
        return "fallback-token"

    monkeypatch.setattr(
        auth_util,
        "_encode_provider_token_with_joserfc",
        MagicMock(side_effect=ImportError),
    )
    monkeypatch.setattr(
        auth_util,
        "_encode_provider_token_with_authlib",
        mock_encode_with_authlib,
    )

    assert auth_util.encode_provider_token("google") == "fallback-token"
    assert recorded_providers == ["google"]


def test_decode_provider_token_falls_back_to_authlib(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Use the Authlib decoder when ``joserfc`` is unavailable."""
    monkeypatch.setattr(
        auth_util,
        "_decode_provider_token_with_joserfc",
        MagicMock(side_effect=ImportError),
    )
    monkeypatch.setattr(
        auth_util,
        "_decode_provider_token_with_authlib",
        MagicMock(return_value={"provider": "google", "exp": 1}),
    )

    assert auth_util.decode_provider_token("token") == {
        "provider": "google",
        "exp": 1,
    }


def test_provider_token_round_trips_through_real_authlib_when_joserfc_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Public encode/decode round-trip works end-to-end on the Authlib fallback path.

    The mocked dispatch tests above prove the public helpers pick the Authlib branch
    when joserfc raises ``ImportError``, and ``test_authlib_provider_token_round_trip``
    proves the Authlib helpers work in isolation. This test bridges the two by driving
    the public API with a real Authlib backend, covering the path a user on
    ``Authlib<1.7`` (no transitive joserfc) actually exercises in production.
    """
    pytest.importorskip("authlib")
    from authlib.deprecate import AuthlibDeprecationWarning

    monkeypatch.setattr(auth_util, "get_signing_secret", lambda: "short-secret")
    monkeypatch.setattr(
        auth_util,
        "_encode_provider_token_with_joserfc",
        MagicMock(side_effect=ImportError("joserfc unavailable")),
    )
    monkeypatch.setattr(
        auth_util,
        "_decode_provider_token_with_joserfc",
        MagicMock(side_effect=ImportError("joserfc unavailable")),
    )

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", AuthlibDeprecationWarning)
        token = auth_util.encode_provider_token("google")
        payload = auth_util.decode_provider_token(token)

    assert payload["provider"] == "google"
    assert isinstance(payload["exp"], int)


@pytest.mark.parametrize(
    ("operation", "args"),
    [
        pytest.param("encode_provider_token", ("google",), id="encode"),
        pytest.param("decode_provider_token", ("ignored-token",), id="decode"),
    ],
)
def test_provider_token_raises_install_hint_when_no_jose_backend_available(
    operation: str,
    args: tuple[Any, ...],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Surface the ``streamlit[auth]`` install hint when neither JOSE backend is available.

    Anti-regression for the user-facing error path on installs that have neither
    ``joserfc`` nor ``Authlib`` (e.g. plain ``pip install streamlit`` without the
    ``auth`` extra). Both private helpers are forced to raise ``ImportError`` to
    simulate the missing optional dependencies.
    """
    for helper in (
        "_encode_provider_token_with_joserfc",
        "_encode_provider_token_with_authlib",
        "_decode_provider_token_with_joserfc",
        "_decode_provider_token_with_authlib",
    ):
        monkeypatch.setattr(
            auth_util, helper, MagicMock(side_effect=ImportError("missing"))
        )

    with pytest.raises(StreamlitAuthError, match=r"pip install streamlit\[auth\]"):
        getattr(auth_util, operation)(*args)


def test_set_cookie_with_chunks_rejects_unsplit_cookie_over_budget() -> None:
    """A cookie that needs no splitting still raises when it exceeds the budget."""
    set_calls: list[tuple[str, str]] = []

    def mock_set(name: str, value: str) -> None:
        set_calls.append((name, value))

    value = {"email": "user@example.com"}
    needed = len("c=") + len(create_realistic_signed_value("c", json.dumps(value)))

    with pytest.raises(StreamlitAuthError) as exc_info:
        set_cookie_with_chunks(
            mock_set,
            create_realistic_signed_value,
            "c",
            value,
            cookie_attr_size=0,
            max_header_bytes=needed - 1,
        )

    assert str(exc_info.value) == (
        f"Cookie 'c' needs {needed} bytes of the Cookie request header, but only "
        f"{needed - 1} bytes are available."
    )
    assert set_calls == []


def test_set_cookie_with_chunks_compresses_plain_cookie_over_budget() -> None:
    """A plain cookie under the browser limit but over the budget is compressed to fit."""
    cookies: dict[str, str] = {}

    def mock_set(name: str, value: str) -> None:
        cookies[name] = value

    value = {"token": "x" * 2000}
    plain_bytes = len("c=") + len(create_realistic_signed_value("c", json.dumps(value)))

    header_bytes = set_cookie_with_chunks(
        mock_set,
        create_realistic_signed_value,
        "c",
        value,
        cookie_attr_size=0,
        max_header_bytes=plain_bytes - 1,
    )

    assert set(cookies) == {"c"}
    assert cookies["c"].startswith("z:")
    assert header_bytes < plain_bytes


def test_set_cookie_with_chunks_does_not_split_compressed_cookie_over_budget() -> None:
    """A compressed cookie over the budget raises before any chunk is signed."""
    signed_names: list[str] = []

    def recording_sign(name: str, value: str) -> bytes:
        signed_names.append(name)
        return create_realistic_signed_value(name, value)

    def mock_set(_name: str, _value: str) -> None:
        raise AssertionError("No cookie should be written")

    with pytest.raises(StreamlitAuthError, match="bytes are available"):
        set_cookie_with_chunks(
            mock_set,
            recording_sign,
            "c",
            {"token": secrets.token_urlsafe(10_000)},
            cookie_attr_size=0,
            max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
        )

    # Only the JSON and the compressed form were measured, no chunks.
    assert signed_names == ["c", "c"]


def test_set_cookie_with_chunks_rejects_split_cookie_over_budget() -> None:
    """A split cookie over the budget raises, and nothing is written."""
    cookies: dict[str, str] = {}

    def mock_set(name: str, value: str) -> None:
        cookies[name] = value

    value = {"token": secrets.token_urlsafe(3500)}
    header_bytes = set_cookie_with_chunks(
        mock_set,
        create_realistic_signed_value,
        "c",
        value,
        cookie_attr_size=0,
        max_header_bytes=TEST_COOKIE_HEADER_LIMIT,
    )
    assert cookies["c"] == "chunks-2"

    cookies.clear()
    with pytest.raises(
        StreamlitAuthError,
        match=rf"needs {header_bytes} bytes .* only {header_bytes - 1} bytes",
    ):
        set_cookie_with_chunks(
            mock_set,
            create_realistic_signed_value,
            "c",
            value,
            cookie_attr_size=0,
            max_header_bytes=header_bytes - 1,
        )
    assert cookies == {}


@pytest.mark.parametrize(
    ("secrets_mock", "provider", "expected_substring"),
    [
        pytest.param(
            MagicMock(load_if_toml_exists=MagicMock(return_value=False)),
            "google",
            "authentication provider in `.streamlit/secrets.toml`",
            id="no_secrets_toml",
        ),
        pytest.param(
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(return_value=None),
            ),
            "google",
            "authentication provider in `.streamlit/secrets.toml`",
            id="no_auth_section",
        ),
        pytest.param(
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value=AttrDict(
                        {
                            "cookie_secret": "s",
                        }
                    )
                ),
            ),
            "google",
            '"redirect_uri"',
            id="missing_redirect_uri",
        ),
        pytest.param(
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value=AttrDict(
                        {
                            "redirect_uri": "http://localhost:8501/oauth2callback",
                        }
                    )
                ),
            ),
            "google",
            '"cookie_secret"',
            id="missing_cookie_secret",
        ),
        pytest.param(
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value=AttrDict(
                        {
                            "redirect_uri": "http://localhost:8501/oauth2callback",
                            "cookie_secret": "s",
                        }
                    )
                ),
            ),
            "my_provider",
            "underscore",
            id="provider_name_with_underscore",
        ),
        pytest.param(
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value=AttrDict(
                        {
                            "redirect_uri": "http://localhost:8501/oauth2callback",
                            "cookie_secret": "s",
                        }
                    )
                ),
            ),
            "okta",
            'the authentication provider "okta"',
            id="named_provider_missing_section",
        ),
        pytest.param(
            MagicMock(
                load_if_toml_exists=MagicMock(return_value=True),
                get=MagicMock(
                    return_value=AttrDict(
                        {
                            "redirect_uri": "http://localhost:8501/oauth2callback",
                            "cookie_secret": "s",
                            "google": {
                                "client_id": "id",
                                "client_secret": "secret",
                                "server_metadata_url": "https://example.com/.well-known",
                                "logout_params": {"logout_hint": ["a", "b"]},
                            },
                        }
                    )
                ),
            ),
            "google",
            '"logout_params" in the [auth.google] section',
            id="invalid_provider_logout_params",
        ),
    ],
)
def test_validate_auth_credentials_errors(
    secrets_mock: MagicMock,
    provider: str,
    expected_substring: str,
) -> None:
    """``validate_auth_credentials`` raises ``StreamlitAuthError`` for invalid secrets."""
    with patch("streamlit.auth_util.secrets_singleton", secrets_mock):
        with pytest.raises(StreamlitAuthError) as exc_info:
            validate_auth_credentials(provider)
    assert expected_substring in str(exc_info.value)


def test_validate_auth_credentials_accepts_logout_params() -> None:
    """``validate_auth_credentials`` accepts valid ``logout_params`` tables."""
    provider_section = {
        "client_id": "id",
        "client_secret": "secret",
        "server_metadata_url": "https://example.com/.well-known",
    }
    secrets_mock = MagicMock(
        load_if_toml_exists=MagicMock(return_value=True),
        get=MagicMock(
            return_value=AttrDict(
                {
                    "redirect_uri": "http://localhost:8501/oauth2callback",
                    "cookie_secret": "s",
                    "logout_params": {"federated": True},
                    "google": provider_section,
                    "cognito": {
                        **provider_section,
                        "logout_params": {"id_token_hint": "", "max_age": 3},
                    },
                }
            )
        ),
    )
    with patch("streamlit.auth_util.secrets_singleton", secrets_mock):
        validate_auth_credentials("google")
        validate_auth_credentials("cognito")


def test_validate_auth_credentials_default_provider_section_none() -> None:
    """Default provider raises when ``generate_default_provider_section`` yields None."""
    secrets_mock = MagicMock(
        load_if_toml_exists=MagicMock(return_value=True),
        get=MagicMock(
            return_value=AttrDict(
                {
                    "redirect_uri": "http://localhost:8501/oauth2callback",
                    "cookie_secret": "s",
                }
            )
        ),
    )
    with (
        patch("streamlit.auth_util.secrets_singleton", secrets_mock),
        patch(
            "streamlit.auth_util.generate_default_provider_section",
            return_value=None,
        ),
    ):
        with pytest.raises(StreamlitAuthError) as exc_info:
            validate_auth_credentials("default")
    assert "default authentication provider" in str(exc_info.value)


def test_validate_auth_credentials_default_missing_keys() -> None:
    """Default provider mapping is missing required OAuth keys."""
    secrets_mock = MagicMock(
        load_if_toml_exists=MagicMock(return_value=True),
        get=MagicMock(
            return_value=AttrDict(
                {
                    "redirect_uri": "http://localhost:8501/oauth2callback",
                    "cookie_secret": "s",
                    "default": {},
                }
            )
        ),
    )
    with patch("streamlit.auth_util.secrets_singleton", secrets_mock):
        with pytest.raises(StreamlitAuthError) as exc_info:
            validate_auth_credentials("default")
    msg = str(exc_info.value)
    assert "default authentication provider" in msg
    assert "client_id" in msg


def test_validate_auth_credentials_named_provider_missing_keys() -> None:
    """Named provider section exists but omits required keys."""
    secrets_mock = MagicMock(
        load_if_toml_exists=MagicMock(return_value=True),
        get=MagicMock(
            return_value=AttrDict(
                {
                    "redirect_uri": "http://localhost:8501/oauth2callback",
                    "cookie_secret": "s",
                    "google": {"client_id": "only_id"},
                }
            )
        ),
    )
    with patch("streamlit.auth_util.secrets_singleton", secrets_mock):
        with pytest.raises(StreamlitAuthError) as exc_info:
            validate_auth_credentials("google")
    msg = str(exc_info.value)
    assert 'authentication provider "google"' in msg
    assert "client_secret" in msg


def test_validate_auth_credentials_provider_section_not_mapping() -> None:
    """Provider entry must be a TOML table (mapping), not a scalar or list."""
    secrets_mock = MagicMock(
        load_if_toml_exists=MagicMock(return_value=True),
        get=MagicMock(
            return_value=AttrDict(
                {
                    "redirect_uri": "http://localhost:8501/oauth2callback",
                    "cookie_secret": "s",
                    "google": ["not", "a", "table"],
                }
            )
        ),
    )
    with patch("streamlit.auth_util.secrets_singleton", secrets_mock):
        with pytest.raises(StreamlitAuthError) as exc_info:
            validate_auth_credentials("google")
    assert "must be valid TOML" in str(exc_info.value)


def test_validate_provider_token_claims_rejects_non_string_provider() -> None:
    """A non-string ``provider`` claim is rejected with ``TypeError``."""
    with pytest.raises(TypeError, match="provider claim is invalid"):
        auth_util._validate_provider_token_claims({"provider": 123, "exp": 9999999999})


def test_validate_provider_token_claims_accepts_valid_claims() -> None:
    """Valid claims are returned as a normalized payload with an integer ``exp``."""
    result = auth_util._validate_provider_token_claims(
        {"provider": "google", "exp": 9999999999.0}
    )
    assert result == {"provider": "google", "exp": 9999999999}


def test_encode_provider_token_with_authlib_returns_str_directly(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_encode_provider_token_with_authlib`` returns string tokens without decoding."""
    pytest.importorskip("authlib")
    from authlib.deprecate import AuthlibDeprecationWarning
    from authlib.jose import jwt

    monkeypatch.setattr(auth_util, "get_signing_secret", lambda: "short-secret")
    monkeypatch.setattr(jwt, "encode", lambda *_args, **_kwargs: "encoded-str-token")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", AuthlibDeprecationWarning)
        assert auth_util._encode_provider_token_with_authlib("google") == (
            "encoded-str-token"
        )


def test_decode_provider_token_with_authlib_raises_auth_error_on_invalid_token(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_decode_provider_token_with_authlib`` wraps JOSE decode errors in ``StreamlitAuthError``."""
    pytest.importorskip("authlib")
    from authlib.deprecate import AuthlibDeprecationWarning

    monkeypatch.setattr(auth_util, "get_signing_secret", lambda: "short-secret")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", AuthlibDeprecationWarning)
        with pytest.raises(StreamlitAuthError, match="Error decoding provider token"):
            auth_util._decode_provider_token_with_authlib("not-a-valid-jwt")
