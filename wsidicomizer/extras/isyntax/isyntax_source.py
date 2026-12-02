#    Copyright 2024 SECTRA AB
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

"""Source for reading libisyntax compatible file."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from opentile.jpeg import Jpeg
from pydicom import Dataset
from upath import UPath
from wsidicom.codec import Encoder, Transcoding
from wsidicom.codec import Settings as EncodingSettings
from wsidicom.instance import ImageCriteria
from wsidicom.metadata import Image as ImageMetadata
from wsidicom.metadata import ImageType, UidGenerator, WsiMetadata
from wsidicom.paths import as_local_path

from isyntax import ISyntax
from wsidicomizer.dicomizer_source import DicomizerSource, PyramidLevel
from wsidicomizer.encoding import PixelFormat
from wsidicomizer.extras.isyntax.isyntax_image_data import (
    ISyntaxAssociatedImageImageData,
    ISyntaxLevelImageData,
)
from wsidicomizer.extras.isyntax.isyntax_metadata import ISyntaxMetadata
from wsidicomizer.image_data import BaseDicomizerImageData
from wsidicomizer.metadata import (
    MetadataPostProcessor,
    MetadataPreProcessor,
    WsiDicomizerMetadata,
)


class ISyntaxSource(DicomizerSource):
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
        force_transcoding: bool = False,
        cache: int = 2048,
        uid_generator: UidGenerator | None = None,
        file_options: dict[str, Any] | None = None,
    ) -> None:
        """Create a new ISyntaxSource.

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
        force_transcoding: bool = False
            If to force transcoding of label and overview images.
        cache: int = 2048
            Cache size to use for ISyntax.
        uid_generator: UidGenerator | None = None
            Generator used by the source to fill metadata UIDs. `None` uses the
            default `CallableUidGenerator` backed by `pydicom.generate_uid`.
        file_options: dict[str, Any] | None = None
            Options forwarded to the fsspec filesystem when reading a fsspec
            path. Ignored by sources that only read local files.
        """
        self._slide = ISyntax.open(self._require_local_filepath(filepath), cache)
        self._force_transcoding = force_transcoding
        try:
            self._base_metadata = ISyntaxMetadata(self._slide)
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
            self._slide.close()
            raise

    @staticmethod
    def is_supported(
        path: str | Path | UPath, file_options: dict[str, Any] | None = None
    ) -> bool:
        local_filepath = as_local_path(path)
        if local_filepath is None:
            return False
        try:
            with ISyntax.open(local_filepath):
                pass
        except Exception:
            return False
        return True

    @property
    def base_metadata(self) -> WsiDicomizerMetadata:
        return self._base_metadata

    @property
    def prefer_regenerated_pyramid(self) -> bool:
        return True

    @property
    def pyramid_levels(self) -> list[PyramidLevel]:
        return [PyramidLevel(0, 0, 0)]

    def _create_level_image_data(self, level_index: int) -> BaseDicomizerImageData:
        return ISyntaxLevelImageData(
            self._slide,
            self.metadata.pyramid.image,
            self._tile_size,
            self._encoder,
            level_index,
        )

    def _create_label_image_data(self) -> BaseDicomizerImageData | None:
        label = self._slide.read_label_image_jpeg()
        if label is None:
            return None
        return self._create_associated_image_data(
            label.tobytes(), ImageType.LABEL, self.metadata.label.image
        )

    def _create_overview_image_data(self) -> BaseDicomizerImageData | None:
        overview = self._slide.read_macro_image_jpeg()
        if overview is None:
            return None
        return self._create_associated_image_data(
            overview.tobytes(),
            ImageType.OVERVIEW,
            self.metadata.overview.image if self.metadata.overview else None,
        )

    def _create_associated_image_data(
        self,
        frame: bytes,
        image_type: ImageType,
        image_metadata: ImageMetadata | None,
    ) -> ISyntaxAssociatedImageImageData:
        """Create image data of a label or overview image, with the encoder for
        the pixel format of its JPEG frame."""
        info = Jpeg.info(frame)
        pixel_format = PixelFormat(info.components, info.bit_depth)
        return ISyntaxAssociatedImageImageData(
            frame,
            self._encoders.for_pixel_format(image_type, pixel_format),
            image_type,
            image_metadata,
            self._force_transcoding,
        )

    def _create_thumbnail_image_data(self) -> BaseDicomizerImageData | None:
        return None

    def close(self) -> None:
        return self._slide.close()

    @property
    def _pixel_format(self) -> PixelFormat:
        # The iSyntax pyramid is 8-bit RGB.
        return PixelFormat(3, 8)
