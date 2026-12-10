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
from quadrafiles.app import (
    DOWN_KEY,
    LEFT_KEY,
    MENU_VIEW_COLUMNS_ID,
    MENU_VIEW_LIST_ID,
    RIGHT_KEY,
    _key_event,
    _menu_bar,
)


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


def test_view_menu_switches_into_and_back_out_of_columns_mode(sample_tree):
    """#129 superseded the old plain toggle: "as Columns"/"as List" are now
    two items of the View menu's own mutually-exclusive switcher, not one
    item that flips itself back and forth."""
    fm = FileManager(sample_tree, width=120, height=30)
    assert fm.view_mode == "list"

    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})
    assert fm.view_mode == "columns"
    assert "alpha" in fm.app.screen() and "beta" in fm.app.screen()

    fm.step({"MenuActivated": MENU_VIEW_LIST_ID})
    assert fm.view_mode == "list"


def test_columns_menu_item_is_checked_only_while_active(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    node = _menu_bar(sidebar_visible=True, preview_visible=False, has_clipboard=False, view_mode=fm.view_mode)
    label = node.build(node.id, {})  # typed `MenuBar` node now; this is its own wire dict
    items = [i for menu in label["menu_bar"]["items"] for i in menu["submenu"] if i.get("id")]
    columns_item = next(i for i in items if i["id"] == MENU_VIEW_COLUMNS_ID)
    list_item = next(i for i in items if i["id"] == MENU_VIEW_LIST_ID)
    assert columns_item["label"]["spans"][0]["text"] == "as Columns"
    assert list_item["checked"] is True and columns_item["checked"] is False

    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})
    node = _menu_bar(sidebar_visible=True, preview_visible=False, has_clipboard=False, view_mode=fm.view_mode)
    label = node.build(node.id, {})  # typed `MenuBar` node now; this is its own wire dict
    items = [i for menu in label["menu_bar"]["items"] for i in menu["submenu"] if i.get("id")]
    columns_item = next(i for i in items if i["id"] == MENU_VIEW_COLUMNS_ID)
    list_item = next(i for i in items if i["id"] == MENU_VIEW_LIST_ID)
    assert columns_item["checked"] is True and list_item["checked"] is False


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


def test_selecting_twice_in_the_same_column_keeps_keyboard_focus_there(sample_tree):
    """Review finding (#50): arrow-Down (`SelectionChanged`) onto one
    folder row and then another, both in `fm:col:0`, must leave *real
    engine* focus on `fm:col:0` -- not jump it to the new column the
    second selection's own folder just opened. Before the fix,
    `_select_column` set `table_focus = True` (hence `_focus_grid`) before
    updating `selected_file`, so `focus_id` read the *previous* event's
    chain and sent focus one column ahead of where the keyboard actually
    was, breaking a keyboard walk down a column of folders after the
    first step. Proven behaviourally, not by reading engine-internal
    state (`QuiApp` only reports a `FocusChanged` for engine-initiated
    focus moves like Tab cycling, never for this app's own
    `actions.set_focus`, so there's nothing in `fm.app`'s own public
    surface to assert on directly): a real, un-targeted Down keypress
    after the two selects either continues walking column 0's own rows
    (fixed) or lands inside column 1, alpha's children (broken)."""
    (sample_tree / "gamma").mkdir()
    fm = FileManager(sample_tree, width=120, height=30)
    alpha_idx = _idx(fm, fm.cursor, "alpha")
    beta_idx = _idx(fm, fm.cursor, "beta")
    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})

    _select(fm, 0, alpha_idx)
    _select(fm, 0, beta_idx)
    assert fm.selected_file is not None and fm.selected_file.name == "beta"

    fm.step(_key_event(DOWN_KEY))

    assert fm.selected_file is not None and fm.selected_file.name == "gamma", (
        f"Down after two column-0 selects should keep walking column 0 (beta -> gamma), "
        f"not land somewhere else -- got {fm.selected_file.name if fm.selected_file else None!r}"
    )


def test_right_then_left_move_focus_between_columns(sample_tree):
    """Review finding (#50): Right moves real engine focus one column
    deeper (into the column a folder selection just opened), Left moves it
    back out -- the only way back to a shallower column with the keyboard
    alone, since nothing else maps to it. Proven the same behavioural way
    as the test above: where a plain Down lands reveals which column
    actually holds real engine focus."""
    (sample_tree / "alpha" / "second.txt").write_text("x")
    fm = FileManager(sample_tree, width=120, height=30)
    alpha_idx = _idx(fm, fm.cursor, "alpha")
    alpha_node = fm._visible_children(fm.cursor)[alpha_idx]
    fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})

    _select(fm, 0, alpha_idx)  # opens column 1 (alpha's children) but keeps focus on column 0

    fm.step(_key_event(RIGHT_KEY))  # moves real engine focus one column deeper, onto column 1
    fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file is not None and fm.selected_file.parent is alpha_node, (
        "Down after Right should land inside column 1 (alpha's own children) -- Right never "
        "moved real engine focus there"
    )

    fm.step(_key_event(LEFT_KEY))  # moves real engine focus back out, onto column 0
    fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file is not None and fm.selected_file.parent is fm.cursor, (
        "Down after Left should land back inside column 0 -- Left never moved real engine "
        "focus back"
    )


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
