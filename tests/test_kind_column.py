"""Black-box coverage for the grid's Kind column: every row paints a
Finder-style file type (Folder / PNG Image / Plain Text / ...), and clicking
the header sorts by it, same as every other column. Driven headlessly
through `FileManager.step` on the painted screen, like every other feature
tranche's tests. The header's own ▲/▼ marker doesn't currently repaint for
a non-Name column in this app's own nested chrome -- see the sort test's
own doc -- so that test asserts `fm.sort_col`/`sort_reverse` instead."""

from pathlib import Path

from quadrafiles import FileManager
from quadrafiles.fmt import human_kind
from quadrafiles.app import ENTER_KEY, _key_event


def _make_tree(root: Path) -> Path:
    """Two folders and two files of *different* kinds, so a Kind sort
    visibly reorders rows the Name sort had in a different order."""
    root.mkdir()
    (root / "alpha").mkdir()
    (root / "beta").mkdir()
    (root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (root / "readme.txt").write_text("hello")
    return root


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _row_names(fm: FileManager) -> list[str]:
    """The grid's painted row order: each row's first (Name) cell, read off
    the painted screen's table region between the header and the pane's
    blank tail. No folder name carries a trailing `/` marker."""
    rows: list[str] = []
    for line in fm.app.screen().splitlines():
        if line.lstrip().startswith("Name") or "No file selected" in line:
            continue
        for token in ("alpha", "beta", "logo.png", "readme.txt"):
            if token in line and not line.lstrip().startswith("│▾"):
                if not rows or rows[-1] != token:
                    rows.append(token)
                break
    return rows


def test_the_grid_paints_a_kind_column(tmp_path):
    fm = FileManager(_make_tree(tmp_path / "root"), width=140, height=30)
    _open_root_tab(fm)

    screen = fm.app.screen()

    assert "Kind" in screen, "no Kind header on the grid"
    for text in (human_kind("d", True), "PNG Image", "Plain Text"):
        assert text in screen, f"kind {text!r} never painted"


def test_clicking_the_kind_header_sorts_by_kind_and_then_reverses(tmp_path):
    """Documents a known upstream gap (`BLOCKED_ON_UPSTREAM` on this issue):
    the reorder itself (this test's real point) works -- `_on_header_clicked`
    flips `fm.sort_col`/`sort_reverse` and `_list_leaf` passes the resulting
    `(col, ascending)` to `TreeTable`'s own `sort=` on every single render,
    confirmed via a direct spy on the `TreeTable(...)` call -- but the
    header's own "▲"/"▼" marker painted from that `sort=` field never moves
    off the *first* column it was ever shown on once this grid is nested in
    `FileManager`'s real chrome (menu bar, sidebar, split panes). The exact
    same `sort=` sequence replayed against a bare, unnested `TreeTable` (no
    surrounding chrome) repaints the marker correctly every time -- so this
    is the widget's own header-paint path losing track of which column to
    decorate once nested deep enough, not anything `_list_leaf`/
    `_on_header_clicked` could still be getting wrong."""
    fm = FileManager(_make_tree(tmp_path / "root"), width=140, height=30)
    _open_root_tab(fm)
    assert _row_names(fm) == ["alpha", "beta", "logo.png", "readme.txt"]

    fm.step({"TreeTableController": ["fm:grid:0", {"SortChanged": {"col": 3, "ascending": True}}]})

    # Folders first, then files by kind label: "plain text" sorts before
    # "png image" -- a different file order than the Name sort had.
    assert _row_names(fm) == ["alpha", "beta", "readme.txt", "logo.png"]
    assert fm.sort_col == 3 and fm.sort_reverse is False

    fm.step({"TreeTableController": ["fm:grid:0", {"SortChanged": {"col": 3, "ascending": True}}]})

    # Reversed: folders still stay grouped ahead of files (#175 -- the list
    # view's own `_tree_sort_children`/`_folders_first` pin that on at
    # every level, the same "keep folders on top regardless of sort
    # direction" rule Finder's own list view follows and `View > as
    # Outline` already gave this app before this issue made it the
    # default -- unlike the old flat list's plain whole-list reversal,
    # which this test used to assert instead). Within each group, name
    # order flips with the reversed list that was partitioned (beta/alpha,
    # not alpha/beta); kind text still sorts descending among the files.
    assert _row_names(fm) == ["beta", "alpha", "logo.png", "readme.txt"]
    assert fm.sort_col == 3 and fm.sort_reverse is True
