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

from pathlib import Path, PurePosixPath
from typing import IO, TYPE_CHECKING, Final, TypeAlias, cast
from urllib.parse import unquote, urlparse

from streamlit import runtime, url_util
from streamlit.elements.lib import agent_spec
from streamlit.elements.lib.layout_utils import LayoutConfig, validate_height
from streamlit.elements.lib.utils import (
    compute_and_register_element_id,
    normalize_alt,
    to_key,
)
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitInvalidParameterTypeError,
    StreamlitMissingRequiredParameterError,
)
from streamlit.proto.Pdf_pb2 import Pdf as PdfProto
from streamlit.runtime import caching
from streamlit.runtime.metrics_util import gather_metrics

if TYPE_CHECKING:
    import io

    from streamlit.delta_generator import DeltaGenerator
    from streamlit.elements.lib.layout_utils import HeightWithoutContent

PdfData: TypeAlias = str | Path | bytes | IO[bytes]

_PDF_MIMETYPE: Final = "application/pdf"


class PdfMixin:
    @gather_metrics("pdf")
    def pdf(
        self,
        data: PdfData,
        *,
        height: HeightWithoutContent = 500,
        key: str | None = None,
        alt: str | None = None,
    ) -> DeltaGenerator:
        """Display a PDF viewer.

        The viewer has a toolbar to search the document, download it, and view
        it in fullscreen. To hide the download action and block selecting the
        document's text, set the ``client.disableDataExport`` configuration
        option to ``True``.

        Parameters
        ----------
        data : str, Path, bytes, BytesIO, or file
            The PDF file to show. This can be one of the following:

            - A URL (string) for a hosted PDF file. The browser fetches the
              file directly, so a server on another origin must allow
              cross-origin requests (CORS).
            - A path to a local PDF file. If you use a relative path, it must
              be relative to the current working directory.
            - A file-like object. For example, this can be an ``UploadedFile``
              from ``st.file_uploader``, or this can be a local file opened
              with ``open(path, "rb")``.
            - Raw bytes data.

        height : int or "stretch"
            The height of the PDF viewer. This can be one of the following:

            - An integer specifying the height in pixels: The viewer has a
              fixed height. If the content is larger than the specified
              height, scrolling is enabled. This is ``500`` by default.
            - ``"stretch"``: In a fixed-height parent container, the viewer
              fills the container and scrolls internally. Otherwise, the
              height of the viewer matches the height of its content.

        key : str or None
            An optional string to use for giving this element a stable
            identity. If this is ``None`` (default), the viewer's identity
            follows its position in the app, and showing a different document
            resets its zoom level. If ``key`` is provided, the viewer keeps its
            zoom level across reruns and document changes.

            Additionally, if ``key`` is provided, it will be used as a
            CSS class name prefixed with ``st-key-``.

        alt : str or None
            A short, plain-text accessible name for the PDF viewer. If this is
            ``None`` (default), the viewer has no accessible name.

            An empty or whitespace-only string is treated the same as ``None``
            and is logged so authors notice the dual meaning of ``alt=""``
            across commands (decorative only on ``st.image`` / ``st.pyplot``).

            Describe what the document is rather than repeating text that is
            already visible on the page. This names the viewer for assistive
            technologies; it is not a full text alternative for the PDF's
            contents.

        Examples
        --------
        >>> st.pdf("report.pdf", alt="Q3 2026 financial report")
        >>> st.pdf("https://example.com/sample.pdf")
        >>> st.pdf("https://example.com/sample.pdf", height=600)
        """
        if data is None:
            raise StreamlitMissingRequiredParameterError(
                "data",
                detail=(
                    "Please provide a valid PDF file path, URL, bytes data, "
                    "or file-like object."
                ),
            )
        normalized_alt = normalize_alt(alt)
        validate_height(height, allow_content=False)
        user_key = to_key(key)

        pdf_proto = PdfProto()
        pdf_proto.url = _marshall_pdf_url(data, self.dg._get_write_delta_path_str())
        pdf_proto.file_name = _get_pdf_file_name(data)
        if normalized_alt is not None:
            pdf_proto.alt = normalized_alt
        # Only keyed viewers get an ID: it adds the ``st-key-<key>`` CSS class,
        # keeps the viewer's identity (and zoom) across document changes, and
        # registers the key for duplicate checks. Unkeyed viewers are
        # positional, like other display elements.
        if user_key is not None:
            pdf_proto.id = compute_and_register_element_id(
                "pdf", user_key=user_key, key_as_main_identity=True, dg=None
            )

        return self.dg._enqueue(
            "pdf",
            pdf_proto,
            layout_config=LayoutConfig(width="stretch", height=height),
            agent_props=agent_spec.element(
                "pdf",
                key=pdf_proto.id or None,
                # The URL the browser loads: the author's http(s) URL or the
                # registered media URL. A non-browser client can't see the
                # rendered pages, so the URL is how it reaches the document.
                url=pdf_proto.url or None,
                alt=pdf_proto.alt or None,
            ),
        )

    @property
    def dg(self) -> DeltaGenerator:
        """The associated DeltaGenerator."""
        return cast("DeltaGenerator", self)


def _marshall_pdf_url(data: PdfData, coordinates: str) -> str:
    """Return the URL the viewer loads ``data`` from.

    http(s) URLs pass through unchanged. Everything else is read as bytes and
    registered with the media file manager. Returns ``""`` in bare execution,
    where no media file manager exists.
    """
    pdf_bytes: bytes
    if isinstance(data, (str, Path)):
        data_str = str(data).strip()
        if url_util.is_url(data_str, allowed_schemas=("http", "https")):
            return data_str
        try:
            with open(data_str, "rb") as file:
                pdf_bytes = file.read()
        except (FileNotFoundError, PermissionError) as e:
            raise StreamlitAPIException(
                f"Unable to read file '{data_str}': {e}",
                error_id="pdf-unable-to-read-file",
            ) from e
    elif isinstance(data, bytes):
        pdf_bytes = data
    elif hasattr(data, "read") and hasattr(data, "getvalue"):
        # BytesIO and UploadedFile: the whole buffer, whatever its position.
        # The cast is only for ty, which types getvalue() as `object` after
        # the hasattr() checks.
        pdf_bytes = cast("io.BytesIO", data).getvalue()
    elif hasattr(data, "read"):
        # Other file-like objects, such as open(..., "rb"): read from the
        # current position.
        pdf_bytes = data.read()
    else:
        raise StreamlitInvalidParameterTypeError(
            "data",
            type(data).__name__,
            ["str", "Path", "bytes", "file-like object"],
            detail="A str can be a file path or a URL.",
        )

    if not runtime.exists():
        return ""
    url = runtime.get_instance().media_file_mgr.add(
        pdf_bytes, _PDF_MIMETYPE, coordinates
    )
    caching.save_media_data(pdf_bytes, _PDF_MIMETYPE, coordinates)
    return url


def _get_pdf_file_name(data: PdfData) -> str:
    """Return the file name the viewer's download action suggests for ``data``.

    This is the base name of a file path, of a file-like object's ``name``
    (``UploadedFile.name``, ``open()`` files), or the decoded last path
    segment of an http(s) URL. Returns ``""`` when ``data`` has no name, such
    as bytes or a ``BytesIO``.
    """
    if isinstance(data, Path):
        return data.name
    if isinstance(data, str):
        data_str = data.strip()
        if url_util.is_url(data_str, allowed_schemas=("http", "https")):
            return unquote(PurePosixPath(urlparse(data_str).path).name)
        return Path(data_str).name
    # ``open()`` files opened from a file descriptor have an int ``name``.
    name = getattr(data, "name", None)
    return Path(name).name if isinstance(name, str) else ""
