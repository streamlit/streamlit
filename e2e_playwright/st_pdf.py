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

import io
from pathlib import Path

import streamlit as st

# A one-page PDF with embedded fonts, so it renders the same on every machine.
SAMPLE_PDF = Path(__file__).parent / "static" / "sample.pdf"
pdf_bytes = SAMPLE_PDF.read_bytes()


def _build_pdf(objects: list[bytes]) -> bytes:
    """Return a PDF file made of ``objects``, numbered from 1 in order."""
    out = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref_offset = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for offset in offsets:
        out += b"%010d 00000 n \n" % offset
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\n" % (len(objects) + 1)
    out += b"startxref\n%d\n%%%%EOF\n" % xref_offset
    return bytes(out)


def _multi_page_pdf_bytes(page_count: int) -> bytes:
    """Return a PDF whose pages alternate between landscape and portrait.

    Each page is a filled rectangle, so pdf.js needs no fonts to draw it.
    """
    page_sizes = [(400, 250), (250, 400)]
    # Objects 1 and 2 are the catalog and the page tree; each page is followed
    # by its content stream.
    page_numbers = [3 + 2 * index for index in range(page_count)]
    kids = b" ".join(b"%d 0 R" % number for number in page_numbers)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, page_count),
    ]
    for index, number in enumerate(page_numbers):
        width, height = page_sizes[index % 2]
        content = b"0.6 g 20 20 %d %d re f" % (width - 40, height - 40)
        objects.extend(
            [
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] /Contents %d 0 R >>"
                % (width, height, number + 1),
                b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            ]
        )
    return _build_pdf(objects)


def _cmap_pdf_bytes() -> bytes:
    """Return a one-page PDF whose text needs a predefined CMap.

    The Japanese text uses the UniJIS-UCS2-H encoding and a non-embedded
    Adobe-Japan1 font, so pdf.js has to fetch a packed ``.bcmap`` file to
    render it.
    """
    content = b"BT /F1 24 Tf 20 40 Td <65E5672C8A9E> Tj ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 100] "
            b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ),
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        (
            b"<< /Type /Font /Subtype /Type0 /BaseFont /KozMinPr6N-Regular "
            b"/Encoding /UniJIS-UCS2-H /DescendantFonts [6 0 R] >>"
        ),
        (
            b"<< /Type /Font /Subtype /CIDFontType0 /BaseFont /KozMinPr6N-Regular "
            b"/CIDSystemInfo << /Registry (Adobe) /Ordering (Japan1) /Supplement 6 >> "
            b"/FontDescriptor 7 0 R >>"
        ),
        (
            b"<< /Type /FontDescriptor /FontName /KozMinPr6N-Regular /Flags 4 "
            b"/FontBBox [0 -200 1000 900] /ItalicAngle 0 /Ascent 880 /Descent -120 "
            b"/CapHeight 700 /StemV 80 >>"
        ),
    ]
    return _build_pdf(objects)


def _linked_pdf_bytes() -> bytes:
    """Return a three-page PDF whose first page has three link annotations.

    The links go to https://example.com/, to page 3, and to a ``javascript:``
    URL, which pdf.js must not turn into a clickable link. Each link covers a
    darker rectangle, so pdf.js needs no fonts.
    """
    link_rects = [(20, 220), (20, 150), (20, 80)]
    first_page_content = b"0.85 g 0 0 300 300 re f 0.6 g " + b" ".join(
        b"%d %d 260 40 re f" % rect for rect in link_rects
    )
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R 5 0 R 7 0 R] /Count 3 >>",
        (
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
            b"/Contents 4 0 R /Annots [9 0 R 10 0 R 11 0 R] >>"
        ),
        b"<< /Length %d >>\nstream\n" % len(first_page_content)
        + first_page_content
        + b"\nendstream",
    ]
    for page_number in (5, 7):
        content = b"0.9 g 0 0 300 300 re f"
        objects.extend(
            [
                b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 300] "
                b"/Contents %d 0 R >>" % (page_number + 1),
                b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
            ]
        )
    targets = [
        b"/A << /S /URI /URI (https://example.com/) >>",
        b"/Dest [7 0 R /Fit]",
        b"/A << /S /URI /URI (javascript:alert(1)) >>",
    ]
    for (x, y), target in zip(link_rects, targets, strict=True):
        objects.append(
            b"<< /Type /Annot /Subtype /Link /Rect [%d %d %d %d] /Border [0 0 0] "
            % (x, y, x + 260, y + 40)
            + target
            + b" >>"
        )
    return _build_pdf(objects)


# The snapshot target comes first, so cases added below it don't move it.
st.pdf(SAMPLE_PDF, height=400, key="pdf_path", alt="Sample PDF document")

st.pdf(pdf_bytes, height=250, key="pdf_bytes")
st.pdf(io.BytesIO(pdf_bytes), height=250, key="pdf_bytesio")
with open(SAMPLE_PDF, "rb") as pdf_file:
    st.pdf(pdf_file, height=250, key="pdf_file")

st.pdf(b"This is not a valid PDF file", height=200, key="pdf_invalid")

with st.container(height=450, key="stretch_parent"):
    st.pdf(pdf_bytes, height="stretch", key="pdf_stretch")

with st.expander("Collapsed PDF"):
    st.pdf(pdf_bytes, height=250, key="pdf_in_expander")

st.pdf(_cmap_pdf_bytes(), height=200, key="pdf_cmap")

st.pdf(_multi_page_pdf_bytes(12), height=300, key="pdf_multi_page")

st.pdf(_linked_pdf_bytes(), height=300, key="pdf_links")
