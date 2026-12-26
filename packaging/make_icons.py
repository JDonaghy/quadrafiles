"""Regenerate every app icon asset from the master SVG.

Run from the repo root: `python packaging/make_icons.py`. Needs only
`rsvg-convert` (librsvg) on PATH -- no Pillow.

Outputs (all derived from `src/quadrafiles/assets/quadrafiles.svg`):
  packaging/icons/quadrafiles-<size>.png   16..1024
  packaging/windows/quadrafiles.ico        multi-size, PNG-compressed entries
  packaging/macos/AppIcon.icns             via macos/generate_icon.py
"""

from __future__ import annotations

import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE / "macos"))
import generate_icon  # noqa: E402

PNG_SIZES = (16, 32, 48, 64, 128, 256, 512, 1024)
ICO_SIZES = (16, 32, 48, 64, 128, 256)


def pack_ico(sizes=ICO_SIZES) -> bytes:
    pngs = [generate_icon.rasterise(s) for s in sizes]
    header = struct.pack("<HHH", 0, 1, len(pngs))
    offset = 6 + 16 * len(pngs)
    entries, blobs = b"", b""
    for size, png in zip(sizes, pngs):
        dim = 0 if size >= 256 else size  # 0 means 256 in the ICO format
        entries += struct.pack("<BBBBHHII", dim, dim, 0, 0, 1, 32, len(png), offset)
        blobs += png
        offset += len(png)
    return header + entries + blobs


def main() -> None:
    icons = HERE / "icons"
    icons.mkdir(exist_ok=True)
    for size in PNG_SIZES:
        (icons / f"quadrafiles-{size}.png").write_bytes(generate_icon.rasterise(size))
    ico = HERE / "windows" / "quadrafiles.ico"
    ico.parent.mkdir(exist_ok=True)
    ico.write_bytes(pack_ico())
    icns = HERE / "macos" / "AppIcon.icns"
    icns.write_bytes(generate_icon.pack_icns())
    print(f"Wrote {len(PNG_SIZES)} PNGs, {ico.name}, {icns.name}")


if __name__ == "__main__":
    main()
