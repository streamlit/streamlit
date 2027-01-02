---
author: lukasmasuch
created: 2026-12-30
---

# App search in `st.navigation`

## Summary

Add a `search` parameter to `st.navigation` that puts a search field in the app's navigation, also
opened with `Cmd/Ctrl+K`. `search=True` finds pages. Passing a function adds the app's own results,
such as customers, orders, or actions. `on_search_select` runs when the user picks one of those.

```python
st.navigation(pages, search=True)
```

## Problem

[#16312](https://github.com/streamlit/streamlit/issues/16312) asks for a command menu that lets users
search and trigger app-defined commands with `Cmd/Ctrl+K`. It covers three different needs:

1. **Find a page.** The sidebar can collapse long navigation behind "View X more", and top navigation
   moves pages into section menus. Finding a page means scanning or expanding them.
2. **Find a record.** "Open customer Acme" takes several steps today: go to the right page, find the
   right filter, and select the row. There is no app-wide way to jump to a record.
3. **Run an action** from anywhere, such as refreshing data.

The clearest demand is for search backed by the app's own data:

| Signal (December 2026) | Size |
| --- | --- |
| Command menu ([#16312](https://github.com/streamlit/streamlit/issues/16312)) | 1 👍 |
| Suggestions from a function ([#7807](https://github.com/streamlit/streamlit/issues/7807)) | 12 👍 |
| Autocomplete for `st.chat_input` ([#7069](https://github.com/streamlit/streamlit/issues/7069)) | 29 👍 |
| `streamlit-command-palette`, a menu of predefined items | ~330 downloads a month |
| `streamlit-searchbox`, a search field backed by a function | ~40,000 downloads a month |

The palette component was first released in June 2026, so the download numbers are only a rough
comparison. They still suggest treating this as app search that can also run actions, rather than as
a menu of commands.

### Current workarounds

| Workaround | Limitation |
| --- | --- |
| A button with `shortcut="Ctrl+K"` that opens an `st.dialog` with `st.text_input(live=True)`, `st.page_link`, and `st.button` | Every typing pause reruns the dialog, which waits for a running script to finish. Arrow keys don't move through the results. The app has to list its pages again. |
| `streamlit-command-palette` | A third-party dependency. Every item is sent to the browser up front, so it can't search a database. |

### Prior art

- **[Filament](https://filamentphp.com/docs/5.x/resources/global-search)** (PHP admin panels) has one
  search field per app. Developers define the results, where each one leads, and optional actions.
- **[Textual](https://textual.textualize.io/guide/command_palette/)** (Python terminal apps) calls a
  developer-defined `search(query)` function and runs a callback for the selected result.

## Proposal

### API

Two keyword-only parameters on `st.navigation`:

```python
st.navigation(
    pages,
    *,
    position: Literal["sidebar", "hidden", "top"] = "sidebar",
    expanded: bool | int = False,
    search: bool | Callable[[str], Sequence[T]] = False,
    on_search_select: Callable[[T], None] | None = None,
) -> Page
```

| `search` | Behavior |
| --- | --- |
| `False` (default) | No search. Same as today. |
| `True` | Users can search the pages in the navigation. |
| Function | Users can search pages, plus whatever the function returns for the current query. |

`on_search_select` is called with **the item the function returned**, not with its label. Each item's
label is `str(item)`, the same default as `st.selectbox`. Labels support Markdown, including Material
icons, as `st.radio` options do.

The return value is unchanged: `st.navigation` returns the current `Page`.

### Examples

**Search pages:**

```python
import streamlit as st

pages = [
    st.Page("overview.py", title="Overview"),
    st.Page("revenue.py", title="Revenue", help="Net revenue by billing region."),
]

st.navigation(pages, search=True).run()
```

**Return strings:**

```python
pages = [st.Page("overview.py"), st.Page("order.py", visibility="hidden")]


def search(query: str) -> list[str]:
    return [f":material/receipt: Order {order_id}" for order_id in find_orders(query)]


def open_order(label: str) -> None:
    order_id = label.rsplit(" ", 1)[-1]
    st.switch_page("order.py", query_params={"id": order_id})


st.navigation(pages, search=search, on_search_select=open_order).run()
```

**Return objects, actions, and a question for a chat page:**

```python
from dataclasses import dataclass

import streamlit as st

REFRESH = ":material/refresh: Refresh data"


@dataclass
class Customer:
    id: int
    name: str

    def __str__(self) -> str:
        return f":material/person: {self.name}"


@dataclass
class Question:
    text: str

    def __str__(self) -> str:
        return f":material/auto_awesome: Ask: {self.text}"


pages = [
    st.Page("overview.py"),
    st.Page("chat.py"),
    st.Page("customer.py", visibility="hidden"),  # Needs an ID, so it isn't listed.
]

team = st.user.team  # Read during the run, then used by the search function.


def search(query: str) -> list[Customer | Question | str]:
    if not query:
        return [REFRESH]
    return [*find_customers(query, team=team), Question(query)]


def open_result(result: Customer | Question | str) -> None:
    if isinstance(result, Customer):
        st.switch_page("customer.py", query_params={"id": str(result.id)})
    elif isinstance(result, Question):
        st.switch_page("chat.py", query_params={"q": result.text})
    else:
        find_customers.clear()  # Cached with @st.cache_data.


st.navigation(pages, search=search, on_search_select=open_result).run()
```

Two customers with the same name stay distinct, because the callback receives the `Customer`.

### Design

The sidebar shows a full-width field above the pages. Top navigation shows a search icon. Both open
the same dialog:

```text
Sidebar                      Dialog
┌──────────────────────┐     ┌──────────────────────────────────┐
│ [logo]             « │     │ 🔍 acme                          │
│ ┌──────────────────┐ │     ├──────────────────────────────────┤
│ │ 🔍 Search     ⌘K │ │     │ Pages                            │
│ └──────────────────┘ │     │ ▸ Acme migration                 │
│   Overview           │     │ Results                          │
│   Revenue            │     │   👤 Acme Corp                   │
│   Costs              │     │   👤 Acme Labs                   │
└──────────────────────┘     │   ✨ Ask: acme                   │
                             └──────────────────────────────────┘
```

The sidebar field is a button that looks like a text field. Typing happens in the dialog, so results
have room and work the same way in every position. No design mockups exist yet, so spacing, the
top-navigation icon's position, and the mobile dialog need a design pass.

### Behavior

#### Where it appears

- **`position="sidebar"`:** above the page list, and hidden with the sidebar when it's collapsed. The
  shortcut still works then.
- **`position="top"`:** an icon button in the header. On mobile, top navigation already moves to the
  sidebar, and the search field goes with it.
- **`position="hidden"`**, or `position="sidebar"` with `client.showSidebarNavigation = false`: only
  the shortcut opens search. Touch users can't reach it, and neither can anyone on a page where a
  button uses the same shortcut, so apps that rely on search should show the navigation.
- **One visible page or none:** Streamlit hides the navigation. With `search=True` there is nothing
  to search, so search is unavailable too. With a function, the search field appears without the page
  list. The number of pages can change between runs, so neither case raises an error.
- **Apps with a `pages/` directory** don't call `st.navigation` and don't get search.

#### Shortcut

`Cmd+K` on macOS and `Ctrl+K` elsewhere opens and closes the dialog, even while the user is typing in
another field.

- A button on the current page that already uses this shortcut keeps it. The search field then hides
  its shortcut hint and stays clickable.
- The shortcut does nothing while an `st.dialog` is open.
- In an embedded app, it works only while the app has focus. The host page or browser may use the
  same keys otherwise.

#### Page results

- Pages are matched in the browser, without a rerun or a server request.
- The query is matched against the title, the section, and `st.Page(help=...)`. Titles match fuzzily,
  as in `st.selectbox`, and rank first. Sections and help text match by substring, because fuzzy
  matching on longer text returns unrelated pages. When a function is set, titles match by substring
  too. Otherwise, typing `acme` and pressing `Enter` could open "Account management".
- An empty query lists pages in navigation order.
- Selecting a page does the same as clicking it in the navigation. External pages open in a new tab.
- Pages with `visibility="hidden"` are never listed. The search function can offer them, which suits
  detail pages that need a query parameter.

#### Results from the function

- **When it's called:** when the dialog opens, with `""`, and after each 300ms pause in typing, with
  the query as typed. The empty call lets an app offer actions or recent items. The function should
  return `[]` if it has nothing to suggest.
- **Order:** results keep the order the function returned, and Streamlit doesn't filter them again.
  They appear below the pages. When a function is set, at most five pages are shown, so the app's
  results stay in view. A note says when more pages match.
- **Highlight and `Enter`:** when the query changes, the first matching page is highlighted, and the
  app's results for the previous query are dimmed and can't be selected. New results don't move the
  highlight. If no page matches, the first result is highlighted when it arrives. `Enter` does nothing
  while no row is highlighted, so it never picks a result the user hasn't seen.
- **Late responses:** a response for an older query is dropped.
- **Limit:** the first 50 results are shown. If there are more, a note asks the user to refine the
  query, so a cut-off list doesn't look complete ($43).
- **Failures:** if the function raises, times out, or returns an unsupported type, the dialog shows
  "Search failed" in place of its results. Page results keep working. Functions should return a
  `Sequence`. Other iterables are tolerated at runtime, but a bare `str` is rejected rather than split
  into characters. The server logs the exception type and location, but not the message, which can
  contain the query. The browser receives neither.

#### Writing the search function

The function runs in a worker thread, outside a script run, so search stays responsive while a page is
still loading. It follows the contract in the
[proposed spec for autocomplete suggestions](https://github.com/streamlit/streamlit/pull/17007) in
`st.text_input`, and both should share one implementation:

- It must be fast, read-only, and safe to call concurrently. Functions decorated with
  `@st.cache_data` work and are the main way to make repeated queries cheap. The exception is
  `scope="session"`, which needs a script run and raises.
- `st.session_state`, `st.query_params`, `st.user`, `st.context`, and commands that display elements
  raise an error inside it. Outside a script run, session state would resolve to a store shared by all
  sessions, and `st.user` and `st.context` would be empty, so a permission filter could return wrong
  results without anyone noticing.
- Values it needs are read during the run and captured, as `team` is in the example. The function is
  registered again on every full rerun, so they stay current. A cached function must receive such
  values as arguments, or one user could see results cached for another.

Search differs only where picking a result is the goal: items can be any object, the first row is
highlighted, and failures are shown. A missing suggestion can be ignored, but here the results are
what the user asked for.

#### Selecting a result

- Once the server accepts the selection, the dialog closes and the app reruns. `on_search_select(item)`
  runs once at the start of that rerun, like any other callback, so `st.switch_page`,
  `st.session_state`, and `st.user` all work. If the callback doesn't switch pages, the current page
  reruns.
- The item is the same object the function returned. The server keeps only the latest results of each
  session, until new ones arrive, search is turned off, or the session ends. The browser only receives
  labels.
- The item goes to the callback that was registered **together with the function that returned it**.
  A class defined in the app script is redefined on every rerun, so a newer callback would not
  recognize an older `Customer` with `isinstance`. Values the callback captured can be outdated, so one
  that changes data must check access again when it runs.
- If the results are gone, for example after a server restart, the dialog stays open and asks the user
  to search again. The selection triggers no callback and no rerun.

#### Errors

These fail the same way on every run, so they raise immediately ($23), and type checkers flag them
first:

| Call | Error |
| --- | --- |
| `search` is a function and `on_search_select` is missing | `StreamlitMissingRequiredParameterError` |
| `search` is neither a `bool` nor callable, or is an `async def` function | `StreamlitInvalidParameterTypeError` |
| `on_search_select` is set but isn't callable | `StreamlitInvalidParameterTypeError` |

`on_search_select` is ignored when `search` is a `bool`, so an app can offer its own results only to
some users with `search=search if allowed else True`.

#### Accessibility

- Focus stays in the search field while the arrow keys move the highlight. `Enter` selects and `Esc`
  closes. Closing returns focus to where it was.
- The first row is highlighted, so typing and pressing `Enter` is enough to open a page.
- The highlighted row, the number of results, loading, and failures are announced to screen readers.
  The icon button, the dialog, and its search field have accessible names.

## Alternatives Considered

### How results are defined

**Option 1: Return any items, with one callback** ✅ PREFERRED

- Pros: No new class. Strings are enough to start, and objects avoid parsing IDs out of labels. The
  same kind of function can serve suggestions, and later `st.selectbox`.
- Cons: One callback handles every kind of result. Results aren't links, so `Cmd/Ctrl`-click can't
  open one in a new tab. The callback receives a value, while other callbacks read it from
  `st.session_state[key]`, so this deviates from `$11 Patterns Are Sacred`. `st.navigation` has no
  `key`, and adding one for this alone would be more to learn.

**Option 2: A result class**, `st.SearchResult(label, page=..., query_params=..., on_click=...)`

- Pros: Results can be real links, and each result carries its own action.
- Cons: A new public class for one parameter. It can be accepted later as another kind of item without
  breaking existing functions.

**Option 3: The function renders results** with `st.page_link` and `st.button`

- Pros: No new class, and only existing commands.
- Cons: It needs a script run per query, which waits for a slow page. Keyboard navigation would have
  to work across arbitrary elements, and the function couldn't be reused for suggestions.

**Option 4: Strings only**

- Pros: The smallest contract.
- Cons: Opening a record is the main use case, and it would require parsing an ID out of the label. Two
  customers with the same name would be indistinguishable.

### Where the API lives

**A separate `st.command_menu`**, as sketched in
[#16312](https://github.com/streamlit/streamlit/issues/16312), would also work without
`st.navigation`. But it has to answer where it renders and what happens when it's called twice, and
its `if choice == "Export data":` pattern only suits a fixed list. `st.navigation` already owns the
page list and its position, and exists once per app ($18).

### Naming

- **`on_select` instead of `on_search_select`:** shorter, but on `st.navigation` it reads as "a page was
  selected", which [#8073](https://github.com/streamlit/streamlit/issues/8073) asks for separately.
- **Search on by default for apps with many pages:** changes the layout and claims a shortcut in
  existing apps ($42).

## Rollout

1. **`search=True`.** Useful on its own and handled in the browser.
2. **`search` as a function, with `on_search_select`.** This depends on the suggestions spec, which
   defines how functions run without a rerun.

## Open Question

How many apps have enough pages to benefit from step 1? Streamlit already records the number of pages
per app, so this can be checked before building. If few apps have more than about ten pages, step 2
should come first.

## Out of Scope (Future Work)

- **`format_func` for results,** so dictionaries and database rows don't need a `__str__` method.
- **Results that are links,** through Option 2.
- **Results from individual pages,** available only while that page is open.
- **A custom shortcut or placeholder, and opening search from code.** The last one would also give
  `position="hidden"` apps a clickable trigger.
- **AppTest and agent API access.** The agent snapshot already lists every page. Running a query and
  selecting a result would need a new operation in both.

## Checklist

| Item | ✅ or comment |
| --- | --- |
| Works on SiS, Cloud, etc? | ✅ Uses the app's own navigation and WebSocket connection. In an embedded app, the shortcut needs focus inside the app, and the search field works regardless. |
| No breaking API changes | ✅ Two keyword-only parameters. The defaults keep today's behavior. |
| No new dependencies | ✅ React Aria and the fuzzy matcher used by `st.selectbox` already ship with Streamlit. The dialog should load on first use. |
| Metrics collected | ✅ Whether `search` is off, on, or a function. Queries, labels, and results are never recorded or logged. |
| Any security/legal impact? | ⚠️ A search function runs without a rerun, so it needs the limits proposed for suggestions: a timeout, a cap on concurrent calls, and capped results. The query is untrusted input, so database queries must be parameterized. The function decides who sees which results, and the target page must still check access, because its URL can be opened directly. Labels built from user data are rendered as Markdown, as in other option labels. |
| Any docs changes needed? | ✅ `st.navigation`, the multipage apps guide, and the bundled agent skill. |
