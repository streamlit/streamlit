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


import streamlit as st

for i in range(40):
    st.button(f"Button {i}")

# `?layout=bottom` places the chat input in `st.bottom`; otherwise Streamlit
# positions it at the bottom automatically.
if st.query_params.get("layout") == "bottom":
    with st.bottom:
        st.chat_input("Say something")
else:
    st.chat_input("Say something")
