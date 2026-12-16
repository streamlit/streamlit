# Streamlit environment

Use whatever dependency management the project already has (`uv`, `pip`, `poetry`, `conda`, etc.). When starting fresh and `uv` is available, it's a good default—fast, reliable, and manages isolated environments automatically.

If `uv` is not installed, ask the user before installing it.

## CRITICAL: Always Use Latest Streamlit

**Always specify the latest version of `streamlit`** in dependencies. Many Streamlit features and patterns in these skills require recent versions. Older `streamlit` versions will cause errors with:
- Material icons (`:material/icon_name:`)
- `st.pills()`, `st.segmented_control()`, `st.echarts_chart()`
- Modern caching decorators and `bind="query-params"`
- `st.navigation` / `st.Page` APIs

When setting up a new project or fixing an existing one, **always check and update the `streamlit` version**.

## Quick start vs. production-ready project

### Simple prototype (venv only)

For a quick single-file script:

```bash
uv venv
source .venv/bin/activate  # or .venv\Scripts\activate on Windows
uv pip install streamlit
streamlit run streamlit_app.py
```

Or run `streamlit init my-app --template simple --yes` to scaffold `streamlit_app.py`, a minimal `pyproject.toml`, and `.gitignore`.

### Production-ready project (`project-starter`)

For a maintainable repository with reproducible builds, linting, type checking, tests, and coding-agent setup, scaffold `assets/templates/project-starter/` with `streamlit init` (or copy the folder and rename `AGENTS.template.md` to `AGENTS.md`):

```bash
streamlit init my-app --template advanced --yes
cd my-app
uv sync
uv run streamlit run streamlit_app.py
```

`project-starter` works for both multipage apps (`st.navigation` + `app_pages/`) and single-page apps (delete `app_pages/`, put page code directly in `streamlit_app.py`, and replace the sample UI tests in `tests/test_app.py`). You can also pair it with any UI template from `assets/templates/apps/` and theme from `assets/templates/themes/configs/`.

For production deployments, install only runtime dependencies (skipping `dev` tools):

```bash
uv sync --no-dev
uv run --no-dev streamlit run streamlit_app.py --server.headless=true
```

## Optional Streamlit extras

For production projects, prefer `streamlit[performance]` to install optional server-performance dependencies. Streamlit also provides built-in extras for common integrations:

- `streamlit[performance]` — faster HTTP parsing and event-loop support
- `streamlit[auth]` — OIDC authentication (`st.login`)
- `streamlit[charts]` — optional charting libraries (`st.pyplot`, `st.graphviz_chart`, `st.plotly_chart`)
- `streamlit[pdf]` — PDF display (`st.pdf`)
- `streamlit[snowflake]` — Snowflake connections (`st.connection("snowflake")`)
- `streamlit[sql]` — SQL database connections (`st.connection("sql")`)

Combine extras as needed—in a `uv` project, run `uv add "streamlit[performance,sql]"` (and `uv add <pkg>` / `uv add --dev <pkg>` for other dependencies); in a bare virtual environment, use `uv pip install "streamlit[performance,sql]"` (and `uv pip install <pkg>`).

## Project structure

For minimal scripts, `streamlit_app.py` at the root is enough. For production apps, `project-starter` uses:

```text
my-streamlit-app/
├── pyproject.toml          # Dependencies, Ruff, ty, and pytest config
├── .gitignore              # Secrets, .env, skill symlinks, caches
├── AGENTS.md               # Self-bootstrapping agent instructions
├── .streamlit/config.toml  # App & theme configuration
├── streamlit_app.py        # Entrypoint (router or single-page UI)
├── app_pages/              # Page scripts for multipage apps (no __init__.py)
├── utils/                  # Cached data loaders and pure helpers
└── tests/                  # pytest unit tests + AppTest UI tests
```

Name the entrypoint `streamlit_app.py` (Streamlit's default). Avoid the legacy `pages/` folder—use `app_pages/` with `st.navigation` and `st.Page`.

## `pyproject.toml` configuration

Use `assets/templates/project-starter/pyproject.toml` as the canonical template for new projects. The key settings to keep when adapting an existing `pyproject.toml`:

```toml
[project]
name = "my-streamlit-app"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = [
    "streamlit[performance]",
]

[dependency-groups]
dev = [
    "pytest>=8.0.0",
    "ruff>=0.17.0",
    "ty>=1.0.0",
]

[tool.uv]
package = false

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
```

- **`[tool.uv] package = false`**: lets `uv sync` install dependencies without trying to build the app directory as a wheel.
- **Ruff (`ruff>=0.17.0`)**: copy the `[tool.ruff.lint]` and `[tool.ruff.format]` sections from `assets/templates/project-starter/pyproject.toml`. Omitting `select` enables Ruff's curated 0.17 default rule set alongside `extend-select` rules tailored for Streamlit (for example `ICN` for `import streamlit as st`, `PLW0603` against `global`, `PD002` against `inplace=True`, `NPY`, `S`, and `TID` banning deprecated `st.components.v1` APIs).
- **`pythonpath = ["."]`**: lets `tests/` import root modules such as `from utils import data` without installing the app as a package.

## `.gitignore` essentials

Never commit secrets, local environment files, or environment-specific skill symlinks:

```gitignore
# Streamlit secrets & local environment
.streamlit/secrets.toml
.env
.env.*
!.env.example

# Streamlit agent skills (environment-specific symlinks)
.agents/skills/developing-with-streamlit
.claude/skills/developing-with-streamlit

# Python & tooling
.venv/
__pycache__/
*.py[cod]
.ruff_cache/
.pytest_cache/
```

## `AGENTS.md` for coding agents

Include an `AGENTS.md` at the repo root that self-bootstraps Streamlit's bundled skill and lists the project's check commands (`uv run ruff check --fix .`, `uv run ruff format .`, `uv run ty check`, `uv run pytest`):

```bash
uv run streamlit skills --yes
```

That installs project-local symlinks (matched to the repo's installed Streamlit version) into `.agents/skills/` (and `.claude/skills/` when Claude Code is present), falling back to a global meta-skill install when symlinks are not supported (for example, on many Windows setups). See `assets/templates/project-starter/AGENTS.template.md` for the full template (rename it to `AGENTS.md` at your repo root).

## Linting, formatting, and type checking

After editing Python files:

- **Lint and format (when `ruff` is configured in `pyproject.toml`, `ruff.toml`, or `.ruff.toml`):**
  ```bash
  uv run ruff check .
  uv run ruff format --check .
  ```
  Use `uv run ruff check --fix .` and `uv run ruff format .` to auto-fix issues.
- **Type check:** Streamlit's public API is typed, so wrong API use is caught before the app runs. Use the project's configured checker if it has one; otherwise use `ty` (recommended), or `mypy` when `ty` is unavailable. Add a checker as a dev dependency only when the project does not already have one:
  ```bash
  uv add --dev ty
  uv run ty check streamlit_app.py
  ```
  Or with `mypy`:
  ```bash
  uv add --dev mypy
  uv run mypy streamlit_app.py
  ```
  Run `uv run ty check` with no paths to check the whole project, or pass edited files to check only those. With a plain virtual environment, install via `uv pip install ty` (or `mypy`) and run `ty check` (or `mypy`).

## Running with options

Avoid setting CLI options unless you have a specific reason:

```bash
uv run streamlit run streamlit_app.py --server.headless=true  # For CI / automated environments
```

## References

- [uv documentation](https://docs.astral.sh/uv/)
- [Ruff documentation](https://docs.astral.sh/ruff/)
- [Streamlit installation](https://docs.streamlit.io/get-started/installation)
