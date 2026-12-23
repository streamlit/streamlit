# Deploying Streamlit apps

Streamlit is a stateful server. Each browser tab holds one long-lived WebSocket to the process that serves it, and the tab's session lives in that process's memory: `st.session_state`, uploaded files, media, and session-scoped caches. Most production problems come from infrastructure built for short, stateless HTTP requests. Read this before you write or review a Dockerfile, a Kubernetes manifest, a reverse proxy or load balancer config, or a hosting platform's settings.

## Contents

- [How a session uses the network](#how-a-session-uses-the-network)
- [Proxies and load balancers](#proxies-and-load-balancers)
- [Multiple replicas](#multiple-replicas)
- [Health checks, restarts, and deploys](#health-checks-restarts-and-deploys)
- [Production settings](#production-settings)
- [Long-running work](#long-running-work)
- [Diagnosing disconnects](#diagnosing-disconnects)
- [References](#references)

## How a session uses the network

- The app's WebSocket is served at `/_stcore/stream`. Static files, media, file uploads, and the health check (`/_stcore/health`) are plain HTTP requests to the same origin.
- The server pings each open WebSocket every 30 seconds (`server.websocketPingInterval`). An `st.App` served by another ASGI server uses that server's setting instead, such as uvicorn's `--ws-ping-interval`.
- When the connection drops, the browser reconnects on its own. If it reaches the same process within `server.disconnectedSessionTTL`, it keeps its session. A script run that was in progress stops at its next Streamlit command and reruns from the top, without any button click, form submit, or chat input that started it.
- A reconnect starts a new session with empty state when it reaches a different process, arrives after the TTL, or arrives after its session was evicted. The process keeps at most 128 disconnected sessions at a time and evicts the least recently used one when full (for example, when a proxy restart drops every connection on a busy replica).
- Phones and laptops drop the connection when they lock or sleep, often for longer than the default TTL of 120 seconds. Raise `server.disconnectedSessionTTL` if users should find their state again after a longer break. Each stored session keeps its state and uploads in memory until then.

## Proxies and load balancers

Every hop between the browser and Streamlit (CDN, load balancer, ingress, reverse proxy, corporate proxy) must allow:

- **WebSocket upgrades.** `Upgrade` and `Connection` are hop-by-hop headers, so each proxy must forward them explicitly and use HTTP/1.1 toward its upstream. Response caching on the app's route and TLS-inspecting corporate proxies often break the upgrade. Symptom: the page loads, but the app never connects.
- **The browser's `Host` header.** The server rejects the WebSocket handshake (HTTP 403, with a "disallowed Origin or Host header" warning in its log) when `server.allowedHosts` is set and doesn't list `Host`, or when the `Origin` host doesn't match `Host` and `server.corsAllowedOrigins` doesn't list it. Forward the original `Host`, and list it in `server.allowedHosts` if you set that option. If a hop must rewrite `Host`, list the public origin in `server.corsAllowedOrigins`.
- **Idle timeouts longer than the ping interval.** Pings reset idle timers, so an idle timeout well above 30 seconds works with the default interval. Lower `server.websocketPingInterval` only when a hop's idle timeout can't be raised.
- **No short limit on total duration.** Some hops cap how long one request or connection may last, however active it is: request timeouts on serverless and container platforms, backend or stream timeouts on load balancers, and periodic restarts of edge and proxy nodes. Pings don't help here. Raise the limit as far as the platform allows, and expect a reconnect at that interval.
- **Request bodies larger than the largest file you accept.** An upload's multipart body is slightly larger than the file, and both the hop and Streamlit compare the whole body with their limit. Leave headroom above the largest file in each hop's limit and in `server.maxUploadSize`, or the largest uploads fail with HTTP 413.
- **The full path, if the app lives under a prefix.** Set `server.baseUrlPath` to the prefix and forward both HTTP and WebSocket requests with the prefix kept, not stripped.

## Multiple replicas

- **One Streamlit process per replica.** Don't run several workers on one port (for example `uvicorn --workers` or `gunicorn -w`): requests from one tab would reach processes that don't hold its session.
- **Sticky sessions for every path.** Media and upload requests are plain HTTP and must reach the replica that holds the tab's WebSocket session. Prefer cookie-based affinity; IP-based affinity puts every user behind one NAT or VPN on the same replica.
- **Affinity is best-effort.** Restarts, deploys, scale-in, and unhealthy instances move users to another replica, where they start a new session. Keep state that must survive this outside the process, for example in a database or object storage, or in `st.query_params` for small values.
- **The same cookie secret on every replica:** `[auth].cookie_secret` in secrets when the app uses `st.login`, otherwise `server.cookieSecret`.

## Health checks, restarts, and deploys

- Point health checks at `/_stcore/health`, which returns `200` once the server accepts connections. With `server.baseUrlPath`, the path starts with that prefix.
- Restarting the process ends every session on it, and a failing liveness check restarts the process. Give liveness checks a generous timeout and failure threshold: CPU-heavy script runs hold the GIL and can slow every response, including the health check. Use a readiness check to keep traffic away from a process that isn't ready, and a startup check or longer initial delay when imports are slow.
- Deploys end every session too. Connection draining waits for in-flight requests, but a WebSocket never finishes, so it's cut when the drain period ends and the browser reconnects to a new process.

## Production settings

Set these in the deployed `.streamlit/config.toml`, or as `STREAMLIT_<SECTION>_<OPTION>` environment variables (for example `STREAMLIT_CLIENT_SHOW_ERROR_DETAILS=type`):

- **`client.showErrorDetails`:** the default `"full"` shows every viewer the message and traceback of an uncaught exception. Use `"type"` or `"none"` to keep those details in the server log only. `st.exception()` ignores this option, so for exceptions you catch, log the details on the server and show viewers a generic message.
- **`server.fileWatcherType = "none"`:** deployed code doesn't change while the process runs, so file watching only costs CPU and file handles.
- **`server.headless = true`:** don't try to open a browser on startup. It's the default on Linux without a display, but setting it makes the intent explicit.
- **`client.toolbarMode = "viewer"`:** always hides developer options such as rerun and clear cache. The default `"auto"` shows them only on `localhost`, which includes port forwarding, and to developers on Streamlit Community Cloud.
- **Security defaults:** keep `server.enableXsrfProtection` and `server.enableCORS` on, and fix proxy problems by forwarding headers or listing origins instead. Set `server.allowedHosts` to the public hostnames to guard against DNS rebinding. Terminate TLS at the proxy; `server.sslCertFile` isn't meant for production.
- **Identity headers:** with `server.trustedUserHeaders`, the proxy must set those headers and strip copies the client sent. Anyone who can reach Streamlit directly can otherwise claim any identity.
- **Secrets:** mount `secrets.toml` at runtime, or point `secrets.files` at a mounted file or a Kubernetes secrets directory, instead of building secrets into the image. With `st.login`, set `[auth].redirect_uri` to the public callback URL: the app's public URL, including any `server.baseUrlPath` prefix, followed by `/oauth2callback`. Register the same URL with your provider.
- **Metrics:** `/_stcore/metrics` reports session and cache statistics without authentication. Scrape it from inside your network, and block it at the public edge if those numbers shouldn't be public.
- **Performance:** install `streamlit[performance]` for a faster HTTP parser and event loop, and bound cache growth (see `performance.md`).

## Long-running work

A script run belongs to one browser connection. A dropped connection stops it, and a new session can't see it. The reconnect reruns the script from the top, but work behind a button, form, or chat input doesn't start again. Keep script runs short:

- Hand work that takes longer than a few seconds to a job queue, a worker service, or the warehouse's asynchronous queries, and poll for the result in a fragment.
- Keep the job ID in `st.query_params`, so that a new session after a restart or deploy can find the job again, or in `st.session_state` if a new session may start over.
- Store results outside the session, so a rerun or a new session reads them instead of recomputing. A database or object storage survives restarts and serves every replica; a global `@st.cache_data` function only serves its own process.

```python
import streamlit as st

from jobs import get_job, submit_job  # Your job queue or warehouse client

if st.button("Build report"):
    st.query_params["job_id"] = submit_job("report")


@st.fragment(run_every="5s")
def report_progress(job_id):
    job = get_job(job_id)
    if job.done:
        # Rerun the whole app, which shows the result and stops this polling
        st.rerun()
    st.progress(job.progress, text="Building report...")


job_id = st.query_params.get("job_id")
if job_id is not None:
    # Query parameters come from the browser: check that this user may see the job
    job = get_job(job_id)
    if job.done:
        st.dataframe(job.result)
    else:
        report_progress(job_id)
```

## Diagnosing disconnects

- The browser console logs each WebSocket close with its close code. Code 1006 means the connection closed without a WebSocket close frame, usually because a proxy, load balancer, or the network dropped it. The server reports the same drop as 1005 or 1006.
- The server logs a warning when a dropped connection stops a script run, with the close code and how long the connection lasted.
- The server logs "its previous session is no longer available" when a browser reconnects and loses its session state. Outside of restarts and deploys, check the TTL, sticky sessions, and the limit of 128 disconnected sessions per process.
- Connections that drop after the same duration point to a timeout on one hop. Compare that duration with each hop's idle and total-duration limits.
- To find the hop, connect to the container directly (for example with port forwarding) and compare it with the public URL.

## References

- [Scaling and production deployment](https://docs.streamlit.io/deploy/concepts/production-scaling) - Sizing, sticky-session examples, proxy settings, and health checks
- [Client-server architecture](https://docs.streamlit.io/develop/concepts/architecture/architecture) - WebSockets, sessions, and session affinity
- [Deploy with Docker](https://docs.streamlit.io/deploy/tutorials/docker) and [Deploy with Kubernetes](https://docs.streamlit.io/deploy/tutorials/kubernetes) - Step-by-step tutorials
- [config.toml](https://docs.streamlit.io/develop/api-reference/configuration/config.toml) - All `server.*` options
