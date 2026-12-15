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

from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest import mock

import numpy as np
import pytest
from parameterized import param, parameterized

import streamlit as st
from streamlit.commands.page_config import (
    RANDOM_EMOJIS,
    PageIcon,
    _get_favicon_string,
    _lower_clean_dict_keys,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitBadTimeStringError,
    StreamlitInvalidParameterTypeError,
    StreamlitInvalidURLError,
    StreamlitValueError,
)
from streamlit.proto.PageConfig_pb2 import PageConfig as PageConfigProto
from streamlit.runtime.scriptrunner_utils.script_run_context import get_script_run_ctx
from streamlit.string_util import is_emoji
from tests.delta_generator_test_case import DeltaGeneratorTestCase


class PageConfigTest(DeltaGeneratorTestCase):
    def test_set_page_config_title(self):
        st.set_page_config(page_title="Hello")
        c = self.get_message_from_queue().page_config_changed
        assert c.title == "Hello"

    @parameterized.expand([":shark:", "https://foo.com/image.png"])
    def test_set_page_config_icon_strings(self, icon_string: str):
        """page_config icons can be emoji shortcodes, and image URLs."""
        st.set_page_config(page_icon=icon_string)
        c = self.get_message_from_queue().page_config_changed
        assert c.favicon == icon_string

    def test_set_page_config_emoji_icon_strings(self):
        """page_config icons can be emojis."""
        st.set_page_config(page_icon="🦈")
        c = self.get_message_from_queue().page_config_changed
        assert c.favicon == "emoji:🦈"

    def test_set_page_config_icon_random(self):
        """If page_icon == "random", we choose a random emoji."""
        st.set_page_config(page_icon="random")
        c = self.get_message_from_queue().page_config_changed
        assert c.favicon in set(RANDOM_EMOJIS)
        assert is_emoji(c.favicon)

    def test_set_page_config_icon_invalid_string(self):
        """If set_page_config is passed a garbage icon string, we just pass it
        through without an error (even though nothing will be displayed).
        """
        st.set_page_config(page_icon="st.balloons")
        c = self.get_message_from_queue().page_config_changed
        assert c.favicon == "st.balloons"

    @parameterized.expand([param(b"123"), param("file/on/disk.png")])
    def test_set_page_config_icon_calls_image_to_url(self, icon: PageIcon):
        """For all other page_config icon inputs, we just call image_to_url."""
        with mock.patch(
            "streamlit.commands.page_config.image_to_url",
            return_value="https://mock.url",
        ):
            st.set_page_config(page_icon=icon)
            c = self.get_message_from_queue().page_config_changed
            assert c.favicon == "https://mock.url"

    def test_set_page_config_layout_wide(self):
        st.set_page_config(layout="wide")
        c = self.get_message_from_queue().page_config_changed
        assert c.layout == PageConfigProto.WIDE

    def test_set_page_config_layout_centered(self):
        st.set_page_config(layout="centered")
        c = self.get_message_from_queue().page_config_changed
        assert c.layout == PageConfigProto.CENTERED

    def test_set_page_config_layout_none(self):
        st.set_page_config(layout=None)
        c = self.get_message_from_queue().page_config_changed
        assert c.layout == PageConfigProto.LAYOUT_UNSET

    def test_set_page_config_layout_invalid(self):
        with pytest.raises(StreamlitAPIException):
            st.set_page_config(layout="invalid")

    def test_set_page_config_sidebar_auto(self):
        st.set_page_config(initial_sidebar_state="auto")
        c = self.get_message_from_queue().page_config_changed
        assert c.initial_sidebar_state == PageConfigProto.AUTO

    def test_set_page_config_sidebar_expanded(self):
        st.set_page_config(initial_sidebar_state="expanded")
        c = self.get_message_from_queue().page_config_changed
        assert c.initial_sidebar_state == PageConfigProto.EXPANDED

    def test_set_page_config_sidebar_collapsed(self):
        st.set_page_config(initial_sidebar_state="collapsed")
        c = self.get_message_from_queue().page_config_changed
        assert c.initial_sidebar_state == PageConfigProto.COLLAPSED

    def test_set_page_config_sidebar_none(self):
        st.set_page_config(initial_sidebar_state=None)
        c = self.get_message_from_queue().page_config_changed
        assert c.initial_sidebar_state == PageConfigProto.SIDEBAR_UNSET

    def test_set_page_config_sidebar_locked(self):
        """``"locked"`` maps to the LOCKED protobuf enum value."""
        st.set_page_config(initial_sidebar_state="locked")
        c = self.get_message_from_queue().page_config_changed
        assert c.initial_sidebar_state == PageConfigProto.LOCKED

    def test_set_page_config_sidebar_invalid(self):
        with pytest.raises(StreamlitValueError, match=r"Got 'INVALID'\."):
            st.set_page_config(initial_sidebar_state="INVALID")

    def test_set_page_config_sidebar_width_positive(self):
        st.set_page_config(initial_sidebar_state=400)
        c = self.get_message_from_queue().page_config_changed
        assert c.initial_sidebar_state == PageConfigProto.AUTO
        assert c.initial_sidebar_width.pixel_width == 400

    @parameterized.expand([param(0), param(-100)])
    def test_set_page_config_sidebar_width_invalid(self, invalid_value: int):
        with pytest.raises(StreamlitValueError, match=rf"Got {invalid_value}\."):
            st.set_page_config(initial_sidebar_state=invalid_value)

    def test_set_page_config_menu_items_about(self):
        menu_items = {" about": "*This is an about. This accepts markdown.*"}
        st.set_page_config(menu_items=menu_items)
        c = self.get_message_from_queue().page_config_changed.menu_items
        assert c.about_section_md == "*This is an about. This accepts markdown.*"

    def test_set_page_config_menu_items_bug_and_help(self):
        menu_items = {
            "report a bug": "https://report_a_bug.com",
            "GET HELP": "https://get_help.com",
        }
        st.set_page_config(menu_items=menu_items)
        c = self.get_message_from_queue().page_config_changed.menu_items
        assert not c.hide_report_a_bug
        assert not c.hide_get_help
        assert c.about_section_md == ""
        assert c.report_a_bug_url == "https://report_a_bug.com"
        assert c.get_help_url == "https://get_help.com"

    def test_set_page_config_menu_items_empty_string(self):
        with pytest.raises(StreamlitInvalidURLError, match="mailto:"):
            menu_items = {"report a bug": "", "GET HELP": "", "about": ""}
            st.set_page_config(menu_items=menu_items)

    def test_set_page_config_menu_items_none(self):
        menu_items = {"report a bug": None, "GET HELP": None, "about": None}
        st.set_page_config(menu_items=menu_items)
        c = self.get_message_from_queue().page_config_changed.menu_items
        assert c.hide_report_a_bug
        assert c.hide_get_help
        assert c.about_section_md == ""

    def test_set_page_config_menu_items_invalid(self):
        with pytest.raises(
            StreamlitValueError, match=r"`invalid` is not a supported menu item key"
        ):
            menu_items = {"invalid": "fdsa"}
            st.set_page_config(menu_items=menu_items)

    def test_set_page_config_menu_items_empty_dict(self):
        st.set_page_config(menu_items={})
        c = self.get_message_from_queue().page_config_changed.menu_items
        assert c.about_section_md == ""

    def test_set_page_config_run_every_omitted(self) -> None:
        """Omitting ``run_every`` leaves the protobuf field unset."""
        st.set_page_config(page_title="Hello")
        c = self.get_message_from_queue().page_config_changed
        assert not c.HasField("run_every")

    def test_set_page_config_run_every_none(self) -> None:
        """Explicit ``run_every=None`` encodes ``0.0`` to disable auto-rerun."""
        st.set_page_config(run_every=None)
        c = self.get_message_from_queue().page_config_changed
        assert c.HasField("run_every")
        assert c.run_every == 0.0

    @parameterized.expand(
        [
            param("min_int", 1, 1.0),
            param("min_float", 1.0, 1.0),
            param("int_seconds", 5, 5.0),
            param("float_seconds", 2.5, 2.5),
            param("min_str", "1s", 1.0),
            param("str_seconds", "5s", 5.0),
            param("str_minutes", "1m", 60.0),
            param("str_compound", "1h23s", 3623.0),
            param("min_timedelta", timedelta(seconds=1), 1.0),
            param("timedelta", timedelta(minutes=2, seconds=30), 150.0),
            param("numpy_int", np.int64(5), 5.0),
        ]
    )
    def test_set_page_config_run_every_valid(
        self, _name: str, value: Any, expected: float
    ) -> None:
        """Valid ``run_every`` values resolve to float seconds on the proto."""
        st.set_page_config(run_every=value)
        c = self.get_message_from_queue().page_config_changed
        assert c.HasField("run_every")
        assert c.run_every == expected

    @parameterized.expand(
        [
            param("zero_int", 0),
            param("zero_float", 0.0),
            param("negative_int", -5),
            param("sub_second_float", 0.5),
            param("just_under_one", 0.999),
            param("zero_str", "0s"),
            param("negative_str", "-1s"),
            param("sub_second_str", "500ms"),
            param("zero_timedelta", timedelta(0)),
            param("sub_second_timedelta", timedelta(milliseconds=999)),
            param("negative_timedelta", timedelta(seconds=-10)),
            param("nan", float("nan")),
            param("pos_inf", float("inf")),
            param("neg_inf", float("-inf")),
        ]
    )
    def test_set_page_config_run_every_below_min_or_non_finite(
        self, _name: str, invalid_value: int | float | timedelta | str
    ) -> None:
        """Values below 1 second or non-finite raise ``StreamlitValueError``."""
        with pytest.raises(
            StreamlitValueError,
            match=r"at least 1 second.*run_every=None",
        ):
            st.set_page_config(run_every=invalid_value)

    @parameterized.expand(
        [
            param("empty", ""),
            param("garbage", "abc"),
            param("nat", "NaT"),
            param("unknown_unit", "5lightyears"),
        ]
    )
    def test_set_page_config_run_every_bad_time_string(
        self, _name: str, invalid_string: str
    ) -> None:
        """Unparseable time strings raise ``StreamlitBadTimeStringError``."""
        with pytest.raises(StreamlitBadTimeStringError):
            st.set_page_config(run_every=invalid_string)

    @parameterized.expand(
        [
            param("bool_true", True),
            param("bool_false", False),
            param("numpy_timedelta64", np.timedelta64(5000, "ms")),
            param("list", [5]),
            param("dict", {"seconds": 5}),
        ]
    )
    def test_set_page_config_run_every_invalid_type(
        self, _name: str, invalid_value: object
    ) -> None:
        """Unsupported types (including ``bool``) raise ``StreamlitInvalidParameterTypeError``."""
        with pytest.raises(StreamlitInvalidParameterTypeError, match="run_every"):
            st.set_page_config(run_every=invalid_value)  # type: ignore[arg-type]

    def test_set_page_config_run_every_is_keyword_only(self) -> None:
        """``run_every`` cannot be passed as a 6th positional argument."""
        with pytest.raises(TypeError):
            st.set_page_config(None, None, None, None, None, 5)  # type: ignore[call-arg]

    def test_set_page_config_run_every_records_telemetry(self) -> None:
        """``SharedRunState.page_run_every_seconds`` tracks resolved ``run_every``."""
        ctx = get_script_run_ctx()
        assert ctx is not None
        ctx.gather_usage_stats = True

        assert ctx.shared.page_run_every_seconds is None

        st.set_page_config(run_every=5)
        assert ctx.shared.page_run_every_seconds == 5.0

        # Omitting run_every in a subsequent call preserves the recorded interval.
        st.set_page_config(page_title="Updated")
        assert ctx.shared.page_run_every_seconds == 5.0

        # Passing a new interval updates it.
        st.set_page_config(run_every="10s")
        assert ctx.shared.page_run_every_seconds == 10.0

        # Explicit None clears it.
        st.set_page_config(run_every=None)
        assert ctx.shared.page_run_every_seconds is None

        # reset() clears any recorded interval between runs.
        st.set_page_config(run_every=3)
        assert ctx.shared.page_run_every_seconds == 3.0
        ctx.shared.reset()
        assert ctx.shared.page_run_every_seconds is None

    def test_set_page_config_run_every_skips_telemetry_when_disabled(self) -> None:
        """Skip recording ``page_run_every_seconds`` when ``gather_usage_stats`` is disabled."""
        ctx = get_script_run_ctx()
        assert ctx is not None
        ctx.gather_usage_stats = False

        st.set_page_config(run_every=5)
        assert ctx.shared.page_run_every_seconds is None

    @parameterized.expand(
        [
            ({}, {}),
            (
                {
                    "HELLO_1": 4,
                    "Hello_2": "world",
                    "hElLo_3": 5.5,
                    "": "",
                },
                {"hello_1": 4, "hello_2": "world", "hello_3": 5.5, "": ""},
            ),
        ]
    )
    def test_lower_clean_dict_keys(self, input_dict, answer_dict):
        return_dict = _lower_clean_dict_keys(input_dict)
        assert return_dict == answer_dict

    def test_set_page_config_no_op_without_ctx(self):
        """When no script run context exists, ``set_page_config`` enqueues nothing.

        The early ``return`` when ``get_script_run_ctx()`` is ``None`` prevents the
        page-config message from reaching the (otherwise populated) message queue.
        """
        with mock.patch(
            "streamlit.commands.page_config.get_script_run_ctx",
            return_value=None,
        ):
            st.set_page_config(page_title="Hello")

        assert self.forward_msg_queue._queue == []


def test_get_favicon_string_material_icon() -> None:
    """A ``:material/...:`` page icon is validated and returned as a Material icon."""
    assert _get_favicon_string(":material/thumb_up:") == ":material/thumb_up:"


def test_get_favicon_string_converts_path_to_str() -> None:
    """A ``Path`` page icon is converted to a string before ``image_to_url``."""
    with mock.patch(
        "streamlit.commands.page_config.image_to_url",
        return_value="https://mock.url",
    ) as mock_image_to_url:
        result = _get_favicon_string(Path("some/icon.png"))

    assert result == "https://mock.url"
    # The Path must be stringified before reaching image_to_url.
    assert isinstance(mock_image_to_url.call_args.args[0], str)


def test_get_favicon_string_reraises_for_non_string_icon() -> None:
    """Re-raise ``image_to_url`` errors when the page icon is not a string.

    String icons fall through to be returned as-is (they may be emoji shortcodes),
    but a non-string icon that ``image_to_url`` cannot handle must propagate.
    """
    with (
        mock.patch(
            "streamlit.commands.page_config.image_to_url",
            side_effect=RuntimeError("boom"),
        ),
        pytest.raises(RuntimeError, match="boom"),
    ):
        _get_favicon_string(b"123")


def test_get_favicon_string_reraises_streamlit_errors_for_string_icon() -> None:
    """Re-raise ``StreamlitAPIException`` for a string icon instead of returning it.

    That error means Streamlit rejected the image, so falling back to the string
    would hide the reason.
    """
    with (
        mock.patch(
            "streamlit.commands.page_config.image_to_url",
            side_effect=StreamlitAPIException("unsupported", error_id="test"),
        ),
        pytest.raises(StreamlitAPIException, match="unsupported"),
    ):
        _get_favicon_string("icon.eps")
