---
author: lukasmasuch, mayagbarnes
created: 2026-12-04
---

# Scoped container themes

## Summary

Add a typed `theme` mapping to `st.container`. The mapping overrides Streamlit's semantic
theme tokens, such as colors and radii, for that container and everything inside it, and
nothing outside it. This supports a green "Approve" button next to a red "Delete" button,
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
| 1 | **Color values.** What strings does a color token accept? | Hex and CSS color functions (`rgb()`, `rgba()`, `hsl()`, `hsla()`, `hwb()`, `lab()`, `lch()`, `oklab()`, `oklch()`, `color()`), the notations `config.toml` accepts. CSS keywords such as `"green"` are rejected: they collide with Streamlit's semantic palette names, and accepting them would block the named palette ($45) later. | Also CSS keywords (matches `config.toml` fully). Also the named palette (`"blue"`, `"primary"`) per $45. Only hex, `rgb()`, and `rgba()`, which is simpler to validate and can be loosened later. |
| 2 | **Bad values.** What happens on an unknown key, wrong type, or malformed color? | Raise for an unknown key, a wrong type, and a color that is not hex or a color function with a plausible body (`#GGG`, `rgb(foo`, `"green"`) ($4, $23: a literal in code fails the same way each run). A value that passes that check but that Streamlit's frontend cannot parse, such as `oklch(foo)` or `rgb(10.5, 20, 30)`, is ignored with a console warning, because Python has no full CSS color parser. (`config.toml` shows an error dialog for such a value.) | Parse every notation in Python (needs a parser or a new dependency). Or warn and fall back for all color values, if apps feed themes from data. Or accept only what Python can fully check in v1 (hex and numeric `rgb()`, `rgba()`, `hsl()`, `hsla()`) and add notations on demand: no frontend-only failures, but tightening later would not be compatible, so loosening is the safe direction. The recommendation keeps the broad list and documents the known dropped forms. |
| 3 | **`base`.** Does an explicit `base` both select the mode and reset inheritance? | Yes. Outer colors belong to the outer mode, so they cannot carry into the other mode. | Split mode selection from inheritance reset ($46). |
| 4 | **Surface painting.** When does a themed container paint its own background and text? | When the scope sets `background_color`, it paints the background and the text color together, because text such as markdown inherits its CSS color and would otherwise keep the surrounding color on the new surface. A scope that sets only `text_color` paints text only. An explicit `base` always paints both. | Always paint the effective colors; never paint (descendants only). |
| 5 | **Derived colors.** When a scope sets `primary_color`, `background_color`, or `secondary_background_color`, do related colors (borders, code and dataframe-header fills, inline code text) follow? | **Yes, as `config.toml` does.** A scope behaves like a `config.toml` theme that sets the same tokens, including when its background flips between light and dark. [What a scope can and cannot change](#what-a-scope-can-and-cannot-change) gives the rules and exceptions. Spike: over both presets, a scope's colors equal that theme's except the progress bar and, on a flip, `primary`. The cost: a page that configures borders or code colors in `config.toml` loses them inside a scope that sets a surface or primary color, unless the scope sets them too, and inline code text switches to the green text color. The `st.container` docstring states this. | Derive only when a surface changes, so a primary-only scope changes just the accent. That avoids retinting borders and turning inline code green, but differs from `config.toml`. Keep the parent's resolved chrome always: leaves code blocks on the parent's colors after a background change. Re-derive only chrome that still holds its derived default (the rule used for the link and chart palettes): keeps configured chrome, but the stock presets' borders and code fills are not the derived values, so a primary or surface change would leave a stock page's chrome as it is. |
| 6 | **Contrast** ($49). What does v1 do about unreadable combinations? | Document it, and derive muted text and borders from the scope's own colors. No automatic enforcement. A flat `background_color` is readable in both modes because unset text and fills follow the flip (decision 5). Two failures remain likely: a flat `text_color` alone is unreadable for a viewer whose mode puts the scope on a surface of the same appearance, and a `link_color` or chart palette configured on the page is kept on a flipped surface, where it can be hard to read. The docs show a full `light` and `dark` pair, and `link_color` in the scope, for these cases. | A development-time warning for a failing pair set in one scope. |
| 7 | **Scope of the parameter.** Which commands get `theme=`? | `st.container` only. Everything else composes by wrapping. | Also `st.card`, `st.grid`, `st.expander`, `st.tabs` ($46: one spelling per capability). |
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
follow-up for any container, including a card wrapped in one.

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

Color tokens accept hex (`#RGB`, `#RGBA`, `#RRGGBB`, `#RRGGBBAA`) and CSS color functions:
`rgb()`, `rgba()`, `hsl()`, `hsla()`, `hwb()`, `lab()`, `lch()`, `oklab()`, `oklch()`, and
`color()`. Function names are case-insensitive. These are notations `config.toml` accepts, and
chart palettes take the same ones. For example, `"oklch(0.6 0.2 30)"` is valid. Hex needs its
leading `#`, which `config.toml` does not require.

CSS keywords such as `"green"`, `transparent`, and `currentColor` are rejected, even though
`config.toml` accepts them. The keywords collide with Streamlit's semantic palette names
(`red`, `orange`, `green`, and so on, used by markdown, badges, and dataframes). Accepting
them would make `"blue"` mean CSS blue for good and block the named palette ($45), which is
compatible with this API and can be added later. Literal colors are a deliberate deviation
from $45 for now, because a theme token defines a palette color rather than picking one. See
decision 1.

A `background_color` or `secondary_background_color` may have alpha. The scope resolves it
over the surface it sits on, so `"rgba(220, 38, 38, 0.08)"` on a light page is a light surface
and keeps the page's dark text. Decision 10.

Python checks the notation, not the numbers: hex digits must be valid, and a function must be
one of the names above with a plausible body. Streamlit's frontend decides whether the rest
parses. A value it rejects (for example `oklch(foo)`, or `rgb(10.5, 20, 30)`) is ignored with a
console warning. See decision 2. The forms known to be dropped are fractional `rgb()` values,
percentage `rgb()` values, and angle units such as `hsl(120deg, ...)`. Because the warning
appears only in the browser console, the docs list them. Palettes for `chart_sequential_colors` and
`chart_diverging_colors` need exactly 10 colors, as in `config.toml`.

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
`ThemeConfig` type distinguishes them. `theme` is the natural, discoverable keyword ($18).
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
4. The nearest enclosing `st.container(theme=...)`, then each nested one, innermost last.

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
  first of:
  1. the configured `[theme.light]` or `[theme.dark]` theme;
  2. the single custom theme (including one pushed by an embedding host), if its appearance
     matches the mode;
  3. Streamlit's preset for that mode.

  Inside `st.sidebar`, it is the sidebar's theme for that mode, including `[theme.sidebar]`
  settings, unless the configured sidebar has the opposite appearance (a dark sidebar on a
  light page). Then it is the main area's theme for that mode.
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
- **`theme=None` and `theme={}`.** Both mean no scoped override and add nothing to the page.
- **`st.context.theme.type`.** It reports the page's appearance and is not affected by a scoped
  theme. A dark card on a light page is still a light page. An app that needs a region's mode
  uses the `base` it passed.

### What a scope can and cannot change

Every key below is set on a scope. Tokens not listed under a key are not recolored by it.
**Chrome** means borders (including widget and dataframe borders), the code block and
dataframe-header fills, and inline code text.

| Key | Changes | Also follows |
|---|---|---|
| `primary_color` | Accent: primary buttons, sliders, selected states, progress bar. | As in `config.toml`, chrome is re-derived, and inline code text switches to the theme's green text color (even when the primary is not green). Set those keys to keep specific values. |
| `background_color` | The container's background and the page color for everything inside. | Chrome is re-derived from the new surfaces, and inline code text switches to the theme's green text color (even when the primary is not green). A flip between light and dark takes the matching values for tokens the scope does not set (see below). |
| `secondary_background_color` | Widget and block fills. | The same chrome re-derivation as `background_color`. |
| `text_color` | Body, heading, and inline code text. | Muted text (captions, placeholders, disabled) and the dataframe header text. Alone, it does not recolor borders or fills. With a surface or `primary_color`, inline code text switches to the theme's green text color (even when the primary is not green), as in `config.toml`. |
| `link_color`, `link_underline` | Links. | Nothing else. |
| `code_text_color`, `code_background_color` | Inline code and code blocks. | Nothing else. |
| `border_color` | Borders, tab and expander borders, widget borders. | The lighter border variant and an unset `dataframe_border_color`. |
| `dataframe_border_color`, `dataframe_header_background_color` | Dataframe chrome. | Nothing else. |
| `show_widget_border` | Whether widgets draw a border. | Nothing else. |
| `base_radius`, `button_radius` | Corner radii. `base_radius` also scales the other radii and sets the button radius unless `button_radius` is set. A radius is `"none"`, `"small"`, `"medium"`, `"large"`, `"full"`, or a number with a `px` or `rem` unit (`"8px"`, `"0.5rem"`), as in `config.toml`. Anything else raises. | Nothing else. |
| `chart_categorical_colors`, `chart_sequential_colors`, `chart_diverging_colors` | Chart series and scales. | Nothing else. |
| `base`, `light`, `dark` | Mode and per-mode values. See [Light and dark](#light-and-dark). | |

A key the scope does not set keeps the enclosing scope's value, with these exceptions, all as
in `config.toml`:

- Chrome is re-derived when the scope sets `background_color`, `secondary_background_color`,
  or `primary_color`, even if the page or an enclosing scope configured it (so a primary-only
  scope on a configured page replaces its border and code colors, and switches inline code text
  to the theme's green text color). Set the chrome keys to override the derived values.
- When the scope flips (see [Light and dark](#light-and-dark)), text, secondary background, and
  the semantic colors (`red`, `orange`, `yellow`, `blue`, `green`, `violet`, `gray`, with their
  background and text variants) come from the matching light or dark theme. The link and the
  chart palettes do too, unless the page or an enclosing scope configured them.
  `primary_color` stays. With `base` set, `base="dark"` and a light `background_color` is also a
  flip: text and fills come from the light theme, so the text is dark on that light surface.
- The progress-bar color follows `primary_color` only when the scope sets it.
- `show_widget_border` keeps the enclosing scope's on or off state unless the scope sets it.

Apart from the flip, a token the page or enclosing scope customized, such as a configured
`link_color` or chart palette, is kept unless the scope sets it, or sets `base`.

Every other `config.toml` theme option is not supported in a scope. Passing one raises
`StreamlitValueError`, so a typo and an unsupported key fail the same way.

| Not supported | Keys | Why |
|---|---|---|
| Fonts | `font`, `heading_font`, `code_font`, `font_faces` | Fonts load into the document head for the whole page, so a scope can't own them. Remote font sources also need a security review. |
| Typography sizes and weights | `base_font_size`, `base_font_weight`, `code_font_size`, `code_font_weight`, `heading_font_sizes`, `heading_font_weights`, `metric_value_font_size`, `metric_value_font_weight` | `base_font_size` sets the page's root size, which every `rem` depends on. The rest wait for a typography audit. |
| Semantic status palette | `red_color`, `orange_color`, `yellow_color`, `blue_color`, `green_color`, `violet_color`, `gray_color`, and the `*_background_color` and `*_text_color` variant of each | They feed markdown colors, badges, and dataframes. A scope's colored text and fills switch to the matching light or dark set when its background flips, but can't be set one by one. |
| Dataframe header text | `dataframe_header_text_color` | Derived from `text_color`. |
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
| `st.columns`, `st.tabs`, `st.expander`, `st.popover`, `st.card`, `st.grid`, `st.form`, `st.chat_message` | They have no `theme` parameter. Wrap them in a themed container. Decision 7. |

### Relationship to `st.card` and container `background`

`st.card(background=True)` swaps the background and secondary background of the theme it
sits in, and its children swap too. Inside a themed container, that swap uses the scoped
colors. This gives per-card colors without a `theme` parameter on `st.card`:

```python
with st.container(theme={"secondary_background_color": "#DCFCE7"}):
    with st.card("Healthy", background=True):
        st.metric("Availability", "99.99%")
```

A container that sets `background_color` paints that color itself. A future
`st.container(background=...)` ([#14683](https://github.com/streamlit/streamlit/pull/14683))
and `st.card(background=...)` keep the meaning they have today: swap the surrounding theme's
colors. A scoped theme changes which colors are swapped, not what `background` means.

## Behavioral contract

- **Reruns.** None triggered. Mode changes in the browser repaint a scope without a rerun.
- **Placement.** Works inside forms, fragments, columns, tabs, expanders, popovers, the
  sidebar, and cached functions (the block is replayed with its theme). A fragment rerun
  replaces only the fragment's contents; an enclosing themed container stays in place.
- **Failures.** Raises when the call is wrong the same way on every run: `theme` is not a
  mapping (`StreamlitInvalidParameterTypeError`), a key is unknown, `base` is invalid, or a
  radius or chart palette is malformed (`StreamlitValueError`), or a color is not hex or a
  color function (`StreamlitValueError`). A value of the wrong type raises
  `StreamlitInvalidParameterTypeError`: a color that is not a string, `show_widget_border` or
  `link_underline` that is not a bool, `light` or `dark` that is not a mapping, or a palette
  that is a bare string. A color the frontend cannot parse is ignored with a console warning.
  Decision 2.
- **Accessibility.** No change to DOM structure, ARIA, focus order, or keyboard behavior.
  Focus rings, links, and widget states follow the scope's tokens. Apps are responsible for
  sufficient contrast between the colors they set. Decision 6.
- **Data exposure.** Theme values the author wrote are sent to the browser. Telemetry records
  that `theme` was used on `st.container`, never the values.
- **Cost.** A small deviation from $52: every `st.container` carries an empty `theme` message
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

**Option 5: `theme=` on `st.card`, `st.grid`, `st.expander`, and other containers**

- Fewer nesting levels at the call site.
- Several spellings for one capability ($46), and a larger matrix of behavior to specify and
  test. Wrapping in a themed container already works, and a parameter can be added to a
  specific command later if wrapping proves awkward.

## Out of scope

- A page-wide or per-session theme override, and a custom theme-picker story.
- Arbitrary CSS properties, class utilities, selectors, positioning, and animation.
- Every `config.toml` theme option listed as not supported in
  [What a scope can and cannot change](#what-a-scope-can-and-cannot-change): fonts,
  typography sizes and weights, the semantic status palette, the sidebar section, and page
  padding.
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
| Metrics collected | `st.container` `theme` usage only; never theme values. |
| Any security/legal impact? | No raw CSS, selectors, fonts, or remote resources cross the protocol. Values are validated colors, radii, and palettes. |
| Any docs changes needed? | `st.container` docstring and a theming guide section: precedence, accepted color formats and the forms the frontend drops, light and dark, `base`, the chrome a scope re-derives, the `theme=None` difference from charts, and a note that apps are responsible for contrast. Update the `streamlit.typing` module docstring (it says its types are not constructed directly), and the embedded Streamlit skill's `api-reference.md` (public annotation types) and `theme.md`. |
