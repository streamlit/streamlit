# Advanced server configuration with st.App

Use `st.App` when a Streamlit app needs ASGI-level composition: custom HTTP routes, middleware, startup/shutdown hooks, programmatic secrets, custom exception handling, or mounting with another ASGI framework. It also lets a single-file app start with `python app.py` / `uv run app.py` via `App.run()`.

Do not use `st.App` for a simple app that only needs Streamlit UI and is launched with `streamlit run`. Use it when the app needs ASGI features, or must start with `python app.py` / `uv run app.py`—in that case, keep the UI in a separate Streamlit script (`st.App("streamlit_app.py")`) or a zero-argument callable (`st.App(main)`).

## Contents

- [When to use it](#when-to-use-it)
- [Basic ASGI wrapper](#basic-asgi-wrapper)
- [Direct Python launchers with App.run()](#direct-python-launchers-with-apprun)
- [Script paths](#script-paths)
- [Custom routes](#custom-routes)
- [Middleware](#middleware)
- [Lifespan hooks](#lifespan-hooks)
- [Mount another ASGI app inside Streamlit](#mount-another-asgi-app-inside-streamlit)
- [Mount Streamlit inside FastAPI](#mount-streamlit-inside-fastapi)
- [Programmatic secrets](#programmatic-secrets)
- [Error handling](#error-handling)
- [Limitations and cautions](#limitations-and-cautions)
- [References](#references)

## When to use it

Use `st.App` for:
- Custom REST or webhook endpoints alongside a Streamlit app
- HTTP middleware for security headers, request logging, authentication, CORS, or setting cookies on the HTTP response
- Startup/shutdown work through ASGI lifespan hooks
- Mounting FastAPI, Starlette, or another ASGI app beside Streamlit
- Mounting Streamlit inside a parent ASGI app
- Programmatically supplying secrets to `st.secrets`
- Custom script-error or network exception handling
- Single-file Python-executable apps (`python app.py` / `uv run app.py`, including PEP 723 inline dependencies) via `st.App(main)` and `app.run()`

Do not use it just to set ports, headless mode, theme options, or regular Streamlit config. Use `.streamlit/config.toml` or `streamlit run` flags for those.

To let an MCP client, such as an AI assistant or coding agent, use the app, don't build an MCP route with `st.App`. Enable `server.enableAgentApi` on the deployment the MCP client will reach (the API is then served wherever that app runs), and add `<app URL>/_stcore/agent/mcp` as a remote MCP server. The API is experimental, and callers get no more access than the app gives a browser. If the app trusts identity headers (`server.trustedUserHeaders`), the proxy must strip client-supplied copies on `/_stcore/agent/` too, not only on the WebSocket.

## Basic ASGI wrapper

Keep the Streamlit UI in a normal script, then create a separate ASGI wrapper.

```python
# streamlit_app.py
import streamlit as st

st.title("Dashboard")
st.write("This is the normal Streamlit script.")
```

```python
# asgi_app.py
import streamlit as st

app = st.App("streamlit_app.py")
```

Run with Streamlit's CLI when possible:

```bash
streamlit run asgi_app.py
```

`streamlit run` detects the ASGI app instance and runs it with Streamlit's uvicorn integration. You can also run it with an ASGI server directly:

```bash
uvicorn asgi_app:app --host 0.0.0.0 --port 8501
```

`st.App` is the official import path for the ASGI entry point.

## Direct Python launchers with `App.run()`

For single-file executable apps or shareable launchers that run with `python app.py`,
`uv run app.py`, or `uvx --with streamlit python app.py`, pass a zero-argument
synchronous callable to `st.App(main)` and call `app.run()` under a main guard:

```python
# /// script
# dependencies = [
#   "streamlit",
# ]
# ///
import streamlit as st


def main() -> None:
    st.title("Hello from a single file")


app = st.App(main)

if __name__ == "__main__":
    app.run(config={"server.port": 8502})
```

Like `streamlit run`, `App.run()` and an `st.App` served by an ASGI server read
`.streamlit/config.toml` and `STREAMLIT_*` environment variables, and environment
variables override `config.toml`. `app.run(config={...})` accepts programmatic config
overrides keyed by dotted config name when launching via `python app.py` or
`uv run app.py` (`streamlit run` and Uvicorn configure server options through their own
flags and config files). These values win over both `config.toml` and environment
variables. `app.run(config=...)` rejects unknown and sensitive keys; set sensitive
options such as `server.cookieSecret` in `config.toml` or a `STREAMLIT_*` environment
variable instead. All four launch modes work on the same file: `python app.py`,
`uv run app.py`, `streamlit run app.py`, and `uvicorn app:app`.

You can also pass a separate script path (`app = st.App("streamlit_app.py")`), but
avoid same-file `app = st.App(__file__)`: file-based scripts execute in a fake
`__main__` module, which re-enters `if __name__ == "__main__": app.run()`.

**Callable entrypoint caveats:**
- Local source file auto-reload is disabled; restart the process after edits or use
  `uvicorn app:app --reload` during development. `streamlit run` and `App.run()` still
  apply `config.toml` edits.
- Legacy `pages/` directories are ignored; use `st.navigation` and create `st.Page`
  objects inside the callable rather than at module import time. File-backed `st.Page`
  scripts use normal Python imports rather than implicitly adding the callable's
  directory to `sys.path`.
- Async functions, generators, callables requiring arguments (bind them with
  `functools.partial`), and non-file-backed callables (REPL, `python -c`, `exec()`)
  are rejected.
- Streamlit magic does not rewrite bare expressions inside the callable; call
  `st.write(...)` explicitly.
- Module globals and closure cells are shared across reruns and sessions; store
  per-session state in `st.session_state`.
- The module is imported before the runtime starts, so each module-scope
  `@st.cache_data` logs a harmless `No runtime found` warning at startup; calls from
  the callable still use the real cache.

## Script paths

`script_path` accepts a path (`str | Path`) or a callable defined in a `.py` file on
disk (which anchors `app.script_path`, `/app/static/`, and relative `st.Page` paths to
the callable's source file). Relative path resolution depends on how the app starts:
- `streamlit run asgi_app.py` and `App.run()` resolve relative paths from the launcher.
- `uvicorn asgi_app:app` resolves relative paths from the current working directory.

Use an absolute path if a path-based wrapper may be imported from different directories.

## Custom routes

Add Starlette routes when the app needs lightweight API endpoints.

```python
import streamlit as st
from starlette.responses import JSONResponse
from starlette.routing import Route


async def health(request):
    return JSONResponse({"status": "ok"})


async def data(request):
    return JSONResponse({"items": ["apple", "banana", "cherry"]})


app = st.App(
    "streamlit_app.py",
    routes=[
        Route("/api/health", health),
        Route("/api/data", data),
    ],
)
```

User routes are added before Streamlit's internal routes, but they cannot conflict with reserved Streamlit route prefixes:
- `/_stcore/`
- `/media/`
- `/component/`
- `/static/`

Prefer namespaced routes such as `/api/...` or `/webhook/...`.

## Middleware

Add Starlette middleware for request/response behavior around the whole app.

```python
import streamlit as st
from starlette.middleware import Middleware
from starlette.middleware.base import BaseHTTPMiddleware


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
        return response


app = st.App(
    "streamlit_app.py",
    middleware=[Middleware(SecurityHeadersMiddleware)],
)
```

User middleware runs before Streamlit's internal middleware on requests and after it on responses.

To set a cookie when the page loads, call `response.set_cookie(...)` in middleware. Pass `httponly=True` and an explicit `samesite`. Pass `secure=True` only when the app is served over HTTPS; it drops the cookie on local HTTP. Starlette leaves `httponly` and `secure` off. User middleware runs on every HTTP response, including static assets and `/_stcore/*`, so set the cookie on the app page response or only when it is missing.

- Middleware runs on HTTP requests, not script reruns, so it cannot set a cookie after a widget interaction.
- The script reads cookies with the read-only `st.context.cookies`, which reflects the initial request.
- Use a cookie component only when the script must read or change cookies after the page loads. For sign-in, prefer `st.login`. See [third-party-components.md](third-party-components.md).

## Lifespan hooks

Use lifespan hooks for process-level startup/shutdown work, not per-user session state. A common pattern is to preload shared cached resources or data before the first browser session connects.

```python
# resources.py
import streamlit as st


@st.cache_resource
def get_database():
    return connect_to_database()


@st.cache_data
def load_reference_data():
    return fetch_reference_data()
```

```python
# asgi_app.py
from contextlib import asynccontextmanager

import streamlit as st


@asynccontextmanager
async def lifespan(app):
    # Import cached functions after st.App has started the Streamlit runtime.
    from resources import get_database, load_reference_data

    print("Starting Streamlit ASGI app...")
    get_database()  # Warm st.cache_resource.
    load_reference_data()  # Warm st.cache_data.
    yield {"ready": True}
    print("Shutting down Streamlit ASGI app...")


app = st.App("streamlit_app.py", lifespan=lifespan)
```

Put cached functions in a shared module when both the Streamlit script and the ASGI wrapper need to call them. For per-user state inside the Streamlit script, use `st.session_state`.

Import and call cached functions inside the lifespan hook rather than at launcher module
scope. The launcher module is imported before Streamlit starts its runtime, so a module-scope
`@st.cache_data` decoration is validated against a temporary in-memory storage manager and
logs a `No runtime found` warning (`@st.cache_resource` doesn't use that decoration-time
path). Either way, the real cache storage is only selected when a cached function is first
called, so warming inside the lifespan—after the runtime has started—uses the real cache and
avoids the warning.

If ASGI routes or middleware need process-level state that is not a Streamlit resource, the lifespan context manager may yield a dictionary. Those values are stored on `app.state` (`app.state["ready"]` in the example above).

### Scheduled background refresh for specific keys

`refresh_mode="background"` is the simplest way to avoid blocking on expiration when
slightly stale data is acceptable. It is access-driven, however: refresh starts only when a
call observes an expired entry, and that call receives the stale value.

For advanced cases that need the server to initiate refreshes even without user traffic, use
a lifespan task to periodically call the cached function with the arguments for each key that
should stay warm. Calls made while an entry is fresh are cheap cache hits. The first scheduled
call after its `ttl` returns the stale value to the task and triggers a deduplicated background
refresh for that specific key. Run synchronous cached functions in a worker thread (via
`anyio`, already a Streamlit dependency) so they don't block the ASGI event loop.

```python
# resources.py
import streamlit as st


@st.cache_data(ttl="10m", refresh_mode="background")
def load_metrics(dataset):
    return fetch_metrics(dataset)
```

```python
# asgi_app.py
import logging
from contextlib import asynccontextmanager

import anyio
import streamlit as st

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app):
    # The Streamlit runtime is available when the user lifespan starts.
    from resources import load_metrics

    async def touch_periodically():
        while True:
            await anyio.sleep(60)
            try:
                # Only touch the cache entry for load_metrics("dashboard").
                await anyio.to_thread.run_sync(load_metrics, "dashboard")
            except Exception:
                logger.exception("Scheduled cache refresh failed")

    # Warm this specific key before serving requests. Unlike the periodic loop,
    # this initial warm isn't wrapped in try/except, so a failure aborts startup.
    await anyio.to_thread.run_sync(load_metrics, "dashboard")

    async with anyio.create_task_group() as task_group:
        task_group.start_soon(touch_periodically)
        try:
            yield
        finally:
            task_group.cancel_scope.cancel()


app = st.App("streamlit_app.py", lifespan=lifespan)
```

This pattern works for global `st.cache_data` and `st.cache_resource` entries whose argument
combinations are known to the scheduler. Each argument combination is a separate cache key,
so touching `load_metrics("dashboard")` does not refresh or invalidate entries for other
datasets.

Keep these caveats in mind:

- **This does not refresh before the TTL.** Calls made while the entry is fresh return the
  current value without executing the cached function. Polling controls how soon the server
  notices expiration and triggers background refresh.
- **Poll comfortably below the stale window.** By default, background refresh serves the
  stale value for one extra `ttl`; past `2 × ttl` the entry is hard-evicted and the next
  call (including a scheduled touch) blocks on a foreground recompute. The
  `runner.cacheBackgroundRefreshTTLMultiplier` option changes that bound to `M × ttl`.
  Keep the polling interval well under `(M - 1) × ttl` so several touches land in the
  stale grace window. With the default `M = 2.0` that is well under `ttl`; with
  `M = 1.5`, poll comfortably below `0.5 × ttl` — a `0.75 × ttl` cadence can jump from
  fresh to hard expiry without triggering a background refresh.
- **Stale values remain possible.** The scheduled touch preserves the last good value while
  refreshing, but users can receive it until the refresh completes. If uninterrupted,
  atomically replaced fresh reads are required, refresh a shared external store instead.
- **Each worker warms independently.** Lifespan tasks run once per ASGI process, so a
  multi-worker deployment runs and warms every process on its own schedule.

## Mount another ASGI app inside Streamlit

Use `Mount` when Streamlit should own the root URL and another ASGI app should live under a subpath.

```python
import streamlit as st
from fastapi import FastAPI
from starlette.routing import Mount

api = FastAPI()


@api.get("/health")
async def health():
    return {"status": "ok"}


app = st.App(
    "streamlit_app.py",
    routes=[Mount("/api", app=api)],
)
```

With this structure, the Streamlit app is served at `/` and the FastAPI routes are served under `/api`.

## Mount Streamlit inside FastAPI

When a parent ASGI framework owns the root app, pass Streamlit's lifespan to the parent so the Streamlit runtime starts and stops correctly.

```python
import streamlit as st
from fastapi import FastAPI

streamlit_app = st.App("streamlit_app.py")
api = FastAPI(lifespan=streamlit_app.lifespan())


@api.get("/api/data")
async def get_data():
    return {"data": [1, 2, 3]}


api.mount("/dashboard", streamlit_app)
```

Run the parent app with an ASGI server:

```bash
uvicorn asgi_app:api --host 0.0.0.0 --port 8501
```

Only call `streamlit_app.lifespan()` when a parent ASGI framework will manage the lifecycle. Do not call `lifespan()` and then serve that same `App` standalone.

## Programmatic secrets

Use `secrets=` to programmatically supply values that the Streamlit script should read through `st.secrets`.

```python
import os

import streamlit as st

app = st.App(
    "streamlit_app.py",
    secrets={
        "database": {
            "host": os.environ["DB_HOST"],
            "password": os.environ["DB_PASSWORD"],
        }
    },
)
```

Programmatic secrets are shallow-merged with file-based secrets, and programmatic values win at the top level.

## Error handling

Use `exception_handlers` for ASGI/network-layer exceptions from custom routes.

```python
import streamlit as st
from starlette.responses import JSONResponse
from starlette.routing import Route


class ApiError(Exception):
    pass


async def route_that_fails(request):
    raise ApiError("bad request")


async def api_error_handler(request, exc):
    return JSONResponse({"error": str(exc)}, status_code=400)


app = st.App(
    "streamlit_app.py",
    routes=[Route("/api/fail", route_that_fails)],
    exception_handlers={ApiError: api_error_handler},
)
```

Use `on_script_error` for uncaught exceptions from the Streamlit script or widget callbacks.

```python
import streamlit as st


def handle_script_error(exc):
    st.error("Something went wrong.")
    return True  # Suppress the default exception display.


app = st.App("streamlit_app.py", on_script_error=handle_script_error)
```

Return `True` from `on_script_error` only when the handler shows its own user-facing error UI. Return `False` or `None` to let Streamlit show the normal exception display.

## Limitations and cautions

- Hosting multiple `App` instances with different `script_path` values in the same process is not supported.
- Lifespan hooks run once per process, not once per browser session.
- Custom routes and middleware run in the ASGI server context; Streamlit widget APIs belong in the Streamlit script or callable entrypoint.

## References

- [Starlette documentation](https://www.starlette.io/)
- [Uvicorn documentation](https://www.uvicorn.org/)
- [st.App](https://docs.streamlit.io/develop/api-reference/server/st.app)
