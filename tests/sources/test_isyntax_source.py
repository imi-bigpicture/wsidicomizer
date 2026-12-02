#    Copyright 2025 SECTRA AB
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
from typing import Any

import pytest
from isyntax import ISyntax
from pydicom.uid import JPEG2000
from wsidicom.codec import Jpeg2kSettings
from wsidicom.instance import ImageCriteria
from wsidicom.metadata import ImageType

from tests.conftest import test_parameters
from wsidicomizer.extras.isyntax import ISyntaxSource
from wsidicomizer.extras.isyntax.isyntax_metadata import ISyntaxMetadata
from wsidicomizer.wsidicomizer import SourceIdentifier, WsiDicomizer


@pytest.fixture
def slide(testdata_dir: Path) -> Path:
    path = testdata_dir.joinpath("slides", "isyntax", "isyntax1", "testslide.isyntax")
    if not path.exists():
        pytest.skip("isyntax test data not available")
    return path


class TestIsyntaxSource:
    @pytest.mark.parametrize(
        "isyntax_test_data", [data for data in test_parameters["isyntax"].items()]
    )
    def test_metadata_read_label(
        self, testdata_dir: Path, isyntax_test_data: tuple[str, dict[str, Any]]
    ):
        # Arrange
        file_path = testdata_dir.joinpath("slides", "isyntax", isyntax_test_data[0])
        slide = ISyntax.open(file_path)
        metadata = ISyntaxMetadata(slide)

        # Act
        label = metadata.label

        # Assert
        assert label.barcode == "             "

    def test_supports_local_path(self, slide: Path):
        # Act
        supported = ISyntaxSource.is_supported(slide)

        # Assert
        assert supported is True

    def test_supports_local_file_url(self, slide: Path):
        # Act
        supported = ISyntaxSource.is_supported(slide.as_uri())

        # Assert
        assert supported is True

    def test_does_not_support_path_on_other_filesystem(self, slide: Path):
        # The same file, reached through a cache, which ISyntaxSource cannot open
        # by name however readable it is, as it is not a local file.

        # Act
        supported = ISyntaxSource.is_supported(f"simplecache::{slide.as_uri()}")

        # Assert
        assert supported is False

    @pytest.mark.integrationtest
    def test_transcoded_label_is_encoded_by_the_criteria_of_labels(self, slide: Path):
        # Arrange
        encoding = {ImageCriteria(image_type=ImageType.LABEL): Jpeg2kSettings()}

        # Act
        with WsiDicomizer.open(
            slide,
            encoding=encoding,
            preferred_source=SourceIdentifier.ISYNTAX,
            force_transcoding=True,
        ) as wsi:
            # Assert
            assert wsi.labels is not None
            label = wsi.labels[0].default_instance.image_data
            assert label.transfer_syntax == JPEG2000
