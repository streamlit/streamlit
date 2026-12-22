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

"""Unit tests for st.image and other image.py utility code."""

from __future__ import annotations

import io
import random
from pathlib import Path
from unittest import mock

import numpy as np
import pytest
from parameterized import parameterized
from PIL import Image, ImageDraw

import streamlit as st
from streamlit.elements.image import _as_authored, _is_image_list
from streamlit.elements.lib.image_utils import (
    AtomicImage,
    _image_may_have_alpha_channel,
    _np_array_to_bytes,
    _pil_to_bytes,
    image_to_url,
    marshall_images,
)
from streamlit.elements.lib.layout_utils import LayoutConfig
from streamlit.errors import (
    StreamlitAPIException,
    StreamlitValueError,
)
from streamlit.proto.Image_pb2 import ImageList as ImageListProto
from streamlit.runtime.memory_media_file_storage import (
    _calculate_file_id,
    get_extension_for_mimetype,
)
from streamlit.web.server.server import MEDIA_ENDPOINT
from tests.delta_generator_test_case import DeltaGeneratorTestCase


def create_image(size, format="RGB", add_alpha=True):
    step = 1
    half = size / 2
    # Create a new image
    image = Image.new("RGB", (size, size))
    d = ImageDraw.Draw(image)
    # Draw a red square
    d.rectangle(
        [(step, step), (half - step, half - step)], fill="red", outline=None, width=0
    )
    # Draw a green circle.  In PIL, green is 00800, lime is 00ff00
    d.ellipse(
        [(half + step, step), (size - step, half - step)],
        fill="lime",
        outline=None,
        width=0,
    )
    # Draw a blue triangle
    d.polygon(
        [(half / 2, half + step), (half - step, size - step), (step, size - step)],
        fill="blue",
        outline=None,
    )
    if add_alpha:
        # Creating a pie slice shaped 'mask' ie an alpha channel.
        alpha = Image.new("L", image.size, "white")
        d = ImageDraw.Draw(alpha)
        d.pieslice(
            [(step * 3, step * 3), (size - step, size - step)],
            0,
            90,
            fill="black",
            outline=None,
            width=0,
        )
        image.putalpha(alpha)

    if format == "BGR":
        # Grab the indices of channel in last dimension
        np_image = np.array(image)
        # Swap the channels to convert from RGB to BGR:
        return np_image[..., ["BGR".index(s) for s in "RGB"]]

    return image


def create_gif(size):
    # Create grayscale image.
    im = Image.new("L", (size, size), "white")

    images = []

    # Make ten frames with the circle of a random size and location
    random.seed(0)
    for _ in range(10):
        frame = im.copy()
        draw = ImageDraw.Draw(frame)
        pos = (random.randrange(0, size), random.randrange(0, size))
        circle_size = random.randrange(10, int(size / 2))
        draw.ellipse([pos, tuple(p + circle_size for p in pos)], "black")
        images.append(frame.copy())

    # Save the frames as an animated GIF
    data = io.BytesIO()
    images[0].save(
        data,
        format="GIF",
        save_all=True,
        append_images=images[1:],
        duration=100,
        loop=0,
    )

    return data.getvalue()


IMAGES = {
    "img_32_32_3_rgb": {
        "pil": create_image(32, "RGB", add_alpha=False),
        "np": np.array(create_image(32, "RGB", add_alpha=False)),
    },
    "img_32_32_3_rgba": {
        "pil": create_image(32, "RGBA"),
        "np": np.array(create_image(32, "RGBA")),
    },
    "img_32_32_3_bgr": {
        "pil": create_image(32, "BGR"),
        "np": np.array(create_image(32, "BGR")),
    },
    "img_64_64_rgb": {
        "pil": Image.new("RGB", (64, 64), color="red"),
        "np": np.array(Image.new("RGB", (64, 64), color="red")),
    },
    "gif_64_64": {
        "gif": create_gif(64),
    },
}


class ImageProtoTest(DeltaGeneratorTestCase):
    """Test streamlit.image."""

    @parameterized.expand(
        [
            (IMAGES["img_32_32_3_rgb"]["np"], "png"),
            (IMAGES["img_32_32_3_bgr"]["np"], "png"),
            (IMAGES["img_64_64_rgb"]["np"], "jpeg"),
            (IMAGES["img_32_32_3_rgba"]["np"], "jpeg"),
            (IMAGES["gif_64_64"]["gif"], "gif"),
        ]
    )
    def test_marshall_images(self, data_in: AtomicImage, format: str):
        """Test streamlit.elements.lib.image_utils.marshall_images.
        Need to test the following:
        - if list
        - if not list (is rgb vs is bgr)
        - if captions is not list but image is
        - if captions length doesn't match image length
        - if the caption is set.
        - PIL Images
        - Numpy Arrays
        - Url
        - Path
        - Bytes
        """
        mimetype = f"image/{format}"
        if isinstance(data_in, bytes):
            file_id = _calculate_file_id(data_in, mimetype=mimetype)
        else:
            file_id = _calculate_file_id(
                _np_array_to_bytes(data_in, output_format=format),
                mimetype=mimetype,
            )

        st.image(data_in, output_format=format)
        imglist = self.get_delta_from_queue().new_element.imgs
        assert len(imglist.imgs) == 1
        assert imglist.imgs[0].url.startswith(MEDIA_ENDPOINT)
        assert imglist.imgs[0].url.endswith(get_extension_for_mimetype(mimetype))
        assert file_id in imglist.imgs[0].url

    @parameterized.expand(
        [
            (IMAGES["img_32_32_3_rgb"]["np"], ".jpg"),
            (IMAGES["img_32_32_3_bgr"]["np"], ".jpg"),
            (IMAGES["img_64_64_rgb"]["np"], ".jpg"),
            (IMAGES["img_32_32_3_rgba"]["np"], ".png"),
            (IMAGES["img_32_32_3_rgb"]["pil"], ".jpg"),
            (IMAGES["img_32_32_3_bgr"]["pil"], ".jpg"),
            (IMAGES["img_64_64_rgb"]["pil"], ".jpg"),
            (IMAGES["img_32_32_3_rgba"]["pil"], ".png"),
            (IMAGES["gif_64_64"]["gif"], ".gif"),
        ]
    )
    def test_marshall_images_with_auto_output_format(
        self, data_in: AtomicImage, expected_extension: str
    ):
        """Test streamlit.elements.lib.image_utils.marshall_images.
        with auto output_format
        """

        st.image(data_in, output_format="auto")
        imglist = self.get_delta_from_queue().new_element.imgs
        assert len(imglist.imgs) == 1
        assert imglist.imgs[0].url.endswith(expected_extension)

    @parameterized.expand(
        [
            (IMAGES["img_32_32_3_rgb"]["np"], "/media/"),
            (IMAGES["gif_64_64"]["gif"], "/media/"),
            ("https://streamlit.io/test.png", "https://streamlit.io/test.png"),
            ("https://streamlit.io/test.svg", "https://streamlit.io/test.svg"),
            (
                "<svg fake></svg>",
                "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciICBmYWtlPjwvc3ZnPg==",
            ),
        ]
    )
    def test_image_to_url_prefix(self, img, expected_prefix):
        url = image_to_url(
            img,
            layout_config=LayoutConfig(width="stretch"),
            clamp=False,
            channels="RGB",
            output_format="JPEG",
            image_id="blah",
        )
        assert url.startswith(expected_prefix)

    @parameterized.expand(
        [
            (IMAGES["img_32_32_3_rgb"]["np"], ".jpg"),
            (IMAGES["gif_64_64"]["gif"], ".gif"),
            ("https://streamlit.io/test.png", ".png"),
            ("https://streamlit.io/test.svg", ".svg"),
        ]
    )
    def test_image_to_url_suffix(self, img, expected_suffix):
        url = image_to_url(
            img,
            layout_config=LayoutConfig(width="stretch"),
            clamp=False,
            channels="RGB",
            output_format="auto",
            image_id="blah",
        )
        assert url.endswith(expected_suffix)

    @parameterized.expand(
        [
            ("foo.png", "image/png", False),
            (Path("foo.png"), "image/png", False),
            ("path/to/foo.jpg", "image/jpeg", False),
            (Path("path/to/foo.jpg"), "image/jpeg", False),
            ("path/to/foo.gif", "image/gif", False),
            (Path("path/to/foo.gif"), "image/gif", False),
            ("foo.unknown_extension", "application/octet-stream", False),
            (Path("foo.unknown_extension"), "application/octet-stream", False),
            ("foo", "application/octet-stream", False),
            (Path("foo"), "application/octet-stream", False),
            ("https://foo.png", "image/png", True),
            ("https://foo.gif", "image/gif", True),
        ]
    )
    def test_image_to_url_adds_filenames_to_media_file_mgr(
        self, input_string: str | Path, expected_mimetype: str, is_url: bool
    ):
        """if `image_to_url` is unable to open an image passed by name, it
        still passes the filename to MediaFileManager. (MediaFileManager may have a
        storage backend that's able to open the file, so it's up to the manager -
        and not image_to_url - to throw an error.)
        """
        # Mock out save_media_data to avoid polluting the cache for later tests
        with (
            mock.patch(
                "streamlit.runtime.media_file_manager.MediaFileManager.add"
            ) as mock_mfm_add,
            mock.patch("streamlit.runtime.caching.save_media_data"),
        ):
            mock_mfm_add.return_value = "https://mockoutputurl.com"

            result = image_to_url(
                input_string,
                layout_config=LayoutConfig(width="stretch"),
                clamp=False,
                channels="RGB",
                output_format="auto",
                image_id="mock_image_id",
            )

            if is_url:
                # URLs should be returned as-is, and should not result in a call to
                # MediaFileManager.add
                assert input_string == result
                mock_mfm_add.assert_not_called()
            else:
                # Other strings and Path objects should be passed to MediaFileManager.add
                assert result == "https://mockoutputurl.com"
                expected_input = (
                    str(input_string)
                    if isinstance(input_string, Path)
                    else input_string
                )
                mock_mfm_add.assert_called_once_with(
                    expected_input, expected_mimetype, "mock_image_id"
                )

    @parameterized.expand(
        [
            (
                "<svg fake></svg>",
                "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciICBmYWtlPjwvc3ZnPg==",
            ),
            (
                "<svg\nfake></svg>",
                "data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIApmYWtlPjwvc3ZnPg==",
            ),
            (
                "\n<svg fake></svg>",
                "data:image/svg+xml;base64,CjxzdmcgeG1sbnM9Imh0dHA6Ly93d3cudzMub3JnLzIwMDAvc3ZnIiAgZmFrZT48L3N2Zz4=",
            ),
            (
                '<?xml version="1.0" encoding="UTF-8" standalone="no"?>\n<!-- Created with Inkscape (http://www.inkscape.org/) -->\n\n<svg\n fake></svg>',
                "data:image/svg+xml;base64,PD94bWwgdmVyc2lvbj0iMS4wIiBlbmNvZGluZz0iVVRGLTgiIHN0YW5kYWxvbmU9Im5vIj8+CjwhLS0gQ3JlYXRlZCB3aXRoIElua3NjYXBlIChodHRwOi8vd3d3Lmlua3NjYXBlLm9yZy8pIC0tPgoKPHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIAogZmFrZT48L3N2Zz4=",
            ),
            (
                '<?xml version="1.0" encoding="utf-8"?><!-- Generator: Adobe Illustrator 17.1.0, SVG Export Plug-In . SVG Version: 6.00 Build 0)  --><!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd"><svg fake></svg>',
                "data:image/svg+xml;base64,PD94bWwgdmVyc2lvbj0iMS4wIiBlbmNvZGluZz0idXRmLTgiPz48IS0tIEdlbmVyYXRvcjogQWRvYmUgSWxsdXN0cmF0b3IgMTcuMS4wLCBTVkcgRXhwb3J0IFBsdWctSW4gLiBTVkcgVmVyc2lvbjogNi4wMCBCdWlsZCAwKSAgLS0+PCFET0NUWVBFIHN2ZyBQVUJMSUMgIi0vL1czQy8vRFREIFNWRyAxLjEvL0VOIiAiaHR0cDovL3d3dy53My5vcmcvR3JhcGhpY3MvU1ZHLzEuMS9EVEQvc3ZnMTEuZHRkIj48c3ZnIHhtbG5zPSJodHRwOi8vd3d3LnczLm9yZy8yMDAwL3N2ZyIgIGZha2U+PC9zdmc+",
            ),
            (
                '\n<?xml version="1.0" encoding="utf-8"?>\n<!-- Generator: Adobe Illustrator 17.1.0, SVG Export Plug-In . SVG Version: 6.00 Build 0)  -->\n<!DOCTYPE svg PUBLIC "-//W3C//DTD SVG 1.1//EN" "http://www.w3.org/Graphics/SVG/1.1/DTD/svg11.dtd">\n<svg fake></svg>',
                "data:image/svg+xml;base64,Cjw/eG1sIHZlcnNpb249IjEuMCIgZW5jb2Rpbmc9InV0Zi04Ij8+CjwhLS0gR2VuZXJhdG9yOiBBZG9iZSBJbGx1c3RyYXRvciAxNy4xLjAsIFNWRyBFeHBvcnQgUGx1Zy1JbiAuIFNWRyBWZXJzaW9uOiA2LjAwIEJ1aWxkIDApICAtLT4KPCFET0NUWVBFIHN2ZyBQVUJMSUMgIi0vL1czQy8vRFREIFNWRyAxLjEvL0VOIiAiaHR0cDovL3d3dy53My5vcmcvR3JhcGhpY3MvU1ZHLzEuMS9EVEQvc3ZnMTEuZHRkIj4KPHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciICBmYWtlPjwvc3ZnPg==",
            ),
        ]
    )
    def test_marshall_svg(self, image_markup: str, expected_prefix: str):
        image_list_proto = ImageListProto()
        marshall_images(
            None,
            image_markup,
            None,
            0,
            image_list_proto,
            False,
        )

        img = image_list_proto.imgs[0]
        assert img.url.startswith(expected_prefix)

    def test_BytesIO_to_bytes(self):
        """Test streamlit.image.BytesIO_to_bytes."""

    def test_verify_np_shape(self):
        """Test streamlit.image.verify_np_shape.
        Need to test the following:
        - check shape not (2, 3)
        - check shape 3 but dims 1, 3, 4
        - if only one channel convert to just 2 dimensions.
        """
        with pytest.raises(StreamlitValueError) as shape_exc:
            st.image(np.ndarray(shape=1))
        assert "2D or 3D" in str(shape_exc.value)

        with pytest.raises(StreamlitAPIException) as shape2_exc:
            st.image(np.ndarray(shape=(1, 2, 2)))
        assert (
            str(shape2_exc.value)
            == "Channel can only be 1, 3, or 4 got 2. Shape is (1, 2, 2)"
        )

    def test_clip_image(self):
        """Test streamlit.image.clip_image.
        Need to test the following:
        - float
        - int
        - float with clipping
        - int  with clipping
        """

    @parameterized.expand([("P", True), ("RGBA", True), ("LA", True), ("RGB", False)])
    def test_image_may_have_alpha_channel(self, format: str, expected_alpha: bool):
        img = Image.new(format, (1, 1))
        assert _image_may_have_alpha_channel(img) == expected_alpha

    def test_st_image_PIL_image(self):
        """Test st.image with PIL image."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, caption="some caption", width=100, output_format="PNG")

        el = self.get_delta_from_queue().new_element
        assert el.width_config.pixel_width == 100
        assert el.imgs.imgs[0].caption == "some caption"

        # locate resultant file in the file manager and check its metadata.
        file_id = _calculate_file_id(_pil_to_bytes(img, format="PNG"), "image/png")
        media_file = self.media_file_storage.get_file(file_id)
        assert media_file is not None
        assert media_file.mimetype == "image/png"
        assert self.media_file_storage.get_url(file_id) == el.imgs.imgs[0].url

    def test_st_image_PIL_array(self):
        """Test st.image with a PIL array."""
        imgs = [
            Image.new("RGB", (64, 64), color="red"),
            Image.new("RGB", (64, 64), color="blue"),
            Image.new("RGB", (64, 64), color="green"),
        ]

        st.image(
            imgs,
            caption=["some caption"] * 3,
            width="stretch",
            clamp=True,
            output_format="PNG",
        )

        el = self.get_delta_from_queue().new_element
        assert el.width_config.use_stretch

        # locate resultant file in the file manager and check its metadata.
        for idx in range(len(imgs)):
            file_id = _calculate_file_id(
                _pil_to_bytes(imgs[idx], format="PNG"), "image/png"
            )
            assert el.imgs.imgs[idx].caption == "some caption"
            media_file = self.media_file_storage.get_file(file_id)
            assert media_file is not None
            assert media_file.mimetype == "image/png"
            assert self.media_file_storage.get_url(file_id) == el.imgs.imgs[idx].url

    def test_st_image_with_single_url(self):
        """Test st.image with single url."""
        url = "http://server/fake0.jpg"

        st.image(url, caption="some caption", width=300)

        el = self.get_delta_from_queue().new_element
        assert el.width_config.pixel_width == 300
        assert el.imgs.imgs[0].caption == "some caption"
        assert el.imgs.imgs[0].url == url

    def test_st_image_with_list_of_urls(self):
        """Test st.image with list of urls."""
        urls = [
            "http://server/fake0.jpg",
            "http://server/fake1.png",
            "http://server/fake2.gif",
        ]
        st.image(urls, caption=["some caption"] * 3, width=300)

        el = self.get_delta_from_queue().new_element
        assert el.width_config.pixel_width == 300
        for idx, url in enumerate(urls):
            assert el.imgs.imgs[idx].caption == "some caption"
            assert el.imgs.imgs[idx].url == url

    def test_st_image_default_width(self):
        """Test st.image without specifying a use_container_width."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img)

        el = self.get_delta_from_queue().new_element
        assert el.width_config.use_content

    def test_st_image_use_container_width_true(self):
        """Test st.image with use_container_width=True."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, use_container_width=True)

        el = self.get_delta_from_queue().new_element
        assert el.width_config.use_stretch

    def test_st_image_use_container_width_false(self):
        """Test st.image with use_container_width=False."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, use_container_width=False)

        el = self.get_delta_from_queue().new_element
        assert el.width_config.use_content

    def test_st_image_use_container_width_true_and_given_width(self):
        """Test st.image with use_container_width=True and a given width."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, width=100, use_container_width=True)

        el = self.get_delta_from_queue().new_element
        assert el.width_config.use_stretch

    def test_st_image_use_container_width_false_and_given_width(self):
        """Test st.image with use_container_width=False and a given width."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, width=100, use_container_width=False)

        el = self.get_delta_from_queue().new_element
        assert el.width_config.pixel_width == 100

    @parameterized.expand(
        [
            (True,),
            (False,),
            ("always",),
            ("auto",),
            ("never",),
            ("foo",),
            (1,),
        ]
    )
    @mock.patch("streamlit.elements.image.show_deprecation_warning")
    def test_st_image_use_column_width_is_ignored_noop(
        self, use_column_width: object, show_warning_mock: mock.Mock
    ) -> None:
        """use_column_width is accepted, warned about, and does not change width."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, use_column_width=use_column_width)

        show_warning_mock.assert_called_once()
        warning_message = show_warning_mock.call_args.args[0]
        assert "use_column_width" in warning_message
        assert "no effect" in warning_message
        assert "stretch" in warning_message
        assert "content" in warning_message
        assert show_warning_mock.call_args.kwargs.get("show_in_browser", True) is True
        assert show_warning_mock.call_args.kwargs.get("show_once", False) is False

        el = self.get_delta_from_queue().new_element
        assert el.width_config.use_content

    @mock.patch("streamlit.elements.image.show_deprecation_warning")
    def test_st_image_use_column_width_does_not_override_width(
        self, show_warning_mock: mock.Mock
    ) -> None:
        """width remains authoritative when use_column_width is also passed."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, width=100, use_column_width=True)

        show_warning_mock.assert_called_once()
        el = self.get_delta_from_queue().new_element
        assert el.width_config.pixel_width == 100

    @mock.patch("streamlit.elements.image.show_deprecation_warning")
    def test_st_image_use_container_width_remains_authoritative(
        self, show_warning_mock: mock.Mock
    ) -> None:
        """use_container_width still maps width when use_column_width is ignored."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, use_container_width=True, use_column_width=True)

        assert show_warning_mock.call_count == 2
        el = self.get_delta_from_queue().new_element
        assert el.width_config.use_stretch

    @mock.patch("streamlit.elements.image.show_deprecation_warning")
    def test_st_image_omits_use_column_width_warning_when_unset(
        self, show_warning_mock: mock.Mock
    ) -> None:
        """Omitting use_column_width does not emit its deprecation warning."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img)

        show_warning_mock.assert_not_called()

    def test_st_image_unknown_keyword_still_raises(self) -> None:
        """Other unexpected keywords still raise TypeError."""
        img = Image.new("RGB", (64, 64), color="red")

        with pytest.raises(TypeError, match="unexpected keyword argument"):
            st.image(img, not_a_real_param=True)

    def test_st_image_width_stretch(self):
        """Test st.image with width='stretch'."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, width="stretch")

        el = self.get_delta_from_queue().new_element
        assert el.width_config.use_stretch

    def test_st_image_width_content(self):
        """Test st.image with width='content'."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, width="content")

        el = self.get_delta_from_queue().new_element
        assert el.width_config.use_content

    @parameterized.expand(
        [
            (
                "invalid",
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
            (
                "",
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
            (
                0,
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
            (
                -1,
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
            (
                None,
                "Width must be either a positive integer (pixels), 'stretch', or 'content'.",
            ),
        ]
    )
    def test_st_image_invalid_width(self, invalid_width, expected_error_message):
        """Test st.image with invalid width values."""
        img = Image.new("RGB", (64, 64), color="red")

        with pytest.raises(StreamlitAPIException) as exc_info:
            st.image(img, width=invalid_width)

        assert expected_error_message in str(exc_info.value)

    def test_st_image_with_link(self):
        """Test st.image with a valid link parameter."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, link="https://streamlit.io")

        el = self.get_delta_from_queue().new_element
        assert el.imgs.link == "https://streamlit.io"

    def test_st_image_with_http_link(self):
        """Test st.image with an http link."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, link="http://example.com")

        el = self.get_delta_from_queue().new_element
        assert el.imgs.link == "http://example.com"

    def test_st_image_without_link(self):
        """Test st.image without a link parameter."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img)

        el = self.get_delta_from_queue().new_element
        assert el.imgs.link == ""

    def test_st_image_with_empty_string_link(self):
        """Test st.image with link='' is treated the same as link=None."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, link="")

        el = self.get_delta_from_queue().new_element
        assert el.imgs.link == ""

    def test_st_image_with_relative_link(self):
        """Test st.image with a relative link."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, link="/my_page")

        el = self.get_delta_from_queue().new_element
        assert el.imgs.link == "/my_page"

    def test_st_image_with_link_no_scheme(self):
        """Test st.image with a link without scheme."""
        img = Image.new("RGB", (64, 64), color="red")

        st.image(img, link="example.com/path")

        el = self.get_delta_from_queue().new_element
        assert el.imgs.link == "example.com/path"

    def test_st_image_link_with_multiple_images(self):
        """Test st.image with link and multiple images raises an error."""
        imgs = [
            Image.new("RGB", (64, 64), color="red"),
            Image.new("RGB", (64, 64), color="blue"),
        ]

        with pytest.raises(StreamlitAPIException) as exc_info:
            st.image(imgs, link="https://streamlit.io")

        assert "single image" in str(exc_info.value)
        assert "2 images" in str(exc_info.value)

    def test_st_image_alt_distinguishes_omitted_empty_and_whitespace(
        self,
    ) -> None:
        """Non-empty alt is stored; omitted/None/whitespace leave it unset; "" is decorative."""
        url = "http://server/fake0.jpg"

        st.image(url, alt="Sunrise over a mountain ridge")
        el = self.get_delta_from_queue().new_element.imgs.imgs[0]
        assert el.HasField("alt")
        assert el.alt == "Sunrise over a mountain ridge"

        st.image(url)
        assert not self.get_delta_from_queue().new_element.imgs.imgs[0].HasField("alt")

        st.image(url, alt=None)
        assert not self.get_delta_from_queue().new_element.imgs.imgs[0].HasField("alt")

        st.image(url, alt="")
        el = self.get_delta_from_queue().new_element.imgs.imgs[0]
        assert el.HasField("alt")
        assert el.alt == ""

        st.image(url, alt="  ")
        assert not self.get_delta_from_queue().new_element.imgs.imgs[0].HasField("alt")

    def test_st_image_alt_coerces_non_string_values_and_rejects_scalar_with_many_images(
        self,
    ) -> None:
        """Non-string scalars and bytes are coerced via to_str (spec value table)."""
        url = "http://server/fake0.jpg"

        st.image(url, alt=42)
        el = self.get_delta_from_queue().new_element.imgs.imgs[0]
        assert el.HasField("alt")
        assert el.alt == "42"

        st.image(url, alt=b"photo")
        el = self.get_delta_from_queue().new_element.imgs.imgs[0]
        assert el.HasField("alt")
        assert el.alt == "b'photo'"

        urls = ["http://server/a.jpg", "http://server/b.jpg"]
        st.image(urls, alt=np.array(["Cat", "Dog"]))
        imgs = self.get_delta_from_queue().new_element.imgs.imgs
        assert imgs[0].alt == "Cat"
        assert imgs[1].alt == "Dog"

        with pytest.raises(StreamlitAPIException) as exc_info:
            st.image(urls, alt=42)
        assert "single" in str(exc_info.value).lower()

    def test_st_image_alt_strips_whitespace(self) -> None:
        """Leading and trailing whitespace is stripped from alt."""
        st.image("http://server/fake0.jpg", alt="  Sunrise  ")
        el = self.get_delta_from_queue().new_element.imgs.imgs[0]
        assert el.HasField("alt")
        assert el.alt == "Sunrise"

    def test_st_image_alt_list_pairs_with_images(self) -> None:
        """A sequence of alt values pairs positionally with multiple images."""
        urls = ["http://server/a.jpg", "http://server/b.jpg"]
        st.image(urls, alt=["Cat", None])
        imgs = self.get_delta_from_queue().new_element.imgs.imgs
        assert imgs[0].alt == "Cat"
        assert not imgs[1].HasField("alt")

        st.image(urls, alt=["", "Dog"])
        imgs = self.get_delta_from_queue().new_element.imgs.imgs
        assert imgs[0].HasField("alt")
        assert imgs[0].alt == ""
        assert imgs[1].alt == "Dog"

    def test_st_image_alt_length_mismatch_raises(self) -> None:
        """Alt list length must match image count; single string with many images fails."""
        urls = ["http://server/a.jpg", "http://server/b.jpg"]

        with pytest.raises(StreamlitAPIException) as exc_info:
            st.image(urls, alt=["only one"])
        assert "alt" in str(exc_info.value).lower()

        with pytest.raises(StreamlitAPIException) as exc_info:
            st.image(urls, alt="single string")
        assert "single" in str(exc_info.value).lower()

    def test_st_image_alt_with_set_of_images_raises(self) -> None:
        """Sequence-valued alt cannot pair with a set of images."""
        with pytest.raises(StreamlitAPIException) as exc_info:
            st.image({"http://server/a.jpg", "http://server/b.jpg"}, alt=["a", "b"])
        assert "set" in str(exc_info.value).lower()

    def test_st_image_alt_preserves_adversarial_plain_text(self) -> None:
        """Quotes, brackets, and script-like text stay literal on the proto."""
        adversarial = 'Say "hi" <b>bold</b> <script>alert(1)</script>'
        st.image("http://server/fake0.jpg", alt=adversarial)
        el = self.get_delta_from_queue().new_element.imgs.imgs[0]
        assert el.HasField("alt")
        assert el.alt == adversarial


@pytest.mark.parametrize(
    "static_url",
    [
        "/app/static/my_image.png",
        "/app/static/images/subdir/my_image.png",
    ],
    ids=["simple", "subdirectory"],
)
def test_image_to_url_with_relative_static_url(static_url: str) -> None:
    """Test that image_to_url passes through relative static URLs unchanged."""
    result = image_to_url(
        static_url,
        layout_config=LayoutConfig(width="stretch"),
        clamp=False,
        channels="RGB",
        output_format="auto",
        image_id="test",
    )
    assert result == static_url


@pytest.mark.parametrize(
    ("image", "expected"),
    [
        pytest.param(["http://example.com/a.jpg"], True, id="list"),
        pytest.param(("http://example.com/a.jpg",), True, id="tuple"),
        pytest.param({"http://example.com/a.jpg"}, True, id="set"),
        pytest.param(np.zeros((2, 4, 4, 3), dtype=np.uint8), True, id="4d-ndarray"),
        pytest.param("http://example.com/a.jpg", False, id="single-url"),
        pytest.param(np.zeros((4, 4, 3), dtype=np.uint8), False, id="3d-ndarray"),
    ],
)
def test_is_image_list(image: object, expected: bool) -> None:
    """``_is_image_list`` matches collections and 4D numpy batches, not single images."""
    assert _is_image_list(image) is expected


@pytest.mark.parametrize(
    ("values", "several", "expected"),
    [
        pytest.param(["a", None], True, ["a", None], id="several-with-value"),
        pytest.param([""], True, [""], id="several-keeps-empty-string"),
        pytest.param([None, None], True, None, id="several-all-none-dropped"),
        pytest.param([], True, None, id="several-empty-dropped"),
        pytest.param(["a"], False, "a", id="single-value"),
        pytest.param([""], False, "", id="single-empty-string"),
        pytest.param([], False, None, id="single-empty"),
    ],
)
def test_as_authored(values: list[object], several: bool, expected: object) -> None:
    """``_as_authored`` preserves lists for multi-image calls and drops all-None lists."""
    assert _as_authored(values, several) == expected
