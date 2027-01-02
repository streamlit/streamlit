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
import atexit
import functools
import importlib
import inspect
import json
import math
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import warnings
from contextlib import asynccontextmanager
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import pytest
from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.responses import JSONResponse, PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from streamlit import config, file_util
from streamlit.deprecation_util import show_deprecation_warning
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitDeprecationWarning,
    StreamlitInvalidParameterTypeError,
)
from streamlit.proto.BackMsg_pb2 import BackMsg
from streamlit.proto.openmetrics_data_model_pb2 import COUNTER, HISTOGRAM
from streamlit.proto.openmetrics_data_model_pb2 import MetricSet as MetricSetProto
from streamlit.runtime.caching.cache_metrics import CacheMetrics
from streamlit.runtime.caching.cache_type import CacheType
from streamlit.runtime.media_file_manager import MediaFileManager, MediaFileMetadata
from streamlit.runtime.media_file_storage import MediaFileKind
from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
from streamlit.runtime.stats import CacheStat, CounterStat, GaugeStat, StatsManager
from streamlit.runtime.uploaded_file_manager import UploadedFileRec
from streamlit.web.server.starlette import starlette_app_utils
from streamlit.web.server.starlette.starlette_app import (
    _RESERVED_ROUTE_PREFIXES,
    App,
    create_starlette_app,
    create_streamlit_middleware,
)
from streamlit.web.server.starlette.starlette_gzip_middleware import (
    SelectiveGZipMiddleware,
)
from streamlit.web.server.starlette.starlette_routes import (
    _ExpensiveStatsCache,
    _stats_to_proto,
)
from streamlit.web.server.starlette.starlette_server_config import (
    ANYIO_STATIC_FILE_THREAD_TOKENS,
)
from streamlit.web.server.starlette.starlette_static_routes import (
    STATIC_ASSET_CACHE_MAX_AGE_SECONDS,
)
from tests.testutil import create_pep649_function, patch_config_options

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, Callable, Iterator

    from starlette.requests import Request


@pytest.fixture(autouse=True)
def _reset_main_script_path_and_config_options() -> Iterator[None]:
    """Snapshot and restore module-level config state between tests.

    `App.__init__` now sets `config._main_script_path` (so script-level
    `.streamlit/config.toml` is discoverable under direct uvicorn launches).
    That mutation, plus the lazily cached `_config_options` dict that depends
    on it, would leak across tests without this autouse reset.
    """
    from streamlit import config

    original_main_script_path = config._main_script_path
    original_config_options = config._config_options
    yield
    config._main_script_path = original_main_script_path
    config._config_options = original_config_options


class _DummyStatsManager:
    def __init__(self) -> None:
        self._stats: dict[str, list[CacheStat | CounterStat | GaugeStat]] = {
            "cache_memory_bytes": [CacheStat("test_cache", "", 1)],
            "session_events": [
                CounterStat(
                    family_name="session_events",
                    value=5,
                    labels={"type": "connect"},
                    help="Total count of session events by type.",
                )
            ],
            "session_duration_seconds": [
                CounterStat(
                    family_name="session_duration_seconds",
                    value=42,
                    unit="seconds",
                    help="Total time spent in active sessions, in seconds.",
                )
            ],
            "active_sessions": [
                GaugeStat(
                    family_name="active_sessions",
                    value=3,
                    help="Current number of active sessions.",
                )
            ],
            "user_session_events": [
                CounterStat(
                    family_name="user_session_events",
                    value=7,
                    labels={"type": "connect", "email": "alice@example.com"},
                    help="Total count of session events by type and user.",
                )
            ],
        }

    def registered_families(self) -> list[str]:
        return list(self._stats.keys())

    def get_stats(
        self, family_names: list[str] | None = None
    ) -> dict[str, list[CacheStat | CounterStat | GaugeStat]]:
        if family_names is None:
            return self._stats
        return {k: self._stats.get(k, []) for k in family_names}


class _DummyComponentRegistry:
    def __init__(self) -> None:
        self._paths: dict[str, str] = {}

    def register(self, name: str, path: str) -> None:
        self._paths[name] = path

    def get_component_path(self, name: str) -> str | None:
        return self._paths.get(name)


class _DummyBidiComponentRegistry:
    def __init__(self) -> None:
        self._paths: dict[str, str] = {}

    def register(self, name: str, path: str) -> None:
        self._paths[name] = path

    def get(self, name: str) -> str | None:
        return self._paths.get(name)

    def get_component_path(self, name: str) -> str | None:
        return self._paths.get(name)


class _DummyRuntime:
    def __init__(self, component_dir: Path) -> None:
        self.media_file_mgr = MediaFileManager(MemoryMediaFileStorage("/media"))
        self.uploaded_file_mgr = MemoryUploadedFileManager("/_stcore/upload_file")
        self.component_registry = _DummyComponentRegistry()
        self.component_registry.register("comp", str(component_dir))
        self.bidi_component_registry = _DummyBidiComponentRegistry()
        self.bidi_component_registry.register("comp", str(component_dir))
        self.stats_mgr = _DummyStatsManager()
        self._active_sessions: set[str] = {"session123"}
        self.stopped = False
        self.last_backmsg = None
        self.deserialization_exceptions: list[BaseException] = []
        self.last_user_info: dict[str, str | bool | None] | None = None
        self.last_existing_session_id: str | None = None
        self.script_health = (True, "ok")
        # Configurable health response for testing
        self._is_ready: tuple[bool, str] = (True, "ok")
        # Runtime state for testing health endpoint messages
        self._state: str = "ONE_OR_MORE_SESSIONS_CONNECTED"

    @property
    def state(self) -> Any:
        """Return a mock runtime state."""
        from streamlit.runtime import RuntimeState

        state_map = {
            "INITIAL": RuntimeState.INITIAL,
            "NO_SESSIONS_CONNECTED": RuntimeState.NO_SESSIONS_CONNECTED,
            "ONE_OR_MORE_SESSIONS_CONNECTED": RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED,
            "STOPPING": RuntimeState.STOPPING,
            "STOPPED": RuntimeState.STOPPED,
        }
        return state_map.get(self._state, RuntimeState.ONE_OR_MORE_SESSIONS_CONNECTED)

    @property
    def is_ready_for_browser_connection(self) -> asyncio.Future[tuple[bool, str]]:
        loop = asyncio.get_event_loop()
        fut: asyncio.Future[tuple[bool, str]] = loop.create_future()
        fut.set_result(self._is_ready)
        return fut

    def does_script_run_without_error(self) -> asyncio.Future[tuple[bool, str]]:
        loop = asyncio.get_event_loop()
        fut: asyncio.Future[tuple[bool, str]] = loop.create_future()
        fut.set_result(self.script_health)
        return fut

    def is_active_session(self, session_id: str) -> bool:
        return session_id in self._active_sessions

    def connect_session(
        self,
        client: object,
        user_info: dict[str, str | bool | None],
        existing_session_id: str | None = None,
        session_id_override: str | None = None,
    ) -> str:
        session_id = existing_session_id or session_id_override or "session-new"
        self._active_sessions.add(session_id)
        self.last_user_info = dict(user_info)
        self.last_existing_session_id = existing_session_id
        return session_id

    def disconnect_session(self, session_id: str, client: object | None = None) -> None:
        self._active_sessions.discard(session_id)

    def get_client(self, session_id: str) -> object | None:
        return None

    def handle_backmsg(
        self, session_id: str, msg: object, client: object | None = None
    ) -> None:
        self.last_backmsg = (session_id, msg)

    def handle_backmsg_deserialization_exception(
        self,
        session_id: str,
        exc: BaseException,
        client: object | None = None,
    ) -> None:
        self.deserialization_exceptions.append(exc)

    async def start(self) -> None:  # pragma: no cover - lifecycle stub
        return None

    def stop(self) -> None:  # pragma: no cover - lifecycle stub
        self.stopped = True


@pytest.fixture
def starlette_client(tmp_path: Path) -> Iterator[tuple[TestClient, _DummyRuntime]]:
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    # Starlette's StaticFiles requires index.html to exist when html=True
    (static_dir / "index.html").write_text("<html>test</html>")
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")
    (component_dir / "bundle.js").write_text("console.log('component');")

    with patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            # Disable XSRF for basic tests
            "server.enableXsrfProtection": False,
        }
    ):
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

        runtime = _DummyRuntime(component_dir)
        app = create_starlette_app(runtime)
        with TestClient(app) as client:
            yield client, runtime

        monkeypatch.undo()


def test_health_endpoint(starlette_client: tuple[TestClient, _DummyRuntime]) -> None:
    """Test that the health endpoint returns 200 with 'ok' message."""
    client, _ = starlette_client
    response = client.get("/_stcore/health")
    assert response.status_code == 200
    assert response.text == "ok"


def test_create_streamlit_middleware_uses_selective_gzip() -> None:
    """The Streamlit middleware stack should use the selective gzip wrapper."""
    middleware_list = create_streamlit_middleware()

    assert middleware_list[2].cls is SelectiveGZipMiddleware


def test_create_streamlit_middleware_forwards_base_url() -> None:
    """The gzip middleware receives server.baseUrlPath so its path bypass works.

    Guards against a refactor silently dropping ``base_url``, which would break
    the static/media bypass whenever a base URL path is configured.
    """
    with patch_config_options({"server.baseUrlPath": "my-app"}):
        middleware_list = create_streamlit_middleware()

    gzip_middleware = middleware_list[2]
    assert gzip_middleware.cls is SelectiveGZipMiddleware
    assert gzip_middleware.kwargs["base_url"] == "my-app"


def test_selective_gzip_skips_static_like_paths() -> None:
    """Only `/static/...` paths should bypass gzip while API paths compress."""

    async def javascript_asset(_: Any) -> PlainTextResponse:
        return PlainTextResponse("x" * 2000, media_type="application/javascript")

    async def json_api(_: Any) -> PlainTextResponse:
        return PlainTextResponse("x" * 2000, media_type="application/json")

    app = Starlette(
        routes=[
            Route("/static/app.123.js", javascript_asset),
            Route("/_stcore/data", json_api),
        ],
        middleware=create_streamlit_middleware(),
    )

    with TestClient(app) as client:
        static_response = client.get(
            "/static/app.123.js", headers={"Accept-Encoding": "gzip"}
        )
        api_response = client.get("/_stcore/data", headers={"Accept-Encoding": "gzip"})

    assert static_response.status_code == HTTPStatus.OK
    assert static_response.headers.get("content-encoding") is None
    assert api_response.status_code == HTTPStatus.OK
    assert api_response.headers.get("content-encoding") == "gzip"


def test_create_starlette_app_sets_anyio_thread_limiter(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The Starlette app lifespan should apply the measured AnyIO thread limit."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>test</html>")
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    observed: dict[str, int] = {}

    async def start() -> None:
        from anyio import to_thread

        observed["tokens"] = to_thread.current_default_thread_limiter().total_tokens

    runtime.start = start
    app = create_starlette_app(runtime)

    with TestClient(app):
        pass

    assert observed["tokens"] == ANYIO_STATIC_FILE_THREAD_TOKENS


def test_metrics_endpoint(starlette_client: tuple[TestClient, _DummyRuntime]) -> None:
    """Test that the metrics endpoint returns stats in text format."""
    client, _ = starlette_client
    response = client.get("/_stcore/metrics")
    assert response.status_code == 200
    assert "cache_memory_bytes" in response.text
    assert "session_events_total" in response.text
    assert "# TYPE session_events counter" in response.text
    assert (
        "# HELP session_events Total count of session events by type." in response.text
    )
    assert "# UNIT session_events " not in response.text
    assert "# TYPE session_duration_seconds counter" in response.text
    assert "# UNIT session_duration_seconds seconds" in response.text
    assert (
        "# HELP session_duration_seconds Total time spent in active sessions, in seconds."
        in response.text
    )
    assert "session_duration_seconds_total 42" in response.text
    assert "active_sessions" in response.text
    assert "# HELP active_sessions Current number of active sessions." in response.text
    assert "# UNIT active_sessions " not in response.text


def test_metrics_endpoint_includes_user_session_events(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """The user_session_events family is rendered in text when provided by the runtime."""
    client, _ = starlette_client
    response = client.get("/_stcore/metrics")
    assert response.status_code == 200
    assert "# TYPE user_session_events counter" in response.text
    assert (
        "# HELP user_session_events Total count of session events by type and user."
        in response.text
    )
    assert (
        'user_session_events_total{email="alice@example.com",type="connect"} 7'
        in response.text
    )


def test_metrics_endpoint_user_session_events_protobuf(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """The user_session_events family is included in the protobuf response."""
    client, _ = starlette_client
    response = client.get(
        "/_stcore/metrics",
        headers={"Accept": "application/x-protobuf"},
    )
    assert response.status_code == 200

    metric_set = MetricSetProto()
    metric_set.ParseFromString(response.content)
    family_names = {metric_family.name for metric_family in metric_set.metric_families}
    assert "user_session_events" in family_names


def test_metrics_endpoint_filters_user_session_events(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Filtering by user_session_events returns only that family."""
    client, _ = starlette_client
    response = client.get("/_stcore/metrics?families=user_session_events")
    assert response.status_code == 200
    assert "user_session_events_total" in response.text
    # The aggregate session_events family should be excluded. Guard against the
    # substring overlap with user_session_events_total by checking the family
    # header line instead.
    assert "# TYPE session_events counter" not in response.text
    assert "cache_memory_bytes" not in response.text


def test_metrics_endpoint_session_events_excludes_user_family(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Filtering by session_events must not leak the user_session_events family."""
    client, _ = starlette_client
    response = client.get("/_stcore/metrics?families=session_events")
    assert response.status_code == 200
    assert "session_events_total" in response.text
    assert "user_session_events" not in response.text


def test_metrics_endpoint_filters_single_family(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that the metrics endpoint filters by a single family."""
    client, _ = starlette_client
    response = client.get("/_stcore/metrics?families=session_events")
    assert response.status_code == 200
    assert "session_events_total" in response.text
    assert "cache_memory_bytes" not in response.text
    assert "# TYPE active_sessions" not in response.text


def test_metrics_endpoint_filters_multiple_families(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that the metrics endpoint filters by multiple families."""
    client, _ = starlette_client
    response = client.get(
        "/_stcore/metrics?families=session_events&families=active_sessions"
    )
    assert response.status_code == 200
    assert "session_events_total" in response.text
    assert "active_sessions" in response.text
    assert "cache_memory_bytes" not in response.text


def test_metrics_endpoint_unknown_family_returns_eof(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that unknown family returns only EOF marker."""
    client, _ = starlette_client
    response = client.get("/_stcore/metrics?families=unknown_family")
    assert response.status_code == 200
    assert response.text.strip() == "# EOF"


def test_metrics_endpoint_protobuf(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that the metrics endpoint returns stats in protobuf format when requested."""
    client, runtime = starlette_client
    expected = runtime.stats_mgr.get_stats()
    response = client.get(
        "/_stcore/metrics",
        headers={"Accept": "application/x-protobuf"},
    )
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/x-protobuf"
    expected_proto = _stats_to_proto(expected).SerializeToString()
    assert response.content == expected_proto


def test_metrics_endpoint_protobuf_uses_canonical_family_name(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Unitful counters should use the canonical family name in protobuf."""
    client, _ = starlette_client
    response = client.get(
        "/_stcore/metrics",
        headers={"Accept": "application/x-protobuf"},
    )
    assert response.status_code == 200

    metric_set = MetricSetProto()
    metric_set.ParseFromString(response.content)
    family_names = {metric_family.name for metric_family in metric_set.metric_families}

    assert "session_duration_seconds" in family_names
    assert "session_duration_seconds_total" not in family_names


class _InstrumentedStatsManager:
    """A stats manager stub that records call counts and thread identities."""

    def __init__(
        self,
        *,
        delay: float = 0.0,
        active_sessions_value: int = 3,
    ) -> None:
        self._delay = delay
        self._active_sessions_value = active_sessions_value
        self.expensive_call_count = 0
        self.expensive_thread_ids: list[int] = []

    def registered_families(self) -> list[str]:
        return [
            "cache_memory_bytes",
            "active_sessions",
        ]

    def get_stats(
        self, family_names: list[str] | None = None
    ) -> dict[str, list[CacheStat | GaugeStat]]:
        result: dict[str, list[CacheStat | GaugeStat]] = {}
        families = (
            family_names if family_names is not None else self.registered_families()
        )
        for family in families:
            if family == "cache_memory_bytes":
                self.expensive_call_count += 1
                self.expensive_thread_ids.append(threading.get_ident())
                if self._delay:
                    time.sleep(self._delay)
                result["cache_memory_bytes"] = [CacheStat("test_cache", "", 42)]
            elif family == "active_sessions":
                result["active_sessions"] = [
                    GaugeStat(
                        family_name="active_sessions",
                        value=self._active_sessions_value,
                        help="Current number of active sessions.",
                    )
                ]
        return result


@pytest.mark.anyio
async def test_metrics_expensive_cache_single_flight() -> None:
    """Two concurrent awaits on _ExpensiveStatsCache trigger exactly one get_stats call.

    The cache must coalesce concurrent requests onto the same in-flight task so
    that a burst of requests does not fan out into multiple expensive computations.
    """
    mgr = _InstrumentedStatsManager(delay=0.05)
    cache = _ExpensiveStatsCache(mgr)  # type: ignore[arg-type]

    results = await asyncio.gather(cache.get(), cache.get())

    assert mgr.expensive_call_count == 1, (
        f"Expected 1 get_stats call (single-flight), got {mgr.expensive_call_count}"
    )
    assert "cache_memory_bytes" in results[0]
    assert "cache_memory_bytes" in results[1]


@pytest.mark.anyio
async def test_metrics_expensive_cache_survives_waiter_cancellation() -> None:
    """Cancelling one waiter must not cancel the shared computation or other waiters.

    Bare ``await`` of a shared task propagates cancellation to that task and every
    other waiter. The cache must shield the shared task so a client disconnect or
    scraper timeout cannot collapse single-flight protection under a flood.
    """
    mgr = _InstrumentedStatsManager(delay=0.1)
    cache = _ExpensiveStatsCache(mgr)  # type: ignore[arg-type]

    first = asyncio.create_task(cache.get())
    # Yield so first starts the shared computation before the second joins.
    await asyncio.sleep(0)
    second = asyncio.create_task(cache.get())
    await asyncio.sleep(0)
    first.cancel()

    with pytest.raises(asyncio.CancelledError):
        await first
    result = await second

    assert "cache_memory_bytes" in result
    assert mgr.expensive_call_count == 1, (
        f"Expected 1 get_stats call after waiter cancel, got {mgr.expensive_call_count}"
    )
    # The shared result must still be cached for subsequent callers.
    await cache.get()
    assert mgr.expensive_call_count == 1, (
        f"Expected cached result after cancel, got {mgr.expensive_call_count} calls"
    )


@pytest.mark.anyio
async def test_metrics_expensive_cache_runs_off_event_loop() -> None:
    """Assert the expensive get_stats call runs on a worker thread, not the event loop."""
    event_loop_thread = threading.get_ident()
    mgr = _InstrumentedStatsManager()
    cache = _ExpensiveStatsCache(mgr)  # type: ignore[arg-type]

    await cache.get()

    assert mgr.expensive_thread_ids, "get_stats was never called"
    assert mgr.expensive_thread_ids[0] != event_loop_thread, (
        "get_stats ran on the event-loop thread instead of a worker thread"
    )


@pytest.mark.anyio
async def test_metrics_expensive_cache_ttl_hit() -> None:
    """A second request within the TTL window returns the cached result without recomputing."""
    mgr = _InstrumentedStatsManager()
    cache = _ExpensiveStatsCache(mgr)  # type: ignore[arg-type]

    await cache.get()
    await cache.get()

    assert mgr.expensive_call_count == 1, (
        f"Expected 1 get_stats call within TTL, got {mgr.expensive_call_count}"
    )


@pytest.mark.anyio
async def test_metrics_expensive_cache_ttl_expiry() -> None:
    """After the TTL elapses the expensive family is recomputed on the next request."""
    mgr = _InstrumentedStatsManager()
    cache = _ExpensiveStatsCache(mgr)  # type: ignore[arg-type]

    await cache.get()
    # Expire the cache by rewinding the stored expiry timestamp.
    cache._expiry = time.monotonic() - 1.0
    await cache.get()

    assert mgr.expensive_call_count == 2, (
        f"Expected 2 get_stats calls after TTL expiry, got {mgr.expensive_call_count}"
    )


def test_metrics_cheap_families_stay_live(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Assert cheap families stay live and are not served from the expensive-family cache."""
    client, runtime = starlette_client

    response = client.get("/_stcore/metrics?families=active_sessions")
    assert "active_sessions 3" in response.text

    runtime.stats_mgr._stats["active_sessions"] = [
        GaugeStat(
            family_name="active_sessions",
            value=99,
            help="Current number of active sessions.",
        )
    ]

    response2 = client.get("/_stcore/metrics?families=active_sessions")
    assert "active_sessions 99" in response2.text
    assert "active_sessions 3" not in response2.text


def test_metrics_endpoint_default_returns_all_families(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """No families param returns all registered families including the expensive one."""
    client, _ = starlette_client
    response = client.get("/_stcore/metrics")
    assert response.status_code == 200
    assert "cache_memory_bytes" in response.text
    assert "session_events_total" in response.text
    assert "active_sessions" in response.text


def test_metrics_endpoint_unknown_only_families_returns_empty(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Requesting only bogus family names returns an empty (EOF-only) response."""
    client, _ = starlette_client
    response = client.get("/_stcore/metrics?families=no_such_family")
    assert response.status_code == 200
    assert response.text.strip() == "# EOF"
    assert "cache_memory_bytes" not in response.text


_CACHE_METRICS_FAMILIES = (
    "cache_lookups",
    "cache_compute_duration_seconds",
    "cache_evictions",
    "cache_background_refreshes",
)


def _install_cache_metrics(runtime: _DummyRuntime) -> None:
    """Serve a real cache metrics registry with known values from the runtime."""
    registry = CacheMetrics()
    metrics = registry.get_function_metrics(CacheType.DATA, "app.load")
    metrics.enable_background_refresh()
    for _ in range(3):
        metrics.record_hit()
    for seconds in (0.003, 0.3, 75.0):
        metrics.record_miss()
        metrics.record_compute_duration(seconds)
    metrics.record_compute_duration(2.0, trigger="refresh")
    metrics.record_background_refresh("success")
    metrics.record_background_refresh("skipped")
    metrics.record_evictions("ttl", 2)
    stats_mgr = StatsManager()
    stats_mgr.register_provider(registry)
    runtime.stats_mgr = stats_mgr  # type: ignore[assignment]


def test_metrics_endpoint_cache_metrics_text(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Cache metrics follow the OpenMetrics counter and histogram text format."""
    client, runtime = starlette_client
    _install_cache_metrics(runtime)

    response = client.get(
        "/_stcore/metrics?" + "&".join(f"families={f}" for f in _CACHE_METRICS_FAMILIES)
    )

    assert response.status_code == 200
    lines = response.text.splitlines()
    labels = 'cache="app.load",cache_type="st_cache_data"'

    assert "# TYPE cache_lookups counter" in lines
    assert not any(line.startswith("# UNIT cache_lookups") for line in lines)
    assert f'cache_lookups_total{{{labels},result="hit"}} 3' in lines
    assert f'cache_lookups_total{{{labels},result="miss"}} 3' in lines

    assert "# TYPE cache_evictions counter" in lines
    assert f'cache_evictions_total{{{labels},reason="ttl"}} 2' in lines
    assert f'cache_evictions_total{{{labels},reason="max_entries"}} 0' in lines

    assert "# TYPE cache_background_refreshes counter" in lines
    assert f'cache_background_refreshes_total{{{labels},result="success"}} 1' in lines
    assert f'cache_background_refreshes_total{{{labels},result="error"}} 0' in lines
    assert f'cache_background_refreshes_total{{{labels},result="skipped"}} 1' in lines

    assert "# TYPE cache_compute_duration_seconds histogram" in lines
    assert "# UNIT cache_compute_duration_seconds seconds" in lines
    miss = 'trigger="miss"'
    miss_bucket_lines = [
        line
        for line in lines
        if line.startswith("cache_compute_duration_seconds_bucket") and miss in line
    ]
    assert miss_bucket_lines[0] == (
        f'cache_compute_duration_seconds_bucket{{{labels},le="0.005",{miss}}} 1'
    )
    assert (
        f'cache_compute_duration_seconds_bucket{{{labels},le="0.5",{miss}}} 2' in lines
    )
    assert (
        f'cache_compute_duration_seconds_bucket{{{labels},le="60.0",{miss}}} 2' in lines
    )
    assert miss_bucket_lines[-1] == (
        f'cache_compute_duration_seconds_bucket{{{labels},le="+Inf",{miss}}} 3'
    )
    bucket_counts = [int(line.rsplit(" ", 1)[1]) for line in miss_bucket_lines]
    assert bucket_counts == sorted(bucket_counts)
    assert f"cache_compute_duration_seconds_sum{{{labels},{miss}}} 75.303" in lines
    assert f"cache_compute_duration_seconds_count{{{labels},{miss}}} 3" in lines

    refresh = 'trigger="refresh"'
    assert (
        f'cache_compute_duration_seconds_bucket{{{labels},le="1.0",{refresh}}} 0'
        in lines
    )
    assert (
        f'cache_compute_duration_seconds_bucket{{{labels},le="2.5",{refresh}}} 1'
        in lines
    )
    assert f"cache_compute_duration_seconds_sum{{{labels},{refresh}}} 2.0" in lines
    assert f"cache_compute_duration_seconds_count{{{labels},{refresh}}} 1" in lines
    assert lines[-1] == "# EOF"


@pytest.mark.parametrize("family", _CACHE_METRICS_FAMILIES)
def test_metrics_endpoint_filters_cache_metrics_families(
    starlette_client: tuple[TestClient, _DummyRuntime], family: str
) -> None:
    """Each cache metrics family can be requested on its own."""
    client, runtime = starlette_client
    _install_cache_metrics(runtime)

    response = client.get(f"/_stcore/metrics?families={family}")

    assert response.status_code == 200
    type_lines = [
        line for line in response.text.splitlines() if line.startswith("# TYPE")
    ]
    assert len(type_lines) == 1
    assert type_lines[0].startswith(f"# TYPE {family} ")


def test_metrics_endpoint_cache_metrics_protobuf(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """The protobuf response carries counter and histogram cache metric points."""
    client, runtime = starlette_client
    _install_cache_metrics(runtime)

    response = client.get(
        "/_stcore/metrics?"
        + "&".join(f"families={f}" for f in _CACHE_METRICS_FAMILIES),
        headers={"Accept": "application/x-protobuf"},
    )

    assert response.status_code == 200
    metric_set = MetricSetProto()
    metric_set.ParseFromString(response.content)
    families = {family.name: family for family in metric_set.metric_families}
    assert set(families) == set(_CACHE_METRICS_FAMILIES)
    assert families["cache_lookups"].type == COUNTER
    assert families["cache_evictions"].type == COUNTER
    assert families["cache_background_refreshes"].type == COUNTER

    duration_family = families["cache_compute_duration_seconds"]
    assert duration_family.type == HISTOGRAM
    assert duration_family.unit == "seconds"
    histograms = {}
    for metric in duration_family.metrics:
        labels = {label.name: label.value for label in metric.labels}
        trigger = labels.pop("trigger")
        assert labels == {"cache": "app.load", "cache_type": "st_cache_data"}
        histograms[trigger] = metric.metric_points[0].histogram_value
    assert set(histograms) == {"miss", "refresh"}
    histogram = histograms["miss"]
    assert histogram.count == 3
    assert histogram.double_value == pytest.approx(75.303)
    bucket_counts = [bucket.count for bucket in histogram.buckets]
    assert bucket_counts == sorted(bucket_counts)
    assert histogram.buckets[-1].upper_bound == math.inf
    assert histogram.buckets[-1].count == 3
    assert histograms["refresh"].count == 1
    assert histograms["refresh"].double_value == pytest.approx(2.0)


def test_media_endpoint_serves_file(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that the media endpoint serves files correctly."""
    client, runtime = starlette_client
    storage = runtime.media_file_mgr._storage
    file_id = storage.load_and_get_id(
        b"data", "text/plain", MediaFileKind.MEDIA, "foo.txt"
    )
    runtime.media_file_mgr._file_metadata[file_id] = MediaFileMetadata(
        MediaFileKind.MEDIA
    )

    media_url = storage.get_url(file_id)
    response = client.get(media_url)
    assert response.status_code == 200
    assert response.content == b"data"


def test_media_endpoint_download_headers(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that downloadable files have Content-Disposition attachment header."""
    client, runtime = starlette_client
    storage = runtime.media_file_mgr._storage
    file_id = storage.load_and_get_id(
        b"binary",
        "application/octet-stream",
        MediaFileKind.DOWNLOADABLE,
        "fancy name.bin",
    )
    runtime.media_file_mgr._file_metadata[file_id] = MediaFileMetadata(
        MediaFileKind.DOWNLOADABLE
    )

    media_url = storage.get_url(file_id)
    response = client.get(media_url)
    assert response.status_code == 200
    assert (
        response.headers["Content-Disposition"]
        == 'attachment; filename="fancy name.bin"'
    )


def test_media_endpoint_supports_range_requests(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Ensure the media endpoint serves byte ranges for streaming clients."""
    client, runtime = starlette_client
    storage = runtime.media_file_mgr._storage
    file_id = storage.load_and_get_id(
        b"abcdefghij", "video/mp4", MediaFileKind.MEDIA, "clip.mp4"
    )
    runtime.media_file_mgr._file_metadata[file_id] = MediaFileMetadata(
        MediaFileKind.MEDIA
    )

    media_url = storage.get_url(file_id)
    response = client.get(media_url, headers={"Range": "bytes=2-5"})

    assert response.status_code == HTTPStatus.PARTIAL_CONTENT
    assert response.content == b"cdef"
    assert response.headers["Content-Range"] == "bytes 2-5/10"
    assert response.headers["Accept-Ranges"] == "bytes"


def test_media_endpoint_rejects_invalid_ranges(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Ensure the media endpoint rejects unsatisfiable range headers."""
    client, runtime = starlette_client
    storage = runtime.media_file_mgr._storage
    file_id = storage.load_and_get_id(
        b"abcd", "video/mp4", MediaFileKind.MEDIA, "clip.mp4"
    )
    runtime.media_file_mgr._file_metadata[file_id] = MediaFileMetadata(
        MediaFileKind.MEDIA
    )

    media_url = storage.get_url(file_id)
    response = client.get(media_url, headers={"Range": "bytes=50-60"})

    assert response.status_code == HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE
    assert response.headers["Content-Range"] == "bytes */4"


@pytest.mark.parametrize(
    ("content", "media_type", "filename"),
    [
        (b"abcdefghij", "video/mp4", "clip.mp4"),
        (b"data" * 512, "text/plain", "data.txt"),
    ],
    ids=["video", "compressible_text"],
)
def test_media_endpoint_full_head_matches_get_headers(
    starlette_client: tuple[TestClient, _DummyRuntime],
    content: bytes,
    media_type: str,
    filename: str,
) -> None:
    """Check that full HEAD returns the GET content headers and an empty body."""
    client, runtime = starlette_client
    storage = runtime.media_file_mgr._storage
    file_id = storage.load_and_get_id(
        content, media_type, MediaFileKind.MEDIA, filename
    )
    runtime.media_file_mgr._file_metadata[file_id] = MediaFileMetadata(
        MediaFileKind.MEDIA
    )

    media_url = storage.get_url(file_id)
    response = client.head(media_url)
    get_response = client.get(media_url)

    assert response.status_code == 200
    assert response.headers["Content-Length"] == get_response.headers["Content-Length"]
    assert response.headers.get("Content-Encoding") == get_response.headers.get(
        "Content-Encoding"
    )
    assert response.headers["Accept-Ranges"] == "bytes"
    assert response.headers["Content-Type"] == get_response.headers["Content-Type"]
    assert response.content == b""


def test_media_endpoint_no_content_encoding_for_video(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Ensure video files are not gzip-compressed."""
    client, runtime = starlette_client
    storage = runtime.media_file_mgr._storage
    file_id = storage.load_and_get_id(
        b"video-data", "video/mp4", MediaFileKind.MEDIA, "clip.mp4"
    )
    runtime.media_file_mgr._file_metadata[file_id] = MediaFileMetadata(
        MediaFileKind.MEDIA
    )

    media_url = storage.get_url(file_id)
    response = client.get(media_url)

    assert response.status_code == 200
    # Media routes use Content-Encoding: identity to prevent gzip compression.
    # Both None and "identity" indicate no encoding is applied.
    assert response.headers.get("Content-Encoding") in {None, "identity"}


def test_media_endpoint_no_content_encoding_for_audio(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Ensure audio files are not gzip-compressed."""
    client, runtime = starlette_client
    storage = runtime.media_file_mgr._storage
    file_id = storage.load_and_get_id(
        b"audio-data", "audio/mpeg", MediaFileKind.MEDIA, "sound.mp3"
    )
    runtime.media_file_mgr._file_metadata[file_id] = MediaFileMetadata(
        MediaFileKind.MEDIA
    )

    media_url = storage.get_url(file_id)
    response = client.get(media_url)

    assert response.status_code == 200
    # Media routes use Content-Encoding: identity to prevent gzip compression.
    # Both None and "identity" indicate no encoding is applied.
    assert response.headers.get("Content-Encoding") in {None, "identity"}


@pytest.mark.parametrize(
    ("content", "media_type"),
    [
        (b"video-data-here", "video/mp4"),
        (b"text" * 32768, "text/plain"),
    ],
    ids=["video", "streamed_text"],
)
def test_media_endpoint_no_content_encoding_for_range_requests(
    starlette_client: tuple[TestClient, _DummyRuntime],
    content: bytes,
    media_type: str,
) -> None:
    """Check that range responses preserve their bytes through gzip middleware."""
    client, runtime = starlette_client
    storage = runtime.media_file_mgr._storage
    file_id = storage.load_and_get_id(content, media_type, MediaFileKind.MEDIA)
    runtime.media_file_mgr._file_metadata[file_id] = MediaFileMetadata(
        MediaFileKind.MEDIA
    )

    media_url = storage.get_url(file_id)
    response = client.get(
        media_url, headers={"Range": "bytes=1-", "Accept-Encoding": "gzip"}
    )

    assert response.status_code == HTTPStatus.PARTIAL_CONTENT
    assert response.headers.get("Content-Encoding") in {None, "identity"}
    assert response.content == content[1:]


def test_upload_put_adds_file(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that file uploads are stored correctly."""
    client, runtime = starlette_client
    response = client.put(
        "_stcore/upload_file/session123/fileid",
        files={"file": ("foo.txt", b"payload", "text/plain")},
    )
    assert response.status_code == 204
    stored = runtime.uploaded_file_mgr.file_storage["session123"]["fileid"]
    assert stored.data == b"payload"


def test_upload_put_inactive_session_explains_session_affinity(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that inactive session uploads explain multi-replica deployments."""
    client, _ = starlette_client

    response = client.put(
        "_stcore/upload_file/inactive-session/fileid",
        files={"file": ("foo.txt", b"payload", "text/plain")},
    )

    assert response.status_code == 400
    assert "Invalid session_id" in response.text
    assert "multi-replica deployment without sticky sessions / session affinity" in (
        response.text
    )
    assert (
        "https://docs.streamlit.io/develop/concepts/architecture/"
        "architecture#websockets-and-session-management"
    ) in response.text


def test_upload_put_enforces_max_size(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that uploads exceeding server.maxUploadSize are rejected."""
    client, _ = starlette_client

    # Configure small max size (1MB)
    with patch_config_options({"server.maxUploadSize": 1}):
        # 1. Check Content-Length header rejection
        response = client.put(
            "_stcore/upload_file/session123/fileid",
            files={"file": ("foo.txt", b"x" * (1024 * 1024 + 100), "text/plain")},
            # TestClient automatically sets Content-Length
        )
        assert response.status_code == 413
        assert response.text == "File too large"


def test_component_endpoint(starlette_client: tuple[TestClient, _DummyRuntime]) -> None:
    """Test that custom component files are served correctly."""
    client, _ = starlette_client
    response = client.get("/component/comp/index.html")
    assert response.status_code == 200
    assert response.text == "component"


def test_component_endpoint_sets_content_type(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Ensure the component endpoint sends the correct MIME type for JS assets."""
    client, _ = starlette_client
    response = client.get("/component/comp/bundle.js")
    assert response.status_code == 200
    assert response.headers["content-type"] is not None
    assert "javascript" in response.headers["content-type"]


def test_bidi_component_endpoint(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test the bidirectional component endpoint."""
    client, _ = starlette_client
    response = client.get("/_stcore/bidi-components/comp/index.html")
    assert response.status_code == 200
    assert response.text == "component"


def test_script_health_endpoint(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test the script health check endpoint."""
    client, runtime = starlette_client

    # Default enabled
    with patch_config_options({"server.scriptHealthCheckEnabled": True}):
        # Re-create app to apply config change
        app = create_starlette_app(runtime)
        with TestClient(app) as client:
            response = client.get("/_stcore/script-health-check")
            assert response.status_code == 200
            assert response.text == "ok"

            # Simulate failure
            runtime.script_health = (False, "error")
            response = client.get("/_stcore/script-health-check")
            assert response.status_code == 503
            assert response.text == "error"


def test_websocket_rejects_text_frames(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that the WebSocket endpoint rejects text frames."""
    client, _ = starlette_client
    # Starlette's receive_bytes() raises KeyError when text frame is received
    # instead of binary, because the message dict contains "text" not "bytes".
    with pytest.raises(KeyError):
        with client.websocket_connect("/_stcore/stream") as websocket:
            # Sending a text frame should fail - endpoint expects binary protobufs
            websocket.send_text("Hello")
            websocket.receive_text()


def test_upload_delete_removes_file(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that file deletions remove files from storage."""
    client, runtime = starlette_client
    runtime.uploaded_file_mgr.file_storage.setdefault("session123", {})["fileid"] = (
        UploadedFileRec(
            file_id="fileid",
            name="foo.txt",
            type="text/plain",
            data=b"payload",
        )
    )

    response = client.delete("/_stcore/upload_file/session123/fileid")
    assert response.status_code == 204
    assert "fileid" not in runtime.uploaded_file_mgr.file_storage["session123"]


@patch_config_options(
    {"server.enableXsrfProtection": True, "global.developmentMode": False}
)
def test_upload_rejects_without_xsrf_token(tmp_path: Path) -> None:
    """Test that uploads are rejected without a valid XSRF token when protection is enabled."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    # PUT without XSRF token should fail
    response = client.put(
        "_stcore/upload_file/session123/fileid",
        files={"file": ("foo.txt", b"payload", "text/plain")},
    )
    assert response.status_code == 403
    assert "XSRF" in response.text

    # DELETE without XSRF token should fail
    response = client.delete("_stcore/upload_file/session123/fileid")
    assert response.status_code == 403
    assert "XSRF" in response.text

    monkeypatch.undo()


@patch_config_options(
    {"server.enableXsrfProtection": True, "global.developmentMode": False}
)
def test_upload_accepts_with_valid_xsrf_token(tmp_path: Path) -> None:
    """Test that uploads succeed with a valid XSRF token when protection is enabled."""
    from streamlit.web.server.starlette import starlette_app_utils

    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    # Generate a valid XSRF token
    xsrf_token = starlette_app_utils.generate_xsrf_token_string()
    client.cookies.set("_streamlit_xsrf", xsrf_token)

    # PUT with valid XSRF token should succeed
    response = client.put(
        "_stcore/upload_file/session123/fileid",
        files={"file": ("foo.txt", b"payload", "text/plain")},
        headers={"X-Xsrftoken": xsrf_token},
    )
    assert response.status_code == 204

    monkeypatch.undo()


@patch_config_options({"global.developmentMode": False})
def test_host_config_excludes_localhost_when_not_dev(tmp_path: Path) -> None:
    """Test that localhost is excluded from allowed origins in production mode."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    response = client.get("/_stcore/host-config")
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert "http://localhost" not in body["allowedOrigins"]

    monkeypatch.undo()


@patch_config_options({"global.developmentMode": True})
def test_host_config_includes_localhost_in_dev(tmp_path: Path) -> None:
    """Test that localhost is included in allowed origins in development mode."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    response = client.get("/_stcore/host-config")
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert "http://localhost" in body["allowedOrigins"]

    monkeypatch.undo()


@patch_config_options(
    {
        "global.developmentMode": False,
        "client.allowedOrigins": [
            "https://custom.example.com",
            "https://another.example.com",
        ],
    }
)
def test_host_config_custom_allowed_origins(tmp_path: Path) -> None:
    """Test that custom client.allowedOrigins values are used."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    response = client.get("/_stcore/host-config")
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["allowedOrigins"] == [
        "https://custom.example.com",
        "https://another.example.com",
    ]
    # Verify defaults are NOT included when custom values are set
    assert "https://*.streamlit.app" not in body["allowedOrigins"]

    monkeypatch.undo()


@patch_config_options(
    {
        "global.developmentMode": False,
        "client.allowedOrigins": [],
    }
)
def test_host_config_empty_allowed_origins(tmp_path: Path) -> None:
    """Test that empty client.allowedOrigins results in empty list."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    response = client.get("/_stcore/host-config")
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    assert body["allowedOrigins"] == []

    monkeypatch.undo()


@patch_config_options(
    {
        "global.developmentMode": True,
        "client.allowedOrigins": [
            "https://custom.example.com",
            "https://another.example.com",
        ],
    }
)
def test_host_config_custom_origins_with_dev_mode(tmp_path: Path) -> None:
    """Test that localhost is appended to custom origins in dev mode."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    response = client.get("/_stcore/host-config")
    assert response.status_code == HTTPStatus.OK
    body = response.json()
    # Custom origins should be present
    assert "https://custom.example.com" in body["allowedOrigins"]
    assert "https://another.example.com" in body["allowedOrigins"]
    # localhost should be appended in dev mode
    assert "http://localhost" in body["allowedOrigins"]

    monkeypatch.undo()


@patch_config_options({"global.developmentMode": True})
def test_static_files_skipped_in_dev_mode(tmp_path: Path) -> None:
    """Test that static file serving is skipped in development mode."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    # Static mount should be absent; Starlette returns 404 for root request.
    response = client.get("/")
    assert response.status_code == HTTPStatus.NOT_FOUND


@pytest.mark.parametrize(
    ("static_serving_enabled", "expected_status"),
    [(True, HTTPStatus.OK), (False, HTTPStatus.NOT_FOUND)],
    ids=["enabled", "disabled"],
)
def test_app_static_files_served_only_when_enabled(
    tmp_path: Path, static_serving_enabled: bool, expected_status: HTTPStatus
) -> None:
    """Files next to the main script under static/ are served only when
    server.enableStaticServing is on.
    """
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")
    app_static_dir = tmp_path / "static"
    app_static_dir.mkdir()
    (app_static_dir / "data.txt").write_text("app static content")

    runtime = _DummyRuntime(component_dir)
    runtime._main_script_path = str(tmp_path / "main.py")  # type: ignore[attr-defined]

    with patch_config_options(
        {
            "server.enableStaticServing": static_serving_enabled,
            # Dev mode skips the frontend asset mount, which would otherwise
            # answer unknown paths with index.html.
            "global.developmentMode": True,
        }
    ):
        client = TestClient(create_starlette_app(runtime))
        response = client.get("/app/static/data.txt")

    assert response.status_code == expected_status
    if static_serving_enabled:
        assert response.text == "app static content"


@patch_config_options(
    {
        "server.enableXsrfProtection": True,
        "global.developmentMode": False,
        "server.cookieSecret": "test-signing-secret",
    }
)
def test_websocket_auth_cookie_yields_user_info(tmp_path: Path) -> None:
    """Test that auth cookies are properly parsed when valid XSRF token is provided."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    # Create auth cookie payload
    cookie_payload = json.dumps(
        {
            "origin": "http://testserver",
            "is_logged_in": True,
            "email": "user@example.com",
        }
    )
    cookie_value = starlette_app_utils.create_signed_value(
        "test-signing-secret",
        "_streamlit_user",
        cookie_payload,
    )

    # Generate a valid XSRF token (same token for cookie and subprotocol)
    xsrf_token = starlette_app_utils.generate_xsrf_token_string()

    # Set both cookies
    client.cookies.set("_streamlit_user", cookie_value.decode("utf-8"))
    client.cookies.set("_streamlit_xsrf", xsrf_token)

    # Connect with XSRF token in subprotocol (second position)
    with client.websocket_connect(
        "/_stcore/stream",
        headers={"Origin": "http://testserver"},
        subprotocols=["streamlit", xsrf_token],
    ) as websocket:
        websocket.close(code=1000)

    assert runtime.last_user_info is not None
    assert runtime.last_user_info.get("is_logged_in") is True
    assert runtime.last_user_info.get("email") == "user@example.com"

    monkeypatch.undo()


@patch_config_options({"server.enableXsrfProtection": False})
def test_websocket_accepts_existing_session(tmp_path: Path) -> None:
    """Test that WebSocket reconnection with existing session ID works."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    runtime = _DummyRuntime(component_dir)
    runtime._active_sessions.add("existing-456")
    app = create_starlette_app(runtime)
    client = TestClient(app)

    with client.websocket_connect(
        "_stcore/stream", subprotocols=["streamlit", "unused", "existing-456"]
    ) as websocket:
        websocket.close(code=1000)

    assert runtime.last_existing_session_id == "existing-456"


@patch_config_options({"global.developmentMode": False})
def test_static_files_fall_back_to_index(tmp_path: Path) -> None:
    """Ensure unknown paths return index.html so multipage routes work."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>home</html>")

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)

    with TestClient(app) as client:
        response = client.get("/page/does/not/exist")
        assert response.status_code == HTTPStatus.OK
        assert response.text == "<html>home</html>"
        assert response.headers["cache-control"] == "no-cache"

    monkeypatch.undo()


def test_agent_api_route_answers_instead_of_the_app_html(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """With defaults, the agent routes answer rather than falling through to
    the app's HTML: the interact route refuses a POST and any other method,
    the MCP route refuses a message with the 400 MCP clients fall back from
    and any other method, and the schema route reports that the API is off
    and refuses a POST itself, rather than leaving it to the static files
    mount.
    """
    client, runtime = starlette_client

    posted = client.post("/_stcore/agent/interact", json={})
    fetched = client.get("/_stcore/agent/interact")
    mcp_posted = client.post(
        "/_stcore/agent/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}
    )
    mcp_fetched = client.get("/_stcore/agent/mcp")
    schema = client.get("/_stcore/agent/openapi.json")
    schema_posted = client.post("/_stcore/agent/openapi.json")

    assert mcp_posted.status_code == HTTPStatus.BAD_REQUEST
    assert mcp_posted.json()["error"]["code"] == -32600
    assert mcp_posted.json()["error"]["message"].startswith("not_available: ")
    assert mcp_fetched.status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert "<html>" not in mcp_fetched.text

    assert posted.status_code == HTTPStatus.FORBIDDEN
    assert posted.json()["error"]["code"] == "not_available"
    assert fetched.status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert fetched.headers["Allow"] == "POST"
    assert "<html>" not in fetched.text
    assert schema.status_code == HTTPStatus.OK
    assert schema.json()["info"]["x-streamlit-agent-api"] == "disabled"
    assert schema_posted.status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert schema_posted.headers["Allow"] == "GET, HEAD"
    assert schema_posted.headers["Link"] == '<openapi.json>; rel="service-desc"'
    assert schema_posted.content == b""
    assert runtime.last_user_info is None


def test_a_reserved_path_refuses_other_methods_by_where_it_is(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """A method the health route does not take keeps the static files' 405 at
    the app's root, while a reserved path under a page's URL is a 404.
    """
    client, _ = starlette_client

    root = client.post("/_stcore/health")
    under_a_page = client.post("/page2/_stcore/agent/mcp", json={})

    assert root.status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert under_a_page.status_code == HTTPStatus.NOT_FOUND
    assert "<html>" not in under_a_page.text


def test_an_unknown_agent_path_is_a_404_beside_the_agent_routes(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """A path under the agent prefix that no route serves is a 404 for every
    method, while the agent routes beside it keep answering themselves.
    """
    client, _ = starlette_client

    fetched = client.get("/_stcore/agent/foo")
    posted = client.post("/_stcore/agent/foo", json={})
    route = client.get("/_stcore/agent/interact")

    assert fetched.status_code == HTTPStatus.NOT_FOUND
    assert "<html>" not in fetched.text
    assert posted.status_code == HTTPStatus.NOT_FOUND
    assert route.status_code == HTTPStatus.METHOD_NOT_ALLOWED
    assert route.headers["Allow"] == "POST"


@pytest.mark.parametrize(
    ("base_url", "mcp_path"),
    [("", "/_stcore/agent/mcp"), ("app", "/app/_stcore/agent/mcp")],
)
def test_the_mcp_url_with_a_trailing_slash_redirects_to_the_route(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, base_url: str, mcp_path: str
) -> None:
    """The MCP URL with a trailing slash falls through to the static files
    mount, whose 308 keeps the POST, so a client that follows it initializes.
    """
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>test</html>")
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))
    initialize = {"jsonrpc": "2.0", "id": 1, "method": "initialize"}

    with (
        patch_config_options(
            {
                "server.enableAgentApi": True,
                "server.baseUrlPath": base_url,
                "global.developmentMode": False,
            }
        ),
        TestClient(create_starlette_app(_DummyRuntime(component_dir))) as client,
    ):
        redirected = client.post(
            f"{mcp_path}/", json=initialize, follow_redirects=False
        )
        followed = client.post(f"{mcp_path}/", json=initialize)

    assert redirected.status_code == HTTPStatus.PERMANENT_REDIRECT
    assert redirected.headers["location"] == "../mcp"
    assert [response.status_code for response in followed.history] == [
        HTTPStatus.PERMANENT_REDIRECT
    ]
    assert followed.url.path == mcp_path
    assert followed.status_code == HTTPStatus.OK, followed.text
    assert followed.json()["result"]["serverInfo"]["name"] == "streamlit"


@patch_config_options({"global.developmentMode": False})
def test_static_files_apply_cache_headers(tmp_path: Path) -> None:
    """Ensure hashed static assets receive long-lived cache headers."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    (static_dir / "index.html").write_text("<html>home</html>")
    (static_dir / "app.123456.js").write_text("console.log('test')")

    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)

    with TestClient(app) as client:
        response = client.get("/app.123456.js")
        assert response.status_code == HTTPStatus.OK
        assert (
            response.headers["cache-control"]
            == f"public, immutable, max-age={STATIC_ASSET_CACHE_MAX_AGE_SECONDS}"
        )

    monkeypatch.undo()


@patch_config_options(
    {
        "server.enableXsrfProtection": True,
        "global.developmentMode": False,
        "server.cookieSecret": "test-signing-secret",
    }
)
def test_websocket_rejects_auth_cookie_without_valid_xsrf(tmp_path: Path) -> None:
    """Test that auth cookies are not parsed without valid XSRF token."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    # Create a valid auth cookie using Starlette's signing (itsdangerous-based)
    cookie_payload = json.dumps(
        {
            "origin": "http://testserver",
            "is_logged_in": True,
            "email": "user@example.com",
        }
    )
    cookie_value = starlette_app_utils.create_signed_value(
        "test-signing-secret",
        "_streamlit_user",
        cookie_payload,
    )

    # Set auth cookie but no XSRF cookie
    client.cookies.set("_streamlit_user", cookie_value.decode("utf-8"))

    # Connect without providing XSRF token in subprotocol
    with client.websocket_connect(
        "/_stcore/stream",
        headers={"Origin": "http://testserver"},
        subprotocols=["streamlit"],  # No XSRF token in second position
    ) as websocket:
        websocket.close(code=1000)

    # User info should NOT include auth data because XSRF validation failed
    assert runtime.last_user_info is not None
    assert runtime.last_user_info.get("is_logged_in") is not True
    assert runtime.last_user_info.get("email") is None

    monkeypatch.undo()


@patch_config_options(
    {
        "global.developmentMode": False,
        "global.e2eTest": False,
        "server.enableXsrfProtection": False,
    }
)
def test_websocket_ignores_debug_disconnect_in_production(tmp_path: Path) -> None:
    """Test that debug_disconnect_websocket is ignored in production mode."""

    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    with client.websocket_connect("/_stcore/stream") as websocket:
        # Send a debug_disconnect_websocket message
        back_msg = BackMsg()
        back_msg.debug_disconnect_websocket = True
        websocket.send_bytes(back_msg.SerializeToString())

        # Send a valid rerun message to verify connection is still alive
        back_msg2 = BackMsg()
        back_msg2.rerun_script.query_string = ""
        websocket.send_bytes(back_msg2.SerializeToString())

        # Close gracefully
        websocket.close(code=1000)

    # The runtime should have received the rerun message (connection wasn't closed)
    assert runtime.last_backmsg is not None
    _session_id, msg = runtime.last_backmsg
    assert msg.WhichOneof("type") == "rerun_script"

    monkeypatch.undo()


@patch_config_options(
    {
        "global.developmentMode": False,
        "global.e2eTest": False,
        "server.enableXsrfProtection": False,
    }
)
def test_websocket_ignores_debug_shutdown_in_production(tmp_path: Path) -> None:
    """Test that debug_shutdown_runtime is ignored in production mode."""
    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    static_dir = tmp_path / "static"
    static_dir.mkdir()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    with client.websocket_connect("/_stcore/stream") as websocket:
        # Send a debug_shutdown_runtime message
        back_msg = BackMsg()
        back_msg.debug_shutdown_runtime = True
        websocket.send_bytes(back_msg.SerializeToString())

        # Send a valid rerun message to verify connection is still alive
        back_msg2 = BackMsg()
        back_msg2.rerun_script.query_string = ""
        websocket.send_bytes(back_msg2.SerializeToString())

        # Close gracefully
        websocket.close(code=1000)

    # Runtime should NOT be stopped
    assert runtime.stopped is False

    monkeypatch.undo()


@patch_config_options(
    {
        "global.developmentMode": True,
        "global.e2eTest": False,
        "server.enableXsrfProtection": False,
    }
)
def test_websocket_allows_debug_shutdown_in_dev_mode(tmp_path: Path) -> None:
    """Test that debug_shutdown_runtime works in development mode."""

    component_dir = tmp_path / "component"
    component_dir.mkdir()
    (component_dir / "index.html").write_text("component")

    runtime = _DummyRuntime(component_dir)
    app = create_starlette_app(runtime)
    client = TestClient(app)

    with client.websocket_connect("/_stcore/stream") as websocket:
        # Send a debug_shutdown_runtime message
        back_msg = BackMsg()
        back_msg.debug_shutdown_runtime = True
        websocket.send_bytes(back_msg.SerializeToString())

    # Runtime should be stopped
    assert runtime.stopped is True


def test_websocket_closes_on_malformed_backmsg(
    starlette_client: tuple[TestClient, _DummyRuntime],
) -> None:
    """Test that a frame that fails to parse as a BackMsg closes the connection
    with a protocol error. The server does not report the frame into the session.
    """
    client, runtime = starlette_client

    with client.websocket_connect("/_stcore/stream") as websocket:
        # Send a valid frame first. It shows that only the malformed frame closes
        # the connection.
        back_msg = BackMsg()
        back_msg.rerun_script.query_string = ""
        websocket.send_bytes(back_msg.SerializeToString())

        websocket.send_bytes(b"\xff")

        # The client waits for a ForwardMsg and gets a disconnect instead.
        with pytest.raises(WebSocketDisconnect) as excinfo:
            websocket.receive_bytes()

    assert excinfo.value.code == 1002  # 1002 = Protocol Error

    # The valid frame reaches the runtime. The server never routes the malformed
    # frame into the session, so the session creates no Exception ForwardMsg for
    # it.
    assert runtime.last_backmsg is not None
    _session_id, msg = runtime.last_backmsg
    assert msg.WhichOneof("type") == "rerun_script"
    assert runtime.deserialization_exceptions == []


# ---------------------------------------------------------------------------
# Tests for the App class (st.App ASGI entry point)
# ---------------------------------------------------------------------------


class TestAppInit:
    """Tests for App initialization."""

    def test_app_accepts_string_path(self) -> None:
        """Test that App accepts a string script path."""
        from pathlib import Path

        app = App("main.py")
        assert app.script_path == Path("main.py")

    def test_app_accepts_path_object(self) -> None:
        """Test that App accepts a Path object as script path."""
        from pathlib import Path

        app = App(Path("main.py"))
        assert app.script_path == Path("main.py")

    def test_app_state_is_empty_initially(self) -> None:
        """Test that App state is empty on initialization."""
        app = App("main.py")
        assert app.state == {}

    def test_app_stores_user_routes(self) -> None:
        """Test that App stores user-provided routes."""

        async def handler(request: Any) -> None:
            pass

        routes = [Route("/api/health", handler)]
        app = App("main.py", routes=routes)
        assert len(app._user_routes) == 1

    def test_app_stores_user_middleware(self) -> None:
        """Test that App stores user-provided middleware."""
        from starlette.middleware.cors import CORSMiddleware

        middleware = [Middleware(CORSMiddleware, allow_origins=["*"])]
        app = App("main.py", middleware=middleware)
        assert len(app._user_middleware) == 1

    def test_app_stores_exception_handlers(self) -> None:
        """Test that App stores user-provided exception handlers."""

        async def handler(request: Any, exc: Exception) -> None:
            pass

        handlers = {ValueError: handler}
        app = App("main.py", exception_handlers=handlers)
        assert ValueError in app._exception_handlers

    def test_app_stores_debug_flag(self) -> None:
        """Test that App stores the debug flag."""
        app = App("main.py", debug=True)
        assert app._debug is True


class TestAppRouteValidation:
    """Tests for route validation in App."""

    @pytest.mark.parametrize("reserved_prefix", _RESERVED_ROUTE_PREFIXES)
    def test_app_rejects_reserved_route_prefix(self, reserved_prefix: str) -> None:
        """Test that App rejects routes that conflict with reserved prefixes."""

        async def handler(request: Any) -> None:
            pass

        route_path = f"{reserved_prefix}custom"
        routes = [Route(route_path, handler)]

        with pytest.raises(ValueError, match="conflicts with reserved Streamlit route"):
            App("main.py", routes=routes)

    def test_app_rejects_reserved_route_without_trailing_slash(self) -> None:
        """Test that App rejects reserved routes without trailing slash."""

        async def handler(request: Any) -> None:
            pass

        routes = [Route("/_stcore", handler)]
        with pytest.raises(ValueError, match="conflicts with reserved Streamlit route"):
            App("main.py", routes=routes)

    def test_app_accepts_non_reserved_routes(self) -> None:
        """Test that App accepts routes that don't conflict with reserved prefixes."""

        async def handler(request: Any) -> None:
            pass

        routes = [
            Route("/api/health", handler),
            Route("/webhook", handler),
            Route("/custom/route", handler),
        ]
        app = App("main.py", routes=routes)
        assert len(app._user_routes) == 3


class TestAppRun:
    """Tests for App.run()."""

    def test_run_reconfigures_cache_budget_created_in_raw_mode(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reset_runtime: None
    ) -> None:
        """App.run applies its cache limit after an earlier raw-mode cache call."""
        from streamlit import cache_data
        from streamlit.runtime.caching.cache_data_api import _data_caches
        from streamlit.runtime.caching.global_cache_budget import (
            _GLOBAL_CACHE_BUDGET_HOLDER,
            GlobalCacheBudget,
        )

        launcher = tmp_path / "app.py"
        launcher.write_text("import streamlit as st\n")
        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")
        monkeypatch.setattr(sys, "argv", [str(launcher)])

        budget = GlobalCacheBudget(max_bytes=None)
        with patch.object(_GLOBAL_CACHE_BUDGET_HOLDER, "budget", budget):

            @cache_data
            def raw_mode_cached_value() -> bytes:
                return b"cached before App.run"

            raw_mode_cached_value()
            app = App(script)
            with (
                patch("streamlit.config._on_config_parsed.send"),
                patch("streamlit.web.bootstrap._prepare_asgi_app_run_context"),
                patch("streamlit.web.server.starlette.starlette_server.UvicornRunner"),
            ):
                app.run(config={"server.maxCacheDataSize": "1KiB"})

            assert budget._max_bytes == 1024
            assert budget.total_bytes > 0
            _data_caches.clear_all()

    def test_run_uses_existing_app_instance_and_bootstrap_helpers(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reset_runtime: None
    ) -> None:
        """App.run should bootstrap direct launch without re-importing the app."""
        from streamlit import config

        launcher = tmp_path / "app.py"
        launcher.write_text("import streamlit as st\n")
        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")

        monkeypatch.setattr(config, "_main_script_path", None)
        monkeypatch.setattr(config, "_server_mode", config._server_mode)
        monkeypatch.setattr(sys, "argv", [str(launcher), "--date", "2026-06-14"])

        app = App(script)

        with (
            patch("streamlit.web.bootstrap.load_config_options") as load_config_options,
            patch(
                "streamlit.web.bootstrap._prepare_asgi_app_run_context"
            ) as prepare_asgi_context,
            patch(
                "streamlit.web.server.starlette.starlette_server.UvicornRunner"
            ) as runner_cls,
        ):
            app.run(config={"server.port": 8502})

        launcher_path = str(launcher.resolve())
        assert config._main_script_path == launcher_path
        load_config_options.assert_called_once_with({"server.port": 8502})
        prepare_asgi_context.assert_called_once_with(
            launcher_path,
            ["--date", "2026-06-14"],
            {"server.port": 8502},
            server_mode="starlette-app-direct",
        )
        runner_cls.assert_called_once_with(app)
        runner_cls.return_value.run.assert_called_once()

    def test_run_with_default_config_loads_empty_overrides(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reset_runtime: None
    ) -> None:
        """App.run with no config should load an empty set of flag overrides."""
        from streamlit import config

        launcher = tmp_path / "app.py"
        launcher.write_text("import streamlit as st\n")
        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")

        monkeypatch.setattr(config, "_main_script_path", None)
        monkeypatch.setattr(config, "_server_mode", config._server_mode)
        monkeypatch.setattr(sys, "argv", [str(launcher)])

        app = App(script)

        with (
            patch("streamlit.web.bootstrap.load_config_options") as load_config_options,
            patch(
                "streamlit.web.bootstrap._prepare_asgi_app_run_context"
            ) as prepare_asgi_context,
            patch("streamlit.web.server.starlette.starlette_server.UvicornRunner"),
        ):
            app.run()

        load_config_options.assert_called_once_with({})
        prepare_asgi_context.assert_called_once_with(
            str(launcher.resolve()), [], {}, server_mode="starlette-app-direct"
        )

    def test_run_reresolves_relative_script_path_against_launcher_dir(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reset_runtime: None
    ) -> None:
        """App.run should re-resolve a relative script_path against the launcher.

        When the process is launched via ``python /proj/app.py`` from a
        different working directory, a relative ``script_path`` must resolve
        against the launcher module's directory, not the cwd that was captured
        when the App was constructed.
        """
        from streamlit import config

        app_dir = tmp_path / "proj"
        app_dir.mkdir()
        launcher = app_dir / "app.py"
        launcher.write_text("import streamlit as st\n")
        (app_dir / "dashboard.py").write_text("import streamlit as st\n")

        other_dir = tmp_path / "elsewhere"
        other_dir.mkdir()

        monkeypatch.setattr(config, "_main_script_path", None)
        monkeypatch.setattr(config, "_server_mode", config._server_mode)
        monkeypatch.setattr(sys, "argv", [str(launcher)])

        # Construct the App from a working directory that is NOT the launcher's
        # directory so __init__ caches the (wrong) cwd-relative path.
        monkeypatch.chdir(other_dir)
        app = App("dashboard.py")
        assert app._resolve_script_path() == (other_dir / "dashboard.py").resolve()

        with (
            patch("streamlit.web.bootstrap.load_config_options"),
            patch("streamlit.web.bootstrap._prepare_asgi_app_run_context"),
            patch("streamlit.web.server.starlette.starlette_server.UvicornRunner"),
        ):
            app.run()

        assert app._resolve_script_path() == (app_dir / "dashboard.py").resolve()

    @pytest.mark.parametrize("argv0", ["", "-c", "-"])
    def test_run_falls_back_to_script_path_when_argv0_is_not_script(
        self,
        argv0: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        reset_runtime: None,
    ) -> None:
        """App.run should not use non-script sys.argv[0] as the launcher path.

        Python always provides at least ``['']`` for sys.argv, and interactive
        sessions, ``python -c``, or ``python -`` use ``sys.argv[0]`` values
        that are not script paths. Resolving those would silently yield bogus
        cwd-relative paths, so the launcher path must fall back to the resolved
        script path instead.
        """
        from streamlit import config

        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")

        monkeypatch.setattr(config, "_main_script_path", None)
        monkeypatch.setattr(config, "_server_mode", config._server_mode)
        monkeypatch.setattr(sys, "argv", [argv0, "--ignored"])

        app = App(script)
        expected_path = str(script.resolve())

        with (
            patch("streamlit.web.bootstrap.load_config_options"),
            patch(
                "streamlit.web.bootstrap._prepare_asgi_app_run_context"
            ) as prepare_asgi_context,
            patch("streamlit.web.server.starlette.starlette_server.UvicornRunner"),
        ):
            app.run()

        assert config._main_script_path == expected_path
        prepare_asgi_context.assert_called_once_with(
            expected_path, [], {}, server_mode="starlette-app-direct"
        )

    def test_run_preserves_cached_relative_script_path_when_no_launcher(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, reset_runtime: None
    ) -> None:
        """App.run should not re-anchor relative paths without a launcher file."""
        from streamlit import config

        script_dir = tmp_path / "sub"
        script_dir.mkdir()
        script = script_dir / "dashboard.py"
        script.write_text("import streamlit as st\n")

        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(config, "_main_script_path", None)
        monkeypatch.setattr(config, "_server_mode", config._server_mode)
        monkeypatch.setattr(sys, "argv", ["-c"])

        app = App("sub/dashboard.py")
        expected_path = script.resolve()
        assert app._resolve_script_path() == expected_path

        with (
            patch("streamlit.web.bootstrap.load_config_options"),
            patch("streamlit.web.bootstrap._prepare_asgi_app_run_context"),
            patch("streamlit.web.server.starlette.starlette_server.UvicornRunner"),
        ):
            app.run()

        assert config._main_script_path == str(expected_path)
        assert app._resolve_script_path() == expected_path

    def test_run_rejects_when_runtime_already_exists(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """App.run should fail clearly when a Runtime singleton already exists."""
        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")
        app = App(script)

        with (
            patch("streamlit.runtime.exists", return_value=True),
            patch(
                "streamlit.web.server.starlette.starlette_server.UvicornRunner"
            ) as runner_cls,
            pytest.raises(StreamlitAPIException, match="already running"),
        ):
            app.run()

        runner_cls.assert_not_called()

    def test_run_rejects_unknown_config_key(self, tmp_path: Path) -> None:
        """App.run should reject unknown config keys before config loading."""
        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")
        app = App(script)

        with pytest.raises(
            StreamlitAPIException,
            match=r"Unrecognized config option: 'unknown\.option'",
        ):
            app.run(config={"unknown.option": True})

    def test_run_rejects_sensitive_config_key(self, tmp_path: Path) -> None:
        """App.run should reject sensitive options like the CLI does."""
        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")
        app = App(script)

        with pytest.raises(
            StreamlitAPIException, match=r"server\.cookieSecret.*not allowed"
        ):
            app.run(config={"server.cookieSecret": "secret"})

    def test_run_rejects_non_mapping_config(self, tmp_path: Path) -> None:
        """App.run config must be a mapping."""
        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")
        app = App(script)

        with pytest.raises(
            StreamlitInvalidParameterTypeError, match=r"Invalid `config` type"
        ):
            app.run(config=["server.port"])  # type: ignore[arg-type]

    def test_run_exits_like_the_cli_for_invalid_env_var(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capsys: pytest.CaptureFixture[str],
        reset_runtime: None,
    ) -> None:
        """App.run should print the `streamlit run` error and exit with code 2."""
        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")
        app = App(script)
        monkeypatch.setenv("STREAMLIT_SERVER_MAX_UPLOAD_SIZE", "abc")

        with (
            patch(
                "streamlit.web.server.starlette.starlette_server.UvicornRunner"
            ) as runner_cls,
            pytest.raises(SystemExit) as exit_info,
        ):
            app.run()

        assert exit_info.value.code == 2
        error_output = capsys.readouterr().err.strip()
        assert error_output.startswith(
            "Error: Invalid value for '--server.maxUploadSize' "
            "(env var: 'STREAMLIT_SERVER_MAX_UPLOAD_SIZE'): "
        )
        assert "not a valid integer" in error_output
        runner_cls.assert_not_called()

    def test_run_ignores_invalid_env_var_overridden_by_config(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        reset_runtime: None,
    ) -> None:
        """An invalid env var is not an error when `config=` overrides the option."""
        script = tmp_path / "dashboard.py"
        script.write_text("import streamlit as st\n")
        app = App(script)
        monkeypatch.setenv("STREAMLIT_SERVER_MAX_UPLOAD_SIZE", "abc")

        with (
            patch("streamlit.web.bootstrap.load_config_options"),
            patch("streamlit.web.bootstrap._prepare_asgi_app_run_context"),
            patch(
                "streamlit.web.server.starlette.starlette_server.UvicornRunner"
            ) as runner_cls,
        ):
            app.run(config={"server.maxUploadSize": 300})

        runner_cls.return_value.run.assert_called_once()


class TestAppLifespan:
    """Tests for App lifespan handling."""

    def test_app_stores_user_lifespan(self) -> None:
        """Test that App stores the user-provided lifespan context manager."""

        @asynccontextmanager
        async def lifespan(app: App) -> AsyncGenerator[dict[str, Any], None]:
            yield {"key": "value"}

        app = App("main.py", lifespan=lifespan)
        assert app._user_lifespan is not None

    def test_lifespan_method_creates_runtime(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that lifespan() creates the runtime if not already created."""
        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\nst.write('hello')")

        app = App(script)
        assert app._runtime is None

        app.lifespan()

        assert app._runtime is not None
        # Runtime should be created but not started yet (lifespan will start it)
        from streamlit.runtime import RuntimeState

        assert app._runtime.state == RuntimeState.INITIAL

    def test_lifespan_method_sets_external_lifespan_flag(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that lifespan() sets _external_lifespan to True."""
        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\nst.write('hello')")

        app = App(script)
        assert app._external_lifespan is False

        app.lifespan()

        assert app._external_lifespan is True

    def test_lifespan_method_returns_combined_lifespan(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that lifespan() returns the _combined_lifespan method."""
        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\nst.write('hello')")

        app = App(script)
        result = app.lifespan()

        # Should return the bound method _combined_lifespan
        assert result == app._combined_lifespan
        assert callable(result)

    def test_lifespan_method_is_idempotent(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that calling lifespan() multiple times returns the same result."""
        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\nst.write('hello')")

        app = App(script)

        # Call lifespan() multiple times
        result1 = app.lifespan()
        result2 = app.lifespan()

        # Should return the same bound method
        assert result1 == result2
        # Runtime should only be created once
        assert app._runtime is not None

    def test_external_lifespan_flag_defaults_to_false(self) -> None:
        """Test that _external_lifespan defaults to False."""
        app = App("main.py")
        assert app._external_lifespan is False

    def test_standalone_use_after_lifespan_raises_error(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that using app standalone after calling lifespan() raises RuntimeError."""
        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\nst.write('hello')")

        app = App(script)
        # Call lifespan() which sets _external_lifespan = True
        app.lifespan()

        # Now trying to use the app standalone (which builds the starlette app)
        # should raise a RuntimeError
        with pytest.raises(RuntimeError, match="Cannot use App as standalone"):
            # Trigger __call__ which builds the starlette app
            asyncio.run(app({"type": "http"}, None, None))


class TestAppServerModeTracking:
    """Tests for server mode tracking in App."""

    @pytest.fixture(autouse=True)
    def reset_server_mode(self) -> Iterator[None]:
        """Reset the server mode before and after each test."""
        from streamlit import config

        original_mode = config._server_mode
        config._server_mode = None
        yield
        config._server_mode = original_mode

    def test_standalone_app_via_cli_sets_starlette_app_mode(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that standalone st.App via CLI keeps 'starlette-app' mode."""
        from streamlit import config

        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\nst.write('hello')")

        # Simulate CLI setting the mode (bootstrap.run_asgi_app does this)
        config._server_mode = "starlette-app"

        app = App(script)

        with TestClient(app) as client:
            # _combined_lifespan runs and should NOT change mode
            # since _external_lifespan is False
            response = client.get("/_stcore/health")
            assert response.status_code == HTTPStatus.OK

        # Mode should remain starlette-app
        assert config._server_mode == "starlette-app"

    def test_mounted_app_via_cli_sets_asgi_mounted_mode(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that mounted st.App via CLI changes to 'asgi-mounted' mode."""
        from streamlit import config

        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\nst.write('hello')")

        # Simulate CLI setting the mode (bootstrap.run_asgi_app does this)
        config._server_mode = "starlette-app"

        app = App(script)
        # Simulate mounting: calling lifespan() sets _external_lifespan = True
        app.lifespan()

        # Create a wrapper app that uses the lifespan
        from starlette.applications import Starlette

        wrapper = Starlette(lifespan=app.lifespan())
        wrapper.mount("/streamlit", app)

        with TestClient(wrapper) as client:
            # The combined lifespan runs and should change mode to asgi-mounted
            response = client.get("/streamlit/_stcore/health")
            assert response.status_code == HTTPStatus.OK

        # Mode should be changed to asgi-mounted
        assert config._server_mode == "asgi-mounted"

    def test_standalone_app_via_external_asgi_sets_asgi_server_mode(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that standalone st.App via external ASGI sets 'asgi-server' mode."""
        from streamlit import config

        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\nst.write('hello')")

        # No CLI, so server_mode is None (simulating direct uvicorn usage)
        assert config._server_mode is None

        app = App(script)

        with TestClient(app) as client:
            # _combined_lifespan runs and should set mode to asgi-server
            response = client.get("/_stcore/health")
            assert response.status_code == HTTPStatus.OK

        # Mode should be asgi-server
        assert config._server_mode == "asgi-server"

    def test_mounted_app_via_external_asgi_sets_asgi_mounted_mode(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that mounted st.App via external ASGI sets 'asgi-mounted' mode."""
        from streamlit import config

        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\nst.write('hello')")

        # No CLI, so server_mode is None (simulating direct uvicorn usage)
        assert config._server_mode is None

        app = App(script)
        # Simulate mounting: calling lifespan() sets _external_lifespan = True
        lifespan_cm = app.lifespan()

        # Create a wrapper app that uses the lifespan
        from starlette.applications import Starlette

        wrapper = Starlette(lifespan=lifespan_cm)
        wrapper.mount("/streamlit", app)

        with TestClient(wrapper) as client:
            # The combined lifespan runs and should set mode to asgi-mounted
            response = client.get("/streamlit/_stcore/health")
            assert response.status_code == HTTPStatus.OK

        # Mode should be asgi-mounted
        assert config._server_mode == "asgi-mounted"


class TestAppScriptPathResolution:
    """Tests for script path resolution in App."""

    def test_absolute_path_is_returned_unchanged(self, tmp_path: Path) -> None:
        """Test that absolute script paths are returned unchanged."""
        script_path = tmp_path / "main.py"
        script_path.touch()

        app = App(script_path)
        resolved = app._resolve_script_path()
        assert resolved == script_path

    def test_relative_path_is_resolved_to_cwd(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that relative script paths are resolved relative to cwd."""
        from streamlit import config

        # Ensure _main_script_path is None at construction so __init__ takes
        # the CWD branch. The autouse fixture restores state between tests but
        # does not reset to None at start, so we pin it here for robustness
        # against any cross-module test-order pollution.
        monkeypatch.setattr(config, "_main_script_path", None)

        app = App("main.py")
        # The relative path should be resolved to an absolute path. Note that
        # App.__init__ caches the resolved path and sets config._main_script_path
        # as a side-effect, so this call returns the cached value computed via
        # the CWD branch during __init__.
        resolved = app._resolve_script_path()
        assert resolved.is_absolute()
        assert resolved.name == "main.py"
        assert resolved == (Path.cwd() / "main.py").resolve()

    def test_relative_path_uses_main_script_path_when_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that relative paths resolve relative to main_script_path when set by CLI."""
        from streamlit import config

        # Simulate CLI setting the main script path
        main_script = tmp_path / "app" / "server.py"
        main_script.parent.mkdir(parents=True, exist_ok=True)
        main_script.touch()
        monkeypatch.setattr(config, "_main_script_path", str(main_script))

        app = App("pages/dashboard.py")
        resolved = app._resolve_script_path()

        # Should resolve relative to main_script_path's parent directory
        expected = (tmp_path / "app" / "pages" / "dashboard.py").resolve()
        assert resolved == expected
        # Should NOT resolve relative to cwd
        assert resolved != (Path.cwd() / "pages" / "dashboard.py").resolve()

    def test_nonexistent_script_raises_file_not_found(
        self, tmp_path: Path, reset_runtime: None
    ) -> None:
        """Test that a descriptive FileNotFoundError is raised for non-existent scripts."""
        nonexistent_script = tmp_path / "does_not_exist.py"
        app = App(nonexistent_script)

        with pytest.raises(FileNotFoundError) as exc_info:
            app._create_runtime()

        # Error message should include the path and be descriptive
        assert "does_not_exist.py" in str(exc_info.value)
        assert "not found" in str(exc_info.value).lower()

    def test_init_sets_main_script_path_when_unset(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """App.__init__ sets config._main_script_path when it is unset.

        This makes the script-level `.streamlit/config.toml` discoverable when
        st.App is launched directly via an external ASGI server (regression
        guard for issue #15215).
        """
        from streamlit import config

        monkeypatch.setattr(config, "_main_script_path", None)

        script = tmp_path / "app.py"
        script.write_text("import streamlit as st\n")
        monkeypatch.chdir(tmp_path)

        App("app.py")

        assert config._main_script_path == str(script.resolve())

    def test_init_does_not_overwrite_main_script_path_when_set(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """App.__init__ must not clobber a value already set by `streamlit run`."""
        from streamlit import config

        cli_script = tmp_path / "cli_entry.py"
        cli_script.touch()
        monkeypatch.setattr(config, "_main_script_path", str(cli_script))

        App("dashboard/app.py")

        assert config._main_script_path == str(cli_script)

    def test_init_caches_resolved_script_path_against_main_script_path_mutation(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The cached _resolved_script_path keeps _resolve_script_path() stable.

        After __init__ assigns config._main_script_path, a second call to
        _resolve_script_path() must NOT re-route the relative path through the
        CLI branch (which would mis-resolve `myapp/app.py` to
        `<cwd>/myapp/myapp/app.py`).
        """
        from streamlit import config

        monkeypatch.setattr(config, "_main_script_path", None)

        project = tmp_path / "myproject"
        myapp = project / "myapp"
        myapp.mkdir(parents=True)
        (myapp / "app.py").write_text("import streamlit as st\n")
        monkeypatch.chdir(project)

        app = App("myapp/app.py")

        expected = (myapp / "app.py").resolve()
        # Calling _resolve_script_path() again must return the original cached
        # value, not a path with a duplicated `myapp/` segment.
        assert app._resolve_script_path() == expected
        assert app._resolve_script_path() == expected
        # And the public script_path property still reflects the user input.
        assert app.script_path == Path("myapp/app.py")


class TestAppConfigDiscovery:
    """Regression tests for issue #15215.

    `st.App` launched directly via uvicorn (or another external ASGI server)
    from a working directory that is not the script's directory must still
    discover the script-level `.streamlit/config.toml`.
    """

    def test_raw_mode_cache_does_not_snapshot_config_before_external_startup(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        reset_runtime: None,
    ) -> None:
        """A pre-start cache is activated using the app script's config."""
        from streamlit import cache_data, config
        from streamlit.runtime.caching.cache_data_api import _data_caches
        from streamlit.runtime.caching.global_cache_budget import (
            _GLOBAL_CACHE_BUDGET_HOLDER,
            get_global_cache_budget,
        )

        monkeypatch.setattr(config, "_main_script_path", None)
        monkeypatch.setattr(config, "_config_options", None)

        project = tmp_path / "myproject"
        myapp = project / "myapp"
        (myapp / ".streamlit").mkdir(parents=True)
        (myapp / ".streamlit" / "config.toml").write_text(
            '[server]\nmaxCacheDataSize = "1KiB"\n[theme]\nprimaryColor = "#ff0000"\n'
        )
        (myapp / "app.py").write_text("import streamlit as st\n")
        monkeypatch.chdir(project)

        with patch.object(_GLOBAL_CACHE_BUDGET_HOLDER, "budget", None):

            @cache_data(show_spinner=False)
            def raw_mode_cached_value() -> bytes:
                return b"cached before external App startup"

            try:
                raw_mode_cached_value()
                budget = get_global_cache_budget()

                assert budget.max_bytes is None
                assert config._config_options is None

                app = App("myapp/app.py")
                # Creating the externally managed lifespan creates Runtime,
                # which is the explicit cache-budget configuration point.
                with patch.object(config._on_config_parsed, "send"):
                    app.lifespan()

                assert budget.max_bytes == 1024
                assert budget.total_bytes > 0
                assert config.get_option("theme.primaryColor") == "#ff0000"
            finally:
                _data_caches.clear_all()

    def test_script_level_config_discovered_with_relative_script_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Reproduce issue #15215: cwd != script dir, relative script path."""
        from streamlit import config

        monkeypatch.setattr(config, "_main_script_path", None)
        monkeypatch.setattr(config, "_config_options", None)

        project = tmp_path / "myproject"
        myapp = project / "myapp"
        (myapp / ".streamlit").mkdir(parents=True)
        (myapp / ".streamlit" / "config.toml").write_text(
            '[theme]\nprimaryColor = "#ff0000"\n'
        )
        (myapp / "app.py").write_text("import streamlit as st\n")
        monkeypatch.chdir(project)

        App("myapp/app.py")
        # Stub out the config-parsed signal: any prior test that constructed
        # an `AppSession` and registered file watchers leaves a strong
        # reference on `_on_config_parsed`. Firing those receivers here would
        # touch closed asyncio event loops from those defunct sessions.
        with patch.object(config._on_config_parsed, "send"):
            config.get_config_options(force_reparse=True)

        assert config.get_option("theme.primaryColor") == "#ff0000"

    def test_script_level_config_discovered_with_absolute_script_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Same regression as #15215, but with an absolute script path."""
        from streamlit import config

        monkeypatch.setattr(config, "_main_script_path", None)
        monkeypatch.setattr(config, "_config_options", None)

        myapp = tmp_path / "myapp"
        (myapp / ".streamlit").mkdir(parents=True)
        (myapp / ".streamlit" / "config.toml").write_text(
            '[theme]\nprimaryColor = "#00ff00"\n'
        )
        (myapp / "app.py").write_text("import streamlit as st\n")
        monkeypatch.chdir(tmp_path)

        App(str((myapp / "app.py").resolve()))
        # See note in the relative-path variant above.
        with patch.object(config._on_config_parsed, "send"):
            config.get_config_options(force_reparse=True)

        assert config.get_option("theme.primaryColor") == "#00ff00"

    def test_get_config_files_includes_script_level_path(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Anti-regression: `config.get_config_files` must include the
        script-level config path after `App.__init__` runs."""
        from streamlit import config

        monkeypatch.setattr(config, "_main_script_path", None)

        myapp = tmp_path / "myapp"
        myapp.mkdir()
        (myapp / "app.py").write_text("import streamlit as st\n")
        monkeypatch.chdir(tmp_path)

        App("myapp/app.py")

        expected = file_util.get_main_script_streamlit_file_path(
            str((myapp / "app.py").resolve()), "config.toml"
        )
        files = config.get_config_files("config.toml")
        assert expected in files


class TestAppExports:
    """Tests for App module exports."""

    def test_app_is_exported_from_starlette_package(self) -> None:
        """Test that App is exported from the web.server.starlette package."""
        from streamlit.web.server.starlette import App as ExportedApp

        assert ExportedApp is App

    def test_app_is_exported_from_streamlit_starlette(self) -> None:
        """Test that App is exported from the streamlit.starlette shortcut."""
        from streamlit.starlette import App as ShortcutApp

        assert ShortcutApp is App

    def test_app_is_exported_from_st_namespace(self) -> None:
        """Test that App is exported from the main st namespace."""
        import streamlit as st

        assert st.App is App

    def test_reserved_route_prefixes_constant(self) -> None:
        """Test that reserved route prefixes constant is defined correctly."""
        assert "/_stcore/" in _RESERVED_ROUTE_PREFIXES
        assert "/media/" in _RESERVED_ROUTE_PREFIXES
        assert "/component/" in _RESERVED_ROUTE_PREFIXES
        assert "/static/" in _RESERVED_ROUTE_PREFIXES


# --- Integration Tests for App class ---


@pytest.fixture
def simple_script(tmp_path: Path) -> Path:
    """Create a simple Streamlit script for testing."""
    script = tmp_path / "main.py"
    script.write_text('import streamlit as st\nst.write("Hello")\n')
    return script


@pytest.fixture
def reset_runtime() -> Iterator[None]:
    """Reset the Runtime singleton before and after each test."""
    from streamlit.runtime import Runtime

    Runtime._instance = None
    yield
    Runtime._instance = None


class TestAppAsgi:
    """Integration tests for App as an ASGI application."""

    @pytest.fixture(autouse=True)
    def _reset_runtime(self, reset_runtime: None) -> None:
        """Auto-use the reset_runtime fixture for all tests in this class."""

    @pytest.fixture(autouse=True)
    def _mock_static_dir(self, tmp_path: Path) -> Iterator[None]:
        """Mock the static directory for all tests in this class."""
        static_dir = tmp_path / "static"
        static_dir.mkdir()
        # Starlette's StaticFiles requires index.html to exist when html=True
        (static_dir / "index.html").write_text("<html>test</html>")
        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))
        yield
        monkeypatch.undo()

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_app_serves_health_endpoint(self, simple_script: Path) -> None:
        """Test that App serves Streamlit's health endpoint."""
        app = App(simple_script)
        with TestClient(app) as client:
            response = client.get("/_stcore/health")
            assert response.status_code == 200
            assert response.text == "ok"

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_app_serves_custom_routes(self, simple_script: Path) -> None:
        """Test that App serves user-provided custom routes."""

        async def api_health(request: Request) -> JSONResponse:
            return JSONResponse({"status": "healthy"})

        routes = [Route("/api/health", api_health)]
        app = App(simple_script, routes=routes)

        with TestClient(app) as client:
            response = client.get("/api/health")
            assert response.status_code == 200
            assert response.json() == {"status": "healthy"}

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_app_lifespan_populates_state(self, simple_script: Path) -> None:
        """Test that user lifespan can populate app state."""
        startup_count = 0
        shutdown_count = 0

        @asynccontextmanager
        async def lifespan(app: App) -> AsyncGenerator[dict[str, Any], None]:
            nonlocal startup_count, shutdown_count
            startup_count += 1
            yield {"model": "loaded", "version": "1.0"}
            shutdown_count += 1

        app = App(simple_script, lifespan=lifespan)

        with TestClient(app) as client:
            assert startup_count == 1
            assert app.state == {"model": "loaded", "version": "1.0"}
            # State should not contain unexpected keys
            assert len(app.state) == 2
            client.get("/_stcore/health")  # Just verify it works

        assert shutdown_count == 1

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_app_applies_custom_middleware(self, simple_script: Path) -> None:
        """Test that user-provided middleware is applied."""
        middleware_call_count = 0

        class TestMiddleware:
            def __init__(self, app: Any) -> None:
                self.app = app

            async def __call__(
                self, scope: dict[str, Any], receive: Any, send: Any
            ) -> None:
                nonlocal middleware_call_count
                if scope["type"] == "http":
                    middleware_call_count += 1
                await self.app(scope, receive, send)

        middleware = [Middleware(TestMiddleware)]
        app = App(simple_script, middleware=middleware)

        with TestClient(app) as client:
            client.get("/_stcore/health")
            # Middleware should be called exactly once for this request
            assert middleware_call_count == 1

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_app_custom_routes_have_priority_over_fallback(
        self, simple_script: Path
    ) -> None:
        """Test that custom routes take priority over Streamlit's fallback routes."""

        async def custom_root(request: Request) -> JSONResponse:
            return JSONResponse({"custom": True})

        routes = [Route("/", custom_root)]
        app = App(simple_script, routes=routes)

        with TestClient(app) as client:
            response = client.get("/")
            assert response.status_code == 200
            assert response.json() == {"custom": True}

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_app_lifespan_without_yield_state(self, simple_script: Path) -> None:
        """Test that lifespan works even when yielding None."""
        startup_called = False

        @asynccontextmanager
        async def lifespan(app: App) -> AsyncGenerator[None, None]:
            nonlocal startup_called
            startup_called = True
            yield

        app = App(simple_script, lifespan=lifespan)

        with TestClient(app) as client:
            assert startup_called
            assert app.state == {}
            client.get("/_stcore/health")


class TestHealthEndpointMessages:
    """Tests for health endpoint state-specific messages."""

    @pytest.mark.parametrize(
        ("runtime_state", "expected_text"),
        [
            ("INITIAL", "Runtime not started"),
            ("STOPPING", "shutting down"),
            ("STOPPED", "stopped"),
        ],
        ids=["initial", "stopping", "stopped"],
    )
    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_health_returns_503_with_state_message(
        self,
        tmp_path: Path,
        runtime_state: str,
        expected_text: str,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Test that health endpoint returns 503 with state-specific messages."""
        component_dir = tmp_path / "component"
        component_dir.mkdir()
        (component_dir / "index.html").write_text("component")

        static_dir = tmp_path / "static"
        static_dir.mkdir()
        monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

        runtime = _DummyRuntime(component_dir)
        runtime._is_ready = (False, "not ready")
        runtime._state = runtime_state

        app = create_starlette_app(runtime)
        client = TestClient(app, raise_server_exceptions=False)

        response = client.get("/_stcore/health")

        assert response.status_code == 503
        assert expected_text.lower() in response.text.lower()


class TestAppAutoStart:
    """Tests for App auto-start runtime behavior when mounted without explicit lifespan."""

    @pytest.fixture(autouse=True)
    def _reset_runtime(self, reset_runtime: None) -> None:
        """Auto-use the reset_runtime fixture for all tests in this class."""

    @pytest.fixture(autouse=True)
    def _mock_static_dir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Mock the static directory for all tests in this class."""
        static_dir = tmp_path / "static"
        static_dir.mkdir()
        (static_dir / "index.html").write_text("<html>test</html>")
        monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    @pytest.fixture(autouse=True)
    def _reset_server_mode(self) -> Iterator[None]:
        """Reset the server mode before and after each test."""
        from streamlit import config

        original_mode = config._server_mode
        config._server_mode = None
        yield
        config._server_mode = original_mode

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_auto_start_runtime_when_mounted_without_lifespan(
        self, simple_script: Path
    ) -> None:
        """Test that runtime auto-starts when App is mounted without explicit lifespan."""
        from starlette.applications import Starlette

        from streamlit import config
        from streamlit.runtime import RuntimeState

        app = App(simple_script)

        # Mount without using lifespan()
        wrapper = Starlette()
        wrapper.mount("/streamlit", app)

        # Before first request, runtime should not exist
        assert app._runtime is None

        with TestClient(wrapper) as client:
            # First request should trigger auto-start
            response = client.get("/streamlit/_stcore/health")
            assert response.status_code == 200

            # Runtime should now exist and be running
            assert app._runtime is not None
            assert app._auto_started is True
            # The runtime should have been started
            assert app._runtime.state != RuntimeState.INITIAL

        # Server mode should be set to asgi-mounted
        assert config._server_mode == "asgi-mounted"

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_auto_start_does_not_run_when_lifespan_used(
        self, simple_script: Path
    ) -> None:
        """Test that auto-start is not triggered when lifespan() is used."""
        from starlette.applications import Starlette

        app = App(simple_script)
        lifespan_cm = app.lifespan()

        wrapper = Starlette(lifespan=lifespan_cm)
        wrapper.mount("/streamlit", app)

        with TestClient(wrapper) as client:
            response = client.get("/streamlit/_stcore/health")
            assert response.status_code == 200

            # Runtime should exist but auto_started should be False
            assert app._runtime is not None
            assert app._auto_started is False

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_auto_start_warns_when_user_lifespan_provided_but_not_used(
        self, simple_script: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that a warning is logged when user provides lifespan but mounts without using it."""
        from contextlib import asynccontextmanager
        from unittest.mock import MagicMock

        from starlette.applications import Starlette

        from streamlit import logger

        # Mock the logger to capture warning calls
        mock_logger = MagicMock()
        monkeypatch.setattr(logger, "get_logger", lambda name: mock_logger)

        # User provides a lifespan to App.__init__
        @asynccontextmanager
        async def user_lifespan(app):
            yield

        app = App(simple_script, lifespan=user_lifespan)

        # But then mounts without calling app.lifespan() - this is a misconfiguration
        wrapper = Starlette()
        wrapper.mount("/streamlit", app)

        with TestClient(wrapper) as client:
            response = client.get("/streamlit/_stcore/health")
            assert response.status_code == 200

        # Should warn about the skipped lifespan
        mock_logger.warning.assert_called_once()
        warning_msg = mock_logger.warning.call_args[0][0].lower()
        assert "auto-starting runtime" in warning_msg
        assert "lifespan" in warning_msg

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_concurrent_requests_do_not_trigger_multiple_startups(
        self, simple_script: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Test that concurrent requests don't trigger multiple runtime startups.

        The lock should ensure only one request can start the runtime even if
        multiple requests arrive simultaneously.
        """
        import asyncio
        from concurrent.futures import ThreadPoolExecutor

        from starlette.applications import Starlette

        from streamlit import config

        app = App(simple_script)

        # Track how many times _auto_start_runtime is called
        auto_start_call_count = 0
        original_auto_start = app._auto_start_runtime

        async def counting_auto_start() -> None:
            nonlocal auto_start_call_count
            auto_start_call_count += 1
            # Add small delay to increase chance of race condition
            await asyncio.sleep(0.1)
            await original_auto_start()

        wrapper = Starlette()
        wrapper.mount("/streamlit", app)

        # Patch after wrapper is created but before requests
        monkeypatch.setattr(app, "_auto_start_runtime", counting_auto_start)

        with TestClient(wrapper) as client:
            # Make multiple concurrent requests
            with ThreadPoolExecutor(max_workers=5) as executor:
                futures = [
                    executor.submit(client.get, "/streamlit/_stcore/health")
                    for _ in range(5)
                ]
                responses = [f.result() for f in futures]

            # All requests should succeed
            for response in responses:
                assert response.status_code == 200

        # Despite concurrent requests, _auto_start_runtime should only be called once
        assert auto_start_call_count == 1
        assert app._auto_started is True
        assert config._server_mode == "asgi-mounted"


@pytest.mark.anyio
async def test_combined_lifespan_requires_created_runtime(simple_script: Path) -> None:
    """The lifespan refuses to run before the runtime has been created."""
    app = App(simple_script)

    with pytest.raises(RuntimeError, match="Runtime not initialized"):
        async with app._combined_lifespan(Starlette()):
            pass


@pytest.mark.usefixtures("reset_runtime")
def test_stopped_app_restores_earlier_warning_filters(simple_script: Path) -> None:
    """After an in-process server stops, an "error" filter set before it raises again."""

    def use_deprecated_command() -> None:
        show_deprecation_warning("old", show_in_browser=False)

    with warnings.catch_warnings(record=True) as recorded:
        warnings.simplefilter("error", StreamlitDeprecationWarning)
        with TestClient(App(simple_script)):
            warnings.filterwarnings("ignore", message="added while running")
            use_deprecated_command()

        # The same line raises, although the server already reported it.
        with pytest.raises(StreamlitDeprecationWarning, match="old"):
            use_deprecated_command()
        # Filters added while the server ran are kept.
        warnings.warn("added while running", UserWarning, stacklevel=1)

    assert [str(w.message) for w in recorded] == ["old"]


@pytest.mark.anyio
async def test_auto_start_runtime_without_runtime_is_noop(
    simple_script: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Auto-start does nothing when no runtime has been created."""
    mock_prepare = Mock()
    monkeypatch.setattr(
        "streamlit.web.bootstrap.prepare_streamlit_environment", mock_prepare
    )
    app = App(simple_script)

    await app._auto_start_runtime()

    assert app._auto_started is False
    mock_prepare.assert_not_called()


@pytest.mark.anyio
@pytest.mark.parametrize(
    "stop_side_effect",
    [None, RuntimeError("Event loop is closed")],
    ids=["stops_cleanly", "event_loop_closed"],
)
async def test_auto_start_registers_exit_cleanup_that_stops_runtime(
    simple_script: Path,
    monkeypatch: pytest.MonkeyPatch,
    stop_side_effect: Exception | None,
) -> None:
    """Auto-start registers an exit hook that stops the runtime, and a closed
    event loop during interpreter shutdown does not raise from that hook.
    """
    registered: list[Callable[[], None]] = []
    monkeypatch.setattr(atexit, "register", registered.append)
    monkeypatch.setattr("streamlit.web.bootstrap.prepare_streamlit_environment", Mock())
    monkeypatch.setattr(
        "streamlit.web.server.starlette.starlette_app._set_anyio_thread_limiter",
        Mock(),
    )
    monkeypatch.setattr(config, "_server_mode", "asgi-mounted")

    runtime = MagicMock()
    runtime.start = AsyncMock()
    runtime.stop = Mock(side_effect=stop_side_effect)
    app = App(simple_script)
    app._runtime = runtime

    await app._auto_start_runtime()

    runtime.start.assert_awaited_once()
    runtime.stop.assert_not_called()
    assert len(registered) == 1

    registered[0]()

    runtime.stop.assert_called_once_with()


# --- Tests for App secrets parameter ---


class TestAppSecrets:
    """Tests for App programmatic secrets parameter."""

    @pytest.fixture(autouse=True)
    def _reset_runtime(self, reset_runtime: None) -> None:
        """Auto-use the reset_runtime fixture for all tests in this class."""

    @pytest.fixture(autouse=True)
    def _mock_static_dir(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Mock the static directory for all tests in this class."""
        static_dir = tmp_path / "static"
        static_dir.mkdir()
        (static_dir / "index.html").write_text("<html>test</html>")
        monkeypatch.setattr(file_util, "get_static_dir", lambda: str(static_dir))

    @pytest.fixture(autouse=True)
    def _reset_secrets(self) -> Iterator[None]:
        """Reset secrets singleton and restore os.environ before and after each test."""
        from streamlit.runtime.secrets import secrets_singleton

        # Save current environ to restore after test (secrets can promote to environ)
        prev_environ = dict(os.environ)

        secrets_singleton._reset()
        yield
        secrets_singleton._reset()

        # Restore original environ
        os.environ.clear()
        os.environ.update(prev_environ)

    def test_stores_secrets(self, simple_script: Path) -> None:
        """App stores the secrets parameter for later use."""
        secrets = {"api_key": "secret123", "nested": {"value": 42}}
        app = App(simple_script, secrets=secrets)

        assert app._programmatic_secrets is not None
        assert app._programmatic_secrets["api_key"] == "secret123"
        assert app._programmatic_secrets["nested"]["value"] == 42

    def test_accepts_none_secrets(self, simple_script: Path) -> None:
        """App accepts None for secrets parameter."""
        app = App(simple_script, secrets=None)
        assert app._programmatic_secrets is None

    @pytest.mark.parametrize(
        ("secrets", "expected_match"),
        [
            pytest.param({"bad": None}, "Unsupported type 'NoneType'", id="none"),
            pytest.param(
                {"outer": {"inner": [1, None]}},
                r"at 'outer\.inner\[1\]'",
                id="nested_none_in_list",
            ),
            pytest.param(
                {1: "value"}, r"Dictionary keys.*must be strings", id="int_key"
            ),
        ],
    )
    def test_validates_secrets_types_at_construction(
        self, simple_script: Path, secrets: dict[str, Any], expected_match: str
    ) -> None:
        """Invalid secret types raise TypeError at construction."""
        with pytest.raises(TypeError, match=expected_match):
            App(simple_script, secrets=secrets)

    @pytest.mark.parametrize(
        "non_mapping",
        [
            pytest.param(["a", "b"], id="list"),
            pytest.param("string", id="str"),
            pytest.param(42, id="int"),
        ],
    )
    def test_rejects_non_mapping_secrets(
        self, simple_script: Path, non_mapping: Any
    ) -> None:
        """Non-mapping secrets types raise TypeError."""
        with pytest.raises(TypeError, match=r"secrets must be a mapping"):
            App(simple_script, secrets=non_mapping)

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_secrets_available_in_st_secrets(self, simple_script: Path) -> None:
        """Programmatic secrets are available via st.secrets after startup."""
        from streamlit.runtime.secrets import secrets_singleton

        app = App(
            simple_script,
            secrets={
                "api_key": "secret123",
                "database": {"host": "localhost", "port": 5432},
                "auth": {"expose_tokens": ["id", "access"]},
            },
        )

        with TestClient(app) as client:
            response = client.get("/_stcore/health")
            assert response.status_code == 200

            assert secrets_singleton["api_key"] == "secret123"
            assert secrets_singleton["database"]["host"] == "localhost"
            assert secrets_singleton["database"]["port"] == 5432
            assert secrets_singleton["auth"]["expose_tokens"] == ["id", "access"]

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_secrets_promoted_to_environ(self, simple_script: Path) -> None:
        """Top-level str/int/float secrets are promoted to os.environ."""
        import os

        app = App(
            simple_script,
            secrets={"str_key": "value", "int_key": 42, "float_key": 3.14},
        )

        with TestClient(app) as client:
            response = client.get("/_stcore/health")
            assert response.status_code == 200

            # Lowercase keys test that secrets API preserves key casing
            assert os.environ.get("str_key") == "value"  # noqa: SIM112
            assert os.environ.get("int_key") == "42"  # noqa: SIM112
            assert os.environ.get("float_key") == "3.14"  # noqa: SIM112

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_secrets_with_lifespan(self, simple_script: Path) -> None:
        """Secrets work correctly with user-provided lifespan."""
        from streamlit.runtime.secrets import secrets_singleton

        startup_called = False

        @asynccontextmanager
        async def lifespan(app: App) -> AsyncGenerator[dict[str, Any], None]:
            nonlocal startup_called
            startup_called = True
            yield {"loaded": True}

        app = App(
            simple_script,
            secrets={"from_lifespan_test": "works"},
            lifespan=lifespan,
        )

        with TestClient(app) as client:
            response = client.get("/_stcore/health")
            assert response.status_code == 200

            assert startup_called
            assert secrets_singleton["from_lifespan_test"] == "works"

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
        }
    )
    def test_secrets_with_auto_start(self, simple_script: Path) -> None:
        """Secrets work correctly when auto-starting mounted apps."""
        from starlette.applications import Starlette

        from streamlit.runtime.secrets import secrets_singleton

        app = App(simple_script, secrets={"auto_start_secret": "value"})

        # Mount without using lifespan() - triggers auto-start
        wrapper = Starlette()
        wrapper.mount("/streamlit", app)

        with TestClient(wrapper) as client:
            response = client.get("/streamlit/_stcore/health")
            assert response.status_code == 200

            assert secrets_singleton["auto_start_secret"] == "value"


# Module-level helpers for TestCallableEntrypoint
def _module_callable_main() -> None:
    """Zero-argument synchronous entrypoint for callable st.App tests."""
    return


def _module_callable_with_args(label: str, *, suffix: str = "!") -> None:
    """Entrypoint requiring one positional argument."""
    _ = (label, suffix)


async def _module_async_main() -> None:
    """Async coroutine entrypoint (unsupported)."""
    return


async def _module_async_gen_main():
    """Async generator entrypoint (unsupported)."""
    yield 1


def _module_sync_gen_main():
    """Synchronous generator entrypoint (unsupported)."""
    yield 1


class _SyncCallableObject:
    """Callable class instance accepting zero arguments."""

    def __call__(self) -> None:
        return None


class _InheritedCallableObject(_SyncCallableObject):
    """Subclass inheriting __call__ from its base class."""


class _CallableObjectRequiringArg:
    """Callable class instance requiring an argument."""

    def __call__(self, required: int) -> None:
        _ = required


class _AsyncCallableObject:
    """Callable class instance with async __call__."""

    async def __call__(self) -> None:
        return None


class _GeneratorCallableObject:
    """Callable class instance with generator __call__."""

    def __call__(self):
        yield 1


class _MethodHost:
    """Helper class providing a bound method entrypoint."""

    def render(self) -> None:
        return None


class _CallablePathLike:
    """Object implementing both os.PathLike and __call__."""

    def __init__(self, path: str) -> None:
        self._path = path

    def __fspath__(self) -> str:
        return self._path

    def __call__(self) -> None:
        raise AssertionError("PathLike object should take the path branch")


class _BytesPathLike:
    """Object implementing os.PathLike returning bytes (unsupported)."""

    def __fspath__(self) -> bytes:
        return b"main.py"


class TestCallableEntrypoint:
    """Tests for callable entrypoints in st.App."""

    @pytest.fixture(autouse=True)
    def _reset_runtime(self, reset_runtime: None) -> None:
        """Auto-use the reset_runtime fixture for all tests in this class."""

    def test_accepts_valid_callable_shapes(self) -> None:
        """All synchronous zero-arg file-backed callable shapes are accepted."""
        this_file = Path(__file__).resolve()

        def sync_decorator(fn: Any) -> Any:
            @functools.wraps(fn)
            def wrapper() -> None:
                fn()

            return wrapper

        decorated = sync_decorator(_module_callable_main)

        def with_defaults(x: int = 1, *args: Any, **kwargs: Any) -> None:
            _ = (x, args, kwargs)

        callables: list[Any] = [
            _module_callable_main,
            lambda: None,
            _MethodHost().render,
            functools.partial(_module_callable_with_args, "hi"),
            functools.partial(
                functools.partial(_module_callable_with_args, "hi"),
                suffix="?",
            ),
            functools.partial(_SyncCallableObject()),
            _SyncCallableObject(),
            _InheritedCallableObject(),
            decorated,
            with_defaults,
        ]

        for fn in callables:
            app = App(fn)
            assert app.script_path == this_file
            assert app._script_entrypoint is fn

    @pytest.mark.parametrize(
        "bad_input",
        [None, 123, ["main.py"], _BytesPathLike()],
        ids=["none", "int", "list", "bytes_pathlike"],
    )
    def test_rejects_unsupported_script_path_types(self, bad_input: Any) -> None:
        """Non-path, non-callable inputs raise StreamlitInvalidParameterTypeError."""
        with pytest.raises(StreamlitInvalidParameterTypeError) as exc_info:
            App(bad_input)
        assert "script_path" in str(exc_info.value)

    @pytest.mark.parametrize(
        "async_callable",
        [
            _module_async_main,
            _module_async_gen_main,
            functools.partial(_module_async_main),
            _AsyncCallableObject(),
            functools.partial(_AsyncCallableObject()),
        ],
        ids=[
            "async_fn",
            "async_gen_fn",
            "partial_async_fn",
            "async_callable_obj",
            "partial_async_callable_obj",
        ],
    )
    def test_rejects_async_callables(self, async_callable: Any) -> None:
        """Async functions, async generators, and async callable instances are rejected."""
        with pytest.raises(StreamlitAPIException) as exc_info:
            App(async_callable)
        assert exc_info.value.error_id == "app-async-callable-not-supported"

    @pytest.mark.parametrize(
        "generator_callable",
        [
            _module_sync_gen_main,
            functools.partial(_module_sync_gen_main),
            _GeneratorCallableObject(),
            functools.partial(_GeneratorCallableObject()),
        ],
        ids=[
            "sync_gen_fn",
            "partial_sync_gen_fn",
            "gen_callable_obj",
            "partial_gen_callable_obj",
        ],
    )
    def test_rejects_generator_callables(self, generator_callable: Any) -> None:
        """Generator functions and generator callable instances are rejected."""
        with pytest.raises(StreamlitAPIException) as exc_info:
            App(generator_callable)
        assert exc_info.value.error_id == "app-generator-callable-not-supported"

    @pytest.mark.parametrize(
        "arg_callable",
        [
            _module_callable_with_args,
            functools.partial(_module_callable_with_args, suffix="?"),
            _CallableObjectRequiringArg(),
        ],
        ids=[
            "fn_with_required_arg",
            "partial_missing_required_arg",
            "callable_obj_requiring_arg",
        ],
    )
    def test_rejects_callables_requiring_arguments(self, arg_callable: Any) -> None:
        """Callables whose signature cannot bind zero arguments are rejected."""
        with pytest.raises(StreamlitAPIException) as exc_info:
            App(arg_callable)
        assert exc_info.value.error_id == "app-callable-requires-arguments"

    @pytest.mark.skipif(
        sys.version_info < (3, 14),
        reason="PEP 649 deferred annotation evaluation is only in Python 3.14+",
    )
    def test_accepts_callable_with_type_checking_only_annotations(self) -> None:
        """Annotations naming TYPE_CHECKING-only types don't raise NameError (PEP 649)."""

        def base_main(scale: object = None) -> None:
            _ = scale

        entrypoint: Any = create_pep649_function(
            base_main, {"scale": "UndefinedType", "return": "None"}
        )
        with pytest.raises(NameError, match="UndefinedType"):
            inspect.signature(entrypoint)

        app = App(entrypoint)
        assert app._script_entrypoint is entrypoint

    def test_rejects_non_file_backed_callables(self) -> None:
        """Callables defined via exec() or C builtins without a source file are rejected."""
        namespace: dict[str, Any] = {}
        exec("def dynamic_main():\n    pass\n", namespace)

        with pytest.raises(StreamlitAPIException) as exc_info:
            App(namespace["dynamic_main"])
        assert exc_info.value.error_id == "app-callable-missing-source-file"

        with pytest.raises(StreamlitAPIException) as builtin_exc:
            App(dict)  # type: ignore[arg-type]
        assert builtin_exc.value.error_id == "app-callable-missing-source-file"

    def test_resolves_cross_module_callable_and_broken_wrapped_descriptor(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Cross-module callables anchor to their own module, and broken __wrapped__ falls back."""

        external_file = tmp_path / "external_ui_mod.py"
        external_file.write_text(
            "def render_ui(prefix: str = '') -> None:\n    _ = prefix\n"
        )
        monkeypatch.syspath_prepend(str(tmp_path))
        mod = importlib.import_module("external_ui_mod")
        try:
            app = App(mod.render_ui)
            assert app.script_path == external_file.resolve()

            # A decorator using functools.wraps around a functools.partial must
            # resolve to the wrapped function's file, not stdlib functools.py.
            bound_partial = functools.partial(mod.render_ui, "hi")

            @functools.wraps(bound_partial)
            def decorated_partial() -> None:
                bound_partial()

            decorated_partial_app = App(decorated_partial)
            assert decorated_partial_app.script_path == external_file.resolve()
        finally:
            sys.modules.pop("external_ui_mod", None)

        class _BrokenWrappedCallable:
            @property
            def __wrapped__(self) -> Any:
                raise RuntimeError("broken descriptor")

            def __call__(self) -> None:
                return None

        fallback_app = App(_BrokenWrappedCallable())
        assert fallback_app.script_path == Path(__file__).resolve()

    def test_pathlike_takes_precedence_over_callable(self, simple_script: Path) -> None:
        """An object implementing both __fspath__ and __call__ stays on the path branch."""
        dual = _CallablePathLike(str(simple_script))
        app = App(dual)  # type: ignore[arg-type]
        assert app.script_path == Path(str(simple_script))
        assert app._script_entrypoint is None

    def test_create_runtime_forwards_script_entrypoint(self) -> None:
        """_create_runtime populates RuntimeConfig.script_entrypoint."""
        app = App(_module_callable_main)
        runtime_instance = app._create_runtime()
        assert runtime_instance._script_entrypoint is _module_callable_main
        assert runtime_instance._main_script_path == str(Path(__file__).resolve())

    def test_app_run_keeps_callable_source_path_and_anchors_config_to_launcher(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """App.run() pins config._main_script_path to launcher while keeping callable's path."""
        launcher = tmp_path / "launcher.py"
        launcher.write_text("import streamlit as st\n")

        monkeypatch.setattr(config, "_main_script_path", None)
        monkeypatch.setattr(config, "_server_mode", None)
        monkeypatch.setattr(sys, "argv", [str(launcher)])

        app = App(_module_callable_main)
        expected_source = Path(__file__).resolve()
        assert app.script_path == expected_source

        with (
            patch("streamlit.web.bootstrap.load_config_options"),
            patch("streamlit.web.bootstrap._prepare_asgi_app_run_context"),
            patch("streamlit.web.server.starlette.starlette_server.UvicornRunner"),
        ):
            app.run()

        assert config._main_script_path == str(launcher.resolve())
        assert app._resolve_script_path() == expected_source

    @patch_config_options(
        {
            "server.baseUrlPath": "",
            "global.developmentMode": False,
            "server.enableXsrfProtection": False,
            "server.scriptHealthCheckEnabled": True,
        }
    )
    def test_callable_app_serves_health_and_script_health_check(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Callable App runs end-to-end under TestClient and passes script health check."""
        monkeypatch.setattr(config, "_server_mode", None)
        calls: list[str] = []

        def entrypoint() -> None:
            calls.append("ran")

        app = App(entrypoint)
        with TestClient(app) as client:
            assert config._server_mode == "asgi-server"
            health = client.get("/_stcore/health")
            assert health.status_code == 200

            script_health = client.get("/_stcore/script-health-check")
            assert script_health.status_code == 200
            assert script_health.text == "ok"
            assert calls == ["ran"]

    def test_direct_launch_callable_app_reruns_without_reentering_main_guard(
        self, tmp_path: Path
    ) -> None:
        """Direct `python app.py` via App.run() serves initial run and rerun without re-entering __main__."""
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]

        app_file = tmp_path / "direct_callable_app.py"
        app_file.write_text(
            f"""import streamlit as st

_main_guard_runs = 0


def main() -> None:
    st.session_state["runs"] = st.session_state.get("runs", 0) + 1
    st.write(f"runs={{st.session_state['runs']}} guard={{_main_guard_runs}}")


app = st.App(main)

if __name__ == "__main__":
    _main_guard_runs += 1
    app.run(
        config={{
            "global.developmentMode": False,
            "server.address": "127.0.0.1",
            "server.port": {port},
            "server.headless": True,
            "server.enableAgentApi": True,
            "browser.gatherUsageStats": False,
        }}
    )
""",
            encoding="utf-8",
        )

        base_url = f"http://127.0.0.1:{port}"
        with subprocess.Popen(
            [sys.executable, str(app_file)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        ) as proc:
            try:
                deadline = time.monotonic() + 20.0
                while time.monotonic() < deadline:
                    if proc.poll() is not None:
                        _, stderr = proc.communicate()
                        pytest.fail(
                            f"Direct launch exited early with code {proc.returncode}:\n{stderr}"
                        )
                    try:
                        with urllib.request.urlopen(
                            f"{base_url}/_stcore/health", timeout=1.0
                        ) as resp:
                            if resp.status == HTTPStatus.OK:
                                break
                    except (urllib.error.URLError, TimeoutError, OSError):
                        time.sleep(0.1)
                else:
                    pytest.fail("Timed out waiting for direct-launched callable app")

                def _interact(payload: dict[str, Any]) -> dict[str, Any]:
                    req = urllib.request.Request(
                        f"{base_url}/_stcore/agent/interact",
                        data=json.dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    with urllib.request.urlopen(req, timeout=10.0) as resp:
                        assert resp.status == HTTPStatus.OK
                        return json.loads(resp.read().decode("utf-8"))

                first = _interact({})
                assert first["status"] == "ready"
                assert "runs=1 guard=1" in json.dumps(first)

                second = _interact({"session_id": first["session_id"]})
                assert second["status"] == "ready"
                assert "runs=2 guard=1" in json.dumps(second)
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.communicate(timeout=5.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.communicate(timeout=5.0)
