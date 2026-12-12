"""#196 black-box + unit coverage: the background task engine copy/move/
duplicate/trash now run through (`tasks.TaskEngine`). The suite elsewhere
(`test_file_ops.py`, `test_clipboard.py`, `test_multi_select.py`, `test_undo.
py`) already drives the rewritten `ops.py` methods end to end -- `settle_
tasks` (`conftest.py`) is what lets each of those keep asserting the exact
same messages/undo/selection the old, fully-synchronous methods gave.

This file covers what's genuinely new instead: that a slow job really does
run off the dispatch thread (so the rest of the app keeps responding while
it's in flight -- the one behavior no synchronous call could ever give),
`TaskEngine`'s own progress/cancel contract, and -- #197 -- that a running
job's own progress actually reaches the status line's gauge and the Show
Tasks overlay it opens, with that overlay's own per-job Cancel reaching
back to `Task.cancel`. #198's own conflict dialog (Replace/Keep Both/Skip/
Stop, "Apply to All"), error dialog (Skip/Stop), cancel's own cleanup of
whatever a cancelled run already wrote, and post-job selection across a
conflict's own pause-and-resume are covered below."""

from __future__ import annotations

import threading
import time

import quadrafiles.ops as ops
from conftest import settle_tasks
from quadrafiles import FileManager
from quadrafiles.app import DOWN_KEY, _key_event
from quadrafiles.tasks import TASK_WAKE, TaskEngine


def _accel(accel_id: str) -> dict:
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


class _FakeWaker:
    """A bare stand-in for `QuiAppWaker`: `TaskEngine` only ever calls
    `.post(value)` on it, so a unit test exercising the engine on its own
    (no live `FileManager`/`QuiApp`) doesn't need a real one."""

    def __init__(self) -> None:
        self.posted: list[object] = []

    def post(self, value: object) -> None:
        self.posted.append(value)


def _wait_until(predicate, *, timeout: float = 5.0) -> None:
    deadline = time.time() + timeout
    while not predicate():
        assert time.time() < deadline, "background task never finished"
        time.sleep(0.01)


def test_paste_runs_off_the_dispatch_thread_so_the_app_stays_responsive(sample_tree, monkeypatch):
    """The whole point of #196: a slow copy must not freeze `_handle`.
    `_copy_entry_to` is patched to block on `release` -- paste a file, then
    (while that copy is still blocked) press Down and see the selection
    move. If `_paste` still ran the copy inline, this `fm.step` would never
    even return until `release.set()`, since the engine's own worker
    thread would be the dispatch thread."""
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    fm._copy(fm._node_for(sample_tree / "readme.txt"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    release = threading.Event()
    real_copy = ops._copy_entry_to

    def slow_copy(source, new_path, parent):
        assert release.wait(5), "test's own release never set"
        return real_copy(source, new_path, parent)

    monkeypatch.setattr(ops, "_copy_entry_to", slow_copy)

    fm.step(_accel("fm:accel:paste_cmd"))
    # The copy is still blocked on `release` -- this `step` must still
    # return promptly and move the selection, or the dispatch thread itself
    # is the one blocked.
    fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file is not None and fm.selected_file.name == "notes.txt", (
        "the dispatch thread froze waiting on the paste's own copy"
    )
    assert not (sample_tree / "alpha" / "readme.txt").exists(), "the copy had not run yet"

    release.set()
    settle_tasks(fm)

    assert (sample_tree / "alpha" / "readme.txt").read_text() == "hello"
    assert "pasted readme.txt" in fm.message


def test_progress_gauge_and_show_tasks_cancel_reach_the_running_tasks_cancel_event(sample_tree, monkeypatch, h):
    """#197: a running paste's own progress must reach the status line's
    gauge, and that gauge's click must open a Show Tasks overlay whose
    own "Cancel" row sets `Task.cancel` -- Child 1's own cancel hook
    (`tasks.TaskEngine`'s module doc). `a.txt`/`b.txt` paste as a 2-item
    batch; `_copy_entry_to` is patched to block on the *second* item only,
    so the gauge is caught at a stable, assertable 50% (one of two items
    reported done) rather than racing a fast real copy to zero."""
    (sample_tree / "a.txt").write_text("a")
    (sample_tree / "b.txt").write_text("b")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._copy_many([fm._node_for(sample_tree / "a.txt"), fm._node_for(sample_tree / "b.txt")])
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    release = threading.Event()
    real_copy = ops._copy_entry_to
    calls: list[str] = []

    def slow_copy(source, new_path, parent):
        calls.append(source.name)
        if len(calls) == 2:
            assert release.wait(5), "test's own release never set"
        return real_copy(source, new_path, parent)

    monkeypatch.setattr(ops, "_copy_entry_to", slow_copy)

    fm.step(_accel("fm:accel:paste_cmd"))
    _wait_until(lambda: fm._task_engine.running() and fm._task_engine.running()[0].items_done >= 1)

    screen = fm.app.screen()
    assert "Paste: 50%" in screen, screen

    ui.click_text("Paste: 50%")
    assert "Cancel Paste" in fm.app.screen(), "the gauge's click must open the Show Tasks overlay"

    task = fm._task_engine.running()[0]
    ui.click_text("Cancel Paste")
    assert task.cancel.is_set(), "the overlay's own Cancel row must reach Task.cancel"

    release.set()
    settle_tasks(fm)
    assert "Paste:" not in fm.app.screen(), "the gauge must disappear once no job is running"


def test_overlapping_duplicates_auto_rename_instead_of_racing_on_the_same_name(sample_tree, monkeypatch):
    """A second Duplicate on a 2+ item selection, started while the first
    is still copying, must not pick the same "name copy" a still-running
    job already claimed: before #196's background engine, a second
    Duplicate always waited behind the first (the dispatch thread was the
    worker), so it only ever saw the first job's own output already in
    the model. Now both jobs' worker threads can race for "readme copy.
    txt" at once -- `_copy_entry_auto_rename`/`_copy_entry_to`'s own
    `O_CREAT|O_EXCL` is what makes the loser retry the next number instead
    of `shutil.copy2` silently overwriting the winner's still-being-
    written file."""
    readme = sample_tree / "readme.txt"
    notes = sample_tree / "alpha" / "notes.txt"
    fm = FileManager(sample_tree)
    readme_node = fm._node_for(readme)
    notes_node = fm._node_for(notes)

    # Both jobs process `readme_node` first (index 0 of a 2-item batch) and
    # both try "readme copy.txt" first -- a real `threading.Barrier` forces
    # them to actually arrive at that attempt together before either is let
    # through, so this reliably exercises the race rather than hoping for
    # unlucky scheduling.
    arrived = threading.Barrier(2, timeout=5)
    release = threading.Event()
    real_copy = ops._copy_entry_to

    def racing_copy(source, new_path, parent):
        if new_path.name == "readme copy.txt":
            arrived.wait(5)
            assert release.wait(5), "test's own release never set"
        return real_copy(source, new_path, parent)

    monkeypatch.setattr(ops, "_copy_entry_to", racing_copy)

    fm._duplicate_many([readme_node, notes_node])
    fm._duplicate_many([readme_node, notes_node])
    release.set()
    settle_tasks(fm)

    assert (sample_tree / "readme copy.txt").read_text() == "hello", "the winner's own copy must survive intact"
    assert (sample_tree / "readme copy 2.txt").read_text() == "hello", (
        "the loser must fall back to the next number, not overwrite or fail"
    )
    assert "duplicate failed" not in fm.message


def test_task_engine_tracks_items_bytes_and_posts_the_wake_once_done():
    engine = TaskEngine()
    waker = _FakeWaker()

    def work(task, report):
        for i in range(3):
            report(i + 1, (i + 1) * 10)
        return "done"

    task = engine.run(waker, "Test", work, items_total=3, bytes_total=30)
    assert task.items_total == 3
    assert task.bytes_total == 30

    _wait_until(lambda: task.done)

    assert task.result == "done"
    assert task.error is None
    assert task.items_done == 3
    assert task.bytes_done == 30
    assert waker.posted == [TASK_WAKE]

    drained = engine.drain()
    assert drained == [task]
    assert engine.drain() == [], "a second drain sees nothing left"


def test_task_cancel_flag_stops_the_worker_between_entries():
    engine = TaskEngine()
    waker = _FakeWaker()
    started_first = threading.Event()

    def work(task, report):
        processed = []
        for i in range(5):
            if task.cancel.is_set():
                break
            processed.append(i)
            report(i + 1, 0)
            if i == 0:
                started_first.set()
                time.sleep(0.05)  # gives the test time to set `task.cancel`
        return processed

    task = engine.run(waker, "Test", work, items_total=5)
    assert started_first.wait(5), "worker never reached its first entry"
    task.cancel.set()

    _wait_until(lambda: task.done)

    assert task.result == [0], "the worker must stop checking `cancel` between entries, not mid-batch"
    assert task.error is None


def test_conflict_dialog_keep_both_numbers_the_new_copy_and_selects_it(sample_tree, h):
    """A name clash (#198): pasting `readme.txt` into `alpha`, which already
    has its own unrelated `readme.txt`, must ask -- not silently auto-rename
    the way a same-folder paste/Duplicate always has. "Keep Both" claims the
    usual Finder-style numbered sibling beside the existing one, leaves it
    untouched, and the new copy becomes the selection (#80's own "select
    what Paste just created" rule)."""
    (sample_tree / "alpha" / "readme.txt").write_text("old")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._copy(fm._node_for(sample_tree / "readme.txt"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    screen = fm.app.screen()
    assert "already exists" in screen, screen
    assert "Keep Both" in screen and "Replace" in screen and "Skip" in screen and "All" in screen

    ui.click_text("Keep Both")
    settle_tasks(fm)

    assert (sample_tree / "alpha" / "readme.txt").read_text() == "old", "the existing file must survive untouched"
    assert (sample_tree / "alpha" / "readme copy.txt").read_text() == "hello"
    assert fm.selected_file is not None and fm.selected_file.name == "readme copy.txt"
    assert "already exists" not in fm.app.screen()


def test_conflict_dialog_skip_leaves_the_existing_file_untouched(sample_tree, h):
    """"Skip" (#198) writes nothing for the conflicting item and reports no
    failure for it -- a deliberate choice, not an error."""
    (sample_tree / "alpha" / "readme.txt").write_text("old")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._copy(fm._node_for(sample_tree / "readme.txt"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    ui.click_text("Skip")
    settle_tasks(fm)

    assert (sample_tree / "alpha" / "readme.txt").read_text() == "old"
    assert not (sample_tree / "alpha" / "readme copy.txt").exists()


def test_conflict_dialog_replace_trashes_the_old_file_first(sample_tree, h):
    """"Replace" (#198) never hard-deletes the item it's replacing -- the
    module doc's own "Safe operations only" rule -- and the real on-disk
    copy only lands once that queued trash has actually landed (`REPLACE_
    WAKE`'s own round trip), not raced against it in the same dispatch."""
    (sample_tree / "alpha" / "readme.txt").write_text("old")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._copy(fm._node_for(sample_tree / "readme.txt"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    ui.click_text("Replace")
    ui.step()  # deliver REPLACE_WAKE: the queued trash has landed, now do the real copy
    settle_tasks(fm)

    assert (sample_tree / "alpha" / "readme.txt").read_text() == "hello", "the new copy must land at the exact name"
    assert str(sample_tree / "alpha" / "readme.txt") in fm.actions._trash._trashed, (
        "the item Replace overwrote must go through the Trash, never a hard delete"
    )
    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"


def test_conflict_dialog_apply_to_all_answers_every_later_conflict_in_the_batch(sample_tree, h):
    """"Apply to All" (#198) is a toggle, not an answer on its own: it
    re-shows the same dialog with its own checkmark, and whichever action
    is picked next is remembered for every later conflict in this same
    batch -- a second, unrelated conflict a few items later in the same
    Paste must not ask again. Both survivors end up the selection together
    (#80's own rule, now across a batch that paused partway through)."""
    (sample_tree / "beta" / "readme.txt").write_text("old-readme")
    (sample_tree / "beta" / "notes.txt").write_text("old-notes")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._copy_many([fm._node_for(sample_tree / "readme.txt"), fm._node_for(sample_tree / "alpha" / "notes.txt")])
    fm._navigate(fm._node_for(sample_tree / "beta"))

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    assert "already exists" in fm.app.screen()

    ui.click_text("All")
    assert "✓ All" in fm.app.screen(), "the toggle must show its own checkmark once clicked"
    ui.click_text("Keep Both")
    settle_tasks(fm)

    assert "already exists" not in fm.app.screen(), "the second conflict must not ask again"
    assert (sample_tree / "beta" / "readme.txt").read_text() == "old-readme"
    assert (sample_tree / "beta" / "notes.txt").read_text() == "old-notes"
    assert (sample_tree / "beta" / "readme copy.txt").read_text() == "hello"
    assert (sample_tree / "beta" / "notes copy.txt").read_text() == "notes"
    assert {n.name for n in fm.model.selected_files} == {"readme copy.txt", "notes copy.txt"}


def test_batch_error_dialog_names_the_item_and_skip_resumes_the_rest(sample_tree, monkeypatch, h):
    """A genuine `OSError` mid-batch (#198) -- not a conflict, not a
    vanished source -- opens a dialog naming the item and the OS's own
    reason, with Skip/Stop for the rest of the batch; before #198 this
    silently skipped and only ever showed up in a combined one-line
    message. "Skip" resumes past just the one failure."""
    (sample_tree / "a.txt").write_text("a")
    (sample_tree / "b.txt").write_text("b")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._copy_many([fm._node_for(sample_tree / "a.txt"), fm._node_for(sample_tree / "b.txt")])
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    real_copy = ops._copy_entry_to

    def failing_copy(source, new_path, parent):
        if source.name == "b.txt":
            raise PermissionError("Permission denied")
        return real_copy(source, new_path, parent)

    monkeypatch.setattr(ops, "_copy_entry_to", failing_copy)

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    screen = fm.app.screen()
    assert "b.txt" in screen and "Permission denied" in screen, screen

    ui.click_text("Skip")
    settle_tasks(fm)

    assert (sample_tree / "alpha" / "a.txt").read_text() == "a"
    assert not (sample_tree / "alpha" / "b.txt").exists()
    assert fm.selected_file is not None and fm.selected_file.name == "a.txt"


def test_batch_error_dialog_stop_abandons_the_rest_but_keeps_what_landed(sample_tree, monkeypatch, h):
    """"Stop" (#198) is not Cancel: whatever already landed earlier in the
    same batch stays -- only the item that failed, and everything after
    it, is abandoned."""
    (sample_tree / "a.txt").write_text("a")
    (sample_tree / "b.txt").write_text("b")
    (sample_tree / "c.txt").write_text("c")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._copy_many(
        [
            fm._node_for(sample_tree / "a.txt"),
            fm._node_for(sample_tree / "b.txt"),
            fm._node_for(sample_tree / "c.txt"),
        ]
    )
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    real_copy = ops._copy_entry_to

    def failing_copy(source, new_path, parent):
        if source.name == "b.txt":
            raise PermissionError("Permission denied")
        return real_copy(source, new_path, parent)

    monkeypatch.setattr(ops, "_copy_entry_to", failing_copy)

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    ui.click_text("Stop")

    assert (sample_tree / "alpha" / "a.txt").read_text() == "a", "whatever already landed before the failure stays"
    assert not (sample_tree / "alpha" / "b.txt").exists()
    assert not (sample_tree / "alpha" / "c.txt").exists(), "never attempted -- Stop abandons the rest of the batch"


def test_cancel_removes_every_item_this_run_already_wrote(sample_tree, monkeypatch, h):
    """Cancel (#198, the Show Tasks overlay's own per-job Cancel) removes
    whatever partial file/folder the job had already written: every item
    *this* `Task` produced -- even one that fully finished moments before
    Cancel was clicked -- goes to the Trash rather than staying behind,
    since `work` only ever notices `Task.cancel` between entries (`tasks.
    TaskEngine`'s own doc). An item never even attempted (cancel fired
    before it started) is of course untouched."""
    (sample_tree / "a.txt").write_text("a")
    (sample_tree / "b.txt").write_text("b")
    (sample_tree / "c.txt").write_text("c")
    fm = FileManager(sample_tree)
    h(fm)
    fm._copy_many(
        [
            fm._node_for(sample_tree / "a.txt"),
            fm._node_for(sample_tree / "b.txt"),
            fm._node_for(sample_tree / "c.txt"),
        ]
    )
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    release = threading.Event()
    real_copy = ops._copy_entry_to

    def slow_copy(source, new_path, parent):
        if source.name == "b.txt":
            assert release.wait(5), "test's own release never set"
        return real_copy(source, new_path, parent)

    monkeypatch.setattr(ops, "_copy_entry_to", slow_copy)

    fm.step(_accel("fm:accel:paste_cmd"))
    _wait_until(lambda: fm._task_engine.running() and fm._task_engine.running()[0].items_done >= 1)
    task = fm._task_engine.running()[0]
    task.cancel.set()
    release.set()
    settle_tasks(fm)

    assert not (sample_tree / "alpha" / "a.txt").exists(), "fully written before Cancel, still undone"
    assert not (sample_tree / "alpha" / "b.txt").exists()
    assert not (sample_tree / "alpha" / "c.txt").exists(), "never attempted"
    assert (sample_tree / "a.txt").exists() and (sample_tree / "b.txt").exists() and (sample_tree / "c.txt").exists()
    assert str(sample_tree / "alpha" / "a.txt") in fm.actions._trash._trashed
    assert str(sample_tree / "alpha" / "b.txt") in fm.actions._trash._trashed
    assert "cancelled" in fm.message


def test_conflict_dialog_apply_to_all_with_replace_answers_every_later_conflict(sample_tree, h):
    """"Apply to All" + "Replace" (#198) must not re-ask for a later
    conflict in the same batch. `_plan_paste_one`/`_plan_move_one` still
    hand back a `conflict` even once "replace" is decided -- Replace needs
    the dispatch thread's own `move_to_trash`, which the worker thread
    can't do -- so `_finish_paste_batch` has to notice `policy.
    conflict_action == "replace"` itself and apply it straight away
    instead of building a fresh `_PendingConflict` and showing the dialog
    a second time."""
    (sample_tree / "beta" / "readme.txt").write_text("old-readme")
    (sample_tree / "beta" / "notes.txt").write_text("old-notes")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._copy_many([fm._node_for(sample_tree / "readme.txt"), fm._node_for(sample_tree / "alpha" / "notes.txt")])
    fm._navigate(fm._node_for(sample_tree / "beta"))

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    assert "already exists" in fm.app.screen()

    ui.click_text("All")
    assert "✓ All" in fm.app.screen()
    ui.click_text("Replace")
    ui.step()  # deliver REPLACE_WAKE for the first item (readme.txt)
    settle_tasks(fm)

    assert "already exists" not in fm.app.screen(), "the second conflict must not ask again"

    ui.step()  # deliver REPLACE_WAKE for the second item (notes.txt), applied straight away by the fix
    settle_tasks(fm)

    assert (sample_tree / "beta" / "readme.txt").read_text() == "hello"
    assert (sample_tree / "beta" / "notes.txt").read_text() == "notes"
    assert str(sample_tree / "beta" / "readme.txt") in fm.actions._trash._trashed, (
        "both replaced items must go through the Trash, never a hard delete"
    )
    assert str(sample_tree / "beta" / "notes.txt") in fm.actions._trash._trashed
    assert {n.name for n in fm.model.selected_files} == {"readme.txt", "notes.txt"}


def test_conflict_dialog_mnemonic_resolves_and_dismisses_the_dialog(sample_tree, h):
    """r/k/s (#198's own "compact modal" mnemonics) must resolve the
    conflict *and* remove the dialog's own box. A real button click (or
    Enter/Escape) is resolved by the backend, which removes the box as
    part of that; a raw `Char` key isn't, so `_on_conflict_mnemonic` has
    to dismiss it itself, or it stays stacked on screen and keeps focus.

    Driven by calling `_on_conflict_mnemonic` directly -- the same call
    `_handle` makes once a raw `r`/`k`/`s`/`a` reaches it -- rather than a
    real `h.press("k")`: against the pinned engine's TUI backend, an open
    `message_dialog` overlay swallows every `KeyPressed` before it ever
    reaches `on_event`, including an unbound `Char`, so that keystroke
    never reaches `_handle`'s own mnemonic branch on this backend at all
    (an upstream quadraui gap, out of this repo's own reach -- see
    `docs/VISION.md` on how an engine gap like this gets filed). This
    still exercises the exact method under test and its real effect on
    disk/screen -- only the raw-keypress delivery into `_handle` is
    unverifiable headless today."""
    (sample_tree / "alpha" / "readme.txt").write_text("old")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._copy(fm._node_for(sample_tree / "readme.txt"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    assert "already exists" in fm.app.screen()

    fm._on_conflict_mnemonic("k")
    ui.step()  # drain the deferred `dismiss_overlay("message_dialog")` the fix queues
    settle_tasks(fm)

    screen = fm.app.screen()
    assert "already exists" not in screen, "the dialog must not stay stacked after a mnemonic resolves it"
    assert "Keep Both" not in screen
    assert (sample_tree / "alpha" / "readme.txt").read_text() == "old", "the existing file must survive untouched"
    assert (sample_tree / "alpha" / "readme copy.txt").read_text() == "hello"
    assert fm.selected_file is not None and fm.selected_file.name == "readme copy.txt"


def test_move_replace_refuses_to_overwrite_when_the_queued_trash_silently_fails(sample_tree, monkeypatch, h):
    """Move + Replace (#198) must never hard-delete the old item it's
    replacing: `_begin_replace` queues `move_to_trash(info.dest)` and
    assumes it landed, but nothing reports back if it didn't (no trash
    volume, permissions, sandbox). `Path.rename` onto a path that still
    exists would silently replace it -- the module doc's own "Safe
    operations only" rule forbids that hard delete -- so a target that's
    still there once the trash should have cleared it must turn into an
    error instead of an overwrite."""
    (sample_tree / "alpha" / "readme.txt").write_text("old")
    fm = FileManager(sample_tree)
    ui = h(fm)
    monkeypatch.setattr(fm.actions, "move_to_trash", lambda path: None)  # the trash silently does nothing
    fm._cut(fm._node_for(sample_tree / "readme.txt"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)
    ui.click_text("Replace")
    ui.step()  # deliver REPLACE_WAKE: the queued trash never actually ran
    settle_tasks(fm)

    assert (sample_tree / "alpha" / "readme.txt").read_text() == "old", (
        "the old file must survive -- a failed trash must never turn into a hard delete"
    )
    assert (sample_tree / "readme.txt").read_text() == "hello", "the move must not have happened either"
    assert "still there" in fm.message, fm.message
