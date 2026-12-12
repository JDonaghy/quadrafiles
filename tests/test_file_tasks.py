"""#196 black-box + unit coverage: the background task engine copy/move/
duplicate/trash now run through (`tasks.TaskEngine`). The suite elsewhere
(`test_file_ops.py`, `test_clipboard.py`, `test_multi_select.py`, `test_undo.
py`) already drives the rewritten `ops.py` methods end to end -- `settle_
tasks` (`conftest.py`) is what lets each of those keep asserting the exact
same messages/undo/selection the old, fully-synchronous methods gave.

This file covers what's genuinely new instead: that a slow job really does
run off the dispatch thread (so the rest of the app keeps responding while
it's in flight -- the one behavior no synchronous call could ever give),
and `TaskEngine`'s own progress/cancel contract, which nothing else in the
suite exercises directly since no progress UI or Cancel button exists yet
(#197/#198 own those)."""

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
