"""Right-click-a-row coverage: a real right-click selects the row and opens
its context menu anchored right at the pointer's own cell -- not the fixed
top-left corner `Menu`/Shift+F10's keyboard path still falls back to (no
pointer to anchor on there). A right-click on the grid's own empty space
gets the background menu instead -- New Folder/Paste/Sort By/View/Show
Hidden/Get Info for the folder being browsed, none of the single-row
actions (Open/Reveal/Rename/...) that make no sense with nothing selected.
Two quick right-clicks must resolve as two single right-clicks, never a
`RowDoubleClicked` that opens the file."""

import math

from conftest import pointer
from quadraui.testing import Harness

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event

NO_MODS = {"shift": False, "ctrl": False, "alt": False, "cmd": False}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _right_click_empty_grid_space(ui: Harness) -> None:
    """A real right-click below the details grid's last row -- deliberately
    off every row, same construction `tests/test_file_ops.py`'s own
    `_right_click_empty_grid_space` uses."""
    last_row = ui.find(role="tree_table_controller").rows[-1]
    x, y = ui.locate_all(last_row.cells[0].strip())[0]
    position = {"x": x, "y": y + 1.0}
    ui.dispatch({"MouseDown": {"position": position, "button": "Right", "modifiers": NO_MODS}})
    ui.dispatch({"MouseUp": {"position": position, "button": "Right"}})


def test_right_click_on_a_row_selects_it_and_anchors_the_menu_at_the_pointer(sample_tree, h):
    (sample_tree / "d.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    x, y = ui.locate_all("d.txt")[0]
    pointer(ui, "d.txt", button="Right")

    assert fm.selected_file is not None and fm.selected_file.name == "d.txt"
    lines = ui.screen().splitlines()
    # The box's own top-left border paints on the pointer's own row (quadraui
    # 0.27 anchors the menu at the pointer; 0.26 drew it one row higher) and
    # at the pointer's column -- not the keyboard path's fixed `(2, 2)` corner.
    assert lines[int(y)][math.floor(x)] == "┌"
    # "Open" (the menu's own first real item) paints on the next row, just
    # past the box's left border and its padding space.
    assert lines[int(y) + 1][math.floor(x) + 2 :].startswith("Open")


def test_right_click_below_last_row_opens_the_background_menu_with_no_rename(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    _right_click_empty_grid_space(ui)

    assert fm._menu_target is not None and fm._menu_target.name == fm.cursor.name
    screen = fm.app.screen()
    assert "New Folder" in screen
    assert "Rename" not in screen
    assert "Open" not in screen
    assert "Sort By" in screen
    assert "View" in screen
    assert "Show Hidden" in screen


def test_background_menu_sort_by_submenu_sorts_like_a_header_click(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    _right_click_empty_grid_space(ui)
    fm.step({"ContextMenuItemActivated": "sort_by:1"})  # "Size"

    assert fm.sort_col == 1
    assert fm.sort_user_set


def test_background_menu_view_submenu_switches_view_mode(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    _right_click_empty_grid_space(ui)
    fm.step({"ContextMenuItemActivated": "view_as:icons"})

    assert fm.view_mode == "icons"


def test_background_menu_show_hidden_toggles_the_model_flag(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    assert fm.show_hidden is False

    _right_click_empty_grid_space(ui)
    fm.step({"ContextMenuItemActivated": "show_hidden"})

    assert fm.show_hidden is True


def test_two_quick_right_clicks_select_the_row_without_opening_the_file(sample_tree, h):
    """The second press of a quick same-position pair resolves into a real
    `UiEvent::DoubleClick` carrying its own `button` -- the installed
    quadraui build resolves a fast double *right*-click into a `DoubleClick`
    event with `button: Right`, not a hardcoded `Left` that would misroute
    it into `RowDoubleClicked` and open the file. `conftest.double_click()`
    always sends `"Left"`; this builds the same bare event directly, with
    `"Right"` instead, the way the real double-click detector resolves two
    fast right presses at one spot -- not two separate `MouseDown`/
    `MouseUp` pairs through `conftest.pointer()`, which race the test's own
    synchronous render (the first click's menu already paints over the row
    before a second `pointer()` call could even find it to click again)."""
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    x, y = ui.locate_all("readme.txt")[0]
    fm.app.push_event({"DoubleClick": {"widget": None, "position": {"x": x, "y": y}, "button": "Right"}})
    fm.app.step()

    assert fm.actions.opened == []
    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"


def test_right_click_on_a_row_inside_an_expanded_folder_opens_its_file_menu(tmp_path):
    """A file nested under an expanded folder (list view) used to resolve to
    no row at all, so its right-click fell through to the empty-space menu
    (New Folder / Sort By, no Rename)."""
    from test_list_tree import _make_outline_tree

    from quadrafiles.app import DOWN_KEY, RIGHT_KEY

    _make_outline_tree(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30, settings_path=tmp_path / "settings.json")
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(RIGHT_KEY))  # expand alpha
    lines = fm.app.screen().splitlines()
    y = next(i for i, line in enumerate(lines) if "inside.txt" in line)
    position = {"x": float(lines[y].index("inside.txt")), "y": float(y)}

    fm.app.push_event({"MouseDown": {"position": position, "button": "Right", "modifiers": NO_MODS}})
    fm.app.step()
    fm.app.push_event({"MouseUp": {"position": position, "button": "Right"}})
    fm.app.step()

    screen = fm.app.screen()
    assert fm.selected_file is not None and fm.selected_file.name == "inside.txt"
    assert "Rename" in screen and "Open" in screen
    assert "Sort By" not in screen
