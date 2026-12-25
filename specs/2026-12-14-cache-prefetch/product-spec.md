---
author: sfc-gh-lwilby-1
created: 2026-12-14
status: draft
---

# Prefetch for `st.connection` queries and `st.cache_data`

## Summary

Let an app start loading the data for the view a viewer is likely to open next, before
they open it, so viewers spend less time waiting when they open it.

`st.connection` is Streamlit's built-in way to query a data source such as Snowflake, and
`conn.query()` already caches results, so prepared connection queries are the main
pattern. A new `conn.prepare()` defines a query once, in a module that any page can import.
One page calls `usage.prefetch(params=[account])`, and the next page calls
`usage.query(params=[account])` and gets the result from the same cache entry `conn.query()`
uses. Data that doesn't come from a connection uses the same method on any `st.cache_data`
function, as in `load_details.prefetch(region)`.

A prefetch starts computing its cache entry in the background right away, like a
background cache refresh. The call returns immediately and never blocks the script, so the
developer can place it wherever its inputs are known, at the top of a page or in a widget
callback, without delaying the content after it. A prefetch does nothing when the entry is
already fresh, shows no UI, and never surfaces errors to the viewer.

With a global cache, one viewer's prefetch warms the entry for every viewer, which removes
cold starts for shared data. A prefetch into a session-scoped cache runs with the identity
of the session that requested it, so per-viewer data, including caller's-rights queries on
Streamlit in Snowflake (SiS), can be prefetched too.

Existing apps see two changes in `st.connection`: a built-in connection created while a
module is imported is deferred until it's used, and `conn.query()` results share an entry
across spellings of the same `ttl` (see [Cost and compatibility](#cost-and-compatibility)).

## Problem

As an app grows, its content gets split into pages, dialogs, and tabs, mostly to keep each
view focused. Streamlit runs a page or dialog only when the viewer opens it, and authors can
make tabs do the same with `on_change="rerun"`, so each view loads only the data it shows.
That keeps the first view fast, but moves the wait to every navigation: the viewer opens
the next page and waits for its data, even after spending half a minute on the previous
page while the server sat idle.

An app can already load the next view's data early by calling its cached functions at the
end of the current page. The current page then pays for data it doesn't show: it displays
the functions' loading spinners, and any error they raise, and stays in the running state
until they finish. The calls also have to be the last lines of the page, because anywhere
above content they block it, so they can't start from a widget callback or as soon as
their arguments are known
([Option 1](#option-1-call-the-loaders-at-the-end-of-the-current-page-no-new-api)).

`st.connection` is Streamlit's built-in support for querying data sources, Snowflake in
particular. `conn.query()` caches results by default, which nudges apps toward good
performance without wrapping each query in `st.cache_data`. But it has no way to start a
query ahead of time: a query only loads when a page runs it. Apps that want to load ahead
have to step outside `st.connection` and build their own pattern, such as a cached
function wrapped around the query, and each app or framework builds it differently. An internal BI
framework on SiS built its own way to start queries early through Snowflake query IDs. In
a local trial on one of its dashboards, both that and a prototype of this spec cut the
wait for the most common next page from a median 10.0 s to about 4–5 s. Loading ahead
belongs in the same built-in pattern that already handles caching.

Prefetch lets the author start loading chosen data in the background from anywhere in the
script, with none of these costs to the current page, so the data is ready when the viewer
opens the view that needs it. Prepared queries make it part of `st.connection`, next to
the caching `conn.query()` already does. Each view still renders without waiting for the
others; prefetch loads only the data the author expects the viewer to need next, while the
server would otherwise be idle.

### Use cases

Prefetch fits any view whose data the app can predict before the viewer opens it. The data
loads while the viewer reads or makes a choice in the current view, so the next view is
ready, or closer to ready, when they open it.

- **The next page.** Viewers of a multipage app often follow a predictable route, such as
  a summary page and then a breakdown. The summary page prefetches the breakdown's data
  with the filters the viewer already set. In an internal sales dashboard on Streamlit in
  Snowflake (SiS), viewers wait a median of 13.5 s for the most common next page, about
  2,700 times a month, after spending a median of 26 s on the page before it.
- **The detail for a selection.** When the viewer picks an account, a table row, or a point
  on a chart, the app knows the key of the detail view before the viewer opens it, whether
  that view is a page, a dialog, or a tab that loads when opened (`on_change="rerun"`). In
  an internal per-account dashboard, the account is known about 30 s before viewers open a
  detail page that takes about 11 s to load.
- **The next item in a sequence.** In a review queue or a paged view, the next record or
  page is the likely next step, and the app prefetches it while the viewer works on the
  current one.
- **Shared data after a restart or expiry.** On SiS a container often starts only when a
  viewer opens the app, and caches with a `ttl` can expire between visits, so the first
  viewer finds them empty. A landing page with quick summaries can prefetch the slow data
  behind the views people open next, and that first viewer warms them for every viewer
  after them.

### Measuring impact

SiS page profiles cover most of this without new telemetry.

- **Reach:** in 28 days, 263 customer apps on SiS had at least 20 page views where the
  viewer spent 5 s or more on one page, then waited over 10 s for the next. Page profiles
  record only page navigation, so tabs, dialogs, and paged views add to this.
- **Outcome:** the load time of a prefetched page, before and after adoption. Only the
  first view per session counts, since later views already hit the cache. Pilots in the
  sales and per-account dashboards set the first targets.
- **Adoption:** the number of apps whose runs call `prefetch`, split by cached functions
  and prepared queries.

### Requests

- [#18353](https://github.com/streamlit/streamlit/issues/18353): prefetch cached data in the
  background before the viewer needs it. This is the tracking issue for this spec.
- [#14031](https://github.com/streamlit/streamlit/issues/14031): pre-load an expensive page
  in a multipage app so it displays quickly on demand. A comment asks for
  `st.preload_page(...)`.
- [#11050](https://github.com/streamlit/streamlit/issues/11050): initialize the cache ahead
  of use.

### Choosing a loading feature

Prefetch joins several existing features that keep viewers from waiting on data. Each fits
a different moment:

| Feature | What it loads | When it runs | Use it for |
| --- | --- | --- | --- |
| `@st.fragment(parallel=True)` | Content on the page the viewer is looking at | During the script run, alongside the rest of the page | Several slow, independent sections of the current page |
| `st.App(lifespan=...)` | Data and resources every viewer shares | When the server starts, before any session connects | Reference data, models, and connections that don't depend on the viewer |
| `refresh_mode="background"` | A new value for a cache entry that already exists but has expired | In the background when a call reads the stale entry, which it returns at once | Data that changes on a schedule, where a slightly stale value is fine |
| `st.dataframe(lazy=...)` | Rows of a large table beyond the first chunk | When the viewer scrolls to them, without a rerun | Browsing a table too large to send to the browser at once |
| `prefetch()` on prepared queries and cached functions (proposed) | A missing or expired cache entry for a page, tab, or detail view the viewer is likely to open next | In the background right after the call, alongside the script, so nothing on the page waits for it | Views whose arguments are known on the current page, including per-viewer data and caches emptied by a restart or expiry |

The features combine: in a `refresh_mode="background"` cache, a later call that finds a
prefetched entry stale returns it at once and starts a background refresh.

## Proposal

### API

For connection queries, `conn.prepare()` returns a query that can be read or prefetched:

```python
conn = st.connection("snowflake")

# Takes the SQL and the settings of conn.query(), such as ttl and show_spinner.
# It doesn't run the query or read session state, so this can live in a shared module.
usage = conn.prepare("select ... where account_id = ? and ds >= ?", ttl="12h")

# Each call site reads session state and passes it as params.
account = st.session_state.account

# Runs the query, or returns the cached result. Same cache entry as
# conn.query() with the same SQL, params, and settings.
usage.query(params=[account, start])  # -> DataFrame

# Starts the query in the background and returns right away.
usage.prefetch(params=[account, start])  # -> None
```

Prepared queries exist on the Snowflake and SQL connections, and `conn.query()` keeps
working as a one-off shorthand for preparing and querying in one step. A prepared query
uses whichever connection is current when it runs, including in a shared module (see
[Connections in shared modules](#connections-in-shared-modules)).

`conn.prepare(sql, ...)` takes every keyword argument of that connection's `conn.query()`
except `params`, such as `ttl`, `show_spinner`, and `index_col` on the SQL connection. The
exception is the SQL connection's `chunksize`, which makes the query return an iterator
that can't be cached, so `prepare()` raises when it's set.

`conn.prepare()` and `conn.query()` both accept every `ttl` form that `st.cache_data` does,
including strings such as `"12h"`; `conn.query()` already accepts strings at runtime, and
its type annotation and docstring are widened to match. The prepared query's `query()` and
`prefetch()` take one optional keyword argument, `params`.

A prepared query and `conn.query()` share a cache entry when the SQL, params, and every
setting that `conn.query()` puts in its cache key match; `show_spinner` isn't part of the
key. Two spellings of the same `ttl`, such as `"1h"` and `3600`, count as a match, so a
prefetch and a later read always agree; `conn.query()` treats them as separate entries
today.

Cached functions cover data that doesn't come from a connection, such as an API call or a
slow computation:

```python
@st.cache_data(...)
def load_details(region: str) -> pd.DataFrame: ...


load_details.prefetch(region)  # -> None
```

`prefetch` takes the same arguments as the function and returns `None`. Its type uses the
function's own parameters, so type checkers flag wrong arguments, and Streamlit checks the
arguments against the function's signature when `prefetch()` is called. Wrong arguments, or
arguments that can't be hashed, raise at the call, as calling the function would, rather
than failing later in the background. A prepared query's `prefetch()` takes only `params`,
and a wrong number of params fails like any other query error.

`prefetch` exists on `st.cache_data` functions and prepared queries, not on
`st.cache_resource` functions (see [Out of scope](#out-of-scope)).

`prefetch()` computes the cache key from its arguments when it's called. Changing an
argument before the prefetch finishes, such as a reused `params` list, isn't supported.
When the change alters the argument's hash, the prefetch fails as described in
[Failures](#failures), with a warning to pass values the script won't change after the
call.

Everything in [Behavior](#behavior) applies to both: a prepared query works as a cached
function whose arguments are the resolved params.

### Behavior

#### When a prefetch runs

`prefetch()` returns at once and starts the computation on a background thread in the app's
process, the way a stale read starts a background refresh. A prefetch that has started keeps
computing when a rerun interrupts the run that requested it, and stores its result.

A `.clear()` on the cache, or on the prefetched arguments, discards the result of a
prefetch that is computing, as it does for a background refresh. A prefetch still queued
at that point runs after the clear, so it reads the updated data.

#### What a prefetch fills

If the entry exists and is fresh, a prefetch does nothing. If it's missing or past its
`ttl`, the prefetch computes it. In a `refresh_mode="background"` cache, that includes a
stale entry: the prefetch refreshes it before the viewer reads it.

Prefetched entries are normal cache entries. They follow the cache's `ttl`, `max_entries`,
`persist`, and `scope`, and count toward `max_entries` like any other entry, so prefetching
many keys into a small cache can evict entries a viewer is using.

#### Deduplication

An entry is only ever computed once at a time, whoever asks for it:

- If any caller is already computing the entry, in this session or another, the prefetch
  is skipped.
- If the entry is already queued, the prefetch joins that request and keeps its place, so
  repeated reruns don't add duplicates.
- If a viewer's call reaches an entry while a prefetch is computing it, the call returns
  the stale value at once if the entry is in a `refresh_mode="background"` cache and within
  its grace period. Otherwise, it waits for the prefetch and returns its value. See
  [Loading feedback](#loading-feedback).

#### Capacity

Prefetches run on a process-wide pool, separate from the background refresh pool and
shared by every session in the process. The config option `runner.cachePrefetchMaxWorkers`
sets its size, default 4, and 0 turns prefetching off without changing app code ($38). On
runtimes that can't start threads, such as Pyodide, `prefetch()` does nothing, as with a
pool size of 0, and Streamlit logs one warning; viewers' calls compute their entries as
they do today.

The default is half of a Snowflake warehouse's default concurrency level, so prefetches
alone can't fill a small warehouse. The limit covers only this pool in one process:
background refreshes, viewers' own queries, other processes, and other apps still share
the warehouse, so prefetches can add to viewers' waits when it's busy. Apps on larger
warehouses can raise the pool size.

When every worker is busy, prefetches wait in a queue that holds four requests per worker
and start in the order they were requested, so some may not finish before the viewer
moves on. A full queue drops the oldest request, so one
session prefetching many keys can push out other viewers' requests. A queued request is
dropped once every session that asked for it has ended. A viewer call that reaches an entry
before its prefetch starts computes the entry as it does today, and the prefetch then does
nothing.

Queueing departs from $41 Work Is Scoped and Bounded, which skips work when capacity runs
out. A skipped refresh still leaves the viewer a stale value, but a skipped prefetch leaves
them the cold load it was meant to avoid. The queue keeps the rest of $41: it's capped, and
it drops requests nobody needs anymore.

#### What a prefetched function can use

A prefetch into a `scope="session"` cache runs with the requesting session's identity, but
it can't draw anything. It gets an identity-only context: the session ID, the viewer's
`st.user` info, and the request info from `st.context`. Prepared queries on caller's-rights
connections get this context, because those connections cache their results per session.

| Available | Not available |
| --- | --- |
| `st.user`, `st.context`, `st.secrets` | Widgets and other display commands |
| `st.connection`, including caller's-rights connections that the session can use | `st.rerun`, `st.stop`, `st.switch_page`, `st.navigation`, and dialogs |
| Other cached functions, including `scope="session"` caches | `st.login` and `st.logout` |
| `st.session_state` and `st.query_params`, whose assignments are discarded (see below) | |
| `st.spinner`, which shows nothing | |

A prefetch into a global cache gets no identity, as a global background refresh does: its
entry is shared by every viewer, so it can't depend on the viewer who requested it. In a
global prefetch, `st.user`, `st.context`, `st.session_state`, `st.query_params`,
caller's-rights connections, and `scope="session"` caches move to the right column.

Using anything in the right column fails the prefetch, as described in
[Failures](#failures). The function should take everything it depends on as arguments, as
cached functions already should for correct cache keys. Prepared queries follow this rule
without extra code, because their params are passed in by the call site. Background
refreshes don't change (see
[Session identity in background work](#session-identity-in-background-work)).

In a prefetch into a `scope="session"` cache, `st.session_state` and `st.query_params` read
the requesting session's state when the prefetch runs, as they would if the viewer called
the function. Assignments, such as `st.session_state.step = 2`, never reach the viewer's
state; they're discarded when the prefetch ends. Values are the viewer's own objects, not
copies, so the function must not change them in place, as with values returned from the
cache. These values aren't in the cache key, so the function should still take them as
arguments.

`st.spinner` shows nothing in a prefetch, as it already does on a thread without a
session, so a function that wraps its slow call in a spinner can be prefetched. Spinners
aren't replayed from the cache, so the stored entry is the same either way. Other
elements would be replayed on later cache hits, so a prefetch fails instead of dropping
them.

A prefetch also runs with a copy of the caller's Python context variables (`contextvars`),
taken when `prefetch()` is called, as parallel fragments do. Streamlit's own context
variables, such as the current container, aren't copied. Frameworks that keep settings in
context variables, such as a switch that turns off their loading UI or a query tag, can
wrap the call, as in `with hide_loading_ui(): tile.prefetch()`. Context-variable changes
made inside the prefetch stay in its copy and don't reach the caller. In a global prefetch
the copy comes from one viewer, as it does when that viewer calls the function directly,
so a value the shared result depends on belongs in the arguments.

#### Failures

A prefetch never shows anything to the viewer ($44 Contain Failures). When the function
raises, or uses something that isn't available:

- Nothing is stored, so the viewer's later call computes the entry normally and any error
  appears then, at the call site, as it does today ($43).
- Streamlit logs a warning naming the function and the exception, as background refresh
  does. It adds no argument values or results to the log; the exception's own message can
  contain them, as it can when the function raises in the foreground ($48).
- When the function used something that isn't available, the warning names it and says
  how to fix it: for a display command, move it out of the function; for
  viewer identity or session state in a global prefetch, use `scope="session"` or pass the
  value as an argument.
- Further prefetches of that entry are skipped for a short cooldown, so a failing upstream
  isn't retried on every rerun. Background refresh uses the same rule. Viewer calls aren't
  affected by the cooldown.
- A viewer call that is waiting on the failed prefetch computes the entry itself.

#### Session-scoped and global caches

- **`scope="global"`:** the prefetched entry is shared with all sessions. If the requesting
  session ends while the prefetch is computing, the prefetch finishes and stores its
  result, because other sessions can use it.
- **`scope="session"`:** the entry is written to the requesting session's cache. If the
  session ends first, the result is discarded. From then on, the prefetch can't open
  session-scoped connections or caches, and trying fails it, so nothing is left open after
  the session's cleanup.

Per-viewer data, such as results of caller's-rights queries, belongs in `scope="session"`
caches or in keys that include the viewer. That requirement exists today and doesn't
change.

#### Loading feedback

When the viewer reaches a call whose entry a prefetch is still computing, and there's no
stale value to return, the call behaves like any cache miss that waits on another caller.
This spec adds no loading API:

- The `show_spinner` spinner appears after its usual 0.5 s delay and stays until the
  prefetch stores the value. The call then returns that value.
- Inside `with st.skeleton()`, the skeleton is the loading indicator, the default spinner
  is hidden, and a custom `show_spinner` text labels the skeleton.
- A rerun or stop ends the wait, and the prefetch keeps computing and stores its result.

The docs describe the pattern: put a skeleton or spinner text at the call site and
prefetch from the previous step.

#### Placement and validation

| Where `prefetch()` is called | Behavior |
| --- | --- |
| Main script body, fragments, and widget callbacks | Supported, with timing as described in [When a prefetch runs](#when-a-prefetch-runs) |
| Inside another cached function's computation | Raises `StreamlitAPIException`, because a cache hit would skip the request |
| Outside a script run, such as a lifespan hook or a thread without a script context | Raises `StreamlitAPIException`, pointing to calling the function directly. |
| On an `async def` cached function | Raises `StreamlitAPIException`, as `refresh_mode="background"` does (see [Out of scope](#out-of-scope)) |

Each of these fails the same way on every run, so it raises the first time the line runs
($23 Fail Fast, Fail Helpfully). Conditions that change from run to run, such as a full
queue, a fresh entry, or a failing query, never raise.

#### Cost and compatibility

- **Apps that don't call `prefetch()`** pay nothing: no threads, messages, or reruns ($52).
  Apps that do send no extra browser messages and trigger no reruns.
- **AppTest:** `AppTest.run()` waits for the prefetches its run requested before
  returning, so tests see a deterministic cache. The wait counts against the run's
  `timeout`, and running out raises the same error as a script that runs too long. The
  agent API needs no changes.
- **Existing apps:** behavior is unchanged, except for built-in connections created in
  imported modules (see [Connections in shared modules](#connections-in-shared-modules)) and
  `conn.query()` treating two spellings of the same `ttl` as one entry.

### Session identity in background work

On SiS, a caller's-rights connection (`st.connection("snowflake-callers-rights")`) runs
queries with the viewer's Snowflake permissions. Streamlit ties each of these connections
to the viewer's session, so code on a background thread, which has no session, can't use
one. Background refresh has this gap today: a `refresh_mode="background"` function that
queries through a caller's-rights connection fails on every refresh and is recomputed in
the foreground once it hard-expires. A prefetch would have the same gap.

**Proposal:** prefetches into `scope="session"` caches run with the identity-only context
described in [What a prefetched function can use](#what-a-prefetched-function-can-use),
taken from the session that requested the prefetch. Global prefetches stay context-free,
as global refreshes are, because writing a shared entry with one viewer's identity would
serve that viewer's results to everyone.

Background refreshes are unchanged. Session-scoped refreshes could get the same context,
which would fix the caller's-rights gap above, but it would also change what existing
refreshes see: `st.user` and `st.context` would return the viewer's values instead of
empty ones, and `st.session_state` the viewer's state instead of the placeholder. Global
refreshes keep reading the placeholder, which a global prefetch can't. A separate spec
proposes changing both.

### Connections in shared modules

A shared module runs once per process, so a module-level `conn = st.connection(...)` keeps
the first connection object. After the connection expires, every 30 minutes on the SiS
container runtime, that object reconnects outside Streamlit's cache and never expires
again. Caller's-rights connections can't be created during an import at all.

**Proposal:** `st.connection()` called while a module is imported returns a deferred
connection for the built-in connection types (`"snowflake"`, `"snowflake-callers-rights"`,
and `"sql"`), which looks up the current connection on each use: the cached one, its
replacement after expiry, or the viewer's caller's-rights connection. Prepared queries in
shared modules then work with every built-in connection type, including from a prefetch,
and existing module-level `conn.query()` calls stop going stale.

This spec keeps today's query cache key, which includes the connection object, so cached
and prefetched results still miss after each connection replacement. That limits how long a
module-level prepared query with a long `ttl` keeps its entries. A separate spec
([#18547](https://github.com/streamlit/streamlit/pull/18547)) proposes keying results on
the connection's settings instead and defines when they're invalidated. Prefetch works
without it.

Calls in page scripts are unchanged. At import, other connection types still connect and
raise on failure as today, and caller's-rights connections wait for first use instead of
raising. Using a caller's-rights connection during the import, such as `conn.query()` or
`conn.cursor()` at module level, still raises, because the result would belong to the
first viewer; defining a prepared query doesn't use the connection. The viewer's
credentials are valid for about two minutes after they open the app, so the entry page
should still call
`st.connection("snowflake-callers-rights")` to open the session's connection; the deferred
connection then finds it.

App code could notice the change only through `type()` or identity checks, or a multi-step
operation that spans a connection replacement. Custom and third-party connection classes
keep today's behavior at import, since they don't have prepared queries. `prefetch()` on
cached functions doesn't depend on any of these connection changes and can ship before
them.

### Examples

**Prefetch the likely next page:**

```python
# queries.py
import streamlit as st

conn = st.connection("snowflake")  # Deferred: each use looks up the current connection.
usage = conn.prepare(
    "select ... where account_id = ?",
    ttl="12h",
    show_spinner="Loading usage...",
)
```

```python
# home.py
import streamlit as st
from queries import usage

account = st.selectbox(
    "Account", get_accounts(), key="account", persist_state="session"
)
st.dataframe(load_summary(account))

usage.prefetch(params=[account])  # Most viewers open the Usage page next.
```

```python
# usage.py
import streamlit as st
from queries import usage

if "account" not in st.session_state:  # Opened directly: pick an account first.
    st.switch_page("home.py")

with st.skeleton(height=420):
    st.line_chart(usage.query(params=[st.session_state.account]), height=420)
```

Both pages use the query from `queries.py`, so neither repeats the SQL or its settings,
and each passes the account the viewer picked on Home. `persist_state="session"` keeps the
account in session state after the viewer leaves Home. If the viewer opens the
Usage page after the prefetch finishes, the chart appears at once. If they open it
sooner, the skeleton shows until the prefetch finishes. The same pattern works with a
cached function that takes the account as an argument:
`load_usage.prefetch(st.session_state.account)`.

**Prefetch the next record in a review queue:**

```python
ticket_ids = load_open_ticket_ids()
st.session_state.setdefault("index", 0)
index = st.session_state.index

# Slow: joins the ticket's history, attachments, and account data.
ticket = load_ticket(ticket_ids[index])
st.subheader(ticket["title"])
st.dataframe(ticket["history"])


def next_ticket():
    st.session_state.index += 1


if index + 1 < len(ticket_ids):
    st.button("Next ticket", on_click=next_ticket)
    # Reviewing a ticket usually takes longer than loading the next one.
    load_ticket.prefetch(ticket_ids[index + 1])
```

A paged view built with `st.pagination` works the same way.

## Options considered

### Option 1: Call the loaders at the end of the current page, no new API

The current page calls the next view's cached functions as its last lines:

```python
account = st.selectbox("Account", get_accounts(), key="account")
st.dataframe(load_summary(account))

load_usage(account)  # Warms the Usage page's data.
```

The page is drawn before the calls start, so they warm the cache without delaying it.

- Pros: It works today, as the viewer, and with `scope="global"` it warms the entry for
  every viewer.
- Cons:
  - The current page shows the function's `show_spinner` spinner for data it doesn't
    display, such as "Loading usage..." on the home page. The spinner can't be turned off
    for this call without turning it off for the real one.
  - The run stays open until the call returns, and an error in the call appears on the
    current page.
  - Several loaders run one after another.
  - The calls must come last in the run, so they can't start from a widget callback or
    alongside the rest of the page. Nothing in the code enforces this, so an edit that
    moves one above content makes that content wait for it.

Prefetch keeps this option's benefit and removes these costs.

### Option 2: Document startup warming, no new API

`st.App(lifespan=...)` can call cached functions before the server accepts connections, as
shown in the embedded skill's `server-asgi.md`.

- Pros: Exists today and suits shared reference data and resources.
- Cons:
  - It needs a separate launcher file and async code.
  - It has no session: no `st.user`, query params, or widget state, so it can't warm
    per-viewer or caller's-rights data. That is the main use case above.
  - Warming before `yield` delays server startup, and the documented examples do this.
  - On SiS a container often starts because a viewer opened the app, so the warm-up adds
    to that viewer's wait.

The docs keep recommending it for process-wide data. It doesn't solve this problem.

### Option 3: A `preload` option on tabs or pages

The author marks a tab or page, and Streamlit loads it before the viewer opens it:

```python
overview, details = st.tabs(["Overview", "Details"], on_change="rerun", preload=True)
usage = st.Page("usage.py", preload=True)
```

- Pros: One parameter, and the author doesn't need to name the view's data.
- Cons:
  - A view is usually slow because of a few cached data loads with specific arguments, such
    as the account the viewer picked. A view-level option can't point at those calls, so
    Streamlit would have to run the whole view to reach them.
  - Preloading a page means running its script a second time for the session, alongside the
    page the viewer is on, which Streamlit doesn't do today. That run's widgets,
    `st.session_state` writes, and navigation calls would affect the visible page.
  - Preloading a tab means running its hidden body, which static tabs already do. Authors
    use `on_change="rerun"` to skip that work, so `preload=True` would undo it and repeat the
    static behavior ($46 One Question per Parameter, One Spelling per Capability).

`prefetch()` names the slow call and its arguments directly, so nothing else runs. A tab or
page shortcut built on `prefetch()` can follow, for example a page hook that runs when the
viewer hovers a navigation link (see [Out of scope](#out-of-scope)).

### Option 4: An `on_change="background_load"` mode on tabs

- Cons:
  - It only covers tabs. Pages, the biggest use case above, would need a separate mechanism.
  - Like option 3, it can't point at the slow calls, so it would run whole hidden tab bodies
    to reach them.
  - It mixes two questions in one parameter, whether switching tabs reruns and whether
    hidden content loads early ($46), so a tab couldn't have both a callback and background
    loading.

### Option 5: `prefetch()` on prepared queries and cached functions ✅ PREFERRED

- Pros:
  - It names exactly the data to load, so Streamlit runs no code the author didn't ask for.
  - Unlike option 1, it leaves the current page untouched, runs several loads in parallel,
    and can go anywhere in the script.
  - It composes with pages, tabs, pagination, and filters without a parameter on each
    ($19 Design for Composition), and extends an existing object instead of adding a
    command ($18).
  - Its cost is bounded by the pool and the queue.
- Cons:
  - The author must predict the next step and its arguments, and a wrong prediction wastes
    a query. Some prediction is unavoidable: a cached function can take many argument
    combinations, and loading all of them would waste far more work. That's why the
    [background refresh spec](../2026-04-08-cache-background-refresh/product-spec.md)
    rejects eager refresh, which would refresh entries nobody requests.
  - The loader must be importable from the page that prefetches it. For connection
    queries, a prepared query in a shared module is that loader.

### Options for connection queries

**`conn.query.prefetch(sql, ...)`, with no definition step.** It's the smallest change, but
each page repeats the SQL and `ttl` as well as the params. Any difference between the two
pages makes the prefetch miss without an error.

**A shared function that calls `conn.query()`, no new API.** This works today and is what
the BI framework in [Problem](#problem) built. It's the pattern this spec makes built in,
and every app has to rediscover it.

**Session state bound in the definition,** with a params function such as
`params=lambda: [st.session_state.account]`, references to session state keys, or key
objects shared by a widget and the query. Call sites would then pass nothing, but each
form raises its own questions: dependencies hidden in a function, misspelled keys,
defaults, value transforms, and plain params that a shared module would capture from the
first viewer at import. The design space is large enough for its own spec (see
[Out of scope](#out-of-scope)).

**`conn.prepare()` with params at the call** ✅: the SQL and settings are defined once,
`query()` and `prefetch()` take the same params, and the definition holds no session
state. Each call site still reads the params it needs. Binding them in the definition can
be added later as an optional `params=` on `conn.prepare()`.

### Options for connections in shared modules

**A deferred connection for built-in types during an import** ✅, as in
[Connections in shared modules](#connections-in-shared-modules): shared modules get a
connection that stays valid and works for caller's-rights connections, and code in page
scripts doesn't change. Deferring custom and third-party connection classes too would keep
their module-level connections fresh, but those classes are the likeliest to define
special methods or be type-checked, and they don't have prepared queries.

**A deferred connection from every `st.connection()` call.** It's the most consistent, but
it changes every app. Connection errors would move out of the `st.connection()` call,
which breaks `try`/`except` fallbacks around it, and every method call would add a cache
lookup.

**An opt-in, such as `st.connection("snowflake", lazy=True)`.** Authors and agents have to
know to pass it, and forgetting it brings back the stale connection without an error.

**Preparing by connection name, such as `st.connection.prepare("snowflake", sql, ttl=...)`.**
It never creates a connection, but one call mixes the connection's arguments, such as
`type` and credentials, with the query's settings, and it drops the familiar shape of
getting a connection and then using it.

**No change, with a docs note** to call `st.connection()` in the page. The main example
would hold a connection that goes stale, and caller's-rights queries couldn't be prepared
in a shared module.

### Naming

- **`prefetch`** ✅: the web platform's `<link rel="prefetch">` means a low-priority fetch
  for a likely next navigation that the browser may skip, which matches this behavior
  exactly. It is a standard name its audience already knows ($8).
- **`preload`**: on the web this means a high-priority fetch the current page needs, the
  opposite of this behavior. It is also the name option 3 would use for something else.
- **`warm`**: suggests filling the cache for everyone at startup, the job of option 2.
- **`start` or `load_ahead`**: vaguer about what happens and when.

For connection queries:

- **`conn.prepare`** ✅: like a prepared statement in a database driver, it defines a query
  once and runs it with different params. Unlike a database prepared statement, it creates
  nothing on the server, which the docs need to say. `conn.define_query` is the more literal alternative.
  `conn.sql` was rejected because Snowpark's `session.sql()` returns a lazy Snowpark
  DataFrame, a different object with a different API.
- **`usage.query(params=...)`** ✅ to read the result: it matches `conn.query()`, with the
  same `params` keyword, return type, and caching, so moving existing code to it is
  mechanical. In `st.connection`, "query" already means "run this or return the cached
  result", and `query()` pairs with `prefetch()` on the same arguments.
- **Calling the prepared query, `usage(params=...)`**: it mirrors cached functions, where
  `load(x)` pairs with `load.prefetch(x)`. But a call that requires a `params=` keyword
  doesn't read like a normal function call, and autocomplete on `usage.` shows no way to
  read the data, so agents that know `conn.query()` are likely to guess `usage.query()`.
  Taking params positionally, `usage(account, start)`, would read like a function, but only
  fits `?` placeholders. Named placeholders and other driver paramstyles would need keyword
  arguments that each connection maps differently.
- **`usage.run(params=...)`**: Streamlit's `pg.run()` from `st.navigation` uses it for
  "execute now". Here most reads return a cached result without running anything, so
  `run()` hides the caching, and `usage.prefetch()` followed by `usage.run()` reads as if
  the query runs twice. It also shares nothing with `conn.query()`.

## Out of scope

- **`st.cache_resource`:** process-wide resources are usually global, and lifespan warming
  covers them. Add it if per-session resources show demand.
- **`async def` cached functions:** raise, as background refresh does. Both features need
  the same rule for running a cached coroutine away from the script's event loop. Many
  async clients only work on the loop that created them, so the rule decides whether a
  prefetch or refresh gets a private loop or runs on the session's. Prefetch and
  background refresh should gain async support together
  ([#16800](https://github.com/streamlit/streamlit/issues/16800)).
- **Tab and page shortcuts:** a hook on a page or tab, such as
  `st.Page("usage.py", prefetch=fn)`, that the frontend triggers when the viewer hovers or
  focuses its link. Hover gives only about 300 ms of lead time on desktop
  ([instant.page](https://instant.page/)), while a prefetch from the current page starts
  seconds ahead, so a hover trigger mainly avoids wasted prefetches when the viewer could
  open any of several pages.
- **Automatic prediction** from navigation history.
- **Queries whose SQL text depends on state,** such as filters that add or remove `WHERE`
  conditions. Prepared queries fill params only. A shared function that builds the SQL and calls
  `conn.query()` still covers them.
- **Prepared queries on Snowpark DataFrames and third-party connections.** Prepared
  queries start on the Snowflake and SQL connections, whose `query()` methods cache
  through `st.cache_data` with params in the key. `BaseConnection` has no `query()`
  contract, so supporting other connection classes means defining one for connection
  authors. That can be added later without breaking anything.
- **Binding session state in a prepared query's definition,** so call sites pass no
  params: a params function, references to session state keys, or key objects shared by a
  widget and the query that uses its value. The options differ in how they show a query's
  dependencies, catch misspelled keys, and handle defaults, value transforms, and SQL that
  depends on state, so this needs its own spec.
- **A result handle or completion callback:** calling the function, later on the same page
  or on another one, already returns the prefetched value or waits for it, so a handle would
  be a second way to read the same result ($46).
- **Warming before any viewer arrives,** such as on a schedule or when the app starts.
  That fits a platform feature, like a result cache the platform keeps warm, better than
  the app process, which may not be running yet. Prefetch could integrate with one later.

## Checklist

| Item | ✅ or comment |
| --- | --- |
| Works on SiS, Cloud, etc? | ✅ Local, Cloud, and the SiS container runtime, which already runs worker threads for parallel fragments. To verify on SiS during implementation: a caller's-rights query from a prefetch thread, both through a connection the session already opened and by opening one within the credential window. |
| No breaking API changes | ✅ New methods on cached functions and connections. `conn.query()` keeps its behavior, except that two spellings of the same `ttl` now share a cache entry. `st.connection()` for a built-in connection type in an imported module returns a deferred connection, which differs from today only in `type()` and identity checks and which connection a call reaches after a replacement (see [Connections in shared modules](#connections-in-shared-modules)). |
| No new dependencies | ✅ Uses stdlib `concurrent.futures` and the existing cache locks. |
| Metrics collected | Needs instrumentation: `gather_metrics` usage of `prefetch` and `conn.prepare`, and cache metrics for prefetch outcomes. See [Measuring impact](#measuring-impact). |
| Any security/legal impact? | Needs a security review: prefetches into session-scoped caches use a viewer's identity from a pool thread, not only from the script thread. The identity-only context can't draw, stop the run, or log the viewer in or out, and it can't open session-scoped connections or caches after its session ends. A session-scoped prefetch also reads its own session's state, and its assignments never reach that state. Caller's-rights data must go in `scope="session"` caches or viewer-specific keys, as today. A deferred caller's-rights connection in a shared module looks up the current viewer's connection on each use and raises outside a session, as today. Streamlit adds no argument values to logs. |
| Any docs changes needed? | ✅ The `st.cache_data` docstring and API reference for `prefetch`, the caching and performance guides, and the embedded skill's performance reference, including the skeleton-at-the-call-site pattern. The `runner.cachePrefetchMaxWorkers` entry in the config reference. The `st.connection` docs and the Snowflake and SQL connection references for `prepare()`, with prepared queries in a shared module as the pattern for loading the next page in multi-page apps, and a note on deferred connections in imported modules. |
