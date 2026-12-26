"""F6d black-box tests: the context menu's newer items -- New Folder,
Duplicate, Copy/Paste, and Get Info -- driven headlessly through
`FileManager.step` (deferred-action drain included, see `app.py`'s module
doc). `test_actions.py` keeps the original Open/Reveal/Move to Trash
coverage; this file is the "fuller context menu" VISION.md backlog item."""

from conftest import pointer as _pointer
from conftest import settle_tasks
from quadraui.testing import Harness

from quadrafiles import FileManager, ops
from quadrafiles.fmt import human_kind
from quadrafiles.app import ENTER_KEY, MENU_KEY, _key_event

ESCAPE_KEY = {"Named": "Escape"}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _select(ui: Harness, name: str) -> None:
    """A single click on `name`'s row -- selects it via the scoped
    `RowSelected` the harness's `Row.click()` dispatches. Unlike a real
    `MouseDown`/`MouseUp` pair (`test_detail_click.py`'s own clicks, or
    `conftest.pointer()`), this does not move the engine's live focused id
    to the table -- the tests in this file don't depend on that focus."""
    ui.find(role="tree_table_controller").row(name).click()


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `ACCELERATORS` registers, distinct from the plain `KeyPressed` path
    `_on_key` handles (see `_on_accelerator`'s own doc)."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _right_click(ui: Harness, text: str) -> None:
    """A real synthesized right-button `MouseDown`/`MouseUp` pair on
    wherever `text` painted -- unlike `conftest.click`, which always sends
    `"Left"`. On a row, this resolves into the engine's own `DataTable/
    ContextMenuRequested` (`_on_row_context_menu_requested`'s own doc);
    `_right_click_empty_grid_space` is the off-row case, a bare `MouseUp`
    `_dispatch`'s own `"MouseUp"` branch handles directly."""
    _pointer(ui, text, button="Right")


def _right_click_empty_grid_space(ui: Harness) -> None:
    """A real right-click below the details grid's last row -- deliberately
    off every row, with no text of its own for `pointer()` to anchor on, so
    the position is derived from the last row's own painted text instead of
    a literal coordinate."""
    last_row = ui.find(role="tree_table_controller").rows[-1]
    x, y = ui.locate_all(last_row.cells[0].strip())[0]
    position = {"x": x, "y": y + 1.0}
    modifiers = {"shift": False, "ctrl": False, "alt": False, "cmd": False}
    ui.dispatch({"MouseDown": {"position": position, "button": "Right", "modifiers": modifiers}})
    ui.dispatch({"MouseUp": {"position": position, "button": "Right"}})


def _names(fm: FileManager) -> list[str]:
    return sorted(c.name for c in (fm.open[fm.active_tab].children or []))


# --- New Folder ---------------------------------------------------------


def test_new_folder_creates_an_editable_untitled_folder(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:new_folder_cmd"))

    assert "untitled folder" in _names(fm)
    assert (sample_tree / "untitled folder").is_dir()
    assert fm.edit_mode == "rename", "should drop straight into an editable name, like Finder"
    assert fm.rename_target is not None and fm.rename_target.name == "untitled folder"
    assert "untitled folder" in fm.app.screen()


def test_new_folder_numbers_on_a_name_collision(sample_tree):
    (sample_tree / "untitled folder").mkdir()
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:new_folder_cmd"))

    assert "untitled folder 2" in _names(fm)
    assert (sample_tree / "untitled folder 2").is_dir()


def test_new_folder_acts_on_the_browsed_folder_not_the_selection(sample_tree, h):
    """Selecting "alpha" and choosing New Folder from its context menu must
    still create inside the root being browsed, not inside alpha -- the one
    exception `_request_context_menu`'s own doc calls out."""
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "alpha")

    fm.step(_key_event(MENU_KEY))
    fm.step({"ContextMenuItemActivated": "new_folder"})

    assert "untitled folder" in _names(fm)
    assert not (sample_tree / "alpha" / "untitled folder").exists()


# --- Duplicate -----------------------------------------------------------


def test_duplicate_a_file_makes_a_named_copy_and_selects_it(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:duplicate"))

    assert "readme copy.txt" in _names(fm)
    assert (sample_tree / "readme copy.txt").read_text() == "hello"
    assert fm.selected_file is not None and fm.selected_file.name == "readme copy.txt"


def test_duplicate_twice_numbers_the_second_copy(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:duplicate"))
    _select(ui, "readme.txt")  # back onto the original, not the copy just made
    fm.step(_accel("fm:accel:duplicate"))

    assert "readme copy 2.txt" in _names(fm)


def test_duplicate_a_folder_copies_its_whole_contents(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "alpha")

    fm.step(_accel("fm:accel:duplicate"))

    assert "alpha copy" in _names(fm)
    assert (sample_tree / "alpha copy" / "notes.txt").read_text() == "notes"


def test_duplicate_with_nothing_selected_reports_a_message_and_does_not_raise(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:duplicate"))

    assert "select something" in fm.message


# --- Copy / Paste ----------------------------------------------------------


def test_copy_then_paste_into_a_different_folder_keeps_the_name(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")
    fm.step(_accel("fm:accel:copy_cmd"))

    fm._navigate(fm._node_for(sample_tree / "alpha"))
    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)

    assert "readme.txt" in _names(fm)
    assert (sample_tree / "alpha" / "readme.txt").read_text() == "hello"
    assert (sample_tree / "readme.txt").exists(), "Copy must not remove the original"


def test_paste_into_the_same_folder_numbers_like_duplicate(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:copy_cmd"))
    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)

    assert "readme copy.txt" in _names(fm)


def test_paste_with_an_empty_clipboard_reports_a_message_and_does_not_raise(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:paste_cmd"))

    assert "nothing to paste" in fm.message


def test_context_menu_paste_item_only_appears_after_a_copy(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_key_event(MENU_KEY))
    assert "Paste" not in fm.app.screen()
    fm.step(_key_event(ESCAPE_KEY))

    fm.step(_accel("fm:accel:copy_cmd"))
    fm.step(_key_event(MENU_KEY))
    assert "Paste" in fm.app.screen()


# --- Get Info --------------------------------------------------------------


def test_get_info_shows_kind_size_dates_and_permissions(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello world")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:get_info_cmd"))

    screen = fm.app.screen()
    assert "readme.txt" in screen
    assert "Kind: Plain Text" in screen
    assert "Size: 11 B" in screen
    assert "Modified:" in screen
    assert "Created:" in screen
    assert "Permissions:" in screen


def test_get_info_on_a_folder_shows_a_recursive_size(sample_tree, h):
    """A folder's Get Info Size is a recursive byte total (#210), not an
    item count -- `alpha` holds one 5-byte file (`notes.txt`)."""
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "alpha")

    fm.step(_accel("fm:accel:get_info_cmd"))
    settle_tasks(fm)

    screen = fm.app.screen()
    assert f"Kind: {human_kind('alpha', True)}" in screen
    assert "Size: 5 B" in screen


def test_get_info_with_nothing_selected_reports_a_message_and_does_not_raise(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:get_info_cmd"))

    assert "select something" in fm.message


def test_get_info_from_the_background_context_menu_shows_the_browsed_folder(sample_tree, h):
    """Get Info from a right-click on the grid's own empty space -- with
    nothing selected, so `overlays.background_context_menu_items`'s own
    "Get Info" item fires -- must still show the folder it targets
    (that item's own doc), not an empty "nothing selected" panel: the
    panel reads the live selection, which is empty on exactly this path,
    so `info_pane` falls back to the folder being browsed whenever
    there's nothing selected."""
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    assert fm.selected_file is None

    _right_click_empty_grid_space(ui)
    fm.step({"ContextMenuItemActivated": "get_info"})

    assert fm.info_panel_open
    settle_tasks(fm)
    screen = fm.app.screen()
    # The root's recursive total (#210): `alpha/notes.txt` (5 bytes) plus
    # `readme.txt` (5 bytes) -- `beta` contributes nothing, it's empty.
    assert "Size: 10 B" in screen
    assert "Where:" in screen


# --- context menu contents --------------------------------------------------


def test_context_menu_lists_the_newer_items_too(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_key_event(MENU_KEY))
    screen = fm.app.screen()
    for label in ("Open", "Reveal", "Get Info", "Rename", "Duplicate", "Copy", "New Folder", ops.DELETE_VERB):
        assert label in screen, f"{label!r} missing from the context menu:\n{screen}"


def test_context_menu_rename_item_opens_the_rename_box(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_key_event(MENU_KEY))
    fm.step({"ContextMenuItemActivated": "rename"})

    assert fm.edit_mode == "rename"
    assert fm.rename_target is not None and fm.rename_target.name == "readme.txt"


# --- a real right-click ------------------------------------------------


def test_right_click_on_empty_grid_space_opens_the_context_menu(sample_tree, h):
    """A right-click that lands on the grid's own empty space (below/
    between rows) carries its real `button` all the way through as a bare
    `MouseUp` (hit kind `widget_body` on the grid's own widget id --
    `_dispatch`'s own `"MouseUp"` branch doc). Acts like nothing's selected
    (`_request_context_menu(None)`), the same menu Menu/Shift+F10 show
    with nothing selected -- not whatever row happens to be selected
    elsewhere in the tab."""
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")  # something *is* selected elsewhere

    _right_click_empty_grid_space(ui)  # empty space below the listed rows

    assert fm._menu_target is not None and fm._menu_target.name == fm.cursor.name
    assert "New Folder" in fm.app.screen()


def test_right_click_on_a_row_selects_it_and_opens_its_context_menu(sample_tree, h):
    """A right-click directly on a row resolves into the installed
    quadraui build's own `DataTable/ContextMenuRequested`
    (`_on_row_context_menu_requested`'s own doc), Finder-parity for a
    right-click that lands on an item rather than empty space: it selects
    that row and opens its own context menu, not the "nothing selected"
    one `_right_click_empty_grid_space` exercises."""
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    _right_click(ui, "readme.txt")

    assert fm._menu_target is not None and fm._menu_target.name == "readme.txt"
    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"
    assert ops.DELETE_VERB in fm.app.screen()


def test_right_click_on_empty_grid_space_is_suppressed_while_editing(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    fm._start_filter()

    _right_click_empty_grid_space(ui)

    assert fm._menu_target is None
    assert fm.edit_mode == "filter"
