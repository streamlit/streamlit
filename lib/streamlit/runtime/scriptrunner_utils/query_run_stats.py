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

"""Per-run database query totals reported in the page profile.

Each thread records its queries in the ``QueryTotals`` of its own
``ThreadRunStats`` (see ``run_stats.py``), written only by that thread, so
concurrent queries (for example from parallel fragments) never contend on a
lock for their counts. The totals are combined when the run's page profile is
built.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(slots=True)
class QueryTotals:
    """Query counts and times (in seconds), across all query sources."""

    queries: int = 0
    failed: int = 0
    untimed_queries: int = 0
    queries_in_cache: int = 0
    queries_in_commands: int = 0
    time: float = 0.0
    time_in_cache: float = 0.0
    time_in_commands: float = 0.0

    def add(self, other: QueryTotals) -> None:
        """Add ``other`` to these totals."""
        self.queries += other.queries
        self.failed += other.failed
        self.untimed_queries += other.untimed_queries
        self.queries_in_cache += other.queries_in_cache
        self.queries_in_commands += other.queries_in_commands
        self.time += other.time
        self.time_in_cache += other.time_in_cache
        self.time_in_commands += other.time_in_commands
