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
from streamlit import runtime

# st.stop() in a widget callback skips the rerun, so the page stays as it is.
st.session_state.app_runs = st.session_state.get("app_runs", 0) + 1
st.write(f"App runs: {st.session_state.app_runs}")
st.write(f"Clicks: {st.session_state.get('clicks', 0)}")


def count_and_stop() -> None:
    st.session_state.clicks = st.session_state.get("clicks", 0) + 1
    st.stop()


@st.dialog("Dialog without rerun")
def stop_dialog() -> None:
    st.write("Opened without a rerun")


def open_dialog_and_stop() -> None:
    stop_dialog()
    st.stop()


st.button("Count without rerun", on_click=count_and_stop)
st.button("Open dialog without rerun", on_click=open_dialog_and_stop)
st.button("Refresh")


def fill_fragment_status_and_stop() -> None:
    with st.session_state.fragment_status.container():
        st.write("Filled without rerun")
    st.stop()


@st.fragment
def stop_fragment() -> None:
    st.write("Fragment content")
    # A placeholder that the fragment's stopping callback fills.
    st.session_state.fragment_status = st.empty()
    st.button("Fill fragment without rerun", on_click=fill_fragment_status_and_stop)


stop_fragment()

st.text("Text before stop")

# Since st.stop() throws an intentional exception, we want this to run
# only in streamlit
if runtime.exists():
    st.stop()

st.text("Text after stop")
