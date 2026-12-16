"""#81 black-box coverage: Quick Look, the floating preview overlay Space
toggles with the type-ahead buffer empty (`FileManager._toggle_quick_look`,
`FileManager._type_select`'s own doc).

Every test here opens the tab in Icons view (`MENU_VIEW_ICONS_ID`), not the
default List view: until quadraui 0.18.0, the installed build's
`TreeTableController` (#175, the list view's own grid) claimed a bare Space
on a selected *non-branch* row for its own (here, no-op) `ToggleExpand`
handling before it ever became a plain `KeyPressed`, so Quick Look's Space
had no way to reach `FileManager._toggle_quick_look` for a selected file
row in List view at all. Fixed upstream in 0.18.0 (quadraui#3338): a Space
with nothing to expand/collapse now resolves to `Handled::Ignored` instead
of `Handled::Consumed`, so it reaches the host normally --
`test_list_view_space_opens_quick_look_in_the_list_view_too` covers that.
`IconGrid` never had this claim on Space, so every other test below still
exercises the real Quick Look overlay/cycling logic through Icons view,
which stays a valid, simpler way to drive the same logic."""

from quadrafiles import FileManager
from quadrafiles.app import DELETE_KEY, _key_event
from quadrafiles.views.chrome import MENU_VIEW_ICONS_ID

from conftest import let_double_click_window_pass, pointer


def _make_tree(tmp_path):
    """`a.py`/`b.py` with distinct, recognizable first lines, plus one
    empty directory -- a pre-existing, unrelated `icon_grid_table`/
    `gallery` quirk (confirmed present on the pre-#175 base commit too)
    makes a click-by-text selection land on nothing at all in a folder
    with *no* directories at all; harmless here since none of these
    tests care about `_dummy` itself."""
    (tmp_path / "_dummy").mkdir()
    (tmp_path / "a.py").write_text("QUICKLOOK_A_FIRST_LINE\nsecond line of a\n")
    (tmp_path / "b.py").write_text("QUICKLOOK_B_FIRST_LINE\nsecond line of b\n")
    return tmp_path


def _open_icons_tab(fm: FileManager) -> None:
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})


def test_space_opens_an_overlay_with_the_files_first_line(tmp_path, h):
    fm = FileManager(_make_tree(tmp_path), width=120, height=30)
    _open_icons_tab(fm)
    ui = h(fm)
    ui.click_text("a.py")
    assert fm.selected_file is not None and fm.selected_file.name == "a.py"
    assert not fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")

    ui.press(" ")

    assert fm.quick_look_open
    assert fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")


def test_down_while_open_shows_the_next_files_content(tmp_path, h):
    fm = FileManager(_make_tree(tmp_path), width=120, height=30)
    _open_icons_tab(fm)
    ui = h(fm)
    ui.click_text("a.py")
    ui.press(" ")
    assert fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")

    ui.press("Down")

    assert fm.selected_file is not None and fm.selected_file.name == "b.py"
    assert fm.app.screen_contains("QUICKLOOK_B_FIRST_LINE")
    assert not fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")


def test_escape_closes_it(tmp_path, h):
    fm = FileManager(_make_tree(tmp_path), width=120, height=30)
    _open_icons_tab(fm)
    ui = h(fm)
    ui.click_text("a.py")
    ui.press(" ")
    assert fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")

    ui.press("Escape")

    assert not fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")


def test_space_again_closes_it(tmp_path, h):
    """Space toggles: pressing it again while open closes the overlay
    (`FileManager._toggle_quick_look`'s own doc) rather than opening a
    second one."""
    fm = FileManager(_make_tree(tmp_path), width=120, height=30)
    _open_icons_tab(fm)
    ui = h(fm)
    ui.click_text("a.py")
    ui.press(" ")
    assert fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")

    ui.press(" ")

    assert not fm.quick_look_open
    assert not fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")


def test_left_right_cycle_a_multi_selection_while_open(sample_tree, h):
    """Left/Right only reach `_on_key` as a plain `KeyPressed` once the
    engine has nothing of its own to consume them -- the gallery's own
    filmstrip (#129, `app.py`'s own `_on_key` doc). `sample_tree` paints
    `alpha` (dir), `beta` (dir), `readme.txt` (file, #48's own sort order)
    -- Quick Look only cares that it's a multi-selection, not what any one
    row is."""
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
    _open_icons_tab(fm)
    ui = h(fm)
    ui.click_text("a.py")

    ui.press(" ")

    lines = fm.app.screen().splitlines()
    assert lines[0][0] == "┌"  # a box-drawing top-left corner, at column 0


def test_list_view_space_opens_quick_look_in_the_list_view_too(tmp_path, h):
    """quadraui#3338 (0.18.0): a bare Space on a selected non-branch
    `TreeTableController` row (the default List view's own grid, #175) no
    longer gets claimed by the engine's own (here, no-op) `ToggleExpand`
    handling -- it now reaches Python as a plain `KeyPressed`, same as
    every other view mode, so Quick Look opens here too (see the module
    doc for the history: every other test in this file still uses Icons
    view, which never had this gap)."""
    fm = FileManager(_make_tree(tmp_path), width=120, height=30)
    ui = h(fm)
    ui.click_text("a.py")
    assert fm.selected_file is not None and fm.selected_file.name == "a.py"

    ui.press(" ")

    assert fm.quick_look_open is True
    assert fm.app.screen_contains("QUICKLOOK_A_FIRST_LINE")

    # A sanity check that this file's own row still receives *other* keys
    # normally -- Delete still queues the trash confirmation dialog.
    fm.step(_key_event(DELETE_KEY))
    assert "Move" in fm.app.screen() or "Delete" in fm.app.screen()
