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

import importlib.util
import inspect
import subprocess
import sys
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from typing import TYPE_CHECKING
from unittest.mock import MagicMock

import pytest
from PIL import Image

if TYPE_CHECKING:
    from types import ModuleType

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "run_e2e_test.py"


@pytest.fixture
def runner(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    spec = importlib.util.spec_from_file_location("run_e2e_test", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    monkeypatch.setattr(script, "_ROOT", tmp_path)
    monkeypatch.setattr(script, "_E2E", tmp_path / "e2e_playwright")
    monkeypatch.setattr(script, "_STATIC", tmp_path / "static")
    return script


def test_rebuilds_after_frontend_input_changes(
    runner: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Reuse the build until an input or build mode changes."""
    monkeypatch.setenv("ANALYZE_BUNDLE", "1")
    app = tmp_path / "frontend" / "app"
    source = app / "src" / "source.ts"
    source.parent.mkdir(parents=True)
    source.write_text("old source", encoding="utf-8")
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    steps: list[str] = []
    build_log = tmp_path / "build.log"

    def build(command: list[str], **_kwargs: object) -> None:
        if command[0] == "yarn":
            steps.append(command[1])
        else:
            steps.append(command[-1])
            runner._STATIC.mkdir(exist_ok=True)
            (runner._STATIC / "index.html").touch()
            (app / "bundle-analysis.json").touch()
            (app / "bundle-analysis.html").touch()

    monkeypatch.setattr(
        runner,
        "subprocess",
        SimpleNamespace(
            run=build, check_output=subprocess.check_output, STDOUT=subprocess.STDOUT
        ),
    )
    runner._prepare_frontend("fast", build_log)
    for filename in ("source.test.ts", "README.md"):
        (source.parent / filename).write_text("test or documentation", encoding="utf-8")
        runner._prepare_frontend("fast", build_log)
    assert steps == ["install", "frontend-fast"]

    source.write_text("new source", encoding="utf-8")
    runner._prepare_frontend("fast", build_log)
    runner._prepare_frontend("profiler", build_log)

    assert steps == [
        "install",
        "frontend-fast",
        "install",
        "frontend-fast",
        "install",
        "frontend-with-profiler",
    ]


@pytest.mark.parametrize("name", ["IS_PROFILER_BUILD", "OVERRIDE_PUBLIC_PATH"])
def test_frontend_build_flags_change_fingerprint(
    runner: ModuleType, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """Invalidate the build when a frontend build flag changes."""
    subprocess.run(["git", "init", "--quiet"], cwd=tmp_path, check=True)
    monkeypatch.delenv(name, raising=False)
    original = runner._frontend_fingerprint()

    monkeypatch.setenv(name, "1")
    assert runner._frontend_fingerprint() != original

    monkeypatch.delenv(name)
    assert runner._frontend_fingerprint() == original


@pytest.mark.parametrize("legacy", [False, True])
def test_focused_runs_preserve_results_and_pytest_status(
    runner: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    legacy: bool,
) -> None:
    """Keep each run's results and preserve its pytest exit status."""
    test_file = runner._E2E / "load_testing" / "test_load.py"
    test_file.parent.mkdir(parents=True)
    test_file.touch()
    monkeypatch.setattr(runner.sys, "platform", "linux")
    selector = "load_testing/test_load.py::test_load"
    browser = "firefox" if legacy else "webkit"
    if legacy:
        monkeypatch.delenv("TEST", raising=False)
        monkeypatch.delenv("E2E_BROWSER", raising=False)
        monkeypatch.setenv(
            "E2E_TEST_SELECTORS", f"e2e_playwright/{selector} --browser {browser}"
        )
    else:
        selector += "[with a space]"
        monkeypatch.setenv("TEST", f"e2e_playwright/{selector}")
        monkeypatch.setenv("E2E_BROWSER", browser)
    monkeypatch.delenv("PYTEST_ADDOPTS", raising=False)
    monkeypatch.delenv("STREAMLIT_E2E_EXTERNAL_APP_URL", raising=False)
    builds: list[str] = []
    outputs: list[Path] = []

    def run(command: list[str], _env: dict[str, str]) -> int:
        assert selector in command
        assert "--snapshot-preview" in command
        assert command[command.index("--browser") + 1] == browser
        output = Path(command[command.index("--output") + 1])
        stats = Path(command[command.index("--stats-output") + 1])
        (output / "snapshot-updates" / "linux").mkdir(parents=True)
        (output / "snapshot-tests-failures" / "linux").mkdir(parents=True)
        stats.touch()
        outputs.append(output)
        return 5

    def prepare_frontend(mode: str, _log: Path) -> None:
        builds.append(mode)

    monkeypatch.setattr(runner, "_prepare_frontend", prepare_frontend)
    monkeypatch.setattr(runner, "_run_pytest", run)
    assert runner._run_tests("linux") == 5
    assert runner._run_tests("linux") == 5

    assert builds == ["profiler", "profiler"]
    assert outputs[0] != outputs[1]
    assert all(output.is_dir() for output in outputs)
    assert all((output.parent / "test-stats.json").is_file() for output in outputs)
    report = capsys.readouterr().out
    assert f"Snapshot candidates: {outputs[1] / 'snapshot-updates'}" in report
    assert f"Snapshot differences: {outputs[1] / 'snapshot-tests-failures'}" in report


def test_snapshot_preview_preserves_baselines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Write candidates and report failures without editing the baseline."""
    monkeypatch.syspath_prepend(_SCRIPT.parents[1])
    conftest = importlib.import_module("e2e_playwright.conftest")
    monkeypatch.setattr(conftest, "get_git_root", lambda: tmp_path)

    snapshot_path = Path(sys.platform) / "snapshot_preview_test"
    baseline = tmp_path / "e2e_playwright" / "__snapshots__" / snapshot_path
    baseline.mkdir(parents=True)
    existing = baseline / "existing.png"
    Image.new("RGB", (2, 2), "black").save(existing)
    original = existing.read_bytes()
    with BytesIO() as buffer:
        Image.new("RGB", (2, 2), "white").save(buffer, format="PNG")
        screenshot = buffer.getvalue()

    element = MagicMock()
    element.screenshot.return_value = screenshot
    request = SimpleNamespace(
        module=SimpleNamespace(__name__="snapshot_preview_test"),
        node=SimpleNamespace(
            name="test_preview",
            originalname="test_preview",
            get_closest_marker=lambda _name: None,
        ),
    )
    options = MagicMock()
    options.getoption.side_effect = {"--snapshot-preview": True}.get
    output = tmp_path / "results"
    fixture = inspect.unwrap(conftest.assert_snapshot)(request, output, options)
    compare = next(fixture)
    compare(element, name="missing")
    compare(element, name="existing")

    with pytest.raises(
        pytest.fail.Exception, match="Missing snapshot for missing"
    ) as error:
        next(fixture)

    assert "Snapshot mismatch for existing" in str(error.value)
    assert not (baseline / "missing.png").exists()
    assert existing.read_bytes() == original
    candidates = output / "snapshot-updates" / snapshot_path
    assert (candidates / "missing.png").read_bytes() == screenshot
    assert (candidates / "existing.png").read_bytes() == screenshot


def test_pytest_can_finish_after_an_interrupt(
    runner: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Wait for pytest to finish teardown after Ctrl+C."""
    popen = MagicMock()
    process = popen.return_value.__enter__.return_value
    process.wait.side_effect = [KeyboardInterrupt, 2]
    monkeypatch.setattr(runner.subprocess, "Popen", popen)

    assert runner._run_pytest(["pytest"], {}) == 2
    assert process.wait.call_count == 2
    process.kill.assert_not_called()
