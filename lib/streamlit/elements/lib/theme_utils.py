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

"""Theme override mapping types and serialization for `theme=` on `st.container` and `st.card`."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from typing import Final, Literal, TypedDict, cast

from streamlit.errors import StreamlitInvalidParameterTypeError, StreamlitValueError
from streamlit.proto.NewSession_pb2 import CustomThemeConfig, ThemeOverride
from streamlit.string_util import to_snake_case

# Accepted radius literals match frontend parseRadius in theme/utils.ts.
_RADIUS_LITERALS: Final[tuple[str, ...]] = ("none", "small", "medium", "large", "full")
_BASE_VALUES: Final[tuple[str, ...]] = ("light", "dark")
_QUOTED_BASE_VALUES: Final[tuple[str, ...]] = tuple(
    f"'{item}'" for item in _BASE_VALUES
)
_COLOR_FORMAT_VALUES: Final[tuple[str, ...]] = (
    "a hex color such as '#ff4b4b'",
    "'rgb(r, g, b)' or 'rgba(r, g, b, a)'",
    "'hsl(h, s%, l%)' or 'hsla(h, s%, l%, a)'",
)
_RADIUS_FORMAT_VALUES: Final[tuple[str, ...]] = (
    *(f"'{literal}'" for literal in _RADIUS_LITERALS),
    "a size with a px or rem unit, such as '8px' or '0.5rem'",
)
# Sequential and diverging chart palettes are color scales with a fixed number of
# stops, as in `config.toml`.
_SCALE_PALETTE_LENGTH: Final = 10
_RADIUS_SIZE_RE: Final[re.Pattern[str]] = re.compile(
    r"(?P<number>[0-9]+(?:\.[0-9]+)?|\.[0-9]+)(?:px|rem)"
)


# Color grammar for theme override APIs: hex and comma-separated rgb()/hsl().
# Python can fully validate this form, and the frontend parses it the same way.
# `is_theme_api_color` checks numeric ranges. Digits are ASCII only, and a
# decimal point needs digits after it, as in CSS.
_UNSIGNED_DECIMAL: Final = r"(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+)"
# CSS whitespace only. Python's `\s` also matches characters such as a
# non-breaking space, which browsers reject.
_CSS_WS: Final = r"[ \t\r\n\f]*"
_THEME_API_HEX_RE: Final[re.Pattern[str]] = re.compile(
    r"#(?:[0-9a-f]{3,4}|[0-9a-f]{6}|[0-9a-f]{8})", re.IGNORECASE
)
# Cap rgb channels at 3 digits (0-255) so `int` never hits Python's conversion
# limit and raises a bare ValueError instead of StreamlitValueError.
_THEME_API_RGB_RE: Final[re.Pattern[str]] = re.compile(
    rf"rgba?\({_CSS_WS}([0-9]{{1,3}}){_CSS_WS},{_CSS_WS}([0-9]{{1,3}}){_CSS_WS},"
    rf"{_CSS_WS}([0-9]{{1,3}}){_CSS_WS}(?:,{_CSS_WS}({_UNSIGNED_DECIMAL}){_CSS_WS})?\)",
    re.IGNORECASE,
)
_THEME_API_HSL_RE: Final[re.Pattern[str]] = re.compile(
    rf"hsla?\({_CSS_WS}({_UNSIGNED_DECIMAL}){_CSS_WS},{_CSS_WS}({_UNSIGNED_DECIMAL})%"
    rf"{_CSS_WS},{_CSS_WS}({_UNSIGNED_DECIMAL})%{_CSS_WS}"
    rf"(?:,{_CSS_WS}({_UNSIGNED_DECIMAL}){_CSS_WS})?\)",
    re.IGNORECASE,
)


def is_theme_api_color(value: object) -> bool:
    """Return whether ``value`` is a color that theme override APIs accept.

    Accepted: hex (3, 4, 6, or 8 digits) and the comma-separated forms of
    ``rgb()``, ``rgba()``, ``hsl()``, and ``hsla()`` with in-range values: ``rgb``
    channels are integers from 0 to 255, ``hsl`` saturation and lightness are
    percentages from 0 to 100, the hue has no unit, and alpha is from 0 to 1.
    Rejects everything else, including CSS keywords, ``transparent``,
    space-separated syntax, and other color functions. Don't use this for other
    commands, which accept a wider set.
    """
    if not isinstance(value, str):
        return False
    if _THEME_API_HEX_RE.fullmatch(value):
        return True
    try:
        if match := _THEME_API_RGB_RE.fullmatch(value):
            *channels, alpha = match.groups()
            return all(int(channel) <= 255 for channel in channels) and (
                alpha is None or float(alpha) <= 1
            )
        if match := _THEME_API_HSL_RE.fullmatch(value):
            _, saturation, lightness, alpha = match.groups()
            return (
                float(saturation) <= 100
                and float(lightness) <= 100
                and (alpha is None or float(alpha) <= 1)
            )
    except ValueError:
        # Over-long digit strings can make int/float raise instead of returning.
        return False
    return False


class ThemeVariantConfig(TypedDict, total=False):
    """Theme tokens for ``theme=`` on ``st.container`` and ``st.card``.

    These keys can be set directly on a theme mapping or inside its ``light`` and
    ``dark`` sections, which apply only in that mode. Keys are the ``snake_case``
    equivalents of the ``[theme]`` options in ``config.toml``, such as
    ``primary_color`` for ``primaryColor``.
    """

    primary_color: str
    background_color: str
    secondary_background_color: str
    text_color: str
    link_color: str
    link_underline: bool
    code_text_color: str
    code_background_color: str
    border_color: str
    dataframe_border_color: str
    dataframe_header_background_color: str
    dataframe_header_text_color: str
    show_widget_border: bool
    base_radius: str
    button_radius: str
    chart_categorical_colors: list[str] | tuple[str, ...]
    chart_sequential_colors: list[str] | tuple[str, ...]
    chart_diverging_colors: list[str] | tuple[str, ...]


class ThemeConfig(ThemeVariantConfig, total=False):
    """Theme mapping for ``theme=`` on ``st.container`` and ``st.card``.

    Annotate a theme stored in a variable with this type so type checkers accept
    it. In addition to the keys of ``ThemeVariantConfig``, ``base`` starts from
    the page's light or dark theme, and ``light`` and ``dark`` hold values that
    apply only in that mode.
    """

    base: Literal["light", "dark"]
    light: ThemeVariantConfig
    dark: ThemeVariantConfig


_VARIANT_KEYS_IN_ORDER: Final[tuple[str, ...]] = tuple(
    ThemeVariantConfig.__annotations__
)
_VARIANT_KEYS: Final[frozenset[str]] = frozenset(_VARIANT_KEYS_IN_ORDER)
_ROOT_ONLY_KEYS: Final[frozenset[str]] = frozenset({"base", "light", "dark"})
_ALLOWED_ROOT_KEYS: Final[frozenset[str]] = _VARIANT_KEYS | _ROOT_ONLY_KEYS
# Each variant key is a bool, a radius, a color palette, or a color. Bool keys
# are listed explicitly, radius keys end in `_radius`, palette keys end in
# `_colors`, and every other key is validated as a color (`theme_utils_test.py`
# requires those to end in `_color`).
_RADIUS_KEYS: Final[frozenset[str]] = frozenset(
    key for key in _VARIANT_KEYS if key.endswith("_radius")
)
_PALETTE_KEYS: Final[frozenset[str]] = frozenset(
    key for key in _VARIANT_KEYS if key.endswith("_colors")
)
_SCALE_PALETTE_KEYS: Final[frozenset[str]] = frozenset(
    {"chart_sequential_colors", "chart_diverging_colors"}
)
_BOOL_KEYS: Final[frozenset[str]] = frozenset({"link_underline", "show_widget_border"})
_QUOTED_VARIANT_KEYS: Final[tuple[str, ...]] = tuple(
    f"'{key}'" for key in sorted(_VARIANT_KEYS)
)
_QUOTED_ROOT_KEYS: Final[tuple[str, ...]] = tuple(
    f"'{key}'" for key in sorted(_ALLOWED_ROOT_KEYS)
)


def serialize_theme_override(mapping: object) -> ThemeOverride:
    """Validate a theme mapping and return it as a ``ThemeOverride`` proto.

    ``None`` and an empty mapping both return an empty message, which the
    frontend treats as no override.
    """
    override = ThemeOverride()
    if mapping is None:
        return override
    if not isinstance(mapping, Mapping):
        raise StreamlitInvalidParameterTypeError(
            "theme",
            type(mapping).__name__,
            ["mapping"],
        )

    for raw_key, value in mapping.items():
        key = _require_string_key("theme", raw_key)
        _validate_mapping_key("theme", key, _ALLOWED_ROOT_KEYS, _QUOTED_ROOT_KEYS)
        if key == "base":
            _set_override_base(override, value)
        elif key in {"light", "dark"}:
            _populate_variant_section(override, key, value)
        else:
            _set_variant_field(override.values, key, value)
    return override


def theme_override_to_mapping(override: ThemeOverride) -> ThemeConfig | None:
    """Return the theme tokens for AppTest, or ``None`` if the override sets no fields.

    ``theme=None`` and ``theme={}`` both produce an empty override.
    """
    result: dict[str, object] = {}
    if override.HasField("base"):
        result["base"] = "dark" if override.base == CustomThemeConfig.DARK else "light"
    result.update(_variant_to_mapping(override.values))
    for section_name in ("light", "dark"):
        if override.values.HasField(section_name):
            result[section_name] = _variant_to_mapping(
                getattr(override.values, section_name)
            )
    return cast("ThemeConfig", result) if result else None


def _variant_to_mapping(msg: CustomThemeConfig) -> dict[str, object]:
    """Collect the variant keys that are set on ``msg``, in declaration order."""
    set_fields = {field.name: value for field, value in msg.ListFields()}
    return {
        key: list(set_fields[key]) if key in _PALETTE_KEYS else set_fields[key]
        for key in _VARIANT_KEYS_IN_ORDER
        if key in set_fields
    }


def _require_string_key(parameter: str, key: object) -> str:
    if not isinstance(key, str):
        raise StreamlitInvalidParameterTypeError(
            parameter,
            type(key).__name__,
            ["str"],
            detail="Theme mapping keys must be strings.",
        )
    return key


def _validate_mapping_key(
    parameter: str, key: str, allowed: frozenset[str], quoted: tuple[str, ...]
) -> None:
    if key in allowed:
        return
    snake = to_snake_case(key)
    if snake != key and snake in allowed:
        raise StreamlitValueError(
            parameter,
            quoted,
            detail=f"Unknown key `{key}`. Did you mean `{snake}`?",
        )
    raise StreamlitValueError(
        parameter,
        quoted,
        detail=f"Unknown key `{key}`.",
    )


def _set_override_base(override: ThemeOverride, value: object) -> None:
    if not isinstance(value, str) or value not in _BASE_VALUES:
        raise StreamlitValueError("base", _QUOTED_BASE_VALUES)
    override.base = (
        CustomThemeConfig.LIGHT if value == "light" else CustomThemeConfig.DARK
    )


def _populate_variant_section(
    override: ThemeOverride, section_name: str, value: object
) -> None:
    if not isinstance(value, Mapping):
        raise StreamlitInvalidParameterTypeError(
            section_name,
            type(value).__name__,
            ["mapping"],
        )
    section_msg = getattr(override.values, section_name)
    for raw_key, field_value in value.items():
        key = _require_string_key(section_name, raw_key)
        if key in _ROOT_ONLY_KEYS:
            raise StreamlitValueError(
                section_name,
                _QUOTED_VARIANT_KEYS,
                detail=f"`{key}` is not allowed inside the `{section_name}` section.",
            )
        _validate_mapping_key(section_name, key, _VARIANT_KEYS, _QUOTED_VARIANT_KEYS)
        _set_variant_field(section_msg, key, field_value)


def _set_variant_field(msg: CustomThemeConfig, key: str, value: object) -> None:
    if key in _BOOL_KEYS:
        if not isinstance(value, bool):
            raise StreamlitInvalidParameterTypeError(
                key, type(value).__name__, ["bool"]
            )
    elif key in _RADIUS_KEYS:
        _validate_radius(key, value)
    elif key in _PALETTE_KEYS:
        palette = _validate_palette(key, value)
        getattr(msg, key).extend(palette)
        return
    else:
        _validate_color(key, value)
    setattr(msg, key, value)


def _validate_color(key: str, value: object, *, index: int | None = None) -> None:
    """Validate a color. ``index`` is the entry's position when it is in a palette."""
    where = f"`{key}`" if index is None else f"index {index} of `{key}`"
    if not isinstance(value, str):
        raise StreamlitInvalidParameterTypeError(
            key,
            type(value).__name__,
            ["str"],
            detail=(
                None
                if index is None
                else f"Each palette color must be a string. Check {where}."
            ),
        )
    if not is_theme_api_color(value):
        raise StreamlitValueError(
            key,
            _COLOR_FORMAT_VALUES,
            detail=(
                f"Invalid color for {where}: {value!r}. CSS keywords such as "
                "'green', out-of-range values, and space-separated "
                "syntax are not accepted."
            ),
        )


def _validate_palette(key: str, value: object) -> Sequence[str]:
    # A bare string is a sequence of characters, so reject it explicitly.
    if isinstance(value, str) or not isinstance(value, Sequence):
        raise StreamlitInvalidParameterTypeError(
            key, type(value).__name__, ["list", "tuple"]
        )
    for index, color in enumerate(value):
        _validate_color(key, color, index=index)
    if key in _SCALE_PALETTE_KEYS:
        if len(value) != _SCALE_PALETTE_LENGTH:
            raise StreamlitValueError(
                key,
                (f"a palette of exactly {_SCALE_PALETTE_LENGTH} colors",),
                detail=f"Got {len(value)}.",
            )
    elif not value:
        raise StreamlitValueError(key, ("a non-empty palette of colors",))
    return value


def _validate_radius(key: str, value: object) -> None:
    if not isinstance(value, str):
        raise StreamlitInvalidParameterTypeError(key, type(value).__name__, ["str"])
    if not _is_valid_radius(value):
        raise StreamlitValueError(key, _RADIUS_FORMAT_VALUES)


def _is_valid_radius(value: str) -> bool:
    """Return whether ``value`` is a radius literal or a non-negative ``px``/``rem`` size.

    Rejects bare numbers, unlike ``config.toml``.
    """
    processed = value.strip().lower()
    if processed in _RADIUS_LITERALS:
        return True
    match = _RADIUS_SIZE_RE.fullmatch(processed)
    return match is not None and math.isfinite(float(match.group("number")))
