"""The places sidebar: Favorites/Locations section headers and the places
under them, as a single typed `Tree` node -- `selection_mode`, `on_select`,
`on_activate`, `on_toggle_expand` cover the row click, keyboard-selection,
double-click and chevron cases `app.py`'s old `_dispatch` used to decode by
hand off a raw `"Tree"` event; `on_context_menu` (#163) covers a right-click,
offering "Remove from Sidebar" on a pinned favorite row. quadraui has no
source-list primitive yet (JDonaghy/quadraui#2451), so this stays a
two-level tree: section rows are selectable like any other row.

`fm` is a live `FileManager` instance, duck-typed rather than imported --
same convention `chrome.py`/`details.py`/`ops.py`/`theme.py`/
`native_chrome.py` already use for their own mixins, to avoid a cycle back
into `app.py`."""

from __future__ import annotations

from typing import Any, Dict

from quadraui.app import Node, Tree

from ..places import Place, PlaceSection, VirtualPlace
from ..theme import _styled_text

# The sidebar's own widget id. Imported by `app.py`'s `FocusChanged`
# handling (Tab/Shift-Tab key-focus cycling, which isn't a `Tree` container
# event and so isn't claimed by any callback below) rather than hardcoded
# there, so that method no longer spells out the sidebar's id itself --
# every other piece of its own click/toggle/select/activate handling moved
# into the callbacks `sidebar_leaf` builds right here instead.
SIDEBAR_TREE_ID = "fm:tree"

# --- places -> sidebar tree descriptor ---------------------------------------
#
# The sidebar is a two-level `tree`: one row per *section* ("Favorites",
# "Locations", ...) at indent 0, collapsible by its chevron the way Finder's
# section headers are, and one leaf row per *place* under it. A row's `path`
# is `[section]` or `[section, place]` -- indices into the `PlaceSection`
# list, which is fixed for the session, so a click resolves straight back to
# what was clicked. Only places are ever the selection; `selected_path` is
# `None` while the active tab shows a folder that isn't one of them.

TREE_STYLE = {
    "indent": 2,  # columns of indent per depth level
    "show_chevrons": True,  # draw the twisty on directories
    "chevron_expanded": "▾",  # down triangle
    "chevron_collapsed": "▸",  # right triangle
    "row_height": 22,  # px; TUI ignores it, native backends honour it
    # Reserve a 1-cell margin so the TUI focus ring lands on that border
    # instead of overwriting row 0 -- `TreeView::layout` insets both the
    # painted rows and the hit regions by this margin when set.
    "bordered": True,
}

# The same 1-cell/pixel margin `TreeStyle.bordered` above reserves on every
# edge of the tree's own viewport -- `TreeView::layout` applies it on the
# Rust side to the painted rows and hit regions it hands back, but two
# callers in `app.py` have to reconstruct that same offset themselves
# because they don't read it back from the engine: `_hover_anchor_and_payload`,
# for a hovered tree row's own tooltip anchor, and `_tree_painted_capacity`,
# for how many fewer rows the bordered tree paints top-and-bottom versus the
# unbordered row band `_tree_capacity` measures.
_TREE_BORDER_INSET = 1.0 if TREE_STYLE["bordered"] else 0.0

# Below this width the sidebar auto-hides (still toggleable -- see
# `FileManager.sidebar_visible`'s own doc) the way Finder collapses its
# own source list in a narrow window. Two numbers, not one converted into
# the other, because "narrow" means something different in each unit:
# terminal columns on the TUI, where every window is already a whole
# number of fixed-size cells, versus physical-ish points on a real pixel
# backend, where Finder's own collapse width doesn't grow or shrink with
# the user's chosen font size the way a cell-count conversion would.
# `fm._char_width > 1.0` is the same "is this a real backend" signal
# `details._quantise_cols` already keys on, not a platform-name check.
SIDEBAR_MIN_COLS = 100.0
SIDEBAR_MIN_WIDTH_PX = 680.0


def sidebar_fits(fm) -> bool:
    """Whether the viewport is wide enough to afford the sidebar at all,
    irrespective of the user's own `fm.sidebar_visible` toggle -- the
    auto-hide half of that property's own rule."""
    if fm._char_width > 1.0:
        return fm._viewport_width >= SIDEBAR_MIN_WIDTH_PX
    return fm._viewport_width >= SIDEBAR_MIN_COLS


# `icon` is an `Icon`: a bundled-codicon glyph plus an ASCII `fallback` the
# backend paints instead when nerd fonts are off (so the TUI stays legible
# without one -- its own default). The `{"codicon": name, "fallback": ...}`
# wire shape resolves `name` against quadraui's curated codicon subset on
# the Rust side (`Icon::codicon`'s own doc lists every name it accepts);
# every GUI backend already appends the bundled codicon font to its text
# fallback chain, so no asset/font setup is needed here. `color: None` lets
# the row's theme foreground through.
FOLDER_ICON = {"codicon": "folder", "fallback": "/", "color": None}
FOLDER_OPEN_ICON = {"codicon": "folder-opened", "fallback": "/", "color": None}
FILE_ICON = {"codicon": "file", "fallback": " ", "color": None}


def _place_icon_color(place: "Place | VirtualPlace") -> dict | None:
    """A tag `VirtualPlace`'s own swatch color (#164), painted straight onto
    its sidebar glyph -- Finder's own Tags rows are colored the same way.
    `None` for a plain `Place` (which has no color of its own, so the
    theme foreground shows through) and for Recents (a `VirtualPlace` too,
    but `color is None`)."""
    color = getattr(place, "color", None)
    if color is None:
        return None
    r, g, b = color
    return {"r": r, "g": g, "b": b, "a": 255}


def sidebar_rows(
    sections: list[PlaceSection], collapsed: set[str], *, heading_fg: dict | None = None
) -> tuple[list[dict], list["PlaceSection | Place | VirtualPlace"]]:
    """Index-aligned `(rows, entries)` for the sidebar tree: each section's
    header row, then -- unless its title is in `collapsed` -- one row per
    place. Rebuilt each frame (a collapse changes which rows exist). A
    place can be a real `Place` or a virtual (non-filesystem) `VirtualPlace`
    (#164, Recents/a tag) -- both carry `label`/`codicon`/`fallback`, so
    the row-building below doesn't need to tell them apart."""
    rows: list[dict] = []
    entries: list["PlaceSection | Place | VirtualPlace"] = []
    for s, section in enumerate(sections):
        expanded = section.title not in collapsed
        rows.append(
            {
                "path": [s],
                "indent": 0,
                "icon": None,
                # Finder's section headings are muted, so they read as
                # headings rather than as more rows.
                "text": {"spans": [{"text": section.title, "fg": heading_fg, "bg": None, "bold": heading_fg is not None}]},
                "badge": None,
                "is_expanded": expanded,
            }
        )
        entries.append(section)
        if not expanded:
            continue
        for p, place in enumerate(section.places):
            rows.append(
                {
                    "path": [s, p],
                    "indent": 1,
                    "icon": {
                        "codicon": place.codicon,
                        "fallback": place.fallback,
                        "color": _place_icon_color(place),
                    },
                    "text": _styled_text(place.label),
                    "badge": None,
                    "is_expanded": None,
                }
            )
            entries.append(place)
    return rows, entries


def sidebar_leaf(
    fm, rows: list[dict], *, selected_path: list[int] | None, scroll_offset: int, has_focus: bool = False
) -> Node:
    """The typed `Tree` node for the sidebar. `on_click` replaces the old
    `_dispatch`'s `"RowClicked"` branch (a place shows in the active tab; a
    section header folds/unfolds); `on_toggle_expand` replaces its
    `"RowToggleExpand"` branch (the chevron); `on_select` replaces its
    `"SelectionChanged"` branch (Up/Down while the tree has engine focus);
    `on_activate` -- `RowDoubleClicked`, same "open this row" semantic
    `Table`/`List`'s own `on_activate` already carry -- runs the same
    resolution as a click, there being nothing else left to do with a
    double-click here. `on_context_menu` -- `ContextMenuRequested`, a
    right-click (#163) -- offers "Remove from Sidebar" on a pinned
    favorite row and nothing on any other (`FileManager._on_sidebar_context_menu`
    decides which). `RowActivated` (Enter while the tree has engine focus)
    has no `Tree` callback of its own on the installed quadraui build --
    `app.py`'s own `_dispatch` still has to catch that one raw event, same
    as every other event no typed node claims.

    `has_focus` keeps arrow keys routed here on the real backends --
    `fm.table_focus` is this app's single source of truth for which of the
    sidebar/details table has it, so a caller passes `not fm.table_focus`.
    `scroll_offset` is the index of the first painted row -- the tree is
    purely declarative (it renders `rows[scroll_offset..]`), so the app owns
    it. The installed `Tree()` node constructor has no parameter for it
    even though `TreeView.scroll_offset` on the wire is still documented as
    app-owned (quadraui's own `v1` note on that field) -- there's no `Node`-
    level escape hatch either, since a `Node`'s own `layout` dict merges as
    *siblings* of the leaf's `{"id", "tree": {...}}` wrapper (same trick
    `app.py`'s `_render` uses for a `Split`'s `gap`), not inside the nested
    `tree` payload `scroll_offset` actually lives on. So this wraps the
    built node's own `build` closure instead, to patch the one field the
    constructor won't take."""

    def on_click(path: list[int], _button: str) -> None:
        fm._on_row_click(path)

    def on_toggle_expand(path: list[int]) -> None:
        fm._on_row_toggle_expand(path)

    def on_select(path: list[int]) -> None:
        fm._on_sidebar_selection_changed(path)

    def on_activate(path: list[int]) -> None:
        fm._on_row_click(path)

    def on_context_menu(path: list[int], _position: dict) -> None:
        fm._on_sidebar_context_menu(path)

    def on_drop(source_id: str, indices: list[int], target_idx: int | None, modifiers: dict) -> None:
        # #251: a details-grid row (or the multi-selection) dropped onto
        # a place row -- `target_idx` is the tree's own flat visible-row
        # ordinal (`Tree`'s own doc), the same order `sidebar_rows` builds
        # `entries` in, so it indexes straight into that list with no
        # `path` translation needed. Only a real `Place` (a folder) is a
        # valid target -- a section header or a `VirtualPlace` (Recents,
        # a tag) has no folder of its own to drop onto.
        _rows, entries = fm._sidebar()
        target = None
        if target_idx is not None and 0 <= target_idx < len(entries):
            entry = entries[target_idx]
            if isinstance(entry, Place):
                target = fm._node_for(entry.path)
        fm._on_rows_dropped(source_id, indices, target, modifiers)
        fm._after_event()

    node = Tree(
        rows,
        id=SIDEBAR_TREE_ID,
        selection_mode="Single",
        selected_path=selected_path,
        has_focus=has_focus,
        # Finder's sidebar rows are airier than the TUI-tuned 22px.
        style={**TREE_STYLE, "row_height": 25} if fm.pixel_badges else TREE_STYLE,
        drop_target="rows",
        on_click=on_click,
        on_toggle_expand=on_toggle_expand,
        on_select=on_select,
        on_activate=on_activate,
        on_context_menu=on_context_menu,
        on_drop=on_drop,
    )
    build_without_scroll = node.build

    def build(node_id: str, children: Dict[str, Any]) -> Dict[str, Any]:
        wire = build_without_scroll(node_id, children)
        wire["tree"]["scroll_offset"] = scroll_offset
        return wire

    node.build = build
    return node
