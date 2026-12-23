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

"""Tests for classifying cache misses as expired, evicted, or new."""

from __future__ import annotations

import asyncio
import math
import threading
import time
from typing import TYPE_CHECKING, Any, Literal
from unittest.mock import MagicMock, patch

import pytest

import streamlit as st
from streamlit.runtime import Runtime
from streamlit.runtime.caching import cache_metrics, cache_miss_reason
from streamlit.runtime.caching.cache_miss_reason import (
    RECORD_LIFETIME_TTLS,
    REMOVAL_RECORD_CAP,
    RemovalRecords,
    RemovedKeyLog,
)
from streamlit.runtime.caching.global_cache_budget import GlobalCacheBudget
from streamlit.runtime.caching.storage.cache_storage_protocol import CacheStorageContext
from streamlit.runtime.caching.storage.dummy_cache_storage import (
    DummyCacheStorage,
    MemoryCacheStorageManager,
)
from streamlit.runtime.caching.storage.in_memory_cache_storage_wrapper import (
    InMemoryCacheStorageWrapper,
)
from streamlit.runtime.metrics_util import create_page_profile_message
from streamlit.runtime.scriptrunner_utils.cache_run_stats import (
    EXPIRED_STALENESS_BUCKETS,
)
from streamlit.runtime.scriptrunner_utils.script_run_context_attr import (
    SCRIPT_RUN_CONTEXT_ATTR_NAME,
)
from tests.testutil import create_mock_script_run_ctx, patch_config_options

if TYPE_CHECKING:
    from collections.abc import Iterator

    from streamlit.runtime.caching.cache_miss_reason import CacheMissClassification
    from streamlit.runtime.scriptrunner_utils.cache_run_stats import CacheTotals
    from streamlit.runtime.scriptrunner_utils.script_run_context import (
        ScriptRunContext,
    )

CACHE_DECORATORS: list[tuple[str, Any]] = [
    ("cache_data", st.cache_data),
    ("cache_resource", st.cache_resource),
]


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


@pytest.fixture(autouse=True)
def _gather_usage_stats(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Start a runtime with usage stats on, which the test config turns off, so
    caches keep records.
    """
    mock_runtime = MagicMock(spec=Runtime)
    mock_runtime.cache_storage_manager = MemoryCacheStorageManager()
    monkeypatch.setattr(Runtime, "_instance", mock_runtime)
    with patch_config_options({"browser.gatherUsageStats": True}):
        yield


@pytest.fixture
def ctx(monkeypatch: pytest.MonkeyPatch) -> Iterator[ScriptRunContext]:
    """Attach a script run that gathers cache stats, and empty the caches."""
    run_ctx = create_mock_script_run_ctx()
    run_ctx.gather_usage_stats = True
    monkeypatch.setattr(
        threading.current_thread(), SCRIPT_RUN_CONTEXT_ATTR_NAME, run_ctx, raising=False
    )
    monkeypatch.setattr(cache_metrics, "_cache_metrics", cache_metrics.CacheMetrics())
    st.cache_data.clear()
    st.cache_resource.clear()
    yield run_ctx
    st.cache_data.clear()
    st.cache_resource.clear()


def _totals(run_ctx: ScriptRunContext, cache_name: str) -> CacheTotals:
    totals = run_ctx.shared.stats.current_thread_stats().cache
    return totals.cache_data if cache_name == "cache_data" else totals.cache_resource


def _expired_time_in(bucket: int, seconds: float = 1.0) -> list[float]:
    """Expired compute time that all fell in one staleness bucket."""
    times = [0.0] * len(EXPIRED_STALENESS_BUCKETS)
    times[bucket] = seconds
    return times


def _log(
    storage_ttl: float | None = 10.0, records: RemovalRecords | None = None
) -> RemovedKeyLog:
    return RemovedKeyLog(storage_ttl, RemovalRecords() if records is None else records)


def _classify(log: RemovedKeyLog, key: str, **kwargs: Any) -> CacheMissClassification:
    params = {
        "now": 0.0,
        "fresh_ttl": 10.0,
        "stored_expiry": None,
    }
    params.update(kwargs)
    return log.classify(key, **params)


def test_removal_log_cap_drops_the_oldest_record(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Past the cap, the oldest key is forgotten and classifies as new."""
    assert REMOVAL_RECORD_CAP == 4096
    monkeypatch.setattr(cache_miss_reason, "REMOVAL_RECORD_CAP", 2)
    log = _log()
    log.record("a", "evicted", 1.0)
    log.record("b", "expired", 2.0)
    log.record("a", "expired", 3.0)
    log.record("c", "evicted", 4.0)

    assert _classify(log, "b").reason == "new"
    assert _classify(log, "a").reason == "expired"
    assert _classify(log, "c").reason == "evicted"


@pytest.mark.parametrize("reason", ["expired", "evicted"])
def test_misses_past_the_record_lifetime_are_new(
    reason: Literal["expired", "evicted"],
) -> None:
    """A record classifies misses up to 16 freshness ttls past expiry."""
    assert RECORD_LIFETIME_TTLS == EXPIRED_STALENESS_BUCKETS[-1] == 16
    log = _log()
    log.record("k", reason, 10.0)

    assert _classify(log, "k", now=170.0).reason == "expired"
    assert _classify(log, "k", now=171.0).reason == "new"


def test_eviction_missed_after_its_expiry_is_expired() -> None:
    """More cache space wouldn't have saved a miss after the entry would have expired."""
    log = _log()
    log.record("k", "evicted", 10.0)
    assert _classify(log, "k", now=9.0).reason == "evicted"
    miss = _classify(log, "k", now=25.0)
    assert (miss.reason, miss.staleness_ttls) == ("expired", 1.5)

    # Stored until 30 but fresh only until 20, so at 25 it would have been a
    # stale hit.
    background = _log(storage_ttl=20.0)
    background.record("k", "evicted", 30.0)
    assert _classify(background, "k", now=25.0).reason == "evicted"
    assert _classify(background, "k", now=30.0).reason == "expired"


def test_records_without_a_ttl_do_not_expire() -> None:
    """Evictions from a cache without a ttl stay until the cap drops them."""
    log = _log(storage_ttl=math.inf)
    log.record("k", "evicted", math.inf)

    assert _classify(log, "k", now=1e12, fresh_ttl=None).reason == "evicted"


def test_lookups_drop_expired_records_from_the_oldest_end() -> None:
    """Expired records are dropped until the first live one, like TTLCache.expire."""
    records = RemovalRecords()
    short, long_ = _log(storage_ttl=1.0, records=records), _log(100.0, records)
    short.record("a", "expired", 0.0)
    long_.record("b", "expired", 0.0)
    short.record("c", "expired", 0.0)

    # "a" and "c" can go after 16 seconds, "b" after 1600.
    _classify(long_, "b", now=20.0)
    assert list(records._records) == [(long_._id, "b"), (short._id, "c")]
    _classify(long_, "b", now=1601.0)
    assert not records._records


def test_lookups_drop_a_bounded_number_of_expired_records(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A lookup leaves expired records past the bound, which still give new misses."""
    monkeypatch.setattr(cache_miss_reason, "MAX_DROPS_PER_LOOKUP", 2)
    records = RemovalRecords()
    log = _log(storage_ttl=1.0, records=records)
    for key in ("a", "b", "c"):
        log.record(key, "expired", 0.0)

    assert _classify(log, "c", now=20.0, fresh_ttl=1.0).reason == "new"
    assert list(records._records) == [(log._id, "c")]
    _classify(log, "c", now=20.0, fresh_ttl=1.0)
    assert not records._records


def test_function_caches_share_one_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    """One function's removals push out another's oldest record."""
    monkeypatch.setattr(cache_miss_reason, "REMOVAL_RECORD_CAP", 2)
    records = RemovalRecords()
    first, second = _log(records=records), _log(records=records)
    first.record("a", "evicted", 1.0)
    second.record("b", "evicted", 2.0)
    second.record("c", "evicted", 3.0)

    assert _classify(first, "a").reason == "new"
    assert _classify(second, "b").reason == "evicted"
    assert _classify(second, "c").reason == "evicted"


def test_function_caches_keep_their_own_records_for_a_shared_key() -> None:
    """Keys hash only the arguments, so two functions can share one."""
    records = RemovalRecords()
    first, second = _log(records=records), _log(records=records)
    first.record("k", "expired", 1.0)
    second.record("k", "evicted", 1.0)

    assert _classify(first, "k").reason == "expired"
    assert _classify(second, "k").reason == "evicted"
    first.forget("k")
    assert _classify(first, "k").reason == "new"
    assert _classify(second, "k").reason == "evicted"
    second.clear()
    first.record("k", "expired", 1.0)
    assert _classify(second, "k").reason == "new"
    assert _classify(first, "k").reason == "expired"
    # A record after a clear counts again.
    second.record("k", "evicted", 2.0)
    assert _classify(second, "k").reason == "evicted"


def test_removal_log_measures_staleness_in_freshness_ttls() -> None:
    """Staleness and the record lifetime count freshness ttls, not the hard ttl."""
    log = _log(storage_ttl=20.0)
    log.record("k", "expired", 20.0)

    # Hard expiry is 20 and freshness expiry is 10. Age is measured from then.
    one = _classify(log, "k", now=20.0)
    later = _classify(log, "k", now=31.0)

    assert one.reason == "expired"
    assert one.staleness_ttls == pytest.approx(1.0)
    assert later.staleness_ttls == pytest.approx(2.1)
    assert _classify(log, "k", now=170.0).reason == "expired"
    assert _classify(log, "k", now=171.0).reason == "new"
    # Equal ttls use the stored expiry.
    foreground = _log()
    foreground.record("k", "expired", 20.0)
    assert _classify(foreground, "k", now=30.0).staleness_ttls == pytest.approx(1.0)
    # Without a freshness ttl, a positive age has no window to fall in.
    untimed = _log(storage_ttl=None)
    untimed.record("k", "expired", 20.0)
    assert _classify(untimed, "k", now=30.0, fresh_ttl=None).reason == "new"


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
@pytest.mark.parametrize(
    ("now", "bucket"),
    [
        # ttl=10 and the entry expired at 10, so these are 0.1, 1.1, 2.1 and
        # 15.1 ttls past expiry.
        (11, 0),
        (21, 1),
        (31, 2),
        (161, 4),
    ],
)
def test_ttl_expiry_is_classified_before_cleanup(
    ctx: ScriptRunContext,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    decorator: Any,
    now: int,
    bucket: int,
) -> None:
    """A miss of an expired entry that is still stored is expired, in ttl-sized buckets."""
    clock = _Clock()
    monkeypatch.setattr(time, "perf_counter", clock)
    with patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer:
        timer.return_value = 0

        @decorator(ttl=10, show_spinner=False)
        def load() -> int:
            clock.advance(1.0)
            return 1

        load()
        timer.return_value = now
        load()

    totals = _totals(ctx, name)
    assert totals.misses == 2
    assert totals.expired_misses == 1
    assert totals.evicted_misses == 0
    assert totals.expired_miss_compute_time_by_staleness == pytest.approx(
        _expired_time_in(bucket)
    )


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
@pytest.mark.parametrize("reap_before_miss", [False, True])
def test_expiry_past_the_record_lifetime_is_new(
    ctx: ScriptRunContext, name: str, decorator: Any, reap_before_miss: bool
) -> None:
    """A miss more than 16 ttls after expiry is new, whether or not it was reaped."""
    with patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer:
        timer.return_value = 0

        @decorator(ttl=10, show_spinner=False)
        def load(x: int) -> int:
            return x

        load(1)
        timer.return_value = 171
        if reap_before_miss:
            # Another key's write reaps the expired entry into a record.
            load(2)
        load(1)

    totals = _totals(ctx, name)
    assert totals.expired_misses == 0
    assert totals.misses == (3 if reap_before_miss else 2)


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_reaped_expiry_is_classified_on_a_later_miss(
    ctx: ScriptRunContext,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    decorator: Any,
) -> None:
    """Once cleanup removes an entry, a later miss still sees that it expired."""
    clock = _Clock()
    monkeypatch.setattr(time, "perf_counter", clock)
    with patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer:
        timer.return_value = 0

        @decorator(ttl=10, show_spinner=False)
        def load(x: int) -> int:
            clock.advance(1.0)
            return x

        load(1)
        timer.return_value = 25
        load(2)
        load(1)

    totals = _totals(ctx, name)
    assert totals.misses == 3
    assert totals.expired_misses == 1
    # 1.5 ttls past expiry.
    assert totals.expired_miss_compute_time_by_staleness == pytest.approx(
        _expired_time_in(1)
    )


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_async_expiry_is_an_expired_miss(
    ctx: ScriptRunContext, name: str, decorator: Any
) -> None:
    """Async cached functions classify their misses too."""
    with patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer:
        timer.return_value = 0

        @decorator(ttl=10, show_spinner=False)
        async def load(x: int) -> int:
            return x

        async def main() -> None:
            await load(1)
            timer.return_value = 15
            await load(1)

        asyncio.run(main())

    totals = _totals(ctx, name)
    assert totals.misses == 2
    assert totals.expired_misses == 1


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_max_entries_eviction_is_an_evicted_miss(
    ctx: ScriptRunContext, name: str, decorator: Any
) -> None:
    """A key pushed out by max_entries misses as evicted."""

    @decorator(max_entries=1, show_spinner=False)
    def load(x: int) -> int:
        return x

    load(1)
    load(2)
    load(1)

    totals = _totals(ctx, name)
    assert totals.misses == 3
    assert (totals.evicted_misses, totals.expired_misses) == (1, 0)


def test_max_size_eviction_is_an_evicted_miss(ctx: ScriptRunContext) -> None:
    """A cache_data entry dropped for max_size misses as evicted."""

    @st.cache_data(max_size=1, show_spinner=False)
    def load(x: int) -> int:
        return x

    load(1)
    load(2)
    load(1)

    totals = _totals(ctx, "cache_data")
    assert totals.misses == 3
    assert totals.evicted_misses == 1
    assert totals.expired_misses == 0


def test_global_budget_eviction_is_an_evicted_miss(ctx: ScriptRunContext) -> None:
    """A live entry dropped by the process-wide byte budget misses as evicted."""
    budget = GlobalCacheBudget(max_bytes=1)
    with patch(
        "streamlit.runtime.caching.storage.in_memory_cache_storage_wrapper."
        "get_global_cache_budget",
        return_value=budget,
    ):

        @st.cache_data(show_spinner=False)
        def load(x: int) -> int:
            return x

        load(1)
        load(2)
        load(1)

    totals = _totals(ctx, "cache_data")
    assert totals.misses == 3
    assert totals.evicted_misses == 1
    assert totals.expired_misses == 0


def test_expired_global_budget_victim_is_an_expired_miss(
    ctx: ScriptRunContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An already-expired entry removed by the global budget misses as expired."""
    clock = _Clock()
    monkeypatch.setattr(time, "perf_counter", clock)
    budget = GlobalCacheBudget(max_bytes=1)
    with (
        patch(
            "streamlit.runtime.caching.storage.in_memory_cache_storage_wrapper."
            "get_global_cache_budget",
            return_value=budget,
        ),
        patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer,
    ):
        timer.return_value = 0

        @st.cache_data(ttl=10, show_spinner=False)
        def expiring() -> int:
            clock.advance(1.0)
            return 1

        @st.cache_data(show_spinner=False)
        def other() -> int:
            return 2

        expiring()
        timer.return_value = 11
        other()
        expiring()

    totals = _totals(ctx, "cache_data")
    assert totals.expired_misses == 1
    assert totals.evicted_misses == 0
    assert totals.misses == 3
    assert totals.expired_miss_compute_time_by_staleness == pytest.approx(
        _expired_time_in(0)
    )


def test_validate_failure_is_an_evicted_miss(ctx: ScriptRunContext) -> None:
    """A cache_resource value rejected by validate misses as evicted."""
    accept = True

    @st.cache_resource(validate=lambda _value: accept, show_spinner=False)
    def load() -> int:
        return 1

    load()
    accept = False
    load()

    totals = _totals(ctx, "cache_resource")
    assert totals.misses == 2
    assert totals.evicted_misses == 1
    assert totals.expired_misses == 0


def test_raising_release_during_clear_still_classifies_the_next_miss_as_new(
    ctx: ScriptRunContext,
) -> None:
    """Clear forgets removal records when on_release raises while reaping."""

    def release(_value: int) -> None:
        raise RuntimeError("release failed")

    with patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer:
        timer.return_value = 0

        @st.cache_resource(ttl=10, on_release=release, show_spinner=False)
        def load() -> int:
            return 1

        load()
        # Past the ttl, clear reaps the entry from len() before popitem. The
        # release callback raises on that path.
        timer.return_value = 11
        with pytest.raises(RuntimeError, match="release failed"):
            load.clear()
        load()

    totals = _totals(ctx, "cache_resource")
    assert totals.expired_misses == 0
    assert totals.misses == 2


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_clear_makes_the_next_miss_new(
    ctx: ScriptRunContext, name: str, decorator: Any
) -> None:
    """A miss is new after clearing the cache, a removed key, or an expired key."""
    with patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer:
        timer.return_value = 0

        @decorator(ttl=10, max_entries=1, show_spinner=False)
        def load(x: int) -> int:
            return x

        load(1)
        # Evicts 1, so it has a record when the whole cache is cleared.
        load(2)
        load.clear()
        load(1)
        # Evicts 1 again. Clearing just that key drops its record.
        load(2)
        load.clear(1)
        load(1)
        # 1 has expired but cleanup hasn't removed it yet.
        timer.return_value = 11
        load.clear(1)
        load(1)

    totals = _totals(ctx, name)
    assert totals.expired_misses == 0
    assert totals.evicted_misses == 0
    assert totals.misses == 6


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_rewrite_drops_the_removal_record(
    ctx: ScriptRunContext, name: str, decorator: Any
) -> None:
    """Writing a key again forgets its eviction, so its next miss can be an expiry."""
    with patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer:
        timer.return_value = 0

        @decorator(ttl=10, max_entries=1, show_spinner=False)
        def load(x: int) -> int:
            return x

        load(1)
        load(2)
        load(1)
        timer.return_value = 11
        load(1)

    totals = _totals(ctx, name)
    assert totals.misses == 4
    assert totals.evicted_misses == 1
    assert totals.expired_misses == 1


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_records_past_the_cap_classify_as_new(
    ctx: ScriptRunContext,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    decorator: Any,
) -> None:
    """The oldest removal is dropped, and a miss for that key is new."""
    monkeypatch.setattr(cache_miss_reason, "REMOVAL_RECORD_CAP", 1)

    @decorator(max_entries=1, show_spinner=False)
    def load(x: int) -> int:
        return x

    load(1)
    load(2)
    load(3)
    load(2)
    load(1)

    totals = _totals(ctx, name)
    assert totals.evicted_misses == 1
    assert totals.expired_misses == 0
    assert totals.misses == 5


def test_both_cache_types_share_the_process_cap(
    ctx: ScriptRunContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cache_resource eviction pushes out a cache_data function's record."""
    monkeypatch.setattr(cache_miss_reason, "REMOVAL_RECORD_CAP", 1)

    @st.cache_data(max_entries=1, show_spinner=False)
    def load_data(x: int) -> int:
        return x

    @st.cache_resource(max_entries=1, show_spinner=False)
    def load_resource(x: int) -> int:
        return x

    load_data(1)
    load_data(2)
    load_resource(1)
    load_resource(2)
    # The resource record is the one left.
    load_resource(1)
    load_data(1)

    assert _totals(ctx, "cache_resource").evicted_misses == 1
    assert _totals(ctx, "cache_data").evicted_misses == 0
    assert _totals(ctx, "cache_data").misses == 3


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_hits_do_not_touch_removal_records(
    ctx: ScriptRunContext,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    decorator: Any,
) -> None:
    """A hit does not read or write the removal log."""
    touched: list[str] = []

    def spy(method_name: str, original: Any) -> Any:
        def wrapped(self: Any, *args: Any, **kwargs: Any) -> Any:
            touched.append(method_name)
            return original(self, *args, **kwargs)

        return wrapped

    for method_name in (
        "record",
        "forget",
        "clear",
        "classify",
    ):
        monkeypatch.setattr(
            RemovedKeyLog,
            method_name,
            spy(method_name, getattr(RemovedKeyLog, method_name)),
        )

    @decorator(show_spinner=False)
    def load() -> int:
        return 1

    load()
    touched.clear()
    assert load() == 1

    assert touched == []
    assert _totals(ctx, name).hits == 1


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
@patch(
    "streamlit.runtime.caching.cache_background_refresh.get_background_refresh_manager"
)
def test_background_stale_hit_is_not_a_miss(
    refresh_manager: MagicMock, ctx: ScriptRunContext, name: str, decorator: Any
) -> None:
    """Serving a stale value does not classify a miss."""
    refresh_manager.return_value.submit.return_value = False
    with (
        patch(
            "streamlit.runtime.caching.cache_utils._get_background_refresh_hard_ttl",
            lambda fresh: fresh * 2,
        ),
        patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer,
    ):
        timer.return_value = 0

        @decorator(ttl=10, refresh_mode="background", show_spinner=False)
        def load() -> int:
            return 1

        load()
        timer.return_value = 15
        load()

    totals = _totals(ctx, name)
    assert totals.stale_hits == 1
    assert totals.misses == 1
    assert totals.expired_misses == 0


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
@pytest.mark.parametrize(
    ("now", "bucket"),
    [
        # Freshness expiry is 10, so these are 1.0, 1.5 and 2.1 ttls past it.
        (20, 0),
        (25, 1),
        (31, 2),
    ],
)
def test_background_hard_expiry_uses_the_freshness_ttl(
    ctx: ScriptRunContext,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    decorator: Any,
    now: int,
    bucket: int,
) -> None:
    """A miss after the hard ttl is expired relative to the decorator ttl.

    The default hard ttl is two freshness ttls, so a miss at that instant is one
    ttl past freshness: the default stale window. Later misses fall into the
    wider buckets.
    """
    clock = _Clock()
    monkeypatch.setattr(time, "perf_counter", clock)
    with (
        patch(
            "streamlit.runtime.caching.cache_utils._get_background_refresh_hard_ttl",
            lambda fresh: fresh * 2,
        ),
        patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer,
    ):
        timer.return_value = 0

        @decorator(ttl=10, refresh_mode="background", show_spinner=False)
        def load() -> int:
            clock.advance(1.0)
            return 1

        load()
        timer.return_value = now
        load()

    totals = _totals(ctx, name)
    assert totals.expired_misses == 1
    assert totals.stale_hits == 0
    assert totals.expired_miss_compute_time_by_staleness == pytest.approx(
        _expired_time_in(bucket)
    )


def test_page_profile_reports_expired_miss_compute_time_by_staleness(
    ctx: ScriptRunContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Expired-miss compute time reaches the page profile, in microseconds."""
    clock = _Clock()
    monkeypatch.setattr(time, "perf_counter", clock)
    calls = {"n": 0}
    with patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer:
        timer.return_value = 0

        @st.cache_data(ttl=10, show_spinner=False)
        def load() -> int:
            calls["n"] += 1
            clock.advance(1.5 if calls["n"] == 1 else 2.5)
            return 1

        load()
        timer.return_value = 11
        load()

    totals = _totals(ctx, "cache_data")
    assert totals.misses == 2
    assert totals.expired_misses == 1
    assert totals.expired_miss_compute_time_by_staleness == pytest.approx(
        _expired_time_in(0, 2.5)
    )
    assert totals.compute_time == pytest.approx(4.0)

    message = create_page_profile_message([], 0, 0)
    usage = message.page_profile.cache_usage.cache_data
    assert usage.expired_misses == 1
    assert list(usage.expired_miss_compute_time_by_staleness) == [2_500_000, 0, 0, 0, 0]
    assert usage.compute_time == 4_000_000


def test_disk_persistence_does_not_record_memory_removals() -> None:
    """Dropping a disk-backed entry from memory is not a classified miss."""
    storage = InMemoryCacheStorageWrapper(
        DummyCacheStorage(),
        CacheStorageContext(
            function_key="key",
            function_display_name="module.persisted",
            ttl_seconds=10,
            max_entries=1,
            persist="disk",
        ),
    )
    storage.set("a", b"a")
    storage.set("b", b"b")

    assert storage.classify_miss("a", fresh_ttl=10).reason == "new"


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_usage_stats_off_keeps_no_removal_records(
    ctx: ScriptRunContext,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    decorator: Any,
) -> None:
    """With browser.gatherUsageStats off, caches neither store nor look up records."""
    ctx.gather_usage_stats = False
    record_calls: list[str] = []
    for method_name in ("add", "pop", "get"):
        monkeypatch.setattr(
            RemovalRecords,
            method_name,
            lambda *_args, _name=method_name, **_kwargs: record_calls.append(_name),
        )

    with patch_config_options({"browser.gatherUsageStats": False}):

        @decorator(max_entries=1, show_spinner=False)
        def load(x: int) -> int:
            return x

        load(1)
        load(2)
        assert load(1) == 1

    assert record_calls == []


def test_usage_stats_are_read_once_the_runtime_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A cache used before the server loads its config keeps nothing and doesn't
    parse the config early.
    """
    monkeypatch.setattr(Runtime, "_instance", None)
    records = RemovalRecords()
    log = _log(records=records)
    with patch.object(cache_miss_reason.config, "get_option") as get_option:
        log.record("a", "evicted", 1.0)
        get_option.assert_not_called()
        assert (log._id, "a") not in records._records

        monkeypatch.setattr(Runtime, "_instance", MagicMock(spec=Runtime))
        get_option.return_value = True
        log.record("b", "evicted", 2.0)
        assert log.enabled is True
        get_option.assert_called_once_with("browser.gatherUsageStats")
        assert (log._id, "b") in records._records


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_unrecorded_misses_are_not_classified(
    ctx: ScriptRunContext,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    decorator: Any,
) -> None:
    """A miss that the page profile doesn't record skips classification."""
    ctx.gather_usage_stats = False
    classified: list[str] = []
    monkeypatch.setattr(
        RemovedKeyLog,
        "classify",
        lambda _self, key, **_kwargs: classified.append(key),
    )

    @decorator(max_entries=1, show_spinner=False)
    def load(x: int) -> int:
        return x

    load(1)
    load(2)
    load(1)

    assert classified == []


@pytest.mark.parametrize(("name", "decorator"), CACHE_DECORATORS)
def test_failed_classification_counts_a_new_miss(
    ctx: ScriptRunContext,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    decorator: Any,
) -> None:
    """An error while classifying a miss doesn't reach the caller, and the miss is new."""

    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("classify failed")

    monkeypatch.setattr(RemovedKeyLog, "classify", fail)

    @decorator(max_entries=1, show_spinner=False)
    def load(x: int) -> int:
        return x

    load(1)
    load(2)
    assert load(1) == 1

    totals = _totals(ctx, name)
    assert totals.misses == 3
    assert totals.evicted_misses == 0


def test_failed_record_still_releases_the_expired_resource(
    ctx: ScriptRunContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An error while recording a removal doesn't stop the cleanup pass."""

    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("record failed")

    monkeypatch.setattr(RemovalRecords, "add", fail)
    released: list[int] = []
    with patch("streamlit.runtime.caching.cache_utils.TTLCACHE_TIMER") as timer:
        timer.return_value = 0

        @st.cache_resource(ttl=10, on_release=released.append, show_spinner=False)
        def load(x: int) -> int:
            return x

        load(1)
        timer.return_value = 11
        # Writing 2 reaps the expired entry for 1.
        assert load(2) == 2

    assert released == [1]


def test_failed_forget_is_logged_and_swallowed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``forget`` logs removal-record errors at debug level without raising to callers."""

    def fail(*_args: Any, **_kwargs: Any) -> None:
        raise RuntimeError("pop failed")

    monkeypatch.setattr(RemovalRecords, "pop", fail)
    log = _log(records=RemovalRecords())

    with patch.object(cache_miss_reason._LOGGER, "debug") as mock_debug:
        log.forget("key")

    mock_debug.assert_called_once()
    assert mock_debug.call_args.args == ("Failed to forget a cache removal",)
    assert isinstance(mock_debug.call_args.kwargs["exc_info"], RuntimeError)
