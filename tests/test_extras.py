"""#100 black-box tests: Compress, Make Alias, Show Package Contents, and
macOS-style packages ("Enter opens the app" instead of navigating in) --
all driven headlessly through `FileManager.step` (push-and-dispatch plus
the deferred-action drain, same as the rest of this suite; see
`conftest.py`'s module doc). "New Document ▸" (the other half of the
issue) has no coverage here yet -- it only has `~/Templates`, a real
per-account folder this suite has no story for faking without touching
the test host's own home directory."""

from __future__ import annotations

import sys
import zipfile

import pytest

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


def test_compress_does_not_clobber_a_stale_file_not_in_the_model(sample_tree, h):
    """A file that lands on disk *after* the model was last loaded (a
    stale listing the watcher hasn't picked up yet, or an entry hidden by
    `.hidden`/dotfile rules) is invisible to `_unique_sibling_name`'s own
    in-memory check. Compress must still not clobber it -- it has to claim
    the name on the real filesystem (`fs._claim_unique_sibling_path`), not
    just the model."""
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    # Written after the model's own listing was already loaded above --
    # `parent.children` has no idea this exists.
    stale = sample_tree / "alpha.zip"
    stale.write_bytes(b"not a zip, just here first")
    _select(ui, "alpha")

    fm.step(_key_event(MENU_KEY))
    fm.step({"ContextMenuItemActivated": "compress"})
    settle_tasks(fm)

    assert stale.read_bytes() == b"not a zip, just here first"
    numbered = sample_tree / "alpha 2.zip"
    assert numbered.exists()
    with zipfile.ZipFile(numbered) as zf:
        assert "alpha/notes.txt" in zf.namelist()
    assert "alpha 2.zip" in _names(fm)
    assert fm.selected_file is not None and fm.selected_file.name == "alpha 2.zip"


def test_compress_twice_before_settling_claims_distinct_archives(sample_tree, h):
    """Running Compress twice on the same folder before the first job
    finishes (two overlapping `_run_compress_batch` jobs, both starting
    from the same "alpha.zip" guess) must not have both jobs pick the
    same name -- that would mean two `ZipFile` writers truncating and
    writing the same path at once. Each job claims its own name
    atomically on disk instead."""
    fm = FileManager(sample_tree)
    h(fm)
    _open_root_tab(fm)
    alpha = next(c for c in fm.open[fm.active_tab].children if c.name == "alpha")

    # Two in-flight jobs, neither one's archive is in the model yet.
    fm._compress(alpha)
    fm._compress(alpha)
    settle_tasks(fm)
    settle_tasks(fm)

    first = sample_tree / "alpha.zip"
    second = sample_tree / "alpha 2.zip"
    assert first.exists()
    assert second.exists()
    with zipfile.ZipFile(first) as zf:
        assert "alpha/notes.txt" in zf.namelist()
    with zipfile.ZipFile(second) as zf:
        assert "alpha/notes.txt" in zf.namelist()
    names = _names(fm)
    assert "alpha.zip" in names
    assert "alpha 2.zip" in names


# --- Make Alias ---------------------------------------------------------


@pytest.mark.skipif(sys.platform == "win32", reason="Make Alias is deliberately unsupported on Windows (no .lnk story yet)")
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
