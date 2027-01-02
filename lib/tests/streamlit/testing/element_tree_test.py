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

import tempfile
from datetime import date, datetime, time
from types import SimpleNamespace
from typing import TYPE_CHECKING, Any, cast
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from streamlit import dataframe_util
from streamlit.components.v2.manifest_scanner import ComponentConfig, ComponentManifest
from streamlit.dataframe import lazy_df_source as dataframe_source
from streamlit.elements.lib.layout_utils import SIZE_TO_REM_MAPPING
from streamlit.elements.markdown import MARKDOWN_HORIZONTAL_RULE_EXPRESSION
from streamlit.proto.Alert_pb2 import Alert as AlertProto
from streamlit.proto.Block_pb2 import Block as BlockProto
from streamlit.proto.Dataframe_pb2 import Dataframe as DataframeProto
from streamlit.proto.ForwardMsg_pb2 import ForwardMsg
from streamlit.proto.Markdown_pb2 import Markdown as MarkdownProto
from streamlit.proto.Slider_pb2 import Slider as SliderProto
from streamlit.testing.v1.app_test import AppTest
from streamlit.testing.v1.element_tree import (
    _DATAFRAME_EDITING_MODE_NAMES,
    AppTestError,
    AudioInput,
    BlockList,
    CameraInput,
    Card,
    DateTimeInput,
    EChartsChart,
    ElementList,
    ElementTree,
    FileUploader,
    Grid,
    Help,
    Html,
    LinkButton,
    PageLink,
    Progress,
    Space,
    SpecialBlock,
    UnknownElement,
    _form_clear_flags,
    _format_value_for_widget,
    _has_pending_value,
    _is_dotted_name,
    _submitted_form_ids,
    _use_form_clear_defaults,
    get_widget_state,
    parse_tree_from_messages,
)
from streamlit.typing import ChatInputValue

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path


def test_alert():
    def script():
        import streamlit as st

        st.success("yay we did it", icon="🚨")
        st.info("something happened")
        st.warning("danger danger")
        st.error("something went terribly wrong", icon="💥")

    at = AppTest.from_function(script).run()
    assert at.error[0].value == "something went terribly wrong"
    assert at.error[0].icon == "💥"
    assert at.info[0].value == "something happened"
    assert at.success[0].value == "yay we did it"
    assert at.success[0].icon == "🚨"
    assert at.warning[0].value == "danger danger"

    # Verify that creating the reprs does not throw
    repr(at.error[0])
    repr(at.info[0])
    repr(at.success[0])
    repr(at.warning[0])


def test_app_test_discovers_installed_v2_components_with_file_backed_assets(
    tmp_path: Path,
):
    """Installed CCv2 components with file-backed assets resolve under AppTest."""
    package_root = tmp_path / "apptest_pkg"
    asset_dir = package_root / "assets"
    asset_dir.mkdir(parents=True)
    (asset_dir / "style.css").write_text("#demo { color: purple; }")
    (asset_dir / "script.js").write_text("console.log('loaded');")

    manifest = ComponentManifest(
        name="apptest_pkg",
        version="0.0.1",
        components=[ComponentConfig(name="demo", asset_dir="assets")],
    )

    def script():
        import streamlit as st
        from streamlit.components.v2 import component

        component(
            "apptest_pkg.demo",
            html='<div id="demo">hi</div>',
            css="style.css",
            js="script.js",
        )
        st.success("Done")

    with patch(
        "streamlit.components.v2.manifest_scanner.scan_component_manifests",
        return_value=[(manifest, package_root)],
    ) as scan_mock:
        at = AppTest.from_function(script)
        at.run()
        # Rerun to ensure the discovered component manager is cached on the
        # AppTest instance and components are not rescanned on every rerun.
        at.run()

    assert at.success[0].value == "Done"
    assert not at.exception
    assert scan_mock.call_count == 1


def test_button():
    def script():
        import streamlit as st

        st.button("button")
        st.button("second button")

    sr = AppTest.from_function(script).run()
    assert sr.button[0].value is False
    assert sr.button[1].value is False

    sr2 = sr.button[0].click().run()
    assert sr2.button[0].value is True
    assert sr2.button[1].value is False

    sr3 = sr2.run()
    assert sr3.button[0].value is False
    assert sr3.button[1].value is False

    repr(sr.button[0])


def test_download_button():
    def script():
        import streamlit as st

        clicked = st.download_button(
            "Download",
            data="contents",
            file_name="example.txt",
            mime="text/plain",
            key="download",
        )
        st.write(clicked)

    at = AppTest.from_function(script).run()
    assert at.download_button[0].label == "Download"
    assert at.download_button(key="download").value is False
    assert at.markdown[0].value == "`False`"

    at.download_button[0].click().run()
    assert at.download_button[0].value is True
    assert at.markdown[0].value == "`True`"

    at.run()
    assert at.download_button[0].value is False
    assert at.markdown[0].value == "`False`"

    repr(at.download_button[0])


def test_chat():
    def script():
        import streamlit as st

        input_text = st.chat_input(placeholder="Type a thing")
        with st.chat_message("user"):
            st.write(input_text)

    at = AppTest.from_function(script).run()
    assert at.chat_input[0].value is None
    msg = at.chat_message[0]
    assert msg.name == "user"
    assert msg.markdown[0].value == "`None`"

    at.chat_input[0].set_value("hi").run()
    assert at.chat_input[0].value == "hi"
    assert at.chat_message[0].markdown[0].value == "hi"

    # verify value resets after use
    at.run()
    assert at.chat_input[0].value is None

    # verify reprs
    repr(at.chat_input[0])
    repr(at.chat_message[0])


def test_checkbox():
    def script():
        import streamlit as st

        st.checkbox("defaults")
        st.checkbox("defaulted on", True)

    at = AppTest.from_function(script).run()
    assert at.checkbox[0].label == "defaults"
    assert at.checkbox.values == [False, True]

    at.checkbox[0].check().run()
    assert at.checkbox.values == [True, True]

    at.checkbox[1].uncheck().run()
    assert at.checkbox.values == [True, False]

    repr(at.checkbox[0])


def test_color_picker():
    def script():
        import streamlit as st

        st.color_picker("what is your favorite color?")
        st.color_picker("short hex", value="#ABC")
        st.color_picker("invalid", value="blue")

    at = AppTest.from_function(script).run()
    assert at.color_picker.len == 2
    assert at.color_picker.values == ["#000000", "#ABC"]
    assert "blue" in at.exception[0].value

    at.color_picker[0].pick("#123456").run()
    assert at.color_picker[0].value == "#123456"

    repr(at.color_picker[0])


def test_columns():
    def script():
        import streamlit as st

        c1, c2 = st.columns(2)
        with c1:
            st.text("c1")
        c2.radio("c2", ["a", "b", "c"])

    at = AppTest.from_function(script).run()
    assert len(at.columns) == 2
    assert at.columns[0].weight == at.columns[1].weight
    assert at.columns[0].text[0].value == "c1"
    assert at.columns[1].radio[0].value == "a"

    repr(at.columns[0])
    assert not at.columns[0].show_divider


def test_columns_divider() -> None:
    """``Column.show_divider`` reflects ``st.columns(..., divider=True)``."""

    def script():
        import streamlit as st

        st.columns(2, divider=True)

    at = AppTest.from_function(script).run()
    assert [column.show_divider for column in at.columns] == [True, True]


def test_loading_blocks_parse_as_containers() -> None:
    """Skeleton slots parse as plain containers."""

    def script() -> None:
        import streamlit as st

        with st.skeleton(height=100):
            st.markdown("Loaded")

    at = AppTest.from_function(script).run()
    assert not at.exception
    assert at.container.len == 1
    assert at.container[0].markdown[0].value == "Loaded"
    assert len(at.get("skeleton")) == 0


def test_space() -> None:
    """``st.space`` parses as ``Space``; ``value`` is the reconstructed size."""

    def script() -> None:
        import streamlit as st

        st.space()
        st.space("stretch")
        st.space(100)
        with st.container(key="box"):
            st.space("large")

    at = AppTest.from_function(script).run()
    assert not at.exception
    assert at.space.len == 4
    assert isinstance(at.space[0], Space)
    expected_sizes: list[str | int] = ["small", "stretch", 100, "large"]
    assert [s.value for s in at.space] == expected_sizes
    assert [s.size for s in at.space] == expected_sizes
    assert list(at.get("space")) == list(at.space)
    assert at.container("box").space[0].value == "large"
    assert "size='small'" in repr(at.space[0])

    with pytest.raises(AppTestError, match="set_value"):
        at.space[0].set_value("large")


def test_progress_html_and_help() -> None:
    """``st.progress``, ``st.html``, and ``st.help`` are inspectable and not interactive.

    Help on a callable must not use the proto signature as ``.value``.
    """

    def script() -> None:
        import re

        import streamlit as st

        @st.cache_data
        def cached_add(a, b, c, d, e, f, g, h):
            """Cached add."""
            return a

        def add(a, b, c, d, e, f, g, h):
            """Add some numbers."""
            return a

        class Dog:
            """A typical dog."""

        class Box:
            """A box."""

            def __init__(self, a, b, c, d, e, f, g, h, i, j):
                self.a = a

        item = Box(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)

        st.progress(40, text="halfway")
        st.progress(0.25)
        st.sidebar.progress(10, text="side")
        st.html("<b>hi</b>")
        with st.container(key="box"):
            st.html("<i>nested</i>", unsafe_allow_javascript=True)
        st.help("Hello")
        st.help(add)
        st.help(Dog)
        st.help(len)
        st.help(st)
        st.help(re)
        st.help(item)
        st.help(cached_add)
        st.help("foo(bar)")

    at = AppTest.from_function(script).run()
    assert not at.exception

    assert at.progress.len == 3
    assert isinstance(at.progress[0], Progress)
    assert at.main.progress.len == 2
    assert at.sidebar.progress.len == 1
    assert [bar.value for bar in at.main.progress] == [40, 25]
    assert at.main.progress[0].text == "halfway"
    assert at.main.progress[1].text == ""
    assert at.sidebar.progress[0].value == 10
    assert at.sidebar.progress[0].text == "side"
    assert list(at.get("progress")) == list(at.progress)

    assert at.html.len == 2
    assert isinstance(at.html[0], Html)
    assert at.html[0].value == "<b>hi</b>"
    assert at.container("box").html[0].value == "<i>nested</i>"
    assert at.container("box").html[0].unsafe_allow_javascript is True
    assert list(at.get("html")) == list(at.html)

    assert at.help.len == 9
    assert isinstance(at.help[0], Help)
    assert list(at.get("help")) == list(at.help)
    assert list(at.get("help_info")) == list(at.help)
    assert {node.type for node in at.help} == {"help_info"}

    hello, add, dog, builtin_len, module, regex_mod, item, cached, quoted = at.help
    assert hello.value == "'Hello'"
    assert hello.name == ""
    assert hello.doc_string.startswith("str(")
    assert add.name == "add"
    assert add.value == "add"
    assert add.doc_string == "Add some numbers."
    assert "(" in add.proto.value
    assert dog.name == "Dog"
    assert dog.value == "Dog"
    assert dog.doc_string == "A typical dog."
    assert builtin_len.value == "len"
    assert builtin_len.proto.value == "builtins.len(obj, /)"
    assert module.name == "st"
    assert module.value == "streamlit"
    assert module.doc_string.startswith("Streamlit.")
    assert len(module.doc_string) > len(module.value)
    assert regex_mod.name == "re"
    assert regex_mod.value == "re"
    assert regex_mod.proto.value == ""
    assert len(regex_mod.doc_string) > len(regex_mod.value)
    assert item.name == "item"
    assert item.value == "item"
    assert item.proto.value.endswith("Box(a, b, c, d, e, f, g, h, i, j)")
    assert cached.name == "cached_add"
    assert cached.value == "cached_add"
    assert cached.proto.value.endswith("cached_add(a, b, c, d, e, f, g, h)")
    assert quoted.value == "'foo(bar)'"

    for node in (at.progress[0], at.html[0], at.help[0]):
        with pytest.raises(AppTestError, match="set_value"):
            node.set_value(1)
        with pytest.raises(AppTestError, match="click"):
            node.click()


def test_link_button_and_page_link_are_read_only() -> None:
    """``st.link_button`` and ``st.page_link`` are inspectable.

    ``.value`` stays the label, including ``on_click="rerun"`` link buttons
    and page links whose label is inferred from the page title. ``.click()``
    and ``.set_value()`` raise ``AppTestError``.
    """

    def script() -> None:
        import streamlit as st

        def home() -> None:
            st.page_link(pages["other"])

        def other_body() -> None:
            st.write("other")

        pages = {
            "home": st.Page(home, title="Home", default=True),
            "other": st.Page(other_body, title="Other page", url_path="other"),
        }
        st.navigation(list(pages.values())).run()

        st.link_button(
            "Docs",
            "https://docs.streamlit.io",
            key="docs",
            help="Open docs",
            type="primary",
        )
        st.link_button("Home", "https://example.com")
        st.link_button(
            "Rerun",
            "https://example.com/rerun",
            key="rerun",
            on_click="rerun",
        )
        st.sidebar.link_button("Side", "https://example.com/side", key="side")
        st.page_link(
            "https://example.com",
            label="Example",
            query_params={"x": "1"},
        )
        with st.container(key="box"):
            st.page_link("https://streamlit.io", label="Streamlit", icon="🎈")

    at = AppTest.from_function(script).run()
    assert not at.exception

    assert at.link_button.len == 4
    assert isinstance(at.link_button[0], LinkButton)
    assert at.main.link_button.len == 3
    assert at.sidebar.link_button.len == 1
    docs = at.link_button(key="docs")
    assert docs.value == "Docs"
    assert docs.url == "https://docs.streamlit.io"
    assert docs.help == "Open docs"
    assert docs.key == "docs"
    assert at.link_button[1].value == "Home"
    assert at.link_button[1].key is None
    assert at.link_button[1].url == "https://example.com"
    rerun = at.link_button(key="rerun")
    assert rerun.value == "Rerun"
    assert rerun.url == "https://example.com/rerun"
    assert at.sidebar.link_button(key="side").value == "Side"
    assert list(at.get("link_button")) == list(at.link_button)
    assert {node.type for node in at.link_button} == {"link_button"}

    assert at.page_link.len == 3
    assert isinstance(at.page_link[0], PageLink)
    inferred, example, nested = at.page_link
    assert inferred.value == "Other page"
    assert inferred.page == "other"
    assert inferred.external is False
    assert inferred.key is None
    assert example.value == "Example"
    assert example.page == "https://example.com"
    assert example.external is True
    assert example.query_string == "x=1"
    assert nested.value == "Streamlit"
    assert nested.icon == "🎈"
    assert at.container("box").page_link[0].value == "Streamlit"
    assert list(at.get("page_link")) == list(at.page_link)

    assert repr(docs) == "LinkButton(key='docs')"
    assert repr(example) == "PageLink()"

    for node, click_hint in (
        (docs, "Playwright"),
        (rerun, "on_click"),
        (example, "switch_page"),
    ):
        with pytest.raises(AppTestError, match="set_value"):
            node.set_value("nope")
        with pytest.raises(AppTestError, match=click_hint):
            node.click()


def test_help_value_keeps_readable_reprs() -> None:
    """Parentheses in a readable repr stay on ``Help.value``.

    Parameter lists still use the captured name, including functions whose
    parameters all have defaults.
    """

    def script() -> None:
        from dataclasses import dataclass
        from datetime import date, datetime
        from decimal import Decimal

        import numpy as np

        import streamlit as st

        class Point:
            """A point."""

            def __init__(self, x: int, y: int) -> None:
                self.x = x
                self.y = y

            def __repr__(self) -> str:
                return f"Point({self.x}, {self.y})"

        class Coordinate:
            """A coordinate whose repr looks like a parameter list."""

            def __init__(self, x: int, y: int) -> None:
                self.x = x
                self.y = y

            def __repr__(self) -> str:
                return "Coordinate(x, y)"

        class RetryBox:
            """Instance whose constructor has only unannotated defaults."""

            def __init__(self, timeout=5, retries=3):
                self.timeout = timeout
                self.retries = retries

        @dataclass
        class NamedPoint:
            """A named point."""

            x: int
            y: int

        def scale(x: int = 1, y: int = 2, z: int = 3) -> int:
            """Scale."""
            return x

        def gather(*args: int, **kwargs: str) -> None:
            """Gather."""
            return

        def slash(x: str = "\\") -> str:
            """Keep a trailing backslash default."""
            return x

        point = Point(1, 2)
        coord = Coordinate(1, 2)
        retry = RetryBox()
        named = NamedPoint(1, 2)
        moment = datetime(2020, 1, 2, 3, 4)
        day = date(2024, 1, 1)
        pair = (1, 2)
        span = range(10)
        arr = np.arange(1)
        amount = Decimal("1.5")
        unbounded = slice(None)

        st.help(point)
        st.help(coord)
        st.help(retry)
        st.help(named)
        st.help(moment)
        st.help(day)
        st.help(pair)
        st.help(span)
        st.help(arr)
        st.help(amount)
        st.help(unbounded)
        st.help(scale)
        st.help(gather)
        st.help(slash)

    at = AppTest.from_function(script).run()
    assert not at.exception
    (
        point,
        coord,
        retry,
        named,
        moment,
        day,
        pair,
        span,
        arr,
        amount,
        unbounded,
        scale,
        gather,
        slash,
    ) = at.help
    assert point.name == "point"
    assert point.value == "Point(1, 2)"
    assert coord.value == "Coordinate(x, y)"
    # Positional module-qualified signatures use the captured name (`item`).
    # An instance whose stored text is only unannotated defaults keeps it.
    assert retry.name == "retry"
    assert retry.value == retry.proto.value
    assert retry.proto.value.endswith("RetryBox(timeout=5, retries=3)")
    assert named.name == "named"
    assert named.value == "script.<locals>.NamedPoint(x=1, y=2)"
    assert moment.value == "datetime.datetime(2020, 1, 2, 3, 4)"
    assert day.value == "datetime.date(2024, 1, 1)"
    assert pair.value == "(1, 2)"
    assert span.value == "range(0, 10)"
    assert arr.name == "arr"
    assert arr.value == "array([0])"
    assert amount.value == "Decimal('1.5')"
    assert unbounded.name == "unbounded"
    assert unbounded.value == "slice(None, None, None)"
    assert scale.name == "scale"
    assert scale.value == "scale"
    assert "(x: int = 1, y: int = 2, z: int = 3)" in scale.proto.value
    assert gather.value == "gather"
    assert "*args: int" in gather.proto.value
    assert slash.value == "slash"
    assert "\\\\" in slash.proto.value


@pytest.mark.parametrize("size", list(SIZE_TO_REM_MAPPING))
def test_space_named_size(size: str) -> None:
    """Every named ``st.space`` size round-trips through ``Space.value``."""
    at = AppTest.from_string(f"import streamlit as st\nst.space({size!r})").run()
    assert not at.exception
    assert at.space[0].value == size
    assert at.space[0].size == size


def test_image():
    def script():
        import streamlit as st

        st.image("https://example.com/image.png", caption="A caption")
        st.image(
            [
                "https://example.com/first.png",
                "https://example.com/second.png",
            ],
            caption=["First", "Second"],
        )
        st.image("https://example.com/no_caption.png")

    at = AppTest.from_function(script).run()
    assert at.image.len == 3
    assert at.image[0].value == ["https://example.com/image.png"]
    assert at.image[0].captions == ["A caption"]
    assert at.image[1].value == [
        "https://example.com/first.png",
        "https://example.com/second.png",
    ]
    assert at.image[1].captions == ["First", "Second"]
    assert at.image[2].value == ["https://example.com/no_caption.png"]
    assert at.image[2].captions == [""]

    repr(at.image[0])


def test_dataframe():
    def script():
        import numpy as np
        import pandas as pd

        import streamlit as st

        df = pd.DataFrame(
            index=[[0, 1], ["i1", "i2"]],
            columns=[[2, 3, 4], ["c1", "c2", "c3"]],
            data=np.arange(0, 6, 1).reshape(2, 3),
        )
        st.dataframe(df)

    at = AppTest.from_function(script).run()
    d = at.dataframe[0]
    assert d.value.equals(
        pd.DataFrame(
            index=[[0, 1], ["i1", "i2"]],
            columns=[[2, 3, 4], ["c1", "c2", "c3"]],
            data=np.arange(0, 6, 1).reshape(2, 3),
        )
    )

    repr(at.dataframe[0])


def test_dataframe_value_keeps_auto_lazy_candidates_eager_in_app_test(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setattr(dataframe_source, "AUTO_LAZY_ROW_THRESHOLD", 3)

    def script():
        import pandas as pd

        import streamlit as st

        st.dataframe(pd.DataFrame({"a": [1, 2, 3, 4]}))

    at = AppTest.from_function(script).run()
    dataframe = at.dataframe[0]

    assert not dataframe.proto.HasField("lazy_data")
    assert dataframe.value["a"].tolist() == [1, 2, 3, 4]


def test_dataframe_value_keeps_explicit_lazy_data_complete():
    def script():
        import pandas as pd

        import streamlit as st

        st.dataframe(pd.DataFrame({"a": range(1001)}), lazy=True)

    at = AppTest.from_function(script).run()
    dataframe = at.dataframe[0]

    assert not dataframe.proto.HasField("lazy_data")
    assert dataframe.value["a"].tolist() == list(range(1001))


def test_date_input():
    def script():
        from datetime import date, datetime

        import streamlit as st

        st.date_input("date", value=date(2023, 4, 17))
        st.date_input("datetime", value=datetime(2023, 4, 17, 11))
        st.date_input("range", value=(date(2020, 1, 1), date(2030, 1, 1)))

    at = AppTest.from_function(script).run()
    assert not at.exception
    assert at.date_input.values == [
        date(2023, 4, 17),
        datetime(2023, 4, 17).date(),
        (date(2020, 1, 1), date(2030, 1, 1)),
    ]
    ds = at.date_input
    ds[0].set_value(date(2023, 5, 1))
    ds[1].set_value(datetime(2023, 1, 1))
    ds[2].set_value((date(2023, 1, 1), date(2024, 1, 1)))

    at.run()
    assert at.date_input.values == [
        date(2023, 5, 1),
        date(2023, 1, 1),
        (date(2023, 1, 1), date(2024, 1, 1)),
    ]

    # Verify that creating the reprs does not throw
    repr(at.date_input[0])


def test_exception():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.exception(RuntimeError("foo"))
        """,
    )
    sr = script.run()

    assert sr.exception[0].value == "foo"

    repr(sr.exception[0])


def test_expander():
    def script():
        import streamlit as st

        with st.expander("expander"):
            st.write("some text")

    at = AppTest.from_function(script).run()
    assert at.markdown[0].value == "some text"


def test_markdown_exception():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.exception(st.errors.MarkdownFormattedException("# Oh no"))
        """,
    )
    sr = script.run()

    assert sr.exception[0].is_markdown

    repr(sr.exception[0])


def test_title():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.title("This is a title")
        st.title("This is a title with anchor", anchor="anchor text")
        st.title("This is a title with hidden anchor", anchor=False)
        """,
    )
    sr = script.run()

    assert len(sr.title) == 3
    assert sr.title[1].tag == "h1"
    assert sr.title[1].anchor == "anchor text"
    assert sr.title[1].value == "This is a title with anchor"
    assert sr.title[2].hide_anchor

    repr(sr.title[0])


def test_header():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.header("This is a header")
        st.header("This is a header with anchor", anchor="header anchor text")
        st.header("This is a header with hidden anchor", anchor=False)
        """,
    )
    sr = script.run()

    assert len(sr.header) == 3
    assert sr.header[1].tag == "h2"
    assert sr.header[1].anchor == "header anchor text"
    assert sr.header[1].value == "This is a header with anchor"
    assert sr.header[2].hide_anchor

    repr(sr.header[0])


def test_subheader():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.subheader("This is a subheader")
        st.subheader(
            "This is a subheader with anchor",
            anchor="subheader anchor text"
        )
        st.subheader("This is a subheader with hidden anchor", anchor=False)
        """,
    )
    sr = script.run()

    assert len(sr.subheader) == 3
    assert sr.subheader[1].tag == "h3"
    assert sr.subheader[1].anchor == "subheader anchor text"
    assert sr.subheader[1].value == "This is a subheader with anchor"
    assert sr.subheader[2].hide_anchor

    repr(sr.subheader[0])


def test_heading_icon() -> None:
    """AppTest exposes heading icon values, including when no icon is set."""
    script = AppTest.from_string(
        """
        import streamlit as st

        st.title("T", icon=":material/star:")
        st.header("H", icon="🚀")
        st.subheader("S")
        """,
    )
    sr = script.run()

    assert sr.title[0].icon == ":material/star:"
    assert sr.header[0].icon == "🚀"
    assert sr.subheader[0].icon == ""


def test_heading_elements_by_type():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.title("title1")
        st.header("header1")
        st.subheader("subheader1")

        st.title("title2")
        st.header("header2")
        st.subheader("subheader2")
        """,
    )
    sr = script.run()

    assert len(sr.title) == 2
    assert len(sr.header) == 2
    assert len(sr.subheader) == 2


def test_echarts_chart_spec_and_parameters() -> None:
    """``st.echarts_chart`` is a typed node with a parsed spec and parameters."""

    def script():
        import streamlit as st

        st.echarts_chart(
            {"xAxis": {"type": "category"}, "series": [{"type": "bar", "data": [1]}]},
            theme=None,
            renderer="svg",
            alt="Weekly sales",
        )
        st.sidebar.echarts_chart(
            {"series": [{"type": "line", "data": [2]}]}, key="sales"
        )

    at = AppTest.from_function(script).run()
    chart = at.echarts_chart[0]
    assert isinstance(chart, EChartsChart)
    assert chart.spec == {
        "xAxis": {"type": "category"},
        "series": [{"type": "bar", "data": [1]}],
    }
    assert chart.value == chart.spec
    assert chart.theme is None
    assert chart.renderer == "svg"
    assert chart.alt == "Weekly sales"
    assert chart.key is None
    assert not chart.selection_activated
    assert chart.datasets == {}

    # Mutating a returned spec does not change later reads.
    chart.spec["series"].clear()
    assert chart.spec["series"] == [{"type": "bar", "data": [1]}]

    # Block queries scope charts; the sidebar chart uses the defaults.
    assert len(at.main.echarts_chart) == 1
    sidebar_chart = at.sidebar.echarts_chart[0]
    assert sidebar_chart.key == "sales"
    assert at.echarts_chart(key="sales").spec == sidebar_chart.spec
    assert not sidebar_chart.selection_activated
    assert sidebar_chart.theme == "streamlit"
    assert sidebar_chart.renderer == "canvas"
    assert sidebar_chart.alt is None

    assert repr(chart).startswith("EChartsChart(")


def test_echarts_chart_selection() -> None:
    """A keyed selection chart keeps the spec as ``.value``."""

    def script():
        import streamlit as st

        st.echarts_chart(
            {"series": [{"type": "bar", "selectedMode": "single", "data": [1, 2]}]},
            key="pick",
            on_select="rerun",
        )
        st.echarts_chart(
            {"series": [{"type": "bar", "selectedMode": "single", "data": [1, 2]}]},
            key="preset",
            on_select="rerun",
            selection_default={
                "selection": {"selected": [{"series_index": 0, "data_indices": [1]}]}
            },
        )

    at = AppTest.from_function(script).run()
    chart = at.echarts_chart(key="pick")
    assert chart.selection_activated
    assert chart.value == {
        "series": [{"type": "bar", "selectedMode": "single", "data": [1, 2]}]
    }
    # The selection stays reachable through session state.
    assert at.session_state["pick"].selection.selected == []
    assert at.session_state["pick"].selection.areas == []
    assert chart.selection_default is None
    preset = at.echarts_chart(key="preset").selection_default
    assert preset == at.session_state["preset"]
    assert preset["selection"]["selected"][0]["data_indices"] == [1]
    with pytest.raises(AppTestError, match=r"set_value\(\) is not supported"):
        chart.set_value({"selection": {"selected": [], "areas": []}})


def test_echarts_chart_datasets() -> None:
    """A ``dataset.source`` frame is a spec placeholder resolved by ``.datasets``."""

    def script():
        import pandas as pd

        import streamlit as st

        st.echarts_chart(
            {
                "dataset": {"source": pd.DataFrame({"x": ["a", "b"], "y": [1, 2]})},
                "series": [{"type": "bar"}],
            }
        )

    at = AppTest.from_function(script, default_timeout=30).run()
    chart = at.echarts_chart[0]
    source = chart.spec["dataset"]["source"]
    assert set(source) == {"name"}
    assert list(chart.datasets) == [source["name"]]
    pd.testing.assert_frame_equal(
        chart.datasets[source["name"]], pd.DataFrame({"x": ["a", "b"], "y": [1, 2]})
    )


def test_json():
    def script():
        import streamlit as st

        st.json(["hi", {"foo": "bar"}])

    at = AppTest.from_function(script).run()
    j = at.json[0]
    assert j.value == '["hi", {"foo": "bar"}]'
    assert j.expanded

    repr(j)


def test_markdown():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.markdown("**This is a markdown**")
        """,
    )
    sr = script.run()

    assert sr.markdown
    assert sr.markdown[0].type == "markdown"
    assert sr.markdown[0].value == "**This is a markdown**"

    repr(sr.markdown[0])


def test_caption():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.caption("This is a caption")
        """,
    )
    sr = script.run()

    assert sr.caption
    assert sr.caption[0].type == "caption"
    assert sr.caption[0].value == "This is a caption"
    assert sr.caption[0].is_caption

    repr(sr.caption[0])


def test_code():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.code("import streamlit as st")
        """,
    )
    sr = script.run()

    assert sr.code
    assert sr.code[0].type == "code"
    assert sr.code[0].value == "import streamlit as st"

    repr(sr.code[0])


def test_echo():
    script = AppTest.from_string(
        """
        import streamlit as st

        with st.echo():
            st.write("Hello")
        """
    )

    sr = script.run()

    assert sr.code
    assert sr.code[0].type == "code"
    assert sr.code[0].language == "python"
    assert sr.code[0].value == """st.write("Hello")"""


def test_latex():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.latex("E=mc^2")
        """,
    )
    sr = script.run()

    assert sr.latex
    assert sr.latex[0].type == "latex"
    assert sr.latex[0].value == "$$\nE=mc^2\n$$"

    repr(sr.latex[0])


def test_divider():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.divider()
        st.divider(gap=None)
        st.divider(gap=12)
        st.divider(gap="large")
        """,
    )
    sr = script.run()

    assert sr.divider
    assert sr.divider[0].type == "divider"
    assert sr.divider[0].value == MARKDOWN_HORIZONTAL_RULE_EXPRESSION
    assert sr.divider[0].gap == "medium"
    assert sr.divider[1].gap is None
    assert sr.divider[2].gap == 12
    assert sr.divider[3].gap == "large"

    repr(sr.divider[0])


def test_markdown_elements_by_type():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.markdown("**This is a markdown1**")
        st.caption("This is a caption1")
        st.code("print('hello world1')")
        st.latex("sin(2x)=2sin(x)cos(x)")

        st.markdown("**This is a markdown2**")
        st.caption("This is a caption2")
        st.code("print('hello world2')")
        st.latex("cos(2x)=cos^2(x)-sin^2(x)")
        """,
    )
    sr = script.run()

    assert len(sr.markdown) == 2
    assert len(sr.caption) == 2
    assert len(sr.code) == 2
    assert len(sr.latex) == 2


def test_menu_button():
    """Test menu_button widget in AppTest."""
    script = AppTest.from_string(
        """
        import streamlit as st

        options = ["Option A", "Option B", "Option C"]
        result = st.menu_button("Actions", options)
        st.write(f"Selected: {result}")
        """,
    )
    sr = script.run()
    # Initial state - no option selected
    assert sr.menu_button[0].value is None
    assert sr.menu_button[0].options == ["Option A", "Option B", "Option C"]
    assert sr.markdown[0].value == "Selected: None"

    # Click an option by value
    sr2 = sr.menu_button[0].click("Option B").run()
    assert sr2.menu_button[0].value == "Option B"
    assert sr2.markdown[0].value == "Selected: Option B"

    # Value resets after use (trigger behavior)
    sr3 = sr2.run()
    assert sr3.menu_button[0].value is None
    assert sr3.markdown[0].value == "Selected: None"

    # Click by index
    sr4 = sr3.menu_button[0].click_index(2).run()
    assert sr4.menu_button[0].value == "Option C"
    assert sr4.markdown[0].value == "Selected: Option C"

    repr(sr.menu_button[0])


def test_menu_button_with_format_func():
    """Test menu_button click_index with non-string options and format_func."""
    script = AppTest.from_string(
        """
        import streamlit as st

        options = [{"id": 1, "name": "first"}, {"id": 2, "name": "second"}]
        result = st.menu_button("Pick", options, format_func=lambda x: x["name"])
        if result:
            st.write(f"ID: {result['id']}")
        else:
            st.write("Nothing selected")
        """,
    )
    sr = script.run()
    assert sr.menu_button[0].value is None
    # Options list contains formatted strings
    assert sr.menu_button[0].options == ["first", "second"]

    # click_index should return the original dict, not the formatted string
    sr2 = sr.menu_button[0].click_index(1).run()
    assert sr2.menu_button[0].value == {"id": 2, "name": "second"}
    assert sr2.markdown[0].value == "ID: 2"


def test_metric():
    def script():
        import streamlit as st

        st.metric("stonks", value=9500, delta=1000)

    at = AppTest.from_function(script).run()
    m = at.metric[0]
    assert m.value == "9500"
    assert m.delta == "1000"

    repr(m)


def test_multiselect():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.multiselect("one", options=["a", "b", "c"])
        st.multiselect("two", options=["zero", "one", "two"], default=["two"])
        """,
    )
    sr = script.run()
    assert sr.multiselect[0].value == []
    assert sr.multiselect[1].value == ["two"]

    sr2 = sr.multiselect[0].select("b").run()
    assert sr2.multiselect[0].value == ["b"]
    assert sr2.multiselect[1].value == ["two"]

    sr3 = sr2.multiselect[1].select("zero").select("one").run()
    assert sr3.multiselect[0].value == ["b"]
    assert set(sr3.multiselect[1].value) == {"zero", "one", "two"}

    sr4 = sr3.multiselect[0].unselect("b").run()
    assert sr4.multiselect[0].value == []
    assert set(sr3.multiselect[1].value) == {"zero", "one", "two"}

    # Verify that creating the reprs does not throw
    repr(sr.multiselect[0])


def test_number_input():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.number_input("int", min_value=-10, max_value=10)
        st.number_input("float", min_value=-1.0, max_value=100.0)
        """,
    )
    sr = script.run()
    assert sr.number_input[0].value == -10
    assert sr.number_input[1].value == -1.0

    sr2 = sr.number_input[0].increment().run().number_input[1].increment().run()
    assert sr2.number_input[0].value == -9
    assert sr2.number_input[1].value == -0.99

    sr3 = sr2.number_input[0].decrement().run().number_input[1].decrement().run()
    assert sr3.number_input[0].value == -10
    assert sr3.number_input[1].value == -1.0

    sr4 = sr3.number_input[0].decrement().run().number_input[1].decrement().run()
    assert sr4.number_input[0].value == -10
    assert sr4.number_input[1].value == -1.0

    repr(sr.number_input[0])


def test_selectbox():
    script = AppTest.from_string(
        """
        import pandas as pd
        import streamlit as st

        options = ("male", "female")
        st.selectbox("selectbox 1", options, 1)
        st.selectbox("selectbox 2", options, 0)
        st.selectbox("selectbox 3", [])

        lst = ['Python', 'C', 'C++', 'Java', 'Scala', 'Lisp', 'JavaScript', 'Go']
        df = pd.DataFrame(lst)
        st.selectbox("selectbox 4", df)
        """,
    )
    sr = script.run()
    assert sr.selectbox[0].value == "female"
    assert sr.selectbox[1].value == "male"
    assert sr.selectbox[2].value is None
    assert sr.selectbox[3].value == "Python"

    sr2 = sr.selectbox[0].select("female").run()
    sr3 = sr2.selectbox[1].select("female").run()
    sr4 = sr3.selectbox[3].select("JavaScript").run()

    assert sr4.selectbox[0].value == "female"
    assert sr4.selectbox[1].value == "female"
    assert sr4.selectbox[2].value is None
    assert sr4.selectbox[3].value == "JavaScript"

    sr5 = sr4.selectbox[0].select_index(0).run()
    sr6 = sr5.selectbox[3].select_index(5).run()
    assert sr6.selectbox[0].value == "male"
    assert sr6.selectbox[3].value == "Lisp"

    with pytest.raises(ValueError, match="not in list"):
        sr6.selectbox[0].select("invalid").run()

    with pytest.raises(IndexError):
        sr6.selectbox[0].select_index(42).run()

    repr(sr.selectbox[0])


def test_format_func():
    # Regression test for #8019
    def script():
        import streamlit as st

        key_to_value = {"key1": "value1", "key2": "value2"}
        st.selectbox(
            "selectbox",
            key_to_value.keys(),
            format_func=lambda key: key_to_value[key],
            key="sb",
        )
        st.radio(
            "radio",
            options=["FOO", "BAR", "BAZ"],
            format_func=lambda x: x.lower(),
            key="r",
        )
        st.multiselect(
            "multi",
            options=[1, 2, 3],
            format_func=lambda x: f"Num: {x}",
            key="m",
        )
        st.select_slider(
            "slider",
            options=[1, 2, 3, 5, 8],
            value=[1, 2],
            format_func=lambda x: str(float(x)),
            key="s",
        )

    at = AppTest.from_function(script).run()

    at.selectbox("sb").select("key1").run()
    assert at.selectbox("sb").value == "key1"

    at.radio("r").set_value("FOO").run()
    assert at.radio("r").value == "FOO"

    at.multiselect("m").select(1).select(2).run()
    assert at.multiselect("m").value == [1, 2]

    at.select_slider("s").set_range(2, 5).run()
    assert at.select_slider("s").value == (2, 5)

    assert not at.exception


@pytest.mark.parametrize(
    ("options", "format_func", "index"),
    [
        pytest.param([2021, 2022], lambda y: f"FY{y}", 1, id="int"),
        pytest.param([2021, 2022], lambda y: f"FY{y}", -1, id="negative_index"),
        pytest.param([{"n": "a"}, {"n": "b"}], lambda o: o["n"], 1, id="dict"),
        pytest.param(
            ["a", "b", "c"],
            {"a": "b", "b": "c", "c": "d"}.get,
            1,
            id="label_equals_another_option",
        ),
    ],
)
def test_selectbox_select_index_with_format_func(
    options: list[Any], format_func: Callable[[Any], str], index: int
) -> None:
    """select_index picks the raw option at that position (#18612, #10550)."""

    def script(options, format_func):
        import streamlit as st

        st.selectbox("selectbox", options, format_func=format_func)

    at = AppTest.from_function(script, args=(options, format_func)).run()

    at.selectbox[0].select_index(index)
    assert at.selectbox[0].value == options[index]
    assert at.selectbox[0].index == index % len(options)

    at.run()
    assert at.selectbox[0].value == options[index]
    assert at.selectbox[0].index == index % len(options)


def test_selectbox_select_index_none_option() -> None:
    """select_index picks an option that is None instead of keeping the default."""

    def script():
        import streamlit as st

        st.selectbox("selectbox", ["a", None], format_func=lambda o: f"Option: {o}")

    at = AppTest.from_function(script).run()
    assert at.selectbox[0].value == "a"

    at.selectbox[0].select_index(1)
    assert at.selectbox[0].index == 1
    assert at.selectbox[0].value is None

    at.run()
    assert at.selectbox[0].value is None


def test_selectbox_set_value_replaces_select_index() -> None:
    """A later set_value replaces the option picked by select_index."""

    def script():
        import streamlit as st

        st.selectbox("selectbox", [1, 2, 3], format_func=lambda o: f"Num: {o}")

    at = AppTest.from_function(script).run()

    at.selectbox[0].select_index(1).set_value(3).run()
    assert at.selectbox[0].value == 3


def test_selectbox_select_index_keeps_value_when_options_change() -> None:
    """A reference fetched before the run keeps the picked option."""

    def script():
        import streamlit as st

        options = st.session_state.get("options", ["a", "b", "c"])
        st.selectbox("selectbox", options, key="selectbox")

    at = AppTest.from_function(script).run()
    selectbox = at.selectbox[0]

    at.session_state["options"] = ["c"]
    selectbox.select_index(2).run()
    assert selectbox.value == "c"
    assert at.selectbox[0].value == "c"


def test_selectbox_select_index_in_form() -> None:
    """A select_index pick in a form reaches the app only on submit."""

    def script():
        import streamlit as st

        with st.form("form"):
            year = st.selectbox("year", [2021, 2022], format_func=lambda y: f"FY{y}")
            st.form_submit_button()
        st.text(year)

    at = AppTest.from_function(script).run()

    at.selectbox[0].select_index(1)
    at.run()
    assert at.text[0].value == "2021"

    at.selectbox[0].select_index(1)
    at.button[0].click().run()
    assert at.text[0].value == "2022"


def test_format_func_accepts_formatted_labels():
    """Selection widgets accept already-formatted labels via format_func (#9476)."""
    expected_inventories = [
        {"id_inventory": 1, "description": "Inventory 1"},
        {"id_inventory": 2, "description": "Inventory 2"},
        {"id_inventory": 3, "description": "Inventory 3"},
    ]

    def script():
        import streamlit as st

        inventories = [
            {"id_inventory": 1, "description": "Inventory 1"},
            {"id_inventory": 2, "description": "Inventory 2"},
            {"id_inventory": 3, "description": "Inventory 3"},
        ]

        selected_items = st.multiselect(
            "Multi inventory",
            inventories,
            format_func=lambda x: x["description"],
            key="multi_inventory",
        )
        st.button(
            "Run multi",
            disabled=not selected_items,
            key="multi_button",
            on_click=lambda: st.session_state.update(multi_clicked=True),
        )

        selected_item = st.selectbox(
            "Single inventory",
            inventories,
            format_func=lambda x: x["description"],
            key="single_inventory",
        )
        st.button(
            "Run single",
            disabled=selected_item["description"] == "Inventory 1",
            key="single_button",
        )

        st.radio(
            "Radio inventory",
            inventories,
            format_func=lambda x: x["description"],
            key="radio_inventory",
        )

        st.segmented_control(
            "Segmented inventory",
            inventories,
            format_func=lambda x: x["description"],
            key="segmented_inventory",
        )

    at = AppTest.from_function(script).run()

    # The "Run multi" button is disabled until an item is selected, so it must
    # re-register as enabled in a separate run before it can be clicked: disabled-
    # widget callbacks are suppressed server-side, and callbacks run against the
    # previous run's metadata. This mirrors the browser, where a disabled button
    # cannot be clicked until a rerun enables it.
    at = at.multiselect("multi_inventory").set_value(["Inventory 1"]).run()
    at = at.button("multi_button").click().run()

    assert at.session_state.multi_clicked
    assert at.multiselect("multi_inventory").value == [expected_inventories[0]]
    assert at.multiselect("multi_inventory").indices == [0]
    assert not at.button("multi_button").disabled

    at = at.selectbox("single_inventory").set_value("Inventory 2").run()

    assert at.selectbox("single_inventory").value == expected_inventories[1]
    assert at.selectbox("single_inventory").index == 1
    assert not at.button("single_button").disabled

    at = at.radio("radio_inventory").set_value("Inventory 3").run()

    assert at.radio("radio_inventory").value == expected_inventories[2]
    assert at.radio("radio_inventory").index == 2

    at = at.segmented_control("segmented_inventory").set_value("Inventory 1").run()

    assert at.segmented_control("segmented_inventory").value == expected_inventories[0]
    assert not at.exception


def test_format_value_for_widget_error_semantics():
    """_format_value_for_widget falls back only for string labels, else re-raises."""

    def format_func(value: dict[str, str]) -> str:
        return value["description"]

    # Raw option formats normally.
    assert format_func({"description": "Inventory 1"}) == "Inventory 1"
    assert (
        _format_value_for_widget(format_func, {"description": "Inventory 1"})
        == "Inventory 1"
    )

    # Formatted string label is accepted.
    assert _format_value_for_widget(format_func, "Inventory 1") == "Inventory 1"

    # Non-string value with a raising format_func is a real bug and must propagate.
    with pytest.raises(TypeError):
        _format_value_for_widget(format_func, 123)


def test_select_slider():
    script = AppTest.from_string(
        """
        import streamlit as st

        options=['red', 'orange', 'yellow', 'green', 'blue', 'indigo', 'violet']
        st.select_slider("single", options=options, value='green')
        st.select_slider("range", options=options, value=['red', 'blue'])
        """,
    )
    sr = script.run()
    assert sr.select_slider[0].value == "green"
    assert sr.select_slider[1].value == ("red", "blue")

    sr2 = sr.select_slider[0].set_value("violet").run()
    sr3 = sr2.select_slider[1].set_range("orange", "yellow").run()
    assert sr3.select_slider[0].value == "violet"
    assert sr3.select_slider[1].value == ("orange", "yellow")

    # A reversed range is dropped, as it is from a browser, which never sends one.
    sr4 = sr3.select_slider[1].set_range("blue", "red").run()
    assert sr4.select_slider[1].value == ("orange", "yellow")

    repr(sr.select_slider[0])


def test_select_slider_ints():
    def script():
        import streamlit as st

        st.select_slider("What is your favorite small prime?", options=[2, 3, 5, 7])
        st.select_slider(
            "Best number range?", options=list(range(10)), value=[0, 1], key="range"
        )

    at = AppTest.from_function(script).run()
    assert at.select_slider[0].value == 2
    assert at.select_slider[1].value == (0, 1)

    at.select_slider[0].set_value(5)
    at.select_slider[1].set_value([7, 9]).run()
    assert at.select_slider[0].value == 5
    assert at.select_slider[1].value == (7, 9)


def test_access_methods():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.sidebar.radio("foo", options=["a", "b", "c"])
        st.radio("bar", options=[1, 2, 3])
        """,
    )
    sr = script.run()
    assert len(sr.radio) == 2
    assert sr.sidebar.radio[0].value == "a"
    assert sr.main.radio[0].value == 1

    repr(sr.radio[0])


def test_slider():
    script = AppTest.from_string(
        """
        import streamlit as st
        from datetime import datetime, time

        st.slider("defaults")
        st.slider("int", min_value=-100, max_value=100, step=5, value=10)
        st.slider("time", value=(time(11, 30), time(12, 45)))
        st.slider("datetime", value=datetime(2020, 1, 1, 9, 30))
        st.slider("float", min_value=0.0, max_value=1.0, step=0.01)
        """,
    )
    sr = script.run()
    s = sr.slider
    assert s[0].value == 0
    assert s[1].value == 10
    assert s[2].value == (time(11, 30), time(12, 45))
    assert s[3].value == datetime(2020, 1, 1, 9, 30)
    assert s[4].value == 0.0

    sr2 = sr.slider[1].set_value(50).run()
    sr3 = sr2.slider[2].set_range(time(12, 0), time(12, 15)).run()
    sr4 = sr3.slider[3].set_value(datetime(2020, 1, 10, 8, 0)).run()
    sr5 = sr4.slider[4].set_value(0.1).run()
    s = sr5.slider
    assert s[0].value == 0
    assert s[1].value == 50
    assert s[2].value == (time(12, 0), time(12, 15))
    assert s[3].value == datetime(2020, 1, 10, 8, 0)
    assert s[4].value == 0.1

    # Verify that creating the reprs does not throw
    repr(sr.slider[0])


def test_status():
    def script():
        import streamlit as st

        # Not using `with` because exiting that changes status to "complete"
        running = st.status("running status", state="running")
        running.text("waiting")

        with st.status("complete status", state="complete"):
            st.text("yay")

        with st.status("error status", state="error"):
            st.text("oh no")

    at = AppTest.from_function(script).run()
    assert len(at.status) == 3
    assert at.status[0].state == "running"
    assert at.status[1].state == "complete"
    assert at.status[2].state == "error"


def test_expander_with_icon_is_not_classified_as_status():
    """An expander with an icon stays in at.expander, not at.status.

    Status classification uses expandable.state, not the presence of an icon,
    so an icon that happens to match a status icon does not imply a status.
    """

    def script():
        import streamlit as st

        st.expander("expander with a status-like icon", icon=":material/check:")

    at = AppTest.from_function(script).run()
    assert len(at.status) == 0
    assert len(at.expander) == 1
    assert at.expander[0].label == "expander with a status-like icon"
    assert at.expander[0].icon == ":material/check:"


def test_table():
    def script():
        import numpy as np
        import pandas as pd

        import streamlit as st

        df = pd.DataFrame(
            index=[[0, 1], ["i1", "i2"]],
            columns=[[2, 3, 4], ["c1", "c2", "c3"]],
            data=np.arange(0, 6, 1).reshape(2, 3),
        )
        st.table(df)

    at = AppTest.from_function(script).run()
    df = pd.DataFrame(
        index=[[0, 1], ["i1", "i2"]],
        columns=[[2, 3, 4], ["c1", "c2", "c3"]],
        data=np.arange(0, 6, 1).reshape(2, 3),
    )
    assert at.table[0].value.equals(df)

    repr(at.table[0])


def test_tabs():
    def script():
        import streamlit as st

        t1, t2 = st.tabs(["cat", "dog"])
        with t1:
            st.text("meow")
        t2.text("woof")

    at = AppTest.from_function(script).run()
    assert len(at.tabs) == 2
    assert at.tabs[0].label == "cat"
    assert at.tabs[0].text[0].value == "meow"
    assert at.tabs[1].label == "dog"
    assert at.tabs[1].text[0].value == "woof"

    repr(at.tabs[0])


def test_text_area():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.text_area("label")
        st.text_area("with default", value="default", max_chars=20)
        """,
    )
    sr = script.run()

    assert sr.text_area[0].value == ""
    assert sr.text_area[1].value == "default"

    long_string = "".join(["this is a long string fragment."] * 10)
    sr.text_area[0].input(long_string)
    sr2 = sr.text_area[1].input(long_string).run()

    assert sr2.text_area[0].value == long_string
    assert sr2.text_area[1].value == "default"

    repr(sr.text_area[0])


def test_text_input():
    script = AppTest.from_string(
        """
        import streamlit as st

        st.text_input("label")
        st.text_input("with default", value="default", max_chars=20)
        """,
    )
    sr = script.run()

    assert sr.text_input[0].value == ""
    assert sr.text_input[1].value == "default"

    long_string = "".join(["this is a long string fragment."] * 10)
    sr.text_input[0].input(long_string)
    sr2 = sr.text_input[1].input(long_string).run()

    assert sr2.text_input[0].value == long_string
    assert sr2.text_input[1].value == "default"

    repr(sr.text_input[0])


def test_time_input():
    script = AppTest.from_string(
        """
        import streamlit as st
        from datetime import datetime, time, timedelta

        st.time_input("time", value=time(8, 30))
        st.time_input("datetime", value=datetime(2000,1,1, hour=17), step=3600)
        st.time_input("timedelta step", value=time(2), step=timedelta(minutes=1))
        """,
    )
    sr = script.run()
    assert not sr.exception
    assert [t.value for t in sr.time_input] == [
        time(8, 30),
        time(17),
        time(2),
    ]
    tis = sr.time_input
    tis[0].increment()
    tis[1].decrement()
    tis[2].increment()
    sr2 = sr.run()
    assert [t.value for t in sr2.time_input] == [
        time(8, 45),
        time(16),
        time(2, 1),
    ]

    repr(sr.time_input[0])


def test_toast():
    def script():
        import streamlit as st

        st.toast("first")
        st.write("something in the main area")
        st.toast("second")

    at = AppTest.from_function(script).run()
    assert at.toast.len == 2
    assert at.toast.values == ["first", "second"]


def test_toggle():
    def script():
        import streamlit as st

        on = st.toggle("Activate feature")
        if on:
            st.write("Feature activated!")

    at = AppTest.from_function(script).run()
    assert at.toggle[0].value is False

    at.toggle[0].set_value(True).run()
    assert at.toggle[0].value is True

    repr(at.toggle[0])


def test_short_timeout():
    script = AppTest.from_string(
        """
        import time
        import streamlit as st

        st.write("start")
        time.sleep(0.5)
        st.write("end")
        """
    )
    with pytest.raises(RuntimeError):
        script.run(timeout=0.2)


def test_state_access():
    def script():
        import streamlit as st

        if "foo" not in st.session_state:
            st.session_state.foo = "bar"
        st.write(st.session_state.foo)

    at = AppTest.from_function(script).run()
    assert at.markdown[0].value == "bar"

    at.session_state["foo"] = "baz"
    at.run()
    assert at.markdown[0].value == "baz"

    at.session_state.foo = "quux"
    at.run()
    assert at.markdown[0].value == "quux"


def test_feedback_element():
    """Test Feedback widget used by st.feedback."""

    def script():
        import streamlit as st

        # st.feedback creates a feedback widget
        st.feedback("thumbs")
        st.feedback("stars")

    at = AppTest.from_function(script).run()
    # Feedback widgets use their own feedback element
    # The feedback element does not have a select/unselect but we can test it exists
    assert len(at.get("feedback")) == 2

    result = repr(at.get("feedback")[0])
    assert "Feedback" in result


def test_unknown_element():
    """Test UnknownElement handles new/unrecognized element types gracefully."""

    # UnknownElement is used internally when an element type isn't recognized
    # We can't easily test it directly without mocking, but we can verify
    # that accessing elements through the testing framework works
    def script():
        import streamlit as st

        st.write("Hello")

    at = AppTest.from_function(script).run()
    # markdown elements are recognized, not unknown
    assert at.markdown[0].value == "Hello"


def test_parse_tree_unknown_proto_subtypes_become_unknown_element() -> None:
    """Unknown markdown, heading, alert, and slider subtypes parse as UnknownElement."""

    def element_msg(index: int) -> ForwardMsg:
        msg = ForwardMsg()
        msg.metadata.delta_path.extend([0, index])
        return msg

    code_msg = element_msg(0)
    code_msg.delta.new_element.markdown.body = "print('hi')"
    code_msg.delta.new_element.markdown.element_type = MarkdownProto.Type.CODE

    heading_msg = element_msg(1)
    heading_msg.delta.new_element.heading.body = "Section"
    heading_msg.delta.new_element.heading.tag = "h4"

    alert_msg = element_msg(2)
    alert_msg.delta.new_element.alert.body = "unused format"
    alert_msg.delta.new_element.alert.format = AlertProto.Format.UNUSED

    slider_msg = element_msg(3)
    slider_msg.delta.new_element.slider.label = "pager"
    slider_msg.delta.new_element.slider.type = SliderProto.Type.UNSPECIFIED

    tree = parse_tree_from_messages([code_msg, heading_msg, alert_msg, slider_msg])
    nodes = [tree.main[i] for i in range(4)]

    assert all(isinstance(node, UnknownElement) for node in nodes)
    assert [node.type for node in nodes] == ["markdown", "heading", "alert", "slider"]
    assert nodes[0].value == "print('hi')"
    assert nodes[1].value == "Section"
    assert nodes[2].value == "unused format"

    # Slider proto has ``set_value: bool``. Without the Element.__getattr__
    # guard that field would be returned as a non-callable.
    with pytest.raises(
        AppTestError, match=r"set_value\(\) is not supported for slider"
    ):
        nodes[3].set_value(1)


def test_inspectable_elements_reject_unsupported_interactions() -> None:
    """Inspectable-only nodes reject set_value and click with AppTestError.

    ``st.plotly_chart`` is an untyped element. Typed ``Markdown`` is covered
    too.
    """

    def script():
        import streamlit as st

        st.plotly_chart(
            {"data": [{"x": [1], "y": [2], "type": "scatter"}]},
            key="chart",
            on_select="rerun",
        )
        st.markdown("hi")

    at = AppTest.from_function(script).run()
    node = at.get("plotly_chart")[0]
    assert isinstance(node, UnknownElement)
    assert node.key == "chart"

    inspectable_guidance = (
        "AppTest can inspect this element but does not implement "
        "interactions for it. Set its value through at.session_state if it "
        "has a key, or use a Playwright e2e test."
    )
    with pytest.raises(AppTestError) as set_value_info:
        node.set_value({"selection": {}})
    assert str(set_value_info.value) == (
        "set_value() is not supported for plotly_chart (key='chart'). "
        f"{inspectable_guidance}"
    )
    with pytest.raises(AppTestError) as click_info:
        node.click()
    assert str(click_info.value) == (
        f"click() is not supported for plotly_chart (key='chart'). {inspectable_guidance}"
    )
    with pytest.raises(AppTestError) as markdown_info:
        at.markdown[0].set_value("nope")
    assert str(markdown_info.value) == (
        f"set_value() is not supported for markdown. {inspectable_guidance}"
    )


def test_audio_input_records_one_wav() -> None:
    """``st.audio_input`` accepts one WAV and keeps it across reruns."""

    def script():
        import streamlit as st

        st.session_state.setdefault("changes", 0)

        def on_change() -> None:
            st.session_state.changes += 1

        audio = st.audio_input("Mic", key="mic", sample_rate=48000, on_change=on_change)
        st.sidebar.audio_input("Side", key="side", sample_rate=None)
        if audio is None:
            st.text("empty")
        else:
            st.text(f"name={audio.name}")
            st.text(f"type={audio.type}")
            st.text(f"bytes={audio.getvalue()!r}")

    at = AppTest.from_function(script).run()
    mic = at.audio_input(key="mic")
    assert mic.value is None
    assert mic.label == "Mic"
    assert mic.sample_rate == 48000
    assert at.sidebar.audio_input(key="side").sample_rate is None
    assert at.session_state["mic"] is None
    assert at.text[0].value == "empty"
    assert at.get("audio_input")[0] is mic

    at = mic.set_value(("clip.wav", b"RIFF", "audio/wav")).run()
    recorded = at.audio_input(key="mic").value
    assert recorded is not None
    assert recorded.name == "clip.wav"
    assert recorded.type == "audio/wav"
    assert recorded.getvalue() == b"RIFF"
    assert at.session_state["mic"].getvalue() == b"RIFF"
    assert at.session_state["changes"] == 1
    assert at.text[0].value == "name=clip.wav"
    assert at.text[2].value == "bytes=b'RIFF'"

    recorder = at.audio_input(key="mic")
    committed = recorder.value
    assert committed is not None
    assert committed.getvalue() == b"RIFF"
    recorder.upload("first.wav", b"one")
    recorder.upload("other.WAV", b"more", mime_type="Audio/WAV")
    assert recorder.value is committed
    recorder.run()
    assert at.audio_input(key="mic").value.name == "other.WAV"
    assert at.audio_input(key="mic").value.type == "audio/wav"
    assert at.audio_input(key="mic").value.getvalue() == b"more"
    assert at.session_state["changes"] == 2

    at.run()
    assert at.audio_input(key="mic").value.getvalue() == b"more"
    assert at.session_state["changes"] == 2

    recorder = at.audio_input(key="mic")
    recorder_repr = repr(recorder)
    assert recorder_repr.startswith("AudioInput(")
    assert "sample_rate=48000" in recorder_repr
    with pytest.raises(
        AppTestError, match=r"click\(\) is not supported for audio_input \(key='mic'\)"
    ):
        recorder.click()

    at.audio_input(key="mic").clear().run()
    assert at.audio_input(key="mic").value is None
    assert at.session_state["mic"] is None
    assert at.text[0].value == "empty"
    assert at.session_state["changes"] == 3


@pytest.mark.parametrize(
    ("value", "match"),
    [
        (("notes.txt", b"hi", "audio/wav"), r"\.wav"),
        (("clip.wav", b"hi", "text/plain"), "audio/wav"),
        (
            [("a.wav", b"a", "audio/wav"), ("b.wav", b"b", "audio/wav")],
            "list is not accepted",
        ),
        (("clip.wav", "RIFF", "audio/wav"), "Got tuple"),
        (b"raw-bytes", "Got bytes"),
    ],
    ids=["wrong_extension", "wrong_mime", "multiple_files", "str_content", "raw_bytes"],
)
def test_audio_input_rejects_invalid_recordings(value: Any, match: str) -> None:
    """Invalid recordings raise AppTestError and leave the widget empty."""

    def script():
        import streamlit as st

        st.audio_input("Mic", key="mic")

    at = AppTest.from_function(script).run()
    with pytest.raises(AppTestError, match=match):
        at.audio_input(key="mic").set_value(value)
    assert at.audio_input(key="mic").value is None


def test_audio_input_disabled_rejects_update() -> None:
    """A disabled audio_input widget cannot accept a recording or be cleared."""

    at = AppTest.from_string(
        "import streamlit as st\nst.audio_input('Mic', disabled=True, key='mic')\n"
    ).run()
    with pytest.raises(AppTestError, match="disabled"):
        at.audio_input(key="mic").upload("clip.wav", b"hi")
    with pytest.raises(AppTestError, match="disabled"):
        at.audio_input(key="mic").clear()


def test_audio_input_form_applies_only_on_submit() -> None:
    """A form recording stays uncommitted until submit.

    ``clear_on_submit`` clears it on the next submit.
    """

    def script() -> None:
        import streamlit as st

        with st.form("rec-form", clear_on_submit=True):
            audio = st.audio_input("Mic")
            st.form_submit_button("Submit")
        st.button("Outside")
        st.text("yes" if audio is not None else "no")

    at = AppTest.from_function(script).run()
    at.audio_input[0].set_value(("a.wav", b"hi", "audio/wav")).run()
    assert at.text[0].value == "no"

    at.audio_input[0].set_value(("a.wav", b"hi", "audio/wav"))
    at.button[0].click().run()
    assert at.text[0].value == "yes"
    assert at.audio_input[0].value.getvalue() == b"hi"

    at.button[1].click().run()
    assert at.text[0].value == "yes"

    at.button[0].click().run()
    assert at.text[0].value == "no"


def test_camera_input_captures_one_jpeg() -> None:
    """One JPEG is committed on run, replaced by upload, kept across reruns, and cleared."""

    def script():
        import streamlit as st

        st.session_state.setdefault("changes", 0)

        def on_change() -> None:
            st.session_state.changes += 1

        photo = st.camera_input(
            "Cam", key="cam", resolution="720p", on_change=on_change
        )
        st.sidebar.camera_input("Side", key="side")
        if photo is None:
            st.text("empty")
        else:
            st.text(f"name={photo.name}")
            st.text(f"type={photo.type}")
            st.text(f"bytes={photo.getvalue()!r}")

    at = AppTest.from_function(script).run()
    cam = at.camera_input(key="cam")
    assert cam.value is None
    assert cam.label == "Cam"
    assert cam.resolution == "720p"
    assert at.sidebar.camera_input(key="side").resolution is None
    assert at.session_state["cam"] is None
    assert at.text[0].value == "empty"
    assert at.get("camera_input")[0] is cam

    at = cam.set_value(("shot.jpg", b"jpeg", "image/jpeg")).run()
    captured = at.camera_input(key="cam").value
    assert captured is not None
    assert captured.name == "shot.jpg"
    assert captured.type == "image/jpeg"
    assert captured.getvalue() == b"jpeg"
    assert at.session_state["cam"].getvalue() == b"jpeg"
    assert at.session_state["changes"] == 1
    assert at.text[0].value == "name=shot.jpg"
    assert at.text[2].value == "bytes=b'jpeg'"

    camera = at.camera_input(key="cam")
    committed = camera.value
    assert committed is not None
    assert committed.getvalue() == b"jpeg"
    camera.upload("first.jpg", b"one")
    camera.upload("other.JPG", b"more", mime_type="Image/JPEG")
    assert camera.value is committed
    camera.run()
    replaced = at.camera_input(key="cam").value
    assert replaced is not None
    assert replaced.name == "other.JPG"
    assert replaced.type == "image/jpeg"
    assert replaced.getvalue() == b"more"
    assert at.session_state["changes"] == 2

    at.run()
    assert at.camera_input(key="cam").value.getvalue() == b"more"
    assert at.session_state["changes"] == 2

    camera = at.camera_input(key="cam")
    camera_repr = repr(camera)
    assert camera_repr.startswith("CameraInput(")
    assert "resolution='720p'" in camera_repr
    with pytest.raises(
        AppTestError, match=r"click\(\) is not supported for camera_input \(key='cam'\)"
    ):
        camera.click()

    at.camera_input(key="cam").clear().run()
    assert at.camera_input(key="cam").value is None
    assert at.session_state["cam"] is None
    assert at.text[0].value == "empty"
    assert at.session_state["changes"] == 3


@pytest.mark.parametrize(
    ("value", "match"),
    [
        (("shot.jpeg", b"hi", "image/jpeg"), r"\.jpg"),
        (("shot.jpg", b"hi", "image/png"), "image/jpeg"),
        (
            [("a.jpg", b"a", "image/jpeg"), ("b.jpg", b"b", "image/jpeg")],
            "list is not accepted",
        ),
        (("shot.jpg", "jpeg", "image/jpeg"), "Got tuple"),
        (b"raw-bytes", "Got bytes"),
    ],
    ids=[
        "jpeg_extension",
        "wrong_mime",
        "multiple_files",
        "str_content",
        "raw_bytes",
    ],
)
def test_camera_input_rejects_invalid_photos(value: Any, match: str) -> None:
    """Invalid photos raise AppTestError and leave the widget empty."""

    def script():
        import streamlit as st

        st.camera_input("Cam", key="cam")

    at = AppTest.from_function(script).run()
    with pytest.raises(AppTestError, match=match):
        at.camera_input(key="cam").set_value(value)
    assert at.camera_input(key="cam").value is None


def test_camera_input_disabled_rejects_update() -> None:
    """A disabled camera_input widget cannot accept a photo or be cleared."""

    at = AppTest.from_string(
        "import streamlit as st\nst.camera_input('Cam', disabled=True, key='cam')\n"
    ).run()
    with pytest.raises(AppTestError, match="disabled"):
        at.camera_input(key="cam").upload("shot.jpg", b"hi")
    with pytest.raises(AppTestError, match="disabled"):
        at.camera_input(key="cam").clear()


def test_camera_input_form_applies_only_on_submit() -> None:
    """A form photo stays uncommitted until submit.

    ``clear_on_submit`` clears it on the next submit.
    """

    def script() -> None:
        import streamlit as st

        with st.form("cam-form", clear_on_submit=True):
            photo = st.camera_input("Cam")
            st.form_submit_button("Submit")
        st.button("Outside")
        st.text("yes" if photo is not None else "no")

    at = AppTest.from_function(script).run()
    at.camera_input[0].set_value(("a.jpg", b"hi", "image/jpeg")).run()
    assert at.text[0].value == "no"

    at.camera_input[0].set_value(("a.jpg", b"hi", "image/jpeg"))
    at.button[0].click().run()
    assert at.text[0].value == "yes"
    assert at.camera_input[0].value.getvalue() == b"hi"

    at.button[1].click().run()
    assert at.text[0].value == "yes"

    at.button[0].click().run()
    assert at.text[0].value == "no"


def test_pagination_set_value_selects_page() -> None:
    """``st.pagination`` is a typed widget: page changes apply on ``.run()``."""

    def script():
        import streamlit as st

        st.session_state.setdefault("changes", 0)

        def on_change() -> None:
            st.session_state.changes += 1

        page = st.pagination(5, key="pager", on_change=on_change)
        st.pagination(3, default=2, key="other")
        st.sidebar.pagination(4, key="side")
        st.text(f"page={page}")

    at = AppTest.from_function(script).run()
    assert not at.exception
    pager = at.pagination(key="pager")
    assert pager.value == 1
    assert pager.key == "pager"
    assert at.pagination(key="other").value == 2
    assert at.sidebar.pagination(key="side").value == 1
    assert at.session_state["pager"] == 1
    assert at.get("pagination")[0].value == 1

    at = pager.select(3).run()
    assert at.pagination(key="pager").value == 3
    assert at.session_state["pager"] == 3
    assert at.session_state["changes"] == 1
    assert at.text[0].value == "page=3"

    at = at.pagination(key="pager").set_value(5).run()
    assert at.pagination(key="pager").value == 5
    assert at.session_state["changes"] == 2

    at.pagination(key="pager").set_value(5).run()
    assert at.session_state["changes"] == 2

    with pytest.raises(
        AppTestError,
        match=(
            r"click\(\) is not supported for pagination \(key='pager'\)\. "
            r"Use set_value\(\) or one of this widget's typed interaction methods\."
        ),
    ):
        at.pagination(key="pager").click()

    pager = at.pagination(key="pager")
    pager_repr = repr(pager)
    assert pager_repr.startswith("Pagination(")
    assert "num_pages=5" in pager_repr
    assert "default=1" in pager_repr
    assert pager.num_pages == 5
    assert pager.default == 1


@pytest.mark.parametrize("page", [6, 0, True, 2.0])
def test_pagination_rejects_invalid_page(page: Any) -> None:
    """Out-of-range pages, bools, and non-ints raise AppTestError."""

    def script():
        import streamlit as st

        st.pagination(5, key="pager")

    at = AppTest.from_function(script).run()
    with pytest.raises(AppTestError, match=r"between 1 and 5"):
        at.pagination(key="pager").set_value(page)
    assert at.pagination(key="pager").value == 1


def test_pagination_invalid_session_state_restores_default() -> None:
    """A non-page in session state runs and lands on the declared default."""

    def script():
        import streamlit as st

        page = st.pagination(5, default=2, key="pager")
        st.text(f"page={page}")

    at = AppTest.from_function(script).run()
    assert at.pagination(key="pager").value == 2

    at.session_state["pager"] = 4
    at = at.run()
    assert at.pagination(key="pager").value == 4

    at.session_state["pager"] = "nope"
    at = at.run()
    assert not at.exception
    assert at.pagination(key="pager").value == 2
    assert at.text[0].value == "page=2"

    at.session_state["pager"] = True
    at = at.run()
    assert not at.exception
    assert at.pagination(key="pager").value == 2
    assert at.session_state["pager"] == 2

    at.session_state["pager"] = 10**100
    at = at.run()
    assert not at.exception
    assert at.pagination(key="pager").value == 2

    at.session_state["pager"] = 4
    at = at.run()
    del at.session_state["pager"]
    at = at.run()
    assert not at.exception
    assert at.pagination(key="pager").value == 2
    assert at.session_state["pager"] == 2


def test_pagination_disabled_rejects_update() -> None:
    """A disabled pagination widget cannot change pages."""

    def script():
        import streamlit as st

        st.pagination(5, disabled=True, key="pager")

    at = AppTest.from_function(script).run()
    with pytest.raises(AppTestError, match="disabled"):
        at.pagination(key="pager").set_value(2)
    with pytest.raises(AppTestError, match="disabled"):
        at.pagination(key="pager").select(2)
    at = at.run()
    assert at.pagination(key="pager").value == 1


def test_pagination_in_form_applies_on_submit() -> None:
    """Form pagination stays uncommitted until that form's submit button runs."""

    def script():
        import streamlit as st

        with st.form("pages"):
            page = st.pagination(5, key="pager")
            st.form_submit_button("Go")
        st.text(f"page={page}")

    at = AppTest.from_function(script).run()
    at.pagination(key="pager").set_value(4)
    assert at.pagination(key="pager").value == 4
    at = at.run()
    assert at.pagination(key="pager").value == 1
    assert at.text[0].value == "page=1"

    at.pagination(key="pager").set_value(4)
    at = at.form_submit_button[0].click().run()
    assert at.pagination(key="pager").value == 4
    assert at.text[0].value == "page=4"


def test_pagination_form_clear_on_submit_resets_to_default() -> None:
    """The next submit after clear_on_submit restores the declared default page."""

    def script():
        import streamlit as st

        with st.form("pages", clear_on_submit=True):
            page = st.pagination(5, default=2, key="pager")
            st.form_submit_button("Go")
        st.text(f"page={page}")

    at = AppTest.from_function(script).run()
    assert at.pagination(key="pager").value == 2
    at.pagination(key="pager").set_value(4)
    at = at.form_submit_button[0].click().run()
    assert at.text[0].value == "page=4"

    at = at.form_submit_button[0].click().run()
    assert at.pagination(key="pager").value == 2
    assert at.text[0].value == "page=2"


def test_typed_widget_without_click_raises_app_test_error() -> None:
    """Typed widgets without click() point testers at set_value()."""

    def script():
        import streamlit as st

        st.checkbox("ok")

    at = AppTest.from_function(script).run()
    with pytest.raises(
        AppTestError,
        match=(
            r"click\(\) is not supported for checkbox\. "
            r"Use set_value\(\) or one of this widget's typed interaction methods\."
        ),
    ):
        at.checkbox[0].click()


def test_element_list_equality():
    """Test ElementList equality comparison."""

    def script():
        import streamlit as st

        st.button("button1")
        st.checkbox("checkbox1")

    at = AppTest.from_function(script).run()

    # Same list should be equal
    buttons1 = at.button
    buttons2 = at.button
    assert buttons1 == buttons2

    # Different lists should not be equal
    assert buttons1 != at.checkbox


def test_widget_list_call_by_key():
    """Test WidgetList can retrieve widget by key."""

    def script():
        import streamlit as st

        st.button("button1", key="btn1")
        st.button("button2", key="btn2")

    at = AppTest.from_function(script).run()

    # Access by key
    btn = at.button("btn1")
    assert btn.label == "button1"

    btn2 = at.button("btn2")
    assert btn2.label == "button2"


def test_widget_list_call_by_key_not_found():
    """Test WidgetList raises KeyError for missing key."""

    def script():
        import streamlit as st

        st.button("button1", key="btn1")

    at = AppTest.from_function(script).run()

    with pytest.raises(KeyError):
        at.button("nonexistent")


def test_file_uploader_single():
    """Test st.file_uploader with single file upload."""

    def script():
        import streamlit as st

        uploaded_file = st.file_uploader("Upload a file")
        if uploaded_file is not None:
            st.write(f"Uploaded: {uploaded_file.name}")
            st.write(f"Size: {uploaded_file.size}")
            st.write(f"Type: {uploaded_file.type}")
            content = uploaded_file.read().decode("utf-8")
            st.write(f"Content: {content}")

    at = AppTest.from_function(script).run()
    assert at.file_uploader[0].value is None
    assert len(at.text) == 0

    # Upload a file
    at.file_uploader[0].set_value(("test.txt", b"Hello, World!", "text/plain"))
    at.run()

    assert at.file_uploader[0].value is not None
    assert at.file_uploader[0].value.name == "test.txt"
    assert at.markdown[0].value == "Uploaded: test.txt"
    assert at.markdown[1].value == "Size: 13"
    assert at.markdown[2].value == "Type: text/plain"
    assert at.markdown[3].value == "Content: Hello, World!"

    # Verify repr does not throw
    repr(at.file_uploader[0])


def _multi_file_script():
    """Shared script for multi-file upload tests."""
    import streamlit as st

    files = st.file_uploader("Upload files", accept_multiple_files=True)
    if files:
        for f in files:
            st.write(f"File: {f.name}")


def test_file_uploader_multiple():
    """Test st.file_uploader with multiple file uploads."""
    at = AppTest.from_function(_multi_file_script).run()
    assert at.file_uploader[0].value == []
    assert at.file_uploader[0].accept_multiple_files is True

    # Upload multiple files using set_value
    at.file_uploader[0].set_value(
        [
            ("file1.txt", b"Content 1", "text/plain"),
            ("file2.txt", b"Content 2", "text/plain"),
        ]
    )
    at.run()

    assert len(at.file_uploader[0].value) == 2
    assert at.markdown[0].value == "File: file1.txt"
    assert at.markdown[1].value == "File: file2.txt"


def test_file_uploader_upload_method():
    """Test st.file_uploader with upload() method for chaining."""
    at = AppTest.from_function(_multi_file_script).run()

    # Use upload() method for chaining
    at.file_uploader[0].upload("doc1.txt", b"Doc 1", "text/plain")
    at.file_uploader[0].upload("doc2.txt", b"Doc 2", "text/plain")
    at.run()

    assert len(at.file_uploader[0].value) == 2
    assert at.markdown[0].value == "File: doc1.txt"
    assert at.markdown[1].value == "File: doc2.txt"


def test_file_uploader_clear():
    """Test st.file_uploader clear() method."""

    def script():
        import streamlit as st

        uploaded = st.file_uploader("Upload a file")
        if uploaded:
            st.write(f"Uploaded: {uploaded.name}")
        else:
            st.write("No file uploaded")

    at = AppTest.from_function(script).run()
    assert at.markdown[0].value == "No file uploaded"

    # Upload a file
    at.file_uploader[0].set_value(("test.txt", b"content", "text/plain"))
    at.run()
    assert at.markdown[0].value == "Uploaded: test.txt"

    # Clear the file
    at.file_uploader[0].clear()
    at.run()
    assert at.markdown[0].value == "No file uploaded"


def test_file_uploader_with_key():
    """Test st.file_uploader can be accessed by key."""

    def script():
        import streamlit as st

        st.file_uploader("First uploader", key="uploader1")
        st.file_uploader("Second uploader", key="uploader2")

    at = AppTest.from_function(script).run()

    assert at.file_uploader("uploader1").label == "First uploader"
    assert at.file_uploader("uploader2").label == "Second uploader"


def test_file_uploader_persists_across_runs():
    """Test that uploaded files persist across subsequent runs without re-setting."""

    def script():
        import streamlit as st

        uploaded_file = st.file_uploader("Upload a file")
        if uploaded_file is not None:
            st.write(f"Uploaded: {uploaded_file.name}")
            content = uploaded_file.read().decode("utf-8")
            st.write(f"Content: {content}")
        else:
            st.write("No file uploaded")

        # Add a button to trigger reruns
        if st.button("Click me"):
            st.write("Button clicked")

    at = AppTest.from_function(script).run()
    assert at.markdown[0].value == "No file uploaded"

    # Upload a file
    at.file_uploader[0].set_value(("test.txt", b"Hello, World!", "text/plain"))
    at.run()

    assert at.file_uploader[0].value is not None
    assert at.file_uploader[0].value.name == "test.txt"
    assert at.markdown[0].value == "Uploaded: test.txt"
    assert at.markdown[1].value == "Content: Hello, World!"

    # Run again WITHOUT re-setting the file - it should persist
    at.run()

    assert at.file_uploader[0].value is not None
    assert at.file_uploader[0].value.name == "test.txt"
    assert at.markdown[0].value == "Uploaded: test.txt"
    assert at.markdown[1].value == "Content: Hello, World!"

    # Click the button and run - file should still persist
    at.button[0].click()
    at.run()

    assert at.file_uploader[0].value is not None
    assert at.file_uploader[0].value.name == "test.txt"
    assert at.markdown[0].value == "Uploaded: test.txt"
    assert "Button clicked" in [m.value for m in at.markdown]


def test_file_uploader_multiple_persists_across_runs():
    """Test that multiple uploaded files persist across subsequent runs."""

    def script():
        import streamlit as st

        files = st.file_uploader("Upload files", accept_multiple_files=True)
        if files:
            for f in files:
                st.write(f"File: {f.name}")
        else:
            st.write("No files uploaded")

    at = AppTest.from_function(_multi_file_script).run()
    assert at.file_uploader[0].value == []

    # Upload multiple files
    at.file_uploader[0].set_value(
        [
            ("file1.txt", b"Content 1", "text/plain"),
            ("file2.txt", b"Content 2", "text/plain"),
        ]
    )
    at.run()

    assert len(at.file_uploader[0].value) == 2
    assert at.markdown[0].value == "File: file1.txt"
    assert at.markdown[1].value == "File: file2.txt"

    # Run again WITHOUT re-setting - files should persist
    at.run()

    assert len(at.file_uploader[0].value) == 2
    assert at.markdown[0].value == "File: file1.txt"
    assert at.markdown[1].value == "File: file2.txt"


def test_file_uploader_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A script can open an uploaded file through ``UploadedFile.path``."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def script():
        import os

        import streamlit as st

        uploaded = st.file_uploader("Upload a file")
        if uploaded is not None:
            with open(uploaded.path, "rb") as file:
                st.text(f"matches={file.read() == uploaded.getvalue()}")
            st.text(f"name={os.path.basename(uploaded.path)}")

    at = AppTest.from_function(script).run()
    at.file_uploader[0].set_value(
        ("photos/2024/scan.final.PDF", b"%PDF-1.7", "application/pdf")
    ).run()

    assert not at.exception
    assert at.text[0].value == "matches=True"
    assert at.text[1].value == "name=scan.final.PDF"


def test_segmented_control_with_none_default():
    """Test st.segmented_control with default=None works correctly. (Issue #11338)"""

    def script():
        import streamlit as st

        # Single-select with no default (None)
        result = st.segmented_control(
            "Choose option",
            options=["A", "B", "C"],
            default=None,
            key="single_select",
        )
        st.write(f"Selected: {result}")

    at = AppTest.from_function(script).run()

    # Verify the widget renders without error
    assert len(at.segmented_control) == 1
    assert at.segmented_control[0].value is None
    assert at.segmented_control[0].indices == []
    assert at.markdown[0].value == "Selected: None"

    # Verify selecting a value works
    at.segmented_control[0].select("B").run()
    assert at.segmented_control[0].value == "B"
    assert at.segmented_control[0].indices == [1]
    assert at.markdown[0].value == "Selected: B"


def test_pills_widget():
    """Test st.pills can be accessed via the pills property. (Issue #11361)"""

    def script():
        import streamlit as st

        selected = st.pills("Pick one", options=["X", "Y", "Z"], key="my_pills")
        st.write(f"Picked: {selected}")

    at = AppTest.from_function(script).run()

    # Verify pills property returns only pills widgets (filtered by style)
    assert len(at.pills) == 1
    assert len(at.button_group) == 1

    # Verify key lookup works
    assert at.pills("my_pills").value is None

    # Verify selection works
    at.pills[0].select("Y").run()
    assert at.pills[0].value == "Y"
    assert at.markdown[0].value == "Picked: Y"


def test_segmented_control_property():
    """Test st.segmented_control can be accessed via the segmented_control property."""

    def script():
        import streamlit as st

        result = st.segmented_control(
            "Options", options=["opt1", "opt2"], key="my_segmented"
        )
        st.write(f"Result: {result}")

    at = AppTest.from_function(script).run()

    # Verify segmented_control property returns only segmented_control widgets
    assert len(at.segmented_control) == 1
    assert len(at.button_group) == 1

    # Verify key lookup works
    assert at.segmented_control("my_segmented").value is None


def test_pills_and_segmented_control_filtering():
    """Test pills/segmented_control properties filter by style when both are on page."""

    def script():
        import streamlit as st

        # Render both widget types on the same page
        pills_val = st.pills("Pills label", options=["A", "B"], key="the_pills")
        seg_val = st.segmented_control("Seg label", options=["X", "Y"], key="the_seg")
        st.write(f"Pills: {pills_val}, Seg: {seg_val}")

    at = AppTest.from_function(script).run()

    # button_group should contain both widgets
    assert len(at.button_group) == 2

    # pills should only contain the pills widget
    assert len(at.pills) == 1
    assert at.pills("the_pills") is not None
    # segmented_control key should NOT be found in pills
    assert len([p for p in at.pills if p.key == "the_seg"]) == 0

    # segmented_control should only contain the segmented_control widget
    assert len(at.segmented_control) == 1
    assert at.segmented_control("the_seg") is not None
    # pills key should NOT be found in segmented_control
    assert len([s for s in at.segmented_control if s.key == "the_pills"]) == 0

    # Verify interaction with each widget type works correctly
    at.pills[0].select("B").run()
    assert at.pills[0].value == "B"
    assert at.segmented_control[0].value is None

    at.segmented_control[0].select("Y").run()
    assert at.segmented_control[0].value == "Y"
    assert at.pills[0].value == "B"  # Pills value should be unchanged


def test_bottom_container_query() -> None:
    """``at.bottom`` scopes queries to ``st.bottom``, like ``at.sidebar``."""

    def script() -> None:
        import streamlit as st

        st.pills("Main", ["a", "b"], key="main")
        st.bottom.pills("Bottom", ["x", "y"], key="bottom")
        st.chat_input("Ask", key="chat")

    at = AppTest.from_function(script).run()

    assert [p.key for p in at.bottom.pills] == ["bottom"]
    assert [p.key for p in at.main.pills] == ["main"]
    assert len(at.pills) == 2
    assert at.bottom.chat_input(key="chat") is not None
    assert len(at.main.chat_input) == 0

    at.bottom.pills(key="bottom").select("y").run()
    assert at.bottom.pills(key="bottom").value == "y"


def test_bottom_container_empty() -> None:
    """``at.bottom`` is an empty block when the app writes nothing to ``st.bottom``."""

    def script() -> None:
        import streamlit as st

        st.pills("Main", ["a", "b"])

    at = AppTest.from_function(script).run()

    assert len(at.bottom.pills) == 0


@pytest.mark.parametrize("command", ["pills", "segmented_control"])
def test_button_group_options_keep_leading_icon(command: str) -> None:
    """Options list the full labels, including a leading icon, and set_value accepts them."""

    def script(command: str) -> None:
        import streamlit as st

        choice = getattr(st, command)(
            "View",
            [":material/leaderboard: Compare regions", "🔥 Hot", ":material/map:"],
            key="view",
        )
        st.text(repr(choice))

    at = AppTest.from_function(script, args=(command,)).run()
    widget = getattr(at, command)(key="view")

    assert widget.options == [
        ":material/leaderboard: Compare regions",
        "🔥 Hot",
        ":material/map:",
    ]

    widget.set_value(widget.options[0]).run()
    assert at.text[0].value == "':material/leaderboard: Compare regions'"
    assert getattr(at, command)(key="view").indices == [0]


def test_button_group_set_value_rejects_unknown_option() -> None:
    """set_value rejects a value whose formatted label is not in ``options``."""

    def script() -> None:
        import streamlit as st

        st.pills(
            "View",
            [":material/leaderboard: Compare regions", "Plain"],
            selection_mode="multi",
            key="view",
        )

    at = AppTest.from_function(script).run()
    pills = at.pills(key="view")

    with pytest.raises(AppTestError, match="'Compare regions'"):
        pills.set_value(["Plain", "Compare regions"])
    assert pills.value == []

    with pytest.raises(AppTestError, match="'Missing'"):
        pills.select("Missing")


def test_segmented_control_single_set_value_rejects_unknown_option() -> None:
    """Single-select set_value names the command and keeps the value unchanged."""

    def script() -> None:
        import streamlit as st

        st.segmented_control(
            "View", [":material/map: Map", "Plain"], default="Plain", key="view"
        )

    at = AppTest.from_function(script).run()
    seg = at.segmented_control(key="view")

    with pytest.raises(
        AppTestError, match=r"Cannot set segmented_control \(key='view'\)"
    ):
        seg.set_value("Map")
    assert seg.value == "Plain"


def test_button_group_set_value_accepts_raw_option_and_label() -> None:
    """set_value accepts both the raw option and its formatted label."""

    def script() -> None:
        import streamlit as st

        labels = {0: ":material/zoom_in: Zoom in", 1: ":material/zoom_out: Zoom out"}
        choice = st.pills("Zoom", [0, 1], format_func=labels.__getitem__, key="z")
        st.text(repr(choice))

    at = AppTest.from_function(script).run()

    at.pills(key="z").set_value(1).run()
    assert at.text[0].value == "1"

    at.pills(key="z").set_value(":material/zoom_in: Zoom in").run()
    assert at.text[0].value == "0"


def test_dataframe_key():
    """Test st.dataframe key is accessible for interactive dataframes. (Issue #12199)"""

    def script():
        import pandas as pd

        import streamlit as st

        df1 = pd.DataFrame({"col1": [1, 2], "col2": [3, 4]})
        df2 = pd.DataFrame({"colA": ["a", "b"], "colB": ["c", "d"]})

        # Interactive dataframes with on_select have the key stored in proto.id
        st.dataframe(df1, key="first_df", on_select="rerun")
        st.dataframe(df2, key="second_df", on_select="rerun")

    at = AppTest.from_function(script).run()

    # Verify key is accessible for interactive dataframes
    assert at.dataframe[0].key == "first_df"
    assert at.dataframe[1].key == "second_df"


def test_dataframe_non_interactive_has_no_key():
    """Test non-interactive st.dataframe has None key (expected behavior)."""

    def script():
        import pandas as pd

        import streamlit as st

        df = pd.DataFrame({"col1": [1, 2]})
        # Non-interactive dataframe - key param is accepted but not stored in proto
        st.dataframe(df, key="my_df")

    at = AppTest.from_function(script).run()

    # Non-interactive dataframes don't store the key in proto.id
    assert at.dataframe[0].key is None


def test_data_editor_filters_read_only_dataframes() -> None:
    """``at.data_editor`` lists dataframes whose editing mode is not ``"read_only"``.

    Selection dataframes stay on ``at.dataframe`` only. Disabled editors stay
    in this collection because ``editing_mode``, not ``disabled``, selects them.
    """

    def script() -> None:
        import pandas as pd

        import streamlit as st

        df = pd.DataFrame({"a": [1, 2]})
        st.dataframe(df)
        st.dataframe(df, key="selectable", on_select="rerun")
        st.data_editor(df, key="fixed-editor")
        st.data_editor(df, key="dynamic-editor", num_rows="dynamic")
        st.data_editor(df, key="add-editor", num_rows="add")
        st.data_editor(df, key="delete-editor", num_rows="delete")
        st.data_editor(df, key="disabled-editor", disabled=True)

    at = AppTest.from_function(script).run()
    assert [(frame.key, frame.editing_mode) for frame in at.dataframe] == [
        (None, "read_only"),
        ("selectable", "read_only"),
        ("fixed-editor", "fixed"),
        ("dynamic-editor", "dynamic"),
        ("add-editor", "add"),
        ("delete-editor", "delete"),
        ("disabled-editor", "fixed"),
    ]
    assert [(editor.key, editor.editing_mode) for editor in at.data_editor] == [
        ("fixed-editor", "fixed"),
        ("dynamic-editor", "dynamic"),
        ("add-editor", "add"),
        ("delete-editor", "delete"),
        ("disabled-editor", "fixed"),
    ]
    assert at.data_editor("dynamic-editor").value["a"].tolist() == [1, 2]
    assert list(at.get("data_editor")) == list(at.data_editor)


def test_data_editor_set_value_is_unsupported() -> None:
    """Cell edits are not an AppTest interaction and do not change the table."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        st.data_editor(pd.DataFrame({"a": [1, 2]}), key="editor")
        st.data_editor(pd.DataFrame({"a": [3]}))

    at = AppTest.from_function(script).run()
    with pytest.raises(AppTestError, match="edited_rows") as exc_info:
        at.data_editor[0].set_value(pd.DataFrame({"a": [9]}))
    message = str(exc_info.value)
    assert "set_value() is not supported for data_editor" in message
    assert "at.session_state" in message
    assert at.data_editor[0].value["a"].tolist() == [1, 2]

    with pytest.raises(AppTestError, match="Playwright") as keyless_info:
        at.data_editor[1].set_value(pd.DataFrame({"a": [9]}))
    assert "session state key" not in str(keyless_info.value)
    assert at.data_editor[1].value["a"].tolist() == [3]


def test_selectable_dataframe_set_value_points_at_session_state() -> None:
    """A selection dataframe keeps the generic interaction error.

    That message points at ``at.session_state``. Editors point at the
    edit-state payload instead of ``set_value()``.
    """

    def script() -> None:
        import pandas as pd

        import streamlit as st

        st.dataframe(pd.DataFrame({"a": [1]}), key="selectable", on_select="rerun")

    at = AppTest.from_function(script).run()
    with pytest.raises(AppTestError, match=r"at\.session_state") as exc_info:
        at.dataframe[0].set_value({"rows": [0]})
    message = str(exc_info.value)
    assert "set_value() is not supported for dataframe" in message
    assert at.dataframe[0].editing_mode == "read_only"


def test_data_editor_session_state_is_edit_state() -> None:
    """A keyed editor's session state is the edit payload, not ``.value``.

    Assigning that payload before ``.run()`` changes the table the script
    receives. ``.value`` stays the input table.
    """

    def script() -> None:
        import pandas as pd

        import streamlit as st

        edited = st.data_editor(pd.DataFrame({"a": [1, 2]}), key="editor")
        st.text(str(edited["a"].tolist()))

    at = AppTest.from_function(script).run()
    state = at.session_state["editor"]
    assert state["edited_rows"] == {}
    assert state["added_rows"] == []
    assert state["deleted_rows"] == []
    assert at.text[0].value == "[1, 2]"

    at.session_state["editor"] = {
        "edited_rows": {0: {"a": 9}},
        "added_rows": [],
        "deleted_rows": [],
    }
    at = at.run()
    assert not at.exception
    assert at.text[0].value == "[9, 2]"
    assert at.data_editor[0].value["a"].tolist() == [1, 2]


def test_data_editor_rejects_session_state_write_in_script() -> None:
    """``st.data_editor`` rejects a session-state write made earlier in the run."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        if st.session_state.get("armed"):
            st.session_state["editor"] = {
                "edited_rows": {0: {"a": 9}},
                "added_rows": [],
                "deleted_rows": [],
            }
        st.data_editor(pd.DataFrame({"a": [1, 2]}), key="editor")
        st.session_state["armed"] = True

    at = AppTest.from_function(script).run().run()
    assert "StreamlitValueAssignmentNotAllowedError" in at.exception[0].proto.type
    assert "read-only" in at.exception[0].value


def test_dataframe_editing_mode_names_match_proto_enum() -> None:
    """Every proto editing mode has a public AppTest name."""
    assert set(_DATAFRAME_EDITING_MODE_NAMES) == set(
        DataframeProto.EditingMode.values()
    )


def test_data_editor_is_scoped_to_container() -> None:
    """A container's ``data_editor`` collection only includes editors inside it."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        df = pd.DataFrame({"a": [1]})
        with st.container(key="box"):
            st.data_editor(df, key="inside")
        st.data_editor(df, key="outside")

    at = AppTest.from_function(script).run()
    assert [editor.key for editor in at.data_editor] == ["inside", "outside"]
    scoped = at.container("box").data_editor
    assert [editor.key for editor in scoped] == ["inside"]


def test_data_editor_empty_without_editors() -> None:
    """Read-only dataframes do not populate ``at.data_editor``."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        st.dataframe(pd.DataFrame({"a": [1]}))

    at = AppTest.from_function(script).run()
    assert len(at.dataframe) == 1
    assert at.dataframe[0].editing_mode == "read_only"
    assert len(at.data_editor) == 0
    assert at.get("data_editor") == []


def test_dataframe_unknown_editing_mode_stays_inspectable() -> None:
    """AppTest returns an unrecognized editing mode as text and lists that dataframe on ``at.data_editor``."""

    def script() -> None:
        import pandas as pd

        import streamlit as st

        st.dataframe(pd.DataFrame({"a": [1]}))

    at = AppTest.from_function(script).run()
    at.dataframe[0].proto.editing_mode = 99
    assert at.dataframe[0].editing_mode == "99"
    assert list(at.data_editor) == [at.dataframe[0]]


def test_element_list_slice_repr_and_equality():
    """ElementList supports slicing, repr, and equality against plain lists."""

    def script():
        import streamlit as st

        st.markdown("a")
        st.markdown("b")

    at = AppTest.from_function(script).run()

    # Slicing an ElementList returns a new ElementList (not a bare list).
    subset = at.markdown[0:1]
    assert isinstance(subset, type(at.markdown))
    assert subset.len == 1

    # repr must not raise and should mention the values.
    assert "a" in repr(at.markdown)

    # Equality against a non-ElementList (plain list) compares the underlying
    # elements and must not raise; a mismatched list is unequal.
    assert at.markdown != ["not", "matching"]


def test_block_list_slice_repr_and_len() -> None:
    """BlockList matches ElementList for slice, repr, len, and equality."""

    def script():
        import streamlit as st

        with st.container(key="one"):
            st.text("a")
        with st.container(key="two"):
            st.text("b")

    at = AppTest.from_function(script).run()
    subset = at.container[0:1]
    assert isinstance(subset, type(at.container))
    assert subset.len == 1
    assert subset[0].key == "one"
    assert repr(at.container)
    assert at.container == list(at.container)
    assert at.container != ["not", "matching"]


def test_button_value_reflects_set_value_before_run():
    """Button.value returns the locally set value before a rerun commits it."""

    def script():
        import streamlit as st

        st.button("b")

    at = AppTest.from_function(script).run()
    at.button[0].set_value(True)
    # The value property short-circuits to the pending value without a rerun.
    assert at.button[0].value is True


def test_download_button_value_reflects_set_value_before_run():
    """DownloadButton.value returns the pending value before a rerun."""

    def script():
        import streamlit as st

        st.download_button("d", data="x")

    at = AppTest.from_function(script).run()
    at.download_button[0].set_value(True)
    assert at.download_button[0].value is True


def test_chat_input_value_reflects_set_value_before_run():
    """ChatInput.value returns the pending value before a rerun."""

    def script():
        import streamlit as st

        st.chat_input("say something")

    at = AppTest.from_function(script).run()
    at.chat_input[0].set_value("hello")
    assert at.chat_input[0].value == "hello"


def test_chat_input_stages_an_empty_submit_that_the_server_drops() -> None:
    """An empty chat submit is visible before the run, then dropped as a browser's.

    The browser never sends a message without text or an attachment, so the
    server refuses it and the app never receives it.
    """

    def script():
        import streamlit as st

        if st.chat_input("say something") is not None:
            st.session_state.submitted = True

    at = AppTest.from_function(script).run()
    at.chat_input[0].set_value("")
    assert at.chat_input[0].value == ""
    at.run()
    assert at.chat_input[0].value is None
    assert "submitted" not in at.session_state


def test_chat_input_value_repr_when_accept_file() -> None:
    """ChatInputValue from accept_file is printable without an audio field."""

    def script():
        import streamlit as st

        st.chat_input("say something", accept_file=True)

    at = AppTest.from_function(script).run()
    at.chat_input[0].set_value("hello").run()
    value = at.chat_input[0].value
    assert isinstance(value, ChatInputValue)
    assert repr(value) == "ChatInputValue(text='hello', files=[])"


def test_chat_input_uploads_files_with_text() -> None:
    """Files staged with upload() arrive once, together with the message text."""

    def script():
        import streamlit as st

        st.session_state.setdefault("submits", 0)

        def on_submit() -> None:
            st.session_state.submits += 1

        prompt = st.chat_input(
            "Say something",
            key="chat",
            accept_file=True,
            file_type=["txt"],
            on_submit=on_submit,
        )
        if prompt is None:
            st.text("empty")
        else:
            st.text(f"text={prompt.text}")
            st.text(f"nfiles={len(prompt.files)}")
            uploaded = prompt.files[0]
            st.text(f"file={uploaded.name}:{uploaded.type}:{uploaded.getvalue()!r}")

    at = AppTest.from_function(script).run()
    assert at.text[0].value == "empty"
    chat = at.chat_input(key="chat")
    assert chat.value is None

    # Pending text stays a string. The file is not visible until run().
    chat.set_value("hello").upload("notes.txt", b"hello", "text/plain")
    assert chat.value == "hello"

    at = chat.run()
    value = at.chat_input(key="chat").value
    assert isinstance(value, ChatInputValue)
    assert value.text == "hello"
    assert len(value.files) == 1
    assert value.files[0].name == "notes.txt"
    assert value.files[0].type == "text/plain"
    assert value.files[0].getvalue() == b"hello"
    assert "audio=" not in repr(value)
    assert at.session_state["submits"] == 1
    assert at.text[0].value == "text=hello"
    assert at.text[2].value == "file=notes.txt:text/plain:b'hello'"

    # A trigger submit is not replayed on the next run.
    at = at.run()
    assert at.chat_input(key="chat").value is None
    assert at.session_state["submits"] == 1
    assert at.text[0].value == "empty"


def test_chat_input_file_only_submit_uses_empty_text() -> None:
    """A file without text still submits, with data set to an empty string."""

    def script():
        import streamlit as st

        prompt = st.chat_input("Say something", accept_file=True)
        if prompt is None:
            st.text("empty")
        else:
            st.text(f"text={prompt.text!r}")
            st.text(f"name={prompt.files[0].name}")

    at = AppTest.from_function(script).run()
    at.chat_input[0].upload("pic.bin", b"\x00\x01").run()
    value = at.chat_input[0].value
    assert isinstance(value, ChatInputValue)
    assert value.text == ""
    assert value.files[0].name == "pic.bin"
    assert value.files[0].type == "application/octet-stream"
    assert value.files[0].getvalue() == b"\x00\x01"
    assert at.text[0].value == "text=''"
    assert at.text[1].value == "name=pic.bin"


def test_chat_input_file_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Files submitted with st.chat_input have a readable ``path``."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))

    def script():
        import os

        import streamlit as st

        prompt = st.chat_input("Say something", accept_file=True)
        if prompt is not None:
            uploaded = prompt.files[0]
            with open(uploaded.path, "rb") as file:
                st.text(f"contents={file.read()!r}")
            st.text(f"name={os.path.basename(uploaded.path)}")

    at = AppTest.from_function(script).run()
    at.chat_input[0].upload("notes.txt", b"hello", "text/plain").run()

    assert not at.exception
    assert at.text[0].value == "contents=b'hello'"
    assert at.text[1].value == "name=notes.txt"


def test_chat_input_single_file_upload_replaces() -> None:
    """accept_file=True keeps only the latest staged file."""

    def script():
        import streamlit as st

        prompt = st.chat_input("Say something", accept_file=True)
        if prompt and prompt.files:
            st.text(prompt.files[0].name)

    at = AppTest.from_function(script).run()
    at.chat_input[0].upload("first.txt", b"a").upload("second.txt", b"b").run()
    value = at.chat_input[0].value
    assert isinstance(value, ChatInputValue)
    assert [f.name for f in value.files] == ["second.txt"]
    assert value.files[0].getvalue() == b"b"
    assert at.text[0].value == "second.txt"


def test_chat_input_multiple_and_directory_uploads_accumulate() -> None:
    """multiple and directory chat inputs keep every staged file."""

    def script():
        import streamlit as st

        many = st.chat_input("Many", accept_file="multiple", key="many")
        folder = st.chat_input("Folder", accept_file="directory", key="folder")
        if many and many.files:
            st.text("many=" + ",".join(f.name for f in many.files))
        if folder and folder.files:
            st.text("folder=" + folder.files[0].name)
            st.text(f"folder_bytes={folder.files[0].getvalue()!r}")

    at = AppTest.from_function(script).run()
    at.chat_input(key="many").upload("a.txt", b"a").upload("b.txt", b"b")
    at.chat_input(key="folder").upload("docs/notes.txt", b"nested", "text/plain")
    at.run()

    many = at.chat_input(key="many").value
    folder = at.chat_input(key="folder").value
    assert isinstance(many, ChatInputValue)
    assert isinstance(folder, ChatInputValue)
    assert [f.name for f in many.files] == ["a.txt", "b.txt"]
    assert folder.files[0].name == "docs/notes.txt"
    assert folder.files[0].getvalue() == b"nested"
    assert at.text[0].value == "many=a.txt,b.txt"
    assert at.text[1].value == "folder=docs/notes.txt"


def test_chat_input_clear_drops_staged_files_only() -> None:
    """clear() removes staged files and leaves pending text in place."""

    def script():
        import streamlit as st

        prompt = st.chat_input("Say something", accept_file=True)
        if prompt is None:
            st.text("empty")
        else:
            st.text(f"text={prompt.text}")
            st.text(f"nfiles={len(prompt.files)}")

    at = AppTest.from_function(script).run()
    chat = at.chat_input[0]
    chat.set_value("keep me").upload("gone.txt", b"x").clear()
    assert chat.value == "keep me"
    at = chat.run()
    value = at.chat_input[0].value
    assert isinstance(value, ChatInputValue)
    assert value.text == "keep me"
    assert value.files == []
    assert at.text[0].value == "text=keep me"
    assert at.text[1].value == "nfiles=0"

    # Clearing the only staged file, with no text, does not submit.
    at.chat_input[0].upload("gone.txt", b"x").clear().run()
    assert at.chat_input[0].value is None
    assert at.text[0].value == "empty"


@pytest.mark.parametrize(
    ("script_kwargs", "upload_args", "match"),
    [
        (
            {},
            ("notes.txt", b"hi"),
            r"does not accept files",
        ),
        (
            {"accept_file": True, "file_type": ["png"]},
            ("notes.txt", b"hi"),
            r"Invalid file extension",
        ),
        (
            {"accept_file": True, "disabled": True},
            ("notes.txt", b"hi"),
            r"Cannot update a disabled chat_input",
        ),
        (
            {"accept_file": True},
            ("", b"hi"),
            r"file names must be a non-empty string",
        ),
        (
            {"accept_file": True},
            ("notes.txt", "hi"),
            r"file content must be bytes",
        ),
        (
            {"accept_file": True},
            ("notes.txt", b"hi", ""),
            r"file MIME types must be a non-empty string",
        ),
    ],
)
def test_chat_input_upload_rejects_invalid_files(
    script_kwargs: dict[str, Any],
    upload_args: tuple[Any, ...],
    match: str,
) -> None:
    """upload() fails before run() when the widget cannot accept that file."""
    # from_function rewrites the script into a new module, so bake kwargs
    # into the source instead of closing over the test parameter.
    kwargs_src = ", ".join(f"{key}={value!r}" for key, value in script_kwargs.items())
    call = "st.chat_input('Say something', key='chat'"
    if kwargs_src:
        call += f", {kwargs_src}"
    script = f"import streamlit as st\n{call})\n"
    at = AppTest.from_string(script).run()
    with pytest.raises(AppTestError, match=match):
        at.chat_input(key="chat").upload(*upload_args)
    assert at.chat_input(key="chat").value is None


def test_chat_input_disabled_clear_rejects_update() -> None:
    """A disabled chat input cannot clear staged files."""

    def script():
        import streamlit as st

        st.chat_input("Say something", accept_file=True, disabled=True, key="chat")

    at = AppTest.from_function(script).run()
    with pytest.raises(AppTestError, match=r"Cannot update a disabled chat_input"):
        at.chat_input(key="chat").clear()


def test_color_picker_pick_adds_hash_prefix():
    """ColorPicker.pick prepends '#' when the value omits it."""

    def script():
        import streamlit as st

        st.color_picker("color")

    at = AppTest.from_function(script).run()
    at.color_picker[0].pick("112233").run()
    assert at.color_picker[0].value == "#112233"


def test_menu_button_value_reflects_click_before_run():
    """MenuButton.value returns the clicked option before a rerun."""

    def script():
        import streamlit as st

        st.menu_button("Actions", ["A", "B", "C"])

    at = AppTest.from_function(script).run()
    at.menu_button[0].click("B")
    assert at.menu_button[0].value == "B"


def test_multiselect_select_and_unselect_are_idempotent():
    """Multiselect.select/unselect no-op when already (de)selected."""

    def script():
        import streamlit as st

        st.multiselect("m", options=["a", "b", "c"])

    at = AppTest.from_function(script).run()
    # Selecting the same value twice keeps a single entry.
    at.multiselect[0].select("a").select("a").run()
    assert at.multiselect[0].value == ["a"]

    # Unselecting a value that isn't selected is a no-op.
    at.multiselect[0].unselect("c").run()
    assert at.multiselect[0].value == ["a"]


def test_button_group_multi_select_and_unselect_edge_cases():
    """ButtonGroup (multi) ignores duplicate selects and absent unselects."""

    def script():
        import streamlit as st

        st.pills("p", options=["X", "Y", "Z"], selection_mode="multi", key="multi")

    at = AppTest.from_function(script).run()
    # Re-selecting an already selected value is a no-op.
    at.pills[0].select("X").select("X").run()
    assert at.pills[0].value == ["X"]

    # Unselecting a value that is not selected is a no-op.
    at.pills[0].unselect("Z").run()
    assert at.pills[0].value == ["X"]


def test_button_group_multi_set_value_none():
    """Multi-select pills treat set_value(None) as an empty selection, not a crash."""

    def script():
        import streamlit as st

        choice = st.pills(
            "p", options=["a", "b"], selection_mode="multi", default=["a"]
        )
        st.text(repr(choice))

    at = AppTest.from_function(script).run()
    assert at.pills[0].value == ["a"]
    at.pills[0].set_value(None).run()
    assert at.pills[0].value == []
    assert at.text[0].value == "[]"


def test_button_group_single_unselect():
    """ButtonGroup (single) clears the value only when it matches."""

    def script():
        import streamlit as st

        st.pills("p", options=["X", "Y", "Z"], key="single")

    at = AppTest.from_function(script).run()
    at.pills[0].select("Y")
    # Unselecting the current value clears the selection.
    at.pills[0].unselect("Y")
    assert at.pills[0].value is None
    # Unselecting a non-current value leaves the selection unchanged.
    at.pills[0].unselect("X")
    assert at.pills[0].value is None


def test_file_uploader_property_accessors_and_clear_via_set_value():
    """FileUploader exposes accept_directory/allowed_type and clears via set_value."""

    def script():
        import streamlit as st

        st.file_uploader("upload", type=["txt", "csv"])

    at = AppTest.from_function(script).run()
    uploader = at.file_uploader[0]
    assert uploader.accept_directory is False
    # File types are normalized to include a leading dot.
    assert uploader.allowed_type == [".txt", ".csv"]

    # set_value(None) clears any pending files.
    uploader.set_value(("f.txt", b"data", "text/plain"))
    uploader.set_value(None)
    at.run()
    assert at.file_uploader[0].value is None


def test_number_input_increment_decrement_noop_when_none():
    """NumberInput increment/decrement are no-ops when the value is None."""

    def script():
        import streamlit as st

        st.number_input("n", value=None)

    at = AppTest.from_function(script).run()
    assert at.number_input[0].value is None
    at.number_input[0].increment().run()
    assert at.number_input[0].value is None
    at.number_input[0].decrement().run()
    assert at.number_input[0].value is None


def test_selectbox_select_index_none_clears_pending_value():
    """Selectbox.select_index(None) sets the pending value to None."""

    def script():
        import streamlit as st

        st.selectbox("s", options=["a", "b", "c"], index=1)

    at = AppTest.from_function(script).run()
    assert at.selectbox[0].value == "b"
    # select_index(None) delegates to set_value(None); the pending value reads
    # back as None before a rerun commits it.
    at.selectbox[0].select_index(None)
    assert at.selectbox[0].value is None


def test_time_input_increment_decrement_noop_when_none():
    """TimeInput increment/decrement are no-ops when the value is None."""

    def script():
        import streamlit as st

        st.time_input("t", value=None)

    at = AppTest.from_function(script).run()
    assert at.time_input[0].value is None
    at.time_input[0].increment().run()
    assert at.time_input[0].value is None
    at.time_input[0].decrement().run()
    assert at.time_input[0].value is None


def test_container_block_and_block_helpers():
    """Block helpers (__len__, key, run) work on the main block of a container app."""

    def script():
        import streamlit as st

        with st.container():
            st.text("inside")

    at = AppTest.from_function(script).run()
    # Block.__len__, Block.key, and Block.run are exercised via the main block.
    assert len(at.main) >= 1
    assert at.main.key is None
    assert at.main.run() is not None
    assert at.text[0].value == "inside"


def test_spinner_transient_delta_is_skipped():
    """new_transient deltas (e.g. st.spinner) are skipped in the element tree."""

    def script():
        import streamlit as st

        with st.spinner("loading"):
            st.text("done")

    at = AppTest.from_function(script).run()
    assert not at.exception
    assert at.text[0].value == "done"


def test_container_key_and_get_by_key() -> None:
    """Keyed containers expose .key and can be looked up semantically.

    Regression test for https://github.com/streamlit/streamlit/issues/13163
    """

    def script():
        import streamlit as st

        with st.container(key="filters"):
            st.text_input("Query", key="query")
        st.button("Outside", key="outside")

    at = AppTest.from_function(script).run()
    assert at.container("filters").key == "filters"
    assert at.get_by_key("filters").key == "filters"
    assert at.container("filters").text_input[0].key == "query"
    assert at.get_by_key("query").key == "query"
    assert at.get_by_key("outside").label == "Outside"
    with pytest.raises(KeyError):
        at.container("missing")


def test_form_key_and_get_by_key() -> None:
    """Forms expose their form ID as a user key."""

    def script():
        import streamlit as st

        with st.form("form-key"):
            st.text_input("Name")
            st.form_submit_button("Submit")

    at = AppTest.from_function(script).run()
    form = at.get_by_key("form-key")
    assert form.type == "form"
    assert form.key == "form-key"


def test_layout_collections_are_callable_by_key() -> None:
    """Layout collections are BlockLists.

    A keyed expander can be selected with ``at.expander("details")``. Index
    access is unchanged. A missing key raises ``KeyError``. A block does not
    appear in its own collection.
    """

    def script() -> None:
        import streamlit as st

        with st.container(key="wrap"):
            with st.expander("Details", key="details"):
                st.text("hidden")
                with st.expander("More", key="more"):
                    st.text("nested")
            with st.status("working", state="complete"):
                st.text("done")
            with st.chat_message("user"):
                st.write("hi")
            left, right = st.columns(2)
            left.text("L")
            right.text("R")
            tab_one, tab_two = st.tabs(["One", "Two"])
            tab_one.text("t1")
            tab_two.text("t2")

    at = AppTest.from_function(script).run()
    assert not at.exception
    assert isinstance(at.expander, BlockList)
    assert isinstance(at.tabs, BlockList)
    assert isinstance(at.columns, BlockList)
    assert isinstance(at.status, BlockList)
    assert isinstance(at.chat_message, BlockList)

    assert len(at.expander) == 2
    assert len(at.status) == 1
    assert at.expander("details").label == "Details"
    assert at.expander("details").text[0].value == "hidden"
    assert at.container("wrap").expander("details").key == "details"
    assert at.expander("more").label == "More"
    assert len(at.expander("details").expander) == 1
    assert at.expander("details").expander[0].key == "more"
    assert at.expander("details").get("expander")[0].key == "more"
    assert list(at.get("expander")) == list(at.expander)
    with pytest.raises(KeyError):
        at.expander("missing")

    assert len(at.columns) == 2
    assert at.columns[0].text[0].value == "L"
    assert list(at.get("columns")) == list(at.columns)
    assert list(at.get("column")) == list(at.columns)
    with pytest.raises(KeyError):
        at.columns("missing")

    assert at.tabs[0].label == "One"
    assert at.tabs[1].text[0].value == "t2"
    assert list(at.get("tabs")) == list(at.tabs)
    assert list(at.get("tab")) == list(at.tabs)
    with pytest.raises(KeyError):
        at.tabs("missing")

    assert at.status[0].label == "working"
    assert list(at.get("status")) == list(at.status)
    with pytest.raises(KeyError):
        at.status("missing")

    assert at.chat_message[0].name == "user"
    assert at.chat_message[0].markdown[0].value == "hi"
    assert list(at.get("chat_message")) == list(at.chat_message)
    with pytest.raises(KeyError):
        at.chat_message("missing")


def test_tabs_key_lives_on_tab_container() -> None:
    """``st.tabs(..., key=)`` is on the tab container, not individual panels.

    ``at.tabs`` is the tab panels (like ``at.columns`` vs the columns row),
    so ``at.tabs("sections")`` cannot find that key. ``get_by_key`` does.
    """

    def script() -> None:
        import streamlit as st

        one, two = st.tabs(["One", "Two"], key="sections")
        one.text("t1")
        two.text("t2")

    at = AppTest.from_function(script).run()
    container = at.get_by_key("sections")
    assert container.type == "tab_container"
    assert container.key == "sections"
    assert list(container.tabs) == list(at.tabs)
    assert container.tabs[0].label == "One"
    assert container.tabs[1].text[0].value == "t2"
    with pytest.raises(KeyError):
        at.tabs("sections")


def test_form_collection_lookup() -> None:
    """``at.form`` is a BlockList of ``st.form`` blocks, keyed by form ID."""

    def script() -> None:
        import streamlit as st

        with st.form("name-form"):
            st.text_input("Name")
            st.form_submit_button("Submit")
        with st.container(key="wrap"):
            with st.form("inner-form"):
                st.text_input("Inner")
                st.form_submit_button("Go")

    at = AppTest.from_function(script).run()
    assert isinstance(at.form, type(at.container))
    assert len(at.form) == 2
    assert at.form[0].type == "form"
    assert at.form("name-form").key == "name-form"
    assert at.form("inner-form").text_input[0].label == "Inner"
    assert at.container("wrap").form[0].key == "inner-form"
    assert list(at.get("form")) == list(at.form)
    assert len(at.form("name-form").form) == 0
    assert at.form("name-form").get("form") == []
    with pytest.raises(KeyError):
        at.form("missing")


def test_form_submit_button_filters_regular_buttons() -> None:
    """``at.form_submit_button`` is the subset of ``at.button`` inside a form.

    Regular ``st.button`` stays in ``at.button`` only. Clicking a form submit
    button still commits that form.
    """

    def script() -> None:
        import streamlit as st

        st.button("Outside")
        with st.form("name-form"):
            name = st.text_input("Name")
            st.form_submit_button("Save", key="save")
        st.text(f"submitted={name!r}")

    at = AppTest.from_function(script).run()
    assert len(at.button) == 2
    assert len(at.form_submit_button) == 1
    assert at.form_submit_button[0].label == "Save"
    assert at.form_submit_button("save").form_id == "name-form"
    assert list(at.get("form_submit_button")) == list(at.form_submit_button)

    at.text_input[0].set_value("Ada")
    at.run()
    assert at.text[0].value == "submitted=''"

    at.text_input[0].set_value("Ada")
    at.form_submit_button("save").click().run()
    assert at.text[0].value == "submitted='Ada'"


def test_form_submit_button_is_scoped_to_block() -> None:
    """A form's ``form_submit_button`` collection only includes that form."""

    def script() -> None:
        import streamlit as st

        with st.form("form-a"):
            st.form_submit_button("A", key="save-a")
        with st.form("form-b"):
            st.form_submit_button("B", key="save-b")

    at = AppTest.from_function(script).run()
    assert len(at.form_submit_button) == 2
    scoped = at.form("form-a").form_submit_button
    assert len(scoped) == 1
    assert scoped[0].key == "save-a"


def test_form_collections_empty_without_forms() -> None:
    """Apps with only a regular button have empty form collections."""

    def script() -> None:
        import streamlit as st

        st.button("Go")

    at = AppTest.from_function(script).run()
    assert len(at.form) == 0
    assert len(at.form_submit_button) == 0
    assert len(at.button) == 1


def test_form_values_apply_only_on_submit() -> None:
    """Form widget values stay uncommitted until the submit button is clicked.

    Staged ``.value`` remains visible for inspection but is not sent to the
    script until that form's submit button is clicked.
    """

    def script() -> None:
        import streamlit as st

        with st.form("name-form"):
            name = st.text_input("Name")
            flagged = st.checkbox("Flag")
            st.form_submit_button("Submit")
        st.text(f"submitted={name!r}|{flagged}")

    at = AppTest.from_function(script).run()
    assert at.text[0].value == "submitted=''|False"

    at.text_input[0].set_value("Ada")
    at.checkbox[0].check()
    assert at.text_input[0].value == "Ada"
    assert at.checkbox[0].value is True

    at = at.run()
    assert at.text[0].value == "submitted=''|False"
    assert at.text_input[0].value == ""
    assert at.checkbox[0].value is False

    at.text_input[0].set_value("Ada")
    at.checkbox[0].check()
    at.button[0].click().run()
    assert at.text[0].value == "submitted='Ada'|True"
    assert at.text_input[0].value == "Ada"
    assert at.checkbox[0].value is True


def test_widgets_outside_form_still_apply_without_submit() -> None:
    """Widgets outside a form commit on any rerun, even if a form is pending."""

    def script() -> None:
        import streamlit as st

        outside = st.text_input("Outside")
        with st.form("inside-form"):
            inside = st.text_input("Inside")
            st.form_submit_button("Go")
        st.text(f"outside={outside!r}")
        st.text(f"inside={inside!r}")

    at = AppTest.from_function(script).run()
    at.text_input[0].set_value("now")
    at.text_input[1].set_value("later")
    at.run()
    assert at.text[0].value == "outside='now'"
    assert at.text[1].value == "inside=''"


def test_submitting_one_form_does_not_commit_another() -> None:
    """Each form batches independently; submitting A must not apply B."""

    def script() -> None:
        import streamlit as st

        with st.form("form-a"):
            a = st.text_input("A")
            st.form_submit_button("Submit A")
        with st.form("form-b"):
            b = st.text_input("B")
            st.form_submit_button("Submit B")
        st.text(f"a={a!r}")
        st.text(f"b={b!r}")

    at = AppTest.from_function(script).run()
    at.text_input[0].set_value("Ada")
    at.text_input[1].set_value("Bob")
    at.button[0].click().run()
    assert at.text[0].value == "a='Ada'"
    assert at.text[1].value == "b=''"


def test_form_keeps_committed_value_on_unrelated_rerun() -> None:
    """A non-form rerun keeps the last submitted form values."""

    def script() -> None:
        import streamlit as st

        with st.form("name-form"):
            name = st.text_input("Name")
            st.form_submit_button("Submit")
        st.button("Outside")
        st.text(f"submitted={name!r}")

    at = AppTest.from_function(script).run()
    at.text_input[0].set_value("Ada")
    at.button[0].click().run()
    at.button[1].click().run()
    assert at.text[0].value == "submitted='Ada'"


def test_form_clear_on_submit_sends_defaults_on_next_submit() -> None:
    """clear_on_submit resets form widgets for the next submit, like the frontend."""

    def script() -> None:
        import streamlit as st

        with st.form("name-form", clear_on_submit=True):
            name = st.text_input("Name")
            st.form_submit_button("Submit")
        st.text(f"submitted={name!r}")

    at = AppTest.from_function(script).run()
    at.text_input[0].set_value("Ada")
    at.button[0].click().run()
    assert at.text[0].value == "submitted='Ada'"

    at.button[0].click().run()
    assert at.text[0].value == "submitted=''"


def test_form_clear_on_submit_selectbox_uses_option_default() -> None:
    """clear_on_submit must serialize the option value, not proto.default's index."""

    def script() -> None:
        import streamlit as st

        with st.form("choice-form", clear_on_submit=True):
            choice = st.selectbox("Choice", ["a", "b"], index=0)
            st.form_submit_button("Submit")
        st.text(f"choice={choice!r}")

    at = AppTest.from_function(script).run()
    at.selectbox[0].select("b")
    at.button[0].click().run()
    assert at.text[0].value == "choice='b'"

    at.button[0].click().run()
    assert at.text[0].value == "choice='a'"


def test_form_clear_on_submit_keeps_explicit_none() -> None:
    """select_index(None) after a clearing submit is pending, not 'untouched'.

    A selectbox with ``index=0`` snaps ``None`` back to the first option on
    run, so the script cannot observe the staged clear. Pin that the value
    is pending (so the cleared-default path is skipped) and that
    ``get_widget_states()`` does not consume the clear flag. Widgets that
    allow ``None`` cover the observable case in
    ``test_form_clear_on_submit_pills_keeps_explicit_none``.
    """

    def script() -> None:
        import streamlit as st

        with st.form("choice-form", clear_on_submit=True):
            st.selectbox("Choice", ["a", "b"], index=0)
            st.form_submit_button("Submit")

    at = AppTest.from_function(script).run()
    at.selectbox[0].select("b")
    at.button[0].click().run()
    cleared = set(at._cleared_form_ids)
    at._tree.get_widget_states()
    assert at._cleared_form_ids == cleared

    at.selectbox[0].select_index(None)
    at.button[0].click()
    assert _has_pending_value(at.selectbox[0])
    assert not _use_form_clear_defaults(
        at.selectbox[0],
        submitted=_submitted_form_ids(at._tree),
        cleared=at._cleared_form_ids,
        form_clears=_form_clear_flags(at._tree),
    )


def test_form_clear_on_submit_follows_current_form_config() -> None:
    """Stale cleared-form ids must not apply if the form no longer clears."""

    def script() -> None:
        import streamlit as st

        should_clear = st.checkbox("Clear")
        with st.form("name-form", clear_on_submit=should_clear):
            name = st.text_input("Name")
            st.form_submit_button("Submit")
        st.text(f"submitted={name!r}")

    at = AppTest.from_function(script).run()
    at.checkbox[0].check().run()
    at.text_input[0].set_value("Ada")
    at.button[0].click().run()
    assert at.text[0].value == "submitted='Ada'"

    at.checkbox[0].uncheck().run()
    at.button[0].click().run()
    assert at.text[0].value == "submitted='Ada'"


def test_form_file_uploader_applies_only_on_submit() -> None:
    """Form uploads stay local until submit; clear_on_submit drops them next submit."""

    def script() -> None:
        import streamlit as st

        with st.form("upload-form", clear_on_submit=True):
            uploaded = st.file_uploader("File")
            st.form_submit_button("Submit")
        st.button("Outside")
        st.text("yes" if uploaded is not None else "no")

    at = AppTest.from_function(script).run()
    at.file_uploader[0].set_value([("a.txt", b"hi", "text/plain")])
    at.run()
    assert at.text[0].value == "no"

    at.file_uploader[0].set_value([("a.txt", b"hi", "text/plain")])
    at.button[0].click().run()
    assert at.text[0].value == "yes"

    at.button[1].click().run()
    assert at.text[0].value == "yes"

    at.button[0].click().run()
    assert at.text[0].value == "no"


def test_form_clear_on_submit_selectbox_format_func() -> None:
    """Cleared option defaults must not run format_func a second time."""

    def script() -> None:
        import streamlit as st

        with st.form("choice-form", clear_on_submit=True):
            choice = st.selectbox("Choice", [1, 2], format_func=lambda x: f"#{x}")
            st.form_submit_button("Submit")
        st.text(f"choice={choice!r}")

    at = AppTest.from_function(script).run()
    at.selectbox[0].set_value(2)
    at.button[0].click().run()
    assert at.text[0].value == "choice=2"

    at.button[0].click().run()
    assert at.text[0].value == "choice=1"


def test_form_clear_on_submit_pills_default_none() -> None:
    """Pills with default=None must clear on the next submit, not keep the last pick."""

    def script() -> None:
        import streamlit as st

        with st.form("choice-form", clear_on_submit=True):
            choice = st.pills("Choice", ["a", "b"])
            st.form_submit_button("Submit")
        st.text(f"choice={choice!r}")

    at = AppTest.from_function(script).run()
    at.pills[0].select("a")
    at.button[0].click().run()
    assert at.text[0].value == "choice='a'"

    at.button[0].click().run()
    assert at.text[0].value == "choice=None"


def test_form_clear_on_submit_pills_keeps_explicit_none() -> None:
    """set_value(None) after a clearing submit must not fall back to the pills default."""

    def script() -> None:
        import streamlit as st

        with st.form("choice-form", clear_on_submit=True):
            choice = st.pills("Choice", ["a", "b"], default="a")
            st.form_submit_button("Submit")
        st.text(f"choice={choice!r}")

    at = AppTest.from_function(script).run()
    at.pills[0].select("b")
    at.button[0].click().run()
    assert at.text[0].value == "choice='b'"

    at.pills[0].set_value(None)
    at.button[0].click().run()
    assert at.text[0].value == "choice=None"


def test_form_file_uploader_clear_after_enabling_clear_on_submit() -> None:
    """First clearing submit still sends committed files; the next submit drops them."""

    def script() -> None:
        import streamlit as st

        should_clear = st.checkbox("Clear")
        with st.form("upload-form", clear_on_submit=should_clear):
            uploaded = st.file_uploader("File")
            st.form_submit_button("Submit")
        st.text("yes" if uploaded is not None else "no")

    at = AppTest.from_function(script).run()
    at.file_uploader[0].set_value([("a.txt", b"hi", "text/plain")])
    at.button[0].click().run()
    assert at.text[0].value == "yes"

    at.checkbox[0].check().run()
    assert at.text[0].value == "yes"

    at.button[0].click().run()
    assert at.text[0].value == "yes"

    at.button[0].click().run()
    assert at.text[0].value == "no"


def test_get_by_key_rejects_ambiguous_key() -> None:
    """A form ID can match a widget key, so get_by_key must reject the clash."""

    def script():
        import streamlit as st

        with st.form("shared"):
            st.text_input("Query", key="shared")
            st.form_submit_button("Submit")

    at = AppTest.from_function(script).run()
    assert at.get("form")[0].key == "shared"
    assert at.text_input("shared").key == "shared"
    with pytest.raises(AppTestError, match="Multiple elements"):
        at.get_by_key("shared")


def test_container_excludes_grid_cells() -> None:
    """``grid.cell()`` is a flex container and must not appear in ``at.container``."""

    def script() -> None:
        import streamlit as st

        grid = st.grid(2, key="cards")
        with grid.cell():
            st.text("grouped")
        grid.container(key="panel").text("panel")
        with st.container(key="filters"):
            st.text("inside")

    at = AppTest.from_function(script).run()
    assert {node.key for node in at.container} == {"panel", "filters"}
    assert len(at.grid) == 1
    assert at.grid[0].text[0].value == "grouped"


def test_container_excludes_columns_row() -> None:
    """st.columns emits a flex_container row that must not appear in at.container."""

    def script():
        import streamlit as st

        with st.container(key="filters"):
            st.text("inside")
        left, right = st.columns(2)
        left.text("left")
        right.text("right")

    at = AppTest.from_function(script).run()
    assert len(at.container) == 1
    assert at.container[0].key == "filters"
    assert len(at.columns) == 2


def test_get_accepts_public_attribute_names() -> None:
    """``AppTest.get()`` accepts public collection names, not only proto types.

    Testers following the docstring pass attribute names such as
    ``datetime_input`` and ``pills``. Proto names remain valid.
    """

    def script() -> None:
        import streamlit as st

        st.datetime_input("When", key="when")
        st.pills("Pills", options=["A", "B"], key="pills")
        st.segmented_control("Seg", options=["X", "Y"], key="seg")
        st.help("Hello")
        st.image("https://example.com/image.png")
        with st.container(key="filters"):
            st.text("inside")
        with st.container(horizontal=True, key="toolbar"):
            st.text("tools")
        left, right = st.columns(2)
        left.text("left")
        right.text("right")
        tab_one, tab_two = st.tabs(["One", "Two"])
        tab_one.text("tab-one")
        tab_two.text("tab-two")

    at = AppTest.from_function(script).run()

    assert list(at.get("datetime_input")) == list(at.datetime_input)
    assert list(at.get("date_time_input")) == list(at.datetime_input)

    assert list(at.get("pills")) == list(at.pills)
    assert list(at.get("segmented_control")) == list(at.segmented_control)
    assert len(at.get("button_group")) == 2
    assert at.get("pills")[0].key == "pills"
    assert at.get("segmented_control")[0].key == "seg"

    assert list(at.get("columns")) == list(at.columns)
    assert list(at.get("column")) == list(at.columns)
    assert len(at.get("columns")) == 2

    assert list(at.get("help")) == list(at.help)
    assert list(at.get("help_info")) == list(at.help)
    assert len(at.get("help")) == 1
    assert at.get("help")[0].type == "help_info"

    assert list(at.get("container")) == list(at.container)
    assert {node.key for node in at.get("container")} == {"filters", "toolbar"}

    assert list(at.get("image")) == list(at.image)
    assert len(at.get("image")) == 1

    assert list(at.get("tabs")) == list(at.tabs)
    assert list(at.get("tab")) == list(at.tabs)
    assert len(at.get("tabs")) == 2
    assert list(at.get("not_an_element")) == []


def test_get_grid_accepts_public_name() -> None:
    """``AppTest.get("grid")`` is the public name for a grid_container node."""

    def script() -> None:
        import streamlit as st

        st.grid(
            2,
            min_column_width=180,
            wrap=False,
            gap=(None, 12),
            vertical_alignment="center",
            border=True,
            row_height=120,
            width=400,
            height=300,
            dense=True,
            key="cards",
        )
        st.grid(key="auto")

    at = AppTest.from_function(script).run()
    assert len(at.grid) == 2
    assert list(at.grid) == list(at.get("grid"))
    assert list(at.get("grid")) == list(at.get("grid_container"))
    cards = at.grid[0]
    assert cards.key == "cards"
    assert cards.column_count == 2
    assert cards.min_column_width == 180
    assert cards.wrap is False
    assert cards.gap == (None, 12)
    assert cards.vertical_alignment == "center"
    assert cards.border is True
    assert cards.row_height == 120
    assert cards.width == 400
    assert cards.height == 300
    assert cards.dense is True
    assert len(cards.grid) == 0
    auto = at.grid(key="auto")
    assert auto.column_count == "auto"
    assert auto.min_column_width == "auto"
    assert auto.wrap is True
    assert auto.gap == "small"
    assert auto.vertical_alignment == "top"
    assert auto.border is False
    assert auto.row_height == "content"
    assert auto.width == "stretch"
    assert auto.height == "content"
    assert auto.dense is False


def test_expander_key_and_get_by_key() -> None:
    """Keyed expanders expose .key even though the tree stores the sub-proto."""

    def script():
        import streamlit as st

        with st.expander("Details", key="details"):
            st.text("hidden")

    at = AppTest.from_function(script).run()
    assert at.expander[0].key == "details"
    assert at.get_by_key("details").label == "Details"


def test_app_test_error_is_public_builtin_exception() -> None:
    """AppTestError lives outside element_tree so it is a real builtin Exception."""
    from streamlit.testing.v1 import AppTestError as PublicError
    from streamlit.testing.v1.errors import AppTestError as ErrorsError

    assert PublicError is AppTestError
    assert PublicError is ErrorsError
    assert issubclass(PublicError, Exception)


def test_disabled_widget_rejects_update() -> None:
    """Disabled widgets reject forged interactions.

    Regression test for https://github.com/streamlit/streamlit/issues/12844
    """

    def script():
        import streamlit as st

        st.text_input("Text", value="initial", disabled=True, key="k_text")
        st.button("Go", disabled=True, key="k_btn")

    at = AppTest.from_function(script).run()
    with pytest.raises(AppTestError, match="disabled"):
        at.text_input("k_text").set_value("new value")
    with pytest.raises(AppTestError, match="disabled"):
        at.button("k_btn").click()
    at = at.run()
    assert at.text_input("k_text").value == "initial"


@pytest.mark.parametrize(
    ("widget_type", "method_name", "args"),
    [
        ("file_uploader", "set_value", (("test.txt", b"data", "text/plain"),)),
        (
            "file_uploader",
            "set_value",
            ([("a.txt", b"a", "text/plain"), ("b.txt", b"b", "text/plain")],),
        ),
        ("file_uploader", "upload", ("test.txt", b"data")),
        ("file_uploader", "clear", ()),
        ("slider", "set_value", (7,)),
        ("color_picker", "pick", ("#00ff00",)),
        ("button_group", "select", ("A",)),
    ],
)
def test_disabled_widget_specialized_interactions_reject_updates(
    widget_type: str,
    method_name: str,
    args: tuple[object, ...],
) -> None:
    """Specialized widget methods enforce the disabled interaction guard."""
    at = AppTest.from_string(
        "import streamlit as st\n"
        "st.file_uploader('File', disabled=True, key='file')\n"
        "st.slider('Number', 0, 10, disabled=True, key='slider')\n"
        "st.color_picker('Color', '#ff0000', disabled=True, key='color')\n"
        "st.pills('Group', ['A', 'B'], disabled=True, key='group')\n"
    ).run()
    widget = getattr(at, widget_type)[0]
    with pytest.raises(AppTestError, match="disabled"):
        getattr(widget, method_name)(*args)


def _element_msg(index: int) -> ForwardMsg:
    """Return a ``new_element`` ForwardMsg addressed to ``main[index]``."""
    msg = ForwardMsg()
    msg.metadata.delta_path.extend([0, index])
    return msg


@pytest.mark.parametrize(
    ("stored", "proto_type", "expected"),
    [
        # The ``(...)`` fallback signature is replaced by the captured name.
        pytest.param("mod.fn(...)", "function", "fn", id="fallback_signature"),
        # Unbalanced, suffixed, or non-dotted-name prefixes are reprs, not
        # signatures, so the stored text stays the value.
        pytest.param("Point(1, 2", "Point", "Point(1, 2", id="unbalanced"),
        pytest.param("Box(a, b) extra", "Box", "Box(a, b) extra", id="suffixed"),
        pytest.param("a-b(x, y)", "function", "a-b(x, y)", id="non_dotted_name"),
    ],
)
def test_help_value_signature_detection_edge_cases(
    stored: str, proto_type: str, expected: str
) -> None:
    """``Help.value`` swaps in the name only for well-formed signatures."""
    msg = _element_msg(0)
    msg.delta.new_element.help_info.name = "fn"
    msg.delta.new_element.help_info.value = stored
    msg.delta.new_element.help_info.type = proto_type

    node = parse_tree_from_messages([msg]).main[0]

    assert isinstance(node, Help)
    assert node.value == expected


def test_unknown_element_without_content_fields_has_none_value() -> None:
    """An unimplemented element with no value-like proto field reads as None."""

    def script() -> None:
        import streamlit as st

        st.empty()

    at = AppTest.from_function(script).run()
    empty = at.get("empty")[0]

    assert isinstance(empty, UnknownElement)
    assert empty.value is None


def test_unknown_element_value_falls_back_when_id_not_in_session_state() -> None:
    """An unknown element whose id is not in session state reads its proto."""
    at = AppTest.from_string("import streamlit as st").run()
    msg = _element_msg(0)
    slider = msg.delta.new_element.slider
    slider.id = "$$ID-not-registered-None"
    slider.type = SliderProto.Type.UNSPECIFIED
    slider.value[:] = [3.0]
    tree = parse_tree_from_messages([msg])
    tree._runner = at

    node = tree.main[0]

    assert isinstance(node, UnknownElement)
    assert slider.id not in at.session_state
    assert list(node.value) == [3.0]


def test_element_and_block_list_hash_is_consistent_with_equality() -> None:
    """Equal element and block collections hash equally, including empty ones."""

    def script() -> None:
        import streamlit as st

        with st.container(key="one"):
            st.text("a")
        with st.container(key="two"):
            st.text("b")

    at = AppTest.from_function(script).run()

    assert at.container[0:1] == at.container[0:1]
    assert at.container[0:1] != at.container[1:2]
    empty_blocks = BlockList([])
    assert empty_blocks == BlockList([])
    assert hash(empty_blocks) == hash(BlockList([]))
    empty_elements = ElementList([])
    assert empty_elements == at.button
    assert hash(empty_elements) == hash(at.button)


def test_dataframe_value_reads_lazy_initial_chunk() -> None:
    """Without eager Arrow data, ``Dataframe.value`` uses the lazy initial chunk."""
    df = pd.DataFrame({"a": [1, 2, 3]})
    msg = _element_msg(0)
    msg.delta.new_element.dataframe.lazy_data.initial_chunk.data = (
        dataframe_util.convert_pandas_df_to_arrow_bytes(df)
    )

    dataframe = parse_tree_from_messages([msg]).main[0]

    assert not dataframe.proto.arrow_data.data
    assert dataframe.value["a"].tolist() == [1, 2, 3]


@pytest.mark.parametrize(
    ("field_name", "widget_cls"),
    [
        ("audio_input", AudioInput),
        ("camera_input", CameraInput),
        ("file_uploader", FileUploader),
    ],
)
def test_file_widgets_without_session_state_entry_register_no_files(
    field_name: str, widget_cls: type[AudioInput | CameraInput | FileUploader]
) -> None:
    """File widgets with no stored value register nothing and send empty state."""
    at = AppTest.from_string("import streamlit as st").run()
    msg = _element_msg(0)
    widget_id = f"$$ID-{field_name}-None"
    getattr(msg.delta.new_element, field_name).id = widget_id
    tree = parse_tree_from_messages([msg])
    tree._runner = at

    widget = tree.main[0]

    assert isinstance(widget, widget_cls)
    assert widget._get_files_to_register() == []
    widget_state = widget._widget_state
    assert widget_state.id == widget_id
    assert widget_state.WhichOneof("value") is None


def test_menu_button_click_accepts_label_when_format_func_rejects_it() -> None:
    """Clicking a formatted label works even if ``format_func`` rejects labels."""

    def script() -> None:
        import streamlit as st

        labels = {"a": "Apple", "b": "Banana"}
        choice = st.menu_button("Fruit", ["a", "b"], format_func=lambda o: labels[o])
        st.text(f"choice={choice}")

    at = AppTest.from_function(script).run()
    at = at.menu_button[0].click("Banana").run()

    assert not at.exception
    assert at.text[0].value == "choice=b"


def test_select_slider_drops_unserializable_value() -> None:
    """A value ``format_func`` cannot format is sent as its text and dropped.

    The text names no option, so the server refuses it as it would a
    browser's, and the widget keeps its value.
    """

    def script() -> None:
        import streamlit as st

        st.select_slider("Pick", options=[1, 2, 3], format_func=lambda n: f"{n:03d}")

    at = AppTest.from_function(script).run()
    assert at.select_slider[0].value == 1

    at.select_slider[0].set_value("x")
    assert list(at.select_slider[0]._widget_state.string_array_value.data) == ["x"]
    at.run()

    assert not at.exception
    assert at.select_slider[0].value == 1


def _datetime_input_with_bounds(min_value: str, max_value: str) -> DateTimeInput:
    """Return a parsed ``DateTimeInput`` with the given proto ``min`` and ``max``."""
    msg = _element_msg(0)
    proto = msg.delta.new_element.date_time_input
    proto.id = "$$ID-when-None"
    proto.min = min_value
    proto.max = max_value
    widget = parse_tree_from_messages([msg]).main[0]
    assert isinstance(widget, DateTimeInput)
    widget.set_value(datetime(2024, 6, 1, 12, 30))
    return widget


def test_datetime_input_widget_state_accepts_legacy_min_max_format() -> None:
    """``min`` and ``max`` in the legacy ``%Y/%m/%d, %H:%M`` format still parse."""
    widget = _datetime_input_with_bounds("2024/01/01, 00:00", "2024/12/31, 23:59")

    assert list(widget._widget_state.string_array_value.data) == ["2024-06-01T12:30"]


def test_datetime_input_widget_state_rejects_unknown_min_format() -> None:
    """A ``min`` in no supported wire format raises when serializing."""
    widget = _datetime_input_with_bounds("June 1st", "2024/12/31, 23:59")

    with pytest.raises(ValueError, match="Unrecognized datetime wire format"):
        _ = widget._widget_state


def test_parse_tree_untyped_block_and_delta() -> None:
    """An untyped block is a container, and an untyped delta is skipped."""
    block_msg = _element_msg(0)
    block_msg.delta.add_block.SetInParent()
    untyped_msg = _element_msg(1)
    untyped_msg.delta.fragment_id = "fragment"
    text_msg = _element_msg(2)
    text_msg.delta.new_element.text.body = "after"

    tree = parse_tree_from_messages([block_msg, untyped_msg, text_msg])

    assert tree.main[0].type == "container"
    assert 1 not in tree.main.children
    assert tree.main[2].value == "after"


def test_get_by_key_missing_key_raises_key_error() -> None:
    """``get_by_key`` raises ``KeyError`` when no node has the key."""

    def script() -> None:
        import streamlit as st

        st.text_input("Name", key="name")

    at = AppTest.from_function(script).run()

    assert at.get_by_key("name").key == "name"
    with pytest.raises(KeyError, match="missing"):
        at.get_by_key("missing")


@pytest.mark.parametrize(
    ("proto", "expected_type"),
    [
        (BlockProto(vertical=BlockProto.Vertical()), "vertical"),
        (BlockProto(), "unknown"),
        (None, "unknown"),
    ],
)
def test_special_block_type_without_explicit_type(
    proto: BlockProto | None, expected_type: str
) -> None:
    """``SpecialBlock`` falls back to the proto's block type, then ``unknown``."""
    block = SpecialBlock(proto=proto, root=ElementTree())

    assert block.type == expected_type
    assert block.children == {}


def test_checkbox_reports_pending_value_and_display_element_has_no_widget_state() -> (
    None
):
    """A checked checkbox reports a staged value; display elements have no state."""

    def script() -> None:
        import streamlit as st

        st.checkbox("Agree", key="agree")
        st.text("plain")

    at = AppTest.from_function(script).run()
    checkbox = at.checkbox(key="agree")

    assert not _has_pending_value(checkbox)
    checkbox.check()
    assert _has_pending_value(checkbox)
    assert get_widget_state(checkbox).bool_value is True
    assert get_widget_state(at.text[0]) is None


def test_card_exposes_header_fields() -> None:
    """``at.card`` exposes the card's own fields without shadowing queries."""

    def script() -> None:
        import streamlit as st

        with st.card(
            "Revenue",
            icon=":material/payments:",
            caption="Last 12 months",
            help="Monthly recurring revenue",
            border=False,
            elevated=True,
            width=400,
            height="content",
            key="revenue",
        ):
            st.caption("Inside the card")
            st.text("body")

    at = AppTest.from_function(script).run()

    assert len(at.card) == 1
    card = at.card[0]
    assert card.key == "revenue"
    assert card.label == "Revenue"
    assert card.icon == ":material/payments:"
    assert card.caption_text == "Last 12 months"
    assert card.help_text == "Monthly recurring revenue"
    assert card.border is False
    assert card.elevated is True
    assert card.width == 400
    assert card.height == "content"
    # `caption` is still the collection of `st.caption` elements in the card.
    assert [c.value for c in card.caption] == ["Inside the card"]
    assert card.text[0].value == "body"
    assert at.card(key="revenue") == card
    assert list(at.get("card")) == list(at.card)


def test_card_header_extras() -> None:
    """``card.header_extras`` queries only the header slot."""

    def script() -> None:
        import streamlit as st

        with st.card("Accounts", key="accounts") as card:
            card.header_extras.button("Refresh")
            st.text("body")

    at = AppTest.from_function(script).run()

    card = at.card[0]
    assert [b.label for b in card.header_extras.button] == ["Refresh"]
    assert len(card.header_extras.text) == 0
    assert card.text[0].value == "body"
    assert [b.label for b in card.button] == ["Refresh"]


def test_card_defaults_and_nesting() -> None:
    """Card defaults match the proto, and cards can be nested."""

    def script() -> None:
        import streamlit as st

        with st.card("Outer", key="outer"):
            st.card("Inner", border=False, key="inner")

    at = AppTest.from_function(script).run()

    assert [c.label for c in at.card] == ["Outer", "Inner"]
    assert at.card[0].border is True
    assert at.card[0].elevated is False
    assert at.card[0].width == "stretch"
    assert at.card[0].height == "stretch"
    assert len(at.card[0].card) == 1
    assert at.card[0].card[0].key == "inner"


def test_container_excludes_card_internals() -> None:
    """The card's slot and body blocks must not appear in ``at.container``."""

    def script() -> None:
        import streamlit as st

        with st.card("Panel", key="panel"):
            st.text("inside")
            with st.container(key="nested"):
                st.text("nested")

    at = AppTest.from_function(script).run()

    assert {node.key for node in at.container} == {"nested"}
    assert len(at.card) == 1
    assert [t.value for t in at.card[0].text] == ["inside", "nested"]


@pytest.mark.parametrize(
    ("prefix", "expected"),
    [
        pytest.param("", False, id="empty"),
        pytest.param("pkg.fn", True, id="dotted-identifier"),
        pytest.param("outer.<locals>.inner", True, id="nested-locals"),
        pytest.param("pkg..fn", False, id="empty-segment"),
        pytest.param("123.fn", False, id="leading-digit"),
    ],
)
def test_is_dotted_name(prefix: str, expected: bool) -> None:
    """``_is_dotted_name`` validates dotted identifiers including ``<locals>``."""
    assert _is_dotted_name(prefix) is expected


@pytest.mark.parametrize(
    ("field_name", "widget_cls"),
    [
        pytest.param("audio_input", AudioInput, id="audio-input"),
        pytest.param("camera_input", CameraInput, id="camera-input"),
        pytest.param("file_uploader", FileUploader, id="file-uploader"),
    ],
)
def test_file_widgets_with_missing_session_state_register_no_files(
    field_name: str, widget_cls: type[AudioInput | CameraInput | FileUploader]
) -> None:
    """File widgets return no files when the root session state is absent."""
    msg = _element_msg(0)
    widget_id = f"$$ID-{field_name}-None"
    getattr(msg.delta.new_element, field_name).id = widget_id
    tree = parse_tree_from_messages([msg])
    tree._runner = cast("Any", SimpleNamespace(_session_state=None))

    widget = tree.main[0]

    assert isinstance(widget, widget_cls)
    assert widget._get_files_to_register() == []
    widget_state = widget._widget_state
    assert widget_state.id == widget_id
    assert widget_state.WhichOneof("value") is None


def test_selectbox_index_with_empty_options_and_pending_value() -> None:
    """An empty selectbox reports index 0 once a non-None value is staged."""

    def script() -> None:
        import streamlit as st

        st.selectbox("Empty", [])

    at = AppTest.from_function(script).run()
    sb = at.selectbox[0]

    assert sb.options == []
    assert sb.index is None

    sb.select("custom")
    assert sb.index == 0
    assert sb._widget_state.WhichOneof("value") is None


def test_grid_and_card_size_gap_and_alignment_variants() -> None:
    """Grid and Card reconstruct rem/content sizes, fallback gaps, and bottom alignment."""

    def script() -> None:
        import streamlit as st

        st.grid(vertical_alignment="bottom", key="bottom_grid")
        st.card("Compact", width="content", key="compact_card")

    at = AppTest.from_function(script).run()
    assert at.grid(key="bottom_grid").vertical_alignment == "bottom"
    assert at.card(key="compact_card").width == "content"

    msg = _element_msg(0)
    block = msg.delta.add_block
    block.grid_container.vertical_alignment = (
        BlockProto.GridContainer.VerticalAlignment.BOTTOM
    )
    block.width_config.rem_width = 12.5
    block.height_config.rem_height = 8.0

    grid = parse_tree_from_messages([msg]).main[0]

    assert isinstance(grid, Grid)
    assert grid.gap == "small"
    assert grid.width == 12.5
    assert grid.height == 8.0
    assert grid.vertical_alignment == "bottom"


def test_card_header_extras_raises_when_slot_block_is_missing() -> None:
    """Accessing ``header_extras`` on a card without that child block raises ``TypeError``."""
    msg = _element_msg(0)
    msg.delta.add_block.card.label = "Bare"

    card = parse_tree_from_messages([msg]).main[0]

    assert isinstance(card, Card)
    with pytest.raises(TypeError, match="Card header_extras is missing"):
        _ = card.header_extras


def test_container_theme_round_trips() -> None:
    """``Block.theme`` returns the mapping passed to ``st.container``."""

    def script() -> None:
        import streamlit as st

        with st.container(key="plain"):
            st.text("plain")
        with st.container(key="empty", theme={}):
            st.text("empty")
        with st.container(
            key="themed",
            theme={
                "base": "dark",
                "primary_color": "#ff4b4b",
                "light": {"text_color": "#111"},
                "chart_categorical_colors": ("#112233", "#445566"),
            },
        ):
            st.text("themed")

    at = AppTest.from_function(script).run()
    assert at.get_by_key("plain").theme is None
    assert at.get_by_key("empty").theme is None
    assert at.get_by_key("themed").theme == {
        "base": "dark",
        "primary_color": "#ff4b4b",
        "light": {"text_color": "#111"},
        "chart_categorical_colors": ["#112233", "#445566"],
    }


def test_card_theme_round_trips() -> None:
    """``Card.theme`` returns the mapping passed to ``st.card``."""

    def script() -> None:
        import streamlit as st

        with st.card("Plain", key="plain"):
            st.text("plain")
        with st.card("Empty", key="empty", theme={}):
            st.text("empty")
        with st.card(
            "Themed",
            key="themed",
            elevated=True,
            theme={
                "primary_color": "#ff4b4b",
                "dark": {"chart_sequential_colors": ["#000000"] * 10},
            },
        ):
            st.text("themed")

    at = AppTest.from_function(script).run()
    assert at.get_by_key("plain").theme is None
    assert at.get_by_key("empty").theme is None
    assert at.get_by_key("themed").theme == {
        "primary_color": "#ff4b4b",
        "dark": {"chart_sequential_colors": ["#000000"] * 10},
    }


def test_theme_is_none_on_specialized_blocks() -> None:
    """``Block.theme`` is ``None`` on blocks that hold a Block sub-message."""

    def script() -> None:
        import streamlit as st

        col, _ = st.columns(2)
        col.text("column")
        with st.expander("Expander"):
            st.text("expander")

    at = AppTest.from_function(script).run()
    assert at.columns[0].theme is None
    assert at.expander[0].theme is None
