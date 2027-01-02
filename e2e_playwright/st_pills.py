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

import time
from typing import Literal

import streamlit as st

# Regression test for gh-12067: Pills at the start of the app should not wrap
# The bug only reproduces when pills are among the first elements rendered
st.pills("Regression test 3", ["1", "2", "3"], key="regression_3")

st.header("Pills - standard")

pills_options = [
    "🧰 General widgets",
    "📊 Charts",
    "🌇 Images",
    "🎥 Video",
    "📝 Text",
    "🗺️ Maps & geospatial",
    "🧮 Dataframes & tables",
    "🧬 Molecules & genes",
    "🪢 Graphs",
    "🧊 3D",
    "✏️ Code & editors",
    "📃 Page navigation",
    "🔐 Authentication",
    "🎨 Style & layout",
    "🛠️ Developer tools",
    "🏗️ App builders",
    "🔌 Integrations with other tools",
    "📦 Collections of components",
    "📦 Very very long text" * 21,  # pill with very long text
]
s1 = st.pills(
    "Select some options",
    pills_options,
    key="pills",
    selection_mode="multi",
    help="This is for choosing options",
)
st.write(f"Multi selection: {s1}")


st.header("Pills - starting with icons")
option_to_icon_map = {
    0: ":material/add:",
    1: ":material/zoom_in:",
    2: ":material/zoom_out:",
    3: ":material/zoom_out_map:",
}
s2 = st.pills(
    "Select a single option",
    options=[0, 1, 2, 3],
    format_func=lambda option: option_to_icon_map[option],
    key="icon_only_pills",
    selection_mode="single",
)
st.write(f"Single selection: {s2}")


st.header("Pills - on_change callback")
st.pills(
    "Elements (label collapsed)",
    ["Water", "Fire", "Earth", "Air"],
    key="pills_on_change",
    on_change=lambda: st.write(
        f"on_change selection: {st.session_state.pills_on_change}"
    ),
    label_visibility="collapsed",
)


st.header("Pills - disabled")
s3 = st.pills(
    "Elements",
    ["Water", "Fire", "Earth", "Air"],
    key="pills_disabled",
    disabled=True,
)
st.write("pills-disabled:", str(s3))


st.header("Pills in form")
with st.form(key="my_form", clear_on_submit=True):
    # Required, so test_pills_work_in_forms checks that the server accepts the
    # empty selection the form clears to.
    st.pills(
        "Elements  (label hidden)",
        ["Water", "Fire", "Earth", "Air"],
        key="pills_in_form",
        label_visibility="hidden",
        required=True,
    )
    st.form_submit_button("Submit")

st.write(
    "pills-in-form:",
    str(st.session_state.pills_in_form)
    if "pills_in_form" in st.session_state
    else None,
)

st.header("Pills in fragment")


@st.fragment
def test_fragment():
    s5 = st.pills(
        "Elements", ["Water", "Fire", "Earth", "Air"], key="pills_in_fragment"
    )
    st.write("pills-in-fragment:", str(s5))


test_fragment()


st.header("Pills - unmount")
if st.button("Create some elements to unmount component"):
    for _ in range(3):
        # The sleep lets the browser render each element on its own, so the
        # component below is displaced (and kept mounted) before it is re-emitted.
        time.sleep(1)
        st.write("Another element")

s6 = st.pills("Elements", ["Water", "Fire", "Earth", "Air"], key="pills_after_sleep")
st.write("pills-after-sleep:", str(s6))


st.header("Pills - width examples")
st.pills(
    "Pills with content width (default)",
    ["Option 1", "Option 2", "Option 3"],
    width="content",
    key="pills_content_width",
)

st.pills(
    "Pills with stretch width",
    ["Option 1", "Option 2", "Option 3"],
    width="stretch",
    key="pills_stretch_width",
)

st.pills(
    "Pills with 300px width",
    ["Option 1", "Option 2", "Option 3", "Option 4", "Option 5"],
    width=300,
    key="pills_300px_width",
)

st.header("Pills - disabled and selected")
s10 = st.pills(
    "Elements",
    ["Water", "Fire", "Earth", "Air"],
    key="pills_disabled-selected",
    default="Water",
    disabled=True,
)
st.write("pills-disabled-selected:", str(s10))


if "runs" not in st.session_state:
    st.session_state.runs = 0
st.session_state.runs += 1
st.write("Runs:", st.session_state.runs)

if st.checkbox("Set default values", value=False):
    st.session_state.default_pills = ["🧰 General widgets", "🎥 Video"]
else:
    st.session_state.default_pills = []

default = st.session_state.default_pills

# The test will only work if this doesn't use a user-specified key:
val = st.pills(
    "Pills with default options",
    [
        "🧰 General widgets",
        "📊 Charts",
        "🌇 Images",
        "🎥 Video",
        "📝 Text",
    ],
    selection_mode="multi",
    default=st.session_state.default_pills,
)
st.write("Pills with default options:", str(val))

st.markdown("Pills - dynamic props:")

if st.toggle("Update pills props"):
    dyn_val = st.pills(
        "Updated dynamic pills",
        key="dynamic_pills_with_key",
        help="updated help",
        width=300,
        default="papaya",
        on_change=lambda a, param: print(
            f"Updated pills - callback triggered: {a} {param}"
        ),
        args=("Updated pills arg",),
        kwargs={"param": "updated kwarg param"},
        # "mango" exists in both lists at different indices for testing preservation
        # mango is at index 0 here, default is index 1 (papaya)
        options=["mango", "papaya", "grape", "apple"],
        selection_mode="single",
        # format_func can be changed dynamically. When the *same* raw options are
        # kept and only the display labels change, the selection falls back to the
        # default (not deselected entirely). When options change AND format_func
        # produces a label that no longer matches the old selection, the same
        # fallback-to-default behaviour applies.
        format_func=lambda x: x.capitalize(),
    )
    st.write("Updated pills value:", dyn_val)
else:
    dyn_val = st.pills(
        "Initial dynamic pills",
        key="dynamic_pills_with_key",
        help="initial help",
        width="content",
        default="apple",
        on_change=lambda a, param: print(
            f"Initial pills - callback triggered: {a} {param}"
        ),
        args=("Initial pills arg",),
        kwargs={"param": "initial kwarg param"},
        # "mango" exists in both lists at different indices for testing preservation
        # mango is at index 2 here, default is index 0 (apple)
        options=["apple", "banana", "mango", "orange"],
        selection_mode="single",
        format_func=lambda x: x.capitalize(),
    )
    st.write("Initial pills value:", dyn_val)

# --- Bound pills widgets (query-params) ---

st.header("Pills - bound to query params")

bound_single = st.pills(
    "Bound single pills",
    ["cat", "dog", "bird"],
    key="bound_pills",
    bind="query-params",
)
st.text(f"bound_pills: {bound_single}")

bound_single_default = st.pills(
    "Bound single pills with default",
    ["Red", "Green", "Blue"],
    default="Red",
    key="bound_pills_default",
    bind="query-params",
)
st.text(f"bound_pills_default: {bound_single_default}")

bound_single_fmt = st.pills(
    "Bound single pills with format_func",
    ["cat", "dog", "bird"],
    format_func=str.upper,
    key="bound_pills_fmt",
    bind="query-params",
)
st.text(f"bound_pills_fmt: {bound_single_fmt}")

bound_multi = st.pills(
    "Bound multi pills",
    ["Red", "Green", "Blue", "Yellow"],
    selection_mode="multi",
    key="bound_pills_multi",
    bind="query-params",
)
st.text(f"bound_pills_multi: {bound_multi}")

bound_multi_default = st.pills(
    "Bound multi pills with default",
    ["Red", "Green", "Blue", "Yellow"],
    selection_mode="multi",
    default=["Red", "Green"],
    key="bound_pills_multi_default",
    bind="query-params",
)
st.text(f"bound_pills_multi_default: {bound_multi_default}")


# --- Required parameter tests ---

st.header("Pills - required parameter")

required_with_default = st.pills(
    "Required pills with default",
    ["Option A", "Option B", "Option C"],
    default="Option A",
    required=True,
    key="pills_required_with_default",
)
st.text(f"required_with_default: {required_with_default}")

required_without_default = st.pills(
    "Required pills without default",
    ["Option X", "Option Y", "Option Z"],
    required=True,
    key="pills_required_without_default",
)
st.text(f"required_without_default: {required_without_default}")

not_required = st.pills(
    "Not required pills",
    ["Choice 1", "Choice 2", "Choice 3"],
    default="Choice 1",
    required=False,
    key="pills_not_required",
)
st.text(f"not_required: {not_required}")

# --- Dynamic format_func (gh-15493 regression) ---
# Regression test: changing format_func (e.g. a language switch) with the same
# raw options must NOT trigger the on_change callback and must keep the pill
# visually selected at the correct (translated) label.

st.header("Pills - dynamic format_func")

_fmt_map = {
    "en": {"A": "apple", "B": "orange"},
    "es": {"A": "manzana", "B": "naranja"},
}
_lang = st.session_state.get("dynamic_fmt_lang", "en")
_fmt = _fmt_map[_lang]

if "dynamic_fmt_callback_count" not in st.session_state:
    st.session_state["dynamic_fmt_callback_count"] = 0


def _on_dynamic_fmt_change() -> None:
    st.session_state["dynamic_fmt_callback_count"] += 1
    st.session_state["dynamic_fmt_last_value"] = st.session_state["dynamic_fmt_pills"]


dynamic_fmt_val = st.pills(
    "Dynamic format_func pills",
    options=["A", "B"],
    format_func=lambda x: _fmt[x],
    default="A",
    key="dynamic_fmt_pills",
    on_change=_on_dynamic_fmt_change,
)
st.text(f"dynamic_fmt_pills value: {dynamic_fmt_val}")
st.text(f"dynamic_fmt_callback_count: {st.session_state['dynamic_fmt_callback_count']}")
st.text(
    f"dynamic_fmt_last_value: {st.session_state.get('dynamic_fmt_last_value', 'none')}"
)

if st.button("Switch to ES", key="switch_to_es_btn"):
    st.session_state["dynamic_fmt_lang"] = "es"
    st.rerun()

# --- Interdependent pills with dynamic format_func (gh-16269) ---
# Regression test: when a parent pill's selection is cleared, the child pill's
# format_func output (a record count embedded in the label) changes for the
# still-selected option. The child must stay visually selected at its new label
# instead of silently deselecting, and its return value must be preserved.

st.header("Pills - interdependent format_func")

# Both the child option set and the per-option counts depend on whether the
# parent filter is active, mirroring the original repro where a dataframe is
# filtered by the parent selection: with the parent active fewer rows remain,
# so the option list shrinks and the counts drop. This exercises the case where
# a still-selected option ("D") keeps its value across both a label change and a
# change to the surrounding options list.
if st.session_state.get("idf_parent"):
    _idf_counts = {"D": 1, "E": 1}
else:
    _idf_counts = {"D": 3, "E": 2, "F": 4}

st.pills("idf parent", options=["A", "B"], key="idf_parent")
idf_child_val = st.pills(
    "idf child",
    options=list(_idf_counts),
    format_func=lambda x: f"{x} ({_idf_counts[x]})",
    key="idf_child",
)
st.text(f"idf_child value: {idf_child_val}")

# --- Wrap parameter ---

st.header("Pills - wrap")

_WRAP_OPTIONS = [
    "Today",
    "7 days",
    "30 days",
    "Quarter",
    "Year",
    "All time",
    "Custom range",
    "Last 90 days",
    "Last 180 days",
    "Year to date",
    "Previous year",
    "Lifetime",
]

st.pills(
    "Wrap false scroll",
    _WRAP_OPTIONS,
    wrap=False,
    width=280,
    key="pills_wrap_false",
)

st.pills(
    "Wrap true multi-row",
    _WRAP_OPTIONS,
    wrap=True,
    width=280,
    key="pills_wrap_true",
)

st.pills(
    "Wrap auto vertical",
    _WRAP_OPTIONS,
    width=280,
    key="pills_wrap_auto_vertical",
)

with st.container(horizontal=True, width=320, key="pills_wrap_auto_horizontal"):
    st.pills(
        "Wrap auto horizontal",
        _WRAP_OPTIONS,
        key="pills_wrap_auto_h",
    )

st.pills(
    "Wrap false selected into view",
    _WRAP_OPTIONS,
    default="Lifetime",
    wrap=False,
    width=280,
    key="pills_wrap_selected_into_view",
)

with st.container(width=280, key="pills_wrap_stretch_container"):
    st.pills(
        "Wrap false stretch",
        _WRAP_OPTIONS,
        wrap=False,
        width="stretch",
        key="pills_wrap_false_stretch",
    )

_wrap_toggle = st.toggle("Enable wrap", value=False, key="pills_wrap_toggle")
_wrap_val = st.pills(
    "Wrap toggle preserves selection",
    ["Alpha", "Beta", "Gamma"],
    default="Beta",
    wrap=_wrap_toggle,
    key="pills_wrap_preserve",
)
st.text(f"pills_wrap_preserve: {_wrap_val}")

# --- on_change="ignore" pills ---
# Reuses the script-run counter above ("Runs:").

ignore_single = st.pills(
    "Ignore change pills",
    ["alpha", "beta", "gamma"],
    key="ignore_pills",
    on_change="ignore",
    bind="query-params",
)
st.text(f"ignore_pills: {ignore_single}")

ignore_multi = st.pills(
    "Ignore change multi pills",
    ["Red", "Green", "Blue"],
    selection_mode="multi",
    key="ignore_pills_multi",
    on_change="ignore",
    bind="query-params",
)
st.text(f"ignore_pills_multi: {ignore_multi}")

if st.button("Apply ignore pills", key="apply_ignore_pills"):
    st.text(f"Applied ignore pills: {ignore_single}")
    st.text(f"Applied ignore multi pills: {ignore_multi}")

# Render all sizes in one row so a single snapshot compares their dimensions.
SIZES: list[Literal["small", "medium", "large"]] = ["small", "medium", "large"]
with st.container(horizontal=True, key="pills_sizes"):
    for size in SIZES:
        st.pills(
            f"{size} pills",
            [size, "Other"],
            default=size,
            size=size,
            label_visibility="collapsed",
            key=f"pills_size_{size}",
        )

# Compact groups with text, an icon only, and a multi selection share one
# centered row, so any difference in their wrapper heights shows up as
# misalignment.
with st.container(horizontal=True, vertical_alignment="center", key="compact_row"):
    st.pills(
        "Compact text",
        ["Alpha", "Beta"],
        size="small",
        label_visibility="collapsed",
        key="compact_text",
    )
    st.pills(
        "Compact icon",
        [":material/star:", ":material/home:"],
        size="small",
        label_visibility="collapsed",
        key="compact_icon",
    )
    st.pills(
        "Compact multi",
        ["Alpha", "Beta"],
        selection_mode="multi",
        default=["Alpha"],
        size="small",
        label_visibility="collapsed",
        key="compact_multi",
    )

# A fixed-width compact group whose option label is too long to fit.
st.pills(
    "Compact long label",
    ["A long option label that is too wide for the available space"],
    size="small",
    width=150,
    label_visibility="collapsed",
    key="compact_long_label",
)


# --- Icon labels the browser rewrites before sending, plus a no-icon control ---

_icon_labels = {"fire": "🔥 Fire ", "hot": "🔥- Hot", "ice": " Ice"}
icon_label_pills = st.pills(
    "Icon label pills",
    ["fire", "hot", "ice"],
    format_func=lambda option: _icon_labels[option],
    key="icon_label_pills",
)
st.text(f"icon_label_pills: {icon_label_pills}")
