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
from datetime import date

import altair as alt
import numpy as np
import pandas as pd

import streamlit as st
from streamlit.runtime.scriptrunner_utils.script_run_context import ThreadState

np.random.seed(0)
data = np.random.randint(low=0, high=20, size=(20, 3))


@st.dialog("Test Dialog with Images")
def dialog_with_images() -> None:
    st.write("Hello!")
    st.slider("Slide me!", 0, 10)

    # render a dataframe
    st.dataframe(
        pd.DataFrame(np.zeros((1000, 6)), columns=["A", "B", "C", "D", "E", "F"]),
        width="stretch",
    )

    st.subheader("Images", help="Some images are generated")
    # render multiple images. This will make the Close button to go out of
    # screen and allows scrollability of the dialog
    for _ in range(3):
        st.image(np.repeat(0, 1000000).reshape(1000, 1000))

    if st.button("Submit", key="dialog-btn"):
        st.rerun()


if st.button("Open Dialog with Images"):
    dialog_with_images()


@st.dialog("Simple Dialog")
def simple_dialog() -> None:
    st.write("Hello again!")
    st.text_input("Enter something!")

    if st.button("Submit", key="dialog2-btn"):
        st.rerun()


if st.button("Open Dialog without Images"):
    simple_dialog()


@st.dialog("Dialog with Date Input")
def dialog_with_date_input() -> None:
    c_amount, c_due = st.columns(2)
    c_amount.number_input("Amount")
    due_date = c_due.date_input("Due Date", value=date(2024, 1, 1))
    status = st.selectbox("Status", ["Draft", "Paid", "Cancelled"])
    tags = st.multiselect("Tags", ["Rent", "Utilities", "Other"])
    st.write(f"Due Date Value: {due_date}")
    st.write(f"Status Value: {status}")
    st.write(f"Tags Value: {tags}")


if st.button("Open Dialog with Date Input"):
    dialog_with_date_input()


@st.dialog("Dialog with Icon", icon="🌟")
def dialog_with_icon() -> None:
    st.write("This dialog title renders a star icon.")
    st.text_input("Icon dialog input", key="icon-dialog-input")


if st.button("Open Dialog with Icon"):
    dialog_with_icon()


@st.dialog("Dialog with Spinner Icon", icon="spinner")
def dialog_with_spinner_icon() -> None:
    st.write("This dialog renders the spinner icon in its title.")
    st.checkbox("Toggle spinner dialog value", key="spinner-dialog-checkbox")


if st.button("Open Dialog with Spinner Icon"):
    dialog_with_spinner_icon()


@st.dialog("Dialog with Material Icon", icon=":material/info:")
def dialog_with_material_icon() -> None:
    st.write("This dialog renders a material icon in its title.")
    st.checkbox("Material icon dialog value", key="material-dialog-checkbox")


if st.button("Open Dialog with Material Icon"):
    dialog_with_material_icon()


@st.dialog("Medium-width Dialog", width="medium")
def medium_width_dialog() -> None:
    st.write("This dialog has a medium width.")

    if st.button("Submit", key="medium-dialog-btn"):
        st.rerun()


if st.button("Open medium-width Dialog"):
    medium_width_dialog()


@st.dialog("Large-width Dialog", width="large")
def large_width_dialog() -> None:
    st.write("This dialog has a large width.")

    if st.button("Submit", key="dialog4-btn"):
        st.rerun()


if st.button("Open large-width Dialog"):
    large_width_dialog()


@st.dialog("Pixel width 400", width=400)
def pixel_width_400_dialog() -> None:
    st.write("This dialog is 400 pixels wide.")


if st.button("Open 400px Dialog"):
    pixel_width_400_dialog()


@st.dialog("Pixel width 200", width=200)
def pixel_width_200_dialog() -> None:
    st.write("This dialog is 200 pixels wide.")


if st.button("Open 200px Dialog"):
    pixel_width_200_dialog()


@st.dialog("Pixel width 100", width=100)
def pixel_width_100_dialog() -> None:
    st.write("This dialog requests 100 pixels.")


if st.button("Open 100px Dialog"):
    pixel_width_100_dialog()


@st.dialog("Pixel width 2000", width=2000)
def pixel_width_2000_dialog() -> None:
    st.write("This dialog is 2000 pixels wide.")


if st.button("Open 2000px Dialog"):
    pixel_width_2000_dialog()


@st.dialog("Pixel width drawer", width=420, position="left")
def pixel_width_drawer_dialog() -> None:
    st.write("This drawer starts at 420 pixels.")


if st.button("Open 420px Left Drawer"):
    pixel_width_drawer_dialog()


@st.dialog("Dialog with headings")
def headings_dialog() -> None:
    st.header("Header", help="Some tooltip!")


if st.button("Open headings Dialog"):
    headings_dialog()

# We use this dialog for a screenshot test as loading images via the browser
# is non-deterministic
with st.sidebar:

    @st.dialog("Simple Dialog in Sidebar")
    def dialog_in_sidebar() -> None:
        st.write("Hello sidebar dialog!")

        if st.button("Submit", key="dialog5-btn"):
            st.rerun()

    if st.button("Open Sidebar-Dialog"):
        dialog_in_sidebar()


@st.dialog("Submit-button Dialog")
def submit_button_dialog() -> None:
    st.write("This dialog has a submit button.")
    st.write(f"Fragment Id: {ThreadState.get().fragment_id}")

    if st.button("Submit", key="dialog6-btn"):
        st.rerun()


if st.button("Open submit-button Dialog"):
    submit_button_dialog()


@st.dialog("Level2 Dialog")
def level2_dialog() -> None:
    st.write("Second level dialog")


@st.dialog("Level1 Dialog")
def level1_dialog() -> None:
    st.write("First level dialog")
    st.write(f"Fragment Id: {ThreadState.get().fragment_id}")
    level2_dialog()


if st.button("Open Nested Dialogs"):
    level1_dialog()


@st.dialog("Dialog with error")
def dialog_with_error() -> None:
    with st.form(key="forecast_form"):
        # foo is an invalid argument, so this shows an error
        st.form_submit_button("Submit", foo="bar")  # type: ignore[call-arg] # ty: ignore[unknown-argument]


if st.button("Open Dialog with Key Error"):
    dialog_with_error()


@st.dialog("Dialog with copy buttons")
def dialog_with_copy_buttons() -> None:
    st.json([1, 2, 3])

    copied_text = st.text_input("Enter copied text")
    st.write(copied_text)


if st.button("Open Dialog with Copy Buttons"):
    dialog_with_copy_buttons()


@st.fragment()
def fragment() -> None:
    if st.button("Fragment Button"):
        st.write("Fragment Button clicked")


fragment()


@st.dialog("Dialog with chart")
def dialog_with_chart() -> None:
    st.write("This dialog has a chart")
    st.bar_chart(pd.DataFrame(data, columns=["a", "b", "c"]))


if st.button("Open Chart Dialog"):
    dialog_with_chart()


@st.dialog("Dialog with layered chart")
def dialog_with_layered_chart() -> None:
    df = pd.DataFrame(
        {
            "x": list(range(1, 11)),
            "y": list(range(5, 15)),
            "y2": list(range(1, 11)),
            "kpi": ["kpi1"] * 10,
        }
    )
    chart1 = (
        alt.Chart(df)
        .mark_area()
        .encode(x="x", y="y2", color="kpi", tooltip=["x", "y2"])
    )
    chart2 = (
        alt.Chart(df)
        .mark_line(point=alt.OverlayMarkDef(size=80))
        .encode(x="x", y="y", color="kpi", tooltip=["x", "y"])
    )
    st.altair_chart(alt.layer(chart1, chart2).interactive())


if st.button("Open Layered Chart Dialog"):
    dialog_with_layered_chart()


@st.dialog("Dialog with dataframe")
def dialog_with_dataframe() -> None:
    st.dataframe(
        pd.DataFrame(data, columns=["a", "b", "c"]),
        column_config={
            "a": st.column_config.Column(width="small"),
            "b": st.column_config.Column(width="small"),
            "c": st.column_config.Column(width="small"),
        },
        hide_index=True,
        width="content",
    )


if st.button("Open Dialog with dataframe"):
    dialog_with_dataframe()


@st.dialog("Dialog with rerun")
def dialog_with_rerun() -> None:
    if st.button("Close Dialog"):
        time.sleep(0.15)
        st.rerun()


if st.button("Open Dialog with rerun"):
    dialog_with_rerun()


@st.dialog(
    "This is a very long dialog title that should not overlap with the close button"
)
def dialog_with_long_title() -> None:
    st.write("This dialog has a very long title to test spacing.")


if st.button("Open Dialog with long title"):
    dialog_with_long_title()


@st.dialog("Non-dismissible Dialog", dismissible=False)
def non_dismissible_dialog() -> None:
    st.write("This dialog cannot be dismissed by pressing ESC or clicking outside!")
    st.info(
        "You can only close this dialog by clicking the 'Close Dialog' button below."
    )

    if st.button("Close Dialog", key="non-dismissible-close-btn"):
        st.rerun()


if st.button("Open Non-dismissible Dialog"):
    non_dismissible_dialog()

# Counter for tracking reruns caused by on_dismiss
if "rerun_count" not in st.session_state:
    st.session_state.rerun_count = 0
st.session_state.rerun_count += 1
st.write(f"Rerun count: {st.session_state.rerun_count}")


@st.dialog("Dialog with on_dismiss=rerun", on_dismiss="rerun")
def dialog_on_dismiss_rerun():
    st.write("This dialog triggers rerun on dismiss")
    if st.button("Close", key="close-rerun-dialog"):
        st.rerun()


if st.button("Open on_dismiss=rerun Dialog"):
    dialog_on_dismiss_rerun()


def on_dialog_dismiss_callback():
    """Callback function for on_dismiss test."""
    st.session_state.callback_executed = True
    st.session_state.dismiss_count = st.session_state.get("dismiss_count", 0) + 1


@st.dialog("Dialog with on_dismiss callback", on_dismiss=on_dialog_dismiss_callback)
def dialog_on_dismiss_callback():
    st.write("This dialog executes callback on dismiss")
    if st.button("Close", key="close-callback-dialog"):
        st.rerun()


if st.button("Open on_dismiss callback Dialog"):
    dialog_on_dismiss_callback()

if st.session_state.get("callback_executed"):
    st.write("Callback executions:", st.session_state.get("dismiss_count", 0))


# Test case for issue #10907:
# Prevent dialogs from showing stale elements from previous dialog
@st.dialog("Fast Dialog")
def fast_dialog() -> None:
    st.write("Fast dialog content")
    st.text_input("Fast dialog input")


@st.dialog("Slow Dialog")
def slow_dialog() -> None:
    time.sleep(1)
    st.write("Slow dialog content")


if st.button("Open Fast Dialog"):
    fast_dialog()

if st.button("Open Slow Dialog"):
    slow_dialog()


# Regression coverage for #16005: widgets inside an st.popover that is opened
# inside an st.dialog should be interactable (the popover body must not be
# occluded by the dialog's React Aria overlay).
@st.dialog("Dialog with popover")
def dialog_with_popover() -> None:
    st.write("dialog content")
    with st.popover("Open popover"):
        fruit = st.selectbox("Fruit", ["Apple", "Banana", "Cherry"])
        st.write(f"picked: {fruit}")


if st.button("Open Dialog with Popover"):
    dialog_with_popover()


# Regression coverage for #16538: a color picker palette opened inside an
# st.dialog must stay interactive without dismissing the dialog.
@st.dialog("Dialog with color picker")
def dialog_with_color_picker() -> None:
    color = st.color_picker("Dialog color picker")
    st.write(f"Selected color: {color}")


if st.button("Open Dialog with Color Picker"):
    dialog_with_color_picker()


# Regression coverage (#16005): a menu button dropdown opened inside an
# st.dialog must stay interactive without dismissing the dialog.
@st.dialog("Dialog with menu button")
def dialog_with_menu_button() -> None:
    selected = st.menu_button(
        "Dialog menu",
        options=["Alpha", "Beta", "Gamma"],
    )
    st.write(f"menu selected: {selected}")


if st.button("Open Dialog with Menu Button"):
    dialog_with_menu_button()


# Regression coverage (#16005): a JSON path tooltip opened inside an
# st.dialog must stay interactive without dismissing the dialog.
@st.dialog("Dialog with JSON path tooltip")
def dialog_with_json_path_tooltip() -> None:
    st.json({"level1": {"level2": "value"}}, expanded=True)


if st.button("Open Dialog with JSON Path Tooltip"):
    dialog_with_json_path_tooltip()


@st.dialog("Left drawer", position="left")
def left_drawer_dialog() -> None:
    st.write("Drawer content on the left")
    if st.button("Submit", key="left-dialog-btn"):
        st.rerun()


if st.button("Open Left Drawer"):
    left_drawer_dialog()


@st.dialog("Right drawer", position="right")
def right_drawer_dialog() -> None:
    st.write("Drawer content on the right")
    if st.button("Submit", key="right-dialog-btn"):
        st.rerun()


if st.button("Open Right Drawer"):
    right_drawer_dialog()


@st.dialog("Tall left drawer", position="left")
def tall_left_drawer_dialog() -> None:
    st.write("Top of tall drawer")
    for i in range(40):
        st.write(f"Row {i}")
    if st.button("Submit", key="tall-left-dialog-btn"):
        st.rerun()


if st.button("Open Tall Left Drawer"):
    tall_left_drawer_dialog()


# Regression coverage for #9405: a dialog closed via st.rerun() must disappear
# as soon as the next full-app run starts, even if that run then blocks.
# Keep this longer than the hide-assertion window in
# test_dialog_closes_before_blocking_follow_up_work. If the sleep finishes
# first, clearStaleNodes can unmount the leftover dialog and the test would
# pass without the early-hide fix.
_BLOCKING_AFTER_DIALOG_CLOSE_SECONDS = 4


@st.dialog("Dialog closed before blocking work")
def dialog_closed_before_blocking() -> None:
    st.write("Submit to close this dialog, then the app will block.")
    if st.button("Submit then block", key="dialog-submit-then-block"):
        st.session_state.block_after_dialog_close = True
        st.rerun()


if st.session_state.get("block_after_dialog_close"):
    st.write("Blocking operation started")
    time.sleep(_BLOCKING_AFTER_DIALOG_CLOSE_SECONDS)
    st.write("Blocking operation done")
    st.session_state.block_after_dialog_close = False
elif st.button("Open dialog that blocks after close"):
    dialog_closed_before_blocking()


# Regression coverage for #17011: a dialog and its nested fragment must remain
# interactive when only the fragment that opened the dialog reruns.
def rerun_dialog_parent() -> None:
    st.rerun(scope="dialog_parent")


@st.fragment
def nested_dialog_fragment() -> None:
    if st.button("Increment nested dialog fragment"):
        st.session_state.nested_dialog_clicks = (
            st.session_state.get("nested_dialog_clicks", 0) + 1
        )
    st.write(f"Nested dialog clicks: {st.session_state.get('nested_dialog_clicks', 0)}")


@st.dialog("Parent fragment rerun dialog", dismissible=False)
def parent_fragment_rerun_dialog() -> None:
    if st.button("Increment parent fragment dialog"):
        st.session_state.parent_fragment_dialog_clicks = (
            st.session_state.get("parent_fragment_dialog_clicks", 0) + 1
        )

    st.write(
        "Parent fragment dialog clicks: "
        f"{st.session_state.get('parent_fragment_dialog_clicks', 0)}"
    )

    st.button("Rerun dialog parent", on_click=rerun_dialog_parent)
    nested_dialog_fragment()

    if st.button("Close parent fragment dialog"):
        st.rerun()


@st.fragment(key="dialog_parent")
def dialog_parent_fragment() -> None:
    st.session_state.dialog_parent_runs = (
        st.session_state.get("dialog_parent_runs", 0) + 1
    )
    st.write(f"Dialog parent runs: {st.session_state.dialog_parent_runs}")

    if st.button("Open parent fragment rerun dialog"):
        parent_fragment_rerun_dialog()


dialog_parent_fragment()


# Regression coverage for #17562: closing a dialog with the mouse returns focus
# to the button that opened it, which must not reopen the button's help tooltip.
@st.dialog("Dialog opened from help button")
def help_button_dialog() -> None:
    st.write("This dialog was opened from a button with help.")
    if st.button("Done", key="help-button-dialog-done-btn"):
        st.rerun()


if st.button(
    "Open dialog from help button",
    key="help-button-dialog-btn",
    help="Help for the dialog trigger",
):
    help_button_dialog()


# Regression coverage: a dialog the main script opened, and the user dismissed,
# must reopen when a fragment declared below that call opens it. The fragment
# rerun writes the dialog to a later event-container slot than the full run did.
@st.dialog("Dialog shared by main and fragment")
def dialog_shared_by_main_and_fragment() -> None:
    st.write("Shared dialog content")


if st.button("Open shared dialog from main"):
    dialog_shared_by_main_and_fragment()


@st.fragment
def shared_dialog_fragment() -> None:
    if st.button("Open shared dialog from fragment"):
        dialog_shared_by_main_and_fragment()


shared_dialog_fragment()


# A widget callback can open a dialog. A trigger inside a fragment opens it
# without a full-app rerun.
@st.dialog("Dialog opened from a callback")
def callback_dialog(source: str) -> None:
    st.session_state.callback_dialog_runs = (
        st.session_state.get("callback_dialog_runs", 0) + 1
    )
    st.write(f"Opened from {source}")
    st.write(f"Callback dialog runs: {st.session_state.callback_dialog_runs}")
    # Shows the app run count before the script body increments it, because the
    # callback that opens the dialog runs first.
    st.write(f"App runs seen by dialog: {st.session_state.callback_dialog_app_runs}")
    st.button("Rerun callback dialog")
    if st.button("Close callback dialog"):
        st.rerun()


st.session_state.callback_dialog_app_runs = (
    st.session_state.get("callback_dialog_app_runs", 0) + 1
)
st.write(f"Callback dialog app runs: {st.session_state.callback_dialog_app_runs}")
st.button("Open dialog from callback", on_click=callback_dialog, args=("main",))


@st.fragment
def callback_dialog_fragment() -> None:
    st.button(
        "Open dialog from fragment callback",
        on_click=callback_dialog,
        args=("fragment",),
    )


callback_dialog_fragment()
