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

# ruff: noqa: E501

"""Unit tests for MediaFileManager"""

from __future__ import annotations

import io
import random
import unittest
from unittest import TestCase, mock
from unittest.mock import MagicMock, call, mock_open

import pytest
from parameterized import parameterized

from streamlit.runtime.media_file_manager import (
    MediaFileManager,
    MediaFileMetadata,
    _get_session_id,
)
from streamlit.runtime.media_file_storage import MediaFileKind, MediaFileStorageError
from streamlit.runtime.memory_media_file_storage import (
    MemoryFile,
    MemoryMediaFileStorage,
    _calculate_file_id,
)
from tests.exception_capturing_thread import call_on_threads


def random_coordinates():
    return f"{random.randint(1, 4)}.{(random.randint(1, 12), random.randint(1, 12))}.{random.randint(1, 99)}"


# Smallest possible "real" media files for a handful of different formats.
# Sourced from https://github.com/mathiasbynens/small
AUDIO_FIXTURES = {
    "wav": {
        "content": b"RIFF$\x00\x00\x00WAVEfmt \x10\x00\x00\x00\x01\x00\x01\x00D\xac\x00\x00\x88X\x01\x00\x02\x00\x10\x00data\x00\x00\x00\x00",
        "mimetype": "audio/wav",
    },
    "mp3": {
        "content": b"\xff\xe3\x18\xc4\x00\x00\x00\x03H\x00\x00\x00\x00LAME3.98.2\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00",
        "mimetype": "audio/mp3",
    },
}


VIDEO_FIXTURES = {
    "mp4": {
        "content": b"\x00\x00\x00\x1cftypisom\x00\x00\x02\x00isomiso2mp41\x00\x00\x00\x08free\x00\x00\x02\xefmdat!\x10\x05",
        "mimetype": "video/mp4",
    },
    "webm": {
        "content": b'\x1aE\xdf\xa3@ B\x86\x81\x01B\xf7\x81\x01B\xf2\x81\x04B\xf3\x81\x08B\x82@\x04webmB\x87\x81\x02B\x85\x81\x02\x18S\x80g@\x8d\x15I\xa9f@(*\xd7\xb1@\x03\x0fB@M\x80@\x06whammyWA@\x06whammyD\x89@\x08@\x8f@\x00\x00\x00\x00\x00\x16T\xaek@1\xae@.\xd7\x81\x01c\xc5\x81\x01\x9c\x81\x00"\xb5\x9c@\x03und\x86@\x05V_VP8%\x86\x88@\x03VP8\x83\x81\x01\xe0@\x06\xb0\x81\x08\xba\x81\x08\x1fC\xb6u@"\xe7\x81\x00\xa3@\x1c\x81\x00\x00\x800\x01\x00\x9d\x01*\x08\x00\x08\x00\x01@&%\xa4\x00\x03p\x00\xfe\xfc\xf4\x00\x00',
        "mimetype": "video/webm",
    },
}


IMAGE_FIXTURES = {
    "png": {
        "content": b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82",
        "mimetype": "image/png",
    },
    "jpg": {
        "content": b"\xff\xd8\xff\xdb\x00C\x00\x03\x02\x02\x02\x02\x02\x03\x02\x02\x02\x03\x03\x03\x03\x04\x06\x04\x04\x04\x04\x04\x08\x06\x06\x05\x06\t\x08\n\n\t\x08\t\t\n\x0c\x0f\x0c\n\x0b\x0e\x0b\t\t\r\x11\r\x0e\x0f\x10\x10\x11\x10\n\x0c\x12\x13\x12\x10\x13\x0f\x10\x10\x10\xff\xc9\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xcc\x00\x06\x00\x10\x10\x05\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xd2\xcf \xff\xd9",
        "mimetype": "image/jpg",
    },
}

TEXT_FIXTURES = {
    "txt": {"content": b"Hello world", "mimetype": "text/plain"},
    "csv": {
        "content": b"""
                    Foo, Bar
                    123, 456
                    789, 111""",
        "mimetype": "text/csv",
    },
}

ALL_FIXTURES = {}
ALL_FIXTURES.update(AUDIO_FIXTURES)
ALL_FIXTURES.update(VIDEO_FIXTURES)
ALL_FIXTURES.update(IMAGE_FIXTURES)
ALL_FIXTURES.update(TEXT_FIXTURES)


class MediaFileManagerTest(TestCase):
    def setUp(self):
        super().setUp()
        self.storage = MemoryMediaFileStorage("/mock/endpoint")
        self.media_file_manager = MediaFileManager(self.storage)
        random.seed(1337)

    def _add_file_and_get_object(
        self,
        content: bytes,
        mimetype: str,
        coordinates: str,
        filename: str | None = None,
    ) -> MemoryFile:
        """Add a new file to our test manager and return its MediaFile object."""
        file_id = _calculate_file_id(content, mimetype, filename)
        self.media_file_manager.add(content, mimetype, coordinates, filename)
        return self.storage.get_file(file_id)

    def test_calculate_file_id(self):
        """Test that file_id generation from data works as expected."""

        fake_bytes = "\x00\x00\xff\x00\x00\xff\x00\x00\xff\x00\x00\xff\x00".encode()
        test_hash = "401df29c0b6e3fa089b88cc65c9f6daf"
        assert test_hash == _calculate_file_id(fake_bytes, "media/any")

        # Make sure we get different file ids for files with same bytes but diff't mimetypes.
        assert _calculate_file_id(fake_bytes, "audio/wav") != _calculate_file_id(
            fake_bytes, "video/mp4"
        )

        # Make sure we get different file ids for files with same bytes and mimetypes but diff't filenames.
        assert _calculate_file_id(
            fake_bytes, "audio/wav", filename="name1.wav"
        ) != _calculate_file_id(fake_bytes, "audio/wav", filename="name2.wav")

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_reject_null_files(self):
        """MediaFileManager.add raises a TypeError if it's passed None."""
        with pytest.raises(TypeError):
            self.media_file_manager.add(None, "media/any", random_coordinates())

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_add_binary_files(self):
        """Test that we can add binary files to the manager."""
        storage_load_spy = MagicMock(side_effect=self.storage.load_and_get_id)
        self.storage.load_and_get_id = storage_load_spy

        sample_coords = set()
        while len(sample_coords) < len(ALL_FIXTURES):
            sample_coords.add(random_coordinates())

        for sample in ALL_FIXTURES.values():
            content = sample["content"]
            assert isinstance(content, bytes)
            mimetype = sample["mimetype"]
            media_file = self._add_file_and_get_object(
                content, mimetype, sample_coords.pop()
            )
            assert media_file is not None

            # Ensure MediaFileStorage.load_and_get_id was called as expected.
            storage_load_spy.assert_called_once_with(
                content, mimetype, MediaFileKind.MEDIA, None
            )
            storage_load_spy.reset_mock()

        # There should be as many files in MFM as we added.
        assert len(self.media_file_manager._file_metadata) == len(ALL_FIXTURES)

        # There should only be 1 session with registered files.
        assert len(self.media_file_manager._files_by_session_and_coord) == 1

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    @mock.patch(
        "streamlit.runtime.memory_media_file_storage.open",
        mock_open(read_data=b"mock_test_file"),
        create=True,
    )
    def test_add_file_by_name(self):
        """Test that we can add files by filename."""
        storage_load_spy = MagicMock(side_effect=self.storage.load_and_get_id)
        self.storage.load_and_get_id = storage_load_spy

        self.media_file_manager.add(
            "mock/file/path.png", "image/png", random_coordinates()
        )

        # We should have a single file in the MFM.
        assert len(self.media_file_manager._file_metadata) == 1

        # And it should be registered to our session
        assert (
            len(self.media_file_manager._files_by_session_and_coord["mock_session"])
            == 1
        )

        # Ensure MediaFileStorage.load_and_get_id was called as expected.
        storage_load_spy.assert_called_once_with(
            "mock/file/path.png", "image/png", MediaFileKind.MEDIA, None
        )

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_add_files_same_coord(self):
        """We can add multiple files that share the same coordinate."""
        coord = random_coordinates()

        for sample in ALL_FIXTURES.values():
            self.media_file_manager.add(sample["content"], sample["mimetype"], coord)

        # There should be 6 files in MFM.
        assert len(self.media_file_manager._file_metadata) == len(ALL_FIXTURES)

        # There should only be 1 session with registered files.
        assert len(self.media_file_manager._files_by_session_and_coord) == 1

        # There should only be 1 coord in that session.
        assert (
            len(self.media_file_manager._files_by_session_and_coord["mock_session_id"])
            == 1
        )

        self.media_file_manager.clear_session_refs()
        self.media_file_manager.remove_orphaned_files()

        # There should be only 0 file in MFM.
        assert len(self.media_file_manager._file_metadata) == 0

        # There should only be 0 session with registered files.
        assert len(self.media_file_manager._files_by_session_and_coord) == 0

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_held_refs_survive_cleanup_and_restore(self) -> None:
        """Held refs survive another session's orphan cleanup while a run's
        callbacks run. Restored, they stay, and a file added at the same
        coordinates since the hold keeps its ref.
        """
        first, second, third = list(ALL_FIXTURES.values())[:3]
        self.media_file_manager.add(first["content"], first["mimetype"], "kept")
        self.media_file_manager.add(second["content"], second["mimetype"], "replaced")
        deferred_id = self.media_file_manager.add_deferred(
            lambda: b"data", "text/plain", "download"
        )
        refs_before = dict(
            self.media_file_manager._files_by_session_and_coord["mock_session_id"]
        )

        self.media_file_manager.hold_session_refs(holder="run")
        self.media_file_manager.add(third["content"], third["mimetype"], "replaced")
        # Another session's run finishes while this run's callbacks run.
        self.media_file_manager.remove_orphaned_files()
        assert set(self.media_file_manager._file_metadata) == {
            refs_before["kept"],
            refs_before["replaced"],
            self.media_file_manager._files_by_session_and_coord["mock_session_id"][
                "replaced"
            ],
        }
        assert deferred_id in self.media_file_manager._deferred_callables

        self.media_file_manager.release_held_refs(holder="run", restore=True)
        self.media_file_manager.remove_orphaned_files()

        refs = self.media_file_manager._files_by_session_and_coord["mock_session_id"]
        assert refs["kept"] == refs_before["kept"]
        assert refs["download"] == deferred_id
        assert refs["replaced"] != refs_before["replaced"]
        # The replaced file lost its only ref, so cleanup deleted it.
        assert set(self.media_file_manager._file_metadata) == {
            refs["kept"],
            refs["replaced"],
        }
        assert deferred_id in self.media_file_manager._deferred_callables

    @parameterized.expand(["release", "shutdown"])
    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_held_refs_stop_protecting_files(self, end_of_hold: str) -> None:
        """Releasing held refs without restoring them, or ending the session,
        lets cleanup delete their files and deferred downloads.
        """
        sample = next(iter(ALL_FIXTURES.values()))
        self.media_file_manager.add(sample["content"], sample["mimetype"], "image")
        deferred_id = self.media_file_manager.add_deferred(
            lambda: b"data", "text/plain", "download"
        )

        self.media_file_manager.hold_session_refs(holder="run")
        if end_of_hold == "release":
            self.media_file_manager.release_held_refs(holder="run", restore=False)
        else:
            self.media_file_manager.clear_session_refs()
        self.media_file_manager.remove_orphaned_files()

        assert self.media_file_manager._file_metadata == {}
        assert deferred_id not in self.media_file_manager._deferred_callables
        assert self.media_file_manager._held_files_by_session == {}

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_release_held_refs_leaves_other_holders(self) -> None:
        """A replaced runner that releases its hold leaves the hold of the
        runner that replaced it, so that runner can still restore the refs.
        """
        sample = next(iter(ALL_FIXTURES.values()))
        self.media_file_manager.add(sample["content"], sample["mimetype"], "image")
        file_ids = set(self.media_file_manager._file_metadata)

        self.media_file_manager.hold_session_refs(holder="new runner")
        self.media_file_manager.release_held_refs(holder="old runner", restore=False)
        self.media_file_manager.remove_orphaned_files()
        assert set(self.media_file_manager._file_metadata) == file_ids

        self.media_file_manager.release_held_refs(holder="new runner", restore=True)
        refs = self.media_file_manager._files_by_session_and_coord["mock_session_id"]
        assert set(refs.values()) == file_ids

    @parameterized.expand([(["old", "new"],), (["new", "old"],)])
    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_restore_keeps_newer_file_regardless_of_order(
        self, restore_order: list[str]
    ) -> None:
        """When a replaced runner and its replacement both restore a file at the
        same coordinates, the file that the replacement held wins.
        """
        first, second, third = list(ALL_FIXTURES.values())[:3]
        self.media_file_manager.add(first["content"], first["mimetype"], "dialog")
        self.media_file_manager.add(third["content"], third["mimetype"], "page")
        session_refs = self.media_file_manager._files_by_session_and_coord
        page_id = session_refs["mock_session_id"]["page"]

        self.media_file_manager.hold_session_refs(holder="old")
        # The old runner's callback redraws the dialog before it is replaced.
        self.media_file_manager.add(second["content"], second["mimetype"], "dialog")
        newer_id = session_refs["mock_session_id"]["dialog"]
        self.media_file_manager.hold_session_refs(holder="new")

        for holder in restore_order:
            self.media_file_manager.release_held_refs(holder=holder, restore=True)
        self.media_file_manager.remove_orphaned_files()

        assert session_refs["mock_session_id"] == {"dialog": newer_id, "page": page_id}
        assert set(self.media_file_manager._file_metadata) == {newer_id, page_id}

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_add_file_already_exists_same_coord(self):
        """Adding a file that already exists results in just a single file in
        the manager.
        """
        sample = IMAGE_FIXTURES["png"]
        coord = random_coordinates()

        self.media_file_manager.add(sample["content"], sample["mimetype"], coord)
        file_id = _calculate_file_id(sample["content"], sample["mimetype"])
        assert file_id in self.media_file_manager._file_metadata

        self.media_file_manager.add(sample["content"], sample["mimetype"], coord)
        assert file_id in self.media_file_manager._file_metadata

        # There should only be 1 file in MFM.
        assert len(self.media_file_manager._file_metadata) == 1

        # There should only be 1 session with registered files.
        assert len(self.media_file_manager._files_by_session_and_coord) == 1

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_add_file_already_exists_different_coord(self):
        """Adding a file that already exists, but with different coordinates,
        results in just a single file in the manager.
        """
        sample = IMAGE_FIXTURES["png"]

        coord = random_coordinates()
        self.media_file_manager.add(sample["content"], sample["mimetype"], coord)
        file_id = _calculate_file_id(sample["content"], sample["mimetype"])
        assert file_id in self.media_file_manager._file_metadata

        coord = random_coordinates()
        self.media_file_manager.add(sample["content"], sample["mimetype"], coord)
        assert file_id in self.media_file_manager._file_metadata

        # There should only be 1 file in MFM.
        assert len(self.media_file_manager._file_metadata) == 1

        # There should only be 1 session with registered files.
        assert len(self.media_file_manager._files_by_session_and_coord) == 1

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_remove_orphaned_files_in_empty_manager(self):
        """Calling clear_session_refs/remove_orphaned_files in an empty manager
        is a no-op.
        """
        storage_delete_spy = MagicMock(side_effect=self.storage.delete_file)
        self.storage.delete_file = storage_delete_spy

        assert len(self.media_file_manager._file_metadata) == 0
        assert len(self.media_file_manager._files_by_session_and_coord) == 0

        self.media_file_manager.clear_session_refs()
        self.media_file_manager.remove_orphaned_files()

        assert len(self.media_file_manager._file_metadata) == 0
        assert len(self.media_file_manager._files_by_session_and_coord) == 0

        # MediaFileStorage.delete_file should not have been called, because
        # no files were actually deleted.
        storage_delete_spy.assert_not_called()

    @mock.patch("streamlit.runtime.media_file_manager._get_session_id")
    def test_remove_orphaned_files_multiple_sessions(self, mock_get_session_id):
        """clear_session_refs/remove_orphaned_files behaves correctly when multiple
        sessions are referencing some of the same files.
        """
        storage_delete_spy = MagicMock(side_effect=self.storage.delete_file)
        self.storage.delete_file = storage_delete_spy

        # Have two sessions add the same set of files
        for session_id in ("mock_session_1", "mock_session_2"):
            mock_get_session_id.return_value = session_id
            for sample in VIDEO_FIXTURES.values():
                coord = random_coordinates()
                self.media_file_manager.add(
                    sample["content"], sample["mimetype"], coord
                )

        assert len(self.media_file_manager._file_metadata) == len(VIDEO_FIXTURES)

        file_ids = list(self.media_file_manager._file_metadata.keys())

        # Remove session1's references
        mock_get_session_id.return_value = "mock_session_1"
        self.media_file_manager.clear_session_refs()
        self.media_file_manager.remove_orphaned_files()

        # The files are all still referenced by session_2
        assert len(self.media_file_manager._file_metadata) == len(VIDEO_FIXTURES)

        # MediaFileStorage.delete_file should not have been called yet...
        storage_delete_spy.assert_not_called()

        # Remove session2's references, but don't call "remove_orphaned_files" yet...
        mock_get_session_id.return_value = "mock_session_2"
        self.media_file_manager.clear_session_refs()

        # The files still exist, because they've only been de-referenced and not
        # removed.
        assert len(self.media_file_manager._file_metadata) == len(VIDEO_FIXTURES)

        # MediaFileStorage.delete_file should not have been called yet...
        storage_delete_spy.assert_not_called()

        # After a final call to remove_orphaned_files, the files should be gone.
        self.media_file_manager.remove_orphaned_files()
        assert len(self.media_file_manager._file_metadata) == 0

        # MediaFileStorage.delete_file should have been called once for each
        # file.
        storage_delete_spy.assert_has_calls(
            [call(file_id) for file_id in file_ids], any_order=True
        )


class MediaFileManagerThreadingTest(unittest.TestCase):
    # The number of threads to run our tests on
    NUM_THREADS = 50

    def setUp(self):
        super().setUp()
        self.storage = MemoryMediaFileStorage("/mock/endpoint")
        self.media_file_manager = MediaFileManager(self.storage)
        random.seed(1337)

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_add_file_multiple_threads(self):
        """We can safely call `add` from multiple threads simultaneously."""

        def add_file(ii: int) -> None:
            coord = random_coordinates()
            data = bytes(f"{ii}", "utf-8")
            self.media_file_manager.add(data, "image/png", coord)

        call_on_threads(add_file, num_threads=self.NUM_THREADS)
        assert len(self.media_file_manager._file_metadata) == self.NUM_THREADS

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session_id"),
    )
    def test_clear_files_multiple_threads(self):
        """We can safely clear session refs and remove orphaned files
        from multiple threads simultaneously.
        """
        # Add a bunch of files
        for sample in ALL_FIXTURES.values():
            self.media_file_manager.add(
                sample["content"], sample["mimetype"], random_coordinates()
            )
        assert len(ALL_FIXTURES) == len(self.media_file_manager._file_metadata)

        # Remove those files from multiple threads
        def remove_files(_: int) -> None:
            self.media_file_manager.clear_session_refs("mock_session_id")
            self.media_file_manager.remove_orphaned_files()

        call_on_threads(remove_files, num_threads=self.NUM_THREADS)

        # Our files should be gone!
        assert len(self.media_file_manager._file_metadata) == 0


class MediaFileManagerDeferredTest(TestCase):
    """Tests for deferred callable functionality in MediaFileManager."""

    def setUp(self):
        super().setUp()
        self.storage = MemoryMediaFileStorage("/mock/endpoint")
        self.media_file_manager = MediaFileManager(self.storage)

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_add_deferred_generates_file_id(self):
        """Test that add_deferred generates a unique file_id."""

        def callable1():
            return b"content1"

        def callable2():
            return b"content2"

        file_id1 = self.media_file_manager.add_deferred(
            callable1, "text/plain", random_coordinates()
        )
        file_id2 = self.media_file_manager.add_deferred(
            callable2, "text/plain", random_coordinates()
        )

        # File IDs should be different
        assert file_id1 != file_id2
        # File IDs should be non-empty
        assert file_id1 != ""
        assert file_id2 != ""

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_add_deferred_stores_callable(self):
        """Test that add_deferred stores the callable with metadata."""

        def generate_data():
            return b"test data"

        file_id = self.media_file_manager.add_deferred(
            generate_data, "application/pdf", random_coordinates(), file_name="test.pdf"
        )

        # Callable should be stored
        assert file_id in self.media_file_manager._deferred_callables
        deferred = self.media_file_manager._deferred_callables[file_id]
        assert deferred["callable"] == generate_data
        assert deferred["mimetype"] == "application/pdf"
        assert deferred["filename"] == "test.pdf"

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_add_deferred_tracks_session_coordinate(self):
        """Test that add_deferred tracks session and coordinate mapping."""
        coord = random_coordinates()

        def generate_data():
            return b"data"

        file_id = self.media_file_manager.add_deferred(
            generate_data, "text/plain", coord
        )

        # Should be tracked by session and coordinate
        assert (
            self.media_file_manager._files_by_session_and_coord["mock_session"][coord]
            == file_id
        )

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_calls_callable(self):
        """Test that execute_deferred invokes the callable."""
        call_count = 0

        def generate_data():
            nonlocal call_count
            call_count += 1
            return b"data"

        file_id = self.media_file_manager.add_deferred(
            generate_data, "text/plain", random_coordinates()
        )

        assert call_count == 0
        self.media_file_manager.execute_deferred(file_id)
        assert call_count == 1

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_returns_url(self):
        """Test that execute_deferred returns a valid URL."""

        def generate_data():
            return b"test data"

        file_id = self.media_file_manager.add_deferred(
            generate_data, "text/plain", random_coordinates()
        )

        url = self.media_file_manager.execute_deferred(file_id)
        assert url.startswith("/mock/endpoint/")

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_handles_str_return(self):
        """Test that execute_deferred handles string return values."""

        def generate_string():
            return "string data"

        file_id = self.media_file_manager.add_deferred(
            generate_string, "text/plain", random_coordinates()
        )

        url = self.media_file_manager.execute_deferred(file_id)
        assert url.startswith("/mock/endpoint/")

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_handles_bytes_return(self):
        """Test that execute_deferred handles bytes return values."""

        def generate_bytes():
            return b"bytes data"

        file_id = self.media_file_manager.add_deferred(
            generate_bytes, "application/octet-stream", random_coordinates()
        )

        url = self.media_file_manager.execute_deferred(file_id)
        assert url.startswith("/mock/endpoint/")

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_handles_bytesio_return(self):
        """Test that execute_deferred handles BytesIO return values."""

        def generate_bytesio():
            return io.BytesIO(b"bytesio data")

        file_id = self.media_file_manager.add_deferred(
            generate_bytesio, "application/octet-stream", random_coordinates()
        )

        url = self.media_file_manager.execute_deferred(file_id)
        assert url.startswith("/mock/endpoint/")

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_handles_buffered_reader_return(self):
        """Test that execute_deferred handles BufferedReader return values."""

        def generate_buffered_reader():
            return io.BufferedReader(io.BytesIO(b"buffered data"))

        file_id = self.media_file_manager.add_deferred(
            generate_buffered_reader, "application/octet-stream", random_coordinates()
        )

        url = self.media_file_manager.execute_deferred(file_id)
        assert url.startswith("/mock/endpoint/")

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_keeps_callable(self):
        """Test that execute_deferred keeps callable for multiple downloads."""

        def generate_data():
            return b"data"

        file_id = self.media_file_manager.add_deferred(
            generate_data, "text/plain", random_coordinates()
        )

        # Callable should exist before execution
        assert file_id in self.media_file_manager._deferred_callables

        self.media_file_manager.execute_deferred(file_id)

        # Callable should still exist after execution for multiple downloads
        assert file_id in self.media_file_manager._deferred_callables

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_file_not_found(self):
        """Test that execute_deferred raises error for non-existent file_id."""
        with pytest.raises(MediaFileStorageError, match=r"Deferred file .* not found"):
            self.media_file_manager.execute_deferred("nonexistent_id")

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_callable_raises_exception(self):
        """Test that execute_deferred propagates callable execution errors."""

        def failing_callable():
            raise ValueError("Test error")

        file_id = self.media_file_manager.add_deferred(
            failing_callable, "text/plain", random_coordinates()
        )

        with pytest.raises(MediaFileStorageError, match="Callable execution failed"):
            self.media_file_manager.execute_deferred(file_id)

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_callable_returns_invalid_type(self):
        """Test that execute_deferred handles invalid return types."""

        def invalid_callable():
            return 123  # Invalid type

        file_id = self.media_file_manager.add_deferred(
            invalid_callable, "text/plain", random_coordinates()
        )

        with pytest.raises(
            MediaFileStorageError, match="Callable returned unsupported type"
        ):
            self.media_file_manager.execute_deferred(file_id)

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_multiple_times_same_callable(self):
        """Test that the same deferred callable can be executed multiple times."""
        call_count = 0

        def generate_data():
            nonlocal call_count
            call_count += 1
            return f"data_{call_count}".encode()

        file_id = self.media_file_manager.add_deferred(
            generate_data, "text/plain", random_coordinates()
        )

        # First execution should work
        url1 = self.media_file_manager.execute_deferred(file_id)
        assert url1.startswith("/mock/endpoint/")
        assert call_count == 1

        # Second execution should also work (callable is kept)
        url2 = self.media_file_manager.execute_deferred(file_id)
        assert url2.startswith("/mock/endpoint/")
        assert call_count == 2

        # URLs can be different if the callable returns different data
        # but both should be valid

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_clear_session_refs_and_remove_orphaned_cleans_deferred(self):
        """Test that deferred callables are cleaned up after clear_session_refs + remove_orphaned_files."""

        def generate_data():
            return b"data"

        # Add a deferred callable
        file_id = self.media_file_manager.add_deferred(
            generate_data, "text/plain", random_coordinates()
        )

        # Callable should exist
        assert file_id in self.media_file_manager._deferred_callables
        assert len(self.media_file_manager._deferred_callables) == 1

        # Clear session refs (doesn't immediately delete callables)
        self.media_file_manager.clear_session_refs("mock_session")

        # Callable should still exist (not immediately deleted to avoid race conditions)
        assert file_id in self.media_file_manager._deferred_callables
        assert len(self.media_file_manager._deferred_callables) == 1

        # Remove orphaned files (this cleans up orphaned deferred callables)
        self.media_file_manager.remove_orphaned_files()

        # Now the deferred callable should be removed
        assert file_id not in self.media_file_manager._deferred_callables
        assert len(self.media_file_manager._deferred_callables) == 0

    @mock.patch("streamlit.runtime.media_file_manager._get_session_id")
    def test_remove_orphaned_only_cleans_unreferenced_deferred(
        self, mock_get_session_id
    ):
        """Test that only truly orphaned deferred callables are removed."""

        def generate_data():
            return b"data"

        # Add deferred callable for session 1
        mock_get_session_id.return_value = "session_1"
        file_id_1 = self.media_file_manager.add_deferred(
            generate_data, "text/plain", random_coordinates()
        )

        # Add deferred callable for session 2
        mock_get_session_id.return_value = "session_2"
        file_id_2 = self.media_file_manager.add_deferred(
            generate_data, "text/plain", random_coordinates()
        )

        # Both callables should exist
        assert file_id_1 in self.media_file_manager._deferred_callables
        assert file_id_2 in self.media_file_manager._deferred_callables
        assert len(self.media_file_manager._deferred_callables) == 2

        # Clear session 1 refs (doesn't immediately delete)
        self.media_file_manager.clear_session_refs("session_1")

        # Both callables still exist
        assert file_id_1 in self.media_file_manager._deferred_callables
        assert file_id_2 in self.media_file_manager._deferred_callables

        # Remove orphaned files - only session 1's callable should be cleaned
        self.media_file_manager.remove_orphaned_files()

        assert file_id_1 not in self.media_file_manager._deferred_callables
        assert file_id_2 in self.media_file_manager._deferred_callables
        assert len(self.media_file_manager._deferred_callables) == 1

        # Clear session 2 refs and remove orphans
        self.media_file_manager.clear_session_refs("session_2")
        self.media_file_manager.remove_orphaned_files()

        # Now both should be removed
        assert file_id_2 not in self.media_file_manager._deferred_callables
        assert len(self.media_file_manager._deferred_callables) == 0

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_handles_text_io_wrapper_return(self):
        """Test that execute_deferred handles TextIOWrapper (text stream) return values."""

        def generate_text_wrapper():
            # Create a TextIOWrapper over BytesIO containing UTF-8 text
            byte_stream = io.BytesIO(b"wrapped text")
            return io.TextIOWrapper(byte_stream, encoding="utf-8")

        file_id = self.media_file_manager.add_deferred(
            generate_text_wrapper, "text/plain", random_coordinates()
        )

        url = self.media_file_manager.execute_deferred(file_id)
        assert url.startswith("/mock/endpoint/")

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_infers_text_plain_for_string_when_mimetype_none(self):
        """If mimetype is None, infer text/plain for str returns."""

        def generate_text():
            return "hello world"

        file_id = self.media_file_manager.add_deferred(
            generate_text, None, random_coordinates()
        )

        url = self.media_file_manager.execute_deferred(file_id)
        assert url.startswith("/mock/endpoint/")
        assert url.endswith(".txt")

        # Verify stored mimetype is text/plain
        filename = url.split("/")[-1]
        stored = self.storage.get_file(filename)
        assert stored.mimetype == "text/plain"

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_respects_provided_mimetype_over_inferred(self):
        """Test that provided mimetype is used even when data type suggests different."""

        def generate_text():
            return "hello world"

        # Even though data is string (would infer text/plain), use provided mimetype
        file_id = self.media_file_manager.add_deferred(
            generate_text, "text/csv", random_coordinates()
        )

        url = self.media_file_manager.execute_deferred(file_id)
        assert url.startswith("/mock/endpoint/")

        # Verify stored mimetype is text/csv (the provided one)
        filename = url.split("/")[-1]
        stored = self.storage.get_file(filename)
        assert stored.mimetype == "text/csv"

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_execute_deferred_infers_octet_stream_for_bytes_when_mimetype_none(self):
        """If mimetype is None, infer application/octet-stream for bytes returns."""

        def generate_bytes():
            return b"binary data"

        file_id = self.media_file_manager.add_deferred(
            generate_bytes, None, random_coordinates()
        )

        url = self.media_file_manager.execute_deferred(file_id)
        assert url.startswith("/mock/endpoint/")

        # Verify stored mimetype is application/octet-stream
        filename = url.split("/")[-1]
        stored = self.storage.get_file(filename)
        assert stored.mimetype == "application/octet-stream"

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_remove_deferred_drops_callable_and_coordinate(self) -> None:
        """remove_deferred revokes the callable and its session coordinate."""
        invoked = 0

        def generate_data() -> bytes:
            nonlocal invoked
            invoked += 1
            return b"secret"

        coord = random_coordinates()
        file_id = self.media_file_manager.add_deferred(
            generate_data, "text/plain", coord
        )
        other_id = self.media_file_manager.add_deferred(
            generate_data, "text/plain", random_coordinates()
        )

        self.media_file_manager.remove_deferred(coord)

        assert file_id not in self.media_file_manager._deferred_callables
        assert (
            coord
            not in self.media_file_manager._files_by_session_and_coord["mock_session"]
        )
        assert other_id in self.media_file_manager._deferred_callables
        with pytest.raises(MediaFileStorageError, match="not found"):
            self.media_file_manager.execute_deferred(file_id)
        assert invoked == 0

        # An unrelated enabled button can still be downloaded more than once.
        self.media_file_manager.execute_deferred(other_id)
        self.media_file_manager.execute_deferred(other_id)
        assert invoked == 2

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_remove_deferred_after_clear_session_refs(self) -> None:
        """remove_deferred deletes every prior id at these coordinates after clear_session_refs."""
        coord = random_coordinates()
        file_id = self.media_file_manager.add_deferred(
            lambda: b"secret", "text/plain", coord
        )
        # A second registration at the same coordinates leaves the first id
        # orphaned in the callable table but still executable.
        replacement_id = self.media_file_manager.add_deferred(
            lambda: b"secret", "text/plain", coord
        )

        self.media_file_manager.clear_session_refs("mock_session")
        assert file_id in self.media_file_manager._deferred_callables
        assert replacement_id in self.media_file_manager._deferred_callables

        self.media_file_manager.remove_deferred(coord)

        assert file_id not in self.media_file_manager._deferred_callables
        assert replacement_id not in self.media_file_manager._deferred_callables

    @mock.patch("streamlit.runtime.media_file_manager._get_session_id")
    def test_remove_deferred_is_session_scoped(
        self, mock_get_session_id: MagicMock
    ) -> None:
        """Disabling one session's button does not revoke another session's callable."""
        coord = random_coordinates()

        mock_get_session_id.return_value = "session_1"
        file_id_1 = self.media_file_manager.add_deferred(
            lambda: b"one", "text/plain", coord
        )
        mock_get_session_id.return_value = "session_2"
        file_id_2 = self.media_file_manager.add_deferred(
            lambda: b"two", "text/plain", coord
        )

        mock_get_session_id.return_value = "session_1"
        self.media_file_manager.remove_deferred(coord)

        assert file_id_1 not in self.media_file_manager._deferred_callables
        assert file_id_2 in self.media_file_manager._deferred_callables
        assert (
            self.media_file_manager._files_by_session_and_coord["session_2"][coord]
            == file_id_2
        )
        url = self.media_file_manager.execute_deferred(file_id_2)
        assert url.startswith("/mock/endpoint/")

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_remove_deferred_leaves_static_file_at_same_coordinates(self) -> None:
        """A static media file registered at the coordinates is not unmapped."""
        coord = random_coordinates()
        self.media_file_manager.add(
            b"static", "text/plain", coord, is_for_static_download=True
        )
        mapped_id = self.media_file_manager._files_by_session_and_coord["mock_session"][
            coord
        ]

        self.media_file_manager.remove_deferred(coord)

        assert (
            self.media_file_manager._files_by_session_and_coord["mock_session"][coord]
            == mapped_id
        )

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_remove_deferred_by_element_id_after_coordinate_change(self) -> None:
        """A keyed button disabled at a new path revokes the callable from the old path.

        Fragment reruns keep session media references, so the old coordinate
        stays mapped unless revocation finds the stable element id.
        """
        invoked = False

        def generate_data() -> bytes:
            nonlocal invoked
            invoked = True
            return b"secret"

        old_coord = random_coordinates()
        new_coord = random_coordinates()
        file_id = self.media_file_manager.add_deferred(
            generate_data, "text/plain", old_coord, element_id="download-1"
        )
        other_id = self.media_file_manager.add_deferred(
            lambda: b"other",
            "text/plain",
            random_coordinates(),
            element_id="download-2",
        )

        self.media_file_manager.remove_deferred(new_coord, element_id="download-1")

        assert file_id not in self.media_file_manager._deferred_callables
        assert (
            old_coord
            not in self.media_file_manager._files_by_session_and_coord["mock_session"]
        )
        assert other_id in self.media_file_manager._deferred_callables
        with pytest.raises(MediaFileStorageError, match="not found"):
            self.media_file_manager.execute_deferred(file_id)
        assert not invoked

    @mock.patch(
        "streamlit.runtime.media_file_manager._get_session_id",
        MagicMock(return_value="mock_session"),
    )
    def test_remove_deferred_missing_coordinate_is_noop(self) -> None:
        """Removing a coordinate that was never registered does not raise."""
        self.media_file_manager.remove_deferred(random_coordinates())
        assert self.media_file_manager._deferred_callables == {}


def test_media_file_metadata_defaults_to_media_kind() -> None:
    """``MediaFileMetadata`` defaults to ``MediaFileKind.MEDIA`` and is not
    initially marked for deletion."""
    metadata = MediaFileMetadata()
    assert metadata.kind == MediaFileKind.MEDIA
    assert metadata.is_marked_for_delete is False


def test_media_file_metadata_mark_for_delete_flips_flag() -> None:
    """``mark_for_delete`` flips ``is_marked_for_delete`` to ``True``."""
    metadata = MediaFileMetadata(MediaFileKind.DOWNLOADABLE)
    assert metadata.kind == MediaFileKind.DOWNLOADABLE

    metadata.mark_for_delete()
    assert metadata.is_marked_for_delete is True


@pytest.mark.parametrize(
    ("ctx", "expected"),
    [(None, "dontcare"), (MagicMock(session_id="real_session"), "real_session")],
    ids=["no_context", "with_context"],
)
def test_get_session_id(ctx: object, expected: str) -> None:
    """``_get_session_id`` returns the session ID, or ``"dontcare"`` when no ctx."""
    with mock.patch(
        "streamlit.runtime.scriptrunner_utils.script_run_context.get_script_run_ctx",
        return_value=ctx,
    ):
        assert _get_session_id() == expected


@mock.patch(
    "streamlit.runtime.media_file_manager._get_session_id",
    MagicMock(return_value="mock_session_id"),
)
def test_downloadable_file_marked_then_deleted_on_second_sweep() -> None:
    """Orphaned ``DOWNLOADABLE`` files survive the first sweep (marked) and
    are deleted on the second sweep, mirroring ``st.download_button`` behavior."""
    storage = MemoryMediaFileStorage("/mock/endpoint")
    manager = MediaFileManager(storage)
    storage_delete_spy = MagicMock(side_effect=storage.delete_file)
    storage.delete_file = storage_delete_spy

    content, mimetype, filename = b"download me", "text/plain", "report.txt"
    manager.add(content, mimetype, "1.2.3", filename, is_for_static_download=True)
    file_id = _calculate_file_id(content, mimetype, filename)
    metadata = manager._file_metadata[file_id]
    assert metadata.kind == MediaFileKind.DOWNLOADABLE
    assert metadata.is_marked_for_delete is False

    manager.clear_session_refs("mock_session_id")
    manager.remove_orphaned_files()

    assert file_id in manager._file_metadata
    assert metadata.is_marked_for_delete is True
    storage_delete_spy.assert_not_called()

    manager.remove_orphaned_files()

    assert file_id not in manager._file_metadata
    storage_delete_spy.assert_called_once_with(file_id)


@mock.patch(
    "streamlit.runtime.media_file_manager._get_session_id",
    MagicMock(return_value="mock_session_id"),
)
def test_read_file_returns_a_stored_file_and_never_runs_a_deferred_one() -> None:
    """The in-memory storage reads a file back by id, with or without its
    extension; a deferred download's placeholder id reads nothing, and its
    callable does not run.
    """
    manager = MediaFileManager(MemoryMediaFileStorage("/media"))
    url = manager.add(b"\x89PNG", "image/png", "1.2.3")
    file_id = url.removeprefix("/media/").removesuffix(".png")
    deferred = MagicMock(return_value=b"generated")
    placeholder = manager.add_deferred(deferred, "text/csv", "1.2.4")

    stored = manager.read_file(file_id)

    assert manager.can_read_files is True
    assert stored is not None
    assert (stored.content, stored.mimetype) == (b"\x89PNG", "image/png")
    assert manager.read_file(f"{file_id}.png") == stored
    assert manager.read_file(placeholder) is None
    assert manager.read_file("0" * 32) is None
    deferred.assert_not_called()


def test_read_file_needs_a_storage_that_can_return_files() -> None:
    """A storage a host plugs in has no read, so the manager cannot read back."""
    manager = MediaFileManager(MagicMock())

    assert manager.can_read_files is False
    with pytest.raises(MediaFileStorageError):
        manager.read_file("0" * 32)


@mock.patch(
    "streamlit.runtime.media_file_manager._get_session_id",
    MagicMock(return_value="mock_session"),
)
def test_remove_deferred_skips_stale_session_index_entries() -> None:
    """``remove_deferred`` skips session index entries that have no callable and still removes the matching one."""
    manager = MediaFileManager(MemoryMediaFileStorage("/media"))
    file_id = manager.add_deferred(lambda: b"data", "text/plain", "1.2.3")

    # Inject a dangling file_id in the session index that has no callable entry.
    manager._deferred_ids_by_session["mock_session"].add("stale-file-id")
    manager.remove_deferred("1.2.3")

    assert file_id not in manager._deferred_callables


@mock.patch(
    "streamlit.runtime.media_file_manager._get_session_id",
    MagicMock(return_value="mock_session"),
)
def test_drop_deferred_id_handles_missing_records() -> None:
    """``_drop_deferred_id`` ignores unknown IDs and handles a missing session index."""
    manager = MediaFileManager(MemoryMediaFileStorage("/media"))

    # Unknown IDs are a no-op.
    manager._drop_deferred_id("nonexistent-id")

    # Existing callable whose session index entry is already gone still drops cleanly.
    other_id = manager.add_deferred(lambda: b"more", "text/plain", "1.2.4")
    del manager._deferred_ids_by_session["mock_session"]
    manager._drop_deferred_id(other_id)

    assert other_id not in manager._deferred_callables
