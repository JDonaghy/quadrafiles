"""#206 (slice 2 of #98): the details grid's own column building reads its
visible/ordered column list from #205's settings model (`Settings.
column_order`/`.hidden_columns`, or a folder's own `FolderView` override)
instead of a fixed Name/Size/Modified/Kind list -- keyed by column id
throughout (`_visible_column_ids`/`_column_cell_text`/`_SORT_KEY_BY_ID`/
`_date_column_widths_by_id`), not a hardcoded position, so hiding or
reordering a column never has to renumber anything else this module
builds from it.

Not named `test_columns.py` -- that file is already #50's own Miller-
columns ("View as Columns") coverage, an unrelated feature that just
happens to share the word "columns"; this is the details *grid*'s own
column list instead (`settings.COLUMN_IDS`/`#98`'s "columns" sense).

No header menu yet (#207's own scope) -- every column change here comes
from setting `Settings`/`FolderView` values directly, the same way a test
fixture (or, later, that menu) would. Two halves: pure-function coverage
of `details_table`/`_visible_column_ids`/`_column_cell_text`/
`_sort_children`/`_date_column_widths_by_id` (no `FileManager` involved),
then black-box coverage driving a real, running `FileManager` with its
own `_settings` mutated directly, proving the *live* grid is dynamic
end-to-end."""

from __future__ import annotations

import stat as stat_module
from pathlib import Path

from quadrafiles import FileManager
from quadrafiles.fmt import human_mtime
from quadrafiles.fs import Node
from quadrafiles.views import details as _details
from quadrafiles.views.details import (
    _column_cell_text,
    _date_column_widths_by_id,
    _row_list,
    _sort_children,
    _visible_column_ids,
    details_table,
)


def _node(
    name: str,
    *,
    is_dir: bool = False,
    mtime: float | None = None,
    ctime: float | None = None,
    permissions: str | None = None,
) -> Node:
    return Node(
        name=name,
        path=Path(f"/tmp/{name}"),
        is_dir=is_dir,
        mtime=mtime,
        ctime=ctime,
        permissions=permissions,
    )


# --- _visible_column_ids: order/visibility, keyed by id ---------------------


def test_visible_column_ids_follows_order_and_drops_hidden():
    assert _visible_column_ids(("kind", "created", "size"), frozenset({"size"})) == ["kind", "created"]


def test_visible_column_ids_drops_an_id_this_build_does_not_recognize():
    # A newer build's column, written to a settings file an older build
    # then reads -- degrades instead of crashing, same contract
    # `settings._settings_from_dict` already gives a malformed field.
    assert _visible_column_ids(("size", "a_future_column", "kind"), frozenset()) == ["size", "kind"]


def test_visible_column_ids_defaults_to_the_historical_three_columns():
    # Size, Modified, Kind, in that order -- exactly what every grid
    # painted before #205/#206 existed, for a caller that passes neither.
    assert _visible_column_ids(None, None) == ["size", "modified", "kind"]


# --- _column_cell_text: cell rendering for the new column types -------------


def test_column_cell_text_created_reads_node_ctime():
    node = _node("a.txt", ctime=1700000000.0)
    assert _column_cell_text(node, "created") == human_mtime(1700000000.0)


def test_column_cell_text_permissions_reads_node_permissions():
    node = _node("a.txt", permissions="-rw-r--r--")
    assert _column_cell_text(node, "permissions") == "-rw-r--r--"


def test_column_cell_text_permissions_blank_when_unreadable():
    assert _column_cell_text(_node("a.txt", permissions=None), "permissions") == ""


def test_column_cell_text_tags_reads_the_same_tag_color_for_the_name_dot_uses():
    node = _node("a.txt")
    assert _column_cell_text(node, "tags", tag_color_for=lambda n: "Red") == "Red"
    assert _column_cell_text(node, "tags", tag_color_for=lambda n: None) == ""
    assert _column_cell_text(node, "tags") == ""  # no `tag_color_for` at all


def test_column_cell_text_date_added_reads_through_fs_date_added(monkeypatch):
    # `fs.date_added` costs a subprocess per call and is macOS-only --
    # stubbed here rather than exercised for real, same as
    # `test_columns_model.py`'s own coverage of `fs.date_added` itself.
    monkeypatch.setattr(_details, "date_added", lambda path: 1700000000.0)
    assert _column_cell_text(_node("a.txt"), "date_added") == human_mtime(1700000000.0)


def test_column_cell_text_date_added_blank_on_a_non_mac_host():
    # The real, unstubbed `fs.date_added` -- `None` on every platform but
    # macOS (its own doc), so this just confirms the cell degrades to ""
    # rather than raising when there's nothing to show.
    assert _column_cell_text(_node("a.txt"), "date_added") == ""


# --- details_table: the dynamic column list ----------------------------------


def test_details_table_default_columns_are_unchanged():
    folder = _node("root", is_dir=True)
    child = _node("a.txt")
    folder.children = [child]
    # `sort_col=-1`: out of range, so no ▲/▼ marker decorates a title --
    # this test only cares about the column list itself, not the sort
    # marker `details_table`'s own doc already covers separately.
    table = details_table(folder, 0, children=[child], sort_col=-1)
    assert [c["title"] for c in table["columns"]] == ["Name", "Size", "Modified", "Kind"]


def test_details_table_paints_a_custom_column_order():
    folder = _node("root", is_dir=True)
    child = _node("a.txt", ctime=1700000000.0, permissions="-rw-r--r--")
    folder.children = [child]
    table = details_table(
        folder,
        0,
        children=[child],
        sort_col=-1,
        column_order=("kind", "created", "permissions"),
        hidden_columns=frozenset(),
    )
    assert [c["title"] for c in table["columns"]] == ["Name", "Kind", "Created", "Permissions"]
    _name_cell, _kind_cell, created_cell, permissions_cell = table["rows"][0]["cells"]
    assert permissions_cell["spans"][0]["text"] == "-rw-r--r--"
    assert created_cell["spans"][0]["text"] == human_mtime(1700000000.0)


def test_details_table_hides_a_column_the_order_still_names():
    folder = _node("root", is_dir=True)
    child = _node("a.txt")
    folder.children = [child]
    table = details_table(
        folder,
        0,
        children=[child],
        sort_col=-1,
        column_order=("size", "kind"),
        hidden_columns=frozenset({"kind"}),
    )
    assert [c["title"] for c in table["columns"]] == ["Name", "Size"]


def test_details_table_column_overrides_are_padded_to_the_dynamic_column_count():
    folder = _node("root", is_dir=True)
    child = _node("a.txt")
    folder.children = [child]
    table = details_table(
        folder,
        0,
        children=[child],
        column_order=("size", "kind", "created"),
        hidden_columns=frozenset(),
        column_overrides=[None, 12.0],  # shorter than the 4 painted columns
    )
    assert table["column_overrides"] == [None, 12.0, None, None]


# --- sort keys, resolved by column id rather than a hardcoded position ------


def test_sort_children_sorts_by_the_id_at_col_not_a_hardcoded_position():
    a = _node("a.txt", permissions="-rw-r--r--")
    b = _node("b.txt", permissions="-rwxr-xr-x")
    # Position 1 means "size" in the historical default list, but means
    # "permissions" against this caller's own `column_ids` -- the sort
    # must follow the id, not assume position 1 is always Size.
    ordered = _sort_children([b, a], 1, False, column_ids=("name", "permissions"))
    assert [n.name for n in ordered] == ["a.txt", "b.txt"]


def test_sort_children_falls_back_to_name_for_an_id_with_no_cheap_sort_key():
    # "tags"/"date_added" have no entry in `_SORT_KEY_BY_ID` (no `Node`
    # field to sort by cheaply) -- degrades to the Name key rather than
    # raising on an unknown id.
    a = _node("b.txt")
    b = _node("a.txt")
    ordered = _sort_children([a, b], 1, False, column_ids=("name", "tags"))
    assert [n.name for n in ordered] == ["a.txt", "b.txt"]


def test_row_list_cache_is_keyed_by_column_ids_not_just_sort_col():
    folder = _node("root", is_dir=True)
    a = _node("a.txt", permissions="-rwxr-xr-x")
    b = _node("b.txt", permissions="-rw-r--r--")
    folder.children = [a, b]

    default_order = [
        n.name for n in _row_list(folder, sort_col=1, sort_reverse=False, filter_text="")
    ]
    custom_order = [
        n.name
        for n in _row_list(
            folder, sort_col=1, sort_reverse=False, filter_text="", column_ids=("name", "permissions")
        )
    ]
    # Column 1 means Size by default (both files tie, so the stable sort
    # keeps them in `folder.children`'s own order) but Permissions against
    # the custom `column_ids` -- a real reordering. If the cache ignored
    # `column_ids`, the second call would just replay the first one's
    # (now stale) cached result instead of recomputing.
    assert default_order == ["a.txt", "b.txt"]
    assert custom_order == ["b.txt", "a.txt"]


# --- width calculations, keyed by column id rather than position ------------


class _FakeFm:
    """Just enough of `FileManager`'s own surface for
    `_date_column_widths_by_id`/`_grid_pane_width_cells` to run against --
    same shape `test_sort.py`'s own `_FakeFm` uses for
    `_modified_column_width_cells`."""

    def __init__(self, *, char_width: float, viewport_width: float):
        self._char_width = char_width
        self._viewport_width = viewport_width
        self.sidebar_visible = False
        self.ratio = 0.25
        self.preview_visible = False
        self.preview_ratio = 0.4


def test_date_column_widths_by_id_narrows_whichever_date_column_is_present():
    fm = _FakeFm(char_width=8.0, viewport_width=600.0)
    # Modified hidden, Created visible in its place -- the width lookup
    # must still find Created by id, not assume Modified's own old fixed
    # position (2) is the only one that ever gets measured.
    column_ids = ["name", "created", "kind"]
    widths = _date_column_widths_by_id(fm, column_ids, [None, None, None])
    assert "modified" not in widths
    # A proportional share of the pane, not the full ~75-character
    # viewport -- the exact fraction isn't the point here (that's
    # `_flex_column_width_cells`'s own math, covered by
    # `test_sort.py`'s `_modified_column_width_cells` tests); finding
    # Created *at all*, by id, in a list where Modified used to sit at
    # this same position, is.
    assert 0 < widths["created"] < 75


def test_date_column_widths_by_id_empty_when_no_date_column_is_visible():
    fm = _FakeFm(char_width=8.0, viewport_width=600.0)
    assert _date_column_widths_by_id(fm, ["name", "kind"], [None, None]) == {}


# --- black-box: a real, running FileManager, settings set directly ----------


class _StubTagReader:
    """A `TagReader` that never touches the filesystem -- same shape
    `test_color_tags.py`'s own stub uses."""

    def __init__(self, tags: dict[Path, str | None]):
        self.tags = dict(tags)

    def get(self, path: Path) -> str | None:
        return self.tags.get(path)

    def set(self, path: Path, color: str | None) -> None:
        self.tags[path] = color


def test_live_grid_shows_a_column_hidden_by_default_once_settings_name_it(sample_tree):
    fm = FileManager(sample_tree, width=140, height=30)
    assert "Created" not in fm.app.screen()

    # No menu to click yet (#207) -- set the settings values directly, the
    # same way a test fixture (or that future menu) would.
    fm._settings.column_order = ("size", "modified", "created", "kind")
    fm._settings.hidden_columns = frozenset()

    assert "Created" in fm.app.screen()


def test_live_grid_drops_a_column_the_settings_hide(sample_tree):
    fm = FileManager(sample_tree, width=140, height=30)
    assert "Kind" in fm.app.screen()

    fm._settings.hidden_columns = frozenset({"kind"})

    screen = fm.app.screen()
    assert "Kind" not in screen
    assert "Size" in screen and "Modified" in screen


def test_live_grid_paints_the_permissions_column_with_real_stat_output(sample_tree):
    readme = sample_tree / "readme.txt"
    fm = FileManager(sample_tree, width=160, height=30)
    fm._settings.column_order = ("permissions",)
    fm._settings.hidden_columns = frozenset()

    screen = fm.app.screen()
    assert "Permissions" in screen
    assert stat_module.filemode(readme.stat().st_mode) in screen


def test_live_grid_tags_column_shows_the_finder_color_name(sample_tree):
    reader = _StubTagReader({sample_tree / "readme.txt": "Red"})
    fm = FileManager(sample_tree, width=160, height=30, tag_reader=reader)
    fm._settings.column_order = ("tags",)
    fm._settings.hidden_columns = frozenset()

    screen = fm.app.screen()
    assert "Tags" in screen
    assert "Red" in screen


def test_live_grid_with_every_non_name_column_hidden_still_renders(sample_tree):
    fm = FileManager(sample_tree, width=140, height=30)
    fm._settings.column_order = ()

    screen = fm.app.screen()
    assert "alpha" in screen  # still lists rows, just with only a Name column
    assert "Size" not in screen and "Modified" not in screen and "Kind" not in screen
