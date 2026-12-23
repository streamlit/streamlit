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

from pathlib import Path
from uuid import uuid4

import streamlit as st

DATA_FILE = Path(__file__).with_name(
    f"st_data_freshness_value_{st.get_option('server.port')}.txt"
)
if not DATA_FILE.exists():
    DATA_FILE.write_text("initial", encoding="utf-8")


def current_version() -> str:
    return DATA_FILE.read_text(encoding="utf-8").strip()


@st.data(freshness=current_version, poll=0.1)
@st.cache_data
def load_full_app_data() -> str:
    return DATA_FILE.read_text(encoding="utf-8").strip()


@st.data(
    freshness=current_version,
    poll=0.1,
    reruns=["freshness-fragment"],
)
@st.cache_data
def load_fragment_data() -> str:
    return DATA_FILE.read_text(encoding="utf-8").strip()


mode = st.radio("Update scope", ["Full app", "Listed fragment"])
st.markdown(f"Data file: `{DATA_FILE}`")
st.markdown(f"App run: `{uuid4()}`")

if mode == "Full app":
    st.markdown(f"Full app data: `{load_full_app_data()}`")
else:

    @st.fragment(key="freshness-fragment")
    def freshness_fragment() -> None:
        st.markdown(f"Fragment run: `{uuid4()}`")
        st.markdown(f"Fragment data: `{load_fragment_data()}`")

    freshness_fragment()
