# Copyright (c) Streamlit Inc. (2018-2022) Snowflake Inc. (2022-2027)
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

import json
from pathlib import Path
from typing import Any

import pytest

from streamlit.elements.lib.theme_utils import (
    _BOOL_KEYS,
    _PALETTE_KEYS,
    _RADIUS_KEYS,
    ThemeVariantConfig,
    is_theme_api_color,
    serialize_theme_override,
    theme_override_to_mapping,
)
from streamlit.errors import StreamlitInvalidParameterTypeError, StreamlitValueError
from streamlit.proto.NewSession_pb2 import CustomThemeConfig


@pytest.mark.parametrize("theme", [None, {}])
def test_empty_theme_serializes_to_empty_override(theme: Any) -> None:
    """``None`` and ``{}`` serialize to an empty message that maps back to ``None``."""
    override = serialize_theme_override(theme)

    assert override.ByteSize() == 0
    assert theme_override_to_mapping(override) is None


def test_shared_values_populate_values() -> None:
    """Top-level keys populate the shared ``values`` message."""
    override = serialize_theme_override(
        {
            "primary_color": "#ff4b4b",
            "background_color": "rgb(1, 2, 3)",
            "dataframe_header_text_color": "#222",
            "show_widget_border": False,
            "base_radius": "8px",
        }
    )

    assert override.values.primary_color == "#ff4b4b"
    assert override.values.background_color == "rgb(1, 2, 3)"
    assert override.values.dataframe_header_text_color == "#222"
    assert override.values.show_widget_border is False
    assert override.values.HasField("show_widget_border")
    assert override.values.base_radius == "8px"
    assert not override.HasField("base")


@pytest.mark.parametrize(
    ("base", "expected"),
    [("light", CustomThemeConfig.LIGHT), ("dark", CustomThemeConfig.DARK)],
)
def test_base_is_set_on_override_not_on_values(base: str, expected: int) -> None:
    """Stores ``base`` on the override, not on ``values``."""
    override = serialize_theme_override({"base": base})

    assert override.HasField("base")
    assert override.base == expected
    # The mode comes only from the override's base, never from values.base.
    assert override.values.base == CustomThemeConfig.LIGHT
    assert not override.HasField("values")


def test_light_and_dark_sections_populate_variant_messages() -> None:
    """``light`` and ``dark`` sections populate their own messages."""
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


_EXCLUDED_KEYS = [
    "font",
    "sidebar",
    "base_font_size",
    "font_faces",
    "heading_font",
]

_PALETTE_NAMES = [
    "chart_categorical_colors",
    "chart_sequential_colors",
    "chart_diverging_colors",
]
_SCALE_PALETTE_NAMES = _PALETTE_NAMES[1:]


def _scale(length: int = 10) -> list[str]:
    return [f"#{index:02x}0000" for index in range(length)]


@pytest.mark.parametrize(
    ("theme", "match"),
    [
        *(({"base": base}, "base") for base in ["inherit", "auto", "LIGHT", None, 1]),
        *(({"dark": {key: {}}}, "not allowed inside") for key in ["base", "light"]),
        ({"fontFamily": "serif"}, "Unknown key `fontFamily`"),
        ({"primaryColor": "#fff"}, "Did you mean `primary_color`"),
        *(({key: "x"}, "Unknown key") for key in _EXCLUDED_KEYS),
        *(
            ({"primary_color": color}, "primary_color")
            for color in [
                "green",
                "#GGG",
                "rgb(256, 0, 0)",
                # Over-long channels must not raise a bare ValueError from int().
                f"rgb({'9' * 5000}, 0, 0)",
            ]
        ),
        ({"dark": {"text_color": "white"}}, "text_color"),
        ({"chart_categorical_colors": []}, "chart_categorical_colors"),
        (
            {"chart_categorical_colors": ["#fff", "green"]},
            r"index 1 of `chart_categorical_colors`",
        ),
        ({"dark": {"chart_categorical_colors": ["#GGG"]}}, "chart_categorical_colors"),
        *(
            ({name: _scale(length)}, name)
            for name in _SCALE_PALETTE_NAMES
            for length in (0, 9, 11)
        ),
        *(
            ({name: [*_scale(9), "rgb(256, 0, 0)"]}, rf"index 9 of `{name}`")
            for name in _SCALE_PALETTE_NAMES
        ),
        *(
            ({"button_radius": radius}, "button_radius")
            for radius in ["round", "8em", "px", "", "4", "-4px", "1e3px", "8.px"]
        ),
    ],
)
def test_invalid_value_raises(theme: dict[str, Any], match: str) -> None:
    """Unknown keys and values outside a key's grammar raise a value error."""
    with pytest.raises(StreamlitValueError, match=match):
        serialize_theme_override(theme)


@pytest.mark.parametrize(
    "theme",
    [
        "dark",
        ["base"],
        ("primary_color",),
        {1: "#fff"},
        {"light": "#fff"},
        *({"primary_color": value} for value in [123, None, ("#fff",)]),
        *(
            {name: value}
            for name in _PALETTE_NAMES
            for value in ["#fff", None, 123, {"#fff": 1}, {"#fff"}]
        ),
        *({name: ["#fff", 1]} for name in _PALETTE_NAMES),
        {"dark": {"chart_categorical_colors": "#fff"}},
        *(
            {key: value}
            for key in ["show_widget_border", "link_underline"]
            for value in ["true", 1, None]
        ),
        *({"button_radius": value} for value in [8, None, 1.5]),
    ],
)
def test_wrong_type_raises(theme: Any) -> None:
    """A non-mapping theme or section, a non-string key, or a wrongly typed value raises a type error."""
    with pytest.raises(StreamlitInvalidParameterTypeError):
        serialize_theme_override(theme)


@pytest.mark.parametrize("value", ["8px", "0.5rem", ".5rem", "0px", "none", "Large"])
def test_valid_radius(value: str) -> None:
    """Accepts radius literals and sizes with a unit."""
    assert serialize_theme_override({"base_radius": value}).values.base_radius == value


@pytest.mark.parametrize("container", [list, tuple])
def test_palettes_populate_repeated_fields(container: type) -> None:
    """Accepts lists and tuples, at the root and in a mode section."""
    categorical = ["#112233", "rgb(1, 2, 3)", "hsl(210, 80%, 45%)"]
    override = serialize_theme_override(
        {
            "chart_categorical_colors": container(categorical),
            "chart_sequential_colors": container(_scale()),
            "dark": {"chart_diverging_colors": container(_scale())},
        }
    )

    assert list(override.values.chart_categorical_colors) == categorical
    assert list(override.values.chart_sequential_colors) == _scale()
    assert list(override.values.dark.chart_diverging_colors) == _scale()
    assert not override.values.chart_diverging_colors
    assert not override.values.light.chart_categorical_colors


def test_palettes_round_trip_as_lists() -> None:
    """``theme_override_to_mapping`` returns palettes as lists without reordering colors."""
    mapping = {
        "primary_color": "#111111",
        "chart_categorical_colors": ("#112233", "#445566"),
        "light": {"chart_sequential_colors": _scale()},
    }

    assert theme_override_to_mapping(serialize_theme_override(mapping)) == {
        **mapping,
        "chart_categorical_colors": ["#112233", "#445566"],
    }


@pytest.mark.parametrize(
    ("palette", "error_type"),
    [
        (["#fff", "green"], StreamlitValueError),
        (["#fff", 1], StreamlitInvalidParameterTypeError),
    ],
)
def test_palette_entry_error_parameter_has_no_index(
    palette: list[Any], error_type: type[Exception]
) -> None:
    """The entry's position is in the message only, so telemetry tags stay few."""
    with pytest.raises(error_type) as exc_info:
        serialize_theme_override({"chart_categorical_colors": palette})

    assert exc_info.value.exec_kwargs["parameter"] == "chart_categorical_colors"
    assert "index 1 of `chart_categorical_colors`" in str(exc_info.value)
    if error_type is StreamlitInvalidParameterTypeError:
        assert "Each palette color must be a string" in str(exc_info.value)


def test_categorical_palette_has_no_maximum_length() -> None:
    """A categorical palette can have any non-zero number of colors."""
    override = serialize_theme_override({"chart_categorical_colors": _scale(25)})

    assert len(override.values.chart_categorical_colors) == 25


def test_every_variant_key_has_one_value_kind() -> None:
    """Keys outside the radius, bool, and palette kinds are all colors."""
    kinds = [_RADIUS_KEYS, _BOOL_KEYS, _PALETTE_KEYS]
    colors = set(ThemeVariantConfig.__annotations__).difference(*kinds)

    assert sum(len(kind) for kind in kinds) == len(set().union(*kinds))
    assert colors
    assert all(key.endswith("_color") for key in colors)
    assert all(key.endswith("_colors") for key in _PALETTE_KEYS)


def test_every_theme_proto_field_is_supported_or_listed_as_unsupported() -> None:
    """A new ``CustomThemeConfig`` field must be supported or explicitly unsupported."""
    unsupported = {
        # Fonts and sizes
        "heading_font",
        "body_font",
        "code_font",
        "font_faces",
        "font_sources",
        "base_font_size",
        "base_font_weight",
        "code_font_weight",
        "code_font_size",
        "heading_font_sizes",
        "heading_font_weights",
        "metric_value_font_size",
        "metric_value_font_weight",
        # Page-level options
        "show_sidebar_border",
        "padding_top",
        "padding_bottom",
        "sidebar",
        # Named color families
        *(
            f"{color}_{suffix}"
            for color in ("red", "orange", "yellow", "blue", "green", "violet", "gray")
            for suffix in ("color", "background_color", "text_color")
        ),
    }
    supported = set(ThemeVariantConfig.__annotations__) | {"base", "light", "dark"}
    proto_fields = set(CustomThemeConfig.DESCRIPTOR.fields_by_name)

    assert proto_fields - supported - unsupported == set()
    assert supported & unsupported == set()
    assert supported <= proto_fields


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
        },
    ],
)
def test_theme_mapping_round_trips(theme: dict[str, Any]) -> None:
    """Serializing and rebuilding a theme returns the original mapping."""
    assert theme_override_to_mapping(serialize_theme_override(theme)) == theme


# Shared with the frontend tests, so Python accepts only colors the browser and
# color2k can read.
_THEME_API_COLORS = json.loads(
    (
        Path(__file__).resolve().parents[5]
        / "frontend/lib/src/theme/themeApiColors.fixture.json"
    ).read_text(encoding="utf-8")
)


@pytest.mark.parametrize("color", _THEME_API_COLORS["accepted"])
def test_is_theme_api_color_accepts(color: str) -> None:
    """Accepts hex, rgb, and hsl colors."""
    assert is_theme_api_color(color)


@pytest.mark.parametrize(
    "color", [*_THEME_API_COLORS["rejected"], None, 123, ("#fff",)]
)
def test_is_theme_api_color_rejects(color: Any) -> None:
    """Rejects keywords, other color functions, out-of-range values, and non-strings."""
    assert not is_theme_api_color(color)


def test_is_theme_api_color_rejects_overlong_rgb_channel() -> None:
    """An over-long rgb channel is rejected without raising ValueError."""
    assert not is_theme_api_color(f"rgb({'9' * 5000}, 0, 0)")


def test_is_theme_api_color_accepts_computed_alpha_and_large_hue() -> None:
    """Computed alphas and large hues stay valid; only rgb int length is capped."""
    assert is_theme_api_color(f"rgba(0, 0, 0, {1 / 3})")
    assert is_theme_api_color("hsl(10000, 50%, 50%)")
