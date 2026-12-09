"""The plugin ships its directory listing icon at the default path.

`claude plugin validate` looks for `.claude-plugin/icon.png` and warns when it
is missing. The listing needs a square PNG with a side between 512 and 2048
pixels, under 2 MB. The header is read with the standard library only.
"""

from __future__ import annotations

import struct
from pathlib import Path

_ICON = (
    Path(__file__).resolve().parents[2] / "launchpad" / ".claude-plugin" / "icon.png"
)
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def _png_size(data: bytes) -> tuple[int, int]:
    assert data[:8] == _PNG_SIGNATURE, "not a PNG file"
    assert data[12:16] == b"IHDR", "PNG has no IHDR chunk first"
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def test_icon_exists_at_the_default_path() -> None:
    assert _ICON.is_file()


def test_icon_is_a_square_png_within_the_listing_limits() -> None:
    data = _ICON.read_bytes()
    width, height = _png_size(data)
    assert width == height
    assert 512 <= width <= 2048
    assert len(data) < 2 * 1024 * 1024
