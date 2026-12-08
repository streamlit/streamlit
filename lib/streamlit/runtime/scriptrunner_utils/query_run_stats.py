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

"""Per-run database query totals and Snowflake queries reported in the page
profile.

Each thread records its queries in the ``QueryTotals`` of its own
``ThreadRunStats`` (see ``run_stats.py``), written only by that thread, so
concurrent queries (for example from parallel fragments) never contend on a
lock for their counts. The totals are combined when the run's page profile is
built. The run's Snowflake queries go to one ``SnowflakeQueryLog``, shared by
every thread, so that they stay in the order they finished.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import TYPE_CHECKING, Final

if TYPE_CHECKING:
    from streamlit.proto.PageProfile_pb2 import SnowflakeQuery

# The most Snowflake queries one page profile lists.
MAX_SNOWFLAKE_QUERIES: Final = 50


@dataclass(slots=True)
class QueryTotals:
    """The query count and query times (in seconds), summed across all query
    sources.
    """

    queries: int = 0
    time: float = 0.0
    time_in_cache: float = 0.0
    time_in_commands: float = 0.0
    # Longest single timed query. Combined across threads with max, while time
    # is summed. Untimed queries leave it unchanged. 0 when no query was timed.
    longest_time: float = 0.0

    def add(self, other: QueryTotals) -> None:
        """Add ``other`` to these totals."""
        self.queries += other.queries
        self.time += other.time
        self.time_in_cache += other.time_in_cache
        self.time_in_commands += other.time_in_commands
        self.longest_time = max(self.longest_time, other.longest_time)


@dataclass(frozen=True, slots=True)
class SnowflakeQueryRecord:
    """One Snowflake query, as listed in ``PageProfile.snowflake_queries``."""

    query_id: str
    run_location: SnowflakeQuery.RunLocation.ValueType
    in_cache: bool
    in_command: bool
    # (file hash, line) pairs, innermost first.
    app_frames: tuple[tuple[str, int], ...]


class SnowflakeQueryLog:
    """The first ``MAX_SNOWFLAKE_QUERIES`` Snowflake queries of one script run,
    in the order they finished, and a count of the queries after them.

    A finished query reserves its place before its record is built, because
    building it walks the stack and can read files. Otherwise a query that
    finished first could be listed after a later one, or dropped in its favor.
    """

    def __init__(self) -> None:
        # Guards both fields, which any thread of the run can update.
        self._lock = threading.Lock()
        # None for a reserved place whose record isn't set yet.
        self._queries: list[SnowflakeQueryRecord | None] = []
        self._dropped = 0

    def reserve(self) -> int | None:
        """Reserve the next place for a query that just finished, and return
        its index for ``set``. Return None, and count the query as dropped, if
        the log is full.
        """
        with self._lock:
            if len(self._queries) >= MAX_SNOWFLAKE_QUERIES:
                self._dropped += 1
                return None
            self._queries.append(None)
            return len(self._queries) - 1

    def set(self, index: int, query: SnowflakeQueryRecord) -> None:
        """Fill in the place that ``reserve`` returned ``index`` for."""
        with self._lock:
            self._queries[index] = query

    def snapshot(self) -> tuple[tuple[SnowflakeQueryRecord, ...], int]:
        """Return the listed queries and the dropped count. A place whose
        record isn't set yet, because its query is still being located, is
        left out.
        """
        with self._lock:
            queries = tuple(query for query in self._queries if query is not None)
            return queries, self._dropped
