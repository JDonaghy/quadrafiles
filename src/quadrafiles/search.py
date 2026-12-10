"""Finder-style search (#56): a search tab whose listing is the result set.

A search runs on a daemon thread (`_search_worker`), never in `render()` or
the handler, and hands its results over through `SearchState.pending`; the
thread posts `SEARCH_WAKE` through the waker and the wake, dispatched on the
run loop's own thread, moves them into the tab (`FileManager.
_drain_searches`). Two scopes, Finder's own: the folder the search started
from (walk its subfolders -- every OS, and what the test suite drives) and
"This Mac" (Spotlight's `mdfind`, macOS only). Both match names only,
case-insensitively, and skip dotfiles unless `Model.show_hidden` was on
when the search started (`SearchState.show_hidden`, #75) -- a snapshot,
not a live read: a search already running keeps whichever value it
started with even if the toggle flips mid-search, the same "no reach back
into live `FileManager` state" story the rest of this module's worker-
thread design already follows.

Results are *detached* `Node`s (`parent is None`): giving each one a real
parent chain would mean `_node_for` reading every ancestor directory on the
UI thread. Anything that needs the real model node -- navigating into a
folder result, rename, trash, Get Info -- resolves it by path
(`FileManager._resolve_result`).

`VirtualListing` (#164) reuses that same detached-`Node`-rows/worker-thread/
`SEARCH_WAKE` contract for a sidebar virtual folder -- Recents (`mdfind`
ordered by `kMDItemLastUsedDate`) or one Finder tag color (`mdfind
"kMDItemUserTags == '<tag>'"`) -- neither of which has any text to type or a
folder/This-Mac scope to toggle between, just one fixed `mdfind` invocation;
see its own doc for why that keeps it a separate class/`Node` field rather
than another `SearchState` scope. Both are macOS-only: `mdfind` has no
non-mac equivalent, the same reasoning `places.py`/`tags.py` already use for
their own macOS-only features.

Framework-free -- no `quadraui` import. `quadrafiles.app` re-exports
every public name here; tests and `--reload` keep importing them from
there.
"""

from __future__ import annotations

import os
import subprocess
import sys
import shutil
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Iterable, Iterator

from .fs import Node, _is_under

SEARCH_WAKE = "quadrafiles.search"
SEARCH_SCOPE_FOLDER = "folder"
SEARCH_SCOPE_MAC = "mac"
SEARCH_SCOPE_ACTION_PREFIX = "fm:search:scope:"
SEARCH_FIELD_ACTION = "fm:search:field"  # the address bar's search field, see `_search_field_segment`
SEARCH_RESULT_CAP = 1000  # past this many hits the search stops, like a capped Finder window
_SEARCH_POST_INTERVAL = 0.15  # seconds between wakes while results stream in


class SearchState:
    """One running (or finished) search. The worker thread only ever touches
    `pending`/`done`/`capped`/`error` (under `lock`) and reads `cancel`; the
    run-loop thread drains `pending` into the tab's `node.children` and sets
    `finished` once it has drained a `done` search, which tells the worker to
    stop re-posting its final wake."""

    def __init__(self, query: str, scope: str, root: Node, node: Node, *, show_hidden: bool = False) -> None:
        self.query = query
        self.scope = scope
        self.root = root  # the folder the search was started from
        self.node = node  # the search tab's own node
        # `Model.show_hidden` at the moment this search started -- a
        # snapshot the worker thread reads with no further synchronization
        # needed, since nothing ever writes it again after `__init__`.
        self.show_hidden = show_hidden
        self.lock = threading.Lock()
        self.pending: list[Node] = []
        self.done = False
        self.capped = False
        self.error: str | None = None
        self.finished = False
        self.cancel = threading.Event()


def _search_of(node: Node | None) -> SearchState | None:
    """`node`'s search, if it is a search tab's node."""
    return getattr(node, "search", None)


def _result_node(path: Path) -> Node | None:
    """A detached result row for `path` (see this section's doc), or `None`
    if it vanished between being found and being stat'ed."""
    try:
        st = path.stat()
    except OSError:
        return None
    is_dir = os.path.isdir(path)
    return Node(
        name=path.name,
        path=path,
        is_dir=is_dir,
        size_bytes=None if is_dir else st.st_size,
        mtime=st.st_mtime,
    )


def _walk_matches(root: Path, query: str, *, show_hidden: bool = False) -> Iterator[Path]:
    """Every entry below `root` whose name contains `query`
    (case-insensitive), breadth of each folder before its subfolders.
    Dotfiles/dot folders are skipped -- and dot folders not descended
    into at all -- unless `show_hidden`; this only applies the plain
    dotfile rule, not the fuller `fs._is_hidden` (Windows attributes,
    macOS flags, a Nautilus `.hidden` list): a per-entry `stat()`/`.hidden`
    read for every file a whole-subtree walk visits is a cost the active
    folder's own single-level `load_children` doesn't pay, so this search
    worker doesn't either. Symlinked folders aren't followed, and an
    unreadable folder is skipped rather than ending the search."""
    q = query.lower()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        if not show_hidden:
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            filenames = [f for f in filenames if not f.startswith(".")]
        dirnames.sort()
        base = Path(dirpath)
        for name in [*dirnames, *sorted(filenames)]:
            if q in name.lower():
                yield base / name


def _mdfind_lines(argv: list[str]) -> Iterator[str]:
    """Runs one `mdfind` invocation (`argv`, the full argument list
    including `"mdfind"` itself) and yields its stdout one line at a time
    as it streams. Closing the generator early kills the subprocess.
    Shared by `_mdfind`/`_mdfind_recents`/`_mdfind_tag` below -- the
    Popen/iterate/kill shape is identical across all three; only the
    argument list differs."""
    proc = subprocess.Popen(
        argv,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
        text=True,
    )
    try:
        assert proc.stdout is not None
        for line in proc.stdout:
            yield line.rstrip("\n")
    finally:
        proc.kill()
        proc.wait()


def _mdfind(query: str) -> Iterator[str]:
    """Spotlight's name search (`mdfind -name`), one path per line as it
    streams."""
    return _mdfind_lines(["mdfind", "-name", query])


def default_spotlight() -> Callable[[str], Iterable[str]] | None:
    """The "This Mac" search runner on this host: `mdfind` on macOS, `None`
    (no This Mac scope offered) anywhere else."""
    if sys.platform == "darwin" and shutil.which("mdfind"):
        return _mdfind
    return None


def _parse_mdfind_date(text: str) -> float | None:
    """One Spotlight-formatted date value (`"2024-01-02 03:04:05 +0000"`)
    as Unix epoch seconds, or `None` for `"(null)"` (never used/not
    indexed) or anything else this doesn't recognize."""
    text = text.strip()
    if not text or text == "(null)":
        return None
    try:
        return datetime.strptime(text, "%Y-%m-%d %H:%M:%S %z").timestamp()
    except ValueError:
        return None


def _parse_mdfind_attr_lines(lines: Iterable[str], attr: str) -> Iterator[tuple[str, float | None]]:
    """Parses `mdfind -attr <attr> ...`'s own stdout shape -- one block per
    result: the path on its own line, then `"<attr> = <value>"`, then a
    blank line before the next block -- into `(path, epoch_seconds)` pairs.
    `mdfind -attr` prints the requested attribute right alongside each
    path in the one call already being made, so there is no need for a
    second `mdls` subprocess per row to read it precisely."""
    path: str | None = None
    for line in lines:
        if not line.strip():
            path = None
            continue
        if path is None:
            path = line
            continue
        _, _, value = line.partition("=")
        yield path, _parse_mdfind_date(value)
        path = None


def _mdfind_recents(home: Path) -> Iterator[str]:
    """Finder's own Recents (#164): every file/folder under `home` Spotlight
    has indexed a recent `kMDItemLastUsedDate` for (`-onlyin home`, scoped
    the same way Finder's own Recents smart folder is), most-recently-used
    first -- the order Finder's own Recents shows, and the order
    `_virtual_listing_worker` keeps rather than re-sorting (`sort_key=None`
    for `kind == "recents"`, `FileManager._run_virtual_listing`). Reading
    `kMDItemLastUsedDate` takes one `-attr` flag on this same `mdfind` call
    (`_parse_mdfind_attr_lines`), not a second `mdls` call per row."""
    lines = _mdfind_lines(
        [
            "mdfind",
            "-onlyin",
            str(home),
            "-attr",
            "kMDItemLastUsedDate",
            "kMDItemLastUsedDate >= $time.today(-30)",
        ]
    )
    pairs = sorted(_parse_mdfind_attr_lines(lines, "kMDItemLastUsedDate"), key=lambda pair: -(pair[1] or 0.0))
    for path, _ in pairs:
        yield path


def _mdfind_tag(tag: str, home: Path) -> Iterator[str]:
    """Finder's own per-tag virtual folder (#164): every file/folder under
    `home` carrying `tag` as one of its `kMDItemUserTags` -- one of
    `tags.TAG_COLOR_NAMES`, this app's whole tag vocabulary (see that
    module's own doc on why it stops at Finder's 7 built-in colors)."""
    return _mdfind_lines(["mdfind", "-onlyin", str(home), f"kMDItemUserTags == '{tag}'"])


def default_recents_query() -> Callable[[], Iterable[str]] | None:
    """The sidebar's Recents runner on this host: `mdfind` scoped to the
    home folder on macOS, `None` anywhere else -- which hides the Recents
    row entirely (`places.drop_unsupported_virtual_places`), not shown with
    nothing to run."""
    if sys.platform == "darwin" and shutil.which("mdfind"):
        return lambda: _mdfind_recents(Path.home())
    return None


def default_tag_query() -> Callable[[str], Iterable[str]] | None:
    """The sidebar's per-tag runner on this host, `tag -> paths`: `mdfind`
    scoped to the home folder on macOS, `None` anywhere else."""
    if sys.platform == "darwin" and shutil.which("mdfind"):
        return lambda tag: _mdfind_tag(tag, Path.home())
    return None


def _search_worker(state: SearchState, waker, spotlight: Callable[[str], Iterable[str]] | None) -> None:
    """The search thread: find matches, hand them over in batches, and keep
    posting `SEARCH_WAKE` until the run loop has drained the final batch --
    the same re-post-until-acknowledged safety net `_fs_watch_loop`'s doc
    gives, for a backend that drops or coalesces a wake."""
    if state.scope == SEARCH_SCOPE_MAC and spotlight is not None:
        source = (Path(p) for p in spotlight(state.query) if p)
    else:
        source = _walk_matches(state.root.path, state.query, show_hidden=state.show_hidden)
    count = 0
    last_post = 0.0
    try:
        for path in source:
            if state.cancel.is_set():
                return
            if not state.show_hidden and any(part.startswith(".") for part in path.parts):
                continue  # Spotlight returns dotfiles; respect the toggle same as a folder walk does
            node = _result_node(path)
            if node is None:
                continue
            with state.lock:
                state.pending.append(node)
            count += 1
            if count >= SEARCH_RESULT_CAP:
                with state.lock:
                    state.capped = True
                break
            now = time.monotonic()
            if now - last_post >= _SEARCH_POST_INTERVAL:
                last_post = now
                waker.post(SEARCH_WAKE)
    except Exception as exc:  # a failed search reports itself, it doesn't kill the app
        with state.lock:
            state.error = str(exc) or type(exc).__name__
    finally:
        close = getattr(source, "close", None)
        if close is not None:
            close()  # stops `mdfind` early on a cap or a cancel
        with state.lock:
            state.done = True
    for _ in range(40):  # ~10s of re-posts at most
        if state.finished or state.cancel.is_set():
            return
        waker.post(SEARCH_WAKE)
        state.cancel.wait(0.25)


class VirtualListing:
    """One running (or finished) virtual (non-filesystem) listing: Recents
    or one Finder tag color (#164). Same shape as `SearchState` -- `lock`/
    `pending`/`done`/`capped`/`error`/`finished`/`cancel`, a worker thread
    only ever touches the first four under `lock` and reads `cancel`, the
    run loop drains `pending` into `node.children` and sets `finished` --
    kept as its own class rather than another `SearchState` scope because
    `chrome.py`'s address bar renders a folder/This-Mac scope-toggle bar
    for anything `_search_of` reports truthy on, and neither Recents nor a
    tag has a second scope to toggle to. `kind` (`"recents"`/`"tag"`) and
    `tag` (the Finder tag color name, for `kind == "tag"`) are kept here,
    not just on the `VirtualPlace` that opened this listing, so
    `FileManager._refresh`/`_run_virtual_listing` can restart the same
    query without `places.py` needing to be reachable from a worker-thread
    context at all."""

    def __init__(self, label: str, kind: str, tag: str | None, node: Node) -> None:
        self.label = label
        self.kind = kind
        self.tag = tag
        self.node = node
        self.lock = threading.Lock()
        self.pending: list[Node] = []
        self.done = False
        self.capped = False
        self.error: str | None = None
        self.finished = False
        self.cancel = threading.Event()


def _virtual_of(node: Node | None) -> VirtualListing | None:
    """`node`'s virtual listing, if it is one (a Recents or tag tab's own
    node)."""
    return getattr(node, "virtual", None)


def _virtual_preserves_order(node: Node | None, sort_user_set: bool) -> bool:
    """Whether `views.details._row_list` should skip its own column re-sort
    for `node` and show `node.children` in the order `_virtual_listing_
    worker` already put them in (most-recently-used first for Recents, by
    name for a tag). True for a virtual listing (Recents/a tag, #164) only
    until the user has actually clicked a details-table header
    (`FileManager.sort_user_set`, set by `_on_header_clicked`) -- `sort_col`/
    `sort_reverse` default to plain Name-ascending (0, False), which without
    this check reads as an explicit "sort by Name" the user asked for and
    silently throws the listing's own order away (every column re-sort is
    app-global, so it would hit a virtual tab exactly like a real folder's).
    Once a header actually is clicked, a virtual tab sorts like any other --
    Finder's own Recents does the same once you click its "Name" column."""
    return _virtual_of(node) is not None and not sort_user_set


def _virtual_listing_worker(
    state: VirtualListing,
    waker,
    runner: Callable[[], Iterable[str]],
    sort_key: Callable[["Node"], object] | None,
) -> None:
    """The worker thread behind one virtual listing: run `runner()` once,
    turn each path into a detached result row the same way `_search_worker`
    does, sort the whole batch by `sort_key`, then hand it all over at once
    -- there is exactly one bounded `mdfind` call to wait for here, never a
    stream to post incremental batches from the way a folder walk's own
    worker does. `sort_key=None` (Recents, `FileManager._run_virtual_
    listing`) means `runner()` already returned its paths in the right
    order -- `_mdfind_recents` sorts by the real `kMDItemLastUsedDate`
    itself, a signal no `Node` field carries -- so this keeps that order
    as-is rather than re-deriving a worse one from `Node.mtime`. A tag
    listing passes a by-name `sort_key` instead, since `Node.name` is a
    signal every row already carries.

    The whole batch is read and sorted *before* `SEARCH_RESULT_CAP` is
    applied, not during collection: capping first would keep whichever
    rows `runner()` happened to yield first and only sort those, which for
    Recents is `mdfind`'s own unspecified order, not most-recently-used --
    the actual most-recent rows could easily be the ones a during-collection
    cap throws away. Keeps the same re-post-until-drained tail
    `_search_worker` has, for the same reason: a backend that drops or
    coalesces the one real wake this sends still gets another next tick."""
    source = runner()
    try:
        nodes: list[Node] = []
        for raw in source:
            if state.cancel.is_set():
                return
            path = Path(raw)
            if any(part.startswith(".") for part in path.parts):
                continue  # dotfiles stay out here too, same rule a folder search applies
            node = _result_node(path)
            if node is None:
                continue
            nodes.append(node)
        if sort_key is not None:
            nodes.sort(key=sort_key)
        if len(nodes) > SEARCH_RESULT_CAP:
            nodes = nodes[:SEARCH_RESULT_CAP]
            with state.lock:
                state.capped = True
        with state.lock:
            state.pending.extend(nodes)
    except Exception as exc:  # a failed listing reports itself, it doesn't kill the app
        with state.lock:
            state.error = str(exc) or type(exc).__name__
    finally:
        close = getattr(source, "close", None)
        if close is not None:
            close()  # stops `mdfind` early on a cap or a cancel
        with state.lock:
            state.done = True
    for _ in range(40):  # ~10s of re-posts at most
        if state.finished or state.cancel.is_set():
            return
        waker.post(SEARCH_WAKE)
        state.cancel.wait(0.25)


def _where_text(path: Path, root: Path | None = None, root_label: str = "") -> str:
    """The search results' Where column: the folder `path` is in. Under the
    folder the search started from (`root`), relative to it (that folder
    itself shows as `root_label`), so a long shared prefix doesn't push the
    part that tells results apart off the end of the column; otherwise with
    the home folder shortened to `~` the way `_window_title` does it."""
    parent = path.parent
    if root is not None and _is_under(parent, root):
        rel = parent.relative_to(root)
        return root_label if rel == Path(".") else rel.as_posix()
    home = Path.home()
    if parent == home:
        return "~"
    try:
        return f"~/{parent.relative_to(home)}"
    except ValueError:
        return str(parent)
