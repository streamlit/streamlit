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

"""Tests for the public ``st.data`` decorator."""

from __future__ import annotations

from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

import streamlit as st
from streamlit import env_util
from streamlit.errors import StreamlitAPIException
from streamlit.runtime import Runtime
from streamlit.runtime import freshness as freshness_runtime
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    MemoryCacheStorageManager,
)
from tests.testutil import script_run_ctx_and_cleared_cache

if TYPE_CHECKING:
    from collections.abc import Iterator


@pytest.fixture(autouse=True)
def cache_runtime(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Provide a session context and in-memory cache storage."""
    mock_runtime = MagicMock(spec=Runtime)
    mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
    monkeypatch.setattr(Runtime, "_instance", mock_runtime)
    with script_run_ctx_and_cleared_cache():
        yield


@pytest.fixture
def freshness_manager(
    monkeypatch: pytest.MonkeyPatch,
) -> freshness_runtime._FreshnessManager:
    """Provide an isolated manager that uses read-time polling."""
    isolated = freshness_runtime._FreshnessManager()
    monkeypatch.setattr(freshness_runtime, "_manager", isolated)
    monkeypatch.setattr(env_util, "IS_EMSCRIPTEN", True)
    return isolated


@patch("streamlit.runtime.freshness.configure_cached_function")
def test_existing_cache_data_wrapper_is_configured(
    configure_cached_function: MagicMock,
) -> None:
    """The data declaration configures and preserves an inner data cache."""

    def lookup() -> int:
        return 1

    @st.data(freshness=lookup, poll=2, reruns=["chart"])
    @st.cache_data(show_spinner=False)
    def load() -> str:
        return "data"

    configure_cached_function.assert_called_once_with(
        load,
        signal=lookup,
        poll=2,
        fragment_keys=["chart"],
    )
    assert load() == "data"


@patch("streamlit.runtime.freshness.configure_cached_function")
@patch("streamlit.runtime.freshness.create_snowflake_object_signal")
def test_snowflake_names_use_default_signal_and_poll(
    create_snowflake_object_signal: MagicMock,
    configure_cached_function: MagicMock,
) -> None:
    """Snowflake names use the default connection and one-minute poll."""
    signal = MagicMock()
    create_snowflake_object_signal.return_value = signal

    @st.data(freshness=["db.schema.first", "db.schema.second"])
    @st.cache_data
    def load() -> str:
        return "data"

    create_snowflake_object_signal.assert_called_once_with(
        ["db.schema.first", "db.schema.second"]
    )
    configure_cached_function.assert_called_once_with(
        load,
        signal=signal,
        poll="1m",
        fragment_keys=None,
    )


def test_bare_data_decorator_adds_session_cache() -> None:
    """A data node without an inner cache keeps one result per session."""
    calls = 0

    @st.data
    def load(value: int) -> tuple[int, int]:
        nonlocal calls
        calls += 1
        return value, calls

    assert load._info.scope == "session"
    assert load(1) == (1, 1)
    assert load(1) == (1, 1)
    assert load(2) == (2, 2)


def test_existing_cache_scope_is_preserved_without_freshness() -> None:
    """An existing cache remains the storage for a data node."""

    @st.cache_data(scope="global")
    def cached() -> str:
        return "data"

    decorated = st.data(cached)

    assert decorated is cached
    assert decorated._info.scope == "global"


def test_data_inside_cache_data_raises() -> None:
    """The reversed decorator order fails at definition time."""
    with pytest.raises(
        StreamlitAPIException, match=r"`st.data` must be outside `st.cache_data`"
    ):

        @st.cache_data
        @st.data
        def load() -> str:
            return "data"


def test_data_rejects_cache_resource() -> None:
    """A data node can't use a resource cache as its store."""
    with pytest.raises(
        StreamlitAPIException, match=r"can wrap `st.cache_data`, but not"
    ):

        @st.data
        @st.cache_resource
        def load() -> str:
            return "data"


def test_cache_resource_rejects_data() -> None:
    """A resource cache can't wrap a data node."""
    with pytest.raises(
        StreamlitAPIException, match=r"`st.cache_resource` cannot wrap `st.data`"
    ):

        @st.cache_resource
        @st.data
        def load() -> str:
            return "data"


def test_poll_without_freshness_raises() -> None:
    """An explicit poll interval is meaningless without a signal."""
    with pytest.raises(
        StreamlitAPIException,
        match="`poll` can only be used together with `freshness`",
    ):

        @st.data(poll="2m")
        def load() -> str:
            return "data"


def test_reruns_without_freshness_raises() -> None:
    """Fragment targets require a signal that can trigger them."""
    with pytest.raises(
        StreamlitAPIException,
        match="`reruns` can only be used together with `freshness`",
    ):

        @st.data(reruns=["chart"])
        def load() -> str:
            return "data"


@pytest.mark.parametrize("reruns", [[], [""], ["chart", 1], ("chart",)])
def test_invalid_reruns_raises(reruns: object) -> None:
    """Fragment targets must be a nonempty list of nonempty keys."""
    with pytest.raises(StreamlitAPIException, match="`reruns` must be"):

        @st.data(
            freshness=lambda: 1,
            reruns=reruns,  # type: ignore[arg-type]
        )
        def load() -> str:
            return "data"


def test_invalid_freshness_raises() -> None:
    """Unsupported signal values fail at decoration time."""
    with pytest.raises(
        StreamlitAPIException,
        match="`freshness` must be a Snowflake object name",
    ):

        @st.data(freshness=42)  # type: ignore[arg-type]
        def load() -> str:
            return "data"


def test_lookup_with_arguments_raises() -> None:
    """A lookup that can never be polled fails at decoration time."""

    def lookup(version: int) -> int:
        return version

    with pytest.raises(
        StreamlitAPIException, match="freshness lookup must take no arguments"
    ):

        @st.data(freshness=lookup)
        @st.cache_data
        def load() -> str:
            return "data"


def test_nested_cache_requires_its_own_data_declaration(
    freshness_manager: freshness_runtime._FreshnessManager,
) -> None:
    """Only an outer cache with its own signal follows nested data changes."""
    version = ["first"]

    def current_version() -> str:
        return version[0]

    @st.data(freshness=current_version)
    @st.cache_data(show_spinner=False)
    def inner() -> str:
        return version[0]

    @st.cache_data(show_spinner=False)
    def stale_outer() -> str:
        return inner()

    @st.data(freshness=current_version)
    @st.cache_data(show_spinner=False)
    def fresh_outer() -> str:
        return inner()

    assert stale_outer() == "first"
    assert fresh_outer() == "first"

    version[0] = "second"
    signal_state = next(iter(freshness_manager._signals.values()))
    freshness_manager._check_signal(signal_state)

    assert stale_outer() == "first"
    assert fresh_outer() == "second"
