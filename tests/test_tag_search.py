"""#164 black-box coverage: the sidebar's "Tags" virtual (non-filesystem)
listings -- one row per Finder tag color. Real `mdfind` is macOS-only, so
every test drives `FileManager(tag_query=...)` -- a stub `tag -> paths`,
the same seam `recents_query`/`spotlight` already are (`tests/
test_recents.py`, `tests/test_search.py`). Visibility is gated on
`FileManager._tags_supported` (tied to the *tag reader*, not the query
runner -- see `places.drop_unsupported_virtual_places`'s own doc), so a
stub `TagReader` is passed alongside the query stub, the same pair
`tests/test_color_tags.py` already injects for the per-file tag picker."""

import time
from pathlib import Path

import pytest
from conftest import activate_child, click, find_row

from quadrafiles import FileManager
from quadrafiles.app import SEARCH_WAKE, PlaceSection, VirtualPlace, _NullTagReader

RED_PLACE = VirtualPlace("Red", "tag", "circle-filled", "●", tag="Red", color=(255, 69, 58))
ORANGE_PLACE = VirtualPlace("Orange", "tag", "circle-filled", "●", tag="Orange", color=(255, 159, 10))


class _StubTagReader:
    """A `TagReader` that never actually reads/writes anything -- these
    tests only care that it isn't `_NullTagReader` (`_tags_supported`'s own
    check), never about a per-file color."""

    def get(self, path: Path) -> str | None:
        return None

    def set(self, path: Path, color: str | None) -> None:
        pass


def _sections() -> list[PlaceSection]:
    return [PlaceSection("Tags", (RED_PLACE, ORANGE_PLACE))]


def _settle(fm: FileManager) -> None:
    virtual = fm.cursor.virtual
    assert virtual is not None, "the active tab isn't a virtual listing"
    deadline = time.time() + 5
    while not virtual.done:
        assert time.time() < deadline, "virtual-listing worker never finished"
        time.sleep(0.01)
    fm.app.qui.waker().post(SEARCH_WAKE)
    fm.app.step()


def _results(fm: FileManager) -> list[str]:
    return [c.name for c in fm._visible_children(fm.cursor)]


@pytest.fixture
def tag_tree(tmp_path: Path) -> Path:
    (tmp_path / "zebra.txt").write_text("z")
    (tmp_path / "apple.txt").write_text("a")
    return tmp_path


def test_clicking_a_tag_lists_the_stubbed_results(tag_tree):
    def tag_query(tag: str) -> list[str]:
        assert tag == "Red"
        return [str(tag_tree / "apple.txt"), str(tag_tree / "zebra.txt")]

    fm = FileManager(
        tag_tree, sections=_sections(), tag_reader=_StubTagReader(), tag_query=tag_query
    )

    click(fm, *find_row(fm, "Red"))
    _settle(fm)

    screen = fm.app.screen()
    assert "Red" in screen
    assert "apple.txt" in screen
    assert "zebra.txt" in screen


def test_results_are_sorted_by_name(tag_tree):
    fm = FileManager(
        tag_tree,
        sections=_sections(),
        tag_reader=_StubTagReader(),
        tag_query=lambda tag: [str(tag_tree / "zebra.txt"), str(tag_tree / "apple.txt")],
    )

    click(fm, *find_row(fm, "Red"))
    _settle(fm)

    assert _results(fm) == ["apple.txt", "zebra.txt"]


def test_a_different_tag_row_runs_its_own_query(tag_tree):
    fm = FileManager(
        tag_tree,
        sections=_sections(),
        tag_reader=_StubTagReader(),
        tag_query=lambda tag: [str(tag_tree / "apple.txt")] if tag == "Red" else [str(tag_tree / "zebra.txt")],
    )

    click(fm, *find_row(fm, "Orange"))
    _settle(fm)

    assert _results(fm) == ["zebra.txt"]


def test_tags_are_not_offered_with_a_null_tag_reader(tag_tree):
    """Mirrors `test_color_tags.py`'s own injected-`_NullTagReader` check:
    with no real tag storage, the sidebar's "Tags" section is hidden too
    (`drop_unsupported_virtual_places`), even though a tag query runner is
    available -- the gate is the *reader*, not the runner."""
    fm = FileManager(
        tag_tree,
        sections=_sections(),
        tag_reader=_NullTagReader(),
        tag_query=lambda tag: [],
    )
    assert "Tags" not in fm.app.screen()
    assert "Red" not in fm.app.screen()


def test_opening_a_folder_result_navigates_to_its_real_node(tag_tree):
    (tag_tree / "docs").mkdir()
    (tag_tree / "docs" / "inner.txt").write_text("inner")
    fm = FileManager(
        tag_tree,
        sections=_sections(),
        tag_reader=_StubTagReader(),
        tag_query=lambda tag: [str(tag_tree / "docs")],
    )

    click(fm, *find_row(fm, "Red"))
    _settle(fm)
    activate_child(fm, "docs")

    assert fm.cursor.path == tag_tree / "docs"
    assert "inner.txt" in fm.app.screen()
    assert fm.cursor.parent is not None and fm.cursor.parent.path == tag_tree
