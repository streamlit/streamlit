---
author: lukasmasuch
created: 2026-12-15
---

# Callable entrypoints for `st.App` — tech spec

## Summary

Carry an optional `script_entrypoint: Callable[[], None] | None` through `App` →
`RuntimeConfig` → `ScriptData` → `AppSession` → `ScriptRunner`. When set, `ScriptRunner`
invokes the callable directly instead of compiling and `exec()`-ing `main_script_path` in a
fake `__main__` module, `AppSession` disables `LocalSourcesWatcher` to prevent stale reruns and
`sys.modules` split-brain, and `PagesManager` skips legacy `pages/` directory detection without
mutating process-global class state.

See the companion [product spec](./product-spec.md) for the user-facing API, options analysis,
and behavioral contract.

## Problem

Streamlit's execution pipeline currently assumes every app entrypoint is a `.py` file on disk
that `ScriptCache` compiles and `ScriptRunner` `exec()`s into a fresh fake `__main__` module:

```text
st.App(script_path)
  → RuntimeConfig(script_path=...)
    → Runtime._main_script_path
      → ScriptData(main_script_path=...)
        → AppSession (PagesManager, LocalSourcesWatcher)
          → ScriptRunner._run_script()
              1. ScriptCache.get_bytecode(script_path)
              2. sys.modules["__main__"] = fake_module
              3. exec(code, fake_module.__dict__)
```

An earlier implementation attempt ([PR #16333](https://github.com/streamlit/streamlit/pull/16333))
wired callable entrypoints through this pipeline, but hit four architectural issues across
review rounds that this spec resolves up front:

1. **`LocalSourcesWatcher` split-brain**: Watching and evicting local modules from `sys.modules`
   while `ScriptRunner` still called the original retained callable caused misleading
   source-changed reruns and split module globals.
2. **Over-engineered source-path heuristics (~350 lines)**: Walking `co_consts`, scanning
   `vars(module)` for decorator back-references, and matching `site-packages` / `sysconfig`
   roots created a fragile heuristic that still missed edge cases (class decorators, inherited
   bound methods).
3. **Disproportionate rejected-return cleanup (~180 lines)**: Driving event loops with timed
   `asyncio.wait` loops in `ScriptRunner` to finalize tasks/async-generators returned by a
   misconfigured sync wrapper added substantial complexity for a rare misuse.
4. **Global class-attribute mutation on `PagesManager`**: Writing
   `PagesManager.uses_pages_directory = False` mutated process-wide class state instead of
   scoping the behavior to the callable session/runner.

## Proposal

### 1. Data flow (`App` → `ScriptRunner`)

Add one optional field, `script_entrypoint: Callable[[], None] | None = None`, to:

- `RuntimeConfig` (`lib/streamlit/runtime/runtime.py`)
- `ScriptData` (`lib/streamlit/runtime/script_data.py`)
- `ScriptRunner.__init__` (`lib/streamlit/runtime/scriptrunner/script_runner.py`)

`Runtime` stores `self._script_entrypoint = config.script_entrypoint` and passes it into
`ScriptData` in both `connect_session()` and `does_script_run_without_error()`.
`AppSession._create_scriptrunner()` forwards `self._script_data.script_entrypoint` to
`ScriptRunner`.

No protobuf schema/wire changes and no frontend changes are required (`PageProfile.proto`
receives comment-only documentation updates for the `-callable` `server_mode` values).

### 2. Validation and source-path resolution in `starlette_app.py`

In `App.__init__(self, script_path: str | Path | Callable[[], None], ...)`:

1. **Dispatch order**: Check `isinstance(script_path, (str, os.PathLike))` first so a callable
   `PathLike` stays on the path branch. Otherwise check `callable(script_path)`; if false,
   raise `StreamlitInvalidParameterTypeError("script_path", type(script_path).__name__, ["str", "Path", "Callable"])`.
2. **Callable validation** (small, focused helpers — ~40 lines total):
   - Unwrap inherited `functools.partial` layers (`isinstance(obj, functools.partial) and type(obj).__call__ is functools.partial.__call__`) before inspecting async/generator kinds, so a `partial` subclass overriding `__call__` is inspected via `type(obj).__call__`.
   - Reject `inspect.iscoroutinefunction` / `inspect.isasyncgenfunction` (on the callable or on
     `type(obj).__call__` for non-routine callable instances) with
     `StreamlitAPIException(..., error_id="app-async-callable-not-supported")`.
   - Reject `inspect.isgeneratorfunction` (same check) with
     `StreamlitAPIException(..., error_id="app-generator-callable-not-supported")`.
   - Validate zero-arg invocability via `inspect.signature(target, follow_wrapped=False).bind()`,
     where `target` is `obj.__call__` for a `partial` subclass overriding `__call__` and `obj`
     otherwise. Catch `(ValueError, TypeError)` from `inspect.signature` itself (uninspectable
     callables), and catch `TypeError` from `bind()` to raise
     `StreamlitAPIException(..., error_id="app-callable-requires-arguments")`.
3. **Simple source-path resolution** (~25 lines, replacing PR #16333's 350-line scanner):
   - Unwrap `functools.partial` (only when using inherited `partial.__call__`) and follow
     `__wrapped__` via `inspect.unwrap(target)` (catching `Exception` in case a descriptor
     raises, falling back to the un-unwrapped target).
   - For non-routine, non-type callable instances, try `type(target)` if `inspect.getsourcefile`
     fails on the instance itself (and `type(target).__call__` as fallback).
   - Resolve with `inspect.getsourcefile(candidate)`. If the resulting path exists and
     `is_file()`, store `self._script_path = Path(source_file).resolve()`.
   - Otherwise raise `StreamlitAPIException(..., error_id="app-callable-missing-source-file")`.

**Why `inspect.unwrap` instead of PR #16333's custom candidate graph:**
Standard Python decorators use `@functools.wraps`, which sets `__wrapped__` pointing straight
to the user's app function (`main`). `inspect.unwrap` handles `@my_decorator`, `@decorator(arg)`,
stacked decorators, and `functools.partial` in a few lines of stdlib code with zero module
scanning, zero `co_consts` introspection, and zero `site-packages` heuristics. The one case
where `inspect.unwrap` differs — an app defining a `@functools.wraps` wrapper around a
library function — anchors on the wrapped function's file; authors who want an app-local anchor
can write a plain wrapper function without `@functools.wraps`. That is a clear, standard Python
rule rather than a 350-line heuristic.

**`App.run()` interaction:**
In `App.run()`, lines 631–639 currently re-resolve `self._resolved_script_path` against
`launcher_path` so a relative path like `st.App("dashboard.py")` resolves next to `app.py`.
For a callable entrypoint, `self._script_path` is already an absolute resolved `Path`, so
`_resolve_script_path()` returns it unchanged while `config._main_script_path = launcher_path`
still pins script-level `config.toml` and `secrets.toml` to the launched file.

### 3. Disabling `LocalSourcesWatcher` in `AppSession`

In `AppSession.__init__` / `_register_local_sources_watcher` (`lib/streamlit/runtime/app_session.py`):

- Skip creating `LocalSourcesWatcher` when `self._script_data.script_entrypoint is not None`.
- Because `self._local_sources_watcher` remains `None`, all existing guards
  (`if self._local_sources_watcher is not None:` in `AppSession` and `ScriptRunner`) already
  skip file watching, `update_watched_modules()`, `update_watched_pages()`, and
  `flush_pending_evictions()` cleanly.
- No `sys.modules` eviction occurs on file saves, and the browser never receives a false
  `session_event.script_changed_on_disk` notification.
- Config file watching (`_install_config_watchers` in `bootstrap.py`) is independent of
  `LocalSourcesWatcher` and continues to work.

### 4. `PagesManager` without process-global mutation

Today `PagesManager` checks the class attribute `PagesManager.uses_pages_directory` to detect
legacy `pages/` directories, and `ScriptRunner` reads `PagesManager.uses_pages_directory` to
decide whether to call `_mpa_v1()`.

Instead of mutating `PagesManager.uses_pages_directory = False` globally:

- Pass `has_callable_entrypoint: bool = False` (or `disable_pages_directory: bool = False`) to
  `PagesManager.__init__` from `AppSession` (derived from
  `script_data.script_entrypoint is not None`).
- Store an instance flag `self._disable_pages_directory` (or expose an instance property
  `uses_pages_dir` / helper) so:
  - When `disable_pages_directory` is `True`, `PagesManager.__init__` does not inspect the
    filesystem for `pages/` and does not write the class attribute.
  - `ScriptRunner` checks `if self._script_entrypoint is not None:` *before* checking
    `PagesManager.uses_pages_directory`.
  - `st.switch_page` checks `ctx.pages_manager` (not only the class attribute) so a callable
    app with an unrelated `pages/` directory beside it gets the `st.navigation` error message
    rather than the legacy `pages/` hint, while never mutating class state for other apps or
    tests in the same process.

### 5. `ScriptRunner` execution path

In `ScriptRunner._run_script()` (`lib/streamlit/runtime/scriptrunner/script_runner.py`):

1. **Skip bytecode compilation**: When `self._script_entrypoint is not None`, do not call
   `self._script_cache.get_bytecode(script_path)`.
2. **Skip fake `__main__` creation**: Only create `self._new_module("__main__")`, assign
   `sys.modules["__main__"]`, and set `module.__dict__["__file__"]` when
   `self._script_entrypoint is None`.
3. **Skip `modified_sys_path`**: When `self._script_entrypoint is not None`, do not prepend
   `dirname(self._main_script_path)` to `sys.path` during the run. The callable's module is
   already imported (and `streamlit run` / `App.run()` already added the launcher directory via
   `_fix_sys_path`). Avoiding `modified_sys_path` prevents double-importing package modules
   (e.g., `mypkg.ui.models` and `models`) when a callable lives inside a package.
4. **Invoke callable with proportionate return guard**:
   ```python
   def _invoke_script_entrypoint(entrypoint: Callable[[], Any]) -> None:
       result = entrypoint()
       if not (
           inspect.isawaitable(result)
           or inspect.isgenerator(result)
           or inspect.isasyncgen(result)
       ):
           return

       # Best-effort synchronous cleanup so rejected coroutines, generators, and
       # futures don't leak or emit unawaited-coroutine warnings (async generators
       # cannot be closed synchronously without an event loop).
       try:
           if callable(close_fn := getattr(result, "close", None)):
               close_fn()
           elif callable(cancel_fn := getattr(result, "cancel", None)):
               cancel_fn()
       except Exception:
           _LOGGER.debug("Failed to close rejected entrypoint result.", exc_info=True)

       raise StreamlitAPIException(
           "st.App callable entrypoints must not return an awaitable or generator. "
           "Run that work synchronously and return a normal value instead.",
           error_id="app-callable-returns-awaitable-or-generator",
       )
   ```
   This keeps rejected-return handling to ~20 lines instead of PR #16333's ~180-line event-loop
   and timed-cancellation machinery, matching `AGENTS.md` ("Keep fixes proportionate").

### 6. Guarding import-time `st.Page` objects

In `lib/streamlit/navigation/page.py`:

- When `Page.__init__` returns early because `get_script_run_ctx()` is `None`, set
  `self._created_outside_run = True` (otherwise `False`).
- Add `_raise_if_page_created_outside_run(page: Page)` raising
  `StreamlitAPIException(..., error_id="page-created-outside-script-run")`.
- Call it from:
  - `Page.title`, `Page.icon`, and `Page.url_path` properties (always, since those attributes
    are never initialized on early return).
  - `Page.run()` whenever `_created_outside_run` is `True` and either a script run is active
    or `_can_be_called` was never set (keeping bare-mode `st.navigation(...).run()` a no-op
    outside a script run).
  - `Page.is_external`, `Page.external_url`, and `convert_to_streamlit_page` in
    `commands/navigation.py` when `get_script_run_ctx() is not None` (preserving bare-mode
    import tolerance when no script run exists).
  - `st.switch_page` (`commands/execution_control.py`) and `st.page_link`
    (`elements/widgets/button.py`) when passed a `Page` object.

### 7. Testing Plan

- **Python unit tests**:
  - `starlette_app_test.py`: accepted callable shapes (function, lambda, bound method,
    `functools.partial`, callable instance, `@functools.wraps` decorator); rejected inputs
    (non-path/non-callable, async fn/gen/callable, sync gen/callable, required args,
    non-file-backed callable); `PathLike` + callable precedence; `app.script_path` for path vs.
    callable; `App.run()` keeping resolved callable path while anchoring config to launcher.
  - `script_runner_test.py`: callable execution across reruns; fresh locals vs. shared globals;
    no fake `sys.modules["__main__"]` mutation; no `modified_sys_path` mutation; fragment rerun
    does not re-invoke top-level callable; `st.rerun()`, `st.stop()`, and `on_script_error`;
    runtime rejection of sync wrapper returning coroutine/generator/future; callable precedence
    over `pages/` directory without mutating `PagesManager.uses_pages_directory`.
  - `app_session_test.py`: `LocalSourcesWatcher` is not created for callable entrypoints.
  - `runtime_test.py` & `script_data_test.py`: `script_entrypoint` propagation into sessions
    and `does_script_run_without_error()`.
  - `navigation_test.py`: import-time `st.Page` raises `page-created-outside-script-run` in
    `st.navigation`, `st.switch_page`, `st.page_link`, `Page.run()`, and metadata properties;
    bare-mode `st.navigation([st.Page(...)])` outside a script run continues to work.
  - `app_discovery_test.py`: `discover_asgi_app` discovers `app = st.App(main)` in a single-file
    script.
- **Python typing tests** (`lib/tests/streamlit/typing/app_types.py`):
  - `assert_type(App(main), App)` and `assert_type(st.App(main), App)`.
  - Negative cases for callables requiring arguments and async callables (via mypy & ty).
- **E2E tests** (`e2e_playwright/st_app_callable.py` + `st_app_callable_test.py`):
  - Single-file callable app launched via `streamlit run` (and/or `App.run()`), exercising
    widget rerun, `st.navigation` with `st.Page` created inside `main()`, and `/app/static/`
    serving.

## Alternatives Considered

### Source-path heuristic scanner (PR #16333 approach)

Walking `co_consts`, `vars(module)`, and `site.getsitepackages()` to distinguish "app wrapper
around a library" from "library decorator around an app" added ~350 lines of brittle code and
still failed on class decorators and inherited bound methods. **Rejected** in favor of
`inspect.unwrap` + `functools.partial` + `type(obj)` (~25 lines).

### Keeping `LocalSourcesWatcher` enabled for callable entrypoints

Discussed in the [product spec](./product-spec.md#reload-and-file-watching-options-considered).
**Rejected** because evicting watched modules while retaining the callable causes split-brain
`sys.modules` state and displays misleading "Source file changed" reruns that run stale code.

### Driving an event loop to finalize rejected async-generator / Task returns

PR #16333 added ~180 lines of event-loop and bounded-wait cancellation code in
`script_runner.py` to handle a sync wrapper that returns a running `Task` or an async generator
whose `finally` block awaits. **Rejected** as disproportionate complexity for an author misuse
that immediately fails the run; simple best-effort `close()`/`cancel()` before raising
`StreamlitAPIException` is sufficient.
