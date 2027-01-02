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

"""Report Playwright failures and reproduction commands."""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import shlex
from pathlib import Path
from typing import TypedDict

_MAX_FAILURES = 20


class _Failure(TypedDict):
    nodeid: str
    browser: str | None
    shard: str


def _reproduction_command(nodeid: str) -> str:
    # Quote the test ID for the recipe shell and escape dollars for Make.
    selector = shlex.quote(nodeid.replace("$", "$$"))
    args = f"--tracing retain-on-failure --force-reruns 0 -- {selector}"
    return shlex.join(["make", "playwright-tests", f"E2E_TEST_ARGS={args}"])


def _render(failures: list[_Failure], *, revision: str, artifact_url: str) -> str:
    output = ["## Test failures", "", f"Tested revision: `{revision}`", ""]
    if artifact_url:
        output.extend([f"[Download the test results]({artifact_url})", ""])
    if not failures:
        output.append("No failed test IDs are available. Open the failed step logs.")
        return "\n".join(output) + "\n"

    output.extend(
        [
            "Fetch and check out the tested revision before building the frontend.",
            "",
            "```bash",
            f"git fetch https://github.com/streamlit/streamlit {shlex.quote(revision)} &&",
            "git switch --detach FETCH_HEAD &&",
            "make frontend-with-profiler",
            "```",
            "",
        ]
    )
    for test in failures[:_MAX_FAILURES]:
        nodeid = test["nodeid"]
        variant = f"Shard {test['shard']}"
        if browser := test["browser"]:
            variant += f", {browser}"
        output.extend([f"- <code>{html.escape(nodeid)}</code> ({variant})", ""])

        command = _reproduction_command(nodeid)
        # A parameter can contain backticks. Use a fence longer than any of them.
        backticks = re.findall(r"`+", command)
        fence = "`" * max(3, max(map(len, backticks), default=0) + 1)
        output.extend([f"  {fence}bash", f"  {command}", f"  {fence}", ""])

    if (omitted := len(failures) - _MAX_FAILURES) > 0:
        output.append(
            f"See `failed_tests` in the `playwright_test_stats` artifact "
            f"for {omitted} more results."
        )
    return "\n".join(output) + "\n"


def main() -> None:
    """Read the Playwright report and write the job summary."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--revision", required=True)
    parser.add_argument("--artifact-url", default="")
    args = parser.parse_args()

    try:
        stats = json.loads(args.report.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        stats = {}
    failures = stats.get("failed_tests", []) if isinstance(stats, dict) else []
    output = _render(failures, revision=args.revision, artifact_url=args.artifact_url)
    if summary_path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(summary_path).open("a", encoding="utf-8") as summary:
            summary.write(output)
    print(output, end="")


if __name__ == "__main__":
    main()
