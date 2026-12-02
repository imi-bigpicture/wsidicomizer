#    Copyright 2026 SECTRA AB
#
#    Licensed under the Apache License, Version 2.0 (the "License");
#    you may not use this file except in compliance with the License.
#    You may obtain a copy of the License at
#
#        http://www.apache.org/licenses/LICENSE-2.0
#
#    Unless required by applicable law or agreed to in writing, software
#    distributed under the License is distributed on an "AS IS" BASIS,
#    WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
#    See the License for the specific language governing permissions and
#    limitations under the License.

"""Tests of the label and overview image data of iSyntax slides."""

from io import BytesIO
from typing import Any

import pytest
from PIL import Image
from pydicom.uid import JPEG2000, JPEGBaseline8Bit
from wsidicom.codec import Encoder, Jpeg2kSettings, JpegSettings
from wsidicom.codec.settings import Channels
from wsidicom.geometry import Point
from wsidicom.metadata import ImageType

from wsidicomizer.extras.isyntax.isyntax_image_data import (
    ISyntaxAssociatedImageImageData,
)


@pytest.mark.unittest
class TestISyntaxAssociatedImageImageData:
    @staticmethod
    def jpeg(mode: str, **options: Any) -> bytes:
        """Return a JPEG frame of a single color image."""
        color = 128 if mode == "L" else (200, 30, 30)
        with BytesIO() as buffer:
            Image.new(mode, (32, 16), color).save(buffer, "JPEG", **options)
            return buffer.getvalue()

    @pytest.mark.parametrize(
        ["mode", "options", "samples_per_pixel", "photometric_interpretation"],
        [
            ("L", {}, 1, "MONOCHROME2"),
            ("RGB", {"subsampling": "4:2:0"}, 3, "YBR_FULL_422"),
            ("RGB", {"subsampling": "4:2:2"}, 3, "YBR_FULL_422"),
            ("RGB", {"subsampling": "4:4:4"}, 3, "YBR_FULL_422"),
            ("RGB", {"keep_rgb": True}, 3, "RGB"),
        ],
    )
    def test_copied_frame_is_described_by_its_header(
        self,
        mode: str,
        options: dict[str, Any],
        samples_per_pixel: int,
        photometric_interpretation: str,
    ):
        # Arrange
        frame = self.jpeg(mode, **options)
        encoder = Encoder.create_for_settings(JpegSettings())

        # Act
        image_data = ISyntaxAssociatedImageImageData(frame, encoder, ImageType.LABEL)

        # Assert
        assert image_data.transfer_syntax == JPEGBaseline8Bit
        assert image_data.samples_per_pixel == samples_per_pixel
        assert image_data.photometric_interpretation == photometric_interpretation
        assert image_data.get_encoded_tile(Point(0, 0), 0.0, "1") == frame

    @pytest.mark.parametrize(
        ["mode", "options", "shape", "color"],
        [
            ("L", {}, (16, 32), 128),
            ("RGB", {"subsampling": "4:2:0"}, (16, 32, 3), (200, 30, 30)),
            ("RGB", {"keep_rgb": True}, (16, 32, 3), (200, 30, 30)),
        ],
    )
    def test_frame_is_decoded_in_its_own_color_space(
        self,
        mode: str,
        options: dict[str, Any],
        shape: tuple[int, ...],
        color: int | tuple[int, int, int],
    ):
        # Arrange
        frame = self.jpeg(mode, quality=100, **options)
        encoder = Encoder.create_for_settings(JpegSettings())
        image_data = ISyntaxAssociatedImageImageData(frame, encoder, ImageType.LABEL)

        # Act
        decoded = image_data.get_decoded_tile(Point(0, 0), 0.0, "1")

        # Assert
        assert decoded.shape == shape
        assert decoded[0, 0] == pytest.approx(color, abs=3)

    def test_transcoded_frame_is_described_by_the_encoder(self):
        # Arrange
        frame = self.jpeg("L")
        encoder = Encoder.create_for_settings(
            Jpeg2kSettings(channels=Channels.GRAYSCALE)
        )

        # Act
        image_data = ISyntaxAssociatedImageImageData(
            frame, encoder, ImageType.OVERVIEW, force_transcoding=True
        )

        # Assert
        assert image_data.transfer_syntax == JPEG2000
        assert image_data.samples_per_pixel == 1
        assert image_data.photometric_interpretation == "MONOCHROME2"
        assert image_data.get_encoded_tile(Point(0, 0), 0.0, "1") != frame

    @pytest.mark.parametrize(
        ["mode", "options"],
        [
            ("RGB", {"progressive": True}),
        ],
    )
    def test_frame_that_can_not_be_copied_is_transcoded(
        self, mode: str, options: dict[str, Any]
    ):
        # Arrange
        frame = self.jpeg(mode, **options)
        encoder = Encoder.create_for_settings(JpegSettings())

        # Act
        image_data = ISyntaxAssociatedImageImageData(frame, encoder, ImageType.LABEL)

        # Assert
        assert image_data.transfer_syntax == JPEGBaseline8Bit
        assert image_data.samples_per_pixel == 3
        assert (
            image_data.photometric_interpretation == encoder.photometric_interpretation
        )
        assert image_data.get_encoded_tile(Point(0, 0), 0.0, "1") != frame
