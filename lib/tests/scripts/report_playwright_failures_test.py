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
import os
import shlex
import subprocess
import sys
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import pytest

_ROOT = Path(__file__).resolve().parents[3]
_SCRIPT = _ROOT / "scripts" / "report_playwright_failures.py"
_ARTIFACT_URL = "https://github.com/streamlit/streamlit/actions/runs/12/artifacts/34"


def _run(report: Path, summary_path: Path | None = None) -> str:
    env = os.environ.copy()
    if summary_path is not None:
        env["GITHUB_STEP_SUMMARY"] = str(summary_path)
    else:
        env.pop("GITHUB_STEP_SUMMARY", None)
    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            str(report),
            "--revision",
            "test-revision",
            "--artifact-url",
            _ARTIFACT_URL,
        ],
        cwd=_ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout


def _reproduction_command(summary: str) -> str:
    return next(
        line.strip()
        for line in summary.splitlines()
        if line.strip().startswith("make playwright-tests ")
    )


def test_reproduction_command_preserves_test_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Send the exact browser and parameter to pytest through Make."""
    report = tmp_path / "test-stats.json"
    nodeid = "st_example_test.py::test_example[webkit-a b's $name]"
    report.write_text(
        json.dumps(
            {"failed_tests": [{"nodeid": nodeid, "browser": "webkit", "shard": "2"}]}
        ),
        encoding="utf-8",
    )
    log = tmp_path / "pytest-arguments"
    fake_uv = tmp_path / "uv"
    fake_uv.write_text(
        '#!/bin/bash\nprintf "%s\\0" "$@" > "$PYTEST_ARGUMENTS_PATH"\n',
        encoding="utf-8",
    )
    fake_uv.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("PYTEST_ARGUMENTS_PATH", str(log))
    summary = _run(report)
    assert "Shard 2, webkit" in summary
    assert "`test-revision`" in summary
    assert "git fetch https://github.com/streamlit/streamlit test-revision" in summary
    assert _ARTIFACT_URL in summary
    subprocess.run(
        shlex.split(_reproduction_command(summary)),
        cwd=_ROOT,
        check=True,
        capture_output=True,
    )
    arguments = log.read_text(encoding="utf-8").split("\0")
    assert arguments[arguments.index("--force-reruns") + 1] == "0"
    assert arguments[-2] == nodeid


def test_summary_handles_missing_report(tmp_path: Path) -> None:
    """Keep the artifact link and point to the logs when the report is missing."""
    summary_path = tmp_path / "summary.md"
    summary = _run(tmp_path / "missing-report", summary_path)
    assert summary == summary_path.read_text(encoding="utf-8")
    assert "No failed test IDs are available." in summary
    assert _ARTIFACT_URL in summary
