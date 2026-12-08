"""Gallery view (#129): the View menu's "as Gallery" layout, alongside
`details` ("as List") and `columns` ("as Columns") -- a large preview of
the selected item over a horizontal filmstrip of thumbnails, one per item
in the active tab's own browsed folder (`fm.cursor`). "as Icons" (#49) has
no module here yet, so it has no entry on the View menu's switcher at all
(`keymap.py`'s own "a mode whose view isn't implemented yet stays hidden,
not greyed out" doc) -- this module only ever has to know about the three
modes that exist.

Selection, sort/filter, rename, Get Info, Trash and the context menu are
the same model and commands `details.py`/`app.py` already drive for list
view -- none of those accelerators/menu items check `view_mode` at all, so
they work here unchanged. `fm.selected_file` is the one thing both the
large preview and the highlighted thumbnail read, the same anchor the
side preview pane and Miller columns already share. Only the layout
differs: `app.py`'s own `_on_key` moves the selection one item left/right
along the strip (`FileManager._move_gallery_selection`), the same way
`_move_column_focus` already moves a Miller column's own pin -- there is
no real engine widget here for Left/Right to land on in the first place,
since the filmstrip is a plain `Row` of fixed-width tiles, not a
selectable primitive of its own. `FileManager._focus_grid` gives real
engine focus to nothing at all while `view_mode` is "gallery"
(`_NO_FOCUS_ID`, the same "let `_on_key` see a plain `KeyPressed`" trick
`edit_mode` already relies on) so every key reaches that handler.

Thumbnails reuse `details.preview_leaf`'s own raster-image branch: any
raster MIME type (`details._RASTER_IMAGE_EXCLUDED_MIME`'s exclusions
aside) gets a real `Image` leaf, decoded by the engine straight from the
file's own bytes; everything else (folders, non-raster files) falls back
to the same per-type codicon `details._codicon_glyph` already picks for
the details grid. The `Image` widget's own contract
(`quadraui.wire.Image.fallback_text`'s doc) is what gives this the TUI
degradation the issue asks for -- Kitty-protocol graphics, the half-block
mosaic, or that fallback text, picked by the engine itself from what the
live backend can actually paint -- so this module never has to ask which
terminal it is running in, or paint any of the three differently.

`fm` is a live `FileManager` instance, duck-typed rather than imported --
same convention `chrome.py`/`details.py`/`columns.py`/`ops.py`/
`theme.py`/`native_chrome.py`/`sidebar.py` already use for their own
mixins, to avoid a cycle back into `app.py`."""

from __future__ import annotations

import mimetypes

from quadraui.app import Column, Image, Node, Row, Scroll, Text

from ..fs import Node as FsNode
from . import chrome, details
from .columns import _fixed_col_width_px

GALLERY_PREVIEW_ID = "fm:gallery_preview"
GALLERY_PREVIEW_HEADER_ID = "fm:gallery_preview_header"
GALLERY_SCROLL_ID = "fm:gallery_scroll"
_THUMB_ID_PREFIX = "fm:gallery:thumb:"

# One filmstrip tile's own `Fixed` width/thumbnail height, in the same
# row/column unit `details._fixed_size_px`/`columns._fixed_col_width_px`
# convert from -- character cells on the TUI, the backend's native pixel
# unit elsewhere.
_THUMB_WIDTH_CELLS = 16.0
_THUMB_IMAGE_ROWS = 4.0
_THUMB_LABEL_ROWS = 1.0
_THUMB_LABEL_MAX_CHARS = 14
# Row budget the filmstrip itself costs out of `fm._tree_capacity`'s own
# shared band -- the large preview above it gets whatever's left. One row
# more than the tile's own image+label height: confirmed empirically
# (`App(view=...)` against the installed build), a `scroll` costs one
# extra row of its own on top of its `content`'s height when that content
# is a `row` of `column` tiles, the same "a container costs one row more
# than its content" story `_tree_capacity`'s own doc already tells for a
# `Split`'s drag-handle divider -- give it anything less and the whole
# filmstrip paints as blank space, not a clipped partial tile.
_FILMSTRIP_ROWS = _THUMB_IMAGE_ROWS + _THUMB_LABEL_ROWS + 1.0


def _selected_index(children: list[FsNode], selected: "FsNode | None") -> int | None:
    """`selected`'s own position in `children`, or `None` if it isn't
    among them (nothing selected, or a stale node left over from a
    reload/filter change) -- compared by identity (`is`), never `Node`'s
    generated `__eq__`, the same "a per-row equality walk is an O(rows)
    tree compare, not an O(1) identity check" reasoning #48's own
    membership fix already applies to the details grid's selection
    highlight."""
    if selected is None:
        return None
    for i, child in enumerate(children):
        if child is selected:
            return i
    return None


def _thumb_tile(
    fm,
    node: FsNode,
    *,
    tab: int,
    index: int,
    selected: bool,
    width_px: int,
    image_px: int,
    collisions: frozenset[str],
) -> Node:
    """One filmstrip tile: a thumbnail (a real decoded image for a raster
    file, a codicon otherwise) over its name, `width_px` wide. `selected`
    paints a leading marker in front of the name -- the only highlight a
    plain `Row`/`Column` tile has available; there is no per-tile
    background-color primitive the way a real selectable widget
    (`DataTable`/`List`) gets from the engine's own theme."""
    widget_id = f"{_THUMB_ID_PREFIX}{tab}:{index}"
    glyph = details._codicon_glyph(node)
    mime, _encoding = mimetypes.guess_type(node.name)
    is_raster = (
        not node.is_dir and mime is not None and mime.startswith("image/") and mime not in details._RASTER_IMAGE_EXCLUDED_MIME
    )
    if is_raster:
        media = Image(str(node.path), id=widget_id, fit="Contain", fallback_text=glyph, size={"Fixed": image_px})
    else:
        media = Text(glyph, id=widget_id, size={"Fixed": image_px})
    name = details._display_name(node, show_extensions=fm.show_extensions, collisions=collisions)
    label = details._ellipsize(name, _THUMB_LABEL_MAX_CHARS)
    marker = "▸ " if selected else "  "  # ▸, same width either way so a tile never reflows on selection
    return Column(media, Text(f"{marker}{label}"), size={"Fixed": width_px})


def filmstrip_leaf(fm) -> dict:
    """The `scroll`+`row` subtree: one fixed-width tile per item in
    `fm.cursor`, wrapped in a horizontal `scroll` pinned far enough right
    that the selected tile is always fully visible -- "scrolled
    horizontally to keep the selection visible", the issue's own TUI
    degradation line -- mirroring `columns.columns_leaf`'s identical
    scroll-to-focused-column math."""
    folder = fm.cursor
    if folder.load_error:
        return details.unreadable_leaf(folder, GALLERY_SCROLL_ID)
    children = fm._visible_children(folder)
    strip_height_px = details._fixed_size_px(_FILMSTRIP_ROWS, fm._line_height)
    if not children:
        return Scroll(
            Row(Text("(empty folder)")), id=GALLERY_SCROLL_ID, axis="horizontal", size={"Fixed": strip_height_px}
        )
    collisions = details._extension_collisions(children)
    width_px = _fixed_col_width_px(_THUMB_WIDTH_CELLS, fm._char_width)
    image_px = details._fixed_size_px(_THUMB_IMAGE_ROWS, fm._line_height)
    sel_idx = _selected_index(children, fm.selected_file)
    tab = fm.active_tab
    tiles = [
        _thumb_tile(
            fm, node, tab=tab, index=i, selected=i == sel_idx, width_px=width_px, image_px=image_px, collisions=collisions
        )
        for i, node in enumerate(children)
    ]
    row = Row(*tiles, gap=details._PANE_GAP_PX)
    viewport_px = _fixed_col_width_px(details._grid_pane_width_cells(fm), fm._char_width)
    anchor = sel_idx if sel_idx is not None else 0
    pane_stride_px = width_px + details._PANE_GAP_PX
    anchor_right_px = (anchor + 1) * pane_stride_px - details._PANE_GAP_PX
    offset = max(0.0, float(anchor_right_px - viewport_px))
    return Scroll(row, id=GALLERY_SCROLL_ID, axis="horizontal", offset=offset, size={"Fixed": strip_height_px})


def _gallery_name_header(fm) -> Node:
    """One row naming the selected item above the large preview -- Finder's
    own gallery view keeps a name/size caption over the picture, and
    without it a selected *folder* would paint no name anywhere in the
    content area at all (`details.preview_lines` only ever says "Select a
    file to preview it." for one, never its name). Reuses
    `details._preview_header_parts`/`_ellipsize`/
    `preview_header_name_max_chars` exactly as the side preview pane's own
    header does, just without that header's close (×) control -- there is
    nothing to close here, the large preview is structural, not a
    `preview_visible` toggle."""
    name, size, _mtime = details._preview_header_parts(fm.selected_file)
    name = details._ellipsize(name, details.preview_header_name_max_chars(fm, size))
    text = f"{name} — {size}" if size else name
    header_px = details._fixed_size_px(fm._chrome_line_height, fm._line_height)
    return Text(text, id=GALLERY_PREVIEW_HEADER_ID, size={"Fixed": header_px})


def _gallery_body(fm) -> list:
    """The name header over the large preview (`details.preview_leaf`, the
    exact same renderer the side preview pane uses, full width, under its
    own `GALLERY_PREVIEW_ID` so the two can coexist in one frame -- see
    `preview_leaf`'s own doc) stacked over the filmstrip, which gets
    `_FILMSTRIP_ROWS` fixed and leaves the preview whatever's left of the
    shared row band. Returned as a flat list of `gallery_pane`'s own
    `Column` children, rather than wrapped in a `Column` of its own, only
    to keep that `Column` one level shallower -- unrelated to
    `_FILMSTRIP_ROWS`'s own `+ 1.0`, the actual fix for the filmstrip
    painting blank (see that constant's own doc)."""
    folder = fm.cursor
    if folder.load_error:
        return [details.unreadable_leaf(folder, "fm:gallery_body")]
    header_rows = fm._chrome_line_height / fm._line_height
    preview_rows = max(1, int(fm._tree_capacity() - _FILMSTRIP_ROWS - header_rows))
    preview = details.preview_leaf(fm.selected_file, capacity=preview_rows, id=GALLERY_PREVIEW_ID)
    return [_gallery_name_header(fm), preview, filmstrip_leaf(fm)]


def gallery_pane(fm) -> dict:
    """The body split's second pane while `view_mode == "gallery"`: the
    active tab's own address bar (and tab strip, once more than one tab is
    open) over `_gallery_body`'s own rows instead of the details
    `data_table` -- otherwise identical to `details.details_pane`/
    `columns.columns_pane`, which this mirrors."""
    header_px = details._fixed_size_px(fm._chrome_line_height, fm._line_height)
    i = fm.active_tab
    folder = fm.cursor
    address_bar = chrome.address_bar(fm, i, folder)
    address_bar.layout["size"] = {"Fixed": header_px}
    body = _gallery_body(fm)
    if len(fm.open) <= 1:
        return Column(address_bar, *body, gap=0.0)
    tab_bar = chrome.tab_bar(fm)
    tab_bar.layout["size"] = {"Fixed": header_px}
    return Column(tab_bar, address_bar, *body, gap=0.0)
