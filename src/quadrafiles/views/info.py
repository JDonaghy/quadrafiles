"""Get Info / Properties (#90): a non-modal panel docked in the existing
preview column (`views/details.preview_pane`) -- `FileManager._refresh_preview`
swaps this module's own `info_leaf` in for the ordinary quick-preview
content while `fm._info_visible` is True, so the column's own header,
resize and TUI-wrap machinery (already built for the regular preview, #84)
carries this panel with no layout of its own to add.

Never steals real engine focus to open (unlike the old modal Get Info
dialog this replaces, `FileManager._request_get_info_many`'s own doc): the
details grid stays interactive the whole time this is up, and this module's
content just repaints from the live selection on the very next
`_refresh_preview` call -- "follows the selection" the same way Quick
Look's own overlay (`views/preview.py`) already works, and a combined
summary once more than one row is selected (`_multi_rows`), same #48 story
every other multi-selection action here already tells.

Name is "editable... commits through rename" by routing straight into the
existing F2 rename box (`FileManager._start_rename`/`_commit_edit`) instead
of hosting a second, independent text field of its own: this app has
exactly one real-focus-holding edit box at a time (`FileManager.edit_mode`),
and giving this panel its own would reopen the exact "two edit boxes don't
know about each other" class of bug the address bar's own goto/filter
overlap already found. Clicking the Name row just starts that same rename,
in place, through the one door that already exists for it.

Locked and Tags… are plain `StatusBar` click targets too -- `ops.
is_locked`/`FileManager._toggle_locked` and `FileManager._open_tag_picker`
are each already a single, idempotent, already-exercised call, so this
module adds no state of its own for either. Folder sizing is the one truly
asynchronous field (#90's own "sized recursively in the background, live
count"): `FileManager._request_folder_size`/`_finish_folder_size` (`ops.py`)
own starting and caching that job on `fm._task_engine`
(`tasks.start_folder_size_task`); this module only ever reads whatever
`fm._info_size_cache` already has, painting "counting…" until it does.

`fm` is a live `FileManager` instance, duck-typed rather than imported,
same convention every other sibling view module here already follows."""

from __future__ import annotations

import stat as _stat
import sys
import textwrap
from pathlib import Path

from quadraui.app import Column, StatusBar

from ..fmt import human_kind, human_mtime, human_size
from ..fs import Node
from ..ops import is_locked
from ..theme import _styled_text
from . import chrome, details

INFO_NAME_ACTION = "fm:info:name"
INFO_LOCKED_ACTION = "fm:info:locked"
INFO_TAGS_ACTION = "fm:info:tags"
INFO_CLOSE_ACTION = "fm:info:close"

_WHERE_MIN_COLS = 20  # a wrapped Where line never gets narrower than this, even in a tiny column


def panel_title(platform: str | None = None) -> str:
    """"Info" on macOS, "Properties" everywhere else -- the issue's own
    per-OS title for this panel (real Finder calls it Info; real Explorer/
    Nautilus call it Properties). Accepts an explicit `platform` the same
    way `fmt.human_kind`/`settings` already do, so a test can pick either
    without monkeypatching `sys.platform` itself."""
    platform = platform or sys.platform
    return "Info" if platform == "darwin" else "Properties"


def _cap_rows(rows: list[dict], capacity: int) -> list[dict]:
    """Caps `rows` to `capacity`, trading the last kept row for a
    "truncated" marker when there's more than that to show -- the same
    truncation convention `preview_content._cap_rows` already uses for an
    overlong folder listing, reused in shape (not imported: this is the
    one caller on this module's own side) here for the field list."""
    capacity = max(1, capacity)
    if len(rows) <= capacity:
        return rows
    if capacity == 1:
        return rows[:1]
    return rows[: capacity - 1] + [_styled_text("… (truncated)")]


def _where_lines(fm, where: Path) -> list[dict]:
    """`where` (the selection's own parent folder), wrapped to the preview
    column's current width -- the issue's own "long Where wraps"
    acceptance bar, unlike the old modal dialog's single un-wrapped line."""
    width = max(_WHERE_MIN_COLS, int(details.preview_column_width_cells(fm)) - 2)
    wrapped = textwrap.wrap(str(where), width=width) or [str(where)]
    return [_styled_text(line) for line in wrapped]


def _permissions_text(st) -> str:
    """`rwx`-style permissions (`stat.filemode`), plus `owner:group` on a
    Unix host -- the issue's own "owner/group on Unix" line. `pwd`/`grp`
    are both POSIX-only, imported lazily here (not at module level) so
    this still imports cleanly on Windows. Falls back to the bare
    permission string on Windows, or if the uid/gid this stat carries no
    longer resolves to a real account (a deleted user, an unmapped
    network share)."""
    text = _stat.filemode(st.st_mode)
    if sys.platform == "win32":
        return text
    try:
        import grp
        import pwd

        owner = pwd.getpwuid(st.st_uid).pw_name
        group = grp.getgrgid(st.st_gid).gr_name
        return f"{text}  {owner}:{group}"
    except (KeyError, ImportError, OSError):
        return text


def _size_text(fm, node: Node, st) -> str:
    """The Size/Contains line: a plain file's own `st_size`, or a
    folder's live recursive total once `fm._info_size_cache` has it
    (#90's own "sized recursively in the background" bar) -- "counting…"
    for as long as `FileManager._request_folder_size`'s own background
    job is still walking it."""
    if not node.is_dir:
        return f"Size: {human_size(st.st_size)}"
    cached = fm._info_size_cache.get(str(node.path))
    if cached is None:
        return "Size: counting…"
    return f"Size: {human_size(cached)}"


def _single_field_rows(fm, node: Node, st) -> list[dict]:
    """Extension/Kind/Where/Size/Created/Modified/Accessed/Permissions --
    every static (non-clickable) field for one selected node, in the
    order the issue's own field list gives them. Name, Locked and Tags…
    are their own separate clickable rows (`_name_row`/`_locked_row`/
    `_tags_row`), not part of this static block."""
    where = node.parent.path if node.parent is not None else node.path.parent
    suffix = Path(node.name).suffix.lstrip(".")
    rows = [
        _styled_text(f"Extension: {suffix or '(none)'}"),
        _styled_text(f"Kind: {human_kind(node.name, node.is_dir)}"),
        _styled_text("Where:"),
        *_where_lines(fm, where),
        _styled_text(_size_text(fm, node, st)),
    ]
    created = getattr(st, "st_birthtime", st.st_ctime)
    rows.append(_styled_text(f"Created: {human_mtime(created)}"))
    rows.append(_styled_text(f"Modified: {human_mtime(st.st_mtime)}"))
    rows.append(_styled_text(f"Accessed: {human_mtime(st.st_atime)}"))
    rows.append(_styled_text(f"Permissions: {_permissions_text(st)}"))
    return rows


def _multi_rows(nodes: list[Node]) -> list[dict]:
    """A combined summary for #48's own multi-selection: how many of each
    kind, and total size across every plain file in the set -- a folder's
    own contents aren't walked for this (unlike a single folder's own
    live recursive count), same "the aggregate view stays a cheap, direct
    sum" story the old modal dialog's own multi-row branch already told."""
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
    rows = [
        _styled_text(f"{len(nodes)} items selected"),
        _styled_text(f"Kind: {', '.join(kind_bits) or '0 items'}"),
        _styled_text(f"Size: {human_size(total_size)}" + (" (folders not counted)" if dirs else "")),
    ]
    if missing:
        rows.append(_styled_text(f"{missing} item{'s' if missing != 1 else ''} no longer there"))
    return rows


def _title_row(fm) -> StatusBar:
    """"Info"/"Properties" over a × close control -- `preview_header_leaf`'s
    own close segment, just living in this panel's own content instead of
    the shared preview header above it, so the regular header keeps
    showing the selected file's own name/size/mtime exactly as it always
    does, Get Info open or not."""
    left = [chrome._segment(fm, f" {panel_title()} ", bold=True)]
    right = [chrome._segment(fm, " × ", action_id=INFO_CLOSE_ACTION)]

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == INFO_CLOSE_ACTION:
            fm._info_visible = False
            fm._refresh_preview()
        fm._after_event()

    return StatusBar(left, right, id="fm:info:title", on_segment_click=on_segment_click)


def _name_row(fm, node: Node) -> StatusBar:
    """The editable Name/Extension row: clicking it starts the exact same
    F2 rename box `_start_rename` already opens -- see the module doc on
    why this panel never hosts a second text field of its own. Guarded on
    `fm.edit_mode is None`: this callback runs through `App._dispatch`
    before `_handle` ever sees the event, same as every other `StatusBar`/
    `Breadcrumbs` click callback in this app, so `_handle`'s own "ignore a
    conflicting accelerator while an edit box is open" guard never applies
    here -- without this check, clicking this row while a filter/search/
    goto box is already open would silently steal it into a rename out
    from under the user, the same class of bug #76 already found in the
    address bar's own goto/filter overlap."""
    segment = chrome._segment(fm, f" Name: {node.name} ", action_id=INFO_NAME_ACTION)

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == INFO_NAME_ACTION and fm.edit_mode is None:
            fm._start_rename(node)
        fm._after_event()

    return StatusBar([segment], [], id="fm:info:name_row", on_segment_click=on_segment_click)


def _locked_row(fm, node: Node) -> StatusBar:
    """The Locked/Read-only checkbox row: `ops.is_locked`'s own current
    read, flipped by `FileManager._toggle_locked` on a click."""
    mark = "[x]" if is_locked(node.path) else "[ ]"
    segment = chrome._segment(fm, f" {mark} Locked ", action_id=INFO_LOCKED_ACTION)

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == INFO_LOCKED_ACTION:
            fm._toggle_locked(node)
        fm._after_event()

    return StatusBar([segment], [], id="fm:info:locked_row", on_segment_click=on_segment_click)


def _tags_row(fm, node: Node) -> StatusBar:
    """The macOS-only Tags row: shows `node`'s current tag color, and
    opens the same tag-color picker (`FileManager._open_tag_picker`) the
    context menu's own "Tags" submenu already uses -- only built while
    `fm._tags_supported` (no real tag storage on this host otherwise)."""
    color = fm._tag_color_for(node) or "None"
    segment = chrome._segment(fm, f" Tags: {color} ", action_id=INFO_TAGS_ACTION)

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == INFO_TAGS_ACTION:
            fm._open_tag_picker(node)
        fm._after_event()

    return StatusBar([segment], [], id="fm:info:tags_row", on_segment_click=on_segment_click)


def _body_leaf(rows: list[dict], *, capacity: int, id: str) -> dict:
    return {
        "id": id,
        "text_display": {
            "id": id,
            "lines": _cap_rows(rows, capacity),
            "auto_scroll": False,
            "scroll_offset": 0,
        },
    }


def info_leaf(fm, nodes: list[Node], *, capacity: int, id: str = "fm:info"):
    """`fm._preview_leaf`'s own replacement while `fm._info_visible` is
    True (`FileManager._refresh_preview`'s own doc) -- the whole docked
    panel, from the title row down to whichever static field block fits
    `nodes`: a single node's own full field set (#90's own acceptance
    bar) with its Name/Locked/Tags… rows, or #48's combined multi-
    selection summary once more than one row is selected, or a bare
    placeholder once the selection is empty (the panel stays open and
    waits for a selection, rather than closing itself the moment one
    isn't there). `capacity` is the same row budget
    `FileManager._preview_content_capacity` already measures for the
    ordinary preview's own `text_display` -- the extra clickable rows
    this panel adds (title, and for one node Name/Locked/Tags…) are
    subtracted from it before the static field block gets whatever is
    left, so the whole column still fits the band it was given."""
    title = _title_row(fm)
    if not nodes:
        body = _body_leaf([_styled_text("select something to get info about")], capacity=capacity - 1, id=id)
        return Column(title, body, gap=0.0)
    if len(nodes) > 1:
        body = _body_leaf(_multi_rows(nodes), capacity=capacity - 1, id=id)
        return Column(title, body, gap=0.0)
    node = nodes[0]
    try:
        st = node.path.stat()
    except OSError as exc:
        body = _body_leaf([_styled_text(f"can't get info: {exc}")], capacity=capacity - 1, id=id)
        return Column(title, body, gap=0.0)
    if node.is_dir:
        fm._request_folder_size(node)
    tail = [_locked_row(fm, node)]
    if fm._tags_supported:
        tail.append(_tags_row(fm, node))
    extra_rows = 2 + len(tail)  # title + Name + whatever's in tail
    body = _body_leaf(_single_field_rows(fm, node, st), capacity=capacity - extra_rows, id=id)
    return Column(title, _name_row(fm, node), body, *tail, gap=0.0)
