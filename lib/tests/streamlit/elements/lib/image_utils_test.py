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

"""Unit tests for streamlit/elements/lib/image_utils.py."""

from __future__ import annotations

import io
import struct
from typing import TYPE_CHECKING, Literal
from unittest import mock
from unittest.mock import MagicMock

import numpy as np
import pytest
from PIL import Image, JpegImagePlugin

from streamlit.elements.lib.image_utils import (
    _4d_to_list_3d,
    _clip_image,
    _ensure_image_size_and_format,
    _validate_image_format_string,
    _verify_np_shape,
    image_to_url,
    marshall_images,
)
from streamlit.elements.lib.layout_utils import LayoutConfig
from streamlit.errors import StreamlitAPIException
from streamlit.proto.Image_pb2 import ImageList as ImageListProto

if TYPE_CHECKING:
    from collections.abc import Callable, Iterator
    from pathlib import Path

    from streamlit.elements.lib.image_utils import AtomicImage

_DEFAULT_LAYOUT = LayoutConfig(width="stretch")


@pytest.fixture
def no_runtime() -> Iterator[None]:
    """Pretend no Streamlit runtime is active so ``image_to_url`` returns ``""``."""
    with mock.patch(
        "streamlit.elements.lib.image_utils.runtime.exists", return_value=False
    ):
        yield


@pytest.mark.parametrize(
    ("format_str", "expected"),
    [
        ("JPEG", "JPEG"),
        ("JPG", "JPEG"),  # JPG is converted to JPEG
        ("PNG", "PNG"),
    ],
)
def test_validate_image_format_string_explicit_format(
    format_str: str, expected: str
) -> None:
    """Test explicit format strings are returned correctly."""
    result = _validate_image_format_string(b"dummy", format_str)
    assert result == expected


@pytest.mark.parametrize(
    ("pil_format", "pil_mode", "expected"),
    [
        ("GIF", "P", "GIF"),  # GIF images stay as GIF
        ("PNG", "RGBA", "PNG"),  # RGBA images stay as PNG
        ("PNG", "RGB", "JPEG"),  # RGB images convert to JPEG
    ],
)
def test_validate_image_format_string_auto_detection(
    pil_format: str, pil_mode: str, expected: str
) -> None:
    """Test auto format detection based on PIL image properties."""
    mock_image = MagicMock()
    mock_image.format = pil_format
    mock_image.mode = pil_mode

    result = _validate_image_format_string(mock_image, "auto")
    assert result == expected


@pytest.mark.parametrize(
    ("shape", "expected_shape"),
    [
        ((100, 100), (100, 100)),  # 2D grayscale
        ((100, 100, 3), (100, 100, 3)),  # RGB
        ((100, 100, 4), (100, 100, 4)),  # RGBA
        ((100, 100, 1), (100, 100)),  # Single channel converted to 2D
    ],
)
def test_verify_np_shape_valid(
    shape: tuple[int, ...], expected_shape: tuple[int, ...]
) -> None:
    """Test that valid array shapes are accepted."""
    array = np.zeros(shape)
    result = _verify_np_shape(array)
    assert result.shape == expected_shape


@pytest.mark.parametrize(
    ("shape", "error_substr"),
    [
        ((100,), "2D or 3D"),  # 1D invalid
        ((10, 10, 10, 10), "2D or 3D"),  # 4D invalid
        ((100, 100, 2), "Channel can only be 1, 3, or 4"),  # Invalid channel count
    ],
)
def test_verify_np_shape_invalid(shape: tuple[int, ...], error_substr: str) -> None:
    """Test that invalid array shapes raise exceptions."""
    array = np.zeros(shape)
    with pytest.raises(StreamlitAPIException) as exc:
        _verify_np_shape(array)
    assert error_substr in str(exc.value)


def test_clip_image_float_with_clamp() -> None:
    """Test _clip_image clamps float values to [0.0, 1.0] then scales to [0, 255]."""
    array = np.array([[-0.5, 0.5], [1.5, 0.8]])
    result = _clip_image(array, clamp=True)
    # -0.5 -> 0, 0.5 -> 127.5, 1.5 -> 255, 0.8 -> 204
    expected = np.array([[0.0, 127.5], [255.0, 204.0]])
    np.testing.assert_array_almost_equal(result, expected)


def test_clip_image_float_without_clamp_valid_range() -> None:
    """Test _clip_image scales valid float range to [0, 255]."""
    array = np.array([[0.0, 0.5], [0.8, 1.0]])
    result = _clip_image(array, clamp=False)
    # 0.0 -> 0, 0.5 -> 127.5, 0.8 -> 204, 1.0 -> 255
    expected = np.array([[0.0, 127.5], [204.0, 255.0]])
    np.testing.assert_array_almost_equal(result, expected)


def test_clip_image_int_with_clamp() -> None:
    """Test _clip_image clamps int values to [0, 255]."""
    array = np.array([[-10, 100], [300, 200]], dtype=np.int32)
    result = _clip_image(array, clamp=True)
    # -10 -> 0, 100 -> 100, 300 -> 255, 200 -> 200
    expected = np.array([[0, 100], [255, 200]], dtype=np.uint8)
    np.testing.assert_array_equal(result, expected)


def test_clip_image_int_without_clamp_valid_range() -> None:
    """Test _clip_image keeps valid int range unchanged."""
    array = np.array([[0, 100], [200, 255]], dtype=np.int32)
    result = _clip_image(array, clamp=False)
    expected = np.array([[0, 100], [200, 255]], dtype=np.uint8)
    np.testing.assert_array_equal(result, expected)


@pytest.mark.parametrize(
    ("array", "error_substr"),
    [
        # Float outside [0.0, 1.0] without clamp
        (np.array([[-0.5, 0.5], [1.5, 0.8]]), "outside [0.0, 1.0]"),
        # Int outside [0, 255] without clamp
        (np.array([[-10, 100], [300, 200]], dtype=np.int32), "outside [0, 255]"),
    ],
)
def test_clip_image_invalid_without_clamp(array: np.ndarray, error_substr: str) -> None:
    """Test _clip_image raises StreamlitAPIException for out-of-range values without clamping."""
    with pytest.raises(StreamlitAPIException) as exc:
        _clip_image(array, clamp=False)
    assert error_substr in str(exc.value)


def test_4d_to_list_3d_splits_along_first_axis() -> None:
    """``_4d_to_list_3d`` splits a 4D array along its first axis into a list of 3D arrays."""
    array = np.arange(2 * 3 * 4 * 3).reshape(2, 3, 4, 3)
    result = _4d_to_list_3d(array)

    assert len(result) == 2
    np.testing.assert_array_equal(result[0], array[0])
    np.testing.assert_array_equal(result[1], array[1])


def test_image_to_url_reads_local_svg_file(tmp_path: Path) -> None:
    """``image_to_url`` reads a local ``.svg`` file and returns a base64 data URI."""
    svg_path = tmp_path / "shape.svg"
    svg_path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"><rect/></svg>', encoding="utf-8"
    )

    result = image_to_url(
        str(svg_path),
        layout_config=_DEFAULT_LAYOUT,
        clamp=False,
        channels="RGB",
        output_format="auto",
        image_id="test-svg",
    )

    assert result.startswith("data:image/svg+xml;base64,")


def test_image_to_url_bgr_with_invalid_channel_count_raises() -> None:
    """``image_to_url`` raises when ``channels="BGR"`` is used with a non-3-channel image."""
    grayscale_array = np.zeros((10, 10), dtype=np.uint8)
    with pytest.raises(StreamlitAPIException, match="exactly 3 color channels"):
        image_to_url(
            grayscale_array,
            layout_config=_DEFAULT_LAYOUT,
            clamp=False,
            channels="BGR",
            output_format="auto",
            image_id="test-bgr",
        )


def test_image_to_url_bgr_accepts_3_channel_image(no_runtime: None) -> None:
    """``image_to_url`` accepts a 3-channel BGR image without raising."""
    bgr_array = np.zeros((10, 10, 3), dtype=np.uint8)
    bgr_array[..., 0] = 255

    result = image_to_url(
        bgr_array,
        layout_config=_DEFAULT_LAYOUT,
        clamp=False,
        channels="BGR",
        output_format="auto",
        image_id="test-bgr-3ch",
    )

    assert result == ""


_EPS_BYTES = (
    b"%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 10 10\n%%EndComments\n%%EOF\n"
)

# A placeable WMF header, which Pillow identifies without rendering anything.
_WMF_BYTES = (
    struct.pack("<IHhhhhHIH", 0x9AC6CDD7, 0, 0, 0, 1000, 1000, 1440, 0, 0)
    + b"\x01\x00\x09\x00"
    + b"\x00" * 32
)


def _encode_image(size: tuple[int, int], image_format: str) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", size, "red").save(buffer, format=image_format)
    return buffer.getvalue()


# "auto" rejects EPS while detecting the format. "PNG" skips detection and
# rejects it when `_ensure_image_size_and_format` opens the data. PIL images
# are checked before they're saved.
@pytest.mark.parametrize("output_format", ["auto", "PNG"])
@pytest.mark.parametrize(
    "to_input",
    [bytes, io.BytesIO, lambda data: Image.open(io.BytesIO(data))],
    ids=["bytes", "BytesIO", "PIL"],
)
def test_image_to_url_rejects_eps_without_rendering(
    output_format: Literal["auto", "PNG"],
    to_input: Callable[[bytes], AtomicImage],
) -> None:
    """``image_to_url`` raises a clear error for EPS data instead of rendering it."""
    # Patch Ghostscript so the test can assert Pillow never invokes it,
    # installed or not.
    with (
        mock.patch("PIL.EpsImagePlugin.Ghostscript") as ghostscript,
        pytest.raises(StreamlitAPIException, match="EPS images are not supported"),
    ):
        image_to_url(
            to_input(_EPS_BYTES),
            layout_config=_DEFAULT_LAYOUT,
            clamp=False,
            channels="RGB",
            output_format=output_format,
            image_id="test-eps",
        )

    ghostscript.assert_not_called()


# The check looks at the file's content, so neither the extension nor a
# misleading one lets an EPS file reach Ghostscript.
@pytest.mark.parametrize("filename", ["figure.eps", "figure.png"])
def test_image_to_url_rejects_eps_file_path_without_rendering(
    tmp_path: Path, filename: str
) -> None:
    """``image_to_url`` raises for a local EPS file instead of rendering it."""
    eps_path = tmp_path / filename
    eps_path.write_bytes(_EPS_BYTES)

    with (
        mock.patch("PIL.EpsImagePlugin.Ghostscript") as ghostscript,
        pytest.raises(StreamlitAPIException, match="EPS images are not supported"),
    ):
        image_to_url(
            str(eps_path),
            layout_config=_DEFAULT_LAYOUT,
            clamp=False,
            channels="RGB",
            output_format="auto",
            image_id="test-eps-path",
        )

    ghostscript.assert_not_called()


def test_image_to_url_rejects_wmf() -> None:
    """``image_to_url`` raises a clear error for WMF data, which only renders on Windows."""
    with pytest.raises(
        StreamlitAPIException, match="WMF and EMF images are not supported"
    ):
        image_to_url(
            _WMF_BYTES,
            layout_config=_DEFAULT_LAYOUT,
            clamp=False,
            channels="RGB",
            output_format="auto",
            image_id="test-wmf",
        )


def test_image_to_url_rejects_images_over_pixel_limit() -> None:
    """``image_to_url`` rejects images with more pixels than ``Image.MAX_IMAGE_PIXELS``."""
    data = _encode_image((10, 10), "PNG")
    with (
        mock.patch("PIL.Image.MAX_IMAGE_PIXELS", 99),
        # Pillow warns about the same images while opening them.
        pytest.warns(Image.DecompressionBombWarning),
        pytest.raises(
            StreamlitAPIException, match=r"too large to display \(10x10 pixels\)"
        ),
    ):
        image_to_url(
            data,
            layout_config=_DEFAULT_LAYOUT,
            clamp=False,
            channels="RGB",
            output_format="auto",
            image_id="test-too-large",
        )


def test_image_to_url_rejects_images_over_twice_pixel_limit() -> None:
    """Images that Pillow refuses to open get the same error as other oversized images."""
    data = _encode_image((10, 10), "PNG")
    with (
        mock.patch("PIL.Image.MAX_IMAGE_PIXELS", 49),
        pytest.raises(StreamlitAPIException, match="too large to display") as exc_info,
    ):
        image_to_url(
            data,
            layout_config=_DEFAULT_LAYOUT,
            clamp=False,
            channels="RGB",
            output_format="auto",
            image_id="test-too-large",
        )

    assert exc_info.value.error_id == "image-too-large"
    assert isinstance(exc_info.value.__cause__, Image.DecompressionBombError)


def test_image_to_url_accepts_images_at_pixel_limit(no_runtime: None) -> None:
    """``image_to_url`` accepts an image with exactly ``Image.MAX_IMAGE_PIXELS`` pixels."""
    data = _encode_image((10, 10), "PNG")
    with mock.patch("PIL.Image.MAX_IMAGE_PIXELS", 100):
        result = image_to_url(
            data,
            layout_config=_DEFAULT_LAYOUT,
            clamp=False,
            channels="RGB",
            output_format="auto",
            image_id="test-at-limit",
        )

    assert result == ""


@pytest.mark.parametrize("path", [r"\\host\share\image.png", "//host/share/image.png"])
def test_image_to_url_rejects_windows_network_paths(path: str) -> None:
    """On Windows, ``image_to_url`` rejects network paths before touching the filesystem."""
    with (
        mock.patch("streamlit.env_util.IS_WINDOWS", True),
        mock.patch("streamlit.elements.lib.image_utils.os.path.isfile") as isfile,
        pytest.raises(StreamlitAPIException, match="Network paths"),
    ):
        image_to_url(
            path,
            layout_config=_DEFAULT_LAYOUT,
            clamp=False,
            channels="RGB",
            output_format="auto",
            image_id="test-network-path",
        )

    isfile.assert_not_called()


def test_ensure_image_size_and_format_decodes_jpeg_at_reduced_size() -> None:
    """A downscaled JPEG is decoded at the smallest scale that covers the target."""
    with mock.patch.object(
        JpegImagePlugin.JpegImageFile,
        "draft",
        autospec=True,
        side_effect=JpegImagePlugin.JpegImageFile.draft,
    ) as draft:
        result = _ensure_image_size_and_format(
            _encode_image((1200, 800), "JPEG"), LayoutConfig(width=300), "JPEG"
        )

    draft.assert_called_once_with(mock.ANY, None, (300, 200))
    assert Image.open(io.BytesIO(result)).size == (300, 200)


def test_ensure_image_size_and_format_keeps_wide_images_one_pixel_tall() -> None:
    """A very wide image keeps a height of at least one pixel after resizing."""
    result = _ensure_image_size_and_format(
        _encode_image((60000, 10), "JPEG"), _DEFAULT_LAYOUT, "JPEG"
    )

    assert Image.open(io.BytesIO(result)).size == (1460, 1)


def test_image_to_url_returns_empty_when_runtime_unavailable(no_runtime: None) -> None:
    """``image_to_url`` returns an empty string when no runtime is available."""
    img_array = np.zeros((10, 10, 3), dtype=np.uint8)

    result = image_to_url(
        img_array,
        layout_config=_DEFAULT_LAYOUT,
        clamp=False,
        channels="RGB",
        output_format="auto",
        image_id="test-no-runtime",
    )

    assert result == ""


def test_marshall_images_splits_4d_ndarray_into_list(no_runtime: None) -> None:
    """``marshall_images`` splits a 4D numpy array into a list of 3D images."""
    proto = ImageListProto()

    marshall_images(
        coordinates="0",
        image=np.zeros((3, 4, 4, 3), dtype=np.uint8),
        caption=["a", "b", "c"],
        layout_config=_DEFAULT_LAYOUT,
        proto_imgs=proto,
        clamp=False,
    )

    assert [img.caption for img in proto.imgs] == ["a", "b", "c"]


def test_marshall_images_caption_from_1d_ndarray(no_runtime: None) -> None:
    """A 1D numpy array of captions is converted via ``tolist`` (one caption per image)."""
    images = [np.zeros((4, 4, 3), dtype=np.uint8) for _ in range(2)]
    proto = ImageListProto()

    marshall_images(
        coordinates="0",
        image=images,
        caption=np.array(["first", "second"]),
        layout_config=_DEFAULT_LAYOUT,
        proto_imgs=proto,
        clamp=False,
    )

    assert [img.caption for img in proto.imgs] == ["first", "second"]


def test_marshall_images_non_string_non_list_caption_is_stringified(
    no_runtime: None,
) -> None:
    """A non-string, non-list, non-None caption is coerced to a single-element list of ``str``."""
    proto = ImageListProto()

    marshall_images(
        coordinates="0",
        image=np.zeros((4, 4, 3), dtype=np.uint8),
        caption=42,  # type: ignore[arg-type]
        layout_config=_DEFAULT_LAYOUT,
        proto_imgs=proto,
        clamp=False,
    )

    assert [img.caption for img in proto.imgs] == ["42"]


@pytest.mark.parametrize(
    ("image", "alt", "expected_error_id"),
    [
        pytest.param(
            ["http://example.com/a.jpg", "http://example.com/b.jpg"],
            b"photo",
            "image-alt-count-mismatch",
            id="bytes-alt-with-multiple-images",
        ),
        pytest.param(
            ["http://example.com/a.jpg", "http://example.com/b.jpg"],
            bytearray(b"photo"),
            "image-alt-count-mismatch",
            id="bytearray-alt-with-multiple-images",
        ),
        pytest.param(
            {"http://example.com/a.jpg", "http://example.com/b.jpg"},
            np.array(["first", "second"]),
            "image-alt-with-set",
            id="ndarray-alt-with-set-of-images",
        ),
        pytest.param(
            ["http://example.com/a.jpg", "http://example.com/b.jpg"],
            np.array(["only-one"]),
            "image-alt-count-mismatch",
            id="ndarray-alt-length-mismatch",
        ),
    ],
)
def test_marshall_images_invalid_alt_raises(
    image: object, alt: object, expected_error_id: str, no_runtime: None
) -> None:
    """Invalid ``alt`` pairings with bytes or 1D numpy arrays raise ``StreamlitAPIException``."""
    proto = ImageListProto()
    with pytest.raises(StreamlitAPIException) as exc_info:
        marshall_images(
            coordinates="0",
            image=image,  # type: ignore[arg-type]
            caption=None,
            layout_config=_DEFAULT_LAYOUT,
            proto_imgs=proto,
            clamp=False,
            alt=alt,  # type: ignore[arg-type]
        )

    assert exc_info.value.error_id == expected_error_id
