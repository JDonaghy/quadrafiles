"""#100 black-box tests: Compress, Make Alias, Show Package Contents, and
macOS-style packages ("Enter opens the app" instead of navigating in) --
all driven headlessly through `FileManager.step` (push-and-dispatch plus
the deferred-action drain, same as the rest of this suite; see
`conftest.py`'s module doc). "New Document ▸" (the other half of the
issue) has no coverage here yet -- it only has `~/Templates`, a real
per-account folder this suite has no story for faking without touching
the test host's own home directory."""

from __future__ import annotations

import zipfile

from conftest import activate_child as _activate_child
from conftest import settle_tasks

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, MENU_KEY, _key_event

MENU_ACCEL = {"shift": False, "ctrl": False, "alt": False, "cmd": False}


def _accel(accel_id: str) -> dict:
    return {"Accelerator": [accel_id, MENU_ACCEL]}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _select(ui, name: str) -> None:
    ui.find(role="tree_table_controller").row(name).click()


def _names(fm: FileManager) -> list[str]:
    return sorted(c.name for c in (fm.open[fm.active_tab].children or []))


# --- Compress ---------------------------------------------------------


def test_compress_a_folder_creates_a_zip_containing_its_files_and_selects_it(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "alpha")

    fm.step(_key_event(MENU_KEY))
    fm.step({"ContextMenuItemActivated": "compress"})
    settle_tasks(fm)

    zip_path = sample_tree / "alpha.zip"
    assert zip_path.exists()
    with zipfile.ZipFile(zip_path) as zf:
        assert "alpha/notes.txt" in zf.namelist()
    assert "alpha.zip" in _names(fm)
    assert fm.selected_file is not None and fm.selected_file.name == "alpha.zip"
    assert "compressed as alpha.zip" in fm.message


def test_compress_a_file_numbers_on_a_name_collision(sample_tree, h):
    (sample_tree / "readme.zip").write_text("already here")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_key_event(MENU_KEY))
    fm.step({"ContextMenuItemActivated": "compress"})
    settle_tasks(fm)

    assert (sample_tree / "readme 2.zip").exists()
    with zipfile.ZipFile(sample_tree / "readme 2.zip") as zf:
        assert "readme.txt" in zf.namelist()


# --- Make Alias ---------------------------------------------------------


def test_make_alias_creates_a_symlink_named_name_alias(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_key_event(MENU_KEY))
    fm.step({"ContextMenuItemActivated": "make_alias"})

    alias_path = sample_tree / "readme.txt alias"
    assert alias_path.is_symlink()
    assert alias_path.resolve() == (sample_tree / "readme.txt").resolve()
    assert "readme.txt alias" in _names(fm)
    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt alias"


# --- macOS-style packages (#100) -----------------------------------------


def _make_bundle(sample_tree) -> None:
    bundle = sample_tree / "MyApp.app"
    (bundle / "Contents").mkdir(parents=True)
    (bundle / "Contents" / "Info.plist").write_text("<plist/>")


def test_enter_on_a_package_calls_open_path_instead_of_navigating_in(sample_tree, h):
    _make_bundle(sample_tree)
    fm = FileManager(sample_tree)
    h(fm)
    _open_root_tab(fm)
    cursor_before = fm.cursor

    _activate_child(fm, "MyApp.app")

    assert fm.actions.opened == [str(sample_tree / "MyApp.app")]
    assert fm.cursor is cursor_before, "a package must act like a file, not navigate into it"


def test_show_package_contents_navigates_inside_the_bundle(sample_tree, h):
    _make_bundle(sample_tree)
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "MyApp.app")

    fm.step(_key_event(MENU_KEY))
    fm.step({"ContextMenuItemActivated": "show_package_contents"})

    assert fm.cursor.path == sample_tree / "MyApp.app"
    assert "Contents" in _names(fm)
