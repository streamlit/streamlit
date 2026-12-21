# New Feature Implementation Guide

For understanding the underlying architecture (backend runtime, frontend rendering, WebSocket communication, element tree), see the [understanding-streamlit-architecture](../.claude/skills/understanding-streamlit-architecture/SKILL.md) skill.

Most features need implementation in three areas:
- Backend: `lib/streamlit/`
- Frontend: `frontend/`
- Protobufs: `proto/`

Keep the element's logic in its own backend module and frontend folder. The shared files named below (`Element.proto`, `__init__.py`, `element_mocks.py`, `ElementNodeRenderer.tsx`) are registration points: limit the element's entry in each to wiring. See "Keep elements self-contained" in [`AGENTS.md`](../AGENTS.md).

New features should include:
- Python unit tests in `lib/tests`
- Python typing tests in `lib/tests/streamlit/typing/` for public `st.*` commands
- Vitest unit tests
- E2E Playwright tests in `e2e_playwright/`

## Order of Implementation

1. **Protobuf changes** in `proto/` then run `make protobuf`
   - New elements: add to `proto/streamlit/proto/Element.proto`

2. **Backend** in `lib/streamlit/`
   - New elements: add to `lib/streamlit/__init__.py`
   - Public `st.*` commands: decorate with `gather_metrics`. Use it only for those public APIs, not internal helpers.
   - New elements and parameters: describe them for the agent API with `agent_spec.element(...)` or `agent_spec.block(...)` where the proto is filled, and pass that as `agent_props=`. See "Agent API element descriptions" in `lib/streamlit/AGENTS.md`.
   - New widgets and constraint parameters (options, bounds, `max_chars`, `required`): check client values in the serde's `validate` method and pass it to `register_widget(..., validator=serde.validate)`. Without it, the server accepts any value of the right wire type, and `lib/tests/streamlit/runtime/state/validator_coverage_test.py` fails until the widget passes one or its function is listed in `_WITHOUT_VALIDATOR` with the reason. See the client value boundary check in the architecture skill's [`references/backend.md`](../.claude/skills/understanding-streamlit-architecture/references/backend.md).

3. **Python unit tests** in `lib/tests`
   - Run: `uv run pytest lib/tests/streamlit/the_test_name.py`
   - New elements: add to `lib/tests/streamlit/element_mocks.py`
   - Public `st.*` commands: add or update `lib/tests/streamlit/typing/<command>_types.py` (mypy and ty `assert_type`, not pytest)

4. **Frontend** in `frontend/`
   - New elements: add to `frontend/lib/src/components/core/Block/ElementNodeRenderer.tsx`

5. **Vitest tests** in `*.test.tsx`
   - Run: `cd frontend && yarn test lib/src/components/elements/NewElement/NewElement.test.tsx`

6. **E2E Playwright tests** in `e2e_playwright/`
   - Run: `make run-e2e-test e2e_playwright/name_of_the_test.py`

7. **Autofix** formatting and linting: `make autofix`

8. **Verify** the implementation: `make check`

9. **Bundled agent skills** (user-facing features): update `lib/streamlit/.agents/skills/` following [`lib/streamlit/.agents/skills/AGENTS.md`](../lib/streamlit/.agents/skills/AGENTS.md)
