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

"""Client values the server refuses, sent as a forged browser message.

``AppTest._run(widget_state=...)`` sends exactly the given states through the
real script runner, the way a browser message reaches the session.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pandas as pd
import pytest

from streamlit.components.v1 import component_arrow
from streamlit.dataframe_util import is_pyarrow_version_less_than
from streamlit.proto.Components_pb2 import ArrowTable as ArrowTableProto
from streamlit.proto.WidgetStates_pb2 import WidgetState, WidgetStates
from streamlit.runtime.state import widget_checks
from streamlit.testing.v1 import AppTest

if TYPE_CHECKING:
    from collections.abc import Iterator


def forged(element_id: str, **field: Any) -> WidgetStates:
    """A browser message with one state, such as ``forged(id, string_value="x")``.

    An array field takes its items in a ``data`` dict:
    ``forged(id, double_array_value={"data": [1.0]})``.
    """
    return forged_many(WidgetState(id=element_id, **field))


def forged_many(*states: WidgetState) -> WidgetStates:
    """A browser message with the given states, in order."""
    return WidgetStates(widgets=list(states))


@pytest.fixture
def refusal_logs() -> Iterator[list[str]]:
    """Collect the refusal messages widget_checks logs at warning level."""
    collected: list[str] = []

    class _Collector(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            if record.levelno >= logging.WARNING:
                collected.append(record.getMessage())

    logger = logging.getLogger(widget_checks.__name__)
    handler = _Collector()
    logger.addHandler(handler)
    try:
        yield collected
    finally:
        logger.removeHandler(handler)


def _button_app() -> None:
    import streamlit as st

    def on_click() -> None:
        st.session_state.calls = st.session_state.get("calls", 0) + 1

    clicked = st.button("Go", key="go", on_click=on_click)
    st.write(f"clicked={clicked}")


def test_a_forged_field_does_not_fire_a_button(refusal_logs: list[str]) -> None:
    """A button sent text instead of a click returns False and runs no on_click."""
    at = AppTest.from_function(_button_app).run()

    at._run(widget_state=forged(at.button[0].id, string_value="x"))

    assert at.markdown[0].value == "clicked=False"
    assert "calls" not in at.session_state
    assert len(refusal_logs) == 1
    assert "(wrong_type, received=string_value, expected=" in refusal_logs[0]


def _slider_app() -> None:
    import streamlit as st

    def on_change() -> None:
        st.session_state.changes = st.session_state.get("changes", 0) + 1

    st.slider("Level", 0, 100, 10, key="level", on_change=on_change)


def test_a_refused_value_keeps_the_previous_value_and_resyncs() -> None:
    """A refused slider value keeps the previous value, re-syncs, and never sticks."""
    at = AppTest.from_function(_slider_app).run()
    at.slider[0].set_value(30).run()
    assert at.session_state.changes == 1

    at._run(widget_state=forged(at.slider[0].id, string_value="x"))

    assert at.slider[0].value == 30
    assert at.slider[0].proto.set_value is True
    assert at.session_state.changes == 1
    # The next run does not raise on the refused value.
    at.run()
    assert not at.exception
    assert at.slider[0].value == 30
    assert at.slider[0].proto.set_value is False


def test_a_refused_value_resyncs_a_widget_at_its_default() -> None:
    """The browser is told the server's value even when it is the default."""
    at = AppTest.from_function(_slider_app).run()

    at._run(widget_state=forged(at.slider[0].id, string_value="x"))

    assert at.slider[0].value == 10
    assert at.slider[0].proto.set_value is True
    assert "changes" not in at.session_state


def _number_app() -> None:
    import streamlit as st

    st.number_input("Amount", 0, 100, 50, key="amount")


def test_an_int_value_for_a_number_input_is_refused(refusal_logs: list[str]) -> None:
    """An integer input reads only double_value, which its frontend sends."""
    at = AppTest.from_function(_number_app).run()

    at._run(widget_state=forged(at.number_input(key="amount").id, int_value=7))

    assert not at.exception
    assert at.number_input(key="amount").value == 50
    assert len(refusal_logs) == 1
    assert (
        "(wrong_type, received=int_value, expected=['double_value'])" in refusal_logs[0]
    )


def _chat_app() -> None:
    import streamlit as st

    prompt = st.chat_input("Say", accept_file=True, file_type=["txt"], key="chat")
    if prompt:
        st.write(f"got {prompt.text}")


def test_a_disallowed_upload_is_dropped_without_raising() -> None:
    """A chat file with a disallowed name is refused instead of raising in the app."""
    at = AppTest.from_function(_chat_app).run()
    chat = at.chat_input[0]
    # Bypass AppTest's own file name check, as a forged message would.
    chat._value = "hi"
    chat._files = [("file-id", "payload.exe", b"x", "application/octet-stream")]

    at.run()

    assert not at.exception
    assert not at.markdown


def _table_component_app() -> None:
    import streamlit as st
    from streamlit.components import v1 as components

    def on_change() -> None:
        st.session_state.changes = st.session_state.get("changes", 0) + 1

    table = components.declare_component("table", url="http://localhost:3001")
    value = table(key="table", default="none", on_change=on_change)
    st.write(f"value={type(value).__name__}")


def _arrow_table(data: bytes | None = None) -> ArrowTableProto:
    """An Arrow table proto of a small dataframe, or one whose data is ``data``."""
    proto = ArrowTableProto()
    component_arrow.marshall(proto, pd.DataFrame({"a": [1, 2]}))
    if data is not None:
        proto.data = data
    return proto


@pytest.mark.skipif(
    is_pyarrow_version_less_than("14.0.1"),
    reason="A component reads Arrow tables only with pyarrow >= 14.0.1",
)
@pytest.mark.parametrize(
    ("table", "expected"),
    [(_arrow_table(), "value=DataFrame"), (_arrow_table(b"not arrow"), "value=str")],
    ids=["readable", "unreadable"],
)
def test_a_component_reads_arrow_tables_before_callbacks(
    table: ArrowTableProto, expected: str, refusal_logs: list[str]
) -> None:
    """A Components v1 Arrow table is refused before on_change unless it reads."""
    at = AppTest.from_function(_table_component_app).run()
    component_id = at.get("component_instance")[0].proto.id

    at._run(widget_state=forged(component_id, arrow_value=table))

    assert not at.exception
    assert at.markdown[0].value == expected
    readable = expected == "value=DataFrame"
    assert at.session_state.get("changes") == (1 if readable else None)
    assert len(refusal_logs) == (0 if readable else 1)
    # The next run does not raise on the stored value.
    at.run()
    assert not at.exception


def test_an_old_pyarrow_never_reads_a_client_arrow_table(
    refusal_logs: list[str],
) -> None:
    """Below pyarrow 14.0.1 the table is left unread, and the upgrade error shows."""
    at = AppTest.from_function(_table_component_app).run()
    component_id = at.get("component_instance")[0].proto.id

    with patch(
        "streamlit.dataframe_util.is_pyarrow_version_less_than", return_value=True
    ):
        at._run(
            widget_state=forged(component_id, arrow_value=_arrow_table(b"not arrow"))
        )

    assert "pyarrow" in at.exception[0].message
    assert not refusal_logs


def _disabled_slider_app() -> None:
    import streamlit as st

    st.slider("Level", 0, 100, 10, key="level", disabled=True)


def test_a_wrong_type_for_a_disabled_widget_does_not_stick_the_session() -> None:
    """A forged field for a disabled widget is refused without raising, then or later."""
    at = AppTest.from_function(_disabled_slider_app).run()

    at._run(widget_state=forged(at.slider[0].id, string_value="x"))
    at.run()

    assert not at.exception
    assert at.slider[0].value == 10
