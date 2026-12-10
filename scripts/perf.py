#!/usr/bin/env python3
"""Manual perf check for large folders (#74): builds a synthetic tree of
`--files` empty files, opens it headlessly (`quadraui.testing.harness`,
the same harness `tests/` drives every black-box test through) and prints
how long the first frame and each `Down` keystroke take.

    python scripts/perf.py                 # 10,000 files, 40 Down presses
    python scripts/perf.py --files 50000 --downs 100

Run from an environment with `quadraui` importable (`sh scripts/bootstrap-
env.sh` sets one up); this falls back to the repo's own `src/` on
`sys.path` otherwise, so it also works from a bare checkout that has
`quadraui` installed some other way.

Not a pytest test -- `tests/test_perf.py` is the automated, assertion-
bearing version of the same measurement, run with a generous CI margin
against regressing back to "every frame rebuilds and re-sorts every row"
(see that module's own doc). This script is for a human watching the
numbers move while trying something out -- a different file count, a
profiler attached, before/after one more optimization -- not for CI.
"""

from __future__ import annotations

import argparse
import shutil
import statistics
import sys
import tempfile
import time
from pathlib import Path


def _ensure_importable() -> None:
    """Falls back to this repo's own `src/` the same way `pyproject.toml`'s
    `pythonpath` setting does for pytest, so this script works unmodified
    from a bare checkout that already has `quadraui` installed (just not
    this package itself) -- a no-op once `quadrafiles` is importable some
    other way (an editable install, a bootstrapped venv)."""
    try:
        import quadrafiles  # noqa: F401
    except ImportError:
        src = Path(__file__).resolve().parent.parent / "src"
        sys.path.insert(0, str(src))


_ensure_importable()

from quadraui.testing import harness  # noqa: E402

from quadrafiles import FileManager  # noqa: E402


def _build_tree(root: Path, n_files: int) -> None:
    for i in range(n_files):
        (root / f"file_{i:06d}.txt").write_text("")


def _percentile(sorted_values: list[float], pct: float) -> float:
    idx = min(len(sorted_values) - 1, int(len(sorted_values) * pct))
    return sorted_values[idx]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--files", type=int, default=10_000, help="entries in the synthetic folder")
    parser.add_argument("--downs", type=int, default=40, help="how many Down keystrokes to time")
    parser.add_argument("--width", type=int, default=120)
    parser.add_argument("--height", type=int, default=30)
    parser.add_argument(
        "--keep-tree", action="store_true", help="don't delete the synthetic folder afterward"
    )
    args = parser.parse_args()

    root = Path(tempfile.mkdtemp(prefix="quadrafiles-perf-"))
    settings_dir = Path(tempfile.mkdtemp(prefix="quadrafiles-perf-settings-"))
    try:
        print(f"building {args.files} files in {root} ...")
        t0 = time.perf_counter()
        _build_tree(root, args.files)
        print(f"  tree built in {(time.perf_counter() - t0):.3f}s")

        t0 = time.perf_counter()
        # A settings file outside the synthetic tree (so it isn't counted as
        # one of its files) and outside this machine's real config.
        fm = FileManager(
            root,
            width=args.width,
            height=args.height,
            sections=[],
            settings_path=settings_dir / "settings.json",
        )
        construct_s = time.perf_counter() - t0
        print(f"FileManager(...) (load_children) : {construct_s * 1000:.1f} ms")

        t0 = time.perf_counter()
        ui = harness(fm.app)
        first_frame_ms = (time.perf_counter() - t0) * 1000
        print(f"first frame (harness render)     : {first_frame_ms:.1f} ms")

        down_ms: list[float] = []
        for _ in range(args.downs):
            t0 = time.perf_counter()
            ui.press("Down")
            down_ms.append((time.perf_counter() - t0) * 1000)
        down_ms.sort()
        print(
            f"Down keystroke ({args.downs}x)           : "
            f"median {statistics.median(down_ms):.2f} ms, "
            f"p95 {_percentile(down_ms, 0.95):.2f} ms, "
            f"max {max(down_ms):.2f} ms"
        )
    finally:
        shutil.rmtree(settings_dir, ignore_errors=True)
        if args.keep_tree:
            print(f"left the synthetic tree at {root}")
        else:
            shutil.rmtree(root, ignore_errors=True)


if __name__ == "__main__":
    main()
