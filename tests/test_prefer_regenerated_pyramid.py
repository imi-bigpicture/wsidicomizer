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

"""Tests that saving and converting follow a source's preference for
regenerating the pyramid unless the caller decides."""

from typing import Any

import pytest
from wsidicom import WsiDicom

from wsidicomizer import WsiDicomizer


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


@pytest.mark.parametrize("option", ["add_missing_levels", "regenerate_pyramid"])
@pytest.mark.parametrize(
    ["prefer", "value", "include_levels", "expected"],
    [
        (True, None, None, True),
        (False, None, None, False),
        (True, None, [3], True),
        (False, None, [3], False),
        (True, False, None, False),
        (False, True, None, True),
    ],
)
def test_save_follows_source_preference(
    monkeypatch: pytest.MonkeyPatch,
    option: str,
    prefer: bool,
    value: bool | None,
    include_levels: list[int] | None,
    expected: bool,
):
    # Arrange
    saved: dict[str, Any] = {}

    def save(self: WsiDicom, output_path: str, **kwargs: Any):
        saved.update(kwargs)
        return {}

    monkeypatch.setattr(WsiDicom, "save", save)
    monkeypatch.setattr(
        WsiDicomizer, "_prefer_regenerated_pyramid", property(lambda self: prefer)
    )
    wsi = WsiDicomizer.__new__(WsiDicomizer)
    options: dict[str, Any] = {option: value}

    # Act
    wsi.save("output", include_levels=include_levels, **options)

    # Assert
    assert saved[option] is expected


@pytest.mark.parametrize("value", [None, True, False])
def test_convert_passes_pyramid_options_to_save(
    monkeypatch: pytest.MonkeyPatch, value: bool | None
):
    # Arrange
    wsi = FakeWsi()
    monkeypatch.setattr(WsiDicomizer, "open", classmethod(lambda cls, *a, **k: wsi))

    # Act
    WsiDicomizer.convert(
        "slide", "output", add_missing_levels=value, regenerate_pyramid=value
    )

    # Assert
    assert wsi.save_kwargs["add_missing_levels"] is value
    assert wsi.save_kwargs["regenerate_pyramid"] is value
