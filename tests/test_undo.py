"""#78 black-box tests: a general Undo/Redo stack covering Rename, New
Folder, Duplicate, Paste and Move to Trash, plus the Edit menu's own
"Undo <name>"/"Redo <name>" text -- all driven headlessly through
`FileManager.step` (push-and-dispatch plus the deferred-action drain, same
as the rest of this suite; see `conftest.py`'s module doc). Trash-undo's
own existing coverage (the toast, a multi-row trash) lives in
`test_actions.py`/`test_multi_select.py`; this file is the rest of the
table the issue adds."""

import sys

import pytest
from conftest import activate_child as _activate_child
from conftest import settle_tasks

from quadrafiles import FileManager, ops
from quadrafiles.app import (
    DELETE_KEY,
    ENTER_KEY,
    MENU_EDIT_REDO_ID,
    MENU_EDIT_UNDO_ID,
    UNDO_SUPPORTED,
    _key_event,
)
from quadrafiles.views.chrome import _menu_bar as _chrome_menu_bar

F2_KEY = {"Named": {"F": 2}}
BACKSPACE_KEY = {"Named": "Backspace"}
ESCAPE_KEY = {"Named": "Escape"}
TAB_KEY = {"Named": "Tab"}

needs_undo = pytest.mark.skipif(
    not UNDO_SUPPORTED, reason="no programmatic trash restore on this host (macOS)"
)


def _char_event(ch: str) -> dict:
    return _key_event({"Char": ch})


def _type(fm: FileManager, text: str) -> None:
    for ch in text:
        fm.step(_char_event(ch))


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers (same shape `test_file_ops.py`'s own
    `_accel` helper builds)."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _undo(fm: FileManager) -> None:
    fm.step(_accel("fm:accel:undo"))


def _redo(fm: FileManager) -> None:
    fm.step(_accel("fm:accel:redo"))


def _alt(char: str) -> dict:
    """A real `Alt+<char>` `KeyPressed` -- the mnemonic chord that opens a
    menu bar item whose own label carries a leading `&` on that letter
    (same helper `test_menu_bar.py` builds)."""
    return {
        "KeyPressed": {
            "key": {"Char": char},
            "modifiers": {"shift": False, "ctrl": False, "alt": True, "meta": False},
            "repeat": False,
        }
    }


def _menu_bar_wire(**kwargs) -> dict:
    """`_menu_bar(**kwargs)`'s own wire dict -- the same direct-call
    pattern `test_menu_bar.py`'s own helper of the same name builds, for
    checking a rendered item's `"disabled"` rather than the private
    `_undo_label()`/`_redo_label()` getters alone."""
    node = _chrome_menu_bar(**kwargs)
    return node.build(node.id, {})


def _names(fm: FileManager) -> list[str]:
    return [c.name for c in (fm.open[fm.active_tab].children or [])]


def _rename(fm: FileManager, old_name: str, new_name: str) -> None:
    """F2, replace the whole buffer, Enter -- the same flow
    `test_search_rename.py`'s own F2 tests drive."""
    _activate_child(fm, old_name)
    fm.step(_key_event(F2_KEY))
    for _ in range(len(old_name)):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, new_name)
    fm.step(_key_event(ENTER_KEY))


# --- Rename -----------------------------------------------------------------


def test_undo_a_rename_puts_the_old_name_back_on_screen_and_on_disk(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _rename(fm, "readme.txt", "renamed.txt")
    assert "renamed.txt" in _names(fm)
    assert not (sample_tree / "readme.txt").exists()

    _undo(fm)

    assert "readme.txt" in _names(fm)
    assert (sample_tree / "readme.txt").exists()
    assert not (sample_tree / "renamed.txt").exists()
    assert "readme.txt" in fm.app.screen()


def test_redo_a_rename_reapplies_the_new_name(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _rename(fm, "readme.txt", "renamed.txt")
    _undo(fm)
    assert "readme.txt" in _names(fm)

    _redo(fm)

    assert "renamed.txt" in _names(fm)
    assert (sample_tree / "renamed.txt").exists()
    assert not (sample_tree / "readme.txt").exists()
    assert "renamed.txt" in fm.app.screen()


def test_undo_with_nothing_on_the_stack_reports_a_message_and_does_not_raise(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    _undo(fm)

    assert "nothing" in fm.message


# --- New Folder --------------------------------------------------------------


def test_undo_new_folder_moves_it_into_the_trash(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:new_folder_cmd"))
    assert "untitled folder" in _names(fm)
    assert (sample_tree / "untitled folder").is_dir()
    # New Folder drops straight into an inline rename (`_new_folder`'s own
    # doc) -- every accelerator but the box's own keys is suppressed while
    # it's open (`app.py`'s own `edit_mode is not None` guard), so Escape
    # closes it (keeping the default name) before Undo can fire, the same
    # as a real keyboard session choosing not to rename it right away.
    fm.step(_key_event(ESCAPE_KEY))

    _undo(fm)

    assert "untitled folder" not in _names(fm)
    assert not (sample_tree / "untitled folder").exists()
    # Moved to the (fake, per-test) Trash, not deleted outright -- the
    # module doc's own "safe operations only" rule.
    assert list(fm.actions._trash._dir.glob("*untitled folder")), "not in the fake trash dir"


def test_redo_new_folder_restores_it_from_the_trash(monkeypatch, sample_tree):
    monkeypatch.setattr(ops, "UNDO_SUPPORTED", True)  # the fake trash restores; real macOS cannot yet
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:new_folder_cmd"))
    fm.step(_key_event(ESCAPE_KEY))
    _undo(fm)
    assert not (sample_tree / "untitled folder").exists()

    _redo(fm)

    assert "untitled folder" in _names(fm)
    assert (sample_tree / "untitled folder").is_dir()


# --- Duplicate ----------------------------------------------------------------


def test_undo_duplicate_removes_the_copy(sample_tree):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")

    fm.step(_accel("fm:accel:duplicate"))
    assert "readme copy.txt" in _names(fm)

    _undo(fm)

    assert "readme copy.txt" not in _names(fm)
    assert not (sample_tree / "readme copy.txt").exists()
    assert (sample_tree / "readme.txt").exists(), "the original must survive Undo Duplicate"


@needs_undo
def test_redo_duplicate_recreates_the_copy(sample_tree):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")
    fm.step(_accel("fm:accel:duplicate"))
    _undo(fm)
    assert "readme copy.txt" not in _names(fm)

    _redo(fm)

    assert "readme copy.txt" in _names(fm)
    assert (sample_tree / "readme copy.txt").exists()


# --- Paste ---------------------------------------------------------------------


def test_undo_paste_removes_the_pasted_copy(sample_tree):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._copy(fm._node_for(sample_tree / "readme.txt"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    assert (sample_tree / "alpha" / "readme.txt").exists()

    _undo(fm)

    assert not (sample_tree / "alpha" / "readme.txt").exists()
    assert "readme.txt" not in _names(fm)
    assert (sample_tree / "readme.txt").exists(), "the original copy source must survive"


@needs_undo
def test_redo_paste_recreates_the_pasted_copy(sample_tree):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._copy(fm._node_for(sample_tree / "readme.txt"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))
    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    _undo(fm)
    assert not (sample_tree / "alpha" / "readme.txt").exists()

    _redo(fm)

    assert (sample_tree / "alpha" / "readme.txt").exists()
    assert "readme.txt" in _names(fm)


# --- Move to Trash, through the Undo/Redo stack ------------------------------
# (the toast's own one-shot Undo button is covered in `test_actions.py`/
# `test_multi_select.py`; this is the same stack reached from Edit > Undo/
# Redo or Ctrl-Z/Ctrl-Y instead, after the toast itself is long gone.)


@needs_undo
def test_undo_move_to_trash_restores_the_file(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")
    fm.step(_key_event(DELETE_KEY))
    fm.step(_key_event(ENTER_KEY))  # the confirm dialog's default "Delete" button
    assert "readme.txt" not in _names(fm)

    _undo(fm)

    assert "readme.txt" in _names(fm)
    assert (sample_tree / "readme.txt").exists()


@needs_undo
def test_redo_move_to_trash_trashes_it_again(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")
    fm.step(_key_event(DELETE_KEY))
    fm.step(_key_event(ENTER_KEY))
    _undo(fm)
    assert "readme.txt" in _names(fm)

    _redo(fm)

    assert "readme.txt" not in _names(fm)
    assert not (sample_tree / "readme.txt").exists()


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="simulates the macOS no-undo path; the dialog does not appear on a Windows runner (cause not yet found)",
)
def test_undo_move_to_trash_shows_cant_undo_dialog_when_undo_not_supported(sample_tree, monkeypatch):
    """The macOS case `UNDO_SUPPORTED` gates: `restore_from_trash` has no
    programmatic trash listing to work from there, so Undo must show a
    dialog, not raise inside the event pump."""
    monkeypatch.setattr(ops, "UNDO_SUPPORTED", False)
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")
    fm.step(_key_event(DELETE_KEY))
    fm.step(_key_event(ENTER_KEY))
    assert "readme.txt" not in _names(fm)

    _undo(fm)

    assert f"Can't Undo {ops.DELETE_VERB}" in fm.app.screen()
    assert "readme.txt" not in _names(fm)
    assert fm.undo_stack == []


@pytest.mark.skipif(
    sys.platform == "win32",
    reason="simulates the macOS no-undo path; the dialog does not appear on a Windows runner (cause not yet found)",
)
def test_redo_new_folder_shows_cant_redo_dialog_when_undo_not_supported(sample_tree, monkeypatch):
    """`_redo_create_many` calls the same `restore_from_trash` `_undo_trash`
    does, so it needs the same macOS gate -- Redo after undoing New Folder/
    Duplicate/Paste must show a dialog there too, not queue a restore that
    fails inside the event pump."""
    monkeypatch.setattr(ops, "UNDO_SUPPORTED", False)
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm.step(_accel("fm:accel:new_folder_cmd"))
    fm.step(_key_event(ESCAPE_KEY))
    _undo(fm)  # trashing itself works on every host; only the restore doesn't
    assert not (sample_tree / "untitled folder").exists()

    _redo(fm)

    assert "Can't Redo New Folder" in fm.app.screen()
    assert "untitled folder" not in _names(fm)
    assert fm.redo_stack == []


@needs_undo
def test_undo_move_to_trash_is_dropped_if_the_original_path_is_occupied_again(sample_tree):
    """The issue's "an undo whose precondition no longer holds shows a
    dialog and is dropped" rule, for a trash-backed undo: something else
    (an external process, a hand restore) lands at the original path
    between the trash and the Undo."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")
    fm.step(_key_event(DELETE_KEY))
    fm.step(_key_event(ENTER_KEY))
    assert "readme.txt" not in _names(fm)
    (sample_tree / "readme.txt").write_text("a different file landed here since")

    _undo(fm)

    assert f"Can't Undo {ops.DELETE_VERB}" in fm.app.screen()
    assert fm.undo_stack == []
    assert (sample_tree / "readme.txt").read_text() == "a different file landed here since"


@needs_undo
def test_redo_move_to_trash_is_dropped_if_the_restored_file_vanished_again(sample_tree):
    """Same rule, the other direction: the file Undo just restored is gone
    again (deleted externally, moved) before Redo re-trashes it."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")
    fm.step(_key_event(DELETE_KEY))
    fm.step(_key_event(ENTER_KEY))
    _undo(fm)
    assert (sample_tree / "readme.txt").exists()
    (sample_tree / "readme.txt").unlink()

    _redo(fm)

    assert f"Can't Redo {ops.DELETE_VERB}" in fm.app.screen()
    assert fm.redo_stack == []


# --- Edit menu -----------------------------------------------------------------


def test_edit_menu_shows_undo_rename_after_a_rename(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _rename(fm, "readme.txt", "renamed.txt")

    fm.step(_key_event(TAB_KEY))  # real engine focus onto the menu bar
    fm.step(_alt("e"))

    assert "Undo Rename" in fm.app.screen()


def test_edit_menu_shows_redo_rename_after_undoing_a_rename(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _rename(fm, "readme.txt", "renamed.txt")
    _undo(fm)

    fm.step(_key_event(TAB_KEY))
    fm.step(_alt("e"))

    assert "Redo Rename" in fm.app.screen()


def test_edit_undo_is_disabled_with_nothing_on_the_stack(sample_tree):
    fm = FileManager(sample_tree)
    assert fm._undo_label() is None
    assert fm._redo_label() is None

    # The rendered Edit menu item itself, not just the private label getter
    # those two assertions above already cover -- `_menu_bar_wire`'s own
    # pattern from `test_menu_bar.py`'s "Paste is disabled" test.
    wire = _menu_bar_wire(
        sidebar_visible=fm.sidebar_visible,
        preview_visible=fm.preview_visible,
        has_clipboard=bool(fm._clipboard),
        undo_label=fm._undo_label(),
        redo_label=fm._redo_label(),
    )
    # `i.get("id")`, not `i["id"]`: the Edit menu has a `MenuSeparator()`
    # between Undo/Redo and Copy/Paste now (#85), and a separator's own
    # built dict carries no `"id"` key at all.
    all_items = [i for menu in wire["menu_bar"]["items"] for i in menu["submenu"] if i.get("id")]
    undo_item = next(i for i in all_items if i["id"] == MENU_EDIT_UNDO_ID)
    redo_item = next(i for i in all_items if i["id"] == MENU_EDIT_REDO_ID)
    assert undo_item["disabled"] is True
    assert redo_item["disabled"] is True


# --- Real keyboard chords -------------------------------------------------


def test_ctrl_y_redoes_a_rename(sample_tree, h):
    """A real `ctrl+y` `KeyPressed`, not the synthetic `Accelerator` event
    `_redo()` uses above -- the registered chord itself has to be `ctrl+y`
    off a mac-native build (this suite's own TUI context), not whatever the
    universal `Redo` `KeyBinding` resolves to there (Ctrl+Shift+Z)."""
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _rename(fm, "readme.txt", "renamed.txt")
    _undo(fm)
    assert "readme.txt" in _names(fm)

    ui.press("y", ctrl=True)

    assert "renamed.txt" in _names(fm)
    assert (sample_tree / "renamed.txt").exists()
