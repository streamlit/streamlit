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

"""Tests for the cache metrics and per-run cache totals recorded by cached calls."""

from __future__ import annotations

import asyncio
import contextvars
import pickle
import threading
import time
import timeit
from concurrent.futures import ThreadPoolExecutor
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, patch

import pytest

import streamlit as st
from streamlit.connections import BaseConnection
from streamlit.runtime import Runtime, metrics_util
from streamlit.runtime.caching import (
    cache_background_refresh,
    cache_call_timer,
    cache_metrics,
)
from streamlit.runtime.caching.cache_metrics import (
    CACHE_COMPUTE_DURATION_FAMILY,
    CACHE_LOOKUPS_FAMILY,
    CACHE_WAIT_DURATION_FAMILY,
    CacheMetrics,
)
from streamlit.runtime.caching.cache_utils import _make_value_key
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    MemoryCacheStorageManager,
)
from streamlit.runtime.parallel_coordinator import ParallelFragmentCoordinator
from streamlit.runtime.scriptrunner import add_script_run_ctx
from streamlit.runtime.scriptrunner_utils.cache_run_stats import RunCacheTotals
from streamlit.runtime.scriptrunner_utils.exceptions import (
    RerunException,
    StopException,
)
from streamlit.runtime.scriptrunner_utils.script_requests import RerunData
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    get_script_run_ctx,
)
from streamlit.runtime.scriptrunner_utils.script_run_context_attr import (
    SCRIPT_RUN_CONTEXT_ATTR_NAME,
)
from tests.testutil import create_mock_script_run_ctx

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator

    from streamlit.runtime.scriptrunner import ScriptRunContext
    from streamlit.runtime.scriptrunner_utils.cache_run_stats import CacheTotals
    from streamlit.runtime.scriptrunner_utils.run_stats import RunStats

CACHE_DECORATORS: list[tuple[str, Any]] = [
    ("cache_data", st.cache_data),
    ("cache_resource", st.cache_resource),
]


class FakeClock:
    """A perf_counter replacement that only moves when advanced."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture
def ctx(monkeypatch: pytest.MonkeyPatch) -> Iterator[ScriptRunContext]:
    """Attach a script run context that gathers usage stats, with empty caches."""
    run_ctx = create_mock_script_run_ctx()
    run_ctx.gather_usage_stats = True
    # monkeypatch restores the thread's previous context, or detaches this one.
    monkeypatch.setattr(
        threading.current_thread(), SCRIPT_RUN_CONTEXT_ATTR_NAME, run_ctx, raising=False
    )
    mock_runtime = MagicMock(spec=Runtime)
    mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
    monkeypatch.setattr(Runtime, "_instance", mock_runtime)
    monkeypatch.setattr(cache_metrics, "_cache_metrics", CacheMetrics())
    st.cache_data.clear()
    st.cache_resource.clear()
    yield run_ctx
    st.cache_data.clear()
    st.cache_resource.clear()
    cache_background_refresh.reset()


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> FakeClock:
    """Drive both cache timing and command timing from one fake clock."""
    fake = FakeClock()
    monkeypatch.setattr(time, "perf_counter", fake)
    monkeypatch.setattr(timeit, "default_timer", fake)
    return fake


def _run_cache_totals(run_stats: RunStats) -> RunCacheTotals:
    return RunCacheTotals.combine(
        (stats.cache for stats in run_stats.all_thread_stats()), time.perf_counter()
    )


def _cache_totals_for(ctx: ScriptRunContext, cache_name: str) -> CacheTotals:
    totals = _run_cache_totals(ctx.shared.stats)
    return totals.cache_data if cache_name == "cache_data" else totals.cache_resource


def _cache_time(totals: CacheTotals) -> float:
    return totals.compute_time + totals.wait_time + totals.overhead_time


def _server_counts(func: Any) -> tuple[int, int, int, int]:
    """Return ``func``'s hits, misses, computes and waits from its cache metrics."""
    stats = func._metrics.get_stats(None)
    lookups = {
        stat.labels["result"]: stat.value for stat in stats[CACHE_LOOKUPS_FAMILY]
    }
    computes = sum(
        stat.observation_count for stat in stats[CACHE_COMPUTE_DURATION_FAMILY]
    )
    (waits,) = stats[CACHE_WAIT_DURATION_FAMILY]
    return lookups["hit"], lookups["miss"], computes, waits.observation_count


def _command_names(ctx: ScriptRunContext) -> list[str]:
    return [command.name for command in ctx.shared.tracked_commands]


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_several_misses_keep_the_longest_compute_time(
    ctx: ScriptRunContext, clock: FakeClock, name: str, decorator: Callable[..., Any]
) -> None:
    """Several misses sum their compute time and keep the longest one."""

    @decorator(show_spinner=False)
    def load(x: int) -> int:
        clock.advance({1: 0.25, 2: 1.5, 3: 0.5}[x])
        return x

    assert [load(x) for x in (1, 2, 3)] == [1, 2, 3]
    assert load(2) == 2

    totals = _cache_totals_for(ctx, name)
    assert (totals.misses, totals.hits) == (3, 1)
    assert totals.compute_time == pytest.approx(2.25)
    assert totals.longest_compute_time == pytest.approx(1.5)


def test_longest_compute_time_is_the_max_across_threads(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """Misses on another thread and in a parallel fragment add their compute
    time, and the longest is the max.
    """

    @st.cache_data(show_spinner=False)
    def load(x: int) -> int:
        clock.advance(0.5 if x == 0 else 1.25)
        return x

    assert load(0) == 0

    def worker() -> None:
        assert load(1) == 1

    thread = add_script_run_ctx(threading.Thread(target=worker), ctx)
    thread.start()
    thread.join(5)

    with ctx.shared.parallel_fragments.recording_run("fragment_id") as run:

        @st.cache_data(show_spinner=False)
        def fragment_load() -> int:
            clock.advance(2.0)
            return 1

        assert fragment_load() == 1

    totals = _cache_totals_for(ctx, "cache_data")
    assert totals.compute_time == pytest.approx(3.75)
    assert totals.longest_compute_time == pytest.approx(2.0)
    assert run.stats.cache.cache_data.longest_compute_time == pytest.approx(2.0)
    assert run.stats.cache.cache_data.compute_time == pytest.approx(2.0)


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_miss_then_hit(
    ctx: ScriptRunContext, clock: FakeClock, name: str, decorator: Callable[..., Any]
) -> None:
    """A miss records its compute time, and a hit records only overhead."""

    @decorator(show_spinner=False)
    def load(x: int) -> int:
        clock.advance(2.0)
        return x

    assert load(1) == 1
    assert load(1) == 1

    totals = _cache_totals_for(ctx, name)
    assert (totals.calls, totals.hits, totals.misses, totals.stale_hits) == (
        2,
        1,
        1,
        0,
    )
    # The first call had never been cached. The hit adds no miss reason.
    assert (totals.misses, totals.expired_misses, totals.evicted_misses) == (
        1,
        0,
        0,
    )
    assert totals.compute_time == pytest.approx(2.0)
    assert totals.longest_compute_time == pytest.approx(2.0)
    assert totals.wait_time == pytest.approx(0.0)
    assert totals.overhead_time == pytest.approx(0.0)
    other = _cache_totals_for(
        ctx, "cache_resource" if name == "cache_data" else "cache_data"
    )
    assert other.calls == 0


def test_hit_overhead_includes_replay(ctx: ScriptRunContext, clock: FakeClock) -> None:
    """Time spent replaying cached elements on a hit counts as overhead."""

    @st.cache_data(show_spinner=False)
    def load() -> int:
        st.text("cached output")
        return 1

    load()
    with patch(
        "streamlit.runtime.caching.cache_utils.replay_cached_messages",
        side_effect=lambda *_args: clock.advance(0.25),
    ):
        load()

    assert _cache_totals_for(ctx, "cache_data").overhead_time == pytest.approx(0.25)


@patch(
    "streamlit.runtime.caching.cache_background_refresh.get_background_refresh_manager"
)
@patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER")
@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_stale_value_counts_as_stale_hit(
    timer_patch: MagicMock,
    refresh_manager_patch: MagicMock,
    ctx: ScriptRunContext,
    name: str,
    decorator: Callable[..., Any],
) -> None:
    """A stale value served in background mode is a hit and a stale hit."""
    # Declining the refresh keeps it off this thread, as it is in production.
    refresh_manager_patch.return_value.submit.return_value = False
    timer_patch.return_value = 0

    @decorator(ttl=10, refresh_mode="background", show_spinner=False)
    def load() -> int:
        return 1

    load()
    timer_patch.return_value = 15
    load()

    refresh_manager_patch.return_value.submit.assert_called_once()
    totals = _cache_totals_for(ctx, name)
    assert (totals.calls, totals.hits, totals.misses, totals.stale_hits) == (
        2,
        1,
        1,
        1,
    )


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_waiter_on_compute_lock_counts_as_hit(
    ctx: ScriptRunContext, name: str, decorator: Callable[..., Any]
) -> None:
    """A caller that waits on the compute lock and then reads the value is a hit
    whose wait goes into wait_time.
    """
    computing = threading.Event()
    release = threading.Event()

    @decorator(show_spinner=False)
    def load() -> int:
        computing.set()
        release.wait(5)
        return 1

    # Another session computes the value on its own thread.
    other_ctx = create_mock_script_run_ctx()
    other_ctx.gather_usage_stats = True
    owner = add_script_run_ctx(threading.Thread(target=load), other_ctx)
    owner.start()
    assert computing.wait(5)
    threading.Timer(0.1, release.set).start()

    assert load() == 1
    owner.join(5)

    totals = _cache_totals_for(ctx, name)
    assert (totals.calls, totals.hits, totals.misses) == (1, 1, 0)
    assert totals.wait_time >= 0.05
    assert totals.compute_time == 0
    # The waiting time is not overhead.
    assert totals.overhead_time < totals.wait_time
    other_totals = _cache_totals_for(other_ctx, name)
    assert (other_totals.calls, other_totals.hits, other_totals.misses) == (1, 0, 1)
    # Taking a compute lock no one else holds is not waiting.
    assert other_totals.wait_time == 0
    # The server's metrics count both sessions' calls the same way.
    assert _server_counts(load) == (1, 1, 1, 1)


def test_async_waiter_counts_as_hit_and_counts_shared_time_once(
    ctx: ScriptRunContext,
) -> None:
    """Concurrent same-key async callers on one event loop split into one miss and
    one waiting hit, and the run's cache time, which counts the time they shared
    once, never exceeds the time they ran.
    """

    @st.cache_data(show_spinner=False)
    async def load() -> int:
        await asyncio.sleep(0.1)
        return 1

    async def main() -> list[int]:
        return await asyncio.gather(load(), load())

    start = time.perf_counter()
    assert asyncio.run(main()) == [1, 1]
    elapsed = time.perf_counter() - start

    run_totals = _run_cache_totals(ctx.shared.stats)
    totals = run_totals.cache_data
    assert (totals.calls, totals.hits, totals.misses) == (2, 1, 1)
    assert totals.wait_time > 0
    assert totals.compute_time > 0
    # Compute (0.1s) plus the waiter's wait (0.1s) is about twice the elapsed
    # time, and the run's cache time leaves out the excess.
    assert run_totals.time < _cache_time(totals)
    assert run_totals.time <= elapsed
    assert _server_counts(load) == (1, 1, 1, 1)


def test_serial_call_after_overlapping_async_calls_adds_no_overlap(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """Only the overlapping async calls report overlap; all calls keep their
    recorded times.
    """

    @st.cache_data(show_spinner=False)
    async def load(x: int) -> int:
        await asyncio.sleep(0)
        clock.advance(1.0)
        return x

    @st.cache_resource(show_spinner=False)
    def load_resource() -> int:
        clock.advance(2.0)
        return 1

    async def main() -> list[int]:
        return await asyncio.gather(load(1), load(2))

    # Both calls start at once, finish 1s and 2s later, and record 3s in 2s.
    assert asyncio.run(main()) == [1, 2]
    assert load_resource() == 1

    run_totals = _run_cache_totals(ctx.shared.stats)
    data = run_totals.cache_data
    assert (data.calls, data.misses) == (2, 2)
    assert data.compute_time == pytest.approx(3.0)
    assert run_totals.cache_resource.compute_time == pytest.approx(2.0)
    assert run_totals.async_overlap_time == pytest.approx(1.0)


def test_call_started_while_another_async_call_waits_is_recorded(
    ctx: ScriptRunContext,
) -> None:
    """A waiting async call yields the event loop, so a call another task starts
    meanwhile isn't nested inside it and is recorded.
    """

    @st.cache_data(show_spinner=False)
    async def load() -> int:
        await asyncio.sleep(0.01)
        return 1

    @st.cache_resource(show_spinner=False)
    async def other() -> int:
        return 2

    async def main() -> list[int]:
        # The first load computes, the second waits for it, and other starts
        # during that wait.
        return await asyncio.gather(load(), load(), other())

    assert asyncio.run(main()) == [1, 1, 2]

    data = _cache_totals_for(ctx, "cache_data")
    assert (data.calls, data.misses) == (2, 1)
    assert data.wait_time > 0
    assert _cache_totals_for(ctx, "cache_resource").calls == 1


@pytest.mark.parametrize(("cache_name", "cache_decorator"), CACHE_DECORATORS)
def test_async_cache_code_never_yields_the_event_loop(
    ctx: ScriptRunContext, cache_name: str, cache_decorator: Any
) -> None:
    """A call that starts while another call on the thread runs cache code is
    treated as nested, which is only right if cache code never awaits. Another
    task checks, at every point where the event loop runs it, that no open call
    is in cache code.
    """
    stats = ctx.shared.stats.current_thread_stats().cache
    seen: list[tuple[bool, bool]] = []

    @cache_decorator(show_spinner=False)
    async def load(x: int) -> int:
        await asyncio.sleep(0)
        if x < 0:
            raise ValueError("boom")
        return x

    async def observe(done: asyncio.Event) -> None:
        while not done.is_set():
            seen.append((stats.is_in_call, stats.is_in_cache_code))
            await asyncio.sleep(0)

    async def main() -> list[Any]:
        done = asyncio.Event()
        observer = asyncio.create_task(observe(done))
        # A miss and a caller waiting for it, a hit, and a miss that raises.
        results: list[Any] = await asyncio.gather(load(1), load(1))
        results.append(await load(1))
        results.append(
            (await asyncio.gather(load(-1), return_exceptions=True))[0].args[0]
        )
        done.set()
        await observer
        return results

    assert asyncio.run(main()) == [1, 1, 1, "boom"]
    totals = _cache_totals_for(ctx, cache_name)
    assert (totals.calls, totals.hits, totals.misses) == (4, 2, 2)
    assert totals.wait_time > 0
    # The observer ran while calls were open, but never during cache code.
    assert any(in_call for in_call, _ in seen)
    assert not any(in_cache_code for _, in_cache_code in seen)


def test_async_waiter_that_retries_after_owner_fails_is_a_miss(
    ctx: ScriptRunContext,
) -> None:
    """A waiter whose owner raised computes the value itself: a miss that also
    records its wait.
    """
    attempts = 0

    @st.cache_data(show_spinner=False)
    async def load() -> int:
        nonlocal attempts
        attempts += 1
        await asyncio.sleep(0.05)
        if attempts == 1:
            raise ValueError("boom")
        return 1

    async def main() -> list[Any]:
        return await asyncio.gather(load(), load(), return_exceptions=True)

    first, second = asyncio.run(main())
    assert isinstance(first, ValueError)
    assert second == 1

    totals = _cache_totals_for(ctx, "cache_data")
    assert (totals.calls, totals.hits, totals.misses) == (2, 0, 2)
    assert totals.wait_time > 0
    assert _server_counts(load) == (0, 2, 2, 1)


def test_stop_while_waiting_counts_call_and_wait_only(
    ctx: ScriptRunContext,
) -> None:
    """A run stopped while waiting on another caller's compute records the call
    and its wait, but neither a hit nor a miss.
    """
    computing = threading.Event()
    release = threading.Event()

    @st.cache_data(show_spinner=False)
    def load() -> int:
        computing.set()
        release.wait(5)
        return 1

    other_ctx = create_mock_script_run_ctx()
    owner = add_script_run_ctx(threading.Thread(target=load), other_ctx)
    owner.start()
    assert computing.wait(5)

    with (
        patch(
            "streamlit.runtime.caching.cache_utils.get_run_yield_check",
            return_value=MagicMock(side_effect=StopException),
        ),
        pytest.raises(StopException),
    ):
        load()
    release.set()
    owner.join(5)

    totals = _cache_totals_for(ctx, "cache_data")
    assert (totals.calls, totals.hits, totals.misses) == (1, 0, 0)
    assert totals.wait_time > 0
    # Only the owner's computation is a lookup, but the stopped wait still counts.
    assert _server_counts(load) == (0, 1, 1, 1)


def test_cached_call_inside_listed_command_is_not_recorded(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """A cached call inside a tracked command is already in that command's time."""

    @st.cache_resource(show_spinner=False)
    def get_client() -> str:
        clock.advance(1.0)
        return "client"

    @metrics_util.gather_metrics("make_client")
    def make_client() -> str:
        return get_client()

    make_client()
    make_client()

    assert _cache_totals_for(ctx, "cache_resource").calls == 0
    assert "external:tests:make_client" in _command_names(ctx)


def test_cached_call_inside_command_past_the_limit_is_recorded(
    ctx: ScriptRunContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A command past the per-command limit isn't listed, so the cached call
    inside it is recorded.
    """
    monkeypatch.setattr(metrics_util, "_MAX_TRACKED_PER_COMMAND", 1)

    @st.cache_resource(show_spinner=False)
    def get_client() -> str:
        clock.advance(1.0)
        return "client"

    @metrics_util.gather_metrics("make_client")
    def make_client() -> str:
        return get_client()

    make_client()
    make_client()

    assert _command_names(ctx).count("external:tests:make_client") == 1
    totals = _cache_totals_for(ctx, "cache_resource")
    assert totals.calls == 1
    assert totals.hits == 1
    assert totals.misses == 0


class _FakeConnection(BaseConnection[str]):
    def _connect(self, **kwargs: Any) -> str:
        return "raw connection"


def test_st_connection_cache_resource_is_not_recorded(ctx: ScriptRunContext) -> None:
    """The st.cache_resource call inside st.connection is part of its command time."""
    st.connection("my_connection", type=_FakeConnection)
    st.connection("my_connection", type=_FakeConnection)

    assert _cache_totals_for(ctx, "cache_resource").calls == 0
    assert "connection" in _command_names(ctx)


def test_listed_commands_inside_cached_function_are_not_compute_time(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """Tracked command time inside a cached function is not compute time, and is
    not taken out of the overhead a second time.
    """

    @metrics_util.gather_metrics("slow_command")
    def slow_command() -> None:
        clock.advance(3.0)

    @st.cache_data(show_spinner=False)
    def load() -> int:
        clock.advance(0.5)
        slow_command()
        return 1

    def slow_value_key(*args: Any, **kwargs: Any) -> str:
        clock.advance(0.25)
        return _make_value_key(*args, **kwargs)

    with patch(
        "streamlit.runtime.caching.cache_utils._make_value_key",
        side_effect=slow_value_key,
    ):
        load()

    totals = _cache_totals_for(ctx, "cache_data")
    assert totals.compute_time == pytest.approx(0.5)
    assert totals.longest_compute_time == pytest.approx(0.5)
    assert totals.overhead_time == pytest.approx(0.25)
    command = next(
        command
        for command in ctx.shared.tracked_commands
        if command.name == "external:tests:slow_command"
    )
    assert command.time == 3_000_000


def test_listed_command_that_reruns_inside_cached_function_is_not_compute_time(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """A listed command that requests a rerun, like st.rerun, still leaves its time
    out of the failed call's compute time.
    """

    @metrics_util.gather_metrics("rerunning_command")
    def rerunning_command() -> None:
        clock.advance(2.0)
        raise RerunException(RerunData())

    @st.cache_data(show_spinner=False)
    def load() -> int:
        clock.advance(0.5)
        rerunning_command()
        return 1

    with pytest.raises(RerunException):
        load()

    totals = _cache_totals_for(ctx, "cache_data")
    assert (totals.calls, totals.misses) == (1, 1)
    assert totals.compute_time == pytest.approx(0.5)


def test_cache_write_command_time_is_excluded_from_overhead(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """The cache write is a tracked command, so its time is not overhead."""

    @st.cache_data(show_spinner=False)
    def load() -> int:
        return 1

    real_dumps = pickle.dumps

    def slow_dumps(value: Any) -> bytes:
        clock.advance(0.75)
        return real_dumps(value)

    with patch(
        "streamlit.runtime.caching.cache_data_api.pickle.dumps", side_effect=slow_dumps
    ):
        load()

    totals = _cache_totals_for(ctx, "cache_data")
    assert totals.overhead_time == pytest.approx(0.0)
    write = next(
        command
        for command in ctx.shared.tracked_commands
        if command.name == "_cache_data_object"
    )
    assert write.time == 750_000


def test_commands_past_the_limit_stay_in_compute_time(
    ctx: ScriptRunContext, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A command past the per-command limit isn't listed, so the cached call
    keeps its time in compute time.
    """
    monkeypatch.setattr(metrics_util, "_MAX_TRACKED_PER_COMMAND", 1)

    @metrics_util.gather_metrics("repeated_command")
    def repeated_command() -> None:
        clock.advance(1.0)

    @st.cache_data(show_spinner=False)
    def load() -> int:
        repeated_command()
        repeated_command()
        return 1

    load()

    assert _command_names(ctx).count("external:tests:repeated_command") == 1
    assert _cache_totals_for(ctx, "cache_data").compute_time == pytest.approx(1.0)


def test_nested_cached_calls_count_only_the_outermost(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """Inner cached calls are part of the outer call's compute time."""

    @st.cache_resource(show_spinner=False)
    def inner() -> int:
        clock.advance(1.0)
        return 1

    @st.cache_data(show_spinner=False)
    def outer() -> int:
        clock.advance(0.5)
        return inner() + inner()

    assert outer() == 2

    data = _cache_totals_for(ctx, "cache_data")
    assert (data.calls, data.misses) == (1, 1)
    assert data.compute_time == pytest.approx(1.5)
    assert data.longest_compute_time == pytest.approx(1.5)
    assert _cache_totals_for(ctx, "cache_resource").calls == 0
    # Per function, the server's metrics still count the inner calls.
    assert _server_counts(inner) == (1, 1, 1, 0)
    assert _server_counts(outer) == (0, 1, 1, 0)


def _start_attached_by_parent(target: Callable[[], object]) -> None:
    thread = add_script_run_ctx(threading.Thread(target=target))
    thread.start()
    thread.join(5)


def _start_attaching_itself(target: Callable[[], object]) -> None:
    ctx = get_script_run_ctx()

    def work() -> None:
        add_script_run_ctx(ctx=ctx)
        target()

    with ThreadPoolExecutor(1) as executor:
        executor.submit(work).result(5)


@pytest.mark.parametrize(
    "start_thread",
    [_start_attached_by_parent, _start_attaching_itself],
    ids=["attached by the cached function", "attaching itself"],
)
def test_threads_attached_inside_a_cached_function_record_their_own_calls(
    ctx: ScriptRunContext, clock: FakeClock, start_thread: Callable
) -> None:
    """Threads that a cached function attaches with add_script_run_ctx work as
    usual, and record their cached calls and listed commands as their own, so
    the outer call's compute time also contains them.
    """

    @metrics_util.gather_metrics("worker_command")
    def worker_command() -> None:
        clock.advance(3.0)

    @st.cache_resource(show_spinner=False)
    def inner() -> int:
        clock.advance(1.0)
        return 1

    def worker() -> None:
        inner()
        worker_command()

    @st.cache_data(show_spinner=False)
    def outer() -> int:
        clock.advance(0.5)
        start_thread(worker)
        return 1

    assert outer() == 1

    assert _command_names(ctx).count("external:tests:worker_command") == 1
    data = _cache_totals_for(ctx, "cache_data")
    assert (data.calls, data.misses) == (1, 1)
    assert data.compute_time == pytest.approx(4.5)
    resource = _cache_totals_for(ctx, "cache_resource")
    assert (resource.calls, resource.misses) == (1, 1)
    assert resource.compute_time == pytest.approx(1.0)
    assert _server_counts(inner) == (0, 1, 1, 0)


def test_threads_attached_inside_an_async_cached_function_record_their_own_calls(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """An async cached function can attach threads too, and their cached calls
    are recorded as their own.
    """

    @st.cache_resource(show_spinner=False)
    def inner() -> int:
        clock.advance(1.0)
        return 1

    @st.cache_data(show_spinner=False)
    async def load() -> int:
        clock.advance(0.5)
        _start_attached_by_parent(inner)
        return 1

    assert asyncio.run(load()) == 1

    assert _cache_totals_for(ctx, "cache_data").compute_time == pytest.approx(1.5)
    assert _cache_totals_for(ctx, "cache_resource").calls == 1


def test_cached_calls_from_hash_funcs_are_not_recorded(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """A cached call made while another call hashes its arguments is part of
    that call's overhead.
    """

    class Key:
        pass

    @st.cache_resource(show_spinner=False)
    def key_hash() -> int:
        clock.advance(1.0)
        return 1

    @st.cache_data(show_spinner=False, hash_funcs={Key: lambda _key: key_hash()})
    def load(key: Key) -> int:
        return 1 if isinstance(key, Key) else 0

    assert load(Key()) == 1

    data = _cache_totals_for(ctx, "cache_data")
    assert (data.calls, data.misses) == (1, 1)
    assert data.overhead_time == pytest.approx(1.0)
    assert _cache_totals_for(ctx, "cache_resource").calls == 0
    assert _server_counts(key_hash) == (0, 1, 1, 0)


@pytest.mark.usefixtures("ctx")
@pytest.mark.parametrize(
    "failing_step",
    [
        "streamlit.runtime.caching.cache_call_timer.get_script_run_ctx",
        "streamlit.runtime.scriptrunner_utils.cache_run_stats.ThreadCacheStats.open_call",
        "streamlit.runtime.scriptrunner_utils.cache_run_stats.ThreadCacheStats.leave_cache_code",
        "streamlit.runtime.scriptrunner_utils.cache_run_stats.ThreadCacheStats.enter_cache_code",
        "streamlit.runtime.caching.cache_call_timer.CacheCallTimer._add_to_run_totals",
        "streamlit.runtime.scriptrunner_utils.cache_run_stats.ThreadCacheStats.close_call",
    ],
    ids=[
        "starting the call",
        "opening the call",
        "leaving cache code",
        "entering cache code",
        "adding to totals",
        "closing the call",
    ],
)
@pytest.mark.parametrize("raises", [False, True], ids=["returns", "raises"])
def test_telemetry_errors_dont_reach_the_cached_function_caller(
    failing_step: str, raises: bool
) -> None:
    """A telemetry failure leaves the cached function's result or error
    unchanged.
    """

    @st.cache_data(show_spinner=False)
    def load() -> int:
        if raises:
            raise ValueError("user error")
        return 1

    with patch(failing_step, side_effect=RuntimeError("bug")) as step:
        if raises:
            with pytest.raises(ValueError, match="user error"):
                load()
        else:
            assert load() == 1

    step.assert_called_once()


def test_failure_adding_a_call_still_records_later_calls(
    ctx: ScriptRunContext,
) -> None:
    """A call that fails to add to the totals is still closed, so the thread
    doesn't stay in cache code and skip its later calls.
    """

    @st.cache_data(show_spinner=False)
    def load(x: int) -> int:
        return x

    with patch.object(
        cache_call_timer.CacheCallTimer,
        "_add_to_run_totals",
        side_effect=RuntimeError("bug"),
    ):
        assert load(1) == 1

    stats = ctx.shared.stats.current_thread_stats().cache
    assert (stats.is_in_call, stats.is_in_cache_code) == (False, False)
    assert load(2) == 2
    assert _cache_totals_for(ctx, "cache_data").calls == 1


def test_failure_looking_up_run_stats_still_updates_server_metrics(
    ctx: ScriptRunContext,
) -> None:
    """A call whose run stats can't be looked up still updates its server
    metrics, but isn't added to the run's totals.
    """

    @st.cache_data(show_spinner=False)
    def load() -> int:
        return 1

    with patch(
        "streamlit.runtime.scriptrunner_utils.run_stats.RunStats.current_thread_stats",
        side_effect=RuntimeError("bug"),
    ):
        assert load() == 1
        assert load() == 1

    assert _server_counts(load)[:3] == (1, 1, 1)
    assert _cache_totals_for(ctx, "cache_data").calls == 0


def test_parallel_worker_calls_are_added_to_the_run(ctx: ScriptRunContext) -> None:
    """Calls from parallel fragment workers count toward the run, per thread."""

    @st.cache_data(show_spinner=False)
    def load(x: int) -> int:
        return x

    for x in range(4):
        load(x)

    coordinator = ParallelFragmentCoordinator(yield_check=lambda: None, max_workers=4)
    barrier = threading.Barrier(4)

    def worker() -> None:
        barrier.wait(5)
        for x in range(4):
            load(x)

    for _ in range(4):
        coordinator.submit(worker, ctx)
    coordinator.join()

    totals = _cache_totals_for(ctx, "cache_data")
    assert (totals.calls, totals.hits, totals.misses) == (20, 16, 4)
    # The main thread and each of the four workers keep their own totals.
    assert len(ctx.shared.stats.all_thread_stats()) == 5


def test_call_still_running_is_not_counted(ctx: ScriptRunContext) -> None:
    """A call on a thread that is still running when the totals are read, such
    as one the script started and didn't join, adds nothing until it finishes.
    """
    computing = threading.Event()
    release = threading.Event()

    @st.cache_data(show_spinner=False)
    def load() -> int:
        computing.set()
        release.wait(5)
        return 1

    thread = add_script_run_ctx(threading.Thread(target=load), ctx)
    thread.start()
    assert computing.wait(5)

    running = _cache_totals_for(ctx, "cache_data")
    assert (running.calls, running.hits, running.misses) == (0, 0, 0)
    assert _cache_time(running) == 0

    release.set()
    thread.join(5)
    finished = _cache_totals_for(ctx, "cache_data")
    assert (finished.calls, finished.hits, finished.misses) == (1, 0, 1)
    assert finished.compute_time > 0


def test_calls_without_a_script_run_are_not_recorded(ctx: ScriptRunContext) -> None:
    """Threads without a ScriptRunContext, such as background refreshes and
    st.App lifespan tasks, record nothing.
    """

    @st.cache_data(show_spinner=False)
    def load() -> int:
        return 1

    threads_before = ctx.shared.stats.all_thread_stats()
    thread = threading.Thread(target=load)
    thread.start()
    thread.join(5)

    assert _cache_totals_for(ctx, "cache_data").calls == 0
    assert ctx.shared.stats.all_thread_stats() == threads_before


def test_call_without_thread_state_is_not_recorded(ctx: ScriptRunContext) -> None:
    """A thread with a ScriptRunContext but no ThreadState still runs the cached
    function and reports it to the server metrics, but isn't recorded.
    """

    @st.cache_data(show_spinner=False)
    def load() -> int:
        return 1

    # An empty context has no ThreadState, while the thread keeps its
    # ScriptRunContext.
    assert contextvars.Context().run(load) == 1

    assert _cache_totals_for(ctx, "cache_data").calls == 0
    assert _server_counts(load) == (0, 1, 1, 0)


def test_nothing_is_recorded_without_usage_stats(ctx: ScriptRunContext) -> None:
    """Respect browser.gatherUsageStats by not recording when it's off."""
    ctx.gather_usage_stats = False

    @st.cache_data(show_spinner=False)
    def load() -> int:
        return 1

    load()
    load()

    assert _cache_totals_for(ctx, "cache_data").calls == 0
    assert _server_counts(load) == (1, 1, 1, 0)


def test_failed_call_counts_as_call_only(ctx: ScriptRunContext) -> None:
    """A call that fails before a value is read or computed is neither a hit nor
    a miss.
    """

    @st.cache_data(show_spinner=False)
    def load(_x: object, y: object) -> int:
        return 1

    with pytest.raises(st.errors.StreamlitAPIException):
        load(None, threading.Lock())

    totals = _cache_totals_for(ctx, "cache_data")
    assert (totals.calls, totals.hits, totals.misses) == (1, 0, 0)


def test_failed_compute_counts_as_miss(ctx: ScriptRunContext, clock: FakeClock) -> None:
    """A cached function that raises still counts as a miss with compute time."""

    @st.cache_data(show_spinner=False)
    def load() -> int:
        clock.advance(1.0)
        raise ValueError("boom")

    with pytest.raises(ValueError, match="boom"):
        load()

    totals = _cache_totals_for(ctx, "cache_data")
    assert (totals.calls, totals.misses) == (1, 1)
    assert totals.compute_time == pytest.approx(1.0)


def test_new_run_starts_from_zero(ctx: ScriptRunContext) -> None:
    """``SharedRunState.reset()`` starts a new totals object, so the next call
    does not include the previous run.
    """

    @st.cache_data(show_spinner=False)
    def load() -> int:
        return 1

    load()
    ctx.shared.reset()
    load()

    totals = _cache_totals_for(ctx, "cache_data")
    assert (totals.calls, totals.hits, totals.misses) == (1, 1, 0)


def test_call_running_across_a_reset_finishes_into_the_previous_run(
    ctx: ScriptRunContext,
) -> None:
    """A call that starts before ``SharedRunState.reset()`` and finishes after it
    adds to the previous run's totals, not the new run's.
    """
    computing = threading.Event()
    release = threading.Event()

    @st.cache_data(show_spinner=False)
    def load() -> int:
        computing.set()
        release.wait(5)
        return 1

    previous_run = ctx.shared.stats
    thread = add_script_run_ctx(threading.Thread(target=load), ctx)
    thread.start()
    assert computing.wait(5)
    ctx.shared.reset()
    release.set()
    thread.join(5)

    previous_data = _run_cache_totals(previous_run).cache_data
    assert (previous_data.calls, previous_data.misses) == (1, 1)
    assert _cache_totals_for(ctx, "cache_data").calls == 0


def test_previous_and_new_run_record_into_their_own_totals_at_the_same_time(
    ctx: ScriptRunContext, clock: FakeClock
) -> None:
    """A call left running from the previous run keeps adding to that run's
    totals while the new run's calls add to the new run's.
    """
    computing = threading.Event()
    release = threading.Event()

    @st.cache_data(show_spinner=False)
    def load_in_previous_run() -> int:
        computing.set()
        release.wait(5)
        return 1

    @st.cache_data(show_spinner=False)
    def load_in_new_run() -> int:
        clock.advance(1.0)
        return 2

    previous_run = ctx.shared.stats
    thread = add_script_run_ctx(threading.Thread(target=load_in_previous_run), ctx)
    thread.start()
    assert computing.wait(5)
    ctx.shared.reset()
    load_in_new_run()
    clock.advance(2.0)
    release.set()
    thread.join(5)
    assert not thread.is_alive()

    previous_data = _run_cache_totals(previous_run).cache_data
    assert (previous_data.calls, previous_data.misses) == (1, 1)
    assert previous_data.compute_time == pytest.approx(3.0)
    new_data = _cache_totals_for(ctx, "cache_data")
    assert (new_data.calls, new_data.misses) == (1, 1)
    assert new_data.compute_time == pytest.approx(1.0)


def test_end_wait_and_end_compute_are_noops_when_not_started(
    clock: FakeClock,
) -> None:
    """Calling ``end_wait`` or ``end_compute`` without a matching ``begin_*`` does nothing."""
    metrics = MagicMock()
    timer = cache_call_timer.CacheCallTimer(metrics)

    clock.advance(2.0)
    timer.end_wait()
    timer.end_compute()

    assert timer._wait_time == 0.0
    assert timer._compute_time == 0.0
    metrics.record_compute_duration.assert_not_called()


def test_finish_closes_unended_compute_phase(clock: FakeClock) -> None:
    """``finish`` closes an open compute phase and records its compute duration."""
    metrics = MagicMock()
    timer = cache_call_timer.CacheCallTimer(metrics)

    timer.begin_compute()
    clock.advance(1.5)
    timer.finish()

    metrics.record_miss.assert_called_once_with()
    metrics.record_compute_duration.assert_called_once_with(pytest.approx(1.5))
    assert timer._compute_start is None
