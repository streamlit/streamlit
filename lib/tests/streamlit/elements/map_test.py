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

"""Unit tests for st.map()."""

from __future__ import annotations

import itertools
import json
import os
import re
import warnings
from unittest import mock

import numpy as np
import pandas as pd
import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.map import _DEFAULT_MAP, _DEFAULT_ZOOM_LEVEL, to_deckgl_json
from streamlit.errors import StreamlitAPIException
from tests.delta_generator_test_case import DeltaGeneratorTestCase

mock_df = pd.DataFrame({"lat": [1, 2, 3, 4], "lon": [10, 20, 30, 40]})


class StMapTest(DeltaGeneratorTestCase):
    """Test ability to marshall deck_gl_json_chart protos via st.map."""

    def test_no_args(self):
        """Test that it can be called with no args."""
        st.map()

        c = self.get_delta_from_queue().new_element.deck_gl_json_chart
        assert json.loads(c.json) == _DEFAULT_MAP

    def test_basic(self):
        """Test that it can be called with lat/lon."""
        st.map(mock_df)

        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)

        assert c.get("initialViewState") is not None
        assert c.get("layers") is not None
        assert c.get("mapStyle") is None
        assert len(c.get("layers")) == 1
        assert c.get("initialViewState").get("latitude") == 2.5
        assert c.get("initialViewState").get("longitude") == 25
        assert c.get("initialViewState").get("zoom") == 3
        assert c.get("initialViewState").get("pitch") == 0
        assert c.get("layers")[0].get("@@type") == "ScatterplotLayer"

    def test_default_color_is_primary_placeholder(self):
        """Default markers use the primary theme placeholder, not a baked RGBA."""
        st.map(mock_df)
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert c["layers"][0]["getFillColor"] == "primary"

    def test_explicit_primary_color_passes_placeholder(self):
        """color="primary" is sent as the theme placeholder when it is not a column name."""
        st.map(mock_df, color="primary")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert c["layers"][0]["getFillColor"] == "primary"

    def test_mixed_case_primary_color_is_lowercased(self):
        """Backend lowercases color='Primary' so the frontend sentinel matches."""
        st.map(mock_df, color="Primary")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert c["layers"][0]["getFillColor"] == "primary"

    def test_primary_column_name_wins_over_theme_placeholder(self):
        """A dataframe column named primary is used as the color accessor."""
        df = pd.DataFrame(
            {
                "lat": [1.0, 2.0],
                "lon": [10.0, 20.0],
                "primary": ["#ff0000", "#00ff00"],
            }
        )
        st.map(df, color="primary")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert c["layers"][0]["getFillColor"] == "@@=primary"
        assert c["layers"][0]["data"][0]["primary"] == [255, 0, 0, 255]
        assert c["layers"][0]["data"][1]["primary"] == [0, 255, 0, 255]

    def test_explicit_tuple_color_is_not_placeholder(self):
        """Explicit RGBA colors remain concrete int tuples in the Deck JSON."""
        st.map(mock_df, color=(200, 30, 0, 160))
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert c["layers"][0]["getFillColor"] == [200, 30, 0, 160]

    def test_alternative_names_columns(self):
        """Test that it can be called with alternative names of lat/lon columns."""
        name_combination = itertools.product(
            {"lat", "latitude", "LAT", "LATITUDE"},
            {"lon", "longitude", "LON", "LONGITUDE"},
        )

        for lat_column_name, lon_column_name in name_combination:
            df = mock_df.rename(
                columns={"lat": lat_column_name, "lon": lon_column_name}
            )
            st.map(df)

            c = json.loads(
                self.get_delta_from_queue().new_element.deck_gl_json_chart.json
            )
            assert len(c.get("layers")[0].get("data")) == 4

    def test_map_uses_convert_anything_to_df(self):
        """Test that st.map uses convert_anything_to_df to convert input data."""
        with mock.patch(
            "streamlit.dataframe_util.convert_anything_to_pandas_df"
        ) as convert_anything_to_df:
            convert_anything_to_df.return_value = mock_df

            st.map(mock_df)
            convert_anything_to_df.assert_called_once()

    def test_main_kwargs(self):
        """Test that latitude, longitude, color and size propagate correctly."""
        df = pd.DataFrame(
            {
                "lat": [38.8762997, 38.8742997, 38.9025842],
                "lon": [-77.0037, -77.0057, -77.0556545],
                "color": [[255, 0, 0, 128], [0, 255, 0, 128], [0, 0, 255, 128]],
                "size": [100, 50, 30],
                "xlat": [-38.8762997, -38.8742997, -38.9025842],
                "xlon": [77.0037, 77.0057, 77.0556545],
            }
        )

        st.map(df, latitude="xlat", longitude="xlon", color="color", size="size")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)

        assert c.get("layers")[0].get("getPosition") == "@@=[xlon, xlat]"
        assert c.get("layers")[0].get("getFillColor") == "@@=color"
        assert c.get("layers")[0].get("getRadius") == "@@=size"

        # Also test that the radius property is set up correctly.
        assert c.get("layers")[0].get("radiusMinPixels") == 3

    @parameterized.expand(
        [
            ("string_index", ["a", "b", "c"]),
            ("indexed_from_1", [1, 2, 3]),
        ]
    )
    def test_alternative_dataframe_index(self, _, index):
        """Test that the map method does not error with non-standard dataframe indexes"""
        df = pd.DataFrame(
            {
                "lat": [38.8762997, 38.8742997, 38.9025842],
                "lon": [-77.0037, -77.0057, -77.0556545],
                "color": [[255, 0, 0, 128], [0, 255, 0, 128], [0, 0, 255, 128]],
                "size": [100, 50, 30],
            },
            index=index,
        )

        st.map(df, size="size", color="color")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)

        assert c.get("layers")[0].get("getFillColor") == "@@=color"
        assert c.get("layers")[0].get("getRadius") == "@@=size"

    def test_named_dataframe_index(self):
        """Test that the map method does not error with a dataframe with a named index"""
        df = pd.DataFrame(
            {
                "lat": [38.8762997, 38.8742997, 38.9025842],
                "lon": [-77.0037, -77.0057, -77.0556545],
                "color": [[255, 0, 0, 128], [0, 255, 0, 128], [0, 0, 255, 128]],
                "size": [100, 50, 30],
            }
        )
        df.index.name = "my index"

        st.map(df, color="color", size="size")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)

        assert c.get("layers")[0].get("getFillColor") == "@@=color"
        assert c.get("layers")[0].get("getRadius") == "@@=size"

        # Also test that the radius property is set up correctly.
        assert c.get("layers")[0].get("radiusMinPixels") == 3

    def test_common_color_formats(self):
        """Test that users can pass colors in different formats."""
        df = pd.DataFrame(
            {
                "lat": [38.8762997, 38.8742997, 38.9025842],
                "lon": [-77.0037, -77.0057, -77.0556545],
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
                "named_color": ["red", "green", "blue"],
            }
        )

        color_columns = sorted(set(df.columns))
        color_columns.remove("lat")
        color_columns.remove("lon")

        expected_values = {
            "tuple3": [[255, 0, 0], [0, 255, 0], [0, 0, 255]],
            "tuple4": [[255, 0, 0, 51], [0, 255, 0, 51], [0, 0, 255, 51]],
            "hex3": [[255, 0, 0, 255], [0, 255, 0, 255], [0, 0, 255, 255]],
            "hex6": [[255, 0, 0, 255], [0, 255, 0, 255], [0, 0, 255, 255]],
            # 88 in hex = 136
            "hex4": [[255, 0, 0, 136], [0, 255, 0, 136], [0, 0, 255, 136]],
            "hex8": [[255, 0, 0, 136], [0, 255, 0, 136], [0, 0, 255, 136]],
            "named": None,
        }

        def get_expected_color_values(col_name):
            for prefix, expected_color_values in expected_values.items():
                if col_name.startswith(prefix):
                    return expected_color_values
            return None

        for color_column in color_columns:
            expected_color_values = get_expected_color_values(color_column)

            if expected_color_values is None:
                with pytest.raises(StreamlitAPIException):
                    st.map(df, color=color_column)

            else:
                st.map(df, color=color_column)
                c = json.loads(
                    self.get_delta_from_queue().new_element.deck_gl_json_chart.json
                )

                rows = c.get("layers")[0].get("data")

                for i, row in enumerate(rows):
                    assert row[color_column] == expected_color_values[i]

    def test_unused_columns_get_dropped(self):
        """Test that unused columns don't get transmitted."""
        df = pd.DataFrame(
            {
                "lat": [38.8762997, 38.8742997, 38.9025842],
                "lon": [-77.0037, -77.0057, -77.0556545],
                "int_color": [[255, 0, 0, 128], [0, 255, 0, 128], [0, 0, 255, 128]],
                "size": [100, 50, 30],
                "xlat": [-38.8762997, -38.8742997, -38.9025842],
                "xlon": [77.0037, 77.0057, 77.0556545],
            }
        )

        st.map(df)
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert len(c.get("layers")[0].get("data")[0]) == 2

        st.map(df, latitude="xlat", longitude="xlon")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert len(c.get("layers")[0].get("data")[0]) == 2

        st.map(df, latitude="xlat", longitude="xlon", color="int_color")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert len(c.get("layers")[0].get("data")[0]) == 3

        st.map(df, latitude="xlat", longitude="xlon", size="size")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert len(c.get("layers")[0].get("data")[0]) == 3

        st.map(df, latitude="xlat", longitude="xlon", color="int_color", size="size")
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert len(c.get("layers")[0].get("data")[0]) == 4

    def test_original_df_is_untouched(self):
        """Test that when we modify the outgoing DF we don't mutate the input DF."""
        df = pd.DataFrame(
            {
                "lat": [38.8762997, 38.8742997, 38.9025842],
                "lon": [-77.0037, -77.0057, -77.0556545],
                "foo": [0, 1, 2],
            }
        )

        st.map(df)
        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert len(c.get("layers")[0].get("data")[0]) == 2
        assert len(df.columns) == 3

    def test_no_setting_with_copy_warning_for_color_column(self):
        """Test that no SettingWithCopyWarning is emitted when using a color column.

        This is a regression test for the fix that ensures the internal DataFrame
        subset is copied before mutating the color column.
        """
        df = pd.DataFrame(
            {
                "lat": [38.8762997, 38.8742997, 38.9025842],
                "lon": [-77.0037, -77.0057, -77.0556545],
                "color": ["#ff0000", "#00ff00", "#0000ff"],
            }
        )

        with warnings.catch_warnings(record=True) as w:
            warnings.simplefilter("always")
            st.map(df, color="color")
            # Filter for SettingWithCopyWarning specifically
            setting_warnings = [
                warning
                for warning in w
                if "SettingWithCopyWarning" in str(warning.category.__name__)
            ]
            assert len(setting_warnings) == 0, (
                f"Expected no SettingWithCopyWarning but got: {setting_warnings}"
            )

    def test_default_map_copy(self):
        """Test that _DEFAULT_MAP is not modified as other work occurs."""
        assert _DEFAULT_MAP["initialViewState"]["latitude"] == 0

        st.map(mock_df)
        assert _DEFAULT_MAP["initialViewState"]["latitude"] == 0

    def test_default_zoom_level(self):
        """Test that _DEFAULT_ZOOM_LEVEL is set if zoom is not provided and distance is too small."""
        df = pd.DataFrame({"lat": [1], "lon": [1]})
        st.map(df)

        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert c.get("initialViewState").get("zoom") == _DEFAULT_ZOOM_LEVEL

    def test_map_leak(self):
        """Test that maps don't stay in memory when you create a new blank one.

        This is testing for an actual (fixed) bug.
        """
        st.map(mock_df)
        st.map()

        c = self.get_delta_from_queue().new_element.deck_gl_json_chart
        assert json.loads(c.json) == _DEFAULT_MAP

    @parameterized.expand(
        [
            [
                "lat",
                (
                    "Map data must contain a latitude column named: 'LAT', 'LATITUDE', 'lat', 'latitude'. "
                    "Existing columns: 'lon'"
                ),
            ],
            [
                "lon",
                (
                    "Map data must contain a longitude column named: 'LON', 'LONGITUDE', 'lon', 'longitude'. "
                    "Existing columns: 'lat'"
                ),
            ],
        ]
    )
    def test_missing_column(self, column_name, exception_message):
        """Test st.map with wrong lat column label."""
        df = mock_df.drop(columns=[column_name])
        with pytest.raises(StreamlitAPIException, match=re.escape(exception_message)):
            st.map(df)

    @parameterized.expand(
        [
            [
                {"lat": [1], "latitude": [2], "lon": [3]},
                "Map data contains more than one latitude column: 'lat', 'latitude'.",
            ],
            [
                {"lat": [1], "LON": [2], "longitude": [3]},
                "Map data contains more than one longitude column: 'LON', 'longitude'.",
            ],
        ]
    )
    def test_ambiguous_default_columns(self, data, exception_message):
        """Test that st.map raises instead of guessing between default column names."""
        with pytest.raises(StreamlitAPIException, match=re.escape(exception_message)):
            st.map(pd.DataFrame(data))

    def test_explicit_columns_resolve_ambiguity(self):
        """Test that explicit latitude/longitude pick among several default names."""
        df = pd.DataFrame(
            {
                "latitude": [34.0522, 37.7749],
                "longitude": [-118.2437, -122.4194],
                "lat": [0.0, 0.0],
                "lon": [0.0, 0.0],
            }
        )
        st.map(df, latitude="latitude", longitude="longitude")

        c = json.loads(self.get_delta_from_queue().new_element.deck_gl_json_chart.json)
        assert c.get("layers")[0].get("getPosition") == "@@=[longitude, latitude]"

    def test_nan_exception(self):
        """Test st.map with NaN in data."""
        df = pd.DataFrame({"lat": [1, 2, np.nan], "lon": [11, 12, 13]})
        with pytest.raises(
            StreamlitAPIException, match="not allowed to contain null values"
        ):
            st.map(df)

    def test_mapbox_token_is_set_in_proto(self) -> None:
        """Test that mapbox token is set in proto from MAPBOX_API_KEY."""
        with mock.patch.dict(os.environ, {"MAPBOX_API_KEY": "test_mapbox_token"}):
            st.map(mock_df)
            c = self.get_delta_from_queue().new_element.deck_gl_json_chart
            assert c.mapbox_token == "test_mapbox_token"

    def test_mapbox_token_not_set_without_env_var(self) -> None:
        """Test that mapbox token is empty when MAPBOX_API_KEY is unset."""
        with mock.patch.dict(os.environ):
            os.environ.pop("MAPBOX_API_KEY", None)
            st.map(mock_df)
            c = self.get_delta_from_queue().new_element.deck_gl_json_chart
            assert c.mapbox_token == ""


class StMapWidthHeightTest(DeltaGeneratorTestCase):
    """Test st.map width and height parameter functionality."""

    @parameterized.expand(
        [
            # width, expected_width_spec, expected_width_value
            ("stretch", "use_stretch", True),
            (500, "pixel_width", 500),
        ]
    )
    def test_width_parameter(
        self,
        width: str | int,
        expected_width_spec: str,
        expected_width_value: bool | int,
    ):
        """Test st.map with various width combinations."""
        st.map(mock_df, width=width)

        delta = self.get_delta_from_queue()
        el = delta.new_element

        assert el.width_config.WhichOneof("width_spec") == expected_width_spec
        assert getattr(el.width_config, expected_width_spec) == expected_width_value

    @parameterized.expand(
        [
            # height, expected_height_spec, expected_height_value
            ("stretch", "use_stretch", True),
            (400, "pixel_height", 400),
        ]
    )
    def test_height_parameter(
        self,
        height: str | int,
        expected_height_spec: str,
        expected_height_value: bool | int,
    ):
        """Test st.map with various height combinations."""
        st.map(mock_df, height=height)

        delta = self.get_delta_from_queue()
        el = delta.new_element

        assert el.height_config.WhichOneof("height_spec") == expected_height_spec
        assert getattr(el.height_config, expected_height_spec) == expected_height_value

    def test_default_width_stretch(self):
        """Test that default width is 'stretch'."""
        st.map(mock_df)

        delta = self.get_delta_from_queue()
        el = delta.new_element

        assert el.width_config.WhichOneof("width_spec") == "use_stretch"
        assert el.width_config.use_stretch

    def test_default_height_500(self):
        """Test that default height is 500."""
        st.map(mock_df)

        delta = self.get_delta_from_queue()
        el = delta.new_element

        assert el.height_config.WhichOneof("height_spec") == "pixel_height"
        assert el.height_config.pixel_height == 500

    @parameterized.expand(
        [
            # use_container_width, width, expected_width_spec, expected_width_value
            (True, None, "use_stretch", True),  # use_container_width=True -> stretch
            (
                False,
                None,
                "use_stretch",
                True,
            ),  # use_container_width=False, no width provided -> uses default "stretch"
            (
                True,
                500,
                "use_stretch",
                True,
            ),  # use_container_width=True overrides width -> stretch
            (
                True,
                "stretch",
                "use_stretch",
                True,
            ),  # use_container_width=True overrides width -> stretch
            (
                False,
                "stretch",
                "use_stretch",
                True,
            ),  # use_container_width=False, width="stretch" -> stretch
            (
                False,
                400,
                "pixel_width",
                400,
            ),  # use_container_width=False, integer width -> preserve integer
        ]
    )
    @mock.patch("streamlit.elements.map.show_deprecation_warning")
    def test_use_container_width_deprecation(
        self,
        use_container_width: bool,
        width: str | int | None,
        expected_width_spec: str,
        expected_width_value: bool | int,
        mock_show_warning,
    ):
        """Test deprecation warning and translation logic."""
        kwargs = {"use_container_width": use_container_width}
        if width is not None:
            kwargs["width"] = width

        st.map(mock_df, **kwargs)

        # Check that deprecation warning was called
        mock_show_warning.assert_called_once()

        delta = self.get_delta_from_queue()
        el = delta.new_element

        # Check width_config reflects the expected width (NOT deprecated proto fields) - NO conditionals!
        assert el.width_config.WhichOneof("width_spec") == expected_width_spec
        assert getattr(el.width_config, expected_width_spec) == expected_width_value

    @parameterized.expand(
        [
            ("width", "invalid_width"),
            ("width", "content"),  # content not supported for maps
            ("width", 0),  # width must be positive
            ("width", -100),  # negative width
            ("height", "invalid_height"),
            ("height", "content"),  # content not supported for maps
            ("height", 0),  # height must be positive
            ("height", -100),  # negative height
        ]
    )
    def test_validation_errors(self, param_name: str, invalid_value: str | int):
        """Test that invalid width/height values raise validation errors."""
        kwargs = {param_name: invalid_value}
        with pytest.raises(StreamlitAPIException):
            st.map(mock_df, **kwargs)

    def test_map_alt_sets_proto_field_and_drops_blank_values(self):
        """A non-empty alt is stored on the proto; omitted/None/blank leave it unset."""
        st.map(mock_df, alt="Sample points near San Francisco")
        el = self.get_delta_from_queue().new_element.deck_gl_json_chart
        assert el.HasField("alt")
        assert el.alt == "Sample points near San Francisco"

        st.map(mock_df)
        assert not self.get_delta_from_queue().new_element.deck_gl_json_chart.HasField(
            "alt"
        )

        st.map(mock_df, alt=None)
        assert not self.get_delta_from_queue().new_element.deck_gl_json_chart.HasField(
            "alt"
        )

        st.map(mock_df, alt="  ")
        assert not self.get_delta_from_queue().new_element.deck_gl_json_chart.HasField(
            "alt"
        )

    def test_map_alt_strips_whitespace(self):
        """Leading and trailing whitespace is stripped from alt."""
        st.map(mock_df, alt="  Sample points near San Francisco  ")
        el = self.get_delta_from_queue().new_element.deck_gl_json_chart
        assert el.HasField("alt")
        assert el.alt == "Sample points near San Francisco"

    def test_map_alt_preserves_adversarial_plain_text(self):
        """Quotes and angle brackets stay literal on the proto (no HTML path)."""
        adversarial = 'Map of "A < B" & hubs <script>alert(1)</script>'
        st.map(mock_df, alt=adversarial)
        el = self.get_delta_from_queue().new_element.deck_gl_json_chart
        assert el.HasField("alt")
        assert el.alt == adversarial


@pytest.mark.parametrize(
    "empty_df",
    [
        pytest.param(pd.DataFrame(), id="no-columns"),
        pytest.param(pd.DataFrame(columns=["lat", "lon"]), id="with-lat-lon-columns"),
    ],
)
def test_to_deckgl_json_empty_dataframe_returns_default_map(
    empty_df: pd.DataFrame,
) -> None:
    """An empty DataFrame short-circuits to ``_DEFAULT_MAP`` without error."""
    result = json.loads(to_deckgl_json(empty_df, None, None, None, None, None))
    assert result == _DEFAULT_MAP
