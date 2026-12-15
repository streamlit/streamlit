# Streamlit templates

Ready-to-use templates bundled with the `developing-with-streamlit` skill. Combine them as needed: start a repository from `project-starter/`, swap in a domain UI from `apps/`, and apply a theme preset from `themes/configs/`.

| Directory | Purpose | Details |
|-----------|---------|---------|
| **`project-starter/`** | Production-ready project scaffold (`uv`, `ruff`, `ty`, `pytest`, GitHub Actions CI, `.gitignore`, `AGENTS.md`, `st.navigation`) | [Project starter](#project-starter) |
| **`apps/`** | Domain UI templates (dashboards, forecasting, workflow queues, chat/agent apps) | [App templates](apps/README.md) |
| **`themes/`** | Light, dark, and dual-mode `.streamlit/config.toml` theme presets | [Theme templates](themes/README.md) |

## Project starter

`assets/templates/project-starter/` is a complete, minimal project layout configured with `streamlit[performance]`, Ruff (`>=0.17.0` curated defaults + Streamlit rules), `ty`, `pytest` + `AppTest`, GitHub Actions CI, `.gitignore`, and a self-bootstrapping `AGENTS.template.md` (rename to `AGENTS.md` when copying into a new repository):

```text
project-starter/
├── pyproject.toml          # Dependencies, Ruff, ty, and pytest configuration
├── .gitignore              # Secrets, .env, skill symlinks, caches
├── AGENTS.template.md      # Coding-agent instructions (rename to AGENTS.md on copy)
├── README.md               # Quickstart, checks, and deployment notes
├── .github/workflows/
│   └── ci.yml              # Automated lint, format, type-check, and test CI
├── .streamlit/
│   └── config.toml         # App & theme configuration
├── streamlit_app.py        # Thin router: st.navigation, shared header, global filters
├── app_pages/              # Page scripts (registered via st.Page; no __init__.py)
│   ├── overview.py         # KPI summary cards and ECharts trend
│   └── explorer.py         # Searchable data table and CSV export
├── utils/                  # Cached data loaders and shared helpers
│   ├── __init__.py
│   └── data.py
└── tests/                  # Unit tests (pytest) + multipage UI tests (AppTest)
    ├── test_data.py
    └── test_app.py
```

### Multipage vs. single-page apps

- **Multipage apps:** Keep `app_pages/` and register new pages via `st.Page` inside `st.navigation` in `streamlit_app.py`. Put shared data loaders and helpers in `utils/`.
- **Single-page apps:** Delete `app_pages/`, put your UI directly in `streamlit_app.py`, and replace the sample UI tests in `tests/test_app.py` (keeping `pyproject.toml`, `.gitignore`, `AGENTS.md`, `.github/workflows/ci.yml`, `utils/`, and the `tests/` setup).

### Combining with app templates and themes

- **Add a domain UI:** Copy `streamlit_app.py` from a template in `assets/templates/apps/` (such as `dashboard-revenue` or `chat-analyst`) into `project-starter/`—either as `streamlit_app.py` for a single-page app or as a page in `app_pages/`. Copy any helper modules into `utils/` and update their imports to `from utils import ...`, replacing or adapting the starter's sample global filter, `utils/data.py`, pages, and tests rather than keeping both (so widget keys such as `regions` and module names such as `data.py` do not collide), and merge any extra dependencies into `pyproject.toml`.
- **Apply a theme:** Copy a preset from `assets/templates/themes/configs/` into `.streamlit/config.toml` (or point `theme.base` at a shared brand TOML).
