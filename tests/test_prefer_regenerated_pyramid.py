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

"""Tests that converting passes the pyramid options on to the save, which
follows the source's preference unless the caller decides."""

from pathlib import Path
from typing import Any

import numpy as np
import pytest
import tifffile
from wsidicom import WsiDicom

from wsidicomizer import WsiDicomizer
from wsidicomizer.sources import TiffSlideSource


class RegeneratingSource(TiffSlideSource):
    """A source that prefers a regenerated pyramid."""

    @property
    def prefer_regenerated_pyramid(self) -> bool:
        return True


@pytest.fixture
def base_only_slide(tmp_path: Path) -> Path:
    """A 1024 pixels wide slide storing only its base level."""
    path = tmp_path / "base_only.tiff"
    tifffile.imwrite(
        path,
        np.full((1024, 1024, 3), 128, np.uint8),
        tile=(256, 256),
        photometric="rgb",
        compression="jpeg",
        resolution=(40000, 40000),
        resolutionunit="CENTIMETER",
    )
    return path


class FakeWsi:
    def __init__(self):
        self.save_kwargs: dict[str, Any] = {}

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def save(self, *args, **kwargs):
        self.save_kwargs = kwargs
        return {}


@pytest.mark.parametrize("value", [None, True, False])
def test_convert_passes_pyramid_options_to_save(
    monkeypatch: pytest.MonkeyPatch, value: bool | None
):
    # Arrange
    wsi = FakeWsi()
    monkeypatch.setattr(
        WsiDicomizer, "_create_source", classmethod(lambda cls, *a, **k: None)
    )
    monkeypatch.setattr(WsiDicomizer, "_open_wsi", staticmethod(lambda *a, **k: wsi))

    # Act
    WsiDicomizer.convert(
        "slide", "output", add_missing_levels=value, regenerate_pyramid=value
    )

    # Assert
    assert wsi.save_kwargs["add_missing_levels"] is value
    assert wsi.save_kwargs["regenerate_pyramid"] is value


@pytest.mark.unittest
@pytest.mark.parametrize(
    ["include_levels", "expected_widths"],
    [
        (None, [1024, 512, 256]),
        ([2], [256]),
        ([-1], [256]),
        ([0, 2], [1024, 256]),
    ],
)
def test_convert_follows_source_preference_for_listed_levels(
    base_only_slide: Path,
    tmp_path: Path,
    include_levels: list[int] | None,
    expected_widths: list[int],
):
    # Arrange
    output = tmp_path / "output"

    # Act
    WsiDicomizer.convert(
        base_only_slide,
        output,
        tile_size=256,
        include_levels=include_levels,
        preferred_source=RegeneratingSource,
    )

    # Assert
    with WsiDicom.open(output) as wsi:
        widths = [level.size.width for level in wsi.pyramids[0]]
    assert widths == expected_widths
