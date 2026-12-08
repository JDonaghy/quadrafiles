"""Chrome: the menu bar, each tab's address bar, the tab strip and the
status bar (plus its filter/rename edit-box stand-in).

`fm` is a live `FileManager` instance, duck-typed rather than imported --
same convention `ops.py`/`theme.py`/`native_chrome.py` already use for
their own mixins, to avoid a cycle back into `app.py`.

The address bar and the two status bars (`status_leaf`, and
`details.preview_header_leaf`, which lives in the sibling module since it
sits over the preview rather than the navigation chrome) are a typed
`quadraui.app.StatusBar` apiece: `StatusBarSegment` is a plain dict either
way (it carries no callback of its own), and `on_segment_click` replaces
the string-`action_id`-prefix branch `app.py`'s old `_dispatch` used to
run after the fact with a closure built right where the segments
themselves are. The menu bar and the tab strip stay raw `menu_bar`/
`tab_bar` wire dicts: `tab_bar`'s own doc explains why a typed node
there would break a test that mutates tab state ahead of `fm.step`'s
own render; `_menu_bar`'s own doc explains the matching reason for the
menu bar -- several tests build it directly and index straight into the
returned dict (`label["menu_bar"]["items"]`), which a typed
`quadraui.app.MenuBar` node (not a dict) can't support without rewriting
every one of them."""

from __future__ import annotations

import shutil

from quadraui.app import StatusBar

from .. import keymap
from ..fmt import human_size
from ..search import SEARCH_FIELD_ACTION, SEARCH_SCOPE_ACTION_PREFIX, SEARCH_SCOPE_FOLDER, SEARCH_SCOPE_MAC, _search_of
from ..theme import _styled_text

# --- chrome: menu bar ---------------------------------------------------------
#
# Finder has a real menu bar; this app's own `menu_bar` leaf is quadraui's
# equivalent. Pinned to its own 1-line `first_min` above everything else in
# the window, including the status bar. Four menus, each wired to an
# existing action rather than a new one invented to fill a slot -- see
# `app.py`'s own "chrome: menu bar" doc for the full rationale (open/close,
# Alt-mnemonic and arrow-key interaction are all handled internally by the
# engine's own interaction layer; this app only ever sees `MenuActivated`).

MENU_BAR_ID = "fm:menubar"
MENU_FILE_ID = "menu:file"
MENU_FILE_NEW_FOLDER_ID = "file:new_folder"
MENU_FILE_NEW_TAB_ID = "file:new_tab"
MENU_FILE_FIND_ID = "file:find"
MENU_EDIT_ID = "menu:edit"
MENU_EDIT_COPY_ID = "edit:copy"
MENU_EDIT_PASTE_ID = "edit:paste"
MENU_VIEW_ID = "menu:view"
MENU_VIEW_SIDEBAR_ID = "view:sidebar"
MENU_VIEW_PREVIEW_ID = "view:preview"
MENU_VIEW_HIDDEN_ID = "view:hidden"
MENU_VIEW_EXTENSIONS_ID = "view:extensions"
MENU_VIEW_ICONS_ID = "view:icons"
MENU_VIEW_LIST_ID = "view:list"
MENU_VIEW_OUTLINE_ID = "view:outline"
MENU_VIEW_COLUMNS_ID = "view:columns"
MENU_VIEW_GALLERY_ID = "view:gallery"
MENU_WINDOW_ID = "menu:window"
MENU_WINDOW_CLOSE_TAB_ID = "window:close_tab"
MENU_WINDOW_NEXT_TAB_ID = "window:next_tab"
MENU_WINDOW_PREV_TAB_ID = "window:prev_tab"


def _menu_bar(
    *,
    sidebar_visible: bool,
    preview_visible: bool,
    has_clipboard: bool,
    show_hidden: bool = False,
    show_extensions: bool = True,
    view_mode: str = "list",
) -> dict:
    """The `menu_bar` leaf for `app.py`'s own topmost strip. Rebuilt every
    frame (like the now-removed toolbar used to be) since an item's own
    label/`disabled` state depends on live state.

    Stays a raw wire dict rather than the typed `quadraui.app.MenuBar`
    node the installed build now ships (JDonaghy/quadraui#3091):
    several tests (`test_menu_bar.py`, `test_icon_grid.py`,
    `test_gallery_view.py`) call this function directly and index
    straight into its return value (`label["menu_bar"]["items"]`,
    `menu["submenu"]`) to check labels/`checked` state without going
    through a live render -- a `MenuBar(...)` node isn't subscriptable
    that way, so adopting it here would need every one of those
    rewritten, which this app-layer node migration (#103) isn't meant
    to do. `MenuActivated` dispatch for this bar stays in
    `FileManager._dispatch`'s own `"MenuActivated"` branch for the same
    reason.

    An item's own `key_equivalent` -- rebuilt fresh every frame too, same
    as the rest of this dict -- comes straight from `keymap.key_equivalent`,
    resolved for `keymap.context()`: the engine renders it into the right
    text itself (confirmed empirically: a `{"Literal": "ctrl+shift+n"}`
    paints `"Ctrl+Shift+N"`), so a menu's own shortcut hint can never drift
    from the chord that actually fires it. `None` where a command has no
    chord in this context (every `Accelerator` field is `NotRequired`/
    `Optional` on the wire -- a bare `None` here paints no hint at all,
    same as the field being absent). `show_hidden`/`show_extensions`
    (#75) default to `Model`'s own defaults so a direct caller that
    doesn't pass them still gets the label a fresh session would show;
    "Show Filename Extensions" has no chord of its own to show (unlike
    "Show Hidden Files", which reuses `fm:accel:show_hidden`'s own
    Alt-.). `view_mode` (#49, #50, #129) is Finder's own mutually-exclusive
    radio set -- "as Icons"/"as List"/"as Columns"/"as Gallery", each
    `checked` only when it names the active tab's own mode, each with its
    own Cmd/Ctrl-1..4 chord. `view_mode` defaults to `Model`'s own default
    ("list") for the same direct-caller reason `show_hidden`/
    `show_extensions` do."""
    return {
        "id": MENU_BAR_ID,
        "menu_bar": {
            "id": MENU_BAR_ID,
            "items": [
                {
                    "id": MENU_FILE_ID,
                    "label": "&File",
                    "submenu": [
                        {
                            "id": MENU_FILE_NEW_FOLDER_ID,
                            "label": _styled_text("New Folder"),
                            "key_equivalent": keymap.key_equivalent("fm:accel:new_folder"),
                        },
                        {
                            "id": MENU_FILE_NEW_TAB_ID,
                            "label": _styled_text("New Tab"),
                            "key_equivalent": keymap.key_equivalent("fm:accel:new_tab"),
                        },
                        {
                            "id": MENU_FILE_FIND_ID,
                            "label": _styled_text("Find…"),
                            "key_equivalent": keymap.key_equivalent("fm:accel:search"),
                        },
                    ],
                },
                {
                    "id": MENU_EDIT_ID,
                    "label": "&Edit",
                    "submenu": [
                        {
                            "id": MENU_EDIT_COPY_ID,
                            "label": _styled_text("Copy"),
                            "key_equivalent": keymap.key_equivalent("fm:accel:copy"),
                        },
                        {
                            "id": MENU_EDIT_PASTE_ID,
                            "label": _styled_text("Paste"),
                            "disabled": not has_clipboard,
                            "key_equivalent": keymap.key_equivalent("fm:accel:paste"),
                        },
                    ],
                },
                {
                    "id": MENU_VIEW_ID,
                    "label": "&View",
                    "submenu": [
                        {
                            "id": MENU_VIEW_SIDEBAR_ID,
                            "label": _styled_text("Hide Sidebar" if sidebar_visible else "Show Sidebar"),
                        },
                        {
                            "id": MENU_VIEW_PREVIEW_ID,
                            "label": _styled_text("Hide Preview" if preview_visible else "Show Preview"),
                        },
                        {
                            "id": MENU_VIEW_HIDDEN_ID,
                            "label": _styled_text("Hide Hidden Files" if show_hidden else "Show Hidden Files"),
                            "key_equivalent": keymap.key_equivalent("fm:accel:show_hidden"),
                        },
                        {
                            "id": MENU_VIEW_EXTENSIONS_ID,
                            "label": _styled_text(
                                "Hide Filename Extensions" if show_extensions else "Show Filename Extensions"
                            ),
                        },
                        {
                            "id": MENU_VIEW_ICONS_ID,
                            "label": _styled_text("as Icons"),
                            "checked": view_mode == "icons",
                            "key_equivalent": keymap.key_equivalent("fm:accel:view_as_icons"),
                        },
                        {
                            "id": MENU_VIEW_LIST_ID,
                            "label": _styled_text("as List"),
                            "checked": view_mode == "list",
                            "key_equivalent": keymap.key_equivalent("fm:accel:view_as_list"),
                        },
                        {
                            "id": MENU_VIEW_OUTLINE_ID,
                            "label": _styled_text("as Outline"),
                            "checked": view_mode == "outline",
                        },
                        {
                            "id": MENU_VIEW_COLUMNS_ID,
                            "label": _styled_text("as Columns"),
                            "checked": view_mode == "columns",
                            "key_equivalent": keymap.key_equivalent("fm:accel:view_as_columns"),
                        },
                        {
                            "id": MENU_VIEW_GALLERY_ID,
                            "label": _styled_text("as Gallery"),
                            "checked": view_mode == "gallery",
                            "key_equivalent": keymap.key_equivalent("fm:accel:view_as_gallery"),
                        },
                    ],
                },
                {
                    "id": MENU_WINDOW_ID,
                    "label": "&Window",
                    "submenu": [
                        {
                            "id": MENU_WINDOW_CLOSE_TAB_ID,
                            "label": _styled_text("Close Tab"),
                            "key_equivalent": keymap.key_equivalent("fm:accel:close_tab"),
                        },
                        {
                            "id": MENU_WINDOW_NEXT_TAB_ID,
                            "label": _styled_text("Next Tab"),
                            "key_equivalent": keymap.key_equivalent("fm:accel:next_tab"),
                        },
                        {
                            "id": MENU_WINDOW_PREV_TAB_ID,
                            "label": _styled_text("Previous Tab"),
                            "key_equivalent": keymap.key_equivalent("fm:accel:prev_tab"),
                        },
                    ],
                },
            ],
            "open_item": None,
            "focused_item": None,
        },
    }


# --- chrome: tab strip ---------------------------------------------------------

TAB_BAR_ID = "fm:tabs"


def tab_bar(fm) -> dict:
    """The one-row `tab_bar` leaf: one tab per open browsing location, the
    active one marked, closable once there's more than one. A raw leaf
    rather than the `Tabs` layout node (a different widget: it owns and
    renders every tab's own content, and its TUI strip reserves two
    blank rows under the tab labels, JDonaghy/quadraui#2446) -- only the
    active tab's own content is ever built (`details.grid_leaf`), which
    is all either shape paints.

    Not wrapped in a hand-built `quadraui.app.Node` either, even though
    the installed build's own event-dispatch table now has an
    `on_activate`/`on_close`/`on_reorder` registration for a `"TabBar"`
    container (JDonaghy/quadraui#3092): several tests (e.g.
    `test_icon_grid.py`'s own `test_view_mode_is_remembered_per_tab`)
    mutate `fm.open` directly (`fm._new_tab`, bypassing `fm.step`'s own
    render) and then push a raw `{"TabBar": [...]}` event straight away,
    relying on `FileManager._dispatch`'s own fallback handling it
    unconditionally -- a registry-based callback only exists once a
    render with the *current* tab count has actually run and rebuilt it,
    which a bare `fm._new_tab()` call never does. Moving this bar onto a
    typed node would silently drop that event instead (no callback
    registered yet for the stale registry), breaking those tests; see
    `FileManager._dispatch`'s own `"TabBar"` branch for the handling that
    stays here as a result."""
    i = fm.active_tab
    closable = len(fm.open) > 1
    return {
        "id": TAB_BAR_ID,
        "tab_bar": {
            "id": TAB_BAR_ID,
            "tabs": [
                {"label": fm._folder_label(f), "is_active": n == i, "is_closable": closable}
                for n, f in enumerate(fm.open)
            ],
            "show_tab_close": closable,
        },
    }


# --- chrome: address bar --------------------------------------------------------
#
# Address-bar breadcrumb clicks: `f"{CRUMB_ACTION_PREFIX}{depth}"`, depth 0
# being the filesystem root -- see `address_bar_segments`.
CRUMB_ACTION_PREFIX = "fm:crumb:"


def _segment(fm, text: str, *, accent: bool = False, bold: bool = False, action_id: str | None = None) -> dict:
    """One `StatusBarSegment`: styled text with the colors
    `FileManager._apply_system_theme`/its `SystemThemeChanged` handling
    most recently picked for the current OS light/dark preference (see
    `_STATUS_DARK_FG`'s own doc for why this needs its own instance-level
    colors rather than theme-driven `StyledText`). `action_id`, left unset
    everywhere but the preview header's close control and the address
    bar's own clickable segments, makes the segment clickable -- a click
    raises a `StatusBar`/`SegmentClicked` event carrying it back, which a
    typed `StatusBar`'s own `on_segment_click` receives directly."""
    segment = {
        "text": text,
        "fg": fm._status_accent if accent else fm._status_fg,
        "bg": fm._status_bg,
        "bold": bold,
    }
    if action_id is not None:
        segment["action_id"] = action_id
    return segment


def _search_field_segment(fm, folder) -> dict:
    """Finder's always-visible toolbar search field, at the right end of
    every tab's address bar (#56). A clickable status-bar segment rather
    than a `text_input`: quadraui's text input is always bordered, three
    rows tall even on the TUI, which a one-row bar can't hold. Shows the
    live query with a caret while the field has the keyboard, the
    search's own query on a search tab, else a placeholder."""
    search = _search_of(folder)
    if fm.edit_mode == "search":
        return _segment(fm, f" ⌕ {fm.edit_text}▏ ", accent=True, bold=True)
    if search is not None:
        return _segment(fm, f" ⌕ {search.query} ", accent=True, action_id=SEARCH_FIELD_ACTION)
    return _segment(fm, " ⌕ Search ", action_id=SEARCH_FIELD_ACTION)


def address_bar_segments(fm, folder) -> dict:
    """`{"left_segments": [...], "right_segments": [...]}` for one tab's
    address bar: the folder's path as clickable breadcrumbs (Explorer's
    address bar / Finder's path bar). A `StatusBar` rather than the real
    `quadraui.app.Breadcrumbs` primitive (JDonaghy/quadraui#2452/#3093,
    now installed): this one bar also carries the search-scope toggle
    and the search field (`_search_field_segment`) inline, which
    `Breadcrumbs` has no field for, and `tests/test_navigation.py`'s own
    `test_a_breadcrumb_click_jumps_to_that_ancestor`/
    `test_the_address_bar_shows_the_path_as_breadcrumbs` assert directly
    on this `StatusBar`/`SegmentClicked` shape -- switching the plain-
    folder-chain case alone to `Breadcrumbs` would still need both
    rewritten, which this app-layer migration (#103) isn't meant to do.
    Each crumb's `action_id` comes back as a `SegmentClicked`. Only the
    active tab's crumbs are live; the others aren't on screen. A search
    tab shows its scope toggle here instead (#56): Finder's own "Search:
    This Mac | <folder>" bar, each scope a clickable segment."""
    search = _search_of(folder)
    if search is not None:
        scopes = [(SEARCH_SCOPE_FOLDER, f'"{fm._folder_label(search.root)}"')]
        if getattr(fm, "_spotlight", None) is not None:
            scopes.insert(0, (SEARCH_SCOPE_MAC, "This Mac"))
        segments = [_segment(fm, " Search: ")]
        for n, (scope, label) in enumerate(scopes):
            if n:
                segments.append(_segment(fm, "|"))
            active = scope == search.scope
            segments.append(
                _segment(
                    fm,
                    f" {label} ",
                    accent=active,
                    bold=active,
                    action_id=None if active else f"{SEARCH_SCOPE_ACTION_PREFIX}{scope}",
                )
            )
        return {"left_segments": segments, "right_segments": [_search_field_segment(fm, folder)]}
    chain = []
    node = folder
    while node is not None:
        chain.append(node)
        node = node.parent
    chain.reverse()
    segments = []
    for depth, crumb in enumerate(chain):
        if depth:
            segments.append(_segment(fm, "›"))
        last = depth == len(chain) - 1
        segments.append(
            _segment(
                fm,
                f" {fm._folder_label(crumb)} ",
                bold=last,
                action_id=None if last else f"{CRUMB_ACTION_PREFIX}{depth}",
            )
        )
    return {"left_segments": segments, "right_segments": [_search_field_segment(fm, folder)]}


def address_bar(fm, index: int, folder) -> dict:
    """The typed `StatusBar` node for tab `index`'s own address bar.
    `on_segment_click` replaces what `app.py`'s old `_dispatch` used to
    decode off the clicked segment's `action_id` after the fact -- the
    search field, a search-scope toggle, or a breadcrumb -- with the same
    branches run directly from the callback the engine hands this
    segment's id straight back to."""
    segments = address_bar_segments(fm, folder)

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == SEARCH_FIELD_ACTION:
            if fm.edit_mode is None:
                fm._start_search()
        elif clicked_id.startswith(SEARCH_SCOPE_ACTION_PREFIX):
            fm._set_search_scope(clicked_id[len(SEARCH_SCOPE_ACTION_PREFIX):])
        elif clicked_id.startswith(CRUMB_ACTION_PREFIX):
            fm._on_crumb(int(clicked_id[len(CRUMB_ACTION_PREFIX):]))
        # `App._dispatch` claims this event before `fm._handle` ever runs
        # (the module doc's own note), so this callback -- not `_handle` --
        # is what must run the post-dispatch work `_after_event` does
        # (native-chrome priming, the window-title resync, the quit check).
        fm._after_event()

    return StatusBar(
        segments["left_segments"],
        segments["right_segments"],
        id=f"fm:addr:{index}",
        on_segment_click=on_segment_click,
    )


# --- chrome: status bar + its filter/rename stand-in --------------------------


def _free_space_text(path) -> str | None:
    """`"<size> available"` for whatever volume `path` lives on, via
    `shutil.disk_usage` -- `None` if that raises (an unmounted network
    share, a search tab's synthetic root, a permission error...), in
    which case the status line just omits the free-space half rather
    than showing something stale or wrong."""
    try:
        free = shutil.disk_usage(path).free
    except OSError:
        return None
    return f"{human_size(free)} available"


def status_leaf(fm) -> dict:
    """The outer column's bottom bar: a live status bar showing the
    current folder, its item count plus the free space on its volume,
    and any transient hint -- Finder's own status-bar shape (`"8 items,
    312.4 GB available"`, or `"3 of 8 selected, ..."` while #48's
    multi-select highlight covers more than one row), not the sidebar-
    ratio percentage and `"tab N/M"` a bare `StatusBar` segment used to
    carry here as debug noise no end user asked for. No segment here
    ever carries an `action_id`, so no `on_segment_click` is needed."""
    node = fm.cursor
    search = _search_of(node)
    if search is not None:
        count_text = fm._search_status(search)
    elif node.children is None:
        count_text = "unopened"
    elif len(fm.selected_files) > 1:
        count_text = f"{len(fm.selected_files)} of {len(node.children)} selected"
    else:
        count_text = f"{len(node.children)} items"
    free_space = _free_space_text(node.path)
    if free_space is not None:
        count_text = f"{count_text}, {free_space}"
    left = [
        _segment(fm, f" {fm._folder_label(node)} ", accent=True, bold=True),
        _segment(fm, f" {count_text} "),
    ]
    if fm.reload_error is not None:
        exc = fm.reload_error
        left.append(_segment(fm, f" reload failed: {type(exc).__name__} ", accent=True, bold=True))
    if fm.reload_count:  # hot reload: live proof each save took, state intact
        left.append(_segment(fm, f" reloads: {fm.reload_count} "))
    if fm.filter_text:
        left.append(_segment(fm, f' filter: "{fm.filter_text}" '))
    # The transient hint moves to the right end, clear of the
    # count/free-space text that's always there -- there's nothing else
    # on the right any more to drop it for, so it's the whole list.
    right = [_segment(fm, f" {fm.message} ")] if fm.message else []
    return StatusBar(left, right, id="fm:status")


def edit_leaf(fm) -> dict:
    """The outer split's bottom pane while the filter/rename box is open: a
    live text_input showing its label and buffer, swapped in for the
    status bar. A raw `text_input` leaf, not the typed `quadraui.app.
    TextField` the installed build now ships (JDonaghy/quadraui#3090):
    adopting it means handing the box real engine focus and letting the
    widget own typing/cursor/selection itself (`on_change`/`on_submit`/
    `on_cancel`), a materially different interaction model from
    `FileManager._handle_edit_key`'s own hand-rolled one documented
    there -- deliberately never giving this box real focus at all, so a
    details-table click or type-to-jump can't steal a key out from under
    it (that method's own doc). Out of scope for this app-layer node
    migration (#103), which keeps every widget's existing interaction
    model unchanged."""
    label = "Filter" if fm.edit_mode == "filter" else "Rename"
    text = f"{label}: {fm.edit_text}"
    return {
        "id": "fm:edit",
        "text_input": {
            "id": "fm:edit",
            "lines": [text],
            "cursor_line": 0,
            "cursor_col": len(text),
            "has_focus": True,
        },
    }
