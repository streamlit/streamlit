
# Streamlit dashboards

Compose metrics, charts, and data into clean dashboard layouts.

The layout examples on this page use built-in charts for brevity. Draw a real dashboard's charts with `st.echarts_chart` (see [Choosing charts for a dashboard](#choosing-charts-for-a-dashboard)); the same layouts work unchanged.

## Cards with borders

For a card with a title, use [`st.card`](#titled-cards), which is bordered by default. For untitled cards, use `border=True`. It's supported on `st.container`, `st.metric`, `st.columns`, `st.grid`, and `st.form`.

```python
# Untitled container card
with st.container(border=True):
    st.line_chart(sales_data, alt="Sales over time")

# Metric card
st.metric("Revenue", "$1.2M", "+12%", border=True)

# Column cards
for col in st.columns(3, border=True):
    with col:
        st.metric("Users", "1.2k")
```

## Titled cards

Use `st.card` for a titled card. Its header shows the label with an optional icon, caption, and help tooltip. Cards stretch to the height of their row by default, so cards side by side line up:

```python
with st.card("Monthly trends", icon=":material/trending_up:", caption="Last 12 months"):
    st.line_chart(data, alt="Monthly trends over time")
```

- Give sibling cards the same header fields. A missing caption takes no space, so a card without one starts its body higher than a sibling that has a caption.
- Cards stacked in a column shorter than its neighbor stretch by default and split the extra height between them. Pass `height="content"` to keep them at their content height, for example a column of filter cards next to a chart.
- Keep labels to about 30 characters. The label is one line and ends in an ellipsis when it doesn't fit. Put longer text in `caption` or `help`.
- Pass `elevated=True` for a card with a drop shadow instead of an outline, and `border=False` for a card nested in another card or in `st.grid(border=True)`. Scrolling parents with a fixed `height` clip elevated shadows — keep those cards outlined.
- Use `st.container(border=True)` for an untitled group and `st.metric(..., border=True)` for a single number. Next to elevated cards, use `st.metric(..., elevated=True)` so the KPI tiles match.
- Restyle a status or accent card with `theme=` (snake_case keys); see [Scoped themes](theme.md#scoped-themes). Don't wrap `st.card` in a themed container only for color.
- A card label names the card; it isn't a page heading. Keep `st.subheader` for section headings above a group of cards.

## Card headers and menus

Put title-row controls on `card.header_extras`, the right-aligned slot on `st.card`. Button-like widgets there default to `size="small"`. Use `label_visibility="collapsed"` for labeled widgets in the slot, and move denser controls into an `st.popover` when the card is narrow. Mark certified cards in the label, and put secondary actions in a ⋮ menu instead of more buttons:

```python
with st.card(
    "MRR by plan :green-badge[:material/verified:]",
    icon=":material/area_chart:",
    caption="Monthly recurring revenue",
    help="What's measured",
) as card:
    view = card.header_extras.segmented_control(
        "View",
        ["$", "%"],
        default="$",
        required=True,
        label_visibility="collapsed",
    )
    action = card.header_extras.menu_button(
        ":material/more_vert:",
        [":material/menu_book: What's measured"],
        type="tertiary",
        help="More options",
    )
    if action:
        definition_drawer("mrr_by_plan")  # An @st.dialog(..., position="right")
    st.line_chart(mrr_by_plan(view), alt="MRR by plan")
```

- A label that is only one of the following icons makes an icon-only trigger without a chevron. Screen readers announce its purpose, not the icon name:
  - `:material/more_vert:` or `:material/more_horiz:`: "More options"
  - `:material/menu:`: "Menu"
- `st.menu_button` returns the picked option only on the rerun it triggers. To toggle a chart option from the menu, flip a Session State flag in its `on_click` callback, so the card already reads the new value when it redraws.
- Show definitions and record details in a side drawer, `@st.dialog(..., position="right")`, and the query behind a section in `st.popover("SQL", icon=":material/data_object:")` with `st.code(sql, language="sql")`. In a `@st.fragment(parallel=True)`, open the drawer from the trigger's callback, or only on the rerun a click triggers as the menu above does. Calling the dialog function while the full-app run executes the fragment in parallel raises.
- For a certified KPI, add `:green[:material/verified:]` to the `st.metric` label and its definition to `help`.

## KPI rows

Use horizontal containers for responsive metric rows. Prefer `border=True` for outlined tiles; use `elevated=True` when the surrounding cards are elevated:

```python
with st.container(horizontal=True):
    st.metric("Revenue", "$1.2M", "-7%", border=True)
    st.metric("Users", "762k", "+12%", border=True)
    st.metric("Orders", "1.4k", "+5%", border=True)

# Match elevated cards on the same dashboard
with st.container(horizontal=True):
    st.metric("ARR", "$4.2M", "+8%", elevated=True)
    st.metric("Active users", "12.4k", "+3%", elevated=True)
```

A horizontal container sizes each metric to its content and wraps metrics that don't fit onto the next line. Prefer it for up to about five metrics that all have the same parts (every metric has a `delta`, or none does; the same for `chart_data`). With more, the cards get narrow, and when the row wraps, the cards on the last line are much wider than the rest.

Use `st.grid` when cards need a fixed layout: equal-width columns that line up across rows. The grid drops a column whenever the columns would get narrower than `min_column_width`, and `grid.cell()` lets a card span columns. It fits metrics with different parts and card walls with several rows. Keep each metric's own `border=True` rather than the grid's cell borders, and pass `height="stretch"` so every card in a row is as tall as the tallest one:

```python
# A pixel row height also gives every row the same height.
with st.grid(4, row_height=160, gap="medium"):
    st.metric("Revenue", "$1.2M", "-7%", border=True, height="stretch")
    st.metric("Users", "762k", "+12%", border=True, height="stretch")
    st.metric("Orders", "1.4k", border=True, height="stretch")
    st.metric("Conversion", "3.2%", "+0.1%", border=True, height="stretch")
```

The default `min_column_width` (about 200px) fits most metrics. A metric that's too narrow cuts off its value, not only its label, so raise the width for long values, or shorten them and put units in the label or `help`.

For a side-by-side comparison of `st.columns`, `st.grid`, and horizontal containers, see "Side by side: columns vs grid vs horizontal container" in `layouts.md`.

## Zero deltas

By default, Streamlit shows a delta in gray without an arrow when it is a numeric zero or a string that contains a `0` and no other digits, like `"+0.0%"`. Keep qualifier text such as `"vs. Q3"` in `delta_description`, because a nonzero digit anywhere in the delta string, like the 3 in `"Q3"`, gives the delta a color and an arrow:

```python
st.metric("Orders", "1.4k", "+0.0%", delta_description="vs. Q3", border=True)
```

## Metrics with sparklines

Add trend context with `chart_data`:

```python
weekly_values = [700, 720, 715, 740, 762, 755, 780]

st.metric(
    "Active Users",
    "780k",
    "+3.2%",
    border=True,
    chart_data=weekly_values,
    chart_type="line",  # or "bar" or "area"
)
```

Sparklines show y-values only—use for evenly-spaced data like daily/weekly snapshots.

## Dashboard layout

Combine cards into a dashboard:

```python
# KPI row
with st.container(horizontal=True):
    st.metric("Revenue", "$1.2M", "-7%", border=True, chart_data=rev_trend)
    st.metric("Users", "762k", "+12%", border=True, chart_data=user_trend)
    st.metric(
        "Orders", "1.4k", "+5%", border=True, chart_data=order_trend, chart_type="bar"
    )

# Charts row
col1, col2 = st.columns(2)
with col1.card("Revenue by region"):
    st.bar_chart(region_data, x="region", y="revenue", alt="Revenue by region")

with col2.card("Monthly trend"):
    st.line_chart(monthly_data, x="month", y="value", alt="Monthly trend")

# Data table
with st.card("Recent orders"):
    st.dataframe(orders_df, hide_index=True, alt="Recent orders")
```

## Choosing charts for a dashboard

Use `st.echarts_chart` for every chart on a dashboard (see [charts.md](charts.md)). Filter changes animate from the old values to the new ones, a `dataZoom` component adds a zoom slider, gauges and funnels match the line and bar charts, and dense series stay fast.

- Add an `st.altair_chart` only for a chart that needs a Vega-Lite-only feature, such as faceting into small multiples.
- Metric sparklines (`chart_data`) and dataframe chart columns work next to ECharts.

```python
st.echarts_chart(
    {
        "tooltip": {"trigger": "axis", "valueFormatter": "dollar"},
        "dataset": {"source": daily_revenue},  # Columns: date, revenue
        "xAxis": {"type": "time"},
        "yAxis": {"type": "value"},
        "dataZoom": [{"type": "inside"}, {"type": "slider"}],
        "series": [{"type": "line", "showSymbol": False}],
    },
    alt="Daily revenue, rising since March",
)
```

## Layout-first loading with parallel fragments + skeletons

When a dashboard has multiple cards with slow data loads (queries or API calls), load the layout first: the cheap parts (titles, filters, card frames) paint right away, a skeleton holds each slow card body at its final size, and the bodies fill in as their data arrives. Combine `@st.fragment(parallel=True)` with `st.skeleton`: the fragments load concurrently on a full app rerun, so the dashboard fills in card-by-card instead of blocking on the slowest query.

```python
@st.cache_data(ttl="15m")
def load_revenue(): ...  # Slow query / API call


@st.cache_data(ttl="15m")
def load_orders(): ...  # Another slow query / API call


@st.fragment(parallel=True)
def revenue_body():
    data = load_revenue()
    st.bar_chart(data, x="region", y="revenue", height=260, alt="Revenue by region")


@st.fragment(parallel=True)
def orders_body():
    data = load_orders()
    st.dataframe(data, height=260, hide_index=True, alt="Recent orders")


col1, col2 = st.columns(2)
with col1.card("Revenue by region"):  # Drawn by the main script
    with st.skeleton(height=260):  # Holds the slot until the chart arrives
        revenue_body()
with col2.card("Recent orders"):
    with st.skeleton(height=260):
        orders_body()
```

Draw each card's frame and title in the main script, and call its parallel fragment inside `with st.skeleton(height=...)`. The main script sends every card's title and skeleton with the layout, so each card has its final size while the queries run. The fragment's first visible element replaces the skeleton, so draw that element first. On reruns that hit the cache, each chart updates in place without a skeleton; on a cache miss, the skeleton covers the old chart at its size after half a second. A cached function's custom `show_spinner` text appears on the skeleton.

A fragment's own rerun, such as a `run_every` refresh or a widget interaction inside the fragment, runs only the fragment body. It never re-enters the block around the call, so Streamlit fades the old content as stale until the rerun finishes. If those reruns can be slow, wrap the body's content in a second `with st.skeleton()`:

```python
def load_live_orders(): ...  # Slow query that every refresh runs again


@st.fragment(parallel=True, run_every="15s")
def live_orders():
    with st.skeleton():  # Covers the fragment's own refreshes
        st.bar_chart(load_live_orders(), height=340, alt="Orders per minute")


with st.card("Live orders"):
    with st.skeleton(height=340):  # Sizes the first load
        live_orders()
```

Each block covers the runs that enter it, and the inner skeleton doesn't end the outer one. The inner block needs no height when it's the body's first element: on a full-app run, the outer skeleton covers it, and on the fragment's own rerun, the previous content keeps its size under the skeleton.

To let users pause a live section, draw a toggle before the fragment's definition and set `run_every=None` while paused. The toggle is outside the fragment, so changing it reruns the app and updates the timer:

```python
live = st.toggle("Live", value=True)


@st.fragment(parallel=True, run_every="15s" if live else None)
def live_orders(): ...
```

A card with its own controls must draw them inside the fragment, so it draws its frame, title, and controls there, followed by `with st.skeleton(height=...)` around the slow part. A skeleton around the call can't hold this card's slot, because the visible controls end it at once. The card paints when its fragment runs, and the inner block also shows on the first load, so it needs the content's height, as in the `dashboard-metrics` chart cards.

To keep the layout stable:

- Give each skeleton the content's height: pass the same `height` to the skeleton and the chart, table, or metric, or use `height="stretch"` in a parent with a bounded height. If the element has no `height` parameter, give the skeleton the height the element renders at. An inner block that is the fragment body's first element needs none.
- To size a dataframe and its skeleton to `n` rows, use `height=35 * (max(n, 1) + 1) + 2`; an empty table still takes one row. Rows and the header are 35px each at the default 16px `baseFontSize` and scale with it (31px at 14px). `row_height` changes only the rows, not the header.
- Put the content inside the `with st.skeleton()` block, not after it, and draw the slow element first: any visible element, even a caption, ends the skeleton.
- Give stateful elements a `key`, so a rerun updates them in place and they keep their scroll and selection.
- Inside a skeleton, Streamlit hides a cached function's default spinner, so `show_spinner=False` isn't needed. Pass `show_spinner="..."` to label the skeleton during slow loads.

Cache the loaders (`@st.cache_data`) so cards render instantly on later reruns. Cards don't each need their own data source: if several cards call the same cached function with the same arguments, the cache's per-key lock runs it once and they share that one result. When you *can* split the work into independent queries, prefer that—parallel fragments overlap independent loads so the dashboard finishes in about the time of the slowest one. See `performance.md` for more on parallel fragments and caching.

When cards depend on each other, such as a chart selection that filters a table, they can't be independent fragments. Paint the layout first anyway: draw each card's frame, header, and a standalone `st.skeleton()` placeholder, then load the data once and fill each placeholder. On reruns, a placeholder keeps its previous content until the new content arrives, and the skeleton covers it only after half a second. The load runs outside any skeleton block, so a cached loader's spinner would show as its own element: cache it with `show_spinner=False`.

```python
with st.card("Accounts"):
    table_slot = st.skeleton(height=400)  # Drawn before any data loads

accounts = load_accounts()
table_slot.dataframe(accounts, height=400, alt="Customer accounts")
```

Or draw both cards in one `@st.fragment(parallel=True)` inside one `st.skeleton`, as `dashboard-revenue` does for its industry donut and accounts table. A selection then reruns only that fragment.

Put a control that must stay responsive during a slow load in the main script, not inside a card's fragment. When one card is much slower than the rest, a control *inside* a fragment stays queued behind the in-progress run until that slow card finishes, whereas a main-script widget reruns the whole script, preempts the run, and refreshes every card together. When cards load in a similar time this doesn't matter and per-card controls are fine.

## Global filters

Put the page's filters in a toolbar under the title, or in the sidebar (`with st.sidebar:`) when there are many. Bind them to the URL with `bind="query-params"` so every view can be shared, and keep secondary filters in a popover:

```python
def reset_filters() -> None:
    # Assigning keys in a callback resets bound widgets and their URL parameters.
    st.session_state.period = "12M"
    st.session_state.regions = []


with st.container(horizontal=True, vertical_alignment="center"):
    st.title("Revenue overview", icon=":material/insights:", anchor=False)
    st.button(
        "Reset", icon=":material/restart_alt:", type="tertiary", on_click=reset_filters
    )

with st.container(horizontal=True, vertical_alignment="center"):
    period = st.segmented_control(
        "Period",
        ["3M", "6M", "12M"],
        default="12M",
        required=True,
        key="period",
        bind="query-params",
        label_visibility="collapsed",
    )
    with st.popover("Filters", icon=":material/tune:", size="medium"):
        regions = st.pills(
            "Regions",
            REGIONS,
            selection_mode="multi",
            key="regions",
            bind="query-params",
        )
```

- Bind only filters that are safe to share: bound values appear in links and browser history. Keep sensitive values, such as account IDs or customer emails, out of the URL, and use `persist_state` to keep them across pages.
- Standard buttons and popovers are 2.5rem tall; segmented controls and pills are 2rem. Pass `size="medium"` to the popover and any buttons in the toolbar so the whole row shares one height.
- Treat an empty multi-select filter as "all", and summarize the active filters, for example in a caption under the title, so a closed popover doesn't hide them.
- If that caption is a placeholder above the filters, fill it before any slow work. Every rerun clears `st.empty()`, so the content below jumps up until the caption returns. If the caption needs loaded data, use `st.skeleton(height=...)` instead, which keeps the previous caption until the new one arrives.
- In a multipage app, draw the toolbar in the entrypoint before `page.run()`, so every page shares it.

## Theme and polish

When the user wants a branded or dense KPI look, pair the dashboard with a theme — do not inject CSS for colors or `.block-container` padding.

- Copy `assets/templates/themes/configs/dense-dashboard.toml` (compact `paddingTop`/`paddingBottom` + light/dark toggle) or `bi-dashboard.toml` (indigo, Geist fonts, compact bold metric values) into the app’s `.streamlit/config.toml`, or point `theme.base` at a shared brand file
- Set chart and dataframe brand colors in config (`chartCategoricalColors`, `dataframe*`), not as one-off per-chart hardcodes
- Start with the cheat sheet and Content padding in `theme.md`

`dashboard-metrics` ships a copy of `dense-dashboard`, and `dashboard-revenue` a copy of `bi-dashboard`.

## Dashboard templates

Ready-to-use dashboard templates are available in `assets/templates/apps/`:

| Template | Features |
|----------|----------|
| `dashboard-revenue` | Revenue BI dashboard: filter toolbar bound to the URL, certified KPIs, `st.card` panels with ⋮ menus in `header_extras` and definition drawers, SQL popover, ECharts annotations and forecast, donut-to-table drill-down with a record drawer, parallel fragments with skeletons |
| `dashboard-metrics` | Bordered `st.metric` KPI row with sparklines and skeletons drawn by the main script, `@st.fragment(parallel=True)` `st.card` panels with `st.skeleton`, a chart/table toggle and filters popover in `header_extras`, ECharts time series with zoom sliders, a category breakdown that morphs between lines and stacked bars, date filtering, reset callback |
| `dashboard-companies` | Company leaderboard with a filter toolbar bound to the URL, sparkline and badge columns, a `ButtonColumn` that opens a company drawer, custom cache spinner |
| `dashboard-feature-usage` | API endpoint usage analytics with a category control bound to the URL, starter kits, `st.card` panels, ECharts time series with a normalization toggle, conditional "Raw data" expander |
| `dashboard-seattle-weather` | Exploratory weather data visualization: an `st.grid` of metrics from a spec loop, year pills bound to the URL, ECharts range bars, donut, lines, and stacked bars |
| `dashboard-stock-peers` | Stock peer comparison on the bundled Vega stocks dataset, with ECharts time series and URL-bound ticker and horizon filters |
| `dashboard-background-report` | Slow query in a `@st.fragment(parallel=True)` with a URL-bound region filter in the main script, so the page stays responsive while the report loads; layout-first loading with skeletons drawn by the main script and the report's spinner text on its skeleton |

Each template uses synthetic data that can be replaced with real queries. See `assets/templates/apps/README.md` for setup instructions.

## References

- `theme.md` — Config theming, dense padding, chart palettes (cheat sheet first)
- `layouts.md` — Columns, containers, grids, tabs, dialogs
- `charts.md` — Choosing chart commands, consistent charts, chart selections
- `data-display.md` — Dataframes, column configuration, metric sparklines
- `performance.md` — Caching and fragments for heavy dashboards
- [st.container](https://docs.streamlit.io/develop/api-reference/layout/st.container)
- [st.card](https://docs.streamlit.io/develop/api-reference/layout/st.card)
- [st.metric](https://docs.streamlit.io/develop/api-reference/data/st.metric)
- [st.columns](https://docs.streamlit.io/develop/api-reference/layout/st.columns)
- [st.grid](https://docs.streamlit.io/develop/api-reference/layout/st.grid)
