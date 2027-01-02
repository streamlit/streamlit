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

import asyncio
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from streamlit.runtime import Runtime
from streamlit.runtime.pages_manager import PagesManager
from streamlit.runtime.scriptrunner import RunDescriptor, ScriptRunnerEvent
from streamlit.runtime.state.common import TESTING_KEY
from streamlit.runtime.state.safe_session_state import SafeSessionState
from streamlit.runtime.state.session_state import SessionState
from streamlit.testing.v1 import AppTest, AppTestError, local_script_runner
from streamlit.testing.v1.local_script_runner import LocalScriptRunner
from streamlit.util import calc_hash


def test_smoke():
    def script():
        import streamlit as st

        st.radio("radio", options=["a", "b", "c"], key="r")
        st.radio("default index", options=["a", "b", "c"], index=2)

    at = AppTest.from_function(script).run()
    assert at.radio
    assert at.radio[0].value == "a"
    assert at.radio(key="r").value == "a"
    assert at.radio.values == ["a", "c"]

    r = at.radio[0].set_value("b")
    assert r.index == 1
    assert r.value == "b"
    at = r.run()
    assert at.radio[0].value == "b"
    assert at.radio.values == ["b", "c"]


def test_each_run_closes_its_local_script_runner_event_loop(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Each AppTest.run() creates a LocalScriptRunner that owns and closes a fresh loop."""
    created_loops: list[asyncio.AbstractEventLoop] = []
    original_new_event_loop = asyncio.new_event_loop

    def track_new_event_loop() -> asyncio.AbstractEventLoop:
        loop = original_new_event_loop()
        created_loops.append(loop)
        return loop

    monkeypatch.setattr(asyncio, "new_event_loop", track_new_event_loop)

    at = AppTest.from_string(
        "import asyncio\nimport streamlit as st\nst.text(str(id(asyncio.get_event_loop())))"
    )
    at.run()
    assert len(at.exception) == 0
    first_loop_id = at.text[0].value
    at.run()
    assert len(at.exception) == 0
    second_loop_id = at.text[0].value

    assert len(created_loops) == 2
    assert created_loops[0] is not created_loops[1]
    assert all(loop.is_closed() for loop in created_loops)
    assert first_loop_id == str(id(created_loops[0]))
    assert second_loop_id == str(id(created_loops[1]))


def test_local_script_runner_closes_loop_when_initialization_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """LocalScriptRunner closes its loop after an ordinary initialization error."""
    created_loops: list[asyncio.AbstractEventLoop] = []
    original_new_event_loop = asyncio.new_event_loop
    initialization_error = RuntimeError("initialization failed")

    def track_new_event_loop() -> asyncio.AbstractEventLoop:
        loop = original_new_event_loop()
        created_loops.append(loop)
        return loop

    def fail_initialization(*_args: object, **_kwargs: object) -> None:
        raise initialization_error

    monkeypatch.setattr(asyncio, "new_event_loop", track_new_event_loop)
    monkeypatch.setattr(
        local_script_runner.ScriptRunner, "__init__", fail_initialization
    )

    try:
        with pytest.raises(RuntimeError) as exc_info:
            AppTest.from_string("pass").run()

        assert exc_info.value is initialization_error
        assert len(created_loops) == 1
        assert created_loops[0].is_closed()
    finally:
        for loop in created_loops:
            if not loop.is_closed():
                loop.close()


def test_local_script_runner_skips_orphan_cleanup_when_runtime_missing() -> None:
    """Orphan cleanup is skipped when no Runtime singleton exists.

    Without the gate, ``runtime.get_instance()`` raises ``RuntimeError`` on the
    script thread. AppTest itself installs a Runtime for the run; this covers
    the override when tests call ``_on_script_finished`` directly.
    """
    runner = MagicMock()
    runner._session_state = MagicMock()
    ctx = MagicMock()
    ctx.has_script_started = True
    ctx.shared.widget_ids_this_run.snapshot.return_value = frozenset()
    previous_runtime = Runtime._instance
    Runtime._instance = None
    try:
        with patch("streamlit.runtime.get_instance") as mock_get_instance:
            LocalScriptRunner._on_script_finished(
                runner,
                ctx,
                ScriptRunnerEvent.SCRIPT_STOPPED_WITH_SUCCESS,
                premature_stop=False,
                run_descriptor=RunDescriptor.create(),
            )
        mock_get_instance.assert_not_called()
    finally:
        Runtime._instance = previous_runtime


def test_from_file_str():
    script = AppTest.from_file("../test_data/widgets_script.py")
    script.run()


def test_from_file_path():
    script = AppTest.from_file(Path("../test_data/widgets_script.py"))
    script.run()


def test_from_file_resolves_relative_path_from_calling_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    """Verify relative paths resolve against the calling file, not the CWD."""
    cwd_script = tmp_path / "test_data/main.py"
    cwd_script.parent.mkdir()
    cwd_script.write_text(
        'import streamlit as st\nst.text("wrong main page")\n', encoding="utf-8"
    )
    monkeypatch.chdir(tmp_path)

    at = AppTest.from_file("test_data/main.py").run()

    assert at.text[0].value == "main page"


def test_from_file_raises_immediately_for_missing_script():
    """Verify from_file raises immediately when the script is missing."""
    missing_script = Path(__file__).parent / "test_data/missing.py"

    with pytest.raises(FileNotFoundError) as exc_info:
        AppTest.from_file("test_data/missing.py")

    assert str(missing_script.resolve()) in str(exc_info.value)


def test_get_query_params() -> None:
    """Query params set on AppTest are visible to the script as strings."""

    def script():
        import streamlit as st

        st.write(st.query_params)

    at = AppTest.from_function(script).run()
    assert at.json[0].value == "{}"
    at.query_params["foo"] = 5
    at.query_params["bar"] = "baz"
    at.run()
    assert at.json[0].value == '{"foo": "5", "bar": "baz"}'
    assert at.query_params["foo"] == "5"
    assert at.query_params["bar"] == "baz"


def test_set_query_params() -> None:
    """Single query param values set by the app stay str after .run()."""

    def script():
        import streamlit as st

        st.query_params["foo"] = "bar"

    at = AppTest.from_function(script).run()
    assert at.query_params["foo"] == "bar"


def test_query_params_round_trip() -> None:
    """AppTest preserves single, repeated, and blank query parameters across runs."""

    def script():
        import streamlit as st

        st.query_params["from_app"] = "bar"

    at = AppTest.from_function(script)
    at.query_params["x"] = "1"
    at.query_params["one"] = ["solo"]
    at.query_params["tags"] = ["a", "b"]
    at.query_params["empty"] = ""
    at.run()

    assert at.query_params["x"] == "1"
    assert at.query_params["one"] == "solo"
    assert at.query_params["tags"] == ["a", "b"]
    assert at.query_params["empty"] == ""
    assert at.query_params["from_app"] == "bar"

    # Second run re-encodes the collapsed dict; values must stay stable.
    at.run()
    assert at.query_params["x"] == "1"
    assert at.query_params["one"] == "solo"
    assert at.query_params["tags"] == ["a", "b"]
    assert at.query_params["empty"] == ""
    assert at.query_params["from_app"] == "bar"


def test_secrets():
    def script():
        import streamlit as st

        st.write(st.secrets["foo"])

    at = AppTest.from_function(script)
    at.secrets["foo"] = "bar"
    at.run()
    assert at.markdown[0].value == "bar"
    assert at.secrets["foo"] == "bar"


def test_user_and_context_defaults() -> None:
    """Without seeding, st.user has the default test email and st.context is unset."""

    def script() -> None:
        import streamlit as st

        st.text(repr(st.user.to_dict()))
        st.text(type(st.user.to_dict()).__name__)
        st.text(repr(st.context.timezone))
        st.text(repr(st.context.url))
        st.text(repr(st.context.theme.type))

    at = AppTest.from_function(script).run()
    assert at.user == {"email": "test@example.com"}
    assert at.context == {}
    assert [t.value for t in at.text] == [
        "{'email': 'test@example.com'}",
        "dict",
        "None",
        "None",
        "None",
    ]


def test_seeded_user() -> None:
    """st.user reflects ``AppTest.user``, including edits made to it between runs."""

    def script() -> None:
        import streamlit as st

        if st.user.is_logged_in:
            st.text(f"Hello, {st.user.name} <{st.user.email}>")
            st.text(st.user.tokens["id"])

    at = AppTest.from_function(script)
    at.user = {
        "is_logged_in": True,
        "name": "Ada",
        "email": "ada@example.com",
        "tokens": {"id": "id-token"},
    }
    at.run()
    assert not at.exception
    assert [t.value for t in at.text] == ["Hello, Ada <ada@example.com>", "id-token"]

    at.user["name"] = "Grace"
    at.run()
    assert at.text[0].value == "Hello, Grace <ada@example.com>"


def test_logout_leaves_seeded_user_logged_out() -> None:
    """After st.logout(), later runs read st.user as logged out."""

    def script() -> None:
        import streamlit as st

        if st.user.is_logged_in:
            st.text(f"Hello, {st.user.email}")
            if st.button("Log out"):
                st.logout()
        else:
            st.text("Logged out")

    seeded = {"is_logged_in": True, "email": "ada@example.com"}
    at = AppTest.from_function(script)
    at.user = seeded
    at.run()
    at.button[0].click().run()
    assert at.user == {"is_logged_in": False}
    assert seeded == {"is_logged_in": True, "email": "ada@example.com"}

    at.run()
    assert not at.exception
    assert [t.value for t in at.text] == ["Logged out"]


def test_logout_then_rerun_takes_logged_out_branch() -> None:
    """The run that calls st.logout() reads st.user as logged out, including after st.rerun()."""

    def script() -> None:
        import streamlit as st

        if st.user.is_logged_in:
            st.text(f"Hello, {st.user.email}")
            if st.button("Log out"):
                st.logout()
                st.rerun()
        else:
            st.text("Logged out")

    at = AppTest.from_function(script)
    at.user = {"is_logged_in": True, "email": "ada@example.com"}
    at.run()
    at.button[0].click().run()
    assert not at.exception
    assert [t.value for t in at.text] == ["Logged out"]
    assert at.user == {"is_logged_in": False}
    assert type(at.user) is dict


def test_logout_with_default_user_leaves_user_empty() -> None:
    """st.logout() without a seeded ``is_logged_in`` leaves ``AppTest.user`` empty."""
    at = AppTest.from_string("import streamlit as st\nst.logout()").run()
    assert at.user == {}


@pytest.mark.parametrize("attribute", ["user", "context"])
@pytest.mark.parametrize(
    ("value", "type_name"),
    [
        pytest.param(None, "NoneType", id="none"),
        pytest.param([("timezone", "UTC")], "list", id="list"),
    ],
)
def test_non_dict_seed_raises(attribute: str, value: object, type_name: str) -> None:
    """A non-dict ``AppTest.user`` or ``AppTest.context`` raises AppTestError before the script runs."""
    at = AppTest.from_string("import streamlit as st\nst.text('ran')")
    setattr(at, attribute, value)
    with pytest.raises(
        AppTestError, match=rf"AppTest.{attribute} must be a dict, not {type_name}"
    ):
        at.run()
    assert len(at.text) == 0
    assert Runtime._instance is None


def test_seeded_context_survives_internal_rerun() -> None:
    """The script reads ``AppTest.context`` from st.context, even after st.rerun()."""

    def script() -> None:
        import streamlit as st

        if "reran" not in st.session_state:
            st.session_state.reran = True
            st.rerun()
        st.text(repr(st.context.timezone))
        st.text(repr(st.context.timezone_offset))
        st.text(repr(st.context.locale))
        st.text(repr(st.context.url))
        st.text(repr(st.context.is_embedded))
        st.text(repr(st.context.theme.type))

    at = AppTest.from_function(script)
    at.context = {
        "timezone": "Europe/Berlin",
        "timezone_offset": -60,
        "locale": "de-DE",
        "url": "https://example.com/app",
        "is_embedded": True,
        "theme": "dark",
    }
    at.run()
    assert not at.exception
    assert [t.value for t in at.text] == [
        "'Europe/Berlin'",
        "-60",
        "'de-DE'",
        "'https://example.com/app'",
        "True",
        "'dark'",
    ]


def test_seeded_context_none_unsets_and_falsy_values_stay_set() -> None:
    """``None`` leaves an ``AppTest.context`` field unset; ``0`` and ``False`` stay set."""

    def script() -> None:
        import streamlit as st

        st.text(repr(st.context.timezone))
        st.text(repr(st.context.timezone_offset))
        st.text(repr(st.context.is_embedded))

    at = AppTest.from_function(script)
    at.context = {"timezone": None, "timezone_offset": 0, "is_embedded": False}
    at.run()
    assert [t.value for t in at.text] == ["None", "0", "False"]


@pytest.mark.parametrize(
    ("context", "match"),
    [
        pytest.param(
            {"headers": {"X-Test": "1"}},
            r"AppTest.context does not support 'headers'.*Supported keys: "
            r"'is_embedded', 'locale', 'theme', 'timezone', 'timezone_offset', 'url'",
            id="unknown_key",
        ),
        pytest.param(
            {"timezone_offset": "-60"},
            r"AppTest.context\['timezone_offset'\] must be int, not str",
            id="wrong_type",
        ),
        pytest.param(
            {"timezone_offset": True},
            r"AppTest.context\['timezone_offset'\] must be int, not bool",
            id="bool_for_int",
        ),
        pytest.param(
            {"timezone_offset": 2**31},
            r"AppTest.context\['timezone_offset'\] has an invalid value 2147483648",
            id="int32_overflow",
        ),
        pytest.param(
            {"theme": "Dark"},
            r"AppTest.context\['theme'\] must be 'light' or 'dark', not 'Dark'",
            id="unknown_theme",
        ),
    ],
)
def test_invalid_context_raises(context: dict[str, object], match: str) -> None:
    """Invalid ``AppTest.context`` entries raise AppTestError before the script runs."""
    at = AppTest.from_string("import streamlit as st\nst.text('ran')")
    at.context = context
    with pytest.raises(AppTestError, match=match):
        at.run()
    assert len(at.text) == 0
    assert Runtime._instance is None


def test_7636_regression():
    def repro():
        import streamlit as st

        st.container()

    at = AppTest.from_function(repro).run()

    repr(at)


def test_widget_added_removed():
    """
    Test that the value of a widget persists, disappears, and resets
    appropriately, as the widget is added and removed from the script execution.
    """

    def script():
        import streamlit as st

        cb = st.radio("radio emulating a checkbox", options=["off", "on"], key="cb")
        if cb == "on":
            st.radio("radio", options=["a", "b", "c"], key="conditional")

    at = AppTest.from_function(script).run()
    assert len(at.radio) == 1
    with pytest.raises(KeyError):
        at.radio(key="conditional")

    at.radio(key="cb").set_value("on").run()
    assert len(at.radio) == 2
    assert at.radio(key="conditional").value == "a"

    at.radio(key="conditional").set_value("c").run()
    assert len(at.radio) == 2
    assert at.radio(key="conditional").value == "c"

    at.radio(key="cb").set_value("off").run()
    assert len(at.radio) == 1
    with pytest.raises(KeyError):
        at.radio(key="conditional")

    at.radio(key="cb").set_value("on").run()
    assert len(at.radio) == 2
    assert at.radio(key="conditional").value == "a"


def test_query_narrowing():
    def script():
        import streamlit as st

        st.text("1")
        with st.expander("open"):
            st.text("2")
            st.text("3")
        st.text("4")

    at = AppTest.from_function(script).run()
    assert at.text.len == 4
    # querying elements via a block only returns the elements in that block
    assert at.expander[0].text.len == 2


def test_out_of_order_blocks() -> None:
    # Regression test for #7711
    def script():
        import streamlit as st

        container = st.container()
        with container:
            st.markdown("BarFoo")

            def button_one_clicked(cont):
                cont.info("Hi!")
                cont.markdown("FooBar")

            st.button("one", on_click=button_one_clicked, args=[container])

    at = AppTest.from_function(script).run()

    at.button[0].click().run()

    assert at.markdown.len == 2
    assert at.info[0].value == "Hi!"
    # The callback writes to the container from the previous run, past the
    # position of "BarFoo", so its output follows what the script body
    # writes.
    assert at.markdown.values == ["BarFoo", "FooBar"]


def test_from_function_kwargs():
    def script(foo, baz):
        import streamlit as st

        st.text(foo)
        st.text(baz)
        return foo

    at = AppTest.from_function(script, args=("bar",), kwargs={"baz": "baz"}).run()
    assert at.text.values == ["bar", "baz"]


def test_trigger_recursion():
    # Regression test for #7768
    def code():
        import time

        import streamlit as st

        if st.button(label="Submit"):
            time.sleep(1)
            st.rerun()

    at = AppTest.from_function(code).run()
    # The script run should finish instead of recurring and timing out
    at.button[0].click().run()


def test_switch_page_uses_paths_relative_to_main_script():
    """Verify page paths are resolved relative to the main script."""
    at = AppTest.from_file("test_data/main.py").run()
    assert at.text[0].value == "main page"

    at.switch_page("pages/page1.py").run()
    assert at.text[0].value == "page 1"

    invalid_page_path = "test_data/pages/page1.py"
    with pytest.raises(ValueError, match="relative to the main script") as exc_info:
        at.switch_page(invalid_page_path)

    expected_path = (Path(__file__).parent / "test_data" / invalid_page_path).resolve()
    assert str(expected_path) in str(exc_info.value)


def test_switch_page_preserves_main_script_for_page_links(tmp_path: Path):
    """Verify switched pages resolve page links from the main script."""
    main_script = tmp_path / "main.py"
    page_script = tmp_path / "pages/register.py"
    page_script.parent.mkdir()
    main_script.write_text(
        'import streamlit as st\nst.page_link("pages/register.py", label="Register")\n',
        encoding="utf-8",
    )
    page_script.write_text(
        'import streamlit as st\nst.page_link("main.py", label="Main")\n'
        'st.text("register page")\n',
        encoding="utf-8",
    )

    at = AppTest.from_file(main_script).run()
    at.switch_page("pages/register.py").run()

    assert not at.exception
    assert at.text[0].value == "register page"


def test_switch_page_widgets():
    at = AppTest.from_file("test_data/main.py").run()
    at.slider[0].set_value(5).run()
    assert at.slider[0].value == 5

    at.switch_page("pages/page1.py").run()
    assert not at.slider
    at.switch_page("main.py").run()
    assert at.slider[0].value == 0


@pytest.mark.parametrize(
    ("persist_clause", "kept_while_hidden", "value_after_show"),
    [
        (', persist_state="page"', True, "SKU-42"),
        (', persist_state="session"', True, "SKU-42"),
        ("", False, ""),
    ],
)
def test_page_persist_same_page_hide_show(
    persist_clause: str, kept_while_hidden: bool, value_after_show: str
) -> None:
    """A keyed text input keeps or drops its value when hidden and shown on the same page.

    The result follows persist_state.
    """
    script = (
        "import streamlit as st\n"
        'if st.toggle("Show", key="show"):\n'
        f'    st.text_input("SKU", key="sku"{persist_clause})\n'
    )
    at = AppTest.from_string(script).run()
    at.toggle[0].set_value(True).run()
    at.text_input[0].set_value("SKU-42").run()
    at.toggle[0].set_value(False).run()
    if kept_while_hidden:
        assert at.session_state["sku"] == "SKU-42"
    else:
        assert "sku" not in at.session_state
    at.toggle[0].set_value(True).run()
    assert at.text_input[0].value == value_after_show


def test_switch_page_clears_page_persist_keeps_session(tmp_path: Path) -> None:
    """switch_page drops page persistence and keeps session persistence."""
    main_script = tmp_path / "main.py"
    other_page = tmp_path / "pages" / "other.py"
    other_page.parent.mkdir()
    main_script.write_text(
        "import streamlit as st\n"
        'st.text_input("Page", key="page_sku", persist_state="page")\n'
        'st.text_input("Session", key="session_sku", persist_state="session")\n',
        encoding="utf-8",
    )
    other_page.write_text(
        'import streamlit as st\nst.text("other")\n',
        encoding="utf-8",
    )

    at = AppTest.from_file(main_script).run()
    at.text_input(key="page_sku").set_value("SKU-42")
    at.text_input(key="session_sku").set_value("SESS-9")
    at.run()
    at.switch_page("pages/other.py").run()
    assert at.text[0].value == "other"
    assert "page_sku" not in at.session_state
    assert at.session_state["session_sku"] == "SESS-9"

    at.switch_page("main.py").run()
    assert at.text_input(key="page_sku").value == ""
    assert at.text_input(key="session_sku").value == "SESS-9"


def test_keyed_tabs_on_change_rerun_survives_child_run() -> None:
    """A keyed tab with on_change='rerun' stays selected after a child widget run."""
    at = AppTest.from_string(
        "import streamlit as st\n"
        'a, b = st.tabs(["A", "B"], key="section", on_change="rerun")\n'
        "if b.open:\n"
        '    st.text_input("Note", key="note")\n'
    ).run()
    assert len(at.text_input) == 0

    at.session_state["section"] = "B"
    at.run()
    at.text_input[0].set_value("kept").run()
    assert at.session_state["section"] == "B"
    assert at.get_by_key("section").proto.tab_container.default_tab_index == 1
    assert at.text_input[0].value == "kept"


def test_page_persist_pages_directory_same_page_hide_show(tmp_path: Path) -> None:
    """A pages/ app keeps page persistence across a same-page hide and show."""
    app_script = tmp_path / "app.py"
    other_page = tmp_path / "pages" / "other.py"
    other_page.parent.mkdir()
    app_script.write_text(
        "import streamlit as st\n"
        'if st.toggle("Show", key="show"):\n'
        '    st.text_input("SKU", key="sku", persist_state="page")\n',
        encoding="utf-8",
    )
    other_page.write_text(
        'import streamlit as st\nst.text("other")\n',
        encoding="utf-8",
    )

    at = AppTest.from_file(app_script).run()
    at.toggle[0].set_value(True).run()
    at.text_input[0].set_value("SKU-42").run()
    at.toggle[0].set_value(False).run()
    assert at.session_state["sku"] == "SKU-42"
    at.toggle[0].set_value(True).run()
    assert at.text_input[0].value == "SKU-42"


def test_keyed_tabs_on_change_rerun_survives_child_run_in_navigation() -> None:
    """A keyed tab inside st.navigation stays selected after a child widget run."""

    def script():
        import streamlit as st

        def home():
            b = st.tabs(["A", "B"], key="section", on_change="rerun")[1]
            if b.open:
                st.text_input("Note", key="note")

        st.navigation([st.Page(home, title="Home")]).run()

    at = AppTest.from_function(script).run()
    assert len(at.text_input) == 0

    at.session_state["section"] = "B"
    at.run()
    at.text_input[0].set_value("kept").run()
    assert at.session_state["section"] == "B"
    assert at.get_by_key("section").proto.tab_container.default_tab_index == 1
    assert at.text_input[0].value == "kept"


def test_keyed_tabs_on_change_rerun_survives_child_run_in_pages_directory(
    tmp_path: Path,
) -> None:
    """A keyed tab in a pages/ app stays selected after a child widget run."""
    app_script = tmp_path / "app.py"
    other_page = tmp_path / "pages" / "other.py"
    other_page.parent.mkdir()
    app_script.write_text(
        "import streamlit as st\n"
        'a, b = st.tabs(["A", "B"], key="section", on_change="rerun")\n'
        "if b.open:\n"
        '    st.text_input("Note", key="note")\n',
        encoding="utf-8",
    )
    other_page.write_text(
        'import streamlit as st\nst.text("other")\n',
        encoding="utf-8",
    )

    at = AppTest.from_file(app_script).run()
    assert len(at.text_input) == 0

    at.session_state["section"] = "B"
    at.run()
    at.text_input[0].set_value("kept").run()
    assert at.session_state["section"] == "B"
    assert at.get_by_key("section").proto.tab_container.default_tab_index == 1
    assert at.text_input[0].value == "kept"


def test_page_persist_before_navigation_same_page_hide_show() -> None:
    """A page-scoped input before st.navigation keeps its value when hidden and shown."""

    def script():
        import streamlit as st

        def home():
            st.text("home")

        if st.toggle("Show", key="show"):
            st.text_input("SKU", key="sku", persist_state="page")

        st.navigation([st.Page(home, title="Home")]).run()

    at = AppTest.from_function(script).run()
    at.toggle[0].set_value(True).run()
    at.text_input[0].set_value("SKU-42").run()
    at.toggle[0].set_value(False).run()
    assert at.session_state["sku"] == "SKU-42"
    at.toggle[0].set_value(True).run()
    assert at.text_input[0].value == "SKU-42"


def test_navigation_with_callable_pages():
    """Test st.navigation renders callable pages correctly.

    Regression test for https://github.com/streamlit/streamlit/issues/9446
    """

    def script():
        import streamlit as st

        def page1():
            st.title("Page 1 Title")
            st.write("Content from page 1")

        def page2():
            st.title("Page 2 Title")
            st.write("Content from page 2")

        st.write("Header from main app")
        pg = st.navigation(
            [
                st.Page(page1, title="Page 1"),
                st.Page(page2, title="Page 2"),
            ]
        )
        pg.run()

    at = AppTest.from_function(script).run()

    assert at.title[0].value == "Page 1 Title"
    assert "Header from main app" in at.markdown.values
    assert "Content from page 1" in at.markdown.values


def test_v2_custom_component():
    """Test AppTest can run apps that use st.components.v2 custom components.

    Regression test for https://github.com/streamlit/streamlit/issues/14274
    """

    def script():
        import streamlit as st
        from streamlit.components.v2 import component

        _my_component = component(
            "my_test_component",
            html='<div id="root">hello</div>',
        )

        st.title("Test")
        _my_component(key="test", data={"text": "hello"})

    at = AppTest.from_function(script).run()
    assert not at.exception, [e.message for e in at.exception]
    assert at.title[0].value == "Test"


def test_navigation_resets_pages_manager_state():
    """Test AppTest resets PagesManager.uses_pages_directory before running.

    Regression test for https://github.com/streamlit/streamlit/issues/9446
    """

    original_value = PagesManager.uses_pages_directory
    PagesManager.uses_pages_directory = True

    try:

        def script():
            import streamlit as st

            def page1():
                st.title("Navigation Page")
                st.write("Page content")

            pg = st.navigation([st.Page(page1, title="Page 1")])
            pg.run()

        at = AppTest.from_function(script).run()

        assert at.title[0].value == "Navigation Page"
        assert "Page content" in at.markdown.values
    finally:
        PagesManager.uses_pages_directory = original_value


def test_dynamic_widget_does_not_duplicate_on_rerun() -> None:
    """Dynamically adding an element before an existing widget should not
    leave stale widgets in the AppTest tree after a rerun.

    Regression test for https://github.com/streamlit/streamlit/issues/12566
    """

    def script():
        import streamlit as st

        if "_string_value" not in st.session_state:
            st.session_state._string_value = "string1"

        if st.session_state.get("_bool_value", False):
            with st.container(key="k_container"):
                st.html("<style>color: red;</style>")

        with st.container():
            st.text_input("Text", value=st.session_state._string_value)

            if st.button("Button", key="k_button"):
                st.session_state._string_value = "string2"
                st.session_state._bool_value = True
                st.rerun()

    at = AppTest.from_function(script).run()
    assert len(at.text_input) == 1
    assert at.text_input[0].value == "string1"

    at = at.button(key="k_button").click().run()
    assert len(at.text_input) == 1
    assert at.text_input[0].value == "string2"

    # A subsequent run with no interaction should not raise KeyError from
    # stale widget ids left over in the previous run's tree.
    at = at.run()
    assert len(at.text_input) == 1
    assert at.text_input[0].value == "string2"


def test_removed_widget_does_not_persist_on_rerun() -> None:
    """A widget removed during a rerun should not remain in the AppTest tree.

    Regression test for https://github.com/streamlit/streamlit/issues/9128
    """

    def script():
        import streamlit as st

        if "started" not in st.session_state:
            st.session_state.started = False

        if not st.session_state.started:
            with st.status("Starting", expanded=True) as status:
                question_1 = status.text_input("Start", key="question_1")

                if len(question_1) > 5:
                    st.write("ok: started")
                    st.session_state.started = True
                    st.rerun()
        else:
            st.status("Started", state="complete", expanded=False)

            with st.status("Question 2", expanded=True) as status:
                question_2 = status.text_input("Question 2", key="question_2")

                if len(question_2) > 5:
                    st.write("ok: stopping")
                    st.stop()

    at = AppTest.from_function(script).run()
    assert at.session_state.started is False
    assert len(at.text_input) == 1
    assert at.text_input[0].key == "question_1"

    at = at.text_input(key="question_1").set_value("aaaaaa").run()
    assert at.session_state.started is True
    assert len(at.text_input) == 1
    with pytest.raises(KeyError):
        at.text_input(key="question_1")
    assert at.text_input[0].key == "question_2"

    at = at.text_input(key="question_2").set_value("bbbbbb").run()
    assert len(at.text_input) == 1
    assert at.text_input(key="question_2").value == "bbbbbb"


def test_sidebar_widgets_removed_when_not_rendered() -> None:
    """Widgets omitted on a rerun must leave the sidebar tree.

    Regression test for https://github.com/streamlit/streamlit/issues/9814
    """

    def script():
        import streamlit as st

        st.session_state.setdefault("logged_in", False)
        if st.session_state.logged_in:
            if st.sidebar.button("Logout"):
                st.session_state.logged_in = False
                st.rerun()
        elif st.button("Login"):
            st.session_state.logged_in = True
            st.rerun()

    at = AppTest.from_function(script).run()
    assert len(at.sidebar.button) == 0
    assert len(at.button) == 1

    at = at.button[0].click().run()
    assert (len(at.button), len(at.sidebar.button)) == (1, 1)

    at = at.sidebar.button[0].click().run()
    assert (len(at.button), len(at.sidebar.button)) == (1, 0)


def test_run_tolerates_unimplemented_elements() -> None:
    """Apps that use unimplemented commands must still run and stay inspectable."""

    def script():
        import streamlit as st

        st.progress(40, text="halfway")
        st.html("<b>hi</b>")
        st.balloons()
        st.page_link("https://example.com", label="Example")
        st.title("still works")

    at = AppTest.from_function(script).run()
    assert not at.exception
    assert at.title[0].value == "still works"
    assert len(at.get("progress")) == 1
    assert at.get("progress")[0].value == 40
    assert at.get("html")[0].value == "<b>hi</b>"
    assert at.get("page_link")[0].value == "Example"


def test_unimplemented_id_bearing_element_exposes_key_and_value() -> None:
    """Unknown elements with IDs expose their key and Session State value."""

    def script():
        import streamlit as st

        st.plotly_chart(
            {"data": [{"x": [1], "y": [2], "type": "scatter"}]},
            key="chart",
            on_select="rerun",
        )

    at = AppTest.from_function(script).run()
    chart = at.get("plotly_chart")[0]
    assert chart.key == "chart"
    assert chart.value == {
        "selection": {"points": [], "point_indices": [], "box": [], "lasso": []}
    }


def test_switch_page_respects_custom_url_path(tmp_path: Path) -> None:
    """switch_page must use the navigation page hash, not the filename slug.

    Regression test for https://github.com/streamlit/streamlit/issues/16611
    """
    (tmp_path / "home.py").write_text(
        'import streamlit as st\nst.text("home page")\n', encoding="utf-8"
    )
    (tmp_path / "other.py").write_text(
        'import streamlit as st\nst.text("other page")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "pg = st.navigation([\n"
        "    st.Page('home.py', title='Home'),\n"
        "    st.Page('other.py', title='Other', url_path='custom'),\n"
        "])\n"
        "pg.run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    assert at.text[0].value == "home page"

    at.switch_page("other.py").run()
    assert not at.exception
    assert at.text[0].value == "other page"


def test_switch_page_prefers_filename_url_for_duplicate_script(
    tmp_path: Path,
) -> None:
    """A file registered twice resolves to the URL matching its filename."""
    (tmp_path / "home.py").write_text(
        'import streamlit as st\nst.text("home page")\n', encoding="utf-8"
    )
    (tmp_path / "shared.py").write_text(
        'import streamlit as st\nst.text("shared page")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "pg = st.navigation([\n"
        "    st.Page('home.py', title='Home'),\n"
        "    st.Page('shared.py', title='Alternate', url_path='alternate'),\n"
        "    st.Page('shared.py', title='Shared', url_path='shared'),\n"
        "])\n"
        "pg.run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    at.switch_page("shared.py")
    assert at._page_hash == calc_hash("shared")
    at.run()
    assert at.text[0].value == "shared page"


def test_switch_page_unknown_navigation_page_raises(tmp_path: Path) -> None:
    """Unknown navigation files must raise instead of opening the default page."""
    (tmp_path / "home.py").write_text(
        'import streamlit as st\nst.text("home page")\n', encoding="utf-8"
    )
    (tmp_path / "orphan.py").write_text(
        'import streamlit as st\nst.text("orphan page")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "pg = st.navigation([st.Page('home.py', title='Home')])\n"
        "pg.run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    with pytest.raises(ValueError, match="after updating the state"):
        at.switch_page("orphan.py")


def test_switch_page_rejects_unregistered_file_in_callable_navigation(
    tmp_path: Path,
) -> None:
    """Callable-only navigation must not silently open the default page."""
    (tmp_path / "orphan.py").write_text(
        'import streamlit as st\nst.text("orphan page")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "def home():\n"
        "    st.text('home page')\n"
        "pg = st.navigation([st.Page(home, title='Home')])\n"
        "pg.run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    assert at.text[0].value == "home page"
    with pytest.raises(ValueError, match="navigation page"):
        at.switch_page("orphan.py")


def test_switch_page_does_not_match_callable_url_path_slug(tmp_path: Path) -> None:
    """A file slug must not steal a callable page that hashes the same url_path."""
    (tmp_path / "settings.py").write_text(
        'import streamlit as st\nst.text("file settings")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "def home():\n"
        "    st.text('home page')\n"
        "def settings():\n"
        "    st.text('callable settings')\n"
        "pg = st.navigation([\n"
        "    st.Page(home, title='Home'),\n"
        "    st.Page(settings, title='Settings'),\n"
        "])\n"
        "pg.run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    assert at.text[0].value == "home page"
    with pytest.raises(ValueError, match="navigation page"):
        at.switch_page("settings.py")


def test_switch_page_keeps_navigation_registry_after_failed_run(
    tmp_path: Path,
) -> None:
    """A run that fails before st.navigation must not erase the last registry."""
    (tmp_path / "orphan.py").write_text(
        'import streamlit as st\nst.text("orphan page")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "if st.session_state.get('fail'):\n"
        "    raise RuntimeError('boom')\n"
        "def home():\n"
        "    st.text('home page')\n"
        "pg = st.navigation([st.Page(home, title='Home')])\n"
        "pg.run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    assert at.text[0].value == "home page"
    at.session_state["fail"] = True
    at.run()
    assert at.exception
    with pytest.raises(ValueError, match="navigation page"):
        at.switch_page("orphan.py")


def test_switch_page_drops_registry_when_navigation_is_skipped(
    tmp_path: Path,
) -> None:
    """A successful run that skips st.navigation must not keep the old pages."""
    (tmp_path / "orphan.py").write_text(
        'import streamlit as st\nst.text("orphan page")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "if st.session_state.get('plain'):\n"
        "    st.text('plain page')\n"
        "else:\n"
        "    def home():\n"
        "        st.text('home page')\n"
        "    pg = st.navigation([st.Page(home, title='Home')])\n"
        "    pg.run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    assert at.text[0].value == "home page"
    at.session_state["plain"] = True
    at.run()
    assert at.text[0].value == "plain page"
    at.switch_page("orphan.py")
    assert at._page_hash == calc_hash("orphan")


def test_switch_page_drops_registry_after_rendered_exception(
    tmp_path: Path,
) -> None:
    """A successful st.exception run must not keep the old navigation pages."""
    (tmp_path / "orphan.py").write_text(
        'import streamlit as st\nst.text("orphan page")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "if st.session_state.get('show_exception'):\n"
        "    st.exception(RuntimeError('displayed'))\n"
        "else:\n"
        "    def home():\n"
        "        st.text('home page')\n"
        "    pg = st.navigation([st.Page(home, title='Home')])\n"
        "    pg.run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    assert at.text[0].value == "home page"
    at.session_state["show_exception"] = True
    at.run()
    assert at.exception[0].message == "displayed"
    at.switch_page("orphan.py")
    assert at._page_hash == calc_hash("orphan")


def test_keyed_fragment_rerun_button_before_fragment() -> None:
    """Fragment key registered in a previous run is resolvable when a callback fires
    before the fragment re-registers itself in the current run.

    This is the critical ordering: the button appears before the fragment in the
    script, so the button's ``on_click`` callback fires (via ``on_script_will_rerun``)
    before the fragment has had a chance to register its key in the fresh run.
    Without persisting ``MemoryFragmentStorage`` across ``AppTest.run()`` calls,
    ``st.rerun("key")`` would raise "No fragment found for target 'key'".
    """

    def script() -> None:
        import streamlit as st

        # Button is BEFORE the fragment: its on_click fires before the fragment
        # registers, so the key must be found in the storage from the prior run.
        st.button("Refresh fragment", on_click=lambda: st.rerun("counter"))

        @st.fragment(key="counter")
        def counter_fragment() -> None:
            n = st.session_state.get("frag_count", 0)
            st.session_state["frag_count"] = n + 1
            st.text(f"fragment ran {n + 1} time(s)")

        counter_fragment()

    at = AppTest.from_function(script).run()
    assert not at.exception
    assert at.text[0].value == "fragment ran 1 time(s)"

    at.button[0].click().run()
    assert not at.exception, at.exception
    assert at.text[0].value == "fragment ran 2 time(s)"


def _review_dialog_script() -> None:
    import streamlit as st

    st.session_state.setdefault("decision", None)
    st.session_state.setdefault("main_runs", 0)
    st.session_state.main_runs += 1

    @st.dialog("Review")
    def review() -> None:
        with st.form("review_form"):
            note = st.text_input("Note", key="note")
            approve = st.form_submit_button("Approve", key="approve")
            reject = st.form_submit_button("Reject", key="reject")
        if approve or reject:
            st.session_state.decision = ("approve" if approve else "reject", note)
            st.rerun()
        if st.button("Ping", key="ping"):
            st.text("pong")

    st.title("Main")
    if st.button("Open", key="open"):
        review()
    st.text_input("Outside", key="outside")
    st.text(f"decision={st.session_state.decision}")


def test_dialog_form_submit_reruns_dialog_as_fragment() -> None:
    """Submitting a form in a dialog reruns the dialog, not the closed opener."""
    at = AppTest.from_function(_review_dialog_script).run()
    at.button(key="open").click().run()

    at.text_input(key="note").input("lgtm")
    at.button(key="approve").click().run()

    assert not at.exception
    assert at.session_state.decision == ("approve", "lgtm")
    # Open run, then the full rerun that st.rerun() requests. The dialog run
    # itself doesn't rerun the main script.
    assert at.session_state.main_runs == 3
    assert at.text[0].value == "decision=('approve', 'lgtm')"
    # The full rerun dropped the dialog the previous run rendered.
    assert [b.label for b in at.button] == ["Open"]


def test_dialog_rerun_keeps_dialog_and_page() -> None:
    """A dialog run redraws the dialog and keeps elements outside it."""
    at = AppTest.from_function(_review_dialog_script).run()
    at.text_input(key="outside").input("kept").run()
    at.button(key="open").click().run()

    at.button(key="ping").click().run()

    assert at.session_state.main_runs == 3
    assert [b.label for b in at.button] == ["Open", "Approve", "Reject", "Ping"]
    assert at.text.values == ["decision=None", "pong"]
    assert at.title[0].value == "Main"
    assert at.text_input(key="outside").value == "kept"


def test_change_inside_and_outside_dialog_reruns_whole_app() -> None:
    """Changes inside and outside a dialog take a full rerun, which closes it."""
    at = AppTest.from_function(_review_dialog_script).run()
    at.button(key="open").click().run()

    at.text_input(key="outside").input("outside")
    at.button(key="ping").click().run()

    assert at.session_state.main_runs == 3
    assert [b.label for b in at.button] == ["Open"]


def test_widget_in_fragment_reruns_only_fragment() -> None:
    """A fragment run updates the fragment in place and keeps the page around it."""

    def script() -> None:
        import streamlit as st

        st.session_state.setdefault("main_runs", 0)
        st.session_state.main_runs += 1
        st.text("header")

        @st.fragment
        def details() -> None:
            if st.checkbox("Show details"):
                st.text("details")
            st.text("fragment end")

        details()
        st.text("footer")

    at = AppTest.from_function(script).run()

    at.checkbox[0].check().run()
    assert at.session_state.main_runs == 1
    assert at.text.values == ["header", "details", "fragment end", "footer"]

    at.checkbox[0].uncheck().run()
    assert at.session_state.main_runs == 1
    assert at.text.values == ["header", "fragment end", "footer"]

    # Without a staged interaction, run() reruns the whole app.
    at.run()
    assert at.session_state.main_runs == 2


def test_unregistered_fragment_falls_back_to_full_rerun() -> None:
    """A fragment the session no longer holds reruns the whole app instead."""

    def script() -> None:
        import streamlit as st

        st.session_state.setdefault("main_runs", 0)
        st.session_state.main_runs += 1

        @st.fragment
        def frag() -> None:
            st.button("Inside")

        frag()

    at = AppTest.from_function(script).run()
    at._fragment_storage.clear()

    at.button[0].click().run()

    assert not at.exception
    assert at.session_state.main_runs == 2
    assert len(at.button) == 1


def test_switch_page_after_fragment_run(tmp_path: Path) -> None:
    """A fragment run keeps the navigation registry that switch_page() resolves."""
    (tmp_path / "home.py").write_text(
        "import streamlit as st\n"
        "@st.fragment\n"
        "def frag():\n"
        "    st.button('Inside', key='inside')\n"
        "frag()\n"
        "st.text('home page')\n",
        encoding="utf-8",
    )
    (tmp_path / "other.py").write_text(
        'import streamlit as st\nst.text("other page")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "pg = st.navigation(\n"
        "    [st.Page('home.py'), st.Page('other.py', url_path='elsewhere')]\n"
        ")\n"
        "pg.run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    at.button(key="inside").click().run()
    assert at.text.values == ["home page"]

    # The staged click is ignored: switching pages reruns the whole app.
    at.button(key="inside").click()
    at.switch_page("other.py").run()

    assert at.text.values == ["other page"]


def test_switch_page_by_path_from_fragment(tmp_path: Path) -> None:
    """Page paths used inside a fragment resolve during a fragment run."""
    (tmp_path / "home.py").write_text(
        "import streamlit as st\n"
        "@st.fragment\n"
        "def frag():\n"
        "    st.page_link('other.py')\n"
        "    st.checkbox('Refresh', key='refresh')\n"
        "    if st.button('Go', key='go'):\n"
        "        st.switch_page('other.py')\n"
        "frag()\n",
        encoding="utf-8",
    )
    (tmp_path / "other.py").write_text(
        'import streamlit as st\nst.text("other page")\n', encoding="utf-8"
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "st.navigation([st.Page('home.py'), st.Page('other.py')]).run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    at.checkbox(key="refresh").check().run()
    assert not at.exception

    at.button(key="go").click().run()

    assert not at.exception
    assert at.text.values == ["other page"]


def test_fragment_run_after_redirecting_page_switch(tmp_path: Path) -> None:
    """A page reached through an in-script switch_page() still gets fragment runs."""
    (tmp_path / "home.py").write_text(
        'import streamlit as st\nst.text("home page")\n', encoding="utf-8"
    )
    (tmp_path / "redirect.py").write_text(
        "import streamlit as st\nst.switch_page('target.py')\n", encoding="utf-8"
    )
    (tmp_path / "target.py").write_text(
        "import streamlit as st\n"
        "st.session_state.setdefault('target_runs', 0)\n"
        "st.session_state.target_runs += 1\n"
        "@st.fragment\n"
        "def frag():\n"
        "    st.button('Inside', key='inside')\n"
        "frag()\n",
        encoding="utf-8",
    )
    (tmp_path / "app.py").write_text(
        "import streamlit as st\n"
        "st.navigation(\n"
        "    [st.Page('home.py'), st.Page('redirect.py'), st.Page('target.py')]\n"
        ").run()\n",
        encoding="utf-8",
    )

    at = AppTest.from_file(tmp_path / "app.py").run()
    at.switch_page("redirect.py").run()
    assert at.session_state.target_runs == 1

    at.button(key="inside").click().run()

    assert at.session_state.target_runs == 1
    assert len(at.button) == 1


def test_outer_fragment_run_drops_stale_nested_fragment_output() -> None:
    """An outer fragment run removes what its nested fragment no longer renders."""

    def script() -> None:
        import streamlit as st

        @st.fragment
        def inner(count: int) -> None:
            for i in range(count):
                st.text(f"inner {i}")
            st.button("Inner", key="inner")

        @st.fragment
        def outer() -> None:
            many = st.checkbox("Many", value=True, key="many")
            inner(3 if many else 1)

        outer()

    at = AppTest.from_function(script).run()
    at.checkbox(key="many").uncheck().run()

    assert at.text.values == ["inner 0"]
    assert len(at.button) == 1


def test_fragment_run_drops_previous_toasts() -> None:
    """A toast from an earlier run is not shown again after a fragment run."""

    def script() -> None:
        import streamlit as st

        @st.fragment
        def notify() -> None:
            if st.button("Notify"):
                st.toast("saved")

        @st.fragment
        def other() -> None:
            st.checkbox("Other")

        notify()
        other()

    at = AppTest.from_function(script).run()
    at.button[0].click().run()
    assert at.toast.values == ["saved"]

    at.checkbox[0].check().run()

    assert not at.toast


def test_unsubmitted_form_outside_fragment_keeps_fragment_run() -> None:
    """A widget staged in an unsubmitted form doesn't widen a fragment run."""

    def script() -> None:
        import streamlit as st

        st.session_state.setdefault("main_runs", 0)
        st.session_state.main_runs += 1
        with st.form("outside"):
            st.text_input("Draft", key="draft")
            st.form_submit_button("Save")

        @st.fragment
        def frag() -> None:
            st.button("Inside", key="inside")

        frag()

    at = AppTest.from_function(script).run()
    at.text_input(key="draft").input("pending")
    at.button(key="inside").click().run()

    assert at.session_state.main_runs == 1


def test_ignored_widget_outside_fragment_keeps_fragment_run() -> None:
    """A widget with on_change="ignore" doesn't widen a fragment run."""

    def script() -> None:
        import streamlit as st

        st.session_state.setdefault("main_runs", 0)
        st.session_state.main_runs += 1
        st.text_input("Note", key="note", on_change="ignore")

        @st.fragment
        def frag() -> None:
            st.button("Inside", key="inside")

        frag()

    at = AppTest.from_function(script).run()
    at.text_input(key="note").input("later")
    at.button(key="inside").click().run()

    assert at.session_state.main_runs == 1
    assert at.session_state.note == "later"


def test_file_only_chat_submit_reruns_dialog() -> None:
    """Files staged on a chat input inside a dialog rerun only the dialog."""

    def script() -> None:
        import streamlit as st

        st.session_state.setdefault("main_runs", 0)
        st.session_state.main_runs += 1

        @st.dialog("Chat")
        def chat() -> None:
            submitted = st.chat_input("Ask", accept_file=True, key="ask")
            if submitted:
                st.text(f"files={[f.name for f in submitted.files]}")

        if st.button("Open", key="open"):
            chat()

    at = AppTest.from_function(script).run()
    at.button(key="open").click().run()
    at.chat_input(key="ask").upload("notes.txt", b"hi", "text/plain").run()

    assert at.session_state.main_runs == 2
    assert at.text.values == ["files=['notes.txt']"]


def test_interactions_in_two_fragments_rerun_whole_app() -> None:
    """Interactions staged in two fragments take a full rerun."""

    def script() -> None:
        import streamlit as st

        st.session_state.setdefault("main_runs", 0)
        st.session_state.main_runs += 1

        @st.fragment
        def first() -> None:
            st.checkbox("First")

        @st.fragment
        def second() -> None:
            st.checkbox("Second")

        first()
        second()

    at = AppTest.from_function(script).run()
    at.checkbox[0].check()
    at.checkbox[1].check().run()

    assert at.session_state.main_runs == 2
    assert [c.value for c in at.checkbox] == [True, True]


def _stop_in_callback_script() -> None:
    import streamlit as st

    st.session_state.setdefault("main_runs", 0)
    st.session_state.main_runs += 1

    @st.dialog("Details")
    def details() -> None:
        st.text("dialog body")
        st.button("Ping", key="ping")

    def count_and_stop() -> None:
        st.session_state.clicks = st.session_state.get("clicks", 0) + 1
        st.stop()

    def open_and_stop() -> None:
        details()
        st.stop()

    st.title("Main")
    st.button("Count", key="count", on_click=count_and_stop)
    st.button("Open", key="open", on_click=open_and_stop)

    @st.fragment
    def counter() -> None:
        st.text(f"main_runs={st.session_state.main_runs}")
        st.button("Fragment count", key="fragment_count", on_click=count_and_stop)

    counter()


def test_stop_in_callback_keeps_page_without_rerun() -> None:
    """st.stop() in a callback runs it without rerunning the script or a fragment."""
    at = AppTest.from_function(_stop_in_callback_script).run()

    at.button(key="count").click().run()

    assert at.session_state.clicks == 1
    assert at.session_state.main_runs == 1
    assert at.title[0].value == "Main"
    assert [b.label for b in at.button] == ["Count", "Open", "Fragment count"]

    at.button(key="fragment_count").click().run()

    assert at.session_state.clicks == 2
    assert at.text.values == ["main_runs=1"]


def test_stop_in_callback_shows_dialog_over_kept_page() -> None:
    """A dialog that a stopping callback opens shows over the kept page."""
    at = AppTest.from_function(_stop_in_callback_script).run()
    at.button(key="open").click().run()

    assert at.text.values == ["main_runs=1", "dialog body"]

    at.button(key="ping").click().run()

    assert at.session_state.main_runs == 1
    assert at.title[0].value == "Main"
    assert at.text.values == ["main_runs=1", "dialog body"]


def _stop_in_callback_redraw_script() -> None:
    import streamlit as st

    @st.dialog("Row")
    def row_details(row: int) -> None:
        st.text(f"row {row}")
        if row == 1:
            st.button("Delete", key="delete")

    def open_row(row: int) -> None:
        row_details(row)
        st.stop()

    def show_container_and_stop() -> None:
        with st.container():
            st.text("from the callback")
        st.stop()

    st.title("Main")
    st.button("Row 1", key="row_1", on_click=open_row, args=(1,))
    st.button("Row 2", key="row_2", on_click=open_row, args=(2,))
    st.button("Container", key="container", on_click=show_container_and_stop)


def test_stop_in_callback_reopened_dialog_drops_previous_content() -> None:
    """A dialog that a stopping callback reopens with fewer elements doesn't
    keep the elements of its previous open.
    """
    at = AppTest.from_function(_stop_in_callback_redraw_script).run()
    at.button(key="row_1").click().run()

    assert at.text.values == ["row 1"]
    assert [b.key for b in at.button] == ["row_1", "row_2", "container", "delete"]

    at.button(key="row_2").click().run()

    assert at.text.values == ["row 2"]
    assert [b.key for b in at.button] == ["row_1", "row_2", "container"]
    assert at.title[0].value == "Main"


def _stop_in_callback_row_editor_script(note_kwargs: dict[str, str]) -> None:
    import streamlit as st

    @st.dialog("Edit row")
    def edit_row(row: int) -> None:
        if row == 2:
            st.text("read-only")
            st.stop()
        st.text(f"note={st.text_input('Note', **note_kwargs)!r}")

    def open_row(row: int) -> None:
        edit_row(row)
        st.stop()

    st.text_input("Filter", key="filter")
    st.button("Row 1", key="row_1", on_click=open_row, args=(1,))
    st.button("Row 2", key="row_2", on_click=open_row, args=(2,))


@pytest.mark.parametrize(
    ("note_kwargs", "value_after_reopen"),
    [
        ({}, ""),
        ({"key": "note"}, ""),
        ({"key": "note", "persist_state": "session"}, "edited"),
    ],
    ids=["unkeyed", "keyed", "persisted"],
)
def test_stop_in_callback_reopened_dialog_drops_omitted_widget_state(
    note_kwargs: dict[str, str], value_after_reopen: str
) -> None:
    """A widget that a reopened dialog didn't draw loses its value, as after a
    fragment run, unless it persists its state. Widgets on the kept page, which
    the callback didn't draw either, keep theirs.
    """
    at = AppTest.from_function(
        _stop_in_callback_row_editor_script, kwargs={"note_kwargs": note_kwargs}
    ).run()
    at.text_input(key="filter").set_value("kept").run()

    at.button(key="row_1").click().run()
    at.text_input[1].set_value("edited").run()
    assert at.text.values == ["note='edited'"]

    at.button(key="row_2").click().run()
    assert at.text.values == ["read-only"]
    assert [t.label for t in at.text_input] == ["Filter"]

    at.button(key="row_1").click().run()
    assert at.text.values == [f"note={value_after_reopen!r}"]
    assert at.text_input[1].value == value_after_reopen
    assert at.session_state["filter"] == "kept"


def test_stop_in_callback_container_replaces_element() -> None:
    """A container that a stopping callback writes over an element replaces
    it instead of failing to parse.
    """
    at = AppTest.from_function(_stop_in_callback_redraw_script).run()
    at.button(key="container").click().run()

    assert not at.exception
    assert at.text.values == ["from the callback"]
    assert len(at.title) == 0
    assert [b.key for b in at.button] == ["row_1", "row_2", "container"]


def _stop_in_callback_placeholder_script() -> None:
    import streamlit as st

    def update_and_stop() -> None:
        st.session_state.clicks = st.session_state.get("clicks", 0) + 1
        st.session_state.status.text(f"click {st.session_state.clicks}")
        st.stop()

    st.title("Main")
    st.session_state.status = st.empty()
    st.button("Update", key="update", on_click=update_and_stop)


def test_stop_in_callback_element_replaces_earlier_write() -> None:
    """A placeholder that each stopping callback updates keeps only its latest
    value instead of piling up in the messages the next run starts from.
    """
    at = AppTest.from_function(_stop_in_callback_placeholder_script).run()
    at.button(key="update").click().run()
    kept_after_one_click = len(at._last_run_msgs)

    at.button(key="update").click().run()
    at.button(key="update").click().run()

    assert at.text.values == ["click 3"]
    assert at.title[0].value == "Main"
    assert len(at._last_run_msgs) == kept_after_one_click


def _stop_in_fragment_callback_script() -> None:
    import streamlit as st

    def refill_and_stop() -> None:
        with st.session_state.box.container():
            st.text("new first")
        st.stop()

    @st.fragment
    def panel() -> None:
        st.session_state.box = st.empty()
        with st.session_state.box.container():
            st.text("first")
            st.text("second")
        st.text("rest of the fragment")
        st.button("Refill", key="refill", on_click=refill_and_stop)

    panel()


def test_stop_in_fragment_callback_keeps_the_rest_of_a_rewritten_container() -> None:
    """A container that a fragment widget's stopping callback writes again
    keeps the children it doesn't replace, as in the browser. The callback's
    writes carry the fragment's ID, but the fragment's body didn't run.
    """
    at = AppTest.from_function(_stop_in_fragment_callback_script).run()

    at.button(key="refill").click().run()

    assert at.text.values == ["new first", "second", "rest of the fragment"]


def _stop_in_callback_replaces_expander_script() -> None:
    import streamlit as st

    def show_container_and_stop() -> None:
        with st.container():
            st.text("from the callback")
        st.stop()

    with st.expander("Details"):
        st.text("inside 1")
        st.text("inside 2")
    st.button("Container", key="container", on_click=show_container_and_stop)


def test_stop_in_callback_container_over_expander_starts_empty() -> None:
    """A container that replaces a block of another type, here an expander,
    doesn't keep that block's children, as in the browser.
    """
    at = AppTest.from_function(_stop_in_callback_replaces_expander_script).run()

    at.button(key="container").click().run()

    assert at.text.values == ["from the callback"]
    assert len(at.expander) == 0


def test_session_state_get_returns_script_value() -> None:
    """``AppTest.session_state.get`` returns a key the script set."""

    def script() -> None:
        import streamlit as st

        st.session_state["x"] = 7
        st.session_state["empty"] = None

    at = AppTest.from_function(script).run()
    assert at.session_state.get("x") == 7
    assert at.session_state.get("empty") is None
    assert at.session_state.get("empty", "fallback") is None
    assert at.session_state.get("missing") is None
    assert at.session_state.get("missing", "fallback") == "fallback"


def test_session_state_dict_api_matches_filtered_state() -> None:
    """Dict-style access exposes only user state and keyed widget values."""

    def script() -> None:
        import streamlit as st

        st.session_state["count"] = 1
        st.radio("radio", options=["a", "b"], key="r")

    at = AppTest.from_function(script)
    at.session_state["seeded"] = True
    assert "seeded" in at.session_state
    assert set(at.session_state.keys()) == {"seeded"}
    assert len(at.session_state) == 1
    at = at.run()
    assert at.session_state["count"] == 1
    assert at.session_state.count == 1
    assert "count" in at.session_state
    assert "r" in at.session_state
    assert "seeded" in at.session_state
    assert TESTING_KEY not in at.session_state
    assert set(at.session_state.keys()) == {"count", "r", "seeded"}
    assert dict(at.session_state.items()) == {"count": 1, "r": "a", "seeded": True}
    assert dict(
        zip(at.session_state.keys(), at.session_state.values(), strict=True)
    ) == {"count": 1, "r": "a", "seeded": True}
    assert at.session_state.to_dict() == {"count": 1, "r": "a", "seeded": True}
    assert len(at.session_state) == 3
    assert set(at.session_state) == {"count", "r", "seeded"}
    assert "count" in repr(at.session_state)
    assert TESTING_KEY not in repr(at.session_state)

    at.session_state.extra = "yes"
    del at.session_state.extra
    del at.session_state["count"]
    with pytest.raises(AttributeError, match="missing not found in session_state"):
        _ = at.session_state.missing
    with pytest.raises(AttributeError, match="missing not found in session_state"):
        del at.session_state.missing
    assert "count" not in at.session_state
    assert "extra" not in at.session_state


def test_app_test_sequence_protocol() -> None:
    """``AppTest`` delegates ``len`` and indexing to its root element tree."""

    def script() -> None:
        import streamlit as st

        st.text("hello")

    at = AppTest.from_function(script).run()

    assert len(at) == len(at._tree)
    assert at[0] == at.main
    assert at[1] == at.sidebar
    with pytest.raises(KeyError):
        _ = at[999]


def test_local_script_runner_raises_for_missing_script(tmp_path: Path) -> None:
    """``LocalScriptRunner`` raises ``FileNotFoundError`` for a missing script."""
    missing = str(tmp_path / "does_not_exist.py")
    session_state = SafeSessionState(SessionState(), lambda: None)

    with pytest.raises(FileNotFoundError, match="File not found at"):
        LocalScriptRunner(missing, session_state, PagesManager(missing))


def test_local_script_runner_rejects_unexpected_event_sender(tmp_path: Path) -> None:
    """``LocalScriptRunner`` raises and drops events emitted by an unexpected sender."""
    script_path = tmp_path / "app.py"
    script_path.write_text("import streamlit as st\n", encoding="utf-8")
    session_state = SafeSessionState(SessionState(), lambda: None)
    runner = LocalScriptRunner(
        str(script_path), session_state, PagesManager(str(script_path))
    )
    try:
        with pytest.raises(RuntimeError, match="Unexpected ScriptRunnerEvent sender!"):
            runner.on_event.send(object(), event=ScriptRunnerEvent.SCRIPT_STARTED)
        assert runner.events == []
    finally:
        runner._close_owned_event_loop()
