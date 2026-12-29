---
name: developing-with-streamlit
description: "Use this skill before working on Streamlit apps (st., streamlit_app.py, .streamlit/config.toml) or Streamlit custom components — creating, editing, debugging, styling, theming, testing, performance (caching, fragments, slow reruns), session state, accessibility, or deploying. Also use it for new interactive dashboards and data apps even when the user does not mention Streamlit: KPI/BI reports (or BI modernization/migration), forecasting/what-if simulators, approval workflows with editable tables and writeback, AI chat over data, internal data tools, or turning scripts, notebooks, SQL queries, or CSVs into interactive web apps. Skip standalone data analysis, edits to existing non-Streamlit apps (unless migrating to Streamlit), and requests targeting another UI framework or BI tool. Read before coding for version-matched docs, latest features, and starter templates instead of outdated patterns."
license: Apache-2.0
metadata:
  author: streamlit
  version: "1.69"
---

# Developing with Streamlit

This is a **routing skill** that directs you to specialized references for Streamlit development.

**Read the matching reference before you edit.** This file summarizes the references but doesn't replace them. Before changing code, read the reference that the [routing table](#reference-routing-table) lists for the task; for a slow app or a request to make an app faster, read `references/performance.md`. Read each reference in its own read, in full: no `head`, `limit`, or line range, and not combined with other files, because long combined output can be cut off.

## Best practices quick reference

**IMPORTANT — `use_container_width` is deprecated.** Never add `use_container_width` to new code. Use `width="stretch"` or `width="content"` instead. Dataframes and most charts stretch to fill their container by default, but buttons, including `st.button`, `st.download_button`, `st.form_submit_button`, `st.link_button`, and `st.page_link`, default to `width="content"`; pass `width="stretch"` to make one fill its container. Remove `use_container_width` when you encounter it.

**Accessibility.** Check what you created or changed against these rules before you report it done, and mention other gaps instead of fixing them unasked. Details are in `references/accessibility.md`:
- Give author-content displays (images, charts, maps, media, iframes, PDFs, tables, dataframes, and data editors) a useful keyword-only `alt=` when the command supports it: the takeaway, not the chart type. Decorative `alt=""` is only for `st.image` / `st.pyplot`. Do not pass `alt=` to `st.logo`.
- Give input widgets real labels; `help=` and `placeholder` are not substitutes. Use `label_visibility="collapsed"` or `label_visibility="hidden"` instead of an empty label. Icon-only buttons use `""` plus a descriptive Material `icon=` (the spoken name is the icon id plus "icon", so prefer a single-word id); avoid emoji-only labels. `st.chat_input` is named by its placeholder.
- Set a descriptive `st.set_page_config(page_title=...)` when needed; on multipage apps prefer per-page `st.Page` titles over one flattening global `page_title`.
- Do not encode meaning with color alone in charts, `st.metric` deltas, or status text.
- Put critical errors in `st.error` or another on-page alert, not only in `st.toast`.
- Never claim WCAG certification. Prefer native `st.*` over custom HTML or third-party widgets, which often lose keyboard, focus, and screen-reader support, and do not CSS-patch known library gaps (listed in `references/accessibility.md`) or strip focus styles. When customizing theme or markdown colors, prefer checking contrast; brand colors can still win when the user asks for them.

Apply these defaults unless the user's app or request clearly needs a different approach. For examples, read `references/best-practices.md`.
- Prefer native Streamlit elements over recreating UI with custom HTML. This includes UI created with `st.html`, `st.markdown(..., unsafe_allow_html=True)`, or deprecated `st.components.v1.html`. Use custom HTML only when no native element provides the required UI or behavior.
- When a native Streamlit command covers the need, use it instead of a third-party package or a new custom component (for example, `st.text_input(..., live=True)` instead of `streamlit-keyup`). See `references/third-party-components.md` for the full mapping and the cases that still need a package.
- Do not use the deprecated `st.components.v1.html` or `st.components.v1.iframe` commands. Use `st.iframe` for iframe-based rendering of URLs or HTML, and use `st.html` for HTML/CSS that should render directly in the app; `st.html` ignores JavaScript by default unless `unsafe_allow_javascript=True`.
- Do not apply CSS to style the app unless the user actively requests it. Use native Streamlit features and `.streamlit/config.toml` for the page, or `st.container(theme=...)` / `st.card(theme=...)` for one region; see the [theming reference](references/theme.md). When the user does ask for CSS on one widget, set its `key=` and target the generated `.st-key-<key>` class in `st.html`, not private class names or `data-testid` selectors.
- Prefer Material Symbols icons (`:material/icon_name:`) over emojis for navigation, buttons, and labels. Use emojis sparingly, only when they add a special touch.
- Prefer sentence casing over title casing, including titles and widget labels.
- When an alert (`st.info`, `st.success`, `st.warning`, or `st.error`) needs a headline, pass keyword-only `title=` instead of bolding the first line of the body or adding a heading above it.
- Use `st.container(border=True)` for simple visual grouping and `st.card` for titled panels such as dashboard cards. Cards are outlined by default; for a raised look, set `elevated=True` on cards and matching `st.metric` tiles next to them. Prefer `theme=` over CSS for regional color. Prefer `st.container(horizontal=True)` over `st.columns` for responsive row layouts; use `st.columns` for fixed grids, precise width ratios, or side-by-side cards that must share a width.
- Align elements placed side by side: use `vertical_alignment="bottom"` for rows that mix labeled inputs with buttons, checkboxes, or toggles, and give sibling cards consistent content (for example, all metrics with or all without `delta`) or `height="stretch"`. See "Aligning elements side by side" in `references/layouts.md`.
- Prefer `st.navigation` and `st.Page` with an `app_pages/` folder over the legacy `pages/` directory, `st.page_link`, or other multipage-app v1 patterns.
- Do not put expensive work unguarded inside `st.tabs`, `st.expander`, or `st.popover`. By default, the app script still enters hidden, collapsed, or closed bodies on every rerun. Set `on_change="rerun"` so `.open` reports each container's current state, then run that body only when `.open` is `True`. Alternatively, use `st.segmented_control` or `st.toggle` with an `if`.
- Always cache compute-intensive or expensive data-loading code. Read from SQL databases and Snowflake with `st.connection` and `conn.query(..., ttl=...)`, not a raw connector (use the connection's session or driver API for writes). `st.connection` caches the connection and `conn.query` caches results, so don't wrap either. Use `st.cache_data` for other serializable data and `st.cache_resource` for shared resources `st.connection` doesn't cover, like API clients, models, and clients for other databases. Cache the expensive source data, then apply cheap interactive filters outside the cached function.
- Usually set one cache limit: `ttl` for freshness, `max_entries` when the workload gives a practical entry-count bound, or `max_size` (`st.cache_data` only). By default, do not add `max_entries` to a cached function that already sets `ttl`; combine limits only when they address different risks, such as high-cardinality arguments growing within a long `ttl`. For `st.cache_data`, use `max_size` only when the user provides a byte budget or deployment memory constraints and the intended allocation across caches determines a per-cache budget. It limits serialized bytes for one decorated function, not total process memory. Do not guess it from source dataset size, representative or example values, or arbitrary constants; ask the user when the memory budget is unknown.
- Order scripts so fast UI (titles, layout, widgets) renders before slow computation. Streamlit streams elements top to bottom and temporarily greys out (marks stale) not-yet-redrawn elements from the previous run while a slow step is in progress, clearing each as the new run recreates it. Wrap slow work and the element it feeds in `with st.skeleton(height=...)` at the element's height: the slot keeps its size, and cached reruns update the element in place. Slow work still blocks everything below it, so put it last, or, with several slow sections, call each section's `@st.fragment(parallel=True)` inside its skeleton so they load concurrently (see "Layout-first loading" in `references/dashboards.md`).
- Use `st.fragment` for independent sections that should rerun separately from the rest of the app, such as auto-refreshing charts or controls that do not need to rerun the full page.
- Never loop the app script with `while True` or with `time.sleep()` followed by `st.rerun()`. For live-updating dashboards, prefer `@st.fragment(run_every=...)` so only that section reruns on a timer, or `st.set_page_config(run_every=...)` when the whole page must refresh.
- Use `st.form` to batch related inputs and rerun only on submit, especially when intermediate widget changes would trigger expensive work. If some inputs must rerun to update others (for example, dependent options), use `on_change="ignore"` on the remaining inputs instead of a form (advanced; see "Skip reruns on individual widgets" in `references/performance.md`).
- Use `st.secrets` for credentials. Never hard-code secrets in app code, never commit `.streamlit/secrets.toml`, and use parameterized queries for user-provided values.
- Use `st.echarts_chart` for new charts, including simple line, bar, area, and scatter charts and every chart on a dashboard. Fall back in this order: the built-in charts (`st.line_chart`, `st.bar_chart`, `st.area_chart`, `st.scatter_chart`) for a quick look on a page without ECharts charts, `st.altair_chart` / `st.vega_lite_chart` for Vega-Lite-only features such as faceting, then `st.plotly_chart` for 3D and scientific charts. Use `st.pyplot` only for an existing Matplotlib figure. Prefer one charting library per page. See `references/charts.md`.
- Pass `st.echarts_chart` data as a dataframe in `dataset.source` rather than inline lists. Always do this for more than about 1,000 rows. Graph, sankey, tree, treemap, sunburst, and other series that don't read `dataset` keep their data in `series.data`.
- Prefer `st.segmented_control` over `st.radio(..., horizontal=True)`.
- For about 2–5 options, keep them visible instead of in a dropdown: `st.segmented_control` for a single choice and `st.pills(..., selection_mode="multi")` for several. Use `st.selectbox` or `st.multiselect` for longer lists.
- Use `st.menu_button` for a button that opens a short list of one-shot actions. Do not build one from `st.popover` with buttons or from `st.selectbox`.
- To trigger a one-off action for a dataframe row (for example, opening a dialog with its details), use `st.column_config.ButtonColumn`, not `st.dataframe` row or cell selections. Use selections when the result should last as long as the item stays selected, such as showing the selected row's details on the same page. See `references/data-display.md`.
- Initialize `st.session_state` in one clear place, avoid module-level mutable state for per-user data, and set widget `key` values when widgets repeat, parameters change dynamically, or code needs programmatic access.
- Element keys must be unique across a run, which in a multipage app spans the entrypoint and the current page. In loops, derive keys from a stable item ID (for example, `key=f"done_{item.id}"`); duplicates raise `StreamlitDuplicateElementKey`.
- Keep page files as direct scripts; do not wrap page bodies in functions. Move shared business logic into modules.

## Proactively Look Up API Details

When selecting a Streamlit command, discovering functionality that may be newer than the agent's knowledge cutoff, validating available functionality, or using unfamiliar parameters, proactively look up the relevant local docs before coding:

```bash
streamlit docs st.<command>
```

Run this with the Streamlit installation relevant to the app being edited. Use `references/api-reference.md` to discover available public `st` commands and namespaces, then use `streamlit docs st.<command>` for exact signatures, parameters, and docstrings.

When annotating Streamlit-owned values returned by commands or stored in Session State, import the curated public types from `streamlit.typing` (also available as `st.typing`) instead of their internal implementation modules. See `references/api-reference.md` for the available types.

## Workflow

This is the default workflow for creating or changing an app.
- For questions that don't change code, skip the steps, but still read the matching reference before answering questions about Streamlit's API or behavior.
- If the user or the project's instructions (such as `AGENTS.md`) define a complete workflow of their own, follow it instead. If they only cover part of the work, such as how to verify a change, follow them for that part and keep the rest: a verification step such as "verify the UI with Playwright" replaces Step 4, but generic checks such as tests add to it.
- The best practices above still apply.

```
Step 1: Locate the app's entry point
    ↓
Step 2: Identify task type and load appropriate reference(s)
    ↓
Step 3: Apply guidance from reference to edit code
    ↓
Step 4: Verify the change in the running app (agent API)
    ↓
Step 5: Tell the user how to see the change
```

### Step 1: Locate the App's Entry Point

Skip this step when the file is clear from the request or context. Otherwise, search for Python files that import `streamlit` and use the first of these that exists, in this order: `streamlit_app.py` at the root, `app.py` at the root, the file that calls `st.navigation`, or the only root-level file that imports Streamlit. Files in `pages/` or `app_pages/` are pages, not entry points. Ask the user only when several root-level candidates remain.

### Step 2: Identify Task Type and Route to Reference

#### Reference routing table

Use this routing table to select reference(s).

> All file paths below are relative to this skill's directory (`streamlit/.agents/skills/developing-with-streamlit/`).

| User Need | Reference to Read |
|-----------|-------------------|
| **Accessibility, WCAG, screen readers, captions, contrast, or accessible apps** — what Streamlit's defaults already cover vs author `alt`/labels/captions, theme override hazards, known library gaps, and a verify pass | read `references/accessibility.md` |
| **General Streamlit best practices, app code review, or examples for recommended patterns and anti-patterns** — styling, layout, navigation, caching, fragments, forms, charts, widgets, accessible `alt=` names, session state, secrets, page organization, native replacements for third-party components, and type checking | read `references/best-practices.md` and `references/accessibility.md` |
| **Modernizing an existing app** (only when the user explicitly asks) — upgrading Streamlit, dropping deprecated APIs, replacing third-party components and custom HTML, and adopting newer features, layouts, charts, and themes while keeping features, keys, and URLs intact | read `references/modernizing.md` |
| **App is slow, reruns take too long, data loads repeatedly, work is recomputed unnecessarily, or the page shows stale or shifting content while it loads** — caching strategies (`st.cache_data`, `st.cache_resource`), `st.fragment` for partial reruns, (optionally) `parallel=True` when independent fragments can run concurrently, loading states such as `st.skeleton` that render the layout first, `on_change="ignore"` to update a widget without a rerun, and client-side validation and limits that catch bad input in the browser | read `references/performance.md` |
| **Building a dashboard with KPIs, metrics, and charts** — composing `st.metric`, charts, and data tables into clean dashboard layouts with columns and containers, BI patterns (filter toolbars bound to the URL, card headers with ⋮ menus, certified metrics, definition drawers), and layout-first loading where `st.skeleton` holds each slow card's size while parallel fragments load it | read `references/dashboards.md` and `references/accessibility.md` |
| **Making an app look polished** — brand colors, light/dark, page padding, icons (Material Symbols), spacing, visual hierarchy, and small design touches that elevate quality | read `references/theme.md`, then `references/design.md` |
| **Choosing the right selection widget** — when to use `st.selectbox` vs `st.radio` vs `st.pills` vs `st.segmented_control` vs `st.multiselect` vs `st.feedback` (ratings), including modern replacements for deprecated patterns, and how to filter high-cardinality values (thousands+) without sending them all to the browser | read `references/selection-widgets.md` |
| **Custom themes, colors, padding, or styling requests** — configuring `.streamlit/config.toml` (including light/dark, sidebar, and `paddingTop`/`paddingBottom`), restyling one region with `st.container(theme={...})` or `st.card(theme={...})`, elevated cards/metrics, reading the active theme at runtime via `st.context.theme`, and the CSS pattern to use only when the user explicitly asks for CSS | read `references/theme.md` (shape + cheat sheet first; Scoped themes for regional color) |
| **Page structure and layout** — `st.columns`, `st.grid`, `st.tabs`, `st.sidebar`, `st.container`, `st.card`, `st.expander`, responsive layout patterns, when to use each container type, aligning side-by-side elements (widget heights, `vertical_alignment`, equal-height cards and charts), bento layouts and fixed-height regions, and fragments with discontiguous layout (triggering from outside, rendering into outside containers) | read `references/layouts.md` |
| **Displaying or editing tabular data** — `st.dataframe` column configuration, `st.data_editor` for editable tables, `st.table` for small static tables and key-value/description lists, row/column/cell selection, metric sparklines, accessible `alt=` names, and best practices for large datasets | read `references/data-display.md` |
| **Charts, maps, and data visualization** — choosing between `st.echarts_chart` (the default, including an existing ECharts option or `pyecharts` chart), the built-in charts, `st.altair_chart`, `st.plotly_chart`, `st.pyplot`, `st.map`/`st.pydeck_chart`, and diagrams; keeping charts consistent on a page; chart selections (`on_select`); accessible `alt=` names; and large chart data | read `references/charts.md` |
| **Multi-page app architecture** — `st.navigation`, `st.Page`, page routing, shared state across pages, and structuring apps with multiple views | read `references/multipage-apps.md` |
| **Persisting values across reruns, including when a widget is hidden or the user changes pages** — `st.session_state`, widget keys, callbacks (`on_change`, `on_click`, `args=`, `kwargs=`), `persist_state`, and patterns for stateful interactions | read `references/session-state.md` |
| **Making a selection shareable via URL / syncing a widget to a query param** — `bind="query-params"` + `key=` for automatic URL sync (don't hand-roll `st.query_params`) | read `references/session-state.md` |
| **Discovering available Streamlit public APIs, looking up `st.<command>` commands, exact parameters, docstrings, signatures, public annotation types, or choosing the right top-level command** — quick table of public `st` commands, related public objects, and `streamlit.typing` exports plus CLI instructions for inspecting local docstrings | read `references/api-reference.md` |
| **Rich text formatting** — Markdown in `st.markdown` and widget labels, colored text (`:red[...]`), badges, Material Symbols icons (`:material/icon_name:`), LaTeX math, and Mermaid diagrams | read `references/markdown.md` |
| **Displaying text** — headings (`st.title`/`st.header`/`st.subheader`), `st.markdown`, `st.caption`, `st.code`, `st.text`, `st.badge`, and streaming text via `st.write_stream`; prefer explicit elements over `st.write`/magic | read `references/text-display.md` |
| **Displaying media** — images, video, audio, and PDFs (`st.image`, `st.video`, `st.audio`, `st.pdf`) via the native viewers instead of raw HTML embeds; keyword-only `alt=` for accessible names | read `references/media-display.md` |
| **Chat, conversational, and agentic UIs** — `st.chat_message`, `st.chat_input`, streaming responses with `st.write_stream`, compact thinking expanders with `type="compact"`, chain-of-thought / tool-call timelines with `type="step"` (including nesting steps inside a compact expander), suggestions and follow-ups, feedback, recent chats and multiple conversations, and building AI assistant interfaces | read `references/chat-ui.md` |
| **Connecting to Snowflake** — `st.connection("snowflake")`, secrets configuration, querying data, and Snowflake-specific patterns | read `references/snowflake-connection.md` |
| **Building or packaging a custom component, triggering events back to Python from JS/HTML, custom HTML/JS with event handling (CCv2), OR any UI element that doesn't exist as a native Streamlit widget** (e.g., drag-and-drop, custom interactive visualization, canvas drawing) | read `references/custom-components-v2.md` — **Prefer a native command when one covers the need. Never use `st.components.v1` for new components; always use `st.components.v2.component()`.** (`st.components.v1.html` and `st.components.v1.iframe` are deprecated in favor of `st.iframe`.) |
| **Using or replacing a third-party community component** — prefer the native command when it covers the need (`streamlit-autorefresh`, `streamlit-aggrid`, `streamlit-folium`, `streamlit-option-menu`, cookie managers, `streamlit-searchbox`, `streamlit-echarts`, `streamlit-keyup`); keep `streamlit-bokeh` for an existing Bokeh figure; otherwise `streamlit-extras`, `streamlit-pivot-table`, and other packages Streamlit does not replace | read `references/third-party-components.md` |
| **Structuring app code** — when to split into modules vs keep in one file, helper functions, and clean project organization patterns | read `references/code-organization.md` |
| **Environment and dependency setup** — Python environment management, installing packages, scaffolding a production-ready project (`assets/templates/project-starter/`), configuring linting/formatting (`ruff`) and type checking (`ty` or `mypy`), and configuring the development environment for Streamlit apps | read `references/environment-setup.md` |
| **Streamlit CLI and configuration** — `streamlit run`, `streamlit config`, looking up docstrings (`streamlit docs <command>`), `.streamlit/config.toml` (script-level and project-level), port settings, and server options | read `references/cli.md` |
| **Deploying an app** — Dockerfiles, Kubernetes manifests, reverse proxies and load balancers (WebSocket upgrades, idle and total-duration timeouts), sticky sessions across replicas, health checks, restarts and deploys, production config (error details, file watching, security, secrets, metrics), long-running work that must survive reconnects, and diagnosing disconnects | read `references/deployment.md` |
| **Advanced server configuration** — `st.App` (script paths or callable entrypoints), ASGI entry points, custom HTTP routes, middleware, lifespan hooks, programmatic secrets, exception handlers, FastAPI/Starlette mounting, and single-file `python app.py` / `uv run app.py` launchers (`App.run()`) | read `references/server-asgi.md` |
| **Requiring users to sign in** — `st.login`/`st.logout`/`st.user` with OIDC, gating on `st.user.is_logged_in`, and `[auth]` secrets configuration (not a hand-rolled password gate) | read `references/authentication.md` |
| **Checking that a change works or debugging a running app** — the agent API (`--server.enableAgentApi=true`, `POST /_stcore/agent/interact`) to drive the real app over HTTP without a browser, and reading its snapshots, errors, and console output | read `references/agent-api.md` |
| **Writing automated tests** — `st.testing.v1.AppTest` for headless, in-process tests (simulate widgets, assert on elements) instead of launching a browser, plain pytest for pure logic, and when a browser is still needed | read `references/testing.md` |
| **Behavior that looks like a bug in Streamlit itself** (not in the app's code or another library) — reproducing it with a minimal script, checking for existing GitHub issues, and reporting it with the user's approval | read `references/reporting-bugs.md` before searching for or filing an issue |

**Fallback — "this widget doesn't exist in Streamlit":**

If the user asks for a UI element or interaction that **has never been part of Streamlit's API** and cannot be built with any combination of native widgets (e.g., drag-and-drop, canvas drawing, custom interactive visualizations), **route to the CCv2 reference** (`references/custom-components-v2.md`). **Do not** route to CCv2, and do not add a third-party component, for UI that Streamlit already provides (e.g., `st.segmented_control`, `st.menu_button`, `st.echarts_chart`, live `st.text_input`, `@st.fragment(run_every=...)` / `st.set_page_config(run_every=...)`, `st.dataframe` / `st.data_editor`, `st.map` / `st.pydeck_chart`). Check `references/api-reference.md` and `references/third-party-components.md` first. If the native command is newer than the app's installed Streamlit, suggest upgrading.

**Common combinations:**

For **beautifying/improving an app**, read in order:
1. `references/theme.md` — brand colors, light/dark, sidebar, padding (prefer config over CSS; links out for contrast tips)
2. `references/design.md` — icons, hierarchy, micro-polish
3. `references/layouts.md`
4. `references/selection-widgets.md`

Configure themes via `.streamlit/config.toml` (not CSS unless the user asks). In `theme.md`, start from **Choose a config shape**, **Where to put keys**, and **Cheat sheet**, and use the deeper sections when the ask needs them.

For **building a dashboard**, read:
1. `references/dashboards.md`
2. `references/charts.md` and `references/accessibility.md`
3. `references/data-display.md`
4. `references/theme.md` — when the user wants a branded or polished look, pair with a theme (`theme.base` for a shared brand file/URL; `dense-dashboard` or `bi-dashboard` when the app should keep the appearance toggle and use compact padding)

For **a forecasting app** (forecasts, what-if levers, simulations, pricing or risk models), start from the `compute-demand-simulator` template and read `references/performance.md` and `references/charts.md`. For **a workflow app** (review and approval queues, sign-offs, triage, approving what an AI agent proposes, writeback), start from the `act-review-queue` template and read `references/data-display.md` (editable tables) and `references/layouts.md` (dialogs and forms). For **a chat or agent app** (AI assistants, chatbots, agents that show their steps), start from the `chat-analyst` template and read `references/chat-ui.md`.

**IMPORTANT - Use templates:**

When scaffolding a **new production-ready Streamlit project** (`uv`, `ruff`, `ty`, `pytest`, `.gitignore`, and `AGENTS.md`), start from `assets/templates/project-starter/` and rename its `AGENTS.template.md` to `AGENTS.md` at the new repository root. It works for both multipage (`st.navigation` + `app_pages/`) and single-page apps; for a single-page app, drop `app_pages/`, put page code directly in `streamlit_app.py`, and replace the sample UI tests in `tests/test_app.py`. Skip it for quick prototypes or when adding an app to an existing repository; follow that repository's tooling instead. See `assets/templates/README.md` for combining the starter with app and theme templates.

When creating a **new dashboard or data app**, prefer starting from a template in `assets/templates/apps/`. If one closely matches the request, copy its whole folder (several have helper modules) and adapt it:
- `dashboard-revenue` — BI dashboard with a filter toolbar, certified KPIs, card menus, and drill-down drawers
- `dashboard-metrics` — KPI cards, time-series charts, and a category breakdown
- `dashboard-companies` — company/entity comparison
- `dashboard-feature-usage` — API endpoint usage analytics
- `dashboard-seattle-weather` — public dataset exploration
- `dashboard-stock-peers` — financial peer analysis
- `dashboard-background-report` — responsive page while a slow query loads in the background
- `compute-demand-simulator` — forecasting app: what-if levers rerun a cached Monte Carlo forecast
- `act-review-queue` — workflow app: review queue with editable decisions, validation, and writeback
- `chat-analyst` — chat and agent app: tool-call steps, streamed answers with charts, feedback, and recent chats

If no template is a close match, start from scratch but borrow relevant patterns from the templates (caching with `@st.cache_data`, `st.set_page_config()`, chart utilities, layout structure). When adapting a template, keep existing `alt=` and `page_title`, and add `alt=` on every new chart or dataframe. See `assets/templates/apps/README.md` for template descriptions. When **editing an existing app**, use the templates as a reference for caching, layout, and data-loading patterns.

When applying a **custom theme**, use a config from `assets/templates/themes/configs/`:
- Prefer `theme.base` (shared corporate/brand TOML or URL) when several apps should inherit the same brand tokens, then override per app for layout-specific tweaks
- Defaults: `shadcn-dual` for a general brand with the appearance toggle, `dense-dashboard` for KPI layouts with compact padding and the toggle, `bi-dashboard` for the BI dashboard look, `warm-editorial` for a paper-toned editorial look, or locked `shadcn` (light) / `vscode` (dark). Other single-mode themes are aesthetic variants
- Copy the chosen file to the app's `.streamlit/config.toml` (or point `theme.base` at a shared file)
- See `assets/templates/themes/README.md` for the full theme list

### Step 3: Apply Guidance to Edit Code

1. Apply the patterns and recommendations from the reference(s) you read, and preserve existing functionality while adding improvements.
2. Type check the edited Python files with `ty` (recommended) or `mypy`, using the project's configured checker if it has one. Streamlit's public API is typed and tested with both, so wrong API use is reported before the app runs. When the project configures `ruff` (in `pyproject.toml`, `ruff.toml`, or `.ruff.toml`), also run `ruff check` and `ruff format --check`. Install and run notes are in `references/environment-setup.md`; an example is in `references/best-practices.md`.

### Step 4: Verify the Change in the Running App

Before you report the change as done, confirm that the app runs and behaves as intended in the real Streamlit runtime:

1. Read `references/agent-api.md` and follow it: start a separate headless instance with the agent API, load the app, drive what you changed, and check the server's console output after each request.
2. Check the app you created, or what you changed, against the accessibility rules in the [quick reference](#best-practices-quick-reference), and fix failures.
3. Stop the instance when you're done.

If the app needs credentials, secrets, or services you don't have, or you can't run a background process, say so instead of changing the code to make it run. If a failure comes from a bug in Streamlit itself rather than the app's code, read `references/reporting-bugs.md` and offer to report it.

### Step 5: Tell the User How to See the Change

Check whether the user's app is already running, usually as a Streamlit process listening on port 8501 or nearby (on macOS and Linux: `lsof -nP -iTCP -sTCP:LISTEN | grep ':85'`). If it is, saved edits show up after a rerun or page refresh; otherwise, offer to start it with `streamlit run [path/to/app.py]`.

## Stopping Points

- **Step 4**: Ask before any request that could have external side effects, such as database writes, emails, or paid API calls. This includes the first load and widget changes, not only button triggers.
- **Step 5**: Ask before starting the Streamlit app for the user
- **Modernizing an app**: Ask before upgrading Streamlit, and show the plan and wait for the user to confirm before editing
- **Reporting a bug**: Ask before upvoting or creating a GitHub issue

## Resources

- [Streamlit API Reference](https://docs.streamlit.io/develop/api-reference)
- [Streamlit Gallery](https://streamlit.io/gallery)
