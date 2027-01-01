"""Black-box coverage for the places sidebar (Finder's Favorites/Locations,
Explorer's Quick access/This PC, Nautilus's places): section headers and
place labels paint, a place click shows that folder in the active tab, a
header click folds its section, and with key focus on the sidebar Up/Down
step through the places. Uses `sidebar_fm` -- a fixed "Favorites" section
(Root, Alpha) over `sample_tree` -- so screens don't depend on the host."""

import pytest

from conftest import click, find_row, let_double_click_window_pass, row_id
from quadrafiles import FileManager
from quadrafiles.app import DOWN_KEY, UP_KEY, _key_event
from quadrafiles.views import chrome

TAB_KEY = {"Named": "Tab"}


def _sidebar_text(fm: FileManager) -> str:
    """The sidebar column of the painted screen (it's the leftmost pane)."""
    return "\n".join(line[:24] for line in fm.app.screen().splitlines())


def _click_sidebar(fm: FileManager, label: str) -> None:
    for y, line in enumerate(fm.app.screen().splitlines()):
        x = line.find(label)
        if 0 <= x < 24:
            click(fm, float(x + 1), float(y))
            return
    raise AssertionError(f"no sidebar row {label!r}:\n{fm.app.screen()}")


def test_sidebar_shows_its_section_and_place_labels(sidebar_fm):
    side = _sidebar_text(sidebar_fm)
    for label in ("Favorites", "Root", "Alpha"):
        assert label in side, f"{label!r} not in the sidebar:\n{side}"


def test_clicking_a_place_shows_it_in_the_active_tab(sidebar_fm, sample_tree):
    fm = sidebar_fm
    _click_sidebar(fm, "Alpha")

    assert len(fm.open) == 1, "a place click opened a new tab"
    assert fm.cursor.path == sample_tree / "alpha"
    screen = fm.app.screen()
    assert "notes.txt" in screen, "alpha's listing not shown"
    crumbs = chrome.address_bar_segments(fm, fm.cursor)["left_segments"]
    assert crumbs[-1]["text"].strip() == "alpha", "address bar didn't follow the place"
    assert fm.table_focus is False, "a sidebar click should focus the sidebar"


def test_clicking_a_section_header_collapses_and_expands_it(sidebar_fm):
    fm = sidebar_fm
    _click_sidebar(fm, "Favorites")
    assert "Alpha" not in _sidebar_text(fm), "section didn't collapse"

    let_double_click_window_pass()
    _click_sidebar(fm, "Favorites")
    assert "Alpha" in _sidebar_text(fm), "section didn't expand again"


def test_tab_moves_key_focus_to_the_sidebar(sidebar_fm):
    """Three Tabs, not one: the installed quadraui build's own `MenuBar` and
    the toolbar strip (a full-width row above the panes) are tab stops
    themselves (their own widget-contract `Interactive` impls), ahead of the
    sidebar tree in the natural cycle -- the first `Tab` from a fresh session
    lands on `fm:menubar`, the second on the toolbar, neither of which this
    app has a `table_focus`-equivalent state for; the third reaches
    `fm:tree`."""
    fm = sidebar_fm
    fm.step(_key_event(TAB_KEY))
    fm.step(_key_event(TAB_KEY))
    fm.step(_key_event(TAB_KEY))
    assert fm.table_focus is False


def test_sidebar_up_down_navigate_between_places(sidebar_fm, sample_tree):
    fm = sidebar_fm
    _click_sidebar(fm, "Root")  # key focus to the sidebar
    assert fm.table_focus is False

    fm.step(_key_event(DOWN_KEY))  # Root -> Alpha
    assert fm.cursor.path == sample_tree / "alpha"
    assert "notes.txt" in fm.app.screen()

    fm.step(_key_event(UP_KEY))  # back to Root
    assert fm.cursor.path == sample_tree
    assert len(fm.open) == 1


def test_the_highlight_follows_the_place_and_clears_off_one(sidebar_fm):
    fm = sidebar_fm
    rows, entries = fm._sidebar()
    assert fm._sidebar_selected_index(entries) == 1, "Root should be highlighted at start"

    fm.step({"TreeTableController": ["fm:grid:0", {"RowActivated": {"id": row_id(fm, "beta")}}]})  # into beta: not a place

    assert fm.cursor.name == "beta"
    assert fm._sidebar_selected_index(entries) is None
    # `_render()` returns a typed `Column` `Node`, not a wire dict -- a
    # `Node`'s own named children live on `.children`, not as subscript
    # keys (`_walk` resolves those into the wire shape only once it
    # builds the dict `App` actually sends; `_render()`'s own return
    # value is one step before that). The menu bar and the status bar
    # are each a fixed-size item of the outer `Column`'s own `"items"`
    # list now, not a `Split` pane (`app.py`'s own `_render` doc), so
    # `.children["items"][1]` is the body/status-bar column, and its
    # own `.children["items"][0]` is `body` -- still a `Split`, so
    # `"first"`/`"second"` resume from there -- down to the tree leaf
    # itself, a typed `Tree` `Node` too (`views.sidebar.sidebar_leaf`),
    # so its own wire dict needs the same `.build(id, {})` call `_walk`
    # would make for it (no children slots of its own to resolve first).
    outer = fm._render().children["items"][-1]
    body = outer.children["items"][0]
    tree_node = body.children["first"]
    frame = tree_node.build(tree_node.id, {})
    assert frame["tree"]["selected_path"] is None


def test_a_narrow_ratio_never_clips_the_longest_boot_volume_name(tmp_path):
    """A 0.2 ratio of a 100-column window is 20 columns, narrower than
    "Macintosh HD" + its icon + the tree's border: the effective sidebar width
    has a floor (`MIN_SIDEBAR_CELLS`) while the *stored* ratio is untouched."""
    from quadrafiles.app import MIN_SIDEBAR_CELLS
    from quadrafiles.places import Place, PlaceSection

    section = PlaceSection("Locations", [Place("Macintosh HD", tmp_path, "root-folder", "\u25a3")])
    fm = FileManager(tmp_path, width=100, height=24, sections=[section], settings_path=tmp_path / "s.json")
    fm.ratio = 0.1  # a drag to a narrow sidebar

    fm.step({"MouseMoved": {"position": {"x": 50.0, "y": 10.0}, "buttons": {}}})

    assert "Macintosh HD" in fm.app.screen()
    assert fm.ratio * 100 >= MIN_SIDEBAR_CELLS - 0.01
    assert fm.model.ratio == 0.1, "the user's own stored ratio is never overwritten by the floor"
    fm._flush_settings()
    assert FileManager(tmp_path, width=100, height=24, sections=[], settings_path=tmp_path / "s.json").model.ratio == 0.1


def test_a_wide_window_keeps_the_stored_ratio(tmp_path):
    fm = FileManager(tmp_path, width=240, height=24, sections=[], settings_path=tmp_path / "s.json")
    assert fm.ratio == pytest.approx(0.2)
