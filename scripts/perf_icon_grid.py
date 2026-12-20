#!/usr/bin/env python3
"""Manual perf check for #244: the icon grid (View > as Icons) against a
folder of thousands of large raster images -- #217's own acceptance bar
("check a folder with thousands of large images in 'as Icons' by hand for
per-frame cost") that neither of its commits ever actually ran.

    python scripts/perf_icon_grid.py                       # 3,000 x 2MB "images"
    python scripts/perf_icon_grid.py --files 5000 --size-mb 5 --downs 60

Builds a synthetic folder of `--files` dummy `.jpg` files, each padded
(sparse, `os.ftruncate` -- no actual write cost) to `--size-mb` megabytes so
`mimetypes`/`icons.is_raster_image` call them raster images exactly the way
a real multi-MB photo would, without this machine actually having to hold
gigabytes of real JPEG bytes. Opens the folder headlessly (`quadraui.
testing.harness`, the same harness `tests/` drives every black-box test
through), switches to "as Icons", and times: the first icon-grid frame,
and a run of `Down` keystrokes once there (each one moves the grid's own
selection/scroll, `IconGrid`'s own per-frame nav cost).

Also runs the same measurement at `--size-mb 0` (empty files, same count)
so the two can be diffed directly -- `icons.image_wire_for` never reads a
raster file's own bytes (it hands the backend a bare `{"Path": ...}` wire
source, see that module's own doc), so if file size moves either number
here at all, that is itself a finding worth writing up rather than assumed
away.

Not a pytest test -- like `scripts/perf.py` (the #74 counterpart this is
modeled on), this is for a human watching the numbers move, not CI. It
also cannot measure the one cost #244 actually asks about: the real
per-frame *decode* of each tile's bytes into pixels happens entirely on
the backend's own side (Rust `Image`/`IconGrid` painting a real terminal/
window surface) once this hands it a `{"Path": ...}` source -- the headless
`TestBackend` this script (and every test in `tests/`) runs against never
paints a real surface or decodes a single byte, so it cannot see that cost
at all, pathological or not. What it *can* show is whether this app's own
Python-side render() walk -- the part `quadrafiles` actually controls --
stays flat as file count/size grow, which is what the numbers below are
for."""

from __future__ import annotations

import argparse
import os
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path


def _ensure_importable() -> None:
    try:
        import quadrafiles  # noqa: F401
    except ImportError:
        src = Path(__file__).resolve().parent.parent / "src"
        sys.path.insert(0, str(src))


_ensure_importable()

from quadraui.testing import harness  # noqa: E402

from quadrafiles import FileManager  # noqa: E402
from quadrafiles.views.chrome import MENU_VIEW_ICONS_ID  # noqa: E402


def _build_tree(root: Path, n_files: int, size_mb: int) -> None:
    """`n_files` dummy `.jpg` files, each `size_mb` megabytes -- sparse
    (`os.ftruncate`), so a multi-GB folder costs no more wall-clock or real
    disk I/O to create than an empty one does; only its reported
    `stat().st_size` (what `fs.load_children`/`_column_cell_text`'s own
    Size column read) differs. `mimetypes.guess_type` -- all
    `icons.is_raster_image` ever consults -- goes purely by the `.jpg`
    extension, never the file's actual bytes, so a real JPEG header is not
    needed for this script's own purpose."""
    size_bytes = size_mb * 1024 * 1024
    for i in range(n_files):
        path = root / f"photo_{i:06d}.jpg"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o644)
        try:
            if size_bytes:
                os.ftruncate(fd, size_bytes)
        finally:
            os.close(fd)


def _percentile(sorted_values: list[float], pct: float) -> float:
    idx = min(len(sorted_values) - 1, int(len(sorted_values) * pct))
    return sorted_values[idx]


def _run(root: Path, settings_dir: Path, *, width: int, height: int, downs: int) -> None:
    t0 = time.perf_counter()
    fm = FileManager(
        root,
        width=width,
        height=height,
        sections=[],
        settings_path=settings_dir / "settings.json",
    )
    construct_s = time.perf_counter() - t0
    print(f"  FileManager(...) (load_children)       : {construct_s * 1000:.1f} ms")

    t0 = time.perf_counter()
    ui = harness(fm.app)
    first_list_frame_ms = (time.perf_counter() - t0) * 1000
    print(f"  first frame, list view                 : {first_list_frame_ms:.1f} ms")

    t0 = time.perf_counter()
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui.refresh()
    first_icons_frame_ms = (time.perf_counter() - t0) * 1000
    print(f"  switch to icons + first icon-grid frame: {first_icons_frame_ms:.1f} ms")

    down_ms: list[float] = []
    for _ in range(downs):
        t0 = time.perf_counter()
        ui.press("Down")
        down_ms.append((time.perf_counter() - t0) * 1000)
    down_ms.sort()
    print(
        f"  Down keystroke in icon grid ({downs}x)      : "
        f"median {statistics.median(down_ms):.2f} ms, "
        f"p95 {_percentile(down_ms, 0.95):.2f} ms, "
        f"max {max(down_ms):.2f} ms"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=int, default=3_000, help="image entries in the synthetic folder")
    parser.add_argument("--size-mb", type=int, default=2, help="size of each synthetic image, in MB")
    parser.add_argument("--downs", type=int, default=40, help="how many Down keystrokes to time")
    parser.add_argument("--width", type=int, default=120)
    parser.add_argument("--height", type=int, default=30)
    parser.add_argument(
        "--skip-empty-baseline",
        action="store_true",
        help="only run the --size-mb case, skip the 0-byte-file baseline run",
    )
    parser.add_argument(
        "--keep-tree", action="store_true", help="don't delete the synthetic folder afterward"
    )
    args = parser.parse_args()

    root = Path(tempfile.mkdtemp(prefix="quadrafiles-icongrid-perf-"))
    settings_dir = Path(tempfile.mkdtemp(prefix="quadrafiles-icongrid-perf-settings-"))
    try:
        if not args.skip_empty_baseline:
            print(f"building {args.files} x 0MB (empty) baseline files in {root} ...")
            t0 = time.perf_counter()
            _build_tree(root, args.files, 0)
            print(f"  tree built in {(time.perf_counter() - t0):.3f}s")
            print(f"baseline: {args.files} files, 0 MB each")
            _run(root, settings_dir, width=args.width, height=args.height, downs=args.downs)
            shutil.rmtree(root)
            root.mkdir()

        print(f"building {args.files} x {args.size_mb}MB synthetic images in {root} ...")
        t0 = time.perf_counter()
        _build_tree(root, args.files, args.size_mb)
        print(f"  tree built in {(time.perf_counter() - t0):.3f}s")
        print(f"test case: {args.files} files, {args.size_mb} MB each")
        _run(root, settings_dir, width=args.width, height=args.height, downs=args.downs)
    finally:
        shutil.rmtree(settings_dir, ignore_errors=True)
        if args.keep_tree:
            print(f"left the synthetic tree at {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
