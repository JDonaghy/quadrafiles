"""Cross-backend file manager: an interactive two-pane browser built from one
set of `quadraui` descriptors that run unchanged on TUI, GTK, macOS, and
Windows -- only the final run call differs per platform.

Layout (the `render` callback returns a *layout tree*):

    split (vertical: menu bar over everything else)
    ├─ first  : a menu bar (today: View > Hide/Show Sidebar,
    │           Hide/Show Preview)
    └─ second : split (vertical: body stacked over a status bar)
                ├─ first  : split (resizable divider, draggable)
                │            │           -- dropped, giving its width to
                │            │           the pane below, when the View
                │            │           menu's Hide Sidebar is chosen
                │            ├─ first  : the PLACES sidebar -- Finder's
                │            │           Favorites/Locations on macOS,
                │            │           Explorer's Quick access/This PC
                │            │           on Windows, Nautilus's places on
                │            │           Linux -- collapsible sections
                │            └─ second : split (resizable divider, draggable)
                │                         ├─ first  : tabs, one per browsing
                │                         │           location; each tab is an
                │                         │           address bar (clickable
                │                         │           breadcrumbs) over a
                │                         │           data_table of that
                │                         │           folder's contents
                │                         └─ second : a split (header over
                │                                     content) -- a one-line
                │                                     header naming/sizing
                │                                     the last file selected
                │                                     in a details table,
                │                                     over a read-only
                │                                     preview of it;
                │                                     Hide Preview/`p`
                │                                     hides the whole thing
                └─ second : a live status bar (current folder, item count,
                            open tabs)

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
  Right        list: open the selected folder in place; sidebar: hand key
               focus to the list
  Left         list: go up to the parent folder (selecting the folder you
               came from); at a filesystem root, hand key focus to the sidebar
  Tab          switch key focus between the sidebar and the list
  Enter / o    list: open the selected row -- a folder in place, a file with
               the OS's default app; sidebar: toggle a section, or hand key
               focus to the list
  Backspace, [ back in the active tab's history
  ]            forward in the active tab's history
  t            new tab: the selected folder, else a copy of the current one
  w            close the active tab (the last one stays)
  r            reload the current folder from disk
  Delete       trash the selected row -- after a Cancel/Delete confirm
               dialog -- and show a toast whose Undo button puts it back
  Menu, Shift+F10   open a context menu (Open / Reveal / Get Info / Rename /
               Duplicate / Copy / New Folder / Paste once something has
               been Copied / Move to Trash) for the selected row -- New
               Folder and Paste always act on the folder being browsed,
               never on the selection (see `_request_context_menu`'s doc)
  ⌘⇧N / ^⇧N    new folder in the browsed folder, straight into an inline
               rename, like Finder/Explorer/Nautilus
  ⌘D           duplicate the selected row ("name copy", "name copy 2", ...)
  ⌘C / ^C      copy the selected row to this app's own clipboard
  ⌘V / ^V      paste into the folder being browsed
  ⌘I / ^I      Get Info for the selected row
  ⌘F / ^F      Find: focus the address bar's search field (or click it).
               Typing searches live in a search tab listing every match
               below the browsed folder (or, on macOS, across This Mac via
               Spotlight -- the tab's address bar toggles), with a Where
               column. Enter returns keys to the list, Esc ends the search;
               `r` re-runs it, `w` closes it
  /            open the bottom filter box; typing narrows every open
               details table live, Enter closes the box (filter stays
               applied), Esc closes it and clears the filter
  F2           open an inline rename box seeded with the selected row's
               name; Enter commits a real rename on disk, Esc cancels
  p            toggle the preview pane (its header and content both) on
               or off; hiding gives its width back to the details table,
               and the divider ratio is remembered for next time it shows
  click a sidebar place    show it in the active tab
  click a section header   collapse/expand that section
  click a details row      select it: load/show it in the preview pane,
                            without opening anything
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
  click the preview header's × close the preview pane (same as pressing `p`
                            while it's shown)
  right-click a details    select it and open its own context menu
    row
  right-click empty grid   open the context menu for the browsed folder --
    space                   nothing selected, same menu Menu/Shift+F10 show
  Alt+F/E/V/W  open the menu bar's File/Edit/View/Window menu (click
               works too); arrows move within it, Enter activates, Esc
               closes -- every item reuses an existing action (File:
               New Folder/New Tab; Edit: Copy/Paste; View: Hide-or-Show
               Sidebar/Preview; Window: Close Tab), nothing new
  q / Escape   quit the real run loops

A right-click on a details row resolves into the installed quadraui
build's own `DataTable/ContextMenuRequested`
(`_on_row_context_menu_requested`'s own doc): it selects that row and
opens its context menu, Finder-parity for right-clicking an item. A
right-click that lands on the grid's own empty space (below/between rows)
instead reaches `_dispatch` as a bare `MouseUp` (no row to resolve, so no
`ContextMenuRequested`) and opens the same "nothing selected" menu
`Menu`/`Shift+F10` do. This app has no equivalent for the sidebar tree yet
-- `_dispatch`'s own `"Tree"` branch only reads `RowClicked`/
`RowToggleExpand`, not the matching `TreeEvent::ContextMenuRequested` the
installed quadraui build also reports now; see VISION.md's backlog.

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
import struct
import subprocess
import sys
import threading
import zlib
from datetime import datetime
from pathlib import Path
from stat import filemode
from typing import Callable, Iterable

from quadraui import InternalError, QuadrauiError, QuiApp
from quadraui.app.hot_reload import (
    HOT_RELOAD_WAKE,
    ModuleWatcher,
    rebind_callable,
    reload_modules,
    resolve_modules,
    restore_modules,
)

# The framework-free leaves this module re-exports for backward compat --
# `fs.py` (the lazily-scanned model + fs-watch), `search.py` (the search
# worker), `places.py` (per-OS sidebar places), `tags.py` (macOS color
# tags). None of those four modules imports `quadraui`; every name below is
# imported here purely so `from quadrafiles.app import ...` and
# `enable_hot_reload`'s module-`__dict__` snapshot keep working unchanged.
from .fs import (
    FS_WATCH_WAKE,
    Node,
    _FolderSnapshot,
    _copy_entry_to,
    _folder_signature,
    _invalid_rename_name,
    _is_under,
    _reparent_paths,
    _safe_mtime,
    _safe_size,
    _sort_key,
    _unique_sibling_name,
    build_root,
    ensure_loaded,
    load_children,
)
from .places import (
    Place,
    PlaceSection,
    _existing,
    _linux_sections,
    _mac_sections,
    _mac_volumes,
    _windows_sections,
    default_sections,
)
from .search import (
    SEARCH_FIELD_ACTION,
    SEARCH_RESULT_CAP,
    SEARCH_SCOPE_ACTION_PREFIX,
    SEARCH_SCOPE_FOLDER,
    SEARCH_SCOPE_MAC,
    SEARCH_WAKE,
    SearchState,
    _mdfind,
    _result_node,
    _search_of,
    _search_worker,
    _walk_matches,
    _where_text,
    default_spotlight,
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

try:
    # Which native backend (if any) a `run_native()` call on this build would
    # actually open -- `"gtk"` / `"macos"` / `"win"` / `None` (headless-only
    # build, or no feature enabled). Decided by the *built* Cargo feature, not
    # the host OS a `sys.platform` check would read -- a `--features gtk`
    # build runs fine on macOS, for instance. Not re-exported by `quadraui`'s
    # own `__init__.py`, only reachable through its compiled extension
    # submodule; `ImportError` means an older `quadraui-py` build that
    # predates this attribute, so this app treats that the same as "no native
    # backend built in" rather than failing to import at all.
    from quadraui._quadraui import _NATIVE_BACKEND
except ImportError:  # pragma: no cover - defensive, see doc above
    _NATIVE_BACKEND = None

# Can a trashed path be put back? `restore_from_trash` is implemented for the
# freedesktop.org trash spec (Linux/BSD) and the Windows recycle bin, and
# raises on macOS, which exposes no programmatic trash listing to delegate to.
# This is a *host* capability, not a backend one -- the same value holds for
# TUI, GTK, AppKit and Win32 on a given machine -- so gating the undo
# affordance on it keeps one descriptor set running on every backend.
UNDO_SUPPORTED = sys.platform != "darwin"


# --- places -> sidebar tree descriptor ---------------------------------------
#
# The sidebar is a two-level `tree`: one row per *section* ("Favorites",
# "Locations", ...) at indent 0, collapsible by its chevron the way Finder's
# section headers are, and one leaf row per *place* under it. A row's `path`
# is `[section]` or `[section, place]` -- indices into the `PlaceSection`
# list, which is fixed for the session, so a click resolves straight back to
# what was clicked. Only places are ever the selection; `selected_path` is
# `None` while the active tab shows a folder that isn't one of them. A tree
# because quadraui has no source-list primitive yet (JDonaghy/quadraui#2451):
# section rows here are selectable like any other row.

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
# callers have to reconstruct that same offset themselves because they don't
# read it back from the engine: `_hover_anchor_and_payload` below, for a
# hovered tree row's own tooltip anchor, and `_tree_painted_capacity`, for
# how many fewer rows the bordered tree paints top-and-bottom versus the
# unbordered row band `_tree_capacity` measures.
_TREE_BORDER_INSET = 1.0 if TREE_STYLE["bordered"] else 0.0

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

# Raw PUA codepoints for the same two codicons, straight from
# `quadraui::codicon_names::NAMES` -- needed only because `DataTable`'s own
# `DataRow` has no `Icon`-bearing field the way `Tree`/`Button`/toolbar rows
# do (see `details_table`'s own doc), so the details pane's file/folder
# marker has to be baked into the row's plain cell text instead of going
# through `Icon::resolve`. Picked by hand here for that one case only;
# nowhere else needs them, since everywhere an `Icon` field exists, the
# `{"codicon": ...}` wire shape above is resolved automatically.
_CODICON_FOLDER_GLYPH = ""
_CODICON_FILE_GLYPH = ""

# Type-specific raw PUA codepoints for the details pane's per-file marker,
# same provenance and same why as the two above (also straight out of
# `quadraui::codicon_names::NAMES`): media (image/audio/video), PDF,
# archives, JSON, Markdown, and source code -- so a row's marker says what
# kind of thing it is, not just "file". The Kind column spells the type
# out in words; this is the at-a-glance version.
_CODICON_CODE_GLYPH = ""
_CODICON_MEDIA_GLYPH = ""
_CODICON_PDF_GLYPH = ""
_CODICON_ZIP_GLYPH = ""
_CODICON_JSON_GLYPH = ""
_CODICON_MD_GLYPH = ""

# Extensions `mimetypes` won't call source code but a file manager should:
# `_codicon_glyph` matches these before falling back to the MIME rules.
_CODE_EXTS = {
    "asm", "bash", "c", "cc", "clj", "cpp", "cs", "css", "dart", "go",
    "h", "hh", "hpp", "hs", "html", "java", "js", "jsx", "kt", "lua",
    "mjs", "mm", "php", "pl", "py", "pyi", "rb", "rs", "sass", "scss",
    "sh", "sql", "swift", "ts", "tsx", "vim", "xml", "yaml", "yml",
    "toml",
}


def _codicon_glyph(node: Node) -> str:
    """The Nerd Font marker glyph for one details-table row: `folder` for a
    directory, else a type-specific file icon -- media for images/audio/
    video, the dedicated PDF/JSON/Markdown glyphs, archives as a zip, and
    source code (matched by extension, since `mimetypes` calls e.g. `.py`
    just `text/x-python`) as a code file. Everything else stays the plain
    `file` glyph rather than reaching for a wrong-ish fit."""
    if node.is_dir:
        return _CODICON_FOLDER_GLYPH
    name = node.name.lower()
    ext = name.rpartition(".")[2] if "." in name else ""
    if ext == "json":
        return _CODICON_JSON_GLYPH
    if ext in ("md", "markdown"):
        return _CODICON_MD_GLYPH
    if ext in _CODE_EXTS:
        return _CODICON_CODE_GLYPH
    mime = mimetypes.guess_type(name)[0]
    if mime is None:
        return _CODICON_FILE_GLYPH
    if mime.startswith(("image/", "audio/", "video/")):
        return _CODICON_MEDIA_GLYPH
    if mime == "application/pdf":
        return _CODICON_PDF_GLYPH
    if "zip" in mime or "tar" in mime or mime == "application/x-7z-compressed":
        return _CODICON_ZIP_GLYPH
    return _CODICON_FILE_GLYPH


def _styled_text(text: str) -> dict:
    """One `StyledText` with a single uncolored span -- the shape tree `text`,
    data-table cells, and text_display lines all use; the theme picks colors."""
    return {"spans": [{"text": text, "fg": None, "bg": None}]}


# Terminals that ship the Nerd Font symbols built in, so codicon glyphs paint
# whatever font the user picked. Matched as substrings of `$TERM_PROGRAM`/
# `$TERM`, or of tmux's `client_termname`/`client_termtype` when running
# inside tmux (which hides the outer terminal from the environment).
_NERD_FONT_TERMINALS = ("ghostty", "kitty", "wezterm")
NERD_FONTS_ENV = "QUADRAFILES_NERD_FONTS"
# Read when NERD_FONTS_ENV is unset: the variable's name before the app was renamed.
LEGACY_NERD_FONTS_ENV = "QUADRAUI_FILES_NERD_FONTS"


def detect_nerd_fonts(env: dict[str, str] | None = None) -> bool:
    """Whether this terminal can paint Nerd Font glyphs. A terminal can't
    report its font, so this is a best guess: `$QUADRAFILES_NERD_FONTS`
    (`1`/`0`) decides outright; otherwise yes for terminals that bundle the
    symbols (Ghostty, kitty, WezTerm) -- seen through tmux too -- and no
    otherwise, which keeps the plain-Unicode fallbacks."""
    env = dict(os.environ) if env is None else env
    override = env.get(NERD_FONTS_ENV, env.get(LEGACY_NERD_FONTS_ENV))
    if override is not None:
        return override.strip().lower() not in ("", "0", "false", "no", "off")
    if env.get("GHOSTTY_RESOURCES_DIR") or env.get("KITTY_WINDOW_ID") or env.get("WEZTERM_EXECUTABLE"):
        return True
    names = [env.get("TERM_PROGRAM", ""), env.get("TERM", "")]
    if env.get("TMUX"):
        try:
            names.append(
                subprocess.run(
                    ["tmux", "display", "-p", "#{client_termname} #{client_termtype}"],
                    capture_output=True, text=True, timeout=1,
                ).stdout
            )
        except (OSError, subprocess.SubprocessError):
            pass
    blob = " ".join(names).lower()
    return any(name in blob for name in _NERD_FONT_TERMINALS)


def sidebar_rows(
    sections: list[PlaceSection], collapsed: set[str]
) -> tuple[list[dict], list[PlaceSection | Place]]:
    """Index-aligned `(rows, entries)` for the sidebar tree: each section's
    header row, then -- unless its title is in `collapsed` -- one row per
    place. Rebuilt each frame (a collapse changes which rows exist)."""
    rows: list[dict] = []
    entries: list[PlaceSection | Place] = []
    for s, section in enumerate(sections):
        expanded = section.title not in collapsed
        rows.append(
            {
                "path": [s],
                "indent": 0,
                "icon": None,
                "text": _styled_text(section.title),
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
                    "icon": {"codicon": place.codicon, "fallback": place.fallback, "color": None},
                    "text": _styled_text(place.label),
                    "badge": None,
                    "is_expanded": None,
                }
            )
            entries.append(place)
    return rows, entries


def sidebar_leaf(
    rows: list[dict], *, selected_path: list[int] | None, scroll_offset: int, has_focus: bool = False
) -> dict:
    """A layout-tree *leaf* wrapping the sidebar's tree descriptor. A leaf is
    `{"id", "<kind>": <descriptor>}`; the id is unique across the whole tree.
    `has_focus` keeps arrow keys routed here on the real backends --
    `self.table_focus` is this app's single source of truth for which of the
    sidebar/details table has it, so a caller passes `not self.table_focus`.
    `scroll_offset` is the index of the first painted row -- the tree is
    purely declarative (it renders `rows[scroll_offset..]`), so the app owns
    it; the backend derives the scrollbar thumb from it."""
    return {
        "id": "fm:tree",
        "tree": {
            "id": "fm:tree",
            "rows": rows,
            "selection_mode": "Single",
            "selected_path": selected_path,
            "scroll_offset": scroll_offset,
            "has_focus": has_focus,
            "style": TREE_STYLE,
        },
    }


# --- folder -> details data_table --------------------------------------------
#
# Each details tab lists the immediate children (files + subfolders) of one
# opened folder. `width` is `{"Flex": w}` -- unitless proportional weights that
# lay out the same on every backend, unlike `{"Fixed": n}` (surface-native
# units: cells on TUI, *pixels* on native). A single click emits
# `DataTable/RowSelected` (select + preview only); a double-click, or Enter
# once the table has focus, emits `RowDoubleClicked`/`RowActivated` (open --
# drill into a subfolder, or hand a file to the OS). `idx` indexes straight
# into the row order the table was painted with (`_visible_children`'s
# filtered/sorted order, not necessarily raw `folder.children`).
#
# `selected_idx`/`has_focus` are fed back from `self.selected_file`/
# `self.table_focus` every frame. Engine key routing to the table engages on
# its own, from a `MouseDown` on the table moving the engine's live focused
# id (nothing here drives that -- see `sync_forms`' "engine-level focus is
# already an authoritative value" doc upstream); what this feedback actually
# does is give `data_table_key_event` the `selected_idx`/row count it reads
# off the *painted* descriptor, which Up/Down and Enter both need to resolve
# to `RowSelected`/`RowActivated` instead of falling through unhandled.
# `RowSelected` arriving on the handler does not, by itself, update that
# painted state the way this app's own Python model does.

_SIZE_UNITS = ("B", "KB", "MB", "GB", "TB")


def _human_size(n: int | None) -> str:
    """Human-readable byte count; "" for directories (size_bytes is None)."""
    if n is None:
        return ""
    size = float(n)
    i = 0
    while size >= 1024 and i < len(_SIZE_UNITS) - 1:
        size /= 1024
        i += 1
    return f"{int(size)} {_SIZE_UNITS[i]}" if i == 0 else f"{size:.1f} {_SIZE_UNITS[i]}"


def _human_kind(node: Node) -> str:
    """Finder-style "Kind" for the grid's fourth column: `Folder` for a
    directory, else a short label derived from the name's MIME type --
    `Plain Text` (text/plain), `PNG Image` (image/png), `PDF Document`
    (application/pdf). The subtype carries the format and the main type the
    noun (text→Text, image→Image, application→Document, ...); a short
    subtype (png, pdf, zip, json) is upper-cased the way file managers
    print acronyms. Anything `mimetypes` can't place -- no extension, an
    unknown one -- is honestly just a `File`."""
    if node.is_dir:
        return "Folder"
    mime = mimetypes.guess_type(node.name)[0]
    if mime is None:
        return "File"
    main, _, subtype = mime.partition("/")
    noun = {
        "text": "Text",
        "image": "Image",
        "audio": "Audio",
        "video": "Video",
        "application": "Document",
        "font": "Font",
    }.get(main, main.title())
    label = subtype.removeprefix("x-").replace("-", " ").title()
    if len(label) <= 4:  # an acronym-sized subtype prints upper-case
        label = label.upper()
    return f"{label} {noun}".strip() if label else noun


def _human_mtime(ts: float | None) -> str:
    """Human-readable last-modified timestamp; "" if unreadable or
    out of `datetime`'s representable range -- a pathological `st_mtime`
    (`OverflowError`/`OSError`/`ValueError`) must not break the whole
    details table it renders inside, same as `_safe_size`/`_safe_mtime`
    are defensive about a bad `stat()`."""
    if ts is None:
        return ""
    try:
        return datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return ""


def _filter_children(children: list[Node], query: str) -> list[Node]:
    """`children` narrowed to those whose name contains `query`
    (case-insensitive); an empty/blank query matches everything."""
    q = query.strip().lower()
    if not q:
        return list(children)
    return [c for c in children if q in c.name.lower()]


def _size_sort_key(node: Node) -> tuple[bool, int]:
    """Size ascending, with a missing value (a directory's size) first."""
    return (node.size_bytes is None, node.size_bytes or 0)


def _mtime_sort_key(node: Node) -> tuple[bool, float]:
    """Modified-time ascending, with a missing value first."""
    return (node.mtime is None, node.mtime or 0.0)


def _kind_sort_key(node: Node) -> tuple[bool, str, str]:
    """Kind ascending (directories first, like every other column), with
    the name as the tiebreak so rows of one kind keep their Name order."""
    return (not node.is_dir, _human_kind(node).lower(), node.name.lower())


def _where_sort_key(node: Node) -> tuple[str, str]:
    """A search result's Where column (#56): its folder, then its name."""
    return (str(node.path.parent).lower(), node.name.lower())


_COLUMN_SORT_KEYS = {0: _sort_key, 1: _size_sort_key, 2: _mtime_sort_key, 3: _kind_sort_key, 4: _where_sort_key}


def _sort_children(children: list[Node], col: int, reverse: bool) -> list[Node]:
    """`children` ordered by details-table column `col` (0 Name, 1 Size, 2
    Modified, 3 Kind). Name sorts directories first then case-insensitive
    name -- the tree's own order, so the unsorted (`col == 0`, not
    `reverse`) case matches a freshly loaded folder exactly. Size/Modified
    sort purely by value, with a missing value (a directory's size) sorting
    first; Kind sorts by its label, directories first, name as tiebreak."""
    key = _COLUMN_SORT_KEYS.get(col, _sort_key)
    ordered = sorted(children, key=key)
    return list(reversed(ordered)) if reverse else ordered


def details_table(
    folder: Node,
    index: int,
    *,
    children: list[Node] | None = None,
    sort_col: int = 0,
    sort_reverse: bool = False,
    selected_idx: int | None = None,
    has_focus: bool = False,
    nerd_fonts_enabled: bool = False,
    column_overrides: list[float | None] | None = None,
    tag_color_for: Callable[[Node], str | None] | None = None,
    where_for: Callable[[Node], str] | None = None,
    empty_note: str | None = None,
) -> dict:
    """The data_table descriptor for one opened folder's contents, as the
    content subtree of tab `index`. `children` is the rows' display order
    (filtered/sorted by the caller); defaults to `folder.children` as-is.
    Row order matches `children`, so a click/double-click/Enter `idx` maps
    straight back to the same list the caller used to build it. `sort_col`/
    `sort_reverse` only drive a `▲`/`▼` marker on the active column's
    title -- the actual ordering is `children`'s, already sorted by the
    caller. `selected_idx`/`has_focus` are only meaningful on the active
    tab's own table (see `_details_pane`); passing them lets the real
    backends paint the current selection and route Up/Down/Enter here.
    `nerd_fonts_enabled` (`FileManager`'s own one-time-cached read of
    `QuiApp.nerd_fonts_enabled()`, see its own doc) picks whether a Nerd
    Font marker leads the Name cell: `DataRow` has no `Icon`-bearing field
    the way `Tree`/`Button` rows do, so there is no engine-side
    `Icon::resolve` to lean on here, and the ASCII fallback marker has to
    be chosen by hand instead. The marker is type-specific (`_codicon_glyph`
    -- media/PDF/JSON/code/...), and with no Nerd Font there's nothing an
    ASCII marker would say that doesn't duplicate the trailing "/" a
    folder already carries, so it only appears once there's an actual
    glyph to show. `column_overrides` is the same list `_on_column_resized`
    builds from a real divider-drag (`DataTableEvent::ColumnResized`'s own
    doc: "App should update `column_overrides[col]`") -- one entry per
    column, `None` leaving that column's own `width` spec (the `Flex`
    ratios below) in effect, a `float` pinning it to that many surface
    units instead. Shared globally across every tab's own table (like
    `ratio`/`sort_col`, not per-tab), so resizing a column in one tab
    resizes it everywhere -- defaults to no overrides at all for a direct
    caller (`--dump`, a test) that never passes one. `tag_color_for` (#54)
    is `FileManager._tag_color_for`, or `None` for a direct caller that
    doesn't care about tags -- when given, it leads the Name cell with
    `_tag_dot_span`'s colored dot for whichever child carries a Finder tag,
    same no-op-when-`None`-per-row story `_NullTagReader` already gives a
    real caller on a platform with no tags to show. `where_for` (#56) adds
    a fifth, Where column -- a search tab's results come from many folders
    -- and `empty_note` replaces the "(empty folder)" placeholder (a search
    with no hits isn't an empty folder)."""
    table_id = f"fm:grid:{index}"
    columns = [
        {"title": "Name", "width": {"Flex": 2.0}, "align": "Left"},
        {"title": "Size", "width": {"Flex": 1.0}, "align": "Right"},
        {"title": "Modified", "width": {"Flex": 1.5}, "align": "Left"},
        {"title": "Kind", "width": {"Flex": 1.2}, "align": "Left"},
    ]
    if where_for is not None:
        columns.append({"title": "Where", "width": {"Flex": 2.0}, "align": "Left"})
    if 0 <= sort_col < len(columns):
        arrow = "▼" if sort_reverse else "▲"
        columns[sort_col] = {**columns[sort_col], "title": f"{columns[sort_col]['title']} {arrow}"}

    all_children = folder.children or []
    shown = all_children if children is None else children
    if not shown:
        if folder.load_error:
            # `FileManager._details_pane` shows `unreadable_leaf` instead;
            # this only covers a direct caller (the `--dump` path).
            reason = folder.load_error_reason
            notes = [f"(can't read: {reason})" if reason else "(unreadable)"]
        elif all_children:
            notes = ["(no matches)"]
        else:
            notes = [empty_note or "(empty folder)"]
        blank = _styled_text("")
        rows = [
            {"cells": [_styled_text(n), *[blank] * (len(columns) - 1)], "decoration": "Muted"} for n in notes
        ]
    else:
        rows = []
        for child in shown:
            # A trailing "/" already hints a folder row is navigable
            # (activate to drill in); off a Nerd Font there's nothing an
            # ASCII marker would say that doesn't duplicate that, so the
            # leading codicon marker only appears once there's an actual
            # glyph to show -- no "/ name/" (marker's "/" vs. the trailing
            # one) or "  name" (two stacked blanks) in the ASCII fallback.
            if nerd_fonts_enabled:
                # A type-specific marker (media/PDF/JSON/code/...), not just
                # folder-or-file -- see `_codicon_glyph`.
                marker = _codicon_glyph(child)
                name = f"{marker} {child.name}/" if child.is_dir else f"{marker} {child.name}"
            else:
                name = f"{child.name}/" if child.is_dir else child.name
            size = "" if child.is_dir else _human_size(child.size_bytes)
            modified = _human_mtime(child.mtime)
            kind = _human_kind(child)
            dot = _tag_dot_span(tag_color_for(child)) if tag_color_for is not None else None
            name_spans = [dot] if dot is not None else []
            name_spans.append({"text": name, "fg": None, "bg": None})
            cells = [{"spans": name_spans}, _styled_text(size), _styled_text(modified), _styled_text(kind)]
            if where_for is not None:
                cells.append(_styled_text(where_for(child)))
            rows.append({"cells": cells})

    return {
        "id": table_id,
        "columns": columns,
        "rows": rows,
        "selected_idx": selected_idx,
        "has_focus": has_focus,
        # Reserve a 1-cell margin so the TUI focus ring lands on that border
        # instead of overwriting the header/first column/last row -- same
        # fix as `TreeStyle.bordered` above (JDonaghy/quadraui#2447).
        "bordered": True,
        "column_overrides": [None] * len(columns) if column_overrides is None else column_overrides,
    }


def unreadable_leaf(folder: Node, widget_id: str) -> dict:
    """What the listing shows for a folder that couldn't be read: the OS's
    reason, and on macOS's "Operation not permitted" -- its privacy
    protection (TCC) -- where to grant access. The grant belongs to the
    *terminal app* running this program, which is why it's spelled out."""
    reason = folder.load_error_reason or "unknown error"
    lines = [f"Can't read {folder.path}", f"  {reason}"]
    if sys.platform == "darwin" and reason == "Operation not permitted":
        lines += [
            "",
            "macOS is blocking access to this folder. Allow the app",
            "running quadrafiles (your terminal, for --tui) under",
            "System Settings › Privacy & Security › Files and Folders",
            "(or Full Disk Access), then restart that app.",
        ]
    return {
        "id": widget_id,
        "text_display": {
            "id": widget_id,
            "lines": [_styled_text(line) for line in lines],
            "scroll_offset": 0,
            "auto_scroll": False,
        },
    }


# --- selected file -> read-only preview --------------------------------------
#
# A third region, to the right of the details tabs: a read-only preview of
# whichever file was last selected (activated) in a details table. Built with
# `text_display`, the same read-only line-list primitive the empty-details
# placeholder already uses -- the installed quadraui's `editor` primitive
# wants a caller-measured pixel `rect` and a long list of editor-only fields
# (gutter, diagnostics, git-status markers) rather than slotting into a split
# leaf sized by the layout tree the way every other primitive here does, so
# it does not fit this app's "backend lays out, app only describes" model yet.
# `text_display` is the documented fallback for exactly that gap.
#
# `text_display` defaults to auto-scrolling to the tail of `lines` (built for
# a log/console tail, not a document viewer), but its descriptor also carries
# `scroll_offset` and `auto_scroll` fields -- `auto_scroll: False` plus
# `scroll_offset: 0` pins it to row 0 instead, which is what a preview wants.
# `preview_leaf` sets both explicitly. The `capacity` cap on top of that is
# no longer what keeps the head on screen; it just bounds how much of an
# arbitrarily large file ever gets read and painted.

PREVIEW_MAX_BYTES = 64 * 1024  # read at most this many bytes before truncating


def _looks_binary(sample: bytes) -> bool:
    """A NUL byte or invalid UTF-8 anywhere in `sample` marks it binary --
    the same quick heuristic common file-preview tools use rather than a
    full content-type sniff."""
    if b"\x00" in sample:
        return True
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        return True
    return False


def _trim_incomplete_utf8_tail(data: bytes) -> bytes:
    """Drop a trailing partial UTF-8 multi-byte sequence, if one is there.
    A hard byte cutoff (like `PREVIEW_MAX_BYTES`) can slice through the
    middle of a multi-byte character; left alone, that dangling fragment
    makes an otherwise-valid text sample decode as invalid (or, worse, read
    as binary). Looks back at most 4 bytes -- the longest a UTF-8 sequence
    gets -- for a lead byte whose sequence runs past the end of `data`."""
    limit = min(4, len(data))
    for i in range(1, limit + 1):
        byte = data[-i]
        if byte & 0xC0 == 0x80:
            continue  # a continuation byte; keep walking back
        if byte & 0xE0 == 0xC0:
            seq_len = 2
        elif byte & 0xF0 == 0xE0:
            seq_len = 3
        elif byte & 0xF8 == 0xF0:
            seq_len = 4
        else:
            return data  # an ASCII byte (or an invalid lead byte): nothing to trim
        return data[:-i] if seq_len > i else data
    return data


def _size_kind_placeholder(node: Node, mime: str | None, byte_count: int | None = None) -> str:
    """"N bytes · <mime>" placeholder text, shared by a binary file's own
    inline preview line (`preview_lines`' binary branch) and an image's
    `fallback_text` (`preview_leaf`'s image branch -- shown only if the
    backend's own decode fails: a corrupt file, or a raster format it
    doesn't support). `byte_count` overrides `node.size_bytes` only when
    the caller already read a truncated sample and wants to report exactly
    what it read, not the file's full on-disk size -- `preview_lines` is
    the only caller that ever passes it; the image branch never does, since
    it never reads the file into Python at all."""
    size = _human_size(node.size_bytes if node.size_bytes is not None else byte_count)
    return f"{size} · {mime or 'binary'}"


# `image/svg+xml` is excluded from `preview_leaf`'s image branch below --
# it's valid UTF-8 XML text (`_looks_binary` already says so), and quadraui's
# `Image` primitive decodes raster formats, not vector ones, so routing it
# through there would trade today's actual markup preview for a plain
# fallback placeholder. Every other `image/*` MIME type is a raster guess
# worth trying -- an unsupported one just shows `fallback_text` instead of
# painting anything, never raises (verified against both a corrupt file and
# a missing path).
_RASTER_IMAGE_EXCLUDED_MIME = {"image/svg+xml"}


def preview_lines(node: Node | None, *, capacity: int) -> list[dict]:
    """Styled-text lines for the preview pane: no selection, a directory, or
    a non-regular file (pipe/socket/device -- opening one of those can block
    or hang) all get a short hint; a binary/undecodable file gets a one-line
    "N bytes · <type>" placeholder; a text file gets its content, truncated
    (by bytes read, and again to `capacity` lines) so an arbitrarily large
    file never has to be painted in full. `capacity` is always at least 1,
    so there is room for a lone truncation marker even against a one-row
    pane."""
    if node is None:
        return [_styled_text("No file selected.")]
    if node.is_dir:
        return [_styled_text("Select a file to preview it.")]
    if not node.path.is_file():
        return [_styled_text("Not a regular file.")]
    capacity = max(1, capacity)
    try:
        with node.path.open("rb") as f:
            data = f.read(PREVIEW_MAX_BYTES + 1)
    except FileNotFoundError:
        return [_styled_text(f"{node.name} is no longer there")]
    except OSError as exc:
        reason = exc.strerror or str(exc)
        return [_styled_text(f"{node.name} can't be read ({reason})")]
    byte_truncated = len(data) > PREVIEW_MAX_BYTES
    if byte_truncated:
        data = _trim_incomplete_utf8_tail(data[:PREVIEW_MAX_BYTES])
    if _looks_binary(data):
        kind, _encoding = mimetypes.guess_type(node.name)
        return [_styled_text(_size_kind_placeholder(node, kind, len(data)))]
    lines = data.decode("utf-8", errors="replace").splitlines() or [""]
    line_truncated = len(lines) > capacity
    needs_marker = byte_truncated or line_truncated
    # Only steal a content row for the truncation marker when there isn't
    # already a free one below the last line -- otherwise `capacity` rows
    # of a file that just barely overflowed its byte cap would lose a line
    # it didn't need to.
    shown = capacity - 1 if (needs_marker and len(lines) >= capacity) else min(capacity, len(lines))
    rows = [_styled_text(line) for line in lines[:shown]]
    if needs_marker:
        rows.append(_styled_text("… (truncated)"))
    return rows


def preview_leaf(node: Node | None, *, capacity: int) -> dict:
    """The layout-tree leaf for the preview pane. A raster image (any
    `image/*` MIME type except `image/svg+xml`, see `_RASTER_IMAGE_EXCLUDED_MIME`'s
    own doc) gets a real `image` leaf pointed straight at the file -- a
    no-op on the TUI (`fallback_text` paints instead, worded exactly like
    the binary-file placeholder `preview_lines` already shows for one), but
    a real decoded picture on every native backend. Everything else gets
    the existing read-only `text_display` of `preview_lines(node,
    capacity=capacity)`, pinned to the head of the file (`auto_scroll:
    False`, `scroll_offset: 0`) rather than its default tail-follow
    behavior."""
    if node is not None and not node.is_dir and node.path.is_file():
        mime, _encoding = mimetypes.guess_type(node.name)
        if mime is not None and mime.startswith("image/") and mime not in _RASTER_IMAGE_EXCLUDED_MIME:
            return {
                "id": "fm:preview",
                "image": {
                    "id": "fm:preview",
                    "source": {"Path": str(node.path)},
                    "intrinsic_size": None,
                    "fit": "Contain",
                    "fallback_text": _size_kind_placeholder(node, mime),
                },
            }
    return {
        "id": "fm:preview",
        "text_display": {
            "id": "fm:preview",
            "lines": preview_lines(node, capacity=capacity),
            "auto_scroll": False,
            "scroll_offset": 0,
        },
    }


# --- preview header: name/size/type + a close control ------------------------
#
# A one-line header above the preview's own content, naming what it's
# showing: the file name (ellipsised -- there's no char-width/pixel-width
# metric this app can read back from either backend, so this is a
# conservative character cap rather than a pixel-exact one) and its size,
# paired the same way `_tooltip_payload` already pairs them for a file,
# both in the header's *left* segments -- `StatusBar`'s own layout
# never drops a left segment, unlike the right half's priority-drop (see
# `fit_right_start`'s doc at the pin), so the size survives at realistic
# window widths instead of being the first thing dropped. The modified
# time and the close control are the right segments, ordered least-
# important first (`fit_right_start`'s own convention) so a narrow column
# drops the timestamp before ever touching the close control. Built with
# `status_bar` -- the same left/right-segment primitive the bottom status
# bar already uses -- rather than `text_display`, because a
# `StatusBarSegment` can carry an `action_id`: the close control is just a
# segment with one set, and clicking it raises a `StatusBar`/`SegmentClicked`
# event carrying that id back, same mechanism a closable tab's × already
# relies on for its own `TabClosed`. No bespoke hit-testing or widget needed.

PREVIEW_HEADER_CLOSE_ACTION = "fm:preview:close"

# Address-bar breadcrumb clicks: `f"{CRUMB_ACTION_PREFIX}{depth}"`, depth 0
# being the filesystem root -- see `FileManager._address_leaf`.
CRUMB_ACTION_PREFIX = "fm:crumb:"

TAB_BAR_ID = "fm:tabs"
_PREVIEW_NAME_MAX_CHARS = 40  # upper bound; the header leaf tightens this per the column's own width
_PREVIEW_HEADER_RESERVED_CELLS = 2 + 3  # MIN_GAP_CELLS + " × " -- see the header leaf's own doc


def _ellipsize(name: str, max_chars: int) -> str:
    """`name` capped to `max_chars` characters, with a trailing "…" marker
    when it had to be cut."""
    if len(name) <= max_chars:
        return name
    return name[: max_chars - 1] + "…"


def _preview_header_parts(node: Node | None) -> tuple[str, str, str]:
    """`(name, size, modified)` text for the preview header. `name` is the
    raw, un-ellipsized file name (or "No file selected") -- how much of it
    actually fits depends on the column's current cell width, which this
    free function has no way to read, so sizing it is the header leaf's
    job. `size`/`modified` are `""` where there's nothing to say about
    either (no selection, or a folder -- `_tooltip_payload` already
    reports a folder's own size/mtime as meaningless, see its own doc)."""
    if node is None:
        return "No file selected", "", ""
    if node.is_dir:
        return node.name, "", ""
    return node.name, _human_size(node.size_bytes), _human_mtime(node.mtime)


# --- layout spacing -----------------------------------------------------------
#
# `padding`/`gap` are wire keys siblings of a node's own key (`{"split":
# {...}, "padding": 8.0, "gap": 8.0}`, not nested inside it) on a `row`/
# `column`/`split`/`tabs`/`panel` node. Every value is "surface-native
# pixels" (`quadraui_binding_core
# ::layout::Spacing`'s own doc): rounded up to a whole pixel on a real
# pixel backend (GTK/macOS/Win, a no-op for the whole-pixel values this app
# uses), and rounded up to whole terminal cells on the TUI, against the
# engine's own 8x16 nominal-cell-size fallback (`Backend::char_width`/
# `line_height` both report `1.0` there, not a real font measurement, so
# they can't supply the pixel-to-cell ratio themselves). `_PANE_PADDING_PX`/
# `_PANE_GAP_PX` are `8.0` -- exactly `_NOMINAL_CELL_PX_WIDTH` horizontally,
# but half of `_NOMINAL_CELL_PX_HEIGHT` vertically -- so `math.ceil` rounds
# both up to exactly one TUI row/column on every edge/gap either way, while
# staying a modest, VS-Code-ish inset on a real pixel backend.
_NOMINAL_CELL_PX_WIDTH = 8.0
_NOMINAL_CELL_PX_HEIGHT = 16.0

_PANE_PADDING_PX = 8.0  # inset around a split's own area (every edge, or `x`-only)
_PANE_GAP_PX = 8.0  # gap between side-by-side panes (fm:split, fm:detail_split)


def _quantise_cols(px: float, char_width: float) -> float:
    """How many of the viewport's own horizontal units (pixels on a real
    backend, columns on the TUI) a `padding`/`gap` wire value of `px`
    actually costs -- mirrors `quadraui_binding_core::layout
    ::quantise_horizontal` exactly: `math.ceil`'d to a whole pixel on a
    pixel backend (`char_width > 1.0`, a real font measurement -- the
    engine ceils here too, see its own doc; a no-op for the whole-pixel
    values this app uses, but kept so the two never silently diverge for a
    fractional one), rounded up to a whole column against
    `_NOMINAL_CELL_PX_WIDTH` on the TUI."""
    if char_width > 1.0:
        return math.ceil(px)
    return math.ceil(px / _NOMINAL_CELL_PX_WIDTH)


def _quantise_rows(px: float, line_height: float) -> float:
    """`_quantise_cols`'s vertical counterpart, against `quantise_vertical`
    and `_NOMINAL_CELL_PX_HEIGHT`."""
    if line_height > 1.0:
        return math.ceil(px)
    return math.ceil(px / _NOMINAL_CELL_PX_HEIGHT)


# --- chrome: menu bar ---------------------------------------------------------
#
# Finder has a real menu bar; this app's own `menu_bar` leaf is quadraui's
# equivalent. On macOS, `Backend::install_menu_bar` is *supposed* to hoist
# it into the real `NSApp.mainMenu` for free -- "every generic caller ...
# gets this with no macOS-specific call site required". At the previously
# pinned quadraui 0.11.0, a `menu_bar` leaf nested inside a `split` (this
# app's own shape, to pin it to one row) never installed there: the
# system menu bar showed only AppKit's unbundled-script boilerplate, not
# this app's own items (JDonaghy/quadraui#2560). `compose::MenuSystem::
# render`'s own fix for that landed in quadraui 0.12.0 (the per-frame
# repaint pass that followed the initial paint was overwriting
# `Backend::install_menu_bar`'s correctly-populated `NSMenu` with an
# empty one) -- not independently re-verified here against a real macOS
# window (native behavior is manual-verification-only, see the repo's own
# testing doc), but the exact symptom this paragraph used to describe. A
# real, interactive menu bar in every other sense on the TUI: open/close, hover-to-switch
# between top-level menus, Alt+<mnemonic-letter> activation (an item's
# `&` prefix marks which letter -- `&View` underlines "V"), arrow-key
# navigation within an open dropdown, and Escape-to-close are all handled
# internally by the engine's own interaction layer, the same way `DataTable`
# row selection is once it has focus -- this app never tracks `open_item`/
# `focused_item` itself (always `None`) and never sees an "opened"/"closed"
# event for a dropdown, only `MenuActivated` once an actual item (not a
# parent with its own submenu) is chosen. A click on a top-level item opens/
# closes/switches dropdowns with no app involvement at all regardless of
# what currently has focus; clicking or Enter-ing a leaf item fires
# `{"MenuActivated": "<that item's id>"}` and closes the dropdown, both
# without any other event this app has to filter out first. Alt+<letter>
# does the same, but only once the strip itself already has real engine
# focus (`Tab`, the same way a sidebar click or `Tab` gives the sidebar
# tree real focus) -- `MenuBar::handle_key`'s own Alt-mnemonic branch is
# reached only through normal focused-widget routing, so a fresh session's
# first Alt+<letter> does nothing (see `tests/test_menu_bar.py`'s own
# `_focus_menu_bar`). The installed quadraui build's own
# `MenuBar` is also a widget-contract `Interactive` widget in its own
# right, so it is a real `Tab` stop -- the first `Tab` press of a fresh
# session lands focus there (`{"FocusChanged": "fm:menubar"}`), ahead of
# the sidebar tree/details table this app does track (`table_focus`); this
# app has no equivalent state for menu-bar focus itself, since every other
# effect of having it (opening a dropdown, picking an item) still only
# ever reaches Python as `MenuActivated`.
#
# Pinned to its own 1-line `first_min` the same way the now-removed
# toolbar was -- see `_render`'s own doc -- above everything else in the
# window, including the status bar. Four menus so far, each wired to
# existing actions rather than new ones invented to fill a slot:
#   File   New Folder, New Tab -- `_new_folder`/`_open`, already behind
#          the context menu/`t`. Find… -- `_start_search` (#56), also
#          `cmd+f`/`ctrl+f`.
#   Edit   Copy, Paste -- `_copy`/`_paste`, already behind the context
#          menu/`cmd+c`+`cmd+v`. Paste is `disabled` (greyed, not hidden --
#          unlike the context menu's own Paste, which only appears at all
#          once something's been copied) when the clipboard is empty, the
#          conventional menu-bar way to show "nothing to paste" without
#          the item's presence itself jumping around.
#   View   Hide/Show Sidebar, Hide/Show Preview, each item's own label
#          flipping with the state it toggles, the way Finder's real
#          "Hide Sidebar"/"Show Sidebar" does -- not a static label plus
#          a `checked` checkmark.
#   Window Close Tab -- `_close_tab`, already behind `w`. Real Finder's
#          Window menu is about actual OS windows (Minimize/Zoom/Merge
#          All) that don't exist here -- this app's "windows" are tabs
#          within one, and quadraui-py exposes no minimize/zoom call to
#          Python at all (only `set_document_edited`/
#          `set_represented_filename`) -- so Close Tab is what's real to
#          offer, not a placeholder standing in for window chrome this
#          app doesn't have.
# Help is a natural follow-up once there's a real action (an About box,
# a docs link) to hang on it.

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
MENU_WINDOW_ID = "menu:window"
MENU_WINDOW_CLOSE_TAB_ID = "window:close_tab"


def _menu_bar(*, sidebar_visible: bool, preview_visible: bool, has_clipboard: bool) -> dict:
    """The `menu_bar` leaf for `_render`'s own topmost strip. Rebuilt every
    frame (like `_toolbar` used to be) since an item's own label/`disabled`
    state depends on live state."""
    return {
        "id": MENU_BAR_ID,
        "menu_bar": {
            "id": MENU_BAR_ID,
            "items": [
                {
                    "id": MENU_FILE_ID,
                    "label": "&File",
                    "submenu": [
                        {"id": MENU_FILE_NEW_FOLDER_ID, "label": _styled_text("New Folder")},
                        {"id": MENU_FILE_NEW_TAB_ID, "label": _styled_text("New Tab")},
                        {"id": MENU_FILE_FIND_ID, "label": _styled_text("Find…")},
                    ],
                },
                {
                    "id": MENU_EDIT_ID,
                    "label": "&Edit",
                    "submenu": [
                        {"id": MENU_EDIT_COPY_ID, "label": _styled_text("Copy")},
                        {
                            "id": MENU_EDIT_PASTE_ID,
                            "label": _styled_text("Paste"),
                            "disabled": not has_clipboard,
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
                    ],
                },
                {
                    "id": MENU_WINDOW_ID,
                    "label": "&Window",
                    "submenu": [
                        {"id": MENU_WINDOW_CLOSE_TAB_ID, "label": _styled_text("Close Tab")},
                    ],
                },
            ],
            "open_item": None,
            "focused_item": None,
        },
    }


# --- chrome: status bar -------------------------------------------------------
#
# `StatusBarSegment` requires explicit fg + bg (unlike the theme-driven
# `StyledText` spans elsewhere, `set_theme` never touches it) -- so the status
# bar needs its own light/dark pair, picked by `_apply_system_theme` from the
# same `system_theme()` read that chooses between `_VSCODE_DARK_THEME` and
# `_VSCODE_LIGHT_THEME`, stored on the instance (`self._status_fg`/`_bg`/
# `_accent`) rather than as one fixed module-level triple -- otherwise the
# band stayed dark navy regardless of the OS's light/dark preference. The
# accent foreground highlights the cursored folder's name.
_STATUS_DARK_FG = {"r": 220, "g": 220, "b": 230, "a": 255}
_STATUS_DARK_BG = {"r": 30, "g": 32, "b": 48, "a": 255}
_STATUS_DARK_ACCENT = {"r": 245, "g": 224, "b": 138, "a": 255}

_STATUS_LIGHT_FG = {"r": 40, "g": 40, "b": 40, "a": 255}
_STATUS_LIGHT_BG = {"r": 225, "g": 225, "b": 225, "a": 255}
_STATUS_LIGHT_ACCENT = {"r": 0, "g": 95, "b": 184, "a": 255}


# --- chrome: OS theme + global keybindings -----------------------------------
#
# `set_theme`/`register_accelerator` are, like `line_height`/`chrome_line_height`
# in `FileManager.__init__`, only reachable from top-level code: both need the
# same exclusive borrow on `QuiApp` that `_handle`/`_render` already hold for
# the whole dispatch that invokes them, so calling either from inside one
# raises the same "already borrowed" error the module doc's reentrancy note
# describes for the overlay/OS calls -- and neither is on the `QuiApp.actions()`
# handle that works around that for those. Called once, from `__init__`,
# before `run_tui`/`run_native` ever takes over: both "take effect immediately
# on this app's own live backend" and are separately replayed onto whichever
# real backend a later `run_tui`/`run_native` call constructs, so one call here
# covers every backend.

# A VS Code-like palette, as a `set_theme` override merged onto whichever
# backend's own default theme -- only the handful of `Theme` fields this app's
# own chrome (tree, details grid, tabs) actually paints need a value here;
# every other field keeps the installed theme's own default. The status bar
# is NOT painted from this palette -- `StatusBarSegment` takes its own
# explicit fg/bg, so it is picked separately in `_apply_system_theme` from
# the `_STATUS_DARK_*`/`_STATUS_LIGHT_*` pair, right below.
_VSCODE_DARK_THEME = {
    "background": "#1e1e1e",
    "foreground": "#d4d4d4",
    "surface_bg": "#252526",
    "surface_fg": "#cccccc",
    "accent_bg": "#007acc",
    "accent_fg": "#ffffff",
    "selected_bg": "#264f78",
    "selection_bg": "#264f78",
    "hover_bg": "#2a2d2e",
    "hover_fg": "#d4d4d4",
    "header_bg": "#2d2d2d",
    "header_fg": "#cccccc",
    "border_fg": "#3c3c3c",
    "separator": "#3c3c3c",
    "muted_fg": "#9d9d9d",
    "tab_bar_bg": "#252526",
    "tab_active_bg": "#1e1e1e",
    "tab_active_fg": "#ffffff",
    "tab_inactive_fg": "#969696",
    "input_bg": "#3c3c3c",
    "scrollbar_thumb": "#424242",
    "scrollbar_track": "#1e1e1e",
}

_VSCODE_LIGHT_THEME = {
    "background": "#ffffff",
    "foreground": "#1e1e1e",
    "surface_bg": "#f3f3f3",
    "surface_fg": "#424242",
    "accent_bg": "#005fb8",
    "accent_fg": "#ffffff",
    "selected_bg": "#add6ff",
    "selection_bg": "#add6ff",
    "hover_bg": "#e8e8e8",
    "hover_fg": "#1e1e1e",
    "header_bg": "#f3f3f3",
    "header_fg": "#424242",
    "border_fg": "#c8c8c8",
    "separator": "#c8c8c8",
    "muted_fg": "#6e6e6e",
    "tab_bar_bg": "#f3f3f3",
    "tab_active_bg": "#ffffff",
    "tab_active_fg": "#1e1e1e",
    "tab_inactive_fg": "#6e6e6e",
    "input_bg": "#ffffff",
    "scrollbar_thumb": "#c2c2c2",
    "scrollbar_track": "#f3f3f3",
}


def _theme_overrides(dark: bool) -> dict:
    """The VS Code-like `set_theme` override dict for `dark` -- shared by
    `_set_theme`'s direct `self.app.set_theme` call and `_dispatch`'s
    deferred `self.actions.set_theme` one, so both apply the exact same
    palette for the same flag."""
    return _VSCODE_DARK_THEME if dark else _VSCODE_LIGHT_THEME


def _status_colors(dark: bool) -> tuple[dict, dict, dict]:
    """The `(fg, bg, accent)` status-bar color triple for `dark` -- shared
    by `_set_theme` and `_dispatch`'s `SystemThemeChanged` branch, same
    reasoning as `_theme_overrides`."""
    if dark:
        return _STATUS_DARK_FG, _STATUS_DARK_BG, _STATUS_DARK_ACCENT
    return _STATUS_LIGHT_FG, _STATUS_LIGHT_BG, _STATUS_LIGHT_ACCENT


# Real OS-level accelerators (C15) for the bindings that are safe to claim
# globally. `register_accelerator`'s `scope` only ever matches as `Global`
# today -- `Widget`/`Mode` are accepted but silently never fire, see that
# method's own doc -- so there is no way to suppress a binding while the
# filter/rename text box has focus. Only non-printable/chorded bindings are
# registered here for exactly that reason: a single printable letter (`r`
# reload, `q` quit, a bare `Enter` to open) stays a plain, Python-dispatched
# key instead of a registered accelerator, since claiming one of those
# globally would steal it from the edit box unconditionally, breaking typing
# that very letter into a rename/filter query. `_handle` still ignores every
# accelerator below while `edit_mode` is set, same as it already ignores the
# equivalent plain keys there.
ACCELERATORS = [
    {"id": "fm:accel:rename", "binding": {"Literal": "F2"}, "scope": "Global", "label": "Rename"},
    {"id": "fm:accel:delete", "binding": {"Literal": "Delete"}, "scope": "Global", "label": "Move to Trash"},
    # Finder's Find (#56): a search tab over the folder's subfolders. The
    # `/` key is still the live filter over the folder on screen.
    {"id": "fm:accel:search", "binding": {"Literal": "ctrl+f"}, "scope": "Global", "label": "Find"},
    {"id": "fm:accel:search_cmd", "binding": {"Literal": "cmd+f"}, "scope": "Global", "label": "Find"},
    # Finder's own New Folder chord is cmd+shift+n; Explorer's and
    # Nautilus's is ctrl+shift+n -- both registered, same dual-binding
    # pattern as search above, so either host's muscle memory works.
    {"id": "fm:accel:new_folder", "binding": {"Literal": "ctrl+shift+n"}, "scope": "Global", "label": "New Folder"},
    {"id": "fm:accel:new_folder_cmd", "binding": {"Literal": "cmd+shift+n"}, "scope": "Global", "label": "New Folder"},
    # Duplicate is cmd+d in Finder; Explorer/Nautilus have no equivalent
    # chord to mirror (ctrl+d means something else in both), so this one
    # stays mac-only for now -- still reachable everywhere from the
    # context menu.
    {"id": "fm:accel:duplicate", "binding": {"Literal": "cmd+d"}, "scope": "Global", "label": "Duplicate"},
    {"id": "fm:accel:copy", "binding": {"Literal": "ctrl+c"}, "scope": "Global", "label": "Copy"},
    {"id": "fm:accel:copy_cmd", "binding": {"Literal": "cmd+c"}, "scope": "Global", "label": "Copy"},
    {"id": "fm:accel:paste", "binding": {"Literal": "ctrl+v"}, "scope": "Global", "label": "Paste"},
    {"id": "fm:accel:paste_cmd", "binding": {"Literal": "cmd+v"}, "scope": "Global", "label": "Paste"},
    {"id": "fm:accel:get_info", "binding": {"Literal": "ctrl+i"}, "scope": "Global", "label": "Get Info"},
    {"id": "fm:accel:get_info_cmd", "binding": {"Literal": "cmd+i"}, "scope": "Global", "label": "Get Info"},
    # The standard "no right-click" context-menu chord (Windows/terminal
    # convention) -- a second keyboard stand-in alongside the dedicated
    # `Menu` key, which most laptop keyboards (Mac ones included) don't
    # have at all. A real right-click opens the context menu too (the
    # module doc's own note on the details grid and empty space), but
    # these stay the only way in for a keyboard-only session, and for the
    # sidebar tree, which this app has no right-click wiring for yet.
    {"id": "fm:accel:menu", "binding": {"Literal": "shift+F10"}, "scope": "Global", "label": "Menu"},
]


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


def _tooltip_payload(widget_id: str, node: Node) -> dict:
    """A `Tooltip` descriptor for `node`. A folder's `size_bytes`/`mtime`
    describe the folder itself, not a meaningful "contents" summary, so
    only a file gets the second line."""
    lines = [str(node.path)]
    if not node.is_dir:
        lines.append(f"{_human_size(node.size_bytes)} · {_human_mtime(node.mtime)}")
    return {"id": widget_id, "text": "\n".join(lines)}


# --- native chrome: window title / dirty-dot / tray / cursor ----------------
#
# C13: the window title tracks the current path, a dirty-dot (and, on macOS,
# a represented-filename proxy icon) marks a pending rename, a tray icon +
# menu appear where the backend has one, and the pointer cursor swaps to a
# resize glyph during a divider drag, restored once the drag ends.
#
# Each of the four calls this needs has a different safety story on the
# backend this app's own `self.app` always talks to (the headless
# `TuiBackend` -- see the module doc's reentrancy note for why `run_native`
# moving the app's descriptors/handlers onto a real GTK/AppKit/Win32 window
# doesn't change which backend `self.app` itself queries, but *does* change
# which backend a deferred action queued through `self.actions` is drained
# against -- that queue is replayed by whichever loop, `run_tui` or
# `run_native`, is actually pumping events when the handler fills it):
#
#   * `set_title` -- always safe. Every backend implements `WindowControl::
#     set_title` (the TUI one via OSC 0/2), so `_sync_window_title` calls it
#     unconditionally on every navigation.
#   * `set_cursor` -- always safe. `Backend::set_cursor` returns whether the
#     glyph was actually applied rather than raising (`False`, never an
#     error, on a backend with no native pointer concept), so a divider drag
#     calls it unconditionally too, and the drag-ends-here reset (any event
#     other than another divider drag, while `self._dragging` is set --
#     typically `MouseUp`) calls it back to `"default"` the same way.
#   * `set_document_edited` / `set_represented_filename` -- only `MacBackend`
#     overrides either; every other backend (TUI included, even running on
#     a Mac) inherits `WindowControl`'s default `BackendError::Unsupported`,
#     surfaced as `InternalError` -- and that error, raised while draining a
#     handler's queued deferred action, would tear down the whole
#     `run_tui`/`run_native` loop, not just no-op the one call. There is no
#     `backend_caps()` name that distinguishes this (`"window_control"` is
#     `True` on every backend, TUI included, since `set_title` does work
#     there). So these two are gated on `self.native_window_chrome`, an
#     opt-in flag this app never sets itself -- only `cli.py`/this module's
#     own `__main__` block sets it, and only right before a `run_native()`
#     call where `_NATIVE_BACKEND == "macos"` (the *built* feature, not the
#     host OS: a `--features gtk` build run on macOS must not set this).
#   * `set_tray_icon` / `set_tray_tooltip` / `set_tray_menu` -- `Backend::
#     tray` returns `None` permanently on `TuiBackend` (a terminal has no
#     notification-area concept at all -- see `tests/test_window_tray.py`'s
#     own caps tests, kept exactly for that reason), but `self.app.
#     backend_caps()` always reads *that* dormant headless backend, even
#     once `run_native` has moved this app's descriptors onto a real window
#     -- `self.app` itself never queries any other backend (same reentrancy
#     note as above), so `backend_caps()["tray"]` can never usefully gate
#     this. Gated on `self.native_tray` instead, an opt-in flag exactly like
#     `native_window_chrome`'s, set `True` where `_NATIVE_BACKEND` names any
#     of the three native backends (all of which declare `tray: True`).
#     Queued through `self.actions` from `_prime_native_chrome`, called once
#     from the first `_handle` dispatch of a run loop that set the flag --
#     not from `__init__`, which only ever owns the dormant headless
#     backend and so could never make the tray appear regardless of what
#     it called.


def _window_title(path: Path) -> str:
    """`~/Documents — quadrafiles`-style window title for `path`: `~`
    relative to the user's home directory when `path` is under it (the
    bare home directory itself renders as `~`, not `~/`), the full path
    otherwise."""
    home = Path.home()
    if path == home:
        label = "~"
    else:
        try:
            label = f"~/{path.relative_to(home)}"
        except ValueError:
            label = str(path)
    return f"{label} — quadrafiles"


def _tray_icon_png() -> bytes:
    """A minimal valid 1x1 opaque-white PNG -- just enough bytes for
    `set_tray_icon`'s `ImageSource` decoder to accept, built in code rather
    than checked in as a binary asset. The real glyph a packaged app would
    want is an OS-level concern (an `.ico`/`.icns`/themed SVG this project
    does not ship) outside this demo's scope."""
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)  # 1x1, 8-bit RGBA
    idat = zlib.compress(b"\x00\xff\xff\xff\xff", 9)  # filter byte + one opaque white pixel
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


TRAY_MENU_OPEN_HOME_ID = "fm:tray:open_home"
TRAY_MENU_QUIT_ID = "fm:tray:quit"


def _tray_menu_items() -> list[dict]:
    """The tray icon's click menu: `Open home` (via `open_path`, the OS's
    own file manager/app for it, same as this app's own context-menu
    `Open`) and `Quit`."""
    return [
        {"id": TRAY_MENU_OPEN_HOME_ID, "label": _styled_text("Open home")},
        {"id": TRAY_MENU_QUIT_ID, "label": _styled_text("Quit")},
    ]


# --- the live QuiApp ---------------------------------------------------------
#
# event -> handler mutates plain Python attributes -> the runner repaints ->
# `render()` reads them and returns the whole frame's layout tree.

UP_KEY = {"Named": "Up"}
DOWN_KEY = {"Named": "Down"}
LEFT_KEY = {"Named": "Left"}
RIGHT_KEY = {"Named": "Right"}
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


class FileManager:
    """Holds the lazily-scanned model and the live UI state the `render` and
    handler callbacks share. Build one, then call `run_*` for a real backend or
    drive it headlessly with `step`, the push-and-dispatch pair the run loops
    perform per event."""

    def __init__(
        self,
        root_path: Path | None = None,
        width: int = 100,
        height: int = 30,
        *,
        sections: list[PlaceSection] | None = None,
        tag_reader: TagReader | None = None,
        spotlight: Callable[[str], Iterable[str]] | None | object = ...,
    ):
        """Open on `root_path` (default: the home folder, as Finder and
        Explorer do). `sections` overrides the host OS's own sidebar places
        (`default_sections`) -- tests pass a fixed set. `tag_reader`
        overrides `TAG_READER` (#54) -- a test passes its own stub, since
        there is no real Finder xattr to read on the box the suite runs
        on; a real run never passes one, picking up the host's own
        capability (`_MacTagReader` on macOS, `_NullTagReader` elsewhere).
        `spotlight` (#56) is the "This Mac" search runner, `query -> paths`:
        left out, the host's own (`default_spotlight`, `mdfind` on macOS);
        `None` offers no This Mac scope; a test passes a stub."""
        self._spotlight = default_spotlight() if spotlight is ... else spotlight
        self.sections = default_sections() if sections is None else sections
        self._tag_reader: TagReader = TAG_READER if tag_reader is None else tag_reader
        # Hides the whole tag-color picker (Get Info's buttons, the context
        # menu's "Tags" submenu) whenever the active reader can't actually
        # persist a tag -- the default `_NullTagReader` on Windows/Linux, or
        # a test's own stub standing in for one. Does *not* gate the grid's
        # own colored dot (`_tag_color_for` below): a `_NullTagReader` just
        # never has a color to report, so the dot already stays off with no
        # extra check needed there.
        self._tags_supported = not isinstance(self._tag_reader, _NullTagReader)
        self._tag_cache: dict[Path, str | None] = {}  # path -> last-read tag color, see `_tag_color_for`
        # Which node a resolved Get Info dialog's own tag button (#54)
        # should apply to -- set right before that dialog opens, same
        # "only meaningful while its own dialog is up" story `_delete_target`
        # already has for the trash confirm.
        self._get_info_target: Node | None = None
        self.collapsed_sections: set[str] = set()  # sidebar section titles folded shut
        self._roots: dict[str, Node] = {}  # filesystem anchor -> its model root (see `_node_for`)
        self.root = self._node_for(root_path or Path.home())  # the start folder
        self.height = height
        self.scroll = 0                 # index of the first painted sidebar row
        self.ratio = 0.2                # sidebar width fraction
        self.preview_ratio = 0.65       # details-vs-preview width fraction, within the body's second pane
        self.preview_visible = False    # `p`/header-×/View menu toggle; preview_ratio is kept either way
        self.sidebar_visible = True     # View menu's Hide/Show Sidebar; `ratio` is kept either way
        # One entry per tab: the folder it shows, and its own Back/Forward
        # stacks (most recent last). There is always at least one tab.
        self.open: list[Node] = [self.root]
        self.back: list[list[Node]] = [[]]
        self.forward: list[list[Node]] = [[]]
        self.active_tab = 0             # index into self.open
        self.message = ""               # transient status hint
        self.selected_file: Node | None = None  # last row selected/activated in a details tab
        self.table_focus = True         # whether the active details table (vs the sidebar) has focus
        # The start folder's own load was already attempted; surface a
        # failure right away rather than leaving the list looking like an
        # ordinary empty folder with no explanation -- e.g. macOS blocking a
        # sandboxed terminal's access to `~/Documents`.
        self._report_load_error(self.root)

        # Filter/sort/rename state for the active details table.
        self.filter_text = ""           # live search query; "" narrows nothing
        self.sort_col = 0               # details column last clicked (0 Name/1 Size/2 Modified)
        self.sort_reverse = False       # reversed by a second click on the same column
        # One entry per details column (Name/Size/Modified/Kind), `None`
        # leaving that column's own Flex ratio in effect -- a real divider
        # drag's `ColumnResized` sets the dragged column's entry to its new
        # width, shared globally across every tab's own table, same as
        # `sort_col` above.
        self.column_overrides: list[float | None] = [None, None, None, None]
        self.edit_mode: str | None = None  # None | "filter" | "rename": which box the bottom panel shows
        self.edit_text = ""             # live buffer for whichever box is open
        self.rename_target: Node | None = None  # node a "rename" edit_mode would commit onto

        # Which node the currently open confirm dialog / context menu is for,
        # so the `MessageDialogResolved` / `ContextMenuItemActivated` event that
        # closes it knows what to act on.
        self._delete_target: Node | None = None
        self._menu_target: Node | None = None
        # Copy/Paste clipboard: an in-app buffer, not the OS clipboard --
        # `QuiAppActions` has `clipboard_read_file_list` but no matching
        # writer (JDonaghy/quadraui#2553), so a real Finder-interoperable
        # Copy isn't possible yet. Holds the node Copy last captured; Paste
        # reads it without clearing it, so pasting into several folders in a
        # row (like a real clipboard) works.
        self._clipboard: Node | None = None
        # The one trashed node an `Undo` click may put back, consumed on use:
        # a second restore of the same path has nothing left to find and fails
        # inside the event pump, where this app cannot catch it.
        self._undo_target: Node | None = None
        self._toast_seq = 0  # makes each toast's id unique
        # Tray's `Quit` item (C13) can't raise `_Quit` itself -- that
        # exception only means anything to `_wrap_quit`'s own wrapper, two
        # call frames up from `_on_menu_item`. Set here, checked there,
        # right after every `inner(event)` dispatch.
        self._quit_requested = False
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
        # `_tree_capacity` needs these, but `_render` -- which calls it --
        # cannot query them live: `QuiApp`'s constructor below renders frame
        # 0 synchronously, before `self.app` itself exists to query, and
        # every later render runs from inside an active `self.app` call
        # (`step`/`screen`/`screen_contains`), which cannot be re-entered.
        # These placeholders cover that first render; overwritten with the
        # real measured values from `self.app` right after it exists.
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
        # Hover-tooltip state (see that section's own doc). `_hover` is the
        # current pointer target (`None` when nothing is hovered); `_hover_gen`
        # is the generation token every armed `post_after` timer carries, so
        # a later hover change (or a re-arm of the auto-dismiss window on
        # continued movement, see `_on_hover_moved`) can invalidate one still
        # in flight. `_tooltip_visible` is `True` only once a "show" timer has
        # actually fired -- `_on_hover_moved` re-arms the auto-dismiss window
        # on continued movement only while this is set, never while still
        # waiting out the initial show delay. `_tooltip_delay_ms` is
        # placeholder-then-overwrite like the metrics above -- `QuiApp.
        # style()` can't be read before `self.app` exists.
        self._hover: dict | None = None
        self._hover_pointer: tuple[float, float] | None = None
        self._hover_gen = 0
        self._tooltip_visible = False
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
        # The preview pane's layout-tree leaf, cached from `self.selected_file`
        # by `_set_selected_file` -- see that method for why `_render` only
        # reads this instead of reading+decoding the file itself every frame.
        self._preview_leaf = preview_leaf(self.selected_file, capacity=self._preview_content_capacity())
        # Hot-reload state (off by default -- `enable_hot_reload` turns it on).
        # The render/handler the engine is given below are trampolines that
        # re-resolve `self._render_frame`/`self._handle` on every call, so a
        # reload only has to swap `self.__class__` and never re-register into
        # `QuiApp` (which a reload triggered from inside an event dispatch
        # could not do anyway -- reentrant borrow).
        self.reload_error: BaseException | None = None  # last failed reload, shown in the status bar
        self.reload_count = 0            # successful reloads so far
        self._hr_watcher: ModuleWatcher | None = None
        self._hr_thread: tuple[threading.Event, threading.Thread] | None = None
        self._hr_rollback = None         # armed for the first frame after a reload
        # Filesystem-watch state (off by default -- `enable_fs_watch` turns it
        # on; see that method's own doc for why this app doesn't start it
        # here unconditionally).
        self._fw_watcher: _FolderSnapshot | None = None
        self._fw_thread: tuple[threading.Event, threading.Thread] | None = None
        self.app = QuiApp(width, height, render=lambda: self._render_frame())
        # Obtained here, from top-level code: `actions()` is the only way the
        # handler can reach an overlay/OS call, and it is unreachable once a
        # run loop owns the app. See the module doc.
        self.actions = self.app.actions()
        # Obtained here too, same "once, from top-level code, shared with
        # the handler" story `self.actions` has: `_on_hover_entered` posts
        # the delayed show/auto-dismiss timers this section's own doc
        # describes through this handle, and `enable_hot_reload`'s watcher
        # thread posts its wake through it.
        self.waker = self.app.waker()
        self.app.set_handler(lambda event: self._handle(event))
        self._line_height = self.app.line_height()
        self._chrome_line_height = self.app.chrome_line_height()
        self._char_width = self.app.char_width()
        self._viewport_width, self._viewport_height, _scale = self.app.viewport()
        self._nerd_fonts_enabled = self.app.nerd_fonts_enabled()
        self.refresh_tooltip_delay()
        self._refresh_preview()  # frame 0 ran with the placeholder capacity above
        self._apply_system_theme()
        for accelerator in ACCELERATORS:
            try:
                self.app.register_accelerator(accelerator)
            except QuadrauiError:
                # A backend that doesn't recognize this chord (`cmd+f` off
                # macOS, say) rejects the registration; skip just that one
                # entry rather than letting it raise out of `__init__` and
                # take every other, otherwise-fine, accelerator down with it.
                pass
        # Window title (C13): only cached here, never sent -- nothing is
        # titled until a run loop has a terminal or window to title (see
        # `live_title`). `start_live_title` sends this initial value and
        # `_sync_window_title` (called from `_handle`) keeps it current.
        self._title_cache = _window_title(self.cursor.path)
        # Tray icon + menu, and the represented-filename proxy icon for the
        # start folder (C13): unlike the calls above, neither is safe to
        # attempt here -- `self.app` only ever talks to the dormant headless
        # backend at this point (see this section's own "native chrome"
        # doc), so nothing done to `self.app`/`self.actions` in `__init__`
        # could ever reach a real tray or window. `_prime_native_chrome`,
        # called once from the first `_handle` dispatch instead, is what
        # actually sets these up on a `native_tray`/`native_window_chrome`
        # run.

    def _apply_system_theme(self) -> None:
        """OS theme match (C14): read the OS's light/dark preference once at
        startup and merge in the matching VS Code-like palette, and pick the
        matching status-bar colors (`StatusBarSegment` isn't theme-driven,
        see `_STATUS_DARK_FG`'s own doc). Falls back to the backend's own
        default theme and the dark status colors, both untouched, when
        `system_theme()` raises `InternalError` -- `Unsupported`, on the
        headless TUI backend with no `$COLORFGBG` set (see that method's own
        doc).

        Only ever reads the headless driver `self.app` wraps before any run
        loop starts -- `run_tui()`/`run_native()` haven't moved this app's
        state onto a real terminal/window backend yet at construction time,
        so this call's own result is still only the TUI-only `$COLORFGBG`
        heuristic, not the OS's own light/dark preference. That is not the
        last word, though: once a run loop hands this app's state to a real
        terminal/window backend, every `SystemThemeChanged` that backend
        ever reports -- its own first read of the OS's actual preference,
        or a later live switch -- reaches `_dispatch`'s matching branch,
        which applies it live via the deferred `set_theme` action (see that
        branch's own doc). This call only covers the gap before the first
        such event arrives, if the running backend ever sends one."""
        try:
            info = self.app.system_theme()
        except InternalError:
            return
        self._set_theme(info["dark"])

    def _set_theme(self, dark: bool) -> None:
        """Merge in the VS Code light/dark palette and pick the matching
        status-bar colors for `dark`, by calling `self.app.set_theme`
        directly. Only safe to call from top-level code holding no
        handler-dispatch borrow on `self.app` -- i.e. from `__init__`
        itself, before any run loop starts. `_dispatch`'s `SystemThemeChanged`
        branch cannot reach this (the same reentrant-borrow restriction the
        module doc describes for every other `QuiApp` call made mid-dispatch);
        it queues the equivalent change through the deferred `self.actions.set_theme`
        instead."""
        self.app.set_theme(_theme_overrides(dark))
        self._status_fg, self._status_bg, self._status_accent = _status_colors(dark)

    def set_nerd_fonts(self, enabled: bool) -> None:
        """Paint codicon glyphs (sidebar places, row markers) instead
        of their plain fallbacks. Top-level only, like `_set_theme` -- call
        before `run_tui()`; quadraui replays it onto the real terminal
        backend. Native backends bundle the codicon font and need no call."""
        self.app.set_nerd_fonts(enabled)
        self._nerd_fonts_enabled = self.app.nerd_fonts_enabled()

    @property
    def window_title(self) -> str:
        """The title this app last set (or, before any event, the one
        `__init__` set at construction) -- `cli.py`'s/this module's own
        `__main__`'s public read of `_title_cache`, so a `run_native()`
        caller doesn't have to reach into a private attribute to derive its
        own `title=` argument from the start path."""
        return self._title_cache

    def start_live_title(self) -> None:
        """Turn on window/terminal titling and send the current title. Call
        from top-level code right before `run_tui()` -- like
        `register_accelerator` in `__init__`, it calls `self.app` directly,
        which a handler cannot. `TuiBackend::set_title` writes straight to
        stdout, so a closed or console-less stdout can make it fail; a
        cosmetic call must not stop the app from starting."""
        self.live_title = True
        try:
            self.app.set_title(self._title_cache)
        except QuadrauiError:
            pass

    def _sync_window_title(self) -> None:
        """Window title (C13), called from `_handle` after every event:
        if the cursored folder changed since the last call, updates the
        cached title and, once `live_title` is on, queues a `set_title`
        (safe on every backend) and, where `native_window_chrome` says it's safe (see
        that attribute's own doc), a `set_represented_filename` for the
        same folder. A plain equality check against the cached title
        rather than tracking `self.cursor` itself, so this fires exactly
        when the *displayed* title would actually change (not, e.g., on
        every keystroke that leaves the cursor on the same node)."""
        search = _search_of(self.cursor)
        title = f"Search: {search.query} — quadrafiles" if search is not None else _window_title(self.cursor.path)
        if title == self._title_cache:
            return
        self._title_cache = title
        if not self.live_title:
            return
        self.actions.set_title(title)
        if self.native_window_chrome:
            self.actions.set_represented_filename(str(self.cursor.path))

    def _prime_native_chrome(self) -> None:
        """One-time native-chrome setup, called from the top of `_handle` on
        the first dispatch of whichever run loop set `native_window_chrome`/
        `native_tray` (`__init__` can't do this itself -- see this module's
        "native chrome" doc, above `_window_title`, for why `self.app`/
        `self.actions` there could never reach a real window or tray).

        A represented-filename proxy icon for the *start* folder, where
        `native_window_chrome` says that's safe -- `_sync_window_title`
        only ever queues one when the cursor actually moves, which the
        start folder by definition hasn't done yet.

        A tray icon, tooltip and menu, where `native_tray` says the live
        backend has one. Wrapped the same defensive way as
        `register_accelerator` in `__init__`: a backend that declares a
        tray but rejects one of the three calls anyway should not break
        the run loop its own first dispatch is part of."""
        if self._native_chrome_primed:
            return
        self._native_chrome_primed = True
        if self.native_window_chrome:
            self.actions.set_represented_filename(str(self.cursor.path))
        if self.native_tray:
            try:
                self.actions.set_tray_icon({"Bytes": _tray_icon_png()})
                self.actions.set_tray_tooltip("quadrafiles")
                self.actions.set_tray_menu(_tray_menu_items())
            except QuadrauiError:
                pass

    # --- model + navigation helpers ------------------------------------------

    def _node_for(self, path: Path) -> Node:
        """The model node for `path`, built on demand. Every node hangs off
        its filesystem root (`/`, `C:\\`), so any folder -- a sidebar place,
        the start folder, a breadcrumb's ancestor -- has a real parent chain
        to go Up through, and two routes to the same folder share one node.
        Walks down from the root loading each ancestor (one directory read
        per level, cached after that). A component the listing hides (a
        dotfile named on the command line) gets a node of its own that its
        parent's listing still doesn't show."""
        path = Path(os.path.abspath(path))
        anchor = path.anchor or os.sep
        node = self._roots.get(anchor)
        if node is None:
            node = self._roots[anchor] = build_root(Path(anchor))
        for part in path.relative_to(anchor).parts:
            ensure_loaded(node)
            match = next((c for c in node.children or () if c.name == part), None)
            if match is None:
                child_path = node.path / part
                match = Node(name=part, path=child_path, is_dir=child_path.is_dir(),
                             mtime=_safe_mtime(child_path), parent=node)
            node = match
        ensure_loaded(node)
        return node

    @property
    def cursor(self) -> Node:
        """The folder the active tab is showing -- what the status bar, the
        window title, `r` and the sidebar highlight all follow."""
        return self.open[self.active_tab]

    def _sidebar(self) -> tuple[list[dict], list[PlaceSection | Place]]:
        return sidebar_rows(self.sections, self.collapsed_sections)

    def _sidebar_selected_index(self, entries: list[PlaceSection | Place]) -> int | None:
        """Row index of the place the active tab is showing, if it is one."""
        if _search_of(self.cursor) is not None:
            return None  # a search tab shows results, not its starting folder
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
        first, the "Left at a filesystem root" case below being the one
        live example. Once the tree does have engine focus, the installed
        quadraui build's own `TreeNavCore` moves its keyboard cursor
        itself and reports `TreeEvent::SelectionChanged` instead of a
        plain `KeyPressed` -- `_on_sidebar_selection_changed` handles that
        case, which is how a sidebar click or `Tab` normally gets here."""
        _rows, entries = self._sidebar()
        places = [i for i, e in enumerate(entries) if isinstance(e, Place)]
        if not places:
            return
        current = self._sidebar_selected_index(entries)
        if current is None:
            target = places[0] if delta > 0 else places[-1]
        else:
            pos = places.index(current)
            target = places[max(0, min(len(places) - 1, pos + delta))]
        place = entries[target]
        self._navigate(self._node_for(place.path))

    def _navigate(self, node: Node, *, select: Node | None = None, record: bool = True) -> None:
        """Show `node` in the active tab, Explorer-style: the tab's previous
        folder goes onto its Back stack (and Forward is cleared) unless
        `record` is off -- Back/Forward themselves move between the stacks.
        `select` pre-selects a row in the new listing (going Up selects the
        folder you came from)."""
        if not node.is_dir:
            return
        ensure_loaded(node)
        self._report_load_error(node)
        current = self.cursor
        if record and node is not current:
            self.back[self.active_tab].append(current)
            self.forward[self.active_tab].clear()
        self.open[self.active_tab] = node
        self._set_selected_file(select)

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

    def _new_tab(self, node: Node) -> None:
        """Open `node` in a new tab after the active one, and switch to it."""
        ensure_loaded(node)
        self._report_load_error(node)
        at = self.active_tab + 1
        self.open.insert(at, node)
        self.back.insert(at, [])
        self.forward.insert(at, [])
        self.active_tab = at
        self._set_selected_file(None)
        self.table_focus = True

    def _tree_capacity(self) -> int:
        """Painted rows that fit in the body's row band: the app's measured
        viewport height less the four chrome rows above/below it -- the
        menu bar row, `fm:menubar_split`'s own divider, `fm:outer`'s own
        divider, and the bottom status line -- each `chrome_line_height`
        tall, plus `fm:split`'s own top/bottom `padding` (quantised the
        same way the engine quantises it on this backend -- see
        `_quantise_rows`'s own doc), all converted into row units via
        `line_height`. Two nested vertical splits (menu bar over
        everything, then body over the status bar) cost two divider rows,
        not one -- confirmed by counting the real painted screen rather
        than assuming dividers are free. Reads the cached metrics
        `__init__` measured from `self.app` itself (`viewport`/
        `line_height`/`chrome_line_height`/`char_width`) rather than
        guessing from the constructor's `height` argument. Named for the
        tree, its first caller, but the details and preview panes sit in
        that same vertical band (the nested detail/preview split is
        side-by-side, not stacked) so this doubles as their row capacity
        too -- `_preview_content_capacity` derives the preview's own
        (smaller, for its header and that split's own divider) line cap
        from it."""
        chrome_rows = 4 * self._chrome_line_height / self._line_height
        padding_rows = 2 * _quantise_rows(_PANE_PADDING_PX, self._line_height) / self._line_height
        return max(1, int(self._viewport_height / self._line_height - chrome_rows - padding_rows))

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

    def _set_selected_file(self, node: Node | None) -> None:
        """The one place `selected_file` is assigned, so the cached preview
        leaf above never goes stale."""
        self.selected_file = node
        self._refresh_preview()

    # --- hover tooltips (see that section's own doc) -------------------------

    def refresh_tooltip_delay(self) -> None:
        """Re-reads `Style.tooltip_delay_ms` off `self.app.style()` into
        `_tooltip_delay_ms` -- VS Code's own 500ms default if that key is
        ever absent or non-positive. `__init__` calls this once up front;
        top-level code that calls `self.app.set_style(...)` afterwards
        (e.g. a test shortening the delay, same real-short-sleep pattern
        `quadraui-py/tests/test_tooltips.py` uses) calls this right after
        to make a later hover observe the new value -- `_on_hover_entered`
        itself cannot read `self.app.style()` fresh every time it arms a
        timer, since it runs from inside a handler, where any further call
        on `self.app` hits the same "already borrowed" wall the module doc
        describes for every other overlay/OS call."""
        delay = self.app.style().get("tooltip_delay_ms")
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
        top_inset = _quantise_rows(_PANE_PADDING_PX, self._line_height)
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
                2 * self._chrome_line_height  # the menu bar row, then its own split's divider
                + top_inset
                + _TREE_BORDER_INSET
                + (row - self.scroll) * self._line_height
            )
            width = max(1.0, self.ratio * self._viewport_width - 2 * _TREE_BORDER_INSET - left_inset)
            return (x, y, width, self._line_height), _tooltip_payload("fm:tooltip:tree", node)
        if kind == "details":
            if not self.open:
                return None, None
            folder = self.open[self.active_tab]
            children = self._visible_children(folder)
            row = hover["row"]
            if row is None or not (0 <= row < len(children)):
                return None, None
            node = children[row]
            x = left_inset + self.ratio * self._viewport_width
            default_y = 2 * self._chrome_line_height + top_inset + self._line_height
            _x, y = self._hover_pointer or (0.0, default_y)
            second_split_width = (1.0 - self.ratio) * self._viewport_width
            details_width = (
                second_split_width * self.preview_ratio if self.preview_visible else second_split_width
            )
            width = max(1.0, details_width)
            return (x, y, width, self._line_height), _tooltip_payload("fm:tooltip:details", node)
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
            self.message = f"{node.name} ({_human_size(node.size_bytes)})"
            return
        self._new_tab(node)

    def _refresh(self) -> None:
        node = self.cursor
        search = _search_of(node)
        if search is not None:
            self._run_search(node, search.query, search.scope, search.root)
            return
        stale_paths = {child.path for child in node.children or ()}
        node.children = None
        ensure_loaded(node)
        self._report_load_error(node)
        # A Finder tag set outside this app (or outside this session) has
        # nothing to do with the directory listing itself, so nothing else
        # here would notice it -- drop every child's cached tag color
        # (`_tag_color_for`'s own cache) so the next render re-reads it
        # instead of showing whatever was true before this reload.
        for path in stale_paths | {child.path for child in node.children or ()}:
            self._tag_cache.pop(path, None)
        if not node.load_error:
            self.message = f"reloaded {node.name or node.path}"
        if self.selected_file is not None and self.selected_file not in node.children:
            self._set_selected_file(None)

    def _close_tab(self, index: int) -> None:
        """Close tab `index` -- unless it's the last one: like Explorer's,
        the window always browses somewhere."""
        if not (0 <= index < len(self.open)):
            return
        if len(self.open) == 1:
            self.message = "the last tab stays open"
            return
        self._cancel_searches_in([self.open[index], *self.back[index], *self.forward[index]])
        del self.open[index], self.back[index], self.forward[index]
        if self.active_tab > index or self.active_tab >= len(self.open):
            self.active_tab = max(0, self.active_tab - 1)

    def _toggle_preview(self) -> None:
        """`p`: show/hide the preview pane (its header and content both).
        `preview_ratio` is left untouched either way, so re-showing it
        restores the same divider position it had before."""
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

    def _on_menu_activated(self, item_id: str) -> None:
        """A `MenuActivated` event: an actual menu-bar item was chosen (not
        a parent whose own click just opens/closes its submenu -- that
        never reaches the app at all, see `_menu_bar`'s own doc). Every
        branch reuses the exact handler the context menu/a plain key
        already calls for the same action -- the menu bar is one more
        door to it, never a second implementation. Edit > Copy acts on
        `_delete_candidate()` (the current selection), same as the
        context menu's own Copy; Edit > Paste can't fire at all while
        `_menu_bar` left it `disabled` (an empty clipboard), so this never
        has to re-check that itself."""
        if item_id == MENU_FILE_NEW_FOLDER_ID:
            self._new_folder()
        elif item_id == MENU_FILE_NEW_TAB_ID:
            self._open()
        elif item_id == MENU_FILE_FIND_ID:
            self._start_search()
        elif item_id == MENU_EDIT_COPY_ID:
            self._copy(self._delete_candidate())
        elif item_id == MENU_EDIT_PASTE_ID:
            self._paste()
        elif item_id == MENU_VIEW_SIDEBAR_ID:
            self._toggle_sidebar()
        elif item_id == MENU_VIEW_PREVIEW_ID:
            self._toggle_preview()
        elif item_id == MENU_WINDOW_CLOSE_TAB_ID:
            self._close_tab(self.active_tab)

    def _sidebar_entry(self, path: list[int]) -> PlaceSection | Place | None:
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
        if isinstance(entry, Place):
            self._navigate(self._node_for(entry.path))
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
        if isinstance(entry, Place):
            self._navigate(self._node_for(entry.path))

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
        way -- so a row's `idx` keeps mapping straight back to it."""
        children = folder.children or []
        shown = _filter_children(children, self.filter_text)
        return _sort_children(shown, self.sort_col, self.sort_reverse)

    def _on_header_clicked(self, col: int) -> None:
        """A details-table header click: sort by that column, or reverse the
        current sort if it's already the active column. `sort_col`/
        `sort_reverse` are app-global, so this re-sorts every open details
        table, not just the one the click came from -- `_details_pane`
        applies them to every tab.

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
        self.table_focus = True

    def _on_column_resized(self, col: int, width: float) -> None:
        """A real column-divider drag (`DataTableEvent::ColumnResized`):
        pin that column to its new width -- `column_overrides` is
        app-global, same as `sort_col`/`sort_reverse` above, so a resize in
        one tab's table resizes every tab's. Engine-reported `col` is
        always in range for this table's own column count; the bounds
        check is defensive, not expected to ever fail."""
        if 0 <= col < len(self.column_overrides):
            self.column_overrides[col] = width
        elif col == len(self.column_overrides):
            self._where_width = width  # a search tab's own Where column (#56)

    def _select_detail(self, idx: int) -> None:
        """A details-table row was *selected* (a single click, or Up/Down
        navigation once the table has focus): load it into the preview pane
        (see `_set_selected_file`) without opening anything -- a plain
        click only ever reaches here, never `_activate_detail`. `idx`
        indexes the same filtered/sorted order the table was painted with,
        not raw `folder.children`."""
        if not self.open:
            return
        folder = self.open[self.active_tab]
        children = self._visible_children(folder)
        if not (0 <= idx < len(children)):
            return
        self.table_focus = True
        self._set_selected_file(children[idx])

    def _activate_detail(self, idx: int) -> None:
        """A details-table row was *activated* (double-click, Enter once the
        table has focus, or the context menu's Open): navigate the tab into
        a subfolder, or select the file and queue opening it with the OS's
        default app. `idx` indexes the same filtered/sorted order the table
        was painted with, not raw `folder.children`."""
        if not self.open:
            return
        folder = self.open[self.active_tab]
        children = self._visible_children(folder)
        if not (0 <= idx < len(children)):
            return
        self.table_focus = True
        child = children[idx]
        if child.is_dir:
            target = self._resolve_result(child)  # a search result's real folder
            if target is not None:
                self._navigate(target)  # Explorer: open a folder in place
        else:
            self._set_selected_file(child)
            self.message = f"opening {child.name} ({_human_size(child.size_bytes)})"
            self._open_with_os(child)

    def _on_row_context_menu_requested(self, idx: int) -> None:
        """A details-table `DataTableEvent::ContextMenuRequested` -- a real
        right-click directly on row `idx` (`DataTable::handle_row_press`'s
        own `RowPress::ContextMenu` branch). Finder-parity: select that row
        the same way a left click would, then put up its context menu --
        the row-level counterpart to the `MouseUp`-on-empty-space case
        `_dispatch`'s own `"MouseUp"` branch still handles directly (the
        engine resolves this case into its own `DataTable` event instead,
        with no bare `MouseUp` for this app to see)."""
        if not self.open:
            return
        children = self._visible_children(self.open[self.active_tab])
        if not (0 <= idx < len(children)):
            return
        self._select_detail(idx)
        self._request_context_menu(children[idx])

    def _open_table_selection_or_cursor(self) -> None:
        """Enter/`o`: the real backends route Enter straight to
        `DataTable/RowActivated` once the table has engine focus and a row
        is selected (see `_dispatch`'s `DataTable` branch) -- this runs for
        an Enter the engine did not rewrite, and for `o` whenever the table
        has only this app's own `table_focus` flag, not real engine focus
        from a mouse click -- once a click gives the `DataTable` widget
        engine focus, its own type-to-jump claims a bare `o` first (see
        `tests/test_detail_click.py`'s module doc). With the list focused,
        opens its selection (if still listed); with the sidebar focused,
        hands focus to the list."""
        if not self.table_focus:
            self._on_sidebar_enter()
            return
        children = self._visible_children(self.cursor)
        if self.selected_file in children:
            self._activate_detail(children.index(self.selected_file))

    def _on_grid_arrow(self, name: str) -> None:
        """An arrow key while the list has key focus. Up/Down move the row
        selection -- the engine rewrites those into `RowSelected` itself
        only after a real mouse `MouseDown` on the table, so a keyboard
        session handles them here, through the same `_select_detail`.
        Right opens the selected folder in place (a file row only hints at
        Enter, since handing it to the OS is what Enter/`o` are for); Left
        goes up to the parent, selecting the folder we came from, and at a
        filesystem root hands key focus to the sidebar -- the keyboard way
        across, alongside Tab."""
        children = self._visible_children(self.cursor)
        if name in ("Up", "Down"):
            idx = -1  # nothing selected yet: either arrow lands on the first row
            if self.selected_file in children:
                idx = children.index(self.selected_file)
            idx = min(idx + 1, len(children) - 1) if name == "Down" else max(idx - 1, 0)
            if 0 <= idx < len(children):
                self._select_detail(idx)
            return
        if name == "Right":
            if self.selected_file not in children:
                return  # nothing selected here (or a filter narrowed it out)
            if self.selected_file.is_dir:
                self._activate_detail(children.index(self.selected_file))
            else:
                self.message = f"{self.selected_file.name} is a file — press Enter to open it"
            return
        if not self._go_up():
            if self.sidebar_visible:
                self.table_focus = False
                self.message = "arrows are on the sidebar"
            else:
                self.message = "already at the top"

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
        state = SearchState(query, scope, root, node)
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

    def _cancel_searches_in(self, folders: Iterable[Node]) -> None:
        for folder in folders:
            search = _search_of(folder)
            if search is not None:
                search.cancel.set()

    def _resolve_result(self, node: Node | None) -> Node | None:
        """The real model node behind a row on the active tab: a search
        result is resolved by path (see the search section's doc), anything
        else is already real. `None` (with a message) for a result whose
        file has since gone."""
        if node is None or _search_of(self.cursor) is None or node is self.cursor:
            return node
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return None
        return self._node_for(node.path)

    def _search_results_moved(self, old: Path, new: Path | None) -> None:
        """Keep search results in step with a rename (`new`) or a trash
        (`new is None`) of `old`, done from a search tab or anywhere else."""
        for search in self._live_searches():
            kept: list[Node] = []
            for result in search.node.children or ():
                if not _is_under(result.path, old):
                    kept.append(result)
                elif new is not None:
                    result.path = new / result.path.relative_to(old)
                    result.name = result.path.name
                    kept.append(result)
            search.node.children = kept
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

    # --- file actions: delete/trash, open, reveal, context menu -------------
    #
    # Every overlay/OS call below goes through `self.actions`, the deferred
    # handle, so these are safe to reach from `_handle`; see the module doc.
    # Paths are checked for existence first: the queue applies an action after
    # the handler returns, and a `move_to_trash` of a vanished path fails
    # inside the event pump, where this app has no way to catch it.

    def _open_with_os(self, node: Node) -> None:
        """Hand `node` to the OS's default application for it."""
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return
        self.actions.open_path(str(node.path))

    def _reveal_in_os(self, node: Node) -> None:
        """Show `node` in the desktop's own file manager."""
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return
        self.actions.reveal_in_file_manager(str(node.path))

    def _delete_candidate(self) -> Node | None:
        """What every single-selection keyboard action (Delete, the `Menu`
        key, F2, and the Duplicate/Copy/Get Info accelerators) acts on: the
        row selected in the current listing -- by a click, Up/Down, or an
        activation -- if it's still listed there. Like Finder/Explorer,
        nothing selected means nothing to act on: the folder being browsed
        is never the target (contrast New Folder/Paste, which always act on
        it deliberately -- see `_new_folder`/`_paste`)."""
        if self.selected_file in (self.cursor.children or ()):
            return self._resolve_result(self.selected_file)
        return None

    def _protected(self, node: Node) -> bool:
        """Never rename or trash a filesystem root or a sidebar place
        (Desktop, Documents, the home folder...)."""
        return node.parent is None or any(
            place.path == node.path for section in self.sections for place in section.places
        )

    # --- filter box, inline rename -------------------------------------------
    #
    # Both share one bottom-panel text_input (`edit_mode` says which) and one
    # key-handling path (`_handle_edit_key`): typed characters/Backspace edit
    # `edit_text` directly (a filter also mirrors every edit into
    # `filter_text` so the listing narrows live), Enter commits, Escape
    # cancels. No `QuiApp` call happens here, same as every other handler path.

    def _start_filter(self) -> None:
        """`/`: open the bottom filter box, seeded with whatever query (if
        any) is already narrowing the listing."""
        self.edit_mode = "filter"
        self.edit_text = self.filter_text

    def _start_rename(self, node: Node | None) -> None:
        """F2: open an inline rename box seeded with `node`'s current name,
        and mark the window dirty (C13) where that's safe (see
        `native_window_chrome`'s own doc) -- cleared again by
        `_commit_edit`/`_cancel_edit`."""
        if node is None:
            self.message = "select something to rename"
            return
        if self._protected(node):
            self.message = f"can't rename {node.name or node.path}"
            return
        self.edit_mode = "rename"
        self.rename_target = node
        self.edit_text = node.name
        if self.native_window_chrome:
            self.actions.set_document_edited(True)

    def _edit_insert(self, text: str) -> None:
        self.edit_text += text
        if self.edit_mode == "filter":
            self.filter_text = self.edit_text
        elif self.edit_mode == "search":
            self._search_live(self.edit_text)

    def _edit_backspace(self) -> None:
        self.edit_text = self.edit_text[:-1]
        if self.edit_mode == "filter":
            self.filter_text = self.edit_text
        elif self.edit_mode == "search":
            self._search_live(self.edit_text)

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

        A real limitation, not just a test corner case: `_edit_leaf`'s
        `text_input` paints `"has_focus": True`, but that's a paint hint
        only -- there is no way from here to move the engine's own
        keyboard focus onto it (no `QuiAppActions.set_focus` or
        equivalent), so real engine focus stays wherever a prior real
        click last put it. If that was the details table, the installed
        quadraui build's own `DataTable` claims every unmodified printable
        character itself first for its own type-to-jump
        (`tests/test_detail_click.py`'s own module doc) -- this method
        never even sees it, so a letter typed into the rename/filter box
        right after a real row click is silently dropped; `Backspace`/
        `Enter` are named keys `DataTable` still ignores, so those two
        still arrive here. See `tests/test_search_rename.py`'s own "a real
        click" section doc."""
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
        elif len(key) == 1:
            self._edit_insert(key)
        # else: a non-printable named key (Up/Down/Tab/F2/...) -- ignore.
        return True

    def _commit_edit(self) -> None:
        """Enter: a rename becomes a real rename on disk; a filter's query
        was already live -- this just closes the box and leaves it applied.
        Clears the dirty-dot (C13) a pending rename set, same gate as
        `_start_rename`."""
        was_renaming = self.edit_mode == "rename"
        if was_renaming:
            self._rename(self.rename_target, self.edit_text)
        elif self.edit_mode == "search":
            self.table_focus = True  # results stay; the keyboard goes back to the list
        self.edit_mode = None
        self.rename_target = None
        self.edit_text = ""
        if was_renaming and self.native_window_chrome:
            self.actions.set_document_edited(False)

    def _cancel_edit(self) -> None:
        """Escape: discard the rename (or clear the filter query) and close
        the box. Same dirty-dot clear as `_commit_edit` when the box being
        cancelled was a rename, not a filter."""
        was_renaming = self.edit_mode == "rename"
        if self.edit_mode == "filter":
            self.filter_text = ""
        elif self.edit_mode == "search" and _search_of(self.cursor) is not None:
            self._close_tab(self.active_tab)  # Finder: Esc in the field ends the search
        self.edit_mode = None
        self.rename_target = None
        self.edit_text = ""
        if was_renaming and self.native_window_chrome:
            self.actions.set_document_edited(False)

    def _rename(self, node: Node | None, new_name: str) -> None:
        """Commit a pending rename: a real `Path.rename`, then update the
        model in place (name, path, and every loaded descendant's path) so
        the tree/details listing reflects it without a reload. A no-op
        name, an invalid name, a name collision, or an OS failure reports a
        message and leaves the node untouched."""
        new_name = new_name.strip()
        if node is None or not new_name or new_name == node.name:
            return
        invalid = _invalid_rename_name(new_name)
        if invalid is not None:
            self.message = invalid
            return
        new_path = node.path.with_name(new_name)
        if new_path.exists():
            # A case-only rename (`README.txt` -> `readme.txt`) legitimately
            # resolves to the same file on a case-insensitive filesystem;
            # only a genuinely different, already-occupied path is a
            # collision.
            try:
                same_file = new_path.samefile(node.path)
            except OSError:
                same_file = False
            if not same_file:
                self.message = f'"{new_name}" already exists'
                return
        old_path = node.path
        try:
            node.path.rename(new_path)
        except (OSError, ValueError) as exc:
            self.message = f"rename failed: {exc}"
            return
        self._search_results_moved(old_path, new_path)
        node.path = new_path
        node.name = new_name
        _reparent_paths(node)
        parent = node.parent
        if parent is not None and parent.children is not None:
            parent.children.sort(key=_sort_key)
        self.message = f"renamed to {new_name}"

    def _new_folder(self) -> None:
        """New Folder: create "untitled folder" (or the first numbered
        variant that doesn't collide) inside the folder currently browsed
        -- always `self.cursor`, never whatever row happens to be selected,
        the same way Finder's New Folder always lands beside what you're
        looking at, not beside what you clicked. Selects it and opens an
        inline rename immediately, same as a real Finder/Explorer/Nautilus
        new folder drops you straight into an editable name."""
        parent = self.cursor
        if _search_of(parent) is not None:
            self.message = "can't create a folder in search results"
            return
        if parent.load_error:
            self.message = f"can't create a folder here: {parent.load_error_reason or 'unreadable'}"
            return
        name = _unique_sibling_name(parent, "untitled folder")
        new_path = parent.path / name
        try:
            new_path.mkdir()
        except OSError as exc:
            self.message = f"couldn't create folder: {exc}"
            return
        new_node = Node(name=name, path=new_path, is_dir=True, mtime=_safe_mtime(new_path), parent=parent)
        self._add_child(parent, new_node)
        self._set_selected_file(new_node)
        self._start_rename(new_node)

    def _duplicate(self, node: Node | None) -> None:
        """Duplicate: a real on-disk copy beside the original, named
        Finder-style ("name copy", then "name copy 2", ...), selected once
        it lands. A no-op (with a message) for nothing selected or a
        protected node -- same guard `_rename`/`_trash` use."""
        if node is None:
            self.message = "select something to duplicate"
            return
        if self._protected(node):
            self.message = f"can't duplicate {node.name or node.path}"
            return
        parent = node.parent
        if parent is None:
            # Unreachable in practice -- `_protected` above already covers
            # "no parent" -- but narrows the type for the `parent.path`
            # below rather than asserting it.
            self.message = f"can't duplicate {node.name or node.path}"
            return
        stem = node.name if node.is_dir else node.path.stem
        suffix = "" if node.is_dir else node.path.suffix
        new_name = _unique_sibling_name(parent, f"{stem} copy", suffix)
        try:
            new_node = _copy_entry_to(node, parent.path / new_name, parent)
        except OSError as exc:
            self.message = f"duplicate failed: {exc}"
            return
        self._add_child(parent, new_node)
        self._set_selected_file(new_node)
        self.message = f"duplicated as {new_node.name}"

    def _copy(self, node: Node | None) -> None:
        """Copy: remembers `node` in the in-app clipboard (see `__init__`'s
        own doc on why this isn't the real OS clipboard yet). Doesn't clear
        on a subsequent Paste, so one Copy can seed several folders."""
        if node is None:
            self.message = "select something to copy"
            return
        self._clipboard = node
        self.message = f"copied {node.name}"

    def _paste(self) -> None:
        """Paste: a real on-disk copy of whatever Copy last captured, into
        the folder currently browsed. Keeps the original name unless that
        would collide (pasting back into its own folder always does),
        falling back to Duplicate's own "name copy" numbering in that case
        -- the same choice Finder makes."""
        node = self._clipboard
        if node is None:
            self.message = "nothing to paste"
            return
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            self._clipboard = None
            return
        parent = self.cursor
        if _search_of(parent) is not None:
            self.message = "can't paste into search results"
            return
        if parent.load_error:
            self.message = f"can't paste here: {parent.load_error_reason or 'unreadable'}"
            return
        if (parent.path / node.name).exists():
            stem = node.name if node.is_dir else node.path.stem
            suffix = "" if node.is_dir else node.path.suffix
            new_name = _unique_sibling_name(parent, f"{stem} copy", suffix)
        else:
            new_name = node.name
        try:
            new_node = _copy_entry_to(node, parent.path / new_name, parent)
        except OSError as exc:
            self.message = f"paste failed: {exc}"
            return
        self._add_child(parent, new_node)
        self._set_selected_file(new_node)
        self.message = f"pasted {new_node.name}"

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
        """Get Info: a modal dialog (real Finder's own is a floating
        non-modal panel -- `QuiAppActions.show_float` could get closer, but
        that's a separate, bigger seam than this pass; see VISION.md's
        backlog) with Kind/Size-or-item-count/Modified/Created/Where/
        Permissions, reusing the exact vocabulary the details grid's own
        Kind column and `_human_mtime` already use elsewhere. With
        `self._tags_supported` (#54), also shows the current tag and a
        "Tags…" button: `show_overlay("message_dialog", ...)`'s own button row has no
        wrapping (and rejects `tint` outright -- `InvalidDescriptorError`,
        "this surface does not honor it yet"), so one button per color
        would just overflow off the dialog's own width, unlike a context
        menu's vertically-stacked items. Resolving "Tags…" (through
        `_on_dialog_resolved`) opens exactly that picker instead --
        `_tag_menu_items`, the same list `_request_context_menu`'s own
        "Tags" submenu shows, reused rather than duplicated."""
        if node is None:
            self.message = "select something to get info about"
            return
        try:
            st = node.path.stat()
        except OSError as exc:
            self.message = f"can't get info: {exc}"
            return
        if node.is_dir:
            ensure_loaded(node)
            size_line = f"Contains: {len(node.children or [])} items"
        else:
            size_line = f"Size: {_human_size(st.st_size)}"
        where = node.parent.path if node.parent is not None else node.path.parent
        created = getattr(st, "st_birthtime", st.st_ctime)
        lines = [
            f"Kind: {_human_kind(node)}",
            size_line,
            f"Modified: {_human_mtime(st.st_mtime)}",
            f"Created: {_human_mtime(created)}",
            f"Where: {where}",
            f"Permissions: {filemode(st.st_mode)}",
        ]
        buttons = [{"id": "ok", "label": "OK", "is_default": True, "is_cancel": True}]
        if self._tags_supported:
            lines.append(f"Tag: {self._tag_color_for(node) or 'None'}")
            buttons.append({"id": "tags", "label": "Tags…"})
            self._get_info_target = node
        self.actions.show_overlay(
            "message_dialog",
            {"title": node.name, "body": "\n".join(lines), "buttons": buttons},
        )

    def _request_delete(self, node: Node | None) -> None:
        """Put up a Cancel/Delete confirm dialog for `node`."""
        if node is None:
            self.message = "select something to move to the Trash"
            return
        if self._protected(node):
            self.message = f"can't move {node.name or node.path} to the Trash"
            return
        self._delete_target = node
        kind = "folder" if node.is_dir else "file"
        delete_label = "Delete"
        self.actions.show_overlay(
            "message_dialog",
            {
                "title": "Move to Trash",
                "body": f'Move "{node.name}" ({kind}) to the Trash?',
                "buttons": [
                    {"id": "cancel", "label": "Cancel", "is_cancel": True},
                    {
                        "id": "delete",
                        "label": delete_label,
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
                        # work around. `spec["label"]` shares `delete_label`
                        # with the button's own `label` above so the two can
                        # never silently drift apart.
                        "spec": {
                            "label": delete_label,
                            "variant": "Danger",
                            "icon": {"codicon": "trash", "fallback": ""},
                        },
                    },
                ],
                "severity": "warning",
            },
        )

    def _on_dialog_resolved(self, button_id: str) -> None:
        """The confirm dialog closed with `button_id`: trash on "delete", or
        open the tag-color picker on Get Info's own "tags" button (#54) --
        drop the pending target either way. Only one dialog is ever open at
        a time, so whichever pending target this wasn't for is already
        `None`."""
        target = self._delete_target
        self._delete_target = None
        if button_id == "delete" and target is not None:
            self._trash(target)
        info_target = self._get_info_target
        self._get_info_target = None
        if info_target is not None and button_id == "tags":
            self._open_tag_picker(info_target)

    def _request_context_menu(self, node: Node | None) -> None:
        """Put up a context menu for `node` -- the folder being browsed
        when nothing is selected, like a right-click on a listing's empty
        space (see `_rename`/`_duplicate`/.../`_trash`'s own doc on what
        each item does). "New Folder" and "Paste" are the two exceptions:
        they always act on `self.cursor`, not on whatever this menu's own
        target is, the same way Finder's New Folder/Paste always land in
        the folder you're looking at, never relative to a selected row --
        `_on_menu_item` reaches `_new_folder`/`_paste` themselves for that
        reason, instead of passing them `self._menu_target`. "Paste" only
        appears once a `_copy` has actually put something in the
        clipboard, same as Finder graying it out (here: leaving it off)
        otherwise. Item order keeps "Open"/"Reveal" first, same positions
        `tests/test_actions.py` already pins down, with the newer items
        after them and "Move to Trash" still last. "Tags" (#54) is a
        submenu right after "Get Info", same adjacency real Finder's own
        context menu has, and only appears at all while `self._tags_supported`
        -- hidden on Windows/Linux, same "no equivalent metadata" story
        `_NullTagReader` is for."""
        target = node or self._search_root()
        self._menu_target = target
        items = [
            {"id": "open", "label": _styled_text("Open")},
            {"id": "reveal", "label": _styled_text("Reveal")},
            {"id": "get_info", "label": _styled_text("Get Info")},
        ]
        if self._tags_supported:
            items.append({"id": "tags", "label": _styled_text("Tags"), "submenu": self._tag_menu_items(target)})
        items += [
            {"id": "rename", "label": _styled_text("Rename")},
            {"id": "duplicate", "label": _styled_text("Duplicate")},
            {"id": "copy", "label": _styled_text("Copy")},
            {"id": "new_folder", "label": _styled_text("New Folder")},
        ]
        if self._clipboard is not None:
            items.append({"id": "paste", "label": _styled_text("Paste")})
        items.append({"id": "trash", "label": _styled_text("Move to Trash")})
        self.actions.show_overlay("context_menu", {"items": items}, (2, 2, 0.0, 0.0))

    def _tag_menu_items(self, node: Node) -> list[dict]:
        """The tag-color picker's own items (#54): "No Tag" plus one entry
        per `TAG_COLOR_NAMES`, each with a colored-dot `icon` and `checked`
        set on whichever one is `node`'s own current tag. Used both as the
        context menu's "Tags" submenu (`_request_context_menu`) and as a
        standalone top-level menu Get Info's own "Tags…" button opens
        (`_open_tag_picker`) -- either way, picking one fires the same
        `"tag:<name>"` id `_on_menu_item` applies through `_set_tag_color`."""
        current = self._tag_color_for(node)
        tag_items = [{"id": "tag:None", "label": _styled_text("No Tag"), "checked": current is None}]
        for color in TAG_COLOR_NAMES:
            r, g, b = _TAG_RGB[color]
            tag_items.append(
                {
                    "id": f"tag:{color}",
                    "label": _styled_text(color),
                    "checked": current == color,
                    "icon": {"glyph": _TAG_DOT_GLYPH, "fallback": "*", "color": {"r": r, "g": g, "b": b, "a": 255}},
                }
            )
        return tag_items

    def _open_tag_picker(self, node: Node) -> None:
        """Get Info's "Tags…" button (#54): opens `_tag_menu_items(node)` as
        a standalone context menu, with `self._menu_target` set to `node` so
        `_on_menu_item`'s existing `"tag:<name>"` handling applies the pick
        -- the exact same path a right-click's own "Tags" submenu uses, just
        reached from a different door. A real button click resolves (and
        the backend's own widget removes) the Get Info dialog before this
        ever runs, so there is nothing here to dismiss by calling
        `self.actions.dismiss_overlay("message_dialog")`; only a
        *synthetic* `MessageDialogResolved` pushed straight at `step()`,
        skipping that real click, leaves the dialog's own box stacked
        underneath this."""
        self._menu_target = node
        self.actions.show_overlay("context_menu", {"items": self._tag_menu_items(node)}, (2, 2, 0.0, 0.0))

    def _on_menu_item(self, item_id: str) -> None:
        """A `ContextMenuItemActivated` event: a tray-menu item (C13) fires
        through the same event type a right-click context menu's item
        does (see `_tray_menu_items`'s own doc), so those two ids are
        checked first, independent of `self._menu_target`. Otherwise,
        run the matching action on `self._menu_target` (set when the
        context menu was requested).

        `tests/test_window_tray.py`'s tray-activation tests push this
        event directly and pin down that it reaches here correctly --
        whether a real native window's menu click actually enqueues it in
        the first place is a `quadraui` backend concern (its AppKit path
        only forces the `drawRect:` that drains a queued tray-menu
        activation when the app's own window happens to be `keyWindow` at
        click time -- see `quadraui::macos::tray::QuadraMenuTarget`), not
        this app's."""
        if item_id == TRAY_MENU_OPEN_HOME_ID:
            self.actions.open_path(str(Path.home()))
            return
        if item_id == TRAY_MENU_QUIT_ID:
            self._quit_requested = True
            return
        node = self._menu_target
        self._menu_target = None
        if node is None:
            return
        if item_id == "open":
            self._open_with_os(node)
        elif item_id == "reveal":
            self._reveal_in_os(node)
        elif item_id == "get_info":
            self._request_get_info(node)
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
            self._duplicate(node)
        elif item_id == "copy":
            self._copy(node)
        elif item_id == "new_folder":
            self._new_folder()
        elif item_id == "paste":
            self._paste()
        elif item_id == "trash":
            self._request_delete(node)

    def _on_toast_action(self, action_id: str) -> None:
        """An action button on a toast was clicked: `undo` puts the last
        trashed path back where it came from."""
        if action_id != "undo":
            return
        node = self._undo_target
        self._undo_target = None
        if node is None:
            self.message = "nothing left to undo"
            return
        self.actions.restore_from_trash(str(node.path))
        # Optimistic, exactly as `_trash` is: the restore itself runs when the
        # pump drains the queue, after this handler returns.
        self._remember(node)
        self.message = f"restored {node.name}"
        # Fire-and-forget (see `send_notification`'s own doc): queued right
        # behind the restore, with nothing here to check it landed.
        self.actions.send_notification(title="Restored from Trash", body=node.name)

    def _trash(self, node: Node) -> None:
        """Move `node` to the trash, drop it from the model and any open tab,
        and put up an undo toast."""
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            self._forget(node)
            return
        self.actions.move_to_trash(str(node.path))
        # Optimistic: the trash itself runs when the pump drains the queue, so
        # the model is updated now and the toast queued behind the removal.
        self._forget(node)
        self.message = ""
        self._undo_target = node if UNDO_SUPPORTED else None
        self._toast_seq += 1
        toast: dict = {
            "id": f"fm:toast:{self._toast_seq}",
            "title": "Moved to Trash — Undo" if UNDO_SUPPORTED else "Moved to Trash",
            "body": node.name,
        }
        if UNDO_SUPPORTED:
            # `ToastButton` has no `"style"` field (an earlier, pre-B3a
            # guess at its shape that serde's default "ignore unknown
            # fields" behavior let through silently) -- `primary` is the
            # real field for "the one accent-styled action on this toast".
            toast["actions"] = [{"id": "undo", "label": "Undo", "primary": True}]
        self.actions.show_overlay("toast", toast)
        # Fire-and-forget (see `send_notification`'s own doc): queued right
        # behind the toast, so a trash completing while this window isn't
        # focused still surfaces through the OS's own notification center.
        self.actions.send_notification(title="Moved to Trash", body=node.name)

    def _forget(self, node: Node) -> None:
        """Drop `node` from the model after it's been trashed: remove it from
        its parent's children, move any tab showing it (or something inside
        it) up to its parent, scrub it from every tab's history, and pull
        the selection off it."""
        parent = node.parent
        if parent is not None and parent.children is not None:
            parent.children = [c for c in parent.children if c is not node]

        def gone(folder: Node) -> bool:
            while folder is not None:
                if folder is node:
                    return True
                folder = folder.parent
            return False

        for i, folder in enumerate(self.open):
            if gone(folder):
                self.open[i] = parent or folder
            self.back[i] = [f for f in self.back[i] if not gone(f)]
            self.forward[i] = [f for f in self.forward[i] if not gone(f)]
        if self.selected_file is node:
            self._set_selected_file(None)
        self._search_results_moved(node.path, None)

    def _remember(self, node: Node) -> None:
        """Put `node` back into the model after a restore, in display order.
        The inverse of `_forget`, minus the tab/cursor state that restoring a
        path says nothing about: an undone delete re-lists the entry, it does
        not reopen the tab it closed."""
        parent = node.parent
        if parent is None or parent.children is None:
            return
        if node not in parent.children:
            parent.children = sorted([*parent.children, node], key=_sort_key)

    def _add_child(self, parent: Node, child: Node) -> None:
        """Insert a freshly created/copied `child` into `parent.children` in
        display order -- `_new_folder`/`_duplicate`/`_paste`'s shared tail.
        Unlike `_remember` (a restore, which has nothing to do if `parent`
        was never loaded), initializes an unset `children` to `[]` rather
        than no-op-ing: `parent` here is always a folder the app just built
        a brand new node for, so dropping it silently would be a bug, not a
        correct no-op."""
        if parent.children is None:
            parent.children = []
        if child not in parent.children:
            parent.children = sorted([*parent.children, child], key=_sort_key)

    def step(self, event: dict) -> None:
        """Push `event` and dispatch it. `QuiApp.step` also drains the
        deferred-action queue the handler may have filled (a confirm dialog, a
        context menu, a toast, an open/reveal/trash, or a `SystemThemeChanged`
        palette switch -- see `_dispatch`'s own doc), exactly as `run_tui`'s/
        `run_native`'s own pump does, so one call leaves the app in the state
        a real session would show."""
        self.app.push_event(event)
        self.app.step()

    # --- hot reload ----------------------------------------------------------
    #
    # Off by default; `quadrafiles --reload` turns it on (see cli.py). The
    # building blocks come from `quadraui.app.hot_reload` (shipped inside the
    # `quadraui` wheel): a `ModuleWatcher` stats the watched modules' source
    # files, a daemon thread posts `HOT_RELOAD_WAKE` through the app's waker
    # when one changes, and the wake event -- dispatched on the run loop's own
    # thread -- does the re-import there. `QuiApp` itself has no
    # `enable_hot_reload` (that lives on the `quadraui.app.App` wrapper), so
    # this class wires the same pieces directly. What survives a reload:
    #
    #   * Everything on `self` -- the lazily built model, open tabs, cursor,
    #     filter/sort state. A reload only swaps `self.__class__` for the
    #     reloaded class of the same name; every attribute already on the
    #     instance stays put, and the trampolines registered in `__init__`
    #     pick the new code up on their next call.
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
        and reload them when their source files change. Default: the module
        this instance's class comes from, which must be an importable module,
        not a `__main__` script.

        With `interval` (seconds) a daemon thread checks the files and wakes
        the event loop on a change, so `run_tui()`/`run_native()` pick an edit
        up with no input; with `interval=None` nothing happens until
        `reload_if_changed()` is called (the shape tests use). Calling this
        again replaces the watch list."""
        self.disable_hot_reload()
        if not modules:
            modules = (sys.modules[type(self).__module__],)
        self._hr_watcher = ModuleWatcher(resolve_modules(modules))
        if interval is not None:
            stop = threading.Event()
            thread = threading.Thread(
                target=self._watch_loop,
                args=(self.waker, interval, stop),
                name="quadrafiles-hot-reload",
                daemon=True,
            )
            self._hr_thread = (stop, thread)
            thread.start()

    def disable_hot_reload(self) -> None:
        """Stop watching (and stop the watcher thread, if any)."""
        if self._hr_thread is not None:
            stop, thread = self._hr_thread
            stop.set()
            thread.join(timeout=2.0)
            self._hr_thread = None
        self._hr_watcher = None

    def _watch_loop(self, waker, interval: float, stop: threading.Event) -> None:
        """Post a `HOT_RELOAD_WAKE` on every tick a change sits undrained. A
        wake already in flight covers edits landing before the pump drains it
        (the reload reads the file as it then is), and once a wake does get
        dispatched `reload()` re-snapshots the watcher -- even when the
        re-import fails -- so an unchanged file goes quiet and the posts stop.

        Posting per tick instead of once per distinct change is the safety
        half: a backend that drops or coalesces a wake (observed live on the
        macOS native loop, where an idle window never dispatched one) left
        the single posted wake consumed, `changed()` permanently True, and
        the watch dead for the rest of the session -- the reload that
        re-arms the watcher never ran, so no further wake was ever posted.
        Repeated posts make the next tick heal that; each extra wake is
        cheap, since `reload_if_changed` no-ops once the watcher re-arms."""
        while not stop.wait(interval):
            watcher = self._hr_watcher
            if watcher is None or not watcher.changed():
                continue
            waker.post(HOT_RELOAD_WAKE)

    def reload_if_changed(self) -> bool:
        """`reload()` when a watched source file changed since the last check,
        else `False`. Needs `enable_hot_reload()` first."""
        if self._hr_watcher is None:
            raise RuntimeError("enable_hot_reload() has not been called")
        if not self._hr_watcher.changed():
            return False
        return self.reload()

    def reload(self) -> bool:
        """Re-import every watched module now and point this instance at the
        new code. On a broken edit the previous code stays in place, the
        exception lands on `reload_error`, and this returns `False`. `True`
        means the re-import and the class swap succeeded -- a render that
        raises with the new code is rolled back in `_render_frame` instead, so
        read `reload_error` after the next frame, not this return value, to
        know a reload stuck."""
        watcher = self._hr_watcher
        if watcher is None:
            raise RuntimeError("enable_hot_reload() has not been called")
        modules = watcher.modules
        watcher.snapshot()
        try:
            saved = reload_modules(modules)
        except Exception as exc:  # a broken edit must not take the app down
            self.reload_error = exc
            return False
        reloaded = {m.__name__: m for m in modules}
        rebound: dict = {}

        def rollback() -> None:
            restore_modules(saved)
            for instance, cls in rebound.values():
                instance.__class__ = cls

        try:
            # The one swap: `rebind_callable` points `self.__class__` at the
            # reloaded class of the same qualified name (recording the old one
            # for `rollback`); the trampolines take it from there. The
            # re-resolved bound method it returns is never registered -- the
            # trampolines already re-resolve per call.
            rebind_callable(self._render, reloaded, rebound)
        except Exception as exc:
            rollback()
            self.reload_error = exc
            return False
        self._hr_rollback = rollback
        self.reload_error = None
        self.reload_count += 1
        return True

    def _render_frame(self) -> dict:
        """The render entry the engine's trampoline calls: `_render` plus the
        hot-reload safety net. The first frame after a reload runs with a
        rollback armed; if the new code raises there, the previous module
        namespaces and class go back, `reload_error` records why, and that
        frame renders with the last good code."""
        rollback, self._hr_rollback = self._hr_rollback, None
        if rollback is None:
            return self._render()
        try:
            return self._render()
        except Exception as exc:
            rollback()
            self.reload_error = exc
            self.reload_count -= 1
            return self._render()

    # --- filesystem watch ------------------------------------------------------
    #
    # Off by default; wired on for a real `--tui`/`--native` session (see
    # cli.py), not here, so a bare `FileManager()` in a script or test never
    # gets a background thread it didn't ask for. Same shape as hot reload,
    # just watching the active tab's own folder instead of a module's source
    # file: a daemon thread stats that folder's listing (`_folder_signature`)
    # on an interval, posts `FS_WATCH_WAKE` through the waker on a change,
    # and the wake -- dispatched on the run loop's own thread, like every
    # other event -- re-runs the same `ensure_loaded`/`_report_load_error`
    # work `r` (`_refresh`) already does. Dependency-free on purpose: polling
    # one folder's `stat()`s is cheap enough that a real OS-level watcher
    # (inotify/FSEvents/ReadDirectoryChangesW, e.g. the `watchdog` package)
    # isn't worth this app's first runtime dependency beyond `quadraui`
    # itself for a first pass -- revisit if the interval ever needs to drop
    # low enough for that tradeoff to flip.
    #
    # Scope matches `_refresh()`'s own: only the active tab's folder, not
    # every open tab or every loaded-but-not-shown `Node`. Switching tabs or
    # drilling into a subfolder moves the watch there on the very next tick
    # (`_fs_watch_loop` re-reads `self.cursor.path` each time, not a path
    # captured once at `enable_fs_watch` time). `_FolderSnapshot` keeps one
    # baseline per path rather than just the most recent one, so landing on
    # a folder this session hasn't watched before (a plain navigation) takes
    # a silent first baseline instead of reading as "changed" -- a
    # navigation must not itself trigger `_refresh()`, which would stomp the
    # selection `_go_up`/`_navigate(select=...)` just set (see
    # `tests/test_navigation.py`). A folder watched before and revisited
    # still compares against its own last-known listing, so an edit made
    # while a different tab was active is caught the moment this one
    # becomes active again.

    def enable_fs_watch(self, interval: float | None = 1.0) -> None:
        """Watch the active tab's own folder for changes made outside this
        app (Finder, another terminal, `rm`/`mv`, ...) and refresh it the
        same way `r` already does. With `interval` (seconds) a daemon
        thread checks the folder and wakes the event loop on a change, so a
        running `run_tui()`/`run_native()` session picks an external edit up
        with no input; with `interval=None` nothing happens until
        `fs_watch_if_changed()` is called (the shape tests use). Calling
        this again restarts the watch."""
        self.disable_fs_watch()
        self._fw_watcher = _FolderSnapshot()
        self._fw_watcher.snapshot(self.cursor.path)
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

    def _fs_watch_loop(self, waker, interval: float, stop: threading.Event) -> None:
        """Post `FS_WATCH_WAKE` on every tick the active folder's listing
        differs from the last-seen baseline. Reads `self._fw_watcher`/
        `self.cursor.path` fresh each tick rather than anything captured at
        `enable_fs_watch` time, the same "always reflects whatever the
        handler currently has" story `FileManager._watch_loop` follows for
        hot reload -- a tab switch or drill-down mid-session moves the watch
        with no extra wiring. Posting per tick instead of once per distinct
        change is the same safety net `_watch_loop`'s own doc describes: a
        wake a backend drops or coalesces still gets a fresh one next tick,
        since `changed()` stays `True` until something actually re-arms the
        baseline (`fs_watch_if_changed`). `self.cursor` reads `self.open`/
        `self.active_tab`, both mutated on the run loop's own thread (e.g.
        `_close_tab`); the tiny window between the two mutations could raise
        `IndexError` here, which would otherwise kill this daemon thread for
        the rest of the session, so a tick that hits any transient error
        just waits for the next one instead of propagating."""
        while not stop.wait(interval):
            watcher = self._fw_watcher
            if watcher is None:
                continue
            try:
                if _search_of(self.cursor) is not None:
                    continue  # a search tab's listing isn't a folder to watch
                changed = watcher.changed(self.cursor.path)
            except Exception:
                continue
            if changed:
                waker.post(FS_WATCH_WAKE)

    def fs_watch_if_changed(self) -> bool:
        """Refresh the active folder when the watcher noticed a change since
        the last check, else `False`. Needs `enable_fs_watch()` first."""
        if self._fw_watcher is None:
            raise RuntimeError("enable_fs_watch() has not been called")
        if _search_of(self.cursor) is not None:
            return False
        path = self.cursor.path
        if not self._fw_watcher.changed(path):
            return False
        self._fw_watcher.snapshot(path)
        self._refresh()
        return True

    # --- render + handle -----------------------------------------------------

    def _folder_label(self, node: Node) -> str:
        """Display name for a folder: its own name, or for a filesystem root
        the sidebar's name for it ("Macintosh HD") when there is one. A
        search tab is named for its query, the way Finder titles one."""
        search = _search_of(node)
        if search is not None:
            return f"Search: {search.query}"
        if node.parent is None:
            for section in self.sections:
                for place in section.places:
                    if place.path == node.path:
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

    def _search_field_segment(self, folder: Node) -> dict:
        """Finder's always-visible toolbar search field, at the right end of
        every tab's address bar (#56). A clickable status-bar segment rather
        than a `text_input`: quadraui's text input is always bordered, three
        rows tall even on the TUI, which a one-row bar can't hold. Shows the
        live query with a caret while the field has the keyboard, the
        search's own query on a search tab, else a placeholder."""
        search = _search_of(folder)
        if self.edit_mode == "search":
            return self._segment(f" ⌕ {self.edit_text}▏ ", accent=True, bold=True)
        if search is not None:
            return self._segment(f" ⌕ {search.query} ", accent=True, action_id=SEARCH_FIELD_ACTION)
        return self._segment(" ⌕ Search ", action_id=SEARCH_FIELD_ACTION)

    def _address_leaf(self, index: int, folder: Node) -> dict:
        """One tab's address bar: the folder's path as clickable breadcrumbs
        (Explorer's address bar / Finder's path bar). A `status_bar` because
        its segments are the one clickable-text-run primitive there is
        (a real breadcrumbs primitive: JDonaghy/quadraui#2452) --
        each crumb's `action_id` comes back as a `SegmentClicked`. Only the
        active tab's crumbs are live; the others aren't on screen. A search
        tab shows its scope toggle here instead (#56): Finder's own
        "Search: This Mac | <folder>" bar, each scope a clickable segment."""
        search = _search_of(folder)
        if search is not None:
            scopes = [(SEARCH_SCOPE_FOLDER, f'"{self._folder_label(search.root)}"')]
            if getattr(self, "_spotlight", None) is not None:
                scopes.insert(0, (SEARCH_SCOPE_MAC, "This Mac"))
            segments = [self._segment(" Search: ")]
            for n, (scope, label) in enumerate(scopes):
                if n:
                    segments.append(self._segment("|"))
                active = scope == search.scope
                segments.append(
                    self._segment(
                        f" {label} ",
                        accent=active,
                        bold=active,
                        action_id=None if active else f"{SEARCH_SCOPE_ACTION_PREFIX}{scope}",
                    )
                )
            return {
                "id": f"fm:addr:{index}",
                "status_bar": {
                    "id": f"fm:addr:{index}",
                    "left_segments": segments,
                    "right_segments": [self._search_field_segment(folder)],
                },
            }
        chain: list[Node] = []
        node: Node | None = folder
        while node is not None:
            chain.append(node)
            node = node.parent
        chain.reverse()
        segments = []
        for depth, crumb in enumerate(chain):
            if depth:
                segments.append(self._segment("›"))
            last = depth == len(chain) - 1
            segments.append(
                self._segment(
                    f" {self._folder_label(crumb)} ",
                    bold=last,
                    action_id=None if last else f"{CRUMB_ACTION_PREFIX}{depth}",
                )
            )
        return {
            "id": f"fm:addr:{index}",
            "status_bar": {
                "id": f"fm:addr:{index}",
                "left_segments": segments,
                "right_segments": [self._search_field_segment(folder)],
            },
        }

    def _details_pane(self) -> dict:
        """The body split's second pane: a one-row `tab_bar` (one tab per
        browsing location) over the active tab's address bar, over its
        folder's data_table -- each bar held to one chrome row by
        `first_min`. A raw `tab_bar` leaf rather than the `tabs` layout node,
        whose TUI strip reserves two blank rows under the tab labels
        (JDonaghy/quadraui#2446); only
        the active tab's content exists, which is all either one paints."""

        def _grid(i: int, folder: Node) -> dict:
            children = self._visible_children(folder)
            is_active = i == self.active_tab
            # Suppress both the selection and the focus feedback while the
            # filter/rename edit box owns the keyboard. Otherwise painting
            # `selected_idx` lets the pinned upstream's `data_table_key_event`
            # resolve a plain Enter to `RowActivated` even though the engine's
            # own focus is still on the table from the click that selected
            # this row, hijacking the Enter that should commit the edit box
            # (see `_dispatch`'s `edit_mode` branch) instead of opening the
            # file. Real mouse clicks still reach `RowSelected`/
            # `RowDoubleClicked` regardless of this, since those come from
            # `HitDetail::DataTableRow`, not from the painted descriptor.
            selected_idx = (
                children.index(self.selected_file)
                if is_active and self.selected_file in children and not self.edit_mode
                else None
            )
            search = _search_of(folder)
            return details_table(
                folder,
                i,
                children=children,
                sort_col=self.sort_col,
                sort_reverse=self.sort_reverse,
                selected_idx=selected_idx,
                has_focus=is_active and self.table_focus and not self.edit_mode,
                nerd_fonts_enabled=self._nerd_fonts_enabled,
                column_overrides=(
                    self.column_overrides
                    if search is None
                    else [*self.column_overrides, getattr(self, "_where_width", None)]
                ),
                tag_color_for=self._tag_color_for,
                where_for=(
                    None
                    if search is None
                    else (
                        lambda node, root=search.root, label=self._folder_label(search.root): _where_text(
                            node.path, root.path, label
                        )
                    )
                ),
                empty_note=None if search is None else ("(searching…)" if not search.finished else "(no results)"),
            )

        header_rows = self._chrome_line_height / self._line_height
        available = max(3.0, float(self._tree_capacity()))
        i = self.active_tab
        folder = self.cursor
        closable = len(self.open) > 1
        tab_bar = {
            "id": TAB_BAR_ID,
            "tab_bar": {
                "id": TAB_BAR_ID,
                "tabs": [
                    {"label": self._folder_label(f), "is_active": n == i, "is_closable": closable}
                    for n, f in enumerate(self.open)
                ],
                "show_tab_close": closable,
            },
        }
        # Only each bar's own row is pinned (`first_min`); the listing takes
        # whatever is left, so no `second_min` has to guess the band height.
        listing = {
            "split": {
                "id": "fm:addr_split",
                "orientation": "vertical",  # address bar over the listing
                "ratio": header_rows / available,
                "first_min": header_rows,
                "second_min": 1.0,
                "first": self._address_leaf(i, folder),
                "second": (
                    unreadable_leaf(folder, f"fm:grid:{i}")
                    if folder.load_error
                    else {"id": f"fm:grid:{i}", "data_table": _grid(i, folder)}
                ),
            }
        }
        return {
            "split": {
                "id": "fm:tab_split",
                "orientation": "vertical",  # tab strip over the active tab
                "ratio": header_rows / available,
                "first_min": header_rows,
                "second_min": 1.0,
                "first": tab_bar,
                "second": listing,
            }
        }

    def _preview_column_width_cells(self) -> float:
        """Cell width of the preview column (header + content): the
        viewport's share left after the tree pane (`ratio`) and the
        details pane (`preview_ratio` of what's left) are taken out --
        the complementary fraction to `_hover_anchor_and_payload`'s own
        details-pane width. Also deducts `fm:split`'s right-edge `padding`
        (this pane is the rightmost thing on screen, so only the right edge
        touches it) and `fm:detail_split`'s own `gap` (between it and the
        details pane next to it), both quantised the same way
        `_hover_anchor_and_payload`'s own insets are -- left out, this would
        over-count by those two cells and budget a header name a few
        characters longer than the column can actually paint. Still
        doesn't account for the two splits' own divider columns, same as
        before this pane got any padding/gap."""
        right_padding = _quantise_cols(_PANE_PADDING_PX, self._char_width)
        detail_gap = _quantise_cols(_PANE_GAP_PX, self._char_width)
        return max(
            1.0,
            (1.0 - self.ratio) * (1.0 - self.preview_ratio) * self._viewport_width
            - right_padding
            - detail_gap,
        )

    def _preview_header_name_max_chars(self, size_text: str) -> int:
        """How many characters the header's name segment gets before
        `_ellipsize` has to cut it: the preview column's own cell width,
        less the size segment sitting next to it (never priority-dropped,
        so it must always fit too) and `_PREVIEW_HEADER_RESERVED_CELLS`
        for the close control and the left/right min gap -- capped at
        `_PREVIEW_NAME_MAX_CHARS` so a very wide window doesn't paint an
        absurdly long name."""
        column_width = int(self._preview_column_width_cells())
        size_cells = len(size_text) + 2 if size_text else 0  # padded " <size> "
        name_padding = 2  # padded " <name> "
        budget = column_width - size_cells - _PREVIEW_HEADER_RESERVED_CELLS - name_padding
        return max(4, min(_PREVIEW_NAME_MAX_CHARS, budget))

    def _preview_header_leaf(self) -> dict:
        """The preview column's one-line header: the file name and its size
        as left segments (left segments are never priority-dropped, so the
        size always survives), the modified time and a close (×) control
        as right segments ordered least-important first (so a narrow
        column drops the timestamp, never the close control) -- see the
        preview-header section's own doc for why a `status_bar` fits this
        and how the close control actually fires."""
        name, size, mtime = _preview_header_parts(self.selected_file)
        name = _ellipsize(name, self._preview_header_name_max_chars(size))
        left_segments = [self._segment(f" {name} ", bold=True)]
        if size:
            left_segments.append(self._segment(f" {size} "))
        right_segments = []
        if mtime:
            right_segments.append(self._segment(f" {mtime} "))
        right_segments.append(self._segment(" × ", action_id=PREVIEW_HEADER_CLOSE_ACTION))
        return {
            "id": "fm:preview_header",
            "status_bar": {
                "id": "fm:preview_header",
                "left_segments": left_segments,
                "right_segments": right_segments,
            },
        }

    def _preview_pane(self) -> dict:
        """The detail split's second pane: a vertical split stacking the
        one-line header over the preview's own content, sized so the
        header always gets exactly one *chrome* row (`chrome_line_height`
        -- VS Code's own 22px status/row pitch on a real pixel backend,
        one TUI cell either way, not a hard `1.0`-row assumption) and the
        content gets the rest of the shared row band (`_tree_capacity`) --
        the same `first_min`/`second_min` floor-at-a-line-count trick
        `_render`'s outer split already uses for its own status bar, just
        with the fixed pane on top instead of the bottom. No `padding`/
        `gap` key here, unlike `fm:split`/`fm:detail_split`: a nonzero
        `gap` (even `x`-only `padding`) would shift either the preview's
        first content row into the details-row hover tooltip's own
        auto-grown box on a long enough path, or narrow the header enough
        to truncate the name/size segments
        `_preview_header_name_max_chars`/`_preview_column_width_cells`
        budget for -- both outside this split's own row math.

        `total_rows` is the band `_tree_capacity` measures; `available` is
        one row less than that, since this split (like the outer one) gets
        its own divider row free, on top of whatever its two panes get --
        `ratio` has to target that reduced space, not `total_rows` itself,
        or the header would end up taller than intended. `second_min`
        matches `_preview_content_capacity`'s own `- 2` on the TUI, where
        `header_rows` is exactly `1.0`; on a real pixel backend the two can
        differ by a fraction of a row, since `header_rows` there is
        `chrome_line_height / line_height` rather than a flat `1`."""
        total_rows = max(3.0, float(self._tree_capacity()))
        header_rows = self._chrome_line_height / self._line_height
        available = total_rows - 1.0
        return {
            "split": {
                "id": "fm:preview_header_split",
                "orientation": "vertical",  # header stacked over content
                "ratio": header_rows / available,
                "first_min": header_rows,
                "second_min": available - header_rows,
                "first": self._preview_header_leaf(),
                "second": self._preview_leaf,
            },
        }

    def _segment(
        self,
        text: str,
        *,
        accent: bool = False,
        bold: bool = False,
        action_id: str | None = None,
    ) -> dict:
        """One `StatusBarSegment`: styled text with the colors
        `_apply_system_theme`/`_dispatch`'s `SystemThemeChanged` branch most
        recently picked for the current OS light/dark preference (see
        `_STATUS_DARK_FG`'s own doc for why this needs its own
        instance-level colors rather than theme-driven `StyledText`).
        `action_id`, left unset everywhere but the preview header's close
        control, makes the segment clickable -- a click raises a
        `StatusBar`/`SegmentClicked` event carrying it back (see the
        preview-header section's own doc)."""
        segment = {
            "text": text,
            "fg": self._status_accent if accent else self._status_fg,
            "bg": self._status_bg,
            "bold": bold,
        }
        if action_id is not None:
            segment["action_id"] = action_id
        return segment

    def _status_leaf(self) -> dict:
        """The outer split's bottom pane: a live status bar showing the current
        folder, its item count, the open-tab summary, and any transient hint."""
        node = self.cursor
        search = _search_of(node)
        if search is not None:
            count_text = self._search_status(search)
        elif node.children is None:
            count_text = "unopened"
        else:
            count_text = f"{len(node.children)} items"
        left = [
            self._segment(f" {self._folder_label(node)} ", accent=True, bold=True),
            self._segment(f" {count_text} "),
        ]
        if self.message:
            left.append(self._segment(f" {self.message} "))
        if self.reload_error is not None:
            exc = self.reload_error
            left.append(self._segment(f" reload failed: {type(exc).__name__} ", accent=True, bold=True))
        if self.reload_count:  # hot reload: live proof each save took, state intact
            left.append(self._segment(f" reloads: {self.reload_count} "))
        if self.filter_text:
            left.append(self._segment(f' filter: "{self.filter_text}" '))
        right = [self._segment(f" tab {self.active_tab + 1}/{len(self.open)} ")]
        right.append(self._segment(f" {int(round(self.ratio * 100))}% "))
        return {
            "id": "fm:status",
            "status_bar": {
                "id": "fm:status",
                "left_segments": left,
                "right_segments": right,
            },
        }

    def _edit_leaf(self) -> dict:
        """The outer split's bottom pane while the filter/rename box is
        open: a live text_input showing its label and buffer, swapped in
        for the status bar."""
        label = "Filter" if self.edit_mode == "filter" else "Rename"
        text = f"{label}: {self.edit_text}"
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

    def _render(self) -> dict:
        """Per-frame: rebuild the whole frame from state. A menu bar (View >
        Hide/Show Sidebar, Hide/Show Preview) sits above everything else,
        pinned to its own 1-line `first_min` the same way the now-removed
        toolbar was. Below it, an outer vertical split stacks the body over
        a one-line status bar; the body is the resizable sidebar/
        (details|preview) split -- unless `sidebar_visible` is off, in
        which case the sidebar is dropped and the details/preview pane
        fills the whole body on its own, giving its width back without
        disturbing `ratio` (restored, unchanged, the next time the sidebar
        is shown again). The details and preview panes are themselves a
        nested resizable split, so the frame is menu bar | sidebar |
        details | preview | status bar overall -- unless `preview_visible`
        is off, in which case the preview (header and content both) is
        dropped the same `ratio`-preserving way. Reads only."""
        rows, entries = self._sidebar()
        selected_index = self._sidebar_selected_index(entries)
        selected_path = None if selected_index is None else rows[selected_index]["path"]
        if selected_index is not None and self.sidebar_visible:
            self._scroll_to_cursor(selected_index, len(rows))
        details_and_preview = (
            {
                "split": {
                    "id": "fm:detail_split",
                    "orientation": "horizontal",  # details beside its preview, vertical divider
                    "ratio": self.preview_ratio,
                    "first": self._details_pane(),
                    "second": self._preview_pane(),
                },
                "gap": _PANE_GAP_PX,
            }
            if self.preview_visible
            else self._details_pane()
        )
        body = (
            {
                "split": {
                    "id": "fm:split",
                    "orientation": "horizontal",  # panes side by side, vertical divider
                    "ratio": self.ratio,
                    "first": sidebar_leaf(
                        rows,
                        selected_path=selected_path,
                        scroll_offset=self.scroll,
                        has_focus=not self.table_focus,
                    ),
                    "second": details_and_preview,
                },
                "padding": _PANE_PADDING_PX,
                "gap": _PANE_GAP_PX,
            }
            if self.sidebar_visible
            # No sidebar to pad *from* -- but `details_and_preview` is
            # always itself a `split` (never a bare leaf), so it still
            # takes the same outer inset `fm:split` gave the whole body,
            # on top of whatever `gap` it may already carry for its own
            # detail/preview divider.
            else {**details_and_preview, "padding": _PANE_PADDING_PX}
        )
        # Pin the status bar to the bottom line: `ratio` derives from the known
        # height so the bottom pane is ~one chrome-sized line (`chrome_line_height`
        # -- VS Code's own 22px status-bar pitch on a real pixel backend, one TUI
        # cell either way, not a hard `1.0`-row assumption), and `second_min`
        # floors it there if the real terminal is a different size. Drags on this
        # outer divider are ignored by the handler (it keys on the body split's
        # id). The filter/rename text_input needs 3 rows (every backend borders
        # it, even TUI), so the bottom pane grows to 3 while `edit_mode` is set --
        # but never past what the chrome's own 3.0 `first_min` leaves available,
        # so the two mins can never sum past the viewport on a tiny terminal
        # (e.g. `h == 4` would otherwise ask for 3.0 + 3.0 of 4.0 rows). `h` here
        # is the height left for everything *below* the menu bar -- the outer-
        # outer split below already took that row off the top.
        menu_rows = self._chrome_line_height / self._line_height
        h = max(self.height - menu_rows, 2.0)
        first_min = 3.0
        available_for_bottom = max(1.0, h - first_min)
        status_rows = self._chrome_line_height / self._line_height
        boxed = self.edit_mode in ("filter", "rename")  # Find types into the address bar's own field
        bottom_rows = min(3.0, available_for_bottom) if boxed else min(status_rows, available_for_bottom)
        outer = {
            "split": {
                "id": "fm:outer",
                "orientation": "vertical",  # body stacked over the status bar
                "ratio": (h - bottom_rows) / h,
                "first_min": first_min,
                "second_min": bottom_rows,
                "first": body,
                "second": self._edit_leaf() if boxed else self._status_leaf(),
            }
        }
        h_total = max(self.height, 2.0)
        return {
            "split": {
                "id": "fm:menubar_split",
                "orientation": "vertical",  # menu bar over everything else
                "ratio": menu_rows / h_total,  # `first` (the menu bar) is the *small* pane here
                "first_min": menu_rows,
                "first": _menu_bar(
                    sidebar_visible=self.sidebar_visible,
                    preview_visible=self.preview_visible,
                    has_clipboard=self._clipboard is not None,
                ),
                "second": outer,
            }
        }

    def _handle(self, event) -> None:
        """Per-event entry point: a hot-reload or filesystem-watch wake from
        one of the watcher threads runs its own reaction first (on the
        dispatch thread, as it must be), then `_prime_native_chrome` (C13)
        on the very first dispatch of a run that opted into it, then
        `_dispatch` does the real work, then this syncs the window title
        against wherever the cursor landed -- after every event, not just a
        navigation one, so it still catches a `TabClosed`/`_forget` pulling
        the cursor back onto a different node with no dedicated "move" call
        of its own."""
        if isinstance(event, dict) and event.get("User") == HOT_RELOAD_WAKE:
            if self._hr_watcher is not None:
                self.reload_if_changed()
            return
        if isinstance(event, dict) and event.get("User") == SEARCH_WAKE:
            self._drain_searches()
            return
        if isinstance(event, dict) and event.get("User") == FS_WATCH_WAKE:
            if self._fw_watcher is not None:
                self.fs_watch_if_changed()
            return
        self._prime_native_chrome()
        self._dispatch(event)
        self._sync_window_title()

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
            self.actions.set_theme(_theme_overrides(dark))
            self._status_fg, self._status_bg, self._status_accent = _status_colors(dark)
            return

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
            # `table_focus` so arrows follow the focus ring.
            focused = event["FocusChanged"]
            if focused == "fm:tree":
                self.table_focus = False
            elif isinstance(focused, str) and focused.startswith("fm:grid:"):
                self.table_focus = True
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
            # hit kind `widget_body` on the grid's own `fm:grid:<tab>` -- the
            # same "nothing selected" context menu Menu/Shift+F10 show.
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
                and mouse["widget"].startswith("fm:grid:")
                and hit.get("kind") == "widget_body"
            ):
                self._request_context_menu(None)
                return

        if self.edit_mode is not None and self._handle_edit_key(event):
            return

        # `edit_mode is not None` here means `_handle_edit_key` returned
        # False just above -- an event that isn't a key at all, not an
        # accelerator the filter/rename box is meant to swallow. Every
        # accelerator registered in `ACCELERATORS` maps onto an action the
        # edit box already suppresses from its equivalent plain key (see
        # that list's own doc), so this drops it the same way instead of
        # firing while the box has focus.
        if "Accelerator" in event:
            if self.edit_mode is None:
                self._on_accelerator(event["Accelerator"][0])
            return

        if "MessageDialogResolved" in event:
            self._on_dialog_resolved(event["MessageDialogResolved"])
            return
        if "ContextMenuItemActivated" in event:
            self._on_menu_item(event["ContextMenuItemActivated"])
            return
        if "MenuActivated" in event:
            self._on_menu_activated(event["MenuActivated"])
            return
        if "ToastActionClicked" in event:
            self._on_toast_action(event["ToastActionClicked"])
            return

        key = _event_key(event)
        if key is not None:
            self._on_key(key)
            return

        if "DataTable" in event:
            activation = event["DataTable"][1]
            if "RowSelected" in activation:
                self._select_detail(activation["RowSelected"]["idx"])
            elif "RowDoubleClicked" in activation:
                self._activate_detail(activation["RowDoubleClicked"]["idx"])
            elif "RowActivated" in activation:
                self._activate_detail(activation["RowActivated"]["idx"])
            elif "HeaderClicked" in activation:
                self._on_header_clicked(activation["HeaderClicked"]["col"])
            elif "ColumnResized" in activation:
                self._on_column_resized(**activation["ColumnResized"])
            elif "ContextMenuRequested" in activation:
                self._on_row_context_menu_requested(activation["ContextMenuRequested"]["idx"])
        elif "Tree" in event:
            activation = event["Tree"][1]
            if "RowClicked" in activation:
                self._on_row_click(activation["RowClicked"]["path"])
            elif "RowToggleExpand" in activation:
                self._on_row_toggle_expand(activation["RowToggleExpand"]["path"])
            elif "SelectionChanged" in activation:
                self._on_sidebar_selection_changed(activation["SelectionChanged"]["path"])
            elif "RowActivated" in activation:
                # Enter while the tree has engine focus: `TreeNavCore`
                # resolves it into this rather than a plain `KeyPressed`
                # (`_on_sidebar_selection_changed`'s own doc on that
                # rewrite). There's nothing left to open that the already-
                # shown place isn't already showing, same as the plain-key
                # path's own `_on_sidebar_enter` -- just hand key focus to
                # the list.
                self._on_sidebar_enter()
        elif "TabBar" in event:
            activation = event["TabBar"][1]
            if "TabActivated" in activation:
                index = activation["TabActivated"]["index"]
                if index != self.active_tab and 0 <= index < len(self.open):
                    self.active_tab = index
                    self._set_selected_file(None)
            elif "TabClosed" in activation:
                self._close_tab(activation["TabClosed"]["index"])
        elif "StatusBar" in event:
            activation = event["StatusBar"][1]
            if "SegmentClicked" in activation:
                clicked_id = activation["SegmentClicked"]["id"]
                if clicked_id == PREVIEW_HEADER_CLOSE_ACTION:
                    self.preview_visible = False
                elif clicked_id == SEARCH_FIELD_ACTION:
                    if self.edit_mode is None:
                        self._start_search()
                elif clicked_id.startswith(SEARCH_SCOPE_ACTION_PREFIX):
                    self._set_search_scope(clicked_id[len(SEARCH_SCOPE_ACTION_PREFIX):])
                elif clicked_id.startswith(CRUMB_ACTION_PREFIX):
                    self._on_crumb(int(clicked_id[len(CRUMB_ACTION_PREFIX):]))
        elif "SplitDividerDragged" in event:
            drag = event["SplitDividerDragged"]
            # Only the two body splits are user-resizable; the outer
            # chrome/status split is fixed, so ignore drags that aren't one
            # of theirs.
            tree = drag.get("tree")
            if tree == "fm:split":
                self.ratio = drag["new_ratio"]
            elif tree == "fm:detail_split":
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

    def _on_key(self, name: str) -> None:
        self.message = ""
        if name in ("Down", "Up", "Right", "Left"):
            # Arrows act on whichever pane has key focus (`table_focus` is
            # this app's single source of truth for that). The engine
            # rewrites Up/Down into `RowSelected` (and Enter into
            # `RowActivated`) only after a real mouse `MouseDown` on the
            # table, so a keyboard session delivers all four here.
            if self.table_focus:
                self._on_grid_arrow(name)
            elif name == "Down":
                self._move(1)
            elif name == "Up":
                self._move(-1)
            elif name == "Right":
                self.table_focus = True
        elif name in ("Tab", "BackTab"):
            # Only reached where the engine doesn't cycle focus itself (it
            # normally consumes Tab and sends `FocusChanged` instead). A
            # hidden sidebar has no row of its own to hand focus to, so
            # there's nothing to toggle onto -- stays on the list.
            if self.sidebar_visible:
                self.table_focus = not self.table_focus
        elif name in ("Enter", "o"):
            self._open_table_selection_or_cursor()
        elif name in ("Backspace", "["):
            self._go_back()
        elif name == "]":
            self._go_forward()
        elif name == "t":
            self._open()
        elif name == "w":
            self._close_tab(self.active_tab)
        elif name == "r":
            self._refresh()
        elif name == "Delete":
            self._request_delete(self._delete_candidate())
        elif name == "Menu":
            self._request_context_menu(self._delete_candidate())
        elif name == "/":
            self._start_filter()
        elif name == "F2":
            self._start_rename(self._delete_candidate())
        elif name == "p":
            self._toggle_preview()

    def _on_accelerator(self, accel_id: str) -> None:
        """A registered global accelerator (C15, `ACCELERATORS`) fired --
        the same actions `_on_key` runs for the equivalent plain key,
        reached here instead because the chord (`ctrl+f`/`cmd+f`) or the
        OS-level binding (`F2`/`Delete`) arrives as its own `Accelerator`
        event rather than a plain `KeyPressed` once registered.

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
        if accel_id == "fm:accel:rename":
            self._start_rename(self._delete_candidate())
        elif accel_id == "fm:accel:delete":
            self._request_delete(self._delete_candidate())
        elif accel_id in ("fm:accel:search", "fm:accel:search_cmd"):
            self._start_search()
        elif accel_id in ("fm:accel:new_folder", "fm:accel:new_folder_cmd"):
            self._new_folder()
        elif accel_id == "fm:accel:duplicate":
            self._duplicate(self._delete_candidate())
        elif accel_id in ("fm:accel:copy", "fm:accel:copy_cmd"):
            self._copy(self._delete_candidate())
        elif accel_id in ("fm:accel:paste", "fm:accel:paste_cmd"):
            self._paste()
        elif accel_id in ("fm:accel:get_info", "fm:accel:get_info_cmd"):
            self._request_get_info(self._delete_candidate())
        elif accel_id == "fm:accel:menu":
            self._request_context_menu(self._delete_candidate())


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
    """Wrap the handler so `q`/Escape exits the real run loops, leaving the
    headless demo (which never sees those keys) untouched.

    `run_tui()`/`run_native()` block the Python thread for their whole run,
    dispatching events straight to this handler with no point in between
    where top-level script code -- the only place free to call `QuiApp`,
    per the module doc's reentrant-borrow note -- ever gets control back.
    The file actions do not need such a point: they are queued on the
    deferred-action handle and drained by those loops' own pumps, so the
    confirm dialog, context menu, toast and OS calls appear on a real
    backend exactly as they do headlessly. Only the quit keystroke needs
    this wrapper, since a terminal has no close event to unwind on.

    Skipped entirely while the filter/rename box is open: `q` is then a
    character to type, not a shortcut, and `Escape` cancels the box
    instead of the whole app -- both routed to `inner` just like every
    other key, which already knows how to tell the two states apart.

    Also the only place the tray's `Quit` item (C13) can end a real run
    loop: `_on_menu_item` can't raise `_Quit` itself (it has no idea this
    wrapper exists), so it just sets `fm._quit_requested` and this checks
    that flag right after every dispatch, same as it checks the plain
    keystroke above.

    `fm._handle` is looked up per dispatch, not captured once, so a hot
    reload's `__class__` swap (see `enable_hot_reload`) takes effect here
    without re-wrapping."""

    def handler(event) -> None:
        key = _event_key(event) if isinstance(event, dict) else None
        if fm.edit_mode is None and key in ("q", "Escape"):
            raise _Quit
        fm._handle(event)
        if fm._quit_requested:
            raise _Quit

    fm.app.set_handler(handler)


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
        fm.enable_hot_reload()  # re-import this module on save, keeping state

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
        fm.native_tray = _NATIVE_BACKEND in ("gtk", "macos", "win")
        try:
            fm.app.run_native(title=fm.window_title)
        except _Quit:
            pass
    else:
        _run_headless(fm)  # Python owns the loop; prints the final screen
