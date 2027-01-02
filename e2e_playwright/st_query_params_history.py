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


def history_page() -> None:
    st.checkbox("Toggle this")
    st.query_params["number"] = "1"
    if st.button("Set extra param"):
        st.query_params["extra"] = "yes"
    st.markdown(str(st.query_params))


def query_params_page() -> None:
    number = st.radio(
        "Number",
        options=["1", "3", "5"],
        index=0,
        key="number",
        bind="query-params",
        horizontal=True,
    )
    st.markdown(f"Selected: {number}")

    # A filter shown as locked. A link cannot set it: it accepts no client input.
    locked = st.selectbox(
        "Locked filter",
        options=["a", "b", "c"],
        key="locked",
        bind="query-params",
        disabled=True,
    )
    st.markdown(f"Locked: {locked}")

    if st.button("Increment Query Param"):
        value = int(st.query_params.get("value", "0"))
        st.query_params["value"] = str(value + 1)

    st.markdown(f"Query params: {dict(st.query_params)}")

    # Calls st.switch_page from a callback while the URL holds the bound
    # "number" value.
    st.button("Switch to History", on_click=st.switch_page, args=(history,))

    # Links to this page. A click updates the URL query params without leaving the page.
    st.page_link(bound_page, label="Show A", query_params={"view": "a"})
    st.page_link(bound_page, label="Show B", query_params={"view": "b"})
    st.page_link(bound_page, label="Clear params")

    # Links that set bound widgets: the page's own one, then the main script's.
    st.page_link(bound_page, label="Number 5", query_params={"number": "5"})
    st.page_link(bound_page, label="EU region", query_params={"region": "EU"})
    st.page_link(bound_page, label="Default region", query_params={"region": "All"})
    st.page_link(history, label="EU on other page", query_params={"region": "EU"})


# Bound in the main script, so the param is shared by all pages.
st.sidebar.radio("Region", options=["All", "EU"], key="region", bind="query-params")

history = st.Page(history_page, title="History", default=True)
bound_page = st.Page(query_params_page, title="Query Params", url_path="query-params")
st.navigation([history, bound_page]).run()
