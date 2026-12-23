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

Thumbnails reuse `details.preview_leaf`'s own raster-image test
(`icons.is_raster_image`): any raster MIME type it covers gets a real
`Image` leaf, decoded by the engine straight from the file's own bytes;
everything else (folders, non-raster files) falls back
to the same per-type codicon `details._codicon_glyph` already picks for
the details grid. The `Image` widget's own contract
(`quadraui.wire.Image.fallback_text`'s doc) is what gives this the TUI
degradation the issue asks for -- Kitty-protocol graphics, the half-block
mosaic, or that fallback text, picked by the engine itself from what the
live backend can actually paint -- so this module never has to ask which
terminal it is running in, or paint any of the three differently. Every
such `Image` also carries `icons.raster_image_dimensions(node)` as its own
`intrinsic_size`: a real raster file's header bytes, read (never decoded)
cheaply enough to afford every frame, which works around
JDonaghy/quadraui#3618 -- a backend painting the real decode before it
knows the image's own aspect ratio otherwise stretches it to whatever
square-ish box `Image` guessed up front.

A tile's own media/label leaves both carry `_THUMB_ID_PREFIX`-prefixed
ids (`_thumb_tile`'s own doc); `app.py`'s `_dispatch` resolves a raw
`MouseUp`/`DoubleClick` landing on either one (`thumb_node_for_widget`
below) into the same select-on-click/open-on-double-click behaviour a
details-table row already gives a plain click, since neither `Column`
nor `Text`/`Image` is an engine-interactive node kind of its own -- see
`thumb_node_for_widget`'s own doc for why a raw mouse event, not a
typed node callback, is the only seam available for one.

`filmstrip_leaf` only ever builds the tiles within (plus a one-viewport
margin either side of) `fm._gallery_scroll_offset` -- this module's own
state, kept current by `app.py`'s own `_dispatch` from a real wheel/
scrollbar move, not a value read back from the engine every frame --
padded out to the same total width with two plain, idless spacer nodes
so the `scroll`'s own content width (hence its scrollbar) still reflects
every item, not just the ones actually built. A folder of 3,000 files
this way costs a small, viewport-sized multiple of real tile nodes per
frame, not 3,000.

`fm._gallery_scroll_offset` is passed as `Scroll`'s own `offset` on
*every* render -- a fully app-owned position, the same story `self.scroll`
already tells for the sidebar tree, rather than the typed `Scroll` node's
usual "omit it, the engine owns the position" uncontrolled default every
other `Scroll` in this app (`columns.columns_leaf`'s) still relies on.
Snapped to reveal the selection on the one render `fm.selected_file` just
changed (`fm._gallery_scroll_anchor`, compared by identity); left exactly
where `app.py`'s own `_dispatch` last set it from a real wheel/scrollbar
move every other render, instead of being overwritten back to the
selection's own position every frame the way this used to be.

Going fully app-owned here, rather than leaving `Scroll` uncontrolled the
way `columns.columns_leaf` still does, works around a real quadraui gap:
once *any* descendant leaf under the pointer carries its own id (every
thumbnail's own media/label need one, for click-to-select/double-click-
to-activate above), a mouse-wheel `Scroll` event over it resolves
`scroll["widget"]` to that leaf -- `Image`/`Text`, both `non_interactive!`
-- instead of bubbling to the nearest scrollable ancestor, and the
engine's own uncontrolled scroll position never moves at all (confirmed
empirically against the installed build: a wheel event square on a
thumbnail's own label never shows up as a `ScrollOffsetChanged`, nor
moves the painted frame, even though the identical event over the bare
gap between two tiles does). `app.py`'s own `_dispatch` reads the wheel's
own `delta` directly and applies it to `fm._gallery_scroll_offset` itself
(`clamp_scroll_offset`) whenever `scroll["widget"]` is either this
module's own `GALLERY_SCROLL_ID` or any `_THUMB_ID_PREFIX`-prefixed id,
so a wheel scroll over a thumbnail still moves the strip -- a scrollbar
drag/click still resolves `scroll["widget"]` to `GALLERY_SCROLL_ID`
directly (the scrollbar's own screen region never overlaps a tile), and
still reports back through a real `ScrollOffsetChanged` either way, which
`app.py`'s own handler folds into the same `fm._gallery_scroll_offset`.

`fm` is a live `FileManager` instance, duck-typed rather than imported --
same convention `chrome.py`/`details.py`/`columns.py`/`ops.py`/
`theme.py`/`native_chrome.py`/`sidebar.py` already use for their own
mixins, to avoid a cycle back into `app.py`.

Finder-parity notes (the second pass over this module):

- *Scroll unit.* Tile widths/gaps/the viewport are nominal wire pixels
  (`_fixed_col_width_px`), but `Scroll.offset`, `ScrollOffsetChanged.new_offset`
  and `app.py`'s wheel delta are the engine's *scroll* unit: character cells
  on the TUI, pixels natively. `_scroll_per_px` converts; everything stored in
  `fm._gallery_scroll_offset` is in scroll units. (Before this, the TUI strip
  was handed an offset 8x too large and painted scrolled to the very end,
  hiding the selected tile.)
- *Tiles* are a centred media block (a decoded image, an OS icon, or
  `file_icon`'s box-drawing badge) over up to two centred label rows
  (`details._wrap_name`: long names wrap, the last row is middle-ellipsized so
  the extension survives). The selected tile is painted with the theme's
  selection colours on its label rows (padded to the full tile width so it
  reads as a bar) and a bold badge -- no `>` text marker. A true filled card
  needs quadraui's container-fill support (JDonaghy/quadraui#3649); this
  ships the label-bar form that works on the pinned build.
- *Selection.* Gallery always has a selection (Finder's own behaviour):
  `FileManager._ensure_gallery_selection` selects the first item on entering
  the mode or a new folder.
- *Spacing.* The large preview is inset by `details._SPACE_LG` horizontally
  and one blank row separates it from the strip. With the inspector showing
  (`views.inspector`) the name header is dropped -- the inspector names the
  file.
"""

from __future__ import annotations

import math

from quadraui.app import Column, Node, Row, Scroll, StatusBar, Text

from .. import preview_content
from ..fs import Node as FsNode
from ..icons import is_raster_image
from ..theme import _CONTENT_DARK, _CONTENT_LIGHT, _STATUS_DARK_BG
from . import chrome, details, file_icon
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
_THUMB_LABEL_ROWS = 2.0
# Characters per label row: the tile's width less one cell of margin each side.
_THUMB_LABEL_CHARS = 14
_THUMB_TILE_CHARS = 16  # tile width in cells
# Row budget the filmstrip itself costs out of `fm._tree_capacity`'s own
# shared band -- the large preview above it gets whatever's left. One row
# more than the tile's own image+label height: confirmed empirically
# (`App(view=...)` against the installed build), a `scroll` costs one
# extra row of its own on top of its `content`'s height when that content
# is a `row` of `column` tiles, the same "a container costs one row more
# than its content" story `_tree_capacity`'s own doc already tells for a
# `Split`'s drag-handle divider -- give it anything less and the whole
# filmstrip paints as blank space, not a clipped partial tile. This is the
# one place the strip's height is computed: `_gallery_body`'s
# `preview_rows`, `filmstrip_leaf`'s own `Fixed` height and
# `FileManager._tree_capacity`'s callers all read it.
_FILMSTRIP_ROWS = _THUMB_IMAGE_ROWS + _THUMB_LABEL_ROWS + 1.0
# Blank rows between the large preview and the strip.
_PREVIEW_GAP_ROWS = 1.0


def _scroll_per_px(fm) -> float:
    """Scroll units per nominal wire pixel: `1 / _NOMINAL_CELL_PX_WIDTH`
    (one cell = 8 nominal px) on the TUI, `1.0` on a real pixel backend --
    the same `char_width > 1.0` means "pixels" convention
    `columns._fixed_col_width_px` uses."""
    return 1.0 / details._NOMINAL_CELL_PX_WIDTH if fm._char_width <= 1.0 else 1.0


def _geometry(fm) -> tuple[int, float, float, float]:
    """`(tile_width_px, gap_px, stride_px, viewport_px)`, all nominal wire
    pixels -- layout units, *not* scroll units (`_scroll_per_px`)."""
    width_px = _fixed_col_width_px(_THUMB_WIDTH_CELLS, fm._char_width)
    gap_px = details._PANE_GAP_PX
    viewport_px = _fixed_col_width_px(details._grid_pane_width_cells(fm), fm._char_width)
    return width_px, gap_px, width_px + gap_px, float(viewport_px)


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


def selection_colors(fm) -> tuple[dict, dict]:
    """`(fg, bg)` of a selected tile's label bar, matching the OS light/dark
    palette `fm._status_bg` already tracks."""
    if fm._status_bg == _STATUS_DARK_BG:
        return {"r": 255, "g": 255, "b": 255, "a": 255}, {"r": 38, "g": 79, "b": 120, "a": 255}
    return {"r": 20, "g": 20, "b": 20, "a": 255}, {"r": 173, "g": 214, "b": 255, "a": 255}


def content_color(fm) -> dict:
    """The panes' own background colour, as the RGBA dict a `StatusBarSegment`
    needs (it has no "transparent"): a label painted with it is invisible
    against the pane, so only the selected bar shows."""
    r, g, b = _CONTENT_DARK if fm._status_bg == _STATUS_DARK_BG else _CONTENT_LIGHT
    return {"r": r, "g": g, "b": b, "a": 255}


def _native_label_row(fm, node: FsNode, label_id: str, text: str, *, selected: bool, sel_fg: dict, sel_bg: dict) -> Node:
    """One tile label row on a native window as a typed one-row `StatusBar`:
    unlike a content-sized text leaf it is never re-wrapped (the engine
    measures those narrower than it paints them and auto-scroll then shows
    only the last fragment), and a click selects the tile."""
    segment = chrome._segment(fm, text)
    segment["fg"], segment["bg"] = (sel_fg, sel_bg) if selected else (fm._status_fg, content_color(fm))

    def on_click(_clicked: str) -> None:
        fm._select_detail(fm._row_id(node))
        fm._after_event()

    row = StatusBar([segment], [], id=label_id, on_segment_click=on_click)
    row.layout["size"] = {"Fixed": details._fixed_size_px(1.0, fm._line_height)}
    return row


def _label_chars(fm, width_px: float) -> int:
    """Characters of a tile label that fit `width_px` (minus a one-cell
    margin each side). Native reports `char_width` in pixels (wider than the
    nominal 8px TUI cell), so a fixed budget overflows there and the engine
    re-wraps the tail with `↳`."""
    live = getattr(fm, "_live_char_width", 0.0)
    if live > 0.0:
        # The real per-frame advance the backend gave `view(ctx)` (the tile's
        # `Fixed` width is in that same unit): exact, no guessing.
        return max(4, min(_THUMB_LABEL_CHARS, int(width_px / live) - 2))
    unit = fm._char_width if fm._char_width > 1.0 else details._NOMINAL_CELL_PX_WIDTH
    return max(4, min(_THUMB_LABEL_CHARS, int(width_px / unit * details.native_text_fit(fm)) - 2))


def _label_lines(name: str, chars: int = _THUMB_LABEL_CHARS) -> list[str]:
    """`name` wrapped onto `_THUMB_LABEL_ROWS` centred rows, each at most
    `_THUMB_LABEL_CHARS` wide; padded with empty rows so every tile is the
    same height."""
    rows = int(_THUMB_LABEL_ROWS)
    lines = details._wrap_name(name, chars, rows)
    return lines + [""] * (rows - len(lines))


def _visible_chars(left_px: float, width_px: float, offset_px: float, viewport_px: float, px_per_char: float) -> int:
    """How many of a tile's `_THUMB_TILE_CHARS` columns the viewport
    `[offset_px, offset_px + viewport_px]` still shows -- see `_thumb_tile`.
    The engine does not clip a half-scrolled tile: it *squeezes* it into the
    width still visible (at either edge), re-wrapping any line wider than
    that, so text is cut to what shows (one column less than the visible
    width, since a line that exactly fills the squeezed tile wraps too)."""
    right = min(left_px + width_px, offset_px + viewport_px)
    left = max(left_px, offset_px)
    visible = int((right - left) / px_per_char)
    if visible < _THUMB_TILE_CHARS:
        visible -= 1
    return max(1, min(_THUMB_TILE_CHARS, visible))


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
    visible_chars: int = _THUMB_TILE_CHARS,
) -> Node:
    """One filmstrip tile: media (`file_icon.thumb_media` -- a decoded
    image, an OS icon, or a per-type badge) over its name on up to two
    centred rows, `width_px` wide. `selected` paints the label rows in the
    theme's selection colours, padded to the whole tile width so they read as
    a bar -- a plain `Column` has no per-tile background of its own.

    Every leaf (the media and both label rows) gets a
    `_THUMB_ID_PREFIX`-prefixed id (`thumb_node_for_widget`'s own doc on
    why): clicking the picture or either row of its name all resolve to the
    same tile.

    The media column and both label rows are centred by the tile `Column`'s
    own `align: center` (leading spaces would be trimmed by the engine's
    wrapping). `visible_chars` is how many of the tile's `_THUMB_TILE_CHARS`
    columns lie inside the strip's viewport: the engine re-wraps a text leaf
    to the width left at a viewport edge (a `Text` clipped there paints its
    tail again on the next row, `↳`), so a partly-visible tile's text is cut
    to what shows instead -- no wrapped tail over the row below."""
    widget_id = f"{_THUMB_ID_PREFIX}{tab}:{index}"
    media = file_icon.thumb_media(
        fm,
        node,
        rows=int(_THUMB_IMAGE_ROWS),
        image_px=image_px,
        widget_id=widget_id,
        selected=selected,
        max_chars=visible_chars,
    )
    name = details._display_name(node, show_extensions=fm.show_extensions, collisions=collisions)
    label_rows = []
    fg, bg = selection_colors(fm)
    chars = _label_chars(fm, width_px)
    native = fm.pixel_badges
    for n, line in enumerate(_label_lines(name, chars)):
        label_id = f"{widget_id}:label" if n == 0 else f"{widget_id}:label{n + 1}"
        if native:
            # A content-sized text leaf is measured narrower than it paints on
            # a native window, so it wraps and auto-scroll shows only its last
            # fragment (a lone "e", or a blank bar). The tile stretches its
            # children to its full width instead, and the label is centred by
            # padding to that width -- it cannot wrap, and a selected bar spans
            # the whole tile.
            text = line.center(chars + 2) if line else " " * (chars + 2)
        else:
            # A selected label gets one space of bar either side of the name;
            # an empty second row stays empty (no stray bar under a one-row name).
            text = f" {line} " if selected and line else line
        if native:
            label_rows.append(_native_label_row(fm, node, label_id, text, selected=selected, sel_fg=fg, sel_bg=bg))
            continue
        leaf = Text(text[:visible_chars] or " ", id=label_id)
        if selected and line:
            leaf.layout["style"] = {"fg": fg, "bg": bg}
        label_rows.append(leaf)
    tile = Column(media, *label_rows, size={"Fixed": width_px})
    # Row/Column cross-axis alignment is quadraui#1866; the raw `align` layout
    # key is what the engine reads today. Images inside list rows: #3650.
    tile.layout["align"] = "stretch" if native else "center"
    return tile


def thumb_node_for_widget(fm, widget_id: object) -> "FsNode | None":
    """The filmstrip item `widget_id` (a `MouseUp`/`DoubleClick` event's own
    `widget` field, see `app.py`'s `_dispatch`) names, or `None` if it isn't
    one of this frame's own thumbnail ids at all (some other widget), names
    a stale tab (the active tab changed between the click landing and this
    event reaching here), or is out of range of that tab's own current
    filmstrip (a reload/filter/sort change narrowed it since the frame that
    painted this id) -- the same "resolved id, bounds-checked against *now*"
    contract `FileManager._row_for_id` already follows for every other
    click-driven selection in this app.

    A raw `MouseUp`/`DoubleClick`'s own `widget` is the only seam available
    for this at all: neither `Column` (the tile's own wrapper, `_thumb_tile`)
    nor `Text`/`Image` (its two leaves) is an engine-interactive node kind
    with a click event of its own (`Button`/`IconGrid`/`List`/`DataTable`
    and friends are -- see this module's own doc on why `IconGrid` isn't a
    fit here) -- but the engine still hit-tests *every* leaf with an id
    against an incoming pointer event and reports whichever one the pointer
    landed on as that event's own `widget`, interactive or not. `_thumb_tile`
    gives both its media and label leaf one of these ids for exactly that
    reason."""
    if not isinstance(widget_id, str) or not widget_id.startswith(_THUMB_ID_PREFIX):
        return None
    rest = widget_id[len(_THUMB_ID_PREFIX) :]
    parts = rest.split(":")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    tab, index = int(parts[0]), int(parts[1])
    if tab != fm.active_tab:
        return None
    children = fm._visible_children(fm.cursor)
    if not 0 <= index < len(children):
        return None
    return children[index]


def _window_spacer(tile_count: int, stride_px: float, gap_px: float) -> Node:
    """A plain, idless `Column` standing in for `tile_count` tiles
    `filmstrip_leaf` chose not to build -- `tile_count * stride_px -
    gap_px` wide, the exact width `tile_count` real tiles plus the
    `tile_count - 1` gaps between them would have cost, so the `Row`'s one
    real gap on either side of this spacer (to whichever real tile comes
    next) lands the window's first built tile at exactly the x position it
    would have painted at among the full, unwindowed set. Only ever called
    with `tile_count >= 1` (`filmstrip_leaf` skips the spacer outright
    otherwise) -- `tile_count * stride_px - gap_px` is still well-defined at
    1 (one tile's own `width_px`, no gap left over), just not meaningful at
    0, where there is no "one gap between them" to subtract in the first
    place."""
    return Column(size={"Fixed": max(0, int(tile_count * stride_px - gap_px))})


def _content_width_px(tile_count: int, stride_px: float, gap_px: float) -> float:
    """The filmstrip's own full content width: `tile_count` tiles plus the
    `tile_count - 1` gaps between them, `0.0` for an empty folder (there is
    no "one gap fewer than the tile count" to subtract at all there)."""
    return max(0.0, tile_count * stride_px - gap_px) if tile_count else 0.0


def _window_spacer(tile_count: int, stride_px: float, gap_px: float) -> Node:
    """A plain, idless `Column` standing in for `tile_count` tiles
    `filmstrip_leaf` chose not to build -- `tile_count * stride_px -
    gap_px` wide, the exact width `tile_count` real tiles plus the
    `tile_count - 1` gaps between them would have cost, so the `Row`'s one
    real gap on either side of this spacer (to whichever real tile comes
    next) lands the window's first built tile at exactly the x position it
    would have painted at among the full, unwindowed set. Only ever called
    with `tile_count >= 1` (`filmstrip_leaf` skips the spacer outright
    otherwise) -- `tile_count * stride_px - gap_px` is still well-defined at
    1 (one tile's own `width_px`, no gap left over), just not meaningful at
    0, where there is no "one gap between them" to subtract in the first
    place."""
    return Column(size={"Fixed": max(0, int(tile_count * stride_px - gap_px))})


def _content_width_px(tile_count: int, stride_px: float, gap_px: float) -> float:
    """The filmstrip's own full content width: `tile_count` tiles plus the
    `tile_count - 1` gaps between them, `0.0` for an empty folder (there is
    no "one gap fewer than the tile count" to subtract at all there)."""
    return max(0.0, tile_count * stride_px - gap_px) if tile_count else 0.0


def clamp_scroll_offset(fm, offset: float) -> float:
    """`offset` (scroll units) clamped into `fm.cursor`'s own current
    filmstrip bounds -- `[0, content width - viewport width]`, `0.0` for a
    folder with nothing to scroll. `app.py`'s own `_dispatch` is the only
    outside caller: a raw mouse-wheel `Scroll` event (`views.gallery`'s own
    module doc on why this module owns the result, rather than the typed
    `Scroll` node's own uncontrolled position, once a thumbnail's own
    clickable id is in the way) has no clamp of its own to apply a delta
    against."""
    folder = fm.cursor
    if folder.load_error:
        return 0.0
    children = fm._visible_children(folder)
    if not children:
        return 0.0
    _width_px, gap_px, stride_px, viewport_px = _geometry(fm)
    max_offset_px = max(0.0, _content_width_px(len(children), stride_px, gap_px) - viewport_px)
    return max(0.0, min(float(offset), max_offset_px * _scroll_per_px(fm)))


def reveal_offset(fm, index: int, count: int, current: float) -> float:
    """The scroll offset (scroll units) that brings tile `index` fully into
    view with the least movement from `current`: unchanged if it is already
    fully visible, else its left edge flush left (it was off to the left) or
    its right edge (plus one gap of slack, unless it is the last tile) flush
    right. Clamped to the strip's bounds."""
    width_px, gap_px, stride_px, viewport_px = _geometry(fm)
    per_px = _scroll_per_px(fm)
    current_px = current / per_px
    left_px = index * stride_px
    right_px = left_px + width_px + (gap_px if index < count - 1 else 0.0)
    if left_px < current_px:
        target_px = left_px
    elif right_px > current_px + viewport_px:
        target_px = right_px - viewport_px
    else:
        target_px = current_px
    return clamp_scroll_offset(fm, target_px * per_px)


def _strip_key(fm) -> tuple:
    """What the strip's own scroll snap is keyed on: the selected node, the
    folder being browsed and the tab -- any of them changing (a folder
    reload swaps the `Node`s, entering a folder, a tab switch) re-reveals the
    selection, not just a selection change."""
    return (fm.selected_file, fm.cursor, fm.active_tab)


def _strip_key_changed(fm) -> bool:
    prev = fm._gallery_scroll_anchor
    if not isinstance(prev, tuple):
        return True
    cur = _strip_key(fm)
    return any(a is not b for a, b in zip(prev, cur)) or len(prev) != len(cur)


def filmstrip_leaf(fm) -> dict:
    """The `scroll`+`row` subtree: one fixed-width tile per item in
    `fm.cursor`'s own filmstrip window (`_window_spacer`'s own doc), padded
    back out to every item's full width with up to two spacer nodes so the
    `scroll`'s own content -- hence its scrollbar -- still spans the whole
    folder. `fm._gallery_scroll_offset` is this module's own state (in
    *scroll units*, the module doc's first note), not the typed `Scroll`
    node's uncontrolled position (this module's own doc on why): passed as
    `offset` on *every* render, snapped to reveal the selection on the one
    render `_strip_key` changed (selection, folder or tab, compared by
    identity), left exactly as `app.py`'s own `_dispatch` last set it from
    a real wheel/scrollbar move every other render."""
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
    width_px, gap_px, stride_px, viewport_px = _geometry(fm)
    image_px = details._fixed_size_px(_THUMB_IMAGE_ROWS, fm._line_height)
    sel_idx = _selected_index(children, fm.selected_file)
    tab = fm.active_tab
    per_px = _scroll_per_px(fm)

    # A real selection/folder/tab change is the one event this snaps the
    # scroll to -- every other render just keeps `fm._gallery_scroll_offset`
    # exactly as a real wheel/scrollbar move last left it.
    if _strip_key_changed(fm):
        anchor = sel_idx if sel_idx is not None else 0
        fm._gallery_scroll_offset = reveal_offset(fm, anchor, len(children), fm._gallery_scroll_offset)
        fm._gallery_scroll_anchor = _strip_key(fm)
    offset = fm._gallery_scroll_offset
    offset_px = offset / per_px

    # The tile window: whatever's within one viewport-width's margin of the
    # offset either side, so an ordinary wheel/scrollbar move never has to
    # wait a frame for the tile it just revealed to pop in, and the
    # selected tile stays built even if it's scrolled further than that out
    # of view (so its highlight never just vanishes out from under a
    # still-valid selection).
    margin = max(1, math.ceil(viewport_px / stride_px)) if stride_px > 0 else 1
    first_visible = int(offset_px // stride_px) if stride_px > 0 else 0
    last_visible = int((offset_px + viewport_px) // stride_px) if stride_px > 0 else 0
    start = max(0, first_visible - margin)
    end = min(len(children), last_visible + margin + 1)
    if sel_idx is not None:
        start = min(start, sel_idx)
        end = max(end, sel_idx + 1)

    tiles: list[Node] = []
    if start > 0:
        tiles.append(_window_spacer(start, stride_px, gap_px))
    px_per_char = max(1.0, width_px / _THUMB_TILE_CHARS)
    tiles.extend(
        _thumb_tile(
            fm,
            node,
            tab=tab,
            index=i,
            selected=i == sel_idx,
            width_px=width_px,
            image_px=image_px,
            collisions=collisions,
            visible_chars=_visible_chars(i * stride_px, width_px, offset_px, viewport_px, px_per_char),
        )
        for i, node in enumerate(children[start:end], start=start)
    )
    if end < len(children):
        tiles.append(_window_spacer(len(children) - end, stride_px, gap_px))

    row = Row(*tiles, gap=gap_px)
    return Scroll(row, id=GALLERY_SCROLL_ID, axis="horizontal", offset=offset, size={"Fixed": strip_height_px})


def _gallery_name_header(fm) -> Node:
    """One row naming the selected item above the large preview -- Finder's
    own gallery view keeps a name/size caption over the picture, and
    without it a selected *folder* would paint no name anywhere in the
    content area at all (`details.preview_lines` only ever says "Select a
    file to preview it." for one, never its name). Only painted when the
    inspector (`views.inspector`) isn't showing -- it names the file
    itself. The name gets the whole pane width less its own size text
    (`details.preview_header_name_max_chars` budgets for the *side
    preview's* narrow column, which truncated names with room to spare
    here)."""
    name, size, _mtime = details._preview_header_parts(fm.selected_file)
    pane_chars = int(details._grid_pane_width_cells(fm) / max(1.0, fm._char_width))
    budget = max(8, pane_chars - (len(size) + 6 if size else 4))
    name = details._ellipsize(name, budget)
    text = f"{name} — {size}" if size else name
    header_px = details._fixed_size_px(fm._chrome_line_height, fm._line_height)
    return Text(text, id=GALLERY_PREVIEW_HEADER_ID, size={"Fixed": header_px})


def _wants_big_icon(node: "FsNode | None") -> bool:
    """Whether the large preview should be a big file icon (Finder's
    Gallery for a folder/app/archive/disk image) rather than text: a
    folder, an archive, or a file whose head looks binary. A raster image
    keeps its picture, a text file its content, no selection its hint."""
    if node is None:
        return False
    if node.is_dir:
        return True
    if not node.path.is_file() or is_raster_image(node):
        return False
    if preview_content.archive_kind(node.name) is not None:
        return True
    try:
        if node.path.stat().st_size == 0:
            return True  # nothing to show as text: Finder shows the icon
    except OSError:
        return False
    try:
        with node.path.open("rb") as f:
            head = f.read(4096)
    except OSError:
        return False
    return details._looks_binary(head)


def _big_icon(fm, node: FsNode, rows: int) -> Node:
    """The large centred icon for `_wants_big_icon`: `file_icon.thumb_media`
    (an OS icon on native once resolved, else the per-type badge), centred in
    the preview band."""
    icon_rows = max(3, min(int(rows) - 2, 7))
    media = file_icon.thumb_media(
        fm,
        node,
        rows=icon_rows,
        image_px=details._fixed_size_px(icon_rows, fm._line_height),
        widget_id=GALLERY_PREVIEW_ID,
    )
    box = Column(media, size={"Fixed": details._fixed_size_px(rows, fm._line_height)})
    box.layout["align"] = "center"
    box.layout["justify"] = "center"  # vertically centred in the preview band, Finder-style
    return box


def _gallery_body(fm) -> list:
    """The (optional) name header over the padded large preview
    (`details.preview_leaf`, the exact same renderer the side preview pane
    uses, under its own `GALLERY_PREVIEW_ID` so the two can coexist in one
    frame -- see `preview_leaf`'s own doc) over one blank spacer row over
    the filmstrip, which gets `_FILMSTRIP_ROWS` fixed and leaves the preview
    whatever's left of the shared row band. Returned as a flat list of
    `gallery_pane`'s own `Column` children."""
    from . import inspector  # local: inspector imports details/info, not gallery

    folder = fm.cursor
    if folder.load_error:
        return [details.unreadable_leaf(folder, "fm:gallery_body")]
    show_header = not inspector.shown(fm)
    header_rows = fm._chrome_line_height / fm._line_height if show_header else 0.0
    preview_rows = max(1, int(fm._tree_capacity() - _FILMSTRIP_ROWS - _PREVIEW_GAP_ROWS - header_rows))
    node = fm.selected_file
    if _wants_big_icon(node):
        preview = _big_icon(fm, node, preview_rows)
    else:
        preview = details.preview_leaf(node, capacity=preview_rows, id=GALLERY_PREVIEW_ID)
    padded = Column(preview, padding={"x": details._SPACE_LG, "y": 0.0})
    gap_px = details._fixed_size_px(_PREVIEW_GAP_ROWS, fm._line_height)
    spacer = Column(size={"Fixed": gap_px})
    body = [padded, spacer, filmstrip_leaf(fm)]
    if show_header:
        body.insert(0, _gallery_name_header(fm))
    return body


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
    address_bar.layout["size"] = {"Fixed": details.toolbar_px(fm)}
    body = _gallery_body(fm)
    if len(fm.open) <= 1:
        return Column(address_bar, *body, gap=0.0)
    tab_bar = chrome.tab_bar(fm)
    tab_bar.layout["size"] = {"Fixed": header_px}
    return Column(tab_bar, address_bar, *body, gap=0.0)
