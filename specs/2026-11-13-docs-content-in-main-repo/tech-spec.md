---
author: lukasmasuch
created: 2026-11-13
---

# Docs content in the main repo

## Summary

The pages of docs.streamlit.io live in `streamlit/docs`, apart from the code they describe.
This spec moves that content (`streamlit/docs:content/`, plus the images and redirects that
belong to it) into `streamlit/streamlit` under `docs/`. The docs site stays in
`streamlit/docs` and reads the folder through a git submodule that moves to each new
release. A feature PR then updates the user docs together with the code, where coding
agents and AI review already work, and the site publishes them when the release ships.

## Problem

### Docs are written after the fact, in another repo

A feature lands in `streamlit/streamlit` with its docstring. Everything else is written in
`streamlit/docs` around release day: the API reference page, its tile, the menu entry,
concept pages, tutorials, and release notes. Every minor release in the last year has a PR
like streamlit/docs#1606 ("Update docs for Streamlit 1.67.0 release"). The release manager
writes these pages from the changelog after the feature PRs merge, not the feature's author.
Pages that the release PR misses drift until someone sweeps them: streamlit/docs#1589 fixed
outdated content in 99 files for 1.66.0.

Automation in `streamlit/streamlit` (`implementing-feature`, `ai-pr-review`, and
`ai-update-docs.yml`) can update docstrings, internal docs, and the bundled
`developing-with-streamlit` skill, but it can't update the user-facing pages in
`streamlit/docs`. The docs repo has its own `updating-docs-for-release` skill, which
reconstructs what changed from the release notes.

### How the docs site uses `content/`

| Part | Facts | Location in `streamlit/docs` |
|---|---|---|
| Pages | 431 Markdown pages (plus `menu.md`), 2.5 MB. Pages aren't versioned: one page per command serves every version, and only docstrings vary. | `content/` |
| Navigation | Lists every page. A page without an entry fails the build. | `content/menu.md` |
| Loaders | The `articleDirectory` constant, the llms.txt generators, and the offline docs builder | `lib/node/api.js:7`, `python/generate_llms_txt.py:162`, `python/generate_llms_full_txt.py:281`, `scripts/build-offline-docs.js:14` |
| MDX components | About 25 custom tags, led by `RefCard` (430 uses), `Image` (323), `Autofunction` (310), `GitHubIssuesHint` (139), `Cloud` (81), and `TileContainer` (80) | `components/` |
| Images | 272 files, 22 MB (cleaned up in streamlit/docs#1663). Content references all 272 by `/images/...` URL. No GIFs remain, and every file is under 500 KB (max 416 KB). | `public/images/` |
| Redirects | 382 Netlify rules (consolidated in streamlit/docs#1663), added whenever a page moves | `public/_redirects` |
| Docstrings | The API reference for every released version, generated from PyPI by `python/generate.py` | `python/streamlit.json` (47 MB) |
| Example apps | About 250 app sources deployed to Community Cloud as `doc-*.streamlit.app`. Pages embed them with `<Cloud>`, and 63 files in `lib/streamlit/` link 219 of them from docstrings. | `python/api-examples-source/` and siblings |

Release-docs PRs touch `content/`, `python/streamlit.json`, and example-app sources, and
sometimes images and the "What's new" tiles in `pages/index.js` (streamlit/docs#1412,
streamlit/docs#1453, streamlit/docs#1509, streamlit/docs#1560, streamlit/docs#1606).

### Activity in the last 12 months

Of 190 PRs merged into `streamlit/docs`, 85 came from Dependabot. PRs touching each part of
the content (a PR can count more than once):

| Section | PRs |
|---|---|
| `develop/quick-reference` (release notes, cheat sheet) | 31 |
| `develop/concepts` | 30 |
| `develop/api-reference` | 28 |
| `get-started` | 13 |
| `develop/tutorials` | 12 |
| `deploy` | 10 |
| `knowledge-base` | 5 |

Only 4 PRs changed `deploy/` or `knowledge-base/` without also touching `develop/`, so
content that changes independently of library releases is rare. 23 merged PRs came from
forks. About 15 of them changed content and came from outside the team, mostly typo and link
fixes plus a few third-party tutorials. Streamlit shipped a minor release about every two
weeks, from 1.62.0 on 2026-08-19 to 1.67.0 on 2026-11-05.

## Goals

- Docs for a change land in the same PR as the change.
- docs.streamlit.io documents the latest release and never shows pages for unreleased
  features.
- Agents and AI review in `streamlit/streamlit` can read, write, and check user docs.
- A content mistake fails the PR that makes it, not the docs build on release day.

Non-goals: moving the Next.js site, its MDX components, `python/streamlit.json`, or the
example apps; changing URLs, the page format, or the menu format; versioning pages per
release.

## Proposal

### 1. Layout in `streamlit/streamlit`

```text
docs/
├── AGENTS.md      # rules for writing docs pages (§5)
├── _redirects     # from streamlit/docs:public/_redirects
├── content/       # from streamlit/docs:content/
│   ├── menu.md
│   └── deploy/ develop/ get-started/ knowledge-base/
└── images/        # from streamlit/docs:public/images/
```

- `docs/` sits at the repo root, outside `lib/`, so it isn't part of the wheel or sdist.
- `_redirects` moves with the pages, because moving or renaming a page needs a redirect in
  the same PR.
- The import is one commit without history (alternative F), and its message names the source
  `streamlit/docs` SHA.
- `docs/images/` is 22 MB across 272 files (no GIFs, max 416 KB, and self-contained for
  `content/` after streamlit/docs#1663) and stays in plain git as-is, like the E2E
  snapshots.

### 2. How `streamlit/docs` reads it

```ini
# .gitmodules
[submodule "streamlit"]
	path = streamlit
	url = https://github.com/streamlit/streamlit.git
	shallow = true
```

In `streamlit/docs`, symlinks replace the moved folders:

```text
content           -> streamlit/docs/content
public/images     -> ../streamlit/docs/images
public/_redirects -> ../streamlit/docs/_redirects
```

The symlinks keep the four loaders and every `/images/...` URL unchanged. During the
cutover prototype, verify that:

- the export copies the symlinked files into `out/`
- the shallow submodule checkout fetches a pinned tag that isn't the tip of `develop`, and a
  pinned cherry-pick commit on a release branch, both locally and on Netlify

If the export can't read `content/` through the symlink, the four loaders point at
`streamlit/docs/content` directly, one path constant each. If the shallow fetch fails, the
docs repo switches to alternative B.

Other changes in the docs repo:

- The default `make` target, `make up`, and `make export` also run
  `git submodule update --init --depth 1`, with a documented Make switch (such as
  `SKIP_SUBMODULE_UPDATE=1`) to skip it for CI (§6) and local branch previews.
- `.github/workflows/postbuild-scripts.yml` (the Algolia search-index and sitemap jobs,
  which run `npm run export` directly after a plain `actions/checkout`) initializes the
  pinned submodule on checkout.
- Netlify checks out submodules of public repos on its own. The shallow checkout is all of
  `streamlit/streamlit`: 159 MB in 10,285 files, 126 MB of it E2E snapshots. If that slows
  builds noticeably, switch to alternative B, which keeps the same pin rules.
- Dependabot's `gitsubmodule` updates stay off, because they would move the pin to
  `develop`.
- The README's contributing section points maintainers' content changes to
  `streamlit/streamlit` and asks everyone else to open an issue there. Its Windows setup
  notes that symlinks require `core.symlinks=true` (Developer Mode) or WSL, verified during
  the cutover prototype.

### 3. What the pin points at

A submodule pins a commit. The pin follows releases:

| Event | The pin moves to |
|---|---|
| A minor release `X.Y.0` is tagged | The `X.Y.0` tag |
| A patch release `X.Y.Z` is tagged | The `X.Y.Z` tag |
| An urgent docs fix is needed between releases | The fix's cherry-pick on the branch of the latest release |

Commits on `develop` reach the site only through a release, so pages for unreleased
features never go live early.

Urgent fixes are rare: wrong security guidance, broken Community Cloud instructions, or a
wrong install command. They merge to `develop` first in a PR that only touches `docs/`. The
release manager then runs `cherry-pick-to-release-branch.yml` to put them on the branch of
the latest release, and dispatches the §4 workflow with that commit. Docs for a dated
Community Cloud or Streamlit in Snowflake launch take the same path. Everything else, typo
fixes included, waits for the next release by default, usually about two weeks. Maintainers
decide case by case whether another fix is worth cherry-picking sooner.

A new check in `release-tag-and-pr-creation.yml` keeps a release from dropping those
cherry-picks. Without it, both branch-creation workflows lose them:

- `patch-release-branch-creation.yml` branches from the previous tag, so `release/1.67.1`
  lacks whatever was cherry-picked onto `release/1.67.0` after its tag, including the import
  itself (§7).
- `release-branch-creation.yml` branches from a cutoff nightly, so a minor release lacks a
  fix that merged to `develop` after the cutoff.

Before any release is tagged, the check collects every commit that changed `docs/` on a
`release/X.Y.*` branch after the `X.Y.0` tag, where `X.Y` is the newest minor version
already released, and fails if any has no equivalent on the new release branch. The release
manager then cherry-picks the missing commit and runs the workflow again. The workflow's
branch-existence check switches from `git fetch --depth=1` to `git ls-remote` so the
comparison sees full branch history. The check compares changes (`git log --cherry-pick`),
not SHAs, because cherry-picks get new SHAs. A workflow input lists commits to skip, for a
cherry-pick whose conflict resolution changed its patch. Each entry must be a full
40-character SHA, validated and passed through `env:` like the workflow's existing inputs.

Release notes for a minor release have to be in the pinned commit, so they're written
before the tag:

- `scripts/changelog_fetch_prs.py` accepts a branch ref in addition to a tag. Docs-only PRs
  use `change:docs` with `impact:internal` so `scripts/changelog_categorize_prs.py` excludes
  them from the library release notes.
- `generating-changelog` takes the release-branch tip, the new version, and the release date
  instead of the new tag, and writes the notes into `<year>.md` and `_index.md` in
  `docs/content/develop/quick-reference/release-notes/` instead of `work-tmp/`.
- The release manager commits the notes to the release branch before tagging (either pushed
  directly like conflict-resolved cherry-picks or cherry-picked from a docs-only PR to
  `develop`). `wiki/release-process.md` (including its second-approver checklist) and the
  `releasing-streamlit` skill move that step ahead of the tag.
- The release merge PR brings the notes back to `develop`.
- A second new check in `release-tag-and-pr-creation.yml` fails when a minor release has no
  release-notes section for its version or for the previous minor release (catching an
  unmerged release merge PR).

### 4. Release PR in `streamlit/docs`

A workflow in `streamlit/docs` replaces most of the manual release PR. It runs hourly. When
PyPI has a final release newer than the pinned version, it opens a release PR, or updates
the one that's already open. When updating an already open release PR, the scheduled run is a
no-op if the target pin hasn't changed, keeps an existing post-tag commit for the same
release version instead of resetting it back to the tag, and preserves manual commits on the
PR branch (such as "What's new" tile edits in `pages/index.js`) when advancing the target
pin. Nightly tags and releases that are still publishing don't trigger it, because neither is
a final release on PyPI yet. The workflow then:

1. Moves the submodule to the release tag (§3).
2. Whenever the target commit's minor version (`X.Y.0`) is not yet in
   `python/streamlit.json`, generates `X.Y.0` docstrings with `python/generate.py` (as
   `make docstrings` does today, without adding `X.Y.Z` patch keys so the version selector
   stays minor-only). The workflow fails closed on `pip install` or `python/generate.py`
   errors so the pin doesn't advance without docstrings and the next hourly run retries. If
   `X.Y.0` is already present, skips steps 2 and 3.
3. When step 2 generated docstrings, compares the `<Cloud>` embeds in the previous and new
   docstrings, and lists the example apps to deploy. Step 5 of the docs repo's
   `updating-docs-for-release` skill does this by hand today.
4. Puts `git diff --stat` of `docs/` between the two pins in the PR body, lists any new
   `<Cloud>` embeds added in `docs/content/` between the two pins (covering concept and
   tutorial pages), and lists placeholder tile images reported by
   `scripts/check_docs_content.py` (skipped when that script isn't in the pinned commit, as
   on the initial migration pin).

For an urgent fix, the release manager dispatches the workflow with the commit to pin. It
moves the submodule to that commit and follows the same steps 2–4 (skipping steps 2 and 3
only when the target commit's minor version is already in `python/streamlit.json`, so an
urgent dispatch before a new minor release's docs PR merges doesn't leave that minor release
without docstrings). The workflow reads the pinned version from `lib/pyproject.toml` in the
pinned commit. On a release branch, that's the released version, so PyPI has nothing newer
and later scheduled runs leave the urgent-fix pin in place until the next release.

Merging the PR publishes the docs. The "What's new" tiles in `pages/index.js` stay in the
docs repo, and the release manager updates them in this PR. The workflow polls on a schedule
so `streamlit/streamlit` doesn't need a `streamlit/docs` token; a `repository_dispatch` from
`release.yml` can replace the schedule later if the delay matters.

### 5. Writing docs in `streamlit/streamlit`

- `docs/AGENTS.md` holds the page rules that live in the docs README and skill today:
  frontmatter (`title`, `slug`, `description`, `keywords`), the `menu.md` entry, tiles in
  the section `_index.md` and in the API reference `_index.md`, the allowed components,
  image paths, redirects for moved pages, the release-notes format, and how to preview a
  local branch in `streamlit/docs` with `SKIP_SUBMODULE_UPDATE=1`. Like `specs/AGENTS.md`,
  it gets a sibling `CLAUDE.md` and an entry in `scripts/generate_agent_rules.py`.
- The root `AGENTS.md` and `wiki/new-feature-guide.md` require user-facing changes to update
  `docs/content` in the same PR. A new command adds a page, tile, and menu entry. A new
  parameter or behavior change updates the concept pages and tutorials that describe it.
- `implementing-feature`, `implementing-bug-fix`, and `finalizing-pr` include the docs
  step. `ai-pr-review` flags missing or outdated docs, with `docs/AGENTS.md` added to the
  directory checklist in `scripts/assets/code-review-instructions.md`. The weekly
  `ai-update-docs.yml` run covers `docs/content` as well as internal docs, scoped to pages
  related to recently merged PRs (or in a separate job) so it stays within its 30-minute
  timeout.
- Tile images come from a designer's Figma template; agents don't generate them. A PR that
  adds a command uses a shared placeholder image when the real one isn't ready.
  `release-tag-and-pr-creation.yml` fails on placeholder uses before tagging unless an
  override input is set (skipping when `scripts/check_docs_content.py` isn't on the branch
  yet), so the release manager can cherry-pick real artwork in time or intentionally tag with
  placeholders, and the §4 release PR lists any that remain.
- Example apps for new docstring, concept, and tutorial embeds still go to
  `streamlit/docs:python/api-examples-source/` and its sibling folders (`concept-source/`,
  `tutorial-source/`), as they do today.

### 6. Checks in `streamlit/streamlit`

`streamlit/docs` publishes the site. Validate proposed pages in `streamlit/streamlit` so
broken pages surface before release.

**Content validator.** `scripts/check_docs_content.py` is stdlib-only and runs in
`make check`, in pre-commit, and in CI when `docs/` changes. It checks that:

- every routable page (excluding `menu.md`) has a `title` and a `slug`, and slugs are unique
- every routable page has a `menu.md` entry, and every internal menu URL has a page
- every `/images/...` reference exists in `docs/images/`
- every internal link points to a slug or to a redirect source in `docs/_redirects`
- every custom MDX tag names a registered site component (standard HTML tags are allowed,
  except `<script>` outside code fences)
- every `<Autofunction>` target resolves to an exported Python object (mapping short Python
  roots like `AppTest.` to their objects, skipping known non-Python roots such as TypeScript
  types, and allowing removed commands on an explicit allowlist whose pages stay for older
  versions). This check runs in `make check` and in the dedicated docs-validator CI job
  (which installs `streamlit` and runs when `docs/` or `lib/streamlit/` changes, not inside
  `python-tests.yml` which docs-only PRs skip), and is skipped in `enforce-pre-commit.yml`'s
  bare Python environment and when invoked from `streamlit/docs` (§4 step 4).

It also reports placeholder tile images. The validator PR fixes or allowlists whatever the
validator flags in today's content.

**Site build.** The validator doesn't parse MDX, so an unbalanced tag or a stray `{` still
breaks the site. A CI job that runs when `docs/` changes checks out `streamlit/docs` at
`main`, puts the PR checkout at the submodule path, and runs `make export` with
`SKIP_SUBMODULE_UPDATE=1` so the Make target doesn't replace the PR's pages with the pinned
ones. The build installs that repo's npm dependencies and compiles the PR's pages, so the job
has a read-only token and no secrets. The build time hasn't been measured. If the full
export is too slow for every docs PR, it runs nightly against `develop`, while a lightweight
per-PR MDX compile check on changed pages runs alongside the validator so syntax errors
still fail the PR that introduces them.

**Repo settings.**

- `make python-lint` runs `ruff format --check` on the whole repo, and ruff formats Python
  code blocks inside Markdown. `docs/` goes into `extend-exclude`, so imported samples keep
  their formatting.
- `check-added-large-files` keeps its default 500 KB limit for `docs/images/`, since every
  imported image is under 500 KB (max 416 KB).
- `scripts/check_license_headers.py` ignores `docs/`. Otherwise it rejects `docs/_redirects`
  and `.webp` files in `docs/images/`.
- The whitespace and end-of-file hooks run on `docs/` as well. All imported files already
  pass them cleanly, and no page uses trailing spaces for line breaks, which
  `trailing-whitespace` would strip.
- Automatic Markdown formatting (`prettier` via `lint-staged` in `streamlit/docs`) is
  intentionally dropped unless an `oxfmt` hook for `docs/**/*.md` formats without noisy
  diffs across the imported pages.
- `docs/` gets no `CODEOWNERS` entry, like most of the repo. Docs changes follow the normal
  PR review.
- PRs that only touch `docs/` skip the Python, frontend, and E2E suites on `pull_request`
  events only (never `push` or `workflow_call`, so `release.yml` always runs the full suite
  even when a minor release tag's tip commit only adds release notes). The skip happens
  inside the jobs rather than through `paths-ignore`, because required checks that never
  report block the merge, and downstream coverage/upload jobs (`py-coverage-report`,
  `upload-coverage-python`, `js-coverage-comment`, `upload-coverage-typescript`) are guarded
  so they don't fail on missing artifacts.

### 7. Migration

1. Right after a minor release ships and its existing docs PR (release notes and
   `python/streamlit.json` entry) merges in `streamlit/docs`, freeze content PRs in
   `streamlit/docs`.
2. Land the import in `streamlit/streamlit` in two PRs:
   - First, import `content/`, `public/images/`, and `public/_redirects` into `docs/` along
     with the non-workflow repo settings CI needs: `pyproject.toml` ruff `extend-exclude` and
     `scripts/check_license_headers.py` ignoring `docs/`. Cherry-pick that intact commit
     onto the release branch of the release that just shipped. Keeping `.github/workflows/`
     out of this commit lets `cherry-pick-to-release-branch.yml` push it with `GITHUB_TOKEN`,
     keeps `release.yml`'s lint job green, and preserves the patch-id for the §3 check that
     carries the import into the next patch release.
   - Second, land the validator and CI workflow changes on `develop` only.
3. In `streamlit/docs`, pin the submodule to the import cherry-pick on the shipped release
   branch, replace the folders with symlinks, update
   `.github/workflows/postbuild-scripts.yml` to initialize the submodule, and add the release
   workflow. Verify a representative redirect, versioned API page, image, and export in a
   Netlify deploy preview before merging the cutover PR. Update the README and trim the
   `updating-docs-for-release` skill to the steps in §4. The site-build job (§6) lands in
   `streamlit/streamlit` after this step, because it needs the symlinks.
4. Port open `streamlit/docs` PRs that touch content to `streamlit/streamlit`, and close
   them with a pointer.
5. Lift the freeze.

### What changes for readers and contributors

- URLs, redirects, search, llms.txt, and offline docs stay the same, because they're built
  from the same files.
- Docs changes reach the site at the next release instead of on merge, except urgent fixes
  (§3).
- Content changes need a PR in `streamlit/streamlit`, which has paused PRs from outside the
  maintainer team (`fork-pr-welcome.yml`). `docs/` follows the same policy, so the roughly
  15 community docs PRs a year stop. Community members can suggest fixes through the
  existing docs issue template (`docs_improvement.yml`) instead.
- PRs in `streamlit/docs` become site changes and release PRs.

## Alternatives considered

### A. Keep the content in `streamlit/docs` and open companion PRs

Agents in `streamlit/streamlit` open a matching PR in `streamlit/docs` for each change. This
avoids the migration, but every change needs two PRs, agents need a token for the docs repo,
the companion PR still waits for the release, and AI review can't check docs and code
together. It doesn't meet the first goal.

### B. Pin file and sparse checkout instead of a submodule

`streamlit/docs` stores the pinned ref in a one-line file, and a build script fetches only
`docs/` with `git clone --filter=blob:none --sparse`. This downloads about 25 MB instead of
the full repo (159 MB plus `docs/`), and it can build the site for any branch, which would
allow rendered previews of `streamlit/streamlit` PRs. The cost is a custom script in place of
a standard git mechanism. The pin rules and release flow are the same, so this is the fallback
if the submodule checkout slows builds, or if per-PR previews become a goal.

### C. Copy the folder into `streamlit/docs` on each release

A workflow copies `docs/` from the release tag into `streamlit/docs:content/` and opens a
PR. The docs repo stays self-contained, but there are now two copies, and edits to the copy
drift unless a check rejects them. A submodule gives the same reviewable release PR without
the second copy.

### D. Pin to `develop`

Docs would go live on merge, but so would pages for unreleased features. API reference
pages, whose docstrings come from PyPI, would also disagree with concept pages written for
`develop`.

### E. Move the whole docs site into `streamlit/streamlit`

This removes the pin, but it adds a Next.js app, the 47 MB docstrings file, and the Netlify
setup to the main repo, and couples site deploys to its CI. The example apps would have to
be redeployed from new paths. Publishing would still have to follow releases, so the site
would need its own release-branch deploys.

### F. Import with history

`git filter-repo` would keep per-line blame, but it fills the main repo's history with docs
commits that changelog tooling then has to filter. Blame for imported pages stays available
in `streamlit/docs`.

## Out of scope

- Making pages renderable without the docs site.
- Rendered previews of docs changes in `streamlit/streamlit` PRs (alternative B enables
  them).
- Formatting Python samples in docs pages with `ruff`.
- Moving the "What's new" tiles from `pages/index.js` into the content.
