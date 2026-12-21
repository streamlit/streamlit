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


"""Unit tests for theme override serialization and color validation."""

from __future__ import annotations

from typing import Any

import pytest

from streamlit.elements.lib.color_util import is_theme_api_color
from streamlit.elements.lib.theme_utils import (
    serialize_theme_override,
    theme_override_to_mapping,
)
from streamlit.errors import StreamlitInvalidParameterTypeError, StreamlitValueError
from streamlit.proto.NewSession_pb2 import CustomThemeConfig


@pytest.mark.parametrize(
    "color",
    [
        "#123",
        "#1234",
        "#ff4b4b",
        "#FF4B4B80",
        "rgb(255, 75, 75)",
        "rgba(0,0,0,0.5)",
        "RGB(1, 2, 3)",
        "rgb(1, 2, 3, 1)",
        "hsl(240, 100%, 50%)",
        "hsl(720.5, 0%, 100%)",
        "hsla(0, 50%, 50%, .25)",
    ],
)
def test_is_theme_api_color_accepts(color: str) -> None:
    assert is_theme_api_color(color)


@pytest.mark.parametrize(
    "color",
    [
        "",
        "green",
        "transparent",
        "currentColor",
        "primary",
        "#GGG",
        "#12",
        "#12345",
        " #fff",
        "rgb(foo",
        "rgb(256, 0, 0)",
        "rgb(1.5, 0, 0)",
        "rgb(10%, 0%, 0%)",
        "rgb(0, 0, 0, 1.5)",
        "rgb(0, 0, 0, 50%)",
        "rgb(-1, 0, 0)",
        "rgb(0 0 0)",
        "rgb(0 0 0 / 50%)",
        "hsl(240deg, 100%, 50%)",
        "hsl(240, 101%, 50%)",
        "hsl(240, 50, 50)",
        "hsl(-10, 50%, 50%)",
        "hsl(0, 50%, 50%, 2)",
        "oklch(0.5 0.2 30)",
        "lab(50% 40 59)",
        "color-mix(in srgb, red, blue)",
        "var(--x)",
        None,
        123,
        ("#fff",),
    ],
)
def test_is_theme_api_color_rejects(color: Any) -> None:
    assert not is_theme_api_color(color)


@pytest.mark.parametrize("theme", [None, {}])
def test_empty_theme_serializes_to_empty_override(theme: Any) -> None:
    override = serialize_theme_override(theme)

    assert override.ByteSize() == 0
    assert not override.HasField("base")
    assert not override.HasField("values")


def test_shared_values_populate_values() -> None:
    override = serialize_theme_override(
        {
            "primary_color": "#ff4b4b",
            "background_color": "rgb(1, 2, 3)",
            "dataframe_header_text_color": "#222",
            "show_widget_border": False,
            "base_radius": "8px",
            "chart_categorical_colors": ["#111", "#222"],
        }
    )

    assert override.values.primary_color == "#ff4b4b"
    assert override.values.background_color == "rgb(1, 2, 3)"
    assert override.values.dataframe_header_text_color == "#222"
    assert override.values.show_widget_border is False
    assert override.values.HasField("show_widget_border")
    assert override.values.base_radius == "8px"
    assert list(override.values.chart_categorical_colors) == ["#111", "#222"]
    assert not override.HasField("base")


@pytest.mark.parametrize(
    ("base", "expected"),
    [("light", CustomThemeConfig.LIGHT), ("dark", CustomThemeConfig.DARK)],
)
def test_base_sets_wrapper_base_only(base: str, expected: int) -> None:
    override = serialize_theme_override({"base": base})

    assert override.HasField("base")
    assert override.base == expected
    # The mode comes only from the wrapper, never from values.base.
    assert override.values.base == CustomThemeConfig.LIGHT
    assert not override.HasField("values")


def test_light_and_dark_sections_populate_variant_messages() -> None:
    override = serialize_theme_override(
        {
            "primary_color": "#111111",
            "light": {"background_color": "#ffffff"},
            "dark": {"background_color": "#000000", "link_underline": False},
        }
    )

    assert override.values.primary_color == "#111111"
    assert override.values.light.background_color == "#ffffff"
    assert override.values.dark.background_color == "#000000"
    assert override.values.dark.link_underline is False
    assert override.values.dark.HasField("link_underline")


@pytest.mark.parametrize("base", ["inherit", "auto", "LIGHT", None, 1])
def test_invalid_base_raises(base: Any) -> None:
    with pytest.raises(StreamlitValueError):
        serialize_theme_override({"base": base})


@pytest.mark.parametrize("key", ["base", "light", "dark"])
def test_variant_sections_reject_root_only_keys(key: str) -> None:
    with pytest.raises(StreamlitValueError, match="not allowed inside"):
        serialize_theme_override({"dark": {key: {}}})


def test_unknown_key_raises() -> None:
    with pytest.raises(StreamlitValueError, match="Unknown key `fontFamily`"):
        serialize_theme_override({"fontFamily": "serif"})


def test_camel_case_key_suggests_snake_case() -> None:
    with pytest.raises(StreamlitValueError, match="Did you mean `primary_color`"):
        serialize_theme_override({"primaryColor": "#fff"})


@pytest.mark.parametrize(
    "key", ["font", "sidebar", "base_font_size", "font_faces", "heading_font"]
)
def test_excluded_fields_raise(key: str) -> None:
    with pytest.raises(StreamlitValueError):
        serialize_theme_override({key: "x"})


@pytest.mark.parametrize("theme", ["dark", ["base"], 1, ("primary_color",)])
def test_theme_must_be_mapping(theme: Any) -> None:
    with pytest.raises(StreamlitInvalidParameterTypeError):
        serialize_theme_override(theme)


def test_non_string_key_raises() -> None:
    with pytest.raises(StreamlitInvalidParameterTypeError):
        serialize_theme_override({1: "#fff"})


@pytest.mark.parametrize("section", ["light", "dark"])
def test_section_must_be_mapping(section: str) -> None:
    with pytest.raises(StreamlitInvalidParameterTypeError):
        serialize_theme_override({section: "#fff"})


@pytest.mark.parametrize("value", ["green", "#GGG", 123, None, "rgb(256, 0, 0)"])
def test_invalid_color_raises(value: Any) -> None:
    with pytest.raises(StreamlitValueError, match="primary_color"):
        serialize_theme_override({"primary_color": value})


def test_invalid_color_inside_section_raises() -> None:
    with pytest.raises(StreamlitValueError, match="text_color"):
        serialize_theme_override({"dark": {"text_color": "white"}})


@pytest.mark.parametrize("key", ["show_widget_border", "link_underline"])
@pytest.mark.parametrize("value", ["true", 1, None])
def test_bool_keys_require_bool(key: str, value: Any) -> None:
    with pytest.raises(StreamlitInvalidParameterTypeError):
        serialize_theme_override({key: value})


@pytest.mark.parametrize("value", ["8px", "0.5rem", "none", "full", "4", "Large"])
def test_valid_radius(value: str) -> None:
    assert serialize_theme_override({"base_radius": value}).values.base_radius == value


@pytest.mark.parametrize("value", ["round", "8em", "px", "", 8, None])
def test_invalid_radius_raises(value: Any) -> None:
    with pytest.raises(StreamlitValueError):
        serialize_theme_override({"button_radius": value})


@pytest.mark.parametrize("value", ["#111", 5])
def test_bare_string_or_non_sequence_palette_raises(value: Any) -> None:
    with pytest.raises(StreamlitInvalidParameterTypeError):
        serialize_theme_override({"chart_categorical_colors": value})


@pytest.mark.parametrize(
    ("key", "palette"),
    [
        ("chart_categorical_colors", []),
        ("chart_sequential_colors", ["#111"] * 9),
        ("chart_diverging_colors", ["#111"] * 11),
    ],
)
def test_invalid_palette_length_raises(key: str, palette: list[str]) -> None:
    with pytest.raises(StreamlitValueError, match=key):
        serialize_theme_override({key: palette})


def test_palette_colors_are_validated() -> None:
    with pytest.raises(StreamlitValueError, match="chart_sequential_colors"):
        serialize_theme_override({"chart_sequential_colors": ["red"] * 10})


@pytest.mark.parametrize("theme", [None, {}])
def test_empty_theme_maps_to_none(theme: Any) -> None:
    assert theme_override_to_mapping(serialize_theme_override(theme)) is None


@pytest.mark.parametrize(
    "theme",
    [
        {"base": "light"},
        {"base": "dark", "primary_color": "#ff4b4b", "link_underline": False},
        {"show_widget_border": True, "base_radius": "8px"},
        {
            "background_color": "#ffffff",
            "light": {"text_color": "#111111"},
            "dark": {"background_color": "#000000", "button_radius": "full"},
            "chart_categorical_colors": ["#ff0000", "#00ff00"],
        },
    ],
)
def test_theme_mapping_round_trips(theme: dict[str, Any]) -> None:
    assert theme_override_to_mapping(serialize_theme_override(theme)) == theme
