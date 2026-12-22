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

"""Unit tests for prepared connection queries."""

from __future__ import annotations

import threading
from datetime import timedelta
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

import streamlit as st
from streamlit.connections import (
    PreparedQuery,
    SnowflakeCallersRightsConnection,
    SnowflakeConnection,
)
from streamlit.errors import StreamlitAPIException
from streamlit.runtime import Runtime
from streamlit.runtime.caching import cache_prefetch
from streamlit.runtime.caching.cache_resource_api import _resource_caches
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    MemoryCacheStorageManager,
)
from streamlit.runtime.connection_factory import _DeferredConnection
from streamlit.runtime.scriptrunner import add_script_run_ctx, get_script_run_ctx
from streamlit.testing.v1.util import patch_config_options
from tests.testutil import create_mock_script_run_ctx

if TYPE_CHECKING:
    from collections.abc import Iterator

_WAIT = 5.0


@pytest.fixture(autouse=True)
def _prefetch_runtime() -> Iterator[None]:
    add_script_run_ctx(threading.current_thread(), create_mock_script_run_ctx())
    mock_runtime = MagicMock(spec=Runtime)
    mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
    Runtime._instance = mock_runtime
    with patch_config_options({"runner.cachePrefetchMaxWorkers": 1}):
        cache_prefetch.reset()
        yield
        cache_prefetch.reset()
    st.cache_data.clear()
    _resource_caches.clear_all()
    Runtime._instance = None


def _wait_for_prefetches() -> None:
    ctx = get_script_run_ctx()
    assert ctx is not None
    assert cache_prefetch.get_prefetch_manager().wait_for_session(ctx.session_id, _WAIT)


def _connection(cls: type[SnowflakeConnection] = SnowflakeConnection) -> MagicMock:
    """Return a connection whose cursor records where each query runs."""
    conn = cls("snowflake")
    cursor = conn._instance.cursor.return_value
    cursor.fetch_pandas_all.side_effect = lambda: threading.current_thread().name
    return conn


@pytest.fixture(autouse=True)
def _mock_connect() -> Iterator[None]:
    with (
        patch.object(
            SnowflakeConnection, "_connect", side_effect=lambda **_: MagicMock()
        ),
        patch.object(
            SnowflakeCallersRightsConnection,
            "_connect",
            side_effect=lambda **_: MagicMock(),
        ),
    ):
        yield


def test_prepare_does_not_connect_or_run() -> None:
    conn = _connection()

    usage = conn.prepare("SELECT ?", ttl="1h")

    assert isinstance(usage, PreparedQuery)
    conn._instance.cursor.assert_not_called()


def test_params_in_prepare_raise() -> None:
    with pytest.raises(StreamlitAPIException) as exc_info:
        _connection().prepare("SELECT ?", params=[1])

    assert exc_info.value.error_id == "prepared-query-params-in-prepare"


def test_query_shares_the_entry_of_conn_query_across_ttl_spellings() -> None:
    conn = _connection()
    usage = conn.prepare("SELECT ?", ttl="1h")

    first = usage.query(params=[1])
    assert conn.query("SELECT ?", params=[1], ttl=3600) == first
    assert conn.query("SELECT ?", params=[1], ttl=timedelta(hours=1)) == first
    assert usage.query(params=[2]) == first  # Computed, on the same thread.

    assert conn._instance.cursor.call_count == 2


def test_prefetch_fills_the_entry_that_query_and_conn_query_read() -> None:
    conn = _connection()
    usage = conn.prepare("SELECT ?", ttl=60)

    usage.prefetch(params=[1])
    _wait_for_prefetches()

    assert usage.query(params=[1]).startswith("CachePrefetch")
    assert conn.query("SELECT ?", params=[1], ttl=60.0).startswith("CachePrefetch")
    conn._instance.cursor.assert_called_once()


def test_callers_rights_prefetch_checks_the_owner_on_the_script_thread() -> None:
    conn = _connection(SnowflakeCallersRightsConnection)
    usage = conn.prepare("SELECT 1")
    ctx = get_script_run_ctx()
    assert ctx is not None
    ctx.session_id = "other_session_id"

    with (
        patch.object(cache_prefetch.get_prefetch_manager(), "request") as request,
        pytest.raises(StreamlitAPIException) as exc_info,
    ):
        usage.prefetch()

    assert exc_info.value.error_id == "snowflake-callers-rights-shared-across-sessions"
    request.assert_not_called()


def test_deferred_connection_resolves_once_per_call_and_follows_replacement() -> None:
    handle = _DeferredConnection("snowflake", SnowflakeConnection, None, None, {})
    usage = handle.prepare("SELECT 1")
    first = handle._resolve()
    first_cursor = first._instance.cursor
    first_cursor.return_value.fetch_pandas_all.return_value = "first"

    with patch.object(handle, "_resolve", wraps=handle._resolve) as resolve:
        assert usage.query() == "first"
    assert resolve.call_count == 1

    # Replacing the connection, as its ttl expiring would.
    _resource_caches.clear_all()
    second = handle._resolve()
    assert second is not first
    second._instance.cursor.return_value.fetch_pandas_all.return_value = "second"

    # A new connection has a new instance ID, so its cache key is new too.
    assert usage.query() == "second"
    first_cursor.assert_called_once()
