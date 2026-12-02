# wsidicomizer changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- `max_decoded_frame_cache_size` setting, 512 MiB by default: sources that need a larger decoded frame cache than the wsidicom `decoded_frame_cache_size` setting may use up to this size.
- `encoding` of `WsiDicomizer.open()` and `convert()` also takes a `Transcoding`, and a mapping from `ImageCriteria` to encoders, encoder settings or `Transcoding`, to encode images differently by type, samples per pixel and bits. With `force_transcoding=True` every image is transcoded: the mode a `Transcoding` states is not used, and images that no criteria match get the default for their pixel format.
- `--format` of the cli also takes JSON, as text or as the path to a file, to encode images differently by type, color or grayscale and bits, for instance `[{"format": "jpeg"}, {"bits": 16, "format": "jpeg2000"}]`.

### Changed

- `WsiDicomizer` is no longer a subclass of `WsiDicom`: `WsiDicomizer.open()` returns a `WsiDicom`, which replaces `WsiDicomizer` as the type of an opened slide.
- `convert()` and the cli follow the source's pyramid preference also when levels are listed, so that for MIRAX, level `-1` is the smallest generated level.
- The Olympus VSI reader takes the acquisition datetime from metadata tag 14, read as Unix seconds in UTC and written as a timezone-aware datetime. On the slides compared it matches the `Creation Time` shown by OlyVIA. It was previously taken from the TIFF `DateTime` tag, which has no timezone. The TIFF tag is used if tag 14 is absent.
- Requires czifile 2026.11.12, which decodes JPEG XR with imagecodecs' JPEG XR codec instead of the Windows Imaging Component. The Windows Imaging Component decodes one block at a time however many threads read from it.
- The czi source keeps decoded blocks in the decoded frame cache of the source, sized in bytes, instead of a cache of its own. The cache has the size of the wsidicom `decoded_frame_cache_size` setting, or is enlarged to hold the blocks of two neighbouring rows of tiles, up to `max_decoded_frame_cache_size`. The `czi_block_cache_size` setting is removed.
- Decoded stored tiles of MIRAX slides, and of Trestle and Ventana slides whose overlapping tiles are composed, are kept in the decoded frame cache of the source instead of caches of their own, and a tile that several threads ask for at once is decoded by one of them. `MiraxReader` no longer caches decoded tiles, and its `tile_cache` argument is removed.
- The cli no longer defaults `--format` to `jpeg`. Without `--format`, `--quality`, `--subsampling` and `--optimize`, no encoding is given and the source picks one matching the pixel format of the slide, as `convert()` does. Any of `--quality`, `--subsampling` or `--optimize` selects jpeg.
- Bits and channels that the settings given as `encoding` or with the `--format` options of the cli do not give are taken from the images, so that for instance `--format jpeg2000` encodes a 16-bit grayscale slide as such. Sources accept settings as well as an `Encoder`.
- Labels, overviews and thumbnails that are encoded anew get an encoder for their own pixel format, unless an `Encoder` is given as `encoding`.
- iSyntax label and overview images take samples per pixel and photometric interpretation from the header of their JPEG frame. A frame that is not baseline 8-bit JPEG is transcoded. JPEG with YCbCr components is described as `YBR_FULL_422` whatever its subsampling, also for the tiles of Olympus VSI slides, which were `YBR_FULL` without subsampling.
- A color slide deeper than 8 bits is encoded with its bits, by default as JPEG 2000. It was previously encoded as 8-bit JPEG holding only the low byte of each sample, unless an `encoding` was given.
- The cli default for `--subsampling` is `422` instead of `420`, the subsampling of the default encoding of the sources.
- An `Encoder`, or settings with bits or channels given, that do not match the slide in color or grayscale or in bits raise `ValueError` when the slide is opened, also if the tiles of the slide would be copied without using them.

### Fixed

- Converting a grayscale slide with a grayscale label or thumbnail raised `ValueError`, as the image was stated to have three samples per pixel.
- The `--subsampling` option of the cli failed for every value, as the choices were the names of the `Subsampling` members, such as `r422`, which could not be read as a subsampling. The choices are now `444`, `422`, `420`, `411` and `440`.
- `clear_cache()` and `resize_cache()` of a slide opened with `WsiDicomizer.open()` raised `AttributeError`, as `DicomizerSource` did not create the decoded frame cache of the wsidicom `Source`.
- The cli failed to convert grayscale slides, as it always gave a color encoding.
- `force_transcoding=True` without an `encoding` copied the tiles. They are now encoded with the default encoding of the source, adapted to each image.

## [0.32.0] - 2026-11-20

### Added

- `kernels` extra, installing wsidicom-kernels for faster downsampling when building pyramids.
- Native reader for 3DHISTECH MIRAX (mrxs) files, brightfield and fluorescence, used instead of openslide. Only the base level is read and the pyramid is built from it, so `WsiDicomizer.open()` gives a single level. Slides it can not read (reduced pyramids, more than 3 fluorescence channels, tiles without recorded positions) are left to openslide.
- Trestle (`.tif`) and Ventana (`.bif`) slides, whose stored tiles overlap, through opentile. A level opentile can not serve as a plain grid is composed into non-overlapping output tiles and encoded anew. Only the base level is read and the pyramid is built from it.
- `DicomizerSource.prefer_regenerated_pyramid`, true for MIRAX, Trestle, Ventana, iSyntax and CZI.
- `--regenerate-pyramid/--keep-stored-levels` and `--no-add-missing-levels` on the cli.
- Converting with `encoding=JpegSettings(optimize=True)` also gives JPEG tiles that are copied optimized Huffman tables, without changing their pixels. `--optimize` on the cli does the same for `--format jpeg`.
- The Olympus VSI reader reads the slide identifier / barcode (metadata tag 2061) into the DICOM container identifier when the file states it; it is treated as confidential.
- The Olympus VSI reader sniffs the tile format from any present tile rather than the corner tile, so slides with a sparse level (the scanner omits tiles outside the scanned region) are read instead of failing.
- Support for Olympus VSI files (`VsiSource`, `SourceIdentifier.VSI`), reading the pyramid from the `.ets` sidecar files. The tiles are JPEG 2000 or JPEG of uniform size without overlap and are copied to DICOM without transcoding, as are the label and overview images. Files with several scanned areas (several pyramids), several channels, focal planes or time points, and files with uncompressed tiles, are not supported.

### Changed

- Requires wsidicom 0.37.
- Levels added when converting are encoded with `encoding`, also when the levels they are generated from are passed through, rather than in the encoding of those levels. Converting a JPEG 2000 slide with the default jpeg `--format` therefore gives JPEG added levels.
- `convert()` defaults `add_missing_levels` and `regenerate_pyramid` to `None`: both are applied when the source prefers a regenerated pyramid and no `include_levels` are given.
- `PixelImageData` reads regions with `get_decoded_region()`, an override of wsidicom's `ImageData.get_decoded_region()`, so its instances are plain `WsiInstance`s. `PixelWsiInstance` and `DicomizerSource._instance_cls` are removed.
- `DicomizerSource.is_supported()` only checks the file's format. A source refuses a variant it does not read by raising the new `SourceNotSupportedError` when created, and `WsiDicomizer.open()` tries the next source. Other errors are raised instead of moving on, except from OpenTile.
- The openslide vendor metadata class `MiraxMetadata` is renamed `OpenSlideMiraxMetadata`.
- `OpenSlideLikeAssociatedImageData` and `OpenSlideLikeThumbnailImageData` are replaced by `PixelAssociatedImageData` and `PixelThumbnailImageData` in `wsidicomizer.image_data`, and `OpenSlideLikeLevelImageData` builds on the new `PixelLevelImageData`. `OpenSlideLikeImageData` is removed.
- `WsiDicomizer.convert()` returns a `dict` from path to wsidicom `WsiFile` instead of a list of paths (#197). Indexing such as `created[0]` no longer works.
- Opentile sources whose tiles are not transcoded give the byte ranges of their tiles, so that `read_encoded_tile()` of an opened slide reads a tile with a single read from the file.
- The `openslide` extra installs openslide-bin, and on Windows the openslide source uses it instead of requiring the openslide DLL in `Path` or `OPENSLIDE`.

### Fixed

- A file that a source opened but then refused was left open, keeping it locked on Windows until garbage collection. `WsiDicomizer.open` now closes the source when building the `WsiDicomizer` fails, and the opentile, tiffslide, openslide, czi, isyntax and bioformats sources close their file when their own initialisation fails.

## [0.31.0] - 2026-09-28

### Added

- `Study Date` and `Study Time` are now taken from the datetime a source file states it was imaged at, for the formats that state one. User-supplied metadata still overrides them.

### Changed

- Importing wsidicomizer no longer changes pydicom's global configuration. It used to make pydicom raise on invalid values and switch on `config.future_behavior()` for the whole process. Values are now checked by wsidicom on the datasets it writes, as set by its `dicom_value_validation` setting, without touching pydicom's configuration.
- A JPEG 2000 image whose colour transform was applied outside the codestream (no multiple component transform, e.g. Aperio 33003) with subsampled chroma is now passed through as `YBR_FULL_422` rather than `YBR_FULL`, as CP-2650 allows for JPEG 2000. `YBR_FULL` is kept for such images without subsampling.
- wsidicomizer states its own contributing equipment in the default metadata layer rather than appending it after the merge. Contributing equipment stated in `metadata` is kept alongside it, and stating contributing equipment in `default_metadata` is what leaves it out. `DicomizerSource.default_metadata` reports the defaults in force rather than only the ones passed in, and is no longer `None`.
- `--quality` is no longer truncated to a whole number for jpeg2000 and htjpeg2000, whose levels are a signal-to-noise ratio in dB. `--quality 0.5` now means 0.5 dB rather than lossless; use `--quality 0` for lossless.
- wsidicomizer now logs through a logger per module (`logging.getLogger(__name__)`) instead of the root logger, so its output can be configured and filtered independently of the rest of the application.

### Fixed

- An openslide or tiffslide file with no vendor, or a vendor without a format of its own, got no image coordinate system and so the wsidicom default of 180° at (25, 50) mm, showing it upside down. Such files are now placed by the `WsiFormat.GENERIC` defaults: 0° at (0, 0) mm.
- Contributing equipment given in `metadata` or `default_metadata` was dropped by the merge, so it never reached the converted file. Every layer's is now kept, in the order the layers contributed: it records who contributed rather than one value of many, so a layer adds to it rather than overriding it.
- A czi that did not state an acquisition time, microscope, objective or application raised `ValueError` while reading its metadata, so a valid file could not be opened for want of metadata that is optional. What the file leaves out is now left unset. A czi that states no readable scaling likewise reports the missing pixel spacing when the image data is created, rather than while reading the metadata.
- Levels of an openslide or tiffslide file that map to the same pyramid index were discarded without notice, keeping whichever came last. Each level left out is now logged.
- A malformed `openslide.bounds-x`/`bounds-y` raised `ValueError` while opening, and a malformed `openslide.objective-power` did the same. The image is now placed by the format defaults, and the objective power left out, as for an absent property. A malformed `openslide.mpp-x`/`mpp-y` still refuses to open, since the image data requires a pixel spacing, but the value that could not be read is now logged.
- Asking for a source whose extra is not installed (e.g. `--source openslide` without openslide) raised a bare `KeyError` instead of saying which extra is missing.
- The label and overview of an openslide or tiffslide file were not given the acquisition datetime the file states, so they were written with the wsidicom default of 1970-01-01 (#190). They are now dated like the pyramid, as with opentile.
- An ndpi file opened with openslide or tiffslide was placed by the format defaults. It is now placed from the offset from the slide centre that the file states, as with opentile.
- A file that opentile detects but fails to open aborted source selection instead of falling through to the remaining sources, so a file another source could read failed to open at all.
- `--quality 0` on the cli was silently ignored and the default used instead, because `0` is falsy. It is now honoured, so `--quality 0` gives lossless jpeg2000 as `Jpeg2kSettings` documents.
- `ISyntaxSource.is_supported` closes the iSyntax handle it opens for format detection, instead of leaving the native close to `__del__` of the discarded object.
- Reading an all-background region from an openslide, tiffslide or iSyntax source returned a blank frame with its width and height transposed, so a non-square region came back with the wrong shape. Square regions were unaffected, as was conversion, which only ever requests square tiles.
- Merging a list module (e.g. `optical_paths`) discarded both `metadata` and `default_metadata` entirely when the source stated none of its own (an empty `base`), such as an iSyntax file with a user-supplied objective power. The item count for merging by position is now taken from whichever of the three layers is longest, rather than always from `base`.

### Removed

- The default output folder. `output_path` on `WsiDicomizer.convert` and `--output` on the cli are now required. The default was a folder next to the source named after it, which named the source's own data for formats that keep their image data in a folder of that name (e.g. MIRAX, where `slide.mrxs` sits beside `slide/`), and otherwise wrote the converted images into the source directory without being asked.

## [0.30.0] - 2026-08-17

### Added

- Keyword-only `settings` parameter on `WsiDicomizer.open` and `convert`, taking a wsidicom `Settings` used for that call instead of the process-wide default.
- `Settings` (immutable) and `get_settings`, `set_default_settings` and `use_settings` for configuring wsidicomizer. `Settings` extends the wsidicom `Settings` (every wsidicom setting is available) and nests per-source settings (`opentile`); `set_default_settings` and `open`/`convert`'s `settings` argument drive all layers.
- `concatenation` parameter on `WsiDicomizer.convert`, and `--concatenate-frames` / `--concatenate-bytes` CLI options, splitting each level into concatenated SOP Instances of at most that many frames, or bytes of pixel data.
- Label barcode from opentile files (ndpi, philips tiff and ventana) is mapped to DICOM Barcode Value.
- Label barcode from the `openslide.barcode` property is mapped to DICOM Barcode Value. The property is produced by openslide 4.0.1 and later, and is omitted for files without a barcode.
- `output_file_options` parameter on `WsiDicomizer.convert`, for when the output is on another filesystem than the input. Defaults to `file_options`, which is otherwise used for both.
- The CLI takes fsspec urls for `--input` and `--output`, and `--file-options` / `--output-file-options` for configuring the filesystems they are on, given as JSON objects.
- `metadata_pre_processor` on `WsiDicomizer.open` and `convert`: changes the metadata read from the file before `metadata` and `default_metadata` are merged into it. When `include_confidential` is False the metadata is given with confidential metadata already removed.
- Files read through the opentile source that hold more than one pyramid are refused with `NotImplementedError`; converting several pyramids is not yet supported.

### Changed

- Updated the `openslide-python` requirement to `>=1.4.6` (exports the barcode property name).
- Ndpi levels are placed on the slide using the file's offset from the slide center instead of the format default corner.
- `WsiDicomizer.convert` returns the created files as `UPath` instead of `str`, configured with the output file options so that they can be opened as returned.
- A file on the local filesystem given as a `file://` or `local://` url is now read by the sources that only read local files (openslide, czi, isyntax, bioformats), instead of being declined for not being a plain path.
- `WsiDicomizer.convert` allows the output folder to exist, as long as it is empty. It previously had to not exist.

### Fixed

- Opening a file of a format that opentile reads but wsidicomizer has no image coordinate system defaults for raised `KeyError` instead of placing the images using the generic defaults.
- `WsiDicomizer.convert` to an fsspec output path applied the file options to the writing but not to the creation of the output folder, and did not detect an existing output on filesystems without directories (object stores), where creating a folder for a key prefix does nothing.

### Removed

- The mutable `settings` global (`settings.<field> = ...`). Change the process-wide default with `set_default_settings(Settings(...))` instead.

## [0.29.0] - 2026-07-17

### Added

- The CLI now supports a `--version` flag reporting the installed wsidicomizer version, and a `--versions` flag reporting wsidicomizer together with its key dependencies (`wsidicom`, `opentile`, source readers, and codecs).

### Changed

- Replaced use of Pillow image with numpy arrays, to match changes in wsidicom.

### Fixed

- JPEG 2000 levels whose colour transform was applied outside the codestream (no multi-component transform, e.g. Aperio `APERIO_JP2000_YCBC` / 33003) are now written with `PhotometricInterpretation` `YBR_FULL` instead of `YBR_ICT`. `YBR_ICT`/`YBR_RCT` are now only used when the codestream actually carries the irreversible/reversible multi-component transform (e.g. Aperio 33005), as required by PS3.5 8.2.4. The bitstream is still passed through unchanged.

## [0.28.1] - 2026-07-10

### Fixed

- Converted non-label instances (VOLUME, OVERVIEW, THUMBNAIL) no longer produce a Slide Label module missing the required Type 2 `BarcodeValue`, which failed DICOM validation.

## [0.28.0] - 2026-07-10

### Added

- The optical path `ColorSpace` (0028,2002) is now populated from the source's embedded ICC profile description.
- Converted files now record wsidicomizer as contributing equipment (`ContributingEquipmentSequence`, `(0018,A001)`), documenting that the file was produced by a conversion tool rather than acquired directly by the scanner. The item uses purpose `(109103, DCM, "Modifying Equipment")`, manufacturer and model name `wsidicomizer`, the wsidicomizer version, and the conversion date and time. The scanner's own `Manufacturer`/`ManufacturerModelName` in the General Equipment module are left untouched.
- Slide label text from opentile sources is now written to the DICOM Slide Label module (`LabelText`), omitted when `include_confidential` is `False`.
- openslide and tiffslide sources now populate model name, serial number, software versions, acquisition datetime, series description, container identifier, and objective numerical aperture from vendor-specific property keys (aperio, hamamatsu, leica, mirax, philips, trestle, ventana, and generic tiff), where available.

### Changed

- The default optical path identifier is now `1` instead of `0`.

### Fixed

- Aperio JPEG 2000 levels with the `APERIO_JP2000_YCBC` (33003) compression are now passed through losslessly as JPEG 2000 (`YBR_ICT`) instead of being transcoded to lossy JPEG Baseline.
- JPEG 2000 levels from `OpenTile` sources (svs, ndpi, ...) are now written with the transfer syntax matching the codestream wavelet: reversible (5/3) streams use `JPEG2000Lossless` (`YBR_RCT`) and irreversible (9/7) streams use `JPEG2000` (`YBR_ICT`). Previously all were written as the irreversible `JPEG2000`.
- The transfer syntax for `OpenTile` sources is now resolved from the parsed codestream (`TiffImage.encoded_info`) instead of the raw compression code. Unexpected codestreams (non-baseline JPEG, extended JPEG 2000, ...) now fall through to transcoding instead of risking a mislabeled transfer syntax.
- Corrected image orientation for `mrxs` so that label is at the bottom.
- Corrected image orientation for `svs` overview image to match the level orientation.

## [0.27.0] - 2026-06-24

### Added

- Objective lens power is now populated in the optical path (`ObjectiveLensPower`, `(0048,0112)`) for SVS and NDPI (via opentile) and for openslide/tiffslide sources that report `objective-power` (#207).
- `WsiDicomizer.convert()` and the CLI gained a `regenerate_pyramid` flag (`--regenerate-pyramid`). When set, only the base level is read from the source and every other written level is re-derived by downsampling from it.
- `WsiDicomizer.convert()` gained an `instance_split` parameter (`InstanceSplit` flag), exposed on the CLI as `--split-focal-planes` and `--split-optical-paths`, controlling whether optical paths and/or focal planes are written as separate instances.

### Changed

- The default encoder now matches each source's pixel format instead of always being RGB JPEG. When `encoding`/`encoder` is `None` (the default), the source picks a fitting codec: RGB is unchanged (JPEG/YBR), 8-bit greyscale uses JPEG, and deeper greyscale uses JPEG 2000.
- Updated the `czifile` requirement to `>=2026.3.12` (previously capped at `<2020.0.0`).
- Updated the minimum Python version to `>=3.12` (required by czifile 2026).

## [0.26.1] - 2026-06-17

### Fixed

- Updated the `opentile` requirement to `>=0.22.0,<0.23.0` to pick up bug fixes.

## [0.26.0] - 2026-06-17

### Added

- Improved control of uid generation in `WsiDicomizer.open()` and `WsiDicomizer.convert()` by use of an user-supplied `UidGenerator` or `CallableUidGenerator`.

### Changed

- Updated the `tiffslide` requirement to `>=3.0.0` (migrates to zarr 3).
- Updated the minimum Python version to `>=3.11` (required by tiffslide 3).
- Updated the `czifile` requirement to `>=2019.7.2.3` (compatible with the newer tifffile required by tiffslide 3).
- Moved `imagecodecs` from a required to an optional dependency, with the upper bound relaxed from `<2025.0.0` to unbounded.

### Fixed

- Unexpected transcoding in `convert()` when `encoding` is specified without `force_transcoding=True`. The `encoding` argument is now used as the fallback encoder for images that cannot be passed through, not as a forced target format. Notably this means that bare CLI invocations now pass tiles through unchanged for sources whose native transfer syntax is DICOM-compatible. Use `force_transcoding=True` to re-encode all tiles to the specified encoding.
- `OpenTileSource` now falls back to `settings.default_tile_size` when `tile_size=None`, matching the behavior of the other region-reading sources. Has no effect for non-NDPI files where the source tile size is always used.
- Clarified `tile_size` documentation: the parameter has no effect on sources that read native tiles (`OpenTile` non-NDPI, `ISyntax`).

## [0.25.0] - 2026-05-22

### Changed

- Default image coordinate system (origin and rotation) for source files that do not specify image position, derived per WSI format. The image is placed at the matching corner of a standard slide.

### Fixed

- Memory leak from `lru_cache` on instance methods in the bioformats and czi readers keeping every opened file alive for the lifetime of the process; these caches are now per-instance and released with the instance.

## [0.24.0] - 2025-12-09

### Added

- Parameter `force_transcoding` to `convert()` to control if to force transcoding even if selected `encoding` has the same transfer syntax as the image data.

### Fixed

- Do not force unneeded transcoding when using cli.

### Changed

- Changed from poetry to uv.

## [0.23.1] - 2025-09-30

### Fixed

- Default orientation for isyntax label images.

## [0.23.0] - 2025-09-29

### Added

- Option `--source` to cli for selecting what source to use.

### Changed

- Metadata model updated to match `WsiDicom`. `image` and `optical_paths` moved to new `Pyramid` model.

### Removed

- `BioformatsDicomizer` and corresponding cli. Use `WsiDicomizer` and the standard cli with source identifier `SourceIdentifier.BIOFORMATS` instead.

### Fixed

- Fixed missing inclusion of `FrameOfReferenceUID` and `DimensionOrganizationSequence`/`DimensionOrganizationUID` when specified in metadata.
- Remove color dimensions when reading grayscale image data from `TiffSlideLevelImageData`.

## [0.22.1] - 2025-06-07

### Fixed

- Incorrect imaged size for openslide like levels.
- Update `tiffslide` to 2.5.1 to avoid incompatibility with zarr 3.

## [0.22.0] - 2025-05-15

### Added

- Support for multiple focal planes for files read with `OpenTile` source.

### Fixed

- Only converting the highest focal plane for files read with `OpenTile` source.

## [0.21.1] - 2025-05-14

### Fixed

- Crop thumbnails in files opened with `TiffSlide` and `OpenSlide` based on bounds properties.

## [0.21.0] - 2025-04-25

### Changed

- `TotalPixelMatrixOriginSequence` changed to (0, 0) for `OpenTile`-source as previous parsing of image offset was not correct.

### Fixed

- `ImagedVolumeWidth` and `ImagedVolumeHeight` are now equal across levels.

## [0.20.0] - 2025-03-29

### Added

- Parameter `include_thumbnail` to `save()`.

### Fixed

- Ensure that thumbnail instances have pixel spacing set.

## [0.19.0] - 2025-03-13

### Changed

- Barcode from iSyntax source used as `BarcodeValue` instead of `LabelText`.

### Fixed

- Non-assigned variable error when no barcode from iSyntax source.
- Pixel spacing parsing for some tiff formats.

## [0.18.0] - 2025-02-18

### Added

- `metadata_post_processor` parameter to  `open()` and `convert()` methods of `WsiDicomizer` to enable additional metadata processing.

### Changed

- Default bioformats version from bsd-6.12.0 to bsd-9.0.1.

### Fixed

- Typo in `__init__()` of `TiffSlideThumbnailImageData`.

## [0.17.0] - 2025-01-30

### Added

- Conversion of thumbnail images.

### Fixed

- Setting of `LossyImageCompression`, `LossyImageCompressionRatio`, and `LossyImageCompressionMethod` when image data requires transcoding.
- Correct `LossyImageCompressionRatio` for `OpenTileImageData`.

## [0.16.0] - 2025-01-29

### Added

- Support for reading isyntax files using pyisyntax.

### Fixed

- Reading correct image size in pyramid series in Bioformats reader.
- Skip non-dyadic pyramid series in Bioformats reader.
- Missing values in `LossyImageCompressionRatio` and `LossyImageCompressionMethod` when converting without re-encoding.
- Pin zarr to <3.0 to fix import exception.

## [0.15.1] - 2025-01-07

### Fixed

- Update of wsidicom dependency to 0.22.0 to fix openslide compatibility.
- Parsing of acquisition datetime for czi-files with zone designation with Python <3.11.

## [0.15.0] - 2024-10-21

### Added

- Support for pydicom 3.0. This requires Python >3.10.

### Removed

- Support for Python 3.9.
- Support for pydicom <3.

### Changed

- Unpinned requirement for numpy to support numpy 2.

## [0.14.2] - 2024-07-01

### Fixed

- Update opentile version to fix missing file handle closing.

## [0.14.1] - 2024-05-07

### Fixed

- Fix stripes with missing image data for czi source.
- Fix possible cache deadlock for czi source.

## [0.14.0] - 2024-04-15

### Added

- Added `add_missing_levels` parameter to cli.

### Fixed

- Missing ´label` parameter in bioformats cli.
- Change to empty `WsiDicomizerMetadata` for bioformat source.

## [0.13.2] - 2024-03-20

### Fixed

- Missing handling of pyramid index when creating WsiInstance using create_instance().

## [0.13.1] - 2024-02-22

### Fixed

- Updated version of `WsiDicom` to 0.20.1 to fix missing to close file handle.

## [0.13.0] - 2024-02-15

### Added

- Support for incorporating ICC profiles from source image if available. This is currently limited to images read by the `OpenTile` and `OpenSlide` source, and only for supported formats (primarily `Aperio svs`).

- If no ICC profile is present in the source file or the provided metadata, an empty profile will be used if the photometric interpretation requires it for DICOM compatibility. This behavior can be disabled with `settings.insert_icc_profile_if_missing = False`

## [0.12.1] - 2024-01-12

### Fixed

- Fixed missing support for Python 3.12.

## [0.12.0] - 2024-01-12

### Changed

- Replaced `Dataset` based metadata by `modules`-parameter to `open()` and `convert()` with metadata models from `WsiDicom`. Use the `metadata`-parameter to define metadata that should override any metadata found in the source file, and the`default_metadata`-parameter to define metadata that should be used if no other metadata is defined.

### Fixed

- Fixed fetching empty tile regions with tiffslide and openslide.

## [0.11.0] - 2023-12-10

### Changed

- Use `Encoder` from wsidicom for encoding data.
- Moved `include_levels`, `include_label`, and `include_overview` parameters to `save()`.

### Removed

- Support for Python 3.8

## [0.10.2] - 2023-09-01

### Fixed

- Update dependency requirements to allow newer tifffile and imagecodecs.

## [0.10.1] - 2023-07-06

### Fixed

- Incorrect tile size returned by BioformatsImageData _get_tile() on edge tiles.

## [0.10.0] - 2023-06-30

### Changed

- Relaxed python requirement to >= 3.8.
- Bumped wsidicom and opentil versions.
- Restricted pydicom version to < 2.4.
- Openslide library detection now also detects `libopenslide-1.dll`.

### Fixed

- Incorrect detection off blank tiles in the tiffslide source.

## [0.9.3] - 2023-05-17

### Fixed

- Fixed missing label argument in cli.
- Fixed documentation of encoding quality for jpeg 2000 and handling of > 1000 quality settings as lossless in cli.
- Removed duplicate cli code.

## [0.9.2] - 2023-05-11

### Fixed

- Fixed error in readme regarding installation of extras.
- Fixed documentation of encoding quality for jpeg 2000 and handling of > 1000 quality settings as lossless.

## [0.9.1] - 2023-04-16

### Fixed

- Fixed entrypoints for cli.

## [0.9.0] - 2023-04-03

### Added

- Added Bioformats as a optional source.
- Added TiffSlide as a source.

### Changed

- Refactoring to match new Source-pattern in wsidicom.
- Openslide is now an optional dependency that needs to be specifically installed.

## [0.8.0] - 2023-03-21

### Added

- Set image offset from opentile and openslide properties.
- Parameter to change label to given image.

## [0.7.0] - 2023-02-13

### Added

- Parameter to change label to given image.

### Changed

- Refactored to enable re-use of instance creation methods.

## [0.6.0] - 2023-01-25

### Changed

- Added Python 3.11 as supported version.

## [0.5.1] - 2023-01-16

### Fixed

- Fixed changelog date.

## [0.5.0] - 2023-01-16

### Changed

- include_levels now takes a list of level indices instead of pyramid levels.
- Do not overwrite metadata in base dataset with metadata from file.

## [0.4.0] - 2022-12-13

### Added

- Script for downloading test images.
- Parameters for selectiong offset table in convert() and in CLI.

### Fixed

- Handling of OpenSlide images without slide background color.

## [0.3.1] - 2022-09-09

### Fixed

- Support for openslide-python 1.2.

## [0.3.0] - 2022-06-30

### Added

- Block cache for reading czi files to avoid multiple decompressions.

### Changed

- Set background color for czi files based on photometric interpretation.

### Fixed

- Focal plane and image size parsing for czi files.

## [0.2.0] - 2022-05-23

### Added

- Missing attributes for DICOM compatibility.
- \_\_version__ added.

### Changed

- Drop support for Python 3.7.
- Photometric interpreration changed to YBR_FULL_422 for (non-monochrome) jpeg and YBR_ICT or YBR_RCT for jpeg 2000.
- 420 subsampling as default when re-encoding jpeg.

### Fixed

- Correct naming of X/YOffsetInSlideCoordinateSystem attribute.
- Spelling errors.

## [0.1.3] - 2022-02-14

### Changed

- Allow None as pixelspacing.
- Use 512 px as default tile size.

### Fixed

- Encoding of non-8 bit data to jpeg.
- Do not set z to default [0.0].

## [0.1.2] - 2021-12-02

### Changed

- Fix colorspace issue and codec for jpeg2000 encoding.
- Use image bounds if available from Openslide.
- Use background color from Openslide when removing alpha.
- Use Pillow for alpha removal instead of numpy.

## [0.1.1] - 2021-12-02

### Changed

- Updated README.md to new way of opening files as WsiDicom object.

## [0.1.0] - 2021-12-02

### Added

- Initial release of wsidicomizer

[Unreleased]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.32.0..HEAD
[0.32.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.31.0..v0.32.0
[0.31.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.30.0..v0.31.0
[0.30.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.29.0..v0.30.0
[0.29.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.28.1..v0.29.0
[0.28.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.28.0..v0.28.1
[0.28.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.27.0..v0.28.0
[0.27.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.26.1..v0.27.0
[0.26.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.26.0..v0.26.1
[0.26.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.25.0..v0.26.0
[0.25.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.24.0..v0.25.0
[0.24.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.23.1..v0.24.0
[0.23.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.23.0..v0.23.1
[0.23.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.22.1..v0.23.0
[0.22.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.22.0..v0.22.1
[0.22.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.21.1..v0.22.0
[0.21.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.21.0..v0.21.1
[0.21.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.20.0..v0.21.0
[0.20.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.19.0..v0.20.0
[0.19.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.18.0..v0.19.0
[0.18.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.17.0..v0.18.0
[0.17.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.16.0..v0.17.0
[0.16.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.15.1..v0.16.0
[0.15.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.15.0..v0.15.1
[0.15.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.14.2..v0.15.0
[0.14.2]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.14.1..v0.14.2
[0.14.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.14.0..v0.14.1
[0.14.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.13.2..v0.14.0
[0.13.2]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.13.1..v0.13.2
[0.13.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.13.0..v0.13.1
[0.13.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.12.1..v0.13.0
[0.12.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.12.0..v0.12.1
[0.12.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.11.0..v0.12.0
[0.11.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.10.2..v0.11.0
[0.10.2]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.10.1..v0.10.2
[0.10.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.10.0..v0.10.1
[0.10.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.9.3..v0.10.0
[0.9.3]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.9.2..v0.9.3
[0.9.2]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.9.1..v0.9.2
[0.9.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.9.0..v0.9.1
[0.9.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.8.0..v0.9.0
[0.8.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.7.0..v0.8.0
[0.7.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.6.0..v0.7.0
[0.6.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.5.1..v0.6.0
[0.5.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.5.0..v0.5.1
[0.5.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.4.0..v0.5.0
[0.4.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.3.1..v0.4.0
[0.3.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.3.0..v0.3.1
[0.3.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.2.0..v0.3.0
[0.2.0]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.1.3..v0.2.0
[0.1.3]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.1.2..v0.1.3
[0.1.2]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.1.1..v0.1.2
[0.1.1]: https://github.com/imi-bigpicture/wsidicomizer/compare/v0.1.0..v0.1.1
[0.1.0]: https://github.com/imi-bigpicture/wsidicomizer/tree/v0.1.0
