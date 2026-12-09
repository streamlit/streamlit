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

"""The agent API routes.

``POST /_stcore/agent/interact`` drives the app for a client without a
browser, and ``GET /_stcore/agent/openapi.json`` describes how, so a caller
that found the app can learn the protocol without being handed documentation.
``POST /_stcore/agent/mcp`` serves the same protocol as a remote MCP server,
for AI applications that connect to tools through MCP. All three are always
registered, so a request with the API off, or with any other method, is
answered here instead of falling through to the app's HTML. With the API off,
the document only reports that. Every response from any of them carries a
`Link` header to it.

When ``server.enableAgentApi`` is on, the interact and MCP routes are served
wherever the app is, to any caller the app would serve: the WebSocket's Host
allow-list applies, and the same trusted identity headers are mapped into
``st.user``. The MCP route's ``interact`` tool runs the interact route's code
path, so both answer the same request with the same bytes.
"""

from __future__ import annotations

import asyncio
import contextlib
import functools
import json
from typing import TYPE_CHECKING, Any, Final, TypeVar

from streamlit import config
from streamlit.logger import get_logger
from streamlit.runtime import runtime_util
from streamlit.runtime.agent import (
    errors,
    interaction,
    json_encoding,
    mcp,
    protocol,
    snapshot,
    usage,
    view,
)
from streamlit.web.server import server_util
from streamlit.web.server.starlette import starlette_websocket
from streamlit.web.server.starlette.starlette_routes import (
    BASE_ROUTE_APP_STATIC,
    BASE_ROUTE_MEDIA,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from starlette.requests import Request
    from starlette.responses import Response
    from starlette.routing import BaseRoute

    from streamlit.runtime.runtime import Runtime
    from streamlit.runtime.scriptrunner_utils.script_run_context import (
        UserInfoType,
    )

_LOGGER: Final = get_logger(__name__)

_T = TypeVar("_T")

_ROUTE_AGENT_INTERACT: Final = "_stcore/agent/interact"
_ROUTE_AGENT_SCHEMA: Final = "_stcore/agent/openapi.json"
# Must stay at the same depth as `_ROUTE_AGENT_INTERACT`: the `interact` tool
# returns the interact route's response body unchanged, and its media URLs
# (`../../media/<id>`) are relative to the request path. The MCP route tests
# resolve those URLs from this path and fail if it moves.
_ROUTE_AGENT_MCP: Final = "_stcore/agent/mcp"

# Every method a route registers, so none falls through to the static files
# mount. Starlette adds HEAD to GET.
_ROUTE_METHODS: Final = ("GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")

# Points a caller at the protocol's description from every response, errors
# most of all (RFC 8631). Relative to the request, like every URL here: the
# document sits beside the route that answered.
_SERVICE_DESC_LINK: Final = '<openapi.json>; rel="service-desc"'

# Where media URLs start, relative to the app's root: media storage, and the
# app's own static files, which a media element may name directly.
_MEDIA_PATHS: Final = (f"/{BASE_ROUTE_MEDIA}", f"/{BASE_ROUTE_APP_STATIC}")

# Every URL a response carries is relative to the request that returned it,
# because a proxy that strips a path prefix before forwarding leaves the app no
# way to see where it is. This climbs from the route back to the app's root.
_APP_ROOT_FROM_ROUTE: Final = "/".join([".."] * _ROUTE_AGENT_INTERACT.count("/"))

_DISABLED_MESSAGE: Final = (
    "This app does not serve the agent API. Its operator can turn it on with "
    "`server.enableAgentApi`."
)
_HOST_MESSAGE: Final = (
    "This request's Host is not in `server.allowedHosts`, which the app enforces "
    "for its WebSocket too."
)
_ORIGIN_MESSAGE: Final = (
    "This request came from a web page (it has an `Origin` header) whose origin "
    "is not in `server.corsAllowedOrigins`. Call the API from a program, which "
    "sends no `Origin` header."
)
_PAGE_CONTENT_TYPE_MESSAGE: Final = (
    "A request from a web page (it has an `Origin` header) must send "
    "`Content-Type: application/json`."
)


def _too_large_message(max_request_bytes: int) -> str:
    return (
        f"The request body exceeds {max_request_bytes} bytes, the limit "
        "`server.maxWidgetStateSize` sets."
    )


class _ClientGoneError(Exception):
    """The client closed the connection before its interaction settled."""


class _BodyTooLargeError(Exception):
    """The request body is larger than the route accepts."""


def _encode_snapshot(document: dict[str, Any]) -> bytes:
    """The response body for a snapshot, with media URLs relative to the request."""
    snapshot.rebase_media_urls(
        document, paths=_MEDIA_PATHS, prefix=_APP_ROOT_FROM_ROUTE
    )
    return json_encoding.response_body(document)


def _relative_server_url(schema_path: str) -> str:
    """The OpenAPI document's server, relative to the document's own URL.

    The documented paths include ``server.baseUrlPath``, so the server climbs
    one ``..`` per directory of ``schema_path``, the document's served path,
    back to where those paths start. An empty segment between two slashes
    counts, as it does when a URL is resolved.
    """
    return "/".join([".."] * (schema_path.count("/") - 1))


def _with_service_desc_link(
    answer: Callable[[Request], Awaitable[Response]],
) -> Callable[[Request], Awaitable[Response]]:
    """Wrap a route's endpoint so every response it gives links the description.

    Set here rather than where each response is built, so no branch, such as a
    405 or a disconnect, can leave it out.
    """

    @functools.wraps(answer)
    async def endpoint(request: Request) -> Response:
        response = await answer(request)
        response.headers["Link"] = _SERVICE_DESC_LINK
        return response

    return endpoint


def _refused_host(request: Request) -> bool:
    """Whether the request's Host is outside `server.allowedHosts`.

    The allow-list the WebSocket enforces. Where an operator configures one, it
    also stops DNS rebinding; `_refused_origin` stops it where they do not.
    """
    host = request.headers.get("Host")
    if starlette_websocket.is_host_allowed(host):
        return False
    # Debug, not warning: the value is the caller's, and a warning per refused
    # request would let anyone fill the log.
    _LOGGER.debug("Refusing agent API request with disallowed Host: %r", host)
    return True


def _refused_origin(request: Request) -> bool:
    """Whether the request came from a web page the operator did not allow.

    Browsers send `Origin` on every cross-origin request and every POST, and
    agents and other programmatic clients send none, so any `Origin` not
    listed in `server.corsAllowedOrigins` is refused, same-origin included.
    This is what stops DNS rebinding where no Host allow-list is configured: a
    page whose domain was rebound to the app's address is same-origin with the
    Host it sends, but it still sends its own `Origin`. Nothing legitimate is
    lost: this route sends no CORS headers, so no page on another origin could
    read a response anyway.

    The WebSocket's Origin check is not reused because it admits same-origin
    requests, and every origin when `server.enableCORS` is off.
    """
    origin = request.headers.get("Origin")
    if origin is None or server_util.is_allowed_origin(origin):
        return False
    _LOGGER.debug("Refusing agent API request from Origin %r", origin)
    return True


def _page_request_without_json(request: Request) -> bool:
    """Whether a web page sent the request without a JSON media type.

    A page on a listed origin gets this far. With `application/json` its
    browser sends a preflight first, which this route refuses, so a page on
    another origin cannot reach it. Without it, as `text/plain`, a form
    encoding, or an empty body, the browser sends the request as is: the page
    could run the app even though it cannot read the answer. Programmatic
    clients send no `Origin`, so this never applies to them.
    """
    if request.headers.get("Origin") is None:
        return False
    content_type = request.headers.get("Content-Type", "")
    return content_type.split(";", 1)[0].strip().lower() != "application/json"


def _refusal_before_body(request: Request) -> tuple[errors.AgentErrorCode, str] | None:
    """The code and message to refuse ``request`` with before reading its body.

    ``None`` when the request passes the Host, Origin, and content-type checks,
    which both routes apply in that order. They run it whether or not the API
    is on, so with the API off they count only a request they would accept
    with the API on.
    """
    if _refused_host(request):
        return "host_not_allowed", _HOST_MESSAGE
    if _refused_origin(request):
        return "origin_not_allowed", _ORIGIN_MESSAGE
    if _page_request_without_json(request):
        return "invalid_request", _PAGE_CONTENT_TYPE_MESSAGE
    return None


def _jsonrpc_response(status: int, message: dict[str, Any]) -> Response:
    """A JSON-RPC message as the MCP route's response."""
    from starlette.responses import Response

    return Response(
        json_encoding.response_body(message),
        status_code=status,
        media_type="application/json",
    )


def _jsonrpc_error_response(
    status: int, code: int, message: str, *, request_id: str | int | None = None
) -> Response:
    """A JSON-RPC error as the MCP route's response, with `id: null` unless
    ``request_id`` gives the request's.
    """
    return _jsonrpc_response(status, mcp.jsonrpc_error(request_id, code, message))


def _jsonrpc_pre_parse_refusal(
    code: errors.AgentErrorCode, message: str, *, status: int | None = None
) -> Response:
    """The MCP route's JSON-RPC error for a request refused before its body
    is parsed.

    The error has `id: null`, since the request's `id` cannot be read yet,
    and the JSON-RPC code -32600. Its message starts with the agent API's
    code, such as `host_not_allowed: `, followed by what to do. The HTTP
    status is the agent API code's unless ``status`` is given.
    """
    return _jsonrpc_error_response(
        errors.error_status(code) if status is None else status,
        mcp.INVALID_REQUEST,
        f"{code}: {message}",
    )


async def _read_body(request: Request, limit: int) -> bytes:
    """The request body, which is empty when the client sent none.

    Checked while reading rather than after, so an oversized body is refused
    without being held in memory first.

    Raises
    ------
    _BodyTooLargeError
        Once the body is larger than ``limit`` bytes.
    """
    declared = request.headers.get("Content-Length", "")
    # Compared by length first: `int` refuses to parse thousands of digits.
    if (
        declared.isascii()
        and declared.isdigit()
        and (len(declared) > len(str(limit)) or int(declared) > limit)
    ):
        raise _BodyTooLargeError
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise _BodyTooLargeError
        chunks.append(chunk)
    return b"".join(chunks)


def _reject_constant(constant: str) -> None:
    """Refuse NaN and Infinity, which Python's json module accepts but JSON does not."""
    raise json.JSONDecodeError(f"{constant} is not valid JSON", constant, 0)


def _parse_body(body: bytes) -> Any:
    """Parse a request body as strict JSON, which has no NaN or Infinity.

    An empty or whitespace-only body is an empty request, ``{}``.

    Raises
    ------
    ValueError
        With a short reason, for every body that is not strict JSON. Besides
        malformed JSON, that is bytes that are not UTF-8, an integer longer
        than Python converts from text, and nesting deeper than the
        interpreter allows.
    """
    if not body.strip():
        return {}
    try:
        # Decoded first: `json.loads` would also accept bytes in UTF-16 or
        # UTF-32, and surrogates encoded as UTF-8.
        return json.loads(body.decode("utf-8"), parse_constant=_reject_constant)
    except UnicodeDecodeError as exc:
        raise ValueError("it is not UTF-8") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(exc.msg) from exc
    except RecursionError as exc:
        raise ValueError("it is nested too deeply") from exc
    except ValueError as exc:
        raise ValueError("it holds an integer too long to read") from exc


async def _until_disconnected(request: Request) -> None:
    """Return once the client has closed the connection.

    Only awaited after the body has been read, so the next message the server
    delivers for this request is the disconnect.
    """
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _unless_disconnected(request: Request, work: Awaitable[_T]) -> _T:
    """Await ``work``, cancelling it as soon as the client has gone away.

    A client whose own timeout is shorter than `server.agentWaitTimeout` would
    otherwise leave its interaction in flight until the server's timeout, so its
    retry is told the session is busy. Cancelling turns the wait into a
    timed-out run, which the retry collects.
    """
    task = asyncio.ensure_future(work)
    disconnected = asyncio.ensure_future(_until_disconnected(request))
    try:
        await asyncio.wait({task, disconnected}, return_when=asyncio.FIRST_COMPLETED)
    except asyncio.CancelledError:
        task.cancel()
        raise
    finally:
        disconnected.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await disconnected
    if task.done():
        return task.result()
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task
    raise _ClientGoneError


def _interact_tool_body(
    request_id: str | int | None, body: bytes, *, is_error: bool
) -> bytes:
    """The JSON-RPC response for an ``interact`` tool call.

    ``body`` is the interact route's response body. It is decoded and placed
    in the tool result unchanged.
    """
    result = mcp.tool_result(body.decode("utf-8"), is_error=is_error)
    return json_encoding.response_body(mcp.jsonrpc_result(request_id, result))


def _user_info(request: Request) -> UserInfoType:
    """The ``st.user`` identity the request's trusted headers carry."""
    # The same trusted headers the WebSocket maps for a browser. Never the auth
    # cookie: it is only honored on the WebSocket behind an XSRF token, which a
    # cross-site request here could otherwise ride.
    return {**starlette_websocket.gather_user_info(request.headers)}


def create_agent_routes(runtime: Runtime, base_url: str | None) -> list[BaseRoute]:
    """Create the agent API routes.

    All three are registered even when the API is off. The app's HTML links to
    the schema path, and an unregistered path falls through to the
    single-page-app handler, which answers with the app's HTML and a 200, so
    following the link would read as success. Answered here instead, the link
    is never a dead end, and turning the API on needs no change to any cached
    HTML.

    Parameters
    ----------
    runtime : Runtime
        The runtime agent sessions run in.
    base_url : str or None
        The ``server.baseUrlPath`` the routes are served under.

    Returns
    -------
    list[BaseRoute]
        The routes for ``_stcore/agent/interact``,
        ``_stcore/agent/openapi.json``, and ``_stcore/agent/mcp``.
    """
    from starlette.requests import ClientDisconnect
    from starlette.responses import Response
    from starlette.routing import Route

    from streamlit.url_util import make_url_path

    enabled = bool(config.get_option("server.enableAgentApi"))
    registry = interaction.AgentSessionRegistry(runtime) if enabled else None
    interact_path = make_url_path(base_url or "", _ROUTE_AGENT_INTERACT)
    schema_path = make_url_path(base_url or "", _ROUTE_AGENT_SCHEMA)
    mcp_path = make_url_path(base_url or "", _ROUTE_AGENT_MCP)
    # Read once, like `enabled`: the tool list must not change during a
    # connection.
    view_enabled = enabled and bool(config.get_option("server.enableAgentView"))

    # Built on the first request so an app that never serves it pays nothing,
    # then cached: it depends only on `enabled`, read once above, and on the
    # installed release.
    @functools.cache
    def schema_body() -> bytes:
        return json_encoding.response_body(
            protocol.build_openapi_document(
                interact_path=interact_path,
                schema_path=schema_path,
                mcp_path=mcp_path,
                server_url=_relative_server_url(schema_path),
                enabled=enabled,
            )
        )

    # Built on first use and cached like the document. MCP requires that the
    # list not change during a connection, so the session TTL it states is
    # read once.
    @functools.cache
    def mcp_tools() -> list[dict[str, Any]]:
        session_ttl = float(config.get_option("server.agentSessionTTL"))
        tools = protocol.build_mcp_tools(session_ttl=session_ttl)
        return [*tools, *view.build_tools()] if view_enabled else tools

    def error_response(code: errors.AgentErrorCode, message: str) -> Response:
        status, body = http_refusal(code, message)
        return Response(body, status_code=status, media_type="application/json")

    def http_refusal(
        code: errors.AgentErrorCode,
        message: str,
        *,
        session_id: str | None = None,
        details: dict[str, Any] | None = None,
    ) -> tuple[int, bytes]:
        """The interact route's status and error body for a refusal."""
        body = errors.error_body(code, message, session_id=session_id, details=details)
        return errors.error_status(code), json_encoding.response_body(body)

    async def run_interaction(
        request: Request,
        session_registry: interaction.AgentSessionRegistry,
        payload: dict[str, Any],
        *,
        transport: usage.Transport,
    ) -> tuple[int, bytes]:
        """Run one interaction for either route: the interact route's status
        and response body, which the MCP route's `interact` tool returns as
        its text. ``transport`` names the route, whose usage counter the call
        counts on.
        """
        try:
            body = await _unless_disconnected(
                request,
                interaction.interact(
                    session_registry,
                    payload,
                    transport=transport,
                    user_info=_user_info(request),
                    headers=request.headers.items(),
                    encode=_encode_snapshot,
                ),
            )
        except _ClientGoneError:
            # Nobody reads this. A retry collects the run of a session the
            # client already held; a creating call's session is closed instead,
            # since the client never received its `session_id`.
            return http_refusal(
                "wait_timed_out", "The client disconnected before the run settled."
            )
        except errors.AgentRequestError as exc:
            return http_refusal(
                exc.code,
                exc.message,
                session_id=exc.session_id,
                details=exc.details,
            )
        except Exception:
            _LOGGER.exception("Agent API interaction failed.")
            # The cause is in the server log; the response does not name it.
            return http_refusal(
                "internal_error", "The interaction could not be completed."
            )
        return 200, body

    async def call_view_tool(
        request: Request,
        session_registry: interaction.AgentSessionRegistry,
        message: mcp.Message,
        call: mcp.ToolCall,
    ) -> Response:
        """Answer `show_view`, `view_poll`, `view_send`, and `view_asset`. All
        apply the identity check `get_data` applies, except `view_asset` for a
        file of the build, which is not session data. With a `session_id`,
        `view_asset` reads a media file of that session.

        None of them takes the in-flight lock: `show_view` and `view_poll` run
        no app code, `view_send` applies its own rule, and `view_asset` reads
        a file.
        """

        def refusal(exc: errors.AgentRequestError) -> Response:
            reason = exc.message
            if exc.code == "unknown_session":
                reason = mcp.unknown_session_message()
            result = mcp.tool_error(exc.code, reason)
            return _jsonrpc_response(200, mcp.jsonrpc_result(message.id, result))

        def text_argument(name: str) -> str | None:
            value = call.arguments.get(name)
            if value is None or isinstance(value, str):
                return value
            raise errors.AgentRequestError(
                "invalid_request", f"`{name}` must be a string."
            )

        def required_text(name: str) -> str:
            value = text_argument(name)
            if value is None:
                raise errors.AgentRequestError(
                    "invalid_request", f"`{name}` is required."
                )
            return value

        def part_argument() -> int:
            value = call.arguments.get("part", 0)
            if isinstance(value, int) and not isinstance(value, bool):
                return value
            raise errors.AgentRequestError(
                "invalid_request", "`part` must be an integer."
            )

        is_media = call.name == "view_asset" and "session_id" in call.arguments
        if call.name == "view_asset" and not is_media:
            # Not session data: a file of the build, read off the event loop.
            try:
                asset = await asyncio.to_thread(
                    view.read_asset, required_text("name"), part_argument()
                )
            except errors.AgentRequestError as exc:
                return refusal(exc)
            return _jsonrpc_response(
                200,
                mcp.jsonrpc_result(message.id, mcp.tool_result(asset, is_error=False)),
            )

        try:
            session_id = required_text("session_id")
            cursor = text_argument("cursor") if call.name == "view_poll" else None
            sent = required_text("message") if call.name == "view_send" else ""
            media_url = required_text("name") if is_media else ""
            media_part = part_argument() if is_media else 0
            session = session_registry.get(session_id, _user_info(request))
            app_session = session_registry.app_session(session)
            if is_media:
                text = await asyncio.to_thread(
                    view.read_media,
                    runtime.media_file_mgr,
                    media_url,
                    media_part,
                )
            elif call.name == "view_poll":
                polled = await _unless_disconnected(
                    request, view.poll(session, app_session, cursor)
                )
                text = view.poll_text(polled)
            elif call.name == "view_send":
                view.send(
                    session,
                    lambda back_msg: runtime.handle_backmsg(
                        session.app_session_id, back_msg
                    ),
                    sent,
                )
                text = "{}"
            else:
                text = view.shown_text()
        except _ClientGoneError:
            # Nobody reads this: the view's poll ended with its client.
            return _jsonrpc_response(
                200,
                mcp.jsonrpc_result(message.id, mcp.tool_result("{}", is_error=False)),
            )
        except errors.AgentRequestError as exc:
            return refusal(exc)
        return _jsonrpc_response(
            200, mcp.jsonrpc_result(message.id, mcp.tool_result(text, is_error=False))
        )

    async def call_tool(
        request: Request,
        session_registry: interaction.AgentSessionRegistry,
        message: mcp.Message,
    ) -> Response:
        """Answer a `tools/call` request: `interact` through the interact
        route's code path, and `get_data` after the session's identity check.
        """
        call = mcp.tool_call(
            message, extra_names=view.VIEW_TOOL_NAMES if view_enabled else ()
        )
        if call is None:
            return _jsonrpc_response(200, mcp.tool_call_refusal(message))

        if call.name in view.VIEW_TOOL_NAMES:
            return await call_view_tool(request, session_registry, message, call)

        if call.name == "interact":
            status, body = await run_interaction(
                request, session_registry, call.arguments, transport="mcp"
            )
            # Rendered off the event loop: a snapshot can be hundreds of KB.
            # A 202 `wait_timed_out` is not an error; its text says how to
            # collect the run.
            rendered = await asyncio.to_thread(
                _interact_tool_body, message.id, body, is_error=status >= 400
            )
            return Response(rendered, media_type="application/json")

        try:
            arguments = mcp.parse_get_data_arguments(call.arguments)
            # The identity check `interact` applies, which also restarts the
            # session's idle timer, and a check that the runtime still has its
            # app session. Not the in-flight lock: a read runs no app code, and
            # clients often call tools in parallel.
            session = session_registry.get(arguments.session_id, _user_info(request))
            session_registry.app_session(session)
        except errors.AgentRequestError as exc:
            reason = exc.message
            if exc.code == "unknown_session":
                reason = mcp.unknown_session_message()
            result = mcp.tool_error(exc.code, reason)
            return _jsonrpc_response(200, mcp.jsonrpc_result(message.id, result))
        rendered = await asyncio.to_thread(
            mcp.render_get_data, message.id, runtime.media_file_mgr, arguments
        )
        return Response(rendered, media_type="application/json")

    def list_resources(message: mcp.Message) -> dict[str, Any]:
        """Answer `resources/list`: the MCP Apps view, when it is on."""
        if not view_enabled:
            return mcp.jsonrpc_error(
                message.id, mcp.METHOD_NOT_FOUND, "This server has no resources."
            )
        return mcp.jsonrpc_result(message.id, view.list_resources())

    async def read_resource(message: mcp.Message) -> dict[str, Any]:
        """Answer `resources/read`: the MCP Apps view, when it is on."""
        params = message.params
        uri = params.get("uri") if isinstance(params, dict) else None
        if not view_enabled:
            return mcp.jsonrpc_error(
                message.id, mcp.METHOD_NOT_FOUND, "This server has no resources."
            )
        if uri != view.VIEW_RESOURCE_URI:
            return mcp.jsonrpc_error(
                message.id, mcp.INVALID_PARAMS, "Unknown resource `uri`."
            )
        return mcp.jsonrpc_result(
            message.id, await asyncio.to_thread(view.read_resource)
        )

    async def answer_schema(request: Request) -> Response:  # noqa: RUF029 - endpoints are async
        """Serve the OpenAPI document, whether or not the API is on.

        It is documentation rather than access, so none of the interact
        route's checks apply, as none apply to the app's own HTML. A caller
        that followed the app's link is better told what this is and whether
        it is on than refused without a reason.
        """
        if request.method not in {"GET", "HEAD"}:
            # Registered for every method, as the interact route is, so the
            # static files mount never answers here with its own 405, which
            # carries no `Link` and exists only where the app serves its
            # frontend.
            return Response(status_code=405, headers={"Allow": "GET, HEAD"})
        return Response(
            schema_body(),
            media_type="application/json",
            # Revalidated, since the document changes when the API is turned
            # on and with each release.
            headers={"Cache-Control": "no-cache"},
        )

    async def answer_interact(request: Request) -> Response:
        if request.method != "POST":
            # Registered for every method so every other one is refused here.
            # Otherwise the static files mount would answer: a GET or HEAD
            # with the app's HTML and a 200, anything else with a 405 that
            # names GET as allowed.
            return Response(status_code=405, headers={"Allow": "POST"})
        refusal = _refusal_before_body(request)
        if registry is None:
            # Count only a request that passes the checks: a web page or a
            # refused Host is not an agent. The answer is `not_available`
            # either way, and the body is never read.
            if refusal is None:
                usage.record_interaction("http")
            return error_response("not_available", _DISABLED_MESSAGE)
        if refusal is not None:
            return error_response(*refusal)

        # The bound the WebSocket handler applies to an inbound frame, so the
        # agent path is no more permissive than the browser path.
        max_request_bytes = runtime_util.get_max_widget_state_size_bytes()
        try:
            body = await _read_body(request, max_request_bytes)
        except ClientDisconnect:
            # Nobody reads this: the client left while sending the body.
            return Response(status_code=400)
        except _BodyTooLargeError:
            return error_response(
                "request_too_large",
                _too_large_message(max_request_bytes),
            )
        try:
            # Off the event loop, since a body can be as large as a message
            # from the browser and parsing it would stall every session.
            payload = await asyncio.to_thread(_parse_body, body)
        except ValueError as exc:
            return error_response(
                "invalid_request", f"The body is not valid JSON: {exc}."
            )
        if not isinstance(payload, dict):
            return error_response("invalid_request", "The body must be a JSON object.")

        status, content = await run_interaction(
            request, registry, payload, transport="http"
        )
        return Response(content, status_code=status, media_type="application/json")

    async def answer_mcp(request: Request) -> Response:
        """Answer one JSON-RPC message, as MCP's Streamable HTTP transport.

        The interact route's checks apply in its order, each refusal before
        parsing answered as a JSON-RPC error with `id: null`.
        """
        if request.method != "POST":
            # A GET would open a stream for messages the server sends on its
            # own, and this server sends none.
            return Response(status_code=405, headers={"Allow": "POST"})
        refusal = _refusal_before_body(request)
        if registry is None:
            # Count only a POST that passes the Host, Origin, and content-type
            # checks, as the interact route does. The body is never read, so
            # this counts attempts, not messages: a client stops after its
            # refused `initialize`.
            if refusal is None:
                usage.record_interaction("mcp")
            # 400 rather than the interact route's 403: MCP clients read a 403
            # as an authorization failure, and neither fall back to
            # `initialize` nor show the message.
            return _jsonrpc_pre_parse_refusal(
                "not_available", _DISABLED_MESSAGE, status=400
            )
        if refusal is not None:
            return _jsonrpc_pre_parse_refusal(*refusal)

        max_request_bytes = runtime_util.get_max_widget_state_size_bytes()
        try:
            body = await _read_body(request, max_request_bytes)
        except ClientDisconnect:
            # Nobody reads this: the client left while sending the body.
            return Response(status_code=400)
        except _BodyTooLargeError:
            return _jsonrpc_pre_parse_refusal(
                "request_too_large",
                _too_large_message(max_request_bytes),
            )
        # Unlike the interact route, which reads an empty body as `{}`,
        # JSON-RPC has no empty message.
        if not body.strip():
            return _jsonrpc_error_response(
                400, mcp.PARSE_ERROR, "Parse error: the body is empty."
            )
        try:
            payload = await asyncio.to_thread(_parse_body, body)
        except ValueError as exc:
            return _jsonrpc_error_response(
                400,
                mcp.PARSE_ERROR,
                f"Parse error: the body is not valid JSON: {exc}.",
            )

        message = mcp.classify(payload)
        if message.kind == "batch":
            # Only a revision this server does not speak had batches, and one
            # would run several interactions past the timeout each is held to.
            return _jsonrpc_error_response(
                200,
                mcp.INVALID_REQUEST,
                "Batches are not supported: send one message per request.",
            )
        if message.kind == "invalid":
            return _jsonrpc_error_response(
                400,
                mcp.INVALID_REQUEST,
                "The body is not a JSON-RPC 2.0 request, notification, or response.",
            )
        if message.kind != "request":
            # A notification, such as `notifications/initialized`, or a
            # response gets no answer.
            return Response(status_code=202)
        refused_request = mcp.request_refusal(
            message, request.headers.get(mcp.PROTOCOL_VERSION_HEADER)
        )
        if refused_request is not None:
            return _jsonrpc_response(*refused_request)

        try:
            if message.method == "tools/call":
                return await call_tool(request, registry, message)
            if message.method == "resources/list":
                return _jsonrpc_response(200, list_resources(message))
            if message.method == "resources/read":
                return _jsonrpc_response(200, await read_resource(message))
            return _jsonrpc_response(
                200,
                mcp.answer(
                    message,
                    instructions=protocol.MCP_INSTRUCTIONS,
                    tools=mcp_tools(),
                    resources=view_enabled,
                ),
            )
        except Exception:
            _LOGGER.exception("Agent API MCP request failed.")
            # The cause is in the server log; the response does not name it.
            return _jsonrpc_error_response(
                200, mcp.INTERNAL_ERROR, "Internal error.", request_id=message.id
            )

    return [
        Route(
            interact_path,
            _with_service_desc_link(answer_interact),
            methods=_ROUTE_METHODS,
        ),
        Route(
            schema_path,
            _with_service_desc_link(answer_schema),
            methods=_ROUTE_METHODS,
        ),
        Route(
            mcp_path,
            _with_service_desc_link(answer_mcp),
            methods=_ROUTE_METHODS,
        ),
    ]
