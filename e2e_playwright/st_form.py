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

from datetime import date, time
from typing import Literal

import streamlit as st

# Tests all widgets, sans file_uploader, color picker, camera input and data editor,
# inside a form. These widgets are a lot more complicated to test, and
# are tested separately within the e2e tests for those components.
with st.form("form_1"):
    checkbox = st.checkbox("Checkbox", False)
    date_input = st.date_input("Date Input", date(2019, 7, 6))
    multiselect = st.multiselect("Multiselect", ["foo", "bar"], default=["foo"])
    number_input = st.number_input("Number Input")
    radio = st.radio("Radio", ["foo", "bar", "baz"])
    selectbox = st.selectbox("Selectbox", ["foo", "bar", "baz"])
    select_slider = st.select_slider("Select Slider", ["foo", "bar", "baz"])
    slider = st.slider("Slider")
    text_area = st.text_area("Text Area", value="foo")
    text_input = st.text_input("Text Input", value="foo")
    time_input = st.time_input("Time Input", time(8, 45))
    toggle_input = st.toggle("Toggle Input", value=False)
    st.form_submit_button("Submit", key="submit_button_form_1")
    shortcut_submit_clicked = st.form_submit_button(
        "Submit with shortcut",
        key="shortcut_submit_button",
        shortcut="Ctrl+Alt+S",
    )

st.write("Checkbox:", checkbox)
st.write("Date Input:", date_input)
st.write("Multiselect:", ", ".join(multiselect))
st.write("Number Input:", number_input)
st.write("Radio:", radio)
st.write("Selectbox:", selectbox)
st.write("Select Slider:", select_slider)
st.write("Slider:", slider)
st.write("Text Area:", text_area)
st.write("Text Input:", text_input)
st.write("Time Input:", time_input)
st.write("Toggle Input:", toggle_input)
st.write("Submit button session state:", st.session_state.get("submit_button_form_1"))

if shortcut_submit_clicked:
    st.write("Shortcut form submitted!")

with st.form("form_2"):
    st.write("Inside form 2")
    st.text_input("Form 2 - Text Input")
    col1, col2 = st.columns(2)
    col1.form_submit_button(
        "Form 2 - Submit (width=stretch, help)",
        width="stretch",
        help="Submit by clicking",
    )
    col2.form_submit_button("Form 2 - Submit 2 (width=stretch)", width="stretch")


with st.form("form_3", border=False):
    st.write("Inside form 3 (border=False)")
    st.text_input("Form 3 - Text Input")
    st.form_submit_button(
        "Form 3 - Submit (width=stretch)",
        width="stretch",
    )

with st.form("form_4"):
    st.write("Inside form 4 - emoji icon")
    st.text_input("Form 4 - Text Input")
    st.form_submit_button(
        "Form 4 - Submit with emoji icon",
        width="stretch",
        icon="🔍",
    )

with st.form("form_5"):
    st.write("Inside form 5 - material icon")
    st.text_input("Form 5 - Text Input")
    st.form_submit_button(
        "Form 5 - Submit with material icon",
        width="stretch",
        icon=":material/key:",
    )

with st.form("form_6"):
    st.write("Inside form 6 - Submit on Enter")
    st.text_input("Form 6 - Text Input")
    submitted_6 = st.form_submit_button(
        "Form 6 - First Submit",
        width="stretch",
    )
    submitted_6b = st.form_submit_button(
        "Form 6 - Second Submit",
        disabled=True,
        width="stretch",
    )
    if submitted_6 or submitted_6b:
        st.write("Form submitted")

with st.form("form_7"):
    st.write("Inside form 7")
    st.text_input("Form 7 - Text Input")
    submitted_7 = st.form_submit_button(
        "Form 7 - Disables Submit on Enter",
        width="stretch",
        disabled=True,
    )
    submitted_7b = st.form_submit_button(
        "Form 7 - Second Submit",
        width="stretch",
    )
    if submitted_7 or submitted_7b:
        st.write("Form submitted")

with st.form("form_8", enter_to_submit=False):
    st.write("Inside form 8")
    st.number_input("Form 8 - Number Input", 0, 100, step=1)
    submitted_8 = st.form_submit_button(
        "Form 8 - Submit",
        width="stretch",
    )
    if submitted_8:
        st.write("Form submitted")

with st.form("form_9", enter_to_submit=False):
    st.write("Inside form 9")
    st.number_input("Form 9 - Number Input", 0, 100, step=1)
    submitted_9 = st.form_submit_button(
        "Form 9 - Submit",
        type="primary",
        width="stretch",
    )
    if submitted_9:
        st.write("Form submitted")

with st.form("form_10"):
    st.write("Inside form 10")
    st.number_input("Form 10 - Number Input", 0, 100, step=1)
    submitted_10 = st.form_submit_button(
        "Form 10 - Submit",
        type="tertiary",
        width="stretch",
    )
    if submitted_10:
        st.write("Form submitted")

with st.form("form_11"):
    st.write("Inside form 11")
    st.text_input("Form 11 - Text Input")
    submitted_11 = st.form_submit_button(
        "Form 11 - Submit",
        help="Submit by clicking",
    )
    if submitted_11:
        st.write("Form submitted")

with st.form("form_12", width=300):
    st.write("Inside form 12")
    st.write("Form width: 300px")
    st.text_input("Form 12 - Text Input")
    submitted_12 = st.form_submit_button(
        "Form 12 - Submit",
        help="Submit by clicking",
    )
    if submitted_12:
        st.write("Form submitted")

with st.form("form_13", width="content"):
    st.write("Inside form 13")
    st.write("Form width: content")
    st.text_input("Form 13 - Text Input")
    submitted_13 = st.form_submit_button(
        "Form 13 - Submit",
        help="Submit by clicking",
    )
    if submitted_13:
        st.write("Form submitted")

with st.form("form_14", width="stretch"):
    st.write("Inside form 14")
    st.write("Form width: stretch")
    st.text_input("Form 14 - Text Input")
    submitted_14 = st.form_submit_button(
        "Form 14 - Submit",
        help="Submit by clicking",
    )
    if submitted_14:
        st.write("Form submitted")

with st.form("form_15", height=100):
    st.write("Inside form 15")
    st.write("Form height: 100px")
    st.text_input("Form 15 - Text Input")
    submitted_15 = st.form_submit_button(
        "Form 15 - Submit",
        help="Submit by clicking",
    )
    if submitted_15:
        st.write("Form submitted")

with st.form("form_16", height="content"):
    st.write("Inside form 16")
    st.write("Form height: content")
    st.text_input("Form 16 - Text Input")
    submitted_16 = st.form_submit_button(
        "Form 16 - Submit",
        help="Submit by clicking",
    )
    if submitted_16:
        st.write("Form submitted")


col1, col2 = st.columns(2)
with col1:
    with st.form("form_17", height=400):
        st.write("Form height: 400px")
        st.text_input("Form 17 - Text Input")
        st.form_submit_button(
            help="Submit by clicking",
        )

    with st.form("form_18", height="stretch"):
        st.write("Form height: stretch")
        st.text_input("Form 18 - Text Input")
        st.form_submit_button(
            help="Submit by clicking",
        )

with col2:
    with st.form("form_19", height="stretch"):
        st.write("Form height: stretch")
        st.text_input("Form 19 - Text Input")
        st.form_submit_button(
            help="Submit by clicking",
        )

with st.container(height=600, border=True):
    with st.form("form_20", height="stretch"):
        st.write("Form height: stretch")
        st.text_input("Form 20 - Text Input")
        st.form_submit_button(
            help="Submit by clicking",
        )

    with st.form("form_21", height="content"):
        st.write("Form height: content")
        st.text_input("Form 21 - Text Input")
        st.form_submit_button(
            help="Submit by clicking",
        )

with st.container(border=True):
    st.write("")
    with st.form("form_22"):
        st.dataframe([1, 2, 3])
        st.form_submit_button("Submit")

with st.container(key="width_tests"):
    with st.form("width_form"):
        st.write("Form Submit Button Width Examples:")
        st.form_submit_button("Content Width (Default)", width="content")
        st.form_submit_button("Stretch Width", width="stretch")
        st.form_submit_button("250px Width", width=250)


update_button_props = st.toggle("Update button props")

with st.form("form_with_dynamic_button"):
    st.write("Form with dynamic button")

    if update_button_props:
        clicked = st.form_submit_button(
            "Updated dynamic button",
            type="secondary",
            icon=":material/looks_two:",
            width="stretch",
            help="updated help",
            key="dynamic_button_with_key",
        )
        st.write("Clicked updated button:", clicked)
    else:
        clicked = st.form_submit_button(
            "Initial dynamic button",
            type="primary",
            icon=":material/looks_one:",
            width="content",
            help="initial help",
            key="dynamic_button_with_key",
        )
        st.write("Clicked initial button:", clicked)

# wrap=False keeps the submit button on one row and ellipsizes an overflowing
# label, exposing the full label via a native title. A fixed width narrower than
# the label forces the truncation.
with st.form("wrap_submit_form"):
    st.write("Form with a no-wrap submit button")
    st.form_submit_button(
        "Regenerate the complete quarterly report now",
        width=200,
        wrap=False,
        key="wrap_false_submit_button",
    )

# Render all sizes in one row so a single snapshot compares their dimensions.
SIZES: list[Literal["small", "medium", "large"]] = ["small", "medium", "large"]
with (
    st.form("size_form"),
    st.container(horizontal=True, key="form_submit_button_sizes"),
):
    for size in SIZES:
        st.form_submit_button(size, size=size, key=f"form_submit_button_size_{size}")

# A keyed field whose staged option a rerun outside the form removes. The
# browser keeps the option staged, so the submit lands with the field's previous
# value, while the form's other field takes its submitted value.
offer_beta = st.toggle("Offer beta", value=True, key="offer_beta")
with st.form("staged_option_form"):
    staged_channel = st.selectbox(
        "Channel",
        ["stable", "lts", "beta"] if offer_beta else ["stable", "lts"],
        key="staged_channel",
    )
    staged_note = st.text_input("Note", key="staged_note")
    st.form_submit_button("Save channel")
st.write("Staged channel:", staged_channel)
st.write("Staged note:", staged_note)

# A keyed form field whose committed option is renamed via format_func by a
# rerun outside the form while another valid option is staged in the form.
rename_committed = st.toggle("Rename stable", value=False, key="rename_committed")
with st.form("relabeled_form"):
    relabeled_channel = st.selectbox(
        "Release track",
        ["stable", "beta"],
        format_func=lambda opt: (
            ("Stable (LTS)" if rename_committed else "Stable")
            if opt == "stable"
            else "Beta"
        ),
        key="relabeled_channel",
    )
    st.form_submit_button("Save track")
st.write("Relabeled track:", relabeled_channel)

# A required field in a form that clears on submit. The first submit shows a
# message above the form, so the field remounts while the form holds its
# cleared value, which a rerun from outside the form must not send.
if st.session_state.get("remount_name"):
    st.write("Saved a name")
with st.form("remount_form", clear_on_submit=True):
    remount_name = st.text_input("Remount name", key="remount_name", required=True)
    st.form_submit_button("Save name")
outside_rerun = st.button("Rerun outside the form")
st.write("Remount name:", remount_name)
st.write("Outside rerun:", outside_rerun)
