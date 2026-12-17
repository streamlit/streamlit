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

import threading
import time
import uuid

import streamlit as st
from streamlit import runtime

# A token per session keeps each test's cache entries separate, since the
# cache outlives the browser sessions the tests open.
if "token" not in st.session_state:
    st.session_state.token = uuid.uuid4().hex
token = st.session_state.token


@st.cache_data(show_spinner=False)
def load_details(token: str) -> str:  # noqa: ARG001
    return threading.current_thread().name


@st.cache_data(show_spinner="Loading report...")
def load_report(token: str) -> str:  # noqa: ARG001
    time.sleep(3)
    return threading.current_thread().name


overview, details = st.tabs(["Overview", "Details"], on_change="rerun")
if overview.open:
    with overview:
        st.write("Overview content")
        # prefetch() raises outside a script run, such as in bare execution.
        if runtime.exists():
            load_details.prefetch(token)
if details.open:
    with details:
        st.text(f"Details loaded by {load_details(token)}")

summary, report = st.tabs(["Summary", "Report"], on_change="rerun")
if summary.open:
    with summary:
        st.write("Summary content")
        if runtime.exists():
            load_report.prefetch(token)
if report.open:
    with report:
        st.text(f"Report loaded by {load_report(token)}")
