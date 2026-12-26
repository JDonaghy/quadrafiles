"""Finder-style inspector pane for Gallery view: the right-hand column that
shows the selected item's picture, wrapped name, "Kind - Size", an
Information section, its Tag and an action footer -- Finder's own gallery
view shows exactly this beside the large preview.

It docks into the same detail-split second pane `details.preview_pane` and
`info.info_pane` use, so `app.py`'s `_render` only needs one extra branch
(`shown`). Get Info keeps precedence over it (`info_panel_open`); in Gallery
the inspector replaces the side preview (the large preview is already the
picture). Hidden below `INSPECTOR_MIN_CELLS` columns, where it would squeeze
the filmstrip to nothing; the gallery's name header returns there.

Like `info.info_pane` it is an ordinary column of non-interactive leaves --
clickable text segments (`StatusBar`), never `Button`, so engine focus stays
off it and Left/Right keep reaching `FileManager._on_key` (the gallery
filmstrip's own selection keys; a `Button` would steal focus, cf. issue
#184). It reads `fm._selection_candidates()` fresh every frame, like Get
Info.

Footer: "Markup" (images only; Preview on macOS, the default app elsewhere --
an approximation of Finder's Markup) and "More..." (the same context menu a
right-click opens). Finder's "Rotate Left" is deliberately absent: it would
rewrite the image in place, which this app's safe-operations rule
(`CLAUDE.md`) rules out.

`fm` is duck-typed, like every other `views/*.py`."""

from __future__ import annotations

import sys

from quadraui.app import Column, Node, StatusBar, ToolbarStrip

from ..fmt import human_kind, human_size
from ..fs import Node as FsNode
from ..icons import is_raster_image, raster_image_dimensions
from ..tags import _TAG_RGB
from . import chrome, details, file_icon, info

#: Narrowest window (in character cells) the inspector is shown at.
INSPECTOR_MIN_CELLS = 100
#: Fraction of the gallery's two-pane split the listing keeps while the
#: inspector shows (the inspector gets the rest) -- Finder's roughly 3:1.
INSPECTOR_SPLIT_RATIO = 0.62

INSPECTOR_MORE_ACTION = "fm:inspector:more"
INSPECTOR_MARKUP_ACTION = "fm:inspector:markup"
INSPECTOR_SHOW_MORE_ACTION = "fm:inspector:show_more"
INSPECTOR_TAGS_ACTION = "fm:inspector:tags"
INSPECTOR_MEDIA_ID = "fm:inspector:media"
INSPECTOR_HEADER_ID = "fm:inspector:header"
INSPECTOR_FIELDS_ID = "fm:inspector:fields"
INSPECTOR_INFO_ROW_ID = "fm:inspector:info_row"
INSPECTOR_TAGS_ROW_ID = "fm:inspector:tags_row"
INSPECTOR_FOOTER_ID = "fm:inspector:footer"

_ICON_ROWS = 4
_NAME_LINES = 3
_LABEL_CELLS = 11


def fits(fm) -> bool:
    """Whether the window is wide enough (in character cells -- the
    viewport's own unit on the TUI, divided down by `char_width` on a pixel
    backend) to afford the inspector beside the filmstrip."""
    return fm._viewport_width / max(1.0, fm._char_width) >= INSPECTOR_MIN_CELLS


def shown(fm) -> bool:
    """Whether the gallery's inspector is the detail split's second pane
    right now: Gallery view, not displaced by Get Info, switched on and wide
    enough."""
    if fm.info_panel_open or not fm.gallery_inspector_visible or not fits(fm):
        return False
    if fm.view_mode == "gallery":
        return True
    # Finder's Columns view ends in a preview column for the selected file;
    # on a native window that is this inspector (the TUI keeps the plain
    # side preview, which its own tests and users rely on).
    return fm.view_mode == "columns" and fm.pixel_badges and fm.selected_file is not None


def _width_chars(fm) -> int:
    """Characters of text that fit across the inspector, less its own
    horizontal padding."""
    cells = details.preview_column_width_cells(fm) / max(1.0, fm._char_width)
    # Native adds the pane's own padding plus a sub-cell of rounding, and the
    # engine re-wraps (`↳`) a line that exactly fills the width: leave three
    # cells of slack, and shrink by `details.native_text_fit` (raw text wraps
    # far earlier than the nominal width on a pixel backend).
    return max(12, int(cells * details.native_text_fit(fm)) - 3)


def _span(text: str, *, fg: dict | None = None, bold: bool = False) -> dict:
    return {"text": text, "fg": fg, "bg": None, "bold": bold}


def _text_display(lines: list[list[dict]], *, widget_id: str, rows: int, fm) -> dict:
    """A raw head-pinned `text_display` `rows` tall (`details.preview_leaf`'s
    own shape), one line per list of spans."""
    return {
        "id": widget_id,
        "size": {"Fixed": details._fixed_size_px(float(rows), fm._line_height)},
        "text_display": {
            "id": widget_id,
            "lines": [{"spans": spans} for spans in lines],
            "auto_scroll": False,
            "scroll_offset": 0,
        },
    }


def _segment(
    fm, text: str, *, fg: dict | None = None, bold: bool = False, action_id: str | None = None
) -> dict:
    """A `StatusBarSegment` in the status bar's own colours (the segment's
    `bg` is a required colour -- there is no "transparent" -- so the
    inspector's clickable rows read as bands, like Get Info's own rows).
    `fg` overrides the foreground (a tag's colour dot, the muted action
    label)."""
    segment = chrome._segment(fm, text, bold=bold, action_id=action_id)
    if fg is not None:
        segment["fg"] = fg
    return segment


def _row_height(fm) -> int:
    return details._fixed_size_px(1.0, fm._line_height)


def _selected_nodes(fm) -> list[FsNode]:
    return fm._selection_candidates() or [fm._search_root()]


def _native_chars(fm) -> int:
    """Characters that fit across the inspector on a native window, from the
    live per-frame advance (`view(ctx)`): the typed rows below clip rather
    than re-wrap, so the budget has to be right, not conservative."""
    live = fm._live_char_width if fm._live_char_width > 0.0 else details._NOMINAL_CELL_PX_WIDTH
    # The viewport is stale on native (quadraui#3717), so the pane's cell
    # count is in nominal cells, not pixels: convert at the nominal advance.
    px = details.preview_column_width_cells(fm) * details._NOMINAL_CELL_PX_WIDTH - 2 * details._SPACE_SM
    return max(10, int(px / live) - 1)


def _plain_row(fm, left: list[dict], right: list[dict], row_id: str) -> Node:
    """A one-row `StatusBar` painted in the pane's own colour, so it reads as
    plain text (never re-wrapped on native) rather than a band."""
    band = chrome._title_band_rgba(fm)
    for segment in (*left, *right):
        segment["bg"] = band
    row = StatusBar(left, right, id=row_id)
    row.layout["size"] = {"Fixed": _row_height(fm)}
    return row


def _native_header_rows(fm, node: FsNode) -> list:
    """Finder's header text on a native window: the name (bold, wrapped
    whole-word onto up to `_NAME_LINES` rows) then `Kind` with the size
    pushed to the right, so a long kind isn't clipped to make room for it."""
    fields = dict(info.single_node_fields(fm, node))
    kind = fields.get("Kind", human_kind(node.name, node.is_dir))
    size = fields.get("Size", "")
    rows = [
        _plain_row(fm, [_segment(fm, line, bold=True)], [], f"{INSPECTOR_HEADER_ID}:{n}")
        for n, line in enumerate(details._wrap_name(node.name, _native_chars(fm), _NAME_LINES))
    ]
    chars = _native_chars(fm)
    muted = fm._muted_fg
    if size and len(kind) + len(size) + 2 <= chars:
        # "Kind ........ Size" on one row, size pushed right.
        rows.append(_plain_row(fm, [_segment(fm, kind, fg=muted)], [_segment(fm, size, fg=muted)], f"{INSPECTOR_HEADER_ID}:kind"))
    else:
        # Too long to share a row: never clip the kind to make room for it.
        rows.append(_plain_row(fm, [_segment(fm, kind, fg=muted)], [], f"{INSPECTOR_HEADER_ID}:kind"))
        if size:
            rows.append(_plain_row(fm, [_segment(fm, size, fg=muted)], [], f"{INSPECTOR_HEADER_ID}:size"))
    return rows


def _header(fm, nodes: list[FsNode], width: int) -> list:
    """The picture (single selection) over the wrapped name and a muted
    "Kind - Size" line. Stacked rather than Finder's picture-left layout: the
    inspector is only ~28 columns wide in a 120-column terminal, too narrow to
    wrap a name beside an icon."""
    muted = fm._muted_fg
    text_width = max(8, width - 2)  # the text_display keeps a margin of its own
    row_px = details._fixed_size_px(float(_ICON_ROWS), fm._line_height)
    if len(nodes) == 1:
        node = nodes[0]
        name_lines = details._wrap_name(node.name, text_width, _NAME_LINES)
        fields = dict(info.single_node_fields(fm, node))
        kind = fields.get("Kind", human_kind(node.name, node.is_dir))
        size = fields.get("Size", "")
        sub = f"{kind} - {size}" if size else kind
        lines = [[_span(line, bold=True)] for line in name_lines]
        lines.append([_span(details._ellipsize(sub, text_width), fg=muted)])
        media = file_icon.thumb_media(
            fm,
            node,
            rows=_ICON_ROWS,
            image_px=row_px,
            widget_id=INSPECTOR_MEDIA_ID,
        )
        # Centre the picture over the name: the wrapper `Column` shrinks its
        # (content-sized) child and centres it across the pane.
        media = Column(media, size={"Fixed": row_px})
        media.layout["align"] = "center"
        if fm.pixel_badges:
            return [media, *_native_header_rows(fm, node)]
        text = _text_display(lines, widget_id=INSPECTOR_HEADER_ID, rows=len(lines), fm=fm)
        return [media, text]
    files = sum(1 for n in nodes if not n.is_dir)
    folders = len(nodes) - files
    bits = []
    if files:
        bits.append(f"{files} file{'s' if files != 1 else ''}")
    if folders:
        bits.append(f"{folders} folder{'s' if folders != 1 else ''}")
    total = 0
    for n in nodes:
        if not n.is_dir:
            try:
                total += n.path.stat().st_size
            except OSError:
                pass
    lines = [
        [_span(f"{len(nodes)} items", bold=True)],
        [_span(details._ellipsize(", ".join(bits), text_width), fg=muted)],
        [_span(human_size(total), fg=muted)],
    ]
    return [_text_display(lines, widget_id=INSPECTOR_HEADER_ID, rows=len(lines), fm=fm)]


def _fields(fm, nodes: list[FsNode], width: int) -> list[tuple[str, str]]:
    """The Information rows: `(label, value)`, in display order."""
    if len(nodes) != 1:
        return []
    node = nodes[0]
    fields = dict(info.single_node_fields(fm, node))
    rows: list[tuple[str, str]] = []
    if "Status" in fields:
        return [("Status", fields["Status"])]
    rows.append(("Created", fields.get("Created", "")))
    rows.append(("Modified", fields.get("Modified", "")))
    if is_raster_image(node):
        dims = raster_image_dimensions(node)
        if dims is not None:
            rows.append(("Dimensions", f"{dims[0]}\u00d7{dims[1]}"))
    if fm._inspector_show_more:
        added = details._cached_date_added(str(node.path), node.mtime)
        if added is not None:
            from ..fmt import human_mtime

            rows.append(("Date Added", human_mtime(added)))
        rows.append(("Where", fields.get("Where", "")))
        rows.append(("Permissions", fields.get("Permissions", "")))
    return rows


def _field_lines(fm, rows: list[tuple[str, str]], width: int) -> list[list[dict]]:
    value_width = max(4, width - _LABEL_CELLS)
    lines = []
    for label, value in rows:
        if label == "Where":
            value = details._middle_ellipsize(value, value_width)
        else:
            value = details._ellipsize(value, value_width)
        lines.append([_span(label.ljust(_LABEL_CELLS), fg=fm._muted_fg), _span(value)])
    return lines


def _more_anchor(fm) -> tuple[float, float, float, float]:
    """A fixed anchor near the footer's left edge (the crumb menus' own
    "no pointer to anchor on" story): the inspector's left edge, a few rows
    above the bottom chrome."""
    x = max(0.0, fm._viewport_width - details.preview_column_width_cells(fm))
    y = max(0.0, fm._viewport_height - 4 * fm._line_height)
    return (x, y, 0.0, 0.0)


def _markup(fm, node: FsNode) -> None:
    """"Markup": open the image in Preview (macOS) or the OS default app --
    an approximation of Finder's Markup, which has no OS API of its own."""
    if sys.platform == "darwin":
        for handler in fm._list_open_with_handlers(node):
            if "preview" in str(handler.get("name", "")).lower():
                fm._open_with_handler(node, str(handler["id"]))
                return
    fm._open_with_os(node)


def inspector_pane(fm) -> Node:
    """The detail split's second pane while `shown(fm)`: header (picture,
    wrapped name, Kind - Size), Information, Tags, then the footer pinned to
    the bottom by a flexible spacer."""
    nodes = _selected_nodes(fm)
    node = nodes[0] if len(nodes) == 1 else None
    width = _width_chars(fm)
    row_px = _row_height(fm)
    muted = fm._muted_fg
    children: list = [Column(size={"Fixed": row_px})]
    children.extend(_header(fm, nodes, width))

    # -- Information ------------------------------------------------------
    children.append(Column(size={"Fixed": row_px}))
    if node is not None:
        more_label = "Show Less" if fm._inspector_show_more else "Show More"
        info_segments = [_segment(fm, "Information", bold=True)]
        more_segments = [_segment(fm, more_label, fg=muted, action_id=INSPECTOR_SHOW_MORE_ACTION)]
    else:
        info_segments = [_segment(fm, "Information", bold=True)]
        more_segments = []

    def on_info_click(clicked: str) -> None:
        if clicked == INSPECTOR_SHOW_MORE_ACTION:
            fm._inspector_show_more = not fm._inspector_show_more
        fm._after_event()

    info_row = StatusBar(info_segments, more_segments, id=INSPECTOR_INFO_ROW_ID, on_segment_click=on_info_click)
    info_row.layout["size"] = {"Fixed": row_px}
    children.append(info_row)
    if len(nodes) != 1:
        kind_row = StatusBar(
            [_segment(fm, "Kind".ljust(_LABEL_CELLS), fg=muted), _segment(fm, f"{len(nodes)} items")],
            [],
            id=f"{INSPECTOR_FIELDS_ID}:0",
        )
        kind_row.layout["size"] = {"Fixed": row_px}
        children.append(kind_row)
    else:
        for n, (label, value) in enumerate(_fields(fm, nodes, width)):
            # One typed `StatusBar` per row (label, then value, both left
            # segments the engine clips rather than re-wraps): a raw
            # `text_display` re-wrapped a long value onto the next row on
            # native, hiding it.
            # Label left, value right: padding a proportional-font label with
            # spaces left the value columns ragged on native.
            field_row = StatusBar(
                [_segment(fm, label, fg=muted)],
                [_segment(fm, value)],
                id=f"{INSPECTOR_FIELDS_ID}:{n}",
            ) if fm.pixel_badges else StatusBar(
                [_segment(fm, label.ljust(_LABEL_CELLS), fg=muted), _segment(fm, value)],
                [],
                id=f"{INSPECTOR_FIELDS_ID}:{n}",
            )
            field_row.layout["size"] = {"Fixed": row_px}
            children.append(field_row)

    # -- Tags -------------------------------------------------------------
    if node is not None and fm._tags_supported:
        children.append(Column(size={"Fixed": row_px}))
        children.append(
            _text_display([[_span("Tags", bold=True)]], widget_id="fm:inspector:tags_header", rows=1, fm=fm)
        )
        color = fm._tag_color_for(node)
        if color is not None:
            r, g, b = _TAG_RGB[color]
            tag_segments = [
                _segment(fm, "\u25cf ", fg={"r": r, "g": g, "b": b, "a": 255}, action_id=INSPECTOR_TAGS_ACTION),
                _segment(fm, color, action_id=INSPECTOR_TAGS_ACTION),
            ]
        else:
            tag_segments = [_segment(fm, "Add Tags\u2026", fg=muted, action_id=INSPECTOR_TAGS_ACTION)]

        def on_tags_click(clicked: str) -> None:
            if clicked == INSPECTOR_TAGS_ACTION:
                fm._open_tag_picker(node)
            fm._after_event()

        tags_row = StatusBar(tag_segments, [], id=INSPECTOR_TAGS_ROW_ID, on_segment_click=on_tags_click)
        tags_row.layout["size"] = {"Fixed": row_px}
        children.append(tags_row)

    # -- footer -----------------------------------------------------------
    children.append(Column())  # flexible spacer: pushes the footer to the bottom
    footer_segments: list[dict] = []
    if node is not None and is_raster_image(node):
        footer_segments.append(_segment(fm, " Markup ", action_id=INSPECTOR_MARKUP_ACTION))
    footer_segments.append(_segment(fm, " More\u2026 ", action_id=INSPECTOR_MORE_ACTION))

    def on_footer_click(clicked: str) -> None:
        if clicked == INSPECTOR_MORE_ACTION:
            fm._request_context_menu(fm._selection_candidates(), _more_anchor(fm))
        elif clicked == INSPECTOR_MARKUP_ACTION and node is not None:
            _markup(fm, node)
        fm._after_event()

    if fm.pixel_badges:
        # Real buttons (pills with padding, centred) like Finder's footer,
        # not a flat band with a padded label.
        buttons: list = []
        if node is not None and is_raster_image(node):
            buttons.append({"Action": {"id": INSPECTOR_MARKUP_ACTION, "label": "Markup"}})
        buttons.append({"Action": {"id": INSPECTOR_MORE_ACTION, "label": "More\u2026"}})

        def on_button(clicked: str, _active: bool) -> None:
            on_footer_click(clicked)

        footer = ToolbarStrip(
            buttons,
            id=INSPECTOR_FOOTER_ID,
            overflow="Clip",
            item_gap=details._SPACE_SM,
            bg=chrome._title_band_rgba(fm),
            valign="Center",
            button_padding=8.0,
            button_height=24.0,
            on_click=on_button,
        )
        footer.layout["size"] = {"Fixed": int(row_px * 1.8)}
    else:
        footer = StatusBar(footer_segments, [], id=INSPECTOR_FOOTER_ID, on_segment_click=on_footer_click)
        footer.layout["size"] = {"Fixed": row_px}
    children.append(footer)
    return Column(*children, gap=0.0, padding={"x": details._SPACE_SM, "y": 0.0})
