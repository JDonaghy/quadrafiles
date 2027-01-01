"""Finder-style toolbar (`chrome.toolbar_bar`), the default address row: a
Back/Forward pair, the folder's *name* as a title (no ancestor crumbs -- the
path is the opt-in Path Bar's job), View/Sort/Tag/Share/"..." dropdowns and
the search field. Black-box: the painted row, real clicks, the menus they
open and what picking an item does."""

from pathlib import Path

import pytest
from conftest import activate_child, click, find_row

from quadrafiles import FileManager
from quadrafiles.app import STARTUP_FOCUS_WAKE, _key_event, _NullTagReader
from quadrafiles.views import chrome, overlays
from quadrafiles.views.chrome import MENU_VIEW_GALLERY_ID


def _toolbar_line(fm: FileManager) -> str:
    return fm.app.screen().splitlines()[1]


def _hover(fm: FileManager, x: float, y: float) -> None:
    fm.step({"MouseMoved": {"position": {"x": x, "y": y}, "buttons": {}}})


def _press_toolbar_button(fm: FileManager, label: str) -> None:
    """A real mouse click on the toolbar button painted with `label`, with
    the pointer moved over it first like a real mouse does (the dropdown's
    anchor follows the last pointer position)."""
    x, y = find_row(fm, label)
    _hover(fm, x, y)
    click(fm, x, y)


@pytest.fixture
def fm(sample_tree: Path) -> FileManager:
    return FileManager(sample_tree, width=140, height=30, tag_reader=_NullTagReader())


def test_the_default_toolbar_shows_the_folder_name_and_no_ancestor_crumbs(sample_tree):
    deep = sample_tree / "alpha"
    fm = FileManager(deep, width=140, height=30, tag_reader=_NullTagReader())

    line = _toolbar_line(fm)
    assert "alpha" in line
    after_nav = line.split("]", 1)[1]  # past the Back/Forward pill, whose own "\u203a" is the Forward arrow
    assert "\u203a" not in after_nav, f"no breadcrumb separators in the title:\n{line}"
    assert sample_tree.name not in line, "the parent folder's crumb must not be in the toolbar"
    assert fm.address_style == "finder"
    for button in ("Sort", "[ S ]", "[ L ]", "\u2026", "Search"):
        assert button in line, f"{button!r} missing from the toolbar:\n{line}"


def test_back_and_forward_buttons_navigate(fm):
    activate_child(fm, "alpha")
    assert fm.cursor.name == "alpha"

    x, y = find_row(fm, "\u2039")
    click(fm, x, y)
    assert fm.cursor.name != "alpha", "Back must return to the previous folder"

    x, y = find_row(fm, "\u203a")
    click(fm, x, y)
    assert fm.cursor.name == "alpha", "Forward must redo it"


def test_the_view_switcher_is_four_icon_buttons_and_picking_one_switches(fm):
    """Finder's icon toolbar: one button per view mode (a letter in a terminal
    without Nerd Fonts, the codicon glyph otherwise), the current one lit,
    each switching the view directly -- no dropdown."""
    assert fm.view_mode == "list"
    line = _toolbar_line(fm)
    for letter in "ILCG":
        assert f"[ {letter} ]" in line, f"view button {letter!r} missing:\n{line}"

    x, y = find_row(fm, "[ G ]")
    click(fm, x, y)
    assert fm.view_mode == "gallery"

    x, y = find_row(fm, "[ C ]")
    click(fm, x, y)
    assert fm.view_mode == "columns"


def test_the_view_buttons_light_the_current_mode_and_carry_tooltips(fm):
    def wire():
        node = chrome.toolbar_bar(fm, 0, fm.cursor, title_bar=True)
        return node.build("x", {})["toolbar"]["buttons"]

    for mode in ("icons", "list", "columns", "gallery"):
        fm._set_view_mode(mode)
        actions = {
            b["Action"]["id"]: b["Action"] for b in wire() if isinstance(b, dict) and "Action" in b
        }
        for m in ("icons", "list", "columns", "gallery"):
            button = actions[f"fm:tb:view:{m}"]
            assert button["is_active"] is (m == mode)
            assert button["tooltip"].startswith("as ")


def test_with_nerd_fonts_the_toolbar_paints_codicon_glyphs_not_letters(fm):
    assert chrome.toolbar_icon(fm, "list") == "L"
    fm._nerd_fonts_enabled = True
    assert chrome.toolbar_icon(fm, "list") == "\ueb17"
    fm._nerd_fonts_enabled = False
    fm.pixel_badges = True  # a native window bundles the codicon font
    assert chrome.toolbar_icon(fm, "share") == "\ueb14"


def test_the_toolbar_renders_in_list_columns_and_gallery(fm):
    for mode in ("columns", "gallery", "icons", "list"):
        fm._set_view_mode(mode)
        fm.step({"MouseMoved": {"position": {"x": 1.0, "y": 1.0}, "buttons": {}}})
        assert "Sort" in _toolbar_line(fm), f"toolbar missing in {mode} view"


def test_the_sort_dropdown_checks_the_active_sort_and_picking_size_resorts(fm, sample_tree):
    (sample_tree / "big.txt").write_text("x" * 500)
    fm._refresh()
    fm.step({"MouseMoved": {"position": {"x": 1.0, "y": 1.0}, "buttons": {}}})
    _press_toolbar_button(fm, "Sort")

    screen = fm.app.screen()
    for title in ("Name", "Size", "Modified", "Kind", "Date Created", "Tags"):
        assert title in screen, f"{title!r} missing from the Sort menu:\n{screen}"
    assert any("\u2713" in line and "Name" in line for line in screen.splitlines()), "Name is the active sort"

    # The first "Size" on screen is the grid's column header; the menu's own
    # entry is the one with the check column's two spaces in front of it.
    lines = fm.app.screen().splitlines()
    menu_y = next(i for i, line in enumerate(lines) if "\u2502  Size" in line)
    click(fm, float(lines[menu_y].index("\u2502  Size") + 4), float(menu_y))

    assert fm._active_sort_column_id() == "size"


def test_picking_a_hidden_sort_column_turns_it_on_and_sorts_by_it(fm):
    assert "created" in fm._settings.hidden_columns
    fm._menu_target = fm._search_root()  # what the toolbar's Sort button sets before showing its menu

    fm._on_menu_item("sort_by_col:created")

    assert "created" not in fm._settings.hidden_columns
    assert fm._active_sort_column_id() == "created"


def test_the_toolbar_sort_menu_shares_its_ids_with_the_background_menu(fm):
    background = [i["id"] for i in overlays.sort_by_menu_items(fm)]
    toolbar = [i["id"] for i in overlays.toolbar_sort_menu_items(fm)]
    assert toolbar[: len(background)] == background, "one shared builder: the toolbar menu extends, never forks"
    assert {"sort_by_col:created", "sort_by_col:date_added", "sort_by_col:tags"} <= set(toolbar)


def test_the_more_button_opens_exactly_the_selections_context_menu(fm):
    x, y = find_row(fm, "readme.txt")
    click(fm, x, y)
    node = fm.selected_file
    assert node is not None and node.name == "readme.txt"

    _press_toolbar_button(fm, "\u2026 \u25be")  # not a bare "...": a long title may end in one

    screen = fm.app.screen()
    assert "Duplicate" in screen and "Rename" in screen, f"the right-click menu must be up:\n{screen}"
    assert fm._menu_target is node


def test_the_share_menu_offers_copy_and_reveal(fm):
    x, y = find_row(fm, "readme.txt")
    click(fm, x, y)
    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"

    _press_toolbar_button(fm, "[ S ]")

    screen = fm.app.screen()
    assert "Copy as Pathname" in screen and "Reveal" in screen, screen
    x, y = find_row(fm, "Reveal")
    click(fm, x, y)
    assert fm.actions.revealed == [str(fm.selected_file.path)]


def _menu_requested(fm, x: float, y: float = 1.0, w: float = 8.0, h: float = 1.0):
    """The engine's `MenuRequested` for the Sort button, carrying that pill's
    painted bounds (`rect`, quadraui 0.26 / #3647) the way a real click does."""
    rect = {"x": x, "y": y, "width": w, "height": h}
    fm.step(
        {"Toolbar": [f"fm:addr:{fm.active_tab}:toolbar", {"MenuRequested": {"id": chrome.TOOLBAR_SORT_ID, "rect": rect}}]}
    )


def test_a_toolbar_menu_opens_just_below_the_button_that_asked_for_it(fm):
    """The dropdown anchors on the requesting button's own `rect`, wherever
    the pointer happens to be: the pointer is parked far from the toolbar."""
    _hover(fm, 90.0, 20.0)  # somewhere in the file grid
    _menu_requested(fm, 30.0)

    screen = fm.app.screen()
    assert "Date Created" in screen, f"the Sort menu must open:\n{screen}"
    line = next(l for l in screen.splitlines() if "Date Created" in l)
    assert 28 <= line.index("Date Created") <= 36, "opens under the button, not at the pointer"


def test_the_menu_anchor_is_the_requesting_buttons_bottom_left(fm):
    x, y, _w, _h = fm._toolbar_menu_anchor({"x": 120.0, "y": 40.0, "width": 60.0, "height": 24.0})
    assert (x, y) == (120.0, 64.0)


def test_the_tag_button_needs_a_tag_reader_and_a_selection(sample_tree):
    class Reader:
        def get(self, path):
            return None

        def set(self, path, color):
            self.last = (path, color)

    reader = Reader()
    fm = FileManager(sample_tree, width=200, height=30, tag_reader=reader)
    assert "[ T ]" in _toolbar_line(fm)
    x, y = find_row(fm, "readme.txt")
    click(fm, x, y)

    _press_toolbar_button(fm, "[ T ]")

    assert "Red" in fm.app.screen(), "the tag colours must be offered for the selected file"

    plain = FileManager(sample_tree, width=200, height=30, tag_reader=_NullTagReader())
    assert "[ T ]" not in _toolbar_line(plain), "no tag button on a platform without tags"


def test_a_narrow_pane_drops_the_optional_buttons_but_keeps_navigation(sample_tree):
    fm = FileManager(sample_tree, width=60, height=24, tag_reader=_NullTagReader())

    line = _toolbar_line(fm)
    assert "\u2039" in line and "Sort" in line and "Search" in line
    assert "[ I ]" not in line, "the view icons only show once there is room"


def test_search_field_still_starts_a_search_and_goto_still_swaps_the_row(fm):
    x, y = find_row(fm, "Search")
    click(fm, x, y)
    assert fm.edit_mode == "search"
    fm.step(_key_event({"Named": "Escape"}))

    fm.step({"Accelerator": ["fm:accel:goto_folder", {"shift": False, "ctrl": True, "alt": False, "cmd": False}]})
    assert fm.edit_mode == "goto", "Go to Folder must still open its path field"


def test_show_path_bar_puts_the_crumbs_on_the_bottom_row_and_a_crumb_navigates(sample_tree):
    deep = sample_tree / "alpha"
    fm = FileManager(deep, width=160, height=30, tag_reader=_NullTagReader())
    assert not fm.show_path_bar
    assert sample_tree.name not in fm.app.screen().splitlines()[1]

    fm.step({"MenuActivated": chrome.MENU_VIEW_PATH_BAR_ID})

    assert fm.show_path_bar
    lines = fm.app.screen().splitlines()
    path_row = lines[-2]
    assert sample_tree.name in path_row and "alpha" in path_row, f"crumbs expected above the status line:\n{path_row}"

    depth = len(sample_tree.parts) - 1
    fm.step({"Breadcrumbs": ["fm:pathbar:0", {"CrumbClicked": {"index": depth}}]})
    assert fm.cursor.path == sample_tree

    fm.step({"MenuActivated": chrome.MENU_VIEW_PATH_BAR_ID})
    assert not fm.show_path_bar
    assert sample_tree.name not in fm.app.screen().splitlines()[-2]


def test_the_view_menu_labels_the_path_bar_toggle(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    node = chrome._menu_bar(
        sidebar_visible=True, preview_visible=False, has_clipboard=False, show_path_bar=False, fm=fm
    )
    labels = [i["label"]["spans"][0]["text"] for m in node.build(node.id, {})["menu_bar"]["items"] for i in m["submenu"] if i.get("label")]
    assert "Show Path Bar" in labels


def test_the_path_bar_choice_and_address_style_persist(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.show_path_bar = True
    fm.address_style = "crumbs"
    fm._flush_settings()

    again = FileManager(sample_tree, width=120, height=30, settings_path=fm._settings_path)
    assert again.show_path_bar is True and again.address_style == "crumbs"


def test_a_crumb_style_still_gets_the_old_breadcrumb_row(sample_tree):
    from conftest import crumb_address_bar

    fm = crumb_address_bar(FileManager(sample_tree / "alpha", width=140, height=30))
    line = _toolbar_line(fm)
    assert "\u203a" in line and "alpha" in line and "Sort" not in line


def test_the_toolbar_does_not_cost_the_grid_a_row(tmp_path):
    for i in range(30):
        (tmp_path / f"file{i:02d}.txt").touch()
    fm = FileManager(tmp_path, width=100, height=24, sections=[], tag_reader=_NullTagReader())
    screen = fm.app.screen()
    shown = sum(1 for i in range(30) if f"file{i:02d}.txt" in screen)
    assert shown >= 15, f"only {shown} rows fit:\n{screen}"


def test_a_native_toolbar_menu_opens_where_the_pointer_clicked(fm):
    """On a pixel backend the TUI's "which row is the toolbar" maths does not
    hold (the menu bar is the OS's), so the dropdown must open at the click
    itself rather than the window's top-left corner."""
    fm.pixel_badges = True  # a real native GUI run (see `native_text_fit`'s doc on why not `_char_width`)
    fm._pointer_driven = True
    fm._last_pointer = (300.0, 90.0)
    x, y, _w, _h = fm._toolbar_menu_anchor()
    assert x == 300.0 and y >= 90.0
    fm._pointer_driven = False  # a keyboard activation has no pointer
    assert fm._toolbar_menu_anchor()[0] == 2.0


def test_the_toolbar_row_is_taller_on_a_real_native_window(fm):
    """Finder-style vertical breathing room: 1.5x the chrome row natively,
    exactly one chrome row on the TUI."""
    from quadrafiles.views import details

    tui = details.hoisted_toolbar_px(fm)  # the TUI's toolbar is hoisted too (full-width row)
    assert tui > 0
    fm.pixel_badges = True
    assert details.hoisted_toolbar_px(fm) == int(tui * 1.5)
    # ...and on a window without the title-row strip the in-pane row is gone:
    # the toolbar is hoisted into its own full-width row of that height.
    assert details.toolbar_px(fm) == 0


@pytest.mark.parametrize("width", [60, 80, 100, 120])
@pytest.mark.parametrize("name", ["demo", "a_very_long_folder_name_indeed_yes"])
def test_tui_toolbar_degrades_without_cutting_a_button(tmp_path, width, name):
    """Narrow terminals drop the optional pieces (title, view icons,
    Tag/Share, "...") in priority order instead of clipping the strip
    mid-button: Back/Forward, Sort and Search are always whole."""
    folder = tmp_path / name
    folder.mkdir()
    (folder / "a.txt").write_text("x")
    fm = FileManager(folder, width=width, height=30, tag_reader=_NullTagReader())
    line = _toolbar_line(fm)
    assert "[  ‹  │  ›  ]" in line
    assert "[ Sort ▾ ]" in line
    assert "⌕ Search" in line
    assert line.count("[") == line.count("]")
    if "…" in line.replace("[ … ▾ ]", ""):  # an ellipsised title still starts with the name
        assert name[:2] in line
    if width >= 100:
        assert "[ I ]" in line
    if width <= 60:
        assert "[ I ]" not in line


def test_a_native_window_without_the_title_row_strip_still_shows_the_view_switcher(sample_tree):
    """Windows/GTK: pixel backend, in-content toolbar. The stale viewport made
    the width budget too small, hiding the view icons, Tag and Share."""
    fm = FileManager(sample_tree, width=100, height=30, tag_reader=_NullTagReader())
    fm.pixel_badges = True
    fm._viewport_width = 100.0
    def strips(node):
        if not hasattr(node, "kind"):
            return
        yield node
        kids = node.children
        for child in (kids.values() if isinstance(kids, dict) else kids or ()):
            for sub in (child if isinstance(child, (list, tuple)) else [child]):
                yield from strips(sub)

    strip = next(n for n in strips(chrome.toolbar_bar(fm, 0, fm.cursor)) if n.kind == "toolbar")
    ids = {b["Action"]["id"] for b in strip.build("x", {})["toolbar"]["buttons"] if isinstance(b, dict) and "Action" in b}
    assert {f"fm:tb:view:{m}" for m in ("icons", "list", "columns", "gallery")} <= ids
    assert chrome.TOOLBAR_SHARE_ID in ids


def test_the_hoisted_toolbar_does_not_move_when_the_inspector_opens(sample_tree):
    """Windows/GTK: the toolbar is a full-width row, so switching to Gallery
    (which opens the inspector pane beside the listing) must not shift any of
    its buttons -- the button just pressed used to jump left."""
    fm = FileManager(sample_tree, width=140, height=30, tag_reader=_NullTagReader())
    fm.pixel_badges = True
    fm.app.step()
    assert chrome.hoisted_toolbar(fm)
    def toolbar_line() -> str:
        return next(ln for ln in fm.app.screen().splitlines() if "Sort" in ln)

    before = toolbar_line()
    assert "Search" in before

    fm._set_view_mode("gallery")
    fm.app.step()
    assert toolbar_line() == before


def test_startup_focus_wake_then_arrow_moves_selection(tmp_path):
    """The launcher queues STARTUP_FOCUS_WAKE so the real terminal's first
    arrow key works; handling it must not change the frame."""
    for name in ("a.txt", "b.txt", "c.txt"):
        (tmp_path / name).write_text("x")
    fm = FileManager(str(tmp_path), width=100, height=24)
    before = fm.selected_files
    fm.request_startup_focus()  # posts the wake; headless has no loop to deliver it
    fm._handle({"User": STARTUP_FOCUS_WAKE})
    fm.step(_key_event({"Named": "Down"}))
    assert fm.selected_files and fm.selected_files != before  # the first arrow key moves the selection


def test_the_menu_row_gets_vertical_padding_only_on_a_native_window(sample_tree):
    """The menu row is half again as tall as a chrome row on a native
    window (the labels were cramped against the title bar); the TUI keeps
    one plain row."""
    from quadrafiles.views import details

    tui = FileManager(sample_tree, width=140, height=30, tag_reader=_NullTagReader())
    base = details._fixed_size_px(tui._chrome_line_height, tui._line_height)
    assert details.title_row_px(tui) == base

    native = FileManager(sample_tree, width=140, height=30, tag_reader=_NullTagReader())
    native.pixel_badges = True
    assert details.title_row_px(native) == int(base * 1.5)


def test_the_windows_title_bar_draws_window_buttons_that_drive_the_window(sample_tree):
    """`client_side_titlebar` (Windows, quadraui 0.26): the top row carries
    minimize / maximize / close buttons next to the menu, and pressing one
    calls the matching window action."""

    class Recorder:
        def __init__(self, real):
            self._real, self.calls = real, []

        def __getattr__(self, name):
            if name in ("minimize", "toggle_maximize", "close"):
                return lambda: self.calls.append(name)
            return getattr(self._real, name)

    fm = FileManager(sample_tree, width=140, height=30, tag_reader=_NullTagReader())
    fm.pixel_badges = True
    fm.client_side_titlebar = True
    fm.actions = Recorder(fm.actions)
    fm.app.step()
    top = next(ln for ln in fm.app.screen().splitlines() if "File" in ln)
    assert "File" in top and "\u2013" in top and "\u25a1" in top and "\u2715" in top, top

    for glyph, expected in (("\u2013", "minimize"), ("\u25a1", "toggle_maximize"), ("\u2715", "close")):
        x, y = find_row(fm, glyph)
        click(fm, x, y)
        assert fm.actions.calls[-1] == expected, (glyph, fm.actions.calls)


def test_gallery_in_the_terminal_keeps_the_whole_toolbar(tmp_path):
    """The terminal's toolbar used to live inside the listing pane, so
    Gallery's inspector squeezed it and the view switcher (as Icons/List/
    Columns/Gallery) vanished. It is a full-width row now."""
    (tmp_path / "a.txt").write_text("x")
    fm = FileManager(tmp_path, width=120, height=30, sections=[], tag_reader=_NullTagReader(), settings_path=tmp_path / "s.json")
    fm._set_view_mode("gallery")
    fm.app.step()
    line = next(ln for ln in fm.app.screen().splitlines() if "Sort" in ln)
    assert "[ I ] [ L ] [ C ] [ G ]" in line
