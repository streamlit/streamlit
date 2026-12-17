---
author: lukasmasuch
created: 2026-12-15
---

# Callable entrypoints for `st.App`

## Summary

Extend `st.App` so its first parameter accepts a zero-argument synchronous callable
(`st.App(main)`) in addition to a file path (`str | Path`), matching `st.Page`. This enables
single-file ASGI integrations (custom routes, middleware, lifespan hooks, FastAPI mounting) and,
combined with `App.run()`, single-file Python-executable Streamlit apps (`python app.py` and
`uv run app.py` with PEP 723 inline dependencies) without needing a separate UI script file.

> [!NOTE]
> This is a follow-up to [`st.App`](../2025-12-23-st-app/product-spec.md) and
> [`App.run()`](../2026-06-14-app-run-method/product-spec.md), and captures the product
> decisions that arose during the earlier implementation attempt in
> [PR #16333](https://github.com/streamlit/streamlit/pull/16333). See the companion
> [tech spec](./tech-spec.md) for internal architecture and implementation details.

## Problem

[#9450](https://github.com/streamlit/streamlit/issues/9450) asks to launch a Streamlit app as a
standalone, single-file Python script — especially via `uv run app.py` with
[PEP 723](https://peps.python.org/pep-0723/) inline script metadata, so an entire app can be
shared as one `.py` file with zero setup.

[`App.run()`](../2026-06-14-app-run-method/product-spec.md) added `python app.py` / `uv run app.py`
launching for `st.App`, **but only for two-file apps**: a launcher (`app.py` with
`app = st.App("dashboard.py")`) plus a separate UI script (`dashboard.py`). Putting both in one
file with `app = st.App(__file__)` does not work because Streamlit executes file-based scripts in
a fake `__main__` module, which re-enters `if __name__ == "__main__": app.run()` and re-runs
all server-setup code on every rerun.

### Current workarounds

1. **Two-file split (`app.py` + `dashboard.py`)**: breaks the single-file shareability goal of
   `uv run app.py` and forces extra boilerplate for small apps, demos, and internal CLI tools.
2. **Reaching into private internals**: checking `get_script_run_ctx() is None` and mutating
   `sys.argv` to invoke `streamlit.web.cli.main` — brittle, unsupported, and incompatible with
   ASGI features (`routes`, `middleware`, `lifespan`, `secrets`) ($53).

### Use cases

- **Single-file ASGI & FastAPI composition**: define custom HTTP routes, middleware, lifespan
  hooks, or a FastAPI parent app alongside the Streamlit UI function in one Python module.
- **Single-file shareable apps with PEP 723 metadata**: `uv run app.py` launches a complete,
  self-contained Streamlit app from a single file.
- **Library-packaged and CLI-launched apps**: ship a Streamlit UI as a Python function inside a
  package or CLI subcommand (`mytool ui` calling `st.App(render_ui).run()`) without exposing
  internal script file paths.

## Proposal

### API

Extend the first positional parameter of `st.App` to accept a zero-argument synchronous
callable (`Callable[[], None]`), matching `st.Page` ($5, $11, $18):

```python
class App:
    def __init__(
        self,
        script_path: str | Path | Callable[[], None],
        *,
        secrets: Mapping[str, SecretsValue] | None = None,
        lifespan: (
            Callable[[App], AbstractAsyncContextManager[dict[str, Any] | None]] | None
        ) = None,
        routes: Sequence[BaseRoute] | None = None,
        middleware: Sequence[Middleware] | None = None,
        on_script_error: OnScriptErrorHandler | None = None,
        exception_handlers: Mapping[Any, ExceptionHandler] | None = None,
        debug: bool = False,
    ) -> None: ...
```

**Parameter:**

- `script_path : str | Path | Callable[[], None]`
  The app entrypoint: either a path to a Streamlit script (existing behavior) or a
  zero-argument synchronous callable defined in a filesystem-backed Python source file.
  - An object that is both path-like and callable is treated as a path.
  - Any normal return value from the callable is ignored (like `st.Page`). Using
    `Callable[[], None]` in the type signature matches `st.Page` ($5).

**Property:**

- `app.script_path -> Path`
  Returns the `Path` as given for path-based apps (unchanged), or the resolved filesystem
  source file `Path` for callable-based apps.

### Examples

#### Single-file executable app (simplest usage)

```python
# app.py
import streamlit as st


def main() -> None:
    st.title("Hello from a single file")
    name = st.text_input("Your name", value="World")
    st.write(f"Hello, {name}!")


app = st.App(main)

if __name__ == "__main__":
    app.run()
```

The same file can be launched in four ways:

```bash
python app.py            # direct via App.run()
uv run app.py            # direct with uv / PEP 723 dependencies
streamlit run app.py     # existing AST discovery finds `app = st.App(...)`
uvicorn app:app          # external ASGI server (add `--reload` for dev restarts)
```

#### Self-contained PEP 723 script (`uv run app.py`)

```python
# /// script
# requires-python = ">=3.11"
# dependencies = [
#   "streamlit",
#   "pandas",
# ]
# ///
import pandas as pd
import streamlit as st


def main() -> None:
    st.title("Quick CSV Explorer")
    uploaded = st.file_uploader("Upload a CSV", type="csv")
    if uploaded is not None:
        st.dataframe(pd.read_csv(uploaded))


app = st.App(main)

if __name__ == "__main__":
    app.run(config={"server.port": 8502})
```

#### Single-file multipage app with `st.navigation`

```python
# app.py
import streamlit as st


def overview() -> None:
    st.title("Overview")


def settings() -> None:
    st.title("Settings")


def main() -> None:
    # Create st.Page objects inside the entrypoint, not at module import time.
    pg = st.navigation(
        [
            st.Page(overview, title="Overview", icon=":material/dashboard:"),
            st.Page(settings, title="Settings", icon=":material/settings:"),
        ]
    )
    pg.run()


app = st.App(main)

if __name__ == "__main__":
    app.run()
```

#### Single-file ASGI app with custom routes or `functools.partial`

```python
# app.py
from functools import partial

from starlette.responses import JSONResponse
from starlette.routing import Route
import streamlit as st


async def health(request):
    return JSONResponse({"status": "ok"})


def render_dashboard(title: str) -> None:
    st.title(title)
    st.metric("Active users", 42)


app = st.App(
    partial(render_dashboard, title="Ops Dashboard"),
    routes=[Route("/api/health", health)],
)

if __name__ == "__main__":
    app.run()
```

### API Shape Options Considered

**Option 1: Extend `script_path` to `str | Path | Callable[[], None]`** ✅ PREFERRED

- Pros: Simplest usage (`st.App(main)`, $1, $18); directly mirrors `st.Page(page)` ($5, $11);
  100% backward compatible for positional and `script_path=` keyword callers ($25, $26);
  existing AST discovery in `streamlit run` already detects `app = st.App(main)`.
- Cons: The keyword name `script_path` reads awkwardly if passed by keyword with a callable
  (`st.App(script_path=main)`). Renaming `script_path` would break existing keyword callers,
  and adding an alias violates $46. Because the first argument is passed positionally in
  virtually all calls ($17), keeping `script_path` is the right trade-off.

**Option 2: Add a new keyword parameter (`entrypoint=` / `fn=`) with `script_path` optional**

- Pros: Accurate parameter name for callables.
- Cons: Breaks positional ergonomics (`st.App(entrypoint=main)`), introduces two mutually
  exclusive parameters ($46), and diverges from `st.Page(main)` ($5).

**Option 3: Alternate constructor (`st.App.from_callable(main)`) or decorator (`@st.App`)**

- Pros: `@st.App` is compact for zero-option apps; `from_callable` avoids overloading
  `script_path`.
- Cons: `from_callable` adds a second construction spelling ($18, $46). `@st.App` does not
  scale when passing `routes=`, `middleware=`, `lifespan=`, or `secrets=`, rebinds `main` to
  an `App` object (so code can no longer import and call `main` directly, including the
  AppTest wrapper described under [Compatibility](#data-exposure-cost-and-compatibility)), and
  is not detected by `streamlit run` AST discovery without new parser rules.

**Option 4: Support `st.App(__file__)` via a re-entry guard in `App.run()`**

- Pros: No change to `st.App`'s parameter type.
- Cons: Re-executes the entire module — including `st.App(...)`, route/middleware setup,
  FastAPI mounting, and module-level initialization — on every user rerun. Cannot package a
  UI function inside a library or pass a `partial`/bound method.

We adopt **Option 1**.

### Reload and File-Watching Options Considered

PR #16333 left source file watching on (Streamlit still watched the callable's source file and
evicted local modules from `sys.modules` on save), while reruns kept invoking the original
retained callable object. That produced two bugs:

1. Saving the file triggered a "Source file changed" rerun that silently executed the old
   callable — presenting a no-op as a reload ($43).
2. Evicting the defining module and local helper modules from `sys.modules` while the retained
   callable's `__globals__` still pointed at the old module dict caused split-brain module
   state (`isinstance` / `pickle` / cache mismatches).

**Option A: Don't watch source files for callable entrypoints; retain the callable for the
process lifetime** ✅ PREFERRED

- Pros: Honest UX — never prompts or reruns with stale code ($43); zero `sys.modules`
  split-brain; works identically for all callable shapes (functions, closures, lambdas,
  `partial`, callable instances); matches standard Python ASGI frameworks (`python app.py`
  runs in-process; `uvicorn app:app --reload` restarts cleanly on edit); minimal surface ($4).
- Cons: Editing the app file or helper modules under `python app.py` or `streamlit run app.py`
  requires restarting the process (or running `uvicorn app:app --reload`).

**Option B: Automatic process reload under `streamlit run` / `App.run()`**

- Pros: Automatic restart on file save for single-file callable apps.
- Cons: Wipes `st.session_state`, `@st.cache_resource`, and WebSocket connections on every
  save; `uvicorn` reload requires an import string rather than an in-memory `App` instance
  (re-importing would conflict with `App.run()`'s design to avoid duplicate module side
  effects). Better considered later as an explicit opt-in dev-reload feature.

**Option C: In-process module reload (`importlib.reload`) and callable rebinding**

- Pros: Preserves session state for plain top-level functions.
- Cons: Breaks for closures, lambdas, `functools.partial`, callable instances, factory-built
  callables, and `__main__`; re-executing a launcher module re-runs `st.App(...)` and
  module-level side effects while the server still holds the original `App`.

We adopt **Option A**. Config file watching (`config.toml`) continues to work unchanged.

### Behavior

#### Accepted callables and validation ($23)

- **Accepted**: any synchronous callable invokable with zero arguments — plain functions,
  lambdas, bound methods, `functools.partial` with required arguments bound, callable class
  instances, and synchronous decorated functions.
- **Rejected at `st.App(...)` construction**:
  - Unsupported type (neither `str` / `os.PathLike` nor callable) →
    `StreamlitInvalidParameterTypeError` (`parameter="script_path"`).
  - Async function or async generator function, including one wrapped in `functools.partial`
    or exposed as a callable instance's `__call__` → `StreamlitAPIException`
    (`error_id="app-async-callable-not-supported"`).
  - Sync generator function, with the same wrappers → `StreamlitAPIException`
    (`error_id="app-generator-callable-not-supported"`).
  - Callable that requires arguments → `StreamlitAPIException`
    (`error_id="app-callable-requires-arguments"`). Callables whose signature Python can't
    inspect skip this check; they still need a `.py` source file (next bullet).
  - Callable without a filesystem-backed `.py` source file (e.g., defined in a REPL,
    `python -c`, or `exec()`) → `StreamlitAPIException`
    (`error_id="app-callable-missing-source-file"`). Starting strict here follows $4; relaxing
    this later is backward compatible.
- **Rejected at runtime**: if a synchronous wrapper passes construction but returns an
  awaitable (coroutine, `Future`, `Task`) or generator (sync or async) when invoked, Streamlit
  closes or cancels the returned object where it can and raises `StreamlitAPIException`
  (`error_id="app-callable-returns-awaitable-or-generator"`).
- **Stricter than `st.Page` ($10)**: `st.Page(fn)` doesn't run these checks today. `st.App`
  runs them at construction, so a mistake fails at startup instead of showing up later as a
  blank page or a `TypeError` during a run ($23). Aligning `st.Page` is separate work.

#### Execution, reruns, and state ($41, $43, $44)

- **Reruns**: Streamlit invokes the callable once per full app rerun. `st.rerun()`,
  `st.stop()`, widget callbacks, `on_script_error`, and `@st.fragment` partial reruns behave
  as in path-based apps; fragment reruns don't re-invoke the top-level callable.
- **No fake `__main__`**: Unlike file-based scripts, callable entrypoints execute directly in
  their defining module without replacing `sys.modules["__main__"]`. `if __name__ == "__main__"`
  never re-enters during app runs, and classes/functions defined in the module keep their real
  module identity.
- **Shared state and concurrency**: Local variables inside the callable are created fresh on
  every run. Module globals, closure cells, and callable-instance attributes are shared across
  reruns, concurrent user sessions, and script health checks (`/_stcore/script-health-check`
  when `server.scriptHealthCheckEnabled = true`). Store per-session state in
  `st.session_state`, use `@st.cache_resource` for deliberately shared resources, and
  synchronize any custom shared mutation ($41).
- **No Streamlit magic**: `runner.magicEnabled` does not rewrite bare expressions inside a
  callable entrypoint (Python has already compiled the function). Call `st.write(...)`
  explicitly, matching `st.Page(fn)` and `@st.fragment`.
- **Retained callable / reload**: Streamlit retains the callable object for the lifetime of the
  `App` and doesn't watch Python source files (see [Reload options](#reload-and-file-watching-options-considered)).
  Saving the app file or a helper module doesn't rerun the app or show a rerun prompt, and the
  developer menu hides the Auto rerun option ($43). Restart the process after code edits, or
  use `uvicorn app:app --reload` during development.

#### Filesystem anchor and configuration

- Streamlit anchors the app to the file that defines the callable. It looks through
  `functools.partial` and `functools.wraps`-style decorators to the wrapped function, and uses
  the class's file for callable instances.
- **What anchors to the callable's source file**: `app.script_path`, `static/` serving
  (`server.enableStaticServing`), relative paths in `st.Page("subpage.py")` /
  `st.switch_page` / `st.page_link`, and the app name Streamlit derives from the file name.
  Callable runs don't add the callable's directory to `sys.path`, so file-backed `st.Page`
  scripts use normal Python package imports, such as `from ui import helpers`.
- **What anchors to the launched file**: Under `streamlit run app.py` and `python app.py`
  (`App.run()`), script-level `.streamlit/config.toml` and `.streamlit/secrets.toml` continue
  to come from the launched file, matching path-based `st.App`. When no launched file is set
  (e.g., `uvicorn app:app`), they come from the callable's source file. For single-file apps,
  both are the same file. For a console-script launcher such as `mytool ui`, the launched file
  is the installed launcher (e.g., `.venv/bin/mytool`), not the package module, so a
  `.streamlit/` folder shipped inside the package isn't found. Package authors pass
  `App.run(config=...)` and `st.App(..., secrets=...)` instead; home-directory and
  working-directory `.streamlit/` files still apply.

#### Multipage apps (`st.navigation` and `pages/`)

- **No legacy `pages/` directory**: Callable entrypoints always run the callable directly and
  never enter legacy `pages/` directory mode, even if a `pages/` folder exists next to the
  file. Use `st.navigation` with `st.Page` (callable or file-based pages) for multipage apps.
- **Create `st.Page` inside the entrypoint**: A module defining `app = st.App(main)` is
  imported (or executed as `__main__`) before any script run starts. Calling `st.Page(...)` at
  module top level leaves the `Page` uninitialized (and sharing one `Page` instance across
  concurrent sessions would race on its internal callability state). Passing an import-time
  `Page` to `st.navigation`, `st.switch_page`, `st.page_link`, or calling `Page.run()` /
  reading its `title`, `icon`, `url_path`, `is_external`, or `external_url` property during a
  run raises `StreamlitAPIException` (`error_id="page-created-outside-script-run"`) telling
  the author to create `st.Page` inside the entrypoint ($23).

#### Data exposure, cost, and compatibility

- **Data exposure ($48)**: Reuses existing `st.App` `server_mode` telemetry without adding new
  modes or recording callable names, modules, or file paths.
- **Cost ($52)**: Zero overhead for path-based apps or traditional `streamlit run` scripts.
- **Compatibility ($42, $54)**:
  - Path-based `st.App("main.py")` entrypoints work as before. The
    `page-created-outside-script-run` error applies to any `st.Page` created outside a script
    run, including in path-based apps, where a few reads on such a page (`url_path` of a
    `default=True` page, `is_external`, `external_url`) used to return `""`, `False`, or
    `None`.
  - `streamlit run app.py` AST discovery already detects `app = st.App(main)`.
  - Agent API (`server.enableAgentApi=true`) and `/_stcore/script-health-check` work
    automatically because both run the callable through the same session path as browser
    sessions.
  - AppTest covers UI logic only and never starts the ASGI layer.
    `AppTest.from_function(main)` copies the function's source into an isolated module, so it
    works only for self-contained callables (imports inside `main`, no module globals).
    `AppTest.from_file("app.py")` runs the file as `__main__`, reaches `app.run()`, and raises
    `app-already-running`, so import and call the entrypoint instead, e.g.
    `AppTest.from_string("from app import main; main()")` with the app's directory on
    `sys.path`. Import the app module at the top of the test file as well: if the wrapper is
    the first importer, the module loads inside a script run, so a module-level `st.Page`
    passes the test but fails under an ASGI server. Relative `st.Page` paths in that wrapper
    resolve from AppTest's temporary directory, not the app's. Check custom routes,
    middleware, and multipage file layouts against a running app via the agent API or
    Playwright.

## Out of Scope (Future Work)

- **Async and generator callable entrypoints** (`async def main()`): Streamlit's `ScriptRunner`
  and `st.*` commands are synchronous; async app bodies are a separate runtime effort.
- **`@st.App` decorator syntax**: Supporting `@st.App` cleanly requires changes to
  `streamlit run` app discovery and design for decorator arguments (`@st.App(routes=...)`);
  can be added later if there is demand.
- **Built-in dev auto-reload for `App.run()` / `streamlit run` with `st.App`**: Use
  `uvicorn app:app --reload` today; a first-class process-reloading dev mode for `st.App` can
  be proposed separately.
- **Renaming `script_path`**: Keeping `script_path` preserves keyword compatibility; any rename
  would require a deprecation cycle ($25).
- **Callables without a `.py` source file** (REPL, notebooks, `python -c`, `exec()`, and
  frozen or zipped deployments such as PyInstaller bundles and zipapps): Starting strict
  ($4); can relax later if a concrete use case emerges.
- **Same-file `st.App(__file__)` launchers**: Explicitly unsupported; use `st.App(main)`. The
  script run re-enters `app.run()`, which raises the existing `app-already-running` error.
- **`AppTest.from_app(app)`**: Testing full `st.App` ASGI instances via `AppTest` is separate
  from callable entrypoints.

## Checklist

| Item                       | ✅ or comment |
|----------------------------|---------------|
| Works on SiS, Cloud, etc?  | ✅ Same deployment scope as `st.App` (local, self-hosted ASGI, containers). Hosted platforms that use their own entrypoints are unaffected. |
| No breaking API changes    | ✅ Additive union on `st.App`'s first parameter; `app.script_path` remains `Path`. |
| No new dependencies        | ✅ Standard library (`inspect`, `functools`) only. |
| Metrics collected          | Reuses existing `st.App` `server_mode` tracking; no new telemetry codes added. |
| Any security/legal impact? | ✅ No new network surface or execution privilege; callables are author-supplied Python objects in-process. |
| Any docs changes needed?   | ✅ Update `st.App` / `App.run()` docstrings, `streamlit.starlette` module docstring, `st.App` docs (single-file `uv run app.py` guide), and the bundled `developing-with-streamlit` skill (`references/server-asgi.md`, `references/api-reference.md`). |
