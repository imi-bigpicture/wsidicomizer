# *wsidicomizer*

*wsidicomizer* is a Python library for opening WSIs in proprietary formats and optionally convert them to DICOM. The aims of the project are:

- Provide read support for various proprietary formats.
- Provide lossless conversion for files supported by opentile.
- Provide 'as good as possible' conversion for other formats.
- Simplify the encoding of WSI metadata into DICOM.

## Supported formats

*wsidicomizer* currently supports the following formats:

- Aperio svs (lossless)
- Hamamatsu ndpi (lossless)
- Philips tiff (lossless)
- Zeiss czi (lossy)
- 3DHISTECH mrxs, brightfield and fluorescence (lossy)
- Trestle tif (lossless base level where opentile re-grids it, otherwise lossy)
- Ventana bif (lossy), and already-stitched Ventana tif (lossless base level)
- Olympus vsi (lossless)
- Optional: Formats supported by Bioformats (lossy)

The native mrxs reader composes the overlapping camera tiles. Slides it can not read (reduced pyramids, more than three fluorescence channels, tiles without recorded positions) are passed to the `openslide` extra, if installed.

Olympus vsi files with several scanned areas, channels, focal planes or time points, or with uncompressed tiles, are not supported.

With the `openslide` extra the following formats are also supported:

- Leica scn (lossy)
- Sakura svslide (lossy)
- Hamamatsu vms, vmu (lossy)

The `bioformats` extra by default enables lossy support for the [BSD-licensed Bioformat formats](https://docs.openmicroscopy.org/bio-formats/8.0.1/supported-formats.html).

The `isyntax` extra enables lossy single-thread support for isynax files.

For czi, isyntax, mrxs, Trestle and Ventana only the base level is read from the file. The lower-resolution levels are instead created from the base level, which `convert()` and `save()` do by default. `WsiDicomizer.open()` gives the base level only. Trestle and Ventana bif tiles overlap their neighbours; tiles opentile can not serve as a plain grid are composed into non-overlapping tiles and encoded anew.

## Installation

***Install wsidicomizer from pypi***

```console
pip install wsidicomizer
```

***Alternative install wsidicomizer from conda***

```console
conda install -c conda-forge wsidicomizer
```

See [Openslide support](#openslide-support) and [Bioformats support](#bioformats-support) for how to install optional extras.

For faster pyramid generation, install the `kernels` extra, which installs wsidicom-kernels:

```console
pip install wsidicomizer[kernels]
```

## Important note

Please note that this is an early release and the API is not frozen yet. Function names and functionality is prone to change.

## Requirements

*wsidicomizer* requires python >=3.12 and uses numpy, pydicom, wsidicom, opentile, tiffslide, czifile, click, and universal-pathlib.

## Basic cli-usage

***Convert a wsi-file into DICOM using cli-interface***

```console
wsidicomizer -i 'path_to_wsi_file' -o 'path_to_output_folder'
```

### Options

Run `wsidicomizer --help` for the options of the cli.

Using the no-confidential-flag properties according to [DICOM Basic Confidentiality Profile](https://dicom.nema.org/medical/dicom/current/output/html/part15.html#table_E.1-1) are not included in the output file. Properties otherwise included are currently:

- Acquisition DateTime
- Device Serial Number

### Encoding

Image data is copied from the source file when possible. Otherwise it is encoded, by default as jpeg if 8-bit and as jpeg2000 if deeper. `--format` and `--quality` choose another encoding (see `--help`), and `--force-transcoding` encodes all images. For example, to encode all images as lossless HTJ2K:

```console
wsidicomizer -i 'path_to_wsi_file' -o 'path_to_output_folder' --format htjpeg2000 --quality 0 --force-transcoding
```

To encode images differently, give `--format` an entry or a list of entries in JSON, as a file or as text. This `encoding.json` uses jpeg for 8-bit color images, lossless jpeg2000 for the label, and jpeg2000 for the rest:

```json
[
  {"format": "jpeg2000"},
  {"color": true, "bits": 8, "format": "jpeg", "quality": 90},
  {"image": "label", "format": "jpeg2000", "quality": 0}
]
```

```console
wsidicomizer -i 'path_to_wsi_file' -o 'path_to_output_folder' --format encoding.json
```

These keys select the images of an entry. An entry without them is for all images:

| Key | Value |
|---|---|
| `image` | `volume`, `label`, `overview` or `thumbnail` |
| `color` | `true` for color images, `false` for grayscale |
| `bits` | `8` or `16` |

These keys set its encoding:

| Key | Value |
|---|---|
| `format` (required) | `jpeg`, `jpeg2000`, `htjpeg2000` or `jpegxl` |
| `quality` | A number, as for `--quality` |
| `subsampling` | For jpeg: `"444"`, `"422"` (default), `"420"`, `"411"` or `"440"` |
| `optimize` | For jpeg: `true` to optimize the Huffman tables |
| `transcode` | `when_required` (default) transcodes only images that can't be copied, `match` also images in another transfer syntax than `format`, and `always` all images. `--force-transcoding` overrides it |

If several entries match an image, `image` counts more than `color`, which counts more than `bits`. Unmatched images get the default. The entry for an image must be able to encode it: jpeg can't encode 16 bits.

## Basic usage

***Create metadata (Optional)***

```python
from wsidicom.conceptcode import (
    AnatomicPathologySpecimenTypesCode,
    ContainerTypeCode,
    SpecimenCollectionProcedureCode,
    SpecimenEmbeddingMediaCode,
    SpecimenFixativesCode,
    SpecimenSamplingProcedureCode,
    SpecimenStainsCode,
)
from wsidicom.metadata import (
    Collection,
    Embedding,
    Equipment,
    Fixation,
    Label,
    Patient,
    Sample,
    Series,
    Slide,
    SlideSample,
    Specimen,
    Staining,
    Study,
)
from wsidicomizer.metadata import WsiDicomizerMetadata

study = Study(identifier="Study identifier")
series = Series(number=1)
patient = Patient(name="FamilyName^GivenName")
label = Label(text="Label text")
equipment = Equipment(
    manufacturer="Scanner manufacturer",
    model_name="Scanner model name",
    device_serial_number="Scanner serial number",
    software_versions=["Scanner software versions"],
)

specimen = Specimen(
    identifier="Specimen",
    extraction_step=Collection(method=SpecimenCollectionProcedureCode("Excision")),
    type=AnatomicPathologySpecimenTypesCode("Gross specimen"),
    container=ContainerTypeCode("Specimen container"),
    steps=[Fixation(fixative=SpecimenFixativesCode("Neutral Buffered Formalin"))],
)

block = Sample(
    identifier="Block",
    sampled_from=[specimen.sample(method=SpecimenSamplingProcedureCode("Dissection"))],
    type=AnatomicPathologySpecimenTypesCode("tissue specimen"),
    container=ContainerTypeCode("Tissue cassette"),
    steps=[Embedding(medium=SpecimenEmbeddingMediaCode("Paraffin wax"))],
)

slide_sample = SlideSample(
    identifier="Slide sample",
    sampled_from=block.sample(method=SpecimenSamplingProcedureCode("Block sectioning")),
)

slide = Slide(
    identifier="Slide",
    stainings=[
        Staining(
            substances=[
                SpecimenStainsCode("hematoxylin stain"),
                SpecimenStainsCode("water soluble eosin stain"),
            ]
        )
    ],
    samples=[slide_sample],
)
metadata = WsiDicomizerMetadata(
    study=study,
    series=series,
    patient=patient,
    equipment=equipment,
    slide=slide,
    label=label,
)
```

***Convert a wsi-file into DICOM using python-interface***

```python
from wsidicomizer import WsiDicomizer

created_files = WsiDicomizer.convert(
    filepath=path_to_wsi_file,
    output_path=path_to_output_folder,
    metadata=metadata,
    tile_size=tile_size,
)
```

`convert()` returns the created files as a dictionary from path to a description of the file, as written. A pyramid level is described by a `WsiLevelFile`, a thumbnail by a `WsiThumbnailFile`, and a label or overview by a `WsiAssociatedFile`, all from `wsidicom`. For example, to find the label that was written:

```python
from wsidicom.metadata import ImageType

labels = [
    path
    for path, created_file in created_files.items()
    if created_file.image_type == ImageType.LABEL
]
```

***Choose how to encode the images.***

`encoding` takes encoder settings or an encoder, or a mapping from `ImageCriteria` to these to encode images differently by type, samples per pixel and bits:

```python
from wsidicom.codec import Jpeg2kSettings, JpegSettings
from wsidicom.instance import ImageCriteria
from wsidicom.metadata import ImageType
from wsidicomizer import WsiDicomizer

created_files = WsiDicomizer.convert(
    filepath=path_to_wsi_file,
    output_path=path_to_output_folder,
    encoding={
        ImageCriteria(): Jpeg2kSettings(),
        ImageCriteria(samples_per_pixel=3, bits=8): JpegSettings(quality=90),
        ImageCriteria(image_type=ImageType.LABEL): Jpeg2kSettings(levels=[0]),
    },
)
```

As under [Encoding](#encoding), images are copied when possible, the most specific criteria are used, and unmatched images get the default. Settings take the bits and channels they don't give from the image. `JpegSettings` can't encode 16 bits.

To transcode images that could be copied, wrap settings in a `Transcoding`, on its own or in the mapping. `TranscodingMode.MATCH` transcodes images in another transfer syntax than the settings, and `ALWAYS` all images. `force_transcoding=True` transcodes all images, whatever the mode.

```python
from wsidicom.codec import JpegSettings, Transcoding
from wsidicom.options import TranscodingMode
from wsidicomizer import WsiDicomizer

created_files = WsiDicomizer.convert(
    filepath=path_to_wsi_file,
    output_path=path_to_output_folder,
    encoding=Transcoding(JpegSettings(), TranscodingMode.MATCH),
)
```

***Import a wsi file as a WsiDicom object.***

```python
from wsidicomizer import WsiDicomizer

wsi = WsiDicomizer.open(path_to_wsi_file)
region = wsi.read_region((1000, 1000), 6, (200, 200))
wsi.close()
```

***Configure a single open or conversion with settings.***

`open()` and `convert()` take a keyword-only `settings` argument used for that call instead of the process-wide default. The wsidicomizer `Settings` extends the wsidicom `Settings` — so every wsidicom setting (e.g. `pyramid_resampling_filter`) is available alongside wsidicomizer's own (e.g. `default_tile_size`) — and nests per-source settings such as `opentile`:

```python
from wsidicomizer import Settings, WsiDicomizer
from opentile.config import Settings as OpenTileSettings

wsi = WsiDicomizer.open(
    path_to_wsi_file,
    settings=Settings(
        strict_uid_check=True,  # wsidicom setting
        pyramid_resampling_filter="box",  # wsidicom setting
        default_tile_size=1024,  # wsidicomizer setting
        opentile=OpenTileSettings(ndpi_frame_cache=64),  # opentile source setting
    ),
)
```

To change the process-wide default instead, use `set_default_settings(Settings(...))` (it also updates the wsidicom and opentile defaults the `Settings` carries).

## Metadata handling

The `open()` and `convert()` methods of `WsiDicomizer` takes three parameters that are important for inserting additional metadata into the DICOM dataset of the converted image:

- `metadata`
- `default_metadata`
- `metadata_post_processor`

### Metadata merging

When creating the DICOM dataset, the metadata provided in the `metadata` and `default_metadata` parameters are merged with metadata that is parsed from the source image file, with the following descending preference:

1. Metadata from the `metadata` parameter
2. Metadata from the source image
3. Metadata from the `default_metadata` parameter

For example:

- `equipment` in the `metadata`-parameter metadata will override the `equipment` metadata from the source image (if present).
- `optical_paths` in the `default_metadata`-parameter metadata will be overridden by any `optical_paths` present in the `metadata` parameter metadata or source image metadata.

Note that merging is also performed on nested metadata, e.g. `focus_method` in an `Image` can be merged from the different sources.

### Metadata post processing

After the metadata merge a pydicom `Dataset` is created from the result. Additional post processing can be performed using the `metadata_post_processor` parameter. This can be another `Dataset`, in which case the merged dataset is updated with (i.e. overwritten by) the provided dataset:

```python
from pydicom import Dataset

dataset = Dataset()
dataset.PatientAge = "042Y"

WsiDicomizer.convert(
    filepath=path_to_wsi_file,
    output_path=path_to_output_folder,
    metadata_post_processor=dataset,
)
```

For more complex processing a callback function that takes the merged `Dataset` and `WsiMetadata` as parameters and returns an updated `Dataset` can be used:

```python
from pydicom import Dataset
from wsidicom.metadata import WsiMetadata


def metadata_post_processor(dataset: Dataset, metadata: WsiMetadata) -> Dataset:
    dataset.PatientAge = "042Y"
    return dataset


WsiDicomizer.convert(
    filepath=path_to_wsi_file,
    output_path=path_to_output_folder,
    metadata_post_processor=metadata_post_processor,
)
```

### JSON metadata

WsiDicom provides methods for serializing and deserialising metadata to and from JSON. This is useful for example for providing metadata when performing conversion using the cli. As there is not yet any documentation on the JSON schema, the simplest way to produce metadata in the JSON-format is to first construct it in Python and then calling the provided serializer:

```python
import json
from wsidicom.metadata.schema.json import WsiMetadataJsonSchema

metadata = WsiDicomizerMetadata(
    study=study,
    series=series,
    patient=patient,
    equipment=equipment,
    slide=slide,
    label=label,
)
with open("metadata.json", "w") as f:
    json.dump(WsiMetadataJsonSchema().dump(metadata), f, indent=4)
```

## Openslide support

### Installation

Support for reading images using Openslide c library can optionally be enabled by installing *wsidicomizer* with the `openslide` extra:

```console
pip install wsidicomizer[openslide]
```

The extra also installs openslide-bin, which provides the OpenSlide library, so it does not need to be installed separately. Other ways to install OpenSlide are described at <https://openslide.org/download/>.

## Bioformats support

### Installation

Support for reading images using Bioformats java library can optionally be enabled by installing *wsidicomizer* with the `bioformats` extra:

```console
pip install wsidicomizer[bioformats]
```

The `bioformats` extra enables usage of the `bioformats` module.The required Bioformats java library (jar-file) is downloaded automatically when the module is imported using [scyjava](https://github.com/scijava/scyjava).

### Using

As the Bioformats library is a java library it needs to run in a java virtual machine (JVM). A JVM is started automatically when the `bioformats` module is imported. The JVM can´t be restarted in the same Python inteprenter, and is therefore left running once started. If you want to shutdown the JVM (without closing the Python inteprenter) you can call the shutdown_jvm()-method:

```python
import scyjava

scyjava.shutdown_jvm()
```

Due to the need to start a JVM, the `bioformats` module is not imported when using the default `WsiDicomzer`-class unless `SourceIdentifier.BIOFORMATS` is used as preferred_source:

```python
from wsidicomizer import SourceIdentifier, WsiDicomizer

with WsiDicomizer.open(
    "input file", preferred_source=SourceIdentifier.BIOFORMATS
) as wsi:
    ...
```

### Bioformats version

The Bioformats java library is available in two versions, one with BSD and one with GPL2 license, and can read several [WSI formats](https://bio-formats.readthedocs.io/en/v8.3.0/supported-formats.html). However, most formats are only available in the GPL2 version. Due to the licensing incompatibility between Apache 2.0 and GPL2, *wsidicomizer* is distributed with a default setting of using the BSD licensed library. The loaded Biformats version can be changed by the user by setting the `BIOFORMATS_VERSION` environmental variable from the default value `bsd:8.3.0`.

## Limitations

Files with z-stacks or multiple focal paths are currently fully not supported.

## Other DICOM python tools

- [pydicom](https://pydicom.github.io/)
- [highdicom](https://github.com/MGHComputationalPathology/highdicom)
- [wsidicom](https://github.com/imi-bigpicture/wsidicom)

## Contributing

We welcome any contributions to help improve this tool for the WSI DICOM community!

We recommend first creating an issue before creating potential contributions to check that the contribution is in line with the goals of the project. To submit your contribution, please issue a pull request on the imi-bigpicture/wsidicomizer repository with your changes for review.

Our aim is to provide constructive and positive code reviews for all submissions. The project relies on gradual typing and roughly follows PEP8. However, we are not dogmatic. Most important is that the code is easy to read and understand.

## Acknowledgement

*wsidicomizer*: Copyright 2021 Sectra AB, licensed under Apache 2.0.

This project is part of a project that has received funding from the Innovative Medicines Initiative 2 Joint Undertaking under grant agreement No 945358. This Joint Undertaking receives support from the European Union’s Horizon 2020 research and innovation programme and EFPIA. IMI website: <www.imi.europa.eu>
