#    Copyright 2023 SECTRA AB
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

"""Source using bioformats."""

from collections.abc import Mapping
from functools import cached_property
from pathlib import Path
from typing import Any

from pydicom import Dataset
from upath import UPath
from wsidicom.codec import Encoder, Transcoding
from wsidicom.codec import Settings as EncodingSettings
from wsidicom.instance import ImageCriteria
from wsidicom.metadata import ImageType, UidGenerator
from wsidicom.metadata.wsi import WsiMetadata
from wsidicom.paths import as_local_path

from wsidicomizer.dicomizer_source import DicomizerSource, PyramidLevel
from wsidicomizer.encoding import PixelFormat
from wsidicomizer.extras.bioformats.bioformats_image_data import BioformatsImageData
from wsidicomizer.extras.bioformats.bioformats_reader import BioformatsReader
from wsidicomizer.image_data import BaseDicomizerImageData
from wsidicomizer.metadata import (
    MetadataPostProcessor,
    MetadataPreProcessor,
    WsiDicomizerMetadata,
)


class BioformatsSource(DicomizerSource):
    def __init__(
        self,
        filepath: UPath,
        encoder: (
            Encoder
            | EncodingSettings
            | Transcoding
            | Mapping[ImageCriteria, Encoder | EncodingSettings | Transcoding]
            | None
        ),
        tile_size: int | None = None,
        metadata: WsiMetadata | None = None,
        default_metadata: WsiMetadata | None = None,
        include_confidential: bool = True,
        metadata_post_processor: Dataset | MetadataPostProcessor | None = None,
        metadata_pre_processor: MetadataPreProcessor | None = None,
        readers: int | None = None,
        cache_path: str | None = None,
        uid_generator: UidGenerator | None = None,
        file_options: dict[str, Any] | None = None,
    ) -> None:
        """Create a new BioformatsSource.

        Parameters
        ----------
        filepath: UPath
            Path to the file.
        encoder: Encoder | EncodingSettings | Transcoding | Mapping | None
            How to encode the images. Pyramid is always re-encoded using it. If
            None, the source picks a default matching its pixel format.
        tile_size: Optional[int] = None,
            Tile size to use. If None, the default tile size is used.
        metadata: Optional[WsiMetadata] = None
            User-specified metadata that will overload metadata from source image file.
        default_metadata: Optional[WsiMetadata] = None
            User-specified metadata that will be used as default values.
        include_confidential: bool = True
            Include confidential metadata.
        metadata_post_processor: Optional[Union[Dataset, MetadataPostProcessor]] = None
            Optional metadata post processing by update from dataset or callback.
        metadata_pre_processor: MetadataPreProcessor | None = None
            Optional metadata pre processing by callback, of the metadata read
            from the file before `metadata` and `default_metadata` are merged
            into it.
        readers: Optional[int] = None
            Number of readers to use.
        cache_path: Optional[str] = None
            Path to cache directory.
        uid_generator: UidGenerator | None = None
            Generator used by the source to fill metadata UIDs. `None` uses the
            default `CallableUidGenerator` backed by `pydicom.generate_uid`.
        file_options: dict[str, Any] | None = None
            Options forwarded to the fsspec filesystem when reading a fsspec
            path. Ignored by sources that only read local files.
        """
        if tile_size is None:
            raise ValueError("Tile size required for bioformats")
        self._reader = BioformatsReader(
            self._require_local_filepath(filepath), readers, cache_path
        )
        try:
            (
                self._pyramid_image_index,
                self._label_image_index,
                self._overview_image_index,
            ) = self._get_image_indices(self._reader)
            super().__init__(
                filepath=filepath,
                encoder=encoder,
                tile_size=tile_size,
                metadata=metadata,
                default_metadata=default_metadata,
                include_confidential=include_confidential,
                metadata_post_processor=metadata_post_processor,
                metadata_pre_processor=metadata_pre_processor,
                uid_generator=uid_generator,
            )
        except BaseException:
            self._reader.close()
            raise

    @staticmethod
    def is_supported(
        path: str | Path | UPath, file_options: dict[str, Any] | None = None
    ) -> bool:
        """Return True if file in path is supported by Bio-Formats."""
        local_filepath = as_local_path(path)
        if local_filepath is None:
            return False
        return BioformatsImageData.detect_format(local_filepath)

    @property
    def pyramid_levels(self) -> list[PyramidLevel]:
        return self._reader.pyramid_levels(self._pyramid_image_index)

    @property
    def base_metadata(self) -> WsiDicomizerMetadata:
        return WsiDicomizerMetadata()

    @property
    def _pixel_format(self) -> PixelFormat:
        # Untested: no greyscale bioformats fixture in testdata. Wired for parity.
        index = self._pyramid_image_index
        return PixelFormat.from_dtype(
            self._reader.samples_per_pixel(index), self._reader.dtype(index)
        )

    @staticmethod
    def _get_image_indices(
        reader: BioformatsReader,
    ) -> tuple[int, int | None, int | None]:
        image_indices = list(range(reader.images_count))
        overview_image_index = None
        label_image_index = None

        for image_index in image_indices.copy():
            image_name = reader.image_name(image_index)
            if image_name is None:
                continue
            if "macro" in image_name.lower() or "overview" in image_name.lower():
                overview_image_index = image_index
                image_indices.remove(image_index)
            elif "label" in image_name.lower():
                label_image_index = image_index
                image_indices.remove(image_index)

        pyramid_image_index = 0
        largest_image_width = None
        for image_index in image_indices:
            image_width = reader.size(image_index).width
            if largest_image_width is None or largest_image_width < image_width:
                pyramid_image_index = image_index
                largest_image_width = image_width
        return pyramid_image_index, label_image_index, overview_image_index

    def _create_level_image_data(self, level_index: int) -> BaseDicomizerImageData:
        # The level index is the resolution index the source addressed the level
        # by in `pyramid_levels`.
        return BioformatsImageData(
            self._reader,
            self._tile_size,
            self._encoder,
            self._pyramid_image_index,
            level_index,
            self._volume_imaged_size,
        )

    def _create_label_image_data(self) -> BaseDicomizerImageData | None:
        if self._label_image_index is None:
            return None
        index = self._label_image_index
        encoder = self._encoders.for_pixel_format(
            ImageType.LABEL,
            PixelFormat.from_dtype(
                self._reader.samples_per_pixel(index),
                self._reader.dtype(index),
            ),
        )
        return BioformatsImageData(self._reader, self._tile_size, encoder, index, 0)

    def _create_overview_image_data(self) -> BaseDicomizerImageData | None:
        if self._overview_image_index is None:
            return None
        index = self._overview_image_index
        encoder = self._encoders.for_pixel_format(
            ImageType.OVERVIEW,
            PixelFormat.from_dtype(
                self._reader.samples_per_pixel(index),
                self._reader.dtype(index),
            ),
        )
        return BioformatsImageData(self._reader, self._tile_size, encoder, index, 0)

    def _create_thumbnail_image_data(self) -> BaseDicomizerImageData | None:
        # TODO support reading thumbnails from bioformats
        return None

    def close(self) -> None:
        return self._reader.close()

    @cached_property
    def _volume_imaged_size(self):
        """Return the imaged size of the volume."""
        base_level_pizel_spacing = self._reader.pixel_spacing(
            self._pyramid_image_index, 0
        )
        if base_level_pizel_spacing is None:
            return None
        base_level_size = self._reader.size(self._pyramid_image_index, 0)
        return base_level_pizel_spacing * base_level_size
