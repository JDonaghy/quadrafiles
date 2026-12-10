"""Quick Look (#81): the large floating preview overlay Space toggles,
layered on top of whichever view is active -- a Finder-style look at the
selection without leaving the list. Built as a non-focusable `"popover"`
(`QuiApp.show_overlay`) rather than part of the main layout tree: there is
no floating/absolute position inside an ordinary tree, only through the
overlay system (`overlays.py`'s own module doc on why *deciding when* to
show one stays `FileManager`'s job, not this module's). `focusable: False`
on the popover's own `Float` chrome is what keeps real engine focus on the
details grid the whole time it's open -- confirmed empirically against the
installed build: a focusable float/popover claims keyboard input itself,
which would stop Up/Down from ever reaching the grid's own `RowSelected`
again. `FileManager._refresh_quick_look` (`app.py`) repaints this overlay's
content from `selected_file` every time it changes, the same "handler
recomputes, render stays declarative" split `details._refresh_preview`
already follows for the side pane -- this module never reaches into
`FileManager` itself to decide *when* to repaint, only *what* to paint.

Reuses `details.preview_leaf` for the actual content -- text, a raster
image (#52's own TUI degradation: Kitty/Ghostty-protocol graphics, a half-
block mosaic on another truecolor terminal, or a metadata card otherwise,
all picked by the engine itself from `Image`'s own fallback contract, see
`details.preview_leaf`'s doc) or a binary-file placeholder -- and
`details._preview_header_parts`/`_ellipsize` for the one-line name header
above it, exactly as the side pane and gallery's own large preview
(`views/gallery.py`) already do.

`QuiApp.show_overlay`'s own `"content"` field is never walked by the
engine the way `view()`'s own tree is (confirmed empirically: handing it a
typed `quadraui.app` `Node` straight off `Column`/`Image` raises
`InvalidDescriptorError`) -- `_resolve` below does by hand what
`App._render` does for the main tree (`quadraui.app.runtime._walk`),
dropping every callback that walk would have registered: `Image` has none
of its own (`quadraui::Image` is `non_interactive!`) and this overlay's
`text_display`/`Column`/`Text` wrap nothing clickable either, so there is
nothing this is unsafe to drop yet.

`fm` is a live `FileManager` instance, duck-typed rather than imported --
same convention every other sibling module here follows."""

from __future__ import annotations

from quadraui.app import Column, Text
from quadraui.app.runtime import _walk

from . import details

QUICK_LOOK_FLOAT_ID = "fm:quick_look"
QUICK_LOOK_HEADER_ID = "fm:quick_look:header"
QUICK_LOOK_CONTENT_ID = "fm:quick_look:content"

# Below this width the overlay fills the whole window instead of floating
# over it -- the issue's own cutoff, the same "100 columns"/pixel-
# equivalent split `sidebar.SIDEBAR_MIN_COLS`/`SIDEBAR_MIN_WIDTH_PX`
# already use to auto-hide the sidebar, for the same "cells on the TUI,
# physical-ish points elsewhere" reason (`sidebar.sidebar_fits`'s own doc).
QUICK_LOOK_MIN_COLS = 100.0
QUICK_LOOK_MIN_WIDTH_PX = 680.0

# How much of the viewport a floating card claims once it's wide enough to
# float at all -- large enough to read as Finder's own "fills most of the
# window" Quick Look, never the entire thing (that's the below-the-cutoff
# "fill the window" branch's own job instead).
_CARD_WIDTH_FRACTION = 0.7
_CARD_HEIGHT_FRACTION = 0.75

_NAME_MAX_CHARS = 60  # plenty for a floating card; not column-constrained like the side pane's header


def quick_look_fits_floating(fm) -> bool:
    """Whether the viewport is wide enough for the overlay to float over
    the window rather than filling it -- `sidebar.sidebar_fits`'s own
    split, just against this overlay's own cutoff."""
    if fm._char_width > 1.0:
        return fm._viewport_width >= QUICK_LOOK_MIN_WIDTH_PX
    return fm._viewport_width >= QUICK_LOOK_MIN_COLS


def _card_size(fm) -> tuple[float, float]:
    """`(width, height)` of the overlay's own box, in the same surface-
    native unit `fm._viewport_width`/`_viewport_height` already are (pixels
    on a real backend, columns/rows on the TUI) -- the full viewport once
    `quick_look_fits_floating` is False, else a fraction of it."""
    if not quick_look_fits_floating(fm):
        return fm._viewport_width, fm._viewport_height
    width = max(1.0, round(fm._viewport_width * _CARD_WIDTH_FRACTION))
    height = max(1.0, round(fm._viewport_height * _CARD_HEIGHT_FRACTION))
    return width, height


def _card_point(fm, width: float, height: float) -> tuple[float, float]:
    """Top-left `(x, y)` that centers a `width`x`height` box in the
    viewport -- `(0, 0)` once it already fills the whole thing. A popover
    has no "centered in the viewport" default the way a `"layout_dialog"`
    overlay does (confirmed empirically): it always opens relative to an
    anchor rect, so this picks that rect's point itself."""
    x = max(0.0, (fm._viewport_width - width) / 2.0)
    y = max(0.0, (fm._viewport_height - height) / 2.0)
    return x, y


def _resolve(node) -> dict:
    """A typed `quadraui.app` `Node` (or a raw wire dict already), resolved
    into the plain wire dict `show_overlay`'s own `"content"` field needs --
    see this module's own doc for why that field, unlike `view()`'s tree,
    is never walked by the engine binding itself. The empty registry/state
    dicts `_walk` otherwise threads through a real render are safe to
    throw away here: see the module doc on why nothing in this overlay's
    content is ever interactive."""
    return _walk(node, (), {}, {}, {})


def quick_look_content(fm, node) -> dict:
    """The overlay's own content subtree, already resolved to a wire dict:
    a one-line name header over `details.preview_leaf`'s own rendering of
    `node`, under this overlay's own widget ids so it can paint the same
    frame as the side pane/gallery's large preview without a duplicate-id
    collision."""
    _width, height = _card_size(fm)
    header_rows = fm._chrome_line_height / fm._line_height
    content_rows = max(1, int(height / fm._line_height - header_rows) - 1)
    name, size, _mtime = details._preview_header_parts(node)
    name = details._ellipsize(name, _NAME_MAX_CHARS)
    text = f"{name} — {size}" if size else name
    header_px = details._fixed_size_px(fm._chrome_line_height, fm._line_height)
    header = Text(text, id=QUICK_LOOK_HEADER_ID, size={"Fixed": header_px})
    content = details.preview_leaf(node, capacity=content_rows, id=QUICK_LOOK_CONTENT_ID)
    return _resolve(Column(header, content, gap=0.0))


def quick_look_overlay(fm) -> tuple[str, dict, tuple[float, float, float, float]]:
    """`(kind, descriptor, anchor)`, ready to pass straight to
    `QuiAppActions.show_overlay` -- a `"popover"` whose own `Float` chrome
    is `focusable: False` (this module's own doc on why) and centered via
    a zero-size `"AtPoint"` anchor rect at the box's own top-left."""
    width, height = _card_size(fm)
    x, y = _card_point(fm, width, height)
    descriptor = {
        "float": {
            "id": QUICK_LOOK_FLOAT_ID,
            "focusable": False,
            "border": True,
            "anchor": {
                "margin": 0.0,
                "preferred": "AtPoint",
                "rect": {"x": x, "y": y, "width": 0.0, "height": 0.0},
            },
        },
        "content": quick_look_content(fm, fm.selected_file),
    }
    return "popover", descriptor, (width, height, 0.0, 0.0)
