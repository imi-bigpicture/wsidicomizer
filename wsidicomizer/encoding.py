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

from dataclasses import dataclass
from functools import cached_property

import numpy as np
from PIL.Image import Image
from wsidicom.codec import Encoder, Jpeg2kSettings, JpegSettings
from wsidicom.codec import Settings as EncodingSettings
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
        self, encoding: Encoder | EncodingSettings | None, pyramid: PixelFormat
    ) -> None:
        """Create an encoder selector.

        Parameters
        ----------
        encoding: Encoder | EncodingSettings | None
            Supplied encoder or encoding settings, or None to use the defaults.
        pyramid: PixelFormat
            Pixel format of the pyramid.
        """
        self._encoding = encoding
        self._pyramid = pyramid

    @cached_property
    def pyramid_encoder(self) -> Encoder:
        """The encoder of the pyramid.

        Raises `ValueError` if nothing is supplied and there is no default for the
        pixel format, or if the supplied encoder, or the settings adapted to the
        pixel format, do not match it.
        """
        if self._encoding is None:
            return self._default_encoder(self._pyramid)
        encoder = self._create_encoder(self._encoding, self._pyramid)
        if not self._pyramid.matches(encoder):
            encoding = PixelFormat(encoder.samples_per_pixel, encoder.bits)
            raise ValueError(
                f"The given encoding does not match the slide: it is for {encoding} "
                f"images, and the slide is {self._pyramid}. Leave bits and channels "
                "out of the settings to take them from the slide, and use a format "
                "that can encode them."
            )
        return encoder

    def for_pixel_format(
        self, image_type: ImageType, pixel_format: PixelFormat
    ) -> Encoder:
        """Return the encoder for an image, such as a label, that can have another
        pixel format than the pyramid.

        An image with the pixel format of the pyramid, and any image when an
        encoder was supplied, uses the encoder of the pyramid. Else the supplied
        settings are adapted to the image, and the default for the image is used
        if there are none or they do not match it.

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
        """
        if pixel_format == self._pyramid or isinstance(self._encoding, Encoder):
            return self.pyramid_encoder
        if self._encoding is not None:
            encoder = self._create_encoder(self._encoding, pixel_format)
            if pixel_format.matches(encoder):
                return encoder
        return self._default_encoder(pixel_format)

    def for_pillow_image(self, image_type: ImageType, image: Image) -> Encoder:
        """Return the encoder for an image, see `for_pixel_format()`. Images that
        are not grayscale or RGB(A) use the encoder of the pyramid."""
        pixel_format = PixelFormat.from_pillow_image(image)
        if pixel_format is None:
            return self.pyramid_encoder
        return self.for_pixel_format(image_type, pixel_format)

    @property
    def default_settings(self) -> EncodingSettings:
        """Settings of the encoding used if none is supplied, without bits and
        channels, so that they can be adapted to each image."""
        return self._default_settings(self._pyramid.bits)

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
