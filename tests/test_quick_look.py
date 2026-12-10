"""#81 black-box coverage: Quick Look, the floating preview overlay Space
toggles with the type-ahead buffer empty (`FileManager._toggle_quick_look`,
`FileManager._type_select`'s own doc).

Every test here drives a folder big enough to virtualize (#74,
`views.details.grid_leaf`'s own `items_window`): for an ordinary folder
that still fits in one window, quadraui's own `DataTable` claims a bare
Space as engine-side type-ahead before `_handle` ever sees it, the same
pre-existing gap `tests/test_type_select.py`'s own module doc already
describes for every other key that method claims -- Quick Look's own
Space has no way to reach `FileManager._type_select` without it."""

from quadrafiles import FileManager
from quadrafiles.views.details import _DEFAULT_GRID_WINDOW_ROWS

from conftest import click, find_row, let_double_click_window_pass, pointer


def _make_tree(tmp_path):
    """`a.py`/`b.py` with distinct, recognizable first lines, plus enough
    filler files sorting after both ("zzz_..." -- well past 'a'/'b') to
    push the folder over `_DEFAULT_GRID_WINDOW_ROWS`, the same virtualizing
    trick `tests/test_type_select.py`'s own `_make_virtualized_tree`
    uses."""
    (tmp_path / "a.py").write_text("QUICKLOOK_A_FIRST_LINE\nsecond line of a\n")
    (tmp_path / "b.py").write_text("QUICKLOOK_B_FIRST_LINE\nsecond line of b\n")
    for i in range(_DEFAULT_GRID_WINDOW_ROWS + 10):
        (tmp_path / f"zzz_{i:04d}").write_text("")
    return tmp_path


def test_space_opens_an_overlay_with_the_files_first_line(tmp_path, h):
    fm = FileManager(_make_tree(tmp_path), width=120, height=30)
    ui = h(fm)
    x, y = find_row(fm, "a.py")
    click(fm, x, y)
    assert fm.selected_file is not None and fm.selected_file.name == "a.py"
    assert not fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")

    ui.press(" ")

    assert fm.quick_look_open
    assert fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")


def test_down_while_open_shows_the_next_files_content(tmp_path, h):
    fm = FileManager(_make_tree(tmp_path), width=120, height=30)
    ui = h(fm)
    x, y = find_row(fm, "a.py")
    click(fm, x, y)
    ui.press(" ")
    assert fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")

    ui.press("Down")

    assert fm.selected_file is not None and fm.selected_file.name == "b.py"
    assert fm.app.screen_contains("QUICKLOOK_B_FIRST_LINE")
    assert not fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")


def test_escape_closes_it(tmp_path, h):
    fm = FileManager(_make_tree(tmp_path), width=120, height=30)
    ui = h(fm)
    x, y = find_row(fm, "a.py")
    click(fm, x, y)
    ui.press(" ")
    assert fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")

    ui.press("Escape")

    assert not fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")


def test_space_again_closes_it(tmp_path, h):
    """Space toggles: pressing it again while open closes the overlay
    (`FileManager._toggle_quick_look`'s own doc) rather than opening a
    second one."""
    fm = FileManager(_make_tree(tmp_path), width=120, height=30)
    ui = h(fm)
    x, y = find_row(fm, "a.py")
    click(fm, x, y)
    ui.press(" ")
    assert fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")

    ui.press(" ")

    assert not fm.quick_look_open
    assert not fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")


def test_left_right_cycle_a_multi_selection_while_open(sample_tree, h):
    """Left/Right only reach `_on_key` as a plain `KeyPressed` once the
    engine has nothing of its own to consume them -- the gallery's own
    filmstrip (#129, `app.py`'s own `_on_key` doc), not the list view's
    `DataTable`, which still resolves them into its internal column
    cursor first (this module's own doc, and #126's lesson). `sample_tree`
    paints `alpha` (dir), `beta` (dir), `readme.txt` (file, #48's own sort
    order) -- Quick Look only cares that it's a multi-selection, not what
    any one row is."""
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    pointer(ui, "alpha")
    let_double_click_window_pass()
    pointer(ui, "readme.txt", shift=True)
    assert {n.name for n in fm.selected_files} == {"alpha", "beta", "readme.txt"}
    fm.step(
        {"Accelerator": ["fm:accel:view_as_gallery_mac", {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}
    )
    assert fm.view_mode == "gallery"

    ui.press(" ")
    assert fm.quick_look_open
    first = fm.selected_file

    ui.press("Right")

    assert fm.selected_file is not None and fm.selected_file is not first
    assert fm.selected_file in fm.selected_files
    assert {n.name for n in fm.selected_files} == {"alpha", "beta", "readme.txt"}


def test_at_80_columns_the_overlay_fills_the_window(tmp_path, h):
    """Below the 100-column cutoff (`views.preview.QUICK_LOOK_MIN_COLS`)
    the overlay fills the window instead of floating over it -- its own
    top-left border lands right at the screen's own top-left corner."""
    fm = FileManager(_make_tree(tmp_path), width=80, height=24)
    ui = h(fm)
    x, y = find_row(fm, "a.py")
    click(fm, x, y)

    ui.press(" ")

    lines = fm.app.screen().splitlines()
    assert lines[0][0] == "┌"  # a box-drawing top-left corner, at column 0
