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
import base64
import builtins
import json
import random
import secrets
import time
import uuid
from functools import cache
from http.cookies import SimpleCookie
from typing import Any
from unittest.mock import MagicMock, patch
from urllib.parse import parse_qs, urlparse

import httpx2
import pytest
from authlib.integrations import base_client, starlette_client
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import RSAKey
from starlette.applications import Starlette
from starlette.middleware.sessions import SessionMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient

from streamlit.errors import StreamlitAuthError, StreamlitMissingAuthlibError
from streamlit.runtime.secrets import AttrDict
from streamlit.web.server.starlette import (
    starlette_app_utils,
    starlette_auth_routes,
    starlette_websocket,
)
from streamlit.web.server.starlette.starlette_auth_routes import (
    _AuthlibConfig,
    _create_oauth_client,
    _get_cookie_path,
    _get_origin_from_secrets,
    _get_provider_by_state,
    _get_provider_logout_url,
    _looks_like_provider_section,
    _normalize_nested_config,
    _parse_provider_token,
    create_auth_routes,
)
from streamlit.web.server.starlette.starlette_server_config import (
    AUTH_COOKIE_MAX_AGE_SECONDS,
    TOKENS_COOKIE_NAME,
    USER_COOKIE_NAME,
    XSRF_COOKIE_NAME,
)
from tests.testutil import patch_config_options

TORNADO_SIGNED_USER_COOKIE = (
    "2|1:0|10:1780515959|15:_streamlit_user|68:"
    "eyJvcmlnaW4iOiJodHRwOi8vdGVzdHNlcnZlciIsImlzX2xvZ2dlZF9pbiI6dHJ1ZX0=|"
    "7ff7ecbfa76dacaef4fdf8514aacf239aade7cbd9100178292dd1e9664e5060d"
)
TORNADO_SIGNED_TOKENS_COOKIE = (
    "2|1:0|10:1780515959|22:_streamlit_user_tokens|4:e30=|"
    "59d5f7a7cc7a4d00c6d2e55a37124b1ef32a22d2deffe49f5ffaa1de24a70ed1"
)


def _build_app() -> Starlette:
    async def root(_: Any) -> PlainTextResponse:
        return PlainTextResponse("ok")

    app = Starlette(routes=[*create_auth_routes(""), Route("/", root, methods=["GET"])])
    app.add_middleware(SessionMiddleware, secret_key="test-secret")
    return app


def _auth_cookie_headers(response: Any, cookie_name: str) -> list[str]:
    return [
        header
        for header in response.headers.get_list("set-cookie")
        if header.startswith(f"{cookie_name}=")
    ]


def _has_auth_cookie_deletion(
    response: Any, cookie_name: str, *, path: str | None = None
) -> bool:
    return any(
        "Max-Age=0" in header and (path is None or f"Path={path}" in header)
        for header in _auth_cookie_headers(response, cookie_name)
    )


def _get_auth_cookie_set_header(
    response: Any, cookie_name: str, *, path: str | None = None
) -> str | None:
    return next(
        (
            header
            for header in _auth_cookie_headers(response, cookie_name)
            if f"Max-Age={AUTH_COOKIE_MAX_AGE_SECONDS}" in header
            and (path is None or f"Path={path}" in header)
        ),
        None,
    )


def _patch_callback_token_responses(
    monkeypatch: pytest.MonkeyPatch, *token_responses: dict[str, Any]
) -> None:
    """Patch the OAuth callback so the provider returns these responses in order."""
    responses = iter(token_responses)

    class _DummyClient:
        async def authorize_access_token(self, request: Any) -> dict[str, Any]:
            return next(responses)

    monkeypatch.setattr(
        starlette_auth_routes,
        "_create_oauth_client",
        lambda provider: (_DummyClient(), "/redirect"),
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_provider_by_state",
        lambda request, state: "default",
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_origin_from_secrets",
        lambda: "http://testserver",
    )


def _b64url(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _entra_like_token_response(
    *, group_count: int, role_count: int = 0
) -> dict[str, Any]:
    """Return a token response shaped like one from Microsoft Entra ID.

    The ID token carries one GUID per group, and authlib copies its claims into
    ``userinfo``, which the identity cookie stores. The access token adds
    ``role_count`` GUID roles. A fixed seed keeps the cookie sizes stable.
    """
    rng = random.Random(14290)

    def guid() -> str:
        return str(uuid.UUID(int=rng.getrandbits(128)))

    def jwt(claims: dict[str, Any]) -> str:
        header = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}).encode())
        payload = _b64url(json.dumps(claims).encode())
        return f"{header}.{payload}.{_b64url(rng.randbytes(256))}"

    tenant = guid()
    claims = {
        "aud": guid(),
        "iss": f"https://login.microsoftonline.com/{tenant}/v2.0",
        "iat": 1_797_000_000,
        "exp": 1_797_003_600,
        "email": "jane.doe@contoso.com",
        "groups": [guid() for _ in range(group_count)],
        "name": "Jane Doe",
        "oid": guid(),
        "tid": tenant,
    }
    access_claims = dict(claims, roles=[guid() for _ in range(role_count)])
    return {
        "userinfo": claims,
        "id_token": jwt(claims),
        "access_token": jwt(access_claims),
    }


def _patch_login_with_dummy_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Patch the login flow to use a no-op OAuth client that just redirects."""

    class _DummyClient:
        async def authorize_redirect(
            self, request: Any, redirect_uri: str
        ) -> RedirectResponse:
            return RedirectResponse(redirect_uri)

    monkeypatch.setattr(
        starlette_auth_routes, "_parse_provider_token", lambda token: "default"
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_create_oauth_client",
        lambda provider: (_DummyClient(), "/redirect"),
    )


def _mock_missing_starlette_client_import(missing_module: str) -> Any:
    original_import = builtins.__import__

    def mock_import(
        name: str,
        globals: dict[str, Any] | None = None,
        locals: dict[str, Any] | None = None,
        fromlist: tuple[str, ...] = (),
        level: int = 0,
    ) -> Any:
        if name == "authlib.integrations" and "starlette_client" in fromlist:
            raise ModuleNotFoundError(
                f"No module named '{missing_module}'", name=missing_module
            )
        return original_import(name, globals, locals, fromlist, level)

    return mock_import


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        # Nested dicts and lists are traversed and rebuilt.
        ({"a": {"b": [1, {"c": 2}]}}, {"a": {"b": [1, {"c": 2}]}}),
        ([{"x": 1}, "y"], [{"x": 1}, "y"]),
        # Scalars pass through untouched.
        ("plain", "plain"),
        (42, 42),
        (None, None),
    ],
)
def test_normalize_nested_config(value: Any, expected: Any) -> None:
    """Test that nested config data is normalized recursively for Authlib."""
    assert _normalize_nested_config(value) == expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ({"client_id": "cid"}, True),
        ({"server_metadata_url": "https://example.com"}, True),
        ({"request_token_url": "https://example.com"}, True),
        ({"unrelated": "value"}, False),
        ({}, False),
    ],
)
def test_looks_like_provider_section(value: dict[str, Any], expected: bool) -> None:
    """Test that provider sections are recognized by their characteristic keys."""
    assert _looks_like_provider_section(value) is expected


class TestAuthlibConfig:
    """Tests for the _AuthlibConfig flat lookup adapter."""

    def test_flat_provider_lookup(self) -> None:
        """Test that nested provider keys are exposed via flat Authlib-style keys."""
        config = _AuthlibConfig(
            {"GOOGLE": {"client_id": "cid", "client_secret": "sec"}}
        )
        # Lookup is case-insensitive on both the provider and the parameter.
        assert config.get("GOOGLE_client_id") == "cid"
        assert config.get("google_CLIENT_SECRET") == "sec"

    def test_returns_top_level_key_directly(self) -> None:
        """Test that keys present at the top level are returned as-is."""
        config = _AuthlibConfig({"redirect_uri": "http://localhost/oauth2callback"})
        assert config.get("redirect_uri") == "http://localhost/oauth2callback"

    @pytest.mark.parametrize(
        "key",
        [123, "noseparator", "UNKNOWN_client_id", "GOOGLE_missing"],
        ids=["non-string", "no-separator", "unknown-provider", "unknown-param"],
    )
    def test_get_returns_default_for_unresolvable_key(self, key: object) -> None:
        """Test that keys that cannot be resolved to a provider return the default."""
        config = _AuthlibConfig({"GOOGLE": {"client_id": "cid"}})
        assert config.get(key, "fallback") == "fallback"


@pytest.mark.parametrize(
    "missing_module",
    [
        # Authlib itself is not installed.
        "authlib",
        # Authlib is installed but too old to expose the Starlette integration.
        "authlib.integrations.starlette_client",
    ],
)
def test_create_oauth_client_reports_missing_authlib(
    monkeypatch: pytest.MonkeyPatch, missing_module: str
) -> None:
    """Report the auth extra install hint when Authlib is missing or too old."""
    monkeypatch.setattr(
        builtins, "__import__", _mock_missing_starlette_client_import(missing_module)
    )

    with pytest.raises(StreamlitMissingAuthlibError):
        starlette_auth_routes._create_oauth_client("default")


def test_create_oauth_client_preserves_nested_module_not_found(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Preserve nested import failures from Authlib's Starlette integration."""
    monkeypatch.setattr(
        builtins, "__import__", _mock_missing_starlette_client_import("httpx")
    )

    with pytest.raises(ModuleNotFoundError, match="httpx") as exc_info:
        starlette_auth_routes._create_oauth_client("default")

    assert exc_info.value.name == "httpx"


def _create_client_for_metadata(
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    metadata_url: str,
    metadata_issuer: str,
    **provider_settings: Any,
) -> Any:
    """Create a client from test secrets and mock its metadata response."""
    provider_section: dict[str, Any] = {
        "client_id": "cid",
        "client_secret": "sec",
        "server_metadata_url": metadata_url,
        **provider_settings,
    }
    auth_section = {"redirect_uri": "http://localhost:8501/oauth2callback"}
    monkeypatch.setattr(
        starlette_auth_routes,
        "get_secrets_auth_section",
        lambda: AttrDict(
            {**auth_section, **provider_section}
            if provider == "default"
            else {**auth_section, provider: provider_section}
        ),
    )
    client, _ = _create_oauth_client(provider)
    client.client_kwargs["transport"] = httpx2.MockTransport(
        lambda request: httpx2.Response(200, json={"issuer": metadata_issuer})
    )
    return client


class TestCreateOAuthClientConfig:
    """Tests for _create_oauth_client's config assembly (with Authlib installed)."""

    _SERVER_METADATA_URL = (
        "https://accounts.google.com/.well-known/openid-configuration"
    )

    def test_builds_client_from_auth_section(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that a provider client is built from the secrets auth section."""
        auth_section = MagicMock()
        auth_section.to_dict.return_value = {
            "google": {
                "client_id": "cid",
                "client_secret": "sec",
                "server_metadata_url": self._SERVER_METADATA_URL,
            }
        }
        monkeypatch.setattr(
            starlette_auth_routes, "get_secrets_auth_section", lambda: auth_section
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_redirect_uri",
            lambda section: "http://localhost:8501/oauth2callback",
        )

        client, redirect_uri = _create_oauth_client("google")

        assert client.client_id == "cid"
        assert redirect_uri == "http://localhost:8501/oauth2callback"
        # Default OIDC scope/prompt are injected into client_kwargs.
        assert "openid" in client.client_kwargs["scope"]
        assert client.client_kwargs["prompt"] == "select_account"

    def test_defaults_when_no_auth_section(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that the client falls back to an empty config and root redirect."""
        monkeypatch.setattr(
            starlette_auth_routes, "get_secrets_auth_section", lambda: None
        )

        client, redirect_uri = _create_oauth_client("google")

        assert redirect_uri == "/"
        assert client.client_id is None

    def test_generates_default_provider_section(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that the "default" provider is synthesized from a flat auth section."""
        auth_section = MagicMock()
        # Flat auth section without an explicit "default" provider table.
        auth_section.to_dict.return_value = {
            "redirect_uri": "http://localhost:8501/oauth2callback"
        }
        generated_section = {
            "client_id": "generated-cid",
            "client_secret": "generated-sec",
            "server_metadata_url": self._SERVER_METADATA_URL,
        }
        monkeypatch.setattr(
            starlette_auth_routes, "get_secrets_auth_section", lambda: auth_section
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_redirect_uri",
            lambda section: "http://localhost:8501/oauth2callback",
        )
        generate_mock = MagicMock(return_value=generated_section)
        monkeypatch.setattr(
            starlette_auth_routes,
            "generate_default_provider_section",
            generate_mock,
        )

        client, _ = _create_oauth_client("default")

        generate_mock.assert_called_once_with(auth_section)
        assert client.client_id == "generated-cid"

    @pytest.mark.parametrize(
        ("metadata_url", "provider_settings", "metadata_issuer"),
        [
            pytest.param(
                "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration",
                {},
                "https://login.microsoftonline.com/{tenantid}/v2.0",
                id="entra_common",
            ),
            pytest.param(
                "https://login.microsoftonline.us/organizations/v2.0/.well-known/openid-configuration",
                {},
                "https://login.microsoftonline.us/{tenantid}/v2.0",
                id="entra_us_organizations",
            ),
            pytest.param(
                "https://login.partner.microsoftonline.cn/common/v2.0/.well-known/openid-configuration?appid=cid",
                {},
                "https://login.partner.microsoftonline.cn/{tenantid}/v2.0",
                id="entra_china_with_query",
            ),
            pytest.param(
                "https://login.microsoftonline.com/consumers/v2.0/.well-known/openid-configuration",
                {},
                "https://login.microsoftonline.com/9188040d-6c67-4c5b-b112-36a304b66dad/v2.0",
                id="entra_consumers",
            ),
            pytest.param(
                "https://login.microsoftonline.com/contoso.com/v2.0/.well-known/openid-configuration",
                {
                    "issuer": "https://login.microsoftonline.com/11111111-1111-4111-8111-111111111111/v2.0"
                },
                "https://login.microsoftonline.com/11111111-1111-4111-8111-111111111111/v2.0",
                id="configured_issuer",
            ),
            pytest.param(
                "https://login.microsoftonline.com/common/v2.0/.well-known/openid-configuration",
                {"issuer": "https://issuer.example"},
                "https://issuer.example",
                id="configured_issuer_overrides_entra",
            ),
        ],
    )
    @pytest.mark.parametrize("provider", ["default", "idp"])
    def test_loads_metadata_with_issuer_that_differs_from_url(
        self,
        monkeypatch: pytest.MonkeyPatch,
        provider: str,
        metadata_url: str,
        provider_settings: dict[str, Any],
        metadata_issuer: str,
    ) -> None:
        """Test that a known or configured issuer passes Authlib's issuer check."""
        client = _create_client_for_metadata(
            monkeypatch, provider, metadata_url, metadata_issuer, **provider_settings
        )

        metadata = asyncio.run(client.load_server_metadata())

        assert metadata["issuer"] == metadata_issuer

    @pytest.mark.parametrize("provider", ["default", "idp"])
    def test_can_send_client_credentials_without_url_encoding(
        self, monkeypatch: pytest.MonkeyPatch, provider: str
    ) -> None:
        """Test that client_kwargs can turn off Authlib's URL-encoding of the secret."""
        client = _create_client_for_metadata(
            monkeypatch,
            provider,
            "https://provider.example/.well-known/openid-configuration",
            "https://provider.example",
            client_secret="s+/c",
            client_kwargs={"encode_client_credentials": False},
        )
        token_requests: list[httpx2.Request] = []

        def handle_request(request: httpx2.Request) -> httpx2.Response:
            if request.method == "GET":
                return httpx2.Response(
                    200,
                    json={
                        "issuer": "https://provider.example",
                        "token_endpoint": "https://provider.example/token",
                    },
                )
            token_requests.append(request)
            return httpx2.Response(
                200, json={"access_token": "token", "token_type": "Bearer"}
            )

        client.client_kwargs["transport"] = httpx2.MockTransport(handle_request)

        asyncio.run(client.fetch_access_token(code="code"))

        credentials = base64.b64encode(b"cid:s+/c").decode()
        assert [r.headers["authorization"] for r in token_requests] == [
            f"Basic {credentials}"
        ]

    @pytest.mark.skipif(
        not hasattr(base_client, "MismatchingIssuerError"),
        reason="Authlib validates the metadata issuer only since 1.10",
    )
    @pytest.mark.parametrize(
        ("metadata_url", "metadata_issuer"),
        [
            pytest.param(
                "https://login.microsoftonline.com/contoso.com/v2.0/.well-known/openid-configuration",
                "https://login.microsoftonline.com/11111111-1111-4111-8111-111111111111/v2.0",
                id="entra_tenant_domain",
            ),
            pytest.param(
                "https://login.microsoftonline.com.evil.example/common/v2.0/.well-known/openid-configuration",
                "https://login.microsoftonline.com.evil.example/{tenantid}/v2.0",
                id="lookalike_host",
            ),
        ],
    )
    def test_explains_how_to_configure_mismatching_issuer(
        self,
        monkeypatch: pytest.MonkeyPatch,
        metadata_url: str,
        metadata_issuer: str,
    ) -> None:
        """Test that a rejected issuer names the setting that fixes it."""
        client = _create_client_for_metadata(
            monkeypatch, "idp", metadata_url, metadata_issuer
        )

        with pytest.raises(StreamlitAuthError, match=r'"idp".*set it as `issuer`'):
            asyncio.run(client.load_server_metadata())

    def test_logout_params_do_not_affect_client_registration(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that logout_params tables never reach Authlib's client settings."""
        auth_section = MagicMock()
        # Both logout_params tables reuse a client setting's name as a key.
        auth_section.to_dict.return_value = {
            "logout_params": {"client_id": ""},
            "google": {
                "client_id": "cid",
                "client_secret": "sec",
                "server_metadata_url": self._SERVER_METADATA_URL,
                "logout_params": {"client_id": ""},
            },
        }
        monkeypatch.setattr(
            starlette_auth_routes, "get_secrets_auth_section", lambda: auth_section
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_redirect_uri",
            lambda section: "http://localhost:8501/oauth2callback",
        )

        client, _ = _create_oauth_client("google")

        assert client.client_id == "cid"
        assert client.client_kwargs == {
            "scope": "openid email profile",
            "prompt": "select_account",
        }


def test_redirect_without_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that login redirects to root when no provider is specified."""
    monkeypatch.setenv("STREAMLIT_OAUTH_PROVIDER", "")
    with TestClient(_build_app()) as client:
        response = client.get("/auth/login")
        assert response.status_code == 200
        assert response.text == "ok"


def test_logout_clears_cookie() -> None:
    """Test that logout clears the auth cookie and redirects to root."""
    with TestClient(_build_app()) as client:
        client.cookies.set("_streamlit_user", "value")
        response = client.get("/auth/logout", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers.get("set-cookie")
        follow_up = client.get(response.headers["location"])  # follow redirect manually
        assert follow_up.status_code == 200


def test_logout_clears_chunk_cookies() -> None:
    """Test that logout clears chunk siblings of the auth cookie.

    Logout clears cookies unconditionally, so any ``{cookie_name}_<n>`` chunk
    siblings present in the request must be deleted alongside the main cookie.
    """
    with TestClient(_build_app()) as client:
        client.cookies.set(USER_COOKIE_NAME, "value")
        client.cookies.set(f"{USER_COOKIE_NAME}_1", "chunk-1")
        client.cookies.set(f"{USER_COOKIE_NAME}_2", "chunk-2")

        response = client.get("/auth/logout", follow_redirects=False)

    assert response.status_code == 302
    assert _has_auth_cookie_deletion(response, USER_COOKIE_NAME)
    assert _has_auth_cookie_deletion(response, f"{USER_COOKIE_NAME}_1")
    assert _has_auth_cookie_deletion(response, f"{USER_COOKIE_NAME}_2")


def test_callback_handles_error_query(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that OAuth callback handles error query parameters gracefully."""
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_origin_from_secrets",
        lambda: "http://testserver",
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_provider_by_state",
        lambda request, state: "default",
    )

    app = Starlette(routes=create_auth_routes(""))
    with TestClient(app) as client:
        response = client.get(
            "/oauth2callback?state=abc&error=access_denied&error_description=nope",
            follow_redirects=False,
        )
        assert response.status_code == 302
        assert response.headers["location"].endswith("/")


def test_callback_missing_provider_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that OAuth callback redirects when provider cannot be determined."""
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_origin_from_secrets",
        lambda: "http://testserver",
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_provider_by_state",
        lambda request, state: None,
    )

    app = Starlette(routes=create_auth_routes(""))
    with TestClient(app) as client:
        response = client.get("/oauth2callback?state=abc", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["location"].endswith("/")


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_auth_callback_sets_signed_cookie(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that successful OAuth callback sets a signed auth cookie."""

    async def _dummy_authorize_access_token(self, request: Any) -> dict[str, Any]:
        return {"userinfo": {"email": "user@example.com"}}

    class _DummyClient:
        async def authorize_access_token(self, request: Any) -> dict[str, Any]:
            return await _dummy_authorize_access_token(self, request)

    monkeypatch.setattr(
        starlette_auth_routes,
        "_create_oauth_client",
        lambda provider: (_DummyClient(), "/redirect"),
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_provider_by_state",
        lambda request, state: "default",
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_origin_from_secrets",
        lambda: "http://testserver",
    )

    app = Starlette(routes=create_auth_routes(""))
    with TestClient(app) as client:
        response = client.get("/oauth2callback?state=abc", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["location"].endswith("/")

        cookies = SimpleCookie()
        cookies.load(response.headers["set-cookie"])
        signed_value = cookies["_streamlit_user"].value
        decoded = starlette_app_utils.decode_signed_value(
            "test-secret", "_streamlit_user", signed_value
        )
        assert decoded is not None
        payload = decoded.decode("utf-8")
        assert "user@example.com" in payload
        assert '"is_logged_in": true' in payload.lower()


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_auth_callback_omits_access_token_by_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Access tokens are not persisted unless expose_tokens opts in."""
    _patch_callback_token_responses(
        monkeypatch,
        {
            "userinfo": {"email": "user@example.com"},
            "id_token": "id-tok",
            "access_token": "access-tok",
        },
    )
    monkeypatch.setattr("streamlit.auth_util.get_expose_tokens_config", list)

    with TestClient(_build_app()) as client:
        response = client.get("/oauth2callback?state=abc", follow_redirects=False)
        tokens_cookie = client.cookies[TOKENS_COOKIE_NAME]

    assert response.status_code == 302
    decoded = starlette_app_utils.decode_signed_value(
        "test-secret", TOKENS_COOKIE_NAME, tokens_cookie
    )
    assert decoded is not None
    assert json.loads(decoded) == {"id_token": "id-tok"}


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_auth_callback_redirects_when_auth_cookie_cannot_be_stored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Oversized identity cookies fail login with a redirect instead of HTTP 500."""
    _patch_callback_token_responses(
        monkeypatch, _entra_like_token_response(group_count=300)
    )

    with (
        patch.object(starlette_auth_routes._LOGGER, "warning") as log_warning,
        TestClient(_build_app()) as client,
    ):
        response = client.get("/oauth2callback?state=abc", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"].endswith("/")
    assert _has_auth_cookie_deletion(response, USER_COOKIE_NAME)
    assert _has_auth_cookie_deletion(response, TOKENS_COOKIE_NAME)
    assert _get_auth_cookie_set_header(response, USER_COOKIE_NAME) is None
    log_warning.assert_called_once()
    message = log_warning.call_args.args[0] % log_warning.call_args.args[1:]
    assert message.startswith("Login with provider 'default' failed: ")
    assert "bytes are available" in message
    assert starlette_auth_routes._COOKIE_LIMIT_REMEDY in message
    assert "exc_info" not in log_warning.call_args.kwargs


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_auth_callback_clears_chunks_left_by_larger_login(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A smaller re-login deletes the chunk cookies an earlier login wrote.

    The leftover chunks carry valid signatures, so the invalid-cookie cleanup
    never removes them, and they would inflate every later Cookie header.
    """
    # Both cookie families only split together above the default Cookie header
    # limit, so raise it for the first login.
    monkeypatch.setenv("WEBSOCKETS_MAX_LINE_LENGTH", "16384")
    _patch_callback_token_responses(
        monkeypatch,
        {
            "userinfo": {
                "email": "first@example.com",
                "groups": [secrets.token_hex(32) for _ in range(90)],
            },
            "id_token": secrets.token_hex(3000),
        },
        {"userinfo": {"email": "second@example.com"}, "id_token": "id-tok"},
    )

    with TestClient(_build_app()) as client:
        client.get("/oauth2callback?state=abc", follow_redirects=False)
        first_login_cookies = set(client.cookies)
        response = client.get("/oauth2callback?state=abc", follow_redirects=False)
        second_login_cookies = dict(client.cookies)

    assert {f"{USER_COOKIE_NAME}_1", f"{TOKENS_COOKIE_NAME}_1"} <= first_login_cookies
    assert response.status_code == 302
    assert set(second_login_cookies) == {USER_COOKIE_NAME, TOKENS_COOKIE_NAME}
    user_cookie = starlette_app_utils.decode_signed_value(
        "test-secret", USER_COOKIE_NAME, second_login_cookies[USER_COOKIE_NAME]
    )
    assert user_cookie is not None
    assert json.loads(user_cookie)["email"] == "second@example.com"
    tokens_cookie = starlette_app_utils.decode_signed_value(
        "test-secret", TOKENS_COOKIE_NAME, second_login_cookies[TOKENS_COOKIE_NAME]
    )
    assert tokens_cookie is not None
    assert json.loads(tokens_cookie) == {"id_token": "id-tok"}


@pytest.mark.parametrize(
    (
        "group_count",
        "role_count",
        "expose_tokens",
        "stored_tokens",
        "expected_warnings",
    ),
    [
        pytest.param(100, 0, [], set(), ["No tokens are stored"], id="default_config"),
        pytest.param(
            25,
            110,
            ["id", "access"],
            {"id_token"},
            ["access token isn't stored"],
            id="exposed_access_falls_back_to_id_token",
        ),
        pytest.param(
            100,
            0,
            ["id", "access"],
            set(),
            ["access token isn't stored", "No tokens are stored"],
            id="exposed_access_falls_back_to_no_tokens",
        ),
    ],
)
@patch_config_options({"server.cookieSecret": "test-secret"})
def test_auth_callback_keeps_auth_cookies_within_websocket_header_limit(
    monkeypatch: pytest.MonkeyPatch,
    group_count: int,
    role_count: int,
    expose_tokens: list[str],
    stored_tokens: set[str],
    expected_warnings: list[str],
) -> None:
    """Tokens that don't fit next to the identity cookie are dropped.

    The identity and tokens cookies each fit on their own, but together they
    would push the WebSocket handshake's Cookie line past the 8192 bytes that
    websockets accepts, and the app would never connect.
    """
    _patch_callback_token_responses(
        monkeypatch,
        _entra_like_token_response(group_count=group_count, role_count=role_count),
    )
    monkeypatch.setattr(
        "streamlit.auth_util.get_expose_tokens_config", lambda: expose_tokens
    )

    with (
        patch.object(starlette_auth_routes._LOGGER, "warning") as log_warning,
        TestClient(_build_app()) as client,
    ):
        client.cookies.set(
            XSRF_COOKIE_NAME, starlette_app_utils.generate_xsrf_token_string()
        )
        response = client.get("/oauth2callback?state=abc", follow_redirects=False)
        cookies = dict(client.cookies)

    assert response.status_code == 302
    cookie_line = f"Cookie: {'; '.join(f'{k}={v}' for k, v in cookies.items())}\r\n"
    assert len(cookie_line) <= 8192
    user = starlette_websocket._get_signed_cookie_with_chunks(cookies, USER_COOKIE_NAME)
    assert user is not None
    assert json.loads(user)["email"] == "jane.doe@contoso.com"
    tokens = starlette_websocket._get_signed_cookie_with_chunks(
        cookies, TOKENS_COOKIE_NAME
    )
    assert (set(json.loads(tokens)) if tokens else set()) == stored_tokens
    messages = [call.args[0] % call.args[1:] for call in log_warning.call_args_list]
    for message, expected in zip(messages, expected_warnings, strict=True):
        assert expected in message
        assert "bytes are available" in message
        assert starlette_auth_routes._COOKIE_LIMIT_REMEDY in message


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_auth_callback_cookie_header_limit_follows_websockets_env_var(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Raising WEBSOCKETS_MAX_LINE_LENGTH stores tokens dropped at the default limit."""
    monkeypatch.setenv("WEBSOCKETS_MAX_LINE_LENGTH", "16384")
    _patch_callback_token_responses(
        monkeypatch, _entra_like_token_response(group_count=100)
    )
    monkeypatch.setattr("streamlit.auth_util.get_expose_tokens_config", list)

    with TestClient(_build_app()) as client:
        client.get("/oauth2callback?state=abc", follow_redirects=False)
        cookies = dict(client.cookies)

    tokens = starlette_websocket._get_signed_cookie_with_chunks(
        cookies, TOKENS_COOKIE_NAME
    )
    assert tokens is not None
    assert json.loads(tokens).keys() == {"id_token"}


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_auth_callback_deletes_tokens_cookie_when_provider_returns_no_tokens(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A login without tokens deletes the tokens cookie and chunks of an earlier login."""
    _patch_callback_token_responses(
        monkeypatch,
        {
            "userinfo": {"email": "first@example.com"},
            "id_token": secrets.token_hex(3000),
        },
        {"userinfo": {"email": "second@example.com"}},
    )

    with TestClient(_build_app()) as client:
        client.get("/oauth2callback?state=abc", follow_redirects=False)
        stale_tokens_cookies = {
            name for name in client.cookies if name.startswith(TOKENS_COOKIE_NAME)
        }
        response = client.get("/oauth2callback?state=abc", follow_redirects=False)
        cookies = dict(client.cookies)

    assert f"{TOKENS_COOKIE_NAME}_1" in stale_tokens_cookies
    for name in stale_tokens_cookies:
        assert _has_auth_cookie_deletion(response, name)
    assert _get_auth_cookie_set_header(response, TOKENS_COOKIE_NAME) is None
    assert set(cookies) == {USER_COOKIE_NAME}


def test_login_initializes_session(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that login endpoint initializes a session for OAuth flow."""
    captured_session: dict[str, Any] | None = None

    class _DummyClient:
        async def authorize_redirect(
            self, request: Any, redirect_uri: str
        ) -> RedirectResponse:
            nonlocal captured_session
            captured_session = dict(request.session)
            return RedirectResponse(redirect_uri)

    monkeypatch.setattr(
        starlette_auth_routes,
        "_parse_provider_token",
        lambda token: "default",
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_create_oauth_client",
        lambda provider: (_DummyClient(), "/redirect"),
    )

    with TestClient(_build_app()) as client:
        response = client.get("/auth/login?provider=dummy", follow_redirects=False)
        assert response.status_code == 307
        assert response.headers["location"] == "/redirect"

    assert captured_session is not None


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_login_clears_invalid_auth_cookies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that login clears auth cookies that fail signature validation."""
    _patch_login_with_dummy_client(monkeypatch)

    with TestClient(_build_app()) as client:
        client.cookies.set(USER_COOKIE_NAME, TORNADO_SIGNED_USER_COOKIE)
        client.cookies.set(TOKENS_COOKIE_NAME, TORNADO_SIGNED_TOKENS_COOKIE)

        response = client.get("/auth/login?provider=dummy", follow_redirects=False)

    assert response.status_code == 307
    assert _has_auth_cookie_deletion(response, USER_COOKIE_NAME, path="/")
    assert _has_auth_cookie_deletion(response, TOKENS_COOKIE_NAME, path="/")


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_login_preserves_valid_auth_cookies(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that login does not clear auth cookies with valid signatures."""
    _patch_login_with_dummy_client(monkeypatch)

    valid_user_cookie = starlette_app_utils.create_signed_value(
        "test-secret",
        USER_COOKIE_NAME,
        '{"origin": "http://testserver", "is_logged_in": true}',
    ).decode("utf-8")
    valid_tokens_cookie = starlette_app_utils.create_signed_value(
        "test-secret", TOKENS_COOKIE_NAME, "{}"
    ).decode("utf-8")

    with TestClient(_build_app()) as client:
        client.cookies.set(USER_COOKIE_NAME, valid_user_cookie)
        client.cookies.set(TOKENS_COOKIE_NAME, valid_tokens_cookie)

        response = client.get("/auth/login?provider=dummy", follow_redirects=False)

    assert response.status_code == 307
    assert not _has_auth_cookie_deletion(response, USER_COOKIE_NAME)
    assert not _has_auth_cookie_deletion(response, TOKENS_COOKIE_NAME)


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_login_clears_only_invalid_tokens_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that login clears the tokens cookie alone when the user cookie is valid."""
    _patch_login_with_dummy_client(monkeypatch)

    valid_user_cookie = starlette_app_utils.create_signed_value(
        "test-secret",
        USER_COOKIE_NAME,
        '{"origin": "http://testserver", "is_logged_in": true}',
    ).decode("utf-8")

    with TestClient(_build_app()) as client:
        client.cookies.set(USER_COOKIE_NAME, valid_user_cookie)
        client.cookies.set(TOKENS_COOKIE_NAME, TORNADO_SIGNED_TOKENS_COOKIE)

        response = client.get("/auth/login?provider=dummy", follow_redirects=False)

    assert response.status_code == 307
    assert _has_auth_cookie_deletion(response, TOKENS_COOKIE_NAME, path="/")
    assert not _has_auth_cookie_deletion(response, USER_COOKIE_NAME)


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_login_clears_orphaned_chunk_cookies_for_invalid_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that login clears orphaned chunk cookies when the main cookie is invalid.

    When a chunked auth cookie was signed with a rotated secret, the main cookie
    can no longer be decoded to read its chunk count, so the chunk siblings must
    be cleared by name to avoid leaving them orphaned in the browser.
    """
    _patch_login_with_dummy_client(monkeypatch)

    with TestClient(_build_app()) as client:
        client.cookies.set(USER_COOKIE_NAME, TORNADO_SIGNED_USER_COOKIE)
        client.cookies.set(f"{USER_COOKIE_NAME}_1", "stale-chunk-1")
        client.cookies.set(f"{USER_COOKIE_NAME}_2", "stale-chunk-2")

        response = client.get("/auth/login?provider=dummy", follow_redirects=False)

    assert response.status_code == 307
    assert _has_auth_cookie_deletion(response, USER_COOKIE_NAME)
    assert _has_auth_cookie_deletion(response, f"{USER_COOKIE_NAME}_1")
    assert _has_auth_cookie_deletion(response, f"{USER_COOKIE_NAME}_2")


@patch_config_options({"server.cookieSecret": "test-secret"})
def test_login_preserves_chunk_cookies_for_valid_cookie(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that a valid main cookie does not trigger chunk-sibling deletion.

    During login, cookie clearing is gated by ``_clear_invalid_auth_cookies``,
    which only fires for cookies that fail signature validation. A valid main
    cookie therefore must not have its chunk siblings deleted.
    """
    _patch_login_with_dummy_client(monkeypatch)

    valid_user_cookie = starlette_app_utils.create_signed_value(
        "test-secret",
        USER_COOKIE_NAME,
        '{"origin": "http://testserver", "is_logged_in": true}',
    ).decode("utf-8")

    with TestClient(_build_app()) as client:
        client.cookies.set(USER_COOKIE_NAME, valid_user_cookie)
        client.cookies.set(f"{USER_COOKIE_NAME}_1", "some-chunk")

        response = client.get("/auth/login?provider=dummy", follow_redirects=False)

    assert response.status_code == 307
    assert not _has_auth_cookie_deletion(response, USER_COOKIE_NAME)
    assert not _has_auth_cookie_deletion(response, f"{USER_COOKIE_NAME}_1")


@patch_config_options(
    {"server.cookieSecret": "test-secret", "server.baseUrlPath": "myapp"}
)
def test_login_clears_invalid_auth_cookies_at_base_and_root_path(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that login clears invalid auth cookies at both the base and root paths."""
    _patch_login_with_dummy_client(monkeypatch)

    app = Starlette(routes=create_auth_routes("/myapp"))
    with TestClient(app) as client:
        client.cookies.set(USER_COOKIE_NAME, TORNADO_SIGNED_USER_COOKIE)
        client.cookies.set(TOKENS_COOKIE_NAME, TORNADO_SIGNED_TOKENS_COOKIE)

        response = client.get(
            "/myapp/auth/login?provider=dummy", follow_redirects=False
        )

    assert response.status_code == 307
    assert _has_auth_cookie_deletion(response, USER_COOKIE_NAME, path="/myapp")
    assert _has_auth_cookie_deletion(response, USER_COOKIE_NAME, path="/")
    assert _has_auth_cookie_deletion(response, TOKENS_COOKIE_NAME, path="/myapp")
    assert _has_auth_cookie_deletion(response, TOKENS_COOKIE_NAME, path="/")


def test_clearing_user_cookie_preserves_tokens_cookie() -> None:
    """Test that clearing the user cookie never touches the tokens cookie.

    ``_streamlit_user`` is a literal prefix of ``_streamlit_user_tokens``, so the
    chunk scan must rely on the numeric-suffix check to avoid deleting the tokens
    cookie (or its chunks) when clearing the user cookie.
    """
    cookie_header = (
        f"{USER_COOKIE_NAME}=u; {USER_COOKIE_NAME}_1=c1; "
        f"{TOKENS_COOKIE_NAME}=t; {TOKENS_COOKIE_NAME}_1=t1"
    )
    request = Request(
        {"type": "http", "headers": [(b"cookie", cookie_header.encode("latin-1"))]}
    )
    response = Response()

    starlette_auth_routes._clear_single_auth_cookie_and_chunks(
        response, request, USER_COOKIE_NAME
    )

    set_cookie_headers = response.headers.getlist("set-cookie")

    def _is_deleted(cookie_name: str) -> bool:
        return any(
            header.startswith(f"{cookie_name}=") and "Max-Age=0" in header
            for header in set_cookie_headers
        )

    assert _is_deleted(USER_COOKIE_NAME)
    assert _is_deleted(f"{USER_COOKIE_NAME}_1")
    assert not _is_deleted(TOKENS_COOKIE_NAME)
    assert not _is_deleted(f"{TOKENS_COOKIE_NAME}_1")


def test_callback_missing_origin_redirects(monkeypatch: pytest.MonkeyPatch) -> None:
    """Test redirect when origin cannot be determined from secrets."""
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_origin_from_secrets",
        lambda: None,  # Simulate missing redirect_uri
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_provider_by_state",
        lambda request, state: "default",
    )

    app = Starlette(routes=create_auth_routes(""))
    with TestClient(app) as client:
        response = client.get("/oauth2callback?state=abc", follow_redirects=False)
        assert response.status_code == 302
        assert response.headers["location"].endswith("/")


def test_callback_token_exchange_failure_clears_auth_cookies(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Test that OAuth token exchange failures log users out gracefully."""

    class _DummyClient:
        async def authorize_access_token(self, request: Any) -> dict[str, Any]:
            raise RuntimeError("invalid code verifier")

    monkeypatch.setattr(
        starlette_auth_routes,
        "_create_oauth_client",
        lambda provider: (_DummyClient(), "/redirect"),
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_provider_by_state",
        lambda request, state: "default",
    )
    monkeypatch.setattr(
        starlette_auth_routes,
        "_get_origin_from_secrets",
        lambda: "http://testserver",
    )

    app = Starlette(routes=create_auth_routes(""))
    with TestClient(app) as client:
        client.cookies.set(USER_COOKIE_NAME, "stale-user-cookie")
        client.cookies.set(TOKENS_COOKIE_NAME, "stale-token-cookie")

        response = client.get("/oauth2callback?state=abc", follow_redirects=False)

    assert response.status_code == 302
    assert response.headers["location"].endswith("/")

    set_cookie_headers = response.headers.get_list("set-cookie")
    assert any(
        header.startswith(f"{USER_COOKIE_NAME}=") and "Max-Age=0" in header
        for header in set_cookie_headers
    )
    assert any(
        header.startswith(f"{TOKENS_COOKIE_NAME}=") and "Max-Age=0" in header
        for header in set_cookie_headers
    )


_ENTRA_ISSUER_TEMPLATE = "https://login.microsoftonline.com/{tenantid}/v2.0"
_ENTRA_TENANT_ID = "aaaabbbb-0000-cccc-1111-dddd2222eeee"
_OTHER_ENTRA_TENANT_ID = "bbbbcccc-1111-dddd-2222-eeee3333ffff"

# Authlib 1.10+ wraps joserfc's claim error in an OAuthError.
_INVALID_ISS_ERRORS = (JoseError, starlette_client.OAuthError)


@cache
def _rsa_signing_key() -> RSAKey:
    """Return one RSA key shared by the tests, because generating it is slow."""
    return RSAKey.generate_key(2048)


def _entra_issuer(tenant_id: str) -> str:
    return _ENTRA_ISSUER_TEMPLATE.replace("{tenantid}", tenant_id)


def _parse_signed_id_token(
    metadata_issuer: str, claims: dict[str, Any], key_issuer: str | None = None
) -> Any:
    """Sign an ID token and parse it with Streamlit's OAuth client."""
    signing_key = _rsa_signing_key()
    public_jwk = {**signing_key.as_dict(private=False), "kid": "key-1"}
    if key_issuer is not None:
        public_jwk["issuer"] = key_issuer
    now = int(time.time())
    id_token = jwt.encode(
        {"alg": "RS256", "kid": "key-1"},
        {
            "sub": "user",
            "aud": "client-id",
            "iat": now,
            "exp": now + 300,
            "nonce": "nonce",
            **claims,
        },
        signing_key,
    )
    oauth_class = starlette_auth_routes._create_streamlit_oauth_class(starlette_client)
    # Serve the key set from jwks_uri, as Entra's metadata does, so Authlib
    # fetches it inside parse_id_token like in a real callback.
    client = oauth_class.oauth2_client_cls(
        MagicMock(),
        "default",
        client_id="client-id",
        issuer=metadata_issuer,
        jwks_uri="https://provider.example/keys",
        client_kwargs={
            "transport": httpx2.MockTransport(
                lambda request: httpx2.Response(200, json={"keys": [public_jwk]})
            )
        },
    )
    # Authlib's authorize_access_token passes these keyword arguments.
    return asyncio.run(
        client.parse_id_token(
            {"id_token": id_token, "access_token": "access-token"},
            nonce="nonce",
            claims_options=None,
            claims_cls=None,
            leeway=120,
        )
    )


class TestStreamlitStarletteOAuth:
    """Tests for Streamlit-specific Authlib Starlette behavior."""

    @pytest.mark.parametrize(
        "key_issuer",
        [
            pytest.param(_ENTRA_ISSUER_TEMPLATE, id="key_for_any_tenant"),
            pytest.param(_entra_issuer(_ENTRA_TENANT_ID), id="key_for_token_tenant"),
            pytest.param(None, id="key_without_issuer"),
        ],
    )
    def test_accepts_entra_multi_tenant_issuer(self, key_issuer: str | None) -> None:
        """Test that Entra's ``{tenantid}`` issuer accepts the token's tenant."""
        userinfo = _parse_signed_id_token(
            _ENTRA_ISSUER_TEMPLATE,
            {"iss": _entra_issuer(_ENTRA_TENANT_ID), "tid": _ENTRA_TENANT_ID},
            key_issuer=key_issuer,
        )

        assert userinfo["tid"] == _ENTRA_TENANT_ID

    @pytest.mark.parametrize(
        ("iss", "tid", "key_issuer"),
        [
            pytest.param(
                _entra_issuer(_OTHER_ENTRA_TENANT_ID),
                _ENTRA_TENANT_ID,
                _ENTRA_ISSUER_TEMPLATE,
                id="iss_from_other_tenant",
            ),
            pytest.param(
                _entra_issuer("contoso"),
                "contoso",
                _ENTRA_ISSUER_TEMPLATE,
                id="tid_not_a_guid",
            ),
            pytest.param(
                _entra_issuer(_ENTRA_TENANT_ID),
                _ENTRA_TENANT_ID,
                _entra_issuer(_OTHER_ENTRA_TENANT_ID),
                id="key_scoped_to_other_tenant",
            ),
        ],
    )
    def test_rejects_invalid_entra_multi_tenant_issuer(
        self, iss: str, tid: str, key_issuer: str
    ) -> None:
        """Test that Entra issuers must match the tenant and the signing key."""
        with pytest.raises(_INVALID_ISS_ERRORS, match=r"invalid_claim.*iss"):
            _parse_signed_id_token(
                _ENTRA_ISSUER_TEMPLATE,
                {"iss": iss, "tid": tid},
                key_issuer=key_issuer,
            )

    def test_rejects_entra_issuer_for_unknown_signing_key(self) -> None:
        """Test that the Entra issuer check fails closed for an unknown key ID."""
        claims = MagicMock(header={"kid": "unknown-key"})
        claims.get.return_value = _ENTRA_TENANT_ID

        assert not starlette_auth_routes._is_valid_entra_tenant_issuer(
            claims,
            _entra_issuer(_ENTRA_TENANT_ID),
            _ENTRA_ISSUER_TEMPLATE,
            {"keys": [{"kid": "key-1", "issuer": _ENTRA_ISSUER_TEMPLATE}]},
        )

    def test_requires_exact_match_for_fixed_issuers(self) -> None:
        """Test that issuers without ``{tenantid}`` still need an exact match."""
        userinfo = _parse_signed_id_token(
            "https://provider.example", {"iss": "https://provider.example"}
        )
        assert userinfo["iss"] == "https://provider.example"

        with pytest.raises(_INVALID_ISS_ERRORS, match=r"invalid_claim.*iss"):
            _parse_signed_id_token(
                "https://provider.example", {"iss": "https://other.example"}
            )

    def test_enables_s256_pkce_from_provider_metadata(self) -> None:
        """Test that S256 provider metadata generates PKCE authorize data."""
        oauth_class = starlette_auth_routes._create_streamlit_oauth_class(
            starlette_client
        )
        client = oauth_class.oauth2_client_cls(
            MagicMock(),
            "default",
            client_id="client-id",
            client_kwargs={"scope": "openid email profile"},
            authorization_endpoint="https://provider.example/authorize",
            code_challenge_methods_supported=["plain", "S256"],
        )

        auth_context = asyncio.run(
            client.create_authorization_url("http://localhost:8501/oauth2callback")
        )

        parsed_url = urlparse(auth_context["url"])
        query_params = parse_qs(parsed_url.query)

        assert client.client_kwargs["code_challenge_method"] == "S256"
        assert "code_verifier" in auth_context
        assert query_params["code_challenge_method"] == ["S256"]
        assert "code_challenge" in query_params
        assert "code_verifier" not in query_params

    def test_does_not_enable_pkce_without_s256_provider_metadata(self) -> None:
        """Test that PKCE is not forced for providers that do not advertise S256."""
        oauth_class = starlette_auth_routes._create_streamlit_oauth_class(
            starlette_client
        )
        client = oauth_class.oauth2_client_cls(
            MagicMock(),
            "default",
            client_id="client-id",
            client_kwargs={"scope": "openid email profile"},
            authorization_endpoint="https://provider.example/authorize",
            code_challenge_methods_supported=["plain"],
        )

        auth_context = asyncio.run(
            client.create_authorization_url("http://localhost:8501/oauth2callback")
        )

        parsed_url = urlparse(auth_context["url"])
        query_params = parse_qs(parsed_url.query)

        assert "code_challenge_method" not in client.client_kwargs
        assert "code_verifier" not in auth_context
        assert "code_challenge_method" not in query_params
        assert "code_challenge" not in query_params


class TestCookiePath:
    """Tests for _get_cookie_path function."""

    @patch_config_options({"server.baseUrlPath": ""})
    def test_returns_root_when_no_base_path(self) -> None:
        """Test that root path is returned when no base URL is configured."""
        assert _get_cookie_path() == "/"

    @patch_config_options({"server.baseUrlPath": "myapp"})
    def test_returns_base_path_with_leading_slash(self) -> None:
        """Test that base path is returned with leading slash."""
        assert _get_cookie_path() == "/myapp"

    @patch_config_options({"server.baseUrlPath": "/myapp"})
    def test_handles_leading_slash_in_config(self) -> None:
        """Test that leading slash in config is handled correctly."""
        assert _get_cookie_path() == "/myapp"

    @patch_config_options({"server.baseUrlPath": "myapp/"})
    def test_removes_trailing_slash(self) -> None:
        """Test that trailing slash is removed from path."""
        assert _get_cookie_path() == "/myapp"

    @patch_config_options({"server.baseUrlPath": "/myapp/"})
    def test_handles_both_leading_and_trailing_slashes(self) -> None:
        """Test that both leading and trailing slashes are handled."""
        assert _get_cookie_path() == "/myapp"


class TestAuthCookieFlags:
    """Tests for auth cookie flags (httponly, samesite, path)."""

    @patch_config_options({"server.baseUrlPath": "myapp"})
    def test_set_auth_cookie_uses_full_cookie_attribute_size(self) -> None:
        """Test that auth cookie chunking accounts for all emitted attributes."""
        captured_calls: list[tuple[str, int]] = []

        def mock_set_cookie_with_chunks(
            set_single_cookie_fn: Any,
            create_signed_value_fn: Any,
            cookie_name: str,
            value: dict[str, Any],
            *,
            cookie_attr_size: int,
            max_header_bytes: int,
        ) -> int:
            captured_calls.append((cookie_name, cookie_attr_size))
            return 0

        response = PlainTextResponse("ok")
        request = Request({"type": "http", "headers": []})
        original_set_cookie_with_chunks = starlette_auth_routes.set_cookie_with_chunks
        starlette_auth_routes.set_cookie_with_chunks = mock_set_cookie_with_chunks
        try:
            asyncio.run(
                starlette_auth_routes._set_auth_cookie(
                    response,
                    {"email": "user@example.com"},
                    {"access_token": "token"},
                    request=request,
                )
            )
        finally:
            starlette_auth_routes.set_cookie_with_chunks = (
                original_set_cookie_with_chunks
            )

        expected_attr_size = len(
            f"; Path=/myapp; HttpOnly; SameSite=lax; "
            f"Max-Age={AUTH_COOKIE_MAX_AGE_SECONDS}"
        )
        assert captured_calls == [
            (USER_COOKIE_NAME, expected_attr_size),
            (TOKENS_COOKIE_NAME, expected_attr_size),
        ]

    @patch_config_options(
        {"server.cookieSecret": "test-secret", "server.baseUrlPath": ""}
    )
    def test_set_auth_cookie_clears_leftover_user_and_token_chunks(self) -> None:
        """A smaller re-login deletes leftover numbered chunk cookies for both names."""
        chunk_names = [
            f"{USER_COOKIE_NAME}_1",
            f"{USER_COOKIE_NAME}_2",
            f"{TOKENS_COOKIE_NAME}_1",
            f"{TOKENS_COOKIE_NAME}_2",
            f"{TOKENS_COOKIE_NAME}_3",
        ]
        cookie_header = "; ".join(
            [
                f"{USER_COOKIE_NAME}=chunks-2",
                f"{TOKENS_COOKIE_NAME}=chunks-3",
                *(f"{name}=old" for name in chunk_names),
            ]
        )
        request = Request(
            {
                "type": "http",
                "headers": [(b"cookie", cookie_header.encode("latin-1"))],
            }
        )
        response = PlainTextResponse("ok")
        asyncio.run(
            starlette_auth_routes._set_auth_cookie(
                response,
                {"email": "user@example.com"},
                {"id_token": "id-token"},
                request=request,
            )
        )

        set_cookie_headers = response.headers.getlist("set-cookie")
        deleted_names = {
            header.split("=", 1)[0]
            for header in set_cookie_headers
            if "Max-Age=0" in header
        }
        written_names = {
            header.split("=", 1)[0]
            for header in set_cookie_headers
            if f"Max-Age={AUTH_COOKIE_MAX_AGE_SECONDS}" in header
        }
        assert set(chunk_names) <= deleted_names
        assert {USER_COOKIE_NAME, TOKENS_COOKIE_NAME} <= written_names

    @patch_config_options(
        {"server.cookieSecret": "test-secret", "server.baseUrlPath": ""}
    )
    def test_set_auth_cookie_writes_reused_chunk_names_after_deleting_them(
        self,
    ) -> None:
        """A chunk name that is both leftover and rewritten ends with the write.

        Browsers apply Set-Cookie headers in order, so the deletion of a leftover
        chunk must come before the new chunk with the same name. Checks the raw
        headers because TestClient's cookie jar hides a reversed order.
        """
        leftover_names = [f"{TOKENS_COOKIE_NAME}_{index}" for index in (1, 2, 3)]
        cookie_header = "; ".join(
            [
                f"{TOKENS_COOKIE_NAME}=chunks-3",
                *(f"{name}=old" for name in leftover_names),
            ]
        )
        request = Request(
            {
                "type": "http",
                "headers": [(b"cookie", cookie_header.encode("latin-1"))],
            }
        )
        response = PlainTextResponse("ok")
        asyncio.run(
            starlette_auth_routes._set_auth_cookie(
                response,
                {"email": "user@example.com"},
                {"id_token": secrets.token_hex(3000)},
                request=request,
            )
        )

        set_cookie_headers = response.headers.getlist("set-cookie")

        def headers_for(name: str) -> list[str]:
            return [h for h in set_cookie_headers if h.startswith(f"{name}=")]

        write_attr = f"Max-Age={AUTH_COOKIE_MAX_AGE_SECONDS}"
        reused_names = [
            name
            for name in leftover_names
            if any(write_attr in header for header in headers_for(name))
        ]
        assert f"{TOKENS_COOKIE_NAME}_1" in reused_names
        for name in reused_names:
            headers = headers_for(name)
            assert any("Max-Age=0" in header for header in headers)
            assert write_attr in headers[-1]

    @patch_config_options(
        {"server.cookieSecret": "test-secret", "server.baseUrlPath": ""}
    )
    def test_auth_cookie_has_correct_flags(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that auth cookie is set with correct security flags."""

        async def _dummy_authorize_access_token(self, request: Any) -> dict[str, Any]:
            return {
                "userinfo": {"email": "user@example.com"},
                "id_token": "test-id-token",
            }

        class _DummyClient:
            async def authorize_access_token(self, request: Any) -> dict[str, Any]:
                return await _dummy_authorize_access_token(self, request)

        monkeypatch.setattr(
            starlette_auth_routes,
            "_create_oauth_client",
            lambda provider: (_DummyClient(), "/redirect"),
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_provider_by_state",
            lambda request, state: "default",
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_origin_from_secrets",
            lambda: "http://testserver",
        )

        app = Starlette(routes=create_auth_routes(""))
        with TestClient(app) as client:
            response = client.get("/oauth2callback?state=abc", follow_redirects=False)
            assert response.status_code == 302

            set_cookie_headers = response.headers.get_list("set-cookie")
            user_cookie_header = next(
                (h for h in set_cookie_headers if h.startswith("_streamlit_user=")),
                None,
            )
            assert user_cookie_header is not None, "User cookie not found"

            cookies = SimpleCookie()
            cookies.load(user_cookie_header)
            cookie = cookies["_streamlit_user"]

            # Check httponly flag
            assert cookie["httponly"] is True

            # Check samesite flag
            assert cookie["samesite"].lower() == "lax"

            # Check path flag (should be "/" when no baseUrlPath)
            assert cookie["path"] == "/"

            # Check max-age is present and equals 30 days.
            assert cookie["max-age"] == str(AUTH_COOKIE_MAX_AGE_SECONDS)

            # Same persistence check on the tokens cookie.
            tokens_cookie_header = next(
                (
                    h
                    for h in set_cookie_headers
                    if h.startswith(f"{TOKENS_COOKIE_NAME}=")
                ),
                None,
            )
            assert tokens_cookie_header is not None, "Tokens cookie not found"
            tokens_cookies = SimpleCookie()
            tokens_cookies.load(tokens_cookie_header)
            assert tokens_cookies[TOKENS_COOKIE_NAME]["max-age"] == str(
                AUTH_COOKIE_MAX_AGE_SECONDS
            )

    @patch_config_options(
        {"server.cookieSecret": "test-secret", "server.baseUrlPath": "myapp"}
    )
    def test_auth_cookie_path_matches_base_url(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that auth cookie path matches the configured baseUrlPath."""

        async def _dummy_authorize_access_token(self, request: Any) -> dict[str, Any]:
            return {
                "userinfo": {"email": "user@example.com"},
                "id_token": "test-id-token",
            }

        class _DummyClient:
            async def authorize_access_token(self, request: Any) -> dict[str, Any]:
                return await _dummy_authorize_access_token(self, request)

        monkeypatch.setattr(
            starlette_auth_routes,
            "_create_oauth_client",
            lambda provider: (_DummyClient(), "/redirect"),
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_provider_by_state",
            lambda request, state: "default",
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_origin_from_secrets",
            lambda: "http://testserver",
        )

        app = Starlette(routes=create_auth_routes("/myapp"))
        with TestClient(app) as client:
            response = client.get(
                "/myapp/oauth2callback?state=abc", follow_redirects=False
            )
            assert response.status_code == 302

            user_cookie_header = _get_auth_cookie_set_header(
                response, USER_COOKIE_NAME, path="/myapp"
            )
            assert user_cookie_header is not None, "User cookie not found"

            cookies = SimpleCookie()
            cookies.load(user_cookie_header)
            cookie = cookies["_streamlit_user"]

            # Check path matches baseUrlPath
            assert cookie["path"] == "/myapp"
            assert _has_auth_cookie_deletion(response, USER_COOKIE_NAME, path="/")
            assert _has_auth_cookie_deletion(response, TOKENS_COOKIE_NAME, path="/")

    @patch_config_options({"server.baseUrlPath": "myapp"})
    def test_logout_clears_cookie_with_correct_path(self) -> None:
        """Test that logout clears the cookie with the same path it was set with."""

        async def root(_: Any) -> PlainTextResponse:
            return PlainTextResponse("ok")

        app = Starlette(
            routes=[
                *create_auth_routes("/myapp"),
                Route("/myapp/", root, methods=["GET"]),
            ]
        )

        with TestClient(app) as client:
            client.cookies.set("_streamlit_user", "value", path="/myapp")
            response = client.get("/myapp/auth/logout", follow_redirects=False)
            assert response.status_code == 302

            assert _has_auth_cookie_deletion(response, USER_COOKIE_NAME, path="/myapp")
            assert _has_auth_cookie_deletion(response, USER_COOKIE_NAME, path="/")


class TestParseProviderToken:
    """Tests for _parse_provider_token function."""

    def test_returns_none_for_none_input(self) -> None:
        """Test that None input returns None."""
        assert _parse_provider_token(None) is None

    def test_returns_none_for_invalid_token(self) -> None:
        """Test that an invalid/malformed token returns None."""
        assert _parse_provider_token("invalid-token") is None
        assert _parse_provider_token("") is None

    def test_extracts_provider_from_valid_token(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that provider is extracted from a valid token."""
        # Mock decode_provider_token where it's imported (in starlette_auth_routes)
        monkeypatch.setattr(
            starlette_auth_routes,
            "decode_provider_token",
            lambda token: {"provider": "google"},
        )
        assert _parse_provider_token("valid-token") == "google"


class TestGetProviderByState:
    """Tests for _get_provider_by_state function."""

    def test_returns_none_for_none_state(self) -> None:
        """Test that None state returns None (early-return path, no session access)."""
        assert _get_provider_by_state(MagicMock(), None) is None

    def test_returns_none_for_unknown_state(self) -> None:
        """Test that an unknown state code returns None."""

        mock_request = MagicMock()
        mock_request.session = {}
        assert _get_provider_by_state(mock_request, "unknown_state") is None

    def test_extracts_provider_from_session(self) -> None:
        """Test that provider is extracted from a matching session entry."""
        mock_request = MagicMock()
        # Session value structure doesn't matter; only the key format is parsed
        mock_request.session = {"_state_google_abc123": {}}

        assert _get_provider_by_state(mock_request, "abc123") == "google"

    def test_handles_malformed_session_keys(self) -> None:
        """Test that malformed session keys are skipped gracefully."""
        mock_request = MagicMock()
        mock_request.session = {
            "malformed_key": {},
            "_state_github_validstate123": {},
        }

        # Should find the valid key when querying with the state code
        assert _get_provider_by_state(mock_request, "validstate123") == "github"
        # Should return None for a state code that doesn't exist in the session
        assert _get_provider_by_state(mock_request, "nonexistentstate") is None

    def test_ignores_keys_without_state_prefix(self) -> None:
        """Test that session keys without '_state_' prefix are ignored."""
        mock_request = MagicMock()
        # These keys split into 4 parts but don't have the _state_ prefix
        mock_request.session = {
            "user_id_abcd_1234": {},  # Could be mistaken for state key
            "other_data_xyz_5678": {},  # Another potential false positive
            "_state_google_realstate123": {},  # Valid Authlib state key
        }

        # Only the valid _state_ prefixed key should be recognized
        assert _get_provider_by_state(mock_request, "realstate123") == "google"
        # The false positives should not be matched
        assert _get_provider_by_state(mock_request, "1234") is None
        assert _get_provider_by_state(mock_request, "5678") is None

    def test_handles_state_code_with_underscores(self) -> None:
        """Test that state codes containing underscores are parsed correctly."""
        mock_request = MagicMock()
        # State code contains underscores - maxsplit=3 should keep them together
        mock_request.session = {
            "_state_github_complex_state_with_underscores": {},
        }

        # The entire remainder after the 3rd underscore is the state code
        assert (
            _get_provider_by_state(mock_request, "complex_state_with_underscores")
            == "github"
        )

    def test_skips_state_prefixed_key_with_too_few_parts(self) -> None:
        """Test that a `_state_`-prefixed key with fewer than 4 parts is skipped.

        Keys like ``_state_google`` pass the prefix filter but cannot be split
        into the expected four parts, so they must be skipped gracefully.
        """
        mock_request = MagicMock()
        mock_request.session = {"_state_google": {}}

        assert _get_provider_by_state(mock_request, "google") is None


class TestGetOriginFromSecrets:
    """Tests for _get_origin_from_secrets function."""

    def test_returns_none_when_no_origin(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that None is returned when get_origin_from_redirect_uri returns None."""
        # Since _get_origin_from_secrets is now just a wrapper around
        # get_origin_from_redirect_uri, we mock that function directly
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_origin_from_redirect_uri",
            lambda: None,
        )
        assert _get_origin_from_secrets() is None

    def test_extracts_origin_from_redirect_uri(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that origin is correctly returned from shared function."""
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_origin_from_redirect_uri",
            lambda: "https://example.com",
        )
        assert _get_origin_from_secrets() == "https://example.com"

    def test_handles_localhost_uri(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Test that localhost URIs are handled correctly."""
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_origin_from_redirect_uri",
            lambda: "http://localhost:8501",
        )
        assert _get_origin_from_secrets() == "http://localhost:8501"


class TestGetProviderLogoutUrl:
    """Tests for _get_provider_logout_url function."""

    def test_returns_none_when_no_user_cookie(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that None is returned when no user cookie exists."""

        mock_request = MagicMock()
        mock_request.cookies = {}

        assert asyncio.run(_get_provider_logout_url(mock_request)) is None

    def test_returns_none_when_no_provider_in_cookie(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that None is returned when cookie doesn't contain provider."""

        # Mock cookie without provider field
        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_cookie_value_from_request",
            lambda request, name: b'{"email": "test@example.com"}',
        )

        mock_request = MagicMock()
        assert asyncio.run(_get_provider_logout_url(mock_request)) is None

    def test_returns_none_when_no_end_session_endpoint(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that None is returned when provider has no end_session_endpoint."""

        # Mock cookie with provider
        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_cookie_value_from_request",
            lambda request, name: b'{"provider": "testprovider"}',
        )

        # Mock OAuth client that returns metadata without end_session_endpoint
        class MockClient:
            client_id = "test-client-id"

            async def load_server_metadata(self) -> dict[str, Any]:
                return {"issuer": "https://example.com"}

        monkeypatch.setattr(
            starlette_auth_routes,
            "_create_oauth_client",
            lambda provider: (MockClient(), "/redirect"),
        )

        mock_request = MagicMock()
        assert asyncio.run(_get_provider_logout_url(mock_request)) is None

    @patch_config_options({"server.cookieSecret": "test-secret"})
    def test_returns_logout_url_with_end_session_endpoint(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that logout URL is returned when provider has end_session_endpoint."""

        # Mock cookies - must differentiate between USER and TOKENS cookies
        def mock_get_cookie(request: Any, name: str) -> bytes | None:
            if name == USER_COOKIE_NAME:
                return b'{"provider": "testprovider"}'
            if name == TOKENS_COOKIE_NAME:
                return b'{"id_token": "test-id-token", "access_token": "test-access"}'
            return None

        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_cookie_value_from_request",
            mock_get_cookie,
        )

        # Mock OAuth client with end_session_endpoint
        class MockClient:
            client_id = "test-client-id"

            async def load_server_metadata(self) -> dict[str, Any]:
                return {
                    "issuer": "https://example.com",
                    "end_session_endpoint": "https://example.com/logout",
                }

        monkeypatch.setattr(
            starlette_auth_routes,
            "_create_oauth_client",
            lambda provider: (MockClient(), "/redirect"),
        )

        # Mock get_validated_redirect_uri (now shared in auth_util)
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_validated_redirect_uri",
            lambda: "http://localhost:8501/oauth2callback",
        )

        mock_request = MagicMock()
        result = asyncio.run(_get_provider_logout_url(mock_request))

        assert result is not None
        assert "https://example.com/logout" in result
        assert "client_id=test-client-id" in result
        assert "post_logout_redirect_uri" in result
        # Verify that the validated redirect_uri is included in the logout URL
        assert "localhost" in result
        # Verify id_token_hint is included when tokens cookie has id_token
        assert "id_token_hint=test-id-token" in result

    @patch_config_options({"server.cookieSecret": "test-secret"})
    def test_returns_none_when_redirect_uri_invalid(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that None is returned when redirect_uri doesn't end with /oauth2callback."""

        # Mock user cookie with provider
        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_cookie_value_from_request",
            lambda request, name: b'{"provider": "testprovider"}',
        )

        # Mock OAuth client with end_session_endpoint
        class MockClient:
            client_id = "test-client-id"

            async def load_server_metadata(self) -> dict[str, Any]:
                return {
                    "issuer": "https://example.com",
                    "end_session_endpoint": "https://example.com/logout",
                }

        monkeypatch.setattr(
            starlette_auth_routes,
            "_create_oauth_client",
            lambda provider: (MockClient(), "/redirect"),
        )

        # Mock get_validated_redirect_uri to return None (invalid redirect_uri)
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_validated_redirect_uri",
            lambda: None,
        )

        mock_request = MagicMock()
        result = asyncio.run(_get_provider_logout_url(mock_request))

        # Should return None when redirect_uri is invalid
        assert result is None

    @patch_config_options({"server.cookieSecret": "test-secret"})
    def test_returns_none_when_tokens_cookie_is_invalid_json(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that a malformed tokens cookie aborts the logout URL lookup."""

        def mock_get_cookie(request: Any, name: str) -> bytes | None:
            if name == USER_COOKIE_NAME:
                return b'{"provider": "testprovider"}'
            if name == TOKENS_COOKIE_NAME:
                return b"not-valid-json"
            return None

        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_cookie_value_from_request",
            mock_get_cookie,
        )

        class MockClient:
            client_id = "test-client-id"

            async def load_server_metadata(self) -> dict[str, Any]:
                return {
                    "issuer": "https://example.com",
                    "end_session_endpoint": "https://example.com/logout",
                }

        monkeypatch.setattr(
            starlette_auth_routes,
            "_create_oauth_client",
            lambda provider: (MockClient(), "/redirect"),
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_validated_redirect_uri",
            lambda: "http://localhost:8501/oauth2callback",
        )

        mock_request = MagicMock()
        assert asyncio.run(_get_provider_logout_url(mock_request)) is None

    @staticmethod
    def _patch_logout_dependencies(
        monkeypatch: pytest.MonkeyPatch, auth_section: AttrDict
    ) -> None:
        """Patch the cookies, OAuth client, and secrets read during logout."""
        identity = {
            "provider": "testprovider",
            "email": "user@example.com",
            "login_hint": "hint-123",
            "origin": "http://localhost:8501",
            "tokens": "claim-named-tokens",
            "is_logged_in": True,
        }

        def mock_get_cookie(request: Any, name: str) -> bytes | None:
            if name == USER_COOKIE_NAME:
                return json.dumps(identity).encode()
            if name == TOKENS_COOKIE_NAME:
                return b'{"id_token": "test-id-token"}'
            return None

        class MockClient:
            client_id = "test-client-id"

            async def load_server_metadata(self) -> dict[str, Any]:
                return {"end_session_endpoint": "https://example.com/logout"}

        monkeypatch.setattr(
            starlette_auth_routes, "_get_cookie_value_from_request", mock_get_cookie
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "_create_oauth_client",
            lambda provider: (MockClient(), "/redirect"),
        )
        monkeypatch.setattr(
            starlette_auth_routes,
            "get_validated_redirect_uri",
            lambda: "http://localhost:8501/oauth2callback",
        )
        monkeypatch.setattr(
            starlette_auth_routes, "get_secrets_auth_section", lambda: auth_section
        )

    def test_applies_provider_logout_params(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that the provider's logout_params replace [auth]'s and use st.user claims."""
        self._patch_logout_dependencies(
            monkeypatch,
            AttrDict(
                {
                    "logout_params": {"federated": "true"},
                    "testprovider": {
                        "logout_params": {
                            "logout_hint": "{login_hint}",
                            "id_token_hint": "",
                            "app_origin": "{origin}",
                            "app_tokens": "{tokens}",
                        }
                    },
                }
            ),
        )

        result = asyncio.run(_get_provider_logout_url(MagicMock()))

        assert result is not None
        # No federated (replaced), id_token_hint (removed), app_origin (origin
        # isn't an st.user field), or app_tokens (st.user replaces the claim).
        assert parse_qs(urlparse(result).query, keep_blank_values=True) == {
            "client_id": ["test-client-id"],
            "post_logout_redirect_uri": ["http://localhost:8501/oauth2callback"],
            "logout_hint": ["hint-123"],
        }

    def test_returns_none_and_logs_error_for_invalid_logout_params(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that an invalid logout_params table skips the provider's logout."""
        self._patch_logout_dependencies(
            monkeypatch,
            AttrDict({"testprovider": {"logout_params": {"logout_hint": ["a"]}}}),
        )

        with (
            patch.object(starlette_auth_routes._LOGGER, "error") as log_error,
            patch.object(starlette_auth_routes._LOGGER, "warning") as log_warning,
        ):
            result = asyncio.run(_get_provider_logout_url(MagicMock()))

        assert result is None
        log_error.assert_called_once()
        assert "[auth.testprovider]" in str(log_error.call_args.args[1])
        # Returning after the error log keeps the outer handler's generic
        # warning from also firing.
        log_warning.assert_not_called()

    def test_returns_none_on_unexpected_error(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that unexpected errors are swallowed and None is returned."""

        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_cookie_value_from_request",
            lambda request, name: b'{"provider": "testprovider"}',
        )

        def _raise(provider: str) -> tuple[Any, str]:
            raise RuntimeError("boom")

        monkeypatch.setattr(
            starlette_auth_routes,
            "_create_oauth_client",
            _raise,
        )

        mock_request = MagicMock()
        assert asyncio.run(_get_provider_logout_url(mock_request)) is None


class TestLogoutWithProviderRedirect:
    """Tests for logout behavior with provider end_session_endpoint."""

    @patch_config_options({"server.cookieSecret": "test-secret"})
    def test_logout_redirects_to_provider_when_end_session_available(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that logout redirects to provider logout URL when available."""

        # Mock _get_provider_logout_url to return a URL (as an async function)
        async def mock_get_provider_logout_url(request: Any) -> str:
            return "https://provider.com/logout?post_logout_redirect_uri=http%3A%2F%2Flocalhost%3A8501%2Foauth2callback"

        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_provider_logout_url",
            mock_get_provider_logout_url,
        )

        app = Starlette(routes=create_auth_routes(""))
        with TestClient(app) as client:
            response = client.get("/auth/logout", follow_redirects=False)
            assert response.status_code == 302
            assert "provider.com/logout" in response.headers["location"]

    def test_logout_redirects_to_base_when_no_end_session(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that logout redirects to base URL when no end_session_endpoint."""

        # Mock _get_provider_logout_url to return None (as an async function)
        async def mock_get_provider_logout_url(request: Any) -> None:
            return None

        monkeypatch.setattr(
            starlette_auth_routes,
            "_get_provider_logout_url",
            mock_get_provider_logout_url,
        )

        app = Starlette(routes=create_auth_routes(""))
        with TestClient(app) as client:
            response = client.get("/auth/logout", follow_redirects=False)
            assert response.status_code == 302
            assert response.headers["location"].endswith("/")
