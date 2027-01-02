"""The list view in a folder with more entries than one loaded window, and
its scrollbar.

The list view's `TreeTable` loads a window of rows and only scrolls, or
moves its cursor, over what is loaded -- it asks for more only after the
scroll has passed the loaded edge, which it can't do by itself. So before
`views.details._grow_window`, a folder of more than ~100 entries stopped
dead at row 100 for the wheel and the arrow keys alike, and there was no
scrollbar to show it."""

import pytest

from quadrafiles import FileManager
from quadrafiles.app import _key_event

DOWN = {"Named": "Down"}
N_FILES = 320


@pytest.fixture
def many_files(tmp_path):
    for i in range(N_FILES):
        (tmp_path / f"file_{i:04d}.txt").write_text("")
    return tmp_path


def _rows(fm) -> list[str]:
    return [line for line in fm.app.screen().splitlines() if "file_" in line]


def test_arrow_keys_reach_the_last_file_of_a_folder_bigger_than_one_window(many_files):
    fm = FileManager(many_files)
    fm.app.step()
    for _ in range(N_FILES + 20):
        fm.step(_key_event(DOWN))
    assert fm.selected_file is not None
    assert fm.selected_file.name == f"file_{N_FILES - 1:04d}.txt"
    assert any(f"file_{N_FILES - 1:04d}" in row for row in _rows(fm))


def test_the_mouse_wheel_scrolls_past_the_first_window(many_files):
    fm = FileManager(many_files)
    fm.app.step()
    for _ in range(N_FILES):
        fm.step({"Scroll": {"delta": {"x": 0.0, "y": -1.0}, "position": {"x": 60.0, "y": 10.0}}})
    assert any(f"file_{N_FILES - 1:04d}" in row for row in _rows(fm))


def test_the_list_view_has_a_scrollbar_when_the_folder_overflows(many_files):
    fm = FileManager(many_files)
    fm.app.step()
    rows = [row.rstrip() for row in _rows(fm)]
    assert rows and all(row[-2] in "█░" for row in rows)
