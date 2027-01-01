"""Black-box tests for the full File/Edit/View/Go/Window/Help menu bar
(#85), built from the `keymap.COMMANDS` table (#70): every item reuses an
action the context menu/a plain key already backs, see `views/chrome.py`'s
"chrome: menu bar" section doc for the full rationale. Driven headlessly
through `FileManager.step`, same as every other feature tranche -- that
doc also covers how little of the open/close/Alt-mnemonic/arrow-key/F10
interaction this app actually has to handle itself."""

from pathlib import Path

from conftest import click as _click
from conftest import find_row as _find_row
from conftest import settle_tasks

from quadrafiles import FileManager, keymap, ops
from quadrafiles.app import (
    ENTER_KEY,
    MENU_EDIT_COPY_AS_PATHNAME_ID,
    MENU_EDIT_COPY_ID,
    MENU_EDIT_PASTE_ID,
    MENU_FILE_CLOSE_TAB_ID,
    MENU_FILE_DUPLICATE_ID,
    MENU_FILE_GET_INFO_ID,
    MENU_FILE_NEW_FOLDER_ID,
    MENU_FILE_NEW_TAB_ID,
    MENU_FILE_RENAME_ID,
    MENU_FILE_TRASH_ID,
    MENU_GO_ENCLOSING_FOLDER_ID,
    MENU_GO_HOME_ID,
    MENU_VIEW_PREVIEW_ID,
    MENU_VIEW_SIDEBAR_ID,
    MENU_WINDOW_NEXT_TAB_ID,
    _key_event,
    _menu_bar,
)

TAB_KEY = {"Named": "Tab"}
LEFT_KEY = {"Named": "Left"}
RIGHT_KEY = {"Named": "Right"}
F10_KEY = {"Named": {"F": 10}}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _alt(char: str) -> dict:
    """A real `Alt+<char>` `KeyPressed` -- the mnemonic chord that opens a
    menu bar item whose own label carries a leading `&` on that letter
    (`&View` here)."""
    return {
        "KeyPressed": {
            "key": {"Char": char},
            "modifiers": {"shift": False, "ctrl": False, "alt": True, "meta": False},
            "repeat": False,
        }
    }


def _menu_bar_wire(**kwargs) -> dict:
    """`_menu_bar(**kwargs)` is a typed `quadraui.app.MenuBar` node now,
    not subscriptable -- `node.build(node.id, {})` is the same wire dict
    `quadraui.app.runtime._walk` would build from it in a real render, so
    this is the direct-call equivalent of indexing the old raw dict."""
    node = _menu_bar(**kwargs)
    return node.build(node.id, {})


def _menu_bar_items(wire: dict) -> list[dict]:
    """Every item from every top-level menu in `wire`, flattened -- the
    shared lookup every "is this one item disabled/checked" test below
    reads from."""
    return [i for menu in wire["menu_bar"]["items"] for i in menu["submenu"] if i.get("id")]


def _focus_menu_bar(fm: FileManager) -> None:
    """`Tab`, once, from a fresh session -- the installed quadraui build's
    own `MenuBar` is a widget-contract `Interactive` widget now, and its
    own Alt-mnemonic handling (`MenuBar::handle_key`'s own doc) only ever
    runs once it has real engine focus, unlike before this app's own
    pinned quadraui version, where Alt+<letter> opened a menu from
    anywhere. Every test below that checks the dropdown is actually
    *painted* needs this first; the ones that instead push a synthetic
    `MenuActivated` straight after `_alt(...)` don't -- that event's
    effect doesn't depend on a real dropdown having opened at the engine
    level at all."""
    fm.step(_key_event(TAB_KEY))


def test_the_menu_bar_shows_file_edit_view_go_and_help(sample_tree):
    """Every context gets these five -- Window is the one menu that's
    conditional (`test_a_simulated_linux_host_has_no_window_menu` below)."""
    fm = FileManager(sample_tree)
    screen = fm.app.screen()
    assert "File" in screen
    assert "Edit" in screen
    assert "View" in screen
    assert "Go" in screen
    assert "Help" in screen


def test_alt_f_opens_the_file_menu_with_every_item(sample_tree):
    fm = FileManager(sample_tree)
    _focus_menu_bar(fm)
    fm.step(_alt("f"))
    screen = fm.app.screen()
    for label in (
        "New Tab",
        "New Folder",
        "Open",
        "Close Tab",
        "Get Info",
        "Rename",
        "Duplicate",
        ops.DELETE_VERB,
        "Find…",
    ):
        assert label in screen


def test_file_new_folder_creates_one_in_the_browsed_folder(sample_tree):
    """The exact same action the context menu's own "New Folder" and
    `cmd+shift+n` already back -- the menu item is one more door to it,
    not a second implementation."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_alt("f"))
    fm.step({"MenuActivated": MENU_FILE_NEW_FOLDER_ID})

    assert "untitled folder" in [c.name for c in (fm.open[fm.active_tab].children or [])]
    assert fm.edit_mode == "rename", "should drop straight into an editable name, like Finder"


def test_file_new_tab_opens_a_second_tab_on_the_same_folder(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    assert len(fm.open) == 1

    fm.step(_alt("f"))
    fm.step({"MenuActivated": MENU_FILE_NEW_TAB_ID})

    assert len(fm.open) == 2
    assert fm.active_tab == 1
    assert fm.open[1].path == fm.open[0].path


def test_file_close_tab_closes_the_active_tab(sample_tree):
    """Close Tab moved out of the (now macOS-only) Window menu and into
    File -- Finder's own "Close Window" lives there too."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._open()  # a second tab on the same folder; it becomes active
    assert len(fm.open) == 2

    fm.step(_alt("f"))
    fm.step({"MenuActivated": MENU_FILE_CLOSE_TAB_ID})

    assert len(fm.open) == 1


def test_file_close_tab_keeps_the_last_tab_open(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    assert len(fm.open) == 1

    fm.step(_alt("f"))
    fm.step({"MenuActivated": MENU_FILE_CLOSE_TAB_ID})

    assert len(fm.open) == 1
    assert "the last tab stays open" in fm.message


def test_file_get_info_rename_duplicate_trash_are_disabled_with_nothing_selected(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    wire = _menu_bar_wire(
        sidebar_visible=fm.sidebar_visible,
        preview_visible=fm.preview_visible,
        has_clipboard=False,
        fm=fm,
    )
    items = _menu_bar_items(wire)
    for item_id in (MENU_FILE_GET_INFO_ID, MENU_FILE_RENAME_ID, MENU_FILE_DUPLICATE_ID, MENU_FILE_TRASH_ID):
        item = next(i for i in items if i["id"] == item_id)
        assert item["disabled"] is True, item_id


def test_file_get_info_rename_duplicate_trash_are_enabled_once_a_row_is_selected(sample_tree):
    (sample_tree / "readme.txt").write_text("hi")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)

    wire = _menu_bar_wire(
        sidebar_visible=fm.sidebar_visible,
        preview_visible=fm.preview_visible,
        has_clipboard=False,
        fm=fm,
    )
    items = _menu_bar_items(wire)
    for item_id in (MENU_FILE_GET_INFO_ID, MENU_FILE_RENAME_ID, MENU_FILE_DUPLICATE_ID, MENU_FILE_TRASH_ID):
        item = next(i for i in items if i["id"] == item_id)
        assert item.get("disabled", False) is False, item_id


def test_file_trash_moves_the_selected_file_to_trash(sample_tree):
    (sample_tree / "readme.txt").write_text("hi")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)

    fm.step(_alt("f"))
    fm.step({"MenuActivated": MENU_FILE_TRASH_ID})
    fm.step(_key_event(ENTER_KEY))  # confirm the trash dialog, same as a real Delete

    assert not (sample_tree / "readme.txt").exists()


def test_edit_paste_is_disabled_with_an_empty_clipboard(sample_tree):
    fm = FileManager(sample_tree)
    label = _menu_bar_wire(sidebar_visible=fm.sidebar_visible, preview_visible=fm.preview_visible, has_clipboard=False)
    items = _menu_bar_items(label)
    paste_item = next(i for i in items if i["id"] == MENU_EDIT_PASTE_ID)
    assert paste_item["disabled"] is True


def test_edit_paste_is_enabled_once_something_is_copied():
    label = _menu_bar_wire(sidebar_visible=True, preview_visible=False, has_clipboard=True)
    items = _menu_bar_items(label)
    paste_item = next(i for i in items if i["id"] == MENU_EDIT_PASTE_ID)
    assert paste_item.get("disabled", False) is False


def test_edit_copy_sets_the_clipboard_to_the_selected_file(sample_tree):
    (sample_tree / "readme.txt").write_text("hi")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)

    fm.step(_alt("e"))
    fm.step({"MenuActivated": MENU_EDIT_COPY_ID})

    assert [n.name for n in fm._clipboard] == ["readme.txt"]


def test_edit_paste_pastes_the_copied_file_into_the_browsed_folder(sample_tree):
    (sample_tree / "readme.txt").write_text("hi")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._copy(fm._node_for(sample_tree / "readme.txt"))  # direct: Copy itself has its own tests above
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_alt("e"))
    fm.step({"MenuActivated": MENU_EDIT_PASTE_ID})
    settle_tasks(fm)

    assert "readme.txt" in [c.name for c in (fm.open[fm.active_tab].children or [])]
    assert (sample_tree / "alpha" / "readme.txt").exists()


def test_edit_menu_has_no_cut_or_select_all_row(sample_tree):
    """Neither has an Edit-menu row of its own yet (`views/chrome.py`'s own
    doc) -- the issue's own "items for unlanded features are absent" rule,
    not a made-up chord. Cut itself already works (keyboard chord, dimmed
    rendering, `tests/test_clipboard.py`); it just has no menu row."""
    fm = FileManager(sample_tree)
    _focus_menu_bar(fm)
    fm.step(_alt("e"))
    screen = fm.app.screen()
    assert "Cut" not in screen
    assert "Select All" not in screen


def test_edit_copy_as_pathname_writes_the_path_to_the_os_clipboard(sample_tree):
    (sample_tree / "readme.txt").write_text("hi")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)

    _focus_menu_bar(fm)
    fm.step(_alt("e"))
    screen = fm.app.screen()
    assert "Copy as Pathname" in screen

    fm.step({"MenuActivated": MENU_EDIT_COPY_AS_PATHNAME_ID})

    assert "readme.txt" in fm.message


def test_alt_v_opens_the_view_menu_with_both_items(sample_tree):
    fm = FileManager(sample_tree)
    _focus_menu_bar(fm)
    fm.step(_alt("v"))
    screen = fm.app.screen()
    assert "Hide Sidebar" in screen
    assert "Show Preview" in screen  # hidden by default; the label says so
    assert "Show Path Bar" in screen  # opt-in; the label says so


def test_view_menu_has_a_sort_by_submenu_matching_the_background_context_menu(sample_tree):
    fm = FileManager(sample_tree)
    wire = _menu_bar_wire(sidebar_visible=True, preview_visible=False, has_clipboard=False, sort_col=1)
    view_menu = next(m for m in wire["menu_bar"]["items"] if m["id"] == "menu:view")
    sort_by = next(i for i in view_menu["submenu"] if i.get("id") == "view:sort_by")
    sort_items = sort_by["submenu"]
    assert [i["label"]["spans"][0]["text"] for i in sort_items] == ["Name", "Size", "Modified", "Kind"]
    assert next(i for i in sort_items if i["id"] == "sort_by:1")["checked"] is True


def test_choosing_hide_sidebar_hides_it_and_flips_its_own_label(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    assert fm.sidebar_visible is True

    fm.step(_alt("v"))
    fm.step({"MenuActivated": MENU_VIEW_SIDEBAR_ID})

    assert fm.sidebar_visible is False
    assert "alpha" in fm.app.screen(), "the details grid should still be there, just wider"

    # Built directly rather than reopened live: a synthesized `MenuActivated`
    # (above) never tells the *engine's own* dropdown-open state that it
    # closed, the way a real click/Enter on the item would -- so a second
    # live `Alt+V` right after one in a test can land on stale engine state
    # and misbehave. Irrelevant to a real session (nothing here ever
    # synthesizes `MenuActivated` directly), but real enough in a test to
    # check the built descriptor instead of the live screen for this one.
    label = _menu_bar_wire(
        sidebar_visible=fm.sidebar_visible,
        preview_visible=fm.preview_visible,
        has_clipboard=bool(fm._clipboard),
    )
    items = _menu_bar_items(label)
    sidebar_item = next(i for i in items if i["id"] == MENU_VIEW_SIDEBAR_ID)
    assert sidebar_item["label"]["spans"][0]["text"] == "Show Sidebar"


def test_choosing_hide_sidebar_twice_shows_it_again(sample_tree):
    fm = FileManager(sample_tree)
    fm.step(_alt("v"))
    fm.step({"MenuActivated": MENU_VIEW_SIDEBAR_ID})
    assert fm.sidebar_visible is False

    fm.step(_alt("v"))
    fm.step({"MenuActivated": MENU_VIEW_SIDEBAR_ID})
    assert fm.sidebar_visible is True


def test_choosing_hide_preview_hides_the_preview_pane(sample_tree):
    (sample_tree / "readme.txt").write_text("zzqMARKERzz")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._toggle_preview()  # hidden by default; show it first so hiding it means something
    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)
    assert "zzqMARKERzz" in fm.app.screen()

    fm.step(_alt("v"))
    fm.step({"MenuActivated": MENU_VIEW_PREVIEW_ID})

    assert fm.preview_visible is False
    assert "zzqMARKERzz" not in fm.app.screen()


def test_hide_preview_menu_item_toggles_the_same_state_each_time(sample_tree):
    """Confirms the menu item is the one and only path to
    `_toggle_preview`'s own state now (the bare `p` key was removed --
    plain letters are commands no longer, #70) -- choosing it twice in a
    row ends up back where it started rather than double-toggling or
    diverging."""
    fm = FileManager(sample_tree)
    assert fm.preview_visible is False  # hidden by default
    fm.step(_alt("v"))
    fm.step({"MenuActivated": MENU_VIEW_PREVIEW_ID})
    assert fm.preview_visible is True

    fm.step(_alt("v"))
    fm.step({"MenuActivated": MENU_VIEW_PREVIEW_ID})
    assert fm.preview_visible is False


def test_tab_does_nothing_once_the_sidebar_is_hidden(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm.step(_alt("v"))
    fm.step({"MenuActivated": MENU_VIEW_SIDEBAR_ID})
    assert fm.table_focus is True

    fm.step(_key_event(TAB_KEY))

    assert fm.table_focus is True, "nothing to hand focus to with the sidebar hidden"


def test_left_at_a_filesystem_root_with_a_hidden_sidebar_still_does_not_move_the_folder(sample_tree):
    """The grid's own real engine focus, permanent from frame one
    (`app.py`'s `FileManager._focus_grid`), claims a bare `Left` for its
    own column cursor before `_on_key` ever sees it -- true with the
    sidebar hidden or shown, root or not (`tests/test_grid_arrows.py`'s
    own coverage of the general case)."""
    fm = FileManager(sample_tree)
    fm._navigate(fm._node_for(Path(sample_tree.anchor)))  # straight to "/" -- nowhere up from here
    fm._toggle_sidebar()  # direct, not through the menu -- see the label-flip test's own note
    assert fm.sidebar_visible is False

    fm.step(_key_event(LEFT_KEY))

    assert fm.table_focus is True
    assert fm.cursor.path == Path(sample_tree.anchor)


# --- Go menu ---------------------------------------------------------------


def test_alt_g_opens_the_go_menu_with_every_item(sample_tree):
    fm = FileManager(sample_tree)
    _focus_menu_bar(fm)
    fm.step(_alt("g"))
    screen = fm.app.screen()
    for label in ("Back", "Forward", "Enclosing Folder", "Home", "Desktop", "Documents", "Downloads", "Go to Folder…"):
        assert label in screen


def test_f10_opens_file_then_right_reaches_go_which_contains_enclosing_folder(sample_tree):
    """#85's own acceptance line: `F10` is the keyboard route into the
    strip (`MenuBar::handle_key`'s own doc) -- it parks the cursor on the
    leading item without opening it, so `Enter` (Finder/Explorer's own
    "open the parked item") follows it here, same as a user pressing F10
    then Enter/Down for real. `Right` then walks the strip one menu at a
    time, carrying the open state with it once something is open, landing
    on Go three items after File (File, Edit, View, Go)."""
    fm = FileManager(sample_tree)
    _focus_menu_bar(fm)

    fm.step(_key_event(F10_KEY))
    fm.step(_key_event(ENTER_KEY))
    assert "New Folder" in fm.app.screen(), "F10 then Enter opens File"

    for _ in range(3):
        fm.step(_key_event(RIGHT_KEY))

    screen = fm.app.screen()
    assert "Go" in screen
    assert "Enclosing Folder" in screen


def test_go_enclosing_folder_navigates_up(sample_tree):
    fm = FileManager(sample_tree)
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_alt("g"))
    fm.step({"MenuActivated": MENU_GO_ENCLOSING_FOLDER_ID})

    assert fm.cursor.path == sample_tree


def test_go_home_navigates_to_the_account_home_directory(sample_tree):
    fm = FileManager(sample_tree)
    fm.step(_alt("g"))
    fm.step({"MenuActivated": MENU_GO_HOME_ID})

    assert fm.cursor.path == Path.home()


# --- Window menu (macOS only) -----------------------------------------------


def test_a_simulated_linux_host_has_no_window_menu(monkeypatch, sample_tree):
    monkeypatch.setattr(keymap, "_NATIVE_BACKEND", "gtk")
    fm = FileManager(sample_tree)
    assert "Window" not in fm.app.screen()


def test_a_tui_only_host_has_no_window_menu(monkeypatch, sample_tree):
    monkeypatch.setattr(keymap, "_NATIVE_BACKEND", None)
    fm = FileManager(sample_tree)
    assert "Window" not in fm.app.screen()


def test_a_simulated_mac_host_shows_the_window_menu_with_tab_cycling(monkeypatch, sample_tree):
    monkeypatch.setattr(keymap, "_NATIVE_BACKEND", "macos")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._open()
    fm._open()
    assert fm.active_tab == 2

    fm.step(_alt("w"))
    fm.step({"MenuActivated": MENU_WINDOW_NEXT_TAB_ID})

    assert fm.active_tab == 0


def test_tui_hints_never_show_a_cmd_glyph(monkeypatch, sample_tree):
    """A simulated Linux host's own `key_equivalent`s resolve through
    `keymap.context()` to the `WIN_LINUX` column -- `Ctrl+`/`Alt+` chords,
    never a `⌘` (Mac-only) glyph anywhere on the painted strip."""
    monkeypatch.setattr(keymap, "_NATIVE_BACKEND", "gtk")
    fm = FileManager(sample_tree)
    _focus_menu_bar(fm)
    fm.step(_alt("g"))
    screen = fm.app.screen()
    assert "⌘" not in screen
    assert "Alt+Left" in screen or "Ctrl" in screen


def test_show_path_bar_in_the_view_menu_toggles_and_relabels(sample_tree):
    from quadrafiles.views.chrome import MENU_VIEW_PATH_BAR_ID

    fm = FileManager(sample_tree)
    assert fm.show_path_bar is False

    fm.step({"MenuActivated": MENU_VIEW_PATH_BAR_ID})
    assert fm.show_path_bar is True
    fm.step({"MenuActivated": MENU_VIEW_PATH_BAR_ID})
    assert fm.show_path_bar is False


def test_the_view_menu_item_says_hide_path_bar_while_it_is_showing(sample_tree):
    fm = FileManager(sample_tree)
    fm.show_path_bar = True
    _focus_menu_bar(fm)
    fm.step(_alt("v"))
    assert "Hide Path Bar" in fm.app.screen()


def test_file_menu_ends_with_quit_and_it_asks_the_app_to_quit(sample_tree):
    """Windows/Linux users expect File > Quit (Ctrl-Q/⌘Q was already bound)."""
    fm = FileManager(sample_tree, settings_path=sample_tree / "settings.json")
    _open_root_tab(fm)
    assert fm._quit_requested is False

    wire = _menu_bar_wire(
        sidebar_visible=fm.sidebar_visible, preview_visible=fm.preview_visible, has_clipboard=False, fm=fm
    )
    file_items = wire["menu_bar"]["items"][0]["submenu"]
    assert [i["id"] for i in file_items if i.get("id")][-1] == "file:quit"
    fm.step({"MenuActivated": "file:quit"})

    assert fm._quit_requested is True
