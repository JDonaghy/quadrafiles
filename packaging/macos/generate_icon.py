"""Regenerate `packaging/macos/AppIcon.icns` from the master SVG.

Run from the repo root: `python packaging/macos/generate_icon.py`. The artwork
lives in `src/quadrafiles/assets/quadrafiles.svg`; this rasterises it with
`rsvg-convert` (librsvg: `brew install librsvg` / `apt install librsvg2-bin`)
at each size an `iconutil`-built `.icns` normally carries and packs them into
the ICNS container by hand -- plain PNG chunks, no macOS-only tooling.

`packaging/make_icons.py` regenerates every icon format (PNGs, .ico, .icns).
"""

from __future__ import annotations

import shutil
import struct
import subprocess
from pathlib import Path

SVG = Path(__file__).resolve().parents[2] / "src" / "quadrafiles" / "assets" / "quadrafiles.svg"


def rasterise(size: int, svg: Path = SVG) -> bytes:
    """Render `svg` to a `size`x`size` transparent PNG with rsvg-convert."""
    exe = shutil.which("rsvg-convert") or "/opt/homebrew/bin/rsvg-convert"
    return subprocess.run(
        [exe, "-w", str(size), "-h", str(size), "-f", "png", str(svg)],
        check=True, capture_output=True,
    ).stdout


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


def pack_icns() -> bytes:
    chunks = []
    for type_code, size in ICNS_ENTRIES:
        png_bytes = rasterise(size)
        chunk_len = 8 + len(png_bytes)
        chunks.append(struct.pack(">4sI", type_code, chunk_len) + png_bytes)
    body = b"".join(chunks)
    total_len = 8 + len(body)
    return struct.pack(">4sI", b"icns", total_len) + body


def main() -> None:
    out_path = Path(__file__).with_name("AppIcon.icns")
    out_path.write_bytes(pack_icns())
    print(f"Wrote {out_path} ({out_path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
