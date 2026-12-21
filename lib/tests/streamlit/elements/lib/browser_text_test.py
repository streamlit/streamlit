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

"""Unit tests for counting and trimming text as the browser does."""

from __future__ import annotations

from typing import Final

import pytest

from streamlit.elements.lib import browser_text
from streamlit.runtime.state.widget_checks import Violation


@pytest.mark.parametrize(
    ("text", "max_chars", "fits"),
    [
        ("abc", 3, True),
        ("abcd", 3, False),
        # An emoji is two UTF-16 code units, as the browser counts it.
        ("😀", 1, False),
        ("😀", 2, True),
        ("😀😀", 3, False),
        ("é", 1, True),
        # 0 and None mean no limit, as in the browser.
        ("x" * 100, 0, True),
        ("x" * 100, None, True),
        ("", 1, True),
    ],
)
def test_text_length(text: str, max_chars: int | None, fits: bool) -> None:
    """max_chars counts UTF-16 code units."""
    result = browser_text.text_length(text, max_chars)
    if fits:
        assert result is None
    else:
        assert result == Violation("too_long", {"max_chars": max_chars})


# Strings and their length in UTF-16 code units, which the browser counts as
# `value.length` and the server as `utf16_length`. The frontend's parity tables
# check the same strings: `MAX_CHARS_PARITY` in
# frontend/lib/src/hooks/useOnInputChange.test.ts and
# frontend/lib/src/components/widgets/ChatInput/ChatInput.test.tsx. Change all
# three together.
_MAX_CHARS_PARITY: Final = [
    pytest.param("abcde", 5, id="ascii"),
    # 漢字のテスト, in the Basic Multilingual Plane.
    pytest.param("\u6f22\u5b57\u306e\u30c6\u30b9\u30c8", 6, id="cjk"),
    # Three grinning faces, each a surrogate pair.
    pytest.param("\U0001f600\U0001f600\U0001f600", 6, id="astral_emoji"),
    # "e" and a combining acute accent, twice.
    pytest.param("e\u0301e\u0301", 4, id="combining_marks"),
    # A family: woman, zero-width joiner, woman, zero-width joiner, girl.
    pytest.param("\U0001f469\u200d\U0001f469\u200d\U0001f467", 8, id="zwj_sequence"),
    # The German flag, two regional indicator symbols.
    pytest.param("\U0001f1e9\U0001f1ea", 4, id="flag"),
    pytest.param("a\nb\nc", 5, id="line_breaks"),
    pytest.param("a\U0001f600e\u0301\n\u6f22", 7, id="mixed"),
]


@pytest.mark.parametrize(("text", "units"), _MAX_CHARS_PARITY)
def test_max_chars_counts_as_the_browser_does(text: str, units: int) -> None:
    """Text of exactly max_chars UTF-16 code units passes, and one unit more does not.

    A link's text past the limit is cut without splitting a character.
    """
    assert browser_text.utf16_length(text) == units
    assert browser_text.text_length(text, units) is None
    assert browser_text.text_length(text, units - 1) == Violation(
        "too_long", {"max_chars": units - 1}
    )
    assert browser_text.truncate_utf16(text, units) == text
    cut = browser_text.truncate_utf16(text, units - 1)
    assert text.startswith(cut)
    assert browser_text.text_length(cut, units - 1) is None
    # Only a character that does not fit is left out.
    assert browser_text.utf16_length(cut) >= units - 2


def test_utf16_length_counts_astral_characters_twice() -> None:
    """A character outside the Basic Multilingual Plane counts as two units."""
    assert browser_text.utf16_length("a😀é") == 4
    assert browser_text.utf16_length("") == 0


@pytest.mark.parametrize(
    ("text", "max_chars", "expected"),
    [
        ("abcd", 3, "abc"),
        ("abc", 3, "abc"),
        # The emoji does not fit in what is left, so it is left out whole.
        ("a😀b", 2, "a"),
        ("a😀b", 3, "a😀"),
        ("😀😀", 3, "😀"),
        # Short in code points, but past the limit in UTF-16 code units.
        ("😀😀😀", 4, "😀😀"),
    ],
)
def test_truncate_utf16_never_splits_a_character(
    text: str, max_chars: int, expected: str
) -> None:
    """Truncated text is valid text within max_chars."""
    truncated = browser_text.truncate_utf16(text, max_chars)

    assert truncated == expected
    assert browser_text.utf16_length(truncated) <= max_chars


@pytest.mark.parametrize("max_chars", [0, None])
def test_truncate_utf16_reads_zero_or_none_as_no_limit(max_chars: int | None) -> None:
    """0 and None mean no limit, as in the browser, so nothing is cut."""
    assert browser_text.truncate_utf16("a😀" * 100, max_chars) == "a😀" * 100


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
