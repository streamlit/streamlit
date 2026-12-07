---
author: jrieke
created: 2025-11-22
---

# Quick-select presets for `st.date_input`

## Summary

Add a keyword-only `quick_select_options` parameter to `st.date_input` so app
developers can hide the quick-select control or replace its built-in date-range presets
with app-specific single dates or date ranges. `None` preserves current behavior, so the
API is additive and existing apps do not change.

Custom presets are the app author's dates and are used exactly as given. A preset that
cannot be chosen on a given run, because an endpoint is outside `min_value` / `max_value`
or unavailable under `enabled_dates` / `disabled_dates`, stays in the list but is shown
disabled. It never raises, so an app with presets that move with the calendar does not
crash on certain days.

Both customization and an equivalent single-date control are feasible without a new
frontend dependency: the date picker uses Streamlit-owned React Aria components, and the
range picker already implements quick select as a composed React Aria listbox.

## Problem

Range-mode `st.date_input` can show a quick-select control below the calendar:

![The current React Aria quick-select control below the range calendar](./quick-select.png)

The built-in presets all end on or near today (for example, "Past Week" and "Past
Month"). They are useful for analytics dashboards, but app developers cannot hide or
replace them when their domain uses different periods:

- Future-looking apps need choices such as "Next week" or "Next quarter."
- Reporting apps commonly use a maximum of yesterday, a previous business day, or the
  latest complete data partition rather than today.
- Fiscal periods, release windows, billing cycles, and experiment windows do not map to
  the built-in durations.
- Single-date inputs can benefit from shortcuts such as "Yesterday," "Next Monday," or
  a domain-specific milestone, but currently have no quick-select control.

Setting `min_value` can make the built-in range control disappear in some cases, but it
does not express the intended presets and cannot help when the valid date window is broad.
Building separate buttons requires developers to duplicate widget state, callbacks, form
behavior, and layout outside the calendar.

### User requests

- [#12331](https://github.com/streamlit/streamlit/issues/12331) requests control over
  quick-select visibility and custom ranges. Follow-up comments specifically request a
  previous-day endpoint and custom relative reporting periods.
- Single-date inputs have no quick-select control at all, even though the React Aria
  rewrite removed the range-only limitation that BaseWeb imposed.

## Proposal

### API

Add `quick_select_options` after the existing keyword-only parameters in every
`st.date_input` overload. The simplified type is:

```python
from collections.abc import Mapping
from datetime import date, datetime
from typing import Literal, TypeAlias

DatePresetValue: TypeAlias = date | datetime | str | Literal["today"]
DateRangePresetValue: TypeAlias = (
    tuple[DatePresetValue, DatePresetValue] | list[DatePresetValue]
)
QuickSelectPresetValue: TypeAlias = DatePresetValue | DateRangePresetValue


def date_input(
    # Existing parameters...
    *,
    quick_select_options: (
        Mapping[str, QuickSelectPresetValue] | Literal[False] | None
    ) = None,
) -> date | tuple[date, ...] | None: ...
```

Widget mode is the same rule `st.date_input` already uses for `value`: a scalar,
`"today"`, an omitted `value`, or `None` creates a single-date input; a list or
tuple — including an empty or one-element one — creates a range input. The
overloads narrow the mapping value to that mode:

- A single-date input accepts `Mapping[str, DatePresetValue]`.
- A range input accepts `Mapping[str, DateRangePresetValue]`, with exactly two values
  required for every entry. `str` is a scalar here, not a sequence, matching the
  existing `date_input` range overload.

`DatePresetValue` has the same scalar conversion semantics as `value`: a
`datetime.date`, a `datetime.datetime` (time ignored), an ISO date/datetime string, or
`"today"`. `None` is not a valid preset value.

### Configuration modes

| `quick_select_options` | Single-date input | Date-range input |
|---|---|---|
| `None` (default) | Keep current behavior: do not show quick select. | Keep the automatic visibility and built-in presets exactly. |
| `False` | Hide quick select. | Hide quick select, regardless of the automatic visibility rule. |
| Non-empty mapping | Show the supplied labels and scalar dates. | Show the supplied labels and two-date ranges. |

A custom mapping replaces the built-in presets and always shows the control, regardless
of the automatic visibility rule. The mapping's iteration order determines display order.
`True` is intentionally invalid: `False` is a one-way opt-out sentinel, not a generic
show/hide boolean.

With `None`, the frontend keeps generating the built-in list ("Past Week," "Past Month,"
"Past 3 Months," "Past 6 Months," "Past Year," and "Past 2 Years") and applies its
existing min/max handling, the range-only visibility rule, and the availability snapping
that the [selectable dates spec](../2025-11-22-date-input-selectable-dates/product-spec.md#range-behavior)
defines. This proposal does not turn those defaults into a public compatibility
contract; Streamlit may improve them independently.

### Examples

#### Hide quick select

```python
from datetime import date, timedelta

import streamlit as st

today = date.today()

release_window = st.date_input(
    "Future release window",
    value=(today, today + timedelta(days=30)),
    min_value=today,
    quick_select_options=False,
)
```

#### Custom reporting ranges ending yesterday

```python
from datetime import date, timedelta

import streamlit as st

today = date.today()
yesterday = today - timedelta(days=1)

reporting_period = st.date_input(
    "Reporting period",
    value=(yesterday - timedelta(days=29), yesterday),
    max_value=yesterday,
    key="reporting_period",
    quick_select_options={
        "Previous day": (yesterday, yesterday),
        "Last 7 complete days": (yesterday - timedelta(days=6), yesterday),
        "Last 30 complete days": (yesterday - timedelta(days=29), yesterday),
    },
)
```

The app script computes these dates whenever it reruns, so the presets advance naturally
without adding a separate relative-date string language.

#### Custom single-date presets

```python
from datetime import date, timedelta

import streamlit as st

today = date.today()
days_until_next_monday = (7 - today.weekday()) % 7 or 7

as_of_date = st.date_input(
    "As-of date",
    value=today,
    key="as_of_date",
    quick_select_options={
        "Yesterday": today - timedelta(days=1),
        "Today": today,
        "Next Monday": today + timedelta(days=days_until_next_monday),
    },
)
```

#### Business-day presets with disabled weekends

Streamlit does not move a preset to a selectable date. An app that disables weekends
computes presets that land on business days, using the same days it passes to
`disabled_dates`:

```python
from datetime import date, timedelta

import streamlit as st

WEEKEND = ["saturday", "sunday"]


def previous_business_day(d: date) -> date:
    d -= timedelta(days=1)
    while d.weekday() >= 5:  # Saturday or Sunday, as in WEEKEND
        d -= timedelta(days=1)
    return d


last_day = previous_business_day(date.today())
week_start = last_day - timedelta(days=last_day.weekday())

reporting_period = st.date_input(
    "Reporting period",
    value=(week_start, last_day),
    disabled_dates=WEEKEND,
    key="reporting_period",
    quick_select_options={
        "Last business day": (last_day, last_day),
        "Week to date": (week_start, last_day),
    },
)
```

With a plain "Previous day" preset instead (yesterday, which is a Sunday on Mondays), the
app would still work: the preset is shown disabled on Sundays and Mondays and enabled on
other days.

### Interaction with available dates and bounds

Custom presets are author data, so Streamlit does not adjust them. Whether a preset can
be chosen is decided in the browser on each run, from the same `min_value`, `max_value`,
and availability configuration the calendar uses:

- **Endpoints must be selectable.** A single-date preset is enabled when its date is within
  `min_value` / `max_value` and available. A range preset is enabled when both endpoints
  are. This matches the [selectable dates spec](../2025-11-22-date-input-selectable-dates/product-spec.md#range-behavior),
  where availability applies to range endpoints, not every day in between.
- **Interior days may be unavailable.** A range that crosses a disabled weekend is
  enabled when its endpoints are selectable, as with a range `value`.
- **A preset that is not selectable is shown disabled.** It keeps its label and position, so
  the list does not change from day to day, and it cannot be chosen with the pointer or
  the keyboard. It uses the same disabled treatment as the out-of-range months in the
  calendar header picker. This includes a range whose start is after its end only after
  resolving `"today"`. If every preset is disabled, the row stays visible with all items
  disabled.
- **Nothing is snapped, dropped, reordered, or clamped.** A disabled preset never becomes
  a different date, so a label always describes the dates it selects.
- **No exception depends on the calendar day.** An unavailable endpoint, a date outside
  `min_value` / `max_value`, two presets that collide on some days, and a range that
  becomes inverted only after resolving `"today"` are not errors. Raising would make
  an app that works on Wednesday crash for viewers on Monday, which `$23` (fail fast,
  fail helpfully) says to avoid for outcomes that depend on the environment.
- **`None` and `False` are unchanged.** `None` keeps the built-in snapping and hiding rules.
  `False` hides the row.

The difference from the built-in list is deliberate. Streamlit owns the built-in presets
and adapts them so they always select something; app authors own custom presets and
decide what they mean.

Presets that move with the calendar and are combined with `disabled_dates` are the main
case where an author would want Streamlit to choose the nearest available day. That needs
relative presets, which are future work (see [Out of scope](#out-of-scope-future-work)).
Until then, authors compute business-day presets as in the example above.

### Validation and errors

Validate the shape of custom options in Python before registering the widget. Every
condition in this section fails the same way on every run, so the author sees it the
first time the line executes. Errors name the parameter and the offending label, and
presets are never silently dropped, reordered, or clamped.

| Invalid input | Behavior |
|---|---|
| `True` or another unsupported top-level value | Raise and list `None`, `False`, or a mapping as the valid forms. |
| Empty mapping | Raise. `False` is the explicit hide sentinel; `{}` is treated as a likely authoring mistake rather than silently hiding the control. |
| Non-string or empty/whitespace-only label | Raise. Labels are rendered as plain text in the initial release. |
| Single-date mode with a sequence value | Raise; each preset must resolve to one scalar date. A `str` such as `"today"` is a scalar, not a sequence of characters. |
| Range mode with a scalar or a sequence whose length is not two | Raise; each preset must contain exactly one start and one end date. A `str` is a scalar here too. |
| Unsupported or unparseable date value, including `None` | Raise using the same date-conversion guidance as `value`. |
| Start date after end date when neither endpoint is the `"today"` literal | Raise; do not normalize a fixed author-provided preset. This is stricter than `value`, which currently accepts an inverted range. |

Validate preset shape against the mode implied by `value`. If Session State later
switches a keyed widget into the other mode (for example a `"today"` default whose key
already holds a range), do not raise and do not render the presets for that run.

Unavailable or out-of-bounds endpoints, duplicate normalized presets, and a range that
becomes inverted only after resolving `"today"` are not errors; see
[Interaction with available dates and bounds](#interaction-with-available-dates-and-bounds).
Those presets stay in the list and are shown disabled. When either endpoint was the
`"today"` literal and the resolved start is after the end, show the preset disabled
rather than raising, so a rolling window that crosses a fixed deadline does not crash
viewers after that day. An app that passes `date.today()` as a concrete `date` cannot be
distinguished from a fixed date, so that form still hits the inverted-range raise once
today passes the other endpoint; pass `"today"` when the endpoint should roll.

Disabled state uses the resolved `min_value` and `max_value`, including Streamlit's
computed defaults when either argument is omitted. If those bounds or the availability
configuration change on a later rerun, the state is recomputed.

### Selection behavior

- Selecting a preset behaves the same as selecting dates in the calendar, including
  serialization, `on_change` (with `on_change="ignore"`, the value updates without a
  rerun), Session State, query-parameter binding, fragments, and one rerun per committed
  interaction.
- Inside a form, selection is buffered and submitted with the form just like a calendar
  selection; it does not cause an early rerun.
- Single-date preset selection closes the calendar like selecting a day. Range preset
  selection retains the current range quick-select behavior, including keeping the
  calendar open.
- A disabled preset cannot be chosen. The commit path still validates every committed
  value, so quick select cannot bypass bounds or availability.
- If the current value exactly matches a preset, the trigger shows its label (the first
  one, if several match). Otherwise, it shows the existing placeholder.
- On an input with an empty default (`value=None`, or `value=()` for a range) and without
  `required=True`, selecting the active preset again clears the value, matching the
  current range control. Otherwise the preset stays selected (`required=True` makes the
  frontend treat the widget as non-clearable, so the listbox keeps
  `disallowEmptySelection`).
- The current value does not have to match a preset. On a keyed widget, replacing or
  removing options on a later rerun does not change the widget value. Without a key,
  changing options changes widget identity and resets the value, matching how
  `options` behaves for `st.selectbox`.

Custom mappings can update dynamically. Apps whose preset dates move with the calendar
(for example `date.today()` ranges) should pass an explicit `key`, or the first rerun
after midnight remounts the widget and resets its value.

### Design and accessibility

Use the current quick-select row, trigger, and scrollable React Aria listbox for both
single and range calendars. Custom labels replace only the listbox data; focus handling,
keyboard selection, Escape behavior, selected-state announcement, sidebar positioning,
and theming remain unchanged. Single-date mode adds the same row below its calendar only
when a custom mapping is supplied. The range control keeps the visible label
`Date range` and the accessible name `Quick select a date range`. The single-date control
uses `Date` and `Quick select a date` so the chrome is not range-worded. Design should
confirm the visible `Date` label, since it sits next to the field's own label.

Disabled presets use React Aria's disabled item state, so keyboard navigation skips them
and assistive technology receives them as disabled. Labels render as plain text in the
initial release. This departs from `$24` (Markdown everywhere): the label is also the
trigger text and part of the accessible name, so Markdown rendering is future work.

Long option lists scroll within the existing dropdown height. The listbox popover stays on
the shared floating-overlay host, so it keeps working inside dialogs. The feature does not
add a second calendar, native `<select>`, or app-authored HTML.

## Technical feasibility

The feature is feasible with the current architecture and has no identified platform or
state-management blocker:

- [`RangeDateInput.tsx`](../../frontend/lib/src/components/widgets/DateInput/RangeDateInput.tsx)
  already composes a controlled, single-selection React Aria listbox below the range
  calendar and sends selected `CalendarDate` values through `onChange`.
- [`dateInputUtils.ts`](../../frontend/lib/src/components/widgets/DateInput/dateInputUtils.ts)
  already parses ISO values, compares dates, creates the default presets with
  `@internationalized/date`, applies the current automatic visibility rule, and provides
  the shared bounds and availability checks (`validateDate`, `createIsDateUnavailable`).
  The listbox item already supports `isDisabled`, as the calendar header picker uses it for
  out-of-range months.
- [`SingleDateInput.tsx`](../../frontend/lib/src/components/widgets/DateInput/SingleDateInput.tsx)
  exposes the equivalent scalar `onChange(CalendarDate | null)` path. Extracting the
  existing preset row/listbox into a shared component is sufficient to support single-date
  mappings; no React Aria limitation requires range-only behavior. The shared row must
  keep the `null` path so clearable single-date inputs can clear by reselecting the
  active preset through the existing handler.
- React Aria's [DatePicker](https://react-aria.adobe.com/DatePicker) and
  [DateRangePicker](https://react-aria.adobe.com/DateRangePicker) are controlled by date
  values and change handlers, while its [ListBox](https://react-aria.adobe.com/ListBox)
  supports controlled single selection, disabled items, and dynamic collections. These are
  the primitives already used by Streamlit's implementation.
- Prior art: MUI X date pickers disable a shortcut automatically when its value fails
  validation, including `shouldDisableDate`, and keep it in the list
  ([MUI X shortcuts](https://mui.com/x/react-date-pickers/shortcuts/)).

The implementation can remain limited to the date-input backend, widget protocol, and
frontend components:

1. Parse and validate the mapping's shape in `time_widgets.py`. Resolve dates for the
   proto payload to ordered ISO strings, but hash keyless widget identity the same way
   `value` does: keep `"today"` symbolic via `parse_date_deterministic_for_id` so a
   keyless widget with `{"Today": "today"}` does not remount after midnight. Python does
   not evaluate bounds or availability for presets; the browser does. Do not reuse
   `_convert_datelike_to_date` unchanged, because it hardcodes `"value"` as the
   parameter name; preset parsing needs its own error path naming `quick_select_options`
   and the label. Classify a value as a sequence only when
   `isinstance(v, Sequence) and not isinstance(v, str)`, matching `_parse_date_value`.
   Use `StreamlitInvalidParameterTypeError` for unsupported types and unparseable dates,
   and `StreamlitValueError` (with `detail` naming the label) for the other shape errors.
   A bare `StreamlitAPIException` is needed only if neither fits, and then with a stable
   kebab-case `error_id`.
2. Add an explicit `DEFAULT` / `HIDDEN` / `CUSTOM` mode and repeated
   `(label, values)` entries to `DateInput.proto`. Make `DEFAULT` the zero value of the
   enum (as `AvailabilityMode.NONE = 0` is today) so an unset field means current
   behavior for older backends and omitted messages. An explicit mode avoids relying on
   protobuf repeated-field emptiness to distinguish `None`, `False`, and an invalid empty
   mapping.
3. Keep generating built-in presets in the frontend for `DEFAULT`; deserialize custom
   ISO values to `CalendarDate` for `CUSTOM` and mark each item disabled with the shared
   bounds and availability checks (including ranges inverted only after resolving
   `"today"`); render no row for `HIDDEN`.
4. Extract the existing quick-select UI into a shared component used by range mode and,
   for custom mappings, single-date mode. Both parents continue to own commit/close
   behavior through their existing handlers. When the row moves into `SingleDateInput`,
   add the quick-select popover class to that file's `POPOVER_EXCLUDE_SELECTORS` (as
   `RangeDateInput` already does for `.stDateInputQuickSelectPopover`) so opening the
   listbox does not dismiss the single-date calendar.
5. Describe the new parameter for the agent API and AppTest:
   - Agent API: omit `quick_select_options` from the first-release agent description
     (`_OMITTED["date_input"]` in `agent_spec_coverage_test.py`). Presets are author
     shortcuts over values a client can already send; reporting the label→dates mapping
     would help an agent act on author-provided meaning (for example "pick the last
     business day") without recomputing dates, and can land once the value path is
     covered.
   - AppTest: `DateInput` exposes a read-only `quick_select_options` property (`None`,
     `False`, or a label-to-ISO-dates mapping). `set_value()` remains how a test chooses
     a value.

Coverage should include:

- Backend parsing, proto, identity, and error-type tests, including the shape errors above,
  an inverted range that resolves only after `"today"`, and that no preset condition tied
  to the calendar day raises.
- Overload type tests.
- The agent API coverage test with the `_OMITTED["date_input"]` entry, and an AppTest check
  that `DateInput.quick_select_options` reflects the configured mode.
- Frontend tests for each mode, and for disabled state from bounds and from availability
  (an unavailable start, an unavailable end, an unavailable interior day that stays enabled,
  and a preset outside `min_value` / `max_value`), plus duplicate normalized values (the
  trigger shows the first label in mapping order), built-in snapping for `None`, keyboard
  navigation past disabled items, and clearing with `required`.
- E2E tests for one custom range, one custom single date, a disabled preset with
  `disabled_dates`, hiding the default control, callbacks, `on_change="ignore"`, and forms.

The existing range quick-select unit and E2E tests provide the baseline.

## Alternatives considered

### Option 1: Custom presets in single and range modes ✅ Preferred

- Pros: Uses the same parameter and UI for one concept; addresses both reviewed use
  cases; takes advantage of the Streamlit-owned React Aria implementation; avoids a
  future API expansion for single dates.
- Cons: Requires extracting a shared frontend control and adding single-date tests.

### Option 2: Keep customization range-only

- Pros: Smallest implementation delta because the current quick-select UI is in
  `RangeDateInput`.
- Cons: Preserves a BaseWeb-era product limitation after the technical limitation is
  gone; silently ignoring the parameter in single mode is error-prone; adding single
  dates later would revisit the same API and UI.

### Option 3: Add only a `show_quick_select: bool` toggle

- Pros: Solves the narrow visibility request with a simple type.
- Cons: Does not solve fiscal, future, or previous-day ranges; developers still need
  external buttons and state coordination; a second options parameter would likely be
  needed later.

`quick_select_options` with `None` / `False` / mapping is preferred because it extends the
existing control in one additive parameter and makes the common modes explicit.

### Handling presets that are not selectable today

Rolling presets (computed from `date.today()`) combined with `disabled_dates` or bounds
change validity from day to day. The options considered:

- **Show the preset disabled ✅ Preferred.** The list is stable, nothing crashes, and
  Python needs no availability logic. A viewer sees that an option exists but cannot be
  chosen today. The cost is that an author who never tests on a weekend may not notice a
  preset that is disabled on Mondays.
- **Raise an error.** Loud, but an app that works most days crashes for viewers on others,
  such as a "Previous day" preset on Sundays and Mondays when weekends are disabled.
  `$23` says not to raise for outcomes that depend on the environment.
- **Drop the preset and log a warning.** The app keeps working, but the option appears and
  disappears by day, and the viewer sees nothing to explain it.
- **Snap or drop like the built-in presets.** Streamlit cannot know the intended direction
  for a single date (a "Previous day" preset wants the earlier day, a "Next Monday" preset
  the later one), and a snapped range such as "Last 7 complete days" would cover fewer
  days than its label says.
- **Resolve relative presets against availability** ("previous available day," "last 7
  available days"). This is the best experience for rolling dates, but it needs a relative
  date language with rules for units, anchoring, and time zones. It is future work.

## Out of scope (future work)

- Relative presets that Streamlit resolves against `enabled_dates` / `disabled_dates` and
  the min/max window, such as "previous available day" or "last 7 available days," and
  more generally relative-date strings such as `"-1d"`, `"3mo"`, or `"ytd"`, and
  accepting `timedelta` directly as a preset value. Today Python date arithmetic covers
  the cases without defining new parsing, month-end, timezone, or anchoring semantics,
  and a preset that is not selectable is shown disabled. Rolling dates combined with
  disabled dates is the main reason to revisit this.
- Callable presets evaluated in the browser or on selection. Callables cannot cross the
  protobuf boundary and would introduce server round trips before a value is known.
- Author-controlled per-option disabling, grouped options, descriptions, icons, and
  Markdown labels. Disabling presets that are not selectable is in scope and is automatic.
- App customization of the labels or arithmetic of Streamlit's built-in `None` presets;
  pass a mapping to replace the list instead.
- Quick-select presets for `st.datetime_input` or other date/time widgets.

## Checklist

| Item | ✅ or comment |
|---|---|
| Works on SiS, Cloud, etc? | ✅ Uses the existing bundled frontend and widget protocol on every platform. |
| No breaking API changes | ✅ `None` preserves current rendering and interaction behavior. |
| No new dependencies | ✅ Reuses React Aria, `@internationalized/date`, and the existing dropdown components. |
| Metrics collected | Track `quick_select_options` as default/hidden/custom and single/range through existing `st.date_input` metrics. Do not record labels or dates. |
| Any security/legal impact? | No new impact. Labels are rendered as text and dates use existing validation/serialization. |
| Any docs changes needed? | Document the parameter modes, validation, single/range examples, the disabled state for presets that are not selectable, the business-day example, and the current automatic behavior of `None`. |
| Any other risks? | Main risks are overlay/focus regressions, mode-specific validation, and presets that are disabled on some days without the author noticing; cover the first two with existing React unit and Playwright patterns, and the third with the docs example. |
