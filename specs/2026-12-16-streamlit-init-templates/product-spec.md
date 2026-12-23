---
author: lukasmasuch
created: 2026-12-16
---

# `streamlit init` Templates & Modern Project Scaffolding

## Summary

Modernize `streamlit init` to scaffold `pyproject.toml`-based projects from two templates
(`simple` for a quick single-file starter and `advanced` for a multipage project with
linting, type checking, tests, and agent guidance), with interactive prompts, scriptable
`--yes` / `--force` flags, and overwrite protection. Simplify the bundled `project-starter/`
template to standard-library-only sample code so `streamlit init --template advanced` and
coding agents share a single source of truth.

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
- **No one-command way to start from `project-starter/`:** The `project-starter/` template
  already ships inside the `streamlit` wheel, but humans have no CLI command to scaffold it
  and coding agents must copy 12 files manually and remember to rename `AGENTS.template.md`
  to `AGENTS.md`.
- **Heavy sample domain code in `project-starter/`:** `project-starter/` currently ships a
  synthetic regional-sales BI dashboard (~350 lines across 6 files) with `pandas` and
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
├── pyproject.toml      # name, version="0.1.0", requires-python=">=3.11", dependencies=["streamlit"], [tool.uv] package=false
├── .gitignore          # Secrets (.streamlit/secrets.toml, .env files except .env.example), .venv/, Python and OS caches
└── streamlit_app.py    # st.set_page_config, st.title with Material icon, st.markdown
```

Including `requires-python = ">=3.11"` prevents `uv` from emitting a missing-version
warning on every command.

#### `advanced`

Copies directly from the bundled `assets/templates/project-starter/` directory (single
source of truth—no duplicate template copy in the package):

- Renames `AGENTS.template.md` → `AGENTS.md` (the wheel keeps the `.template.md` suffix so
  coding agents scanning `site-packages` do not auto-load template rules).
- Replaces `name = "streamlit-project-starter"` in `pyproject.toml` with the normalized
  project slug, and replaces `# Streamlit project starter` in `README.md` with the formatted
  display name.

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

The simplified `advanced` app code uses only Streamlit and the Python standard library (no
`pandas` or `numpy` imports), so `streamlit init` can launch the generated app immediately
in the caller's active environment without running `uv sync` first. Its `pyproject.toml`
declares `dependencies = ["streamlit[performance]"]`.

### Interactive Flow

```text
$ streamlit init        # run from a non-empty folder, such as ~/projects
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

### Behavioral Contract

- **Target resolution, prompts & name normalization:**
  - When `DIRECTORY` is provided (including `.` or relative paths), derive the project name
    from the resolved directory basename and skip the project-name prompt. Reject an
    explicitly empty or whitespace-only `DIRECTORY` (such as `""` or `"   "`) with an error
    pointing callers to `.` if they meant the current directory (`$4`, `$23`, `$48`).
  - When `DIRECTORY` is omitted in an effectively empty current working directory (cwd)
    containing at most `.git`, `.venv`, `venv`, `.DS_Store`, `Thumbs.db`,
    `.python-version`, `.vscode`, and `.idea`, scaffold in place and use the cwd basename as
    the default project name (both for the interactive prompt and under `--yes`/non-TTY).
  - When `DIRECTORY` is omitted in a non-empty cwd, default the project name to `"my-app"`
    and target `./<slug>`. If `./<slug>` already exists (as a directory, file, or symlink),
    fail even when `--force` is passed, instructing the user to pass `DIRECTORY` explicitly
    or choose a different project name (`$23`, `$48`).
  - Passing `--template` without `--yes` skips only the template prompt; project name (if
    `DIRECTORY` is omitted) and `"Run the app now?"` are still prompted interactively.
  - Package names normalize to lowercase PEP 508 kebab-case slugs (`[a-z0-9-]`), falling
    back to `"my-app"` when empty, and mapping `"streamlit"` to `"streamlit-app"` to avoid a
    self-dependency in `pyproject.toml`.
  - Display-name formatting (used for the `simple` app title and the `advanced` `README.md`
    heading; the `advanced` app keeps its page titles):
    - Preserve explicit mixed-case titles without hyphens or underscores (e.g.,
      `"Sales Dashboard"`, `"MyApp"`).
    - Otherwise replace hyphens, underscores, and extra whitespace with single spaces and
      capitalize the first character (`"my-app"` → `"My app"`).
    - Write the title into generated Python source as a valid string literal (escaping
      quotes, backslashes, and control characters) while keeping non-ASCII characters and
      emoji readable, and write generated files as UTF-8.
- **Overwrite and path safety (`$48 Secure by Default`, `$23 Fail Fast, Fail Helpfully`):**
  - Validate all planned parent directories and destination paths before writing any file.
  - Refuse to overwrite existing files or symlinks (including broken/dangling symlinks)
    unless `--force` is passed; the error lists all conflicting paths and advises passing
    `--force` to overwrite or choosing a different target directory. All template files use
    this uniform rule (no silent skip of `.gitignore` or `README.md`, so secret-ignore rules
    are never omitted unexpectedly).
  - Never write outside the target directory, with or without `--force`: reject symlinked or
    junctioned parent directories that resolve outside the target root, reject non-directory
    collisions at planned parent paths or directory collisions at planned file paths, and
    under `--force` replace any existing destination symlink rather than writing through it.
- **Editable-install filtering:** When copying `project-starter/` from a local source
  checkout, copy only regular files (skipping source symlinks). Exclude `.venv`,
  `.ruff_cache`, `.pytest_cache`, `.mypy_cache`, `uv.lock`, `secrets.toml`, `.env`,
  `.env.*`, `*.py[cod]`, and `.DS_Store` (matching `lib/MANIFEST.in`), while keeping
  `.env.example` (matching `project-starter/.gitignore`). Also exclude `.git`,
  `__pycache__`, `.coverage`, and `htmlcov` as additional local-checkout artifacts. Match
  exclusion names (including secret files and the `.env.example` exception)
  case-insensitively so mixed-case files such as `.streamlit/Secrets.toml` are never copied
  on macOS or Windows.
- **Next steps & immediate launch:**
  - Print runnable next steps with platform-appropriate shell quoting: `cd <dir>` (when not
    `.`), `uv sync` for `advanced` when `uv` is on `PATH`, and
    `uv run streamlit run streamlit_app.py` (or `streamlit run streamlit_app.py` without
    `uv`). Including `uv sync` for `advanced` generates `uv.lock` and populates `.venv` with
    dev tools before opening an editor or deploying.
  - For `advanced`, also print an optional `uv run streamlit skills` / `streamlit skills`
    hint without `--yes` (and drop `--yes` from human-facing `project-starter/README.md` as
    well) so humans confirm the detected project root interactively when nested inside an
    enclosing Git repository.
  - `AGENTS.template.md` keeps `uv run streamlit skills --yes` because coding agents run in
    non-TTY shells where `--yes` is required, and advises agents to run `git init` or verify
    the enclosing Git root before installing skills in a nested directory.
  - If the user confirms `"Run the app now?"` interactively, launch the app with the
    created project directory as the working directory so `.streamlit/config.toml`,
    `app_pages/`, and `utils/` resolve against the new project.
- **Cost (`$52 Pay Only for What You Use`):** Load `streamlit init` lazily on invocation so
  `streamlit run` and other CLI commands pay zero import-time or runtime overhead.
- **Compatibility (`$42 Behavioral Compatibility Is API Compatibility`):**
  - Because `streamlit init` is a one-shot scaffolding command rather than a runtime library
    API, these changes ship without a deprecation period (deliberate deviation from
    `$25 Graceful Evolution`). Release notes and CLI docs will call out all five breaking
    changes, Community Cloud deployment notes for `simple` users without `uv.lock`, and
    `pip` setup for non-`uv` users of `advanced` (`pip install "streamlit[performance]"`
    followed by `pip install --group dev` on `pip` 25.1+, rather than `pip install .`,
    because `pyproject.toml` omits `[build-system]` and `[tool.uv] package = false` applies
    only to `uv`):
    1. Replaces `requirements.txt` with `pyproject.toml` and `.gitignore`.
    2. Omitting `DIRECTORY` in a non-empty cwd creates a subdirectory (`my-app/` by default)
       instead of writing into `.` (`streamlit init .` restores in-place placement).
    3. Existing files now fail instead of being overwritten silently (`--force` replaces
       conflicting template files wholesale—including `pyproject.toml` and `.gitignore`,
       which the old command did not touch—so pass a fresh target directory if those files
       must be kept).
    4. Non-TTY stdin no longer reads `"Run the app now?"` from piped input (for example,
       `echo y | streamlit init` no longer launches Streamlit).
    5. Launching immediately from `"Run the app now?"` uses the new project directory as the
       working directory rather than the caller's original cwd, so `.streamlit/config.toml`
       and `secrets.toml` in the original cwd are no longer picked up (running
       `streamlit run <dir>/streamlit_app.py` from the original directory preserves the old
       lookup).
  - `project-starter/` becomes part of the `streamlit init --template advanced` CLI contract;
    unit and packaging tests guard its placeholder strings and shipped file list.

## Alternatives Considered

### 1. Template scope

- **Option 1: Two presets (`simple` and `advanced`)** ✅ PREFERRED
  - Pros: Preserves 10-second onboarding for single-file prototypes (`$1`, `$2`) while
    giving production repos and coding agents one-command access to `project-starter/`.
    Using `--template` as a string enum (`$16`) leaves room to add presets later without
    breaking the CLI. `simple` / `advanced` is a short, memorable pairing contrasting a
    minimal starter with a full project setup.
  - Cons: Two code paths (`simple` generated inline, `advanced` copied from bundled
    `project-starter/`). Naming trade-off (`$8`): `simple`/`advanced` describes complexity
    rather than layout (unlike `single-file`/`multipage` or `minimal`/`project`), which is
    worth confirming before shipping permanent CLI preset names.
- **Option 2: Replace `streamlit init` with only `project-starter/`**
  - Pros: Single output layout.
  - Cons: Too heavy (12 files, 4 subdirectories) for quick scripts and tutorials.
- **Option 3: Expose all 10 domain UI templates from `assets/templates/apps/` and themes**
  - Pros: Richer wizard.
  - Cons: Expands CLI maintenance surface prematurely (`$4 Start Minimal, Ship Fast`) and
    couples domain demo templates to permanent CLI flags.

### 2. Dependency manifest (`pyproject.toml` vs `requirements.txt`)

- **Option 1: Generate `pyproject.toml` (and `.gitignore`), dropping `requirements.txt`** ✅ PREFERRED
  - Pros: Matches PEP 621, `uv`, and `references/environment-setup.md`; avoids creating two
    competing dependency files that drift out of sync.
  - Cons:
    - Deliberate breaking change (`$42`) for workflows running
      `pip install -r requirements.txt` immediately after `streamlit init`.
    - Community Cloud compatibility (`$36`): Community Cloud treats a standalone
      `pyproject.toml` as Poetry input (rather than PEP 621 `uv` input) and requires a
      committed `uv.lock` for `uv`-based deployments—or an explicit `requirements.txt`.
      Default `simple` users without `uv` on `PATH`—and even users with `uv` who accept
      `"Run the app now? [Y/n]:"` (`Y`) rather than running `uv run`/`uv lock`—end up with a
      standalone `pyproject.toml` and no `uv.lock`, so deploying to Community Cloud requires
      either running `uv lock` / `uv sync` and committing `uv.lock` or adding a
      `requirements.txt`. CLI docs and release notes will call this out explicitly rather
      than adding platform-specific deploy hints to the default CLI output (unless
      maintainers prefer a short deploy hint or Option 2).
    - Streamlit in Snowflake (SiS) container runtime (`$36`): accepts `pyproject.toml` as a
      manifest format (`uv.lock` recommended for reproducibility), but has no default
      public package-index access, so dependencies such as `advanced`'s
      `streamlit[performance]` require a configured package source per the
      [SiS dependency guidance](https://docs.snowflake.com/en/developer-guide/streamlit/app-development/dependency-management).
- **Option 2: Keep `requirements.txt` for `simple` and use `pyproject.toml` for `advanced`**
  - Pros: Preserves legacy `simple` output and out-of-the-box Community Cloud deployment for
    beginners without `uv`.
  - Cons: Fragments Streamlit's own packaging guidance across the two templates.

### 3. Target directory when `DIRECTORY` is omitted in a non-empty current working directory (cwd)

- **Option 1: Scaffold in place when cwd is empty; create `./<slug>` (`my-app/` by default) when non-empty** ✅ PREFERRED
  - Pros: Matches `mkdir foo && cd foo && streamlit init`, including after creating a local
    `.venv`/`venv`, pinning Python, or opening the folder in an editor (ignoring `.git`,
    `.venv`, `venv`, `.DS_Store`, `Thumbs.db`, `.python-version`, `.vscode`, and `.idea`).
    Prevents `streamlit init` in a workspace root such as `~/projects` from scattering files
    there. To initialize inside an existing non-empty repo (such as a freshly cloned repo
    with `README.md` or `LICENSE`), pass `streamlit init .` explicitly.
  - Cons:
    - In an empty cwd, changing the prompted project name updates `pyproject.toml` and the
      app title in place rather than creating a subfolder.
    - In a freshly cloned repo with `README.md` or `.gitignore`, omitting `.` nests the
      project in `./my-app/`, and `streamlit init .` stops at the overwrite guard if a file
      in the selected template already exists unless `--force` is passed.
- **Option 2: Always write in place unless planned files conflict**
  - Pros: Works in freshly cloned repos with `README.md` when using `simple`.
  - Cons: Pollutes non-project working directories (such as `$HOME` or `~/projects`) with
    `pyproject.toml`, `.gitignore`, and `streamlit_app.py`.

### 4. Non-TTY and `--yes` behavior vs. `streamlit skills`

- **Option 1: Both `--yes` and non-TTY stdin use defaults and skip launching the app** ✅ PREFERRED
  - Pros: Commands like `streamlit init my-app --template advanced` work cleanly in scripts,
    CI, and coding-agent shells without failing on missing `--yes` or hanging on a blocking
    web server (fixing today's EOF abort when stdin is closed).
  - Cons: Deliberately differs from `streamlit skills` (`$10 Same Name, Same Behavior`),
    which fails in non-TTY without `--yes` because it writes to user/repo agent config
    directories. Here, `--yes` also declines the interactive `"Run the app now?"` prompt
    because launching a blocking server is never desirable in non-interactive runs. The
    `--help` output and CLI docs call out both differences explicitly.
- **Option 2: Error in non-TTY unless `--yes` is passed (exact `streamlit skills` parity)**
  - Pros: Identical non-TTY rule across `skills` and `init`.
  - Cons: Forces `--yes` even on unambiguous invocations such as `streamlit init my-app`
    (which today fail on EOF unless `n` is piped to stdin).

## Out of Scope (Future Work)

- Exposing domain UI templates (`assets/templates/apps/*`) or theme presets
  (`assets/templates/themes/configs/*`) through `streamlit init`.
- Running `git init`, `uv sync`, or `streamlit skills` automatically inside `streamlit init`.
- Generating legacy `requirements.txt` via a CLI flag.
- CLI usage telemetry for `streamlit init`.

## Checklist

| Item | ✅ or comment |
|---|---|
| Works on SiS, Cloud, etc? | ⚠️ Local CLI command only. The generated `pyproject.toml` works with local `uv`, but Community Cloud needs a committed `uv.lock` or a `requirements.txt`, and SiS needs a configured package source; see Alternative 2 |
| No breaking API changes | ⚠️ Five intentional CLI behavior changes; see Compatibility under Behavioral Contract |
| No new dependencies | ✅ Uses existing Click dependency and Python stdlib |
| Metrics collected | None — local CLI scaffolding only; no new CLI telemetry proposed |
| Any security/legal impact? | Low — local filesystem writes only; rejects blank `DIRECTORY`, guards against symlink/junction escapes, and skips local secret files on editable installs |
| Any docs changes needed? | ✅ Update `streamlit init` CLI reference on docs.streamlit.io, release notes, and bundled skill references (`cli.md`, `environment-setup.md`, `SKILL.md`, `assets/templates/README.md`) |
