"""The details grid and the row-selection-driven preview beside it.

Every function here is a pure descriptor builder except the `fm`-taking
ones at the bottom (`grid_leaf`, `details_pane`, `preview_column_width_cells`,
`preview_header_name_max_chars`, `preview_header_leaf`, `preview_pane`),
which read `FileManager` state the way the methods they were moved from
always did -- `fm` is a live `FileManager` instance, duck-typed rather than
imported (same convention `ops.py`/`theme.py`/`native_chrome.py` already
use for their own mixins, to avoid a cycle back into `app.py`).

`details_pane`/`preview_header_leaf` use `quadraui.app.Split`/`StatusBar`
for the splits/bars that need no field those nodes don't cover;
`grid_leaf`'s own "as Icons" branch (`icon_grid_table`) uses the typed
`IconGrid`; `preview_leaf`'s own raster-image branch uses the typed
`Image`. `grid_leaf`'s own "list" branch (`_list_leaf`) uses the typed
`TreeTable` -- Finder's actual list view, disclosure triangles and all,
not an opt-in alternate mode. `details_table` stays a pure flat-row dict
builder with no `fm`/callbacks involved (`--dump` and a handful of tests
call it directly), even though nothing in the running app's own render
path builds a node from it any more. The `text_display` leaf both
`preview_leaf`'s own non-image branch and `unreadable_leaf` build stays a
raw wire dict -- it needs `auto_scroll`/`scroll_offset`, which the
installed `TextDisplay` node builder doesn't expose."""

from __future__ import annotations

import math
import mimetypes
import sys
import dataclasses
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Sequence

from quadraui.app import Column, IconGrid, Image, Split, StatusBar, TreeTable

from .. import preview_content
from ..fmt import human_folder_size, human_kind, human_mtime, human_size
from ..fs import Node, _is_under, _natural_key, _sort_key, date_added, ensure_loaded
from . import badge_png
from ..icons import image_wire, image_wire_for, raster_image_dimensions, raster_image_mime
from ..search import _search_of, _virtual_of, _virtual_preserves_order, _where_text
from ..settings import (
    DEFAULT_COLUMN_ORDER,
    DEFAULT_HIDDEN_COLUMNS,
    resolved_column_order,
    resolved_hidden_columns,
)
from ..tags import _tag_dot_span
from ..theme import _styled_text
from . import chrome
from .sidebar import FILE_ICON, FOLDER_ICON

# `icon` is an `Icon`: a bundled-codicon glyph plus an ASCII `fallback` the
# backend paints instead when nerd fonts are off. Raw PUA codepoints for
# `details_table`'s own flat-row marker, straight from
# `quadraui::codicon_names::NAMES` (the codicon.css name in each comment is
# that table's own key for the same codepoint) -- needed only there because
# `DataTable`'s own `DataRow` has no `Icon`-bearing field the way
# `Tree`/`Button`/toolbar rows (or `TreeTableControllerNode`, below) do, so
# that one builder's marker has to be baked into the row's plain cell text
# instead of going through `Icon::resolve`. `_list_leaf`'s own `TreeTable`
# rows (`_tree_icon`) use a real `Icon` instead -- the same per-file-kind
# classification (`_file_kind`), just keyed to a codicon *name* rather than
# a raw glyph, resolved to the identical codepoint on the backend's own side.
_CODICON_FOLDER_GLYPH = ""  # "folder"
_CODICON_FILE_GLYPH = ""  # "file"
_CODICON_CODE_GLYPH = ""  # "file-code"
_CODICON_MEDIA_GLYPH = ""  # "file-media"
_CODICON_PDF_GLYPH = ""  # "file-pdf"
_CODICON_ZIP_GLYPH = ""  # "file-zip"
_CODICON_JSON_GLYPH = ""  # "json"
_CODICON_MD_GLYPH = ""  # "markdown"

# Extensions `mimetypes` won't call source code but a file manager should:
# `_file_kind` matches these before falling back to the MIME rules.
_CODE_EXTS = {
    "asm", "bash", "c", "cc", "clj", "cpp", "cs", "css", "dart", "go",
    "h", "hh", "hpp", "hs", "html", "java", "js", "jsx", "kt", "lua",
    "mjs", "mm", "php", "pl", "py", "pyi", "rb", "rs", "sass", "scss",
    "sh", "sql", "swift", "ts", "tsx", "vim", "xml", "yaml", "yml",
    "toml",
}


def _file_kind(node: Node) -> str:
    """One of `"folder"`/`"json"`/`"markdown"`/`"code"`/`"media"`/`"pdf"`/
    `"zip"`/`"file"` for `node` -- `"folder"` for a directory, else a
    type-specific file kind: media for images/audio/video, the dedicated
    PDF/JSON/Markdown kinds, archives as a zip, and source code (matched by
    extension, since `mimetypes` calls e.g. `.py` just `text/x-python`).
    Everything else is the plain `"file"` kind rather than a wrong-ish fit.
    The single per-row classification both `_codicon_glyph` (a baked PUA
    marker, `details_table`'s own flat rows) and `_tree_icon` (a real
    `Icon`, `_list_leaf`'s own `TreeTable` rows) key off, so the two never
    drift apart on what counts as which kind."""
    if node.is_dir:
        return "folder"
    name = node.name.lower()
    ext = name.rpartition(".")[2] if "." in name else ""
    if ext == "json":
        return "json"
    if ext in ("md", "markdown"):
        return "markdown"
    if ext in _CODE_EXTS:
        return "code"
    mime = mimetypes.guess_type(name)[0]
    if mime is None:
        return "file"
    if mime.startswith(("image/", "audio/", "video/")):
        return "media"
    if mime == "application/pdf":
        return "pdf"
    if "zip" in mime or "tar" in mime or mime == "application/x-7z-compressed":
        return "zip"
    return "file"


# `_file_kind` -> `details_table`'s own baked-PUA-glyph constant, above.
_CODICON_GLYPH_BY_KIND: dict[str, str] = {
    "folder": _CODICON_FOLDER_GLYPH,
    "file": _CODICON_FILE_GLYPH,
    "code": _CODICON_CODE_GLYPH,
    "media": _CODICON_MEDIA_GLYPH,
    "pdf": _CODICON_PDF_GLYPH,
    "zip": _CODICON_ZIP_GLYPH,
    "json": _CODICON_JSON_GLYPH,
    "markdown": _CODICON_MD_GLYPH,
}


def _codicon_glyph(node: Node) -> str:
    """The Nerd Font marker glyph for one `details_table` flat row --
    `_file_kind`'s own classification, looked up in
    `_CODICON_GLYPH_BY_KIND`."""
    return _CODICON_GLYPH_BY_KIND[_file_kind(node)]


# `_file_kind` -> `_list_leaf`'s own real `Icon`, one per kind -- the
# `codicon` name is `quadraui::codicon_names::NAMES`' own name for the same
# glyph `_CODICON_GLYPH_BY_KIND` bakes as raw PUA text, resolved by the
# backend itself (`Icon::resolve`) rather than by this app. `fallback` stays
# a blank space for every non-folder kind, same as `FILE_ICON`'s own: with
# no Nerd Font there's nothing an ASCII marker would say that the row's own
# Kind cell doesn't already say, so nothing paints there until there's an
# actual glyph to show.
_TREE_ICON_BY_KIND: dict[str, dict] = {
    "folder": FOLDER_ICON,
    "file": FILE_ICON,
    "code": {"codicon": "file-code", "fallback": " ", "color": None},
    "media": {"codicon": "file-media", "fallback": " ", "color": None},
    "pdf": {"codicon": "file-pdf", "fallback": " ", "color": None},
    "zip": {"codicon": "file-zip", "fallback": " ", "color": None},
    "json": {"codicon": "json", "fallback": " ", "color": None},
    "markdown": {"codicon": "markdown", "fallback": " ", "color": None},
}


def _tree_icon(node: Node) -> dict:
    """The real `Icon` for one `_list_leaf` row's `TreeTableControllerNode.
    icon` field -- `_file_kind`'s own classification, looked up in
    `_TREE_ICON_BY_KIND`. Unlike `_codicon_glyph`'s own baked marker (gated
    on `nerd_fonts_enabled`, since a `DataRow`'s plain cell text has no
    fallback of its own to lean on), this is unconditional, the same way
    `icon_grid_table`/`columns.py`'s own `icon` fields already are -- the
    backend picks the codicon glyph or the ASCII `fallback` on its own,
    per whether nerd fonts are on, exactly like it already does for a
    sidebar place row."""
    return _TREE_ICON_BY_KIND[_file_kind(node)]


def _stem(name: str) -> str:
    """`name` with its extension (everything from the last `.` on) dropped,
    for `Model.show_extensions` off: `a.tar.gz` -> `a.tar`, hiding only the
    last extension, same as Explorer/Finder do. Not quite
    `pathlib.PurePath.stem` -- that agrees for an ordinary name but treats
    a bare `"."`/`".."` differently (`PurePath("..").stem == ".."`, this
    returns `"."`), neither of which reaches here as a row anyway. A dot
    with nothing before it (a dotfile) has no extension to hide -- the
    whole name is the stem."""
    dot = name.rfind(".")
    return name if dot <= 0 else name[:dot]


def _extension_collisions(children: list[Node]) -> frozenset[str]:
    """Names (lowercased) that must keep their extension even with
    `Model.show_extensions` off: a file whose stem (`_stem`) collides,
    case-insensitively, with another file or a directory's name in the
    same listing -- Finder's own rule for when hiding an extension would
    make two different entries look identical. Directories are included
    as collision targets (never as entries needing their own extension
    un-hidden: `_stem` is never applied to one) since a folder named like
    a file's stem is just as real a collision.

    Called every frame for the open folder, and the scan over a big
    folder is the single biggest per-frame cost in Python -- so the
    answer is memoized on the listing's own (name, is-dir) pairs, which
    is all it depends on (a rename, add or delete changes the key)."""
    signature = tuple((child.name, child.is_dir) for child in children)
    cached = _COLLISION_CACHE.get(signature)
    if cached is not None:
        return cached
    stems: dict[str, list[Node]] = {}
    for child in children:
        key = (child.name if child.is_dir else _stem(child.name)).lower()
        stems.setdefault(key, []).append(child)
    result = frozenset(
        child.name.lower() for group in stems.values() if len(group) > 1 for child in group if not child.is_dir
    )
    if len(_COLLISION_CACHE) >= _COLLISION_CACHE_SIZE:
        _COLLISION_CACHE.pop(next(iter(_COLLISION_CACHE)))
    _COLLISION_CACHE[signature] = result
    return result


_COLLISION_CACHE: dict[tuple, frozenset[str]] = {}
_COLLISION_CACHE_SIZE = 8


def _display_name(node: Node, *, show_extensions: bool, collisions: frozenset[str]) -> str:
    """`node`'s own Name-cell text once extension-hiding is applied: the
    real name for a directory (nothing to hide), for `show_extensions`, or
    for a name `collisions` says must keep it; `_stem` otherwise."""
    if node.is_dir or show_extensions or node.name.lower() in collisions:
        return node.name
    return _stem(node.name)


def _filter_children(children: list[Node], query: str) -> list[Node]:
    """`children` narrowed to those whose name contains `query`
    (case-insensitive); an empty/blank query matches everything."""
    q = query.strip().lower()
    if not q:
        return list(children)
    return [c for c in children if q in c.name.lower()]


@dataclass(frozen=True)
class _ColumnSpec:
    """One dynamic (non-Name) details-grid column's own title/`Flex`
    weight/alignment (#205/#98's own `settings.COLUMN_IDS`) -- the single
    per-id lookup `_column_defs`/`_column_cell_text`/`_column_flex_weight`
    all key off, instead of a hardcoded position in a fixed tuple. Name
    itself (always shown, always first, never reorderable -- `settings.
    COLUMN_IDS`'s own doc) and the search-only Where column (#56) aren't
    in this table at all; both are still fixed, so they stay their own
    named constants (`_NAME_COLUMN_FLEX_WEIGHT`/`_WHERE_FLEX_WEIGHT`)
    below."""

    title: str
    flex: float
    align: str = "Left"


# Every column `settings.COLUMN_IDS` names, by id -- Size/Modified/Kind's
# own title/weight/alignment unchanged from the old fixed-position tuple
# this replaces (so a default/untouched `Settings` paints exactly the same
# three columns, in the same order, at the same widths, as before this
# existed), plus Created/Date Added/Tags/Permissions (#205/#98), hidden by
# default (`settings.DEFAULT_HIDDEN_COLUMNS`) until a header menu/View
# Options checks one on (#207).
_COLUMN_SPECS: dict[str, _ColumnSpec] = {
    "size": _ColumnSpec("Size", 1.0, "Right"),
    "modified": _ColumnSpec("Modified", 1.5),
    "kind": _ColumnSpec("Kind", 1.2),
    "created": _ColumnSpec("Created", 1.5),
    "date_added": _ColumnSpec("Date Added", 1.5),
    "tags": _ColumnSpec("Tags", 1.0),
    "permissions": _ColumnSpec("Permissions", 1.2),
}
_NAME_COLUMN_FLEX_WEIGHT = 2.0
_WHERE_FLEX_WEIGHT = 2.0  # search-only Where column's own weight (#56)
# One space of breathing room a `Right`-aligned header title's own wire
# text ends in, so it never paints flush against the divider that follows
# it (#183) -- `_column_defs`'s own doc for why.
_RIGHT_ALIGN_HEADER_PAD = "   "
# The Windows renderer trims *any* trailing whitespace (even non-breaking) from
# a right-aligned cell, so the pad above vanishes there and the Size value sat
# flush against the next column. A column that follows a right-aligned one
# therefore also starts with this leading gap, which is not trimmed.
_AFTER_RIGHT_PAD = "  "
# Native windows get real cell padding from the engine instead (quadraui 0.26,
# #3903: `TreeTable(cell_padding_x=...)`, pixels), so a right-aligned column
# keeps its gap with no whitespace tricks; `use_native_column_weights` blanks
# the two text pads above and sets this. `None` = the TUI, no engine padding.
_CELL_PADDING_X: float | None = None
_NATIVE_CELL_PADDING_X = 6.0

# Date-valued columns this app also narrows for a tight column, the same
# way Modified always has (`fmt.human_mtime`'s own `width_chars`) --
# `created` rides the same `stat()` call every entry already pays
# (`fs._safe_ctime`), same as `modified` (`fs._safe_mtime`). `date_added`
# is deliberately excluded: `fs.date_added` costs a subprocess per call
# (its own doc), so nothing here calls it just to measure a width, only
# once a row actually needs painting (`_column_cell_text`'s own "date_added"
# branch).
_DATE_COLUMN_IDS = ("modified", "created")


def _column_flex_weight(col_id: str) -> float:
    """`col_id`'s own `Flex` weight -- `_NAME_COLUMN_FLEX_WEIGHT`/
    `_WHERE_FLEX_WEIGHT` for the two fixed ids outside `_COLUMN_SPECS`,
    else that table's own entry. Used to build the dynamic `weights` list
    `_flex_column_width_cells` shares with `_modified_column_width_cells`'s
    own fixed-position call."""
    if col_id == "name":
        return _NAME_COLUMN_FLEX_WEIGHT
    if col_id == "where":
        return _WHERE_FLEX_WEIGHT
    return _COLUMN_SPECS[col_id].flex


def _column_defs(column_ids: Sequence[str]) -> list[dict]:
    """The wire `columns` list for `column_ids` (Name first, then every
    visible non-Name id in order, then Where last when present -- see
    `_visible_column_ids`/`_list_leaf`'s own doc for how that list is
    built) -- one dict per id, in the same order, each a `Flex`-width
    column def exactly like the old fixed four always were.

    A `Right`-aligned header title (today, only "size") gets one trailing
    space baked in (`_RIGHT_ALIGN_HEADER_PAD`): the engine paints a header
    title flush against its own column's edge -- `TreeTable(cell_padding_x=...)` (quadraui 0.26, #3903) now does this
    properly on a native window, which blanks this pad; the TUI keeps it
    (#183) -- so a right-aligned title's last glyph otherwise
    lands right on the 1px/1-cell divider rule, with nothing visually
    separating it from the next column's own title starting flush on the
    other side (`Size` immediately followed by `Modified` reads as one
    "SizeModified" run, most visibly on a pixel backend where that divider
    is a thin rule rather than a full monospace `"│"` glyph). A `Left`-
    aligned title never needs this: it already sits away from its own
    right edge unless the column is sized to exactly fit it."""
    defs = []
    prev_right = False
    for col_id in column_ids:
        if col_id == "name":
            defs.append({"title": "Name", "width": {"Flex": _NAME_COLUMN_FLEX_WEIGHT}, "align": "Left"})
        elif col_id == "where":
            defs.append({"title": "Where", "width": {"Flex": _WHERE_FLEX_WEIGHT}, "align": "Left"})
        else:
            spec = _COLUMN_SPECS[col_id]
            title = spec.title + _RIGHT_ALIGN_HEADER_PAD if spec.align == "Right" else spec.title
            if spec.align != "Right" and prev_right:
                title = _AFTER_RIGHT_PAD + title
            defs.append({"title": title, "width": {"Flex": spec.flex}, "align": spec.align})
            prev_right = spec.align == "Right"
            continue
        prev_right = False
    return defs


def _visible_column_ids(
    column_order: Sequence[str] | None, hidden_columns: frozenset[str] | None
) -> list[str]:
    """The non-Name column ids actually shown, in order: `column_order`
    (`settings.DEFAULT_COLUMN_ORDER` when `None` -- a direct caller, or a
    live `fm` whose `_settings` carries no override) filtered to drop
    whatever `hidden_columns` (`settings.DEFAULT_HIDDEN_COLUMNS` when
    `None`) names, and any id this build doesn't recognize at all (a
    newer build's column, written to a settings file an older build then
    reads -- degrades the same way `settings._settings_from_dict` already
    does for a malformed field, rather than crashing on it)."""
    order = DEFAULT_COLUMN_ORDER if column_order is None else column_order
    hidden = DEFAULT_HIDDEN_COLUMNS if hidden_columns is None else hidden_columns
    return [col for col in order if col in _COLUMN_SPECS and col not in hidden]


@lru_cache(maxsize=4096)
def _cached_date_added(path_str: str, mtime: float | None) -> float | None:
    """`fs.date_added`, memoized by `(path, mtime)` -- without this,
    `_column_cell_text`'s own "date_added" branch would shell out to
    `mdls` again for every row this column paints on every render
    (`render()` rebuilds the tree from scratch every frame, covering
    every top-level node plus every expanded child), freezing a large
    folder's keyboard response the moment Date Added is ever shown.
    Keyed by `mtime` too, not just the path: a file replaced in place
    keeps its own path but gets a new `mtime`, which this treats as a
    fresh lookup rather than serving a stale Date Added from before the
    replace. Bounded (not `@cache`'s unbounded growth) so a long session
    that's shown Date Added across many large folders doesn't hold every
    path it has ever painted in memory forever."""
    return date_added(Path(path_str))


def _column_cell_text(
    node: Node,
    col_id: str,
    *,
    width_chars: float | None = None,
    tag_color_for: Callable[[Node], str | None] | None = None,
) -> str:
    """One dynamic (non-Name) column's own cell text for `node` -- the
    per-id counterpart to `_column_defs`'s per-id header, shared by
    `details_table`'s flat rows and `_tree_row_cells`'s tree rows.
    `width_chars` only narrows a date-valued column (`_DATE_COLUMN_IDS`);
    every other id ignores it. `tag_color_for` (#54) is `None` for a
    direct caller that doesn't care about tags, same as the Name cell's
    own leading dot -- the Tags column just reads back empty for every
    row then, rather than raising."""
    if col_id == "size":
        if node.is_dir:
            return human_folder_size(len(node.children) if node.children is not None else None)
        return human_size(node.size_bytes)
    if col_id == "modified":
        return human_mtime(node.mtime, width_chars=width_chars)
    if col_id == "kind":
        return human_kind(node.name, node.is_dir)
    if col_id == "created":
        return human_mtime(node.ctime, width_chars=width_chars)
    if col_id == "date_added":
        # Costs a subprocess per call on macOS, never cached onto `Node`
        # itself (`fs.date_added`'s own doc) -- reached only for a row
        # this column is actually painting, same contract every other
        # cell here already has (compute it, don't pre-fetch it).
        # `_cached_date_added` still memoizes *that* call: `render()`
        # rebuilds the tree every frame, so without a cache here a
        # visible Date Added column would shell out to `mdls` again for
        # every row on every keypress.
        return human_mtime(_cached_date_added(str(node.path), node.mtime))
    if col_id == "tags":
        return (tag_color_for(node) or "") if tag_color_for is not None else ""
    if col_id == "permissions":
        return node.permissions or ""
    return ""


def _size_sort_key(node: Node) -> tuple[bool, int]:
    """Size ascending, with a missing value (a directory's size) first."""
    return (node.size_bytes is None, node.size_bytes or 0)


def _mtime_sort_key(node: Node) -> tuple[bool, float]:
    """Modified-time ascending, with a missing value first."""
    return (node.mtime is None, node.mtime or 0.0)


def _kind_sort_key(node: Node) -> tuple[bool, str, tuple]:
    """Kind ascending (directories first, like every other column), with
    the natural (digit-aware) name as the tiebreak -- see `_natural_key` --
    so rows of one kind keep their Name order, including "file_2" before
    "file_10" rather than the reverse a plain lexicographic tiebreak
    would give."""
    return (not node.is_dir, human_kind(node.name, node.is_dir).lower(), _natural_key(node.name))


def _where_sort_key(node: Node) -> tuple[str, str]:
    """A search result's Where column (#56): its folder, then its name."""
    return (str(node.path.parent).lower(), node.name.lower())


def _created_sort_key(node: Node) -> tuple[bool, float]:
    """Created-time ascending, with a missing value first -- same shape
    as `_mtime_sort_key`, just off `Node.ctime` (#205) instead of
    `.mtime`."""
    return (node.ctime is None, node.ctime or 0.0)


def _permissions_sort_key(node: Node) -> tuple[bool, str]:
    """Permissions ascending by their own rendered string (#205's
    `Node.permissions`), with a missing value first."""
    return (node.permissions is None, node.permissions or "")


# Every column id's own sort key, by id rather than a fixed position --
# `_sort_children`/`_tree_sort_children` look a `col`'s own id up in
# `column_ids` first, then here, so reordering/hiding a column (#205)
# never has to renumber this table. "tags"/"date_added" have no entry:
# a tag's color lives behind the caller's own `tag_color_for` callback,
# not a `Node` field, and Date Added costs a subprocess per call
# (`_column_cell_text`'s own doc) -- sorting a whole folder by either
# falls back to the Name key below, same as any id this dict doesn't
# recognize at all.
_SORT_KEY_BY_ID: dict[str, Callable[[Node], tuple]] = {
    "name": _sort_key,
    "size": _size_sort_key,
    "modified": _mtime_sort_key,
    "kind": _kind_sort_key,
    "where": _where_sort_key,
    "created": _created_sort_key,
    "permissions": _permissions_sort_key,
}

# The historical fixed column order `_sort_children`/`_tree_sort_children`
# fall back to when a caller doesn't pass its own `column_ids` -- every
# existing caller (`FileManager._visible_children`'s own `_row_list` call,
# in `app.py`, not yet column-id-aware) keeps sorting exactly this way,
# matching the fixed four(+Where) columns that were the only ones that
# ever existed before #205/#206.
_DEFAULT_SORT_COLUMN_IDS: tuple[str, ...] = ("name", "size", "modified", "kind", "where")


def _sort_children(
    children: list[Node],
    col: int,
    reverse: bool,
    column_ids: Sequence[str] = _DEFAULT_SORT_COLUMN_IDS,
) -> list[Node]:
    """`children` ordered by details-table column `col` -- an index into
    `column_ids` (defaulting to the historical fixed Name/Size/Modified/
    Kind/Where order; a caller building a dynamic column list, #206,
    passes its own instead so `col`'s own id resolves against whatever is
    actually rendered at that position). Name sorts directories first
    then case-insensitive name -- the tree's own order, so the unsorted
    (`col == 0`, not `reverse`) case matches a freshly loaded folder
    exactly. Size/Modified/Created sort purely by value, with a missing
    value (a directory's size, say) sorting first; Kind sorts by its
    label, directories first, name as tiebreak."""
    col_id = column_ids[col] if 0 <= col < len(column_ids) else "name"
    key = _SORT_KEY_BY_ID.get(col_id, _sort_key)
    ordered = sorted(children, key=key)
    return list(reversed(ordered)) if reverse else ordered


def _folders_first(ordered: list[Node]) -> list[Node]:
    """`ordered` (already `col`/`reverse`-sorted) with every directory
    moved ahead of every file -- a stable partition, so `dirs`/`files`
    each keep `ordered`'s own relative order, making this a no-op on an
    already folders-first ordering (Name/Kind). See `_tree_sort_children`'s
    own doc for why a `TreeTableController` level needs this pinned on
    rather than left to the engine's own `folders_first` flag."""
    dirs = [c for c in ordered if c.is_dir]
    files = [c for c in ordered if not c.is_dir]
    return dirs + files


def _tree_sort_children(
    children: list[Node],
    col: int,
    reverse: bool,
    column_ids: Sequence[str] = _DEFAULT_SORT_COLUMN_IDS,
) -> list[Node]:
    """One `TreeTableController` level's own children (#132), `col`/
    `reverse`-ordered with directories pinned ahead of files regardless of
    column -- `_sort_children` only gives that for free on Name/Kind;
    Size/Modified/Created sort purely by value (see `_size_sort_key`/
    `_mtime_sort_key`'s own doc), which can and does interleave a
    directory in among same-magnitude files. `TreeTable`'s own
    `folders_first` flag would otherwise do exactly this, but only as
    part of the engine's own per-level re-sort -- disabled here
    (`_list_leaf`'s own `sort_override=True`, needed so Size/Modified sort
    by real value rather than cell text), so this app has to pin it back
    on itself. `column_ids` is `_sort_children`'s own -- see its doc."""
    return _folders_first(_sort_children(children, col, reverse, column_ids))


def _row_list_key(
    folder: Node,
    sort_col: int,
    sort_reverse: bool,
    filter_text: str,
    preserve_order: bool = False,
    column_ids: Sequence[str] = _DEFAULT_SORT_COLUMN_IDS,
) -> tuple:
    """Everything `_row_list`'s result depends on, for one `folder`: `folder`
    and `folder.children` themselves (not their `id()`), so a reload --
    which `load_children` always does by replacing the whole list with a
    new one, never mutating it in place -- changes this key by itself, with
    no separate cache-invalidation call needed anywhere a reload happens.
    Holding the objects (not their addresses) matters because nothing else
    keeps the *old* `children` list alive once `folder.children` is
    reassigned: with only `id()`s recorded, that old list could be freed
    and its address reused by an unrelated list before the next render,
    which would make a stale key match again by accident. See
    `_row_list_key_matches` for how this key must be compared -- never with
    plain `==`. Also `FileManager.grid_window`'s own cache key (#74): a
    window built against one `folder`/sort/filter combination is just as
    stale as a row list built against it the moment any of these change,
    since every index in it would otherwise point at a different row than
    before.

    `preserve_order` (`search._virtual_preserves_order`, #164) is part of
    the key too, not just an extra argument to `_row_list`: it is false for
    every ordinary folder, and for a virtual listing it can only flip from
    true to false, exactly once, the moment `FileManager.sort_user_set`
    first turns on -- a transition that always itself changes `sort_col`/
    `sort_reverse` the same frame (the header click that set it also picks
    a column), so this never changes without `sort_col`/`sort_reverse`
    changing right alongside it. Carried explicitly anyway rather than
    relied on implicitly, so this key's own doc stays the single place that
    has to reason about it.

    `column_ids` (#206) is part of the key for the same reason: `sort_col`
    is only ever an index into it, so a column list that reorders/hides a
    column (#205) while `sort_col` itself stays numerically the same can
    still change what that index actually sorts by -- a tuple, not a list,
    since this key must stay hashable-by-value, the same way every other
    element here already is."""
    return (folder, folder.children, sort_col, sort_reverse, filter_text, preserve_order, tuple(column_ids))


def _row_list_key_matches(a: tuple, b: tuple) -> bool:
    """Whether two `_row_list_key()` results describe the same cache entry.
    The `folder`/`children` elements are compared with `is`, never `==`:
    `Node` is a `@dataclass` with a generated field-by-field `__eq__` that
    walks `children` (an O(n) tree, not the O(1) identity check a cache
    lookup needs) and `parent` -- which points back up the tree, so `==`
    on it would recurse into this same comparison on the way up and never
    terminate. The remaining elements (sort column/direction, filter text)
    are plain values and compare normally."""
    return a[0] is b[0] and a[1] is b[1] and a[2:] == b[2:]


def _row_list(
    folder: Node,
    *,
    sort_col: int,
    sort_reverse: bool,
    filter_text: str,
    preserve_order: bool = False,
    column_ids: Sequence[str] = _DEFAULT_SORT_COLUMN_IDS,
) -> list[Node]:
    """`folder`'s children, filtered and sorted for the details table --
    memoized on `folder` itself (`Node._row_cache`, #74) so that repeating
    the same (folder, sort, filter) combination -- as happens many times a
    frame on a large folder: once from `FileManager._select_detail`/
    `_activate_detail` handling the event that just fired, again from
    `grid_leaf` painting the result -- re-sorts and re-filters at most
    once, not every time something asks. A folder with 10,000 entries made
    this the dominant per-keystroke cost before caching it (see
    `scripts/perf.py`): sorting is `O(n log n)` and used to happen two or
    three times for one arrow key. Correctness depends only on
    `_row_list_key`'s own doc -- there is no separate "invalidate the
    cache" call anywhere a reload/sort/filter change happens; a stale
    entry's key just stops matching.

    `preserve_order` (`search._virtual_preserves_order`, #164) skips the
    `_sort_children` column re-sort entirely, keeping `folder.children` in
    whatever order it already arrived in -- most-recently-used first for
    Recents, by name for a tag, both decided once by `_virtual_listing_
    worker`, never by this app-global column sort. `column_ids` (#206) is
    `_sort_children`'s own -- see `_row_list_key`'s doc for why it's part
    of the cache key too."""
    key = _row_list_key(folder, sort_col, sort_reverse, filter_text, preserve_order, column_ids)
    cached = folder._row_cache
    if cached is not None and _row_list_key_matches(cached[0], key):
        return cached[1]
    shown = _filter_children(folder.children or [], filter_text)
    rows = shown if preserve_order else _sort_children(shown, sort_col, sort_reverse, column_ids)
    folder._row_cache = (key, rows)
    return rows


def typeahead_match(children: list[Node], buffer: str, start: int) -> int | None:
    """Index into `children` (the details table's own current display
    order, `_row_list`'s result) of the first name starting with `buffer`,
    case-insensitively, searching forward from `start` -- inclusive, so a
    `start` that already matches is returned as-is -- and wrapping past the
    end back to the beginning. `None` for an empty list or an empty/
    unmatched `buffer`, same "buffer still updates, caller decides what a
    miss means" contract `quadraui`'s own
    `behaviour::typeahead::Typeahead::push` documents.

    Reimplemented here in Python, over `_row_list`'s own full (unwindowed)
    order, because `DataTable`'s own engine-side `Typeahead` only runs
    while `items_window` is unset (`primitives::data_table.rs`'s own
    `Key::Char` arm) -- true for an ordinary folder small enough to fit
    one window, where the engine's own buffer already claims every
    unmodified printable key before `_handle` ever sees one (see
    `tests/test_detail_click.py`'s own module doc). `app._type_select`
    (this function's one caller) only ever actually runs once a folder is
    big enough that `grid_leaf` virtualizes it (#74) -- there is currently
    no way to turn the engine's own native buffer off independently of
    `items_window` to make this one authoritative for every folder size,
    nor does the engine's own buffer cycle through same-letter repeats the
    way this one does (`BLOCKED_ON_UPSTREAM` on #73's own tracking)."""
    n = len(children)
    if n == 0 or not buffer:
        return None
    start = start % n
    needle = buffer.lower()
    for offset in range(n):
        idx = (start + offset) % n
        if children[idx].name.lower().startswith(needle):
            return idx
    return None


# How many rows `grid_leaf` asks for before the engine's own `RowsRequested`
# (#74) has had a chance to say how many it actually wants -- a first-guess
# window, not a hard cap: a backend that's already laid out a much taller
# table than this just asks for more immediately (within the same engine
# step that triggered this render, before anything the caller can observe),
# the same way scrolling past the end of an already-loaded window does.
# Picked to comfortably cover a typical terminal/window's details pane
# without reaching for `FileManager`'s own viewport metrics here -- a
# wrong guess only costs one extra `RowsRequested` round trip, never a
# correctness problem.
_DEFAULT_GRID_WINDOW_ROWS = 100


def details_table(
    folder: Node,
    index: int,
    *,
    children: list[Node] | None = None,
    sort_col: int = 0,
    sort_reverse: bool = False,
    selected_idx: int | None = None,
    selected_indices: list[int] | None = None,
    has_focus: bool = False,
    nerd_fonts_enabled: bool = False,
    column_overrides: list[float | None] | None = None,
    tag_color_for: Callable[[Node], str | None] | None = None,
    where_for: Callable[[Node], str] | None = None,
    empty_note: str | None = None,
    modified_width_chars: float | None = None,
    window_start: int | None = None,
    window_total: int | None = None,
    show_extensions: bool = True,
    column_order: Sequence[str] | None = None,
    hidden_columns: frozenset[str] | None = None,
) -> dict:
    """A flat data_table descriptor for one opened folder's contents, as the
    content subtree of tab `index` -- a pure dict builder with no `fm`/
    callbacks involved, kept for `--dump` and a handful of tests that want
    a flat row list directly; the running app's own list view renders
    through `_list_leaf`'s `TreeTable` instead (`grid_leaf`'s own doc).
    `children` is the rows' display order (filtered/sorted by the
    caller); defaults to `folder.children` as-is. Row order matches
    `children`, so a click/double-click/Enter `idx` maps straight back to
    the same list the caller used to build it. `sort_col`/`sort_reverse`
    only drive a `▲`/`▼` marker on the active column's title -- the
    actual ordering is `children`'s, already sorted by the caller.
    `selected_idx`/`has_focus` are only meaningful on the active tab's own
    table; passing them lets the real backends paint the current
    selection and route Up/Down/Enter here.
    `selected_indices` (#48) is the full multi-selection highlight, painted
    alongside `selected_idx` -- always `[selected_idx]` for a plain single
    selection, same as before #48 existed; `selection_mode` is always
    `"Multi"` so Ctrl/Cmd and Shift clicks, Shift+Up/Down, Ctrl/Cmd+A and
    Ctrl+Space/Insert grow it (`DataTableEvent::SelectionSet`,
    `FileManager._on_selection_set`), never fed back from a caller that
    doesn't care (`--dump`, most tests). `nerd_fonts_enabled` (`FileManager`'s own one-time-cached read of
    `QuiApp.nerd_fonts_enabled()`, see its own doc) picks whether a Nerd
    Font marker leads the Name cell: `DataRow` has no `Icon`-bearing field
    the way `Tree`/`Button` rows do, so there is no engine-side
    `Icon::resolve` to lean on here, and the ASCII fallback marker has to
    be chosen by hand instead. The marker is type-specific (`_codicon_glyph`
    -- media/PDF/JSON/code/...), and with no Nerd Font there's nothing an
    ASCII marker would say that the row's own Kind cell doesn't already
    say, so it only appears once there's an actual glyph to show.
    `column_overrides` is the same list `_on_column_resized`
    builds from a real divider-drag (`DataTableEvent::ColumnResized`'s own
    doc: "App should update `column_overrides[col]`") -- one entry per
    column, `None` leaving that column's own `width` spec (the `Flex`
    ratios below) in effect, a `float` pinning it to that many surface
    units instead. A caller passes the painted tab's own list
    (`Model.tab_column_overrides` is per-tab) -- defaults to no overrides
    at all for a direct
    caller (`--dump`, a test) that never passes one. `tag_color_for` (#54)
    is `FileManager._tag_color_for`, or `None` for a direct caller that
    doesn't care about tags -- when given, it leads the Name cell with
    `_tag_dot_span`'s colored dot for whichever child carries a Finder tag,
    same no-op-when-`None`-per-row story `_NullTagReader` already gives a
    real caller on a platform with no tags to show. `where_for` (#56) adds
    a fifth, Where column -- a search tab's results come from many folders
    -- and `empty_note` replaces the "(empty folder)" placeholder (a search
    with no hits isn't an empty folder). `modified_width_chars` is how many
    character cells (the backend's native unit) the Modified column
    actually has to paint into right now -- `_modified_column_width_cells`,
    or `None` for a direct caller (`--dump`, most tests) that doesn't care
    how the date narrows; see `fmt.human_mtime`'s own doc for what it does
    with that number. `window_start`/`window_total` (#74) are virtualized-
    window bookkeeping: when both are given, `children` is only the loaded
    *slice* starting at `window_start` (not the whole filtered/sorted
    list), and the returned descriptor carries an `items_window` the
    engine uses to treat `selected_idx` and every row index in its own
    events as absolute indices into `window_total` rows, requesting more
    of them (`RowsRequested`) as the user scrolls or moves the cursor past
    what's loaded -- see `FileManager._on_rows_requested`. `None` for a
    direct caller (`--dump`, most tests) means no virtualization: `children`
    is the whole list, same as before this existed. `show_extensions`
    (#75) off hides a file's extension in its Name cell (`_display_name`)
    except where `_extension_collisions` says a sibling would otherwise
    display identically -- collisions are checked against `folder.children`
    as a whole, not just `children`/the painted window, so a collision
    with a row the filter/virtualization hid from this call still keeps
    its extension rather than momentarily losing it. A row for a `Node`
    with `hidden=True` (shown at all only because `Model.show_hidden` was
    on when it was loaded, see `fs.load_children`) paints `"decoration":
    "Muted"`, the same dim-text treatment the empty/no-matches placeholder
    rows above already use, so a shown dotfile/hidden entry reads as
    secondary rather than identical to an ordinary row.

    `column_order`/`hidden_columns` (#205/#206) pick which non-Name
    columns actually show, and in what order -- `settings.
    DEFAULT_COLUMN_ORDER`/`DEFAULT_HIDDEN_COLUMNS` (Size, Modified, Kind,
    in that order; everything else hidden) for a direct caller that
    doesn't pass either, which paints exactly the same three columns, in
    the same order, this function always has. `sort_col`/`column_overrides`
    are both positions into the resulting column list (Name first, then
    every visible id in `column_order`, then Where last when `where_for`
    is given), not a fixed Name/Size/Modified/Kind/Where position any
    more -- see `_visible_column_ids`/`_column_defs`."""
    table_id = f"fm:grid:{index}"
    column_ids = ["name", *_visible_column_ids(column_order, hidden_columns)]
    if where_for is not None:
        column_ids.append("where")
    columns = _column_defs(column_ids)
    if 0 <= sort_col < len(columns):
        arrow = "▼" if sort_reverse else "▲"
        columns[sort_col] = {**columns[sort_col], "title": f"{columns[sort_col]['title']} {arrow}"}

    all_children = folder.children or []
    shown = all_children if children is None else children
    if not shown:
        if folder.load_error:
            # `details_pane` shows `unreadable_leaf` instead; this only
            # covers a direct caller (the `--dump` path).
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
        collisions = _extension_collisions(all_children)
        rows = []
        for child in shown:
            display_name = _display_name(child, show_extensions=show_extensions, collisions=collisions)
            # No trailing "/" -- real Finder/Explorer/Nautilus details
            # grids don't paint one either; a folder row is already
            # distinguished by the Kind cell and (with a Nerd Font) its
            # own folder glyph.
            if nerd_fonts_enabled:
                # A type-specific marker (media/PDF/JSON/code/...), not just
                # folder-or-file -- see `_codicon_glyph`.
                name = f"{_codicon_glyph(child)} {display_name}"
            else:
                name = display_name
            dot = _tag_dot_span(tag_color_for(child)) if tag_color_for is not None else None
            name_spans = [dot] if dot is not None else []
            name_spans.append({"text": name, "fg": None, "bg": None})
            cells = [{"spans": name_spans}]
            for col_id in column_ids[1:]:
                width = modified_width_chars if col_id == "modified" else None
                cells.append(
                    _styled_text(_column_cell_text(child, col_id, width_chars=width, tag_color_for=tag_color_for))
                )
            row = {"cells": cells}
            if child.hidden:
                row["decoration"] = "Muted"
            rows.append(row)

    overrides = _padded_overrides(column_overrides, len(columns))
    result = {
        "id": table_id,
        "columns": columns,
        "rows": rows,
        "selected_idx": selected_idx,
        "selected_indices": selected_indices or [],
        # Multi mode (#48) always -- Ctrl/Cmd and Shift clicks, Shift+Up/
        # Down, Ctrl/Cmd+A and Ctrl+Space/Insert only grow a multi-selection
        # under it; a plain click/arrow-key move still collapses to one row
        # regardless, same as before this existed (`RowSelected`'s own doc).
        "selection_mode": "Multi",
        "has_focus": has_focus,
        # Reserve a 1-cell margin so the TUI focus ring lands on that border
        # instead of overwriting the header/first column/last row -- same
        # fix as `TreeStyle.bordered` (JDonaghy/quadraui#2447).
        "bordered": True,
        # Zebra-stripe every other body row with the theme's own alternate
        # background (JDonaghy/quadraui#2448) -- every backend honours it;
        # a 16-color terminal rounds the stripe back to the row's own
        # color and simply drops it, nothing this app needs to branch on.
        "striped": True,
        "column_overrides": overrides,
    }
    if window_start is not None and window_total is not None:
        result["items_window"] = {"start": window_start, "total": window_total}
    return result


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
# arbitrarily large file ever gets read and painted. Neither this nor
# `unreadable_leaf` above can use the typed `quadraui.app.TextDisplay` node
# builder: it doesn't expose `auto_scroll`/`scroll_offset` yet, so both stay
# raw wire dicts.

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
    `fallback_text` (`preview_leaf`'s image branch -- shown whenever the
    live backend can't paint real pixels in its place: a corrupt file or
    an unsupported raster format on any backend, or -- on the TUI -- a
    backend build/terminal that hasn't confirmed Kitty-protocol graphics
    support). `byte_count` overrides `node.size_bytes` only when the
    caller already read a truncated sample and wants to report exactly
    what it read, not the file's full on-disk size -- `preview_lines` is
    the only caller that ever passes it; the image branch never does, since
    it never reads the file into Python at all."""
    size = human_size(node.size_bytes if node.size_bytes is not None else byte_count)
    return f"{size} · {mime or 'binary'}"


# `image/svg+xml` is excluded from `preview_leaf`'s image branch below --
# it's valid UTF-8 XML text (`_looks_binary` already says so), and quadraui's
# `Image` primitive decodes raster formats, not vector ones, so routing it
# through there would trade today's actual markup preview for a plain
# fallback placeholder. Every other `image/*` MIME type is a raster guess
# worth trying -- an unsupported one just shows `fallback_text` instead of
# painting anything, never raises (verified against both a corrupt file and
# a missing path). `is_raster_image` (`..icons`) makes this same call for
# `icon_grid_table`'s own tiles and `gallery.py`'s filmstrip, so the
# exclusion itself lives there, not as a constant of this module's own.


def _with_metadata(rows: list[dict], node: Node, capacity: int) -> list[dict]:
    """`rows` plus a blank separator and `preview_content.metadata_lines`'s
    own Kind/Size/Created/Modified block, capped back to `capacity` --
    metadata simply falls off the end (same as a truncated content row
    would) once `rows` alone already fills the pane; it never grows the
    preview past what `capacity` allows."""
    meta = preview_content.metadata_lines(node)
    if not meta:
        return rows[:capacity]
    return (rows + [_styled_text("")] + meta)[:capacity]


def preview_lines(node: Node | None, *, capacity: int) -> list[dict]:
    """Styled-text lines for the preview pane: no selection or a non-regular
    file (pipe/socket/device -- opening one of those can block or hang) gets
    a short hint; a directory gets `preview_content.folder_summary_lines`
    (item count, shallow size, first ~20 children, #84); a zip/tar gets
    `preview_content.archive_entry_lines`; a binary/undecodable file gets a
    one-line "N bytes · <type>" placeholder; a text file gets its content,
    syntax-highlighted when `preview_content.highlighted_lines` finds a
    lexer for it (the optional `preview`/pygments extra), truncated (by
    bytes read, and again to `capacity` lines) so an arbitrarily large file
    never has to be painted in full. Every branch ends with
    `_with_metadata`'s own Kind/Size/Created/Modified block under the
    content. `capacity` is always at least 1, so there is room for a lone
    truncation marker even against a one-row pane."""
    if node is None:
        return [_styled_text("No file selected.")]
    capacity = max(1, capacity)
    if node.is_dir:
        rows = preview_content._cap_rows(preview_content.folder_summary_lines(node), capacity)
        return _with_metadata(rows, node, capacity)
    if not node.path.is_file():
        return [_styled_text("Not a regular file.")]
    kind = preview_content.archive_kind(node.name)
    if kind is not None:
        archive_rows = preview_content.archive_entry_lines(node.path, kind, capacity=capacity)
        if archive_rows is not None:
            return _with_metadata(archive_rows, node, capacity)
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
        mime, _encoding = mimetypes.guess_type(node.name)
        placeholder = [_styled_text(_size_kind_placeholder(node, mime, len(data)))]
        return _with_metadata(placeholder, node, capacity)
    text = data.decode("utf-8", errors="replace")
    lines = text.splitlines() or [""]
    line_truncated = len(lines) > capacity
    needs_marker = byte_truncated or line_truncated
    # Only steal a content row for the truncation marker when there isn't
    # already a free one below the last line -- otherwise `capacity` rows
    # of a file that just barely overflowed its byte cap would lose a line
    # it didn't need to.
    shown = capacity - 1 if (needs_marker and len(lines) >= capacity) else min(capacity, len(lines))
    highlighted = preview_content.highlighted_lines(
        text, node.name, truecolor=preview_content.supports_truecolor()
    )
    if highlighted is not None and len(highlighted) >= len(lines):
        rows = highlighted[:shown]
    else:
        rows = [_styled_text(line) for line in lines[:shown]]
    if needs_marker:
        rows.append(_styled_text("… (truncated)"))
    return _with_metadata(rows, node, capacity)


def _image_fallback_text(node: Node, mime: str) -> str:
    """`_size_kind_placeholder`'s own one-line text, plus (on its own
    paragraph, so the short placeholder line reads the same as before this
    ever carried more) the Kind/Size/Created/Modified/Dimensions metadata
    block -- `image_dimensions` reads just the file's own header bytes, no
    decode, so this costs nothing beyond what `_size_kind_placeholder`
    already did."""
    placeholder = _size_kind_placeholder(node, mime)
    dimensions = preview_content.image_dimensions(node.path)
    meta = preview_content.metadata_lines(node, dimensions=dimensions)
    if not meta:
        return placeholder
    meta_text = "\n".join(span["spans"][0]["text"] for span in meta)
    return f"{placeholder}\n\n{meta_text}"


def preview_leaf(node: Node | None, *, capacity: int, id: str = "fm:preview"):
    """The layout-tree leaf for the preview pane. A raster image (any
    `image/*` MIME type except `image/svg+xml`, see `icons.raster_image_mime`'s
    own doc) gets a typed `quadraui.app.Image` node pointed straight at
    the file (JDonaghy/quadraui#3090) -- a real decoded picture on every
    native backend, and, on the TUI, a real picture too when the live
    terminal has confirmed Kitty-protocol graphics support (JDonaghy/
    quadraui#2576/#3224; Kitty, Ghostty), degrading to `_image_fallback_text`
    (the binary-file placeholder `preview_lines` already shows for one,
    plus the metadata block, #84) on a terminal that hasn't -- this module
    never branches on which; the backend picks per `_size_kind_placeholder`'s
    own doc. `Image` has no events of its own (`quadraui::Image` is
    `non_interactive!`), so there is no callback to wire here the way
    `grid_leaf`'s `IconGrid` needs one.
    Everything else gets the existing read-only raw `text_display` of
    `preview_lines(node, capacity=capacity)`, pinned to the head of the
    file (`auto_scroll: False`, `scroll_offset: 0`) rather than its
    default tail-follow behavior -- `TextDisplay`'s own node builder has
    no field for either, so that branch stays a dict (this module's own
    doc). `id` defaults to the side preview pane's own widget id
    (`app.py`'s `_refresh_preview`, the only caller before #129);
    gallery's own large preview (`views/gallery.py`) passes a second,
    distinct id so both can be painted in the same frame without a
    duplicate-widget-id collision."""
    mime = raster_image_mime(node) if node is not None and not node.is_dir and node.path.is_file() else None
    if mime is not None:
        return Image(
            str(node.path),
            id=id,
            fit="Contain",
            fallback_text=_image_fallback_text(node, mime),
            intrinsic_size=raster_image_dimensions(node),
        )
    return {
        "id": id,
        "text_display": {
            "id": id,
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
# a typed `StatusBar` -- the same left/right-segment primitive the bottom
# status bar already uses -- rather than `text_display`, because a
# `StatusBarSegment` can carry an `action_id`: the close control is just a
# segment with one set, and `on_segment_click` fires with it directly, same
# mechanism a closable tab's × already relies on for its own `TabClosed`.
# No bespoke hit-testing or widget needed.

PREVIEW_HEADER_CLOSE_ACTION = "fm:preview:close"
_PREVIEW_NAME_MAX_CHARS = 40  # upper bound; the header leaf tightens this per the column's own width
_PREVIEW_HEADER_RESERVED_CELLS = 2 + 3  # MIN_GAP_CELLS + " × " -- see the header leaf's own doc

# `padding`/`gap` are wire keys siblings of a node's own key (`{"split":
# {...}, "padding": 8.0, "gap": 8.0}`, not nested inside it) -- a shape the
# typed `Split` node builder's own parameters don't cover. Every split that
# carries one still stays a typed `Split`, by mutating the built `Node`'s
# own `layout` dict after construction instead (see `preview_pane`/
# `app.py`'s own `_render`): `quadraui.app.runtime._walk` merges a `Node`'s
# `layout` onto its built wire dict as sibling keys, the same mechanism
# `quadraui.app.nodes._sized` already uses for `size`/`min`/`max`. Every
# value is "surface-native pixels": rounded up to a whole pixel on a real
# pixel backend, and to whole terminal cells on the TUI, against the
# engine's own 8x16 nominal-cell-size fallback. Horizontal only --
# `app.py`'s own `_BODY_PADDING` zeroes the vertical half of `fm:split`'s
# own padding; there's no vertical `gap`/`padding` left anywhere in this
# app any more (every chrome bar that used to need one is a `Column`
# child now, sized by `_fixed_size_px` below instead, not a `Split` pane).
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


def toolbar_px(fm) -> int:
    """Fixed height of the toolbar (address bar) row: one chrome row on the
    TUI; on a real native window half again as tall, so the buttons and title
    get Finder-style vertical breathing room instead of sitting edge to edge
    with the content below."""
    from . import chrome

    if chrome.unified_toolbar(fm) or chrome.hoisted_toolbar(fm):
        return 0  # the toolbar moved up into the title-bar row / its own full-width row
    return hoisted_toolbar_px(fm)


def hoisted_toolbar_px(fm) -> int:
    """The toolbar row's own height (see `toolbar_px`): one chrome row on the
    TUI, half again as tall on a native window."""
    base = _fixed_size_px(fm._chrome_line_height, fm._line_height)
    return int(base * 1.5) if fm.pixel_badges else base


def title_row_px(fm) -> int:
    """Height of the window's top (menu) row: one chrome row on the TUI; on a
    native window with the unified title-bar toolbar twice that (traffic
    lights, buttons and search all sit on it, Finder-style); on any other
    native window half again as tall, so the menu labels are not cramped
    against the title bar and the toolbar below."""
    from . import chrome

    base = _fixed_size_px(fm._chrome_line_height, fm._line_height)
    if chrome.unified_toolbar(fm):
        return base * 2
    return int(base * 1.5) if fm.pixel_badges else base


def bottom_row_px(fm) -> int:
    """Height of each bottom bar (path bar, status line): one chrome row on
    the TUI; on a native window half again as tall, so the two bars don't
    sit edge to edge against each other and the content above."""
    base = _fixed_size_px(fm._chrome_line_height, fm._line_height)
    return int(base * 1.5) if fm.pixel_badges else base


def _fixed_size_px(value: float, line_height: float) -> int:
    """A `Column`/`Row` child's `size={"Fixed": px}` is typed `u16` and
    read by the engine as a nominal *wire pixel* count, quantised the
    same "surface-native pixels" way `padding`/`gap` are (`_quantise_cols`'s
    own doc) -- it is **not** already in the viewport's own vertical unit
    the rest of this app measures rows in (`line_height`/
    `chrome_line_height`/`self.height`), confirmed empirically: asking
    for one row with a bare `{"Fixed": 1}` on the TUI painted only a
    sliver, not a whole row (1 wire pixel is nowhere near the engine's
    own 16px nominal row height). `value` is already in that row unit --
    a bare `1.0` is one TUI row, `fm._chrome_line_height` is one chrome
    row, `3 * fm._line_height` is three plain rows -- and this converts
    it the other way: unchanged on a real pixel backend (`line_height >
    1.0`, where a "row-equivalent" already *is* a wire pixel count),
    scaled up by the engine's own 16px nominal row height on the TUI,
    where it's a bare row count instead."""
    if line_height > 1.0:
        return round(value)
    return round(value * _NOMINAL_CELL_PX_HEIGHT)


# Spacing scale (nominal wire px) for the gallery/inspector's own padding and
# gaps. Quantised by the engine to the nearest cell on the TUI (0 rows below
# ~6px, 1 row from 8px up), so one constant gives airy native spacing and a
# sensible 0/1-cell TUI one. Deliberately *not* used to change
# `_PANE_PADDING_PX`/`_PANE_GAP_PX`, which `_grid_pane_width_cells` assumes
# are equal.
_SPACE_XS = 4.0
_SPACE_SM = 8.0
_SPACE_MD = 12.0
_SPACE_LG = 16.0


def _middle_ellipsize(name: str, max_chars: int) -> str:
    """`name` capped to `max_chars`, cut in the *middle* ("IMG_20210…237.jpg")
    so the tail -- the extension, the distinguishing last digits -- survives,
    unlike `_ellipsize`'s head-only cut."""
    if len(name) <= max_chars:
        return name
    if max_chars <= 1:
        return name[:max_chars]
    keep = max_chars - 1
    tail = keep // 2
    head = keep - tail
    return name[:head] + "…" + (name[-tail:] if tail else "")


def _wrap_name(name: str, width: int, max_lines: int) -> list[str]:
    """`name` hard-wrapped into at most `max_lines` lines of `width`
    characters (Finder wraps a long file name in its inspector rather than
    truncating it). A name still too long for `max_lines` has its *last*
    line middle-ellipsized, so the extension survives."""
    width = max(1, width)
    lines = [name[i : i + width] for i in range(0, len(name), width)] or [""]
    if len(lines) <= max_lines:
        return lines
    head = lines[: max_lines - 1]
    rest = name[width * (max_lines - 1) :]
    return head + [_middle_ellipsize(rest, width)]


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
    return node.name, human_size(node.size_bytes), human_mtime(node.mtime)


# --- fm-dependent pane assembly -----------------------------------------------
#
# `fm` is a live `FileManager` instance. These read its live state (the
# active tab, selection, filter/sort, measured metrics) the same way the
# `FileManager` methods they were moved from always did.

# `bordered: True` on the data_table reserves this many cells on every
# edge of its own viewport for the decorative frame, same as
# `sidebar._TREE_BORDER_INSET` does for the tree.
_TABLE_BORDER_INSET = 1.0


def _quantise_divider(char_width: float) -> float:
    """What one fixed-width divider/border cell (a drag-handle column, or
    `_TABLE_BORDER_INSET`'s own frame row) costs in the viewport's native
    unit: one TUI column on the TUI (`char_width <= 1.0`), or one
    character's worth of pixels on a real pixel backend -- the same
    "surface-native pixels, quantised to a whole TUI column otherwise"
    story `_quantise_cols` tells for `padding`/`gap`, just for a quantity
    that is already exactly one cell rather than a `px` constant to
    convert. A flat `1.0` (this function's own earlier shape) undercounts
    by roughly `char_width` pixels per divider on a pixel backend, which
    both callers below need to not do: `_grid_pane_width_cells` would
    overestimate the remaining pane width, and the border inset in
    `_modified_column_width_cells` would overestimate the interior --
    both in the unsafe direction for a value that must never overestimate
    (see `_grid_pane_width_cells`'s own doc)."""
    return 1.0 if char_width <= 1.0 else char_width


def _grid_pane_width_cells(fm) -> float:
    """Approximate width (character cells on the TUI; the backend's
    native unit -- pixels -- elsewhere) of the active tab's own details
    pane -- the box `grid_leaf`'s `data_table` is laid out in, before that
    table's own `bordered` inset. Mirrors how `app._render` nests
    `fm:split` (sidebar | details-and-preview) and `fm:detail_split`
    (details | preview): each internal split boundary costs one fixed
    divider cell (the drag-handle widget, `_quantise_divider`) plus one
    `gap` cell, and the body's own two outer edges cost one `padding` cell
    each. `_PANE_PADDING_PX` and `_PANE_GAP_PX` are equal (`8.0`), so
    padding, gap and the divider all quantise to the same cost here
    regardless of which actually applies at a given edge, which is what
    makes this formula not need to branch on *which* edge is which.

    Only ever used to pick a Modified-column date tier the engine's own
    cell-overflow clipping won't truncate (`_modified_column_width_cells`
    below, which also converts this pixel-or-column width to a character
    count) -- unlike `preview_column_width_cells`'s own budget for an
    ellipsis point, this must never *overestimate*, since that would risk
    picking a tier too wide to actually fit; underestimating only picks a
    narrower tier a little earlier than strictly necessary, which is
    harmless."""
    inset = _quantise_cols(_PANE_PADDING_PX, fm._char_width)
    divider = _quantise_divider(fm._char_width)  # one drag-handle cell per internal split boundary
    body_width = max(1.0, fm._viewport_width - 2 * inset)
    if fm.sidebar_visible:
        remainder = (1.0 - fm.ratio) * max(1.0, body_width - divider - inset)
    else:
        remainder = body_width
    if second_pane_open(fm):
        return max(1.0, second_pane_ratio(fm) * max(1.0, remainder - divider - inset))
    return remainder


def second_pane_open(fm) -> bool:
    """Whether the detail split has a second pane at all right now: the
    side preview, Get Info, or the gallery inspector."""
    from . import inspector

    return fm.preview_visible or fm.info_panel_open or inspector.shown(fm)


def second_pane_ratio(fm) -> float:
    """The listing's share of the detail split: the gallery inspector's own
    (non-persisted) ratio while it is the second pane, else `preview_ratio`."""
    from . import inspector

    if inspector.shown(fm):
        return fm._gallery_inspector_ratio
    return fm.preview_ratio


def _flex_column_width_cells(
    fm, *, weights: Sequence[float], col_index: int, overrides: Sequence[float | None]
) -> float:
    """How many *character cells* the column at `col_index` of `weights`'s
    own `Flex` pool actually has to paint into right now --
    `overrides[col_index]` if the user has dragged that column to a
    pinned width, else that column's own share of `_grid_pane_width_cells`'s
    pool (any *other* pinned column's own width comes out of that pool
    first, same as a real divider drag narrows every column next to it).
    The shared math `_modified_column_width_cells` (the live grid's fixed
    Name/Size/Modified/Kind[/Where] case) and `_date_column_widths_by_id`
    (#206's own dynamic, settings-driven column list) both reduce to --
    neither has to re-derive it, just its own `weights`/`col_index`.

    `_grid_pane_width_cells` and `overrides` are both in the viewport's
    own native unit: TUI columns on the TUI (`fm._char_width <= 1.0`),
    but pixels on a real pixel backend (`QuiApp.viewport()`'s own doc).
    Everything in between stays in that native unit -- the border inset
    and the one-divider-per-column-gap both go through `_quantise_divider`
    so they're never a whole pixel short when `_grid_pane_width_cells`'s
    own pixel total is -- and only the final result is converted to a
    character count, by dividing by `fm._char_width` once, right before
    returning. Skipping that last division (comparing a pixel count
    against `len()` directly) is exactly the TUI-only bug this converts
    away from: a ~150px column would read as "150 chars" wide, the widest
    date tier would always "fit", and the engine would truncate it
    mid-value on every native backend -- see `_grid_pane_width_cells`'s
    own doc for why underestimating the character count here is always
    safe, same as underestimating the pixel width was."""
    pinned = overrides[col_index] if col_index < len(overrides) else None
    if pinned is not None:
        width = max(1.0, float(pinned))
    else:
        fixed_total = sum(ov for ov in overrides if ov is not None)
        flex_total = sum(w for w, ov in zip(weights, overrides) if ov is None)
        divider = _quantise_divider(fm._char_width)
        border_inset = divider * _TABLE_BORDER_INSET
        interior = max(0.0, _grid_pane_width_cells(fm) - 2 * border_inset)
        content = max(0.0, interior - (len(weights) - 1) * divider - fixed_total)
        if flex_total <= 0:
            width = max(1.0, content)
        else:
            width = max(1.0, content * (weights[col_index] / flex_total))
    if fm._char_width > 1.0:
        return max(1.0, width / fm._char_width)
    return width


# The fixed Name/Size/Modified/Kind weights `_modified_column_width_cells`
# itself (not the dynamic, settings-driven column list) always assumes --
# Modified is always at `_MODIFIED_COLUMN_INDEX` in this one fixed list,
# same position it's always held since before #205/#206 existed. Derived
# from `_COLUMN_SPECS` itself (Size/Modified/Kind's own weights), not a
# second hand-typed `1.0, 1.5, 1.2` tuple, so the two can never drift
# apart the way the old single fixed tuple never could either.
_FIXED_COLUMN_FLEX_WEIGHTS = (
    _NAME_COLUMN_FLEX_WEIGHT,
    _COLUMN_SPECS["size"].flex,
    _COLUMN_SPECS["modified"].flex,
    _COLUMN_SPECS["kind"].flex,
)
_MODIFIED_COLUMN_INDEX = 2

# Native (pixel) window: Name gets the lion's share and Kind enough for
# "Apple Diskimage Document", Finder-style; the TUI weights above are tuned
# for a character grid and stay as they are.
_NATIVE_COLUMN_WEIGHTS = {"name": 2.8, "size": 0.8, "modified": 1.1, "kind": 2.2}


def use_native_column_weights() -> None:
    """Switch the process to the native weights. Called once, right before
    `run_native`, so every width computation (`_column_defs` and the
    `_modified_column_width_cells` budget alike) agrees; never called by the
    TUI or the headless test harness."""
    global _NAME_COLUMN_FLEX_WEIGHT, _FIXED_COLUMN_FLEX_WEIGHTS
    global _RIGHT_ALIGN_HEADER_PAD, _AFTER_RIGHT_PAD, _CELL_PADDING_X
    _RIGHT_ALIGN_HEADER_PAD = ""  # the engine's cell padding replaces the text pads
    _AFTER_RIGHT_PAD = ""
    _CELL_PADDING_X = _NATIVE_CELL_PADDING_X
    _NAME_COLUMN_FLEX_WEIGHT = _NATIVE_COLUMN_WEIGHTS["name"]
    for col_id in ("size", "modified", "kind"):
        _COLUMN_SPECS[col_id] = dataclasses.replace(_COLUMN_SPECS[col_id], flex=_NATIVE_COLUMN_WEIGHTS[col_id])
    _FIXED_COLUMN_FLEX_WEIGHTS = (
        _NAME_COLUMN_FLEX_WEIGHT,
        *(_COLUMN_SPECS[c].flex for c in ("size", "modified", "kind")),
    )


def _modified_column_width_cells(
    fm, *, extra_column: bool, overrides: list[float | None] | None = None
) -> float:
    """How many *character cells* the Modified column actually has to
    paint into right now, assuming the fixed Name/Size/Modified/Kind[/
    Where] column list every caller of this function still paints
    (`_FIXED_COLUMN_FLEX_WEIGHTS`/`_MODIFIED_COLUMN_INDEX`) -- a thin,
    backward-compatible wrapper over `_flex_column_width_cells`'s own
    general math. `extra_column` is `True` for a search tab's own fifth
    (Where) column (#56), which shares the same pool. Feeds `fmt.
    human_mtime`'s own `width_chars`, which compares it against `len()`
    of a candidate date string -- a *character* count on every backend,
    never pixels. `overrides` is the painted tab's own pinned widths
    (`Model.tab_column_overrides[index]`); `None` reads the active tab's
    (`fm.column_overrides`).

    A caller whose column list is actually dynamic (#206's own settings-
    driven order/visibility, `_list_leaf`) reaches for
    `_date_column_widths_by_id` instead -- that one keys off a column's
    own id, found at whatever position it currently sits at, rather than
    this function's permanently-fixed `_MODIFIED_COLUMN_INDEX`."""
    overrides = list(fm.column_overrides if overrides is None else overrides)
    weights = list(_FIXED_COLUMN_FLEX_WEIGHTS)
    if extra_column:
        overrides.append(getattr(fm, "_where_width", None))
        weights.append(_WHERE_FLEX_WEIGHT)
    return _flex_column_width_cells(fm, weights=weights, col_index=_MODIFIED_COLUMN_INDEX, overrides=overrides)


def _date_column_widths_by_id(
    fm, column_ids: Sequence[str], overrides: Sequence[float | None]
) -> dict[str, float]:
    """`{"modified": width_chars, "created": width_chars}` for whichever
    of `_DATE_COLUMN_IDS` actually appears in `column_ids` (Name first,
    then every currently-visible id, in order, #206) -- the settings-
    driven generalization of `_modified_column_width_cells`'s own fixed-
    position math: `column_ids.index(col_id)` finds each date column's
    *current* position instead of a hardcoded one, so a column that gets
    reordered, or hidden and shown again, still narrows right. `overrides`
    is `column_ids`-shaped (one entry per id, `None` for an unpinned one);
    `_list_leaf` builds that list straight from the tab's own id-keyed
    `Model.tab_column_overrides` dict (#206), one `.get(col_id)` per
    entry in `column_ids`, so it is always exactly this shape already --
    no separate padding/truncating step needed the way a positional list
    sized for the old fixed four columns would have."""
    weights = [_column_flex_weight(col_id) for col_id in column_ids]
    widths: dict[str, float] = {}
    for col_id in _DATE_COLUMN_IDS:
        if col_id in column_ids:
            widths[col_id] = _flex_column_width_cells(
                fm, weights=weights, col_index=column_ids.index(col_id), overrides=overrides
            )
    return widths


def _padded_overrides(overrides: Sequence[float | None] | None, count: int) -> list[float | None]:
    """`overrides` (`None` treated as empty) resized to exactly `count`
    entries: padded with `None` (unpinned) when shorter, truncated when
    longer. `Model.tab_column_overrides[index]` (`app.py`) is still sized
    for the old fixed four columns, never the dynamic, settings-driven
    list #206 adds -- every one of this module's own column-list builders
    pads/truncates through here rather than indexing the raw stored list
    directly, so a custom column count never over/under-runs it."""
    padded = list(overrides or [])
    return (padded + [None] * count)[:count]


def _grid_window(fm, key: tuple, total: int, focus_idx: int | None) -> tuple[int, int]:
    """`(start, count)` of the active tab's own virtualized window (#74):
    `fm.model.grid_window`'s own slice if it's still for this exact `key`
    (see `_row_list_key`'s own doc for what invalidates it), else a fresh
    default window from the top. Re-centered on `focus_idx` (the selected
    row's own absolute index, or `None`) only when `focus_idx` has
    *changed* since the cached window was last built -- not merely because
    it now falls outside that window. Without that distinction, a window
    the engine itself just moved via `RowsRequested` (`FileManager.
    _on_rows_requested` stores the selection it was built against the same
    way) would get overridden right back onto the stale selection on the
    very next render, since a real selection that's miles from the current
    scroll position is the normal case once a user scrolls a large folder
    away from it -- the main reason to virtualize at all. The keyboard
    path still works: the engine's own `RowSelected` for an Up/Down/Home/
    End/PageUp/PageDown keypress (`FileManager._focus_grid` is what gives
    the grid real engine focus for this from frame one) reaches
    `FileManager._select_detail` the same way a click does, changing
    `focus_idx` itself, which this *does* still chase. Clamped to stay in
    range against `total` throughout -- a sort/filter change can shrink
    `total` out from under a window that's otherwise still valid for the
    same `key` (narrowing a filter while scrolled near the bottom, say)."""
    cached = fm.model.grid_window
    if cached is not None and _row_list_key_matches(cached[0], key):
        start, count, last_focus = cached[1], cached[2], cached[3]
    else:
        start, count, last_focus = 0, min(total, _DEFAULT_GRID_WINDOW_ROWS), None
        fm._grid_scroll = None  # a different listing: the old scroll row means nothing
    if (
        focus_idx is not None
        and focus_idx != last_focus
        and not (start <= focus_idx < start + count)
    ):
        start = max(0, focus_idx - count // 2)
    start = max(0, min(start, total - 1))
    count = max(1, min(count, total - start))
    start, count = _grow_window(start, count, total, (focus_idx, fm._grid_scroll))
    fm.model.grid_window = (key, start, count, focus_idx)
    return start, count


# Rows kept loaded ahead of (and behind) the selection and the scroll
# position, and the most rows one window may grow to before it re-centres.
_WINDOW_MARGIN = 100
_WINDOW_MAX_ROWS = 500


def _grow_window(start: int, count: int, total: int, anchors: tuple) -> tuple[int, int]:
    """Widen `start`/`count` so `_WINDOW_MARGIN` rows stay loaded on each
    side of every anchor (the selected row, the first visible row).

    The list's `TreeTable` only ever scrolls, or moves its cursor, over
    the rows it has *loaded*: it asks for more (`RowsRequested`) only once
    the scroll position has already passed the loaded edge, which it can't
    do on its own -- so a folder of more than one window of entries stopped
    dead at the window's last row, for the wheel and the arrow keys alike.
    Loading ahead of where the user is keeps the edge out of reach. A window
    that has grown past `_WINDOW_MAX_ROWS` (a long scroll) is cut back to
    the rows around the newest anchor so a frame stays cheap."""
    for anchor in anchors:
        # An anchor outside the loaded rows is stale (a selection the user has
        # scrolled far away from): it must not drag the window back to it.
        if anchor is None or not start <= anchor < start + count:
            continue
        lo = max(0, anchor - _WINDOW_MARGIN)
        hi = min(total, anchor + _WINDOW_MARGIN)
        end = start + count
        start = min(start, lo)
        end = max(end, hi)
        count = end - start
    if count > _WINDOW_MAX_ROWS:
        anchor = next((a for a in reversed(anchors) if a is not None), start)
        start = max(0, min(anchor - _WINDOW_MAX_ROWS // 2, total - _WINDOW_MAX_ROWS))
        count = min(_WINDOW_MAX_ROWS, total - start)
    return start, count


def _tree_columns(column_ids: Sequence[str], overrides: Sequence[float | None] | None = None) -> list[dict]:
    """The `TreeTableController`'s own `columns` for `column_ids` (Name
    first, then every currently-visible id, in order, then Where last
    when present -- `_list_leaf`'s own doc) -- the same per-id defs
    `details_table` paints (`_column_defs`), minus its own manual ▲/▼
    title marker: that marker only exists there because the raw
    `data_table` dict never carries a `sort` field at all (see
    `details_table`'s own doc) -- `_list_leaf`'s `TreeTable` call passes
    `sort=` instead, and the engine paints the header's own sort arrow
    from that directly, so baking a second one into the title here would
    just double it up.

    `overrides` is the painted tab's own pinned widths, one per entry of
    `column_ids` (`None` for unpinned) -- `_list_leaf` builds that list
    straight off the tab's own id-keyed `Model.tab_column_overrides` dict
    (#206) before calling this, already exactly this shape, same as
    `_date_column_widths_by_id` requires. A pinned column paints at
    exactly that width in the viewport's native unit (`{"Native": w}`,
    the same unit `ColumnResized` reports), every other column keeps its
    Flex share of what's left."""
    columns = _column_defs(column_ids)
    for column, width in zip(columns, overrides or []):
        if width is not None:
            column["width"] = {"Native": float(width)}
    return columns


def _tree_row_cells(
    node: Node,
    *,
    column_ids: Sequence[str],
    collisions: frozenset[str],
    show_extensions: bool,
    tag_color_for: Callable[[Node], str | None] | None,
    where_for: Callable[[Node], str] | None,
    width_chars_by_id: dict[str, float],
    muted_fg: dict | None,
    cut_paths: frozenset[Path] = frozenset(),
) -> list[dict]:
    """One `TreeTableControllerNode`'s own `cells`, in `column_ids`'s own
    order (Name first, then every currently-visible id, then Where last
    when `where_for` is given -- `_list_leaf`'s own doc) and with the same
    tag-dot/extension-hiding treatment `details_table`'s row loop gives a
    flat row for `node` -- `collisions` is always computed against `node`'s
    own siblings (`_extension_collisions` of whichever `children` list
    `node` came from), never the whole tree, the same scope a flat table's
    single listing already gave it. The per-file-kind marker itself is not
    part of any cell here -- `_tree_table_node` paints it through the
    node's own `icon` field (`_tree_icon`) instead, the real `Icon`
    `TreeTableControllerNode` carries that a flat `DataRow`'s plain cell
    text never could.
    `width_chars_by_id` (`_date_column_widths_by_id`) only narrows a
    date-valued column id (`_DATE_COLUMN_IDS`) that's actually present;
    every other id's own cell ignores it (`_column_cell_text`'s own doc).

    `TreeTableControllerNode` has no row-level `decoration` the way a flat
    `DataTable` row does -- there is no field to ask the engine to mute a
    whole row's text for us -- so a `node.hidden` row (shown at all only
    because `Model.show_hidden` was on when it was loaded, see
    `fs.load_children`) dims itself by stamping `muted_fg` onto every one
    of its own cell spans' `fg` instead, the same reading-as-secondary
    `details_table`'s own `"decoration": "Muted"` gives a flat row.
    `muted_fg` is `None` for a direct caller (`--dump`, most tests) that
    never passes one -- those rows paint with the theme's own default
    color, same as before `node.hidden` existed. `cut_paths` dims the same
    way for a node a pending Cut is about to move out of here on the next
    Paste -- empty for a direct caller that never passes one."""
    display_name = _display_name(node, show_extensions=show_extensions, collisions=collisions)
    fg = muted_fg if (node.hidden or node.path in cut_paths) else None
    dot = _tag_dot_span(tag_color_for(node)) if tag_color_for is not None else None
    name_spans = [dot] if dot is not None else []
    name_spans.append({"text": display_name, "fg": fg, "bg": None})

    def _muted(text: str) -> dict:
        return {"spans": [{"text": text, "fg": fg, "bg": None}]}

    cells = [{"spans": name_spans}]
    prev_right = False
    for col_id in column_ids[1:]:
        if col_id == "where":
            text = where_for(node) if where_for is not None else ""
            prev_right = False
        else:
            text = _column_cell_text(
                node, col_id, width_chars=width_chars_by_id.get(col_id), tag_color_for=tag_color_for
            )
            # Same trailing space the header title carries (`_column_defs`):
            # the table has no cell padding, so a right-aligned value would
            # otherwise butt against the next column's text ("0 B12/21/26").
            is_right = _COLUMN_SPECS[col_id].align == "Right"
            if is_right and text:
                text += _RIGHT_ALIGN_HEADER_PAD
            elif prev_right and text:
                text = _AFTER_RIGHT_PAD + text  # see `_AFTER_RIGHT_PAD`
            prev_right = is_right
        cells.append(_muted(text))
    return cells


def _tree_table_node(
    node: Node,
    *,
    column_ids: Sequence[str],
    collisions: frozenset[str],
    show_extensions: bool,
    tag_color_for: Callable[[Node], str | None] | None,
    where_for: Callable[[Node], str] | None,
    width_chars_by_id: dict[str, float],
    muted_fg: dict | None,
    sort_col: int,
    sort_reverse: bool,
    by_id: dict[str, Node],
    expanded_ids: list[str],
    cut_paths: frozenset[Path] = frozenset(),
) -> dict:
    """`node` as a `TreeTableControllerNode` (#132), recording it into
    `by_id` -- keyed by `str(node.path)`, the same stable row id
    `FileManager._row_id` already uses -- so `_list_leaf`'s own
    `on_toggle_expand`/`on_children_requested`/`on_select`/`on_activate`
    closures can resolve the id a wire event names straight back to this
    `Node`, at any depth, not just among `folder`'s own direct children
    the way `FileManager._row_for_id` is still limited to (see that
    method's own doc).

    `icon` is `_tree_icon`'s own real per-file-kind `Icon` -- folder vs.
    media/PDF/JSON/code/... -- the same marker `_codicon_glyph` used to
    bake into the Name cell's plain text, now carried on the node's own
    `Icon`-bearing field instead, same as `Tree`/`Button`/toolbar rows and
    `views/sidebar.py`'s own place rows already do.

    A directory is always a branch (`has_children`, #132's own lazy
    hint): with `node.children is None` (never loaded) it carries no
    `children` key of its own -- the first expand fires
    `on_children_requested` instead of painting anything, same as
    `quadraui.app.TreeTable`'s own doc describes -- otherwise its loaded
    children (sorted by `sort_col`/`sort_reverse`, same as a flat
    table's own column click, but only among *this* directory's own
    entries -- see `_list_leaf`'s own doc on why the engine's at-every-
    level re-sort is overridden instead of relied on) are built
    recursively, regardless of whether `node` itself is currently
    expanded: a loaded subtree costs nothing to keep describing every
    frame once it's been read, and the widget only ever shows a node
    whose own id is listed in `expanded`. Every directory with
    `node.expanded` set contributes its own id to `expanded_ids`
    (`_list_leaf` pins the collected list straight onto `TreeTable`'s own
    `expanded`), whether or not it has any children of its own to show."""
    node_id = str(node.path)
    by_id[node_id] = node
    payload: dict = {
        "id": node_id,
        "icon": _tree_icon(node),
        "cells": _tree_row_cells(
            node,
            column_ids=column_ids,
            collisions=collisions,
            show_extensions=show_extensions,
            tag_color_for=tag_color_for,
            where_for=where_for,
            width_chars_by_id=width_chars_by_id,
            muted_fg=muted_fg,
            cut_paths=cut_paths,
        ),
    }
    if node.is_dir:
        payload["has_children"] = True
        if node.expanded:
            expanded_ids.append(node_id)
        if node.children is not None:
            child_collisions = _extension_collisions(node.children)
            payload["children"] = [
                _tree_table_node(
                    child,
                    column_ids=column_ids,
                    collisions=child_collisions,
                    show_extensions=show_extensions,
                    tag_color_for=tag_color_for,
                    where_for=where_for,
                    width_chars_by_id=width_chars_by_id,
                    muted_fg=muted_fg,
                    sort_col=sort_col,
                    sort_reverse=sort_reverse,
                    by_id=by_id,
                    expanded_ids=expanded_ids,
                    cut_paths=cut_paths,
                )
                for child in _tree_sort_children(node.children, sort_col, sort_reverse, column_ids)
            ]
    return payload


def _flatten_tree_rows(
    children: list[Node], sort_col: int, sort_reverse: bool, column_ids: Sequence[str]
) -> list[Node]:
    """The exact flat row order `_list_leaf`'s own `TreeTable` paints for
    `children` (#251) -- every row in order, recursing into an expanded
    directory's own loaded children right after it, same as `_tree_table_
    node`'s own recursion, but only *entering* a directory whose `node.
    expanded` is set rather than always describing it: a collapsed
    directory's children are loaded (and in `by_id`) but never actually
    painted as rows, so they must not count toward a row's own on-screen
    index either. This is what lets a `TreeTable` drag/drop callback's
    `indices`/`target_idx` (bare row ordinals, `crate::wire::HitDetail::
    Row`'s own address scheme -- `DragGestureWireEvent`'s own doc) resolve
    back to a real `Node` at all: `FileManager._rows_for_drag` indexes
    into the list this builds, cached per grid id onto `fm._drag_rows`."""
    rows: list[Node] = []
    for child in children:
        rows.append(child)
        if child.is_dir and child.expanded and child.children is not None:
            rows.extend(
                _flatten_tree_rows(
                    _tree_sort_children(child.children, sort_col, sort_reverse, column_ids),
                    sort_col,
                    sort_reverse,
                    column_ids,
                )
            )
    return rows


def _tree_empty_node(index: int, note: str, column_count: int) -> dict:
    """The lone placeholder `TreeTableControllerNode` `_list_leaf` paints
    in place of `folder`'s own (possibly filtered-to-nothing) children --
    `note` is `details_table`'s own "(empty folder)"/"(no matches)"/a
    search's own "(searching…)"/"(no results)". Not a branch (no
    `has_children`): there is nothing to expand. `id` only has to be
    stable for one frame to the next, never resolved back to a `Node` by
    any of `_list_leaf`'s own callbacks (`by_id` never holds it)."""
    blank = _styled_text("")
    return {
        "id": f"fm:grid:{index}:empty",
        "cells": [_styled_text(note), *[blank] * (column_count - 1)],
    }


def _resolved_columns_for(fm, folder: Node) -> tuple[Sequence[str] | None, frozenset[str] | None]:
    """The column order/hidden-set actually in effect for `folder`'s own
    tab, straight off `fm._settings` (#205's own `Settings`/`FolderView`,
    loaded once at startup, `settings.resolved_column_order`/
    `resolved_hidden_columns` applying the per-folder-else-global
    fallback) -- `(None, None)` when `fm` carries no `_settings` at all,
    the same `getattr`-guarded "work with a geometry-only stub" story
    `_modified_column_width_cells`'s own `_where_width` lookup already
    follows, so a bare test double with none of `FileManager`'s own
    persistence keeps building the exact fixed three-column (Size/
    Modified/Kind) grid it always has -- `_visible_column_ids` already
    treats `None`/`None` as "use the defaults" for exactly that reason."""
    settings_obj = getattr(fm, "_settings", None)
    if settings_obj is None:
        return None, None
    folder_key = str(folder.path)
    return resolved_column_order(settings_obj, folder_key), resolved_hidden_columns(settings_obj, folder_key)


def _folder_has_where_column(folder: Node) -> bool:
    """Whether `folder`'s own details grid paints the search-only Where
    column (#56) -- a search result listing or a virtual one (Recents/a
    tag, #164), the same two cases `grid_leaf` builds a real `where_for`
    callback for. Kept as its own id-free check (not "is `where_for`
    truthy", which only exists once a caller has already built one) so
    `_resolved_column_ids` below can answer "what does this folder's
    column list look like" without needing a `where_for` built first."""
    return _search_of(folder) is not None or _virtual_of(folder) is not None


def _resolved_column_ids(fm, folder: Node) -> list[str]:
    """The exact `column_ids` list (#205/#206) `folder`'s own details
    grid paints right now: Name first, then every currently-visible
    non-Name id (`_resolved_columns_for`'s own per-folder-else-global
    settings lookup), then Where last for a search/virtual listing
    (`_folder_has_where_column`). The single place every caller that
    needs to know what a column *position* currently means for this
    folder goes through -- `_list_leaf` itself (the header/`sort=`/
    `_tree_table_node` builder) and every `FileManager` call site that
    used to default to the historical fixed `_DEFAULT_SORT_COLUMN_IDS`
    instead (`_visible_children`/`_on_rows_requested`/
    `_on_column_resized`/the Sort By menus' own `_active_sort_column_ids`)
    -- so a header click, a Sort By pick, and the actual top-level sort
    all agree on what position N names, even once a column's been
    hidden or reordered (#205)."""
    column_order, hidden_columns = _resolved_columns_for(fm, folder)
    column_ids = ["name", *_visible_column_ids(column_order, hidden_columns)]
    if _folder_has_where_column(folder):
        column_ids.append("where")
    return column_ids


def _list_leaf(
    fm,
    index: int,
    folder: Node,
    children: list[Node],
    *,
    search,
    where_for: Callable[[Node], str] | None,
    is_active: bool,
) -> dict:
    """The details grid for tab `index`'s own folder (`fm:grid:<index>`):
    a `quadraui.app.TreeTable` whose directory rows expand in place,
    Finder's own list view (disclosure triangles, not a separate "as
    Outline" mode -- quadraui 0.17.0/#3291 gave `TreeTableController`
    multi-selection, striping, `column_resized`/`rows_requested` and a
    row-level context menu, everything the old flat `data_table` list had,
    wired below the same way)."""
    # TreeTableController (#132): rows are addressed by id, not position,
    # and a directory row can expand in place -- no raw
    # `tree_table_controller` dict either, every field this grid needs
    # (`columns`, `nodes`, `expanded`, `sort`, the callbacks below) is
    # already covered by the typed `quadraui.app.TreeTable` node builder.
    # `fs.Node.expanded` is the one piece of state this app keeps of its
    # own across frames -- everything else (scroll, the engine's own
    # internal cursor) lives in the widget, keyed by the same id.
    #
    # `sort_override=True`: the widget's own at-every-level re-sort has
    # only each row's *cell text* to compare, which would order Size and
    # Modified lexicographically ("10 KB" ahead of "2 KB", a later date
    # ahead of an earlier one spelled with a lower first digit) rather
    # than by the real byte count/timestamp `_sort_children`'s own
    # `_SORT_KEY_BY_ID` already gets right -- so this app keeps sorting
    # each directory's own children itself (`_tree_table_node`/
    # `_tree_sort_children`), same as `details_table` already did for a
    # flat listing. `folders_first=True` is still passed (a cheap no-op
    # signal for whichever future quadraui build re-enables its own
    # per-level resort alongside an override), but the actual grouping
    # Size/Modified need is this app's own `_folders_first`, since the
    # engine's own `folders_first` enforcement is part of that same
    # disabled re-sort pass. The engine still paints the header's own
    # sort arrow from `sort=` regardless.
    #
    # `window`/`on_rows_requested` (#74) virtualize only the *top-level*
    # row list, the same "real top-level nodes" scope `TreeTable`'s own
    # `window` doc describes -- an already-loaded, expanded subtree under
    # a windowed-in top-level row is never itself cut down further; there
    # is no per-level window, just the one across `nodes`.
    by_id: dict[str, Node] = {}
    expanded_ids: list[str] = []
    top_collisions = _extension_collisions(folder.children or [])
    cut_paths = frozenset(n.path for n in fm._clipboard) if fm.model.clipboard_cut else frozenset()
    # `search` here is `grid_leaf`'s own `search or virtual` -- a `SearchState`
    # or a `VirtualListing` (#164, Recents/a tag); both carry `.finished`,
    # which is all this needs.
    #
    # `column_ids` (#205/#206) -- `_resolved_column_ids`'s own doc --
    # is the live grid's own settings-driven replacement for the old
    # permanently-fixed Name/Size/Modified/Kind[/Where] list, and the
    # one list every position below (the header, `sort=`, this folder's
    # own `FileManager.sort_col`/`_on_column_resized`) has to agree on.
    # `tab_overrides` is the painted tab's own pinned widths, keyed by
    # column id (`Model.tab_column_overrides`, #206) rather than a
    # positional slot that would silently point at a different column
    # the moment a column is hidden/reordered/added -- the Where slot,
    # when present, is never part of that per-tab dict at all (never
    # was), so it's filled in from `fm._where_width` separately, same as
    # the old `_tree_columns` call always did.
    column_ids = _resolved_column_ids(fm, folder)
    overrides_by_id = fm.model.tab_column_overrides[index]
    tab_overrides = [overrides_by_id.get(col_id) for col_id in column_ids]
    if where_for is not None:
        tab_overrides[-1] = getattr(fm, "_where_width", None)
    width_chars_by_id = _date_column_widths_by_id(fm, column_ids, tab_overrides)
    empty_note = None if search is None else ("(searching…)" if not search.finished else "(no results)")
    # `fm._visible_children` already applies `fm.sort_col`/`fm.sort_reverse`
    # (and the live filter) -- `_folders_first` only needs to pin
    # directories ahead of files on top of that, same as every nested level
    # (`_tree_sort_children`'s own doc). This is the actual top-level order
    # `nodes` paints in, so it's also what `window`'s own `start`/`count`
    # index into (see `_grid_window`'s own cache key / recenter-on-
    # selection-change rule).
    ordered_children = _folders_first(children) if children else []
    total = len(ordered_children)
    window_start = window_total = None
    windowed_children = ordered_children
    if is_active and total:
        preserve_order = _virtual_preserves_order(folder, fm.sort_user_set)
        key = _row_list_key(folder, fm.sort_col, fm.sort_reverse, fm.filter_text, preserve_order, column_ids)
        focus_idx = ordered_children.index(fm.selected_file) if fm.selected_file in ordered_children else None
        start, count = _grid_window(fm, key, total, focus_idx)
        if start > 0 or count < total:
            windowed_children = ordered_children[start : start + count]
            window_start, window_total = start, total
    if windowed_children:
        nodes = [
            _tree_table_node(
                child,
                column_ids=column_ids,
                collisions=top_collisions,
                show_extensions=fm.show_extensions,
                tag_color_for=fm._tag_color_for,
                where_for=where_for,
                width_chars_by_id=width_chars_by_id,
                muted_fg=fm._muted_fg,
                sort_col=fm.sort_col,
                sort_reverse=fm.sort_reverse,
                by_id=by_id,
                expanded_ids=expanded_ids,
                cut_paths=cut_paths,
            )
            for child in windowed_children
        ]
    else:
        note = "(no matches)" if folder.children else (empty_note or "(empty folder)")
        nodes = [_tree_empty_node(index, note, len(column_ids))]
    # #251: this grid's own flat row order, for `FileManager._rows_for_
    # drag` to resolve a `Dropped`/`DragOver` wire event's bare `indices`/
    # `target_idx` back to real `Node`s -- see `_flatten_tree_rows`'s own
    # doc. Cached onto `fm._drag_rows` (set up in `FileManager.__init__`)
    # rather than threaded through every `on_drop` closure's own call
    # site, since a drop's `source_id` can name a *different* grid
    # (another tab) than the one whose closure is actually handling it.
    #
    # Built from `windowed_children` -- the virtualized slice this leaf
    # also hands back as `items_window={"start": window_start, ...}` --
    # on the assumption that a resolved `indices`/`target_idx` is itself
    # slice-relative (row 0 is whatever `windowed_children[0]` is, not
    # `ordered_children[0]`). Confirmed against a real engine resolution
    # (#258, `tests/test_dnd.py::test_drag_row_inside_a_scrolled_window_
    # resolves_against_the_painted_slice`, once the quadraui 0.23.0 pin's
    # own `widget_row_at` `TreeTableModel` fix landed, #261): a real drag
    # dropped squarely onto a folder row outside the window's own
    # absolute position, but inside its slice-relative one, still
    # resolves to that folder -- an absolute `target_idx` would have
    # missed `len(flat_rows)` entirely and silently no-opped instead.
    flat_rows = (
        _flatten_tree_rows(windowed_children, fm.sort_col, fm.sort_reverse, column_ids) if windowed_children else []
    )
    fm._drag_rows[f"fm:grid:{index}"] = flat_rows
    # `fm.selected_file` only paints as selected here when it sits
    # somewhere under `folder` -- any depth, not just a direct child, the
    # same "is this row even painted by this table" guard
    # `_row_for_id`'s own flat version makes for a direct child -- a
    # stale selection left over from a different tab/folder paints
    # nothing instead of misnaming an unrelated row. `selected_ids` (#48)
    # is the full multi-selection highlight, same scope -- every selected
    # node under `folder`, at any depth, not just `selected_file` itself.
    selected_id = (
        str(fm.selected_file.path)
        if fm.selected_file is not None and _is_under(fm.selected_file.path, folder.path)
        else None
    )
    selected_ids = (
        [str(n.path) for n in fm.selected_files if _is_under(n.path, folder.path)] if is_active else None
    )

    def on_toggle_expand(node_id: str, expand: bool) -> None:
        node = by_id.get(node_id)
        if node is not None:
            node.expanded = expand
        fm._after_event()

    def on_children_requested(node_id: str) -> None:
        node = by_id.get(node_id)
        if node is not None:
            ensure_loaded(node, show_hidden=fm.show_hidden)
            node.expanded = True
        fm._after_event()

    def on_select(node_id: str) -> None:
        node = by_id.get(node_id)
        if node is not None:
            fm.table_focus = True
            fm._set_selected_file(node)
        fm._after_event()

    def on_activate(node_id: str) -> None:
        node = by_id.get(node_id)
        if node is not None:
            fm.table_focus = True
            if node.is_dir:
                target = fm._resolve_result(node)  # a search result's real folder
                if target is not None:
                    fm._navigate(target)  # Explorer: open a folder in place
            else:
                fm._set_selected_file(node)
                fm.message = f"opening {node.name} ({human_size(node.size_bytes)})"
                fm._open_selected_file(node)
        fm._after_event()

    def on_drop(source_id: str, indices: list[int], target_idx: int | None, modifiers: dict) -> None:
        # #251: a row (or the multi-selection) dropped onto a folder row
        # of *this* grid -- `target_idx` is this table's own flat
        # `flat_rows` ordinal (`DragGestureWireEvent::Dropped`'s own
        # doc); `source_id` names whichever grid the drag actually
        # started on, which `FileManager._rows_for_drag` resolves
        # against `fm._drag_rows` -- almost always this same grid (there
        # is only ever one details grid painted at a time), but handled
        # generically rather than assuming that.
        target = None
        if target_idx is not None and 0 <= target_idx < len(flat_rows):
            target = flat_rows[target_idx]
        fm._on_rows_dropped(source_id, indices, target, modifiers)
        fm._after_event()

    def on_header_click(col: int) -> None:
        fm._on_header_clicked(col)
        fm._after_event()

    def on_column_resized(col: int, overrides: list[float | None]) -> None:
        fm._on_column_resized(col, overrides, tab=index)
        fm._after_event()

    def on_rows_requested(start: int, count: int) -> None:
        fm._on_rows_requested(f"fm:grid:{index}", start, count)
        fm._after_event()

    def on_context_menu(node_id: str, position: dict) -> None:
        fm._on_row_context_menu_requested(node_id, position)
        fm._after_event()

    def on_header_context_menu(col: int, position: dict) -> None:
        fm._on_header_context_menu_requested(col, position)
        fm._after_event()

    def on_selection(ids: list[str]) -> None:
        # `TreeTableController`'s own `SelectionSet` carries `ids` directly
        # -- resolved here through this table's own `by_id`, at any depth,
        # the same way `on_select`/`on_activate` above do.
        fm.table_focus = True
        nodes = [by_id[node_id] for node_id in ids if node_id in by_id]
        fm._set_selection(nodes)
        fm._after_event()

    def on_scroll(offset: int) -> None:
        fm._grid_scroll = int(offset)

    window = (
        {"start": window_start, "total": window_total}
        if window_start is not None and window_total is not None
        else None
    )

    return TreeTable(
        _tree_columns(column_ids, tab_overrides),
        nodes,
        id=f"fm:grid:{index}",
        selected_id=selected_id,
        selected_ids=selected_ids,
        selection_mode="Multi",
        expanded=sorted(expanded_ids),
        folders_first=True,
        sort=(fm.sort_col, not fm.sort_reverse),
        sort_override=True,
        # `vim_keys` defaults to `True` on the installed quadraui build
        # (`j`/`k` navigate like Down/Up) -- off here, same as the flat
        # `DataTable` this replaced never had to turn off: this app's own
        # Finder/Explorer type-to-select (#73, `FileManager._type_select`)
        # needs every letter, `j`/`k` included, to reach it as a plain
        # character instead of being swallowed as a navigation key first.
        vim_keys=False,
        cell_padding_x=_CELL_PADDING_X,
        has_focus=is_active and fm.table_focus and not fm.edit_mode,
        bordered=True,
        striped=True,
        # `TreeTable` reserves a scrollbar gutter column by default; the
        # flat `Table` builder this replaced never had the parameter at
        # all, so none of `_grid_pane_width_cells`'s/
        # `_modified_column_width_cells`'s width math ever budgeted for
        # one -- an unreserved extra column was just enough, at some
        # widths, to truncate the Kind cell's own fixed-text labels
        # ("Plain Text") with an ellipsis the flat table never needed.
        # This app already has its own scroll story (arrow keys/Page
        # Up-Down move the windowed selection, #74) with no engine
        # scrollbar to show in the first place, so off keeps the exact
        # column budget the flat table always had rather than teaching
        # the width math a second gutter to reserve.
        show_scrollbar=True,
        window=window,
        # #251: a row (or the current multi-selection) is both a drag
        # source and a drop target here -- dragging one file onto a
        # sibling folder in the very same grid is the common case.
        # `drop_target="rows"` (rather than the bare legacy `True`/
        # `"widget"`) is what gives `on_drop` a real `target_idx` instead
        # of always `None` (`DragGestureWireEvent`'s own doc).
        draggable=True,
        drop_target="rows",
        on_toggle_expand=on_toggle_expand,
        on_children_requested=on_children_requested,
        on_select=on_select,
        on_activate=on_activate,
        on_drop=on_drop,
        on_header_click=on_header_click,
        on_selection=on_selection,
        on_context_menu=on_context_menu,
        on_header_context_menu=on_header_context_menu,
        on_column_resized=on_column_resized,
        on_rows_requested=on_rows_requested,
        on_scroll=on_scroll,
    )


def grid_leaf(fm, index: int, folder: Node) -> dict:
    """The typed `TreeTable` or `IconGrid` node (or, for a folder that
    failed to load, the raw `unreadable_leaf` dict) subtree for tab
    `index`'s own folder -- a `TreeTable` (`fm:grid:<index>`, via
    `_list_leaf`) for `fm.model.view_modes[index] == "list"` (every tab,
    pre-#49; Finder's own list view, disclosure triangles included), an
    `IconGrid` (`fm:icongrid:<index>`) for `"icons"` (View > as Icons,
    #49) -- two distinct ids, see the "icons" branch's own doc for why.
    Both are built from the exact same `children`/`search`/`where_for`
    computed below, so switching a tab's own view mode keeps the same
    selection -- `FileManager._set_view_mode`/`_focus_grid` move real
    engine focus onto the new id."""
    if folder.load_error:
        # Same id the mode currently in effect would otherwise paint
        # under (`fm:icongrid:<index>` for "icons", same as the branch
        # below) -- not just `fm:grid:<index>` always -- so a folder that
        # errors out and later recovers never swaps `text_display` in and
        # out from under the *other* mode's own id, only its own.
        prefix = "fm:icongrid" if fm.model.view_modes[index] == "icons" else "fm:grid"
        return unreadable_leaf(folder, f"{prefix}:{index}")
    children = fm._visible_children(folder)
    is_active = index == fm.active_tab
    # The row stays painted as selected while the filter/rename edit box
    # owns the keyboard -- Finder/Explorer both keep the row highlighted
    # under an open rename box. Painting `None` here instead bought no
    # protection against the installed build's own `DataTable` resolving a
    # plain Enter to `RowActivated`: it keeps its *internal* selection
    # across frames regardless of what `selected_idx` paints, so an Enter
    # typed into the rename/filter box right after a real row click still
    # resolves to that row's `RowActivated` whether this paints its index
    # or `None` -- the only effect `None` had was the highlight flickering
    # off and back on around the edit. `has_focus` below stays `False` in
    # edit mode either way. Real mouse clicks still reach `RowSelected`/
    # `RowDoubleClicked` regardless of any of this, since those come from
    # `HitDetail::DataTableRow`, not from the painted descriptor.
    # Only the "icons" branch below still needs a flat index: `_list_leaf`
    # resolves its own selection straight off `fm.selected_file`/
    # `fm.selected_files` by node id, the same way every selection/
    # activation handler already does (`FileManager._row_id`'s own doc).
    selected_idx = (
        children.index(fm.selected_file) if is_active and fm.selected_file in children else None
    )
    search = _search_of(folder)
    virtual = _virtual_of(folder)
    if search is not None:
        where_for = lambda node, root=search.root, label=fm._folder_label(search.root): _where_text(
            node.path, root.path, label
        )
    elif virtual is not None:
        # Recents/a tag (#164) has no "folder the listing started from" to
        # show results relative to -- every one of them is scoped to the
        # home folder (`FileManager._open_virtual_place`), so `_where_text`
        # falls back to its own `~`-shortened absolute path, same as it
        # already does for a search's own folder scope once a result sits
        # outside `search.root`.
        where_for = lambda node: _where_text(node.path)
    else:
        where_for = None
    if fm.model.view_modes[index] == "icons":
        # No `items_window` counterpart for `icon_grid` on the installed
        # quadraui build (`IconGrid`'s own wire shape has no such field,
        # unlike `DataTable`) -- every row loads up front here, same as
        # the list view before #74 existed, until quadraui grows one.
        #
        # A different id from the `data_table` branch below
        # (`fm:icongrid:<index>`, not `fm:grid:<index>`) -- not a free
        # choice: the installed build's own per-id interactive/focus state
        # does not survive a widget *kind* change under one id the way
        # `views.details.preview_leaf`'s `image`/`text_display` swap under
        # `fm:preview` does (confirmed empirically -- a click or arrow key
        # against the grid stops resolving into any `IconGrid`/`DataTable`
        # event at all, forever, the first time a kind-swap happens while
        # that id already held real engine focus coming from a step() that
        # processed an event rather than a bare render). A fresh id never
        # carries that stale state, so `FileManager._focus_grid`/
        # `_set_view_mode` re-`set_focus` onto it instead of reusing the
        # list's.
        return icon_grid_table(
            fm,
            folder,
            index,
            children=children,
            selected_idx=selected_idx,
            has_focus=is_active and fm.table_focus and not fm.edit_mode,
            where_for=where_for,
            show_extensions=fm.show_extensions,
        )
    # `search`/`virtual` both have their own `.finished` flag with the same
    # meaning -- "(searching…)"/the extra Where column don't need to tell
    # the two apart, just whether *either* kind of non-folder listing is
    # what's showing.
    listing = search or virtual
    return _list_leaf(fm, index, folder, children, search=listing, where_for=where_for, is_active=is_active)


def icon_grid_table(
    fm,
    folder: Node,
    index: int,
    *,
    children: list[Node],
    selected_idx: int | None,
    has_focus: bool = False,
    where_for: Callable[[Node], str] | None = None,
    show_extensions: bool = True,
):
    """The typed `quadraui.app.IconGrid` node for one opened folder's
    contents (#49): one tile per row of `children`, in the same order
    `grid_leaf`'s own `data_table` paints them in, so an `IconGridEvent`'s
    flat `idx` maps onto the same row `FileManager._row_id_for_idx`
    already resolves for a `DataTable` event -- `on_select`/`on_activate`/
    `on_context_menu` below reuse those same handlers unchanged.
    `FOLDER_ICON`/`FILE_ICON` are the same two codicons (bundled font,
    with an ASCII `fallback` for a backend/terminal with no font asset)
    `views.sidebar` already paints for a place row -- not
    `_codicon_glyph`'s type-specific markers, which are baked PUA text
    for a `DataRow` cell that has no real `Icon` field of its own; a
    tile's `icon` field is a real one.

    `selected_idx` has no `None` ("nothing selected") on the installed
    quadraui build's own `IconGrid` wire shape, unlike `DataTable`'s --
    `0` is what an unselected grid paints instead, the same fallback the
    typed `IconGrid` node builder's own `selected=` doc describes for an
    "uncontrolled" selection. Not just cosmetic: the engine's own
    internal cursor treats tile 0 as real, so Enter right after switching
    to icons with nothing selected opens the first tile anyway
    (confirmed, `tests/test_icon_grid.py`'s own
    `test_enter_with_nothing_selected_opens_the_first_tile_anyway`).
    `#48`'s multi-selection highlight has a related, purely cosmetic gap:
    there is no `selected_indices` field at all here (nor an `on_select`
    counterpart carrying more than one index -- `IconGridEvent` has no
    `SelectionSet` callback registration, only `SelectionChanged`/
    `ItemActivated`/`ContextMenuRequested`), so only the anchor tile
    (`selected_idx`) ever paints as selected even while a Ctrl/Cmd or
    Shift click has grown `fm.selected_files` past one -- the underlying
    selection itself (what Get Info/Duplicate/Move to Trash all act on)
    is still exactly right, only the highlight box doesn't show every
    tile in it. `SelectionSet` still falls through to `FileManager.
    _dispatch`'s own `"IconGrid"` branch for that reason.

    `item["image"]` paints in place of `item["icon"]` on a GUI backend
    only -- TUI always paints the codicon, never this, per
    `IconGridItem.image`'s own wire doc -- so it carries, in priority
    order: a direct decode of the file's own bytes for a raster image
    (`icons.image_wire_for`, no backend support needed, same as
    `gallery.py`'s filmstrip); failing that, with `fm.native_icons` set,
    `fm.icon_cache.thumbnail_for` (a real OS-generated thumbnail) and then
    `fm.icon_cache.icon_for` (the real per-platform folder/file icon) --
    see `icons.py`'s own module doc for why both need that flag and why
    neither ever calls into `fm.app.qui` from in here: a cache miss comes
    back `None` this frame (the existing codicon stays), queued for
    `FileManager._request_icons`, which hands the batch to the cache's
    worker threads after the frame is built; the `ICON_WAKE` they post
    re-renders with the resolved image (`icons.py`'s own module doc)."""
    items = []
    collisions = _extension_collisions(folder.children or [])
    cut_paths = frozenset(n.path for n in fm._clipboard) if fm.model.clipboard_cut else frozenset()
    for child in children:
        label = _display_name(child, show_extensions=show_extensions, collisions=collisions)
        codicon = FOLDER_ICON if child.is_dir else FILE_ICON
        item = {
            "id": str(child.path),
            "icon": codicon,
            "label": _styled_text(label),
        }
        image_id = f"fm:icongrid:{index}:image:{child.path}"
        image = image_wire_for(child, widget_id=image_id, fallback_text=codicon["fallback"])
        if image is None and fm.native_icons:
            source = fm.icon_cache.thumbnail_for(child)
            if source is None:
                source = fm.icon_cache.icon_for(child)
            if source is not None:
                image = image_wire(source, widget_id=image_id, fallback_text=codicon["fallback"])
        if image is None and fm.pixel_badges:
            # Native: the same per-type badge the gallery/inspector paint,
            # not the tiny generic codicon glyph.
            from . import file_icon

            shape, badge_text, color = file_icon.badge_kind(child)
            accent = file_icon._ACCENTS[color]
            image = image_wire(
                badge_png.badge_png(shape, badge_text, (accent["r"], accent["g"], accent["b"])),
                widget_id=image_id,
                fallback_text=codicon["fallback"],
            )
        if image is not None:
            item["image"] = image
        if child.hidden or child.path in cut_paths:
            item["decoration"] = "Muted"
        if where_for is not None:
            item["detail"] = _styled_text(where_for(child))
        items.append(item)

    def on_select(idx: int) -> None:
        fm._select_detail(fm._row_id_for_idx(idx))
        fm._after_event()

    def on_activate(idx: int) -> None:
        fm._activate_detail(fm._row_id_for_idx(idx))
        fm._after_event()

    def on_context_menu(idx: int, position: dict) -> None:
        fm._on_row_context_menu_requested(fm._row_id_for_idx(idx), position)
        fm._after_event()

    return IconGrid(
        items,
        id=f"fm:icongrid:{index}",
        selected=selected_idx,
        has_focus=has_focus,
        on_select=on_select,
        on_activate=on_activate,
        on_context_menu=on_context_menu,
        # Native: roomier tiles (px), so icons and two-line names don't touch.
        tile_size=(_ICON_TILE_PX_W, _ICON_TILE_PX_H) if fm.pixel_badges else None,
    )


_ICON_TILE_PX_W = 120.0
_ICON_TILE_PX_H = 132.0


def details_pane(fm) -> dict:
    """The body split's second pane: the active tab's address bar over its
    folder's data_table, with the tab strip above both of those once
    there's more than one open tab -- Finder/Explorer both drop a
    one-tab strip entirely rather than painting a single always-active
    label nobody can click anything useful on. A plain `Column`, not a
    `Split`: none of these bars is user-resizable (only `fm:split`/
    `fm:detail_split`, the sidebar and preview dividers, are), and every
    `Split` -- even one with no `gap` set -- still reserves a whole row
    for its own drag-handle divider on the TUI (confirmed by counting the
    real painted screen, same as `_tree_capacity`'s own doc), which a
    `Column` never does. `chrome.tab_bar`/`chrome.address_bar` each get a
    `size={"Fixed": ...}` of exactly one chrome row (`_fixed_size_px`) so
    the table gets every row neither one needs."""
    header_px = _fixed_size_px(fm._chrome_line_height, fm._line_height)
    i = fm.active_tab
    folder = fm.cursor
    address_bar = chrome.address_bar(fm, i, folder)
    address_bar.layout["size"] = {"Fixed": toolbar_px(fm)}
    grid = grid_leaf(fm, i, folder)
    if len(fm.open) <= 1:
        return Column(address_bar, grid, gap=0.0)
    tab_bar = chrome.tab_bar(fm)
    tab_bar.layout["size"] = {"Fixed": header_px}
    return Column(tab_bar, address_bar, grid, gap=0.0)


def native_text_fit(fm) -> float:
    """Fraction of the nominal character budget a raw `Text`/`text_display`
    line really gets on a pixel backend. Measured on a real native macOS
    window: such text re-wraps (`↳`) at roughly 55-65% of
    `width_px / char_width` (a 16-character wrap in a ~29-character pane),
    so budgets scale by this. 1.0 on the TUI, where a cell is exact. Keyed on
    `fm.pixel_badges` (set only for a real native GUI run) and NOT on
    `_char_width`: the app reads that once at startup from the headless
    engine, so it stays 1.0 inside a native window too -- the app never learns
    the live window's pixel metrics (quadraui hands them only to `view(ctx)`,
    and not the window size at all)."""
    return 0.6 if fm.pixel_badges else 1.0


def preview_column_width_cells(fm) -> float:
    """Cell width of the preview column (header + content): the
    viewport's share left after the tree pane (`ratio`, only taken out
    while `fm.sidebar_visible` -- dropped, same as `_grid_pane_width_cells`'s
    own `if fm.sidebar_visible` branch, whenever the sidebar is hidden,
    whether by an explicit toggle or the auto-hide rule `sidebar_visible`'s
    own doc describes) and the details pane (`preview_ratio` of what's
    left) are taken out -- the complementary fraction to
    `_hover_anchor_and_payload`'s own details-pane width. Also deducts
    `fm:split`'s right-edge `padding` (this pane is the rightmost thing on
    screen, so only the right edge touches it) and `fm:detail_split`'s
    own `gap` (between it and the details pane next to it), both
    quantised the same way `_hover_anchor_and_payload`'s own insets are --
    left out, this would over-count by those two cells and budget a
    header name a few characters longer than the column can actually
    paint. Still doesn't account for the two splits' own divider columns,
    same as before this pane got any padding/gap."""
    right_padding = _quantise_cols(_PANE_PADDING_PX, fm._char_width)
    detail_gap = _quantise_cols(_PANE_GAP_PX, fm._char_width)
    tree_fraction = (1.0 - fm.ratio) if fm.sidebar_visible else 1.0
    return max(
        1.0,
        tree_fraction * (1.0 - second_pane_ratio(fm)) * fm._viewport_width
        - right_padding
        - detail_gap,
    )


def preview_header_name_max_chars(fm, size_text: str) -> int:
    """How many characters the header's name segment gets before
    `_ellipsize` has to cut it: the preview column's own cell width,
    less the size segment sitting next to it (never priority-dropped,
    so it must always fit too) and `_PREVIEW_HEADER_RESERVED_CELLS`
    for the close control and the left/right min gap -- capped at
    `_PREVIEW_NAME_MAX_CHARS` so a very wide window doesn't paint an
    absurdly long name."""
    column_width = int(preview_column_width_cells(fm))
    size_cells = len(size_text) + 2 if size_text else 0  # padded " <size> "
    name_padding = 2  # padded " <name> "
    budget = column_width - size_cells - _PREVIEW_HEADER_RESERVED_CELLS - name_padding
    return max(4, min(_PREVIEW_NAME_MAX_CHARS, budget))


def preview_header_leaf(fm) -> dict:
    """The preview column's one-line header: the file name and its size
    as left segments (left segments are never priority-dropped, so the
    size always survives), the modified time and a close (×) control
    as right segments ordered least-important first (so a narrow
    column drops the timestamp, never the close control)."""
    name, size, mtime = _preview_header_parts(fm.selected_file)
    name = _ellipsize(name, preview_header_name_max_chars(fm, size))
    left_segments = [chrome._segment(fm, f" {name} ", bold=True)]
    if size:
        left_segments.append(chrome._segment(fm, f" {size} "))
    right_segments = []
    if mtime:
        right_segments.append(chrome._segment(fm, f" {mtime} "))
    right_segments.append(chrome._segment(fm, " × ", action_id=PREVIEW_HEADER_CLOSE_ACTION))

    def on_segment_click(clicked_id: str) -> None:
        if clicked_id == PREVIEW_HEADER_CLOSE_ACTION:
            fm.preview_visible = False
        # Claimed by `App._dispatch` ahead of `fm._handle` (same reasoning
        # as `chrome.address_bar`'s own `on_segment_click`) -- run the same
        # post-dispatch work `_handle` would have.
        fm._after_event()

    return StatusBar(
        left_segments, right_segments, id="fm:preview_header", on_segment_click=on_segment_click
    )


def preview_pane(fm) -> dict:
    """The detail split's second pane: a vertical split stacking the
    one-line header over the preview's own content, sized so the
    header always gets exactly one *chrome* row (`chrome_line_height`
    -- VS Code's own 22px status/row pitch on a real pixel backend,
    one TUI cell either way, not a hard `1.0`-row assumption) and the
    content gets the rest of the shared row band (`_tree_capacity`).
    Unlike the chrome bars `details_pane`'s own doc moved onto a
    `Column` (never user-resizable, so a fixed `size` is all they ever
    needed), this one stays a typed `Split` with a `first_min`/
    `second_min` floor-at-a-line-count instead: the preview's own ×
    close control lives in this header, but nothing here is a drag
    handle either, so the choice is really just "whichever one `_render`
    reached for first" -- not a correctness difference, since
    `_tree_capacity`'s own doc already counts this split's divider row
    into `_preview_content_capacity`'s `- 2`. Only `first_min`/
    `second_min` here -- no `padding`/`gap` -- so this uses the typed
    `Split` node.

    `total_rows` is the band `_tree_capacity` measures; `available` is
    one row less than that, since this split gets its own divider row
    free, on top of whatever its two panes get -- `ratio` has to target
    that reduced space, not `total_rows` itself, or the header would end
    up taller than intended. `second_min` matches
    `_preview_content_capacity`'s own `- 2` on the TUI, where
    `header_rows` is exactly `1.0`; on a real pixel backend the two can
    differ by a fraction of a row, since `header_rows` there is
    `chrome_line_height / line_height` rather than a flat `1`."""
    total_rows = max(3.0, float(fm._tree_capacity()))
    header_rows = fm._chrome_line_height / fm._line_height
    available = total_rows - 1.0
    return Split(
        preview_header_leaf(fm),
        fm._preview_leaf,
        id="fm:preview_header_split",
        orientation="vertical",  # header stacked over content
        ratio=header_rows / available,
        first_min=header_rows,
        second_min=available - header_rows,
    )
