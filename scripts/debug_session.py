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

"""Run the Streamlit and Vite processes for make debug."""

from __future__ import annotations

import argparse
import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import suppress
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import FrameType

_RESULT = TypeVar("_RESULT")
_DEBUG_ROOT = Path("work-tmp/debug")
_POLL_INTERVAL = 0.2
_FRONTEND_PORT_PATTERN = re.compile(rb"Local:\s+http://localhost:(\d+)/")
_BACKEND_PORT_PATTERN = re.compile(
    rb"(?:Uvicorn server started on |Starting uvicorn runner on )[^\r\n]+:(\d+)(?:[ \r\n]|$)"
)


def _is_healthy(port: int) -> bool:
    connection = HTTPConnection("localhost", port, timeout=1)
    try:
        connection.request("GET", "/_stcore/health")
        response = connection.getresponse()
        return response.status == HTTPStatus.OK and response.read(3) == b"ok"
    except (OSError, HTTPException):
        return False
    finally:
        connection.close()


def _reserve_frontend_port() -> socket.socket:
    """Hold the frontend port while the backend starts."""
    requested = os.environ.get("VITE_PORT")
    if requested and (not requested.isdecimal() or not 1 <= int(requested) <= 65535):
        raise ValueError("Set VITE_PORT to an integer from 1 to 65535.")

    dualstack = socket.has_dualstack_ipv6()
    host, family = (
        ("::", socket.AF_INET6) if dualstack else ("127.0.0.1", socket.AF_INET)
    )
    for port in [int(requested)] if requested else range(3001, 3101):
        try:
            return socket.create_server(
                (host, port), family=family, dualstack_ipv6=dualstack
            )
        except OSError:
            continue
    if requested:
        raise RuntimeError(f"VITE_PORT {requested} is unavailable.")
    raise RuntimeError("No frontend port is available from 3001 to 3100.")


def _stop_process(process: subprocess.Popen[bytes]) -> None:
    # Signal Yarn and its Vite child together so both stop.
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGTERM)
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        process.poll()
        try:
            os.killpg(process.pid, 0)
        except ProcessLookupError:
            return
        time.sleep(_POLL_INTERVAL)
    with suppress(ProcessLookupError):
        os.killpg(process.pid, signal.SIGKILL)
    with suppress(subprocess.TimeoutExpired):
        process.wait(timeout=1)


def _wait_until(
    condition: Callable[[], _RESULT],
    check_processes: Callable[[], None],
    error: str,
) -> _RESULT:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        check_processes()
        if result := condition():
            check_processes()
            return result
        time.sleep(_POLL_INTERVAL)
    raise RuntimeError(error)


def _ready_backend_port(log: Path) -> int:
    ports = _BACKEND_PORT_PATTERN.findall(log.read_bytes())
    port = int(ports[-1]) if ports else 0
    return port if port and _is_healthy(port) else 0


def _run(app: Path) -> int:
    app = app.absolute()
    if not app.is_file():
        raise ValueError(f"Select a Streamlit app file. Invalid path: {app}")
    if os.environ.get("STREAMLIT_SERVER_PORT"):
        raise ValueError("Unset STREAMLIT_SERVER_PORT before you run make debug.")

    if not Path("frontend/utils/dist/streamlit-utils.es.js").is_file():
        print("Building frontend workspace dependencies...", flush=True)
        subprocess.run(
            [
                "yarn",
                "workspaces",
                "foreach",
                "--all",
                "--exclude",
                "@streamlit/app",
                "--exclude",
                "@streamlit/lib",
                "--topological",
                "--parallel",
                "run",
                "build",
            ],
            cwd="frontend",
            check=True,
        )

    _DEBUG_ROOT.mkdir(parents=True, exist_ok=True)
    app_name = re.sub(r"[^A-Za-z0-9._-]", "_", app.stem[:80])
    prefix = f"{time.strftime('%Y%m%d-%H%M%S')}-{app_name}-"
    directory = Path(tempfile.mkdtemp(prefix=prefix, dir=_DEBUG_ROOT)).resolve()
    logs = {name: directory / f"{name}.log" for name in ("backend", "frontend")}
    for path in logs.values():
        path.touch()

    def write_state(
        state: str,
        *,
        url: str | None = None,
        backend_url: str | None = None,
        error: str | None = None,
    ) -> None:
        record = {
            "session_id": directory.name,
            "state": state,
            "healthy": state == "ready",
            "app_url": url,
            "backend_url": backend_url,
            "backend_log": str(logs["backend"]),
            "frontend_log": str(logs["frontend"]),
            "error": error,
        }
        temporary = directory / "session.tmp"
        temporary.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        temporary.replace(directory / "session.json")

    write_state("starting")
    latest = _DEBUG_ROOT / f".{directory.name}"
    latest.symlink_to(directory.name)
    latest.replace(_DEBUG_ROOT / "latest")
    print(f"Debug session: {directory.name}", flush=True)
    print(f"Session record: {directory / 'session.json'}", flush=True)
    print(f"Backend log: {logs['backend']}", flush=True)
    print(f"Frontend log: {logs['frontend']}", flush=True)

    processes: dict[str, subprocess.Popen[bytes]] = {}
    stop_requested = False

    def start_process(
        name: str,
        command: list[str],
        env: dict[str, str],
        *,
        cwd: str | None = None,
    ) -> None:
        with logs[name].open("wb") as log:
            processes[name] = subprocess.Popen(
                command,
                cwd=cwd,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            )

    def request_stop(_signal: int, _frame: FrameType | None) -> None:
        nonlocal stop_requested
        stop_requested = True

    def check_processes() -> None:
        if stop_requested:
            raise KeyboardInterrupt
        for name, process in processes.items():
            if (status := process.poll()) is not None:
                raise RuntimeError(
                    f"The {name} exited with code {status}. See {logs[name]}."
                )

    for stop_signal in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
        signal.signal(stop_signal, request_stop)
    try:
        with _reserve_frontend_port() as reservation:
            port = reservation.getsockname()[1]
            env = {**os.environ, "VITE_PORT": str(port)}
            start_process(
                "backend",
                [
                    sys.executable,
                    "-m",
                    "streamlit",
                    "run",
                    str(app),
                    "--server.headless=true",
                    "--server.runOnSave=true",
                    "--browser.gatherUsageStats=false",
                    "--global.developmentMode=true",
                ],
                env,
            )
            backend_port = _wait_until(
                lambda: _ready_backend_port(logs["backend"]),
                check_processes,
                f"The backend did not become healthy. See {logs['backend']}.",
            )

        env["DEBUG_TO_CONSOLE"] = "1"
        # Vite treats any nonempty FORCE_COLOR as a request for color.
        env.pop("FORCE_COLOR", None)
        env["NO_COLOR"] = "1"
        backend_url = f"http://localhost:{backend_port}"
        env["DEV_SERVER_BACKEND_URL"] = backend_url
        if env.get("DEBUG_HEADLESS") in {"true", "1"}:
            env["BROWSER"] = "none"
        # Bypass Vite's lock so another debug session can use the same project.
        start_process(
            "frontend",
            ["yarn", "start", "--strictPort", "--bypass-lock"],
            env,
            cwd="frontend",
        )
        # Check the log to confirm that this session owns the frontend port.
        _wait_until(
            lambda: (
                str(port).encode()
                in _FRONTEND_PORT_PATTERN.findall(logs["frontend"].read_bytes())
                and _is_healthy(port)
            ),
            check_processes,
            f"The frontend proxy did not become healthy. See {logs['frontend']}.",
        )
        url = f"http://localhost:{port}"
        write_state("ready", url=url, backend_url=backend_url)
        print(f"App URL: {url}", flush=True)
        print(f"Backend URL: {backend_url}", flush=True)
        print("Press Ctrl+C to stop. Logs stay in the session directory.", flush=True)
        while True:
            check_processes()
            time.sleep(_POLL_INTERVAL)
    except KeyboardInterrupt:
        write_state("stopping")
    except (OSError, RuntimeError, ValueError) as error:
        write_state("failed", error=str(error))
        raise
    finally:
        for process in reversed(processes.values()):
            _stop_process(process)
    write_state("stopped")
    return 0


def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path, help="Streamlit app file.")
    try:
        return _run(parser.parse_args().app)
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"Error: {error}\n")
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(_main())
