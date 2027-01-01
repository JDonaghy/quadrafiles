"""Chrome: the menu bar, each tab's address bar, the tab strip and the
status bar (plus its filter/rename edit-box stand-in).

`fm` is a live `FileManager` instance, duck-typed rather than imported --
same convention `ops.py`/`theme.py`/`native_chrome.py` already use for
their own mixins, to avoid a cycle back into `app.py`.

Every chrome bar here is a typed `quadraui.app` node now, not a raw wire
dict: `status_leaf`/`details.preview_header_leaf` (the sibling module's,
since it sits over the preview rather than the navigation chrome) are a
`StatusBar` apiece, `on_segment_click` replacing the string-`action_id`-
prefix branch `app.py`'s old `_dispatch` used to run after the fact with
a closure built right where the segments themselves are. `_menu_bar` is
a `MenuBar`, `on_activate` replacing the old `MenuActivated` branch the
same way. `address_bar` is a `Breadcrumbs` beside a single-segment
`StatusBar` (the search field) for a plain folder tab, one `StatusBar`
alone (scope toggle included) for a search tab, or -- while #76's "Go to
Folder" is open for the active tab -- `_goto_field_leaf`'s own one-row
`TextField` instead of either; `address_bar`'s own doc has the full
split. Either shape drops the search field entirely once `fm.
native_titlebar_search` is set (#219) -- `title_bar_search_leaf` builds
that one field as its own window-wide leaf instead, wrapped in the
sibling `"title_bar": true` key the generic App engine reads
(quadraui#3353/#3374), placed beside the menu bar by `app.py`'s own
`_render`. `edit_leaf` is a `TextField`, `has_focus=True` a paint hint
only (its own doc). `tab_bar` stays a hand-built `quadraui.app.Node`
rather than the off-the-shelf `quadraui.app.Tabs` constructor -- see its
own doc for why: `Tabs` is a different widget, one that owns and renders
every tab's own content (`JDonaghy/quadraui#2446`'s own two blank rows
under the strip on the TUI), where this app only ever builds the active
tab's own content (`details.grid_leaf`). `Node` is the same low-level
building block every constructor in `quadraui.app.nodes` is itself
written on top of -- using it directly here keeps the exact one-row
`tab_bar` wire leaf this app already painted, while still registering
`on_activate`/`on_close`/`on_reorder` through the engine's own callback
registry instead of `FileManager._dispatch`'s own `"TabBar"` branch."""

from __future__ import annotations

import dataclasses
import shutil

from quadraui.app import (
    Breadcrumbs,
    Menu,
    MenuBar,
    MenuItem,
    MenuSeparator,
    Node,
    Row,
    StatusBar,
    TextField,
    ToolbarStrip,
)

from .. import keymap, ops
from ..fmt import human_size
from ..search import SEARCH_FIELD_ACTION, SEARCH_SCOPE_ACTION_PREFIX, SEARCH_SCOPE_FOLDER, SEARCH_SCOPE_MAC, _search_of
from ..tasks import progress_summary
from ..theme import _styled_text
from .overlays import _COLUMN_TITLES, _hidden_columns_for, _sort_by_entries

# --- chrome: menu bar ---------------------------------------------------------
#
# Finder has a real menu bar; this app's own `menu_bar` leaf is quadraui's
# equivalent. Pinned to its own 1-line `first_min` above everything else in
# the window, including the status bar. File/Edit/View/Go/Window/Help (#85),
# built from the `keymap.COMMANDS` table (#70) -- every item wired to an
# existing action rather than a new one invented to fill a slot, see
# `app.py`'s own "chrome: menu bar" doc for the full rationale (open/close,
# Alt-mnemonic and arrow-key interaction are all handled internally by the
# engine's own interaction layer; this app only ever sees `MenuActivated`).
# Window is macOS-only (`keymap.context() == keymap.MAC`); the other five
# show in every context. A command whose own feature hasn't landed in this
# app yet (Cut, Select All, a Status Bar visibility toggle) has no row here
# at all, same "absent, not a made-up chord" rule `keymap.py`'s own module
# doc already gives for the command table itself.

MENU_BAR_ID = "fm:menubar"
MENU_FILE_ID = "menu:file"
MENU_FILE_NEW_FOLDER_ID = "file:new_folder"
MENU_FILE_NEW_TAB_ID = "file:new_tab"
MENU_FILE_OPEN_ID = "file:open"
MENU_FILE_CLOSE_TAB_ID = "file:close_tab"
MENU_FILE_GET_INFO_ID = "file:get_info"
MENU_FILE_RENAME_ID = "file:rename"
MENU_FILE_DUPLICATE_ID = "file:duplicate"
MENU_FILE_TRASH_ID = "file:trash"
MENU_FILE_FIND_ID = "file:find"
MENU_FILE_QUIT_ID = "file:quit"
MENU_EDIT_ID = "menu:edit"
MENU_EDIT_UNDO_ID = "edit:undo"
MENU_EDIT_REDO_ID = "edit:redo"
MENU_EDIT_COPY_ID = "edit:copy"
MENU_EDIT_PASTE_ID = "edit:paste"
MENU_EDIT_COPY_AS_PATHNAME_ID = "edit:copy_as_pathname"
MENU_VIEW_ID = "menu:view"
MENU_VIEW_SIDEBAR_ID = "view:sidebar"
MENU_VIEW_PREVIEW_ID = "view:preview"
MENU_VIEW_PATH_BAR_ID = "view:path_bar"
MENU_VIEW_NERD_FONTS_ID = "view:nerd_fonts"
MENU_VIEW_HIDDEN_ID = "view:hidden"
MENU_VIEW_EXTENSIONS_ID = "view:extensions"
MENU_VIEW_SHOW_VIEW_OPTIONS_ID = "view:show_view_options"
MENU_VIEW_COLUMN_MOVE_LEFT_ID = "view:column_move_left"
MENU_VIEW_COLUMN_MOVE_RIGHT_ID = "view:column_move_right"
MENU_VIEW_ICONS_ID = "view:icons"
MENU_VIEW_LIST_ID = "view:list"
MENU_VIEW_COLUMNS_ID = "view:columns"
MENU_VIEW_GALLERY_ID = "view:gallery"
MENU_GO_ID = "menu:go"
MENU_GO_BACK_ID = "go:back"
MENU_GO_FORWARD_ID = "go:forward"
MENU_GO_ENCLOSING_FOLDER_ID = "go:enclosing_folder"
MENU_GO_HOME_ID = "go:home"
MENU_GO_DESKTOP_ID = "go:desktop"
MENU_GO_DOCUMENTS_ID = "go:documents"
MENU_GO_DOWNLOADS_ID = "go:downloads"
MENU_GO_GOTO_FOLDER_ID = "go:goto_folder"
MENU_WINDOW_ID = "menu:window"
MENU_WINDOW_NEXT_TAB_ID = "window:next_tab"
MENU_WINDOW_PREV_TAB_ID = "window:prev_tab"
MENU_HELP_ID = "menu:help"
MENU_HELP_SHORTCUTS_ID = "help:shortcuts"
MENU_HELP_ABOUT_ID = "help:about"


def _command_enabled(fm, command_id: str) -> bool:
    """`keymap.BY_ID[command_id].enabled(fm)` -- `True` when `fm` is `None`,
    the same "nothing live to ask, assume the fresh-session default"
    convention `_menu_bar`'s own `undo_label`/`redo_label`/`show_hidden`
    defaults already follow for a direct caller that only wants the built
    node's shape, not live state (`tests/test_menu_bar.py`'s own
    `_menu_bar_wire` helper)."""
    if fm is None:
        return True
    return keymap.BY_ID[command_id].enabled(fm)


def _menu_bar(
    *,
    sidebar_visible: bool,
    preview_visible: bool,
    has_clipboard: bool,
    show_path_bar: bool = False,
    nerd_fonts: bool | None = None,
    undo_label: str | None = None,
    redo_label: str | None = None,
    show_hidden: bool = False,
    show_extensions: bool = True,
    view_mode: str = "list",
    sort_col: int = 0,
    fm=None,
    on_activate=None,
):
    """The typed `quadraui.app.MenuBar` node for `app.py`'s own topmost
    strip (JDonaghy/quadraui#3091). Rebuilt every frame (like the now-
    removed toolbar used to be) since an item's own label/`enabled`/
    `checked` state depends on live state. `on_activate(item_id)` --
    `None` for a direct caller that only wants the built node to inspect
    (`label.build(label.id, {})` gets the exact wire dict a render would
    produce, the same one `quadraui.app.runtime._walk` builds) -- fires
    once an item with no `submenu` of its own is picked; `app.py`'s own
    `_render` wires it to `FileManager._menu_bar_activate`, which wraps
    `FileManager._on_menu_activated` with the same `_after_event` call
    every other dispatch path makes, replacing the `MenuActivated` branch
    `FileManager._dispatch` used to run for a raw `menu_bar` leaf.

    An item's own `key_equivalent` -- rebuilt fresh every frame too, same
    as the rest of this tree -- comes straight from `keymap.key_equivalent`,
    resolved for `keymap.context()`: the engine renders it into the right
    text itself (confirmed empirically: a `{"Literal": "ctrl+shift+n"}`
    paints `"Ctrl+Shift+N"`), so a menu's own shortcut hint can never drift
    from the chord that actually fires it. `None` where a command has no
    chord in this context (`MenuItem`'s own `key_equivalent` is `Optional`
    -- a bare `None` here paints no hint at all, same as the keyword being
    omitted). `undo_label`/`redo_label` (#78) are `fm._undo_label()`/
    `fm._redo_label()` -- already "Undo <name of the action>"/"Redo <name
    of the action>" or `None`, so this just picks the fallback text and
    `enabled` for whichever of those a direct caller leaves unset, the
    same "nothing to show yet" default a fresh session's empty stacks
    would give. `show_hidden`/`show_extensions` (#75) default to `Model`'s
    own defaults so a direct caller that doesn't pass them still gets the
    label a fresh session would show; "Show Filename Extensions" has no
    chord of its own to show (unlike "Show Hidden Files", which reuses
    `fm:accel:show_hidden`'s own Alt-.). `view_mode` (#49, #50, #129) is
    Finder's own mutually-exclusive radio set -- "as Icons"/"as List"/"as
    Columns"/"as Gallery", each `checked` only when it names the active
    tab's own mode, each with its own Cmd/Ctrl-1..4 chord. `view_mode`
    defaults to `Model`'s own default ("list") for the same direct-caller
    reason `show_hidden`/`show_extensions` do. `sort_col` (#85) feeds the
    View menu's own "Sort By" submenu, built from the exact same
    `overlays._sort_by_entries` the background context menu's own
    `sort_by_menu_items` already uses, so the two never drift apart --
    `fm` (below) is what that submenu also needs now (#206), to resolve
    each entry's *current* position rather than a fixed one. `fm`, unlike
    every other parameter above, is the live `FileManager` itself rather
    than one piece of state plucked out of it -- it only ever feeds
    `_command_enabled`, for the handful of items below whose own
    `keymap.Command.enabled` this reuses directly rather than threading
    one more boolean kwarg through for each (Get Info/Rename/Duplicate/
    Move to Trash/the Go menu's well-known-folder jumps/"Move Column
    Left"/"Right", #207); `None` (a direct caller building the wire dict
    to inspect its shape, same convention `_menu_bar_wire` in `tests/
    test_menu_bar.py` relies on) leaves every one of those enabled, the
    same "nothing to show yet" default `undo_label`/`redo_label` already
    fall back to. `fm` also feeds `_hidden_columns_for` (#207), for "Show
    View Options"'s own column-visibility checkmarks -- see that
    submenu's own doc."""
    hidden_columns = _hidden_columns_for(fm)
    file_menu = Menu(
        "&File",
        [
            MenuItem(
                _styled_text("New Tab"),
                id=MENU_FILE_NEW_TAB_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:new_tab"),
            ),
            MenuItem(
                _styled_text("New Folder"),
                id=MENU_FILE_NEW_FOLDER_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:new_folder"),
            ),
            MenuItem(
                _styled_text("Open"),
                id=MENU_FILE_OPEN_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:open"),
            ),
            MenuItem(
                _styled_text("Close Tab"),
                id=MENU_FILE_CLOSE_TAB_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:close_tab"),
            ),
            MenuSeparator(),
            MenuItem(
                _styled_text("Get Info"),
                id=MENU_FILE_GET_INFO_ID,
                enabled=_command_enabled(fm, "fm:accel:get_info"),
                key_equivalent=keymap.key_equivalent("fm:accel:get_info"),
            ),
            MenuItem(
                _styled_text("Rename"),
                id=MENU_FILE_RENAME_ID,
                enabled=_command_enabled(fm, "fm:accel:rename"),
                key_equivalent=keymap.key_equivalent("fm:accel:rename"),
            ),
            MenuItem(
                _styled_text("Duplicate"),
                id=MENU_FILE_DUPLICATE_ID,
                enabled=_command_enabled(fm, "fm:accel:duplicate"),
                key_equivalent=keymap.key_equivalent("fm:accel:duplicate"),
            ),
            MenuSeparator(),
            MenuItem(
                _styled_text(ops.DELETE_VERB),
                id=MENU_FILE_TRASH_ID,
                enabled=_command_enabled(fm, "fm:accel:trash"),
                key_equivalent=keymap.key_equivalent("fm:accel:trash"),
            ),
            MenuSeparator(),
            MenuItem(
                _styled_text("Find…"),
                id=MENU_FILE_FIND_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:search"),
            ),
            MenuSeparator(),
            MenuItem(
                _styled_text("Quit"),
                id=MENU_FILE_QUIT_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:quit"),
            ),
        ],
        id=MENU_FILE_ID,
    )
    edit_menu = Menu(
        "&Edit",
        [
            MenuItem(
                _styled_text(undo_label or "Undo"),
                id=MENU_EDIT_UNDO_ID,
                enabled=undo_label is not None,
                key_equivalent=keymap.key_equivalent("fm:accel:undo"),
            ),
            MenuItem(
                _styled_text(redo_label or "Redo"),
                id=MENU_EDIT_REDO_ID,
                enabled=redo_label is not None,
                key_equivalent=keymap.key_equivalent("fm:accel:redo"),
            ),
            MenuSeparator(),
            # No "Cut" row of its own yet: Cut has a real keyboard chord
            # and dimmed-render state (`ops._OpsMixin._cut`), just no Edit-
            # menu entry -- only Copy/Paste/Copy as Pathname get one here.
            MenuItem(
                _styled_text("Copy"),
                id=MENU_EDIT_COPY_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:copy"),
            ),
            MenuItem(
                _styled_text("Paste"),
                id=MENU_EDIT_PASTE_ID,
                enabled=has_clipboard,
                key_equivalent=keymap.key_equivalent("fm:accel:paste"),
            ),
            MenuItem(
                _styled_text("Copy as Pathname"),
                id=MENU_EDIT_COPY_AS_PATHNAME_ID,
                enabled=_command_enabled(fm, "fm:accel:copy_as_pathname"),
                key_equivalent=keymap.key_equivalent("fm:accel:copy_as_pathname"),
            ),
            # No "Select All" row either -- same "absent, not a made-up
            # chord" reason `keymap.py`'s own module doc gives.
        ],
        id=MENU_EDIT_ID,
    )
    view_menu = Menu(
        "&View",
        [
            MenuItem(
                _styled_text("Hide Sidebar" if sidebar_visible else "Show Sidebar"),
                id=MENU_VIEW_SIDEBAR_ID,
            ),
            MenuItem(
                _styled_text("Hide Preview" if preview_visible else "Show Preview"),
                id=MENU_VIEW_PREVIEW_ID,
            ),
            # Finder's own name for the bottom breadcrumb bar -- the folder
            # path is no longer in the toolbar by default (`toolbar_bar`).
            MenuItem(
                _styled_text("Hide Path Bar" if show_path_bar else "Show Path Bar"),
                id=MENU_VIEW_PATH_BAR_ID,
            ),
            # No "Show/Hide Status Bar" row: the status bar has no
            # visibility toggle of its own yet (same "absent, not a made-up
            # chord" rule as Cut/Select All above).
            MenuItem(
                _styled_text("Hide Hidden Files" if show_hidden else "Show Hidden Files"),
                id=MENU_VIEW_HIDDEN_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:show_hidden"),
            ),
            MenuItem(
                _styled_text(
                    "Hide Filename Extensions" if show_extensions else "Show Filename Extensions"
                ),
                id=MENU_VIEW_EXTENSIONS_ID,
            ),
            # Terminal only (`nerd_fonts` is `None` on a native window, which
            # bundles its own icon font): a remembered choice that applies on
            # the next launch.
            *(
                [
                    MenuItem(
                        _styled_text("Use Nerd Font Icons"),
                        id=MENU_VIEW_NERD_FONTS_ID,
                        checked=nerd_fonts,
                    )
                ]
                if nerd_fonts is not None
                else []
            ),
            MenuSeparator(),
            MenuItem(
                _styled_text("Show View Options"),
                id=MENU_VIEW_SHOW_VIEW_OPTIONS_ID,
                # Finder's own column-picker, held open as a submenu here
                # rather than a separate non-modal panel (#207, #98) -- the
                # same checkable list `overlays.column_menu_items` builds
                # for the background context menu's own "Columns" submenu
                # (that module's own doc on why there's no real header
                # right-click to anchor this at yet), plus "Move Column
                # Left/Right" underneath it: the menu-driven stand-in for a
                # real header drag this app can offer until
                # quadrauiJDonaghy/quadraui#3101 lands. `_COLUMN_TITLES`/
                # `_hidden_columns_for` are `overlays.column_menu_items`'s
                # own building blocks, rebuilt here as typed `MenuItem`s
                # instead of that raw-dict sibling -- same "`MenuBar`'s own
                # submenu walker needs `.id`" reason `view:sort_by`'s own
                # doc just gave.
                submenu=[
                    MenuItem(_styled_text(title), id=f"column:{col_id}", checked=col_id not in hidden_columns)
                    for title, col_id in _COLUMN_TITLES
                ]
                + [
                    MenuSeparator(),
                    MenuItem(
                        _styled_text("Move Column Left"),
                        id=MENU_VIEW_COLUMN_MOVE_LEFT_ID,
                        enabled=_command_enabled(fm, "fm:accel:column_move_left"),
                        key_equivalent=keymap.key_equivalent("fm:accel:column_move_left"),
                    ),
                    MenuItem(
                        _styled_text("Move Column Right"),
                        id=MENU_VIEW_COLUMN_MOVE_RIGHT_ID,
                        enabled=_command_enabled(fm, "fm:accel:column_move_right"),
                        key_equivalent=keymap.key_equivalent("fm:accel:column_move_right"),
                    ),
                ],
            ),
            MenuSeparator(),
            MenuItem(
                _styled_text("Sort By"),
                id="view:sort_by",
                # The same `(title, position)` pairs `overlays.
                # sort_by_menu_items` builds its own "Sort By" submenu
                # from (the background context menu's) -- `_sort_by_entries`
                # resolves each entry's *current* position against `fm`'s
                # own active tab (#206), not a fixed ordinal, so the two
                # menus' own column list can never drift apart either from
                # each other or from a real header click; `sort_col` (a
                # plain int, not `fm.sort_col`) is still all `checked`
                # itself needs once `_sort_by_entries` has resolved the
                # positions. Typed `MenuItem`s, unlike that raw-dict
                # sibling -- `MenuBar`'s own `submenu` walker
                # (`quadraui.app.nodes._menu_item_ids`) reads `.id` off
                # each entry, which a plain dict doesn't have.
                submenu=[
                    MenuItem(_styled_text(title), id=f"sort_by:{pos}", checked=sort_col == pos)
                    for title, pos in _sort_by_entries(fm)
                ],
            ),
            MenuSeparator(),
            MenuItem(
                _styled_text("as Icons"),
                id=MENU_VIEW_ICONS_ID,
                checked=view_mode == "icons",
                key_equivalent=keymap.key_equivalent("fm:accel:view_as_icons"),
            ),
            MenuItem(
                _styled_text("as List"),
                id=MENU_VIEW_LIST_ID,
                checked=view_mode == "list",
                key_equivalent=keymap.key_equivalent("fm:accel:view_as_list"),
            ),
            MenuItem(
                _styled_text("as Columns"),
                id=MENU_VIEW_COLUMNS_ID,
                checked=view_mode == "columns",
                key_equivalent=keymap.key_equivalent("fm:accel:view_as_columns"),
            ),
            MenuItem(
                _styled_text("as Gallery"),
                id=MENU_VIEW_GALLERY_ID,
                checked=view_mode == "gallery",
                key_equivalent=keymap.key_equivalent("fm:accel:view_as_gallery"),
            ),
        ],
        id=MENU_VIEW_ID,
    )
    go_menu = Menu(
        "&Go",
        [
            MenuItem(
                _styled_text("Back"),
                id=MENU_GO_BACK_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:back"),
            ),
            MenuItem(
                _styled_text("Forward"),
                id=MENU_GO_FORWARD_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:forward"),
            ),
            MenuItem(
                _styled_text("Enclosing Folder"),
                id=MENU_GO_ENCLOSING_FOLDER_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:enclosing_folder"),
            ),
            MenuSeparator(),
            MenuItem(
                _styled_text("Home"),
                id=MENU_GO_HOME_ID,
                enabled=_command_enabled(fm, "fm:accel:go_home"),
                key_equivalent=keymap.key_equivalent("fm:accel:go_home"),
            ),
            MenuItem(
                _styled_text("Desktop"),
                id=MENU_GO_DESKTOP_ID,
                enabled=_command_enabled(fm, "fm:accel:go_desktop"),
                key_equivalent=keymap.key_equivalent("fm:accel:go_desktop"),
            ),
            MenuItem(
                _styled_text("Documents"),
                id=MENU_GO_DOCUMENTS_ID,
                enabled=_command_enabled(fm, "fm:accel:go_documents"),
                key_equivalent=keymap.key_equivalent("fm:accel:go_documents"),
            ),
            MenuItem(
                _styled_text("Downloads"),
                id=MENU_GO_DOWNLOADS_ID,
                enabled=_command_enabled(fm, "fm:accel:go_downloads"),
                key_equivalent=keymap.key_equivalent("fm:accel:go_downloads"),
            ),
            MenuSeparator(),
            MenuItem(
                _styled_text("Go to Folder…"),
                id=MENU_GO_GOTO_FOLDER_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:goto_folder"),
            ),
        ],
        id=MENU_GO_ID,
    )
    help_menu = Menu(
        "&Help",
        [
            MenuItem(
                _styled_text("Keyboard Shortcuts"),
                id=MENU_HELP_SHORTCUTS_ID,
                key_equivalent=keymap.key_equivalent("fm:accel:help"),
            ),
            MenuItem(_styled_text("About quadrafiles"), id=MENU_HELP_ABOUT_ID),
        ],
        id=MENU_HELP_ID,
    )
    menus = [file_menu, edit_menu, view_menu, go_menu]
    # Window is macOS only (the issue's own line): Finder's Window menu is
    # native window management (Minimize/Zoom/tab cycling), which only
    # means anything once this leaf actually installs into AppKit's own
    # system menu bar (quadraui#2560) -- WIN_LINUX/TUI never get the row at
    # all, rather than a Window menu with nothing real behind it.
    if keymap.context() == keymap.MAC:
        menus.append(
            Menu(
                "&Window",
                [
                    MenuItem(
                        _styled_text("Next Tab"),
                        id=MENU_WINDOW_NEXT_TAB_ID,
                        key_equivalent=keymap.key_equivalent("fm:accel:next_tab"),
                    ),
                    MenuItem(
                        _styled_text("Previous Tab"),
                        id=MENU_WINDOW_PREV_TAB_ID,
                        key_equivalent=keymap.key_equivalent("fm:accel:prev_tab"),
                    ),
                ],
                id=MENU_WINDOW_ID,
            )
        )
    menus.append(help_menu)
    return MenuBar(menus, id=MENU_BAR_ID, on_activate=on_activate)


# --- chrome: tab strip ---------------------------------------------------------

TAB_BAR_ID = "fm:tabs"


def tab_bar(fm) -> Node:
    """The one-row `tab_bar` leaf: one tab per open browsing location, the
    active one marked, closable once there's more than one.

    A hand-built `quadraui.app.Node` wrapping the exact same `tab_bar`
    wire leaf this app always painted, rather than the off-the-shelf
    `quadraui.app.Tabs` constructor (JDonaghy/quadraui#3092's own
    `on_reorder`): `Tabs` is a different widget, one that owns and
    renders every tab's own content and whose TUI strip reserves two
    blank rows under the tab labels (JDonaghy/quadraui#2446, confirmed
    still live on the installed build) -- only the active tab's own
    content is ever built here (`details.grid_leaf`), and adopting
    `Tabs` would mean building every open tab's content just to paint
    the strip, plus those two extra blank rows this app has never shown.
    `Node` is the same low-level building block `Tabs`/`MenuBar`/every
    other constructor in `quadraui.app.nodes` is itself written on top
    of: using it directly here keeps this leaf's wire shape byte-for-
    byte unchanged while still registering `on_activate`/`on_close`/
    `on_reorder` through the engine's own callback registry
    (`_CONTAINER_EVENT_MAP["TabBar"]`, which matches on the wire event's
    own container key regardless of which constructor built the widget
    that raised it) instead of `FileManager._dispatch`'s own `"TabBar"`
    branch -- `on_reorder` (`FileManager._reorder_tabs`) is new: the raw
    leaf this app built before had no callback wired for it at all, so a
    tab drag-reorder gesture had nowhere to go."""
    i = fm.active_tab
    closable = len(fm.open) > 1

    def build(node_id: str, _children: dict) -> dict:
        return {
            "id": node_id,
            "tab_bar": {
                "id": node_id,
                "tabs": [
                    {"label": fm._folder_label(f), "is_active": n == i, "is_closable": closable}
                    for n, f in enumerate(fm.open)
                ],
                "show_tab_close": closable,
            },
            # #251: a details-grid row (or the multi-selection) dropped
            # onto a tab moves/copies it into that tab's own folder --
            # `"rows"` (rather than the bare legacy `True`/`"widget"`) is
            # what gives `on_drop` a real `target_idx` (the tab index
            # under the pointer) instead of always `None`
            # (`DragGestureWireEvent`'s own doc). A sibling of `"id"`/
            # `"tab_bar"` here, not nested inside it -- `LeafCommon`'s own
            # shape every `_drag_role_wire` caller (`quadraui.app.nodes`)
            # merges onto, which this hand-built leaf mirrors by hand.
            # Never a drag source of its own: only `on_reorder`'s existing
            # press-drag-release moves a tab, not this generic gesture.
            "drop_target": "rows",
        }

    def on_activate(index: int) -> None:
        if index != fm.active_tab and 0 <= index < len(fm.open):
            fm.active_tab = index
            fm._set_selected_file(None)
        fm._after_event()

    def on_close(index: int) -> None:
        fm._close_tab(index)
        fm._after_event()

    def on_reorder(from_index: int, to_index: int) -> None:
        fm._reorder_tabs(from_index, to_index)
        fm._after_event()

    def on_drop(source_id: str, indices: list[int], target_idx: int | None, modifiers: dict) -> None:
        target = None
        if target_idx is not None and 0 <= target_idx < len(fm.open):
            target = fm.open[target_idx]
        fm._on_rows_dropped(source_id, indices, target, modifiers)
        fm._after_event()

    return Node(
        "tab_bar",
        TAB_BAR_ID,
        {
            "on_activate": on_activate,
            "on_close": on_close,
            "on_reorder": on_reorder,
            "on_drop": on_drop,
        },
        {},
        build,
    )


# --- chrome: address bar --------------------------------------------------------
#
# `address_bar_segments`'s own `StatusBar`-shaped crumb segments keep this
# prefix for a plain-folder tab's crumb `action_id` (depth 0 being the
# filesystem root) even though `chrome.address_bar` itself now reaches a
# crumb click through a typed `Breadcrumbs`' own `CrumbClicked` (`index`,
# not an `action_id` string) instead: `tests/test_navigation.py`'s own
# `test_the_address_bar_shows_the_path_as_breadcrumbs` and
# `tests/test_sidebar.py`'s own `test_clicking_a_place_shows_it_in_the_
# active_tab` still call `address_bar_segments` directly to check the
# breadcrumb chain/action-id shape without going through a live render.
CRUMB_ACTION_PREFIX = "fm:crumb:"

# The address row's own `‹`/`›` Back/Forward buttons -- the one mouse path
# those two have left once the toolbar row that used to carry them was
# dropped (the keyboard chords and the Go menu's own "Back"/"Forward"
# items still reach the identical `Command`, `keymap.BY_ID["fm:accel:
# back"/"fm:accel:forward"]`). Finder puts them at the left of its own
# path bar; this app follows, ahead of the breadcrumbs/search field either
# kind of tab otherwise starts with.
ADDR_BACK_ACTION = "fm:addr:back"
ADDR_FORWARD_ACTION = "fm:addr:forward"

# The status line's own progress gauge segment (#197) -- `status_leaf`'s
# only clickable segment, painted while `fm._task_engine` has at least one
# job still running. A click opens the Show Tasks overlay
# (`FileManager._on_status_segment_click` -> `_open_tasks_overlay`),
# listing every running job with its own Cancel.
TASKS_GAUGE_ACTION = "fm:tasks_gauge"


def _folder_chain(folder) -> list:
    """`folder`'s own ancestor chain, oldest (the filesystem root) first,
    `folder` itself last -- shared by `address_bar_segments`'s own
    `StatusBar`-segment case and `_breadcrumb_crumbs`'s typed
    `Breadcrumbs` case so this walk lives once."""
    chain = []
    node = folder
    while node is not None:
        chain.append(node)
        node = node.parent
    chain.reverse()
    return chain


def _breadcrumb_crumbs(fm, folder) -> list[dict]:
    """One `Crumb` `TypedDict` per ancestor in `_folder_chain`, for
    `chrome.address_bar`'s own typed `Breadcrumbs` -- the plain-folder-
    tab case `address_bar_segments` instead renders as `StatusBar`
    segments for a search tab's scope toggle."""
    return [{"text": fm._folder_label(crumb)} for crumb in _folder_chain(folder)]


def _nav_segments(fm, index: int) -> list[dict]:
    """The two `‹`/`›` segments every tab's own address bar leads with
    (`ADDR_BACK_ACTION`/`ADDR_FORWARD_ACTION`'s own doc). Dimmed and
    unclickable (`_segment`'s own `dim` kwarg, no `action_id`) once
    `fm.back`/`fm.forward` -- `index`'s own tab, not necessarily the
    active one, though every call site today only ever passes that --
    has nothing on its stack, the same "nothing to click, don't paint it
    clickable" rule `_menu_bar`'s own `enabled=` kwargs already follow
    for Undo/Redo."""
    can_back = bool(fm.back[index])
    can_forward = bool(fm.forward[index])
    return [
        _segment(fm, " ‹ ", dim=not can_back, action_id=ADDR_BACK_ACTION if can_back else None),
        _segment(fm, " › ", dim=not can_forward, action_id=ADDR_FORWARD_ACTION if can_forward else None),
    ]


def _title_band_rgba(fm) -> dict:
    from ..theme import _CONTENT_DARK, _CONTENT_LIGHT, _STATUS_DARK_BG

    r, g, b = _CONTENT_DARK if fm._status_bg == _STATUS_DARK_BG else _CONTENT_LIGHT
    return {"r": r, "g": g, "b": b, "a": 255}


def _segment(
    fm,
    text: str,
    *,
    accent: bool = False,
    bold: bool = False,
    dim: bool = False,
    action_id: str | None = None,
) -> dict:
    """One `StatusBarSegment`: styled text with the colors
    `FileManager._apply_system_theme`/its `SystemThemeChanged` handling
    most recently picked for the current OS light/dark preference (see
    `_STATUS_DARK_FG`'s own doc for why this needs its own instance-level
    colors rather than theme-driven `StyledText`). `action_id`, left unset
    everywhere but the preview header's close control and the address
    bar's own clickable segments, makes the segment clickable -- a click
    raises a `StatusBar`/`SegmentClicked` event carrying it back, which a
    typed `StatusBar`'s own `on_segment_click` receives directly. `dim`
    (`_nav_segments`'s own Back/Forward buttons, greyed out with nothing
    to go to) paints `fm._muted_fg` in place of the usual fg -- a caller
    using it should also leave `action_id` unset, since nothing here stops
    a dimmed segment from still being clickable."""
    segment = {
        "text": text,
        "fg": fm._muted_fg if dim else (fm._status_accent if accent else fm._status_fg),
        "bg": fm._status_bg,
        "bold": bold,
    }
    if action_id is not None:
        segment["action_id"] = action_id
    return segment


def _as_title_bar_content(node: Node) -> Node:
    """Wraps `node`'s own built wire dict in the sibling `"title_bar":
    true` key (#219) -- the generic App engine's own marker
    (quadraui#3353/#3374) for a leaf that is title-bar content rather
    than an ordinary in-window one: it carves `Backend::
    titlebar_control_inset` out of that leaf's own leading edge before
    resolving/painting it, so nothing it paints lands under
    backend-drawn window controls (AppKit's traffic lights, say). A
    plain wire-dict sibling key, not a different node kind, so this
    only ever needs to patch `node`'s own `build` closure -- every other
    field (`id`, `callbacks`, `children`, `layout`) carries over
    unchanged via `dataclasses.replace`, exactly the way `node` itself
    would resolve with no wrapping at all. A no-op in effect on every
    backend whose own `titlebar_control_inset` is the empty rect (every
    backend but a `client_side_titlebar` macOS window, see
    `FileManager.native_titlebar_search`'s own doc) -- this only ever
    gets called once that flag is already on, so the engine-level no-op
    is academic here, not load-bearing."""
    inner_build = node.build

    def build(node_id: str, children: dict) -> dict:
        wire = inner_build(node_id, children)
        wire["title_bar"] = True
        return wire

    return dataclasses.replace(node, build=build)


def title_bar_search_leaf(fm) -> Node:
    """The search field alone (#219), carved out of the active tab's own
    `address_bar` (that function's own doc, and `address_bar_segments`'
    -- both drop it from their usual place whenever `fm.
    native_titlebar_search` is set) and placed in the real title-bar
    band via `_as_title_bar_content` instead. One leaf for the whole
    window, not one per tab: there is only one real title bar, so
    switching tabs changes which folder's query this shows the same way
    switching tabs already changes which folder's breadcrumbs/grid show,
    with no separate per-tab state of its own to carry. Reuses
    `_search_field_segment`'s own live-query/placeholder/edit-caret
    rendering and `SEARCH_FIELD_ACTION`'s own click-to-start-search
    behavior -- the search tab's scope toggle (This Mac | folder) stays
    in the row below regardless, since only the field itself is
    Finder's own title-bar content, not the scope picker beside it."""
    folder = fm.cursor

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == SEARCH_FIELD_ACTION and fm.edit_mode is None:
            fm._start_search()
        fm._after_event()

    leaf = StatusBar(
        [],
        [_search_field_segment(fm, folder)],
        id="fm:titlebar:search",
        on_segment_click=on_segment_click,
        size="content",
    )
    return _as_title_bar_content(leaf)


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


def address_bar_segments(fm, folder, index: int | None = None) -> dict:
    """`{"left_segments": [...], "right_segments": [...]}` for one tab's
    address bar, `_nav_segments`' own `‹`/`›` Back/Forward pair always
    leading `left_segments` (`index` defaults to `fm.active_tab`, the only
    tab any call site below actually renders). A search tab's scope
    toggle (#56, Finder's own "Search: This Mac | <folder>" bar, each
    scope a clickable segment) has no `Breadcrumbs` field to carry it, so
    that case stays a `StatusBar` `chrome.address_bar` renders directly.
    The plain-folder-chain case below renders through a typed
    `Breadcrumbs` there instead (JDonaghy/quadraui#2452/#3093) -- this
    function still builds the equivalent `StatusBar`-shaped segments for
    it too, purely for `tests/test_navigation.py`'s own
    `test_the_address_bar_shows_the_path_as_breadcrumbs`/
    `tests/test_sidebar.py`'s own
    `test_clicking_a_place_shows_it_in_the_active_tab`, which call this
    directly to check the breadcrumb chain without going through a live
    render; `_breadcrumb_crumbs` is what the real `Breadcrumbs` render
    path uses. Only the active tab's crumbs are live; the others aren't
    on screen.

    `right_segments` omits the search field entirely once `fm.
    native_titlebar_search` is set (#219) -- `chrome.
    title_bar_search_leaf` paints it in the real title-bar band instead,
    and showing it in both places at once would be the one thing this
    bar and the title bar genuinely duplicate."""
    if index is None:
        index = fm.active_tab
    nav = _nav_segments(fm, index)
    right_segments = [] if fm.native_titlebar_search else [_search_field_segment(fm, folder)]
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
        return {"left_segments": nav + segments, "right_segments": right_segments}
    chain = _folder_chain(folder)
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
    return {"left_segments": nav + segments, "right_segments": right_segments}


def _goto_field_leaf(fm, index: int) -> Node:
    """#76's "Go to Folder" row: the crumbs swapped for a one-row
    `TextField` holding `fm.edit_text` (`FileManager._start_goto`'s own
    doc), with `fm.edit_error` -- set once an Enter doesn't resolve to a
    real folder -- painted as a trailing status segment rather than a
    second row, since the address bar only ever gets one chrome row
    (`details.details_pane`'s own doc). `has_focus=True` is the same
    paint-hint-only convention `chrome.edit_leaf` already uses: real
    engine focus stays on nothing while `edit_mode` is open
    (`FileManager.edit_mode`'s own setter), so typed characters/Tab/Enter/
    Escape all still reach `FileManager._handle_edit_key`'s own
    hand-rolled path, never this node's own (omitted) `on_change`/
    `on_submit`/`on_cancel`."""
    text = fm.edit_text
    field = TextField(
        text,
        id=f"fm:goto:{index}",
        selection=(len(text.encode("utf-8")), None),
        has_focus=True,
        size="1fr",
    )
    if not fm.edit_error:
        return field
    return Row(
        field,
        StatusBar(
            [],
            [_segment(fm, f" {fm.edit_error} ", accent=True, bold=True)],
            id=f"fm:goto:{index}:error",
            size="content",
        ),
    )


def _on_nav_click(fm, clicked_id: str) -> bool:
    """`ADDR_BACK_ACTION`/`ADDR_FORWARD_ACTION` -> `fm._go_back`/
    `fm._go_forward`, shared by both of `address_bar`'s own
    `on_segment_click` callbacks below so the `‹`/`›` buttons behave the
    same regardless of which tab shape they're leading. `True` once
    `clicked_id` was one of these two, so a caller whose own segments
    carry other ids of their own (the search tab's scope toggle) knows
    whether it still needs to handle the click itself."""
    if clicked_id == ADDR_BACK_ACTION:
        fm._go_back()
        return True
    if clicked_id == ADDR_FORWARD_ACTION:
        fm._go_forward()
        return True
    return False


def path_bar(fm, index: int, folder, *, size="1fr", node_id: str | None = None) -> Node:
    """The typed `Breadcrumbs` path for `folder` -- the old default address
    bar's centre, and now Finder's opt-in bottom "Path Bar" (View > Show
    Path Bar, `fm.show_path_bar`). `on_click` (a `CrumbClicked`) navigates;
    `on_edit_request` (a click on the crumbs' own empty trailing space)
    opens the same "Go to Folder" field; `on_crumb_menu` (a crumb
    right-click) opens its sibling-folder dropdown. Each callback runs the
    post-dispatch work `_after_event` does, since `App._dispatch` claims the
    click ahead of `fm._handle`."""

    def on_crumb_click(crumb_index: int) -> None:
        fm._on_crumb(crumb_index)
        fm._after_event()

    def on_edit_request() -> None:
        if fm.edit_mode is None:
            fm._start_goto()
        fm._after_event()

    def on_crumb_menu(crumb_index: int, position: dict) -> None:
        if fm.edit_mode is None:
            fm._on_crumb_menu(crumb_index, position)
        fm._after_event()

    return Breadcrumbs(
        _breadcrumb_crumbs(fm, folder),
        id=node_id or f"fm:addr:{index}",
        on_click=on_crumb_click,
        on_edit_request=on_edit_request,
        on_crumb_menu=on_crumb_menu,
        size=size,
    )


# --- chrome: Finder-style toolbar ------------------------------------------------
#
# Button ids of `toolbar_bar`'s `ToolbarStrip`. Back/Forward reuse
# `ADDR_BACK_ACTION`/`ADDR_FORWARD_ACTION` so `_on_nav_click` stays the one
# dispatch for both address styles.
TOOLBAR_NAV_GROUP_ID = "fm:tb:nav"
TOOLBAR_VIEW_ID = "fm:tb:view"
TOOLBAR_SORT_ID = "fm:tb:sort"
TOOLBAR_TAG_ID = "fm:tb:tag"
TOOLBAR_SHARE_ID = "fm:tb:share"
TOOLBAR_MORE_ID = "fm:tb:more"
# Listing-pane widths (character cells) at which the optional buttons appear:
# the View dropdown from `TOOLBAR_VIEW_CELLS`, Tag + Share from
# `TOOLBAR_FULL_CELLS`. Below that they are dropped app-side so the strip keeps
# room for Back/Forward and the folder title.
TOOLBAR_VIEW_CELLS = 52
TOOLBAR_FULL_CELLS = 64
# TUI cell budget (see `toolbar_bar`): the search field + row padding beside
# the strip, the always-present Back/Forward + Sort, the title's bounds, and
# the four view icons.
_TOOLBAR_TUI_RESERVED = 12
_TOOLBAR_TUI_NAV_SORT_CELLS = 25
_TOOLBAR_TUI_TITLE_MIN = 4
_TOOLBAR_TUI_TITLE_MAX = 24
_TOOLBAR_TUI_VIEW_CELLS = 24

# Blank space between adjacent toolbar buttons, in nominal wire pixels (the
# gallery/inspector spacing scale's `_SPACE_SM`; not imported -- `details`
# imports this module).
_TOOLBAR_ITEM_GAP_PX = 2.0
# Padding inside each title-band button's pill (px per side). 5.0 and 2.0 both left the
# four view icons visibly spread out.
_TOOLBAR_BUTTON_PADDING_PX = 0.0
_VIEW_MODE_TITLES = {"icons": "Icons", "list": "List", "columns": "Columns", "gallery": "Gallery"}


# The toolbar's icon-only buttons (Finder-style): `key -> (codicon glyph,
# fallback letter)`. A `ToolbarStrip` button's `icon` is a plain glyph string
# (the typed `Icon` is blank in the terminal, quadraui#2309), so the app picks:
# the codicon codepoint (`quadraui`'s own `codicon_names` table) wherever the
# codicon font is available -- every native window bundles it, a terminal
# only with Nerd Fonts (`fm._nerd_fonts_enabled`) -- else a letter, so a
# plain terminal still gets a usable (if terse) button.
_TOOLBAR_ICONS = {
    "icons": ("\ueae6", "I"),  # extensions: a grid of tiles
    "list": ("\ueb17", "L"),  # list-unordered
    "columns": ("\uebeb", "C"),  # layout: panes side by side
    "gallery": ("\uebd2", "G"),  # layers: stacked pictures
    "tag": ("\ueb2a", "T"),  # paintcan: tag colours
    "share": ("\ueb14", "S"),  # link-external: out of a box
}
_VIEW_MODES = ("icons", "list", "columns", "gallery")
_VIEW_MODE_TOOLTIPS = {"icons": "as Icons", "list": "as List", "columns": "as Columns", "gallery": "as Gallery"}
_TOOLBAR_VIEW_PREFIX = "fm:tb:view:"


def toolbar_icon(fm, key: str) -> str:
    """The glyph (or fallback letter) the toolbar paints for `key`."""
    glyph, letter = _TOOLBAR_ICONS[key]
    return glyph if (fm.pixel_badges or fm._nerd_fonts_enabled) else letter


def unified_toolbar(fm) -> bool:
    """Whether the toolbar (Back/Forward, title, dropdowns) lives in the
    native title-bar row beside the traffic lights and the search field,
    Finder-style, instead of in its own row under it. Only on a macOS native
    window (`native_titlebar_search`), for a plain folder tab: a search tab or
    the Go to Folder field still need their own in-pane row."""
    return (
        fm.native_titlebar_search
        and fm.address_style == "finder"
        and fm.edit_mode != "goto"
        and _search_of(fm.cursor) is None
    )


def hoisted_toolbar(fm) -> bool:
    """Whether the toolbar is lifted out of the listing pane into its own
    full-width row under the menu bar. Every host without the macOS
    title-row strip (Windows, Linux GTK, and the terminal, where Gallery
    squeezed the toolbar into the left pane and dropped its view buttons): left inside the listing pane, the
    toolbar shrank and its right-hand buttons jumped left whenever the
    inspector pane opened beside the listing (switching to Columns or
    Gallery) -- the button you just pressed moved. A full-width row never
    changes size with the panes below it. Same plain-folder-tab conditions as
    `unified_toolbar`."""
    return (
        not fm.native_titlebar_search
        and fm.address_style == "finder"
        and fm.edit_mode != "goto"
        and _search_of(fm.cursor) is None
    )


def toolbar_bar(fm, index: int, folder, *, title_bar: bool = False) -> Node:
    """Tab `index`'s Finder-style toolbar row (the default `address_style`):
    a Back/Forward pair, the folder's own name as a title (no ancestor crumbs
    -- the path is the opt-in Path Bar's job), then right-aligned View, Sort,
    Tag, Share and "..." dropdown buttons, and the search field.

    A `ToolbarStrip`: `on_menu(id, rect)` fires when a `MenuButton` is
    clicked but the engine pops nothing up, so each id is handed to
    `fm._on_toolbar_menu`, which builds the menu and anchors it just below
    the clicked button's own `rect` (quadraui 0.26, #3647).
    The search field stays the existing one-segment `StatusBar` because the
    strip's embedded `Field` has no Python callbacks yet
    (JDonaghy/quadraui#3648); its id `fm:addr:{index}:search` and its
    omission under `fm.native_titlebar_search` are unchanged. The strip's
    icon vocabulary is still plain glyph strings (quadraui#2309), so buttons
    carry text labels."""
    can_back = bool(fm.back[index])
    can_forward = bool(fm.forward[index])

    def on_click(button_id: str, _active: bool) -> None:
        if button_id.startswith(_TOOLBAR_VIEW_PREFIX):
            fm._set_view_mode(button_id[len(_TOOLBAR_VIEW_PREFIX):])
        elif button_id in (TOOLBAR_TAG_ID, TOOLBAR_SHARE_ID):
            fm._on_toolbar_menu(button_id)  # icon buttons that open the same dropdowns
        else:
            _on_nav_click(fm, button_id)
        fm._after_event()

    def on_menu(menu_id: str, rect: dict) -> None:
        fm._on_toolbar_menu(menu_id, rect)
        fm._after_event()

    def on_search_click(clicked_id: str) -> None:
        if clicked_id == SEARCH_FIELD_ACTION and fm.edit_mode is None:
            fm._start_search()
        fm._after_event()

    def menu_button(button_id: str, label: str) -> dict:
        return {"MenuButton": {"id": button_id, "label": label, "menu": []}}

    from . import details  # lazily: `details` imports this module

    # Width budget, in cells, of the pane this toolbar sits in (the listing
    # pane -- narrower than the window once the sidebar/inspector take their
    # share): the strip is `overflow="Clip"` and would cut the *leading*
    # Back/Forward + title off first, so the optional buttons are dropped
    # app-side in order Tag/Share, then View, as the pane narrows.
    pane_cells = details._grid_pane_width_cells(fm) / max(1.0, fm._char_width)
    if title_bar or hoisted_toolbar(fm):
        # The unified (or hoisted) strip spans the window (less the search
        # field), not the listing pane.
        pane_cells = fm._viewport_width / max(1.0, fm._char_width) - 24
    if fm.pixel_badges and not title_bar:
        # A native window without the unified title-row strip (Windows, Linux
        # GTK): the viewport/char-width this budget is measured in is stale
        # there (quadraui#3717), so it reads far too narrow and hid the view
        # switcher, Tag and Share on a 1900px window. Native windows are
        # never narrower than the full set, so show it.
        pane_cells = max(pane_cells, TOOLBAR_FULL_CELLS)
    # TUI only (the native layouts keep the `pane_cells` thresholds above,
    # unchanged): a cell budget for the strip, spent in priority order --
    # Back/Forward + Sort always, then the (ellipsised) folder title, the
    # four view icons, Tag/Share, "...".
    tui_budget = not fm.pixel_badges and not title_bar
    title_text = fm._folder_label(folder)
    show_title = True
    show_view = pane_cells >= TOOLBAR_VIEW_CELLS
    show_extras = pane_cells >= TOOLBAR_FULL_CELLS
    show_more = True
    if tui_budget:
        remaining = int(pane_cells) - _TOOLBAR_TUI_RESERVED - _TOOLBAR_TUI_NAV_SORT_CELLS
        want = min(len(title_text) + 1, _TOOLBAR_TUI_TITLE_MAX)
        show_title = remaining >= _TOOLBAR_TUI_TITLE_MIN
        room = 0
        if show_title:
            # The title is guaranteed a short ellipsised stub; the view
            # icons are funded next, and the title then grows into what
            # is left.
            room = min(want, _TOOLBAR_TUI_TITLE_MIN)
            remaining -= room + 1
        show_view = remaining >= _TOOLBAR_TUI_VIEW_CELLS
        if show_view:
            remaining -= _TOOLBAR_TUI_VIEW_CELLS
        if show_title:
            grow = min(want - room, max(0, remaining - 6 * 3))
            room += grow
            remaining -= grow
            if len(title_text) + 1 > room:
                title_text = title_text[: max(1, room - 2)].rstrip() + "…"
        n_extra = (1 if fm._tags_supported else 0) + 1
        show_extras = remaining >= 6 * n_extra
        if show_extras:
            remaining -= 6 * n_extra
        show_more = remaining >= 7
    buttons: list = [
        # Clear of the traffic lights: the engine's carve ends exactly at
        # them, and a leaf's own padding is not applied inside it.
        *([{"Label": {"text": "   "}}] if title_bar else []),
        {
            "Group": {
                "id": TOOLBAR_NAV_GROUP_ID,
                "exclusive": False,
                "items": [
                    {"Action": {"id": ADDR_BACK_ACTION, "label": "  ‹  " if title_bar else "‹", "enabled": can_back, "tooltip": "Back"}},
                    {"Action": {"id": ADDR_FORWARD_ACTION, "label": "  ›  " if title_bar else "›", "enabled": can_forward, "tooltip": "Forward"}},
                ],
            }
        },
        *(
            [{"Label": {"text": f"   {fm._folder_label(folder)}" if title_bar else f" {title_text}", "fg": fm._status_fg}}]
            if show_title
            else []
        ),
        "Spacer",
    ]
    def icon_button(button_id: str, key: str, tooltip: str, *, active: bool | None = None) -> dict:
        action = {"id": button_id, "label": "", "icon": toolbar_icon(fm, key), "tooltip": tooltip}
        if active is not None:
            action["is_active"] = active
        return {"Action": action}

    if show_view:
        # Finder's view switcher: one segmented control, the current view lit.
        for mode in _VIEW_MODES:
            buttons.append(
                icon_button(f"{_TOOLBAR_VIEW_PREFIX}{mode}", mode, _VIEW_MODE_TOOLTIPS[mode], active=fm.view_mode == mode)
            )
    buttons.append(menu_button(TOOLBAR_SORT_ID, "Sort"))
    if show_extras:
        if fm._tags_supported:
            buttons.append(icon_button(TOOLBAR_TAG_ID, "tag", "Tag"))
        buttons.append(icon_button(TOOLBAR_SHARE_ID, "share", "Share"))
    if show_more:
        buttons.append(menu_button(TOOLBAR_MORE_ID, "…"))
    strip = ToolbarStrip(
        buttons,
        id=f"fm:addr:{index}:toolbar",
        overflow="Clip",
        item_gap=_TOOLBAR_ITEM_GAP_PX if fm.pixel_badges else 1.0,  # surface-native: a cell on the TUI, pixels on a real native window (`_char_width` stays 1.0 there, see `details.native_text_fit`)
        on_click=on_click,
        on_menu=on_menu,
        size="1fr",
        # The title band's own colour (the content colour, as in Finder); the
        # search field stays the slightly lighter chrome shade, like Finder's.
        bg=_title_band_rgba(fm) if title_bar else None,
        # quadraui 0.24 (#3729): pill height/padding and centring, set once on
        # the strip so every button in the bar is consistent. Pixel backends
        # only; the TUI ignores them.
        valign="Center" if title_bar else None,
        button_padding=_TOOLBAR_BUTTON_PADDING_PX if title_bar else None,
        button_height=24.0 if title_bar else None,
    )
    if title_bar:
        # The strip alone, as title-bar content (the leaf-only `title_bar`
        # marker carves the traffic lights out of its leading edge, so no
        # padding of its own): `FileManager._render` puts it in the title row.
        leaf = _as_title_bar_content(strip)
        leaf.layout["size"] = {"Weight": 1.0}
        leaf.layout["align_self"] = "stretch"  # fill the row's full height so the band is painted edge to edge...
        leaf.layout["padding"] = {"top": 2.0, "bottom": 2.0}
        return leaf
    children = [strip]
    if not fm.native_titlebar_search:
        children.append(
            StatusBar(
                [],
                [_search_field_segment(fm, folder)],
                id=f"fm:addr:{index}:search",
                on_segment_click=on_search_click,
                size="content",
            )
        )
    # Breathing room: side padding and a gap between the strip and the search
    # field (nominal wire pixels, so a few px natively and rounded away on the
    # TUI's cell grid -- the same spacing scale as the rest of the gallery).
    return Row(*children, padding={"x": details._SPACE_SM, "y": 0.0}, gap=details._SPACE_SM)


def address_bar(fm, index: int, folder) -> Node:
    """Tab `index`'s own address bar, `‹`/`›` Back/Forward buttons always
    leading it (`ADDR_BACK_ACTION`/`ADDR_FORWARD_ACTION`'s own doc) --
    Finder's own toolbar position, now that there is no toolbar row left
    to carry them. While "Go to Folder" (#76) is open for the active tab,
    this is just `_goto_field_leaf` -- a one-row path field, no crumbs,
    search field or nav buttons at all. Otherwise: a search tab (#56) is
    a typed `StatusBar`, its scope toggle/search field both
    `SegmentClicked` through one `on_segment_click` -- `Breadcrumbs` has
    no field for either (`address_bar_segments`'s own doc), so the nav
    buttons ride in the same segment list there, `address_bar_segments`'s
    own `_nav_segments` prefix. A plain folder tab is a typed
    `Breadcrumbs` for the path (`on_click`, a `CrumbClicked`;
    `on_edit_request`, a click on the crumbs' own empty trailing space,
    opens the same "Go to Folder" field; `on_crumb_menu`, a crumb
    right-click, opens its sibling-folder dropdown --
    `FileManager._start_goto`/`_on_crumb_menu`'s own docs) in a `Row`
    beside a second, single-segment `StatusBar` carrying just the search
    field (`_search_field_segment`) pinned to the bar's own right edge
    (`size="content"`), and a third, leading `StatusBar` carrying the nav
    buttons (`_nav_segments`, also `size="content"`) -- `Breadcrumbs`
    takes whatever's left (`size="1fr"`). Either way, `App._dispatch`
    claims the click before `fm._handle` ever runs (the module doc's own
    note on replacing `_dispatch`'s old string-`action_id` branches with
    on-node callbacks), so each callback here -- not `_handle` -- is what
    must run the post-dispatch work `_after_event` does (native-chrome
    priming, the window-title resync, the quit check).

    The breadcrumb row itself is a deliberate choice independent of where
    the search field ends up living: besides the path display, it is the
    only chrome that carries per-crumb navigation (`on_click`), the
    sibling-folder jump menu (`on_crumb_menu`), and the "Go to Folder"
    entry point (`on_edit_request`) -- affordances a native title bar has
    no room for. Finder's own equivalent view drops the breadcrumb path
    because its search field already lives in the title bar and crumb
    navigation is a secondary gesture there; this app keeps the row
    regardless, since those three affordances have nowhere else to go --
    true now that #219 actually moves the field (quadraui#3353/#3374
    unblocked #185's own deferred half), not just when that move was
    still blocked upstream.

    `fm.native_titlebar_search` (#219) drops the trailing search-field
    `StatusBar` from the plain-folder-tab `Row` below, and
    `address_bar_segments` drops it from a search tab's own
    `right_segments` the same way -- `chrome.title_bar_search_leaf`
    paints the one, window-wide field `_render` places beside the menu
    bar instead. Unset (the TUI's permanent state, and every other
    backend's too -- that flag's own doc), this function's own shape is
    unchanged from before #219."""
    if fm.edit_mode == "goto":
        return _goto_field_leaf(fm, index)
    search = _search_of(folder)
    if search is not None:
        segments = address_bar_segments(fm, folder, index)

        def on_segment_click(clicked_id: str) -> None:
            if not _on_nav_click(fm, clicked_id):
                if clicked_id == SEARCH_FIELD_ACTION:
                    if fm.edit_mode is None:
                        fm._start_search()
                elif clicked_id.startswith(SEARCH_SCOPE_ACTION_PREFIX):
                    fm._set_search_scope(clicked_id[len(SEARCH_SCOPE_ACTION_PREFIX):])
            fm._after_event()

        return StatusBar(
            segments["left_segments"],
            segments["right_segments"],
            id=f"fm:addr:{index}",
            on_segment_click=on_segment_click,
        )

    if fm.address_style == "finder":
        if unified_toolbar(fm) or hoisted_toolbar(fm):
            return Row()  # the toolbar is in the title-bar row (`unified_toolbar`) or its own full-width row (`hoisted_toolbar`)
        return toolbar_bar(fm, index, folder)

    def on_search_click(clicked_id: str) -> None:
        if clicked_id == SEARCH_FIELD_ACTION and fm.edit_mode is None:
            fm._start_search()
        fm._after_event()

    def on_nav_click(clicked_id: str) -> None:
        _on_nav_click(fm, clicked_id)
        fm._after_event()

    children = [
        StatusBar(
            _nav_segments(fm, index),
            [],
            id=f"fm:addr:{index}:nav",
            on_segment_click=on_nav_click,
            size="content",
        ),
        path_bar(fm, index, folder, size="1fr"),
    ]
    if not fm.native_titlebar_search:
        children.append(
            StatusBar(
                [],
                [_search_field_segment(fm, folder)],
                id=f"fm:addr:{index}:search",
                on_segment_click=on_search_click,
                size="content",
            )
        )
    return Row(*children)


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


def _tasks_gauge_segment(fm) -> dict | None:
    """The progress gauge (#197): `None` while `fm._task_engine` has no
    job running, so `status_leaf` paints nothing extra for the common
    case. Otherwise a single clickable segment naming the oldest still-
    running job and its own `tasks.progress_summary` (percent, and an ETA
    once one is measurable) -- `(+N more)` once a second job is running
    alongside it, rather than trying to cram every job's own line into
    one status row (that's what the Show Tasks overlay this segment
    opens is for)."""
    running = fm._task_engine.running()
    if not running:
        return None
    primary = running[0]
    text = f" {primary.label}: {progress_summary(primary)} "
    if len(running) > 1:
        text = f" {primary.label}: {progress_summary(primary)} (+{len(running) - 1} more) "
    return _segment(fm, text, accent=True, action_id=TASKS_GAUGE_ACTION)


def status_leaf(fm, *, on_segment_click=None) -> dict:
    """The outer column's bottom bar: a live status bar showing the
    current folder, its item count plus the free space on its volume,
    any transient hint, and -- while a background copy/move/duplicate/
    trash job is running (#197) -- a one-row progress gauge, Finder's own
    status-bar shape (`"8 items, 312.4 GB available"`, or `"3 of 8
    selected, ..."` while #48's multi-select highlight covers more than
    one row), not the sidebar-ratio percentage and `"tab N/M"` a bare
    `StatusBar` segment used to carry here as debug noise no end user
    asked for. The gauge is the only segment here that ever carries an
    `action_id` (`_tasks_gauge_segment`'s own `TASKS_GAUGE_ACTION`) -- a
    click opens the Show Tasks overlay, through whichever
    `on_segment_click` the caller gives (`FileManager._on_status_segment_
    click`, wired the same way `address_bar`'s own `on_segment_click`
    is); a caller with nothing running to click (`on_segment_click=None`,
    this function's own default) never needs one."""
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
    # count/free-space text that's always there. The gauge leads it --
    # painted first, left of the message, so a long status message never
    # pushes a running job's own progress off a narrow terminal.
    right = []
    gauge = _tasks_gauge_segment(fm)
    if gauge is not None:
        right.append(gauge)
    if fm.message:
        right.append(_segment(fm, f" {fm.message} "))
    return StatusBar(left, right, id="fm:status", on_segment_click=on_segment_click)


EDIT_HINT_RENAME = "Enter to confirm, Esc to cancel"
EDIT_HINT_FILTER = "Esc to clear the filter"


def edit_field(fm) -> Node:
    """The outer split's bottom pane while the filter/rename box is open: a
    live `quadraui.app.TextField` showing its label and buffer, swapped
    in for the status bar (JDonaghy/quadraui#3090) -- plus, for a rename
    whose last attempt was rejected (`FileManager._commit_edit`'s own
    "stay open on a bad name" branch), a trailing error segment, same
    shape `_goto_field_leaf` already paints its own `edit_error` with.

    `has_focus=True` is a paint hint only here, the same way the raw
    `text_input` leaf this replaced used it -- `FileManager.edit_mode`'s
    own setter pins the engine's *real* keyboard focus to nothing for as
    long as this box is open (`_NO_FOCUS_ID`'s own doc), so a details-
    table click or type-to-jump still can't steal a key out from under
    it; typed characters/Backspace/Enter/Escape all still go through
    `FileManager._handle_edit_key`'s own hand-rolled path as a bare
    top-level `KeyPressed`/`CharTyped`, never through this node's own
    `on_change`/`on_submit`/`on_cancel` (omitted here -- they would only
    ever fire for a field holding real focus, which this one never
    does). `selection` is `(cursor, anchor)` in **byte offsets** into
    `value` (quadraui's own `TextField` doc), not characters, so the
    caret is pinned with `len(text.encode("utf-8"))` -- the same end-of-
    buffer place `cursor_col=len(text)` pinned it on the raw leaf, but
    correct for non-ASCII text too. The label and the buffer stay one
    baked-together `value` (`TextField` takes a single plain string, no
    separate label slot of its own) -- same as the raw leaf's one-line
    `lines` list.

    A plain F2/New Folder rename (`_rename_field is None`, #211's Get
    Info "Name:"/"Extension:" fields already isolate stem vs. extension
    and don't need this) instead paints a selection over just
    `rename_target`'s own stem while the buffer is still exactly the name
    `_start_rename` seeded it with -- Explorer/Finder convention, where a
    real text-editing widget would let the first character typed replace
    the whole selection outright. This box's own edit path
    (`FileManager._handle_edit_key`'s hand-rolled `Backspace`/`CharTyped`)
    never acts on a selection, so there's nothing to visually replace past
    the first keystroke either way: the highlight just drops the moment
    the buffer no longer matches the seeded name, same as any other edit.
    `anchor` pins the selection's start right after the label, `cursor`
    its end at the stem's own last byte -- both in byte offsets, same
    reason the no-selection caret above is."""
    label = "Filter" if fm.edit_mode == "filter" else "Rename"
    prefix = f"{label}: "
    text = f"{prefix}{fm.edit_text}"
    cursor = len(text.encode("utf-8"))
    anchor = None
    target = fm.rename_target
    if fm.edit_mode == "rename" and fm._rename_field is None and target is not None and fm.edit_text == target.name:
        stem, _ = ops._name_stem_suffix(target)
        anchor = len(prefix.encode("utf-8"))
        cursor = anchor + len(stem.encode("utf-8"))
    return TextField(text, id="fm:edit", selection=(cursor, anchor), has_focus=True)


def edit_leaf(fm) -> Node:
    """The bottom pane while the filter/rename box is open: `edit_field`'s
    `TextField` plus a trailing hint (and a rejected rename's error)."""
    field = edit_field(fm)
    # The box sits on the status bar's own row at the bottom of the window,
    # far from the file being renamed, so say what it is and how to leave it:
    # an accent-coloured trailing hint (an editing mode is otherwise easy to
    # mistake for the status line).
    hint = EDIT_HINT_FILTER if fm.edit_mode == "filter" else EDIT_HINT_RENAME
    segments = [_segment(fm, f" {hint} ", accent=True, bold=True)]
    if fm.edit_error:
        segments.append(_segment(fm, f" {fm.edit_error} ", accent=True, bold=True))
    return Row(field, StatusBar([], segments, id="fm:edit:hint", size="content"))
