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

import asyncio
import os
import unittest
from typing import TYPE_CHECKING
from unittest import mock

import pytest

from streamlit.watcher import polling_path_watcher

if TYPE_CHECKING:
    from pathlib import Path


class PollingPathWatcherTest(unittest.TestCase):
    """Test PollingPathWatcher."""

    def setUp(self):
        super().setUp()
        self.util_patch = mock.patch("streamlit.watcher.polling_path_watcher.util")
        self.util_mock = self.util_patch.start()

        # Patch PollingPathWatcher's thread pool executor. We want to do
        # all of our test polling on the test thread, so we accumulate
        # tasks here and run them manually via `_run_executor_tasks`.
        self._executor_tasks = []
        self.executor_patch = mock.patch(
            "streamlit.watcher.polling_path_watcher.PollingPathWatcher._executor",
        )
        executor_mock = self.executor_patch.start()
        executor_mock.submit = self._submit_executor_task

        # Patch PollingPathWatcher's `time.sleep` to no-op, so that the tasks
        # submitted to our mock executor don't block.
        self.sleep_patch = mock.patch(
            "streamlit.watcher.polling_path_watcher.time.sleep"
        )
        self.sleep_patch.start()

    def tearDown(self):
        super().tearDown()
        self.util_patch.stop()
        self.executor_patch.stop()
        self.sleep_patch.stop()

    def _submit_executor_task(self, task):
        """Submit a new task to our mock executor."""
        self._executor_tasks.append(task)

    def _run_executor_tasks(self):
        """Run all tasks that have been submitted to our mock executor."""
        tasks = self._executor_tasks
        self._executor_tasks = []
        for task in tasks:
            task()

    def test_file_watch_and_callback(self):
        """Test that when a file is modified, the callback is called."""
        callback = mock.Mock()

        self.util_mock.path_modification_time = lambda *args: 101.0
        self.util_mock.calc_hash_with_blocking_retries = lambda _, **kwargs: "1"

        watcher = polling_path_watcher.PollingPathWatcher(
            "/this/is/my/file.py", callback
        )

        self._run_executor_tasks()
        callback.assert_not_called()

        self.util_mock.path_modification_time = lambda *args: 102.0
        self.util_mock.calc_hash_with_blocking_retries = lambda _, **kwargs: "2"

        self._run_executor_tasks()
        callback.assert_called_once()

        watcher.close()

    def test_callback_not_called_if_same_mtime(self):
        """Test that we ignore files with same mtime."""
        callback = mock.Mock()

        self.util_mock.path_modification_time = lambda *args: 101.0
        self.util_mock.calc_hash_with_blocking_retries = lambda _, **kwargs: "1"

        watcher = polling_path_watcher.PollingPathWatcher(
            "/this/is/my/file.py", callback
        )

        self._run_executor_tasks()
        callback.assert_not_called()

        # Same mtime!
        self.util_mock.calc_hash_with_blocking_retries = lambda _, **kwargs: "2"

        # This is the test:
        self._run_executor_tasks()
        callback.assert_not_called()

        watcher.close()

    def test_callback_called_if_modification_time_0(self):
        """Test that callback are executed anyway even if modification time is 0.0"""
        callback = mock.Mock()

        self.util_mock.path_modification_time = lambda *args: 0.0
        self.util_mock.calc_hash_with_blocking_retries = lambda _, **kwargs: "11"

        watcher = polling_path_watcher.PollingPathWatcher(
            "/this/is/my/folder/", callback
        )

        self._run_executor_tasks()
        callback.assert_not_called()

        # Same mtime!
        self.util_mock.calc_hash_with_blocking_retries = lambda _, **kwargs: "22"

        # This is the test:
        self._run_executor_tasks()
        callback.assert_called()

        watcher.close()

    def test_callback_not_called_if_same_hash(self):
        """Test that we ignore files with same content hash."""
        callback = mock.Mock()

        self.util_mock.path_modification_time = lambda *args: 101.0
        self.util_mock.calc_hash_with_blocking_retries = lambda _, **kwargs: "1"

        watcher = polling_path_watcher.PollingPathWatcher(
            "/this/is/my/file.py", callback
        )

        self._run_executor_tasks()
        callback.assert_not_called()

        self.util_mock.path_modification_time = lambda *args: 102.0
        # Same hash

        # This is the test:
        self._run_executor_tasks()
        callback.assert_not_called()

        watcher.close()

    def test_kwargs_plumbed_to_calc_hash(self):
        """Test that we pass the glob_pattern and allow_nonexistent kwargs to
        calc_hash_with_blocking_retries.

        `PollingPathWatcher`s can be created with optional kwargs allowing
        the caller to specify what types of files to watch (when watching a
        directory) and whether to allow watchers on paths with no files/dirs.
        This test ensures that these optional parameters make it to our hash
        calculation helpers across different on_changed events.
        """
        callback = mock.Mock()

        self.util_mock.path_modification_time = lambda *args: 101.0
        self.util_mock.calc_hash_with_blocking_retries = mock.Mock(return_value="1")

        watcher = polling_path_watcher.PollingPathWatcher(
            "/this/is/my/dir",
            callback,
            glob_pattern="*.py",
            allow_nonexistent=True,
        )

        self._run_executor_tasks()
        callback.assert_not_called()
        _, kwargs = self.util_mock.calc_hash_with_blocking_retries.call_args
        assert kwargs == {"glob_pattern": "*.py", "allow_nonexistent": True}

        self.util_mock.path_modification_time = lambda *args: 102.0
        self.util_mock.calc_hash_with_blocking_retries = mock.Mock(return_value="2")

        self._run_executor_tasks()
        callback.assert_called_once()
        _, kwargs = self.util_mock.calc_hash_with_blocking_retries.call_args
        assert kwargs == {"glob_pattern": "*.py", "allow_nonexistent": True}

        watcher.close()

    def test_multiple_watchers_same_file(self):
        """Test that we can have multiple watchers of the same file."""
        filename = "/this/is/my/file.py"

        mod_count = [0.0]

        def modify_mock_file():
            self.util_mock.path_modification_time = lambda *args: mod_count[0]
            self.util_mock.calc_hash_with_blocking_retries = lambda _, **kwargs: (
                f"{mod_count[0]}"
            )

            mod_count[0] += 1.0

        modify_mock_file()

        callback1 = mock.Mock()
        callback2 = mock.Mock()

        watcher1 = polling_path_watcher.PollingPathWatcher(filename, callback1)
        watcher2 = polling_path_watcher.PollingPathWatcher(filename, callback2)

        self._run_executor_tasks()

        callback1.assert_not_called()
        callback2.assert_not_called()

        # "Modify" our file
        modify_mock_file()
        self._run_executor_tasks()

        assert callback1.call_count == 1
        assert callback2.call_count == 1

        # Close watcher1. Only watcher2's callback should be called after this.
        watcher1.close()

        # Modify our file again
        modify_mock_file()
        self._run_executor_tasks()

        assert callback1.call_count == 1
        assert callback2.call_count == 2

        watcher2.close()

        # Modify our file a final time
        modify_mock_file()

        # Both watchers are now closed, so their callback counts
        # should not have increased.
        assert callback1.call_count == 1
        assert callback2.call_count == 2

    def test_close_all_logs_a_debug_message(self) -> None:
        """close_all is a no-op kept for interface parity but emits a debug log."""
        with mock.patch.object(polling_path_watcher._LOGGER, "debug") as mock_debug:
            polling_path_watcher.PollingPathWatcher.close_all()

        mock_debug.assert_called_once_with("Watcher closed")

    def test_repr_includes_class_name(self) -> None:
        """__repr__ identifies the watcher class."""
        self.util_mock.path_modification_time = lambda *args: 101.0
        self.util_mock.calc_hash_with_blocking_retries = lambda _, **kwargs: "1"

        watcher = polling_path_watcher.PollingPathWatcher(
            "/this/is/my/file.py", mock.Mock()
        )

        try:
            assert "PollingPathWatcher" in repr(watcher)
        finally:
            watcher.close()

    def test_detects_file_creation_and_modification_with_allow_nonexistent(
        self,
    ) -> None:
        """Test watching a nonexistent file detects both creation and modification.

        This tests the scenario where:
        1. config.toml doesn't exist at startup
        2. User creates config.toml → callback triggered
        3. User modifies config.toml → callback triggered again

        This ensures the polling watcher properly handles allow_nonexistent=True
        for file paths (not just directories).
        """
        callback = mock.Mock()

        # Initially file doesn't exist: modification_time=0.0, hash based on path
        self.util_mock.path_modification_time = mock.Mock(return_value=0.0)
        self.util_mock.calc_hash_with_blocking_retries = mock.Mock(
            return_value="nonexistent_hash"
        )

        watcher = polling_path_watcher.PollingPathWatcher(
            "/app/.streamlit/config.toml",
            callback,
            allow_nonexistent=True,
        )

        # Verify allow_nonexistent was passed to initial calculations
        _, kwargs = self.util_mock.path_modification_time.call_args
        assert kwargs == {}  # path_modification_time uses positional arg
        args = self.util_mock.path_modification_time.call_args[0]
        assert args[1] is True  # allow_nonexistent

        _, kwargs = self.util_mock.calc_hash_with_blocking_retries.call_args
        assert kwargs["allow_nonexistent"] is True

        self._run_executor_tasks()
        callback.assert_not_called()

        # Step 1: Simulate file being created
        self.util_mock.path_modification_time = mock.Mock(return_value=101.0)
        self.util_mock.calc_hash_with_blocking_retries = mock.Mock(
            return_value="initial_content_hash"
        )

        self._run_executor_tasks()

        # Callback SHOULD be triggered (file was created)
        assert callback.call_count == 1

        # Step 2: Simulate file being modified
        self.util_mock.path_modification_time = mock.Mock(return_value=102.0)
        self.util_mock.calc_hash_with_blocking_retries = mock.Mock(
            return_value="modified_content_hash"
        )

        self._run_executor_tasks()

        # Callback SHOULD be triggered again (file was modified)
        assert callback.call_count == 2

        watcher.close()


@pytest.mark.usefixtures("emscripten_without_threads")
@pytest.mark.anyio
async def test_polls_on_the_event_loop_on_emscripten(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """On Emscripten (Pyodide), polling runs on the event loop, not a thread."""
    monkeypatch.setattr(polling_path_watcher, "_POLLING_PERIOD_SECS", 0.01)
    watched_file = tmp_path / "app.py"
    watched_file.write_text("a")
    changed_paths: list[str] = []

    # The fixture makes any thread start raise, so the executor would fail here.
    watcher = polling_path_watcher.PollingPathWatcher(
        str(watched_file), changed_paths.append
    )
    await asyncio.sleep(0.05)
    assert changed_paths == []

    watched_file.write_text("b")
    modification_time = watched_file.stat().st_mtime + 10
    os.utime(watched_file, (modification_time, modification_time))
    await asyncio.sleep(0.05)
    assert changed_paths == [str(watched_file)]

    watcher.close()
    watched_file.write_text("c")
    os.utime(watched_file, (modification_time + 10, modification_time + 10))
    await asyncio.sleep(0.05)
    # Anti-regression: a closed watcher stops polling.
    assert changed_paths == [str(watched_file)]
