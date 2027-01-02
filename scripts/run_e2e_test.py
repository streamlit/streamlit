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

"""Run selected Playwright tests and keep the artifacts for each run."""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import os
import shlex
import subprocess
import sys
from pathlib import Path
from tempfile import mkdtemp
from typing import Final

_ROOT: Final = Path(__file__).resolve().parents[1]
_E2E: Final = _ROOT / "e2e_playwright"
_STATIC: Final = _ROOT / "lib/streamlit/static"
_BROWSERS: Final = ("chromium", "firefox", "webkit")
_FRONTEND_BUILD_ENV: Final = (
    "ANALYZE_BUNDLE",
    "DEV_BUILD",
    "IS_PROFILER_BUILD",
    "NODE_ENV",
    "OMIT_HASH_FROM_MAIN_FILES",
    "OVERRIDE_PUBLIC_PATH",
)


def _frontend_fingerprint() -> str:
    paths = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
            "--",
            ".nvmrc",
            "Makefile",
            "frontend",
            "proto",
            ":(exclude,glob)frontend/**/*.test.*",
            ":(exclude,glob)frontend/**/vitest*",
            ":(exclude,glob)frontend/**/*.md",
            ":(exclude)frontend/test-globals.d.ts",
            ":(exclude)frontend/app/bundle-analysis.json",
            ":(exclude)frontend/app/bundle-analysis.html",
        ],
        cwd=_ROOT,
    )
    fingerprint = hashlib.sha256()
    for name in _FRONTEND_BUILD_ENV:
        fingerprint.update(os.fsencode(f"{name}={os.environ.get(name, '')}\0"))
    for filename in sorted(set(paths.split(b"\0")) - {b""}):
        path = _ROOT / os.fsdecode(filename)
        fingerprint.update(filename + b"\0")
        if path.is_file():
            with path.open("rb") as source:
                fingerprint.update(hashlib.file_digest(source, "sha256").digest())
        fingerprint.update(b"\0")
    return fingerprint.hexdigest()


def _prepare_frontend(build: str, log: Path) -> None:
    # A frontend build outside the runner removes the stamp with rsync --delete.
    stamp = _STATIC / ".e2e-build"
    inputs = _frontend_fingerprint()
    current = f"{build} {inputs}\n"
    if (
        (_STATIC / "index.html").is_file()
        and stamp.is_file()
        and stamp.read_text(encoding="utf-8") == current
    ):
        print("Reuse the current frontend build.", flush=True)
        return

    target = "frontend-with-profiler" if build == "profiler" else "frontend-fast"
    print(f"Build the frontend with make {target}.", flush=True)
    print(f"Frontend build log: {log}", flush=True)
    with log.open("wb") as build_log:
        subprocess.run(
            ["yarn", "install", "--immutable"],
            cwd=_ROOT / "frontend",
            stdout=build_log,
            stderr=subprocess.STDOUT,
            check=True,
        )
        subprocess.run(
            [os.environ.get("MAKE", "make"), target],
            cwd=_ROOT,
            stdout=build_log,
            stderr=subprocess.STDOUT,
            check=True,
        )
    if not (_STATIC / "index.html").is_file():
        raise ValueError("The frontend build did not create index.html.")
    if _frontend_fingerprint() != inputs:
        raise ValueError(
            "The frontend inputs changed during the build. Run the test again."
        )
    stamp.write_text(current, encoding="utf-8")


def _test_arguments() -> tuple[list[str], list[str]]:
    positional = os.environ.get("E2E_TEST_SELECTORS", "").split()
    # Make removes the -- separator before it exposes the positional arguments.
    first_option = next(
        (index for index, arg in enumerate(positional) if arg.startswith("-")),
        len(positional),
    )
    # TEST preserves a full pytest ID, including spaces in parameter IDs.
    test = os.environ.get("TEST")
    selectors = [test] if test else positional[:first_option]
    if not selectors:
        raise ValueError("Set TEST to a test file or a pytest test ID.")

    result = []
    for selector in selectors:
        filename, scope, node = selector.partition("::")
        filename = filename.removeprefix("e2e_playwright/")
        path = (_E2E / filename).resolve()
        if not path.is_relative_to(_E2E) or not path.is_file() or path.suffix != ".py":
            raise ValueError(
                f"Select a Playwright test file. Invalid selection: {filename}"
            )
        result.append(f"{path.relative_to(_E2E)}{scope}{node}")
    return result, positional[first_option:]


def _run_pytest(command: list[str], env: dict[str, str]) -> int:
    with subprocess.Popen(command, cwd=_E2E, env=env) as process:
        while True:
            try:
                return process.wait()
            except KeyboardInterrupt:
                # The terminal also signals pytest. Wait for its teardown.
                continue


def _run_tests(mode: str) -> int:
    linux = mode == "linux"
    if linux and sys.platform != "linux":
        raise ValueError(
            "Run the Linux test in a Linux checkout or the Streamlit Dev Container."
        )

    selectors, pytest_args = _test_arguments()
    if mode == "trace" and (len(selectors) != 1 or "::" not in selectors[0]):
        raise ValueError("Select one pytest test ID to record a trace.")

    pytest_options = argparse.ArgumentParser(add_help=False, allow_abbrev=False)
    pytest_options.add_argument("--browser", action="append", choices=_BROWSERS)
    pytest_options.add_argument("--browser-channel")
    pytest_options.add_argument("--external-app-url")
    options, _ = pytest_options.parse_known_args(
        [*shlex.split(os.environ.get("PYTEST_ADDOPTS", "")), *pytest_args]
    )
    browser = os.environ.get("E2E_BROWSER")
    if browser and browser not in {*_BROWSERS, "all"}:
        raise ValueError("Set E2E_BROWSER to chromium, firefox, webkit, or all.")
    if browser and options.browser:
        raise ValueError("Choose browsers with E2E_BROWSER or pytest options.")
    if linux and options.browser_channel:
        raise ValueError(
            "The Linux test uses browsers from the locked Playwright release."
        )

    browsers = options.browser
    if not browsers:
        browsers = (
            _BROWSERS
            if browser == "all" or (linux and not browser)
            else [browser or "chromium"]
        )
    external_app = bool(
        options.external_app_url or os.environ.get("STREAMLIT_E2E_EXTERNAL_APP_URL")
    )
    if linux and external_app:
        raise ValueError("The Linux test requires a local Streamlit app.")
    build = "profiler" if linux else "fast"

    results = _E2E / "work-tmp" / "focused"
    results.mkdir(parents=True, exist_ok=True)
    run_dir = Path(mkdtemp(prefix="run-", dir=results))
    output = run_dir / "artifacts"
    stats = run_dir / "test-stats.json"
    print(f"Tests: {', '.join(selectors)}")
    print(f"Browsers: {', '.join(browsers)}")
    if options.browser_channel:
        print(f"Browser channel: {options.browser_channel}")
    print(f"Frontend: {'external app' if external_app else build}")
    print(f"Run directory: {run_dir}")
    print(f"Artifacts: {output}")
    print(f"Test statistics: {stats}", flush=True)

    command = [
        sys.executable,
        "-m",
        "pytest",
        *selectors,
        *pytest_args,
        "--output",
        str(output),
        "--stats-output",
        str(stats),
        "--tracing",
        "on" if mode in {"trace", "debug"} else "retain-on-failure",
        "--reruns",
        "0",
    ]
    if not options.browser:
        for selected_browser in browsers:
            command.extend(("--browser", selected_browser))
    if linux:
        command.append("--snapshot-preview")

    env = os.environ.copy()
    if mode == "debug":
        env["PWDEBUG"] = "1"
    if external_app:
        status = _run_pytest(command, env)
    else:
        # Hold the lock through the test because every local app serves the same build.
        temp = _ROOT / "work-tmp"
        temp.mkdir(exist_ok=True)
        with (temp / "e2e-frontend.lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                print(
                    "Wait for another focused browser test in this worktree.",
                    flush=True,
                )
                fcntl.flock(lock, fcntl.LOCK_EX)
            _prepare_frontend(build, run_dir / "frontend-build.log")
            status = _run_pytest(command, env)

    candidates = output / "snapshot-updates"
    diffs = output / "snapshot-tests-failures"
    if candidates.is_dir():
        print(f"Snapshot candidates: {candidates}")
    if diffs.is_dir():
        print(f"Snapshot differences: {diffs}")
    if mode == "trace":
        traces = sorted(output.rglob("trace.zip"))
        for trace in traces:
            print(f"Trace: {trace}")
        if traces and os.environ.get("OPEN_TRACE", "true") == "true":
            subprocess.run(
                [sys.executable, "-m", "playwright", "show-trace", str(traces[0])],
                cwd=_ROOT,
                check=False,
            )

    return status if status >= 0 else 128 - status


def _main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run", "debug", "trace", "linux"))
    args = parser.parse_args()
    try:
        return _run_tests(args.mode)
    except KeyboardInterrupt:
        return 130
    except subprocess.CalledProcessError as error:
        print(f"Command failed: {shlex.join(error.cmd)}", file=sys.stderr)
        return error.returncode if error.returncode >= 0 else 128 - error.returncode
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(_main())
