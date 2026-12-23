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
from typing import Any

import pytest
from playwright.sync_api import FileChooser, FilePayload, Page, Route, expect
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

from e2e_playwright.conftest import (
    ImageCompareFunction,
    build_app_url,
    rerun_app,
    wait_for_app_run,
    wait_until,
)
from e2e_playwright.shared.app_utils import (
    check_top_level_class,
    click_toggle,
    expect_help_tooltip,
    expect_prefixed_markdown,
    get_element_by_key,
    goto_app,
)

NUM_FILE_UPLOADERS = 23


def create_temp_directory_with_files(
    tmp_path_factory: pytest.TempPathFactory, file_data: list[dict[str, Any]]
) -> str:
    """
    Create a temporary directory with files for directory upload testing.

    Parameters
    ----------
    tmp_path_factory : pytest.TempPathFactory
        Supplies a base directory that is unique per call, so that callers
        running concurrently in separate xdist workers cannot clobber each
        other's files. Also lets pytest garbage-collect the trees.

    file_data : list[dict[str, Any]]
        List of dict with 'path' and 'content' keys

    Returns
    -------
    str
        Path to the temporary directory
    """
    # Nest the files under "upload_dir": the browser reports that name in
    # webkitRelativePath, and the chip-title assertions expect the prefix.
    temp_path = tmp_path_factory.mktemp("streamlit_e2e_upload") / "upload_dir"
    temp_path.mkdir(parents=True, exist_ok=True)

    for file_info in file_data:
        file_path = temp_path / file_info["path"]
        file_path.parent.mkdir(parents=True, exist_ok=True)
        file_path.write_bytes(file_info["content"])

    return str(temp_path)


def verify_uploaded_files_in_widget(
    app: Page, uploader_index: int, expected_files: list[str], expected_count: int
) -> None:
    """Helper function to verify uploaded files in the file uploader widget.

    Args:
        app: The Page object
        uploader_index: The index of the file uploader widget
        expected_files: List of expected file names (matched against the title attribute,
            since long filenames may be truncated in the visible text)
        expected_count: Expected number of uploaded files
    """
    file_uploader = app.get_by_test_id("stFileUploader").nth(uploader_index)
    file_name_elements = file_uploader.get_by_test_id("stFileChipName")

    expect(file_name_elements).to_have_count(expected_count)

    # Verify all expected files are present (order-independent).
    # Use a combined CSS selector because the title attribute is on the stFileChipName
    # element itself (not a descendant), so filter(has=...) won't match.
    for expected_file in expected_files:
        expect(
            file_uploader.locator(
                f'[data-testid="stFileChipName"][title*="{expected_file}"]'
            ).first
        ).to_be_visible()


def choose_directory(file_chooser: FileChooser, directory: str) -> None:
    """Select a directory in a file chooser, ignoring a lost Playwright acknowledgement.

    Playwright sometimes applies the directory files but never answers
    `set_files`, so the call times out even though the upload already finished.
    Ignore that timeout; callers must still assert that the upload succeeded.
    Drop this helper once Playwright's directory `setInputFiles` reliably
    resolves (see #16772 for the evidence).
    """
    try:
        file_chooser.set_files(files=[directory], timeout=10000)
    except PlaywrightTimeoutError:
        # Print instead of failing: the timeout may have some other cause, and
        # pytest surfaces this output only when a later assertion fails, which
        # is exactly when someone needs to know set_files was involved.
        print(f"set_files timed out for {directory}; continuing to the assertions")


def test_file_uploader_render_correctly(
    themed_app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the file uploader render as expected via screenshot matching."""
    file_uploaders = themed_app.get_by_test_id("stFileUploader")
    expect(file_uploaders).to_have_count(NUM_FILE_UPLOADERS)

    assert_snapshot(file_uploaders.nth(0), name="st_file_uploader-single_file")
    assert_snapshot(file_uploaders.nth(1), name="st_file_uploader-disabled")
    assert_snapshot(file_uploaders.nth(2), name="st_file_uploader-multiple_files")
    assert_snapshot(file_uploaders.nth(3), name="st_file_uploader-directory")
    assert_snapshot(file_uploaders.nth(5), name="st_file_uploader-hidden_label")
    assert_snapshot(file_uploaders.nth(6), name="st_file_uploader-collapsed_label")
    # The other file uploaders do not need to be snapshot tested.
    assert_snapshot(file_uploaders.nth(9), name="st_file_uploader-markdown_label")
    assert_snapshot(file_uploaders.nth(10), name="st_file_uploader-compact")
    assert_snapshot(
        file_uploaders.nth(13), name="st_file_uploader-restricted_directory"
    )
    assert_snapshot(file_uploaders.nth(15), name="st_file_uploader-many_file_types")


def test_file_uploader_error_message_disallowed_files(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that shows error message for disallowed files."""
    file_name1 = "example.json"
    file_content1 = b"{}"

    uploader_index = 0

    with app.expect_file_chooser() as fc_info:
        app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index).click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(
                name=file_name1,
                mimeType="application/json",
                buffer=file_content1,
            )
        ]
    )

    wait_for_app_run(app)

    expect(app.get_by_role("alert").nth(uploader_index)).to_contain_text(
        "application/json files are not allowed."
    )

    file_uploader_in_error_state = app.get_by_test_id("stFileUploader").nth(
        uploader_index
    )

    assert_snapshot(file_uploader_in_error_state, name="st_file_uploader-error")


def test_uploads_and_deletes_single_file_only(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that uploading a file for single file uploader works as expected."""
    file_name1 = "file1.txt"
    file_content1 = b"file1content"

    file_name2 = "file2.txt"
    file_content2 = b"file2content"

    uploader_index = 0

    with app.expect_file_chooser() as fc_info:
        app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index).click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(name=file_name1, mimeType="text/plain", buffer=file_content1)
        ]
    )
    wait_for_app_run(app)

    expect(app.get_by_test_id("stFileChipName")).to_have_text(
        file_name1, use_inner_text=True
    )

    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        str(file_content1), use_inner_text=True
    )

    file_uploader_uploaded_state = app.get_by_test_id("stFileUploader").nth(
        uploader_index
    )

    assert_snapshot(
        file_uploader_uploaded_state, name="st_file_uploader-single_file_uploaded"
    )

    expect(
        app.get_by_test_id("stMarkdownContainer").nth(uploader_index + 1)
    ).to_have_text("True", use_inner_text=True)

    # Upload a second file. This one will replace the first.
    with app.expect_file_chooser() as fc_info:
        app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index).click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(name=file_name2, mimeType="text/plain", buffer=file_content2)
        ]
    )

    wait_for_app_run(app)

    expect(app.get_by_test_id("stFileChipName")).to_have_text(
        file_name2, use_inner_text=True
    )

    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        str(file_content2), use_inner_text=True
    )

    expect(
        app.get_by_test_id("stMarkdownContainer").nth(uploader_index + 1)
    ).to_have_text("True", use_inner_text=True)

    rerun_app(app)

    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        str(file_content2), use_inner_text=True
    )

    app.get_by_test_id("stFileChipDeleteBtn").nth(uploader_index).click()

    wait_for_app_run(app)

    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        "No upload", use_inner_text=True
    )


def test_uploads_and_deletes_multiple_files(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that uploading multiple files at once works correctly."""
    file_name1 = "file1.txt"
    file_content1 = b"file1content"

    file_name2 = "file2.txt"
    file_content2 = b"file2content"

    files = [
        FilePayload(name=file_name1, mimeType="text/plain", buffer=file_content1),
        FilePayload(name=file_name2, mimeType="text/plain", buffer=file_content2),
    ]

    uploader_index = 2
    uploader_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(uploader_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        uploader_dropzone.click()

    file_chooser = fc_info.value
    file_chooser.set_files(files=files)

    wait_for_app_run(app, wait_delay=500)

    uploaded_file_names = app.get_by_test_id("stFileChipName")

    # Files appear in insertion order (oldest first)
    file_names = [files[0]["name"], files[1]["name"]]

    for i, element in enumerate(uploaded_file_names.all()):
        expect(element).to_have_text(file_names[i], use_inner_text=True)

    # The script should have printed the contents of the two files into a st.text.
    # This tests that the upload actually went through.
    content = "\n".join(
        [
            files[0]["buffer"].decode("utf-8"),
            files[1]["buffer"].decode("utf-8"),
        ]
    )
    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        content, use_inner_text=True
    )

    file_uploader = app.get_by_test_id("stFileUploader").nth(uploader_index)
    assert_snapshot(file_uploader, name="st_file_uploader-multi_file_uploaded")

    # Delete the first file (appears first in insertion order).
    # The second file should still exist.
    app.get_by_test_id("stFileChipDeleteBtn").first.click()

    wait_for_app_run(app)

    uploaded_file_names = app.get_by_test_id("stFileChipName")
    expect(uploaded_file_names).to_have_count(1)

    expect(uploaded_file_names).to_have_text(files[1]["name"], use_inner_text=True)

    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        files[1]["buffer"].decode("utf-8"), use_inner_text=True
    )

    file_uploader = app.get_by_test_id("stFileUploader").nth(uploader_index)
    assert_snapshot(file_uploader, name="st_file_uploader-multi_file_one_deleted")

    # Delete the remaining file
    app.get_by_test_id("stFileChipDeleteBtn").first.click()
    wait_for_app_run(app)

    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        "No upload", use_inner_text=True
    )


def test_compact_uploader_with_files_snapshot(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Test that the compact file uploader renders correctly with uploaded files."""
    uploader_index = 10  # Compact uploader in narrow column
    file_content1 = b"compact file 1"
    file_content2 = b"compact file 2"
    files = [
        FilePayload(name="compact1.txt", mimeType="text/plain", buffer=file_content1),
        FilePayload(name="compact2.txt", mimeType="text/plain", buffer=file_content2),
    ]

    uploader_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(uploader_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        uploader_dropzone.click()

    file_chooser = fc_info.value
    file_chooser.set_files(files=files)

    wait_for_app_run(app, wait_delay=500)

    file_uploader = app.get_by_test_id("stFileUploader").nth(uploader_index)
    expect(file_uploader.get_by_test_id("stFileChip")).to_have_count(2)

    assert_snapshot(file_uploader, name="st_file_uploader-compact_with_files")


def test_uploads_directory_with_multiple_files(
    app: Page, tmp_path_factory: pytest.TempPathFactory
):
    """Test that directory upload works correctly with multiple files.

    Note: We don't test the visual order of files in the widget because
    the order in which browsers return directory files is non-deterministic.
    We verify functionality by checking that all files are uploaded correctly.
    """
    # Create temporary directory structure with multiple files
    directory_data = [
        {"path": "folder/file1.txt", "content": b"content1"},
        {"path": "folder/file2.py", "content": b"print('hello')"},
        {"path": "folder/subfolder/file3.md", "content": b"# Markdown"},
    ]

    temp_dir = create_temp_directory_with_files(tmp_path_factory, directory_data)

    uploader_index = 3  # Directory uploader index

    file_uploader_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(
        uploader_index
    )
    expect(file_uploader_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_uploader_dropzone.click()

    choose_directory(fc_info.value, temp_dir)

    wait_for_app_run(app, wait_delay=1000)

    # Verify files appear in the widget using the helper function
    expected_files = [
        "upload_dir/folder/file1.txt",
        "upload_dir/folder/file2.py",
        "upload_dir/folder/subfolder/file3.md",
    ]
    verify_uploaded_files_in_widget(app, uploader_index, expected_files, 3)

    # Test deleting files from directory upload
    delete_button = app.get_by_test_id("stFileChipDeleteBtn").first
    expect(delete_button).to_be_visible()
    delete_button.click()
    wait_for_app_run(app)

    # Verify file count decreased
    uploader_text = app.get_by_test_id("stText").nth(uploader_index)
    expect(uploader_text).to_contain_text("Directory contains 2 files:")


def test_directory_upload_with_file_type_filtering(
    app: Page, tmp_path_factory: pytest.TempPathFactory
):
    """Test that directory upload correctly filters files by type.

    Note: We don't test the visual order of files in the widget because
    the order in which browsers return directory files is non-deterministic.
    We verify functionality by checking that files are filtered and uploaded correctly.
    """
    uploader_index = 13  # Restricted directory uploader index

    # Create a temporary directory with test files
    directory_data = [
        {"path": "allowed.txt", "content": b"allowed content"},
        {"path": "disallowed.pdf", "content": b"pdf content"},
        {"path": "another_allowed.txt", "content": b"another txt file"},
        {"path": "nested/deep/file.txt", "content": b"nested file"},
    ]

    temp_dir = create_temp_directory_with_files(tmp_path_factory, directory_data)
    file_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(file_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_dropzone.click()

    choose_directory(fc_info.value, temp_dir)

    wait_for_app_run(app, wait_delay=1000)

    # All 4 files appear as chips: 3 accepted .txt files + 1 rejected .pdf (shown as error chip)
    expected_txt_files = ["allowed.txt", "another_allowed.txt", "nested/deep/file.txt"]
    verify_uploaded_files_in_widget(app, uploader_index, expected_txt_files, 4)

    # Verify the rejected .pdf shows as an error chip
    file_uploader = app.get_by_test_id("stFileUploader").nth(uploader_index)
    expect(file_uploader.get_by_role("alert").first).to_be_visible()


def test_directory_upload_empty_directory(app: Page):
    """Test that directory upload handles empty directories gracefully."""
    uploader_index = 3  # Directory uploader index

    # Click and cancel dialog to simulate empty directory selection
    file_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(file_dropzone).to_be_visible()
    with app.expect_file_chooser():
        file_dropzone.click()

    wait_for_app_run(app, wait_delay=500)

    # Verify empty directory is handled correctly
    uploader_text = app.get_by_test_id("stText").nth(uploader_index)
    expect(uploader_text).to_have_text("No directory upload", use_inner_text=True)


def test_uploads_multiple_files_one_by_one_quickly(app: Page):
    """Test that uploads and deletes multiple files quickly works correctly."""
    file_name1 = "file1.txt"
    file_content1 = b"file1content"

    file_name2 = "file2.txt"
    file_content2 = b"file2content"

    files = [
        FilePayload(name=file_name1, mimeType="text/plain", buffer=file_content1),
        FilePayload(name=file_name2, mimeType="text/plain", buffer=file_content2),
    ]

    uploader_index = 2

    file_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(file_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_dropzone.click()

    file_chooser = fc_info.value
    file_chooser.set_files(files=files[0])

    # The widget should show the name of the uploaded file
    expect(app.get_by_test_id("stFileChipName")).to_have_text(
        file_name1, use_inner_text=True
    )

    with app.expect_file_chooser() as fc_info:
        app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index).click()

    file_chooser = fc_info.value

    with app.expect_request("**/upload_file/**"):
        file_chooser.set_files(files=files[1])

    uploaded_file_names = app.get_by_test_id("stFileChipName")

    # Files appear in insertion order (oldest first)
    file_names = [files[0]["name"], files[1]["name"]]

    for i, element in enumerate(uploaded_file_names.all()):
        expect(element).to_have_text(file_names[i], use_inner_text=True)

    # The script should have printed the contents of the two files into a st.text.
    # This tests that the upload actually went through.
    content = "\n".join(
        [
            files[0]["buffer"].decode("utf-8"),
            files[1]["buffer"].decode("utf-8"),
        ]
    )
    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        content, use_inner_text=True
    )

    # Delete the first file (appears first in insertion order).
    # The second file should still exist.
    file_uploader_delete_btn = app.get_by_test_id("stFileChipDeleteBtn").first
    expect(file_uploader_delete_btn).to_be_visible()
    file_uploader_delete_btn.click()

    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        files[1]["buffer"].decode("utf-8"), use_inner_text=True
    )

    expect(app.get_by_test_id("stMarkdownContainer").nth(5)).to_have_text(
        "True", use_inner_text=True
    )


# NOTE: This test is essentially identical to the one above. The only
# difference is that we add a short delay to uploading the two files to
# ensure that two script runs happen separately (sufficiently rapid widget
# changes will often be batched into a single script run) to test for the
# failure mode in https://github.com/streamlit/streamlit/issues/3531.
def test_uploads_multiple_files_one_by_one_slowly(app: Page):
    """Test that uploads and deletes multiple files slowly works."""
    file_name1 = "file1.txt"
    file_content1 = b"file1content"

    file_name2 = "file2.txt"
    file_content2 = b"file2content"

    files = [
        FilePayload(name=file_name1, mimeType="text/plain", buffer=file_content1),
        FilePayload(name=file_name2, mimeType="text/plain", buffer=file_content2),
    ]

    uploader_index = 2

    file_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(file_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_dropzone.click()

    file_chooser = fc_info.value
    # Here we wait for the first file to be uploaded before uploading the second
    with app.expect_request("**/upload_file/**"):
        file_chooser.set_files(files=files[0])

    # The widget should show the name of the uploaded file
    expect(app.get_by_test_id("stFileChipName")).to_have_text(
        file_name1, use_inner_text=True
    )

    with app.expect_file_chooser() as fc_info:
        app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index).click()

    file_chooser = fc_info.value

    with app.expect_request("**/upload_file/**"):
        file_chooser.set_files(files=files[1])

    uploaded_file_names = app.get_by_test_id("stFileChipName")

    # Files appear in insertion order (oldest first)
    file_names = [files[0]["name"], files[1]["name"]]

    for i, element in enumerate(uploaded_file_names.all()):
        expect(element).to_have_text(file_names[i], use_inner_text=True)

    # The script should have printed the contents of the two files into a st.text.
    # This tests that the upload actually went through.
    content = "\n".join(
        [
            files[0]["buffer"].decode("utf-8"),
            files[1]["buffer"].decode("utf-8"),
        ]
    )
    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        content, use_inner_text=True
    )

    # Delete the first file (appears first in insertion order).
    # The second file should still exist.
    file_uploader_delete_btn = app.get_by_test_id("stFileChipDeleteBtn").first
    expect(file_uploader_delete_btn).to_be_visible()
    file_uploader_delete_btn.click()

    wait_for_app_run(app)

    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        files[1]["buffer"].decode("utf-8"), use_inner_text=True
    )

    expect(app.get_by_test_id("stMarkdownContainer").nth(5)).to_have_text(
        "True", use_inner_text=True
    )


def test_does_not_call_callback_when_not_changed(app: Page):
    """Test that the file uploader does not call a callback when not changed."""
    file_name1 = "example5.txt"
    file_content1 = b"Hello world!"

    uploader_index = 7

    # Script contains counter variable stored in session_state with
    # default value 0. We increment counter inside file_uploader callback
    # Since callback did not called at this moment, counter value should
    # be equal 0

    file_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(file_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_dropzone.click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(
                name=file_name1,
                mimeType="application/json",
                buffer=file_content1,
            )
        ]
    )

    wait_for_app_run(app)

    # Make sure callback called
    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        "1", use_inner_text=True
    )
    rerun_app(app)

    # Counter should be still equal 1
    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        "1", use_inner_text=True
    )


def test_works_inside_form(app: Page):
    """Test that uploading a file inside form works as expected."""
    file_name1 = "form_file1.txt"
    file_content1 = b"form_file1content"

    uploader_index = 4

    file_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(file_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_dropzone.click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(name=file_name1, mimeType="text/plain", buffer=file_content1)
        ]
    )
    wait_for_app_run(app)

    # We should be showing the uploaded file name
    expect(app.get_by_test_id("stFileChipName")).to_have_text(
        file_name1, use_inner_text=True
    )
    # But our uploaded text should contain nothing yet, as we haven't submitted.
    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        "No upload", use_inner_text=True
    )

    # Submit the form
    app.get_by_test_id("stFormSubmitButton").first.locator("button").click()
    wait_for_app_run(app)

    # Now we should see the file's contents
    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        str(file_content1), use_inner_text=True
    )

    # Press the delete button. Again, nothing should happen - we
    # should still see the file's contents.
    app.get_by_test_id("stFileChipDeleteBtn").first.click()
    wait_for_app_run(app)
    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        str(file_content1), use_inner_text=True
    )

    # Submit again. Now the file should be gone.
    app.get_by_test_id("stFormSubmitButton").first.locator("button").click()
    wait_for_app_run(app)

    expect(app.get_by_test_id("stText").nth(uploader_index)).to_have_text(
        "No upload", use_inner_text=True
    )


def test_check_top_level_class(app: Page):
    """Check that the top level class is correctly set."""
    check_top_level_class(app, "stFileUploader")


def test_custom_css_class_via_key(app: Page):
    """Test that the element can have a custom css class via the key argument."""
    expect(get_element_by_key(app, "single")).to_be_visible()


def test_file_uploader_works_with_fragments(app: Page):
    """Test that file uploader works correctly within fragments."""
    file_name1 = "form_file1.txt"
    file_content1 = b"form_file1content"

    expect(app.get_by_text("Runs: 1")).to_be_visible()
    expect(app.get_by_text("File uploader in Fragment: False")).to_be_visible()

    uploader_index = 8

    file_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(file_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_dropzone.click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(name=file_name1, mimeType="text/plain", buffer=file_content1)
        ]
    )
    wait_for_app_run(app)

    expect(app.get_by_text("File uploader in Fragment: True")).to_be_visible()
    expect(app.get_by_text("Runs: 1")).to_be_visible()


def test_file_uploader_upload_error(app: Page, app_base_url: str):
    """Test that the file uploader upload error is correctly logged."""
    # Ensure file upload source request return a 404 status
    app.route(
        build_app_url(app_base_url, path="/_stcore/upload_file/**"),
        lambda route: route.fulfill(
            status=404, headers={"Content-Type": "text/plain"}, body="Not Found"
        ),
    )

    # Capture console messages
    messages = []
    app.on("console", lambda msg: messages.append(msg.text))

    # Navigate to the app
    goto_app(app, app_base_url)

    file_name1 = "file1.txt"
    file_content1 = b"file1content"
    uploader_index = 0

    # Upload a file
    with app.expect_file_chooser() as fc_info:
        app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index).click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(name=file_name1, mimeType="text/plain", buffer=file_content1)
        ]
    )
    wait_for_app_run(app)

    # Wait until the expected error is logged, indicating CLIENT_ERROR was sent
    wait_until(
        app,
        lambda: any(
            "Client Error: File uploader error on file upload" in message
            for message in messages
        ),
    )


def test_file_uploader_delete_error(app: Page, app_base_url: str):
    """Test that the file uploader delete error is correctly logged."""

    # Allow GET requests to pass through, but block DELETE requests
    def allow_file_upload_block_delete(route: Route):
        if route.request.method == "DELETE":
            route.fulfill(
                status=404, headers={"Content-Type": "text/plain"}, body="Not Found"
            )
        else:
            route.fallback()

    # Ensure file upload source request return a 404 status
    app.route(
        build_app_url(app_base_url, path="/_stcore/upload_file/**"),
        allow_file_upload_block_delete,
    )

    # Capture console messages
    messages = []
    app.on("console", lambda msg: messages.append(msg.text))

    # Navigate to the app
    goto_app(app, app_base_url)

    file_name1 = "file1.txt"
    file_content1 = b"file1content"
    uploader_index = 0

    # Upload a file
    with app.expect_file_chooser() as fc_info:
        app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index).click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(name=file_name1, mimeType="text/plain", buffer=file_content1)
        ]
    )
    wait_for_app_run(app)

    # Delete the file
    app.get_by_test_id("stFileChipDeleteBtn").first.click()
    wait_for_app_run(app)

    # Wait until the expected error is logged, indicating CLIENT_ERROR was sent
    wait_until(
        app,
        lambda: any(
            "Client Error: File uploader error on file delete" in message
            for message in messages
        ),
    )


def test_file_uploader_widths(
    app: Page,
    assert_snapshot: ImageCompareFunction,
):
    """Test that file_uploader renders correctly with different width settings."""
    file_uploaders = app.get_by_test_id("stFileUploader")

    expect(file_uploaders).to_have_count(NUM_FILE_UPLOADERS)

    stretch_uploader = file_uploaders.nth(11)
    pixel_width_uploader = file_uploaders.nth(12)

    assert_snapshot(stretch_uploader, name="st_file_uploader-width_stretch")
    assert_snapshot(pixel_width_uploader, name="st_file_uploader-width_300px")


def test_toggle_disable_after_upload_snapshot(
    app: Page, assert_snapshot: ImageCompareFunction
):
    """Upload a file, then disable the uploader and snapshot its disabled visual state."""
    # Index of the toggle uploader is the last one (added at the end of the script)
    uploader_index = 14

    # Upload a file
    file_name = "snap.txt"
    file_content = b"snapshot content"

    file_dropzone = app.get_by_test_id("stFileUploaderDropzone").nth(uploader_index)
    expect(file_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_dropzone.click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[FilePayload(name=file_name, mimeType="text/plain", buffer=file_content)]
    )

    wait_for_app_run(app)

    # Toggle checkbox to disable the uploader (click label since input may be visually hidden)
    app.get_by_test_id("stCheckbox").filter(has_text="Disable toggle uploader").click()
    wait_for_app_run(app)

    # Snapshot the uploader in disabled state with an uploaded file
    toggled_uploader = app.get_by_test_id("stFileUploader").nth(uploader_index)
    expect(toggled_uploader).to_be_visible()
    assert_snapshot(
        toggled_uploader, name="st_file_uploader-toggle_disabled_after_upload"
    )


def test_dynamic_file_uploader_props(app: Page, assert_snapshot: ImageCompareFunction):
    """Test that the file uploader can be updated dynamically while keeping the state."""
    # Find the dynamic file uploader using its key
    dynamic_uploader = get_element_by_key(app, "dynamic_file_uploader_key")
    expect(dynamic_uploader).to_be_visible()

    # Check initial state:
    expect(dynamic_uploader).to_contain_text("Initial dynamic file uploader")
    expect_help_tooltip(app, dynamic_uploader, "initial help")
    expect_prefixed_markdown(app, "Initial uploader value:", "None")

    # Take a snapshot of the initial state:
    assert_snapshot(dynamic_uploader, name="st_file_uploader-dynamic_initial")

    # Upload a file
    file_name = "test_dynamic.txt"
    file_content = b"Dynamic test content"

    file_dropzone = dynamic_uploader.get_by_test_id("stFileUploaderDropzone")
    expect(file_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_dropzone.click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[FilePayload(name=file_name, mimeType="text/plain", buffer=file_content)]
    )

    wait_for_app_run(app)

    # Verify file was uploaded
    expect(dynamic_uploader.get_by_test_id("stFileChipName")).to_have_text(
        file_name, use_inner_text=True
    )

    # Look for the output text showing the file name
    expect_prefixed_markdown(app, "Initial uploader value:", file_name)

    # Toggle to update props (changes sample_rate)
    click_toggle(app, "Update file uploader props")

    # Check that properties have been updated
    expect(dynamic_uploader).to_contain_text("Updated dynamic file uploader")

    # Verify the file is still uploaded (widget state preserved)
    expect(dynamic_uploader.get_by_test_id("stFileChipName")).to_have_text(
        file_name, use_inner_text=True
    )

    # Look for the output text showing the file name with updated label
    expect_prefixed_markdown(app, "Updated uploader value:", file_name)
    # Verify new width:
    expect(dynamic_uploader).to_have_css("width", "300px")

    # Check that the help tooltip is correct:
    expect_help_tooltip(app, dynamic_uploader, "updated help")

    # Take a snapshot of the updated state:
    assert_snapshot(dynamic_uploader, name="st_file_uploader-dynamic_updated")

    # Upload a new file
    file_name = "test_dynamic_2.txt"
    file_content = b"Dynamic test content 2"

    file_dropzone = dynamic_uploader.get_by_test_id("stFileUploaderDropzone")
    expect(file_dropzone).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        file_dropzone.click()

    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[FilePayload(name=file_name, mimeType="text/plain", buffer=file_content)]
    )

    wait_for_app_run(app)

    # Verify file was uploaded
    expect(dynamic_uploader.get_by_test_id("stFileChipName")).to_have_text(
        file_name, use_inner_text=True
    )

    # Look for the output text showing the file name with updated label
    expect_prefixed_markdown(app, "Updated uploader value:", file_name)


def test_file_uploader_type_shortcuts(app: Page):
    """Test that file type shortcuts and MIME types display correctly in instructions."""
    file_uploaders = app.get_by_test_id("stFileUploader")
    expect(file_uploaders).to_have_count(NUM_FILE_UPLOADERS)

    # Index 17: Image shortcut type uploader (type="image")
    image_shortcut_uploader = get_element_by_key(app, "image_shortcut")
    expect(image_shortcut_uploader).to_be_visible()

    # Verify the instructions show "image" (not "image/*")
    image_shortcut_instructions = image_shortcut_uploader.get_by_test_id(
        "stFileUploaderDropzoneInstructions"
    )
    expect(image_shortcut_instructions).to_contain_text("image")
    # Ensure it doesn't show the raw MIME wildcard
    expect(image_shortcut_instructions).not_to_contain_text("image/*")

    # Index 18: Mixed types uploader (type=["audio", "application/pdf", ".json"])
    mixed_types_uploader = get_element_by_key(app, "mixed_types")
    expect(mixed_types_uploader).to_be_visible()

    mixed_types_instructions = mixed_types_uploader.get_by_test_id(
        "stFileUploaderDropzoneInstructions"
    )
    # Verify all types are displayed correctly:
    # - "audio" shortcut should display as "audio" (not "audio/*")
    # - "application/pdf" MIME type should display as is
    # - ".json" extension should display as "JSON"
    expect(mixed_types_instructions).to_contain_text("audio")
    expect(mixed_types_instructions).to_contain_text("application/pdf")
    expect(mixed_types_instructions).to_contain_text("JSON")
    # Ensure shortcuts don't show raw MIME wildcard
    expect(mixed_types_instructions).not_to_contain_text("audio/*")


def test_file_uploader_extension_deduplication(app: Page):
    """Test that equivalent file extensions (e.g., JPG/JPEG) are deduplicated in display.

    Issue #11991: When user specifies ".jpg", backend normalization may produce both
    ".jpg" and ".jpeg", but the UI should only show "JPG" (the preferred form).
    """
    # Test JPG deduplication
    jpg_uploader = get_element_by_key(app, "jpg_dedup")
    expect(jpg_uploader).to_be_visible()

    jpg_instructions = jpg_uploader.get_by_test_id("stFileUploaderDropzoneInstructions")
    # Should show "JPG" only, not both "JPG" and "JPEG"
    expect(jpg_instructions).to_contain_text("JPG")
    expect(jpg_instructions).not_to_contain_text("JPEG")

    # Test multiple paired extensions
    multiple_paired_uploader = get_element_by_key(app, "multiple_paired_dedup")
    expect(multiple_paired_uploader).to_be_visible()

    multiple_paired_instructions = multiple_paired_uploader.get_by_test_id(
        "stFileUploaderDropzoneInstructions"
    )
    # Should show "JPG, TIF, PDF" - each pair deduplicated
    expect(multiple_paired_instructions).to_contain_text("JPG")
    expect(multiple_paired_instructions).to_contain_text("TIF")
    expect(multiple_paired_instructions).to_contain_text("PDF")
    # Should NOT show the alternate forms
    expect(multiple_paired_instructions).not_to_contain_text("JPEG")
    expect(multiple_paired_instructions).not_to_contain_text("TIFF")


def test_file_uploader_on_change_ignore(app: Page):
    """Test that on_change='ignore' suppresses rerun and sends value on next rerun."""
    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect_prefixed_markdown(app, "Ignore file value:", "None")

    ignore_uploader = get_element_by_key(app, "ignore_file")

    file_name1 = "file1.txt"
    file_content1 = b"file1content"
    file_name2 = "file2.txt"
    file_content2 = b"file2content"

    with app.expect_file_chooser() as fc_info:
        ignore_uploader.get_by_test_id("stFileUploaderDropzone").click()
    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(name=file_name1, mimeType="text/plain", buffer=file_content1)
        ]
    )

    expect(ignore_uploader.get_by_test_id("stFileChipName")).to_have_text(
        file_name1, use_inner_text=True
    )
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 1", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 2", exact=True)).not_to_be_visible()
    expect(ignore_uploader.get_by_test_id("stFileChipName")).to_have_text(
        file_name1, use_inner_text=True
    )
    expect_prefixed_markdown(app, "Ignore file value:", "None")

    app.get_by_role("button", name="Apply ignore file", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect(app.get_by_text("Ignore file value: file1.txt", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Applied ignore file value: file1.txt", exact=True)
    ).to_be_visible()

    with app.expect_file_chooser() as fc_info:
        ignore_uploader.get_by_test_id("stFileUploaderDropzone").click()
    file_chooser = fc_info.value
    file_chooser.set_files(
        files=[
            FilePayload(name=file_name2, mimeType="text/plain", buffer=file_content2)
        ]
    )

    expect(ignore_uploader.get_by_test_id("stFileChipName")).to_have_text(
        file_name2, use_inner_text=True
    )
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 2", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 3", exact=True)).not_to_be_visible()
    expect(app.get_by_text("Ignore file value: file1.txt", exact=True)).to_be_visible()

    app.get_by_role("button", name="Apply ignore file", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Ignore file value: file2.txt", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Applied ignore file value: file2.txt", exact=True)
    ).to_be_visible()

    ignore_uploader.get_by_test_id("stFileChipDeleteBtn").click()
    expect(ignore_uploader.get_by_test_id("stFileChip")).not_to_be_visible()
    wait_for_app_run(app)

    expect(app.get_by_text("Runs: 3", exact=True)).to_be_visible()
    expect(app.get_by_text("Runs: 4", exact=True)).not_to_be_visible()
    expect(app.get_by_text("Ignore file value: file2.txt", exact=True)).to_be_visible()

    app.get_by_role("button", name="Apply ignore file", exact=True).click()
    wait_for_app_run(app)

    expect(app.get_by_text("Ignore file value: None", exact=True)).to_be_visible()
    expect(
        app.get_by_text("Applied ignore file value: None", exact=True)
    ).to_be_visible()


def test_uploaded_file_path(app: Page):
    """Test that UploadedFile.path gives a stable copy with the upload's name and bytes."""
    path_uploader = get_element_by_key(app, "path_file")

    with app.expect_file_chooser() as fc_info:
        path_uploader.get_by_test_id("stFileUploaderDropzone").click()
    fc_info.value.set_files(
        files=[
            FilePayload(
                name="report.final.CSV", mimeType="text/csv", buffer=b"a,b\n1,2\n"
            )
        ]
    )
    wait_for_app_run(app)

    expect_prefixed_markdown(app, "Path name:", "report.final.CSV")
    expect_prefixed_markdown(app, "Path matches upload:", "True")
    expect_prefixed_markdown(app, "Path stable across reruns:", "True")

    rerun_app(app)

    expect_prefixed_markdown(app, "Path stable across reruns:", "True")
    expect(app.get_by_test_id("stException")).not_to_be_attached()

    # The test runs on the server's machine, so it can check the copy on disk.
    copy_path = Path(
        get_element_by_key(app, "path_copy").get_by_test_id("stText").inner_text()
    )
    assert copy_path.is_file()

    path_uploader.get_by_test_id("stFileChipDeleteBtn").click()
    wait_for_app_run(app)

    # Removing the file deletes the copy together with its directory.
    wait_until(app, lambda: not copy_path.parent.exists())
