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

"""A bunch of useful utilities for the watcher.

These are functions that only make sense within the watcher. In particular,
functions that use streamlit.config can go here to avoid a dependency cycle.
"""

from __future__ import annotations

import ntpath
import os
import time
from pathlib import Path
from typing import TYPE_CHECKING, TypeVar

from streamlit import env_util
from streamlit.errors import StreamlitMaxRetriesError
from streamlit.util import calc_hash

if TYPE_CHECKING:
    from collections.abc import Callable, Generator

# How many times to try to grab the content hash.
_MAX_RETRIES = 5

# How long to wait between retries.
_RETRY_WAIT_SECS = 0.1

_WINDOWS_EXTENDED_PATH_PREFIX = "\\\\?\\"
_WINDOWS_EXTENDED_UNC_PATH_PREFIX = "\\\\?\\UNC\\"


def _normalize_path_for_comparison(path: str) -> str:
    """Normalize an already-absolute path for comparisons."""
    if not env_util.IS_WINDOWS:
        return os.path.normcase(path)

    # Windows APIs can represent the same path as either ``C:\\...`` or
    # ``\\\\?\\C:\\...``. Python's ntpath treats those as different drives, so
    # convert extended drive and UNC paths to their standard spelling before
    # comparing them. Other device namespace paths (neither drive nor UNC) are
    # left unchanged.
    if path.casefold().startswith(_WINDOWS_EXTENDED_UNC_PATH_PREFIX.casefold()):
        # ``\\\\?\\UNC\\server\\share`` -> ``\\\\server\\share``
        path = "\\\\" + path[len(_WINDOWS_EXTENDED_UNC_PATH_PREFIX) :]
    elif path.startswith(_WINDOWS_EXTENDED_PATH_PREFIX):
        remainder = path[len(_WINDOWS_EXTENDED_PATH_PREFIX) :]
        # ``\\\\?\\C:\\...`` -> ``C:\\...``, but only for drive-letter paths.
        if (
            len(remainder) >= 3
            and remainder[0].isalpha()
            and remainder[1] == ":"
            and remainder[2] in "\\/"
        ):
            path = remainder

    return ntpath.normcase(path)


def paths_are_same(path1: str, path2: str) -> bool:
    """Return whether two paths have the same canonical representation."""
    return _normalize_path_for_comparison(path1) == _normalize_path_for_comparison(
        path2
    )


def path_is_in_directory(path: str, directory: str) -> bool:
    """Return whether a path is inside a directory without raising on drives."""
    normalized_path = _normalize_path_for_comparison(path)
    normalized_directory = _normalize_path_for_comparison(directory)
    commonpath = ntpath.commonpath if env_util.IS_WINDOWS else os.path.commonpath

    try:
        return (
            commonpath([normalized_directory, normalized_path]) == normalized_directory
        )
    except ValueError:
        # commonpath raises for paths on different Windows drives, or when
        # absolute and relative paths are mixed. Neither can be a child path.
        return False


def calc_hash_with_blocking_retries(
    path: str,
    *,  # keyword-only arguments:
    glob_pattern: str | None = None,
    allow_nonexistent: bool = False,
) -> str:
    """Calculate the hash of a given path.

    For a file, this means calculating the hash of the file's contents. For a
    directory, we concatenate the directory's path with the names of all the
    files in it and calculate the hash of that.

    IMPORTANT: This method calls time.sleep(), which blocks execution. So you
    should only use this outside the main thread.
    """

    if allow_nonexistent and not os.path.exists(path):
        content = path.encode("UTF-8")
    elif os.path.isdir(path):
        glob_pattern = glob_pattern or "*"
        content = _stable_dir_identifier(path, glob_pattern).encode("UTF-8")
    else:
        # There's a race condition where sometimes file_path no longer exists when
        # we try to read it (since the file is in the process of being written).
        # So here we retry a few times using this loop. See issue #186.
        try:
            content = _do_with_retries(
                lambda: _get_file_content(path),
                (FileNotFoundError, PermissionError),
                path,
            )
        except StreamlitMaxRetriesError:
            # If allow_nonexistent is True and the file was deleted between our
            # exists check and the read, treat it as nonexistent instead of raising.
            if allow_nonexistent:
                content = path.encode("UTF-8")
            else:
                raise

    return calc_hash(content)


def path_modification_time(path: str, allow_nonexistent: bool = False) -> float:
    """Return the modification time of a path (file or directory).

    If allow_nonexistent is True and the path does not exist, we return 0.0 to
    guarantee that any file/dir later created at the path has a later
    modification time than the last time returned by this function for that
    path.

    If allow_nonexistent is False and no file/dir exists at the path, a
    FileNotFoundError is raised (by os.stat).

    For any path that does correspond to an existing file/dir, we return its
    modification time.
    """
    if allow_nonexistent and not os.path.exists(path):
        return 0.0

    # Use retries to avoid race condition where file may be in the process of being
    # modified.
    try:
        return _do_with_retries(
            lambda: os.stat(path).st_mtime,
            (FileNotFoundError, PermissionError),
            path,
        )
    except StreamlitMaxRetriesError:
        # If allow_nonexistent is True and the file was deleted between our
        # exists check and the stat call, return 0.0 instead of raising.
        # This handles the race condition where a file is deleted while being watched.
        if allow_nonexistent:
            return 0.0
        raise


def _get_file_content(file_path: str) -> bytes:
    with open(file_path, "rb") as f:
        return f.read()


def _dirfiles(dir_path: str, glob_pattern: str) -> str:
    p = Path(dir_path)
    filenames = sorted(
        [
            f.name
            for f in p.glob(glob_pattern)
            if not f.name.startswith(".")
            and "__pycache__" not in f.relative_to(p).parts
            and f.suffix not in {".pyc", ".pyo"}
        ]
    )
    return "+".join(filenames)


def _stable_dir_identifier(dir_path: str, glob_pattern: str) -> str:
    """Wait for the files in a directory to look stable-ish before returning an id.

    We do this to deal with problems that would otherwise arise from many tools
    (e.g. git) and editors (e.g. vim) "editing" files (from the user's
    perspective) by doing some combination of deleting, creating, and moving
    various files under the hood.

    Because of this, we're unable to rely on FileSystemEvents that we receive
    from watchdog to determine when a file has been added to or removed from a
    directory.

    This is a bit of an unfortunate situation, but the approach we take here is
    most likely fine as:
      - The worst thing that can happen taking this approach is a false
        positive page added/removed notification, which isn't too disastrous
        and can just be ignored.
      - It is impossible (that is, I'm fairly certain that the problem is
        undecidable) to know whether a file created/deleted/moved event
        corresponds to a legitimate file creation/deletion/move or is part of
        some sequence of events that results in what the user sees as a file
        "edit".
    """
    dirfiles = _dirfiles(dir_path, glob_pattern)

    for _ in _retry_dance():
        new_dirfiles = _dirfiles(dir_path, glob_pattern)
        if dirfiles == new_dirfiles:
            break

        dirfiles = new_dirfiles

    return f"{dir_path}+{dirfiles}"


T = TypeVar("T")


def _do_with_retries(
    orig_fn: Callable[[], T],
    exceptions: type[Exception] | tuple[type[Exception], ...],
    path: str | Path,
) -> T:
    """Helper for retrying a function.

    Calls `orig_fn`. If any exception in `exceptions` is raised, retry.

    To use this, just replace things like this...

        result = thing_to_do(file_path, a, b, c)

    ...with this:

        result = _do_with_retries(
            lambda: thing_to_do(file_path, a, b, c),
            exceptions=(ExceptionType1, ExceptionType2),
            file_path, # For pretty error message.
        )
    """

    for i in _retry_dance():
        try:
            return orig_fn()
        except exceptions as ex:
            if i >= _MAX_RETRIES - 1:
                raise StreamlitMaxRetriesError(
                    f"Unable to access file or folder: {path}"
                ) from ex
            # Continue with loop to either retry or raise MaxRetriesError.

    raise StreamlitMaxRetriesError(  # pragma: no cover - defensive
        f"Unable to access file or folder: {path}"
    )


def _retry_dance() -> Generator[int, None, None]:
    """Helper for writing a retry loop.

    This is useful to make sure all our retry loops work the same way. For example,
    prior to this helper, some loops had time.sleep() *before the first try*, which just
    slowed things down for no reason.

    Usage:

    for i in _retry_dance():
        # Do the thing you want to retry automatically.
        the_thing_worked = do_thing()

        # Don't forget to include a break/return when the thing you're trying to do
        # works.
        if the_thing_worked:
            break
    """
    for i in range(_MAX_RETRIES):
        yield i
        time.sleep(_RETRY_WAIT_SECS)
