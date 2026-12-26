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

import os
import stat as stat_module
import time
from pathlib import Path

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event
from quadrafiles.fmt import human_mtime
from quadrafiles.fs import Node
from quadrafiles.views import details as _details
from quadrafiles.views.details import _AFTER_RIGHT_PAD as _GAP
from quadrafiles.views.details import _RIGHT_ALIGN_HEADER_PAD as _PAD
from quadrafiles.views.details import (
    _column_cell_text,
    _column_defs,
    _date_column_widths_by_id,
    _row_list,
    _sort_children,
    _tree_columns,
    _visible_column_ids,
    details_table,
)


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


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
    # Modified, Size, Kind -- Finder's own list order -- for a caller that
    # passes neither.
    assert _visible_column_ids(None, None) == ["modified", "size", "kind"]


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
    # `_cached_date_added` memoizes by `(path, mtime)` (#206's own
    # non-blocking review note) -- cleared both here and in the sibling
    # "blank" test below so the two, which share the exact same dummy
    # `_node("a.txt")` path/`None` mtime, never serve each other's
    # cached result depending on which one happens to run first.
    _details._cached_date_added.cache_clear()
    monkeypatch.setattr(_details, "date_added", lambda path: 1700000000.0)
    assert _column_cell_text(_node("a.txt"), "date_added") == human_mtime(1700000000.0)
    _details._cached_date_added.cache_clear()


def test_column_cell_text_date_added_blank_on_a_non_mac_host():
    # The real, unstubbed `fs.date_added` -- `None` on every platform but
    # macOS (its own doc), so this just confirms the cell degrades to ""
    # rather than raising when there's nothing to show. See the sibling
    # test above for why the cache is cleared first.
    _details._cached_date_added.cache_clear()
    assert _column_cell_text(_node("a.txt"), "date_added") == ""


# --- _column_defs: header padding (#183) -------------------------------------


def test_right_aligned_header_title_ends_in_a_padding_space():
    # "Size" is the only `Right`-aligned column -- its wire title must end
    # in a space of its own, or its header text paints flush against the
    # divider that follows it, right into "Modified"'s own flush-left
    # title (the reported "SizeModified" merge, most visible on a pixel
    # backend where that divider is a thin rule rather than a full
    # monospace "│" glyph).
    titles = {d["title"]: d["align"] for d in _column_defs(["size", "modified", "kind"])}
    assert titles["Size" + _PAD] == "Right"
    assert _GAP + "Modified" in titles and "Kind" in titles


def test_tree_columns_also_pads_the_right_aligned_title():
    # `_tree_columns` is what the live grid (`_list_leaf`'s `TreeTable`)
    # actually paints -- it must carry the same padding `_column_defs`
    # gives `details_table`, not just the unused-by-the-live-app flat
    # `data_table` path.
    titles = [c["title"] for c in _tree_columns(["name", "size", "modified", "kind"])]
    assert titles == ["Name", "Size" + _PAD, _GAP + "Modified", "Kind"]


# --- details_table: the dynamic column list ----------------------------------


def test_details_table_default_columns_are_unchanged():
    folder = _node("root", is_dir=True)
    child = _node("a.txt")
    folder.children = [child]
    # `sort_col=-1`: out of range, so no ▲/▼ marker decorates a title --
    # this test only cares about the column list itself, not the sort
    # marker `details_table`'s own doc already covers separately.
    table = details_table(folder, 0, children=[child], sort_col=-1)
    # "Size" + _PAD (#183): a `Right`-aligned header title ends in one padding
    # space of its own, so it never paints flush against the divider that
    # follows it, into "Modified"'s own flush-left title.
    assert [c["title"] for c in table["columns"]] == ["Name", "Modified", "Size" + _PAD, _GAP + "Kind"]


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
    assert [c["title"] for c in table["columns"]] == ["Name", "Size" + _PAD]  # #183's own trailing pad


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
        self.info_panel_open = False  # `details.second_pane_open` reads these three
        self.view_mode = "list"
        self.gallery_inspector_visible = True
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


# --- black-box: the live grid sorts by the column actually painted ---------
#
# The review that reopened this issue: hiding Size shifts the dynamic
# column list to [name, modified, kind], so clicking header position 1
# now means Modified, not the historical fixed Size -- `FileManager.
# _visible_children`/`_on_rows_requested` have to resolve that same
# dynamic list (`views.details._resolved_column_ids`), not silently fall
# back to the old fixed order, or the top-level rows paint sorted by a
# different column than the one the header's own "▲" marks.


def _row_order(ui, names: tuple[str, ...]) -> list[str]:
    """Which of `names` appears in each painted row, in row order -- the
    live grid's own row order, read off the real `TreeTableController`
    widget rather than parsed screen text."""
    order = []
    for text in ui.find(role="tree_table_controller").row_texts:
        for name in names:
            if name in text:
                order.append(name)
                break
    return order


def test_live_grid_sorts_the_top_level_by_the_column_actually_shown(tmp_path, h):
    root = tmp_path / "root"
    root.mkdir()
    (root / "a.txt").write_bytes(b"x" * 300)  # largest
    (root / "b.txt").write_bytes(b"x" * 10)  # smallest
    (root / "c.txt").write_bytes(b"x" * 100)  # middle
    now = time.time()
    os.utime(root / "a.txt", (now - 300, now - 300))  # oldest
    os.utime(root / "c.txt", (now - 200, now - 200))  # middle
    os.utime(root / "b.txt", (now - 100, now - 100))  # newest

    fm = FileManager(root, width=140, height=30)
    ui = h(fm)
    _open_root_tab(fm)

    # Hide Size: the dynamic column list is now [name, modified, kind],
    # so position 1 means Modified -- not Size, the historical default at
    # that position `_DEFAULT_SORT_COLUMN_IDS` would still name.
    fm._settings.hidden_columns = frozenset({"size"})
    fm.step({"TreeTableController": ["fm:grid:0", {"SortChanged": {"col": 1, "ascending": True}}]})

    # Sorted by Modified ascending (a oldest, b newest): a, c, b. The old
    # positional bug would instead sort by Size ascending (b smallest, a
    # largest): b, c, a.
    assert _row_order(ui, ("a.txt", "b.txt", "c.txt")) == ["a.txt", "c.txt", "b.txt"]
    assert fm.sort_col == 1 and fm.sort_reverse is False


def test_sort_by_menu_item_tracks_a_column_that_moved_once_a_column_is_hidden(sample_tree):
    """The background context menu's "Sort By" submenu
    (`views.overlays.sort_by_menu_items`/`_sort_by_entries`) keys its
    entries by column id, not a fixed ordinal -- once Size is hidden
    (shifting Kind from position 3 to position 2), the menu's own "Kind"
    entry has to carry *that* position, and picking it must still sort by
    Kind, the same column a real header click at Kind's own current
    position would."""
    from quadrafiles.views.overlays import sort_by_menu_items

    fm = FileManager(sample_tree, width=140, height=30)
    _open_root_tab(fm)
    fm._settings.hidden_columns = frozenset({"size"})

    kind_item = next(i for i in sort_by_menu_items(fm) if i["label"]["spans"][0]["text"] == "Kind")
    assert kind_item["id"] == "sort_by:2"  # shifted left from the historical 3

    fm._on_menu_activated(kind_item["id"])

    assert fm.sort_col == 2
    assert fm._active_sort_column_ids()[fm.sort_col] == "kind"


def test_live_grid_with_every_non_name_column_hidden_still_renders(sample_tree):
    fm = FileManager(sample_tree, width=140, height=30)
    fm._settings.column_order = ()

    screen = fm.app.screen()
    assert "alpha" in screen  # still lists rows, just with only a Name column
    assert "Size" not in screen and "Modified" not in screen and "Kind" not in screen
