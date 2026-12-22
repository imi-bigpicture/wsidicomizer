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

"""Policy for tiles that can not be read from a slide.

A slide with a few damaged tiles is still worth converting, but one with many is
not. `UnreadableTilePolicy` holds what is shared by the sources that decode their
stored tiles and can replace one that fails with the background: what is logged,
and when to give up. Which errors mean that a tile is unreadable, what to replace
a tile with, and whether it was probably background, is up to the source.
"""

import logging
import threading

from opentile.geometry import Point

from wsidicomizer.config import get_settings

_logger = logging.getLogger(__name__)


class UnreadableTileError(Exception):
    """Raised when more tiles than allowed are unreadable."""


class UnreadableTilePolicy:
    """Decides what to do with tiles that can not be read.

    A source catches the `errors` that mean that a tile is unreadable, records the
    tile here and replaces it; any other error, such as an I/O error or a bug,
    should propagate. A source can subclass the policy, for instance to count
    differently. A tile that probably was background loses nothing when it is
    replaced by the background, so many of them are allowed. Other unreadable
    tiles may have held tissue, so only a few are. Each kind has its own limit.

    The policy is safe to use from several threads. A tile is counted once, however
    many times it fails.
    """

    def __init__(
        self,
        errors: tuple[type[Exception], ...],
        limit: int,
        background_limit: int,
    ) -> None:
        """Create a policy.

        Parameters
        ----------
        errors: tuple[type[Exception], ...]
            The errors that mean that a tile is unreadable. With none, no tile is
            replaced and every error propagates.
        limit: int
            Number of unreadable tiles that were not probably background allowed
            before `record_error` raises.
        background_limit: int
            Number of unreadable tiles that were probably background allowed
            before `record_error` raises.
        """
        self.errors = errors
        """The errors that mean that a tile is unreadable."""
        self._limit = limit
        self._background_limit = background_limit
        self._lock = threading.Lock()
        self._lost = set[Point]()
        self._lost_background = set[Point]()

    @classmethod
    def from_settings(
        cls, errors: tuple[type[Exception], ...]
    ) -> "UnreadableTilePolicy":
        """Create a policy with the limits of the settings in effect.

        Parameters
        ----------
        errors: tuple[type[Exception], ...]
            The errors that mean that a tile is unreadable.

        Returns
        -------
        UnreadableTilePolicy
            A new policy, with counts of its own.
        """
        settings = get_settings()
        return cls(
            errors,
            settings.unreadable_tile_limit,
            settings.unreadable_background_tile_limit,
        )

    @property
    def lost_count(self) -> int:
        """Number of unreadable tiles that were not probably background."""
        with self._lock:
            return len(self._lost)

    @property
    def lost_background_count(self) -> int:
        """Number of unreadable tiles that were probably background."""
        with self._lock:
            return len(self._lost_background)

    def record_error(
        self, position: Point, error: Exception, likely_background: bool
    ) -> None:
        """Record an unreadable tile that the caller replaces.

        Parameters
        ----------
        position: Point
            Grid position of the tile.
        error: Exception
            The error that made the tile unreadable.
        likely_background: bool
            If the tile probably was background. Pass False if that is not known.

        Raises
        ------
        UnreadableTileError
            If more tiles than a limit are unreadable, of the kind that was not
            probably background or of the kind that was.
        """
        with self._lock:
            known = position in self._lost or position in self._lost_background
            if not known:
                (self._lost_background if likely_background else self._lost).add(
                    position
                )
            lost = len(self._lost)
            background = len(self._lost_background)
        if not known:
            if likely_background:
                _logger.warning(
                    "Tile %s is unreadable (%s) and is probably background; "
                    "replaced by the background (%s of at most %s such tiles).",
                    position,
                    error,
                    background,
                    self._background_limit,
                )
            else:
                _logger.warning(
                    "Tile %s is unreadable (%s) and may hold tissue; replaced by "
                    "the background (%s of at most %s such tiles).",
                    position,
                    error,
                    lost,
                    self._limit,
                )
        if lost > self._limit:
            raise UnreadableTileError(
                f"More than {self._limit} unreadable tiles may hold tissue; the "
                "slide is probably damaged. The limit is the setting "
                "unreadable_tile_limit."
            ) from error
        if background > self._background_limit:
            raise UnreadableTileError(
                f"More than {self._background_limit} tiles are unreadable; the "
                "slide is probably damaged. The limit is the setting "
                "unreadable_background_tile_limit."
            ) from error
