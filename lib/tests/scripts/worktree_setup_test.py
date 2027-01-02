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

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_MAKEFILE = Path(__file__).resolve().parents[3] / "Makefile"


@pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("make") is None,
    reason="The cleanup target requires Make and Bash.",
)
def test_clean_preserves_config_and_shared_cache(tmp_path: Path) -> None:
    """Check that cleanup preserves app configuration and shared caches."""
    worktree = tmp_path / "worktree"
    home = tmp_path / "home"
    kept_files = (
        home / ".cache/pre-commit/cache.db",
        worktree / ".streamlit/config.toml",
        worktree / "lib/streamlit/template/.streamlit/config.toml",
    )
    removed_files = (
        worktree / "lib/streamlit/__pycache__/module.pyc",
        worktree / "lib/streamlit/proto/Example_pb2.py",
        worktree / "frontend/lib/dist/example.js",
        worktree / "e2e_playwright/test-results/trace.zip",
    )
    for path in (*kept_files, *removed_files):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    subprocess.run(
        ["make", "-f", str(_MAKEFILE), "clean"],
        cwd=worktree,
        env={**os.environ, "HOME": str(home)},
        check=True,
        capture_output=True,
        timeout=10,
    )

    assert all(path.is_file() for path in kept_files)
    assert all(not path.exists() for path in removed_files)
