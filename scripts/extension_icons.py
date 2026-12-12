"""Draw the Chrome extension's toolbar icons into extension/icons/.

Eight PNG files: a light bulb on a transparent background, lit (warm yellow) and off (grey),
in 16, 32, 48 and 128 pixels. Run from the repository root:

    uv run python scripts/extension_icons.py

Standard library only, and the same bytes on every run and every system: the image data is
compressed by the small encoder below instead of ``zlib.compress``, whose output depends on
the zlib build (zlib and zlib-ng differ). tests/test_extension_files.py checks that the files
in the repository are what ``render`` draws.
"""

from __future__ import annotations

import functools
import math
import os
import struct
import zlib
from pathlib import Path

ICONS = Path(__file__).resolve().parent.parent / "extension" / "icons"
SIZES = (16, 32, 48, 128)
SUPERSAMPLE = 4  # samples per pixel along each axis

Color = tuple[int, int, int]

# The palettes: glass, glass outline, highlight, screw base, base bands.
LIT: dict[str, Color] = {
    "glass": (255, 199, 44),
    "outline": (196, 128, 0),
    "highlight": (255, 241, 184),
    "base": (118, 118, 118),
    "band": (78, 78, 78),
}
OFF: dict[str, Color] = {
    "glass": (204, 204, 204),
    "outline": (120, 120, 120),
    "highlight": (232, 232, 232),
    "base": (118, 118, 118),
    "band": (78, 78, 78),
}

# The bulb in unit coordinates (0 to 1, y downwards).
GLASS_CENTER = (0.5, 0.39)
GLASS_RADIUS = 0.31
NECK_TOP, NECK_BOTTOM = 0.50, 0.72
NECK_TOP_HALF, NECK_BOTTOM_HALF = 0.20, 0.12
OUTLINE = 0.055
HIGHLIGHT_CENTER, HIGHLIGHT_RADIUS = (0.40, 0.30), 0.075
BASE_LEFT, BASE_RIGHT, BASE_TOP, BASE_BOTTOM = 0.365, 0.635, 0.70, 0.885
BANDS = ((0.755, 0.79), (0.825, 0.86))
TIP_LEFT, TIP_RIGHT, TIP_BOTTOM = 0.43, 0.57, 0.945

# Deflate's fixed Huffman lengths: base length and extra bits of the codes 257 to 285.
LENGTH_BASES = (3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43, 51, 59, 67, 83,
                99, 115, 131, 163, 195, 227, 258)  # fmt: skip
LENGTH_EXTRA = (0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3, 4, 4, 4, 4, 5, 5, 5,
                5, 0)  # fmt: skip
DISTANCE_BASES = (1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257, 385, 513, 769,
                  1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289, 16385, 24577)  # fmt: skip
MIN_MATCH, MAX_MATCH, MAX_DISTANCE = 3, 258, 32768


def _glass(x: float, y: float, inset: float) -> bool:
    cx, cy = GLASS_CENTER
    if math.hypot(x - cx, y - cy) <= GLASS_RADIUS - inset:
        return True
    if not NECK_TOP <= y <= NECK_BOTTOM:
        return False
    share = (y - NECK_TOP) / (NECK_BOTTOM - NECK_TOP)
    half = NECK_TOP_HALF + (NECK_BOTTOM_HALF - NECK_TOP_HALF) * share
    return abs(x - 0.5) <= half - inset


def _part(x: float, y: float) -> str | None:
    """The part of the bulb at a point, or ``None`` for the background."""
    if BASE_LEFT <= x <= BASE_RIGHT and BASE_TOP <= y <= BASE_BOTTOM:
        return "band" if any(top <= y <= bottom for top, bottom in BANDS) else "base"
    if TIP_LEFT <= x <= TIP_RIGHT and BASE_BOTTOM < y <= TIP_BOTTOM:
        return "band"
    if math.hypot(x - HIGHLIGHT_CENTER[0], y - HIGHLIGHT_CENTER[1]) <= HIGHLIGHT_RADIUS:
        return "highlight"
    if _glass(x, y, OUTLINE):
        return "glass"
    if _glass(x, y, 0.0):
        return "outline"
    return None


def _pixels(lit: bool, size: int) -> bytes:
    """The image as PNG scanlines: a filter byte (0) and RGBA pixels for every row."""
    palette = LIT if lit else OFF
    samples = SUPERSAMPLE * SUPERSAMPLE
    rows = bytearray()
    for row in range(size):
        rows.append(0)
        for column in range(size):
            red = green = blue = covered = 0
            for sy in range(SUPERSAMPLE):
                y = (row + (sy + 0.5) / SUPERSAMPLE) / size
                for sx in range(SUPERSAMPLE):
                    x = (column + (sx + 0.5) / SUPERSAMPLE) / size
                    part = _part(x, y)
                    if part is None:
                        continue
                    r, g, b = palette[part]
                    red, green, blue, covered = red + r, green + g, blue + b, covered + 1
            if covered:
                half = covered // 2
                rows += bytes(
                    (
                        (red + half) // covered,
                        (green + half) // covered,
                        (blue + half) // covered,
                        (covered * 255 + samples // 2) // samples,
                    )
                )
            else:
                rows += bytes(4)
    return bytes(rows)


class _Bits:
    """Writes deflate's bit stream: values least significant bit first."""

    def __init__(self) -> None:
        self.data = bytearray()
        self._value = 0
        self._count = 0

    def write(self, value: int, count: int) -> None:
        self._value |= value << self._count
        self._count += count
        while self._count >= 8:
            self.data.append(self._value & 0xFF)
            self._value >>= 8
            self._count -= 8

    def code(self, code: int, length: int) -> None:
        """A Huffman code, which deflate stores most significant bit first."""
        self.write(int(f"{code:0{length}b}"[::-1], 2), length)

    def flush(self) -> bytes:
        if self._count:
            self.data.append(self._value & 0xFF)
            self._value = self._count = 0
        return bytes(self.data)


def _literal(bits: _Bits, symbol: int) -> None:
    if symbol < 144:
        bits.code(0x30 + symbol, 8)
    elif symbol < 256:
        bits.code(0x190 + symbol - 144, 9)
    elif symbol < 280:
        bits.code(symbol - 256, 7)
    else:
        bits.code(0xC0 + symbol - 280, 8)


def _match(bits: _Bits, length: int, distance: int) -> None:
    index = max(i for i, base in enumerate(LENGTH_BASES) if base <= length)
    _literal(bits, 257 + index)
    bits.write(length - LENGTH_BASES[index], LENGTH_EXTRA[index])
    code = max(i for i, base in enumerate(DISTANCE_BASES) if base <= distance)
    bits.code(code, 5)
    bits.write(distance - DISTANCE_BASES[code], max(0, code // 2 - 1))


def compress(data: bytes, distances: tuple[int, ...]) -> bytes:
    """A zlib stream of one fixed-Huffman block that repeats runs at the given distances."""
    bits = _Bits()
    bits.write(1, 1)  # the final block
    bits.write(1, 2)  # fixed Huffman codes
    position = 0
    while position < len(data):
        best_length, best_distance = 0, 0
        for distance in distances:
            if not 0 < distance <= min(position, MAX_DISTANCE):
                continue
            length = 0
            limit = min(MAX_MATCH, len(data) - position)
            while length < limit and data[position + length] == data[position + length - distance]:
                length += 1
            if length > best_length:
                best_length, best_distance = length, distance
        if best_length >= MIN_MATCH:
            _match(bits, best_length, best_distance)
            position += best_length
        else:
            _literal(bits, data[position])
            position += 1
    _literal(bits, 256)  # the end of the block
    return b"\x78\x01" + bits.flush() + struct.pack(">I", zlib.adler32(data))


def _chunk(kind: bytes, body: bytes) -> bytes:
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", zlib.crc32(kind + body))


@functools.cache
def render(lit: bool, size: int) -> bytes:
    """The icon as a PNG file: a lit or a grey light bulb, ``size`` pixels square."""
    stride = size * 4 + 1
    header = struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)  # 8-bit RGBA
    image = compress(_pixels(lit, size), (4, stride))
    return (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", header)
        + _chunk(b"IDAT", image)
        + _chunk(b"IEND", b"")
    )


def main() -> None:
    ICONS.mkdir(parents=True, exist_ok=True)
    for lit in (True, False):
        for size in SIZES:
            target = ICONS / f"{'on' if lit else 'off'}-{size}.png"
            partial = target.with_suffix(".png.tmp")
            partial.write_bytes(render(lit, size))
            os.replace(partial, target)
            print(target.relative_to(ICONS.parent.parent))


if __name__ == "__main__":
    main()
