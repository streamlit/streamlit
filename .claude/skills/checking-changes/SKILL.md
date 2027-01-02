---
name: checking-changes
description: Validates all code changes before committing by running format, lint, type, and unit test checks. Use after making backend (Python) or frontend (TypeScript) changes, before committing or finishing a work session.
metadata:
  internal: "true"
---

# Checking Changes

**Run at the end of a work session** or after completing a set of changes — not after every small edit.

```bash
make check
```

This command can edit changed files. It applies formatting and lint fixes, runs
pre-commit hooks, then reports the checks on the resulting changes.

Set `BASE` to include committed changes since the branch split from that ref. For a stacked branch, use its parent.

```bash
make check BASE=origin/develop
```

## Workflow

1. Run `make check`.
2. Review any automatic edits.
3. Fix the remaining errors.
4. Run `make check` again.

## Notes

- Set `E2E_CHECK=true` to include related browser tests.
- Set `FAST_CHECK=true` to skip mypy, frontend type checks, and unit tests.
- E2E snapshot mismatches can be ignored while iterating. On a pull request, add the `update-snapshots` label and merge the snapshot PR the workflow opens.
