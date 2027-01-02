# Creating Streamlit themes

Set the app-wide theme in `.streamlit/config.toml` (`st.set_option` rejects theme options at runtime). To restyle one region, pass `theme=` to `st.container` or `st.card` (see [Scoped themes](#scoped-themes)). When several apps share a brand, point each app's `theme.base` at one shared file (or URL) and override per app. Use CLI flags or env vars only for temporary overrides, and use CSS only when the user explicitly asks for it.

Use `streamlit config show` for the full option list and descriptions. Do not invent option names. Set theme options in TOML, flags, or env vars.

- TOML edits apply on the next rerun.
- `fontFaces` additions and updates apply on the next rerun. After you remove the last `fontFaces` entry, refresh the page so old `@font-face` rules clear.
- Restart the server when you newly enable `[server] enableStaticServing` so static font routes register.

## Choose a config shape

| Goal | Use | Start from |
|------|-----|------------|
| Brand many apps the same way | Shared TOML/URL via `theme.base`, per-app overrides in each `config.toml` | Adapt a template into the shared file |
| Single locked look | `[theme]` only (`base = "light"` or `"dark"`) | `shadcn` (light) or `vscode` (dark) |
| User can toggle light/dark | `[theme]` + `[theme.light]` + `[theme.dark]` (define both for full control) | `shadcn-dual` (general), `dense-dashboard` (compact KPI padding), `bi-dashboard` (BI cards and KPIs), or `warm-editorial` (editorial, paper tones) |
| Distinct sidebar | `[theme.sidebar]` and/or `[theme.light.sidebar]` / `[theme.dark.sidebar]` — full contrast set, not only `backgroundColor` | `shadcn-dual` |
| Tighter page / sidebar spacing | `paddingTop` / `paddingBottom` (prefer over `.block-container` CSS) | `dense-dashboard` |

Relative `theme.base` paths resolve from the `streamlit run` working directory, not from `config.toml`.

**Where to put keys:**

- Shared fonts, radii, padding, and border flags on `[theme]` (`showSidebarBorder` is `[theme]`-only; `showWidgetBorder` may also sit on light/dark/sidebar)
- Per-mode colors on `[theme.light]` / `[theme.dark]` (a color on `[theme]` also reaches dark unless overridden — see `shadcn-dual`)
- Sidebar contrast on `[theme.sidebar]` or `[theme.light.sidebar]` / `[theme.dark.sidebar]`
- Chart and dataframe palettes on the section for that mode

## Cheat sheet: common customization intents

Map common polish and brand requests to config keys. For mode and layout choices, use **Choose a config shape** above.

| Intent | Put in `config.toml` | Start from |
|--------|----------------------|------------|
| Brand accent (buttons, links) | `primaryColor`, usually also `linkColor` | Any template; retint primary |
| Page / panel surfaces | `backgroundColor`, `secondaryBackgroundColor`, `textColor`, `borderColor` | `shadcn` / `shadcn-dual` |
| Chart / dataframe brand | `chartCategoricalColors`; sequential/diverging must be exactly 10 colors; `dataframe*` | `dense-dashboard` |
| Fonts, radii, widget borders | `font` / `headingFont` / `codeFont`, `baseRadius`, `showWidgetBorder` | Most templates |
| One region / status card / local palette | Not TOML — `st.container(theme=...)` or `st.card(theme=...)` | [Scoped themes](#scoped-themes) |

Prefer these over CSS. Full detail below; inventory via `streamlit config show`.

## Valid theme sections

| Section | Role |
|---------|------|
| `[theme]` | Root custom theme; shared defaults |
| `[theme.sidebar]` | Sidebar overrides on the active main theme |
| `[theme.light]` / `[theme.dark]` | Main-area overrides for that appearance |
| `[theme.light.sidebar]` / `[theme.dark.sidebar]` | Sidebar overrides for that appearance |

**Invalid:** `[theme.sidebar.light]` (light/dark must come before `.sidebar`).

### `[theme]`-only options

Do not put these under light/dark/sidebar: `base`, `fontFaces` (`[[theme.fontFaces]]`), `baseFontSize`, `baseFontWeight`, `metricValueFontSize`, `metricValueFontWeight`, `showSidebarBorder`.

### Options allowed in all six sections

All other theme keys may be set in any of the six sections:

- Colors and semantic `*Color` / `*BackgroundColor` / `*TextColor`
- Dataframe chrome and chart palettes
- Fonts (`font`, `headingFont`, `headingFontSizes`, `headingFontWeights`, `codeFont*`, `linkUnderline`)
- Radii and `showWidgetBorder`
- `paddingTop` / `paddingBottom`

## How theme config is applied

### Source precedence (highest wins)

Source precedence follows `cli.md`: CLI flags > env vars > script, project, then global `config.toml` > defaults. Values already set in config, environment variables, or CLI flags override a `theme.base` file or URL. Keys that file leaves unset fall back to the built-in light or dark theme.

### CLI and env naming

Prefix `STREAMLIT_`, replace dots with underscores, convert camelCase to SNAKE_CASE, then uppercase:

| Config key | CLI | Env |
|------------|-----|-----|
| `theme.primaryColor` | `--theme.primaryColor=…` | `STREAMLIT_THEME_PRIMARY_COLOR` |
| `theme.base` | `--theme.base=./brand.toml` | `STREAMLIT_THEME_BASE` |
| `theme.sidebar.backgroundColor` | `--theme.sidebar.backgroundColor=…` | `STREAMLIT_THEME_SIDEBAR_BACKGROUND_COLOR` |
| `theme.light.primaryColor` | `--theme.light.primaryColor=…` | `STREAMLIT_THEME_LIGHT_PRIMARY_COLOR` |
| `theme.dark.sidebar.textColor` | `--theme.dark.sidebar.textColor=…` | `STREAMLIT_THEME_DARK_SIDEBAR_TEXT_COLOR` |

Prefer TOML for arrays (chart palettes, heading sizes). Use flags/env for temporary overrides only.

### Section merge order

When `theme.base` is `"light"` / `"dark"`, Streamlit starts from that built-in theme. When `theme.base` is a **file/URL**, that file’s options are loaded first (if the file sets `base`, it must be `"light"` or `"dark"`, not another file; omitted `base` defaults to `"light"`). When `[theme.light]` or `[theme.dark]` is set, each variant starts from its matching built-in theme, and `[theme] base` is ignored for that choice. Color and other keys on `[theme]` still apply to both variants.

Then, for **main** (light mode): `[theme]` → `[theme.light]`.
For **sidebar** (light mode): resolved main → `[theme.sidebar]` → `[theme.light.sidebar]`.
Dark mode uses `[theme.dark]` / `[theme.dark.sidebar]` the same way.

Unset sidebar surfaces depend on whether the resolved main backgrounds still match the built-in light/dark pair:

- **Main backgrounds still match the built-in pair:** the sidebar uses light `#F8F8F7` / `#F1F0EE` or dark `#21201D` / `#2D2B27` (background / secondary background).
- **Either resolved main surface differs from that built-in pair:** unset sidebar background uses the main secondary background, and unset sidebar secondary uses the main background.

Set both sidebar surfaces explicitly when the sidebar should use another custom pair.

**Sidebar headings:**

- `headingFontSizes` start from the sidebar defaults unless a sidebar section sets them.
- `headingFontWeights` follow the normal merge (resolved main, then sidebar sections).
- `[theme]`-only keys are never read from nested tables.

### Appearance toggle rules

- Only `[theme]` (no light/dark sections) **locks** appearance; users cannot toggle in settings.
- `[theme.light]` and/or `[theme.dark]` enable the settings toggle; define **both** for full control of each mode.
- `[theme.sidebar]` alone (no `[theme.light]` / `[theme.dark]` keys) stays one custom theme: the Light/Dark choices go away, and the main area stays on that single theme (the light preset when `base` is unset).
- `[theme.light.sidebar]` or `[theme.dark.sidebar]` with no other light/dark keys still turns the toggle on, because nested sidebars count as light/dark section configs.

## Shared base themes across apps

Host one brand file (path or URL). Each app points `theme.base` at it and overrides as needed.

Put **cross-app brand** keys in that shared file: colors, fonts, radii, borders, chart/dataframe brand palettes, and optional light/dark brand pairs. Keep **app-specific** tweaks in each app’s `config.toml` (for example `paddingTop` / `paddingBottom`, a denser sidebar, or a one-off primary). Do not park a single app’s layout quirks in the shared brand file.

Use approved HTTPS sources for remote `theme.base` and Google Fonts URLs; self-host the theme file or fonts when external disclosure or availability matters.

**`brand-theme.toml`** — `[theme]` is the shared layer and supplies the light colors; `[theme.dark]` overrides those keys in dark mode. A key set only on `[theme]` still applies in dark mode:

```toml
[theme]
base = "light"
primaryColor = "#635bff"
backgroundColor = "#ffffff"
secondaryBackgroundColor = "#f6f8fa"
textColor = "#425466"
font = "Inter:https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&display=swap"

[theme.dark]
primaryColor = "#4f46e5"
backgroundColor = "#0b1220"
secondaryBackgroundColor = "#111827"
textColor = "#e5e7eb"
```

**App** `.streamlit/config.toml` (paths relative to the `streamlit run` cwd):

```toml
[theme]
base = "shared/brand-theme.toml"  # or a URL
primaryColor = "#0969da"          # light only; the file's [theme.dark] still wins in dark

[theme.dark]
primaryColor = "#1f6feb"
```

A shared file may use all valid theme sections. App config, env vars, and CLI flags override it. Prefer `theme.base` over `~/.streamlit/config.toml` when apps deploy separately.

## Options agents often miss

Prefer these over CSS beyond the classic five (`primaryColor`, `backgroundColor`, `secondaryBackgroundColor`, `textColor`, `font`):

- Semantic `*Color` / `*BackgroundColor` / `*TextColor`
- `chartCategoricalColors`, `chartSequentialColors`, `chartDivergingColors` (see [Chart colors](#chart-colors))
- `dataframeHeaderBackgroundColor`, `dataframeHeaderTextColor`, `dataframeBorderColor`
- `baseRadius`, `buttonRadius`, `showWidgetBorder`, and `[theme]`-only `showSidebarBorder`
- Google Fonts URL syntax in `font`, `headingFont`, or `codeFont`
- Self-hosted fonts via `[[theme.fontFaces]]` and `[server] enableStaticServing = true`
- `headingFontSizes` / `headingFontWeights`, `metricValueFontSize` / `metricValueFontWeight`, `linkUnderline`
- A shared `theme.base` file/URL for multi-app brand inheritance
- Dual light/dark sections and sidebars when those shapes fit
- `paddingTop` / `paddingBottom` on main and sidebar (prefer over `.block-container` CSS)

## Color configuration

### Theme colors

```toml
[theme]
primaryColor = "#0969da"           # Buttons, links, active elements
backgroundColor = "#ffffff"        # Main content background
secondaryBackgroundColor = "#f6f8fa"  # Widget backgrounds
textColor = "#1F2328"              # Body text; charts derive axis text and gridlines from it

linkColor = "#0969da"              # Defaults to blueTextColor
codeTextColor = "#1F2328"          # Unset follows body text; greenTextColor when surfaces/primary differ
codeBackgroundColor = "#f6f8fa"    # Built-in default; custom surfaces re-derive if unset
borderColor = "#d0d7de"
```

Built-in themes use fixed border, code, and dataframe colors; changing only textColor, fonts, or radii keeps borders/fills (code text still follows body text). If backgroundColor, secondaryBackgroundColor, or primaryColor differs, unset border, code, and dataframe colors derive from your palette, and unset codeTextColor follows greenTextColor.

`primaryColor` is a fill behind white text (primary buttons) and a text color on the background (active tabs, slider values), so check its contrast for both, in each mode. For a light brand color such as amber or lime, set a darker `primaryColor` and use the bright color in `chartCategoricalColors`.

### Color palette

```toml
[theme]
redColor = "#cf222e"               # Also falling candles and waterfall steps
orangeColor = "#bf8700"
yellowColor = "#dbab09"
greenColor = "#1a7f37"             # Also rising candles and waterfall steps
blueColor = "#0969da"
violetColor = "#8250df"
grayColor = "#57606a"
# Optional overrides (auto-derived if unset):
greenBackgroundColor = "#dafbe1"
greenTextColor = "#116329"
```

### Chart colors

Set chart colors in any of the six sections. An unset main section inherits `[theme]`; an unset sidebar inherits the resolved main palette for that appearance (so a palette on `[theme.dark]` appears in an unset dark sidebar). Categorical and sequential palettes apply to Plotly, Altair, Vega-Lite, and ECharts. Diverging palettes apply to Plotly and Altair/Vega-Lite color scales with a midpoint, and to ECharts `visualMap`s whose `min` and `max` are centered on zero (for example `-1` and `1`) and that set no colors of their own. Sequential and diverging lists must be exactly 10 colors. Default `st.map` markers and solid `st.pydeck_chart` layers that omit a color use `primaryColor` at partial opacity, not these palettes; pass an explicit color to override. With the default `theme="streamlit"`, axis titles and labels, legend titles, and gridlines in Plotly, Altair, Vega-Lite, and ECharts derive from `textColor` (faded text, fainter gridlines), and main chart titles use the full-strength `textColor`. Don't recolor them per chart to match a custom `textColor`; a color set on the chart still wins. For one region's palettes, see [Scoped themes](#scoped-themes).

```toml
[theme]
chartCategoricalColors = ["#0969da", "#1a7f37", "#bf3989", "#8250df", "#cf222e", "#bf8700", "#57606a"]
chartSequentialColors = ["#f0f6fc", "#c8e1ff", "#79c0ff", "#58a6ff", "#388bfd", "#1f6feb", "#1158c7", "#0d419d", "#0a3069", "#04244a"]  # exactly 10
chartDivergingColors = ["#67001f", "#b2182b", "#d6604d", "#f4a582", "#fddbc7", "#d1e5f0", "#92c5de", "#4393c3", "#2166ac", "#053061"]  # exactly 10

[theme.dark]
chartCategoricalColors = ["#58a6ff", "#3fb950", "#db61a2", "#a371f7", "#f85149", "#d29922", "#8b949e"]
```

### Dataframe styling

```toml
[theme]
dataframeBorderColor = "#d0d7de"
dataframeHeaderBackgroundColor = "#1f2937"
dataframeHeaderTextColor = "#ffffff"
```

If unset, header text/icons use a faded `textColor`. Selected-column header text stays white even when `dataframeHeaderTextColor` is set.

## Typography

### Font families

```toml
[theme]
# Pick one `font` value; the commented-out lines are alternatives.
font = "sans-serif"  # or "serif" / "monospace"
# font = "Inter:https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap"
# font = "'IBM Plex Sans':https://fonts.googleapis.com/css2?family=IBM+Plex+Sans:wght@400;500;600&display=swap"
```

### Self-hosting custom fonts

Place files under `static/`, enable `[server] enableStaticServing = true`, and declare `[[theme.fontFaces]]` (`family`, `url`, optional `weight` / `style` / `unicodeRange`). Restart only when you newly enable static serving so routes register. `fontFaces` additions and updates apply on the next rerun; after removing the last entry, refresh the page.

```toml
[[theme.fontFaces]]
family = "CustomFont"
url = "app/static/CustomFont-Regular.woff2"
weight = 400

[theme]
font = "CustomFont"
```

### Heading, code, and metric type

```toml
[theme]
headingFont = "Inter:https://fonts.googleapis.com/css2?family=Inter:wght@600;700&display=swap"
codeFont = "'JetBrains Mono':https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500&display=swap"
baseFontSize = 14                  # px; default 16 ([theme]-only)
baseFontWeight = 400               # [theme]-only
codeFontSize = "0.875rem"
codeFontWeight = 400
headingFontSizes = ["32px", "24px", "20px", "16px", "14px", "12px"]
headingFontWeights = [600, 600, 600, 500, 500, 500]
metricValueFontSize = "2.25rem"    # String with px/rem (or unitless = px); bare numbers are ignored. [theme]-only
metricValueFontWeight = 700        # unset → inherit from parent; [theme]-only
linkUnderline = false
```

## Border and radius

Built-in themes already show widget borders and the sidebar separator unless you set these flags to `false`. Only set them when opting out or overriding a nested section.

```toml
[theme]
baseRadius = "8px"                 # none/small/medium/large/full or px/rem
buttonRadius = "8px"               # defaults to baseRadius
showWidgetBorder = false           # opt out; omit to keep the built-in on default
showSidebarBorder = false          # [theme]-only; omit to keep the built-in on default
```

Radius keywords: `"none"`, `"small"` (0.35rem), `"medium"` (0.5rem), `"large"` (1rem), `"full"` (1.4rem).

## Content padding

Control the gap between Streamlit chrome and the first/last author widgets. Prefer these options over `st.html` / `unsafe_allow_html` CSS that targets `.block-container` or other private layout classes.

Values are quoted strings:

- `"1rem"` or `"16px"` — prefer rem so spacing scales with font size
- `"16"` — a unitless number is pixels (`"1.5"` → `1.5px`)
- `"0"`, `"0rem"`, and `"0px"` — zero is valid
- Unquoted TOML numbers (`paddingTop = 0`) are ignored
- Negatives, `%`, and other CSS units log a warning and fall back to the built-in spacing

`paddingLeft` and `paddingRight` are not recognized. Different `[theme.light]` and `[theme.dark]` values change page height when the user toggles modes.

```toml
[theme]
paddingTop = "1rem"
paddingBottom = "2rem"

[theme.sidebar]
paddingTop = "0.5rem"      # Overrides [theme]; inherits if unset
paddingBottom = "1rem"
```

**Main `paddingTop`:** Gap below visible header chrome. Streamlit adds header height, so `"0"` is flush under the header. Embed options leave a configured value as-is. In a bare embed with no header, a very small value can clip overlay toolbars — leave unset or use a small non-zero gap. Print uses the value alone (no header reservation).

**Sidebar `paddingTop`:** Gap before the first sidebar widget (after nav, or after header/logo when there is no page nav).

**`paddingBottom`:** Replaces the default bottom inset in main or sidebar. Does not affect sticky `st.bottom` content.

## Sidebar customization

Affects sidebar chrome and widgets only (not the main block). `showSidebarBorder` stays on `[theme]`.

```toml
[theme.sidebar]
backgroundColor = "#0f172a"
secondaryBackgroundColor = "#1e293b"
codeBackgroundColor = "#1e293b"
codeTextColor = "#f8fafc"
textColor = "#f8fafc"
borderColor = "#334155"
primaryColor = "#0284c7"
linkColor = "#38bdf8"
```

Per appearance: shared `[theme.sidebar]` plus `[theme.light.sidebar]` / `[theme.dark.sidebar]`. Merge: main → `[theme.sidebar]` → nested sidebar. Unset sidebar backgrounds use Streamlit's default sidebar colors when the main backgrounds still match the built-in pair; otherwise they swap the main `secondaryBackgroundColor` / `backgroundColor` (see [Section merge order](#section-merge-order)).

When the sidebar contrast differs from main, set a full color set (`textColor`, `linkColor`, `borderColor`, `codeTextColor`, secondary/code backgrounds, `primaryColor`)—not only `backgroundColor`.

## Light and dark modes

See [Choose a config shape](#choose-a-config-shape) for locked vs toggle layouts. Add `[theme.*.sidebar]` when sidebars should differ per mode.

`base` is `[theme]`-only. Dual mode uses the merge order above: each variant starts from its matching built-in theme, and `[theme]` color keys still apply to both.

**Per mode, set at least:** `backgroundColor`, `secondaryBackgroundColor`, `textColor`, `primaryColor` (contrast with white button text), `borderColor`, and chart palettes if you use charts.

**Runtime:** `st.context.theme.type` is `"light"` or `"dark"`—use for logos or third-party pieces that ignore theme tokens; keep colors/fonts in config. The value comes from the active theme's background color (CSS does not change it) and can be wrong on the first run of a session and right after a Settings appearance change, until the next rerun.

```python
logo = "logo-light.png" if st.context.theme.type == "dark" else "logo-dark.png"
st.image(logo, alt="Company logo")
```

## Design principles

- **Contrast:** Prefer WCAG AA (~4.5:1) for body text and a primary color that supports white button labels. Brand colors can still win when requested — see [accessibility.md](accessibility.md#theme-override-hazards) for the trade-off tips.
- **Harmony:** Neutral base + one brand accent, or a small semantic set (success/error) alongside primary.
- **Type:** Body 14–16px / 400; clear heading scale; monospace code slightly smaller than body.
- **Layers:** Keep `secondaryBackgroundColor` distinct from `backgroundColor`—slightly darker on a light theme, slightly lighter on a dark theme. Sidebar may match or deliberately contrast.

## Common mistakes

- Nest light/dark before sidebar: `[theme.light.sidebar]`, never `[theme.sidebar.light]`.
- Keep `[theme]`-only keys (`base`, `fontFaces`, `baseFontSize`, …) off light/dark/sidebar tables.
- In a shared brand file, `base` must be `"light"` / `"dark"`, not another TOML path.
- Contrasting sidebars need a full color set, not only `backgroundColor`.
- Locked look = `[theme]` only (set `base` for dark). Keep the settings toggle with `[theme.light]` / `[theme.dark]`.
- Avoid a light `primaryColor` behind white button text, gray body text on white, or a `secondaryBackgroundColor` that matches `backgroundColor`.
- Prefer `paddingTop` / `paddingBottom` over `.block-container` CSS; prefer TOML over CLI/env-only brand colors.
- For `theme=`: snake_case keys, no CSS color keywords or fonts; container/card `theme=None` is not chart `theme=None` (see [Scoped themes](#scoped-themes)).

## Scoped themes

Use `config.toml` for the page brand. Use `theme=` only to restyle **one region** (accent buttons, status cards, local chart palettes). Prefer this over CSS.

APIs: `st.container(theme=...)` and `st.card(theme=...)`. Annotate mappings with `from streamlit.typing import ThemeConfig`. Keys are **snake_case** (`primary_color`, not `primaryColor`).

**Supported keys** (subset of `[theme]`; not fonts, sidebar, or page padding):

- Surfaces / text: `primary_color`, `background_color`, `secondary_background_color`, `text_color`, `link_color`, `link_underline`, `code_text_color`, `code_background_color`, `border_color`
- Dataframe chrome: `dataframe_border_color`, `dataframe_header_background_color`, `dataframe_header_text_color`
- Radii / borders: `base_radius`, `button_radius`, `show_widget_border`
- Chart palettes: `chart_categorical_colors` (1+ colors; Plotly uses the first 10), `chart_sequential_colors` / `chart_diverging_colors` (exactly 10 each)
- Root only: `base` (`"light"` / `"dark"`), nested `light` / `dark` (`ThemeVariantConfig`)

**Color grammar** (narrower than `config.toml`): `#` hex or comma-form `rgb()` / `rgba()` / `hsl()` / `hsla()`. Channels are integers `0–255` for `rgb`; `hsl` uses a unitless hue with `%` saturation/lightness; optional alpha is numeric `0–1` (not `%`). Rejected: CSS keywords (`"green"`), `oklch()`, space-separated `rgb()`, `deg` hues, percent alphas.

**Behavior:**

- Omitted keys inherit from the enclosing theme. `base="light"|"dark"` starts over from the page theme for that mode (or its preset), dropping enclosing scope overrides except typography. Nested `light`/`dark` apply only in that mode; without `base`, the active mode follows the enclosing surface.
- Setting `background_color`, `secondary_background_color`, or `primary_color` re-derives unset border/code/dataframe fills (same idea as page themes). Explicit fills win.
- The surface paints a background when `background_color` or `base` is set (and on `st.card` when `elevated=True`). A container background does not add padding — use `border=True` for an inset look.
- Chart commands that take `theme=` keep `theme="streamlit"` so they pick up the scope; built-in charts inherit automatically. Do not confuse with chart `theme=None`, which turns Streamlit chart theming off. Container/card `theme=None` or `{}` means no override.
- Passing fonts, font sizes/weights, semantic palette keys (`red_color`, `green_color`, …), `sidebar`, or padding keys raises an error. Dialogs and toasts do **not** inherit the caller's scope; to theme a dialog body, put a themed container inside it (`st.toast` has no scoped theme).
- Apps own contrast. Prefer WCAG AA for body text and a `primary_color` that supports white button labels. Don't set a flat `text_color` alone — pair it with `background_color`, or put both in `light` and `dark` sections.
- Theme a card with `st.card(..., theme=...)` — don't wrap it in `st.container(theme=...)` only for color (that can break stretch alignment). Match raised KPI tiles with `st.metric(..., elevated=True)` next to elevated cards (not nested inside them).

```python
from streamlit.typing import ThemeConfig

accent: ThemeConfig = {"primary_color": "#15803D"}
with st.container(theme=accent, horizontal=True):
    st.button("Approve", type="primary", width="content")
    st.button("Reject", width="content")

with st.card(
    "Healthy",
    elevated=True,
    theme={
        "primary_color": "#15803D",
        "chart_categorical_colors": ["#15803D", "#F59E0B"],
    },
):
    st.metric("Uptime", "99.9%")
    st.bar_chart(region_df, alt="Incidents by region")
```

## IMPORTANT: No custom CSS unless explicitly requested

Do **not** use `st.markdown(..., unsafe_allow_html=True)` or `st.html()` with `<style>` for colors, fonts, branding, or page spacing (including `.block-container` padding) unless the user explicitly asks for CSS. Use `config.toml` for the page, or [Scoped themes](#scoped-themes) for one region.

If they ask for CSS, give the widget a `key=` and target the `.st-key-<key>` class it generates from `st.html`, never private Streamlit class names. Elements without a `key` parameter, such as `st.markdown` or `st.metric`, raise a `TypeError` when given one; wrap them in `st.container(key=...)` and target its class. For a widget:

```python
st.button("Submit", key="submit")  # Generates: .st-key-submit
st.html("<style>.st-key-submit button { background: #15803d; color: #fff; }</style>")
```

## Development workflow

Most options hot-reload on save + rerun. `fontFaces` additions/updates apply on the next rerun; after removing the last entry, refresh. Restart when newly enabling `[server] enableStaticServing`. Verify with buttons, forms, dataframes, code, charts, sidebar, and (if dual-mode) the appearance toggle. Inspect: `streamlit config show`.

## Theme templates

Copy from `assets/templates/themes/configs/` into `.streamlit/config.toml`, or adapt into a shared brand file via `theme.base`. See `assets/templates/themes/README.md` for picker defaults; use dual mode only when the appearance toggle should stay available.

| Theme | Mode | Primary | Notes |
|-------|------|---------|-------|
| **shadcn-dual** | Light + dark | `#18181B` / `#71717A` | Default dual-mode + sidebars (Inter, JetBrains Mono) |
| **dense-dashboard** | Light + dark | `#1D4ED8` / `#2563EB` | Compact padding for KPI layouts |
| **bi-dashboard** | Light + dark | `#5B5BD6` / `#5E5CE6` | BI cards, Geist fonts, color-blind-checked palettes |
| **warm-editorial** | Light + dark | `#C2410C` / `#C8501E` | Paper tones, Instrument Sans / Fraunces |

Locked single-mode starters (`shadcn`, `vscode`, `dracula`, `fluent`, `jupyter`, `material-ui`, `minimal`, `nord`, `one-dark-pro`, `solarized-light`, `ubuntu`, `financial-dashboard`) are in `assets/templates/themes/README.md`. To keep the appearance toggle with a locked template, split it into `[theme.light]` / `[theme.dark]` following `shadcn-dual.toml`.

## References

- `cli.md` — Precedence, CLI, environment variables; `design.md` — Icons, badges, spacing; `ccv2-theme-css-variables.md` — `--st-*` for CCv2
- [Theming overview](https://docs.streamlit.io/develop/concepts/configuration/theming), [colors and borders](https://docs.streamlit.io/develop/concepts/configuration/theming-customize-colors-and-borders), [fonts](https://docs.streamlit.io/develop/concepts/configuration/theming-customize-fonts)
- [config.toml reference](https://docs.streamlit.io/develop/api-reference/configuration/config.toml) · [st.context](https://docs.streamlit.io/develop/api-reference/caching-and-state/st.context)
