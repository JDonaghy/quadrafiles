"""`Model`: the live UI state `FileManager`'s `render`/`_handle` read and
mutate every frame, held as one dataclass instead of ~25 loose attributes.
Framework-free -- no `quadraui` import, so a test can construct one with
`quadraui` not even importable, same promise `fs.py`'s `Node` makes.

`FileManager` keeps a single `self.model` and reads/writes through it
(`self.model.<field>`); properties on `FileManager` named after the old
loose attributes (`self.message`, `self.selected_file`, ...) forward to it,
so `ops.py` and every other call site keep working unchanged -- this issue
only relocates the storage, it does not touch behaviour.

Left out, staying plain `FileManager` attributes: the pending-modal targets
(`_delete_target`, `_menu_target` -- the eventual MVU port turns these into
overlay-callback closures, not model fields) and "infrastructure" state
that isn't part of the render/handle loop's own state -- viewport metrics,
hot-reload, fs-watch, tags, native chrome."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .fs import Node
    from .ops import UndoEntry


# `Model.column_focus_depth`'s own "no pin yet, use whichever column is
# deepest/rightmost" sentinel (#50) -- never an actual column index, just
# large enough that `views.columns.focus_id`'s own clamp always picks the
# real deepest column instead.
_DEEPEST_COLUMN_DEPTH = 1 << 30


@dataclass
class TabState:
    """One tab's own navigable state: the folder it shows, and its own
    Back/Forward history (most recent last). Not `Model`'s actual storage --
    `Model.open`/`back`/`forward` below stay the three parallel, index-
    aligned lists `FileManager` already mutates in place (`back[i].append`,
    `del open[i]`, a new tab's `insert` into all three...) -- this bundles
    one tab's three pieces as a single value for a caller that wants that
    instead (a test, the eventual MVU port)."""

    node: "Node"
    back: list["Node"] = field(default_factory=list)
    forward: list["Node"] = field(default_factory=list)


@dataclass
class Model:
    """Exactly today's `FileManager` state, relocated -- no new fields, no
    redesign. Grouped the way `FileManager.__init__`'s own comments already
    grouped them."""

    # One entry per open tab, each with its own Back/Forward stacks (most
    # recent last). There is always at least one tab. Required (no
    # default): a fresh `Model` always starts from a real start folder.
    open: list["Node"]
    back: list[list["Node"]]
    forward: list[list["Node"]]
    active_tab: int = 0

    # Selection/focus. `selected_file` is the anchor/most-recently-touched
    # row -- what the preview pane and every still-single-target action
    # (Rename, Enter-to-open) read, same as before #48. `selected_files` is
    # the full multi-selection highlight (#48): always `[selected_file]`
    # while nothing's multi-selected (every pre-#48 call site collapses it
    # right back to that through `FileManager._set_selected_file`), or `[]`
    # alongside a `None` `selected_file`. A Shift/Cmd-click range or toggle
    # (`FileManager._set_selection`, from the engine's own `SelectionSet`)
    # is the only thing that ever makes it hold more than one row.
    selected_file: "Node | None" = None
    selected_files: list["Node"] = field(default_factory=list)
    table_focus: bool = True  # whether the active details table (vs the sidebar) has focus

    # Sidebar scroll/collapse.
    scroll: int = 0  # index of the first painted sidebar row
    collapsed_sections: set[str] = field(default_factory=set)  # sidebar section titles folded shut

    # Quick Look (#81): whether the floating preview overlay is up right
    # now. The overlay's own content is never cached the way `Model`'s
    # other "built once, refreshed on change" fields are (`undo_stack`'s
    # sibling fields aside) -- `FileManager._refresh_quick_look` rebuilds
    # and repaints it straight from `selected_file` on demand, so this
    # bool is the only piece of its state that outlives one call. See
    # `FileManager._toggle_quick_look`'s own doc for the one way this can
    # go stale (an Escape/outside-click dismiss the engine never reports
    # back).
    quick_look_open: bool = False

    # Get Info/Properties panel (#209): whether the non-modal panel docked
    # in the preview column is up right now. Unlike `quick_look_open`'s own
    # overlay, this panel's content is never cached the way `preview_leaf`
    # is either -- `views.info.info_pane` rebuilds it straight from
    # whichever node(s) `FileManager._selection_candidates()` reports every
    # frame, so the panel "follows" the selection with no extra bookkeeping
    # beyond this one open/closed bit. Not persisted across a restart
    # (`settings.Settings` has no field for it) -- same "transient, not a
    # layout ratio" story `quick_look_open` already tells.
    info_panel_open: bool = False

    # Layout ratios/visibility -- all four persist across a restart (#83,
    # `settings.Settings`/`FileManager._sync_settings_snapshot`). Sidebar
    # visibility itself isn't a field here: `FileManager.sidebar_visible`
    # is viewport-derived (auto-hide below ~100 columns) until the user
    # actually toggles it, a third "no override yet" state this
    # dataclass's plain `bool` fields can't represent -- see that
    # property's own doc; its own override (`FileManager.
    # _sidebar_override`) is what #83 persists instead
    # (`settings.Settings.sidebar_visible`, the same tri-state). `ratio`
    # (the width *that* pane gets while shown) still belongs here; it's
    # unaffected either way.
    ratio: float = 0.2  # sidebar width fraction
    preview_ratio: float = 0.65  # details-vs-preview width fraction, within the body's second pane
    preview_visible: bool = False  # `p`/header-×/View menu toggle; preview_ratio is kept either way
    # Finder-parity (gallery inspector / toolbar): the gallery's own
    # Information/Tags inspector (on by default, like Finder's), the opt-in
    # bottom Path Bar, and which address-bar style `chrome.address_bar`
    # paints ("finder": back/forward + folder title + toolbar menus;
    # "crumbs": the old breadcrumb path bar).
    gallery_inspector_visible: bool = True
    show_path_bar: bool = False
    address_style: str = "finder"

    # Filter/sort/rename state for the active details table.
    filter_text: str = ""  # live search query; "" narrows nothing
    sort_col: int = 0  # details column last clicked -- a *position*, not a column id: it
    # indexes into whichever column list the active tab's own folder
    # resolves to right now (#205/#206, `views.details._resolved_column_ids`),
    # historically the fixed Name/Size/Modified/Kind order but no longer
    # pinned to it once a column is hidden/reordered. `views.overlays.
    # _sort_by_entries` is what keeps the background context menu's own
    # "Sort By" submenu (and the View menu's copy) pointing at the right
    # position for that same list, not a fixed ordinal.
    sort_reverse: bool = False  # reversed by a second click on the same column
    sort_user_set: bool = False  # True once a header has actually been clicked (#164: lets a
    # virtual listing -- Recents/a tag -- keep its own run order under the
    # default (0, False) sort until then, rather than reading that default
    # as an explicit "sort by Name" the user asked for)
    # All three are app-global (`FileManager._on_header_clicked`'s own
    # doc), so there is only ever one folder's worth of sort to remember
    # at a time -- #83 records it against whichever folder is active when
    # it changes (`settings.FolderView.sort_col`/`sort_reverse`,
    # `FileManager._sync_settings_snapshot`) and restores it from there on
    # arrival at that same folder (`FileManager._apply_folder_view`), not
    # on arrival at any other.
    # Pinned details-column widths, one `{column_id: width}` dict per open
    # tab -- another parallel per-tab list alongside `open`/`back`/
    # `forward`/`view_modes`, kept in lockstep by `_new_tab`/`_close_tab`/
    # `_reorder_tabs`. Keyed by column id (#206), not position: a column
    # absent from the dict leaves it on its Flex share; a number is a
    # width in the viewport's native unit, pinned by a real divider drag
    # (`FileManager._on_column_resized`) on that tab's own table only --
    # keying by id rather than a positional slot means the pin keeps
    # tracking that same column through a later hide/reorder instead of
    # quietly landing on whatever else ends up at that slot. The Where
    # column (search tabs only) is never a key here; it still gets its
    # own single `FileManager._where_width`, same as before #206. A new
    # tab starts from a copy of the tab it was opened from, then diverges.
    tab_column_overrides: list[dict[str, float]] = field(default_factory=lambda: [{}])
    # None | "filter" | "rename" | "search" | "goto": which box is open --
    # the bottom panel for the first three, the address bar's own crumbs
    # swapped for a one-row path field for "goto" (#76's "Go to Folder",
    # `FileManager._start_goto`).
    edit_mode: str | None = None
    edit_text: str = ""  # live buffer for whichever box is open
    rename_target: "Node | None" = None  # node a "rename" edit_mode would commit onto
    edit_error: str | None = None  # "goto"'s own inline error (a missing/non-folder path), or a rename's own (a duplicate/invalid name); unused by "filter"/"search"

    # Type-to-select (#73): the details table's own Finder/Explorer-style
    # "typing a name's first letters jumps to it" buffer -- distinct from
    # `filter_text`/`edit_text` above, which need the filter box open first.
    # `typeahead_buffer` is the accumulated (already-lowercased) prefix a
    # keystroke run has typed so far, reset once `typeahead_time` reads more
    # than `app._TYPEAHEAD_TIMEOUT_S` stale; `typeahead_time` is a
    # `time.monotonic()` reading of the keystroke that last touched it --
    # wall/monotonic rather than a `self.waker.post_after` timer, since
    # nothing has to *fire* on expiry, only the next keystroke needs to know
    # whether the previous one is still "recent" (`app._type_select`'s own
    # doc). Both reset to `""` / `0.0` together; never read independently.
    typeahead_buffer: str = ""
    typeahead_time: float = 0.0

    # Virtualized details-table window (#74): `(key, start, count,
    # focus_idx)` for the slice of the active tab's own (memoized,
    # filtered+sorted) row list last sent to the engine as
    # `DataTable.items_window`, or `None` before the first one's ever been
    # built. `key` is the same cache key `views.details._row_list` memoizes
    # against (folder identity, its children list's identity, sort, filter
    # -- compared with `views.details._row_list_key_matches`, never `==`)
    # -- a mismatch means something that changes what index a row sits at
    # (a reload, a sort/filter change, a tab switch, navigating to a
    # different folder) happened since, so `views.details.grid_leaf` treats
    # a stale `key` as "nothing loaded yet" and starts over from a fresh
    # default window rather than reusing absolute indices that no longer
    # mean the same row. Updated from the engine's own `RowsRequested`
    # (`FileManager._on_rows_requested`) once the table has more rows
    # loaded than this, or scrolled/moved its cursor outside them.
    # `focus_idx` is the selected row's absolute index this window was last
    # built/recentered for (or `None`) -- `views.details._grid_window` only
    # re-centers on the selection when `focus_idx` has *changed* since,
    # never just because it's off-screen, so a `RowsRequested` scroll away
    # from the selection sticks instead of snapping back on the next frame.
    grid_window: tuple[tuple, int, int, int | None] | None = None

    # Copy/Paste clipboard: an in-app buffer, not the OS clipboard. A list
    # since #48 (Copy acts on the full selection, and Paste drops every one
    # of them back in) -- empty, not `None`, means nothing's been copied.
    clipboard: list["Node"] = field(default_factory=list)

    # Whether `clipboard` holds a Cut (move on the next Paste, and clears
    # itself once that Paste lands) rather than a Copy (paste leaves it in
    # place, so one Copy can seed several folders). Meaningless once
    # `clipboard` is empty. A Cut row renders dimmed until it's pasted or
    # the cut is cleared (Escape, or a fresh Copy/Cut over it).
    clipboard_cut: bool = False

    # Undo/Redo (#78): every reversible action (rename, new folder,
    # duplicate, paste, move to trash) pushes one `UndoEntry` onto
    # `undo_stack` -- `ops._OpsMixin._record_undo`'s own doc -- and clears
    # `redo_stack`, same as any ordinary editor's redo history dying the
    # moment a fresh edit lands. `ops._OpsMixin._undo`/`_redo` are the only
    # code that pops either list; the Edit menu's own "Undo <label>"/"Redo
    # <label>" text (`views/chrome.py`) and each one's `enabled` just peek
    # at the top entry without popping it.
    undo_stack: list["UndoEntry"] = field(default_factory=list)
    redo_stack: list["UndoEntry"] = field(default_factory=list)

    # Finder-style view options (global, not per-tab/folder). `show_hidden`
    # gates every `load_children`/search call this app makes (`fs.py`'s own
    # dotfile/Windows-attribute/macOS-flag/Nautilus `.hidden` rules) --
    # toggled by the keymap's Alt-. chord and View > Show Hidden Files
    # (`FileManager._toggle_show_hidden`). `show_extensions` only affects
    # the details table's own Name cell (`views.details.details_table`);
    # off, a name's extension is hidden unless a sibling would otherwise
    # display identically. Both persist across a restart (#83,
    # `settings.Settings.show_hidden`/`show_extensions`,
    # `FileManager._mark_settings_dirty`) -- restored once, at startup,
    # into the `Model(show_hidden=..., show_extensions=...)` constructor
    # call, same as every other field below with its own `settings.py`
    # counterpart.
    show_hidden: bool = False
    show_extensions: bool = True

    # Which layout each open tab paints as (#50, #129, #49, #175): "list"
    # (the sortable details `TreeTable` -- `views.details._list_leaf`,
    # Finder's own "as List", disclosure triangles included), "icons" (a
    # wrapping grid of tiles -- `views.details.icon_grid_table`,
    # Finder's own default "as Icons"), "columns" (Miller columns --
    # `views.columns.columns_pane`) or "gallery" (a large preview over a
    # thumbnail filmstrip -- `views.gallery.gallery_pane`). One entry per
    # open tab -- the third parallel list alongside `open`/`back`/
    # `forward` above, same index convention (`_new_tab` inserts "list"
    # at the new tab's own index; `_close_tab` deletes it the same way)
    # -- unlike `show_hidden`/`show_extensions`, which stay global since
    # the View menu's own Hidden Files/Extensions items aren't per-tab.
    # Switching one tab's mode (the View menu, or Cmd/Ctrl-1..4) never
    # touches any other open tab's. Also one piece of #83's own per-folder
    # "View Options" memory: whichever tab is active when a mode switch
    # fires gets recorded against *that folder's own path*
    # (`settings.FolderView.view_mode`, `FileManager._sync_settings_snapshot`)
    # and restored from there the next time any tab navigates back onto
    # it (`FileManager._apply_folder_view`), not restored onto every
    # other open tab the way `show_hidden`/`show_extensions` are.
    view_modes: list[str] = field(default_factory=lambda: ["list"])

    # Which Miller column (#50) holds real engine focus while `view_mode`
    # is "columns" -- `views.columns.focus_id`'s own depth, index 0 being
    # `fm.cursor`'s own column. `_DEEPEST_COLUMN_DEPTH` means "whichever
    # column is currently deepest/rightmost", the default before any
    # column-specific interaction pins a shallower one:
    # `FileManager._select_column`/`_activate_column` pin it to the column
    # that sent the event, so walking down a column with the keyboard
    # keeps focus there instead of jumping to the new deepest column on
    # every press; `FileManager._navigate` resets it back to this
    # sentinel, since any real navigation invalidates whatever column used
    # to be pinned. Always clamped into range by `views.columns.focus_id`,
    # never read as a raw index anywhere else.
    column_focus_depth: int = _DEEPEST_COLUMN_DEPTH

    # Transient status-bar hint.
    message: str = ""

    # Hover-tooltip state. `hover` is the current pointer target (`None`
    # when nothing is hovered); `hover_gen` is the generation token every
    # armed `post_after` timer carries, so a later hover change can
    # invalidate one still in flight. `tooltip_visible` is `True` only
    # once a "show" timer has actually fired.
    hover: dict | None = None
    hover_pointer: tuple[float, float] | None = None
    hover_gen: int = 0
    tooltip_visible: bool = False
