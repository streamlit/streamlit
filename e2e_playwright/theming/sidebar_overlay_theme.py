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

import datetime as dt

import streamlit as st

st.write("Main area text")

with st.sidebar:
    with st.popover("Sidebar popover"):
        st.markdown("Markdown inside the sidebar popover")
    st.menu_button("Sidebar menu", ["Alpha option", "Beta option"])
    st.date_input("Sidebar date", dt.date(2026, 12, 22))
