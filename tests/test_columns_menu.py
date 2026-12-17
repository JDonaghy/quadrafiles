"""#207 (slice 3 of #98): wiring for the column-picker menu and menu-driven
reorder on top of #205's settings model and #206's dynamic grid -- a real
column-header right-click has no stand-in on the pinned engine yet
(`quadrauiJDonaghy/quadraui#3101`, `overlays.column_menu_items`'s own
doc), so this app offers the same checkable list two other ways instead:
the background context menu's own "Columns" submenu (right-click on empty
space, mirroring `sort_by_menu_items`/`view_menu_items`) and the View
menu's "Show View Options" submenu, which also carries "Move Column
Left"/"Right" -- the menu-driven stand-in for a real header drag.

Driven headlessly through `FileManager.step`/`fm.app.screen()`, same as
the rest of this suite -- see `conftest.py`'s module doc."""

from __future__ import annotations

from quadrafiles import FileManager, keymap
from quadrafiles.app import (
    ENTER_KEY,
    MENU_VIEW_COLUMN_MOVE_LEFT_ID,
    MENU_VIEW_COLUMN_MOVE_RIGHT_ID,
    MENU_VIEW_SHOW_VIEW_OPTIONS_ID,
    _key_event,
    _menu_bar,
)
from quadrafiles.views.overlays import column_menu_items

NO_MODS = {"shift": False, "ctrl": False, "alt": False, "cmd": False}
ESCAPE_KEY = {"Named": "Escape"}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers (same shape `tests/test_hidden_files.py`'s
    own `_accel` helper builds)."""
    return {"Accelerator": [accel_id, NO_MODS]}


def _right_click_empty_grid_space(ui) -> None:
    """A real right-click below the details grid's last row -- deliberately
    off every row, same construction `tests/test_context_menu.py`'s own
    helper of the same name uses."""
    last_row = ui.find(role="tree_table_controller").rows[-1]
    x, y = ui.locate_all(last_row.cells[0].strip())[0]
    position = {"x": x, "y": y + 1.0}
    ui.dispatch({"MouseDown": {"position": position, "button": "Right", "modifiers": NO_MODS}})
    ui.dispatch({"MouseUp": {"position": position, "button": "Right"}})


def _menu_bar_wire(**kwargs) -> dict:
    """`_menu_bar(**kwargs)` is a typed `quadraui.app.MenuBar` node --
    `node.build(node.id, {})` is the same wire dict a real render would
    produce, the direct-call equivalent `tests/test_menu_bar.py`'s own
    helper of the same name already uses."""
    node = _menu_bar(**kwargs)
    return node.build(node.id, {})


def _show_view_options_submenu(wire: dict) -> list[dict]:
    view_menu = next(m for m in wire["menu_bar"]["items"] if m["id"] == "menu:view")
    show_view_options = next(i for i in view_menu["submenu"] if i.get("id") == MENU_VIEW_SHOW_VIEW_OPTIONS_ID)
    return show_view_options["submenu"]


# --- the column picker: background menu + View menu, checkable --------------


def test_background_menu_has_a_columns_submenu(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    _right_click_empty_grid_space(ui)

    assert "Columns" in fm.app.screen()


def test_column_menu_items_checks_exactly_the_visible_optional_columns(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    items = column_menu_items(fm)

    assert [i["label"]["spans"][0]["text"] for i in items] == [
        "Size",
        "Modified",
        "Kind",
        "Created",
        "Date Added",
        "Tags",
        "Permissions",
    ]
    checked = {i["id"]: i["checked"] for i in items}
    assert checked == {
        "column:size": True,
        "column:modified": True,
        "column:kind": True,
        "column:created": False,
        "column:date_added": False,
        "column:tags": False,
        "column:permissions": False,
    }


def test_view_menus_show_view_options_submenu_matches_the_background_menu(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    wire = _menu_bar_wire(sidebar_visible=True, preview_visible=False, has_clipboard=False, fm=fm)
    submenu = _show_view_options_submenu(wire)
    column_rows = [i for i in submenu if i.get("id", "").startswith("column:")]

    assert [i["id"] for i in column_rows] == [i["id"] for i in column_menu_items(fm)]
    assert [i.get("checked") for i in column_rows] == [i["checked"] for i in column_menu_items(fm)]
    move_ids = [i["id"] for i in submenu if i.get("id") in (MENU_VIEW_COLUMN_MOVE_LEFT_ID, MENU_VIEW_COLUMN_MOVE_RIGHT_ID)]
    assert move_ids == [MENU_VIEW_COLUMN_MOVE_LEFT_ID, MENU_VIEW_COLUMN_MOVE_RIGHT_ID]


def test_unchecking_kind_in_the_background_menu_hides_it_and_checking_created_shows_it(sample_tree, h):
    """The full issue's own acceptance ("unchecking Kind removes the Kind
    header; checking Created adds the column") driven through the
    background menu's "Columns" submenu -- the nearest reachable stand-in
    for the real column-header right-click #3101 would otherwise anchor
    this at (`overlays.column_menu_items`'s own doc)."""
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    assert "Kind" in fm.app.screen()
    assert "Created" not in fm.app.screen()

    _right_click_empty_grid_space(ui)
    fm.step({"ContextMenuItemActivated": "column:kind"})
    fm.step(_key_event(ESCAPE_KEY))  # dismiss the overlay before reopening it

    assert "Kind" not in fm.app.screen()
    assert "kind" in fm._settings.hidden_columns

    _right_click_empty_grid_space(ui)
    fm.step({"ContextMenuItemActivated": "column:created"})
    fm.step(_key_event(ESCAPE_KEY))

    assert "Created" in fm.app.screen()
    assert "created" not in fm._settings.hidden_columns


def test_toggling_a_column_through_the_view_menu_flips_the_same_settings(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    assert "Kind" in fm.app.screen()

    fm._on_menu_activated("column:kind")

    assert "Kind" not in fm.app.screen()
    assert "kind" in fm._settings.hidden_columns


def test_a_column_visibility_change_survives_a_new_file_manager(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm._on_menu_activated("column:created")  # check Created on
    fm._flush_settings()

    # Every `FileManager()` built in a test shares this same settings file
    # (`tests/conftest.py`'s own autouse `_no_desktop_windows` doc) -- the
    # same "second instance reads back what the first one wrote" restart
    # simulation `tests/test_settings.py` already relies on.
    restarted = FileManager(sample_tree)

    assert "created" not in restarted._settings.hidden_columns


# --- menu-driven reorder: Move Column Left/Right -----------------------------


def test_can_move_column_is_false_past_either_edge_of_the_visible_list(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm._on_header_clicked(1)  # Size: the first (leftmost) optional column
    assert fm._can_move_column(-1) is False
    assert fm._can_move_column(1) is True

    fm._on_header_clicked(3)  # Kind: the last (rightmost) optional column
    assert fm._can_move_column(1) is False
    assert fm._can_move_column(-1) is True


def test_move_column_right_swaps_with_the_next_visible_column_and_keeps_sort_col_tracking_it(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._on_header_clicked(1)  # sort by Size

    fm._move_column(1)

    assert fm._settings.column_order[:3] == ("modified", "size", "kind")
    assert fm._active_sort_column_ids()[fm.sort_col] == "size"
    screen = fm.app.screen()
    assert screen.index("Modified") < screen.index("Size")


def test_move_column_left_swaps_with_the_previous_visible_column(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._on_header_clicked(2)  # sort by Modified

    fm._move_column(-1)

    assert fm._settings.column_order[:3] == ("modified", "size", "kind")
    assert fm._active_sort_column_ids()[fm.sort_col] == "modified"


def test_move_column_steps_over_a_hidden_column_to_the_next_visible_one(sample_tree):
    """A hidden column sitting between two visible ones in the full
    `column_order` must not block a move -- `_move_column` swaps against
    the nearest *visible* neighbor, not merely the adjacent slot in the
    full order list."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._settings.column_order = ("size", "created", "modified", "kind")
    fm._on_header_clicked(1)  # sort by Size (still position 1: Created is hidden)

    fm._move_column(1)

    # The *visible* order is what moved -- Size and Modified swapped places
    # around the still-hidden Created, the same as if it weren't there at
    # all (`views.details._resolved_column_ids` drops it either way).
    assert [c for c in fm._settings.column_order if c != "created"] == ["modified", "size", "kind"]
    assert fm._active_sort_column_ids()[fm.sort_col] == "size"


def test_move_column_accelerator_fires_the_same_handler(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._on_header_clicked(1)  # sort by Size

    fm.step(_accel("fm:accel:column_move_right"))

    assert fm._settings.column_order[:3] == ("modified", "size", "kind")


def test_move_column_through_the_view_menus_move_items(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._on_header_clicked(1)  # sort by Size

    fm._on_menu_activated(MENU_VIEW_COLUMN_MOVE_RIGHT_ID)

    assert fm._settings.column_order[:3] == ("modified", "size", "kind")


def test_view_menus_move_items_disable_at_the_edge_the_same_way_can_move_column_does(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._on_header_clicked(1)  # Size: leftmost optional column, can't move further left

    wire = _menu_bar_wire(sidebar_visible=True, preview_visible=False, has_clipboard=False, sort_col=fm.sort_col, fm=fm)
    submenu = _show_view_options_submenu(wire)
    move_left = next(i for i in submenu if i.get("id") == MENU_VIEW_COLUMN_MOVE_LEFT_ID)
    move_right = next(i for i in submenu if i.get("id") == MENU_VIEW_COLUMN_MOVE_RIGHT_ID)

    assert move_left["disabled"] is True
    assert move_right.get("disabled", False) is False


def test_move_column_is_a_no_op_with_nothing_reorderable_sorted(sample_tree):
    """`sort_col` pointing at Name (never reorderable) leaves both
    `_can_move_column` directions `False` and `_move_column` a no-op --
    there is no "current column" to move."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    assert fm.sort_col == 0  # Name, the fresh-session default

    assert fm._can_move_column(-1) is False
    assert fm._can_move_column(1) is False

    order_before = fm._settings.column_order
    fm._move_column(1)
    assert fm._settings.column_order == order_before


def test_move_column_left_right_chords_are_registered(sample_tree):
    """`fm:accel:column_move_left`/`_right` (#207) register the same way
    every other chord in `keymap.COMMANDS` does -- `__init__`'s own
    registration loop (`app.py`'s doc on why it's unconditional) already
    covers this; this just pins down that the two ids exist in the table
    at all, so a typo in either id can't silently drop the chord."""
    assert "fm:accel:column_move_left" in keymap.COMMAND_BY_ACCEL_ID
    assert "fm:accel:column_move_right" in keymap.COMMAND_BY_ACCEL_ID
