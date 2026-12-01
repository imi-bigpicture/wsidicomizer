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

"""Tests of encoding images by the criteria they match."""

from collections.abc import Mapping
from pathlib import Path

import numpy as np
import pytest
import tifffile
from PIL import Image
from pydicom.uid import JPEG2000, UID, JPEG2000Lossless, JPEGBaseline8Bit
from wsidicom import WsiDicom
from wsidicom.codec import Jpeg2kSettings, JpegSettings, Settings, Transcoding
from wsidicom.instance import ImageCriteria, ImageData
from wsidicom.metadata import ImageType
from wsidicom.options import TranscodingMode

from wsidicomizer.sources.openslide_like.openslide_like_source import (
    OpenSlideLikeAssociatedImageType,
)
from wsidicomizer.sources.tiffslide import TiffSlideSource
from wsidicomizer.wsidicomizer import SourceIdentifier, WsiDicomizer


@pytest.mark.unittest
class TestEncodingByCriteria:
    @staticmethod
    def write_slide(folder: Path, dtype: type) -> Path:
        """Write a grayscale tiled TIFF that states its pixel spacing."""
        path = folder.joinpath("slide.tiff")
        gradient = np.linspace(0, np.iinfo(dtype).max, 512).astype(dtype)
        tifffile.imwrite(
            path,
            np.tile(gradient, (512, 1)),
            tile=(256, 256),
            photometric="minisblack",
            resolution=(20000, 20000),
            resolutionunit="CENTIMETER",
        )
        return path

    @staticmethod
    def add_color_label(monkeypatch: pytest.MonkeyPatch) -> None:
        """Have the tiffslide source give an RGB label, as a tiff holds none."""
        label = Image.new("RGB", (64, 64), (200, 30, 30))
        monkeypatch.setattr(
            TiffSlideSource,
            "_get_associated_image",
            lambda source, image_type: (
                label if image_type == OpenSlideLikeAssociatedImageType.LABEL else None
            ),
        )

    @staticmethod
    def format_of(image_data: ImageData) -> tuple[UID, int]:
        """Return the transfer syntax and bits of image data."""
        return image_data.transfer_syntax, image_data.bits

    @classmethod
    def convert(
        cls,
        slide: Path,
        output: Path,
        encoding: Mapping[ImageCriteria, Settings],
    ) -> None:
        """Convert a tiff with an encoding."""
        WsiDicomizer.convert(
            slide,
            output,
            encoding=encoding,
            preferred_source=SourceIdentifier.TIFFSLIDE,
        )

    @pytest.mark.parametrize(
        ["dtype", "expected"],
        [
            (np.uint8, (JPEGBaseline8Bit, 8)),
            (np.uint16, (JPEG2000Lossless, 16)),
        ],
    )
    def test_slide_is_encoded_by_the_criteria_it_matches(
        self, tmp_path: Path, dtype: type, expected: tuple[UID, int]
    ):
        # Arrange
        slide = self.write_slide(tmp_path, dtype)
        output = tmp_path.joinpath("output")
        encoding = {
            ImageCriteria(bits=8): JpegSettings(),
            ImageCriteria(bits=16): Jpeg2kSettings(levels=0),
        }

        # Act
        self.convert(slide, output, encoding)

        # Assert
        with WsiDicom.open(output) as wsi:
            image_data = wsi.pyramids[0].base_level.default_instance.image_data
            assert self.format_of(image_data) == expected

    def test_label_is_encoded_by_the_criteria_of_labels(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        # Arrange
        self.add_color_label(monkeypatch)
        slide = self.write_slide(tmp_path, np.uint16)
        output = tmp_path.joinpath("output")
        encoding = {
            ImageCriteria(image_type=ImageType.VOLUME): Jpeg2kSettings(levels=0),
            ImageCriteria(image_type=ImageType.LABEL): Jpeg2kSettings(),
        }

        # Act
        self.convert(slide, output, encoding)

        # Assert
        with WsiDicom.open(output) as wsi:
            volume = wsi.pyramids[0].base_level.default_instance.image_data
            assert wsi.labels is not None
            label = wsi.labels[0].default_instance.image_data
            assert self.format_of(volume) == (JPEG2000Lossless, 16)
            assert self.format_of(label) == (JPEG2000, 8)

    def test_images_matching_no_criteria_get_the_default(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        # Arrange
        self.add_color_label(monkeypatch)
        slide = self.write_slide(tmp_path, np.uint16)
        output = tmp_path.joinpath("output")
        encoding = {ImageCriteria(image_type=ImageType.OVERVIEW): Jpeg2kSettings()}

        # Act
        self.convert(slide, output, encoding)

        # Assert
        with WsiDicom.open(output) as wsi:
            volume = wsi.pyramids[0].base_level.default_instance.image_data
            assert wsi.labels is not None
            label = wsi.labels[0].default_instance.image_data
            assert self.format_of(volume) == (JPEG2000, 16)
            assert self.format_of(label) == (JPEGBaseline8Bit, 8)

    @pytest.mark.parametrize(
        ["mode", "expected"],
        [
            ("L", (JPEGBaseline8Bit, 8)),
            ("I;16", (JPEG2000, 16)),
        ],
    )
    def test_grayscale_label_is_converted_with_one_sample_per_pixel(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        mode: str,
        expected: tuple[UID, int],
    ):
        # Arrange
        label = Image.new(mode, (64, 64), 128)
        monkeypatch.setattr(
            TiffSlideSource,
            "_get_associated_image",
            lambda source, image_type: (
                label if image_type == OpenSlideLikeAssociatedImageType.LABEL else None
            ),
        )
        slide = self.write_slide(tmp_path, np.uint8)
        output = tmp_path.joinpath("output")

        # Act
        WsiDicomizer.convert(
            slide,
            output,
            preferred_source=SourceIdentifier.TIFFSLIDE,
        )

        # Assert
        with WsiDicom.open(output) as wsi:
            assert wsi.labels is not None
            label_data = wsi.labels[0].default_instance.image_data
            assert self.format_of(label_data) == expected
            assert label_data.samples_per_pixel == 1
            assert label_data.photometric_interpretation == "MONOCHROME2"

    @pytest.mark.parametrize(
        ["encoding", "message"],
        [
            ({ImageCriteria(): JpegSettings()}, "does not match the slide"),
            (
                {ImageCriteria(image_type=ImageType.LABEL): Jpeg2kSettings(bits=16)},
                "does not match the label",
            ),
        ],
    )
    def test_matched_encoding_that_can_not_encode_the_image_raises(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        encoding: Mapping[ImageCriteria, Settings],
        message: str,
    ):
        # Arrange
        self.add_color_label(monkeypatch)
        slide = self.write_slide(tmp_path, np.uint16)

        # Act & Assert
        with pytest.raises(ValueError, match=message):
            self.convert(slide, tmp_path.joinpath("output"), encoding)

    @pytest.mark.integrationtest
    @pytest.mark.parametrize(
        ["file_format", "file"],
        [("svs", "CMU-1-JP2K-33005/CMU-1-JP2K-33005.svs")],
        scope="module",
    )
    @pytest.mark.parametrize(
        ["encoding", "expected"],
        [
            # a passed through slide that no criteria match is copied
            ({ImageCriteria(image_type=ImageType.LABEL): Jpeg2kSettings()}, JPEG2000),
            # the mode of a Transcoding applies
            (Transcoding(JpegSettings(), TranscodingMode.ALWAYS), JPEGBaseline8Bit),
            (
                {
                    ImageCriteria(): Transcoding(
                        JpegSettings(), TranscodingMode.WHEN_REQUIRED
                    )
                },
                JPEG2000,
            ),
        ],
    )
    def test_which_images_of_a_slide_are_transcoded(
        self,
        wsi_file: Path,
        tmp_path: Path,
        encoding: Transcoding | Mapping[ImageCriteria, Settings | Transcoding],
        expected: UID,
    ):
        # Arrange
        output = tmp_path.joinpath("output")

        # Act
        WsiDicomizer.convert(wsi_file, output, encoding=encoding, include_levels=[-1])

        # Assert
        with WsiDicom.open(output) as wsi:
            image_data = wsi.pyramids[0].levels[-1].default_instance.image_data
            assert image_data.transfer_syntax == expected

    @pytest.mark.integrationtest
    @pytest.mark.parametrize(
        ["file_format", "file"],
        [("svs", "CMU-1-JP2K-33005/CMU-1-JP2K-33005.svs")],
        scope="module",
    )
    @pytest.mark.parametrize(
        ["encoding", "expected"],
        [
            # a slide that no criteria match gets the default
            (
                {ImageCriteria(image_type=ImageType.LABEL): Jpeg2kSettings()},
                JPEGBaseline8Bit,
            ),
            # criteria less precise than the bits are kept before the default
            (
                {ImageCriteria(samples_per_pixel=3): Jpeg2kSettings(levels=0)},
                JPEG2000Lossless,
            ),
            ({ImageCriteria(): Jpeg2kSettings(levels=0)}, JPEG2000Lossless),
            # the mode of a Transcoding is not used
            (
                {
                    ImageCriteria(): Transcoding(
                        JpegSettings(), TranscodingMode.WHEN_REQUIRED
                    )
                },
                JPEGBaseline8Bit,
            ),
            (
                Transcoding(JpegSettings(), TranscodingMode.WHEN_REQUIRED),
                JPEGBaseline8Bit,
            ),
        ],
    )
    def test_forced_transcoding_transcodes_a_passed_through_slide(
        self,
        wsi_file: Path,
        tmp_path: Path,
        encoding: Transcoding | Mapping[ImageCriteria, Settings | Transcoding],
        expected: UID,
    ):
        # Arrange
        output = tmp_path.joinpath("output")

        # Act
        WsiDicomizer.convert(
            wsi_file,
            output,
            encoding=encoding,
            force_transcoding=True,
            include_levels=[-1],
        )

        # Assert
        with WsiDicom.open(output) as wsi:
            image_data = wsi.pyramids[0].levels[-1].default_instance.image_data
            assert image_data.transfer_syntax == expected
