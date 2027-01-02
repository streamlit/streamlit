---
author: lukasmasuch
created: 2027-01-02
---

# Page shortcuts (`query_params` on `st.Page`)

## Summary

Let `st.Page` point to another `st.Page` and set query parameters. The result is a **shortcut**: an extra item in the navigation menu that opens an existing page with preset query parameters. One report page can then appear as "All regions", "EMEA", and "APAC" without becoming three pages.

```python
import streamlit as st

report = st.Page("report.py", title="All regions")

pg = st.navigation(
    {
        "Revenue": [
            report,
            st.Page(report, title="EMEA", query_params={"region": "EMEA"}),
            st.Page(report, title="APAC", query_params={"region": "APAC"}),
        ]
    }
)
pg.run()
```

```python
# report.py
import streamlit as st

region = st.selectbox(
    "Region", ["All", "EMEA", "APAC"], key="region", bind="query-params"
)
```

## Problem

Apps often have one page that people open in a few well-known states: a report per region, a ticket list per status, a dashboard per customer. Query parameters already describe those states, and `bind="query-params"` connects them to widgets. `st.page_link` and `st.switch_page` can both open a page with query parameters ([#8112](https://github.com/streamlit/streamlit/issues/8112), 120 reactions). The navigation menu can't.

Today's workarounds each give something up:

- **Register the same file several times with different `url_path` values.** Each entry is a separate page with its own widget state, so switching from "EMEA" to "APAC" resets every other filter. The page also has to translate its own `url_path` into a filter, and the same view ends up with two URLs (`/emea` and `/report?region=EMEA`).
- **Hide the navigation and rebuild it with `st.page_link`.** This loses the built-in sections, top navigation, and overflow handling. Every link to the current page is also highlighted, whatever its query parameters are.

No open issue asks for this in the navigation menu specifically. The evidence is the demand for the `st.page_link` version and the gap it leaves.

## Proposal

### API

`st.Page` accepts a `Page` as its first argument and gets one new keyword-only parameter:

```python
st.Page(
    page: str | Path | Callable[[], None] | Page,
    *,
    title: str | None = None,
    icon: str | None = None,
    url_path: str | None = None,
    default: bool = False,
    visibility: Literal["visible", "hidden"] = "visible",
    help: str | None = None,
    query_params: QueryParamsInput | None = None,
)
```

`query_params` accepts the same values as in `st.page_link` and `st.switch_page`: a dictionary or an iterable of key-value tuples, where a value is a string or an iterable of strings. `embed` and `embed_options` raise, as they do there. Keys with an empty list are ignored, as if the preset didn't include them.

Type overloads separate shortcuts from regular pages, so type checkers flag most of the invalid combinations listed under **Errors** in [Behavior](#behavior).

For a shortcut, the other parameters work as follows:

| Parameter | On a shortcut |
|---|---|
| `title` | Required. Two items with the same label would be indistinguishable. |
| `icon`, `help` | Inherited from the target when omitted, like in `st.page_link`. `""` shows none. |
| `visibility` | Applies to the shortcut's own menu item. `"hidden"` is the same as leaving the shortcut out of the menu. |
| `url_path`, `default` | Not allowed. They belong to the target. |

The shortcut's `url_path` property returns the target's. `Page` doesn't get a `query_params` property for now.

### Behavior

**Identity.** A shortcut is not a page. It has no URL pathname, script, or widget state of its own. Moving between shortcuts to the same page is a rerun of that page, so its other widgets, Session State, and scroll position are kept. In the example above, `report` is the default page, so `/?region=EMEA` is the URL for that view. Opening it directly applies the same preset.

**Clicking an item.** Each menu item for a page with shortcuts stands for a complete preset of the parameters that the page's shortcuts set. Clicking one:

1. Removes every query parameter that *any* menu shortcut to that page sets, and resets widgets bound to those parameters to their defaults. This includes values kept from an earlier visit to the page.
2. Applies the clicked item's own parameters, including to bound widgets.
3. Treats all remaining parameters like `st.page_link` does: embed parameters and other bound parameters stay, and the rest are cleared.

The target's own item follows the same steps with no parameters to apply. Without step 1, clicking "All regions" while "EMEA" is open would do nothing, because the menu keeps the current parameters when the current page is clicked. Likewise, going from a `region` shortcut to a `status` shortcut would silently keep the region.

Like other URL changes, a click leaves disabled widgets unchanged and doesn't run `on_change` callbacks.

Pages without shortcuts keep today's click behavior. So does the logo.

A click adds at most one browser history entry, and none if the final URL is unchanged, so Back returns to the previous preset. The menu item's link includes the query string, so "Open in new tab" and "Copy link" work.

**Presets are starting points.** The parameters are applied on click and not enforced afterwards. Users can change the filter on the page as usual. A shortcut is not access control: anyone who can open the page can set any parameter.

**Highlighting.** One item is highlighted for the current page:

1. A shortcut with at least one parameter matches when all of its parameters match the current ones. Extra parameters in the URL don't matter, and multiple values for a key can be in any order.
2. If several shortcuts match, the one with the most parameters in the URL wins, then the one with the most parameters overall, then the first in the menu.
3. If none match, the target's own item is highlighted. If the target is hidden, the first shortcut with an empty preset is, if there is one.

An empty preset is allowed because presets can come from data. It acts like the target's own item.

The highlight follows the URL, so it updates as soon as a user changes a bound widget, including inside a fragment.

Bound widgets remove their parameter from the URL while they hold their default value. A parameter therefore also matches when it is missing from the URL and the widget bound to it currently holds the preset value. Otherwise `{"region": "EMEA", "year": "2027"}` would never be highlighted if 2027 is the default year. A preset that only repeats defaults shows the same view as the target's item, so it is highlighted instead of that item.

**`st.navigation`.** It returns the target page, never the shortcut, so `pg == report` holds for every preset, and the browser tab shows the target's title. The page reads `st.query_params` or its bound widgets to tell presets apart. Automatic default-page selection skips shortcuts. Visible shortcuts count as menu items for `expanded` and for the rule that hides a menu with only one visible item.

**`st.page_link` and `st.switch_page`.** Passing a shortcut is the same as passing its target with the shortcut's `query_params`. An explicit `query_params` argument replaces the preset entirely, and `{}` applies no preset. `st.page_link` uses the shortcut's title, icon, and help as defaults. The shortcut doesn't have to be in the menu, but its target has to be registered. `st.switch_page` still raises if a parameter is bound to a widget on the current page.

Unlike a menu click, these commands don't clear bound parameters set by other shortcuts. If the user chose "EMEA" earlier in the session, a link to a shortcut that only sets `status` keeps the region, even from another page. This matches what they do today for bound parameters they don't set.

**Unbound widgets.** A page can read `st.query_params` directly, but a keyed widget without `bind` keeps its current value when the preset changes. The docs should recommend `bind="query-params"` for presets.

**Errors.** These fail on every run, so they raise:

- `query_params` without a `Page` as the first argument. The message shows how to define the target first.
- A `Page` as the first argument without `query_params`.
- A missing `title`, or `url_path` or `default=True` on a shortcut.
- A shortcut whose target is an external URL or another shortcut.
- Calling `.run()` on a shortcut.

A shortcut passed to `st.navigation` without its target also raises. This can depend on the user if the app builds its page list per user, but there is no page to open. The message suggests adding the target with `visibility="hidden"`, or removing the shortcut if the user shouldn't have access, because hidden pages can still be opened by URL.

Two regular pages with the same URL pathname still raise, as they do today.

**Accessibility.** Shortcuts are regular links in the navigation menu. The highlighted one gets `aria-current="page"`, so there is at most one per menu.

**Other clients.**

- The agent snapshot keeps listing each page once, because agents address pages by `url_path`. A page's visible shortcuts are listed on its entry with their `title`, `help`, and `query_params`. Agents open one with the existing `page` and `query_params` request fields. Such a request keeps the values of widgets bound to other shortcuts' parameters, like `st.page_link` does, and can't move a bound widget back to its default. To reset those widgets, an agent sends a separate `widget_state` request.
- Hosts that receive the app's page list get only real pages. A shortcut would appear there as a duplicate that opens without its parameters.
- AppTest has no menu clicks. Tests set `AppTest.query_params` to run a preset.

### Prerequisite

[#18717](https://github.com/streamlit/streamlit/issues/18717) has to be fixed first. `st.page_link` currently appends its parameters to bound ones, or changes the URL without updating the widget when the widget is in the entrypoint file. It also ignores a value that equals the widget's default, so the widget keeps its old value. Shortcuts need the same "replace the bound value" behavior.

### Examples

Show only presets, without an item for the unfiltered page:

```python
tickets = st.Page("tickets.py", title="Tickets", visibility="hidden")

st.navigation(
    [
        tickets,
        st.Page(
            tickets,
            title="Open",
            icon=":material/inbox:",
            query_params={"status": "open"},
        ),
        st.Page(
            tickets,
            title="Urgent",
            icon=":material/priority_high:",
            query_params={"status": "open", "priority": "high"},
        ),
        st.Page(
            tickets,
            title="Closed",
            icon=":material/check:",
            query_params={"status": "closed"},
        ),
    ]
).run()
```

With `?status=open&priority=high`, both "Open" and "Urgent" match, and "Urgent" is highlighted because it has more parameters.

`tickets` is the default page, so the app starts there. If the default of its bound `status` widget matches a preset, such as `"open"`, the start page shows and highlights that preset. Otherwise, nothing is highlighted.

Build the menu from data:

```python
customer = st.Page("customer.py", title="All customers")
favorites = [
    st.Page(customer, title=name, query_params={"customer": id})
    for id, name in load_favorites()
]
st.navigation({"Customers": [customer, *favorites]}).run()
```

### Alternatives

**Option 1: Pass a `Page` with `query_params`** ✅ PREFERRED

- Pros: Reusing a page is explicit, so the error for accidental duplicate pathnames stays. Shared identity, state, and URL follow from the target. Extends an existing command, and `query_params` keeps its name and meaning.
- Cons: The target needs its own variable. `st.Page` can now return something that isn't a page on its own.

**Option 2: Repeat the source, `st.Page("report.py", query_params=...)`, with a distinct `url_path`**

- Pros: No new argument type. Highlighting needs no matching, because each entry is its own page.
- Cons: Widget state resets between presets, and one view gets two URLs. It's unclear what `/emea?region=APAC` means, or what `/emea` shows once the user changes the filter.

**Option 3: Repeat the source and allow duplicate pathnames when `query_params` differ**

- Pros: The shortest call.
- Cons: Streamlit has to guess whether two entries are the same page. It's unclear which entry's title and icon describe the page, and which one `st.page_link("report.py")` refers to.

**Option 4: A new command for navigation links**

- Pros: Keeps `st.Page` purely about pages.
- Cons: A new name for something `st.Page` nearly does. `st.Page` already covers menu items that aren't pages in the app, such as external URLs.

## Out of Scope (Future Work)

- **Shortcut-specific browser tab title or favicon.** Apps can call `st.set_page_config` on the page.
- **Query parameters on a regular page**, as defaults for when it's opened without any. Widget defaults cover this.
- **Path parameters**, such as `/report/emea`. They depend on nested URL paths ([#8971](https://github.com/streamlit/streamlit/issues/8971)).
- **Nesting shortcuts under their page** in the menu. Sections can group them for now.
- **Matching query parameters when highlighting `st.page_link`.** It keeps highlighting every link to the current page.

## Checklist

| Item | ✅ or comment |
|------|---------------|
| Works on SiS, Cloud, etc? | ✅ Uses the existing navigation and query parameter handling. Hosts keep receiving the same page list. |
| No breaking API changes | ✅ Additive. Click and highlight behavior changes only for pages with shortcuts. |
| No new dependencies | ✅ |
| Metrics collected | ✅ `st.Page` is already tracked. Query parameter values must not be sent. |
| Any security/legal impact? | The browser receives the query parameters of every shortcut in the menu, so they shouldn't contain secrets. Presets don't restrict access. |
| Any docs changes needed? | ✅ `st.Page`, `st.navigation`, `st.page_link`, `st.switch_page`, and the multipage apps guide. |
