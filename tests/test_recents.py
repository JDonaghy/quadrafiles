"""#164 black-box coverage: the sidebar's "Recents" virtual (non-filesystem)
listing. Real `mdfind` is macOS-only and can't be relied on to return
anything on the box this suite runs on, so every test here drives
`FileManager(recents_query=...)` -- a stub `() -> paths`, the same seam
`spotlight` already is for a real text search (`tests/test_search.py`).
Results land through the same worker-thread/`SEARCH_WAKE` contract a search
tab's own results do (`search.py`'s `VirtualListing`), so `_settle` below
mirrors `test_search.py`'s own helper.

The stub returns paths already in most-recently-used order, the same
contract the real runner (`search._mdfind_recents`) follows: it is the one
place with access to the real `kMDItemLastUsedDate` signal, so it sorts
before handing paths over, and `_virtual_listing_worker` keeps that order
rather than re-deriving a worse one from `Node.mtime`
(`search._virtual_listing_worker`'s own doc). `test_results_are_ordered_
most_recently_used_first` below names its newest file `zzz.txt` and its
oldest `aaa.txt` specifically so recency order and Name-column order
disagree -- otherwise a details grid that silently re-sorted every virtual
listing alphabetically (the column sort `views.details._row_list` applies
to an ordinary folder) would still pass this test by accident."""

import os
import time
from pathlib import Path

import pytest
from conftest import activate_child, click, find_row

from quadrafiles import FileManager
from quadrafiles.app import SEARCH_WAKE, Place, PlaceSection, VirtualPlace
from quadrafiles.search import _parse_mdfind_attr_lines, _parse_mdfind_date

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
    old = tmp_path / "alpha" / "aaa.txt"
    old.write_text("old")
    new = tmp_path / "zzz.txt"
    new.write_text("new")
    now = time.time()
    os.utime(old, (now - 1000, now - 1000))
    os.utime(new, (now, now))
    return tmp_path


def test_clicking_recents_lists_the_stubbed_results(recents_tree):
    paths = [str(recents_tree / "zzz.txt"), str(recents_tree / "alpha" / "aaa.txt")]
    fm = FileManager(recents_tree, sections=_sections(), recents_query=lambda: paths)

    click(fm, *find_row(fm, "Recents"))
    _settle(fm)

    screen = fm.app.screen()
    assert "Recents" in screen
    assert "aaa.txt" in screen
    assert "zzz.txt" in screen


def test_results_are_ordered_most_recently_used_first(recents_tree):
    # Newest (`zzz.txt`) first, oldest (`aaa.txt`) last -- Name order would
    # be the exact opposite, so this fails if the grid silently re-sorts
    # the listing by name instead of keeping this run order.
    paths = [str(recents_tree / "zzz.txt"), str(recents_tree / "alpha" / "aaa.txt")]
    fm = FileManager(recents_tree, sections=_sections(), recents_query=lambda: paths)

    click(fm, *find_row(fm, "Recents"))
    _settle(fm)

    assert _results(fm) == ["zzz.txt", "aaa.txt"]


def test_clicking_a_header_sorts_recents_like_any_other_tab(recents_tree):
    """Once the user actually clicks a details-table header, a Recents tab
    sorts by that column like any other -- `sort_user_set` only protects
    the listing's own run order up to that first click."""
    paths = [str(recents_tree / "zzz.txt"), str(recents_tree / "alpha" / "aaa.txt")]
    fm = FileManager(recents_tree, sections=_sections(), recents_query=lambda: paths)

    click(fm, *find_row(fm, "Recents"))
    _settle(fm)
    assert _results(fm) == ["zzz.txt", "aaa.txt"]

    # Two clicks on the already-active Name column (0): reverse, then back
    # to ascending -- `sort_user_set` latches on the first click and stays
    # on, landing on plain Name-ascending order, not the listing's own.
    fm._on_header_clicked(0)
    fm._on_header_clicked(0)

    assert _results(fm) == ["aaa.txt", "zzz.txt"]


def test_dotfiles_are_excluded(recents_tree):
    hidden = recents_tree / ".cache.txt"
    hidden.write_text("hidden")
    paths = [str(recents_tree / "zzz.txt"), str(hidden)]
    fm = FileManager(recents_tree, sections=_sections(), recents_query=lambda: paths)

    click(fm, *find_row(fm, "Recents"))
    _settle(fm)

    assert _results(fm) == ["zzz.txt"]


def test_recents_is_not_offered_without_a_query_runner(recents_tree):
    """Mirrors `test_search.py`'s own `test_this_mac_is_not_offered_without_
    spotlight`: no runner at all (the default off a non-mac host, or a test
    that passes `recents_query=None` outright) means the sidebar row isn't
    shown at all (`drop_unsupported_virtual_places`), not just disabled."""
    fm = FileManager(recents_tree, sections=_sections(), recents_query=None)
    assert "Recents" not in fm.app.screen()


def test_parse_mdfind_attr_lines_reads_the_real_mdfind_attr_output_shape():
    """`mdfind -attr kMDItemLastUsedDate ...`'s own stdout shape: path line,
    `"attr = value"` line, blank line between results. `mdfind` itself is
    macOS-only and can't run here, so this drives the parser directly on a
    captured sample of that shape rather than a live subprocess."""
    output = [
        "/Users/x/new.txt",
        "kMDItemLastUsedDate = 2024-06-01 12:00:00 +0000",
        "",
        "/Users/x/never.txt",
        "kMDItemLastUsedDate = (null)",
        "",
        "/Users/x/old.txt",
        "kMDItemLastUsedDate = 2023-01-01 00:00:00 +0000",
    ]

    pairs = list(_parse_mdfind_attr_lines(output, "kMDItemLastUsedDate"))

    paths = [path for path, _ in pairs]
    assert paths == ["/Users/x/new.txt", "/Users/x/never.txt", "/Users/x/old.txt"]
    new_value, never_value, old_value = (value for _, value in pairs)
    assert never_value is None  # "(null)": indexed, but never actually used
    assert new_value is not None and old_value is not None and new_value > old_value


def test_parse_mdfind_date_rejects_unrecognized_text():
    assert _parse_mdfind_date("(null)") is None
    assert _parse_mdfind_date("") is None
    assert _parse_mdfind_date("not a date") is None


def test_opening_a_folder_result_navigates_to_its_real_node(recents_tree):
    paths = [str(recents_tree / "alpha")]
    fm = FileManager(recents_tree, sections=_sections(), recents_query=lambda: paths)

    click(fm, *find_row(fm, "Recents"))
    _settle(fm)

    activate_child(fm, "alpha")

    assert fm.cursor.path == recents_tree / "alpha"
    assert "aaa.txt" in fm.app.screen()
    # A real folder node, with a real parent chain for Up/breadcrumbs.
    assert fm.cursor.parent is not None and fm.cursor.parent.path == recents_tree
