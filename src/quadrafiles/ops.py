"""File operations the UI queues on `self.actions`: open/reveal with the OS,
rename, new folder, duplicate, copy/paste, and trash -- plus `_protected`,
the one guard every destructive one of them shares, and `UndoEntry`/the
shared Undo/Redo stack every reversible one of them pushes onto.

`_OpsMixin` is one of `FileManager`'s base classes (see `app.py`'s own
class statement); every method here runs with a `self` that is a live
`FileManager` instance, same as if it were defined directly on that class.
Not framework-free like `fs.py`/`places.py`/`search.py`/`tags.py` -- these
methods reach `self.actions`, the deferred `QuiApp` handle `FileManager.
__init__` builds, never straight at `self.app`. `_run_in_terminal` below
is the one exception that does import `quadraui` directly (`QuadrauiError`,
same convention `native_chrome.py`/`app.py` already use): `run_in_terminal`
exists on every backend's `QuiAppActions` now, but still raises on any
backend that hasn't actually implemented it, so catching that at the call
site is the only way left to tell "unsupported here" from "really ran".
`quadrafiles.app` re-exports every public name here; tests keep importing
them from there.

Copy/move/duplicate/trash of more than one item (#196) run their real
filesystem work through `self._task_engine` (`tasks.TaskEngine`) instead of
on the dispatch thread: `_plan_paste_one`/`_plan_duplicate_one`/
`_plan_move_one` below are plain functions, deliberately given no `self` --
`TaskEngine.run`'s own `work` callable runs them on a worker thread, where
calling into `self.actions` would panic (`QuiAppActions`/`QuiApp` are both
`#[unsendable]`: the real binding, not just this module's own convention)
and mutating the live `Node` tree would race whatever the dispatch thread
is doing between this job's submission and its completion. Each returns a
`_BatchItem` instead -- what happened, never applied -- and `_apply_batch_item`
(a method, needing `self` for exactly that `self.actions`/model-tree half)
is what turns one into the model mutation `_paste_one`/`_move_one`/
`_duplicate_one` used to make inline, from `FileManager._drain_tasks`, once
the whole batch's `Task` comes back done. `_trash_many`'s own job is
thinner: `self.actions.move_to_trash` itself can never move off the
dispatch thread (same `#[unsendable]` wall), so only its cheap
`Path.exists()` existence checks do; the actual trash call, `_forget`, the
toast and the Undo entry stay exactly where they always were, in
`_finish_trash_many`."""

from __future__ import annotations

import ctypes
import os
import shlex
import shutil
import stat
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from quadraui import QuadrauiError

from .fmt import human_size
from .fs import (
    Node,
    _copy_entry_to,
    _invalid_rename_name,
    _is_hidden,
    _list_templates,
    _nautilus_hidden_names,
    _node_for_new_path,
    _reparent_paths,
    _safe_mtime,
    _sort_key,
    _unique_sibling_name,
    _zip_entries,
)
from .places import Place
from .search import _search_of, _virtual_of
from .tasks import Task

# Can a trashed path be put back? `restore_from_trash` is implemented for the
# freedesktop.org trash spec (Linux/BSD) and the Windows recycle bin, and
# raises on macOS, which exposes no programmatic trash listing to delegate to.
# This is a *host* capability, not a backend one -- the same value holds for
# TUI, GTK, AppKit and Win32 on a given machine -- so gating the undo
# affordance on it keeps one descriptor set running on every backend.
UNDO_SUPPORTED = sys.platform != "darwin"

# Per-OS wording for the delete/trash affordance, everywhere it shows up --
# the confirm dialog, the context menu item, the toast, the undo label:
# Explorer calls the destination the "Recycle Bin" and the action "Delete";
# Finder and Nautilus both call the destination "Trash" and the action
# "Move to Trash". Module-level, same as `UNDO_SUPPORTED` just above, so a
# test simulating a different host monkeypatches these two attributes
# directly instead of `sys.platform` itself. A browsable Trash/Recycle Bin
# sidebar place with Put Back is this issue's other half -- it needs a
# `list_trash()`-shaped action quadraui doesn't expose yet, so neither
# attribute reaches a sidebar row in this app yet.
TRASH_NOUN = "Recycle Bin" if sys.platform == "win32" else "Trash"
DELETE_VERB = "Delete" if sys.platform == "win32" else "Move to Trash"

# Whether `Delete`/the context menu's own trash item skips the confirm
# dialog outright: Windows and Linux both already trust the Undo toast as
# the safety net (`UNDO_SUPPORTED`); macOS still confirms every time until
# `restore_from_trash` works there too (`UNDO_SUPPORTED`'s own doc,
# JDonaghy/quadraui#3096) -- once it does, this becomes `UNDO_SUPPORTED`'s
# exact synonym, kept as its own name so the two concepts ("can Undo
# restore this?" vs "should Delete even ask first?") don't silently
# re-merge into one meaning the moment they happen to agree.
SKIP_DELETE_CONFIRM = UNDO_SUPPORTED

# The `User` payload `_OpsMixin._begin_replace` posts once it has queued the
# conflict dialog's own "Replace" trash call (#198): `FileManager._handle`'s
# own `isinstance(event, dict) and event.get("User") == REPLACE_WAKE` branch,
# the same shape `tasks.TASK_WAKE`/`search.SEARCH_WAKE`/`fs_watch.
# FS_WATCH_WAKE` already use for "something queued needs a later dispatch
# to finish on".
REPLACE_WAKE = "quadrafiles.replace"


@dataclass
class UndoEntry:
    """One reversible action on `Model.undo_stack`/`.redo_stack` (#78):
    `label` is the Edit menu's own name for it ("Rename", "New Folder",
    "Duplicate", "Paste", "Move to Trash"); `undo`/`.redo` are zero-arg
    closures over whatever state the action needs (the `Node`(s) it
    touched, the names it swapped), each returning whether it actually
    happened. A `False` means the closure already found its own
    precondition gone -- the path renamed/moved/deleted again since --
    and put up its own "can't" dialog (`_OpsMixin._cant_undo`) rather than
    silently doing nothing; `_undo`/`_redo` drop the entry either way,
    never retry it."""

    label: str
    undo: Callable[[], bool]
    redo: Callable[[], bool]


@dataclass
class _BatchItem:
    """What happened to one entry of a copy/move/duplicate batch, from
    `TaskEngine`'s own worker thread -- never applied to the model; see the
    module doc. `source` is always the clipboard/selection `Node` this item
    was for. On success either `new_node` is set (a fresh copy -- Paste,
    Duplicate, or a cross-device Move, which can't keep `source`'s own
    identity) or `moved_in_place` is (a same-device Move: `source` itself
    was renamed onto `new_path`, under `target_parent`). `trash_old` is the
    pre-move path a cross-device Move's own original needs sent to the
    Trash once this item is applied -- the on-disk copy already landed at
    `new_node.path`, but the stale original is still sitting at that path
    until `_apply_batch_item` gets to it. `error` means neither of the
    above happened; whoever applies this batch reports it as `self.
    message`, the same one-line failure every single-item op already
    gives."""

    source: Node
    new_node: Node | None = None
    moved_in_place: bool = False
    new_path: Path | None = None
    target_parent: Node | None = None
    trash_old: Path | None = None
    error: str | None = None
    # `True` for an `error` a real `OSError` raised mid-copy/move (a
    # permission denial, a full disk) -- #198's own error dialog, naming
    # the item and `error`'s own reason with Skip/Stop for the rest of the
    # batch. `False` for every other `error` (a vanished source, a
    # protected node) -- those stay the quiet "skip it, report the count
    # once at the end" story this module had before #198, same as a
    # collision `conflict` below now routes around entirely.
    os_error: bool = False
    # Set instead of `error`/`new_node`/`moved_in_place` when the
    # destination already has something named `source.name` and no
    # `_BatchPolicy.conflict_action` decided what to do about it yet (or
    # decided "replace", which still needs the dispatch thread's own
    # `move_to_trash` -- see `ConflictInfo`'s own doc). The worker loop
    # that produced this is this batch's own last entry; whoever drains
    # the `Task` shows the conflict dialog (or, "replace", applies it
    # straight away) and resumes the rest of `nodes` as a fresh `Task`.
    conflict: "ConflictInfo | None" = None
    # Set instead of `new_node`/`moved_in_place` for "Skip" (asked once,
    # or `_BatchPolicy.conflict_action == "skip"` already decided):
    # nothing was written for `source`, and nothing should be reported as
    # a failure for it either -- a deliberate choice, not an error.
    skipped: bool = False


@dataclass
class ConflictInfo:
    """A name clash `_plan_paste_one`/`_plan_move_one` found at `dest`,
    under `parent`, for `node` -- #198's own conflict dialog (Replace/
    Keep Both/Skip/Stop, "Apply to all"). `kind` is "copy" or "move", for
    the dialog's own wording; never produced for a Duplicate (that batch
    always claims its own "name copy" sibling instead of colliding with
    anything else -- `_plan_duplicate_one` never returns one)."""

    node: Node
    dest: Path
    parent: Node
    kind: str


@dataclass
class _BatchPolicy:
    """Threaded through one copy/move batch's own worker loop, across
    every conflict pause-and-resume (#198): once "Apply to all" is
    checked on the conflict dialog, `conflict_action` ("replace" |
    "keep_both" | "skip") is applied to every further conflict in the
    same batch without asking again -- `_plan_paste_one`/`_plan_move_one`
    read it straight off this object, never store their own copy. `None`
    means "ask" (the default, for a batch's very first conflict)."""

    conflict_action: str | None = None


@dataclass
class _PendingConflict:
    """What #198's own conflict dialog needs once the user answers it --
    `FileManager._pending_conflict`, set right before `_show_conflict_
    dialog` shows it, consumed by `_on_conflict_button`/`_on_conflict_
    mnemonic`. `settle(action, apply_to_all)` applies one of "replace" /
    "keep_both" / "skip" to `info.node` and resumes the rest of the batch;
    `stop()` abandons the rest of it instead (keeping whatever already
    landed). Neither is called for "Apply to all" on its own -- that
    toggles `apply_to_all` and re-shows this same dialog, see
    `FileManager._on_conflict_button`'s own doc."""

    info: ConflictInfo
    settle: Callable[[str, bool], None]
    stop: Callable[[], None]
    apply_to_all: bool = False


@dataclass
class _PendingError:
    """Mirrors `_PendingConflict` for a genuine `OSError` mid-batch
    (`_BatchItem.os_error`): no "Apply to all" of its own -- `skip()`
    resumes the batch past just this one item, `stop()` abandons the
    rest, and a later failure in the same batch always asks again."""

    item: _BatchItem
    skip: Callable[[], None]
    stop: Callable[[], None]


@dataclass
class _PasteRun:
    """Carries one Paste/Move batch's own running state across every
    conflict/error pause-and-resume continuation (#198): `cut`/`total`
    (the original item count, for the "pasted X of Y items" message)
    never change between continuations; `collected` is every node
    `_apply_batch_item`/`_apply_conflict_action` has produced so far,
    across all of them -- what `_finish_paste_run` finally selects."""

    cut: bool
    total: int
    collected: list[Node] = field(default_factory=list)


@dataclass
class _DuplicateRun:
    """`_PasteRun`'s own mirror for a multi-row Duplicate (#198): no
    `cut` of its own, and never meets `ConflictInfo` (`_plan_duplicate_one`
    never produces one), only the error-dialog pause/resume."""

    total: int
    collected: list[Node] = field(default_factory=list)


def _name_stem_suffix(node: Node) -> tuple[str, str]:
    """`node`'s own Name/Extension split for the Get Info panel's editable
    fields (#211): `node.name`, no extension at all, for a folder -- the
    same "directories have no extension" rule `_plan_paste_one`'s own
    `stem`/`suffix` locals already use for copy-naming, reused here
    rather than re-derived. `suffix` keeps its leading "." (same
    convention those locals use) whenever there is one."""
    if node.is_dir:
        return node.name, ""
    return node.path.stem, node.path.suffix


def _is_locked(node: Node) -> bool:
    """Whether `node`'s own immutable/read-only bit is set right now --
    `chflags uchg` on macOS/BSD (`st_flags & stat.UF_IMMUTABLE`),
    `FILE_ATTRIBUTE_READONLY` on Windows (`st_file_attributes`), always
    `False` on a platform with neither concept (Linux) or for a node that
    no longer stats. The Get Info panel's own Locked checkbox (#211) reads
    this fresh every render rather than caching the bit, the same
    "report what's really there" rule every other field in that panel
    already follows."""
    try:
        st_result = node.path.stat()
    except OSError:
        return False
    flags = getattr(st_result, "st_flags", None)
    if flags is not None:
        return bool(flags & stat.UF_IMMUTABLE)
    attributes = getattr(st_result, "st_file_attributes", None)
    if attributes is not None:
        return bool(attributes & stat.FILE_ATTRIBUTE_READONLY)
    return False


def _claim_unique_move_name(node: Node, parent: Node, stem: str, suffix: str) -> Path:
    """The first `{stem} copy[{n}]{suffix}` not already on disk at
    `parent` -- a Move's own "Keep Both" (#198). Unlike `_copy_entry_
    auto_rename`'s atomic claim-by-copying (`O_CREAT|O_EXCL`), `Path.
    rename` has no exclusivity of its own: on POSIX it silently replaces
    an existing *file* at the destination rather than raising, so this
    only checks `Path.exists()` first -- the same non-atomic race `_plan_
    move_one`'s own collision check already runs. Good enough for a Move:
    unlike Paste/Duplicate (#196's own race test), this app never starts
    two overlapping batches that could land on the same claimed name at
    once."""
    n = 1
    while True:
        name = f"{stem} copy{suffix}" if n == 1 else f"{stem} copy {n}{suffix}"
        candidate = parent.path / name
        if not candidate.exists():
            return candidate
        n += 1


def _copy_entry_auto_rename(node: Node, parent: Node, stem: str, suffix: str, *, start: str | None = None) -> Node:
    """Claims the first of `start` (if given, tried once as-is -- `_plan_
    paste_one`'s own "keep the original name unless it collides" case),
    then `{stem} copy{suffix}`, `{stem} copy 2{suffix}`, ... that this
    worker thread can actually land on disk, via `_copy_entry_to`'s own
    `FileExistsError` on a name already taken there -- Finder's "name
    copy"/"name copy 2" numbering (`_unique_sibling_name`'s own), made
    race-safe against a second job from the same batch, or a second
    Paste/Duplicate started while the first is still running (#196).
    `_unique_sibling_name` alone isn't: it only ever sees `parent.
    children`, which doesn't list a still-running job's own output until
    `_apply_batch_item` adds it, well after this worker thread's own copy
    already landed on disk -- so two overlapping jobs reading that same
    stale list would both land on the exact same free-looking name and
    race for it on disk, one `shutil.copy2`-overwriting the other's file,
    or (`copytree`) raising `FileExistsError` itself. Claiming the name on
    disk, one candidate at a time, means whichever job gets there first
    keeps it and the other moves on to the next number instead."""
    if start is not None:
        try:
            return _copy_entry_to(node, parent.path / start, parent)
        except FileExistsError:
            pass
    n = 1
    while True:
        name = f"{stem} copy" if n == 1 else f"{stem} copy {n}"
        try:
            return _copy_entry_to(node, parent.path / f"{name}{suffix}", parent)
        except FileExistsError:
            n += 1


def _plan_paste_one(node: Node, parent: Node, policy: _BatchPolicy) -> _BatchItem:
    """The on-disk copy half of a Paste for one clipboard entry, run off
    the dispatch thread: keeps `node`'s own name unless that would collide.
    Pasting back into `node`'s own folder always collides on its own name
    -- that one case stays the silent Finder-style "name copy" numbering
    it always was, never #198's own conflict dialog, since there is
    nothing else the clash could mean. Pasting onto an unrelated existing
    item (a different folder that already has something named `node.
    name`) is a real clash: with no `policy.conflict_action` decided yet
    (or "replace", which still needs the dispatch thread's own `move_to_
    trash`), this returns a `conflict` instead of touching disk at all,
    for `FileManager._show_conflict_dialog` to ask about; "keep_both"
    falls through to the same numbering a same-folder paste already uses;
    "skip" writes nothing. Claimed atomically on disk (`_copy_entry_auto_
    rename`) rather than picked off a model that may be stale while
    another job from the same batch is still running (#196).
    `FileManager._apply_batch_item` finishes a plain success on the
    dispatch thread; nothing here touches the model or `self.actions`."""
    if not node.path.exists():
        return _BatchItem(node, error=f"{node.name} is no longer there")
    stem = node.name if node.is_dir else node.path.stem
    suffix = "" if node.is_dir else node.path.suffix
    same_folder = parent is node.parent
    if not same_folder:
        dest = parent.path / node.name
        if dest.exists():
            try:
                same_file = dest.samefile(node.path)
            except OSError:
                same_file = False
            if not same_file:
                action = policy.conflict_action
                if action == "skip":
                    return _BatchItem(node, skipped=True)
                if action != "keep_both":
                    return _BatchItem(node, conflict=ConflictInfo(node, dest, parent, "copy"))
                # "keep_both": fall through to the auto-rename claim below.
    try:
        new_node = _copy_entry_auto_rename(node, parent, stem, suffix, start=node.name)
    except OSError as exc:
        return _BatchItem(node, error=f"paste failed: {exc}", os_error=True)
    return _BatchItem(node, new_node=new_node)


def _plan_duplicate_one(node: Node, protected: bool) -> _BatchItem:
    """`_plan_paste_one`'s own mirror for a multi-row Duplicate (#48, more
    than one node): `node`'s Finder-style "name copy"/"name copy 2"/...
    sibling, beside the original, claimed the same race-safe way (`_copy_
    entry_auto_rename`). `protected` is `FileManager._protected(node)`,
    read on the dispatch thread before this batch's `Task` is even
    submitted -- a pure read, safe either way, but kept off the worker
    thread anyway so nothing here needs `self` at all. Never returns a
    `conflict` -- a fresh numbered sibling never collides with anything
    else -- only ever `os_error` for a genuine on-disk failure, #198's own
    error dialog."""
    if protected:
        return _BatchItem(node, error=f"can't duplicate {node.name or node.path}")
    parent = node.parent
    if parent is None:
        # Unreachable in practice -- `protected` above already covers "no
        # parent" -- but narrows the type for `parent.path` below rather
        # than asserting it.
        return _BatchItem(node, error=f"can't duplicate {node.name or node.path}")
    stem = node.name if node.is_dir else node.path.stem
    suffix = "" if node.is_dir else node.path.suffix
    try:
        new_node = _copy_entry_auto_rename(node, parent, stem, suffix)
    except OSError as exc:
        return _BatchItem(node, error=f"duplicate failed: {exc}", os_error=True)
    return _BatchItem(node, new_node=new_node)


def _invalid_paste_target_reason(parent: Node) -> str | None:
    """Why `parent` can't be a Paste/Move/drop (#53) destination, or
    `None` when it's fine -- `_paste`'s own three checks, pulled out so
    `_OpsMixin._drop_move_or_copy` (an arbitrary painted folder row, not
    just `self.cursor`) can run the exact same guard."""
    if _search_of(parent) is not None:
        return "can't paste into search results"
    if _virtual_of(parent) is not None:
        return "can't paste into a virtual listing"
    if parent.load_error:
        return f"can't paste here: {parent.load_error_reason or 'unreadable'}"
    return None


def _is_copy_drag(modifiers: dict) -> bool:
    """Whether an in-app row drag's own frozen `modifiers`
    (`DragGestureWireEvent`'s `{"shift", "ctrl", "alt", "cmd"}` dict,
    #251) means copy rather than move -- Option/Alt on macOS, Ctrl
    everywhere else, the platform convention Finder/Explorer's own
    drag-and-drop both follow."""
    return bool(modifiers.get("alt" if sys.platform == "darwin" else "ctrl"))


def _drop_is_no_op(nodes: list[Node], target: Node) -> bool:
    """Whether dropping `nodes` onto `target` does nothing (#251's own
    "Expected" list): `target` isn't a folder at all, it's a folder one
    of the dragged rows is already sitting in (including a folder
    dropped onto itself), or `target` is inside one of the dragged
    folders (dropped onto a descendant of itself, including one reached
    through a different tab, grid or sidebar place than the one it was
    dragged from). The last case matters even though it's a no-op by
    the same "nothing would change" standard the others are: letting it
    through would hand a destination inside the source to `copytree`/
    `Path.rename`, which keeps recursing into the directory it just
    created (`alpha` -> `alpha/deep/alpha` -> `alpha/deep/alpha/deep/
    alpha` -> ...) instead of failing cleanly."""
    if not target.is_dir:
        return True
    return any(
        n is target or n.parent is target or _is_ancestor(n, target) for n in nodes
    )


def _is_ancestor(ancestor: Node, node: Node) -> bool:
    """Whether `ancestor` is `node` itself or one of its parents --
    `_drop_is_no_op`'s own guard against dropping a dragged folder onto
    one of its own descendants, walking `node.parent` up by identity
    (not path string comparison, since a `Node`'s `.path` can be stale
    mid-drag) until it either reaches `ancestor` or runs out of
    parents."""
    current: Node | None = node
    while current is not None:
        if current is ancestor:
            return True
        current = current.parent
    return False


def _node_for_dropped_path(path: Path) -> Node:
    """A `Node` for a path from outside this app's own model -- an OS
    file drag dropped onto the window (`FileManager._on_files_dropped`,
    #53's own OS drop-in half). `_node_for_new_path`'s own stat-based
    construction, just with no `parent` of its own: the dropped file
    isn't a child of anything this app has ever scanned, so `_plan_paste_
    one`'s `same_folder = parent is node.parent` check (comparing against
    the real destination `Node`) naturally never takes its "already
    here" branch for one of these."""
    return _node_for_new_path(path, None)


def _plan_move_one(node: Node, parent: Node, policy: _BatchPolicy) -> _BatchItem:
    """The on-disk move half of a Cut-then-Paste for one clipboard entry,
    run off the dispatch thread: a same-device move is a real `Path.
    rename` straight onto `parent` (`moved_in_place=True`, `node` keeps
    its own identity -- `FileManager._apply_batch_item`'s own in-model
    update mirrors `_perform_rename`'s); across devices (no atomic rename
    available) it copies first and flags the original (`trash_old`) for
    the Trash instead of deleting it outright (the module doc's own "Safe
    operations only" rule), so a new `Node` is planned instead of the one
    passed in. A same-name collision at the destination is #198's own
    conflict (`_plan_paste_one`'s own doc covers the three-way `policy.
    conflict_action` split identically); "keep_both" claims a numbered
    sibling name (`_claim_unique_move_name`, since `Path.rename` has no
    `_copy_entry_to`-style exclusivity of its own to claim one
    atomically) instead of `node.name`. `error` still covers a vanished
    source or a genuine OS failure, same as `_plan_paste_one`."""
    if not node.path.exists():
        return _BatchItem(node, error=f"{node.name} is no longer there")
    stem = node.name if node.is_dir else node.path.stem
    suffix = "" if node.is_dir else node.path.suffix
    new_path = parent.path / node.name
    if new_path.exists():
        try:
            same_file = new_path.samefile(node.path)
        except OSError:
            same_file = False
        if not same_file:
            action = policy.conflict_action
            if action == "skip":
                return _BatchItem(node, skipped=True)
            if action != "keep_both":
                return _BatchItem(node, conflict=ConflictInfo(node, new_path, parent, "move"))
            new_path = _claim_unique_move_name(node, parent, stem, suffix)
    try:
        same_device = node.path.stat().st_dev == parent.path.stat().st_dev
    except OSError:
        same_device = False
    old_path = node.path
    if same_device:
        try:
            node.path.rename(new_path)
        except OSError as exc:
            return _BatchItem(node, error=f"move failed: {exc}", os_error=True)
        return _BatchItem(node, moved_in_place=True, new_path=new_path, target_parent=parent)
    try:
        new_node = _copy_entry_to(node, new_path, parent)
    except OSError as exc:
        return _BatchItem(node, error=f"move failed: {exc}", os_error=True)
    return _BatchItem(node, new_node=new_node, trash_old=old_path)


# Open in Editor/Open in Terminal (#92) need `QuiAppActions` to suspend the
# real terminal -- give it to `$EDITOR`/a subshell -- then restore and
# repaint: `QuiAppActions.run_in_terminal` (quadraui#3097, shipped as
# quadraui#3383 in 0.19.0). Every backend's `QuiAppActions` carries the
# method now, but "TUI is the one real implementation; every other backend
# keeps the Unsupported default" (0.19.0's own changelog entry) -- the
# headless testing backend this repo's own black-box suite runs against is
# one of those "every other backend"s, same as a real native/GUI session
# would be.
#
# `actions.run_in_terminal` is deferred, same as every other `self.actions`
# call this module makes (`open_path`, `move_to_trash`, ...): calling it
# here only queues the real suspend-terminal-and-run; it never raises --
# `_run_in_terminal`'s own try/except below is for a plain synchronous stub
# (a test's `fm.actions.run_in_terminal = calls.append`), not the real
# backend. The *real* run, and the "Unsupported" `QuadrauiError` an
# unsupported backend raises for it, both happen later, when whatever
# drains the deferred-action queue actually gets to it -- `FileManager.
# step`'s own `except QuadrauiError` catches that and falls back to
# `self.message` the same way `_open_in_editor`/`_open_in_terminal` always
# have, since by then the queuing call here has long since returned and
# there is nothing left here to catch it with.
#
# That same timing means `_open_in_editor`/`_open_in_terminal` can't call
# `self._refresh()` right where they queue `run_in_terminal` either -- the
# editor/subshell it hands off to hasn't run yet. Both post
# `TERMINAL_REFRESH_WAKE` instead, the same "queue a disk effect, then post
# a wake that forces one more dispatch once it has landed" shape
# `_begin_replace`'s own `REPLACE_WAKE` already uses for "Replace": a
# `{"User": ...}` wake is never claimed by a typed node's own callback, so
# it is guaranteed to reach `FileManager._handle`'s own fallback, on the
# next dispatch after this one -- by which point `self.app`'s own run loop
# (`step()`, whether driven by `run_tui`/`run_native` or a headless/test
# session's own manual push+step) has already drained the queue that ran
# the real command.
_NEEDS_TERMINAL_SUSPEND = "This session's quadraui backend can't suspend the terminal"

# Posted (via `FileManager.waker`) right after `_open_in_editor`/`_open_in_
# terminal` queue `run_in_terminal` -- see the module comment above.
# `FileManager._handle`'s own `isinstance(event, dict) and event.get("User")
# == TERMINAL_REFRESH_WAKE` branch is what actually calls `self._refresh()`.
TERMINAL_REFRESH_WAKE = "quadrafiles.terminal_refresh"


def _run_in_terminal(actions, argv: list[str]) -> bool:
    """Calls `actions.run_in_terminal(argv)` if this build of `quadraui`
    has it, else returns `False` -- see the module comment above. Only ever
    catches `QuadrauiError` from a synchronous stand-in (a test's plain
    callable); the real backend's own call queues and returns clean every
    time, raising later (if at all) from `step`'s own drain instead."""
    run = getattr(actions, "run_in_terminal", None)
    if run is None:
        return False
    try:
        run(argv)
    except QuadrauiError:
        return False
    return True


# Open With's own synthetic handler id (#99) for the `$EDITOR`/`$PAGER` TUI
# stand-in `overlays.open_with_menu_items` appends to a `--tui` session's own
# submenu -- never a real `list_handlers` entry (those are always real OS
# handler-app ids straight off `xdg-mime`/`gio`), so `_open_with_handler` can
# tell the two apart on a click without guessing from shape.
OPEN_WITH_EDITOR_ID = "$EDITOR"


# `_open_selected_file`'s own text/binary sniff: a NUL byte or
# invalid UTF-8 in the first few KB marks it binary -- the same quick
# heuristic `views.details._looks_binary` uses for the preview pane, kept
# as its own small read here rather than imported, so this module (plain
# file ops) doesn't pick up a dependency on the view layer for one check.
_TEXT_SNIFF_BYTES = 8192


def _looks_like_text_file(path: Path) -> bool:
    """Best-effort: `False` (not text, so `_open_selected_file` falls back
    to `_open_with_os`) on any read error too -- a vanished/unreadable
    path is `_open_with_os`'s own problem to report, not this sniff's.
    Requires a regular file first: opening a FIFO for read blocks until
    something opens the other end for write, and a character device can
    block or misbehave the same way, so either would hang this method's
    caller (the Enter/double-click handler, on the UI thread) forever."""
    if not path.is_file():
        return False
    try:
        with path.open("rb") as f:
            sample = f.read(_TEXT_SNIFF_BYTES)
    except OSError:
        return False
    if b"\x00" in sample:
        return False
    try:
        sample.decode("utf-8")
    except UnicodeDecodeError:
        return False
    return True


class _OpsMixin:
    """`FileManager`'s file-action methods -- see the module doc above.

    Every overlay/OS call below goes through `self.actions`, the deferred
    handle, so these are safe to reach from `_handle`; see `app.py`'s module
    doc. Paths are checked for existence first: the queue applies an action
    after the handler returns, and a `move_to_trash` of a vanished path fails
    inside the event pump, where this app has no way to catch it."""

    def _open_with_os(self, node: Node) -> None:
        """Hand `node` to the OS's default application for it."""
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return
        self.actions.open_path(str(node.path))

    def _open_selected_file(self, node: Node) -> None:
        """Enter/double-click/the context menu's "Open" on a file: on a
        real `--tui` session (`self._gui_session is False`, the one
        `cli.main` ever sets explicitly -- see `app.py`'s own `__init__`
        doc) there is no desktop for `_open_with_os`'s `open_path` to
        reach over SSH/headless Linux, so a text file (`_looks_like_text_
        file`) opens in `$EDITOR`/`$PAGER` instead, the same `_open_in_
        editor` the `Ctrl+Alt+E` accelerator and the context menu's own
        "Open in Editor" item already run. Anything else -- a binary
        file, a `--native`/direct-construction session (`_gui_session`
        `True`/`None`) -- still goes to `_open_with_os`."""
        if self._gui_session is False and _looks_like_text_file(node.path):
            self._open_in_editor(node)
            return
        self._open_with_os(node)

    def _reveal_in_os(self, node: Node) -> None:
        """Show `node` in the desktop's own file manager."""
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return
        self.actions.reveal_in_file_manager(str(node.path))

    def _list_open_with_handlers(self, node: Node) -> list[dict]:
        """Open With ▸'s own handler list (#99): the OS's registered apps
        for `node`'s file type, default first -- `self.actions.list_
        handlers` (quadraui#3554), the same data a real "Other…" picker
        would offer. Real only on freedesktop.org-Unix (shells out to
        `xdg-mime`/`gio`); raises `QuadrauiError` (`InternalError`
        wrapping `Unsupported`) everywhere else, including a headless
        `TuiBackend` with neither tool installed -- caught here and
        treated as "no OS handlers" (an empty list) rather than surfacing
        a crash out of a context-menu build. This is the TUI degradation
        this issue's own doc calls out: a desktop host's TUI session
        still lists real handlers through this same shell-out; an SSH
        session with neither tool installed falls through to this empty
        list, and `overlays.open_with_menu_items` is what appends the
        `$EDITOR` entry (`OPEN_WITH_EDITOR_ID`) on top of whatever this
        returns."""
        if not node.path.exists():
            return []
        try:
            return list(self.actions.list_handlers(str(node.path)))
        except QuadrauiError:
            return []

    def _open_with_handler(self, node: Node, handler_id: str) -> None:
        """Open With ▸'s own per-handler click (#99): `handler_id` is
        either a real app id `_list_open_with_handlers` just listed, or
        `OPEN_WITH_EDITOR_ID` (`overlays.open_with_menu_items`'s own
        `--tui`-only extra entry) -- that one routes to `_open_in_editor`
        instead of `self.actions.open_with`, since there is no real OS
        handler app behind it, just this app's own `$EDITOR`/`$PAGER`
        subshell stand-in (#92). A real handler id goes straight to
        `self.actions.open_with` (quadraui#3554) -- `open_path`'s write
        side restricted to one specific handler instead of whichever the
        OS would pick by default."""
        if handler_id == OPEN_WITH_EDITOR_ID:
            self._open_in_editor(node)
            return
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return
        self.actions.open_with(str(node.path), handler_id)

    def _show_package_contents(self, node: Node) -> None:
        """Show Package Contents (#100): navigates *into* `node`'s own
        folder on disk despite it acting like a plain file everywhere
        else (`fs._entry_is_dir`'s own "no package extensions" rule, the
        reason `node.is_dir` already reads `False` for it). A fresh
        directory-flavored `Node` for the same path, parented the same
        place `node` already is -- never mutates `node` itself, so every
        other view of it (the details row, a second right-click) keeps
        treating it as a file -- handed to `self._navigate` (`app.py`'s
        own method; every `_OpsMixin` method runs with a live
        `FileManager` `self`, see the module doc) exactly the way a real
        folder's own Enter/double-click would be. Up from there lands
        back on `node.parent`, the real folder the package sits in, same
        as leaving any other folder would."""
        if not node.path.is_dir():
            self.message = f"{node.name} is no longer there"
            return
        folder = Node(name=node.name, path=node.path, is_dir=True, parent=node.parent)
        self._navigate(folder)

    def _open_in_editor(self, node: Node | None) -> None:
        """TUI stand-in for `_open_with_os`'s GUI default-app Open (#92):
        suspends the terminal, runs `$EDITOR` (falling back to `$PAGER`)
        on `node`, then restores and refreshes -- for a host with no GUI
        session to hand `open_path` to (over SSH, headless Linux). Files
        only: `$PAGER`'s own default (`less`, `more`) just prints "Is a
        directory" and exits the moment `run_in_terminal` hands it one, so
        a folder gets a message instead of a flash of that error. Checks
        `node.path.is_dir()`, not `node.is_dir` -- a macOS package bundle
        reads `node.is_dir` as `False` (`fs._entry_is_dir`'s own "no
        package extensions" carve-out) but is still a real directory on
        disk, and handing one to `$EDITOR`/`$PAGER` has the same "Is a
        directory" problem a plain folder does.

        Queuing `run_in_terminal` doesn't run the editor itself -- see the
        module comment above -- so this can't call `self._refresh()` here
        and have it see anything the editor did; it posts
        `TERMINAL_REFRESH_WAKE` instead, for `FileManager._handle` to act
        on once the real run (and the drain that ran it) is actually
        done."""
        if node is None:
            self.message = "select something to open"
            return
        if node.path.is_dir():
            self.message = f"{node.name} is a folder -- Open in Editor only opens files"
            return
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return
        editor = os.environ.get("EDITOR") or os.environ.get("PAGER")
        if not editor:
            self.message = "Set $EDITOR or $PAGER to open files from the terminal"
            return
        try:
            argv = shlex.split(editor)
        except ValueError:
            self.message = f"$EDITOR/$PAGER isn't valid shell syntax: {editor!r}"
            return
        if not _run_in_terminal(self.actions, [*argv, str(node.path)]):
            self.message = _NEEDS_TERMINAL_SUSPEND
            return
        self.waker.post(TERMINAL_REFRESH_WAKE)

    def _open_in_terminal(self) -> None:
        """Opens a terminal at the active tab's own folder (#92): a
        subshell inside this TUI session where quadraui can suspend it for
        one, or the desktop's own terminal app on a native/GUI session
        (`self._gui_session`, set by `cli.py`'s own `--native`/`--tui`
        branch), which is a separate OS window and never needs this app's
        screen back at all.

        `TERMINAL_REFRESH_WAKE`, not a direct `self._refresh()` call, same
        reason `_open_in_editor` doesn't call it directly either -- see
        that method's own doc and the module comment above."""
        folder = self.cursor.path
        if self._gui_session:
            self._open_terminal_app(folder)
            return
        shell = os.environ.get("SHELL") or "/bin/sh"
        if not _run_in_terminal(self.actions, [shell]):
            self.message = _NEEDS_TERMINAL_SUSPEND
            return
        self.waker.post(TERMINAL_REFRESH_WAKE)

    def _open_terminal_app(self, folder: Path) -> None:
        """Native-only half of `_open_in_terminal`: launches the desktop's
        own terminal app in `folder`, detached from this process -- a
        separate OS window, needing none of `run_in_terminal`'s terminal-
        suspend support."""
        if sys.platform == "darwin":
            argv = ["open", "-a", "Terminal", str(folder)]
        elif sys.platform == "win32":
            argv = ["cmd.exe"]
        else:
            argv = next(
                (
                    [name]
                    for name in ("x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal", "xterm")
                    if shutil.which(name)
                ),
                None,
            )
        if argv is None or not shutil.which(argv[0]):
            self.message = "No terminal app found"
            return
        popen_kwargs = {"cwd": str(folder)}
        if sys.platform == "win32":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
        else:
            popen_kwargs["start_new_session"] = True
        try:
            subprocess.Popen(argv, **popen_kwargs)
        except OSError as exc:
            self.message = f"couldn't open a terminal: {exc}"

    def _protected(self, node: Node) -> bool:
        """Never rename or trash a filesystem root or a sidebar place
        (Desktop, Documents, the home folder...). A `VirtualPlace` (#164,
        Recents/a tag) has no `.path` at all -- it's never a real folder a
        `node` could resolve to in the first place -- so it's skipped here
        rather than checked."""
        return node.parent is None or any(
            isinstance(place, Place) and place.path == node.path
            for section in self.sections
            for place in section.places
        )

    def _set_locked(self, node: Node, locked: bool) -> None:
        """The Get Info panel's own Locked checkbox `on_change` (#211):
        `chflags uchg`/clear on macOS/BSD, toggling `FILE_ATTRIBUTE_
        READONLY` on Windows, nothing at all on a platform with neither
        concept (Linux) -- the checkbox just reads back its own
        unchanged, still-unlocked state next render (`_is_locked`)
        rather than this method raising or pretending it worked. No
        undo entry: unlike a rename or a trash, flipping the bit back is
        the exact same one-click action, not a history step worth a
        separate Ctrl-Z."""
        verb = "lock" if locked else "unlock"
        try:
            if hasattr(os, "chflags"):
                flags = node.path.stat().st_flags
                flags = flags | stat.UF_IMMUTABLE if locked else flags & ~stat.UF_IMMUTABLE
                os.chflags(node.path, flags)
            elif sys.platform == "win32":
                path_str = str(node.path)
                current = ctypes.windll.kernel32.GetFileAttributesW(path_str)  # type: ignore[attr-defined]
                if current == 0xFFFFFFFF:
                    raise OSError(f"couldn't read attributes for {node.name}")
                attributes = (
                    current | stat.FILE_ATTRIBUTE_READONLY
                    if locked
                    else current & ~stat.FILE_ATTRIBUTE_READONLY
                )
                if not ctypes.windll.kernel32.SetFileAttributesW(path_str, attributes):  # type: ignore[attr-defined]
                    raise OSError(f"couldn't set attributes for {node.name}")
            else:
                self.message = f"can't {verb} {node.name}: not supported on this platform"
                return
        except OSError as exc:
            self.message = f"couldn't {verb} {node.name}: {exc}"
            return
        self.message = f"{'locked' if locked else 'unlocked'} {node.name}"

    # --- Undo/Redo (#78) ----------------------------------------------------

    def _record_undo(self, label: str, undo: Callable[[], bool], redo: Callable[[], bool]) -> None:
        """Push one more `UndoEntry` after an action just succeeded, and
        drop whatever was left to redo -- a fresh action invalidates it,
        same as any ordinary editor's redo history dying the moment a new
        edit lands on top of an undone one."""
        self.undo_stack.append(UndoEntry(label, undo, redo))
        self.redo_stack.clear()

    def _cant_undo(self, label: str, reason: str = "It was changed or moved since.", verb: str = "Undo") -> None:
        """The issue's own "an undo whose precondition no longer holds
        shows a dialog and is dropped" rule -- called from inside an
        `UndoEntry.undo`/`.redo` closure once it finds its own node(s)
        gone, renamed again, or (`UNDO_SUPPORTED`, trash on macOS) backed
        by no restore API yet, rather than failing silently or leaving a
        stale entry the caller might retry. `verb` is "Undo" or "Redo",
        matching which closure is calling -- `_undo_rename`/
        `_undo_create_many` double as both an entry's `undo` and its
        `redo` (the exact inverse of a rename/restore is another rename/
        trash), so the caller passes whichever one actually ran."""
        self.actions.show_overlay(
            "message_dialog",
            {
                "title": f"Can't {verb} {label}",
                "body": reason,
                "buttons": [{"id": "ok", "label": "OK", "is_default": True, "is_cancel": True}],
            },
        )

    def _undo(self) -> None:
        """Edit > Undo / `fm:accel:undo` (Ctrl-Z, Cmd-Z on a mac-native
        build) / the Move to Trash toast's own Undo button -- all three
        reach this one method now (the issue's own "the toast's Undo uses
        the same stack" rule), so a toast click and a keyboard Undo right
        after a trash do exactly the same thing, including the exact
        "restored ..." wording the toast always showed. Pops the most
        recent entry and runs its own `undo` closure, which sets whatever
        `self.message` fits that specific action (same as every other
        `_OpsMixin` method already does for itself); a precondition
        failure (that closure's own `_cant_undo` dialog, `False` back
        here) just drops the entry -- nothing coherent to redo for an undo
        that didn't actually happen."""
        if not self.undo_stack:
            self.message = "nothing left to undo"
            return
        entry = self.undo_stack.pop()
        if entry.undo():
            self.redo_stack.append(entry)

    def _redo(self) -> None:
        """`fm:accel:redo` (Ctrl-Y, Cmd-Shift-Z on a mac-native build) /
        Edit > Redo -- `_undo`'s own mirror."""
        if not self.redo_stack:
            self.message = "nothing left to redo"
            return
        entry = self.redo_stack.pop()
        if entry.redo():
            self.undo_stack.append(entry)

    def _undo_label(self) -> str | None:
        """The Edit menu's own "Undo <label>" text (`views/chrome.py`), or
        `None` while there is nothing to undo -- the menu item's own
        `enabled` reads the same `None`."""
        return f"Undo {self.undo_stack[-1].label}" if self.undo_stack else None

    def _redo_label(self) -> str | None:
        """`_undo_label`'s own mirror for Edit > Redo."""
        return f"Redo {self.redo_stack[-1].label}" if self.redo_stack else None

    def _report_batch(self, nodes: list[Node], one: str, many: str) -> str:
        """The "restored <name>"/"restored <count> items" (and "moved ... to
        the Trash") wording every trash-backed undo/redo step below reports
        for its own batch -- written once rather than four times. `one`/
        `many` are `str.format` templates taking `name=`/`count=`
        respectively."""
        return one.format(name=nodes[0].name) if len(nodes) == 1 else many.format(count=len(nodes))

    def _undo_create_many(self, nodes: list[Node], label: str) -> bool:
        """Shared Undo for New Folder/Duplicate/Paste: every node the
        action created, trashed together as one step -- the real,
        trash-reversible `move_to_trash` (see the module doc's "Safe
        operations only" rule), not a hard delete, and still a single
        combined step even for a multi-node Duplicate/Paste, matching how
        `_trash_many` already reports one of those as one action. Dropped
        (with a dialog) if any of them no longer exists where this entry
        expects it -- renamed, moved, or already gone."""
        if any(not node.path.exists() for node in nodes):
            self._cant_undo(label)
            return False
        for node in nodes:
            self.actions.move_to_trash(str(node.path))
            self._forget(node)
        self.message = self._report_batch(nodes, "moved {name} to the " + TRASH_NOUN, "moved {count} items to the " + TRASH_NOUN)
        return True

    def _redo_create_many(self, nodes: list[Node], label: str) -> bool:
        """`_undo_create_many`'s own mirror: puts every node back from the
        trash it was just sent to, the same `restore_from_trash` +
        `_remember` pair `_undo_trash` (and the toast's own Undo) use.
        Gated on `UNDO_SUPPORTED` exactly like `_undo_trash` -- it calls the
        same `restore_from_trash`, which raises on macOS (the module doc's
        own note) -- and dropped (with a dialog) if something now occupies
        any node's original path, the same "changed or moved externally"
        check `_undo_create_many` makes for its own precondition."""
        if not UNDO_SUPPORTED:
            self._cant_undo(
                label,
                f"quadraui has no API yet to restore from the {TRASH_NOUN} on macOS.",
                verb="Redo",
            )
            return False
        if any(node.path.exists() for node in nodes):
            self._cant_undo(label, verb="Redo")
            return False
        for node in nodes:
            self.actions.restore_from_trash(str(node.path))
            self._remember(node)
        self.message = self._report_batch(nodes, "restored {name}", "restored {count} items")
        return True

    def _undo_trash(self, nodes: list[Node]) -> bool:
        """Undo for Move to Trash: `restore_from_trash` for every node
        `_trash`/`_trash_many` just sent there. `UNDO_SUPPORTED` gates this
        the same way it already gated the toast's own Undo button --
        macOS exposes no programmatic trash listing to restore from yet
        (the module doc's own note); until that lands, this is the "shows
        a dialog and is dropped" branch rather than a silent no-op, so
        choosing Undo (or Ctrl-Z/Cmd-Z) after a mac trash says why nothing
        happened instead of just not happening. Also dropped if something
        now occupies any node's original path -- restoring onto an
        occupied path is the "fails inside the event pump, where this app
        cannot catch it" case the module doc warns about, and a new file
        or folder landing at that path externally since the trash is
        exactly a precondition "changed or moved since"."""
        if not UNDO_SUPPORTED:
            self._cant_undo(
                DELETE_VERB,
                f"quadraui has no API yet to restore from the {TRASH_NOUN} on macOS.",
            )
            return False
        if any(node.path.exists() for node in nodes):
            self._cant_undo(DELETE_VERB)
            return False
        for node in nodes:
            self.actions.restore_from_trash(str(node.path))
            self._remember(node)
        self.message = self._report_batch(nodes, "restored {name}", "restored {count} items")
        # Fire-and-forget (see `send_notification`'s own doc): the toast's
        # own Undo button fired this same notification before the stack
        # existed; a keyboard/menu Undo reaching the same restore now does
        # too, rather than only the toast path saying anything.
        body = nodes[0].name if len(nodes) == 1 else f"{len(nodes)} items"
        self.actions.send_notification(title=f"Restored from {TRASH_NOUN}", body=body)
        return True

    def _redo_trash(self, nodes: list[Node]) -> bool:
        """`_undo_trash`'s own mirror: trashes every node again. Dropped
        (with a dialog) if any node is no longer at the path it was
        restored to -- renamed, moved, or already deleted since -- the
        same existence check `_trash`/`_trash_many` already make before
        trashing a node for the first time."""
        if any(not node.path.exists() for node in nodes):
            self._cant_undo(DELETE_VERB, verb="Redo")
            return False
        for node in nodes:
            self.actions.move_to_trash(str(node.path))
            self._forget(node)
        self.message = self._report_batch(nodes, "moved {name} to the " + TRASH_NOUN, "moved {count} items to the " + TRASH_NOUN)
        return True

    def _perform_rename(self, node: Node, new_name: str) -> bool:
        """The real `Path.rename` + in-model update `_rename` commits for
        an already-validated `new_name` -- also the inverse an undo/redo
        of a Rename calls back onto with the opposite old/new name, since
        "rename it to something else" is its own exact inverse. Updates
        name, path, and every loaded descendant's path (so the tree/
        details listing reflects it without a reload) and recomputes
        `hidden` the same way `load_children` derives it for a freshly
        scanned entry, since a rename can cross the hidden/visible line
        either way. Returns whether it actually happened; a collision or
        an OS failure reports its own message and returns `False`, same as
        `_rename` always has."""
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
                return False
        old_path = node.path
        try:
            node.path.rename(new_path)
        except (OSError, ValueError) as exc:
            self.message = f"rename failed: {exc}"
            return False
        self._search_results_moved(old_path, new_path)
        node.path = new_path
        node.name = new_name
        _reparent_paths(node)
        parent = node.parent
        node.hidden = _is_hidden(new_name, new_path, _nautilus_hidden_names(new_path.parent))
        if parent is not None and parent.children is not None:
            if node.hidden and not self.show_hidden:
                # Newly hidden while Show Hidden Files is off: drop it, same
                # as `load_children` never listing it in the first place.
                parent.children = [c for c in parent.children if c is not node]
            else:
                # A fresh list, not an in-place `.sort()`: `views/details.py`'s
                # row cache invalidates on `id(folder.children)` changing, the
                # same way `_add_child`/`_remember`/`_forget` already replace
                # the list rather than mutate it in place.
                parent.children = sorted(parent.children, key=_sort_key)
        return True

    def _undo_rename(self, node: Node, expected_name: str, revert_to: str, verb: str = "Undo") -> bool:
        """One `UndoEntry.undo`/`.redo` for a Rename: `expected_name` is
        what `node.name` must still be for this to make sense -- it may
        have been renamed again, or the path removed, since this entry was
        recorded. `_perform_rename` itself re-validates the filesystem
        side (a collision, a vanished parent); this adds the "is it still
        the thing this entry was recorded for" half neither it nor a bare
        `Path.rename` can see on its own. A rename's exact inverse is
        another rename, so this one closure serves as both an entry's
        `undo` and its `redo`; `verb` says which, for `_cant_undo`'s own
        dialog title."""
        if node.name != expected_name or not node.path.exists():
            self._cant_undo("Rename", verb=verb)
            return False
        if not self._perform_rename(node, revert_to):
            return False
        self.message = f"renamed to {revert_to}"
        return True

    def _rename(self, node: Node | None, new_name: str) -> bool:
        """Commit a pending rename: a real `Path.rename`, then update the
        model in place (name, path, and every loaded descendant's path) so
        the tree/details listing reflects it without a reload. A no-op
        name (empty, unchanged, or no target) leaves the node untouched and
        returns `True` -- there's nothing wrong with it, the rename box
        should still close same as a real rename. An invalid name, a name
        collision, or an OS failure instead returns `False` and sets
        `edit_error` on top of the usual status-bar `message` --
        `FileManager._commit_edit`'s own cue (`_goto_field_leaf`'s doc has
        the matching "goto" case) to keep the rename box open with it
        rather than close over a rename that didn't happen."""
        new_name = new_name.strip()
        if node is None or not new_name or new_name == node.name:
            return True
        invalid = _invalid_rename_name(new_name)
        if invalid is not None:
            self.message = invalid
            self.edit_error = invalid
            return False
        old_name = node.name
        if not self._perform_rename(node, new_name):
            self.edit_error = self.message
            return False
        self._record_undo(
            "Rename",
            undo=lambda: self._undo_rename(node, expected_name=new_name, revert_to=old_name),
            redo=lambda: self._undo_rename(node, expected_name=old_name, revert_to=new_name, verb="Redo"),
        )
        self.message = f"renamed to {new_name}"
        return True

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
        if _virtual_of(parent) is not None:
            self.message = "can't create a folder in a virtual listing"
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
        self._record_undo(
            "New Folder",
            undo=lambda: self._undo_create_many([new_node], "New Folder"),
            redo=lambda: self._redo_create_many([new_node], "New Folder"),
        )

    def _new_document(self, template_name: str | None) -> None:
        """New Document (#100): GNOME Files/Nautilus's own "New Document"
        submenu (`views.overlays.new_document_menu_items`, `fs._list_
        templates`'s own `~/Templates` scan), plus Explorer's "New >
        Text Document". `template_name=None` is the Windows-style empty
        "New Text Document.txt"; otherwise a real copy of whichever
        `~/Templates` entry is still named `template_name` -- re-resolved
        here, not carried from whenever the menu was built, the same
        "re-validate at the point it's actually applied" rule `_rename`/
        `_plan_paste_one` already follow for a name that might have
        changed on disk since. Always lands in `self.cursor`, same
        "always the folder currently browsed" rule `_new_folder` already
        follows, and opens an inline rename immediately, same as a new
        folder does. Claims the new name exclusively (`O_CREAT|O_EXCL`,
        same as `_copy_entry_to`/Compress's own `fs._claim_unique_
        sibling_path`) rather than trusting `_unique_sibling_name` alone
        -- that only sees `parent.children`, not a same-named file
        already on disk but not yet in the model, which `shutil.copy2`
        alone would otherwise silently overwrite."""
        parent = self.cursor
        if _search_of(parent) is not None:
            self.message = "can't create a document in search results"
            return
        if _virtual_of(parent) is not None:
            self.message = "can't create a document in a virtual listing"
            return
        if parent.load_error:
            self.message = f"can't create a document here: {parent.load_error_reason or 'unreadable'}"
            return
        if template_name is None:
            stem, suffix, source = "New Text Document", ".txt", None
        else:
            source = next((t for t in _list_templates() if t.name == template_name), None)
            if source is None:
                self.message = f"{template_name} is no longer in ~/Templates"
                return
            stem, suffix = source.stem, source.suffix
        name = _unique_sibling_name(parent, stem, suffix)
        new_path = parent.path / name
        try:
            if source is None:
                new_path.touch(exist_ok=False)
            else:
                fd = os.open(new_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                shutil.copy2(source, new_path)
        except OSError as exc:
            self.message = f"couldn't create document: {exc}"
            return
        new_node = _node_for_new_path(new_path, parent, is_dir=False)
        self._add_child(parent, new_node)
        self._set_selected_file(new_node)
        self._start_rename(new_node)
        self._record_undo(
            "New Document",
            undo=lambda: self._undo_create_many([new_node], "New Document"),
            redo=lambda: self._redo_create_many([new_node], "New Document"),
        )

    def _make_alias(self, node: Node | None) -> None:
        """Make Alias (#100): a symlink named "`name` alias" beside `node`
        (Finder's own "Make Alias"/Nautilus's own "Make Link", POSIX's
        `os.symlink` -- a real Windows shortcut (`.lnk`) needs a COM call
        this app has no story for yet, so this reports "not supported"
        there instead of silently doing nothing or writing a plain
        symlink Explorer itself wouldn't recognize as a shortcut). Named
        the numbered-collision way every other create-action here
        already is (`_unique_sibling_name`), over the alias's own full
        original name (extension included) -- "Report.pdf" gets "Report.
        pdf alias", not a name split on its own extension, since an
        alias is never itself "a Report with a different extension" the
        way a Duplicate's own copy is. `is_dir` reads the *target's* own
        kind (`Path.is_dir()` follows a symlink), so a folder alias is
        still navigable, same as Finder's own."""
        if node is None:
            self.message = "select something to alias"
            return
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return
        parent = node.parent
        if parent is None:
            self.message = f"can't make an alias of {node.name or node.path}"
            return
        if sys.platform == "win32":
            self.message = "Make Alias isn't supported on Windows yet"
            return
        name = _unique_sibling_name(parent, f"{node.name} alias")
        link_path = parent.path / name
        try:
            os.symlink(node.path, link_path, target_is_directory=node.path.is_dir())
        except OSError as exc:
            self.message = f"couldn't make alias: {exc}"
            return
        new_node = _node_for_new_path(link_path, parent)
        self._add_child(parent, new_node)
        self._set_selected_file(new_node)
        self.message = f"made alias {new_node.name}"
        self._record_undo(
            "Make Alias",
            undo=lambda: self._undo_create_many([new_node], "Make Alias"),
            redo=lambda: self._redo_create_many([new_node], "Make Alias"),
        )

    def _duplicate_one(self, node: Node) -> Node | None:
        """The on-disk copy `_duplicate`/`_duplicate_many` (#48) both build
        on: `node`'s own Finder-style "name copy"/"name copy 2"/... sibling,
        added to the model, claimed the same race-safe way `_plan_
        duplicate_one` does (`_copy_entry_auto_rename`) -- this runs
        inline on the dispatch thread, not through `self._task_engine`,
        but a multi-item Duplicate batch started moments earlier may still
        be running its own worker thread for the exact same folder, and a
        model-only name check (`_unique_sibling_name` alone) wouldn't see
        that job's own still-in-flight output either. Returns `None` (with
        a message) for a protected node or an OS failure; never touches
        `selected_file`/`message` on success -- the caller (one node, or a
        multi-row batch) decides what to report and select once, after
        every node in its own batch has had a turn."""
        if self._protected(node):
            self.message = f"can't duplicate {node.name or node.path}"
            return None
        parent = node.parent
        if parent is None:
            # Unreachable in practice -- `_protected` above already covers
            # "no parent" -- but narrows the type for the `parent.path`
            # below rather than asserting it.
            self.message = f"can't duplicate {node.name or node.path}"
            return None
        stem = node.name if node.is_dir else node.path.stem
        suffix = "" if node.is_dir else node.path.suffix
        try:
            new_node = _copy_entry_auto_rename(node, parent, stem, suffix)
        except OSError as exc:
            self.message = f"duplicate failed: {exc}"
            return None
        self._add_child(parent, new_node)
        return new_node

    def _duplicate(self, node: Node | None) -> None:
        """Duplicate: a real on-disk copy beside the original, named
        Finder-style ("name copy", then "name copy 2", ...), selected once
        it lands. A no-op (with a message) for nothing selected -- same
        guard `_rename`/`_trash` use; `_duplicate_one` reports a protected
        node or an OS failure on its own."""
        if node is None:
            self.message = "select something to duplicate"
            return
        new_node = self._duplicate_one(node)
        if new_node is None:
            return
        self._set_selected_file(new_node)
        self.message = f"duplicated as {new_node.name}"
        self._record_undo(
            "Duplicate",
            undo=lambda: self._undo_create_many([new_node], "Duplicate"),
            redo=lambda: self._redo_create_many([new_node], "Duplicate"),
        )

    def _duplicate_many(self, nodes: list[Node]) -> None:
        """Duplicate (#48) for a multi-row selection: delegates straight to
        `_duplicate` for zero or one node, so a plain click's one-row
        selection reads exactly as it did before #48 -- and still runs on
        the dispatch thread, same as ever: it's one on-disk copy, not a
        batch worth moving off it. For more than one, every node's own
        `_plan_duplicate_one` copy (#196) runs through `self._task_engine`
        instead, off the dispatch thread -- `_run_duplicate_batch` is what
        actually starts (and, after a Skip/Stop on an error dialog, #198's
        own resumes) that job."""
        if len(nodes) <= 1:
            self._duplicate(nodes[0] if nodes else None)
            return
        protected = [self._protected(node) for node in nodes]
        self._run_duplicate_batch(nodes, protected, _DuplicateRun(total=len(nodes)))

    def _run_duplicate_batch(self, nodes: list[Node], protected: list[bool], run: _DuplicateRun) -> None:
        """Starts one `self._task_engine` job over `nodes` (`_duplicate_
        many`'s very first call, or `_on_error_button`'s own "Skip" resuming
        past whatever `nodes[0]` failed on last time -- #198): the worker
        loop stops the moment an item's own `_plan_duplicate_one` hits a
        genuine `os_error`, so `_finish_duplicate_batch` can show the error
        dialog instead of silently skipping it the way #196 always did.
        `protected` is `nodes`'s own parallel "already known to be
        protected" list -- sliced in lockstep with `nodes` on every resume,
        same as `_run_paste_batch`'s own `policy`."""

        def work(task: Task, report: Callable[[int, int], None]) -> list[_BatchItem]:
            items: list[_BatchItem] = []
            for i, (node, is_protected) in enumerate(zip(nodes, protected)):
                if task.cancel.is_set():
                    break
                item = _plan_duplicate_one(node, is_protected)
                items.append(item)
                report(i + 1, 0)
                if item.os_error:
                    break
            return items

        task = self._task_engine.run(self.waker, "Duplicate", work, items_total=len(nodes))
        task.on_done = lambda task: self._finish_duplicate_batch(task, nodes, protected, run)

    def _finish_duplicate_batch(
        self, task: Task, nodes: list[Node], protected: list[bool], run: _DuplicateRun
    ) -> None:
        """`_run_duplicate_batch`'s own batch, on the dispatch thread once
        its `Task` is done. `task.cancel.is_set()` (the Show Tasks
        overlay's own per-job Cancel, #198) undoes every item this one
        `Task` actually wrote (`_cleanup_cancelled_items`) rather than
        keeping it, and ends the whole run right there -- whatever an
        *earlier* resume already committed to `run.collected` stays, since
        that part is no longer "partial", it already finished. Otherwise,
        every item but a trailing `os_error` applies normally
        (`_apply_batch_item`); that trailing one opens #198's own error
        dialog instead, and `_finish_duplicate_run` only ever runs once
        there is nothing left to resume."""
        items: list[_BatchItem] = task.result or []
        if task.cancel.is_set():
            self._cleanup_cancelled_items(items)
            self._finish_duplicate_run(run, cancelled=True)
            return
        tail = items[-1] if items else None
        pending_tail = tail is not None and tail.os_error
        settled = items[:-1] if pending_tail else items
        for item in settled:
            node = self._apply_batch_item(item)
            if node is not None:
                run.collected.append(node)
        if pending_tail:
            remaining_nodes = nodes[len(items) :]
            remaining_protected = protected[len(items) :]
            self._pending_error = _PendingError(
                item=tail,
                skip=lambda: self._run_duplicate_batch(remaining_nodes, remaining_protected, run),
                stop=lambda: self._finish_duplicate_run(run),
            )
            self._show_error_dialog(self._pending_error)
            return
        self._finish_duplicate_run(run)

    def _finish_duplicate_run(self, run: _DuplicateRun, *, cancelled: bool = False) -> None:
        """The true end of a Duplicate batch (#198) -- only reached once
        every item in `run`'s own original selection has either applied,
        failed quietly, or had its own error dialog answered, or the whole
        run was cancelled. Selects every node it actually produced (#80's
        own "select what Duplicate/Paste just created" rule) and records
        one combined Undo for them -- same "one step, not one per row"
        choice `_trash_many`'s own toast already makes -- unless nothing
        survived to select at all."""
        new_nodes = run.collected
        if not new_nodes:
            if cancelled:
                self.message = "duplicate cancelled"
            return
        self._set_selection(new_nodes)
        if cancelled:
            self.message = (
                f"duplicated as {new_nodes[0].name} (cancelled)"
                if len(new_nodes) == 1
                else f"duplicated {len(new_nodes)} items (cancelled)"
            )
        elif len(new_nodes) == run.total:
            self.message = f"duplicated {len(new_nodes)} items"
        else:
            self.message = f"duplicated {len(new_nodes)} of {run.total} items"
        self._record_undo(
            "Duplicate",
            undo=lambda: self._undo_create_many(new_nodes, "Duplicate"),
            redo=lambda: self._redo_create_many(new_nodes, "Duplicate"),
        )

    def _compress(self, node: Node | None) -> None:
        """Compress "name" (#100, Finder/Explorer's own zip-it-up context
        menu item): a zip of `node`'s own name/whole tree at "name.zip"
        beside it (Finder's own exact naming). `base` is only a starting
        guess here; `_run_compress_batch`/`fs._zip_entries` claims the
        real, numbered-on-collision name atomically on disk (`fs.
        _claim_unique_sibling_path`), not via `_unique_sibling_name`
        alone -- see that function's own doc for why."""
        if node is None:
            self.message = "select something to compress"
            return
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return
        parent = node.parent
        if parent is None:
            self.message = f"can't compress {node.name or node.path}"
            return
        base = node.name if node.is_dir else node.path.stem
        self._run_compress_batch([node.path], parent, base)

    def _compress_many(self, nodes: list[Node]) -> None:
        """Compress (#100) for a context menu's own single- or multi-row
        target: delegates to `_compress` for zero or one node, naming the
        new archive after that one item; for more than one, every
        selected item lands side by side in one shared "Archive.zip"
        (Finder's own wording for a multi-row Compress) instead of one
        archive per row."""
        if len(nodes) <= 1:
            self._compress(nodes[0] if nodes else None)
            return
        existing = [node for node in nodes if node.path.exists()]
        if not existing:
            self.message = "those items are no longer there"
            return
        parent = existing[0].parent
        if parent is None:
            self.message = "can't compress those items"
            return
        self._run_compress_batch([node.path for node in existing], parent, "Archive")

    def _run_compress_batch(self, paths: list[Path], parent: Node, base: str, suffix: str = ".zip") -> None:
        """Starts one `self._task_engine` job building a zip archive named
        after `base` (#80, #100), off the dispatch thread -- `fs.
        _zip_entries` never touches `self.actions`/the model, only
        `_finish_compress` does, once the job comes back done. The actual
        destination is claimed atomically inside `work`, on the worker
        thread, not computed here: two overlapping Compress jobs (or one
        racing a stale/hidden-from-the-model file already on disk) must
        not both land on the same path, the exact #100 race `fs.
        _claim_unique_sibling_path`'s own doc covers. The claimed path
        (or `None`, on a cancel before any entry was written) comes back
        as `task.result`; a genuine failure (a vanished source mid-job, a
        full disk) lands on `task.error` instead, the engine's own
        catch-all, same as every other job here."""

        def work(task: Task, report: Callable[[int, int], None]) -> Path | None:
            return _zip_entries(
                paths,
                parent.path,
                base,
                suffix,
                should_cancel=task.cancel.is_set,
                report=report,
            )

        task = self._task_engine.run(self.waker, "Compress", work, items_total=len(paths))
        task.on_done = lambda task: self._finish_compress(task, parent)

    def _finish_compress(self, task: Task, parent: Node) -> None:
        """`_run_compress_batch`'s own tail, on the dispatch thread once
        its `Task` is done: adds the finished archive (at the path `work`
        actually claimed, `task.result`) to the model and selects it
        (#80's own "select what the action just created" rule `_finish_
        duplicate_run`/`_new_folder` already follow). Reports `task.error`
        if the job never finished the archive at all; a cancelled job
        (`task.result is None`, `fs._zip_entries`'s own "nothing to add"
        signal -- it already deleted the partly-written zip itself)
        reports that instead, with nothing left here to clean up."""
        if task.error:
            self.message = f"compress failed: {task.error}"
            return
        dest_path: Path | None = task.result
        if dest_path is None:
            self.message = "compress cancelled"
            return
        new_node = _node_for_new_path(dest_path, parent, is_dir=False)
        self._add_child(parent, new_node)
        self._set_selected_file(new_node)
        self.message = f"compressed as {new_node.name}"
        self._record_undo(
            "Compress",
            undo=lambda: self._undo_create_many([new_node], "Compress"),
            redo=lambda: self._redo_create_many([new_node], "Compress"),
        )

    def _copy(self, node: Node | None) -> None:
        """Copy: remembers `node` in the in-app clipboard (`model.py`'s own
        doc on that field), and mirrors it to the real OS clipboard as a
        file list (`_write_os_clipboard_file_list`'s own doc on why that
        mirror is best-effort) so a native Finder/Explorer window can paste
        it back in too. Doesn't clear on a subsequent Paste, so one Copy
        can seed several folders. Always clears a pending Cut: the
        clipboard holds one or the other, never both, same as a real OS
        clipboard's own copy/cut distinction."""
        if node is None:
            self.message = "select something to copy"
            return
        self._clipboard = [node]
        self.model.clipboard_cut = False
        self._write_os_clipboard_file_list([node])
        self.message = f"copied {node.name}"

    def _copy_many(self, nodes: list[Node]) -> None:
        """Copy (#48) for a multi-row selection: delegates straight to
        `_copy` for zero or one node, so a plain click's one-row selection
        reads exactly as it did before #48. For more than one, the whole
        set goes into the clipboard together -- `_paste` drops every one of
        them back in on the next Paste -- and the same OS-clipboard mirror
        `_copy` writes for a single node."""
        if len(nodes) <= 1:
            self._copy(nodes[0] if nodes else None)
            return
        self._clipboard = list(nodes)
        self.model.clipboard_cut = False
        self._write_os_clipboard_file_list(nodes)
        self.message = f"copied {len(nodes)} items"

    def _cut(self, node: Node | None) -> None:
        """Cut: like `_copy`, but marks the clipboard so the next Paste
        moves `node` into the target folder instead of copying it, and
        empties the clipboard once that Paste lands (there is nothing left
        to cut a second time). Rendered dimmed until then -- `views.
        details`'s own `cut_paths`, read straight off `self._clipboard`/
        `self.model.clipboard_cut`."""
        if node is None:
            self.message = "select something to cut"
            return
        self._clipboard = [node]
        self.model.clipboard_cut = True
        self.message = f"cut {node.name}"

    def _cut_many(self, nodes: list[Node]) -> None:
        """Cut for a multi-row selection -- `_copy_many`'s own mirror."""
        if len(nodes) <= 1:
            self._cut(nodes[0] if nodes else None)
            return
        self._clipboard = list(nodes)
        self.model.clipboard_cut = True
        self.message = f"cut {len(nodes)} items"

    def _clear_cut(self) -> None:
        """Drops a pending Cut without pasting it: Escape's own undo for
        the dim `_cut`/`_cut_many` just put on those rows. A no-op once the
        clipboard holds a Copy instead (nothing dimmed to clear) or is
        already empty."""
        if not self.model.clipboard_cut:
            return
        self._clipboard = []
        self.model.clipboard_cut = False
        self.message = ""

    def _write_os_clipboard_file_list(self, nodes: list[Node]) -> None:
        """Best-effort mirror of a Copy onto the real OS clipboard (#191):
        `QuiAppActions.clipboard_write_file_list` applies immediately
        rather than through `flush_deferred_actions` (its own doc), so --
        unlike `open_path`/`move_to_trash` -- a failure here is safe to
        catch right where it happens instead of reaching the event pump
        uncaught. Every backend's own implementation of it still raises
        `Unsupported` today (no native TUI/GTK/macOS/Win clipboard channel
        for a *file list* exists yet, only for plain text) -- swallowed
        quietly, exactly like `_run_in_terminal`'s own probe, since the
        in-app clipboard (`self._clipboard`) already has everything a
        same-session Paste needs; this call only ever adds a *second*,
        OS-visible copy for some other app to paste. Never called for a
        Cut: this build's `clipboard_write_file_list` takes no "effect"
        argument to mark the clipboard as a pending move the way Finder's
        own Cmd-X does, so writing through for Cut would leave the OS
        clipboard claiming a Copy it isn't."""
        try:
            self.actions.clipboard_write_file_list([str(n.path) for n in nodes])
        except QuadrauiError:
            pass

    def _os_clipboard_nodes(self) -> list[Node] | None:
        """The real OS clipboard's own file list (#191), resolved to live
        `Node`s for `_paste` to use instead of `self._clipboard` -- `None`
        on an unsupported backend/empty clipboard (`QuiAppActions.
        clipboard_read_file_list` collapses both into a plain `None`
        return, per its own doc, rather than raising) or once every path
        it named has vanished since (`_open_with_os`/`_reveal_in_os`'s own
        "no longer there" guard). Still wrapped in `try`/`except` for the
        same defensive reason `_run_in_terminal` probes rather than trusts
        a docstring: a future backend could raise instead of returning
        `None`."""
        try:
            paths = self.actions.clipboard_read_file_list()
        except QuadrauiError:
            return None
        if not paths:
            return None
        nodes = [self._node_for(Path(p)) for p in paths if Path(p).exists()]
        return nodes or None

    def _copy_as_pathname(self, node: Node | None) -> None:
        """Copy as Pathname (#191): Finder's own Option-Cmd-C -- writes
        `node`'s absolute path as plain text to the real OS clipboard
        (`QuiAppActions.clipboard_write_text`), for pasting the path
        string itself into a shell, a chat window, anywhere that wants the
        location rather than the file. Never touches `self._clipboard`:
        unlike Copy/Cut, there is nothing for an in-app Paste to do with a
        bare path string, so this command has no in-app half at all."""
        if node is None:
            self.message = "select something to copy"
            return
        self._write_pathnames_to_os_clipboard([node])

    def _copy_as_pathname_many(self, nodes: list[Node]) -> None:
        """Copy as Pathname for a multi-row selection: one path per line,
        same "delegate to the single-node version for 0/1" shape `_copy_
        many`/`_cut_many` already use."""
        if len(nodes) <= 1:
            self._copy_as_pathname(nodes[0] if nodes else None)
            return
        self._write_pathnames_to_os_clipboard(nodes)

    def _write_pathnames_to_os_clipboard(self, nodes: list[Node]) -> None:
        """`_copy_as_pathname`/`_copy_as_pathname_many`'s shared tail:
        unlike `_write_os_clipboard_file_list`, a failure here is the
        *whole* action, not a best-effort extra on top of an in-app
        clipboard -- so it's reported with `self.message`, not swallowed."""
        text = "\n".join(str(n.path) for n in nodes)
        try:
            self.actions.clipboard_write_text(text)
        except QuadrauiError:
            self.message = "this session's quadraui backend can't reach the OS clipboard"
            return
        if len(nodes) == 1:
            self.message = f"copied path to {nodes[0].name}"
        else:
            self.message = f"copied {len(nodes)} paths"

    def _apply_batch_item(self, item: _BatchItem) -> Node | None:
        """Finishes one `_BatchItem` a paste/duplicate/move batch's worker
        thread already planned (#196): every `self.actions`/model-tree
        touch `_plan_paste_one`/`_plan_duplicate_one`/`_plan_move_one`
        deliberately left undone, now safe to make here, on the dispatch
        thread `_drain_tasks`/`_finish_paste_batch`/`_finish_duplicate_
        batch` always call this from. Never called with `item.conflict`
        set -- that one routes to `_show_conflict_dialog` instead, before
        this is ever reached. `item.skipped` (#198's own "Skip", asked
        once or `_BatchPolicy.conflict_action` already decided) is a
        deliberate no-op, not a failure: returns `None` same as `item.
        error` does, but leaves `self.message` alone, since there is
        nothing wrong to report. `item.error` means neither branch below
        ran; reports it as `self.message` (the same one-line failure
        `_paste_one`/`_move_one`/`_duplicate_one` used to give inline) and
        returns `None`. Otherwise mirrors exactly what those methods used
        to do once their own on-disk work succeeded: `item.moved_in_place`
        is `_move_one`'s own same-device branch (`node` keeps its
        identity, same in-model update `_perform_rename` makes);
        everything else is a fresh `item.new_node`, already parented where
        it belongs (`_plan_paste_one`/`_plan_duplicate_one`'s own
        `parent`, or `_plan_move_one`'s cross-device copy) -- `item.
        trash_old` is that branch's own stale original, sent to the Trash
        and forgotten only now that the copy is confirmed to have
        landed."""
        if item.skipped:
            return None
        if item.error is not None:
            self.message = item.error
            return None
        if item.moved_in_place:
            node = item.source
            parent = item.target_parent
            old_parent = node.parent
            self._search_results_moved(node.path, item.new_path)
            node.path = item.new_path
            node.parent = parent
            _reparent_paths(node)
            if old_parent is not None and old_parent.children is not None:
                old_parent.children = [c for c in old_parent.children if c is not node]
            self._add_child(parent, node)
            return node
        new_node = item.new_node
        assert new_node is not None and new_node.parent is not None
        self._add_child(new_node.parent, new_node)
        if item.trash_old is not None:
            self.actions.move_to_trash(str(item.trash_old))
            self._forget(item.source)
        return new_node

    def _drain_tasks(self) -> None:
        """`TASK_WAKE`: apply every background job (#196) that finished
        since the last drain, on the dispatch thread -- `self._task_engine.
        drain()`'s own tail call. Each `Task.on_done` is one of
        `_finish_paste_batch`/`_finish_duplicate_batch`/`_finish_trash_
        many`, whichever call started it."""
        for task in self._task_engine.drain():
            if task.on_done is not None:
                task.on_done(task)

    def _paste(self) -> None:
        """Paste: either a real on-disk copy of everything Copy last
        captured (#48: one node, or a whole multi-row selection), or -- a
        pending Cut (`self.model.clipboard_cut`) -- a real on-disk move of
        the same set. A pending Cut always wins: it is a purely in-app
        state with its own dimmed rendering (`_cut`'s own doc), and this
        build's OS clipboard has no way to carry that "it's a move, not a
        copy" marker (`_write_os_clipboard_file_list`'s own doc), so there
        is nothing on the OS clipboard that could ever outrank it. With no
        pending Cut, `_os_clipboard_nodes` -- the real OS clipboard's own
        file list -- takes priority over `self._clipboard`: this is what
        lets a Copy made in a native Finder/Explorer window (never typed
        into this app at all) paste in here, and keeps the two clipboards
        reading as one for a Copy this app itself made, since `_copy`/
        `_copy_many` already mirror onto the OS clipboard too. Falls back
        to the in-app buffer once that OS read comes back empty (an
        unsupported backend, or truly nothing copied anywhere).

        Both run through `self._task_engine` (#196) rather than on this
        dispatch thread, so this call itself only ever validates the
        target and starts the job; `_run_paste_batch`/`_finish_paste_run`
        are what actually select the result and record the Undo, once the
        batch (and #198's own conflict/error dialogs, if it hits any) is
        truly done. A Cut's clipboard still empties only then -- there is
        nothing left to paste a second time until the move actually
        lands, unlike a Copy's own clipboard, which a repeated Paste
        reuses on purpose."""
        cut = self.model.clipboard_cut
        nodes = self._clipboard
        if not cut:
            os_nodes = self._os_clipboard_nodes()
            if os_nodes:
                nodes = os_nodes
        if not nodes:
            self.message = "nothing to paste"
            return
        parent = self.cursor
        reason = _invalid_paste_target_reason(parent)
        if reason is not None:
            self.message = reason
            return
        run = _PasteRun(cut=cut, total=len(nodes))
        self._run_paste_batch(nodes, parent, run, _BatchPolicy())

    def _drop_move_or_copy(self, nodes: list[Node], target: Node, *, copy: bool) -> None:
        """Drag-and-drop's own move/copy (#53/#251): the same on-disk
        batch `_paste` runs for Copy/Cut-then-Paste (`_run_paste_batch`),
        just against an explicit `target` instead of `self.cursor` -- a
        drop can land on any folder, not only the one currently open.
        `copy=True` keeps the source where it is instead of moving it,
        the same distinction a Paste makes off `self.model.clipboard_
        cut`. Used by `_on_files_dropped` (an OS drop always targets
        `self.cursor`) and `_on_rows_dropped` (an in-app row drag onto a
        folder row, sidebar place or tab, #251)."""
        reason = _invalid_paste_target_reason(target)
        if reason is not None:
            self.message = reason
            return
        run = _PasteRun(cut=not copy, total=len(nodes))
        self._run_paste_batch(nodes, target, run, _BatchPolicy())

    def _on_files_dropped(self, paths: list[str]) -> None:
        """An OS-level file drop anywhere on the window (`quadraui::
        UiEvent::FilesDropped`, #53's own OS drop-in half): copies every
        dropped path into the current folder (`self.cursor`), the same
        on-disk batch a Paste runs. The engine's own per-leaf routing
        (`FilesDroppedTargetWireEvent`'s `target_id`/`target_idx`) has no
        Python-layer dispatch yet, so a drop anywhere in the window lands
        in whichever folder is already open rather than whatever row it
        happened to land on. A path already gone by the time this runs
        (dragged from a volume that was unmounted mid-drag, say) is
        silently skipped, not an error -- the same "no error, just don't
        copy it" this issue's own "Expected" list asks for an invalid
        drop target."""
        nodes = [_node_for_dropped_path(path) for p in paths if (path := Path(p)).exists()]
        if not nodes:
            self.message = "nothing to drop"
            return
        self._drop_move_or_copy(nodes, self.cursor, copy=True)

    def _rows_for_drag(self, source_id: str, indices: list[int]) -> list[Node]:
        """The real `Node`s a `DragGestureWireEvent::Dropped`'s own
        `(source_id, indices)` names (#251): `indices` is a bare row
        ordinal within whichever leaf `source_id` names, resolved against
        `self._drag_rows` -- the flat visible-row order
        `views.details._list_leaf` caches there for its own `TreeTable`
        every render (`_flatten_tree_rows`'s own doc). Empty for a
        `source_id` this build never cached a row order for (a drag that
        somehow started on a leaf this app doesn't wire as a drag source)
        or a now-out-of-range index -- the grid reflowed between the drag
        starting and ending, the same "stale drag" tolerance `_on_column_
        resized`'s own doc describes for a divider drag."""
        rows = self._drag_rows.get(source_id)
        if not rows:
            return []
        return [rows[i] for i in indices if 0 <= i < len(rows)]

    def _on_rows_dropped(
        self, source_id: str, indices: list[int], target: Node | None, modifiers: dict
    ) -> None:
        """The one handler every #251 drop target (another grid row, a
        sidebar place, a tab) calls into once it has resolved its own
        `target_idx` to a real folder `Node` (or `None`): `_rows_for_drag`
        recovers the dragged `Node`s from the drag's own `(source_id,
        indices)`, `_is_copy_drag` reads the platform's own copy-modifier
        convention off the drag's frozen `modifiers`, and `_drop_move_or_
        copy` runs the same on-disk batch `_on_files_dropped` does. A
        no-op target (`_drop_is_no_op`: not a folder, or the folder the
        dragged rows are already sitting in) is silently ignored, same as
        an unresolved target or an empty/stale selection -- this issue's
        own "Expected" list for an invalid drop."""
        nodes = self._rows_for_drag(source_id, indices)
        if not nodes or target is None or _drop_is_no_op(nodes, target):
            return
        self._drop_move_or_copy(nodes, target, copy=_is_copy_drag(modifiers))

    def _run_paste_batch(self, nodes: list[Node], parent: Node, run: _PasteRun, policy: _BatchPolicy) -> None:
        """Starts one `self._task_engine` job over `nodes` -- `_paste`'s
        very first call (a fresh `_BatchPolicy`, nothing decided yet), or
        a conflict/error dialog's own "resume the rest" closure
        (`_finish_paste_batch`, #198) after settling whatever `nodes[0]`
        needed asking about last time. The worker loop stops the moment an
        item's own `_plan_move_one`/`_plan_paste_one` returns a `conflict`
        with nothing decided (or decided "replace", which still needs the
        dispatch thread's own `move_to_trash`) or a genuine `os_error`, so
        `_finish_paste_batch` can show the matching dialog instead of
        running past it."""
        cut = run.cut

        def work(task: Task, report: Callable[[int, int], None]) -> list[_BatchItem]:
            items: list[_BatchItem] = []
            for i, node in enumerate(nodes):
                if task.cancel.is_set():
                    break
                item = _plan_move_one(node, parent, policy) if cut else _plan_paste_one(node, parent, policy)
                items.append(item)
                report(i + 1, 0)
                if item.conflict is not None or item.os_error:
                    break
            return items

        task = self._task_engine.run(self.waker, "Move" if cut else "Paste", work, items_total=len(nodes))
        task.on_done = lambda task: self._finish_paste_batch(task, nodes, parent, run, policy)

    def _finish_paste_batch(
        self, task: Task, nodes: list[Node], parent: Node, run: _PasteRun, policy: _BatchPolicy
    ) -> None:
        """`_run_paste_batch`'s own batch, on the dispatch thread once its
        `Task` is done. `task.cancel.is_set()` (the Show Tasks overlay's
        own per-job Cancel, #198) undoes every item this one `Task`
        actually wrote (`_cleanup_cancelled_items`) rather than keeping
        it, and ends the whole run right there -- whatever an *earlier*
        resume already committed to `run.collected` stays, since that
        part is no longer "partial", it already finished. Otherwise,
        every item but a trailing `conflict`/`os_error` applies normally
        (`_apply_batch_item`); that trailing one opens #198's own
        conflict or error dialog instead of running past it, and
        `_finish_paste_run` only ever runs once there is nothing left to
        resume."""
        items: list[_BatchItem] = task.result or []
        if task.cancel.is_set():
            self._cleanup_cancelled_items(items)
            self._finish_paste_run(run, cancelled=True)
            return
        tail = items[-1] if items else None
        pending_tail = tail is not None and (tail.conflict is not None or tail.os_error)
        settled = items[:-1] if pending_tail else items
        for item in settled:
            node = self._apply_batch_item(item)
            if node is not None:
                run.collected.append(node)
        if not pending_tail:
            self._finish_paste_run(run)
            return
        remaining = nodes[len(items) :]

        def resume(next_policy: _BatchPolicy) -> None:
            self._run_paste_batch(remaining, parent, run, next_policy)

        if tail.conflict is not None:

            def settled(node: Node | None) -> None:
                if node is not None:
                    run.collected.append(node)
                resume(policy)

            if policy.conflict_action == "replace":
                # "Apply to All" already settled on Replace for an earlier
                # conflict in this same batch. `_plan_move_one`/`_plan_
                # paste_one` still hand back a `conflict` here rather than
                # applying it themselves -- Replace needs the dispatch
                # thread's own `move_to_trash` (`_apply_conflict_action`'s
                # own doc) -- but there is nothing left to ask: apply it
                # straight away instead of building a `_PendingConflict`
                # and showing the dialog again.
                self._apply_conflict_action("replace", tail.conflict, cut=run.cut, on_done=settled)
                return

            def settle(action: str, apply_to_all: bool) -> None:
                if apply_to_all:
                    policy.conflict_action = action
                self._apply_conflict_action(action, tail.conflict, cut=run.cut, on_done=settled)

            self._pending_conflict = _PendingConflict(
                info=tail.conflict,
                settle=settle,
                stop=lambda: self._finish_paste_run(run),
            )
            self._show_conflict_dialog(self._pending_conflict)
        else:
            self._pending_error = _PendingError(
                item=tail,
                skip=lambda: resume(policy),
                stop=lambda: self._finish_paste_run(run),
            )
            self._show_error_dialog(self._pending_error)

    def _finish_paste_run(self, run: _PasteRun, *, cancelled: bool = False) -> None:
        """The true end of a Paste/Move batch (#198) -- only reached once
        every item in `run`'s own original clipboard has either applied,
        failed quietly, or had its own conflict/error dialog answered, or
        the whole run was cancelled. Selects every node it actually
        produced (#80's own "select what Paste/Duplicate just created"
        rule) and records one combined Undo for a Copy's own Paste --
        never for a Move: unlike a paste's own fresh copies, a moved item
        can lose its original `Node` identity (`_plan_move_one`'s own
        cross-device copy-then-trash branch), so there is no single
        closure that reverses every item in the batch the same way. A
        Cut's clipboard empties regardless of how the run ended -- there
        is nothing left to paste a second time once any of it has moved."""
        new_nodes = run.collected
        if run.cut:
            self._clipboard = []
            self.model.clipboard_cut = False
        if not new_nodes:
            if cancelled:
                self.message = "cancelled"
            return
        verb = "moved" if run.cut else "pasted"
        if len(new_nodes) == 1:
            self._set_selected_file(new_nodes[0])
            self.message = f"{verb} {new_nodes[0].name}"
        else:
            self._set_selection(new_nodes)
            self.message = f"{verb} {len(new_nodes)} items"
        if cancelled:
            self.message += " (cancelled)"
        elif len(new_nodes) != run.total:
            self.message += f" ({len(new_nodes)} of {run.total})"
        if not run.cut:
            self._record_undo(
                "Paste",
                undo=lambda: self._undo_create_many(new_nodes, "Paste"),
                redo=lambda: self._redo_create_many(new_nodes, "Paste"),
            )

    def _cleanup_cancelled_items(self, items: list[_BatchItem]) -> None:
        """Cancel removes whatever partial file/folder the job had already
        written (#198): every item this one `Task` actually produced,
        undone -- trashed, never hard-deleted (the module doc's own "Safe
        operations only" rule) -- rather than left behind or added to the
        model. None of these were ever handed to `_apply_batch_item`, so
        the model/`Node` state they'd have touched was never mutated in
        the first place; this only ever touches disk. `item.trash_old`
        (a cancelled cross-device Move) trashes the fresh copy and leaves
        the original exactly where it always was -- the opposite of what
        a completed Move would do, since this one never completed.
        `item.conflict`/`error`/`skipped` wrote nothing, so there is
        nothing to undo for any of them."""
        for item in items:
            if item.new_node is not None:
                self.actions.move_to_trash(str(item.new_node.path))
            elif item.moved_in_place and item.new_path is not None:
                try:
                    item.new_path.rename(item.source.path)
                except OSError as exc:
                    self.message = f"couldn't undo move: {exc}"

    # --- Conflict dialog (#198) ---------------------------------------------
    #
    # `_show_conflict_dialog`/`_on_conflict_button`/`_on_conflict_mnemonic`
    # (the `message_dialog` payload/button-id side) stay on `FileManager`
    # in `app.py`, same as every other dialog this app shows -- the
    # module doc's own "stays in app.py" convention (`views/overlays.py`'s
    # doc). This module's own half is everything that can run with no
    # `self.actions` at all.

    def _apply_conflict_action(
        self, action: str, info: ConflictInfo, *, cut: bool, on_done: Callable[[Node | None], None]
    ) -> None:
        """Resolves one conflict dialog's own answer and calls `on_done`
        with whatever `Node` it produced (or `None` for "Skip", or a
        failure). "Skip" and "Keep Both" (which never calls `self.
        actions` at all) answer `on_done` immediately, inline on the
        dispatch thread -- a single item, same "fine straight here, not
        through `self._task_engine`" call `_duplicate_one`/`_new_folder`
        already make for their own single-item disk ops. "Replace" can't:
        `self.actions.move_to_trash` is queued (`app.py`'s own module doc
        on the deferred-action handle), not run until `step()` drains
        that queue right after *this* dispatch returns -- landing the new
        copy at `info.dest` in this same call would race that drain, so
        this only queues the trash and hands off to `_begin_replace`,
        which answers `on_done` later instead, once a `REPLACE_WAKE` it
        posts has forced the extra dispatch that drain needed."""
        if action == "skip":
            on_done(None)
            return
        if action == "replace":
            self._begin_replace(info, cut=cut, on_done=on_done)
            return
        item = self._do_conflict_copy_or_move(info.node, None, info.parent, cut=cut)
        if item.error is not None:
            self.message = item.error
            on_done(None)
            return
        on_done(self._apply_batch_item(item))

    def _begin_replace(self, info: ConflictInfo, *, cut: bool, on_done: Callable[[Node | None], None]) -> None:
        """The "Replace" half `_apply_conflict_action` can't run inline
        (that method's own doc covers why): queues `move_to_trash(info.
        dest)`, remembers `on_done` on `self._pending_replace` (one slot --
        only ever one conflict dialog open at a time, same story `self.
        _pending_conflict` itself already tells), and posts `REPLACE_WAKE`
        so the next `step()` delivers a real event for `FileManager.
        _drain_replace` to run `_finish_replace_copy` from -- by which
        point the trash this queued has already landed, the same "posted
        wake forces the next dispatch" dance `tasks.TaskEngine`'s own
        `TASK_WAKE` already uses for the identical "disk effect, then
        something that must run after it" shape."""
        self.actions.move_to_trash(str(info.dest))
        self._pending_replace = lambda: on_done(self._finish_replace_copy(info, cut=cut))
        self.waker.post(REPLACE_WAKE)

    def _finish_replace_copy(self, info: ConflictInfo, *, cut: bool) -> Node | None:
        """`FileManager._drain_replace`'s own tail call, once `REPLACE_
        WAKE` is delivered: the trash `_begin_replace` queued has by now
        actually run, so landing `info.node` at the exact path it cleared
        is safe. Reuses `_plan_move_one`/`_plan_paste_one`'s own shape
        (`_do_conflict_copy_or_move` builds a `_BatchItem`) so `_apply_
        batch_item` finishes the in-model half identically to a batch
        item that never needed asking."""
        item = self._do_conflict_copy_or_move(info.node, info.dest, info.parent, cut=cut)
        if item.error is not None:
            self.message = item.error
            return None
        return self._apply_batch_item(item)

    def _do_conflict_copy_or_move(self, node: Node, dest: Path | None, parent: Node, *, cut: bool) -> _BatchItem:
        """The real on-disk half of `_apply_conflict_action`: `dest` is
        `None` for "Keep Both" (claims its own numbered sibling, same
        claim `_plan_paste_one`/`_plan_move_one` make for every other
        "keep_both" conflict in the same batch) or the conflicting path
        itself for "Replace" (already cleared by `move_to_trash` a moment
        earlier). Returns a `_BatchItem` in exactly the shape `_plan_
        move_one`/`_plan_paste_one` would have, for `_apply_conflict_
        action` to hand straight to `_apply_batch_item`."""
        stem = node.name if node.is_dir else node.path.stem
        suffix = "" if node.is_dir else node.path.suffix
        if not cut:
            try:
                new_node = (
                    _copy_entry_to(node, dest, parent)
                    if dest is not None
                    else _copy_entry_auto_rename(node, parent, stem, suffix)
                )
            except OSError as exc:
                return _BatchItem(node, error=f"paste failed: {exc}")
            return _BatchItem(node, new_node=new_node)
        target = dest if dest is not None else _claim_unique_move_name(node, parent, stem, suffix)
        try:
            same_device = node.path.stat().st_dev == parent.path.stat().st_dev
        except OSError:
            same_device = False
        old_path = node.path
        if same_device:
            if dest is not None and target.exists():
                # "Replace": `_begin_replace` queued `move_to_trash(info.
                # dest)` and assumes it landed, but nothing reports back
                # whether it actually did (no trash volume, permissions,
                # sandbox). `Path.rename` onto a path that still exists
                # silently replaces it -- a hard delete the module doc's
                # own "Safe operations only" rule forbids. Treat a target
                # still present as a failure instead of overwriting it;
                # "Keep Both" never reaches here with a `dest`, so this
                # never second-guesses its own freshly claimed name.
                return _BatchItem(node, error=f"couldn't replace {node.name}: the old item is still there")
            try:
                node.path.rename(target)
            except OSError as exc:
                return _BatchItem(node, error=f"move failed: {exc}")
            return _BatchItem(node, moved_in_place=True, new_path=target, target_parent=parent)
        try:
            new_node = _copy_entry_to(node, target, parent)
        except OSError as exc:
            return _BatchItem(node, error=f"move failed: {exc}")
        return _BatchItem(node, new_node=new_node, trash_old=old_path)

    # --- Error dialog (#198) ------------------------------------------------
    #
    # `_show_error_dialog`/`_on_error_button` are on `FileManager` in
    # `app.py` too -- the conflict dialog's own doc, just above, gives the
    # full reason.

    def _on_toast_action(self, action_id: str) -> None:
        """An action button on a toast was clicked: `undo` runs the same
        `_undo` Edit > Undo / Ctrl-Z does -- the trash this toast was
        raised for is still the top of `undo_stack` unless something else
        landed in between."""
        if action_id == "undo":
            self._undo()

    def _trash(self, node: Node) -> None:
        """Move `node` to the trash, drop it from the model and any open tab,
        push its Undo onto the stack, and put up an undo toast."""
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            self._forget(node)
            return
        self.actions.move_to_trash(str(node.path))
        # Optimistic: the trash itself runs when the pump drains the queue, so
        # the model is updated now and the toast queued behind the removal.
        self._forget(node)
        self.message = ""
        self._record_undo(
            DELETE_VERB,
            undo=lambda: self._undo_trash([node]),
            redo=lambda: self._redo_trash([node]),
        )
        self._toast_seq += 1
        toast: dict = {
            "id": f"fm:toast:{self._toast_seq}",
            "title": f"Moved to {TRASH_NOUN} — Undo" if UNDO_SUPPORTED else f"Moved to {TRASH_NOUN}",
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
        self.actions.send_notification(title=f"Moved to {TRASH_NOUN}", body=node.name)

    def _trash_many(self, nodes: list[Node]) -> None:
        """Move to Trash (#48) for a multi-row selection: delegates straight
        to `_trash` for zero or one node, so a plain click's one-row
        selection reads exactly as it did before #48 -- and still runs on
        the dispatch thread, same as ever: one node is one `self.actions.
        move_to_trash` call, not a batch worth moving off it. For more
        than one, the existence check for every node runs through
        `self._task_engine` (#196) instead -- `self.actions.move_to_trash`
        itself never can (`QuiAppActions` is `#[unsendable]`: calling it
        off the thread `run_tui()`/`run_native()` own for the whole session
        panics the PyO3 borrow, not something this app's own code can work
        around); `_finish_trash_many` is where the real trash call, same as
        every other model/`self.actions` touch here, still happens, once
        that existence-check batch comes back done."""
        if len(nodes) <= 1:
            if nodes:
                self._trash(nodes[0])
            return

        def work(task: Task, report: Callable[[int, int], None]) -> list[bool]:
            missing_flags = []
            for i, node in enumerate(nodes):
                if task.cancel.is_set():
                    break
                missing_flags.append(not node.path.exists())
                report(i + 1, 0)
            return missing_flags

        task = self._task_engine.run(self.waker, DELETE_VERB, work, items_total=len(nodes))
        task.on_done = lambda task: self._finish_trash_many(task, nodes)

    def _finish_trash_many(self, task: Task, nodes: list[Node]) -> None:
        """`_trash_many`'s own batch, on the dispatch thread once its `Task`
        is done: every still-existing node is trashed and dropped from the
        model; a vanished one is just dropped, same message `_trash` gives
        for its own single-node case, reported once for the whole batch
        rather than once per node. One combined `UndoEntry` (#78) restores
        every trashed node at once, the same single-step choice
        `_finish_duplicate_many`/`_finish_paste` make for their own
        batches."""
        missing_flags: list[bool] = task.result or []
        trashed: list[Node] = []
        missing = 0
        for node, is_missing in zip(nodes, missing_flags):
            if is_missing:
                missing += 1
                self._forget(node)
                continue
            self.actions.move_to_trash(str(node.path))
            self._forget(node)
            trashed.append(node)
        if not trashed:
            self.message = "those items are no longer there"
            return
        self.message = f"{missing} items are no longer there" if missing else ""
        self._record_undo(
            DELETE_VERB,
            undo=lambda: self._undo_trash(trashed),
            redo=lambda: self._redo_trash(trashed),
        )
        self._toast_seq += 1
        toast_title = f"Moved {len(trashed)} items to {TRASH_NOUN}"
        toast: dict = {
            "id": f"fm:toast:{self._toast_seq}",
            "title": f"{toast_title} — Undo" if UNDO_SUPPORTED else toast_title,
            "body": ", ".join(n.name for n in trashed),
        }
        if UNDO_SUPPORTED:
            toast["actions"] = [{"id": "undo", "label": "Undo", "primary": True}]
        self.actions.show_overlay("toast", toast)
        self.actions.send_notification(title=f"Moved to {TRASH_NOUN}", body=f"{len(trashed)} items")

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

    def _folder_size_text(self, node: Node, mtime_ns: int) -> str:
        """The Get Info/Properties panel's own Size line for a directory
        (#210, `views.info.single_node_lines`): a recursive byte total
        computed off the dispatch thread through `self._task_engine` --
        the same engine every copy/move/duplicate/trash batch already
        runs on (#196) -- instead of the old direct-children-only count.
        `mtime_ns` is the caller's own already-fetched `st_mtime_ns` for
        `node.path` (`single_node_lines` has one on hand already; this
        method never stats the path a second time).

        Memoized on `(str(node.path), mtime_ns)` in `self._size_cache`,
        the same "re-render the same selection without re-walking it"
        convention `preview_content.folder_listing` already uses for its
        own one-level scan: a folder whose immediate contents changed
        (bumping its own directory mtime) starts a fresh walk; a change
        nested deeper, with no effect on this directory's own mtime,
        keeps the stale total until the next one anyway -- the same
        limitation that one-level scan already accepts.

        "Calculating…" (plus the walk's own running total, once
        `report()` has delivered one) while the job backing
        `self._size_tasks[key]` hasn't finished; "Size: <human total>"
        once `_start_folder_size_task`'s own `on_done` has moved it into
        `_size_cache`.

        At most one walk ever runs at once: `single_node_lines` only ever
        asks about whichever one folder is selected *right now*, so a key
        other than this call's own `key` already in `_size_tasks` is a
        walk for a folder the selection has since moved off of --
        `_cancel_other_size_tasks` cancels it before this method does
        anything else, rather than leaving it to keep occupying a worker
        thread on `self._task_engine`'s shared pool, the same one Paste/
        Duplicate/Trash batches run their own jobs through."""
        key = str(node.path)
        self._cancel_other_size_tasks(key)
        cached = self._size_cache.get(key)
        if cached is not None and cached[0] == mtime_ns:
            return f"Size: {human_size(cached[1])}"
        task = self._size_tasks.get(key)
        if task is None:
            if getattr(self, "waker", None) is None:
                # Frame 0, rendered inside `App(...)` before `__init__` has
                # a waker for the task engine to wake through (a session
                # restored into Gallery paints the inspector's Size line
                # that early): the next frame starts the walk.
                return "Calculating…"
            task = self._start_folder_size_task(node, key, mtime_ns)
        bytes_done = task.bytes_done
        if bytes_done <= 0:
            return "Calculating…"
        return f"Calculating… ({human_size(bytes_done)})"

    def _cancel_other_size_tasks(self, keep_key: str) -> None:
        """Sets `Task.cancel` on every `self._size_tasks` entry except
        `keep_key`'s own -- `_folder_size_text`'s own "only one walk at a
        time" rule (#210 review). `work` (`_start_folder_size_task`)
        notices `cancel` on its own, between directories and between
        files, and returns early without `on_done` ever caching a
        cancelled walk's partial total -- the next look at that same path
        starts a fresh walk from zero, same as a folder never sized this
        session at all."""
        for key, task in list(self._size_tasks.items()):
            if key != keep_key:
                task.cancel.set()

    def _start_folder_size_task(self, node: Node, key: str, mtime_ns: int) -> Task:
        """Starts one `self._task_engine` job recursively summing `node`'s
        own byte total (#210) -- `_folder_size_text`'s own cache-miss
        path. `work` is a plain function given no `self`, the same shape
        `_plan_paste_one`/`_plan_duplicate_one` already use for the same
        reason: it runs on the engine's own worker thread, where
        `self.actions`/model-tree access would race the dispatch thread
        (this module's own doc). `report(file_count, bytes_so_far)` is what
        lets `_folder_size_text`'s own "Calculating… (<running total>)"
        grow live between deliveries, the same coalescing `report()`
        every batch job already calls (#196); `task.cancel` (the Show
        Tasks overlay's own per-job Cancel, #198) is checked the same way
        too. A cancelled walk's own partial total never lands in
        `_size_cache` -- `on_done` only caches a walk that actually
        finished -- so the next look at this path starts over, same as a
        folder this session has simply never sized yet."""
        path = node.path

        def work(task: Task, report: Callable[[int, int], None]) -> int:
            total = 0
            count = 0
            for root, _dirs, files in os.walk(path, onerror=lambda exc: None):
                if task.cancel.is_set():
                    break
                for name in files:
                    # Checked per-file, not just per-directory (the review's
                    # own finding): a single huge directory (a cache folder,
                    # a maildir) would otherwise have to stat every entry in
                    # it before a cancel from `_cancel_other_size_tasks`
                    # could take effect at all.
                    if task.cancel.is_set():
                        break
                    try:
                        total += (Path(root) / name).stat().st_size
                    except OSError:
                        pass
                    count += 1
                report(count, total)
            return total

        task = self._task_engine.run(self.waker, "Size", work)
        self._size_tasks[key] = task

        def on_done(task: Task) -> None:
            self._size_tasks.pop(key, None)
            if task.error is None and not task.cancel.is_set():
                self._size_cache[key] = (mtime_ns, task.result or 0)

        task.on_done = on_done
        return task
