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

"""Unit tests for trimming text as the browser does."""

from __future__ import annotations

from typing import Final

import pytest

from streamlit.elements.lib import browser_text

# The characters JavaScript's `trim()` removes, from Node: every code point `c`
# with `String.fromCodePoint(c).trim() === ""`.
_BROWSER_WHITESPACE: Final = [
    0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x20, 0xA0, 0x1680, *range(0x2000, 0x200B),
    0x2028, 0x2029, 0x202F, 0x205F, 0x3000, 0xFEFF,
]  # fmt: skip


@pytest.mark.parametrize(
    ("text", "trimmed"),
    [
        (" a ", "a"),
        (" \t\n ", ""),
        ("".join(map(chr, _BROWSER_WHITESPACE)), ""),
        # Python's `strip()` removes these, but the browser keeps them.
        (chr(0x1C), chr(0x1C)),
        (chr(0x1F), chr(0x1F)),
        (chr(0x85), chr(0x85)),
        # The byte order mark, which the browser removes and `strip()` keeps.
        (chr(0xFEFF) + "a", "a"),
    ],
)
def test_browser_trim(text: str, trimmed: str) -> None:
    """Only what JavaScript's `trim()` removes is removed."""
    assert browser_text.browser_trim(text) == trimmed


def test_whitespace_matches_the_browser_trim() -> None:
    """The whitespace set is exactly what the browser's `trim()` removes."""
    assert sorted(map(ord, browser_text._ECMASCRIPT_WHITESPACE)) == sorted(
        _BROWSER_WHITESPACE
    )
