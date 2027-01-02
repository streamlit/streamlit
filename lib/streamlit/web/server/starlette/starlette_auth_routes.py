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

# ruff: noqa: RUF029  # Async route handlers are idiomatic even without await

"""Starlette app authentication routes."""

from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import TYPE_CHECKING, Any, Final, cast

from streamlit.auth_util import (
    COOKIE_HEADER_SEPARATOR,
    build_logout_url,
    decode_provider_token,
    generate_default_provider_section,
    get_cookie_with_chunks,
    get_logout_params,
    get_origin_from_redirect_uri,
    get_redirect_uri,
    get_secrets_auth_section,
    get_tokens_to_store,
    get_validated_redirect_uri,
    set_cookie_with_chunks,
)
from streamlit.errors import StreamlitAuthError, StreamlitMissingAuthlibError
from streamlit.logger import get_logger
from streamlit.url_util import make_url_path
from streamlit.web.server.server_util import get_cookie_secret
from streamlit.web.server.starlette.starlette_app_utils import (
    create_signed_value,
    decode_signed_value,
)
from streamlit.web.server.starlette.starlette_server_config import (
    AUTH_COOKIE_MAX_AGE_SECONDS,
    TOKENS_COOKIE_NAME,
    USER_COOKIE_NAME,
)

if TYPE_CHECKING:
    from starlette.requests import Request
    from starlette.responses import RedirectResponse, Response
    from starlette.routing import Route

_LOGGER: Final = get_logger(__name__)

# Auth route path constants (without base URL prefix)
_ROUTE_AUTH_LOGIN: Final = "auth/login"
_ROUTE_AUTH_LOGOUT: Final = "auth/logout"
_ROUTE_OAUTH_CALLBACK: Final = "oauth2callback"
_AUTH_COOKIE_SAMESITE: Final = "lax"
_AUTH_COOKIE_NAMES: Final = (USER_COOKIE_NAME, TOKENS_COOKIE_NAME)
# Cookie header bytes left for cookies other than the auth cookies. The
# WebSocket handshake fails (HTTP 431, or 400 before websockets 17) when the
# Cookie line exceeds WEBSOCKETS_MAX_LINE_LENGTH (8192 by default; websockets
# 13+ honors the variable), so the app never connects. The reserve covers:
# - "Cookie: " and CRLF (10 bytes)
# - the _streamlit_xsrf cookie (about 70 bytes)
# - other small cookies on the domain. The OAuth _streamlit_session cookie is
#   usually gone after the callback; each login still pending in another tab
#   adds about 1 KB.
_COOKIE_HEADER_RESERVE_BYTES: Final = 512
_COOKIE_LIMIT_REMEDY: Final = (
    "Reduce the claims in the identity provider's tokens (for example, filter "
    "group claims), or raise the Cookie header limits of your reverse proxy "
    "and of the WebSocket server (the WEBSOCKETS_MAX_LINE_LENGTH environment "
    "variable, websockets 13+)."
)
# Both warnings take two %s arguments: the StreamlitAuthError message and
# _COOKIE_LIMIT_REMEDY.
_ACCESS_NOT_STORED_WARNING: Final = (
    "The access token isn't stored for this login because the auth cookies "
    "would exceed the Cookie header limit, so st.user.tokens won't include "
    '"access". %s %s'
)
_NO_TOKENS_STORED_WARNING: Final = (
    "No tokens are stored for this login because the auth cookies would "
    "exceed the Cookie header limit. Logout won't send id_token_hint, and "
    "st.user.tokens won't include any configured tokens. %s %s"
)
# Microsoft Entra ID's multi-tenant metadata ("common" and "organizations")
# gives the issuer as a template with this placeholder for the tenant ID.
_ENTRA_TENANT_ID_PLACEHOLDER: Final = "{tenantid}"
# The tenant that Entra uses for all personal Microsoft accounts ("consumers").
_ENTRA_CONSUMERS_TENANT_ID: Final = "9188040d-6c67-4c5b-b112-36a304b66dad"
# Entra's v2.0 metadata URLs that aren't tied to one organization's tenant, for
# the global, US government, and China clouds.
_ENTRA_SHARED_METADATA_URL_PATTERN: Final = re.compile(
    r"(?P<origin>https://login\.(?:microsoftonline\.(?:com|us)|partner\.microsoftonline\.cn))"
    r"/(?P<tenant>common|organizations|consumers)"
    r"/v2\.0/\.well-known/openid-configuration(?:\?.*)?"
)
_GUID_PATTERN: Final = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.IGNORECASE
)


def _normalize_nested_config(value: Any) -> Any:
    """Normalize nested configuration data for Authlib."""
    if isinstance(value, dict):
        return {k: _normalize_nested_config(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize_nested_config(item) for item in value]
    return value


def _looks_like_provider_section(value: dict[str, Any]) -> bool:
    """Check if a dictionary looks like a provider section for Authlib."""
    provider_keys = {
        "client_id",
        "client_secret",
        "server_metadata_url",
        "authorize_url",
        "api_base_url",
        "request_token_url",
    }
    return any(key in value for key in provider_keys)


def _get_entra_shared_issuer(server_metadata_url: Any) -> str | None:
    """Return the issuer for an Entra v2.0 shared-tenant URL, or None for other URLs.

    The ``common``, ``organizations``, and ``consumers`` metadata have an
    issuer that differs from their URL. Authlib 1.10+ rejects such metadata
    unless the client is registered with that issuer.
    """
    if not isinstance(server_metadata_url, str):
        return None
    match = _ENTRA_SHARED_METADATA_URL_PATTERN.fullmatch(server_metadata_url)
    if match is None:
        return None
    tenant_id = (
        _ENTRA_CONSUMERS_TENANT_ID
        if match["tenant"] == "consumers"
        else _ENTRA_TENANT_ID_PLACEHOLDER
    )
    return f"{match['origin']}/{tenant_id}/v2.0"


def _is_valid_entra_tenant_issuer(
    claims: Any, iss: Any, issuer_template: str, jwks: dict[str, Any] | None
) -> bool:
    """Return whether ``iss`` is valid for Entra's ``{tenantid}`` issuer template.

    Follows Microsoft's rules for multi-tenant apps:

    - The ``tid`` claim is a GUID.
    - ``iss`` equals the metadata issuer with ``{tenantid}`` replaced by ``tid``.
    - The signing key is in ``jwks``. If it has an ``issuer`` (Entra's v1.0
      keys don't), that issuer matches ``iss`` the same way.

    See https://learn.microsoft.com/en-us/entra/identity-platform/access-tokens#validate-the-issuer
    """
    tid = claims.get("tid")
    if not isinstance(tid, str) or not _GUID_PATTERN.fullmatch(tid):
        return False
    if iss != issuer_template.replace(_ENTRA_TENANT_ID_PLACEHOLDER, tid):
        return False
    kid = claims.header.get("kid")
    signing_key = next(
        (key for key in (jwks or {}).get("keys", []) if key.get("kid") == kid), None
    )
    if signing_key is None:
        return False
    key_issuer = signing_key.get("issuer")
    return key_issuer is None or (
        key_issuer.replace(_ENTRA_TENANT_ID_PLACEHOLDER, tid) == iss
    )


@lru_cache(maxsize=1)
def _create_streamlit_oauth_class(starlette_client: Any) -> type[Any]:
    """Create a Starlette OAuth class with Streamlit-specific OIDC behavior."""

    class StreamlitStarletteOAuth2App(starlette_client.StarletteOAuth2App):  # type: ignore[misc]
        async def load_server_metadata(self) -> dict[str, Any]:
            """Load the provider metadata and enable S256 PKCE if it's supported.

            PKCE (Proof Key for Code Exchange) with S256 is a security best practice
            that protects against authorization code interception attacks.

            Raises
            ------
            StreamlitAuthError
                If Authlib (1.10+) rejects the issuer in the metadata.
            """
            try:
                metadata = cast("dict[str, Any]", await super().load_server_metadata())
            except starlette_client.OAuthError as ex:
                # Compare the error code because MismatchingIssuerError doesn't
                # exist before Authlib 1.10.
                if ex.error != "mismatching_issuer":
                    raise
                raise StreamlitAuthError(
                    "The `issuer` in the document at `server_metadata_url` isn't "
                    f'the expected issuer for the auth provider "{self.name}". If '
                    "you trust this provider, copy the `issuer` value from that "
                    "document and set it as `issuer` next to `server_metadata_url` "
                    "in `.streamlit/secrets.toml`."
                ) from ex
            # Use `or []` to handle providers that return null for this field
            if "S256" in (metadata.get("code_challenge_methods_supported") or []):
                self.client_kwargs["code_challenge_method"] = "S256"
            return metadata

        async def parse_id_token(
            self,
            token: dict[str, Any],
            nonce: str | None,
            claims_options: dict[str, Any] | None = None,
            **kwargs: Any,
        ) -> Any:
            """Validate Entra multi-tenant ID tokens against the token's tenant.

            Entra's ``common`` and ``organizations`` metadata give the issuer
            as the ``{tenantid}`` template, and Authlib compares ``iss`` to it
            literally, so it rejects every token. Authlib leaves this to the
            client (https://github.com/authlib/authlib/issues/605). Other
            issuers keep Authlib's exact match, and caller-provided
            ``claims_options`` are passed through unchanged.
            """
            metadata = await self.load_server_metadata()
            issuer = metadata.get("issuer")
            if (
                claims_options is None
                and isinstance(issuer, str)
                and _ENTRA_TENANT_ID_PLACEHOLDER in issuer
            ):
                claims_options = {
                    "iss": {
                        # Read the key set when the hook runs: Authlib fetches
                        # it from jwks_uri inside parse_id_token, and refetches
                        # it for an unknown key ID.
                        "validate": lambda claims, iss: _is_valid_entra_tenant_issuer(
                            claims, iss, issuer, self.server_metadata.get("jwks")
                        )
                    }
                }
            return await super().parse_id_token(
                token, nonce, claims_options=claims_options, **kwargs
            )

    class StreamlitStarletteOAuth(starlette_client.OAuth):  # type: ignore[misc]
        oauth2_client_cls = StreamlitStarletteOAuth2App

    return StreamlitStarletteOAuth


class _AuthlibConfig(dict[str, Any]):  # noqa: FURB189
    """Config adapter that exposes provider data via Authlib's flat lookup.

    Authlib expects a flat configuration dictionary (e.g. "GOOGLE_CLIENT_ID").
    Streamlit's secrets.toml structure is nested (e.g. [auth.google] client_id=...).
    This class bridges the gap by normalizing nested keys into the format Authlib expects.
    """

    def __init__(self, data: dict[str, Any]) -> None:
        normalized = {k: _normalize_nested_config(v) for k, v in data.items()}
        super().__init__(normalized)
        self._provider_sections: dict[str, dict[str, Any]] = {
            key.lower(): value
            for key, value in normalized.items()
            if isinstance(value, dict) and _looks_like_provider_section(value)
        }

    def get(self, key: Any, default: Any = None) -> Any:
        if key in self:
            return super().get(key, default)

        if not isinstance(key, str):
            return default

        provider_key, sep, param = key.partition("_")
        if not sep:
            return default

        provider_section = self._provider_sections.get(provider_key.lower())
        if provider_section is None:
            return default

        return provider_section.get(param.lower(), default)


async def _redirect_to_base(base_url: str) -> RedirectResponse:
    """Redirect to the base URL."""

    from starlette.responses import RedirectResponse

    return RedirectResponse(make_url_path(base_url, "/"), status_code=302)


def _get_cookie_path() -> str:
    """Get the cookie path based on server.baseUrlPath configuration."""
    from streamlit import config

    base_path: str | None = config.get_option("server.baseUrlPath")
    if base_path:
        # Ensure path starts with "/" and doesn't have trailing slash
        return "/" + base_path.strip("/")
    return "/"


async def _set_auth_cookie(
    response: Response,
    user_info: dict[str, Any],
    tokens: dict[str, Any],
    *,
    request: Request,
) -> None:
    """Set signed user and token cookies within the Cookie header limit.

    Cookies use itsdangerous signing and are compressed or split into chunks
    when they exceed browser limits.

    - Writes the identity cookie first, using up to the full limit from
      ``_get_cookie_header_limit``.
    - Gives the tokens cookie the remaining bytes and falls back from all
      selected tokens to the ID token only, then to no tokens (deleting the
      tokens cookie).
    - Deletes numbered chunk cookies left over from a previous login so they
      don't inflate the Cookie header.

    Raises
    ------
    StreamlitAuthError
        If the identity cookie does not fit in the Cookie header limit.
    """

    def set_single_cookie(cookie_name: str, value: str) -> None:
        _set_single_cookie(response, cookie_name, value)

    _delete_legacy_root_auth_cookies(response)
    # Delete leftover chunks before writing: browsers apply Set-Cookie headers
    # in order, so a chunk name this login rewrites keeps its new value.
    _clear_cookie_chunk_siblings(response, request, USER_COOKIE_NAME)
    _clear_cookie_chunk_siblings(response, request, TOKENS_COOKIE_NAME)

    cookie_attr_size = _get_auth_cookie_attribute_size()
    header_limit = _get_cookie_header_limit()
    user_cookie_bytes = set_cookie_with_chunks(
        set_single_cookie,
        _create_signed_value_wrapper,
        USER_COOKIE_NAME,
        user_info,
        cookie_attr_size=cookie_attr_size,
        max_header_bytes=header_limit,
    )
    tokens_header_limit = (
        header_limit - user_cookie_bytes - len(COOKIE_HEADER_SEPARATOR)
    )

    # Each candidate payload is paired with the warning logged if it doesn't fit.
    token_candidates: list[tuple[dict[str, Any], str]] = []
    if "access_token" in tokens and "id_token" in tokens:
        token_candidates = [
            (tokens, _ACCESS_NOT_STORED_WARNING),
            ({"id_token": tokens["id_token"]}, _NO_TOKENS_STORED_WARNING),
        ]
    elif tokens:
        token_candidates = [(tokens, _NO_TOKENS_STORED_WARNING)]

    for payload, warning in token_candidates:
        try:
            set_cookie_with_chunks(
                set_single_cookie,
                _create_signed_value_wrapper,
                TOKENS_COOKIE_NAME,
                payload,
                cookie_attr_size=cookie_attr_size,
                max_header_bytes=tokens_header_limit,
            )
            break
        except StreamlitAuthError as ex:
            _LOGGER.warning(warning, ex, _COOKIE_LIMIT_REMEDY)
    else:  # No payload fit, or there were no tokens to store.
        _delete_cookie_at_current_and_legacy_paths(response, TOKENS_COOKIE_NAME)


def _get_cookie_header_limit() -> int:
    """Return the Cookie request-header bytes available to the auth cookies."""
    max_line_length = int(os.environ.get("WEBSOCKETS_MAX_LINE_LENGTH", "8192"))
    return max_line_length - _COOKIE_HEADER_RESERVE_BYTES


def _get_auth_cookie_attribute_size() -> int:
    """Return the auth cookie attribute bytes used for chunk-size estimation."""
    return len(
        f"; Path={_get_cookie_path()}; HttpOnly; "
        f"SameSite={_AUTH_COOKIE_SAMESITE}; "
        f"Max-Age={AUTH_COOKIE_MAX_AGE_SECONDS}"
    )


def _set_single_cookie(
    response: Response, cookie_name: str, serialized_value: str
) -> None:
    """Set a single signed cookie on the response.

    Cookie flags:
    - httponly=True: Prevents JavaScript access (security)
    - samesite="lax": Allows cookie on same-site requests and top-level navigations
    - secure is NOT set: Deliberately avoided due to Safari cookie bugs;
      the OIDC flow only works in secure contexts anyway (localhost or HTTPS)
    - path: Matches server.baseUrlPath for proper scoping
    - max_age: 30 days, restoring the persistent-cookie behaviour documented for
      st.login.
    """
    cookie_secret = get_cookie_secret()
    signed_value = create_signed_value(cookie_secret, cookie_name, serialized_value)
    cookie_payload = signed_value.decode("utf-8")
    response.set_cookie(
        cookie_name,
        cookie_payload,
        httponly=True,
        samesite=_AUTH_COOKIE_SAMESITE,
        path=_get_cookie_path(),
        max_age=AUTH_COOKIE_MAX_AGE_SECONDS,
    )


def _create_signed_value_wrapper(cookie_name: str, value: str) -> bytes:
    """Create a signed cookie value using the cookie secret."""
    cookie_secret = get_cookie_secret()
    return create_signed_value(cookie_secret, cookie_name, value)


def _get_signed_cookie_from_request(request: Request, cookie_name: str) -> bytes | None:
    """Get and decode a signed cookie from the request.

    This helper is used during logout to determine if cookies need chunk cleanup.
    """
    cookie_value = request.cookies.get(cookie_name)
    if cookie_value is None:
        return None

    cookie_secret = get_cookie_secret()
    signed_value = cookie_value.encode("latin-1")
    decoded = decode_signed_value(cookie_secret, cookie_name, signed_value)
    return decoded


def _delete_cookie_at_current_and_legacy_paths(
    response: Response, cookie_name: str
) -> None:
    """Delete a cookie at the current auth path and legacy root path."""
    cookie_path = _get_cookie_path()
    response.delete_cookie(cookie_name, path=cookie_path)
    if cookie_path != "/":
        response.delete_cookie(cookie_name, path="/")


def _delete_legacy_root_auth_cookies(response: Response) -> None:
    """Delete legacy root-path auth cookies when auth is scoped to a base path."""
    if _get_cookie_path() == "/":
        return

    # Legacy Tornado auth cookies were never chunked, so deleting the base
    # cookie name at the root path is sufficient here.
    for cookie_name in _AUTH_COOKIE_NAMES:
        response.delete_cookie(cookie_name, path="/")


def _clear_cookie_chunk_siblings(
    response: Response, request: Request, cookie_name: str
) -> None:
    """Delete the numbered ``{cookie_name}_<n>`` chunk cookies sent with the request.

    The ``.isdigit()`` check matches only numeric siblings, so clearing
    ``_streamlit_user`` does not delete ``_streamlit_user_tokens``.
    """
    chunk_prefix = f"{cookie_name}_"
    for name in request.cookies:
        if name.startswith(chunk_prefix) and name[len(chunk_prefix) :].isdigit():
            _delete_cookie_at_current_and_legacy_paths(response, name)


def _clear_single_auth_cookie_and_chunks(
    response: Response, request: Request, cookie_name: str
) -> None:
    """Clear an auth cookie, including any split cookie chunks.

    A large cookie is split into a main cookie plus ``{cookie_name}_1``,
    ``{cookie_name}_2``, ... siblings. We discover the chunk siblings from the
    request cookies rather than by decoding the main cookie, so they are cleared
    even when the main cookie is invalid (e.g. signed with a rotated secret) and
    can no longer be decoded to read its chunk count.
    """
    _delete_cookie_at_current_and_legacy_paths(response, cookie_name)
    _clear_cookie_chunk_siblings(response, request, cookie_name)


def _clear_auth_cookie(response: Response, request: Request) -> None:
    """Clear the auth cookies, including any split cookie chunks.

    The path must match the path used when setting the cookie, otherwise
    the browser won't delete it. Also delete legacy root-path auth cookies left
    behind by the pre-Starlette Tornado auth implementation.
    """
    for cookie_name in _AUTH_COOKIE_NAMES:
        _clear_single_auth_cookie_and_chunks(response, request, cookie_name)


def _is_auth_cookie_present_but_invalid(request: Request, cookie_name: str) -> bool:
    """Return whether an auth cookie exists but cannot be decoded."""
    return (
        request.cookies.get(cookie_name) is not None
        and _get_signed_cookie_from_request(request, cookie_name) is None
    )


def _clear_invalid_auth_cookies(response: Response, request: Request) -> None:
    """Clear auth cookies that are present but fail signature validation."""
    if _is_auth_cookie_present_but_invalid(request, USER_COOKIE_NAME):
        # If the identity cookie is invalid, the token cookie is unusable too.
        _LOGGER.debug("Clearing invalid auth cookies (identity cookie undecodable).")
        _clear_auth_cookie(response, request)
        return

    if _is_auth_cookie_present_but_invalid(request, TOKENS_COOKIE_NAME):
        _LOGGER.debug("Clearing invalid tokens cookie (tokens cookie undecodable).")
        _clear_single_auth_cookie_and_chunks(response, request, TOKENS_COOKIE_NAME)


async def _redirect_to_base_clearing_invalid_cookies(
    request: Request, base_url: str
) -> RedirectResponse:
    """Redirect to the base URL, clearing any invalid auth cookies on the way."""
    response = await _redirect_to_base(base_url)
    _clear_invalid_auth_cookies(response, request)
    return response


def _create_oauth_client(provider: str) -> tuple[Any, str]:
    """Create an OAuth client for the given provider based on secrets.toml configuration."""

    try:
        from authlib.integrations import starlette_client
    except ModuleNotFoundError as exc:  # pragma: no cover - optional dependency
        # A missing module within the "authlib" namespace means Authlib itself is
        # missing or too old to expose the Starlette integration. Any other missing
        # module (e.g. a nested dependency like httpx) should surface its real error
        # instead of being masked as a missing Authlib install.
        module_name = exc.name or ""
        if module_name == "authlib" or module_name.startswith("authlib."):
            raise StreamlitMissingAuthlibError() from exc
        raise

    auth_section = get_secrets_auth_section()
    if auth_section:
        redirect_uri = get_redirect_uri(auth_section) or "/"
        config = auth_section.to_dict()
    else:
        config = {}
        redirect_uri = "/"

    provider_section = config.setdefault(provider, {})

    # Guard against auth_section being None when secrets.toml exists but lacks [auth].
    # Normal flows validate config first, but this protects against edge cases.
    if not provider_section and provider == "default" and auth_section:
        provider_section = generate_default_provider_section(auth_section)
        config["default"] = provider_section

    provider_client_kwargs = provider_section.setdefault("client_kwargs", {})
    if "scope" not in provider_client_kwargs:
        provider_client_kwargs["scope"] = "openid email profile"
    if "prompt" not in provider_client_kwargs:
        provider_client_kwargs["prompt"] = "select_account"

    if not provider_section.get("issuer"):
        entra_issuer = _get_entra_shared_issuer(
            provider_section.get("server_metadata_url")
        )
        if entra_issuer:
            provider_section["issuer"] = entra_issuer

    oauth_class = _create_streamlit_oauth_class(starlette_client)
    oauth = oauth_class(config=_AuthlibConfig(config))
    oauth.register(provider)
    return oauth.create_client(provider), redirect_uri


def _parse_provider_token(provider_token: str | None) -> str | None:
    """Extract the provider from the provider token."""

    if provider_token is None:
        return None
    try:
        payload = decode_provider_token(provider_token)
    except StreamlitAuthError:
        return None

    return payload["provider"]


def _get_provider_by_state(
    request: Request, state_code_from_url: str | None
) -> str | None:
    """Extract the provider from the session based on the state code.

    Authlib stores OAuth state in the Starlette session using keys in the format
    "_state_{provider}_{state_code}". This function iterates over session keys
    to find the provider that matches the given state code.
    """
    if state_code_from_url is None:
        return None

    session = request.session
    state_provider_mapping: dict[str, str] = {}
    for key in list(session.keys()):
        # Authlib's Starlette integration stores OAuth state in the session using keys
        # in the format: "_state_{provider}_{state_code}".
        # Example: "_state_google_abc123" breaks down as:
        #   - "_state" = fixed prefix used by Authlib
        #   - "google" = provider name
        #   - "abc123" = state code (random token)
        #
        # This format is an implementation detail of Authlib and not a guaranteed API,
        # so we handle parsing failures gracefully by skipping malformed keys.
        # We have some unit tests that will fail in case the formats gets changed in
        # an authlib update.
        #
        # Filter by the "_state_" prefix first to avoid false positives from other
        # session data that might happen to have 4 underscore-separated parts.
        if not key.startswith("_state_"):
            continue
        #
        # Note: Using maxsplit=3 makes the parse greedy on the last segment, which is
        # safer if the state code ever contains underscores. While Authlib's
        # generate_token() currently uses only alphanumeric characters (a-zA-Z0-9),
        # this is defensive against upstream changes. Provider names with underscores
        # are explicitly blocked in validate_auth_credentials() in auth_util.py.
        try:
            _, _, recorded_provider, code = key.split("_", 3)
        except ValueError:
            # Skip session keys that don't match the expected 4-part format.
            continue
        state_provider_mapping[code] = recorded_provider

    provider: str | None = state_provider_mapping.get(state_code_from_url)
    return provider


def _get_origin_from_secrets() -> str | None:
    """Extract the origin from the redirect URI in the secrets."""
    return get_origin_from_redirect_uri()


def _get_cookie_value_from_request(request: Request, cookie_name: str) -> bytes | None:
    """Get a signed cookie value from the request, handling chunked cookies."""

    def get_single_cookie(name: str) -> bytes | None:
        return _get_signed_cookie_from_request(request, name)

    return get_cookie_with_chunks(get_single_cookie, cookie_name)


async def _get_provider_logout_url(request: Request) -> str | None:
    """Get the OAuth provider's logout URL from OIDC metadata.

    Returns the end_session_endpoint URL with proper parameters for OIDC logout,
    or None if the provider doesn't support it or required data is unavailable.

    This function returns None (rather than raising exceptions) to allow graceful
    fallback to a simple base URL redirect when OIDC logout isn't possible.
    """
    cookie_value = _get_cookie_value_from_request(request, USER_COOKIE_NAME)

    if not cookie_value:
        return None

    try:
        user_info = json.loads(cookie_value)
        provider = user_info.get("provider")
        if not provider:
            return None

        client, _ = _create_oauth_client(provider)

        # Load OIDC metadata - Authlib's Starlette client uses async methods
        metadata = await client.load_server_metadata()
        end_session_endpoint = metadata.get("end_session_endpoint")

        if not end_session_endpoint:
            _LOGGER.info("No end_session_endpoint found for provider %s", provider)
            return None

        # Use redirect_uri (i.e. /oauth2callback) for post_logout_redirect_uri
        # This is safer than redirecting to root as some providers seem to
        # require URL to be in a whitelist - /oauth2callback should be whitelisted
        redirect_uri = get_validated_redirect_uri()
        if redirect_uri is None:
            _LOGGER.info("Redirect url could not be determined")
            return None

        # Get id_token_hint from tokens cookie if available
        id_token: str | None = None
        tokens_cookie_value = _get_cookie_value_from_request(
            request, TOKENS_COOKIE_NAME
        )
        if tokens_cookie_value:
            try:
                tokens = json.loads(tokens_cookie_value)
                id_token = tokens.get("id_token")
            except (json.JSONDecodeError, TypeError):
                _LOGGER.exception("Error, invalid tokens cookie value.")
                return None

        try:
            logout_params = get_logout_params(get_secrets_auth_section(), provider)
        except StreamlitAuthError as ex:
            # The message names the misconfigured section; a traceback adds nothing.
            _LOGGER.error(  # noqa: TRY400
                "Logging out without redirecting to the identity provider. %s", ex
            )
            return None

        return build_logout_url(
            end_session_endpoint=end_session_endpoint,
            client_id=client.client_id,
            post_logout_redirect_uri=redirect_uri,
            id_token=id_token,
            logout_params=logout_params,
            # Match how st.user reads this cookie (see starlette_websocket.py):
            # it drops the origin and replaces any "tokens" claim with the
            # exposed tokens.
            user_claims={
                k: v for k, v in user_info.items() if k not in {"origin", "tokens"}
            },
        )

    except Exception as e:
        _LOGGER.warning("Failed to get provider logout URL: %s", e)
        return None


async def _auth_login(request: Request, base_url: str) -> Response:
    """Handle the login request from the authentication provider."""

    provider = _parse_provider_token(request.query_params.get("provider"))
    if provider is None:
        return await _redirect_to_base_clearing_invalid_cookies(request, base_url)

    client, redirect_uri = _create_oauth_client(provider)
    try:
        auth_response = cast(
            "Response", await client.authorize_redirect(request, redirect_uri)
        )
        _clear_invalid_auth_cookies(auth_response, request)
        return auth_response
    except Exception:  # pragma: no cover - error path
        from starlette.responses import Response

        # Return a generic message to avoid exposing internal error details to clients.
        _LOGGER.warning("Error during OAuth authorization redirect.", exc_info=True)
        return Response("Authentication error", status_code=400)


async def _auth_logout(request: Request, base_url: str) -> Response:
    """Logout the user by clearing the auth cookie and redirecting.

    If the OAuth provider supports end_session_endpoint, redirects there for
    proper OIDC logout. Otherwise, redirects to the base URL.
    """
    from starlette.responses import RedirectResponse

    provider_logout_url = await _get_provider_logout_url(request)

    if provider_logout_url:
        response = RedirectResponse(provider_logout_url, status_code=302)
    else:
        response = await _redirect_to_base(base_url)

    _clear_auth_cookie(response, request)
    return response


async def _auth_callback(request: Request, base_url: str) -> Response:
    """Handle the OAuth callback from the authentication provider."""

    state = request.query_params.get("state")
    provider = _get_provider_by_state(request, state)
    origin = _get_origin_from_secrets()
    if origin is None:
        _LOGGER.error(
            "Error, misconfigured origin for `redirect_uri` in secrets.",
        )
        return await _redirect_to_base_clearing_invalid_cookies(request, base_url)

    error = request.query_params.get("error")
    if error:
        error_description = request.query_params.get("error_description")
        sanitized_error = error.replace("\n", "").replace("\r", "")
        sanitized_error_description = (
            error_description.replace("\n", "").replace("\r", "")
            if error_description
            else None
        )
        _LOGGER.error(
            "Error during authentication: %s. Error description: %s",
            sanitized_error,
            sanitized_error_description,
        )
        return await _redirect_to_base_clearing_invalid_cookies(request, base_url)

    if provider is None:
        # See https://github.com/streamlit/streamlit/issues/13101
        _LOGGER.warning(
            "Missing provider for OAuth callback; this often indicates a stale "
            "or replayed callback (for example, from browser back/forward "
            "navigation).",
        )
        return await _redirect_to_base_clearing_invalid_cookies(request, base_url)

    client, _ = _create_oauth_client(provider)
    try:
        token = await client.authorize_access_token(request)
    except Exception:
        _LOGGER.warning(
            "OAuth token exchange failed for provider '%s'. Clearing auth cookies.",
            provider,
            exc_info=True,
        )
        response = await _redirect_to_base(base_url)
        _clear_auth_cookie(response, request)
        return response

    user = token.get("userinfo") or {}

    # Clear any invalid/stale auth cookies (e.g. orphaned chunks from an old
    # cookie format) before writing the fresh cookies below, so leftover state
    # cannot interfere with the new login.
    response = await _redirect_to_base_clearing_invalid_cookies(request, base_url)

    cookie_value = dict(user, origin=origin, is_logged_in=True, provider=provider)
    tokens = get_tokens_to_store(token)
    if user:
        try:
            await _set_auth_cookie(response, cookie_value, tokens, request=request)
        except StreamlitAuthError as ex:
            _LOGGER.warning(
                "Login with provider '%s' failed: %s %s",
                provider,
                ex,
                _COOKIE_LIMIT_REMEDY,
            )
            response = await _redirect_to_base(base_url)
            _clear_auth_cookie(response, request)
            return response
    else:  # pragma: no cover - error path
        _LOGGER.error(
            "OAuth provider '%s' did not return user information during callback.",
            provider,
        )
    return response


def create_auth_routes(base_url: str) -> list[Route]:
    """Create all authentication related routes for the Starlette app."""

    from starlette.routing import Route

    async def login(request: Request) -> Response:
        return await _auth_login(request, base_url)

    async def logout(request: Request) -> Response:
        return await _auth_logout(request, base_url)

    async def callback(request: Request) -> Response:
        return await _auth_callback(request, base_url)

    return [
        Route(make_url_path(base_url, _ROUTE_AUTH_LOGIN), login, methods=["GET"]),
        Route(make_url_path(base_url, _ROUTE_AUTH_LOGOUT), logout, methods=["GET"]),
        Route(
            make_url_path(base_url, _ROUTE_OAUTH_CALLBACK), callback, methods=["GET"]
        ),
    ]
