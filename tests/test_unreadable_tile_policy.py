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

"""Tests for the policy on tiles that can not be read."""

import numpy as np
import pytest
from opentile.geometry import Point as OpenTilePoint
from opentile.geometry import PointF
from opentile.geometry import Region as OpenTileRegion
from opentile.geometry import Size as OpenTileSize
from opentile.tile_overlap import TileOverlap, TilePlacement
from wsidicom.codec import Encoder, JpegSettings
from wsidicom.geometry import Point, Region, Size, SizeMm
from wsidicom.metadata import Image as ImageMetadata

from wsidicomizer.cache import SharedDecodedFrameCache
from wsidicomizer.config import Settings, use_settings
from wsidicomizer.image_data import ComposedLevelImageData
from wsidicomizer.unreadable_tile_policy import (
    UnreadableTileError,
    UnreadableTilePolicy,
)

BACKGROUND = 255


class DamagedTileError(Exception):
    """Stands for the error of a codec that can not decode a tile."""


class OtherError(Exception):
    """Stands for an error that does not mean that a tile is unreadable."""


class GridComposedLevel(ComposedLevelImageData):
    """A level of `columns` x `rows` 4x4 tiles that do not overlap, where tiles can
    be damaged or fail in another way."""

    def __init__(
        self,
        tiles: dict[OpenTilePoint, np.ndarray],
        columns: int,
        rows: int,
    ) -> None:
        whole_tile = OpenTileRegion(OpenTilePoint(0, 0), OpenTileSize(4, 4))
        overlap = TileOverlap(
            OpenTileSize(4 * columns, 4 * rows),
            {
                OpenTilePoint(x, y): [TilePlacement(whole_tile, PointF(4 * x, 4 * y))]
                for x in range(columns)
                for y in range(rows)
            },
        )
        super().__init__(
            overlap,
            np.array([BACKGROUND] * 3, dtype=np.uint8),
            ImageMetadata(pixel_spacing=SizeMm(0.0005, 0.0005)),
            4,
            (BACKGROUND, BACKGROUND, BACKGROUND),
            Encoder.create_for_settings(JpegSettings()),
            SharedDecodedFrameCache(1024 * 1024),
            UnreadableTilePolicy.from_settings((DamagedTileError,)),
        )
        self._tiles = tiles
        self.damaged: set[OpenTilePoint] = set()
        self.failing: set[OpenTilePoint] = set()
        self.decoded: list[OpenTilePoint] = []

    @property
    def policy(self) -> UnreadableTilePolicy:
        return self._unreadable_policy

    def _decode_tile(self, grid_position: OpenTilePoint) -> np.ndarray:
        self.decoded.append(grid_position)
        if grid_position in self.damaged:
            raise DamagedTileError()
        if grid_position in self.failing:
            raise OtherError()
        return self._tiles.get(grid_position, scanned_background())


def tissue() -> np.ndarray:
    """A tile with structure."""
    tile = np.full((4, 4, 3), 30, np.uint8)
    tile[::2] = 90
    return tile


def scanned_background() -> np.ndarray:
    """A tile of tinted and slightly noisy glass, which is not the fill color."""
    tile = np.full((4, 4, 3), (253, 252, 248), np.uint8)
    tile[::2] -= 2
    return tile


def read_all(level: GridComposedLevel, columns: int, rows: int) -> np.ndarray:
    return level.get_decoded_region(
        Region(Point(0, 0), Size(4 * columns, 4 * rows)), 0.0, "1"
    )


@pytest.mark.unittest
class TestUnreadableTilePolicy:
    def test_tile_is_counted_once(self):
        # Arrange
        policy = UnreadableTilePolicy((DamagedTileError,), 1, 1)
        position = OpenTilePoint(0, 0)

        # Act
        for _ in range(3):
            policy.record_error(position, DamagedTileError(), False)

        # Assert
        assert policy.lost_count == 1

    def test_background_tiles_do_not_count_towards_other_limit(self):
        # Arrange
        policy = UnreadableTilePolicy((DamagedTileError,), 0, 5)

        # Act
        for x in range(5):
            policy.record_error(OpenTilePoint(x, 0), DamagedTileError(), True)

        # Assert
        assert policy.lost_count == 0
        assert policy.lost_background_count == 5

    def test_record_raises_past_background_limit(self):
        # Arrange
        policy = UnreadableTilePolicy((DamagedTileError,), 0, 1)
        policy.record_error(OpenTilePoint(0, 0), DamagedTileError(), True)

        # Act & Assert
        with pytest.raises(UnreadableTileError):
            policy.record_error(OpenTilePoint(1, 0), DamagedTileError(), True)

    def test_record_raises_past_limit(self):
        # Arrange
        policy = UnreadableTilePolicy((DamagedTileError,), 1, 1)
        policy.record_error(OpenTilePoint(0, 0), DamagedTileError(), False)

        # Act & Assert
        with pytest.raises(UnreadableTileError):
            policy.record_error(OpenTilePoint(1, 0), DamagedTileError(), False)


@pytest.mark.unittest
class TestComposedLevelWithUnreadableTiles:
    def test_unreadable_tile_among_tissue_is_replaced_by_background(self):
        # Arrange
        tiles = {OpenTilePoint(x, y): tissue() for x in range(3) for y in range(3)}
        level = GridComposedLevel(tiles, 3, 3)
        level.damaged.add(OpenTilePoint(1, 1))

        # Act
        region = read_all(level, 3, 3)

        # Assert
        assert (region[4:8, 4:8] == BACKGROUND).all()
        np.testing.assert_array_equal(region[0:4, 0:4], tissue())
        assert level.policy.lost_count == 1
        assert level.policy.lost_background_count == 0

    def test_unreadable_tile_among_background_is_probably_background(self):
        # Arrange
        tiles = {OpenTilePoint(0, 0): tissue()}
        level = GridComposedLevel(tiles, 3, 3)
        level.damaged.add(OpenTilePoint(2, 2))

        # Act
        region = read_all(level, 3, 3)

        # Assert
        assert (region[8:12, 8:12] == BACKGROUND).all()
        assert level.policy.lost_count == 0
        assert level.policy.lost_background_count == 1

    def test_faint_structure_in_one_channel_is_not_background(self):
        # Arrange
        faint = scanned_background()
        faint[::2, :, 1] -= 8
        level = GridComposedLevel({OpenTilePoint(0, 0): faint}, 2, 1)
        level.damaged.add(OpenTilePoint(1, 0))

        # Act
        read_all(level, 2, 1)

        # Assert
        assert level.policy.lost_count == 1
        assert level.policy.lost_background_count == 0

    def test_tile_with_unreadable_neighbour_is_not_probably_background(self):
        # Arrange
        level = GridComposedLevel({}, 3, 1)
        level.damaged.update({OpenTilePoint(0, 0), OpenTilePoint(1, 0)})

        # Act
        read_all(level, 3, 1)

        # Assert
        assert level.policy.lost_count == 2
        assert level.policy.lost_background_count == 0

    def test_tile_without_stored_neighbours_is_not_probably_background(self):
        # Arrange
        level = GridComposedLevel({}, 1, 1)
        level.damaged.add(OpenTilePoint(0, 0))

        # Act
        read_all(level, 1, 1)

        # Assert
        assert level.policy.lost_count == 1

    def test_unreadable_tile_is_decoded_once(self):
        # Arrange
        level = GridComposedLevel({OpenTilePoint(0, 0): tissue()}, 2, 1)
        level.damaged.add(OpenTilePoint(1, 0))
        region = Region(Point(0, 0), Size(8, 4))
        level.get_decoded_region(region, 0.0, "1")
        decoded_before = level.decoded.count(OpenTilePoint(1, 0))

        # Act
        level.get_decoded_region(region, 0.0, "1")

        # Assert
        assert level.decoded.count(OpenTilePoint(1, 0)) == decoded_before

    def test_error_that_is_not_listed_propagates(self):
        # Arrange
        level = GridComposedLevel({OpenTilePoint(0, 0): tissue()}, 2, 1)
        level.failing.add(OpenTilePoint(1, 0))

        # Act & Assert
        with pytest.raises(OtherError):
            read_all(level, 2, 1)

    def test_too_many_unreadable_tiles_raises(self):
        # Arrange
        tiles = {OpenTilePoint(x, 0): tissue() for x in range(4)}
        with use_settings(Settings(unreadable_tile_limit=1)):
            level = GridComposedLevel(tiles, 4, 1)
        level.damaged.update({OpenTilePoint(0, 0), OpenTilePoint(2, 0)})

        # Act & Assert
        with pytest.raises(UnreadableTileError):
            read_all(level, 4, 1)
