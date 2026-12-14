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
when it was dropped to make room or rejected by ``validate``, and new when
there is no record (never cached, explicitly cleared, dropped past the cap, or
past the record lifetime). Expired misses also say how many freshness ttls
past expiry the entry was.

The hit path does not use this module. Misses, writes, cleanup passes, and
evictions may each do one dict operation under a lock held only for that
operation. The record stores the key, the reason, and the cache's expiry
timestamp, not the cached value.

A record lasts until its entry is ``RECORD_LIFETIME_TTLS`` (16) freshness
ttls past expiry, the last staleness bucket's bound, so a later miss is new.
Records of caches without a ttl don't expire. Lookups drop expired records
from the oldest end, as ``TTLCache.expire`` does, stopping at the first live
one or after ``MAX_DROPS_PER_LOOKUP`` (500), and leave the rest to later
lookups. Functions with different ttls share the records, so an expired
record can wait behind a live one until that expires or the cap drops it.
Classification checks the lifetime itself, so an expired record that hasn't
been dropped yet still gives a new miss.

All function caches in the process share ``REMOVAL_RECORD_CAP`` records
(4096), so the telemetry's memory doesn't grow with the number of cached
functions. A record is about 330 bytes, so the records stay around 1.3MB. Past
the cap the oldest record in the process is dropped, whichever function it
belongs to, and a later miss for that key is new.

Only the page profile reads the records, so with ``browser.gatherUsageStats``
off the caches keep none.
"""

from __future__ import annotations

import itertools
import math
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Final, Literal, TypeAlias

from streamlit import config
from streamlit.logger import get_logger
from streamlit.runtime.scriptrunner_utils.cache_run_stats import (
    EXPIRED_STALENESS_BUCKETS,
)

_LOGGER: Final = get_logger(__name__)

# Shared by every function cache in the process. See the module docstring for
# the cost.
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
    # When lookups may drop the record. Measured in storage ttls, which are at
    # least the freshness ttl, so it's never before the lifetime ends.
    drop_after: float


class RemovalRecords:
    """Removal records of many function caches, oldest first, under one cap.

    Thread-safe. Its lock is held only inside each method and nothing is
    called while holding it, so callers may already hold their cache's lock.
    """

    def __init__(self, max_records: int | None = None) -> None:
        self._max_records = max_records
        self._lock = threading.Lock()
        # Keyed by (log id, cache key): cache keys hash only the arguments, so
        # two functions can share one. A repeat record moves to the end.
        self._records: OrderedDict[tuple[int, str], _Removal] = OrderedDict()

    def add(self, record_key: tuple[int, str], removal: _Removal) -> None:
        max_records = (
            REMOVAL_RECORD_CAP if self._max_records is None else self._max_records
        )
        with self._lock:
            self._records.pop(record_key, None)
            self._records[record_key] = removal
            while len(self._records) > max_records:
                self._records.popitem(last=False)

    def pop(self, record_key: tuple[int, str]) -> None:
        with self._lock:
            self._records.pop(record_key, None)

    def get(self, record_key: tuple[int, str], now: float) -> _Removal | None:
        """Return the record, after dropping expired records from the oldest end."""
        with self._lock:
            records = self._records
            for _ in range(MAX_DROPS_PER_LOOKUP):
                if not records:
                    break
                oldest_key = next(iter(records))
                if not (records[oldest_key].drop_after < now):
                    break
                del records[oldest_key]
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

    An explicit clear of a key that is expired but not yet reaped is remembered
    in ``_suppress`` until the cleanup pass removes it, so that pass does not
    record the key as an expiry. ``_suppress`` only holds keys still stored in
    the cache, so it stays within the cache's entry count.

    A log created while ``browser.gatherUsageStats`` is off is disabled: it
    keeps no records and classifies every miss as new. Caches skip installing
    their removal callback for a disabled log.
    """

    def __init__(
        self, storage_ttl: float | None, records: RemovalRecords | None = None
    ) -> None:
        """``storage_ttl`` is the ttl the cache stores entries for: the hard
        ttl in background mode, and None or inf without a ttl.
        """
        self.enabled: Final[bool] = bool(config.get_option("browser.gatherUsageStats"))
        self._storage_ttl = storage_ttl
        self._records = _PROCESS_RECORDS if records is None else records
        self._id = next(_log_ids)
        # Bumped by clear(), so this log's older records stop matching without
        # scanning the shared records. They age out under the cap.
        self._generation = 0
        self._suppress: set[str] = set()

    def record(self, key: str, reason: _RemovalReason, storage_expiry: float) -> None:
        """Remember a ttl or eviction removal, dropping the oldest past the cap.

        A key that was explicitly cleared is not recorded: the cleanup pass
        that finally removes it would otherwise make the next miss look expired.
        """
        if not self.enabled:
            return
        if key in self._suppress:
            self._suppress.discard(key)
            return
        try:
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
        """Drop ``key`` because it was written again."""
        if not self.enabled:
            return
        self._records.pop((self._id, key))
        self._suppress.discard(key)

    def note_explicit_clear(self, key: str, *, expired_entry_remains: bool) -> None:
        """Drop ``key`` so a later miss is new.

        ``expired_entry_remains`` is true when the entry is past its ttl but
        still stored, waiting for the cleanup pass. That pass must not record it.
        """
        if not self.enabled:
            return
        self._records.pop((self._id, key))
        if expired_entry_remains:
            self._suppress.add(key)
        else:
            self._suppress.discard(key)

    def clear(self) -> None:
        """Drop every record. Used when the whole cache is cleared."""
        self._generation += 1
        self._suppress.clear()

    def classify(
        self,
        key: str,
        *,
        now: float,
        fresh_ttl: float | None,
        stored_expiry: float | None,
        stored_alive: bool,
    ) -> CacheMissClassification:
        """Classify a miss for ``key``.

        A removal record wins. Otherwise an entry that is still stored but
        already past its ttl is expired: the read treated it as missing, and
        the cleanup pass has not removed it yet. ``stored_alive`` is the
        cache's own membership check; a live entry is not classified from it.
        Either way, a miss more than ``RECORD_LIFETIME_TTLS`` freshness ttls
        past the entry's expiry is new.
        """
        if not self.enabled or key in self._suppress:
            return CacheMissClassification("new")
        removal = self._records.get((self._id, key), now)
        if removal is not None and removal.generation != self._generation:
            removal = None
        expiry = removal.storage_expiry if removal is not None else None
        reason: _RemovalReason | None = removal.reason if removal is not None else None
        if reason is None and (
            not stored_alive and stored_expiry is not None and not (now < stored_expiry)
        ):
            reason = "expired"
            expiry = stored_expiry
        if reason is None or expiry is None:
            return CacheMissClassification("new")
        freshness_expiry = _freshness_expiry(expiry, self._storage_ttl, fresh_ttl)
        staleness = _staleness_in_ttls(now - freshness_expiry, fresh_ttl)
        # Evictions get the same lifetime. One whose entry hadn't expired yet
        # has a negative staleness.
        if not staleness <= RECORD_LIFETIME_TTLS:
            return CacheMissClassification("new")
        if reason == "evicted":
            return CacheMissClassification("evicted")
        return CacheMissClassification("expired", staleness)
