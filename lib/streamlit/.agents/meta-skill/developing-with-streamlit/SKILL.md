---
name: developing-with-streamlit
description: "Build fast, modern data apps and dashboards and handle any Streamlit task with the latest features, version-matched docs (Streamlit 1.57+), and starter templates — load before coding to avoid outdated APIs and patterns. Make sure to use this skill for any Streamlit app (st., streamlit_app.py, .streamlit/config.toml) or project using streamlit, OR whenever the user wants a dashboard, data app, KPI/BI view (including modernizing or migrating BI), forecasting/what-if simulator, review/approval workflow with editable tables and writeback, AI chat/agent UI over data, internal data tool, or to turn a script, notebook, SQL query, CSV, or dataset into an interactive web app — even without mentioning Streamlit. Skip if another UI framework is requested or already used. Also covers debugging, testing, beautifying, theming, performance (caching, fragments, slow reruns), session state, accessibility, deploying, and custom components."
license: Apache-2.0
metadata:
  author: streamlit
allowed-tools: Bash(python3 "${CLAUDE_SKILL_DIR}/scripts/discover.py" *) Bash(python "${CLAUDE_SKILL_DIR}/scripts/discover.py" *) Bash(py -3 "${CLAUDE_SKILL_DIR}/scripts/discover.py" *)
---

# Developing with Streamlit

Streamlit (>=1.57) ships detailed reference documentation for building Streamlit apps inside its pip package. The bundled skill is a routing `SKILL.md` plus a `references/` folder of topic-specific reference docs (dashboards, themes, layouts, session state, custom components, etc.). Find it (step 1) and read it (step 2) before writing or changing Streamlit code. If the project already uses another UI framework (such as React or Next.js) and the user did not ask for Streamlit, stop here and follow that framework instead.

**Creating a new app or setting up a project environment?** Set up the project's Python (>=3.11) environment with `streamlit` **first** — before writing any app code — then run step 1 and read the bundled docs (step 2) before implementing the app. For a brand-new project with no dependency files yet, `uv init --bare --python ">=3.11" && uv add streamlit` or `uv venv --python ">=3.11" && uv pip install --python .venv streamlit` is a fast default (or create a `.venv` with Python 3.11+ and install `streamlit` into it). For an existing checkout with dependency files or a lockfile (`pyproject.toml`, `uv.lock`, `requirements.txt`, etc.), install or sync from those declared dependencies instead so the docs match the project's version. In an already-configured project environment, do not install or upgrade packages unless the user asked for it or agrees.

## 1. Run the discovery script

macOS and Linux:

```
python3 "<skill-dir>/scripts/discover.py" --project-dir "<project-dir>"
```

Windows (if `py` is missing, use `python` instead of `py -3`):

```
py -3 "<skill-dir>/scripts/discover.py" --project-dir "<project-dir>"
```

- Replace `<skill-dir>` with the absolute path of the directory containing this file, and `<project-dir>` with the absolute path of the user's project (usually the current working directory). Keep the quotes. In Claude Code, `<skill-dir>` is `${CLAUDE_SKILL_DIR}` and `<project-dir>` is `${CLAUDE_PROJECT_DIR}`.
- If the Streamlit app lives in a subdirectory with its own virtual environment, pass that subdirectory as `--project-dir`.
- If no launcher works (on macOS without developer tools, `python3` offers to install them instead), or the script fails with a `SyntaxError` or `ImportError` (a very old Python), run it with the project's own interpreter, such as `.venv/bin/python` or `.venv/Scripts/python.exe`.

The script is safe to run without asking. It reads files and asks each interpreter it finds where it would import Streamlit from, so it runs the project's own Python, as running the app would; the only other tool it runs is `poetry env info --path`, read-only. It never imports Streamlit or installs packages, never creates or changes environments, and writes no files of its own.

It checks the project's environments first (`$UV_PROJECT_ENVIRONMENT`, `.venv`, `venv`, conda, pixi, Pipenv, Poetry), then the active environment and the Pythons on `PATH`. It usually finishes in under a second, stops within about 10 seconds, and prints either:

- **A path on stdout** (exit 0) — the bundled `SKILL.md`. Continue with step 2. A `NOTE:` on stderr does not mean failure; follow its advice if it applies, for example by setting up the project's environment with `streamlit` first and re-running.
- **An `ERROR:` block on stderr** (non-zero exit) — what happened, why, the next steps, and every environment it checked. If Streamlit is not installed yet and the task already requires setting up the project's environment (such as creating a new app or syncing an existing lockfile), set up the environment with `streamlit` now and re-run this script before writing app code. Otherwise, do not install or upgrade packages in an existing environment unless the user asked for it or agrees.

If you already know which Python runs the app (for example, from the command used to run it), pass it with `--python <path>`. Then only that interpreter is checked, so the docs match the app's environment exactly. The same flag reaches environments the script does not find on its own.

## 2. Read the bundled skill and its references

1. Read the whole `SKILL.md` at the printed path, and follow it.
2. Read every reference its routing table lists for the task before you edit. Its links, such as `references/theme.md`, are relative to the folder of that `SKILL.md`, not to this file.
3. These docs match the user's installed Streamlit. Where they differ from what you remember about Streamlit, follow the docs.

Reuse the path for the rest of the session; if you later create, sync, or upgrade the project's environment, re-run the script and re-read the bundled skill for that environment.

## 3. If the script cannot run

Read the bundled skill directly from the environment that runs the app, then continue with step 2. It is `streamlit/.agents/skills/developing-with-streamlit/SKILL.md` inside that environment's `site-packages` folder; for the project's virtual environment:

- Windows: `<project>/.venv/Lib/site-packages/streamlit/.agents/skills/developing-with-streamlit/SKILL.md`
- macOS and Linux: `<project>/.venv/lib/python3.*/site-packages/streamlit/.agents/skills/developing-with-streamlit/SKILL.md` (glob for the `python3.*` part; search tools can skip ignored directories like `.venv` by default)

## 4. Fallback

Use this fallback only when bundled docs are unavailable for this task (for example, read-only questions, standalone snippets, or an app pinned below Streamlit 1.57). Use the online Streamlit documentation (latest release, not matched to the installed version): find the pages for the task in the index at https://docs.streamlit.io/llms.txt and fetch those. https://docs.streamlit.io/llms-full.txt has every page in one file, but at about 2 MB it is too large for most fetch tools.
