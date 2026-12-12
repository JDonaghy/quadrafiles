"""File operations the UI queues on `self.actions`: open/reveal with the OS,
rename, new folder, duplicate, copy/paste, and trash -- plus `_protected`,
the one guard every destructive one of them shares, and `UndoEntry`/the
shared Undo/Redo stack every reversible one of them pushes onto.

`_OpsMixin` is one of `FileManager`'s base classes (see `app.py`'s own
class statement); every method here runs with a `self` that is a live
`FileManager` instance, same as if it were defined directly on that class.
Not framework-free like `fs.py`/`places.py`/`search.py`/`tags.py` -- these
methods reach `self.actions`, the deferred `QuiApp` handle `FileManager.
__init__` builds -- but importing `quadraui` itself is still unnecessary
here; every call goes through that handle, never straight at `self.app`.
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

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from .fs import (
    Node,
    _copy_entry_to,
    _invalid_rename_name,
    _is_hidden,
    _nautilus_hidden_names,
    _reparent_paths,
    _safe_mtime,
    _sort_key,
    _unique_sibling_name,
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


def _plan_paste_one(node: Node, parent: Node) -> _BatchItem:
    """The on-disk copy half of a Paste for one clipboard entry, run off
    the dispatch thread: keeps `node`'s own name unless that would collide
    (pasting back into its own folder always does), falling back to
    Duplicate's own "name copy" numbering in that case -- the same choice
    Finder makes, now claimed atomically on disk (`_copy_entry_auto_
    rename`) rather than picked off a model that may be stale while
    another job from the same batch is still running. `FileManager.
    _apply_batch_item` finishes this on the dispatch thread; nothing here
    touches the model or `self.actions`."""
    if not node.path.exists():
        return _BatchItem(node, error=f"{node.name} is no longer there")
    stem = node.name if node.is_dir else node.path.stem
    suffix = "" if node.is_dir else node.path.suffix
    try:
        new_node = _copy_entry_auto_rename(node, parent, stem, suffix, start=node.name)
    except OSError as exc:
        return _BatchItem(node, error=f"paste failed: {exc}")
    return _BatchItem(node, new_node=new_node)


def _plan_duplicate_one(node: Node, protected: bool) -> _BatchItem:
    """`_plan_paste_one`'s own mirror for a multi-row Duplicate (#48, more
    than one node): `node`'s Finder-style "name copy"/"name copy 2"/...
    sibling, beside the original, claimed the same race-safe way (`_copy_
    entry_auto_rename`). `protected` is `FileManager._protected(node)`,
    read on the dispatch thread before this batch's `Task` is even
    submitted -- a pure read, safe either way, but kept off the worker
    thread anyway so nothing here needs `self` at all."""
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
        return _BatchItem(node, error=f"duplicate failed: {exc}")
    return _BatchItem(node, new_node=new_node)


def _plan_move_one(node: Node, parent: Node) -> _BatchItem:
    """The on-disk move half of a Cut-then-Paste for one clipboard entry,
    run off the dispatch thread: a same-device move is a real `Path.
    rename` straight onto `parent` (`moved_in_place=True`, `node` keeps
    its own identity -- `FileManager._apply_batch_item`'s own in-model
    update mirrors `_perform_rename`'s); across devices (no atomic rename
    available) it copies first and flags the original (`trash_old`) for
    the Trash instead of deleting it outright (the module doc's own "Safe
    operations only" rule), so a new `Node` is planned instead of the one
    passed in. An `error` covers a vanished source, a same-name collision
    at the destination, or an OS failure -- the same three ways `_plan_
    paste_one` can fail for a plain copy."""
    if not node.path.exists():
        return _BatchItem(node, error=f"{node.name} is no longer there")
    new_path = parent.path / node.name
    if new_path.exists():
        try:
            same_file = new_path.samefile(node.path)
        except OSError:
            same_file = False
        if not same_file:
            return _BatchItem(node, error=f'"{node.name}" already exists')
    try:
        same_device = node.path.stat().st_dev == parent.path.stat().st_dev
    except OSError:
        same_device = False
    old_path = node.path
    if same_device:
        try:
            node.path.rename(new_path)
        except OSError as exc:
            return _BatchItem(node, error=f"move failed: {exc}")
        return _BatchItem(node, moved_in_place=True, new_path=new_path, target_parent=parent)
    try:
        new_node = _copy_entry_to(node, new_path, parent)
    except OSError as exc:
        return _BatchItem(node, error=f"move failed: {exc}")
    return _BatchItem(node, new_node=new_node, trash_old=old_path)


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

    def _reveal_in_os(self, node: Node) -> None:
        """Show `node` in the desktop's own file manager."""
        if not node.path.exists():
            self.message = f"{node.name} is no longer there"
            return
        self.actions.reveal_in_file_manager(str(node.path))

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
        self.message = self._report_batch(nodes, "moved {name} to the Trash", "moved {count} items to the Trash")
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
                "quadraui has no API yet to restore from the Trash on macOS.",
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
                "Move to Trash",
                "quadraui has no API yet to restore from the Trash on macOS.",
            )
            return False
        if any(node.path.exists() for node in nodes):
            self._cant_undo("Move to Trash")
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
        self.actions.send_notification(title="Restored from Trash", body=body)
        return True

    def _redo_trash(self, nodes: list[Node]) -> bool:
        """`_undo_trash`'s own mirror: trashes every node again. Dropped
        (with a dialog) if any node is no longer at the path it was
        restored to -- renamed, moved, or already deleted since -- the
        same existence check `_trash`/`_trash_many` already make before
        trashing a node for the first time."""
        if any(not node.path.exists() for node in nodes):
            self._cant_undo("Move to Trash", verb="Redo")
            return False
        for node in nodes:
            self.actions.move_to_trash(str(node.path))
            self._forget(node)
        self.message = self._report_batch(nodes, "moved {name} to the Trash", "moved {count} items to the Trash")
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
        old_name = node.name
        if not self._perform_rename(node, new_name):
            return
        self._record_undo(
            "Rename",
            undo=lambda: self._undo_rename(node, expected_name=new_name, revert_to=old_name),
            redo=lambda: self._undo_rename(node, expected_name=old_name, revert_to=new_name, verb="Redo"),
        )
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
        instead, off the dispatch thread; `_finish_duplicate_many` is what
        actually selects the new copies and records the Undo once that
        batch comes back done."""
        if len(nodes) <= 1:
            self._duplicate(nodes[0] if nodes else None)
            return
        protected = [self._protected(node) for node in nodes]

        def work(task: Task, report: Callable[[int, int], None]) -> list[_BatchItem]:
            items = []
            for i, (node, is_protected) in enumerate(zip(nodes, protected)):
                if task.cancel.is_set():
                    break
                items.append(_plan_duplicate_one(node, is_protected))
                report(i + 1, 0)
            return items

        task = self._task_engine.run(self.waker, "Duplicate", work, items_total=len(nodes))
        task.on_done = self._finish_duplicate_many

    def _finish_duplicate_many(self, task: Task) -> None:
        """`_duplicate_many`'s own batch, on the dispatch thread once its
        `Task` is done: every item `_apply_batch_item` could land becomes
        the new selection, and one combined message reports how many did --
        a node that failed (protected, an OS error) is simply left out of
        the new selection rather than aborting the rest of the batch, same
        as before #196."""
        items: list[_BatchItem] = task.result or []
        new_nodes = [n for n in (self._apply_batch_item(item) for item in items) if n is not None]
        if not new_nodes:
            return  # `_apply_batch_item` already left its own failure message
        self._set_selection(new_nodes)
        if len(new_nodes) == task.items_total:
            self.message = f"duplicated {len(new_nodes)} items"
        else:
            self.message = f"duplicated {len(new_nodes)} of {task.items_total} items"
        # One combined Undo for the whole batch -- same "one step, not one
        # per row" choice `_trash_many`'s own toast already makes.
        self._record_undo(
            "Duplicate",
            undo=lambda: self._undo_create_many(new_nodes, "Duplicate"),
            redo=lambda: self._redo_create_many(new_nodes, "Duplicate"),
        )

    def _copy(self, node: Node | None) -> None:
        """Copy: remembers `node` in the in-app clipboard (see `__init__`'s
        own doc on why this isn't the real OS clipboard yet). Doesn't clear
        on a subsequent Paste, so one Copy can seed several folders. Always
        clears a pending Cut: the clipboard holds one or the other, never
        both, same as a real OS clipboard's own copy/cut distinction."""
        if node is None:
            self.message = "select something to copy"
            return
        self._clipboard = [node]
        self.model.clipboard_cut = False
        self.message = f"copied {node.name}"

    def _copy_many(self, nodes: list[Node]) -> None:
        """Copy (#48) for a multi-row selection: delegates straight to
        `_copy` for zero or one node, so a plain click's one-row selection
        reads exactly as it did before #48. For more than one, the whole
        set goes into the clipboard together -- `_paste` drops every one of
        them back in on the next Paste."""
        if len(nodes) <= 1:
            self._copy(nodes[0] if nodes else None)
            return
        self._clipboard = list(nodes)
        self.model.clipboard_cut = False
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

    def _apply_batch_item(self, item: _BatchItem) -> Node | None:
        """Finishes one `_BatchItem` a paste/duplicate/move batch's worker
        thread already planned (#196): every `self.actions`/model-tree
        touch `_plan_paste_one`/`_plan_duplicate_one`/`_plan_move_one`
        deliberately left undone, now safe to make here, on the dispatch
        thread `_drain_tasks` always calls this from. `item.error` means
        neither branch below ran; reports it as `self.message` (the same
        one-line failure `_paste_one`/`_move_one`/`_duplicate_one` used to
        give inline) and returns `None`. Otherwise mirrors exactly what
        those methods used to do once their own on-disk work succeeded:
        `item.moved_in_place` is `_move_one`'s own same-device branch
        (`node` keeps its identity, same in-model update `_perform_
        rename` makes); everything else is a fresh `item.new_node`,
        already parented where it belongs (`_plan_paste_one`/`_plan_
        duplicate_one`'s own `parent`, or `_plan_move_one`'s cross-device
        copy) -- `item.trash_old` is that branch's own stale original,
        sent to the Trash and forgotten only now that the copy is
        confirmed to have landed."""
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
        `_finish_paste`/`_finish_duplicate_many`/`_finish_trash_many`,
        whichever call started it."""
        for task in self._task_engine.drain():
            if task.on_done is not None:
                task.on_done(task)

    def _paste(self) -> None:
        """Paste: either a real on-disk copy of everything Copy last
        captured (#48: one node, or a whole multi-row selection), or -- a
        pending Cut (`self.model.clipboard_cut`) -- a real on-disk move of
        the same set. Both run through `self._task_engine` (#196) rather
        than on this dispatch thread, so this call itself only ever
        validates the target and starts the job; `_finish_paste` is what
        actually selects the result and records the Undo, once that job's
        own `Task` comes back done. A Cut's clipboard still empties only
        then -- there is nothing left to paste a second time until the
        move actually lands, unlike a Copy's own clipboard, which a
        repeated Paste reuses on purpose."""
        nodes = self._clipboard
        if not nodes:
            self.message = "nothing to paste"
            return
        cut = self.model.clipboard_cut
        parent = self.cursor
        if _search_of(parent) is not None:
            self.message = "can't paste into search results"
            return
        if _virtual_of(parent) is not None:
            self.message = "can't paste into a virtual listing"
            return
        if parent.load_error:
            self.message = f"can't paste here: {parent.load_error_reason or 'unreadable'}"
            return

        def work(task: Task, report: Callable[[int, int], None]) -> list[_BatchItem]:
            items = []
            for i, node in enumerate(nodes):
                if task.cancel.is_set():
                    break
                items.append(_plan_move_one(node, parent) if cut else _plan_paste_one(node, parent))
                report(i + 1, 0)
            return items

        task = self._task_engine.run(self.waker, "Move" if cut else "Paste", work, items_total=len(nodes))
        task.on_done = lambda task: self._finish_paste(task, cut)

    def _finish_paste(self, task: Task, cut: bool) -> None:
        """`_paste`'s own batch, on the dispatch thread once its `Task` is
        done -- the same final step `_paste` used to take inline, before
        #196 moved the on-disk half of it onto `self._task_engine`."""
        items: list[_BatchItem] = task.result or []
        new_nodes = [n for n in (self._apply_batch_item(item) for item in items) if n is not None]
        if not new_nodes:
            return  # `_apply_batch_item` already left its own failure message
        if cut:
            self._clipboard = []
            self.model.clipboard_cut = False
        if len(new_nodes) == 1:
            self._set_selected_file(new_nodes[0])
            self.message = f"moved {new_nodes[0].name}" if cut else f"pasted {new_nodes[0].name}"
        else:
            self._set_selection(new_nodes)
            self.message = f"moved {len(new_nodes)} items" if cut else f"pasted {len(new_nodes)} items"
        if not cut:
            # One combined Undo for the whole paste -- same "one step"
            # choice `_finish_duplicate_many` makes for its own batch. A
            # moved batch pushes no `UndoEntry`: unlike a paste's own
            # copies, a moved item can lose its original `Node` identity
            # (`_plan_move_one`'s own cross-device copy-then-trash branch),
            # so there is no single closure that reverses every item in
            # the batch the same way.
            self._record_undo(
                "Paste",
                undo=lambda: self._undo_create_many(new_nodes, "Paste"),
                redo=lambda: self._redo_create_many(new_nodes, "Paste"),
            )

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
            "Move to Trash",
            undo=lambda: self._undo_trash([node]),
            redo=lambda: self._redo_trash([node]),
        )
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

        task = self._task_engine.run(self.waker, "Move to Trash", work, items_total=len(nodes))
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
            "Move to Trash",
            undo=lambda: self._undo_trash(trashed),
            redo=lambda: self._redo_trash(trashed),
        )
        self._toast_seq += 1
        toast: dict = {
            "id": f"fm:toast:{self._toast_seq}",
            "title": f"Moved {len(trashed)} items to Trash — Undo" if UNDO_SUPPORTED else f"Moved {len(trashed)} items to Trash",
            "body": ", ".join(n.name for n in trashed),
        }
        if UNDO_SUPPORTED:
            toast["actions"] = [{"id": "undo", "label": "Undo", "primary": True}]
        self.actions.show_overlay("toast", toast)
        self.actions.send_notification(title="Moved to Trash", body=f"{len(trashed)} items")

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
