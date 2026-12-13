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
import pwd
from pathlib import Path

from conftest import click as _click
from conftest import find_row as _find_row

from quadrafiles import FileManager
from quadrafiles.app import DOWN_KEY, _key_event
from quadrafiles.views import info


def _accel(accel_id: str) -> dict:
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def test_get_info_panel_follows_the_selection_without_stealing_focus(sample_tree):
    """Up/Down keeps moving the grid's own selection while the panel is
    open (`fm.table_focus` never drops), and the panel's own content moves
    with it -- `alpha` has one child, `beta` none, so the Contains: count
    is the signal that the panel re-read the selection rather than caching
    whichever node was selected when it opened."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))  # -> alpha
    assert fm.selected_file.name == "alpha"

    fm.step(_accel("fm:accel:get_info_cmd"))
    assert fm.info_panel_open
    assert "Contains: 1 items" in fm.app.screen()

    fm.step(_key_event(DOWN_KEY))  # -> beta, panel should follow
    assert fm.selected_file.name == "beta"
    assert fm.table_focus, "Down must still move the grid, not get swallowed by the panel"
    assert fm.info_panel_open, "the panel stays open across a selection change"
    assert "Contains: 0 items" in fm.app.screen()


def test_get_info_panels_close_control_closes_it(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_accel("fm:accel:get_info_cmd"))
    assert fm.info_panel_open

    x, y = _find_row(fm, "×")
    _click(fm, x, y)

    assert not fm.info_panel_open
    assert "Kind:" not in fm.app.screen()


def test_get_info_panel_shows_permissions_as_rwx_with_owner_and_group(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    os.chmod(sample_tree / "readme.txt", 0o640)
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    ui.find(role="tree_table_controller").row("readme.txt").click()

    fm.step(_accel("fm:accel:get_info_cmd"))

    screen = fm.app.screen()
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
