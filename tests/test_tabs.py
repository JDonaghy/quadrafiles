"""Black-box coverage for tab handling: Open in New Tab from a folder
row's context menu, real keyboard tab switching (Ctrl-PageDown/PageUp,
Alt-1..9), and per-tab column widths -- a divider drag in one tab's
details table leaves every other tab's own widths alone."""

from conftest import pointer
from quadraui.testing import Harness

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event

_NO_MODS = {"shift": False, "ctrl": False, "alt": False, "cmd": False}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _header_row(ui: Harness) -> int:
    lines = ui.screen_lines()
    return next(i for i, line in enumerate(lines) if "Name" in line and "Kind" in line)


def _divider_x(ui: Harness, col: int) -> float:
    """The painted x of the divider right of column `col`, counted from the
    "Name" header label so the sidebar's and grid's own borders never count."""
    line = ui.screen_lines()[_header_row(ui)]
    x = line.index("Name")
    for _ in range(col + 1):
        x = line.index("│", x + 1)
    return float(x)


def _drag_divider(ui: Harness, col: int, dx: float) -> None:
    y = float(_header_row(ui))
    x0 = _divider_x(ui, col)
    ui.dispatch({"MouseDown": {"position": {"x": x0, "y": y}, "button": "Left", "modifiers": _NO_MODS}})
    ui.dispatch({"MouseMoved": {"position": {"x": x0 + dx, "y": y}, "buttons": {"left": True}}})
    ui.dispatch({"MouseUp": {"position": {"x": x0 + dx, "y": y}, "button": "Left"}})


def test_context_menu_open_in_new_tab_opens_the_folder_in_a_second_active_tab(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    assert len(fm.open) == 1

    pointer(ui, "alpha", button="Right")
    assert ui.contains("Open in New Tab")
    ui.click_text("Open in New Tab")

    assert len(fm.open) == 2
    assert fm.active_tab == 1
    assert fm.cursor.name == "alpha"
    # The tab strip appears with both tabs, and the active tab's listing
    # is alpha's own contents, not the root's.
    assert len(ui.find_all(role="tab_bar")) == 1
    assert not ui.contains("readme.txt")


def test_open_in_new_tab_is_offered_only_for_folders(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")
    assert ui.contains("Reveal")
    assert not ui.contains("Open in New Tab")


def _two_tabs(sample_tree, h) -> tuple[FileManager, Harness]:
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    pointer(ui, "alpha", button="Right")
    ui.click_text("Open in New Tab")
    assert fm.active_tab == 1
    return fm, ui


def test_ctrl_pagedown_and_pageup_cycle_tabs(sample_tree, h):
    fm, ui = _two_tabs(sample_tree, h)

    ui.press("PageDown", ctrl=True)
    assert fm.active_tab == 0, "Ctrl-PageDown wraps past the last tab"
    assert ui.contains("readme.txt")

    ui.press("PageDown", ctrl=True)
    assert fm.active_tab == 1
    assert not ui.contains("readme.txt")

    ui.press("PageUp", ctrl=True)
    assert fm.active_tab == 0
    assert ui.contains("readme.txt")


def test_alt_digit_selects_a_tab_by_number(sample_tree, h):
    fm, ui = _two_tabs(sample_tree, h)

    ui.press("1", alt=True)
    assert fm.active_tab == 0
    assert ui.contains("readme.txt")

    ui.press("2", alt=True)
    assert fm.active_tab == 1
    assert not ui.contains("readme.txt")

    ui.press("9", alt=True)  # only two tabs open -- no-op
    assert fm.active_tab == 1


def test_resizing_a_column_in_one_tab_leaves_the_other_tabs_width_alone(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    fm._open()  # a second tab on the same folder; it becomes active
    assert fm.active_tab == 1

    untouched = _divider_x(ui, 0)
    _drag_divider(ui, 0, 10.0)
    resized = _divider_x(ui, 0)
    assert resized != untouched, "the drag must actually move tab 1's divider"

    ui.press("1", alt=True)
    assert fm.active_tab == 0
    assert _divider_x(ui, 0) == untouched

    ui.press("2", alt=True)
    assert _divider_x(ui, 0) == resized, "tab 1 keeps its own pinned width"


def test_closing_a_tab_keeps_the_remaining_tabs_own_widths(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    fm._open()
    _drag_divider(ui, 0, 10.0)
    resized = _divider_x(ui, 0)

    fm._close_tab(0)
    ui.refresh()
    assert len(fm.open) == 1
    assert _divider_x(ui, 0) == resized
