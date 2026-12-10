"""Black-box coverage for the icon grid view (#49, Finder's "as Icons"):
the View menu toggle, and that selection/open/context-menu/keyboard-nav
all go through the exact same handlers the list view's own `"DataTable"`
events already use (`App._dispatch`'s `"IconGrid"` branch calls
`_select_detail`/`_activate_detail`/`_on_row_context_menu_requested`/
`_on_selection_set` unchanged -- see that branch's own doc). Picked from
the same mutually-exclusive View-menu switcher "as List"/"as Columns"/"as
Gallery" are on (#50, #129), each with its own Cmd/Ctrl-1..4 chord.

Every interaction here goes through the `h`/`Harness` fixture so each one
reads the frame the app actually just painted, same as every other test
built on it. Worth calling out for this file specifically: switching a
tab's own view mode moves real engine focus onto a *different* widget id
(`App._grid_widget_id`'s own doc on why "icons"/"list" are two ids, not
one widget whose kind just changes) -- `FileManager.step()` alone renders
the *next* frame only after processing whatever event it was just given
against the last one, so a mode switch immediately followed by a bare
`fm.step(key)` with no render in between would still process that one key
against the pre-switch frame. Never a real concern in an actual session
(every frame repaints before the next keystroke can physically arrive);
`h`'s own forced render just keeps a test from replicating that gap."""

from quadrafiles import FileManager
from quadrafiles.app import DELETE_KEY, RIGHT_KEY, _key_event
from quadrafiles.views.chrome import MENU_VIEW_ICONS_ID, MENU_VIEW_LIST_ID, _menu_bar


def test_view_menu_switches_to_icons_and_back(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    assert fm.view_mode == "list"

    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    assert fm.view_mode == "icons"

    fm.step({"MenuActivated": MENU_VIEW_LIST_ID})
    assert fm.view_mode == "list"


def test_view_menu_items_paint_as_a_checked_radio_pair(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})

    node = _menu_bar(sidebar_visible=True, preview_visible=False, has_clipboard=False, view_mode=fm.view_mode)
    menu = node.build(node.id, {})  # typed `MenuBar` node now; this is its own wire dict
    # `i.get("id")`: the View submenu has `MenuSeparator()` entries mixed
    # in now (#85), and a separator's own built dict carries no `"id"` key
    # at all.
    items = [i for i in next(m for m in menu["menu_bar"]["items"] if m["id"] == "menu:view")["submenu"] if i.get("id")]
    as_icons = next(i for i in items if i["id"] == MENU_VIEW_ICONS_ID)
    as_list = next(i for i in items if i["id"] == MENU_VIEW_LIST_ID)
    assert as_icons["checked"] is True
    assert as_list["checked"] is False


def test_view_mode_is_remembered_per_tab(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    assert fm.view_mode == "icons"

    fm._new_tab(fm._node_for(sample_tree / "alpha"))

    assert fm.view_mode == "list", "a freshly opened tab starts in the default view"

    fm.step({"TabBar": ["fm:tabs", {"TabActivated": {"index": 0}}]})
    assert fm.view_mode == "icons", "back on the first tab, its own choice is still there"


def test_icon_grid_paints_every_childs_name(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)

    screen = ui.screen()
    assert "alpha" in screen
    assert "beta" in screen
    assert "readme.txt" in screen


def test_click_on_a_tile_selects_it_without_opening(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)

    ui.click_text("readme.txt")

    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"
    assert fm.actions.opened == [], "a single click on a tile must never queue an OS open"


def test_double_click_on_a_folder_tile_navigates_into_it(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)

    found = ui.locate_all("alpha")
    position = {"x": found[0][0], "y": found[0][1]}
    ui.dispatch({"DoubleClick": {"widget": None, "position": position, "button": "Left"}})

    assert fm.cursor.name == "alpha"


def test_double_click_on_a_file_tile_opens_it_with_the_os(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)

    found = ui.locate_all("readme.txt")
    position = {"x": found[0][0], "y": found[0][1]}
    ui.dispatch({"DoubleClick": {"widget": None, "position": position, "button": "Left"}})

    assert fm.actions.opened == [str(sample_tree / "readme.txt")]


def test_right_click_on_a_tile_requests_its_context_menu(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)

    found = ui.locate_all("readme.txt")
    position = {"x": found[0][0], "y": found[0][1]}
    ui.dispatch({"MouseDown": {"position": position, "button": "Right", "modifiers": {}}})
    ui.dispatch({"MouseUp": {"position": position, "button": "Right"}})

    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"
    assert fm._menu_target is not None


def test_arrow_keys_move_the_tile_selection(sample_tree, h):
    # `sample_tree` paints one row of three tiles (alpha, beta, readme.txt
    # -- `_sort_key`'s "directories first, then a natural name sort") at
    # this width, so `Right` (move within the row) is what exercises real
    # movement here; `test_arrow_keys_move_between_rows_too` below covers
    # Down/Up against a narrower width that actually wraps.
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)  # forces the render that hands the icon grid real engine focus

    ui.dispatch(_key_event(RIGHT_KEY))
    assert fm.selected_file is not None and fm.selected_file.name == "beta"

    ui.dispatch(_key_event(RIGHT_KEY))
    assert fm.selected_file.name == "readme.txt"


def test_arrow_keys_move_between_rows_too(tmp_path, h):
    # A narrow width (each tile reserves a fixed cell width, so a width
    # this tight wraps after the first couple of tiles) over six same-
    # kind children -- unlike `sample_tree`'s mixed two-folders-plus-a-
    # file three-tile row, this guarantees at least one real second row
    # to move Down into and back Up from.
    root = tmp_path / "grid"
    root.mkdir()
    names = [f"item-{i}.txt" for i in range(6)]
    for name in names:
        (root / name).write_text("x")
    fm = FileManager(root, width=30, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)

    first_row_name = fm.selected_file.name if fm.selected_file is not None else None
    ui.dispatch(_key_event({"Named": "Down"}))
    moved_down = fm.selected_file.name if fm.selected_file is not None else None
    assert moved_down is not None and moved_down != first_row_name, "Down never moved onto a second row"

    ui.dispatch(_key_event({"Named": "Up"}))
    assert fm.selected_file is not None and fm.selected_file.name == names[0]


def test_enter_with_nothing_selected_opens_the_first_tile_anyway(sample_tree, h):
    """Documents a real gap, not the desired behavior: the installed
    quadraui build's own `IconGrid` wire shape has no `None`/"nothing
    selected" for `selected_idx` (`icon_grid_table`'s own doc) -- `0` is
    what an unselected grid paints instead, and the engine's internal
    cursor treats that the same as a real selection on tile 0, so Enter
    right after switching to icons with nothing selected opens the first
    tile anyway. There is no app-side fix available (`selected_idx` is a
    required field on the wire, not an app choice) -- tracked as an
    upstream gap for an optional `selected_idx` on `IconGrid`; this test
    exists so a quadraui bump that does add one turns this red, flagging
    that the workaround this test documents is gone."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)
    assert fm.selected_file is None

    ui.dispatch(_key_event({"Named": "Enter"}))

    assert fm.cursor.name == "alpha", "Enter resolved onto tile 0 despite no real selection"


def test_trash_acts_on_the_tile_selection_same_as_the_list_view(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)

    ui.click_text("readme.txt")
    ui.dispatch(_key_event(DELETE_KEY))
    fm.step({"MessageDialogResolved": "delete"})

    assert not (sample_tree / "readme.txt").exists()


def test_context_menu_rename_from_a_tile_works_the_same_as_the_list_view(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    ui = h(fm)

    found = ui.locate_all("readme.txt")
    position = {"x": found[0][0], "y": found[0][1]}
    ui.dispatch({"MouseDown": {"position": position, "button": "Right", "modifiers": {}}})
    ui.dispatch({"MouseUp": {"position": position, "button": "Right"}})
    fm.step({"ContextMenuItemActivated": "rename"})

    assert fm.edit_mode == "rename"
    assert fm.rename_target is not None and fm.rename_target.name == "readme.txt"
