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

"""Plan Playwright shards and combine their GitHub Actions artifacts."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from operator import itemgetter
from pathlib import Path, PurePosixPath
from statistics import mean, median
from typing import Any, Final

_HISTORY_SIZE: Final = 10
_LEGACY_PROFILE: Final = "ubuntu-latest-64-cores/xdist-auto/chromium-firefox-webkit"
_STATS_ARTIFACT: Final = "playwright_test_stats"
_STATS_FILE: Final = "test-stats.json"
_ATTEMPT_FILE: Final = "run-attempt.txt"
_SHARD_JOB_PREFIX: Final = "playwright-shard"


def _read_json_object(path: Path) -> dict[str, Any] | None:
    try:
        result = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return result if isinstance(result, dict) else None


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _gh(*args: str) -> str | None:
    try:
        result = subprocess.run(
            ["gh", *args],
            capture_output=True,
            check=False,
            text=True,
            timeout=15,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def _download_stats(
    repository: str, profile: str, history: Path, run_id: str
) -> tuple[str, dict[str, Any]] | None:
    directory = history / run_id
    if (
        _gh(
            "run",
            "download",
            run_id,
            "-R",
            repository,
            "-n",
            _STATS_ARTIFACT,
            "-D",
            str(directory),
        )
        is None
    ):
        return None
    stats = _read_json_object(directory / _STATS_FILE)
    if not stats or not stats.get("test_modules"):
        return None
    if stats.get("profile") == profile:
        return run_id, stats
    # The unsharded job used the same browsers and xdist settings. Verify the
    # runner label before using its call-only timings to seed a new plan.
    if "profile" not in stats and profile == _LEGACY_PROFILE:
        labels = _gh(
            "api",
            f"repos/{repository}/actions/runs/{run_id}/jobs",
            "--jq",
            '.jobs[] | select(.name == "playwright-e2e-tests") | .labels[]',
        )
        if labels and profile.split("/", 1)[0] in labels.splitlines():
            return run_id, stats
    return None


def _load_remote_history(profile: str) -> list[tuple[str, dict[str, Any]]]:
    repository = os.environ.get("GITHUB_REPOSITORY")
    if not repository or not os.environ.get("GH_TOKEN"):
        return []
    run_ids = _gh(
        "api",
        f"repos/{repository}/actions/workflows/playwright.yml/runs"
        f"?branch=develop&event=push&status=success&per_page={2 * _HISTORY_SIZE}",
        "--jq",
        '.workflow_runs[] | select(.head_branch == "develop" and .event == "push" and .conclusion == "success") | .id',
    )
    if not run_ids:
        return []

    results: list[tuple[str, dict[str, Any]]] = []
    candidates = run_ids.splitlines()
    with (
        tempfile.TemporaryDirectory() as temporary_directory,
        ThreadPoolExecutor(max_workers=5) as executor,
    ):
        history = Path(temporary_directory)
        for index in range(0, len(candidates), _HISTORY_SIZE):
            pending = [
                executor.submit(_download_stats, repository, profile, history, run_id)
                for run_id in candidates[index : index + _HISTORY_SIZE]
            ]
            results.extend(result for job in pending if (result := job.result()))
            if len(results) >= _HISTORY_SIZE:
                break
    return results[:_HISTORY_SIZE]


def _load_local_history(
    directory: Path, profile: str
) -> list[tuple[str, dict[str, Any]]]:
    history = []
    run_ids = sorted(
        (
            path.name
            for path in directory.iterdir()
            if path.name.isascii() and path.name.isdecimal()
        ),
        key=int,
        reverse=True,
    )
    for run_id in run_ids:
        stats = _read_json_object(directory / run_id / _STATS_FILE)
        # Local files come from the caller. Allow legacy artifacts from the
        # previous equivalent runner configuration for local comparisons.
        if (
            stats
            and stats.get("profile", _LEGACY_PROFILE) == profile
            and stats.get("test_modules")
        ):
            history.append((run_id, stats))
        if len(history) == _HISTORY_SIZE:
            break
    return history


def _group_collection(collection: Path) -> dict[str, list[str]]:
    files = defaultdict(list)
    seen = set()
    for nodeid in collection.read_text(encoding="utf-8").splitlines():
        filename, delimiter, test_name = nodeid.partition("::")
        if not delimiter or not filename.endswith(".py"):
            continue
        path = PurePosixPath(filename)
        if path.is_absolute() or ".." in path.parts or not test_name:
            raise ValueError(f"Invalid collected test ID: {nodeid}")
        if nodeid in seen:
            raise ValueError(f"Duplicate collected test ID: {nodeid}")
        seen.add(nodeid)
        files[filename].append(nodeid)

    return dict(files)


def _estimate_work(
    files: dict[str, list[str]], history: list[tuple[str, dict[str, Any]]]
) -> tuple[dict[str, float], str]:
    fixture_inclusive = defaultdict(list)
    call_only = defaultdict(list)
    for _, stats in history:
        for entry in stats["test_modules"]:
            filename = entry["module"]
            if filename not in files or entry["test_count"] <= 0:
                continue
            count = entry["test_count"]
            duration = entry["total_duration_seconds"]
            if "total_fixture_duration_seconds" in entry:
                fixture_inclusive[filename].append(
                    (duration + entry["total_fixture_duration_seconds"], count)
                )
            else:
                call_only[filename].append((duration, count))

    # Prefer measurements that include fixture time for each file.
    samples = call_only | fixture_inclusive
    if not samples:
        return {filename: float(len(ids)) for filename, ids in files.items()}, "cases"

    seconds_per_case = median(
        median(seconds / count for seconds, count in measurements)
        for measurements in samples.values()
    )
    estimates = {
        filename: len(ids) * seconds_per_case for filename, ids in files.items()
    }
    estimates.update(
        (filename, median(seconds for seconds, _ in measurements))
        for filename, measurements in samples.items()
    )
    return estimates, "seconds"


def _write_plan(args: argparse.Namespace) -> None:
    files = _group_collection(args.collection)
    if len(files) < args.shards:
        raise ValueError(f"The suite needs at least {args.shards} test files.")
    shard_ids = [str(number) for number in range(1, args.shards + 1)]
    history = (
        _load_local_history(args.history, args.profile)
        if args.history
        else _load_remote_history(args.profile)
    )
    estimates, unit = _estimate_work(files, history)
    args.output.mkdir(parents=True, exist_ok=True)
    totals = dict.fromkeys(shard_ids, 0.0)
    assignments: dict[str, list[str]] = {shard: [] for shard in shard_ids}
    for filename in sorted(files, key=lambda name: (-estimates[name], name)):
        shard = min(
            shard_ids, key=lambda key: (totals[key], len(assignments[key]), key)
        )
        assignments[shard].append(filename)
        totals[shard] += estimates[filename]

    shards = {}
    for shard, assignment in assignments.items():
        filenames = sorted(assignment)
        (args.output / f"shard-{shard}.txt").write_text(
            "".join(f"./{filename}\n" for filename in filenames), encoding="utf-8"
        )
        shards[shard] = {
            "files": filenames,
            "collected_test_ids": sorted(
                nodeid for filename in filenames for nodeid in files[filename]
            ),
            "estimated_work": round(totals[shard], 2),
        }
    _write_json(
        args.output / "plan.json",
        {
            "revision": args.revision,
            "profile": args.profile,
            "source_run_ids": [run_id for run_id, _ in history],
            "estimate_unit": unit,
            "shards": shards,
            "recent_shard_durations": [
                stats["shard_durations"]
                for _, stats in history
                if len(stats.get("shard_durations", [])) == args.shards
            ][:_HISTORY_SIZE],
        },
    )
    print(f"Planned {len(files)} files using {len(history)} timing artifacts.")


def _copy_shard_results(source: Path, output: Path, shard: str) -> None:
    for path in source.iterdir():
        if path.name in {_STATS_FILE, _ATTEMPT_FILE}:
            continue

        # The snapshot updater reads snapshot-updates at the artifact root.
        # Keep other diagnostics under the shard ID so names cannot collide.
        destination = (
            output / path.name
            if path.name == "snapshot-updates"
            else output / f"shard-{shard}" / path.name
        )
        if path.is_dir():
            shutil.copytree(path, destination, dirs_exist_ok=True)
        else:
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)


def _read_jobs(jobs: Path | None) -> dict[str, dict[str, Any]]:
    if jobs is None:
        return {}

    try:
        records = json.loads(jobs.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(records, list):
        return {}

    latest: dict[str, dict[str, Any]] = {}
    for job in records:
        # GitHub copies reused jobs into the new attempt. It gives each copy a
        # new creation time and keeps the start time of the original execution.
        started_at = job.get("started_at")
        created_at = job.get("created_at")
        if started_at and created_at and started_at < created_at:
            continue
        name = job["name"]
        if job.get("run_attempt", 0) >= latest.get(name, {}).get("run_attempt", 0):
            latest[name] = job
    return latest


def _queue_time(job: dict[str, Any]) -> float | None:
    start = job.get("started_at")
    created = job.get("created_at")
    if not start or not created:
        return None
    return (
        datetime.fromisoformat(start) - datetime.fromisoformat(created)
    ).total_seconds()


def _merge_worker_stats(results: dict[str, dict[str, Any]]) -> dict[str, Any]:
    per_worker = {
        f"shard-{shard}/{worker}": data
        for shard, stats in results.items()
        for worker, data in stats.get("xdist_workers", {}).get("per_worker", {}).items()
    }
    if not per_worker:
        return {}

    counts = [worker["test_count"] for worker in per_worker.values()]
    runtimes = [worker["total_runtime_seconds"] for worker in per_worker.values()]
    memories = [
        worker["memory_mb"] for worker in per_worker.values() if worker["memory_mb"] > 0
    ]
    return {
        "worker_count": len(per_worker),
        "per_worker": per_worker,
        "aggregate": {
            "min_tests_per_worker": min(counts),
            "max_tests_per_worker": max(counts),
            "avg_tests_per_worker": mean(counts),
            "min_runtime_seconds": min(runtimes),
            "max_runtime_seconds": max(runtimes),
            "avg_runtime_seconds": mean(runtimes),
            "total_runtime_seconds": sum(runtimes),
            "min_memory_mb": min(memories, default=0.0),
            "max_memory_mb": max(memories, default=0.0),
            "avg_memory_mb": mean(memories) if memories else 0.0,
            "total_memory_mb": sum(memories),
        },
    }


def _merge_stats(
    plan: dict[str, Any],
    results: dict[str, dict[str, Any]],
    *,
    failed: bool,
) -> dict[str, Any]:
    summary: Counter[str] = Counter()
    browser_breakdown: defaultdict[str, Counter[str]] = defaultdict(Counter)
    durations = []
    test_durations = []
    test_modules = []
    rerun_details = []

    for stats in results.values():
        summary.update(stats["summary"])
        for browser, outcomes in stats.get("browser_breakdown", {}).items():
            browser_breakdown[browser].update(outcomes)
        durations.append(stats["duration"])
        test_durations.extend(stats.get("test_durations_seconds", []))
        test_modules.extend(stats.get("test_modules", []))
        rerun_details.extend(stats.get("rerun_details", []))

    totals = {
        key: sum(duration.get(key, 0) for duration in durations)
        for key in (
            "total_test_time_seconds",
            "total_setup_time_seconds",
            "total_teardown_time_seconds",
        )
    }
    shard_durations = [duration["session_duration_seconds"] for duration in durations]
    # The shards run in parallel. Use the longest pytest session.
    totals["session_duration_seconds"] = max(shard_durations, default=0)
    count = len(test_durations)
    totals.update(
        mean_duration_seconds=mean(test_durations) if count else None,
        median_duration_seconds=median(test_durations) if count else None,
        min_duration_seconds=min(test_durations, default=None),
        max_duration_seconds=max(test_durations, default=None),
        mean_setup_duration_seconds=(totals["total_setup_time_seconds"] / count)
        if count
        else None,
        mean_teardown_duration_seconds=(totals["total_teardown_time_seconds"] / count)
        if count
        else None,
    )
    memory = {
        key: sum(stats.get("memory", {}).get(key, 0) for stats in results.values())
        for key in ("main_process_rss_mb", "workers_rss_mb", "total_rss_mb")
    }
    slowest = {
        name: sorted(
            (test for stats in results.values() for test in stats.get(name, [])),
            key=itemgetter(duration_key),
            reverse=True,
        )[:10]
        for name, duration_key in (
            ("slowest_tests", "duration_seconds"),
            ("slowest_setup", "setup_duration_seconds"),
            ("slowest_teardown", "teardown_duration_seconds"),
        )
    }
    summary["exit_status"] = int(failed)
    # All shards use the same checkout and snapshot set.
    first_stats = next(iter(results.values()), {})

    return {
        "schema_version": "2.0",
        "profile": plan["profile"],
        "summary": dict(summary),
        "duration": totals,
        "browser_breakdown": dict(browser_breakdown),
        **slowest,
        "test_modules": sorted(test_modules, key=itemgetter("module")),
        "rerun_details": rerun_details,
        "failed_tests": [
            {**test, "shard": shard}
            for shard, stats in results.items()
            for test in stats.get("failed_tests", [])
        ],
        "environment": first_stats.get("environment", {}),
        "xdist_workers": _merge_worker_stats(results),
        "memory": memory,
        "snapshots": first_stats.get("snapshots", {}),
        "timestamp": max(
            (stats.get("timestamp", "") for stats in results.values()), default=""
        ),
        "shard_durations": shard_durations,
    }


def _write_summary(
    plan: dict[str, Any],
    results: dict[str, dict[str, Any]],
    jobs: dict[str, dict[str, Any]],
    errors: list[str],
) -> None:
    rows = [
        "## Playwright shards",
        "",
        "| Shard | Estimated work | Pytest time | Queue time | Retries |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for shard, assignment in plan["shards"].items():
        stats = results.get(shard)
        duration = (
            f"{stats['duration']['session_duration_seconds']:.1f} s" if stats else "—"
        )
        retries = str(stats["summary"].get("total_reruns", 0)) if stats else "—"
        queue = _queue_time(jobs.get(f"{_SHARD_JOB_PREFIX} ({shard})", {}))
        queued = f"{queue:.1f} s" if queue is not None else "—"
        rows.append(
            f"| {shard} | {assignment['estimated_work']:.1f} {plan['estimate_unit']} "
            f"| {duration} | {queued} | {retries} |"
        )
    if errors:
        rows.extend(("", *(f"- {error}" for error in errors)))

    recent_durations = plan.get("recent_shard_durations", [])
    if (
        not errors
        and os.environ.get("GITHUB_REF") == "refs/heads/develop"
        and os.environ.get("GITHUB_EVENT_NAME") == "push"
    ):
        recent_durations = [
            [
                stats["duration"]["session_duration_seconds"]
                for stats in results.values()
            ],
            *recent_durations,
        ]
    durations = recent_durations[:5]
    if (
        len(durations) == 5
        and sum(max(times) > 1.2 * min(times) for times in durations) >= 3
    ):
        rows.extend(
            (
                "",
                (
                    "The slowest shard took over 20% longer than the fastest in at least "
                    "three of the last five comparable develop runs."
                ),
            )
        )

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    output = "\n".join(rows) + "\n"
    if summary_path:
        with Path(summary_path).open("a", encoding="utf-8") as summary_file:
            summary_file.write(output)
    else:
        print(output)


def _combine(args: argparse.Namespace) -> int:
    plan = _read_json_object(args.plan)
    if not plan:
        raise ValueError("The shard plan is missing or unreadable.")

    errors = []
    results = {}
    collected: set[str] = set()
    jobs = _read_jobs(args.jobs)
    # If a rerun failed, only use an earlier artifact when the jobs API confirms
    # that its shard did not run again.
    current_attempt = (
        os.environ.get("GITHUB_RUN_ATTEMPT")
        if os.environ.get("SHARD_RESULT") == "failure"
        else None
    )
    diagnostics = args.output / "test-results"
    diagnostics.mkdir(parents=True, exist_ok=True)
    for shard, assignment in plan["shards"].items():
        directory = args.inputs / f"playwright-shard-{shard}"
        attempt = jobs.get(f"{_SHARD_JOB_PREFIX} ({shard})", {}).get("run_attempt")
        expected_attempt = str(attempt) if attempt is not None else current_attempt
        marker = directory / _ATTEMPT_FILE
        if (
            expected_attempt is not None
            and marker.is_file()
            and marker.read_text(encoding="utf-8").strip() != expected_attempt
        ):
            errors.append(f"Shard {shard} only has results from a previous attempt.")
            continue
        if directory.is_dir():
            _copy_shard_results(directory, diagnostics, shard)
        stats = _read_json_object(directory / _STATS_FILE)
        if not stats or "summary" not in stats or "duration" not in stats:
            errors.append(f"Shard {shard} did not report test statistics.")
            continue

        results[shard] = stats
        expected = Counter(assignment["collected_test_ids"])
        actual = Counter(stats.get("collected_test_ids", []))
        if actual != expected:
            errors.append(
                f"Shard {shard} has {sum((expected - actual).values())} missing "
                f"and {sum((actual - expected).values())} unexpected test IDs."
            )
        if collected.intersection(actual):
            errors.append(f"Shard {shard} repeats test IDs from another shard.")
        collected.update(actual)
        if stats["summary"]["exit_status"] != 0:
            errors.append(f"Shard {shard} reported a pytest failure.")

    stats_path = args.output / _STATS_FILE
    _write_json(stats_path, _merge_stats(plan, results, failed=bool(errors)))
    # Always replace the combined results artifact on a rerun, including when
    # no shard reports a snapshot mismatch on the latest attempt.
    shutil.copy2(stats_path, diagnostics / _STATS_FILE)
    _write_summary(plan, results, jobs, errors)
    for error in errors:
        print(f"::error::{error}")
    return int(bool(errors))


def main() -> int:
    """Run the selected shard command."""
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    plan = commands.add_parser("plan", help="Assign Playwright test files to shards.")
    plan.add_argument("--collection", type=Path, required=True)
    plan.add_argument("--output", type=Path, required=True)
    plan.add_argument("--revision", required=True)
    plan.add_argument("--profile", required=True)
    plan.add_argument("--shards", type=int, choices=(2, 3), default=2)
    plan.add_argument("--history", type=Path)

    combine = commands.add_parser("combine", help="Validate and merge shard results.")
    combine.add_argument("--plan", type=Path, required=True)
    combine.add_argument("--inputs", type=Path, required=True)
    combine.add_argument("--output", type=Path, required=True)
    combine.add_argument("--jobs", type=Path)

    args = parser.parse_args()
    if args.command == "plan":
        _write_plan(args)
        return 0
    return _combine(args)


if __name__ == "__main__":
    raise SystemExit(main())
