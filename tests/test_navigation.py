"""Black-box coverage for Explorer-style browsing in the tabs: opening a
folder navigates the tab in place (with Back/Forward history), Up selects the
folder you came from, the address bar's breadcrumbs jump to an ancestor,
Ctrl-T/Ctrl-W open and close tabs (the last one stays -- plain `t`/`w` no
longer do, #70), and the safety rules -- nothing selected means nothing to
trash, and a trashed folder a tab is showing moves that tab to its parent."""

import os
import sys
from pathlib import Path

import pytest

from conftest import activate_child, crumb_address_bar, double_click, find_row, row_id
from quadrafiles import FileManager, keymap, ops
from quadrafiles.app import DELETE_KEY, LEFT_KEY, _key_event
from quadrafiles.views import chrome

BACKSPACE_KEY = {"Named": "Backspace"}


def _char(c: str) -> dict:
    return _key_event({"Char": c})


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers, same shape `test_file_ops.py`'s own
    `_accel` helper builds."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def test_double_clicking_a_folder_navigates_in_place_and_records_history(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)

    double_click(fm, *find_row(fm, "alpha"))

    assert len(fm.open) == 1, "a folder opened a new tab instead of navigating in place"
    assert fm.cursor.name == "alpha"
    # "otes.txt": the clicked table's focus ring currently paints over the
    # first column (a known quadraui gap, filed separately).
    assert "otes.txt" in fm.app.screen()
    assert [n.path for n in fm.back[0]] == [sample_tree]


def test_back_and_forward_walk_the_tabs_history(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    activate_child(fm, "alpha")

    fm.step(_key_event(BACKSPACE_KEY))
    assert fm.cursor.path == sample_tree
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"

    # The bare `]`/`[` chars `_char` builds are themselves registered
    # global accelerators (`fm:accel:forward_bracket`/`fm:accel:
    # back_bracket`, `keymap.py`), matched by the engine ahead of the
    # grid's own real focus (now permanent, `app.py`'s `FileManager.
    # _focus_grid`) and its type-to-jump, so the bare chord still works
    # the same as `alt+Right`/`alt+Left`, those same commands' other
    # accelerator.
    fm.step(_char("]"))
    assert fm.cursor.name == "alpha"
    assert "notes.txt" in fm.app.screen()

    fm.step(_char("["))
    assert fm.cursor.path == sample_tree


def test_back_with_no_history_says_so(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(BACKSPACE_KEY))
    assert fm.cursor.path == sample_tree
    assert "nothing to go back to" in fm.app.screen()


def _meta_key(key: dict) -> dict:
    """A real `KeyPressed` with the Cmd/Super modifier -- the engine's own
    accelerator matching turns this into the registered `Accelerator` for
    whichever mac chord it matches (`keymap.py`'s own doc on why
    registration is lenient regardless of `keymap.context()`)."""
    return {
        "KeyPressed": {
            "key": key,
            "modifiers": {"shift": False, "ctrl": False, "alt": False, "cmd": True},
            "repeat": False,
        }
    }


def test_super_up_and_super_bracket_navigate_on_a_simulated_macos_host(sample_tree, monkeypatch):
    """#70: the mac-context chords (Cmd-Up/Cmd-[) fire the same Enclosing
    Folder/Back commands as the TUI's own Alt-Up/Backspace -- simulated by
    pointing `keymap._NATIVE_BACKEND` at `"macos"` (the same *built*-feature
    constant `cli.py`'s own native-only chrome decisions read, not the host
    OS actually running this test; `keymap.context()`'s own doc)."""
    monkeypatch.setattr(keymap, "_NATIVE_BACKEND", "macos")
    assert keymap.context() == keymap.MAC
    fm = FileManager(sample_tree / "alpha", width=120, height=30)

    fm.step(_meta_key({"Named": "Up"}))
    assert fm.cursor.path == sample_tree
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"

    activate_child(fm, "alpha")
    assert fm.cursor.name == "alpha"

    fm.step(_meta_key({"Char": "["}))
    assert fm.cursor.path == sample_tree


def test_super_backspace_trashes_on_a_simulated_macos_host(sample_tree, monkeypatch):
    """#70 review: a standard Mac keyboard's key labelled "delete" sends
    Backspace, not the forward-Delete `fm:accel:delete` also registers --
    Finder's own Move to Trash chord is Cmd-Backspace (`fm:accel:trash_mac`),
    so that's what must fire the delete-confirm dialog on a mac-native
    build, simulated the same way the Cmd-Up/Cmd-[ test above is.
    `SKIP_DELETE_CONFIRM` (#91) is about *this host's* own Undo capability,
    not the simulated mac keymap above -- this suite's own host already
    skips the dialog, so force it back on to keep testing the chord's own
    `fm:accel:trash_mac` -> confirm dialog pipeline, the real behavior on
    an actual Mac today."""
    monkeypatch.setattr(keymap, "_NATIVE_BACKEND", "macos")
    monkeypatch.setattr(ops, "SKIP_DELETE_CONFIRM", False)
    fm = FileManager(sample_tree, width=160, height=30)
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": row_id(fm, "alpha")}}]})  # select alpha

    fm.step(_meta_key({"Named": "Backspace"}))

    dialog_screen = fm.app.screen()
    assert "Move to Trash" in dialog_screen
    assert "alpha" in dialog_screen


def test_bare_left_does_not_go_up_once_the_grid_owns_it(sample_tree):
    """The grid's own real engine focus is permanent from frame one
    (`app.py`'s `FileManager._focus_grid`), so the installed quadraui
    build's own column cursor claims a bare `Left` first, for every
    session, not just a post-click one (`tests/test_grid_arrows.py`'s own
    coverage of that) -- nothing here moves the browsed folder up to its
    parent. `Alt+Up`/`fm:accel:enclosing_folder_alt`
    (`test_alt_up_goes_up_and_selects_the_folder_we_came_from` below) is
    the keyboard way to go up."""
    fm = FileManager(sample_tree / "alpha", width=120, height=30)

    fm.step(_key_event(LEFT_KEY))

    assert fm.cursor.path == sample_tree / "alpha", "Left shouldn't move the browsed folder"


def test_alt_up_goes_up_and_selects_the_folder_we_came_from(sample_tree):
    """#70's TUI chord for Enclosing Folder (`fm:accel:enclosing_folder_alt`
    -- every host OS, since a terminal binds Cmd itself; `keymap.py`'s own
    "TUI degradation" doc)."""
    fm = FileManager(sample_tree / "alpha", width=120, height=30)

    fm.step(_accel("fm:accel:enclosing_folder_alt"))

    assert fm.cursor.path == sample_tree
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"


def test_bare_left_does_not_hand_focus_to_the_sidebar_at_a_filesystem_root(sample_tree):
    """Same story as the non-root case above, at a filesystem root (where
    there is nowhere left to go up to): the grid's own permanent real
    focus means a bare `Left` never reaches `_on_key` at all, so nothing
    here hands key focus to the sidebar either. `Tab` is the keyboard way
    across."""
    fm = FileManager(Path(sample_tree.anchor), width=120, height=30)
    fm.step(_key_event(LEFT_KEY))
    assert fm.table_focus is True


def test_a_breadcrumb_click_jumps_to_that_ancestor(sample_tree):
    # The crumbs are the old address style (and the opt-in Path Bar): the
    # Finder-style toolbar only names the folder.
    fm = crumb_address_bar(FileManager(sample_tree / "alpha", width=160, height=30))
    depth = len(sample_tree.parts) - 1  # crumb 0 is the filesystem root

    fm.step({"Breadcrumbs": ["fm:addr:0", {"CrumbClicked": {"index": depth}}]})

    assert fm.cursor.path == sample_tree
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"
    assert fm.back[0] and fm.back[0][-1].name == "alpha"


def test_the_address_bar_shows_the_path_as_breadcrumbs(sample_tree):
    """Asserted on the descriptor `address_bar_segments` still builds for
    this (`chrome.address_bar`'s own doc on why -- the real render path
    is a typed `Breadcrumbs` now, but this helper's `StatusBar`-shaped
    equivalent is easier to introspect directly): pytest's long temp
    path doesn't fit the bar, so a screen-text assertion alone couldn't
    tell a clipped crumb from a missing one."""
    fm = FileManager(sample_tree / "alpha", width=120, height=30)
    segments = chrome.address_bar_segments(fm, fm.cursor)["left_segments"]
    crumbs = [s["text"].strip() for s in segments if s["text"] != "›"]
    assert crumbs[-2:] == [sample_tree.name, "alpha"]
    assert [s.get("action_id") for s in segments][-1] is None, "the current folder isn't a link"
    assert "alpha" in fm.app.screen()


def test_ctrl_t_opens_a_tab_ctrl_w_closes_it_and_the_last_tab_stays(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": row_id(fm, "alpha")}}]})  # select alpha

    fm.step(_accel("fm:accel:new_tab"))
    assert [n.name for n in fm.open] == [sample_tree.name, "alpha"]
    assert fm.active_tab == 1
    assert "notes.txt" in fm.app.screen()

    fm.step({"TabBar": ["fm:tabs", {"TabActivated": {"index": 0}}]})
    assert fm.active_tab == 0 and fm.cursor.path == sample_tree

    fm.step(_accel("fm:accel:close_tab"))
    assert [n.name for n in fm.open] == ["alpha"]

    fm.step(_accel("fm:accel:close_tab"))
    assert len(fm.open) == 1, "the last tab closed"
    assert "the last tab stays open" in fm.app.screen()


def _open_three_tabs(sample_tree) -> FileManager:
    """A window with 3 open tabs (root plus alpha/beta, each in its own
    tab via `fm:accel:new_tab`) -- `_new_tab`'s own doc inserts each new
    tab right after whichever one is active, so the resulting order/active
    index is an implementation detail the tests below don't rely on."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": row_id(fm, "alpha")}}]})  # alpha
    fm.step(_accel("fm:accel:new_tab"))
    fm.step({"TabBar": ["fm:tabs", {"TabActivated": {"index": 0}}]})
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": row_id(fm, "beta")}}]})  # beta
    fm.step(_accel("fm:accel:new_tab"))
    assert len(fm.open) == 3
    return fm


def test_ctrl_tab_and_ctrl_shift_tab_cycle_through_the_open_tabs(sample_tree):
    """#70 review: Next/Prev Tab (`fm:accel:next_tab`/`fm:accel:prev_tab`)
    wrap past either end, the same way a real tab strip does."""
    fm = _open_three_tabs(sample_tree)
    start = fm.active_tab

    fm.step(_accel("fm:accel:next_tab"))
    assert fm.active_tab == (start + 1) % 3

    fm.step(_accel("fm:accel:next_tab"))
    assert fm.active_tab == (start + 2) % 3

    fm.step(_accel("fm:accel:next_tab"))
    assert fm.active_tab == start, "Next Tab must wrap back to the start after a full cycle"

    fm.step(_accel("fm:accel:prev_tab"))
    assert fm.active_tab == (start - 1) % 3, "Prev Tab must wrap past the first tab"


def test_alt_digit_jumps_straight_to_that_tab(sample_tree):
    """#70 review: the TUI's Alt-1..9 (`fm:accel:select_tab_N`) select a
    tab by number outright, rather than stepping Next/Prev Tab; a digit
    past the open tab count is a no-op."""
    fm = _open_three_tabs(sample_tree)

    fm.step(_accel("fm:accel:select_tab_1"))
    assert fm.active_tab == 0

    fm.step(_accel("fm:accel:select_tab_3"))
    assert fm.active_tab == 2

    fm.step(_accel("fm:accel:select_tab_9"))  # only 3 tabs open -- no-op
    assert fm.active_tab == 2


def test_typing_a_bare_t_no_longer_opens_a_tab(sample_tree):
    """#70: plain letters are commands no longer -- typing `t` is now free
    for type-to-select (the engine's own `DataTable`/`Tree` type-to-jump,
    `_open_table_selection_or_cursor`'s own doc)."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_char("t"))
    assert len(fm.open) == 1, "a bare 't' must not have opened a new tab"


def test_no_argument_opens_the_home_folder():
    fm = FileManager(None, width=120, height=30)
    assert fm.cursor.path == Path.home()


def test_delete_with_nothing_selected_does_nothing(sample_tree):
    fm = FileManager(sample_tree, width=160, height=30)
    fm.step(_key_event(DELETE_KEY))
    assert fm._delete_target is None
    assert "select something" in fm.app.screen()


def test_trashing_a_folder_a_tab_shows_moves_that_tab_to_its_parent(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": row_id(fm, "alpha")}}]})  # alpha
    fm.step(_accel("fm:accel:new_tab"))  # alpha in a second tab
    fm.step({"TabBar": ["fm:tabs", {"TabActivated": {"index": 0}}]})
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": row_id(fm, "alpha")}}]})  # alpha again

    fm.step(_key_event(DELETE_KEY))
    fm.step({"MessageDialogResolved": "delete"})

    assert not (sample_tree / "alpha").exists()
    assert [n.path for n in fm.open] == [sample_tree, sample_tree]


@pytest.mark.skipif(sys.platform == "win32" or os.geteuid() == 0, reason="needs POSIX perms, non-root")
def test_an_unreadable_folder_says_why(sample_tree):
    locked = sample_tree / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        fm = FileManager(locked, width=160, height=30)
        assert "Can't read" in fm.app.screen()
    finally:
        locked.chmod(0o755)
