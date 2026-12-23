# Agent instructions

This is a Streamlit project managed with `uv`.

## Streamlit skill & docs

Follow the `developing-with-streamlit` skill for all Streamlit changes. If it is not loaded yet, install and read it right away:

```bash
uv run streamlit skills --yes
```

If this project is nested inside another Git repository, run `git init` in the project directory first (or verify the enclosing Git root) before running `uv run streamlit skills --yes` so skills install in the intended project.

Read the skill from the location reported by the installer. If it falls back to the global discovery skill, use that skill to locate the project's bundled guidance. Look up exact API signatures with `uv run streamlit docs st.<command>`.

## Commands

Run all checks after editing Python files and fix any issues before finishing:

```bash
uv run ruff check --fix .
uv run ruff format .
uv run ty check
uv run pytest
```

Run locally or verify against the real runtime via the Agent API:

```bash
uv run streamlit run streamlit_app.py
uv run streamlit run streamlit_app.py --server.headless=true --server.address=127.0.0.1 --server.port=8765 --server.enableAgentApi=true
```

## Project conventions

- Keep `streamlit_app.py` and `.streamlit/config.toml` at the repository root.
- Put page scripts in `app_pages/` (never `pages/` and no `__init__.py`) and register them with `st.navigation` and `st.Page` in `streamlit_app.py`. For a single-page app, drop `app_pages/` and put page code directly in `streamlit_app.py`.
- Put shared loaders, charts, and UI helpers in `utils/` (import from root, e.g. `from utils import data`).
- Manage dependencies with `uv add` / `uv add --dev`, and store local credentials in `.streamlit/secrets.toml` (read via `st.secrets`).
- Write unit tests for `utils/` in `tests/` (`pytest`) and multipage UI tests with `st.testing.v1.AppTest`.
