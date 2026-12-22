"""Get Info / Properties (#209): a non-modal panel docked in the preview
column, replacing the old modal `message_dialog` Get Info
(`FileManager._request_get_info`/`_request_get_info_many`, before this
issue). Titled "Info" on macOS, "Properties" elsewhere -- `info_panel_title`
is the one platform branch this module needs; everything else runs
identically on every backend, same as every other view module here.

Unlike the modal dialog it replaces, this panel never steals real engine
focus (no `set_focus(_NO_FOCUS_ID)` anywhere in here, unlike the dialog's
own doc) -- it's an ordinary `Column` of non-interactive leaves (`StatusBar`
rows for the header/Name-Extension/Locked/Tags…, a `text_display` body)
sitting in the detail split's second pane, the exact same "the details grid
keeps real focus the whole time" story `preview_pane` already tells for the
ordinary file preview. `app.py`'s own `_render` swaps this pane in for
`details.preview_pane` whenever `FileManager.info_panel_open` is set,
regardless of `preview_visible` -- Get Info docks into that same column
rather than opening a second split of its own.

Name and Extension (#211) are editable the same lightweight way: a click on
either segment opens the exact inline rename box F2 already does
(`_name_ext_leaf`, `FileManager._start_rename`/`_rename_box_new_name`),
seeded with just that half of the name and spliced back onto the other,
untouched half on commit -- Enter still runs the one real `Path.rename`
every other rename in this app already does. Locked (#211) is a checkbox
painted the same clickable-segment way rather than the engine's own
`Checkbox` leaf, for the same "no real focus" reason -- `ops._is_locked`/
`FileManager._set_locked` do the actual `chflags`/`FILE_ATTRIBUTE_READONLY`
work, or nothing at all on a platform with neither concept.

"Follows the current selection" (the issue's own phrase) means exactly
that: `info_pane` below reads `fm._selection_candidates()` itself, every
frame, rather than remembering whichever node(s) were selected when the
panel was opened -- there is no stored "info target" the way the old
dialog's own `_get_info_target` was (that field only ever existed to
thread a *single* node through to the dialog's "Tags…" button once it
resolved; this panel's own "Tags…" segment reads the live node directly,
with no dialog resolution step to survive in between).

`fm` is a live `FileManager` instance, duck-typed rather than imported --
the convention every other `views/*.py` module here already follows."""

from __future__ import annotations

import sys
import textwrap
from pathlib import Path
from stat import filemode

from quadraui.app import Column, Node, StatusBar

from .. import ops
from ..fmt import human_kind, human_mtime, human_size
from ..fs import Node as FsNode
from ..theme import _styled_text
from . import chrome, details

try:  # Windows has neither module; `_owner_group` degrades to nothing
    import grp
    import pwd
except ImportError:  # pragma: no cover -- exercised on Windows only
    grp = None  # type: ignore[assignment]
    pwd = None  # type: ignore[assignment]

INFO_PANEL_CLOSE_ACTION = "fm:info:close"
INFO_PANEL_TAGS_ACTION = "fm:info:tags"
INFO_PANEL_NAME_ACTION = "fm:info:rename:name"
INFO_PANEL_EXT_ACTION = "fm:info:rename:ext"
INFO_PANEL_LOCKED_ACTION = "fm:info:locked"
INFO_PANEL_HEADER_ID = "fm:info_header"
INFO_PANEL_CONTENT_ID = "fm:info_content"
INFO_PANEL_TAGS_ROW_ID = "fm:info_tags_row"
INFO_PANEL_NAME_ROW_ID = "fm:info_name_row"
INFO_PANEL_LOCKED_ROW_ID = "fm:info_locked_row"

# "Where: " -- wrapped continuation lines line up under the value rather
# than the label, the same convention a man page's own hanging indent uses.
_WHERE_LABEL = "Where: "


def info_panel_title() -> str:
    """"Info" on macOS, "Properties" everywhere else -- the panel's own
    title segment, Finder's own naming split for the same read-only
    summary (Explorer/Nautilus/Files call theirs "Properties")."""
    return "Info" if sys.platform == "darwin" else "Properties"


def _owner_group(st) -> str | None:
    """`"<owner>:<group>"` for `st`'s `st_uid`/`st_gid`, or `None` on a
    platform with no `pwd`/`grp` (Windows) or an id that no longer
    resolves to a name (the owning account was deleted after the file was
    created -- rare, but `KeyError` rather than crash either way)."""
    if pwd is None or grp is None:
        return None
    try:
        owner = pwd.getpwuid(st.st_uid).pw_name
        group = grp.getgrgid(st.st_gid).gr_name
    except KeyError:
        return None
    return f"{owner}:{group}"


def _permissions_line(st) -> str:
    """"Permissions: rwxr-xr-x" (owner/group/other, no leading file-type
    character -- the issue's own "as rwx" wording, unlike the old dialog's
    `filemode(st.st_mode)` which kept that leading char), plus
    "(owner:group)" wherever `_owner_group` can resolve one."""
    rwx = filemode(st.st_mode)[1:]
    owner_group = _owner_group(st)
    return f"Permissions: {rwx} ({owner_group})" if owner_group else f"Permissions: {rwx}"


def _where_lines(where: Path, *, width: int) -> list[str]:
    """"Where: <path>" wrapped to `width` columns instead of cut off (the
    issue's own ask) -- continuation lines indented under the path itself,
    not the label, via `textwrap.wrap`'s own `subsequent_indent`.
    `break_long_words=True` is needed, not just `textwrap`'s own default:
    a path has no spaces for it to break on at all, so without this a
    name longer than `width` would never wrap and fall back to the
    unwrapped `text` below. `break_on_hyphens=False`, unlike that default,
    since a path's hyphens are literal characters, not a hyphenation
    point to break at."""
    text = f"{_WHERE_LABEL}{where}"
    wrapped = textwrap.wrap(
        text,
        width=max(len(_WHERE_LABEL) + 4, width),
        subsequent_indent=" " * len(_WHERE_LABEL),
        break_long_words=True,
        break_on_hyphens=False,
    )
    return wrapped or [text]


def single_node_lines(fm, node: FsNode, *, width: int) -> list[str]:
    """Kind/Size/Modified/Created/Where(wrapped)/Permissions for one
    `node` -- the exact vocabulary the old modal dialog (`FileManager.
    _request_get_info`) used, reused rather than redesigned, except for
    Size itself: a folder's own Size line is a recursive byte total
    (`fm._folder_size_text`, #210) computed off the dispatch thread
    through `fm._task_engine`, not the direct-children count the old
    dialog (and #209's own first cut of this panel) showed -- "Calculating…"
    while that background walk hasn't finished, growing live as it reports
    progress, "Size: <total>" once it has, the same vocabulary a plain
    file's own `Size` line already used. `ensure_loaded` still runs up
    front for a folder target (`FileManager._request_get_info`'s own
    doc), independently of this recursive walk. `[]` plus a short
    placeholder on a `stat()` failure (the selected file/folder vanished
    between selection and render) rather than raising -- same "report,
    don't crash" rule every other call site in this app already follows
    for a vanished node."""
    try:
        st = node.path.stat()
    except OSError:
        return [f"Kind: {human_kind(node.name, node.is_dir)}", "No longer on disk"]
    if node.is_dir:
        size_line = fm._folder_size_text(node, st.st_mtime_ns)
    else:
        size_line = f"Size: {human_size(st.st_size)}"
    where = node.parent.path if node.parent is not None else node.path.parent
    created = getattr(st, "st_birthtime", st.st_ctime)
    lines = [
        f"Kind: {human_kind(node.name, node.is_dir)}",
        size_line,
        f"Modified: {human_mtime(st.st_mtime)}",
        f"Created: {human_mtime(created)}",
    ]
    lines.extend(_where_lines(where, width=width))
    lines.append(_permissions_line(st))
    return lines


def single_node_fields(fm, node: FsNode) -> list[tuple[str, str]]:
    """The same facts `single_node_lines` words as "Label: value" strings,
    as `(label, value)` pairs in Get Info's own order -- Kind, Size,
    Modified, Created, Where (one unwrapped line), Permissions -- for the
    gallery inspector (`views.inspector`), which lays labels and values out
    in two columns itself. `Created` is `st_birthtime` falling back to
    `st_ctime`, exactly as `single_node_lines` reads it. A node that no
    longer stats yields just its Kind and a "No longer on disk" note."""
    kind = human_kind(node.name, node.is_dir)
    try:
        st = node.path.stat()
    except OSError:
        return [("Kind", kind), ("Status", "No longer on disk")]
    if node.is_dir:
        size = fm._folder_size_text(node, st.st_mtime_ns).removeprefix("Size: ")
    else:
        size = human_size(st.st_size)
    where = node.parent.path if node.parent is not None else node.path.parent
    created = getattr(st, "st_birthtime", st.st_ctime)
    fields = [
        ("Kind", kind),
        ("Size", size),
        ("Modified", human_mtime(st.st_mtime)),
        ("Created", human_mtime(created)),
        ("Where", str(where)),
    ]
    permissions = _permissions_line(st).removeprefix("Permissions: ")
    fields.append(("Permissions", permissions))
    return fields


def multi_node_lines(nodes: list[FsNode]) -> list[str]:
    """Kind (file/folder counts)/Size for a multi-selection -- the old
    modal dialog's own `_request_get_info_many` aggregate, unchanged: a
    folder's own contents aren't walked into the total here -- recursive
    sizing (#210) only wires into a single-folder selection
    (`single_node_lines`'s own `fm._folder_size_text`), not a
    multi-selection's aggregate -- and a node that no longer stats
    (deleted out from under the selection) is counted separately rather
    than silently dropped."""
    total_size = 0
    dirs = files = missing = 0
    for node in nodes:
        try:
            st = node.path.stat()
        except OSError:
            missing += 1
            continue
        if node.is_dir:
            dirs += 1
        else:
            files += 1
            total_size += st.st_size
    kind_bits = []
    if files:
        kind_bits.append(f"{files} file{'s' if files != 1 else ''}")
    if dirs:
        kind_bits.append(f"{dirs} folder{'s' if dirs != 1 else ''}")
    lines = [
        f"Kind: {', '.join(kind_bits) or '0 items'}",
        f"Size: {human_size(total_size)}" + (" (folders not counted)" if dirs else ""),
    ]
    if missing:
        lines.append(f"{missing} item{'s' if missing != 1 else ''} no longer there")
    return lines


def _cap_lines(lines: list[str], capacity: int) -> list[str]:
    """`lines` capped to `capacity` rows, trading the last kept row for a
    "truncated" marker when there's more than that to show -- the same
    convention `preview_content._cap_rows` uses for a folder listing/
    archive entry list, just over plain strings instead of already-styled
    rows (this module styles each line itself, in `_content_leaf`)."""
    capacity = max(1, capacity)
    if len(lines) <= capacity:
        return lines
    if capacity == 1:
        return lines[:1]
    return lines[: capacity - 1] + ["… (truncated)"]


def _content_capacity(fm, *, extra_rows: int) -> int:
    """How many body rows the panel's `text_display` gets: the shared row
    band `fm._tree_capacity()` measures, less the header row and
    `extra_rows` more fixed-size `Column` children -- the Name/Extension
    row and/or the Locked row (#211) and/or the Tags… row, whichever of
    those are shown for the current selection -- none of which (unlike a
    `Split`) reserve an extra divider row of their own (`details.
    details_pane`'s own doc on why every chrome bar here moved onto a
    `Column` for exactly this reason)."""
    total_rows = max(3.0, float(fm._tree_capacity()))
    reserved = 1 + extra_rows
    return max(1, int(total_rows) - reserved)


def _content_leaf(lines: list[str]) -> dict:
    """The panel's read-only body: one styled line per string in `lines`,
    via the same raw `text_display` shape `details.preview_leaf`'s own
    non-image branch uses (`TextDisplay`'s own node builder has no field
    for `auto_scroll`/`scroll_offset`, pinned to the head rather than its
    default tail-follow -- that module's own doc)."""
    return {
        "id": INFO_PANEL_CONTENT_ID,
        "text_display": {
            "id": INFO_PANEL_CONTENT_ID,
            "lines": [_styled_text(line) for line in lines],
            "auto_scroll": False,
            "scroll_offset": 0,
        },
    }


def _header_name_max_chars(fm, title_label: str) -> int:
    """How many characters the header's name segment gets before
    `details._ellipsize` has to cut it: the panel's own column width,
    less the title segment sitting next to it (bold, never dropped, so
    it must always fit too) and `details._PREVIEW_HEADER_RESERVED_CELLS`
    for the close control and the left/right min gap -- the same budget
    `details.preview_header_name_max_chars` computes for its own size
    segment, just swapped for this panel's title segment. Without this, a
    long file/folder name can push the close control clean off the
    column (`details.preview_header_leaf`'s own doc on why its name
    segment is ellipsized the same way)."""
    column_width = int(details.preview_column_width_cells(fm))
    title_cells = len(title_label) + 2  # padded " <title> "
    name_padding = 2  # padded " <name> "
    budget = column_width - title_cells - details._PREVIEW_HEADER_RESERVED_CELLS - name_padding
    return max(4, budget)


def _header_leaf(fm, *, title_text: str) -> Node:
    """The panel's one-line header: the panel's own title ("Info"/
    "Properties", bold) and the selected name (or "<N> items") as left
    segments, a close (×) control as the lone right segment -- the same
    `StatusBar`-with-an-`action_id`-segment shape `details.
    preview_header_leaf` already uses for its own close control, reused
    rather than reinvented. `title_text` is ellipsized (`_header_name_max_chars`)
    so a long name can't push the close control out of the column."""
    title_label = info_panel_title()
    title_text = details._ellipsize(title_text, _header_name_max_chars(fm, title_label))
    left_segments = [
        chrome._segment(fm, f" {title_label} ", bold=True),
        chrome._segment(fm, f" {title_text} "),
    ]
    right_segments = [chrome._segment(fm, " × ", action_id=INFO_PANEL_CLOSE_ACTION)]

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == INFO_PANEL_CLOSE_ACTION:
            fm.info_panel_open = False
        # Claimed by `App._dispatch` ahead of `fm._handle` (same reasoning
        # `details.preview_header_leaf`'s own `on_segment_click` gives) --
        # run the same post-dispatch work `_handle` would have.
        fm._after_event()

    return StatusBar(
        left_segments, right_segments, id=INFO_PANEL_HEADER_ID, on_segment_click=on_segment_click
    )


def _name_ext_leaf(fm, node: FsNode) -> Node:
    """The panel's own editable "Name:"/"Extension:" row (#211): clicking
    either segment opens the exact same inline rename box F2 already
    does (`FileManager._start_rename`, `edit_mode == "rename"`) -- just
    seeded with that one half of the name instead of the whole thing, and
    (`_rename_box_new_name`) spliced back onto the other, untouched half
    on commit. `_start_rename` already reports "can't rename ..." for a
    protected node (a filesystem root, a sidebar place), so there is
    nothing extra to guard here. No "Extension:" segment at all for a
    node with none (`ops._name_stem_suffix`'s own "directories have no
    extension" rule, or a plain extensionless file) -- there is nothing
    for that row to edit."""
    stem, suffix = ops._name_stem_suffix(node)
    segments = [chrome._segment(fm, f" Name: {stem} ", action_id=INFO_PANEL_NAME_ACTION)]
    if suffix:
        segments.append(
            chrome._segment(fm, f" Extension: {suffix[1:]} ", action_id=INFO_PANEL_EXT_ACTION)
        )

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == INFO_PANEL_NAME_ACTION:
            fm._start_rename(node, field="name")
        elif clicked_id == INFO_PANEL_EXT_ACTION:
            fm._start_rename(node, field="ext")
        fm._after_event()

    return StatusBar(segments, [], id=INFO_PANEL_NAME_ROW_ID, on_segment_click=on_segment_click)


def _locked_leaf(fm, node: FsNode) -> Node:
    """The panel's own Locked/read-only checkbox (#211), painted as a
    clickable "[x] Locked "/"[ ] Locked " segment -- the same lightweight
    "non-interactive `StatusBar` leaf, click dispatches, never steals
    real engine focus" shape every other row in this panel already uses
    (this module's own doc), rather than the engine's own `Checkbox`
    leaf, which would be the first widget in this panel real keyboard
    focus could ever land on. `ops._is_locked`/`FileManager._set_locked`
    do the actual `chflags`/`FILE_ATTRIBUTE_READONLY` work (or nothing,
    on a platform with neither concept) -- this just reads the bit fresh
    every render and reports the click back."""
    locked = ops._is_locked(node)
    glyph = "x" if locked else " "
    segments = [chrome._segment(fm, f" [{glyph}] Locked ", action_id=INFO_PANEL_LOCKED_ACTION)]

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == INFO_PANEL_LOCKED_ACTION:
            fm._set_locked(node, not locked)
        fm._after_event()

    return StatusBar(segments, [], id=INFO_PANEL_LOCKED_ROW_ID, on_segment_click=on_segment_click)


def _tags_leaf(fm, node: FsNode) -> Node:
    """The panel's own "Tags…" row (macOS only, gated by `fm._tags_supported`
    the same way the old dialog's own button was): a single clickable
    segment that reuses `FileManager._open_tag_picker` unchanged -- the
    exact context-menu-shaped picker a right-click's own "Tags" submenu
    already opens, just reached from a different door. Unlike the old
    dialog's "Tags…" button, there is no dialog resolution step to survive
    in between: the click handler can call `_open_tag_picker(node)`
    straight away, with `node` closed over directly rather than threaded
    through a pending-target field."""
    segments = [chrome._segment(fm, " Tags… ", action_id=INFO_PANEL_TAGS_ACTION)]

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == INFO_PANEL_TAGS_ACTION:
            fm._open_tag_picker(node)
        fm._after_event()

    return StatusBar([], segments, id=INFO_PANEL_TAGS_ROW_ID, on_segment_click=on_segment_click)


def info_pane(fm) -> Node:
    """The detail split's second pane while `fm.info_panel_open` is set --
    `app.py`'s own `_render` swaps this in for `details.preview_pane`
    unconditionally (regardless of `fm.preview_visible`), so Get Info docks
    into the same preview column either way. Reads `fm._selection_candidates()`
    fresh, so the panel always shows whatever is selected *right now* --
    the issue's own "follows the current selection" ask -- rather than
    whatever was selected when it was opened. With nothing selected, falls
    back to `fm._search_root()` -- the folder being browsed -- the same way
    Finder's own Get Info targets the enclosing window when nothing is
    selected in it. That fallback is also what makes the background
    (empty-space) right-click's own "Get Info" work:
    `overlays.background_context_menu_items` targets that same folder
    precisely because nothing is selected on that path, so without this
    fallback the panel would always land on "nothing selected" instead of
    showing the folder it was asked about. A plain `Column` (header,
    optional Name/Extension row (#211), body, optional Locked row (#211),
    optional Tags… row), not a `Split`: none of its own rows is a
    user-resizable divider, same reasoning `details.details_pane`'s own
    doc gives for every chrome bar here."""
    nodes = fm._selection_candidates() or [fm._search_root()]
    width = max(10, int(details.preview_column_width_cells(fm)) - 2)
    node: FsNode | None = nodes[0] if len(nodes) == 1 else None
    if len(nodes) == 1:
        title_text = node.name
        lines = single_node_lines(fm, node, width=width)
        if fm._tags_supported:
            lines.append(f"Tag: {fm._tag_color_for(node) or 'None'}")
    else:
        title_text = f"{len(nodes)} items"
        lines = multi_node_lines(nodes)

    show_name_ext = node is not None  # a multi-selection has no single name to edit
    show_locked = node is not None
    show_tags_row = node is not None and fm._tags_supported
    extra_rows = int(show_name_ext) + int(show_locked) + int(show_tags_row)
    header_px = details._fixed_size_px(fm._chrome_line_height, fm._line_height)
    header = _header_leaf(fm, title_text=title_text)
    header.layout["size"] = {"Fixed": header_px}
    content = _content_leaf(_cap_lines(lines, _content_capacity(fm, extra_rows=extra_rows)))
    children: list = [header]
    if show_name_ext:
        name_ext_row = _name_ext_leaf(fm, node)
        name_ext_row.layout["size"] = {"Fixed": header_px}
        children.append(name_ext_row)
    children.append(content)
    if show_locked:
        locked_row = _locked_leaf(fm, node)
        locked_row.layout["size"] = {"Fixed": header_px}
        children.append(locked_row)
    if show_tags_row:
        tags_row = _tags_leaf(fm, node)
        tags_row.layout["size"] = {"Fixed": header_px}
        children.append(tags_row)
    return Column(*children, gap=0.0)
