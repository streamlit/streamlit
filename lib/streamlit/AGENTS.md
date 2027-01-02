# Streamlit Lib Python Guide

Tips and guidelines specific to the development of the Streamlit Python library,
not applicable to scripts and e2e tests.

## FIPS Compatibility

- Production code must remain compatible with Python/OpenSSL environments running in FIPS mode.
- For non-security hashing, use `streamlit.util.create_fast_hasher` (incremental hashing) or `calc_hash` (one-shot string/bytes hashing) instead of calling `hashlib` directly. Those helpers are the only sanctioned non-security `hashlib` callers.
- FIPS-approved constructors (e.g. `hashlib.sha256`) remain allowed for genuine security needs, and for digests that a tool outside Streamlit must reproduce, because the helpers' algorithm varies by platform.
- Update `lib/tests/streamlit/fips_test.py` when changing hashing behavior.

## Emscripten Compatibility

- Browser hosts such as stlite run Streamlit on Emscripten builds of CPython (Pyodide), which can't start threads. `env_util.IS_EMSCRIPTEN` is true there. Some hosts also install Streamlit without `click`.
- Code that starts a thread (`threading.Thread`, `threading.Timer`, `ThreadPoolExecutor`) needs a fallback gated on `env_util.IS_EMSCRIPTEN`, such as `call_later` on the running event loop or running the work inline, unless it never runs there (for example, CLI-only code). List the module and its reason in `_THREAD_STARTING_MODULES` in `lib/tests/streamlit/emscripten_test.py`, and test the fallback with the `emscripten_without_threads` fixture.
- `import streamlit`, loading the config, and `prepare_streamlit_environment` must not import `click`, unless a `STREAMLIT_*` environment variable needs converting. On Emscripten without `click`, config skips those variables with a warning. Outside CLI modules such as `web/cli.py`, import it inside the function that needs it. `test_runtime_does_not_import_click` checks this.

## Logging

Use our logger (a standard Python logger) with an appropriate level:

```python
from streamlit.logger import get_logger

_LOGGER: Final = get_logger(__name__)
```

Log diagnostics that a developer or coding agent needs to see: important API
misuse, ignored parameters that change behavior, degraded or incomplete
output, and unexpected fallbacks. Agents and CLI users only see the console;
in-app `st.warning` / `st.error` / `st.exception` from library code are
invisible to them unless they are also logged.

Do not over-log. Console noise hides real issues. The library may handle
potentially non-ideal API usage silently when it is not important enough to
surface.

Use `stack_info=True` when the user call site matters. Prefer
`_LOGGER.warning("%s", message, stack_info=True)` when `message` may contain
`%`. Raised `StreamlitAPIException` subclasses are already logged by the
uncaught-exception handler; do not double-log those.

### In-app UI vs console-only

Do not use `st.warning`, `st.error`, or `st.exception` from library internals
as the only signal. If you show one of those, also log the same message.

- **Stay silent** when a quirk can be handled without it mattering to the
  developer or agent (benign coercion, unused optional kwargs that never
  applied, other smart fallbacks).
- **Log only** when the command still works but a developer or agent should
  know (explicitly provided `sample_rate` on non-numpy audio, number-input
  format that does not match the value type).
- **Log and show UI** when the app is actually misbehaving or data is
  incomplete (widget inside a cached function, display commands in
  `refresh_mode="background"`, JSON keys dropped, `st.echo` cannot read the
  source file). Use `st.exception(StreamlitAPIWarning)` when the in-app stack
  should point at user code.
- **Deprecations:** use `show_deprecation_warning()`, which already warns in the
  terminal. Say "in a future release" instead of a removal date.

## Element self-containment

- Keep an element's logic in its own module: `elements/<element>.py`, or `elements/widgets/<widget>.py` for widgets. Commands that already share a module, such as those in `elements/layouts.py` or `elements/widgets/time_widgets.py`, stay there. Validation, defaults, value serialization, and helpers that only that element uses belong there as module-private functions.
- `elements/lib/` holds helpers that several elements share. Move a helper there once a second element needs it.
- Keep shared infrastructure element-agnostic: `delta_generator.py`, `runtime/` (including session and widget state), and `web/` should not branch on a specific element type. Pass element-specific behavior through existing extension points instead, such as the serializer, deserializer, and presenter a widget passes to `register_widget`. When shared code genuinely needs element-specific behavior, keep that touch point small instead of adding an abstraction to avoid it.

## Metrics

- Use `gather_metrics` only for public `st.*` APIs. Never use it for internal methods or functions.

## Streamlit Backend Performance Hot Paths

Changes to these high-fan-out internals can affect every command, message, session, or rerun. Keep work in them minimal, and add or extend performance coverage when modifying these areas:

- **Element creation and enqueueing** (`delta_generator.py`, element-ID calculation, public-command metrics): Avoid extra validation, hashing, protobuf copies, or context work per `st.*` call.
- **ForwardMsg hashing, caching, and serialization** (`runtime/forward_msg_cache.py`, protobuf transport): Messages can be serialized for hashing and again for transport. Avoid extra copies or passes over large payloads, including on cache hits.
- **Delta queueing and WebSocket flushing** (`runtime/forward_msg_queue.py`, `runtime.py`, WebSocket handlers): Preserve delta coalescing, bounded queues, and event-loop responsiveness; message count and flush cadence directly affect throughput and backpressure.
- **Script reruns and session/widget state** (`script_runner.py`, `runtime/state/session_state.py`): Avoid additional full-state scans, expensive equality checks, unstable widget IDs, or cleanup work repeated for every rerun and session.
- **`st.cache_data` and `st.cache_resource`** (`runtime/caching/`): Hits still hash arguments; `st.cache_data` also copies and unpickles results. Be careful with large keys/results, serialization, validation, replayed messages, and lock scope.
- **Dataframe/Arrow and streaming paths** (`dataframe_util.py`, `elements/arrow.py`, `elements/write.py`): Avoid dataframe conversions and copies, repeated Arrow serialization, per-cell styling work, and many tiny streaming updates that repeatedly rebuild growing payloads.

## Agent API element descriptions

Every `st.*` command that emits an element or container provides an agent description. Build it with `agent_spec.element(...)` or `agent_spec.block(...)` in the same function that fills the proto, and pass it as `agent_props=`. The exceptions are listed in the coverage test's `_NOT_DESCRIBED`: a command that delegates to another command, or one that never joins the element tree. That test holds each description to the command's signature. Details are in `elements/lib/agent_spec.py`.

The JSON is stored on `ForwardMsg.metadata.agent_props`. The builders return `None` unless `register_agent_session` marked the session, which the agent API does for each session it creates. To check descriptions end to end, run the app with `--server.enableAgentApi=true` and `POST {}` to `/_stcore/agent/interact`; the snapshot it returns is built from these descriptions. `GET /_stcore/agent/openapi.json` serves the protocol's OpenAPI document, the reference for what `interact` accepts and returns. `runtime/agent/protocol.py` builds it and derives its enums and request fields from the code, so a new request field, or a new `support`, `kind`, `unavailable`, or `status` value, needs a description there, or building the document fails. `POST /_stcore/agent/mcp` serves the same protocol as an MCP server; its `interact` and `get_data` tool descriptions, also in `protocol.py`, are hand-written, so keep them in step when the snapshot or the error codes they describe change.

- **Public names only:** the first argument is the public command name; each keyword is one of the command's parameter names, never a proto field name or synonym. Pass `key=element_id` for an element with an identity.
- **Report what changes meaning or use, omit presentation:** pass a value that reads as the public parameter, and `None` for an unset optional parameter, which is dropped. Leave out width, height, gaps, alignment, colors, and other styling.
- **Choose the value case by case:** use the author's argument or an already processed form of it, whichever reads beside the command's docstring. Dedented and stringified text is fine. Omit a documented default (`unsafe_allow_html` when false, `format=None`, `hide_index=None`); the docstring explains the fallback. Use the processed result when the author's object cannot be reported, such as an iterable already consumed into `column_order`.
- **Publish nothing the browser does not receive:** a description must not reveal data the page never gets, such as a secret, a field the proto drops, or the unreduced form of a value the browser only receives rounded. A processed parameter value is fine; extra information is not.
- **Widgets:** pass `action="value"` (or `"trigger"`) and a `value_schema` built from the `agent_spec` constants (`STRING`, `INTEGER`, `DATE`, `list_of`, `range_of`, …). A widget with options reports the `format_func` labels, so its schema is `STRING`. Set `clearable=True` when a later value can be emptied: choosing the current value again, or clearing back to an empty default. Pass `choices` when the values a request may send are not the `options` parameter: `st.tabs` passes its labels, and `st.feedback` passes the indexes because `options` names the set. Agent requests are validated against that description, so a wrong field refuses a legal value: `action` chooses `widget_state` or `trigger`; `value_schema` chooses the JSON type; `clearable` chooses what `null` does. `options` or `choices` decide whether a JSON number is sent as an option's label, which `accept_new_options` turns off, and which options an error lists. Whether a value is one of the options, `max_selections`, the bounds, `max_chars`, a layout such as a date's, a range's length, and whether a `required` widget may be emptied are decided by the widget's own validator (`WidgetMetadata.validator`), never by the description.
- **Arguments are evaluated in every session, browsers included.** They must never raise for an input the command accepts (never truth-test a sequence parameter: a NumPy array or pandas Series has no truth value), and expensive preparation belongs behind `agent_spec.is_recording()`.
- **Data:** a table, chart, or map passes `data_builder=` a function that builds its `data` with `elements/lib/agent_data.py`. `agent_spec` calls it only while recording, so nothing it reads costs a browser session, and an exception in it reports no `data` instead of failing the command. For one Arrow stream from the payload, pass `lambda: agent_data.arrow(proto.arrow_data.data, coordinates=self.dg._get_write_delta_path_str())`: it reports the schema and a preview bounded by `server.agentPreviewRows`, and a `url` serving the complete data the browser receives, or says why nothing does. For a chart reported as its specification, pass `lambda: agent_data.raw_spec(proto.spec)`. Anything else gets an element-specific builder function in the element's module. Read a payload such as `proto.arrow_data.data`, which copies it, only inside that function or an `is_recording()` guard. The snapshot copies the block and checks that it resolves.
- **Gaps are explicit:** set `support="browser_required"` when rendering depends on JavaScript the agent API does not run, and `support="action_unsupported"` when a browser user can act on the element and this API only reports that action. A display-only element has no `support` field.
- **Every parameter is decided:** report it, or list it in the coverage test's `_OMITTED_EVERYWHERE` or `_OMITTED` with the reason. A reported name that is not a parameter goes in `_DERIVED_PROPS`. The test fails until one of these is done.

## Embedded agent skills

User-facing skills ship under `lib/streamlit/.agents/skills/` (for example, `developing-with-streamlit`). Keep them current as features land; follow `lib/streamlit/.agents/skills/AGENTS.md`.

The global meta-skill in `lib/streamlit/.agents/meta-skill/developing-with-streamlit/` routes agents to these skills through its `scripts/discover.py`, which runs on users' machines under whatever Python the agent finds. That script stays Python 3.8 compatible, uses only the standard library, and prints instead of logging; its module docstring lists the constraints. The root `skills.sh.json` lists the parent folder `lib/streamlit/.agents/meta-skill/` (the Skills CLI searches its children), so `npx skills add streamlit/streamlit --skill developing-with-streamlit` installs the meta-skill; update that path if the parent folder moves.

Starting an app with `streamlit run`, `streamlit hello`, or `App.run()` updates outdated global copies of the meta-skill (`update_global_skills` in `web/skills.py`). Headless starts and an `st.App` served directly by an ASGI server such as `uvicorn` skip it. It replaces a copy only when each of its files matches a digest in `_META_SKILL_DIGESTS`, the list of every official meta-skill file. When you change a meta-skill file, add its new digest there (labeled with the next unreleased minor version, since `lib/pyproject.toml` stays on the latest released version on `develop`) and keep the old ones; `test_shipped_meta_skill_files_are_listed_as_official` fails and prints the digest to add. The content skill at `.agents/skills/developing-with-streamlit` stores the release's major.minor in `metadata.version`. `scripts/update_version.py` stamps that line on each release, so do not edit it by hand.

## Unit Tests

We use the unit tests to cover internal behavior that can work without the web / backend
counterpart and the e2e tests to test the entire system. We aim for high unit test
coverage (95% or higher) of our Python code in `lib/streamlit`.

- Under `lib/tests/streamlit`, add a new test file
- Preferably in the mirrored directory structure as the non-test files.
- Naming: `my_example_test.py`
- Anti-regression checks: Where practical, go beyond the happy path by covering a plausible failure mode or edge case (invalid input, boundary condition, absent side effect). Do **not** add assertions that are logically implied by an earlier assertion — e.g., if you assert `x is True`, asserting `x is not False` is a tautology and adds no value. See `lib/tests/AGENTS.md` for detailed guidance and examples.
- Coverage exclusions: Use `# pragma: no cover` for code that cannot reasonably be tested, such as import fallbacks for optional dependencies, "should never happen" defensive checks, or platform-specific unreachable paths. Include a brief reason, e.g., `# pragma: no cover - optional dep` or `# pragma: no cover - defensive`.

### Public API changes

Cover new public `st.*` commands and new or changed parameters in typing tests (`lib/tests/streamlit/typing/`; see below). When a command can be represented as an element or block, support the same changes in AppTest (`lib/streamlit/testing/v1/`): a typed node, query properties on both `AppTest` and `Block`, interaction methods for widgets, and the new or changed parameter on that node.

### Typing Tests

We have typing tests in `lib/tests/streamlit/typing` for our public API to catch
typing errors in parameters or return types by using mypy, ty, and `assert_type`.

- **These are NOT pytest tests** — they are checked by mypy and ty, never executed at runtime.
- All assertions and imports go inside `if TYPE_CHECKING:` blocks.
- Do **not** use `def test_*()` functions. Import mixin methods directly
  (e.g. `LayoutsMixin().expander`). For module-level objects such as
  `st.context`, `st.user`, `st.bottom`, and `st.App`, import
  `streamlit as st`.
- Always include `from __future__ import annotations` at the top.
- Overloads discriminated on `bool` need an explicit fallback overload for
  non-literal values, because mypy does not expand `bool` into
  `Literal[True] | Literal[False]`. String-`Literal` discriminators do not
  need that fallback; mypy expands union arguments, so assert the union
  result directly. Cover both the literal cases and the non-literal case.
- Check other typing tests in the `lib/tests/streamlit/typing` directory for inspiration
  (e.g. `radio_types.py`, `file_uploader_types.py`).
- Intentional invalid calls need a suppression for each checker that reports an
  error: `# type: ignore[...]` (mypy) and `# ty: ignore[...]` (ty). Place each
  suppression where its checker reports the diagnostic; use the same line when
  possible. Add a checker's comment only when that checker actually errors —
  ty's `unused-ignore-comment` rule is disabled, so a superfluous suppression
  is silently kept.
- A valid call whose asserted type mypy accepts but ty rejects may use
  `# ty: ignore[type-assertion-failure]`. Add a short note saying what ty infers
  instead, so the suppression can be removed once ty catches up.
- For dict-like return values backed by `AttributeDictionary` /
  `ReadOnlyAttributeDictionary` subclasses (e.g. dataframe/chart selection
  state, `ButtonColumn` click state, `st.data_editor` edit state), and for
  module-level objects that support both notations (`st.context`, `st.user`,
  `st.user.tokens`), assert both attribute and bracket access (e.g.
  `state.selection.rows` and `state["selection"]["rows"]`, or
  `st.context.timezone` and `st.context["timezone"]`). Use a separate
  `TypedDict` (`*Input`) for values users assign (e.g. `selection_default`),
  not the returned attribute-dictionary class.

## Docstrings for Public API

All public-facing API methods (`st.*` namespace) use **NumPy-style docstrings (Numpydoc)** with
reStructuredText directives. Follow these guidelines:

- **Follow existing patterns**: Match the style of docstrings for similar parameters or functions
  in the codebase to ensure consistency.
- **Raw docstrings vs escaping**: If you need to include a backslash in the docstring, prefer a raw docstring (`r"""..."""`) over escaping.
- **Sections**: Always include `Parameters` and `Examples` sections. Include a `Returns` section
  only when the function returns a value that users need to understand and use in their
  application logic (e.g., widgets like `st.button` return `bool`). Display elements that return
  `DeltaGenerator` (e.g., `st.markdown`, `st.metric`) omit the `Returns` section since it's an
  implementation detail. Use `.. note::` for important caveats.
- **Parameter descriptions**: Start with the type (e.g., `label : str`), then describe purpose
  and behavior. Explicitly state defaults in prose, e.g., `"If this is ``None`` (default), ..."`.
  The first line is a noun phrase giving the definition. The remainder of the description should
  be in complete sentences.
- **Inline code**: Use double backticks (` `` `) for code literals, parameter values, and
  `None`/`True`/`False`.
- **Literal options**: List multi-option parameters (e.g., `type : "primary", "secondary"`) with
  bullet points describing each option.
- **Cross-references**: Link to `st.markdown` for Markdown capabilities using RST substitution
  (see existing docstrings for the pattern).
- **Examples**: Use `.. code-block:: python` for examples. Where possible, make the examples fully
  executable (beginning with import statements), label the filename, and end with `.. output::` directive
  and a URL with a reasonable name (e.g., `https://doc-<example-description>.streamlit.app/`). The output
  directive should include a height of at least 200px. Adjust the height to avoid scrolling where reasonable.
  Try to keep examples shorter than 600px. Always include a full empty line after an RST directive.

  ```
  .. code-block:: python
     :filename: streamlit_app.py

     import streamlit as st
  ```

  ```
  .. output::
     https://doc-example.streamlit.app
     height: 200px

  ```

## Exception handling

User-facing API errors raised from `st.*` commands belong in
`streamlit.errors`. Prefer existing reusable exception types over raising a
generic `StreamlitAPIException` with a one-off message. Do not raise native
`ValueError`, `TypeError`, or `RuntimeError` for user-facing `st.*`
validation. Optional-dependency import failures may stay native
(`st.connection` `ModuleNotFoundError`, `st.pyplot` matplotlib `ImportError`).

Non-fatal library diagnostics (ignored parameters, degraded output, cached
widget misuse) should not be raised. Log them only when they are important
for the developer or coding agent to see; otherwise handle them silently.
Add in-app `st.warning` / `st.error` / `st.exception` only when the app is
actually wrong or data is incomplete — see Logging.

- `StreamlitAPIException`: base for malformed user interaction with the Streamlit
  API. Prefer a more specific subclass when one fits. When a bare
  `StreamlitAPIException` is still the right type, pass a stable kebab-case
  `error_id` that is unique per distinct error (reuse the same id when the same
  error is raised from multiple sites; for example
  `failed-loading-secrets-file`). It is stored on the exception and appended in
  uncaught-exception telemetry (`StreamlitAPIException:<error_id>`). Do not put
  widget keys, file paths, or free-text values in `error_id`.
- `StreamlitValueError(parameter, valid_values, *, detail=None)`: use when a
  parameter receives an invalid value from a known set of options, or a short
  open-ended constraint (for example `"a positive duration"`). For a closed
  `[min, max]` interval, use `StreamlitValueOutOfRangeError` instead.
  `valid_values` is the user-facing list of supported values. `parameter` is
  appended in uncaught-exception telemetry (`StreamlitValueError:<parameter>`);
  optional `detail` appears in the error message only. Example:
  `raise StreamlitValueError("type", ["'primary'", "'secondary'", "'tertiary'"])`.
- `StreamlitValueOutOfRangeError(parameter, value, min_value, max_value, *, detail=None)`:
  use when a parameter is outside a closed `[min, max]` interval, including a
  dynamic max such as `len(options) - 1`. `parameter` is appended in
  uncaught-exception telemetry (`StreamlitValueOutOfRangeError:<parameter>`);
  optional `detail` appears in the error message only. Example:
  `raise StreamlitValueOutOfRangeError("index", index, 0, len(options) - 1)`.
- `StreamlitMissingRequiredParameterError(parameter, *, detail=None)`:
  use when a required parameter is missing, `None`, or empty, including an
  empty sequence. `parameter` is appended in uncaught-exception telemetry
  (`StreamlitMissingRequiredParameterError:<parameter>`). Example:
  `raise StreamlitMissingRequiredParameterError("label")`.
- `StreamlitIncompatibleParametersError(first_use, second_use, *other_uses, *, explanation=None)`: use
  when two or more parameter uses cannot be combined. Pass `parameter=value`
  when the conflict depends on a value (`wrap=False`), or the bare parameter
  name when merely providing it conflicts (`on_change`). These strings appear
  only in the displayed error; uncaught-exception telemetry records only the
  exception type. Optional `explanation` is appended when the generic
  "cannot be used together" message needs more context. Example:
  `raise StreamlitIncompatibleParametersError("wrap=False", "horizontal=False")`.
- `StreamlitInvalidParameterTypeError(parameter, provided_type, expected_types, *, detail=None)`:
  use when a parameter has an unsupported type. `parameter` is appended in
  uncaught-exception telemetry (`StreamlitInvalidParameterTypeError:<parameter>`).
  Pass concise type names as strings; optional `detail` appears in the error
  message only. For example,
  `raise StreamlitInvalidParameterTypeError("step", "str", ["int", "timedelta"])`.
- Prefer other shared validators/errors when they already exist for the
  parameter, including:
  - `StreamlitInvalidWidthError` / `StreamlitInvalidHeightError`
    (layout sizing helpers)
  - `StreamlitInvalidColorError`
  - `StreamlitValueBelowMinError` / `StreamlitValueAboveMaxError` (widget
    `value` vs user-configured `min_value` / `max_value`)
  - `StreamlitInvalidMinMaxError` (`min_value` cannot be greater than
    `max_value`; `st.slider` swaps reversed bounds and raises this only
    for equal bounds; `st.date_input` / `st.datetime_input` /
    `st.number_input` reject reversed bounds and allow equal bounds)
  - `StreamlitInvalidURLError(url, protocols)` (`st.logo(link=)`, page-config
    menu items). Pass the allowed schemes, for example `["http", "https"]`.
    `protocols` defaults to `("http", "https", "mailto")`.
  - `StreamlitInvalidFormCallbackError` (form callback policy)
  - `StreamlitInvalidLayoutContextError` (command used in a disallowed layout,
    form, dialog, or fragment context — including opening a second dialog in the
    same run, writing to a container across a parallel-fragment boundary, or
    `st.rerun(scope="fragment")` outside a fragment rerun)
  - `StreamlitDuplicateElementKey` (duplicate user `key`, including `st.form`)
  - `StreamlitWidgetAlreadyInstantiatedError` (session state assigned after the
    widget with that key is instantiated this run)
  - `StreamlitDefaultNotInOptionsError` (default/index not in widget `options`;
    `st.tabs` `default` uses `StreamlitValueError` because this message is
    worded for widget options, not tab labels)
  - `StreamlitPageNotFoundError` (missing page path, `st.Page` file, `switch_page`,
    `page_link`)
  - `StreamlitDataframeConversionError` (value cannot be converted to a
    DataFrame, Arrow table, Series, or single-column list)

Reserve bare `StreamlitAPIException` for one-off cases that no shared type
covers and that users are expected to hit uncommonly (serialization failures
and similar). Always pass `error_id` at those remaining sites. The inventory
test in `lib/tests/streamlit/errors_test.py` fails if any production
`StreamlitAPIException(...)` omits `error_id`.

## Theming and Layout

- **Theming and layout calculations must be done in the frontend, not the Python backend.**
- Do not use `get_option("theme.primaryColor")` or similar theme options in backend code. This is unreliable because themes can be configured in multiple ways and the backend may not have access to the actual active theme.
- Pixel-based or rem-based calculations (sizing, spacing, responsive layouts) must be handled on the frontend side where the rendering context is available.
- The backend should pass semantic data to the frontend; let the frontend handle all visual presentation logic.
