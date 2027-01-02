# Streamlit App Templates

This directory contains ready-to-use data app templates for Streamlit: forecasting apps, workflow apps, chat and agent apps, and dashboards. Each template demonstrates best practices with modern UI patterns, and draws its charts with `st.echarts_chart`, the recommended chart command. Templates keep bordered metrics/cards by default; for raised surfaces use `elevated=True` on cards and matching metrics, and for regional color use `theme=` on `st.container` / `st.card` (see the skill's [Scoped themes](../../../references/theme.md#scoped-themes)).

For full project scaffolding (`pyproject.toml` with `uv`, Ruff, `ty`, `pytest`, `.gitignore`, and `AGENTS.md`), start from `../project-starter/` (works for both multipage and single-page apps) and drop in any app template here plus a theme from `../themes/configs/`. See `../README.md` for details.

## Available Templates

### Forecasting, Workflow, and Agent Apps

Simplified versions of the official [forecasting app](https://forecasting-app-demo.streamlit.app/), [workflow app](https://workflow-app-demo.streamlit.app/), and [agent app](https://agent-app-demo.streamlit.app/) demos, with synthetic data:

| Template | Description | Key Features |
|----------|-------------|--------------|
| **compute-demand-simulator** | What-if demand and pricing simulator: every lever change reruns a Monte Carlo forecast | Sidebar levers bound to the URL with a reset callback, a cached simulation keyed by a frozen dataclass, `st.metric` cards vs. the plan with sparklines, ECharts fan chart (50% / 80% ranges) and tornado chart in parallel fragments with `st.skeleton`, scenarios saved from an `@st.dialog` form and loaded back with a `ButtonColumn`. `model.py` holds the simulation |
| **act-review-queue** | Review queue for purchase orders an AI agent proposes | `st.data_editor` with editable quantity, decision, and note columns, drafts in Session State that survive filters, server-side validation before writeback through `st.connection` (SQLite via SQLAlchemy) with an audit log, bulk "accept low-risk", a review drawer (`@st.dialog(position="right")`) with the agent's reasoning as `st.status(type="step")` steps, URL-bound filters and live search. `store.py` holds the data access, `review.py` the drafts and drawer |
| **chat-analyst** | Chat analyst that shows its steps while it answers questions about revenue | Conversations in Session State with recent chats in the sidebar (tertiary buttons with `wrap=False` in `st.container(gap=None)`), suggestion and follow-up `st.pills`, a "Thought for N seconds" `st.status(type="compact")` over `type="step"` tool calls with `:shimmer[...]` labels, `st.write_stream(cursor=...)`, an ECharts chart redrawn from history, `st.feedback` on every answer, and `st.chat_input(submit_mode="stop")` with a retry for stopped runs. `agent.py` holds the scripted agent to replace with your model |

### Public Demo Templates

These templates are based on official Streamlit demo apps and work out of the box:

| Template | Description | Key Features |
|----------|-------------|--------------|
| **dashboard-seattle-weather** | Weather data exploration dashboard | `st.grid` of bordered `st.metric`s built from a spec loop (`format`, `delta_description`, `icon`), year `st.pills` bound to the URL, `st.echarts_chart` year comparison (stacked range bars, donut, lines, and 100% stacked bars) with matching chart heights |
| **dashboard-stock-peers** | Stock peer analysis on the Vega stocks dataset (monthly prices, 2000-2010, no network needed) | `st.multiselect` and required horizon `st.pills` bound to the URL, normalized `st.echarts_chart` lines with a zoom slider, percent-formatted best and worst metrics, peer average calculation |

### Analytics Dashboard Templates

These templates demonstrate common dashboard patterns with synthetic data. Their loaders sleep for `SIMULATED_LATENCY_S` (or a template-specific delay) so the loading patterns show; set it to 0, or drop the sleep, when you replace the data generation functions with your actual data sources:

| Template | Description | Key Features |
|----------|-------------|--------------|
| **dashboard-revenue** | Revenue BI dashboard with certified metrics | Filter toolbar bound to the URL (`bind="query-params"`), certified KPI metrics, `st.card` panels with certified labels and ⋮ `st.menu_button` menus in `header_extras` that open the "What's measured" drawer or toggle the forecast, section SQL popover, ECharts milestone annotations and forecast range, donut-to-table drill-down with a `ButtonColumn` account drawer, layout-first loading with parallel fragments, `bi-dashboard` theme |
| **dashboard-metrics** | Core metrics dashboard with KPIs | `st.metric` KPI row with sparklines and skeletons drawn by the main script, `@st.fragment(parallel=True)` `st.card` panels with `st.skeleton`, `st.echarts_chart` line/area/bar/point charts with `dataZoom`, a category breakdown (pivot to one series per category, line/stacked bar toggle, share view), chart/table toggle and `st.popover` filters in each card's `header_extras`, reset callback, TIME_RANGES (1M/6M/1Y/QTD/YTD/All) |
| **dashboard-feature-usage** | API endpoint usage analytics | Category `st.segmented_control` bound to the URL, starter kits, main-script `st.card` headers whose bodies load in `@st.fragment(parallel=True)` inside `st.skeleton`, `st.metric` with `format=`, `st.echarts_chart` lines from a pivoted dataframe with a normalization toggle, rolling averages, conditional "Raw data" expander (`on_change="rerun"`) in its own fragment |
| **dashboard-companies** | Company leaderboard with drill-down | Filter toolbar bound to the URL, leaderboard with sparkline and colored badge columns that loads inside `st.skeleton` at its final height, `ButtonColumn` that opens a company drawer (`@st.dialog(position="right")`) with `st.echarts_chart` usage charts, custom cache spinner |
| **dashboard-background-report** | Responsive page with a slow background report | Slow query in `@st.fragment(parallel=True)`, URL-bound region filter in the main script that stays responsive, `@st.cache_data(refresh_mode="background")`, layout-first loading with `st.skeleton` drawn by the main script, the report's `show_spinner` text on its skeleton, `st.echarts_chart` throughput line, formatted report columns |

## Quick Start

### Run a Template Locally

```bash
# Navigate to a template directory
cd assets/templates/apps/dashboard-metrics

# Sync dependencies from pyproject.toml
uv sync

# Run the app
uv run streamlit run streamlit_app.py
```

## Template Structure

Each template follows this structure:

```
{template-name}/
├── streamlit_app.py    # Main application code
└── pyproject.toml      # Dependencies and metadata
```

`compute-demand-simulator` adds `model.py` and ships a copy of `warm-editorial`, `act-review-queue` adds `store.py` and `review.py`, and `chat-analyst` adds `agent.py`; copy the whole folder. `act-review-queue` creates `review_queue.db` in the working directory on first run.

`dashboard-metrics` also ships `.streamlit/config.toml` (a copy of `dense-dashboard`) and splits its code into `streamlit_app.py` (the page), `charts.py` (time filtering, alt text, and ECharts options), and `data.py` (synthetic data and cached loaders). `dashboard-revenue` ships a copy of `bi-dashboard` and splits its code into `streamlit_app.py` (the page), `components.py` (card menus and drawers), `charts.py`, and `data.py`.

## Canonical Patterns

When creating new templates or adapting existing ones, follow these patterns for consistency.

### Page Configuration

Set page config near the top of the script, with `layout="wide"` and a Material icon:

```python
st.set_page_config(
    page_title="My dashboard",
    page_icon=":material/monitoring:",
    layout="wide",
)
```

### Constants

Use these standard constant names:

```python
TIME_RANGES = ["1M", "6M", "1Y", "QTD", "YTD", "All"]
CHART_HEIGHT = 300  # Standard chart height in pixels
```

### Time Range Filtering

All dashboard templates that support time filtering use the same `filter_by_time_range` function:

```python
def filter_by_time_range(df: pd.DataFrame, x_col: str, time_range: str) -> pd.DataFrame:
    """Keep rows inside ``time_range`` (``1M``, ``6M``, ``1Y``, ``QTD``, ``YTD``, or ``All``).

    Any other label returns ``df`` unchanged.
    """
    if time_range == "All" or df.empty:
        return df

    df = df.copy()
    df[x_col] = pd.to_datetime(df[x_col])
    max_date = df[x_col].max()

    if time_range == "1M":
        min_date = max_date - timedelta(days=30)
    elif time_range == "6M":
        min_date = max_date - timedelta(days=180)
    elif time_range == "1Y":
        min_date = max_date - timedelta(days=365)
    elif time_range == "QTD":
        quarter_month = ((max_date.month - 1) // 3) * 3 + 1
        min_date = pd.Timestamp(date(max_date.year, quarter_month, 1))
    elif time_range == "YTD":
        min_date = pd.Timestamp(date(max_date.year, 1, 1))
    else:
        return df

    filtered: pd.DataFrame = df[df[x_col] >= min_date]
    return filtered
```

### Popover Filters

Compact filter controls using `st.popover`:

```python
with st.popover("Filters", icon=":material/tune:", type="tertiary"):
    line_options = st.pills("Lines", ["Daily", "7-day MA"], selection_mode="multi")
    time_range = st.segmented_control(
        "Time range", TIME_RANGES, default="All", required=True, key="time_range"
    )
```

`required=True` keeps a single-select control from returning `None`, so no fallback is needed.

### Page Header with Reset Button

```python
def reset_filters() -> None:
    # Assigning keys in a callback resets keyed and URL-bound widgets.
    st.session_state.time_range = "All"


with st.container(horizontal=True, vertical_alignment="center"):
    st.title("My dashboard", icon=":material/monitoring:", anchor=False)
    st.button(
        "Reset", icon=":material/restart_alt:", type="tertiary", on_click=reset_filters
    )
```

### Independent and parallel card updates with @st.fragment

Wrap each card in `@st.fragment` so widget interactions rerun only that card,
not the whole page. If a dashboard has multiple cards with independent,
compute-intensive data loads, add `parallel=True` so those cards run
concurrently on a full app rerun. Load the page layout first: draw each card's
frame and title in the main script, and call its fragment inside
`with st.skeleton(height=...)`. Every card then has its final size from the
first paint, and the fragment's first element replaces its skeleton:

```python
@st.fragment(parallel=True)
def metric_body(metric_name: str):
    data = load_metric(metric_name)  # Cached; runs on a worker alongside other cards
    st.echarts_chart(
        {
            "dataset": {"source": data},  # Columns: date, value
            "tooltip": {"trigger": "axis"},
            "xAxis": {"type": "time"},
            "yAxis": {"type": "value"},
            "series": [{"type": "line", "showSymbol": False}],
        },
        height=300,
        alt=f"{metric_name} over time",
    )


with st.card("Revenue"):  # Drawn by the main script
    with st.skeleton(height=300):  # Holds the chart's slot until it arrives
        metric_body("revenue")
```

The skeleton around the call covers only full-app runs. If the fragment's own
reruns, such as a `run_every` refresh or a widget interaction inside it, can be
slow, add a second `with st.skeleton()` inside the fragment around the slow part.
It needs no height when it's the fragment body's first element. To let a card's
controls rerun only its own fragment by default, the fragment creates the
`st.card`, puts the controls in `header_extras`, and gives the inner skeleton the
chart's height, as the `dashboard-metrics` chart cards do. On a cached rerun the chart
updates in place without a skeleton; on a cache miss, the skeleton covers the
old chart at its size after half a second.

Keep `st.dialog` / `st.switch_page` out of parallel fragments — gate those
behind a widget interaction instead, where the fragment reruns sequentially.
A parallel fragment cannot write to `st.sidebar`, `st.bottom`, or other
containers created outside it, even from inside the fragment function.

### Data Loading with Caching

Cache the expensive load. One limit (`ttl`, `max_entries`, or `max_size` on
`st.cache_data`) is usually enough. By default, don't add `max_entries` to a
cached function that already sets `ttl`; combine limits only when they address
different risks, such as high-cardinality arguments growing within a long
`ttl`. Use `ttl` to keep data fresh,
`refresh_mode="background"` to serve an expired entry at once while it
recomputes off-thread, and `max_entries` when the workload gives a practical
entry-count bound. For `st.cache_data`, use `max_size` only when the user
provides a byte budget or deployment memory constraints and the intended
allocation across caches determines a per-cache budget. It limits serialized
bytes for one decorated function, not total process memory. Don't guess it from
source dataset size, representative or example values, or arbitrary constants;
ask the user when the memory budget is unknown. Use a custom spinner message
for loaders that run directly in the page. Inside `with st.skeleton()`, the
skeleton already provides feedback: it hides the default spinner and shows
custom spinner text on the skeleton:

```python
@st.cache_data(
    ttl="1h", refresh_mode="background", show_spinner="Loading metric data..."
)
def load_metric_data() -> pd.DataFrame:
    """Load metric data. Replace with your actual data source."""
    # Replace this with:
    # - API call
    # - Database query
    # - Data warehouse query via st.connection
    return generate_synthetic_data()
```

Guidelines: real-time data → `ttl="1m"`; metrics/reports → `ttl="5m"`–`"15m"`;
reference data → `ttl="1h"` or more; static data → no TTL.

## Dependencies

All templates require Python >=3.11 and use:
- `streamlit`
- `pandas>=2.2.3`
- `numpy>=1.26.0` (most templates)
- `sqlalchemy>=2.0.0` (`act-review-queue`, for `st.connection(type="sql")`)
