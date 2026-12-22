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

"""Exceptions for the MIRAX reader."""


class MrxsError(Exception):
    """Raised when a path is not a readable MIRAX slide."""


class MiraxTileDecodeError(MrxsError):
    """Raised when a stored tile can not be decoded to the tile the slide states.

    The tile is damaged, or not what the slide says it is. Failing to read the
    tile's bytes is not this error.
    """
