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
import runpy
import socket
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from threading import Thread

import pytest

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "debug_session.py"


@pytest.mark.skipif(
    sys.platform == "win32", reason="The debug command uses Unix process groups."
)
@pytest.mark.parametrize(
    "startup_message",
    ["Uvicorn server started on", "Starting uvicorn runner on"],
)
def test_vite_start_failure_does_not_report_ready(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, startup_message: str
) -> None:
    """Find the backend port and stop the backend if Vite exits."""
    app = tmp_path / "app.py"
    app.touch()
    # Start a small backend so the test can verify cleanup after Vite fails.
    (tmp_path / "streamlit.py").write_text(
        f"""
import signal
from http.server import BaseHTTPRequestHandler, HTTPServer

# Let the fake backend stop if the test terminates the runner.
signal.alarm(30)

class Backend(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")

with HTTPServer(("127.0.0.1", 0), Backend) as server:
    print({startup_message!r} + f" 127.0.0.1:{{server.server_port}}", flush=True)
    server.serve_forever()
""",
        encoding="utf-8",
    )

    # Skip the dependency build and make the Vite command fail during startup.
    dependencies = tmp_path / "frontend/utils/dist"
    dependencies.mkdir(parents=True)
    (dependencies / "streamlit-utils.es.js").touch()
    yarn = tmp_path / "yarn"
    yarn.write_text(
        "#!/bin/sh\n"
        'test "$NO_COLOR" = 1 && test -z "${FORCE_COLOR+x}" || exit 8\n'
        "exit 7\n",
        encoding="utf-8",
    )
    yarn.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.delenv("VITE_PORT", raising=False)
    monkeypatch.delenv("STREAMLIT_SERVER_PORT", raising=False)
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("FORCE_COLOR", "1")

    result = subprocess.run(
        [sys.executable, str(_SCRIPT), str(app)],
        cwd=tmp_path,
        capture_output=True,
        check=False,
        text=True,
        timeout=10,
    )

    assert result.returncode != 0
    assert "App URL" not in result.stdout
    record = tmp_path / "work-tmp/debug/latest/session.json"
    state = json.loads(record.read_text(encoding="utf-8"))
    assert state["state"] == "failed"
    assert not state["healthy"]
    assert state["app_url"] is None
    assert "The frontend exited with code 7" in state["error"]
    backend_log = (record.parent / "backend.log").read_text(encoding="utf-8")
    backend_port = int(backend_log.splitlines()[0].rsplit(":", 1)[-1])
    with pytest.raises(ConnectionRefusedError):
        socket.create_connection(("127.0.0.1", backend_port), timeout=1)


def test_proxy_health_rejects_html_response() -> None:
    """Reject an HTML fallback from the frontend proxy."""
    is_healthy = runpy.run_path(str(_SCRIPT))["_is_healthy"]

    class ViteFallback(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"<html>")

    with HTTPServer(("localhost", 0), ViteFallback) as server:
        responder = Thread(target=server.serve_forever)
        responder.start()
        try:
            assert not is_healthy(server.server_port)
        finally:
            server.shutdown()
            responder.join()
