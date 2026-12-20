"""#53 black-box tests: drag-and-drop's OS drop-in half -- a file dragged
in from outside the window (`quadraui::UiEvent::FilesDropped`) copies into
the current folder. Driven headlessly through `FileManager.step`, same as
every other file-op test (`app.py`'s module doc).

The rest of #53 (dragging a details-grid row onto another row's folder, a
sidebar place, or across tabs) is not wired yet: the installed quadraui
build's own testing harness can't resolve a role for a `draggable=`/
`drop_target=`-carrying leaf (see `views/details.py`'s own comment at the
`TreeTable` call this would extend), so landing it today would both ship
untestable code and break every existing `Harness.find(role=...)` query
against the grid. Filed upstream; left for a follow-up once that lands."""

from pathlib import Path

from conftest import settle_tasks

from quadrafiles import FileManager


def _names(fm: FileManager) -> list[str]:
    return sorted(c.name for c in (fm.open[fm.active_tab].children or []))


def _files_dropped(paths: list[Path]) -> dict:
    return {"FilesDropped": {"paths": [str(p) for p in paths], "position": {"x": 1.0, "y": 1.0}}}


def test_files_dropped_copies_into_the_current_folder(sample_tree, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "incoming.txt"
    outside.write_text("from outside")
    fm = FileManager(sample_tree)

    fm.step(_files_dropped([outside]))
    settle_tasks(fm)

    assert "incoming.txt" in _names(fm)
    assert (sample_tree / "incoming.txt").read_text() == "from outside"
    assert outside.exists(), "an OS drop always copies in, never moves the source"


def test_files_dropped_copies_a_whole_folder(sample_tree, tmp_path_factory):
    outside_dir = tmp_path_factory.mktemp("outside") / "incoming"
    outside_dir.mkdir()
    (outside_dir / "a.txt").write_text("a")
    fm = FileManager(sample_tree)

    fm.step(_files_dropped([outside_dir]))
    settle_tasks(fm)

    assert "incoming" in _names(fm)
    assert (sample_tree / "incoming" / "a.txt").read_text() == "a"


def test_files_dropped_lands_in_whichever_folder_is_open(sample_tree, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "incoming.txt"
    outside.write_text("from outside")
    fm = FileManager(sample_tree)
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_files_dropped([outside]))
    settle_tasks(fm)

    assert (sample_tree / "alpha" / "incoming.txt").read_text() == "from outside"
    assert not (sample_tree / "incoming.txt").exists()


def test_files_dropped_with_a_vanished_path_is_a_no_op_not_an_error(sample_tree, tmp_path_factory):
    gone = tmp_path_factory.mktemp("outside") / "ghost.txt"  # never created
    fm = FileManager(sample_tree)

    fm.step(_files_dropped([gone]))

    assert "nothing to drop" in fm.message
    assert _names(fm) == sorted(c.name for c in (fm.root.children or []))
