"""#209 black-box coverage: the non-modal Get Info/Properties panel docked
in the preview column, replacing the old modal `message_dialog` Get Info
(the dialog-shaped tests in `test_file_ops.py`/`test_multi_select.py`/
`test_color_tags.py` already pin down the exact Kind/Size/Modified/
Created/Permissions/Tag vocabulary this panel keeps -- this file covers
what's new: the panel stays open and follows the selection with no dialog
focus to steal, a close control, and the wrapped Where/rwx-with-owner-
group formatting the old dialog's single cut-off line and `filemode`
string didn't have."""

import os
import sys
from pathlib import Path

import pytest

from conftest import click as _click
from conftest import find_row as _find_row
from conftest import settle_tasks

from quadrafiles import FileManager
from quadrafiles.app import DOWN_KEY, ENTER_KEY, _key_event
from quadrafiles.views import info

BACKSPACE_KEY = {"Named": "Backspace"}


def _accel(accel_id: str) -> dict:
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _type(fm: FileManager, text: str) -> None:
    for ch in text:
        fm.step(_key_event({"Char": ch}))


def _backspace(fm: FileManager, times: int) -> None:
    for _ in range(times):
        fm.step(_key_event(BACKSPACE_KEY))


def test_get_info_panel_follows_the_selection_without_stealing_focus(sample_tree):
    """Up/Down keeps moving the grid's own selection while the panel is
    open (`fm.table_focus` never drops), and the panel's own content moves
    with it -- `alpha` has one 5-byte child (`notes.txt`), `beta` none, so
    the recursive Size total (#210) is the signal that the panel re-read
    the selection rather than caching whichever node was selected when it
    opened."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))  # -> alpha
    assert fm.selected_file.name == "alpha"

    fm.step(_accel("fm:accel:get_info_cmd"))
    assert fm.info_panel_open
    assert "Calculating" in fm.app.screen()
    settle_tasks(fm)
    assert "Size: 5 B" in fm.app.screen()

    fm.step(_key_event(DOWN_KEY))  # -> beta, panel should follow
    assert fm.selected_file.name == "beta"
    assert fm.table_focus, "Down must still move the grid, not get swallowed by the panel"
    assert fm.info_panel_open, "the panel stays open across a selection change"
    settle_tasks(fm)
    assert "Size: 0 B" in fm.app.screen()


def test_get_info_panel_recursive_size_includes_grandchildren(tmp_path):
    """A folder's Size field is a recursive byte total (#210), not the
    direct-children count the old modal dialog (and #209's first cut of
    this panel) showed: `folder` has one direct file (100 bytes) and one
    subfolder holding a grandchild file (250 bytes) -- the 350-byte total
    only shows up once the grandchild is walked into it too."""
    (tmp_path / "folder").mkdir()
    (tmp_path / "folder" / "child.txt").write_text("a" * 100)
    (tmp_path / "folder" / "sub").mkdir()
    (tmp_path / "folder" / "sub" / "grandchild.txt").write_text("b" * 250)
    fm = FileManager(tmp_path, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))  # -> folder
    assert fm.selected_file.name == "folder"

    fm.step(_accel("fm:accel:get_info_cmd"))
    assert "Calculating" in fm.app.screen()

    settle_tasks(fm)

    assert "Size: 350 B" in fm.app.screen()


def test_moving_the_selection_off_a_folder_cancels_its_own_size_walk(sample_tree):
    """Only one recursive size walk ever runs at a time (#210 review):
    asking `fm._folder_size_text` about a different folder than whichever
    one's own walk is still running must cancel that older walk rather
    than leaving it to keep occupying a worker thread on the same task
    engine Paste/Duplicate/Trash batches share."""
    fm = FileManager(sample_tree, width=120, height=30)
    alpha = fm._node_for(sample_tree / "alpha")
    beta = fm._node_for(sample_tree / "beta")

    fm._folder_size_text(alpha, alpha.path.stat().st_mtime_ns)
    alpha_task = fm._size_tasks[str(alpha.path)]
    assert not alpha_task.cancel.is_set()

    fm._folder_size_text(beta, beta.path.stat().st_mtime_ns)

    assert alpha_task.cancel.is_set(), "selecting a different folder must cancel the old one's walk"
    settle_tasks(fm)


def test_a_cancelled_size_walk_is_never_cached(sample_tree):
    """`_start_folder_size_task`'s own `on_done` must not cache a
    cancelled walk's partial total -- the next look at the same path
    should start over, same as a folder never sized this session at
    all."""
    fm = FileManager(sample_tree, width=120, height=30)
    alpha = fm._node_for(sample_tree / "alpha")
    mtime_ns = alpha.path.stat().st_mtime_ns

    fm._folder_size_text(alpha, mtime_ns)
    task = fm._size_tasks[str(alpha.path)]
    task.cancel.set()
    settle_tasks(fm)

    assert str(alpha.path) not in fm._size_cache


def test_get_info_panels_close_control_closes_it(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_accel("fm:accel:get_info_cmd"))
    assert fm.info_panel_open

    x, y = _find_row(fm, "×")
    _click(fm, x, y)

    assert not fm.info_panel_open
    assert "Kind:" not in fm.app.screen()


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX owner/mode (pwd, rw-r-----)")
def test_get_info_panel_shows_permissions_as_rwx_with_owner_and_group(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    os.chmod(sample_tree / "readme.txt", 0o640)
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    ui.find(role="tree_table_controller").row("readme.txt").click()

    fm.step(_accel("fm:accel:get_info_cmd"))

    screen = fm.app.screen()
    import pwd

    owner = pwd.getpwuid(os.getuid()).pw_name
    assert "Permissions: rw-r-----" in screen
    assert owner in screen
    # The old modal dialog's own `filemode()` kept a leading file-type
    # character ("-rw-r-----"); the panel drops it per the issue's own
    # "Permissions as rwx" wording.
    assert "Permissions: -" not in screen


def test_get_info_panel_wraps_a_long_where_instead_of_cutting_it_off(tmp_path):
    long_name = "a" * 80
    root = tmp_path / long_name
    root.mkdir()
    (root / "readme.txt").write_text("hello")
    fm = FileManager(root, width=100, height=30)
    fm.step(_key_event(DOWN_KEY))

    fm.step(_accel("fm:accel:get_info_cmd"))

    screen = fm.app.screen()
    assert "Where:" in screen
    # The wrapped continuation line is indented under the path, not the
    # label -- `info._where_lines`'s own doc -- so it never repeats "Where:".
    assert screen.count("Where:") == 1
    assert long_name[:20] in screen


def test_where_lines_wraps_with_an_indented_continuation():
    lines = info._where_lines(Path("/a/very/long/path/that/wont/fit"), width=20)
    assert len(lines) > 1
    assert lines[0].startswith("Where: ")
    for line in lines[1:]:
        assert line.startswith(" " * len("Where: "))


def test_get_info_panel_is_titled_properties_off_macos(sample_tree, monkeypatch):
    monkeypatch.setattr(info.sys, "platform", "linux")
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))

    fm.step(_accel("fm:accel:get_info_cmd"))

    assert "Properties" in fm.app.screen()


def test_get_info_panel_is_titled_info_on_macos(sample_tree, monkeypatch):
    monkeypatch.setattr(info.sys, "platform", "darwin")
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))

    fm.step(_accel("fm:accel:get_info_cmd"))

    assert "Info" in fm.app.screen()


# --- #211: editable Name/Extension, Locked checkbox -----------------------


def test_get_info_panel_shows_a_name_and_extension_row(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))  # alpha, beta, readme.txt
    assert fm.selected_file.name == "readme.txt"

    fm.step(_accel("fm:accel:get_info_cmd"))

    assert "Name: readme" in fm.app.screen()
    assert "Extension: txt" in fm.app.screen()


def test_get_info_panel_folder_has_a_name_row_but_no_extension_row(sample_tree):
    """A folder's whole name is its Name, with nothing to split an
    Extension out of (`ops._name_stem_suffix`'s own "directories have no
    extension" rule) -- so unlike a file, its row in the panel has no
    "Extension:" segment at all."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))  # alpha
    assert fm.selected_file.name == "alpha"

    fm.step(_accel("fm:accel:get_info_cmd"))

    assert "Name: alpha" in fm.app.screen()
    assert "Extension:" not in fm.app.screen()


def test_get_info_panel_name_row_renames_the_stem_and_keeps_the_extension(sample_tree):
    """Clicking "Name: readme" opens the exact same inline rename box F2
    does (`fm.edit_mode == "rename"`), seeded with just the stem -- typing
    a new stem and Enter renames the file on disk through the existing
    rename flow, with the extension spliced back on untouched."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))  # readme.txt
    fm.step(_accel("fm:accel:get_info_cmd"))

    x, y = _find_row(fm, "Name: readme")
    _click(fm, x, y)
    assert fm.edit_mode == "rename"
    assert fm.edit_text == "readme"
    assert "Rename: readme" in fm.app.screen()

    _backspace(fm, len("readme"))
    _type(fm, "notes")
    fm.step(_key_event(ENTER_KEY))

    assert fm.edit_mode is None
    assert not (sample_tree / "readme.txt").exists()
    assert (sample_tree / "notes.txt").exists()
    assert (sample_tree / "notes.txt").read_text() == "hello"


def test_get_info_panel_extension_row_renames_the_extension_and_keeps_the_stem(sample_tree):
    """Clicking "Extension: txt" seeds the same rename box with just the
    extension (no leading "."), and Enter renames the file through the
    existing rename flow with the stem untouched."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))  # readme.txt
    fm.step(_accel("fm:accel:get_info_cmd"))

    x, y = _find_row(fm, "Extension: txt")
    _click(fm, x, y)
    assert fm.edit_mode == "rename"
    assert fm.edit_text == "txt"

    _backspace(fm, len("txt"))
    _type(fm, "md")
    fm.step(_key_event(ENTER_KEY))

    assert fm.edit_mode is None
    assert not (sample_tree / "readme.txt").exists()
    assert (sample_tree / "readme.md").exists()
    assert (sample_tree / "readme.md").read_text() == "hello"


def test_get_info_panel_name_row_clearing_the_extension_drops_it(sample_tree):
    """Committing the Extension field empty removes the extension
    entirely (no trailing "."), the same "no extension" shape a folder's
    own Name/Extension split already has."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))  # readme.txt
    fm.step(_accel("fm:accel:get_info_cmd"))

    x, y = _find_row(fm, "Extension: txt")
    _click(fm, x, y)
    _backspace(fm, len("txt"))
    fm.step(_key_event(ENTER_KEY))

    assert (sample_tree / "readme").exists()
    assert not (sample_tree / "readme.txt").exists()


def test_get_info_panel_shows_an_unchecked_locked_row(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_accel("fm:accel:get_info_cmd"))

    assert "[ ] Locked" in fm.app.screen()


def test_get_info_panel_locked_checkbox_is_a_no_op_on_a_platform_with_neither_mechanism(
    sample_tree, monkeypatch
):
    """Linux has neither `chflags` nor `FILE_ATTRIBUTE_READONLY` -- the
    issue's own "does nothing on other platforms" rule -- so clicking the
    checkbox here must not crash, must not touch the file, and must leave
    the row showing unchecked on the next render. The macOS/BSD `chflags`
    and Windows `FILE_ATTRIBUTE_READONLY` branches are native OS effects
    this repo's own testing policy verifies manually, not headlessly
    (`CLAUDE.md`'s "Native-backend behavior" rule)."""
    monkeypatch.setattr(info.ops.sys, "platform", "linux")
    monkeypatch.delattr(info.ops.os, "chflags", raising=False)
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_accel("fm:accel:get_info_cmd"))

    x, y = _find_row(fm, "Locked")
    _click(fm, x, y)

    assert "not supported on this platform" in fm.message
    assert "[ ] Locked" in fm.app.screen()
