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

"""Guards for running Streamlit on Emscripten builds of CPython, such as Pyodide.

Browser hosts such as stlite run Streamlit in Pyodide, which can't start
threads and has no wheels for some server-only dependencies. Some hosts also
install Streamlit without click. The gated code paths themselves are tested
next to each module, using the ``emscripten_without_threads`` fixture.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path
from typing import Final

from packaging.requirements import Requirement

import streamlit

_STREAMLIT_DIR: Final = Path(streamlit.__file__).parent
_PYPROJECT_PATH: Final = Path(__file__).parents[2] / "pyproject.toml"

_THREAD_CONSTRUCTOR_RE: Final = re.compile(r"\b(?:Thread|Timer|ThreadPoolExecutor)\(")

# Every module that calls the Thread, Timer, or ThreadPoolExecutor constructor,
# and why that is safe on Emscripten. `asyncio.to_thread` and `run_in_executor`
# run inline on Pyodide, so they aren't listed.
_THREAD_STARTING_MODULES: Final = {
    "components/v2/manifest_scanner.py": "Scans sequentially on Emscripten.",
    "elements/spinner.py": "Delays the message on the event loop on Emscripten.",
    "runtime/caching/cache_background_refresh.py": (
        "Refreshes in the foreground when no thread can start."
    ),
    "runtime/credentials.py": "Only runs for `streamlit activate`.",
    "runtime/freshness.py": "Checks signals on cache reads on Emscripten.",
    "runtime/parallel_coordinator.py": (
        "fragment.py runs parallel fragments inline on Emscripten."
    ),
    "runtime/scriptrunner/script_runner.py": (
        "The script thread isn't supported on Emscripten yet; browser hosts "
        "such as stlite replace it."
    ),
    "watcher/polling_path_watcher.py": "Polls on the event loop on Emscripten.",
    "web/bootstrap.py": "Only runs for `streamlit run` and `App.run()`.",
}

# Dependencies without a wheel for Emscripten. Pyodide's installer, micropip,
# fails the whole `streamlit` install if any of them is required there.
_NO_EMSCRIPTEN_WHEEL: Final = frozenset({"httptools", "uvloop", "watchdog"})

_EMSCRIPTEN_MARKER_ENV: Final = {
    "sys_platform": "emscripten",
    "platform_system": "Emscripten",
    "platform_machine": "wasm32",
    "platform_python_implementation": "CPython",
}
_LINUX_MARKER_ENV: Final = {
    "sys_platform": "linux",
    "platform_system": "Linux",
    "platform_machine": "x86_64",
    "platform_python_implementation": "CPython",
}
_MACOS_MARKER_ENV: Final = {
    "sys_platform": "darwin",
    "platform_system": "Darwin",
    "platform_machine": "arm64",
    "platform_python_implementation": "CPython",
}


def _list_requirements() -> list[tuple[Requirement, str]]:
    """Return every requirement in lib/pyproject.toml with its extra ("" if none)."""
    project = tomllib.loads(_PYPROJECT_PATH.read_text(encoding="utf-8"))["project"]
    requirements = [(Requirement(dep), "") for dep in project["dependencies"]]
    for extra, deps in project["optional-dependencies"].items():
        requirements.extend((Requirement(dep), extra) for dep in deps)
    return requirements


def test_thread_starting_modules_are_known() -> None:
    """Every thread-constructing module is listed with how it handles Emscripten.

    Pyodide can't start threads. Code that starts one needs a fallback gated on
    ``env_util.IS_EMSCRIPTEN``, or a reason why it never runs there.
    """
    found = sorted(
        path.relative_to(_STREAMLIT_DIR).as_posix()
        for path in _STREAMLIT_DIR.rglob("*.py")
        if "vendor" not in path.parts
        and ".agents" not in path.parts
        and _THREAD_CONSTRUCTOR_RE.search(path.read_text(encoding="utf-8"))
    )

    assert found == sorted(_THREAD_STARTING_MODULES)


def test_emscripten_markers_skip_dependencies_only_on_emscripten() -> None:
    """Dependencies without an Emscripten wheel aren't required on Emscripten.

    They must stay required on Linux and macOS, so the markers don't change
    what a normal install gets.
    """
    checked: set[str] = set()
    for requirement, extra in _list_requirements():
        if requirement.name not in _NO_EMSCRIPTEN_WHEEL:
            continue
        checked.add(requirement.name)
        marker = requirement.marker

        assert marker is not None, f"{requirement.name} needs an Emscripten marker"
        assert not marker.evaluate({**_EMSCRIPTEN_MARKER_ENV, "extra": extra})
        assert marker.evaluate({**_LINUX_MARKER_ENV, "extra": extra})
        assert marker.evaluate({**_MACOS_MARKER_ENV, "extra": extra})

    assert checked == _NO_EMSCRIPTEN_WHEEL


def test_runtime_does_not_import_click(tmp_path: Path) -> None:
    """Importing Streamlit, loading config, and preparing the app don't import click.

    Browser hosts leave click out. The ASGI lifespan of ``st.App`` loads the
    config and runs ``prepare_streamlit_environment``, so neither may need it.
    """
    script_path = tmp_path / "app.py"
    script_path.write_text("import streamlit as st\n")
    code = (
        "import sys\n"
        "import streamlit\n"
        "from streamlit import config\n"
        "from streamlit.web import bootstrap\n"
        "config.get_option('server.port')\n"
        "bootstrap.prepare_streamlit_environment(sys.argv[1])\n"
        "print('click' in sys.modules)\n"
    )
    # A STREAMLIT_* variable with a value would legitimately import click to
    # convert it.
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("STREAMLIT_")
    }

    result = subprocess.run(
        [sys.executable, "-c", code, str(script_path)],
        capture_output=True,
        text=True,
        check=False,
        env=env,
    )

    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "False"
