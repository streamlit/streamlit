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

import _imp
import os
import sys
import threading
import time
import weakref
from importlib import _bootstrap
from typing import TYPE_CHECKING, Any, Final, NamedTuple, cast

from streamlit import config, env_util, file_util
from streamlit.logger import get_logger
from streamlit.watcher import util
from streamlit.watcher.folder_black_list import FolderBlackList
from streamlit.watcher.path_watcher import (
    NoOpPathWatcher,
    PathWatcherType,
    get_default_path_watcher_class,
)

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

    from streamlit.runtime.pages_manager import PagesManager

_LOGGER: Final = get_logger(__name__)


class WatchedModule(NamedTuple):
    watcher: Any
    module_name: str | None


# This needs to be initialized lazily to avoid calling config.get_option() and
# thus initializing config options when this file is first imported.
PathWatcher: PathWatcherType | None = None

# Module names waiting to be removed from sys.modules. Every session shares
# this set because sys.modules is process-wide. The next session to run a
# script evicts those modules, including a session opened after the change
# or after every older session has closed.
_pending_evictions: Final[set[str]] = set()
_pending_evictions_lock: Final = threading.Lock()

# Ensures each file change queues its evictions once, even though every
# session's watcher reports it. Queuing again after one session has evicted and
# started reimporting the modules would remove them mid-import in that
# session's script thread. Maps path -> (modification time, queued names); a
# new modification time replaces the entry.
_queued_evictions_by_path: Final[dict[str, tuple[float, set[str]]]] = {}

# How long a flush waits for other threads to finish importing the modules it
# removes, and how often it checks. Python's import system raises KeyError if a
# module leaves sys.modules while a thread is importing it or one of its
# submodules. After the timeout the flush removes the modules anyway, so an
# import that never finishes can't block every session's next run.
_IMPORT_WAIT_TIMEOUT_SECONDS: Final = 30.0
_IMPORT_WAIT_POLL_SECONDS: Final = 0.01


class LocalSourcesWatcher:
    """Watch local Python sources and pages to trigger app reruns.

    Purpose
    -------
    This watcher powers Streamlit's core developer workflow: save a Python file
    and the app reruns. It tracks Python modules, the main script directory, and
    configured watch folders to notify the runtime when a relevant file changes.
    """

    def __init__(self, pages_manager: PagesManager) -> None:
        self._pages_manager = pages_manager
        self._main_script_path = os.path.realpath(self._pages_manager.main_script_path)
        self._watch_folders = config.get_option("server.folderWatchList")
        self._script_folder = os.path.dirname(self._main_script_path)
        self._on_path_changed: list[Callable[[str], None]] = []
        self._is_closed = False
        self._cached_sys_modules: set[str] = set()

        # Blacklist for folders that should not be watched
        self._folder_black_list = FolderBlackList(
            config.get_option("server.folderWatchBlacklist")
        )

        self._watched_modules: dict[str, WatchedModule] = {}
        self._watched_pages: set[str] = set()

        self.update_watched_pages()

    def update_watched_pages(self) -> None:
        old_page_paths = self._watched_pages.copy()
        new_pages_paths: set[str] = set()

        for page_info in self._pages_manager.get_pages().values():
            if not page_info["script_path"]:
                continue

            page_path = os.path.realpath(page_info["script_path"])
            new_pages_paths.add(page_path)
            if page_path not in self._watched_pages:
                self._register_watcher(
                    page_path,
                    module_name=None,
                )

        # Add custom watch path if it exists

        for watch_folder in self._watch_folders:
            # check if it is folder
            if not os.path.isdir(watch_folder):
                _LOGGER.warning("Watch folder is not a directory: %s", watch_folder)
                continue
            _LOGGER.debug("Registering watch folder: %s", watch_folder)
            watch_folder_path = os.path.realpath(watch_folder)
            if watch_folder_path not in self._watched_pages:
                self._register_watcher(
                    watch_folder_path,
                    module_name=None,
                    is_directory=True,
                )

        for old_page_path in old_page_paths:
            # Only remove pages that are no longer valid files
            if old_page_path not in new_pages_paths and not os.path.isfile(
                old_page_path
            ):
                self._deregister_watcher(old_page_path)
                self._watched_pages.remove(old_page_path)

        self._watched_pages = self._watched_pages.union(new_pages_paths)

    def register_file_change_callback(self, cb: Callable[[str], None]) -> None:
        self._on_path_changed.append(cb)

    def on_path_changed(self, filepath: str) -> None:
        _LOGGER.debug("Path changed: %s", filepath)

        norm_filepath = os.path.realpath(filepath)
        # On Windows the same path can be reported with an extended-length
        # prefix (``\\?\``), so fall back to a normalized comparison there. On
        # other platforms the plain membership check already covers every
        # equivalent spelling.
        is_watched_file = norm_filepath in self._watched_modules or (
            env_util.IS_WINDOWS
            and any(
                util.paths_are_same(watched_path, norm_filepath)
                for watched_path in self._watched_modules
            )
        )
        if not is_watched_file:
            # Check if this is a file in a watched directory
            for watched_path in self._watched_modules:
                if os.path.isdir(watched_path) and util.path_is_in_directory(
                    norm_filepath, watched_path
                ):
                    _LOGGER.debug("File changed in watched directory: %s", filepath)
                    for cb in self._on_path_changed:
                        cb(filepath)
                    return
            _LOGGER.error("Received event for non-watched path: %s", filepath)
            return

        # Workaround:
        # Delete all watched modules so we can guarantee changes to the
        # updated module are reflected on reload.
        #
        # In principle, for reloading a given module, we only need to unload
        # the module itself and all of the modules which import it (directly
        # or indirectly) such that when we exec the application code, the
        # changes are reloaded and reflected in the running application.
        #
        # However, determining all import paths for a given loaded module is
        # non-trivial, and so as a workaround we simply unload all watched
        # modules.
        #
        # Also evict every sys.modules entry that is a child (name prefix) of an
        # evicted module. Otherwise PEP 420 namespace packages that span watched
        # paths and blacklisted paths (e.g. site-packages) leave orphaned children
        # in sys.modules; re-import then skips binding them on the new parent.
        modules_to_evict = {
            wm.module_name
            for wm in self._watched_modules.values()
            if wm.module_name is not None and wm.module_name in sys.modules
        }
        if modules_to_evict:
            _queue_evictions(norm_filepath, modules_to_evict)

        for cb in self._on_path_changed:
            cb(filepath)

    def on_script_run(self) -> None:
        """Flush deferred ``sys.modules`` evictions before user code runs.

        ``ScriptRunner`` calls this on the script thread at the start of each
        run, so the file-watcher thread never mutates ``sys.modules`` during
        user code. The flush may wait for another thread to finish importing an
        evicted module.
        """
        self.flush_pending_evictions()

    def flush_pending_evictions(self) -> None:
        """Remove pending watched modules from ``sys.modules``.

        The script thread calls this at the start of a run, before user code,
        so the file-watcher thread does not mutate ``sys.modules`` during user
        code or cache serialization. Every session shares the pending names, so
        this call also removes modules that other sessions' watchers queued.

        If another thread is importing one of those modules or their
        submodules, this first waits up to ``_IMPORT_WAIT_TIMEOUT_SECONDS`` for
        that import to finish. If the timeout expires first, it removes the
        modules anyway and logs a warning. It does not wait for other sessions
        to finish their current script.
        """
        # Most runs find nothing queued. A flush clears the set only after
        # removing its modules, so an empty check needs no lock here.
        if not _pending_evictions:
            return

        deadline = time.monotonic() + _IMPORT_WAIT_TIMEOUT_SECONDS
        # Unowned module locks this flush already counted once (see
        # _modules_being_imported). Held weakly, so tracking a lock doesn't
        # keep it alive in CPython's lock registry.
        seen_unowned_locks: weakref.WeakSet[Any] = weakref.WeakSet()
        while True:
            # Hold the lock until the modules are removed, so a concurrent
            # flush that finds the set empty cannot return before the removal
            # finishes. The names stay queued while this flush waits, so
            # concurrent flushes wait too.
            with _pending_evictions_lock:
                if not _pending_evictions:
                    return

                timed_out = time.monotonic() >= deadline
                importing = _evict_unless_importing(
                    _pending_evictions, seen_unowned_locks, force=timed_out
                )
                if timed_out or not importing:
                    _pending_evictions.clear()
                    break

            time.sleep(_IMPORT_WAIT_POLL_SECONDS)

        if importing:
            _LOGGER.warning(
                "Hot reload stopped waiting after %g seconds for another thread "
                "to finish importing %s, so that import may fail with a "
                "KeyError. Move slow top-level code into functions.",
                _IMPORT_WAIT_TIMEOUT_SECONDS,
                ", ".join(sorted(importing)),
            )

    def close(self) -> None:
        for wm in self._watched_modules.values():
            wm.watcher.close()
        self._watched_modules = {}
        self._watched_pages = set()
        self._on_path_changed = []
        self._is_closed = True

    def _register_watcher(
        self, filepath: str, module_name: str | None, is_directory: bool = False
    ) -> None:
        global PathWatcher  # noqa: PLW0603
        if PathWatcher is None:
            PathWatcher = get_default_path_watcher_class()

        if PathWatcher is NoOpPathWatcher:
            return

        try:
            # Instead of using **kwargs, explicitly pass the named parameters
            glob_pattern = "**/*" if is_directory else None

            wm = WatchedModule(
                watcher=PathWatcher(
                    filepath,
                    self.on_path_changed,
                    glob_pattern=glob_pattern,  # Pass as named parameter
                    allow_nonexistent=False,
                ),
                module_name=module_name,
            )
            self._watched_modules[filepath] = wm
        except Exception as ex:
            # If we don't have permission to read this file, or if the file
            # doesn't exist, don't even add it to watchers.
            _LOGGER.warning("Failed to watch file %s", filepath, exc_info=ex)
            return

    def _deregister_watcher(self, filepath: str) -> None:
        if filepath not in self._watched_modules:
            return

        if filepath == self._main_script_path:
            return

        wm = self._watched_modules[filepath]
        wm.watcher.close()
        del self._watched_modules[filepath]

    def _file_is_new(self, filepath: str) -> bool:
        return filepath not in self._watched_modules

    def update_watched_modules(self) -> None:
        if self._is_closed:
            return

        modules = dict(sys.modules)
        if modules.keys() != self._cached_sys_modules:
            settings = _WatchablePathSettings(
                script_folder=self._script_folder,
                folder_blacklist=self._folder_black_list.patterns,
                pythonpath=os.environ.get("PYTHONPATH", ""),
            )
            module_paths = _watchable_module_paths.get(
                modules, settings, self._folder_black_list
            )
            self._cached_sys_modules = set(modules)
            self._register_necessary_watchers(module_paths)

    def _register_necessary_watchers(
        self, module_paths: dict[str, frozenset[str]]
    ) -> None:
        for name, paths in module_paths.items():
            for path in paths:
                # Cached paths can outlive their files, so skip files that no
                # longer exist.
                if self._file_is_new(path) and _is_valid_path(path):
                    self._register_watcher(path, name)


class _WatchablePathSettings(NamedTuple):
    script_folder: str
    folder_blacklist: tuple[str, ...]
    pythonpath: str


class _CachedModulePaths(NamedTuple):
    module_ref: weakref.ref[Any]
    paths: frozenset[str]


class _WatchableModulePaths:
    """Process-wide cache of the source paths each loaded module could be watched at.

    Finding these paths (resolving and globbing every path of every loaded
    module) is expensive, and every session needs the same result. New
    sessions look them up here instead of rescanning ``sys.modules``; each
    session still registers its own watchers.

    An entry belongs to the module object it was computed for, so a module
    that is evicted and re-imported under the same name is examined again.
    These are rescanned on every lookup instead of cached: namespace packages,
    whose ``__path__`` can grow as ``sys.path`` changes; modules whose source
    file is missing, which may be mid-save; and ``sys.modules`` entries that
    can't be weakly referenced.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._settings: _WatchablePathSettings | None = None
        self._entries: dict[str, _CachedModulePaths] = {}

    def get(
        self,
        modules: dict[str, Any],
        settings: _WatchablePathSettings,
        folder_black_list: FolderBlackList,
    ) -> dict[str, frozenset[str]]:
        """Return the watchable paths of each module that has any, by module name."""
        with self._lock:
            if settings != self._settings:
                self._settings = settings
                self._entries = {}

            module_paths: dict[str, frozenset[str]] = {}
            for name, module in modules.items():
                entry = self._entries.get(name)
                if entry is not None and entry.module_ref() is module:
                    paths = entry.paths
                else:
                    paths = _find_watchable_paths(module, settings, folder_black_list)
                    self._remember(name, module, paths)
                if paths:
                    module_paths[name] = paths

            for name in self._entries.keys() - modules.keys():
                del self._entries[name]
            return module_paths

    def clear(self) -> None:
        with self._lock:
            self._settings = None
            self._entries = {}

    def _remember(self, name: str, module: Any, paths: frozenset[str]) -> None:
        """Cache ``paths`` for ``module`` unless they can't be safely reused."""
        try:
            module_ref = weakref.ref(module)
        except TypeError:
            module_ref = None
        if (
            module_ref is None
            or _has_namespace_path(module)
            or _has_missing_source(module)
        ):
            self._entries.pop(name, None)
        else:
            self._entries[name] = _CachedModulePaths(module_ref, paths)


_watchable_module_paths: Final = _WatchableModulePaths()


def _find_watchable_paths(
    module: ModuleType,
    settings: _WatchablePathSettings,
    folder_black_list: FolderBlackList,
) -> frozenset[str]:
    return frozenset(
        path
        for path in get_module_paths(module)
        if not folder_black_list.is_blacklisted(path)
        and (
            file_util.file_is_in_folder_glob(path, settings.script_folder)
            or file_util.file_in_pythonpath(path)
        )
    )


def _is_namespace_path(path: object) -> bool:
    # The type is _NamespacePath through Python 3.14 and NamespacePath on 3.15+.
    return type(path).__name__ in {"_NamespacePath", "NamespacePath"}


def _has_namespace_path(module: Any) -> bool:
    try:
        return _is_namespace_path(module.__path__)
    except Exception:
        # Arbitrary sys.modules entries can raise anything on attribute access;
        # those aren't namespace packages.
        return False


def _has_missing_source(module: Any) -> bool:
    """Whether a file or directory the module says it was loaded from is missing.

    This happens briefly while an editor saves by deleting and recreating a file.
    """
    try:
        declared = [getattr(module, "__file__", None)]
        spec = getattr(module, "__spec__", None)
        if spec is not None and getattr(spec, "has_location", False):
            declared.append(spec.origin)
    except Exception:
        return False
    return any(isinstance(path, str) and not _is_valid_path(path) for path in declared)


def _queue_evictions(changed_path: str, module_names: set[str]) -> None:
    """Queue module evictions for one file change.

    Skip names that an earlier report of this change (same modification time)
    already queued, including children of a queued package, which the flush
    also evicts. Changes without a usable modification time always queue.
    """
    with _pending_evictions_lock:
        # Read the time under the lock, so a delayed report can't replace a
        # newer record that another session has already queued and flushed.
        try:
            modification_time = os.stat(changed_path).st_mtime
        except OSError:
            modification_time = 0.0

        # Always queue a 0.0 time: s3fs/fuse always report 0.0, and a missing
        # file is stored as 0.0 above, so those changes can't be told apart.
        if modification_time > 0.0:
            queued_time, queued_names = _queued_evictions_by_path.get(
                changed_path, (0.0, set())
            )
            if queued_time != modification_time:
                queued_names = set()
            queued_prefixes = tuple(f"{name}." for name in queued_names)
            module_names = {
                name
                for name in module_names
                if name not in queued_names and not name.startswith(queued_prefixes)
            }
            _queued_evictions_by_path[changed_path] = (
                modification_time,
                queued_names | module_names,
            )
        _pending_evictions.update(module_names)


def _evict_unless_importing(
    names: set[str], seen_unowned_locks: weakref.WeakSet[Any], *, force: bool
) -> list[str]:
    """Remove ``names`` and their submodules from ``sys.modules``.

    Skip the removal while another thread is importing a module in that tree,
    unless ``force`` is set. Return the modules other threads are importing.
    """
    prefixes = tuple(f"{name}." for name in names)
    evicted: list[Any] = []
    # Hold the global import lock so no import can start between the check and
    # the removal: imports fetch their module lock under it. Imports that
    # fetched their lock just before are handled in _modules_being_imported.
    # Finders also search under this lock, so the flush timeout doesn't bound
    # this call.
    _imp.acquire_lock()
    try:
        importing = _modules_being_imported(names, prefixes, seen_unowned_locks)
        if force or not importing:
            evicted = [
                sys.modules.pop(key, None)
                for key in list(sys.modules)
                if key in names or key.startswith(prefixes)
            ]
    finally:
        _imp.release_lock()
    # Drop the removed modules only after releasing the import lock, so none
    # is deallocated (running arbitrary __del__ code) while it is held.
    del evicted
    return importing


def _modules_being_imported(
    names: set[str],
    prefixes: tuple[str, ...],
    seen_unowned_locks: weakref.WeakSet[Any],
) -> list[str]:
    """Return the modules in the evicted tree that should delay the eviction.

    These are the modules another thread is importing, plus those whose
    unowned lock this flush sees for the first time, because an importer may
    be about to acquire it.

    While a thread loads module ``N``, it holds CPython's lock for ``N``,
    including during both steps that raise KeyError if ``sys.modules`` loses
    an entry:

    - Popping ``N`` from ``sys.modules`` after running its code.
    - Reading package ``P`` from ``sys.modules`` while importing ``P.child``.
      Only the child's lock is held then, so children that aren't in
      ``sys.modules`` yet count too.

    A lock nobody owns counts only the first time this flush sees it:

    - An importer may have fetched the lock but not acquired it yet. Removing
      modules before it acquires the lock is safe, because it checks
      ``sys.modules`` again. But it acquires the lock and checks for its
      parent package without the global import lock, so it could do both
      while this flush removes modules. Counting the lock once gives it one
      poll interval to take it.
    - Counting it every time would stall the flush until the timeout, because
      Python 3.15 keeps a failed import's lock alive while its exception is
      referenced.

    This is best effort: an importer paused for longer than one poll between
    fetching and acquiring the lock can still fail.

    The caller must hold the global import lock, which guards the lock registry.
    """
    module_locks = getattr(_bootstrap, "_module_locks", None)
    if not isinstance(module_locks, dict):
        # The import system doesn't expose its module locks, so don't wait.
        return []

    current_thread_id = threading.get_ident()
    importing = []
    # Iterate over a copy: releasing the last reference to a lock removes
    # its registry entry.
    for name, lock_ref in list(module_locks.items()):
        if name not in names and not name.startswith(prefixes):
            continue
        lock = lock_ref()
        if lock is None:
            continue
        owner = getattr(lock, "owner", None)
        if owner == current_thread_id:
            # This thread's own import can't finish while it waits here.
            continue
        if owner is None:
            if lock in seen_unowned_locks:
                continue
            seen_unowned_locks.add(lock)
        importing.append(name)
    return importing


def get_module_paths(module: ModuleType) -> set[str]:
    paths_extractors: list[Callable[[ModuleType], list[str | None]]] = [
        # https://docs.python.org/3/reference/datamodel.html
        # __file__ is the pathname of the file from which the module was loaded
        # if it was loaded from a file.
        # The __file__ attribute may be missing for certain types of modules
        lambda m: [m.__file__] if hasattr(m, "__file__") else list[str | None](),
        # https://docs.python.org/3/reference/import.html#__spec__
        # The __spec__ attribute is set to the module spec that was used
        # when importing the module. one exception is __main__,
        # where __spec__ is set to None in some cases.
        # https://www.python.org/dev/peps/pep-0451/#id16
        # "origin" in an import context means the system
        # (or resource within a system) from which a module originates
        # ... It is up to the loader to decide on how to interpret
        # and use a module's origin, if at all.
        lambda m: (
            [m.__spec__.origin]
            if hasattr(m, "__spec__") and m.__spec__ is not None
            else list[str | None]()
        ),
        # https://www.python.org/dev/peps/pep-0420/
        # Namespace packages expose a path object whose _path lists the
        # package locations.
        lambda m: (
            cast("list[str | None]", list(m.__path__._path))  # ty: ignore[invalid-argument-type]
            if hasattr(m, "__path__")
            # This check prevents issues with torch classes:
            # https://github.com/streamlit/streamlit/issues/10992
            and _is_namespace_path(m.__path__)
            and hasattr(m.__path__, "_path")
            else list[str | None]()
        ),
    ]

    all_paths = set()
    for extract_paths in paths_extractors:
        potential_paths = []
        try:
            potential_paths = extract_paths(module)
        except AttributeError:
            # Some modules might not have __file__ or __spec__ attributes.
            pass
        except Exception:
            _LOGGER.warning(
                "Examining the path of %s raised:", module.__name__, exc_info=True
            )

        all_paths.update(
            [os.path.realpath(str(p)) for p in potential_paths if _is_valid_path(p)]
        )
    return all_paths


def _is_valid_path(path: str | None) -> bool:
    return isinstance(path, str) and (os.path.isfile(path) or os.path.isdir(path))
