#    Copyright 2021 SECTRA AB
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

import json
import math
import os
from enum import Enum
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from typing import Any

import click
from upath import UPath
from wsidicom import ConcatenationByBytes, ConcatenationByFrames, InstanceSplit
from wsidicom.codec import Transcoding
from wsidicom.codec.settings import (
    HTJpeg2000Settings,
    Jpeg2kSettings,
    JpegSettings,
    JpegXlSettings,
    Settings,
    Subsampling,
)
from wsidicom.file import OffsetTableType
from wsidicom.instance import ImageCriteria
from wsidicom.metadata import ImageType
from wsidicom.metadata.schema.json.wsi import WsiMetadataJsonSchema
from wsidicom.metadata.wsi import WsiMetadata
from wsidicom.options import TranscodingMode

from wsidicomizer.errors import SourceNotSupportedError
from wsidicomizer.wsidicomizer import SourceIdentifier, WsiDicomizer


class CliEncodingsOptions(Enum):
    JPEG = "jpeg"
    JPEG2000 = "jpeg2000"
    HTJPEG2000 = "htjpeg2000"
    JPEGXL = "jpegxl"


# The subsamplings of jpeg, as `Subsampling.from_string()` takes them.
_SUBSAMPLINGS = [item.name.removeprefix("R") for item in Subsampling]

# Distribution names (not import names) of the packages wsidicomizer is tightly
# coupled to: core, source readers, and codecs. Optional ones may be absent.
_VERSION_PACKAGES = [
    "wsidicomizer",
    "wsidicom",
    "opentile",
    "pydicom",
    "tiffslide",
    "tifffile",
    "imagecodecs",
    "czifile",
    "openslide-python",
    "pyisyntax",
]


def _print_versions(ctx: click.Context, _param: click.Parameter, value: bool):
    if not value or ctx.resilient_parsing:
        return
    width = max(len(name) for name in _VERSION_PACKAGES)
    for name in _VERSION_PACKAGES:
        try:
            installed = version(name)
        except PackageNotFoundError:
            installed = "not installed"
        click.echo(f"{name.ljust(width)}  {installed}")
    ctx.exit()


@click.command()
@click.version_option(package_name="wsidicomizer")
@click.option(
    "--versions",
    is_flag=True,
    is_eager=True,
    expose_value=False,
    callback=_print_versions,
    help="Show versions of wsidicomizer and its key dependencies, then exit.",
)
@click.option(
    "-i",
    "--input",
    "input_path",
    type=str,
    required=True,
    help=(
        "Path to input wsi file. Can be an fsspec url (e.g. s3://bucket/key) "
        "for sources that read through fsspec (opentile, tiffslide)."
    ),
)
@click.option(
    "-o",
    "--output",
    "output_path",
    type=str,
    required=True,
    help=(
        "Path to output folder. Must not already exist, or be an empty "
        "folder. Can be an fsspec url."
    ),
)
@click.option(
    "-t",
    "--tile-size",
    type=int,
    default=512,
    help=(
        "Output tile size (same for width and height). Has no effect on "
        "sources that read native tiles (opentile non-NDPI, isyntax)."
    ),
)
@click.option(
    "-m",
    "--metadata",
    type=click.Path(exists=True, path_type=Path),
    help=("Path to json metadata that will override metadata from source image file."),
)
@click.option(
    "-d",
    "--default-metadata",
    type=click.Path(exists=True, path_type=Path),
    help="Path to json metadata that will be used as default values.",
)
@click.option(
    "-l",
    "--levels",
    type=int,
    multiple=True,
    help=(
        "Pyramid levels to include, if not all. E.g. 0 1 for base and "
        "first pyramid layer. If missing levels are added, they are counted "
        "too. Can be specified multiple times."
    ),
)
@click.option(
    "--add-missing-levels/--no-add-missing-levels",
    default=None,
    help=(
        "Add missing dyadic levels up to the single tile level, or not. Default: "
        "add them if the format prefers a regenerated pyramid (MIRAX, Trestle, "
        "Ventana, iSyntax, CZI)."
    ),
)
@click.option(
    "--regenerate-pyramid/--keep-stored-levels",
    default=None,
    help=(
        "Read only the base level from the source and re-derive every other "
        "written level by downsampling from it, or keep the levels stored in "
        "the file. Default: regenerate if the format prefers it (MIRAX, "
        "Trestle, Ventana, iSyntax, CZI)."
    ),
)
@click.option(
    "--split-focal-planes",
    is_flag=True,
    help="Write a separate instance per focal plane.",
)
@click.option(
    "--split-optical-paths",
    is_flag=True,
    help="Write a separate instance per optical path.",
)
@click.option(
    "--concatenate-frames",
    type=int,
    default=None,
    help="Split each level into concatenated instances of at most this many frames "
    "each. Mutually exclusive with --concatenate-bytes.",
)
@click.option(
    "--concatenate-bytes",
    type=str,
    default=None,
    help="Split each level into concatenated instances whose pixel data is at most "
    "this size each (e.g. for DICOMweb STOW size limits). A plain byte count, "
    "optionally with a binary suffix: '5000000', '500KB', '100M', '2GB'. Mutually "
    "exclusive with --concatenate-frames.",
)
@click.option(
    "--label",
    type=click.Path(exists=True, path_type=Path),
    help="Optional label image to use instead of label found in file.",
)
@click.option("--no-label", is_flag=True, help="If not to include label")
@click.option("--no-overview", is_flag=True, help="If not to include overview")
@click.option(
    "--no-confidential", is_flag=True, help="If not to include confidential metadata"
)
@click.option(
    "-w",
    "--workers",
    type=int,
    default=os.cpu_count(),
    help="Number of worker threads to use",
)
@click.option(
    "--chunk-size",
    type=int,
    default=100,
    help="Number of tiles to give each worker at a time",
)
@click.option(
    "--format",
    "encoding_format",
    type=str,
    default=None,
    metavar="FORMAT|JSON|FILE",
    help=(
        "Encoding to use if lossless conversion not possible or if forcing "
        "transcoding. Either a format (jpeg, jpeg2000, htjpeg2000 or jpegxl), "
        "which encodes the color or grayscale and the bits of the slide, where "
        "jpeg can not encode 16 bits. Or JSON, as text or as the path to a file, "
        "to encode images differently: an object, or a list of objects, each with "
        "'format' and optionally 'quality', 'subsampling' (as --subsampling, "
        "jpeg only), 'optimize' (true or false, jpeg only), 'image' (volume, "
        "label, overview or thumbnail), 'color' (true or false), 'bits' (8 or 16) "
        "and 'transcode' (match, always or when_required). 'image', 'color' and "
        "'bits' say which "
        "images an object is for, the one matching an image best is used, and "
        "images that none match get the default. --force-transcoding transcodes "
        "every image, whatever 'transcode' says. "
        "Default: jpeg for 8-bit images, jpeg2000 for deeper ones. Giving "
        "--quality, --subsampling or --optimize without --format selects jpeg."
    ),
)
@click.option(
    "--quality",
    type=float,
    default=None,
    help=(
        "Quality to use for encoding. What it means depends on --format: for "
        "jpeg a 0-100 quality factor, not recommended above 95; for jpeg2000 "
        "and htjpeg2000 a signal-to-noise ratio in dB, where 0 is lossless "
        "and fractional values are allowed; for jpegxl a level from -100 to "
        "100, where 100 is lossless."
    ),
)
@click.option(
    "--subsampling",
    type=click.Choice(_SUBSAMPLINGS),
    default=None,
    help=(
        "Subsampling option if using jpeg for encoding. Use '444' "
        "for no subsampling, '422' for 2x1 subsampling, and '420' for "
        "2x2 subsampling. Default: '422'."
    ),
)
@click.option(
    "--optimize",
    is_flag=True,
    help=(
        "Encode jpeg with Huffman tables optimized for each tile, which makes "
        "the files smaller. Jpeg tiles that are passed through are also "
        "optimized, without changing their pixels. Only for --format jpeg."
    ),
)
@click.option(
    "--force-transcoding",
    is_flag=True,
    help="If to force transcoding even if lossless conversion possible.",
)
@click.option(
    "--offset-table",
    type=click.Choice(
        [OffsetTableType.BASIC, OffsetTableType.EXTENDED, OffsetTableType.EMPTY],
        case_sensitive=False,
    ),
    default=OffsetTableType.BASIC,
    help=("Offset table to use."),
)
@click.option(
    "--source",
    type=click.Choice(SourceIdentifier, case_sensitive=False),
    default=None,
    help=(
        "Source library to use for reading the input file. If not specified, "
        "the library will be chosen based on file type."
    ),
)
@click.option(
    "--file-options",
    type=str,
    default=None,
    help=(
        "Options for the fsspec filesystem the input is read from, as a JSON "
        "object, e.g. '{\"anon\": true}'. Also used for the output, unless "
        "--output-file-options is given."
    ),
)
@click.option(
    "--output-file-options",
    type=str,
    default=None,
    help=(
        "Options for the fsspec filesystem the output is written to, as a JSON "
        "object. Use when the output is on another filesystem than the input."
    ),
)
def main(
    input_path: str,
    output_path: str,
    tile_size: int,
    metadata: Path | None,
    default_metadata: Path | None,
    levels: tuple[int, ...],
    add_missing_levels: bool | None,
    regenerate_pyramid: bool | None,
    split_focal_planes: bool,
    split_optical_paths: bool,
    concatenate_frames: int | None,
    concatenate_bytes: str | None,
    label: Path | None,
    no_label: bool,
    no_overview: bool,
    no_confidential: bool,
    workers: int,
    chunk_size: int,
    encoding_format: str | None,
    quality: float | None,
    subsampling: str | None,
    optimize: bool,
    force_transcoding: bool,
    offset_table: OffsetTableType,
    source: SourceIdentifier | None,
    file_options: str | None,
    output_file_options: str | None,
):
    """Convert compatible wsi file to DICOM.

    The cli only supports a subset of the functionality of the WsiDicomizer
    class. For more advanced usage, use the class directly.
    """
    loaded_file_options = _load_file_options(file_options, "--file-options")
    loaded_output_file_options = _load_file_options(
        output_file_options, "--output-file-options"
    )
    if not UPath(input_path, **(loaded_file_options or {})).exists():
        raise click.BadParameter(
            f"Input path {input_path} does not exist.", param_hint="--input"
        )

    # Load metadata if provided
    loaded_metadata = None
    if metadata:
        loaded_metadata = _load_metadata(metadata)

    loaded_default_metadata = None
    if default_metadata:
        loaded_default_metadata = _load_metadata(default_metadata)

    # Convert levels tuple to list or None
    include_levels = list(levels) if levels else None

    instance_split = InstanceSplit.NONE
    if split_focal_planes:
        instance_split |= InstanceSplit.FOCAL_PLANE
    if split_optical_paths:
        instance_split |= InstanceSplit.OPTICAL_PATH

    if concatenate_frames is not None and concatenate_bytes is not None:
        raise click.UsageError(
            "Use at most one of --concatenate-frames / --concatenate-bytes."
        )
    concatenation = None
    try:
        if concatenate_frames is not None:
            concatenation = ConcatenationByFrames(concatenate_frames)
        elif concatenate_bytes is not None:
            concatenation = ConcatenationByBytes(concatenate_bytes)
    except ValueError as error:
        raise click.UsageError(str(error)) from error

    # Create the encoding, or leave the source to pick one matching the slide
    loaded_format = None if encoding_format is None else _load_format(encoding_format)
    has_format_options = quality is not None or subsampling is not None or optimize
    if isinstance(loaded_format, dict):
        if has_format_options:
            raise click.UsageError(
                "--quality, --subsampling and --optimize can not be used with JSON "
                "in --format."
            )
        encoding = loaded_format
    else:
        if loaded_format is None and has_format_options:
            loaded_format = CliEncodingsOptions.JPEG
        if optimize and loaded_format != CliEncodingsOptions.JPEG:
            raise click.UsageError("--optimize is only for --format jpeg.")
        encoding = (
            None
            if loaded_format is None
            else _create_encoding_settings(
                loaded_format, quality, subsampling, optimize
            )
        )

    try:
        WsiDicomizer.convert(
            filepath=input_path,
            output_path=output_path,
            metadata=loaded_metadata,
            default_metadata=loaded_default_metadata,
            tile_size=tile_size,
            add_missing_levels=add_missing_levels,
            regenerate_pyramid=regenerate_pyramid,
            include_levels=include_levels,
            include_label=not no_label,
            include_overview=not no_overview,
            include_confidential=not no_confidential,
            workers=workers,
            chunk_size=chunk_size,
            encoding=encoding,
            force_transcoding=force_transcoding,
            offset_table=offset_table,
            instance_split=instance_split,
            concatenation=concatenation,
            label=label,
            preferred_source=source,
            file_options=loaded_file_options,
            output_file_options=loaded_output_file_options,
        )
    except SourceNotSupportedError as error:
        message = str(error)
        if error.__cause__:
            message = f"{message}: {error.__cause__}"
        raise click.ClickException(message) from error


def _create_encoding_settings(
    encoding_format: CliEncodingsOptions,
    quality: float | None = None,
    subsampling: str | None = None,
    optimize: bool = False,
) -> Settings:
    """Create encoding settings for a format. Bits and channels are not set, so
    that they are taken from the images.

    Parameters
    ----------
    encoding_format: CliEncodingsOptions
        Format to create settings for.
    quality: float | None = None
        Quality to encode with, whose meaning depends on the format. If None, the
        default of the cli for the format.
    subsampling: str | None = None
        Subsampling to use for jpeg. If None, 422.
    optimize: bool = False
        If to optimize the Huffman tables of jpeg.

    Returns
    -------
    Settings
        Settings for the format.
    """
    if encoding_format == CliEncodingsOptions.JPEG:
        subsampling_enum = (
            Subsampling.from_string(subsampling)
            if subsampling is not None
            else Subsampling.R422
        )
        return JpegSettings(
            quality=int(quality) if quality is not None else 80,
            subsampling=subsampling_enum,
            optimize=optimize,
        )
    # A jpeg2000 level is a signal-to-noise ratio in dB, so a fractional value is
    # meaningful and is passed through rather than truncated.
    if encoding_format == CliEncodingsOptions.JPEG2000:
        return Jpeg2kSettings(levels=[quality if quality is not None else 80])
    if encoding_format == CliEncodingsOptions.HTJPEG2000:
        return HTJpeg2000Settings(levels=[quality if quality is not None else 80])
    if encoding_format == CliEncodingsOptions.JPEGXL:
        return JpegXlSettings(level=int(quality) if quality is not None else 90)
    raise ValueError(f"Unsupported encoding format {encoding_format}")


def _load_format(
    value: str,
) -> CliEncodingsOptions | dict[ImageCriteria, Settings | Transcoding]:
    """Parse the value of --format.

    Parameters
    ----------
    value: str
        Name of a format, or JSON as text or as the path to a file, holding an
        entry or a list of entries.

    Returns
    -------
    CliEncodingsOptions | dict[ImageCriteria, Settings | Transcoding]
        The format, or the encodings of the entries for the images they match.
    """
    formats = {option.value: option for option in CliEncodingsOptions}
    if value.lower() in formats:
        return formats[value.lower()]
    text = value
    if not value.lstrip().startswith(("[", "{")):
        try:
            if not Path(value).is_file():
                raise click.BadParameter(
                    f"{value} is not a format ({', '.join(formats)}), JSON, or a file.",
                    param_hint="--format",
                )
            text = Path(value).read_text(encoding="utf-8-sig")
        except (OSError, UnicodeError) as exception:
            raise click.BadParameter(
                f"Could not read {value}: {exception}", param_hint="--format"
            ) from exception
    try:
        loaded = json.loads(text, object_pairs_hook=_load_json_object)
    except ValueError as exception:
        raise click.BadParameter(
            f"Could not parse {value} as JSON: {exception}", param_hint="--format"
        ) from exception
    entries = loaded if isinstance(loaded, list) else [loaded]
    if not entries:
        raise click.BadParameter(f"No entries in {value}.", param_hint="--format")
    encodings: dict[ImageCriteria, Settings | Transcoding] = {}
    for entry in entries:
        try:
            criteria, encoding = _load_format_entry(entry)
            if criteria in encodings:
                raise ValueError("Another entry is for the same images.")
        except ValueError as error:
            raise click.BadParameter(
                f"{error} In entry {json.dumps(entry)}.", param_hint="--format"
            ) from error
        encodings[criteria] = encoding
    return encodings


def _load_format_entry(entry: Any) -> tuple[ImageCriteria, Settings | Transcoding]:
    """Parse an entry of the JSON of --format.

    Parameters
    ----------
    entry: Any
        The entry, as loaded from JSON.

    Returns
    -------
    tuple[ImageCriteria, Settings | Transcoding]
        Which images the entry is for, and how to encode them.

    Raises
    ------
    ValueError
        If the entry is not valid.
    """
    if not isinstance(entry, dict):
        raise ValueError("An entry must be an object.")
    jpeg_keys = ("subsampling", "optimize")
    keys = ("format", "quality", *jpeg_keys, "image", "color", "bits", "transcode")
    unknown = [key for key in entry if key not in keys]
    if unknown:
        raise ValueError(
            f"Unknown key {', '.join(unknown)}, the keys are {', '.join(keys)}."
        )
    quality = entry.get("quality")
    if quality is not None and type(quality) not in (int, float):
        raise ValueError("quality must be a number.")
    if type(quality) is float and not math.isfinite(quality):
        raise ValueError("quality must be a finite number.")
    optimize = entry.get("optimize")
    if optimize is not None and type(optimize) is not bool:
        raise ValueError("optimize must be true or false.")
    subsampling = _load_choice(
        entry, "subsampling", {name: name for name in _SUBSAMPLINGS}
    )
    color = entry.get("color")
    if color is not None and type(color) is not bool:
        raise ValueError("color must be true or false.")
    bits = entry.get("bits")
    if bits is not None and type(bits) is not int:
        raise ValueError("bits must be an integer.")
    encoding_format = _load_choice(
        entry, "format", {option.value: option for option in CliEncodingsOptions}
    )
    if encoding_format is None:
        raise ValueError("format is required.")
    for key in jpeg_keys:
        if encoding_format != CliEncodingsOptions.JPEG and entry.get(key) is not None:
            raise ValueError(f"{key} is only for jpeg.")
    criteria = ImageCriteria(
        image_type=_load_choice(
            entry, "image", {item.name.lower(): item for item in ImageType}
        ),
        samples_per_pixel=None if color is None else 3 if color else 1,
        bits=bits,
    )
    settings = _create_encoding_settings(
        encoding_format, quality, subsampling, bool(optimize)
    )
    mode = _load_choice(
        entry, "transcode", {item.name.lower(): item for item in TranscodingMode}
    )
    if mode is None:
        return criteria, settings
    return criteria, Transcoding(settings, mode)


def _load_choice[ChoiceType](
    entry: dict[str, Any], key: str, choices: dict[str, ChoiceType]
) -> ChoiceType | None:
    """Return the choice named by a key of an entry, or None if it has no value."""
    value = entry.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or value.lower() not in choices:
        raise ValueError(f"{key} must be one of {', '.join(choices)}.")
    return choices[value.lower()]


def _load_json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """Create a JSON object, raising `ValueError` if a key is given twice."""
    loaded: dict[str, Any] = {}
    for key, value in pairs:
        if key in loaded:
            raise ValueError(f"Key {key} is given twice.")
        loaded[key] = value
    return loaded


def _load_file_options(options: str | None, hint: str) -> dict[str, Any] | None:
    """Parse filesystem options given as a JSON object."""
    if options is None:
        return None
    try:
        loaded = json.loads(options)
    except json.JSONDecodeError as exception:
        raise click.BadParameter(
            f"Could not parse {options} as JSON.", param_hint=hint
        ) from exception
    if not isinstance(loaded, dict):
        raise click.BadParameter(
            f"Expected {options} to be a JSON object.", param_hint=hint
        )
    return loaded


def _load_metadata(filepath: Path) -> WsiMetadata:
    with open(filepath) as json_file:
        metadata = WsiMetadataJsonSchema().loads(json_file.read())
        assert isinstance(metadata, WsiMetadata)
        return metadata


if __name__ == "__main__":
    main()
