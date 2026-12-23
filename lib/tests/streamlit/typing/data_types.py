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

"""Type tests for ``st.data``."""

from __future__ import annotations

from typing import TYPE_CHECKING, assert_type

if TYPE_CHECKING:
    import streamlit as st

    def current_version() -> int:
        return 1

    @st.data(
        freshness=current_version,
        poll="1m",
        reruns=["latest-data"],
    )
    @st.cache_data(ttl="1d")
    def cached_data_node(value: int) -> str:
        return str(value)

    assert_type(cached_data_node(1), str)
    assert_type(cached_data_node.clear(), None)
    assert_type(cached_data_node.clear(1), None)

    @st.data(freshness="db.schema.table")
    @st.cache_data
    def snowflake_data_node() -> bool:
        return True

    assert_type(snowflake_data_node(), bool)

    @st.data(freshness=["db.schema.first", "db.schema.second"])
    def session_data_node(value: str) -> int:
        return len(value)

    assert_type(session_data_node("value"), int)
    assert_type(session_data_node.clear(), None)

    @st.data
    async def async_data_node() -> bool:
        return True

    async def check_async_data_node() -> None:
        assert_type(await async_data_node(), bool)
