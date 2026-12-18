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

"""Why a cache miss happened, from a bounded record of removed keys.

A miss is expired when the entry was removed because its ttl elapsed, evicted
when it was dropped to make room or rejected by ``validate`` and would still
have been stored, and new when there is no usable record. Expired misses also say how many freshness ttls
past expiry the entry was. A record holds the key, the reason, and the
cache's expiry timestamp, never the cached value. Hits don't read records.

All function caches in the process share at most ``REMOVAL_RECORD_CAP``
records, so the memory doesn't grow with the number of cached functions, and
a record stops classifying misses ``RECORD_LIFETIME_TTLS`` freshness ttls
after its entry expired. The "Cache miss reasons" section of
``.claude/skills/understanding-streamlit-architecture/references/telemetry.md``
covers the rules and their cost.
"""

from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal, TypeAlias

from streamlit import config, runtime
from streamlit.logger import get_logger
from streamlit.runtime.scriptrunner_utils.cache_run_stats import (
    EXPIRED_STALENESS_BUCKETS,
)

if TYPE_CHECKING:
    from streamlit.runtime.caching.ttl_cache import TTLCacheEvictionReason

_LOGGER: Final = get_logger(__name__)

# Shared by every function cache in the process. A record is about 330 bytes.
REMOVAL_RECORD_CAP: int = 4096
# Freshness ttls past expiry after which a record no longer classifies a miss.
RECORD_LIFETIME_TTLS: Final[float] = EXPIRED_STALENESS_BUCKETS[-1]
# Bounds the time a miss spends dropping expired records under the cache lock.
MAX_DROPS_PER_LOOKUP: int = 500

CacheMissReason: TypeAlias = Literal["expired", "evicted", "new"]
_RemovalReason: TypeAlias = Literal["expired", "evicted"]


@dataclass(frozen=True, slots=True)
class CacheMissClassification:
    """The reason a miss ran the cached function, and the staleness of an expiry."""

    reason: CacheMissReason
    # For an expired miss, how many freshness ttls past expiry the entry was.
    staleness_ttls: float | None = None


@dataclass(frozen=True, slots=True)
class _Removal:
    reason: _RemovalReason
    # Expiry timestamp in the cache's own timer, which is the storage ttl
    # (the hard ttl in background mode), not necessarily the freshness ttl.
    storage_expiry: float
    # The log's clear generation when this was recorded. A record from before
    # the log's last clear is ignored.
    generation: int
    # Time after which a lookup may drop this record. Measured in storage ttls,
    # which are at least the freshness ttl, so it never precedes the lifetime end.
    drop_after: float


class RemovalRecords:
    """Removal records of many function caches, oldest first, under one cap.

    Not locked, so caches never wait on each other for telemetry. Each step is
    one dict operation, which is atomic. A concurrent change between steps can
    drop a record early or let the cap briefly overshoot, and one during a
    lookup's scan raises ``RuntimeError``, which callers catch: it only costs
    accuracy.
    """

    def __init__(self) -> None:
        # Keyed by (log id, cache key): cache keys hash only the arguments, so
        # two functions can share one. Dicts keep insertion order, and a
        # repeat record is reinserted, so the oldest record comes first.
        self._records: dict[tuple[int, str], _Removal] = {}

    def add(self, record_key: tuple[int, str], removal: _Removal) -> None:
        records = self._records
        records.pop(record_key, None)
        records[record_key] = removal
        while len(records) > REMOVAL_RECORD_CAP:
            oldest_key = next(iter(records), None)
            if oldest_key is None:
                break
            records.pop(oldest_key, None)

    def pop(self, record_key: tuple[int, str]) -> None:
        self._records.pop(record_key, None)

    def get(self, record_key: tuple[int, str], now: float) -> _Removal | None:
        """Return the record, after dropping expired records from the oldest end.

        Like ``TTLCache.expire``, this stops at the first live record, so an
        expired record can wait behind a longer-lived one from another
        function, or for a later lookup past ``MAX_DROPS_PER_LOOKUP``.
        """
        records = self._records
        # Collect in one pass, then pop: each fresh iterator would skip the
        # deleted slots at the front of the dict again.
        expired: list[tuple[int, str]] = []
        for oldest_key, oldest in records.items():
            if len(expired) >= MAX_DROPS_PER_LOOKUP or not (oldest.drop_after < now):
                break
            expired.append(oldest_key)
        for oldest_key in expired:
            records.pop(oldest_key, None)
        return records.get(record_key)


_PROCESS_RECORDS = RemovalRecords()
_log_ids = itertools.count()


def _freshness_expiry(
    storage_expiry: float,
    storage_ttl: float | None,
    fresh_ttl: float | None,
) -> float:
    """Return when the entry stopped being fresh.

    Foreground caches store that moment directly. Background caches store the
    hard-expiry timestamp, one or more freshness ttls later.
    """
    if (
        fresh_ttl is None
        or storage_ttl is None
        or not math.isfinite(storage_ttl)
        or not math.isfinite(fresh_ttl)
        or fresh_ttl == storage_ttl
    ):
        return storage_expiry
    return storage_expiry - storage_ttl + fresh_ttl


def _staleness_in_ttls(age_seconds: float, fresh_ttl: float | None) -> float:
    """Return ``age_seconds`` past freshness expiry in multiples of ``fresh_ttl``."""
    if fresh_ttl is None or not math.isfinite(fresh_ttl) or fresh_ttl <= 0:
        # A non-positive ttl has no stale window to compare against.
        return 0.0 if age_seconds <= 0 else math.inf
    return age_seconds / fresh_ttl


class RemovedKeyLog:
    """One function cache's keys removed by ttl or eviction.

    The records live in a ``RemovalRecords`` shared with other function caches
    (by default, the whole process), which bounds them all together.

    The log's own state is not thread-safe. Callers hold the cache lock they
    already take for the mutation or the miss lookup.

    With ``browser.gatherUsageStats`` off the log is disabled: it keeps no
    records and classifies every miss as new.
    """

    def __init__(
        self, storage_ttl: float | None, records: RemovalRecords | None = None
    ) -> None:
        """``storage_ttl`` is the ttl the cache stores entries for: the hard
        ttl in background mode, and None or inf without a ttl.
        """
        self._enabled: bool | None = None
        self._storage_ttl = storage_ttl
        self._records = _PROCESS_RECORDS if records is None else records
        self._id = next(_log_ids)
        # Bumped by clear(), so this log's older records stop matching without
        # scanning the shared records. They age out under the cap.
        self._generation = 0

    @property
    def enabled(self) -> bool:
        """Whether ``browser.gatherUsageStats`` is on, read once the runtime exists.

        Caches can be created before the server loads its config, and reading
        an option then would parse the wrong config. Without a runtime no
        script run classifies a miss, so until it exists the log keeps nothing.
        """
        enabled = self._enabled
        if enabled is None:
            if not runtime.exists():
                return False
            enabled = self._enabled = bool(
                config.get_option("browser.gatherUsageStats")
            )
        return enabled

    def record_automatic_removal(
        self, key: str, reason: TTLCacheEvictionReason, storage_expiry: float
    ) -> None:
        """Record a ``TTLCache`` ttl or capacity removal.

        Use as the cache's ``on_automatic_removal`` callback.
        """
        self.record(key, "expired" if reason == "ttl" else "evicted", storage_expiry)

    def record(self, key: str, reason: _RemovalReason, storage_expiry: float) -> None:
        """Remember a ttl or eviction removal, dropping the oldest past the cap."""
        try:
            if not self.enabled:
                return
            storage_ttl = self._storage_ttl
            drop_after = (
                storage_expiry + RECORD_LIFETIME_TTLS * max(storage_ttl, 0.0)
                if storage_ttl is not None and math.isfinite(storage_ttl)
                else math.inf
            )
            self._records.add(
                (self._id, key),
                _Removal(reason, storage_expiry, self._generation, drop_after),
            )
        except Exception as ex:
            # This runs inside cache expiry and eviction, which must still
            # release the removed values.
            _LOGGER.debug("Failed to record a cache removal", exc_info=ex)

    def forget(self, key: str) -> None:
        """Drop ``key`` because it was written again or explicitly cleared."""
        try:
            if self.enabled:
                self._records.pop((self._id, key))
        except Exception as ex:
            # This runs on cache writes, which must still store the value.
            _LOGGER.debug("Failed to forget a cache removal", exc_info=ex)

    def clear(self) -> None:
        """Invalidate this log's records so later misses are new.

        Used when the whole cache is cleared. The shared records stay until
        they expire or the cap drops them.
        """
        self._generation += 1

    def classify(
        self,
        key: str,
        *,
        now: float,
        fresh_ttl: float | None,
        stored_expiry: float | None,
    ) -> CacheMissClassification:
        """Classify a miss for ``key``.

        A removal record wins. Otherwise an entry that is still stored but
        already past its ttl is expired: the read treated it as missing, and
        the cleanup pass has not removed it yet. ``stored_expiry`` is the
        stored entry's expiry timestamp, or None when the key isn't stored.
        Either way, a miss more than ``RECORD_LIFETIME_TTLS`` freshness ttls
        past the entry's expiry is new.
        """
        if not self.enabled:
            return CacheMissClassification("new")
        removal = self._records.get((self._id, key), now)
        if removal is not None and removal.generation != self._generation:
            removal = None
        expiry = removal.storage_expiry if removal is not None else None
        reason: _RemovalReason | None = removal.reason if removal is not None else None
        # Matches TTLCache's own liveness check, including for NaN expiries.
        if reason is None and stored_expiry is not None and not (now < stored_expiry):
            reason = "expired"
            expiry = stored_expiry
        if reason is None or expiry is None:
            return CacheMissClassification("new")
        freshness_expiry = _freshness_expiry(expiry, self._storage_ttl, fresh_ttl)
        staleness = _staleness_in_ttls(now - freshness_expiry, fresh_ttl)
        # Evictions get the same lifetime. One whose entry hadn't expired yet
        # has a negative staleness. Written as ``not <=`` so NaN is new.
        if not staleness <= RECORD_LIFETIME_TTLS:
            return CacheMissClassification("new")
        # An entry evicted before its storage expiry but missed after it would
        # have expired anyway, so more cache space wouldn't have saved the miss.
        if reason == "evicted" and now < expiry:
            return CacheMissClassification("evicted")
        return CacheMissClassification("expired", staleness)
