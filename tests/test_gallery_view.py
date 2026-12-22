"""#129 black-box coverage: the View menu's "as Gallery" layout -- a large
preview over a horizontal filmstrip, picked from the same mutually-
exclusive View-menu switcher "as List"/"as Columns" also live on (#50),
each with its own Cmd/Ctrl-1..4 chord. Selection/navigation reuse exactly
the model and commands list view already drives (`app.py`'s own
`_set_view_mode`/`_move_gallery_selection` doc), so this focuses on the
four acceptance lines the issue itself calls out rather than
re-proving Back/Forward/rename/trash, already covered elsewhere for every
view mode."""

import pytest
from conftest import click as _click
from conftest import find_row as _find_row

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


# --- #268: clicking a thumbnail, and the strip's own independent scroll ----


def test_click_on_a_thumbnail_selects_it_and_shows_large_preview(sample_tree):
    """A plain click anywhere on a tile -- its thumbnail/codicon or its own
    name -- selects that file, the same "click selects, never opens"
    contract every other view's own click already has (`_select_detail`,
    which `app.py`'s `_dispatch` now reuses for a gallery tile's own
    `MouseUp`). Clicks a file (`readme.txt`), not a folder, so the large
    preview's own header -- `"<name> — <size>"`, unlike the filmstrip
    tile's own name-only label -- is a distinct, asserted string on
    screen, not just the same text the tile already painted (now the
    inspector's "Kind - Size" line at this width)."""
    fm = FileManager(sample_tree, width=120, height=30)
    _select_row(fm, 0)  # alpha
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"

    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)

    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"
    assert fm.actions.opened == [], "a single click must never queue an OS open"
    # At width 120 the inspector is showing (`views.inspector`), which names the
    # selected file and replaces the one-line "<name> — <size>" header; the
    # header itself is covered at a narrow width in
    # `test_gallery_inspector.py::test_the_name_header_returns_when_the_inspector_is_too_narrow`.
    screen = fm.app.screen()
    assert "Information" in screen and "Plain Text" in screen, "the inspector must describe the newly-selected file"


def _find_thumb(fm: FileManager, text: str) -> tuple[float, float]:
    """(x, y) of `text`'s own filmstrip tile, searched bottom-up --
    `conftest.find_row`'s own top-down search would instead land on the
    large preview's own name header whenever the *selected* file's own
    tile is the one a test means to click (the header painted above the
    filmstrip always shows that same name first)."""
    lines = fm.app.screen().splitlines()
    for y in range(len(lines) - 1, -1, -1):
        x = lines[y].find(text)
        if x >= 0:
            return float(x + 1), float(y)
    raise AssertionError(f"{text!r} not on screen:\n{fm.app.screen()}")


def _double_click(fm: FileManager, x: float, y: float) -> None:
    """A real synthesized double-click, resolved by the engine's own real
    hit-testing against `(x, y)` -- same convention `conftest.double_click`
    already follows, just against `fm.app` directly rather than a
    `Harness` (this file's tests drive `fm.step` throughout, not `h`/
    `pointer`)."""
    fm.app.push_event({"DoubleClick": {"widget": None, "position": {"x": x, "y": y}, "button": "Left"}})
    fm.app.step()


def test_double_click_on_a_file_thumbnail_opens_it_with_the_os(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    _select_row(fm, 0)  # alpha
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    x, y = _find_row(fm, "readme.txt")
    _double_click(fm, x, y)

    assert fm.actions.opened == [str(sample_tree / "readme.txt")]


def test_double_click_on_a_folder_thumbnail_navigates_in(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    _select_row(fm, 0)  # alpha
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    x, y = _find_thumb(fm, "alpha")
    _double_click(fm, x, y)

    assert fm.cursor.name == "alpha"
    assert fm.view_mode == "gallery"
    assert "notes.txt" in fm.app.screen()  # alpha's own child, in the gallery filmstrip now


def test_a_manual_wheel_scroll_is_not_overwritten_by_an_unrelated_render(tmp_path):
    """#268: the strip used to pass a freshly-computed `offset` to `Scroll`
    on *every* render, pinning it there -- any wheel/scrollbar move the
    user made was overwritten the very next frame, by this same code
    rebuilding the exact same `offset` all over again. A wheel scroll
    (`"Scroll"`, resolved against `gallery.GALLERY_SCROLL_ID`) should
    stick across a later render the selection itself has no part in."""
    root = tmp_path / "root"
    root.mkdir()
    names = [f"file{i:02d}.txt" for i in range(30)]
    for name in names:
        (root / name).write_text(name)
    fm = FileManager(root, width=100, height=24)
    _select_row(fm, 0)
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    assert fm.selected_file is not None and fm.selected_file.name == names[0]
    assert names[0] in fm.app.screen()

    x, y = _find_thumb(fm, names[0])
    assert fm._gallery_scroll_offset == 0.0  # anchored on the first (selected) tile, nothing to scroll past yet

    # A real wheel sends a small notch count (`delta.x`/`.y`), not a pixel
    # offset -- the engine's own `ScrollView::handle_wheel` scales that
    # count by the backend's own step (`char_width` for a horizontal
    # axis), and this app must match it or a single notch over a thumbnail
    # barely moves the strip on a backend whose `char_width` is many
    # pixels wide (GTK native, #268 review). Three notches here must move
    # the offset by exactly `3 * char_width`, not by `3.0` raw pixels.
    fm.step({"Scroll": {"delta": {"x": 3.0, "y": 0.0}, "position": {"x": x, "y": y}}})
    assert fm._gallery_scroll_offset == pytest.approx(3.0 * fm._char_width)

    # Scroll the strip far enough right to reveal the last file -- the
    # selection (`names[0]`) never changes.
    fm.step({"Scroll": {"delta": {"x": 4000.0, "y": 0.0}, "position": {"x": x, "y": y}}})
    assert names[-1] in fm.app.screen(), f"wheel scroll had no effect:\n{fm.app.screen()}"

    # A render with no selection change at all (an idle mouse move, say)
    # must not snap the strip back to the still-unchanged selection.
    fm.step({"MouseMoved": {"position": {"x": 0.0, "y": 0.0}, "buttons": {}}})

    assert names[-1] in fm.app.screen(), f"an unrelated render reset the user's own scroll:\n{fm.app.screen()}"


# --- Finder-parity: scroll unit, auto-selection ----------------------------------


def _thirty_files(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    names = [f"file_{i:02d}.txt" for i in range(30)]
    for name in names:
        (root / name).write_text(name)
    return root, names


def _strip_text(fm: FileManager) -> str:
    """The filmstrip's label rows (the bottom of the screen above the
    scrollbar/status line), joined."""
    return "\n".join(fm.app.screen().splitlines()[-6:])


def test_entering_gallery_with_a_far_selection_scrolls_it_into_view(tmp_path):
    """The strip used to be handed a scroll offset in *pixels* where the
    TUI's scroll unit is a cell -- eight times too far -- so it painted
    scrolled to the very end and the selected tile was off screen. The
    selection set *before* switching to Gallery must be revealed, whole
    and unclipped."""
    root, names = _thirty_files(tmp_path)
    fm = FileManager(root, width=100, height=30)
    _select_row(fm, 25)

    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    assert names[25] in _strip_text(fm), f"the selected tile must be on screen:\n{fm.app.screen()}"
    content_cells = (30 * (16 + 1) - 1)  # 30 tiles of 16 cells + a gap each
    assert 0 < fm._gallery_scroll_offset <= content_cells, "the offset is in cells on the TUI, never pixels"


def test_stepping_right_keeps_the_new_selection_on_screen(tmp_path):
    root, names = _thirty_files(tmp_path)
    fm = FileManager(root, width=100, height=30)
    _select_row(fm, 25)
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    fm.step(_key_event(RIGHT_KEY))

    assert fm.selected_file.name == names[26]
    assert names[26] in _strip_text(fm)


def test_stepping_left_does_not_jump_the_strip_while_the_tile_is_visible(tmp_path):
    """Only a selection that leaves the viewport scrolls it: moving back one
    tile that is already fully on screen leaves the offset exactly where it
    was (the old snap pinned the selected tile to the right edge every time)."""
    root, names = _thirty_files(tmp_path)
    fm = FileManager(root, width=100, height=30)
    _select_row(fm, 25)
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    before = fm._gallery_scroll_offset

    fm.step(_key_event({"Named": "Left"}))

    assert fm.selected_file.name == names[24]
    assert fm._gallery_scroll_offset == before


def test_a_wheel_over_a_thumbnail_moves_the_strip_by_cells_not_eighths_of_one(tmp_path):
    root, names = _thirty_files(tmp_path)
    fm = FileManager(root, width=100, height=30)
    _select_row(fm, 0)
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    x, y = _find_thumb(fm, names[1])
    label_x_before = x

    fm.step({"Scroll": {"delta": {"x": 4.0, "y": 0.0}, "position": {"x": x, "y": y}}})

    assert fm._gallery_scroll_offset == pytest.approx(4.0 * fm._char_width)
    label_x_after = _find_thumb(fm, names[1])[0]
    assert label_x_before - label_x_after == pytest.approx(4.0), "four notches = four cells on the TUI"


def test_entering_gallery_with_nothing_selected_selects_the_first_item(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    assert fm.selected_file is None

    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    assert fm.selected_file is not None and fm.selected_file.name == "alpha", "directories sort first"
    assert "No file selected" not in fm.app.screen()
    assert fm.model.selected_files == [fm.selected_file]


def test_entering_a_folder_in_gallery_selects_its_first_item(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    _select_row(fm, 0)  # alpha
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    fm.step(_key_event({"Named": "Enter"}))

    assert fm.cursor.name == "alpha"
    assert fm.selected_file is not None and fm.selected_file.name == "notes.txt"


def test_gallery_does_not_invent_a_selection_in_an_empty_folder(tmp_path):
    fm = FileManager(tmp_path, width=120, height=30)

    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    assert fm.selected_file is None
    assert "(empty folder)" in fm.app.screen()


def test_a_session_restored_into_gallery_starts_with_a_selection(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    fm._mark_settings_dirty()
    fm._flush_settings()

    again = FileManager(sample_tree, width=120, height=30, settings_path=fm._settings_path)

    assert again.view_mode == "gallery", "the folder's view mode is restored from settings"
    assert again.selected_file is not None and again.selected_file.name == "alpha"
    assert "No file selected" not in again.app.screen()
