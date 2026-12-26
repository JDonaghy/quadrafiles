"""Cross-backend file manager: an interactive two-pane browser built from one
set of `quadraui` descriptors that run unchanged on TUI, GTK, macOS, and
Windows -- only the final run call differs per platform.

Layout (the `render` callback returns a *layout tree*):

    column (menu bar, then everything else, then the status bar -- each
            bar a fixed-size `Column` child, not a resizable `Split`
            pane, so neither one costs an extra divider row on the TUI)
    ├─ a menu bar (today: View > Hide/Show Sidebar, Hide/Show Preview)
    ├─ split (resizable divider, draggable)
    │   │           -- dropped, giving its width to the pane below, when
    │   │           the View menu's Hide Sidebar is chosen, or the
    │   │           viewport is too narrow to afford it at all
    │   ├─ first  : the PLACES sidebar -- Finder's Favorites/Locations on
    │   │           macOS, Explorer's Quick access/This PC on Windows,
    │   │           Nautilus's places on Linux -- collapsible sections
    │   └─ second : split (resizable divider, draggable)
    │                ├─ first  : a column -- a tab strip, one per browsing
    │                │           location, present only once there's more
    │                │           than one open tab; the active tab's own
    │                │           address bar (clickable breadcrumbs); a
    │                │           data_table of that folder's contents
    │                └─ second : a split (header over content) -- a
    │                             one-line header naming/sizing the last
    │                             file selected in a details table, over a
    │                             read-only preview of it; Hide Preview/`p`
    │                             hides the whole thing
    └─ a live status bar (current folder, item count, free disk space)

The sidebar is navigation only, like Finder's: picking a place shows it in
the active tab. The tabs browse like Explorer's: each one keeps its own
Back/Forward history, opening a folder navigates *in place*, and the address
bar's breadcrumbs jump to any ancestor. With no PATH argument the app opens on
the home folder; with one (`.` included) it opens there, and the sidebar
highlights the matching place when there is one.

Folders load lazily: a directory is read the first time it is shown, so
browsing an arbitrarily deep filesystem never scans it up front.

The UI is *live*: plain Python attributes hold what changes (the open tabs and
their histories, the split ratios, the selection, a transient status hint),
the event handler mutates them, and `render()` rebuilds the whole layout tree
from them every frame. Neither callback calls back into `QuiApp`.

Interaction (keyboard drives, mouse works too). Arrows act on the pane with
key focus -- the file list (the default), or the sidebar:

  Up / Down    list: move the selected row; sidebar: move to the previous/
               next place and show it
  Right / Left sidebar: Right hands key focus to the list. On the list
               itself, the engine's own real focus on the grid claims both
               for its own column cursor; `Alt+Up`/`Enter` are the
               keyboard way to go up/open a folder instead -- see those
               two rows below
  Tab          switch key focus between the sidebar and the list
  Enter        list: open the selected row -- a folder in place, a file with
               the OS's default app; sidebar: toggle a section, or hand key
               focus to the list
  Backspace, Alt+Left, [   back in the active tab's history
  Alt+Right, ]  forward in the active tab's history
  Alt+Up       list: go up to the parent folder; sidebar: n/a
  Ctrl+T       new tab: the selected folder, else a copy of the current one
  Ctrl+W       close the active tab (the last one stays)
  F5, Ctrl+R   reload the current folder from disk
  Delete       trash every selected row and show one toast whose Undo
               button puts them all back -- straight away on Windows/Linux
               (`SKIP_DELETE_CONFIRM`); macOS still asks first, behind a
               Cancel/Move to Trash confirm dialog, until Undo works there
               too (`UNDO_SUPPORTED`'s own doc)
  Ctrl+Z       Undo: rename, new folder, duplicate, paste, and move to
               trash (same stack the toast's own Undo button uses) each
               push one named step; mac has no programmatic Trash listing
               to restore from yet, so undoing a trash there shows a
               "Can't Undo" dialog instead of a silent no-op
               (`UNDO_SUPPORTED`'s own doc)
  Ctrl+Y       Redo: re-applies whatever Ctrl+Z (or the toast's own Undo
               button) just undid
  Menu, Shift+F10   open a context menu (Open / Reveal / Get Info / Rename /
               Duplicate / Copy / New Folder / Paste once something has
               been Copied / Add to Sidebar or Remove from Sidebar on a
               folder (#163) / Move to Trash) for the selection -- New
               Folder and Paste always act on the folder being browsed,
               never on the selection (see `_request_context_menu`'s doc).
               More than one row selected narrows the menu to the actions
               that still make sense for several at once (#48, no Open/
               Reveal/Rename/New Folder/Paste). Nothing selected opens the
               background menu instead (New Folder / Paste / Sort By ▸ /
               View ▸ / Show Hidden / Get Info, all acting on the folder
               being browsed -- `overlays.background_context_menu_items`'s
               own doc)
  ⌘⇧N / ^⇧N / F7   new folder in the browsed folder, straight into an inline
               rename, like Finder/Explorer/Nautilus
  ⌘D           duplicate every selected row ("name copy", "name copy 2", ...)
  ⌘C / Ctrl+C  copy every selected row to this app's own clipboard
  ⌘V / Ctrl+V  paste everything last copied into the folder being browsed
  ⌘I / Alt+Enter   Get Info for the selection (one file's own details, or
               an aggregate kind/size count for several)
  ⌘F / Ctrl+F  Find: focus the address bar's search field (or click it).
               Typing searches live in a search tab listing every match
               below the browsed folder (or, on macOS, across This Mac via
               Spotlight -- the tab's address bar toggles), with a Where
               column. Enter returns keys to the list, Esc ends the search;
               F5/Ctrl+R re-runs it, Ctrl+W closes it
  /            open the bottom filter box; typing narrows every open
               details table live, Enter closes the box (filter stays
               applied), Esc closes it and clears the filter
  F2           open an inline rename box seeded with the selected row's
               name; Enter commits a real rename on disk, Esc cancels
  F1           open the keyboard-shortcuts help overlay listing every
               command in this table with its own TUI chord
  click a sidebar place    show it in the active tab
  click a section header   collapse/expand that section
  click a details row      select it: load/show it in the preview pane,
                            without opening anything
  Shift-click/Shift+Up/    extend the multi-selection as a contiguous range
    Down a details row     from the last plain click/arrow move (#48)
  Cmd-click (Ctrl-click     toggle one more row into/out of the
    elsewhere) a details    multi-selection, Finder-style (#48)
    row
  double-click a details   open: navigate into that folder in place, or
    row                    open a file with the OS's default app
  click a breadcrumb       jump to that ancestor folder
  click a details header   sort every open details table by that column
                            (marked with ▲/▼ on the active header); click
                            the same header again to reverse it
  drag a details header's  resize that column (every open details table,
    divider                 same as the sort above); the other columns'
                            Flex ratios absorb the difference
  click a tab / its ×      switch to / close that tab
  click the preview header's × close the preview pane (same as the View
                            menu's own Hide Preview)
  right-click a details    select it (collapses the selection down to just
    row                    that row first, unless it's already part of a
                            multi-row selection, which stays the menu's own
                            target, #48) and open its own context menu
                            anchored right at the pointer
  right-click empty grid   open the background menu (New Folder / Paste /
    space                   Sort By ▸ / View ▸ / Show Hidden / Get Info for
                            the folder being browsed) anchored at the
                            pointer, same menu Menu/Shift+F10 show with
                            nothing selected
  right-click a pinned     offer "Remove from Sidebar" (#163) -- a no-op
    sidebar row             on a section header or a platform default place
  Alt+F/E/V/W  open the menu bar's File/Edit/View/Window menu (click
               works too); arrows move within it, Enter activates, Esc
               closes -- every item reuses an existing action (File:
               New Folder/New Tab; Edit: Copy/Paste; View: Hide-or-Show
               Sidebar/Preview, the only way left to toggle the preview
               pane now that the bare `p` key is gone; Window: Close Tab),
               nothing new
  Ctrl+Q       quit the real run loops (⌘Q on a mac-native build, Alt-F4/
               Ctrl+Q closes a win/linux-native window instead -- the
               window manager's own chord, not one this app registers).
               `q` is unbound and Esc never quits: with nothing open, Esc
               just clears the selection -- see `keymap.py`'s own module
               doc and `_on_key`'s "Escape" branch.

A right-click on a details row resolves into the installed quadraui
build's own `DataTable/ContextMenuRequested`
(`_on_row_context_menu_requested`'s own doc): it selects that row and
opens its context menu right at the pointer's own cell, Finder-parity for
right-clicking an item. A right-click that lands on the grid's own empty
space (below/between rows) instead reaches `_dispatch` as a bare
`MouseUp` (no row to resolve, so no `ContextMenuRequested`) and opens the
same "nothing selected" background menu `Menu`/`Shift+F10` do, anchored at
the pointer the same way. SGR mouse reporting carries the right button in
every modern terminal, so this works the same in the TUI as it does
native; without mouse reporting, `Menu`/Shift+F10 still fall back to a
fixed top-left anchor (`_request_context_menu`'s own default). A
right-click on the sidebar tree itself
(`views.sidebar.sidebar_leaf`'s own `on_context_menu`, #163) offers
"Remove from Sidebar" on a pinned favorite row, and nothing on any other
row -- `_on_sidebar_context_menu`'s own doc.

Hot reload: run with `--reload` and the app re-imports its own module whenever
the source file changes, keeping the running session's state (open tabs,
cursor, filters, dragged split ratios) and surviving a broken edit with the
last good code. The wiring -- and exactly what does and doesn't survive -- is
documented on `FileManager.enable_hot_reload`.

The overlay surfaces (`show_overlay`'s `"message_dialog"` / `"context_menu"` /
`"toast"` / `"tooltip"` kinds), the platform service `send_notification`, the
OS actions (`open_path` / `reveal_in_file_manager` / `move_to_trash` /
`restore_from_trash`), and the native-chrome calls (`set_title` /
`set_document_edited` / `set_represented_filename` / `set_cursor` -- C13, see
that section's own doc) are never called on `QuiApp` itself from `_handle`/
`_render`: `QuiApp` holds its one mutable borrow for the whole dispatch into
either callback and rejects a reentrant call. They go through the
deferred-action handle `QuiApp.actions()` returns instead -- obtained once in
`__init__`, before any run loop starts, and called straight from the handler,
which validates the arguments on the spot and queues the action. Every event
pump -- `QuiApp.step`, `run_tui`'s loop, and `run_native`'s GTK/AppKit/Win32
loops -- drains that queue right after the dispatch that filled it, so the
dialog, menu, toast, tooltip, notification or OS call lands on every backend
without any Python code needing to run between events.

    python quadraui-py/examples/file_manager.py [PATH]            # headless demo
    python quadraui-py/examples/file_manager.py [PATH] --tui      # real terminal
    python quadraui-py/examples/file_manager.py [PATH] --native   # OS window
    python quadraui-py/examples/file_manager.py [PATH] --dump     # descriptor dump
"""

from __future__ import annotations

import math
import mimetypes
import os

# Unused directly in this module's own code -- kept because
# `tests/test_color_tags.py` patches `app.subprocess.run` to fake out
# `tags.py`'s own `_MacTagReader`, which does its own `import subprocess`;
# both names are bindings onto the one cached `sys.modules["subprocess"]`,
# so the patch only reaches `_MacTagReader` by way of this attribute.
import subprocess
import sys
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable

from quadraui import QuadrauiError, QuiApp
from quadraui.app import App, Column, Row, Split, Text

# Unused directly in this module's own code since hot reload moved onto
# `self.app` (`quadraui.app.App` claims the wake itself -- `_handle`'s own
# doc) -- re-exported so `from quadrafiles.app import HOT_RELOAD_WAKE`
# (tests driving the watcher thread's wake directly) keeps working.
from quadraui.app.hot_reload import HOT_RELOAD_WAKE

from . import __version__

# The framework-free leaves this module re-exports for backward compat --
# `fmt.py` (display formatting), `fs.py` (the lazily-scanned model + fs-watch),
# `search.py` (the search worker), `places.py` (per-OS sidebar places),
# `favorites.py` (user-pinned sidebar places, #163), `tags.py` (macOS color
# tags), `preview_content.py` (folder/archive/syntax-highlighted preview
# content + the Kind/Size/Created/Modified metadata block, #84). `icons.py`
# (real OS file icons/thumbnails, #94) is the one exception that does
# import `quadraui` symbols of its own (`icon_for_path`/
# `thumbnail_for_path`/`QuadrauiError`, module-level calls, no live `qui`
# handle needed). None of the other seven modules imports `quadraui`
# directly; every name below is imported here purely so `from
# quadrafiles.app import ...` and `enable_hot_reload`'s module-`__dict__`
# snapshot keep working unchanged.
from .fmt import (
    human_folder_size,
    human_kind,
    human_mtime,
    human_size,
)
from .fs import (
    FS_WATCH_WAKE,
    Node,
    _FolderSnapshot,
    _VisibleFolderWatch,
    _copy_entry_to,
    _expanded_descendants,
    _folder_signature,
    _invalid_rename_name,
    _is_under,
    _natural_key,
    _renaming_to_hidden,
    _reparent_paths,
    _safe_mtime,
    _safe_size,
    _sort_key,
    _unique_sibling_name,
    build_root,
    ensure_loaded,
    load_children,
)
from .icons import (
    os_icons_enabled,
    IconCache,
    IconService,
    _BackendIconService,
    image_wire_for,
    is_raster_image,
)
from .model import _DEEPEST_COLUMN_DEPTH, Model
from .places import (
    Place,
    PlaceSection,
    VirtualPlace,
    _existing,
    _linux_sections,
    _mac_sections,
    _mac_volumes,
    _windows_sections,
    default_sections,
    drop_unsupported_virtual_places,
)
from .favorites import (
    add_favorite,
    is_favorite,
    load_favorites,
    merge_favorites,
    remove_favorite,
)
from .favorites import favorites_path as default_favorites_path
from .settings import (
    COLUMN_IDS,
    FolderView,
    Settings,
    load_settings,
    resolved_column_order,
    resolved_hidden_columns,
    save_settings,
)
from .settings import settings_path as default_settings_path
from .search import (
    SEARCH_FIELD_ACTION,
    SEARCH_RESULT_CAP,
    SEARCH_SCOPE_ACTION_PREFIX,
    SEARCH_SCOPE_FOLDER,
    SEARCH_SCOPE_MAC,
    SEARCH_WAKE,
    SearchState,
    VirtualListing,
    _mdfind,
    _mdfind_recents,
    _mdfind_tag,
    _result_node,
    _search_of,
    _search_worker,
    _virtual_listing_worker,
    _virtual_of,
    _virtual_preserves_order,
    _walk_matches,
    _where_text,
    default_recents_query,
    default_spotlight,
    default_tag_query,
)
from .tags import (
    TAG_COLOR_NAMES,
    TAG_COLORS,
    TAG_READER,
    TagColor,
    TagReader,
    _darwin_getxattr,
    _mac_user_tags,
    _tag_dot_span,
    _MacTagReader,
    _NullTagReader,
    _TAG_COLOR_LABEL_INDEX,
    _TAG_DOT_GLYPH,
    _TAG_RGB,
    _KMD_USER_TAGS_XATTR,
    _XATTR_BIN,
)
from .preview_content import (
    FOLDER_PREVIEW_MAX_CHILDREN,
    PYGMENTS_AVAILABLE,
    archive_entry_lines,
    archive_entry_names,
    archive_kind,
    folder_summary_lines,
    highlighted_lines,
    image_dimensions,
    metadata_lines,
    supports_truecolor,
)

# `ops.py` (file actions), `theme.py` (system theme + Nerd Font detection)
# and `native_chrome.py` (window title/dirty-dot/tray) are not framework-free
# like the four modules above -- their mixin classes reach `self.actions`/
# `self.app` -- but are re-exported the same way, for the same reason: tests
# and `enable_hot_reload`'s module-`__dict__` snapshot keep importing their
# names from here unchanged. `FileManager`'s own class statement, below,
# lists their mixins as base classes.
from . import ops
from .ops import (
    DELETE_VERB,
    REPLACE_WAKE,
    SKIP_DELETE_CONFIRM,
    TERMINAL_REFRESH_WAKE,
    TRASH_NOUN,
    UNDO_SUPPORTED,
    UndoEntry,
    _OpsMixin,
    _PendingConflict,
    _PendingError,
)

# `_request_delete`/`_request_delete_many` read `ops.SKIP_DELETE_CONFIRM`/
# `.DELETE_VERB`/`.TRASH_NOUN` off this module object, not the bare names
# imported just above (those exist only so `quadrafiles.app` keeps re-
# exporting them, `ops.py`'s own doc on why -- tests import `UNDO_SUPPORTED`
# that way already). `from .ops import X` binds a *copy* of `X` into this
# module's own namespace at import time; a test's `monkeypatch.setattr(ops,
# "SKIP_DELETE_CONFIRM", False)` (simulating the still-confirming, real-
# macOS host) only ever reaches that live attribute on `ops` itself, same
# as it already does for the handful of `_OpsMixin` methods that read
# `UNDO_SUPPORTED` this same bare-name way from inside `ops.py`.
from .tasks import TASK_WAKE, Task, TaskEngine

ICON_WAKE = "quadrafiles.icons"  # resolve the next few queued OS icons on the UI thread
_ICON_BATCH = 4  # icons/thumbnails fetched per ICON_WAKE
from .theme import (
    LEGACY_NERD_FONTS_ENV,
    NERD_FONTS_ENV,
    _MUTED_DARK_FG,
    _STATUS_DARK_ACCENT,
    _STATUS_DARK_BG,
    _STATUS_DARK_FG,
    _STATUS_LIGHT_ACCENT,
    _STATUS_LIGHT_BG,
    _STATUS_LIGHT_FG,
    _ThemeMixin,
    _muted_fg_color,
    _status_colors,
    _styled_text,
    _theme_overrides,
    detect_nerd_fonts,
)
from .native_chrome import (
    TRAY_MENU_OPEN_HOME_ID,
    TRAY_MENU_QUIT_ID,
    _gtk_tray_watcher_reachable,
    _NativeChromeMixin,
    _tray_icon_png,
    _tray_menu_items,
    _window_title,
)
from . import keymap
from .keymap import _NATIVE_BACKEND

# The render-side counterpart to the six re-exports above: `views/chrome.py`
# (menu bar, address bar, tab bar, status bar), `views/details.py` (the
# details `data_table` + its preview) and `views/overlays.py` (context-menu/
# tooltip payloads) hold the descriptor builders `_render`/`_handle` used to
# build inline -- moved out unchanged, not rewritten, same "tests and
# `enable_hot_reload`'s module-`__dict__` snapshot keep importing their names
# from here unchanged" story the six modules above already have. `chrome`/
# `details`/`overlays` themselves are used by `_render`/`_handle`/
# `_request_context_menu`/`_open_tag_picker`/`_hover_anchor_and_payload`
# below; the explicit names are the backward-compat re-export.
from .views import chrome, columns, details, gallery, info, inspector, overlays, preview, sidebar
from .views.chrome import (
    CRUMB_ACTION_PREFIX,
    MENU_BAR_ID,
    MENU_EDIT_COPY_AS_PATHNAME_ID,
    MENU_EDIT_COPY_ID,
    MENU_EDIT_ID,
    MENU_EDIT_PASTE_ID,
    MENU_EDIT_REDO_ID,
    MENU_EDIT_UNDO_ID,
    MENU_FILE_CLOSE_TAB_ID,
    MENU_FILE_DUPLICATE_ID,
    MENU_FILE_FIND_ID,
    MENU_FILE_GET_INFO_ID,
    MENU_FILE_ID,
    MENU_FILE_NEW_FOLDER_ID,
    MENU_FILE_NEW_TAB_ID,
    MENU_FILE_OPEN_ID,
    MENU_FILE_RENAME_ID,
    MENU_FILE_TRASH_ID,
    MENU_GO_BACK_ID,
    MENU_GO_DESKTOP_ID,
    MENU_GO_DOCUMENTS_ID,
    MENU_GO_DOWNLOADS_ID,
    MENU_GO_ENCLOSING_FOLDER_ID,
    MENU_GO_FORWARD_ID,
    MENU_GO_GOTO_FOLDER_ID,
    MENU_GO_HOME_ID,
    MENU_GO_ID,
    MENU_HELP_ABOUT_ID,
    MENU_HELP_ID,
    MENU_HELP_SHORTCUTS_ID,
    MENU_VIEW_COLUMN_MOVE_LEFT_ID,
    MENU_VIEW_COLUMN_MOVE_RIGHT_ID,
    MENU_VIEW_COLUMNS_ID,
    MENU_VIEW_EXTENSIONS_ID,
    MENU_VIEW_GALLERY_ID,
    MENU_VIEW_HIDDEN_ID,
    MENU_VIEW_ICONS_ID,
    MENU_VIEW_ID,
    MENU_VIEW_LIST_ID,
    MENU_VIEW_PREVIEW_ID,
    MENU_VIEW_SHOW_VIEW_OPTIONS_ID,
    MENU_VIEW_SIDEBAR_ID,
    MENU_WINDOW_ID,
    MENU_WINDOW_NEXT_TAB_ID,
    MENU_WINDOW_PREV_TAB_ID,
    TAB_BAR_ID,
    TASKS_GAUGE_ACTION,
    _as_title_bar_content,
    _menu_bar,
)
from .views.details import (
    PREVIEW_HEADER_CLOSE_ACTION,
    PREVIEW_MAX_BYTES,
    _CODE_EXTS,
    _CODICON_CODE_GLYPH,
    _CODICON_FILE_GLYPH,
    _CODICON_FOLDER_GLYPH,
    _CODICON_JSON_GLYPH,
    _CODICON_MD_GLYPH,
    _CODICON_MEDIA_GLYPH,
    _CODICON_PDF_GLYPH,
    _CODICON_ZIP_GLYPH,
    _PANE_GAP_PX,
    _PANE_PADDING_PX,
    _codicon_glyph,
    _ellipsize,
    _filter_children,
    _fixed_size_px,
    _folders_first,
    _grid_pane_width_cells,
    _modified_column_width_cells,
    _preview_header_parts,
    _quantise_cols,
    _resolved_column_ids,
    _row_list,
    _row_list_key,
    _sort_children,
    details_table,
    preview_leaf,
    preview_lines,
    typeahead_match,
    unreadable_leaf,
)
from .views.overlays import context_menu_items, tag_menu_items, tooltip_payload
from .views.sidebar import SIDEBAR_TREE_ID, _TREE_BORDER_INSET, sidebar_fits, sidebar_leaf, sidebar_rows

# `fm:split`'s own inset, horizontal only: `_PANE_PADDING_PX` on the left/
# right edges (the tree's own border wants a column of daylight before it,
# `test_body_padding_shifts_the_trees_own_border_right_on_tui`'s own doc),
# `0.0` top/bottom: a flat `_PANE_PADDING_PX` on every edge costs a blank
# row above and below the whole body on the TUI, and there is no divider
# or border edge there that needs daylight from the menu bar/status bar
# sitting right above/below it.
# The sidebar never gets narrower than this many columns (see `ratio`): wide
# enough for "Macintosh HD" plus its icon and the tree's own border/padding.
MIN_SIDEBAR_CELLS = 22.0
_BODY_PADDING = {"x": _PANE_PADDING_PX, "y": 0.0}

# --- chrome: global keybindings -----------------------------------------------
#
# `register_accelerator` is, like `line_height`/`chrome_line_height` in
# `FileManager.__init__`, only reachable from top-level code: it needs the
# same exclusive borrow on `QuiApp` that `_handle`/`_render` already hold
# for the whole dispatch that would invoke it, so calling it from inside
# one raises the same "already borrowed" error the module doc's reentrancy
# note describes for the overlay/OS calls -- and it is not on the
# `QuiApp.actions()` handle that works around that for those. Called once,
# from `__init__`, before `run_tui`/`run_native` ever takes over: it both
# "takes effect immediately on this app's own live backend" and is
# separately replayed onto whichever real backend a later `run_tui`/
# `run_native` call constructs, so one call here covers every backend.
# `set_theme`'s own version of this same story is `theme.py`'s doc.
#
# The one command table every chord in this app comes from is `keymap.py`
# (`keymap.COMMANDS`), not a list here -- see that module's own doc for the
# three contexts (`keymap.MAC`/`WIN_LINUX`/`TUI`), the universal `KeyBinding`
# variants, and why registration stays lenient (every `Accel` registered
# regardless of context, same as this app always has). Only non-printable/
# chorded bindings are ever registered here, for the reason `keymap.py`'s
# own `Command.tui` doc spells out: a single printable letter (`t`/`w`/`r`
# used to be commands; `q` used to quit) stays a plain, Python-dispatched
# key instead, since claiming one globally would steal it from the edit
# box unconditionally, breaking typing that very letter into a rename/
# filter query. `_handle` still ignores every accelerator below while
# `edit_mode` is set, same as it already ignores the equivalent plain keys
# there.


# --- chrome: hover tooltips ---------------------------------------------------
#
# A real pointer-hover tooltip on the tree and the details table, with a
# delay before it appears and an automatic dismiss both on pointer-leave and
# after it has sat idle a while -- VS Code's own hover card contract.
# `InteractionEngine::handle` hit-tests every `MouseMoved` against the
# painted layout and synthesizes a `MouseEntered`/`MouseLeft` pair around a
# change, each carrying the hit widget's own id and a `"hit"` detail; see
# `quadraui-binding-core/src/engine.rs`'s own doc on that synthesis.
#
# Dead code against the installed quadraui build, currently: `Tree` and
# `DataTable` becoming widget-contract (`Primitive` + `Interactive`)
# widgets moved their own sub-region hit-testing inside each widget's own
# `handle()` (`HitDetail::WidgetBody`'s own doc -- "the widget resolves its
# own sub-regions ... which `InteractionEngine::handle` routes the event
# to"), so this binding's `"hit"` detail for either one now always reports
# the generic `"widget_body"`, never the row-carrying `"tree_row"`/
# `"data_table_row"` `_hover_target_for` needs. There is no event or query
# this binding exposes that would recover which row the pointer is over
# instead, so `_hover_target_for` never resolves a target against either
# widget and no row/place tooltip ever shows; see
# `tests/test_tooltips.py`'s own module doc.
#
# Neither `Action.tooltip`/`spec.tooltip` nor the host's own
# `BindingHost::drive_hover_tooltip` cover any of that: the host only ever
# resolves hover text off a single static `button` slot or a `Button` leaf
# (quadraui#2217), and this app has neither -- so the app drives its own
# tooltip, the same `self.actions.show_overlay("tooltip", ...)`/
# `dismiss_overlay("tooltip")` contract
# `quadraui-py/tests/test_tooltips.py`'s
# `test_handler_shows_and_hides_its_own_tooltip_via_actions` exercises for a
# bare `Button` with no `tooltip` of its own. Not `QuiApp.show_overlay`/
# `dismiss_overlay` directly -- either raises "already borrowed" called from
# inside a handler, see the module doc -- and not a deferred `dismiss_overlay`
# queued eagerly either: the delay before showing, and the window before
# auto-dismissing, both need to survive past the one dispatch that queues
# them, which only `QuiAppWaker.post_after` (obtained once, up front, as
# `self.waker` -- the same "obtained once" story `self.actions` already
# has) can arrange:
#
#   * `_on_hover_entered` resolves the hit into a `_hover` target (one of
#     "tree"/"details", keyed by row) and arms
#     `self.waker.post_after(delay_ms, ...)` carrying a generation token
#     (`_hover_gen`) -- `tooltip_delay_ms` off `QuiApp.style()`, VS Code's
#     own 500ms if that key is ever absent.
#   * `_on_hover_left`, or a later `_on_hover_entered` for a different
#     target, bumps `_hover_gen` and calls
#     `self.actions.dismiss_overlay("tooltip")` right away -- bumping the
#     token is what stops a stale timer, already in flight for whatever was
#     hovered before, from showing a tooltip for a target the pointer has
#     since left.
#   * When a timer fires, it arrives back on `_handle` as a `{"User":
#     {"fm_tooltip": ..., "gen": ...}}` event (`QuiAppWaker.post_after`'s
#     own delivery contract) -- `_on_hover_timer` only acts if `gen` still
#     matches `_hover_gen`, i.e. nothing has re-armed or cancelled it
#     since. A matching "show" calls `self.actions.show_overlay("tooltip",
#     ...)` from `_hover_anchor_and_payload`, sets `_tooltip_visible`, and
#     arms a second `post_after` for the auto-dismiss window
#     (`_TOOLTIP_AUTO_DISMISS_MS`, VS Code-like -- about 5s of no
#     movement); `_on_hover_moved` re-arms that same window (bumping
#     `_hover_gen` again so the stale one is a no-op) each time the pointer
#     moves while `_tooltip_visible`, so holding the pointer inside the same
#     row and wiggling it does not dismiss on the original schedule. A
#     matching "hide" is that window elapsing with nothing having re-armed
#     it, and just calls `self.actions.dismiss_overlay("tooltip")`.
#
# The keyboard cursor (`_move`) and a details-table row click/activation no
# longer show a tooltip at all -- only a real pointer hover does, so the
# tooltip never follows the keyboard the way the old pseudo-hover did.
#
# `QuiAppWaker.post_after` reaches whichever backend `QuiApp`'s own current
# waker points at. `run_native` swaps that waker onto the live GTK/AppKit/
# Win32 backend before handing control to its event loop (see
# `QuiApp.current_waker`'s own doc, `quadraui-py/src/lib.rs`; that swap is
# quadraui#2278's own doing), so a post made while a native window is open
# is delivered to that window the same way it is on the TUI/headless
# backends. `hover_tooltips_enabled` stays `True` on every backend,
# including native -- no caller in this app flips it off before
# `run_tui`/`run_native`.
#
# `anchor` is a `(x, y, width, height)` rect in this app's own cell grid --
# the same units `line_height`/`chrome_line_height`/`viewport` already
# measure for `_tree_capacity`. The tree row case is exact (this app owns
# the tree's own `scroll` offset); the details row case is now exact too,
# anchored off the actual pointer position carried on the `MouseMoved` that
# the engine always dispatches right after a `MouseEntered`
# (`_on_hover_moved` records it) -- this app still has no way to learn a
# `DataTable`'s own backend-owned scroll offset, but it no longer needs to,
# since the pointer's own screen position already says where the row is.
# `Tooltip::layout` clamps/flips the result to stay inside the viewport
# regardless, so an off-by-a-cell anchor never overflows or crashes.

_DEFAULT_TOOLTIP_DELAY_MS = 500  # VS Code's own hover-card delay; used if `Style.tooltip_delay_ms` is unset
# Upstream has a matching `Style.tooltip_auto_dismiss_ms` token
# (`quadraui/src/style.rs`) for exactly this knob, but it defaults to `0`
# (disabled) -- hardcoding VS Code's own ~5s here, rather than reading that
# token, is the right call for what this app asks for (an always-on
# auto-dismiss), not an oversight of the token's existence.
_TOOLTIP_AUTO_DISMISS_MS = 5000
_TOOLTIP_SHOW = "show"
_TOOLTIP_HIDE = "hide"

# Settings persistence (#83): a rapid run of changes (dragging a split
# divider, repeated sort-column clicks) coalesces into one disk write
# instead of one per change -- `FileManager._mark_settings_dirty` only
# actually writes once this many seconds have passed since the last write,
# same `time.monotonic()`-gap check the type-ahead buffer above uses rather
# than a `self.waker.post_after` timer, since nothing has to *fire* on its
# own: `_request_quit` always flushes whatever is still pending before the
# run loop unwinds, so a change made right before quitting is never lost
# waiting on this gap.
_SETTINGS_SAVE_DEBOUNCE_S = 0.5

# Type-to-select (#73): a gap longer than this between two typed characters
# starts a fresh buffer instead of extending the last one -- Finder/
# Explorer's own "about a second" type-ahead window. Checked against
# `time.monotonic()` on the next keystroke, not armed as a
# `self.waker.post_after` timer the way the hover tooltip's delay is: there
# is nothing to *show* when this expires, only a "was the last keystroke
# still recent" question the next keystroke (if one ever comes) needs
# answered -- see `_type_select`'s own doc.
_TYPEAHEAD_TIMEOUT_S = 1.0


# --- native chrome: divider-drag cursor --------------------------------------
#
# C13: the pointer cursor swaps to a resize glyph during a divider drag,
# restored once the drag ends -- `_dispatch`'s own cursor calls, below. The
# window title, dirty-dot/proxy icon and tray are `native_chrome.py`'s own
# (that module's doc has the shared reentrancy/gating story this one call
# shares with those): `set_cursor` -- always safe. `Backend::set_cursor`
# returns whether the glyph was actually applied rather than raising
# (`False`, never an error, on a backend with no native pointer concept),
# so a divider drag calls it unconditionally, and the drag-ends-here reset
# (any event other than another divider drag, while `self._dragging` is
# set -- typically `MouseUp`) calls it back to `"default"` the same way.


# --- the live QuiApp ---------------------------------------------------------
#
# event -> handler mutates plain Python attributes -> the runner repaints ->
# `render()` reads them and returns the whole frame's layout tree.

# `_focus_grid`'s own "nothing focused" sink: never a real widget id this
# app renders, so `QuiApp.set_focus`/`QuiAppActions.set_focus` land on no
# tab stop at all and the engine corrects back to no real focus by the
# next render's own resync -- "the same outcome a click on a since-removed
# widget has" (that method's own doc). Used while `edit_mode` is open: the
# filter/rename/search box (`fm:edit`) bakes its own label text straight
# into the one editable line `chrome.edit_leaf` paints (no separate label
# field), so giving *it* real focus would hand the engine's own
# `TextField` editing the whole "Filter: "/"Rename: "-prefixed string,
# not just the part after the label. With nothing focused at all instead,
# every key -- typed characters included -- arrives as a plain
# `KeyPressed` no widget's own `Interactive::handle` claims first, same as
# a keyboard-only session has always seen while editing (`_handle_edit_key`
# is what actually applies each one to `edit_text`).
_NO_FOCUS_ID = "fm:no-focus"

# The id prefixes `FileManager._grid_widget_id` ever hands out (list/
# icons, #49) -- every `str.startswith` check against "is this widget one
# of the active tab's own grids" (`_dispatch`'s `FocusChanged`/`MouseUp`
# branches) matches against this tuple instead of hard-coding one prefix,
# so it stays correct for whichever of the two actually painted.
_GRID_WIDGET_ID_PREFIXES = ("fm:grid:", "fm:icongrid:")

UP_KEY = {"Named": "Up"}
DOWN_KEY = {"Named": "Down"}
LEFT_KEY = {"Named": "Left"}
RIGHT_KEY = {"Named": "Right"}
HOME_KEY = {"Named": "Home"}
END_KEY = {"Named": "End"}
PAGE_UP_KEY = {"Named": "PageUp"}
PAGE_DOWN_KEY = {"Named": "PageDown"}
ENTER_KEY = {"Named": "Enter"}
DELETE_KEY = {"Named": "Delete"}
MENU_KEY = {"Named": "Menu"}  # the dedicated "open context menu" key


def _key_name(key) -> str | None:
    """Canonical name of a raw key. A plain `KeyPressed` carries a tagged dict
    (`{"Named": "Down"}` / `{"Named": {"F": 2}}` / `{"Char": "o"}`); a
    focus-scoped leaf event carries the already-stringified name (`"Down"` /
    `"o"`). Both collapse to the name -- a function key becomes `"F2"`."""
    if isinstance(key, str):
        return key
    if isinstance(key, dict):
        named = key.get("Named")
        if isinstance(named, dict) and "F" in named:
            return f"F{named['F']}"
        if isinstance(named, str):
            return named
        return key.get("Char")
    return None


def _event_key(event: dict) -> str | None:
    """The canonical key name from a key event in any shape the backends
    deliver: a plain `KeyPressed`, or a focus-scoped `{"Tree"/"List"/"TabBar":
    [id, {"KeyPressed": ...}]}` (the focus manager rewrites a focused leaf's
    keys into its own variant, with the key already stringified). Returns None
    for a non-key event."""
    pressed = event.get("KeyPressed")
    if isinstance(pressed, dict):
        return _key_name(pressed.get("key"))
    for wrap in ("Tree", "List", "TabBar"):
        payload = event.get(wrap)
        if isinstance(payload, (list, tuple)) and len(payload) == 2 and isinstance(payload[1], dict):
            inner = payload[1].get("KeyPressed")
            if isinstance(inner, dict):
                return _key_name(inner.get("key"))
            return None
    return None


def _set_fixed_size(leaf, px: int) -> None:
    """Stamps a `Column` child's `size={"Fixed": px}` sibling key onto
    `leaf` -- `_render`'s own menu bar (`_menu_bar`'s `MenuBar`) and
    bottom bar (`chrome.status_leaf`'s `StatusBar`/`chrome.edit_leaf`'s
    `TextField`), every one a typed `Node` whose own `layout` dict
    `quadraui.app.runtime._walk` merges onto its built wire dict as
    sibling keys. `px` must already be in the nominal wire-pixel unit
    `_fixed_size_px` converts a row-equivalent into -- see that
    function's own doc for why a bare row count doesn't work here the
    way it does for a `Split`'s `ratio`/`first_min`."""
    leaf.layout["size"] = {"Fixed": px}


class FileManager(_OpsMixin, _ThemeMixin, _NativeChromeMixin):
    """Holds the lazily-scanned model and the live UI state the `render` and
    handler callbacks share. Build one, then call `run_*` for a real backend or
    drive it headlessly with `step`, the push-and-dispatch pair the run loops
    perform per event.

    `_OpsMixin` (`ops.py`), `_ThemeMixin` (`theme.py`) and `_NativeChromeMixin`
    (`native_chrome.py`) are the only base classes -- each is a plain mixin of
    methods that reach `self`, split out of this class into its own module
    (view builders and the keymap/dispatch stay here)."""

    def __init__(
        self,
        root_path: Path | None = None,
        width: int = 100,
        height: int = 30,
        *,
        sections: list[PlaceSection] | None = None,
        tag_reader: TagReader | None = None,
        spotlight: Callable[[str], Iterable[str]] | None | object = ...,
        recents_query: Callable[[], Iterable[str]] | None | object = ...,
        tag_query: Callable[[str], Iterable[str]] | None | object = ...,
        favorites_path: Path | None = None,
        settings_path: Path | None = None,
    ):
        """Open on `root_path` (default: #83's restored tabs, if any were
        persisted and still exist, else the home folder, as Finder and
        Explorer do -- see `_restore_tabs`). `sections` overrides the host
        OS's own sidebar places (`default_sections`) -- tests pass a fixed
        set. `tag_reader`
        overrides `TAG_READER` (#54) -- a test passes its own stub, since
        there is no real Finder xattr to read on the box the suite runs
        on; a real run never passes one, picking up the host's own
        capability (`_MacTagReader` on macOS, `_NullTagReader` elsewhere).
        `spotlight` (#56) is the "This Mac" search runner, `query -> paths`:
        left out, the host's own (`default_spotlight`, `mdfind` on macOS);
        `None` offers no This Mac scope; a test passes a stub.
        `recents_query`/`tag_query` (#164) are the sidebar's Recents/tag
        virtual-listing runners, `() -> paths`/`tag -> paths`: left out, the
        host's own (`default_recents_query`/`default_tag_query`, `mdfind` on
        macOS); `None` hides the matching sidebar row/section entirely
        (`drop_unsupported_virtual_places`); a test passes a stub, the same
        seam `spotlight` already is for a real text search. `favorites_path`
        (#163) overrides where the pinned-sidebar-favorites config file
        lives (`favorites.favorites_path`) -- a test points it at a tmp
        file instead of the real `~/.config/quadrafiles/favorites.json`,
        same seam `places._proc_mounts`'s own `mounts_path` parameter is
        for. `settings_path` (#83) is this same seam for the persisted
        tabs/sort/view/layout settings file (`settings.settings_path`) --
        a test points it at a tmp file so a run of this suite never reads
        or writes this machine's own real settings."""
        self._spotlight = default_spotlight() if spotlight is ... else spotlight
        self._recents_query = default_recents_query() if recents_query is ... else recents_query
        self._tag_query = default_tag_query() if tag_query is ... else tag_query
        self._favorites_path = favorites_path if favorites_path is not None else default_favorites_path()
        self._tag_reader: TagReader = TAG_READER if tag_reader is None else tag_reader
        # Hides the whole tag-color picker (Get Info's buttons, the context
        # menu's "Tags" submenu) whenever the active reader can't actually
        # persist a tag -- the default `_NullTagReader` on Windows/Linux, or
        # a test's own stub standing in for one. Does *not* gate the grid's
        # own colored dot (`_tag_color_for` below): a `_NullTagReader` just
        # never has a color to report, so the dot already stays off with no
        # extra check needed there. Also gates the sidebar's own "Tags"
        # section (#164, `_refresh_favorites`/`drop_unsupported_virtual_places`
        # below), for the same "no real tag storage, no tag UI at all" reason.
        self._tags_supported = not isinstance(self._tag_reader, _NullTagReader)
        # `self.sections` is `_raw_sections` (the host OS's own places, or a
        # test's fixed set) with `self._favorite_paths` merged into the
        # first section and any unsupported `VirtualPlace` row dropped --
        # rebuilt by `_refresh_favorites` on every pin/unpin, so
        # `_raw_sections` is kept around rather than reconstructed from
        # `self.sections` itself (which already has old favorites merged
        # in, and re-deriving "the part that wasn't a favorite" back out of
        # it would need its own bookkeeping for no benefit).
        self._raw_sections = default_sections() if sections is None else sections
        self._favorite_paths = load_favorites(self._favorites_path)
        self._refresh_favorites()
        self._tag_cache: dict[Path, str | None] = {}  # path -> last-read tag color, see `_tag_color_for`
        self._roots: dict[str, Node] = {}  # filesystem anchor -> its model root (see `_node_for`)
        # #83: loaded before any `_node_for` call below, so a restored
        # `show_hidden` is already in effect for the very first listing
        # each restored (or freshly opened) tab reads -- `_node_for`'s own
        # doc on why it falls back to `self._settings.show_hidden` rather
        # than `self.model.show_hidden` the one time it is called before
        # `self.model` exists to hold that flag at all. Never written back
        # out directly: every field on it is kept in sync with the live
        # state it mirrors by `_sync_settings_snapshot`, called from
        # `_mark_settings_dirty` on every change that should outlive this
        # session, and only ever read back from disk here, at startup.
        self._settings_path = settings_path if settings_path is not None else default_settings_path()
        restored_settings, settings_error = load_settings(self._settings_path)
        self._settings: Settings = restored_settings
        self._settings_dirty = False
        self._settings_last_save = 0.0
        # `root_path is None` is this app's own "no PATH argument" --
        # restore #83's persisted tabs only then; an explicit PATH always
        # wins, Explorer/Finder's own "a path on the command line beats
        # whatever was open last time" convention. Each restored tab still
        # gets its own folder's remembered sort/view below (`folders`
        # isn't gated on `root_path` -- a folder opened by an explicit
        # PATH argument still gets its own remembered view if it has one).
        open_nodes = self._restore_tabs() if root_path is None else []
        if open_nodes:
            active_tab = min(max(self._settings.active_tab, 0), len(open_nodes) - 1)
        else:
            open_nodes = [self._node_for(root_path or Path.home())]
            active_tab = 0
        self.root = open_nodes[0]  # the start folder -- `tests/test_hot_reload.py`'s own single-tab shorthand
        view_modes = [
            self._settings.folders.get(str(node.path), FolderView()).view_mode for node in open_nodes
        ]
        active_view = self._settings.folders.get(str(open_nodes[active_tab].path))
        self.height = height
        # Everything `render`/`_handle` push back and forth every frame --
        # tabs (with their own Back/Forward history), selection/focus,
        # layout ratios, filter/sort/rename, clipboard, hover -- lives on
        # one `Model` (`model.py`), not as loose attributes here. Properties
        # below (grouped the same way `Model`'s own fields are) forward
        # `self.<name>` reads/writes onto it, so the rest of this class and
        # `ops.py` keep spelling them the same way they always did.
        self.model = Model(
            open=open_nodes,
            back=[[] for _ in open_nodes],
            forward=[[] for _ in open_nodes],
            active_tab=active_tab,
            view_modes=view_modes,
            tab_column_overrides=[{} for _ in open_nodes],
            sort_col=active_view.sort_col if active_view else 0,
            sort_reverse=active_view.sort_reverse if active_view else False,
            sort_user_set=active_view.sort_user_set if active_view else False,
            ratio=self._settings.ratio,
            preview_ratio=self._settings.preview_ratio,
            preview_visible=self._settings.preview_visible,
            gallery_inspector_visible=self._settings.gallery_inspector_visible,
            show_path_bar=self._settings.show_path_bar,
            address_style=self._settings.address_style,
            show_hidden=self._settings.show_hidden,
            show_extensions=self._settings.show_extensions,
        )
        # Every restored (or freshly opened) tab's own load was already
        # attempted above; surfacing a failure right away (rather than
        # leaving the list looking like an ordinary empty folder with no
        # explanation -- e.g. macOS blocking a sandboxed terminal's access
        # to `~/Documents`) needs `self.message`, which needs `self.model`
        # to exist -- deferred from the loop above to right here. A
        # corrupt settings file (`settings_error`) is the rarer case, so a
        # real load error on top of it still wins the one status line
        # either can show.
        for node in open_nodes:
            self._report_load_error(node)
        if settings_error and not self.message:
            self.message = settings_error

        # Which node(s) the currently open confirm dialog / context menu is
        # for, so the `MessageDialogResolved` / `ContextMenuItemActivated`
        # event that closes it knows what to act on. A plain `Node` for a
        # single target, a `list[Node]` once #48's multi-selection is the
        # target (`_request_delete_many`/`_request_context_menu`'s own
        # multi-row branch). `_menu_target` is also a bare `Path` (#163) for
        # a pinned sidebar row's own "Remove from Sidebar" -- there is no
        # `Node` for a sidebar place to begin with, only the folder path
        # `_on_menu_item`'s `add_to_sidebar`/`remove_from_sidebar` handling
        # needs.
        self._delete_target: Node | list[Node] | None = None
        self._menu_target: Node | list[Node] | Path | None = None
        # Which kind of session this is, for `ops._OpsMixin._open_selected_
        # file`'s no-GUI-session Open default and `_open_in_terminal`'s own
        # native-vs-subshell branch: `None` (not yet decided) until `cli.
        # main` sets it explicitly once it knows which `run_*()` it's about
        # to call -- `False` for `--tui`, `True` for `--native`. A direct
        # `FileManager()` construction (every test, `--dump`) leaves this
        # `None`, which both those call sites treat the same as a GUI
        # session being there, not the TUI's own no-desktop one -- only
        # `cli.py`'s own `--tui` branch ever means that.
        self._gui_session: bool | None = None
        # Which half of `rename_target`'s own name a "rename" `edit_mode`
        # would commit onto: `None` for the whole name (F2, the Get Info
        # panel's own doc, every existing caller), "name" or "ext" when
        # the Get Info panel's own editable Name/Extension row (#211)
        # started this edit instead -- `_commit_edit` splices the edited
        # half back onto `rename_target`'s *current* other half rather
        # than whatever it was when editing started. Reset to `None` by
        # both `_commit_edit` and `_cancel_edit`, same as `rename_target`
        # itself.
        self._rename_field: str | None = None
        # Set right before `_request_hidden_rename_confirm`'s own dialog
        # opens, consumed by the very next `_commit_edit` -- "Use '.'"'s
        # one-shot bypass of the guard that put the dialog up in the first
        # place (#75). Never true across two different renames: either
        # branch `_commit_edit` takes resets it immediately.
        self._hidden_rename_confirmed = False
        self._toast_seq = 0  # makes each toast's id unique
        # Copy/move/duplicate/trash of more than one item (#196) run their
        # real filesystem work through this instead of on the dispatch
        # thread -- `ops.py`'s own module doc. One engine for this
        # `FileManager`'s whole lifetime; it starts no thread of its own
        # until the first batch actually runs (`TaskEngine._ensure_loop`).
        self._task_engine = TaskEngine()
        # The Get Info/Properties panel's own recursive folder sizing
        # (#210, `ops._OpsMixin._folder_size_text`), keyed by
        # `str(node.path)`: `_size_cache` holds the last completed total
        # tagged with the directory's own `st_mtime_ns` at scan start,
        # `_size_tasks` whichever `Task` is still walking a given path.
        # Both outlive any one selection -- re-selecting an already-sized
        # folder reads `_size_cache` straight back out instead of
        # re-walking it.
        self._size_cache: dict[str, tuple[int, int]] = {}
        self._size_tasks: dict[str, Task] = {}
        # The conflict/error dialog a copy/move/duplicate batch is
        # currently paused on (#198), or `None` while none is -- set right
        # before `_OpsMixin._show_conflict_dialog`/`_show_error_dialog`
        # shows its own `message_dialog`, consumed by the matching
        # `MessageDialogResolved`/mnemonic key. Only one of the two is ever
        # set at a time, same "one dialog at a time" story `_delete_target`
        # already tells.
        self._pending_conflict: _PendingConflict | None = None
        self._pending_error: _PendingError | None = None
        # `_OpsMixin._begin_replace`'s own one-shot continuation (#198): set
        # right before it posts `REPLACE_WAKE`, consumed by `_drain_replace`
        # the moment that wake is delivered. `None` the rest of the time.
        self._pending_replace: Callable[[], None] | None = None
        # Tray's `Quit` item (C13), and `_request_quit` (Ctrl-Q/⌘Q,
        # `fm:accel:quit`), can't raise `_Quit` themselves -- that
        # exception only means anything to `_after_event`'s own
        # `_real_run` check, see `_wrap_quit`'s doc. Set here, checked
        # there, right after every dispatch.
        self._quit_requested = False
        # Off by default: `_after_event` only raises `_Quit` on
        # `self._quit_requested` while this is `True` -- `_wrap_quit` turns
        # it on for a real `run_tui()`/`run_native()` session, never for
        # headless/test driving through `step()`, which must not raise out
        # of `fm:accel:quit` firing for an unrelated reason.
        self._real_run = False
        # Opt-in: only `MacBackend` implements `WindowControl::
        # set_document_edited`/`set_represented_filename` (see this
        # section's own "native chrome" doc, above `_window_title`) --
        # every other backend, TUI included even on a Mac, raises
        # `InternalError` for either, which would tear down the whole
        # `run_tui`/`run_native` loop. `FileManager` never sets this itself;
        # `cli.py`/this module's own `__main__` sets it to `True` only right
        # before a `run_native()` call where `_NATIVE_BACKEND == "macos"`.
        self.native_window_chrome = False
        # Opt-in, same story as `native_window_chrome` just above but for
        # the tray: `True` only where `_NATIVE_BACKEND` names a backend that
        # actually has one (`"gtk"` / `"macos"` / `"win"`, all of which
        # declare `tray: True`). `FileManager` never sets this itself either.
        self.native_tray = False
        # Opt-in, same story as `native_window_chrome`/`native_tray` above,
        # for real OS file icons/thumbnails: `True` only where
        # `_NATIVE_BACKEND` names a backend with a real per-platform icon
        # theme to query (`"gtk"` / `"macos"` / `"win"`). Gates both
        # `icon_cache.icon_for` and `icon_cache.thumbnail_for` -- see
        # `icons.py`'s own module doc. `FileManager` never sets this itself.
        self.native_icons = False
        self._live_char_width = 0.0  # real advance from `view(ctx)` on a native window
        self.pixel_badges = False  # native GUI: paint per-type badges as generated PNGs (views/badge_png.py)
        # Opt-in, same story again (#219): `True` only where
        # `_NATIVE_BACKEND == "macos"` -- the only backend whose own
        # `titlebar_control_inset()` is ever non-empty, and only once
        # `run_native(client_side_titlebar=True)` has actually asked for a
        # transparent title bar (`cli.py`/this module's own `__main__`,
        # right beside `native_window_chrome`). `_render` reads it to
        # carve the active tab's search field out of the per-tab address
        # bar and place it beside the menu bar in the title-bar band
        # instead (`chrome.title_bar_search_leaf`), both leaves wrapped
        # in the sibling `"title_bar": true` key the generic App engine
        # added for exactly this (quadraui#3353/#3374) -- the menu bar
        # sits at the Row's leading edge, under the traffic lights, so
        # it needs the carve; the search field doesn't, but gets the
        # same marker for the title-bar-band paint/behavior regardless
        # (`_render`'s own doc has the detail). A no-op on every other
        # backend, TUI included, whose own `titlebar_control_inset()`
        # always reports the empty rect -- `FileManager` never sets
        # this itself.
        self.native_titlebar_search = False
        # Opt-in: whether there is a real terminal or window to title. The
        # TUI backend's `set_title` writes an OSC 0/2 escape straight to
        # stdout, so a headless run (Python driving `step`, the test suite,
        # piped output) would get raw escapes mixed into its output.
        # `cli.py`/this module's own `__main__` set it right before
        # `run_tui()`/`run_native()`; `FileManager` never sets it itself.
        self.live_title = False
        # Latches the one-time native-chrome setup `_prime_native_chrome`
        # does on the first `_handle` dispatch of whichever run loop set
        # `native_window_chrome`/`native_tray` above -- see that method's
        # own doc.
        self._native_chrome_primed = False
        # Set while a divider drag (C13) is live, between the
        # `SplitDividerDragged` that sets the resize pointer cursor and
        # whatever event ends the drag -- see `_dispatch`'s own doc.
        self._dragging = False
        # #251: each details grid's own flat visible-row order, keyed by
        # grid id (`"fm:grid:{index}"`) -- `views.details._list_leaf`
        # overwrites its own entry every render (`_flatten_tree_rows`'s own
        # doc), `ops._OpsMixin._rows_for_drag` reads it back to resolve a
        # `DragGestureWireEvent::Dropped`'s bare `indices` to real `Node`s.
        self._drag_rows: dict[str, list[Node]] = {}
        # The `sidebar_visible` property's own override, once the user has
        # actually toggled it (View menu / the accelerator): `None` means
        # "no override yet, go by viewport width alone" -- see that
        # property's own doc. Viewport-derived ("infrastructure") state,
        # same carve-out `model.py`'s own doc gives `_line_height`/
        # `_viewport_height` below, not a `Model` field -- but still one of
        # #83's persisted settings (`Settings.sidebar_visible`, the same
        # tri-state), restored here rather than left at `None` every run.
        self._sidebar_override: bool | None = self._settings.sidebar_visible
        # `_tree_capacity` needs these, but `_render` -- which calls it --
        # cannot query them live: `App`'s constructor below renders frame 0
        # synchronously, before `self.app` itself exists to query, and
        # every later render runs from inside an active `self.app` call
        # (`step`/`screen`/`screen_contains`), which cannot be re-entered.
        # These placeholders cover that first render; overwritten with the
        # real measured values from `self.app.qui` right after it exists.
        self._line_height = 1.0
        self._chrome_line_height = 1.0
        self._char_width = 1.0
        self._viewport_height = float(height)
        self._viewport_width = float(width)
        # Same placeholder-then-overwrite dance, for `details_table`'s
        # codicon-vs-ASCII marker choice (see its own doc) -- `False` here
        # matches every real backend's own frame-0 state before a
        # `set_nerd_fonts` call, were one ever made (this app never makes
        # one), and the TUI backend's permanent default either way.
        self._nerd_fonts_enabled = False
        # Hover-tooltip state (`_hover`/`_hover_pointer`/`_hover_gen`/
        # `_tooltip_visible`, see those properties' own doc below) lives on
        # `self.model` too, already defaulted by the `Model()` call above.
        # `_tooltip_delay_ms` is placeholder-then-overwrite like the metrics
        # above -- `QuiApp.style()` can't be read before `self.app` exists
        # (`self.app.qui.style()`, since `App` itself has no `style`).
        self._tooltip_delay_ms = _DEFAULT_TOOLTIP_DELAY_MS
        # `True` on every backend -- the TUI/headless backends `self.app`/
        # headless tests always talk to, and native too, since `run_native`
        # swaps `QuiAppWaker`'s delivery onto the live native backend (see
        # the "chrome: hover tooltips" section's own doc). `FileManager`
        # never sets this itself, nor does `cli.py`/this module's own
        # `__main__` -- it is a plain opt-out left for any caller that wants
        # one, not something this app's own code paths ever flip.
        self.hover_tooltips_enabled = True
        # Status-bar colors, same placeholder-then-overwrite dance as the
        # metrics above: `_apply_system_theme` (below) picks the real
        # light/dark pair from `system_theme()` right after `self.app`
        # exists, but frame 0 renders before that, inside `QuiApp`'s own
        # constructor -- so `_status_leaf` needs something paintable here
        # first. Defaults dark, matching this placeholder set's previous
        # fixed (always-dark) behavior.
        self._status_fg = _STATUS_DARK_FG
        self._status_bg = _STATUS_DARK_BG
        self._status_accent = _STATUS_DARK_ACCENT
        # Same placeholder-then-overwrite story, for a hidden-file row's own
        # dimmed cell spans (`views.details._tree_row_cells` -- see
        # `theme._MUTED_DARK_FG`'s own doc on why the list view's
        # `TreeTableController` needs an explicit `fg` per span instead of a
        # row-level `Decoration::Muted`).
        self._muted_fg = _MUTED_DARK_FG
        # The preview pane's layout-tree leaf, cached from `self.selected_file`
        # by `_set_selected_file` -- see that method for why `_render` only
        # reads this instead of reading+decoding the file itself every frame.
        self._preview_leaf = preview_leaf(self.selected_file, capacity=self._preview_content_capacity())
        # #268: the gallery filmstrip's own scroll bookkeeping -- cache/
        # derived state `views.gallery.filmstrip_leaf`/this class's own
        # `_dispatch` keep current, not real `Model` state (same carve-out
        # `_preview_leaf` above gets). `_gallery_scroll_anchor` is the
        # `selected_file` the filmstrip last snapped its scroll to show (so
        # it can tell "selection just changed, snap to it" apart from "no
        # change, leave the scroll exactly where a real wheel/scrollbar
        # move last left it"); `_gallery_scroll_offset` is that live scroll
        # position itself, in pixels -- this app's own, passed to `Scroll`
        # as a controlled `offset` on every render, kept in sync by
        # `_dispatch`'s own `Scroll`/`ScrollOffsetChanged` handling and by
        # `filmstrip_leaf` itself the one render it forces a jump --
        # `views.gallery`'s own module doc covers why, and both in full.
        self._pointer_driven = False  # the last input was the pointer, not a key
        self._last_pointer: tuple[float, float] | None = None  # last mouse position seen, for `_toolbar_menu_anchor`
        self._gallery_scroll_anchor: tuple | None = None  # `views.gallery._strip_key` of the last snap
        # Finder-parity gallery inspector (`views.inspector`): the "Show More"
        # toggle and the divider's own drag ratio -- session-only view state,
        # not persisted (the on/off switch is `gallery_inspector_visible`).
        self._inspector_show_more = False
        self._gallery_inspector_ratio = inspector.INSPECTOR_SPLIT_RATIO
        self._gallery_scroll_offset: float = 0.0
        # Filesystem-watch state (off by default -- `enable_fs_watch` turns it
        # on; see that method's own doc for why this app doesn't start it
        # here unconditionally).
        self._fw_watcher: _FolderSnapshot | None = None
        # #93: quick-signature baselines for every other watched-but-not-
        # active-cursor folder (an expanded outline level, an open Miller
        # column, the preview pane's own folder-summary target) -- see
        # `_visible_watch_targets`/`_poll_visible_extras`. Lives alongside
        # `_fw_watcher` (on, off, and reset together by `enable_fs_watch`/
        # `disable_fs_watch`), kept as its own object rather than folded
        # into `_fw_watcher` itself since it's quick-signature-only and
        # keyed by a capped, LRU-evicted set of paths -- see
        # `_VisibleFolderWatch`'s own doc.
        self._fw_extra: _VisibleFolderWatch | None = None
        self._fw_thread: tuple[threading.Event, threading.Thread] | None = None
        # `quadraui.app.App` around `_render`'s own layout tree, dispatched
        # through `_handle` for whatever no typed node's own callback claims
        # first (see the module doc's "Replace the `QuiApp(render=…)`
        # construction" note and `_handle`'s own doc). `view`/`on_event` are
        # bound methods, not lambdas: `App.reload()` (the hot-reload section
        # below) rebinds a bound method's `__self__.__class__` to the
        # reloaded class of the same name, which is exactly the swap this
        # instance needs and the one thing a lambda closing over `self`
        # could not give it.
        #
        # `quit_keys=False`: this app's own quit story is Ctrl-Q/⌘Q
        # (`fm:accel:quit`) plus `_wrap_quit`/`_real_run` -- `App`'s own
        # built-in quit-key handling defaults to the same bare `q`/Escape
        # #70 deliberately removed (Esc now only ever cancels), so leaving
        # it on would reintroduce exactly that bug underneath this app's
        # own handler.
        self.app = App(
            width,
            height,
            view=self._render,
            on_event=self._handle,
            quit_keys=False,
        )
        # Obtained here, from top-level code: `actions()` is the only way the
        # handler can reach an overlay/OS call, and it is unreachable once a
        # run loop owns the app. See the module doc.
        self.actions = self.app.actions
        # Obtained here too, same "once, from top-level code, shared with
        # the handler" story `self.actions` has: `_on_hover_entered` posts
        # the delayed show/auto-dismiss timers this section's own doc
        # describes through this handle, and `enable_fs_watch`'s watcher
        # thread posts its wake through it (hot reload's own watcher thread
        # is `self.app`'s, with its own waker handle on the same queue).
        # `self.app.qui.waker()`, not `App`'s own (private) `_waker` --
        # `App` exposes no public `waker()` of its own, but `QuiApp.waker()`
        # is a handle onto the same underlying wake queue either way, safe
        # to obtain more than once.
        self.waker = self.app.qui.waker()
        # Real OS icons/thumbnails (#94): `icon_grid_table` reads this
        # instead of calling the backend directly, so a test can swap in
        # a stub `IconService` (`tests/test_os_icons.py`) without touching
        # `self.app` at all -- see `icons.py`'s own module doc.
        # `_BackendIconService` takes no `qui` handle: `icon_for_path`/
        # `thumbnail_for_path` are module-level quadraui functions, not
        # `QuiApp` methods.
        self.icon_cache = IconCache(_BackendIconService())
        self._icon_wake_posted = False
        self._line_height = self.app.qui.line_height()
        self._chrome_line_height = self.app.qui.chrome_line_height()
        self._char_width = self.app.qui.char_width()
        self._viewport_width, self._viewport_height, _scale = self.app.qui.viewport()
        self._nerd_fonts_enabled = self.app.qui.nerd_fonts_enabled()
        # Real engine focus on the active tab's own grid, from frame one --
        # `QuiApp.set_focus` (quadraui 0.14, quadraui#3207): called directly
        # here, not through `self.actions` (`_focus_grid`'s own doc), since
        # `__init__` runs as top-level code, before any handler dispatch
        # exists to make the reentrant form necessary. Once this lands, the
        # engine itself rewrites Up/Down/Home/End/PageUp/PageDown into
        # `DataTable` row-selection events before `_handle` ever sees a
        # plain key -- see `_on_key`'s own doc -- so there is no keyboard
        # session, clicked or not, left needing an app-side fallback.
        self.app.qui.set_focus(f"fm:grid:{self.active_tab}")
        self.refresh_tooltip_delay()
        self._apply_focus_ring_style()
        self._refresh_preview()  # frame 0 ran with the placeholder capacity above
        self._apply_system_theme()
        # Every chord `keymap.COMMANDS` carries, registered unconditionally
        # (`keymap.py`'s own doc on why registration itself stays lenient).
        # Two exceptions: `keymap.COPY_ACCEL_ID` (`ctrl+c`) and
        # `keymap.CUT_ACCEL_ID` (`ctrl+x`) are both dropped on an actual
        # mac-native build, so only their own universal `Copy`/`Cut` chord
        # -- `cmd+c`/`cmd+x` there -- fires, the "Ctrl-C/Ctrl-X no longer
        # also copy/cut on macOS native" fix; see those constants' own doc
        # for the one case registration itself, not just display, needs
        # `keymap.context()`.
        mac_native = keymap.context() == keymap.MAC
        mac_skipped_accel_ids = (keymap.COPY_ACCEL_ID, keymap.CUT_ACCEL_ID)
        for cmd in keymap.COMMANDS:
            for accel in cmd.accelerators:
                if mac_native and accel.id in mac_skipped_accel_ids:
                    continue
                try:
                    self.app.qui.register_accelerator(
                        {
                            "id": accel.id,
                            "binding": keymap.binding(accel.chord),
                            "scope": "Global",
                            "label": cmd.label,
                        }
                    )
                except QuadrauiError:
                    # A backend that doesn't recognize this chord (`cmd+f`
                    # off macOS, say) rejects the registration; skip just
                    # that one entry rather than letting it raise out of
                    # `__init__` and take every other, otherwise-fine,
                    # accelerator down with it.
                    pass
        # Window title (C13): only cached here, never sent -- nothing is
        # titled until a run loop has a terminal or window to title (see
        # `live_title`). `start_live_title` sends this initial value and
        # `_sync_window_title` (called from `_handle`) keeps it current.
        self._title_cache = _window_title(self.cursor.path)
        # A session restored into Gallery starts with an item selected. Done
        # here, not earlier: selecting runs a folder-size task through
        # `self.waker` -- and the first frame (already rendered inside `App(...)`
        # above) is repainted by the next event, as for any other late state.
        self._ensure_gallery_selection()
        # Tray icon + menu, and the represented-filename proxy icon for the
        # start folder (C13): unlike the calls above, neither is safe to
        # attempt here -- `self.app` only ever talks to the dormant headless
        # backend at this point (see this section's own "native chrome"
        # doc), so nothing done to `self.app`/`self.actions` in `__init__`
        # could ever reach a real tray or window. `_prime_native_chrome`,
        # called once from the first `_handle` dispatch instead, is what
        # actually sets these up on a `native_tray`/`native_window_chrome`
        # run.

    # --- Model properties -----------------------------------------------
    # `self.model` (`model.py`) holds the state these forward onto; every
    # name here is exactly the loose attribute `__init__` used to set
    # directly, so the rest of this class and `ops.py` keep reading/writing
    # `self.<name>` unchanged. `open`/`back`/`forward` return the model's
    # own list objects (not copies), so in-place mutation (`self.back[i].
    # append(...)`, `del self.open[i]`, ...) still reaches `self.model`.

    @property
    def open(self) -> list[Node]:
        return self.model.open

    @property
    def back(self) -> list[list[Node]]:
        return self.model.back

    @property
    def forward(self) -> list[list[Node]]:
        return self.model.forward

    @property
    def active_tab(self) -> int:
        return self.model.active_tab

    @active_tab.setter
    def active_tab(self, value: int) -> None:
        switched = value != self.model.active_tab
        self.model.active_tab = value
        self._focus_grid()
        self._mark_settings_dirty()
        if switched:
            self._fs_watch_on_tab_switch()

    def _grid_widget_id(self, tab: int) -> str:
        """`tab`'s own grid widget id -- `fm:grid:<tab>` for the list view
        (a `TreeTable`, #132/#175), `fm:icongrid:<tab>` for icons (#49,
        `views.details.grid_leaf`'s own "icons" branch doc): deliberately
        two different ids, not one id whose painted *kind* just changes
        with the view mode, because the installed quadraui build's per-id
        interactive/focus state does not survive a widget kind change
        under one id that already held real engine focus (confirmed
        empirically -- see that same doc). Every caller that needs
        "whichever grid tab `tab` is showing right now" goes through this
        rather than hard-coding either prefix. Only ever called for
        "list"/"icons" -- "columns"/"gallery" each resolve their own focus
        target in `_focus_grid` below without reaching this."""
        if self.model.view_modes[tab] == "icons":
            return f"fm:icongrid:{tab}"
        return f"fm:grid:{tab}"

    def _focus_grid(self) -> None:
        """Gives real engine focus to whichever widget conceptually owns
        the keyboard right now: nothing at all (`_NO_FOCUS_ID`'s own doc)
        while `edit_mode` is open, else the active tab's own listing --
        the active tab's own grid (`_grid_widget_id`) in list/icons view
        (#49), the deepest (rightmost) Miller column (`columns.focus_id`)
        once `view_mode` is "columns" (#50), or nothing at all again
        while `view_mode` is "gallery" (#129): the filmstrip is a plain
        `Row` of fixed-width tiles, not a selectable engine widget, so
        there is nothing real focus could land on -- every key arrives as
        a plain `KeyPressed` instead, the same way one does while
        `edit_mode` is open, and `_on_key`'s own `view_mode == "gallery"`
        branch moves the selection along the strip from there. Called
        from the `active_tab` setter just above (`_new_tab`,
        `_close_tab`, `_next_tab`/`_prev_tab`/`_select_tab`, a `TabBar`
        `TabActivated` click, and `_cancel_edit`'s own Esc-closes-the-
        search `_close_tab` call all go through it, so a tab switch
        always re-seeds focus onto whichever grid is active now) and from
        the `table_focus`/`edit_mode`/`view_mode` setters below whenever
        any of them is set to something that should hold real focus --
        the same `QuiApp.set_focus` call `__init__` makes directly for
        frame one. The `edit_mode` check matters here, not just in that
        setter: without it, `_search_live`'s first keystroke opening a
        search tab (through `_new_tab`, hence this same method) would
        steal focus straight back onto the grid mid-edit, swallowing
        every keystroke after the first the same way `_handle_edit_key`'s
        doc already describes for a real row click. Always
        `self.actions.set_focus`, never `self.app.qui.set_focus` directly
        (that one raises `ReentrantCallError` here): every caller of any
        of these setters runs from inside `_handle`'s own dispatch, which
        already holds the one mutable borrow `QuiApp.set_focus` needs --
        see that method's own doc on why `QuiAppActions.set_focus`
        (deferred, drained once `_handle` returns) is the form a handler
        calls instead."""
        if self.edit_mode is not None:
            self.actions.set_focus(_NO_FOCUS_ID)
        elif self.view_mode == "columns":
            self.actions.set_focus(columns.focus_id(self))
        elif self.view_mode == "gallery":
            self.actions.set_focus(_NO_FOCUS_ID)
        else:
            self.actions.set_focus(self._grid_widget_id(self.active_tab))

    @property
    def selected_file(self) -> Node | None:
        return self.model.selected_file

    @selected_file.setter
    def selected_file(self, value: Node | None) -> None:
        self.model.selected_file = value

    @property
    def selected_files(self) -> list[Node]:
        """The full multi-selection highlight (#48) -- read-only here, same
        as `grid_window`/every other field this class has no setter
        property for: `_set_selected_file`/`_set_selection` are the only
        two places that ever assign `Model.selected_files` (see that
        field's own doc)."""
        return self.model.selected_files

    @property
    def table_focus(self) -> bool:
        return self.model.table_focus

    @table_focus.setter
    def table_focus(self, value: bool) -> None:
        self.model.table_focus = value
        if value:
            # Every site that hands key focus to the list this way -- a
            # row click, Enter/`o` from the sidebar, closing the filter/
            # rename/search box, re-showing a hidden sidebar's tab-away
            # target, ... -- needs the *engine's* own focus on the grid to
            # actually move with it, not just this flag: `_focus_grid`'s
            # own doc. A row click already gave the table real engine
            # focus on its own (the click hit-tests straight onto it), so
            # this is a harmless re-assertion of the same target there,
            # not a second, different one.
            self._focus_grid()

    @property
    def column_focus_depth(self) -> int:
        return self.model.column_focus_depth

    @column_focus_depth.setter
    def column_focus_depth(self, value: int) -> None:
        self.model.column_focus_depth = value

    @property
    def scroll(self) -> int:
        return self.model.scroll

    @scroll.setter
    def scroll(self, value: int) -> None:
        self.model.scroll = value

    @property
    def collapsed_sections(self) -> set[str]:
        return self.model.collapsed_sections

    @property
    def ratio(self) -> float:
        """The sidebar's share of the body, never narrower than
        `MIN_SIDEBAR_CELLS` columns: at a modest window the stored ratio
        (default 0.2) would clip "Macintosh HD". Only the *effective* value
        is floored -- the stored ratio (and what is saved) stays whatever
        the user last dragged to, so a wider window gets it back."""
        floor = MIN_SIDEBAR_CELLS * self._char_width / max(1.0, self._viewport_width)
        return min(0.5, max(self.model.ratio, floor))

    @ratio.setter
    def ratio(self, value: float) -> None:
        self.model.ratio = value
        self._mark_settings_dirty()

    @property
    def preview_ratio(self) -> float:
        return self.model.preview_ratio

    @preview_ratio.setter
    def preview_ratio(self, value: float) -> None:
        self.model.preview_ratio = value
        self._mark_settings_dirty()

    @property
    def gallery_inspector_visible(self) -> bool:
        return self.model.gallery_inspector_visible

    @gallery_inspector_visible.setter
    def gallery_inspector_visible(self, value: bool) -> None:
        self.model.gallery_inspector_visible = value
        self._mark_settings_dirty()

    @property
    def show_path_bar(self) -> bool:
        return self.model.show_path_bar

    @show_path_bar.setter
    def show_path_bar(self, value: bool) -> None:
        self.model.show_path_bar = value
        self._mark_settings_dirty()

    @property
    def address_style(self) -> str:
        return self.model.address_style

    @address_style.setter
    def address_style(self, value: str) -> None:
        self.model.address_style = value
        self._mark_settings_dirty()

    @property
    def preview_visible(self) -> bool:
        return self.model.preview_visible

    @preview_visible.setter
    def preview_visible(self, value: bool) -> None:
        self.model.preview_visible = value
        self._mark_settings_dirty()

    @property
    def quick_look_open(self) -> bool:
        return self.model.quick_look_open

    @quick_look_open.setter
    def quick_look_open(self, value: bool) -> None:
        self.model.quick_look_open = value

    @property
    def info_panel_open(self) -> bool:
        """Whether the Get Info/Properties panel (#209) is docked in the
        preview column this frame -- `views.info.info_pane` is what
        `_render` swaps in for the ordinary preview pane while this is
        `True`, regardless of `preview_visible`."""
        return self.model.info_panel_open

    @info_panel_open.setter
    def info_panel_open(self, value: bool) -> None:
        self.model.info_panel_open = value

    @property
    def sidebar_visible(self) -> bool:
        """Whether the sidebar paints this frame. Once the user has toggled
        it (`_toggle_sidebar`, View > Hide/Show Sidebar) that choice wins
        outright; until then it follows the viewport alone
        (`views.sidebar.sidebar_fits`), auto-hiding below ~100 columns the
        way Finder collapses its own source list in a narrow window --
        `_toggle_sidebar` still works at that width (it reads *this*
        property, not `_sidebar_override` directly, so it toggles away
        from whatever is actually on screen), it just doesn't survive a
        resize back to where the auto-hide rule would have shown it
        anyway. Not a `Model` field: this is viewport-derived, same
        "infrastructure" carve-out `model.py`'s own doc gives
        `_line_height`/`_viewport_height`, and a two-state `Model` bool
        can't represent "no override yet" as a third value without
        `model.py` growing one."""
        if self._sidebar_override is not None:
            return self._sidebar_override
        return sidebar_fits(self)

    @sidebar_visible.setter
    def sidebar_visible(self, value: bool) -> None:
        self._sidebar_override = value
        self._mark_settings_dirty()

    @property
    def filter_text(self) -> str:
        return self.model.filter_text

    @filter_text.setter
    def filter_text(self, value: str) -> None:
        self.model.filter_text = value

    @property
    def sort_col(self) -> int:
        return self.model.sort_col

    @sort_col.setter
    def sort_col(self, value: int) -> None:
        self.model.sort_col = value
        self._mark_settings_dirty()

    @property
    def sort_reverse(self) -> bool:
        return self.model.sort_reverse

    @sort_reverse.setter
    def sort_reverse(self, value: bool) -> None:
        self.model.sort_reverse = value
        self._mark_settings_dirty()

    @property
    def sort_user_set(self) -> bool:
        return self.model.sort_user_set

    @sort_user_set.setter
    def sort_user_set(self, value: bool) -> None:
        self.model.sort_user_set = value
        self._mark_settings_dirty()

    @property
    def column_overrides(self) -> dict[str, float]:
        """The active tab's own pinned column widths, keyed by column id
        (`Model.tab_column_overrides[active_tab]`, #206) -- per-tab, like
        `view_mode`."""
        return self.model.tab_column_overrides[self.active_tab]

    @property
    def edit_mode(self) -> str | None:
        return self.model.edit_mode

    @edit_mode.setter
    def edit_mode(self, value: str | None) -> None:
        self.model.edit_mode = value
        # Opening the box drops real engine focus to nothing at all;
        # closing it hands real focus back to the active grid --
        # `_focus_grid`'s own doc (and `_NO_FOCUS_ID`'s) on why it, not a
        # direct `self.actions.set_focus` call here, is what both
        # directions need to go through: without this, the grid's
        # permanent real focus would claim every unmodified printable
        # character first for its own type-to-jump, the same claim
        # `_handle_edit_key`'s own doc describes -- nothing typed would
        # ever reach the box.
        self._focus_grid()

    @property
    def edit_text(self) -> str:
        return self.model.edit_text

    @edit_text.setter
    def edit_text(self, value: str) -> None:
        self.model.edit_text = value

    @property
    def edit_error(self) -> str | None:
        return self.model.edit_error

    @edit_error.setter
    def edit_error(self, value: str | None) -> None:
        self.model.edit_error = value

    @property
    def rename_target(self) -> Node | None:
        return self.model.rename_target

    @rename_target.setter
    def rename_target(self, value: Node | None) -> None:
        self.model.rename_target = value

    @property
    def _clipboard(self) -> list[Node]:
        return self.model.clipboard

    @_clipboard.setter
    def _clipboard(self, value: list[Node]) -> None:
        self.model.clipboard = value

    @property
    def undo_stack(self) -> list[UndoEntry]:
        return self.model.undo_stack

    @property
    def redo_stack(self) -> list[UndoEntry]:
        return self.model.redo_stack

    @property
    def show_hidden(self) -> bool:
        return self.model.show_hidden

    @show_hidden.setter
    def show_hidden(self, value: bool) -> None:
        self.model.show_hidden = value
        self._mark_settings_dirty()

    @property
    def show_extensions(self) -> bool:
        return self.model.show_extensions

    @show_extensions.setter
    def show_extensions(self, value: bool) -> None:
        self.model.show_extensions = value
        self._mark_settings_dirty()

    @property
    def view_mode(self) -> str:
        """The active tab's own layout (#49, #129): `Model.
        view_modes[active_tab]` -- per-tab, unlike `show_hidden`/
        `show_extensions`, see that field's own doc."""
        return self.model.view_modes[self.active_tab]

    @view_mode.setter
    def view_mode(self, value: str) -> None:
        self.model.view_modes[self.active_tab] = value
        self._mark_settings_dirty()

    @property
    def message(self) -> str:
        return self.model.message

    @message.setter
    def message(self, value: str) -> None:
        self.model.message = value

    @property
    def _hover(self) -> dict | None:
        return self.model.hover

    @_hover.setter
    def _hover(self, value: dict | None) -> None:
        self.model.hover = value

    @property
    def _hover_pointer(self) -> tuple[float, float] | None:
        return self.model.hover_pointer

    @_hover_pointer.setter
    def _hover_pointer(self, value: tuple[float, float] | None) -> None:
        self.model.hover_pointer = value

    @property
    def _hover_gen(self) -> int:
        return self.model.hover_gen

    @_hover_gen.setter
    def _hover_gen(self, value: int) -> None:
        self.model.hover_gen = value

    @property
    def _tooltip_visible(self) -> bool:
        return self.model.tooltip_visible

    @_tooltip_visible.setter
    def _tooltip_visible(self, value: bool) -> None:
        self.model.tooltip_visible = value

    @property
    def _typeahead_buffer(self) -> str:
        return self.model.typeahead_buffer

    @_typeahead_buffer.setter
    def _typeahead_buffer(self, value: str) -> None:
        self.model.typeahead_buffer = value

    @property
    def _typeahead_time(self) -> float:
        return self.model.typeahead_time

    @_typeahead_time.setter
    def _typeahead_time(self, value: float) -> None:
        self.model.typeahead_time = value

    # --- model + navigation helpers ------------------------------------------

    def _node_for(self, path: Path) -> Node:
        """The model node for `path`, built on demand. Every node hangs off
        its filesystem root (`/`, `C:\\`), so any folder -- a sidebar place,
        the start folder, a breadcrumb's ancestor -- has a real parent chain
        to go Up through, and two routes to the same folder share one node.
        Walks down from the root loading each ancestor (one directory read
        per level, cached after that). A component the listing hides (a
        dotfile named on the command line) gets a node of its own that its
        parent's listing still doesn't show.

        `self.model` doesn't exist yet the few times `__init__` calls this
        itself, building the very nodes `Model(open=open_nodes, ...)`
        needs -- `self.show_hidden` would raise reaching for it then, so
        `show_hidden` below falls back to `self._settings.show_hidden`
        (#83's own restored value, already loaded by the time any of
        those calls run -- same default, `False`, on a fresh `Settings()`
        as `Model.show_hidden`'s own, so this is the same fallback it
        always was for a run with nothing persisted yet)."""
        show_hidden = self.model.show_hidden if hasattr(self, "model") else self._settings.show_hidden
        path = Path(os.path.abspath(path))
        anchor = path.anchor or os.sep
        node = self._roots.get(anchor)
        if node is None:
            node = self._roots[anchor] = build_root(Path(anchor), show_hidden=show_hidden)
        for part in path.relative_to(anchor).parts:
            ensure_loaded(node, show_hidden=show_hidden)
            match = next((c for c in node.children or () if c.name == part), None)
            if match is None:
                child_path = node.path / part
                match = Node(name=part, path=child_path, is_dir=child_path.is_dir(),
                             mtime=_safe_mtime(child_path), parent=node)
            node = match
        ensure_loaded(node, show_hidden=show_hidden)
        return node

    def _restore_tabs(self) -> list[Node]:
        """#83's persisted `Settings.tabs`, resolved back into real nodes --
        only called from `__init__` with no `root_path` argument. A path
        that no longer exists (an unmounted drive, a deleted folder) is
        dropped rather than shown as a dead tab, same "degrades to not
        shown" rule `favorites.load_favorites` already applies to a
        pinned folder that is gone; an empty result (nothing persisted
        yet, or every persisted tab is gone now) is exactly "nothing to
        restore" to `__init__`'s own caller, which falls back to the home
        folder the same way a fresh run always has."""
        nodes = []
        for raw in self._settings.tabs:
            path = Path(raw)
            if path.is_dir():
                nodes.append(self._node_for(path))
        return nodes

    def _apply_folder_view(self, node: Node, tab: int | None = None) -> None:
        """#83's per-folder sort/view memory: if `node` (just navigated to,
        `_navigate`'s own call, or just opened in a new tab, `_new_tab`'s
        own call) has a remembered `FolderView`, restore it -- the same
        "sort_col`/`sort_reverse` are app-global" contract
        `_on_header_clicked` already documents, just driven by arriving at
        a folder instead of a header click; `view_mode` only touches `tab`
        (default: the active tab -- `_navigate` never changes which tab is
        active, so it never passes one; `_new_tab` passes the new tab's
        own index, since this must run *before* `active_tab` actually
        moves there -- see that method's own doc on why the order
        matters). Mutates `self.model` directly rather than through the
        `sort_col`/`sort_reverse`/`view_mode` properties: those each mark
        #83's settings dirty on every write, which would otherwise
        re-snapshot this exact folder's own remembered entry right back
        onto itself -- harmless, but pointless -- before the caller's own
        `_mark_settings_dirty` (or the `active_tab` setter's) runs once,
        for real, right after. A no-op for a folder with no remembered
        entry (every table keeps whatever sort/view it already had --
        Finder's own "a folder visited for the first time just inherits
        the window's current view" posture) and for a search/virtual
        (Recents/tag) listing (`Node.path` there is the real folder/home
        underneath it, not a folder whose own sort this should ever read
        back).

        Restores `sort_user_set` as remembered rather than forcing it
        `True` (#164): `_sync_settings_snapshot` saves a `FolderView` for
        every real folder visited, not just one the user actually sorted
        by hand, so forcing `True` here would make Recents/tag listings
        stop preserving their own order the moment any ordinary folder
        got revisited -- `search._virtual_preserves_order` needs the real
        value to tell the two cases apart."""
        if _search_of(node) is not None or _virtual_of(node) is not None:
            return
        remembered = self._settings.folders.get(str(node.path))
        if remembered is None:
            return
        self.model.sort_col = remembered.sort_col
        self.model.sort_reverse = remembered.sort_reverse
        self.model.sort_user_set = remembered.sort_user_set
        self.model.view_modes[self.active_tab if tab is None else tab] = remembered.view_mode

    def _sync_settings_snapshot(self) -> None:
        """Brings `self._settings` up to date with the live state #83 asks
        it to persist, right before `_mark_settings_dirty` saves it (or
        `_flush_settings` writes it back out). A search/virtual (Recents/
        tag) tab persists as the real folder underneath it instead of
        itself (`Node.path` is the search/listing's own root either way,
        `_open_virtual_place`/`_search_live`'s own doc) -- restoring one
        just reopens that folder, dropping the live search/listing rather
        than trying to resurrect it. The active tab's own folder is the
        only one whose sort/view gets recorded here: `sort_col`/
        `sort_reverse` are app-global (`_on_header_clicked`'s own doc), so
        there is only ever one folder's worth of sort state to remember
        at a time, and a background tab's `view_mode` already persists
        this same way the moment it was *this* session's active tab."""
        self._settings.tabs = [str(node.path) for node in self.open]
        self._settings.active_tab = self.active_tab
        self._settings.ratio = self.model.ratio
        self._settings.preview_ratio = self.preview_ratio
        self._settings.preview_visible = self.preview_visible
        self._settings.gallery_inspector_visible = self.gallery_inspector_visible
        self._settings.show_path_bar = self.show_path_bar
        self._settings.address_style = self.address_style
        self._settings.sidebar_visible = self._sidebar_override
        self._settings.show_hidden = self.show_hidden
        self._settings.show_extensions = self.show_extensions
        folder = self.cursor
        if _search_of(folder) is None and _virtual_of(folder) is None:
            self._settings.folders[str(folder.path)] = FolderView(
                sort_col=self.sort_col,
                sort_reverse=self.sort_reverse,
                view_mode=self.view_mode,
                sort_user_set=self.sort_user_set,
            )

    def _mark_settings_dirty(self) -> None:
        """Called from every setter/mutator below that touches a piece of
        #83's persisted state: snapshots it into `self._settings` right
        away (so a read of `self._settings` is never stale, even between
        writes) and writes it to disk unless the last write was too
        recent (`_SETTINGS_SAVE_DEBOUNCE_S`'s own doc). Whatever this skips
        is still written on the way out: `_request_quit` (Ctrl-Q/⌘Q and
        the tray's Quit) flushes before the run loop unwinds, and `cli.main`
        flushes again in a `finally` once `run_tui`/`run_native` return by
        any route (window close button, Ctrl-C)."""
        self._sync_settings_snapshot()
        self._settings_dirty = True
        if time.monotonic() - self._settings_last_save >= _SETTINGS_SAVE_DEBOUNCE_S:
            self._flush_settings()

    def _flush_settings(self) -> None:
        """Writes `self._settings` to disk right now, unconditionally --
        `_mark_settings_dirty`'s own debounce gate already decided this is
        due; `_request_quit` calls this directly to bypass that gate
        instead. A no-op while nothing has changed since the last write."""
        if not self._settings_dirty:
            return
        save_settings(self._settings, self._settings_path)
        self._settings_dirty = False
        self._settings_last_save = time.monotonic()

    @property
    def cursor(self) -> Node:
        """The folder the active tab is showing -- what the status bar, the
        window title, `r` and the sidebar highlight all follow."""
        return self.open[self.active_tab]

    def _sidebar(self) -> tuple[list[dict], list["PlaceSection | Place | VirtualPlace"]]:
        return sidebar_rows(
            self.sections, self.collapsed_sections, heading_fg=self._muted_fg if self.pixel_badges else None
        )

    def _sidebar_selected_index(self, entries: list["PlaceSection | Place | VirtualPlace"]) -> int | None:
        """Row index of the place the active tab is showing, if it is one."""
        if _search_of(self.cursor) is not None:
            return None  # a search tab shows results, not its starting folder
        virtual = _virtual_of(self.cursor)
        if virtual is not None:
            return next(
                (i for i, e in enumerate(entries) if isinstance(e, VirtualPlace) and e.label == virtual.label),
                None,
            )
        here = self.cursor.path
        for i, entry in enumerate(entries):
            if isinstance(entry, Place) and entry.path == here:
                return i
        return None

    def _move(self, delta: int) -> None:
        """Sidebar Up/Down: step to the previous/next *place* (section rows
        are skipped) and show it, the way arrowing through Finder's sidebar
        does. From a folder that isn't a place, Down starts at the first one
        and Up at the last.

        Only reached with `table_focus` already `False` but the sidebar
        tree lacking real *engine* focus -- `self.table_focus = False`
        with no matching click/`Tab`-driven `FocusChanged` to `"fm:tree"`
        first. Once the tree does have engine focus, the installed
        quadraui build's own `TreeNavCore` moves its keyboard cursor
        itself and reports `TreeEvent::SelectionChanged` instead of a
        plain `KeyPressed` -- `_on_sidebar_selection_changed` handles that
        case, which is how a sidebar click or `Tab` normally gets here."""
        _rows, entries = self._sidebar()
        places = [i for i, e in enumerate(entries) if isinstance(e, (Place, VirtualPlace))]
        if not places:
            return
        current = self._sidebar_selected_index(entries)
        if current is None:
            target = places[0] if delta > 0 else places[-1]
        else:
            pos = places.index(current)
            target = places[max(0, min(len(places) - 1, pos + delta))]
        self._show_sidebar_place(entries[target])

    def _show_sidebar_place(self, place: "Place | VirtualPlace") -> None:
        """Show `place` in the active tab: a real folder (`_navigate`) or a
        Recents/tag virtual listing (`_open_virtual_place`, #164) -- the
        one dispatch every sidebar-place-landing path (`_move`, a click, an
        arrow-key `SelectionChanged`) shares."""
        if isinstance(place, VirtualPlace):
            self._open_virtual_place(place)
        else:
            self._navigate(self._node_for(place.path))

    def _navigate(self, node: Node, *, select: Node | None = None, record: bool = True) -> None:
        """Show `node` in the active tab, Explorer-style: the tab's previous
        folder goes onto its Back stack (and Forward is cleared) unless
        `record` is off -- Back/Forward themselves move between the stacks.
        `select` pre-selects a row in the new listing (going Up selects the
        folder you came from). Resets `column_focus_depth` back to
        `_DEEPEST_COLUMN_DEPTH` (#50): any real navigation changes
        `fm.cursor`, so whatever Miller column used to be pinned no longer
        names anything meaningful -- `views.columns.focused_depth`'s own
        clamp would mostly paper over a stale pin anyway (a shallower new
        chain just falls back to its own deepest column), but resetting
        here keeps that implicit."""
        if not node.is_dir:
            return
        ensure_loaded(node, show_hidden=self.show_hidden)
        self._report_load_error(node)
        current = self.cursor
        if record and node is not current:
            self.back[self.active_tab].append(current)
            self.forward[self.active_tab].clear()
        self.open[self.active_tab] = node
        self.column_focus_depth = _DEEPEST_COLUMN_DEPTH
        self._set_selected_file(select)
        self._apply_folder_view(node)
        self._mark_settings_dirty()

    def _go_back(self) -> None:
        stack = self.back[self.active_tab]
        if not stack:
            self.message = "nothing to go back to"
            return
        self.forward[self.active_tab].append(self.cursor)
        came_from = self.cursor
        target = stack.pop()
        self._navigate(target, select=came_from if came_from.parent is target else None, record=False)

    def _go_forward(self) -> None:
        stack = self.forward[self.active_tab]
        if not stack:
            self.message = "nothing to go forward to"
            return
        self.back[self.active_tab].append(self.cursor)
        self._navigate(stack.pop(), record=False)

    def _go_up(self) -> bool:
        """Show the parent folder, selecting the one we came from. False at
        a filesystem root (nowhere up to go)."""
        here = self.cursor
        if here.parent is None:
            return False
        self._navigate(here.parent, select=here)
        return True

    def _go_to_known_folder(self, path: Path) -> None:
        """Go > Home/Desktop/Documents/Downloads (#85, `fm:accel:go_home`
        et al): the exact same `_navigate` any other jump already runs, on
        one of this account's own well-known folders. Finder/Explorer's Go
        menu reaches these regardless of whether they're pinned in the
        sidebar, so this resolves `path` directly rather than searching
        `self.sections` for a matching `Place`. A no-op (via `_navigate`'s
        own `is_dir` guard, through `_node_for`'s own `is_dir=False` for a
        path that doesn't exist) on a machine missing one of these -- same
        "`keymap.Command.enabled` already greys the menu item out, but a
        real keyboard chord has no menu to grey out" reasoning `_go_back`/
        `_go_forward` already have for firing on an empty stack."""
        self._navigate(self._node_for(path))

    def _new_tab(self, node: Node) -> None:
        """Open `node` in a new tab after the active one, and switch to it."""
        ensure_loaded(node, show_hidden=self.show_hidden)
        self._report_load_error(node)
        at = self.active_tab + 1
        self.open.insert(at, node)
        self.back.insert(at, [])
        self.forward.insert(at, [])
        self.model.view_modes.insert(at, "list")
        self.model.tab_column_overrides.insert(at, dict(self.column_overrides))
        self._apply_folder_view(node, tab=at)  # before `active_tab` moves -- see that method's own doc
        self.active_tab = at
        self._set_selected_file(None)
        self.table_focus = True

    def _tree_capacity(self) -> int:
        """Painted rows that fit in the body's row band: the app's measured
        viewport height less the two chrome rows above/below it -- the menu
        bar row and the bottom status line, each `chrome_line_height` tall
        -- converted into row units via `line_height`. No `padding_rows`
        term any more: `_BODY_PADDING`'s own doc is the `y=0.0` half of
        why -- `fm:split`'s inset is horizontal-only now, so it never
        costs a row top or bottom. The menu bar and status bar are each a
        `Column` child of their own fixed `size`, not a `Split` pane, so
        unlike a `Split` (which always reserves a whole extra row for its
        own drag-handle divider on the TUI, on top of whatever its two
        panes get) neither one costs anything beyond its own one row.
        Reads the cached metrics `__init__` measured from `self.app`
        itself (`viewport`/`line_height`/`chrome_line_height`/
        `char_width`) rather than guessing from the constructor's
        `height` argument. Named for the tree, its first caller, but the
        details and preview panes sit in that same vertical band (the
        nested detail/preview split is side-by-side, not stacked) so this
        doubles as their row capacity too -- `_preview_content_capacity`
        derives the preview's own (smaller, for its header and that
        split's own divider) line cap from it."""
        chrome_rows = (3 if self.show_path_bar else 2) * self._chrome_line_height / self._line_height
        return max(1, int(self._viewport_height / self._line_height - chrome_rows))

    def _tree_painted_capacity(self) -> int:
        """Rows the tree itself actually paints, as distinct from the shared
        row band `_tree_capacity` measures. `TreeStyle.bordered` insets the
        tree's own viewport by `_TREE_BORDER_INSET` on *every* edge (top and
        bottom, not just the left/right `_hover_anchor_and_payload` corrects
        for), so the tree loses one painted row at each end -- two rows total --
        that `_tree_capacity` doesn't know about because the details and
        preview panes it also serves aren't bordered. Only `_scroll_to_cursor`
        should use this; `_tree_capacity` itself must stay unbordered-sized
        for its other callers."""
        return max(1, self._tree_capacity() - 2 * int(_TREE_BORDER_INSET))

    def _preview_content_capacity(self) -> int:
        """Rows available for the preview's own `text_display` content: two
        fewer than the shared row band `_tree_capacity` measures -- one for
        the one-line header above it, one for that header's own split
        divider (a split reserves a row for its divider on top of whatever
        its two panes get, same as the outer split's divider shows up as
        its own screen row beyond the chrome/status panes it separates).
        See `_preview_pane`'s own doc for the matching split math."""
        return max(1, self._tree_capacity() - 2)

    def _refresh_preview(self) -> None:
        """Rebuild the cached preview-pane leaf from `self.selected_file`.
        Reading, decoding and line-splitting a file is I/O, and every other
        piece of state `_render` reads is computed here in the handler, not
        inside the render callback itself (the native backends in particular
        repaint far more often than the TUI) -- so this runs once, whenever
        the selection changes, rather than every frame."""
        self._preview_leaf = preview_leaf(self.selected_file, capacity=self._preview_content_capacity())

    def _refresh_quick_look(self) -> None:
        """Repaints the Quick Look overlay (#81, `views.preview`) from
        whatever `selected_file` is right now -- a no-op while it isn't
        open. Called from `_toggle_quick_look` below, from every place
        `_refresh_preview` already is (`_set_selected_file`/
        `_set_selection`, so Up/Down/a click/a multi-select extension all
        keep the overlay in sync the same way they already keep the side
        pane in sync), and from `_quick_look_cycle`'s own Left/Right."""
        if not self.quick_look_open:
            return
        self.actions.show_overlay(*preview.quick_look_overlay(self))

    def _toggle_quick_look(self) -> None:
        """Space with the type-ahead buffer empty (#81, `_type_select`'s
        own doc): opens a large floating preview of `selected_file`, or
        closes the one already up. No-ops on an empty selection -- nothing
        to preview, so toggling it open would show no more than the
        overlay's own "No file selected." placeholder for no reason.

        Built as a non-focusable popover (`views.preview.quick_look_overlay`'s
        own doc), so real engine focus never leaves the details grid while
        it's open -- Up/Down keep landing on its own `RowSelected` the
        whole time, exactly as before this existed.

        The engine dismisses a non-focusable popover on Escape or an
        outside click by itself, with no event to react to (confirmed
        empirically against the installed build -- the same "the engine's
        own modal capture claims it first" story `_on_key`'s own "Escape"
        branch doc already tells for every other overlay this app opens).
        `quick_look_open` can go stale `True` after one of those (closed
        on screen, still "open" here) until the next Space press notices
        and reopens it instead of actually closing anything -- a known
        one-extra-press gap, not a crash: nothing reads `quick_look_open`
        for anything riskier than "should a selection change repaint the
        overlay"."""
        if not self.quick_look_open and self.selected_file is None:
            return
        self.quick_look_open = not self.quick_look_open
        if self.quick_look_open:
            self._refresh_quick_look()
        else:
            self.actions.dismiss_overlay("float")

    def _quick_look_cycle(self, delta: int) -> None:
        """Left (`delta=-1`)/Right (`delta=1`) while Quick Look is open and
        more than one row is highlighted (#81): step `selected_file`
        through the existing multi-selection (`selected_files`, in its own
        order) without touching the highlight itself, wrapping at either
        end -- Finder's own Quick Look "index sheet" browsing. A single
        selection has nothing to cycle through, so callers only reach here
        once `len(selected_files) > 1` (`_on_key`'s own guard)."""
        files = self.selected_files
        current = next((i for i, c in enumerate(files) if c is self.selected_file), 0)
        self.selected_file = files[(current + delta) % len(files)]
        self._refresh_preview()
        self._refresh_quick_look()

    def _set_selected_file(self, node: Node | None) -> None:
        """The one place a single-row selection is assigned, so the cached
        preview leaf above never goes stale. Also collapses any multi-row
        highlight `_set_selection` (#48) built up back down to just this
        one row (or none) -- every call site here predates #48 (a click
        with no modifier, Up/Down navigation, a tab switch, losing the
        node a selection pointed at...) and keeps reading as a plain single
        selection, exactly as before #48 existed."""
        self.selected_file = node
        self.model.selected_files = [node] if node is not None else []
        self._refresh_preview()
        self._refresh_quick_look()

    def _set_selection(self, nodes: list[Node]) -> None:
        """A `DataTableEvent::SelectionSet` (#48): a Ctrl/Cmd or Shift
        multi-select grew or shrank the highlighted set to exactly `nodes`,
        in the engine's own resolved order. `selected_file` -- what the
        preview pane and every still-single-target action (Rename,
        Enter-to-open) read -- becomes `nodes`'s own last entry, the same
        "most recently toggled/extended into the set" row Finder keeps
        showing in a single-file Get Info while several rows are
        highlighted. An empty `nodes` (every row toggled back off) clears
        the selection, same as `_set_selected_file(None)`."""
        self.selected_file = nodes[-1] if nodes else None
        self.model.selected_files = list(nodes)
        self._refresh_preview()
        self._refresh_quick_look()

    def _on_selection_set(self, indices: list[int]) -> None:
        """`DataTableEvent::SelectionSet` (#48): a Ctrl/Cmd or Shift click,
        a Shift+Up/Down/Home/End/PageUp/PageDown extension, Ctrl/Cmd+A, or
        Ctrl+Space/Insert grew or shrank the details table's own
        multi-selection to `indices` -- absolute into the active tab's full
        filtered+sorted row list, the same list `_row_id_for_idx` resolves
        a single `idx` against (`DataTable.items_window`'s own doc: every
        row index in one of its events is already absolute, windowed or
        not). The table only reports this while it has engine focus, same
        as `RowSelected`'s own arrow-key case, so moving focus there first
        mirrors `_select_detail`'s own bookkeeping."""
        if not self.open:
            return
        self.table_focus = True
        children = self._visible_children(self.open[self.active_tab])
        nodes = [children[i] for i in indices if 0 <= i < len(children)]
        self._set_selection(nodes)

    def _selection_candidates(self) -> list[Node]:
        """Every row the multi-select highlight covers that's still
        actually listed in the folder being browsed, in selection order --
        the multi-row counterpart to `_delete_candidate`'s single node
        (#48), read by the context menu, Get Info, Duplicate, Copy and Move
        to Trash. A plain click/arrow-key move leaves `selected_files`
        holding just the one row `_set_selected_file` already collapsed it
        to, so this returns exactly `[_delete_candidate()]` for every
        pre-#48 single-selection call site -- same "nothing selected means
        nothing to act on" rule, and the same search-result resolution
        through `_resolve_result`."""
        listed = self._listed_nodes()
        # Identity set, not `node not in listed` -- that runs `Node.__eq__`
        # (every field, including `parent`/`children`) for each selected
        # node against each listed one, O(selected x listed); a Ctrl/Cmd+A
        # on a large folder then calls it from every action that reads the
        # full selection.
        listed_ids = {id(c) for c in listed}
        candidates: list[Node] = []
        for node in self.selected_files:
            if id(node) not in listed_ids:
                continue
            resolved = self._resolve_result(node)
            if resolved is not None:
                candidates.append(resolved)
        return candidates

    # --- hover tooltips (see that section's own doc) -------------------------

    def refresh_tooltip_delay(self) -> None:
        """Re-reads `Style.tooltip_delay_ms` off `self.app.qui.style()` into
        `_tooltip_delay_ms` -- VS Code's own 500ms default if that key is
        ever absent or non-positive. `__init__` calls this once up front;
        top-level code that calls `self.app.qui.set_style(...)` afterwards
        (e.g. a test shortening the delay, same real-short-sleep pattern
        `quadraui-py/tests/test_tooltips.py` uses) calls this right after
        to make a later hover observe the new value -- `_on_hover_entered`
        itself cannot read `self.app.qui.style()` fresh every time it arms
        a timer, since it runs from inside a handler, where any further
        call on `self.app.qui` hits the same "already borrowed" wall the
        module doc describes for every other overlay/OS call."""
        delay = self.app.qui.style().get("tooltip_delay_ms")
        self._tooltip_delay_ms = (
            int(delay) if isinstance(delay, (int, float)) and delay > 0 else _DEFAULT_TOOLTIP_DELAY_MS
        )

    def _hover_target_for(self, hit: dict) -> dict | None:
        """The `_hover` target a hit-tested `MouseEntered`'s own `"hit"`
        resolves to, or `None` for a hit this app has no tooltip for (a
        header, a scrollbar, ...). `tree_chevron` folds into the same
        `"tree"` target as `tree_row` -- a pointer crossing a row's own
        expand/collapse triangle on its way across the row is still, to
        the user, hovering that row, not leaving it."""
        kind = hit.get("kind")
        if kind in ("tree_row", "tree_chevron"):
            return {"kind": "tree", "row": hit.get("row")}
        if kind == "data_table_row":
            return {"kind": "details", "row": hit.get("row")}
        return None

    def _on_hover_entered(self, event: dict) -> None:
        """A hit-tested `MouseEntered`. Always bumps `_hover_gen` and hides
        whatever tooltip was showing before -- harmless when nothing was --
        so a timer still in flight for the previous hover can never show a
        stale tooltip once it fires. Arms a fresh delayed `show` only when
        the new hit is one of the two kinds this app has a tooltip for,
        and only where `hover_tooltips_enabled` says a tooltip should show at
        all -- see the "chrome: hover tooltips" section's own doc."""
        target = self._hover_target_for(event.get("hit") or {})
        self._hover_gen += 1
        self._tooltip_visible = False
        self.actions.dismiss_overlay("tooltip")
        self._hover = target
        self._hover_pointer = None
        if target is None or not self.hover_tooltips_enabled:
            return
        self.waker.post_after(
            self._tooltip_delay_ms, {"fm_tooltip": _TOOLTIP_SHOW, "gen": self._hover_gen}
        )

    def _on_hover_left(self, _event: dict) -> None:
        """A hit-tested `MouseLeft`: nothing is hovered anymore, so dismiss
        immediately and invalidate any timer still in flight."""
        self._hover = None
        self._hover_pointer = None
        self._hover_gen += 1
        self._tooltip_visible = False
        self.actions.dismiss_overlay("tooltip")

    def _on_hover_moved(self, event: dict) -> None:
        """Records the pointer's own on-screen position while something is
        hovered -- `_hover_anchor_and_payload`'s details-row case anchors
        off this directly, rather than approximating a `DataTable`'s own
        (backend-owned) scroll offset. Also re-arms the auto-dismiss window
        while a tooltip is actually showing (`_tooltip_visible`), so VS
        Code's "about 5s of no movement" contract is measured from the last
        move, not from when the tooltip first appeared -- holding the
        pointer inside the same row and wiggling it must not dismiss on the
        original schedule. Bumping `_hover_gen` here invalidates whatever
        dismiss timer was already in flight, the same staleness check
        `_on_hover_timer` already does for every other re-arm."""
        if self._hover is None:
            return
        position = event["MouseMoved"]["position"]
        self._hover_pointer = (position["x"], position["y"])
        if self._tooltip_visible and self.hover_tooltips_enabled:
            self._hover_gen += 1
            self.waker.post_after(
                _TOOLTIP_AUTO_DISMISS_MS, {"fm_tooltip": _TOOLTIP_HIDE, "gen": self._hover_gen}
            )

    def _on_hover_timer(self, payload) -> None:
        """A `self.waker.post_after` timer fired, delivered as `{"User":
        payload}` by `QuiApp.step`'s own drain (see this section's doc).
        Stale unless `payload["gen"]` still matches `_hover_gen` -- a hover
        change, or `_on_hover_moved` re-arming the auto-dismiss window,
        since this timer was armed already bumped that counter."""
        if not isinstance(payload, dict) or payload.get("gen") != self._hover_gen:
            return
        kind = payload.get("fm_tooltip")
        if kind == _TOOLTIP_SHOW:
            anchor, tooltip = self._hover_anchor_and_payload()
            if tooltip is None:
                return
            self.actions.show_overlay("tooltip", tooltip, anchor)
            self._tooltip_visible = True
            self.waker.post_after(
                _TOOLTIP_AUTO_DISMISS_MS, {"fm_tooltip": _TOOLTIP_HIDE, "gen": self._hover_gen}
            )
        elif kind == _TOOLTIP_HIDE:
            self._tooltip_visible = False
            self.actions.dismiss_overlay("tooltip")

    def _hover_anchor_and_payload(self) -> tuple[tuple[float, float, float, float] | None, dict | None]:
        """The `(anchor, tooltip)` pair `_on_hover_timer`'s "show" branch
        passes straight to `self.actions.show_overlay("tooltip", ...)` for whatever
        `_hover` currently names -- `(None, None)` if that target has since
        stopped existing (closed tab, filtered-out row, ...), which
        `_on_hover_timer` treats as "nothing to show". See this section's
        own doc for why each anchor is computed the way it is."""
        hover = self._hover
        if hover is None:
            return None, None
        # `_BODY_PADDING` is horizontal-only (`y=0.0`), so there's no
        # top-inset row to add here any more -- only `left_inset`.
        left_inset = _quantise_cols(_PANE_PADDING_PX, self._char_width)
        kind = hover["kind"]
        if kind == "tree":
            _rows, entries = self._sidebar()
            row = hover["row"]
            if row is None or not (0 <= row < len(entries)) or not isinstance(entries[row], Place):
                return None, None  # section headers explain themselves
            node = self._node_for(entries[row].path)
            x = left_inset + _TREE_BORDER_INSET
            y = (
                self._chrome_line_height  # the menu bar row -- a `Column` child, no divider of its own
                + _TREE_BORDER_INSET
                + (row - self.scroll) * self._line_height
            )
            width = max(1.0, self.ratio * self._viewport_width - 2 * _TREE_BORDER_INSET - left_inset)
            return (x, y, width, self._line_height), tooltip_payload("fm:tooltip:tree", node)
        if kind == "details":
            if not self.open:
                return None, None
            folder = self.open[self.active_tab]
            children = self._visible_children(folder)
            row = hover["row"]
            if row is None or not (0 <= row < len(children)):
                return None, None
            node = children[row]
            tree_width = self.ratio * self._viewport_width if self.sidebar_visible else 0.0
            x = left_inset + tree_width
            default_y = self._chrome_line_height + self._line_height
            _x, y = self._hover_pointer or (0.0, default_y)
            second_split_width = self._viewport_width - tree_width
            details_width = (
                second_split_width * details.second_pane_ratio(self)
                if details.second_pane_open(self)
                else second_split_width
            )
            width = max(1.0, details_width)
            return (x, y, width, self._line_height), tooltip_payload("fm:tooltip:details", node)
        return None, None

    def _scroll_to_cursor(self, cursor_index: int, row_count: int) -> None:
        """Advance `scroll` so the cursor row stays within the painted window,
        then clamp it so the last page never leaves a blank gap. The tree is
        declarative -- it renders `rows[scroll..]` -- so without this the view
        never follows the cursor and the scrollbar thumb never moves."""
        capacity = self._tree_painted_capacity()
        if cursor_index < self.scroll:
            self.scroll = cursor_index
        elif cursor_index >= self.scroll + capacity:
            self.scroll = cursor_index - capacity + 1
        self.scroll = max(0, min(self.scroll, max(0, row_count - capacity)))

    def _report_load_error(self, node: Node) -> None:
        """After an `ensure_loaded(node)` that may have just failed: if it
        did, set `self.message` naming the folder and the OS's own reason
        (`load_error_reason`), with a macOS-specific hint appended -- this
        is exactly the shape of failure a sandboxed terminal hits reading
        `~/Documents`/`~/Desktop`/etc on that platform. A no-op when the
        load succeeded (or hasn't been attempted)."""
        if node.load_error:
            reason = node.load_error_reason or "unknown error"
            hint = (
                " (macOS: System Settings → Privacy & Security → Files and Folders)"
                if sys.platform == "darwin"
                else ""
            )
            self.message = f"Can't read {node.path}: {reason}{hint}"

    def _open(self, node: Node | None = None) -> None:
        """`t`: open `node` (default: the selected folder row, else the
        current folder) in a new tab. A file just reports itself."""
        if node is None:
            selected = self.selected_file
            if selected is not None and selected.is_dir and selected in (self.cursor.children or ()):
                node = self._resolve_result(selected)
                if node is None:
                    return
            else:
                node = self._search_root()
        if not node.is_dir:
            self.message = f"{node.name} ({human_size(node.size_bytes)})"
            return
        self._new_tab(node)

    def _reload_node(self, node: Node) -> None:
        """Re-read `node`'s own immediate children fresh from disk --
        shared by `_refresh()` (the active tab's own folder, `r`/the
        active-cursor fs-watch) and `_poll_visible_extras`/
        `_fs_watch_on_tab_switch` (#93: every other watched folder -- an
        expanded outline level, a Miller column, the preview pane's own
        folder-summary target, or a tab reactivated after drifting while
        inactive). `load_children` always replaces every child with a
        brand new `Node`, `expanded=False` and unloaded, so a bare reload
        would silently collapse any outline level nested under `node` (or
        drop a Miller column reading off one of those stale children) --
        for each new child that lines up by path with one of the old
        ones, this carries that old child's `expanded` flag and already-
        loaded `children` across, repointing each carried grandchild's own
        `parent` at the new child in its place, so a deeper expanded level
        (or loaded column) stays exactly as it was. Skips carrying a
        listing that errored (`load_error`) -- that's `children = []` with
        nothing really loaded, and the fresh child deserves its own
        attempt, not a frozen failure. Also rebinds `self.selected_file`/
        `self.model.selected_files` (and the columns-view chain riding on
        `selected_file`) from whichever old child they pointed at onto its
        new replacement by path, or drops the selection if that path is
        gone -- the same drop `_refresh` already does for the active
        cursor's own reload, just reached from inside the shared helper so
        every other caller gets it too. Drops every now-stale tag-color
        cache entry under `node`'s old or new listing (`_tag_color_for`'s
        own cache) and surfaces a load error (`_report_load_error`) the
        same way `_refresh` always has -- neither of those is specific to
        the active tab. Leaves `self.message` alone; `_refresh` (the only
        caller that cares) sets that itself. One exception: if `node` is
        also the preview pane's own target right now (#93 -- it's exactly
        the node `_visible_watch_targets`'s own preview-target branch
        reports), `self._preview_leaf` is rebuilt too -- it's cached from
        `selected_file` at selection time (`_set_selected_file`'s own
        doc), so a reload that leaves the selection itself untouched would
        otherwise leave that cache showing the folder's old item count/
        names forever."""
        old_by_path = {child.path: child for child in node.children or ()}
        stale_paths = set(old_by_path)
        node.children = None
        ensure_loaded(node, show_hidden=self.show_hidden)
        self._report_load_error(node)
        for new_child in node.children or ():
            old_child = old_by_path.get(new_child.path)
            if old_child is None or not (old_child.is_dir and new_child.is_dir):
                continue
            new_child.expanded = old_child.expanded
            if old_child.children is not None and not old_child.load_error:
                new_child.children = old_child.children
                for grandchild in new_child.children:
                    grandchild.parent = new_child
        self._rebind_stale_selection(old_by_path, node.children or ())
        # A Finder tag set outside this app (or outside this session) has
        # nothing to do with the directory listing itself, so nothing else
        # here would notice it -- drop every child's cached tag color
        # (`_tag_color_for`'s own cache) so the next render re-reads it
        # instead of showing whatever was true before this reload.
        for path in stale_paths | {child.path for child in node.children or ()}:
            self._tag_cache.pop(path, None)
        if node is self.selected_file:
            self._refresh_preview()

    def _rebind_stale_selection(self, old_by_path: dict[Path, Node], new_children: "list[Node] | tuple[Node, ...]") -> None:
        """`_reload_node`'s own helper: `selected_file`/`selected_files`
        may be holding one of `node`'s *old* direct children -- the exact
        `Node` object `old_by_path` maps by path, now replaced in
        `node.children` by a fresh one of the same path. Repoint the
        selection at that fresh replacement, or clear it if the path is
        gone, so neither is left pointing at a `Node` orphaned from the
        tree (the regression this guards: in columns view, the column
        chain reads straight off `selected_file`'s own `parent` pointers --
        `views/columns.py`'s `_column_chain` -- so an orphaned selection
        there paints the wrong row highlighted one column up while the
        next column still shows the orphan's own stale listing). A no-op
        for a selection that isn't one of `node`'s old children at all --
        this only ever touches entries this exact reload actually
        replaced, which is also why this is the *only* place that drops a
        stale selection after a reload: a cruder "is it still a direct
        child of the node I just reloaded" check in the caller would
        wrongly clear a selection that lives in a deeper column (Miller
        view can select several levels below `node`) even though this
        already repointed it correctly above."""
        new_by_path = {child.path: child for child in new_children}

        def rebind(candidate: Node | None) -> Node | None:
            if candidate is None or old_by_path.get(candidate.path) is not candidate:
                return candidate
            return new_by_path.get(candidate.path)

        rebound = rebind(self.model.selected_file)
        selection_changed = rebound is not self.model.selected_file
        if selection_changed:
            self.model.selected_file = rebound
        rebound_files = [f for f in (rebind(f) for f in self.model.selected_files) if f is not None]
        if rebound_files != self.model.selected_files:
            self.model.selected_files = rebound_files
        if selection_changed:
            # Same post-selection-change refresh `_set_selected_file` always
            # runs -- otherwise the preview pane's own cached leaf
            # (`_preview_leaf`) and the Quick Look overlay (if open) would
            # keep showing whatever the orphaned `Node` used to say even
            # though the selection itself now correctly reads as cleared or
            # repointed.
            self._refresh_preview()
            self._refresh_quick_look()

    def _refresh(self) -> None:
        node = self.cursor
        search = _search_of(node)
        if search is not None:
            self._run_search(node, search.query, search.scope, search.root)
            return
        virtual = _virtual_of(node)
        if virtual is not None:
            self._run_virtual_listing(node, virtual.label, virtual.kind, virtual.tag)
            return
        # `_reload_node` already drops (or repoints) a selection that was
        # one of `node`'s own old children (`_rebind_stale_selection`) --
        # a plain "is it still in `node.children`" check here on top of
        # that would be wrong in columns view, where `selected_file` can
        # be several levels below `node`, not just a direct child of it.
        self._reload_node(node)
        if not node.load_error:
            self.message = f"reloaded {node.name or node.path}"

    def _close_tab(self, index: int) -> None:
        """Close tab `index` -- unless it's the last one: like Explorer's,
        the window always browses somewhere."""
        if not (0 <= index < len(self.open)):
            return
        if len(self.open) == 1:
            self.message = "the last tab stays open"
            return
        self._cancel_listings_in([self.open[index], *self.back[index], *self.forward[index]])
        del self.open[index], self.back[index], self.forward[index], self.model.view_modes[index]
        del self.model.tab_column_overrides[index]
        if self.active_tab > index or self.active_tab >= len(self.open):
            self.active_tab = max(0, self.active_tab - 1)  # setter already marks #83's settings dirty
        else:
            self._mark_settings_dirty()  # the closed tab still has to drop out of the persisted list

    def _reorder_tabs(self, from_index: int, to_index: int) -> None:
        """`chrome.tab_bar`'s own `on_reorder`: a tab drag completed
        (`TabReordered`). Moves every one of the five parallel per-tab
        lists (`open`, `back`, `forward`, `model.view_modes`,
        `model.tab_column_overrides`) the same way
        `_close_tab` keeps them in lockstep, then slides `active_tab`
        along with whichever tab it was pointing at -- the same index
        math a plain list element move needs regardless of what the
        element itself is, so the active tab stays the active tab even
        though its own index just changed under it."""
        n = len(self.open)
        if not (0 <= from_index < n) or not (0 <= to_index < n) or from_index == to_index:
            return
        for lst in (self.open, self.back, self.forward, self.model.view_modes, self.model.tab_column_overrides):
            lst.insert(to_index, lst.pop(from_index))
        active = self.active_tab
        if active == from_index:
            active = to_index
        elif from_index < active <= to_index:
            active -= 1
        elif to_index <= active < from_index:
            active += 1
        self.active_tab = active

    def _next_tab(self) -> None:
        """Ctrl-Tab/Ctrl-PageDown/⌘⇧] (`fm:accel:next_tab`): cycle to the
        next tab, wrapping past the last one. A no-op with one tab open."""
        if len(self.open) > 1:
            self.active_tab = (self.active_tab + 1) % len(self.open)

    def _prev_tab(self) -> None:
        """Ctrl-Shift-Tab/Ctrl-PageUp/⌘⇧[ (`fm:accel:prev_tab`): the same
        cycle, backwards."""
        if len(self.open) > 1:
            self.active_tab = (self.active_tab - 1) % len(self.open)

    def _select_tab(self, index: int) -> None:
        """Alt-1..9, TUI only (`fm:accel:select_tab_N`): jump straight to
        the 0-based tab `index` if it exists, a no-op otherwise -- e.g.
        Alt-9 on a 3-tab window."""
        if 0 <= index < len(self.open):
            self.active_tab = index

    def _request_quit(self) -> None:
        """Ctrl-Q/⌘Q (`fm:accel:quit`) and the tray's own Quit item
        (`_on_menu_item`'s `TRAY_MENU_QUIT_ID` branch): ask the real
        run loop to unwind. `_handle` cannot raise `_Quit` mid-dispatch (a
        handler runs inside the engine's own borrow), so this only records
        the intent; `_after_event` is what actually raises it, once
        `self._real_run` is set (`_wrap_quit`'s own doc). Also flushes #83's
        settings right away, bypassing `_mark_settings_dirty`'s own
        debounce gate -- whatever changed right before this fires must
        not wait on it with no later event left to flush it for real."""
        self._quit_requested = True
        self._flush_settings()

    def _show_help(self) -> None:
        """F1 (`fm:accel:help`): a modal `message_dialog` listing every
        command in `keymap.COMMANDS` with its own TUI chord
        (`Command.tui_display()`) -- the acceptance bar this app's own
        issue set for the help overlay. A menu's shortcut hint reads the
        same table a different way (`views/chrome.py`'s `key_equivalent`,
        resolved for `keymap.context()`); this always shows the TUI
        column regardless of context, since that is the one column every
        host can act on from a real terminal, this dialog included. Drops
        real focus to `_NO_FOCUS_ID` first: wide and tall enough (every
        command, two columns) that a `DataTable` behind it still holding
        real engine focus corrupts its own text layout by painting its own
        left border straight through the dialog on top of it -- the same
        risk `_request_hidden_rename_confirm`/`_request_delete` each guard
        against for their own body text (Get Info's own panel, #209, is no
        longer a dialog, so `_request_get_info` no longer needs this).
        `_on_dialog_resolved` hands focus back to the grid once the dialog
        closes."""
        self.actions.set_focus(_NO_FOCUS_ID)
        lines = [f"{cmd.label}: {cmd.tui_display()}" for cmd in keymap.COMMANDS]
        self.actions.show_overlay(
            "message_dialog",
            {
                "title": "Keyboard Shortcuts",
                "body": "\n".join(lines),
                "buttons": [{"id": "ok", "label": "OK", "is_default": True, "is_cancel": True}],
            },
        )

    def _show_about(self) -> None:
        """Help > About quadrafiles (#85): a modal `message_dialog` naming
        the app and its installed version, the same `_NO_FOCUS_ID`/
        `show_overlay("message_dialog", ...)` shape `_show_help` already
        uses -- there's no richer "About box" this app's own issue tracker
        asks for beyond that."""
        self.actions.set_focus(_NO_FOCUS_ID)
        self.actions.show_overlay(
            "message_dialog",
            {
                "title": "About quadrafiles",
                "body": f"quadrafiles {__version__}\nA cross-backend file manager built on quadraui.",
                "buttons": [{"id": "ok", "label": "OK", "is_default": True, "is_cancel": True}],
            },
        )

    def _toggle_preview(self) -> None:
        """The View menu's Hide/Show Preview: show/hide the preview pane
        (its header and content both). `preview_ratio` is left untouched
        either way, so re-showing it restores the same divider position it
        had before."""
        if self.view_mode == "gallery":
            # Gallery's second pane is the inspector (`views.inspector`),
            # not the side preview -- the large preview already is the
            # picture -- so the same View menu item/`p` key toggles that.
            self.gallery_inspector_visible = not self.gallery_inspector_visible
            return
        self.preview_visible = not self.preview_visible

    def _toggle_sidebar(self) -> None:
        """View > Hide/Show Sidebar. `ratio` is left untouched either way,
        the same `preview_ratio`-survives-a-hide story `_toggle_preview`
        already has. Hiding it while it holds key focus hands focus back
        to the list -- `_on_key`'s own guards stop it being handed there
        again while hidden, but can't retroactively fix focus that was
        already there the moment this runs."""
        self.sidebar_visible = not self.sidebar_visible
        if not self.sidebar_visible:
            self.table_focus = True

    def _toggle_show_hidden(self) -> None:
        """Alt-./View > Show Hidden Files (#75): flip `Model.show_hidden`
        (global, as in Finder) and reload the active tab's own folder so
        its listing reflects the new value right away -- the same
        `_refresh()` a manual reload runs. Any other tab (or a sidebar
        place/tree node already loaded) picks up the new value the next
        time something actually reloads it, not immediately: there is no
        whole-tree re-list here, the same narrow "only the folder being
        looked at right now" scope `_refresh()`/`enable_fs_watch` already
        have."""
        self.show_hidden = not self.show_hidden
        self._refresh()

    def _toggle_show_extensions(self) -> None:
        """View > Show Filename Extensions (#75): flip `Model.
        show_extensions`. Pure rendering (`views.details.details_table`'s
        own `_display_name`) -- no reload needed, unlike `show_hidden`."""
        self.show_extensions = not self.show_extensions

    def _resync_sort_col(self, folder: Node, col_id: str | None) -> None:
        """Keeps `self.sort_col` pointing at the same column `col_id`
        named right before a column-visibility toggle or reorder (#207,
        `_toggle_column_visibility`/`_move_column`) changed what
        `_resolved_column_ids` returns for `folder`. `sort_col` is a
        *position*, not a column id (`Model.sort_col`'s own doc) -- hiding/
        showing/moving a column ahead of it would otherwise leave the sort
        arrow (and the next header click's own column) silently pointing
        at whatever other column ends up at that same position instead.
        Falls back to Name (position 0) when `col_id` is `None` (nothing
        valid was sorted before) or just got hidden out of the list."""
        column_ids = _resolved_column_ids(self, folder)
        self.sort_col = column_ids.index(col_id) if col_id in column_ids else 0

    def _toggle_column_visibility(self, col_id: str) -> None:
        """The column-picker's own checkbox (#207, `overlays.
        column_menu_items`'s `"column:<id>"` id, reached from both the
        background context menu's "Columns" submenu and the View menu's
        "Show View Options" one): flips `col_id` in/out of `Settings.
        hidden_columns` -- global, not per-folder (`FolderView.
        hidden_columns` stays `None`, "no override", for every folder --
        same "otherwise globally" fallback the issue's own full scope
        describes for a folder Finder doesn't remember a view for) --
        and persists it right away, same `_mark_settings_dirty` debounce
        every other #83 setting already uses. No reload needed (pure
        rendering, same reason `_toggle_show_extensions` needs none) --
        `views.details._resolved_columns_for` reads `self._settings` fresh
        every frame. `col_id` is never `"name"` in practice (`overlays.
        _COLUMN_TITLES` never lists it, #205's own "Name (fixed)" rule),
        but a `KeyError`-free no-op either way: `Settings.hidden_columns`
        is a plain `frozenset`, happy to hold an id nothing ever reads
        back out through `_resolved_column_ids` (Name is always first,
        unconditionally, regardless of what's in this set)."""
        folder = self.cursor
        sorted_col_id = self._active_sort_column_id()
        hidden = set(self._settings.hidden_columns)
        hidden.symmetric_difference_update({col_id})
        self._settings.hidden_columns = frozenset(hidden)
        self._mark_settings_dirty()
        self._resync_sort_col(folder, sorted_col_id)

    def _active_sort_column_id(self) -> str | None:
        """The column id `self.sort_col` currently names in the active
        tab's own resolved list, or `None` if it's out of range (a stale
        value from before a reload shrank the list) -- the "what was
        sorted before this changes the list" snapshot `_toggle_column_
        visibility`/`_move_column` both take right before they do."""
        column_ids = _resolved_column_ids(self, self.cursor)
        return column_ids[self.sort_col] if 0 <= self.sort_col < len(column_ids) else None

    def _can_move_column(self, delta: int) -> bool:
        """Whether View > Show View Options > "Move Column Left"/"Right"
        (#207, `delta=-1`/`1`) would actually move anything: the column
        `self.sort_col` currently names has to be a real, reorderable
        column (not Name or the search-only Where, neither of which is
        ever in `settings.COLUMN_IDS`) with a same-direction visible
        neighbor to swap with -- the same visible-neighbor lookup
        `_move_column` itself does, just without committing it. Backs
        both the View menu item's own `enabled=` and `fm:accel:
        column_move_left`/`_right`'s own `Command.enabled`."""
        folder = self.cursor
        col_id = self._active_sort_column_id()
        if col_id not in COLUMN_IDS:
            return False
        order = resolved_column_order(self._settings, str(folder.path))
        hidden = resolved_hidden_columns(self._settings, str(folder.path))
        visible_order = [c for c in order if c not in hidden]
        if col_id not in visible_order:
            return False
        new_idx = visible_order.index(col_id) + delta
        return 0 <= new_idx < len(visible_order)

    def _move_column(self, delta: int) -> None:
        """View > Show View Options > "Move Column Left"/"Right" (#207,
        `delta=-1`/`1`): the menu-driven stand-in for a real header drag
        (`overlays.column_menu_items`'s own doc on why there's no direct
        one yet) -- swaps whichever column `self.sort_col` currently names
        with its nearest *visible* neighbor in that direction, within the
        active tab's own folder's resolved `column_order` (global, same
        "no per-folder override" choice `_toggle_column_visibility`
        makes). Swapping against the nearest visible neighbor, not merely
        the adjacent slot in the full (hidden-included) order list, is
        what makes a repeated Move Left/Right actually walk the column one
        step at a time through whatever's currently on screen, even with a
        hidden column sitting between them in the full list. A no-op
        (`_can_move_column` is what the menu item's own `enabled=` checks
        first) when `self.sort_col` doesn't currently name a real,
        reorderable column, or that column has no neighbor to swap with in
        this direction."""
        folder = self.cursor
        col_id = self._active_sort_column_id()
        if col_id not in COLUMN_IDS:
            return
        order = list(resolved_column_order(self._settings, str(folder.path)))
        hidden = resolved_hidden_columns(self._settings, str(folder.path))
        visible_order = [c for c in order if c not in hidden]
        if col_id not in visible_order:
            return
        new_idx = visible_order.index(col_id) + delta
        if not (0 <= new_idx < len(visible_order)):
            return
        neighbor_id = visible_order[new_idx]
        i, j = order.index(col_id), order.index(neighbor_id)
        order[i], order[j] = order[j], order[i]
        self._settings.column_order = tuple(order)
        self._mark_settings_dirty()
        self._resync_sort_col(folder, col_id)

    def _set_view_mode(self, mode: str) -> None:
        """View menu's "as Icons"/"as List"/"as Columns"/"as Gallery"
        items, and Cmd/Ctrl-1..4 (#49, #129): switch the *active tab's
        own* `view_mode` to `mode` -- per-tab (`Model.view_modes`), so
        this never touches any other open tab's layout. The engine focus
        target itself changes between "list" and "icons" too
        (`_grid_widget_id`'s own doc on why they're two different ids),
        so `_focus_grid` below moves real focus onto the new one right
        away for that switch as well, same as a tab switch does.
        Switching into "columns" loads every
        folder `columns._column_chain` would otherwise paint a column for
        but was never `ensure_loaded` -- list/gallery never need a
        selected directory's own children loaded, only an opened one's
        (`_navigate`'s own guarantee), so a row selected (not yet opened)
        before this switch would otherwise paint an empty column until
        something else happened to load it. Also resets
        `column_focus_depth` to `_DEEPEST_COLUMN_DEPTH` on the way in: a
        stale value left over from a previous columns session could
        otherwise still fall in range of the freshly switched-in chain and
        point focus at the wrong column. A no-op if `mode` is already the
        active mode, so a repeated Cmd-4/menu click on the mode already
        showing never re-triggers the columns-only load/focus-reset work
        above."""
        if mode == self.view_mode:
            return
        self.view_mode = mode
        self._gallery_scroll_anchor = None  # re-reveal the selection on the first gallery frame
        if mode != "columns":
            self._lift_selection_to_browsed_folder()
        if mode == "gallery":
            self._ensure_gallery_selection()
        if mode == "columns":
            self.column_focus_depth = _DEEPEST_COLUMN_DEPTH
            for node in columns._column_chain(self):
                if not node.is_dir:
                    break
                ensure_loaded(node, show_hidden=self.show_hidden)
                self._report_load_error(node)
                if node.load_error:
                    break
        self._focus_grid()

    def _lift_selection_to_browsed_folder(self) -> None:
        """Columns view can select a file several folders below the browsed
        one; every other view only lists the browsed folder's own children,
        so a selection left that deep would point at a row nobody can see
        (the gallery would preview it while its inspector described the
        folder). Move it up to the ancestor that *is* listed -- Finder keeps
        the top-level folder selected when you leave Columns."""
        node = self.selected_file
        if node is None or node.parent is self.cursor:
            return
        while node is not None and node.parent is not self.cursor:
            node = node.parent
        self._set_selected_file(node)

    def _ensure_gallery_selection(self) -> None:
        """Gallery view always has something selected (Finder's own
        behaviour -- otherwise the large preview/inspector would sit on a "No
        file selected" placeholder over a huge empty area): with nothing
        selected in the active tab's own browsed folder, select its first
        item. A no-op outside Gallery, with an empty/unreadable folder, or
        while a rename/filter edit is in progress."""
        if self.view_mode != "gallery" or self.selected_file is not None or self.edit_mode is not None:
            return
        if not self.open or self.cursor.load_error:
            return
        children = self._visible_children(self.cursor)
        if children:
            self._set_selected_file(children[0])

    def _move_gallery_selection(self, delta: int) -> None:
        """Left (`delta=-1`)/Right (`delta=1`) while the gallery's own
        filmstrip conceptually holds focus (#129, `view_mode == "gallery"`
        -- there is no real engine widget to hold it, see `_focus_grid`'s
        own doc): move `selected_file` one item along `fm.cursor`'s own
        (filtered+sorted) child list. Clamped at either end, never a
        wraparound -- the same convention `_move_column_focus` already
        follows for Miller columns. Nothing selected yet lands on the
        first item either direction, same as `gallery._selected_index`
        returning `None` for it; `current` is found by identity, not
        `Node.__eq__`, for the same O(1)-vs-O(rows) reason #48's own
        selection-highlight fix already applies throughout this module."""
        children = self._visible_children(self.cursor)
        if not children:
            return
        current = next((i for i, c in enumerate(children) if c is self.selected_file), -1)
        new_idx = max(0, min(len(children) - 1, current + delta))
        self._set_selected_file(children[new_idx])

    def _select_column(self, folder: Node, idx: int, depth: int) -> None:
        """A Miller-column `List`'s own `SelectionChanged` (#50): clicking,
        or arrow/`j`/`k`-moving the keyboard selection, onto row `idx` of
        the column painting `folder`'s own children drills into it --
        loading its children (so the next render paints them as the next
        column) if it's a directory, or just previewing it
        (`_set_selected_file`, same as a List-view click) if it's a file.
        Any column deeper than this one is dropped for free: the whole
        column chain is read back off `selected_file`'s own `Node.parent`
        links (`columns._column_chain`), so pointing that at a sibling
        here already stops it reaching whatever used to be selected
        further in.

        Pins `column_focus_depth` to `depth` -- the column that actually
        sent this event -- *before* `table_focus = True` fires
        `_focus_grid`: setting `table_focus` first and pinning after (the
        order this used to run in) let `_focus_grid` read
        `columns.focus_id` off the *previous* frame's selection, one event
        behind the row just picked, which sent engine focus to whatever
        used to be the deepest column instead of back to this one --
        breaking a keyboard walk down a column of folders after the first
        step. Pinning before means `focus_id` already sees where this
        event landed, every time."""
        children = self._visible_children(folder)
        if not (0 <= idx < len(children)):
            return
        node = children[idx]
        self.column_focus_depth = depth
        self.table_focus = True
        if node.is_dir:
            ensure_loaded(node, show_hidden=self.show_hidden)
            self._report_load_error(node)
        self._set_selected_file(node)

    def _activate_column(self, folder: Node, idx: int, depth: int) -> None:
        """A Miller-column `List`'s own `ItemActivated`/`ItemDoubleClicked`
        (Enter once it has engine focus, or a double-click): the same
        "open this row" `_activate_detail` gives a List-view double-click
        -- a file queues opening with the OS's default app, a directory
        becomes the active tab's own browsed folder (Explorer-style "open
        in place"), collapsing every column back down onto it (`_navigate`
        resets `column_focus_depth` on its own). Activating a file instead
        pins focus to `depth`, same reasoning as `_select_column`'s own
        doc -- it's still the same column that sent the event."""
        children = self._visible_children(folder)
        if not (0 <= idx < len(children)):
            return
        node = children[idx]
        if node.is_dir:
            self._navigate(node)
            self.table_focus = True
        else:
            self.column_focus_depth = depth
            self.table_focus = True
            self._set_selected_file(node)
            self.message = f"opening {node.name} ({human_size(node.size_bytes)})"
            self._open_selected_file(node)

    def _move_column_focus(self, delta: int) -> None:
        """Left (`delta=-1`)/Right (`delta=1`) while a Miller column holds
        engine focus (#50): move the pin one column shallower/deeper
        without touching any selection -- Finder's own column-view
        behaviour, and the only way to get back to a shallower column with
        the keyboard alone now that each column keeps its own real engine
        focus (`_select_column`'s own doc) instead of it always sitting on
        the deepest one. Clamped the same way `columns.focused_depth`
        clamps a stale pin -- moving left of column 0 or right of the
        deepest column is a no-op, not a wraparound."""
        last = len(columns._column_folders(self)) - 1
        current = columns.focused_depth(self)
        self.column_focus_depth = max(0, min(last, current + delta))
        self.table_focus = True

    def _menu_bar_activate(self, item_id: str) -> None:
        """`chrome._menu_bar`'s own `on_activate`: the engine's callback
        registry claims every `MenuActivated` for this bar's items ahead
        of `_handle`/`_dispatch` (`App._dispatch`'s own registry lookup),
        so -- like `chrome.address_bar`'s `on_segment_click` -- this is
        the one place that must run the post-dispatch work `_after_event`
        does (native-chrome priming, the window-title resync, the quit
        check) that a claimed-by-registry event never reaches any other
        way."""
        self._on_menu_activated(item_id)
        self._after_event()

    def _on_status_segment_click(self, clicked_id: str) -> None:
        """`chrome.status_leaf`'s own `on_segment_click` (#197): the
        status bar's only clickable segment is the progress gauge
        (`chrome.TASKS_GAUGE_ACTION`, painted only while a job is
        running), so this is the one branch there is -- same
        `_after_event` tail call `_menu_bar_activate`'s own doc gives for
        the same reason (the engine's callback registry claims a
        `SegmentClicked` ahead of `_handle`/`_dispatch`, so nothing else
        runs it)."""
        if clicked_id == TASKS_GAUGE_ACTION:
            self._open_tasks_overlay()
        self._after_event()

    def _open_tasks_overlay(self) -> None:
        """Show Tasks (#197): a `context_menu`-shaped overlay listing
        every background copy/move/duplicate/trash job still running
        (`overlays.tasks_overlay_items`'s own doc), each row its own
        Cancel. Opened only from the gauge's own click, and the gauge
        itself only ever paints while `self._task_engine.running()` is
        non-empty, so there's always at least one row by the time this
        runs -- no empty-overlay case to special-case here."""
        items = overlays.tasks_overlay_items(self)
        if not items:
            return
        self.actions.show_overlay("context_menu", {"items": items}, (2.0, 2.0, 0.0, 0.0))

    def _cancel_task(self, task_key: str) -> None:
        """`"cancel_task:<id>"` (`overlays.tasks_overlay_items`'s own row
        id): sets `Task.cancel` -- Child 1's own cancel hook
        (`tasks.TaskEngine`'s module doc) -- on whichever still-running
        task this is, matched by `id(task)` since a `Task` carries no id
        of its own. A no-op if the job already finished between the
        overlay painting and this click landing (a fast job, a slow
        click) -- there is nothing left to cancel."""
        for task in self._task_engine.running():
            if str(id(task)) == task_key:
                task.cancel.set()
                return

    def _on_menu_activated(self, item_id: str) -> None:
        """An actual menu-bar item was chosen (not a parent whose own
        click just opens/closes its submenu -- that never reaches
        `on_activate` at all, see `MenuBar`'s own doc). Every branch
        reuses the exact handler the context menu/a plain key already
        calls for the same action -- the menu bar is one more door to it,
        never a second implementation. Edit > Copy acts on
        `_selection_candidates()` (the full selection, #48), same as the
        context menu's own Copy; Edit > Paste can't fire at all while
        `chrome._menu_bar` left it disabled (an empty clipboard), so this
        never has to re-check that itself. Edit > Copy as Pathname (#191)
        is the same `_selection_candidates()` shape as Copy, just handed
        to `_copy_as_pathname_many` instead."""
        if item_id == MENU_FILE_NEW_FOLDER_ID:
            self._new_folder()
        elif item_id == MENU_FILE_NEW_TAB_ID:
            self._open()
        elif item_id == MENU_FILE_OPEN_ID:
            self._open_table_selection_or_cursor()
        elif item_id == MENU_FILE_CLOSE_TAB_ID:
            self._close_tab(self.active_tab)
        elif item_id == MENU_FILE_GET_INFO_ID:
            self._request_get_info_many(self._selection_candidates())
        elif item_id == MENU_FILE_RENAME_ID:
            self._start_rename(self._delete_candidate())
        elif item_id == MENU_FILE_DUPLICATE_ID:
            self._duplicate_many(self._selection_candidates())
        elif item_id == MENU_FILE_TRASH_ID:
            self._request_delete_many(self._selection_candidates())
        elif item_id == MENU_FILE_FIND_ID:
            self._start_search()
        elif item_id == MENU_EDIT_UNDO_ID:
            self._undo()
        elif item_id == MENU_EDIT_REDO_ID:
            self._redo()
        elif item_id == MENU_EDIT_COPY_ID:
            self._copy_many(self._selection_candidates())
        elif item_id == MENU_EDIT_PASTE_ID:
            self._paste()
        elif item_id == MENU_EDIT_COPY_AS_PATHNAME_ID:
            self._copy_as_pathname_many(self._selection_candidates())
        elif item_id == MENU_VIEW_SIDEBAR_ID:
            self._toggle_sidebar()
        elif item_id == MENU_VIEW_PREVIEW_ID:
            self._toggle_preview()
        elif item_id == chrome.MENU_VIEW_PATH_BAR_ID:
            self.show_path_bar = not self.show_path_bar
        elif item_id == MENU_VIEW_HIDDEN_ID:
            self._toggle_show_hidden()
        elif item_id == MENU_VIEW_EXTENSIONS_ID:
            self._toggle_show_extensions()
        elif item_id.startswith("column:"):
            # The View menu's own "Show View Options" submenu (#207,
            # `chrome._menu_bar`'s own doc) -- the same checkbox
            # `_on_menu_item` runs for the background context menu's
            # identical "Columns" submenu.
            self._toggle_column_visibility(item_id[len("column:") :])
        elif item_id == MENU_VIEW_COLUMN_MOVE_LEFT_ID:
            self._move_column(-1)
        elif item_id == MENU_VIEW_COLUMN_MOVE_RIGHT_ID:
            self._move_column(1)
        elif item_id.startswith("sort_by:"):
            # The View menu's own "Sort By" submenu (`chrome._menu_bar`'s
            # own doc) -- the same column-click resolution the background
            # context menu's identical submenu already runs through
            # `_on_menu_item`.
            self._on_header_clicked(int(item_id[len("sort_by:") :]))
        elif item_id == MENU_VIEW_ICONS_ID:
            self._set_view_mode("icons")
        elif item_id == MENU_VIEW_LIST_ID:
            self._set_view_mode("list")
        elif item_id == MENU_VIEW_COLUMNS_ID:
            self._set_view_mode("columns")
        elif item_id == MENU_VIEW_GALLERY_ID:
            self._set_view_mode("gallery")
        elif item_id == MENU_GO_BACK_ID:
            self._go_back()
        elif item_id == MENU_GO_FORWARD_ID:
            self._go_forward()
        elif item_id == MENU_GO_ENCLOSING_FOLDER_ID:
            self._go_up()
        elif item_id == MENU_GO_HOME_ID:
            self._go_to_known_folder(Path.home())
        elif item_id == MENU_GO_DESKTOP_ID:
            self._go_to_known_folder(Path.home() / "Desktop")
        elif item_id == MENU_GO_DOCUMENTS_ID:
            self._go_to_known_folder(Path.home() / "Documents")
        elif item_id == MENU_GO_DOWNLOADS_ID:
            self._go_to_known_folder(Path.home() / "Downloads")
        elif item_id == MENU_GO_GOTO_FOLDER_ID:
            self._start_goto()
        elif item_id == MENU_WINDOW_NEXT_TAB_ID:
            self._next_tab()
        elif item_id == MENU_WINDOW_PREV_TAB_ID:
            self._prev_tab()
        elif item_id == MENU_HELP_SHORTCUTS_ID:
            self._show_help()
        elif item_id == MENU_HELP_ABOUT_ID:
            self._show_about()

    def _sidebar_entry(self, path: list[int]) -> "PlaceSection | Place | VirtualPlace | None":
        rows, entries = self._sidebar()
        for row, entry in zip(rows, entries):
            if row["path"] == list(path):
                return entry
        return None

    def _toggle_section(self, section: PlaceSection) -> None:
        if section.title in self.collapsed_sections:
            self.collapsed_sections.discard(section.title)
        else:
            self.collapsed_sections.add(section.title)

    def _on_row_click(self, path: list[int]) -> None:
        """A sidebar click: a place shows in the active tab; a section
        header folds/unfolds its section (Finder's Show/Hide)."""
        entry = self._sidebar_entry(path)
        self.table_focus = False  # a sidebar click hands key focus to the sidebar
        if isinstance(entry, (Place, VirtualPlace)):
            self._show_sidebar_place(entry)
        elif isinstance(entry, PlaceSection):
            self._toggle_section(entry)

    def _on_row_toggle_expand(self, path: list[int]) -> None:
        """A chevron click -- only section headers have one."""
        entry = self._sidebar_entry(path)
        self.table_focus = False
        if isinstance(entry, PlaceSection):
            self._toggle_section(entry)

    def _on_sidebar_selection_changed(self, path: list[int]) -> None:
        """Up/Down while the sidebar tree has engine focus: the installed
        quadraui build's own `TreeNavCore` moves the tree's keyboard cursor
        itself and reports where it landed, rather than a plain `KeyPressed`
        this app would otherwise move itself (`_move`'s old, pre-widget-
        contract role). A landing on a place shows it in the active tab,
        Finder-sidebar-arrow-style, same as `_on_row_click`; a landing on a
        section header does nothing -- there is no "show" for a header, and
        the engine's own cursor already reflects where the keyboard moved
        it regardless."""
        entry = self._sidebar_entry(path)
        if isinstance(entry, (Place, VirtualPlace)):
            self._show_sidebar_place(entry)

    def _on_sidebar_enter(self) -> None:
        """Enter/`o` with the sidebar focused: there's nothing to open that
        isn't already showing, so hand key focus to the list."""
        self.table_focus = True

    def _visible_children(self, folder: Node) -> list[Node]:
        """`folder`'s children in the details table's current display order:
        narrowed by the live filter query, then ordered by whichever column
        was last clicked (Name/Size/Modified, ascending or reversed). With
        no filter and the default Name/ascending sort this is exactly
        `folder.children` -- a freshly loaded folder is already sorted that
        way -- so a row's `idx` keeps mapping straight back to it. Still a
        flat, one-level list: `folder`'s own direct children, never an
        expanded subfolder's -- the active tab's own *top-level* rows, the
        scope `views.details._list_leaf` builds `nodes`/`window` from
        before recursing into each directory's own already-loaded children
        separately (`views.details._tree_table_node`). `_row_id`/
        `_row_for_id` below are what let every selection/activation handler
        work from a row's own id instead of this list's position, so only
        this function (and `icon_grid_table`'s own `_row_id_for_idx`, the
        one place that still turns a wire `idx` into a row) has to know
        rows are flat at all.

        Memoized per `folder` (`views.details._row_list`, #74): calling
        this twice in a row for the same folder/sort/filter -- as a single
        key press often does, once to handle the event and again to paint
        the result -- sorts and filters at most once, not every time.

        A Recents/tag virtual listing (`_virtual_preserves_order`, #164)
        keeps its own run order here instead of this app-global column
        sort, until the user actually clicks a header (`sort_user_set`).

        `sort_col` is only ever a position into *some* column list, and
        that list is `folder`'s own dynamic one (#205/#206) -- hidden/
        reordered columns included -- not the historical fixed Name/
        Size/Modified/Kind/Where order: `_resolved_column_ids` resolves
        the exact same list `views.details._list_leaf` built this
        folder's own header/`_tree_table_node` sort from, so position N
        here means the same column a header click at N, or the painted
        sort arrow at N, already means."""
        preserve_order = _virtual_preserves_order(folder, self.sort_user_set)
        return _row_list(
            folder,
            sort_col=self.sort_col,
            sort_reverse=self.sort_reverse,
            filter_text=self.filter_text,
            preserve_order=preserve_order,
            column_ids=_resolved_column_ids(self, folder),
        )

    def _active_sort_column_ids(self) -> list[str]:
        """`self.sort_col`'s own column-id list right now (#206): the
        active tab's own folder, resolved the same way `_visible_children`
        resolves any folder's -- the Sort By menus (`views.overlays.
        _sort_by_entries`) use this to translate each semantic column
        (Name/Size/Modified/Kind) into *today's* position for the active
        tab, so picking one there always means the same column a real
        header click at that position would."""
        return _resolved_column_ids(self, self.cursor)

    def _row_id(self, node: Node) -> str:
        """`node`'s own stable row id: its absolute path, the same choice
        `quadraui.app.TreeTable`'s own docstring recommends ("a file path
        works well as one") for a `TreeTableController` node id -- so the
        id this app hands every selection/activation handler today is
        already the id #132's real `TreeTableController` rows will carry,
        and nothing downstream of `_row_id`/`_row_for_id` needs to change
        when that widget swap lands. `_node_for` already treats a path as
        a node's own identity (two routes to the same folder share one
        `Node`), so this is never ambiguous."""
        return str(node.path)

    def _row_for_id(self, folder: Node, row_id: str | None) -> Node | None:
        """The node `row_id` (a `_row_id` result) names among `folder`'s
        own visible rows, or `None` if `row_id` is `None` or no longer
        among them -- a filter/sort/reload change landing between a wire
        event firing and this app handling it, same as a stale `idx` used
        to fail the old `0 <= idx < len(children)` bounds check. Searches
        `_visible_children(folder)`, still one folder's own direct
        children (see that method's own doc) -- not yet a search across
        an expanded subtree at any depth, which only matters once #132's
        `TreeTableController` can have one open at all."""
        if row_id is None:
            return None
        for child in self._visible_children(folder):
            if self._row_id(child) == row_id:
                return child
        return None

    def _row_id_for_idx(self, idx: int) -> str | None:
        """The *one* place a flat wire `idx` (`IconGrid`'s own row events,
        as the typed `IconGrid` node's `on_select`/`on_activate`/
        `on_context_menu` callbacks -- `views.details.icon_grid_table` --
        receive them) is turned into a row id: out of range (a stale
        event, same story `_row_for_id` tells for a stale id) resolves to
        `None`, which every handler below already treats as "nothing to
        do" via `_row_for_id`. The list view's own `TreeTableController`
        (`views.details._list_leaf`) never needs this: its wire events
        already carry an id directly (`TreeTableControllerWireEvent`'s
        own `RowSelected`/`RowActivated` payloads name `id`, not `idx`)."""
        if not self.open:
            return None
        children = self._visible_children(self.open[self.active_tab])
        if not (0 <= idx < len(children)):
            return None
        return self._row_id(children[idx])

    def _on_rows_requested(self, widget_id: str, start: int, count: int) -> None:
        """The list view's own `TreeTable`'s `RowsRequested` (#74): the
        engine scrolled, or moved its keyboard cursor, outside the rows
        this app last loaded into it, and wants `count` more starting at
        `start` -- both absolute indices into the full (filtered+sorted)
        top-level row list, per `TreeTable.window`'s own doc (quadraui
        0.17.0/#3291). Only the active tab's own grid is ever virtualized
        (`views.details.grid_leaf`'s own doc), and only the list view has
        a window at all (icons has none, `views.details.icon_grid_table`'s
        own doc) -- a request for any other id is stale -- a tab switch,
        or a view-mode switch, landed between the engine noticing it
        needed more rows and this event reaching here -- and ignored; the
        newly active tab/view gets its own fresh default window on its very
        next render regardless. Recording the request under the exact same
        cache key `grid_leaf` builds its window from
        (`views.details._row_list_key`) is what makes the next render
        actually use it instead of silently recomputing a default. The
        stored `focus_idx` is the *current* selection, not `None`: this
        request came from the engine's own scroll/cursor, not from the
        selection moving, so `views.details._grid_window` must see the
        same `focus_idx` next render that it would compute now, or it
        would read this as "the selection just changed" and snap the window
        straight back onto it.

        `focus_idx` is resolved against the same `_folders_first`-pinned
        top-level order `views.details._list_leaf` applies before building
        its own `nodes` and windowing them, so a position `start` names
        here lines up with the position the engine itself reported."""
        if not self.open:
            return
        index = self.active_tab
        if widget_id != f"fm:grid:{index}":
            return
        folder = self.cursor
        preserve_order = _virtual_preserves_order(folder, self.sort_user_set)
        key = _row_list_key(
            folder,
            self.sort_col,
            self.sort_reverse,
            self.filter_text,
            preserve_order,
            _resolved_column_ids(self, folder),
        )
        children = _folders_first(self._visible_children(folder))
        focus_idx = children.index(self.selected_file) if self.selected_file in children else None
        self.model.grid_window = (key, start, count, focus_idx)

    def _on_header_clicked(self, col: int) -> None:
        """A details-table header click: sort by that column, or reverse the
        current sort if it's already the active column. `sort_col`/
        `sort_reverse` are app-global, so this re-sorts every open details
        table, not just the one the click came from -- `_details_pane`
        applies them to every tab, including a Recents/tag virtual listing
        (`sort_user_set`, #164, `_visible_children`'s own doc) which keeps
        its own run order right up until this first fires.

        The click also moves engine focus onto the table itself (it's a tab
        stop, same as a row click), so set `table_focus` here too -- the
        same bookkeeping `_select_detail` does -- or the next Down would move
        the table's own selection while the frame still paints the tree as
        focused."""
        if self.sort_col == col:
            self.sort_reverse = not self.sort_reverse
        else:
            self.sort_col = col
            self.sort_reverse = False
        self.sort_user_set = True
        self.table_focus = True

    def _on_column_resized(self, col: int, overrides: list[float | None], tab: int | None = None) -> None:
        """A real column-divider drag (`DataTableEvent::ColumnResized`):
        pin every column in tab `tab` only (the table that raised it; the
        active tab when `None`) to `overrides`'s reported widths -- column
        widths are per-tab (`Model.tab_column_overrides`), so every other
        open tab keeps its own.

        `overrides` is the complete `column_overrides`-shaped result
        quadraui reports (quadraui#3390), not just the dragged column's own
        width -- a reciprocal two-column drag can move its neighbor's width
        too, so this applies the whole vector wholesale rather than writing
        only `overrides[col]`.

        Column-indexed on the wire, but `col`/`overrides` are only
        *positions* into whichever column list that tab's own folder
        resolves to right now (#205/#206) -- `_resolved_column_ids` turns
        each position into its actual column id before storing it, so a
        pin follows that column wherever it moves to after a later
        hide/reorder instead of silently landing on whatever happens to
        sit at that position by then. A `col`/`overrides` length outside
        that folder's own current column count is a stale drag (a
        tab/folder/column-list change landed between the drag starting and
        this event reaching here) and is dropped, same as every other
        stale-event guard in this class.

        Column-indexed, not row-indexed -- there is no node id to resolve
        here, so this is untouched by `_select_detail`/`_activate_detail`'s
        own idx-to-id move. Called from the list view's own `TreeTable`
        (`views.details._list_leaf`, quadraui 0.20.0/#3291's own
        `ColumnResized` binding)."""
        index = self.active_tab if tab is None else tab
        if not (0 <= index < len(self.open)):
            return
        column_ids = _resolved_column_ids(self, self.open[index])
        if not (0 <= col < len(column_ids)) or len(overrides) != len(column_ids):
            return
        for col_id, width in zip(column_ids, overrides):
            if col_id == "where":
                self._where_width = width  # a search tab's own Where column (#56)
            elif width is None:
                self.model.tab_column_overrides[index].pop(col_id, None)
            else:
                self.model.tab_column_overrides[index][col_id] = width

    def _type_select(self, char: str) -> None:
        """Finder/Explorer type-ahead: a plain printable character reached
        `_on_key` with the details table focused -- jump the selection to
        the first row (in the active tab's own current display order,
        `_visible_children`) whose name starts with whatever's been typed
        in roughly the last second, same ~1s "still typing the same word"
        window Finder/Explorer use. Runs identically for every folder
        size: the list view's own `TreeTableController` has no native
        typeahead of its own, so every unmodified printable key reaches
        this method's own buffer rather than some of them being claimed
        by the engine first.

        A fresh buffer -- the very first keystroke of a run, whether
        because nothing had been typed yet or because the window above
        had already elapsed -- always searches from row 0, so it lands on
        the first match in display order regardless of where the
        selection already sits. A buffer that's still live keeps
        searching from the current row only while it's being *extended*
        with a different character (e.g. the space in "big data"); see
        the repeat-cycle case below for why that's not true of a repeated
        character.

        A bare space is the one character that does *not* always extend
        the buffer: Finder/Explorer's own Space is Quick Look
        (`_toggle_quick_look`), so a space reaching here with nothing
        buffered toggles that instead of starting a buffer of `" "` that
        could never usefully match a name -- `_typeahead_buffer`
        continuing a word already in progress ("big data") is the only
        case a space is still typed into it.

        Repeating one character cycles through every row it matches
        (Explorer's own behaviour, which plain prefix-accumulation
        wouldn't give: a second `b` would otherwise extend the buffer to
        `"bb"` and stop matching anything) -- detected as "the whole
        buffer so far is this same character", in which case the buffer
        is *not* extended; instead the search starts one row past the
        current selection, same wraparound `typeahead_match` always uses,
        so a third `b` advances to the next match after that one rather
        than jumping back to the first."""
        now = time.monotonic()
        stale = (now - self._typeahead_time) > _TYPEAHEAD_TIMEOUT_S
        buffer = "" if stale else self._typeahead_buffer
        lower = char.lower()
        if buffer == "" and lower == " ":
            self._toggle_quick_look()
            return
        if not self.open:
            return
        children = self._visible_children(self.open[self.active_tab])
        current = children.index(self.selected_file) if self.selected_file in children else 0
        fresh = buffer == ""
        cycling = not fresh and all(c == lower for c in buffer)
        if cycling:
            start = current + 1
        else:
            start = 0 if fresh else current
            buffer += lower
        self._typeahead_buffer = buffer
        self._typeahead_time = now
        idx = typeahead_match(children, buffer, start)
        if idx is not None:
            self.table_focus = True
            self._set_selected_file(children[idx])

    def _select_detail(self, row_id: str | None) -> None:
        """A details-table row was *selected* (a single click, or Up/Down
        navigation once the table has focus): load it into the preview pane
        (see `_set_selected_file`) without opening anything -- a plain
        click only ever reaches here, never `_activate_detail`. `row_id`
        names a row by `_row_id`, not by its position in `_visible_children`
        -- the list view's own `TreeTableController`'s `RowSelected` hands
        this an id directly, with no translation step at all; the typed
        `IconGrid` node's own `on_select` callback
        (`views.details.icon_grid_table`) is what still turns the wire
        event's own flat `idx` into one first, via `_row_id_for_idx` (see
        its own doc)."""
        if not self.open:
            return
        folder = self.open[self.active_tab]
        node = self._row_for_id(folder, row_id)
        if node is None:
            return
        self.table_focus = True
        self._set_selected_file(node)

    def _activate_detail(self, row_id: str | None) -> None:
        """A details-table row was *activated* (double-click, Enter once the
        table has focus, or the context menu's Open): navigate the tab into
        a subfolder, or select the file and queue opening it with the OS's
        default app. `row_id` names a row by `_row_id`, the same "resolved
        up front, not a flat position" contract `_select_detail` documents."""
        if not self.open:
            return
        folder = self.open[self.active_tab]
        child = self._row_for_id(folder, row_id)
        if child is None:
            return
        self.table_focus = True
        if child.is_dir:
            target = self._resolve_result(child)  # a search result's real folder
            if target is not None:
                self._navigate(target)  # Explorer: open a folder in place
        else:
            self._set_selected_file(child)
            self.message = f"opening {child.name} ({human_size(child.size_bytes)})"
            self._open_selected_file(child)

    def _on_row_context_menu_requested(self, row_id: str | None, position: dict) -> None:
        """The list view's own `TreeTableController`'s `ContextMenuRequested`
        (quadraui 0.17.0/#3291) -- a real right-click directly on row
        `row_id`, which already carries the row's own stable id, so
        `views.details._list_leaf`'s own `on_context_menu` calls straight
        through to this with no translation step at all. Finder-parity:
        select that row the same way a left click would, then put up its
        context menu -- the row-level counterpart to the `MouseUp`-on-
        empty-space case `_dispatch`'s own `"MouseUp"` branch still handles
        directly (the engine resolves this case into its own grid event
        instead, with no bare `MouseUp` for this app to see).

        `position` is the pointer's own cell (`{"x": ..., "y": ...}`, the
        same unit `show_overlay`'s anchor tuple takes elsewhere in this
        class -- `_on_crumb_menu`'s own doc), not the hardcoded top-left
        corner the keyboard path (`Menu`/Shift+F10) still falls back to:
        a real right-click opens its menu right where the pointer landed,
        Finder/Explorer-style, instead of jumping the menu to a fixed
        corner of the screen.

        `row_id` is resolved through `_row_for_id`, same as `_select_detail`
        -- still scoped to the active tab's own *direct* children (that
        method's own doc), regardless of which grid widget the event came
        from. A right-click on a row nested inside an expanded folder does
        not yet resolve here -- the same depth limit `_row_for_id` already
        has for everything else, not something new this callback adds.

        Finder-parity for #48 too: a right-click on a row already part of
        a multi-row highlight keeps the whole highlight as the menu's own
        target, same as real Finder; landing on a row outside it collapses
        the selection down to just that one row first, same as a plain
        left click already does."""
        if not self.open:
            return
        node = self._row_for_id(self.open[self.active_tab], row_id)
        if node is None:
            return
        anchor = (position.get("x", 0.0), position.get("y", 0.0), 1.0, 1.0)
        # Identity check (`id(node)`), not `node in self.selected_files` --
        # same `Node.__eq__` cost as `grid_leaf`'s highlight and
        # `_selection_candidates`'s own filter, just for one node instead
        # of every row, but a single right-click shouldn't walk the whole
        # selection running the dataclass comparison either.
        if len(self.selected_files) > 1 and id(node) in {id(n) for n in self.selected_files}:
            self.table_focus = True
            self._request_context_menu(list(self.selected_files), anchor=anchor)
        else:
            self._select_detail(row_id)
            self._request_context_menu([node], anchor=anchor)

    def _on_header_context_menu_requested(self, col: int, position: dict) -> None:
        """A real right-click directly on the column-header strip itself,
        not a row (`TreeTable`'s own `HeaderContextMenuRequested`, wired
        through the app-level `on_header_context_menu` kwarg that landed
        in quadraui 0.21.0 -- #207's own literal acceptance for this,
        unreachable until then; see `overlays.column_menu_items`'s own
        doc on the two menu-driven stand-ins this app offered meanwhile).

        Opens the same checkable column-picker menu those two routes
        already open (`overlays.column_menu_items`) anchored at `position`
        -- the real pointer cell, same unit `_on_row_context_menu_requested`
        anchors its own menu with -- instead of the background menu's
        fixed top-left corner or a menu-bar submenu. `col`, the header
        cell under the pointer, is unused: this menu lists every optional
        column regardless of which one was clicked, same as the other two
        routes into it.

        `self._menu_target` is set the same way `_request_context_menu`'s
        own "nothing selected" branch sets it (the folder on screen) --
        `_on_menu_item`'s `target is None` guard would otherwise drop the
        pick silently; nothing here ever reads it back, since every
        `"column:<id>"` branch only needs `item_id` itself."""
        self._menu_target = self._search_root()
        anchor = (position.get("x", 0.0), position.get("y", 0.0), 1.0, 1.0)
        self.actions.show_overlay("context_menu", {"items": overlays.column_menu_items(self)}, anchor)

    def _open_table_selection_or_cursor(self) -> None:
        """Enter: the real backends route it straight to `DataTable/
        RowActivated` once the table has engine focus (permanent from
        frame one now, `_focus_grid`'s own doc) *and* a row is selected
        (see `_dispatch`'s `DataTable` branch) -- this runs for an Enter
        the engine did not rewrite that way, which still happens whenever
        nothing is selected yet (there's no row for `RowActivated` to name)
        or the sidebar has focus instead. With the list focused, opens its
        selection (if still listed); with the sidebar focused, hands focus
        to the list."""
        if not self.table_focus:
            self._on_sidebar_enter()
            return
        children = self._visible_children(self.cursor)
        if self.selected_file in children:
            self._activate_detail(self._row_id(self.selected_file))

    # --- search (#56; see the module-level search section's own doc) --------

    def _search_root(self) -> Node:
        """The folder a new search looks through: the folder on screen, or
        the active search tab's own starting folder."""
        search = _search_of(self.cursor)
        return search.root if search is not None else self.cursor

    def _start_search(self) -> None:
        """Find (`cmd+f`/`ctrl+f`, File > Find…, or a click on the address
        bar's search field): give the field the keyboard. Searching is live,
        as in Finder -- see `_search_live`. From a search tab the field
        starts from that search's query, and editing it re-runs the search
        in place rather than stacking a new tab. Enter keeps the results and
        hands the keyboard back to the list; Esc ends the search."""
        search = _search_of(self.cursor)
        self.edit_mode = "search"
        self.edit_text = search.query if search is not None else ""

    def _search_live(self, text: str) -> None:
        """Every keystroke in the search field: the first one opens a search
        tab on the browsed folder, later ones re-run that tab's search. An
        emptied field leaves the last results up; Esc is what ends it."""
        query = text.strip()
        if not query:
            return
        search = _search_of(self.cursor)
        if search is not None:
            if query != search.query:
                self._run_search(self.cursor, query, search.scope, search.root)
            return
        root = self.cursor
        node = Node(name=query, path=root.path, is_dir=True, children=[])
        self._new_tab(node)
        self._run_search(node, query, SEARCH_SCOPE_FOLDER, root)

    def _run_search(self, node: Node, query: str, scope: str, root: Node) -> None:
        """(Re)start the search shown by `node`'s tab: cancel whatever search
        it was running, clear its results, and start a worker thread."""
        old = _search_of(node)
        if old is not None:
            old.cancel.set()
        spotlight = getattr(self, "_spotlight", None)  # absent on an instance from before a hot reload
        if scope == SEARCH_SCOPE_MAC and spotlight is None:
            scope = SEARCH_SCOPE_FOLDER
        state = SearchState(query, scope, root, node, show_hidden=self.show_hidden)
        node.search = state
        node.name = query
        node.path = root.path
        node.children = []
        if self.selected_file is not None and self.cursor is node:
            self._set_selected_file(None)
        threading.Thread(
            target=_search_worker,
            args=(state, self.waker, spotlight),
            name="quadrafiles-search",
            daemon=True,
        ).start()

    def _set_search_scope(self, scope: str) -> None:
        """A click on the search tab's This Mac / "<folder>" toggle."""
        search = _search_of(self.cursor)
        if search is None or search.scope == scope:
            return
        self._run_search(self.cursor, search.query, scope, search.root)

    def _live_searches(self) -> list[SearchState]:
        """Every search a tab can still show: the open ones, and any a tab's
        Back/Forward history still holds."""
        states: list[SearchState] = []
        for stack in [self.open, *self.back, *self.forward]:
            for folder in stack:
                search = _search_of(folder)
                if search is not None and search not in states:
                    states.append(search)
        return states

    def _drain_searches(self) -> None:
        """`SEARCH_WAKE`: move every search's pending results into its tab,
        on the run loop's own thread."""
        for search in self._live_searches():
            with search.lock:
                batch, search.pending = search.pending, []
                done = search.done
            if batch:
                search.node.children = [*(search.node.children or []), *batch]
            if done:
                search.finished = True

    def _cancel_listings_in(self, folders: Iterable[Node]) -> None:
        """Cancel every still-running search or virtual listing (#164) among
        `folders`' own nodes -- `_close_tab`'s own worker-thread cleanup,
        not just for a text search any more."""
        for folder in folders:
            search = _search_of(folder)
            if search is not None:
                search.cancel.set()
            virtual = _virtual_of(folder)
            if virtual is not None:
                virtual.cancel.set()

    def _live_virtual_listings(self) -> list[VirtualListing]:
        """Every virtual listing a tab can still show (#164): the open
        ones, and any a tab's Back/Forward history still holds -- same
        shape `_live_searches` already has for a text search."""
        states: list[VirtualListing] = []
        for stack in [self.open, *self.back, *self.forward]:
            for folder in stack:
                virtual = _virtual_of(folder)
                if virtual is not None and virtual not in states:
                    states.append(virtual)
        return states

    def _drain_virtual_listings(self) -> None:
        """`SEARCH_WAKE`: move every virtual listing's pending results into
        its tab, on the run loop's own thread -- the Recents/tag
        counterpart to `_drain_searches`, woken by the same wake (one
        worker thread or the other posts it, never both for the same
        node)."""
        for virtual in self._live_virtual_listings():
            with virtual.lock:
                batch, virtual.pending = virtual.pending, []
                done = virtual.done
            if batch:
                virtual.node.children = [*(virtual.node.children or []), *batch]
            if done:
                virtual.finished = True

    def _resolve_result(self, node: Node | None) -> Node | None:
        """The real model node behind a row on the active tab: a search or
        virtual-listing (#164) result is resolved by path (see the search
        section's doc), anything else is already real. `None` (with a
        message) for a result whose file has since gone."""
        if (
            node is None
            or node is self.cursor
            or (_search_of(self.cursor) is None and _virtual_of(self.cursor) is None)
        ):
            return node
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return None
        return self._node_for(node.path)

    def _search_results_moved(self, old: Path, new: Path | None) -> None:
        """Keep search and virtual-listing (#164) results in step with a
        rename (`new`) or a trash (`new is None`) of `old`, done from a
        search/Recents/tag tab or anywhere else."""
        for listing in [*self._live_searches(), *self._live_virtual_listings()]:
            kept: list[Node] = []
            for result in listing.node.children or ():
                if not _is_under(result.path, old):
                    kept.append(result)
                elif new is not None:
                    result.path = new / result.path.relative_to(old)
                    result.name = result.path.name
                    kept.append(result)
            listing.node.children = kept
        if new is None and self.selected_file is not None and _is_under(self.selected_file.path, old):
            self._set_selected_file(None)

    def _search_status(self, search: SearchState) -> str:
        found = len(search.node.children or ())
        if search.error is not None:
            return f"search failed: {search.error}"
        if not search.finished:
            return f"Searching… {found} found"
        if search.capped:
            return f"{found} found (stopped at {SEARCH_RESULT_CAP})"
        return f"{found} found"

    # --- virtual (non-filesystem) listings: Recents/Tags (#164) --------------
    #
    # Same contract as a text search's own tab (a worker thread, detached
    # `Node` rows, `SEARCH_WAKE`), just with no query text to type and no
    # folder/This-Mac scope to toggle -- see `VirtualListing`'s own doc in
    # `search.py` for why that keeps this a separate mechanism rather than
    # another `SearchState` scope.

    def _open_virtual_place(self, place: VirtualPlace) -> None:
        """A Recents/tag sidebar click or arrow landing (#164): show its own
        virtual listing in the active tab, Finder-style -- the same
        `_navigate` contract (Back/Forward, selection reset) a real
        `Place` gets, just built from `_run_virtual_listing` instead of a
        real directory read. `path=Path.home()`, not a made-up path: both
        listings are scoped to the home folder, and a real, existing path
        keeps every other piece of code that reads `cursor.path` (the
        window title, the free-space status segment, ...) working with no
        extra branch of its own -- `_folder_label`/the fs-watch guards are
        the only two places that actually have to know this node isn't a
        real directory listing."""
        node = Node(name=place.label, path=Path.home(), is_dir=True, children=[])
        self._navigate(node)
        self._run_virtual_listing(node, place.label, place.kind, place.tag)

    def _run_virtual_listing(self, node: Node, label: str, kind: str, tag: str | None) -> None:
        """(Re)start the listing shown by `node`'s tab: cancel whatever was
        still running, clear its results, and start a worker thread --
        `_run_search`'s own contract, for a fixed `mdfind` query instead of
        a name search. No runner at all (`self._recents_query`/
        `self._tag_query` is `None`, off macOS or without `mdfind`) reports
        that in place rather than starting a thread with nothing to run."""
        old = _virtual_of(node)
        if old is not None:
            old.cancel.set()
        runner = self._recents_query if kind == "recents" else self._tag_query
        state = VirtualListing(label, kind, tag, node)
        node.virtual = state
        node.name = label
        node.children = []
        if self.selected_file is not None and self.cursor is node:
            self._set_selected_file(None)
        if runner is None:
            state.error = "Spotlight (mdfind) isn't available on this Mac"
            state.done = True
            state.finished = True
            return
        call = runner if kind == "recents" else (lambda: runner(tag))
        # `None` for Recents: `runner()` (`search._mdfind_recents` in
        # production, a stub in tests) is the one place with access to the
        # real ordering signal (`kMDItemLastUsedDate`, not any `Node`
        # field), so it returns paths already in that order and
        # `_virtual_listing_worker` keeps it rather than re-sorting.
        sort_key = None if kind == "recents" else (lambda n: n.name.lower())
        threading.Thread(
            target=_virtual_listing_worker,
            args=(state, self.waker, call, sort_key),
            name="quadrafiles-virtual-listing",
            daemon=True,
        ).start()

    # --- file actions: delete/trash, open, reveal, context menu -------------
    #
    # Every overlay/OS call below goes through `self.actions`, the deferred
    # handle, so these are safe to reach from `_handle`; see the module doc.
    # `_open_with_os`/`_reveal_in_os`/`_protected` are `ops.py`'s own (that
    # module's doc has the same "paths checked for existence first" note).

    def _delete_candidate(self) -> Node | None:
        """What F2 Rename (the one action #48 leaves single-target: there's
        no sane way to rename several rows through one text box) acts on:
        `selected_file`, the multi-selection's own anchor/last-touched row
        -- by a click, Up/Down, or an activation -- if it's still listed
        there. Like Finder/Explorer, nothing selected means nothing to act
        on: the folder being browsed is never the target (contrast New
        Folder/Paste, which always act on it deliberately -- see
        `_new_folder`/`_paste`). `_selection_candidates` is the full-
        selection counterpart every other keyboard/menu/context-menu action
        reads instead."""
        if any(self.selected_file is n for n in self._listed_nodes()):
            return self._resolve_result(self.selected_file)
        return None

    def _listed_nodes(self) -> list[Node]:
        """Every row currently painted for selection: the browsed folder's
        children and, in Columns view, the children of each folder in the
        column cascade -- a file selected in a deeper column is listed too,
        so Get Info, Rename, Trash and the inspector act on it rather than
        on the browsed folder."""
        nodes = list(self.cursor.children or ())
        if self.view_mode == "columns":
            node = self.selected_file
            while node is not None and node is not self.cursor:
                parent = node.parent
                if parent is not None and parent is not self.cursor:
                    nodes.extend(parent.children or ())
                node = parent
        return nodes

    # --- filter box, inline rename -------------------------------------------
    #
    # Both share one bottom-panel `TextField` (`edit_mode` says which) and one
    # key-handling path (`_handle_edit_key`): typed characters/Backspace edit
    # `edit_text` directly (a filter also mirrors every edit into
    # `filter_text` so the listing narrows live), Enter commits, Escape
    # cancels. No `QuiApp` call happens here, same as every other handler path.

    def _start_filter(self) -> None:
        """`/`: open the bottom filter box, seeded with whatever query (if
        any) is already narrowing the listing."""
        self.edit_mode = "filter"
        self.edit_text = self.filter_text

    def _start_rename(self, node: Node | None, *, field: str | None = None) -> None:
        """F2: open an inline rename box seeded with `node`'s current name,
        and mark the window dirty (C13) where that's safe (see
        `native_window_chrome`'s own doc) -- cleared again by
        `_commit_edit`/`_cancel_edit`. `field` is the Get Info panel's own
        "Name:"/"Extension:" row (#211): `"name"` seeds just the stem,
        `"ext"` just the extension (without its leading "."), and
        `_commit_edit` splices whichever one was edited back onto
        `rename_target`'s current other half rather than replacing the
        whole name -- the same box F2 opens (`edit_mode == "rename"`
        either way), just seeded and committed differently. Clearing
        `edit_error` here (rather than only at `_commit_edit`/
        `_cancel_edit`'s own close) means Tab-to-the-next-row
        (`_commit_rename_and_advance`) never carries a rejected rename's
        error onto the fresh box it opens on a different row. `field is
        None` (plain F2/New Folder) is also `views.chrome.edit_leaf`'s own
        cue to paint the stem -- not the whole seeded name -- selected."""
        if node is None:
            self.message = "select something to rename"
            return
        if self._protected(node):
            self.message = f"can't rename {node.name or node.path}"
            return
        self.edit_mode = "rename"
        self.rename_target = node
        self._rename_field = field
        self.edit_error = None
        stem, suffix = ops._name_stem_suffix(node)
        if field == "name":
            self.edit_text = stem
        elif field == "ext":
            self.edit_text = suffix[1:] if suffix else ""
        else:
            self.edit_text = node.name
        if self.native_window_chrome:
            self.actions.set_document_edited(True)

    def _start_goto(self) -> None:
        """#76 "Go to Folder" (the keymap's Ctrl-L/Cmd-Shift-G chord, or a
        click on the address bar's own empty trailing space --
        `Breadcrumbs`' `EditRequested`, `chrome.address_bar`'s own
        `on_edit_request`): swap the active tab's crumbs for a one-row
        path field seeded with its current folder, same bottom-panel-free
        pattern `_start_filter`/`_start_rename` use for their own boxes."""
        self.edit_mode = "goto"
        self.edit_text = str(self.cursor.path)
        self.edit_error = None

    def _goto_complete(self) -> None:
        """Tab, while the "Go to Folder" field is open: extend `edit_text`
        as far as the folder names under its own directory-so-far agree --
        a single match completes the whole name (plus a trailing
        separator, so a second Tab can complete *into* it), several only
        extend to their longest common prefix, same shell convention
        `os.path.commonprefix` already gives a login shell's own Tab key.
        `~` expands first (`os.path.expanduser`), so completing from
        `~/Doc...` walks the real home directory, not a literal `~`
        folder. A dotfile only joins the candidates once the typed prefix
        itself already starts with `.` -- `show_hidden` has no bearing on
        a path typed by hand. Silently does nothing it can't resolve (no
        such directory, nothing matches, nothing left to add) -- there's
        no error to show for a key that just didn't complete anything."""
        text = os.path.expanduser(self.edit_text)
        dir_part, prefix = os.path.split(text)
        if not dir_part:
            return  # no directory-so-far to list candidates from
        try:
            names = sorted(entry.name for entry in Path(dir_part).iterdir() if entry.is_dir())
        except OSError:
            return
        if not prefix.startswith("."):
            names = [name for name in names if not name.startswith(".")]
        matches = [name for name in names if name.startswith(prefix)]
        if not matches:
            return
        completed = matches[0] if len(matches) == 1 else os.path.commonprefix(matches)
        if completed == prefix:
            return  # already as far as the candidates agree
        self.edit_text = os.path.join(dir_part, completed) + (os.sep if len(matches) == 1 else "")
        self.edit_error = None

    def _edit_insert(self, text: str) -> None:
        self.edit_text += text
        if self.edit_mode == "filter":
            self.filter_text = self.edit_text
        elif self.edit_mode == "search":
            self._search_live(self.edit_text)
        elif self.edit_mode == "goto":
            self.edit_error = None

    def _edit_backspace(self) -> None:
        self.edit_text = self.edit_text[:-1]
        if self.edit_mode == "filter":
            self.filter_text = self.edit_text
        elif self.edit_mode == "search":
            self._search_live(self.edit_text)
        elif self.edit_mode == "goto":
            self.edit_error = None

    def _handle_edit_key(self, event: dict) -> bool:
        """Key events while the filter/rename box is open go through here
        instead of the normal dispatch -- returns True so `_handle`
        swallows them rather than falling through to navigation. A real
        `--tui` session never emits `CharTyped` for a plain keystroke
        (crossterm has no such variant -- every character lands as
        `KeyPressed{Char}`, same as this app's other single-letter
        shortcuts), so a bare printable `Char` is treated as typed text
        here too; `CharTyped` is still honoured for native/GTK hosts and
        for a test pushing it directly.

        Returns False for anything that isn't a key event at all --
        `MessageDialogResolved`, `ToastActionClicked`, a `DataTable`/`Tree`/
        `TabBar` activation, a divider drag -- so `_handle` falls through
        to its normal dispatch for those instead of silently dropping them
        (e.g. the undo toast's button still works while the filter box is
        open).

        `chrome.edit_leaf`'s `TextField` paints `has_focus=True`, but
        that's a paint hint only -- this method never gives it the
        engine's own keyboard focus (`edit_leaf`'s own doc on why: the
        label and the buffer are one baked-together `value`, and typing/
        Escape must still reach this hand-rolled path, not the node's
        own `on_change`/`on_submit`/`on_cancel`). The `edit_mode`
        property setter drops real engine focus to *nothing* for as
        long as this is reachable at all
        (`_NO_FOCUS_ID`'s own doc) instead, which is enough: nothing left
        focused means nothing's own `Interactive::handle` -- `DataTable`'s
        type-to-jump included -- claims a key ahead of this method, click
        or no prior click. The key that *opens* the box in the first place
        (`/`) is a registered global accelerator (`keymap.
        LITERAL_CHAR_ACCEL_IDS`'s own doc), so it reaches `_start_filter`
        ahead of a details table's own real focus too, rather than relying
        on this method ever having run first."""
        if "CharTyped" in event:
            self._edit_insert(event["CharTyped"])
            return True
        table = event.get("DataTable")
        if isinstance(table, (list, tuple)) and len(table) == 2 and "RowActivated" in table[1]:
            # The engine keeps key focus on a table that was clicked and
            # rewrites Enter into `RowActivated` from its *own* selection
            # state, even though `_details_pane` paints no selection while a
            # box is open -- so that Enter arrives here as an activation.
            # It was meant for the box.
            self._commit_edit()
            return True
        key = _event_key(event)
        if key is None:
            return False
        if key == "Backspace":
            self._edit_backspace()
        elif key == "Enter":
            self._commit_edit()
        elif key == "Escape":
            self._cancel_edit()
        elif key == "Tab" and self.edit_mode == "goto":
            self._goto_complete()
        elif key == "Tab" and self.edit_mode == "rename":
            self._commit_rename_and_advance()
        elif len(key) == 1:
            self._edit_insert(key)
        # else: a non-printable named key (Up/Down/Tab outside "goto"/
        # "rename"/...) -- ignore.
        return True

    def _rename_box_new_name(self) -> str:
        """The full filename `_commit_edit` would try to rename
        `rename_target` to right now: the raw edit buffer, stripped, when
        editing the whole name (F2, `_rename_field is None`); otherwise
        that buffer spliced back onto `rename_target`'s *current* other
        half (#211's Get Info panel "Name:"/"Extension:" row) -- read
        fresh here rather than snapshotted when `_start_rename` opened the
        box, in case something else renamed the target in between. An
        edited name half left empty (no "." at all) is Finder's own "no
        extension" shape, not an error."""
        text = self.edit_text.strip()
        target = self.rename_target
        if self._rename_field is None or target is None:
            return text
        stem, suffix = ops._name_stem_suffix(target)
        if self._rename_field == "name":
            return f"{text}{suffix}"
        return f"{stem}.{text}" if text else stem

    def _commit_edit(self) -> None:
        """Enter: a rename becomes a real rename on disk; a filter's query
        was already live -- this just closes the box and leaves it applied.
        Clears the dirty-dot (C13) a pending rename set, same gate as
        `_start_rename`. A rename to a dotfile (`fs._renaming_to_hidden`,
        #75) doesn't commit straight away the first time through: it warns
        (`_request_hidden_rename_confirm`) and returns with the box still
        open, same as if Enter had never been pressed. `_hidden_rename_
        confirmed` is that warning's own "Use '.'" bypassing straight back
        into this method a second time, which is when the rename actually
        commits. "Go to Folder" (#76) is its own early branch: a path that
        doesn't resolve to a real folder (`self._node_for` still returns a
        node for one that doesn't exist -- `is_dir` is just `False` on it)
        sets `edit_error` and returns with the field still open instead of
        falling through to the common close below, the same "stay open on
        a bad name" shape the hidden-rename confirm just above uses -- a
        duplicate-name/invalid-character rename (`ops._rename` returning
        `False`, its own `edit_error` already set) takes that same early
        return rather than the common close."""
        if self.edit_mode == "goto":
            target = os.path.expanduser(self.edit_text.strip()) or str(self.cursor.path)
            node = self._node_for(Path(target))
            if not node.is_dir:
                shown = self.edit_text.strip()
                if node.path.exists():
                    self.edit_error = f"“{shown}” is not a folder"
                else:
                    self.edit_error = f"can't find “{shown}”"
                return
            self._navigate(node)
            self.edit_mode = None
            self.edit_text = ""
            self.edit_error = None
            return
        if self.edit_mode == "rename" and not self._hidden_rename_confirmed:
            new_name = self._rename_box_new_name()
            target = self.rename_target
            if (
                target is not None
                and new_name
                and new_name != target.name
                and _renaming_to_hidden(new_name)
            ):
                self._request_hidden_rename_confirm(target, new_name)
                return
        self._hidden_rename_confirmed = False
        was_renaming = self.edit_mode == "rename"
        if was_renaming:
            if not self._rename(self.rename_target, self._rename_box_new_name()):
                return  # duplicate name/invalid character: `edit_error` is set, box stays open
        elif self.edit_mode == "search":
            self.table_focus = True  # results stay; the keyboard goes back to the list
        self.edit_mode = None
        self.rename_target = None
        self.edit_text = ""
        self.edit_error = None
        self._rename_field = None
        if was_renaming and self.native_window_chrome:
            self.actions.set_document_edited(False)

    def _commit_rename_and_advance(self) -> None:
        """Tab while the rename box is open (Explorer convention): commit
        the row being renamed, then reopen the box on whichever row sits
        directly below it in the details table's own display order right
        now -- `_visible_children`, the same list a rename's own re-sort
        (`ops._perform_rename`) may just have moved things around in, so
        "next" means the next row actually on screen, not wherever the
        renamed row used to sit. `_commit_edit` already declines to close
        the box over a rejected rename (a duplicate name, an invalid
        character, or the hidden-rename confirm taking over) -- `edit_mode`
        staying `"rename"` after it returns is exactly that signal, so this
        leaves the box open on the same row instead of advancing, same as
        a bare Enter would. Identity (`is`), not `Node.__eq__`, finds the
        renamed row's own new position -- a dataclass `__eq__` walks every
        field, parent/children included, the same cost #48's review found
        too expensive to run per row."""
        target = self.rename_target
        folder = self.cursor
        self._commit_edit()
        if self.edit_mode is not None or target is None:
            return  # rejected, or the hidden-rename confirm dialog took over
        children = self._visible_children(folder)
        index = next((i for i, c in enumerate(children) if c is target), None)
        if index is None or index + 1 >= len(children):
            return  # renamed out of this listing, or already the last row
        next_node = children[index + 1]
        self._set_selected_file(next_node)
        self._start_rename(next_node)

    def _cancel_edit(self) -> None:
        """Escape: discard the rename (or clear the filter query) and close
        the box -- or, for "Go to Folder" (#76), just restore the crumbs,
        same as the field never having opened. Same dirty-dot clear as
        `_commit_edit` when the box being cancelled was a rename, not a
        filter."""
        was_renaming = self.edit_mode == "rename"
        if self.edit_mode == "filter":
            self.filter_text = ""
        elif self.edit_mode == "search" and _search_of(self.cursor) is not None:
            self._close_tab(self.active_tab)  # Finder: Esc in the field ends the search
        self.edit_mode = None
        self.rename_target = None
        self.edit_text = ""
        self.edit_error = None
        self._rename_field = None
        if was_renaming and self.native_window_chrome:
            self.actions.set_document_edited(False)

    # `_rename`/`_new_folder`/`_duplicate`/`_copy`/`_paste`/`_add_child` are
    # `ops.py`'s own.

    def _tag_color_for(self, node: Node) -> str | None:
        """`node`'s own Finder tag color (one of `TAG_COLOR_NAMES`), or
        `None` for no tag -- cached per path so painting a tab's whole
        listing re-reads it at most once per folder visit, not once per
        row on every single frame (`render()` rebuilds the tree every
        frame, per this module's own doc; `_MacTagReader.get` is an
        in-process `ctypes` call rather than a subprocess spawn, but it's
        still real I/O plus a plist parse, worth skipping on a cache hit).
        `_set_tag_color` invalidates its own entry immediately; `_refresh`
        (manual reload or an `enable_fs_watch` re-scan) invalidates every
        entry for the reloaded folder's children too, since a Finder tag
        set outside this app (or outside this session) wouldn't otherwise
        show up until restart."""
        path = node.path
        if path not in self._tag_cache:
            self._tag_cache[path] = self._tag_reader.get(path)
        return self._tag_cache[path]

    def _set_tag_color(self, node: Node, color: str | None) -> None:
        """Apply `color` (one of `TAG_COLOR_NAMES`, or `None` to clear it)
        as `node`'s own Finder tag, through `self._tag_reader` -- real xattr
        I/O on macOS, a recording stub in a test. Updates the cache
        `_tag_color_for` reads immediately, so the very next render shows
        the right colored dot with no reload needed. Reports (rather than
        applies) a failed write: `self._tag_reader.set` raises `OSError`
        on one, same as every other file op in this class catches and
        reports instead of updating state as if it had worked."""
        try:
            self._tag_reader.set(node.path, color)
        except OSError as exc:
            self.message = f"couldn't tag {node.name}: {exc}"
            return
        self._tag_cache[node.path] = color
        self.message = f"tagged {node.name}: {color}" if color else f"removed {node.name}'s tag"

    def _request_get_info(self, node: Node | None) -> None:
        """Get Info/Properties (#209): opens the non-modal panel docked in
        the preview column (`views.info.info_pane`, swapped in by `_render`
        whenever `info_panel_open` is set) instead of the modal dialog this
        replaced. Unlike that dialog, this never takes real engine focus --
        there is no `set_focus(_NO_FOCUS_ID)` call here at all -- and the
        panel's own content is never built here either: it reads
        `_selection_candidates()` itself, fresh, on every frame
        (`views.info.info_pane`'s own doc), so it keeps following the
        selection with no further action from this method once it's open.
        `ensure_loaded` still runs up front for a folder target, the same
        one-shot "make sure its children are scanned" step the old dialog
        did -- `views.info.single_node_lines`'s own recursive Size total
        (`fm._folder_size_text`, #210) runs its own background walk
        instead, but a folder this panel is about to show is also the one
        about to be outline-expandable/watched, which still wants a real
        load."""
        if node is None:
            self.message = "select something to get info about"
            return
        if node.is_dir:
            ensure_loaded(node, show_hidden=self.show_hidden)
        self.info_panel_open = True

    def _request_get_info_many(self, nodes: list[Node]) -> None:
        """Get Info/Properties (#48, #209) for a multi-row selection:
        delegates straight to `_request_get_info` for zero or one node, so
        a plain click's one-row selection reads exactly as it did before
        #48. For more than one, just opens the same panel --
        `views.info.info_pane` reads the live selection itself and builds
        the aggregate summary (`views.info.multi_node_lines`) whenever
        there's more than one node selected, so there is nothing left for
        this method to precompute."""
        if len(nodes) <= 1:
            self._request_get_info(nodes[0] if nodes else None)
            return
        self.info_panel_open = True

    def _request_hidden_rename_confirm(self, target: Node, new_name: str) -> None:
        """`_commit_edit`'s own guard: `new_name` would hide `target`
        (`fs._renaming_to_hidden`). Doesn't refuse the way a path
        separator or a bare-dots name does (`fs._invalid_rename_name`) --
        a leading dot is a deliberate, common way to hide an entry on this
        app's own terms (`Model.show_hidden`), not a typo -- so it warns
        instead. "Use '.'" resolves through `_on_dialog_resolved` into
        `_hidden_rename_confirmed = True` then a second `_commit_edit()`
        call, which is this guard's own one-shot bypass; "Cancel" leaves
        the rename box open exactly as it was -- unlike Escape
        (`_cancel_edit`), which discards the whole edit. Drops real focus
        to `_NO_FOCUS_ID` first, same reason `_show_help`'s own doc gives:
        a long enough `new_name` can still widen this one past the
        details grid's own left border column, and a `DataTable` that
        still has real engine focus keeps painting that border through
        the dialog on top of it. `_on_dialog_resolved` hands focus back
        to the grid once the dialog closes."""
        self.actions.set_focus(_NO_FOCUS_ID)
        self.actions.show_overlay(
            "message_dialog",
            {
                "title": "Rename",
                "body": f'"{new_name}" will be hidden.',
                "buttons": [
                    {"id": "cancel_hidden_rename", "label": "Cancel", "is_cancel": True},
                    {"id": "use_dot", "label": 'Use "."', "is_default": True},
                ],
            },
        )

    def _request_delete(self, node: Node | None) -> None:
        """Delete/the context menu's own trash item for a single `node`:
        once Undo is a trustworthy safety net (`SKIP_DELETE_CONFIRM` --
        already true on Windows and Linux; macOS still confirms every
        time until `restore_from_trash` works there too, JDonaghy/
        quadraui#3096), this trashes `node` straight away, same as
        Explorer's own `Delete`/Nautilus's own Undo-toast convention --
        no dialog at all. Otherwise puts up a Cancel/`DELETE_VERB` confirm
        dialog instead. Drops real focus to `_NO_FOCUS_ID` first, same
        reason `_show_help`'s own doc gives: a long enough `node.name` can
        still widen this one past the details grid's own left border
        column, and a `DataTable` that still has real engine focus keeps
        painting that border through the dialog on top of it. `_on_dialog_
        resolved` hands focus back to the grid once the dialog closes."""
        if node is None:
            self.message = f"select something to move to the {ops.TRASH_NOUN}"
            return
        if self._protected(node):
            self.message = f"can't move {node.name or node.path} to the {ops.TRASH_NOUN}"
            return
        if ops.SKIP_DELETE_CONFIRM:
            self._trash(node)
            return
        self._delete_target = node
        kind = "folder" if node.is_dir else "file"
        self.actions.set_focus(_NO_FOCUS_ID)
        self.actions.show_overlay(
            "message_dialog",
            {
                "title": ops.DELETE_VERB,
                "body": f'Move "{node.name}" ({kind}) to the {ops.TRASH_NOUN}?',
                "buttons": [
                    {"id": "cancel", "label": "Cancel", "is_cancel": True},
                    {
                        "id": "delete",
                        "label": ops.DELETE_VERB,
                        "is_default": True,
                        # `message_dialog_options_from_buttons` forwards
                        # `spec` into `MessageDialogButton`
                        # (`quadraui-binding-core/src/engine.rs`), reached
                        # through `QuiAppActions.show_overlay("message_dialog",
                        # ...)` (`quadraui-py/src/lib.rs`). The TUI honours
                        # it; native GTK/macOS/Win32 *alerts* still ignore a
                        # button spec at this pinned SHA -- an upstream
                        # per-backend fence (documented in the commit that
                        # added this forwarding), not a bug this app can
                        # work around. `spec["label"]` shares `DELETE_VERB`
                        # with the button's own `label` above so the two can
                        # never silently drift apart.
                        "spec": {
                            "label": ops.DELETE_VERB,
                            "variant": "Danger",
                            "icon": {"codicon": "trash", "fallback": ""},
                        },
                    },
                ],
                "severity": "warning",
            },
        )

    def _request_delete_many(self, nodes: list[Node]) -> None:
        """Move to Trash (#48) for a multi-row selection: delegates straight
        to `_request_delete` for zero or one node, so a plain click's
        one-row selection reads exactly as it did before #48. For more than
        one, refuses the whole batch (same message `_request_delete` gives
        for one) if any of them is protected, rather than silently trashing
        the rest -- Finder's own multi-trash does the same all-or-nothing
        refusal when a selection includes something it won't delete.
        `_request_delete`'s own `SKIP_DELETE_CONFIRM` short-circuit applies
        here too, straight to `_trash_many`."""
        if len(nodes) <= 1:
            self._request_delete(nodes[0] if nodes else None)
            return
        protected = next((n for n in nodes if self._protected(n)), None)
        if protected is not None:
            self.message = f"can't move {protected.name or protected.path} to the {ops.TRASH_NOUN}"
            return
        if ops.SKIP_DELETE_CONFIRM:
            self._trash_many(nodes)
            return
        self._delete_target = list(nodes)
        self.actions.set_focus(_NO_FOCUS_ID)
        self.actions.show_overlay(
            "message_dialog",
            {
                "title": ops.DELETE_VERB,
                "body": f"Move {len(nodes)} items to the {ops.TRASH_NOUN}?",
                "buttons": [
                    {"id": "cancel", "label": "Cancel", "is_cancel": True},
                    {
                        "id": "delete",
                        "label": ops.DELETE_VERB,
                        "is_default": True,
                        "spec": {
                            "label": ops.DELETE_VERB,
                            "variant": "Danger",
                            "icon": {"codicon": "trash", "fallback": ""},
                        },
                    },
                ],
                "severity": "warning",
            },
        )

    def _on_dialog_resolved(self, button_id: str) -> None:
        """The confirm dialog closed with `button_id`: trash on "delete".
        Only one dialog is ever open at a time, so whichever pending target
        this wasn't for is already `None`. "use_dot"/"cancel_hidden_rename"
        (#75, `_request_hidden_rename_confirm`) need no pending target of
        their own: the rename box's `rename_target`/`edit_text` are still
        sitting there untouched, since `_commit_edit` returned early
        without clearing them. Ends by handing real focus back to whichever
        widget owns the keyboard now (`_focus_grid`) -- every dialog this
        method resolves (`_show_help`, the hidden-rename warning, the
        delete confirm) drops real focus to `_NO_FOCUS_ID` before showing
        itself, each for its own doc's own reason; this is the one place
        that hands it back, regardless of which of them it was. Get Info's
        own "Tags…" no longer resolves through here at all (#209): it's a
        panel segment now, not a dialog button, so its click handler
        (`views.info._tags_leaf`) calls `_open_tag_picker` straight away.

        #198's own conflict/error dialogs route to their own dedicated
        `_on_conflict_button`/`_on_error_button` instead -- both have their
        own "only resolve once a terminal answer, not 'Apply to All'"
        logic this method's own single pass-through shape doesn't fit."""
        if button_id.startswith("conflict_"):
            self._on_conflict_button(button_id)
            return
        if button_id.startswith("batch_error_"):
            self._on_error_button(button_id)
            return
        target = self._delete_target
        self._delete_target = None
        if button_id == "delete" and target is not None:
            if isinstance(target, list):
                self._trash_many(target)
            else:
                self._trash(target)
        if button_id == "use_dot":
            self._hidden_rename_confirmed = True
            self._commit_edit()
        # "cancel_hidden_rename": nothing to do -- the rename box is
        # already exactly as it was, same "keep editing" result Escape
        # does not give.
        self._focus_grid()

    def _drain_replace(self) -> None:
        """`REPLACE_WAKE`: run whatever `_OpsMixin._begin_replace` queued
        (#198) -- the actual copy/move onto a conflict's own "Replace"
        target, safe only now that the `move_to_trash` it queued a moment
        earlier has had this one extra dispatch's own action-queue drain
        to actually land. A no-op if nothing is pending (there never is
        more than one `REPLACE_WAKE` in flight at once, same "one dialog
        at a time" story `self._pending_conflict` already tells, but this
        stays defensive the same way `_cancel_task` does for its own
        already-gone case)."""
        pending = self._pending_replace
        self._pending_replace = None
        if pending is not None:
            pending()

    def _show_conflict_dialog(self, pending: _PendingConflict) -> None:
        """Puts up the compact Replace/Keep Both/Skip/Stop modal for
        `pending.info`, or re-shows it with "Apply to All"'s own checkmark
        toggled (`_on_conflict_button`'s own "conflict_apply_all" branch --
        a toggle, not a terminal answer, re-shows rather than resolves).
        Drops real focus to `_NO_FOCUS_ID` first, same reason every other
        dialog in this app does (`_request_delete`'s own doc): `_on_
        conflict_button`/`_on_conflict_mnemonic` hand it back once this
        one resolves."""
        self.actions.set_focus(_NO_FOCUS_ID)
        self.actions.show_overlay(
            "message_dialog", overlays.conflict_dialog_payload(pending.info, apply_to_all=pending.apply_to_all)
        )

    def _on_conflict_button(self, button_id: str) -> None:
        """A button on the conflict dialog (`overlays.conflict_dialog_
        payload`'s own ids) resolved: "conflict_apply_all" is a toggle,
        not an answer -- flips `pending.apply_to_all` and re-shows the
        same dialog rather than clearing `self._pending_conflict`.
        "conflict_stop" abandons the rest of the batch, keeping whatever
        already landed; any other id applies that one action to `pending.
        info.node` (remembering it for every later conflict in this same
        batch too, if "Apply to All" is checked) and resumes -- see
        `ops._PendingConflict`'s own doc."""
        pending = self._pending_conflict
        if pending is None:
            return
        if button_id == "conflict_apply_all":
            pending.apply_to_all = not pending.apply_to_all
            self._show_conflict_dialog(pending)
            return
        self._pending_conflict = None
        if button_id == "conflict_stop":
            pending.stop()
        else:
            action = {
                "conflict_replace": "replace",
                "conflict_keep_both": "keep_both",
                "conflict_skip": "skip",
            }[button_id]
            pending.settle(action, pending.apply_to_all)
        self._focus_grid()

    def _on_conflict_mnemonic(self, key: str) -> None:
        """TUI mnemonics for the conflict dialog (#198's own "compact
        modal" rule -- r/k/s/a, named in `overlays.conflict_dialog_
        payload`'s own body text rather than on each button's own
        `label`, which has no room left to spell them out too -- that
        function's own doc covers why): a raw `Char` key `_handle` routes
        here while `self._pending_conflict` is set, same effect as
        clicking the matching button. "Stop" has no letter of its own --
        Escape already resolves it (`is_cancel`, same convention every
        other dialog in this app uses), so there is no third way to reach
        it to keep in sync here.

        A real button click (or Enter/Escape) is resolved by the backend,
        which removes the dialog's own box as part of that; a raw `Char`
        key is not -- `_handle`'s own doc on why this is reached at all
        says the dialog doesn't consume it. "r"/"k"/"s" settle the
        conflict the same way `_on_conflict_button` already does for a
        click, but then still have a stacked box to clear themselves,
        the same synthetic-resolve case `_open_tag_picker`'s own doc
        names. "a" is the one exception: it's a toggle, not an answer, and
        `_on_conflict_button` already re-shows the very same dialog for it
        -- nothing here to dismiss."""
        self._on_conflict_button(
            {"r": "conflict_replace", "k": "conflict_keep_both", "s": "conflict_skip", "a": "conflict_apply_all"}[
                key
            ]
        )
        if key != "a":
            self.actions.dismiss_overlay("message_dialog")

    def _show_error_dialog(self, pending: _PendingError) -> None:
        """Puts up the Skip/Stop modal for `pending.item.error`, naming the
        item and the OS's own reason (`overlays.batch_error_dialog_
        payload`). Drops real focus to `_NO_FOCUS_ID` first, same reason
        every other dialog in this app does."""
        self.actions.set_focus(_NO_FOCUS_ID)
        self.actions.show_overlay(
            "message_dialog", overlays.batch_error_dialog_payload(pending.item.source.name, pending.item.error or "")
        )

    def _on_error_button(self, button_id: str) -> None:
        """A button on the error dialog resolved: "batch_error_stop"
        abandons the rest of the batch, keeping whatever already landed;
        anything else (just "batch_error_skip" today) resumes past the
        one item that failed."""
        pending = self._pending_error
        if pending is None:
            return
        self._pending_error = None
        if button_id == "batch_error_stop":
            pending.stop()
        else:
            pending.skip()
        self._focus_grid()

    def _toolbar_menu_anchor(self) -> tuple[float, float, float, float]:
        """Where a toolbar dropdown (`chrome.toolbar_bar`) opens: just below
        the toolbar row, at the pointer's own x when the last pointer position
        seen was on that row (a click on the button), else at the strip's left
        edge (a keyboard activation, where there is no pointer to read). The
        engine hands a `MenuButton` request no anchor rect of its own
        (JDonaghy/quadraui#3647), so this stands in for it."""
        rows = 2 + (1 if len(self.open) > 1 else 0)  # menu bar, [tab bar,] toolbar
        top = (rows - 1) * self._chrome_line_height
        bottom = rows * self._chrome_line_height
        pointer = self._last_pointer
        if pointer is not None and self._pointer_driven:
            # A click: open where the pointer is. (The row maths above only
            # holds on the TUI -- natively the menu bar is the OS's, so the
            # toolbar sits a row higher and a range check would miss.)
            if top <= pointer[1] < bottom:
                return (pointer[0], bottom, 0.0, 0.0)
            if self.pixel_badges:  # real native window: the TUI row maths above does not hold
                return (pointer[0], pointer[1] + 0.5 * self._chrome_line_height, 0.0, 0.0)
        return (2.0, bottom, 0.0, 0.0)

    def _on_toolbar_menu(self, menu_id: str) -> None:
        """A `chrome.toolbar_bar` `MenuButton` was clicked (or activated from
        the keyboard): put up its dropdown through the ordinary context-menu
        overlay, so a pick arrives as the same `ContextMenuItemActivated`
        `_on_menu_item` already handles. View/Sort act on the folder being
        browsed, Tag/Share on the selection (the folder itself when nothing
        is selected, for Share), and "..." is exactly the selection's
        right-click menu."""
        anchor = self._toolbar_menu_anchor()
        nodes = self._selection_candidates()
        if menu_id == chrome.TOOLBAR_MORE_ID:
            self._request_context_menu(nodes, anchor)
            return
        if menu_id == chrome.TOOLBAR_VIEW_ID:
            self._menu_target = self._search_root()
            items = overlays.view_menu_items(self)
        elif menu_id == chrome.TOOLBAR_SORT_ID:
            self._menu_target = self._search_root()
            items = overlays.toolbar_sort_menu_items(self)
        elif menu_id == chrome.TOOLBAR_TAG_ID:
            if len(nodes) != 1 or not self._tags_supported:
                return  # nothing (or too much) to tag
            self._menu_target = nodes[0]
            items = overlays.tag_menu_items(self, nodes[0])
        elif menu_id == chrome.TOOLBAR_SHARE_ID:
            targets = nodes or [self._search_root()]
            self._menu_target = targets
            items = overlays.share_menu_items(self, targets)
        else:
            return
        self.actions.show_overlay("context_menu", {"items": items}, anchor)

    def _request_context_menu(
        self, nodes: list[Node], anchor: tuple[float, float, float, float] = (2.0, 2.0, 0.0, 0.0)
    ) -> None:
        """Put up a context menu for `nodes` -- Finder's own background
        menu for an empty `nodes` (nothing selected), like a right-click on
        a listing's empty space (`overlays.background_context_menu_items`'s
        own doc). "New Folder" and "Paste" are the two exceptions there:
        they always act on `self.cursor`, not on whatever this menu's own
        target is, the same way Finder's New Folder/Paste always land in
        the folder you're looking at, never relative to a selected row --
        `_on_menu_item` reaches `_new_folder`/`_paste` themselves for that
        reason, instead of passing them `self._menu_target`.

        `anchor` is the `(x, y, width, height)` rect `show_overlay`'s own
        anchor tuple takes -- the real pointer cell for an actual right-
        click (`_on_row_context_menu_requested`, the `"MouseUp"` empty-
        space branch in `_dispatch`), or this method's own default, the
        fixed top-left corner `Menu`/Shift+F10's keyboard path (no pointer
        to anchor on) still falls back to.

        More than one node (#48) is a multi-row selection's own menu
        instead: `overlays.context_menu_items_many`'s narrower set --
        there is no single row left for Open/Reveal/Rename/Tags/New
        Folder/Paste to act on. `overlays.context_menu_items`/
        `context_menu_items_many`/`overlays.background_context_menu_items`
        build each `items` list itself; this method only decides *when* to
        show one and which.

        A single real target that's a folder also gets "Add to Sidebar"
        (#163), appended last -- after "Move to Trash", same "newer item
        goes after the existing ones" precedent `overlays.
        context_menu_items`'s own doc already set for Rename/Duplicate/
        Copy/New Folder/Paste. Already pinned, it reads "Remove from
        Sidebar" instead (`_favorite_menu_item`), the exact same item id a
        pinned sidebar row's own context menu (`_on_sidebar_context_menu`)
        offers -- `_on_menu_item` doesn't care which menu it came from."""
        if len(nodes) > 1:
            self._menu_target = list(nodes)
            self.actions.show_overlay(
                "context_menu", {"items": overlays.context_menu_items_many(self, nodes)}, anchor
            )
            return
        if not nodes:
            folder = self._search_root()
            self._menu_target = folder
            self.actions.show_overlay(
                "context_menu", {"items": overlays.background_context_menu_items(self, folder)}, anchor
            )
            return
        target = nodes[0]
        self._menu_target = target
        items = overlays.context_menu_items(self, target)
        if target.is_dir:
            items.append(self._favorite_menu_item(target.path))
        self.actions.show_overlay("context_menu", {"items": items}, anchor)

    def _favorite_menu_item(self, path: Path) -> dict:
        """The "Add to Sidebar" / "Remove from Sidebar" item (#163) for
        `path`, toggled by whether it's currently pinned
        (`self._favorite_paths`)."""
        if is_favorite(path, self._favorite_paths):
            return {"id": "remove_from_sidebar", "label": _styled_text("Remove from Sidebar")}
        return {"id": "add_to_sidebar", "label": _styled_text("Add to Sidebar")}

    def _on_sidebar_context_menu(self, path: list[int]) -> None:
        """A sidebar-tree right-click (#163; `views.sidebar.sidebar_leaf`'s
        own `on_context_menu`, the `Tree::on_context_menu` callback
        `_handle`'s module doc notes this app didn't wire up yet): offers
        "Remove from Sidebar" on a pinned row -- the only sidebar row a
        right-click does anything for. A section header, or one of the
        platform's own default places (Desktop, Downloads, a mounted
        volume...), has nothing a user pinned there to remove, so this is
        a no-op for either."""
        entry = self._sidebar_entry(path)
        if not isinstance(entry, Place) or not is_favorite(entry.path, self._favorite_paths):
            return
        self._menu_target = entry.path
        self.actions.show_overlay(
            "context_menu",
            {"items": [{"id": "remove_from_sidebar", "label": _styled_text("Remove from Sidebar")}]},
            (2, 2, 0.0, 0.0),
        )

    def _add_favorite(self, path: Path) -> None:
        """Pin `path` (#163's "Add to Sidebar"): persist it and rebuild
        `self.sections` so the pinned row shows up in the sidebar on the
        very next render."""
        self._favorite_paths = add_favorite(path, self._favorites_path)
        self._refresh_favorites()

    def _remove_favorite(self, path: Path) -> None:
        """Unpin `path` (#163's "Remove from Sidebar")."""
        self._favorite_paths = remove_favorite(path, self._favorites_path)
        self._refresh_favorites()

    def _refresh_favorites(self) -> None:
        """Rebuild `self.sections` from `self._raw_sections` (the host
        OS's own places, or a test's fixed set -- untouched) merged with
        the current `self._favorite_paths`, then drop any `VirtualPlace`
        row (#164, Recents/a tag) this session can't actually serve. Run
        after every pin/unpin -- `favorites.merge_favorites` builds a
        fresh list rather than mutating anything in place (`Place`/
        `PlaceSection` are both frozen dataclasses), so this is the one
        place that has to re-point `self.sections` at it -- and up front by
        `__init__` itself, once `_tags_supported`/`_recents_query`/
        `_tag_query` are all set, rather than duplicating this same two-call
        pipeline there."""
        sections = merge_favorites(self._raw_sections, self._favorite_paths)
        self.sections = drop_unsupported_virtual_places(
            sections,
            recents_supported=self._recents_query is not None,
            # Both the reader (a real Mac's xattr-backed one, not
            # `_NullTagReader`) and the query runner (`mdfind` present) have
            # to be available -- the reader alone would show a "Tags" row
            # that fails the moment it's clicked (`_run_virtual_listing`'s
            # own "no runner" branch) rather than not appearing at all.
            tags_supported=self._tags_supported and self._tag_query is not None,
        )

    def _open_tag_picker(self, node: Node) -> None:
        """Get Info's "Tags…" row (#54, #209): opens `overlays.tag_menu_items(node)`
        as a standalone context menu, with `self._menu_target` set to `node`
        so `_on_menu_item`'s existing `"tag:<name>"` handling applies the
        pick -- the exact same path a right-click's own "Tags" submenu
        uses, just reached from a different door. The Get Info panel
        (`views.info._tags_leaf`) calls this straight from its own click
        handler; it's not a dialog's own button, so there's no dialog to
        dismiss or resolve first the way the modal Get Info this replaced
        once needed."""
        self._menu_target = node
        self.actions.show_overlay("context_menu", {"items": overlays.tag_menu_items(self, node)}, (2, 2, 0.0, 0.0))

    def _on_menu_item(self, item_id: str) -> None:
        """A `ContextMenuItemActivated` event: a tray-menu item (C13) fires
        through the same event type a right-click context menu's item
        does (see `_tray_menu_items`'s own doc), so those two ids are
        checked first, independent of `self._menu_target` -- Show Tasks'
        own `"cancel_task:<id>"` rows (#197) the same way, since that
        overlay is never about a single node either. Otherwise, run the
        matching action on `self._menu_target` (set when the context menu
        was requested).

        `tests/test_window_tray.py`'s tray-activation tests push this
        event directly and pin down that it reaches here correctly --
        whether a real native window's menu click actually enqueues it in
        the first place is a `quadraui` backend concern (its AppKit path
        only forces the `drawRect:` that drains a queued tray-menu
        activation when the app's own window happens to be `keyWindow` at
        click time -- see `quadraui::macos::tray::QuadraMenuTarget`), not
        this app's.

        `self._menu_target` is a `list[Node]` after #48's own multi-row
        branch (`_request_context_menu`) or #76's own `_on_crumb_menu`
        sibling dropdown; every id either of those menus actually offers
        (`overlays.context_menu_items_many`, `goto_sibling:<index>`) reads
        the whole list -- the rest only ever see a single-node target and
        keep reading `nodes[0]`, unchanged from before #48. It's a bare
        `Path` instead of a `Node` (#163) when this came from a pinned
        sidebar row's own "Remove from Sidebar" (`_on_sidebar_context_menu`)
        -- `add_to_sidebar`/`remove_from_sidebar` below read `node` as
        whichever of the two it is."""
        if item_id == TRAY_MENU_OPEN_HOME_ID:
            self.actions.open_path(str(Path.home()))
            return
        if item_id == TRAY_MENU_QUIT_ID:
            self._request_quit()
            return
        if item_id.startswith("cancel_task:"):
            # Show Tasks' own per-job Cancel (#197, `overlays.
            # tasks_overlay_items`) -- checked up front, same as the two
            # tray ids above, since this overlay never sets
            # `self._menu_target` (there is no single node it's about).
            self._cancel_task(item_id[len("cancel_task:") :])
            return
        target = self._menu_target
        self._menu_target = None
        if target is None:
            return
        nodes = target if isinstance(target, list) else [target]
        node = nodes[0]
        if item_id == "add_to_sidebar":
            self._add_favorite(node if isinstance(node, Path) else node.path)
        elif item_id == "remove_from_sidebar":
            self._remove_favorite(node if isinstance(node, Path) else node.path)
        elif item_id == "open":
            self._open_selected_file(node)
        elif item_id == "open_in_editor":
            self._open_in_editor(node)
        elif item_id.startswith("open_with:"):
            # `overlays.open_with_menu_items`'s own "Open With" submenu
            # (#99) -- `handler_id` is either a real `list_handlers` app id
            # or `ops.OPEN_WITH_EDITOR_ID`, that submenu's own `--tui`-only
            # `$EDITOR` entry; `_open_with_handler` tells the two apart.
            self._open_with_handler(node, item_id[len("open_with:") :])
        elif item_id == "open_in_new_tab":
            resolved = self._resolve_result(node)
            if resolved is not None:
                self._open(resolved)
        elif item_id == "reveal":
            self._reveal_in_os(node)
        elif item_id == "get_info":
            self._request_get_info_many(nodes)
        elif item_id.startswith("tag:"):
            color = item_id[len("tag:") :]
            # Guard against an unexpected id: every real id comes from
            # `_tag_menu_items`, but this same handler is also the arrival
            # point for tray-menu ids from elsewhere, and `_set_tag_color`
            # -> `_MacTagReader.set` would otherwise `KeyError` on one.
            if color == "None":
                self._set_tag_color(node, None)
            elif color in TAG_COLOR_NAMES:
                self._set_tag_color(node, color)
        elif item_id == "rename":
            self._start_rename(node)
        elif item_id == "duplicate":
            self._duplicate_many(nodes)
        elif item_id == "make_alias":
            self._make_alias(node)
        elif item_id == "compress":
            self._compress_many(nodes)
        elif item_id == "show_package_contents":
            self._show_package_contents(node)
        elif item_id == "copy":
            self._copy_many(nodes)
        elif item_id == "copy_as_pathname":
            self._copy_as_pathname_many(nodes)
        elif item_id == "new_folder":
            self._new_folder()
        elif item_id == "new_document:text":
            # `overlays.new_document_menu_items`'s own Explorer-style entry
            # (#100) -- the Windows-style empty "New Text Document.txt".
            self._new_document(None)
        elif item_id.startswith("new_document:template:"):
            # `overlays.new_document_menu_items`'s own per-`~/Templates`-
            # entry id (#100); `_new_document` re-resolves the name against
            # a fresh scan rather than trusting this one carries a still-
            # valid `Path`.
            self._new_document(item_id[len("new_document:template:") :])
        elif item_id == "paste":
            self._paste()
        elif item_id == "trash":
            self._request_delete_many(nodes)
        elif item_id.startswith("sort_by:"):
            # `overlays.background_context_menu_items`'s own "Sort By"
            # submenu -- the same column-click resolution `_on_header_
            # clicked` already runs, reached from a menu pick instead of a
            # real header click.
            self._on_header_clicked(int(item_id[len("sort_by:") :]))
        elif item_id.startswith("sort_by_col:"):
            # `overlays.toolbar_sort_menu_items`'s own extra choices (Date
            # Created/Date Added/Tags): turn the column on for this folder
            # if it is hidden, then sort by it like a header click would.
            col_id = item_id[len("sort_by_col:") :]
            if col_id in self._settings.hidden_columns:
                self._toggle_column_visibility(col_id)
            ids = self._active_sort_column_ids()
            if col_id in ids:
                self._on_header_clicked(ids.index(col_id))
        elif item_id.startswith("view_as:"):
            self._set_view_mode(item_id[len("view_as:") :])
        elif item_id.startswith("column:"):
            # `overlays.background_context_menu_items`'s own "Columns"
            # submenu (#207) -- the same checkbox the View menu's "Show
            # View Options" submenu runs through `_on_menu_activated`.
            self._toggle_column_visibility(item_id[len("column:") :])
        elif item_id == "show_hidden":
            self._toggle_show_hidden()
        elif item_id.startswith("goto_sibling:"):
            # `_on_crumb_menu`'s own sibling-folder dropdown (#76) -- `nodes`
            # here is the whole sibling list it built, not a single-node
            # target, so this reads the clicked index out of it instead of
            # `nodes[0]` the way every branch above does.
            index = int(item_id[len("goto_sibling:") :])
            if 0 <= index < len(nodes):
                self._navigate(nodes[index])

    # `_on_toast_action`/`_trash`/`_forget`/`_remember` are `ops.py`'s own.

    def step(self, event: dict) -> None:
        """Push `event` and dispatch it. `QuiApp.step` also drains the
        deferred-action queue the handler may have filled (a confirm dialog, a
        context menu, a toast, an open/reveal/trash, or a `SystemThemeChanged`
        palette switch -- see `_dispatch`'s own doc), exactly as `run_tui`'s/
        `run_native`'s own pump does, so one call leaves the app in the state
        a real session would show.

        `run_in_terminal` (`ops.py`'s own module comment) is deferred like
        every other action above -- queued here, actually run inside this
        same `self.app.step()` call, where a backend that doesn't implement
        it raises `QuadrauiError` straight out of the drain, past
        `ops._run_in_terminal`'s own try/except around the *enqueue* call
        (which never fails). Caught here instead and turned into the same
        fallback message, rather than crashing the whole event pump over
        one unsupported deferred action."""
        self.app.push_event(event)
        try:
            self.app.step()
        except QuadrauiError as exc:
            if str(exc).startswith("run_in_terminal:"):
                self.message = ops._NEEDS_TERMINAL_SUSPEND
                return
            raise

    # The mixin modules `FileManager` is built from, dependency-first (a
    # module must appear after everything it imports from, so its own
    # `reload_modules` re-execution sees the fresh code of what it is built
    # on): `fs`/`places`/`tags` have no quadrafiles dependencies of their
    # own, `favorites` imports from `places`, `search` imports from `fs`,
    # `theme` has none, `ops` imports from `fs` and `search`, and
    # `native_chrome` imports from `search` and `theme`. `keymap` has no
    # quadrafiles dependencies of its own either
    # (only `quadraui._quadraui`), but comes after them anyway, right
    # before the `views` modules that read its command table. The three
    # `views` modules -- the render code that used to live in this file --
    # come next, in their own dependency order: `chrome` imports `keymap`
    # plus `search`/`theme`, `details` also imports `chrome` (`from .
    # import chrome`), and `overlays` imports `details`.
    # `enable_hot_reload()`'s default watch list (no arguments -- the
    # `--reload` shape in `cli.py` and this module's own `__main__`) watches
    # all of these plus this module itself, so an edit to any of them
    # hot-swaps, not just an edit to `app.py`.
    _HOT_RELOAD_DEPENDENCY_MODULES = (
        "quadrafiles.fs",
        "quadrafiles.fmt",
        "quadrafiles.model",
        "quadrafiles.places",
        "quadrafiles.favorites",
        "quadrafiles.tags",
        "quadrafiles.search",
        "quadrafiles.theme",
        "quadrafiles.ops",
        "quadrafiles.native_chrome",
        "quadrafiles.keymap",
        "quadrafiles.views.chrome",
        "quadrafiles.views.columns",
        "quadrafiles.views.details",
        "quadrafiles.views.overlays",
        "quadrafiles.views.sidebar",
    )

    # --- hot reload ----------------------------------------------------------
    #
    # Off by default; `quadrafiles --reload` turns it on (see cli.py). The
    # mechanics -- a `ModuleWatcher` stating the watched modules' source
    # files, a daemon thread posting `HOT_RELOAD_WAKE` through the waker on a
    # change, the re-import, the rollback on a broken edit -- all live on
    # `self.app` (`quadraui.app.App`, the app layer's own `enable_hot_reload`/
    # `reload`/`reload_if_changed`), not on this class: these methods are thin
    # pass-throughs that just supply this app's own default watch list.
    # `view`/`on_event` are bound methods (`__init__`'s own doc on `self.app`
    # construction), so `App.reload()`'s swap -- point the bound instance's
    # `__class__` at the reloaded class of the same qualified name -- lands on
    # `self` directly; there is no separate render trampoline to re-resolve
    # anything. What survives a reload:
    #
    #   * Everything on `self` -- the lazily built model, open tabs, cursor,
    #     filter/sort state. A reload only swaps `self.__class__` for the
    #     reloaded class of the same name; every attribute already on the
    #     instance stays put.
    #   * Framework widget state -- scroll offsets, the dragged split ratios,
    #     the active tab -- lives in the engine, keyed by widget id, and is
    #     never touched.
    #
    # What does not: module-level globals are re-executed (that is what
    # re-importing means), new attributes an edited `__init__` would set are
    # absent here (read those with `getattr(self, name, default)`), and `Node`
    # objects already in the model keep the class they were built with --
    # press `r` to re-read a folder with the new code. A broken edit keeps the
    # last good code running and sets `self.reload_error`, which the status
    # bar shows until a later successful reload clears it.

    def enable_hot_reload(self, *modules, interval: float | None = 0.5) -> None:
        """Watch `modules` (module objects or dotted names, re-imported in the
        order given -- list a dependency before the module importing from it)
        and reload them when their source files change. Default (no
        `modules` given, the `--reload` shape): `_HOT_RELOAD_DEPENDENCY_MODULES`
        -- the mixin modules this class is built from -- followed by the
        module this instance's class comes from, which must be an importable
        module, not a `__main__` script.

        With `interval` (seconds) a daemon thread checks the files and wakes
        the event loop on a change, so `run_tui()`/`run_native()` pick an edit
        up with no input; with `interval=None` nothing happens until
        `reload_if_changed()` is called (the shape tests use). Calling this
        again replaces the watch list."""
        if not modules:
            modules = (
                *self._HOT_RELOAD_DEPENDENCY_MODULES,
                sys.modules[type(self).__module__],
            )
        self.app.enable_hot_reload(*modules, interval=interval)

    def disable_hot_reload(self) -> None:
        """Stop watching (and stop the watcher thread, if any)."""
        self.app.disable_hot_reload()

    def reload_if_changed(self) -> bool:
        """`reload()` when a watched source file changed since the last check,
        else `False`. Needs `enable_hot_reload()` first."""
        return self.app.reload_if_changed()

    def reload(self) -> bool:
        """Re-import every watched module now and point this instance at the
        new code. On a broken edit the previous code stays in place, the
        exception lands on `reload_error`, and this returns `False`. `True`
        means the re-import and the class swap succeeded -- a render that
        raises with the new code is rolled back instead, so read
        `reload_error` after the next frame, not this return value, to know a
        reload stuck."""
        return self.app.reload()

    @property
    def reload_error(self) -> BaseException | None:
        """Last failed reload, shown in the status bar; `None` once a later
        reload succeeds. Lives on `self.app` -- see the section doc above.

        `self.app` itself does not exist yet the very first time this is
        read: constructing it (`App(..., view=self._render, ...)`, below)
        renders frame 0 synchronously, inside `QuiApp`'s own constructor,
        before the `self.app = App(...)` assignment that follows it
        completes -- the same ordering `_status_fg`'s own placeholder
        handles. No reload is possible before `self.app` exists, so `None`
        is the correct answer there, not a missing-attribute crash."""
        app = self.__dict__.get("app")
        return None if app is None else app.reload_error

    @property
    def reload_count(self) -> int:
        """Successful reloads so far, shown in the status bar as live proof a
        save took and session state is intact. Lives on `self.app` --
        `reload_error`'s own doc explains the `self.app`-does-not-exist-yet
        guard below."""
        app = self.__dict__.get("app")
        return 0 if app is None else app.reload_count

    # --- filesystem watch ------------------------------------------------------
    #
    # Off by default; wired on for a real `--tui`/`--native` session (see
    # cli.py), not here, so a bare `FileManager()` in a script or test never
    # gets a background thread it didn't ask for. Same shape as hot reload,
    # just watching folders instead of a module's source file: a daemon
    # thread stats their listings on an interval, posts `FS_WATCH_WAKE`
    # through the waker on a change, and the wake -- dispatched on the run
    # loop's own thread, like every other event -- re-runs the same
    # `ensure_loaded`/`_report_load_error` work `r` (`_refresh`) already does.
    # Dependency-free on purpose: polling a folder's `stat()`s is cheap
    # enough that a real OS-level watcher (inotify/FSEvents/
    # ReadDirectoryChangesW, e.g. the `watchdog` package) isn't worth this
    # app's first runtime dependency beyond `quadraui` itself for a first
    # pass -- revisit if the interval ever needs to drop low enough for that
    # tradeoff to flip.
    #
    # Two watchers, two fidelities (#93):
    #
    # `_fw_watcher` (`_FolderSnapshot`) is the active tab's own cursor only,
    # full-fidelity (a per-entry `stat()` pass below `_FULL_STAT_WATCH_LIMIT`)
    # -- exactly today's pre-#93 scope, unchanged. `_fw_extra`
    # (`_VisibleFolderWatch`) is everything else this frame's active tab
    # actually paints a folder listing for -- every outline level expanded
    # in list view, every open column in columns view, the preview pane's
    # own folder-summary target -- quick-signature only
    # (`_visible_watch_targets`/`_poll_visible_extras`), since there can be
    # many of these in play at once where there is only ever one cursor.
    # Switching tabs or drilling into a subfolder moves `_fw_watcher`'s own
    # watch there on the very next tick (`_fs_watch_loop` re-reads
    # `self.cursor.path` each time, not a path captured once at
    # `enable_fs_watch` time); `_visible_watch_targets` is recomputed fresh
    # every poll for the same reason.
    #
    # Every *other* open tab is not polled at all, continuously or
    # otherwise -- it isn't on screen, so there is nothing to repaint even
    # if it's stale. Instead it catches up the moment it's actually made
    # active (`_fs_watch_on_tab_switch`, from the `active_tab` setter,
    # reading `self.cursor` *after* the switch already landed -- never an
    # index captured before it, which an in-between list mutation like
    # `_close_tab`/`_reorder_tabs` could invalidate): a signature compare
    # against whatever that folder's baseline was the last time *it* was
    # active (kept fresh the whole time by the same polling every active
    # tab gets), reloading only if it drifted while inactive.
    # `_FolderSnapshot`/`_VisibleFolderWatch` both keep one baseline per
    # path rather than just the most recently watched one, so landing on a
    # folder this session hasn't watched before (a plain navigation, or a
    # tab's very first activation) takes a silent first baseline instead
    # of reading as "changed" -- a navigation must not itself trigger a
    # reload, which would stomp the selection `_go_up`/
    # `_navigate(select=...)` just set (see `tests/test_navigation.py`).

    def enable_fs_watch(self, interval: float | None = 1.0) -> None:
        """Watch every folder this frame's active tab actually shows --
        its own cursor, any expanded outline level, any open column, the
        previewed folder's own summary (#93) -- for changes made outside
        this app (Finder, another terminal, `rm`/`mv`, ...), and refresh
        whichever of those drifted the same way `r` already does for the
        cursor itself. Every other open tab catches up the moment it's
        activated instead of being polled while inactive. With `interval`
        (seconds) a daemon thread checks and wakes the event loop on a
        change, so a running `run_tui()`/`run_native()` session picks an
        external edit up with no input; with `interval=None` nothing
        happens until `fs_watch_if_changed()` is called (the shape tests
        use). Calling this again restarts the watch."""
        self.disable_fs_watch()
        self._fw_watcher = _FolderSnapshot()
        self._fw_watcher.snapshot(self.cursor.path)
        self._fw_extra = _VisibleFolderWatch()
        # Baseline every folder already visible right now (#93), the same
        # "arriving isn't an edit" first-snapshot `_fw_watcher` just took
        # for the cursor above -- `_VisibleFolderWatch.changed`'s own
        # silent-first-sight behavior only covers a folder *becoming*
        # visible after the watch is already running (a later expand, a
        # deeper column, a new preview target); without this, a folder
        # already open when `enable_fs_watch` is called would have no
        # baseline until the first poll *after* an edit, and that very
        # poll would just silently arm one instead of reporting the edit.
        for node in self._visible_watch_targets():
            self._fw_extra.snapshot(node.path)
        if interval is not None:
            stop = threading.Event()
            thread = threading.Thread(
                target=self._fs_watch_loop,
                args=(self.waker, interval, stop),
                name="quadrafiles-fs-watch",
                daemon=True,
            )
            self._fw_thread = (stop, thread)
            thread.start()

    def disable_fs_watch(self) -> None:
        """Stop watching (and stop the watcher thread, if any)."""
        if self._fw_thread is not None:
            stop, thread = self._fw_thread
            stop.set()
            thread.join(timeout=2.0)
            self._fw_thread = None
        self._fw_watcher = None
        self._fw_extra = None

    def _visible_watch_targets(self) -> list[Node]:
        """Every folder (#93) besides the active cursor itself (already
        covered, full-fidelity, by `self._fw_watcher`) that this frame's
        active tab actually paints a listing for: each outline level
        expanded under the cursor (`_expanded_descendants` -- `Node.
        expanded` only ever gets set by list view's own disclosure
        triangles, so this is naturally empty while in icon/gallery view,
        or in list view with nothing expanded), each open column in
        columns view (`columns._column_folders`), and the preview pane's
        own folder-summary target, when it's showing one. A search/
        virtual-listing (#164) tab contributes no outline/column targets
        -- there is no real folder behind either to watch -- but can
        still contribute a preview target (a search hit can name a real
        directory)."""
        targets: list[Node] = []
        cursor = self.cursor
        if _search_of(cursor) is None and _virtual_of(cursor) is None:
            if self.view_mode == "columns":
                targets.extend(n for n in columns._column_folders(self) if n is not cursor)
            else:
                targets.extend(_expanded_descendants(cursor))
        preview_target = self.selected_file
        if (
            self.preview_visible
            and preview_target is not None
            and preview_target.is_dir
            and preview_target is not cursor
        ):
            targets.append(preview_target)
        return targets

    def _poll_visible_extras(self) -> bool:
        """Compare+reload every `_visible_watch_targets()` folder against
        `self._fw_extra`'s own quick-signature baseline, reloading
        (`_reload_node`) and re-arming the baseline for each one that
        drifted. Returns whether anything changed, same `bool` convention
        `fs_watch_if_changed` already has for the active cursor. A no-op
        (returns `False`) with fs-watch off.

        Targets reload deepest-first: `_reload_node` on an ancestor
        replaces each descendant `Node` with a fresh one that shares the
        old one's `children` list, so a descendant reloaded *after* its
        ancestor would only refresh the orphaned old object, never the
        live one now in the tree. Reloading the descendant first lets the
        ancestor's reload carry the already-fresh listing across."""
        if self._fw_extra is None:
            return False
        changed_any = False
        targets = sorted(self._visible_watch_targets(), key=lambda n: len(n.path.parts), reverse=True)
        seen: set[int] = set()
        for node in targets:
            if id(node) in seen:
                continue
            seen.add(id(node))
            if self._fw_extra.changed(node.path):
                self._reload_node(node)
                self._fw_extra.snapshot(node.path)
                changed_any = True
        return changed_any

    def _fs_watch_on_tab_switch(self) -> None:
        """#93: the half of fs-watch that covers every open tab besides
        whichever one just became active -- called from the `active_tab`
        setter right after the switch lands, so `self.cursor` already
        names the tab being entered. If that folder drifted from its own
        last-known baseline while it sat inactive, reload it now, before
        this frame paints it, rather than silently showing stale content
        until the next unrelated reload. A tab that was active before got
        its baseline kept fresh the whole time by the ordinary continuous
        polling every active tab gets, so this only ever actually reloads
        something on a real external edit made while this specific tab
        sat inactive; a tab that's never been active before (just opened)
        has no baseline yet and reads as unchanged, same "arriving isn't
        an edit" rule `_FolderSnapshot.changed` already follows. A no-op
        with fs-watch off, or for a search/virtual-listing tab (no real
        folder behind either to baseline)."""
        if self._fw_watcher is None:
            return
        node = self.cursor
        if _search_of(node) is not None or _virtual_of(node) is not None:
            return
        if self._fw_watcher.changed(node.path):
            # `_reload_node` already repoints (or drops) a selection that
            # was one of `node`'s own old direct children -- see
            # `_rebind_stale_selection` -- so there is no extra "is it
            # still there" check to do here.
            self._reload_node(node)
            self._fw_watcher.snapshot(node.path)

    def _fs_watch_loop(self, waker, interval: float, stop: threading.Event) -> None:
        """Post `FS_WATCH_WAKE` on every tick anything `_fw_watcher`/
        `_fw_extra` is watching differs from its last-seen baseline. Reads
        `self._fw_watcher`/`self._fw_extra`/`self.cursor.path` fresh each
        tick rather than anything captured at `enable_fs_watch` time, the
        same "always reflects whatever the handler currently has" story
        `FileManager._watch_loop` follows for hot reload -- a tab switch or
        drill-down mid-session moves the watch with no extra wiring.
        Posting per tick instead of once per distinct change is the same
        safety net `_watch_loop`'s own doc describes: a wake a backend
        drops or coalesces still gets a fresh one next tick, since
        `changed()` stays `True` until something actually re-arms the
        baseline (`fs_watch_if_changed`). Only *compares* here, never
        reloads -- `changed()` on both watchers is read-only once a path
        has a baseline (`_VisibleFolderWatch.changed`'s own doc), so this
        is safe to run concurrently with the run loop's own thread; the
        actual reload (`_poll_visible_extras`/`_refresh`, which mutate
        `Node`s the render path reads) only ever happens from
        `fs_watch_if_changed`, dispatched on the run loop's own thread like
        every other event. `self.cursor` reads `self.open`/`self.active_tab`,
        both mutated on the run loop's own thread (e.g. `_close_tab`); the
        tiny window between the two mutations could raise `IndexError`
        here, which would otherwise kill this daemon thread for the rest
        of the session, so a tick that hits any transient error just waits
        for the next one instead of propagating."""
        while not stop.wait(interval):
            watcher = self._fw_watcher
            extra = self._fw_extra
            if watcher is None:
                continue
            try:
                cursor_is_folder = _search_of(self.cursor) is None and _virtual_of(self.cursor) is None
                changed = cursor_is_folder and watcher.changed(self.cursor.path)
                if not changed and extra is not None:
                    changed = any(extra.changed(n.path) for n in self._visible_watch_targets())
            except Exception:
                continue
            if changed:
                waker.post(FS_WATCH_WAKE)

    def fs_watch_if_changed(self) -> bool:
        """Refresh the active folder when the watcher noticed a change since
        the last check, and reload any other watched folder
        (`_poll_visible_extras`, #93) that drifted too. Returns whether
        anything changed. Needs `enable_fs_watch()` first."""
        if self._fw_watcher is None:
            raise RuntimeError("enable_fs_watch() has not been called")
        changed_any = False
        if _search_of(self.cursor) is None and _virtual_of(self.cursor) is None:
            path = self.cursor.path
            if self._fw_watcher.changed(path):
                self._fw_watcher.snapshot(path)
                self._refresh()
                changed_any = True
        if self._poll_visible_extras():
            changed_any = True
        return changed_any

    # --- render + handle -----------------------------------------------------

    def _folder_label(self, node: Node) -> str:
        """Display name for a folder: its own name, or for a filesystem root
        the sidebar's name for it ("Macintosh HD") when there is one. A
        search tab is named for its query, the way Finder titles one; a
        Recents/tag tab (#164) is named for its own `VirtualPlace` label
        ("Recents", or the tag's own color name)."""
        search = _search_of(node)
        if search is not None:
            return f"Search: {search.query}"
        virtual = _virtual_of(node)
        if virtual is not None:
            return virtual.label
        if node.parent is None:
            for section in self.sections:
                for place in section.places:
                    if isinstance(place, Place) and place.path == node.path:
                        return place.label
            return str(node.path)
        return node.name

    def _crumbs(self) -> list[Node]:
        """The active tab's folder and its ancestors, root first."""
        chain: list[Node] = []
        node: Node | None = self.cursor
        while node is not None:
            chain.append(node)
            node = node.parent
        return chain[::-1]

    def _render(self, ctx=None) -> dict:
        """Per-frame: rebuild the whole frame from state -- `view(model)` in
        the sense `quadraui.app.App` wants it, with `self` standing in for
        both (`FileManager` owns the state `view()` reads, the way the
        module doc describes). A menu bar (View > Hide/Show Sidebar,
        Hide/Show Preview) sits above everything else, pinned to its own
        one-row fixed `size` the same way the now-removed toolbar was --
        a `Column` child, not a `Split` pane, since it is never user-
        resizable (see `details.details_pane`'s own doc for why every
        chrome bar here made that same move). Below it, the body is the
        resizable sidebar/(details|preview) split -- unless
        `sidebar_visible` is off (explicitly, or because the viewport is
        too narrow to afford it -- see `sidebar_visible`'s own doc), in
        which case the sidebar is dropped and the details/preview pane
        fills the whole body on its own, giving its width back without
        disturbing `ratio` (restored, unchanged, the next time the
        sidebar is shown again). The details and preview panes are
        themselves a nested resizable split, so the frame is menu bar |
        sidebar | details | preview | status bar overall -- unless
        `preview_visible` is off, in which case the preview (header and
        content both) is dropped the same `ratio`-preserving way.
        `info_panel_open` (#209) overrides that second pane's own content
        regardless of `preview_visible`: the Get Info/Properties panel
        (`views.info.info_pane`) docks into the exact same column the
        ordinary file preview would, rather than opening one of its own. A
        one-row fixed-size status bar closes the column, the same way
        the menu bar opens it. Reads only.

        `views/chrome.py` (menu bar, address bar, tab bar, status bar),
        `views/details.py` (the details `data_table` + its preview) and
        `views/sidebar.py` (the places tree) build every region of this
        frame themselves -- including the splits nested inside
        `details.details_pane`/`details.preview_pane`. Every *resizable*
        pane here is a typed `Split`, including `fm:split` (`body`,
        below) and the `fm:detail_split` wrapper, which need a
        `padding`/`gap` `Split` itself takes no parameter for -- set by
        mutating the built `Node`'s own `layout` dict afterwards (merged
        onto its wire dict as sibling keys by
        `quadraui.app.runtime._walk`), never by falling back to a raw
        dict: a `Node` nested as a bare value inside a hand-built raw
        dict is never walked/resolved (`_walk`'s raw-dict branch is a
        pure passthrough, read literally), so it would leak an
        unresolved `Node` object into the wire payload instead of the
        dict that `Node.build` would have produced."""
        if ctx is not None and self.pixel_badges:
            # The live backend's real character advance for this frame --
            # the only way the app learns it on a native window (`qui` can't
            # be called from here; quadraui#3717). Budgets tile text with it.
            try:
                self._live_char_width = float(ctx.char_width())
            except Exception:
                self._live_char_width = 0.0
        rows, entries = self._sidebar()
        selected_index = self._sidebar_selected_index(entries)
        selected_path = None if selected_index is None else rows[selected_index]["path"]
        if selected_index is not None and self.sidebar_visible:
            self._scroll_to_cursor(selected_index, len(rows))
        # View > "as Columns"/"as Gallery" (#50, #129) swap the single
        # details `data_table` for, respectively, a horizontally-scrolling
        # row of per-folder-level `List` panes or a large preview over a
        # thumbnail filmstrip; the preview pane beside it is unaffected
        # either way -- both alternate layouts show a selected *file*'s
        # preview there too, same as list view's own click does.
        if self.view_mode == "columns":
            listing_pane = columns.columns_pane(self)
        elif self.view_mode == "gallery":
            listing_pane = gallery.gallery_pane(self)
        else:
            listing_pane = details.details_pane(self)
        # Get Info/Properties (#209) docks into this same column, in place
        # of the ordinary file preview, whenever `info_panel_open` is set
        # -- regardless of `preview_visible`: opening it while the preview
        # is hidden still shows the panel (closing it, same way the
        # preview's own × does for `preview_visible`), and opening it while
        # the preview is showing a file temporarily swaps that file's
        # preview out rather than stacking a second column of its own.
        if self.info_panel_open:
            second_pane = info.info_pane(self)
        elif inspector.shown(self):
            second_pane = inspector.inspector_pane(self)
        elif self.preview_visible:
            second_pane = details.preview_pane(self)
        else:
            second_pane = None
        if second_pane is not None:
            details_and_preview = Split(
                listing_pane,
                second_pane,
                id="fm:detail_split",
                orientation="horizontal",  # details beside its preview, vertical divider
                ratio=details.second_pane_ratio(self),
            )
            # `Split` has no `gap` parameter -- a `Node`'s own `layout` dict
            # is merged onto its built wire dict as sibling keys by
            # `quadraui.app.runtime._walk` (`{**wire, **value.layout}`), the
            # same escape hatch `quadraui.app.nodes._sized` already uses for
            # `size`/`min`/`max`; this is that same merge for the one field
            # `Split` doesn't expose a parameter for.
            details_and_preview.layout["gap"] = _PANE_GAP_PX
        else:
            details_and_preview = listing_pane
        if self.sidebar_visible:
            body = Split(
                sidebar_leaf(
                    self,
                    rows,
                    selected_path=selected_path,
                    scroll_offset=self.scroll,
                    has_focus=not self.table_focus,
                ),
                details_and_preview,
                id="fm:split",
                orientation="horizontal",  # panes side by side, vertical divider
                ratio=self.ratio,
            )
            body.layout["padding"] = _BODY_PADDING
            body.layout["gap"] = _PANE_GAP_PX
        else:
            # No sidebar to pad *from* -- but `details_and_preview` is
            # always itself a `split` (never a bare leaf), so it still
            # takes the same outer inset `fm:split` gave the whole body, on
            # top of whatever `gap` it may already carry for its own
            # detail/preview divider. Mutating its own `layout` in place
            # (rather than wrapping it in a new `fm:split` node) is what the
            # old raw-dict `{**details_and_preview, "padding": ...}` did too
            # -- no `fm:split` id/wrapper exists at all in this branch.
            details_and_preview.layout["padding"] = _BODY_PADDING
            body = details_and_preview
        # Pin the status bar to the bottom line and the menu bar to the top
        # one, each a fixed `size={"Fixed": ...}` of its own real height
        # (`chrome_line_height` -- VS Code's own 22px status-bar pitch on a
        # real pixel backend, one TUI cell either way; `_fixed_size_px`
        # converts it into the nominal wire-pixel unit that field is
        # actually typed for -- see its own doc) rather than a `Split`
        # pane: neither bar is a user-resizable divider the way `fm:split`/
        # `fm:detail_split` are, and a `Split` -- even with no `gap` set --
        # still reserves a whole extra row for its own drag-handle divider
        # on the TUI, on top of whatever its two panes get (confirmed by
        # counting the real painted screen, same as `_tree_capacity`'s own
        # doc); a plain `Column` never does. `body` (no `size` of its own)
        # takes whatever's left between them. The filter/rename box
        # (`chrome.edit_leaf`, a typed `TextField`) is the same one
        # `chrome_line_height`-tall row the status bar it swaps in for
        # is -- unlike the raw `text_input` leaf it replaced, which every
        # backend bordered into 3 real rows even on the TUI.
        boxed = self.edit_mode in ("filter", "rename")  # Find types into the address bar's own field
        bottom_leaf = (
            chrome.edit_leaf(self)
            if boxed
            else chrome.status_leaf(self, on_segment_click=self._on_status_segment_click)
        )
        bottom_px = details.bottom_row_px(self)
        _set_fixed_size(bottom_leaf, bottom_px)
        if self.show_path_bar and self.open:
            # Finder's opt-in Path Bar (View > Show Path Bar): the folder's
            # breadcrumbs on a row of their own above the status line --
            # the toolbar itself carries only the folder's name by default.
            path_leaf = chrome.path_bar(self, self.active_tab, self.cursor)
            _set_fixed_size(path_leaf, bottom_px)
            outer = Column(body, path_leaf, bottom_leaf, gap=0.0)
        else:
            outer = Column(body, bottom_leaf, gap=0.0)
        menu_leaf = _menu_bar(
            sidebar_visible=self.sidebar_visible,
            preview_visible=self.preview_visible if self.view_mode != "gallery" else inspector.shown(self),
            has_clipboard=bool(self._clipboard),
            show_path_bar=self.show_path_bar,
            undo_label=self._undo_label(),
            redo_label=self._redo_label(),
            show_hidden=self.show_hidden,
            show_extensions=self.show_extensions,
            view_mode=self.view_mode,
            sort_col=self.sort_col,
            fm=self,
            on_activate=self._menu_bar_activate,
        )
        # #219: `native_titlebar_search` pulls the active tab's search
        # field out of its own per-tab address bar (`chrome.address_bar`
        # drops it there whenever this is set -- its own doc) and sits it
        # beside the menu bar instead, each a `Row` child -- the one
        # leading row every tab's content shares, same as the title bar
        # itself is one-per-window rather than one-per-tab. `Row` itself
        # can't carry the `"title_bar": true` marker -- it's a leaf-only
        # wire key -- so each leaf that needs the engine's own
        # `titlebar_control_inset` carve (quadraui#3353/#3374) wraps
        # itself in it via `_as_title_bar_content`. The carve only ever
        # lands on a `Row`/window's *leading* edge
        # (`carve_titlebar_leading_edge`), where AppKit's traffic lights
        # float once `client_side_titlebar=True` -- `menu_leaf` sits
        # there, not `title_bar_search_leaf` (trailing edge, carve
        # always zero), so `menu_leaf` is the one that actually needs
        # wrapping to keep "File Edit View…" out from under the
        # traffic lights and clickable. `title_bar_search_leaf` wraps
        # its own leaf too, for the same title-bar-band paint/behavior
        # even though its own carve is a no-op.
        # `menu_leaf`'s own default `size="content"` (`MenuBar`'s own doc)
        # means its natural (narrow) label width once nested in a `Row`
        # rather than the `Column` it was sized for below -- overridden to
        # an equal share so the content-sized search leaf still hugs the
        # row's trailing edge instead of leaving a gap between the two.
        if self.native_titlebar_search:
            menu_leaf.layout["size"] = {"Weight": 1.0}
            # A trailing gutter so the field is not flush with the window's
            # right edge (Finder insets its own search field the same way).
            gutter = Text(" ", id="fm:titlebar:gutter")
            gutter.layout["size"] = {"Fixed": int(details._SPACE_MD)}
            if chrome.unified_toolbar(self):
                # Finder-style: Back/Forward, title and dropdowns share the
                # title-bar row with the traffic lights and the search field
                # (the in-window menu bar leaf is the OS menu's, zero-width).
                menu_leaf.layout["size"] = {"Fixed": 0}
                top_leaf = Row(
                    chrome.toolbar_bar(self, self.active_tab, self.cursor, title_bar=True),
                    _as_title_bar_content(menu_leaf),
                    chrome.title_bar_search_leaf(self),
                    gutter,
                )
                top_leaf.layout["align"] = "center"  # one cross-axis rule: every child centred on the traffic lights
            else:
                top_leaf = Row(_as_title_bar_content(menu_leaf), chrome.title_bar_search_leaf(self), gutter)
        else:
            top_leaf = menu_leaf
        _set_fixed_size(top_leaf, details.title_row_px(self))
        self._request_icons()
        self._debug_metrics()
        if chrome.hoisted_toolbar(self):
            # Windows/GTK: the toolbar spans the whole window in its own row
            # (see `chrome.hoisted_toolbar`), so it keeps its size when the
            # inspector opens beside the listing.
            toolbar_row = chrome.toolbar_bar(self, self.active_tab, self.cursor)
            _set_fixed_size(toolbar_row, details.hoisted_toolbar_px(self))
            return Column(top_leaf, toolbar_row, outer, gap=0.0)
        return Column(top_leaf, outer, gap=0.0)

    def _debug_metrics(self) -> None:
        """`QUADRAFILES_DEBUG_METRICS=1`: print the backend's text/pane
        metrics to stderr whenever they change (for tuning native widths
        against a real window; paste the lines into a bug report)."""
        import os

        if os.environ.get("QUADRAFILES_DEBUG_METRICS") != "1":
            return
        from .views import details as _d

        key = (self._char_width, self._line_height, self._chrome_line_height, self._viewport_width, self._viewport_height)
        if key == getattr(self, "_debug_metrics_last", None):
            return
        self._debug_metrics_last = key
        print(
            f"[metrics] char_width={self._char_width} line_height={self._line_height} "
            f"chrome_line_height={self._chrome_line_height} viewport={self._viewport_width}x{self._viewport_height} "
            f"grid_pane={_d._grid_pane_width_cells(self)} preview_col={_d.preview_column_width_cells(self)} "
            f"ratio={self.ratio} inspector_chars={__import__('quadrafiles.views.inspector', fromlist=['x'])._width_chars(self)}",
            file=sys.stderr,
            flush=True,
        )

    def _request_icons(self) -> None:
        """Ask for an `ICON_WAKE` when this frame's tile reads queued real-OS
        icon/thumbnail misses (`icons.IconCache.icon_for`/`thumbnail_for`).
        The wake handler resolves them on the UI thread in small batches
        (`_resolve_icons`): quadraui's icon calls are thread-affine
        ("RenderCtx is unsendable"), so no worker pool. Only on a native
        backend (`native_icons`; the TUI keeps `views.file_icon`'s badges).
        Posting through the waker never calls back into `QuiApp`."""
        if self.native_icons and not self._icon_wake_posted and self.icon_cache.has_pending():
            self._icon_wake_posted = True
            self.waker.post(ICON_WAKE)

    def _resolve_icons(self) -> None:
        """`ICON_WAKE`'s handler: fetch a few pending icons/thumbnails now
        (the wake's own re-render then paints them) and wake again if more
        remain, so the UI never blocks on a whole folder at once."""
        self._icon_wake_posted = False
        self.icon_cache.resolve_pending(limit=_ICON_BATCH)
        if self.icon_cache.has_pending():
            self._icon_wake_posted = True
            self.waker.post(ICON_WAKE)

    def _handle(self, event) -> None:
        """The `on_event` callback given to `App(...)`: the fallback for
        whatever event no typed node's own callback claimed first (a
        global key, a search/fs-watch/background-task/replace/terminal-
        refresh wake, a raw `Tree`/`SplitDividerDragged` event, a
        `TabActivated`/`TabClosed` that
        outran `chrome.tab_bar`'s own registration (that branch's own
        doc), or the one variant a typed `IconGrid` node leaves
        unregistered -- `SelectionSet` (the list view's own typed
        `TreeTable` node does register one, `views.details._list_leaf`'s
        own doc, so no `TreeTableController` event of any kind reaches
        here any more). A hot-reload wake never reaches
        here: `self.app`
        claims `HOT_RELOAD_WAKE` and calls its own `reload_if_changed()`
        before this fallback would ever run (`App._handle_event`, the
        `quadraui.app.hot_reload` module doc).

        A filesystem-watch wake from its own watcher thread runs its own
        reaction first (on the dispatch thread, as it must be), then
        `_dispatch` does the real work, then `_after_event` (prime the
        native chrome, sync the window title, check for a pending quit)
        runs the same way it does after a typed node's own callback claims
        the event instead -- see that method's own doc for why both paths
        need it.

        Quit (Ctrl-Q/⌘Q, `fm:accel:quit`/`_request_quit`, the tray's own
        Quit item through `_on_menu_item`) only ever sets
        `self._quit_requested`; `_after_event` is what actually raises
        `_Quit` -- the same unwind `run_tui()`/`run_native()` need since a
        terminal has no window-manager close event -- once `_real_run`
        (off by default, `_wrap_quit`'s own doc) is set. A bare `q`/Escape
        does *not* reach either path any more (`keymap.py`'s own module
        doc, `_on_key`'s "Escape" branch): this method used to raise
        `_Quit` straight off either one, before `_dispatch` even ran, which
        meant Escape quit the whole app even with a dialog/context menu
        open instead of closing just that overlay."""
        if isinstance(event, dict) and event.get("User") == SEARCH_WAKE:
            self._drain_searches()
            self._drain_virtual_listings()  # #164: shares the one wake, never the same node as a search
            return
        if isinstance(event, dict) and event.get("User") == FS_WATCH_WAKE:
            if self._fw_watcher is not None:
                self.fs_watch_if_changed()
            return
        if isinstance(event, dict) and event.get("User") == ICON_WAKE:
            self._resolve_icons()  # fills the cache; the wake's own re-render then paints it
            return
        if isinstance(event, dict) and event.get("User") == TASK_WAKE:
            self._drain_tasks()  # #196: apply whatever background copy/move/duplicate/trash job just finished
            return
        if isinstance(event, dict) and event.get("User") == REPLACE_WAKE:
            self._drain_replace()  # #198: the conflict dialog's own "Replace", once its trash has actually landed
            return
        if isinstance(event, dict) and event.get("User") == TERMINAL_REFRESH_WAKE:
            # #92: `ops._open_in_editor`/`_open_in_terminal` queued
            # `run_in_terminal` (deferred, `ops.py`'s own module comment)
            # and posted this wake right after, the same "disk effect,
            # then a forced extra dispatch" shape `REPLACE_WAKE` above
            # already uses -- by the time this wake is delivered, the real
            # editor/subshell it handed off to has already run and
            # restored the terminal, so the folder listing is safe to
            # reload now, not back where the handler that queued it was.
            self._refresh()
            return
        if self._pending_conflict is not None and "KeyPressed" in event:
            # The conflict dialog's own TUI mnemonics (r/k/s/a, #198's own
            # "compact modal" rule): Enter/Escape and a button click never
            # reach here at all (the engine resolves those into a
            # `MessageDialogResolved` itself, below) -- only a raw letter
            # the dialog doesn't claim for its own navigation is meant to
            # fall through this far. On the pinned engine's TUI backend an
            # open `message_dialog` overlay in fact swallows every
            # `KeyPressed` before `on_event` ever runs, including an
            # unbound `Char`, so this branch is unreachable there today --
            # an upstream quadraui gap, not something this app can route
            # around (`docs/VISION.md`'s own "file an issue" rule). Left in
            # place for whatever backend/engine version does let an
            # unclaimed key bubble out of a modal.
            key = _event_key(event)
            if key in ("r", "k", "s", "a"):
                self._on_conflict_mnemonic(key)
                return
        self._dispatch(event)
        self._after_event()

    def _after_event(self) -> None:
        """Runs after *every* event this app ever sees, regardless of which
        path handled it: `_handle`'s own fallback dispatch above, or a
        typed node's own callback (`chrome.address_bar`'s/
        `details.preview_header_leaf`'s `on_segment_click`) that
        `App._dispatch` ran instead, before `_handle` was ever called --
        see the module doc's note on replacing `_dispatch`'s string-
        `action_id` branches with on-node callbacks. Both paths need the
        same three things done afterward: `_prime_native_chrome` (C13) on
        the very first dispatch of a run that opted into it, a window-title
        resync against wherever the cursor landed (so a breadcrumb click or
        a preview-header close reaches `live_title` the same frame a
        `_dispatch` navigation would have), and the quit check `_wrap_quit`
        needs since a terminal has no window-manager close event.

        `icon_cache.resolve_pending` (the synchronous seam) is deliberately
        not called from here: `icon_for_path`/`thumbnail_for_path` may shell
        out, so the real wiring is `_request_icons`, which hands the misses
        to `ICON_WAKE`'s UI-thread batch resolver and lets it
        re-render once they land -- see `icons.py`'s own module doc."""
        self._prime_native_chrome()
        self._sync_window_title()
        self._ensure_gallery_selection()
        if self._real_run and self._quit_requested:
            raise _Quit

    def _dispatch(self, event) -> None:
        """Per-event: move the cursor, expand/collapse, open/close tabs, drill
        into folders, resize, queue a file action. Mutates state only; never
        calls into `QuiApp` -- see the module doc's reentrant-borrow note."""
        if event == "ContextMenuDismissed":
            self._menu_target = None
            return
        if not isinstance(event, dict):
            return

        if "SystemThemeChanged" in event:
            # `self.app.set_theme()` itself cannot be called from in here --
            # same reentrant-borrow restriction the module doc describes for
            # every other `QuiApp` call made mid-dispatch -- but `set_theme`
            # is also on the deferred `self.actions` handle (quadraui#1988),
            # same as `set_cursor`/`set_tray_icon`/the file actions below, so
            # it queues there instead of needing a top-level pump to apply
            # it. `QuiApp.step`, `run_tui`'s loop, and `run_native`'s GTK/
            # AppKit/Win32 loops all drain that queue right after this
            # dispatch returns (see the module doc's own note on that), so
            # this reaches a live OS appearance change on every run path,
            # including a real `run_tui()`/`run_native()` session that never
            # returns control to this app's own top-level code. The status
            # bar's own colors aren't theme-driven (see `_STATUS_DARK_FG`'s
            # doc) so they're just plain attribute writes here, safe to make
            # straight from the handler -- same as any other state mutation
            # in this method, see its own doc.
            dark = event["SystemThemeChanged"]["dark"]
            self.actions.set_theme(_theme_overrides(dark, native=self.pixel_badges))
            self._status_fg, self._status_bg, self._status_accent = _status_colors(dark)
            self._muted_fg = _muted_fg_color(dark)
            return

        for pointer_event in ("MouseMoved", "MouseDown", "MouseUp"):
            payload = event.get(pointer_event)
            if isinstance(payload, dict) and isinstance(payload.get("position"), dict):
                position = payload["position"]
                self._last_pointer = (float(position.get("x", 0.0)), float(position.get("y", 0.0)))
                self._pointer_driven = True
        if "KeyPressed" in event:
            self._pointer_driven = False  # a keyboard activation has no pointer to anchor on

        if self._dragging and "SplitDividerDragged" not in event:
            # The divider drag that set the resize cursor, below, has ended
            # -- `MouseUp` is the event the engine actually sends, but any
            # other event arriving instead (focus loss, a resize, ...) means
            # the drag is just as over, so this doesn't key specifically off
            # `MouseUp`. Restore the pointer before falling through to this
            # event's own handling (a `MouseUp` itself has none here).
            self._dragging = False
            self.actions.set_cursor("default")

        # Hover tooltips (see that section's own doc): handled ahead of
        # `edit_mode`/the overlay checks below so a hover never gets
        # swallowed while the filter/rename box or a dialog is open.
        if "MouseEntered" in event:
            self._on_hover_entered(event)
            return
        if "MouseLeft" in event:
            self._on_hover_left(event)
            return
        if "MouseMoved" in event:
            self._on_hover_moved(event)
            return
        if "User" in event:
            self._on_hover_timer(event["User"])
            return

        if "FocusChanged" in event:
            # The engine owns Tab/Shift-Tab focus cycling: it consumes the
            # key and reports only where focus landed. Mirror that into
            # `table_focus` so arrows follow the focus ring. A Miller
            # column (`fm:col:<depth>`, #50) needs its own branch, not just
            # the list/icons grid's own id (`_GRID_WIDGET_ID_PREFIXES`,
            # #49) -- missing it left `table_focus` (hence every plain-key
            # Up/Down fallback above) pointed at the sidebar after a
            # click/Tab moved real focus onto a column. Pinning
            # `column_focus_depth` to the depth the engine itself just
            # landed on, before `table_focus = True` re-triggers
            # `_focus_grid`, keeps the two in sync -- otherwise
            # `_focus_grid` would read a stale pin and immediately move
            # focus right back off whatever the engine just settled on.
            focused = event["FocusChanged"]
            if focused == SIDEBAR_TREE_ID:
                self.table_focus = False
            elif isinstance(focused, str) and focused.startswith(_GRID_WIDGET_ID_PREFIXES):
                self.table_focus = True
            elif isinstance(focused, str) and focused.startswith(columns._COLUMN_ID_PREFIX):
                depth_str = focused[len(columns._COLUMN_ID_PREFIX) :]
                if depth_str.isdigit():
                    self.column_focus_depth = int(depth_str)
                self.table_focus = True
            return

        if "MouseDown" in event:
            # X1/X2 ("Back"/"Forward" on a five-button mouse) fire from
            # anywhere in the window, not just the address row's own `‹`/`›`
            # buttons (`views.chrome._nav_segments`'s own doc) -- there is
            # no toolbar any more for a mouse-only gesture to land on, and a
            # real pointer never sends this button while hovering a widget
            # that would rather claim it itself (no `Tree`/`TreeTable`
            # `on_click` resolves X1/X2 into anything of its own). Dropped
            # while a dialog/context menu is already up, the same guard
            # `_on_accelerator` applies to its own global chords.
            button = event["MouseDown"].get("button")
            command_id = keymap.MOUSE_NAV_BUTTON_COMMAND_ID.get(button)
            if (
                command_id is not None
                and self._delete_target is None
                and self._menu_target is None
            ):
                keymap.BY_ID[command_id].run(self)
                return

        if "MouseUp" in event:
            # A real right-click on an actual row now resolves into its own
            # `DataTable/ContextMenuRequested` (`_on_row_context_menu_requested`'s
            # own doc) -- that event, not this one, is what sets
            # `_menu_target` for that case, and it arrives first (the
            # engine's own row-press resolution, ahead of the `MouseUp` that
            # ends the press). A right-click that lands on the grid's own
            # empty space (below/between rows -- no row to resolve, so no
            # `ContextMenuRequested`) still reaches here as a bare `MouseUp`,
            # hit kind `widget_body` on the grid's own widget id
            # (`_GRID_WIDGET_ID_PREFIXES`) -- the same "nothing selected"
            # context menu Menu/Shift+F10 show.
            # `_menu_target is None` tells the two cases apart: already set
            # means the row-press branch just handled this click. Guarded
            # the same way `_on_accelerator`/`_on_toolbar_button` guard their
            # own equivalents: dropped while the filter/rename box or a
            # dialog/menu is already up.
            mouse = event["MouseUp"]
            hit = event.get("hit") or {}
            if (
                self.edit_mode is None
                and self._delete_target is None
                and self._menu_target is None
                and mouse.get("button") == "Right"
                and isinstance(mouse.get("widget"), str)
                and mouse["widget"].startswith(_GRID_WIDGET_ID_PREFIXES)
                and hit.get("kind") == "widget_body"
            ):
                position = mouse.get("position") or {}
                anchor = (position.get("x", 0.0), position.get("y", 0.0), 1.0, 1.0)
                self._request_context_menu([], anchor=anchor)
                return

            # #268: a left click on a gallery thumbnail -- neither `Column`
            # nor `Text`/`Image` is an engine-interactive node kind (see
            # `views.gallery.thumb_node_for_widget`'s own doc), so this raw
            # `MouseUp` is the only signal a click on one ever produces;
            # reusing `_select_detail` (keyed by `_row_id`, a plain path
            # string) gives the filmstrip the exact same "click selects,
            # never opens" contract every other click-driven view already
            # has, with no selection logic of its own to keep in sync.
            if (
                self.view_mode == "gallery"
                and self.edit_mode is None
                and self._delete_target is None
                and self._menu_target is None
                and mouse.get("button") == "Left"
            ):
                node = gallery.thumb_node_for_widget(self, mouse.get("widget"))
                if node is not None:
                    self._select_detail(self._row_id(node))
                    return

        if "DoubleClick" in event:
            # #268: the double-click counterpart just above -- "select and
            # queue opening it with the OS" for a file, "navigate in" for a
            # folder, the same `_activate_detail` already gives every other
            # view's own double-click.
            if self.view_mode == "gallery" and self.edit_mode is None and self._menu_target is None:
                node = gallery.thumb_node_for_widget(self, event["DoubleClick"].get("widget"))
                if node is not None:
                    self._activate_detail(self._row_id(node))
                    return

        if "ScrollOffsetChanged" in event:
            # #268: a scrollbar drag/click directly on the gallery
            # filmstrip's own `Scroll` (its own screen region never
            # overlaps a thumbnail's own id, so this always resolves
            # `widget` straight to `gallery.GALLERY_SCROLL_ID`, unlike the
            # wheel case just below) -- folded into
            # `fm._gallery_scroll_offset`, the same app-owned position
            # `views.gallery.filmstrip_leaf` now passes back as `Scroll`'s
            # own `offset` on every render (that module's own doc), so
            # the position a scrollbar drag landed on actually sticks.
            changed = event["ScrollOffsetChanged"]
            if changed.get("widget") == gallery.GALLERY_SCROLL_ID:
                self._gallery_scroll_offset = float(changed.get("new_offset", 0))
                return

        if "Scroll" in event:
            # #268: the filmstrip's own mouse wheel -- `views.gallery`'s
            # own module doc covers why this app applies the wheel's own
            # `delta` to `fm._gallery_scroll_offset` itself
            # (`gallery.clamp_scroll_offset`) rather than reading back an
            # engine-applied position the way `ScrollOffsetChanged` above
            # does: once the wheel lands on a thumbnail's own id (not just
            # the bare `Scroll` widget's), the engine's own uncontrolled
            # scroll position never moves at all. `scroll["widget"]` is
            # either `GALLERY_SCROLL_ID` itself (the bare gap between
            # tiles) or a `_THUMB_ID_PREFIX`-prefixed one (a thumbnail's
            # own real estate) either way.
            #
            # `delta.x` is a notch count, not a pixel offset -- this is
            # what the GTK backend sends, and what engine.rs's own
            # `ScrollView::handle_wheel` treats it as for a `Scroll` body
            # (`step = backend.char_width()` on a horizontal axis), so it
            # is scaled by `_char_width` here the same way, or one notch
            # over a thumbnail would nudge the strip by about a pixel
            # instead of a real step on a backend whose `char_width` is
            # many pixels wide.
            scroll = event["Scroll"]
            widget = scroll.get("widget")
            if (
                self.view_mode == "gallery"
                and isinstance(widget, str)
                and (widget == gallery.GALLERY_SCROLL_ID or widget.startswith(gallery._THUMB_ID_PREFIX))
            ):
                notches = (scroll.get("delta") or {}).get("x", 0.0)
                self._gallery_scroll_offset = gallery.clamp_scroll_offset(
                    self, self._gallery_scroll_offset + notches * self._char_width
                )
                return

        if self.edit_mode is not None and self._handle_edit_key(event):
            return

        # `edit_mode is not None` here means `_handle_edit_key` returned
        # False just above -- an event that isn't a key at all, not an
        # accelerator the filter/rename box is meant to swallow. Every
        # accelerator `keymap.COMMANDS` registers maps onto an action the
        # edit box already suppresses from its equivalent plain key (see
        # that module's own doc), so this drops it the same way instead of
        # firing while the box has focus -- except `keymap.
        # LITERAL_CHAR_ACCEL_IDS`'s own three ids (`[`/`]`/`/`), which are
        # the literal characters the box would otherwise have received:
        # see that dict's own doc for why they are global accelerators at
        # all.
        if "Accelerator" in event:
            accel_id = event["Accelerator"][0]
            if self.edit_mode is None:
                self._on_accelerator(accel_id)
            else:
                char = keymap.LITERAL_CHAR_ACCEL_IDS.get(accel_id)
                if char is not None:
                    self._edit_insert(char)
            return

        if "MessageDialogResolved" in event:
            self._on_dialog_resolved(event["MessageDialogResolved"])
            return
        if "ContextMenuItemActivated" in event:
            self._on_menu_item(event["ContextMenuItemActivated"])
            return
        # No "MenuActivated" branch here: `chrome._menu_bar` is a typed
        # `MenuBar` node now, so `App._dispatch`'s own registry claims
        # every menu-item activation through its `on_activate`
        # (`_menu_bar_activate`) before this method is ever called.
        if "ToastActionClicked" in event:
            self._on_toast_action(event["ToastActionClicked"])
            return

        key = _event_key(event)
        if key is not None:
            self._on_key(key)
            return

        # No "TreeTableController" branch here: `views.details._list_leaf`'s
        # typed `TreeTable` node claims every `RowSelected`/`RowActivated`/
        # `ToggleExpand`/`ChildrenRequested`/`SortChanged`/`ColumnResized`/
        # `ContextMenuRequested`/`SelectionSet` through its own `on_select`/
        # `on_activate`/`on_toggle_expand`/`on_children_requested`/
        # `on_header_click`/`on_column_resized`/`on_context_menu`/
        # `on_selection` before this method is ever called -- see
        # `App._dispatch`'s own registry lookup.
        if "IconGrid" in event:
            # `SelectionChanged`/`ItemActivated`/`ContextMenuRequested` are
            # all claimed by `details.icon_grid_table`'s own typed
            # `IconGrid` node (`on_select`/`on_activate`/`on_context_menu`)
            # before this method is ever called. `SelectionSet` (#48, a
            # Ctrl/Cmd or Shift multi-select) is the one `IconGridEvent`
            # variant with no callback registration on the installed
            # quadraui build, so it's the one case that still falls
            # through to here.
            activation = event["IconGrid"][1]
            if "SelectionSet" in activation:
                self._on_selection_set(activation["SelectionSet"]["indices"])
        elif "Tree" in event:
            # The sidebar tree's own click/toggle/select/activate are all
            # claimed by `views.sidebar.sidebar_leaf`'s typed `on_click`/
            # `on_toggle_expand`/`on_select`/`on_activate` before this
            # method is ever called -- see `App._dispatch`'s own registry
            # lookup. `RowActivated` -- Enter while the tree has engine
            # focus, which `TreeNavCore` resolves into this rather than a
            # plain `KeyPressed` -- has no `Tree` callback of its own on
            # the installed quadraui build, so it's the one case that
            # still falls through to here. There's nothing left to open
            # that the already-shown place isn't already showing, same as
            # the plain-key path's own `_on_sidebar_enter` -- just hand key
            # focus to the list.
            activation = event["Tree"][1]
            if "RowActivated" in activation:
                self._on_sidebar_enter()
        elif "TabBar" in event:
            # `chrome.tab_bar` is a typed `quadraui.app.Node` now, and
            # `App._dispatch`'s own registry claims a `TabActivated`/
            # `TabClosed`/`TabReordered` through its own `on_activate`/
            # `on_close`/`on_reorder` before this method is ever called
            # -- *once that node has actually been rendered*: the detail
            # pane's own `grid_leaf` only builds `chrome.tab_bar` at all
            # once a second tab is open (one tab needs no strip), so a
            # test that opens that second tab directly (`fm._new_tab`,
            # bypassing `fm.step`'s own render) and pushes a raw
            # `{"TabBar": [...]}` event right away still lands here --
            # the registry from the render *before* that tab opened has
            # no entry for this bar's id at all yet, so `App._dispatch`
            # reports it unclaimed. A real `TabReordered` can only ever
            # follow a render that already painted the strip to drag in
            # the first place, so it has no fallback here; `TabActivated`/
            # `TabClosed` keep this one, same as before this bar had a
            # typed `on_activate`/`on_close` of its own to beat it to.
            activation = event["TabBar"][1]
            if "TabActivated" in activation:
                index = activation["TabActivated"]["index"]
                if index != self.active_tab and 0 <= index < len(self.open):
                    self.active_tab = index
                    self._set_selected_file(None)
            elif "TabClosed" in activation:
                self._close_tab(activation["TabClosed"]["index"])
        elif "RowsRequested" in event:
            # A virtualized `DataTable` (#74) asking for more of its own
            # rows -- top-level, not nested under a `"DataTable"` key the
            # way `RowSelected`/`RowActivated`/... are, per
            # `_UiEventRowsRequested`'s own wire shape. Usually claimed
            # ahead of here by the typed `Table` node's own
            # `on_rows_requested` (`App._dispatch`'s own top-level
            # `RowsRequested` lookup, keyed by the payload's own `id`) --
            # this is the same "registry from before a render that hasn't
            # happened yet" fallback the `TabBar` branch above documents,
            # for a stale/not-yet-rendered id `App._dispatch`'s own
            # registry has no entry for. `_on_rows_requested`'s own
            # active-tab-id guard (see its own doc) is what keeps a truly
            # stale request a no-op either way.
            rr = event["RowsRequested"]
            self._on_rows_requested(rr["id"], rr["start"], rr["count"])
        # No "StatusBar"/"Breadcrumbs" branch here: the preview header
        # and the plain status bar are a typed `StatusBar` node
        # (`details.preview_header_leaf`/`chrome.status_leaf`); a plain
        # folder tab's address bar is a typed `Breadcrumbs` beside a
        # second, search-field-only `StatusBar` (a search tab's own
        # address bar stays one `StatusBar`, scope toggle included --
        # `chrome.address_bar`'s own doc on why). `App`'s own registry-
        # based dispatch claims every `SegmentClicked`/`CrumbClicked`
        # through each one's own `on_segment_click`/`on_click` before
        # this method is ever called -- see the module doc's note on
        # replacing `_dispatch`'s string-`action_id` branches with a
        # callback built right where the segments are.
        elif "FilesDropped" in event:
            # #53's own OS drop-in half: an external drag (Finder,
            # Explorer, a file-picker outside the window) released over
            # this window -- `_on_files_dropped`'s own doc on why it
            # always lands in the current folder rather than whatever
            # row the drop happened to land on.
            self._on_files_dropped(event["FilesDropped"]["paths"])
        elif "SplitDividerDragged" in event:
            drag = event["SplitDividerDragged"]
            # Only the two body splits are user-resizable; the menu bar and
            # status bar are fixed-size `Column` children, not splits at
            # all, so ignore drags that aren't one of these two.
            tree = drag.get("tree")
            if tree == "fm:split":
                self.ratio = drag["new_ratio"]
            elif tree == "fm:detail_split":
                if inspector.shown(self):
                    self._gallery_inspector_ratio = drag["new_ratio"]
                else:
                    self.preview_ratio = drag["new_ratio"]
            if tree in ("fm:split", "fm:detail_split"):
                # Pointer cursor (C13): both dividers are vertical (panes
                # side by side -- see `_render`'s own comment), so
                # `"col_resize"` rather than the compass-edge `"resize"`
                # shape. Always safe to call: `QuiAppActions.set_cursor`
                # queues the shape for whichever backend is live when the
                # queue next drains rather than raising for one that can't
                # show it -- the TUI one included, which has no native
                # pointer concept at all (see this section's own "native
                # chrome" doc). `self._dragging`, reset by the top of this
                # method once the drag ends, is what restores `"default"`.
                self._dragging = True
                self.actions.set_cursor("col_resize")

    def _on_crumb(self, depth: int) -> None:
        """An address-bar breadcrumb click: jump to that ancestor, selecting
        the child of it we came down through."""
        chain = self._crumbs()
        if 0 <= depth < len(chain) - 1:
            self._navigate(chain[depth], select=chain[depth + 1])

    def _on_crumb_menu(self, depth: int, position: dict) -> None:
        """A crumb right-click (#76; `Breadcrumbs`' own `CrumbMenuRequested`,
        JDonaghy/quadraui#2452) -- Explorer's sibling-folder dropdown: every
        subfolder of the clicked ancestor's own parent, the clicked folder
        itself included, so picking one jumps straight there instead of
        walking down through the crumb chain already on screen. A no-op for
        the filesystem root (no parent
        to list siblings from) or a parent with no subfolders at all --
        same "nothing to show" silence `_on_sidebar_context_menu` gives an
        unpinned row. Reuses the ordinary `context_menu` overlay/
        `self._menu_target` plumbing `_request_context_menu` already
        drives -- `_on_menu_item`'s own `goto_sibling:<index>` branch is
        the other half -- anchored at the click's own `position`
        (`{"x": ..., "y": ...}`, the same pixel-ish unit `show_overlay`'s
        anchor tuple already takes elsewhere in this class) rather than a
        row/column guess, since the primitive hands it over directly."""
        chain = self._crumbs()
        if not (0 <= depth < len(chain)):
            return
        parent = chain[depth].parent
        if parent is None:
            return
        ensure_loaded(parent, show_hidden=self.show_hidden)
        siblings = [child for child in parent.children or () if child.is_dir]
        if not siblings:
            return
        self._menu_target = siblings
        items = [
            {"id": f"goto_sibling:{i}", "label": _styled_text(self._folder_label(sibling))}
            for i, sibling in enumerate(siblings)
        ]
        self.actions.show_overlay(
            "context_menu", {"items": items}, (position.get("x", 0.0), position.get("y", 0.0), 0.0, 0.0)
        )

    def _on_key(self, name: str) -> None:
        self.message = ""
        if name in ("Down", "Up", "Right", "Left", "Home", "End", "PageUp", "PageDown"):
            # Arrows/paging act on whichever pane has key focus (`table_focus`
            # is this app's single source of truth for that). The details
            # `data_table` always has *real* engine focus while
            # `table_focus` is True and `view_mode` is "list" -- `_focus_grid`
            # seeds it at startup and every time `active_tab`/`table_focus`
            # changes -- so the engine itself rewrites every one of these
            # into a `DataTable` event (`RowSelected` for Up/Down/Home/End/
            # PageUp/PageDown, `ColumnFocused` -- its own column cursor, not
            # this app's concern -- for Left/Right) before `_handle` ever
            # sees a plain `KeyPressed` for it; none of them reach here for
            # the list any more. A Miller `List` (#50) only consumes Up/
            # Down/Home/End/PageUp/PageDown the same way -- it has no
            # column concept of its own, so Left/Right fall through as a
            # plain `KeyPressed` and do reach here while `view_mode` is
            # "columns", moving real engine focus one column shallower/
            # deeper instead (Finder's own column-view behaviour). The
            # gallery's own filmstrip (#129) holds no real engine focus at
            # all (`_focus_grid`'s own doc), so *every* key reaches here
            # while `view_mode` is "gallery" -- Left/Right move the
            # selection one item along the strip instead of a column
            # depth. The sidebar tree has no matching wiring yet (`_move`'s
            # own doc on why it's still keyboard-only without a real
            # click/`Tab`), so only its two keys -- Up/Down, and Right
            # handing focus to the list -- still do.
            #
            # Quick Look (#81) claims Left/Right ahead of every branch
            # below while it's open and more than one row is highlighted:
            # cycling through that selection takes over the same keys
            # `_move_column_focus`/`_move_gallery_selection` otherwise use,
            # for as long as the overlay is up. Only reached at all in the
            # view modes where Left/Right fall through to a plain
            # `KeyPressed` in the first place (this same branch's own doc,
            # just above) -- the list view's own `DataTable` still resolves
            # them into its internal column cursor before `_handle` ever
            # sees one, so Quick Look's cycling has no way to claim Left/
            # Right there yet (same pre-existing gap `_on_key`'s "Escape"
            # branch doc and #126's own lesson already describe for that
            # column cursor).
            if self.quick_look_open and name in ("Left", "Right") and len(self.selected_files) > 1:
                self._quick_look_cycle(-1 if name == "Left" else 1)
            elif not self.table_focus:
                if name == "Down":
                    self._move(1)
                elif name == "Up":
                    self._move(-1)
                elif name == "Right":
                    self.table_focus = True
            elif self.view_mode == "columns" and name == "Left":
                self._move_column_focus(-1)
            elif self.view_mode == "columns" and name == "Right":
                self._move_column_focus(1)
            elif self.view_mode == "gallery" and name == "Left":
                self._move_gallery_selection(-1)
            elif self.view_mode == "gallery" and name == "Right":
                self._move_gallery_selection(1)
        elif name in ("Tab", "BackTab"):
            # Only reached where the engine doesn't cycle focus itself (it
            # normally consumes Tab and sends `FocusChanged` instead). A
            # hidden sidebar has no row of its own to hand focus to, so
            # there's nothing to toggle onto -- stays on the list.
            if self.sidebar_visible:
                self.table_focus = not self.table_focus
        elif name == "Enter":
            self._open_table_selection_or_cursor()
        elif name == "Backspace":
            self._go_back()
        # `[`/`]`/`/` below are also registered global accelerators
        # (`keymap.LITERAL_CHAR_ACCEL_IDS`), matched by the engine ahead of
        # the grid's own real focus and its type-to-jump, so a real session
        # never reaches them here -- `_on_accelerator` runs first. These
        # branches are the fallback for a backend that rejected that
        # registration (`__init__`'s own try/except) or a caller (a test)
        # that pushes a plain `KeyPressed` straight through.
        elif name == "[":
            self._go_back()
        elif name == "]":
            self._go_forward()
        elif name == "Delete":
            self._request_delete_many(self._selection_candidates())
        elif name == "Menu":
            self._request_context_menu(self._selection_candidates())
        elif name == "/":
            self._start_filter()
        elif name == "F2":
            self._start_rename(self._delete_candidate())
        elif name == "Escape":
            # Cancel, never quit (`_handle`'s own doc on why the top-level
            # quit check was removed): nothing is open here already --
            # `_handle_edit_key`/the engine's own modal capture claim
            # Escape first while the filter/rename box or an overlay is up
            # (see those paths' own doc) -- so what's left to cancel here
            # is a pending Cut (dimmed rows, `_clear_cut`'s own doc) ahead
            # of the current selection: a Cut is the more surprising state
            # to leave hanging, so it takes precedence when both are set.
            if self.model.clipboard_cut:
                self._clear_cut()
            elif self.selected_file is not None:
                self._set_selected_file(None)
        elif self.table_focus and len(name) == 1:
            # Every other single-character key this table cares about
            # (`[`/`]`/`/`) already matched one of the `elif`s above; a
            # letter, digit, symbol or space reaching this far is type-to-
            # select -- see `_type_select`'s own doc. Runs the same way for
            # every folder size: the list view's own `TreeTableController`
            # has no native typeahead of its own, so a plain `KeyPressed`
            # always reaches here. Gated on `table_focus` the way Finder/
            # Explorer's own type-ahead only jumps the list that has
            # keyboard focus, not the sidebar.
            self._type_select(name)

    def _on_accelerator(self, accel_id: str) -> None:
        """A registered global accelerator (C15, `keymap.COMMANDS`) fired --
        looked up by id in `keymap.COMMAND_BY_ACCEL_ID` and run straight
        off the `Command` it belongs to, same `run(fm)` callable a menu
        item or the help overlay would otherwise only describe. Reached
        here instead of `_on_key` because the chord (`ctrl+f`/the
        universal `Copy`) or the OS-level binding (`F2`/`Delete`) arrives
        as its own `Accelerator` event rather than a plain `KeyPressed`
        once registered. One exception: `keymap.TAB_NUMBER_ACCEL_INDEX`
        is checked first, since the nine Alt-1..9 ids all share one
        (no-op) `Command.run` -- see that `Command`'s own doc.

        Dropped outright while the delete-confirm dialog or the context
        menu is open: an `Accelerator` is matched earlier in the pipeline
        than a plain `KeyPressed`, so it reaches this handler even while
        one of those overlays is up and the modal's own `KeyPressed`/
        `MouseDown` interception never gets a chance to swallow it first.
        Without this guard, `Delete` mid-confirm re-enters
        `_request_delete`, overwriting `_delete_target` and queueing a
        second dialog on top of the first; `F2` opens the rename box
        behind either overlay. Mirrors `edit_mode`'s own suppression of
        these same accelerators, just above."""
        if self._delete_target is not None or self._menu_target is not None:
            return
        self.message = ""
        tab_index = keymap.TAB_NUMBER_ACCEL_INDEX.get(accel_id)
        if tab_index is not None:
            self._select_tab(tab_index)
            return
        command = keymap.COMMAND_BY_ACCEL_ID.get(accel_id)
        if command is not None:
            command.run(self)


# --- inspection / headless helpers -------------------------------------------


def _dump(node: Node, indent: int = 0) -> None:
    """Human-readable dump of the loaded model."""
    pad = "  " * indent
    if node.is_dir:
        chevron = "v" if node.expanded else ">"
        print(f"{pad}{chevron} {node.name}/")
        for child in node.children or ():
            _dump(child, indent + 1)
    else:
        size = "" if node.size_bytes is None else f"  ({node.size_bytes} B)"
        print(f"{pad}  {node.name}{size}")


def _dump_sidebar_rows(rows: list[dict]) -> None:
    """Human-readable dump of the sidebar rows."""
    for row in rows:
        pad = "  " * row["indent"]
        chevron = ("▾ " if row["is_expanded"] else "▸ ") if row["is_expanded"] is not None else "  "
        text = row["text"]["spans"][0]["text"]
        print(f"  {pad}{chevron}{text}")


def _dump_grid(descriptor: dict) -> None:
    """Human-readable dump of a details table."""
    titles = [c["title"] for c in descriptor["columns"]]
    widths = [20, 10, 8]

    def _row_text(cells_text: list[str]) -> str:
        return "  ".join(f"{t:<{w}}" for t, w in zip(cells_text, widths))

    print("  " + _row_text(titles))
    for row in descriptor["rows"]:
        cells_text = ["".join(s["text"] for s in cell["spans"]) for cell in row["cells"]]
        print("  " + _row_text(cells_text))


def _dump_steps(root_path: Path | None) -> None:
    root = build_root(root_path) if root_path else build_root(Path.home())
    print("# sidebar")
    rows, _entries = sidebar_rows(default_sections(), set())
    _dump_sidebar_rows(rows)
    print(f"\n# model ({root.path}, loaded one level)")
    _dump(root)
    print(f"\n# details table for {root.path}")
    _dump_grid(details_table(root, 0))


class _Quit(Exception):
    """Raised from the handler to unwind out of `run_tui()`/`run_native()` --
    a terminal has no window-manager close event, so a quit keystroke is the
    only way to ask `run_tui()` to return."""


def _wrap_quit(fm: FileManager) -> None:
    """Turn on the `_quit_requested`-exits-the-real-run-loop behaviour
    `_after_event`'s own `_real_run` check implements, leaving the
    headless demo (which never raises `_Quit` out of a test that happens
    to fire `fm:accel:quit` for an unrelated reason) untouched.

    `run_tui()`/`run_native()` block the Python thread for their whole run,
    dispatching events straight to `fm.app`'s own `on_event` (`fm._handle`)
    with no point in between where top-level script code -- the only place
    free to call `QuiApp`, per the module doc's reentrant-borrow note --
    ever gets control back. The file actions do not need such a point:
    they are queued on the deferred-action handle and drained by those
    loops' own pumps, so the confirm dialog, context menu, toast and OS
    calls appear on a real backend exactly as they do headlessly. Only the
    quit keystroke needs this, since a terminal has no close event to
    unwind on.

    Ctrl-Q/⌘Q (`fm:accel:quit`) is the only keyboard path to it now --
    `q` is unbound and Escape never quits (#70; `keymap.py`'s own module
    doc). Both still work the same regardless of `edit_mode`: Ctrl-Q is a
    registered accelerator, dropped while the filter/rename box is open
    the same way every other accelerator already is (`_dispatch`'s own
    doc), so typing a literal `q`/pressing Escape to cancel the box is
    never at risk of also quitting.

    Also the only path the tray's `Quit` item (C13) can end a real run
    loop through: `_on_menu_item` can't raise `_Quit` itself (it has no
    idea `_real_run` is even set), so it just sets `fm._quit_requested`,
    same flag `_request_quit` sets -- `_after_event` checks it right after
    every dispatch, whichever path set it."""
    fm._real_run = True


def _key_event(key: dict) -> dict:
    return {
        "KeyPressed": {
            "key": key,
            "modifiers": {"shift": False, "ctrl": False, "alt": False, "meta": False},
            "repeat": False,
        }
    }


def _run_headless(fm: FileManager) -> None:
    """Drive the app with Python owning the loop: select the first row of
    the start folder, open it (a folder navigates in place), then print the
    final screen -- runnable with no feature build."""
    steps = [
        _key_event(DOWN_KEY),    # select the first row
        _key_event(ENTER_KEY),   # open it: a folder navigates the tab in place
    ]
    for event in steps:
        fm.step(event)
    print(fm.app.screen())
    print(f"\nfolder={fm.cursor.path}  tabs={[str(n.path) for n in fm.open]}  "
          f"back={[str(n.path) for n in fm.back[fm.active_tab]]}")


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    flags = {a for a in sys.argv[1:] if a.startswith("--")}
    root = Path(args[0]).resolve() if args else None  # no PATH: home, like Finder

    if "--dump" in flags:
        _dump_steps(root)
        sys.exit(0)

    fm = FileManager(root)

    if "--reload" in flags:
        fm.enable_hot_reload()  # re-import this + the mixin modules on save

    # --- the only platform-specific line is the run call below --------------
    if "--tui" in flags:
        _wrap_quit(fm)  # real terminal: raw mode, live redraw on key events
        fm.start_live_title()
        try:
            fm.app.run_tui()
        except _Quit:
            pass
    elif "--native" in flags:
        _wrap_quit(fm)  # OS window: GTK / AppKit / Win32 per the built feature
        fm.live_title = True  # `run_native(title=...)` sets the initial one
        # Only safe to flip right here, right before the one call that
        # actually opens a real native window -- see `native_window_chrome`/
        # `native_tray`'s own docs for why this reads the *built* backend
        # (`_NATIVE_BACKEND`), not the host OS.
        fm.native_window_chrome = _NATIVE_BACKEND == "macos"
        fm.native_tray = _NATIVE_BACKEND in ("gtk", "macos", "win") and (
            _NATIVE_BACKEND != "gtk" or _gtk_tray_watcher_reachable()
        )  # #265: keep in sync with cli.py's own entry
        fm.native_icons = os_icons_enabled()
        fm.pixel_badges = _NATIVE_BACKEND in ("gtk", "macos", "win")
        if fm.pixel_badges:
            details.use_native_column_weights()  # Finder-like Name/Kind widths
        fm._apply_native_theme()  # the engine default theme otherwise shows through (no OS theme event arrives)
        fm.native_titlebar_search = _NATIVE_BACKEND == "macos"  # #219: keep in sync with cli.py's own entry
        try:
            fm.app.run_native(title=fm.window_title, client_side_titlebar=fm.native_titlebar_search)
        except _Quit:
            pass
    else:
        _run_headless(fm)  # Python owns the loop; prints the final screen
