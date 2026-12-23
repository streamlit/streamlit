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

import atexit
import os
import re
import shutil
import tempfile
import threading
import uuid
from collections import defaultdict
from typing import TYPE_CHECKING, Final

from streamlit import util
from streamlit.runtime.stats import CACHE_MEMORY_FAMILY, CacheStat, group_cache_stats
from streamlit.runtime.uploaded_file_manager import (
    UploadedFileManager,
    UploadedFileRec,
    UploadFileUrlInfo,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

_COPY_ROOT_PREFIX: Final = "streamlit-uploads-"
_FALLBACK_FILE_STEM: Final = "upload"
# Keeps file names under the 255-byte limit of common Linux file systems, and
# leaves room for the temp directory within Windows' 260-character path limit.
_MAX_FILE_NAME_BYTES: Final = 128
_MAX_SUFFIX_LENGTH: Final = 16
_PATH_SEPARATORS: Final = re.compile(r"[/\\]")
# ASCII control characters and characters Windows forbids in file names.
_UNSAFE_FILE_NAME_CHARS: Final = re.compile(r'[\x00-\x1f\x7f<>:"|?*]')
_WINDOWS_RESERVED_NAMES: Final = frozenset(
    {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
    | {f"{device}{digit}" for device in ("COM", "LPT") for digit in "0123456789¹²³"}
)


def _safe_file_name(name: str) -> str:
    """Return the last segment of an upload's name, sanitized and shortened."""
    base = _PATH_SEPARATORS.split(name)[-1]
    # Windows drops trailing spaces and dots. Stripping them also empties "."
    # and "..".
    base = _UNSAFE_FILE_NAME_CHARS.sub("_", base).rstrip(" .")
    stem, suffix = os.path.splitext(base)
    # Treat a longer suffix, as in "notes.2024-final-version", as part of the
    # stem so it can be shortened.
    if len(suffix) > _MAX_SUFFIX_LENGTH:
        stem, suffix = base, ""
    max_stem_bytes = _MAX_FILE_NAME_BYTES - len(suffix.encode())
    # Ignoring decode errors drops a multibyte character that the cut split.
    stem = stem.encode()[:max_stem_bytes].decode(errors="ignore")
    if not suffix:
        # The cut can leave a trailing space or dot again.
        stem = stem.rstrip(" .")
    # Windows reserves device names with any extension, so "con.tar.gz" is
    # reserved too.
    if not stem or stem.split(".")[0].strip().upper() in _WINDOWS_RESERVED_NAMES:
        stem = _FALLBACK_FILE_STEM
    return stem + suffix


def _write_file_copy(root: str, name: str, data: bytes) -> str:
    """Write data into a new private directory under root and return the file's path."""
    copy_dir = tempfile.mkdtemp(dir=root)
    path = os.path.join(copy_dir, _safe_file_name(name))
    try:
        with open(path, "xb") as file:
            file.write(data)
    except BaseException:
        shutil.rmtree(copy_dir, ignore_errors=True)
        raise
    return path


def _remove_file_copy(path: str) -> None:
    """Delete a copy together with its directory.

    Removing the directory also deletes files that a library created next to
    the copy, such as SQLite journals.
    """
    shutil.rmtree(os.path.dirname(path), ignore_errors=True)


class MemoryUploadedFileManager(UploadedFileManager):
    """Holds files uploaded by users of the running Streamlit app.
    This class can be used safely from multiple threads simultaneously.

    The manager keeps files in memory. ``get_file_path`` also writes a copy of
    a file to a private temporary directory on first request, and deletes the
    copy when the file is removed or replaced, or when its session ends.
    """

    def __init__(self, upload_endpoint: str) -> None:
        self.file_storage: dict[str, dict[str, UploadedFileRec]] = defaultdict(dict)
        self.endpoint = upload_endpoint
        self._total_bytes = 0
        self._file_count = 0
        self._lock = threading.Lock()
        # Paths of the copies written by get_file_path, by session and file ID.
        self._file_copies: dict[str, dict[str, str]] = {}
        self._file_copy_root: str | None = None

    @property
    def stats_families(self) -> Sequence[str]:
        return (CACHE_MEMORY_FAMILY,)

    def get_files(
        self, session_id: str, file_ids: Sequence[str]
    ) -> list[UploadedFileRec]:
        """Return a  list of UploadedFileRec for a given sequence of file_ids.

        Parameters
        ----------
        session_id
            The ID of the session that owns the files.
        file_ids
            The sequence of ids associated with files to retrieve.

        Returns
        -------
        List[UploadedFileRec]
            A list of URL UploadedFileRec instances, each instance contains information
            about uploaded file.
        """
        with self._lock:
            # Use `.get` instead of indexing so that reading files for an
            # unknown session does not create an empty entry in the defaultdict.
            session_storage = self.file_storage.get(session_id)
            if session_storage is None:
                return []

            return [
                file_rec
                for file_id in file_ids
                if (file_rec := session_storage.get(file_id)) is not None
            ]

    def remove_session_files(self, session_id: str) -> None:
        """Remove all files associated with a given session."""
        with self._lock:
            session_storage = self.file_storage.pop(session_id, None)
            if session_storage is not None:
                self._total_bytes -= sum(
                    len(file.data) for file in session_storage.values()
                )
                self._file_count -= len(session_storage)
            session_copies = self._file_copies.pop(session_id, {})

        for copy_path in session_copies.values():
            _remove_file_copy(copy_path)

    def __repr__(self) -> str:
        return util.repr_(self)

    def add_file(
        self,
        session_id: str,
        file: UploadedFileRec,
    ) -> None:
        """
        Safe to call from any thread.

        Parameters
        ----------
        session_id
            The ID of the session that owns the file.
        file
            The file to add.
        """
        with self._lock:
            session_storage = self.file_storage[session_id]
            old_file = session_storage.get(file.file_id)
            if old_file is not None:
                self._total_bytes -= len(old_file.data)
            else:
                self._file_count += 1

            session_storage[file.file_id] = file
            self._total_bytes += len(file.data)
            # Delete the copy of the replaced contents so it's never returned
            # for the new ones.
            stale_copy_path = self._file_copies.get(session_id, {}).pop(
                file.file_id, None
            )

        if stale_copy_path is not None:
            _remove_file_copy(stale_copy_path)

    def remove_file(self, session_id: str, file_id: str) -> None:
        """Remove file with given file_id associated with a given session."""
        with self._lock:
            # Use `.get` instead of indexing so that removing a file for an
            # unknown session does not create an empty entry in the defaultdict.
            session_storage = self.file_storage.get(session_id)
            if session_storage is not None:
                file = session_storage.pop(file_id, None)
                if file is not None:
                    self._total_bytes -= len(file.data)
                    self._file_count -= 1
            copy_path = self._file_copies.get(session_id, {}).pop(file_id, None)

        if copy_path is not None:
            _remove_file_copy(copy_path)

    def get_file_path(
        self, session_id: str, file_id: str, *, name: str, data: bytes
    ) -> str | None:
        """Return the path of a copy of an uploaded file on disk.

        The first call for a file writes ``data`` into a new private directory,
        to a file named after the last segment of ``name``. Later calls return
        the same path without rewriting the file, unless the copy was deleted
        from disk. ``remove_file``, ``add_file`` with the same file ID, and
        ``remove_session_files`` delete the copy.

        Safe to call from any thread.

        Parameters
        ----------
        session_id
            The ID of the session that owns the file.
        file_id
            The ID of the file. It identifies the copy but is never part of
            its path.
        name
            The name of the file, used to name the copy.
        data
            The contents to write to the copy.

        Returns
        -------
        str or None
            The absolute path of the copy, or ``None`` if the session is unknown
            or has ended, or if the file was removed or replaced while the copy
            was being written.
        """
        # Check the session, not the record: st.chat_input removes its records
        # right after reading them, and their files still need copies.
        with self._lock:
            session_storage = self.file_storage.get(session_id)
            if session_storage is None:
                return None
            record_before_write = session_storage.get(file_id)
            path_before_write = self._file_copies.get(session_id, {}).get(file_id)

        if path_before_write is not None and os.path.isfile(path_before_write):
            return path_before_write

        # Write without holding the lock, so a large file doesn't block other
        # sessions' uploads.
        new_path = _write_file_copy(self._get_file_copy_root(), name, data)

        stale_path: str | None
        result: str | None
        with self._lock:
            session_storage = self.file_storage.get(session_id)
            path_after_write = self._file_copies.get(session_id, {}).get(file_id)
            if session_storage is None or (
                record_before_write is not None
                and session_storage.get(file_id) is not record_before_write
            ):
                # The session ended, or the file was removed or replaced, while
                # writing the copy.
                stale_path, result = new_path, None
            elif path_after_write is not None and path_after_write != path_before_write:
                # Another thread published a copy first.
                stale_path, result = new_path, path_after_write
            else:
                # The first copy, or the replacement for one deleted from disk.
                self._file_copies.setdefault(session_id, {})[file_id] = new_path
                stale_path, result = path_before_write, new_path

        if stale_path is not None:
            _remove_file_copy(stale_path)
        return result

    def _get_file_copy_root(self) -> str:
        """Return the private temporary directory that holds this manager's copies."""
        with self._lock:
            # Recreate the root if a temp cleaner deleted it on a long-running
            # server.
            if self._file_copy_root is None or not os.path.isdir(self._file_copy_root):
                # Python 3.11 returns a relative path for a relative temp dir.
                self._file_copy_root = os.path.abspath(
                    tempfile.mkdtemp(prefix=_COPY_ROOT_PREFIX)
                )
                atexit.register(shutil.rmtree, self._file_copy_root, ignore_errors=True)
            return self._file_copy_root

    def get_upload_urls(
        self, session_id: str, file_names: Sequence[str]
    ) -> list[UploadFileUrlInfo]:
        """Return a list of UploadFileUrlInfo for a given sequence of file_names."""
        result = []
        for _ in file_names:
            file_id = str(uuid.uuid4())
            result.append(
                UploadFileUrlInfo(
                    file_id=file_id,
                    upload_url=f"{self.endpoint}/{session_id}/{file_id}",
                    delete_url=f"{self.endpoint}/{session_id}/{file_id}",
                )
            )
        return result

    def get_stats(
        self,
        family_names: Sequence[str] | None = None,  # noqa: ARG002
    ) -> dict[str, list[CacheStat]]:
        """Return the manager's CacheStats.

        Safe to call from any thread.
        """
        with self._lock:
            total_bytes = self._total_bytes
            file_count = self._file_count

        # Emit a stat whenever any files are tracked, even if they are all
        # zero-byte uploads (matching the previous per-file behavior). Gating on
        # total_bytes alone would drop zero-byte uploads from the metrics.
        if file_count == 0:
            return {}

        stats = [
            CacheStat(
                category_name="UploadedFileManager",
                cache_name="",
                byte_length=total_bytes,
            )
        ]
        # In general, get_stats methods need to be able to return only requested stat
        # families, but this method only returns a single family, and we're guaranteed
        # that it was one of those requested if we make it here.
        return {CACHE_MEMORY_FAMILY: group_cache_stats(stats)}
