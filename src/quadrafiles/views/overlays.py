"""Payload builders behind an overlay: a context menu's items (and its
"Tags" submenu, reused standalone for Get Info's own tag picker), a
hover tooltip's text, and the Show Tasks overlay's own job list (#197).

None of these decide *when* to show an overlay -- that is still
`FileManager`'s own job (`_request_context_menu`, `_open_tag_picker`,
`_on_hover_timer`, ...), reaching `self.actions.show_overlay(...)` the
same way it always has; see `app.py`'s module doc on why that call can
only ever go through the deferred `actions` handle, never straight at
`self.app`. These functions are the pure part: given the state, what the
overlay's own payload says. `fm` is a live `FileManager` instance,
duck-typed rather than imported, same convention `ops.py`/`theme.py`/
`native_chrome.py` already use for their own mixins.

A `message_dialog`'s body/buttons (the trash confirm; Get Info's own panel
is no longer a dialog at all, #209) mostly stay in `app.py`: those are
entangled with the handler's own early-return/state-mutation control flow
(`self.message = ...`, `self._delete_target = node`, ...) rather than a
tree `view()` builds every frame, so splitting the payload out from that
control flow would cost more clarity than it would gain.
`conflict_dialog_payload`/`batch_error_dialog_payload` (#198)
are the exception: both are pure functions of a value already built
elsewhere (`ops.ConflictInfo`, a `_BatchItem`'s own name/reason), with no
`self.message`/pending-target state of their own to read, so they fit this
module's own "pure part" rule same as every other builder here -- `app.py`'s
`_show_conflict_dialog`/`_show_error_dialog` still decide *when* to show
one. The toast payload (the trash undo's own) is `ops.py`'s, out of this
module's scope for the same "not a per-frame view() builder" reason."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING

from .. import ops
from ..fmt import human_mtime, human_size
from ..fs import Node, _is_package_path, _list_templates
from ..settings import DEFAULT_HIDDEN_COLUMNS, resolved_hidden_columns
from ..tags import TAG_COLOR_NAMES, _TAG_DOT_GLYPH, _TAG_RGB
from ..tasks import progress_summary
from ..theme import _styled_text

if TYPE_CHECKING:
    from ..ops import ConflictInfo


def tooltip_payload(widget_id: str, node: Node) -> dict:
    """A `Tooltip` descriptor for `node`. A folder's `size_bytes`/`mtime`
    describe the folder itself, not a meaningful "contents" summary, so
    only a file gets the second line."""
    lines = [str(node.path)]
    if not node.is_dir:
        lines.append(f"{human_size(node.size_bytes)} · {human_mtime(node.mtime)}")
    return {"id": widget_id, "text": "\n".join(lines)}


def conflict_dialog_payload(info: "ConflictInfo", *, apply_to_all: bool) -> dict:
    """The compact Replace/Keep Both/Skip/Stop modal #198's own conflict
    dialog shows for a name clash mid copy/move/paste batch (`ops._plan_
    paste_one`/`_plan_move_one`): `info.kind` ("copy"/"move") only changes
    the body's own verb. "Apply to All" is a toggle, not a terminal
    choice -- the dialog reopens with its own checkmark on every click
    (`FileManager._on_conflict_button`'s own "conflict_apply_all" branch)
    rather than resolving anything, since `DialogButton` (quadraui's own
    wire shape) has no checkbox field of its own to carry that state on.

    `r`/`k`/`s`/`a` are TUI mnemonics -- `FileManager._handle` is meant to
    route a raw key to the matching button while this dialog is up (on the
    pinned engine's TUI backend that branch is unreachable today: an open
    `message_dialog` overlay swallows every `KeyPressed` before `on_event`
    ever runs, an upstream quadraui gap, not this app's) -- named in
    the body rather than appended to each button's own `label`: five
    buttons is already this engine's own practical width ceiling for a
    `message_dialog` (its box sizes to the body/title, never to the
    button row, so a `label` long enough to spell out its own mnemonic
    on all four pushes the row past whatever the body left it, with
    nothing here to wrap or shrink it back) -- confirmed empirically
    against a live `message_dialog` overlay, not just reasoned about.
    "Stop" needs no letter of its own since Escape (`is_cancel`) already
    reaches it, same convention every other dialog in this app uses. The
    body itself is deliberately long enough on its own to make the box
    wide enough for all five buttons in the first place."""
    verb = "move" if info.kind == "move" else "copy"
    mark = "✓ " if apply_to_all else ""
    return {
        # Not "Replace" -- that collides with the "Replace" button's own
        # label for anything hunting a widget by its text (`Harness.
        # click_text`, this module's own tests), since a dialog's title
        # paints before its button row in reading order and would always
        # win a plain `locate_all` match otherwise.
        "title": "Name Conflict",
        "body": (
            f'"{info.node.name}" already exists in this location. {verb.capitalize()} it and replace the '
            "existing one, keep both, or skip it? (mnemonics r/k/s/a, apply-to-all)"
        ),
        "buttons": [
            {"id": "conflict_replace", "label": "Replace"},
            {"id": "conflict_keep_both", "label": "Keep Both", "is_default": True},
            {"id": "conflict_skip", "label": "Skip"},
            {"id": "conflict_apply_all", "label": f"{mark}All"},
            {"id": "conflict_stop", "label": "Stop", "is_cancel": True},
        ],
        "severity": "question",
    }


def batch_error_dialog_payload(node_name: str, reason: str) -> dict:
    """Skip/Stop for the rest of a copy/move/duplicate batch (#198) once
    one item hits a genuine `OSError` -- `ops._plan_paste_one`/`_plan_
    move_one`/`_plan_duplicate_one`'s own "... failed: {exc}" `reason`,
    named here alongside `node_name` instead of only ever reaching
    `self.message` as a one-line status (every batch error's own story
    before #198)."""
    return {
        "title": "Couldn't Finish",
        "body": f'"{node_name}": {reason}',
        "buttons": [
            {"id": "batch_error_skip", "label": "Skip", "is_default": True},
            {"id": "batch_error_stop", "label": "Stop", "is_cancel": True},
        ],
        "severity": "error",
    }


def tasks_overlay_items(fm) -> list[dict]:
    """Show Tasks (#197): one `ContextMenuItem` per job still running in
    `fm._task_engine`, each naming the job (`Task.label` -- "Copy",
    "Move", "Duplicate", "Move to Trash") with its own `tasks.
    progress_summary` as a right-aligned `detail`. The whole row is its
    own Cancel -- clicking it fires `"cancel_task:<id>"`
    (`FileManager._on_menu_item` -> `_cancel_task`, which sets `Task.
    cancel`, Child 1's own cancel hook) -- the same "the row itself is
    the action" shape every other context-menu item in this module
    already uses, rather than a second clickable zone a `ContextMenuItem`
    has no field for. `id(task)` stands in for a stable id: a `Task`
    carries none of its own, and this list is rebuilt fresh from
    `TaskEngine.running()` every time the overlay opens, so nothing here
    needs one to survive longer than that."""
    return [
        {
            "id": f"cancel_task:{id(task)}",
            "label": _styled_text(f"Cancel {task.label}"),
            "detail": _styled_text(progress_summary(task)),
        }
        for task in fm._task_engine.running()
    ]


def tag_menu_items(fm, node: Node) -> list[dict]:
    """The tag-color picker's own items (#54): "No Tag" plus one entry
    per `TAG_COLOR_NAMES`, each with a colored-dot `icon` and `checked`
    set on whichever one is `node`'s own current tag. Used both as the
    context menu's "Tags" submenu (`context_menu_items`) and as a
    standalone top-level menu Get Info's own "Tags…" button opens
    (`FileManager._open_tag_picker`) -- either way, picking one fires the
    same `"tag:<name>"` id `FileManager._on_menu_item` applies through
    `_set_tag_color`."""
    current = fm._tag_color_for(node)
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


def open_with_menu_items(fm, node: Node) -> list[dict]:
    """The context menu's "Open With" submenu (#99): one entry per `fm.
    _list_open_with_handlers(node)`'s own OS handler app, `checked` on
    whichever is `is_default` -- that list is already default-first
    (`list_handlers`'s own doc), so this keeps the same order rather than
    re-sorting it. In a `--tui` session with no desktop (`fm._gui_session
    is False`, #92's own flag) a non-empty `$EDITOR` gets its own trailing
    entry too (`ops.OPEN_WITH_EDITOR_ID`), since `ops._OpsMixin._open_in_
    editor` already treats `$EDITOR` as a real handler for a terminal
    session with nothing else to ask. This is the TUI degradation the
    issue's own doc calls out: a desktop host's TUI session still lists
    the real handlers above it; an SSH session with no `xdg-mime`/`gio`
    installed is left with just this one entry.

    No "Other…" entry yet: `choose_handler`, the picker upstream's own
    `list_handlers`/`open_with` doc points "Other…" at, is a *blocking*
    `QuiApp` call with no `QuiAppActions` deferred counterpart (unlike
    those two) -- calling it from this app's own handler hits the same
    "already borrowed" wall every other direct `self.app.qui` call does
    from there (`app.py`'s module doc; confirmed empirically against a
    live `App`, not just reasoned about), so there is nowhere safe in
    this app's own event dispatch to make that call from yet."""
    items = [
        {
            "id": f"open_with:{handler['id']}",
            "label": _styled_text(str(handler["name"])),
            "checked": bool(handler.get("is_default")),
        }
        for handler in fm._list_open_with_handlers(node)
    ]
    if fm._gui_session is False:
        editor = os.environ.get("EDITOR")
        if editor:
            items.append({"id": f"open_with:{ops.OPEN_WITH_EDITOR_ID}", "label": _styled_text(editor)})
    return items


def context_menu_items(fm, node: Node) -> list[dict]:
    """A context menu's items for a single real target `node` -- a right-
    click on a row, or on a row already part of a multi-row selection
    (see `FileManager._rename`/`_duplicate`/.../`_trash`'s own doc on what
    each item does). `background_context_menu_items` is the counterpart
    for a right-click that lands on nothing at all (the listing's own
    empty space) -- `node` there has no real row of its own, so none of
    this module's single-target actions (Open/Reveal/Rename/Duplicate/
    Copy/Tags) apply. Item order keeps "Open" first and "Reveal" right
    after it (or after "Open in New Tab", which only a folder gets), with
    the newer items after them and `ops.DELETE_VERB` still last. "Open in
    Editor" sits right after "Open" too, file rows only --
    `ops._OpsMixin._open_in_editor`'s own "files only" rule, since a
    folder has nothing for `$EDITOR`/`$PAGER` to open. "Open With" (#99) is
    a submenu right after "Open in Editor", file rows only (same reason),
    and only appears at all once `open_with_menu_items` actually has
    something to list -- an empty submenu would be a dead end with nothing
    to click. "Tags" (#54) is a submenu right after "Get Info", same adjacency real Finder's own
    context menu has, and only appears at all while `fm._tags_supported`
    -- hidden on Windows/Linux, same "no equivalent metadata" story
    `_NullTagReader` is for. "Paste" only appears once a copy has
    actually put something in `fm._clipboard`, same as Finder graying it
    out (here: leaving it off) otherwise. "Show Package Contents" (#100)
    takes "Open in New Tab"'s own slot for a macOS-style package -- the
    two are mutually exclusive, since `node.is_dir` already reads
    `False` for one (`fs._entry_is_dir`'s own carve-out); "Make Alias"/
    "Compress" (#100) sit right after Duplicate, Finder's own adjacency
    for both. "Copy as Pathname" (#191) sits right after "Copy", same
    adjacency Finder's own context menu gives the two."""
    items = [{"id": "open", "label": _styled_text("Open")}]
    if node.is_dir:
        items.append({"id": "open_in_new_tab", "label": _styled_text("Open in New Tab")})
    else:
        items.append({"id": "open_in_editor", "label": _styled_text("Open in Editor")})
        open_with_items = open_with_menu_items(fm, node)
        if open_with_items:
            items.append({"id": "open_with", "label": _styled_text("Open With"), "submenu": open_with_items})
        if _is_package_path(node.path) and node.path.is_dir():
            items.append({"id": "show_package_contents", "label": _styled_text("Show Package Contents")})
    items += [
        {"id": "reveal", "label": _styled_text("Reveal")},
        {"id": "get_info", "label": _styled_text("Get Info")},
    ]
    if fm._tags_supported:
        items.append({"id": "tags", "label": _styled_text("Tags"), "submenu": tag_menu_items(fm, node)})
    items += [
        {"id": "rename", "label": _styled_text("Rename")},
        {"id": "duplicate", "label": _styled_text("Duplicate")},
        {"id": "make_alias", "label": _styled_text("Make Alias")},
        {"id": "compress", "label": _styled_text(f'Compress "{node.name}"')},
        {"id": "copy", "label": _styled_text("Copy")},
        {"id": "copy_as_pathname", "label": _styled_text("Copy as Pathname")},
        {"id": "new_folder", "label": _styled_text("New Folder")},
    ]
    if fm._clipboard:
        items.append({"id": "paste", "label": _styled_text("Paste")})
    items.append({"id": "trash", "label": _styled_text(ops.DELETE_VERB)})
    return items


def context_menu_items_many(fm, nodes: list[Node]) -> list[dict]:
    """A context menu's items for a multi-row selection (#48): the narrower
    set of `context_menu_items`'s own actions that still make sense once
    there's more than one row to act on at once -- no Open/Reveal/Rename/
    Tags/Make Alias (each needs exactly one target) and no New Folder/
    Paste (those always act on `fm.cursor`, never on a selection, same as
    the single-row menu already keeps them off `fm._menu_target`).
    "Compress" (#100) bundles every selected row into one shared archive
    (`ops._OpsMixin._compress_many`'s own doc). "Copy as Pathname" (#191)
    keeps the same adjacency right after "Copy" `context_menu_items`
    gives the two. `ops.DELETE_VERB` stays last, same position
    `context_menu_items` keeps it in."""
    trash_label = f"Delete {len(nodes)} Items" if ops.DELETE_VERB == "Delete" else f"Move {len(nodes)} Items to Trash"
    return [
        {"id": "get_info", "label": _styled_text(f"Get Info ({len(nodes)} items)")},
        {"id": "duplicate", "label": _styled_text(f"Duplicate {len(nodes)} Items")},
        {"id": "compress", "label": _styled_text(f"Compress {len(nodes)} Items")},
        {"id": "copy", "label": _styled_text(f"Copy {len(nodes)} Items")},
        {"id": "copy_as_pathname", "label": _styled_text(f"Copy {len(nodes)} Items as Pathnames")},
        {"id": "trash", "label": _styled_text(trash_label)},
    ]


# Column titles and ids, in `views.details`'s own historical fixed order
# (`grid_leaf`'s `columns = [...]`) -- kept here rather than imported so
# this module's own `__future__`-only, `quadraui`-free import list (this
# file's own doc) doesn't grow a dependency on `views.details` just for
# four strings; `tests/test_context_menu.py` is what actually catches the
# two ever drifting apart. The id, not a fixed ordinal, is what
# `_sort_by_entries` below actually keys off (#206): once a column list is
# dynamic (#205), "Size" isn't always at position 1 any more.
_SORT_BY_COLUMNS = (("Name", "name"), ("Size", "size"), ("Modified", "modified"), ("Kind", "kind"))


def _sort_by_entries(fm) -> list[tuple[str, int]]:
    """`(title, position)` for each of `_SORT_BY_COLUMNS`'s own ids that's
    actually visible right now: `position` is wherever that id currently
    sits in the active tab's own resolved column list
    (`fm._active_sort_column_ids`, #205/#206), not the historical fixed
    Name=0/Size=1/Modified=2/Kind=3 ordinal any more -- so picking one
    (`FileManager._on_header_clicked(position)`, same as a real header
    click) and `checked` against `fm.sort_col` both mean the same column
    a click on that header would. A column this fixed, four-entry menu
    names but the active folder currently hides is left out rather than
    pointing at the wrong position -- there is no menu yet to un-hide it
    from here anyway (#207). `fm=None` (a direct caller building the wire
    shape to inspect, `tests/test_menu_bar.py`'s own `_menu_bar_wire`)
    keeps the historical fixed order/positions, the same the real app
    always starts a fresh session with anyway."""
    if fm is None:
        return [(title, pos) for pos, (title, _) in enumerate(_SORT_BY_COLUMNS)]
    column_ids = fm._active_sort_column_ids()
    return [(title, column_ids.index(col_id)) for title, col_id in _SORT_BY_COLUMNS if col_id in column_ids]


# View modes in the same order the View menu bar (`views.chrome._menu_bar`)
# offers them.
_VIEW_MODES = (
    ("as Icons", "icons"),
    ("as List", "list"),
    ("as Columns", "columns"),
    ("as Gallery", "gallery"),
)


def sort_by_menu_items(fm) -> list[dict]:
    """The background context menu's own "Sort By" submenu: one entry per
    visible details column `_sort_by_entries` names, `checked` on
    whichever position is `fm.sort_col` right now -- picking one is the
    same `FileManager._on_header_clicked` a column-header click already
    runs, reached through `FileManager._on_menu_item`'s `"sort_by:<col>"`
    branch instead of a real header click."""
    return [
        {"id": f"sort_by:{pos}", "label": _styled_text(title), "checked": fm.sort_col == pos}
        for title, pos in _sort_by_entries(fm)
    ]


# Sort-By choices Finder offers that are not always visible details columns:
# picking one from the toolbar's Sort menu first turns the column on for
# the folder, then sorts by it (`FileManager._on_menu_item`'s
# `"sort_by_col:<id>"` branch).
_HIDDEN_SORT_COLUMNS = (("Date Created", "created"), ("Date Added", "date_added"), ("Tags", "tags"))


def toolbar_sort_menu_items(fm) -> list[dict]:
    """The toolbar's Sort menu: `sort_by_menu_items`'s own entries (the very
    builder the background context menu and, through `_sort_by_entries`, the
    View menu share, so the three cannot drift) with Finder's extra "Date
    Created"/"Date Added"/"Tags" choices appended for any of those columns
    not currently shown -- `checked` follows the active sort either way."""
    items = sort_by_menu_items(fm)
    shown = set(fm._active_sort_column_ids())
    active = fm._active_sort_column_id()
    for title, col_id in _HIDDEN_SORT_COLUMNS:
        if col_id in shown:
            continue
        items.append({"id": f"sort_by_col:{col_id}", "label": _styled_text(title), "checked": active == col_id})
    return items


def share_menu_items(fm, nodes: list[Node]) -> list[dict]:
    """The toolbar's Share menu. quadraui has no share-sheet API yet
    (JDonaghy/quadraui#3651), so this is the honest subset the app can do on
    every platform: Copy, Copy as Pathname, Reveal, and -- for one file --
    its Open With handlers. Each id is an existing context-menu id, so
    `FileManager._on_menu_item` runs them unchanged against `nodes`."""
    many = len(nodes) > 1
    items = [
        {"id": "copy", "label": _styled_text(f"Copy {len(nodes)} Items" if many else "Copy")},
        {
            "id": "copy_as_pathname",
            "label": _styled_text(f"Copy {len(nodes)} Items as Pathnames" if many else "Copy as Pathname"),
        },
    ]
    if not many:
        items.append({"id": "reveal", "label": _styled_text("Reveal")})
        if not nodes[0].is_dir:
            open_with_items = open_with_menu_items(fm, nodes[0])
            if open_with_items:
                items.append({"id": "open_with", "label": _styled_text("Open With"), "submenu": open_with_items})
    return items


def view_menu_items(fm) -> list[dict]:
    """The background context menu's own "View" submenu: the same five
    modes the View menu bar offers, `checked` on `fm.view_mode` -- picking
    one runs `FileManager._set_view_mode` through `_on_menu_item`'s
    `"view_as:<mode>"` branch, same as the menu bar's own click."""
    return [
        {"id": f"view_as:{mode}", "label": _styled_text(title), "checked": fm.view_mode == mode}
        for title, mode in _VIEW_MODES
    ]


# Every optional details-grid column's own title/id pair (#205/#98's own
# "Name (fixed)" is never listed here -- it has no row of its own in any
# column picker, always shown, never hideable or reorderable), in
# `settings.COLUMN_IDS`'s own order -- the same order a freshly-toggled-on
# column lands at the end of (`settings.DEFAULT_COLUMN_ORDER`). Kept here
# rather than imported from `settings.COLUMN_IDS` directly so this list
# can pair each id with its own display title in one place, the same
# "titles live beside the ids they label" convention `_SORT_BY_COLUMNS`
# above already follows.
_COLUMN_TITLES: tuple[tuple[str, str], ...] = (
    ("Size", "size"),
    ("Modified", "modified"),
    ("Kind", "kind"),
    ("Created", "created"),
    ("Date Added", "date_added"),
    ("Tags", "tags"),
    ("Permissions", "permissions"),
)


def _hidden_columns_for(fm) -> frozenset[str]:
    """Which column ids are hidden right now (#207): the active tab's own
    resolved `hidden_columns` (`settings.resolved_hidden_columns`'s own
    per-folder-else-global fallback -- the same one `views.details.
    _resolved_columns_for` reads for the live grid), or `settings.
    DEFAULT_HIDDEN_COLUMNS` for a direct caller building a menu's wire
    shape to inspect (`fm=None`, the same convention `_sort_by_entries`'s
    own doc already follows) -- the same default a fresh session's own
    `Settings` starts with anyway."""
    if fm is None:
        return DEFAULT_HIDDEN_COLUMNS
    return resolved_hidden_columns(fm._settings, str(fm.cursor.path))


def column_menu_items(fm) -> list[dict]:
    """The column-picker submenu (#207, #98's own header-menu/"Show View
    Options" list): one checkable entry per `_COLUMN_TITLES`, `checked` on
    whichever are currently visible (`_hidden_columns_for`). Picking one
    flips that column's visibility through `FileManager._on_menu_item`'s
    `"column:<id>"` branch (`_toggle_column_visibility`) -- the same id
    `views.chrome._menu_bar`'s own "Show View Options" submenu uses, so
    the two can never disagree on what's checked. The exact same list
    also opens from a real right-click directly on the column-header
    strip itself (`FileManager._on_header_context_menu_requested`), and
    from the background context menu (`background_context_menu_items`,
    right-click on empty space) and the View menu bar's "Show View
    Options" submenu, same "menu instead of a direct click" degradation
    `sort_by_menu_items`'s own doc already describes for Sort By -- all
    three routes build this one list, so they can never disagree on
    what's checked."""
    hidden = _hidden_columns_for(fm)
    return [
        {"id": f"column:{col_id}", "label": _styled_text(title), "checked": col_id not in hidden}
        for title, col_id in _COLUMN_TITLES
    ]


def new_document_menu_items() -> list[dict]:
    """New Document's own submenu (#100): "Text Document" (Explorer's own
    New > Text Document, an empty "New Text Document.txt" --
    `ops._OpsMixin._new_document(None)`), then one entry per `fs._list_
    templates`' own `~/Templates` scan (GNOME Files/Nautilus's own "New
    Document" convention) -- empty on every platform without that
    convention (or an empty `~/Templates`), leaving just the one
    Explorer-style entry. Each template's own id carries its current
    filename, not a position -- `FileManager._on_menu_item` re-resolves
    it against a fresh scan at click time (`ops._OpsMixin._new_document`'s
    own doc), the same "don't trust a stale index" rule `goto_sibling:
    <index>` doesn't have to worry about (that list never changes
    between the menu opening and a click landing)."""
    items = [{"id": "new_document:text", "label": _styled_text("Text Document")}]
    for template in _list_templates():
        items.append(
            {"id": f"new_document:template:{template.name}", "label": _styled_text(template.stem or template.name)}
        )
    return items


def background_context_menu_items(fm, folder: Node) -> list[dict]:
    """A right-click that lands on a listing's own empty space with
    nothing selected -- Finder's background menu, not `context_menu_items`'s
    single-row actions: no Open/Reveal/Rename/Duplicate/Copy/Tags, since
    none of those have a one-file target here. "New Folder"/"New Document"/
    "Paste" always land in `folder` (`FileManager._request_context_menu`'s
    own doc on why those never pass through `fm._menu_target` even on the
    single-row menu either) -- "New Document" (#100) is `new_document_
    menu_items`'s own submenu. "Sort By"/"View"/"Columns" are reachable
    here as submenus for a user who hasn't found the column headers or the
    menu bar -- "Columns" (#207) offers the same list a real column-header
    right-click also opens (`column_menu_items`'s own doc). "Show Hidden"
    mirrors the View menu's own toggle (`checked` on `fm.show_hidden`).
    "Get Info" targets `folder` itself, same as the menu bar's own Get
    Info with nothing selected."""
    items = [
        {"id": "new_folder", "label": _styled_text("New Folder")},
        {"id": "new_document", "label": _styled_text("New Document"), "submenu": new_document_menu_items()},
    ]
    if fm._clipboard:
        items.append({"id": "paste", "label": _styled_text("Paste")})
    items += [
        {"id": "sort_by", "label": _styled_text("Sort By"), "submenu": sort_by_menu_items(fm)},
        {"id": "view", "label": _styled_text("View"), "submenu": view_menu_items(fm)},
        {"id": "columns", "label": _styled_text("Columns"), "submenu": column_menu_items(fm)},
        {"id": "show_hidden", "label": _styled_text("Show Hidden"), "checked": fm.show_hidden},
        {"id": "get_info", "label": _styled_text("Get Info")},
    ]
    return items
