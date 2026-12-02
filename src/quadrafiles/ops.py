"""File operations the UI queues on `self.actions`: open/reveal with the OS,
rename, new folder, duplicate, copy/paste, and trash + its undo -- plus
`_protected`, the one guard every destructive one of them shares.

`_OpsMixin` is one of `FileManager`'s base classes (see `app.py`'s own
class statement); every method here runs with a `self` that is a live
`FileManager` instance, same as if it were defined directly on that class.
Not framework-free like `fs.py`/`places.py`/`search.py`/`tags.py` -- these
methods reach `self.actions`, the deferred `QuiApp` handle `FileManager.
__init__` builds -- but importing `quadraui` itself is still unnecessary
here; every call goes through that handle, never straight at `self.app`.
`quadrafiles.app` re-exports every public name here; tests keep importing
them from there.
"""

from __future__ import annotations

import sys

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
from .search import _search_of

# Can a trashed path be put back? `restore_from_trash` is implemented for the
# freedesktop.org trash spec (Linux/BSD) and the Windows recycle bin, and
# raises on macOS, which exposes no programmatic trash listing to delegate to.
# This is a *host* capability, not a backend one -- the same value holds for
# TUI, GTK, AppKit and Win32 on a given machine -- so gating the undo
# affordance on it keeps one descriptor set running on every backend.
UNDO_SUPPORTED = sys.platform != "darwin"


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
        (Desktop, Documents, the home folder...)."""
        return node.parent is None or any(
            place.path == node.path for section in self.sections for place in section.places
        )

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
        # A rename can cross the hidden/visible line (`readme.txt` -> `.readme`,
        # or the reverse) -- recompute it the same way `load_children` derives
        # it for a freshly scanned entry, rather than leaving the old value
        # in place to paint (or fail to dim) a row the toggle says shouldn't
        # look that way.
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
