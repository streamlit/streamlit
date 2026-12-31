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
    """Check text against a widget's ``max_chars``, counted as a browser counts it.

    Parameters
    ----------
    text : str
        The text the client sent.
    max_chars : int or None
        The most UTF-16 code units the widget takes. ``0`` or ``None`` means
        no limit, as in the browser.

    Returns
    -------
    Violation or None
        ``too_long`` with ``max_chars``, or ``None``.
    """
    # No character takes more than two code units, so short text needs no count.
    if not max_chars or len(text) * 2 <= max_chars:
        return None
    if utf16_length(text) <= max_chars:
        return None
    return widget_checks.Violation(
        "too_long", MappingProxyType({"max_chars": max_chars})
    )


def truncate_utf16(text: str, max_chars: int | None) -> str:
    """Cut text to at most ``max_chars`` UTF-16 code units, as a browser counts them.

    ``0`` or ``None`` means no limit, as in the browser. Text within the limit
    is returned as is, after the length check ``text_length`` makes, so most
    calls cost one comparison. A character is never split, so the result is
    valid text that ``text_length`` accepts.
    """
    if not max_chars or text_length(text, max_chars) is None:
        return text
    units = 0
    for index, char in enumerate(text):
        units += 2 if ord(char) > 0xFFFF else 1
        if units > max_chars:
            return text[:index]
    return text
