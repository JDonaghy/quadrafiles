"""#75 black-box + unit coverage: the Show Hidden Files / Show Filename
Extensions toggles (`Model.show_hidden`/`show_extensions`), the Alt-.
keymap chord that drives the former, the hidden-rename warning, and the
Windows/macOS attribute rule `fs._is_hidden_by_attributes` reads off a
`stat_result`.

Driven headlessly through `FileManager.step`/`fm.app.screen()`, same as
the rest of this suite -- see `conftest.py`'s module doc."""

from pathlib import Path

import pytest
from conftest import activate_child as _activate_file
from conftest import find_row as _find_row

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event
from quadrafiles.fs import (
    _FILE_ATTRIBUTE_HIDDEN,
    _FILE_ATTRIBUTE_SYSTEM,
    _UF_HIDDEN,
    _is_hidden_by_attributes,
)

ESCAPE_KEY = {"Named": "Escape"}
BACKSPACE_KEY = {"Named": "Backspace"}
F2_KEY = {"Named": {"F": 2}}


class _FakeStat:
    """A `stat_result`-shaped object carrying only the attribute under
    test -- `_is_hidden_by_attributes` reads both `st_file_attributes`/
    `st_flags` with `getattr(..., 0)`, so an attribute left unset here
    reads exactly like a real stat on a host where it doesn't exist at
    all (a plain Linux `os.stat()` has neither), with no need for a real
    Windows/macOS host to exercise either rule."""

    def __init__(self, *, st_file_attributes: int | None = None, st_flags: int | None = None) -> None:
        if st_file_attributes is not None:
            self.st_file_attributes = st_file_attributes
        if st_flags is not None:
            self.st_flags = st_flags


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers (same shape `test_keymap.py`'s own `_accel`
    helper builds)."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _toggle_show_hidden(fm: FileManager) -> None:
    fm.step(_accel("fm:accel:show_hidden"))


def _type(fm: FileManager, text: str) -> None:
    for ch in text:
        fm.step(_key_event({"Char": ch}))


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


# --- unit: the Windows/macOS attribute rule --------------------------------


def test_windows_hidden_attribute_bit_is_recognized():
    assert _is_hidden_by_attributes(_FakeStat(st_file_attributes=_FILE_ATTRIBUTE_HIDDEN))


def test_windows_system_attribute_bit_is_recognized():
    assert _is_hidden_by_attributes(_FakeStat(st_file_attributes=_FILE_ATTRIBUTE_SYSTEM))


def test_windows_attribute_with_neither_hidden_nor_system_bit_is_not_hidden():
    archive_only = 0x20
    assert not _is_hidden_by_attributes(_FakeStat(st_file_attributes=archive_only))


def test_macos_uf_hidden_flag_is_recognized():
    assert _is_hidden_by_attributes(_FakeStat(st_flags=_UF_HIDDEN))


def test_a_stat_with_neither_attribute_present_is_not_hidden():
    # A plain POSIX `stat_result` (any Linux host) has neither attribute
    # at all -- `getattr(..., 0)` must read that as "no bits set", not
    # raise `AttributeError`.
    assert not _is_hidden_by_attributes(_FakeStat())


# --- black-box: the show-hidden toggle -------------------------------------


@pytest.fixture
def dotfile_tree(tmp_path: Path) -> Path:
    """A root with one ordinary file and one dotfile directory."""
    (tmp_path / "readme.txt").write_text("hello")
    (tmp_path / ".config").mkdir()
    return tmp_path


def test_dotfile_absent_by_default(dotfile_tree):
    fm = FileManager(dotfile_tree, width=120, height=30)
    assert ".config" not in fm.app.screen()


def test_alt_dot_shows_hidden_entries_dimmed_then_hides_them_again(dotfile_tree):
    fm = FileManager(dotfile_tree, width=120, height=30)

    _toggle_show_hidden(fm)

    assert fm.show_hidden is True
    assert ".config" in fm.app.screen()
    hidden_x, hidden_y = _find_row(fm, ".config")
    plain_x, plain_y = _find_row(fm, "readme.txt")
    hidden_fg, _bg = fm.app.qui.cell_colors(int(hidden_x), int(hidden_y))
    plain_fg, _bg = fm.app.qui.cell_colors(int(plain_x), int(plain_y))
    assert hidden_fg != plain_fg, "a shown hidden row paints the same foreground as an ordinary one"

    _toggle_show_hidden(fm)

    assert fm.show_hidden is False
    assert ".config" not in fm.app.screen()


# --- black-box: renaming to a dotfile warns instead of refusing -----------


def test_renaming_to_a_dotfile_warns_then_renames_on_confirm(dotfile_tree, h):
    fm = FileManager(dotfile_tree, width=120, height=30)
    ui = h(fm)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    for _ in range(len("readme.txt")):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, ".readme")
    fm.step(_key_event({"Named": "Enter"}))

    # The warning dialog is up; the rename hasn't happened yet.
    assert fm.edit_mode == "rename"
    assert (dotfile_tree / "readme.txt").exists()
    assert "will be hidden" in fm.app.screen()

    # A real click, not a direct `_on_dialog_resolved` call: only the
    # engine's own click handling actually removes the dialog overlay, the
    # same way a real button press would for any other backend.
    ui.click_text('Use "."')

    assert fm.edit_mode is None
    assert not (dotfile_tree / "readme.txt").exists()
    assert (dotfile_tree / ".readme").exists()
    # Show Hidden Files is still off -- the renamed entry must drop out of
    # the listing along with it, not linger at full brightness until a
    # manual refresh. Scoped to the grid's own *painted rows*, not its
    # whole descriptor or the whole screen: the status bar's own "renamed
    # to .readme" message legitimately names it too, and `selected_id`/
    # `selected_ids` (the list view's own `TreeTableController`, #175)
    # would too -- `.text` walks every string-bearing list field in the
    # wire descriptor, selection ids included, not just what's actually
    # drawn (`quadraui.testing`'s own `_collect_text`).
    assert fm.show_hidden is False
    assert ui.find(role="tree_table_controller").row_texts == ["(empty folder)"]


def test_renaming_a_hidden_entry_to_a_visible_name_un_dims_it(dotfile_tree):
    fm = FileManager(dotfile_tree, width=120, height=30)
    _open_root_tab(fm)
    _toggle_show_hidden(fm)
    assert fm.show_hidden is True

    # Directories sort first, so ".config" is row 0 with Show Hidden on.
    node = fm._visible_children(fm.open[0])[0]
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": fm._row_id(node)}}]})
    fm.step(_key_event(F2_KEY))
    for _ in range(len(".config")):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, "config")
    fm.step(_key_event({"Named": "Enter"}))

    assert fm.edit_mode is None
    assert (dotfile_tree / "config").is_dir()
    assert "config" in fm.app.screen()
    config_x, config_y = _find_row(fm, "config")
    plain_x, plain_y = _find_row(fm, "readme.txt")
    config_fg, _bg = fm.app.qui.cell_colors(int(config_x), int(config_y))
    plain_fg, _bg = fm.app.qui.cell_colors(int(plain_x), int(plain_y))
    assert config_fg == plain_fg, "renamed-out-of-hidden row still paints dimmed"


# --- black-box: the show-extensions toggle ---------------------------------


@pytest.fixture
def extensions_tree(tmp_path: Path) -> Path:
    (tmp_path / "report.txt").write_text("report")
    return tmp_path


def test_show_extensions_off_hides_the_extension(extensions_tree):
    fm = FileManager(extensions_tree, width=120, height=30)
    assert "report.txt" in fm.app.screen()

    fm.show_extensions = False

    assert "report.txt" not in fm.app.screen()
    assert "report" in fm.app.screen()


def test_show_extensions_off_keeps_the_extension_on_a_real_collision(tmp_path):
    (tmp_path / "report.txt").write_text("a")
    (tmp_path / "report.md").write_text("b")
    fm = FileManager(tmp_path, width=120, height=30)

    fm.show_extensions = False

    # Hiding both stems would make "report.txt" and "report.md" paint
    # identically -- both keep their extension instead.
    assert "report.txt" in fm.app.screen()
    assert "report.md" in fm.app.screen()
