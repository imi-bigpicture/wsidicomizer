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

"""Tests for the scanner properties of the MIRAX Slidedat.ini."""

from pathlib import Path
from textwrap import dedent

import pytest

from wsidicomizer.sources.mirax.reader.slidedat import Slidedat


@pytest.mark.unittest
class TestSlidedat:
    @staticmethod
    def write_slidedat(folder: Path, content: str) -> Slidedat:
        """Write a Slidedat.ini to a folder and return it parsed."""
        folder.joinpath("Slidedat.ini").write_text(dedent(content))
        return Slidedat(folder)

    @pytest.mark.parametrize(
        ["written", "expected"],
        [
            ("1,9,0,3", "1.9.0.3"),
            ("1.9.0.3", "1.9.0.3"),
            ("Pannoramic, 1,9", "Pannoramic, 1.9"),
        ],
    )
    def test_software_version_has_dots(
        self, tmp_path: Path, written: str, expected: str
    ):
        # Arrange
        slidedat = self.write_slidedat(
            tmp_path,
            f"""
            [GENERAL]
            SLIDE_ID=1
            [NONHIERLAYER_0_SECTION]
            SCANNER_SOFTWARE_VERSION={written}
            """,
        )

        # Act
        versions = slidedat.software_versions

        # Assert
        assert versions == [expected]

    def test_hardware_version_is_read_outside_general(self, tmp_path: Path):
        # Arrange
        slidedat = self.write_slidedat(
            tmp_path,
            """
            [GENERAL]
            SLIDE_ID=1
            [NONHIERLAYER_0_SECTION]
            SCANNER_HARDWARE_VERSION=v0.5
            """,
        )

        # Act
        version = slidedat.scanner_hardware_version

        # Assert
        assert version == "v0.5"

    def test_missing_scanner_properties_are_none(self, tmp_path: Path):
        # Arrange
        slidedat = self.write_slidedat(
            tmp_path,
            """
            [GENERAL]
            SLIDE_ID=1
            """,
        )

        # Act & Assert
        assert slidedat.software_versions is None
        assert slidedat.scanner_hardware_version is None
