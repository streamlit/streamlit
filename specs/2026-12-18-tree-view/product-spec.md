---
author: lukasmasuch
created: 2026-12-18
---

# `st.tree` element

## Summary

Add `st.tree`, which displays a list of items that can nest. A list without children
renders as a plain list, and items with children expand and collapse. Like `st.dataframe`,
the tree is read-only by default. `on_select` turns on single selection or checkbox
selection, and `on_action` turns on a menu of actions on each item. One element covers
file and schema browsers, hierarchical filters, and chat history lists.

```python
event = st.tree("Catalog", catalog, on_select="rerun", key="catalog")
if event.selection.ids:
    show_details(event.selection.ids[0])
```

## Problem

`st.json` expands raw nested data, and `st.radio` and `st.pills` select among short, flat
options. Streamlit has no element that displays a hierarchy of labeled rows, and no list
of rows that viewers can select and act on.
[#7947](https://github.com/streamlit/streamlit/issues/7947) (34 👍) asks for a tree view
with checkboxes. The requests and workarounds fall into four groups:

- **Hierarchical filters:** pick regions, product categories, or ICD-10 codes at any
  level, with checkboxes that apply to whole branches. Today apps use
  [`streamlit-tree-select`](https://github.com/Schluca/streamlit_tree_select) (63k
  downloads a month, no release since 2022) or `sac.tree` from
  [`streamlit-antd-components`](https://github.com/nicedouble/StreamlitAntdComponents)
  (82k a month for the whole library).
- **File and schema browsers:** pick a file in a repository for an LLM to review, or
  browse database → schema → table → column
  ([#7624](https://github.com/streamlit/streamlit/issues/7624),
  [forum thread with 30k views](https://discuss.streamlit.io/t/file-browser-to-select-a-folder-or-a-file/49325)).
- **Selectable lists:** chat history in the sidebar, saved reports, or records in a
  master-detail layout
  ([forum thread with 22k views](https://discuss.streamlit.io/t/how-to-create-a-chat-history-on-the-side-bar-just-like-chatgpt/59492)).
  [`streamlit-option-menu`](https://github.com/victoryhb/streamlit-option-menu), a
  single-select menu used mostly for page navigation, gets 289k downloads a month.
- **Read-only hierarchies:** org structures, bills of materials, or the contents of a
  dataset. Apps fall back to `st.json`, nested `st.expander`s, or Markdown lists.

The community components have these problems:
- **No stable item IDs in `sac.tree`.** It returns either labels, which collide when they
  repeat, or flat positions, which shift when items change. `streamlit-tree-select`
  separates values from labels.
- **No single-select mode** in `streamlit-tree-select`.
- **Styling** doesn't follow the Streamlit theme.
- **A rerun on every click**, with no way to opt out.
- **Default selections** don't appear until the app reruns.

Only file-browser components offer actions on each item.

Without a component, chat history is built from buttons, as in the
[agent app demo](https://github.com/streamlit/demos/tree/main/agent-app):

```python
with st.sidebar, st.container(height=320, gap=None):
    for chat in chats:
        is_open = chat.id == st.session_state.chat_id
        st.button(
            f"**{chat.title}**" if is_open else chat.title,
            key=f"chat-{chat.id}",
            type="tertiary",
            width="stretch",
            on_click=open_chat,
            args=(chat.id,),
        )
```

This needs one widget per row, and it has no real selected state, no list keyboard
navigation, and no way to show rename and delete actions without another button per
row. Grouping chats by date or nesting folders needs expanders on top.

### Goals

- One element for flat lists and nested trees, styled like the rest of Streamlit.
- Single selection, and multi-selection with checkboxes that cascade through branches.
- A read-only mode, and actions on each item that work with or without selection.
- Stable item IDs, programmatic selection, and keyboard and screen-reader support.

### Non-goals

- Navigation between pages. `st.navigation` owns that, including deeper sections
  ([#5889](https://github.com/streamlit/streamlit/issues/5889)) ($20).
- A dropdown tree select for compact filters. See [follow-ups](#follow-ups).
- Hierarchical rows in `st.dataframe` (tree grids).

## Proposal

### API

```python
st.tree(
    label: str,
    items: TreeItems,
    *,
    key: Key | None = None,
    help: str | None = None,
    on_select: Literal["ignore", "rerun"] | WidgetCallback = "ignore",
    selection_mode: Literal["single", "multi"] = "single",
    selection_default: TreeStateInput | TreeState | None = None,
    on_action: Literal["ignore", "rerun"] | WidgetCallback = "ignore",
    expanded: bool | int = False,
    disabled: bool = False,
    label_visibility: Literal["visible", "hidden", "collapsed"] = "visible",
    width: Width = "stretch",
    height: Height = "content",
) -> DeltaGenerator | TreeState
```

`st.tree` returns a `DeltaGenerator` while both `on_select` and `on_action` are
`"ignore"`. Otherwise it returns a `TreeState`. Overloads on those two literals narrow
the return type, as they do for `st.dataframe` ($12, $13).

| Parameter | Description |
| --- | --- |
| `label` | Accessible name, shown above the tree like a widget label. Inline Markdown. Required even when hidden ($49). |
| `items` | The items, in display order, as lists and dicts. See [Items](#items). |
| `key` | Identity, and the `st.session_state` key for the tree's state while `on_select` or `on_action` isn't `"ignore"`. Use one when `items` change between reruns. |
| `help` | Tooltip next to the label. |
| `on_select` | `"ignore"` (default): nothing can be selected. `"rerun"`: viewers can select items, and each change reruns the app. A callable: reruns the app and runs the callback before the script. |
| `selection_mode` | `"single"` (default): one item is highlighted. `"multi"`: each item gets a checkbox. Applies only when `on_select` isn't `"ignore"`. |
| `selection_default` | Initial selection, used while no selection is stored, as `{"selection": {"ids": [...]}}`. Assignments to `st.session_state[key]` take the same shape. |
| `on_action` | `"ignore"` (default): item `actions` aren't shown. `"rerun"` or a callable: each item with `actions` gets a menu, and picking an action reruns the app. |
| `expanded` | Initial expansion, using the `st.json` grammar: `False` (default) collapses every branch, `True` expands them all, and an integer expands that many levels, so `expanded=1` opens the top-level branches. The integer must be non-negative, and `0` matches `False`. |
| `disabled` | Turns off selection and actions. Viewers can still expand and collapse. Has no effect on a read-only tree. |
| `label_visibility` | `"visible"` (default), `"hidden"`, or `"collapsed"`, as for widgets. |
| `width` | `"stretch"` (default), `"content"`, or pixels ($45). |
| `height` | `"content"` (default) grows with the expanded items. With pixels, the tree scrolls inside that height. `"stretch"` fills a fixed-height parent and scrolls inside it, and elsewhere matches the content, as for `st.tabs`. |

### Items

`items` uses lists for order and dicts for nesting, the way `st.navigation` groups pages
into sections with a dict:

- In a list, each entry is an item (which renders as a leaf) or a dict.
- In a dict, each key is an item, and its value holds that item's children: a list, a
  dict, or `None`. A key whose value is `None` or empty renders as a leaf.
- Each item is a string or an `st.TreeItem`. Dicts keep their insertion order.
- Any sequence other than a string works as a list, such as a tuple, and any mapping
  works as a dict, as for `st.navigation`.

The `TreeItems` type in `streamlit.typing` describes this grammar, so type checkers flag
malformed trees. Mapping keys are invariant, so `TreeItems` spells string keys and
`st.TreeItem` keys as separate mapping types, and trees built in a variable first
type-check too. mypy still needs a `TreeItems` annotation on a variable whose list mixes
strings and dicts, or whose dict mixes string and `st.TreeItem` keys. That's why
`TreeItems` is exported, as the first input type in
`streamlit.typing`: an exception to the output-first rule of the
[public typing spec](../2026-07-21-public-typing/product-spec.md).

```python
st.tree(
    "Project files",
    {
        ":material/folder: src": ["app.py", "utils.py"],
        "README.md": None,
    },
)
```

**Labels:**
- Labels are inline Markdown on one line, without links.
- A long label is truncated with an ellipsis. Hovering it or moving keyboard focus to it
  shows the full label in a tooltip, and screen readers read the full label.
- A leading emoji or Material icon renders in the icon slot before the label. This is
  the same rule `st.pills` and `st.segmented_control` apply to their options ($45).

A string's ID is the string itself, icon included, just as `st.pills` returns its options
unchanged. Selections that the app sets include the icon too, as in
`":material/folder: src"`.

`st.TreeItem` stands in for a string, including as a dict key, when an item needs more
than a label:

```python
st.TreeItem(
    label: str,
    *,
    id: str | int | None = None,
    selectable: bool = True,
    actions: Sequence[str] | None = None,
)
```

| Parameter | Description |
| --- | --- |
| `label` | Same grammar as a string item. |
| `id` | Returned with its original type in the selection and action events. Defaults to `label`. |
| `selectable` | `False` keeps the item out of selection, for section headers such as "Today". |
| `actions` | Labels for the item's action menu, in the `st.menu_button` option grammar. Shown only while `on_action` isn't `"ignore"`. An empty sequence shows no menu, like `None`. |

`st.TreeItem` is immutable and compares by value, so it works as a dict key: items with
the same arguments are equal, and `actions` is stored as a tuple. It has no `children`,
so dicts are the only way to nest ($46). `st.tree` accepts it wherever it accepts a
string, as `st.navigation` accepts `st.Page` wherever it accepts a page path.

```python
catalog = {
    ":material/database: sales": [
        st.TreeItem(":material/table: orders", id="sales.orders"),
        st.TreeItem(":material/table: customers", id="sales.customers"),
    ],
}

regions = {}  # Continent → country → city
for row in cities.itertuples():
    country = regions.setdefault(row.continent, {}).setdefault(row.country, [])
    country.append(st.TreeItem(row.city, id=row.city_code))
```

When `on_select` or `on_action` isn't `"ignore"`, IDs must be unique across the whole
tree, not only among siblings. `1` and `"1"` count as the same ID, because both reach
the browser as the same text. A read-only tree accepts duplicates, because it returns
nothing they could mix up.

Labels repeat in many real trees, such as `__init__.py` in a file tree or Luxembourg in
both the country and city levels. Trees built from data should therefore use
`st.TreeItem` with an `id`, and the docstring says so. Duplicates depend on the data, so
raising on them is a deliberate exception to $23. Two items sharing an ID would share
one selection state and return wrong results.

### Return value

```python
event.selection.ids  # IDs of the selected items, in tree order
event.action  # None, or {"id": "c3", "label": ":material/edit: Rename"}
```

`TreeState` is a read-only attribute dictionary, like `DataframeState`, and so are its
`selection` and `action`, so `event["selection"]["ids"]` works too. `TreeState` is
importable from `streamlit.typing`, next to `TreeItems`. `TreeStateInput`, the plain-dict
shape that `selection_default` takes, stays internal like `DataframeStateInput`. With a
`key`, `st.session_state[key]` holds the same value.

- `selection.ids` is a list in both modes, as `st.dataframe` rows are in `"single-row"`
  mode. It's always empty while `on_select="ignore"`.
- `action` is a trigger, like the `st.column_config.ButtonColumn` click state. It's set
  during the rerun the action caused and `None` on every other run. `label` is the full
  action string, as `st.menu_button` returns it.

Apps set the selection the way they do for `st.dataframe`: assign
`st.session_state[key] = {"selection": {"ids": [...]}}` before the tree runs. A "New chat"
button uses this to open the chat it just created.

Callbacks:

- They take no `args` or `kwargs`, as on `st.dataframe` and the charts, and read the
  event from `st.session_state[key]`. A callable without a `key` is allowed, as on
  `st.dataframe`, but it can't read the event.
- During an `on_action` callback, `action` is set. During an `on_select` callback, it's
  `None`, unless an action reaches the same run.
- A selection change and an action reach the same run when a viewer makes them in quick
  succession. The run then reports both, and `on_select` runs before `on_action`, so the
  action callback sees the new selection.

### Selection

**Single (`selection_mode="single"`):**

- Clicking a selectable item selects it and replaces the previous selection.
- Clicking the selected item again keeps it selected and doesn't rerun.
  - This matches `st.pills(required=True)`. It differs from the clearable default of
    `st.pills(selection_mode="single")` and from `st.dataframe`'s `"single-row"` ($10).
  - The reason: a tree's single selection usually opens something, as in a navigation
    list or a file explorer, and clicking the open chat shouldn't close it.
  - Apps can clear the selection through `st.session_state`. A selection that viewers can
    clear would be a new `selection_mode` value, as `"single-row-required"` is for
    `st.dataframe`.
- A branch is selectable like a leaf, such as a table in a schema browser or a folder in
  a file tree. The chevron toggles expansion without selecting, and selecting doesn't
  expand, so each click has one effect, as in React Aria. Clicking a branch with
  `selectable=False` toggles its expansion.

**Multi (`selection_mode="multi"`):**

- Each selectable item shows a checkbox, and clicking the row toggles it. The chevron
  toggles expansion without checking. Checkboxes show the selection; there is no
  separate "checked" state. This follows the WAI-ARIA tree pattern, React Aria, and MUI.
- Checking or unchecking a branch applies to all of its selectable descendants in one
  interaction, which is one rerun ($34).
- A branch shows as checked when all of its selectable descendants are checked, and as
  partly checked when only some are. A selectable branch without selectable descendants
  checks like a leaf.
- `selection.ids` lists every item that shows as checked: leaves, and branches whose
  selectable descendants are all checked. Partly checked branches and items with
  `selectable=False` are never listed. Because IDs are unique, a filter such as
  `df[df["city_code"].isin(event.selection.ids)]` works without removing the branch IDs
  first.
- An item with `selectable=False` has no checkbox. Checking its parent still cascades
  through it to its selectable descendants.
- Branches follow their descendants. On every run, Streamlit reconciles the stored
  selection with the current items, and a branch with selectable descendants is checked
  only when all of them are. A checked branch that gains a child becomes partly checked.
  A branch that loses all of its selectable descendants also loses the check it had from
  them, rather than staying checked as a leaf. Changing `items` therefore never checks an
  item that viewers or the app didn't check.
- `selection_default` and assigned selections check every selectable descendant of the
  selectable branches they list. The tree's return value in that run reports the result.

### Actions

With `on_action` set to `"rerun"` or a callable, every item that has `actions` gets a
`:material/more_vert:` button at the end of its row. The button shows on hover, on
keyboard focus, and on the selected row, and always on touch devices. It opens a menu
like `st.menu_button`.

- Picking an action reruns the app once and sets `event.action`. Opening or dismissing
  the menu doesn't rerun ($34). If the viewer picks several actions before that run
  starts, the run reports the last one, as for other triggers.
- An action doesn't change the selection. Renaming a chat doesn't open it.
- Actions are data, so items can differ: a file and a folder can offer different
  actions, and a section header can offer none. This follows `ButtonColumn`, where the
  cell data defines the buttons.
- Actions work while `on_select="ignore"`, which gives an actions-only list.
- A disabled tree hides the action buttons.
- If an action removes the focused row, focus moves to the next row, to the previous row
  when it was the last one, or to the tree itself when no rows remain ($51).

### Expansion

Expansion is view state, so it stays in the browser and never reruns the app ($39).

- `expanded` applies to each branch the first time it renders, including branches added
  later. Changing `expanded` doesn't affect branches that already rendered ($40).
- When the app sets the selection, through `selection_default` or `st.session_state`,
  the ancestors of the newly selected items expand so they are visible ($51). In multi
  mode, only the ancestors of the topmost newly selected items expand. Assigning the
  current selection again expands nothing, so apps that sync the selection on every run
  don't reopen branches the viewer collapsed.
- Expansion is tracked by each branch's path of IDs from the root, so same-named folders
  under different parents (allowed in read-only trees) open independently. Expansion
  survives reruns. With a `key`, it also survives changes to `items` for every branch
  whose path still exists.
- A list where no item has children reserves no space for chevrons and renders like a
  plain list.

### State and identity

- Without a `key`, changing any parameter creates a new tree with the default selection,
  as for other widgets. Lists whose items change, such as chat history, need a `key`.
- With a `key`, the selection keeps every ID that is still a selectable item and drops
  the rest without a rerun, as `st.multiselect` drops options that no longer exist ($40).
  In multi mode, branches then follow their descendants, so a branch can lose its check
  even though its ID remains.
- Changing `selection_mode` resets the selection, because the modes read a selected
  branch differently: in multi mode it includes its subtree.
- `label`, `help`, `width`, `height`, `expanded`, `disabled`, and `label_visibility` are
  presentation parameters, so changing them never resets a keyed tree. The same holds for
  `on_action` and for the labels of items that have an `id`. `selection_default` only
  seeds the selection, so changing it later doesn't overwrite what viewers chose ($40).
- A string item's label is its ID, so renaming it drops it from the selection. Items that
  viewers can rename, such as chats, need an `st.TreeItem` with an `id`.

### Placement

- **Forms:**
  - Selections are sent with the form submission, as for `st.dataframe`. Forms are also
    the way to batch several changes into one rerun.
  - A callable `on_select` raises, following the form callback policy.
  - `on_action` raises inside a form unless it's `"ignore"`. This follows `st.menu_button`
    rather than `ButtonColumn`, whose clicks work in forms, because an action is meant to
    take effect right away.
- **Fragments:** selections and actions rerun the enclosing fragment.
- **Sidebar and dialogs:** supported. In the sidebar, `height` keeps a long list from
  growing the sidebar.
- **Cached functions:** a read-only tree replays like other elements. With selection or
  actions on, the tree gets the same behavior and warning as other widgets, as
  `st.dataframe` does with selection on.

### Failures

**Always raise.** These calls fail on every run, so authors see the error right away
($23):

- an invalid `selection_mode`, `expanded`, `width`, or `height`
- an `st.TreeItem` whose `id` isn't `None`, a `str`, or an `int` (a `bool` raises), or
  whose `actions` isn't `None` or a sequence of strings (a bare string raises rather than
  splitting into characters), raised when the item is created
- `selection_default` with `on_select="ignore"`, or a selection assigned through
  `st.session_state` to an actions-only tree, as for `st.menu_button`
- a callable `on_select`, or `on_action` other than `"ignore"`, inside a form
- an `action` other than `None` in `selection_default` or an assignment through
  `st.session_state`, or a state with the wrong structure

**Raise even though they depend on the data.** Each of these would otherwise give wrong
results or silently change meaning ($23):

- an item that isn't a string or an `st.TreeItem`
- a list entry that isn't an item or a dict
- a dict value that isn't a list, a dict, or `None`
- duplicate IDs while `on_select` or `on_action` isn't `"ignore"`
- duplicate action labels within one item, as in `st.menu_button`

**Log instead of raising:**

- IDs in `selection_default` or an assignment that aren't selectable items in this run.
  Streamlit drops them and logs their count, not their values ($48).
- More than one ID in single mode. Streamlit keeps the first valid ID, as `st.dataframe`
  does.
- Items with `actions` while `on_action="ignore"`. The menus don't render, and Streamlit
  logs one warning per run.

When `items` change, Streamlit drops the IDs that disappear without logging them.

### Accessibility

- The tree follows the ARIA treegrid pattern through the React Aria `Tree` component:
  - Arrow keys move between items, and Right and Left expand and collapse.
  - Home and End work, and typing jumps to a matching item.
  - Rendered rows report their level, position, and set size within the full tree, also
    when rows are virtualized.
- `label` is the tree's accessible name, including with `label_visibility="collapsed"`.
- Space and Enter select an item in single mode, and Space toggles the checkbox in multi
  mode. The multi-select tree sets `aria-multiselectable`. React Aria doesn't cascade
  selection, so Streamlit computes partly checked branches and exposes them as mixed.
- The action button is a focusable control in the row, named "More actions" plus the
  item label. Right moves focus from a leaf or an expanded branch to its action button,
  and Left moves back to the row, as React Aria does for controls in a row. The menu
  follows `st.menu_button` and returns focus to the button when it closes.
- Labels don't render links, which would compete with the row's own click and focus.
- In read-only mode, only branches respond to pointer hover, so leaves don't look
  clickable when they aren't ($43). Expansion doesn't animate when the viewer prefers
  reduced motion.

### Data exposure and cost

- Every item reaches the browser, including items inside collapsed branches: labels, IDs,
  icons, and action labels. Don't put secrets in any item field: IDs don't show, but the
  browser still receives them.
- The server checks each incoming selection and action against the tree's last run,
  which the viewer acted on, before any callback runs. It ignores selections and actions
  that the run's `on_select`, `on_action`, or `disabled` turned off, selections of
  unknown or non-selectable IDs, and actions an item doesn't offer ($48, $54). The next
  run then reconciles the selection with its own `items`.
- Telemetry records which parameters are used, never labels or IDs.
- With a pixel height, or `"stretch"` in a fixed-height parent, rows are virtualized, so
  long lists scroll smoothly. Otherwise every expanded row renders, so long lists should
  set a height.
- The payload, and the items the server keeps from the last run to check events, grow
  with the number of items. Very large hierarchies, such as a whole file system, need the
  lazy-loading follow-up.
- The frontend component is lazy-loaded, so apps that don't use `st.tree` pay nothing
  ($52).

### Compatibility

`st.tree` is a new command, so no existing app changes.

- **AppTest:** gets a `Tree` node with methods to select items, toggle checkboxes, and
  trigger actions.
- **Agent API:** the protocol gives each element one action, but the tree needs a
  selection value and an action trigger. `support="action_unsupported"` applies to a
  whole element and refuses every write to it. Either the protocol gains a second action,
  or in the first version agents set the selection of trees without actions, and a tree
  with `on_action` reports `action_unsupported` as a whole, as `st.dataframe` does with
  button columns.
- **Both clients** go through the same validation as the browser ($54).
- **Implementation:** the selection and the action share one `key`. `ButtonColumn`
  registers a separate trigger per column, and the tree can do the same internally
  without exposing a second key.

### Design

```text
Read-only                 Single selection           Multi selection
Project files             Catalog                    Regions
▾ src                     ▾ sales                    [-] ▾ Europe
    app.py                  ┃ orders          ⋮      [x]     Germany
    utils.py                  customers              [ ]     France
▸ tests                   ▸ marketing                [x] ▸ Americas
  README.md
```

- Rows use the same height, type, and hover color as the options in the `st.selectbox`
  dropdown, and the selected row uses the selected-option highlight. The tree follows the
  theme in light and dark mode without custom CSS ($50).
- Each level indents by one step. A branch shows a chevron, and an icon sits between the
  chevron and the label.
- The tree has no border by default. Wrapping it in `st.container(border=True)` or
  `st.card` adds one ($19).

### Examples

**Read-only tree:**

```python
st.tree(
    "Project files",
    {
        ":material/folder: src": {
            ":material/folder: pages": ["home.py", "settings.py"],
            "app.py": None,
        },
        "README.md": None,
    },
    expanded=True,
)
```

**Hierarchical filter:**

```python
event = st.tree(
    "Regions",
    regions,  # Built from data in the Items section, with city codes as IDs
    on_select="rerun",
    selection_mode="multi",
    expanded=1,
)
st.dataframe(sales[sales["city_code"].isin(event.selection.ids)])
```

**Chat history with actions:**

```python
RENAME = ":material/edit: Rename"
DELETE = ":material/delete: Delete"


def chat_items(chats):
    return [st.TreeItem(c.title, id=c.id, actions=[RENAME, DELETE]) for c in chats]


with st.sidebar:
    if st.button(":material/add: New chat", width="stretch"):
        chat = create_chat()
        st.session_state.chats = {"selection": {"ids": [chat.id]}}

    today, earlier = group_chats(load_chats())
    event = st.tree(
        "Recent chats",
        {
            st.TreeItem("Today", selectable=False): chat_items(today),
            st.TreeItem("Earlier", selectable=False): chat_items(earlier),
        },
        on_select="rerun",
        on_action="rerun",
        expanded=True,
        height=400,
        label_visibility="collapsed",
        key="chats",
    )

if event.action and event.action.label == RENAME:
    rename_dialog(event.action.id)
elif event.action and event.action.label == DELETE:
    delete_chat(event.action.id)
    st.rerun()

show_chat(event.selection.ids[0] if event.selection.ids else None)
```

## Alternatives considered

### API shape: interactions opt in, read-only by default — preferred

Selection and actions are off until `on_select` or `on_action` turns them on, as on
`st.dataframe` and the charts.

- `on_select="ignore"` means what it means on `st.dataframe` and the charts: no
  selection. On a widget, `on_change="ignore"` instead keeps tracking the value without
  rerunning (from the
  [on-change modes spec](../2026-04-14-on-change-modes/product-spec.md)).
- Read-only trees and actions-only lists need no special values.
- A state object reports the selection and the action, so adding fields later doesn't
  change the return type.
- `st.dataframe` already supports `selection_default`, assignment through
  `st.session_state`, and selections inside forms. This shape gives up little next to a
  widget: forms batch selections, and query-param binding can follow.
- The cost: the most common case needs `on_select="rerun"`, and it reads
  `event.selection.ids` instead of a returned value.

### API shape: a selection widget

`st.tree(label, items, selection_mode="single" | "multi" | None, on_change=...)` returns
the selected ID or IDs, like `st.pills`.

- Pros: the shortest selection code, and a familiar shape for anyone who knows
  `st.multiselect`.
- Cons:
  - Actions need a second output next to the returned selection. That means either a
    compound value that replaces the plain return or a separate key, as `ButtonColumn`
    uses.
  - Read-only needs its own spelling, `selection_mode=None`, and returns a meaningless
    `None`.
  - A widget's `on_change="ignore"` would mean "keep the selection without rerunning,"
    not "no selection."

### API shape: on by default, with `on_select="ignore"` to turn off

The same element, with `on_select="rerun"` as the default.

- Pros: selection works without an extra argument.
- Cons: it would be the only command where `on_select` defaults to `"rerun"`, and it puts
  every display-only tree on the opt-out path. An element whose selection is on by default
  is better shaped as the widget above.

### Separate commands for lists and trees

React Aria splits `GridList` and `Tree`, and Primer splits `NavList` and `TreeView`.
Python frameworks (NiceGUI, Taipy, Dash Mantine, Panel) use one tree. A flat list is a
tree without children. Two commands would duplicate every parameter, and a list command
would need nesting as soon as chats are grouped by date ($46).

### Extend existing commands

Existing commands cover only parts of this ($18), as the [non-goals](#non-goals) explain:
`st.navigation` fits pages, `st.dataframe` fits tables, and nested options in
`st.multiselect`, a follow-up, would fit compact filters. None of them displays a
hierarchy of labeled items that expands in place, and `st.json` shows raw data. For
short, flat choices, `st.radio` or `st.pills` stays simpler. `st.tree` fits lists that
need actions on each item or grouping later.

### Item format

- **Lists and dicts, with `st.TreeItem` for settings (preferred):**
  - Pros:
    - Static trees stay as short as the data. This is the `st.navigation` pattern of a
      section dict plus `st.Page`, and the icon rule from `st.pills`.
    - Settings sit next to the item they belong to.
    - There are no keys to mistype.
  - Cons: a new top-level class, and a string's ID includes its icon prefix.
- **Item dicts with `label`, `id`, `children`, and `icon` keys** (Ant, NiceGUI, MUI):
  - Pros: one grammar for every tree.
  - Cons:
    - Static trees are verbose.
    - A mistyped key such as `"childern"` silently changes meaning.
    - Item dicts can't be combined with the dict shorthand, because `{"label": "x"}`
      could be either a branch named "label" or an item.
- **Any values plus `format_func`**, like `st.selectbox`:
  - Pros: selections return the original objects ($14), and there's no new class.
  - Cons: per-item actions and section headers become tree-level callables full of
    `isinstance` checks.

### Multi-select results

| Returned items | Used by | Trade-off |
| --- | --- | --- |
| Every checked item (preferred) | Ant Tree, `streamlit-tree-select` default, `streamlit-arborist` | Complete. Still correct when lazy-loaded branches arrive later. |
| Checked leaves only | Quasar / NiceGUI, Dash Mantine, Ant `TreeSelect` default | Ready for filtering, but a checked branch whose children haven't loaded can't be reported. |
| Topmost checked items | Ant `SHOW_PARENT` | Compact, but every filter has to expand branches itself. |

Checkboxes that don't cascade are a [follow-up](#follow-ups).

### Default IDs

- **Label (preferred):** the simplest form for static trees and flat lists. Interactive
  trees with duplicate labels raise, with a clear fix.
- **Label path** (`"src/app.py"`): unique for file trees. But it's ambiguous when labels
  contain the separator, and nested IDs aren't the leaf label, so `isin` filters need the
  last segment.
- **Position:** unstable when items change. `sac.tree` users report this problem.

### How actions are reported

- **`actions` on `st.TreeItem` plus `on_action` (preferred):** actions vary per item,
  and the event arrives in the same state object as the selection.
- **A tree-level `actions` list:** simpler for uniform menus, but section headers and
  folders need per-item exceptions anyway, which would be a second spelling.
- **A callback that receives the item and action:** novel in Streamlit, where callbacks
  receive no event arguments ($11).

### Naming

- `st.tree` (preferred): the standard name for this element ($8), short, and a noun ($31).
- `st.tree_view`: longer, with no added meaning.
- `st.tree_select`: wrong for read-only trees.
- `st.list` or `st.list_view`: hides the nesting, and is easy to confuse with Markdown
  lists and Python's `list`.
- `on_action` instead of `on_click`, which `st.menu_button` and `ButtonColumn` use:
  `on_click` would read as a click on the row, which is a separate follow-up ($7, $9).

## Follow-ups

These are compatible additions that user feedback can prioritize:

- **Search:** a filter box for large trees. Requested on `st_ant_tree` and
  `streamlit-tree-select`.
- **Lazy loading:** load a branch's children when it expands
  ([tree-select #9](https://github.com/Schluca/streamlit_tree_select/issues/9)). This
  needs an expansion event, and children that load into a checked branch start checked.
- **Expansion in Python:** an opt-in `on_expand` that reports open branches.
- **Drag and drop:** reorder and re-parent items, as #7947 asks. The React Aria `Tree`
  supports this with keyboard and screen reader.
- **Disabled items:** a `disabled` argument on `st.TreeItem`, with rules for how checks
  cascade past disabled items.
- **Richer rows:** a per-item `caption`, `help`, and badge or count, and per-item
  `expanded`.
- **More selection modes:** a single selection that viewers can clear, checkboxes that
  don't cascade, a leaves-only result, and `max_selections`.
- **Other inputs:** build items from paths or a dataframe with parent IDs, like
  shinyWidgets `create_tree` ($29).
- **Dropdown tree select:** nested options in `st.multiselect` and `st.selectbox`
  ([#8663](https://github.com/streamlit/streamlit/issues/8663)).
- **Row click as an action:** lists that open something without keeping a selection.
- **Inline rename.**

## Open questions

1. **Default `selection_mode`.** Should it be `"single"`, as proposed and as `st.pills`
   does, or `"multi"`, as `st.dataframe` does? Most community tree components lead with
   checkboxes, while navigation lists are single-select.
2. **Clearing a single selection.** Is a single selection that viewers can't clear the
   right default, given that `st.pills` and `st.dataframe` let viewers clear theirs?
3. **Actions in the first version, or as the first follow-up?** The return type allows
   both. Actions bring:
   - a second agent API action;
   - a value and a trigger under one key;
   - the new `on_action` name;
   - the form rule;
   - the `on_action="ignore"` warning.

   Without actions, `st.TreeItem` keeps only `id` and `selectable`.
4. **Errors that depend on the data.** Interactive trees raise on duplicate IDs, and
   every tree raises on items that aren't strings or `st.TreeItem`s, such as the years or
   missing values of a tree built from a dataframe. Is raising acceptable ($23), or
   should Streamlit fall back? It could turn off selection on colliding items and log a
   warning, and render other values with `str()`, as `st.pills` does, keeping integers
   as IDs.

## Checklist

| Item                         | ✅ or comment |
|------------------------------|---------------|
| Works on SiS, Cloud, etc?    | ✅ Frontend element with standard widget state. |
| No breaking API changes      | ✅ New command. |
| No new dependencies          | ✅ `react-aria-components` is already a dependency. |
| Metrics collected            | ✅ Standard command and parameter usage, never labels or IDs. |
| Any security/legal impact?   | All items reach the browser. The server validates selections and actions. |
| Any docs changes needed?     | New API reference page and an entry in the embedded Streamlit skill. |
