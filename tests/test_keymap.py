"""#70 black-box coverage for `keymap.py`'s one command table: Esc cancels
(never quits), `q` is unbound and Ctrl-Q is the one way to quit, the F1
help overlay lists every command with its own TUI chord, and a menu's own
shortcut hint reads the resolved host context back out of the same table a
simulated native host would use.

Driven headlessly through `FileManager.step`/`fm.app.screen()`, same as the
rest of this suite -- see `conftest.py`'s module doc."""

import pytest
import quadraui

from quadrafiles import FileManager, keymap
from quadrafiles.app import (
    MENU_FILE_ID,
    MENU_FILE_NEW_FOLDER_ID,
    _key_event,
    _menu_bar,
    _Quit,
    _wrap_quit,
)

ESCAPE_KEY = {"Named": "Escape"}


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers (same shape `test_file_ops.py`'s own
    `_accel` helper builds)."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def test_escape_with_nothing_open_leaves_the_app_running_and_screen_unchanged(sample_tree):
    """The regression this issue fixed: `_handle` used to raise `_Quit` on
    a bare Escape whenever `edit_mode` was `None`, regardless of whether an
    overlay was open -- quitting the whole app instead of cancelling
    whatever was on screen. With nothing open at all, Escape is now a
    pure no-op (clears the selection if there is one; there isn't, here)."""
    fm = FileManager(sample_tree, width=120, height=30)
    _wrap_quit(fm)
    before = fm.app.screen()

    fm.step(_key_event(ESCAPE_KEY))  # must not raise `_Quit`

    assert fm.app.screen() == before


def test_q_is_unbound(sample_tree):
    """`q` used to quit the real run loop; #70 removed it outright (plain
    letters are commands no longer) so it is free for type-to-select."""
    fm = FileManager(sample_tree, width=120, height=30)
    _wrap_quit(fm)

    fm.step(_key_event({"Char": "q"}))  # must not raise `_Quit`, must do nothing


def test_ctrl_q_quits(sample_tree):
    """The one way left to quit: `Ctrl-Q`/`fm:accel:quit`, the universal
    `Quit` `KeyBinding` (`keymap.py`'s own doc on why -- it resolves to the
    right chord per real backend, Cmd-Q included on an actual mac-native
    build)."""
    fm = FileManager(sample_tree, width=120, height=30)
    _wrap_quit(fm)

    with pytest.raises(_Quit):
        fm.step(_accel("fm:accel:quit"))


def test_f1_lists_every_command_with_its_tui_chord(sample_tree):
    # Tall enough that every row of `keymap.COMMANDS` -- #129 added three
    # more (the View menu's Cmd/Ctrl-2..4 mode switcher) -- fits on screen
    # at once; the dialog doesn't scroll, so a too-short viewport clips
    # the tail of the list instead of this test's own assertion failing
    # on a real content mismatch.
    fm = FileManager(sample_tree, width=120, height=50)

    fm.step(_accel("fm:accel:help"))

    screen = fm.app.screen()
    assert "Keyboard Shortcuts" in screen
    for command in keymap.COMMANDS:
        assert command.label in screen
        assert command.tui_display() in screen


def test_on_a_simulated_linux_native_host_the_file_menu_shows_ctrl_shift_n(monkeypatch):
    """#70's own acceptance line: a menu item's `key_equivalent` is built
    straight from `keymap.key_equivalent`, resolved for `keymap.context()`
    -- simulated here the same way `keymap.py`'s own `context()` doc
    describes, by pointing the *built*-feature constant at `"gtk"` rather
    than depending on the host OS actually running this test."""
    monkeypatch.setattr(keymap, "_NATIVE_BACKEND", "gtk")
    assert keymap.context() == keymap.WIN_LINUX

    node = _menu_bar(sidebar_visible=True, preview_visible=False, has_clipboard=False)
    menu = node.build(node.id, {})  # typed `MenuBar` node now; this is its own wire dict
    file_menu = next(item for item in menu["menu_bar"]["items"] if item["id"] == MENU_FILE_ID)
    new_folder = next(item for item in file_menu["submenu"] if item["id"] == MENU_FILE_NEW_FOLDER_ID)

    assert new_folder["key_equivalent"]["binding"] == {"Literal": "ctrl+shift+n"}


def test_key_equivalent_is_none_for_a_command_with_no_chord_in_this_context():
    """`fm:accel:duplicate` (Cmd-D) has no Windows/Linux/TUI chord at all
    (`keymap.COMMANDS`'s own doc) -- `key_equivalent` is `None` there, not
    a made-up binding."""
    assert keymap.key_equivalent("fm:accel:duplicate", keymap.WIN_LINUX) is None


def test_mac_trash_key_equivalent_is_cmd_backspace_not_delete():
    """#70 review: a standard Mac keyboard's "delete" key sends Backspace,
    so Finder's own Move to Trash chord -- and the mac menu's own hint --
    is Cmd-Backspace, not the bare `Delete` the Windows/Linux/TUI columns
    use (`fm:accel:trash`'s own doc on why it's listed first)."""
    assert keymap.key_equivalent("fm:accel:trash", keymap.MAC) == {
        "id": "fm:accel:trash_mac",
        "binding": {"Literal": "cmd+Backspace"},
        "scope": "Global",
    }


def test_next_prev_tab_have_a_chord_in_every_context():
    """#70 review: tab switching already exists in the app, so Next/Prev
    Tab must carry a real chord in all three contexts, not be left off the
    table the way a genuinely-unlanded feature is."""
    for command_id in ("fm:accel:next_tab", "fm:accel:prev_tab"):
        for ctx in (keymap.MAC, keymap.WIN_LINUX, keymap.TUI):
            assert keymap.key_equivalent(command_id, ctx) is not None


@pytest.mark.parametrize(
    ("command_id", "universal_name"),
    [
        ("fm:accel:copy", "Copy"),
        ("fm:accel:cut", "Cut"),
        ("fm:accel:paste", "Paste"),
        ("fm:accel:search", "Find"),
        ("fm:accel:undo", "Undo"),
        ("fm:accel:redo", "Redo"),
        ("fm:accel:quit", "Quit"),
    ],
)
def test_migrated_verb_label_comes_from_describe_key_binding(command_id, universal_name):
    """quadraui#3505's own `describe_key_binding` (0.21.0), not a
    hand-written string, is what names every migrated verb's own label --
    this would catch a hand-written label drifting from what the engine
    itself says the universal `KeyBinding` means."""
    assert keymap.BY_ID[command_id].label == quadraui.describe_key_binding(universal_name)


def test_close_tab_keeps_its_own_label_not_the_bare_universal_verb():
    """`fm:accel:close_tab`'s chord is the universal `Close`, but its own
    label stays "Close Tab" -- `describe_key_binding("Close")` gives back
    the bare verb "Close", not "Close Tab" (`_label_for`'s own doc)."""
    assert keymap.BY_ID["fm:accel:close_tab"].label == "Close Tab"
    assert quadraui.describe_key_binding("Close") != "Close Tab"


def test_select_tab_registers_nine_alt_digit_accelerators():
    """#70 review: Alt-1..9 select a tab by number on the TUI column."""
    select_tab = keymap.BY_ID["fm:accel:select_tab"]
    assert [accel.chord for accel in select_tab.accelerators] == [f"alt+{n}" for n in range(1, 10)]
    assert keymap.TAB_NUMBER_ACCEL_INDEX == {f"fm:accel:select_tab_{n}": n - 1 for n in range(1, 10)}
