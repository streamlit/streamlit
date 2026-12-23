---
author: mayagbarnes
created: 2026-12-22
---

# Input widget `size` parameter

## Summary

Add the button `size` preset (`"small"`, `"medium"`, `"large"`) to input widgets, so text
inputs, selects, and date and time pickers can be compact in dense layouts such as filter
bars, dashboards, and sidebars. The values set the height of the control itself. The label
and font size stay the same. `"large"` is today's height, and omitting `size` renders exactly
as today. Delivery is phased (see [Scope and phases](#scope-and-phases)): text, number, and
select inputs first, then date and time inputs, then the multiselect, color picker, and
pagination, and finally the widgets on the taller scale (`st.text_area`, `st.chat_input`,
`st.file_uploader`, and `st.audio_input`).

## Problem

**GitHub issues:** [#18478](https://github.com/streamlit/streamlit/issues/18478) "Add `size`
parameter to input widgets", which asks for the button `size` on the single-line inputs so
they match compact buttons in toolbars and card headers, and
[#6867](https://github.com/streamlit/streamlit/issues/6867) "Compact layout and compact
widgets" (71 👍), the broader request. Related: [#9085](https://github.com/streamlit/streamlit/issues/9085)
(multiselect height), [#12644](https://github.com/streamlit/streamlit/issues/12644),
[#12268](https://github.com/streamlit/streamlit/issues/12268).

Every single-line Streamlit input is 2.5rem (40px) tall, and the file uploader and audio
input are 4.25rem (68px). Reporters call the selectbox, multiselect, and number input boxes too large and
the file uploader "huge". Filter bars above a chart, sidebar settings, and BI-style dashboards
end up taller than the content they control.

Buttons, popovers, menu buttons, pills, and segmented controls already have `size`
([button size spec](../2026-11-22-button-size/product-spec.md)). A compact toolbar can't put a
`size="small"` button next to a selectbox today, because the selectbox stays at 40px.

### Current workarounds

- Key-scoped CSS against a widget's inner elements. Every widget needs a `key`, the selectors
  depend on Streamlit's DOM and its Base Web components, which aren't public API, and the
  inner paddings, icons, and dropdown rows each need their own overrides ($53).
- `label_visibility="collapsed"` to save vertical space. That hides the label but doesn't
  change the control's height.

### Goals

- One supported, theme-aware way to make input widgets shorter.
- The same values and heights as buttons, so a mixed row lines up at every size.
- No change for existing apps.

### Non-goals

- Changing the label or the input's font size.
- A theme option or app-wide default size. That is a separate project and needs its own
  spec (see [Theme default (separate project)](#theme-default-separate-project)). This
  work only keeps `None` meaning "not set" so a later default can compose with `size`.
- `st.slider` and `st.select_slider`, which are a planned follow-up (see
  [Scope and phases](#scope-and-phases)).
- `st.checkbox`, `st.toggle`, `st.radio`, and `st.camera_input`, which are not planned.

## Proposal

### API

```python
# Phase 1
st.text_input(label, *, size: Literal["small", "medium", "large"] | None = None, ...)
st.number_input(label, *, size=..., ...)
st.selectbox(label, options, *, size=..., ...)

# Phase 2
st.date_input(label, *, size=..., ...)
st.time_input(label, *, size=..., ...)
st.datetime_input(label, *, size=..., ...)

# Phase 3
st.multiselect(label, options, *, size=..., ...)
st.color_picker(label, *, size=..., ...)
st.pagination(num_pages, *, size=..., ...)

# Phase 4
st.text_area(label, *, size=..., ...)
st.chat_input(placeholder, *, size=..., ...)
st.file_uploader(label, *, size=..., ...)
st.audio_input(label, *, size=..., ...)
```

`None` (default) means "not set" and renders as `"large"`, today's look. An explicit value,
including `"large"`, always wins ($3). The one exception is `st.pagination`, where an unset
`size` renders as `"medium"` because that is its height today. This is the same contract as on buttons, so a future
container default (as `st.card` does for buttons in `header_extras`) can apply to inputs
without overriding an author's choice.

#### Single-line inputs

Text, number, select, multiselect, date, time, datetime, and color picker inputs use the
button heights. The color picker applies them to its swatch (square).

| `size`     | Control height | Multiselect chip | Dropdown row | Calendar day cell |
| ---------- | -------------- | ---------------- | ------------ | ----------------- |
| `"small"`  | 1.5rem (24px)  | 18px             | 28px         | 20px              |
| `"medium"` | 2rem (32px)    | 24px             | 32px         | 22px              |
| `"large"`  | 2.5rem (40px)  | 28px (today)     | 40px (today) | 24px (today)      |

Inner padding, icons, and built-in buttons (clear, chevron, password toggle, number steppers,
calendar icon) shrink with the control. Dropdown menus and calendars that open from the widget
use the matching size, so a compact select doesn't open a full-size menu. Font size in those
popovers is unchanged. The color picker's popover is a separate decision; see
[Color picker popover](#color-picker-popover).

![Single-line inputs at small, medium, and large (left to right)](single-line-inputs.png)

A row of sized inputs lines up with buttons of the same size:

![Inputs and buttons at small, medium, and large](alignment-rows.png)

#### Color picker popover

The swatch uses the single-line heights. What the popover does is less obvious than for a
select or a calendar, so it needs an explicit choice.

**Why this is different.** A dropdown row and a calendar day cell are the same kind of
control as the field: discrete, same-height targets in a list or grid. Shrinking them keeps
the vocabulary consistent. The color picker popover is a pointing tool. ChromePicker is a
fixed **225px** wide panel today. Its saturation area is `55%` of that width tall
(~124px), and the hex / RGB inputs are 40px. Width drives both the canvas size (picking
precision) and how usable the text fields are. Scaling it like a menu is not an automatic
win.

**The palette is the real decision.** Height of the saturation field is not free: ChromePicker
sets it as a percentage of width (`paddingBottom`), so changing height without width
flattens the canvas. The prototype's C3 draft already does that (`40%` / `48%` / `55%`) —
at `"small"` the field is a short, wide strip instead of today's near-square. That loses
vertical picking precision and looks stubby, without reclaiming horizontal space. So the
coherent fork is:

1. **Leave the palette alone** (C1 / C2): keep 225px and today's `55%` aspect. Only the
   swatch (and optionally the hex inputs) follow `size`.
2. **Scale the whole tool** (C4): shrink width and height together so the aspect stays the
   same. Design picks the widths.

C3 sits between those and inherits both downsides. Prefer dropping it once design has
reacted to the draft.

| Option | Swatch | Popover width | Saturation | Hex / RGB inputs | Verdict |
| ------ | ------ | ------------- | ---------- | ---------------- | ------- |
| **C1: Swatch only** | Scales | 225px (today) | Today (`55%`) | Today (40px) | Simplest. Compact trigger, full tool. Matches "menus scale, tools don't". A small swatch opening a 225px panel is a real mismatch, but the panel stays usable. |
| **C2: Inputs only** | Scales | 225px | Today (`55%`) | Match control height (24 / 32 / 40) | Softens the mismatch without touching the canvas. Hex fields line up with the rest of the dense UI. Width stays 225 so three RGB fields still fit. |
| **C3: Height only** (current prototype draft) | Scales | 225px | Shorter (`40%` / `48%` / `55%`) | Match control height | Flattens the canvas; looks stubby; saves no width. Sketch for design review — not a proposed default. |
| **C4: Scale width and height** | Scales | e.g. 180 / 200 / 225 | Same aspect as today (scales with width) | Match control height | The coherent way to make the panel feel smaller. Costs picking precision and cramped RGB fields at `"small"`. Needs design to pick the widths. |
| **C5: Leave `size` off color picker** | — | — | — | — | Avoids the question. Breaks alignment in a filter row that includes a swatch. Not preferred. |

**Recommendation.** Prefer **C2** (or C1): keep **225px** and today's palette aspect. Only move
to **C4** if design wants the open panel to visibly match `"small"` / `"medium"` — and then
scale width with height, don't shorten the palette alone. Reject C3 as a product choice
once the draft has been seen.

**Prototype.** The prototype currently drafts C3 so design can open small / medium / large
swatches and see the stubby palette. Switching the draft to C2 (or C4) is a small change
once a preference is clear.

#### Pagination

`st.pagination` is a row of buttons, so it uses the button heights: 24px, 32px, and 40px. It
is 32px today, so an unset `size` renders as `"medium"`, as for `st.pills` and
`st.segmented_control` in the button spec, and `"large"` is taller than today. Page buttons
are as wide as they are tall, so even `"small"` buttons are 24×24px targets.

![Pagination at small, medium, and large, on its own and next to buttons of the same size](pagination.png)

#### Multi-part widgets

Widgets with more than one row of content, or a built-in drop zone, start taller. Their sizes
use a separate scale that ends at today's height:

| Widget                                     | `"small"` | `"medium"` | `"large"` (today) |
| ------------------------------------------ | --------- | ---------- | ----------------- |
| `st.text_area` minimum height (phase 4)    | 40px      | 48px       | 68px              |
| `st.chat_input` (phase 4)                  | 40px      | 48px       | 58px              |
| `st.file_uploader` drop zone (phase 4)     | 40px      | 48px       | 68px              |
| `st.audio_input` (phase 4)                 | 40px      | 48px       | 68px              |

`"small"` matches a large text input (40px), so a small chat input or file uploader lines up
with the regular inputs around it. Built-in buttons (chat send, file upload, record) and the
uploaded-file chips scale with the widget. File chips are 24, 32, and 40px tall, and at
`"small"` and `"medium"` the file name and size sit on one line.

![Text area, chat input, file uploader, and audio input at small, medium, and large](multi-part-widgets.png)

These heights are a draft and need design sign-off. Exact padding stays a theme token and can
change without an API change.

### Examples

```python
# A compact filter bar above a chart.
with st.container(horizontal=True, vertical_alignment="bottom"):
    region = st.selectbox("Region", ["North", "South"], size="small")
    start = st.date_input("From", size="small")
    query = st.text_input("Search", size="small", icon=":material/search:")
    st.button("Apply", type="primary", size="small")

# Compact settings in the sidebar.
with st.sidebar:
    st.number_input("Rows", value=100, size="medium")
    st.multiselect("Columns", ["a", "b", "c"], size="medium")

# A short note field that keeps its three lines.
st.text_area("Notes", size="small")
```

### Behavior

- **Height and padding only.** `size` sets the control's height, inner padding, and the size
  of icons and built-in buttons inside it. The label, help tooltip, and the font size of the
  value, placeholder, and options don't change, so text stays legible at every size.
- **Minimum height where content grows.** Multiselects that wrap their chips, text areas, and
  chat inputs grow with their content, as today. `size` sets their starting and minimum
  height, and the chip and row heights.
- **Text area height.** With the default `height`, a text area keeps showing three lines at
  every size, so smaller sizes are shorter only by the smaller padding. An explicit `height`
  (a number, `"content"`, or `"stretch"`) is still the element height, and `size` only
  changes the padding and the minimum height inside it. Python computes the default pixel
  height today, which departs from $37 (the frontend resolves layout). It is kept because
  the existing default is already a Python-computed pixel value, and moves to the frontend
  if a theme default is added (see
  [Theme default (separate project)](#theme-default-separate-project)).
- **In-field hints.** The "Press Enter to apply" hint and the character counter in
  `st.text_input`, and the similar hints in `st.number_input` and `st.time_input`, stay inside
  the field at every size. In the prototype the hint is 19px tall inside the 24px field at
  `"small"`. It shares the field with the text, as today, so a long value can still run under
  it. #18478 raises hiding or moving them at `"small"` as an open question, and the prototype
  answers it by keeping them.
- **Width.** `size` never changes `width`. A sized input fills or fixes its width as it does
  today.
- **State and identity.** `size` is a presentation parameter and isn't part of the element
  ID, so changing it never resets a widget's value, keyed or not ($40). This matches
  `st.pills` and `st.segmented_control`. Unkeyed widgets that differ only in `size` have the
  same ID, so they collide as identical widgets do today and need a `key`.
- **Built-in buttons.** This spec supersedes the button size spec's non-goal for the built-in
  buttons of the file uploader, audio input, and chat input. They follow the widget's `size`.
  Omitting `size` keeps their current look.
- **Reruns.** No interaction behavior changes.
- **Placement.** `size` works the same in forms, fragments, dialogs, the sidebar, columns,
  and horizontal containers. In a mixed row, use `vertical_alignment="bottom"` (or
  `"center"` with collapsed labels) on the horizontal container.
- **Failures.** An unsupported value, including a non-string, raises `StreamlitValueError`
  that lists the valid values, before the element is registered. Widgets without `size`
  reject the keyword with the usual `TypeError`.
- **Accessibility.** Elements, accessible names, keyboard behavior, and focus rings are
  unchanged. See [Accessibility and target size](#accessibility-and-target-size) for target size.
- **Data exposure and cost.** One optional enum field per widget proto. It is unset when
  `size` is `None`, and an explicit `"large"` is sent as its own non-zero value. `"large"`
  and unset add no CSS, except on `st.pagination`, where unset and `"medium"` match today.
- **Compatibility.** Existing apps are unaffected, and the default reproduces today's
  rendering ($42). Older frontends ignore the field. AppTest
  exposes `size` on the widget's `proto`. The agent API treats `size` as presentation-only
  and leaves it out of the element description.

### Accessibility and target size

`"small"` is for dense desktop layouts. It isn't engineered to meet accessibility guidelines
such as WCAG 2.2 SC 2.5.8 (Target Size, Minimum, 24×24 CSS px). Apps that need to meet them
should use `"medium"` or `"large"`, and shouldn't use `"small"` for touch layouts. The
docstrings say so. The tradeoff is the point of the preset: it trades target size for
density.

This is a deliberate, limited departure from $49. Everything in $49 that isn't target size
holds at every size: keyboard operation, focus, accessible names, and contrast. Only the
target size of `"small"` is below the guideline, an author opts into it explicitly, and the
default stays compliant.

What stays the same at every size: the elements, accessible names, keyboard behavior, and
focus rings. The label and font size don't shrink.

#### Target-size audit (prototype)

Measured on the prototype at the default 16px root font size. "Hit" is the clickable area
from an `elementFromPoint` scan after scrolling the control into view. "Visible" is the
button's own box. At `"small"` and `"medium"`, `getMinHitAreaStyles` adds a 24×24 `::after`
hit area that the control's 1px borders can clip to 22px tall.

| Target | small hit (vis) | medium hit (vis) | large hit (vis) |
| ------ | --------------- | ---------------- | --------------- |
| Password toggle | 24×22 (20×12) | 27×24 (26×14) | 32×19 (32×16) |
| Number steppers | 24×22 (24×22) | 28×30 (28×30) | 32×38 (32×38) |
| Selectbox open | 24×22 (22×22) | 26×30 (26×30) | 32×38 (32×38) |
| Multiselect open | 24×24 (22×16) | 26×24 (26×18) | 32×22 (32×22) |
| Multiselect "clear all" | 20×24 (18×18) | 23×24 (22×22) | 24×24 (24×24) |
| Date / datetime icon | 24×22 (20×12) | 24×24 (22×14) | 24×16 (24×16) |
| Chat upload / mic | 24×24 (16×16) | 24×24 (20×20) | 20×20 (20×20) |
| Chat send | 24×24 (24×24) | 28×28 (28×28) | 32×32 (32×32) |
| Audio record | 20×20 (20×20) | 20×20 (20×20) | 20×20 (20×20) |
| Pagination page / arrow | 24×24 (24×24) | 32×32 (32×32) | 40×40 (40×40) |
| Multiselect chip remove | 15×7 (15×7) | 15×7 (15×7) | 15×7 (15×7) |

Calendar day cells use the size tokens: 20px at `"small"`, 22px at `"medium"`, and 24px at
`"large"` (`cellSize`). Typing the date in the field is the alternative control.

Findings for this PR:

- **`"small"` is intentionally below the guideline** for several built-in targets (22px
  height inside a 24px control, and "clear all" at about 20×24). That matches the docstring
  stance above. No further hit-area work is planned for `"small"` in this project.
- **`"medium"` meets or exceeds 24×24** for the targets the hit-area helper covers. The
  exceptions are the same pre-existing ones as at `"large"`.
- **Pre-existing undersized targets at `"large"`** (and unchanged by this work): multiselect
  chip remove (15×7), chat upload/mic and audio record (20×20), and the date icon's visible
  height (16px; no hit-area helper at `"large"`). Tracked as a separate accessibility issue,
  not blocked by this spec.
- **Pagination** meets 24×24 at every size, including `"small"`.
- A smaller `theme.baseFontSize` scales every size down, as it does for buttons.

### Scope and phases

| Phase       | Widgets                                                                                                      | Why this group                                                                 |
| ----------- | ------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------ |
| 1           | `st.text_input`, `st.number_input`, `st.selectbox` | The core of #18478. They share one control box, and this phase builds the shared sizing tokens and the 24×24 clickable-area helper for built-in icon buttons. |
| 2           | `st.date_input`, `st.time_input`, `st.datetime_input` | Also named in #18478. Adds the calendar popover, quick-select, and time segments, which need their own tokens and review. |
| 3           | `st.multiselect`, `st.color_picker`, `st.pagination` | Reuse the single-line and button heights. The multiselect is the hard one: its chips wrap and grow the field (see [Behavior](#behavior)). #18478 treats it as a possible follow-up. |
| 4           | `st.text_area`, `st.chat_input`, `st.file_uploader`, `st.audio_input` | The taller scale: padding-based text area height, the chat input, file chips, the waveform, and built-in buttons. |
| Follow-up   | `st.slider`, `st.select_slider`                                                                              | Needs a design decision first (see [Out of scope](#out-of-scope-future-work)). |
| Button spec follow-up | `st.page_link`, `st.feedback` | Already deferred in the [button size spec](../2026-11-22-button-size/product-spec.md), which owns them. |
| Not planned | `st.checkbox`, `st.toggle`, `st.radio`, `st.camera_input` | Checkbox, toggle, and radio are already 24px tall. Camera input is a video preview sized by the camera, not a control. |
| Not planned | `st.data_editor`, `st.dataframe`, and custom components | Cell and row sizing follows the grid and column configuration, and custom components own their rendering. |

This spec covers the widgets outside the button spec's family. Together with that spec,
every widget is either covered, planned, or listed above with the reason it isn't. Phases 1
and 2 together are the single-line inputs requested in #18478 and can ship in one release.
Every phase ships the same values and behavior contract, so a widget added later doesn't
change the ones before it. Until a widget's phase lands, it rejects `size` with the usual
`TypeError`.

### Theme default (separate project)

A theme or app-wide default size is **out of scope for this work**. It is a separate project
and needs its own product and tech specs. This section only records why, what that project
would decide, and what this work leaves ready for it.

`None` means "not set" ($3), so a later default can compose without changing `size`:
explicit `size`, then container default, then theme default, then `"large"`. A theme default
belongs in `config.toml` ($38): it varies by deployment and changes only the default
presentation, never what a line of code means.

Two ideas are easy to conflate and should be decided in that separate project:

- **`theme.widgetSize`**: the default `size` of widgets. It answers "how tall are controls
  when the author doesn't say?" and nothing else. It uses the same three values as `size`.
- **`theme.density`** (or a numeric scale): how tightly the app is laid out. It would adjust
  spacing, such as the padding inside containers, the gaps between widgets, and vertical
  padding, and could also set the widget size default.

Candidate shapes for that later project (not decisions for this PR):

| Option | Shape | Pros | Cons |
| ------ | ----- | ---- | ---- |
| **T1: `widgetSize` only** | `theme.widgetSize` sets the default `size` for inputs and buttons. Spacing is unchanged. | Small and predictable, and it uses the same names as `size`. | A dense app still has loose gaps and padding between its compact widgets. |
| **T2: `density` only** | One setting scales spacing and sets widget heights. | One knob for a dense app. | Authors can't change heights without changing spacing. Heights need a rule for how a preset maps to a size. |
| **T3: Both, independent** | `widgetSize` sets default heights, and `density` (or `spacingScale`) sets spacing. | Each does one job, and combinations are explicit. | Two settings to learn, and an app can combine them in odd ways, such as small widgets with roomy gaps. |
| **T4: Both, with `density` as a preset** | `density = "compact"` sets spacing and implies `widgetSize = "small"` or `"medium"`. An explicit `widgetSize` overrides the implied value. | Simple for most apps, and still lets authors adjust. | More rules for precedence, and "compact" has to be defined for every widget. |
| **T5: None** | Authors set `size` per widget, or later per container. | Smallest surface ($4). | Dense apps repeat `size` on every widget. |

Constraints that project would also need to settle:

- **Overlap with [#16485](https://github.com/streamlit/streamlit/pull/16485).** That
  prototype's `theme.spacingScale` already scales rem spacing tokens and `minElementHeight`,
  which is the `"large"` height. The `"small"` and `"medium"` heights come from other tokens
  that it leaves unchanged. At `spacingScale = 0.75`, `"large"` would be 30px while
  `"medium"` stays 32px. Either the presets scale with the theme, or the scale excludes
  inputs, or `size` replaces the scale for controls.
- **Which widgets follow `widgetSize`.** Buttons, pills, and segmented controls have their own
  defaults (pills and segmented control default to `"medium"`), so the rule for them has to
  be explicit.
- **The multi-part scale.** A theme `widgetSize` of `"small"` would apply to the chat input,
  file uploader, and audio input at their own heights (40px, not 24px).
- **Text area default height.** It is computed in Python from `size`, which can't see the
  theme. A theme default requires moving that default to the frontend (see the tech spec).

None of those options changes what `size` means in this spec.

### Why `size`, and why these values

Inputs use the same parameter and values as buttons ($5). A filter bar is a mix of inputs and
buttons, and authors should be able to set one size on every element in the row and have it
line up. `height` is already the element-sizing parameter on `st.text_area` and
`st.chat_input` ($7), so the preset needs a different name. Like the button spec, this
departs from the size grammar in $45 on purpose: `size` here is a control preset, not a
pixel count, `"stretch"`, or `"content"`. The button spec explains why `size` is the name.

The single-line scale reuses the button heights exactly. The multi-part scale keeps the same
names with its own heights, because a 24px file uploader or text area isn't usable. The
docstring lists each widget's heights so the values aren't read as the single-line scale.

## Alternatives considered

### Option A: Per-widget `size` parameter — preferred

- Pros: Matches buttons, works per widget, and fits mixed rows.
- Cons: A new parameter on twelve commands.

### Option B: Theme option or app-wide default

- Pros: One setting for a whole dense app.
- Cons: Can't mix sizes in one app, and changes every widget for apps that set it. As the
  only mechanism it forces dense apps to take the whole app or nothing. It can be layered on
  top of `size` later, as a separate project. See
  [Theme default (separate project)](#theme-default-separate-project).

### Option C: Container-level default on `st.container`

- Pros: Size a whole filter bar at once.
- Cons: The size isn't visible at the call site ($6), and it needs rules for nested
  containers. `None` leaves room to add it later.

### Option D: Reuse `height`

- Pros: No new name.
- Cons: `height` already means the element height on `st.text_area` and `st.chat_input`, and
  it would invite arbitrary pixel values.

## Out of scope (future work)

- `st.slider` and `st.select_slider` (planned follow-up). Their height comes from the thumb and the value label
  above it, not from a control box, so a smaller size saves little space. Revisit with design.
- A theme option or app-wide default size (separate project; see
  [Theme default (separate project)](#theme-default-separate-project)).
- Container defaults beyond what `st.card` defines for buttons.
- Fixing the pre-existing undersized targets at `"large"`.
- Sizes larger than today's height.

## Open questions

- **Design sign-off** on the heights in both scales, including the chip, dropdown row, and
  calendar cell sizes, and on scaling dropdowns and calendars with the field.
- **Color picker popover** (C1–C4): keep 225px width or scale it; whether hex inputs and the
  saturation area follow `size`. See [Color picker popover](#color-picker-popover).
- ~~**Accessibility review**~~ Done as a target-size audit in
  [Accessibility and target size](#accessibility-and-target-size). Formal a11y sign-off can
  still happen later; nothing in the audit changes the `"small"` docstring stance.
- **Sliders:** how the thumb value label should scale (follow-up, needs design).
- **Enum name:** whether to rename `ButtonLikeSize` now that inputs use it. This doesn't
  change the API or the wire format.

Decided for this PR:

- **`st.pagination`.** This spec owns `size` on `st.pagination`. The button size spec does
  not cover it. Unset renders as `"medium"` (today's height).
- **Theme default.** Out of scope. Separate project and spec; see
  [Theme default (separate project)](#theme-default-separate-project).
- **Target-size audit.** Completed on the prototype. `"small"` stays a dense-layout
  opt-in below WCAG target size; `"medium"` and pagination meet 24×24 for the covered
  targets. Pre-existing undersized targets at `"large"` stay a separate issue.

## Checklist

| Item                       | ✅ or comment                                                                                              |
| -------------------------- | ---------------------------------------------------------------------------------------------------------- |
| Works on SiS, Cloud, etc?  | ✅ Theme-based CSS only                                                                                    |
| No breaking API changes    | ✅ New keyword-only parameter. The default renders as before                                               |
| No new dependencies        | ✅                                                                                                         |
| Metrics collected          | `gather_metrics` records keyword names, not `size` values, as on buttons                                   |
| Any security/legal impact? | ✅ No. Closed set of validated values                                                                      |
| Any docs changes needed?   | ✅ Docstrings, API reference, and the layout guidance in the bundled `developing-with-streamlit` skill      |
