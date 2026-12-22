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

# ruff: noqa: E501

from __future__ import annotations

import copy
import json
import unittest
from contextlib import nullcontext
from typing import TYPE_CHECKING, Any, ClassVar
from unittest import mock
from unittest.mock import MagicMock, Mock, patch

import altair as alt
import pandas as pd
import pyarrow as pa
import pytest
from packaging import version
from parameterized import parameterized

import streamlit as st
from streamlit.dataframe_util import (
    convert_anything_to_arrow_bytes,
    convert_arrow_bytes_to_pandas_df,
    convert_arrow_table_to_arrow_bytes,
)
from streamlit.elements.lib.built_in_chart_utils import _PROTECTION_SUFFIX
from streamlit.elements.vega_charts import (
    VegaLiteState,
    VegaLiteStateSerde,
    _convert_altair_to_vega_lite_spec,
    _extract_selection_parameters,
    _is_geojson_or_topojson_payload,
    _parse_selection_mode,
    _reset_counter_pattern,
    _stabilize_vega_json_spec,
    _to_arrow_dataset,
    arrow_buffers,
    loads_data_from_url,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitMissingRequiredParameterError,
    StreamlitValueError,
)
from streamlit.proto.VegaLiteChart_pb2 import VegaLiteChart as VegaLiteChartProto
from streamlit.runtime.caching import cached_message_replay
from streamlit.type_util import is_altair_version_less_than
from streamlit.util import ReadOnlyAttributeDictionary, calc_hash
from tests.delta_generator_test_case import DeltaGeneratorTestCase

if TYPE_CHECKING:
    from collections.abc import Callable

df1 = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
df2 = pd.DataFrame([["E", "F", "G", "H"], [11, 12, 13, 14]], index=["a", "b"]).T
autosize_spec = {"autosize": {"type": "fit", "contains": "padding"}}
_LOOKUP_POPULATION = pd.DataFrame({"id": [1, 2], "population": [100, 200]})
_TWO_POLYGON_FEATURE_COLLECTION = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "id": 1,
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
            },
            "properties": {"name": "left"},
        },
        {
            "type": "Feature",
            "id": 2,
            "geometry": {
                "type": "Polygon",
                "coordinates": [[[1, 0], [2, 0], [2, 1], [1, 1], [1, 0]]],
            },
            "properties": {"name": "right"},
        },
    ],
}


def _spec_feature_collections(spec: dict[str, Any]) -> list[dict[str, Any]]:
    datasets = spec.get("datasets")
    assert isinstance(datasets, dict)
    return [
        payload
        for payload in datasets.values()
        if isinstance(payload, dict) and payload.get("type") == "FeatureCollection"
    ]


def test_vega_lite_serde_returns_typed_state() -> None:
    """The Vega-Lite serde returns a typed event state."""
    result = VegaLiteStateSerde(["brush"]).deserialize(None)

    assert isinstance(result, VegaLiteState)
    assert result.selection.brush == {}
    assert result["selection"]["brush"] == {}
    # Nested selection must be a stable stored instance (not a per-access copy).
    assert result["selection"] is result["selection"]
    assert result.selection is result["selection"]


def test_vega_lite_state_is_read_only() -> None:
    """The Vega-Lite event state is read-only at the top and nested levels.

    It also keeps its typed class through deepcopy, since Session State
    deep-copies the initial widget value.
    """
    result = VegaLiteStateSerde(["brush"]).deserialize(None)

    with pytest.raises(TypeError, match="Widget state is read-only"):
        result["selection"] = {}
    with pytest.raises(TypeError, match="Widget state is read-only"):
        result.selection = {}  # type: ignore[misc]
    with pytest.raises(TypeError, match="Widget state is read-only"):
        result["selection"]["brush"] = {"x": 1}

    # Read access still works, and deepcopy preserves the concrete type.
    assert result.selection.brush == {}
    assert isinstance(copy.deepcopy(result), VegaLiteState)


def test_vega_lite_serde_deserializes_selection_json() -> None:
    """Non-empty selection JSON is parsed and wrapped for stable bracket access."""
    payload = json.dumps({"selection": {"brush": {"x": [1, 2]}}})
    result = VegaLiteStateSerde(["brush"]).deserialize(payload)
    assert result.selection.brush == {"x": [1, 2]}
    assert result["selection"] is result.selection


def test_vega_lite_serde_returns_empty_state_when_selection_key_missing() -> None:
    """JSON without a ``selection`` key yields the empty typed selection state."""
    result = VegaLiteStateSerde(["brush"]).deserialize(json.dumps({"other": 1}))
    assert result.selection.brush == {}


def test_vega_lite_state_wraps_plain_selection_dict_and_other_keys() -> None:
    """A plain dict ``selection`` is wrapped; unrelated keys use the base getter."""
    state = VegaLiteState({"selection": {"brush": {"x": 1}}, "other": 2})
    selection = state["selection"]
    assert isinstance(selection, ReadOnlyAttributeDictionary)
    assert selection["brush"] == {"x": 1}
    assert state["selection"] is selection
    assert state["other"] == 2


def merge_dicts(x, y):
    z = x.copy()
    z.update(y)
    return z


def create_advanced_altair_chart() -> alt.Chart | alt.VConcatChart:
    """Create an advanced Altair chart based on concatenation and with parameters."""
    iris = alt.UrlData(
        "https://cdn.jsdelivr.net/npm/vega-datasets@v1.29.0/data/iris.json"
    )

    point = alt.selection_point()
    interval = alt.selection_interval()

    base = (
        alt.Chart()
        .mark_point()
        .encode(
            color="species:N",
            tooltip=alt.value(None),
        )
        .properties(width=200, height=200)
    )

    chart = alt.vconcat(data=iris)
    for y_encoding in ["petalLength:Q", "petalWidth:Q"]:
        row = alt.hconcat()
        for x_encoding in ["sepalLength:Q", "sepalWidth:Q"]:
            row |= base.encode(x=x_encoding, y=y_encoding)
        chart &= row
    chart = chart.add_params(point)
    return chart.add_params(interval)


class AltairChartTest(DeltaGeneratorTestCase):
    """Test the `st.altair_chart` command."""

    def test_altair_chart(self):
        """Test that it can be called with args."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")
        EXPECTED_DATAFRAME = pd.DataFrame(
            {
                "a": ["A", "B", "C", "D"],
                "b": [28, 55, 43, 91],
            }
        )

        st.altair_chart(chart)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert not proto.HasField("data")
        assert len(proto.datasets) == 1
        pd.testing.assert_frame_equal(
            convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data),
            EXPECTED_DATAFRAME,
        )

        spec_dict = json.loads(proto.spec)
        assert spec_dict["encoding"] == {
            "y": {"field": "b", "type": "quantitative"},
            "x": {"field": "a", "type": "nominal"},
        }
        assert spec_dict["data"] == {"name": proto.datasets[0].name}
        assert spec_dict["mark"] in ["bar", {"type": "bar"}]
        assert "encoding" in spec_dict
        assert proto.selection_mode == []
        assert proto.id == ""
        assert proto.form_id == ""
        assert not proto.HasField("alt")

    def test_altair_chart_alt(self):
        """Non-empty alt is marshalled; omitted/None/blank leave the field unset."""
        df = pd.DataFrame({"a": ["A", "B"], "b": [1, 2]})
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")

        st.altair_chart(chart, alt="Bar chart of categories")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.HasField("alt")
        assert proto.alt == "Bar chart of categories"
        assert "description" not in json.loads(proto.spec)

        st.altair_chart(chart)
        assert not self.get_delta_from_queue().new_element.vega_lite_chart.HasField(
            "alt"
        )

        st.altair_chart(chart, alt=None)
        assert not self.get_delta_from_queue().new_element.vega_lite_chart.HasField(
            "alt"
        )

    @parameterized.expand(
        [
            ("",),
            ("   ",),
        ]
    )
    def test_altair_chart_empty_alt_is_treated_as_unset(self, blank_alt: str):
        """Empty or whitespace-only alt must not set the proto field."""
        df = pd.DataFrame({"a": ["A", "B"], "b": [1, 2]})
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")
        st.altair_chart(chart, alt=blank_alt)
        assert not self.get_delta_from_queue().new_element.vega_lite_chart.HasField(
            "alt"
        )

    def test_altair_chart_strips_alt_whitespace(self):
        """Leading and trailing whitespace are stripped before marshalling."""
        df = pd.DataFrame({"a": ["A", "B"], "b": [1, 2]})
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")
        st.altair_chart(chart, alt="  Bar chart of categories  ")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.HasField("alt")
        assert proto.alt == "Bar chart of categories"

    def test_altair_chart_alt_does_not_mutate_spec_description(self):
        """Author description stays in hashed JSON when alt is also set."""
        df = pd.DataFrame({"a": ["A", "B"], "b": [1, 2]})
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(x="a", y="b")
            .properties(description="Altair description")
        )
        with patch("streamlit.elements.vega_charts._LOGGER.warning") as mock_warning:
            st.altair_chart(chart, alt="Streamlit alt")
            mock_warning.assert_called_once()
            assert mock_warning.call_args.kwargs.get("stack_info") is True

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.alt == "Streamlit alt"
        assert json.loads(proto.spec)["description"] == "Altair description"

    def test_altair_chart_uses_convert_anything_to_df(self):
        """Test that st.altair_chart uses convert_anything_to_df to convert input data."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")

        with mock.patch(
            "streamlit.dataframe_util.convert_anything_to_pandas_df"
        ) as convert_anything_to_df:
            convert_anything_to_df.return_value = df

            st.altair_chart(chart)
            convert_anything_to_df.assert_called_once()

    @parameterized.expand(
        [
            ("streamlit", "streamlit"),
            (None, ""),
        ]
    )
    def test_theme(self, theme_value, proto_value):
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")

        st.altair_chart(chart, theme=theme_value)

        el = self.get_delta_from_queue().new_element
        assert el.vega_lite_chart.theme == proto_value

    def test_bad_theme(self):
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")

        with pytest.raises(StreamlitValueError):
            st.altair_chart(chart, theme="bad_theme")

    def test_works_with_element_replay(self):
        """Test that element replay works for vega if used as non-widget element."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")

        @st.cache_data(show_spinner=False)
        def cache_element():
            st.altair_chart(chart)

        with patch(
            "streamlit.runtime.caching.cache_utils.replay_cached_messages",
            wraps=cached_message_replay.replay_cached_messages,
        ) as replay_cached_messages_mock:
            cache_element()
            el = self.get_delta_from_queue().new_element.vega_lite_chart
            assert el.spec != ""
            # The first time the cached function is called, the replay function is not called
            replay_cached_messages_mock.assert_not_called()

            cache_element()
            el = self.get_delta_from_queue().new_element.vega_lite_chart
            assert el.spec != ""
            # The second time the cached function is called, the replay function is called
            replay_cached_messages_mock.assert_called_once()

            cache_element()
            el = self.get_delta_from_queue().new_element.vega_lite_chart
            assert el.spec != ""
            # The third time the cached function is called, the replay function is called
            replay_cached_messages_mock.assert_called()

    def test_empty_altair_chart_throws_error(self):
        with pytest.raises(TypeError):
            st.altair_chart(use_container_width=True)

    @parameterized.expand(
        [
            ("rerun", ["my_param"]),
            ("ignore", []),
            (lambda: None, ["my_param"]),
        ]
    )
    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_altair_on_select(self, on_select: Any, expected_selection_mode: list[str]):
        point = alt.selection_point(name="my_param")
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)

        st.altair_chart(chart, on_select=on_select)
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.selection_mode == expected_selection_mode

    def test_dataset_names_stay_stable(self):
        """Test that dataset names stay stable across multiple calls
        with new Pandas objects containing the same data.
        """
        # Execution 1:
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")
        st.altair_chart(chart)
        chart_el_1 = self.get_delta_from_queue().new_element

        # Execution 2 (recreate the same chart with new objects)
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")
        st.altair_chart(chart)

        chart_el_2 = self.get_delta_from_queue().new_element

        # Make sure that there is one named dataset:
        assert len(chart_el_1.vega_lite_chart.datasets) == 1
        # The names should not have changes
        assert [dataset.name for dataset in chart_el_1.vega_lite_chart.datasets] == [
            dataset.name for dataset in chart_el_2.vega_lite_chart.datasets
        ]
        # The specs should also be the same:
        assert chart_el_1.vega_lite_chart.spec == chart_el_2.vega_lite_chart.spec

    @parameterized.expand(
        [
            (True),
            (False),
            ("invalid"),
        ]
    )
    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_altair_on_select_invalid(self, on_select):
        point = alt.selection_point(name="name")
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)

        with pytest.raises(StreamlitValueError):
            st.altair_chart(chart, on_select=on_select)

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_altair_no_name_point_selection(self):
        point = alt.selection_point()
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)

        st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert "param_1" in proto.spec
        assert "param1" not in proto.spec
        assert proto.selection_mode == ["param_1"]
        assert proto.id != ""
        assert proto.form_id == ""

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_altair_no_name_interval_selection(self):
        interval = alt.selection_interval()
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(interval)

        st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert "param_1" in proto.spec
        assert "param1" not in proto.spec

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_altair_named_point_selection(self):
        point = alt.selection_point(name="point")
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)

        st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert "point" in proto.spec
        assert "param_1" not in proto.spec
        assert proto.selection_mode == ["point"]
        assert proto.id != ""
        assert proto.form_id == ""

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_altair_named_interval_selection(self):
        interval = alt.selection_interval(name="interval")
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(interval)

        st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert "interval" in proto.spec
        assert proto.selection_mode == ["interval"]
        assert proto.id != ""
        assert proto.form_id == ""

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_altair_on_select_initial_returns(self):
        """Test st.altair returns an empty selection as initial result."""
        interval = alt.selection_interval(name="my_param")
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(interval)

        event = st.altair_chart(chart, on_select="rerun", key="chart_selection")

        assert event.selection.my_param == {}

        # Check that the selection state is added to the session state:
        assert st.session_state.chart_selection.selection.my_param == {}

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form_on_select_rerun(self):
        """Test that form id is marshalled correctly inside of a form."""
        with st.form("form"):
            point = alt.selection_point(name="point")
            df = pd.DataFrame(
                [["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]
            ).T
            chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)

            st.altair_chart(chart, on_select="rerun")

        # 2 elements will be created: form block, altair_chart
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        vega_lite_proto = self.get_delta_from_queue(1).new_element.vega_lite_chart
        assert vega_lite_proto.form_id == form_proto.form.form_id

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_outside_form_on_select_rerun(self):
        """Test that form id is marshalled correctly outside of a form."""
        with st.form("form"):
            point = alt.selection_point(name="point")
            df = pd.DataFrame(
                [["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]
            ).T
            chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)

            st.altair_chart(chart, on_select="ignore")

        # 2 elements will be created: form block, altair_chart
        assert len(self.get_all_deltas_from_queue()) == 2

        vega_lite_proto = self.get_delta_from_queue(1).new_element.vega_lite_chart
        assert vega_lite_proto.form_id == ""

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_throws_exception_if_provided_selection_mode_not_found(self):
        """Test that an exception is thrown if the provided selection mode is not found in the spec."""
        interval = alt.selection_interval(name="my_interval_selection")
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(interval)

        with pytest.raises(StreamlitAPIException):
            st.altair_chart(
                chart, on_select="rerun", selection_mode=["not_existing_param"]
            )

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_respects_selection_mode_parameter(self):
        """Test that the selection_mode parameter is respected."""
        interval = alt.selection_interval(name="my_interval_selection")
        point = alt.selection_point(name="my_point_selection")
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(x="a", y="b")
            .add_params(interval)
            .add_params(point)
        )

        st.altair_chart(chart, on_select="rerun", selection_mode=["my_point_selection"])
        vega_lite_proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert vega_lite_proto.selection_mode == ["my_point_selection"]

    def test_throws_exception_if_no_selections_defined_in_spec(self):
        """Test that an exception is thrown if no selections are defined in the spec
        but `on_select` is activated.
        """
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b")

        with pytest.raises(StreamlitAPIException):
            st.altair_chart(chart, on_select="rerun")

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this is used with selections activated
        inside a cached function."""
        point = alt.selection_point(name="point")
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)

        st.cache_data(lambda: st.altair_chart(chart, on_select="rerun"))()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-3).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_that_altair_chart_spec_stays_stable(self):
        """Test that st.altair_chart stays stable across multiple calls."""
        # Execution 1:
        chart = create_advanced_altair_chart()
        st.altair_chart(chart)

        initial_spec = self.get_delta_from_queue().new_element.vega_lite_chart.spec

        # Create the same chart 100 times and check that the spec is the same:
        for _ in range(100):
            chart = create_advanced_altair_chart()
            st.altair_chart(chart)

            el = self.get_delta_from_queue().new_element
            assert el.vega_lite_chart.spec == initial_spec

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_multiview_chart_with_selections(self):
        """Test that multi-view / composite charts work with selections."""
        chart = create_advanced_altair_chart()

        # Should NOT raise exception - multi-view selections are now supported
        event = st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        # Verify selections are properly configured
        assert len(proto.selection_mode) == 2  # point and interval selections
        assert proto.id != ""

        # Verify the selection state is returned
        assert hasattr(event, "selection")

    def test_chart_from_json_data_survives_roundtrip(self) -> None:
        """A from_json chart's data must be delivered, and delivered correctly.

        Charts rebuilt with ``alt.Chart.from_json`` carry their data as inline
        datasets referenced by name from the spec. Streamlit used to overwrite the
        chart's ``datasets`` with only the Arrow-serialized ones it collected
        itself, which is empty in this case, so the spec referenced a dataset that
        was never sent and the chart rendered with axes but no data. See #6269.
        """
        df = pd.DataFrame({"x": [0, 1, 2], "y": [3, 4, 5]})
        chart = alt.Chart(df).mark_line().encode(x=alt.X("x"), y=alt.Y("y"))

        st.altair_chart(alt.Chart.from_json(chart.to_json()))

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)

        # The spec references its data by name, so that name must resolve to a
        # dataset that was actually sent on the proto.
        data_name = spec["data"]["name"]
        sent_names = [dataset.name for dataset in proto.datasets]
        assert data_name in sent_names, (
            f"spec references dataset {data_name!r} but only {sent_names} were sent"
        )

        # The delivered data must match the original frame, not merely be non-empty.
        sent = proto.datasets[sent_names.index(data_name)]
        pd.testing.assert_frame_equal(
            convert_arrow_bytes_to_pandas_df(sent.data.data),
            df,
            check_dtype=False,
        )

    def test_layered_chart_from_json_keeps_its_inline_datasets(self) -> None:
        """Layered from_json charts must keep every named dataset the layers reference.

        A layered chart shares one named dataset across its layers, so the same
        overwrite left every layer without data. See #6269.
        """
        df = pd.DataFrame({"x": [0, 1, 2], "y": [0, 1, 2]})
        base = alt.Chart(df)
        layered = alt.layer(
            base.mark_line().encode(x="x", y="y"),
            base.mark_point().encode(x="x", y="y"),
        )

        st.altair_chart(alt.Chart.from_json(layered.to_json()))

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        sent_names = [dataset.name for dataset in proto.datasets]

        # Collect every dataset name referenced anywhere in the spec (top level
        # plus each layer), and require all of them to have been delivered.
        referenced = set()
        for view in [spec, *spec.get("layer", [])]:
            data_spec = view.get("data")
            if isinstance(data_spec, dict) and "name" in data_spec:
                referenced.add(data_spec["name"])

        assert referenced, "layered spec referenced no named data at all"
        missing = referenced - set(sent_names)
        assert not missing, f"spec references {missing} but only {sent_names} were sent"
        for name in referenced:
            sent = proto.datasets[sent_names.index(name)]
            pd.testing.assert_frame_equal(
                convert_arrow_bytes_to_pandas_df(sent.data.data),
                df,
                check_dtype=False,
            )

    def test_regular_chart_datasets_still_arrow_serialized(self) -> None:
        """The normal (non-from_json) path must be unchanged by the merge.

        A chart built directly from a dataframe should still have its data routed
        through the Arrow dataset transformer rather than inlined into the spec.
        """
        df = pd.DataFrame({"x": [0, 1, 2], "y": [0, 1, 2]})
        chart = alt.Chart(df).mark_line().encode(x=alt.X("x"), y=alt.Y("y"))

        st.altair_chart(chart)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        # Data is still passed by reference, and the referenced dataset is
        # delivered as an Arrow dataset on the proto (not inlined in the spec).
        assert "name" in spec["data"]
        assert len(proto.datasets) == 1
        assert proto.datasets[0].name == spec["data"]["name"]
        # The name is the content hash of the Arrow bytes.
        assert proto.datasets[0].name == calc_hash(proto.datasets[0].data.data)
        # Decode it to confirm the payload really is Arrow bytes for this df, so
        # this cannot pass on a merge that left raw JSON values in place.
        pd.testing.assert_frame_equal(
            convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data),
            df,
            check_dtype=False,
        )

    def test_inline_geojson_featurecollection_stays_in_spec_datasets(self) -> None:
        """Inline FeatureCollection named datasets stay in spec JSON, not Arrow."""
        chart = (
            alt.Chart(
                alt.InlineData(
                    values=_TWO_POLYGON_FEATURE_COLLECTION,
                    format=alt.DataFormat(property="features", type="json"),
                )
            )
            .mark_geoshape()
            .encode(color="properties.name:N")
        )

        st.altair_chart(chart)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        geo_payloads = _spec_feature_collections(spec)
        assert len(geo_payloads) == 1
        assert len(geo_payloads[0]["features"]) == 2
        assert spec["data"]["format"]["type"] == "json"
        assert len(proto.datasets) == 0

    def test_lookup_dataframe_still_arrow_serialized_on_proto(self) -> None:
        """Lookup tables stay on proto.datasets as Arrow, not JSON in the spec."""
        geo = alt.Data(
            url="https://example.invalid/map.json",
            format=alt.DataFormat(property="features", type="json"),
        )
        chart = (
            alt.Chart(geo)
            .mark_geoshape()
            .encode(color="population:Q")
            .transform_lookup(
                lookup="id",
                from_=alt.LookupData(
                    _LOOKUP_POPULATION, "id", list(_LOOKUP_POPULATION.columns)
                ),
            )
        )

        st.altair_chart(chart)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        assert not spec.get("datasets")

        assert len(proto.datasets) == 1
        lookup_df = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)
        pd.testing.assert_frame_equal(
            lookup_df[["id", "population"]].reset_index(drop=True),
            _LOOKUP_POPULATION.reset_index(drop=True),
            check_dtype=False,
        )

    def test_inline_geojson_plus_lookup_keeps_geo_in_spec_and_table_on_proto(
        self,
    ) -> None:
        """Mixed geoshape charts keep geometry in spec and the lookup table as Arrow."""
        chart = (
            alt.Chart(
                alt.InlineData(
                    values=_TWO_POLYGON_FEATURE_COLLECTION,
                    format=alt.DataFormat(property="features", type="json"),
                )
            )
            .mark_geoshape()
            .encode(color="population:Q")
            .transform_lookup(
                lookup="id",
                from_=alt.LookupData(
                    _LOOKUP_POPULATION, "id", list(_LOOKUP_POPULATION.columns)
                ),
            )
        )

        st.altair_chart(chart)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        geo_payloads = _spec_feature_collections(spec)
        assert len(geo_payloads) == 1
        assert len(geo_payloads[0]["features"]) == 2
        assert not any(
            isinstance(payload, list) for payload in spec["datasets"].values()
        )

        assert len(proto.datasets) == 1
        lookup_df = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)
        pd.testing.assert_frame_equal(
            lookup_df[["id", "population"]].reset_index(drop=True),
            _LOOKUP_POPULATION.reset_index(drop=True),
            check_dtype=False,
        )
        assert "features" not in lookup_df.columns


class AltairChartWidthTest(DeltaGeneratorTestCase):
    """Test altair_chart width parameter functionality."""

    @parameterized.expand(
        [
            # width, expected_width_spec, expected_width_value
            ("stretch", "use_stretch", True),
            ("content", "use_content", True),
            (500, "pixel_width", 500),
            (None, "use_stretch", True),  # Default to stretch when None
        ]
    )
    def test_altair_chart_width_combinations(
        self,
        width: str | int | None,
        expected_width_spec: str,
        expected_width_value: bool | int,
    ):
        """Test altair_chart with various width combinations."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(
                x=alt.X("a:O"),
                y=alt.Y("b:Q"),
            )
        )

        if width is None:
            st.altair_chart(chart)
        else:
            st.altair_chart(chart, width=width)

        el = self.get_delta_from_queue().new_element

        # Check width configuration
        assert el.width_config.WhichOneof("width_spec") == expected_width_spec
        assert getattr(el.width_config, expected_width_spec) == expected_width_value

    @parameterized.expand(
        [
            # Test parameters: use_container_width, width, expected_width_spec, expected_width_value
            (
                True,
                None,
                "use_stretch",
                True,
            ),  # use_container_width=True -> width="stretch"
            (
                False,
                None,
                "use_content",
                True,
            ),  # use_container_width=False -> width="content"
            (
                True,
                500,
                "use_stretch",
                True,
            ),  # use_container_width=True overrides integer width
            (
                True,
                "content",
                "use_stretch",
                True,
            ),  # use_container_width=True overrides string width
            (
                False,
                "content",
                "use_content",
                True,
            ),  # use_container_width=False, width="content"
            (
                False,
                500,
                "pixel_width",
                500,
            ),  # use_container_width=False, integer width -> respect integer
        ]
    )
    @patch("streamlit.elements.vega_charts.show_deprecation_warning")
    def test_altair_chart_use_container_width_deprecation(
        self,
        use_container_width: bool,
        width: int | str | None,
        expected_width_spec: str,
        expected_width_value: bool | int,
        mock_warning: Mock,
    ):
        """Test that use_container_width shows deprecation warning and is correctly translated to
        the new width parameter."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(
                x=alt.X("a:O"),
                y=alt.Y("b:Q"),
            )
        )

        kwargs = {"use_container_width": use_container_width}
        if width is not None:
            kwargs["width"] = width

        st.altair_chart(chart, **kwargs)

        mock_warning.assert_called_once()

        el = self.get_delta_from_queue().new_element

        # Should be translated to the correct width configuration
        assert el.width_config.WhichOneof("width_spec") == expected_width_spec
        assert getattr(el.width_config, expected_width_spec) == expected_width_value

    @parameterized.expand(
        [
            ("width", "invalid_width"),
            ("width", 0),  # width must be positive
            ("width", -100),  # negative width
        ]
    )
    def test_altair_chart_validation_errors(
        self, param_name: str, invalid_value: str | int
    ):
        """Test that invalid width values raise validation errors."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(
                x=alt.X("a:O"),
                y=alt.Y("b:Q"),
            )
        )

        kwargs = {param_name: invalid_value}
        with pytest.raises(StreamlitAPIException):
            st.altair_chart(chart, **kwargs)

    @pytest.mark.skipif(
        is_altair_version_less_than("5.0.0"),
        reason="This test only runs if altair is >= 5.0.0",
    )
    def test_altair_chart_width_with_selections(self):
        """Test that width works correctly with selections enabled."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(
                x=alt.X("a:O"),
                y=alt.Y("b:Q"),
            )
            .add_params(alt.selection_point("my_param"))
        )

        result = st.altair_chart(
            chart, width=600, on_select="rerun", key="test_altair_chart"
        )

        # Check that the chart element has the correct width configuration
        el = self.get_delta_from_queue().new_element
        assert el.width_config.WhichOneof("width_spec") == "pixel_width"
        assert el.width_config.pixel_width == 600

        # Check that selections are still working
        assert hasattr(result, "selection")
        assert result.selection.my_param == {}

    @parameterized.expand(
        [
            # Test name, chart description, chart creation function
            (
                "regular_chart",
                "Regular charts",
                lambda df: (
                    alt.Chart(df)
                    .mark_bar()
                    .encode(
                        x=alt.X("a:O"),
                        y=alt.Y("b:Q"),
                    )
                ),
            ),
            (
                "vconcat_chart",
                "Vertical concatenation charts",
                lambda df: alt.vconcat(
                    alt.Chart(df)
                    .mark_bar()
                    .encode(
                        x=alt.X("a:O"),
                        y=alt.Y("b:Q"),
                    ),
                    alt.Chart(df)
                    .mark_point()
                    .encode(
                        x=alt.X("a:O"),
                        y=alt.Y("b:Q"),
                    ),
                ),
            ),
        ]
    )
    def test_altair_chart_default_width_stretch_charts(
        self, test_name: str, chart_description: str, chart_func: Callable
    ):
        """Test that certain Altair chart types default to 'stretch' width."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = chart_func(df)

        st.altair_chart(chart)

        el = self.get_delta_from_queue().new_element

        assert el.width_config.WhichOneof("width_spec") == "use_stretch"
        assert el.width_config.use_stretch is True

    @parameterized.expand(
        [
            # Test name, chart description, chart creation function
            (
                "facet_chart",
                "Facet charts",
                lambda df: (
                    alt.Chart(df)
                    .mark_bar()
                    .encode(
                        x=alt.X("a:O"),
                        y=alt.Y("b:Q"),
                        facet=alt.Facet("a:O"),
                    )
                ),
            ),
            (
                "facet_chart_row",
                "Charts with row faceting",
                lambda df: (
                    alt.Chart(df)
                    .mark_bar()
                    .encode(
                        x=alt.X("a:O"),
                        y=alt.Y("b:Q"),
                        row=alt.Row("a:O"),
                    )
                ),
            ),
            (
                "facet_chart_column",
                "Charts with column faceting",
                lambda df: (
                    alt.Chart(df)
                    .mark_bar()
                    .encode(
                        x=alt.X("a:O"),
                        y=alt.Y("b:Q"),
                        column=alt.Column("a:O"),
                    )
                ),
            ),
            (
                "hconcat_chart",
                "Horizontal concatenation charts",
                lambda df: alt.hconcat(
                    alt.Chart(df)
                    .mark_bar()
                    .encode(
                        x=alt.X("a:O"),
                        y=alt.Y("b:Q"),
                    ),
                    alt.Chart(df)
                    .mark_point()
                    .encode(
                        x=alt.X("a:O"),
                        y=alt.Y("b:Q"),
                    ),
                ),
            ),
            (
                "repeat_chart",
                "Repeat charts",
                lambda df: (
                    alt.Chart(df)
                    .mark_bar()
                    .encode(
                        x=alt.X(alt.repeat("row"), type="ordinal"),
                        y=alt.Y("b:Q"),
                    )
                    .repeat(row=["a", "b"])
                ),
            ),
            (
                "nested_vconcat_hconcat",
                "Nested vconcat+hconcat charts (issue #13410)",
                lambda df: alt.vconcat(
                    alt.Chart(df).mark_bar().encode(x=alt.X("a:O"), y=alt.Y("b:Q")),
                    alt.hconcat(
                        alt.Chart(df)
                        .mark_point()
                        .encode(x=alt.X("a:O"), y=alt.Y("b:Q")),
                        alt.Chart(df)
                        .mark_line()
                        .encode(x=alt.X("a:O"), y=alt.Y("b:Q")),
                    ),
                ),
            ),
        ]
    )
    def test_altair_chart_default_width_content_charts(
        self, test_name: str, chart_description: str, chart_func: Callable
    ):
        """Test that certain Altair chart types default to 'content' width."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = chart_func(df)

        st.altair_chart(chart)

        el = self.get_delta_from_queue().new_element

        assert el.width_config.WhichOneof("width_spec") == "use_content"
        assert el.width_config.use_content is True


class AltairChartHeightTest(DeltaGeneratorTestCase):
    """Test altair_chart height parameter functionality."""

    @parameterized.expand(
        [
            # height, expected_height_spec, expected_height_value
            ("content", "use_content", True),
            ("stretch", "use_stretch", True),
            (400, "pixel_height", 400),
        ]
    )
    def test_altair_chart_height_combinations(
        self,
        height: str | int,
        expected_height_spec: str,
        expected_height_value: bool | int,
    ):
        """Test altair_chart with various height combinations."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(
                x=alt.X("a:O"),
                y=alt.Y("b:Q"),
            )
        )

        st.altair_chart(chart, height=height)

        el = self.get_delta_from_queue().new_element

        # Check height configuration
        assert el.height_config.WhichOneof("height_spec") == expected_height_spec
        assert getattr(el.height_config, expected_height_spec) == expected_height_value

    @parameterized.expand(
        [
            ("height", "invalid_height"),
            ("height", 0),  # height must be positive
            ("height", -100),  # negative height
        ]
    )
    def test_altair_chart_height_validation_errors(
        self, param_name: str, invalid_value: str | int
    ):
        """Test that invalid height values raise validation errors."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(
                x=alt.X("a:O"),
                y=alt.Y("b:Q"),
            )
        )

        kwargs = {param_name: invalid_value}
        with pytest.raises(StreamlitAPIException):
            st.altair_chart(chart, **kwargs)

    def test_altair_chart_default_height_content(self):
        """Test that default height is 'content'."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(
                x=alt.X("a:O"),
                y=alt.Y("b:Q"),
            )
        )

        st.altair_chart(chart)

        el = self.get_delta_from_queue().new_element

        assert el.height_config.WhichOneof("height_spec") == "use_content"
        assert el.height_config.use_content is True

    @pytest.mark.skipif(
        is_altair_version_less_than("5.0.0"),
        reason="This test only runs if altair is >= 5.0.0",
    )
    def test_altair_chart_height_with_selections(self):
        """Test that height works correctly with selections enabled."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        chart = (
            alt.Chart(df)
            .mark_bar()
            .encode(
                x=alt.X("a:O"),
                y=alt.Y("b:Q"),
            )
            .add_params(alt.selection_point("my_param"))
        )

        result = st.altair_chart(
            chart, height=300, on_select="rerun", key="test_altair_chart_height"
        )

        # Check that the chart element has the correct height configuration
        el = self.get_delta_from_queue().new_element
        assert el.height_config.WhichOneof("height_spec") == "pixel_height"
        assert el.height_config.pixel_height == 300

        # Check that selections are still working
        assert hasattr(result, "selection")
        assert result.selection.my_param == {}


class MultiViewSelectionsTest(DeltaGeneratorTestCase):
    """Test selections on multi-view / composite Altair charts."""

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_layer_chart_with_selections(self):
        """Test that layer charts work with selections."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        sel = alt.selection_point(name="layer_sel")
        chart = alt.layer(
            alt.Chart(df).mark_line().encode(x="a:O", y="b:Q"),
            alt.Chart(df).mark_circle().encode(x="a:O", y="b:Q").add_params(sel),
        )

        event = st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.selection_mode == ["layer_sel"]
        assert proto.id != ""
        assert event.selection.layer_sel == {}

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_hconcat_chart_with_selections(self):
        """Test that horizontal concatenation charts work with selections."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        sel = alt.selection_interval(name="hconcat_brush")
        chart = alt.hconcat(
            alt.Chart(df).mark_circle().encode(x="a:O", y="b:Q").add_params(sel),
            alt.Chart(df).mark_bar().encode(x="a:O", y="b:Q"),
        )

        event = st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.selection_mode == ["hconcat_brush"]
        assert proto.id != ""
        assert event.selection.hconcat_brush == {}

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_vconcat_chart_with_selections(self):
        """Test that vertical concatenation charts work with selections."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        sel = alt.selection_point(name="vconcat_point")
        chart = alt.vconcat(
            alt.Chart(df).mark_circle().encode(x="a:O", y="b:Q").add_params(sel),
            alt.Chart(df).mark_bar().encode(x="a:O", y="b:Q"),
        )

        event = st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.selection_mode == ["vconcat_point"]
        assert proto.id != ""
        assert event.selection.vconcat_point == {}

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_facet_chart_with_selections(self):
        """Test that faceted charts work with selections."""
        df = pd.DataFrame(
            {"x": [1, 2, 3, 4], "y": [10, 20, 30, 40], "cat": ["A", "A", "B", "B"]}
        )
        sel = alt.selection_point(name="facet_sel")
        chart = (
            alt.Chart(df)
            .mark_circle()
            .encode(x="x:Q", y="y:Q")
            .add_params(sel)
            .facet(column="cat:N")
        )

        event = st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.selection_mode == ["facet_sel"]
        assert proto.id != ""
        assert event.selection.facet_sel == {}

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_repeat_chart_with_selections(self):
        """Test that repeat charts work with selections."""
        df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6], "c": [7, 8, 9]})
        sel = alt.selection_interval(name="repeat_sel")
        chart = (
            alt.Chart(df)
            .mark_circle()
            .encode(
                x=alt.X(alt.repeat("column"), type="quantitative"),
                y=alt.Y(alt.repeat("row"), type="quantitative"),
            )
            .add_params(sel)
            .repeat(row=["a", "b"], column=["b", "c"])
        )

        event = st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.selection_mode == ["repeat_sel"]
        assert proto.id != ""
        assert event.selection.repeat_sel == {}

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_nested_composition_with_selections(self):
        """Test that nested compositions (vconcat + hconcat) work with selections."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        sel = alt.selection_point(name="nested_sel")
        base = alt.Chart(df).mark_circle().encode(x="a:O", y="b:Q").add_params(sel)
        chart = alt.vconcat(
            base,
            alt.hconcat(base, base),
        )

        event = st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        # Altair deduplicates identical selection params
        assert proto.selection_mode == ["nested_sel"]
        assert proto.id != ""
        assert event.selection.nested_sel == {}

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_multiview_chart_with_multiple_selections(self):
        """Test that multi-view charts work with multiple selection parameters."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        point_sel = alt.selection_point(name="my_point")
        interval_sel = alt.selection_interval(name="my_interval")

        chart = alt.layer(
            alt.Chart(df).mark_line().encode(x="a:O", y="b:Q"),
            alt.Chart(df)
            .mark_circle()
            .encode(x="a:O", y="b:Q")
            .add_params(point_sel, interval_sel),
        )

        event = st.altair_chart(chart, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        # Both selections should be detected
        assert set(proto.selection_mode) == {"my_point", "my_interval"}
        assert proto.id != ""
        assert event.selection.my_point == {}
        assert event.selection.my_interval == {}

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_multiview_chart_with_selection_mode_filter(self):
        """Test that selection_mode parameter filters selections on multi-view charts."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        point_sel = alt.selection_point(name="my_point")
        interval_sel = alt.selection_interval(name="my_interval")

        chart = alt.layer(
            alt.Chart(df).mark_line().encode(x="a:O", y="b:Q"),
            alt.Chart(df)
            .mark_circle()
            .encode(x="a:O", y="b:Q")
            .add_params(point_sel, interval_sel),
        )

        # Only activate one of the selections
        event = st.altair_chart(chart, on_select="rerun", selection_mode=["my_point"])
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        # Only the specified selection should be active
        assert proto.selection_mode == ["my_point"]
        assert event.selection.my_point == {}
        # Verify that the unactivated selection is NOT included in the selection state
        assert not hasattr(event.selection, "my_interval")


class VegaLiteMultiViewSelectionsTest(DeltaGeneratorTestCase):
    """Test selections on multi-view Vega-Lite charts with raw specs.

    Unlike Altair which hoists params to the top level, raw Vega-Lite specs
    can have params defined at any level in the view hierarchy. These tests
    verify that recursive parameter extraction works correctly.
    """

    def test_vega_lite_layer_with_nested_params(self):
        """Test layer chart with params defined in a nested view."""
        spec = {
            "data": {"values": [{"x": 1, "y": 10}, {"x": 2, "y": 20}]},
            "layer": [
                {
                    "mark": "line",
                    "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                },
                {
                    "mark": "circle",
                    "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                    "params": [{"name": "nested_sel", "select": {"type": "point"}}],
                },
            ],
        }

        event = st.vega_lite_chart(spec, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.selection_mode == ["nested_sel"]
        assert proto.id != ""
        assert event.selection.nested_sel == {}

    def test_vega_lite_hconcat_with_nested_params(self):
        """Test hconcat chart with params in each view."""
        spec = {
            "data": {
                "values": [{"x": 1, "y": 10, "cat": "A"}, {"x": 2, "y": 20, "cat": "B"}]
            },
            "hconcat": [
                {
                    "mark": "circle",
                    "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                    "params": [{"name": "left_sel", "select": {"type": "point"}}],
                },
                {
                    "mark": "bar",
                    "encoding": {"x": {"field": "cat"}, "y": {"field": "y"}},
                    "params": [{"name": "right_sel", "select": {"type": "interval"}}],
                },
            ],
        }

        event = st.vega_lite_chart(spec, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert set(proto.selection_mode) == {"left_sel", "right_sel"}
        assert proto.id != ""
        assert event.selection.left_sel == {}
        assert event.selection.right_sel == {}

    def test_vega_lite_vconcat_with_nested_params(self):
        """Test vconcat chart with params in nested view."""
        spec = {
            "data": {"values": [{"x": 1, "y": 10}, {"x": 2, "y": 20}]},
            "vconcat": [
                {
                    "mark": "circle",
                    "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                    "params": [{"name": "vconcat_sel", "select": {"type": "point"}}],
                },
                {"mark": "bar", "encoding": {"x": {"field": "x"}, "y": {"field": "y"}}},
            ],
        }

        event = st.vega_lite_chart(spec, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.selection_mode == ["vconcat_sel"]
        assert proto.id != ""
        assert event.selection.vconcat_sel == {}

    def test_vega_lite_facet_with_nested_params(self):
        """Test facet chart with params in the spec view."""
        spec = {
            "data": {
                "values": [{"x": 1, "y": 10, "cat": "A"}, {"x": 2, "y": 20, "cat": "B"}]
            },
            "facet": {"column": {"field": "cat"}},
            "spec": {
                "mark": "circle",
                "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                "params": [{"name": "facet_sel", "select": {"type": "point"}}],
            },
        }

        event = st.vega_lite_chart(spec, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.selection_mode == ["facet_sel"]
        assert proto.id != ""
        assert event.selection.facet_sel == {}

    def test_vega_lite_deeply_nested_params(self):
        """Test deeply nested params in vconcat > hconcat structure."""
        spec = {
            "data": {"values": [{"x": 1, "y": 10}, {"x": 2, "y": 20}]},
            "vconcat": [
                {
                    "mark": "line",
                    "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                },
                {
                    "hconcat": [
                        {
                            "mark": "circle",
                            "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                            "params": [
                                {"name": "deep_sel", "select": {"type": "interval"}}
                            ],
                        },
                        {
                            "mark": "bar",
                            "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                        },
                    ]
                },
            ],
        }

        event = st.vega_lite_chart(spec, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.selection_mode == ["deep_sel"]
        assert proto.id != ""
        assert event.selection.deep_sel == {}

    def test_vega_lite_mixed_top_and_nested_params(self):
        """Test spec with both top-level and nested params."""
        spec = {
            "data": {"values": [{"x": 1, "y": 10}, {"x": 2, "y": 20}]},
            "params": [{"name": "top_sel", "select": {"type": "point"}}],
            "layer": [
                {
                    "mark": "line",
                    "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                },
                {
                    "mark": "circle",
                    "encoding": {"x": {"field": "x"}, "y": {"field": "y"}},
                    "params": [{"name": "nested_sel", "select": {"type": "interval"}}],
                },
            ],
        }

        event = st.vega_lite_chart(spec, on_select="rerun")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert set(proto.selection_mode) == {"top_sel", "nested_sel"}
        assert proto.id != ""
        assert event.selection.top_sel == {}
        assert event.selection.nested_sel == {}


class VegaLiteChartTest(DeltaGeneratorTestCase):
    """Test the `st.vega_lite_chart` command."""

    def test_no_args(self):
        """Test that an error is raised when called with no args."""
        with pytest.raises(StreamlitMissingRequiredParameterError) as exc:
            st.vega_lite_chart()
        assert exc.value.exec_kwargs["parameter"] == "spec"

    def test_none_args(self):
        """Test that an error is raised when called with args set to None."""
        with pytest.raises(StreamlitMissingRequiredParameterError) as exc:
            st.vega_lite_chart(None, None)
        assert exc.value.exec_kwargs["parameter"] == "spec"

    def test_spec_but_no_data(self):
        """Test that it can be called with only data set to None."""
        st.vega_lite_chart(None, {"mark": "rect"})

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert not proto.HasField("data")
        assert json.loads(proto.spec) == merge_dicts(autosize_spec, {"mark": "rect"})
        assert not proto.HasField("alt")

    def test_vega_lite_chart_alt(self):
        """Non-empty alt is marshalled; omitted/None/blank leave the field unset."""
        st.vega_lite_chart({"mark": "rect"}, alt="A rectangle chart")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.HasField("alt")
        assert proto.alt == "A rectangle chart"
        assert "description" not in json.loads(proto.spec)

        st.vega_lite_chart({"mark": "rect"})
        assert not self.get_delta_from_queue().new_element.vega_lite_chart.HasField(
            "alt"
        )

        st.vega_lite_chart({"mark": "rect"}, alt=None)
        assert not self.get_delta_from_queue().new_element.vega_lite_chart.HasField(
            "alt"
        )

    @parameterized.expand(
        [
            ("",),
            ("   ",),
        ]
    )
    def test_vega_lite_chart_empty_alt_is_treated_as_unset(self, blank_alt: str):
        """Empty or whitespace-only alt must not set the proto field."""
        st.vega_lite_chart({"mark": "rect"}, alt=blank_alt)
        assert not self.get_delta_from_queue().new_element.vega_lite_chart.HasField(
            "alt"
        )

    def test_vega_lite_chart_strips_alt_whitespace(self):
        """Leading and trailing whitespace are stripped before marshalling."""
        st.vega_lite_chart({"mark": "rect"}, alt="  A rectangle chart  ")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.HasField("alt")
        assert proto.alt == "A rectangle chart"

    def test_vega_lite_chart_alt_does_not_mutate_spec_description(self):
        """Author description stays in hashed JSON when alt is also set."""
        with patch("streamlit.elements.vega_charts._LOGGER.warning") as mock_warning:
            st.vega_lite_chart(
                {"mark": "rect", "description": "Spec description"},
                alt="Streamlit alt",
            )
            mock_warning.assert_called_once()
            assert mock_warning.call_args.kwargs.get("stack_info") is True

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.alt == "Streamlit alt"
        assert json.loads(proto.spec)["description"] == "Spec description"

    def test_vega_lite_chart_alt_handles_invalid_list_description(self):
        """An invalid list description does not prevent alt from being applied."""
        with patch("streamlit.elements.vega_charts._LOGGER.warning") as mock_warning:
            st.vega_lite_chart(
                {"mark": "rect", "description": ["not", "a", "string"]},
                alt="Streamlit alt",
            )
            mock_warning.assert_called_once()

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.alt == "Streamlit alt"

    def test_vega_lite_chart_alt_preserves_adversarial_plain_text(self):
        """Quotes and angle brackets stay literal on the proto (no HTML path)."""
        adversarial = 'Chart of "A < B" & sales <script>alert(1)</script>'
        st.vega_lite_chart({"mark": "rect"}, alt=adversarial)
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.HasField("alt")
        assert proto.alt == adversarial

    def test_spec_in_arg1(self):
        """Test that it can be called with spec as the 1st arg."""
        st.vega_lite_chart({"mark": "rect"})

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert not proto.HasField("data")
        assert json.loads(proto.spec) == merge_dicts(autosize_spec, {"mark": "rect"})

    def test_data_in_spec(self):
        """Test passing data=df inside the spec."""
        st.vega_lite_chart({"mark": "rect", "data": df1})

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        pd.testing.assert_frame_equal(
            convert_arrow_bytes_to_pandas_df(proto.data.data), df1, check_dtype=False
        )
        assert json.loads(proto.spec) == merge_dicts(autosize_spec, {"mark": "rect"})

    def test_vega_lite_chart_uses_convert_anything_to_df(self):
        """Test that st.vega_lite_chart uses convert_anything_to_df to convert input data."""

        with patch(
            "streamlit.dataframe_util.convert_anything_to_pandas_df"
        ) as convert_anything_to_df:
            convert_anything_to_df.return_value = df1

            st.vega_lite_chart({"mark": "rect", "data": df1})
            convert_anything_to_df.assert_called_once()

    def test_data_values_in_spec(self):
        """Test passing data={values: df} inside the spec."""
        st.vega_lite_chart({"mark": "rect", "data": {"values": df1}})

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        pd.testing.assert_frame_equal(
            convert_arrow_bytes_to_pandas_df(proto.data.data), df1, check_dtype=False
        )
        assert json.loads(proto.spec) == merge_dicts(autosize_spec, {"mark": "rect"})

    def test_vega_lite_chart_with_builtin_color_name(self):
        """Test that built-in color names in raw Vega-Lite specs are passed through.

        Built-in color names (red, blue, etc.) in raw st.vega_lite_chart specs
        are passed through to the frontend unchanged, where they are resolved
        to theme colors. This documents that the feature works for raw Vega-Lite
        specs, not just the built-in chart helpers.
        """
        df = pd.DataFrame({"x": [1, 2, 3], "y": [10, 20, 30]})

        # Create a raw Vega-Lite spec with a built-in color name
        st.vega_lite_chart(
            df,
            {
                "mark": "line",
                "encoding": {
                    "x": {"field": "x", "type": "quantitative"},
                    "y": {"field": "y", "type": "quantitative"},
                    "color": {"value": "red"},  # Built-in color name
                },
            },
        )

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # The backend passes through the color name unchanged
        # (frontend will resolve "red" to theme.redColor)
        assert chart_spec["encoding"]["color"]["value"] == "red"

    def test_datasets_in_spec(self):
        """Test passing datasets={foo: df} inside the spec."""
        st.vega_lite_chart({"mark": "rect", "datasets": {"foo": df1}})

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert not proto.HasField("data")
        assert json.loads(proto.spec) == merge_dicts(autosize_spec, {"mark": "rect"})

    def test_datasets_correctly_in_spec(self):
        """Test passing datasets={foo: df}, data={name: 'foo'} in the spec."""
        st.vega_lite_chart(
            {"mark": "rect", "datasets": {"foo": df1}, "data": {"name": "foo"}}
        )

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert not proto.HasField("data")
        assert json.loads(proto.spec) == merge_dicts(
            autosize_spec, {"data": {"name": "foo"}, "mark": "rect"}
        )

    @parameterized.expand(
        [
            (
                "feature_collection",
                {
                    "type": "FeatureCollection",
                    "features": [
                        {
                            "type": "Feature",
                            "geometry": {"type": "Point", "coordinates": [0, 0]},
                            "properties": {"name": "a"},
                        }
                    ],
                },
                {"type": "json", "property": "features"},
            ),
            (
                "topology",
                {
                    "type": "Topology",
                    "arcs": [],
                    "objects": {
                        "layer": {"type": "GeometryCollection", "geometries": []}
                    },
                },
                {"type": "topojson"},
            ),
            (
                "topology_without_type",
                {
                    "arcs": [],
                    "objects": {
                        "layer": {"type": "GeometryCollection", "geometries": []}
                    },
                },
                {"type": "topojson"},
            ),
            (
                "feature_list",
                [
                    {
                        "type": "Feature",
                        "geometry": {"type": "Point", "coordinates": [0, 0]},
                        "properties": {},
                    }
                ],
                {"type": "json"},
            ),
            (
                "polygon_geometry",
                {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [1, 0], [1, 1], [0, 1], [0, 0]]],
                },
                {"type": "json"},
            ),
        ]
    )
    def test_geo_named_dataset_stays_in_vega_lite_spec(
        self,
        _case: str,
        payload: dict[str, Any] | list[dict[str, Any]],
        format_spec: dict[str, str],
    ) -> None:
        """GeoJSON/TopoJSON named datasets stay in spec JSON, not Arrow."""
        st.vega_lite_chart(
            {
                "mark": {"type": "geoshape"},
                "data": {"name": "geo", "format": format_spec},
                "datasets": {"geo": payload},
            }
        )

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        assert spec["datasets"]["geo"] == payload
        assert len(proto.datasets) == 0

    def test_json_format_record_list_still_arrow_serialized(self) -> None:
        """A JSON-format list of plain records is still Arrow-serialized."""
        records = [{"x": 1, "y": 2}]
        st.vega_lite_chart(
            {
                "mark": "bar",
                "data": {"name": "foo", "format": {"type": "json"}},
                "datasets": {"foo": records},
            }
        )

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        assert "datasets" not in spec
        assert len(proto.datasets) == 1
        records_df = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)
        assert set(records_df.columns) >= {"x", "y"}

    def test_json_format_columnar_dict_still_arrow_serialized(self) -> None:
        """A JSON-format columnar dict is still Arrow-serialized, not kept as JSON."""
        columnar = {"a": [1, 2], "b": [3, 4]}
        st.vega_lite_chart(
            {
                "mark": "bar",
                "data": {"name": "foo", "format": {"type": "json"}},
                "datasets": {"foo": columnar},
            }
        )

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        assert "datasets" not in spec
        assert len(proto.datasets) == 1
        columns_df = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)
        assert set(columns_df.columns) >= {"a", "b"}

    def test_geo_type_lookalike_dict_still_arrow_serialized(self) -> None:
        """A dict with a GeoJSON type name but no geometry members is still Arrow."""
        lookalike = {"type": "Point", "value": [1, 2]}
        st.vega_lite_chart(
            {
                "mark": "bar",
                "data": {"name": "foo", "format": {"type": "json"}},
                "datasets": {"foo": lookalike},
            }
        )

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        assert "datasets" not in spec
        assert len(proto.datasets) == 1
        lookalike_df = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)
        assert set(lookalike_df.columns) >= {"type", "value"}

    def test_topojson_lookalike_columnar_dict_still_arrow_serialized(self) -> None:
        """A columnar dict with arcs/objects columns is still Arrow, not TopoJSON."""
        lookalike = {"arcs": [1, 2], "objects": ["a", "b"]}
        st.vega_lite_chart(
            {
                "mark": "bar",
                "data": {"name": "foo", "format": {"type": "json"}},
                "datasets": {"foo": lookalike},
            }
        )

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        assert "datasets" not in spec
        assert len(proto.datasets) == 1
        lookalike_df = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)
        assert set(lookalike_df.columns) >= {"arcs", "objects"}

    def test_top_level_geojson_values_stay_in_spec(self) -> None:
        """Top-level data.values FeatureCollection stays in spec JSON with format."""
        st.vega_lite_chart(
            {
                "data": {
                    "values": _TWO_POLYGON_FEATURE_COLLECTION,
                    "format": {"type": "json", "property": "features"},
                },
                "mark": {"type": "geoshape"},
            }
        )

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec = json.loads(proto.spec)
        assert spec["data"]["values"] == _TWO_POLYGON_FEATURE_COLLECTION
        assert spec["data"]["format"] == {"type": "json", "property": "features"}
        assert not proto.HasField("data")

    def test_geojson_hash_rejects_non_json_types(self) -> None:
        """GeoJSON hashing uses the same JSON serialization as spec transport."""
        import numpy as np

        payload = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {"n": np.int64(1)},
                }
            ],
        }
        with pytest.raises(TypeError):
            _to_arrow_dataset(payload, {})

    def test_kwargs_raises_type_error(self):
        """Test that passing unexpected kwargs raises TypeError after kwargs removal."""
        # Passing spec-as-kwargs that were previously supported should now
        # raise a TypeError since **kwargs support was removed.
        with pytest.raises(TypeError):
            st.vega_lite_chart(df1, x="foo", boink_boop=100)  # type: ignore[call-overload]

    def test_pyarrow_table_data(self):
        """Test that you can pass pyarrow.Table as data."""
        table = pa.Table.from_pandas(df1)
        st.vega_lite_chart(table, {"mark": "rect"})

        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        assert proto.HasField("data")
        assert proto.data.data == convert_arrow_table_to_arrow_bytes(table)

    def test_use_container_width(self):
        """Test that use_container_width=True autosets to full width."""
        st.vega_lite_chart(df1, {"mark": "rect"}, use_container_width=True)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert json.loads(proto.spec) == merge_dicts(autosize_spec, {"mark": "rect"})

        assert proto.use_container_width

    @parameterized.expand(
        [
            ("streamlit", "streamlit"),
            (None, ""),
        ]
    )
    def test_theme(self, theme_value, proto_value):
        st.vega_lite_chart(
            df1, {"mark": "rect"}, use_container_width=True, theme=theme_value
        )

        el = self.get_delta_from_queue().new_element
        assert el.vega_lite_chart.theme == proto_value

    def test_bad_theme(self):
        with pytest.raises(StreamlitValueError):
            st.vega_lite_chart(df1, theme="bad_theme")

    def test_width_inside_spec(self):
        """Test that Vega-Lite sets the width."""
        st.vega_lite_chart(df1, {"mark": "rect", "width": 200})

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert json.loads(proto.spec) == merge_dicts(
            autosize_spec, {"mark": "rect", "width": 200}
        )

    @parameterized.expand(
        [
            (None, {}),
            (pd.DataFrame({"a": [1, 2, 3, 4], "b": [1, 3, 2, 4]}), {}),
            (pd.DataFrame({"a": [1, 2, 3, 4], "b": [1, 3, 2, 4]}), None),
            (None, None),
        ]
    )
    def test_empty_vega_lite_chart_throws_error(self, data, spec):
        with pytest.raises(StreamlitAPIException):
            st.vega_lite_chart(data, spec, use_container_width=True)

    @parameterized.expand(
        [
            ("rerun", ["my_param"]),
            ("ignore", []),
            (lambda: None, ["my_param"]),
        ]
    )
    def test_vega_lite_on_select(
        self, on_select: Any, expected_selection_mode: list[str]
    ):
        st.vega_lite_chart(
            df1,
            {
                "mark": "rect",
                "width": 200,
                "encoding": {"x": {"field": "a", "type": "nominal"}},
                "params": [{"name": "my_param", "select": {"type": "point"}}],
            },
            on_select=on_select,
        )
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.selection_mode == expected_selection_mode

    def test_vega_lite_on_select_initial_returns(self):
        """Test st.vega_lite_chart returns an empty selection as initial result."""
        event = st.vega_lite_chart(
            df1,
            {
                "mark": "rect",
                "width": 200,
                "encoding": {"x": {"field": "a", "type": "nominal"}},
                "params": [{"name": "my_param", "select": {"type": "point"}}],
            },
            on_select="rerun",
            key="chart_selection",
        )

        assert event.selection.my_param == {}

        # Check that the selection state is added to the session state:
        assert st.session_state.chart_selection.selection.my_param == {}

    @parameterized.expand(
        [
            (True),
            (False),
            ("invalid"),
        ]
    )
    def test_vega_lite_on_select_invalid(self, on_select: Any):
        with pytest.raises(StreamlitValueError):
            st.vega_lite_chart(
                df1,
                {
                    "mark": "rect",
                    "width": 200,
                    "params": [{"name": "name", "select": {"type": "point"}}],
                },
                on_select=on_select,
            )

    def test_vega_lite_interval_selection_enables_on_select(self):
        st.vega_lite_chart(
            df1,
            {
                "mark": "rect",
                "width": 200,
                "encoding": {"x": {"field": "a", "type": "nominal"}},
                "params": [{"name": "my_param", "select": {"type": "interval"}}],
            },
            on_select="rerun",
        )
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.selection_mode == ["my_param"]

    def test_vega_lite_no_selection_throws_streamlit_exception(self):
        with pytest.raises(StreamlitAPIException):
            st.vega_lite_chart(
                df1,
                {
                    "mark": "rect",
                    "width": 200,
                },
                on_select="rerun",
            )

    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this is used with selections activated
        inside a cached function."""

        st.cache_data(
            lambda: st.vega_lite_chart(
                df1,
                {
                    "mark": "rect",
                    "width": 200,
                    "encoding": {"x": {"field": "a", "type": "nominal"}},
                    "params": [{"name": "name", "select": {"type": "interval"}}],
                },
                on_select="rerun",
            )
        )()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-3).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    def test_altair_chart_patches_null_title(self):
        """Test that title=None is converted to ' ' in the 'color' channel
        of an Altair Chart."""
        df = pd.DataFrame(
            {
                "x": [1, 2, 3],
                "y": [4, 5, 6],
                "category": ["A", "B", "C"],
            }
        )

        chart = (
            alt.Chart(df)
            .mark_line()
            .encode(
                x=alt.X("x", title="X Axis"),
                y=alt.Y("y", title="Y Axis"),
                color=alt.Color("category:N", title=None),
            )
        )

        st.altair_chart(chart)
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec_dict = json.loads(proto.spec)

        color = spec_dict["encoding"].get("color", {})
        assert "title" in color
        assert color["title"] == " "

    def test_altair_chart_patches_null_legend_title(self):
        """Test that legend.title=None is converted to ' ' in the 'color' channel
        of an Altair Chart."""
        df = pd.DataFrame(
            {
                "x": [1, 2, 3],
                "y": [4, 5, 6],
                "category": ["A", "B", "C"],
            }
        )

        chart = (
            alt.Chart(df)
            .mark_line()
            .encode(
                x=alt.X("x", title="X Axis"),
                y=alt.Y("y", title="Y Axis"),
                color=alt.Color("category:N", legend={"title": None}),
            )
        )

        st.altair_chart(chart)
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        spec_dict = json.loads(proto.spec)

        legend = spec_dict["encoding"]["color"].get("legend", {})
        assert "title" in legend
        assert legend["title"] == " "


ST_CHART_ARGS = [
    (st.area_chart, "area"),
    (st.bar_chart, "bar"),
    (st.line_chart, "line"),
    (st.scatter_chart, "circle"),
]


class BuiltInChartTest(DeltaGeneratorTestCase):
    """Test our built-in chart commands."""

    @parameterized.expand(ST_CHART_ARGS)
    def test_built_in_chart_alt(self, chart_command: Callable, _altair_type: str):
        """A non-empty alt is stored on the proto; omitted, None, and whitespace-only values leave the field unset."""
        df = pd.DataFrame([[1, 2], [3, 4]], columns=["a", "b"])

        chart_command(df, alt="Accessible chart name")
        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        assert proto.HasField("alt")
        assert proto.alt == "Accessible chart name"
        assert "description" not in json.loads(proto.spec)

        chart_command(df)
        assert not self.get_delta_from_queue().new_element.vega_lite_chart.HasField(
            "alt"
        )

        chart_command(df, alt=None)
        assert not self.get_delta_from_queue().new_element.vega_lite_chart.HasField(
            "alt"
        )

        chart_command(df, alt="  ")
        assert not self.get_delta_from_queue().new_element.vega_lite_chart.HasField(
            "alt"
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_empty_chart(self, chart_command: Callable, altair_type: str):
        """Test arrow chart with no arguments."""
        EXPECTED_DATAFRAME = pd.DataFrame()

        # Make some mutations that arrow_altair.prep_data() does.
        column_names = list(
            EXPECTED_DATAFRAME.columns
        )  # list() converts RangeIndex, etc, to regular list.
        str_column_names = [str(c) for c in column_names]
        EXPECTED_DATAFRAME.columns = pd.Index(str_column_names)

        chart_command()

        proto = self.get_delta_from_queue().new_element.vega_lite_chart

        chart_spec = json.loads(proto.spec)

        assert chart_spec["mark"] in [altair_type, {"type": altair_type}]

        pd.testing.assert_frame_equal(
            convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data),
            EXPECTED_DATAFRAME,
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_implicit_x_and_y(
        self, chart_command: Callable, altair_type: str
    ):
        """Test st.line_chart with implicit x and y."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])
        EXPECTED_DATAFRAME = pd.DataFrame(
            [[20, "b", 30], [20, "c", 50]],
            columns=[
                "a",
                f"color{_PROTECTION_SUFFIX}",
                f"value{_PROTECTION_SUFFIX}",
            ],
        )

        chart_command(df, x="a", y=["b", "c"])

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            # Line charts are layered as default to support better tooltips.
            # Extract the actual line mark from the layer.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["mark"] in [altair_type, {"type": altair_type}]
        assert chart_spec["encoding"]["x"]["field"] == "a"
        assert chart_spec["encoding"]["y"]["field"] == f"value{_PROTECTION_SUFFIX}"
        assert chart_spec["encoding"]["color"]["field"] == f"color{_PROTECTION_SUFFIX}"

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_explicit_x_and_implicit_y(
        self, chart_command: Callable, altair_type: str
    ):
        """Test st.line_chart with explicit x and implicit y."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])
        EXPECTED_DATAFRAME = pd.DataFrame(
            [[20, "b", 30], [20, "c", 50]],
            columns=[
                "a",
                f"color{_PROTECTION_SUFFIX}",
                f"value{_PROTECTION_SUFFIX}",
            ],
        )

        chart_command(df, x="a")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            # Line charts are layered as default to support better tooltips.
            # Extract the actual line mark from the layer.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["mark"] in [altair_type, {"type": altair_type}]
        assert chart_spec["encoding"]["x"]["field"] == "a"
        assert chart_spec["encoding"]["y"]["field"] == f"value{_PROTECTION_SUFFIX}"
        assert chart_spec["encoding"]["color"]["field"] == f"color{_PROTECTION_SUFFIX}"

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_implicit_x_and_explicit_y(
        self, chart_command: Callable, altair_type: str
    ):
        """Test st.line_chart with implicit x and explicit y."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])
        EXPECTED_DATAFRAME = pd.DataFrame(
            [[0, 30]], columns=[f"index{_PROTECTION_SUFFIX}", "b"]
        )

        chart_command(df, y="b")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            # Line charts are layered as default to support better tooltips.
            # Extract the actual line mark from the layer.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["mark"] in [altair_type, {"type": altair_type}]
        assert chart_spec["encoding"]["x"]["field"] == f"index{_PROTECTION_SUFFIX}"
        assert chart_spec["encoding"]["y"]["field"] == "b"
        assert "color" not in chart_spec["encoding"]

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_implicit_x_and_explicit_y_sequence(
        self, chart_command: Callable, altair_type: str
    ):
        """Test st.line_chart with implicit x and explicit y sequence."""
        df = pd.DataFrame([[20, 30, 50, 60]], columns=["a", "b", "c", "d"])
        EXPECTED_DATAFRAME = pd.DataFrame(
            [[0, "b", 30], [0, "c", 50]],
            columns=[
                f"index{_PROTECTION_SUFFIX}",
                f"color{_PROTECTION_SUFFIX}",
                f"value{_PROTECTION_SUFFIX}",
            ],
        )

        chart_command(df, y=["b", "c"])

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            # Line charts are layered as default to support better tooltips.
            # Extract the actual line mark from the layer.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["mark"] in [altair_type, {"type": altair_type}]
        assert chart_spec["encoding"]["x"]["field"] == f"index{_PROTECTION_SUFFIX}"
        assert chart_spec["encoding"]["y"]["field"] == f"value{_PROTECTION_SUFFIX}"
        assert chart_spec["encoding"]["color"]["field"] == f"color{_PROTECTION_SUFFIX}"

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_explicit_x_and_y(
        self, chart_command: Callable, altair_type: str
    ):
        """Test x/y-support for built-in charts."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])
        EXPECTED_DATAFRAME = pd.DataFrame([[20, 30]], columns=["a", "b"])

        chart_command(df, x="a", y="b", width=640, height=480)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        assert chart_spec["width"] == 640
        assert chart_spec["height"] == 480

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            # Line charts are layered as default to support better tooltips.
            # Extract the actual line mark from the layer.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["mark"] in [altair_type, {"type": altair_type}]
        assert chart_spec["encoding"]["x"]["field"] == "a"
        assert chart_spec["encoding"]["y"]["field"] == "b"

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_explicit_x_and_y_sequence(
        self, chart_command: Callable, altair_type: str
    ):
        """Test support for explicit wide-format tables (i.e. y is a sequence)."""
        df = pd.DataFrame([[20, 30, 50, 60]], columns=["a", "b", "c", "d"])
        EXPECTED_DATAFRAME = pd.DataFrame(
            [[20, "b", 30], [20, "c", 50]],
            columns=[
                "a",
                f"color{_PROTECTION_SUFFIX}",
                f"value{_PROTECTION_SUFFIX}",
            ],
        )

        chart_command(df, x="a", y=["b", "c"])

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            # Line charts are layered as default to support better tooltips.
            # Extract the actual line mark from the layer.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["mark"] in [altair_type, {"type": altair_type}]
        assert chart_spec["encoding"]["x"]["field"] == "a"
        assert chart_spec["encoding"]["y"]["field"] == f"value{_PROTECTION_SUFFIX}"
        assert chart_spec["encoding"]["color"]["field"] == f"color{_PROTECTION_SUFFIX}"

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_color_value(self, chart_command: Callable, altair_type: str):
        """Test color support for built-in charts."""
        df = pd.DataFrame([[20, 30]], columns=["a", "b"])
        EXPECTED_DATAFRAME = pd.DataFrame([[20, 30]], columns=["a", "b"])

        chart_command(df, x="a", y="b", color="#f00")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            # Line charts are layered as default to support better tooltips.
            # Extract the actual line mark from the layer.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["encoding"]["color"]["value"] == "#f00"

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_builtin_color_name(
        self, chart_command: Callable, altair_type: str
    ):
        """Test that built-in color names are passed through as-is (not converted).

        Built-in color names (red, blue, etc.) are resolved to theme colors
        on the frontend, so the backend should pass them through unchanged.
        """
        df = pd.DataFrame([[20, 30]], columns=["a", "b"])
        EXPECTED_DATAFRAME = pd.DataFrame([[20, 30]], columns=["a", "b"])

        # Test single built-in color name
        chart_command(df, x="a", y="b", color="red")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            chart_spec = chart_spec["layer"][0]

        # Built-in color names should be passed through as-is (not converted to hex)
        assert chart_spec["encoding"]["color"]["value"] == "red"

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_builtin_color_name_list(
        self, chart_command: Callable, altair_type: str
    ):
        """Test that a list of built-in color names are passed through as-is.

        Built-in color names in a list should be passed through unchanged,
        while regular colors should still be converted to CSS format.
        """
        df = pd.DataFrame([[20, 30, 40]], columns=["a", "b", "c"])

        # Test list of built-in color names
        chart_command(df, x="a", y=["b", "c"], color=["blue", "green"])

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            chart_spec = chart_spec["layer"][0]

        # Built-in color names should be passed through as-is
        assert chart_spec["encoding"]["color"]["scale"]["range"] == ["blue", "green"]

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_mixed_color_list(
        self, chart_command: Callable, altair_type: str
    ):
        """Test that mixed color lists (built-in names + hex) work correctly.

        Built-in color names should pass through unchanged while hex colors
        remain as-is.
        """
        df = pd.DataFrame([[20, 30, 40]], columns=["a", "b", "c"])

        # Test mixed list: built-in name + hex color
        chart_command(df, x="a", y=["b", "c"], color=["red", "#00ff00"])

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            chart_spec = chart_spec["layer"][0]

        # Built-in name passed through, hex color also passed through
        assert chart_spec["encoding"]["color"]["scale"]["range"] == ["red", "#00ff00"]

    @parameterized.expand(ST_CHART_ARGS)
    def test_column_name_takes_priority_over_builtin_color_name(
        self, chart_command: Callable, altair_type: str
    ):
        """Test that column names take priority over built-in color names.

        If a DataFrame has a column named "red" (or any other built-in color name),
        passing color="red" should use that column for color encoding, not treat
        "red" as a built-in color value.
        """
        # DataFrame with a column named "red" (a built-in color name)
        df = pd.DataFrame(
            {
                "x": [0, 1, 2],
                "y": [10, 20, 30],
                "red": ["category_a", "category_b", "category_a"],
            }
        )

        # When color="red" and there's a column named "red", it should be
        # treated as a column reference, not a built-in color value
        chart_command(df, x="x", y="y", color="red")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            chart_spec = chart_spec["layer"][0]

        # Should be a field reference (color encoding), not a ColorValue
        assert "field" in chart_spec["encoding"]["color"]
        assert chart_spec["encoding"]["color"]["field"] == "red"
        # Should NOT have a "value" key (which would indicate a color value)
        assert "value" not in chart_spec["encoding"]["color"]

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_color_column(self, chart_command: Callable, altair_type: str):
        """Test color support for built-in charts."""
        df = pd.DataFrame(
            {
                "x": [0, 1, 2],
                "y": [22, 21, 20],
                "tuple3_int_color": [[255, 0, 0], [0, 255, 0], [0, 0, 255]],
                "tuple4_int_int_color": [
                    [255, 0, 0, 51],
                    [0, 255, 0, 51],
                    [0, 0, 255, 51],
                ],
                "tuple4_int_float_color": [
                    [255, 0, 0, 0.2],
                    [0, 255, 0, 0.2],
                    [0, 0, 255, 0.2],
                ],
                "tuple3_float_color": [
                    [1.0, 0.0, 0.0],
                    [0.0, 1.0, 0.0],
                    [0.0, 0.0, 1.0],
                ],
                "tuple4_float_float_color": [
                    [1.0, 0.0, 0.0, 0.2],
                    [0.0, 1.0, 0.0, 0.2],
                    [0.0, 0.0, 1.0, 0.2],
                ],
                "hex3_color": ["#f00", "#0f0", "#00f"],
                "hex4_color": ["#f008", "#0f08", "#00f8"],
                "hex6_color": ["#ff0000", "#00ff00", "#0000ff"],
                "hex8_color": ["#ff000088", "#00ff0088", "#0000ff88"],
            }
        )

        color_columns = sorted(set(df.columns))
        color_columns.remove("x")
        color_columns.remove("y")

        expected_values = pd.DataFrame(
            {
                "tuple3": ["rgb(255, 0, 0)", "rgb(0, 255, 0)", "rgb(0, 0, 255)"],
                "tuple4": [
                    "rgba(255, 0, 0, 0.2)",
                    "rgba(0, 255, 0, 0.2)",
                    "rgba(0, 0, 255, 0.2)",
                ],
                "hex3": ["#f00", "#0f0", "#00f"],
                "hex6": ["#ff0000", "#00ff00", "#0000ff"],
                "hex4": ["#f008", "#0f08", "#00f8"],
                "hex8": ["#ff000088", "#00ff0088", "#0000ff88"],
            }
        )

        def get_expected_color_values(col_name):
            for prefix, expected_color_values in expected_values.items():
                if col_name.startswith(prefix):
                    return expected_color_values
            return None

        for color_column in color_columns:
            expected_color_values = get_expected_color_values(color_column)

            chart_command(df, x="x", y="y", color=color_column)

            proto = self.get_delta_from_queue().new_element.vega_lite_chart
            chart_spec = json.loads(proto.spec)

            if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
                # Line charts are layered as default to support better tooltips.
                # Extract the actual line mark from the layer.
                chart_spec = chart_spec["layer"][0]

            assert chart_spec["encoding"]["color"]["field"] == color_column

            # Manually-specified colors should not have a legend
            assert chart_spec["encoding"]["color"]["legend"] is None

            # Manually-specified colors are set via the color scale's range property.
            assert chart_spec["encoding"]["color"]["scale"]["range"]

            proto_df = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)

            pd.testing.assert_series_equal(
                proto_df[color_column],
                expected_color_values,
                check_names=False,
            )

    @parameterized.expand(ST_CHART_ARGS)
    def test_chart_with_explicit_x_plus_y_and_color_sequence(
        self, chart_command: Callable, altair_type: str
    ):
        """Test color support for built-in charts with wide-format table."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])

        EXPECTED_DATAFRAME = pd.DataFrame(
            [[20, "b", 30], [20, "c", 50]],
            columns=[
                "a",
                f"color{_PROTECTION_SUFFIX}",
                f"value{_PROTECTION_SUFFIX}",
            ],
        )

        chart_command(df, x="a", y=["b", "c"], color=["#f00", "#0ff"])

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            # Line charts are layered as default to support better tooltips.
            # Extract the actual line mark from the layer.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["mark"] in [altair_type, {"type": altair_type}]

        # Color should be set to the melted column name.
        assert chart_spec["encoding"]["color"]["field"] == f"color{_PROTECTION_SUFFIX}"

        # Automatically-specified colors should have no legend title.
        assert chart_spec["encoding"]["color"]["title"] == " "

        # Automatically-specified colors should have a legend
        assert chart_spec["encoding"]["color"]["legend"] is not None

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(
        [[None], [[]], [()]],
    )
    def test_chart_with_empty_color(self, color_arg: Any):
        """Test color support for built-in charts with wide-format table."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])

        EXPECTED_DATAFRAME = pd.DataFrame([[20, 30]], columns=["a", "b"])

        st.line_chart(df, x="a", y="b", color=color_arg)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if not is_altair_version_less_than("5.0.0"):
            # Line charts in Altair >=5 are layered to better support tooltips.
            chart_spec = chart_spec["layer"][0]

        # Color should be set to the melted column name.
        assert getattr(chart_spec["encoding"], "color", None) is None

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(
        [
            (st.area_chart, "a", "foooo"),
            (st.bar_chart, "not-valid", "b"),
            (st.line_chart, "foo", "bar"),
            (st.line_chart, None, "bar"),
            (st.line_chart, "foo", None),
            (st.line_chart, "a", ["b", "foo"]),
            (st.line_chart, None, "variable"),
            (st.line_chart, "variable", ["a", "b"]),
        ]
    )
    def test_chart_with_x_y_invalid_input(
        self,
        chart_command: Callable,
        x: str,
        y: str,
    ):
        """Test x/y support for built-in charts with invalid input."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])

        with pytest.raises(StreamlitAPIException):
            chart_command(df, x=x, y=y)

    def test_chart_with_x_y_on_sliced_data(
        self,
    ):
        """Test x/y-support for built-in charts on sliced data."""
        df = pd.DataFrame([[20, 30, 50], [60, 70, 80]], columns=["a", "b", "c"])
        EXPECTED_DATAFRAME = pd.DataFrame([[20, 30], [60, 70]], columns=["a", "b"])[1:]

        # Use all data after first item
        st.line_chart(df[1:], x="a", y="b")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if not is_altair_version_less_than("5.0.0"):
            # Line charts in Altair >=5 are layered to better support tooltips.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["encoding"]["x"]["field"] == "a"
        assert chart_spec["encoding"]["y"]["field"] == "b"

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand(ST_CHART_ARGS)
    @unittest.skipIf(
        version.parse(alt.__version__) < version.parse("5.0.0"),
        "This test only runs if Altair is >= 5.0.0",
    )
    def test_chart_with_ordered_categorical_data(
        self, chart_command: Callable, altair_type: str
    ):
        """Test that built-in charts support ordered categorical data."""
        df = pd.DataFrame(
            {
                "categorical": pd.Series(
                    pd.Categorical(
                        ["b", "c", "a", "a"], categories=["c", "b", "a"], ordered=True
                    )
                ),
                "numbers": pd.Series([1, 2, 3, 4]),
            }
        )

        if chart_command == st.bar_chart:
            # Enable Altair's automatic sorting for bar charts. We disable this
            # by default in `st.bar_chart`.
            chart_command(df, x="categorical", y="numbers", sort=True)
        else:
            chart_command(df, x="categorical", y="numbers")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if altair_type == "line" and not is_altair_version_less_than("5.0.0"):
            # Line charts in Altair >=5 are layered to better support tooltips.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["mark"] in [altair_type, {"type": altair_type}]
        assert chart_spec["encoding"]["x"]["type"] == "ordinal"
        assert chart_spec["encoding"]["x"]["sort"] == ["c", "b", "a"]
        assert chart_spec["encoding"]["y"]["type"] == "quantitative"

    def test_line_chart_with_named_index(self):
        """Test st.line_chart with a named index."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])
        df = df.set_index("a")

        EXPECTED_DATAFRAME = pd.DataFrame(
            [[20, "b", 30], [20, "c", 50]],
            index=[0, 1],
            columns=[
                "a",
                f"color{_PROTECTION_SUFFIX}",
                f"value{_PROTECTION_SUFFIX}",
            ],
        )

        st.line_chart(df)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        if not is_altair_version_less_than("5.0.0"):
            # Line charts in Altair >=5 are layered to better support tooltips.
            chart_spec = chart_spec["layer"][0]

        assert chart_spec["mark"] in ["line", {"type": "line"}]

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    def test_line_chart_with_non_contiguous_index(self):
        """Test st.line_chart with a non-zero-based, non-contiguous, non-sorted index."""
        df = pd.DataFrame(
            {
                "a": [11, 2, 55],
                "b": [100, 101, 102],
                "c": [200, 201, 202],
                "d": [300, 301, 302],
            }
        )
        df = df.set_index("a")

        # There used to be a bug where this line would throw an exception.
        # (Because some color-handling code was dependent on the DF index starting at 0)
        # So if there's no exception, then the test passes.
        st.line_chart(df, x="b", y="c", color="d")

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_line_chart_hover_selection_small_dataset(self):
        """Test that line chart hover selection uses correct events for small datasets."""
        df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})

        st.line_chart(df, x="a", y="b")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # Line charts should have 3 layers: base chart, detection points, highlighted points
        assert "layer" in chart_spec
        assert len(chart_spec["layer"]) == 3

        # Params are hoisted to the top level by Altair
        assert "params" in chart_spec
        # Find the hover selection param (has nearest=True)
        hover_params = [
            p for p in chart_spec["params"] if p.get("select", {}).get("nearest")
        ]
        assert len(hover_params) == 1

        selection_param = hover_params[0]
        assert selection_param["select"]["on"] == "mousemove"
        assert selection_param["select"]["clear"] == "mouseleave"
        assert selection_param["select"]["nearest"] is True

        # The highlighted layer (index 2) should have a filter transform
        highlighted_layer = chart_spec["layer"][2]
        assert "transform" in highlighted_layer
        assert any("filter" in t for t in highlighted_layer["transform"])

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_line_chart_spec_only_renames_datasets_when_data_changes(self) -> None:
        """Test that new data changes only the dataset names in a line chart spec.

        The frontend then swaps the new rows into the existing view instead
        of rebuilding it.
        """
        specs: list[str] = []
        for values in ([4, 5, 6], [7, 8, 9]):
            st.line_chart(pd.DataFrame({"a": [1, 2, 3], "b": values}), x="a", y="b")
            proto = self.get_delta_from_queue().new_element.vega_lite_chart
            spec = proto.spec
            for index, dataset in enumerate(proto.datasets):
                spec = spec.replace(dataset.name, f"dataset_{index}")
            specs.append(spec)

        assert specs[0] == specs[1]
        # The hover layers are named, so their names must not depend on the data.
        assert '"view_1"' in specs[0]

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_line_chart_hover_selection_large_dataset_throttling(self):
        """Test that line chart hover selection uses throttled events for large datasets."""
        import numpy as np

        # Create a dataset larger than the 1000 point threshold
        large_n = 1500
        df = pd.DataFrame({"a": np.arange(large_n), "b": np.arange(large_n)})

        st.line_chart(df, x="a", y="b")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # Line charts should have 3 layers
        assert "layer" in chart_spec
        assert len(chart_spec["layer"]) == 3

        # Params are hoisted to the top level by Altair
        # Find the hover selection param (has nearest=True)
        hover_params = [
            p for p in chart_spec["params"] if p.get("select", {}).get("nearest")
        ]
        assert len(hover_params) == 1

        # Should have throttled hover events (16ms = ~60fps) for large datasets
        selection_param = hover_params[0]
        assert selection_param["select"]["on"] == "mousemove{16}"
        assert selection_param["select"]["clear"] == "mouseleave"

    @parameterized.expand(
        [
            (1000, "mousemove"),  # At threshold - no throttling
            (1001, "mousemove{16}"),  # Just above threshold - throttled
        ]
    )
    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_line_chart_hover_throttling_threshold_boundary(
        self, num_points: int, expected_event: str
    ):
        """Test hover throttling at the exact threshold boundary (1000 points)."""
        import numpy as np

        df = pd.DataFrame({"a": np.arange(num_points), "b": np.arange(num_points)})
        st.line_chart(df, x="a", y="b")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        hover_params = [
            p for p in chart_spec["params"] if p.get("select", {}).get("nearest")
        ]
        assert hover_params[0]["select"]["on"] == expected_event

    @parameterized.expand(ST_CHART_ARGS)
    def test_unused_columns_are_dropped(
        self, chart_command: Callable, altair_type: str
    ):
        """Test built-in charts drop columns that are not used."""

        df = pd.DataFrame(
            [[5, 10, 20, 30, 35, 40, 50, 60]],
            columns=["z", "a", "b", "c", "x", "d", "e", "f"],
        )

        if chart_command == st.scatter_chart:
            chart_command(df, x="a", y="c", color="d", size="e")
            EXPECTED_DATAFRAME = pd.DataFrame(
                [[10, 40, 50, 30]], columns=["a", "d", "e", "c"]
            )
        else:
            chart_command(df, x="a", y="c", color="d")

            EXPECTED_DATAFRAME = pd.DataFrame([[10, 40, 30]], columns=["a", "d", "c"])

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        json.loads(proto.spec)

        self.assert_output_df_is_correct_and_input_is_untouched(
            orig_df=df, expected_df=EXPECTED_DATAFRAME, chart_proto=proto
        )

    @parameterized.expand([st.area_chart, st.bar_chart, st.line_chart])
    def test_chart_with_bad_color_arg(self, chart_command: Callable):
        """Test that we throw a pretty exception when colors arg is wrong."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])

        too_few_args = ["#f00", ["#f00"], (1, 0, 0, 0.5)]
        too_many_args = [["#f00", "#0ff"], [(1, 0, 0), (0, 0, 1)]]
        # Note: built-in color names like "blue", "red", etc. are now valid
        bad_args = ["foo", "notacolor"]

        for color_arg in too_few_args:
            with pytest.raises(StreamlitAPIException) as exc:
                chart_command(df, y=["a", "b"], color=color_arg)

            assert "The list of colors" in str(exc.value)

        for color_arg in too_many_args:
            with pytest.raises(StreamlitAPIException) as exc:
                chart_command(df, y="a", color=color_arg)

            assert "The list of colors" in str(exc.value)

        for color_arg in bad_args:
            with pytest.raises(StreamlitAPIException) as exc:
                chart_command(df, y="a", color=color_arg)

            assert "This does not look like a valid color argument" in str(exc.value)

    def assert_output_df_is_correct_and_input_is_untouched(
        self, orig_df, expected_df, chart_proto
    ):
        """Test that when we modify the outgoing DF we don't mutate the input DF."""
        output_df = convert_arrow_bytes_to_pandas_df(chart_proto.datasets[0].data.data)

        assert id(orig_df) != id(output_df)
        assert id(orig_df) != id(expected_df)
        assert id(output_df) != id(expected_df)

        pd.testing.assert_frame_equal(output_df, expected_df)

    @parameterized.expand([True, False, "normalize", "center"])
    def test_area_chart_stack_param(self, stack: bool | str):
        """Test that the stack parameter is passed to the chart."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])

        st.area_chart(df, x="a", y=["b", "c"], stack=stack)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        assert chart_spec["mark"] in ["area", {"type": "area"}]
        assert chart_spec["encoding"]["y"]["stack"] == stack

    def test_bar_chart_sort_descending(self):
        """Test that descending sort works correctly."""
        df = pd.DataFrame(
            {
                "A": ["foo", "bar", "baz"],
                "B": [10, 20, 30],
                "C": [1, 3, 2],
            }
        )

        st.bar_chart(df, x="A", y="B", sort="-C")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # Verify descending sort is applied to the categorical (x) axis
        assert chart_spec["encoding"]["x"]["sort"]["field"] == "C"
        assert chart_spec["encoding"]["x"]["sort"]["order"] == "descending"

    def test_bar_chart_sort_with_multiple_y_columns(self):
        """Test that sort works correctly when sorting by x column with multiple y columns.

        This is a regression test for a bug where sorting by the x column when multiple
        y columns are specified caused a KeyError due to duplicate columns in the melt
        operation.
        """
        df = pd.DataFrame(
            {
                "A": ["foo", "bar", "baz"],
                "B": [10, 20, 30],
                "C": [1, 3, 2],
            }
        )

        # This should not raise a KeyError
        st.bar_chart(df, x="A", y=["B", "C"], sort="-A")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # Verify descending sort is applied
        assert chart_spec["encoding"]["x"]["sort"]["field"] == "A"
        assert chart_spec["encoding"]["x"]["sort"]["order"] == "descending"

    def test_bar_chart_sort_horizontal(self):
        """Test that sort works correctly on horizontal bar charts."""
        df = pd.DataFrame(
            {
                "A": ["foo", "bar", "baz"],
                "B": [10, 20, 30],
                "C": [1, 3, 2],
            }
        )

        st.bar_chart(df, x="A", y="B", sort="C", horizontal=True)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # In horizontal bar charts, sort should be applied to the categorical (y) axis
        assert chart_spec["encoding"]["y"]["sort"]["field"] == "C"
        assert chart_spec["encoding"]["y"]["sort"]["order"] == "ascending"

    def test_bar_chart_horizontal_swaps_axis_labels(self):
        """Test that x_label and y_label are swapped when horizontal=True."""
        df = pd.DataFrame(
            {
                "A": ["foo", "bar", "baz"],
                "B": [10, 20, 30],
            }
        )

        st.bar_chart(
            df, x="A", y="B", x_label="categories", y_label="values", horizontal=True
        )

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # When horizontal=True, the x-axis shows values and the y-axis shows categories.
        # So y_label ("values") should appear on the x-axis and x_label ("categories")
        # should appear on the y-axis.
        assert chart_spec["encoding"]["x"]["title"] == "values"
        assert chart_spec["encoding"]["y"]["title"] == "categories"

    def test_bar_chart_sort_false_disables_default_sorting(self):
        """Test that sort=False disables default alphabetical sorting."""
        df = pd.DataFrame(
            {
                "A": ["zebra", "apple", "banana"],  # Intentionally not alphabetical
                "B": [10, 20, 30],
            }
        )

        st.bar_chart(df, x="A", y="B", sort=False)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # Verify sort is set to None (disables default sorting)
        assert chart_spec["encoding"]["x"]["sort"] is None

    def test_bar_chart_sort_invalid_column_raises_error(self):
        """Test that invalid column names in sort parameter raise an error."""
        df = pd.DataFrame(
            {
                "A": ["foo", "bar", "baz"],
                "B": [10, 20, 30],
            }
        )

        with pytest.raises(
            StreamlitAPIException, match="does not have a column"
        ) as exc:
            st.bar_chart(df, x="A", y="B", sort="nonexistent_column")
        assert exc.value.error_id == "chart-column-not-found"

        with pytest.raises(
            StreamlitAPIException, match="does not have a column"
        ) as exc:
            st.bar_chart(df, x="A", y="B", sort="-nonexistent_column")
        assert exc.value.error_id == "chart-column-not-found"

    def test_bar_chart_single_column_with_dot_in_name_renders(self):
        """Regression test for #7714: a single column whose name contains '.'
        should render normally.

        Vega-Lite treats '.' inside a field string as nested-object access, so
        the raw column name must not be used as the field. Streamlit should
        instead rename the column to a safe internal alias.
        """
        df = pd.DataFrame({"col.name": [1, 2, 3, 4]})

        st.bar_chart(df)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        y_field = chart_spec["encoding"]["y"]["field"]
        # Field must not contain '.', '[', ']', or '\' - otherwise Vega-Lite
        # would interpret it as nested-object / property access.
        assert not any(ch in y_field for ch in (".", "[", "]", "\\"))
        # And it must not be the raw user-supplied name (which would be broken).
        assert y_field != "col.name"
        # The data column names in the proto payload must match the aliased
        # field the spec references.
        data_frame = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)
        assert y_field in data_frame.columns

    def test_bar_chart_single_column_with_brackets_renders(self):
        """Regression test for #7714 companion report: column names containing
        square brackets (e.g. 'CO2 Storage [t]') must also render.
        """
        df = pd.DataFrame({"CO2 Storage [t]": [1, 2, 3, 4]})

        st.bar_chart(df)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        y_field = chart_spec["encoding"]["y"]["field"]
        assert not any(ch in y_field for ch in (".", "[", "]", "\\"))

    def test_bar_chart_dotted_column_tooltip_shows_original_name(self):
        """The tooltip title for a renamed column should be the original,
        user-facing column name so the user still sees their column label.
        """
        df = pd.DataFrame({"a.b": [1, 2, 3, 4]})

        st.bar_chart(df, y="a.b")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        y_tooltip = next(
            t
            for t in chart_spec["encoding"]["tooltip"]
            if t["field"] == chart_spec["encoding"]["y"]["field"]
        )
        assert y_tooltip["title"] == "a.b"
        # And the axis title (only shown because y was explicitly passed) should
        # also be the original name.
        assert chart_spec["encoding"]["y"]["title"] == "a.b"

    def test_bar_chart_multi_dotted_columns_legend_shows_originals(self):
        """When multiple y columns contain '.', the melted-color column data
        values must be rewritten back to the original names so the legend and
        the tooltip both display 'a.b' / 'c.d' rather than internal aliases.
        """
        df = pd.DataFrame({"a.b": [1, 2, 3], "c.d": [4, 5, 6]})

        st.bar_chart(df)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # The melted color column data values must be the original names, not
        # the internal aliases. That way both the legend and the melted-color
        # tooltip pick them up naturally.
        data_frame = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)
        color_field = chart_spec["encoding"]["color"]["field"]
        color_values = set(data_frame[color_field].unique())
        assert color_values == {"a.b", "c.d"}
        # And the color legend must not carry a stale labelExpr — a leftover
        # alias-to-original remap would be a signal that data and encoding
        # went out of sync.
        legend = chart_spec["encoding"]["color"]["legend"]
        assert "labelExpr" not in legend

    def test_bar_chart_multi_dotted_columns_tooltip_shows_originals(self):
        """The melted-color tooltip must display the original column names,
        not the internal aliases.
        """
        df = pd.DataFrame({"a.b": [1, 2, 3], "c.d": [4, 5, 6]})

        st.bar_chart(df)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        # The melted-color tooltip references the color field directly, so what
        # the user sees on hover is the raw data value. Assert those values
        # cannot leak internal aliases.
        data_frame = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)
        color_field = chart_spec["encoding"]["color"]["field"]
        for value in data_frame[color_field].unique():
            assert "streamlit-generated" not in str(value)

    def test_bar_chart_plain_column_names_are_not_aliased(self):
        """Anti-regression: columns without special characters must keep their
        original names (no aliasing applied).
        """
        df = pd.DataFrame({"plain": [1, 2, 3, 4]})

        st.bar_chart(df)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        assert chart_spec["encoding"]["y"]["field"] == "plain"

    def test_bar_chart_sort_by_dotted_column_uses_alias(self):
        """When sorting by a column whose name contains '.', the sort field
        must reference the aliased column so Vega-Lite finds the actual field.
        """
        df = pd.DataFrame(
            {
                "cat": ["foo", "bar", "baz"],
                "num.value": [3, 1, 2],
            }
        )

        st.bar_chart(df, x="cat", y="num.value", sort="-num.value")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)

        sort = chart_spec["encoding"]["x"]["sort"]
        assert not any(ch in sort["field"] for ch in (".", "[", "]", "\\"))
        assert sort["order"] == "descending"

    def test_bar_chart_columns_with_colliding_stringified_names_get_distinct_aliases(
        self,
    ):
        """Two columns whose stringified names collide (e.g. literal duplicate
        ``"a.b"`` labels, which is a legal pandas construct) must each receive
        their own alias so both columns survive as distinct series through
        aliasing and melting.
        """
        df = pd.DataFrame([[1, 10], [2, 20], [3, 30]])
        df.columns = pd.Index(["a.b", "a.b"])

        st.bar_chart(df)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        chart_spec = json.loads(proto.spec)
        data_frame = convert_arrow_bytes_to_pandas_df(proto.datasets[0].data.data)

        # Both columns must survive the melt: the first contributes 1, 2, 3
        # and the second contributes 10, 20, 30. Duplicate y-list remap
        # collapsing to a single alias would produce only one of these sets
        # (or duplicate one), leaving a value column that doesn't cover
        # both ranges.
        y_field = chart_spec["encoding"]["y"]["field"]
        assert sorted(data_frame[y_field].tolist()) == [1, 2, 3, 10, 20, 30]


class ChartWidthHeightTest(DeltaGeneratorTestCase):
    """Test width and height parameter functionality for modernized chart commands."""

    CHART_COMMANDS: ClassVar[list[tuple[Callable, str]]] = [
        (st.line_chart, "line_chart"),
        (st.scatter_chart, "scatter_chart"),
        (st.bar_chart, "bar_chart"),
        (st.area_chart, "area_chart"),
    ]

    @parameterized.expand(
        [
            # width, height, expected_width_spec, expected_width_value, expected_height_spec, expected_height_value
            (
                "stretch",
                "content",
                "use_stretch",
                True,
                "use_content",
                True,
            ),  # defaults
            ("content", "content", "use_content", True, "use_content", True),
            ("stretch", "stretch", "use_stretch", True, "use_stretch", True),
            (500, "content", "pixel_width", 500, "use_content", True),
            ("stretch", 400, "use_stretch", True, "pixel_height", 400),
            (600, 400, "pixel_width", 600, "pixel_height", 400),
        ]
    )
    def test_chart_width_height_combinations(
        self,
        width: str | int,
        height: str | int,
        expected_width_spec: str,
        expected_width_value: bool | int,
        expected_height_spec: str,
        expected_height_value: bool | int,
    ):
        """Test chart commands with various width and height combinations."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])

        for chart_command, chart_name in self.CHART_COMMANDS:
            with self.subTest(chart=chart_name):
                chart_command(df, x="a", y="b", width=width, height=height)

                el = self.get_delta_from_queue().new_element

                assert el.width_config.WhichOneof("width_spec") == expected_width_spec
                assert (
                    getattr(el.width_config, expected_width_spec)
                    == expected_width_value
                )

                assert (
                    el.height_config.WhichOneof("height_spec") == expected_height_spec
                )
                assert (
                    getattr(el.height_config, expected_height_spec)
                    == expected_height_value
                )

    @parameterized.expand(
        [
            # use_container_width, width, expected_width_spec, expected_width_value
            (
                True,
                None,
                "use_stretch",
                True,
            ),  # use_container_width=True -> width="stretch"
            (
                False,
                None,
                "use_content",
                True,
            ),  # use_container_width=False -> width="content"
            (
                True,
                500,
                "use_stretch",
                True,
            ),  # use_container_width=True overrides integer width
            (
                True,
                "content",
                "use_stretch",
                True,
            ),  # use_container_width=True overrides string width
            (
                False,
                "content",
                "use_content",
                True,
            ),  # use_container_width=False, width="content"
            (
                False,
                500,
                "pixel_width",
                500,
            ),  # use_container_width=False, integer width -> respect integer
            (
                False,
                300,
                "pixel_width",
                300,
            ),  # use_container_width=False, different integer -> respect integer
        ]
    )
    @patch("streamlit.elements.vega_charts.show_deprecation_warning")
    def test_chart_use_container_width_deprecation(
        self,
        use_container_width: bool,
        width: int | str | None,
        expected_width_spec: str,
        expected_width_value: bool | int,
        mock_warning: Mock,
    ):
        """Test that use_container_width shows deprecation warning and is correctly translated to
        the new width parameter."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])

        kwargs = {"use_container_width": use_container_width}
        if width is not None:
            kwargs["width"] = width

        for chart_command, chart_name in self.CHART_COMMANDS:
            with self.subTest(chart=chart_name):
                chart_command(df, x="a", y="b", **kwargs)

                mock_warning.assert_called()

                el = self.get_delta_from_queue().new_element

                assert el.width_config.WhichOneof("width_spec") == expected_width_spec
                assert (
                    getattr(el.width_config, expected_width_spec)
                    == expected_width_value
                )

        # Verify the warning was called for each chart command
        assert mock_warning.call_count == len(self.CHART_COMMANDS)

    @parameterized.expand(
        [
            # param_name, invalid_value
            ("width", "invalid_width"),
            ("height", "invalid_height"),
            ("width", 0),  # width must be positive
            ("height", 0),  # height must be positive
            ("width", -100),  # negative width
            ("height", -100),  # negative height
        ]
    )
    def test_chart_validation_errors(self, param_name: str, invalid_value: str | int):
        """Test that invalid width/height values raise validation errors."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])

        kwargs = {param_name: invalid_value}

        for chart_command, chart_name in self.CHART_COMMANDS:
            with self.subTest(chart=chart_name):
                with pytest.raises(StreamlitAPIException):
                    chart_command(df, x="a", y="b", **kwargs)

    def test_chart_default_width_height(self):
        """Test that default width is 'stretch' and default height is 'content'."""
        df = pd.DataFrame([[20, 30, 50]], columns=["a", "b", "c"])

        for chart_command, chart_name in self.CHART_COMMANDS:
            with self.subTest(chart=chart_name):
                chart_command(df, x="a", y="b")  # No width/height specified

                el = self.get_delta_from_queue().new_element

                # Should default to stretch width and content height
                assert el.width_config.WhichOneof("width_spec") == "use_stretch"
                assert el.width_config.use_stretch is True
                assert el.height_config.WhichOneof("height_spec") == "use_content"
                assert el.height_config.use_content is True


class VegaLiteChartWidthTest(DeltaGeneratorTestCase):
    """Test vega_lite_chart width parameter functionality."""

    @parameterized.expand(
        [
            # width, expected_width_spec, expected_width_value
            ("stretch", "use_stretch", True),
            ("content", "use_content", True),
            (500, "pixel_width", 500),
        ]
    )
    def test_vega_lite_chart_width_combinations(
        self,
        width: str | int,
        expected_width_spec: str,
        expected_width_value: bool | int,
    ):
        """Test vega_lite_chart with various width combinations."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "a", "type": "ordinal"},
                "y": {"field": "b", "type": "quantitative"},
            },
        }

        st.vega_lite_chart(df, spec, width=width)

        el = self.get_delta_from_queue().new_element

        # Check width configuration
        assert el.width_config.WhichOneof("width_spec") == expected_width_spec
        assert getattr(el.width_config, expected_width_spec) == expected_width_value

    @parameterized.expand(
        [
            # Test parameters: use_container_width, width, expected_width_spec, expected_width_value
            (
                True,
                None,
                "use_stretch",
                True,
            ),  # use_container_width=True -> width="stretch"
            (
                False,
                None,
                "use_content",
                True,
            ),  # use_container_width=False -> width="content"
            (
                True,
                500,
                "use_stretch",
                True,
            ),  # use_container_width=True overrides integer width
            (
                True,
                "content",
                "use_stretch",
                True,
            ),  # use_container_width=True overrides string width
            (
                False,
                "content",
                "use_content",
                True,
            ),  # use_container_width=False, width="content"
            (
                False,
                500,
                "pixel_width",
                500,
            ),  # use_container_width=False, integer width -> respect integer
        ]
    )
    @patch("streamlit.elements.vega_charts.show_deprecation_warning")
    def test_vega_lite_chart_use_container_width_deprecation(
        self,
        use_container_width: bool,
        width: int | str | None,
        expected_width_spec: str,
        expected_width_value: bool | int,
        mock_warning: Mock,
    ):
        """Test that use_container_width shows deprecation warning and is correctly translated to
        the new width parameter."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "a", "type": "ordinal"},
                "y": {"field": "b", "type": "quantitative"},
            },
        }

        kwargs = {"use_container_width": use_container_width}
        if width is not None:
            kwargs["width"] = width

        st.vega_lite_chart(df, spec, **kwargs)

        mock_warning.assert_called_once()

        el = self.get_delta_from_queue().new_element

        # Should be translated to the correct width configuration
        assert el.width_config.WhichOneof("width_spec") == expected_width_spec
        assert getattr(el.width_config, expected_width_spec) == expected_width_value

    @parameterized.expand(
        [
            ("width", "invalid_width"),
            ("width", 0),  # width must be positive
            ("width", -100),  # negative width
        ]
    )
    def test_vega_lite_chart_validation_errors(
        self, param_name: str, invalid_value: str | int
    ):
        """Test that invalid width values raise validation errors."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "a", "type": "ordinal"},
                "y": {"field": "b", "type": "quantitative"},
            },
        }

        kwargs = {param_name: invalid_value}
        with pytest.raises(StreamlitAPIException):
            st.vega_lite_chart(df, spec, **kwargs)

    def test_vega_lite_chart_width_with_selections(self):
        """Test that width works correctly with selections enabled."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "a", "type": "ordinal"},
                "y": {"field": "b", "type": "quantitative"},
            },
            "params": [{"name": "my_param", "select": {"type": "point"}}],
        }

        result = st.vega_lite_chart(
            df, spec, width=600, on_select="rerun", key="test_chart"
        )

        el = self.get_delta_from_queue().new_element

        # Check width configuration
        assert el.width_config.WhichOneof("width_spec") == "pixel_width"
        assert el.width_config.pixel_width == 600

        # Check that selection state is returned
        assert result.selection.my_param == {}

    @parameterized.expand(
        [
            # Test name, spec description, chart spec
            (
                "regular_chart",
                "Regular charts",
                {
                    "mark": "bar",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                    },
                },
            ),
            (
                "vconcat_chart",
                "Vertical concatenation charts",
                {
                    "vconcat": [
                        {
                            "mark": "bar",
                            "encoding": {
                                "x": {"field": "a", "type": "ordinal"},
                                "y": {"field": "b", "type": "quantitative"},
                            },
                        },
                        {
                            "mark": "point",
                            "encoding": {
                                "x": {"field": "a", "type": "ordinal"},
                                "y": {"field": "b", "type": "quantitative"},
                            },
                        },
                    ]
                },
            ),
        ]
    )
    def test_vega_lite_chart_default_width_stretch_charts(
        self, test_name: str, chart_description: str, spec: dict
    ):
        """Test that certain chart types default to 'stretch' width."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T

        st.vega_lite_chart(df, spec)

        el = self.get_delta_from_queue().new_element

        assert el.width_config.WhichOneof("width_spec") == "use_stretch"
        assert el.width_config.use_stretch is True

    @parameterized.expand(
        [
            # Test name, spec description, chart spec
            (
                "facet_chart_in_spec",
                "Facet charts (with 'facet' in spec)",
                {
                    "facet": {"field": "a", "type": "ordinal"},
                    "spec": {
                        "mark": "bar",
                        "encoding": {"y": {"field": "b", "type": "quantitative"}},
                    },
                },
            ),
            (
                "facet_chart_row_encoding",
                "Charts with 'row' in encoding",
                {
                    "mark": "bar",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                        "row": {"field": "a", "type": "ordinal"},
                    },
                },
            ),
            (
                "facet_chart_column_encoding",
                "Charts with 'column' in encoding",
                {
                    "mark": "bar",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                        "column": {"field": "a", "type": "ordinal"},
                    },
                },
            ),
            (
                "facet_chart_facet_encoding",
                "Charts with 'facet' in encoding",
                {
                    "mark": "bar",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                        "facet": {"field": "a", "type": "ordinal"},
                    },
                },
            ),
            (
                "hconcat_chart",
                "Horizontal concatenation charts",
                {
                    "hconcat": [
                        {
                            "mark": "bar",
                            "encoding": {
                                "x": {"field": "a", "type": "ordinal"},
                                "y": {"field": "b", "type": "quantitative"},
                            },
                        },
                        {
                            "mark": "point",
                            "encoding": {
                                "x": {"field": "a", "type": "ordinal"},
                                "y": {"field": "b", "type": "quantitative"},
                            },
                        },
                    ]
                },
            ),
            (
                "repeat_chart",
                "Repeat charts",
                {
                    "repeat": {"row": ["a", "b"]},
                    "spec": {
                        "mark": "bar",
                        "encoding": {
                            "x": {"field": {"repeat": "row"}, "type": "ordinal"},
                            "y": {"field": "b", "type": "quantitative"},
                        },
                    },
                },
            ),
            (
                "nested_vconcat_hconcat",
                "Nested vconcat+hconcat charts (issue #13410)",
                {
                    "vconcat": [
                        {
                            "hconcat": [
                                {
                                    "mark": "bar",
                                    "encoding": {
                                        "x": {"field": "a", "type": "ordinal"},
                                        "y": {"field": "b", "type": "quantitative"},
                                    },
                                },
                                {
                                    "mark": "point",
                                    "encoding": {
                                        "x": {"field": "a", "type": "ordinal"},
                                        "y": {"field": "b", "type": "quantitative"},
                                    },
                                },
                            ]
                        },
                        {
                            "mark": "line",
                            "encoding": {
                                "x": {"field": "a", "type": "ordinal"},
                                "y": {"field": "b", "type": "quantitative"},
                            },
                        },
                    ]
                },
            ),
        ]
    )
    def test_vega_lite_chart_default_width_content_charts(
        self, test_name: str, chart_description: str, spec: dict
    ):
        """Test that certain chart types default to 'content' width."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T

        st.vega_lite_chart(df, spec)

        el = self.get_delta_from_queue().new_element

        assert el.width_config.WhichOneof("width_spec") == "use_content"
        assert el.width_config.use_content is True

    def test_vega_lite_chart_default_width_parameter(self):
        """Test that default width parameter is consistently typed across overloads and implementation.

        This test verifies that when no width parameter is provided, the internal logic
        determines the appropriate default (which varies by chart type), ensuring
        consistency between overloads and implementation signatures.
        """
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "a", "type": "ordinal"},
                "y": {"field": "b", "type": "quantitative"},
            },
        }

        # Call without specifying width parameter - internal logic determines default
        st.vega_lite_chart(df, spec)

        el = self.get_delta_from_queue().new_element

        # Verify some width configuration is set (the specific default depends on chart type)
        assert el.width_config.WhichOneof("width_spec") is not None
        # For regular charts, the default is "stretch"
        assert el.width_config.WhichOneof("width_spec") == "use_stretch"
        assert el.width_config.use_stretch is True


class VegaLiteChartHeightTest(DeltaGeneratorTestCase):
    """Test vega_lite_chart height parameter functionality."""

    @parameterized.expand(
        [
            # height, expected_height_spec, expected_height_value
            ("content", "use_content", True),
            ("stretch", "use_stretch", True),
            (400, "pixel_height", 400),
        ]
    )
    def test_vega_lite_chart_height_combinations(
        self,
        height: str | int,
        expected_height_spec: str,
        expected_height_value: bool | int,
    ):
        """Test vega_lite_chart with various height combinations."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "a", "type": "ordinal"},
                "y": {"field": "b", "type": "quantitative"},
            },
        }

        st.vega_lite_chart(df, spec, height=height)

        el = self.get_delta_from_queue().new_element

        assert el.height_config.WhichOneof("height_spec") == expected_height_spec
        assert getattr(el.height_config, expected_height_spec) == expected_height_value

    @parameterized.expand(
        [
            ("height", "invalid_height"),
            ("height", 0),  # height must be positive
            ("height", -100),  # negative height
        ]
    )
    def test_height_validation_errors(self, param_name: str, invalid_value: str | int):
        """Test that invalid height values raise validation errors."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "a", "type": "ordinal"},
                "y": {"field": "b", "type": "quantitative"},
            },
        }

        with pytest.raises(StreamlitAPIException):
            st.vega_lite_chart(df, spec, height=invalid_value)

    def test_default_height_content(self):
        """Test that default height is 'content'."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "a", "type": "ordinal"},
                "y": {"field": "b", "type": "quantitative"},
            },
        }

        st.vega_lite_chart(df, spec)  # No height specified

        el = self.get_delta_from_queue().new_element

        assert el.height_config.WhichOneof("height_spec") == "use_content"
        assert el.height_config.use_content is True


class VegaUtilitiesTest(unittest.TestCase):
    """Test vega chart utility methods."""

    @parameterized.expand(
        [
            (
                "param_",
                '{"config": {"settings": ["param_1", "param_2"], "ignore": ["param_3"]}}',
                '{"config": {"settings": ["param_1", "param_2"], "ignore": ["param_3"]}}',
            ),  # Deep structure, but "ignore" should not be reset
            (
                "param_",
                '{"data": {"options": ["param_20"], "params": ["param_20", "param_5"]}}',
                '{"data": {"options": ["param_1"], "params": ["param_1", "param_2"]}}',
            ),  # Nested with duplicates across sub-structures
            (
                "view_",
                '{"views": {"list": ["view_10", "view_2"], "additional": "view_1"}}',
                '{"views": {"list": ["view_1", "view_2"], "additional": "view_3"}}',
            ),  # Deep structure, with single key being the same as others
            (
                "view_",
                '{"layers": [{"id": "view_5"}, {"id": "view_5"}, {"id": "view_7"}]}',
                '{"layers": [{"id": "view_1"}, {"id": "view_1"}, {"id": "view_2"}]}',
            ),  # Objects in an array with duplicate IDs
            (
                "plot_",
                '{"data": {"items": ["plot_3"], "descriptions": ["This plot_4 shows..."]}}',
                '{"data": {"items": ["plot_1"], "descriptions": ["This plot_4 shows..."]}}',
            ),  # Only replace actual IDs, not text content
            (
                "param_",
                '{"config": {"settings": ["param_e4f9", "param_a1b2c3"]}}',
                '{"config": {"settings": ["param_1", "param_2"]}}',
            ),  # Hash-based suffixes should be replaced as well
            (
                "view_",
                '{"views": {"list": ["view_d1f2", "view_d1f2", "view_0abc"]}}',
                '{"views": {"list": ["view_1", "view_1", "view_2"]}}',
            ),  # Hash-based suffixes with duplicates
            (
                "view_",
                '{"layer": ["view_79c4_0", "view_8532_1"], "a": "view_my_chart"}',
                '{"layer": ["view_1", "view_2"], "a": "view_my_chart"}',
            ),  # Hashes with a position suffix, but not other underscored names
            (
                "param_",
                '{"params": ["param_x_1", "param_custom", "param_e4f9_2"]}',
                '{"params": ["param_x_1", "param_custom", "param_1"]}',
            ),  # User-chosen names that aren't hex hashes stay unchanged
        ]
    )
    def test_reset_counter_pattern(self, prefix: str, vega_spec: str, expected: str):
        """Test that _reset_counter_pattern correctly replaces IDs."""
        result = _reset_counter_pattern(prefix, vega_spec)
        assert result == expected

    @parameterized.expand(
        [
            (
                '{"data": {"name": "e49f4eae50f240b9cf1895776f847b5d"}, "mark": {"type": "point"}, "encoding": {"color": {"condition": {"param": "param_1", "field": "Origin", "type": "nominal"}, "value": "lightgray"}, "tooltip": {"value": null}, "x": {"field": "Horsepower", "type": "quantitative"}, "y": {"field": "Miles_per_Gallon", "type": "quantitative"}}, "params": [{"name": "param_1", "select": {"type": "point"}}]}',
                {"param_1"},
            ),
            (
                '{"data": {"name": "438d17320890cc476723f9301ba57f91"}, "mark": {"type": "bar"}, "encoding": {"fillOpacity": {"condition": {"param": "my_param", "value": 1}, "value": 0.3}, "tooltip": {"value": null}, "x": {"field": "a", "type": "nominal"}, "y": {"field": "b", "type": "quantitative"}}, "params": [{"name": "my_param", "select": {"type": "point"}}, {"name": "not_valid_param"}]}',
                {"my_param"},  # Extracts only one since the other is not a valid param
            ),
            (
                '{"data": {"name": "438d17320890cc476723f9301ba57f91"}, "mark": {"type": "bar"}, "encoding": {"fillOpacity": {"condition": {"param": "my_param", "value": 1}, "value": 0.3}, "tooltip": {"value": null}, "x": {"field": "a", "type": "nominal"}, "y": {"field": "b", "type": "quantitative"}}, "params": [{"name": "my_param_1", "select": {"type": "point"}}, {"name": "my_param_2", "select": {"type": "interval"}}]}',
                {"my_param_1", "my_param_2"},
            ),
        ]
    )
    def test_extract_selection_parameters(
        self, vega_spec: str, expected_params: set[str]
    ):
        """Test that _extract_selection_parameters correctly extracts parameters."""
        result = _extract_selection_parameters(json.loads(vega_spec))
        assert result == expected_params

    @parameterized.expand(
        [
            (
                '{"params": [{"name": "my_param_1", "select": {"type": "point"}}, {"name": "my_param_2", "select": {"type": "interval"}}]}',
                None,
                ["my_param_1", "my_param_2"],
            ),
            (
                '{"params": [{"name": "my_param_1", "select": {"type": "point"}}, {"name": "my_param_2", "select": {"type": "interval"}}]}',
                "my_param_1",
                ["my_param_1"],
            ),
            (
                '{"params": [{"name": "my_param_1", "select": {"type": "point"}}, {"name": "my_param_2", "select": {"type": "interval"}}]}',
                ("my_param_1", "my_param_2"),
                ["my_param_1", "my_param_2"],
            ),
        ]
    )
    def test_parse_selection_mode(
        self,
        vega_spec: str,
        input_selection_modes: Any,
        expected_selection_modes: set[str] | Exception,
    ):
        """Test that _parse_selection_mode correctly extracts parameters."""
        result = _parse_selection_mode(json.loads(vega_spec), input_selection_modes)
        assert result == expected_selection_modes

    def test_parse_selection_mode_raises_exception(self):
        """Test that _parse_selection_mode correctly extracts parameters."""
        vega_spec = json.loads(
            '{"params": [{"name": "my_param_1", "select": {"type": "point"}}, {"name": "my_param_2", "select": {"type": "interval"}}]}'
        )
        with pytest.raises(StreamlitAPIException):
            # The provided parameter is not defined in spec:
            _parse_selection_mode(vega_spec, "not_exiting_param")

        with pytest.raises(StreamlitAPIException):
            # One of the parameters is not defined in spec:
            _parse_selection_mode(vega_spec, ("my_param_1", "not_exiting_param"))

        with pytest.raises(StreamlitAPIException):
            # No parameters defined in spec
            _parse_selection_mode({}, ())

    def test_extract_selection_parameters_handles_malformed_specs(self) -> None:
        """Test that _extract_selection_parameters safely handles malformed specs.

        The function should silently skip non-dict entries in params or composition
        lists without raising errors, returning only valid selection parameters found.
        """
        # Malformed params: not a list
        result = _extract_selection_parameters({"params": "not_a_list"})
        assert result == set()

        # Malformed params: contains non-dict entries mixed with valid params
        result = _extract_selection_parameters(
            {
                "params": [
                    {"name": "valid_param", "select": {"type": "point"}},
                    "string_entry",  # Should be skipped
                    123,  # Should be skipped
                    None,  # Should be skipped
                    {"name": "another_valid", "select": {"type": "interval"}},
                ]
            }
        )
        assert result == {"valid_param", "another_valid"}
        # Negative assertion: invalid entries should not appear in the result
        assert "string_entry" not in result

        # Malformed composition: layer contains non-dict entries
        result = _extract_selection_parameters(
            {
                "layer": [
                    {"params": [{"name": "layer_param", "select": {"type": "point"}}]},
                    "invalid_layer_entry",  # Should be skipped
                    None,  # Should be skipped
                ]
            }
        )
        assert result == {"layer_param"}

        # Malformed nested composition: hconcat with mixed valid/invalid entries
        result = _extract_selection_parameters(
            {
                "params": [{"name": "top_param", "select": {"type": "point"}}],
                "hconcat": [
                    {
                        "params": [
                            {"name": "nested_param", "select": {"type": "interval"}}
                        ]
                    },
                    123,  # Should be skipped
                ],
            }
        )
        assert result == {"top_param", "nested_param"}

    @parameterized.expand(
        [
            (
                '{"vconcat": [{"hconcat": [{"mark": {"type": "point"}, "encoding": {"color": {"field": "species", "type": "nominal"}, "tooltip": {"value": null}, "x": {"field": "sepalLength", "type": "quantitative"}, "y": {"field": "petalLength", "type": "quantitative"}}, "height": 200, "name": "view_33", "width": 200}, {"mark": {"type": "point"}, "encoding": {"color": {"field": "species", "type": "nominal"}, "tooltip": {"value": null}, "x": {"field": "sepalWidth", "type": "quantitative"}, "y": {"field": "petalLength", "type": "quantitative"}}, "height": 200, "name": "view_34", "width": 200}]}, {"hconcat": [{"mark": {"type": "point"}, "encoding": {"color": {"field": "species", "type": "nominal"}, "tooltip": {"value": null}, "x": {"field": "sepalLength", "type": "quantitative"}, "y": {"field": "petalWidth", "type": "quantitative"}}, "height": 200, "name": "view_35", "width": 200}, {"mark": {"type": "point"}, "encoding": {"color": {"field": "species", "type": "nominal"}, "tooltip": {"value": null}, "x": {"field": "sepalWidth", "type": "quantitative"}, "y": {"field": "petalWidth", "type": "quantitative"}}, "height": 200, "name": "view_36", "width": 200}]}], "data": {"url": "https://cdn.jsdelivr.net/npm/vega-datasets@v1.29.0/data/iris.json"}, "params": [{"name": "param_17", "select": {"type": "point"}, "views": ["view_33", "view_34", "view_35", "view_36"]}, {"name": "param_18", "select": {"type": "interval"}, "views": ["view_33", "view_34", "view_35", "view_36"]}], "$schema": "https://vega.github.io/schema/vega-lite/v5.17.0.json", "autosize": {"type": "fit", "contains": "padding"}}',
                '{"vconcat": [{"hconcat": [{"mark": {"type": "point"}, "encoding": {"color": {"field": "species", "type": "nominal"}, "tooltip": {"value": null}, "x": {"field": "sepalLength", "type": "quantitative"}, "y": {"field": "petalLength", "type": "quantitative"}}, "height": 200, "name": "view_1", "width": 200}, {"mark": {"type": "point"}, "encoding": {"color": {"field": "species", "type": "nominal"}, "tooltip": {"value": null}, "x": {"field": "sepalWidth", "type": "quantitative"}, "y": {"field": "petalLength", "type": "quantitative"}}, "height": 200, "name": "view_2", "width": 200}]}, {"hconcat": [{"mark": {"type": "point"}, "encoding": {"color": {"field": "species", "type": "nominal"}, "tooltip": {"value": null}, "x": {"field": "sepalLength", "type": "quantitative"}, "y": {"field": "petalWidth", "type": "quantitative"}}, "height": 200, "name": "view_3", "width": 200}, {"mark": {"type": "point"}, "encoding": {"color": {"field": "species", "type": "nominal"}, "tooltip": {"value": null}, "x": {"field": "sepalWidth", "type": "quantitative"}, "y": {"field": "petalWidth", "type": "quantitative"}}, "height": 200, "name": "view_4", "width": 200}]}], "data": {"url": "https://cdn.jsdelivr.net/npm/vega-datasets@v1.29.0/data/iris.json"}, "params": [{"name": "param_1", "select": {"type": "point"}, "views": ["view_1", "view_2", "view_3", "view_4"]}, {"name": "param_2", "select": {"type": "interval"}, "views": ["view_1", "view_2", "view_3", "view_4"]}], "$schema": "https://vega.github.io/schema/vega-lite/v5.17.0.json", "autosize": {"type": "fit", "contains": "padding"}}',
            ),  # Advanced concatenated Vega-Lite spec with parameters
            # Simpler cases:
            (
                "{ 'mark': 'point', 'encoding': { 'x': { 'field': 'a', 'type': 'quantitative' }, 'y': { 'field': 'b', 'type': 'quantitative' } } }",
                "{ 'mark': 'point', 'encoding': { 'x': { 'field': 'a', 'type': 'quantitative' }, 'y': { 'field': 'b', 'type': 'quantitative' } } }",
            ),  # Simple with nothing replaced
            (
                '{"mark": "bar", "encoding": {"x": {"field": "data", "type": "ordinal"}, "y": {"field": "value", "type": "quantitative"}, "color": {"field": "category", "type": "nominal"}}, "name": "view_112"}',
                '{"mark": "bar", "encoding": {"x": {"field": "data", "type": "ordinal"}, "y": {"field": "value", "type": "quantitative"}, "color": {"field": "category", "type": "nominal"}}, "name": "view_112"}',
            ),  # A simple bar chart will not have `view_` replaced, only composite charts
            (
                '{"description": "This is a view_123 visualization of param_45 data points.", "mark": "point"}',
                '{"description": "This is a view_123 visualization of param_45 data points.", "mark": "point"}',
            ),  # Ensure text containing prefix within descriptions or other properties is not changed
            (
                '{"elements": [{"type": "parameter", "name": "param_5"}]}',
                '{"elements": [{"type": "parameter", "name": "param_5"}]}',
            ),  # Do not replace params when there's no "params" key but similar naming exists
            (
                '{"layer": [{"mark": "line", "encoding": {"x": {"field": "year", "type": "temporal"}, "y": {"field": "growth", "type": "quantitative"}}, "name": "view_203"}]}',
                '{"layer": [{"mark": "line", "encoding": {"x": {"field": "year", "type": "temporal"}, "y": {"field": "growth", "type": "quantitative"}}, "name": "view_1"}]}',
            ),  # A layer spec with a single view needing reset
            (
                '{"repeat": {"layer": ["year_1", "year_2"]}, "spec": {"mark": "area", "encoding": {"y": {"field": {"repeat": "layer"}, "type": "quantitative"}}, "name": "view_15"}}',
                '{"repeat": {"layer": ["year_1", "year_2"]}, "spec": {"mark": "area", "encoding": {"y": {"field": {"repeat": "layer"}, "type": "quantitative"}}, "name": "view_1"}}',
            ),  # Nested structure using repeat and requiring name reset
            (
                '{"concat": [{"view": {"mark": "point", "name": "view_250"}}, {"view": {"mark": "point", "name": "view_251"}}]}',
                '{"concat": [{"view": {"mark": "point", "name": "view_1"}}, {"view": {"mark": "point", "name": "view_2"}}]}',
            ),  # Concatenated chart requiring name reset
            (
                '{"hconcat": [{"view": {"mark": "point", "name": "view_250"}}, {"view": {"mark": "point", "name": "view_251"}}]}',
                '{"hconcat": [{"view": {"mark": "point", "name": "view_1"}}, {"view": {"mark": "point", "name": "view_2"}}]}',
            ),  # hconcat chart requiring name reset
            (
                '{"vconcat": [{"view": {"mark": "point", "name": "view_250"}}, {"view": {"mark": "point", "name": "view_251"}}]}',
                '{"vconcat": [{"view": {"mark": "point", "name": "view_1"}}, {"view": {"mark": "point", "name": "view_2"}}]}',
            ),  # vconcat chart requiring name reset
            (
                '{"facet": {"field": "category", "type": "ordinal"}, "spec": {"mark": "tick", "encoding": {"x": {"field": "value", "type": "quantitative"}}, "name": "view_54"}}',
                '{"facet": {"field": "category", "type": "ordinal"}, "spec": {"mark": "tick", "encoding": {"x": {"field": "value", "type": "quantitative"}}, "name": "view_1"}}',
            ),  # Faceted chart requiring name reset
        ]
    )
    def test_stabilize_vega_json_spec(self, input_spec: str, expected: str):
        """Test that _stabilize_vega_json_spec correctly fixes the auto-generated names."""
        result = _stabilize_vega_json_spec(input_spec)
        assert result == expected

    def test_stabilize_preserves_geojson_property_tokens(self) -> None:
        """GeoJSON property keys/values matching param_/view_ tokens are not rewritten."""
        geo = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {"param_9": "view_9", "name": "a"},
                }
            ],
        }
        spec = {
            "mark": {"type": "geoshape"},
            "data": {"name": "geo"},
            "datasets": {"geo": geo},
            "params": [{"name": "param_17", "select": {"type": "point"}}],
            "layer": [{"mark": {"type": "geoshape"}, "name": "view_33"}],
        }

        result = json.loads(_stabilize_vega_json_spec(json.dumps(spec)))
        assert result["datasets"]["geo"] == geo
        assert result["params"][0]["name"] == "param_1"
        assert result["layer"][0]["name"] == "view_1"

    def test_stabilize_preserves_topojson_layer_object(self) -> None:
        """A TopoJSON objects.layer name does not trigger view_ rewrites in the payload."""
        topo = {
            "type": "Topology",
            "arcs": [],
            "objects": {
                "layer": {
                    "type": "GeometryCollection",
                    "geometries": [
                        {
                            "type": "Polygon",
                            "arcs": [[0]],
                            "properties": {"view_5": 1},
                        }
                    ],
                }
            },
        }
        spec = {
            "mark": {"type": "geoshape"},
            "datasets": {"geo": topo},
        }

        result = json.loads(_stabilize_vega_json_spec(json.dumps(spec)))
        assert result["datasets"]["geo"] == topo

    def test_stabilize_preserves_top_level_geo_values(self) -> None:
        """Top-level GeoJSON data.values tokens are not rewritten."""
        geo = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [0, 0]},
                    "properties": {"param_3": 1},
                }
            ],
        }
        spec = {
            "mark": {"type": "geoshape"},
            "data": {
                "values": geo,
                "format": {"type": "json", "property": "features"},
            },
            "params": [{"name": "param_10", "select": {"type": "point"}}],
        }

        result = json.loads(_stabilize_vega_json_spec(json.dumps(spec)))
        assert result["data"]["values"] == geo
        assert result["params"][0]["name"] == "param_1"


class NestedCompositionTest(unittest.TestCase):
    """Test nested composition detection and autosize behavior.

    In valid Vega-Lite specs, composition operators (hconcat, vconcat, concat, layer,
    facet, repeat) are always top-level keys of a view specification. They cannot be
    buried inside encoding, mark, or other nested properties. This allows the
    detection function to check only immediate children for nested composition
    operators.
    """

    def test_has_nested_composition_simple_vconcat(self):
        """Test that simple vconcat without nested compositions returns False."""
        from streamlit.elements.vega_charts import _has_nested_composition

        spec = {
            "vconcat": [
                {"mark": "bar", "encoding": {"x": {"field": "a"}, "y": {"field": "b"}}},
                {
                    "mark": "point",
                    "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                },
            ]
        }
        assert _has_nested_composition(spec) is False

    def test_has_nested_composition_vconcat_with_hconcat(self):
        """Test that vconcat containing hconcat returns True."""
        from streamlit.elements.vega_charts import _has_nested_composition

        spec = {
            "vconcat": [
                {
                    "hconcat": [
                        {
                            "mark": "bar",
                            "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                        },
                        {
                            "mark": "point",
                            "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                        },
                    ]
                },
                {
                    "mark": "line",
                    "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                },
            ]
        }
        assert _has_nested_composition(spec) is True

    def test_has_nested_composition_vconcat_with_layer(self):
        """Test that vconcat containing layer returns True."""
        from streamlit.elements.vega_charts import _has_nested_composition

        spec = {
            "vconcat": [
                {
                    "layer": [
                        {
                            "mark": "line",
                            "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                        },
                        {
                            "mark": "point",
                            "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                        },
                    ]
                }
            ]
        }
        assert _has_nested_composition(spec) is True

    def test_has_nested_composition_vconcat_with_facet(self):
        """Test that vconcat containing facet returns True."""
        from streamlit.elements.vega_charts import _has_nested_composition

        spec = {
            "vconcat": [
                {
                    "facet": {"column": {"field": "group", "type": "nominal"}},
                    "spec": {
                        "mark": "line",
                        "encoding": {
                            "x": {"field": "a", "type": "quantitative"},
                            "y": {"field": "b", "type": "quantitative"},
                        },
                    },
                },
                {
                    "mark": "bar",
                    "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                },
            ]
        }
        assert _has_nested_composition(spec) is True

    def test_has_nested_composition_vconcat_with_repeat(self):
        """Test that vconcat containing repeat returns True."""
        from streamlit.elements.vega_charts import _has_nested_composition

        spec = {
            "vconcat": [
                {
                    "repeat": {"column": ["a", "b"]},
                    "spec": {
                        "mark": "line",
                        "encoding": {
                            "x": {"field": "a", "type": "quantitative"},
                            "y": {
                                "field": {"repeat": "column"},
                                "type": "quantitative",
                            },
                        },
                    },
                },
                {
                    "mark": "bar",
                    "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                },
            ]
        }
        assert _has_nested_composition(spec) is True

    def test_has_nested_composition_vconcat_with_nested_vconcat(self):
        """Test that vconcat containing vconcat returns True."""
        from streamlit.elements.vega_charts import _has_nested_composition

        spec = {
            "vconcat": [
                {
                    "vconcat": [
                        {
                            "mark": "bar",
                            "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                        },
                        {
                            "mark": "point",
                            "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
                        },
                    ]
                }
            ]
        }
        assert _has_nested_composition(spec) is True

    def test_has_nested_composition_no_vconcat(self):
        """Test that spec without vconcat returns False."""
        from streamlit.elements.vega_charts import _has_nested_composition

        spec = {
            "mark": "bar",
            "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
        }
        assert _has_nested_composition(spec) is False


class VegaLiteAutosizeTest(DeltaGeneratorTestCase):
    """Test autosize configuration for various chart types."""

    # Shared test dataframe for multiple tests in this class.
    TEST_DF = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T

    def test_simple_vconcat_with_use_container_width_gets_fit_x(self):
        """Test that simple vconcat with use_container_width=True gets fit-x autosize."""
        df = self.TEST_DF
        spec = {
            "vconcat": [
                {
                    "mark": "bar",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                    },
                },
                {
                    "mark": "point",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                    },
                },
            ]
        }

        st.vega_lite_chart(df, spec, use_container_width=True)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        assert parsed_spec["autosize"]["type"] == "fit-x"
        assert parsed_spec["autosize"]["contains"] == "padding"

    def test_nested_vconcat_hconcat_with_use_container_width_true_gets_pad(self):
        """Test that nested vconcat+hconcat with use_container_width=True gets pad autosize."""
        df = self.TEST_DF
        spec = {
            "vconcat": [
                {
                    "hconcat": [
                        {
                            "mark": "bar",
                            "encoding": {
                                "x": {"field": "a", "type": "ordinal"},
                                "y": {"field": "b", "type": "quantitative"},
                            },
                        },
                        {
                            "mark": "point",
                            "encoding": {
                                "x": {"field": "a", "type": "ordinal"},
                                "y": {"field": "b", "type": "quantitative"},
                            },
                        },
                    ]
                },
                {
                    "mark": "line",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                    },
                },
            ]
        }

        st.vega_lite_chart(df, spec, use_container_width=True)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        assert parsed_spec["autosize"]["type"] == "pad"
        assert parsed_spec["autosize"]["contains"] == "padding"

    def test_nested_vconcat_hconcat_with_use_container_width_false_gets_pad(self):
        """Test that nested vconcat+hconcat with use_container_width=False gets pad autosize."""
        df = self.TEST_DF
        spec = {
            "vconcat": [
                {
                    "hconcat": [
                        {
                            "mark": "bar",
                            "encoding": {
                                "x": {"field": "a", "type": "ordinal"},
                                "y": {"field": "b", "type": "quantitative"},
                            },
                        },
                        {
                            "mark": "point",
                            "encoding": {
                                "x": {"field": "a", "type": "ordinal"},
                                "y": {"field": "b", "type": "quantitative"},
                            },
                        },
                    ]
                },
                {
                    "mark": "line",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                    },
                },
            ]
        }

        st.vega_lite_chart(df, spec, use_container_width=False)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        assert parsed_spec["autosize"]["type"] == "pad"
        assert parsed_spec["autosize"]["contains"] == "padding"

    def test_vconcat_with_faceted_children_with_use_container_width_true_gets_pad(self):
        """Test that vconcat with faceted children gets pad autosize."""
        df = pd.DataFrame(
            {"a": [1, 2, 3, 4], "b": [4, 5, 6, 7], "group": ["x", "x", "y", "y"]}
        )
        spec = {
            "vconcat": [
                {
                    "facet": {"column": {"field": "group", "type": "nominal"}},
                    "spec": {
                        "mark": "line",
                        "encoding": {
                            "x": {"field": "a", "type": "quantitative"},
                            "y": {"field": "b", "type": "quantitative"},
                        },
                    },
                },
                {
                    "facet": {"column": {"field": "group", "type": "nominal"}},
                    "spec": {
                        "mark": "point",
                        "encoding": {
                            "x": {"field": "a", "type": "quantitative"},
                            "y": {"field": "b", "type": "quantitative"},
                        },
                    },
                },
            ]
        }

        st.vega_lite_chart(df, spec, use_container_width=True)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        assert parsed_spec["autosize"]["type"] == "pad"
        assert parsed_spec["autosize"]["contains"] == "padding"

    def test_issue_13410_chart_with_width_stretch(self):
        """Test the exact scenario from issue #13410 with width='stretch'."""
        df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})

        # Create Altair chart equivalent to: base & (base | base)
        base_spec = {
            "mark": "circle",
            "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
            "width": 200,
            "height": 200,
        }

        nested_spec = {
            "vconcat": [
                base_spec,
                {"hconcat": [base_spec, base_spec]},
            ]
        }

        st.vega_lite_chart(df, nested_spec, width="stretch")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        # Should use pad autosize for natural sizing
        # Frontend skips setting width on nested compositions to avoid overflow
        assert parsed_spec["autosize"]["type"] == "pad"
        assert parsed_spec["autosize"]["contains"] == "padding"

    def test_issue_13410_chart_with_width_content(self):
        """Test the exact scenario from issue #13410 with width='content'."""
        df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})

        # Create Altair chart equivalent to: base & (base | base)
        base_spec = {
            "mark": "circle",
            "encoding": {"x": {"field": "a"}, "y": {"field": "b"}},
            "width": 200,
            "height": 200,
        }

        nested_spec = {
            "vconcat": [
                base_spec,
                {"hconcat": [base_spec, base_spec]},
            ]
        }

        st.vega_lite_chart(df, nested_spec, width="content")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        # Should use pad autosize for natural sizing
        assert parsed_spec["autosize"]["type"] == "pad"
        assert parsed_spec["autosize"]["contains"] == "padding"

    def test_altair_nested_vconcat_hconcat_with_width_stretch(self):
        """Test Altair chart with nested vconcat+hconcat using width='stretch'."""
        df = self.TEST_DF

        # Using Altair to create nested chart
        chart = alt.vconcat(
            alt.Chart(df).mark_bar().encode(x="a:O", y="b:Q"),
            alt.hconcat(
                alt.Chart(df).mark_point().encode(x="a:O", y="b:Q"),
                alt.Chart(df).mark_line().encode(x="a:O", y="b:Q"),
            ),
        )

        st.altair_chart(chart, width="stretch")

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        # Should use pad autosize for natural sizing
        # Frontend skips setting width on nested compositions to avoid overflow
        assert parsed_spec["autosize"]["type"] == "pad"
        assert parsed_spec["autosize"]["contains"] == "padding"

    def test_nested_vconcat_hconcat_defaults_to_content_width(self):
        """Test that nested vconcat+hconcat defaults to width='content', not 'stretch'."""
        df = self.TEST_DF
        chart = alt.vconcat(
            alt.Chart(df).mark_bar().encode(x="a:O", y="b:Q"),
            alt.hconcat(
                alt.Chart(df).mark_point().encode(x="a:O", y="b:Q"),
                alt.Chart(df).mark_line().encode(x="a:O", y="b:Q"),
            ),
        )

        # Call without specifying width - should default to content
        st.altair_chart(chart)

        el = self.get_delta_from_queue().new_element
        # Should default to content width, not stretch
        assert el.width_config.WhichOneof("width_spec") == "use_content"
        assert el.width_config.use_content is True

        # Should use pad autosize for natural sizing
        parsed_spec = json.loads(el.vega_lite_chart.spec)
        assert parsed_spec["autosize"]["type"] == "pad"

    def test_explicit_autosize_not_overridden(self):
        """Test that explicit autosize in spec is preserved and not overridden."""
        df = self.TEST_DF
        spec = {
            "mark": "bar",
            "encoding": {
                "x": {"field": "a", "type": "ordinal"},
                "y": {"field": "b", "type": "quantitative"},
            },
            "autosize": {"type": "none"},  # Explicit autosize should be preserved
        }

        st.vega_lite_chart(df, spec, use_container_width=True)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        # Explicit autosize should not be overridden
        assert parsed_spec["autosize"]["type"] == "none"

    def test_simple_hconcat_with_use_container_width_gets_fit(self):
        """Test that simple hconcat (non-nested) with use_container_width=True gets fit autosize."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "hconcat": [
                {
                    "mark": "bar",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                    },
                },
                {
                    "mark": "point",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                    },
                },
            ]
        }

        st.vega_lite_chart(df, spec, use_container_width=True)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        # Simple hconcat (not nested inside vconcat) should use fit
        assert parsed_spec["autosize"]["type"] == "fit"
        assert parsed_spec["autosize"]["contains"] == "padding"

    def test_layer_chart_with_use_container_width_gets_fit(self):
        """Test that layer chart (non-nested) with use_container_width=True gets fit autosize."""
        df = pd.DataFrame([["A", "B", "C", "D"], [28, 55, 43, 91]], index=["a", "b"]).T
        spec = {
            "layer": [
                {
                    "mark": "bar",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                    },
                },
                {
                    "mark": "line",
                    "encoding": {
                        "x": {"field": "a", "type": "ordinal"},
                        "y": {"field": "b", "type": "quantitative"},
                    },
                },
            ]
        }

        st.vega_lite_chart(df, spec, use_container_width=True)

        proto = self.get_delta_from_queue().new_element.vega_lite_chart
        parsed_spec = json.loads(proto.spec)
        # Layer charts (not nested inside vconcat) should use fit
        assert parsed_spec["autosize"]["type"] == "fit"
        assert parsed_spec["autosize"]["contains"] == "padding"


class VegaChartsSelectionsStableIdTest(DeltaGeneratorTestCase):
    """Tests for element ID stability when selections are enabled for Vega/Altair charts."""

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_stable_id_with_key_and_selections_altair(self):
        """Test that the element ID is stable when data changes but key and selection_mode remain the same.

        When selections are enabled and a key is provided, the element ID should remain
        stable across data changes to preserve selection state.
        """
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # First render with certain data
            df1 = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
            point = alt.selection_point(name="my_selection")
            chart1 = alt.Chart(df1).mark_bar().encode(x="a", y="b").add_params(point)
            st.altair_chart(
                chart1,
                key="selectable_chart",
                on_select="rerun",
            )
            c1 = self.get_delta_from_queue().new_element.vega_lite_chart
            id1 = c1.id

            # Second render with different data but same key and selection
            df2 = pd.DataFrame({"x": [10, 20], "y": [30, 40], "z": [50, 60]})
            chart2 = (
                alt.Chart(df2)
                .mark_point()
                .encode(x="x", y="y", size="z")
                .add_params(point)
            )
            st.altair_chart(
                chart2,
                key="selectable_chart",
                on_select="rerun",
            )
            c2 = self.get_delta_from_queue().new_element.vega_lite_chart
            id2 = c2.id

            # ID should be stable since key and selection_mode are the same
            assert id1 == id2

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_selection_id_changes_with_alt_when_unkeyed(self):
        """Unkeyed selection charts include alt in the element identity hash."""
        df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
        point = alt.selection_point(name="my_selection")
        chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)

        def chart_id(**kwargs: object) -> str:
            self.script_run_ctx.shared.widget_ids_this_run.clear()
            st.altair_chart(chart, on_select="rerun", **kwargs)
            return self.get_delta_from_queue().new_element.vega_lite_chart.id

        with_alt = chart_id(alt="First description")
        with_other_alt = chart_id(alt="A totally different description")

        assert with_alt != ""
        assert with_alt != with_other_alt
        assert chart_id(alt="First description") == with_alt

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_selection_id_stable_when_keyed_alt_changes(self):
        """Keyed selection charts ignore alt for identity (key_as_main_identity)."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
            point = alt.selection_point(name="my_selection")
            chart = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)

            st.altair_chart(
                chart,
                key="keyed_alt_chart",
                on_select="rerun",
                alt="First description",
            )
            id1 = self.get_delta_from_queue().new_element.vega_lite_chart.id

            st.altair_chart(
                chart,
                key="keyed_alt_chart",
                on_select="rerun",
                alt="A totally different description",
            )
            id2 = self.get_delta_from_queue().new_element.vega_lite_chart.id

            assert id1 == id2

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_stable_id_with_key_and_selections_vega_lite(self):
        """Test that the element ID is stable for vega_lite_chart when data changes but key remains the same."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # First render
            df1 = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
            spec = {
                "mark": "bar",
                "encoding": {
                    "x": {"field": "a", "type": "ordinal"},
                    "y": {"field": "b", "type": "quantitative"},
                },
                "params": [{"name": "my_selection", "select": "point"}],
            }
            st.vega_lite_chart(
                df1,
                spec,
                key="selectable_vega_chart",
                on_select="rerun",
            )
            c1 = self.get_delta_from_queue().new_element.vega_lite_chart
            id1 = c1.id

            # Second render with different data but same key and selection mode
            df2 = pd.DataFrame({"a": [10, 20, 30], "b": [40, 50, 60]})
            st.vega_lite_chart(
                df2,
                spec,
                key="selectable_vega_chart",
                on_select="rerun",
            )
            c2 = self.get_delta_from_queue().new_element.vega_lite_chart
            id2 = c2.id

            # ID should be stable since key and selection_mode are the same
            assert id1 == id2

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_id_changes_when_selection_mode_changes(self):
        """Test that changing selection_mode changes the ID even when a key is provided.

        The selection_mode parameter is whitelisted, meaning changes to it should
        result in a new element ID.
        """
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            df = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})

            # First render with point selection
            point = alt.selection_point(name="my_point_selection")
            chart1 = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(point)
            st.altair_chart(
                chart1,
                key="changing_selection_chart",
                on_select="rerun",
                selection_mode="my_point_selection",
            )
            c1 = self.get_delta_from_queue().new_element.vega_lite_chart
            id1 = c1.id

            # Second render with interval selection (different selection mode)
            interval = alt.selection_interval(name="my_interval_selection")
            chart2 = alt.Chart(df).mark_bar().encode(x="a", y="b").add_params(interval)
            st.altair_chart(
                chart2,
                key="changing_selection_chart",
                on_select="rerun",
                selection_mode="my_interval_selection",
            )
            c2 = self.get_delta_from_queue().new_element.vega_lite_chart
            id2 = c2.id

            # ID should change since selection_mode changed
            assert id1 != id2

    @unittest.skipIf(
        is_altair_version_less_than("5.0.0") is True,
        "This test only runs if altair is >= 5.0.0",
    )
    def test_id_changes_without_key(self):
        """Test that changing data changes the ID when no key is provided."""
        with patch(
            "streamlit.elements.lib.utils._register_element_id",
            return_value=MagicMock(),
        ):
            # First render
            df1 = pd.DataFrame({"a": [1, 2, 3], "b": [4, 5, 6]})
            point = alt.selection_point(name="my_selection")
            chart1 = alt.Chart(df1).mark_bar().encode(x="a", y="b").add_params(point)
            st.altair_chart(chart1, on_select="rerun")
            c1 = self.get_delta_from_queue().new_element.vega_lite_chart
            id1 = c1.id

            # Second render with different data
            df2 = pd.DataFrame({"x": [10, 20], "y": [30, 40]})
            chart2 = alt.Chart(df2).mark_point().encode(x="x", y="y").add_params(point)
            st.altair_chart(chart2, on_select="rerun")
            c2 = self.get_delta_from_queue().new_element.vega_lite_chart
            id2 = c2.id

            # ID should change since no key is provided and data changed
            assert id1 != id2


def test_arrow_buffers_lists_inline_and_named_datasets() -> None:
    """Inline data comes first, then every named dataset; no data is no buffer.

    An empty named dataset, and the one empty row Altair gives a layer without
    data, are skipped like empty inline data, so they do not turn a
    single-table chart into `multiple_datasets`. Rows without columns are kept.
    """
    placeholder = convert_anything_to_arrow_bytes(pd.DataFrame([{}]))
    rows_without_columns = convert_anything_to_arrow_bytes(pd.DataFrame(index=range(2)))
    proto = VegaLiteChartProto()
    proto.data.data = b"inline"
    for name, data in (
        ("first", b"one"),
        ("empty", b""),
        ("placeholder", placeholder),
        ("rows", rows_without_columns),
        ("second", b"two"),
    ):
        dataset = proto.datasets.add()
        dataset.name = name
        dataset.data.data = data

    assert arrow_buffers(proto) == [b"inline", b"one", rows_without_columns, b"two"]
    assert arrow_buffers(VegaLiteChartProto()) == []


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        pytest.param({"data": {"url": "https://example.com/a.csv"}}, True, id="top"),
        pytest.param(
            {"layer": [{"mark": "point"}, {"data": {"url": "b.json"}}]},
            True,
            id="layer",
        ),
        pytest.param(
            {
                "transform": [
                    {
                        "lookup": "id",
                        "from": {"data": {"url": "c.csv"}, "key": "id"},
                    }
                ]
            },
            True,
            id="lookup",
        ),
        pytest.param('{"data": {"url": "d.csv"}}', True, id="json-text"),
        pytest.param({"data": {"name": "frame"}}, False, id="named-data"),
        pytest.param({"data": {"values": [{"url": "e"}]}}, False, id="a-url-value"),
        pytest.param(
            {"data": {"values": [{"data": {"url": "f.csv"}}]}},
            False,
            id="a-row-shaped-like-a-source",
        ),
        pytest.param(
            {"usermeta": {"data": {"url": "g.csv"}}, "mark": "point"},
            False,
            id="usermeta",
        ),
        pytest.param('{"data": {"url"', False, id="malformed-json"),
    ],
)
def test_loads_data_from_url_at_any_depth(spec: Any, expected: bool) -> None:
    """A URL anywhere a Vega-Lite spec takes data counts; a value named url does not."""
    assert loads_data_from_url(spec) is expected


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        pytest.param(
            {"type": "Feature", "geometry": {"type": "Point", "coordinates": [0, 0]}},
            True,
            id="geojson-feature",
        ),
        pytest.param(
            {"type": "GeometryCollection", "geometries": []},
            True,
            id="geojson-geometry-collection",
        ),
        pytest.param(
            {"type": "Point", "coordinates": [1, 2]},
            True,
            id="geojson-point",
        ),
        pytest.param(
            {"type": "Feature", "properties": {"id": 1}},
            False,
            id="feature-without-geometry",
        ),
        pytest.param(
            {"type": "GeometryCollection", "features": []},
            False,
            id="geometry-collection-without-geometries",
        ),
        pytest.param(
            {"type": "Point", "x": 1},
            False,
            id="point-without-coordinates",
        ),
    ],
)
def test_is_geojson_or_topojson_payload(payload: Any, expected: bool) -> None:
    """GeoJSON Feature, GeometryCollection, and geometry types require their structural keys."""
    assert _is_geojson_or_topojson_payload(payload) is expected


def test_to_arrow_dataset_stores_geojson_unflattened_and_tabular_as_arrow() -> None:
    """``_to_arrow_dataset`` stores GeoJSON payloads raw by JSON hash and tabular data as Arrow bytes."""
    datasets: dict[str, Any] = {}
    geo_payload = copy.deepcopy(_TWO_POLYGON_FEATURE_COLLECTION)
    geo_ref = _to_arrow_dataset(geo_payload, datasets)
    expected_geo_name = calc_hash(
        json.dumps(_TWO_POLYGON_FEATURE_COLLECTION, sort_keys=True)
    )
    assert geo_ref == {"name": expected_geo_name}
    assert datasets[expected_geo_name] is geo_payload
    assert geo_payload == _TWO_POLYGON_FEATURE_COLLECTION

    table_ref = _to_arrow_dataset(df1, datasets)
    assert isinstance(datasets[table_ref["name"]], bytes)


def test_convert_altair_to_vega_lite_spec_uses_legacy_themes_before_5_5() -> None:
    """Altair < 5.5.0 falls back to ``alt.themes`` instead of ``alt.theme``."""
    chart = alt.Chart(df1).mark_bar().encode(x="a", y="b")
    mock_themes = MagicMock()
    mock_themes.active = "default"
    mock_themes.enable.return_value = nullcontext()

    with (
        patch(
            "streamlit.elements.vega_charts.type_util.is_altair_version_less_than",
            return_value=True,
        ),
        # Inject into alt.__dict__ directly to avoid triggering Altair's
        # module-level __getattr__ deprecation warning for alt.themes.
        patch.dict(alt.__dict__, {"themes": mock_themes}),
    ):
        spec = _convert_altair_to_vega_lite_spec(chart)

    mock_themes.enable.assert_called_once_with("none")
    assert "datasets" in spec
    assert len(spec["datasets"]) == 1


@pytest.mark.parametrize(
    ("invoke", "expected_error_id"),
    [
        pytest.param(
            lambda: st.bar_chart(df1, stack=False),
            "altair4-grouped-bar-not-supported",
            id="unstacked-bar-chart",
        ),
        pytest.param(
            lambda: st.altair_chart(
                alt.Chart(df1).mark_bar().encode(x="a", y="b"),
                on_select="rerun",
            ),
            "altair4-selections-not-supported",
            id="altair-chart-selection",
        ),
    ],
)
def test_altair_5_features_raise_on_altair_4(
    invoke: Callable[[], object],
    expected_error_id: str,
) -> None:
    """Altair 5-only features raise an explicit upgrade error on Altair < 5.0.0."""
    with (
        patch(
            "streamlit.elements.vega_charts.type_util.is_altair_version_less_than",
            return_value=True,
        ),
        pytest.raises(StreamlitAPIException, match=r"Altair 4\.x") as exc_info,
    ):
        invoke()

    assert exc_info.value.error_id == expected_error_id
