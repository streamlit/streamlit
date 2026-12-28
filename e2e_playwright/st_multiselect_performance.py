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

import streamlit as st

OPTION_COUNT = 20_000


def _options(prefix: str) -> list[str]:
    return [f"{prefix}-{index:05d}" for index in range(OPTION_COUNT)]


st.multiselect("Filter 0", _options("a"))
st.multiselect("Filter 1", _options("b"))
st.multiselect("Filter 2", _options("c"))
