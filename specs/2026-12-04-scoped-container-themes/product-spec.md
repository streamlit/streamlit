---
author: lukasmasuch, mayagbarnes
created: 2026-12-04
---

# Scoped container themes

## Summary

Add a typed `theme` mapping to `st.container`, and to `st.card` for a single titled panel.
The mapping overrides Streamlit's semantic theme tokens, such as colors and radii, for that
container or card and everything inside it, and nothing outside it. In this spec, a **scope** is a themed container and the descendants that
inherit its override. This supports a green "Approve" button next to a red "Delete" button,
a status card with its own accent, and a group of charts with a different palette, without
CSS selectors against Streamlit's DOM.

```python
with st.container(theme={"primary_color": "#16A34A"}):
    st.button("Approve", type="primary")

st.button("Unchanged", type="primary")
```

This spec covers scoped themes only. A page-wide, per-session override
(`st.set_page_config(theme=...)`) is a separate follow-up; see
[Future work](#future-work-runtime-page-themes).

## Scope decisions

What v1 covers, and how the pieces behave. Each row has a recommendation, and the sections
below assume it. The recommendations define the v1 contract; the alternatives record the
trade-offs.

| # | Decision | Recommendation | Alternatives |
|---|---|---|---|
| 1 | **Color values.** What strings does a color token accept? | Hex (`#RGB`, `#RGBA`, `#RRGGBB`, `#RRGGBBAA`) and comma-separated `rgb()`, `rgba()`, `hsl()`, and `hsla()` with the exact forms under [Colors](#colors) — the set Python can fully check in v1 and the frontend parses the same way. CSS keywords such as `"green"` are rejected: they collide with Streamlit's semantic palette names and would block the named palette ($45) later. Modern notations (`oklch()`, `lab()`, …) and the broader `config.toml` list can be added when backend and frontend validation agree. | The full `config.toml` color-function list (`hwb`, `lab`, `lch`, `oklab`, `oklch`, `color`, …), with frontend-only failures for some forms. Also CSS keywords. Also the named palette (`"blue"`, `"primary"`) per $45. |
| 2 | **Bad values.** What happens on an unknown key, wrong type, or malformed color? | Raise for an unknown key, a wrong type, and any color outside the v1 grammar (decision 1), including `oklch(...)`, fractional or percentage `rgb()`, `hsl(120deg, ...)`, and CSS keywords ($4, $23). Authors and agents see the failure in the terminal. The frontend still re-checks as defense in depth and ignores a bad wire value with a console warning. See [Colors](#colors). | Accept the broad `config.toml` list and ignore frontend-unparseable values with a console warning only. Parse every notation in Python (needs a parser or a new dependency). Warn and fall back for all color values. |
| 3 | **`base`.** Does an explicit `base` both select the mode and reset inheritance? | Yes. Outer colors belong to the outer mode, so they cannot carry into the other mode. | Split mode selection from inheritance reset ($46). |
| 4 | **Surface painting.** When does a themed container paint its own background and text? | When the scope sets `background_color`, it paints the background and the text color together, because text such as markdown inherits its CSS color and would otherwise keep the surrounding color on the new surface. A scope that sets only `text_color` paints text only. An explicit `base` always paints both. | Always paint the effective colors; never paint (descendants only). |
| 5 | **Derived colors.** When a scope sets `primary_color`, `background_color`, or `secondary_background_color`, do related colors (borders, code and dataframe-header fills) follow? | **Yes for borders and fills, as `config.toml` does.** A scope that sets a surface or primary color replaces configured border, code, and dataframe-header fills unless it sets them. Inline code text is not snapped to green. See [What a scope can and cannot change](#what-a-scope-can-and-cannot-change). | Derive only when a surface changes. Keep the parent's resolved chrome always. Also snap unset inline code to green, matching today's `config.toml` custom themes exactly. |
| 6 | **Contrast** ($49). What does v1 do about unreadable combinations? | Document it, and derive muted text and borders from the scope's own colors. No automatic enforcement. A flat `background_color` is readable in both modes because unset text and fills follow the flip (decision 5). Two failures remain likely: a flat `text_color` alone is unreadable for a viewer whose mode puts the scope on a surface of the same appearance, and a `link_color` or chart palette configured on the page is kept on a flipped surface, where it can be hard to read. The docs show a full `light` and `dark` pair, and `link_color` in the scope, for these cases. | A development-time warning for a failing pair set in one scope. |
| 7 | **Scope of the parameter.** Which commands get `theme=`? | `st.container`, then `st.card`. Everything else composes by wrapping. `st.card` was added after the container shipped: a card paints its own surface and is the grid cell, so a wrapper needs `height="stretch"` to keep cards aligned. | Also `st.grid`, `st.expander`, `st.tabs` ($46: one spelling per capability). |
| 8 | **Unset mode.** For a scope without `base`, is the mode the page's mode or the enclosing surface's appearance? | The enclosing surface's appearance, from its background. Spike: a page-mode rule picks the section for the opposite appearance of the surface it lands on in four of five nested cases, including a dark sidebar on a light page. | The page's mode, carried through nested scopes. |
| 9 | **`base` values.** Does `base` accept `"inherit"` as well as `"light"` and `"dark"`? | No. Omitting `base` is how a scope inherits ($46: one spelling per capability). Adding `"inherit"` later is compatible; removing it would not be. | Accept `"inherit"`, so code can pass a computed value such as `"dark" if dark_mode else "inherit"` instead of building the mapping conditionally. Or allow `None`. |
| 10 | **Translucent surfaces.** What does a `background_color` or `secondary_background_color` with alpha mean for the mode, the flip, and derived colors? | The scope resolves the color over the surface it sits on, and reads the result as an opaque color. A light tint such as `rgba(220, 38, 38, 0.08)` on a white page is a light surface. Other colors (text, borders, palettes) keep their alpha. | Reject non-opaque surface colors in v1 (stricter and loosened later, but Python would have to parse alpha in every notation). Read the raw color's luminance: a light tint is then classified dark, and its text turns near-white on a near-white surface. |

## Problem

Streamlit themes are deployment-level configuration. Users can set a theme in `config.toml`,
but they cannot give one region its own accent, surface, or chart palette. The common
workaround is CSS injected against generated DOM selectors, which is global, brittle, and
hard to compose ($53).

Requests that a scoped theme addresses:

- [#10749](https://github.com/streamlit/streamlit/issues/10749): a stylable container so a
  theme value affects only selected elements.
- [#3656](https://github.com/streamlit/streamlit/issues/3656): visually distinguish buttons
  without global CSS selectors.
- [#6291](https://github.com/streamlit/streamlit/issues/6291): reusable chart theming.
- [#8271](https://github.com/streamlit/streamlit/issues/8271) and
  [#6649](https://github.com/streamlit/streamlit/issues/6649): broader element customization
  or a `styles` argument on every widget. Only the part that maps to semantic theme tokens
  is in scope here.

Arbitrary CSS ([#9034](https://github.com/streamlit/streamlit/issues/9034)), layout, and
positioning stay out of scope.

The `st.card` spec defers per-card colors to "scoped themes, a follow-up". This is that
follow-up. It ships on `st.container` and, because a card paints its own surface, on
`st.card`.

## Proposal

### Theme mapping

Add public `ThemeConfig` and `ThemeVariantConfig` `TypedDict`s, exported from
`streamlit.typing` (`from streamlit.typing import ThemeConfig`). They are not exported from
the top-level `st` namespace, which is for commands and a few primary objects. Keys use
`snake_case` and each maps to an existing theme token.

The public-typing spec (`specs/2026-07-21-public-typing/product-spec.md`) kept input-only
`TypedDict` schemas out of `streamlit.typing` until a need is shown. This is that need: a
variable holding a theme can only be type-checked through the annotation, so this spec
exports `ThemeConfig`.

```python
class ThemeVariantConfig(TypedDict, total=False):
    primary_color: str
    background_color: str
    secondary_background_color: str
    text_color: str
    link_color: str
    link_underline: bool
    code_text_color: str
    code_background_color: str
    border_color: str
    dataframe_border_color: str
    dataframe_header_background_color: str
    dataframe_header_text_color: str
    show_widget_border: bool
    base_radius: str
    button_radius: str
    chart_categorical_colors: list[str] | tuple[str, ...]
    chart_sequential_colors: list[str] | tuple[str, ...]
    chart_diverging_colors: list[str] | tuple[str, ...]


class ThemeConfig(ThemeVariantConfig, total=False):
    base: Literal["light", "dark"]
    light: ThemeVariantConfig
    dark: ThemeVariantConfig
```

This is a deliberately audited subset of the `config.toml` theme options.
[What a scope can and cannot change](#what-a-scope-can-and-cannot-change) lists the keys that
are left out and why. More tokens can be added later without changing the command signature
($4).

### Colors

Color tokens accept hex (`#RGB`, `#RGBA`, `#RRGGBB`, `#RRGGBBAA`) and numeric `rgb()`,
`rgba()`, `hsl()`, and `hsla()`. Function names are case-insensitive. Hex needs its leading
`#`, which `config.toml` does not require. Chart palettes take the same grammar. For example,
`"hsl(210, 80%, 45%)"` and `"rgba(220, 38, 38, 0.08)"` are valid.

This is narrower than `config.toml`, which also accepts `hwb()`, `lab()`, `lch()`, `oklab()`,
`oklch()`, `color()`, and CSS keywords. v1 sticks to what Python can fully check so a bad
literal fails on the call ($4, $23). The broader set can be added later when backend and
frontend validation agree; loosening is compatible.

CSS keywords such as `"green"`, `transparent`, and `currentColor` are rejected. They collide
with Streamlit's semantic palette names (`red`, `orange`, `green`, and so on). Accepting them
would make `"blue"` mean CSS blue for good and block the named palette ($45). Literal colors
are a deliberate deviation from $45 for now. See decision 1.

A `background_color` or `secondary_background_color` may have alpha. The scope resolves it
over the surface it sits on, so `"rgba(220, 38, 38, 0.08)"` on a light page is a light surface
and keeps the page's dark text. The surface it sits on is the enclosing scope's background,
also when `base` is set. Decision 10.

Python validates the full v1 grammar and raises `StreamlitValueError` on the call for anything
else, including `oklch(...)` (decision 2). Hex digits must be base-16 in 3, 4, 6, or 8 digits.
The functions take exactly these forms:

- `rgb()` and `rgba()`: three non-negative integer channels, comma-separated, with an optional
  alpha as an unsigned decimal number (`rgb(220, 38, 38)`, `rgba(220, 38, 38, 0.08)`).
- `hsl()` and `hsla()`: an unsigned decimal hue with no unit, then saturation and lightness
  as percentages, comma-separated, with an optional alpha as an unsigned decimal number
  (`hsl(210, 80%, 45%)`).

Python also checks ranges: `rgb` channels 0 to 255, saturation and lightness 0 to 100, alpha
0 to 1, and any hue (it wraps). v1 accepts only this comma-separated form. The
space-separated syntax (`rgb(255 0 0 / 0.5)`) is not in v1 even though the frontend's color
parser handles it, so every accepted literal is one the frontend reads the same way ($4). It
can be added later. Fractional or percentage `rgb()` channels, a `%` alpha, signed values, and
angle units such as `deg` are rejected.

Palettes for `chart_sequential_colors` and `chart_diverging_colors` need exactly 10 colors,
as in `config.toml`.

### Scoped themes with `st.container`

Add one keyword-only parameter:

```python
def container(
    *,
    # Existing parameters...
    theme: ThemeConfig | None = None,
) -> DeltaGenerator: ...
```

This `theme` is unrelated to the chart-level `theme` argument on `st.plotly_chart`,
`st.altair_chart`, and similar commands, which is a `Literal["streamlit"] | None` toggle.
Both choose which theme applies, so the shared name keeps its meaning ($10), and the
`ThemeConfig` type distinguishes them. `theme` is the natural, discoverable keyword ($8, $9).
`None` differs, though: on a chart, `theme=None` turns Streamlit's theme off, while on
`st.container` it means no override, so the container inherits. A chart with
`theme="streamlit"` inside a themed container uses the scoped theme. The docstring says both.

The simplest use is a container around the target elements. The returned container also
supports method calls:

```python
danger = st.container(theme={"primary_color": "#DC2626"})
danger.button("Delete account", type="primary")
```

Differently themed buttons side by side use one container per button inside a horizontal
container. `width="content"` keeps each container as wide as its button:

```python
with st.container(horizontal=True):
    with st.container(width="content", theme={"primary_color": "#16A34A"}):
        st.button("Approve", type="primary")
    with st.container(width="content", theme={"primary_color": "#DC2626"}):
        st.button("Delete", type="primary")
```

That is three containers for two buttons. A `theme` on each widget was considered and
rejected (Option 3).

A richer card overrides several tokens. Annotate a mapping you build in a variable as
`ThemeConfig` so type checkers accept it:

```python
from streamlit.typing import ThemeConfig

card_theme: ThemeConfig = {
    "background_color": "#F0FDF4",
    "secondary_background_color": "#DCFCE7",
    "text_color": "#14532D",
    "primary_color": "#16A34A",
    "border_color": "#86EFAC",
    "base_radius": "large",
}

with st.container(border=True, theme=card_theme):
    st.subheader("Healthy")
    st.metric("Availability", "99.99%")
    st.button("View details", type="primary")
```

### Precedence and inheritance

A scope is resolved in layers. Each layer overrides the tokens it sets, plus the colors derived
from them (decision 5):

1. Streamlit's built-in preset, light or dark.
2. The `config.toml` theme: shared values, then `[theme.light]` or `[theme.dark]`, plus
   `[theme.sidebar]` in the sidebar.
3. The user's selection (Light, Dark, or Auto, which follows the operating system), or a
   theme pushed by an embedding host. Layers 1 to 3 are **the page's theme**.
4. The nearest enclosing `st.container(theme=...)` or `st.card(theme=...)`, then each nested one, innermost last.

An inner scope inherits unspecified tokens from the nearest themed container:

```python
with st.container(theme={"primary_color": "#16A34A", "button_radius": "full"}):
    st.button("Green pill", type="primary")

    with st.container(theme={"primary_color": "#EA580C"}):
        st.button("Orange pill", type="primary")  # Inherits button_radius.
```

### Light and dark

A scope's **mode** is `"light"` or `"dark"`. With `base`, it is that value. Without `base`, it
is the appearance of the surrounding surface, the rule the page already uses. A scope that
paints a light background on a dark page is light for the scopes nested inside it. A **flip**
is when a scope's background has the opposite appearance from the surface around it, such as a
dark `background_color` on a light page.

Flat keys apply in both modes. The optional `light` and `dark` sections override the flat
values only when their mode is active. They cannot contain `base`, `light`, or `dark`
themselves.

```python
brand_theme: ThemeConfig = {
    "primary_color": "#7C3AED",  # Both modes.
    "button_radius": "full",
    "light": {
        "background_color": "#FAFAFF",
        "secondary_background_color": "#F3F0FF",
        "text_color": "#1F1733",
    },
    "dark": {
        "background_color": "#171221",
        "secondary_background_color": "#241B33",
        "text_color": "#F7F2FF",
    },
}

with st.container(border=True, theme=brand_theme):
    st.subheader("Mode-aware card")
    st.button("Continue", type="primary")
```

When `base` is omitted, the scope follows the surface around it. If the user
changes Streamlit's theme menu or the operating system switches while the user is on Auto, the
active mapping switches in the browser immediately. No script rerun is needed. If only one of
`light` or `dark` is given, the other mode uses the flat values over its inherited theme.

Set `base` to `"light"` or `"dark"` to force a mode in a region, for example a dark panel on
a light page:

- The scope starts from the page's theme for that mode, not from the enclosing container,
  whose tokens belong to the enclosing mode (decision 3). The page's theme for a mode is the
  first of the following that has the mode's appearance:
  1. the app's Custom Theme Light or Dark, which Streamlit builds whenever `[theme.light]` or
     `[theme.dark]` is configured (a named theme built from shared light `[theme]` colors can
     look light even when named Dark, so it is skipped for dark);
  2. the single custom theme, or a full theme pushed by an embedding host, which replaces it
     as it does on the page;
  3. otherwise, the preset for that mode, including colors a host such as SiS injects into
     it, with the single theme's radii, widget border, and link underline but none of its
     colors, because a color chosen for one mode can be unreadable in the other (set
     `primary_color` on the scope to keep a brand color).

  The scope keeps the enclosing theme's fonts and typography, because fonts load for the
  whole page.

  Inside `st.sidebar`, it is the sidebar's theme for that mode, including `[theme.sidebar]`
  settings, unless the configured sidebar has the opposite appearance (a dark sidebar on a
  light page) or unreadable text. Then it is the main area's theme for that mode. A theme whose
  text is unreadable on its background is skipped in the list above too.
- The scope paints that mode's background and text, so it is readable on top of the enclosing
  surface. Decision 4.
- The mode stays fixed when the page switches mode.

```python
with st.container(theme={"primary_color": "#16A34A", "button_radius": "full"}):
    st.button("Green pill", type="primary")

    # Starts from the page's dark theme. Does not inherit primary_color or
    # button_radius from the outer container.
    with st.container(theme={"base": "dark", "background_color": "#171221"}):
        st.button("Page-dark button", type="primary")
```

A flat `background_color` applies in both modes, and text and fills follow it when it flips
between light and dark (decision 5), so it stays readable. A flat `text_color` is the same in
both modes. Pair it with a surface, or put colors in the `light` and `dark` sections.

### Behavior

- **What it covers.** The override applies to the container's surface and all descendants,
  including columns, tabs, expanders, grids, cards, charts, dataframes, and custom components.
  Siblings and ancestors are unchanged.
- **Surface.** A container paints a background and text color when its layer sets
  `background_color` (including one given only in the active `light` or `dark` section), and
  only a text color when it sets only `text_color`. An explicit `base` always paints both. A
  primary-only override adds no background, so the surrounding surface shows through. Padding
  is unchanged; use `border=True` for an inset card. A theme does not change whether an
  empty container is shown: its background is drawn only when the container would already be
  shown, for example with `border=True` or a pixel `height`.
- **Portals.** Select menus, tooltips, and popover bodies opened inside the container keep its
  theme.
- **Native controls.** A container that paints a surface also sets the browser's
  `color-scheme` for that region, so native form controls and native scrollbars match its mode.
- **Scrollbars.** Streamlit's own hover scrollbar colors come from the page theme, so a dark
  scope on a light page can show a low-contrast thumb.
- **Dialogs and toasts.** They are not scoped (see the table below). To theme dialog content,
  put a themed container inside the dialog body.
- **Sidebar.** A themed container inside `st.sidebar` inherits the sidebar's theme and keeps
  its sidebar styling.
- **State.** Appearance only. No state is created and nothing needs cleanup. The theme does not
  take part in a container's identity or its descendants' widget IDs, so changing it on a rerun
  repaints without resetting widgets, in line with $40.
- **`theme=None` and `theme={}`.** Both mean no scoped override and change nothing visible.
- **`st.context.theme.type`.** It reports the page's appearance and is not affected by a scoped
  theme. A dark card on a light page is still a light page. An app that needs a region's mode
  uses the `base` it passed.

### What a scope can and cannot change

Every key below is set on a scope. Tokens not listed under a key are not recolored by it.
**Chrome** means borders (including widget and dataframe borders) and the code block and
dataframe-header fills. The `st.container` docstring states that a scope replaces configured
border and fill chrome when it sets a surface or primary color.

**Inline code text** follows the first that applies:

1. the scope's `code_text_color`;
2. the resolved body text, when the scope sets `text_color` or flips, so a dark fill never
   keeps dark code text;
3. the enclosing scope's code text.

It is never snapped to the green text color that a `config.toml` custom theme gets.

| Key | Changes | Also follows |
|---|---|---|
| `primary_color` | Accent: primary buttons, sliders, selected states, progress bar. | Border and fill chrome is re-derived, as in `config.toml`. Set the chrome keys to keep specific values. |
| `background_color` | The container's background and the page color for everything inside. | Border and fill chrome is re-derived from the new surfaces. A flip between light and dark takes the matching values, including inline code text, for tokens the scope does not set (see below). |
| `secondary_background_color` | Widget and block fills. | The same chrome re-derivation as `background_color`. |
| `text_color` | Body, heading, and inline code text. | Muted text (captions, placeholders, disabled) and the dataframe header text, unless `dataframe_header_text_color` is set. Alone, it does not recolor borders or fills. Inline code text follows it (see above). |
| `link_color`, `link_underline` | Links. | Nothing else. |
| `code_text_color`, `code_background_color` | Inline code and code blocks. | Nothing else. |
| `border_color` | Borders, tab and expander borders, widget borders. | The lighter border variant and an unset `dataframe_border_color`. |
| `dataframe_border_color`, `dataframe_header_background_color`, `dataframe_header_text_color` | Dataframe chrome. | Nothing else. |
| `show_widget_border` | Whether widgets draw a border. | Nothing else. |
| `base_radius`, `button_radius` | Corner radii. `base_radius` also scales the other radii and sets the button radius unless `button_radius` is set. A radius is `"none"`, `"small"`, `"medium"`, `"large"`, `"full"`, or a number with a `px` or `rem` unit (`"8px"`, `"0.5rem"`). Unlike `config.toml`, a bare number raises, and so does anything else. | Nothing else. |
| `chart_categorical_colors`, `chart_sequential_colors`, `chart_diverging_colors` | Chart series and scales. | Nothing else. |
| `base`, `light`, `dark` | Mode and per-mode values. See [Light and dark](#light-and-dark). | |

A key the scope does not set keeps the enclosing scope's value, with these exceptions. Border and
fill chrome follows `config.toml`; the flip, the progress-bar rule, and inline code text
deliberately differ:

- Border and fill chrome is re-derived when the scope sets `background_color`,
  `secondary_background_color`, or `primary_color`, even if the page or an enclosing scope
  configured it (so a primary-only scope on a configured page replaces its border and code
  fills). Set the chrome keys to override the derived values.
- When the scope flips (see [Light and dark](#light-and-dark)), text, secondary background, and
  the semantic colors (`red`, `orange`, `yellow`, `blue`, `green`, `violet`, `gray`, with their
  background and text variants) come from the matching light or dark theme. The link and the
  chart palettes do too, unless the page or an enclosing scope configured them.
  `primary_color` stays. With `base` set, `base="dark"` and a light `background_color` is also a
  flip: text and fills come from the light theme, so the text is dark on that light surface.
- The progress-bar color follows `primary_color` only when the scope sets it.
- Inline code text follows the rule under **Inline code text** above, not `config.toml`'s
  green snap.

`show_widget_border` follows ordinary inheritance: it keeps the enclosing scope's on or off
state unless the scope sets it or sets `base`.

The scope keeps any token the page or an enclosing scope customized, such as `link_color` or a
chart palette, unless this scope sets it. Because the frontend cannot tell a configured value
that equals the default from an unset one, a flip replaces it. Setting `base` starts over from
the page's theme for that mode.

Every other `config.toml` theme option is not supported in a scope. Passing one raises
`StreamlitValueError`, so a typo and an unsupported key fail the same way.

| Not supported | Keys | Why |
|---|---|---|
| Fonts | `font`, `heading_font`, `code_font`, `font_faces` | Fonts load into the document head for the whole page, so a scope can't own them. Remote font sources also need a security review. |
| Typography sizes and weights | `base_font_size`, `base_font_weight`, `code_font_size`, `code_font_weight`, `heading_font_sizes`, `heading_font_weights`, `metric_value_font_size`, `metric_value_font_weight` | `base_font_size` sets the page's root size, which every `rem` depends on. The rest are a planned follow-up after a typography audit. |
| Semantic status palette | `red_color`, `orange_color`, `yellow_color`, `blue_color`, `green_color`, `violet_color`, `gray_color`, and the `*_background_color` and `*_text_color` variant of each | They feed markdown colors, badges, and dataframes. A scope's colored text and fills switch to the matching light or dark set when its background flips, but can't be set one by one. |
| Sidebar settings | `sidebar`, `show_sidebar_border` | The sidebar itself is not a scope. |
| Page layout | `padding_top`, `padding_bottom` | They size the page, not a region. |
| Nesting | `light` or `dark` inside `light` or `dark`, and `base` inside either | One level of variants only. |

Where a scope applies:

| Region | Themed |
|---|---|
| Elements, columns, tabs, expanders, popovers, cards, grids, forms, and chat messages inside the container | Yes, they inherit it. |
| Select menus, tooltips, and popover bodies opened inside the container | Yes. |
| A nested `st.container(theme=...)` | Yes. It inherits from the enclosing scope, and an explicit `base` starts from the page's theme for that mode instead. |
| `st.container(theme=...)` inside `st.sidebar` | Yes. It inherits from the sidebar's theme. An explicit `base` starts from the sidebar's theme for that mode, when it has that appearance. |
| `@st.dialog` content, `st.toast`, `st.balloons`, `st.snow` | No. They render at the root. |
| `st.card` | It takes `theme=` and applies it to its header and body. Decision 7. |
| `st.columns`, `st.tabs`, `st.expander`, `st.popover`, `st.grid`, `st.form`, `st.chat_message` | They have no `theme` parameter. Wrap them in a themed container. Decision 7. |

### Relationship to `st.card` and container backgrounds

`st.card(elevated=True)` paints the surrounding theme's background color. Inside a themed
container, that paint uses the scoped colors. `st.card(theme=...)` takes the same options
and themes that card directly. A `background_color` you pass is painted as is, with no
elevation lightening, and a card that paints a background gets the padding and rounded
corners of an outlined card. On an elevated card in a dark theme, a
`secondary_background_color` or `code_background_color` you set is kept, because an explicit
value wins over a derived one. Wrapping also still works:

```python
with st.container(theme={"background_color": "#DCFCE7"}, border=True):
    with st.card("Healthy", border=False):
        st.metric("Availability", "99.99%")
```

A container that sets `background_color` paints that color itself. A scoped theme changes
which colors an elevated card paints, not what `elevated` means.

Use `st.card(theme=...)` to theme one cell of an `st.grid`. If you wrap a card in
`st.container(theme=...)` instead, give the wrapper `height="stretch"`. The wrapper is the
grid cell, and without that setting it takes its content's height, so cards of different
lengths stop lining up.

## Behavioral contract

- **Reruns.** None triggered. Mode changes in the browser repaint a scope without a rerun.
- **Placement.** Works inside forms, fragments, columns, tabs, expanders, popovers, the
  sidebar, and cached functions (the block is replayed with its theme). A fragment rerun
  replaces only the fragment's contents; an enclosing themed container stays in place.
- **Failures.** Raises when the call is wrong the same way on every run: `theme` is not a
  mapping (`StreamlitInvalidParameterTypeError`), a key is unknown, `base` is invalid, or a
  radius or chart palette is malformed (`StreamlitValueError`), or a color is outside the v1
  grammar (`StreamlitValueError`). A value of the wrong type raises
  `StreamlitInvalidParameterTypeError`: a color that is not a string, `show_widget_border` or
  `link_underline` that is not a bool, `light` or `dark` that is not a mapping, or a palette
  that is a bare string. Decision 2.
- **Accessibility.** No change to DOM structure, ARIA, focus order, or keyboard behavior.
  Focus rings, links, and widget states follow the scope's tokens. Apps are responsible for
  sufficient contrast between the colors they set. Decision 6.
- **Data exposure.** Theme values the author wrote are sent to the browser. Telemetry records
  that `theme` was used on `st.container` or `st.card`, never the values.
- **Cost.** A small deviation from $52: every `st.container` and `st.card` carries an empty `theme` message
  and a pass-through provider, including containers Streamlit creates internally, so adding or
  removing `theme` on a rerun does not remount its contents. The spike measured about 5 µs
  per container in a development build; a production build was not measured. See the tech
  spec's [validation spike](./tech-spec.md#validation-spike).
- **Compatibility.** `theme=None` is the default and changes nothing for existing apps. The
  parameter is presentation-only, so the agent API omits it, and AppTest exposes it as
  `theme` on the container's block.

## Future work: runtime page themes

An app-wide, per-session override is a different problem: it needs a protocol for the page
and a defined interaction with the Streamlit theme menu, embedding hosts, multipage
navigation, and first paint. Use cases include per-tenant branding, an in-app theme picker,
and per-page themes
([#14172](https://github.com/streamlit/streamlit/issues/14172)).

A later spec would reuse `ThemeConfig` and sit between layer 3 and scoped containers in the
precedence list above, so "the page's theme" would include it. It must settle:

- how it relates to the theme menu while an explicit `base` is set;
- whether a host theme can override an app theme;
- what `None` and `{}` mean on `st.set_page_config`;
- how `st.context.theme.type`
  ([#11920](https://github.com/streamlit/streamlit/issues/11920), specified in
  `specs/2026-08-08-st-context-theme-type/`) stays correct when the page's
  appearance changes from Python.

Nothing in this spec depends on those answers.

## Alternatives considered

**Option 1: `theme=` on `st.container`** ✅ PREFERRED

- Extends a command users already use to group and scope content ($18, $19).
- One typed mapping, reusable by a later page-level command.
- Adds one parameter, not a styling parameter on every element.
- Stays on semantic tokens, not DOM or CSS.
- Also applies to `st.card` (decision 7). A card paints its own surface and is the grid
  cell, so a wrapping container needs `height="stretch"` to keep cards aligned. That makes
  wrapping awkward for the main per-card use case, which is the exception Option 5 allows.

**Option 2: `with st.theme(primary_color="#16A34A"):`**

- Keyword arguments autocomplete well, and an invisible block avoids container layout.
- A new command, and `st.theme(...)` is ambiguous between declaring a global theme and
  opening a local scope. The keyword signature would duplicate the theme schema.

**Option 3: `theme=` or `styles=` on every element**

- Direct for a single element.
- Adds a parameter to dozens of commands, makes grouping verbose, and a raw `styles` mapping
  would expose unstable CSS details.

**Option 4: Keep CSS classes via `key=`**

- No new API, and can express anything.
- Global, depends on DOM structure, cannot be validated, and is the workaround this spec
  replaces ($53).

**Option 5: `theme=` on `st.grid`, `st.expander`, `st.tabs`, and other containers**

- Fewer nesting levels at the call site.
- Several spellings for one capability ($46), and a larger matrix of behavior to specify and
  test. Wrapping in a themed container already works for these commands, and a parameter can
  be added to one later if wrapping proves awkward, as it did for `st.card` (see Option 1).

## Out of scope

- A page-wide or per-session theme override, and a custom theme-picker story.
- Arbitrary CSS properties, class utilities, selectors, positioning, and animation.
- Every `config.toml` theme option listed as not supported in
  [What a scope can and cannot change](#what-a-scope-can-and-cannot-change): fonts,
  typography sizes and weights, the semantic status palette, the sidebar section, and page
  padding. Typography sizes and weights, except `base_font_size`, are a planned follow-up.
- Scoped styling of global effects (`st.toast`, `st.balloons`, `st.snow`) and `@st.dialog`
  content.
- New semantic widget variants such as `type="danger"`.
- Named theme registries, theme files or URLs as a `base`, and account persistence of a
  chosen theme.
- Development-time contrast warnings, unless decision 6 adds them.

## Checklist

| Item | ✅ or comment |
|---|---|
| Works on SiS, Cloud, etc? | ✅ Uses the existing render tree and frontend theme system. |
| No breaking API changes | ✅ One optional, keyword-only parameter. |
| No new dependencies | ✅ |
| Metrics collected | `st.container` and `st.card` `theme` usage only; never theme values. |
| Any security/legal impact? | No raw CSS, selectors, fonts, or remote resources cross the protocol. Values are validated colors, radii, and palettes. |
| Any docs changes needed? | `st.container` and `st.card` docstrings and a theming guide section: precedence, the v1 color grammar (and that it is narrower than `config.toml`), light and dark, `base`, the border/fill chrome a scope re-derives (and that inline code is not snapped to green), the `theme=None` difference from charts, and a note that apps are responsible for contrast. Update the `streamlit.typing` module docstring (it says its types are not constructed directly), and the embedded Streamlit skill's `api-reference.md` (public annotation types) and `theme.md`. |
