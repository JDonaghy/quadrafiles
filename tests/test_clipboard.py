"""Black-box coverage for Cut/Move: the in-app clipboard's own Cut mode
(`Model.clipboard_cut`, `ops._OpsMixin._cut`/`_cut_many`/`_move_one`), and
the dimmed-row rendering a pending Cut puts on `views.details`'s own
`cut_paths` until it's pasted. Driven headlessly through `FileManager.step`,
same as the rest of this suite -- see `conftest.py`'s module doc."""

from conftest import find_row as _find_row
from conftest import settle_tasks

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event

ESCAPE_KEY = {"Named": "Escape"}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _select(ui, name: str) -> None:
    ui.find(role="tree_table_controller").row(name).click()


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers (same shape `test_file_ops.py`'s own
    `_accel` helper builds)."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _names(fm: FileManager) -> list[str]:
    return sorted(c.name for c in (fm.open[fm.active_tab].children or []))


# --- Cut / Paste (Move) -----------------------------------------------------


def test_cut_then_paste_moves_the_file_between_folders(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:cut_cmd"))
    assert fm.model.clipboard_cut is True

    fm._navigate(fm._node_for(sample_tree / "alpha"))
    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)

    assert not (sample_tree / "readme.txt").exists(), "Cut must remove the original"
    assert (sample_tree / "alpha" / "readme.txt").read_text() == "hello"
    assert fm.model.clipboard_cut is False
    assert fm._clipboard == [], "a landed Cut empties the clipboard"


def test_cut_row_paints_dimmed_before_the_paste(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:cut_cmd"))

    cut_x, cut_y = _find_row(fm, "readme.txt")
    plain_x, plain_y = _find_row(fm, "beta")
    cut_fg, _bg = fm.app.qui.cell_colors(int(cut_x), int(cut_y))
    plain_fg, _bg = fm.app.qui.cell_colors(int(plain_x), int(plain_y))
    assert cut_fg != plain_fg, "a pending Cut's own row should paint dimmer than an ordinary one"


def test_cut_many_moves_every_selected_item(sample_tree, h):
    (sample_tree / "one.txt").write_text("1")
    (sample_tree / "two.txt").write_text("2")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    fm._cut_many([fm._node_for(sample_tree / "one.txt"), fm._node_for(sample_tree / "two.txt")])

    fm._navigate(fm._node_for(sample_tree / "alpha"))
    fm._paste()
    settle_tasks(fm)

    assert not (sample_tree / "one.txt").exists()
    assert not (sample_tree / "two.txt").exists()
    assert (sample_tree / "alpha" / "one.txt").read_text() == "1"
    assert (sample_tree / "alpha" / "two.txt").read_text() == "2"


def test_a_copy_after_a_cut_clears_the_cut_flag(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:cut_cmd"))
    assert fm.model.clipboard_cut is True

    fm.step(_accel("fm:accel:copy_cmd"))
    assert fm.model.clipboard_cut is False

    fm._navigate(fm._node_for(sample_tree / "alpha"))
    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)

    assert (sample_tree / "readme.txt").exists(), "a Copy, not a Cut, landed last -- the original stays put"
    assert (sample_tree / "alpha" / "readme.txt").exists()


def test_cut_with_nothing_selected_reports_a_message_and_does_not_raise(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:cut_cmd"))

    assert "select something" in fm.message
    assert fm.model.clipboard_cut is False


def test_escape_clears_a_pending_cut(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")
    fm.step(_accel("fm:accel:cut_cmd"))
    assert fm.model.clipboard_cut is True

    fm.step(_key_event(ESCAPE_KEY))

    assert fm.model.clipboard_cut is False
    assert fm._clipboard == []
    assert (sample_tree / "readme.txt").exists(), "Escape clears the cut, it doesn't paste it"


def test_clear_cut_drops_the_pending_cut_without_pasting(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")
    fm.step(_accel("fm:accel:cut_cmd"))

    fm._clear_cut()

    assert fm.model.clipboard_cut is False
    assert fm._clipboard == []
    assert (sample_tree / "readme.txt").exists()
