#    Copyright 2021, 2022, 2023 SECTRA AB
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

"""Image data for opentile compatible file."""

import dataclasses
from collections.abc import Iterable, Iterator, Sequence

import numpy as np
from opentile.geometry import Point as OpenTilePoint
from opentile.jpeg import JpegInfo, JpegProcess
from opentile.jpeg2000 import Jpeg2000Info
from opentile.tiff_image import (
    AssociatedTiffImage,
    LevelTiffImage,
    ThumbnailTiffImage,
    TiffImage,
)
from pydicom.uid import JPEG2000, UID, JPEG2000Lossless, JPEGBaseline8Bit
from tifffile import COMPRESSION, PHOTOMETRIC
from wsidicom.cache import DecodedFrameCache
from wsidicom.codec import Encoder, LossyCompressionIsoStandard
from wsidicom.geometry import Point, Size, SizeMm
from wsidicom.instance import FrameReader, TileByteRanges
from wsidicom.metadata import Image as ImageMetadata
from wsidicom.metadata import ImageCoordinateSystem, LossyCompression

from wsidicomizer.image_data import (
    BaseDicomizerImageData,
    ComposedLevelImageData,
)
from wsidicomizer.unreadable_tile_policy import UnreadableTilePolicy


class OpenTileImageData(BaseDicomizerImageData):
    def __init__(
        self,
        tiff_image: TiffImage,
        encoder: Encoder,
        force_transcoding: bool = False,
    ):
        """Wraps a TiffImage to ImageData.

        Parameters
        ----------
        tiff_image: TiffImage
            TiffImage to wrap.
        encoded: Encoder
            Encoder to use.
        force_transcoding: bool
            Force transcoding of image data.
        """
        super().__init__(encoder)
        self._tiff_image = tiff_image

        self._needs_transcoding = (
            not self.is_supported_transfer_syntax() or force_transcoding
        )
        if self.needs_transcoding:
            self._transfer_syntax = self.encoder.transfer_syntax
        else:
            self._transfer_syntax = self.get_transfer_syntax()
        self._image_size = Size(*self._tiff_image.image_size.to_tuple())
        self._tile_size = Size(*self._tiff_image.tile_size.to_tuple())
        self._tiled_size = Size(*self._tiff_image.tiled_size.to_tuple())

    def __str__(self) -> str:
        return f"{type(self).__name__} for page {self._tiff_image}"

    def __repr__(self) -> str:
        return f"{type(self).__name__}({self._tiff_image})"

    @property
    def transfer_syntax(self) -> UID:
        """The uid of the transfer syntax of the image."""
        return self._transfer_syntax

    @property
    def needs_transcoding(self) -> bool:
        """Return true if image data requires transcoding for Dicom
        compatibility."""
        return self._needs_transcoding

    @property
    def native_compression(self) -> COMPRESSION:
        """Return compression method used in image data."""
        return self._tiff_image.compression

    @property
    def image_size(self) -> Size:
        """The pixel size of the image."""
        return self._image_size

    @property
    def tile_size(self) -> Size:
        """The pixel tile size of the image."""
        return self._tile_size

    @property
    def focal_planes(self) -> list[float]:
        """Focal planes available in the image defined in um."""
        return [self._tiff_image.focal_plane]

    @property
    def optical_paths(self) -> list[str]:
        """Optical paths available in the image."""
        return [self._tiff_image.optical_path]

    @property
    def suggested_minimum_chunk_size(self) -> int:
        """Return suggested minimum chunk size for optimal performance with
        get_encoded_tiles()."""
        return self._tiff_image.suggested_minimum_chunk_size

    @property
    def photometric_interpretation(self) -> str:
        if self.needs_transcoding:
            return self.encoder.photometric_interpretation
        if self._tiff_image.photometric_interpretation == PHOTOMETRIC.YCBCR:
            if self.transfer_syntax == JPEGBaseline8Bit:
                return "YBR_FULL_422"
            info = self._tiff_image.encoded_info
            if isinstance(info, Jpeg2000Info):
                if not info.uses_mct:
                    # The colour transform was applied outside the codestream
                    # (e.g. Aperio 33003), so the stored components are plain
                    # YCbCr. Describe them as such rather than YBR_ICT/YBR_RCT,
                    # which would falsely imply a codestream multi-component
                    # transform (PS3.5 8.2.4). Subsampled chroma is YBR_FULL_422,
                    # which CP-2650 allows for JPEG 2000 and which, like for
                    # JPEG, also covers 4:2:0 (PS3.3 C.7.6.3.1.2).
                    if info.subsampling not in (None, (1, 1)):
                        return "YBR_FULL_422"
                    return "YBR_FULL"
                return "YBR_RCT" if info.reversible else "YBR_ICT"
        elif self._tiff_image.photometric_interpretation == PHOTOMETRIC.RGB:
            return "RGB"
        elif self._tiff_image.photometric_interpretation == (PHOTOMETRIC.MINISBLACK):
            return "MONOCHROME2"
        raise NotImplementedError(
            "Non-implemented photometric interpretation. ",
            self._tiff_image.photometric_interpretation,
        )

    @property
    def samples_per_pixel(self) -> int:
        return self._tiff_image.samples_per_pixel

    @property
    def thread_safe(self) -> bool:
        return True

    @property
    def lossy_compression(
        self,
    ) -> list[LossyCompression] | None:
        """Return lossy compression method and compression ratio if lossy compressed."""
        iso = LossyCompressionIsoStandard.transfer_syntax_to_iso(self.transfer_syntax)
        if iso is None:
            return None
        uncompressed_size = (
            self.image_size.area * self.samples_per_pixel * self.bits // 8
        )
        compressed_size = self._tiff_image.compressed_size
        compression_ratio = round(uncompressed_size / compressed_size, 2)
        return [LossyCompression(iso, compression_ratio)]

    @property
    def transcoder(self) -> Encoder | None:
        """Only return encoder if transcoding is used."""
        if self._needs_transcoding:
            return self.encoder
        return None

    def get_encoded_tile(self, tile: Point, z: float, path: str) -> bytes:
        """Return image bytes for tile. Returns transcoded tile if
        non-supported encoding.

        Parameters
        ----------
        tile: Point
            Tile position to get.
        z: float
            Focal plane of tile to get.
        path: str
            Optical path of tile to get.

        Returns
        ----------
        bytes
            Tile bytes.
        """
        if z not in self.focal_planes or path not in self.optical_paths:
            raise ValueError("Requested focal plane or optical path not available.")
        if self.needs_transcoding:
            decoded_tile = self._tiff_image.get_decoded_tile(tile.to_tuple())
            return self.encoder.encode(decoded_tile)
        return self._tiff_image.get_tile(tile.to_tuple())

    def get_tile_byte_ranges(self, z: float, path: str) -> TileByteRanges | None:
        """Return where opentile has the tiles stored. Returns None if the tiles are
        transcoded, or if opentile does not read them with a single read."""
        if (
            self.needs_transcoding
            or z not in self.focal_planes
            or path not in self.optical_paths
        ):
            return None
        byte_ranges = self._tiff_image.tile_byte_ranges
        if byte_ranges is None:
            return None
        # The arrays of opentile are shared rather than copied. This works because both
        # libraries mark a tile to be read through the image with the same length.
        return TileByteRanges.from_arrays(
            self.image_size, self.tile_size, byte_ranges.positions, byte_ranges.lengths
        )

    def get_frame_readers(self) -> Sequence[FrameReader] | None:
        """Return the frame reader of the image, which reads tiles as opentile serves
        them (e.g. with the jpeg tables of the page added)."""
        return [self._tiff_image.frame_reader]

    def get_decoded_tile(
        self,
        tile_point: Point,
        z: float,
        path: str,
        cache: bool = True,
    ) -> np.ndarray:
        """Return the pixels of a tile, as opentile produces it."""
        if z not in self.focal_planes or path not in self.optical_paths:
            raise ValueError
        return self._tiff_image.get_decoded_tile(tile_point.to_tuple())

    def get_decoded_tiles(
        self,
        tiles: Iterable[Point],
        z: float,
        path: str,
        cache: bool = True,
    ) -> Iterator[np.ndarray]:
        """Return the pixels for multiple tiles, batched by opentile."""
        if z not in self.focal_planes or path not in self.optical_paths:
            raise ValueError
        return iter(
            self._tiff_image.get_decoded_tiles([tile.to_tuple() for tile in tiles])
        )

    def get_encoded_tiles(
        self, tiles: Iterable[Point], z: float, path: str
    ) -> Iterator[bytes]:
        if z not in self.focal_planes or path not in self.optical_paths:
            raise ValueError
        tiles_tuples = [tile.to_tuple() for tile in tiles]
        if not self.needs_transcoding:
            return self._tiff_image.get_tiles(tiles_tuples)
        decoded_tiles = self._tiff_image.get_decoded_tiles(tiles_tuples)
        return (self.encoder.encode(tile) for tile in decoded_tiles)

    def is_supported_transfer_syntax(self) -> bool:
        """Return true if image data is encoded with Dicom-supported transfer
        syntax."""
        try:
            self.get_transfer_syntax()
            return True
        except NotImplementedError:
            return False

    def get_transfer_syntax(self) -> UID:
        """Return the transfer syntax (UID) for the encoded image data, or raise
        NotImplementedError if it can not be passed through unchanged (and must
        therefore be transcoded).

        Dispatches on the parsed codestream info from opentile rather than the
        raw compression code, so any unexpected codestream (non-baseline JPEG,
        extended JPEG 2000, ...) falls through to transcoding instead of being
        mislabeled.
        """
        info = self._tiff_image.encoded_info
        if (
            isinstance(info, JpegInfo)
            and info.process == JpegProcess.BASELINE
            and info.bit_depth == 8
        ):
            return JPEGBaseline8Bit
        # Part-1 only; reversible (5/3) is lossless, irreversible (9/7) lossy.
        if isinstance(info, Jpeg2000Info) and not info.extended:
            if info.reversible:
                return JPEG2000Lossless
            else:
                return JPEG2000
        raise NotImplementedError(f"Not supported encoding {self.native_compression}")


class OpenTileLevelImageData(OpenTileImageData):
    def __init__(
        self,
        tiff_image: LevelTiffImage | ThumbnailTiffImage,
        image_metadata: ImageMetadata,
        merged_metadata: ImageMetadata,
        encoder: Encoder,
        imaged_size: SizeMm,
        force_transcoding: bool = False,
    ):
        super().__init__(tiff_image, encoder, force_transcoding)
        if (
            merged_metadata.pixel_spacing is not None
            and merged_metadata.pixel_spacing != image_metadata.pixel_spacing
        ):
            # Override pixel spacing
            override_pixel_spacing = merged_metadata.pixel_spacing
            self._pixel_spacing = override_pixel_spacing * tiff_image.scale
            scaling = override_pixel_spacing / SizeMm(
                *tiff_image.pixel_spacing.to_tuple()
            )
            self._imaged_size = SizeMm(
                scaling.width * imaged_size.width, scaling.height * imaged_size.height
            )

        else:
            self._pixel_spacing = SizeMm(*tiff_image.pixel_spacing.to_tuple())
            self._imaged_size = imaged_size
        if merged_metadata.image_coordinate_system is not None:
            self._image_coordinate_system = dataclasses.replace(
                merged_metadata.image_coordinate_system,
                z_offset=self._tiff_image.focal_plane,
            )
        else:
            self._image_coordinate_system = None

    @property
    def image_coordinate_system(self) -> ImageCoordinateSystem | None:
        return self._image_coordinate_system

    @property
    def pixel_spacing(self) -> SizeMm:
        return self._pixel_spacing

    @property
    def imaged_size(self) -> SizeMm:
        return self._imaged_size

    @property
    def focal_planes(self) -> list[float]:
        return [self._tiff_image.focal_plane]

    @property
    def optical_paths(self) -> list[str]:
        return [self._tiff_image.optical_path]


class OpenTileOverlappingLevelImageData(ComposedLevelImageData):
    """A base level whose stored tiles overlap (Ventana, and Trestle when opentile
    does not re-grid it), composed into non-overlapping output tiles.

    The stored tiles are decoded and pasted at their de-overlapped positions, so
    the level is always encoded anew. Each opentile level is one focal plane and
    optical path.
    """

    def __init__(
        self,
        tiff_image: LevelTiffImage,
        image_metadata: ImageMetadata,
        merged_metadata: ImageMetadata,
        encoder: Encoder,
        output_tile_size: int,
        decoded_frame_cache: DecodedFrameCache,
    ):
        """Wrap an overlapping opentile level.

        Parameters
        ----------
        tiff_image: LevelTiffImage
            The level, whose `overlap` places its stored tiles.
        image_metadata: ImageMetadata
            Image metadata read from the file.
        merged_metadata: ImageMetadata
            Image metadata merged with what the user gave, which can override the
            pixel spacing and gives the coordinate system.
        encoder: Encoder
            Encoder that encodes every output tile.
        output_tile_size: int
            Size of the output tiles.
        decoded_frame_cache: DecodedFrameCache
            Cache of the source to keep decoded stored tiles in.
        """
        overlap = tiff_image.overlap
        if overlap is None:
            raise ValueError(f"{tiff_image} has no overlapping tiles to compose.")
        samples = tiff_image.samples_per_pixel
        fill = np.full(samples, tiff_image.fill_value, dtype=tiff_image.np_dtype)
        pixel_spacing = merged_metadata.pixel_spacing or SizeMm(
            *tiff_image.pixel_spacing.to_tuple()
        )
        image_coordinate_system = merged_metadata.image_coordinate_system
        if image_coordinate_system is not None:
            image_coordinate_system = dataclasses.replace(
                image_coordinate_system, z_offset=tiff_image.focal_plane
            )
        blank_color: int | tuple[int, int, int] = (
            (int(fill[0]), int(fill[1]), int(fill[2])) if samples == 3 else int(fill[0])
        )
        super().__init__(
            overlap,
            fill,
            dataclasses.replace(
                image_metadata,
                pixel_spacing=pixel_spacing,
                image_coordinate_system=image_coordinate_system,
            ),
            output_tile_size,
            blank_color,
            encoder,
            decoded_frame_cache,
            UnreadableTilePolicy.from_settings(()),
        )
        self._tiff_image = tiff_image

    def __str__(self) -> str:
        return f"{type(self).__name__} for page {self._tiff_image}"

    @property
    def samples_per_pixel(self) -> int:
        return self._tiff_image.samples_per_pixel

    @property
    def focal_planes(self) -> list[float]:
        return [self._tiff_image.focal_plane]

    @property
    def optical_paths(self) -> list[str]:
        return [self._tiff_image.optical_path]

    def _decode_tile(self, grid_position: OpenTilePoint) -> np.ndarray:
        return self._tiff_image.get_decoded_tile(grid_position.to_tuple())


class OpenTileAssociatedImageData(OpenTileImageData):
    def __init__(
        self,
        tiff_image: AssociatedTiffImage,
        encoder: Encoder,
        force_transcoding: bool = False,
        image_coordinate_system: ImageCoordinateSystem | None = None,
    ):
        super().__init__(tiff_image, encoder, force_transcoding)
        if tiff_image.pixel_spacing is not None:
            self._pixel_spacing = SizeMm(*tiff_image.pixel_spacing.to_tuple())
        else:
            self._pixel_spacing = None
        self._image_coordinate_system = image_coordinate_system

    @property
    def image_coordinate_system(self) -> ImageCoordinateSystem | None:
        return self._image_coordinate_system

    @property
    def pixel_spacing(self) -> SizeMm | None:
        """Size of the pixels in mm/pixel."""
        return self._pixel_spacing

    @property
    def imaged_size(self) -> SizeMm | None:
        """Size of the image in mm."""
        if self._pixel_spacing is None:
            return None
        return self._pixel_spacing * self.image_size
