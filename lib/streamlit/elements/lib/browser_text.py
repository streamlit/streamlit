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

"""Text as the browser trims it.

The browser trims text with JavaScript's ``trim()`` before it checks
``required``. ``st.text_input`` and ``st.text_area`` trim the same way on the
server, so they never refuse text the browser accepts.
"""

from __future__ import annotations

from typing import Final

# The characters JavaScript's `String.prototype.trim()` removes. Python's
# `str.strip()` also removes U+001C to U+001F and U+0085, which the browser
# keeps, and keeps U+FEFF, which the browser removes, so it would refuse text
# the browser accepts.
_ECMASCRIPT_WHITESPACE: Final = (
    "\t\n\v\f\r \u00a0\u1680"
    "\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a"
    "\u2028\u2029\u202f\u205f\u3000\ufeff"
)


def browser_trim(text: str) -> str:
    """Remove whitespace from both ends of text, as JavaScript's ``trim()`` does."""
    return text.strip(_ECMASCRIPT_WHITESPACE)
