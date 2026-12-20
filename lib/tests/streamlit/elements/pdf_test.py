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

"""st.pdf unit tests."""

from __future__ import annotations

import io
import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any
from unittest.mock import ANY, patch

import pytest
from parameterized import parameterized

import streamlit as st
from streamlit.delta_generator import DeltaGenerator
from streamlit.elements.lib import agent_spec
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitDuplicateElementKey,
    StreamlitInvalidHeightError,
    StreamlitInvalidParameterTypeError,
    StreamlitMissingRequiredParameterError,
)
from streamlit.proto.Common_pb2 import FileURLs as FileURLsProto
from streamlit.runtime import Runtime, caching
from streamlit.runtime.memory_media_file_storage import _calculate_file_id
from streamlit.runtime.scriptrunner_utils.script_run_context import ThreadState
from streamlit.runtime.state.common import user_key_from_element_id
from streamlit.runtime.uploaded_file_manager import UploadedFile, UploadedFileRec
from streamlit.web.server.server import MEDIA_ENDPOINT
from tests.delta_generator_test_case import DeltaGeneratorTestCase

if TYPE_CHECKING:
    from collections.abc import Callable

    from streamlit.proto.Pdf_pb2 import Pdf as PdfProto

_PDF_BYTES = (
    b"%PDF-1.4\n1 0 obj\n<<\n/Type /Catalog\n>>\nendobj\nxref\n0 1\n0000000000 65535"
    b"f \ntrailer\n<<\n/Size 1\n/Root 1 0 R\n>>\nstartxref\n9\n%%EOF"
)
_URL = "https://example.com/fake-document.pdf"


def _bytesio_mid_buffer() -> io.BytesIO:
    buffer = io.BytesIO(_PDF_BYTES)
    buffer.read(4)
    return buffer


def _uploaded_file_mid_buffer() -> UploadedFile:
    uploaded = UploadedFile(
        UploadedFileRec("file1", "doc.pdf", "application/pdf", _PDF_BYTES),
        FileURLsProto(file_id="file1", upload_url="u1", delete_url="d1"),
    )
    uploaded.read(4)
    return uploaded


class PdfTest(DeltaGeneratorTestCase):
    """st.pdf marshalling."""

    def _pdf_proto(self) -> PdfProto:
        return self.get_delta_from_queue().new_element.pdf

    def _write_pdf_file(self) -> Path:
        tmp_dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        pdf_path = tmp_dir / "doc.pdf"
        pdf_path.write_bytes(_PDF_BYTES)
        return pdf_path

    def _assert_registered_media(self, url: str, expected_bytes: bytes) -> None:
        file_id = _calculate_file_id(expected_bytes, "application/pdf")
        media_file = self.media_file_storage.get_file(file_id)
        assert media_file.mimetype == "application/pdf"
        assert media_file.content == expected_bytes
        assert url == self.media_file_storage.get_url(file_id)
        assert url.startswith(MEDIA_ENDPOINT)
        assert url.endswith(".pdf")

    @parameterized.expand(
        [
            ("https", _URL, _URL),
            ("http", "http://example.com/doc.pdf", "http://example.com/doc.pdf"),
            ("surrounding_whitespace", f"  {_URL}\n", _URL),
        ]
    )
    def test_http_urls_pass_through(self, _: str, data: str, expected: str) -> None:
        """http(s) URLs reach the frontend unchanged, without a media file."""
        st.pdf(data)

        assert self._pdf_proto().url == expected
        assert self.media_file_storage._files_by_id == {}

    @parameterized.expand(
        [
            ("ftp", "ftp://example.com/doc.pdf"),
            ("data_uri", "data:application/pdf;base64,JVBERi0xLjQ="),
            ("relative_static_url", "./app/static/doc.pdf"),
        ]
    )
    def test_other_strings_are_read_as_files(self, _: str, data: str) -> None:
        """A string that is not an http(s) URL is a file path."""
        with pytest.raises(StreamlitAPIException) as exc:
            st.pdf(data)

        assert exc.value.error_id == "pdf-unable-to-read-file"
        assert str(exc.value).startswith(f"Unable to read file '{data}': ")

    @parameterized.expand(
        [
            ("bytes", lambda: _PDF_BYTES, _PDF_BYTES),
            ("bytesio_reads_whole_buffer", _bytesio_mid_buffer, _PDF_BYTES),
            ("uploaded_file_reads_whole_buffer", _uploaded_file_mid_buffer, _PDF_BYTES),
        ]
    )
    def test_in_memory_data_is_registered_as_media(
        self, _: str, make_data: Callable[[], Any], expected_bytes: bytes
    ) -> None:
        """Bytes and file-like objects are served from the media endpoint."""
        st.pdf(make_data())

        self._assert_registered_media(self._pdf_proto().url, expected_bytes)

    @parameterized.expand(
        [
            ("path", Path),
            ("str", str),
            ("str_with_whitespace", lambda path: f"  {path}  "),
        ]
    )
    def test_local_files_are_registered_as_media(
        self, _: str, to_data: Callable[[Path], Any]
    ) -> None:
        """A local file is read and served from the media endpoint."""
        st.pdf(to_data(self._write_pdf_file()))

        self._assert_registered_media(self._pdf_proto().url, _PDF_BYTES)

    def test_open_file_reads_from_current_position(self) -> None:
        """A file opened with open() is read from where it was left."""
        with self._write_pdf_file().open("rb") as file:
            file.read(4)
            st.pdf(file)

        self._assert_registered_media(self._pdf_proto().url, _PDF_BYTES[4:])

    @parameterized.expand(
        [
            ("url", _URL, "fake-document.pdf"),
            ("url_query_ignored", f"{_URL}?download=1#page=2", "fake-document.pdf"),
            (
                "url_percent_encoded",
                "https://example.com/a/Q3%20report.pdf",
                "Q3 report.pdf",
            ),
            ("url_without_path", "https://example.com", ""),
            ("url_ending_in_slash", "https://example.com/reports/", "reports"),
            ("bytes", _PDF_BYTES, ""),
            ("bytesio", io.BytesIO(_PDF_BYTES), ""),
            ("uploaded_file", _uploaded_file_mid_buffer(), "doc.pdf"),
        ]
    )
    def test_file_name(self, _: str, data: Any, expected: str) -> None:
        """The download file name comes from URLs and named file-like objects."""
        st.pdf(data)

        assert self._pdf_proto().file_name == expected

    @parameterized.expand(
        [
            ("path", lambda path: path),
            ("str", str),
            ("str_with_whitespace", lambda path: f"  {path}\n"),
            ("open_file", lambda path: path.open("rb")),
        ]
    )
    def test_local_file_name_is_the_base_name(
        self, _: str, to_data: Callable[[Path], Any]
    ) -> None:
        """A local file sends only its base name, never its directory."""
        pdf_path = self._write_pdf_file()
        data = to_data(pdf_path)
        try:
            st.pdf(data)
        finally:
            if hasattr(data, "close"):
                data.close()

        assert self._pdf_proto().file_name == "doc.pdf"
        assert str(pdf_path.parent) not in self._pdf_proto().file_name

    @parameterized.expand(
        [
            ("missing", FileNotFoundError(2, "No such file or directory")),
            ("permission", PermissionError(13, "Permission denied")),
        ]
    )
    def test_unreadable_file_raises(self, _: str, error: OSError) -> None:
        """Missing and unreadable files raise a StreamlitAPIException."""
        with (
            patch("streamlit.elements.pdf.open", side_effect=error, create=True),
            pytest.raises(StreamlitAPIException) as exc,
        ):
            st.pdf("doc.pdf")

        assert exc.value.error_id == "pdf-unable-to-read-file"
        assert str(exc.value) == f"Unable to read file 'doc.pdf': {error}"
        assert exc.value.__cause__ is error

    def test_other_os_errors_propagate(self) -> None:
        """Only missing and unreadable files are converted."""
        error = IsADirectoryError(21, "Is a directory")
        with (
            patch("streamlit.elements.pdf.open", side_effect=error, create=True),
            pytest.raises(IsADirectoryError),
        ):
            st.pdf("some_dir")

    def test_none_data_raises(self) -> None:
        """``data`` is required, and is checked before ``height``."""
        with pytest.raises(
            StreamlitMissingRequiredParameterError,
            match=r"`data` parameter is required",
        ):
            st.pdf(None, height="content")

    @parameterized.expand([("int", 123), ("dict", {"not": "supported"})])
    def test_unsupported_data_type_raises(self, _: str, data: object) -> None:
        """Unsupported ``data`` types raise a type error."""
        with pytest.raises(
            StreamlitInvalidParameterTypeError, match=r"Invalid `data` type"
        ):
            st.pdf(data)

        assert self.get_all_deltas_from_queue() == []

    @parameterized.expand(
        [
            ("default", {}, "pixel_height", 500),
            ("pixels", {"height": 600}, "pixel_height", 600),
            ("stretch", {"height": "stretch"}, "use_stretch", True),
        ]
    )
    def test_height(
        self, _: str, kwargs: dict[str, Any], field: str, expected: object
    ) -> None:
        """Height goes to the layout config; width always stretches."""
        st.pdf(_URL, **kwargs)

        element = self.get_delta_from_queue().new_element
        assert element.height_config.WhichOneof("height_spec") == field
        assert getattr(element.height_config, field) == expected
        assert element.width_config.use_stretch is True

    @parameterized.expand(
        [
            ("invalid_string", "invalid"),
            ("content", "content"),
            ("negative", -100),
            ("zero", 0),
            ("float", 100.5),
        ]
    )
    def test_invalid_height_raises(self, _: str, height: Any) -> None:
        """Invalid heights raise before the data is read."""
        with pytest.raises(StreamlitInvalidHeightError, match="Invalid height"):
            st.pdf("/nonexistent/doc.pdf", height=height)

    @parameterized.expand(
        [
            ("plain", "Q3 2026 financial report", "Q3 2026 financial report"),
            ("stripped", "  Q3 report  ", "Q3 report"),
            (
                "adversarial_plain_text",
                'Report of "A < B" & totals <script>alert(1)</script>',
                'Report of "A < B" & totals <script>alert(1)</script>',
            ),
        ]
    )
    def test_alt(self, _: str, alt: str, expected: str) -> None:
        """A non-blank ``alt`` is stripped and sent as plain text."""
        st.pdf(_URL, alt=alt)

        assert self._pdf_proto().alt == expected

    @parameterized.expand([("omitted", None), ("empty", ""), ("whitespace", "   ")])
    def test_blank_alt_is_unset(self, _: str, alt: str | None) -> None:
        """Blank or omitted ``alt`` leaves the field unset."""
        st.pdf(_URL, alt=alt)

        assert not self._pdf_proto().HasField("alt")

    @parameterized.expand([("str", "my_key", "my_key"), ("int", 5, "5")])
    def test_key_sets_element_id(self, _: str, key: Any, expected_key: str) -> None:
        """A key gives the element an ID that carries the key."""
        st.pdf(_URL, key=key)

        assert user_key_from_element_id(self._pdf_proto().id) == expected_key

    def test_keyed_id_ignores_other_parameters(self) -> None:
        """A keyed viewer keeps its ID when the document or options change."""
        with patch("streamlit.elements.lib.utils._register_element_id"):
            st.pdf(_URL, key="doc")
            first_id = self._pdf_proto().id
            st.pdf(_PDF_BYTES, key="doc", height=300, alt="Report")

        assert self._pdf_proto().id == first_id

    def test_unkeyed_pdfs_have_no_id(self) -> None:
        """Two identical unkeyed viewers are positional and do not clash."""
        st.pdf(_PDF_BYTES)
        st.pdf(_PDF_BYTES)

        deltas = self.get_all_deltas_from_queue()
        assert [delta.new_element.pdf.id for delta in deltas] == ["", ""]

    @parameterized.expand(
        [
            ("pdf", lambda: st.pdf(_URL, key="shared")),
            ("text_input", lambda: st.text_input("Label", key="shared")),
        ]
    )
    def test_duplicate_key_raises(self, _: str, first: Callable[[], Any]) -> None:
        """A key already used by another element or widget raises."""
        first()

        with pytest.raises(StreamlitDuplicateElementKey):
            st.pdf(_PDF_BYTES, key="shared")

    def test_media_coordinates_follow_the_container(self) -> None:
        """PDFs in different containers register media at their own coordinates."""
        left, right = st.columns(2)
        media_file_mgr = Runtime.instance().media_file_mgr
        with patch.object(media_file_mgr, "add", wraps=media_file_mgr.add) as add:
            left.pdf(_PDF_BYTES)
            right.pdf(_PDF_BYTES + b"\n")

        left_coordinates, right_coordinates = (
            call.args[2] for call in add.call_args_list
        )
        assert left_coordinates != right_coordinates

    def test_fragment_pdfs_in_outside_container_get_own_coordinates(self) -> None:
        """PDFs a fragment writes to an outside container don't share coordinates.

        Shared coordinates would drop the earlier PDFs' media references, so
        their files would be deleted while the viewers still show them.
        """
        outside = st.container()
        ThreadState.update(fragment_id="frag", delta_path=(0, 99))
        self.addCleanup(lambda: ThreadState.update(fragment_id=None, delta_path=None))
        media_file_mgr = Runtime.instance().media_file_mgr
        with patch.object(media_file_mgr, "add", wraps=media_file_mgr.add) as add:
            for suffix in (b"", b"\n", b"\n\n"):
                outside.pdf(_PDF_BYTES + suffix)

        coordinates = [call.args[2] for call in add.call_args_list]
        assert len(set(coordinates)) == 3

    def test_returns_delta_generator(self) -> None:
        """st.pdf returns the DeltaGenerator of the new element."""
        assert isinstance(st.pdf(_URL), DeltaGenerator)

    def test_bare_execution_sends_empty_url(self) -> None:
        """Without a runtime there is no media file manager to register with."""
        with patch("streamlit.runtime.exists", return_value=False):
            st.pdf(_PDF_BYTES)

        assert self._pdf_proto().url == ""
        assert self.media_file_storage._files_by_id == {}

    def test_cached_pdf_replays_its_media(self) -> None:
        """Inside st.cache_data, the media file is saved for replay."""

        @st.cache_data(show_spinner=False)
        def show_pdf() -> None:
            st.pdf(_PDF_BYTES)

        with patch.object(
            caching, "save_media_data", wraps=caching.save_media_data
        ) as save_media_data:
            show_pdf()
            first_url = self._pdf_proto().url
            save_media_data.assert_called_once_with(_PDF_BYTES, "application/pdf", ANY)
            show_pdf()

        assert self._pdf_proto().url == first_url
        assert not any(
            delta.new_element.HasField("exception")
            for delta in self.get_all_deltas_from_queue()
        )


class PdfAgentDescriptionTest(DeltaGeneratorTestCase):
    """st.pdf's agent API description."""

    def _description(self, produce: Callable[[], object]) -> dict[str, Any]:
        agent_spec.register_agent_session(self.script_run_ctx.session_id)
        try:
            produce()
        finally:
            agent_spec.forget_agent_session(self.script_run_ctx.session_id)
        return json.loads(self.get_message_from_queue().metadata.agent_props)

    def test_keyed_url_with_alt(self) -> None:
        """A keyed URL viewer reports its key, URL, and alt."""
        description = self._description(
            lambda: st.pdf(_URL, key="report", alt="Q3 report", height=300)
        )

        assert description == {
            "type": "pdf",
            "key": self.get_delta_from_queue().new_element.pdf.id,
            "props": {"url": _URL, "alt": "Q3 report"},
        }

    def test_unkeyed_bytes(self) -> None:
        """Bytes report the media URL, and no key, alt, or support."""
        description = self._description(lambda: st.pdf(_PDF_BYTES))

        assert description == {
            "type": "pdf",
            "props": {"url": self.get_delta_from_queue().new_element.pdf.url},
        }
        assert description["props"]["url"].startswith(MEDIA_ENDPOINT)

    def test_not_recorded_for_browser_sessions(self) -> None:
        """Browser sessions carry no description."""
        st.pdf(_URL)

        assert not self.get_message_from_queue().metadata.agent_props
