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

"""Text as the browser counts it.

The browser counts ``max_chars`` in UTF-16 code units. The widgets that check
or cut text on the server, such as ``st.text_input`` and ``st.chat_input``,
count the same way, so they never refuse text the browser accepts.
"""

from __future__ import annotations

from types import MappingProxyType
from typing import TYPE_CHECKING

from streamlit.runtime.state import widget_checks

if TYPE_CHECKING:
    from streamlit.runtime.state.widget_checks import Violation


def utf16_length(text: str) -> int:
    """The length of ``text`` as a browser counts it, in UTF-16 code units.

    A character outside the Basic Multilingual Plane, such as most emoji,
    counts as two.
    """
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def text_length(text: str, max_chars: int | None) -> Violation | None:
    """Return ``too_long`` if ``text`` is longer than ``max_chars`` UTF-16 code units.

    ``0`` or ``None`` means no limit, as in the browser.
    """
    # A character takes one or two code units, so only text between those
    # bounds needs a count.
    if not max_chars or len(text) * 2 <= max_chars:
        return None
    if len(text) <= max_chars and utf16_length(text) <= max_chars:
        return None
    return widget_checks.Violation(
        "too_long", MappingProxyType({"max_chars": max_chars})
    )


def truncate_utf16(text: str, max_chars: int | None) -> str:
    """Cut text to at most ``max_chars`` UTF-16 code units, as a browser counts them.

    ``0`` or ``None`` means no limit, as in the browser. The cut keeps whole
    code points, so ``text_length`` accepts the result, but it can split an
    emoji made of several, such as a flag.
    """
    if not max_chars or text_length(text, max_chars) is None:
        return text
    units = 0
    for index, char in enumerate(text):
        units += 2 if ord(char) > 0xFFFF else 1
        if units > max_chars:
            return text[:index]
    return text  # pragma: no cover - the guard above returns text that fits
