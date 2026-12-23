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

from typing import Literal

import streamlit as st
from streamlit import runtime

# st.session_state can only be used in streamlit
if runtime.exists():

    def on_click(x: int, y: int) -> None:
        if "click_count" not in st.session_state:
            st.session_state.click_count = 0

        st.session_state.click_count += 1
        st.session_state.x = x
        st.session_state.y = y

    i1 = st.button(
        "button 1", key="button", on_click=on_click, args=(1,), kwargs={"y": 2}
    )
    st.write("value:", i1)
    st.write("value from state:", st.session_state["button"])

    button_was_clicked = "click_count" in st.session_state
    st.write("Button was clicked:", button_was_clicked)

    if button_was_clicked:
        st.write("times clicked:", st.session_state.click_count)
        st.write("arg value:", st.session_state.x)
        st.write("kwarg value:", st.session_state.y)

i2 = st.checkbox("reset button return value")

i3 = st.button("button 2 (disabled)", disabled=True)
st.write("value 2:", i3)

i4 = st.button("button 3 (primary)", type="primary")
st.write("value 3:", i4)

i5 = st.button("button 4 (primary + disabled)", type="primary", disabled=True)
st.write("value 4:", i5)

st.button(
    ":material/search: _button 5_ (**styled** :green[label]) :material/arrow_forward:",
    key="styled_label_button",
)

with st.container(key="help_button_container"):
    st.write("help_button_container")
    st.button("button 6 (just help)", help="help text", key="help_button_key")

st.button("Like Button", icon=":material/thumb_up:")
st.button("Star Button", icon="⭐")
shortcut_button_clicked = st.button(
    "Shortcut Button", key="shortcut_button", shortcut="Ctrl+J"
)
if shortcut_button_clicked:
    st.write("Shortcut button pressed!")

st.button("Tertiary Button", type="tertiary")
st.button("Disabled Tertiary Button", type="tertiary", disabled=True)

# We add this to test a regression that was happened previously
# because of unused icon name processing
# See: https://github.com/streamlit/streamlit/pull/10247#issuecomment-2612956073
st.button(
    "Button with material icon containing a digit",
    icon=":material/1k:",
    key="material_icon_digit_button",
)
st.button(
    "Button with material icon containing a digit in label :material/1k:",
    key="material_icon_digit_in_label_button",
)


cols = st.container(key="buttons_in_columns").columns(3)

# Order of conn_types matters to preserve the order in st_button.spec.js and the snapshot
conn_types = [
    "snowflake",
    "bigquery",
    "huggingface",
    "aws_s3",
    "http_file",
    "postgresql",
    "gsheets",
    "custom",
]
for i in range(len(conn_types)):
    cols[i % 3].button(conn_types[i], width="stretch")

st.button("Foo :blue[bar] baz", key="colored_text_primary", type="primary")
st.button("Foo :blue[bar] baz", key="colored_text_secondary")
st.button("Foo :blue[bar] baz", key="colored_text_tertiary", type="tertiary")

with st.expander("Button Width Examples", expanded=True):
    st.button("Content Width (Default)", width="content")
    st.button("Stretch Width", width="stretch")
    st.button("200px Width", width=200)

st.markdown("Dynamic button props:")

if st.toggle("Update button props"):
    clicked = st.button(
        "Updated dynamic button",
        type="secondary",
        icon=":material/looks_two:",
        width="stretch",
        help="updated help",
        key="dynamic_button_with_key",
    )
    st.write("Clicked updated button:", clicked)
else:
    clicked = st.button(
        "Initial dynamic button",
        type="primary",
        icon=":material/looks_one:",
        width="content",
        help="initial help",
        key="dynamic_button_with_key",
    )
    st.write("Clicked initial button:", clicked)

st.button("Button with spinner icon", icon="spinner")

st.button(
    "Icon Right",
    icon=":material/thumb_up:",
    icon_position="right",
    key="icon_right_material",
)

# Test for markdown syntax characters in labels (issue #7359)
# These should display the literal characters, not be parsed as markdown
st.button("+", key="markdown_plus_label")
st.button("1. Something", key="markdown_numbered_label")

# wrap=False keeps the button on one row and ellipsizes an overflowing label,
# exposing the full label via a native title (skipped when help is set). A
# narrow fixed width forces the long label to overflow so the auto default
# (wrap=None) wraps and grows taller in a vertical layout, while wrap=False
# stays single-row.
_WRAP_LABEL = "Regenerate the complete quarterly report now"
with st.container(key="wrap_buttons"):
    st.button(_WRAP_LABEL, width=150, wrap=False, key="wrap_false_button")
    st.button(_WRAP_LABEL, width=150, key="wrap_auto_vertical_button")
    st.button(
        _WRAP_LABEL,
        width=150,
        wrap=False,
        help="wrap help text",
        key="wrap_help_button",
    )
    st.button(
        _WRAP_LABEL,
        width=150,
        wrap=False,
        icon=":material/mood:",
        shortcut="Alt+W",
        key="wrap_icon_button",
    )

# Default (auto) wrap: inside a horizontal container the label does not wrap; it
# ellipsizes and exposes the full label via a native title. A fixed container
# width narrower than the label forces the overflow.
with st.container(horizontal=True, width=200, key="wrap_auto_horizontal"):
    st.button(_WRAP_LABEL, key="wrap_auto_button")

# A short label in a horizontal container resolves to no-wrap but is fully
# visible, so it must not get a native title. The same applies to an explicit
# wrap=False label that fits.
with st.container(horizontal=True, key="wrap_auto_short_horizontal"):
    st.button("Short label", key="wrap_auto_short_button")
st.button("Short label", wrap=False, key="wrap_false_short_button")

# Direct column children use the same compact auto default. Nesting the control
# in another layout container (here a vertical st.container) resets that direct
# placement, while an explicit wrap value always wins.
with st.container(key="wrap_column_placements"):
    auto_column, explicit_column, nested_column = st.columns(3)
    auto_column.button(_WRAP_LABEL, width=150, key="wrap_auto_direct_column_button")
    explicit_column.button(
        _WRAP_LABEL,
        width=150,
        wrap=True,
        key="wrap_true_direct_column_button",
    )
    with nested_column.container():
        st.button(_WRAP_LABEL, width=150, key="wrap_auto_nested_column_button")

# A form is a layout boundary: placing the form in a column does not make
# the submit button a direct column child, so auto wrap still wraps.
with st.container(key="wrap_form_in_column"):
    form_col, _ = st.columns(2)
    with form_col.form("wrap_column_form"):
        st.form_submit_button(
            _WRAP_LABEL, width=150, key="wrap_auto_form_submit_in_column"
        )

# A button in an unselected tab mounts without a layout box. The title is
# applied once that tab is shown and the label is actually clipped.
_hidden_tab, hidden_label_tab = st.tabs(
    ["Visible label", "Hidden label"], key="wrap_false_hidden_tab"
)
with hidden_label_tab:
    st.button(
        _WRAP_LABEL,
        width=150,
        wrap=False,
        key="wrap_false_hidden_tab_button",
    )

# Render all sizes in one row so a single snapshot compares their dimensions.
SIZES: list[Literal["small", "medium", "large"]] = ["small", "medium", "large"]
with st.container(horizontal=True, key="button_sizes"):
    for size in SIZES:
        st.button(size, size=size, key=f"button_size_{size}")

# Compact buttons with and without an icon or help text share one centered row,
# so any difference in their wrapper heights shows up as misalignment.
with st.container(horizontal=True, vertical_alignment="center", key="compact_row"):
    st.button("plain", size="small", key="compact_plain")
    st.button("icon", icon=":material/refresh:", size="small", key="compact_icon")
    st.button("help", help="Help text", size="small", key="compact_help")

# A fixed-width compact button whose label wraps onto several lines.
COMPACT_WRAPPED_LABEL = "A long label that wraps onto several lines"
st.button(
    COMPACT_WRAPPED_LABEL, size="small", width=150, wrap=True, key="compact_wrapped"
)


# A button that disables itself in its own on_click. The click was legal when it
# was made, so the button still returns True in the run the click caused.
if runtime.exists():

    def _lock_self_disabling_button() -> None:
        st.session_state.self_disabling_locked = True

    self_disabling_clicked = st.button(
        "Self-disabling button",
        key="self_disabling_button",
        on_click=_lock_self_disabling_button,
        disabled=st.session_state.get("self_disabling_locked", False),
    )
    st.write("self-disabling returned:", self_disabling_clicked)
