"""Regenerate `packaging/macos/AppIcon.icns` from scratch with Pillow.

Run from the repo root: `python packaging/macos/generate_icon.py`. Pillow's
ICNS *writer* only works on macOS (it shells out to `iconutil`), so this
draws the artwork once at 1024x1024 with Pillow (works anywhere), downsamples
to each size Apple's `iconutil`-built `.icns` files normally carry, and
packs them into the ICNS container by hand -- plain PNG chunks, no
macOS-only tooling required.

Design: a blue rounded-square folder tab (the generic "file manager" shape)
with a white 2x2 grid cut out of the tab -- the "quadra" in quadrafiles/
quadraui, and a visual break from a plain Finder-style folder.
"""

from __future__ import annotations

import io
import struct
from pathlib import Path

from PIL import Image, ImageDraw

CANVAS = 1024
# Apple's HIG leaves the corners of the 1024x1024 canvas empty so the OS's
# own squircle mask + drop shadow show through consistently across icons.
MARGIN = 100
BLUE = (42, 99, 199, 255)
BLUE_DARK = (27, 74, 158, 255)
WHITE = (247, 249, 252, 255)


def _rounded_rect(draw: ImageDraw.ImageDraw, box, radius, fill) -> None:
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def build_artwork() -> Image.Image:
    img = Image.new("RGBA", (CANVAS, CANVAS), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    body = (MARGIN, MARGIN, CANVAS - MARGIN, CANVAS - MARGIN)
    radius = int((CANVAS - 2 * MARGIN) * 0.22)
    _rounded_rect(draw, body, radius, BLUE)

    # A folder "tab" notch along the top edge, like Finder's folder glyph.
    tab_w = int((CANVAS - 2 * MARGIN) * 0.46)
    tab_h = int((CANVAS - 2 * MARGIN) * 0.14)
    tab_x0 = MARGIN + int((CANVAS - 2 * MARGIN) * 0.08)
    tab = (tab_x0, MARGIN - tab_h // 2, tab_x0 + tab_w, MARGIN + tab_h // 2)
    _rounded_rect(draw, tab, tab_h // 2, BLUE_DARK)
    # Re-cover the tab's bottom half so it reads as sitting behind the body.
    draw.rectangle((tab_x0, MARGIN, tab_x0 + tab_w, MARGIN + tab_h // 2), fill=BLUE)

    # The 2x2 "quadra" grid, inset within the body, cut out in white.
    inner_margin = int((CANVAS - 2 * MARGIN) * 0.22)
    gap = int((CANVAS - 2 * MARGIN) * 0.07)
    gx0, gy0 = MARGIN + inner_margin, MARGIN + inner_margin
    gx1, gy1 = CANVAS - MARGIN - inner_margin, CANVAS - MARGIN - inner_margin
    cell_w = (gx1 - gx0 - gap) // 2
    cell_h = (gy1 - gy0 - gap) // 2
    cell_radius = int(cell_w * 0.18)
    for row in range(2):
        for col in range(2):
            x0 = gx0 + col * (cell_w + gap)
            y0 = gy0 + row * (cell_h + gap)
            _rounded_rect(draw, (x0, y0, x0 + cell_w, y0 + cell_h), cell_radius, WHITE)

    return img


# (type code, pixel size) pairs for the PNG-backed ICNS entries. Covers the
# same sizes `iconutil` emits for a standard 10-image .iconset (16/32/64/
# 128/256/512/1024, each with an "@2x" twin sharing a size with the next
# entry up).
ICNS_ENTRIES = [
    (b"icp4", 16),
    (b"ic11", 32),
    (b"icp5", 32),
    (b"ic12", 64),
    (b"icp6", 64),
    (b"ic07", 128),
    (b"ic13", 256),
    (b"ic08", 256),
    (b"ic14", 512),
    (b"ic09", 512),
    (b"ic10", 1024),
]


def render_png(img: Image.Image, size: int) -> bytes:
    resized = img.resize((size, size), Image.LANCZOS)
    buf = io.BytesIO()
    resized.save(buf, format="PNG")
    return buf.getvalue()


def pack_icns(img: Image.Image) -> bytes:
    chunks = []
    for type_code, size in ICNS_ENTRIES:
        png_bytes = render_png(img, size)
        chunk_len = 8 + len(png_bytes)
        chunks.append(struct.pack(">4sI", type_code, chunk_len) + png_bytes)
    body = b"".join(chunks)
    total_len = 8 + len(body)
    return struct.pack(">4sI", b"icns", total_len) + body


def main() -> None:
    out_path = Path(__file__).with_name("AppIcon.icns")
    artwork = build_artwork()
    out_path.write_bytes(pack_icns(artwork))
    print(f"Wrote {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
