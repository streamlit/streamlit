# Starting from templates

The templates in `assets/templates/` (relative to the skill's directory) combine the patterns the other references recommend, such as caching, layout-first loading, accessible `alt=` names, and themes. Start new projects and apps from them instead of from scratch.

## New production-ready project

When scaffolding a **new production-ready Streamlit project** (`uv`, `ruff`, `ty`, `pytest`, `.gitignore`, and `AGENTS.md`), start from `assets/templates/project-starter/` and rename its `AGENTS.template.md` to `AGENTS.md` at the new repository root. It works for both multipage (`st.navigation` + `app_pages/`) and single-page apps; for a single-page app, drop `app_pages/`, put page code directly in `streamlit_app.py`, and replace the sample UI tests in `tests/test_app.py`. Skip it for quick prototypes or when adding an app to an existing repository; follow that repository's tooling instead. See `assets/templates/README.md` for combining the starter with app and theme templates.

## New dashboard or data app

When creating a **new dashboard or data app**, prefer starting from a template in `assets/templates/apps/`. If one closely matches the request, copy its whole folder (several have helper modules) and adapt it:

- `dashboard-revenue` — BI dashboard with a filter toolbar, certified KPIs, card menus, and drill-down drawers
- `dashboard-metrics` — KPI cards, time-series charts, and a category breakdown
- `dashboard-companies` — company/entity comparison
- `dashboard-feature-usage` — API endpoint usage analytics
- `dashboard-seattle-weather` — public dataset exploration
- `dashboard-stock-peers` — financial peer analysis
- `dashboard-background-report` — responsive page while a slow query loads in the background
- `compute-demand-simulator` — **forecasting app** (forecasts, what-if levers, simulations, pricing or risk models): what-if levers rerun a cached Monte Carlo forecast. Also read [performance.md](performance.md) and [charts.md](charts.md).
- `act-review-queue` — **workflow app** (review and approval queues, sign-offs, triage, approving what an AI agent proposes, writeback): review queue with editable decisions, validation, and writeback. Also read [data-display.md](data-display.md) (editable tables) and [layouts.md](layouts.md) (dialogs and forms).
- `chat-analyst` — **chat or agent app** (AI assistants, chatbots, agents that show their steps): tool-call steps, streamed answers with charts, feedback, and recent chats. Also read [chat-ui.md](chat-ui.md).

For a dashboard, [dashboards.md](dashboards.md) describes each dashboard template in more detail and pairs it with a theme.

If no template is a close match, start from scratch but borrow relevant patterns from the templates (caching with `@st.cache_data`, `st.set_page_config()`, chart utilities, layout structure). When adapting a template, keep existing `alt=` and `page_title`, and add `alt=` on every new chart or dataframe. See `assets/templates/apps/README.md` for template descriptions.

When **editing an existing app**, use the templates as a reference for caching, layout, and data-loading patterns.

## Themes

Theme configs live in `assets/templates/themes/configs/`. [theme.md](theme.md) lists them under "Theme templates", and `assets/templates/themes/README.md` gives the picker defaults. Copy the chosen file to the app's `.streamlit/config.toml`, or point `theme.base` at a shared brand file.
