# Contributing to Streamlit

Thanks for your interest in helping improve Streamlit! 🎉

**If you are looking for Streamlit's documentation, go here instead: <https://docs.streamlit.io>**

> [!IMPORTANT]
> We have paused accepting pull requests from outside the Streamlit maintainer team.
> AI coding tools have increased PR volume beyond what we can review sustainably, while detailed
> issues give maintainers a more effective starting point for improving Streamlit.

There are still many valuable ways to contribute to Streamlit and help shape what we build next.

## Ways to contribute

### Report a bug

[Search existing issues](https://github.com/streamlit/streamlit/issues) first. If the bug has not
already been reported, [open a bug report](https://github.com/streamlit/streamlit/issues/new?template=bug_report.yml)
that includes:

1. A clear, descriptive title.
2. What you expected to happen and what happened instead.
3. Numbered, specific steps that reproduce the problem.
4. The smallest self-contained Streamlit app that demonstrates the problem, when possible.
5. Your Streamlit and Python versions, operating system, and browser for frontend issues.
6. Relevant tracebacks, logs, screenshots, or screen recordings.

Minimal, reproducible examples help maintainers investigate bugs much more quickly.
For security vulnerabilities, follow our [security policy](./SECURITY.md) instead of opening a
public issue.

### Request a feature

[Search existing feature requests](https://github.com/streamlit/streamlit/issues?q=is%3Aissue+label%3Atype%3Aenhancement)
first. If your idea has not already been suggested,
[open a feature request](https://github.com/streamlit/streamlit/issues/new?template=feature_request.yml)
that includes:

1. The problem or use case you want to solve.
2. The outcome you would like, including an example API or mockup when useful.
3. Alternatives and workarounds you have tried.
4. Any examples, references, or other context that clarify the request.

Detailed feature requests help us understand community needs and prioritize our roadmap.

### Suggest a documentation improvement

[Search existing documentation issues](https://github.com/streamlit/streamlit/issues?q=is%3Aissue+label%3Atype%3Adocs)
first. If the issue or improvement has not already been reported,
[open a documentation improvement request](https://github.com/streamlit/streamlit/issues/new?template=docs_improvement.yml)
that includes:

1. A clear, descriptive title and summary of what is incorrect, outdated, or missing.
2. A link to the relevant documentation page on [docs.streamlit.io](https://docs.streamlit.io), when applicable.
3. The Streamlit feature, command, or topic involved, when applicable.
4. What you think the documentation should say or cover, if you have a suggestion in mind.

### Help improve existing issues and specs

- Add relevant details to [existing issues](https://github.com/streamlit/streamlit/issues?q=is%3Aissue%20state%3Aopen%20sort%3Areactions-%2B1-desc),
  such as a new reproduction, environment information, use case, or workaround.
- Answer open questions from maintainers when you have firsthand knowledge that can help.
- React with a 👍 to the initial post of bugs and feature requests that matter to you. Please use
  reactions instead of adding "+1" or "same" comments.
- Review [open specs](https://github.com/streamlit/streamlit/issues?q=state%3Aopen%20label%3Achange%3Aspec)
  and comment with concrete feedback about the use case, proposed API, design, or tradeoffs.

### Extend the Streamlit ecosystem

- Build a [custom Streamlit Component](https://docs.streamlit.io/develop/concepts/custom-components/components-v2)
  and [publish it to PyPI](https://docs.streamlit.io/develop/concepts/custom-components/components-v2/package-based#publishing-your-package)
  so the community can use it.
- Contribute reusable utilities to the community-maintained
  [streamlit-extras project](https://github.com/arnaudmiribel/streamlit-extras).
- Help other users in the [Streamlit community forum](https://discuss.streamlit.io) or on
  [Stack Overflow](https://stackoverflow.com/questions/tagged/streamlit).

## Community discussion expectations

Help us keep GitHub issues and PR threads readable and actionable.

- Keep comments **relevant and constructive**. Add new information (a minimal repro, logs, screenshots, answers to maintainer questions, or review follow-ups).
- Avoid low-signal replies like **"+1" / "same"**. Use GitHub reactions instead.
- **No spam or promotion.** Do not post recruiting links, unsolicited links to third-party products/services, link-only replies, or repeated off-topic advertising.
- Avoid duplicate comments that only restate existing points (including copy/paste or light paraphrasing). If you have nothing new to add, consider using a reaction instead of commenting.

Maintainers may hide, edit, or delete comments that don’t contribute to the discussion, lock threads, limit interactions, and take other moderation actions when needed. Repeated or severe abuse may result in restrictions or bans. See our [Code of Conduct](./CODE_OF_CONDUCT.md).

## Development guide for maintainers

The rest of this guide covers local development, testing, and pull requests for the Streamlit
maintainer team.

### Pull request expectations

- Properly fill out the [PR template](./.github/pull_request_template.md) with concrete details (not placeholders).
- Keep PRs narrowly scoped. If your changes are broad, split them into smaller, reviewable PRs.
- Address prior review feedback before requesting another review cycle.
- Please respond to requested changes or maintainer questions within 14 days. If you need more time, leave a short status comment.
- If you open additional PRs while prior feedback remains unaddressed, maintainers may pause or close review of newer PRs until earlier feedback is handled.
- Repeated non-response may result in newer PRs being deprioritized or closed.

### Expectations for AI-assisted contributions

We welcome responsible use of AI-assisted tools in this repository. AI can help contributors move faster, but it does not replace author ownership. If you open a PR, you are responsible for the correctness, scope, testing, and maintainability of that change.

### Maintainer discretion for repeated low-quality patterns

To protect maintainer bandwidth and keep the process fair for active contributors, maintainers may take stricter action when a contributor repeatedly submits low-quality or non-responsive PRs, spams issues/PRs with low-signal or duplicative comments, or posts promotional/spam links. This may include deprioritizing reviews, requesting that existing feedback be resolved first, closing PRs, removing disruptive content, locking threads, limiting interactions, or other GitHub moderation actions. When necessary, we also reserve the right to protect the project and community up to and including banning users in severe or repeated abuse cases.

## AI Agent Skills and Subagents

This repository includes skills and subagents in `.claude/` usable with Claude Code and Cursor to assist AI coding agents with common development tasks. Skills are invoked automatically based on their description, but can also be triggered manually via `/skill-name` (e.g., `/checking-changes`).

### Skills

| Skill | When to use |
|-------|-------------|
| `checking-changes` | After making backend or frontend changes, before committing |
| `assessing-external-test-risk` | When reviewing branch or PR changes to decide whether `@pytest.mark.external_test` coverage is needed for externally hosted or embedded scenarios |
| `debugging-streamlit` | When testing code changes, investigating bugs, or checking UI behavior |
| `discovering-make-commands` | To list available `make` commands for build, test, lint, or format tasks |
| `fixing-streamlit-ci` | When CI checks fail on your branch or PR and you need to diagnose and fix errors |
| `fixing-flaky-e2e-tests` | When E2E tests fail intermittently, show timeout errors, have snapshot mismatches, or exhibit browser-specific failures |
| `fixing-develop-ci` | When push CI fails on a commit merged into `develop`: reruns transient failures, fixes real breakages in a PR, or reports what needs a maintainer |
| `fixing-nightly` | When a nightly build fails: reruns transient failures, fixes real breakages in a PR, or reports what needs a maintainer |
| `fixing-ci-annotations` | When passing CI jobs on `develop` report warnings, deprecations, or tool notices as check-run annotations |
| `implementing-feature` | When you have a spec folder, URL, or GitHub issue to implement end-to-end, or want the next papercut enhancement selected automatically |
| `implementing-bug-fix` | When you have a GitHub bug issue to reproduce and fix end-to-end, or want the next feasible confirmed P0-P3 bug selected automatically |
| `understanding-streamlit-architecture` | When debugging cross-layer issues, understanding how features work end-to-end, or onboarding to the codebase |
| `creating-pull-requests` | When changes are ready to be submitted as a PR with proper labels and formatting |
| `addressing-pr-review-comments` | When a PR has reviewer feedback to address, including inline and general PR comments |
| `updating-internal-docs` | After significant codebase changes to review and update internal documentation |
| `sharing-pr-agent-artifacts` | When you have agent-generated artifacts (specs, plans) relevant for the current PR to share for reviewing |
| `writing-spec` | When designing new API commands, widgets, or significant changes that need team review before implementation |
| `finalizing-pr` | When changes are ready to merge — runs quality checks, simplifies code, and creates/updates the PR |
| `generating-changelog` | When preparing release notes between two git tags |
| `releasing-streamlit` | Explicit `/releasing-streamlit <version>` only: drives a core or patch release from `wiki/release-process.md`, checking what is already done and pausing at each human gate |
| `improving-frontend-coverage` | When you want to systematically improve frontend test coverage with high-value test cases |
| `improving-python-coverage` | When you want to systematically improve Python test coverage with high-value test cases |
| `reviewing-readability` | When reviewing a PR, branch, or changes for comment, docstring, and naming readability — produces findings with concrete proposed rewrites |
| `reviewing-pr-description` | When reviewing a PR's title and description for clarity and conciseness |

### Subagents

Subagents run autonomously in a fresh context, which optimizes for context size and cost. They can be triggered manually via `/subagent-name` (e.g., `/reviewing-local-changes`).

| Subagent | When to use |
|----------|-------------|
| `reviewing-local-changes` | When you want a code review of the current branch's changes for quality, security, best practices, and product/API alignment |
| `simplifying-local-changes` | When you want to simplify and refine code for clarity and maintainability |
| `fixing-pr` | When a PR needs CI fixes, merge-conflict resolution against its base branch, review feedback handling, and validation before merge |
| `qa-testing-feature` | After implementing a feature to perform comprehensive QA testing before finalizing a PR |

### Bundled user-facing skills

Streamlit ships user-facing skills with the library under `lib/streamlit/.agents/skills/` (for example, `developing-with-streamlit`). When adding or editing those skills, follow [`lib/streamlit/.agents/skills/AGENTS.md`](./lib/streamlit/.agents/skills/AGENTS.md).

## Style Guide

We use [Oxfmt](https://oxc.rs/docs/guide/usage/formatter), [Oxlint](https://oxc.rs/docs/guide/usage/linter), and [Ruff](https://github.com/astral-sh/ruff) to format and lint code. For other conventions, read [Streamlit's style guide](./wiki/code-style-guide.md).

## How to build Streamlit

### 1. Set up your base environment

#### MacOS

```bash
# Some Apple dev tools (developer.apple.com/downloads)
$ xcode-select --install

# Install Homebrew
$ /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

# (Recommended) Install GitHub CLI - used by AI agents for PR and issue management
$ brew install gh

# (Recommended) Install ripgrep - used by AI agents for fast log/code search
$ brew install ripgrep
```

Install a [compatible Protobuf compiler](#protoc-version-is-too-old-or-incompatible-with-the-python-protobuf-package).

**Installing nvm**

We recommend that you [manage your nodejs installation with nvm](https://github.com/nvm-sh/nvm#install--update-script).
Install `nvm` now using those instructions. In step 2 ("Grab the code") you will install the Node version pinned in `.nvmrc` and enable Corepack (Yarn ships via Corepack).

#### Ubuntu

```bash
# Install some essentials
$ sudo apt-get update
$ sudo apt-get install -y sudo make build-essential curl git rsync unzip protobuf-compiler libprotobuf-dev

# Install nvm (Node version from .nvmrc is installed after cloning)
$ curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
$ source ~/.bashrc

# Install uv for Python
$ curl -LsSf https://astral.sh/uv/install.sh | sh

# (Recommended) Install GitHub CLI - used by AI agents for PR and issue management
# See https://cli.github.com/ for installation instructions

# (Recommended) Install ripgrep - used by AI agents for fast log/code search
$ sudo apt-get install -y ripgrep
```

#### Rocky Linux / RHEL / Fedora

```bash
# Install some essentials
$ sudo dnf install -y make gcc-c++ curl git rsync unzip protobuf-compiler protobuf-devel

# Install nvm (Node version from .nvmrc is installed after cloning)
$ curl -o- https://raw.githubusercontent.com/nvm-sh/nvm/v0.40.3/install.sh | bash
$ source ~/.bashrc

# Install uv for Python
$ curl -LsSf https://astral.sh/uv/install.sh | sh

# (Recommended) Install GitHub CLI - used by AI agents for PR and issue management
# See https://cli.github.com/ for installation instructions

# (Recommended) Install ripgrep - used by AI agents for fast log/code search
$ sudo dnf install -y ripgrep
```

> [!NOTE]
> If you're not on Debian, Ubuntu, or macOS, `make python-init` skips `playwright install --with-deps`. That command only officially supports those platforms. Browser binaries still download fine. If e2e tests later complain about missing system libraries, grab them through your package manager. See Playwright's [system requirements](https://playwright.dev/python/docs/intro#system-requirements) for the list. To force or skip the deps step, set `INSTALL_PLAYWRIGHT_DEPS=true` or `false`.

#### Windows

Streamlit's development setup is pretty Mac- and Linux-centric. If you're doing Streamlit development on Windows, we suggest using our [devcontainer](./.devcontainer) via Github Codespaces or locally via VS Code. Alternatively, you can also spin up a Linux VM (e.g. via [VirtualBox](https://www.virtualbox.org/), which is free); or your own Linux Docker image; or using Microsoft's WSL ("Windows Subsystem for Linux").

### 2. Grab the code

_(You probably already know how to do this, but just in case...)_

First fork [the repo](https://github.com/streamlit/streamlit) via the UI on Github and then do the following:

```bash
git clone https://github.com/${YOUR_NAME}/streamlit.git
cd streamlit
git remote add remote https://github.com/streamlit/streamlit.git
git checkout develop
git checkout -b ${BRANCH_NAME}
```

From the repo root, install the Node version pinned in `.nvmrc` and enable Corepack:

```bash
nvm install
corepack enable

# Re-activate the pinned version in new shells with `nvm use`,
# or make it your default with `nvm alias default $(cat .nvmrc)`.
```

On macOS you may need to `brew install corepack` depending on how you installed Node.

### 3. Create a new Python environment

We use [uv](https://docs.astral.sh/uv/) to manage Python dependencies and virtual environments. Use a version allowed by `[tool.uv].required-version` in `pyproject.toml`. If you don't have uv installed, you can install it with:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

The committed `uv.lock` is the source of truth for development and normal CI environments. It does not lock dependencies for users installing the published Streamlit wheel; those remain governed by the ranges in `lib/pyproject.toml`.

The virtual environment and dependencies will be automatically created and managed when you run `make all-dev` in the next step. uv creates a `.venv` directory in the repository root.

You can also install one explicit final environment:

| Environment | Command |
|---|---|
| Runtime only | `PYTHON_DEPENDENCY_GROUP=runtime make python-init` |
| Unit/E2E tests | `PYTHON_DEPENDENCY_GROUP=test make python-init` |
| Development (tests plus lint, types, and release tools) | `make python-init` |
| Integration tests | `PYTHON_DEPENDENCY_GROUP=integration make python-init` |

These commands exact-sync the same `.venv`, so switching selections mutates it. Set a distinct `UV_PROJECT_ENVIRONMENT` path for each selection if you need simultaneous environments.

## How to develop Streamlit

The basic developer workflow is that you run a React development server (default port `3000`) in one terminal and run Streamlit CLI commands in another terminal.

### 1. One-time setup

```bash
make all-dev
```

For Python-only development with the default dev group, generate the Python
protobufs after installing the dependencies. This setup skips the browser install
and the frontend build.

```bash
INSTALL_PLAYWRIGHT=false make python-init
make protobuf-python
```

### 2. Build the frontend

```bash
make frontend
```

### 3. Start the dev server (hot-reloading)

The easiest way to start the dev server from the terminal, is to run:

```bash
make frontend-dev
```

> [!Note]
> This server defaults to port `3000` rather than `8501` (i.e. Streamlit's production port), but you can change it with `VITE_PORT` (or `PORT`), for example: `VITE_PORT=3002 make frontend-dev`.
> To point the frontend dev server at a different backend, set `DEV_SERVER_BACKEND_URL`, for example: `DEV_SERVER_BACKEND_URL=http://localhost:8502 make frontend-dev`.
> The server automatically updates when frontend code changes (hot-reloading).

### 4. Run Streamlit

Open another terminal and run Streamlit using `uv run`:

```bash
# Run any Streamlit command, such as:
uv run streamlit hello
```

### 5. What to do when you modify some code

#### When you modify JS, or CSS code

Since we use that awesome dev server above, when you change any JS/CSS code everything should automatically _just work_ without the need to restart any of the servers.

#### When you modify Python code

When you modify Python code, you should kill the old Streamlit server, if any (<key>ctrl-c</key> on the terminal) and then restart it.

#### When you update protobufs

If you ever modify our protobufs, you'll need to run the command below to compile
the protos into libraries that can be used in Python and JS:

```bash
make protobuf
```

#### When Javascript or Python dependencies change

```bash
make init
```

> [!IMPORTANT]
> If your change updates `frontend/yarn.lock` (for example, after adding or upgrading dependencies), run `cd frontend && yarn dedupe` before committing. Our `scripts/check_yarn_dedupe.sh` hook enforces this locally (via pre-commit) and in CI, so handling it upfront keeps your PR green.

For Python dependencies, edit the relevant `pyproject.toml`, run `uv lock`, review the generated lock diff, and commit both files. Use `uv lock --upgrade-package <package>` for a targeted upgrade, `uv lock --upgrade` for a full compatible upgrade, and `uv lock --check` to verify manifest consistency. Do not hand-edit `uv.lock`.

### 6. Running tests

You should always write unit tests and end-to-end tests! This is true for new features, but also for bugs; this way when you fix a bug you can be sure it will not show up again. So bug-fixing is actually a great way to increase our test coverage where it actually matters.

#### Python unit tests

- Run all with:

  ```bash
  make python-tests
  ```

- Run a specific test file with:

  ```bash
  uv run pytest lib/tests/streamlit/the_test_name.py
  ```

- Run a specific test inside a test file with:

  ```bash
  uv run pytest lib/tests/streamlit/the_test_name.py -k test_that_something_works
  ```

- Integration tests need the `integration` dependency group (Snowflake, Polars, Pydantic, and others). Some also need Snowflake credentials described in [test utils](./lib/tests/testutil.py). They are skipped by default.

  Install the integration environment, then run `make python-integration-tests`. Do not use a bare `uv run pytest --require-integration`: a default `uv run` re-syncs to the `dev` group and drops integration-only packages.

  ```bash
  PYTHON_DEPENDENCY_GROUP=integration make python-init
  make python-integration-tests
  ```

#### JS unit tests

- Run all with:

  ```bash
  make frontend-tests
  ```

- Run specific tests:

  ```bash
  cd frontend
  yarn workspace @streamlit/lib test src/path/to/test_file.test.ts
  ```

NOTE: Making changes to a react component may cause unit snapshot tests (which are designed to catch unintended changes to jsx/tsx components) to fail. Once you've double-checked that all of the changes in the failing snapshot test are expected, you can follow the prompts that appear after running `make frontend-tests` to update the snapshots, check them into source control, and include them in your PR.

#### End-to-end tests

You can find information about our e2e testing setup [here](./wiki/running-e2e-tests.md).

### 7. Formatting, linting, and type-checking

We've set up various formatting, linting, and type-checking rules that our Continuous Integration checks to maintain code quality and consistency. Before merging a Pull Request, all formatting and linting rules must be satisfied and passed successfully.

### Python

For Python, we use [ruff](https://github.com/astral-sh/ruff) for formatting & linting and [mypy](https://github.com/python/mypy) plus [ty](https://github.com/astral-sh/ty) for type-checking.

#### Formatting

To format all Python code & sort the imports, run the following command:

```bash
make python-format

```

Alternatively, you can use `uv run ruff format` directly.

#### Linting

To run the linter, use the command below:

```bash
make python-lint

```

Alternatively, you can use `uv run ruff check` directly.

#### Type-checking

For type-checking, run:

```bash
make python-types
```

### JavaScript / TypeScript

For JavaScript and TypeScript, use Oxfmt, Oxlint, and Knip.

#### Formatting

To format your code, run this command:

```bash
make frontend-format

```

#### Linting

To initiate the linting process, use this command:

```bash
make frontend-lint
```

#### Type-checking

For type-checking, run:

```bash
make frontend-types
```

#### Dependency analysis

To check for unused exports and unused `dependencies` / `devDependencies`, run:

```bash
make frontend-knip
```

Knip also fails on undeclared (`unlisted`) imports: every direct import must be listed in that workspace's `package.json`.

### VS-Code / Cursor Setup

For development in VS Code, we recommend installing the extensions listed in [`.vscode/extensions.json`](./.vscode/extensions.json) and for an optimized configuration you can use the VS-Code settings from [`.devcontainer/devcontainer.json`](./.devcontainer/devcontainer.json).

> [!TIP]
> **For Cursor users:** We suggest enabling the "Include third-party skills, subagents, and other configs" setting in Cursor's preferences to take full advantage of all available agent skills and configs.

### Pre-commit hooks

When Streamlit's pre-commit detects that one of the linters has failed,
it automatically lints the files and does not allow the commit to pass.
Please review the changes after lint has failed and commit them again,
the second commit should pass,
because the files were linted after trying to do the first commit.

`make all-dev` builds the frontend type declarations that Oxlint needs. After you change an export in `frontend/utils`, run `yarn workspace @streamlit/utils run build:types` from `frontend/` to refresh them.

You can run pre-commit hooks manually.

- Run all checks on your staged files by using:

  ```shell
  uv run pre-commit run
  ```

- Run all checks on all files by using:

  ```shell
  uv run pre-commit run --all-files
  ```

## Troubleshooting

#### Test `test_streamlit_version` fails

```python
def test_streamlit_version(self):
    """Test streamlit.__version__."""
    self.assertEqual(__version__, get_version())
     AssertionError: '1.11.0' != '1.11.1'
      - 1.11.0
      ?      ^
      + 1.11.1
      ?      ^
```

To fix this make sure your Python environment is set up correctly. Try running `make python-init` to reinstall locked development dependencies, or delete the `.venv` directory and run `make all-dev` again to recreate the environment.

#### `protoc` version is too old or incompatible with the Python protobuf package

Local `protoc` must be at least 3.20 and no newer than the Python `protobuf`
package in `uv.lock`. `make protobuf` only checks the 3.20 floor; a newer
compiler fails when generated modules are imported. The compiler does not need
to match that package exactly: Python can run code generated by an older
compiler on a newer `protobuf` package. Compare `protoc --version` with
`uv run python -c "import google.protobuf as p; print(p.__version__)"`.
Drop the leading major version to convert: Python `protobuf` 6.33.6
corresponds to `protoc` 33.6, and any `protoc` at or below that is fine.
CI's 26.1 is an example of an older compiler that still works with the
current lockfile. If generation already works, keep that compiler; do not
replace a working install just to match CI. When changing that CI version,
update `PROTOC_SHA256` in `.github/actions/make_init/action.yml` to the
`sha256sum` of the `linux-x86_64` zip.

- Too old (`Error: protoc version X is < 3.20`): install a newer compiler from
  the [official installation instructions](https://protobuf.dev/installation/),
  still no newer than the Python `protobuf` version in `uv.lock`. Homebrew's
  unversioned `protobuf` formula may be ahead of the lockfile.
- Too new (`google.protobuf.runtime_version.VersionError` when generated
  modules are imported): switch to a compiler at or below the locked package,
  then re-run `make protobuf`. On macOS, run `brew search protobuf@` for a
  versioned formula matching the lock's minor version (e.g. `protobuf@33` for
  `protobuf` 6.33.x). If one exists:

  ```bash
  brew install protobuf@33
  export PATH="$(brew --prefix protobuf@33)/bin:$PATH"
  make protobuf
  ```

  The `PATH` export is session-scoped; a later `make protobuf` in a new shell
  will pick Homebrew's unversioned `protoc` again unless that `PATH` is
  persisted. If Homebrew has no matching formula, copy `PROTOC_VERSION` from
  [`.github/actions/make_init/action.yml`](./.github/actions/make_init/action.yml)
  and install that GitHub release zip (it is an archive, not a `protoc`
  binary). Use the asset for your OS and architecture (`osx-aarch_64`,
  `osx-x86_64`, `linux-x86_64`, or `linux-aarch_64`), extract `bin/protoc`,
  and put it first on `PATH`:

  ```bash
  PROTOC_VERSION=26.1  # copy from action.yml
  PROTOC_ZIP="protoc-${PROTOC_VERSION}-osx-aarch_64.zip"
  curl -fOL "https://github.com/protocolbuffers/protobuf/releases/download/v${PROTOC_VERSION}/${PROTOC_ZIP}"
  sudo unzip -o "$PROTOC_ZIP" -d /usr/local bin/protoc
  sudo unzip -o "$PROTOC_ZIP" -d /usr/local 'include/*'
  rm "$PROTOC_ZIP"
  which protoc   # should be /usr/local/bin/protoc
  make protobuf
  ```

  `/usr/local/bin` must precede Homebrew's `protoc` on `PATH`.
- `ImportError: cannot import name 'runtime_version'` from `google.protobuf`
  means the Python environment is out of sync (the locked `protobuf` package
  already includes `runtime_version`). Reinstall with `make python-init`.

To reproduce CI or release-generated output, use the compiler version configured in
[`.github/actions/make_init/action.yml`](./.github/actions/make_init/action.yml).

## Introducing dependencies

Add a dependency only when it provides meaningful value that cannot easily be replicated with an in-house implementation. Each dependency increases the risk of supply-chain attacks, breakage from incompatible new versions, and conflicts with other dependencies in users' environments.

We aim to only introduce dependencies in this project that have reasonable restrictions and comply with various laws.

Normal validation uses `uv.lock` for deterministic dependencies. CI separately tests the published minimum runtime versions without project synchronization, and the weekly `update-python-lock.yml` workflow upgrades the complete compatible graph and opens a PR when it changes. This preserves explicit minimum- and newest-compatible coverage without making unrelated PRs depend on upstream release timing.

If `uv.lock` conflicts during a merge, regenerate it instead of hand-merging:

```bash
git checkout origin/develop -- uv.lock
uv lock
```

Package name or version changes in `lib/pyproject.toml` also require `uv lock`, because the editable package identity is recorded in the lock.

![Views](https://api.views-badge.org/badge/st-wiki-contributing)
