#    Copyright 2021, 2022, 2023, 2025 SECTRA AB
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

"""Source for reading openslide compatible file."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydicom import Dataset
from upath import UPath
from wsidicom.codec import Encoder, Transcoding
from wsidicom.codec import Settings as EncodingSettings
from wsidicom.geometry import Size
from wsidicom.instance import ImageCriteria
from wsidicom.metadata import UidGenerator
from wsidicom.metadata.wsi import WsiMetadata
from wsidicom.paths import as_local_path

from wsidicomizer.encoding import PixelFormat
from wsidicomizer.extras.openslide.openslide import (
    PROPERTY_NAME_BACKGROUND_COLOR,
    PROPERTY_NAME_BARCODE,
    PROPERTY_NAME_BOUNDS_HEIGHT,
    PROPERTY_NAME_BOUNDS_WIDTH,
    PROPERTY_NAME_BOUNDS_X,
    PROPERTY_NAME_BOUNDS_Y,
    PROPERTY_NAME_MPP_X,
    PROPERTY_NAME_MPP_Y,
    PROPERTY_NAME_OBJECTIVE_POWER,
    PROPERTY_NAME_VENDOR,
    OpenSlide,
)
from wsidicomizer.extras.openslide.openslide_image_data import (
    OpenSlideLevelImageData,
)
from wsidicomizer.image_data import BaseDicomizerImageData
from wsidicomizer.metadata import MetadataPostProcessor, MetadataPreProcessor
from wsidicomizer.sources.openslide_like import (
    OpenSlideLikeProperties,
    OpenSlideLikeSource,
)
from wsidicomizer.sources.openslide_like.openslide_like_metadata import (
    OpenSlideLikeMetadata,
)


class OpenSlideSource(OpenSlideLikeSource):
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
        uid_generator: UidGenerator | None = None,
        file_options: dict[str, Any] | None = None,
    ) -> None:
        """Create a new OpenSlideSource.

        Parameters
        ----------
        filepath: UPath
            Path to the file.
        encoder: Encoder
        encoder: Encoder | EncodingSettings | Transcoding | Mapping | None
            Encoder to use. Pyramid is always re-encoded using the encoder.
            If None, the source picks a default matching its pixel format.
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
        uid_generator: UidGenerator | None = None
            Generator used by the source to fill metadata UIDs. `None` uses the
            default `CallableUidGenerator` backed by `pydicom.generate_uid`.
        file_options: dict[str, Any] | None = None
            Options forwarded to the fsspec filesystem when reading a fsspec
            path. Ignored by sources that only read local files.
        """
        self._slide = OpenSlide(self._require_local_filepath(filepath))
        try:
            properties = OpenSlideLikeProperties(
                background_color=self._slide.properties.get(
                    PROPERTY_NAME_BACKGROUND_COLOR
                ),
                bounds_x=self._slide.properties.get(PROPERTY_NAME_BOUNDS_X),
                bounds_y=self._slide.properties.get(PROPERTY_NAME_BOUNDS_Y),
                bounds_width=self._slide.properties.get(PROPERTY_NAME_BOUNDS_WIDTH),
                bounds_height=self._slide.properties.get(PROPERTY_NAME_BOUNDS_HEIGHT),
                objective_power=self._slide.properties.get(
                    PROPERTY_NAME_OBJECTIVE_POWER
                ),
                vendor=self._slide.properties.get(PROPERTY_NAME_VENDOR),
                mpp_x=self._slide.properties.get(PROPERTY_NAME_MPP_X),
                mpp_y=self._slide.properties.get(PROPERTY_NAME_MPP_Y),
                barcode=self._slide.properties.get(PROPERTY_NAME_BARCODE),
                raw_properties=dict(self._slide.properties),
            )
            super().__init__(
                filepath=filepath,
                properties=properties,
                level_downsamples=self._slide.level_downsamples,
                level_dimensions=self._slide.level_dimensions,
                associated_images=self._slide.associated_images,
                base_metadata=OpenSlideLikeMetadata(
                    properties,
                    self._slide.color_profile,
                    Size(*self._slide.level_dimensions[0]),
                ),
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

    def close(self) -> None:
        return self._slide.close()

    @property
    def _pixel_format(self) -> PixelFormat:
        # OpenSlide always presents 8-bit RGB.
        return PixelFormat(3, 8)

    @staticmethod
    def is_supported(
        path: str | Path | UPath, file_options: dict[str, Any] | None = None
    ) -> bool:
        local_filepath = as_local_path(path)
        if local_filepath is None:
            return False
        return OpenSlide.detect_format(str(local_filepath)) is not None

    def _create_level_image_data(self, level_index: int) -> BaseDicomizerImageData:
        return OpenSlideLevelImageData(
            self._slide,
            self._blank_color,
            self._base_level_offset,
            self._base_level_size,
            self.metadata.pyramid.image,
            level_index,
            self._tile_size,
            self._encoder,
        )
