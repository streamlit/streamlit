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

from __future__ import annotations

import dataclasses
import threading

from streamlit.runtime.scriptrunner_utils.query_run_stats import QueryTotals
from streamlit.runtime.scriptrunner_utils.run_stats import RunStats


def test_add_adds_every_field() -> None:
    """``add`` adds each count and time of ``other``."""
    totals = QueryTotals(queries=1, time=0.5)
    other = QueryTotals(
        queries=2,
        failed=1,
        untimed_queries=1,
        queries_in_cache=1,
        queries_in_commands=1,
        time=0.25,
        time_in_cache=0.125,
        time_in_commands=0.0625,
    )

    totals.add(other)

    assert totals == QueryTotals(
        queries=3,
        failed=1,
        untimed_queries=1,
        queries_in_cache=1,
        queries_in_commands=1,
        time=0.75,
        time_in_cache=0.125,
        time_in_commands=0.0625,
    )
    assert {field.name for field in dataclasses.fields(QueryTotals)} == {
        "queries",
        "failed",
        "untimed_queries",
        "queries_in_cache",
        "queries_in_commands",
        "time",
        "time_in_cache",
        "time_in_commands",
    }


def test_each_thread_records_its_own_totals() -> None:
    """Each thread's queries go to its own totals, which add up to the run's."""
    run_stats = RunStats()
    main = run_stats.current_thread_stats().query
    main.queries = 2
    main.time = 0.5

    def worker() -> None:
        stats = run_stats.current_thread_stats().query
        stats.queries = 3
        stats.failed = 1
        stats.time = 0.25

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(5)

    totals = QueryTotals()
    for stats in run_stats.all_thread_stats():
        totals.add(stats.query)
    assert main == QueryTotals(queries=2, time=0.5)
    assert totals == QueryTotals(queries=5, failed=1, time=0.75)
