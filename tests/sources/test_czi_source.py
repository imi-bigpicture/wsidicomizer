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

from pathlib import Path
from threading import Lock

import numpy as np
import pytest
from czifile import CziDirectoryEntryDV, CziFile, CziSubBlockSegmentData
from upath import UPath
from wsidicom.geometry import Point

from wsidicomizer import WsiDicomizer
from wsidicomizer.config import Settings, use_settings
from wsidicomizer.sources import CziSource
from wsidicomizer.wsidicomizer import SourceIdentifier

MIB = 1024 * 1024


@pytest.fixture
def slide(testdata_dir: Path) -> Path:
    path = testdata_dir.joinpath("slides", "czi", "czi1", "input.czi")
    if not path.exists():
        pytest.skip("czi test data not available")
    return path


@pytest.fixture
def block_reads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """The offset of every block read from a czi file, in order of reading."""
    reads: list[int] = []
    lock = Lock()
    read = CziDirectoryEntryDV.read_segment_data

    def counted(entry: CziDirectoryEntryDV, czi: CziFile) -> CziSubBlockSegmentData:
        with lock:
            reads.append(entry.file_position)
        segment = read(entry, czi)
        assert isinstance(segment, CziSubBlockSegmentData)
        return segment

    monkeypatch.setattr(CziDirectoryEntryDV, "read_segment_data", counted)
    return reads


class TestCziSource:
    def test_supports_local_path(self, slide: Path):
        # Act
        supported = CziSource.is_supported(slide)

        # Assert
        assert supported is True

    def test_supports_local_file_url(self, slide: Path):
        # Act
        supported = CziSource.is_supported(slide.as_uri())

        # Assert
        assert supported is True

    def test_does_not_support_path_on_other_filesystem(self, slide: Path):
        # The same file, reached through a cache, which CziSource cannot open
        # by name however readable it is, as it is not a local file.

        # Act
        supported = CziSource.is_supported(f"simplecache::{slide.as_uri()}")

        # Assert
        assert supported is False

    def test_read_tile_after_clear_cache_is_unchanged(self, slide: Path):
        # Arrange
        with WsiDicomizer.open(slide, preferred_source=SourceIdentifier.CZI) as wsi:
            tile = (wsi.pyramid.base_level.tiled_size.width // 2, 10)
            before = wsi.read_tile(0, tile, as_array=True)

            # Act
            wsi.clear_cache()
            after = wsi.read_tile(0, tile, as_array=True)

        # Assert
        assert np.array_equal(before, after)

    @pytest.mark.parametrize(
        ["size", "maximum", "kept"],
        [
            (1 * MIB, 1024 * MIB, True),  # enlarged to what the source needs
            (1 * MIB, 1 * MIB, False),  # not enlarged beyond the maximum
            (1024 * MIB, 0, True),  # not made smaller than the size
            (0, 1024 * MIB, False),  # a disabled cache stays disabled
        ],
    )
    def test_blocks_of_a_tile_are_kept_according_to_cache_size_settings(
        self,
        slide: Path,
        block_reads: list[int],
        size: int,
        maximum: int,
        kept: bool,
    ):
        # Arrange
        settings = Settings(
            decoded_frame_cache_size=size, max_decoded_frame_cache_size=maximum
        )
        with WsiDicomizer.open(
            slide, preferred_source=SourceIdentifier.CZI, settings=settings
        ) as wsi:
            tiled_size = wsi.pyramid.base_level.tiled_size
            tile = (tiled_size.width // 2, tiled_size.height // 2)
            wsi.read_tile(0, tile, as_array=True)
            first_reads = len(block_reads)

            # Act
            wsi.read_tile(0, tile, as_array=True)

        # Assert
        assert first_reads > 0
        assert (len(block_reads) == first_reads) is kept

    def test_cache_made_larger_before_the_level_is_created_stays_larger(
        self, slide: Path, block_reads: list[int]
    ):
        # Arrange
        # Settings by which creating the level could only give a cache of two bytes.
        settings = Settings(decoded_frame_cache_size=1, max_decoded_frame_cache_size=2)
        with use_settings(settings), CziSource(UPath(slide), None) as source:
            source.resize_cache(1024 * MIB)
            image_data = source.level_instances[0].image_data
            tile = Point(
                image_data.tiled_size.width // 2, image_data.tiled_size.height // 2
            )
            z, path = image_data.focal_planes[0], image_data.optical_paths[0]
            image_data.get_decoded_tile(tile, z, path)
            first_reads = len(block_reads)

            # Act
            image_data.get_decoded_tile(tile, z, path)

        # Assert
        assert first_reads > 0
        assert len(block_reads) == first_reads

    def test_cache_is_enlarged_to_keep_two_neighbouring_rows_of_tiles(
        self, slide: Path, block_reads: list[int]
    ):
        # Arrange
        settings = Settings(
            decoded_frame_cache_size=1 * MIB, max_decoded_frame_cache_size=1024 * MIB
        )
        with WsiDicomizer.open(
            slide, preferred_source=SourceIdentifier.CZI, settings=settings
        ) as wsi:
            tiled_size = wsi.pyramid.base_level.tiled_size
            tiles = [
                (x, y)
                for y in (tiled_size.height // 2, tiled_size.height // 2 + 1)
                for x in range(tiled_size.width)
            ]
            for tile in tiles:
                wsi.read_tile(0, tile, as_array=True)
            first_reads = len(block_reads)

            # Act
            for tile in tiles:
                wsi.read_tile(0, tile, as_array=True)

        # Assert
        assert first_reads > 0
        assert len(block_reads) == first_reads
