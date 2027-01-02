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

"""st.pagination unit tests."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.widgets.pagination import PaginationSerde
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitDuplicateElementId,
    StreamlitInvalidParameterTypeError,
    StreamlitValueError,
    StreamlitValueOutOfRangeError,
)
from streamlit.proto.ButtonLikeSize_pb2 import ButtonLikeSize as ButtonLikeSizeProto
from streamlit.runtime.state.session_state import get_script_run_ctx
from streamlit.runtime.state.widget_checks import Violation
from tests.delta_generator_test_case import DeltaGeneratorTestCase
from tests.streamlit.elements.layout_test_utils import WidthConfigFields


class TestPaginationSerde:
    """Tests for PaginationSerde serializer/deserializer."""

    def test_serialize_value(self):
        """Test that int value is serialized correctly."""
        serde = PaginationSerde(default=1, num_pages=10)
        assert serde.serialize(5) == 5

    def test_deserialize_valid_value(self):
        """Test that valid value is deserialized correctly."""
        serde = PaginationSerde(default=1, num_pages=10)
        assert serde.deserialize(5) == 5

    def test_deserialize_none_returns_default(self):
        """Test that None returns default value."""
        serde = PaginationSerde(default=3, num_pages=10)
        assert serde.deserialize(None) == 3

    @pytest.mark.parametrize(
        "ui_value",
        [0, -1, 11, 100],
        ids=["zero", "negative", "exceeds_max", "far_exceeds_max"],
    )
    def test_deserialize_passes_an_out_of_range_page_through(
        self, ui_value: int
    ) -> None:
        """An out-of-range page is validate's to refuse, never read as the default."""
        serde = PaginationSerde(default=1, num_pages=10)
        assert serde.deserialize(ui_value) == ui_value

    @pytest.mark.parametrize(
        ("ui_value", "expected"),
        [
            (None, None),
            (1, None),
            (10, None),
            (0, Violation("out_of_range", {"min_value": 1, "max_value": 10})),
            (11, Violation("out_of_range", {"min_value": 1, "max_value": 10})),
        ],
    )
    def test_validate(self, ui_value: int | None, expected: Violation | None) -> None:
        """A page is a whole number in 1..num_pages."""
        serde = PaginationSerde(default=1, num_pages=10)
        assert serde.validate(ui_value) == expected


class TestPaginationCommand(DeltaGeneratorTestCase):
    """Tests for the st.pagination command."""

    def test_basic_pagination(self):
        """Test basic pagination with num_pages."""
        val = st.pagination(10)
        assert val == 1

        delta = self.get_delta_from_queue().new_element.pagination
        assert delta.num_pages == 10
        assert delta.default == 1

    def test_custom_default(self):
        """Test pagination with custom default."""
        val = st.pagination(10, default=5)
        assert val == 5

        delta = self.get_delta_from_queue().new_element.pagination
        assert delta.default == 5

    def test_max_visible_pages(self):
        """Test pagination with max_visible_pages."""
        st.pagination(10, max_visible_pages=5)

        delta = self.get_delta_from_queue().new_element.pagination
        assert delta.max_visible_pages == 5

    def test_max_visible_pages_none(self):
        """Test pagination with max_visible_pages=None (no limit)."""
        st.pagination(10, max_visible_pages=None)

        delta = self.get_delta_from_queue().new_element.pagination
        assert not delta.HasField("max_visible_pages")

    def test_max_visible_pages_zero(self):
        """Test pagination with max_visible_pages=0 (arrows only)."""
        st.pagination(10, max_visible_pages=0)

        delta = self.get_delta_from_queue().new_element.pagination
        assert delta.max_visible_pages == 0

    def test_disabled_state(self):
        """Test that disabled state is set correctly."""
        st.pagination(10, disabled=True)

        delta = self.get_delta_from_queue().new_element.pagination
        assert delta.disabled is True

    def test_enabled_state(self):
        """Test that enabled state is the default."""
        st.pagination(10)

        delta = self.get_delta_from_queue().new_element.pagination
        assert delta.disabled is False

    @parameterized.expand(
        [
            (None, "BUTTON_LIKE_SIZE_UNSPECIFIED"),
            ("small", "BUTTON_LIKE_SIZE_SMALL"),
            ("medium", "BUTTON_LIKE_SIZE_MEDIUM"),
            ("large", "BUTTON_LIKE_SIZE_LARGE"),
        ]
    )
    def test_size(self, size: str | None, expected: str):
        """Test that size maps to the proto enum and None stays unspecified."""
        st.pagination(10, size=size)  # ty: ignore[invalid-argument-type]

        delta = self.get_delta_from_queue().new_element.pagination
        assert delta.size == getattr(ButtonLikeSizeProto, expected)

    def test_invalid_size_raises(self):
        """Test that an unsupported size raises before the element is created."""
        with pytest.raises(StreamlitValueError):
            st.pagination(10, size="huge")  # type: ignore[arg-type]

    def test_size_is_not_part_of_the_widget_id(self):
        """Test that unkeyed widgets that differ only in size share an ID."""
        st.pagination(10, size="small")
        with pytest.raises(StreamlitDuplicateElementId):
            st.pagination(10, size="large")


class TestPaginationValidation(DeltaGeneratorTestCase):
    """Tests for st.pagination input validation."""

    def test_num_pages_must_be_positive(self):
        """Test that num_pages must be >= 1."""
        with pytest.raises(StreamlitAPIException) as e:
            st.pagination(0)
        assert "`num_pages` must be an integer of at least 1" in str(e.value)

        with pytest.raises(StreamlitAPIException) as e:
            st.pagination(-5)
        assert "`num_pages` must be an integer of at least 1" in str(e.value)

    def test_default_must_be_in_range(self):
        """Values outside [1, num_pages] raise StreamlitValueOutOfRangeError."""
        with pytest.raises(StreamlitValueOutOfRangeError) as e:
            st.pagination(10, default=0)
        assert "required range [1, 10]" in str(e.value)

        with pytest.raises(StreamlitValueOutOfRangeError) as e:
            st.pagination(10, default=11)
        assert "required range [1, 10]" in str(e.value)

    def test_default_must_be_int(self):
        """Non-int values raise StreamlitInvalidParameterTypeError.

        True is a subclass of int and would otherwise be treated as page 1.
        """
        with pytest.raises(StreamlitInvalidParameterTypeError) as e:
            st.pagination(10, default=True)
        assert e.value.exec_kwargs["parameter"] == "default"

        with pytest.raises(StreamlitInvalidParameterTypeError) as e:
            st.pagination(10, default="1")
        assert e.value.exec_kwargs["parameter"] == "default"

    def test_max_visible_pages_negative(self):
        """Test that negative max_visible_pages raises exception."""
        with pytest.raises(StreamlitAPIException) as e:
            st.pagination(10, max_visible_pages=-1)
        assert "`max_visible_pages` must be a non-negative integer or None" in str(
            e.value
        )


class TestPaginationWidthConfig(DeltaGeneratorTestCase):
    """Tests for st.pagination width configuration."""

    def test_default_width_is_content(self):
        """Test that default width is content."""
        st.pagination(10)

        el = self.get_delta_from_queue().new_element
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_CONTENT.value
        )
        assert el.width_config.use_content is True

    def test_stretch_width(self):
        """Test that stretch width is set correctly."""
        st.pagination(10, width="stretch")

        el = self.get_delta_from_queue().new_element
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.USE_STRETCH.value
        )
        assert el.width_config.use_stretch is True

    def test_pixel_width(self):
        """Test that pixel width is set correctly."""
        st.pagination(10, width=200)

        el = self.get_delta_from_queue().new_element
        assert (
            el.width_config.WhichOneof("width_spec")
            == WidthConfigFields.PIXEL_WIDTH.value
        )
        assert el.width_config.pixel_width == 200


class TestPaginationSessionState(DeltaGeneratorTestCase):
    """Tests for st.pagination session state integration."""

    def test_widget_state_via_session_state(self):
        """Test that widget state can be set via session_state."""
        st.session_state.pagination_key = 5
        val = st.pagination(10, key="pagination_key")
        assert val == 5

    def test_key_types(self):
        """Test that different key types are handled correctly."""
        st.pagination(10, key="string_key")
        delta = self.get_delta_from_queue().new_element.pagination
        assert delta.id.endswith("-string_key")

    def test_on_change_callback_registered(self):
        """Test that on_change callback is registered."""
        st.pagination(10, on_change=lambda: None)

        ctx = get_script_run_ctx()
        assert ctx is not None
        session_state = ctx.session_state._state
        widget_id = session_state.get_widget_states()[0].id
        metadata = session_state._new_widget_state.widget_metadata.get(widget_id)
        assert metadata is not None
        assert metadata.callback is not None

    @parameterized.expand(
        [
            ("string", "bogus", True),
            ("zero", 0, True),
            ("above_max", 11, True),
            ("bool", True, False),
        ]
    )
    def test_invalid_widget_value_resets_to_default(
        self, _case: str, invalid_value: object, expect_proto_update: bool
    ) -> None:
        """Invalid widget values that bypass serde fall back to the default page.

        For most invalid values the widget rewrites the proto to page 1. ``True``
        is an exception: Python treats ``1 == True``, so the proto is left
        unchanged.
        """
        widget_state = MagicMock()
        widget_state.value = invalid_value
        widget_state.value_changed = False
        with patch(
            "streamlit.elements.widgets.pagination.register_widget",
            return_value=widget_state,
        ):
            val = st.pagination(10, key="pag_invalid")
        assert val == 1
        proto = self.get_delta_from_queue().new_element.pagination
        if expect_proto_update:
            assert proto.value == 1
            assert proto.set_value is True
        else:
            assert proto.set_value is False


class TestPaginationFormIntegration(DeltaGeneratorTestCase):
    """Tests for st.pagination form integration."""

    def test_outside_form(self):
        """Test that form_id is empty outside of a form."""
        st.pagination(10)

        proto = self.get_delta_from_queue().new_element.pagination
        assert proto.form_id == ""

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form(self):
        """Test that form_id is set correctly inside of a form."""
        with st.form("form"):
            st.pagination(10)

        # 2 elements: form block, widget
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        proto = self.get_delta_from_queue(1).new_element.pagination
        assert proto.form_id == form_proto.form.form_id


class TestPaginationStableId(DeltaGeneratorTestCase):
    """Tests for st.pagination widget ID stability."""

    def test_stable_id_with_key(self):
        """Test that the widget ID is stable when a stable key is provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # First render
            st.pagination(
                10,
                key="pagination_key",
                default=1,
                max_visible_pages=7,
                width="content",
                disabled=False,
            )
            proto1 = self.get_delta_from_queue().new_element.pagination
            id1 = proto1.id

            # Second render with different non-key params including num_pages
            # Since key_as_main_identity=True, num_pages should not affect the ID
            st.pagination(
                20,
                key="pagination_key",
                default=5,
                max_visible_pages=5,
                width="stretch",
                disabled=True,
            )
            proto2 = self.get_delta_from_queue().new_element.pagination
            id2 = proto2.id
            assert id1 == id2


class TestPaginationDuplicateId(DeltaGeneratorTestCase):
    """Tests for st.pagination duplicate ID error messages."""

    def test_duplicate_element_id_error_message(self):
        """Test that duplicate widget ID produces helpful error message."""
        with pytest.raises(StreamlitAPIException) as exception:
            st.pagination(10)
            st.pagination(10)

        # Make sure the correct name is used in the error message
        assert "pagination" in str(exception.value)


class TestPaginationBindQueryParams(DeltaGeneratorTestCase):
    """Tests for st.pagination bind='query-params' functionality."""

    def test_bind_query_params_sets_query_param_key(self):
        """Test that bind='query-params' with a key sets query_param_key in proto."""
        st.pagination(10, key="my_key", bind="query-params")

        proto = self.get_delta_from_queue().new_element.pagination
        assert proto.query_param_key == "my_key"

    def test_bind_query_params_without_key_raises_exception(self):
        """Test that bind='query-params' without a key raises an exception."""
        with pytest.raises(StreamlitAPIException, match=r"must have a unique 'key'"):
            st.pagination(10, bind="query-params")

    def test_no_bind_does_not_set_query_param_key(self):
        """Test that without bind parameter, query_param_key is not set."""
        st.pagination(10, key="my_key")

        proto = self.get_delta_from_queue().new_element.pagination
        assert proto.query_param_key == ""

    def test_invalid_bind_value_raises_exception(self):
        """Test that an invalid bind value raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError, match=r"Invalid `bind` value"):
            st.pagination(10, key="my_key", bind="invalid-value")

    def test_bind_with_custom_default(self):
        """Test that bind works with custom default page."""
        st.pagination(10, default=5, key="my_key", bind="query-params")

        proto = self.get_delta_from_queue().new_element.pagination
        assert proto.query_param_key == "my_key"
        assert proto.default == 5


class PaginationOnChangeModeTest(DeltaGeneratorTestCase):
    """Test on_change mode functionality (rerun, ignore, callable)."""

    @parameterized.expand(
        [
            ("ignore", "ignore", True),
            ("rerun", "rerun", False),
            ("none", None, False),
            ("callback", lambda: None, False),
        ]
    )
    def test_on_change_mode_sets_ignore_rerun_proto_field(
        self, _name: str, on_change: Any, expected_ignore_rerun: bool
    ) -> None:
        """Test that on_change modes set the ignore_rerun proto field."""
        st.pagination(10, on_change=on_change)

        c = self.get_delta_from_queue().new_element.pagination
        assert c.ignore_rerun is expected_ignore_rerun

    def test_on_change_invalid_mode_raises_exception(self) -> None:
        """Test that invalid on_change mode raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.pagination(10, on_change="invalid")

        assert "on_change" in str(exc_info.value)
        assert "'rerun'" in str(exc_info.value)
        assert "'ignore'" in str(exc_info.value)
        assert "a callback function" in str(exc_info.value)

    def test_on_change_non_string_value_raises_exception(self) -> None:
        """Test that a non-string, non-callable on_change raises StreamlitValueError."""
        with pytest.raises(StreamlitValueError) as exc_info:
            st.pagination(10, on_change=[])  # type: ignore[arg-type]

        assert "on_change" in str(exc_info.value)

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_on_change_ignore_allowed_inside_form(self) -> None:
        """Test that on_change='ignore' inside a form does not raise."""
        with st.form("form"):
            st.pagination(10, on_change="ignore")

        c = self.get_delta_from_queue(1).new_element.pagination
        assert c.ignore_rerun is True
