---
author: sfc-gh-lwilby-1
created: 2026-12-21
---

# Reuse one Snowpark session per Snowflake connection

## Summary

`st.connection("snowflake").session()` returns the same Snowpark session on every call,
instead of creating a new one each time. Apps can call `conn.session()` wherever they need
a session, instead of storing it themselves. The signature doesn't change, and apps keep
today's behavior when Snowpark can't share a session safely.

## Problem

`conn.session()` creates a new Snowpark `Session` on every call outside Streamlit in
Snowflake (SiS) on warehouses, and nothing closes it. Snowpark keeps every open session in
a process-wide set, so sessions pile up for the life of the process. That causes two
problems:

- **`get_active_session()` breaks.** Once there are two sessions, Snowpark's
  `get_active_session()` raises "more than one active session". On SiS container runtimes,
  the runtime replaces `get_active_session()` with a version that opens a new login instead.
  This affects any app or library code that calls it.
- **Workarounds break other features.** To avoid this, apps and frameworks cache the
  session themselves, usually in `st.session_state`. For example, a Snowflake data science
  framework calls its session getter dozens of times per run and keeps one session per
  viewer in session state. Code running in the background can't read session state, so
  those apps can't move their queries off the script thread.

Every app repeats the same caching code because Streamlit doesn't share the session, which
is the gap described in `$53`.

## Proposal

### API

The signature and return type stay the same. When Snowpark's thread-safe mode is on,
repeated calls return the same session; otherwise, and in SiS on warehouses, calls keep
today's behavior. The docstring changes from "Create a new Snowpark session" to "Get the
Snowpark session for this connection".

```python
conn = st.connection("snowflake")

# Call it wherever a session is needed, including in cached functions and threads.
# Threads using a caller's rights connection still need add_script_run_ctx.
df = conn.session().table("orders").filter("amount > 100").to_pandas()
```

### Behavior

- **One session per connection.** The first call creates a session over the connection's
  connector connection. Later calls, from any thread, return the same session. A standard
  connection is shared by all users of the app, so they share its session. A caller's
  rights connection belongs to one Streamlit session, so its Snowpark session does too.
  Calling `conn.session()` from another Streamlit session still raises. The returned
  Snowpark `Session` object isn't checked itself, so, as with the connection, apps must keep
  it out of global variables and global caches. As today, a thread you start needs the
  session's context, attached with `add_script_run_ctx`, to use a caller's rights
  connection.
- **Only when sharing is safe.** A session is shared only when Snowpark's thread-safe mode
  is on, because without it, threads sharing a session share one cursor and can silently
  get each other's query results. Thread-safe mode needs `snowflake-snowpark-python` 1.24.0
  or later and the `PYTHON_SNOWPARK_ENABLE_THREAD_SAFE_SESSION` parameter, which is on by
  default but can be turned off per account. Streamlit still supports Snowpark 1.17.0. When
  the mode is off, each call gets a new session, exactly as today.
- **Lifetime.** The session lives as long as its connection. After `conn.reset()`, including
  automatic resets when a query retries a lost connection, the next call creates a new
  session. The old session isn't closed, because other threads may still be using it.
  When Streamlit releases the connection and calls `conn.close()`, on a `ttl` expiry, a
  cache clear, or the end of a caller's rights viewer's session, it closes the shared
  session along with the connector, so the session doesn't stay registered with Snowpark.
- **Closing.** Closing the session, including through `with conn.session() as session:`,
  closes the shared connection too, as it does today, and fails other callers' in-flight
  queries. The docstring tells apps not to close it. When the shared session was closed,
  the next call reconnects and creates a new session. Without thread-safe mode, where the
  session isn't shared, a closed connection stays closed until `conn.reset()`, as today. In
  SiS on warehouses, the runtime manages the session.
- **`get_active_session()`.** It works while the process has one Snowpark session: one
  standard connection with thread-safe mode on, and no reset since its session was created.
  Any second registered session brings back today's behavior: raising, or opening a new
  login on SiS container runtimes. Several standard connections, thread-safe mode off, a
  reset, or a separate session created with `Session.builder` each leave more than one
  session. Snowpark keeps every session registered until it's closed or the process exits.
  Apps should call `conn.session()` instead.
- **Caller's rights sessions aren't registered.** Snowpark's lookup returns the only
  registered session without checking who it belongs to, so a registered caller's rights
  session could let other viewers run queries as that viewer. `session()` unregisters each
  caller's rights session as it's created, holding Snowpark's registry lock so no lookup
  sees it in between. `get_active_session()` and other Snowpark APIs that use the active
  session, such as Snowpark pandas, never get one. Apps pass it explicitly, for example
  through the `session` parameter of `@udf`. The docstring limits the `Session.builder`
  recipe to standard connections, because a session created that way stays registered.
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
`session.udf.register()`. Code that needs its own client-side state can create its own
session. It still shares the connection's server-side state, transactions, and lifetime,
so closing it also closes the connection. Code that needs those isolated needs its own
connection.

```python
from snowflake.snowpark import Session

session = Session.builder.configs({"connection": conn.raw_connection}).create()
```

Snowpark registers this session too, so create it once rather than on every rerun. It's
tied to the connector it was built on, so it stops working after the connection resets or
closes; create a new one then.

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
server-side state, and extra connections each cost a login. A benchmark of 1 to 16
concurrent threads found no difference in query time between one shared session and a
session per thread, so a pool wouldn't make queries faster.

## Out of scope

- Closing the previous session after a reset. Other threads may still be using it, so it
  stays registered with Snowpark until the process exits.
- Changes to `SQLConnection.session`, which returns a new SQLAlchemy session that callers
  use as a context manager.

## Checklist

| Item                         | ✅ or comment                                                                                                                                  |
|------------------------------|------------------------------------------------------------------------------------------------------------------------------------------------|
| Works on SiS, Cloud, etc?    | ✅ Local, Cloud, and SiS container runtimes. SiS on warehouses is unchanged.                                                                    |
| No breaking API changes      | ✅ The signature is unchanged. The behavior change is described in [Compatibility](#compatibility).                                             |
| No new dependencies          | ✅ No new dependency, and the Snowpark minimum stays at 1.17.0.                                                                                  |
| Metrics collected            | Existing query telemetry. Each created session is watched once.                                                                                |
| Any security/legal impact?   | Shared `query_history()` exposes other viewers' SQL text and query IDs on a standard connection. Caller's rights sessions stay per viewer and are kept out of `get_active_session()`. |
| Any docs changes needed?     | ✅ The `session()` docstring, and a release note.                                                                                                 |
