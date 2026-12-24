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

"""streamlit.LocalSourcesWatcher unit test."""

from __future__ import annotations

import _imp
import contextlib
import importlib
import importlib.abc
import importlib.util
import os
import pathlib
import pickle
import sys
import tempfile
import threading
import time
import types
import unittest
import weakref
from concurrent.futures import Future
from importlib import _bootstrap
from typing import TYPE_CHECKING, Any
from unittest.mock import MagicMock, call, patch

import pytest

import tests.streamlit.watcher.test_data.dummy_module1 as DUMMY_MODULE_1
import tests.streamlit.watcher.test_data.dummy_module2 as DUMMY_MODULE_2
import tests.streamlit.watcher.test_data.misbehaved_module as MISBEHAVED_MODULE
import tests.streamlit.watcher.test_data.nested_module_child as NESTED_MODULE_CHILD
import tests.streamlit.watcher.test_data.nested_module_parent as NESTED_MODULE_PARENT
from streamlit import config
from streamlit.runtime.pages_manager import PagesManager
from streamlit.watcher import local_sources_watcher
from streamlit.watcher.path_watcher import NoOpPathWatcher, _is_watchdog_available

if TYPE_CHECKING:
    from collections.abc import Generator, Iterator
    from importlib.machinery import ModuleSpec

SCRIPT_PATH = os.path.join(
    os.path.dirname(__file__), "test_data", "not_a_real_script.py"
)

DUMMY_MODULE_1_FILE = os.path.abspath(DUMMY_MODULE_1.__file__)
DUMMY_MODULE_2_FILE = os.path.abspath(DUMMY_MODULE_2.__file__)

NESTED_MODULE_CHILD_FILE = os.path.abspath(NESTED_MODULE_CHILD.__file__)


def NOOP_CALLBACK(_filepath):
    pass


@pytest.fixture(autouse=True)
def _clear_shared_module_paths() -> Iterator[None]:
    """Isolate the process-wide module path cache per test."""
    local_sources_watcher._watchable_module_paths.clear()
    yield
    local_sources_watcher._watchable_module_paths.clear()


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
class LocalSourcesWatcherTest(unittest.TestCase):
    def setUp(self):
        modules = [
            "DUMMY_MODULE_1",
            "DUMMY_MODULE_2",
            "MISBEHAVED_MODULE",
            "NESTED_MODULE_PARENT",
            "NESTED_MODULE_CHILD",
        ]

        the_globals = globals()

        # The eviction queue and its change record are process-wide, so
        # isolate them per test.
        for shared in (
            local_sources_watcher._pending_evictions,
            local_sources_watcher._queued_evictions_by_path,
        ):
            shared.clear()
            self.addCleanup(shared.clear)

        for name in modules:
            with contextlib.suppress(Exception):
                del sys.modules[the_globals[name].__name__]

            with contextlib.suppress(Exception):
                del sys.modules[name]

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_just_script(self, fob):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        fob.assert_called_once()
        args, _ = fob.call_args
        assert os.path.realpath(args[0]) == os.path.realpath(SCRIPT_PATH)
        method_type = type(self.setUp)
        assert type(args[1]) is method_type

        fob.reset_mock()
        lsw.update_watched_modules()
        lsw.update_watched_modules()
        lsw.update_watched_modules()
        lsw.update_watched_modules()

        assert fob.call_count == 1  # __init__.py

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_permission_error(self, fob):
        fob.side_effect = PermissionError("This error should be caught!")
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_script_and_2_modules_at_once(self, fob):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        fob.assert_called_once()

        sys.modules["DUMMY_MODULE_1"] = DUMMY_MODULE_1
        sys.modules["DUMMY_MODULE_2"] = DUMMY_MODULE_2

        fob.reset_mock()
        lsw.update_watched_modules()

        assert fob.call_count == 3  # dummy modules and __init__.py

        method_type = type(self.setUp)

        call_args_list = sort_args_list(fob.call_args_list)

        args, _ = call_args_list[0]
        assert "__init__.py" in args[0]
        args, _ = call_args_list[1]
        assert args[0] == DUMMY_MODULE_1_FILE
        assert type(args[1]) is method_type
        args, _ = call_args_list[2]
        assert args[0] == DUMMY_MODULE_2_FILE
        assert type(args[1]) is method_type

        fob.reset_mock()
        lsw.update_watched_modules()

        assert fob.call_count == 0

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_script_and_2_modules_in_series(self, fob):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        fob.assert_called_once()

        sys.modules["DUMMY_MODULE_1"] = DUMMY_MODULE_1
        fob.reset_mock()

        lsw.update_watched_modules()

        assert fob.call_count == 2  # dummy module and __init__.py

        method_type = type(self.setUp)

        call_args_list = sort_args_list(fob.call_args_list)

        args, _ = call_args_list[0]
        assert "__init__.py" in args[0]

        args, _ = call_args_list[1]
        assert args[0] == DUMMY_MODULE_1_FILE
        assert type(args[1]) is method_type

        sys.modules["DUMMY_MODULE_2"] = DUMMY_MODULE_2
        fob.reset_mock()
        lsw.update_watched_modules()

        args, _ = fob.call_args
        assert args[0] == DUMMY_MODULE_2_FILE
        assert type(args[1]) is method_type

        fob.assert_called_once()

    @patch("streamlit.watcher.local_sources_watcher._LOGGER")
    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_misbehaved_module(self, fob, patched_logger):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        fob.assert_called_once()

        sys.modules["MISBEHAVED_MODULE"] = MISBEHAVED_MODULE.MisbehavedModule
        fob.reset_mock()
        lsw.update_watched_modules()

        fob.assert_called_once()  # Just __init__.py

        # Check that the warning was called with the expected message
        patched_logger.warning.assert_called_once_with(
            "Examining the path of %s raised:",
            "MisbehavedModule",
            exc_info=True,
        )

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_nested_module_parent_unloaded(self, fob):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        fob.assert_called_once()

        with patch(
            "sys.modules",
            {
                "DUMMY_MODULE_1": DUMMY_MODULE_1,
                "NESTED_MODULE_PARENT": NESTED_MODULE_PARENT,
                "NESTED_MODULE_CHILD": NESTED_MODULE_CHILD,
            },
        ):
            lsw.update_watched_modules()

            # Simulate a change to the child module
            lsw.on_path_changed(NESTED_MODULE_CHILD_FILE)

            # Eviction is deferred until the next script run boundary.
            assert "NESTED_MODULE_CHILD" in sys.modules
            assert "NESTED_MODULE_PARENT" in sys.modules
            lsw.flush_pending_evictions()
            assert "NESTED_MODULE_CHILD" not in sys.modules
            assert "NESTED_MODULE_PARENT" not in sys.modules

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_config_blacklist(self, fob):
        """Test server.folderWatchBlacklist"""
        prev_blacklist = config.get_option("server.folderWatchBlacklist")

        config.set_option(
            "server.folderWatchBlacklist", [os.path.dirname(DUMMY_MODULE_1.__file__)]
        )

        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        fob.assert_called_once()

        sys.modules["DUMMY_MODULE_1"] = DUMMY_MODULE_1
        fob.reset_mock()

        lsw.update_watched_modules()

        fob.assert_not_called()

        # Reset the config object.
        config.set_option("server.folderWatchBlacklist", prev_blacklist)

    def test_config_watcherType(self):
        """Test server.fileWatcherType"""

        config.set_option("server.fileWatcherType", "none")
        assert (
            local_sources_watcher.get_default_path_watcher_class().__name__
            == "NoOpPathWatcher"
        )

        config.set_option("server.fileWatcherType", "poll")
        assert (
            local_sources_watcher.get_default_path_watcher_class().__name__
            == "PollingPathWatcher"
        )

        config.set_option("server.fileWatcherType", "watchdog")
        assert local_sources_watcher.get_default_path_watcher_class().__name__ == (
            "EventBasedPathWatcher" if _is_watchdog_available() else "NoOpPathWatcher"
        )

        config.set_option("server.fileWatcherType", "auto")
        assert local_sources_watcher.get_default_path_watcher_class() is not None

        if sys.modules["streamlit.watcher.event_based_path_watcher"] is not None:
            assert (
                local_sources_watcher.get_default_path_watcher_class().__name__
                == "EventBasedPathWatcher"
            )
        else:
            assert (
                local_sources_watcher.get_default_path_watcher_class().__name__
                == "PollingPathWatcher"
            )

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher", new=NoOpPathWatcher)
    def test_does_nothing_if_NoOpPathWatcher(self):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)
        lsw.update_watched_modules()
        assert len(lsw._watched_modules) == 0

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_namespace_package_unloaded(self, fob):
        import tests.streamlit.watcher.test_data.namespace_package as pkg

        pkg_path = os.path.abspath(pkg.__path__._path[0])

        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        fob.assert_called_once()

        with patch("sys.modules", {"pkg": pkg}):
            lsw.update_watched_modules()

            # Simulate a change to the child module
            lsw.on_path_changed(pkg_path)

            assert "pkg" in sys.modules
            lsw.flush_pending_evictions()
            assert "pkg" not in sys.modules

        del sys.modules["tests.streamlit.watcher.test_data.namespace_package"]

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_namespace_partial_eviction_evicts_unwatched_children(self, fob):
        """Unwatched site-packages children are evicted with the namespace parent.

        When a PEP 420 namespace spans watched local code and blacklisted paths,
        only watched modules were previously removed from sys.modules; orphaned
        children broke attribute access on the re-created parent after rerun.
        """
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        myns = types.ModuleType("myns")
        myns_core = types.ModuleType("myns.core")
        myns_spec = types.ModuleType("myns.spec")

        trigger_path = os.path.realpath(NESTED_MODULE_CHILD_FILE)
        script_real = os.path.realpath(SCRIPT_PATH)
        lsw._watched_modules = {
            trigger_path: local_sources_watcher.WatchedModule(MagicMock(), "myns.core"),
            script_real: local_sources_watcher.WatchedModule(MagicMock(), "myns"),
        }

        myns_extra = types.ModuleType("myns_extra")

        with patch.dict(
            sys.modules,
            {
                "myns": myns,
                "myns.core": myns_core,
                "myns.spec": myns_spec,
                "myns_extra": myns_extra,
            },
        ):
            lsw.on_path_changed(trigger_path)

            assert "myns" in sys.modules
            assert "myns.core" in sys.modules
            assert "myns.spec" in sys.modules
            assert "myns_extra" in sys.modules
            lsw.flush_pending_evictions()
            assert "myns" not in sys.modules
            assert "myns.core" not in sys.modules
            assert "myns.spec" not in sys.modules
            assert "myns_extra" in sys.modules

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_module_caching(self, _fob):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        register = MagicMock()
        lsw._register_necessary_watchers = register

        # Updates modules on first run
        lsw.update_watched_modules()
        register.assert_called_once()

        # Skips update when module list hasn't changed
        register.reset_mock()
        lsw.update_watched_modules()
        register.assert_not_called()

        # Invalidates cache when a new module is imported
        register.reset_mock()
        sys.modules["DUMMY_MODULE_2"] = DUMMY_MODULE_2
        lsw.update_watched_modules()
        register.assert_called_once()

        # Skips update when new module is part of cache
        register.reset_mock()
        lsw.update_watched_modules()
        register.assert_not_called()

    @patch(
        "streamlit.runtime.pages_manager.PagesManager.get_pages",
        MagicMock(
            return_value={
                "someHash1": {
                    "page_name": "streamlit_app",
                    "script_path": "streamlit_app.py",
                },
                "someHash2": {
                    "page_name": "streamlit_app2",
                    "script_path": "streamlit_app2.py",
                },
            }
        ),
    )
    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_watches_all_page_scripts(self, fob):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        args1, _ = fob.call_args_list[0]
        args2, _ = fob.call_args_list[1]
        assert os.path.basename(args1[0]) == "streamlit_app.py"
        assert os.path.basename(args2[0]) == "streamlit_app2.py"

    @patch(
        "streamlit.runtime.pages_manager.PagesManager.get_pages",
        MagicMock(
            side_effect=[
                {
                    "someHash1": {
                        "page_name": "streamlit_app",
                        "script_path": "streamlit_app.py",
                    },
                    "someHash2": {
                        "page_name": "streamlit_app2",
                        "script_path": "streamlit_app2.py",
                    },
                },
                {
                    "someHash1": {
                        "page_name": "streamlit_app",
                        "script_path": "streamlit_app.py",
                    },
                    "someHash3": {
                        "page_name": "streamlit_app3",
                        "script_path": "streamlit_app3.py",
                    },
                },
            ]
        ),
    )
    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_watches_new_page_scripts(self, fob):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        args1, _ = fob.call_args_list[0]
        args2, _ = fob.call_args_list[1]

        assert os.path.basename(args1[0]) == "streamlit_app.py"
        assert os.path.basename(args2[0]) == "streamlit_app2.py"

        lsw.update_watched_pages()
        args3, _ = fob.call_args_list[2]
        assert os.path.basename(args3[0]) == "streamlit_app3.py"

    @patch(
        "streamlit.runtime.pages_manager.PagesManager.get_pages",
        MagicMock(
            side_effect=[
                {
                    "someHash1": {
                        "page_name": "page1",
                        "script_path": "page1.py",
                    },
                    "someHash2": {
                        "page_name": "page2",
                        "script_path": "page2.py",
                    },
                },
                {
                    "someHash1": {
                        "page_name": "page1",
                        "script_path": "page1.py",
                    },
                    "someHash3": {
                        "page_name": "page3",
                        "script_path": "page3.py",
                    },
                },
            ]
        ),
    )
    @patch("streamlit.watcher.local_sources_watcher.PathWatcher", MagicMock())
    def test_watches_union_of_page_scripts(self):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        assert len(lsw._watched_pages) == 2
        assert "page1.py" in ",".join(lsw._watched_pages)
        assert "page2.py" in ",".join(lsw._watched_pages)

        def isfile_mock(x):
            return True

        with patch("os.path.isfile", wraps=isfile_mock):
            lsw.update_watched_pages()
            assert len(lsw._watched_pages) == 3
            assert "page1.py" in ",".join(lsw._watched_pages)
            assert "page2.py" in ",".join(lsw._watched_pages)
            assert "page3.py" in ",".join(lsw._watched_pages)

    @patch(
        "streamlit.runtime.pages_manager.PagesManager.get_pages",
        MagicMock(
            side_effect=[
                {
                    "someHash1": {
                        "page_name": "page1",
                        "script_path": "page1.py",
                    },
                    "someHash2": {
                        "page_name": "page2",
                        "script_path": "page2.py",
                    },
                },
                {
                    "someHash1": {
                        "page_name": "page1",
                        "script_path": "page1.py",
                    },
                    "someHash3": {
                        "page_name": "page3",
                        "script_path": "page3.py",
                    },
                },
            ]
        ),
    )
    @patch("streamlit.watcher.local_sources_watcher.PathWatcher", MagicMock())
    def test_unwatches_invalid_page_script_paths(self):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        assert len(lsw._watched_pages) == 2
        assert "page1.py" in ",".join(lsw._watched_pages)
        assert "page2.py" in ",".join(lsw._watched_pages)

        def isfile_mock(x):
            return "page2.py" not in x

        with patch("os.path.isfile", wraps=isfile_mock):
            lsw.update_watched_pages()
            assert len(lsw._watched_pages) == 2
            assert "page1.py" in ",".join(lsw._watched_pages)
            assert "page3.py" in ",".join(lsw._watched_pages)

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_passes_filepath_to_callback(self, fob):
        saved_filepath = None

        def callback(filepath):
            nonlocal saved_filepath

            saved_filepath = filepath

        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(callback)

        # Simulate a change to the report script
        lsw.on_path_changed(SCRIPT_PATH)

        assert saved_filepath == SCRIPT_PATH

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_extended_windows_path_matches_watched_file(self, _fob):
        """Test that an extended-length Windows path matches a watched file."""
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        callback = MagicMock()
        lsw.register_file_change_callback(callback)
        watched_path = r"C:\project\module.py"
        changed_path = r"\\?\C:\project\module.py"
        lsw._watched_modules = {
            watched_path: local_sources_watcher.WatchedModule(MagicMock(), None)
        }

        with (
            patch.object(
                local_sources_watcher.os.path, "realpath", side_effect=lambda p: p
            ),
            patch.object(local_sources_watcher.util.env_util, "IS_WINDOWS", True),
        ):
            lsw.on_path_changed(changed_path)

        callback.assert_called_once_with(changed_path)

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_extended_windows_path_matches_watched_directory(self, _fob):
        """Test that an extended-length Windows path matches a watched directory."""
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        callback = MagicMock()
        lsw.register_file_change_callback(callback)
        watched_path = r"C:\project"
        changed_path = r"\\?\C:\project\__pycache__\module.pyc"
        lsw._watched_modules = {
            watched_path: local_sources_watcher.WatchedModule(MagicMock(), None)
        }

        with (
            patch.object(
                local_sources_watcher.os.path, "realpath", side_effect=lambda p: p
            ),
            patch.object(local_sources_watcher.os.path, "isdir", return_value=True),
            patch.object(local_sources_watcher.util.env_util, "IS_WINDOWS", True),
        ):
            lsw.on_path_changed(changed_path)

        callback.assert_called_once_with(changed_path)

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    @patch("os.path.isdir")
    def test_folder_watch_list(self, mock_isdir, mock_path_watcher):
        watch_folders = ["/watch/path1", "/watch/path2"]
        config.set_option("server.folderWatchList", watch_folders)

        mock_isdir.return_value = True

        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(NOOP_CALLBACK)

        # Check that PathWatcher was called for the main script and each directory
        # with the glob_pattern
        expected_calls = [
            # Watcher for the main script file (always created)
            call(
                lsw._main_script_path,
                lsw.on_path_changed,
                glob_pattern=None,
                allow_nonexistent=False,
            ),
            # Watchers for the specified folders
            call(
                "/watch/path1",
                lsw.on_path_changed,
                glob_pattern="**/*",
                allow_nonexistent=False,
            ),
            call(
                "/watch/path2",
                lsw.on_path_changed,
                glob_pattern="**/*",
                allow_nonexistent=False,
            ),
        ]

        # Check if all expected calls were made, regardless of order or extra calls
        actual_calls = mock_path_watcher.call_args_list
        assert expected_calls[1] in actual_calls
        assert expected_calls[2] in actual_calls

        # Simulate file changes in watched directories
        test_file = "/watch/path1/test.txt"
        lsw.on_path_changed(test_file)

        # Clean up
        config.set_option("server.folderWatchList", [])

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_module_eviction_deferred_until_flush(self, fob):
        """Modules stay in sys.modules after on_path_changed until flush."""
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        key = os.path.realpath(DUMMY_MODULE_1_FILE)
        lsw._watched_modules = {
            key: local_sources_watcher.WatchedModule(MagicMock(), "DUMMY_MODULE_1"),
        }
        with patch.dict(sys.modules, {"DUMMY_MODULE_1": DUMMY_MODULE_1}):
            lsw.on_path_changed(DUMMY_MODULE_1_FILE)
            assert "DUMMY_MODULE_1" in sys.modules
            lsw.flush_pending_evictions()
            assert "DUMMY_MODULE_1" not in sys.modules

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_second_flush_pending_evictions_is_noop(self, fob):
        """A second flush after clearing pending evictions is a safe no-op."""
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        key = os.path.realpath(DUMMY_MODULE_1_FILE)
        lsw._watched_modules = {
            key: local_sources_watcher.WatchedModule(MagicMock(), "DUMMY_MODULE_1"),
        }
        with patch.dict(sys.modules, {"DUMMY_MODULE_1": DUMMY_MODULE_1}):
            lsw.on_path_changed(DUMMY_MODULE_1_FILE)
            lsw.flush_pending_evictions()
            lsw.flush_pending_evictions()

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_pep420_child_names_evicted_on_flush(self, fob):
        """Child submodules (PEP 420) are evicted along with the parent on flush."""
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        mypackage = types.ModuleType("mypackage")
        sub = types.ModuleType("mypackage.sub")
        trigger_path = os.path.realpath(DUMMY_MODULE_1_FILE)
        lsw._watched_modules = {
            trigger_path: local_sources_watcher.WatchedModule(MagicMock(), "mypackage"),
        }
        with patch.dict(sys.modules, {"mypackage": mypackage, "mypackage.sub": sub}):
            lsw.on_path_changed(DUMMY_MODULE_1_FILE)
            assert "mypackage" in sys.modules
            assert "mypackage.sub" in sys.modules
            lsw.flush_pending_evictions()
            assert "mypackage" not in sys.modules
            assert "mypackage.sub" not in sys.modules

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_callbacks_see_sys_modules_before_flush(self, fob):
        """Callbacks fire during on_path_changed and observe pre-eviction sys.modules."""
        seen: list[bool] = []

        def callback(_filepath: str) -> None:
            seen.append("DUMMY_MODULE_1" in sys.modules)

        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.register_file_change_callback(callback)
        key = os.path.realpath(DUMMY_MODULE_1_FILE)
        lsw._watched_modules = {
            key: local_sources_watcher.WatchedModule(MagicMock(), "DUMMY_MODULE_1"),
        }
        with patch.dict(sys.modules, {"DUMMY_MODULE_1": DUMMY_MODULE_1}):
            lsw.on_path_changed(DUMMY_MODULE_1_FILE)
        assert seen == [True]

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_concurrent_on_path_changed_accumulates_evictions(self, fob):
        """Concurrent watcher threads accumulate evictions without losing entries."""
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        trigger1 = os.path.realpath(DUMMY_MODULE_1_FILE)
        trigger2 = os.path.realpath(DUMMY_MODULE_2_FILE)
        lsw._watched_modules = {
            trigger1: local_sources_watcher.WatchedModule(
                MagicMock(), "DUMMY_MODULE_1"
            ),
            trigger2: local_sources_watcher.WatchedModule(
                MagicMock(), "DUMMY_MODULE_2"
            ),
        }
        with patch.dict(
            sys.modules,
            {"DUMMY_MODULE_1": DUMMY_MODULE_1, "DUMMY_MODULE_2": DUMMY_MODULE_2},
        ):
            errors: list[BaseException] = []

            def worker(i: int) -> None:
                try:
                    path = trigger1 if i % 2 == 0 else trigger2
                    lsw.on_path_changed(path)
                except BaseException as e:
                    errors.append(e)

            threads = [threading.Thread(target=worker, args=(i,)) for i in range(64)]
            for t in threads:
                t.start()
            for t in threads:
                t.join()
            assert not errors
            lsw.flush_pending_evictions()
            assert "DUMMY_MODULE_1" not in sys.modules
            assert "DUMMY_MODULE_2" not in sys.modules

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_pickling_succeeds_between_path_change_and_flush(self, fob):
        """Regression for gh-14593: pickle must not see torn-down sys.modules."""
        mod_name = "_streamlit_lsw_pickle_test_mod"
        mod = types.ModuleType(mod_name)

        class Model:
            pass

        Model.__module__ = mod_name
        Model.__qualname__ = "Model"
        mod.Model = Model

        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        key = os.path.realpath(DUMMY_MODULE_1_FILE)
        lsw._watched_modules = {
            key: local_sources_watcher.WatchedModule(MagicMock(), mod_name),
        }
        with patch.dict(sys.modules, {mod_name: mod}):
            obj = Model()
            lsw.on_path_changed(DUMMY_MODULE_1_FILE)
            pickle.dumps(obj)
            lsw.flush_pending_evictions()

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_watcher_created_after_change_flushes_evictions(self, fob):
        """A session created after a file change evicts the stale modules."""
        old_session_lsw = local_sources_watcher.LocalSourcesWatcher(
            PagesManager(SCRIPT_PATH)
        )
        key = os.path.realpath(DUMMY_MODULE_1_FILE)
        old_session_lsw._watched_modules = {
            key: local_sources_watcher.WatchedModule(MagicMock(), "DUMMY_MODULE_1"),
        }
        with patch.dict(sys.modules, {"DUMMY_MODULE_1": DUMMY_MODULE_1}):
            old_session_lsw.on_path_changed(DUMMY_MODULE_1_FILE)
            new_session_lsw = local_sources_watcher.LocalSourcesWatcher(
                PagesManager(SCRIPT_PATH)
            )
            new_session_lsw.on_script_run()
            assert "DUMMY_MODULE_1" not in sys.modules

            # Because the shared set is empty, the old session's next run
            # leaves the module imported by the new session in sys.modules.
            sys.modules["DUMMY_MODULE_1"] = DUMMY_MODULE_1
            old_session_lsw.on_script_run()
            assert "DUMMY_MODULE_1" in sys.modules

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_close_keeps_evictions_for_other_sessions(self, fob):
        """Closing the watcher that saw the change keeps its queued evictions."""
        old_session_lsw = local_sources_watcher.LocalSourcesWatcher(
            PagesManager(SCRIPT_PATH)
        )
        key = os.path.realpath(DUMMY_MODULE_1_FILE)
        old_session_lsw._watched_modules = {
            key: local_sources_watcher.WatchedModule(MagicMock(), "DUMMY_MODULE_1"),
        }
        with patch.dict(sys.modules, {"DUMMY_MODULE_1": DUMMY_MODULE_1}):
            old_session_lsw.on_path_changed(DUMMY_MODULE_1_FILE)
            old_session_lsw.close()
            local_sources_watcher.LocalSourcesWatcher(
                PagesManager(SCRIPT_PATH)
            ).on_script_run()
            assert "DUMMY_MODULE_1" not in sys.modules

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_flush_holds_lock_until_modules_are_removed(self, fob):
        """A concurrent flush cannot return before the removal finishes."""
        lock_held_during_pop: list[bool] = []

        class LockCheckingModules(dict):
            def pop(self, *args: Any) -> Any:
                lock_held_during_pop.append(
                    local_sources_watcher._pending_evictions_lock.locked()
                )
                return super().pop(*args)

        fake_modules = LockCheckingModules(
            {"DUMMY_MODULE_1": DUMMY_MODULE_1, "DUMMY_MODULE_1.child": MagicMock()}
        )
        local_sources_watcher._pending_evictions.add("DUMMY_MODULE_1")
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        with patch.object(
            local_sources_watcher, "sys", types.SimpleNamespace(modules=fake_modules)
        ):
            lsw.flush_pending_evictions()

        assert fake_modules == {}
        assert lock_held_during_pop == [True, True]

    def _make_watcher_for_module(
        self,
        path: str,
        on_changed: MagicMock | None = None,
        extra_module_names: tuple[str, ...] = (),
    ) -> local_sources_watcher.LocalSourcesWatcher:
        """Return a watcher that watches ``DUMMY_MODULE_1``, at ``path``.

        Each name in ``extra_module_names`` is also watched, at a placeholder path.
        """
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw._watched_modules = {
            os.path.realpath(path): local_sources_watcher.WatchedModule(
                MagicMock(), "DUMMY_MODULE_1"
            ),
        }
        for name in extra_module_names:
            lsw._watched_modules[f"/placeholder/{name}.py"] = (
                local_sources_watcher.WatchedModule(MagicMock(), name)
            )
        if on_changed is not None:
            lsw.register_file_change_callback(on_changed)
        return lsw

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_later_report_of_same_change_keeps_reimported_module(
        self, fob: MagicMock
    ) -> None:
        """A second session's report of a change does not evict the module again."""
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        module_path = os.path.join(tmp_dir.name, "dummy.py")
        pathlib.Path(module_path).write_text("VALUE = 1\n", encoding="utf-8")
        os.utime(module_path, (1_000, 1_000))

        first_session_lsw = self._make_watcher_for_module(module_path)
        second_session_callback = MagicMock()
        second_session_lsw = self._make_watcher_for_module(
            module_path, second_session_callback
        )
        with patch.dict(sys.modules, {"DUMMY_MODULE_1": DUMMY_MODULE_1}):
            first_session_lsw.on_path_changed(module_path)
            first_session_lsw.on_script_run()
            assert "DUMMY_MODULE_1" not in sys.modules

            # The first session reimports the module before the second
            # session's watcher reports the same change.
            sys.modules["DUMMY_MODULE_1"] = DUMMY_MODULE_1
            second_session_lsw.on_path_changed(module_path)
            second_session_lsw.on_script_run()
            assert "DUMMY_MODULE_1" in sys.modules
            second_session_callback.assert_called_once_with(module_path)

            # A later edit to the same file queues the module again.
            os.utime(module_path, (2_000, 2_000))
            second_session_lsw.on_path_changed(module_path)
            second_session_lsw.on_script_run()
            assert "DUMMY_MODULE_1" not in sys.modules

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_later_report_of_same_change_queues_only_new_names(
        self, fob: MagicMock
    ) -> None:
        """A later report queues only names the earlier report didn't cover.

        Children of a package the earlier report queued count as covered,
        because the flush evicted them with the package.
        """
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        module_path = os.path.join(tmp_dir.name, "dummy.py")
        pathlib.Path(module_path).write_text("VALUE = 1\n", encoding="utf-8")
        os.utime(module_path, (1_000, 1_000))

        package = types.ModuleType("dummy_pkg")
        child = types.ModuleType("dummy_pkg.child")
        other = types.ModuleType("dummy_other")
        first_session_lsw = self._make_watcher_for_module(
            module_path, extra_module_names=("dummy_pkg",)
        )
        second_session_lsw = self._make_watcher_for_module(
            module_path,
            extra_module_names=("dummy_pkg", "dummy_pkg.child", "dummy_other"),
        )
        with patch.dict(
            sys.modules,
            {
                "DUMMY_MODULE_1": DUMMY_MODULE_1,
                "dummy_pkg": package,
                "dummy_pkg.child": child,
                "dummy_other": other,
            },
        ):
            first_session_lsw.on_path_changed(module_path)
            first_session_lsw.on_script_run()
            assert "dummy_pkg.child" not in sys.modules
            assert sys.modules["dummy_other"] is other

            sys.modules["DUMMY_MODULE_1"] = DUMMY_MODULE_1
            sys.modules["dummy_pkg"] = package
            sys.modules["dummy_pkg.child"] = child
            second_session_lsw.on_path_changed(module_path)
            second_session_lsw.on_script_run()
            assert "dummy_other" not in sys.modules
            assert sys.modules["dummy_pkg.child"] is child
            assert sys.modules["DUMMY_MODULE_1"] is DUMMY_MODULE_1

    @patch("streamlit.watcher.local_sources_watcher.PathWatcher")
    def test_unusable_modification_time_always_queues_evictions(
        self, fob: MagicMock
    ) -> None:
        """A file with modification time 0.0, or a missing file, queues every report."""
        tmp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(tmp_dir.cleanup)
        zero_mtime_path = os.path.join(tmp_dir.name, "zero_mtime.py")
        pathlib.Path(zero_mtime_path).write_text("VALUE = 1\n", encoding="utf-8")
        os.utime(zero_mtime_path, (0, 0))
        missing_path = os.path.join(tmp_dir.name, "missing.py")

        for path in (zero_mtime_path, missing_path):
            with (
                self.subTest(path=os.path.basename(path)),
                patch.dict(sys.modules, {"DUMMY_MODULE_1": DUMMY_MODULE_1}),
            ):
                lsw = self._make_watcher_for_module(path)
                lsw.on_path_changed(path)
                lsw.on_script_run()
                sys.modules["DUMMY_MODULE_1"] = DUMMY_MODULE_1

                lsw.on_path_changed(path)
                lsw.on_script_run()
                assert "DUMMY_MODULE_1" not in sys.modules


_RACE_MODULE_PREFIX = "_st_import_race"


class _BlockingLoader(importlib.abc.Loader):
    """Loads an empty module, blocking the import until ``release`` is set.

    The import blocks for at most 5 seconds, so a failing test can't hang.
    With ``before_sys_modules``, the import blocks before the module is added
    to ``sys.modules``. Otherwise it blocks where the module's code would run.
    """

    def __init__(self, *, before_sys_modules: bool = False) -> None:
        self.entered = threading.Event()
        self.release = threading.Event()
        self._before_sys_modules = before_sys_modules

    def create_module(self, spec: ModuleSpec) -> None:
        if self._before_sys_modules:
            self._block()

    def exec_module(self, module: types.ModuleType) -> None:
        if not self._before_sys_modules:
            self._block()

    def _block(self) -> None:
        self.entered.set()
        self.release.wait(5)


@pytest.fixture
def isolated_evictions() -> Iterator[None]:
    """Isolate the shared eviction queue and the test's modules in ``sys.modules``."""

    def clear() -> None:
        local_sources_watcher._pending_evictions.clear()
        local_sources_watcher._queued_evictions_by_path.clear()
        # An importer of a failed test can finish after its teardown, so clear
        # the test modules before each test too.
        for name in [n for n in sys.modules if n.startswith(_RACE_MODULE_PREFIX)]:
            del sys.modules[name]

    clear()
    yield
    clear()


@pytest.fixture
def blocking_loaders(
    isolated_evictions: None, monkeypatch: pytest.MonkeyPatch
) -> Iterator[dict[str, _BlockingLoader]]:
    """Map module names to the loaders that import them; all are released at teardown."""
    loaders: dict[str, _BlockingLoader] = {}

    def find_spec(name: str, path: object, target: object = None) -> ModuleSpec | None:
        loader = loaders.get(name)
        return None if loader is None else importlib.util.spec_from_loader(name, loader)

    finder = types.SimpleNamespace(find_spec=find_spec)
    monkeypatch.setattr(sys, "meta_path", [finder, *sys.meta_path])
    yield loaders
    for loader in loaders.values():
        loader.release.set()


def _import_on_another_thread(name: str) -> Future[types.ModuleType]:
    future: Future[types.ModuleType] = Future()

    def run() -> None:
        try:
            future.set_result(importlib.import_module(name))
        except Exception as ex:
            future.set_exception(ex)

    threading.Thread(target=run, daemon=True).start()
    return future


def _queue_and_flush(*names: str) -> None:
    local_sources_watcher._pending_evictions.update(names)
    with patch.object(local_sources_watcher, "PathWatcher"):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
    lsw.flush_pending_evictions()


@contextlib.contextmanager
def _release_when_flush_waits(
    loader: _BlockingLoader,
) -> Generator[None, None, None]:
    """Release ``loader`` when the flush first waits.

    The import then can't finish before the flush checks for it, so a flush
    that doesn't wait leaves the import blocked and makes it fail.
    """

    def release_and_sleep(seconds: float) -> None:
        loader.release.set()
        time.sleep(seconds)

    with patch.object(local_sources_watcher, "time", wraps=time) as clock:
        clock.sleep.side_effect = release_and_sleep
        yield


def test_flush_waits_for_another_thread_importing_an_evicted_module(
    blocking_loaders: dict[str, _BlockingLoader],
) -> None:
    """A flush lets another thread finish importing a module before removing it.

    Removing the module while its code runs makes that import raise KeyError.
    """
    name = f"{_RACE_MODULE_PREFIX}_slow"
    loader = blocking_loaders[name] = _BlockingLoader()
    future = _import_on_another_thread(name)
    assert loader.entered.wait(5)

    with _release_when_flush_waits(loader):
        _queue_and_flush(name)

    assert future.result(timeout=5).__name__ == name
    assert name not in sys.modules


def test_flush_waits_for_a_submodule_import_under_an_evicted_package(
    blocking_loaders: dict[str, _BlockingLoader],
) -> None:
    """A flush waits for a submodule import that hasn't reached ``sys.modules`` yet.

    After loading ``package.leaf``, the import reads ``package`` from
    ``sys.modules``, which raises KeyError if the package was removed. The
    importing thread holds only the submodule's import lock then.
    """
    package = f"{_RACE_MODULE_PREFIX}_pkg"
    leaf = f"{package}.leaf"
    sys.modules[package] = types.ModuleType(package)
    sys.modules[package].__path__ = []
    loader = blocking_loaders[leaf] = _BlockingLoader(before_sys_modules=True)
    future = _import_on_another_thread(leaf)
    assert loader.entered.wait(5)

    with _release_when_flush_waits(loader):
        _queue_and_flush(package)

    assert future.result(timeout=5).__name__ == leaf
    assert package not in sys.modules
    assert leaf not in sys.modules


def test_flush_does_not_wait_for_imports_of_other_modules(
    blocking_loaders: dict[str, _BlockingLoader],
) -> None:
    """A flush doesn't wait for an import outside the evicted modules.

    The imported module's name starts with the evicted name, but it isn't a
    submodule.
    """
    evicted = f"{_RACE_MODULE_PREFIX}_mod"
    other = f"{evicted}_helper"
    sys.modules[evicted] = types.ModuleType(evicted)
    loader = blocking_loaders[other] = _BlockingLoader()
    future = _import_on_another_thread(other)
    assert loader.entered.wait(5)

    with patch.object(local_sources_watcher, "time", wraps=time) as clock:
        _queue_and_flush(evicted)

    clock.sleep.assert_not_called()
    assert evicted not in sys.modules
    loader.release.set()
    assert future.result(timeout=5).__name__ == other


def test_flush_evicts_after_waiting_too_long_for_an_import(
    blocking_loaders: dict[str, _BlockingLoader],
) -> None:
    """After the timeout, a flush removes the modules anyway and logs a warning."""
    name = f"{_RACE_MODULE_PREFIX}_stuck"
    loader = blocking_loaders[name] = _BlockingLoader()
    future = _import_on_another_thread(name)
    assert loader.entered.wait(5)

    with (
        patch.object(local_sources_watcher, "_IMPORT_WAIT_TIMEOUT_SECONDS", 0.05),
        patch.object(local_sources_watcher, "_LOGGER") as logger,
    ):
        _queue_and_flush(name)

    assert name not in sys.modules
    assert not local_sources_watcher._pending_evictions
    logger.warning.assert_called_once()
    assert name in logger.warning.call_args.args
    loader.release.set()
    assert isinstance(future.exception(timeout=5), KeyError)


def test_flush_does_not_wait_without_the_import_lock_internals(
    blocking_loaders: dict[str, _BlockingLoader],
) -> None:
    """Without CPython's module lock registry, a flush removes modules at once."""
    name = f"{_RACE_MODULE_PREFIX}_no_internals"
    loader = blocking_loaders[name] = _BlockingLoader()
    future = _import_on_another_thread(name)
    assert loader.entered.wait(5)

    with (
        patch.object(local_sources_watcher, "_bootstrap", types.SimpleNamespace()),
        patch.object(local_sources_watcher, "time", wraps=time) as clock,
    ):
        _queue_and_flush(name)

    clock.sleep.assert_not_called()
    assert name not in sys.modules
    loader.release.set()
    assert isinstance(future.exception(timeout=5), KeyError)


@pytest.mark.usefixtures("isolated_evictions")
def test_flush_waits_one_poll_for_an_unowned_lock_and_ignores_its_own_lock() -> None:
    """A flush waits one poll for a lock nobody owns and ignores this thread's lock.

    A lock nobody owns delays the flush by one check only, in case an importer
    is about to acquire it. Python 3.15 keeps a failed import's lock alive,
    unowned, while the exception is referenced.
    """
    held = f"{_RACE_MODULE_PREFIX}_held"
    unowned = f"{_RACE_MODULE_PREFIX}_unowned"
    for name in (held, unowned):
        sys.modules[name] = types.ModuleType(name)
    # Keep a reference, as a retained failed-import exception does on 3.15.
    unowned_lock = _bootstrap._get_module_lock(unowned)

    with (
        patch.object(local_sources_watcher, "_IMPORT_WAIT_TIMEOUT_SECONDS", 5.0),
        patch.object(local_sources_watcher, "time", wraps=time) as clock,
        _bootstrap._ModuleLockManager(held),
    ):
        _queue_and_flush(held, unowned)

    assert clock.sleep.call_count == 1
    assert held not in sys.modules
    assert unowned not in sys.modules
    del unowned_lock


def test_import_lock_internals_used_by_the_flush_exist() -> None:
    """The CPython import internals that the flush reads work as it expects.

    Without them the flush can't see imports in progress and removes modules
    without waiting, so a Python version that changes them fails here.
    """
    name = f"{_RACE_MODULE_PREFIX}_lock_check"
    assert isinstance(_bootstrap._module_locks, dict)
    with _bootstrap._ModuleLockManager(name):
        lock = _bootstrap._module_locks[name]()
        assert lock.owner == threading.get_ident()
    assert lock.owner is None
    _imp.acquire_lock()
    _imp.release_lock()


def test_get_module_paths_outputs_abs_paths():
    mock_module = MagicMock()
    mock_module.__file__ = os.path.relpath(DUMMY_MODULE_1_FILE)

    module_paths = local_sources_watcher.get_module_paths(mock_module)
    assert module_paths == {DUMMY_MODULE_1_FILE}


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
@patch("streamlit.watcher.local_sources_watcher.os.path.isdir", return_value=False)
def test_watch_folder_skipped_when_not_a_directory(
    _mock_isdir: MagicMock, mock_path_watcher: MagicMock
) -> None:
    """Non-directory entries in ``server.folderWatchList`` are skipped with a warning."""
    config.set_option("server.folderWatchList", ["/not/a/dir"])
    try:
        with patch("streamlit.watcher.local_sources_watcher._LOGGER") as mock_logger:
            lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        try:
            registered_paths = [c.args[0] for c in mock_path_watcher.call_args_list]
            assert "/not/a/dir" not in registered_paths
            assert any(
                "Watch folder is not a directory" in str(c.args[0])
                for c in mock_logger.warning.call_args_list
            )
        finally:
            lsw.close()
    finally:
        config.set_option("server.folderWatchList", [])


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_on_path_changed_with_non_watched_path_logs_error(
    _mock_path_watcher: MagicMock,
) -> None:
    """``on_path_changed`` logs an error and does not notify callbacks for an
    unknown path (neither a watched module nor a file in a watched directory)."""
    lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
    try:
        observed: list[str] = []
        lsw.register_file_change_callback(observed.append)

        with patch("streamlit.watcher.local_sources_watcher._LOGGER") as mock_logger:
            lsw.on_path_changed("/totally/unwatched/path.py")

        assert observed == []
        assert any(
            "Received event for non-watched path" in str(c.args[0])
            for c in mock_logger.error.call_args_list
        )
    finally:
        lsw.close()


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_update_watched_modules_is_noop_after_close(
    _mock_path_watcher: MagicMock,
) -> None:
    """``update_watched_modules`` short-circuits once the watcher is closed so
    no new watchers are spawned on a torn-down instance."""
    lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
    lsw.close()
    cached_before = lsw._cached_sys_modules

    lsw.update_watched_modules()

    assert lsw._cached_sys_modules is cached_before
    assert lsw._watched_modules == {}


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_close_clears_file_change_callbacks(
    _mock_path_watcher: MagicMock,
) -> None:
    """``close`` drops registered file-change callbacks so a closed watcher
    does not retain strong references to its owning session."""

    class _Owner:
        def on_change(self, _filepath: str) -> None: ...

    lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
    owner = _Owner()
    owner_ref = weakref.ref(owner)
    lsw.register_file_change_callback(owner.on_change)
    del owner
    assert owner_ref() is not None

    lsw.close()

    assert owner_ref() is None


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_deregister_watcher_returns_when_filepath_unknown(
    _mock_path_watcher: MagicMock,
) -> None:
    """``_deregister_watcher`` is a no-op for an unknown filepath.

    Anti-regression: must not raise, must leave ``_watched_modules`` unchanged,
    and must not close existing watchers.
    """
    lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
    try:
        existing_watcher = next(iter(lsw._watched_modules.values())).watcher
        watched_before = dict(lsw._watched_modules)

        lsw._deregister_watcher("/never/watched.py")

        assert lsw._watched_modules == watched_before
        existing_watcher.close.assert_not_called()
    finally:
        lsw.close()


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_update_watched_pages_skips_pages_without_script_path(
    mock_path_watcher: MagicMock,
) -> None:
    """Pages with an empty ``script_path`` are skipped rather than registered.

    Anti-regression: must not raise from ``os.path.realpath("")`` and must not
    spawn a watcher for the empty path.
    """
    pages_manager = PagesManager(SCRIPT_PATH)
    with patch.object(
        pages_manager,
        "get_pages",
        return_value={
            "real_page": {"script_path": SCRIPT_PATH},
            "broken_page": {"script_path": ""},
        },
    ):
        lsw = local_sources_watcher.LocalSourcesWatcher(pages_manager)

    try:
        registered_paths = [
            call_args[0][0] for call_args in mock_path_watcher.call_args_list
        ]
        assert "" not in registered_paths
        assert "" not in lsw._watched_pages
    finally:
        lsw.close()


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_deregister_watcher_keeps_main_script(
    _mock_path_watcher: MagicMock,
) -> None:
    """``_deregister_watcher`` never tears down the main script watcher,
    even when explicitly asked, so the app keeps reacting to file edits."""
    lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
    try:
        main_watcher_entry = lsw._watched_modules[lsw._main_script_path]

        lsw._deregister_watcher(lsw._main_script_path)

        assert lsw._main_script_path in lsw._watched_modules
        main_watcher_entry.watcher.close.assert_not_called()
    finally:
        lsw.close()


def _watched_module_paths(lsw: local_sources_watcher.LocalSourcesWatcher) -> set[str]:
    return {
        path for path, wm in lsw._watched_modules.items() if wm.module_name is not None
    }


@contextlib.contextmanager
def _count_module_path_scans() -> Generator[MagicMock, None, None]:
    with patch.object(
        local_sources_watcher,
        "get_module_paths",
        wraps=local_sources_watcher.get_module_paths,
    ) as scan:
        yield scan


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_new_session_reuses_module_paths_found_by_earlier_session(
    mock_path_watcher: MagicMock,
) -> None:
    """A new session registers the same watchers without rescanning modules."""
    modules = {"DUMMY_MODULE_1": DUMMY_MODULE_1, "DUMMY_MODULE_2": DUMMY_MODULE_2}
    with patch("sys.modules", modules), _count_module_path_scans() as scan:
        first = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        first.update_watched_modules()
        assert scan.call_count == 2

        second = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        second.update_watched_modules()
        assert scan.call_count == 2

    expected = {DUMMY_MODULE_1_FILE, DUMMY_MODULE_2_FILE}
    assert _watched_module_paths(first) == expected
    assert _watched_module_paths(second) == expected
    module_1_callbacks = [
        c.args[1]
        for c in mock_path_watcher.call_args_list
        if c.args[0] == DUMMY_MODULE_1_FILE
    ]
    assert module_1_callbacks == [first.on_path_changed, second.on_path_changed]


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_newly_imported_module_is_scanned_once_for_all_sessions(
    _mock_path_watcher: MagicMock,
) -> None:
    """Existing and new sessions both watch a later import, which is scanned once."""
    modules: dict[str, Any] = {"DUMMY_MODULE_1": DUMMY_MODULE_1}
    with patch("sys.modules", modules), _count_module_path_scans() as scan:
        existing = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        existing.update_watched_modules()

        modules["DUMMY_MODULE_2"] = DUMMY_MODULE_2
        existing.update_watched_modules()
        new = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        new.update_watched_modules()

        assert [c.args[0] for c in scan.call_args_list] == [
            DUMMY_MODULE_1,
            DUMMY_MODULE_2,
        ]

    expected = {DUMMY_MODULE_1_FILE, DUMMY_MODULE_2_FILE}
    assert _watched_module_paths(existing) == expected
    assert _watched_module_paths(new) == expected


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_reimported_module_is_scanned_again(_mock_path_watcher: MagicMock) -> None:
    """A different module object under a cached name doesn't reuse its paths."""
    reimported = types.ModuleType("DUMMY_MODULE_1")
    reimported.__file__ = DUMMY_MODULE_2_FILE
    modules: dict[str, Any] = {"DUMMY_MODULE_1": DUMMY_MODULE_1}
    with patch("sys.modules", modules), _count_module_path_scans() as scan:
        local_sources_watcher.LocalSourcesWatcher(
            PagesManager(SCRIPT_PATH)
        ).update_watched_modules()

        modules["DUMMY_MODULE_1"] = reimported
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.update_watched_modules()

        assert scan.call_count == 2

    assert _watched_module_paths(lsw) == {DUMMY_MODULE_2_FILE}
    assert lsw._watched_modules[DUMMY_MODULE_2_FILE].module_name == "DUMMY_MODULE_1"


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_evicted_module_is_dropped_from_shared_paths(
    _mock_path_watcher: MagicMock,
) -> None:
    """Modules removed from sys.modules stop contributing paths to new sessions."""
    modules: dict[str, Any] = {
        "DUMMY_MODULE_1": DUMMY_MODULE_1,
        "DUMMY_MODULE_2": DUMMY_MODULE_2,
    }
    with patch("sys.modules", modules):
        first = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        first.update_watched_modules()
        first.on_path_changed(DUMMY_MODULE_2_FILE)
        first.flush_pending_evictions()
        assert modules == {}

        modules["DUMMY_MODULE_1"] = DUMMY_MODULE_1
        second = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        second.update_watched_modules()

    assert local_sources_watcher._watchable_module_paths._entries.keys() == {
        "DUMMY_MODULE_1"
    }
    assert _watched_module_paths(second) == {DUMMY_MODULE_1_FILE}


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_deleted_module_file_is_not_watched_by_new_session(
    mock_path_watcher: MagicMock,
) -> None:
    """A new session skips a cached path whose file has been deleted."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        script_path = os.path.join(tmp_dir, "app.py")
        module_path = os.path.realpath(os.path.join(tmp_dir, "helper.py"))
        for path in (script_path, module_path):
            pathlib.Path(path).touch()
        helper = types.ModuleType("helper")
        helper.__file__ = module_path

        with patch("sys.modules", {"helper": helper}):
            first = local_sources_watcher.LocalSourcesWatcher(PagesManager(script_path))
            first.update_watched_modules()
            assert _watched_module_paths(first) == {module_path}

            os.remove(module_path)
            mock_path_watcher.reset_mock()
            second = local_sources_watcher.LocalSourcesWatcher(
                PagesManager(script_path)
            )
            second.update_watched_modules()

    assert _watched_module_paths(second) == set()
    assert module_path not in [c.args[0] for c in mock_path_watcher.call_args_list]


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_module_scanned_while_its_file_is_missing_is_watched_once_restored(
    _mock_path_watcher: MagicMock,
) -> None:
    """A file missing mid-save during the first scan is picked up when it returns."""
    with tempfile.TemporaryDirectory() as tmp_dir:
        script_path = os.path.join(tmp_dir, "app.py")
        module_path = os.path.realpath(os.path.join(tmp_dir, "helper.py"))
        pathlib.Path(script_path).touch()
        helper = types.ModuleType("helper")
        helper.__file__ = module_path

        with (
            patch("sys.modules", {"helper": helper}),
            _count_module_path_scans() as scan,
        ):
            first = local_sources_watcher.LocalSourcesWatcher(PagesManager(script_path))
            first.update_watched_modules()
            assert _watched_module_paths(first) == set()

            pathlib.Path(module_path).touch()
            second = local_sources_watcher.LocalSourcesWatcher(
                PagesManager(script_path)
            )
            second.update_watched_modules()

            assert scan.call_count == 2

    assert _watched_module_paths(second) == {module_path}


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_entry_without_weakref_support_is_rescanned_by_each_session(
    _mock_path_watcher: MagicMock,
) -> None:
    """A sys.modules entry that can't be weakly referenced doesn't break the cache."""
    modules = {"blocked": None, "DUMMY_MODULE_1": DUMMY_MODULE_1}
    with patch("sys.modules", modules), _count_module_path_scans() as scan:
        sessions = [
            local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
            for _ in range(2)
        ]
        for lsw in sessions:
            lsw.update_watched_modules()

        assert [c.args[0] for c in scan.call_args_list] == [
            None,
            DUMMY_MODULE_1,
            None,
        ]

    for lsw in sessions:
        assert _watched_module_paths(lsw) == {DUMMY_MODULE_1_FILE}


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_shared_paths_respect_changed_folder_blacklist(
    _mock_path_watcher: MagicMock,
) -> None:
    """Sessions created after a blacklist change don't reuse paths it excludes."""
    with patch("sys.modules", {"DUMMY_MODULE_1": DUMMY_MODULE_1}):
        first = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        first.update_watched_modules()

        prev_blacklist = config.get_option("server.folderWatchBlacklist")
        config.set_option(
            "server.folderWatchBlacklist", [os.path.dirname(DUMMY_MODULE_1_FILE)]
        )
        try:
            second = local_sources_watcher.LocalSourcesWatcher(
                PagesManager(SCRIPT_PATH)
            )
            second.update_watched_modules()
        finally:
            config.set_option("server.folderWatchBlacklist", prev_blacklist)

    assert _watched_module_paths(first) == {DUMMY_MODULE_1_FILE}
    assert _watched_module_paths(second) == set()


@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_shared_paths_respect_changed_pythonpath(
    _mock_path_watcher: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A module outside the script folder is watched once PYTHONPATH includes it."""
    monkeypatch.delenv("PYTHONPATH", raising=False)
    with (
        tempfile.TemporaryDirectory() as tmp_dir,
        patch("sys.modules", {"DUMMY_MODULE_1": DUMMY_MODULE_1}),
    ):
        script_path = os.path.join(tmp_dir, "app.py")
        pathlib.Path(script_path).touch()

        first = local_sources_watcher.LocalSourcesWatcher(PagesManager(script_path))
        first.update_watched_modules()

        monkeypatch.setenv("PYTHONPATH", os.path.dirname(DUMMY_MODULE_1_FILE))
        second = local_sources_watcher.LocalSourcesWatcher(PagesManager(script_path))
        second.update_watched_modules()

    assert _watched_module_paths(first) == set()
    assert _watched_module_paths(second) == {DUMMY_MODULE_1_FILE}


@patch("streamlit.file_util.file_in_pythonpath", MagicMock(return_value=False))
@patch("streamlit.watcher.local_sources_watcher.PathWatcher")
def test_namespace_package_is_rescanned_by_each_session(
    _mock_path_watcher: MagicMock,
) -> None:
    """Namespace packages are rescanned because their __path__ can change."""
    import tests.streamlit.watcher.test_data.namespace_package as pkg

    try:
        with patch("sys.modules", {"pkg": pkg}), _count_module_path_scans() as scan:
            for _ in range(2):
                local_sources_watcher.LocalSourcesWatcher(
                    PagesManager(SCRIPT_PATH)
                ).update_watched_modules()

            assert scan.call_count == 2
    finally:
        sys.modules.pop("tests.streamlit.watcher.test_data.namespace_package", None)


def sort_args_list(args_list):
    return sorted(args_list, key=lambda args: args[0])


def test_flush_pending_evictions_returns_when_cleared_before_lock_acquired(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``flush_pending_evictions`` returns early if another flush empties the queue while waiting for the lock."""
    evictions = {"stale_module"}

    class _ClearingLock:
        def __enter__(self) -> None:
            evictions.clear()

        def __exit__(self, *_args: object) -> None:
            return None

    monkeypatch.setattr(local_sources_watcher, "_pending_evictions", evictions)
    monkeypatch.setattr(
        local_sources_watcher, "_pending_evictions_lock", _ClearingLock()
    )

    with (
        patch.object(local_sources_watcher, "PathWatcher"),
        patch.object(local_sources_watcher, "_evict_unless_importing") as mock_evict,
    ):
        lsw = local_sources_watcher.LocalSourcesWatcher(PagesManager(SCRIPT_PATH))
        lsw.flush_pending_evictions()

    mock_evict.assert_not_called()


def test_modules_being_imported_skips_dead_weakref_lock(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_modules_being_imported`` ignores dead weakref entries in ``_bootstrap._module_locks``."""
    monkeypatch.setattr(
        local_sources_watcher,
        "_bootstrap",
        types.SimpleNamespace(_module_locks={"my_mod": lambda: None}),
    )

    result = local_sources_watcher._modules_being_imported(
        {"my_mod"},
        ("my_mod.",),
        weakref.WeakSet(),
    )

    assert result == []


def test_get_module_paths_ignores_attribute_error_without_warning() -> None:
    """``get_module_paths`` silently ignores ``AttributeError`` raised by path extractors."""
    module: Any = types.ModuleType("missing_origin_mod")
    module.__spec__ = types.SimpleNamespace()

    with patch.object(local_sources_watcher, "_LOGGER") as mock_logger:
        paths = local_sources_watcher.get_module_paths(module)

    assert paths == set()
    mock_logger.warning.assert_not_called()
