# Streamlit project starter

A minimal, production-ready project template for Streamlit apps using `uv`, `ruff`, `ty`, `pytest`, GitHub Actions CI, and `AGENTS.md`. Includes a lightweight two-page `st.navigation` setup; for a single-page app, delete `app_pages/` and put your UI directly in `streamlit_app.py`.

## Quickstart

Requires [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run streamlit run streamlit_app.py
```

If you use AI coding agents (Claude Code, Codex, Cursor, Gemini CLI, etc.), install Streamlit's bundled agent skills once:

```bash
uv run streamlit skills --yes          # Project-local symlinks (gitignored)
# or: uv run streamlit skills --global # Once globally for all Streamlit repos
```

## Project structure

```text
.
├── pyproject.toml          # Dependencies, Ruff, ty, and pytest configuration
├── AGENTS.md               # Coding-agent instructions and verification loop
├── .github/
│   └── workflows/
│       └── ci.yml          # Automated lint, format, type-check, and test CI
├── .streamlit/
│   └── config.toml         # App & theme configuration
├── streamlit_app.py        # Thin router: st.navigation, shared header, global filters
├── app_pages/              # Page scripts (registered via st.Page; no __init__.py)
│   ├── overview.py         # KPI summary cards and ECharts trend
│   └── explorer.py         # Searchable data table and CSV export
├── utils/                  # Cached data loaders and shared helpers
│   ├── __init__.py
│   └── data.py
└── tests/                  # Pure pytest unit tests + AppTest multipage UI tests
    ├── test_data.py
    └── test_app.py
```

## Development & checks

```bash
uv run ruff check .          # Lint (Ruff curated defaults + Streamlit rules)
uv run ruff format --check . # Formatting check
uv run ty check              # Static type checking
uv run pytest                # Unit + AppTest UI tests
```

## Deployment

For production deployments, install only runtime dependencies (excludes `pytest`, `ruff`, and `ty`):

```bash
uv sync --no-dev
uv run streamlit run streamlit_app.py --server.headless=true
```
