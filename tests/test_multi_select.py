"""#48 black-box coverage: multi-select in the details grid. `sample_tree`
paints three rows in sort order -- `alpha` (dir, row 0), `beta` (dir, row
1), `readme.txt` (file, row 2) -- `_sort_key`'s "directories first, then a
natural name sort".

Driven through a real synthesized `MouseDown`/`MouseUp` (`conftest.pointer`)
or a real modifier-bearing `KeyPressed` (`Harness.press`), exactly as the
issue's own verification note asks: the installed quadraui build resolves
a mouse gesture into `TreeTableControllerWireEvent::SelectionSet` itself
(`selection_mode="Multi"`, `views.details._list_leaf`'s own doc) --
nothing here pushes a `SelectionSet` event by hand. The *keyboard*
Shift/plain-arrow variants of the same gestures used to have a known
upstream gap on the list view's own `TreeTableController` (#192,
`BLOCKED_ON_UPSTREAM`) that a flat `DataTable` never had:
`TreeTableController::move_selection_by` had no `mods.shift`-gated
`extend` the way `DataTable::move_cursor` already did, so neither a
Shift+arrow extended nor a plain arrow collapsed an existing
multi-selection. quadraui 0.22.0 (quadraui#3510) closes that gap --
`test_shift_down_on_the_list_views_own_tree_table_now_extends`/
`test_arrow_key_nav_on_the_list_views_own_tree_table_now_collapses`
below cover the keyboard variants the same way the click-driven tests
above already did; the #192 remainder (any app-level wiring the fix
still needs, e.g. this app's own cursor bookkeeping around a keyboard
extend) is separate, queued follow-on work (#250)."""

import pytest
from conftest import let_double_click_window_pass, pointer, settle_tasks

from quadrafiles import FileManager, ops
from quadrafiles.app import DELETE_KEY, DOWN_KEY, MENU_KEY, UNDO_SUPPORTED, _key_event
from quadraui.testing import Harness

needs_undo = pytest.mark.skipif(
    not UNDO_SUPPORTED, reason="no programmatic trash restore on this host (macOS)"
)


def _names(fm: FileManager) -> set[str]:
    return {n.name for n in fm.selected_files}


def _click(ui: Harness, text: str) -> None:
    # A plain click right after another real click lands inside the
    # engine's own double-click detection window (`conftest.py`'s own
    # doc) and would resolve as `RowDoubleClicked`/activation instead of
    # a fresh single-row selection -- not a #48 concern, but every test
    # here fires several clicks back to back, so always clear the window
    # first, same as `let_double_click_window_pass`'s own doc describes.
    let_double_click_window_pass()
    pointer(ui, text)


def _shift_click(ui: Harness, text: str) -> None:
    # Unlike a plain or Ctrl/Cmd click, a Shift click is never eligible for
    # double-click coalescing (confirmed against the installed build), so
    # this skips the wait `_click`/`_ctrl_click` both need.
    pointer(ui, text, shift=True)


def _ctrl_click(ui: Harness, text: str) -> None:
    let_double_click_window_pass()
    pointer(ui, text, ctrl=True)


def test_shift_click_extends_a_contiguous_range_from_the_anchor(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "alpha")
    _shift_click(ui, "readme.txt")

    assert _names(fm) == {"alpha", "beta", "readme.txt"}
    assert "3 of 3 selected" in fm.app.screen()


def test_cmd_ctrl_click_toggles_one_row_in_and_out_of_the_selection(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "alpha")
    _ctrl_click(ui, "beta")

    assert _names(fm) == {"alpha", "beta"}
    assert "2 of 3 selected" in fm.app.screen()

    _ctrl_click(ui, "beta")  # toggle it back off

    assert _names(fm) == {"alpha"}
    assert "2 of 3 selected" not in fm.app.screen()


def test_shift_down_on_the_list_views_own_tree_table_now_extends(sample_tree, h):
    """#192/#250: the installed quadraui build's `TreeTableController`
    (the list view's own grid, #132/#175) now reports a Shift+Down as a
    `SelectionSet` extending the range from the anchor, the same as a
    Shift+click (`test_shift_click_extends_a_contiguous_range_from_the_
    anchor` above) -- `TreeTableController::move_selection_by` honoring
    `mods.shift` (quadraui#3510, shipped 0.22.0), not something this
    app's own code decides."""
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    fm.step(_key_event(DOWN_KEY))  # select alpha, row 0

    ui.press("Down", shift=True)  # extends the range onto beta

    assert _names(fm) == {"alpha", "beta"}


def test_plain_click_collapses_a_multi_selection_to_one_row(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "alpha")
    _shift_click(ui, "readme.txt")
    assert len(fm.selected_files) == 3

    _click(ui, "beta")

    assert _names(fm) == {"beta"}
    assert fm.selected_file is not None and fm.selected_file.name == "beta"


def test_arrow_key_nav_on_the_list_views_own_tree_table_now_collapses(sample_tree, h):
    """#192/#250: once the installed quadraui build's `TreeTableController`
    has a multi-selection active, a plain (unmodified) Down arrow now
    reports a fresh `RowSelected` for the row the cursor moved to (or
    stays on, at the last row), collapsing the selection down to it --
    the same `TreeTableController::move_selection_by` fix
    (quadraui#3510, shipped 0.22.0) as the Shift+arrow extend above. A
    real plain *click* already collapsed it correctly
    (`test_plain_click_collapses_a_multi_selection_to_one_row` above);
    the keyboard variant now matches."""
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "alpha")
    _shift_click(ui, "readme.txt")
    assert len(fm.selected_files) == 3

    fm.step(_key_event(DOWN_KEY))

    assert _names(fm) == {"readme.txt"}


def test_duplicate_acts_on_the_full_selection(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "alpha")
    _ctrl_click(ui, "beta")

    fm.step({"Accelerator": ["fm:accel:duplicate", {"shift": False, "ctrl": False, "alt": False, "cmd": False}]})
    settle_tasks(fm)

    names = {c.name for c in fm.open[fm.active_tab].children}
    assert "alpha copy" in names
    assert "beta copy" in names
    assert "duplicated 2 items" in fm.message
    assert _names(fm) == {"alpha copy", "beta copy"}


def test_copy_then_paste_pastes_every_selected_item(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "alpha")
    _ctrl_click(ui, "readme.txt")

    fm.step({"Accelerator": ["fm:accel:copy", {"shift": False, "ctrl": False, "alt": False, "cmd": False}]})
    assert "copied 2 items" in fm.message

    fm._navigate(fm._node_for(sample_tree / "beta"))
    fm.step({"Accelerator": ["fm:accel:paste", {"shift": False, "ctrl": False, "alt": False, "cmd": False}]})
    settle_tasks(fm)

    names = {c.name for c in fm.open[fm.active_tab].children}
    assert names == {"alpha", "readme.txt"}
    assert (sample_tree / "beta" / "alpha" / "notes.txt").read_text() == "notes"
    assert (sample_tree / "beta" / "readme.txt").exists()


def _trash_many_label(n: int) -> str:
    """The multi-row context menu's trash item, in this host's own wording."""
    return f"Delete {n} Items" if ops.DELETE_VERB == "Delete" else f"Move {n} Items to Trash"


def test_move_to_trash_acts_on_the_full_selection_with_one_undo_toast(monkeypatch, sample_tree, h):
    # `SKIP_DELETE_CONFIRM` (#91): this suite's own host already trusts the
    # Undo toast -- force the still-confirming (real macOS) path back on so
    # this test keeps covering the confirm dialog's own multi-item wording.
    monkeypatch.setattr(ops, "SKIP_DELETE_CONFIRM", False)
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "beta")
    _ctrl_click(ui, "readme.txt")

    fm.step(_key_event(DELETE_KEY))
    dialog_screen = fm.app.screen()
    assert f"Move 2 items to the {ops.TRASH_NOUN}?" in dialog_screen

    fm.step(_key_event({"Named": "Enter"}))  # the dialog's default button
    settle_tasks(fm)

    names = {c.name for c in fm.open[fm.active_tab].children}
    assert names == {"alpha"}
    assert not (sample_tree / "beta").exists()
    assert not (sample_tree / "readme.txt").exists()
    toast_screen = fm.app.screen()
    assert f"Moved 2 items to {ops.TRASH_NOUN}" in toast_screen


@needs_undo
def test_undo_after_a_multi_trash_restores_every_item(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "beta")
    _ctrl_click(ui, "readme.txt")
    fm.step(_key_event(DELETE_KEY))
    fm.step(_key_event({"Named": "Enter"}))
    settle_tasks(fm)

    fm.step({"ToastActionClicked": "undo"})

    names = {c.name for c in fm.open[fm.active_tab].children}
    assert names == {"alpha", "beta", "readme.txt"}
    assert (sample_tree / "beta").exists()
    assert (sample_tree / "readme.txt").exists()
    assert "restored 2 items" in fm.app.screen()


def test_context_menu_for_a_multi_selection_shows_batch_items(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "alpha")
    _ctrl_click(ui, "beta")

    fm.step(_key_event(MENU_KEY))

    menu_screen = fm.app.screen()
    assert _trash_many_label(2) in menu_screen
    assert "Duplicate 2 Items" in menu_screen
    # Single-row-only actions have no sane multi-row meaning and are left off.
    assert "Open" not in menu_screen
    assert "Rename" not in menu_screen


def test_get_info_for_a_multi_selection_reports_an_aggregate(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")  # 5 bytes
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _click(ui, "beta")
    _ctrl_click(ui, "readme.txt")

    fm.step({"Accelerator": ["fm:accel:get_info", {"shift": False, "ctrl": False, "alt": False, "cmd": False}]})

    screen = fm.app.screen()
    assert "2 items" in screen
    assert "Size: 5 B" in screen
