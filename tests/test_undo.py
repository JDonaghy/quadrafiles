"""#78 black-box tests: a general Undo/Redo stack covering Rename, New
Folder, Duplicate, Paste and Move to Trash, plus the Edit menu's own
"Undo <name>"/"Redo <name>" text -- all driven headlessly through
`FileManager.step` (push-and-dispatch plus the deferred-action drain, same
as the rest of this suite; see `conftest.py`'s module doc). Trash-undo's
own existing coverage (the toast, a multi-row trash) lives in
`test_actions.py`/`test_multi_select.py`; this file is the rest of the
table the issue adds."""

from conftest import activate_child as _activate_child

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event

F2_KEY = {"Named": {"F": 2}}
BACKSPACE_KEY = {"Named": "Backspace"}
ESCAPE_KEY = {"Named": "Escape"}
TAB_KEY = {"Named": "Tab"}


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


def test_redo_new_folder_restores_it_from_the_trash(sample_tree):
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


# --- Paste ---------------------------------------------------------------------


def test_undo_paste_removes_the_pasted_copy(sample_tree):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    fm._copy(fm._node_for(sample_tree / "readme.txt"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_accel("fm:accel:paste_cmd"))
    assert (sample_tree / "alpha" / "readme.txt").exists()

    _undo(fm)

    assert not (sample_tree / "alpha" / "readme.txt").exists()
    assert "readme.txt" not in _names(fm)
    assert (sample_tree / "readme.txt").exists(), "the original copy source must survive"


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
