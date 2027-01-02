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

import importlib.util
import io
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from requests_mock import Mocker

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "update_e2e_snapshots.py"
_RUN_URL = "https://api.github.com/repos/streamlit/streamlit/actions/runs/1234"
_ARTIFACT_URL = (
    "https://api.github.com/repos/streamlit/streamlit/actions/artifacts/5678/zip"
)


@pytest.mark.parametrize(
    "fresh", [False, True], ids=["earlier-attempt", "latest-attempt"]
)
def test_snapshot_update_uses_only_latest_job_results(
    fresh: bool,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    requests_mock: Mocker,
) -> None:
    """Use snapshot results only from the latest Playwright job attempt."""
    spec = importlib.util.spec_from_file_location("update_e2e_snapshots", _SCRIPT)
    assert spec is not None
    assert spec.loader is not None
    updater = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(updater)

    commit = "a" * 40
    monkeypatch.setattr(updater, "get_last_commit_sha", lambda _: commit)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(_SCRIPT),
            "--token",
            "test-token",
            "--run-id",
            "1234",
            "--repo-root",
            str(tmp_path),
        ],
    )
    requests_mock.get(
        f"{_RUN_URL}/artifacts",
        json={
            "artifacts": [
                {
                    "id": 5678,
                    "name": f"playwright_test_results_{commit[:6]}",
                    "created_at": (
                        "2026-12-29T16:30:30Z" if fresh else "2026-12-29T16:10:30Z"
                    ),
                    "archive_download_url": _ARTIFACT_URL,
                }
            ]
        },
    )
    requests_mock.get(
        f"{_RUN_URL}/jobs?filter=latest&per_page=100",
        complete_qs=True,
        json={
            "jobs": [
                {
                    "name": "playwright-e2e-tests",
                    "conclusion": "failure",
                    "run_attempt": 2,
                    "started_at": "2026-12-29T16:30:00Z",
                    "completed_at": "2026-12-29T16:31:00Z",
                }
            ]
        },
    )
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as snapshots:
        snapshots.writestr("snapshot-updates/linux/text.png", b"snapshot")
    artifact = requests_mock.get(_ARTIFACT_URL, content=archive.getvalue())

    snapshot = tmp_path / "e2e_playwright" / "__snapshots__" / "linux" / "text.png"
    if fresh:
        updater.main()
        assert artifact.called
        assert snapshot.read_bytes() == b"snapshot"
    else:
        with pytest.raises(SystemExit) as exit_status:
            updater.main()
        assert exit_status.value.code == 10
        assert not artifact.called
        assert not snapshot.exists()
