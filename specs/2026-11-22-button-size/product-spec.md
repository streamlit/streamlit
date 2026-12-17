---
author: mayagbarnes
created: 2026-11-22
---

# Button `size` parameter

## Summary

Add a keyword-only `size` preset to `st.button`, `st.download_button`,
`st.form_submit_button`, `st.link_button`, `st.popover`, and `st.menu_button`. Buttons can then
be compact in dense layouts such as toolbars, dashboards, and card headers. The values are
`"small"`, `"medium"`, and `"large"`. They set the button's minimum height and
padding, and `"large"` is today's height. When `size` is omitted, buttons look exactly as they
do today. `st.pills` and `st.segmented_control` take the same values and render as `"medium"`
when `size` is omitted. `st.page_link` follows later (see
[Scope](#scope-across-the-button-family)).

## Problem

**GitHub issue:** [#8822](https://github.com/streamlit/streamlit/issues/8822)

Every Streamlit button is 2.5rem tall. That works for form actions but is too dominant in
places where buttons are secondary: toolbars above a chart, action rows in a card, table
row actions, and BI-style dashboards. The issue reporter avoids `st.button` because it
"looks too big".

### Current workarounds

- Injecting CSS with a key-scoped selector (for example `.st-key-<key> button { min-height: ... }`).
  Every button needs a `key`, the inner `button` selector depends on Streamlit's DOM, and
  hard-coded sizes ignore theme tokens ($53).
- Using `type="tertiary"` or an icon-only button to look lighter. That changes the visual
  weight but not the height, so rows stay tall.

### Goals

- One supported, theme-aware way to make a button shorter.
- No change for existing apps.
- A scale that the other button-like commands and future containers, such as a card, can
  reuse.

### Non-goals

- Changing the label font size (see [Behavior](#behavior)).
- A global theme option for the default button height (see
  [Alternatives considered](#alternatives-considered)).
- Sizing the built-in buttons of other widgets (file uploader, camera input, audio input,
  chat input) or app chrome.

## Proposal

### API

```python
st.button(label, *, size: Literal["small", "medium", "large"] | None = None, ...)
st.download_button(label, data, *, size=..., ...)
st.form_submit_button(label, *, size=..., ...)
st.link_button(label, url, *, size=..., ...)
st.popover(label, *, size=..., ...)
st.menu_button(label, options, *, size=..., ...)
```

For `st.popover` and `st.menu_button`, `size` applies to the button that opens the popover or
menu.

`None` (default) means "not set" and renders as `"large"`, the height buttons have today. A
future container may derive a different default (see [Container defaults](#container-defaults)).
An explicit value, including `"large"`, always wins ($3).

| `size`      | Minimum height | Horizontal padding | Vertical padding | Line height |
| ----------- | -------------- | ------------------ | ---------------- | ----------- |
| `"small"`   | 1.5rem         | narrower           | none             | tighter     |
| `"medium"`  | 2rem           | same as default    | smaller          | default     |
| `"large"`   | 2.5rem         | default            | default          | default     |

Each height already exists in Streamlit: `"small"` is the height of a checkbox or toggle,
`"medium"` the default height of pills and segmented controls, and `"large"` the height of
text inputs and buttons. Padding columns are relative to the `"large"` default. The tighter line height is what keeps
a single-line label inside 1.5rem: the default line height of 1.6 on a 1rem font is already
taller than 24px.

Design confirmed these minimum heights. Exact padding stays a theme token and can change
without an API change.

### Examples

```python
# A compact toolbar above a chart.
csv = b"a,b\n1,2\n"
with st.container(horizontal=True, vertical_alignment="center"):
    st.button("Refresh", icon=":material/refresh:", size="small")
    st.download_button("Export", data=csv, file_name="data.csv", size="small")
    st.link_button("Docs", "https://docs.streamlit.io", size="small")

# A compact popover trigger next to compact buttons.
with st.container(horizontal=True, vertical_alignment="center"):
    st.button("Refresh", size="small")
    with st.popover("Filters", size="small"):
        st.checkbox("Only active")

# A compact submit button.
with st.form("search"):
    q = st.text_input("Query")
    st.form_submit_button("Search", size="medium")
```

### Behavior

- **Minimum height, not fixed height.** The values are minimum heights. A label that wraps
  onto several lines makes the button taller. Whether a label wraps follows the existing
  `wrap` parameter, which `size` doesn't change. A label that doesn't wrap is truncated
  with an ellipsis and the button keeps the height of its size. At `"small"`,
  wrapped lines use the tighter line height.
- **Font size is unchanged.** Only height and padding change, so text stays legible at every
  size and matches surrounding text.
- **Button types.** `"primary"`, `"secondary"`, and `"tertiary"` all take the height.
  Tertiary buttons keep their zero padding, so only the minimum height changes for them.
- **Icons and shortcuts.** Icons keep their default 1rem size, which fits inside the
  1.5rem minimum height, so only the padding around them changes. The `shortcut` hint keeps
  its small font and tight line height, so it also fits at every size. At `"small"` there is
  no vertical padding, so the icon and label define the content height.
- **Mixed rows.** Toolbars often mix sized buttons with controls that stay at 2.5rem, such
  as a collapsed-label `st.selectbox`. Use `vertical_alignment="center"` on the horizontal
  container so they line up, as in the examples above.
- **State and identity.** `size` is part of the element ID, like `width`, for `st.button`,
  `st.download_button`, `st.form_submit_button`, `st.link_button`, and `st.menu_button`.
  - Unkeyed buttons with the same label that differ only in `size` are different elements,
    so a compact toolbar action and a regular one don't collide. The exception is
    `st.form_submit_button`: without a `key` it is identified by its form and label, as with
    `width` today, so same-label submit buttons in one form still need a `key`.
  - With a `key`, the key is the whole identity, so changing `size` keeps the button's state.
  - `st.popover` leaves `size` out of its ID so its open state survives a size change. Only
    stateful popovers (`on_change` other than `"ignore"`) have an ID, so unkeyed stateful
    popovers with the same label still collide and need a `key`.
- **Other widgets' buttons.** `size` only changes the eight commands above. The built-in
  buttons of the file uploader, camera input, and similar widgets keep their current look.
  Omitting `size` reproduces today's rendering on every command, including wrapped
  labels. So does `"large"` on the button commands, `st.popover`, and `st.menu_button`, but
  not on pills and segmented control, where `"large"` is taller than today.
- **Reruns.** None of the interaction behavior changes.
- **Placement.** `size` behaves the same in forms, fragments, dialogs, the sidebar, columns,
  and horizontal containers. It does not change container layout beyond the button's own
  height.
- **Width.** `size` never changes what `width` means; it sets only height and padding.
  With `width="content"`, a button is as wide as its label plus the padding for its size, so
  smaller sizes are narrower. With `width="stretch"`, it fills its share of the row as it does
  today, at every size. When a label doesn't fit the available width (a narrow numeric
  `width`, or a crowded horizontal row), the `wrap` parameter decides what happens, as at
  any size: the label either wraps and makes the button taller, or is truncated with an
  ellipsis at the size's height. `size` doesn't change that choice. There is no
  size-dependent minimum width: to keep buttons in a row equal or wide enough, set `width` or
  use `st.columns`.
- **Failures.** An unsupported value (including a non-string) raises `StreamlitValueError`
  that lists the valid values, before the element is registered. Commands that don't
  support `size`, such as `st.page_link`, reject the keyword with the usual `TypeError`.
- **Accessibility.** The elements, accessible names, keyboard behavior, and focus ring are
  unchanged. See [Accessibility floor](#accessibility-floor) for target size.
- **Data exposure and cost.** The backend adds one optional enum field to the button
  protos. It is unset when `size` is `None`, and an explicit `"large"` is sent as a non-zero
  enum value, with `0` reserved for unset, so the two stay distinguishable. `"large"` and
  unset add no CSS.
- **Compatibility.** Existing apps are unaffected. Older frontends ignore the new field. In
  AppTest, `size` is available through the element's `proto`. The agent API treats `size`
  as presentation-only and leaves it out of the element's description.

### Container defaults

Because `None` means "not set", a container can supply a default for the buttons inside it
without overriding an author's explicit choice. The `st.card` spec lists a compact density
(about 2rem, which is `"medium"`) for header buttons as a follow-up. That change would apply to
buttons whose `size` is `None` and leave explicit values, including `"large"`, alone. This
spec adds no container default. It only keeps the contract that makes one possible without a
breaking change.

### Accessibility floor

At the default 16px root font size, `"small"` is 24 CSS px tall, which meets WCAG 2.2
SC 2.5.8 (Target Size, Minimum) for height. For width, `"small"` primary and secondary
buttons have 0.5rem of horizontal padding on each side (the default is 0.75rem), so an
icon-only button is at least 32px wide (16px of padding plus the 1rem icon). The padding
tokens can be tuned, but not below what keeps primary and secondary buttons at or above
24 by 24px, which matches the `st.card` spec's "click targets stay at least 24 by 24 pixels".

Exceptions and limits:

- Tertiary buttons keep their zero padding, so an icon-only tertiary button can be narrower
  than 24px, as it already can today. The card compact-density follow-up owns the 24 by 24
  hit area for tertiary header actions.
- A smaller `theme.baseFontSize` puts `"small"` below 24px.
- `"small"` is the smallest size in the scale, and the scale will not go smaller.
- The docstring should recommend `"small"` for dense desktop toolbars,
  because touch targets should be larger.

### Scope across the button family

| Command                                                                      | `size`                     |
| ---------------------------------------------------------------------------- | -------------------------- |
| `st.button`, `st.download_button`, `st.form_submit_button`, `st.link_button` | Yes                        |
| `st.popover`, `st.menu_button`                                               | Yes, on the trigger button |
| `st.pills`, `st.segmented_control`                                           | Yes, `None` is `"medium"`  |
| `st.page_link`                                                               | Follow-up                  |

Toolbars and card headers mix buttons with popover and menu triggers, pills, and segmented
controls, so all eight share one parameter, one set of values, and one set of heights.

`st.pills` and `st.segmented_control` are 2rem tall by default, which is `"medium"`. They use
the same three values and heights as buttons, so `"large"` makes them as tall as a standard
button. Omitting `size` renders them as `"medium"`, unlike buttons, where it renders as
`"large"`. The contract is the same: an omitted `size` is distinct from an explicit one.
Unlike a button, an option has a fixed height and truncates a label that is too wide, so
`size` sets its height rather than a minimum height. Like `wrap`, `size` stays out of their
element ID, so changing it keeps the selection.

`st.page_link` is a navigation row with no border or background, with a 28px link inside a
32px row. The button heights don't map onto it, so it needs its own decision and follow-up.

### Why `size`, and why these names

**Parameter name.** `size` and `height` both describe the intent.

| Name     | Verdict         | Rationale                                                                                                                                                                                                             |
| -------- | --------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `size`   | **Recommended** | The parameter changes padding on both axes, not only height. Named presets are common in UI libraries. It leaves room to tune the preset without renaming. |
| `height` | Not recommended | Promises a fixed height and suggests integer pixels. |

$7 reserves `width` and `height` for element sizing, and those take a number, `"content"`, or `"stretch"` ($45). A `height` parameter would promise a fixed height, but wrapped labels make buttons taller, and it would invite integer values that this spec doesn't support.

**Value names.** `st.space(size=...)` uses `"xxsmall"` through `"xxlarge"` as a spacing scale
where `"small"` is 0.75rem, `"medium"` 2.5rem, and `"large"` 4.25rem. Gap parameters reuse the
names with a different scale (`"small"` 1rem, `"medium"` 2rem, `"large"` 4rem). On buttons,
`"medium"` is 2rem and `"large"` is 2.5rem.

Buttons already use `type` for emphasis (`"primary"`, `"secondary"`, `"tertiary"`), and
density is independent of emphasis, so it needs its own parameter ($46) rather than a new
`type` value.

This departs from $10 and $45 deliberately. `st.space`, `st.logo`, and buttons are very
different elements, so `size` means a different scale on each: a spacing length on `st.space`,
an icon size on `st.logo`, and a control preset on buttons, like `type`. Named size presets are
common in UI libraries, for example MUI's `small`, `medium`, and `large`. `size` is the only
name that fits, and the docstring lists the button heights explicitly so the values are never
read as spacing.

**Number of values.** The scale has three values, as confirmed with design, matching the three
the issue proposed (`compact`, `default`, `large`). Each value reuses a height that an existing
element already has, so a sized button lines up with the checkboxes, pills, or inputs beside it,
and the steps are evenly 8px apart. An intermediate 1.75rem step was considered and dropped
because no element has that height. A finer step can be added later without changing existing
values.

**No size above the default.** `"large"` is today's height and the largest step. Larger buttons
are not a use case for dashboards or dense layouts, and design chose not to add a step above
today's height.
A larger step such as `"xlarge"` could be added later without changing existing values.

## Alternatives considered

### Option A: Per-button `size` parameter — preferred

- Pros: Explicit, discoverable in the docstring, works per button, and fits mixed rows.
- Cons: A new parameter on every button command.

### Option B: Theme option for the default button height

- Pros: One setting for the whole app.
- Cons: Can't mix sizes in one app, such as a compact toolbar and regular form buttons,
  which is the main use case. It also changes every existing button for apps that set it.
  A theme option can be added later without conflicting with the parameter.

### Option C: Container-level `button_size` on `st.container`

- Pros: Size a whole toolbar at once.
- Cons: A button's size is no longer visible at its call site ($6), and it needs new rules
  for nested containers and non-button children.

### Option D: `height` with `"content"`, `"stretch"`, or an integer

- Pros: Reuses the size grammar ($45).
- Cons: Promises a fixed height that wrapping labels break, and an integer would invite
  heights below the accessibility floor. See [Why `size`](#why-size-and-why-these-names).

### Option E: Four values, adding `"xsmall"` at 1.5rem and `"small"` at 1.75rem

- Pros: One more compact step for dense dashboards.
- Cons: 1.75rem would be a new height that no other element uses, so it wouldn't line up
  with anything beside it, and the steps would no longer be evenly spaced.

## Out of scope (future work)

- `size` on `st.page_link` (a follow-up), and on `st.feedback`.
- A theme option for the default button height.
- Card header actions, which are sized in their own change.
- Merging the internal button padding presets with the public size. This is an internal
  refactor with no user-visible effect.
- A container default for `size`, such as the `st.card` compact density. See
  [Container defaults](#container-defaults).
- Integer or `"content"`/`"stretch"` values.
- Buttons taller than today's height.

## Checklist

| Item                       | ✅ or comment                                                                                         |
| -------------------------- | ----------------------------------------------------------------------------------------------------- |
| Works on SiS, Cloud, etc?  | ✅ Theme-based CSS only                                                                               |
| No breaking API changes    | ✅ New keyword-only parameter. The default renders as before                                          |
| No new dependencies        | ✅                                                                                                    |
| Metrics collected          | `gather_metrics` records keyword names, but string values only by length, so `size` values can't be told apart. Accepted: size usage isn't measured. Recording closed `Literal` values would be a separate, shared change |
| Any security/legal impact? | ✅ No. Closed set of validated values                                                                 |
| Any docs changes needed?   | ✅ Docstrings, API reference, and the `layouts.md` note in the bundled `developing-with-streamlit` skill |
