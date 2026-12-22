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

"""Unit tests for UploadedFileManager"""

from __future__ import annotations

import pickle
import tempfile
import unittest
from pathlib import Path
from typing import TYPE_CHECKING, cast
from unittest.mock import MagicMock, patch

import pytest

from streamlit import util
from streamlit.errors import StreamlitAPIException
from streamlit.proto.Common_pb2 import FileURLs as FileURLsProto
from streamlit.runtime.caching.hashing import update_hash
from streamlit.runtime.memory_uploaded_file_manager import MemoryUploadedFileManager
from streamlit.runtime.scriptrunner import get_script_run_ctx
from streamlit.runtime.stats import CACHE_MEMORY_FAMILY, CacheStat
from streamlit.runtime.uploaded_file_manager import (
    UploadedFile,
    UploadedFileManager,
    UploadedFileRec,
)
from tests.exception_capturing_thread import call_on_threads
from tests.testutil import script_run_ctx_and_cleared_cache

if TYPE_CHECKING:
    from collections.abc import Iterator

    from streamlit.runtime.scriptrunner import ScriptRunContext

FILE_1 = UploadedFileRec(file_id="url1", name="file1", type="type", data=b"file1")
FILE_2 = UploadedFileRec(file_id="url2", name="file2", type="type", data=b"file222")


class UploadedFileManagerTest(unittest.TestCase):
    def setUp(self):
        self.mgr = MemoryUploadedFileManager("/mock/upload")

    def test_added_file_id(self):
        """Presigned file URL should have a unique ID."""
        info1, info2 = self.mgr.get_upload_urls("session", ["name1", "name1"])
        assert info1.file_id != info2.file_id

    def test_retrieve_added_file(self):
        """An added file should maintain all its source properties
        except its ID."""
        self.mgr.add_file("session", FILE_1)
        self.mgr.add_file("session", FILE_2)

        file1_from_storage, *rest_files = self.mgr.get_files("session", ["url1"])
        assert len(rest_files) == 0
        assert file1_from_storage.file_id == FILE_1.file_id
        assert file1_from_storage.name == FILE_1.name
        assert file1_from_storage.type == FILE_1.type
        assert file1_from_storage.data == FILE_1.data

        file2_from_storage, *other_files = self.mgr.get_files("session", ["url2"])
        assert len(other_files) == 0
        assert file2_from_storage.file_id == FILE_2.file_id
        assert file2_from_storage.name == FILE_2.name
        assert file2_from_storage.type == FILE_2.type
        assert file2_from_storage.data == FILE_2.data

    def test_remove_file(self):
        # This should not error.
        self.mgr.remove_file("non-session", "non-file-id")

        self.mgr.add_file("session", FILE_1)
        self.mgr.remove_file("session", FILE_1.file_id)
        assert self.mgr.get_files("session", [FILE_1.file_id]) == []

        # Remove the file again. It doesn't exist, but this isn't an error.
        self.mgr.remove_file("session", FILE_1.file_id)
        assert self.mgr.get_files("session", [FILE_1.file_id]) == []

        self.mgr.add_file("session", FILE_1)
        self.mgr.add_file("session", FILE_2)
        self.mgr.remove_file("session", FILE_1.file_id)
        assert self.mgr.get_files("session", [FILE_1.file_id, FILE_2.file_id]) == [
            FILE_2
        ]

    def test_remove_session_files(self):
        # This should not error.
        self.mgr.remove_session_files("non-report")

        # Add two files with different session IDs, but the same widget ID.
        self.mgr.add_file("session1", FILE_1)
        self.mgr.add_file("session1", FILE_2)

        self.mgr.add_file("session2", FILE_1)

        self.mgr.remove_session_files("session1")
        assert self.mgr.get_files("session1", [FILE_1.file_id, FILE_2.file_id]) == []
        assert self.mgr.get_files("session2", [FILE_1.file_id]) == [FILE_1]

    def test_cache_stats_provider(self):
        """Test StatsProvider implementation."""

        # Test empty manager
        assert self.mgr.get_stats() == {}

        # Test manager with files
        self.mgr.add_file("session1", FILE_1)
        self.mgr.add_file("session1", FILE_2)

        expected_stat = CacheStat(
            category_name="UploadedFileManager",
            cache_name="",
            byte_length=len(FILE_1.data) + len(FILE_2.data),
        )
        expected = {expected_stat.family_name: [expected_stat]}
        assert expected == self.mgr.get_stats()

    def test_cache_stats_updates_on_file_replacement_and_removal(self):
        replacement = UploadedFileRec(
            file_id=FILE_1.file_id,
            name="replacement",
            type="type",
            data=b"replacement",
        )

        self.mgr.add_file("session1", FILE_1)
        self.mgr.add_file("session1", replacement)
        self.mgr.add_file("session2", FILE_2)

        stats = self.mgr.get_stats()
        assert stats[CACHE_MEMORY_FAMILY][0].byte_length == len(replacement.data) + len(
            FILE_2.data
        )

        self.mgr.remove_file("session2", FILE_2.file_id)
        stats = self.mgr.get_stats()
        assert stats[CACHE_MEMORY_FAMILY][0].byte_length == len(replacement.data)

        self.mgr.remove_session_files("session1")
        assert self.mgr.get_stats() == {}

    def test_cache_stats_includes_zero_byte_uploads(self):
        """Zero-byte uploads still produce a stat (not dropped from metrics)."""
        empty_file = UploadedFileRec(
            file_id="empty",
            name="empty",
            type="type",
            data=b"",
        )
        self.mgr.add_file("session1", empty_file)

        stats = self.mgr.get_stats()
        assert stats[CACHE_MEMORY_FAMILY][0].byte_length == 0

        # Removing the only file clears the stats again.
        self.mgr.remove_file("session1", empty_file.file_id)
        assert self.mgr.get_stats() == {}


class UploadedFileManagerThreadingTest(unittest.TestCase):
    # The number of threads to run our tests on
    NUM_THREADS = 50

    def setUp(self) -> None:
        self.mgr = MemoryUploadedFileManager("/mock/upload")

    def test_add_file(self):
        """`add_file` is thread-safe."""
        # Call `add_file` from a bunch of threads
        added_files = []

        def add_file(index: int) -> None:
            file = UploadedFileRec(
                file_id=f"id_{index}",
                name=f"file_{index}",
                type="type",
                data=bytes(f"{index}", "utf-8"),
            )

            self.mgr.add_file("session", file)
            files_from_storage = self.mgr.get_files("session", [file.file_id])
            added_files.extend(files_from_storage)

        call_on_threads(add_file, num_threads=self.NUM_THREADS)

        # Ensure all our files are present
        for ii in range(self.NUM_THREADS):
            files = self.mgr.get_files("session", [f"id_{ii}"])
            assert len(files) == 1
            assert bytes(f"{ii}", "utf-8") == files[0].data

        # Ensure all files have unique IDs
        file_ids = set()
        file_ids.update(
            file_rec.file_id for file_rec in self.mgr.file_storage["session"].values()
        )
        assert len(file_ids) == self.NUM_THREADS

    def test_remove_file(self):
        """`remove_file` is thread-safe."""
        # Add a bunch of files to a single widget
        file_ids = []
        for ii in range(self.NUM_THREADS):
            file = UploadedFileRec(
                file_id=f"id_{ii}",
                name=f"file_{ii}",
                type="type",
                data=b"123",
            )
            self.mgr.add_file("session", file)
            file_ids.append(file.file_id)

        # Have each thread remove a single file
        def remove_file(index: int) -> None:
            file_id = file_ids[index]

            # Ensure our file exists
            get_files_result = self.mgr.get_files("session", [file_id])
            assert len(get_files_result) == 1

            # Remove our file and ensure our file no longer exists
            self.mgr.remove_file("session", file_id)
            get_files_result = self.mgr.get_files("session", [file_id])
            assert len(get_files_result) == 0

        call_on_threads(remove_file, self.NUM_THREADS)

        assert len(self.mgr.file_storage["session"]) == 0

    def test_remove_session_files(self):
        """`remove_session_files` is thread-safe."""
        # Add a bunch of files, each to a different session
        file_ids = []
        for ii in range(self.NUM_THREADS):
            file = UploadedFileRec(
                file_id=f"id_{ii}",
                name=f"file_{ii}",
                type="type",
                data=b"123",
            )
            self.mgr.add_file(f"session_{ii}", file)
            file_ids.append(file.file_id)

        # Have each thread remove its session's file
        def remove_session_files(index: int) -> None:
            session_id = f"session_{index}"
            # Our file should exist
            session_files = self.mgr.get_files(session_id, [f"id_{index}"])
            assert len(session_files) == 1
            assert file_ids[index] == session_files[0].file_id

            # Remove session files
            self.mgr.remove_session_files(session_id)

            # Our file should no longer exist
            session_files = self.mgr.get_files(session_id, [f"id_{index}"])
            assert len(session_files) == 0

        call_on_threads(remove_session_files, num_threads=self.NUM_THREADS)

    def test_byte_accounting_is_thread_safe(self):
        """The tracked total byte count stays consistent under concurrent
        add/remove operations.
        """
        # Each thread adds a file and then removes a different thread's file, so
        # adds and removes interleave on the shared byte counter.
        for ii in range(self.NUM_THREADS):
            self.mgr.add_file(
                "session",
                UploadedFileRec(
                    file_id=f"seed_{ii}", name=f"seed_{ii}", type="type", data=b"123"
                ),
            )

        def churn(index: int) -> None:
            self.mgr.add_file(
                "session",
                UploadedFileRec(
                    file_id=f"id_{index}",
                    name=f"file_{index}",
                    type="type",
                    data=b"12345",
                ),
            )
            self.mgr.remove_file("session", f"seed_{index}")

        call_on_threads(churn, num_threads=self.NUM_THREADS)

        expected_bytes = sum(
            len(file.data) for file in self.mgr.file_storage["session"].values()
        )
        assert self.mgr._total_bytes == expected_bytes
        assert (
            self.mgr.get_stats()[CACHE_MEMORY_FAMILY][0].byte_length == expected_bytes
        )


def _make_uploaded_file(file_id: str, data: bytes = b"abc") -> UploadedFile:
    rec = UploadedFileRec(
        file_id=file_id, name="file.txt", type="text/plain", data=data
    )
    urls = FileURLsProto(file_id=file_id, upload_url="u", delete_url="d")
    return UploadedFile(rec, urls)


def test_uploaded_file_equality_is_based_on_file_id() -> None:
    """UploadedFile instances compare equal when they share a file_id."""
    first = _make_uploaded_file("id-1", b"aaa")
    second = _make_uploaded_file("id-1", b"bbb")
    other = _make_uploaded_file("id-2", b"aaa")

    assert first == second
    assert first != other
    assert first.__eq__(object()) is NotImplemented


def test_uploaded_file_repr_includes_class_name() -> None:
    """repr() includes the class name."""
    uploaded = _make_uploaded_file("id-1")
    assert "UploadedFile" in repr(uploaded)


@pytest.fixture
def script_run_ctx(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[ScriptRunContext]:
    """Attach a mock script run context whose file copies go below tmp_path."""
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    with script_run_ctx_and_cleared_cache():
        ctx = get_script_run_ctx()
        assert ctx is not None
        yield ctx


def _add_uploaded_file(ctx: ScriptRunContext) -> UploadedFile:
    """Add a record to the context's manager and return an UploadedFile for it."""
    file_mgr = cast("MemoryUploadedFileManager", ctx.uploaded_file_mgr)
    file_mgr.add_file(
        ctx.session_id,
        UploadedFileRec(file_id="id-1", name="file.txt", type="type", data=b"abc"),
    )
    return _make_uploaded_file("id-1", b"abc")


def test_path_is_stable_across_uploaded_file_instances(
    script_run_ctx: ScriptRunContext,
) -> None:
    """Each rerun creates a new UploadedFile, and all of them share one copy."""
    first = _add_uploaded_file(script_run_ctx)
    rerun_instance = _make_uploaded_file(first.file_id, first.getvalue())

    path = first.path

    assert rerun_instance.path == path
    assert Path(path).name == "file.txt"
    assert Path(path).read_bytes() == b"abc"


def test_copy_is_independent_of_the_uploaded_file(
    script_run_ctx: ScriptRunContext,
) -> None:
    """Once written, the copy and the UploadedFile don't affect each other."""
    uploaded = _add_uploaded_file(script_run_ctx)
    path = uploaded.path

    uploaded.write(b"X")
    assert Path(path).read_bytes() == b"abc"

    Path(path).write_bytes(b"changed on disk")
    assert uploaded.path == path
    assert uploaded.getvalue() == b"Xbc"


def test_repr_pickle_and_hash_do_not_write_a_copy(
    script_run_ctx: ScriptRunContext, tmp_path: Path
) -> None:
    """Common object protocols don't read ``path``, and unpickling keeps the copy."""
    uploaded = _add_uploaded_file(script_run_ctx)

    repr(uploaded)
    # The hashing that st.cache_data applies to UploadedFile arguments.
    update_hash(uploaded, util.create_fast_hasher(), cache_type=MagicMock())
    unpickled = pickle.loads(pickle.dumps(uploaded))
    assert list(tmp_path.iterdir()) == []

    assert unpickled.path == uploaded.path


def test_path_raises_without_script_run_context() -> None:
    """Reading ``path`` without a script run context raises a tagged error."""
    uploaded = _make_uploaded_file("id-1")

    with (
        patch(
            "streamlit.runtime.uploaded_file_manager.get_script_run_ctx",
            return_value=None,
        ),
        pytest.raises(StreamlitAPIException) as exc_info,
    ):
        _ = uploaded.path

    assert exc_info.value.error_id == "uploaded-file-path-no-script-context"
    assert "pass the returned string to other threads" in str(exc_info.value)


def test_path_raises_for_unsupported_file_manager(
    script_run_ctx: ScriptRunContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A custom uploaded file manager can't provide paths."""
    monkeypatch.setattr(
        script_run_ctx, "uploaded_file_mgr", MagicMock(spec=UploadedFileManager)
    )
    uploaded = _make_uploaded_file("id-1")

    with pytest.raises(StreamlitAPIException) as exc_info:
        _ = uploaded.path

    assert exc_info.value.error_id == "uploaded-file-path-unsupported"
    assert "getvalue()" in str(exc_info.value)


def test_path_raises_after_session_ended(
    script_run_ctx: ScriptRunContext, tmp_path: Path
) -> None:
    """No copy is written once the session's files have been removed."""
    uploaded = _add_uploaded_file(script_run_ctx)
    script_run_ctx.uploaded_file_mgr.remove_session_files(script_run_ctx.session_id)

    with pytest.raises(StreamlitAPIException) as exc_info:
        _ = uploaded.path

    assert exc_info.value.error_id == "uploaded-file-path-session-ended"
    assert list(tmp_path.iterdir()) == []


def test_uploaded_file_hash_matches_equality_by_file_id() -> None:
    """``UploadedFile.__hash__`` hashes by ``file_id`` consistently with equality."""
    first = _make_uploaded_file("id-1", b"abc")
    duplicate = _make_uploaded_file("id-1", b"different-bytes")
    other = _make_uploaded_file("id-2", b"abc")

    assert hash(first) == hash(duplicate)
    assert len({first, duplicate, other}) == 2
