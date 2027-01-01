"""The lazily-scanned filesystem model: `Node`, loading it from disk, the
name sort it's kept in, and the fs-watch signature `FileManager.
enable_fs_watch` diffs against. Framework-free -- no `quadraui` import, so
it loads (and is unit-testable) even on a host with no quadraui wheel
installed at all.

`quadrafiles.app` re-exports every public name here; tests and
`--reload` keep importing them from there.
"""

from __future__ import annotations

import os
import re
import shutil
import stat as stat_module
import subprocess
import sys
import time
import zipfile
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    # Only for the `Node.search`/`Node.virtual` type hints below --
    # `search.py` imports `Node` from here, so importing it back at
    # runtime would be a cycle; `from __future__ import annotations` keeps
    # every annotation a string, so this guarded import costs nothing
    # outside a type checker.
    from .search import SearchState, VirtualListing

# The `User` payload `FileManager.enable_fs_watch`'s watcher thread posts
# through the waker on a filesystem change -- the same shape `HOT_RELOAD_WAKE`
# is for hot reload, just this app's own sentinel rather than one imported
# from `quadraui.app.hot_reload`.
FS_WATCH_WAKE = "quadrafiles.fs_watch"


@dataclass
class Node:
    """One filesystem entry in the lazily-scanned model.

    `children is None` means "not loaded yet" -- a directory whose contents
    have never been read. After loading, `children` is a (possibly empty)
    list. Files always keep `children is None` and are never loaded.
    `expanded` is True only for directories the user has opened in the tree
    -- `build_root`'s own tab root, and a row expanded in place in the
    details list view (`views.details._list_leaf`'s `on_toggle_expand`/
    `on_children_requested` closures write it; the `TreeTable`'s own
    `expanded` list is rebuilt from it every render).
    """

    name: str
    path: Path
    is_dir: bool
    size_bytes: int | None = None
    mtime: float | None = None
    # `stat()`'s own `st_ctime` -- on Linux/BSD that's the last *metadata*
    # change (a rename, a chmod, as well as content), not creation; macOS's
    # own `st_birthtime` would be the true creation time there, but this
    # one field is what the Created column reads on every platform, the
    # same "one cross-platform stat field, not a per-OS branch in the
    # render path" rule the module doc's "no backend-specific branches"
    # line already holds the render path to -- see `_safe_ctime`.
    ctime: float | None = None
    # A `stat.filemode`-formatted permission string ("-rw-r--r--",
    # "drwxr-xr-x", ...) -- see `_safe_permissions`. `None` on the same
    # `stat()` failure `size_bytes`/`mtime`/`ctime` already treat as
    # "nothing to show" for that entry.
    permissions: str | None = None
    parent: "Node | None" = field(default=None, repr=False)
    children: list["Node"] | None = None
    expanded: bool = False
    load_error: bool = False
    load_error_reason: str | None = None  # e.g. "Permission denied", set with load_error
    # Set only on a search tab's own node (#56): its `children` are the
    # results, not a directory listing. Read it with `_search_of`, which
    # also covers a `Node` built before a hot reload added this field.
    search: "SearchState | None" = field(default=None, repr=False)
    # Set only on a Recents/tag sidebar tab's own node (#164): its
    # `children` are a virtual (non-filesystem) listing's own results, not
    # a directory read. A separate field from `search` above rather than
    # another of `SearchState`'s own scopes, because `chrome.py`'s address
    # bar renders a folder/This-Mac scope-toggle bar for anything
    # `_search_of` reports truthy on, which neither Recents nor a tag has
    # (just one fixed `mdfind` query, no second scope to toggle to) -- read
    # it with `_virtual_of` (`search.py`), which also covers a `Node` built
    # before a hot reload added this field.
    virtual: "VirtualListing | None" = field(default=None, repr=False)
    # The details table's own memoized (filter + sort) row list for this
    # node (#74), written and read by `views.details._row_list` --
    # `(key, rows)`, where `key` is everything that result depends on
    # (`children` itself, the sort column/direction, the filter text).
    # Holding `children` itself, rather than just `id(children)`, is
    # deliberate: `load_children` always replaces `children` with a brand
    # new list on every (re)load rather than mutating one in place, so a
    # stale cache entry's `children` reference simply never matches again
    # (by identity, via `views.details._row_list_key_matches` -- never
    # `==`, see its own doc) the moment this node is reloaded -- no
    # separate invalidation call needed anywhere a reload happens, and no
    # risk of a freed list's address being reused by an unrelated one, the
    # way a bare `id()` would be. `compare=False`: this is a cache, not
    # data -- two nodes that are otherwise identical must still compare
    # equal regardless of which one (if either) has been asked to
    # sort/filter its children yet.
    _row_cache: tuple[tuple, list["Node"]] | None = field(default=None, repr=False, compare=False)
    # Whether this entry is one `_is_hidden` would filter out while
    # `Model.show_hidden` is off (#75) -- set by `load_children` for every
    # child, including the ones it still lists (when `show_hidden=True`
    # was passed), so `views.details.details_table` can dim exactly the
    # rows a toggle would otherwise drop, rather than re-deriving the same
    # rule from `node.name`/`node.path` a second time. Always `False` for a
    # node `load_children` never touched (a search result, a synthetic
    # root) -- neither is ever hidden on this app's own terms.
    hidden: bool = False

    def subdirs(self) -> list["Node"]:
        """Loaded child directories in display order (empty if not loaded)."""
        return [c for c in (self.children or ()) if c.is_dir]


def _expanded_descendants(node: Node) -> list[Node]:
    """Every directory under `node` (any depth) with `expanded=True`,
    found by walking only already-loaded children -- same shape
    `views.details._tree_table_node` walks to build the `TreeTable`'s own
    `expanded` id list, just returning the `Node`s themselves rather than
    their ids. Used by `FileManager._visible_watch_targets` (#93) to find
    every outline level the details list view currently has open, so
    `enable_fs_watch` can watch each one, not just the active tab's own
    top-level folder. `node` itself is never included -- a caller that
    also wants `node` watched (the active tab's own cursor) already
    covers that separately, on its own full-fidelity terms
    (`FileManager._fw_watcher`)."""
    found: list[Node] = []
    for child in node.children or ():
        if not child.is_dir:
            continue
        if child.expanded:
            found.append(child)
        if child.children is not None:
            found.extend(_expanded_descendants(child))
    return found


def _safe_size(path: Path) -> int | None:
    try:
        return path.stat().st_size
    except OSError:
        return None


def _safe_mtime(path: Path) -> float | None:
    try:
        return path.stat().st_mtime
    except OSError:
        return None


def _safe_ctime(path: Path) -> float | None:
    """`stat()`'s own `st_ctime` for `Node.ctime` -- see that field's own
    doc for what this means on each platform. Same "a vanished/unreadable
    entry just means nothing to show" contract `_safe_size`/`_safe_mtime`
    already follow, not a raised error."""
    try:
        return path.stat().st_ctime
    except OSError:
        return None


def _safe_permissions(path: Path) -> str | None:
    """`Node.permissions`: `stat()`'s own mode bits rendered as
    `stat.filemode` would ("-rw-r--r--", "drwxr-xr-x", ...) -- the exact
    string `ls -l`'s own leftmost column prints, so it reads the same way
    on every platform this app runs on (Windows' own mode bits are mostly
    synthesized by its CRT, but `filemode` still formats whatever `stat()`
    reports there rather than raising). Same "unreadable means nothing to
    show" contract as `_safe_size`/`_safe_mtime`/`_safe_ctime`."""
    try:
        return stat_module.filemode(path.stat().st_mode)
    except OSError:
        return None


# Extensions macOS treats as an opaque package/bundle (#100) -- a real
# directory on disk, but something Finder *activates* as a single object
# (its own default app, via `open_path`) rather than ever navigating into
# by default; "Show Package Contents" (`ops._OpsMixin._show_package_
# contents`) is the one deliberate way back in. Suffix-only, same rule
# Finder itself uses -- nothing here actually inspects `Info.plist`/the
# bundle's own structure. ".app" is the common case the issue names; the
# rest are Apple's own other first-class bundle kinds that get exactly the
# same treatment system-wide.
_PACKAGE_SUFFIXES = frozenset(
    {
        ".app",
        ".bundle",
        ".framework",
        ".plugin",
        ".kext",
        ".prefpane",
        ".qlgenerator",
        ".saver",
        ".wdgt",
        ".xpc",
        ".component",
        ".docset",
    }
)


def _is_package_path(path: Path) -> bool:
    """Whether `path`'s own name ends in one of `_PACKAGE_SUFFIXES` --
    `_entry_is_dir`'s own carve-out, and the same check `views.overlays.
    context_menu_items`/`ops._OpsMixin._show_package_contents` use to
    decide whether "Show Package Contents" applies. Never checks `path.
    is_dir()` itself -- a caller that also needs to rule out a plain file
    coincidentally named e.g. "notes.app" makes that check of its own
    alongside this one (`_entry_is_dir` does exactly that)."""
    return path.suffix.lower() in _PACKAGE_SUFFIXES


def _entry_is_dir(path: Path) -> bool:
    """Whether a filesystem entry at `path` should be modeled as a
    navigable directory (#100): `Path.is_dir()`, with one carve-out -- a
    macOS-style package (`_is_package_path`) is a real directory on disk
    but acts like a single file everywhere in this app (Enter/double-
    click hands it to the OS's own default app, same as any other file,
    rather than navigating in). Used everywhere a `Node.is_dir` is first
    derived from a real filesystem entry (`load_children`, `_copy_entry_
    to`, `build_root`) -- never by code that needs the entry's *real*
    on-disk kind regardless of how the model displays it (`_copy_entry_
    to`'s own `shutil.copytree`-vs-`shutil.copy2` choice, which still
    has to walk a package's own directory tree to copy it)."""
    return _safe_is_dir(path) and not _is_package_path(path)


def _safe_is_dir(path: Path) -> bool:
    """`Path.is_dir()` that treats an entry it cannot `stat()` as not a
    directory. Python only swallows "doesn't exist"-style errors there, so a
    permission-denied entry (e.g. `/mnt/c/DumpStack.log.tmp` on WSL, system
    files on a Windows drive) used to raise and take the whole listing --
    and the app -- down with it."""
    try:
        return path.is_dir()
    except OSError:
        return False


# Absolute, so a `mdls` shadowed earlier on `$PATH` (a Homebrew/pip
# lookalike) can't be picked up instead of the system Spotlight CLI --
# `tags.py`'s own `_XATTR_BIN` makes the same call for `/usr/bin/xattr`.
_MDLS_BIN = "/usr/bin/mdls"


def _parse_mdls_date(text: str) -> float | None:
    """One `mdls -raw`-formatted date value ("2024-01-02 03:04:05 +0000"),
    as Unix epoch seconds, or `None` for `"(null)"` (the attribute was
    never set/indexed) or anything else this doesn't recognize. Same
    format, and the same parse, `search.py`'s own `_parse_mdfind_date`
    uses for `mdfind -attr` output -- duplicated here rather than shared,
    since `search.py` already imports `Node` from this module at runtime
    and importing back the other way would be a cycle (see this module's
    own `TYPE_CHECKING` guard above for why `search.py`'s own types can
    only be referenced here as strings)."""
    text = text.strip()
    if not text or text == "(null)":
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S %z").timestamp()
    except ValueError:
        return None


def date_added(path: Path) -> float | None:
    """Best-effort macOS Date Added (`kMDItemDateAdded`, Spotlight's own
    metadata for Finder's "Date Added" column) for `path`, or `None`
    everywhere else -- no Spotlight index to ask on Linux/Windows, the
    same macOS-only story `tags.py`'s own color tags and `places.py`'s own
    Recents already follow (and for the same reason: no cross-platform
    equivalent metadata to anchor on). `None` here too whenever `mdls` is
    missing, times out, exits non-zero, or the attribute was never
    indexed for this file (a volume Spotlight hasn't indexed, or indexing
    disabled) -- "nothing to show", not an error.

    Deliberately NOT read by `load_children`/populated onto `Node` at
    listing time: unlike `ctime`/`permissions` above (free riders on the
    `stat()` call every entry already pays), this needs one `mdls`
    subprocess per call, so shelling out for every entry in a folder just
    to populate a column most views don't even show by default
    (`settings.DEFAULT_HIDDEN_COLUMNS`) would visibly stall a large
    folder's first paint. A caller only reaches for this once a render
    actually needs the Date Added column for a visible row -- the same
    "compute the expensive thing only once it's actually requested" story
    `app.py`'s own `_tag_color_for` already follows for the Finder tag
    dot."""
    if sys.platform != "darwin":
        return None
    try:
        result = subprocess.run(
            [_MDLS_BIN, "-raw", "-name", "kMDItemDateAdded", str(path)],
            capture_output=True,
            timeout=1,
            text=True,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    return _parse_mdls_date(result.stdout)


# Windows' own `FILE_ATTRIBUTE_HIDDEN`/`FILE_ATTRIBUTE_SYSTEM` bits (the
# values `stat.FILE_ATTRIBUTE_HIDDEN`/`FILE_ATTRIBUTE_SYSTEM` carry on every
# platform, since Python's `stat` module defines the whole Windows attribute
# set unconditionally rather than only when actually running on Windows) and
# BSD/macOS's own `UF_HIDDEN` bit (`stat.UF_HIDDEN`), spelled out as plain
# ints here rather than read off the module-level `stat_module` import
# (added above for `_safe_permissions`'s own `filemode`): `_folder_signature`
# below already has its own local `stat` variable per entry, and reaching for
# `stat_module.FILE_ATTRIBUTE_HIDDEN` etc. here buys nothing over the literal
# -- these three bits never change across Python versions.
_FILE_ATTRIBUTE_HIDDEN = 0x2
_FILE_ATTRIBUTE_SYSTEM = 0x4
_UF_HIDDEN = 0x8000


def _is_hidden_by_attributes(st) -> bool:
    """Whether a `stat_result` (or any stat-shaped object a test fakes --
    see the issue's own "unit test of the Windows attribute rule with a
    fake stat") carries an OS-level hidden flag this app also treats as
    hidden. `st_file_attributes` only exists on a real Windows `stat()`
    result; `st_flags` only on a real macOS/BSD one -- `getattr(..., 0)`
    reads as "no bits set" on every other host (and on a fake missing
    either attribute entirely), so this is safe to call unconditionally,
    not just on the one platform each half actually means something on."""
    attributes = getattr(st, "st_file_attributes", 0)
    if attributes & (_FILE_ATTRIBUTE_HIDDEN | _FILE_ATTRIBUTE_SYSTEM):
        return True
    return bool(getattr(st, "st_flags", 0) & _UF_HIDDEN)


def _nautilus_hidden_names(dir_path: Path) -> frozenset[str]:
    """Names a Nautilus/GNOME Files-style `.hidden` file inside `dir_path`
    asks to be hidden -- one name per line, that convention's own format.
    Reading it is itself reading a dotfile, so it only ever changes what
    `load_children` filters, never whether `.hidden` itself shows (that's
    covered by the plain dotfile rule, same as any other dotfile). An
    unreadable or absent `.hidden` -- the overwhelmingly common case --
    means nothing extra is hidden, not that the whole listing failed."""
    try:
        text = (dir_path / ".hidden").read_text(encoding="utf-8", errors="replace")
    except OSError:
        return frozenset()
    return frozenset(line.strip() for line in text.splitlines() if line.strip())


def _is_hidden(name: str, path: Path, nautilus_hidden: frozenset[str]) -> bool:
    """Whether `load_children` filters `path` (named `name`) out while
    `Model.show_hidden` is off: a dotfile (every platform), a name
    `nautilus_hidden` lists (`_nautilus_hidden_names`, Linux/GNOME Files),
    or an OS attribute bit `_is_hidden_by_attributes` recognizes (Windows/
    macOS). A `stat()` failure here -- the entry vanished mid-scan, or is
    unreadable -- reads as "not hidden", the same "nothing extra to flag"
    story `_nautilus_hidden_names` has for its own missing/unreadable
    file: the surrounding loop's own `_safe_size`/`_safe_mtime` calls fail
    the same way on the same entry, and leave it listed either way."""
    if name.startswith(".") or name in nautilus_hidden:
        return True
    try:
        st = path.stat()
    except OSError:
        return False
    return _is_hidden_by_attributes(st)


# Splits on digit runs; the capturing group makes `re.split` keep them in
# the result, alternating non-digit/digit/non-digit/... starting and
# ending on a (possibly empty) non-digit chunk.
_DIGIT_RUN = re.compile(r"(\d+)")


def _natural_key(name: str) -> tuple:
    """Case-insensitive natural-sort key for one name: digit runs compare
    as numbers, so "file_2" sorts before "file_10" instead of after it
    (plain lexicographic comparison puts "file_10" first, since "1" < "2"
    character-by-character). Safe to compare across any two names despite
    mixing `str` and `int` elements: `_DIGIT_RUN`'s alternating split means
    same-index chunks are always both strings or both the converted
    `int` -- tuple comparison only ever reaches an index both sides have,
    and never compares a `str` against an `int` there, which Python has no
    ordering for. Which chunks to convert is decided by *position*, not by
    re-testing each chunk's own content: `_DIGIT_RUN.split` always
    alternates non-digit/digit/non-digit/..., starting and ending on a
    (possibly empty) non-digit chunk, so the digit runs are exactly the
    odd indices. Testing content instead (e.g. `chunk.isdigit()`) is wrong
    for names with digit-*like* characters `\\d` doesn't match -- superscript
    ('²') or circled ('①') digits are `str.isdigit()` but land in a
    non-digit chunk next to the split, so a content test would try to `int()`
    it and raise `ValueError`."""
    parts = _DIGIT_RUN.split(name.lower())
    return tuple(int(chunk) if i % 2 else chunk for i, chunk in enumerate(parts))


def _sort_key(node: Node) -> tuple[bool, tuple]:
    """Directories first, then a natural (digit-aware), case-insensitive
    name sort -- see `_natural_key`."""
    return (not node.is_dir, _natural_key(node.name))


def _invalid_rename_name(new_name: str) -> str | None:
    """None if `new_name` is safe to rename onto; otherwise a human-readable
    reason it's rejected. A path separator (`/`, or `os.sep`/`os.altsep` on
    this platform) makes `Path.with_name` raise `ValueError` instead of the
    `OSError` a failed rename raises, so it has to be caught here rather
    than relying on `_rename`'s own except clause (which only wraps the
    real `Path.rename` call, not the `with_name` that builds its argument).
    `"."` raises the exact same way (`".."` doesn't -- `with_name` only
    special-cases the bare current-directory dot -- but renaming onto it
    would, in effect, overwrite the parent folder itself, so it's rejected
    here too rather than let a real rename attempt sort that out). A
    leading dot otherwise is *not* rejected here (#75): it used to be, back
    when `load_children` always skipped dotfiles and a renamed entry would
    silently vanish on the next refresh -- now that `Model.show_hidden` can
    show it, `_renaming_to_hidden` below drives a warn-and-confirm instead
    of an outright refusal (`FileManager._commit_edit`'s own guard)."""
    separators = {"/", os.sep, os.altsep} - {None}
    if any(sep in new_name for sep in separators):
        return "name can't contain a path separator"
    if new_name in (".", ".."):
        return "that name can't be used"
    return None


def _renaming_to_hidden(new_name: str) -> bool:
    """Whether committing a rename to `new_name` would hide the entry
    (`_is_hidden`'s own dotfile rule) -- `FileManager._commit_edit`'s cue to
    warn ('will be hidden') with Use '.' / Cancel instead of renaming
    straight away. Only the dotfile rule applies here: the Windows-
    attribute/macOS-flag/Nautilus-list rules are properties of the entry
    already on disk, not of a name being typed into a rename box. `"."`/
    `".."` start with a dot too but aren't a hiding gesture at all --
    `_invalid_rename_name` already rejects both outright, with "that name
    can't be used", before a caller would reach this check -- so they're
    excluded here too rather than warning about something that was never
    going to rename anyway."""
    return new_name.startswith(".") and new_name not in (".", "..")


def _unique_sibling_name(parent: Node, base: str, suffix: str = "") -> str:
    """The first of `base+suffix`, `base 2+suffix`, `base 3+suffix`, ... that
    isn't already a name in `parent.children` (case-insensitive, matching a
    case-insensitive filesystem's own collision rule -- same check `_rename`
    makes). Used for New Folder's "untitled folder"/"untitled folder 2"/...
    and Duplicate/Paste's "name copy"/"name copy 2"/..., Finder's own
    numbering for both."""
    existing = {c.name.lower() for c in (parent.children or ())}
    name = f"{base}{suffix}"
    if name.lower() not in existing:
        return name
    n = 2
    while True:
        name = f"{base} {n}{suffix}"
        if name.lower() not in existing:
            return name
        n += 1


def _claim_unique_sibling_path(parent_path: Path, base: str, suffix: str = "") -> Path:
    """Same numbering as `_unique_sibling_name` (`base+suffix`, `base
    2+suffix`, ...), but claims the winning name atomically on the real
    filesystem (`O_CREAT|O_EXCL`) instead of only checking the in-memory
    model, retrying the next number on `FileExistsError` -- Compress's own
    counterpart to the race `_copy_entry_to`'s own docstring says #196
    already fixed for Duplicate/Paste. `_unique_sibling_name` alone would
    let two overlapping Compress jobs on the same folder both pick
    "alpha.zip" (neither one is in `parent.children` until its job
    finishes), or clobber an "alpha.zip" that exists on disk but isn't in
    the model yet (a stale listing, or a hidden/dotfile entry) -- this
    closes both, the same way `_copy_entry_to` closes them for a plain
    file copy. Returns the claimed path, left behind as an existing empty
    file for the caller to open and overwrite (e.g. `zipfile.ZipFile(path,
    "w", ...)`)."""
    name = f"{base}{suffix}"
    n = 1
    while True:
        candidate = parent_path / name
        try:
            fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            n += 1
            name = f"{base} {n}{suffix}"
            continue
        os.close(fd)
        return candidate


def _node_for_new_path(path: Path, parent: Node | None, *, is_dir: bool | None = None) -> Node:
    """Builds the `Node` for something just created on disk at `path`,
    parented under `parent` -- the `size_bytes`/`mtime`/`ctime`/
    `permissions` construction `_new_document`, `_make_alias`, and
    `_finish_compress` (#100) would otherwise each repeat. `is_dir`
    defaults to the real on-disk kind (`_entry_is_dir`, which follows a
    symlink -- `_make_alias`'s own "a folder alias is still navigable"
    case); a caller that already knows better (`_finish_compress`'s own
    "the new archive is always a file") can pass it explicitly instead of
    paying for another `stat` call. A directory's own `size_bytes` is
    always `None`, same as every other create-action's own Node -- recursive
    sizing is Get Info's own job (#210), not computed inline here. `parent`
    is `None` for a path with no app-model parent of its own -- an OS
    file drop (`ops._node_for_dropped_path`, #53): the real destination
    `Node` `_plan_paste_one`/`_plan_move_one` build is always the batch's
    own `parent` argument, never this field, so leaving it unset there
    costs nothing."""
    if is_dir is None:
        is_dir = _entry_is_dir(path)
    return Node(
        name=path.name,
        path=path,
        is_dir=is_dir,
        size_bytes=None if is_dir else _safe_size(path),
        mtime=_safe_mtime(path),
        ctime=_safe_ctime(path),
        permissions=_safe_permissions(path),
        parent=parent,
    )


def _copy_entry_to(source: Node, new_path: Path, parent: Node) -> Node:
    """Copy `source`'s file (or, recursively, its whole directory tree) onto
    `new_path` and return the `Node` for it, parented under `parent` --
    shared by `_duplicate`/`_plan_duplicate_one`, `_plan_paste_one`
    (possibly a different folder), and `_plan_move_one`'s own cross-device
    branch. Raises `FileExistsError` if `new_path` is already there --
    for a directory that's just `copytree`'s own default (it never touches
    an existing destination); a file gets the same treatment here via
    `O_CREAT|O_EXCL`, since `copy2` alone would otherwise silently overwrite
    it. This is what lets a caller picking a Finder-style "name copy"/"name
    copy 2"/... claim a name atomically and retry the next number on
    collision (`ops._copy_entry_auto_rename`) instead of trusting a name it
    only checked was free a moment earlier against a model (`Node.children`)
    that doesn't yet list another in-flight job's own still-running output
    (#196) -- the race two overlapping Duplicate/Paste batches used to hit.
    Any other `OSError` is a real failure, same as before; the caller
    reports it as a message, same as `_rename`'s own disk-op failures."""
    # The real on-disk kind, not `source.is_dir` -- a package (#100) keeps
    # `Node.is_dir=False` (`_entry_is_dir`) but is still a real directory
    # `copy2` can't copy; this still has to walk it like any other folder.
    source_is_real_dir = source.path.is_dir()
    if source_is_real_dir:
        shutil.copytree(source.path, new_path)
    else:
        fd = os.open(new_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        os.close(fd)
        shutil.copy2(source.path, new_path)
    is_dir = _entry_is_dir(new_path)
    return Node(
        name=new_path.name,
        path=new_path,
        is_dir=is_dir,
        size_bytes=None if source_is_real_dir else _safe_size(new_path),
        mtime=_safe_mtime(new_path),
        ctime=_safe_ctime(new_path),
        permissions=_safe_permissions(new_path),
        parent=parent,
    )


def _stat_or_none(path: Path):
    try:
        return path.stat()
    except OSError:
        return None


# A folder this small is never worth a thread pool.
_PARALLEL_STAT_MIN = 64
# Entries stat'ed one at a time to time the filesystem before deciding.
_STAT_PROBE = 16
# A `stat()` slower than this on average (seconds) means the filesystem is
# round-trip bound (a Windows drive seen from WSL, a network share): fan out.
# Local disks answer in a few microseconds, where threads only add overhead.
_SLOW_STAT_SECONDS = 0.0002


def _stat_all(entries: list[Path]) -> list:
    """`stat()` of every entry (`None` where it fails), in order. On a slow
    filesystem each call costs about a millisecond, so a folder of a few
    thousand files took many seconds to list. The calls release the GIL: after
    timing the first few, a slow filesystem's remaining entries are stat'ed
    from a pool of threads; a fast one keeps the plain loop."""
    if len(entries) < _PARALLEL_STAT_MIN:
        return [_stat_or_none(p) for p in entries]
    start = time.perf_counter()
    head = [_stat_or_none(p) for p in entries[:_STAT_PROBE]]
    if (time.perf_counter() - start) / _STAT_PROBE < _SLOW_STAT_SECONDS:
        return head + [_stat_or_none(p) for p in entries[_STAT_PROBE:]]
    with ThreadPoolExecutor(max_workers=16) as pool:
        return head + list(pool.map(_stat_or_none, entries[_STAT_PROBE:], chunksize=32))


def load_children(node: Node, *, show_hidden: bool = False) -> None:
    """Read `node`'s immediate children (one level only), hidden entries
    (`_is_hidden`) dropped unless `show_hidden`, directories sorted first.
    A kept hidden entry (`show_hidden=True`) still gets `Node.hidden=True`,
    so a caller painting it (`views.details.details_table`) can dim it
    without re-deriving the same rule. On an unreadable directory
    (`PermissionError`/other `OSError` -- e.g. macOS blocking `~/Documents`
    for some terminals under its privacy sandbox), leaves it empty and
    flags `load_error`, with `load_error_reason` set to the OS's own
    message (`exc.strerror`) so a caller can tell the user *why*, not just
    that it failed. Files are a no-op."""
    if not node.is_dir:
        return
    try:
        entries = list(node.path.iterdir())
    except OSError as exc:
        node.children = []
        node.load_error = True
        node.load_error_reason = exc.strerror or str(exc)
        return
    nautilus_hidden = _nautilus_hidden_names(node.path)
    kids = []
    for child, st in zip(entries, _stat_all(entries)):
        # One `stat()` per entry, shared by every field below (see `_stat_all`).
        name = child.name
        hidden = name.startswith(".") or name in nautilus_hidden or (st is not None and _is_hidden_by_attributes(st))
        if hidden and not show_hidden:
            continue
        is_real_dir = st is not None and stat_module.S_ISDIR(st.st_mode)
        kids.append(
            Node(
                name=name,
                path=child,
                is_dir=is_real_dir and not _is_package_path(child),
                size_bytes=None if is_real_dir or st is None else st.st_size,
                mtime=None if st is None else st.st_mtime,
                ctime=None if st is None else st.st_ctime,
                permissions=None if st is None else stat_module.filemode(st.st_mode),
                parent=node,
                hidden=hidden,
            )
        )
    kids.sort(key=_sort_key)
    node.children = kids
    node.load_error = False
    node.load_error_reason = None


def ensure_loaded(node: Node, *, show_hidden: bool = False) -> None:
    """Load `node`'s children once; cheap no-op if already loaded or a
    file. `show_hidden` only matters the first time -- a node already
    loaded keeps whatever filter it was loaded under until something
    explicitly reloads it (`FileManager._toggle_show_hidden`/`_refresh`)."""
    if node.is_dir and node.children is None:
        load_children(node, show_hidden=show_hidden)


def _folder_signature(path: Path) -> tuple[tuple[str, int, int], ...] | None:
    """A cheap, dependency-free stamp of `path`'s own immediate listing, used
    by `FileManager.enable_fs_watch` to notice an external change (Finder,
    another terminal, `rm`/`mv`, ...) with no OS-level watcher (inotify/
    FSEvents/ReadDirectoryChangesW) and no new runtime dependency -- just a
    `stat()` per entry, on the one folder the active tab is showing. Skips
    dotfile entries unconditionally -- unlike `load_children`, this never
    checks `Model.show_hidden` (#75's own watch-side gap: a session with
    hidden files shown still won't notice an external dotfile-only edit
    until something else reloads the folder) -- so routine hidden-file
    churn the app never displays by default (Finder rewriting `.DS_Store`,
    `.git` working) doesn't trigger a visible refresh; a visible<->hidden
    rename still changes the visible set either way. Each remaining
    entry's (name, mtime, size), sorted so creation order
    doesn't matter -- changes on an add, a remove, a rename, or a rewrite of
    an entry's own content/metadata. An entry that disappears mid-scan (a
    race with another process's own delete/rename) is just skipped rather
    than failing the whole signature. `None` means `path` itself can't be
    read right now (just deleted, or a permission revoked); callers treat
    that as "nothing new to report" for the purpose of noticing a change --
    `_report_load_error` is what surfaces that failure, the next time
    something actually reloads this folder."""
    try:
        listing = []
        for entry in os.scandir(path):
            if entry.name.startswith("."):
                continue
            try:
                stat = entry.stat(follow_symlinks=False)
            except OSError:
                continue
            listing.append((entry.name, stat.st_mtime_ns, stat.st_size))
    except OSError:
        return None
    return tuple(sorted(listing))


# Above this many entries, `_FolderSnapshot` stops taking `_folder_signature`'s
# own full per-entry `stat()` pass at all, and relies solely on
# `_folder_quick_signature` -- the same per-entry cost that makes a huge
# folder slow to *open* in the first place (#74) would otherwise be paid
# again every watch tick, on a timer, for as long as that folder stays the
# active tab. The accepted tradeoff above this limit: a same-name content
# or metadata rewrite of an existing entry (`_touch`-style, no add/remove/
# rename) goes unnoticed by the watch until something else reloads the
# folder anyway (a manual refresh, navigating away and back) -- an add,
# remove, or rename is still caught at any size, since those always change
# the quick signature too (see its own doc). A folder at or under the
# limit keeps exactly today's full-fidelity watch.
_FULL_STAT_WATCH_LIMIT = 1000


def _folder_quick_signature(path: Path) -> tuple[int, int] | None:
    """`(path's own mtime in nanoseconds, how many non-dotfile entries it
    holds)` -- dotfiles excluded unconditionally, same `Model.show_hidden`-
    blind gap `_folder_signature`'s own doc calls out. A stamp cheap
    enough to take every watch tick even against a
    folder with tens of thousands of entries: one `stat()` call for the
    directory itself, plus one `scandir()` pass that never calls `.stat()`
    on any individual entry (unlike `_folder_signature`'s own full pass
    below, which is exactly the per-entry cost this exists to avoid paying
    on a timer). Catches an add, a remove, or a rename of any entry --
    every one of those changes the directory's own mtime and its entry
    count (removing and immediately re-adding an entry of the same name,
    the one case that leaves the count unchanged, still bumps the
    directory's own mtime) -- but not a rewrite of an existing entry's own
    content or metadata, which touches only *that entry's* mtime, never
    the directory's. `None` on an unreadable `path`, same "nothing new to
    report" contract `_folder_signature` itself documents. Edge case on a
    filesystem with coarse (one-second) mtime resolution -- FAT, older
    HFS+: removing one entry and adding another within the same second
    can leave both the count and the directory's own mtime unchanged, so
    that swap goes undetected until something else changes the directory
    again."""
    try:
        dir_mtime_ns = path.stat().st_mtime_ns
        count = sum(1 for entry in os.scandir(path) if not entry.name.startswith("."))
    except OSError:
        return None
    return (dir_mtime_ns, count)


def _full_stat_affordable(quick: tuple[int, int] | None) -> bool:
    """Whether `_folder_signature`'s own full per-entry `stat()` pass is
    still cheap enough to take -- `quick`'s own entry count (its second
    element), within `_FULL_STAT_WATCH_LIMIT`. `quick is None` (the
    directory itself couldn't even be read) means there is nothing to
    affordably stat either."""
    return quick is not None and quick[1] <= _FULL_STAT_WATCH_LIMIT


class _FolderSnapshot:
    """The baseline `FileManager.enable_fs_watch` diffs the active folder
    against -- the filesystem-watch analogue of `ModuleWatcher` (quadraui's
    hot-reload baseline). Keeps one baseline *per path*, not just the most
    recently watched one, so a tab switch or a drill-down to a folder this
    session has never watched before doesn't itself read as "changed" --
    `changed()` takes that folder's first baseline silently and reports
    nothing new. A folder this session *has* watched before (switch away
    and back) keeps comparing against its own last-known listing, so a real
    external edit made while a different tab was active is still caught the
    moment this one becomes active again -- the only thing a navigation-time
    check needs to buy.

    Each baseline is `(quick, full)`: `quick` (`_folder_quick_signature`) is
    always taken and always compared, cheap at any folder size; `full`
    (`_folder_signature`'s own per-entry pass) is only taken -- and only
    compared -- while `_full_stat_affordable` says the folder is still
    small enough for that to be cheap (see `_FULL_STAT_WATCH_LIMIT`'s own
    doc for the tradeoff above that size)."""

    def __init__(self) -> None:
        self._signatures: dict[
            Path, tuple[tuple[int, int] | None, tuple[tuple[str, int, int], ...] | None]
        ] = {}

    def snapshot(self, path: Path) -> None:
        """Record (or re-arm) `path`'s current listing as its baseline."""
        quick = _folder_quick_signature(path)
        full = _folder_signature(path) if _full_stat_affordable(quick) else None
        self._signatures[path] = (quick, full)

    def changed(self, path: Path) -> bool:
        """`True` when `path`'s listing differs from its last-recorded
        baseline. A `path` with no baseline yet takes one now and reports no
        change -- arriving somewhere isn't itself an edit. Otherwise
        read-only: comparing against an existing baseline never updates it;
        `snapshot()` is the explicit re-arm, done after a change is actually
        acted on (see `FileManager.fs_watch_if_changed`)."""
        if path not in self._signatures:
            self.snapshot(path)
            return False
        prev_quick, prev_full = self._signatures[path]
        quick = _folder_quick_signature(path)
        if prev_full is not None and _full_stat_affordable(quick):
            # Small enough for the full per-entry pass to be the sole
            # judge, same as before #74 existed: the quick signature's own
            # directory mtime changes on dotfile churn too (`.DS_Store`
            # rewrites, `.git` working) -- see its own doc -- and within
            # this limit there's no need to let that trigger a visible
            # refresh the full signature itself would veto, the same way a
            # hidden-only change already doesn't above the limit.
            return _folder_signature(path) != prev_full
        return quick != prev_quick


# Hard cap on how many folders `FileManager._fw_extra` (#93) watches at
# once, across every expanded outline level, open Miller column, and
# preview-pane folder-summary target the active tab currently has in
# play -- a session with many outline levels expanded (or that's walked
# through many columns/previews over time) could otherwise grow this
# set, and the per-tick `stat()` cost it pays, without bound. Beyond
# this many, `_VisibleFolderWatch.changed`/`.snapshot` drop the least-
# recently-touched baseline to make room for a new one -- same "most-
# recently-useful wins" tradeoff `_FULL_STAT_WATCH_LIMIT` makes for a
# single huge folder, just across folders instead of within one. A
# folder that's still actually visible gets re-touched every tick (see
# `FileManager._visible_watch_targets`), so it never ages out on its
# own -- only a folder that stopped being visible (collapsed, a column
# dropped, a different row previewed) can ever be the oldest one.
_MAX_WATCHED_FOLDERS = 64


class _VisibleFolderWatch:
    """Baselines for every folder `FileManager` watches besides the active
    tab's own cursor (`_FolderSnapshot` above already covers that one,
    full-fidelity) -- each expanded outline level, each open column-view
    column, and the preview pane's own folder-summary target (#93).
    Quick-signature only (`_folder_quick_signature`): cheap enough to
    take every tick against however many of these are in play at once,
    unlike `_FolderSnapshot`'s optional full per-entry pass. Capped at
    `_MAX_WATCHED_FOLDERS`, oldest (least-recently touched) baseline
    dropped first once that cap is exceeded -- see its own doc."""

    def __init__(self, maxsize: int = _MAX_WATCHED_FOLDERS) -> None:
        self._maxsize = maxsize
        self._signatures: "OrderedDict[Path, tuple[int, int] | None]" = OrderedDict()

    def changed(self, path: Path) -> bool:
        """`True` when `path`'s quick listing differs from its last-
        recorded baseline. A `path` with no baseline yet takes one now
        (also moving it to the back of the eviction queue) and reports no
        change, same "arriving isn't an edit" rule `_FolderSnapshot.changed`
        follows."""
        if path not in self._signatures:
            self.snapshot(path)
            return False
        return _folder_quick_signature(path) != self._signatures[path]

    def snapshot(self, path: Path) -> None:
        """Record (or re-arm) `path`'s current quick signature as its
        baseline, moving it to the back of the eviction queue (the most
        recently touched), then drops the oldest entries past `maxsize`."""
        self._signatures.pop(path, None)
        self._signatures[path] = _folder_quick_signature(path)
        while len(self._signatures) > self._maxsize:
            self._signatures.popitem(last=False)


def _is_under(path: Path, ancestor: Path) -> bool:
    return path == ancestor or ancestor in path.parents


def _reparent_paths(node: Node) -> None:
    """After `node.path` changes (a rename), fix every already-loaded
    descendant's cached `path` to sit under it. Children were computed by
    `iterdir()` under the old path and would otherwise keep pointing at a
    location that no longer exists once the rename lands on disk."""
    for child in node.children or ():
        child.path = node.path / child.name
        _reparent_paths(child)


def _list_templates() -> list[Path]:
    """Every plain, non-hidden file directly in `~/Templates` (#100) --
    GNOME Files/Nautilus's own "New Document" convention: whatever a user
    drops there becomes one more entry in that submenu
    (`views.overlays.new_document_menu_items`), copied verbatim by `ops.
    _OpsMixin._new_document`. Sorted the same natural, case-insensitive
    order `_sort_key` uses for a real folder listing. Empty -- not an
    error -- when the folder doesn't exist, isn't readable, or holds
    nothing but subfolders/dotfiles, same "nothing extra to offer" story
    `_nautilus_hidden_names` already tells for its own missing file; this
    is a Linux/GNOME-only convention, so an empty list is also exactly
    what every other platform's `$HOME` gives here, with no platform
    branch needed to get that."""
    try:
        entries = list((Path.home() / "Templates").iterdir())
    except OSError:
        return []
    return sorted(
        (p for p in entries if p.is_file() and not p.name.startswith(".")),
        key=lambda p: _natural_key(p.name),
    )


def _zip_write_entry(zf: zipfile.ZipFile, path: Path, arcname: str) -> None:
    """Writes `path` (a file, or a whole directory tree) into `zf` under
    `arcname` -- `_zip_entries`'s own per-item body, one call per
    top-level thing Compress (#100) was asked to archive. A directory's
    own entry is written too (an empty folder is represented in the
    archive, not silently dropped), ahead of walking its contents."""
    if path.is_dir():
        zf.write(path, arcname)
        for child in sorted(path.rglob("*")):
            rel = child.relative_to(path).as_posix()
            zf.write(child, f"{arcname}/{rel}")
    else:
        zf.write(path, arcname)


def _zip_entries(
    paths: list[Path],
    parent_path: Path,
    base: str,
    suffix: str = ".zip",
    *,
    should_cancel: Callable[[], bool] | None = None,
    report: Callable[[int, int], None] | None = None,
) -> Path | None:
    """Claims a zip archive's name under `parent_path` atomically
    (`_claim_unique_sibling_path` -- the #100 overwrite/corruption race
    that function's own doc covers) and fills it with every one of
    `paths` under its own top-level name -- Compress: one selected
    folder's whole tree, or (a multi-row Compress) each selected item
    side by side, the same way Finder's own "Archive.zip" bundles a
    multi-row selection. Runs entirely off the dispatch thread, on
    `ops._OpsMixin._task_engine`'s own worker thread (`ops._OpsMixin.
    _run_compress_batch`) -- no `self.actions`/model touch happens here
    at all; `ops._OpsMixin._finish_compress` is what adds the finished
    archive (at the path this function actually claimed, which may have
    a different number suffix than `base` first guessed) to the model,
    once this function (and the `Task` wrapping it) returns.

    `should_cancel` (`Task.cancel.is_set`, #198's own Show Tasks Cancel)
    is checked between top-level entries, same as every other batch job
    here; `report` (`items_done` out of `len(paths)`) is what lets the
    Show Tasks overlay's own progress gauge move for this job instead of
    sitting at "working…" the whole time. Either a cancel or a genuine
    failure mid-write (a vanished source, a full disk) deletes the
    partly-written archive rather than leaving a corrupt `name.zip`
    behind with no model row to ever clean it up -- a cancel returns
    `None` instead of raising, so `_finish_compress` can tell "nothing to
    add" apart from a real `task.error`."""
    dest = _claim_unique_sibling_path(parent_path, base, suffix)
    try:
        with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED) as zf:
            for i, path in enumerate(paths):
                if should_cancel is not None and should_cancel():
                    dest_incomplete = True
                    break
                _zip_write_entry(zf, path, path.name)
                if report is not None:
                    report(i + 1, 0)
            else:
                dest_incomplete = False
    except BaseException:
        dest.unlink(missing_ok=True)
        raise
    if dest_incomplete:
        dest.unlink(missing_ok=True)
        return None
    return dest


def build_root(root_path: Path, *, show_hidden: bool = False) -> Node:
    """A filesystem root (`/`, `C:\\`), loaded one level deep. Every other
    node hangs off one of these -- see `FileManager._node_for`."""
    root = Node(name=root_path.name or str(root_path), path=root_path, is_dir=_entry_is_dir(root_path))
    ensure_loaded(root, show_hidden=show_hidden)
    root.expanded = True
    return root
