# Streamlit templates

Ready-to-use templates bundled with the `developing-with-streamlit` skill. Combine them as needed: start a repository from `project-starter/`, swap in a domain UI from `apps/`, and apply a theme preset from `themes/configs/`.

| Directory | Purpose | Details |
|-----------|---------|---------|
| **`project-starter/`** | Production-ready project scaffold (`uv`, `ruff`, `ty`, `pytest`, `.gitignore`, `AGENTS.md`, `st.navigation`) | [Project starter](#project-starter) |
| **`apps/`** | Domain UI templates (dashboards, forecasting, workflow queues, chat/agent apps) | [App templates](apps/README.md) |
| **`themes/`** | Light, dark, and dual-mode `.streamlit/config.toml` theme presets | [Theme templates](themes/README.md) |

## Project starter

`assets/templates/project-starter/` is a complete, minimal project layout configured with `streamlit[performance]`, Ruff (`>=0.17.0` curated defaults + Streamlit rules), `ty`, `pytest` + `AppTest`, `.gitignore`, and a self-bootstrapping `AGENTS.template.md`. Run `streamlit init <dir> --template advanced --yes` to scaffold it (automatically renaming `AGENTS.template.md` to `AGENTS.md` and setting the project name), or copy the folder directly:

```text
project-starter/
├── pyproject.toml          # Dependencies, Ruff, ty, and pytest configuration
├── .gitignore              # Secrets, .env, skill symlinks, caches
├── AGENTS.template.md      # Coding-agent instructions (streamlit init creates AGENTS.md; rename if copying manually)
├── README.md               # Quickstart, checks, and deployment notes
├── .streamlit/
│   └── config.toml         # App & theme configuration
├── streamlit_app.py        # Entry point: st.navigation and shared header
├── app_pages/              # Page scripts (registered via st.Page; no __init__.py)
│   ├── home.py             # Starter home page
│   └── about.py            # Secondary page example
├── utils/                  # Cached data loaders and shared helpers
│   ├── __init__.py
│   └── data.py
└── tests/                  # Unit tests (pytest) + multipage UI tests (AppTest)
    ├── test_data.py
    └── test_app.py
```

### Multipage vs. single-page apps

- **Multipage apps:** Keep `app_pages/` and register new pages via `st.Page` inside `st.navigation` in `streamlit_app.py`. Put shared data loaders and helpers in `utils/`.
- **Single-page apps:** Delete `app_pages/`, put your UI directly in `streamlit_app.py`, and replace the sample UI tests in `tests/test_app.py` (keeping `pyproject.toml`, `.gitignore`, `AGENTS.md`, `utils/`, and the `tests/` setup).

### Combining with app templates and themes

- **Add a domain UI** from `assets/templates/apps/` (such as `dashboard-revenue` or `chat-analyst`):
  - Copy its `streamlit_app.py` into `project-starter/`—either as `streamlit_app.py` for a single-page app or as a page in `app_pages/`. When adapting a template for `app_pages/` while keeping the starter's shared header, move its page title and icon into `st.Page` and drop its duplicate `st.title` and `st.set_page_config`.
  - Copy any helper modules into `utils/` and update their imports to `from utils import ...`.
  - Replace the starter's sample `utils/data.py`, starter pages, and tests rather than keeping both so module names (such as `data.py`) do not collide.
  - Merge any extra dependencies into `pyproject.toml`.
- **Apply a theme:** Copy a preset from `assets/templates/themes/configs/` into `.streamlit/config.toml` (or point `theme.base` at a shared brand TOML).
