"""Black-box coverage for the details grid's column resize: dragging a
header divider pins that column's width (`DataTableEvent::ColumnResized`'s
own contract -- "App should update column_overrides[col]") in the tab it
was dragged in only (`tests/test_tabs.py` covers the per-tab side).
Driven through the `h` harness fixture's own `screen_lines()`/`dispatch()`
-- there is no harness verb for a divider drag yet, so this
still locates the divider itself, but the position comes from what painted,
not a literal coordinate, and the gesture goes through the harness like
everything else in this file."""

from quadraui.testing import Harness

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event

_NO_MODS = {"shift": False, "ctrl": False, "alt": False, "cmd": False}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _header_row(ui: Harness) -> int:
    lines = ui.screen_lines()
    return next(i for i, line in enumerate(lines) if "Name" in line and "Kind" in line)


def _divider_x(ui: Harness, col: int) -> float:
    """The painted x of the divider to the *right* of column `col` (0 Name,
    1 Size, 2 Modified, 3 Kind) -- the `col+1`'th `"│"` on the header row
    counting from the "Name" label itself, so the sidebar's own border and
    the grid's own left border (both painted as `"│"` too, earlier on the
    same row) are never miscounted as column dividers."""
    line = ui.screen_lines()[_header_row(ui)]
    x = line.index("Name")
    for _ in range(col + 1):
        x = line.index("│", x + 1)
    return float(x)


def _drag_divider(ui: Harness, col: int, dx: float) -> None:
    y = float(_header_row(ui))
    x0 = _divider_x(ui, col)
    ui.dispatch({"MouseDown": {"position": {"x": x0, "y": y}, "button": "Left", "modifiers": _NO_MODS}})
    ui.dispatch({"MouseMoved": {"position": {"x": x0 + dx, "y": y}, "buttons": {"left": True}}})
    ui.dispatch({"MouseUp": {"position": {"x": x0 + dx, "y": y}, "button": "Left"}})


def test_dragging_the_name_divider_pins_that_columns_width(sample_tree, h):
    """quadraui#3390: `ColumnResized` reports the complete `column_overrides`
    vector, not just the dragged column's own width, so one drag pins every
    currently-visible column's current width -- not only "name", the column
    actually dragged."""
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    assert fm.column_overrides == {}

    _drag_divider(ui, 0, 10.0)

    # Keyed by column id (#206), not position -- every default-visible
    # column (name/size/modified/kind) ends up pinned by the one drag.
    assert fm.column_overrides.keys() == {"name", "size", "modified", "kind"}
    assert all(width is not None for width in fm.column_overrides.values())


def test_a_resize_survives_a_filter_and_a_re_render(sample_tree, h):
    """`column_overrides` isn't recomputed from the drag each frame -- it's
    stored once and fed back every time, so it has to still be in effect
    after something else (the filter box) triggers a fresh render."""
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _drag_divider(ui, 0, 10.0)
    width = fm.column_overrides["name"]

    fm._start_filter()
    fm._cancel_edit()

    assert fm.column_overrides["name"] == width


def test_direct_callers_that_pass_no_overrides_get_the_plain_flex_columns(sample_tree):
    """`details_table` itself, called directly (as `--dump` does) without
    ever passing `column_overrides`, must not require it -- defaults to
    "no overrides", not a crash."""
    from quadrafiles.app import details_table

    fm = FileManager(sample_tree)
    descriptor = details_table(fm.cursor, 0)
    assert descriptor["column_overrides"] == [None, None, None, None]


def test_a_pinned_width_follows_its_own_column_through_a_hide(sample_tree):
    """`_on_column_resized` keys a pin by column id (#206), not a
    positional slot: pinning Modified (at its default position 2), then
    hiding Size (which shifts Kind left into position 2) must never land
    Modified's own pinned width on Kind -- each keeps its own entry.

    `overrides` (quadraui#3390) is the complete per-position vector the
    engine would report -- an untouched column's own current width carries
    through at its own position, same as a real divider drag only ever
    changes the one or two columns either side of it."""
    fm = FileManager(sample_tree, width=140, height=30)
    _open_root_tab(fm)

    fm._on_column_resized(2, [None, None, 42.0, None], tab=0)  # Modified, at its default position
    assert fm.column_overrides == {"modified": 42.0}

    fm._settings.hidden_columns = frozenset({"size"})  # Kind shifts to position 2; Created/Date Added/Tags/Permissions (otherwise hidden by default) also become visible
    fm._on_column_resized(2, [None, 42.0, 99.0, None, None, None, None], tab=0)  # now Kind, not Modified; Modified's own pin carries through unchanged at its new position 1

    assert fm.column_overrides == {"modified": 42.0, "kind": 99.0}


def test_a_fifth_column_is_not_mistaken_for_the_search_only_where_column(sample_tree):
    """The old bug treated `col == 4` (the historical fixed overrides
    list's own length) as always the Where slot. With Created shown too,
    making five real columns (name/size/modified/kind/created), position
    4 is Created -- a divider dragged there has to pin Created, not read
    as a search tab's Where column that isn't even present on this
    (non-search) tab."""
    fm = FileManager(sample_tree, width=160, height=30)
    _open_root_tab(fm)
    fm._settings.column_order = ("size", "modified", "kind", "created")
    fm._settings.hidden_columns = frozenset()

    fm._on_column_resized(4, [None, None, None, None, 77.0], tab=0)  # Created, not Where

    assert fm.column_overrides == {"created": 77.0}
    assert getattr(fm, "_where_width", None) is None  # untouched: no Where column here
