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
there is no record (never cached, explicitly cleared, or dropped past the cap).
Expired misses also say how far past the freshness ttl the entry was.

The hit path does not use this module. Misses, writes, cleanup passes, and
evictions may each do one dict operation under the lock the caller already
holds. The record stores the key, the reason, and the cache's expiry
timestamp, not the cached value.

Each function cache keeps at most ``REMOVAL_RECORD_CAP`` records (2048). A
record is a hash key plus a reason and a timestamp, on the order of 200 bytes,
so one function stays around 400KB. Past the cap the oldest records are
dropped and a later miss for that key is new.
"""

from __future__ import annotations

import math
from collections import OrderedDict
from dataclasses import dataclass
from typing import Literal, TypeAlias

# Per function cache, not process-wide. See the module docstring for the cost.
REMOVAL_RECORD_CAP: int = 2048

CacheMissReason: TypeAlias = Literal["expired", "evicted", "new"]
# How far past the freshness ttl an expired entry was at the miss.
# ``within_ttl`` is at most one extra ttl, which is the default background
# stale window. ``within_two_ttls`` is more than one and at most two.
# ``beyond_two_ttls`` is anything further.
CacheMissStaleness: TypeAlias = Literal[
    "within_ttl", "within_two_ttls", "beyond_two_ttls"
]
_RemovalReason: TypeAlias = Literal["expired", "evicted"]


@dataclass(frozen=True, slots=True)
class CacheMissClassification:
    """The reason a miss ran the cached function, and the staleness of an expiry."""

    reason: CacheMissReason
    staleness: CacheMissStaleness | None = None


@dataclass(frozen=True, slots=True)
class _Removal:
    reason: _RemovalReason
    # Expiry timestamp in the cache's own timer, which is the storage ttl
    # (the hard ttl in background mode), not necessarily the freshness ttl.
    storage_expiry: float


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


def _staleness_bucket(
    age_seconds: float, fresh_ttl: float | None
) -> CacheMissStaleness:
    """Bucket ``age_seconds`` past freshness expiry in multiples of ``fresh_ttl``."""
    if fresh_ttl is None or not math.isfinite(fresh_ttl) or fresh_ttl <= 0:
        # A non-positive ttl has no stale window to compare against.
        return "within_ttl" if age_seconds <= 0 else "beyond_two_ttls"
    if age_seconds <= fresh_ttl:
        return "within_ttl"
    if age_seconds <= fresh_ttl * 2:
        return "within_two_ttls"
    return "beyond_two_ttls"


class RemovedKeyLog:
    """Bounded, oldest-first record of keys removed by ttl or eviction.

    Not thread-safe. Callers hold the cache lock they already take for the
    mutation or the miss lookup.

    An explicit clear of a key that is expired but not yet reaped is remembered
    in ``_suppress`` until the cleanup pass removes it, so that pass does not
    record the key as an expiry. ``_suppress`` only holds keys still stored in
    the cache, so it stays within the cache's entry count.
    """

    def __init__(self, max_records: int | None = None) -> None:
        self._max_records = REMOVAL_RECORD_CAP if max_records is None else max_records
        # Oldest record first. A repeat record for a key moves it to the end.
        self._records: OrderedDict[str, _Removal] = OrderedDict()
        self._suppress: set[str] = set()

    def record(self, key: str, reason: _RemovalReason, storage_expiry: float) -> None:
        """Remember a ttl or eviction removal, dropping the oldest past the cap.

        A key that was explicitly cleared is not recorded: the cleanup pass
        that finally removes it would otherwise make the next miss look expired.
        """
        if key in self._suppress:
            self._suppress.discard(key)
            return
        self._records.pop(key, None)
        self._records[key] = _Removal(reason, storage_expiry)
        while len(self._records) > self._max_records:
            self._records.popitem(last=False)

    def forget(self, key: str) -> None:
        """Drop ``key`` because it was written again."""
        self._records.pop(key, None)
        self._suppress.discard(key)

    def note_explicit_clear(self, key: str, *, expired_entry_remains: bool) -> None:
        """Drop ``key`` so a later miss is new.

        ``expired_entry_remains`` is true when the entry is past its ttl but
        still stored, waiting for the cleanup pass. That pass must not record it.
        """
        self._records.pop(key, None)
        if expired_entry_remains:
            self._suppress.add(key)
        else:
            self._suppress.discard(key)

    def clear(self) -> None:
        """Drop every record. Used when the whole cache is cleared."""
        self._records.clear()
        self._suppress.clear()

    def classify(
        self,
        key: str,
        *,
        now: float,
        storage_ttl: float | None,
        fresh_ttl: float | None,
        stored_expiry: float | None,
        stored_alive: bool,
    ) -> CacheMissClassification:
        """Classify a miss for ``key``.

        A removal record wins. Otherwise an entry that is still stored but
        already past its ttl is expired: the read treated it as missing, and
        the cleanup pass has not removed it yet. ``stored_alive`` is the
        cache's own membership check; a live entry is not classified from it.
        """
        if key in self._suppress:
            return CacheMissClassification("new")
        removal = self._records.get(key)
        expiry = removal.storage_expiry if removal is not None else None
        reason: _RemovalReason | None = removal.reason if removal is not None else None
        if reason is None and (
            not stored_alive and stored_expiry is not None and not (now < stored_expiry)
        ):
            reason = "expired"
            expiry = stored_expiry
        if reason is None or expiry is None:
            return CacheMissClassification("new")
        if reason == "evicted":
            return CacheMissClassification("evicted")
        freshness_expiry = _freshness_expiry(expiry, storage_ttl, fresh_ttl)
        return CacheMissClassification(
            "expired",
            _staleness_bucket(now - freshness_expiry, fresh_ttl),
        )
