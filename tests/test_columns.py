"""#50 black-box coverage: the View menu's "View as Columns" toggle paints a
Miller-columns layout -- each level its own scrollable `list`, selecting a
directory row opens the next column to it (or a file previews, same as list
view), picking a different row at a shallower depth drops every column past
it, and Back/Forward still work. Driven with hand-built `List` events
(`{"List": [widget_id, {...}]}`), the same convention `conftest.py`'s own
`activate_child` uses for the details grid's `DataTable` events -- the
installed quadraui build's own black-box test harness (`quadraui.testing`)
doesn't yet know how to walk into a `scroll` node's content for its
`find(role=...)`/`.row()` sugar, so this drives/asserts through
`FileManager.step`/`fm.app.screen()` directly instead, same as the rest of
this suite's `DataTable`-event tests already do."""

import os
import sys

import pytest

from quadrafiles import FileManager
from quadrafiles.app import MENU_VIEW_COLUMNS_ID, _menu_bar


def _select(fm: FileManager, depth: int, idx: int) -> None:
    fm.step({"List": [f"fm:col:{depth}", {"SelectionChanged": {"idx": idx}}]})


def _activate(fm: FileManager, depth: int, idx: int) -> None:
    fm.step({"List": [f"fm:col:{depth}", {"ItemActivated": {"idx": idx}}]})


def _idx(fm: FileManager, folder, name: str) -> int:
    """`name`'s index among `folder`'s own painted children -- looked up
    rather than hardcoded, so a test doesn't depend on this app's own
    Name-sorts-directories-first convention staying exactly what it is
    today."""
    return [c.name for c in fm._visible_children(folder)].index(name)


def test_view_menu_toggles_into_and_out_of_columns_mode(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    assert fm.view_mode == "list"

    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})
    assert fm.view_mode == "columns"
    assert "alpha" in fm.app.screen() and "beta" in fm.app.screen()

    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})
    assert fm.view_mode == "list"


def test_columns_menu_item_label_flips_with_the_mode(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    label = _menu_bar(sidebar_visible=True, preview_visible=False, has_clipboard=False, view_mode=fm.view_mode)
    items = [i for menu in label["menu_bar"]["items"] for i in menu["submenu"]]
    item = next(i for i in items if i["id"] == MENU_VIEW_COLUMNS_ID)
    assert item["label"]["spans"][0]["text"] == "View as Columns"

    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})
    label = _menu_bar(sidebar_visible=True, preview_visible=False, has_clipboard=False, view_mode=fm.view_mode)
    items = [i for menu in label["menu_bar"]["items"] for i in menu["submenu"]]
    item = next(i for i in items if i["id"] == MENU_VIEW_COLUMNS_ID)
    assert item["label"]["spans"][0]["text"] == "View as List"


def test_selecting_a_folder_row_opens_the_next_column(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    idx = _idx(fm, fm.cursor, "alpha")
    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})

    _select(fm, 0, idx)

    assert fm.selected_file is not None and fm.selected_file.name == "alpha"
    assert "notes.txt" in fm.app.screen()  # alpha's own child, in the new column


def test_selecting_a_file_row_shows_the_preview_pane_not_a_new_column(sample_tree):
    (sample_tree / "readme.txt").write_text("zzqMARKERzz")
    fm = FileManager(sample_tree, width=120, height=30)
    fm._toggle_preview()
    idx = _idx(fm, fm.cursor, "readme.txt")
    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})

    _select(fm, 0, idx)

    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"
    assert "zzqMARKERzz" in fm.app.screen()  # the existing preview pane, not a 2nd column


def test_a_different_shallower_selection_drops_every_deeper_column(sample_tree):
    (sample_tree / "alpha" / "deep").mkdir()
    fm = FileManager(sample_tree, width=120, height=30)
    alpha_idx = _idx(fm, fm.cursor, "alpha")
    beta_idx = _idx(fm, fm.cursor, "beta")
    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})

    _select(fm, 0, alpha_idx)
    _select(fm, 1, 0)  # alpha's only child: deep
    assert "deep" in fm.app.screen()

    _select(fm, 0, beta_idx)  # beta instead of alpha

    assert fm.selected_file is not None and fm.selected_file.name == "beta"
    assert "deep" not in fm.app.screen()


def test_activating_a_folder_row_navigates_in_place_like_list_view(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    idx = _idx(fm, fm.cursor, "alpha")
    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})

    _activate(fm, 0, idx)  # double-click/Enter on "alpha"

    assert fm.cursor.name == "alpha"
    assert fm.selected_file is None
    assert "notes.txt" in fm.app.screen()


def test_back_still_returns_to_the_previous_folder_in_columns_mode(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    idx = _idx(fm, fm.cursor, "alpha")
    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})

    _activate(fm, 0, idx)  # into "alpha"
    assert fm.cursor.name == "alpha"

    fm._go_back()

    assert fm.cursor.path == sample_tree
    assert "alpha" in fm.app.screen() and "beta" in fm.app.screen()


def test_activating_a_file_row_queues_opening_it(sample_tree):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree, width=120, height=30)
    idx = _idx(fm, fm.cursor, "readme.txt")
    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})

    _activate(fm, 0, idx)

    assert fm.actions.opened == [str(sample_tree / "readme.txt")]


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX perms, non-root")
def test_an_unreadable_folder_shows_its_error_as_its_own_column(sample_tree):
    locked = sample_tree / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        fm = FileManager(sample_tree, width=120, height=30)
        idx = _idx(fm, fm.cursor, "locked")
        fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})

        _select(fm, 0, idx)

        assert "Can't read" in fm.app.screen()
    finally:
        locked.chmod(0o755)
