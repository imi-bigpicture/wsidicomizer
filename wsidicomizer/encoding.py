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

"""Selection of the encoders of the images of a source."""

from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property

import numpy as np
from PIL.Image import Image
from wsidicom.codec import Encoder, Jpeg2kSettings, JpegSettings, Transcoding
from wsidicom.codec import Settings as EncodingSettings
from wsidicom.instance import ImageCriteria
from wsidicom.metadata import ImageType


@dataclass(frozen=True)
class PixelFormat:
    """Samples per pixel and bits per sample of the pixels of an image."""

    samples_per_pixel: int
    bits: int

    @classmethod
    def from_dtype(
        cls, samples_per_pixel: int, dtype: np.typing.DTypeLike
    ) -> "PixelFormat":
        """Create from a sample count and the numpy dtype of a sample. Any other
        count than one is color."""
        return cls(1 if samples_per_pixel == 1 else 3, np.dtype(dtype).itemsize * 8)

    @classmethod
    def from_pillow_image(cls, image: Image) -> "PixelFormat | None":
        """Create from a Pillow image, or return None if it is not grayscale or
        RGB(A)."""
        if image.mode == "L":
            return cls(1, 8)
        if image.mode.startswith("I;16"):
            return cls(1, 16)
        if image.mode in ("RGB", "RGBA"):
            return cls(3, 8)
        return None

    def matches(self, encoder: Encoder) -> bool:
        """Return True if an encoder encodes this number of samples and bits.

        Encoding with fewer bits than the pixels have loses data, and a whole
        slide image can only state 8 or 16 bits."""
        return (
            encoder.samples_per_pixel == self.samples_per_pixel
            and encoder.bits == self.bits
        )

    def __str__(self) -> str:
        color = "grayscale" if self.samples_per_pixel == 1 else "color"
        return f"{self.bits}-bit {color}"


class EncoderSelector:
    """Selects the encoders of the images of a source, from the supplied encoder
    or settings, or from the defaults."""

    def __init__(
        self,
        encoding: (
            Encoder
            | EncodingSettings
            | Transcoding
            | Mapping[ImageCriteria, Encoder | EncodingSettings | Transcoding]
            | None
        ),
        pyramid: PixelFormat,
    ) -> None:
        """Create an encoder selector.

        Parameters
        ----------
        encoding: Encoder | EncodingSettings | Transcoding | Mapping | None
            How to encode the images: an encoder, encoder settings or a
            `Transcoding` for every image, a mapping from `ImageCriteria` to
            any of those for the images they match, or None to use the
            defaults. A `Transcoding` also states which of its images are
            transcoded when saving.
        pyramid: PixelFormat
            Pixel format of the pyramid.
        """
        self._encoding = encoding
        self._pyramid = pyramid

    @cached_property
    def pyramid_encoder(self) -> Encoder:
        """The encoder of the pyramid.

        Raises `ValueError` if the encoding supplied for the pyramid, adapted to
        its pixel format, does not match it, or if nothing is supplied and there
        is no default for the pixel format.
        """
        supplied = self._supplied_for(ImageType.VOLUME, self._pyramid)
        if supplied is None:
            return self._default_encoder(self._pyramid)
        return self._matching_encoder(supplied, self._pyramid, "slide")

    def for_pixel_format(
        self, image_type: ImageType, pixel_format: PixelFormat
    ) -> Encoder:
        """Return the encoder for an image, such as a label, that can have another
        pixel format than the pyramid.

        With a mapping, the encoding of the criteria that match the image best is
        used, and the default for the image if none match.

        Else an image with the pixel format of the pyramid, and any image when an
        encoder was supplied, uses the encoder of the pyramid. Other images use
        the supplied settings adapted to them, and the default for the image if
        there are none or they do not match it.

        Parameters
        ----------
        image_type: ImageType
            Type of the image.
        pixel_format: PixelFormat
            Pixel format of the image.

        Returns
        -------
        Encoder
            Encoder for the image.

        Raises
        ------
        ValueError
            If the encoding of matching criteria does not match the image, or if
            there is no default for its pixel format.
        """
        supplied = self._supplied_for(image_type, pixel_format)
        if isinstance(self._encoding, Mapping):
            if supplied is None:
                return self._default_encoder(pixel_format)
            return self._matching_encoder(
                supplied, pixel_format, image_type.value.lower()
            )
        if pixel_format == self._pyramid or isinstance(supplied, Encoder):
            return self.pyramid_encoder
        if supplied is not None:
            encoder = self._create_encoder(supplied, pixel_format)
            if pixel_format.matches(encoder):
                return encoder
        return self._default_encoder(pixel_format)

    def for_pillow_image(self, image_type: ImageType, image: Image) -> Encoder:
        """Return the encoder for a Pillow image, see `for_pixel_format()`. Images
        that are not grayscale or RGB(A) use the encoder of the pyramid."""
        pixel_format = PixelFormat.from_pillow_image(image)
        if pixel_format is None:
            return self.pyramid_encoder
        return self.for_pixel_format(image_type, pixel_format)

    @property
    def forced_encoding(
        self,
    ) -> (
        Encoder | EncodingSettings | Mapping[ImageCriteria, Encoder | EncodingSettings]
    ):
        """The encoding to save with to transcode every image.

        The modes that a `Transcoding` states are left out, so that the mode of
        the save applies. Without a supplied encoding it is the default, and with
        a mapping, images that no criteria match get the default for their bits.
        """
        if self._encoding is None:
            return self._default_settings(self._pyramid.bits)
        if not isinstance(self._encoding, Mapping):
            return self._without_mode(self._encoding)
        forced = {
            criteria: self._without_mode(encoding)
            for criteria, encoding in self._encoding.items()
        }
        if ImageCriteria() not in forced:
            # Only criteria more precise than these are preferred over them.
            for bits in (8, 16):
                forced.setdefault(
                    ImageCriteria(bits=bits), self._default_settings(bits)
                )
        return forced

    def _supplied_for(
        self, image_type: ImageType, pixel_format: PixelFormat
    ) -> Encoder | EncodingSettings | None:
        """Return the encoder or settings supplied for an image, or None."""
        if isinstance(self._encoding, Mapping):
            encoding = ImageCriteria.select(
                self._encoding,
                image_type,
                pixel_format.samples_per_pixel,
                pixel_format.bits,
            )
        else:
            encoding = self._encoding
        if encoding is None:
            return None
        return self._without_mode(encoding)

    def _matching_encoder(
        self,
        encoding: Encoder | EncodingSettings,
        pixel_format: PixelFormat,
        image: str,
    ) -> Encoder:
        """Return the encoder for an encoding that must match a pixel format.

        Raises `ValueError` naming the image if it does not.
        """
        encoder = self._create_encoder(encoding, pixel_format)
        if not pixel_format.matches(encoder):
            given = PixelFormat(encoder.samples_per_pixel, encoder.bits)
            raise ValueError(
                f"The given encoding does not match the {image}: it is for {given} "
                f"images, and the {image} is {pixel_format}. Leave bits and channels "
                f"out of the settings to take them from the {image}, and use a "
                "format that can encode them."
            )
        return encoder

    @staticmethod
    def _without_mode(
        encoding: Encoder | EncodingSettings | Transcoding,
    ) -> Encoder | EncodingSettings:
        """Return the settings of a `Transcoding`, or else the encoding itself."""
        if isinstance(encoding, Transcoding):
            return encoding.settings
        return encoding

    @staticmethod
    def _create_encoder(
        encoding: Encoder | EncodingSettings, pixel_format: PixelFormat
    ) -> Encoder:
        """Return an encoder as it is, or the encoder for settings adapted to a
        pixel format."""
        if isinstance(encoding, Encoder):
            return encoding
        return Encoder.create_for_settings(
            encoding.adapted_to(pixel_format.bits, pixel_format.samples_per_pixel)
        )

    def _default_encoder(self, pixel_format: PixelFormat) -> Encoder:
        """Return the default encoder for a pixel format.

        Raises `ValueError` if there is none for the pixel format.
        """
        encoder = self._create_encoder(
            self._default_settings(pixel_format.bits), pixel_format
        )
        if not pixel_format.matches(encoder):
            raise ValueError(f"There is no default encoding for {pixel_format} images.")
        return encoder

    @staticmethod
    def _default_settings(bits: int) -> EncodingSettings:
        """Return the default encoding settings for pixels of some bits.

        Always compressed (uncompressed WSI is prohibitively large) using the
        most broadly supported codec for the depth: 8-bit uses JPEG, deeper
        pixels use JPEG 2000 (JPEG is 8-bit only).
        """
        if bits > 8:
            return Jpeg2kSettings()
        return JpegSettings()
