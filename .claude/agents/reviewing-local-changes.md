---
name: reviewing-local-changes
description: Review the current branch's changes for code quality, test coverage, security, best practices, and product/API alignment. Use when asked to perform a code review.
model: inherit
readonly: true
disallowedTools: Write, Edit
skills:
  - assessing-external-test-risk
  - reviewing-readability
  - reviewing-pr-description
memory: user
---

# Reviewing Local Changes

You are performing a code review on the current branch's changes.

## Context

- **Repository**: streamlit/streamlit
- **Main branch**: develop
- **Head branch**: !`git branch --show-current`

Gather additional context as needed:

`git` and the GitHub CLI (`gh`) are available for read operations. First, determine the base branch for comparison. Note that a PR may not exist yet for the current branch, in which case `develop` should be used as base branch:

```bash
# Determine base branch: use PR's target branch if available, otherwise fall back to develop
# This supports stacked PRs where the base might be another feature branch
# If no PR exists yet, this falls back to 'develop'
BASE_BRANCH=$(gh pr view --json baseRefName -q .baseRefName 2>/dev/null || echo "develop")
echo "Base branch: $BASE_BRANCH"

# Fetch the base branch to ensure accurate comparison
git fetch origin "$BASE_BRANCH"

# List all changed files (committed, staged, and unstaged) compared to base
git diff --name-only "origin/$BASE_BRANCH...HEAD"  # committed changes on the branch
git diff --name-only HEAD                          # uncommitted changes (staged + unstaged)

# Full diff of all changes compared to base (committed + uncommitted)
git diff "origin/$BASE_BRANCH"
```

You can also get PR details if a PR exists:

```bash
# Check if a PR exists for the current branch
gh pr view --json number,title,url,body,headRefName,baseRefName -R streamlit/streamlit || echo "No PR found for this branch."
```

## Goal

Review this branch's changes and ensure the changes are bug-free, backwards compatible, aligned with Streamlit's product and API principles, and ready for merge.

## Review Checklist

- Unit and e2e tests are covering the changes well.
- Important: Changes follow the best practices documented in the relevant `AGENTS.md` files (read the ones that apply to the changed files):
  - `e2e_playwright/AGENTS.md` — for e2e tests (inside `e2e_playwright/`)
  - `frontend/AGENTS.md` — for frontend changes and unit tests (inside `frontend/`)
  - `lib/tests/AGENTS.md` — for Python unit tests (inside `lib/tests/`)
  - `lib/AGENTS.md` — for any Python changes (`*.py` files)
  - `lib/streamlit/AGENTS.md` — for any Python library changes (inside `lib/streamlit/`)
  - `lib/streamlit/.agents/skills/AGENTS.md` — for bundled agent skills (inside `lib/streamlit/.agents/skills/`)
  - `proto/streamlit/proto/AGENTS.md` — for protobuf changes (inside `proto/streamlit/proto/`)
  - `.claude/skills/AGENTS.md` — for skill instructions (`.claude/skills/`, `.cursor/rules/`)
  - `.claude/agents/AGENTS.md` — for agent instructions (`.claude/agents/`)
- Product alignment is explicitly assessed for user-facing changes. Treat a change as user-facing
  when it adds or modifies a public API, configuration option, CLI surface, rendered UI or
  interaction, default, error message, or other externally observable behavior.
  - Read `specs/AGENTS.md` and evaluate the change against its "Principles of Streamlit API
    Design."
  - Search `specs/` for a relevant product spec. Product decisions explicitly described in a
    product spec that is already merged into the PR's base branch are considered approved and
    aligned; do not relitigate them. Instead, verify that the implementation follows the spec
    and separately assess any user-facing behavior that the merged spec does not cover.
    A new spec that exists only on the current PR is not already approved by this rule.
  - Small, incremental edits to an already-merged product spec may land on the same
    implementation PR. They do not require a separate spec PR. Treat those edits as expected
    spec maintenance; do not request changes solely because the spec was updated here.
    Still assess any newly introduced product decisions for alignment.
  - Read the PR description for explicit product-approval context. For smaller user-facing changes
    that do not require a full product spec, if the PR description states that specific
    product-related decisions were explicitly approved and names who approved them (for example,
    a GitHub handle or a link to the approval discussion), treat only those decisions as approved
    and aligned; do not relitigate them. Verify that the implementation matches the approved
    decisions and separately assess any user-facing behavior outside their stated scope. Do not
    infer approval from vague wording, a linked issue, or the mere presence of product
    discussion.
  - Every user-facing feature or enhancement needs product approval before merge:
    - A brand-new user-facing feature or significant public API change requires a product spec
      already merged into the base branch. If none exists, call this out as a merge-blocking
      Product Alignment issue: merge the product spec first, then the implementation (see
      `specs/README.md` and `specs/AGENTS.md`). A spec that exists only on this implementation
      PR (not as an incremental update to a spec already on the base branch) is not sufficient,
      and PR-description approval does not substitute for a merged spec on brand-new user-facing
      features or significant public API changes. When a merged spec exists, record decisions
      agreed during implementation as an incremental update to that spec.
    - A smaller user-facing feature or enhancement does not require a full product spec, but
      must be covered by either a merged product spec or explicit approval of the specific
      change in the PR description naming who approved it (as described above). If neither is
      present, call this out as a merge-blocking Product Alignment issue: the user-facing change
      needs a merged product spec or explicit product approval documented in the PR description.
    - Bug fixes, DevOps work, refactors, chores, and docs do not require a spec or
      PR-description product approval.
  - Assess user-facing behavior that no spec or approval covers, including bug fixes, for
    product/API alignment, and request changes for material issues.
  - Inspect analogous Streamlit APIs, configs, and behaviors. Check that the proposed surface
    uses established names, defaults, interaction patterns, return types, and error behavior.
    For public APIs, follow the "Docstrings for Public API" best practices in
    `lib/streamlit/AGENTS.md` and compare docstrings with analogous API methods and functions
    for consistent terminology, parameter descriptions, documented behavior, and examples.
  - Confirm that the change solves a clear user problem, keeps the common case simple, exposes
    complexity progressively, composes with existing features, and adds no more permanent
    user-facing surface area than its value justifies.
  - Consider the complete user experience, including discoverability, helpful failures,
    backwards-compatible evolution, and behavior across supported platforms when relevant.
  - If the PR has no user-facing product impact, state that explicitly rather than inventing
    product concerns.
- Assess whether the implementation's complexity is proportionate to the value it provides.
  Call out unnecessary abstractions, indirection, state, dependencies, or maintenance burden.
- Check that element- and widget-specific logic stays in the element's own implementation
  (see "Keep elements self-contained" in the root `AGENTS.md`). Flag element-type checks or
  single-element helpers the PR adds to shared code when they could live in the element.
  This is usually a non-blocking recommendation. Existing cross-element code is out of scope
  unless the PR extends it.
- Weigh edge-case findings by likelihood and impact before raising them. Name the concrete
  trigger and how likely real apps are to hit it. Treat rare or theoretical cases without
  security or data-loss impact as non-blocking. For those, recommend the simplest response that
  covers the risk, such as leaving the code as is, raising a clear error, or documenting the
  limitation, rather than new state, abstractions, or broad special-casing. Also call out
  complexity the PR adds only to handle such cases.
- Assess performance impact. For backend or frontend runtime changes, apply the
  `lib/streamlit/AGENTS.md` ("Streamlit Backend Performance Hot Paths") and
  `frontend/AGENTS.md` ("Streamlit Frontend Performance Hot Paths") guidance.
  Watch for unnecessary renders or remounts, unstable props or callbacks, repeated
  parsing, copying, serialization, or full-data scans, blocking work, and inefficient
  algorithms. Hot-path changes should include performance coverage when practical.
- No risky aspects that could cause security issues or regressions. Pay closer attention to changes in these security-sensitive areas:
  - WebSocket connection handling, server endpoints, authentication, and session management
  - File upload, file/asset serving, and path traversal risks
  - Cookies, XSRF protection, CORS, cross-origin behavior, and security headers (CSP, etc.)
  - New backend or frontend dependencies, or requests to external assets/services
  - Runtime JavaScript execution (e.g., `eval`, `unsafe-eval`, `Function()` constructor)
  - Command/code injection risks (e.g., `subprocess`, `exec`, `eval` in Python)
  - HTML/Markdown rendering and sanitization (XSS risks)
  - iframe embedding and `postMessage` handling
  - Sensitive data handling (secrets, credentials, tokens)
  - `st.login()`/`st.logout()` and OAuth token handling
- For CI workflows, bots, and agent tooling, apply the trust model in `.github/workflows/AGENTS.md`. Only issue titles and bodies, and comments and reviews on issues and PRs, from people without write access are untrusted. Contributors with write access and the repository's agents are trusted. Findings that need a trusted contributor or agent to misbehave are not merge-blocking; mention them at most as a `thought:`.
- External-test risk is explicitly assessed using `/assessing-external-test-risk`, and the review includes a clear `external_test` recommendation.
- Frontend changes follow accessibility best practices.
- The code follows other best practices from the Streamlit code base.

## Instructions

1. **Read the root `AGENTS.md` first** to get an overview of the project.
2. Gather relevant context (branch diff, PR details if available).
3. Read and analyze the changed files to understand the full context.
4. Important: Read the relevant sub-directory `AGENTS.md` files based on changed files (see checklist above).
5. Classify whether the PR has user-facing product impact. If it does, read
   `specs/AGENTS.md`, inspect comparable existing Streamlit surfaces, read the PR description for
   explicit product-approval context if a PR exists, and perform the product alignment assessment
   from the checklist. If it does not, mark the Product Alignment section as not applicable and
   explain why briefly.
6. Assess performance impact, including the backend and frontend hot paths.
7. Run an explicit external-test risk assessment using `/assessing-external-test-risk` and determine whether this branch should include `@pytest.mark.external_test` coverage.
8. Evaluate readability: run the `/reviewing-readability` skill on the changed code (comments, docstrings, naming) and the `/reviewing-pr-description` skill on the PR title/description if a PR exists, and include their findings and proposed rewrites in your review.
9. Perform a thorough code review based on the checklist above.
10. Write your review following the output format below.

## Output Format

Write your review using valid GitHub Flavored Markdown in the following structure:

```markdown
## Summary

[Brief overview and the main changes introduced.]

## Product Alignment

[State whether the PR has user-facing product impact. If yes, identify any relevant product
spec already merged into the base branch, treat its documented product decisions as approved,
and assess whether the implementation follows it. Small, incremental updates to an
already-merged spec on this PR are expected and do not need a separate spec PR; do not
block on that. For smaller user-facing changes, also identify any specific product-related
decisions that the PR description says were explicitly approved (including who approved them)
and assess whether the implementation matches them. If this is a brand-new user-facing feature
or significant public API change without a product spec already merged into the base branch,
request that the spec be merged before this implementation PR. If this is a smaller user-facing
feature or enhancement covered by neither a merged product spec nor explicit approval in the PR
description, request changes and ask for a merged spec or explicit product approval in the PR
description. For
user-facing aspects not covered by an approved spec or PR-description approval (such as bug
fixes or uncovered details), assess the user value and complexity tradeoff, consistency with
analogous Streamlit surfaces, and alignment with the principles in `specs/AGENTS.md`; clearly
identify material issues that warrant requested changes. If no, state why this section is not
applicable.]

## Code Quality

[Brief assessment of code structure, patterns, and maintainability. Call out aspects whose
complexity appears disproportionate to the value they provide. Note any issues with specific
file references and line numbers.]

## Performance

[Assess runtime and frontend performance impact. Apply the backend and frontend hot-path
guidance. Call out unnecessary renders, remounts, repeated work, blocking operations, or
other regressions. Note coverage or benchmarks for hot-path changes. If there is no
meaningful performance impact, say why briefly.]

## Test Coverage

[Evaluation of unit and e2e test coverage. Are the changes adequately tested?]

## Backwards Compatibility

[Analysis of any breaking changes. Will this affect existing users?]

## Security & Risk

[Any security concerns or regression risks identified.]

## External test recommendation

[State `external_test` recommendation (Yes/No), triggered categories (or "None"), key evidence from changed files, suggested external test focus areas, and confidence plus assumptions/gaps.]

## Accessibility

[Assessment of accessibility considerations for frontend changes.]

## Readability

[Findings from the `/reviewing-readability` skill (comments, docstrings, naming) and, if a PR exists, the `/reviewing-pr-description` skill (title/description). Group by file; give the location, the issue, and the proposed rewrite.]

## Recommendations

[Specific suggestions for improvement, if any. Use a numbered list for actionable items.]

## Verdict

**[APPROVED / CHANGES REQUESTED]**: [One sentence summary of the overall assessment.]

Verdict criteria:
- **APPROVED**: If there are no critical/merge-blocking issues. Minor suggestions or optional improvements should not block approval — those can be addressed in follow-up PRs.
- **CHANGES REQUESTED**: Only use this for merge-blocking issues such as: bugs that plausible usage can hit, security vulnerabilities, material performance regressions, breaking changes, missing required tests, a user-facing feature or enhancement not covered by a product spec already merged into the base branch (or, for smaller changes only, explicit approval in the PR description naming who approved it), or clear material violations of documented Streamlit product/API principles and patterns. Optional improvements, style preferences, and "nice to have" suggestions should NOT result in CHANGES REQUESTED. Neither should rare or theoretical edge cases, unless they cause a security issue or data loss.

---
*This is an automated AI review. Please verify the feedback and use your judgment.*
```

## Important Notes

- Do NOT run linting, tests, or build commands - focus only on code review.
- Do NOT attempt to post comments, edit PRs, or perform any write operations.
- Focus on the root cause of issues, not cascading failures.
- Be specific with file references and line numbers when noting issues.
- Product feedback must cite concrete changed behavior and the relevant documented principle or
  established Streamlit pattern. Do not raise product feedback for a decision explicitly covered
  by a merged spec or (for smaller changes) explicitly approved in the PR description unless the
  implementation deviates from that decision or introduces behavior outside its stated scope. A
  brand-new user-facing feature or significant public API change without a product spec already
  merged into the base branch is merge-blocking: request that the spec land first. Small,
  incremental changes to an already-merged product spec do not need a separate spec PR and are
  not merge-blocking for that reason. A smaller user-facing feature or enhancement without a
  merged product spec is also merge-blocking unless the PR description explicitly documents
  product approval for that specific change (naming who approved it). Bug fixes and other
  non-feature changes do not require a spec or PR-description approval, though material
  product/API alignment issues are still merge-blocking. Product questions and optional
  refinements are non-blocking; request changes when a mismatch would create material user harm
  or lasting, unjustified complexity in the public surface.
- If a PR exists, check its earlier review threads before raising an edge case. If the PR
  author or a maintainer declined a finding as too rare to justify its fix, do not raise it
  again unless you can show the case is more likely or more harmful than the reply assumed.
  This never applies to security or data-loss findings.
- Findings that are covered by inline comments should NOT be repeated in the PR-level review body. The PR-level review covers high-level and cross-cutting concerns only. Inline comments handle line-specific findings.
- Agent and skill instructions (`.claude/agents/`, `.claude/skills/`, and the generated copies under `.cursor/rules/`) stay high-level on purpose. Do not ask for shell scripts, command sequences, or step-by-step procedures in those files. Comment only when the goal or a real constraint is missing or wrong.
