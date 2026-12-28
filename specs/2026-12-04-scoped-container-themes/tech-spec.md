---
author: lukasmasuch, mayagbarnes
created: 2026-12-04
---

# Scoped container themes

## Summary

Implement `st.container(theme=...)` as a partial theme layer over the theme already in
effect. The backend validates a `ThemeConfig` mapping and serializes it into the container's
block message. The frontend wraps that block's React subtree in a nested Emotion theme
provider built from the override, so descendants, portals, charts, and custom components
read the scoped theme through the same context they use for the page theme.

This covers the container only. See the [product spec](./product-spec.md) for behavior and
the decisions this design assumes. A page-level runtime override is out of scope and needs
its own spec.

## Problem

`RootStyleProvider` gives the app one Emotion theme, derived from `NewSession.custom_theme`
and the user's selection. The sidebar nests its own provider (`ThemedSidebar`). Ordinary
blocks carry no theme data, so a backend block cannot describe a partial theme for its
descendants.

## Feasibility findings

### Existing primitives

- `ThemeProvider` (`frontend/lib/src/components/core/ThemeProvider.tsx`) is Emotion-only: it
  takes `theme` and `children`. `ThemedSidebar` shows that a full derived theme can be
  confined to a subtree this way.
- `createTheme` and `createEmotionTheme` complete a partial `CustomThemeConfig` from a base
  theme and recompute derived colors, radii, and chart palettes.
- `handleSectionInheritance` merges shared, light, and dark inputs and skips unset values
  through `omitUnsetThemeValues` and `skipUnsetThemeValues` in `theme/utils.ts`. Scoped
  resolution reuses those merge rules against a dynamic base.
- Plotly, Vega-Lite, PyDeck, ECharts, DataFrame, and Components v1 and v2 read the Emotion
  theme from context, so they update below a scoped provider.
- React context crosses portals, so popovers and menus keep the creating scope even though
  their DOM mounts under a body-level host.
- Nothing below the app shell reads `ThemeContext`'s `activeTheme` (checked in `lib`), so
  components see the scope through the Emotion theme only.

### Known boundaries

- `baseFontSize` is applied by root `Global` styles to `html`, and font sources live in the
  document head, so neither can be scoped.
- `st.toast` copies content into a global queue rendered outside the originating block.
- `@st.dialog` writes to a root-level dialog block, so a scoped theme does not reach it.
- Some components style a shared DOM node from the theme of the last component to mount, such
  as the Vega-Lite tooltip (see
  [Frontend: page-wide styles that read the theme](#frontend-page-wide-styles-that-read-the-theme)).
- A scoped `backgroundColor` does not paint a surface by itself. The themed container must
  use its effective `bgColor` and `bodyText` on its flex block.

### Behavior of `createEmotionTheme` that shapes the design

`createEmotionTheme` starts from a base theme and derives border, code, and dataframe-header
fills from the new surfaces whenever the new `backgroundColor`, `secondaryBackgroundColor`,
or `primaryColor` differs from the base palette (`shouldDeriveUnsetChrome`). In that case an
unset `codeTextColor` also becomes the green text color — a compatibility leftover from the
opaque default-theme update, not a rule that primary controls code color. `createTheme` also
picks the light or dark set of status colors and link from the new `backgroundColor`'s
brightness, so a `config.toml` theme with a dark background already gets the dark set. Its
text and secondary background still come from the `base` it was given, which is light by
default, so such a theme must also set `base` or `text_color`.

A scope follows the border and fill chrome rules, and deliberately differs in the ways below
(product decision 5):

- `createEmotionTheme` sets `secondary` (the progress-bar color) to the primary for every
  custom theme, while a scope changes it only when it sets `primary_color`.
- A scope inherits from its parent, not from a preset, so it re-derives a border the parent
  had configured when the scope changes a surface or the primary color.
- Unset inline code text follows the scope's `code_text_color`, else the resolved `bodyText`
  when the scope sets `text_color` or flips, else keeps the parent's `codeTextColor`. It does
  not snap to `greenTextColor`.
- On a light and dark flip a scope takes text and secondary background from the matching
  theme, so it needs no `base`. `primary` stays.

## Proposal

### Theme layers

```text
Page theme: preset → config.toml → user selection or host theme   (already resolved)
        ↓
Nearest ancestor st.container(theme=...)
        ↓
Nested st.container(theme=...)
```

Each layer is partial. Unspecified tokens come from the layer above. A layer's `light` or
`dark` section is chosen by its mode: the wrapper's explicit `base`, otherwise the appearance
of the layer above, which is light when its resolved `bgColor` is light. This is the rule
`App.getThemeColorScheme()` and `createSidebarTheme` already use.

An explicit `base` also changes where unspecified tokens come from: it starts from the page's
theme for that mode (a configured or host-pushed theme of matching appearance, falling back
to the preset),
not from the enclosing scope. The implementation must not inherit unspecified tokens from the
parent scope on this path.

### Protobuf

Define a wrapper next to `CustomThemeConfig` in `NewSession.proto`:

```protobuf
message ThemeOverride {
  // Presence distinguishes an inherited mode from an explicit LIGHT value.
  optional CustomThemeConfig.BaseTheme base = 1;
  // Flat values are shared; values.light and values.dark override them per mode.
  CustomThemeConfig values = 2;
}
```

The wrapper exists only because `CustomThemeConfig.base` is a non-optional proto3 enum whose
unset value is indistinguishable from `LIGHT`. The serializer never sets `values.base`, and
the frontend ignores it. `skipUnsetThemeValues` does not skip enum `0`, so the merge in
`resolveThemeOverride` would treat a stray `LIGHT` as explicit. Mode comes only from the
wrapper's `base`.

Presence of the visual tokens falls into three groups:

- Proto3 `optional` scalars (`show_widget_border`, `link_underline`, `base_radius`,
  `border_color`, and the other later-added tokens): presence distinguishes an explicit
  `false` or empty value from an omitted field.
- Plain proto3 strings (`primary_color`, `secondary_background_color`, `background_color`,
  `text_color`): no presence. An unset field decodes as `""`, which `skipUnsetThemeValues`
  already treats as unset. The serializer rejects empty color strings.
- Repeated palettes: an empty list is skipped, and a non-empty list replaces the parent's
  atomically.

Do not add `optional` to the four core color fields. An empty string already means unset, and
the change would turn their generated TypeScript type into `string | null` for every theme
consumer, including the host-to-guest `postMessage` path.

Add the override on `Block`, so follow-up commands (`st.card`, and likely others) can emit the
same field without a proto migration:

```protobuf
message Block {
  // Existing fields...
  // Partial theme for this block and its descendants. Absent or empty means no override.
  // `st.container` always sets it (empty when unset) so adding or removing a theme keeps
  // the provider tree stable. Only commands that take `theme=` set it.
  ThemeOverride theme = 22;
}
```

`Block.proto` ends with `// Next ID: 22` on `develop`, so 22 is the next free ID. Confirm it at
implementation time and do not reuse a retired number. Only `st.container` sets the field in v1;
`BlockNodeRenderer` wraps any block that carries it. `Block.proto` imports `NewSession.proto`
for the wrapper; the spike confirmed that import has no cycle when the field lived on
`FlexContainer`, and the same import applies here.

Moving `CustomThemeConfig` into a shared `Theme.proto` would keep the wire format but change
its generated import path for Python and JavaScript consumers, so keep it where it is.

Regenerate protobufs with `make protobuf`.

### Backend

Add the `ThemeConfig` and `ThemeVariantConfig` `TypedDict`s and a serializer in a private
module next to `container` (`elements/layouts.py` or a sibling), because `elements/lib/` holds
helpers that several elements share. Move it there when the page-theme command needs it.
Export the types from `streamlit.typing`. Python's `ThemeConfig` is the author-facing partial
mapping. It is unrelated to the frontend `ThemeConfig` type in `frontend/lib/src/theme/types.ts`,
which is a fully resolved theme. The serializer must:

1. Require a mapping, and reject unknown or camelCase keys with a `snake_case` suggestion.
2. Map `base` `"light"` and `"dark"` to the wrapper's optional enum, leave it unset when it
   is omitted, reject any other value, and never populate `values.base`.
3. Populate shared fields in `values`, and the optional `values.light` and `values.dark`
   messages with the same field schema.
4. Reject `base`, `light`, or `dark` inside a variant mapping.
5. Validate colors against the v1 grammar (product decisions 1 and 2). `is_hex_color_like`
   checks only length and alphanumerics (`#GGG` passes), and `is_css_color_like` is a prefix
   check (`rgb(foo` passes) whose docstring says not to use it for user input. Add a validator
   in that module: hex digits must be base-16 in 3, 4, 6, or 8 digits; `rgb`/`rgba`/`hsl`/
   `hsla` must match the comma-separated form below, which is what the frontend's color
   parser (`color2k`, patched) reads in its comma branch:
   - `rgb`/`rgba`: three non-negative integer channels, with an optional alpha as an unsigned
     decimal number.
   - `hsl`/`hsla`: an unsigned decimal hue with no unit, `%` saturation and lightness, and an
     optional alpha as an unsigned decimal number.

   Check ranges too: `rgb` channels 0 to 255, `hsl` saturation and lightness 0 to 100, alpha 0
   to 1, any hue (it wraps). `color2k` throws on an out-of-range saturation or lightness, so a
   value Python accepted would otherwise be dropped in the browser with only a warning. Reject decimal or percentage `rgb` channels, a `%` alpha, signed
   values, `deg` and other angle units, and the space-separated syntax, which the patched parser
   accepts but v1 leaves out ($4). Reject `oklch`, `lab`, `hwb`, `color`, CSS keywords,
   `transparent`, `currentColor`, `color-mix()`, `var()`, and anything else with
   `StreamlitValueError` naming the accepted formats ($23). Do not loosen
   the shared helpers, which other commands rely on. The frontend still re-checks as defense
   in depth (see [Frontend: color validation](#frontend-color-validation)).
6. Validate radius literals and units, and chart palette lengths, before enqueueing. Reject a
   bare string for a `chart_*` palette, which a runtime check must catch even though the type
   (`list[str] | tuple[str, ...]`) excludes it.
7. Reject excluded fields rather than ignoring them.

Errors use the shared types: `StreamlitValueError` for unknown keys, invalid literals, and
invalid colors, and `StreamlitInvalidParameterTypeError` when `theme` is not a mapping, a
color is not a string, `show_widget_border` or `link_underline` is not a bool, `light` or
`dark` is not a mapping, or a palette is a bare string or not a sequence.
Colors use `StreamlitValueError`, not `StreamlitInvalidColorError`, whose fixed message lists
tuples and hex only.

`st.container` always writes `block_proto.theme`: the serialized override, or
an empty message for `None` and `{}` (see
[Open technical decisions](#open-technical-decisions)). The theme must not take part in the
block ID or descendant widget IDs.

Also needed for the public-API checklist:

- The agent description for `container` omits `theme` as presentation, with a reason in the
  coverage test's `_OMITTED` table.
- AppTest builds themed containers, and the generic container `Block` exposes the override
  as `theme`: the `snake_case` `ThemeConfig` mapping the author passed (rebuilt from the proto),
  and `None` for both `theme=None` and `theme={}`, so tests see the author's value and not the
  always-emitted empty message. It has no `border` attribute to mirror (see
  [Open technical decisions](#open-technical-decisions)).
- Typing tests under `lib/tests/streamlit/typing` cover the signature and the `streamlit.typing`
  exports.
- The `st.container` docstring documents `theme`, including that `None` and `{}` are the same
  and that dialogs and toasts are not scoped.

### Frontend: scoped provider

Add `ScopedThemeProvider` to `frontend/lib`. It wraps Emotion's `ThemeProvider`. Its inputs are
the nearest Emotion theme from `useEmotionTheme` (the page theme at the top, the sidebar's
theme inside the sidebar, and the enclosing scope's theme inside a nested scope) and the
themes available to the page, which the explicit-`base` path and the light and dark flip need.
Those are `availableThemes` and the active theme, which is not in `availableThemes` when a
host pushed it. No resolution context is needed.

```tsx
function ScopedThemeProvider({ override, children }): ReactElement {
  const parent = useEmotionTheme()
  const { availableThemes, activeTheme } = useContext(ThemeContext)
  // Protobuf objects change identity on every rerun, so key the memo on the override's
  // JSON ("" when empty).
  const overrideKey = serializeThemeOverride(override)
  const pageThemes = useMemo(
    () =>
      isPresetTheme(activeTheme)
        ? availableThemes
        : [...availableThemes.filter(t => t.name !== activeTheme.name), activeTheme],
    [availableThemes, activeTheme]
  )

  const emotion = useMemo(
    () =>
      overrideKey === ""
        ? parent
        : resolveThemeOverride(JSON.parse(overrideKey), parent, pageThemes),
    [overrideKey, parent, pageThemes]
  )

  return <ThemeProvider theme={emotion}>{children}</ThemeProvider>
}
```

The provider reads the mode from the resolved `bgColor` of the enclosing layer, so it always
matches what the user sees. A mode carried from the page instead picks the wrong section
when a scope changes the surface's appearance without `base`, and for a configured sidebar
that differs from the page (spike, [Mode rule](#mode-rule)).

`resolveThemeOverride` copies the parent's Emotion theme and changes only what the scope
sets. It never mutates the parent. In order:

1. Determine the mode: the wrapper's `base` when it is `"light"` or `"dark"`, otherwise the
   appearance of the parent's resolved `bgColor`.
2. Merge flat `values` with `values.light` or `values.dark` for the mode, then resolve
   translucent surfaces.
   - Merge: pick the supported tokens that are set in the shared values, then overlay the
     selected variant's. Ignore `values.base` and keep explicitly set `false` values, so unset
     scalars do not erase shared values.
   - Surfaces: composite a `background_color` with alpha over the parent's resolved `bgColor`,
     the surface the scope sits on. Composite a `secondary_background_color` with alpha over
     the scope's own background: that result, or the `bgColor` of the theme step 3 chooses
     when the scope sets no background. An explicit `base` (step 3) does not change the
     background's backdrop, so a nested scope with `base` still composites its background
     over its enclosing scope and not over the page theme.
   - The opaque results replace the values: the painted background looks the same, and the
     flip test, derived colors, and `color-scheme` read what the user sees (product decision
     10). Other colors keep their alpha.
3. Choose the theme to patch: the parent when `base` is absent; otherwise the page's theme
   for that mode, with no parent tokens. That is the first theme with the mode's appearance and
   text readable on it (3:1 contrast) among the Custom Theme Light or Dark and the single
   custom theme. If none has it, use the preset (`getMergedLightTheme` or `getMergedDarkTheme`,
   so a host-injected palette applies) with the single theme's radii, widget border, and link
   underline, but none of its colors. A color chosen for one mode can be unreadable in the
   other. Keep the parent's `fonts`, `genericFonts`, `fontSizes`, `fontWeights`, and
   `lineHeights`, because font faces load page-wide. A
   host-pushed theme is the active theme but not in `availableThemes`, so
   `ScopedThemeProvider` passes both, and the active theme replaces a config theme of the same
   name. Inside
   the sidebar, check each theme through `createSidebarTheme` before its main theme, so a
   `[theme.sidebar]` with the requested appearance applies even when its main area has the
   other one. A dark configured sidebar on a light page cannot serve `base="light"`, so the
   main theme is used. Keep
   `parent.inSidebar` either way.
4. Flip. If the scope's `bgColor` (from `background_color`, composited in step 2) has the
   opposite appearance of the theme being patched, find the matching light or dark variant (as
   in step 3, through `createSidebarTheme` in the sidebar, with the same preset fallback). For
   what the scope does not set:
   - `bodyText` and `secondaryBg` come from the variant and join the palette sources in step 5,
     so muted text and fills follow.
   - The semantic accent colors (the colored text, fill, and base tokens) are copied from the
     variant, and so is the link when it still follows the blue text color.
   - Chart palettes follow through step 5, only while they are still at their derived
     defaults, so a configured palette is kept.
   - `primary` stays.

   A `config.toml` theme with no `base` gets light-preset text and fills even on a dark
   background, so there the author must set `base`; a scope has no such requirement.
5. Palette sources. For the sources the scope sets, plus the variant's `bodyText` and
   `secondaryBg` from step 4 (`primary`, `bgColor`, `secondaryBg`, `bodyText`), compute
   `createEmotionColors` for the patched theme's colors with and without the change. Take the
   new value for each color that differs between the two results *and* whose value on the
   theme being patched equals the result computed without the scope's change, meaning that color
   is still a derived default. That finds the colors that depend on a source (muted text,
   fills, chart palettes) without a hand-written dependency list, and keeps colors the parent
   customized, such as a configured link or chart palette. The test cannot tell a derived
   default from a configured value that happens to equal it (a page that sets `link_color` to
   the stock link color); such a value is replaced on a flip like a default. The "without" side
   is cached per parent. `secondary` follows `primary` only when the scope sets it.
6. Chrome (product decision 5). When the scope's `background_color`,
   `secondary_background_color`, or `primary_color` differs from the patched theme's, derive
   `borderColor`, `borderColorLight`, `dataframeBorderColor`, `codeBackgroundColor`, and
   `dataframeHeaderBackgroundColor` from the new colors (`fadedText10`, `fadedText05`,
   `bgMix`) — the same formulas `createEmotionTheme` uses for custom-theme border and fill
   chrome. Do **not** set `codeTextColor` to `greenTextColor`; that snap is the compatibility
   leftover called out in decision 5.
7. Explicit tokens, which win over derived ones: `border_color` (and its light variant and an
   unset dataframe border), `dataframe_*`, `code_background_color`, `code_text_color`,
   `link_color`, chart palettes, `link_underline`, and the radii through the shared
   `applyRadiiOverrides`. `show_widget_border` is the on or off state of the theme chosen in
   step 3 (the parent, or the page's theme for the mode when `base` is set) unless the scope
   sets it: `widgetBorderColor` follows the resolved `borderColor` when on, and is cleared
   when off. `codeTextColor` follows the scope's `code_text_color`; else, when the scope sets
   `text_color` or flips (step 4), the resolved `bodyText` from step 5, because
   `createEmotionColors` copies `codeTextColor` unchanged and a flipped surface would otherwise
   keep the other mode's dark or light code text; else it stays as on the theme being patched.

An empty override skips all of this and passes the parent theme through, so the pass-through
wrapper stays cheap (see spike item 4).

Selecting the variant before applying color overrides prevents a mode-dependent color from
flipping the variant selection back and forth.

Ignore excluded `CustomThemeConfig` fields on the wire (`font_faces`, `font_sources`,
typography, `sidebar`, and other out-of-scope tokens), as defense in depth. The app author is
trusted and the server validates strictly, but the frontend also re-validates colors, so a
malformed or forwarded message cannot reopen the font and resource-loading path.

#### Frontend: color validation

Python already rejects anything outside the v1 grammar. The frontend still re-checks each
color with `isColor` (browser CSS parser) and a `color2k` parse, drops failures, and logs a
warning, so a malformed or forwarded message cannot paint a value that would throw inside
components (`transparentize`, `getLuminance`, and so on). That is defense in depth for the
narrow set (hex and numeric `rgb`/`rgba`/`hsl`/`hsla`), which `color2k` handles.

When the grammar is later widened toward `config.toml` (`oklch()`, `lab()`, …), keep the same
gate: never paint a color `color2k` cannot parse. `config.toml` can still surface
`Failed to parse color` for those edge forms; a scope must not take the page down for a value
that reached the browser.

#### Changes to the existing theme code

- Extract the radii block of `createEmotionTheme` into an exported `applyRadiiOverrides`, and
  export `validateChartColors`, `colorsMatchAsHex`, `omitUnsetThemeValues`, and
  `skipUnsetThemeValues`. Behavior is unchanged.
- Extract the chrome rule and formulas of step 6 into one helper that both
  `createEmotionTheme` and the patch call, so a scope and a `config.toml` theme cannot drift
  apart.
- Make no behavior change to `createTheme`, so existing `config.toml` themes render unchanged.
  A scope shares only the border and fill formulas, and differs where product decision 5 and
  steps 4 to 7 say so.

### Frontend: stable tree

If a container gains or loses `theme` on a rerun, the React parent of its contents must not
change, or the subtree remounts: component iframes reload, chart state resets, and focus is
lost. So the provider tree must have the same shape with and without an override. With no
override, the provider passes the parent theme through the same `ThemeProvider` instead of
returning `children` unwrapped.

Where the provider applies is decision 1 in
[Open technical decisions](#open-technical-decisions): wrap in `BlockNodeRenderer`, around
`FlexBoxContainer`, only for blocks that carry the `theme` field, so the container's border,
radii, and surface use the scope.

### Frontend: surface painting

The container paints from the tokens its own layer sets, computed after variant selection and
before parent inheritance:

- `backgroundColor: theme.colors.bgColor` when the layer sets `background_color`, including
  a value supplied only in the active `light` or `dark` section.
- `color: theme.colors.bodyText` when the layer sets `text_color` or `background_color`.
  Markdown and other text that inherits its CSS color would otherwise keep the surrounding
  color on the new surface (see spike finding "Text paints with the background").
- Both, always, when the wrapper has an explicit `base`.
- `color-scheme` (`light` or `dark`, from the resolved background) on every surface the
  container paints, as the sidebar, app root, and Vega-Lite do, so native form controls and
  native scrollbars match. Streamlit's own `*:hover` scrollbar stays on the page theme (see the
  Scrollbars bullet below), so this is not a rule that all scrollbars match.

A primary-only scope paints nothing, so the surrounding surface shows through. Padding and
border follow the existing `border` behavior. Elements added later through
`container.button(...)` remain descendants of the same block.

Portaled surfaces sit outside the container's DOM, so they do not inherit its painted `color`.
Each one that paints a background must also set `color: theme.colors.bodyText`. The popover
body needed it. The select menu was checked, and the implementation audits the tooltip and
date picker.

### Frontend: page-wide styles that read the theme

Some components style a single shared DOM node or the whole document from the theme of
whichever component mounted last. Inside a scope that is the wrong theme.

- **Vega-Lite tooltips.** `ArrowVegaLiteChart`, the `Metric` sparkline, and the dataframe
  statistics chart each mount `<Global styles={StyledVegaLiteChartTooltips}>`, which styles the
  one `#vg-tooltip-element` on the page (background, text, border, font, radius, shadow).
  The rule from the chart that mounted last wins. In the spike, a page chart's hover tooltip
  took the scope's background (`rgba(27, 15, 46, 0.95)` instead of `rgba(23, 22, 20, 0.95)`).
  The fix keeps the element and id, which E2E tests rely on. Each chart keeps its rule mounted
  and, on `onPointerEnter` (which also fires for touch), bumps the `key` of its `Global`, so
  Emotion re-inserts that chart's rule last and it wins while the pointer is in the chart.
  Nothing unmounts on leave, so a tap-shown tooltip keeps its colors and a hiding tooltip does
  not flash unstyled. The spike checked this on `ArrowVegaLiteChart` in a real browser: hovering
  the page chart, then a cream scope chart, then the page chart again gave the page's dark
  tooltip (`rgba(23, 22, 20, 0.95)`), then a cream tooltip with dark text
  (`rgba(255, 247, 230, 0.95)`, `rgb(59, 47, 30)`), then the dark one. The `Metric` sparkline and
  the statistics chart (inside a popover portal, where React events still bubble) take the same
  change and were not run. See [Open technical decisions](#open-technical-decisions).
- **Scrollbars.** `globalStyles` colors the hovered scrollbar from the page's `fadedText40`,
  with `*:hover`. In a dark scope on a light page the thumb is dark on dark, and a light scope
  on a dark page gets the reverse. This was read from the code, not run. A scope paints
  `color-scheme`, which fixes native controls but not this rule. Accept it for v1, because it is
  cosmetic and shows only on hover over scrollable content, and list it in the docs as a
  limitation. A scoped override is possible later with a `scrollbar-color` on painted surfaces.
- **Other `Global` styles.** The only other `<Global>` styles are the root styles in
  `RootStyleProvider` (the page's) and font faces (not scopable, see Known boundaries).

### Updates, reruns, and cost

- Scoped providers are pure render-tree data. No store, no cleanup, no rerun.
- A full or fragment rerun can replace a block's override at the same delta path. A fragment
  rerun replaces only the fragment's subtree.
- Identity does not change when a theme changes.
- Memoize the patched theme on the override, the parent theme, and the page-theme list
  identity. The protobuf `override` object must be referentially stable, or the memo key
  must be a stable serialization, so an enclosing rerun does not patch the theme again.
- Theme creation is pure and does not traverse descendants. Emotion updates only consumers in
  the scoped subtree.
- Apps that do not use `theme` pay for the pass-through providers on the wrapped blocks. The
  spike measures that cost.
- Each themed container pays one patch when it mounts, about 80 to 110 µs (see spike item 13).
  A page with a thousand themed containers spends about 0.1 s on the first render, and pays
  nothing on reruns while the override and parent theme are unchanged. Identical siblings could
  share one patched theme through a cache keyed on the parent theme and the override. That
  adds state and invalidation, so v1 does not do it unless the production build measures worse.

### Compatibility and security

- Older frontends ignore the unknown field, and older backends never send it.
- No CSS text or selectors cross the protocol. Values are validated and go through Emotion's
  structured style generation.
- Font URLs are not accepted, so no resource-loading or CSP path is added.
- SiS, Community Cloud, embedded apps, and local apps share the render-tree path. A host theme
  message changes layer 3 of the page theme, and scopes resolve against whatever it
  currently is. An explicit `base` resolves to the host theme only when its appearance
  matches.

## Validation spike

A container-only prototype was built on a scratch branch from `develop`.
Measured outcomes:

| # | Question | Result |
|---|---|---|
| 1 | Does a scope match a `config.toml` theme that sets the same tokens? | **Yes, except the progress-bar color, on a flip `primary`, and inline code text.** The spike measured parity including `codeTextColor` snapping to green; decision 5 now drops that snap on purpose, so a scope's code text follows the rule in step 7. The new rule was not re-measured in the spike. Details under [Derived colors and costs](#derived-colors-and-costs). |
| 2 | `show_widget_border=False` over a parent scope that enabled borders clears `widgetBorderColor`. | **Holds.** A nested scope with `False` under a parent scope with `True` resolves `widgetBorderColor` to unset (probe, light and dark). In the browser, the nested input's border matched its fill (`rgb(45, 43, 39)`), while the parent scope's was `rgba(237, 235, 232, 0.2)`. |
| 3 | Adding and removing `theme` on a block keeps focus, component iframes, and chart state. | **Holds with always-emit (option B); fails without it.** Real clicks on a `st.toggle` that adds and removes `theme`. With a message only when a theme is set, the input node is replaced, focus is lost, and an `st.iframe` reloads (its load counter went 5 to 6) in both directions. With an empty message always emitted, the input and iframe nodes stay identical and the counter does not move (stayed at 7) in both directions. Chart state was not measured; an unchanged node identity implies React keeps it. |
| 4 | Render cost of pass-through providers, with and without the wrapper. | **Negligible once pass-through skips theme creation.** About 6 µs per wrapper at mount and 5 µs at rerender. A pass-through that still created a theme cost 0.3 ms per wrapper. Details below. |
| 5 | A card wrapped in a themed container still fills its row height, and still counts as a direct `st.grid` cell. | **Holds when the wrapper stretches; fails with the default wrapper height.** Three cards in `st.grid(3)` inside one themed container render with equal heights (260 px each). With a separate themed container around each card, as per-card colors need, the short cards measure 94 px beside a 260 px card, because the wrapper is the grid cell and defaults to content height. `height="stretch"` on each wrapper gives 260 px for all three. |
| 6 | ECharts, Plotly, Vega-Lite, DataFrame, popover, and select-menu content pick up the scoped theme. | **Holds.** All pick up the scope's background and text. The popover body needs to set its own text color (see [Frontend: surface painting](#frontend-surface-painting)). PyDeck and Components v1 and v2 are covered under [Browser verification](#browser-verification). |
| 7 | An explicit-`base` scope inside a themed container resets to the page's theme and paints readably. | **Holds.** Inside a pink scope, an explicit `base="light"` paints white with dark text, and `base="dark"` paints near-black with light text. Probe: an explicit base resolves to the preset's chrome (for example `#DCD8D4` borders in light) with none of the enclosing scope's tokens. A single custom theme, named light and dark themes, and the sidebar are covered under [Browser verification](#browser-verification). |
| 8 | `Block.proto` importing `NewSession.proto` compiles without a cycle, and a `Block` field ID is free for `theme`. | **Holds for the import; field ID to confirm at implementation.** `make protobuf` succeeded with `Block.proto` importing `NewSession.proto` when the spike used `FlexContainer.theme = 9`. v1 puts the field on `Block` instead (open decision 5); field 22 is the next free ID on `develop`. |
| 9 | `@st.dialog` content and `st.toast` do not inherit the scope. | **Holds.** A `@st.dialog` opened from a themed container renders its primary button in the page primary (`rgb(207, 66, 80)`), not the scope's. A toast renders with the page background (`rgb(23, 22, 20)`). |
| 10 | Patching the parent's Emotion theme instead of rebuilding it with `createTheme` (see [Patch or rebuild](#patch-or-rebuild)). | **Holds, with fewer special cases and 5 to 90 times less work.** See below. |
| 11 | Browser behavior of the flip, explicit `base`, the sidebar, modern color formats, components, and a live mode switch. | **Holds.** See [Browser verification](#browser-verification). |
| 12 | Vega-Lite tooltips use the theme of the chart under the pointer. | **Fails without a change; holds with a re-inserted rule on hover.** With one page chart and one scoped chart, hovering the page chart showed a tooltip with the scope's background, because both mount a global rule for the one `#vg-tooltip-element` and the later one wins. Bumping the `Global`'s `key` on `pointerenter` gave each chart its own colors in the order page, scope, page. See [Frontend: page-wide styles that read the theme](#frontend-page-wide-styles-that-read-the-theme). |
| 13 | Cost of patching many themed containers. | **About 80 to 110 µs per container.** Vitest (jsdom), median of 7 runs: 200 identical scopes took 15 to 22 ms and 1000 took 76 to 106 ms (primary-only, surface colors, a flip, and an explicit `base`). That run measured higher than the per-override table under [Patch or rebuild](#patch-or-rebuild) (56 µs for `primary_color`), so the spec plans with the larger figure. Production build not measured. |
| 14 | A themed container works inside `@st.dialog`, `st.popover`, `st.expander`, and a scrolling `st.container(height=...)`. | **Holds.** Each rendered the scope's background and text (`rgb(255, 247, 230)`, `rgb(59, 47, 30)`) and the scope's primary on its button (`rgb(194, 65, 12)`). A plain button in the same dialog kept the page primary. A themed container in a tab was not read while its tab was hidden. |
| 15 | The theme does not change container or widget IDs, and survives caching. | **Holds.** In AppTest, a keyed container and a text input inside it kept their IDs when `theme` changed. A `@st.cache_data` function that creates a themed container replays it with its `theme` present. |
| 16 | A translucent `background_color` is classified by what the user sees. | **Fails on the raw color; holds when resolved over the surface.** `rgba(220, 38, 38, 0.08)` has raw luminance 0.17, so on the light preset it reads as dark and flips the text. Resolved over the page it is `#fceeee` and the text stays `#2F2D2B`. A white 8% tint on the dark preset resolves to `#2a2927` with the dark text unchanged, and `#DC262614` matches the `rgba` case. Unit probe (jsdom) for a scope that is not nested, not run in a browser. |
| 17 | Non-hex palettes render in the chart engines. | **Holds for numeric `hsl()` (and held for `oklch()` in the spike).** A scoped palette with `hsl(210, 80%, 45%)` rendered correctly in Plotly, ECharts (canvas and SVG), and Vega-Lite. The spike also tried `oklch()` successfully; that notation is out of the v1 grammar (product decision 1) and is a widen-later check. PyDeck was checked with hex only. |

### Derived colors and costs

- **Row 1.** `createTheme` changes 9 colors for a primary-only theme: `primary`, `secondary`,
  `borderColor`, `borderColorLight`, `widgetBorderColor`, `dataframeBorderColor`,
  `dataframeHeaderBackgroundColor`, `codeBackgroundColor`, and `codeTextColor` (neutral to
  green). The scope was compared with `createTheme` given the preset as base, on the light
  and dark presets, for 11 overrides: primary, link, text, background, a light background on
  the dark preset, secondary background, a full set, border, code text, widget border off,
  and a primary equal to the parent's. Colors were equal in every case except `secondary`
  (the scope keeps the parent's unless it sets `primary_color`) and, on a flip, `primary`. On
  a flip, text, secondary background, status colors, link, and chart palettes equal
  `createTheme` given the matching `base` (checked in both directions, with and without a
  set primary, text, or secondary background). Two alternatives were
  measured: deriving chrome only for surface changes leaves a primary-only scope changing just
  `primary` and `secondary`; keeping the parent's resolved chrome keeps `#F7F7F6` code blocks
  on a green scope after a background change. The sidebar is covered under [Browser verification](#browser-verification).
- **Row 4.** jsdom micro-benchmark, 2000 wrappers, median of 7: mount 23 ms plain vs 35 ms
  wrapped, rerender 8.8 ms vs 18.8 ms. A pass-through that still created a theme cost 614 ms
  to mount, so the empty-override early return is required. A 600-container stress app in the
  dev build reran in 1.1 to 3 s with and without wrappers, indistinguishable from noise.
  Wrapping every `FlexBoxContainer` (option A) was not run separately; the extra wrappers
  (columns, cards, grids, placeholders) cost the same per wrapper. Production build not
  measured.
- **Row 6.** The popover body took the scoped background but kept the page's text color
  (`rgb(237, 235, 232)` on `rgb(232, 245, 238)`), because its portal sits outside the container
  whose CSS `color` is painted. Series palettes follow the surface's light or dark appearance
  when the scope flips it, and otherwise stay the parent's unless the scope sets `chart_*`
  colors.

### Browser verification

Run in Chrome against `make debug` on the prototype, reading computed styles of probe
containers on a page with the stock presets, a single custom theme (`[theme]` only, with a
dark `[theme.sidebar]`), and named `[theme.light]` and `[theme.dark]` themes. The OS
appearance decided Auto, and `embed_options=light_theme` forced light.

| Check | Result |
|---|---|
| Flip, a scope with only `background_color` on the opposite appearance | **Holds.** Background, text, secondary background, link, and chrome follow the matching theme on the stock presets and on the named themes. On the single custom theme (light), a dark background takes the dark preset, because the theme's configured light background keeps its rebuilt dark variant light. Markdown text needs the container to paint text with the background: see "Text paints with the background" below. |
| Explicit `base`, single custom theme | **Holds.** `base="light"` gives the custom theme (its background, text, and primary). `base="dark"` gives the dark preset with the custom theme's radii, widget border, and link underline, and none of its colors. |
| Explicit `base`, named themes | **Holds.** Each mode resolves to Custom Theme Light or Dark, on a light page and on a dark page. |
| Explicit `base` in the sidebar | **Holds.** With stock themes, `base="dark"` gives the stock dark sidebar surface. With a dark `[theme.sidebar]` on a light single custom theme, `createSidebarTheme` of the light theme is dark, so using it for `base="light"` would paint a dark surface with light text. Falling back to the main theme when the sidebar's appearance does not match gives a light surface with dark text. |
| Modern color formats | **Holds for the v1 grammar; `oklch()` was spike-only.** Numeric `hsl()` primaries applied. A scoped `hsl()` chart palette rendered in Vega-Lite. `oklch()` also worked in the spike but is rejected by Python in v1. Forms outside the grammar raise on the call. |
| Derivation on a stock light page | **Holds for borders and fills; green code snap is not followed.** A primary-only scope re-derives borders and code fills as a `config.toml` theme does, but keeps the parent's inline code text (decision 5). A dark flip gives dark chrome and text. |
| Components v1, v2, and PyDeck | **Holds.** A v1 component received the scope's `backgroundColor`, `primaryColor`, and `textColor`, and a v2 component read the scope's primary and background through its `--st-*` variables, in inherit, `base="dark"`, `base="light"`, and primary-only scopes. PyDeck drew its default layer color in the scope's primary and chose the dark basemap for `base="dark"` on a light page. |
| Mode-aware scope on a live OS switch | **Holds.** With `light` and `dark` sections, emulating the OS from light to dark changed the scope's background and text with no backend activity. |

Not exercised in a browser: the host `postMessage` path and the Streamlit theme menu (an OS
switch stood in for a user selection). A host theme is only the active theme, not in
`availableThemes`. A unit probe showed that, with the active theme added to the list, explicit
`base` and a flip resolve against a host-style custom theme (with the presets absent) and fall
back to the presets for the other mode.

### Patch or rebuild

The spike also built the alternative: rebuild each scope with `createTheme` from the parent's
resolved colors plus the scope's tokens. It needed workarounds: reading configured input back
from the parent, restoring `secondary` and the light borders, and tracking a context of the
configured theme input so the sidebar did not take the main area's input.
`resolveThemeOverride` needs none of that: it copies the parent theme and applies steps 4 to
7 above.

Same override on the same parent, rebuild versus patch. jsdom, 2000 runs each, per override.
The rebuild measured here also kept the parent's resolved chrome, which adds little next to
`createTheme`:

| Override | Rebuild | Patch |
|---|---|---|
| `primary_color` | 277 µs | 56 µs |
| `link_color` | 250 µs | 3 µs |
| `text_color` | 265 µs | 54 µs |
| `background_color` | 237 µs | 54 µs |
| `secondary_background_color` | 276 µs | 52 µs |
| background, text, and secondary together | 229 µs | 65 µs |
| `border_color` and `code_background_color` | 260 µs | 4 µs |
| `show_widget_border=False` | 262 µs | 5 µs |
| `base_radius` and `button_radius` | 252 µs | 4 µs |
| `chart_categorical_colors` | 231 µs | 9 µs |

Both are well under a millisecond, and the result is memoized on the payload, so the cost is
paid when a scope mounts or its theme changes. It matters only for apps with hundreds of themed
containers. The ratio is what this table shows; absolute timings vary by run (spike item 13
measured the patch at 80 to 110 µs).

The patch also gives better colors where the rebuild differed:

- **Chart palettes after a light or dark flip.** A dark background on a light page gives the
  dark palette with the patch. The rebuild kept the light palette, because it passed the
  parent's palette back in as if it were configured.
- **`borderColorLight` on a custom-theme parent.** The patch keeps the parent's. The rebuild
  recomputed it, so an unrelated `link_color` changed the tab and expander borders.

Nested scopes and the sidebar need no extra state: the parent theme and `availableThemes` are
the only inputs. In the browser, a scope that sets a light background and text color on a dark page resolves its
link to the light variant (`rgb(36, 79, 180)` instead of the page's `rgb(133, 184, 248)`),
checked as a computed style.

### Mode rule

The spike compared carrying the page's mode through nested scopes with reading the mode from
the enclosing surface's resolved background. Both rules pick the same section for ordinary
nesting. They differ when the painted appearance and the carried mode disagree. Inner scope
sets `light` (green) and `dark` (purple) sections:

| Case | Carried page mode | Enclosing surface's appearance |
|---|---|---|
| Dark page, outer scope paints a light background (no `base`) | dark (purple) | **light (green)** |
| Light page, outer `base="dark"` with a light `background_color` | dark (purple) | **light (green)** |
| Light page, outer `base="dark"` | dark (purple) | dark (purple) |
| Light page, outer scope paints a dark background (no `base`) | light (green) | **dark (purple)** |
| Light custom page with a configured dark sidebar, scope in the sidebar | light (green) | **dark (purple)** |

Every disagreement leaves the carried-mode rule selecting colors for the opposite appearance of
the surface they land on. The sidebar case needs no unusual scopes, only
`theme.sidebar.backgroundColor` in `config.toml`. Using the page's mode for the sidebar would
be wrong there, and using the sidebar's own luminance is the surface-appearance rule again.
`createSidebarTheme` already derives the sidebar's base that way for every theme except the
named custom light and dark themes. The
spec therefore uses the surface-appearance rule. Its remaining edge is the `getLuminance(bg) >
0.5` threshold, which the page and sidebar already share, so a mid-tone background flips at the
same point everywhere.

The same probe showed that building scopes from the main area's theme input paints the main
background (`#fafaf0` instead of `#111111`) in a scoped sidebar container. Patching the nearest
Emotion theme removes that failure mode, since the sidebar's own theme is the parent.

### Spike findings

- **Chrome needs an explicit rule.** Reading resolved colors back from the parent into
  `createTheme` blocks derivation after a background change. The scope therefore applies the
  `config.toml` derivation itself, from the colors it changes (see the
  `resolveThemeOverride` steps and product decision 5).
- **Modern color formats work in `config.toml`, but not `color-mix()`.** In a browser, a
  `config.toml` theme with `oklch()` background, primary, and chart palette rendered correctly,
  including Vega-Lite charts. A `color-mix()` primary produced a `Bad message format: Failed to
  parse color` dialog. `color2k` parses the other notations listed above. This is why the
  scope accepts a fixed list of notations and guards the frontend parse.
- **Text paints with the background.** A scope with a flipped background took the flipped text
  color for widgets, but markdown kept the surrounding color, because it inherits its CSS
  `color` from the container (dark text on `rgb(23, 22, 20)`). So the container paints text
  whenever it paints a background.
- **A configured sidebar can contradict `base`.** `createSidebarTheme` follows the sidebar's own
  background, so for a dark `[theme.sidebar]` the sidebar theme of a light page is dark. The
  explicit-base path uses it only when its appearance matches the requested mode.
- **Pass-through must be cheap.** An empty override returns the parent theme without patching it.
- **Portaled content must set its own text color.** Anything that renders in a portal and
  paints only a background (the popover body was one) needs `color: theme.colors.bodyText`.
- **Contrast is the app's job beyond the flip.** A flat `text_color` with no background leaves
  the same text color in both modes, so it is unreadable where the surface has the same
  appearance. This matches product decision 6, and the docs should show a full `light` and
  `dark` mapping for this case.
- **Rebuilding with `createTheme` costs more code and gives worse results than patching.** See
  [Patch or rebuild](#patch-or-rebuild).

### Not covered by the spike

- Host-pushed themes delivered through `postMessage`, and the Streamlit theme menu, in a
  browser (see [Browser verification](#browser-verification)).
- The tooltip change on the `Metric` sparkline and the dataframe statistics chart, and the
  scrollbar color in a scope.
- `color-scheme` on painted surfaces.
- E2E and visual snapshot tests, and a production-build timing.
- Public API surface beyond the signature: AppTest, typing tests, agent coverage table, and
  docstring.

The spike is a scratch branch and is not meant to be merged.

## Testing plan

### Python unit tests

- Serialize every supported key, plus shared and light and dark sections.
- `None` and `{}` emit an empty message. `values.base` is never set. `base` is present for
  `"light"` and `"dark"` and absent when omitted. Any other value is rejected.
- Accept hex and numeric `rgb`/`rgba`/`hsl`/`hsla` (any case), including in `chart_*` palettes.
- Reject `oklch(...)`, percentage `rgb()`, `hsl(120deg, ...)`, and CSS keywords with
  `StreamlitValueError`.
- Reject wrongly typed values (non-string color, non-bool flags, non-mapping `light` or
  `dark`, bare-string palette), unknown and camelCase keys, recursive sections, malformed
  colors (`#GGG`, `rgb(foo`),
  CSS keywords, `transparent`, `color-mix()`, `var()`, invalid radii, and bad palette lengths.
- Changing the theme does not change a keyed container's ID or its descendants' widget IDs.
- AppTest: themed containers construct, `Block.theme` exposes the override, and existing
  traversal still works.
- Typing tests for the signature and `streamlit.typing` exports.
- Every `CustomThemeConfig` field is either a `ThemeVariantConfig` key or in an explicit
  unsupported set, so a new `config.toml` theme option forces a decision about scopes instead
  of being silently left out (the frontend's list of ignored wire fields uses the same set).
- The agent description coverage test, with `theme` in the omitted table.

### Frontend unit tests

- A themed block updates its descendants but not siblings or ancestors.
- A scope's colors equal `createTheme`'s for the same tokens on the light and dark presets,
  except `secondary`, `primary` on a light and dark flip, and `codeTextColor` (a scope does not
  snap it to green; it follows `code_text_color`, the resolved body text on a `text_color` or
  flip, else the parent).
- `dataframe_header_text_color` wins when set. Otherwise the header text tracks the scope's
  `text_color`.
- A scope that sets `background_color` paints background and text, and one that sets only
  `text_color` paints text, including from only the active `light` or `dark` section. A
  primary-only scope does not paint. An explicit `base` always paints both.
- Nested scopes inherit unspecified tokens. An explicit `base` does not inherit from the
  enclosing scope, and resolves to the first theme of matching appearance among the named
  custom themes, the single custom theme or host-pushed theme, and the merged preset.
- Light and dark sections follow the enclosing surface's appearance and switch when it
  changes. An explicit `base` stays fixed. A scope that paints a light background without
  `base` selects the `light` section for scopes nested inside it.
- A scope in the sidebar inherits the sidebar theme and keeps `inSidebar`. An unthemed
  sidebar container keeps sidebar colors. An explicit `base` there uses the sidebar theme for
  that mode only when it has that appearance, and otherwise the main theme.
- Portaled content, charts, DataFrame, and components receive the scoped theme.
- Entering a Vega-Lite chart re-inserts its tooltip rule last, for `ArrowVegaLiteChart`,
  `Metric`, and the statistics chart, and leaving does not remove any rule.
- Transitioning a block between no override and an override does not remount descendants.
- A host-pushed (active, non-preset) theme is used for explicit `base` and flips when the app
  has no named theme of that appearance, with the merged presets as the fallback.
- A nested scope without `show_widget_border` keeps the parent's widget-border state, and one
  that sets it wins.
- A painted surface sets `color-scheme` and, in portals, its own text color.
- Excluded wire fields are ignored.
- Fully and partially transparent surface colors (`rgba(...)`, 8-digit hex) resolve over the
  surface they sit on: a light tint on a light page keeps the light variant's text, and a
  faint white on a dark page keeps the dark variant's.
  A nested scope with an explicit `base` and a translucent background composites over its
  enclosing scope, not over the page theme.
- A nested scope with `base` takes `show_widget_border` from the page's theme for that mode,
  not from an enclosing scope that turned it off.
- A themed wrapper with `height="stretch"` around each card in `st.grid` keeps equal card
  heights.
- A primary-only scope re-derives border and fill chrome but keeps the parent's inline code
  text. A background-only flip (for example `#171614` on the light preset) gives light code
  text on the dark fill, and the reverse for a light background on the dark preset.
- Numeric `hsl()` palettes reach Plotly, ECharts (canvas and SVG), and Vega-Lite. PyDeck does
  not read the chart palettes, so an `hsl()` `primary_color` covers it instead.
  (`oklch()` is out of the v1 grammar; widen tests when the grammar widens.)
- A color the browser or `color2k` cannot parse is ignored with a warning and does not throw.
  Numeric `hsl()`/`hsla()` resolve and derive colors. Widen when `oklch()` is added.

### E2E tests

- Scoped primary buttons beside an unchanged button, in light and dark.
- A mode-aware scope switches variants when the Streamlit theme changes, with no rerun, and an
  explicit `base` does not.
- A themed popover body and select menu, and a chart palette.
- A keyed widget keeps its state across a theme change.
- An explicit `base` in the sidebar, under the page's and a host's theme.

The unit tests above cover nested scopes, the tooltip rule, and the rest of the resolution
rules.

Run the new E2E file with `make run-e2e-test <file>`. Host-iframe coverage
(`@pytest.mark.external_test`) belongs in the implementation PR, because a host theme
takes a different resolution path (see step 3).

## Extending to other containers

`st.container` and `st.card` take `theme=` (product decision 7). The pieces are reusable:
`ThemeOverride`, the serializer, `resolveThemeOverride`, and `ScopedThemeProvider` do not
depend on the command. The field is already on `Block.theme`, so a follow-up command only
needs to accept `theme=`, serialize into that field, and — for commands that render through
their own component (`st.card`, `st.expander`, `st.tabs`) — ensure `BlockNodeRenderer` (or
that component) still wraps when the field is set.

`st.card` serializes `theme` into `Block.theme` and `Card.tsx` wraps its content in
`ScopedThemeProvider`, using the surface flags to paint its own background and text. Until the
other commands take `theme=`, wrapping already works: a themed container around a tab set or
an expander themes its header and content, and a card inside a themed container
keeps stretch height and grid placement (spike item 5). A themed wrapper around each card in a
grid needs `height="stretch"`, because the wrapper becomes the grid cell and defaults to
content height. Surfaces that wrapping cannot reach are the sidebar itself and page-wide
themes, which belong to the runtime follow-up spec.

## Alternatives considered

### Dedicated `st.theme` block

A transparent block could wrap children in `ScopedThemeProvider` without a DOM node. It is
feasible, but adds a public container-like primitive and makes `st.theme(...)` ambiguous
between local and app-wide behavior. `st.container(theme=...)` reuses existing composition
and gives `background_color` a concrete surface.

### `theme` field only on `FlexContainer`

Keeps the field off `Block` until a second command needs it, then requires a proto move and a
one-release alias. Rejected because `st.card` and other containers are likely fast follows
(open decision 5).

### Rebuild each scope with `createTheme`

Merge the parent's configured input with the scope's tokens and call `createTheme`. It reuses
the `config.toml` rules, so a scope behaves like a custom theme with the same tokens. The
catch is that resolved colors can't be read back into `createTheme` without freezing chrome,
so the rebuild must track the parent's configured input in a context, and it needs
fixes for `secondary` and the light borders. It is also 5 to 90 times slower and keeps the
parent's chart palette on a light or dark flip. See [Patch or rebuild](#patch-or-rebuild).

### CSS variables on a keyed wrapper

Lightweight, but components consume typed Emotion themes and derived tokens. Reimplementing
derivation as CSS variables would miss charts, canvas renderers, and custom-component
payloads.

## Open technical decisions

The implementation follows these recommendations; the alternatives are recorded for context.

| # | Decision | Recommendation | Alternatives |
|---|---|---|---|
| 1 | **Stable provider tree.** Where does the always-present provider apply, so adding or removing `theme` on a rerun never remounts the container's contents? | **B.** The backend always emits an empty `theme` message for `st.container`, and the frontend wraps only blocks whose `theme` field is present. The tree shape depends only on the command, and other flex blocks pay nothing, in line with the element-self-containment guidance. It costs three bytes per container message (a two-byte tag, plus a zero length byte). Spike items 3 and 4: wrapping only when a theme is present, with no always-emit rule, remounts descendants, so that is not an option. A and B both keep the tree stable, and a pass-through wrapper costs about 6 µs, so cost does not separate them. | **A.** Wrap every `FlexBoxContainer`. One rule and no always-emit, but every flex container (columns, cards, grids, placeholders) pays for two providers and a memo. |
| 2 | **AppTest.** Does the container node expose the override? | Yes, as a `theme` attribute on the generic container `Block` (only `Grid` and `Card` expose `border` today), so tests can assert on a container's theme. | Build themed containers without exposing the value. |
| 3 | **Vega-Lite tooltip theme.** How does a chart's tooltip get its own colors when the tooltip is one shared element? | Keep every chart's rule mounted, and re-insert the hovered chart's rule last by bumping its `Global`'s `key` on `pointerenter`. It keeps `#vg-tooltip-element`, which E2E tests use, adds no dependency, never unmounts a rule, and was verified for a page and a scoped chart. | Mount the theme rule only while the pointer is inside the chart: unmounting on leave can drop the colors of a tap-shown tooltip or flash a hiding one unstyled. One tooltip element per theme (vega-tooltip `id` option): changes the id the page uses today. Set inline styles when the tooltip shows through a custom handler: needs `vega-tooltip` as a direct dependency. |
| 4 | **Sharing patched themes between identical scopes.** | No cache in v1: about 0.1 ms per container on mount, nothing on reruns (spike item 13). | A cache keyed on the parent theme and the override, if the production build shows a cost. |
| 5 | **Field location.** `FlexContainer.theme` or `Block.theme`? | `Block.theme` (field 22, the next free ID on `develop`). `st.card` and other containers are likely fast follows, so one field now avoids a later move and alias. Only commands that take `theme=` emit it; v1 is still `st.container` only. | `FlexContainer.theme = 9`: no `Block` field ID spent in v1, but a proto migration and one-release alias as soon as a second command adopts `theme`. |
