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
uv pip install "streamlit[performance]"
streamlit run streamlit_app.py
```

### Production-ready project (`project-starter`)

For a maintainable repository with reproducible builds, linting, type checking, tests, CI, and coding-agent setup, copy `assets/templates/project-starter/` and adapt it:

```bash
uv sync
uv run streamlit run streamlit_app.py
```

`project-starter` works for both multipage apps (`st.navigation` + `app_pages/`) and single-page apps (delete `app_pages/` and put page code directly in `streamlit_app.py`). You can also pair it with any UI template from `assets/templates/apps/` and theme from `assets/templates/themes/configs/`.

For production deployments, install only runtime dependencies (skipping `dev` tools):

```bash
uv sync --no-dev
uv run streamlit run streamlit_app.py --server.headless=true
```

## Optional Streamlit extras

Prefer `streamlit[performance]` in project dependencies—it adds `httptools` and `uvloop` (where supported) for faster HTTP parsing and event loops. Streamlit also ships built-in extras for common integrations:

| Extra | Adds |
|-------|------|
| `streamlit[performance]` | `httptools` and `uvloop` (faster server I/O) |
| `streamlit[auth]` | `Authlib` and `httpx` (OIDC `st.login`) |
| `streamlit[charts]` | `matplotlib`, `graphviz`, `plotly` |
| `streamlit[pdf]` | `streamlit-pdf` (`st.pdf`) |
| `streamlit[snowflake]` | `snowflake-snowpark-python`, `snowflake-connector-python` |
| `streamlit[sql]` | `SQLAlchemy` (`st.connection(type="sql")`) |

Combine extras as needed, e.g. `uv add "streamlit[performance,sql]"`. Add other dependencies with `uv add <pkg>` or `uv add --dev <pkg>`.

## Project structure

For minimal scripts, `streamlit_app.py` at the root is enough. For production apps, `project-starter` uses:

```text
my-streamlit-app/
├── pyproject.toml          # Dependencies, Ruff, ty, and pytest config
├── .gitignore              # Secrets, .env, skill symlinks, caches
├── AGENTS.md               # Self-bootstrapping agent instructions
├── .github/workflows/ci.yml
├── .streamlit/config.toml  # App & theme configuration
├── streamlit_app.py        # Entrypoint (router or single-page UI)
├── app_pages/              # Page scripts for multipage apps (no __init__.py)
├── utils/                  # Cached data loaders and pure helpers
└── tests/                  # pytest unit tests + AppTest UI tests
```

Name the entrypoint `streamlit_app.py` (Streamlit's default). Avoid the legacy `pages/` folder—use `app_pages/` with `st.navigation` and `st.Page`.

## `pyproject.toml` configuration

Use `[tool.uv] package = false` so `uv sync` installs dependencies without trying to build the app directory as a wheel, and configure `ruff`, `ty`, and `pytest` in one place (as in `assets/templates/project-starter/pyproject.toml`):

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

[tool.ruff.lint]
# Builds on Ruff's curated default rule set (introduced in 0.17).
extend-select = [
    "F403",    # Disallow `from module import *`
    "F405",    # Names possibly undefined due to star imports
    "ICN",     # Enforce conventional aliases (`import streamlit as st`, etc.)
    "NPY",     # Avoid global np.random state (cross-session leak) & NumPy 2 deprecations
    "PD002",   # Avoid `inplace=True` on DataFrames (unsafe on cached data)
    "PGH",     # Require specific codes on `# type: ignore[...]` and `# noqa: ...`
    "PLW0603", # Avoid `global` statement (leaks state across Streamlit user sessions)
    "PT009",   # Prefer plain `assert` over unittest-style assertions in pytest
    "PT027",   # Prefer `pytest.raises` over unittest-style `assertRaises`
    "RUF102",  # Catch unknown rule codes in suppression comments
    "RUF103",  # Catch invalid suppression comments
    "S",       # Security checks (SQL injection, hardcoded secrets, missing timeouts)
    "T20",     # Stray print()/pprint() calls in app code
    "TID",     # Ban relative imports and deprecated Streamlit v1 component APIs
]
ignore = [
    "SIM117",  # Nested `with` blocks mirror Streamlit's visual layout hierarchy
    "S311",    # Standard `random` is fine for mock data, sampling, and UI demos
]

[tool.ruff.lint.per-file-ignores]
"tests/**" = ["S", "T20"]

[tool.ruff.lint.flake8-import-conventions]
banned-from = ["streamlit"]

[tool.ruff.lint.flake8-import-conventions.extend-aliases]
streamlit = "st"

[tool.ruff.lint.flake8-tidy-imports]
ban-relative-imports = "all"

[tool.ruff.lint.flake8-tidy-imports.banned-api]
"streamlit.components.v1.html".msg = "Use st.html or st.iframe instead."
"streamlit.components.v1.iframe".msg = "Use st.iframe instead."
"streamlit.components.v1.declare_component".msg = "Use st.components.v2.component instead."

[tool.ruff.format]
docstring-code-format = true

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["."]
```

- Keep `ruff>=0.17.0` when omitting `select`, so Ruff's curated default rule set is active alongside `extend-select`.
- `pythonpath = ["."]` lets `tests/` import root modules such as `from utils import data` without installing the app as a package.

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

That installs project-local symlinks (matched to the repo's installed Streamlit version) into `.agents/skills/` (and `.claude/skills/` when Claude Code is present). See `assets/templates/project-starter/AGENTS.md` for the full template.

## Linting, formatting, and type checking

After editing Python files:

- **Lint and format (when `ruff` is configured in `pyproject.toml`):**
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
