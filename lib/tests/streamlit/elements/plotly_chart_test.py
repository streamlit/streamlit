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

import copy
import json
from unittest.mock import MagicMock, patch

import plotly.express as px
import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.elements.plotly_chart import (
    PlotlyChartSelectionSerde,
    PlotlyMixin,
    PlotlySelectionState,
    PlotlyState,
    _expand_typed_arrays,
    _plotly_data,
    _resolve_content_height,
    _resolve_content_width,
)
from streamlit.errors import StreamlitAPIException, StreamlitValueError
from streamlit.runtime.caching import cached_message_replay
from tests.delta_generator_test_case import DeltaGeneratorTestCase


class PyDeckTest(DeltaGeneratorTestCase):
    def test_basic(self):
        """Test that plotly object works."""
        df = px.data.gapminder().query("country=='Canada'")
        fig = px.line(df, x="year", y="lifeExp", title="Life expectancy in Canada")
        st.plotly_chart(fig)

        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.spec != ""
        assert el.plotly_chart.config != ""

    @parameterized.expand(
        [
            ("streamlit", "streamlit"),
            (None, ""),
        ]
    )
    def test_theme(self, theme_value, proto_value):
        df = px.data.gapminder().query("country=='Canada'")
        fig = px.line(df, x="year", y="lifeExp", title="Life expectancy in Canada")
        st.plotly_chart(fig, theme=theme_value)

        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.theme == proto_value

    def test_bad_theme(self):
        df = px.data.gapminder().query("country=='Canada'")
        fig = px.line(df, x="year", y="lifeExp", title="Life expectancy in Canada")
        with pytest.raises(StreamlitValueError) as exc:
            st.plotly_chart(fig, theme="bad_theme")

        assert (
            str(exc.value)
            == "Invalid `theme` value. Supported values: 'streamlit', None."
        )

    def test_st_plotly_chart_simple(self):
        """Test st.plotly_chart."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])

        data = [trace0]

        st.plotly_chart(data)

        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.spec != ""
        assert el.plotly_chart.config != ""

    def test_plotly_chart_alt(self):
        """A non-empty alt is stored on the proto; omitted/None/blank leave it unset."""
        import plotly.graph_objs as go

        data = [go.Scatter(x=[1, 2], y=[1, 2])]

        st.plotly_chart(data, alt="Scatter of x versus y")
        el = self.get_delta_from_queue().new_element.plotly_chart
        assert el.HasField("alt")
        assert el.alt == "Scatter of x versus y"

        # Plotly always registers an element ID, so clear between same-spec calls.
        self.script_run_ctx.shared.widget_ids_this_run.clear()
        st.plotly_chart(data)
        assert not self.get_delta_from_queue().new_element.plotly_chart.HasField("alt")

        self.script_run_ctx.shared.widget_ids_this_run.clear()
        st.plotly_chart(data, alt=None)
        assert not self.get_delta_from_queue().new_element.plotly_chart.HasField("alt")

        self.script_run_ctx.shared.widget_ids_this_run.clear()
        st.plotly_chart(data, alt="  ")
        assert not self.get_delta_from_queue().new_element.plotly_chart.HasField("alt")

    def test_plotly_chart_alt_strips_whitespace(self):
        """Leading and trailing whitespace is stripped from alt."""
        import plotly.graph_objs as go

        st.plotly_chart(
            [go.Scatter(x=[1, 2], y=[1, 2])], alt="  Scatter of x versus y  "
        )
        el = self.get_delta_from_queue().new_element.plotly_chart
        assert el.HasField("alt")
        assert el.alt == "Scatter of x versus y"

    def test_plotly_chart_alt_preserves_adversarial_plain_text(self):
        """Quotes and angle brackets stay literal on the proto (no HTML path)."""
        import plotly.graph_objs as go

        adversarial = 'Chart of "A < B" & sales <script>alert(1)</script>'
        st.plotly_chart([go.Scatter(x=[1, 2], y=[1, 2])], alt=adversarial)
        el = self.get_delta_from_queue().new_element.plotly_chart
        assert el.HasField("alt")
        assert el.alt == adversarial

    def test_plotly_chart_alt_is_included_in_element_id(self):
        """Changing only alt must change the element ID (unkeyed)."""
        import plotly.graph_objs as go

        data = [go.Scatter(x=[1, 2], y=[1, 2])]

        def chart_id(**kwargs: object) -> str:
            self.script_run_ctx.shared.widget_ids_this_run.clear()
            st.plotly_chart(data, **kwargs)
            return self.get_delta_from_queue().new_element.plotly_chart.id

        with_alt = chart_id(alt="First description")
        with_other_alt = chart_id(alt="A totally different description")

        assert with_alt != ""
        assert with_alt != with_other_alt
        assert chart_id(alt="First description") == with_alt

    def test_keyed_plotly_chart_id_changes_when_alt_changes(self):
        """Even with an author key, changing only alt remounts the chart."""
        import plotly.graph_objs as go

        data = [go.Scatter(x=[1, 2], y=[1, 2])]

        st.plotly_chart(data, key="stable_alt", alt="First name")
        id_a = self.get_delta_from_queue().new_element.plotly_chart.id

        self.script_run_ctx.shared.reset()
        self.clear_queue()

        st.plotly_chart(data, key="stable_alt", alt="Second name")
        id_b = self.get_delta_from_queue().new_element.plotly_chart.id
        assert id_a != id_b

    def test_works_with_element_replay(self):
        """Test that element replay works for plotly if used as non-widget element."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        @st.cache_data(show_spinner=False)
        def cache_element():
            st.plotly_chart(data)

        with patch(
            "streamlit.runtime.caching.cache_utils.replay_cached_messages",
            wraps=cached_message_replay.replay_cached_messages,
        ) as replay_cached_messages_mock:
            cache_element()
            el = self.get_delta_from_queue().new_element.plotly_chart
            assert el.spec != ""
            # The first time the cached function is called, the replay function is not called
            replay_cached_messages_mock.assert_not_called()

            cache_element()
            el = self.get_delta_from_queue().new_element.plotly_chart
            assert el.spec != ""
            # The second time the cached function is called, the replay function is called
            replay_cached_messages_mock.assert_called_once()

            cache_element()
            el = self.get_delta_from_queue().new_element.plotly_chart
            assert el.spec != ""
            # The third time the cached function is called, the replay function is called
            replay_cached_messages_mock.assert_called()

    @parameterized.expand(
        [
            ("rerun", [0, 1, 2]),
            ("ignore", []),
            (lambda: None, [0, 1, 2]),
        ]
    )
    def test_st_plotly_chart_valid_on_select(self, on_select, proto_value):
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])

        data = [trace0]

        st.plotly_chart(data, on_select=on_select)

        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.selection_mode == proto_value
        assert el.plotly_chart.form_id == ""

    def test_plotly_chart_on_select_initial_returns(self):
        """Test st.plotly_chart returns an empty selection as initial result."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])

        data = [trace0]

        selection = st.plotly_chart(data, on_select="rerun", key="plotly_chart")

        assert selection.selection.points == []
        assert selection.selection.box == []
        assert selection.selection.lasso == []
        assert selection.selection.point_indices == []

        # Check that the selection state is added to the session state:
        assert st.session_state.plotly_chart.selection.points == []
        assert st.session_state.plotly_chart.selection.box == []
        assert st.session_state.plotly_chart.selection.lasso == []
        assert st.session_state.plotly_chart.selection.point_indices == []

    def test_st_plotly_chart_invalid_on_select(self):
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])

        data = [trace0]
        with pytest.raises(StreamlitValueError):
            st.plotly_chart(data, on_select="invalid")

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form_on_select_rerun(self):
        """Test that form id is marshalled correctly inside of a form."""
        import plotly.graph_objs as go

        with st.form("form"):
            trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])

            data = [trace0]
            st.plotly_chart(data, on_select="rerun")

        # 2 elements will be created: form block, plotly_chart
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        plotly_proto = self.get_delta_from_queue(1).new_element.plotly_chart
        assert plotly_proto.form_id == form_proto.form.form_id

    @patch("streamlit.runtime.Runtime.exists", MagicMock(return_value=True))
    def test_inside_form_on_select_ignore(self):
        """Test that form id is marshalled correctly inside of a form."""
        import plotly.graph_objs as go

        with st.form("form"):
            trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])

            data = [trace0]
            st.plotly_chart(data, on_select="ignore")

        # 2 elements will be created: form block, plotly_chart
        assert len(self.get_all_deltas_from_queue()) == 2

        form_proto = self.get_delta_from_queue(0).add_block
        plotly_proto = self.get_delta_from_queue(1).new_element.plotly_chart
        assert plotly_proto.form_id == form_proto.form.form_id

    def test_shows_cached_widget_replay_warning(self):
        """Test that a warning is shown when this is used with selections activated
        inside a cached function."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]
        # The spinner adds an extra delta when the call is slow, which would make
        # the position of the warning depend on timing.
        st.cache_data(
            lambda: st.plotly_chart(data, on_select="rerun"), show_spinner=False
        )()

        # The widget itself is still created, so we need to go back one element more:
        el = self.get_delta_from_queue(-2).new_element.exception
        assert el.type == "CachedWidgetWarning"
        assert el.is_warning

    def test_selection_mode_parsing(self):
        """Test that the selection_mode parameter is parsed correctly."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        st.plotly_chart(data, on_select="rerun", selection_mode="points")
        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.selection_mode == [0]

        st.plotly_chart(data, on_select="rerun", selection_mode=("points", "lasso"))
        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.selection_mode == [0, 2]

        st.plotly_chart(data, on_select="rerun", selection_mode={"box", "lasso"})
        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.selection_mode == [1, 2]

        # If selections are deactivated, the selection mode list should be empty
        # even if the selection_mode parameter is set.
        st.plotly_chart(data, on_select="ignore", selection_mode={"box", "lasso"})
        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.selection_mode == []

        st.plotly_chart(
            data, on_select=lambda: None, selection_mode=["points", "box", "lasso"]
        )
        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.selection_mode == [0, 1, 2]

        # Should throw an exception of the selection mode is parsed wrongly
        with pytest.raises(StreamlitValueError):
            st.plotly_chart(data, on_select="rerun", selection_mode=["invalid", "box"])

    def test_plotly_config(self):
        """Test st.plotly_chart config dict parameter."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        config = {"displayModeBar": False, "responsive": True}
        st.plotly_chart(data, config=config)

        el = self.get_delta_from_queue().new_element
        assert el.plotly_chart.config != ""
        assert '"displayModeBar": false' in el.plotly_chart.config
        assert '"responsive": true' in el.plotly_chart.config

    def test_kwargs_raises_type_error(self):
        """Test that passing unexpected kwargs raises TypeError after kwargs removal."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        # Passing kwargs that were previously supported (like `sharing`) should now
        # raise a TypeError since **kwargs support was removed.
        with pytest.raises(TypeError):
            st.plotly_chart(data, sharing="streamlit")  # type: ignore[call-overload]


class PlotlyChartWidthTest(DeltaGeneratorTestCase):
    """Test plotly_chart width parameter functionality."""

    @parameterized.expand(
        [
            # width, expected_width_spec, expected_width_value
            ("stretch", "use_stretch", True),
            ("content", "pixel_width", 700),  # Content width resolves to 700px default
            (500, "pixel_width", 500),
        ]
    )
    def test_plotly_chart_width_combinations(
        self,
        width: str | int,
        expected_width_spec: str,
        expected_width_value: bool | int,
    ):
        """Test plotly chart with various width combinations."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        st.plotly_chart(data, width=width)

        delta = self.get_delta_from_queue()
        el = delta.new_element

        # Check width_config on the element
        assert el.width_config.WhichOneof("width_spec") == expected_width_spec
        assert getattr(el.width_config, expected_width_spec) == expected_width_value

    @parameterized.expand(
        [
            # use_container_width, width, expected_width_spec, expected_width_value
            (True, None, "use_stretch", True),  # use_container_width=True -> stretch
            (
                False,
                None,
                "pixel_width",
                700,
            ),  # use_container_width=False, no width -> default 700
            (
                True,
                500,
                "use_stretch",
                True,
            ),  # use_container_width overrides width -> stretch
            (
                True,
                "content",
                "use_stretch",
                True,
            ),  # use_container_width overrides width -> stretch
            (
                False,
                "content",
                "pixel_width",
                700,
            ),  # content width resolves to 700px default when no figure width
            (
                False,
                500,
                "pixel_width",
                500,
            ),  # integer width -> pixel width
        ]
    )
    @patch("streamlit.elements.plotly_chart.show_deprecation_warning")
    def test_use_container_width_deprecation(
        self,
        use_container_width: bool,
        width: str | int | None,
        expected_width_spec: str,
        expected_width_value: bool | int,
        mock_show_warning,
    ):
        """Test deprecation warning and translation logic."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        kwargs = {"use_container_width": use_container_width}
        if width is not None:
            kwargs["width"] = width

        st.plotly_chart(data, **kwargs)

        # Check that deprecation warning was called
        mock_show_warning.assert_called_once()

        delta = self.get_delta_from_queue()
        el = delta.new_element

        # Check width_config reflects the expected width (NOT deprecated proto fields)
        assert el.width_config.WhichOneof("width_spec") == expected_width_spec
        assert getattr(el.width_config, expected_width_spec) == expected_width_value

    @parameterized.expand(
        [
            ("width", "invalid_width"),
            ("width", 0),  # width must be positive
            ("width", -100),  # negative width
        ]
    )
    def test_width_validation_errors(self, param_name: str, invalid_value: str | int):
        """Test that invalid width values raise validation errors."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        with pytest.raises(StreamlitAPIException):
            st.plotly_chart(data, width=invalid_value)

    def test_width_parameter_with_selections(self):
        """Test width parameter works correctly with selections activated."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        st.plotly_chart(data, width="content", on_select="rerun", key="test_key")

        delta = self.get_delta_from_queue()
        el = delta.new_element
        assert el.width_config.WhichOneof("width_spec") == "pixel_width"
        assert el.width_config.pixel_width == 700  # Content width defaults to 700px
        assert len(el.plotly_chart.selection_mode) > 0  # Selections are activated

    def test_width_defaults_to_stretch(self):
        """Test that width parameter defaults to stretch when not provided."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        st.plotly_chart(data)

        delta = self.get_delta_from_queue()
        el = delta.new_element
        assert el.width_config.WhichOneof("width_spec") == "use_stretch"
        assert el.width_config.use_stretch

    @parameterized.expand([(500, 500), (10, 10), (None, 700)])
    def test_content_width_behavior(
        self, figure_width: int | None, expected_width: int
    ):
        """Test that content width resolves figure layout width correctly."""
        import plotly.graph_objs as go

        fig = go.Figure()
        fig.add_trace(go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17]))

        if figure_width is not None:
            fig.update_layout(width=figure_width, height=300)

        st.plotly_chart(fig, width="content")

        delta = self.get_delta_from_queue()
        el = delta.new_element
        assert el.width_config.WhichOneof("width_spec") == "pixel_width"
        assert el.width_config.pixel_width == expected_width

    def test_content_width_with_various_data_types(self):
        """Test content width handling with different plotly-accepted data types."""
        import plotly.graph_objs as go

        with self.subTest("matplotlib_figure"):
            import matplotlib.pyplot as plt

            # Create a matplotlib figure
            fig, ax = plt.subplots(figsize=(8, 6))  # 8 inches * 100 dpi = 800px width
            ax.plot([1, 2, 3, 4], [10, 15, 13, 17])
            ax.set_title("Matplotlib Figure")

            st.plotly_chart(fig, width="content")
            plt.close(fig)  # Clean up

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.width_config.WhichOneof("width_spec") == "pixel_width"
            # Matplotlib figures get converted, may not preserve exact width
            # but should still resolve to a reasonable value
            assert el.width_config.pixel_width >= 100

        with self.subTest("data_list"):
            # Create plotly data as a list (no explicit width in layout)
            data = [go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])]
            st.plotly_chart(data, width="content")

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.width_config.WhichOneof("width_spec") == "pixel_width"
            # No explicit width, should default to 700
            assert el.width_config.pixel_width == 700

        with self.subTest("data_dict"):
            # Create plotly data as a dictionary (no explicit width)
            data_dict = {
                "data": [{"x": [1, 2, 3, 4], "y": [10, 15, 13, 17], "type": "scatter"}],
                "layout": {"title": "Dict Data"},
            }
            st.plotly_chart(data_dict, width="content")

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.width_config.WhichOneof("width_spec") == "pixel_width"
            # No explicit width, should default to 700
            assert el.width_config.pixel_width == 700

        with self.subTest("plotly_figure_with_width"):
            # Create plotly figure with explicit width
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17]))
            fig.update_layout(width=600, height=400, title="Figure with Width")
            st.plotly_chart(fig, width="content")

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.width_config.WhichOneof("width_spec") == "pixel_width"
            # Should use the explicit width from the figure
            assert el.width_config.pixel_width == 600


class PlotlyChartHeightTest(DeltaGeneratorTestCase):
    """Test plotly_chart height parameter functionality."""

    @parameterized.expand(
        [
            # height, expected_height_spec, expected_height_value
            (
                "content",
                "pixel_height",
                450,
            ),  # Content height resolves to 450px default
            ("stretch", "use_stretch", True),
            (300, "pixel_height", 300),
        ]
    )
    def test_plotly_chart_height_combinations(
        self,
        height: str | int,
        expected_height_spec: str,
        expected_height_value: bool | int,
    ):
        """Test plotly chart with various height combinations."""
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        st.plotly_chart(data, height=height)

        delta = self.get_delta_from_queue()
        el = delta.new_element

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
        import plotly.graph_objs as go

        trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
        data = [trace0]

        with pytest.raises(StreamlitAPIException):
            st.plotly_chart(data, height=invalid_value)

    def test_content_height_with_various_data_types(self):
        """Test content height handling with different plotly-accepted data types."""
        import plotly.graph_objs as go

        with self.subTest("matplotlib_figure"):
            import matplotlib.pyplot as plt

            # Create a matplotlib figure
            fig, ax = plt.subplots(figsize=(8, 6))  # 6 inches * 100 dpi = 600px height
            ax.plot([1, 2, 3, 4], [10, 15, 13, 17])
            ax.set_title("Matplotlib Figure")

            st.plotly_chart(fig, height="content")
            plt.close(fig)  # Clean up

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.height_config.WhichOneof("height_spec") == "pixel_height"
            # Matplotlib figures get converted, may not preserve exact height
            # but should still resolve to a reasonable value
            assert el.height_config.pixel_height >= 100

        with self.subTest("data_list"):
            # Create plotly data as a list (no explicit height in layout)
            data = [go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])]
            st.plotly_chart(data, height="content")

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.height_config.WhichOneof("height_spec") == "pixel_height"
            # No explicit height, should default to 450
            assert el.height_config.pixel_height == 450

        with self.subTest("data_dict"):
            # Create plotly data as a dictionary (no explicit height)
            data_dict = {
                "data": [{"x": [1, 2, 3, 4], "y": [10, 15, 13, 17], "type": "scatter"}],
                "layout": {"title": "Dict Data"},
            }
            st.plotly_chart(data_dict, height="content")

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.height_config.WhichOneof("height_spec") == "pixel_height"
            # No explicit height, should default to 450
            assert el.height_config.pixel_height == 450

        with self.subTest("plotly_figure_with_height_350"):
            # Create plotly figure with explicit height
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17]))
            fig.update_layout(width=600, height=350, title="Figure with Height")
            st.plotly_chart(fig, height="content")

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.height_config.WhichOneof("height_spec") == "pixel_height"
            # Should use the explicit height from the figure
            assert el.height_config.pixel_height == 350

        with self.subTest("plotly_figure_with_height_50"):
            # Create plotly figure with small explicit height to test content resolution
            fig = go.Figure()
            fig.add_trace(go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17]))
            fig.update_layout(width=600, height=50)
            st.plotly_chart(fig, height="content")

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.height_config.WhichOneof("height_spec") == "pixel_height"
            # Should use the explicit height from the figure
            assert el.height_config.pixel_height == 50

        with self.subTest("height_with_selections"):
            # Test that height parameter works correctly with selections activated
            trace0 = go.Scatter(x=[1, 2, 3, 4], y=[10, 15, 13, 17])
            data = [trace0]

            st.plotly_chart(
                data,
                height="content",
                on_select="rerun",
                key="test_key_height_selections",
            )

            delta = self.get_delta_from_queue()
            el = delta.new_element
            assert el.height_config.WhichOneof("height_spec") == "pixel_height"
            assert (
                el.height_config.pixel_height == 450
            )  # Content height defaults to 450px
            assert len(el.plotly_chart.selection_mode) > 0  # Selections are activated


def test_resolve_content_width_returns_original_when_not_content() -> None:
    """Non-`content` widths pass through unchanged."""
    assert _resolve_content_width("stretch", figure={"layout": {"width": 100}}) == (
        "stretch"
    )
    assert _resolve_content_width(500, figure={"layout": {"width": 100}}) == 500


def test_resolve_content_width_handles_invalid_figure() -> None:
    """If the figure has no layout/width access, fall back to plotly default (700)."""

    class _BadFigure:
        # Accessing .layout raises AttributeError; the helper should swallow it.
        @property
        def layout(self):
            raise AttributeError("no layout")

    assert _resolve_content_width("content", figure=_BadFigure()) == 700


def test_resolve_content_height_returns_original_when_not_content() -> None:
    """Non-`content` heights pass through unchanged."""
    assert (
        _resolve_content_height("stretch", figure={"layout": {"height": 100}})
        == "stretch"
    )
    assert _resolve_content_height(500, figure={"layout": {"height": 100}}) == 500


def test_resolve_content_height_handles_invalid_figure() -> None:
    """If the figure has no layout/height access, fall back to plotly default (450)."""

    class _BadFigure:
        @property
        def layout(self):
            raise TypeError("not subscriptable")

    assert _resolve_content_height("content", figure=_BadFigure()) == 450


def test_resolve_content_width_uses_figure_layout_width() -> None:
    """When width is `content`, an explicit figure layout width is used."""
    assert _resolve_content_width("content", figure={"layout": {"width": 320}}) == 320


def test_resolve_content_height_uses_figure_layout_height() -> None:
    """When height is `content`, an explicit figure layout height is used."""
    assert _resolve_content_height("content", figure={"layout": {"height": 240}}) == 240


def test_plotly_mixin_dg_returns_self() -> None:
    """``PlotlyMixin.dg`` returns the mixin instance."""

    class _OnlyPlotly(PlotlyMixin):
        pass

    plotly_mixin = _OnlyPlotly()
    assert plotly_mixin.dg is plotly_mixin


def test_plotly_serde_serialize_returns_json_string() -> None:
    """``PlotlyChartSelectionSerde.serialize`` returns a JSON string for selection state."""

    serde = PlotlyChartSelectionSerde()
    payload = serde.serialize({"selection": {"points": [], "box": [], "lasso": []}})

    assert isinstance(payload, str)
    assert "selection" in payload


def test_plotly_serde_returns_typed_state_classes() -> None:
    """The Plotly serde returns typed classes for both state levels."""
    result = PlotlyChartSelectionSerde().deserialize(None)

    assert isinstance(result, PlotlyState)
    assert isinstance(result.selection, PlotlySelectionState)
    assert result.selection.points == []
    assert result["selection"]["point_indices"] == []
    # Nested selection must be a stable stored instance (not a per-access copy).
    assert result["selection"] is result["selection"]
    assert result.selection is result["selection"]


def test_plotly_state_is_read_only() -> None:
    """The Plotly event state is read-only at the top and nested levels.

    It also keeps its typed classes through deepcopy, since Session State
    deep-copies the initial widget value.
    """
    result = PlotlyChartSelectionSerde().deserialize(None)

    with pytest.raises(TypeError, match="Widget state is read-only"):
        result["selection"] = {}
    with pytest.raises(TypeError, match="Widget state is read-only"):
        result.selection = {}  # type: ignore[misc]
    with pytest.raises(TypeError, match="Widget state is read-only"):
        result["selection"]["points"] = [{"x": 1}]

    # Read access still works, and deepcopy preserves the concrete types.
    assert result.selection.points == []
    copied = copy.deepcopy(result)
    assert isinstance(copied, PlotlyState)
    assert isinstance(copied.selection, PlotlySelectionState)


def test_plotly_serde_deserializes_selection_json() -> None:
    """Non-empty selection JSON is parsed into typed Plotly selection state."""
    payload = json.dumps(
        {
            "selection": {
                "points": [{"x": 1}],
                "point_indices": [0],
                "box": [],
                "lasso": [],
            }
        }
    )
    result = PlotlyChartSelectionSerde().deserialize(payload)
    assert result.selection.points == [{"x": 1}]
    assert result["selection"] is result.selection


def test_plotly_state_wraps_plain_selection_dict_and_other_keys() -> None:
    """A plain dict ``selection`` is wrapped; unrelated keys use the base getter."""
    state = PlotlyState(
        {
            "selection": {"points": [], "point_indices": [], "box": [], "lasso": []},
            "other": 3,
        }
    )
    selection = state["selection"]
    assert isinstance(selection, PlotlySelectionState)
    assert state["selection"] is selection
    assert state["other"] == 3


@pytest.mark.parametrize(
    "spec_json",
    [
        pytest.param("", id="empty"),
        pytest.param("{not valid json", id="malformed-json"),
    ],
)
def test_plotly_data_returns_none_for_unparseable_spec(spec_json: str) -> None:
    """``_plotly_data`` returns ``None`` when the spec JSON cannot be parsed."""
    assert _plotly_data(spec_json) is None


@pytest.mark.parametrize(
    "template",
    [
        pytest.param("plotly_dark", id="string-template-name"),
        pytest.param({"data": {"bar": []}}, id="dict-template-without-layout"),
        pytest.param({"layout": "invalid"}, id="dict-template-with-non-dict-layout"),
    ],
)
def test_plotly_data_strips_template_without_layout_dict(template: object) -> None:
    """``_plotly_data`` omits ``layout.template`` when it does not contain a ``layout`` dict."""
    spec_json = json.dumps(
        {"data": [], "layout": {"title": "Sales", "template": template}}
    )
    result = _plotly_data(spec_json)

    assert result is not None
    assert "template" not in result["spec"]["layout"]
    assert result["spec"]["layout"]["title"] == "Sales"
    assert result["spec_omitted"] == ["layout.template"]
    assert result["complete"] is True


@pytest.mark.parametrize(
    "malformed",
    [
        pytest.param({"dtype": "not_a_dtype", "bdata": "AAAA"}, id="invalid-dtype"),
        pytest.param(
            {"dtype": "f8", "bdata": "!!!invalid-b64!!!"}, id="invalid-base64"
        ),
        pytest.param(
            {"dtype": "f8", "bdata": "AAAAAAAAAAA=", "shape": "2, 2"}, id="bad-shape"
        ),
    ],
)
def test_expand_typed_arrays_keeps_malformed_entry_unchanged(
    malformed: dict[str, str],
) -> None:
    """``_expand_typed_arrays`` leaves malformed Plotly ``bdata`` dicts unchanged instead of raising."""
    payload = {"data": [{"x": malformed}]}
    expected = copy.deepcopy(payload)
    result = _expand_typed_arrays(payload)
    assert result == expected
