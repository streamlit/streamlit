# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2026)
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

from __future__ import annotations

import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING
from unittest.mock import MagicMock, patch

import pytest

from streamlit.commands.execution_control import (
    _new_fragment_id_queue,
    rerun,
    stop,
    switch_page,
)
from streamlit.errors import (
    NoSessionContext,
    StreamlitAPIException,
    StreamlitInvalidLayoutContextError,
    StreamlitInvalidParameterTypeError,
    StreamlitPageNotFoundError,
    StreamlitValueError,
)
from streamlit.navigation.page import Page
from streamlit.runtime.scriptrunner import RerunData, RerunException
from streamlit.runtime.scriptrunner_utils.script_run_context import (
    RunLocation,
    SessionIdentity,
    ThreadState,
    background_identity,
)
from streamlit.testing.v1 import AppTest
from tests.delta_generator_test_case import DeltaGeneratorTestCase

if TYPE_CHECKING:
    from collections.abc import Callable


class NewFragmentIdQueueTest(unittest.TestCase):
    def test_returns_empty_list_if_scope_is_app(self):
        assert _new_fragment_id_queue(None, scope="app") == []

    def test_raises_exception_if_no_fragment_id_queue(self):
        ctx = MagicMock()
        ctx.fragment_ids_this_run = []

        with pytest.raises(StreamlitInvalidLayoutContextError):
            _new_fragment_id_queue(ctx, scope="fragment")

    def test_asserts_if_curr_id_not_in_queue(self):
        ctx = MagicMock()
        ctx.fragment_ids_this_run = ["some_fragment_id"]
        ThreadState.initialize(fragment_id="some_other_fragment_id")

        with pytest.raises(
            RuntimeError,
            match=r"Could not find current_fragment_id in fragment_id_queue. This should never happen.",
        ):
            _new_fragment_id_queue(ctx, scope="fragment")

    def test_drops_items_in_queue_until_curr_id(self):
        ctx = MagicMock()
        ctx.fragment_ids_this_run = [
            "id1",
            "id2",
            "id3",
            "curr_id",
            "id4",
            "id5",
        ]
        ThreadState.initialize(fragment_id="curr_id")

        assert _new_fragment_id_queue(ctx, scope="fragment") == [
            "curr_id",
            "id4",
            "id5",
        ]


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_rerun_is_fragment_scoped_rerun_flag_false(patched_get_script_run_ctx):
    ctx = MagicMock()
    patched_get_script_run_ctx.return_value = ctx
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    rerun(scope="app")

    ctx.script_requests.request_rerun.assert_called_with(
        RerunData(
            query_string=ctx.query_string,
            page_script_hash=ctx.page_script_hash,
            fragment_id_queue=[],
            is_fragment_scoped_rerun=False,
            cached_message_hashes=ctx.cached_message_hashes,
            context_info=ctx.context_info,
        )
    )


@patch(
    "streamlit.commands.execution_control._new_fragment_id_queue",
    MagicMock(return_value=["some_fragment_ids"]),
)
@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_rerun_is_fragment_scoped_rerun_flag_true(patched_get_script_run_ctx):
    ctx = MagicMock()
    patched_get_script_run_ctx.return_value = ctx
    ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

    rerun(scope="fragment")

    ctx.script_requests.request_rerun.assert_called_with(
        RerunData(
            query_string=ctx.query_string,
            page_script_hash=ctx.page_script_hash,
            fragment_id_queue=["some_fragment_ids"],
            is_fragment_scoped_rerun=True,
            cached_message_hashes=ctx.cached_message_hashes,
            context_info=ctx.context_info,
        )
    )


def test_st_rerun_scope_positional() -> None:
    """scope can be passed positionally, not just as a keyword argument."""
    with patch(
        "streamlit.commands.execution_control.get_script_run_ctx"
    ) as mock_ctx_fn:
        ctx = MagicMock()
        mock_ctx_fn.return_value = ctx
        ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)
        rerun("app")
        ctx.script_requests.request_rerun.assert_called_once()
        call = ctx.script_requests.request_rerun.call_args[0][0]
        assert call.is_fragment_scoped_rerun is False


def test_st_rerun_empty_string_raises() -> None:
    """st.rerun('') raises StreamlitValueError."""
    with pytest.raises(StreamlitValueError, match="empty string"):
        rerun("")


def test_st_rerun_empty_list_raises() -> None:
    """st.rerun([]) raises StreamlitValueError."""
    with pytest.raises(StreamlitValueError, match="empty list"):
        rerun([])


@pytest.mark.parametrize("reserved", ["app", "fragment"])
def test_st_rerun_list_with_reserved_name_raises(reserved: str) -> None:
    """st.rerun([<reserved>]) raises StreamlitValueError for reserved names."""
    with pytest.raises(StreamlitValueError, match="reserved scope name"):
        rerun([reserved])


def test_st_rerun_list_with_empty_string_raises() -> None:
    """st.rerun(["charts", ""]) raises StreamlitValueError for empty string items."""
    with pytest.raises(StreamlitValueError, match="empty string"):
        rerun(["charts", ""])


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_rerun_list_with_int_items_normalizes(
    patched_get_script_run_ctx: MagicMock,
) -> None:
    """st.rerun([1, 2]) normalizes int items to strings and resolves them."""
    ctx = MagicMock()
    ctx.fragment_storage.resolve_target.return_value = ["frag_1", "frag_2"]
    patched_get_script_run_ctx.return_value = ctx

    ThreadState.initialize(run_location=RunLocation.CALLBACK)

    with pytest.raises(RerunException) as exc_info:
        rerun([1, 2])

    ctx.fragment_storage.resolve_target.assert_called_once_with(["1", "2"])
    data = exc_info.value.rerun_data
    assert data.fragment_id_queue == ["frag_1", "frag_2"]


def test_st_rerun_list_with_invalid_type_raises() -> None:
    """st.rerun([3.14]) raises StreamlitInvalidParameterTypeError for non-string/non-int items."""
    with pytest.raises(StreamlitInvalidParameterTypeError):
        rerun([3.14])


def test_st_rerun_invalid_scope_type_raises() -> None:
    """st.rerun(scope=3.14) raises StreamlitInvalidParameterTypeError for unsupported types."""
    with pytest.raises(StreamlitInvalidParameterTypeError):
        rerun(3.14)


def test_st_rerun_bytes_scope_raises() -> None:
    """st.rerun(b"charts") raises StreamlitInvalidParameterTypeError."""
    with pytest.raises(StreamlitInvalidParameterTypeError):
        rerun(b"charts")


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_rerun_int_scope_normalizes(patched_get_script_run_ctx: MagicMock) -> None:
    """st.rerun(scope=42) normalizes the int to '42' and resolves it."""
    ctx = MagicMock()
    ctx.fragment_storage.resolve_target.return_value = ["frag_42"]
    patched_get_script_run_ctx.return_value = ctx

    ThreadState.initialize(run_location=RunLocation.CALLBACK)

    with pytest.raises(RerunException) as exc_info:
        rerun(42)

    ctx.fragment_storage.resolve_target.assert_called_once_with("42")
    data = exc_info.value.rerun_data
    assert data.fragment_id_queue == ["frag_42"]
    assert data.is_fragment_scoped_rerun is True


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_key_scope_resolves_target_without_queueing(patched_get_script_run_ctx) -> None:
    """st.rerun('charts') resolves the key via fragment_storage but does not
    call request_rerun — the request is deferred to _call_callbacks."""
    ctx = MagicMock()
    ctx.fragment_storage.resolve_target.return_value = ["frag_id_1"]
    patched_get_script_run_ctx.return_value = ctx

    ThreadState.initialize(run_location=RunLocation.CALLBACK)

    with pytest.raises(RerunException) as exc_info:
        rerun("charts")

    ctx.fragment_storage.resolve_target.assert_called_once_with("charts")
    ctx.script_requests.request_rerun.assert_not_called()
    data = exc_info.value.rerun_data
    assert data.fragment_id_queue == ["frag_id_1"]
    assert data.is_fragment_scoped_rerun is True


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_key_scope_from_fragment_callback_preempts(
    patched_get_script_run_ctx,
) -> None:
    """st.rerun('charts') from a fragment widget sets is_fragment_scoped_rerun=True.

    A keyed target always replaces the interaction's default rerun, regardless of
    whether the triggering widget lives in the main script or inside a fragment.
    """
    ctx = MagicMock()
    ctx.fragment_storage.resolve_target.return_value = ["frag_id_1"]
    patched_get_script_run_ctx.return_value = ctx

    ThreadState.initialize(run_location=RunLocation.CALLBACK, fragment_id="enclosing")

    with pytest.raises(RerunException) as exc_info:
        rerun("charts")

    ctx.script_requests.request_rerun.assert_not_called()
    data = exc_info.value.rerun_data
    assert data.fragment_id_queue == ["frag_id_1"]
    assert data.is_fragment_scoped_rerun is True


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_callback_rerun_always_raises_rerun_exception(
    patched_get_script_run_ctx,
) -> None:
    """st.rerun() from a callback raises RerunException directly for all scopes.

    This ensures the callback halts immediately and _run_callback_and_record_rerun
    can classify the request, regardless of the compose/preempt flag.
    """
    ctx = MagicMock()
    ctx.fragment_storage.resolve_target.return_value = ["frag_id"]
    patched_get_script_run_ctx.return_value = ctx

    for scope, fragment_id in [
        ("app", None),
        ("charts", None),
        ("charts", "enclosing"),
    ]:
        ThreadState.initialize(
            run_location=RunLocation.CALLBACK, fragment_id=fragment_id
        )
        with pytest.raises(RerunException):
            rerun(scope)


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_list_scope_delegates_to_resolve_target(patched_get_script_run_ctx) -> None:
    """st.rerun(['charts', 'table']) passes the list to resolve_target."""
    ctx = MagicMock()
    ctx.fragment_storage.resolve_target.return_value = ["frag_1", "frag_2"]
    patched_get_script_run_ctx.return_value = ctx

    ThreadState.initialize(run_location=RunLocation.CALLBACK)

    with pytest.raises(RerunException) as exc_info:
        rerun(["charts", "table"])

    ctx.fragment_storage.resolve_target.assert_called_once_with(["charts", "table"])
    ctx.script_requests.request_rerun.assert_not_called()
    data = exc_info.value.rerun_data
    assert data.fragment_id_queue == ["frag_1", "frag_2"]
    assert data.is_fragment_scoped_rerun is True


def test_key_scope_raises_outside_callback() -> None:
    """Passing a fragment key from the main script body raises StreamlitAPIException."""
    with patch(
        "streamlit.commands.execution_control.get_script_run_ctx"
    ) as mock_ctx_fn:
        ctx = MagicMock()
        mock_ctx_fn.return_value = ctx
        ThreadState.initialize(run_location=RunLocation.MAIN_SCRIPT)

        with pytest.raises(StreamlitAPIException, match="widget callback"):
            rerun("charts")


def test_key_scope_raises_from_fragment_body() -> None:
    """Passing a fragment key from inside a fragment body raises StreamlitAPIException."""
    with patch(
        "streamlit.commands.execution_control.get_script_run_ctx"
    ) as mock_ctx_fn:
        ctx = MagicMock()
        mock_ctx_fn.return_value = ctx
        ThreadState.initialize(run_location=RunLocation.FRAGMENT)

        with pytest.raises(StreamlitAPIException, match="widget callback"):
            rerun("charts")


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_key_scope_unknown_name_propagates_exception(
    patched_get_script_run_ctx,
) -> None:
    """resolve_target's StreamlitAPIException propagates uncaught from st.rerun()."""
    ctx = MagicMock()
    ctx.fragment_storage.resolve_target.side_effect = StreamlitAPIException(
        "No fragment found for target 'unknown'"
    )
    patched_get_script_run_ctx.return_value = ctx

    ThreadState.initialize(run_location=RunLocation.CALLBACK)

    with pytest.raises(StreamlitAPIException, match="No fragment found"):
        rerun("unknown")


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_context_info(patched_get_script_run_ctx):
    """Test that context_info is passed to RerunData in st.switch_page."""
    ctx = MagicMock()
    ctx.pages_manager = MagicMock()  # Ensure pages_manager is present
    ctx.script_requests = MagicMock()
    ctx.main_script_path = "/some/path/your_app.py"
    ctx.query_string = ""
    ctx.page_script_hash = "some_hash"  # This is for the current page, not the target
    ctx.cached_message_hashes = MagicMock()
    ctx.context_info = {"test_key": "test_value"}  # Set a specific context_info
    ctx.session_state = MagicMock()

    query_params_cm = MagicMock()
    mock_query_params = MagicMock()
    query_params_cm.__enter__.return_value = mock_query_params
    query_params_cm.__exit__.return_value = False
    ctx.session_state.query_params.return_value = query_params_cm

    patched_get_script_run_ctx.return_value = ctx

    # Mock the Page object and its _script_hash attribute
    mock_page = MagicMock(spec=Page)
    mock_page._script_hash = "target_page_hash"
    mock_page.is_external = False

    with patch(
        "streamlit.commands.execution_control.get_main_script_directory",
        return_value="/some/path",
    ):
        switch_page(mock_page)

    ctx.script_requests.request_rerun.assert_called_once()
    call_args = ctx.script_requests.request_rerun.call_args[0][0]
    assert isinstance(call_args, RerunData)
    assert call_args.page_script_hash == "target_page_hash"
    assert call_args.context_info == {"test_key": "test_value"}
    mock_query_params.replace_unbound.assert_called_once_with()


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_applies_query_params(patched_get_script_run_ctx):
    """Test that providing query_params sets them before rerunning."""
    ctx = MagicMock()
    ctx.query_string = ""
    ctx.cached_message_hashes = frozenset()
    ctx.context_info = {"foo": "bar"}
    ctx.script_requests = MagicMock()
    ctx.session_state = MagicMock()

    query_params_cm = MagicMock()
    mock_query_params = MagicMock()
    query_params_cm.__enter__.return_value = mock_query_params
    query_params_cm.__exit__.return_value = False
    ctx.session_state.query_params.return_value = query_params_cm

    def _replace_unbound_side_effect(value):
        assert value == {"team": "streamlit"}
        ctx.query_string = "team=streamlit"

    mock_query_params.replace_unbound.side_effect = _replace_unbound_side_effect

    mocked_page = MagicMock(spec=Page)
    mocked_page._script_hash = "target_page_hash"
    mocked_page.is_external = False

    patched_get_script_run_ctx.return_value = ctx

    switch_page(mocked_page, query_params={"team": "streamlit"})

    mock_query_params.replace_unbound.assert_called_once_with({"team": "streamlit"})

    ctx.script_requests.request_rerun.assert_called_once()
    rerun_arg = ctx.script_requests.request_rerun.call_args[0][0]
    assert isinstance(rerun_arg, RerunData)
    assert rerun_arg.query_string == "team=streamlit"
    assert rerun_arg.page_script_hash == "target_page_hash"


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_applies_iterable_query_params(patched_get_script_run_ctx):
    """Test that tuple-based query_params are accepted."""
    ctx = MagicMock()
    ctx.query_string = ""
    ctx.cached_message_hashes = frozenset()
    ctx.context_info = {}
    ctx.script_requests = MagicMock()
    ctx.session_state = MagicMock()

    query_params_cm = MagicMock()
    mock_query_params = MagicMock()
    query_params_cm.__enter__.return_value = mock_query_params
    query_params_cm.__exit__.return_value = False
    ctx.session_state.query_params.return_value = query_params_cm

    query_param_items = [
        ("foo", "bar"),
        ("stream", ["lit", "rocks"]),
    ]

    def _replace_unbound_side_effect(value):
        assert value == query_param_items
        ctx.query_string = "foo=bar&stream=lit&stream=rocks"

    mock_query_params.replace_unbound.side_effect = _replace_unbound_side_effect

    mocked_page = MagicMock(spec=Page)
    mocked_page._script_hash = "target_page_hash"
    mocked_page.is_external = False

    patched_get_script_run_ctx.return_value = ctx

    switch_page(mocked_page, query_params=query_param_items)

    mock_query_params.replace_unbound.assert_called_once_with(query_param_items)

    ctx.script_requests.request_rerun.assert_called_once()
    rerun_arg = ctx.script_requests.request_rerun.call_args[0][0]
    assert isinstance(rerun_arg, RerunData)
    assert rerun_arg.query_string == "foo=bar&stream=lit&stream=rocks"
    assert rerun_arg.page_script_hash == "target_page_hash"


@pytest.mark.parametrize(
    ("switch_query_params", "expected_query_params"),
    [
        (None, {}),
        ({"ref": "home"}, {"ref": "home"}),
    ],
)
def test_st_switch_page_drops_query_param_bound_on_source_page(
    switch_query_params: dict[str, str] | None,
    expected_query_params: dict[str, str],
) -> None:
    """st.switch_page works while the URL holds a bound widget value.

    The widget only renders on the page being left, so the target page drops its
    param along with the unbound ones.
    """

    def script() -> None:
        import streamlit as st

        def go() -> None:
            st.switch_page(other_page, query_params=st.session_state.switch_params)

        def home() -> None:
            st.segmented_control(
                "Product", ["A", "B"], default="A", key="product", bind="query-params"
            )
            st.button("Go", on_click=go)

        def other() -> None:
            st.text(f"query params: {st.query_params.to_dict()}")

        home_page = st.Page(home, title="Home", default=True)
        other_page = st.Page(other, title="Other")
        st.navigation([home_page, other_page]).run()

    at = AppTest.from_function(script)
    at.query_params["product"] = "B"
    at.query_params["utm"] = "x"
    at.session_state.switch_params = switch_query_params
    at.run()
    at.button[0].click().run()

    assert not at.exception
    assert [text.value for text in at.text] == [
        f"query params: {expected_query_params}"
    ]


def test_st_switch_page_keeps_query_param_bound_in_main_script() -> None:
    """st.switch_page keeps the param of a widget bound in the main script."""

    def script() -> None:
        import streamlit as st

        def go() -> None:
            st.switch_page(other_page)

        st.sidebar.segmented_control(
            "Product", ["A", "B"], default="A", key="product", bind="query-params"
        )

        def home() -> None:
            st.button("Go", on_click=go)

        def other() -> None:
            st.text(f"query params: {st.query_params.to_dict()}")

        home_page = st.Page(home, title="Home", default=True)
        other_page = st.Page(other, title="Other")
        st.navigation([home_page, other_page]).run()

    at = AppTest.from_function(script)
    at.query_params["product"] = "B"
    at.query_params["utm"] = "x"
    at.run()
    at.button[0].click().run()

    assert not at.exception
    assert [text.value for text in at.text] == ["query params: {'product': 'B'}"]
    assert at.session_state.product == "B"


def test_st_switch_page_to_current_page_keeps_bound_query_param() -> None:
    """st.switch_page to the current page clears unbound params only."""

    def script() -> None:
        import streamlit as st

        def go() -> None:
            st.switch_page(home_page)

        def home() -> None:
            st.segmented_control(
                "Product", ["A", "B"], default="A", key="product", bind="query-params"
            )
            st.button("Go", on_click=go)
            st.text(f"query params: {st.query_params.to_dict()}")

        home_page = st.Page(home, title="Home", default=True)
        st.navigation([home_page, st.Page(lambda: None, title="Other")]).run()

    at = AppTest.from_function(script)
    at.query_params["product"] = "B"
    at.query_params["utm"] = "x"
    at.run()
    at.button[0].click().run()

    assert not at.exception
    assert [text.value for text in at.text] == ["query params: {'product': 'B'}"]
    assert at.session_state.product == "B"


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_rejects_invalid_query_params(patched_get_script_run_ctx):
    """Invalid query_params types raise StreamlitInvalidParameterTypeError."""
    ctx = MagicMock()
    ctx.session_state = MagicMock()
    ctx.script_requests = MagicMock()
    ctx.query_string = ""
    ctx.cached_message_hashes = frozenset()
    ctx.context_info = {}

    query_params_cm = MagicMock()
    mock_query_params = MagicMock()
    query_params_cm.__enter__.return_value = mock_query_params
    query_params_cm.__exit__.return_value = False
    ctx.session_state.query_params.return_value = query_params_cm

    patched_get_script_run_ctx.return_value = ctx

    mocked_page = MagicMock(spec=Page)
    mocked_page._script_hash = "target_page_hash"
    mocked_page.is_external = False

    with pytest.raises(
        StreamlitInvalidParameterTypeError, match=r"Invalid `query_params` type"
    ):
        switch_page(mocked_page, query_params="not valid")  # type: ignore[arg-type]

    ctx.script_requests.request_rerun.assert_not_called()
    mock_query_params.replace_unbound.assert_not_called()


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_raises_for_external_page(patched_get_script_run_ctx):
    """Test that st.switch_page raises an error for external URL pages."""
    ctx = MagicMock()
    ctx.script_requests = MagicMock()
    patched_get_script_run_ctx.return_value = ctx

    mock_page = MagicMock(spec=Page)
    mock_page.is_external = True

    with pytest.raises(StreamlitAPIException, match=r"external URL pages"):
        switch_page(mock_page)

    ctx.script_requests.request_rerun.assert_not_called()


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_raises_no_session_context_when_no_ctx(
    patched_get_script_run_ctx,
):
    """``switch_page`` raises ``NoSessionContext`` when called without a session."""
    patched_get_script_run_ctx.return_value = None

    with pytest.raises(NoSessionContext):
        switch_page("any_page.py")


@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_raises_no_session_context_when_ctx_has_no_requests(
    patched_get_script_run_ctx,
):
    """``switch_page`` raises ``NoSessionContext`` if ``ctx`` lacks script requests."""
    ctx = MagicMock()
    ctx.script_requests = None
    patched_get_script_run_ctx.return_value = ctx

    with pytest.raises(NoSessionContext):
        switch_page("any_page.py")


def test_switch_page_raises_from_parallel_worker() -> None:
    """st.switch_page raises StreamlitAPIException when called from a parallel worker."""
    ThreadState.initialize(is_parallel_worker=True)
    try:
        with pytest.raises(StreamlitAPIException) as exc_info:
            switch_page("pages/test.py")

        assert "st.switch_page" in str(exc_info.value)
        assert "parallel fragment" in str(exc_info.value)
    finally:
        ThreadState.initialize(is_parallel_worker=False)


def _make_pages_lookup_ctx(resolved_script_path: str) -> MagicMock:
    """Return a mocked ``ScriptRunContext`` with a single registered page."""
    ctx = MagicMock()
    ctx.script_requests = MagicMock()
    ctx.session_state = MagicMock()
    ctx.query_string = ""
    ctx.cached_message_hashes = MagicMock()
    ctx.context_info = {}
    ctx.main_script_path = "/some/path/your_app.py"
    ctx.pages_manager.get_pages.return_value = {
        "hash_1": {
            "script_path": resolved_script_path,
            "page_script_hash": "page_1_hash",
        },
    }

    query_params_cm = MagicMock()
    query_params_cm.__enter__.return_value = MagicMock()
    query_params_cm.__exit__.return_value = False
    ctx.session_state.query_params.return_value = query_params_cm

    return ctx


@pytest.mark.parametrize(
    "page_arg",
    [
        pytest.param("pages/page_1.py", id="string_path"),
        pytest.param(Path("pages/page_1.py"), id="path_object"),
        pytest.param("../shared/page_1.py", id="parent_relative"),
        pytest.param("C:\\app\\page_1.py", id="windows_drive_absolute"),
    ],
)
@patch("streamlit.env_util.IS_WINDOWS", True)
@patch("streamlit.commands.execution_control.normalize_path_join")
@patch(
    "streamlit.commands.execution_control.get_main_script_directory",
    return_value="/some/path",
)
@patch("os.path.realpath", side_effect=lambda p: p)
@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_with_path_argument(
    patched_get_script_run_ctx,
    _patched_realpath,
    _patched_get_main_script_directory,
    patched_normalize_path_join,
    page_arg,
):
    """Resolve string and Path arguments, including parent-relative and drive paths."""
    patched_normalize_path_join.return_value = "/some/path/pages/page_1.py"
    ctx = _make_pages_lookup_ctx("/some/path/pages/page_1.py")
    patched_get_script_run_ctx.return_value = ctx

    switch_page(page_arg)

    ctx.script_requests.request_rerun.assert_called_once()
    rerun_arg = ctx.script_requests.request_rerun.call_args[0][0]
    assert rerun_arg.page_script_hash == "page_1_hash"


@pytest.mark.parametrize(
    "page_arg",
    [
        pytest.param("\\\\server\\share\\page.py", id="backslash_unc"),
        pytest.param("//server/share/page.py", id="forward_slash_unc"),
        pytest.param("/\\server\\share\\page.py", id="forward_then_backslash_unc"),
        pytest.param("\\/server/share/page.py", id="backslash_then_forward_unc"),
        pytest.param("\\\\?\\UNC\\server\\share\\page.py", id="extended_unc"),
        pytest.param("\\\\?\\C:\\app\\page.py", id="extended_local"),
        pytest.param("\\\\.\\device\\page.py", id="device_namespace"),
        pytest.param(Path("\\\\server\\share\\page.py"), id="path_object"),
    ],
)
@patch("streamlit.env_util.IS_WINDOWS", True)
@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_rejects_unsafe_windows_paths_before_resolving(
    patched_get_script_run_ctx: MagicMock, page_arg: str | Path
) -> None:
    """``switch_page`` rejects Windows network/device paths before filesystem access."""
    ctx = _make_pages_lookup_ctx("/some/path/pages/page_1.py")
    patched_get_script_run_ctx.return_value = ctx

    with (
        patch("os.path.realpath") as realpath,
        pytest.raises(StreamlitAPIException, match="Network paths"),
    ):
        switch_page(page_arg)

    realpath.assert_not_called()
    ctx.script_requests.request_rerun.assert_not_called()


@pytest.mark.parametrize(
    "page_arg",
    [
        pytest.param("page\x00.py", id="string"),
        pytest.param(Path("page\x00.py"), id="path_object"),
    ],
)
@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_rejects_null_bytes_before_resolving(
    patched_get_script_run_ctx: MagicMock, page_arg: str | Path
) -> None:
    """``switch_page`` rejects null-byte paths before filesystem access."""
    patched_get_script_run_ctx.return_value = _make_pages_lookup_ctx(
        "/some/path/pages/page_1.py"
    )

    with (
        patch("os.path.realpath") as realpath,
        pytest.raises(StreamlitAPIException, match="null bytes"),
    ):
        switch_page(page_arg)

    realpath.assert_not_called()


@patch("streamlit.commands.execution_control.normalize_path_join")
@patch(
    "streamlit.commands.execution_control.get_main_script_directory",
    return_value="/some/path",
)
@patch("os.path.realpath", side_effect=lambda p: p)
@patch("streamlit.commands.execution_control.get_script_run_ctx")
def test_st_switch_page_string_path_unknown_page_raises(
    patched_get_script_run_ctx,
    _patched_realpath,
    _patched_get_main_script_directory,
    patched_normalize_path_join,
):
    """``switch_page`` raises ``StreamlitPageNotFoundError`` if the resolved path is unknown."""
    patched_normalize_path_join.return_value = "/some/path/missing.py"
    ctx = _make_pages_lookup_ctx("/some/path/pages/page_1.py")
    patched_get_script_run_ctx.return_value = ctx

    with pytest.raises(StreamlitPageNotFoundError, match=r"Could not find page"):
        switch_page("missing.py")

    ctx.script_requests.request_rerun.assert_not_called()


@patch("pathlib.Path.is_file", MagicMock(return_value=True))
class SwitchPagePageValidationTest(DeltaGeneratorTestCase):
    """Test that ``st.switch_page`` validates a passed ``Page`` against
    pages registered with ``st.navigation`` and raises when the source does not
    match the registered page sharing the same URL pathname.

    Regression coverage for https://github.com/streamlit/streamlit/issues/10572.
    """

    def test_page_with_mismatched_file_path_raises(self) -> None:
        """Switching to a ``Page`` whose file path does not match the
        page registered under the same ``url_path`` raises."""
        import streamlit as st

        st.navigation([st.Page("page1.py", url_path="foo")])

        bad_page = st.Page("other.py", url_path="foo")
        with pytest.raises(StreamlitAPIException, match=r"different page is "):
            st.switch_page(bad_page)

    def test_page_with_inferred_url_path_mismatch_raises(self) -> None:
        """Switching to ``st.Page("foo.py")`` (url_path inferred as ``foo``)
        raises when a different file is registered under ``url_path="foo"``."""
        import streamlit as st

        st.navigation([st.Page("page1.py", url_path="foo")])

        with pytest.raises(StreamlitAPIException, match=r"different page is "):
            st.switch_page(st.Page("foo.py"))

    def test_page_callable_with_file_registered_raises(self) -> None:
        """Switching to a callable-based ``Page`` raises when the
        registered page sharing its ``url_path`` is file-based."""
        import streamlit as st

        st.navigation([st.Page("page1.py", url_path="foo")])

        def some_callable() -> None:
            pass

        with pytest.raises(StreamlitAPIException, match=r"is a callable"):
            st.switch_page(st.Page(some_callable, url_path="foo"))

    def test_page_matching_source_does_not_raise(self) -> None:
        """A ``Page`` whose source matches the registered page is
        accepted by validation (no ``StreamlitAPIException`` raised)."""
        import streamlit as st

        st.navigation([st.Page("page1.py", url_path="foo")])

        matching = st.Page("page1.py", url_path="foo")
        # Validation passes — the rerun side effect is harmless for this test.
        st.switch_page(matching)

    def test_page_unregistered_url_path_does_not_raise(self) -> None:
        """If no page with the given ``url_path`` is registered (no hash
        collision), validation is skipped — preserving previous behavior for
        apps that don't use ``st.navigation``."""
        import streamlit as st

        st.navigation([st.Page("page1.py", url_path="foo")])

        # url_path "bar" is not registered; hash lookup misses, so the
        # validator silently passes and the rerun side effect proceeds.
        st.switch_page(st.Page("other.py", url_path="bar"))


@pytest.mark.parametrize("command", [rerun, stop], ids=["rerun", "stop"])
def test_execution_control_raises_in_background_work(
    command: Callable[[], object],
) -> None:
    """``st.rerun`` and ``st.stop`` raise in a prefetch instead of doing nothing."""
    identity = SessionIdentity(
        session_id="requesting-session", user_info={}, context_info=None, url=None
    )

    def run() -> None:
        with background_identity(identity):
            command()

    with ThreadPoolExecutor(max_workers=1) as executor:
        with pytest.raises(StreamlitAPIException) as exc_info:
            executor.submit(run).result()
        # Without an identity, st.stop keeps its existing no-op behavior.
        assert executor.submit(stop).result() is None

    assert exc_info.value.error_id == "unavailable-in-background-work"
