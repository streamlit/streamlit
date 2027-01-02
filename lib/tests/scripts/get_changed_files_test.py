# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_REPO = Path(__file__).resolve().parents[3]
_SCRIPT = _REPO / "scripts" / "get_changed_files.py"


def _git(root: Path, *args: str) -> None:
    subprocess.run(
        [
            "git",
            "-c",
            "core.hooksPath=/dev/null",
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.com",
            "-c",
            "commit.gpgsign=false",
            *args,
        ],
        cwd=root,
        capture_output=True,
        check=True,
    )


def test_check_reports_uv_failure(tmp_path: Path) -> None:
    """Return an error when uv cannot start the check runner."""
    uv = tmp_path / "uv"
    uv.write_text("#!/bin/sh\necho 'uv failed' >&2\nexit 42\n", encoding="utf-8")
    uv.chmod(0o755)

    result = subprocess.run(
        ["make", "check"],
        cwd=_REPO,
        env={**os.environ, "PATH": f"{tmp_path}{os.pathsep}{os.environ['PATH']}"},
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "uv failed" in result.stderr
    assert "passed" not in result.stdout


def test_base_selects_only_changes_since_branch_split(tmp_path: Path) -> None:
    """Include a committed change and an untracked file after the given base."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    script = scripts / _SCRIPT.name
    shutil.copyfile(_SCRIPT, script)

    base_file = tmp_path / "base_only.py"
    base_file.touch()
    _git(tmp_path, "init", "-b", "base")
    _git(tmp_path, "add", "scripts", str(base_file))
    _git(tmp_path, "commit", "-m", "Base")
    _git(tmp_path, "switch", "-c", "change")
    tracked = tmp_path / "changed.py"
    tracked.touch()
    _git(tmp_path, "add", "--", str(tracked))
    _git(tmp_path, "commit", "-m", "Change")
    _git(tmp_path, "switch", "base")
    base_file.write_text("base = 1\n", encoding="utf-8")
    _git(tmp_path, "commit", "-am", "Advance base")
    _git(tmp_path, "switch", "change")
    (tmp_path / "untracked.py").touch()

    result = subprocess.run(
        [sys.executable, str(script), "--all", "--base-branch", "base"],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout.split() == ["changed.py", "untracked.py"]


@pytest.mark.parametrize("git_missing", [False, True])
def test_changed_files_reports_git_failure(tmp_path: Path, git_missing: bool) -> None:
    """Return an error if Git fails or the base does not exist."""
    env = os.environ.copy()
    if git_missing:
        env["PATH"] = str(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "--all",
            "--base-branch",
            "missing-local-check-test-ref",
        ],
        cwd=_REPO,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode != 0
    assert "Could not find changed files" in result.stderr


@pytest.mark.skipif(
    shutil.which("ruff") is None or shutil.which("make") is None,
    reason="Requires Ruff and Make",
)
def test_check_announces_and_applies_format_fixes(tmp_path: Path) -> None:
    """Apply fixes only to files that change since the selected base."""
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    shutil.copyfile(_SCRIPT, scripts / _SCRIPT.name)
    shutil.copyfile(_REPO / "Makefile", tmp_path / "Makefile")

    unchanged = tmp_path / "unchanged.py"
    unchanged.write_bytes(b"result=1\n")
    _git(tmp_path, "init")
    _git(tmp_path, "add", "--all")
    _git(tmp_path, "commit", "-m", "Base")

    changed = tmp_path / "changed.py"
    changed.write_bytes(b"result=2\n")
    _git(tmp_path, "add", "--", changed.name)
    _git(tmp_path, "commit", "-m", "Change")

    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    uv = bin_dir / "uv"
    uv.write_text(
        """#!/bin/sh
test "$1" = run || exit 2
shift
case "$1" in
    python) shift; exec "$CHECK_PYTHON" "$@" ;;
    ruff) exec "$@" ;;
    ty|pre-commit) exit 0 ;;
    *) exit 2 ;;
esac
""",
        encoding="utf-8",
    )
    uv.chmod(0o755)

    result = subprocess.run(
        ["make", "check", "BASE=HEAD^", "FAST_CHECK=true"],
        cwd=tmp_path,
        env={
            **os.environ,
            "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}",
            "CHECK_PYTHON": sys.executable,
        },
        capture_output=True,
        text=True,
        check=True,
    )

    assert "Applying automatic fixes" in result.stdout
    assert "Python: apply formatting (Ruff)" in result.stdout
    assert "All checks passed after automatic fixes" in result.stdout
    assert changed.read_bytes() == b"result = 2\n"
    assert unchanged.read_bytes() == b"result=1\n"
