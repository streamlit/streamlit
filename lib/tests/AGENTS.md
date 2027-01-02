# Python Unit Test Guide

We use the unit tests to cover internal behavior that can work without the web / backend counterpart.
We aim for 95%+ unit test coverage of our Python code in `lib/streamlit`.

## Key Principles

- Prefer pytest-style standalone test functions over `unittest.TestCase` classes. Only use `unittest.TestCase` when you genuinely need its features (e.g., `setUp`/`tearDown` lifecycle, specific assertion helpers). New test files should default to plain `def test_*` functions.
- For every new test function, please add a brief docstring comment (numpydoc style).
- New tests should be fully annotated with types.
- Imports should be at the top-level of the test file. Only use imports inside test functions when there is a specific reason (e.g., integration requirements, circular import issues, testing import behavior, or within `AppTest` functions).
- Integration dependencies: Packages listed under `[dependency-groups] integration` in root `pyproject.toml` (e.g., `pydantic`, `sympy`, `polars`, `sqlalchemy`) are only installed for integration tests. Tests using these packages must: (1) import them **inside the test function**, not at module top-level, and (2) add `@pytest.mark.require_integration` marker. This ensures tests skip gracefully when run outside the integration environment.
- Skip tests (via `pytest.mark.skipif`) requiring CI secrets if the environment variables are not set.
- Parameterized Tests: Use `@pytest.mark.parametrize` to consolidate tests that only differ in inputs/expected outputs — this keeps the test suite concise and easier to maintain. For legacy class-based `unittest.TestCase` tests, use `@parameterized.expand` instead. New tests should prefer standalone pytest functions with `@pytest.mark.parametrize`.
- Anti-regression assertions: Where practical, go beyond testing the happy path by also covering a plausible failure mode or edge case. Good examples:
  - Test that invalid input raises the expected exception.
  - Test a boundary condition (empty list, zero, `None`, max length).
  - Assert that a side effect does **not** occur (e.g., a read-only operation must not mutate state).
  - Assert that a return value does not contain a plausible-but-wrong entry (e.g., a filter function must not include excluded items).
  - **Do NOT** add assertions that are logically implied by an earlier assertion in the same test. For example, if you already assert `x is True`, do not also assert `x is not False` — that is a tautology and adds no value. Similarly, do not assert both sides of a simple boolean or enum when one implies the other.
- Prefer targeted negatives over exhaustive matrices: Add one high-signal negative check per behavior; don't balloon test cases without a regression history.

## Running tests

- Run all with (execute from repo root):

```bash
make python-tests
```

- Run a specific test file with:

```bash
uv run pytest lib/tests/streamlit/my_example_test.py
```

- Run a specific test inside a test file with:

```bash
uv run pytest lib/tests/streamlit/my_example_test.py -k test_that_something_works
```

- CI runs the unit tests in parallel with pytest-xdist, so the order of tests and the worker that runs them can change. Tests must not depend on state that another test leaves behind, such as environment variables or singletons. Wait for a condition instead of using a fixed sleep, because parallel load makes timing less predictable. Use CI's pytest-xdist settings locally with:

```bash
PYTEST_ADDOPTS="-n logical --dist worksteal" make python-tests
```

## Typing tests

Public-API typing tests in `lib/tests/streamlit/typing/` are not pytest tests.
`make python-types` checks them with mypy and ty.
See `lib/tests/streamlit/typing/README.md` and `lib/streamlit/AGENTS.md`.
