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

from typing import Final

from playwright.sync_api import Locator, Page, expect

from e2e_playwright.conftest import wait_for_app_run
from e2e_playwright.shared.app_utils import get_element_by_key
from e2e_playwright.shared.dataframe_utils import (
    click_on_cell,
    edit_cell_value,
    select_row,
    unfocus_dataframe,
)

EMPTY_STATE: Final = '{"added_rows": [], "deleted_rows": [], "edited_rows": {}}'


def _get_editor(app: Page, key: str) -> Locator:
    editor = get_element_by_key(app, key).get_by_test_id("stDataFrame").first
    expect(editor).to_be_visible()
    return editor


def _expect_marker(app: Page, test_id: str, value: str) -> None:
    expect(app.get_by_test_id(test_id)).to_have_text(value)


def _edit_cell(
    app: Page,
    editor: Locator,
    row_pos: int,
    col_pos: int,
    value: str,
    *,
    has_row_marker_col: bool = False,
    wait_for_run: bool = True,
) -> None:
    editor.scroll_into_view_if_needed()
    # Select the cell first so DataFrame's isFocused state is active before double-clicking.
    click_on_cell(
        editor,
        row_pos,
        col_pos,
        double_click=False,
        column_width="small",
        has_row_marker_col=has_row_marker_col,
    )
    click_on_cell(
        editor,
        row_pos,
        col_pos,
        double_click=True,
        column_width="small",
        has_row_marker_col=has_row_marker_col,
    )
    edit_cell_value(app, value, wait_for_run=wait_for_run)


def _click_editor_toolbar_button(editor: Locator, label: str) -> None:
    editor.evaluate("el => el.scrollIntoView({block: 'center', inline: 'nearest'})")
    toolbar = editor.get_by_test_id("stElementToolbar")
    editor.hover()
    expect(toolbar).to_have_css("opacity", "1")
    toolbar.get_by_test_id("stElementToolbarButton").get_by_label(label).click()


def test_commit_edits_crud_and_reject_by_return(app: Page) -> None:
    """Verify cell edit, reject-by-return (with repeat), add row, delete row, and stable identity."""
    editor = _get_editor(app, "crud_editor")

    _expect_marker(app, "crud-result", "2|101,10|102,20")
    _expect_marker(app, "crud-calls", "0")
    _expect_marker(app, "crud-state", EMPTY_STATE)

    # 1. Cell edit on qty (col 2: row marker at 0, id at 1, qty at 2).
    _edit_cell(app, editor, 1, 2, "25", has_row_marker_col=True)

    _expect_marker(app, "crud-result", "2|101,25|102,20")
    _expect_marker(app, "crud-calls", "1")
    _expect_marker(app, "crud-state", EMPTY_STATE)

    # 2. Reject-by-return: negative qty triggers toast, reverts baseline, clears edit state.
    _edit_cell(app, editor, 1, 2, "-5", has_row_marker_col=True)

    expect(app.get_by_test_id("stToast").first).to_contain_text("Rejected negative qty")
    _expect_marker(app, "crud-result", "2|101,25|102,20")
    _expect_marker(app, "crud-calls", "2")
    _expect_marker(app, "crud-state", EMPTY_STATE)

    # Repeating the exact same rejected edit must invoke commit_edits again.
    _edit_cell(app, editor, 1, 2, "-5", has_row_marker_col=True)

    _expect_marker(app, "crud-result", "2|101,25|102,20")
    _expect_marker(app, "crud-calls", "3")
    _expect_marker(app, "crud-state", EMPTY_STATE)

    # 3. Add row via toolbar -> server assigns id=103 and clears edit state.
    unfocus_dataframe(app)
    _click_editor_toolbar_button(editor, "Add row")
    wait_for_app_run(app)

    _expect_marker(app, "crud-result", "3|101,25|102,20|103,0")
    _expect_marker(app, "crud-calls", "4")
    _expect_marker(app, "crud-state", EMPTY_STATE)

    # 4. Delete row 0 -> callback reads deleted id=101 from source_df.iloc[0], clears state.
    select_row(editor, 1, column_width="small")
    _click_editor_toolbar_button(editor, "Delete row(s)")
    wait_for_app_run(app)

    _expect_marker(app, "crud-result", "2|102,20|103,0")
    _expect_marker(app, "crud-deleted-ids", "[101]")
    _expect_marker(app, "crud-calls", "5")
    _expect_marker(app, "crud-state", EMPTY_STATE)

    # 5. Subsequent cell edit after add & delete still works (stable element_id).
    _edit_cell(app, editor, 2, 2, "77", has_row_marker_col=True)

    _expect_marker(app, "crud-result", "2|102,20|103,77")
    _expect_marker(app, "crud-calls", "6")
    _expect_marker(app, "crud-state", EMPTY_STATE)


def test_commit_edits_failure_preservation_and_schema_rejection(app: Page) -> None:
    """Verify failure preserves edits, skips unrelated reruns, rejects bad schema, and recovers on fix."""
    editor = _get_editor(app, "fail_editor")

    _expect_marker(app, "fail-result", "2|10|20")
    _expect_marker(app, "fail-calls", "0")

    # 1. Callback raises ValueError -> exception shown, pending edits preserved, baseline returned.
    _edit_cell(app, editor, 1, 0, "-1")

    expect(app.get_by_test_id("stException")).to_be_visible()
    expect(app.get_by_test_id("stException")).to_contain_text("Amount must be positive")
    _expect_marker(app, "fail-calls", "1")
    _expect_marker(app, "fail-result", "2|10|20")
    _expect_marker(
        app,
        "fail-state",
        '{"added_rows": [], "deleted_rows": [], "edited_rows": {"0": {"amount": -1}}}',
    )

    # 2. Unrelated button click must NOT re-invoke commit_edits and must preserve pending edits.
    unfocus_dataframe(app)
    app.get_by_role("button", name="Unrelated rerun").click()
    wait_for_app_run(app)

    expect(app.get_by_test_id("stException")).to_have_count(0)
    _expect_marker(app, "fail-calls", "1")
    _expect_marker(app, "fail-result", "2|10|20")
    _expect_marker(
        app,
        "fail-state",
        '{"added_rows": [], "deleted_rows": [], "edited_rows": {"0": {"amount": -1}}}',
    )

    # 3. Incompatible schema return -> StreamlitAPIException shown, edits preserved, baseline returned.
    _edit_cell(app, editor, 1, 0, "999")

    expect(app.get_by_test_id("stException")).to_be_visible()
    expect(app.get_by_test_id("stException")).to_contain_text("column names and order")
    _expect_marker(app, "fail-calls", "2")
    _expect_marker(app, "fail-result", "2|10|20")
    _expect_marker(
        app,
        "fail-state",
        '{"added_rows": [], "deleted_rows": [], "edited_rows": {"0": {"amount": 999}}}',
    )

    # 4. Fixing edit succeeds -> clears exception UI, clears pending edits, updates result.
    _edit_cell(app, editor, 1, 0, "50")

    expect(app.get_by_test_id("stException")).to_have_count(0)
    _expect_marker(app, "fail-calls", "3")
    _expect_marker(app, "fail-result", "2|50|20")
    _expect_marker(app, "fail-state", EMPTY_STATE)


def test_commit_edits_slow_callback_disables_app_and_fragment(app: Page) -> None:
    """Verify slow commit_edits immediately disables the editor until the matching run completes."""
    # 1. App-level slow callback.
    app_editor = _get_editor(app, "slow_app_editor")
    expect(app_editor).not_to_have_attribute("aria-busy", "true")

    _edit_cell(app, app_editor, 1, 1, "42", has_row_marker_col=True, wait_for_run=False)

    # Editor immediately becomes disabled while the slow callback is running,
    # and the Add row toolbar action stays mounted with aria-disabled="true"
    # so keyboard focus is preserved while preventing activation.
    expect(app_editor).to_have_attribute("aria-busy", "true")
    add_row_btn = app_editor.get_by_test_id("stElementToolbarButton").get_by_label(
        "Add row"
    )
    expect(add_row_btn).to_have_attribute("aria-disabled", "true")

    wait_for_app_run(app)
    expect(app_editor).not_to_have_attribute("aria-busy", "true")
    expect(add_row_btn).not_to_have_attribute("aria-disabled", "true")
    _expect_marker(app, "slow-app-result", "2|42|2")
    _expect_marker(app, "slow-app-state", EMPTY_STATE)

    # 2. Fragment-scoped slow callback.
    main_runs_before = app.get_by_test_id("main-runs").inner_text()
    frag_editor = _get_editor(app, "slow_frag_editor")
    expect(frag_editor).not_to_have_attribute("aria-busy", "true")

    _edit_cell(app, frag_editor, 1, 0, "88", wait_for_run=False)

    expect(frag_editor).to_have_attribute("aria-busy", "true")

    wait_for_app_run(app)
    expect(frag_editor).not_to_have_attribute("aria-busy", "true")
    _expect_marker(app, "slow-frag-result", "2|88|6")
    _expect_marker(app, "slow-frag-state", EMPTY_STATE)
    # Main script must NOT have rerun for the fragment edit.
    _expect_marker(app, "main-runs", main_runs_before)
