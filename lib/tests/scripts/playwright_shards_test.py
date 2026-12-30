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

import json
import subprocess
import sys
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "playwright_shards.py"


def _run(*args: str | Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(_SCRIPT), *map(str, args)],
        capture_output=True,
        check=False,
        text=True,
    )


def _write_json(path: Path, payload: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


@pytest.fixture
def plan(tmp_path: Path, request: pytest.FixtureRequest) -> Path:
    collection = tmp_path / "collection.txt"
    collection.write_text(
        "a_test.py::test_a[chromium]\n"
        "c_test.py::test_c[firefox]\n"
        "a_test.py::test_a[firefox]\n"
        "b_test.py::test_b[webkit]\n"
        "4 tests collected in 1.0s\n",
        encoding="utf-8",
    )
    history = tmp_path / "history"
    history.mkdir()
    result = _run(
        "plan",
        "--collection",
        collection,
        "--output",
        tmp_path / "plan",
        "--revision",
        "example-revision",
        "--profile",
        "example-profile",
        "--shards",
        str(getattr(request, "param", 2)),
        "--history",
        history,
    )
    assert result.returncode == 0, result.stderr
    return tmp_path / "plan" / "plan.json"


def test_plan_balances_by_case_count_without_history(plan: Path) -> None:
    """Balance the shards by test case count when timing history is absent."""
    payload = json.loads(plan.read_text(encoding="utf-8"))
    assert payload["estimate_unit"] == "cases"
    assert payload["source_run_ids"] == []
    assert (plan.parent / "shard-1.txt").read_text(encoding="utf-8") == "./a_test.py\n"
    assert (plan.parent / "shard-2.txt").read_text(encoding="utf-8") == (
        "./b_test.py\n./c_test.py\n"
    )
    assert [shard["estimated_work"] for shard in payload["shards"].values()] == [2, 2]


def test_plan_uses_fixture_timings_for_matching_history(
    tmp_path: Path, plan: Path
) -> None:
    """Include fixture times from runs that match the timing profile."""
    history = tmp_path / "history"
    stats = {
        "profile": "example-profile",
        "test_modules": [
            {
                "module": "b_test.py",
                "test_count": 1,
                "total_duration_seconds": 10,
                "total_fixture_duration_seconds": 50,
            },
            {
                "module": "a_test.py",
                "test_count": 2,
                "total_duration_seconds": 100,
                "total_fixture_duration_seconds": 10,
            },
        ],
    }
    _write_json(history / "10" / "test-stats.json", stats)
    _write_json(
        history / "11" / "test-stats.json", {**stats, "profile": "other-profile"}
    )
    result = _run(
        "plan",
        "--collection",
        tmp_path / "collection.txt",
        "--output",
        plan.parent,
        "--revision",
        "example-revision",
        "--profile",
        "example-profile",
        "--history",
        history,
    )
    assert result.returncode == 0, result.stderr
    payload = json.loads(plan.read_text(encoding="utf-8"))
    assert payload["estimate_unit"] == "seconds"
    assert payload["source_run_ids"] == ["10"]
    assert payload["shards"]["1"]["estimated_work"] == 110
    assert payload["shards"]["2"]["estimated_work"] == 117.5


@pytest.mark.parametrize(
    ("plan", "status"),
    [
        (2, "success"),
        (2, "reused"),
        (2, "missing"),
        (2, "duplicate"),
        (2, "failed"),
        (2, "stale"),
        (2, "stale_no_jobs"),
        (3, "success"),
        (3, "missing_third"),
    ],
    indirect=["plan"],
)
def test_combine_validates_shards_and_keeps_diagnostics(
    tmp_path: Path, plan: Path, status: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Validate shard results and preserve the available diagnostics."""
    payload = json.loads(plan.read_text(encoding="utf-8"))
    inputs = tmp_path / "results"
    for shard, assignment in payload["shards"].items():
        if shard == "3" and status == "missing_third":
            continue
        directory = inputs / f"playwright-shard-{shard}"
        test_ids = assignment["collected_test_ids"]
        exit_status = 0
        if shard == "2":
            if status == "missing":
                continue
            if status == "duplicate":
                test_ids = [*test_ids, payload["shards"]["1"]["collected_test_ids"][0]]
            if status == "failed":
                exit_status = 1
        _write_json(
            directory / "test-stats.json",
            {
                "summary": {"exit_status": exit_status, "total_reruns": 1},
                "duration": {"session_duration_seconds": 5},
                "collected_test_ids": test_ids,
                "rerun_details": [{"nodeid": test_ids[0], "rerun_count": 1}],
                "failed_tests": [
                    {"nodeid": test_ids[0], "browser": "webkit"},
                ]
                if exit_status
                else [],
            },
        )
        attempt = 2 if shard == "1" and status == "stale_no_jobs" else 1
        (directory / "run-attempt.txt").write_text(f"{attempt}\n", encoding="utf-8")
        snapshot = directory / "snapshot-updates" / f"{shard}.png"
        snapshot.parent.mkdir()
        snapshot.touch()

    jobs = tmp_path / "jobs.json"
    if status == "stale_no_jobs":
        monkeypatch.setenv("GITHUB_RUN_ATTEMPT", "2")
        monkeypatch.setenv("SHARD_RESULT", "failure")
        _write_json(jobs, [])
    else:
        job = {
            "name": "playwright-shard (2)",
            "run_attempt": 2 if status == "stale" else 1,
            "created_at": "2026-12-29T16:20:04Z",
            "started_at": "2026-12-29T16:20:16Z",
        }
        records = [job]
        if status == "reused":
            records.append(
                {**job, "run_attempt": 2, "created_at": "2026-12-29T16:50:00Z"}
            )
        _write_json(jobs, records)
    output = tmp_path / "combined"
    summary = tmp_path / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(summary))
    result = _run(
        "combine",
        "--plan",
        plan,
        "--inputs",
        inputs,
        "--output",
        output,
        "--jobs",
        jobs,
    )
    assert result.returncode == (0 if status in {"success", "reused"} else 1), (
        result.stdout
    )
    assert (output / "test-results" / "snapshot-updates" / "1.png").exists()
    assert (output / "test-results" / "snapshot-updates" / "2.png").exists() == (
        status not in {"missing", "stale", "stale_no_jobs"}
    )
    assert (output / "test-results" / "snapshot-updates" / "3.png").exists() == (
        "3" in payload["shards"] and status != "missing_third"
    )
    if status == "missing_third":
        assert "Shard 3 did not report test statistics" in result.stdout
    stats = json.loads((output / "test-stats.json").read_text(encoding="utf-8"))
    assert (output / "test-results" / "test-stats.json").read_bytes() == (
        output / "test-stats.json"
    ).read_bytes()
    assert stats["summary"]["exit_status"] == result.returncode
    assert stats["rerun_details"][0]["rerun_count"] == 1
    assert stats["failed_tests"] == (
        [{"nodeid": "b_test.py::test_b[webkit]", "browser": "webkit", "shard": "2"}]
        if status == "failed"
        else []
    )
    assert ("12.0 s" in summary.read_text(encoding="utf-8")) == (
        status != "stale_no_jobs"
    )


def test_combine_preserves_dashboard_statistics(tmp_path: Path, plan: Path) -> None:
    """Preserve test statistics and metadata in the combined report."""
    payload = json.loads(plan.read_text(encoding="utf-8"))
    inputs = tmp_path / "results"
    for shard, test_durations in (("1", [1, 2]), ("2", [3, 100])):
        test_ids = payload["shards"][shard]["collected_test_ids"]
        duration = max(test_durations)
        _write_json(
            inputs / f"playwright-shard-{shard}" / "test-stats.json",
            {
                "summary": {"exit_status": 0, "total_tests": len(test_ids)},
                "duration": {
                    "session_duration_seconds": duration + 5,
                    "total_test_time_seconds": sum(test_durations),
                    "total_setup_time_seconds": 4,
                    "total_teardown_time_seconds": 1,
                },
                "collected_test_ids": test_ids,
                "test_durations_seconds": test_durations,
                "slowest_tests": [
                    {"nodeid": test_ids[-1], "duration_seconds": duration}
                ],
                "memory": {
                    "main_process_rss_mb": 10,
                    "workers_rss_mb": 20,
                    "total_rss_mb": 30,
                },
                "snapshots": {"total_snapshots": 12},
                "timestamp": f"2026-12-29T18:56:0{shard}Z",
                "xdist_workers": {
                    "per_worker": {
                        "gw0": {
                            "test_count": len(test_ids),
                            "total_runtime_seconds": duration,
                            "memory_mb": 20,
                        }
                    }
                },
            },
        )

    output = tmp_path / "combined"
    result = _run("combine", "--plan", plan, "--inputs", inputs, "--output", output)
    assert result.returncode == 0, result.stderr
    stats = json.loads((output / "test-stats.json").read_text(encoding="utf-8"))
    assert stats["duration"] == {
        "session_duration_seconds": 105,
        "total_test_time_seconds": 106,
        "total_setup_time_seconds": 8,
        "total_teardown_time_seconds": 2,
        "mean_duration_seconds": 26.5,
        "median_duration_seconds": 2.5,
        "min_duration_seconds": 1,
        "max_duration_seconds": 100,
        "mean_setup_duration_seconds": 2,
        "mean_teardown_duration_seconds": 0.5,
    }
    assert stats["memory"]["total_rss_mb"] == 60
    assert stats["snapshots"] == {"total_snapshots": 12}
    assert stats["timestamp"] == "2026-12-29T18:56:02Z"
    assert set(stats["xdist_workers"]["per_worker"]) == {"shard-1/gw0", "shard-2/gw0"}
    assert stats["xdist_workers"]["aggregate"]["avg_runtime_seconds"] == 51
    assert [test["duration_seconds"] for test in stats["slowest_tests"]] == [100, 2]
