"""Pixel version of `file_icon`'s per-type badges, for backends that paint
real pictures (native GUI windows): a small generated PNG -- a document with
a folded corner, a folder, or an app tile, in the type's accent colour, with
the extension label drawn from a built-in 5x7 bitmap font -- so no text
layout is involved at all. (The box-drawing text badge re-wrapped into
pieces on native because the engine's text wrapping disagrees with the
painted glyph widths; see `FileManager.pixel_badges`.) Pure Python
(zlib + struct), cached per (shape, label, colour)."""

from __future__ import annotations

import struct
import zlib
from functools import lru_cache

S = 2  # supersample: drawn on a 96x120 grid, emitted at 2x so it stays crisp when scaled up
W, H = 96 * S, 120 * S

# 5x7 glyphs, one string of 7 five-char rows ('#' = ink) per character.
_FONT: dict[str, tuple[str, ...]] = {
    "A": (".###.", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "B": ("####.", "#...#", "#...#", "####.", "#...#", "#...#", "####."),
    "C": (".###.", "#...#", "#....", "#....", "#....", "#...#", ".###."),
    "D": ("####.", "#...#", "#...#", "#...#", "#...#", "#...#", "####."),
    "E": ("#####", "#....", "#....", "####.", "#....", "#....", "#####"),
    "F": ("#####", "#....", "#....", "####.", "#....", "#....", "#...."),
    "G": (".###.", "#...#", "#....", "#.###", "#...#", "#...#", ".###."),
    "H": ("#...#", "#...#", "#...#", "#####", "#...#", "#...#", "#...#"),
    "I": (".###.", "..#..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "J": ("..###", "...#.", "...#.", "...#.", "...#.", "#..#.", ".##.."),
    "K": ("#...#", "#..#.", "#.#..", "##...", "#.#..", "#..#.", "#...#"),
    "L": ("#....", "#....", "#....", "#....", "#....", "#....", "#####"),
    "M": ("#...#", "##.##", "#.#.#", "#.#.#", "#...#", "#...#", "#...#"),
    "N": ("#...#", "##..#", "#.#.#", "#..##", "#...#", "#...#", "#...#"),
    "O": (".###.", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "P": ("####.", "#...#", "#...#", "####.", "#....", "#....", "#...."),
    "Q": (".###.", "#...#", "#...#", "#...#", "#.#.#", "#..#.", ".##.#"),
    "R": ("####.", "#...#", "#...#", "####.", "#.#..", "#..#.", "#...#"),
    "S": (".####", "#....", "#....", ".###.", "....#", "....#", "####."),
    "T": ("#####", "..#..", "..#..", "..#..", "..#..", "..#..", "..#.."),
    "U": ("#...#", "#...#", "#...#", "#...#", "#...#", "#...#", ".###."),
    "V": ("#...#", "#...#", "#...#", "#...#", "#...#", ".#.#.", "..#.."),
    "W": ("#...#", "#...#", "#...#", "#.#.#", "#.#.#", "##.##", "#...#"),
    "X": ("#...#", "#...#", ".#.#.", "..#..", ".#.#.", "#...#", "#...#"),
    "Y": ("#...#", "#...#", ".#.#.", "..#..", "..#..", "..#..", "..#.."),
    "Z": ("#####", "....#", "...#.", "..#..", ".#...", "#....", "#####"),
    "0": (".###.", "#...#", "#..##", "#.#.#", "##..#", "#...#", ".###."),
    "1": ("..#..", ".##..", "..#..", "..#..", "..#..", "..#..", ".###."),
    "2": (".###.", "#...#", "....#", "...#.", "..#..", ".#...", "#####"),
    "3": ("####.", "....#", "....#", ".###.", "....#", "....#", "####."),
    "4": ("...#.", "..##.", ".#.#.", "#..#.", "#####", "...#.", "...#."),
    "5": ("#####", "#....", "####.", "....#", "....#", "#...#", ".###."),
    "6": (".###.", "#....", "#....", "####.", "#...#", "#...#", ".###."),
    "7": ("#####", "....#", "...#.", "..#..", ".#...", ".#...", ".#..."),
    "8": (".###.", "#...#", "#...#", ".###.", "#...#", "#...#", ".###."),
    "9": (".###.", "#...#", "#...#", ".####", "....#", "....#", ".###."),
    "?": (".###.", "#...#", "....#", "...#.", "..#..", ".....", "..#.."),
}


def _png(pixels: bytearray, w: int, h: int) -> bytes:
    raw = b"".join(b"\x00" + bytes(pixels[y * w * 4 : (y + 1) * w * 4]) for y in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw, 6))
        + chunk(b"IEND", b"")
    )


def _fill(px: bytearray, x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int], a: int = 255) -> None:
    x0, y0, x1, y1 = x0 * S, y0 * S, x1 * S, y1 * S
    for y in range(max(0, y0), min(H, y1)):
        row = y * W * 4
        for x in range(max(0, x0), min(W, x1)):
            i = row + x * 4
            px[i : i + 4] = bytes((*rgb, a))


def _text(px: bytearray, label: str, cx: int, cy: int, rgb: tuple[int, int, int]) -> None:
    label = label[:4]
    if not label:
        return
    scale = 4 if len(label) <= 3 else 3
    adv = 6 * scale
    x = cx - (len(label) * adv - scale) // 2
    y = cy - (7 * scale) // 2
    for ch in label:
        for r, line in enumerate(_FONT.get(ch.upper(), _FONT["?"])):
            for c, bit in enumerate(line):
                if bit == "#":
                    _fill(px, x + c * scale, y + r * scale, x + (c + 1) * scale, y + (r + 1) * scale, rgb)
        x += adv


@lru_cache(maxsize=256)
def badge_png(shape: str, label: str, accent: tuple[int, int, int]) -> bytes:
    """The badge as PNG bytes (`W`x`H`, transparent background)."""
    px = bytearray(W * H * 4)
    dark = tuple(int(c * 0.65) for c in accent)
    light = tuple(min(255, int(c + (255 - c) * 0.82)) for c in accent)
    if shape == "folder":
        _fill(px, 6, 22, 44, 40, accent)  # tab
        _fill(px, 6, 34, 90, 106, dark)  # back
        _fill(px, 6, 46, 90, 106, accent)  # front
        return _png(px, W, H)
    if shape == "app":
        _fill(px, 8, 14, 88, 106, accent)
        _fill(px, 8, 14, 88, 22, dark)
        _text(px, label, (W // S) // 2, 64, (255, 255, 255))
        return _png(px, W, H)
    # document: outline + body + folded top-right corner + label
    _fill(px, 12, 6, 84, 114, accent)
    _fill(px, 16, 10, 80, 110, light)
    cut = 24
    for k in range(cut):  # fold: clear the corner triangle, then draw the flap
        _fill(px, 84 - cut + k, 6 + 0, 84, 6 + (cut - k), (0, 0, 0), 0)
    for k in range(cut):
        _fill(px, 84 - cut, 6 + k, 84 - cut + (cut - k), 6 + k + 1, dark)
    _text(px, label, (W // S) // 2, 70, dark)
    return _png(px, W, H)
