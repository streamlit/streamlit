---
author: lukasmasuch
created: 2026-12-16
---

# `streamlit init` Templates & Modern Project Scaffolding

## Summary

Modernize `streamlit init` to scaffold `pyproject.toml`-based Streamlit projects with two
templates (`simple` and `advanced`), interactive prompts, scriptable `--yes` / `--force`
flags, and overwrite protection. Simplify the bundled `project-starter/` skill template into
a lightweight stdlib-only skeleton so it serves as the single source of truth for
`streamlit init --template advanced` as well as coding-agent workflows.

## Problem

Today, `streamlit init` creates only a `requirements.txt` (`streamlit`) and a six-line
`streamlit_app.py` (`st.title("🎈 My new app")` + `st.write(...)`). That setup has fallen
out of sync with Streamlit's recommended workflows and creates friction for both humans and
coding agents:

- **Inconsistent with environment & agent guidance:** Streamlit's bundled
  `developing-with-streamlit` skill (`references/environment-setup.md` and
  `assets/templates/project-starter/`) recommends `pyproject.toml`, `uv`, Ruff, `ty`,
  `pytest`/`AppTest`, `.gitignore`, and `AGENTS.md`, while `streamlit init` still emits
  `requirements.txt` and legacy snippet patterns.
- **Hard to scaffold `project-starter/`:** The `project-starter/` template already ships
  inside the `streamlit` wheel, but humans have no CLI command to scaffold it and coding
  agents must copy 12 files manually and remember to rename `AGENTS.template.md` to
  `AGENTS.md`.
- **Heavy sample domain code in `project-starter/`:** `project-starter/` currently ships a
  synthetic regional-sales BI dashboard (~300 lines across 6 files) with `pandas` and
  `numpy` dependencies. Developers building non-sales apps—and agents pairing the scaffold
  with domain templates in `assets/templates/apps/`—have to strip out the sample dashboard
  before starting.
- **Unsafe defaults and poor scriptability:** `streamlit init` silently overwrites existing
  files without warning, writes directly into non-empty directories when `DIRECTORY` is
  omitted, and unconditionally prompts `Run the app now?` with no `--yes` or non-TTY mode.

## Proposal

### CLI Interface

Extend `streamlit init` (`$18 Extend Before Inventing`) with optional flags while keeping
the positional `DIRECTORY` argument:

```bash
# Interactive setup (prompts for project name, template, and launching the app)
streamlit init

# Interactive setup in an explicit directory (skips project name prompt)
streamlit init my-app

# Non-interactive minimal single-file project (default template)
streamlit init my-app --template simple --yes

# Non-interactive production-ready multipage project
streamlit init my-app --template advanced --yes

# Overwrite conflicting files in an existing directory
streamlit init . --template advanced --yes --force
```

| Argument / Option | Short | Values / Default | Purpose |
|-------------------|-------|------------------|---------|
| `DIRECTORY` | — | Optional path (`None`) | Target directory to create/initialize |
| `--template` | `-t` | `"simple"` \| `"advanced"` (case-insensitive; default `"simple"`) | Project template preset (`$16 Prefer Enums Over Booleans`) |
| `--yes` | `-y` | Flag (`False`) | Skip interactive prompts, use defaults, and do not launch the app |
| `--force` | `-f` | Flag (`False`) | Overwrite existing files that the template also creates |

### Templates

#### `simple` (default)

Keeps onboarding fast for quick prototypes and beginners (`$1 Simplicity First`,
`$3 Sensible Defaults`):

```text
my-app/
├── pyproject.toml      # Minimal PEP 621 metadata: streamlit, [tool.uv] package = false
├── .gitignore          # .streamlit/secrets.toml, .env*, .venv/, __pycache__/
└── streamlit_app.py    # st.set_page_config, st.title with Material icon, st.markdown
```

#### `advanced`

Copies directly from the bundled `assets/templates/project-starter/` directory (single
source of truth—no duplicate template copy in the package):

- Renames `AGENTS.template.md` → `AGENTS.md` (the wheel keeps the `.template.md` suffix so
  coding agents scanning `site-packages` do not auto-load template rules).
- Replaces `name = "streamlit-project-starter"` in `pyproject.toml` with the normalized
  project slug, and replaces `# Streamlit project starter` in `README.md` with the formatted
  app title.

To make `project-starter/` clean as both an interactive CLI starter and a coding-agent base,
simplify its sample app code while retaining all tooling and structure:

```text
my-app/
├── pyproject.toml          # streamlit[performance], Ruff (>=0.17.0), ty, pytest
├── .gitignore              # Secrets, .env, skill symlinks, caches
├── AGENTS.md               # Self-bootstrapping coding-agent instructions
├── README.md               # Quickstart, checks, and deployment notes
├── .streamlit/config.toml  # App & theme configuration
├── streamlit_app.py        # Thin st.navigation router + shared header
├── app_pages/
│   ├── home.py             # Minimal starter page with live search filter
│   └── about.py            # Minimal second page showing navigation
├── utils/
│   ├── __init__.py
│   └── data.py             # Stdlib-only TypedDict + @st.cache_data helper
└── tests/
    ├── test_data.py        # Pure pytest unit tests
    └── test_app.py         # Multipage st.testing.v1.AppTest UI tests
```

Dropping `pandas` and `numpy` from `project-starter/pyproject.toml` keeps dependencies to
`["streamlit[performance]"]` and lets `streamlit init` launch the generated app immediately
in the caller's active Streamlit environment without running `uv sync` first.

### Interactive Flow

```text
$ streamlit init
Project name [my-app]: Sales Portal

Choose a project template:
  [s] Simple (default) - single-file app with minimal pyproject.toml
  [a] Advanced - multipage project with Ruff, ty, pytest, and AGENTS.md

Template [s]: a

✨ Created new Streamlit app in sales-portal
🚀 Run it with:
   cd sales-portal
   uv sync
   uv run streamlit run streamlit_app.py
🤖 Optional (run inside sales-portal for AI coding agents): uv run streamlit skills
❓ Run the app now? [Y/n]:
```

Input handling follows the same Click conventions as `streamlit skills`:
- Template choice accepts `Enter` / `s` / `simple` or `a` / `advanced`; invalid input
  re-prompts.
- `Ctrl+C` aborts with `"Aborted."` and exit code `1`.

### Alternatives Considered

#### 1. Template scope

- **Option 1: Two presets (`simple` and `advanced`)** ✅ PREFERRED
  - Pros: Preserves 10-second onboarding for single-file prototypes (`$1`, `$2`) while
    giving production repos and coding agents one-command access to `project-starter/`.
    Using `--template` as a string enum (`$16`) leaves room to add presets later without
    breaking the CLI.
  - Cons: Two code paths (`simple` generated inline, `advanced` copied from bundled
    `project-starter/`).
- **Option 2: Replace `streamlit init` with only `project-starter/`**
  - Pros: Single output layout.
  - Cons: Too heavy (12 files, 4 subdirectories) for quick scripts and tutorials.
- **Option 3: Expose all 10 domain UI templates from `assets/templates/apps/` and themes**
  - Pros: Richer wizard.
  - Cons: Expands CLI maintenance surface prematurely (`$4 Start Minimal, Ship Fast`) and
    couples domain demo templates to permanent CLI flags.

#### 2. Dependency manifest (`pyproject.toml` vs `requirements.txt`)

- **Option 1: Generate `pyproject.toml` (and `.gitignore`), dropping `requirements.txt`** ✅ PREFERRED
  - Pros: Matches PEP 621, `uv`, and `references/environment-setup.md`; avoids creating two
    competing dependency files that drift out of sync.
  - Cons: Deliberate breaking change (`$42`) for workflows running
    `pip install -r requirements.txt` immediately after `streamlit init`. On Community Cloud,
    running `uv sync` produces `uv.lock` for `uv`-based deployments (or users can add a
    `requirements.txt` if their deployment pipeline requires one).
- **Option 2: Keep `requirements.txt` for `simple` and use `pyproject.toml` for `advanced`**
  - Pros: Preserves legacy `simple` output.
  - Cons: Fragments Streamlit's own packaging guidance across the two templates.

#### 3. Target directory when `DIRECTORY` is omitted in a non-empty cwd

- **Option 1: Scaffold in place when cwd is empty; create `./<slug>` (`my-app/` by default) when non-empty** ✅ PREFERRED
  - Pros: Matches `mkdir foo && cd foo && streamlit init` (writes in place, ignoring `.git`
    and `.DS_Store`) while preventing `streamlit init` run inside a workspace folder such as
    `~/projects` from scattering files into the workspace root. Users who want to
    initialize inside an existing non-empty repo (for example, a freshly cloned GitHub repo
    with `README.md` or `LICENSE`) can pass `streamlit init .` explicitly.
  - Cons: In an empty cwd, changing the prompted project name updates `pyproject.toml` and
    the app title in place rather than creating a subfolder; in a freshly cloned repo with
    `README.md`, omitting `.` creates a nested `./my-app/` folder.
- **Option 2: Always write in place unless planned files conflict**
  - Pros: Works in freshly cloned repos with `README.md` when using `simple`.
  - Cons: Pollutes non-project working directories (such as `$HOME` or `~/projects`) with
    `pyproject.toml`, `.gitignore`, and `streamlit_app.py`.

#### 4. Non-TTY and `--yes` behavior vs. `streamlit skills`

- **Option 1: Both `--yes` and non-TTY stdin use defaults and skip launching the app** ✅ PREFERRED
  - Pros: Commands like `streamlit init my-app --template advanced` work cleanly in scripts,
    CI, and coding-agent shells without failing on missing `--yes` or hanging on a blocking
    web server.
  - Cons: Deliberately differs from `streamlit skills` (`$10 Same Name, Same Behavior`),
    which fails in non-TTY without `--yes` because it writes to user/repo agent config
    directories. Here, `--yes` also declines the interactive `"Run the app now?"` prompt
    because launching a blocking server is never desirable in non-interactive runs. Both
    differences are explicitly called out in `--help` and CLI docs.
- **Option 2: Error in non-TTY unless `--yes` is passed (exact `streamlit skills` parity)**
  - Pros: Identical non-TTY rule across `skills` and `init`.
  - Cons: Breaks existing non-interactive invocations such as `streamlit init my-app` when
    all choices are already clear from arguments/defaults.

### Behavioral Contract

- **Target resolution & name normalization:**
  - When `DIRECTORY` is provided (including `.` or relative paths), derive the project name
    from `Path(directory).resolve().name` and skip the project-name prompt. Blank/whitespace
    `DIRECTORY` falls back to `.`.
  - Package names normalize to lowercase PEP 508 kebab-case slugs (`[a-z0-9-]`), falling
    back to `"my-app"` when empty, and mapping `"streamlit"` to `"streamlit-app"` to avoid a
    self-dependency in `pyproject.toml`.
  - App titles preserve explicit mixed-case titles without hyphens or underscores (e.g.,
    `"Sales Dashboard"`, `"MyApp"`), and otherwise replace separators with spaces and
    capitalize the first character (`"my-app"` → `"My app"`). Non-ASCII/emoji titles are
    serialized safely via `json.dumps(..., ensure_ascii=False)`.
- **Overwrite and path safety (`$48 Secure by Default`, `$23 Fail Fast, Fail Helpfully`):**
  - Validate all planned parent directories and destination paths before writing any file.
  - Refuse to overwrite existing files or symlinks (including broken/dangling symlinks)
    unless `--force` is passed, listing all conflicting paths in the error message.
  - Reject symlinked or junctioned parent directories (and auto-selected child directories)
    that resolve outside the target root, and reject non-directory collisions at planned
    parent paths or directory collisions at planned file paths.
  - Write with exclusive creation (`"x"`) when `--force` is not set; with `--force`, unlink
    any existing destination symlink before writing so writes never follow a link outside the
    project directory.
- **Editable-install filtering:** When copying `project-starter/` from a local source
  checkout, skip caches, lockfiles, and secrets (`.git`, `.venv`, `__pycache__`,
  `.ruff_cache`, `.pytest_cache`, `.mypy_cache`, `uv.lock`, `.coverage`, `htmlcov`,
  `secrets.toml`, `.env`, `.env.*`, `*.py[cod]`), matching `lib/MANIFEST.in`.
- **Next steps & immediate launch:**
  - Detect `uv` via `shutil.which("uv")`. Print `cd <dir>` (when not `.`), `uv sync` (for
    `advanced` with `uv`), and `uv run streamlit run streamlit_app.py` (or
    `streamlit run streamlit_app.py` without `uv`), with platform-appropriate shell quoting.
  - For `advanced`, also print an optional `uv run streamlit skills` / `streamlit skills`
    hint (omitting `--yes` so users confirm the detected project root if nested inside an
    enclosing Git repository).
  - If the user confirms `"Run the app now?"` interactively, `os.chdir` to the created
    project directory before launching `_main_run("streamlit_app.py")` so
    `.streamlit/config.toml`, `app_pages/`, and `utils/` resolve against the new project.
- **Cost (`$52 Pay Only for What You Use`):** `cli.py` imports `streamlit.web.init` lazily
  inside `main_init`, adding zero import-time or runtime overhead to `streamlit run`.
- **Compatibility (`$42 Behavioral Compatibility Is API Compatibility`):**
  - Intentional breaking changes to call out in release notes and CLI docs:
    1. Replaces `requirements.txt` with `pyproject.toml` and `.gitignore`.
    2. Omitting `DIRECTORY` in a non-empty cwd creates a subdirectory (`my-app/` by default)
       instead of writing into `.` (`streamlit init .` restores in-place placement).
    3. Existing files now fail instead of being overwritten silently (`--force` restores
       overwrite behavior).
    4. Non-TTY stdin no longer reads `"Run the app now?"` from piped input (for example,
       `echo y | streamlit init` no longer launches Streamlit).
  - `project-starter/` becomes part of the `streamlit init --template advanced` CLI contract;
    placeholder strings and shipped file lists are guarded by unit and packaging tests.

## Out of Scope (Future Work)

- Exposing domain UI templates (`assets/templates/apps/*`) or theme presets
  (`assets/templates/themes/configs/*`) through `streamlit init`.
- Running `git init`, `uv sync`, or `streamlit skills` automatically inside `streamlit init`.
- Generating legacy `requirements.txt` via a CLI flag.
- CLI usage telemetry for `streamlit init`.

## Checklist

| Item | ✅ or comment |
|---|---|
| Works on SiS, Cloud, etc? | ✅ Local CLI scaffolding command only; generated `pyproject.toml` works with `uv` (`uv sync` produces `uv.lock` for Cloud) and standard Python tooling |
| No breaking API changes | ⚠️ Intentional CLI behavior changes documented under Behavioral Contract (`requirements.txt` → `pyproject.toml`, overwrite refusal without `--force`, non-empty cwd nesting, non-TTY default handling) |
| No new dependencies | ✅ Uses existing Click dependency and Python stdlib |
| Metrics collected | None — local CLI scaffolding only; no new CLI telemetry proposed |
| Any security/legal impact? | Low — local filesystem writes only; guards against symlink/junction escapes and skips local secret files on editable installs |
| Any docs changes needed? | ✅ Update `streamlit init` CLI reference on docs.streamlit.io, release notes, and bundled skill references (`cli.md`, `environment-setup.md`, `SKILL.md`) |
