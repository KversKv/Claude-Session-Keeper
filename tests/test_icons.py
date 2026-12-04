from __future__ import annotations

import struct
from pathlib import Path


def test_icon_assets_and_ico_frames() -> None:
    assets = Path(__file__).resolve().parents[1] / "assets"
    svg = assets / "cc-session-keeper.svg"
    png = assets / "cc-session-keeper.png"
    ico = assets / "cc-session-keeper.ico"
    assert svg.is_file() and png.is_file() and ico.is_file()
    assert "<svg" in svg.read_text(encoding="utf-8")
    assert png.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

    data = ico.read_bytes()
    reserved, resource_type, count = struct.unpack_from("<HHH", data)
    assert (reserved, resource_type, count) == (0, 1, 7)
    sizes = []
    for index in range(count):
        width, height, _colors, _reserved, planes, bits, length, offset = (
            struct.unpack_from("<BBBBHHII", data, 6 + index * 16)
        )
        size = 256 if width == 0 else width
        assert width == height
        assert planes == 1 and bits == 32
        frame = data[offset : offset + length]
        assert frame.startswith(b"\x89PNG\r\n\x1a\n")
        sizes.append(size)
    assert sizes == [16, 24, 32, 48, 64, 128, 256]
