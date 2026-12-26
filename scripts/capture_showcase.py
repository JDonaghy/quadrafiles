#!/usr/bin/env python3
"""Builds a fixed demo folder, drives a `FileManager` headlessly through a
scripted tour of it (browse, multi-select, right-click context menu, a
path-bar/breadcrumb jump, Quick Look's preview pane), and writes each tour
step's rendered TUI frame as an SVG -- the painted text plus the same RGB
colors the backend actually painted (`QuiApp.cell_colors`), not a hardcoded
palette -- to an output directory. The README hero pairs these with a
native screenshot of the same folder, captured by hand (native-backend
behavior is verified manually, not here -- see this repo's own CLAUDE.md).

    python scripts/capture_showcase.py --out docs/showcase

Run from an environment with `quadraui` importable (`sh scripts/
bootstrap-env.sh` sets one up); this falls back to the repo's own `src/`
on `sys.path` otherwise, the same `_ensure_importable` story
`scripts/perf.py` already uses.

`tests/test_capture_showcase.py` is the automated, assertion-bearing
version of this: it runs this script's CLI end to end against a tmp
directory and checks every tour step wrote a non-empty SVG naming real
content from the demo folder. This script itself is for a human who wants
to regenerate `docs/showcase/` (e.g. at release time, or after a UI
change) and look at the result.
"""

from __future__ import annotations

import argparse
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from xml.sax.saxutils import escape as _xml_escape


def _ensure_importable() -> None:
    """Falls back to this repo's own `src/` the same way `pyproject.toml`'s
    `pythonpath` setting does for pytest, so this script works unmodified
    from a bare checkout that already has `quadraui` installed (just not
    this package itself)."""
    try:
        import quadrafiles  # noqa: F401
    except ImportError:
        src = Path(__file__).resolve().parent.parent / "src"
        sys.path.insert(0, str(src))


_ensure_importable()

from quadraui.testing import Harness, harness  # noqa: E402

from quadrafiles.app import FileManager  # noqa: E402
from quadrafiles.places import Place, PlaceSection  # noqa: E402

# --- the fixed demo folder --------------------------------------------------
#
# Four folders, six root-level files -- enough rows that the right-click
# context menu (pinned to the grid's top-left corner, covering its own
# fixed height regardless of which row was clicked -- confirmed against the
# installed build) still leaves later rows, and therefore real file names,
# visible below it for the "context-menu" step's own capture. Two of the
# folders have their own file inside, so the "path-bar" step's dive into
# `Documents` shows real content rather than "(empty folder)". Names and
# contents are fixed (no timestamps/sizes asserted on), so the tour -- and
# the SVGs it writes -- are the same on every run.
DEMO_FOLDER_CHILDREN = {
    "Documents": {"Memo.docx": "weekly memo\n", "Budget.xlsx": "numbers\n"},
    "Downloads": {},
    "Music": {},
    "Photos": {"Sunset.jpg": "binary-ish\n", "Mountains.jpg": "binary-ish\n"},
}
DEMO_FILES = {
    "Budget.csv": "category,amount\nrent,1200\n",
    "Notes.txt": "remember the milk\n",
    "Presentation.pptx": "slides\n",
    "Report.pdf": "quarterly report\n",
    "Todo.txt": "buy milk\n",
    "Vacation.jpg": "binary-ish\n",
}


def build_demo_tree(root: Path) -> None:
    """Populates `root` with `DEMO_FOLDER_CHILDREN`/`DEMO_FILES` -- a small
    but varied Finder-style folder, the same one every tour step browses."""
    for name, children in DEMO_FOLDER_CHILDREN.items():
        (root / name).mkdir()
        for child_name, content in children.items():
            (root / name / child_name).write_text(content, encoding="utf-8")
    for name, content in DEMO_FILES.items():
        (root / name).write_text(content, encoding="utf-8")


DEMO_NAMES = (
    *DEMO_FOLDER_CHILDREN,
    *(child for children in DEMO_FOLDER_CHILDREN.values() for child in children),
    *DEMO_FILES,
)


def _demo_sections(root: Path) -> list[PlaceSection]:
    """A fixed, machine-independent sidebar (the real one lists this
    machine's own places) pointing at the demo folder's own subfolders."""
    return [
        PlaceSection(
            "Favorites",
            (
                Place("Demo", root, "folder"),
                Place("Documents", root / "Documents", "folder"),
                Place("Downloads", root / "Downloads", "folder"),
                Place("Photos", root / "Photos", "folder"),
            ),
        )
    ]


# --- driving the app headlessly ---------------------------------------------

_NO_MODS = {"shift": False, "ctrl": False, "alt": False, "cmd": False}
_ESCAPE_EVENT = {
    "KeyPressed": {
        "key": {"Named": "Escape"},
        "modifiers": {"shift": False, "ctrl": False, "alt": False, "meta": False},
        "repeat": False,
    }
}


def _pointer(h: Harness, text: str, *, button: str = "Left", **mods: bool) -> None:
    """A `MouseDown`/`MouseUp` pair wherever `text` painted -- the same
    construction `tests/conftest.py`'s own `pointer()` uses, inlined here
    so this script has no test-only import."""
    found = h.locate_all(text)
    if not found:
        raise AssertionError(f"{text!r} not on screen:\n{h.screen()}")
    position = {"x": found[0][0], "y": found[0][1]}
    modifiers = {**_NO_MODS, **mods}
    h.dispatch({"MouseDown": {"position": position, "button": button, "modifiers": modifiers}})
    h.dispatch({"MouseUp": {"position": position, "button": button}})


def _browse(fm: FileManager, h: Harness) -> None:
    """Step 1: the plain listing, nothing done yet."""


def _icons(fm: FileManager, h: Harness) -> None:
    """Icons view (View > as Icons / Cmd-or-Ctrl+1): a grid of per-type tiles."""
    fm._set_view_mode("icons")
    fm.app.step()


def _list_view(fm: FileManager, h: Harness) -> None:
    """List view (Cmd-or-Ctrl+2): the sortable Name/Modified/Size/Kind table."""
    fm._set_view_mode("list")
    fm.app.step()


def _columns(fm: FileManager, h: Harness) -> None:
    """Columns view (Cmd-or-Ctrl+3): Finder's cascading column browser, with
    a file selected so the inspector column has something to show."""
    fm._set_view_mode("columns")
    report = next(c for c in fm._visible_children(fm.cursor) if c.name == "Report.pdf")
    fm._set_selected_file(report)
    fm.app.step()


def _multi_select(fm: FileManager, h: Harness) -> None:
    """A shift-click range selection -- Finder's own "select a range"
    gesture -- in the List view."""
    fm.sidebar_visible = True
    fm._set_view_mode("list")
    fm.app.step()
    _pointer(h, "Notes.txt")
    _pointer(h, "Todo.txt", shift=True)


def _context_menu(fm: FileManager, h: Harness) -> None:
    """Step 3: a right-click opens the file's own context menu."""
    _pointer(h, "Todo.txt", button="Right")


def _path_bar(fm: FileManager, h: Harness) -> None:
    """Step 4: dismiss the previous step's still-open context menu, turn
    on Finder's opt-in Path Bar (View > Show Path Bar -- the default toolbar
    shows only the folder's name, `chrome.toolbar_bar`), then open
    `Documents` so the bar paints a multi-segment breadcrumb trail."""
    fm.step(_ESCAPE_EVENT)
    fm.show_path_bar = True
    folder = fm.open[fm.active_tab]
    idx = [c.name for c in fm._visible_children(folder)].index("Documents")
    fm.step({"DataTable": [f"fm:grid:{fm.active_tab}", {"RowActivated": {"idx": idx}}]})


def _quick_look(fm: FileManager, h: Harness) -> None:
    """Step 5: breadcrumb back to the demo root (the same `CrumbClicked`
    gesture `tests/test_navigation.py`'s own breadcrumb test drives), select
    a file, and show the preview pane -- VISION.md's own "Quick Look-style"
    name for it."""
    depth = len(fm.root.path.parts) - 1  # the crumb for the demo root itself
    fm.step({"Breadcrumbs": [f"fm:addr:{fm.active_tab}", {"CrumbClicked": {"index": depth}}]})
    _pointer(h, "Notes.txt")
    fm.show_path_bar = False  # back to Finder's default chrome for the remaining captures
    fm.preview_visible = True
    fm.app.step()


def _gallery(fm: FileManager, h: Harness) -> None:
    """Step 6: Gallery view -- the large preview, the filmstrip of per-type
    icon tiles with the selected one highlighted, and the inspector pane
    with the file's information."""
    fm.preview_visible = False
    fm.sidebar_visible = False  # the inspector needs the width at 120 columns
    fm._set_view_mode("gallery")
    report = next(c for c in fm._visible_children(fm.cursor) if c.name == "Report.pdf")
    fm._set_selected_file(report)
    fm.app.step()


@dataclass(frozen=True)
class Step:
    name: str
    action: Callable[[FileManager, Harness], None]


TOUR: tuple[Step, ...] = (
    Step("browse", _browse),  # the default view (List)
    Step("icons", _icons),
    Step("list", _list_view),
    Step("columns", _columns),
    Step("gallery", _gallery),  # Gallery + the inspector pane
    Step("multi-select", _multi_select),
    Step("context-menu", _context_menu),
    Step("path-bar", _path_bar),
    Step("quick-look", _quick_look),
)


# --- rendering a frame to SVG ------------------------------------------------

_CELL_W = 9.0
_CELL_H = 18.0


def _rgb_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = rgb
    return f"#{r:02x}{g:02x}{b:02x}"


def frame_to_svg(qui, cell_w: float = _CELL_W, cell_h: float = _CELL_H) -> str:
    """The current frame of `qui` (a `QuiApp`, e.g. `fm.app.qui`) as an SVG:
    one background `<rect>` plus one `<text>` per run of same-colored
    consecutive cells on a row -- `QuiApp.cell_colors` is the real RGB the
    backend painted (theme-driven), not a hardcoded guess at one."""
    width, height, _scale = qui.viewport()
    width, height = int(width), int(height)
    lines = qui.screen().splitlines()
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width * cell_w:.0f}" '
        f'height="{height * cell_h:.0f}" font-family="monospace" '
        f'font-size="{cell_h * 0.8:.1f}">',
        f'<rect x="0" y="0" width="{width * cell_w:.0f}" height="{height * cell_h:.0f}" '
        f'fill="{_rgb_hex((0, 0, 0))}"/>',
    ]
    for y in range(height):
        line = lines[y] if y < len(lines) else ""
        x = 0
        while x < width:
            ch = line[x] if x < len(line) else " "
            fg, bg = qui.cell_colors(x, y) or ((255, 255, 255), (0, 0, 0))
            run_chars = [ch]
            run_start = x
            x += 1
            while x < width:
                next_ch = line[x] if x < len(line) else " "
                next_colors = qui.cell_colors(x, y) or ((255, 255, 255), (0, 0, 0))
                if next_colors != (fg, bg):
                    break
                run_chars.append(next_ch)
                x += 1
            run_text = "".join(run_chars)
            rx, ry, rw = run_start * cell_w, y * cell_h, len(run_chars) * cell_w
            parts.append(
                f'<rect x="{rx:.1f}" y="{ry:.1f}" width="{rw:.1f}" height="{cell_h:.1f}" '
                f'fill="{_rgb_hex(bg)}"/>'
            )
            if run_text.strip(" "):
                parts.append(
                    f'<text x="{rx:.1f}" y="{ry + cell_h * 0.78:.1f}" fill="{_rgb_hex(fg)}" '
                    f'xml:space="preserve" textLength="{rw:.1f}" lengthAdjust="spacingAndGlyphs">'
                    f"{_xml_escape(run_text)}</text>"
                )
    parts.append("</svg>")
    return "\n".join(parts)


# --- the tour's own entry point ----------------------------------------------


def run_tour(out_dir: Path, *, width: int = 120, height: int = 34) -> list[Path]:
    """Builds the demo folder in its own tmp dir, drives `TOUR` against it,
    and writes `out_dir/<step.name>.svg` for each step. Returns the written
    paths, in tour order."""
    import shutil
    import tempfile

    out_dir.mkdir(parents=True, exist_ok=True)
    tmp_parent = Path(tempfile.mkdtemp(prefix="quadrafiles-showcase-"))
    # A fixed leaf name -- `Demo` -- so the address bar/window title paint
    # something a reader recognizes instead of a random `tmpXXXXXXXX`;
    # `tmp_parent`'s own randomness only keeps concurrent runs collision-free.
    demo_dir = tmp_parent / "Demo"
    demo_dir.mkdir()
    written: list[Path] = []
    try:
        build_demo_tree(demo_dir)
        # A private settings file beside (not inside) `demo_dir`: the tour
        # never reads this machine's own persisted tabs/layout, and the
        # preview pane the quick-look step opens is never restored into the
        # next run's browse step.
        fm = FileManager(
            demo_dir,
            width=width,
            height=height,
            sections=_demo_sections(demo_dir),
            settings_path=tmp_parent / "settings.json",
        )
        h = harness(fm.app)
        try:
            for step in TOUR:
                step.action(fm, h)
                # Layout-dependent views (icon grid, filmstrip) size themselves
                # from the previous frame; settle before capturing.
                for _ in range(3):
                    fm.app.step()
                svg_path = out_dir / f"{step.name}.svg"
                svg_path.write_text(frame_to_svg(fm.app.qui), encoding="utf-8")
                written.append(svg_path)
        finally:
            h.close()
    finally:
        shutil.rmtree(tmp_parent, ignore_errors=True)
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="directory to write the tour's SVGs into")
    parser.add_argument("--width", type=int, default=120, help="viewport width, in cells")
    parser.add_argument("--height", type=int, default=34, help="viewport height, in cells")
    args = parser.parse_args()

    written = run_tour(args.out, width=args.width, height=args.height)
    for path in written:
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
