"""Miller columns (#50): the View menu's "as Columns" layout, alongside the
existing details "as List" layout `views/details.py` builds -- a `scroll`-
wrapped `row` of `Fixed`-width `list` panes, one per folder level from the
active tab's own browsed folder (`fm.cursor`) down to whichever row is
selected furthest in. JDonaghy/quadraui#2571 is why this couldn't ship
before: a `scroll`+`row`/`column` of `list`/`data_table` children ignored
their own `size` hint and the row never overflowed, so `scroll`'s own
`offset` had no effect either.

The column chain needs no state of its own: `fm.selected_file`'s `Node.parent`
chain, walked back up to `fm.cursor`, already names every folder level and
which row is selected in it (`_column_chain` below) -- the same single field
list view already keeps as the anchor the preview pane reads. Picking a
different row at some depth drops every deeper column for free: nothing
points at what used to be selected past it any more.

Scope, deliberately smaller than the details grid: a plain `List`, not the
sortable/filterable/multi-select `data_table` -- Finder's own column view
shares one sort order across every column (the View menu, which this app has
no per-column equivalent of) rather than giving each its own, so this follows
that instead of inventing one. `fm.sort_col`/`fm.sort_reverse`/
`fm.filter_text` (all global, same as the details grid) still order and
narrow every column's rows; multi-select/rename/column-resize are details-
grid-only for now.

`fm` is a live `FileManager` instance, duck-typed rather than imported --
same convention `chrome.py`/`details.py`/`ops.py`/`theme.py`/
`native_chrome.py`/`sidebar.py` already use for their own mixins, to avoid a
cycle back into `app.py`."""

from __future__ import annotations

from quadraui.app import Column, List, Row, Scroll

from ..fs import Node
from ..theme import _styled_text
from . import chrome, details
from .sidebar import FILE_ICON, FOLDER_ICON

_COLUMN_ID_PREFIX = "fm:col:"
COLUMNS_SCROLL_ID = "fm:columns_scroll"

# Each column's own `Fixed` width is this fraction of the whole columns
# pane (`details._grid_pane_width_cells`) -- narrow enough that Finder's
# usual "2-3 columns visible by default" shape shows on an ordinary
# viewport, wide enough a typical name doesn't truncate immediately.
_COLUMN_WIDTH_FRACTION = 1.0 / 3.0
_MIN_COLUMN_WIDTH_CELLS = 18.0
_NATIVE_MIN_COLUMN_WIDTH_CELLS = 26.0  # x the nominal 8px cell = 208px


def _column_chain(fm) -> list[Node]:
    """The selected node at each folder level below `fm.cursor`, shallowest
    first: `fm.selected_file` and every one of its ancestors down to (not
    including) `fm.cursor` itself. Empty while nothing's selected in the
    browsed folder yet, or once a sidebar click/breadcrumb/Back/Forward
    cleared or re-anchored the selection to a direct child of the new
    `fm.cursor` (every one of those routes through `_navigate`, which
    never selects anything deeper than one level under the folder it
    lands on) -- so this never has to special-case "stale" chain entries
    left over from a previous folder. Also empty, rather than every
    ancestor up to the filesystem root, on the one case that can still
    reach here: `selected_file` not a descendant of `cursor` at all (a
    stale node left over across an fs-watch reload or a `_node_for`
    re-resolution) -- the walk falls off the root (`node.parent is None`)
    without ever meeting `cursor`, caught below before `chain` is kept."""
    chain: list[Node] = []
    node = fm.selected_file
    while node is not None and node is not fm.cursor:
        chain.append(node)
        node = node.parent
    if node is not fm.cursor:
        return []
    chain.reverse()
    return chain


def _column_folders(fm) -> list[Node]:
    """Every folder this frame paints a column for: `fm.cursor` itself,
    then each directory in `_column_chain` -- stopping (inclusive) at the
    first one that failed to load (`_column_leaf` paints its error the
    same way `details.grid_leaf` does for the active tab itself) or
    (exclusive) at the first selected row that is a file, since a file has
    no children of its own to show as a further column -- the preview
    pane already shows it instead, same as a list-view click."""
    folders = [fm.cursor]
    for node in _column_chain(fm):
        if not node.is_dir:
            break
        folders.append(node)
        if node.load_error:
            break
    return folders


def focused_depth(fm) -> int:
    """The column depth that currently holds (or should hold) real engine
    focus: `fm.column_focus_depth` clamped into `[0, last column]` -- the
    pin `_select_column`/`_activate_column` set to the column that sent
    the event, or `model._DEEPEST_COLUMN_DEPTH` (clamping straight down to
    the last column) before anything's pinned it, or once `_navigate`
    resets it. Clamping here, not where the pin is set, is what makes a
    stale pin from a column that no longer exists (a sibling reload, a
    `_navigate` that shrank the chain) harmless: it just falls back to
    deepest."""
    last = len(_column_folders(fm)) - 1
    return max(0, min(fm.column_focus_depth, last))


def focus_id(fm) -> str:
    """The widget id of whichever column `focused_depth` names -- what
    `FileManager._focus_grid` points real engine focus at while
    `view_mode == "columns"`, the same role `fm:grid:<tab>` plays in list
    view."""
    return f"{_COLUMN_ID_PREFIX}{focused_depth(fm)}"


def _column_width_cells(fm) -> float:
    """Width (character cells on the TUI; the backend's native unit --
    pixels -- elsewhere, same convention `details._grid_pane_width_cells`
    documents) of one column's own `Fixed` pane."""
    # Finder's columns are ~200pt wide whatever the window: on native (stale
    # viewport, see quadraui#3717) the fractional width came out far narrower.
    minimum = _NATIVE_MIN_COLUMN_WIDTH_CELLS if fm.pixel_badges else _MIN_COLUMN_WIDTH_CELLS
    return max(minimum, details._grid_pane_width_cells(fm) * _COLUMN_WIDTH_FRACTION)


def _fixed_col_width_px(value_cells: float, char_width: float) -> int:
    """Mirrors `details._fixed_size_px`, the vertical analog this app
    already uses for a `Column`/`Row` child's `size={"Fixed": px}`: that
    field is typed `u16` and read by the engine as a nominal *wire pixel*
    count (`details._fixed_size_px`'s own doc), not already the
    viewport's own native horizontal unit `value_cells` arrives in
    (`_column_width_cells`'s own doc) -- unchanged on a real pixel
    backend (`char_width > 1.0`, where a cell already *is* a wire pixel),
    scaled up by the engine's own nominal column width on the TUI, where
    `value_cells` is a bare column count instead."""
    if char_width > 1.0:
        return round(value_cells)
    return round(value_cells * details._NOMINAL_CELL_PX_WIDTH)


def _list_item(node: Node, collisions: frozenset[str], *, show_extensions: bool) -> dict:
    """One `ListItem`: a folder/file icon (the same `sidebar.FOLDER_ICON`/
    `FILE_ICON` the places tree paints, not the details grid's own
    per-file-type codicon -- Finder's own column rows don't distinguish
    file *kinds* by icon either, just folder vs. plain document) before
    the row's display name (`details._display_name`, so toggling Show
    Filename Extensions affects every view mode the same way)."""
    name = details._display_name(node, show_extensions=show_extensions, collisions=collisions)
    return {"icon": FOLDER_ICON if node.is_dir else FILE_ICON, "text": _styled_text(name)}


def _column_leaf(
    fm, folder: Node, depth: int, selected: Node | None, *, has_focus: bool, width_px: int
) -> dict:
    """The `list` (or, for a folder that failed to load, `unreadable_leaf`)
    subtree for the column at `depth` showing `folder`'s own children.
    `on_select` drills into (or out of) the next column -- a plain click,
    or `j`/`k`/arrow moving the keyboard selection, same `List` doc
    `fm:col:0`'s own has_focus governs, true only for the one column
    `focused_depth` names (`columns_leaf`'s own caller), not always the
    deepest one -- `FileManager._select_column` pins that depth to
    whichever column sent the event, so a column of folders can be walked
    all the way down with the keyboard instead of focus skipping ahead to
    the new deepest column on every press. `on_activate` (double-click, or
    Enter once this holds engine focus) opens the row the same way a
    list-view double-click does. Both run through `App._dispatch`, before
    `FileManager._handle` ever sees the event (same as
    `chrome.address_bar`'s own `on_segment_click`), so each must run
    `fm._after_event()` itself -- see that method's own doc."""
    widget_id = f"{_COLUMN_ID_PREFIX}{depth}"
    if folder.load_error:
        return details.unreadable_leaf(folder, widget_id)
    children = fm._visible_children(folder)
    collisions = details._extension_collisions(children)
    selected_idx = children.index(selected) if selected is not None and selected in children else 0

    def on_select(idx: int) -> None:
        fm._select_column(folder, idx, depth)
        fm._after_event()

    def on_activate(idx: int) -> None:
        fm._activate_column(folder, idx, depth)
        fm._after_event()

    return List(
        [_list_item(child, collisions, show_extensions=fm.show_extensions) for child in children],
        id=widget_id,
        selected=selected_idx,
        has_focus=has_focus and fm.table_focus and fm.edit_mode is None,
        on_select=on_select,
        on_activate=on_activate,
        size={"Fixed": width_px},
    )


def columns_leaf(fm) -> dict:
    """The `scroll`+`row` subtree: every column `_column_folders` names,
    each a `Fixed`-width pane (`_column_width_cells`) side by side, wrapped
    in a horizontal `scroll` pinned far enough right that the *focused*
    column (`focused_depth`, usually but not always the deepest/newest
    one -- Left/Right, `FileManager._move_column_focus`, can move it
    shallower without dropping any deeper column) is always fully visible
    -- "scroll as you drill down" (#50's own acceptance line), extended to
    "scroll back as you walk back out" so the focused column is never
    off-screen. Always recomputed from the current column count rather
    than tracked as its own piece of `Model` state, so a user's own mid-
    column wheel-scroll doesn't persist across the next event; this is a
    stretch-goal limitation, not a bug this issue's own acceptance line
    asks to fix."""
    folders = _column_folders(fm)
    chain = _column_chain(fm)
    width_cells = _column_width_cells(fm)
    width_px = _fixed_col_width_px(width_cells, fm._char_width)
    focused = focused_depth(fm)
    panes = [
        _column_leaf(
            fm,
            folder,
            depth,
            chain[depth] if depth < len(chain) else None,
            has_focus=depth == focused,
            width_px=width_px,
        )
        for depth, folder in enumerate(folders)
    ]
    row = Row(*panes, gap=details._PANE_GAP_PX)
    viewport_px = _fixed_col_width_px(details._grid_pane_width_cells(fm), fm._char_width)
    pane_stride_px = width_px + details._PANE_GAP_PX
    focused_right_px = (focused + 1) * pane_stride_px - details._PANE_GAP_PX
    offset = max(0.0, float(focused_right_px - viewport_px))
    return Scroll(row, id=COLUMNS_SCROLL_ID, axis="horizontal", offset=offset)


def columns_pane(fm) -> dict:
    """The body split's second pane while `view_mode == "columns"`: the
    active tab's own address bar (and tab strip, once more than one tab is
    open) over `columns_leaf` instead of the details `data_table` --
    otherwise identical to `details.details_pane`, which this mirrors."""
    header_px = details._fixed_size_px(fm._chrome_line_height, fm._line_height)
    i = fm.active_tab
    folder = fm.cursor
    address_bar = chrome.address_bar(fm, i, folder)
    address_bar.layout["size"] = {"Fixed": details.toolbar_px(fm)}
    grid = columns_leaf(fm)
    if len(fm.open) <= 1:
        return Column(address_bar, grid, gap=0.0)
    tab_bar = chrome.tab_bar(fm)
    tab_bar.layout["size"] = {"Fixed": header_px}
    return Column(tab_bar, address_bar, grid, gap=0.0)
