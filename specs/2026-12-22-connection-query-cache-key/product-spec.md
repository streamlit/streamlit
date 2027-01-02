---
author: sfc-gh-lwilby-1
created: 2026-12-22
---

# Stable cache keys for `conn.query()`

## Summary

`conn.query()` on the built-in SQL and Snowflake connections caches results per connection
object, so when `st.connection()` replaces the object, the new one can't reuse any results
cached by the old one. This spec
keys query results on what determines them instead: the connection's class, name, secrets,
and `st.connection` keyword arguments. Results then survive a connection replacement, and
still refresh when the connection's configuration changes.

## Problem

`SQLConnection.query()` and `SnowflakeConnection.query()` cache with `st.cache_data`. Besides
the SQL and its parameters, the cache key includes `_connection_instance_id`, a random UUID
that `BaseConnection.__init__` creates for each connection object. A new object means a new
UUID, so every query misses.

`st.connection()` caches the connection object with `st.cache_resource` and creates a new one
when:

- the connection's `ttl` expires. When `ttl` is omitted, the server default
  `runner.connectionDefaultTTL` applies to every connection type, including caller's-rights
  connections. The Streamlit container runtime in Streamlit in Snowflake (SiS) sets a default
  for every `st.connection` call
  ([#17248](https://github.com/streamlit/streamlit/pull/17248)). That default is reported to
  be 30 minutes, but the value isn't verified.
- `max_entries` evicts it.
- `st.cache_resource.clear()` runs.
- the same connection is requested with a different `ttl` or `max_entries`. Each pair of
  values gets its own cached object.

A query cached with `ttl="12h"` therefore lives for at most the connection's lifetime. Results
from the replaced object stay in memory until their own `ttl` expires, and that never happens
for queries without a `ttl`. An app whose connection expires on a schedule keeps another full
set of unreachable results each time.

The current key also misses a change that should produce new results. When the
connection's section of `secrets.toml` changes, `_on_secrets_changed` calls `reset()` on the
same object. The UUID stays the same, so `conn.query()` keeps returning results fetched with
the old configuration until their `ttl` expires.

These problems justify the change on their own.
[Cache prefetch](https://github.com/streamlit/streamlit/pull/18519) also depends on it.
Its prepared queries live in shared modules and usually have long `ttl` values, so each
connection replacement would discard the entries they prefetched.

## Proposal

### The new key

The built-in `query()` methods pass a connection identity to the cache instead of the
per-object UUID. The identity contains:

| Part | Source |
|---|---|
| Connection class | Module and qualified name of the connection's class |
| Connection name | The resolved name, after `env:` lookup |
| Secrets | A hash of the connection's current `[connections.<name>]` section. `BaseConnection` already recomputes this hash when secrets change. |
| Keyword arguments | The `**kwargs` that `BaseConnection.__init__` receives and passes to `_connect` |

The rest of the cache key doesn't change: the SQL, `params`, the query's `ttl`, and, for
`SQLConnection`, the `pandas.read_sql` arguments.

The keyword arguments enter as a digest made with the hasher that `st.connection` already
uses for its own `st.cache_resource` key. As in that key, arguments whose names start with
`_` are skipped, so two connections that `st.connection` treats as the same object also share
an identity. Credentials never appear in the key in plain text. `BaseConnection` computes the
digest once, when the object is created, so later changes to a mutable argument don't change
the key. If the arguments can't be hashed, for example on a connection constructed directly
outside `st.connection`, the connection falls back to the per-object key it uses today.

When secrets change, `BaseConnection` resets the raw connection before it updates the
secrets hash, so queries that start after the change use a new connection. A reconnect that
was already in progress when secrets changed can still store a connection opened with the
old secrets. Queries on it then cache old results under the new hash until their `ttl`
expires. The raw connection has the same race today. Secrets rarely change while an app is
serving viewers, so the implementation doesn't add locking to close it.

### What changes the key

| Event | Today | Proposed |
|---|---|---|
| Connection `ttl` expires or `max_entries` evicts it | New key, results lost | Same key |
| `st.cache_resource.clear()` | New key, results lost | Same key |
| Same connection requested with a different `ttl` or `max_entries` | New key | Same key |
| `conn.reset()`, including reset by the built-in retries | Same key | Same key |
| The connection's secrets section changes | Same key, stale results | New key |
| Different `st.connection` keyword arguments, name, or class | New key | New key |
| `st.cache_data.clear()` or "Clear cache" | Results cleared | Results cleared |

`conn.reset()` drops the raw connection and keeps the object, so its key doesn't change
today. It still doesn't change under this proposal, because nothing that `reset()` touches
is part of the identity.

Configuration that Streamlit doesn't read, such as Snowflake's `connections.toml`,
environment variables, or the SiS session, isn't part of the identity. When it changes,
results stay cached until their `ttl` expires or the cache is cleared. `st.connection` keeps
the existing connection object when this configuration changes too.

Connections whose data lives in the connection itself, such as an in-memory SQLite database,
lose that data when the connection is replaced, while cached results from before the
replacement remain. This is a known limitation: such connections rarely expire, and the
query `ttl` bounds how long the old results are served.

### Caller's-rights and session-scoped connections

A caller's-rights connection acts as the viewer, and the viewer's identity isn't part of the
key. Its results stay isolated only because `SnowflakeConnection.query()` caches in the
connection's scope (`scope=self.scope()`), which is `"session"` for caller's-rights
connections. With the new key, results survive a successful connection replacement within
the same session and are still never shared between sessions. A replacement can still fail
as it does today, for example when the viewer's token has expired, because `st.connection`
opens the new connection before `query()` checks its cache.

`SQLConnection.query()` caches in the global scope regardless of the connection's scope.
Today a session-scoped `SQLConnection` subclass is isolated per session only because each
session gets its own object and UUID. With a stable key, that subclass would share results
across sessions. `SQLConnection.query()` therefore also caches in the connection's scope.
Nothing changes for the built-in `SQLConnection`, which is global. Session-scoped results need
a script run context, so a session-scoped subclass queried from a thread without one raises,
as caller's-rights connections already do.

### Third-party connections

`_connection_instance_id` keeps its meaning: one random UUID per connection object. Custom
connections that use it in their own caches, for example to cache a cursor or another
handle tied to a live connection, keep working. The identity is a separate private attribute
on `BaseConnection`. Only the built-in `query()` methods use it, along with subclasses that
inherit them.

Subclasses that inherit `query()` and read credentials from outside secrets and keyword
arguments, such as request headers, share no results they don't already share:

- A global connection already serves every session with one object.
- A session-scoped connection stays isolated through the scope rule above.

A subclass that overrides `__init__` and keeps an argument for itself, without passing it to
`BaseConnection.__init__`, leaves that argument out of the identity. If the argument changes
query results, the subclass should pass it on or override `query()`.

Making the identity public for connection authors is out of scope. It can be documented
later if authors ask for it ($4).

### Compatibility

This changes existing behavior on purpose ($42):

- **Results outlive a reconnect.** A query without a `ttl` stays cached until the cache is
  cleared, and a query with a `ttl` is reused for up to that `ttl`. Both already match the `query()`
  docstrings ("Queries that are run without a specified ttl are cached indefinitely").
  `st.connection`'s `ttl` is documented as the lifetime of the connection, not of query
  results. An app could depend on a connection `ttl`, or the SiS default, to refresh data
  that it queries without a `ttl`. The fix is to pass `ttl` to `conn.query()`. An app that
  calls `st.cache_resource.clear()` to get fresh query results needs
  `st.cache_data.clear()` instead.

  SiS apps are the most affected, because the runtime's default connection `ttl` applies
  to every app. A SiS app that queries without a `ttl` gets refreshed data each time the
  connection expires today, and keeps its first results until the cache is cleared or the
  app restarts after this change. The release note and the SiS documentation tell these
  authors to pass `ttl` to `conn.query()`:

  ```python
  # The connection ttl sets how long the connection is reused.
  conn = st.connection("snowflake")
  # The query ttl sets how long results are reused.
  df = conn.query("SELECT * FROM sales", ttl="1h")
  ```

- **A secrets change refreshes results.** Results from the old configuration are no longer
  returned.
- **Less memory.** Replacing a connection no longer leaves unreachable results behind. Only a
  secrets change does, until those results expire or the cache is cleared.

We treat results outliving a reconnect as a bug fix that needs a release note. It adds no option to keep
the old behavior: tying query results to how long a connection object lives is not a
reasonable choice, and the query's own `ttl` already provides expiry ($4, $46).

## Alternatives considered

**Keep the key, document it.** Document that query results last at most as long as the
connection. This needs no code change, but it keeps the problems: the query `ttl` stays
ineffective on SiS, unreachable results accumulate, results go stale after a secrets change,
and prefetch doesn't work with connections.

**Key on the connection name only.** Drop the UUID and rely on the name already in the
cached function's name. This is simpler, but two connections with the same name and
different keyword arguments would share results, and a secrets change would still return
stale results.

**Make `_connection_instance_id` stable.** Compute the identity into the existing attribute.
This needs no new attribute, but custom connections that cache per-object handles under
that ID would receive another object's closed handles after a replacement.

**Keep the object when the connection `ttl` expires.** Reconnect in place instead of
replacing the object. This changes what `st.connection`'s `ttl` means and how `close()` is
called, and the other replacement causes would still lose results.

## Out of scope

- A public identity attribute or helper for custom connections.
- Including configuration outside secrets and keyword arguments in the key.
- Keyword arguments in `SnowflakeConnection.query(**kwargs)` that don't enter the cache key.
  They are passed to `cursor.execute` from a closure, which is unrelated to this change.
- Clearing the cached results of one connection, for example after a write
  ([#18009](https://github.com/streamlit/streamlit/issues/18009)). A stable identity makes
  this easier to add, because the results to clear no longer depend on which connection
  object fetched them.

## Checklist

| Item                         | ✅ or comment |
|------------------------------|---------------|
| Works on SiS, Cloud, etc?    | ✅ SiS gains the most, because of its default connection `ttl`. |
| No breaking API changes      | ✅ No signature changes. The behavior change is described in [Compatibility](#compatibility). |
| No new dependencies          | ✅ |
| Metrics collected            | Not needed. |
| Any security/legal impact?   | Caller's-rights and session-scoped results stay per session. Keyword arguments enter the key only as a hash. |
| Any docs changes needed?     | Release note. Note in the `query()` docstrings that results survive reconnects and refresh when the connection's secrets change. Note in the `ttl` docstring of `st.connection` that cached `conn.query()` results don't expire with the connection, and that `ttl` on `conn.query()` expires them. |
