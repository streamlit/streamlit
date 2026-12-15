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
from typing import TYPE_CHECKING

from streamlit.proto.PageProfile_pb2 import SnowflakeQuery
from streamlit.runtime.scriptrunner_utils import query_run_stats
from streamlit.runtime.scriptrunner_utils.query_run_stats import (
    QueryTotals,
    SnowflakeQueryLog,
    SnowflakeQueryRecord,
)
from streamlit.runtime.scriptrunner_utils.run_stats import RunStats

if TYPE_CHECKING:
    import pytest


def test_add_adds_every_field() -> None:
    """``add`` adds each count and time of ``other``, and keeps the longer query."""
    totals = QueryTotals(queries=1, time=0.5, longest_time=0.5)
    other = QueryTotals(
        queries=2,
        time=0.25,
        time_in_cache=0.125,
        time_in_commands=0.0625,
        longest_time=0.75,
    )

    totals.add(other)

    assert totals == QueryTotals(
        queries=3,
        time=0.75,
        time_in_cache=0.125,
        time_in_commands=0.0625,
        longest_time=0.75,
    )
    # Fails when QueryTotals gains a field, so add() and this test get updated
    # with it.
    assert {field.name for field in dataclasses.fields(QueryTotals)} == {
        "queries",
        "time",
        "time_in_cache",
        "time_in_commands",
        "longest_time",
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
        stats.time = 0.25

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join(5)

    totals = QueryTotals()
    for stats in run_stats.all_thread_stats():
        totals.add(stats.query)
    assert main == QueryTotals(queries=2, time=0.5)
    assert totals == QueryTotals(queries=5, time=0.75)


def _record(query_id: str) -> SnowflakeQueryRecord:
    return SnowflakeQueryRecord(
        query_id=query_id,
        run_location=SnowflakeQuery.MAIN_SCRIPT,
        in_cache=False,
        in_command=False,
        app_frames=(),
    )


def test_snowflake_query_log_keeps_reservation_order(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Queries are listed in the order they reserved their places, even when
    a later query's record is set first. A place whose record is never set is
    left out, and queries past the limit are only counted.
    """
    monkeypatch.setattr(query_run_stats, "MAX_SNOWFLAKE_QUERIES", 3)
    log = SnowflakeQueryLog()
    first, second, unset = log.reserve(), log.reserve(), log.reserve()

    assert log.reserve() is None
    assert unset is not None
    assert first is not None
    assert second is not None
    log.set(second, _record("second"))
    log.set(first, _record("first"))

    queries, dropped = log.snapshot()
    assert [query.query_id for query in queries] == ["first", "second"]
    assert dropped == 1
