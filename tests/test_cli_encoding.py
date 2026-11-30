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

"""Tests of the encoding chosen when converting with the cli."""

import json
from io import BytesIO
from pathlib import Path

import numpy as np
import pytest
import tifffile
from click.testing import CliRunner, Result
from PIL import Image
from PIL.JpegImagePlugin import JpegImageFile
from pydicom.uid import (
    HTJ2K,
    JPEG2000,
    UID,
    JPEG2000Lossless,
    JPEGBaseline8Bit,
)
from wsidicom import WsiDicom
from wsidicom.codec import Encoder, Jpeg2kSettings, JpegSettings
from wsidicom.codec.settings import (
    Channels,
    HTJpeg2000Settings,
    JpegLosslessSettings,
    JpegLsSettings,
    Settings,
)
from wsidicom.geometry import Point

from wsidicomizer.cli import main
from wsidicomizer.sources.openslide_like.openslide_like_source import (
    OpenSlideLikeAssociatedImageType,
)
from wsidicomizer.sources.tiffslide import TiffSlideSource
from wsidicomizer.wsidicomizer import SourceIdentifier, WsiDicomizer

# pydicom does not name this transfer syntax
JPEGXL = UID("1.2.840.10008.1.2.4.112")


@pytest.mark.unittest
class TestCliEncoding:
    @staticmethod
    def write_slide(path: Path, shape: tuple[int, ...], dtype: type) -> Path:
        """Write a tiled TIFF that states its pixel spacing."""
        gradient = np.linspace(0, np.iinfo(dtype).max, shape[1]).astype(dtype)
        pixels = np.empty(shape, dtype)
        pixels[:] = gradient.reshape((1, -1) + (1,) * (len(shape) - 2))
        tifffile.imwrite(
            path,
            pixels,
            tile=(256, 256),
            photometric="minisblack" if len(shape) == 2 else "rgb",
            resolution=(20000, 20000),
            resolutionunit="CENTIMETER",
        )
        return path

    @staticmethod
    def convert(input_path: Path, output_path: Path, *options: str) -> Result:
        """Convert with the cli, using the tiffslide source."""
        return CliRunner().invoke(
            main,
            [
                "-i",
                str(input_path),
                "-o",
                str(output_path),
                "--source",
                SourceIdentifier.TIFFSLIDE.value,
                *options,
            ],
        )

    @staticmethod
    def base_level_format(path: Path) -> tuple[UID, str, int]:
        """Return transfer syntax, photometric interpretation, and bits."""
        with WsiDicom.open(path) as wsi:
            image_data = wsi.levels.base_level.default_instance.image_data
            return (
                image_data.transfer_syntax,
                image_data.photometric_interpretation,
                image_data.bits,
            )

    @staticmethod
    def base_level_tile(path: Path) -> bytes:
        """Return the first encoded tile of the base level."""
        with WsiDicom.open(path) as wsi:
            image_data = wsi.levels.base_level.default_instance.image_data
            return image_data.get_encoded_tile(
                Point(0, 0), image_data.default_z, image_data.default_path
            )

    @pytest.mark.parametrize(
        ["shape", "dtype", "expected"],
        [
            ((512, 512), np.uint8, (JPEGBaseline8Bit, "MONOCHROME2", 8)),
            ((512, 512), np.uint16, (JPEG2000, "MONOCHROME2", 16)),
            ((512, 512, 3), np.uint8, (JPEGBaseline8Bit, "YBR_FULL_422", 8)),
            ((512, 512, 3), np.uint16, (JPEG2000, "YBR_ICT", 16)),
        ],
    )
    def test_default_encoding_matches_slide(
        self,
        tmp_path: Path,
        shape: tuple[int, ...],
        dtype: type,
        expected: tuple[UID, str, int],
    ):
        # Arrange
        input_path = self.write_slide(tmp_path.joinpath("slide.tiff"), shape, dtype)
        output_path = tmp_path.joinpath("output")

        # Act
        result = self.convert(input_path, output_path)

        # Assert
        assert result.exit_code == 0, result.exception
        assert self.base_level_format(output_path) == expected

    @pytest.mark.parametrize(
        ["shape", "dtype", "encoding_format", "expected"],
        [
            ((512, 512), np.uint8, "jpeg", (JPEGBaseline8Bit, "MONOCHROME2", 8)),
            ((512, 512), np.uint8, "jpeg2000", (JPEG2000, "MONOCHROME2", 8)),
            ((512, 512), np.uint16, "jpeg2000", (JPEG2000, "MONOCHROME2", 16)),
            ((512, 512), np.uint16, "htjpeg2000", (HTJ2K, "MONOCHROME2", 16)),
            ((512, 512), np.uint16, "jpegxl", (JPEGXL, "MONOCHROME2", 16)),
            ((512, 512, 3), np.uint8, "jpeg2000", (JPEG2000, "YBR_ICT", 8)),
            ((512, 512, 3), np.uint16, "jpeg2000", (JPEG2000, "YBR_ICT", 16)),
            ((512, 512, 3), np.uint16, "htjpeg2000", (HTJ2K, "YBR_ICT", 16)),
        ],
    )
    def test_format_encodes_pixel_format_of_slide(
        self,
        tmp_path: Path,
        shape: tuple[int, ...],
        dtype: type,
        encoding_format: str,
        expected: tuple[UID, str, int],
    ):
        # Arrange
        input_path = self.write_slide(tmp_path.joinpath("slide.tiff"), shape, dtype)
        output_path = tmp_path.joinpath("output")

        # Act
        result = self.convert(input_path, output_path, "--format", encoding_format)

        # Assert
        assert result.exit_code == 0, result.exception
        assert self.base_level_format(output_path) == expected

    @pytest.mark.parametrize(
        "options", [["--format", "jpeg"], ["--quality", "90"], ["--optimize"]]
    )
    @pytest.mark.parametrize("shape", [(512, 512), (512, 512, 3)])
    def test_jpeg_on_deeper_slide_gives_error(
        self, tmp_path: Path, shape: tuple[int, ...], options: list[str]
    ):
        # Arrange
        input_path = self.write_slide(tmp_path.joinpath("slide.tiff"), shape, np.uint16)

        # Act
        result = self.convert(input_path, tmp_path.joinpath("output"), *options)

        # Assert
        assert result.exit_code != 0
        assert isinstance(result.exception, ValueError)
        assert "does not match the slide" in str(result.exception)

    @pytest.mark.parametrize(
        "encoding",
        [
            Jpeg2kSettings(bits=8),
            Jpeg2kSettings(channels=Channels.YBR),
            Encoder.create_for_settings(Jpeg2kSettings()),
        ],
    )
    def test_given_encoding_not_matching_slide_gives_error(
        self, tmp_path: Path, encoding: Encoder | Settings
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512), np.uint16
        )

        # Act & Assert
        with pytest.raises(ValueError, match="does not match the slide"):
            WsiDicomizer.convert(
                input_path,
                tmp_path.joinpath("output"),
                encoding=encoding,
                preferred_source=SourceIdentifier.TIFFSLIDE,
            )

    @staticmethod
    def write_deep_slide_with_color_label(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> Path:
        """Write a 16-bit grayscale slide, and have the tiffslide source give it
        an RGB label, as a tiff holds none."""
        label = Image.new("RGB", (64, 64), (200, 30, 30))
        monkeypatch.setattr(
            TiffSlideSource,
            "_get_associated_image",
            lambda source, image_type: (
                label if image_type == OpenSlideLikeAssociatedImageType.LABEL else None
            ),
        )
        return TestCliEncoding.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512), np.uint16
        )

    @pytest.mark.parametrize(
        ["encoding", "expected_label"],
        [
            (None, (JPEGBaseline8Bit, "YBR_FULL_422", 8)),
            (Jpeg2kSettings(), (JPEG2000, "YBR_ICT", 8)),
        ],
    )
    def test_color_label_of_grayscale_slide_is_encoded_in_color(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        encoding: Settings | None,
        expected_label: tuple[UID, str, int],
    ):
        # Arrange
        input_path = self.write_deep_slide_with_color_label(tmp_path, monkeypatch)
        output_path = tmp_path.joinpath("output")

        # Act
        WsiDicomizer.convert(
            input_path,
            output_path,
            encoding=encoding,
            preferred_source=SourceIdentifier.TIFFSLIDE,
        )

        # Assert
        with WsiDicom.open(output_path) as wsi:
            assert wsi.labels is not None
            image_data = wsi.labels[0].default_instance.image_data
            assert (
                image_data.transfer_syntax,
                image_data.photometric_interpretation,
                image_data.bits,
            ) == expected_label
            red, green, blue = np.asarray(wsi.read_label())[32, 32]
            assert red > 150 and green < 80 and blue < 80

    def test_given_bits_not_matching_label_give_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        # Arrange
        input_path = self.write_deep_slide_with_color_label(tmp_path, monkeypatch)

        # Act & Assert
        with pytest.raises(ValueError, match="must match image data bits"):
            WsiDicomizer.convert(
                input_path,
                tmp_path.joinpath("output"),
                encoding=Jpeg2kSettings(bits=16),
                preferred_source=SourceIdentifier.TIFFSLIDE,
            )

    def test_given_bits_not_matching_label_convert_without_label(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        # Arrange
        input_path = self.write_deep_slide_with_color_label(tmp_path, monkeypatch)
        output_path = tmp_path.joinpath("output")

        # Act
        WsiDicomizer.convert(
            input_path,
            output_path,
            encoding=Jpeg2kSettings(bits=16),
            include_label=False,
            preferred_source=SourceIdentifier.TIFFSLIDE,
        )

        # Assert
        assert self.base_level_format(output_path) == (JPEG2000, "MONOCHROME2", 16)

    def test_deep_color_slide_without_encoding_is_encoded_with_its_bits(
        self, tmp_path: Path
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512, 3), np.uint16
        )
        output_path = tmp_path.joinpath("output")

        # Act
        WsiDicomizer.convert(
            input_path, output_path, preferred_source=SourceIdentifier.TIFFSLIDE
        )

        # Assert
        assert self.base_level_format(output_path) == (JPEG2000, "YBR_ICT", 16)

    @pytest.mark.parametrize(
        ["shape", "message"],
        [
            ((512, 512), "does not match the slide"),
            ((512, 512, 3), "does not support color with 12 bits"),
        ],
    )
    @pytest.mark.parametrize(
        "encoding",
        [JpegSettings(bits=12), Jpeg2kSettings(bits=12), JpegLsSettings(bits=12)],
    )
    def test_fewer_bits_than_the_slide_give_error(
        self,
        tmp_path: Path,
        shape: tuple[int, ...],
        message: str,
        encoding: Settings,
    ):
        # Arrange
        input_path = self.write_slide(tmp_path.joinpath("slide.tiff"), shape, np.uint16)

        # Act & Assert
        with pytest.raises(ValueError, match=message):
            WsiDicomizer.convert(
                input_path,
                tmp_path.joinpath("output"),
                encoding=encoding,
                preferred_source=SourceIdentifier.TIFFSLIDE,
            )

    @pytest.mark.parametrize(
        "encoding",
        [
            Jpeg2kSettings(levels=[0], bits=16),
            HTJpeg2000Settings(levels=[0], bits=16),
            JpegLsSettings(level=0, bits=16),
            JpegLosslessSettings(bits=16),
        ],
    )
    def test_deep_color_slide_is_encoded_losslessly(
        self, tmp_path: Path, encoding: Settings
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512, 3), np.uint16
        )
        output_path = tmp_path.joinpath("output")

        # Act
        WsiDicomizer.convert(
            input_path,
            output_path,
            encoding=encoding,
            preferred_source=SourceIdentifier.TIFFSLIDE,
        )

        # Assert
        with WsiDicom.open(output_path) as wsi:
            pixels = wsi.read_region((0, 0), 0, (512, 512), as_array=True)
        assert np.array_equal(pixels, tifffile.imread(input_path))

    @pytest.mark.parametrize(
        "options",
        [["--format", "jpeg"], ["--quality", "90"], ["--optimize"]],
    )
    def test_jpeg_options_on_color_slide_encode_jpeg(
        self, tmp_path: Path, options: list[str]
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512, 3), np.uint8
        )
        output_path = tmp_path.joinpath("output")

        # Act
        result = self.convert(input_path, output_path, *options)

        # Assert
        assert result.exit_code == 0, result.exception
        assert self.base_level_format(output_path) == (
            JPEGBaseline8Bit,
            "YBR_FULL_422",
            8,
        )

    @pytest.mark.parametrize(
        ["dtype", "expected"],
        [
            (np.uint8, (JPEGBaseline8Bit, "MONOCHROME2", 8)),
            (np.uint16, (JPEG2000Lossless, "MONOCHROME2", 16)),
        ],
    )
    @pytest.mark.parametrize("in_file", [False, True])
    def test_json_format_encodes_by_the_entry_matching_the_slide(
        self,
        tmp_path: Path,
        in_file: bool,
        dtype: type,
        expected: tuple[UID, str, int],
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512), dtype
        )
        output_path = tmp_path.joinpath("output")
        entries = json.dumps(
            [
                {"bits": 8, "format": "jpeg"},
                {"bits": 16, "format": "jpeg2000", "quality": 0},
            ]
        )
        if in_file:
            path = tmp_path.joinpath("encoding.json")
            path.write_text(entries, encoding="utf-8-sig")
            entries = str(path)

        # Act
        result = self.convert(input_path, output_path, "--format", entries)

        # Assert
        assert result.exit_code == 0, result.output
        assert self.base_level_format(output_path) == expected

    def test_json_format_with_one_object_encodes_every_image(self, tmp_path: Path):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512), np.uint8
        )
        output_path = tmp_path.joinpath("output")

        # Act
        result = self.convert(
            input_path, output_path, "--format", '{"format": "HTJPEG2000"}'
        )

        # Assert
        assert result.exit_code == 0, result.output
        assert self.base_level_format(output_path) == (HTJ2K, "MONOCHROME2", 8)

    @pytest.mark.parametrize(
        ["subsampling", "expected"],
        [
            ("444", (1, 1)),
            ("422", (2, 1)),
            ("420", (2, 2)),
            ("411", (4, 1)),
            ("440", (1, 2)),
        ],
    )
    def test_subsampling_option_encodes_jpeg_with_it(
        self, tmp_path: Path, subsampling: str, expected: tuple[int, int]
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512, 3), np.uint8
        )
        output_path = tmp_path.joinpath("output")

        # Act
        result = self.convert(input_path, output_path, "--subsampling", subsampling)

        # Assert
        assert result.exit_code == 0, result.output
        with Image.open(BytesIO(self.base_level_tile(output_path))) as tile:
            assert isinstance(tile, JpegImageFile)
            # the sampling factors of the luminance, relative to the chrominance
            assert tile.layer[0][1:3] == expected

    @pytest.mark.parametrize(
        ["subsampling", "expected"],
        [(None, (2, 1)), ("444", (1, 1)), ("420", (2, 2))],
    )
    def test_json_format_encodes_jpeg_with_the_subsampling_of_the_entry(
        self,
        tmp_path: Path,
        subsampling: str | None,
        expected: tuple[int, int],
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512, 3), np.uint8
        )
        output_path = tmp_path.joinpath("output")
        entry = {"format": "jpeg", "subsampling": subsampling}

        # Act
        result = self.convert(input_path, output_path, "--format", json.dumps(entry))

        # Assert
        assert result.exit_code == 0, result.output
        with Image.open(BytesIO(self.base_level_tile(output_path))) as tile:
            assert isinstance(tile, JpegImageFile)
            # the sampling factors of the luminance, relative to the chrominance
            assert tile.layer[0][1:3] == expected

    def test_json_format_encodes_jpeg_with_optimized_tables_if_the_entry_says_so(
        self, tmp_path: Path
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512, 3), np.uint8
        )
        outputs = [tmp_path.joinpath("default"), tmp_path.joinpath("optimized")]
        entries = [{"format": "jpeg"}, {"format": "jpeg", "optimize": True}]

        # Act
        results = [
            self.convert(input_path, output, "--format", json.dumps(entry))
            for output, entry in zip(outputs, entries, strict=True)
        ]

        # Assert
        assert [result.exit_code for result in results] == [0, 0]
        default, optimized = [self.base_level_tile(output) for output in outputs]
        assert len(optimized) < len(default)

    @pytest.mark.parametrize(
        "label_entry",
        [
            {"image": "label", "format": "jpeg2000"},
            {"color": True, "format": "jpeg2000"},
        ],
    )
    def test_json_format_encodes_label_by_the_entry_matching_it(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        label_entry: dict[str, str | bool],
    ):
        # Arrange
        input_path = self.write_deep_slide_with_color_label(tmp_path, monkeypatch)
        output_path = tmp_path.joinpath("output")
        entries = [{"color": False, "format": "htjpeg2000"}, label_entry]

        # Act
        result = self.convert(input_path, output_path, "--format", json.dumps(entries))

        # Assert
        assert result.exit_code == 0, result.output
        assert self.base_level_format(output_path) == (HTJ2K, "MONOCHROME2", 16)
        with WsiDicom.open(output_path) as wsi:
            assert wsi.labels is not None
            label = wsi.labels[0].default_instance.image_data
            assert label.transfer_syntax == JPEG2000

    @pytest.mark.parametrize(
        ["value", "message"],
        [
            ("jpeg3000", "is not a format"),
            ("[{", "Could not parse"),
            ("[]", "No entries"),
            ('["jpeg"]', "must be an object"),
            ("{}", "format is required"),
            ('{"format": "png"}', "format must be one of"),
            ('{"format": "jpeg", "quallity": 90}', "Unknown key quallity"),
            ('{"format": "jpeg", "quality": "high"}', "quality must be a number"),
            ('{"format": "jpeg", "quality": 1e400}', "quality must be a finite"),
            ('{"format": "jpeg", "quality": NaN}', "quality must be a finite"),
            ('{"format": "png", "format": "jpeg"}', "Key format is given twice"),
            ('{"format": "jpeg", "image": "macro"}', "image must be one of"),
            ('{"format": "jpeg", "subsampling": 422}', "subsampling must be one of"),
            ('{"format": "jpeg", "optimize": 1}', "optimize must be true or false"),
            ('{"format": "jpeg2000", "subsampling": "444"}', "only for jpeg"),
            ('{"format": "jpegxl", "optimize": true}', "only for jpeg"),
            ('{"format": "jpeg", "color": 1}', "color must be true or false"),
            ('{"format": "jpeg", "bits": "8"}', "bits must be an integer"),
            ('{"format": "jpeg", "bits": 12}', "12"),
            ('{"format": "jpeg", "transcode": "never"}', "transcode must be one of"),
            (
                '[{"bits": 8, "format": "jpeg"}, {"bits": 8, "format": "jpeg2000"}]',
                "Another entry is for the same images",
            ),
        ],
    )
    def test_invalid_format_gives_error(self, tmp_path: Path, value: str, message: str):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512), np.uint8
        )

        # Act
        result = self.convert(
            input_path, tmp_path.joinpath("output"), "--format", value
        )

        # Assert
        assert result.exit_code == 2
        assert "--format" in result.output
        assert message in result.output

    def test_format_file_that_is_not_utf8_gives_error(self, tmp_path: Path):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512), np.uint8
        )
        path = tmp_path.joinpath("encoding.json")
        path.write_text('{"format": "jpeg"}', encoding="utf-16")

        # Act
        result = self.convert(
            input_path, tmp_path.joinpath("output"), "--format", str(path)
        )

        # Assert
        assert result.exit_code == 2
        assert "--format" in result.output
        assert "Could not read" in result.output

    @pytest.mark.parametrize(
        "options", [["--quality", "90"], ["--subsampling", "444"], ["--optimize"]]
    )
    def test_format_option_with_json_format_gives_error(
        self, tmp_path: Path, options: list[str]
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512), np.uint8
        )

        # Act
        result = self.convert(
            input_path,
            tmp_path.joinpath("output"),
            "--format",
            '{"format": "jpeg"}',
            *options,
        )

        # Assert
        assert result.exit_code == 2
        assert "can not be used with JSON" in result.output

    @pytest.mark.integrationtest
    @pytest.mark.parametrize(
        ["file_format", "file"],
        [("svs", "CMU-1-JP2K-33005/CMU-1-JP2K-33005.svs")],
        scope="module",
    )
    @pytest.mark.parametrize(
        ["entry", "expected"],
        [
            # the tiles are jpeg 2000, which is copied unless the entry says else
            ({"format": "jpeg"}, JPEG2000),
            ({"format": "jpeg", "transcode": "when_required"}, JPEG2000),
            ({"format": "jpeg", "transcode": "always"}, JPEGBaseline8Bit),
            ({"format": "jpeg", "transcode": "MATCH"}, JPEGBaseline8Bit),
        ],
    )
    def test_json_format_transcodes_as_the_entry_says(
        self,
        wsi_file: Path,
        tmp_path: Path,
        entry: dict[str, str],
        expected: UID,
    ):
        # Arrange
        output_path = tmp_path.joinpath("output")

        # Act
        result = CliRunner().invoke(
            main,
            [
                "-i",
                str(wsi_file),
                "-o",
                str(output_path),
                "--levels",
                "-1",
                "--format",
                json.dumps(entry),
            ],
        )

        # Assert
        assert result.exit_code == 0, result.output
        with WsiDicom.open(output_path) as wsi:
            image_data = wsi.levels[-1].default_instance.image_data
            assert image_data.transfer_syntax == expected

    @pytest.mark.integrationtest
    @pytest.mark.parametrize(
        ["file_format", "file"],
        [("svs", "CMU-1-JP2K-33005/CMU-1-JP2K-33005.svs")],
        scope="module",
    )
    def test_force_transcoding_without_encoding_transcodes(
        self, wsi_file: Path, tmp_path: Path
    ):
        # Arrange - the tiles are jpeg 2000, which is copied if not forced
        output_path = tmp_path.joinpath("output")

        # Act
        WsiDicomizer.convert(
            wsi_file,
            output_path,
            include_levels=[-1],
            force_transcoding=True,
        )

        # Assert
        with WsiDicom.open(output_path) as wsi:
            image_data = wsi.levels[-1].default_instance.image_data
            assert image_data.transfer_syntax == JPEGBaseline8Bit

    @pytest.mark.parametrize(
        "encoding",
        [
            JpegSettings(),
            JpegSettings(channels=Channels.GRAYSCALE),
            Encoder.create_for_settings(JpegSettings(channels=Channels.GRAYSCALE)),
        ],
    )
    def test_matching_grayscale_encoding_is_accepted(
        self, tmp_path: Path, encoding: Encoder | Settings
    ):
        # Arrange
        input_path = self.write_slide(
            tmp_path.joinpath("slide.tiff"), (512, 512), np.uint8
        )
        output_path = tmp_path.joinpath("output")

        # Act
        WsiDicomizer.convert(
            input_path,
            output_path,
            encoding=encoding,
            preferred_source=SourceIdentifier.TIFFSLIDE,
        )

        # Assert
        assert self.base_level_format(output_path) == (
            JPEGBaseline8Bit,
            "MONOCHROME2",
            8,
        )
