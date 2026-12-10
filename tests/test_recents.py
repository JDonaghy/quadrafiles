"""#164 black-box coverage: the sidebar's "Recents" virtual (non-filesystem)
listing. Real `mdfind` is macOS-only and can't be relied on to return
anything on the box this suite runs on, so every test here drives
`FileManager(recents_query=...)` -- a stub `() -> paths`, the same seam
`spotlight` already is for a real text search (`tests/test_search.py`).
Results land through the same worker-thread/`SEARCH_WAKE` contract a search
tab's own results do (`search.py`'s `VirtualListing`), so `_settle` below
mirrors `test_search.py`'s own helper."""

import os
import time
from pathlib import Path

import pytest
from conftest import activate_child, click, find_row

from quadrafiles import FileManager
from quadrafiles.app import SEARCH_WAKE, Place, PlaceSection, VirtualPlace

RECENTS_PLACE = VirtualPlace("Recents", "recents", "history", "↻")


def _sections(extra: tuple = ()) -> list[PlaceSection]:
    return [PlaceSection("Favorites", (RECENTS_PLACE, *extra))]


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
def recents_tree(tmp_path: Path) -> Path:
    (tmp_path / "alpha").mkdir()
    old = tmp_path / "alpha" / "old.txt"
    old.write_text("old")
    new = tmp_path / "new.txt"
    new.write_text("new")
    now = time.time()
    os.utime(old, (now - 1000, now - 1000))
    os.utime(new, (now, now))
    return tmp_path


def test_clicking_recents_lists_the_stubbed_results(recents_tree):
    paths = [str(recents_tree / "alpha" / "old.txt"), str(recents_tree / "new.txt")]
    fm = FileManager(recents_tree, sections=_sections(), recents_query=lambda: paths)

    click(fm, *find_row(fm, "Recents"))
    _settle(fm)

    screen = fm.app.screen()
    assert "Recents" in screen
    assert "old.txt" in screen
    assert "new.txt" in screen


def test_results_are_ordered_most_recently_used_first(recents_tree):
    paths = [str(recents_tree / "alpha" / "old.txt"), str(recents_tree / "new.txt")]
    fm = FileManager(recents_tree, sections=_sections(), recents_query=lambda: paths)

    click(fm, *find_row(fm, "Recents"))
    _settle(fm)

    assert _results(fm) == ["new.txt", "old.txt"]


def test_dotfiles_are_excluded(recents_tree):
    hidden = recents_tree / ".cache.txt"
    hidden.write_text("hidden")
    paths = [str(recents_tree / "new.txt"), str(hidden)]
    fm = FileManager(recents_tree, sections=_sections(), recents_query=lambda: paths)

    click(fm, *find_row(fm, "Recents"))
    _settle(fm)

    assert _results(fm) == ["new.txt"]


def test_recents_is_not_offered_without_a_query_runner(recents_tree):
    """Mirrors `test_search.py`'s own `test_this_mac_is_not_offered_without_
    spotlight`: no runner at all (the default off a non-mac host, or a test
    that passes `recents_query=None` outright) means the sidebar row isn't
    shown at all (`drop_unsupported_virtual_places`), not just disabled."""
    fm = FileManager(recents_tree, sections=_sections(), recents_query=None)
    assert "Recents" not in fm.app.screen()


def test_opening_a_folder_result_navigates_to_its_real_node(recents_tree):
    paths = [str(recents_tree / "alpha")]
    fm = FileManager(recents_tree, sections=_sections(), recents_query=lambda: paths)

    click(fm, *find_row(fm, "Recents"))
    _settle(fm)

    activate_child(fm, "alpha")

    assert fm.cursor.path == recents_tree / "alpha"
    assert "old.txt" in fm.app.screen()
    # A real folder node, with a real parent chain for Up/breadcrumbs.
    assert fm.cursor.parent is not None and fm.cursor.parent.path == recents_tree
