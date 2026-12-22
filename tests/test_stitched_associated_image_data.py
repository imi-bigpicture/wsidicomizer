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

"""Tests for stitching a tiled label or overview image into one frame."""

from pathlib import Path

import numpy as np
import pytest
from wsidicom.codec import Encoder, LossyCompressionIsoStandard
from wsidicom.codec.settings import JpegSettings, NumpySettings, Settings
from wsidicom.geometry import Point, Size, SizeMm
from wsidicom.metadata import LossyCompression

from wsidicomizer import WsiDicomizer
from wsidicomizer.image_data import PixelImageData, StitchedAssociatedImageData

IMAGE = np.random.default_rng(0).integers(0, 256, (48, 80, 3), np.uint8)
TILE_SIZE = Size(32, 32)
STORED_COMPRESSION = LossyCompression(LossyCompressionIsoStandard.JPEG_LOSSY, 10.0)


class TiledImageData(PixelImageData):
    """An image served in tiles padded past its right and bottom edge."""

    def __init__(self, encoder: Encoder, passthrough: bool) -> None:
        super().__init__(encoder)
        self._passthrough = passthrough

    @classmethod
    def create(cls, settings: Settings, passthrough: bool) -> "TiledImageData":
        return cls(Encoder.create_for_settings(settings), passthrough)

    @property
    def image_size(self) -> Size:
        return Size(IMAGE.shape[1], IMAGE.shape[0])

    @property
    def tile_size(self) -> Size:
        return TILE_SIZE

    @property
    def pixel_spacing(self) -> SizeMm | None:
        return None

    @property
    def imaged_size(self) -> SizeMm | None:
        return None

    @property
    def transcoder(self) -> Encoder | None:
        return None if self._passthrough else self.encoder

    @property
    def lossy_compression(self) -> list[LossyCompression] | None:
        return [STORED_COMPRESSION]

    def get_decoded_tile(
        self, tile_point: Point, z: float, path: str, cache: bool = True
    ) -> np.ndarray:
        tile = np.zeros((TILE_SIZE.height, TILE_SIZE.width, 3), np.uint8)
        start = tile_point * TILE_SIZE
        region = IMAGE[
            start.y : start.y + TILE_SIZE.height, start.x : start.x + TILE_SIZE.width
        ]
        tile[: region.shape[0], : region.shape[1]] = region
        return tile

    def get_encoded_tile(self, tile: Point, z: float, path: str) -> bytes:
        return self.encoder.encode(self.get_decoded_tile(tile, z, path))


@pytest.mark.unittest
class TestStitchedAssociatedImageData:
    def test_tiles_are_stitched_to_one_tile_of_the_image_size(self):
        # Arrange
        tiled = TiledImageData.create(NumpySettings(), passthrough=True)

        # Act
        stitched = StitchedAssociatedImageData(tiled)

        # Assert
        assert stitched.tiled_size == Size(1, 1)
        assert stitched.tile_size == tiled.image_size
        assert np.array_equal(stitched.get_decoded_tile(Point(0, 0), 0.0, "1"), IMAGE)

    @pytest.mark.parametrize(
        ["passthrough", "expected_history"],
        [(True, [STORED_COMPRESSION]), (False, None)],
    )
    def test_lossy_history_is_that_of_tiles_read_as_stored(
        self, passthrough: bool, expected_history: list[LossyCompression] | None
    ):
        # Arrange
        tiled = TiledImageData.create(JpegSettings(), passthrough)

        # Act
        stitched = StitchedAssociatedImageData(tiled)

        # Assert
        assert stitched.lossy_compression == expected_history


@pytest.mark.unittest
class TestSingleFrameAssociatedImages:
    def test_label_and_overview_of_tiled_images_are_one_frame(self, testdata_dir: Path):
        # Arrange: a slide whose label and overview are stored as several tiles
        path = testdata_dir.joinpath("slides", "scn", "scn1", "Leica-1.scn")
        if not path.exists():
            pytest.skip(f"Skipping {path} due to missing file.")

        # Act
        with WsiDicomizer.open(path) as wsi:
            labels, overviews = wsi.labels, wsi.overviews

            # Assert
            for images in (labels, overviews):
                assert images is not None
                image_data = images[0].default_instance.image_data
                assert image_data.tiled_size == Size(1, 1)
                assert image_data.tile_size == image_data.image_size
