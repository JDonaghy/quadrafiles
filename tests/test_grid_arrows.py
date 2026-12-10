"""Black-box coverage for keyboard navigation in the file list, which has
*real engine* key focus from the start (Finder/Explorer open with the list
focused, no click needed): `FileManager.__init__` seeds it with
`QuiApp.set_focus`, and `_focus_grid` reseeds it on every tab switch and
every other site that hands key focus to the list (quadraui 0.14,
quadraui#3207 -- there is no more app-side fallback, `_on_grid_arrow`, for
any of this).

Up/Down/Home/End/PageUp/PageDown move the row selection: with real engine
focus already in place, the engine rewrites these into `RowSelected` (Enter
into `RowActivated`) before `_handle` ever sees a plain `KeyPressed` for
one -- the same rewrite a real mouse click has always triggered (see
test_detail_click/test_keys_after_click), now universal rather than
click-gated.

Left/Right are different: the list view's own `TreeTableController`
(#132/#175) claims both unconditionally once it has real engine focus, as
`ToggleExpand` on the selected row (`views.details._list_leaf`'s own
`on_toggle_expand`) -- neither ever reaches `_handle`'s plain-key
fallback, so there is still no "go up to the parent" effect left on a
bare Left/Right (`test_left_and_right_are_fully_claimed_by_the_tables_own_
toggle_expand`); on a folder row, Right/Left now expand/collapse it in
place instead of doing nothing. `Alt+Up`/`Enter` (`keymap.COMMANDS`) are
the keyboard way to go up/open a folder."""

from conftest import pointer
from quadrafiles import FileManager
from quadrafiles.app import (
    DOWN_KEY,
    END_KEY,
    HOME_KEY,
    LEFT_KEY,
    PAGE_DOWN_KEY,
    PAGE_UP_KEY,
    RIGHT_KEY,
    UP_KEY,
    _key_event,
)
from quadrafiles.views import details as _details

F2_KEY = {"Named": {"F": 2}}


def test_arrows_move_the_grids_selection_from_the_start(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    assert fm.table_focus, "the list should have key focus from the start"

    fm.step(_key_event(DOWN_KEY))

    assert fm.selected_file is not None and fm.selected_file.name == "alpha"
    assert fm.cursor.path == sample_tree, "Down navigated instead of selecting"
    assert fm.selected_file.name in fm.app.screen(), "selection never painted"

    fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file.name == "beta"
    fm.step(_key_event(UP_KEY))
    assert fm.selected_file.name == "alpha"


def test_end_then_page_up_move_the_selection(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)

    fm.step(_key_event(END_KEY))  # alpha, beta, readme.txt -- End lands on the last

    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"
    assert fm.selected_file.name in fm.app.screen(), "the selection never painted"

    fm.step(_key_event(PAGE_UP_KEY))  # only three rows: PageUp clamps to the first

    assert fm.selected_file.name == "alpha"

    fm.step(_key_event(PAGE_DOWN_KEY))  # and PageDown clamps back to the last

    assert fm.selected_file.name == "readme.txt"

    fm.step(_key_event(HOME_KEY))

    assert fm.selected_file.name == "alpha"


def test_row_stays_highlighted_while_f2s_edit_box_is_open(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))  # select alpha
    assert fm.selected_file.name == "alpha"

    fm.step(_key_event(F2_KEY))

    assert fm.edit_mode == "rename"
    # `grid_leaf`'s "list" branch is a typed `TreeTable` node now, not a raw
    # dict -- `.build(leaf.id, {})` is the same wire dict a real render
    # would have produced for it.
    leaf = _details.grid_leaf(fm, fm.active_tab, fm.cursor)
    table = leaf.build(leaf.id, {})["tree_table_controller"]
    assert table["selected_id"] == fm._row_id(fm.selected_file), "the row's own highlight dropped during the rename"
    # The real engine focus, not this cosmetic field, is what the hijack
    # risk the old suppression worried about actually turns on -- `has_focus`
    # stays false here regardless, same as before this row kept painting.
    assert table["has_focus"] is False


def test_left_and_right_are_fully_claimed_by_the_tables_own_toggle_expand(sample_tree, h):
    """Real engine focus on `fm:grid:<tab>` -- from the very first frame, no
    click needed any more -- means the list view's own `TreeTableController`
    claims Left/Right first, as `ToggleExpand` on the selected row
    (`views.details._list_leaf`'s own `on_toggle_expand`): neither ever
    reaches `_handle`'s plain-`KeyPressed` fallback, so there is still no
    "go up to the parent" effect on a bare arrow, no new tab, and no hint
    message -- on a folder row Right/Left now expand/collapse it in place
    instead (`fs.Node.expanded`); on a file row (nothing to expand) they
    are still a no-op. `Alt+Up`/`Enter` remain the keyboard way to go
    up/open a folder."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.step(_key_event(DOWN_KEY))  # select alpha (a folder)

    fm.step(_key_event(RIGHT_KEY))

    assert fm.cursor.path == sample_tree, "Right moved the browsed folder"
    assert fm.message == ""
    assert len(fm.open) == 1, "Right opened a new tab instead of doing nothing"
    assert fm.selected_file.expanded is True, "Right should expand the folder row in place"

    fm.step(_key_event(LEFT_KEY))

    assert fm.cursor.path == sample_tree, "Left moved the browsed folder"
    assert fm.selected_file.expanded is False, "Left should collapse the folder row back"

    for _ in range(2):  # beta, readme.txt (a file)
        fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file.name == "readme.txt"

    fm.step(_key_event(RIGHT_KEY))

    assert fm.cursor.path == sample_tree, "Right moved the browsed folder for a file row"
    assert fm.message == ""

    # Drilling in with Enter still works -- only the bare arrows changed --
    # and a real click on the result changes nothing about the above either.
    fm._navigate(fm._node_for(sample_tree / "alpha"))
    ui = h(fm)
    pointer(ui, "notes.txt")  # a real MouseDown/MouseUp
    fm.step(_key_event(LEFT_KEY))
    fm.step(_key_event(RIGHT_KEY))

    assert fm.cursor.name == "alpha", "a real click shouldn't make Left/Right move the folder either"
