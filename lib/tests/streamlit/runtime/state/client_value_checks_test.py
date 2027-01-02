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

import datetime as dt
import json
import logging
import math
from typing import TYPE_CHECKING, Any
from unittest.mock import patch

import pandas as pd
import pytest

from streamlit.components.v1 import component_arrow
from streamlit.components.v2.bidi_component.main import _make_trigger_id
from streamlit.dataframe_util import is_pyarrow_version_less_than
from streamlit.proto.Components_pb2 import ArrowTable as ArrowTableProto
from streamlit.proto.WidgetStates_pb2 import WidgetState, WidgetStates
from streamlit.runtime.state import widget_checks
from streamlit.runtime.state.query_params import QueryParams
from streamlit.testing.v1 import AppTest
from tests.testutil import patch_config_options

if TYPE_CHECKING:
    from collections.abc import Iterator
    from pathlib import Path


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


def _restored_app() -> None:
    import streamlit as st

    def on_change() -> None:
        st.session_state.callbacks = st.session_state.get("callbacks", 0) + 1

    st.text_input("Name", key="name", on_change=on_change)
    st.selectbox("Pick", ["a", "b", "c"], key="pick", on_change=on_change)
    st.checkbox("Agree", key="agree", on_change=on_change)
    st.slider("Level", 0, 10, 5, key="level", on_change=on_change)
    st.write(f"clicked={st.button('Go', key='go', on_click=on_change)}")


def test_a_new_session_keeps_the_browser_values_it_is_sent() -> None:
    """A browser's map resent to a new session restores values without callbacks.

    A violating entry falls back to the default and re-syncs, and a click in
    the map counts, without its callback.
    """
    first = AppTest.from_function(_restored_app).run()
    first.text_input[0].input("Ann")
    first.selectbox[0].select("b")
    first.checkbox[0].check()
    first.run()
    restored = {state.id: state for state in first._tree.get_widget_states().widgets}
    level_id = first.slider[0].id
    restored[level_id] = WidgetState(id=level_id, string_value="forged")
    button_id = first.button[0].id
    restored[button_id] = WidgetState(id=button_id, trigger_value=True)

    fresh = AppTest.from_function(_restored_app)
    fresh._run(widget_state=forged_many(*restored.values()))

    assert fresh.text_input[0].value == "Ann"
    assert fresh.selectbox[0].value == "b"
    assert fresh.checkbox[0].value is True
    assert fresh.slider[0].value == 5
    assert fresh.slider[0].proto.set_value is True
    assert fresh.text_input[0].proto.set_value is False
    assert fresh.markdown[0].value == "clicked=True"
    assert "callbacks" not in fresh.session_state


def _preset_locked_app() -> None:
    import streamlit as st

    st.session_state.setdefault("region", "US")
    st.radio("Region", ["All", "EU", "US"], key="region", disabled=True)


def test_a_new_session_accepts_a_disabled_value_the_app_set(
    refusal_logs: list[str],
) -> None:
    """A disabled widget's value that code set is echoed back without a refusal."""
    first = AppTest.from_function(_preset_locked_app).run()
    restored = first._tree.get_widget_states()

    fresh = AppTest.from_function(_preset_locked_app)
    with patch_config_options({"global.e2eTest": True}):
        fresh._run(widget_state=restored)

    assert fresh.radio[0].value == "US"
    assert not refusal_logs


def _first_trigger_app() -> None:
    import streamlit as st

    def record(name: str) -> None:
        st.session_state.callbacks = [*st.session_state.get("callbacks", []), name]

    with st.form("form"):
        name = st.text_input("Name", key="name")
        submitted = st.form_submit_button("Submit", on_click=record, args=("submit",))
    choice = st.menu_button(
        "Actions", ["Edit", "Delete"], key="actions", on_click=record, args=("menu",)
    )
    message = st.chat_input(
        "Say", key="chat", max_chars=5, on_submit=record, args=("chat",)
    )
    locked = st.button("Locked", key="locked", disabled=True)
    st.write(
        f"submitted={submitted} name={name} choice={choice} message={message} "
        f"locked={locked}"
    )


def _trigger_ids() -> dict[str, str]:
    """The element IDs of ``_first_trigger_app``'s widgets."""
    at = AppTest.from_function(_first_trigger_app).run()
    return {
        "name": at.text_input[0].id,
        "submit": at.button(key="FormSubmitter:form-Submit").id,
        "actions": at.menu_button[0].id,
        "chat": at.chat_input[0].id,
        "locked": at.button(key="locked").id,
    }


def _chat(element_id: str, text: str) -> WidgetState:
    state = WidgetState(id=element_id)
    state.chat_input_value.data = text
    return state


def _menu(element_id: str, label: str) -> WidgetState:
    state = WidgetState(id=element_id)
    state.string_trigger_value.data = label
    return state


@pytest.mark.parametrize(
    ("trigger", "expected"),
    [
        (
            "submit",
            "submitted=True name=Ann choice=None message=None locked=False",
        ),
        ("menu", "submitted=False name= choice=Delete message=None locked=False"),
        ("chat", "submitted=False name= choice=None message=hi locked=False"),
        # Each trigger is checked at registration, against this run's widget.
        ("locked", "submitted=False name= choice=None message=None locked=False"),
        (
            "unknown_label",
            "submitted=False name= choice=None message=None locked=False",
        ),
        ("too_long", "submitted=False name= choice=None message=None locked=False"),
    ],
)
def test_first_trigger_in_new_session_follows_registered_constraints(
    trigger: str, expected: str
) -> None:
    """After a reconnect to a new session, the first trigger is not lost.

    The browser does not rerun when it reconnects, so the first interaction
    reaches a session that registered nothing. The widget returns the trigger
    once it registers; its callback does not run.
    """
    ids = _trigger_ids()
    states = {
        "submit": [
            WidgetState(id=ids["name"], string_value="Ann"),
            WidgetState(id=ids["submit"], trigger_value=True),
        ],
        "menu": [_menu(ids["actions"], "Delete")],
        "chat": [_chat(ids["chat"], "hi")],
        "locked": [WidgetState(id=ids["locked"], trigger_value=True)],
        "unknown_label": [_menu(ids["actions"], "Drop table")],
        "too_long": [_chat(ids["chat"], "far too long")],
    }[trigger]

    fresh = AppTest.from_function(_first_trigger_app)
    fresh._run(widget_state=forged_many(*states))

    assert fresh.markdown[0].value == expected
    assert "callbacks" not in fresh.session_state


def _self_disabling_app() -> None:
    import streamlit as st

    def lock() -> None:
        st.session_state.locked = True

    locked = st.session_state.get("locked", False)
    clicked = st.button("Submit", key="submit", on_click=lock, disabled=locked)
    agreed = st.checkbox("Agree", key="agree", on_change=lock, disabled=locked)
    st.write(f"clicked={clicked} agreed={agreed}")


def test_a_self_disabling_button_returns_true() -> None:
    """A click was legal when it was made, so it counts in the run it causes."""
    at = AppTest.from_function(_self_disabling_app).run()

    at.button[0].click().run()

    assert at.markdown[0].value == "clicked=True agreed=False"
    assert at.button[0].disabled is True


def test_a_widget_disabled_in_its_own_callback_keeps_the_value() -> None:
    """A value sent while the widget was enabled is kept when its callback disables it."""
    at = AppTest.from_function(_self_disabling_app).run()

    at.checkbox[0].check().run()

    assert at.markdown[0].value == "clicked=False agreed=True"
    assert at.checkbox[0].disabled is True


def _unlockable_app() -> None:
    import streamlit as st

    def unlock() -> None:
        st.session_state.unlocked = True

    def on_change() -> None:
        st.session_state.changes = st.session_state.get("changes", 0) + 1

    st.button("Unlock", key="unlock", on_click=unlock)
    st.checkbox(
        "Agree",
        key="agree",
        on_change=on_change,
        disabled=not st.session_state.get("unlocked", False),
    )


def test_a_widget_disabled_when_shown_is_refused_after_it_is_enabled() -> None:
    """The check uses the latest registration, even if this run enables the widget."""
    at = AppTest.from_function(_unlockable_app).run()

    at._run(
        widget_state=forged_many(
            WidgetState(id=at.button[0].id, trigger_value=True),
            WidgetState(id=at.checkbox[0].id, bool_value=True),
        )
    )

    assert at.checkbox[0].disabled is False
    assert at.checkbox[0].value is False
    assert at.checkbox[0].proto.set_value is True
    assert "changes" not in at.session_state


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


def _labels(*labels: str) -> dict[str, list[str]]:
    """A ``string_array_value`` for ``forged``."""
    return {"data": list(labels)}


# The key of each widget in the option apps, which its callback records.
_OPTION_KEYS = {"selectbox": "pick", "radio": "size", "multiselect": "tags"}


def _option_app() -> None:
    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    st.selectbox(
        "Pick", ["a", "b", "c"], key="pick", on_change=on_change, args=["pick"]
    )
    st.radio("Size", ["S", "M", "L"], key="size", on_change=on_change, args=["size"])
    st.multiselect(
        "Tags",
        ["x", "y", "z"],
        max_selections=2,
        key="tags",
        on_change=on_change,
        args=["tags"],
    )


@pytest.mark.parametrize(
    ("widget", "field"),
    [
        ("selectbox", {"string_value": "zzz"}),
        ("radio", {"string_value": "XL"}),
        ("multiselect", {"string_array_value": _labels("x", "q")}),
        # Over `max_selections`, which is refused rather than raised.
        ("multiselect", {"string_array_value": _labels("x", "y", "z")}),
        ("multiselect", {"string_array_value": _labels("y", "y")}),
    ],
)
def test_a_value_outside_the_options_is_refused(
    widget: str, field: dict[str, Any]
) -> None:
    """A forged choice runs no callback, keeps the previous value, and re-syncs."""
    at = AppTest.from_function(_option_app).run()
    at.selectbox[0].select("b")
    at.radio[0].set_value("M")
    at.multiselect[0].select("y")
    at.run()
    assert at.session_state.calls == ["pick", "size", "tags"]

    at._run(widget_state=forged(at.get(widget)[0].id, **field))

    assert not at.exception
    assert at.session_state.calls == ["pick", "size", "tags"]
    assert at.selectbox[0].value == "b"
    assert at.radio[0].value == "M"
    assert at.multiselect[0].value == ["y"]
    assert at.get(widget)[0].proto.set_value is True


@pytest.mark.parametrize(
    ("widget", "field", "expected"),
    [
        ("selectbox", {"string_value": "c"}, "c"),
        ("radio", {"string_value": "L"}, "L"),
        ("multiselect", {"string_array_value": _labels("z", "x")}, ["z", "x"]),
    ],
)
def test_one_of_the_options_is_accepted(
    widget: str, field: dict[str, Any], expected: Any
) -> None:
    """A legal choice runs its callback once, and then passes as unchanged."""
    at = AppTest.from_function(_option_app).run()

    at._run(widget_state=forged(at.get(widget)[0].id, **field))

    assert at.get(widget)[0].value == expected
    assert at.session_state.calls == [_OPTION_KEYS[widget]]
    at.run()
    assert at.session_state.calls == [_OPTION_KEYS[widget]]


def _shared_label_app() -> None:
    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    def parity(number: int) -> str:
        return "odd" if number % 2 else "even"

    for widget, key in [
        ("selectbox", "pick"),
        ("radio", "size"),
        ("multiselect", "tags"),
    ]:
        getattr(st, widget)(
            widget,
            [1, 2, 3],
            format_func=parity,
            key=key,
            on_change=on_change,
            args=[key],
        )


@pytest.mark.parametrize(
    ("widget", "field", "expected"),
    [
        # Selectbox and radio resolve a shared label to its last option.
        ("selectbox", {"string_value": "odd"}, 3),
        ("radio", {"string_value": "odd"}, 3),
        # A multiselect resolves it to the first, also for "Select all", which
        # lists the shared label once per option.
        ("multiselect", {"string_array_value": _labels("odd")}, [1]),
        (
            "multiselect",
            {"string_array_value": _labels("odd", "even", "odd")},
            [1, 2, 1],
        ),
    ],
)
def test_a_shared_label_is_accepted(
    widget: str, field: dict[str, Any], expected: Any
) -> None:
    """A browser sends a shared format_func label as shown, so it is kept."""
    at = AppTest.from_function(_shared_label_app).run()

    at._run(widget_state=forged(at.get(widget)[0].id, **field))

    assert at.get(widget)[0].value == expected
    assert at.session_state.calls == [_OPTION_KEYS[widget]]
    assert at.get(widget)[0].proto.set_value is False


def test_a_shared_label_repeated_past_its_options_is_refused() -> None:
    """A label is listed at most as often as options show it."""
    at = AppTest.from_function(_shared_label_app).run()

    at._run(
        widget_state=forged(
            at.multiselect[0].id, string_array_value=_labels("odd", "odd", "odd")
        )
    )

    assert at.multiselect[0].value == []
    assert "calls" not in at.session_state


def _repeated_default_app() -> None:
    import streamlit as st

    def on_change() -> None:
        st.session_state.calls = st.session_state.get("calls", 0) + 1

    st.multiselect(
        "Tags",
        ["a", "b", "c"],
        default=["a", "a"],
        select_all=True,
        key="tags",
        on_change=on_change,
    )


@pytest.mark.parametrize(
    ("labels", "accepted"),
    [
        # "Select all" adds the options not yet selected and keeps the rest.
        (("a", "a", "b", "c"), True),
        # Adding one option keeps the repeat too.
        (("a", "a", "c"), True),
        (("a", "b"), True),
        # A browser never repeats a label more often than the held value does.
        (("a", "a", "a", "b"), False),
        (("a", "a", "b", "b"), False),
    ],
)
def test_multiselect_limits_repeats_to_held_count(
    labels: tuple[str, ...], accepted: bool, refusal_logs: list[str]
) -> None:
    """An author's default may repeat an option, and the browser keeps the repeat."""
    at = AppTest.from_function(_repeated_default_app).run()

    with patch_config_options({"global.e2eTest": True}):
        at._run(
            widget_state=forged(
                at.multiselect[0].id, string_array_value=_labels(*labels)
            )
        )

    if accepted:
        assert at.multiselect[0].value == list(labels)
        assert at.session_state.calls == 1
        assert refusal_logs == []
    else:
        assert at.multiselect[0].value == ["a", "a"]
        assert "calls" not in at.session_state
        assert len(refusal_logs) == 1
        assert "(duplicate_items" in refusal_logs[0]


def _repeated_default_form_app() -> None:
    import streamlit as st

    with st.form("tags_form", clear_on_submit=True):
        st.multiselect("Tags", ["a", "b", "c"], default=["a", "a"], key="tags")
        st.pills(
            "Pills",
            ["a", "b", "c"],
            selection_mode="multi",
            default=["a", "a"],
            key="pills",
        )
        st.form_submit_button("Save", key="save")


def _submit_tags(at: AppTest, labels: tuple[str, ...]) -> None:
    at._run(
        widget_state=forged_many(
            WidgetState(id=_widget_id(at, "tags"), string_array_value=_labels(*labels)),
            WidgetState(
                id=_widget_id(at, "pills"), string_array_value=_labels(*labels)
            ),
            WidgetState(id=_widget_id(at, "save"), trigger_value=True),
        )
    )


def test_a_form_that_clears_on_submit_restores_a_repeated_default(
    refusal_logs: list[str],
) -> None:
    """A default that repeats an option passes when a cleared form sends it back.

    After a submit of ``["b"]``, neither the held value nor the options repeat
    ``"a"``, yet the form sends the default ``["a", "a"]`` with the next submit.
    A repeat past the default's is still refused.
    """
    at = AppTest.from_function(_repeated_default_form_app).run()

    with patch_config_options({"global.e2eTest": True}):
        _submit_tags(at, ("b",))
        assert at.multiselect(key="tags").value == ["b"]
        assert at.pills(key="pills").value == ["b"]
        _submit_tags(at, ("a", "a"))
        assert at.multiselect(key="tags").value == ["a", "a"]
        assert at.pills(key="pills").value == ["a", "a"]
        assert refusal_logs == []

        _submit_tags(at, ("a", "a", "a"))

    assert at.multiselect(key="tags").value == ["a", "a"]
    assert at.pills(key="pills").value == ["a", "a"]
    assert len(refusal_logs) == 2
    assert all("(duplicate_items" in log for log in refusal_logs)


def _shared_label_range_app() -> None:
    import streamlit as st

    st.select_slider(
        "Months",
        ["jan1", "feb1", "mar1", "jan2"],
        value=("jan1", "mar1"),
        format_func=lambda option: option[:3],
        key="months",
    )


def test_a_shared_label_at_a_range_end_is_accepted(refusal_logs: list[str]) -> None:
    """A select_slider range whose start shares its label with a later option.

    The browser sends the labels of the options it holds, jan1 to mar1, and
    "jan" also names jan2. The lower end takes the first option with its label,
    so the range reads as the browser holds it.
    """
    at = AppTest.from_function(_shared_label_range_app).run()

    with patch_config_options({"global.e2eTest": True}):
        at._run(
            widget_state=forged(
                at.select_slider[0].id, string_array_value=_labels("jan", "mar")
            )
        )

    assert refusal_logs == []
    assert at.select_slider[0].value == ("jan1", "mar1")
    # The labels read back as sent, so the browser is not resynced.
    assert at.select_slider[0].proto.set_value is False


def _swapped_unique_range_labels_app() -> None:
    import streamlit as st

    swapped = st.toggle("Swap", key="swap")
    labels = (
        {"a": "C", "b": "B", "c": "A", "d": "D"}
        if swapped
        else {"a": "A", "b": "B", "c": "C", "d": "D"}
    )
    st.select_slider(
        "Range",
        ["a", "b", "c", "d"],
        value=("a", "c"),
        format_func=labels.__getitem__,
        key="rng",
    )


def test_swapped_unique_range_labels_resync_on_format_func_change(
    refusal_logs: list[str],
) -> None:
    """Swapping two unique endpoint labels via format_func still resyncs the browser."""
    at = AppTest.from_function(_swapped_unique_range_labels_app).run()

    with patch_config_options({"global.e2eTest": True}):
        at._run(
            widget_state=forged_many(
                WidgetState(id=_widget_id(at, "swap"), bool_value=True),
                WidgetState(
                    id=_widget_id(at, "rng"), string_array_value=_labels("A", "C")
                ),
            )
        )

    assert refusal_logs == []
    assert at.select_slider[0].value == ("a", "c")
    assert at.select_slider[0].proto.set_value is True
    assert list(at.select_slider[0].proto.raw_value) == ["C", "A"]


def _switched_app() -> None:
    import datetime as dt

    import streamlit as st

    def on_change() -> None:
        st.session_state.calls = st.session_state.get("calls", 0) + 1

    switched = st.toggle("Switch", key="switched")
    start, end = dt.date(2024, 1, 5), dt.date(2024, 1, 9)
    options = ["a", "b", "c", "d"]
    kwargs: dict[str, Any] = {"on_change": on_change, "bind": "query-params"}
    st.slider("Shape", 0, 100, 50 if switched else (20, 80), key="shape", **kwargs)
    st.slider("Type", value=5 if switched else start, key="type", **kwargs)
    st.number_input("Whole", value=1 if switched else 2.5, key="whole", **kwargs)
    st.select_slider(
        "Order",
        options[::-1] if switched else options,
        ("a", "b"),
        key="order",
        **kwargs,
    )
    st.date_input("Mode", start if switched else (start, end), key="mode", **kwargs)
    min_value = None if switched else dt.date(2000, 1, 1)
    st.date_input("Bound", start, min_value=min_value, key="bound", **kwargs)
    moment, early = dt.datetime(2024, 1, 5, 12), dt.datetime(2000, 1, 1)
    min_moment = None if switched else early
    st.datetime_input("At", moment, min_value=min_moment, key="at", **kwargs)


def test_a_held_value_the_new_parameters_refuse_resets(
    refusal_logs: list[str],
) -> None:
    """A keyed widget resets a held value its new parameters refuse, and stays usable.

    A bound widget also drops its query parameter, which now names a stale value.
    """
    at = AppTest.from_function(_switched_app)
    at.query_params = links = {
        "shape": ["30", "70"],
        "type": "2024-01-06",
        "whole": "3.5",
        "order": ["b", "c"],
        "mode": ["2024-01-06", "2024-01-08"],
        "bound": "2005-01-01",
        "at": "2005-01-01T12:00",
    }
    # Each widget takes its parameter as written.
    assert at.run().query_params == links

    with patch_config_options({"global.e2eTest": True}):
        at.toggle(key="switched").set_value(True).run()
        assert at.query_params == {}
        widgets = [*at.slider, *at.number_input, *at.select_slider]
        widgets += [*at.date_input, *at.datetime_input]
        assert all(widget.proto.set_value for widget in widgets)
        # An unrelated rerun, then valid changes to the switched shape and order.
        at.run()
        at.slider(key="shape").set_value(60)
        at.select_slider(key="order").set_range("c", "a").run()

    assert not at.exception
    assert refusal_logs == []
    assert {key: at.session_state[key] for key in _SWITCHED_VALUES} == _SWITCHED_VALUES
    # The resets ran no callback, unlike the two changes.
    assert at.session_state.calls == 2


_SWITCHED_VALUES: dict[str, Any] = {
    "shape": 60,
    "type": 5,
    "whole": 1,
    "order": ("c", "a"),
    "mode": dt.date(2024, 1, 5),
    "bound": dt.date(2024, 1, 5),
    "at": dt.datetime(2024, 1, 5, 12),
}


def _reversed_default_app() -> None:
    import datetime as dt

    import streamlit as st

    st.date_input("Range", (dt.date(2024, 1, 9), dt.date(2024, 1, 5)), key="rng")


def test_a_refused_default_is_not_resent() -> None:
    """A held default the validator refuses is not reset, so a form keeps its edits."""
    at = AppTest.from_function(_reversed_default_app).run().run()
    assert at.date_input[0].proto.set_value is False


def _assigned_app() -> None:
    import datetime as dt

    import streamlit as st

    if st.button("Assign", key="assign"):
        st.session_state.n = (20, 80)
        st.session_state.count = 2.5
        st.session_state.day = dt.date(1970, 2, 3)
        st.session_state.moment = dt.datetime(1970, 2, 3, 4, 5)
    st.slider("N", 0, 100, value=50, key="n")
    st.slider("Count", 0, 10, value=1, key="count")
    st.date_input("Day", value=None, key="day")
    st.datetime_input("Moment", value=None, key="moment")


def test_a_value_app_code_assigns_is_returned_in_its_run() -> None:
    """A range or fraction assigned to a slider is returned, then resets on the next run.

    A date outside a date input's implicit bounds is kept, because no bound changed.
    """
    at = AppTest.from_function(_assigned_app).run()

    at.button(key="assign").click().run()
    assert (at.session_state.n, at.session_state.count) == ((20, 80), 2.5)

    # The browser sends all back, and the integer slider refuses the fraction.
    at.run()
    assert (at.session_state.n, at.session_state.count) == (50, 1)
    assert at.slider(key="count").proto.set_value is True
    assert at.session_state.day == dt.date(1970, 2, 3)
    assert at.session_state.moment == dt.datetime(1970, 2, 3, 4, 5)


def _required_day_app() -> None:
    import datetime as dt

    import streamlit as st

    if st.button("Clear", key="clear"):
        st.session_state.day = None
    required = st.toggle("Required", key="required")
    st.date_input("Day", dt.date(2024, 1, 5), key="day", required=required)


def test_a_required_widget_keeps_an_empty_held_value() -> None:
    """An empty value stays when `required` turns on, or when app code assigns it.

    `required` refuses a client's change to empty, not a value the widget holds.
    """
    at = AppTest.from_function(_required_day_app).run()

    at.date_input(key="day").set_value(None)
    at.toggle(key="required").set_value(True).run()
    assert at.session_state.day is None
    assert at.date_input(key="day").proto.set_value is False

    at.date_input(key="day").set_value(dt.date(2024, 1, 6)).run()
    at.button(key="clear").click().run()
    at.run()
    assert at.session_state.day is None


def test_a_new_session_keeps_a_shared_label() -> None:
    """A browser map with shared labels, resent to a new session, keeps them."""
    first = AppTest.from_function(_shared_label_app).run()
    first.selectbox[0].set_value(1)
    first.multiselect[0].set_value([1, 3])
    first.run()
    restored = first._tree.get_widget_states()

    fresh = AppTest.from_function(_shared_label_app)
    fresh._run(widget_state=restored)

    # Each label resolves as it does for a browser.
    assert fresh.selectbox[0].value == 3
    assert fresh.multiselect[0].value == [1, 1]
    assert "calls" not in fresh.session_state


def _new_option_app() -> None:
    import streamlit as st

    def on_change() -> None:
        st.session_state.changes = st.session_state.get("changes", 0) + 1

    st.selectbox(
        "City",
        ["Paris", "Berlin"],
        accept_new_options=True,
        key="city",
        on_change=on_change,
    )
    st.multiselect(
        "Tags", ["a", "b"], accept_new_options=True, key="tags", on_change=on_change
    )


@pytest.mark.parametrize(
    ("widget", "field", "expected"),
    [
        # The browser sends typed text as it is, untrimmed.
        ("selectbox", {"string_value": " Rome "}, " Rome "),
        ("multiselect", {"string_array_value": _labels("a", "new")}, ["a", "new"]),
    ],
)
def test_accept_new_options_takes_new_text(
    widget: str, field: dict[str, Any], expected: Any
) -> None:
    """With accept_new_options, any non-empty text is legal."""
    at = AppTest.from_function(_new_option_app).run()

    at._run(widget_state=forged(at.get(widget)[0].id, **field))

    assert at.get(widget)[0].value == expected
    assert at.session_state.changes == 1


@pytest.mark.parametrize(
    ("widget", "field"),
    [
        ("selectbox", {"string_value": ""}),
        ("multiselect", {"string_array_value": _labels("new", "new")}),
    ],
)
def test_accept_new_options_refuses_empty_or_repeated_text(
    widget: str, field: dict[str, Any]
) -> None:
    """Empty text is no option, and a new option can be listed once."""
    at = AppTest.from_function(_new_option_app).run()

    at._run(widget_state=forged(at.get(widget)[0].id, **field))

    assert at.selectbox[0].value == "Paris"
    assert at.multiselect[0].value == []
    assert "changes" not in at.session_state


def _narrowing_app() -> None:
    import streamlit as st

    def narrow() -> None:
        st.session_state.narrow = True

    options = ["a", "b"] if st.session_state.get("narrow") else ["a", "b", "c"]
    st.selectbox("Pick", options, key="pick", on_change=narrow)


def test_a_choice_is_checked_against_the_options_the_user_saw() -> None:
    """Options the click itself removes are reconciled after the callback runs."""
    at = AppTest.from_function(_narrowing_app).run()

    at._run(widget_state=forged(at.selectbox[0].id, string_value="c"))

    assert at.session_state.narrow is True
    assert at.selectbox[0].options == ["a", "b"]
    assert at.selectbox[0].value == "a"
    assert at.selectbox[0].proto.set_value is True


def _widget_id(at: AppTest, key: str) -> str:
    """The element ID of the widget with ``key``, also for a container."""
    widget_id = at.session_state._state._state.get_widget_id_from_key(key)
    assert widget_id is not None
    return widget_id


def _choice_app() -> None:
    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    st.select_slider(
        "Level",
        ["a", "b", "c", "d"],
        value=("b", "c"),
        key="level",
        on_change=on_change,
        args=["level"],
    )
    st.pills("Pill", ["a", "b"], key="pill", on_change=on_change, args=["pill"])
    st.segmented_control(
        "Segments",
        ["a", "b", "c"],
        selection_mode="multi",
        key="segments",
        on_change=on_change,
        args=["segments"],
    )
    st.feedback("thumbs", key="thumbs", on_change=on_change, args=["thumbs"])
    st.tabs(["A", "B"], key="tab", on_change=on_change, args=["tab"])
    st.menu_button("Menu", ["x", "y"], key="menu", on_click=on_change, args=["menu"])


# A legal value other than the default for each value widget in _choice_app.
_LEGAL_CHOICES: dict[str, dict[str, Any]] = {
    "level": {"string_array_value": _labels("a", "d")},
    "pill": {"string_array_value": _labels("b")},
    "segments": {"string_array_value": _labels("c")},
    "thumbs": {"string_value": "0"},
    "tab": {"string_value": "B"},
}


def _send_legal_values(at: AppTest, legal: dict[str, dict[str, Any]]) -> None:
    """Change each widget in ``legal`` away from its default, as a browser does."""
    at._run(
        widget_state=forged_many(
            *(
                WidgetState(id=_widget_id(at, key), **field)
                for key, field in legal.items()
            )
        )
    )
    assert at.session_state.calls == list(legal)


def _chosen_values(at: AppTest) -> dict[str, Any]:
    return {key: at.session_state[key] for key in _LEGAL_CHOICES}


@pytest.mark.parametrize(
    ("key", "field", "resyncs"),
    [
        ("level", {"string_array_value": _labels("b", "zzz")}, True),
        # A range is two labels, lower end first.
        ("level", {"string_array_value": _labels("d", "b")}, True),
        ("level", {"string_array_value": _labels("b")}, True),
        ("level", {"string_array_value": _labels("a", "b", "c")}, True),
        # The empty label a browser sends for an index past the options.
        ("level", {"string_array_value": _labels("")}, True),
        # A keyed button group reads a label it cannot resolve as the
        # selection it holds, which keeps a relabel quiet, and resends the
        # current label so the browser drops the stale one.
        ("pill", {"string_array_value": _labels("zzz")}, True),
        ("pill", {"string_array_value": _labels("a", "b")}, True),
        ("segments", {"string_array_value": _labels("a", "zzz")}, True),
        ("segments", {"string_array_value": _labels("a", "a")}, True),
        ("thumbs", {"string_value": "7"}, True),
        # Text that int() reads but the browser never sends.
        ("thumbs", {"string_value": "+1"}, True),
        # Tabs have no channel to tell the browser.
        ("tab", {"string_value": "C"}, False),
    ],
)
def test_a_choice_outside_the_options_is_refused(
    key: str, field: dict[str, Any], resyncs: bool
) -> None:
    """A forged choice runs no callback and keeps every previous value."""
    at = AppTest.from_function(_choice_app).run()
    _send_legal_values(at, _LEGAL_CHOICES)
    chosen = _chosen_values(at)

    at._run(widget_state=forged(_widget_id(at, key), **field))

    assert not at.exception
    assert at.session_state.calls == list(_LEGAL_CHOICES)
    assert _chosen_values(at) == chosen
    if key != "tab":
        assert at.get_by_key(key).proto.set_value is resyncs


def test_a_menu_click_on_an_unknown_option_is_no_click() -> None:
    """A trigger for an option the menu never showed fires nothing."""
    at = AppTest.from_function(_choice_app).run()

    at._run(
        widget_state=forged(
            _widget_id(at, "menu"), string_trigger_value={"data": "zzz"}
        )
    )

    assert "calls" not in at.session_state
    assert at.menu_button[0].value is None


@pytest.mark.parametrize(
    ("key", "url_value", "expected_value", "expected_param"),
    [
        # An unknown end of a range falls back to that end's default, and
        # the URL is corrected.
        ("level", ["a", "zzz"], ("a", "c"), ["a", "c"]),
        ("level", ["zzz", "a"], ("a", "b"), ["a", "b"]),
        # A repaired value that equals the default clears the param.
        ("level", ["zzz", "c"], ("b", "c"), None),
        # A reversed range is sorted; a wrong number of labels clears the param.
        ("level", ["d", "a"], ("a", "d"), ["a", "d"]),
        ("level", "a", ("b", "c"), None),
        ("level", ["a", "b", "c"], ("b", "c"), None),
        ("pill", "zzz", None, None),
        # Unknown items are filtered from a multi-select array.
        ("segments", ["a", "zzz"], ["a"], "a"),
        ("thumbs", "7", None, None),
        ("tab", "C", "A", None),
        ("tab", "B", "B", "B"),
    ],
)
def test_a_bound_url_value_outside_the_options_is_repaired_or_cleared(
    key: str,
    url_value: str | list[str],
    expected_value: Any,
    expected_param: str | list[str] | None,
) -> None:
    """A link is checked against the options, as a browser value is."""
    script = (
        "import streamlit as st\n"
        "st.select_slider('Level', ['a', 'b', 'c', 'd'], value=('b', 'c'), "
        "key='level', bind='query-params')\n"
        "st.pills('Pill', ['a', 'b'], key='pill', bind='query-params')\n"
        "st.segmented_control('Segments', ['a', 'b', 'c'], selection_mode='multi', "
        "key='segments', bind='query-params')\n"
        "st.feedback('thumbs', key='thumbs', bind='query-params')\n"
        "st.tabs(['A', 'B'], key='tab', on_change='rerun', bind='query-params')\n"
    )
    at = AppTest.from_string(script)
    at.query_params[key] = url_value
    at.run()

    assert not at.exception
    assert at.session_state[key] == expected_value
    assert at.query_params.get(key) == expected_param


def _language_app() -> None:
    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    labels = (
        {"A": "manzana", "B": "naranja"}
        if st.session_state.get("lang") == "es"
        else {"A": "apple", "B": "orange"}
    )
    st.pills(
        "Keyed",
        ["A", "B"],
        format_func=labels.get,
        key="keyed",
        on_change=on_change,
        args=["keyed"],
    )
    st.pills(
        "Keyed multi",
        ["A", "B"],
        format_func=labels.get,
        selection_mode="multi",
        key="keyed_multi",
        on_change=on_change,
        args=["keyed_multi"],
    )
    st.pills("Keyless", ["A", "B"], format_func=labels.get, default="B")
    st.segmented_control(
        "Keyless multi",
        ["A", "B"],
        format_func=labels.get,
        selection_mode="multi",
        default=["A"],
    )


def test_a_language_switch_keeps_pills_without_a_refusal(
    refusal_logs: list[str],
) -> None:
    """Relabeled pills keep their selection, and a stale echo is not refused.

    A browser can still send the old labels once the server holds the new
    ones. The stale-label recovery reads that echo as the held value.
    """
    at = AppTest.from_function(_language_app).run()
    english_labels = forged_many(
        WidgetState(id=at.button_group[0].id, string_array_value=_labels("orange")),
        WidgetState(
            id=at.button_group[1].id, string_array_value=_labels("apple", "orange")
        ),
    )
    at._run(widget_state=english_labels)
    assert at.session_state.calls == ["keyed", "keyed_multi"]

    with patch_config_options({"global.e2eTest": True}):
        at.session_state["lang"] = "es"
        at.run()
        # The old labels again, as a browser that has not applied the relabel.
        at._run(widget_state=english_labels)

    assert not at.exception
    assert at.session_state.calls == ["keyed", "keyed_multi"]
    assert [group.value for group in at.button_group] == ["B", ["A", "B"], "B", ["A"]]
    assert at.button_group[0].options == ["manzana", "naranja"]
    assert refusal_logs == []


def _numbers(*values: float) -> dict[str, list[float]]:
    """A ``double_array_value`` for ``forged``."""
    return {"data": list(values)}


def _assert_refused_and_resynced(
    at: AppTest, key: str, field: dict[str, Any], legal: dict[str, dict[str, Any]]
) -> None:
    """Send ``field`` for ``key``, and check that nothing changed but a re-sync."""
    held = {name: at.session_state[name] for name in legal}

    at._run(widget_state=forged(_widget_id(at, key), **field))

    assert not at.exception
    assert at.session_state.calls == list(legal)
    assert {name: at.session_state[name] for name in legal} == held
    assert at.get_by_key(key).proto.set_value is True


def _bounded_app() -> None:
    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    st.number_input("Count", 0, 10, 5, key="count", on_change=on_change, args=["count"])
    st.number_input(
        "Ratio", 0.0, 1.0, 0.5, key="ratio", on_change=on_change, args=["ratio"]
    )
    st.slider("Level", 0, 100, 10, key="level", on_change=on_change, args=["level"])
    st.slider("Span", 0, 100, (20, 80), key="span", on_change=on_change, args=["span"])
    st.pagination(5, key="page", on_change=on_change, args=["page"])


# A legal value other than the default for each widget in _bounded_app, in the
# field the browser sends it in.
_LEGAL_BOUNDED: dict[str, dict[str, Any]] = {
    "count": {"double_value": 7.0},
    "ratio": {"double_value": 0.25},
    "level": {"double_array_value": _numbers(30.0)},
    "span": {"double_array_value": _numbers(30.0, 60.0)},
    "page": {"int_value": 3},
}


@pytest.mark.parametrize(
    ("key", "field"),
    [
        ("count", {"double_value": 11.0}),
        # An integer input's value arrives as a double, but not as a fraction.
        ("count", {"double_value": 8.5}),
        ("ratio", {"double_value": math.nan}),
        ("level", {"double_array_value": _numbers(30.0, 40.0)}),
        ("span", {"double_array_value": _numbers(60.0, 30.0)}),
        ("page", {"int_value": 6}),
        # A number input takes only a double, and a page only an int, so even a
        # whole double is refused.
        ("page", {"double_value": 3.0}),
        ("level", {"int_array_value": {"data": [30]}}),
    ],
)
def test_a_value_outside_the_bounds_or_shape_is_refused(
    key: str, field: dict[str, Any]
) -> None:
    """A forged number runs no callback, keeps the previous value, and re-syncs."""
    at = AppTest.from_function(_bounded_app).run()
    _send_legal_values(at, _LEGAL_BOUNDED)

    _assert_refused_and_resynced(at, key, field, _LEGAL_BOUNDED)


@pytest.mark.parametrize(
    ("key", "field", "expected"),
    [
        # An integer input's value arrives as a double, which reads as an int.
        ("count", {"double_value": 10.0}, 10),
        ("count", {"double_value": 0.0}, 0),
        ("level", {"double_array_value": _numbers(100.0)}, 100),
        # A zero-width range has equal ends.
        ("span", {"double_array_value": _numbers(50.0, 50.0)}, (50, 50)),
        ("page", {"int_value": 5}, 5),
    ],
)
def test_a_value_within_the_bounds_is_accepted(
    key: str, field: dict[str, Any], expected: Any
) -> None:
    """Values at the bounds run the callback."""
    at = AppTest.from_function(_bounded_app).run()

    at._run(widget_state=forged(_widget_id(at, key), **field))

    assert at.session_state.calls == [key]
    assert at.session_state[key] == expected


def test_a_numeric_field_the_frontend_never_sends_is_refused(
    refusal_logs: list[str],
) -> None:
    """A slider sent its value in int_array_value refuses it as wrong_type.

    The slider's serializer writes doubles, so a value kept with the field it
    arrived in could not be serialized for the browser's next rerun.
    """
    at = AppTest.from_function(_bounded_app).run()
    level_id = _widget_id(at, "level")
    at._run(widget_state=forged(level_id, double_array_value=_numbers(30.0)))

    at._run(widget_state=forged(level_id, int_array_value={"data": [40]}))

    assert at.session_state.level == 30
    assert at.session_state.calls == ["level"]
    assert "(wrong_type" in refusal_logs[0]
    # The session's widget map serializes, with nothing kept in that field.
    states = at.session_state._state._state.get_widget_states()
    assert all(state.WhichOneof("value") != "int_array_value" for state in states)


def test_a_fraction_that_truncates_to_the_held_value_changes_nothing() -> None:
    """A conversion can map a forged value onto the held one, which is unchanged.

    The browser never sends a fraction, so there is nothing to re-sync.
    """
    at = AppTest.from_function(_bounded_app).run()
    _send_legal_values(at, _LEGAL_BOUNDED)

    at._run(widget_state=forged(_widget_id(at, "count"), double_value=7.5))

    assert at.session_state.calls == list(_LEGAL_BOUNDED)
    assert at.session_state.count == 7
    assert at.number_input(key="count").proto.set_value is False


@pytest.mark.parametrize(
    ("key", "url_value", "expected_value", "expected_param"),
    [
        # An integer input still truncates a fraction, and the URL is corrected.
        ("count", "2.9", 2, "2"),
        ("count", "1e9", 5, None),
        ("ratio", "0.75", 0.75, "0.75"),
        ("ratio", "1.5", 0.5, None),
        ("level", "101", 10, None),
        # A bound with more decimals than the step is held as written.
        ("rounded", "0.12", 0.5, None),
        # A reversed range is sorted, as the browser sends it.
        ("span", ["80", "30"], (30, 80), ["30", "80"]),
        ("span", "50", (20, 80), None),
        ("page", "6", 1, None),
        ("page", "3", 3, "3"),
    ],
)
def test_a_bound_url_value_outside_the_bounds_is_cleared(
    key: str,
    url_value: str | list[str],
    expected_value: Any,
    expected_param: str | list[str] | None,
) -> None:
    """A link is checked against the bounds, as a browser value is."""
    script = (
        "import streamlit as st\n"
        "st.number_input('Count', 0, 10, 5, key='count', bind='query-params')\n"
        "st.number_input('Ratio', 0.0, 1.0, 0.5, key='ratio', bind='query-params')\n"
        "st.slider('Level', 0, 100, 10, key='level', bind='query-params')\n"
        "st.slider('Span', 0, 100, (20, 80), key='span', bind='query-params')\n"
        "st.slider('Rounded', 0.123, 1.0, 0.5, step=0.1, key='rounded', "
        "bind='query-params')\n"
        "st.pagination(5, key='page', bind='query-params')\n"
    )
    at = AppTest.from_string(script)
    at.query_params[key] = url_value
    at.run()

    assert not at.exception
    assert at.session_state[key] == expected_value
    assert at.query_params.get(key) == expected_param


def _temporal_app() -> None:
    import datetime as dt

    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    st.date_input(
        "Day",
        dt.date(2026, 1, 15),
        min_value=dt.date(2026, 1, 1),
        max_value=dt.date(2026, 12, 31),
        key="day",
        on_change=on_change,
        args=["day"],
    )
    st.date_input(
        "Trip",
        (dt.date(2026, 3, 1), dt.date(2026, 3, 5)),
        min_value=dt.date(2026, 1, 1),
        max_value=dt.date(2026, 12, 31),
        key="trip",
        on_change=on_change,
        args=["trip"],
    )
    st.datetime_input(
        "When",
        dt.datetime(2026, 1, 15, 9, 30),
        min_value=dt.datetime(2026, 1, 1),
        max_value=dt.datetime(2026, 12, 31, 23, 59),
        key="when",
        on_change=on_change,
        args=["when"],
    )
    st.time_input(
        "Alarm", dt.time(7, 0), key="alarm", on_change=on_change, args=["alarm"]
    )


# A legal value other than the default for each widget in _temporal_app.
_LEGAL_TEMPORAL: dict[str, dict[str, Any]] = {
    "day": {"string_array_value": _labels("2026-02-01")},
    "trip": {"string_array_value": _labels("2026-04-01", "2026-04-10")},
    "when": {"string_array_value": _labels("2026-02-01T10:15")},
    "alarm": {"string_value": "08:15"},
}


@pytest.mark.parametrize(
    ("key", "field"),
    [
        ("day", {"string_array_value": _labels("2027-01-01")}),
        # The legacy layout is only read from links.
        ("day", {"string_array_value": _labels("2026/02/02")}),
        ("day", {"string_array_value": _labels("2026-02-02", "2026-02-03")}),
        ("trip", {"string_array_value": _labels("2026-04-10", "2026-04-01")}),
        ("when", {"string_array_value": _labels("2027-01-01T00:00")}),
        ("when", {"string_array_value": _labels("2026-02-01T10:15:00.5")}),
        ("alarm", {"string_value": "9:15"}),
    ],
)
def test_a_date_or_time_outside_its_layout_or_bounds_is_refused(
    key: str, field: dict[str, Any]
) -> None:
    """A forged date or time runs no callback, keeps the previous value, and re-syncs."""
    at = AppTest.from_function(_temporal_app).run()
    _send_legal_values(at, _LEGAL_TEMPORAL)

    _assert_refused_and_resynced(at, key, field, _LEGAL_TEMPORAL)


def test_a_bound_url_date_that_disabled_dates_exclude_is_cleared() -> None:
    """A link to an unavailable date leaves the default and drops the param."""
    script = (
        "import datetime as dt\n"
        "import streamlit as st\n"
        "st.date_input('Weekday', dt.date(2026, 3, 2), "
        "disabled_dates=['saturday', 'sunday'], key='weekday', "
        "bind='query-params')\n"
    )
    at = AppTest.from_string(script)
    at.query_params["weekday"] = "2026-03-07"
    at.run()

    assert at.session_state.weekday == dt.date(2026, 3, 2)
    assert "weekday" not in at.query_params


def _empty_chat_app() -> None:
    import streamlit as st

    def on_submit() -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), "chat"]

    st.chat_input("Say", key="chat", on_submit=on_submit)
    st.chat_input("Ask", key="files_chat", accept_file=True, on_submit=on_submit)


@pytest.mark.parametrize(
    ("key", "text", "submitted"),
    [
        ("chat", "", False),
        # The browser sends text of only whitespace.
        ("chat", "  ", True),
        ("files_chat", "", False),
    ],
)
def test_an_empty_chat_message_is_refused(key: str, text: str, submitted: bool) -> None:
    """The browser never sends a message with no text and no attachment."""
    at = AppTest.from_function(_empty_chat_app).run()

    at._run(widget_state=forged(_widget_id(at, key), chat_input_value={"data": text}))

    assert not at.exception
    assert at.session_state.get("calls", []) == (["chat"] if submitted else [])


def _dismiss_app() -> None:
    import streamlit as st

    def on_dismiss() -> None:
        st.session_state.dismissed = True

    @st.dialog("Locked", dismissible=False, on_dismiss=on_dismiss)
    def locked() -> None:
        st.write("Choose an option to continue.")

    @st.dialog("Closable", on_dismiss=on_dismiss)
    def closable() -> None:
        st.write("Close me.")

    if st.session_state.get("which") == "locked":
        locked()
    else:
        closable()


@pytest.mark.parametrize(("which", "fires"), [("locked", False), ("closable", True)])
def test_a_dialog_the_browser_cannot_dismiss_refuses_a_dismiss(
    which: str, fires: bool
) -> None:
    """A forged dismiss of a dialog with dismissible=False runs no on_dismiss."""
    at = AppTest.from_function(_dismiss_app)
    at.session_state.which = which
    at.run()
    widget_metadata = at.session_state._state._state._new_widget_state.widget_metadata
    trigger_ids = [
        widget_id
        for widget_id, metadata in widget_metadata.items()
        if metadata.value_type == "trigger_value"
    ]
    assert len(trigger_ids) == 1

    at._run(widget_state=forged(trigger_ids[0], trigger_value=True))

    assert not at.exception
    assert at.session_state.get("dismissed", False) is fires


@pytest.mark.parametrize(
    ("key", "field", "expected"),
    [
        # A range may hold only its start, as while picking.
        (
            "trip",
            {"string_array_value": _labels("2026-04-01")},
            (dt.date(2026, 4, 1),),
        ),
        (
            "day",
            {"string_array_value": _labels("2026-12-31")},
            dt.date(2026, 12, 31),
        ),
        (
            "when",
            {"string_array_value": _labels("2026-12-31T23:59")},
            dt.datetime(2026, 12, 31, 23, 59),
        ),
        # Seconds are accepted for any step, and dropped for a minute step.
        ("alarm", {"string_value": "08:15:30"}, dt.time(8, 15)),
    ],
)
def test_a_date_or_time_the_browser_sends_is_accepted(
    key: str, field: dict[str, Any], expected: Any
) -> None:
    """Partial ranges, bounds, and both time layouts run the callback."""
    at = AppTest.from_function(_temporal_app).run()

    at._run(widget_state=forged(_widget_id(at, key), **field))

    assert at.session_state.calls == [key]
    assert at.session_state[key] == expected


@pytest.mark.parametrize(
    ("key", "url_value", "expected_value", "expected_param"),
    [
        # Old links in the legacy layouts keep working, and are corrected.
        ("day", "2026/02/02", dt.date(2026, 2, 2), "2026-02-02"),
        ("day", "2027-01-01", dt.date(2026, 1, 15), None),
        # A reversed range clears the param, unlike a slider's, which is sorted.
        (
            "trip",
            ["2026-04-10", "2026-04-01"],
            (dt.date(2026, 3, 1), dt.date(2026, 3, 5)),
            None,
        ),
        ("trip", "2026-04-01", (dt.date(2026, 4, 1),), "2026-04-01"),
        (
            "when",
            "2026/02/01, 10:15",
            dt.datetime(2026, 2, 1, 10, 15),
            "2026-02-01T10:15",
        ),
        ("alarm", "8:15", dt.time(8, 15), "08:15"),
        ("alarm", "25:00", dt.time(7, 0), None),
    ],
)
def test_a_bound_url_date_or_time_is_repaired_or_cleared(
    key: str,
    url_value: str | list[str],
    expected_value: Any,
    expected_param: str | list[str] | None,
) -> None:
    """A link is read in the current or a legacy layout, then checked."""
    script = (
        "import datetime as dt\n"
        "import streamlit as st\n"
        "st.date_input('Day', dt.date(2026, 1, 15), min_value=dt.date(2026, 1, 1), "
        "max_value=dt.date(2026, 12, 31), key='day', bind='query-params')\n"
        "st.date_input('Trip', (dt.date(2026, 3, 1), dt.date(2026, 3, 5)), "
        "min_value=dt.date(2026, 1, 1), max_value=dt.date(2026, 12, 31), "
        "key='trip', bind='query-params')\n"
        "st.datetime_input('When', dt.datetime(2026, 1, 15, 9, 30), "
        "min_value=dt.datetime(2026, 1, 1), max_value=dt.datetime(2026, 12, 31, 23, 59), "
        "key='when', bind='query-params')\n"
        "st.time_input('Alarm', dt.time(7, 0), key='alarm', bind='query-params')\n"
    )
    at = AppTest.from_string(script)
    at.query_params[key] = url_value
    at.run()

    assert not at.exception
    assert at.session_state[key] == expected_value
    assert at.query_params.get(key) == expected_param


def _color_app() -> None:
    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    st.color_picker(
        "Color", "#00FF00", key="color", on_change=on_change, args=["color"]
    )


_LEGAL_COLOR: dict[str, dict[str, Any]] = {"color": {"string_value": "#123456"}}


@pytest.mark.parametrize(
    "color",
    # Only a missing field reads as the default, so "" is refused too.
    ["red", "#12345", "#ffffff\n", "##123456", "654321", "#12345g", ""],
)
def test_a_color_the_picker_never_sends_is_refused(color: str) -> None:
    """A malformed color runs no callback, keeps the previous one, and re-syncs."""
    at = AppTest.from_function(_color_app).run()
    _send_legal_values(at, _LEGAL_COLOR)

    _assert_refused_and_resynced(at, "color", {"string_value": color}, _LEGAL_COLOR)


def test_an_empty_color_is_refused_while_the_default_is_held(
    refusal_logs: list[str],
) -> None:
    """An empty color does not read as the default the widget already holds."""
    at = AppTest.from_function(_color_app).run()

    at._run(widget_state=forged(_widget_id(at, "color"), string_value=""))

    assert not at.exception
    assert "calls" not in at.session_state
    assert at.session_state.color == "#00FF00"
    assert at.get_by_key("color").proto.set_value is True
    assert len(refusal_logs) == 1
    assert "(malformed" in refusal_logs[0]


@pytest.mark.parametrize("color", ["#abc", "#ABCDEF", "#00FF00"])
def test_a_color_in_either_case_and_length_is_accepted(color: str) -> None:
    """#rgb and #rrggbb in either case pass, and so does the author's value."""
    at = AppTest.from_function(_color_app).run()
    _send_legal_values(at, _LEGAL_COLOR)

    at._run(widget_state=forged(_widget_id(at, "color"), string_value=color))

    assert at.session_state.calls == ["color", "color"]
    assert at.session_state.color == color


def _written_color_app(disabled: bool, hidden: bool) -> None:
    import streamlit as st

    if "written" in st.session_state:
        st.session_state.color = st.session_state.pop("written")
        if hidden:
            st.stop()
    st.color_picker(
        "Color",
        key="color",
        disabled=disabled,
        on_change=lambda: st.session_state.update(calls=1),
    )


@pytest.mark.parametrize(
    ("written", "held", "disabled", "hidden"),
    [
        # Session State gets the "#" app code left out, as a link may, also
        # when the widget first renders a run after the one that wrote it.
        ("ff0000", "#ff0000", False, False),
        ("ff0000", "#ff0000", True, False),
        ("ff0000", "#ff0000", False, True),
        # Text that is no hex color is held as written.
        ("red", "red", True, False),
    ],
)
def test_the_echo_of_a_color_app_code_wrote_reads_as_unchanged(
    written: str, held: str, disabled: bool, hidden: bool, refusal_logs: list[str]
) -> None:
    """The browser sends back the color it was given: no refusal, no callback."""
    at = AppTest.from_function(
        _written_color_app, kwargs={"disabled": disabled, "hidden": hidden}
    ).run()
    at.session_state["written"] = written
    at.run()
    if hidden:
        at.run()
    assert at.session_state.color == held
    assert at.color_picker[0].proto.value == held

    at._run(widget_state=forged(_widget_id(at, "color"), string_value=held))

    assert at.session_state.color == held
    assert "calls" not in at.session_state
    assert refusal_logs == []


@pytest.mark.parametrize(
    ("url_value", "expected_value", "expected_param"),
    [
        # A link may leave out the "#", and the URL is corrected.
        ("ff0000", "#ff0000", "#ff0000"),
        ("#abc", "#abc", "#abc"),
        ("red", "#00FF00", None),
        # Matched in full, so a trailing newline does not seed.
        ("#ffffff\n", "#00FF00", None),
    ],
)
def test_a_bound_url_color_is_normalized_or_cleared(
    url_value: str, expected_value: str, expected_param: str | None
) -> None:
    """A link is checked with the picker's validator after the "#" is added."""
    at = AppTest.from_string(
        "import streamlit as st\n"
        "st.color_picker('Color', '#00FF00', key='color', bind='query-params')\n"
    )
    at.query_params["color"] = url_value
    at.run()

    assert not at.exception
    assert at.session_state.color == expected_value
    assert at.query_params.get("color") == expected_param


def _text_app() -> None:
    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    st.text_input("Name", max_chars=3, key="name", on_change=on_change, args=["name"])
    st.text_area("Bio", max_chars=3, key="bio", on_change=on_change, args=["bio"])
    # The browser reads 0 as no limit.
    st.text_input("Free", max_chars=0, key="free", on_change=on_change, args=["free"])
    prompt = st.chat_input(
        "Say", max_chars=3, key="chat", on_submit=on_change, args=["chat"]
    )
    st.write(f"prompt={prompt!r}")


_LEGAL_TEXT: dict[str, dict[str, Any]] = {
    "name": {"string_value": "ab"},
    "bio": {"string_value": "xyz"},
}


@pytest.mark.parametrize(
    ("key", "text"),
    [
        ("name", "abcd"),
        ("bio", "a\nbc"),
    ],
)
def test_text_past_max_chars_is_refused(key: str, text: str) -> None:
    """Over-long text runs no callback, keeps the previous text, and re-syncs."""
    at = AppTest.from_function(_text_app).run()
    _send_legal_values(at, _LEGAL_TEXT)

    _assert_refused_and_resynced(at, key, {"string_value": text}, _LEGAL_TEXT)


def test_text_within_max_chars_or_without_a_limit_is_accepted() -> None:
    """Text at max_chars passes, and max_chars=0 takes any length."""
    at = AppTest.from_function(_text_app).run()

    at._run(
        widget_state=forged_many(
            WidgetState(id=_widget_id(at, "name"), string_value="a😀"),
            WidgetState(id=_widget_id(at, "free"), string_value="x" * 1000),
        )
    )

    assert at.session_state.calls == ["name", "free"]
    assert at.session_state.name == "a😀"
    assert at.session_state.free == "x" * 1000


@pytest.mark.parametrize(("text", "accepted"), [("abcd", False), ("😀😀😀", True)])
def test_a_chat_message_past_max_chars_is_refused(text: str, accepted: bool) -> None:
    """A chat message counts characters; a refused one is never submitted."""
    at = AppTest.from_function(_text_app).run()

    at._run(
        widget_state=forged(_widget_id(at, "chat"), chat_input_value={"data": text})
    )

    assert not at.exception
    assert at.session_state.get("calls") == (["chat"] if accepted else None)
    assert at.markdown[0].value == (f"prompt={text!r}" if accepted else "prompt=None")


def _filled_text_app() -> None:
    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    def fill() -> None:
        # Four characters each, one past max_chars.
        st.session_state.name = "a😀😀😀"
        st.session_state.bio = "😀b😀😀"

    st.button("Fill", key="fill", on_click=fill)
    st.text_input("Name", max_chars=3, key="name", on_change=on_change, args=["name"])
    st.text_area("Bio", max_chars=3, key="bio", on_change=on_change, args=["bio"])
    st.write(f"held={st.session_state.name!r}, {st.session_state.bio!r}")


def test_programmatic_text_past_max_chars_is_cut(refusal_logs: list[str]) -> None:
    """Text app code writes past max_chars is cut when its widget registers.

    The browser is sent the cut text, so its echo reads as unchanged and
    fires no on_change, and app code after the widget reads the cut text too.
    """
    at = AppTest.from_function(_filled_text_app).run()

    with patch_config_options({"global.e2eTest": True}):
        at.button(key="fill").click().run()
        for widget, cut in (
            (at.text_input(key="name"), "a😀😀"),
            (at.text_area(key="bio"), "😀b😀"),
        ):
            assert widget.value == cut
            assert widget.proto.set_value is True
            assert widget.proto.value == cut
        assert at.markdown[0].value == "held='a😀😀', '😀b😀'"
        # AppTest sends each widget's value back, as the browser echoes it.
        at.run()

    assert at.text_input(key="name").value == "a😀😀"
    assert at.text_input(key="name").proto.set_value is False
    assert "calls" not in at.session_state
    assert refusal_logs == []


def test_text_past_max_chars_set_between_runs_is_cut() -> None:
    """A value AppTest writes to session state between runs is cut the same way.

    AppTest sends that value back as the widget's state, so the widget does not
    count it as a new session state value, yet the browser is still told to
    show the cut text.
    """
    at = AppTest.from_function(_text_app).run()
    at.session_state["name"] = "abcd"
    at.run()

    name = at.text_input(key="name")
    assert name.value == "abc"
    assert name.proto.set_value is True
    assert name.proto.value == "abc"
    assert "calls" not in at.session_state


def _chat_draft_app() -> None:
    import streamlit as st

    def on_submit() -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), "chat"]

    # App code drafts a message, which the browser shows in the field.
    if "draft" in st.session_state:
        st.session_state.chat = st.session_state.pop("draft")
    prompt = st.chat_input("Say", max_chars=3, key="chat", on_submit=on_submit)
    st.write(f"prompt={prompt!r}")


@pytest.mark.parametrize(
    ("text", "pushed"),
    [
        ("abcdefgh", "abc"),
        # Each emoji counts as one character.
        ("a😀😀😀", "a😀😀"),
        ("ab", "ab"),
    ],
)
def test_programmatic_chat_text_is_cut_to_max_chars(
    text: str, pushed: str, refusal_logs: list[str]
) -> None:
    """Session state text for a chat input reaches the browser cut to max_chars.

    The browser writes the text into the field without its max_chars check,
    and a submit sends it as a new message, so the cut text is what lands.
    """
    at = AppTest.from_function(_chat_draft_app).run()
    at.session_state["draft"] = text
    at.run()

    chat = at.chat_input[0]
    assert chat.proto.set_value is True
    assert chat.proto.value == pushed
    # AppTest reports the text the browser was given.
    assert chat.value == pushed

    # The user presses Enter on the text the browser was given.
    with patch_config_options({"global.e2eTest": True}):
        chat.set_value(chat.proto.value).run()

    assert at.session_state.calls == ["chat"]
    assert at.markdown[0].value == f"prompt={pushed!r}"
    assert refusal_logs == []


def test_a_new_session_keeps_programmatic_text_cut_to_max_chars(
    refusal_logs: list[str],
) -> None:
    """A reconnect sends back the cut text, and the new session keeps it.

    The browser was sent the cut text, so the value it sends to a new session
    passes the check at registration, with no refusal and no re-sync.
    """
    first = AppTest.from_function(_filled_text_app).run()
    first.button(key="fill").click().run()
    restored = first._tree.get_widget_states().widgets

    fresh = AppTest.from_function(_filled_text_app)
    with patch_config_options({"global.e2eTest": True}):
        fresh._run(widget_state=forged_many(*restored))

    assert fresh.text_input(key="name").value == "a😀😀"
    assert fresh.text_input(key="name").proto.set_value is False
    assert fresh.text_area(key="bio").value == "😀b😀"
    assert "calls" not in fresh.session_state
    assert refusal_logs == []


def _long_default_app() -> None:
    import streamlit as st

    with st.form("profile", clear_on_submit=True):
        # Five characters, of which "ab😀" fits in three.
        st.text_input("Code", "ab😀cd", max_chars=3, key="code")
        st.form_submit_button("Save", key="save")


def _submit_code(at: AppTest, text: str) -> None:
    at._run(
        widget_state=forged_many(
            WidgetState(id=_widget_id(at, "code"), string_value=text),
            WidgetState(id=_widget_id(at, "save"), trigger_value=True),
        )
    )


def test_a_default_past_max_chars_is_cut_before_the_browser_shows_it(
    refusal_logs: list[str],
) -> None:
    """The browser is sent the default cut to max_chars, the text the app gets.

    A form that clears on submit sends that cut default back with the next
    submit, which passes. The uncut default is refused like any text past
    max_chars.
    """
    at = AppTest.from_function(_long_default_app).run()
    assert at.text_input(key="code").proto.default == "ab😀"
    assert at.text_input(key="code").value == "ab😀"

    with patch_config_options({"global.e2eTest": True}):
        _submit_code(at, "x")
        assert at.text_input(key="code").value == "x"
        # The cleared form sends the default it was given back.
        _submit_code(at, "ab😀")
        assert at.text_input(key="code").value == "ab😀"
        assert refusal_logs == []

        _submit_code(at, "ab😀cd")

    assert not at.exception
    assert at.text_input(key="code").value == "ab😀"
    assert len(refusal_logs) == 1
    assert "(too_long" in refusal_logs[0]


@pytest.mark.parametrize(
    ("key", "url_value", "expected"),
    [
        ("name", "abc", "abc"),
        ("name", "abcd", "abc"),
        # Each emoji counts as one character.
        ("name", "😀😀😀😀", "😀😀😀"),
        ("bio", "abcd", "abc"),
        ("free", "x" * 100, "x" * 100),
    ],
)
def test_a_bound_url_text_past_max_chars_is_truncated(
    key: str, url_value: str, expected: str
) -> None:
    """A link's text is cut to max_chars, and the URL is corrected to it."""
    at = AppTest.from_string(
        "import streamlit as st\n"
        "st.text_input('Name', max_chars=3, key='name', bind='query-params')\n"
        "st.text_area('Bio', max_chars=3, key='bio', bind='query-params')\n"
        "st.text_input('Free', max_chars=0, key='free', bind='query-params')\n"
    )
    at.query_params[key] = url_value
    at.run()

    assert not at.exception
    assert at.session_state[key] == expected
    assert at.query_params.get(key) == expected


def _bound_filled_text_app() -> None:
    import streamlit as st

    def fill() -> None:
        st.session_state.q = "abcdef"
        st.session_state.d = "abcxyz"

    st.button("Fill", key="fill", on_click=fill)
    st.text_input("Q", max_chars=3, key="q", bind="query-params")
    # This cut lands on the default, which a bound widget keeps out of the URL.
    st.text_input("D", "abc", max_chars=3, key="d", bind="query-params")


def test_a_bound_widget_parameter_shows_the_cut_text() -> None:
    """The parameter of a bound widget holds the text the widget was cut to.

    The text app code set is cut before registration writes it to the
    parameter, so the browser gets one URL update and adds one history entry.
    """
    at = AppTest.from_function(_bound_filled_text_app).run()
    sent: list[dict[str, Any]] = []
    send = QueryParams._send_query_param_msg

    def record(query_params: QueryParams) -> None:
        sent.append(dict(query_params))
        send(query_params)

    with patch.object(QueryParams, "_send_query_param_msg", record):
        at.button(key="fill").click().run()

    assert sent == [{"q": "abc"}]
    assert at.text_input(key="q").value == "abc"
    assert at.query_params.get("q") == "abc"
    assert at.text_input(key="d").value == "abc"
    assert "d" not in at.query_params

    # Text held from an earlier run is cut after registration, which corrects
    # the parameter.
    at.session_state["q"] = "uvwxyz"
    at.run()
    assert at.text_input(key="q").value == "uvw"
    assert at.query_params.get("q") == "uvw"


def _unbinding_app() -> None:
    import streamlit as st

    if "written" in st.session_state:
        st.session_state.q, st.session_state.color = st.session_state.pop("written")
    bind = "query-params" if st.session_state.get("bound", True) else None
    st.text_input("Q", max_chars=3, key="q", disabled=True, bind=bind)
    st.color_picker("Color", key="color", disabled=True, bind=bind)


def test_a_value_fixed_before_registration_skips_the_old_binding() -> None:
    """Unbinding a disabled widget while app code writes it publishes nothing.

    The cut text and the color with its "#" never reach the URL parameter of
    the binding the widget had in the previous run.
    """
    at = AppTest.from_function(_unbinding_app).run()
    at.session_state["written"] = ("ab", "#00f")
    at.run()
    assert at.query_params == {"q": "ab", "color": "#00f"}
    at.session_state["written"] = ("abcdef", "ff0000")
    at.session_state["bound"] = False
    sent: list[dict[str, Any]] = []
    send = QueryParams._send_query_param_msg

    def record(query_params: QueryParams) -> None:
        sent.append(dict(query_params))
        send(query_params)

    with patch.object(QueryParams, "_send_query_param_msg", record):
        at.run()

    assert not any(p.get("q") == "abc" or p.get("color") == "#ff0000" for p in sent)
    assert at.text_input(key="q").value == "abc"
    assert at.color_picker(key="color").value == "#ff0000"


def _required_app() -> None:
    import streamlit as st

    def on_change(name: str) -> None:
        st.session_state.calls = [*st.session_state.get("calls", []), name]

    kw = {"required": True, "on_change": on_change}
    st.text_input("Name", key="name", args=["name"], **kw)
    st.text_area("Bio", key="bio", args=["bio"], **kw)
    st.number_input("Age", value=None, key="age", args=["age"], **kw)
    st.date_input("Day", value=None, key="day", args=["day"], **kw)
    st.date_input("Trip", value=[], key="trip", args=["trip"], **kw)
    st.time_input("Alarm", value=None, key="alarm", args=["alarm"], **kw)
    st.datetime_input("When", value=None, key="when", args=["when"], **kw)
    st.pills("Mood", ["calm", "busy"], key="mood", args=["mood"], **kw)
    st.segmented_control("Mode", ["a", "b"], key="mode", args=["mode"], **kw)
    st.selectbox("Pick", ["x", "y"], index=None, key="pick", args=["pick"], **kw)


# A legal value for each widget in _required_app, which starts empty.
_LEGAL_REQUIRED: dict[str, dict[str, Any]] = {
    "name": {"string_value": "Ada"},
    "bio": {"string_value": "Hi"},
    "age": {"double_value": 30.0},
    "day": {"string_array_value": _labels("2026-01-05")},
    "trip": {"string_array_value": _labels("2026-01-05", "2026-01-09")},
    "alarm": {"string_value": "08:15"},
    "when": {"string_array_value": _labels("2026-01-05T10:15")},
    "mood": {"string_array_value": _labels("calm")},
    "mode": {"string_array_value": _labels("a")},
    "pick": {"string_value": "x"},
}


@pytest.mark.parametrize(
    ("key", "field"),
    [
        ("name", {"string_value": ""}),
        ("name", {"string_value": "   "}),
        # Next line (U+0085), which str.strip() removes, as the browser does.
        ("name", {"string_value": chr(0x85)}),
        ("bio", {"string_value": "\n\t"}),
        # An unset value reads as the empty default.
        ("name", {}),
        ("age", {}),
        ("day", {"string_array_value": _labels()}),
        # A range is empty until both ends are set.
        ("trip", {"string_array_value": _labels("2026-02-01")}),
        ("trip", {"string_array_value": _labels()}),
        ("alarm", {}),
        ("when", {"string_array_value": _labels()}),
        ("mood", {"string_array_value": _labels()}),
        ("mood", {}),
        ("mode", {"string_array_value": _labels()}),
        ("pick", {}),
    ],
)
def test_a_change_that_empties_a_required_widget_is_refused(
    key: str, field: dict[str, Any]
) -> None:
    """Emptying a filled required widget runs no callback and re-syncs it."""
    at = AppTest.from_function(_required_app).run()
    _send_legal_values(at, _LEGAL_REQUIRED)

    _assert_refused_and_resynced(at, key, field, _LEGAL_REQUIRED)


def test_an_untouched_required_widget_keeps_its_empty_default(
    refusal_logs: list[str],
) -> None:
    """The browser's echo of the empty defaults is unchanged, so nothing is refused.

    A new session restores the same empty map without a refusal, too.
    """
    with patch_config_options({"global.e2eTest": True}):
        at = AppTest.from_function(_required_app).run()
        restored = at._tree.get_widget_states().widgets
        at._run(widget_state=forged_many(*restored))

        fresh = AppTest.from_function(_required_app)
        fresh._run(widget_state=forged_many(*restored))

    for app in (at, fresh):
        assert not app.exception
        assert "calls" not in app.session_state
        assert app.text_input(key="name").value == ""
        assert app.number_input(key="age").value is None
        assert app.date_input(key="trip").value == ()
        assert app.button_group[0].value is None
        assert app.selectbox(key="pick").value is None
    assert refusal_logs == []


def test_a_new_session_keeps_filled_required_values() -> None:
    """A reconnect restores filled required widgets without a callback."""
    first = AppTest.from_function(_required_app).run()
    _send_legal_values(first, _LEGAL_REQUIRED)
    restored = first._tree.get_widget_states().widgets

    fresh = AppTest.from_function(_required_app)
    fresh._run(widget_state=forged_many(*restored))

    assert not fresh.exception
    assert "calls" not in fresh.session_state
    assert fresh.text_input(key="name").value == "Ada"
    assert fresh.number_input(key="age").value == 30.0
    assert fresh.session_state.mood == "calm"
    assert fresh.selectbox(key="pick").value == "x"


def _flipping_required_app() -> None:
    import streamlit as st

    def on_change() -> None:
        st.session_state.calls = st.session_state.get("calls", 0) + 1

    st.text_input(
        "Name",
        "Bob",
        key="name",
        required=st.session_state.get("strict", False),
        on_change=on_change,
    )


def test_a_key_that_turns_required_on_keeps_its_empty_value(
    refusal_logs: list[str],
) -> None:
    """Turning `required` on never makes the held value illegal.

    `required` is outside a keyed widget's identity, so the empty text stays
    until the user changes it, and only a later change to empty is refused.
    """
    at = AppTest.from_function(_flipping_required_app).run()
    name_id = _widget_id(at, "name")
    at._run(widget_state=forged(name_id, string_value=""))
    assert at.session_state.calls == 1

    with patch_config_options({"global.e2eTest": True}):
        at.session_state["strict"] = True
        at._run(widget_state=forged(name_id, string_value=""))
        assert at.text_input(key="name").value == ""
        assert refusal_logs == []

        at._run(widget_state=forged(name_id, string_value="Ann"))
        at._run(widget_state=forged(name_id, string_value=" "))

    assert at.text_input(key="name").value == "Ann"
    assert at.session_state.calls == 2
    assert len(refusal_logs) == 1
    assert "(empty_required" in refusal_logs[0]


def _clearing_form_app() -> None:
    import streamlit as st

    with st.form("survey", clear_on_submit=True):
        st.pills("Mood", ["calm", "busy"], key="mood", required=True)
        st.pills("Pace", ["slow", "fast"], default="slow", key="pace", required=True)
        st.form_submit_button("Send", key="send")


def test_a_required_selection_in_a_form_can_return_to_an_empty_default(
    refusal_logs: list[str],
) -> None:
    """A form that clears on submit restores the empty default, which the browser submits.

    The browser does not keep the form from submitting while the pills are
    empty. A default with a selection is restored instead, so `[]` is still
    refused for one.
    """
    at = AppTest.from_function(_clearing_form_app).run()
    mood_id, pace_id, send_id = (
        _widget_id(at, key) for key in ("mood", "pace", "send")
    )

    def submit(**fields: list[str]) -> None:
        at._run(
            widget_state=forged_many(
                *(
                    WidgetState(id=widget_id, string_array_value=_labels(*labels))
                    for widget_id, labels in zip(
                        (mood_id, pace_id), fields.values(), strict=True
                    )
                ),
                WidgetState(id=send_id, trigger_value=True),
            )
        )

    with patch_config_options({"global.e2eTest": True}):
        submit(mood=["calm"], pace=["fast"])
        assert (at.session_state.mood, at.session_state.pace) == ("calm", "fast")

        submit(mood=[], pace=["slow"])
        assert at.session_state.mood is None
        assert refusal_logs == []

        submit(mood=["busy"], pace=[])

    assert not at.exception
    assert (at.session_state.mood, at.session_state.pace) == ("busy", "slow")
    assert len(refusal_logs) == 1
    assert "pace (empty_required)" in refusal_logs[0]


def _clearing_selectbox_form_app() -> None:
    import streamlit as st

    with st.form("order", clear_on_submit=True):
        st.selectbox("City", ["Paris", "Rome"], index=None, key="city", required=True)
        st.form_submit_button("Send", key="send")


def test_a_required_selectbox_in_a_form_cannot_return_to_empty(
    refusal_logs: list[str],
) -> None:
    """Unlike pills, a required selectbox stays filled inside a form.

    A form that clears on submit restores its empty default, but the browser
    keeps the form from submitting while the selectbox is empty, so a submit
    that clears it is refused.
    """
    at = AppTest.from_function(_clearing_selectbox_form_app).run()
    city_id, send_id = (_widget_id(at, key) for key in ("city", "send"))

    def submit(**city: str) -> None:
        at._run(
            widget_state=forged_many(
                WidgetState(id=city_id, **city),
                WidgetState(id=send_id, trigger_value=True),
            )
        )

    with patch_config_options({"global.e2eTest": True}):
        submit(string_value="Rome")
        assert at.session_state.city == "Rome"
        assert refusal_logs == []

        submit()

    assert not at.exception
    assert at.session_state.city == "Rome"
    assert len(refusal_logs) == 1
    assert "city (empty_required)" in refusal_logs[0]


def test_a_new_session_drops_programmatic_empty_text_for_a_required_widget() -> None:
    """App code may empty a required widget, but a new session refuses the echo.

    The new session checks the value against the widget's default when it
    registers, and it has no programmatic value to explain the empty text.
    """
    script = (
        "import streamlit as st\n"
        "st.text_input('Name', 'Bob', key='name', required=True)\n"
    )
    first = AppTest.from_string(script).run()
    first.session_state["name"] = ""
    first.run()
    assert first.text_input(key="name").value == ""
    restored = first._tree.get_widget_states().widgets

    fresh = AppTest.from_string(script)
    fresh._run(widget_state=forged_many(*restored))

    assert fresh.text_input(key="name").value == "Bob"
    assert fresh.text_input(key="name").proto.set_value is True


@pytest.mark.parametrize(
    ("key", "url_value", "expected"),
    [
        ("name", "", "Bob"),
        ("name", "   ", "Bob"),
        # A range link with only its start is empty.
        ("trip", "2026-02-01", (dt.date(2026, 1, 5), dt.date(2026, 1, 9))),
        ("mood", "", "calm"),
        ("pick", "", "y"),
    ],
)
def test_a_bound_url_value_cannot_empty_a_required_widget(
    key: str, url_value: str, expected: Any
) -> None:
    """A link that would empty a required widget is cleared, as a browser value is."""
    at = AppTest.from_string(
        "import datetime as dt\n"
        "import streamlit as st\n"
        "st.text_input('Name', 'Bob', key='name', required=True, "
        "bind='query-params')\n"
        "st.date_input('Trip', (dt.date(2026, 1, 5), dt.date(2026, 1, 9)), "
        "key='trip', required=True, bind='query-params')\n"
        "st.pills('Mood', ['calm', 'busy'], default='calm', key='mood', "
        "required=True, bind='query-params')\n"
        "st.selectbox('Pick', ['x', 'y'], index=1, key='pick', required=True, "
        "bind='query-params')\n"
    )
    at.query_params[key] = url_value
    at.run()

    assert not at.exception
    assert at.session_state[key] == expected
    assert at.query_params.get(key) is None


# region Rendered-widget gate


def _admin_app() -> None:
    import streamlit as st

    def delete_all() -> None:
        st.session_state.deleted = True

    if st.toggle("Admin", key="admin"):
        st.button("Delete all", key="delete", on_click=delete_all)


def test_a_hidden_admin_button_does_not_fire() -> None:
    """A trigger for a button behind a condition that is now false runs nothing."""
    at = AppTest.from_function(_admin_app).run()
    at.toggle(key="admin").set_value(True).run()
    delete_id = at.button(key="delete").id
    at.toggle(key="admin").set_value(False).run()

    at._run(widget_state=forged(delete_id, trigger_value=True))

    assert "deleted" not in at.session_state
    assert not at.button


def test_a_shown_admin_button_still_fires_a_forged_click() -> None:
    """The control for the hidden case: the same message fires a rendered button."""
    at = AppTest.from_function(_admin_app).run()
    at.toggle(key="admin").set_value(True).run()

    at._run(widget_state=forged(at.button(key="delete").id, trigger_value=True))

    assert at.session_state.deleted is True


def _dialog_app() -> None:
    import streamlit as st

    def delete_all() -> None:
        st.session_state.deleted = True

    @st.dialog("Confirm")
    def confirm() -> None:
        st.button("Delete all", key="delete", on_click=delete_all)

    if st.button("Open", key="open"):
        confirm()


def test_a_button_in_a_dialog_a_full_rerun_closed_does_not_fire() -> None:
    """A dialog that a rerun did not open again no longer renders its widgets."""
    at = AppTest.from_function(_dialog_app).run()
    at.button(key="open").click().run()
    delete_id = at.button(key="delete").id
    at.run()

    at._run(widget_state=forged(delete_id, trigger_value=True))

    assert "deleted" not in at.session_state


def _gated_app() -> None:
    import streamlit as st

    def go() -> None:
        st.session_state.went = True

    if not st.toggle("Logged in", key="logged_in"):
        st.stop()
    st.text_input("Name", key="name")
    st.button("Go", key="go", on_click=go)


def test_a_widget_after_st_stop_keeps_its_value_but_takes_no_click() -> None:
    """st.stop() before a widget registers keeps its value and refuses its trigger."""
    at = AppTest.from_function(_gated_app).run()
    at.toggle(key="logged_in").set_value(True).run()
    at.text_input(key="name").input("Ada").run()
    go_id = at.button(key="go").id
    at.toggle(key="logged_in").set_value(False).run()

    at._run(widget_state=forged(go_id, trigger_value=True))

    assert "went" not in at.session_state
    at.toggle(key="logged_in").set_value(True).run()
    assert at.text_input(key="name").value == "Ada"


def _placeholder_app() -> None:
    import streamlit as st

    def go() -> None:
        st.session_state.went = True

    slot = st.empty()
    slot.button("Go", key="go", on_click=go)
    slot.empty()


def test_a_widget_replaced_later_in_the_same_run_still_counts_as_rendered() -> None:
    """A widget counts as rendered once it registers, even if the run replaces it."""
    at = AppTest.from_function(_placeholder_app).run()
    assert not at.button

    at._run(widget_state=forged(_widget_id(at, "go"), trigger_value=True))

    assert at.session_state.went is True


def _write_two_pages(tmp_path: Path) -> Path:
    main_script = tmp_path / "main.py"
    other_page = tmp_path / "pages" / "other.py"
    other_page.parent.mkdir()
    main_script.write_text(
        "import streamlit as st\n"
        "def delete_all():\n"
        "    st.session_state.deleted = st.session_state.get('deleted', 0) + 1\n"
        "st.button('Delete all', key='delete', on_click=delete_all)\n",
        encoding="utf-8",
    )
    other_page.write_text(
        "import streamlit as st\nst.text('other')\n", encoding="utf-8"
    )
    return main_script


def test_a_button_on_the_previous_page_does_not_fire(tmp_path: Path) -> None:
    """Once the new page's run completes, the previous page's widgets take no click.

    The page-change message itself is checked against the previous page, which
    no run has covered since the browser showed it, so a click in it lands, as
    it would have one message earlier.
    """
    at = AppTest.from_file(_write_two_pages(tmp_path)).run()
    delete_id = at.button(key="delete").id

    at.switch_page("pages/other.py")
    at._run(widget_state=forged(delete_id, trigger_value=True))
    assert at.session_state.deleted == 1
    assert at.text[0].value == "other"

    at._run(widget_state=forged(delete_id, trigger_value=True))
    assert at.session_state.deleted == 1


def _component_app() -> None:
    import streamlit as st

    component = st.components.v2.component(
        "gate_trigger", html="<button>fire</button>", js="export default () => {}"
    )

    def on_fired() -> None:
        st.session_state.fired = st.session_state.get("fired", 0) + 1

    if st.toggle("Show", value=True, key="show"):
        component(key="cmp", on_fired_change=on_fired)


def test_a_components_v2_trigger_follows_its_component() -> None:
    """The trigger aggregator a component registers is rendered with the component.

    Its ID is derived from the component's, so it fires after a completed run,
    and stops firing once a run hides the component.
    """
    at = AppTest.from_function(_component_app).run()
    trigger = forged(
        _make_trigger_id(_widget_id(at, "cmp"), "events"),
        json_trigger_value=json.dumps({"event": "fired", "value": True}),
    )

    at._run(widget_state=trigger)
    assert at.session_state.fired == 1

    at.toggle(key="show").set_value(False).run()
    at._run(widget_state=trigger)
    assert at.session_state.fired == 1


def _events_key_app() -> None:
    import streamlit as st

    component = st.components.v2.component(
        "events_key", html="<button>fire</button>", js="export default () => {}"
    )
    component(key="cmp", on_fired_change=lambda: None)
    st.session_state["cmp__events"] = {"event": "fired"}


def test_assigning_a_rendered_components_events_key_says_it_is_read_only() -> None:
    """The error names the events key and says why app code cannot assign it.

    The key is derived from the component's, so the generic advice to assign it
    before creating the widget would not apply.
    """
    at = AppTest.from_function(_events_key_app).run()

    assert len(at.exception) == 1
    error = at.exception[0]
    assert error.proto.type.endswith("StreamlitValueAssignmentNotAllowedError")
    assert "`st.session_state['cmp__events']` is read-only" in error.message
    assert "events of a custom component" in error.message
    assert "before creating the widget" not in error.message


# endregion Rendered-widget gate


def _dynamic_format_func_app() -> None:
    import streamlit as st

    labels = {
        False: {"A": "apple", "B": "orange", "C": "pear"},
        True: {"A": "manzana", "B": "naranja", "C": "pera"},
    }

    def toggle_lang() -> None:
        st.session_state["es"] = not st.session_state.get("es", False)

    # Reads st.session_state at call time, so re-running an old serializer
    # after a callback or earlier widget would see the new locale.
    def fmt(opt: str) -> str:
        return labels[st.session_state.get("es", False)].get(opt, opt)

    st.toggle("Spanish", key="es")
    st.button("Switch", key="switch", on_click=toggle_lang)
    st.multiselect("MS", ["A", "B", "C"], default=["A"], format_func=fmt, key="ms")
    st.multiselect(
        "MS open",
        ["A", "B", "C"],
        accept_new_options=True,
        format_func=fmt,
        key="ms_open",
    )
    st.selectbox("SB", ["A", "B", "C"], format_func=fmt, key="sb")
    st.selectbox(
        "SB open",
        ["A", "B", "C"],
        accept_new_options=True,
        format_func=fmt,
        key="sb_open",
    )
    st.radio("Rad", ["A", "B", "C"], format_func=fmt, key="rad")
    st.select_slider("SS single", ["A", "B", "C"], format_func=fmt, key="ss_single")
    st.select_slider(
        "SS range",
        ["A", "B", "C"],
        value=("A", "B"),
        format_func=fmt,
        key="ss_range",
    )


@pytest.mark.parametrize("via", ["toggle", "callback"])
def test_a_language_switch_resyncs_keyed_option_widgets_without_refusals(
    via: str, refusal_logs: list[str]
) -> None:
    """Changing a session_state-backed format_func resends labels on all closed
    option widgets without clobbering open-selector typed text or tripping refusals.
    """
    at = AppTest.from_function(_dynamic_format_func_app).run()

    english_states = [
        WidgetState(id=_widget_id(at, "ms"), string_array_value=_labels("apple")),
        WidgetState(
            id=_widget_id(at, "ms_open"), string_array_value=_labels("custom ")
        ),
        WidgetState(id=_widget_id(at, "sb"), string_value="orange"),
        WidgetState(id=_widget_id(at, "sb_open"), string_value="custom "),
        WidgetState(id=_widget_id(at, "rad"), string_value="orange"),
        WidgetState(
            id=_widget_id(at, "ss_single"), string_array_value=_labels("orange")
        ),
        WidgetState(
            id=_widget_id(at, "ss_range"), string_array_value=_labels("apple", "pear")
        ),
    ]
    # Select non-default values, then run an unchanged rerun to verify no
    # spurious set_value churn when labels did not change.
    at._run(widget_state=forged_many(*english_states))
    at._run(widget_state=forged_many(*english_states))
    for key in ("ms", "sb", "rad", "ss_single", "ss_range"):
        assert at.get_by_key(key).proto.set_value is False

    trigger = (
        WidgetState(id=_widget_id(at, "es"), bool_value=True)
        if via == "toggle"
        else WidgetState(id=_widget_id(at, "switch"), trigger_value=True)
    )
    with patch_config_options({"global.e2eTest": True}):
        at._run(widget_state=forged_many(trigger, *english_states))

        assert not at.exception
        assert refusal_logs == []
        assert at.get_by_key("ms").proto.set_value is True
        assert list(at.get_by_key("ms").proto.raw_values) == ["manzana"]
        assert at.get_by_key("sb").proto.set_value is True
        assert at.get_by_key("sb").proto.raw_value == "naranja"
        assert at.get_by_key("rad").proto.set_value is True
        assert at.get_by_key("rad").proto.raw_value == "naranja"
        assert at.get_by_key("ss_single").proto.set_value is True
        assert list(at.get_by_key("ss_single").proto.raw_value) == ["naranja"]
        assert at.get_by_key("ss_range").proto.set_value is True
        assert list(at.get_by_key("ss_range").proto.raw_value) == ["manzana", "pera"]
        # Open selectors keep typed text without resyncing.
        assert at.get_by_key("ms_open").proto.set_value is False
        assert at.get_by_key("sb_open").proto.set_value is False
        assert at.session_state["ms_open"] == ["custom "]
        assert at.session_state["sb_open"] == "custom "

        # Browser applies the resynced Spanish labels and edits multiselect +
        # range select_slider on the next rerun without any refusal.
        spanish_edit_states = [
            WidgetState(id=_widget_id(at, "es"), bool_value=True),
            WidgetState(
                id=_widget_id(at, "ms"),
                string_array_value=_labels("manzana", "naranja"),
            ),
            WidgetState(id=_widget_id(at, "sb"), string_value="naranja"),
            WidgetState(id=_widget_id(at, "rad"), string_value="naranja"),
            WidgetState(
                id=_widget_id(at, "ss_single"), string_array_value=_labels("naranja")
            ),
            WidgetState(
                id=_widget_id(at, "ss_range"),
                string_array_value=_labels("naranja", "pera"),
            ),
        ]
        at._run(widget_state=forged_many(*spanish_edit_states))

    assert not at.exception
    assert refusal_logs == []
    assert at.session_state["ms"] == ["A", "B"]
    assert at.session_state["sb"] == "B"
    assert at.session_state["rad"] == "B"
    assert at.session_state["ss_single"] == "B"
    assert at.session_state["ss_range"] == ("B", "C")
    for key in ("ms", "sb", "rad", "ss_single", "ss_range"):
        assert at.get_by_key(key).proto.set_value is False


def test_authored_none_option_stays_selected_and_resyncs_on_relabel(
    refusal_logs: list[str],
) -> None:
    """Selecting an authored None option is not cleared by labels_changed."""

    def app() -> None:
        import streamlit as st

        es = st.toggle("Spanish", key="es")

        def fmt(x: str | None) -> str:
            if x is None:
                return "Ninguno" if es else "Empty"
            return x

        st.selectbox("Default None", ["Any", None], key="sb_default")
        st.selectbox("Formatted None", [None, "A"], format_func=fmt, key="sb_fmt")
        st.radio("Radio default None", ["Any", None], key="rad_default")
        st.radio("Radio formatted None", [None, "A"], format_func=fmt, key="rad_fmt")

    at = AppTest.from_function(app).run()

    # Select the authored None option on all four widgets.
    none_states = [
        WidgetState(id=_widget_id(at, "sb_default"), string_value="None"),
        WidgetState(id=_widget_id(at, "sb_fmt"), string_value="Empty"),
        WidgetState(id=_widget_id(at, "rad_default"), string_value="None"),
        WidgetState(id=_widget_id(at, "rad_fmt"), string_value="Empty"),
    ]
    with patch_config_options({"global.e2eTest": True}):
        at._run(widget_state=forged_many(*none_states))

        assert not at.exception
        assert refusal_logs == []
        for key in ("sb_default", "sb_fmt", "rad_default", "rad_fmt"):
            assert at.session_state[key] is None
            assert at.get_by_key(key).proto.set_value is False

        # Switching format_func resyncs the authored None option to its new
        # label rather than emitting an empty set_value that clears it.
        at._run(
            widget_state=forged_many(
                WidgetState(id=_widget_id(at, "es"), bool_value=True),
                *none_states,
            )
        )

    assert not at.exception
    assert refusal_logs == []
    assert at.get_by_key("sb_default").proto.set_value is False
    assert at.get_by_key("rad_default").proto.set_value is False
    assert at.get_by_key("sb_fmt").proto.set_value is True
    assert at.get_by_key("sb_fmt").proto.raw_value == "Ninguno"
    assert at.get_by_key("rad_fmt").proto.set_value is True
    assert at.get_by_key("rad_fmt").proto.raw_value == "Ninguno"


def test_clearable_authored_none_option_stays_empty_on_clear_and_reset(
    refusal_logs: list[str],
) -> None:
    """Clearing or resetting a clearable widget with a None option leaves it empty."""

    def app() -> None:
        import streamlit as st

        def clear_both() -> None:
            st.session_state["sb"] = None
            st.session_state["rad"] = None

        st.button("Clear", key="clear_btn", on_click=clear_both)
        drop_a = st.toggle("Drop A", key="drop_a")
        opts = [None, "B"] if drop_a else [None, "A"]

        st.selectbox("Pick SB", opts, index=None, key="sb")
        st.radio("Pick Radio", opts, index=None, key="rad")

    at = AppTest.from_function(app).run()

    # 1. Select "A" on both widgets, then clear programmatically via callback.
    selected_a = [
        WidgetState(id=_widget_id(at, "sb"), string_value="A"),
        WidgetState(id=_widget_id(at, "rad"), string_value="A"),
    ]
    with patch_config_options({"global.e2eTest": True}):
        at._run(widget_state=forged_many(*selected_a))
        assert at.session_state["sb"] == "A"
        assert at.session_state["rad"] == "A"

        at._run(
            widget_state=forged_many(
                WidgetState(id=_widget_id(at, "clear_btn"), trigger_value=True),
                *selected_a,
            )
        )
        assert not at.exception
        assert refusal_logs == []
        for key in ("sb", "rad"):
            proto = at.get_by_key(key).proto
            assert at.session_state[key] is None
            assert proto.set_value is True
            assert not proto.HasField("raw_value")

        # 2. Select "A" again, then remove "A" from options so value_needs_reset fires.
        at._run(widget_state=forged_many(*selected_a))
        assert at.session_state["sb"] == "A"
        assert at.session_state["rad"] == "A"

        at._run(
            widget_state=forged_many(
                WidgetState(id=_widget_id(at, "drop_a"), bool_value=True),
                *selected_a,
            )
        )

    assert not at.exception
    assert refusal_logs == []
    for key in ("sb", "rad"):
        proto = at.get_by_key(key).proto
        assert at.session_state[key] is None
        assert proto.set_value is True
        assert not proto.HasField("raw_value")
