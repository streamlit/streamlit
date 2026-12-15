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


@st.dialog("User Modal")
def open_user_dialog() -> None:
    st.write("Dialog body content")


@st.fragment(run_every=0.5)
def live_fragment() -> None:
    st.session_state["fragment_runs"] = st.session_state.get("fragment_runs", 0) + 1
    with st.container(key="fragment_counter"):
        st.write(f"Fragment runs: {st.session_state['fragment_runs']}")
    st.button("Trigger fragment", key="trigger_fragment")


def static_page_fn() -> None:
    st.session_state["static_runs"] = st.session_state.get("static_runs", 0) + 1
    st.title("Static Page")
    with st.container(key="static_counter"):
        st.write(f"Static runs: {st.session_state['static_runs']}")


def auto_page_fn() -> None:
    st.set_page_config(menu_items={"About": "Test about section"})

    st.session_state["page_runs"] = st.session_state.get("page_runs", 0) + 1

    mode = st.radio(
        "Auto-rerun mode",
        ["Off", "1s", "Preserved chrome", "3s"],
        key="mode",
    )

    if mode == "Off":
        st.set_page_config(run_every=None)
    elif mode == "1s":
        st.set_page_config(run_every=1)
    elif mode == "Preserved chrome":
        st.set_page_config(run_every="1s")
        # Omitting run_every in a subsequent call must preserve the 1s timer.
        st.set_page_config(page_title="Preserved Title")
    elif mode == "3s":
        st.set_page_config(run_every=3)

    with st.container(key="page_counter"):
        st.write(f"Page runs: {st.session_state['page_runs']}")

    if st.checkbox("Enable auto fragment", key="show_fragment"):
        live_fragment()

    if st.button("Open dialog"):
        open_user_dialog()

    if st.button("Switch to static page"):
        st.switch_page(static_page)


auto_page = st.Page(auto_page_fn, title="Auto Page", url_path="auto", default=True)
static_page = st.Page(static_page_fn, title="Static Page", url_path="static")

nav = st.navigation([auto_page, static_page])
nav.run()
