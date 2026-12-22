---
author: sfc-gh-lwilby-1
created: 2026-12-21
---

# Reuse one Snowpark session per Snowflake connection

## Summary

`st.connection("snowflake").session()` returns the same Snowpark session on every call,
instead of creating a new one each time. Apps can call `conn.session()` wherever they need
a session, instead of storing it themselves. The signature doesn't change, and apps keep
today's behavior when the installed Snowpark can't share a session safely.

## Problem

`conn.session()` creates a new Snowpark `Session` on every call outside Streamlit in
Snowflake (SiS) on warehouses, and nothing closes it. Snowpark keeps every open session in
a process-wide set, so sessions pile up for the life of the process. That causes two
problems:

- **`get_active_session()` breaks.** Once there are two sessions, Snowpark's
  `get_active_session()` raises "more than one active session". On SiS container runtimes,
  the runtime's replacement logs in again instead. This affects any app or library code
  that calls it.
- **Workarounds break other features.** To avoid this, apps and frameworks cache the
  session themselves, usually in `st.session_state`. For example, a Snowflake data science
  framework calls its session getter dozens of times per run and keeps one session per
  viewer in session state. Code running in the background can't read session state, so
  those apps can't move their queries off the script thread.

Caching the session is a correct workaround today, so this is the gap described in `$53`:
apps add the same caching code because Streamlit doesn't share the session.

## Proposal

### API

No API change. The docstring changes from "Create a new Snowpark session" to "Get the
Snowpark session for this connection".

```python
conn = st.connection("snowflake")

# Call it wherever a session is needed, including in cached functions and threads.
df = conn.session().table("orders").filter("amount > 100").to_pandas()
```

### Behavior

- **One session per connection.** The first call creates a session over the connection's
  connector connection. Later calls, from any thread, return the same session. A standard
  connection is shared by all users of the app, so they share its session. A caller's
  rights connection belongs to one Streamlit session, so its Snowpark session does too, and
  using it from another Streamlit session still raises. As today, a thread you start needs
  that session's context, attached with `add_script_run_ctx`, to use a caller's rights
  connection.
- **Only when sharing is safe.** A session is shared only when Snowpark's thread-safe mode
  is on. That needs `snowflake-snowpark-python` 1.24.0 or later and the
  `PYTHON_SNOWPARK_ENABLE_THREAD_SAFE_SESSION` parameter, which is on by default. An account
  can turn it off, and Streamlit still supports Snowpark 1.17.0. Otherwise each call gets a
  new session, exactly as today. Without thread-safe mode, threads sharing a session share
  one cursor and can silently get each other's query results.
- **Lifetime.** The session lives as long as its connection. After `conn.reset()`, including
  automatic resets when a query retries a lost connection, the next call creates a new
  session. The old session isn't closed, because other threads may still be using it.
  Closing the session also closes the connection, as it does today; the next call then
  reconnects and creates a new session. The docstring tells apps not to close it.
- **SiS on warehouses** is unchanged: `session()` returns `get_active_session()`.

### What callers now share

The connector connection and its server-side Snowflake session are already shared by every
caller of a connection: `ALTER SESSION` settings, `session.query_tag`, role, warehouse,
temp tables, and `close()`. Reuse adds the client-side state on the Snowpark `Session`
object:

- `session.conf` settings.
- Imports and packages added with `session.add_import()` and `session.add_packages()`.
- `session.query_history()`, which now records the queries of every caller, including other
  viewers on a standard connection.

The docstring lists these and suggests per-call options where they exist, such as
`statement_params` on DataFrame actions and `imports` and `packages` on
`session.udf.register()`. Code that needs isolated state can create its own session:

```python
from snowflake.snowpark import Session

session = Session.builder.configs({"connection": conn.raw_connection}).create()
```

### Compatibility

This changes existing behavior on purpose (`$42`): `conn.session() is conn.session()` is
now `True`, and the state above is shared. We expect few apps to depend on separate
sessions, because the per-call sessions already shared the connection and its server-side
state, and keeping several of them breaks `get_active_session()`. The way back for code
that needs its own session is the one-line builder call above, which needs no new
parameter. Release notes call out the change.

Sharing one object between callers follows `$41`: a connection is already a shared
resource cached by `st.connection`, and the session lives and ends with it.

## Options considered

**Reuse when thread-safe, with no new parameter** ✅ PREFERRED. The common call becomes
safe and cheap without any change to app code, and code written from memory benefits too.

**Keep a new session per call and document caching.** Docs alone don't change code that
agents and users already write, and every app keeps its own caching, usually in session
state.

**An opt-in parameter, such as `conn.session(shared=True)`.** Users have to know to pass
it, and forgetting it brings back the failures above without an error. An opt-out isn't
needed either, because building a separate session takes one line.

**A session or connection pool.** Sessions over one connection add no isolation of
server-side state, and extra connections each cost a login. A benchmark of 1 to 16 concurrent threads found no difference in query time
between one shared session and a session per thread, so a pool wouldn't make queries
faster.

## Out of scope

- Closing the previous session after a reset. Other threads may still be using it, so it
  stays registered with Snowpark until it's garbage-collected.
- Changes to `SQLConnection.session`, which returns a new SQLAlchemy session that callers
  use as a context manager.

## Checklist

| Item                         | ✅ or comment                                                                                                                                  |
|------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| Works on SiS, Cloud, etc?    | ✅ Local, Cloud, and SiS container runtimes. SiS on warehouses is unchanged.                                                                    |
| No breaking API changes      | ✅ The signature is unchanged. The behavior change is described in [Compatibility](#compatibility).                                             |
| No new dependencies          | ✅ No new dependency, and the Snowpark minimum stays at 1.17.0.                                                                                  |
| Metrics collected            | Existing query telemetry. Each created session is watched once.                                                                                |
| Any security/legal impact?   | Shared `query_history()` exposes other viewers' SQL text and query IDs on a standard connection. Caller's rights sessions stay per viewer.     |
| Any docs changes needed?     | ✅ The `session()` docstring, and a release note.                                                                                                 |
