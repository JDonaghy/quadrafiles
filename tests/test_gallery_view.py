"""#129 black-box coverage: the View menu's "as Gallery" layout -- a large
preview over a horizontal filmstrip, picked from the same mutually-
exclusive View-menu switcher "as List"/"as Columns" also live on (#50),
each with its own Cmd/Ctrl-1..4 chord. Selection/navigation reuse exactly
the model and commands list view already drives (`app.py`'s own
`_set_view_mode`/`_move_gallery_selection` doc), so this focuses on the
four acceptance lines the issue itself calls out rather than
re-proving Back/Forward/rename/trash, already covered elsewhere for every
view mode."""

from quadrafiles import FileManager
from quadrafiles.app import RIGHT_KEY, _key_event
from quadrafiles.views.chrome import MENU_VIEW_COLUMNS_ID, MENU_VIEW_GALLERY_ID, MENU_VIEW_LIST_ID


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers, same shape `test_navigation.py`'s own
    `_accel` helper builds."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _select_row(fm: FileManager, idx: int) -> None:
    node = fm._visible_children(fm.open[0])[idx]
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": fm._row_id(node)}}]})


def test_view_as_gallery_switches_the_active_tab_other_tabs_keep_their_mode(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_accel("fm:accel:new_tab"))  # nothing selected: new tab opens the same (root) folder
    assert fm.active_tab == 1 and fm.view_mode == "list"

    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    assert fm.view_mode == "gallery"
    assert "alpha" in fm.app.screen() and "beta" in fm.app.screen()

    fm.step({"TabBar": ["fm:tabs", {"TabActivated": {"index": 0}}]})
    assert fm.view_mode == "list", "switching tab 1 into gallery must not touch tab 0's own mode"

    fm.step({"TabBar": ["fm:tabs", {"TabActivated": {"index": 1}}]})
    assert fm.view_mode == "gallery", "tab 1 must still remember gallery after switching away and back"


def test_cmd_4_also_switches_into_gallery(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    assert fm.view_mode == "list"

    fm.step(_accel("fm:accel:view_as_gallery_mac"))

    assert fm.view_mode == "gallery"


def test_right_moves_the_selection_and_the_large_preview_shows_its_name(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    _select_row(fm, 0)  # alpha, the first row (directories sort first)
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"

    fm.step(_key_event(RIGHT_KEY))

    assert fm.selected_file is not None and fm.selected_file.name == "beta"
    assert "beta" in fm.app.screen()


def test_enter_on_a_folder_navigates_in_and_the_gallery_shows_its_items(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    _select_row(fm, 0)  # alpha
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    fm.step(_key_event({"Named": "Enter"}))

    assert fm.cursor.name == "alpha"
    assert fm.view_mode == "gallery"
    assert "notes.txt" in fm.app.screen()  # alpha's own child, in the gallery filmstrip now


def test_cmd_2_returns_to_list_with_the_same_selection(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    _select_row(fm, 0)  # alpha
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    fm.step(_key_event(RIGHT_KEY))  # selection -> beta
    assert fm.selected_file is not None and fm.selected_file.name == "beta"

    fm.step(_accel("fm:accel:view_as_list_mac"))

    assert fm.view_mode == "list"
    assert fm.selected_file is not None and fm.selected_file.name == "beta"


def test_view_menu_items_are_mutually_exclusive(sample_tree):
    from quadrafiles.app import _menu_bar

    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    node = _menu_bar(sidebar_visible=True, preview_visible=False, has_clipboard=False, view_mode=fm.view_mode)
    label = node.build(node.id, {})  # typed `MenuBar` node now; this is its own wire dict
    items = [i for menu in label["menu_bar"]["items"] for i in menu["submenu"] if i.get("id")]
    checked = {i["id"]: i.get("checked", False) for i in items if i["id"] in (MENU_VIEW_LIST_ID, MENU_VIEW_COLUMNS_ID, MENU_VIEW_GALLERY_ID)}
    assert checked == {MENU_VIEW_LIST_ID: False, MENU_VIEW_COLUMNS_ID: False, MENU_VIEW_GALLERY_ID: True}


def test_as_icons_has_its_own_menu_item(sample_tree):
    """#49 ships the icon grid's own module, so the switcher's radio group
    now has all four of Finder's own modes -- see `tests/test_icon_grid.py`
    for the icon grid's own full black-box coverage; this file only needs
    to know the item exists once more, not re-prove every interaction
    behind it."""
    from quadrafiles.app import _menu_bar
    from quadrafiles.views.chrome import MENU_VIEW_ICONS_ID

    fm = FileManager(sample_tree, width=120, height=30)
    node = _menu_bar(sidebar_visible=True, preview_visible=False, has_clipboard=False, view_mode=fm.view_mode)
    label = node.build(node.id, {})  # typed `MenuBar` node now; this is its own wire dict
    items = [i for menu in label["menu_bar"]["items"] for i in menu["submenu"] if i.get("id")]
    ids = {i["id"] for i in items}
    assert MENU_VIEW_ICONS_ID in ids
