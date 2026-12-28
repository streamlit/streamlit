---
author: mayagbarnes
created: 2026-12-22
---

# Input widget `size` parameter

## Summary

This spec covers how the `size` preset from the [product spec](product-spec.md) is
implemented for input widgets. Each widget proto gets the existing `ButtonLikeSize` enum, the
backend reuses the button validation, and the frontend resolves the size once per widget into
a set of theme-derived tokens that every styled part of the widget reads. A shared helper
gives built-in icon buttons a 24×24 clickable area at the smaller sizes.

## Problem

Input heights come from several places that don't share a source today:

- Single-line controls get 40px from `theme.sizes.minElementHeight` in each widget's
  Emotion styled components (several are built on `react-aria-components`).
- Dropdown rows, multiselect chips, and calendar cells have their own theme sizes, and the
  selectbox list virtualization needs the row height in pixels.
- The file uploader and audio input use `largestElementHeight` (68px). The chat input sizes
  its padding and buttons from `chatInputPrimaryButtonSize`. The audio waveform reads
  `largestElementHeight` in JavaScript to size its canvas.
- `st.text_area`'s default height is a fixed pixel value computed in Python (122px, or 94px
  with a collapsed label), based on the large padding.

A size preset has to change all of these consistently, including parts rendered in portals
(dropdown menus, calendars) and nested components (file chips, chat upload buttons) that
don't receive the widget's proto.

A working prototype is on the `feature/input-size` branch, and the heights, screenshots, and
target measurements in the product spec come from it. The prototype also contains a slider
experiment, which is not part of this spec (see the product spec's follow-up).

## Proposal

### Protobuf

Add the existing enum to each widget proto as the next free field:

```protobuf
import "streamlit/proto/ButtonLikeSize.proto";

message TextInput {
  // ...
  // Public `size` preset (control height, padding, and icon sizes).
  // UNSPECIFIED means `size` was not set and renders as large.
  streamlit.ButtonLikeSize size = 21;
}
```

Phase 1 (v1): `TextInput`, `NumberInput`, `Selectbox`. Phase 2: `DateInput`, `TimeInput`,
`DateTimeInput`. Phase 3: `MultiSelect`, `ColorPicker`, `Pagination`. Design-blocked
follow-ups: `TextArea`, `ChatInput`, `FileUploader`, `AudioInput`, and sliders.

`0` (`BUTTON_LIKE_SIZE_UNSPECIFIED`) stays reserved for "not set", so an explicit `"large"`
is distinguishable on the wire, as the button spec requires. Older frontends ignore the
field. The enum's name is button-specific, and a rename is a separate refactor that doesn't
change the wire format.

### Backend

- Each command takes `size: ButtonLikeSize | None = None` as a keyword-only parameter in
  every overload, next to `width` where the command has one.
- The implementation calls `get_button_like_size_proto(size)` from
  `streamlit.elements.lib.layout_utils` before computing the element ID, so an invalid value
  raises `StreamlitValueError` before registration. The result is set on the proto.
- `size` is **not** passed to `compute_and_register_element_id`, so changing it keeps the
  widget's value.
- `st.text_area` with the default `height` subtracts the smaller vertical padding (8px at
  `"small"`, 4px at `"medium"`) from its default, so the text area still shows three lines.
  An explicit `height` is used as-is. This is Python computing a pixel value, which the
  product spec calls out as a departure from $37.
- Docstrings follow the button `size` docstring and list each widget's heights.
- The agent API's element description leaves `size` out, as for buttons.
- AppTest: `size` is reachable through the element's `proto`. No new accessor.

### Frontend

**Tokens.** A new `components/shared/InputSize/inputSize.ts` module exports
`getInputSizeTokens(size, theme): InputSizeTokens`. It returns every size-dependent
dimension, all derived from existing theme tokens (`sizes`, `spacing`, `iconSizes`,
`lineHeights`) and never hard-coded:

- Single-line control: height, paddings, icon and chevron sizes, stepper and clear-button
  widths, dropdown row height and highlight.
- `calendar`: day-cell size and the calendar popover's spacing.
- `multiPart`: minimum height and padding for the text area, chat input, file uploader, and
  audio input, and the chat button and icon sizes.
- `fileChip`: chip padding, icon box, icon size, and whether the name and size share a line.

Values only one widget uses, such as the multiselect chip height, live in that widget's
folder and read the resolved size from `useInputSize`. `shared/InputSize` holds only what
several widgets share.

`"large"` returns today's values, so unset and `"large"` render identically and unchanged.
Values that JavaScript APIs need as numbers, such as the dropdown row height for list
virtualization and the waveform height, are precomputed in pixels with `convertRemToPx`,
passing `theme.fontSizes.baseFontSize` explicitly instead of reading the document's computed
font size.
`calc()` expressions can't be converted, so those tokens are computed from their parts.

**Pagination.** `st.pagination` doesn't use the input tokens. Its page buttons are plain
styled buttons, so it resolves its own height, padding, and arrow icon size in
`Pagination/paginationSize.ts` with the existing `mapProtoButtonSize(size, "medium")`, which
renders an unset size as `"medium"`. Calling it directly, instead of `useButtonControlSize`,
keeps an unset pagination at 32px inside a container that defaults buttons to `"small"`
(such as `st.card` `header_extras`), which preserves today's rendering. Page buttons set
`minWidth` equal to the height and apply horizontal `padding` inside the border-box, with no
fixed width. Single-digit buttons stay square, and multi-digit labels can grow wider. The
responsive page count budgets `max(height, label width + horizontal padding)` plus gaps per
page, and the next arrow stays visible.

**Color picker popover.** Product choice is **C2** (the popover keeps today's canvas and width and scales only its padding and inputs): the swatch uses the single-line
`height` token; the ChromePicker panel stays **225px** wide with today's saturation
aspect; body padding is `md` / `lg` / `xl` by size; the color value inputs (HEX, RGB, and
HSL) use the same `height` token via `StyledChromePicker`. `StyledColorPicker`'s `minWidth`
and `StyledColorPreview`'s `height` also use the `height` token, so a 40px floor doesn't
remain at `"small"` and `"medium"` with a collapsed label and `width="content"`. Do not
override saturation `paddingBottom` by size.

**Hooks and context.**

- `useInputSize(element.size)` maps the proto enum through the existing
  `mapProtoButtonSize` (unset becomes `"large"`) and memoizes the tokens on the resolved
  size and theme.
- Follow-up: `InputSizeContext` and `useInputSizeContext()` carry the tokens to nested
  components that don't receive the proto: uploaded-file chips and the chat input's upload
  button. Outside a
  provider the context returns `"large"`, so these components are unchanged elsewhere.
- Styled components take the tokens through a transient `$size` prop. Portaled content
  (dropdown menus, calendars) gets the tokens from the widget that opens it, so it scales
  with the control.

**Built-in buttons.**

- File uploader and chat buttons that use `BaseButton` get the existing `controlSize` prop.
- `getMinHitAreaStyles(theme, size)` adds a transparent, centered `::after` box with a
  24×24px minimum to icon buttons inside a control at `"small"` and `"medium"`. It returns
  nothing at `"large"`, so today's rendering is unchanged. The box is clipped by the
  control's borders, which is why a 24px control's inner buttons are 22px tall. This is
  best-effort, not a compliance guarantee (see the product spec's
  [accessibility section](product-spec.md#accessibility-and-target-size)).

**Audio waveform.** `useWaveformController` takes an optional
`waveformContainerHeightPx` instead of always reading `largestElementHeight`.

Element-specific styling stays in each widget's own folder. The only shared additions are
the tokens module and the hit-area helper.

### Testing

- **Python unit tests:** each widget sets `size` on the proto, leaves it unset for `None`,
  rejects invalid values, and doesn't change the element ID when `size` changes.
  `st.text_area`'s default height per size and with a collapsed label.
- **Type tests:** `assert_type` coverage of `size` in `lib/tests/streamlit/typing/` for each
  command.
- **Frontend unit tests:** `inputSize.test.ts` checks that `"large"` matches the current
  theme values and that the pixel tokens match their CSS. Widget tests check that unset
  renders like `"large"`, except `st.pagination`, where unset must match `"medium"` and
  `"large"` must be taller. A pagination test uses multi-digit page labels in a narrow
  container and checks that the next arrow isn't clipped.
- **Hit areas:** a frontend test checks that `getMinHitAreaStyles` adds the pseudo-element
  at `"small"` and `"medium"` and nothing at `"large"`. Each phase's E2E test asserts a
  minimum, 24×24 at `"medium"` for the built-in buttons this work resizes, rather than the
  prototype's exact measurements. It excludes the pre-existing undersized targets listed in
  the product spec's audit.
- **Selectbox and reruns:** an E2E test selects a far-down option in a long selectbox at
  `"small"` with a non-default root font size, to cover virtualized rows. Another checks
  that a rerun that changes only `size` keeps focus and an uncommitted draft.
- **E2E:** one snapshot per phase that shows each widget at the three sizes in a row with a
  button of the same size, plus an open dropdown and calendar at `"small"`. Existing
  snapshots shouldn't change, which confirms the default is unchanged.

### Rollout

At least one PR per phase, each with its own E2E snapshot (see [Testing](#testing)).
Design signs off on each implementation PR, not on the spec PR. The product heights are a
working draft from the prototype.

1. **Phase 1 (v1):** text input, number input, and selectbox, with the shared tokens
   module, `useInputSize`, and `getMinHitAreaStyles`. Settles dropdown-row scaling with the
   field. Smallest ship for the #18478 filter-row story. Design reviews heights and
   dropdowns on this PR.
2. **Phase 2:** date, time, and datetime inputs, with the `calendar` tokens, quick-select,
   and time segments. Completes #18478. Design reviews the calendar and segments on this
   PR.
3. **Phase 3:** multiselect (chip sizing and wrapping), color picker (C2: swatch, body
   padding, and color value input heights), and pagination (`mapProtoButtonSize(..., "medium")`). Color picker and
   pagination can land as thin PRs; multiselect can be its own PR in the same phase. Design
   reviews chips on the multiselect PR.
4. **Follow-up:** text area, chat input, file uploader, and audio input (`multiPart` /
   `fileChip` tokens, `InputSizeContext`, Python text area height adjustment, waveform), and
   sliders, when scheduled. Design approval on those PRs. Not in phases 1–3.

Each phase adds only the token groups it uses (`calendar` in phase 2), which keeps unused
exports out of `knip`. The `multiPart` and `fileChip` groups and `InputSizeContext` wait for
the multi-part follow-up.

### Related work

- [#16485](https://github.com/streamlit/streamlit/pull/16485) (theme spacing scale) scales
  `minElementHeight`, which the `"large"` tokens read, but not the tokens behind `"small"`
  and `"medium"`. The two don't compose cleanly yet. A separate theme-default project would
  need a rule for whether presets scale with the theme (see the product spec's
  [Theme default (separate project)](product-spec.md#theme-default-separate-project)).
- A theme-level default size is out of scope here. If that project lands later, it would
  resolve in `useInputSize`: unset proto, then theme value, then `"large"`. `st.text_area`'s
  default height is computed in Python from `size`, which can't see the theme, so a theme
  default requires moving that default to the frontend (for example, a minimum of three
  lines of padding-aware height in CSS). The Python adjustment is only correct while `size`
  is the sole input.
- This spec owns `size` on `st.pagination`. Its unset default is `"medium"`, implemented with
  `mapProtoButtonSize(size, "medium")` in `Pagination/paginationSize.ts`.
- Open specs [#17007](https://github.com/streamlit/streamlit/pull/17007) (text input
  autocomplete) and [#16575](https://github.com/streamlit/streamlit/pull/16575) (Markdown in
  select options) touch the same components. Whichever lands second should size its new
  dropdown rows from `dropdownItemHeight` in the tokens.

## Alternatives considered

### Size-dependent CSS variables on the widget root

Set CSS custom properties such as `--st-input-height` on the widget's root and read them in
every style.

- Pros: No prop plumbing, and portals could read variables set on the body.
- Cons: The dropdown list virtualization and the waveform canvas need numbers in JavaScript.
  Portals render outside the widget, so the variables would need to be set globally or
  copied. Streamlit styles read theme objects, not CSS variables.

### Per-widget size logic

Let each widget map its own `size` to heights.

- Pros: No shared module.
- Cons: Every widget would repeat the same scale, and keeping mixed rows aligned would
  depend on every widget choosing the same values.

### A new enum for input sizes

Add an `InputSize` proto enum instead of reusing `ButtonLikeSize`.

- Pros: The name matches.
- Cons: The values and their meaning are the same as on buttons, and a shared enum keeps the
  two scales from drifting apart. The rename can be done for both later.
