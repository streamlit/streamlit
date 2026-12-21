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

"""Unit tests for the file copies written by MemoryUploadedFileManager."""

from __future__ import annotations

import os
import shutil
import stat
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from streamlit.runtime import memory_uploaded_file_manager
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
from streamlit.runtime.uploaded_file_manager import UploadedFileRec
from tests.exception_capturing_thread import call_on_threads

_SESSION_ID = "session"
_FILE = UploadedFileRec(
    file_id="file-id", name="models/mesh.final.STL", type="model/stl", data=b"solid"
)


@pytest.fixture
def temp_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Make tmp_path the default temp directory."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    return tmp_path


@pytest.fixture
def atexit_register(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Record atexit registrations instead of keeping them for the test process."""
    register = MagicMock()
    monkeypatch.setattr(memory_uploaded_file_manager.atexit, "register", register)
    return register


@pytest.fixture
def mgr(temp_dir: Path, atexit_register: MagicMock) -> MemoryUploadedFileManager:
    """Return a manager that holds _FILE in _SESSION_ID."""
    mgr = MemoryUploadedFileManager("/mock/upload")
    mgr.add_file(_SESSION_ID, _FILE)
    return mgr


def _get_file_path(
    mgr: MemoryUploadedFileManager,
    session_id: str = _SESSION_ID,
    file: UploadedFileRec = _FILE,
) -> str:
    path = mgr.get_file_path(session_id, file.file_id, name=file.name, data=file.data)
    assert path is not None
    return path


def _copy_root(mgr: MemoryUploadedFileManager) -> Path:
    assert mgr._file_copy_root is not None
    return Path(mgr._file_copy_root)


def test_adding_files_does_not_write_to_disk(
    mgr: MemoryUploadedFileManager, temp_dir: Path
) -> None:
    """Uploads stay in memory until a path is requested."""
    assert list(temp_dir.iterdir()) == []
    assert mgr._file_copy_root is None


def test_get_file_path_writes_copy_with_original_name(
    mgr: MemoryUploadedFileManager, temp_dir: Path
) -> None:
    """The copy has the upload's contents and keeps its base name and extension."""
    stats_before = mgr.get_stats()

    path = Path(_get_file_path(mgr))

    assert path.is_absolute()
    assert path.name == "mesh.final.STL"
    assert path.read_bytes() == _FILE.data
    assert path.parent.parent.name.startswith("streamlit-uploads-")
    assert path.parent.parent.parent == temp_dir
    # Copies on disk don't count toward the in-memory upload stats.
    assert mgr.get_stats() == stats_before


def test_get_file_path_returns_same_path_without_rewriting(
    mgr: MemoryUploadedFileManager,
) -> None:
    """Later calls return the existing copy, even when given other contents."""
    path = _get_file_path(mgr)
    Path(path).write_bytes(b"changed by a library")

    second_path = mgr.get_file_path(
        _SESSION_ID, _FILE.file_id, name="other.txt", data=b"other"
    )

    assert second_path == path
    assert Path(path).read_bytes() == b"changed by a library"


def test_get_file_path_rewrites_copy_deleted_from_disk(
    mgr: MemoryUploadedFileManager,
) -> None:
    """A copy that disappeared from disk is written again."""
    path = _get_file_path(mgr)
    os.remove(path)

    new_path = _get_file_path(mgr)

    assert Path(new_path).read_bytes() == _FILE.data
    # The directory of the deleted copy is cleaned up.
    assert not os.path.exists(os.path.dirname(path))


@pytest.mark.parametrize(
    ("name", "expected_file_name"),
    [
        ("photos/2024/a.jpg", "a.jpg"),
        ("C:\\Users\\me\\data.csv", "data.csv"),
        ("../../etc/passwd", "passwd"),
        ("..", "upload"),
        ("", "upload"),
        ("folder/", "upload"),
        ("bad:name?.txt", "bad_name_.txt"),
        ("nul\x00byte.txt", "nul_byte.txt"),
        ("CON.txt", "upload.txt"),
        ("con.tar.gz", "upload.gz"),
        ("CONIN$", "upload"),
        ("COM¹.txt", "upload.txt"),
        ("trailing dot.", "trailing dot"),
    ],
)
def test_get_file_path_sanitizes_file_names(
    mgr: MemoryUploadedFileManager, name: str, expected_file_name: str
) -> None:
    """The copy is named after the sanitized last segment of the upload's name
    and sits directly in its own directory under the root."""
    file = UploadedFileRec(file_id="id", name=name, type="type", data=b"data")
    mgr.add_file(_SESSION_ID, file)

    path = Path(_get_file_path(mgr, file=file))

    assert path.name == expected_file_name
    assert path.parent.parent == _copy_root(mgr)
    assert path.read_bytes() == b"data"


@pytest.mark.parametrize(
    ("name", "expected_file_name"),
    [
        ("a" * 300 + ".txt", "a" * 124 + ".txt"),
        # Three bytes per character: the limit is in bytes, and the cut never
        # splits a character.
        ("文" * 100 + ".txt", "文" * 41 + ".txt"),
        # An overly long suffix counts as part of the stem, not an extension.
        ("report." + "x" * 200, "report." + "x" * 121),
        # A cut that ends at a space doesn't leave a trailing space.
        ("a" * 127 + " bbb", "a" * 127),
    ],
)
def test_get_file_path_truncates_long_names_keeping_extension(
    mgr: MemoryUploadedFileManager, name: str, expected_file_name: str
) -> None:
    """Long names are shortened to at most 128 bytes, keeping the extension."""
    file = UploadedFileRec(file_id="id", name=name, type="type", data=b"data")
    mgr.add_file(_SESSION_ID, file)

    path = Path(_get_file_path(mgr, file=file))

    assert path.name == expected_file_name
    assert path.read_bytes() == b"data"


@pytest.mark.parametrize("file_id", ["..\\..\\escape", "../escape"])
def test_get_file_path_ignores_file_id_for_location(
    mgr: MemoryUploadedFileManager, file_id: str
) -> None:
    """A client-controlled file ID can't move the copy out of the copy directory."""
    file = UploadedFileRec(file_id=file_id, name="a.txt", type="type", data=b"data")
    mgr.add_file(_SESSION_ID, file)

    path = Path(_get_file_path(mgr, file=file))

    assert path.parent.parent == _copy_root(mgr)
    assert path.name == "a.txt"


def test_failed_write_leaves_no_copy_directory(
    mgr: MemoryUploadedFileManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A write error propagates and removes the copy's directory."""

    def open_on_full_disk(*args: object, **kwargs: object) -> None:
        raise OSError("No space left on device")

    # Shadow the builtin inside the module only.
    monkeypatch.setattr(
        memory_uploaded_file_manager, "open", open_on_full_disk, raising=False
    )

    with pytest.raises(OSError, match="No space left on device"):
        _get_file_path(mgr)

    assert list(_copy_root(mgr).iterdir()) == []
    assert mgr._file_copies == {}


def test_get_file_path_returns_none_for_unknown_session(
    mgr: MemoryUploadedFileManager, temp_dir: Path
) -> None:
    """A session without uploads gets no copy, and nothing is written."""
    path = mgr.get_file_path(
        "unknown-session", _FILE.file_id, name=_FILE.name, data=_FILE.data
    )

    assert path is None
    assert list(temp_dir.iterdir()) == []


def test_get_file_path_works_after_record_was_removed(
    mgr: MemoryUploadedFileManager,
) -> None:
    """A copy can be created after remove_file, and is deleted at session end."""
    # st.chat_input removes records from the manager before user code runs.
    mgr.remove_file(_SESSION_ID, _FILE.file_id)

    path = _get_file_path(mgr)
    assert Path(path).read_bytes() == _FILE.data

    mgr.remove_session_files(_SESSION_ID)
    assert not os.path.exists(path)


def test_remove_file_deletes_copy(mgr: MemoryUploadedFileManager) -> None:
    """Removing the file deletes its copy and the copy's directory."""
    path = _get_file_path(mgr)
    # A file that a library created next to the copy, like an SQLite journal.
    Path(f"{path}-journal").write_bytes(b"")

    mgr.remove_file(_SESSION_ID, _FILE.file_id)

    assert not os.path.exists(os.path.dirname(path))
    assert list(_copy_root(mgr).iterdir()) == []


def test_add_file_with_same_id_deletes_copy(mgr: MemoryUploadedFileManager) -> None:
    """Re-adding a file ID deletes the old copy, so the next copy has new contents."""
    path = _get_file_path(mgr)
    replacement = _FILE._replace(data=b"replacement")

    mgr.add_file(_SESSION_ID, replacement)

    assert not os.path.exists(path)
    new_path = _get_file_path(mgr, file=replacement)
    assert Path(new_path).read_bytes() == b"replacement"


def test_remove_session_files_deletes_only_that_sessions_copies(
    mgr: MemoryUploadedFileManager,
) -> None:
    """Ending a session deletes its copies and leaves other sessions' copies."""
    mgr.add_file("other-session", _FILE)
    path = _get_file_path(mgr)
    other_path = _get_file_path(mgr, session_id="other-session")
    assert path != other_path

    mgr.remove_session_files(_SESSION_ID)

    assert not os.path.exists(path)
    assert Path(other_path).read_bytes() == _FILE.data
    assert (
        mgr.get_file_path(_SESSION_ID, _FILE.file_id, name=_FILE.name, data=_FILE.data)
        is None
    )


def test_copy_written_while_session_ends_is_discarded(
    mgr: MemoryUploadedFileManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A copy finished after the session ended is deleted instead of returned."""
    written_paths: list[str] = []
    write_file_copy = memory_uploaded_file_manager._write_file_copy

    def write_while_session_ends(root: str, name: str, data: bytes) -> str:
        written_paths.append(write_file_copy(root, name, data))
        mgr.remove_session_files(_SESSION_ID)
        return written_paths[-1]

    monkeypatch.setattr(
        memory_uploaded_file_manager, "_write_file_copy", write_while_session_ends
    )

    path = mgr.get_file_path(
        _SESSION_ID, _FILE.file_id, name=_FILE.name, data=_FILE.data
    )

    assert path is None
    assert len(written_paths) == 1
    assert not os.path.exists(written_paths[0])
    assert mgr._file_copies == {}


@pytest.mark.parametrize("change", ["remove", "replace"])
def test_copy_written_while_file_is_removed_or_replaced_is_discarded(
    mgr: MemoryUploadedFileManager, monkeypatch: pytest.MonkeyPatch, change: str
) -> None:
    """A copy finished after its file was removed or replaced isn't published."""
    written_paths: list[str] = []
    write_file_copy = memory_uploaded_file_manager._write_file_copy

    def write_while_file_changes(root: str, name: str, data: bytes) -> str:
        written_paths.append(write_file_copy(root, name, data))
        if change == "remove":
            mgr.remove_file(_SESSION_ID, _FILE.file_id)
        else:
            mgr.add_file(_SESSION_ID, _FILE._replace(data=b"replacement"))
        return written_paths[-1]

    monkeypatch.setattr(
        memory_uploaded_file_manager, "_write_file_copy", write_while_file_changes
    )

    path = mgr.get_file_path(
        _SESSION_ID, _FILE.file_id, name=_FILE.name, data=_FILE.data
    )

    assert path is None
    assert not os.path.exists(written_paths[0])
    assert mgr._file_copies.get(_SESSION_ID, {}) == {}


def test_concurrent_first_access_publishes_one_copy(
    mgr: MemoryUploadedFileManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Threads racing for the first copy all get the same path, and one copy remains."""
    num_threads = 10
    # Every thread writes its copy before any thread registers one.
    barrier = threading.Barrier(num_threads, timeout=5)
    write_file_copy = memory_uploaded_file_manager._write_file_copy

    def write_and_wait(root: str, name: str, data: bytes) -> str:
        path = write_file_copy(root, name, data)
        barrier.wait()
        return path

    monkeypatch.setattr(
        memory_uploaded_file_manager, "_write_file_copy", write_and_wait
    )
    paths: list[str] = []

    call_on_threads(
        lambda _: paths.append(_get_file_path(mgr)),
        num_threads=num_threads,
        timeout=5,
        attach_script_run_ctx=False,
    )

    assert len(paths) == num_threads
    assert len(set(paths)) == 1
    assert list(_copy_root(mgr).iterdir()) == [Path(paths[0]).parent]


def test_copy_root_is_private_and_removed_at_exit(
    mgr: MemoryUploadedFileManager, atexit_register: MagicMock
) -> None:
    """The copy directory is created once, private to the user, and removed at exit."""
    other_file = _FILE._replace(file_id="other-file-id")
    mgr.add_file(_SESSION_ID, other_file)
    _get_file_path(mgr)
    _get_file_path(mgr, file=other_file)

    root = _copy_root(mgr)
    atexit_register.assert_called_once_with(
        shutil.rmtree, str(root), ignore_errors=True
    )
    if sys.platform != "win32":
        assert stat.S_IMODE(root.stat().st_mode) == 0o700


def test_copy_root_is_recreated_after_external_removal(
    mgr: MemoryUploadedFileManager, atexit_register: MagicMock
) -> None:
    """A copy directory deleted by a temp cleaner is created again."""
    _get_file_path(mgr)
    old_root = _copy_root(mgr)
    shutil.rmtree(old_root)

    path = _get_file_path(mgr)

    assert Path(path).read_bytes() == _FILE.data
    assert _copy_root(mgr) != old_root
    assert atexit_register.call_count == 2


def test_get_file_path_is_absolute_for_relative_temp_dir(
    mgr: MemoryUploadedFileManager, temp_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A relative temp directory still gives an absolute path."""
    monkeypatch.chdir(temp_dir)
    monkeypatch.setattr(tempfile, "tempdir", ".")

    path = _get_file_path(mgr)

    assert os.path.isabs(path)
    assert Path(path).is_relative_to(temp_dir.resolve())


def test_get_file_path_does_not_start_threads(
    emscripten_without_threads: None, mgr: MemoryUploadedFileManager
) -> None:
    """Copies are written and deleted without threads, as on Emscripten."""
    path = _get_file_path(mgr)
    assert Path(path).read_bytes() == _FILE.data

    mgr.remove_file(_SESSION_ID, _FILE.file_id)
    assert not os.path.exists(path)
