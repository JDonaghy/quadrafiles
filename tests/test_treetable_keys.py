"""Black-box coverage for the remainder of #192 (#252): Shift+Up/Down
range-extending the list view's own selection, and a plain Left/Right
still expanding/collapsing a folder row in place once a Shift-extended
range is active too. Both ride quadraui 0.22.0's modifier-aware
`TreeTableController::move_selection_by` (quadraui#3510) -- the engine
itself turns a Shift-held arrow into `SelectionSet` instead of `RowSelected`
before `_handle` ever sees a plain `KeyPressed` for it, the same way a
bare arrow already did (`tests/test_grid_arrows.py`'s own doc) -- so no
`views.details._list_leaf` wiring changed for this: `on_selection`/
`on_toggle_expand` were already there (#158), just never reachable with a
real Shift held until this pin.

The header sort marker's own column alignment (the other #192 leftover)
is *not* an app-side bug -- `_resolved_column_ids`/`_on_header_clicked`
already paint the "▲"/"▼" over whichever header position the app itself
thinks sorts (`tests/test_column_order.py`'s own dynamic-column-list
coverage). The mouse-click-to-column mapping quadraui's engine does for a
real header click was off by several cells on both `Table` and `TreeTable`
alike until quadraui#3585 landed (picked up by the pin bump to 0.23.0,
#261). The last test in this file drives that real click through
`quadraui.testing.Harness`, pinning the engine's own hit-test down as a
regression guard -- the synthetic-`SortChanged` test above it only ever
proved this app's own column-id bookkeeping was correct once handed the
right `col`."""

from pathlib import Path

from quadrafiles import FileManager
from quadrafiles.app import DOWN_KEY, LEFT_KEY, RIGHT_KEY, UP_KEY, _key_event


def _shift_key_event(key: dict) -> dict:
    """The same `KeyPressed` shape `quadrafiles.app._key_event` builds, but
    with `modifiers.shift` set -- that helper has no parameter for it since
    every other call site across the suite needs it unset."""
    return {
        "KeyPressed": {
            "key": key,
            "modifiers": {"shift": True, "ctrl": False, "alt": False, "meta": False},
            "repeat": False,
        }
    }


def _make_flat_files(root: Path) -> None:
    """Four plain files -- enough rows to grow and shrink a Shift-extended
    range across without any folder expand/collapse noise. Named so their
    own alphabetical (painted) order is alpha, beta, delta, gamma -- not
    the order they're created in below."""
    (root / "alpha.txt").write_text("a")
    (root / "beta.txt").write_text("b")
    (root / "gamma.txt").write_text("g")
    (root / "delta.txt").write_text("d")


def test_shift_down_grows_the_selection_into_a_range(tmp_path):
    _make_flat_files(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)

    fm.step(_key_event(DOWN_KEY))  # alpha.txt, a plain single selection
    assert [n.name for n in fm.selected_files] == ["alpha.txt"]

    fm.step(_shift_key_event(DOWN_KEY))

    assert [n.name for n in fm.selected_files] == ["alpha.txt", "beta.txt"]
    assert fm.selected_file is not None and fm.selected_file.name == "beta.txt", (
        "the extended end should become the active row, same as a Shift-click range"
    )
    assert "2 of 4 selected" in fm.app.screen()

    fm.step(_shift_key_event(DOWN_KEY))

    assert [n.name for n in fm.selected_files] == ["alpha.txt", "beta.txt", "delta.txt"]
    assert "3 of 4 selected" in fm.app.screen()


def test_shift_up_shrinks_the_range_back_toward_the_anchor(tmp_path):
    _make_flat_files(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)
    fm.step(_key_event(DOWN_KEY))  # alpha.txt
    fm.step(_shift_key_event(DOWN_KEY))  # + beta.txt
    fm.step(_shift_key_event(DOWN_KEY))  # + delta.txt
    assert [n.name for n in fm.selected_files] == ["alpha.txt", "beta.txt", "delta.txt"]

    fm.step(_shift_key_event(UP_KEY))

    assert [n.name for n in fm.selected_files] == ["alpha.txt", "beta.txt"], (
        "Shift+Up should shrink the range back toward the anchor, not just move a cursor"
    )
    assert "2 of 4 selected" in fm.app.screen()


def test_shift_up_from_a_single_row_extends_upward_too(tmp_path):
    """Shift+Up isn't just "undo the last Shift+Down" -- starting from a
    single plain selection and Shift+Up-ing grows the range upward (not
    clamped to a no-op), the same direction a Shift-click above the
    anchor already gives (`tests/test_multi_select.py`). `selected_file`
    (`FileManager._set_selection`'s own doc) is always `nodes[-1]` in the
    engine's reported (document, not toggle-direction) order, so it
    stays the range's bottom-most row either way -- not, as a Finder
    "Get Info" habit might suggest, whichever edge the Shift+arrow most
    recently moved."""
    _make_flat_files(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)
    fm.step(_key_event(DOWN_KEY))  # alpha.txt
    fm.step(_key_event(DOWN_KEY))  # beta.txt
    assert [n.name for n in fm.selected_files] == ["beta.txt"]

    fm.step(_shift_key_event(UP_KEY))

    assert [n.name for n in fm.selected_files] == ["alpha.txt", "beta.txt"]
    assert fm.selected_file is not None and fm.selected_file.name == "beta.txt"


def _make_outline_tree(root: Path) -> None:
    (root / "alpha").mkdir()
    (root / "alpha" / "inside.txt").write_text("hi")
    (root / "beta.txt").write_text("hello")


def test_plain_arrows_still_expand_and_collapse_once_a_shift_range_is_active(tmp_path):
    """A Shift-extended range doesn't get stuck claiming Left/Right: moving
    back onto a folder row with a bare (unmodified) arrow afterwards still
    expands/collapses it in place, the same `ToggleExpand` a single
    selection always triggered (`tests/test_list_tree.py`'s own
    coverage) -- modifier-aware `move_selection_by` only changes what a
    *held* Shift does, not what a later plain arrow does."""
    _make_outline_tree(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)
    fm.step(_key_event(DOWN_KEY))  # alpha (folders sort first)
    fm.step(_shift_key_event(DOWN_KEY))  # + beta.txt
    assert [n.name for n in fm.selected_files] == ["alpha", "beta.txt"]

    fm.step(_shift_key_event(UP_KEY))  # back down to a single selection: alpha
    assert [n.name for n in fm.selected_files] == ["alpha"]

    fm.step(_key_event(RIGHT_KEY))  # a bare arrow: expand, not extend

    assert fm.selected_file is not None and fm.selected_file.expanded is True
    assert "inside.txt" in fm.app.screen()

    fm.step(_key_event(LEFT_KEY))

    assert fm.selected_file.expanded is False
    assert "inside.txt" not in fm.app.screen()


def test_sort_marker_paints_over_the_live_column_a_header_click_actually_named(tmp_path):
    """The app-side half of the sort-marker story: once the engine hands
    `_on_header_clicked` a `col`, the "▲"/"▼" the header paints lands over
    whichever column `_resolved_column_ids`/`_active_sort_column_ids`
    actually resolves that position to right now -- even after a column's
    been hidden, so position 1 no longer means the historical fixed
    "Size" (`tests/test_column_order.py`'s own
    `test_live_grid_sorts_the_top_level_by_the_column_actually_shown`
    covers the row order; this covers the header glyph itself)."""
    (tmp_path / "a.txt").write_bytes(b"x" * 300)
    (tmp_path / "b.txt").write_bytes(b"x" * 10)
    fm = FileManager(tmp_path, width=140, height=30)
    fm._settings.hidden_columns = frozenset({"size"})  # now [name, modified, kind]

    fm.step({"TreeTableController": ["fm:grid:0", {"SortChanged": {"col": 1, "ascending": True}}]})

    lines = fm.app.screen().splitlines()
    header = next(line for line in lines if "Modified" in line and "Kind" in line)
    assert "Modified ▲" in header or "Modified ▼" in header
    assert "Size" not in header
    assert fm.sort_col == 1 and fm._active_sort_column_ids()[fm.sort_col] == "modified"


def test_a_real_click_on_the_header_lands_the_sort_marker_on_the_clicked_column(sample_tree, h):
    """quadraui#3585: the engine's own header hit-test mapped a real
    pointer click to the wrong column on both `Table` and `TreeTable`
    (off by several cells) -- a bug no synthetic event naming the column
    by index, like the `SortChanged` the test above pushes straight onto
    the wire, could ever exercise, since that bypasses the engine's
    hit-test entirely and only proves this app's own column-id
    bookkeeping (`_resolved_column_ids`/`_on_header_clicked`) is correct
    once handed the right `col`. This drives a real `MouseDown`/`MouseUp`
    at wherever "Modified" actually painted on the header (via
    `quadraui.testing.Harness.click_text`), over a non-first column so a
    hit-test that's merely off by one still fails loudly -- pinning
    quadraui#3585's fix down as a regression guard the way #258 did for
    the drag/drop xfail markers."""
    fm = FileManager(sample_tree, width=140, height=30)
    fm._settings.hidden_columns = frozenset({"size"})  # now [name, modified, kind]
    ui = h(fm)

    ui.click_text("Modified")

    header = next(line for line in ui.screen_lines() if "Modified" in line and "Kind" in line)
    assert "Modified ▲" in header or "Modified ▼" in header
    assert "Name ▲" not in header and "Name ▼" not in header
    assert "Kind ▲" not in header and "Kind ▼" not in header
    assert fm.sort_col == 1 and fm._active_sort_column_ids()[fm.sort_col] == "modified"
