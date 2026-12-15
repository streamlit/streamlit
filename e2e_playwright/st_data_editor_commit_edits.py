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

import json
import time
from typing import TYPE_CHECKING, Any, Final

import pandas as pd

import streamlit as st

if TYPE_CHECKING:
    from streamlit.typing import DataEditorState

EMPTY_EDITOR_STATE: Final[dict[str, Any]] = {
    "edited_rows": {},
    "added_rows": [],
    "deleted_rows": [],
}


def _marker(test_id: str, text: str) -> None:
    st.markdown(
        f"<div data-testid='{test_id}'>{text}</div>",
        unsafe_allow_html=True,
    )


def _state_marker(test_id: str, key: str) -> None:
    state = st.session_state.get(key, EMPTY_EDITOR_STATE)
    _marker(test_id, json.dumps(state, sort_keys=True))


def _frame_summary(df: pd.DataFrame) -> str:
    rows = [
        ",".join(str(int(v)) if pd.notna(v) else "" for v in row)
        for row in df.itertuples(index=False, name=None)
    ]
    return f"{len(df)}|{'|'.join(rows)}"


if "main_runs" not in st.session_state:
    st.session_state.main_runs = 0
st.session_state.main_runs += 1
_marker("main-runs", str(st.session_state.main_runs))

# ---------------------------------------------------------------------------
# Section 1: Dynamic CRUD + reject-by-return
# ---------------------------------------------------------------------------
if "crud_df" not in st.session_state:
    st.session_state.crud_df = pd.DataFrame({"id": [101, 102], "qty": [10, 20]})
if "crud_next_id" not in st.session_state:
    st.session_state.crud_next_id = 103
if "crud_calls" not in st.session_state:
    st.session_state.crud_calls = 0
if "crud_deleted_ids" not in st.session_state:
    st.session_state.crud_deleted_ids = []


def _commit_crud(
    source_df: pd.DataFrame,
    edited_df: pd.DataFrame,
    edits: DataEditorState,
) -> pd.DataFrame:
    st.session_state.crud_calls += 1

    if (edited_df["qty"].fillna(0) < 0).any():
        st.toast("Rejected negative qty")
        return source_df

    for pos in edits.deleted_rows:
        st.session_state.crud_deleted_ids.append(int(source_df.iloc[pos]["id"]))

    committed = edited_df.reset_index(drop=True)
    for idx in range(len(committed)):
        if pd.isna(committed.loc[idx, "id"]):
            committed.loc[idx, "id"] = st.session_state.crud_next_id
            st.session_state.crud_next_id += 1
        if pd.isna(committed.loc[idx, "qty"]):
            committed.loc[idx, "qty"] = 0

    committed["id"] = committed["id"].astype("int64")
    committed["qty"] = committed["qty"].astype("int64")
    st.session_state.crud_df = committed
    return committed


crud_result = st.data_editor(
    st.session_state.crud_df,
    key="crud_editor",
    num_rows="dynamic",
    hide_index=True,
    width="content",
    disabled=["id"],
    column_config={
        "id": st.column_config.NumberColumn(width="small"),
        "qty": st.column_config.NumberColumn(width="small"),
    },
    commit_edits=_commit_crud,
)
_marker("crud-result", _frame_summary(crud_result))
_marker("crud-calls", str(st.session_state.crud_calls))
_marker("crud-deleted-ids", json.dumps(st.session_state.crud_deleted_ids))
_state_marker("crud-state", "crud_editor")

# ---------------------------------------------------------------------------
# Section 2: Exception & incompatible-schema preservation + recovery
# ---------------------------------------------------------------------------
if "fail_df" not in st.session_state:
    st.session_state.fail_df = pd.DataFrame({"amount": [10, 20]})
if "fail_calls" not in st.session_state:
    st.session_state.fail_calls = 0

if st.button("Unrelated rerun"):
    st.session_state.unrelated_clicks = st.session_state.get("unrelated_clicks", 0) + 1


def _commit_fail(
    _source_df: pd.DataFrame,
    edited_df: pd.DataFrame,
    _edits: DataEditorState,
) -> pd.DataFrame:
    st.session_state.fail_calls += 1
    first_val = int(edited_df["amount"].iloc[0])
    if first_val <= 0:
        raise ValueError("Amount must be positive")
    if first_val == 999:
        bad_df = edited_df.copy()
        bad_df["unexpected_col"] = 1
        return bad_df
    st.session_state.fail_df = edited_df
    return edited_df


fail_result = st.data_editor(
    st.session_state.fail_df,
    key="fail_editor",
    num_rows="fixed",
    hide_index=True,
    width="content",
    column_config={
        "amount": st.column_config.NumberColumn(width="small"),
    },
    commit_edits=_commit_fail,
)
_marker("fail-result", _frame_summary(fail_result))
_marker("fail-calls", str(st.session_state.fail_calls))
_state_marker("fail-state", "fail_editor")

# ---------------------------------------------------------------------------
# Section 3: Slow callback in-flight disabling (app-level)
# ---------------------------------------------------------------------------
if "slow_app_df" not in st.session_state:
    st.session_state.slow_app_df = pd.DataFrame({"val": [1, 2]})


def _commit_slow_app(
    _source_df: pd.DataFrame,
    edited_df: pd.DataFrame,
    _edits: DataEditorState,
) -> pd.DataFrame:
    time.sleep(1.0)
    committed = edited_df.reset_index(drop=True)
    committed["val"] = committed["val"].fillna(0).astype("int64")
    st.session_state.slow_app_df = committed
    return committed


slow_app_result = st.data_editor(
    st.session_state.slow_app_df,
    key="slow_app_editor",
    num_rows="dynamic",
    hide_index=True,
    width="content",
    column_config={"val": st.column_config.NumberColumn(width="small")},
    commit_edits=_commit_slow_app,
)
_marker("slow-app-result", _frame_summary(slow_app_result))
_state_marker("slow-app-state", "slow_app_editor")

# ---------------------------------------------------------------------------
# Section 4: Slow callback in-flight disabling (@st.fragment)
# ---------------------------------------------------------------------------
if "slow_frag_df" not in st.session_state:
    st.session_state.slow_frag_df = pd.DataFrame({"val": [5, 6]})


@st.fragment
def _slow_fragment() -> None:
    def _commit_slow_frag(
        _source_df: pd.DataFrame,
        edited_df: pd.DataFrame,
        _edits: DataEditorState,
    ) -> pd.DataFrame:
        time.sleep(1.0)
        st.session_state.slow_frag_df = edited_df
        return edited_df

    frag_result = st.data_editor(
        st.session_state.slow_frag_df,
        key="slow_frag_editor",
        num_rows="fixed",
        hide_index=True,
        width="content",
        column_config={"val": st.column_config.NumberColumn(width="small")},
        commit_edits=_commit_slow_frag,
    )
    _marker("slow-frag-result", _frame_summary(frag_result))
    _state_marker("slow-frag-state", "slow_frag_editor")


_slow_fragment()
