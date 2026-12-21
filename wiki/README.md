# Streamlit Development Wiki

This wiki contains documentation for the Streamlit development process.

## Contents

- [Contributing](../CONTRIBUTING.md): How to contribute to Streamlit.
- [Code Style Guide](code-style-guide.md): Tips and best practices for writing code in Streamlit.
- [New Feature Guide](new-feature-guide.md): Implementation order for new elements, widgets, and features.
- [Running e2e tests and updating snapshots](running-e2e-tests.md): How to run e2e tests and update snapshots.
- [Pull Requests](pull-requests.md): Branch naming, labeling, writing principles, and PR description guidelines.
- [Issue Triage](issue-triage.md): Issue labels, the triage process, and how to pick a bug priority.
- [Core Release and Patch Process](release-process.md): Cutoff, branching, cherry-picking, publishing, and verification for regular and patch releases.
- [WCAG command inventory](accessibility-wcag.md): Per-`st.*` command buckets for WCAG 2.2 A/AA (audited media, chart, map, data, embed, and image commands).
- [WCAG theme & shell chrome inventory](accessibility-theme.md): Default theme tokens, contrast/size scorecards, and shared app-shell surfaces (header, sidebar, page nav, menus, toasts, toolbars) against selected WCAG 2.2 A/AA criteria.

## Development Guides

Development guides for different parts of the Streamlit codebase. While written primarily for AI agents, these guides are also helpful for human developers.

- [Repo Overview](../AGENTS.md)
- [TypeScript](../frontend/AGENTS.md)
- [Python](../lib/AGENTS.md)
- [Streamlit Library (Python)](../lib/streamlit/AGENTS.md)
- [Embedded Agent Skills](../lib/streamlit/.agents/skills/AGENTS.md)
- [Python Unit Tests](../lib/tests/AGENTS.md)
- [Protobuf](../proto/streamlit/proto/AGENTS.md)
- [E2E Tests](../e2e_playwright/AGENTS.md)
- [Scripts](../scripts/AGENTS.md)
- [Specs & API Design Principles](../specs/AGENTS.md)
- [GitHub Actions Workflows](../.github/workflows/AGENTS.md)
- [Agent Skills](../.claude/skills/AGENTS.md)
- [Agent Subagents](../.claude/agents/AGENTS.md)
