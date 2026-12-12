"""Background execution for copy/move/duplicate/trash (#196): a small
task/engine abstraction that keeps `_OpsMixin`'s own filesystem work off the
dispatch thread -- the thread `_handle`/`_dispatch` run on, and the one
`run_tui()`/`run_native()` block for their whole session (`QuiApp`/
`QuiAppActions` are both `#[unsendable]`; a `self.actions.*` call from any
other thread panics the PyO3 borrow the same way a reentrant call from
inside a handler already does, just with no friendly `ReentrantCallError`
to catch it -- see `TaskEngine`'s own doc for why that keeps every
`self.actions`/model-tree mutation on this module's own "apply on the
dispatch thread" side of the split).

A job runs on its own private asyncio event loop (`TaskEngine._ensure_loop`),
started lazily on a daemon thread the first time `run` is called: neither
`run_tui()`/`run_native()` (both block the calling thread inside Rust, per
their own docs) nor the headless `step()` harness this suite drives through
(`conftest.py`) ever run an asyncio loop of their own for `asyncio.
to_thread` to schedule onto, so this engine brings its own rather than
asking either one to change shape -- `quadraui.aio.async_handler`/`.run()`
are built for a caller already driving `App` through `await app.
run_async()`, which this app's `cli.py` does not (and, per `aio.run`'s own
doc, could not without also wiring real terminal input through `push_event`/
`push_key_event`, a different, unrelated project).

Progress (bytes/items done out of a batch's own total) is tracked on
`Task` -- `quadraui.aio.progress`'s own thread-safe, coalescing `report()`
is what a `work` callable calls as often as it likes from the worker
thread `asyncio.to_thread` runs it on; only the latest call between two
deliveries on the engine's own loop is ever applied, the same "a burst
coalesces to the last value" story that function's own doc tells.
`TaskEngine.running()`/`progress_summary()` (#197) are what
`chrome.status_leaf`'s own gauge segment and the Show Tasks overlay
(`overlays.tasks_overlay_items`) read this off of, every frame/overlay-
open rather than caching a copy. `Task.cancel` (a `threading.Event`) is
set by the Show Tasks overlay's own per-job Cancel row
(`FileManager._cancel_task`); `work` already checks it between entries so
that wiring has nothing left to add to this module.

Completion still reaches the dispatch thread the same way `search.py`'s
`_search_worker`/`SEARCH_WAKE`/`FileManager._drain_searches` already do it
for a folder walk: once a job's `work` returns (or raises), the engine
posts `TASK_WAKE` through the given `QuiAppWaker` -- `post`, not `notify`,
since this needs a real `{"User": ...}` event queued for `run_tui()`'s own
loop to wake and dispatch, not `quadraui.aio.run`'s wake-notify hook, which
nothing here arms. `FileManager._drain_tasks` (the `_handle` branch for
`TASK_WAKE`) is what actually calls the finished `Task.on_done`, on the
dispatch thread -- the only place a `work` callable's own result is safe to
turn into `self.actions.*` calls and model-tree mutations."""

from __future__ import annotations

import asyncio
import os
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from quadraui.aio import progress as _progress

# The `User` payload a finished job's own wake carries -- `FileManager.
# _handle`'s own `isinstance(event, dict) and event.get("User") == TASK_WAKE`
# branch, the same shape `SEARCH_WAKE`/`FS_WATCH_WAKE` already use.
TASK_WAKE = "quadrafiles.tasks"


@dataclass
class Task:
    """One running (or finished) background job -- this module's own
    counterpart to `search.SearchState`. `items_total`/`bytes_total` are
    set once, at `TaskEngine.run`; `items_done`/`bytes_done` are updated
    only by the coalescing `report()` `TaskEngine.run` builds around this
    task (never touched directly), from whichever thread `work` itself
    runs on. `done`/`error`/`result` are written exactly once, right
    before the engine posts `TASK_WAKE` -- read them only after seeing
    this task back from `TaskEngine.drain()`, never before."""

    label: str
    items_total: int = 0
    bytes_total: int = 0
    items_done: int = 0
    bytes_done: int = 0
    done: bool = False
    error: str | None = None
    result: Any = None
    cancel: threading.Event = field(default_factory=threading.Event)
    # `time.monotonic()` the instant `TaskEngine.run` built this task --
    # `progress_summary`'s own rate-since-start ETA math (#197). Wall-clock
    # (`time.time()`) would be wrong the moment a host clock adjustment
    # (NTP, sleep/wake) landed mid-job; nothing here needs to survive a
    # process restart, so the monotonic clock's own "meaningless across
    # processes" limitation never matters.
    started: float = field(default_factory=time.monotonic)
    # `_OpsMixin`'s own completion closure for this job (its "apply the
    # result on the dispatch thread" half) -- set by the caller right after
    # `TaskEngine.run` returns this `Task`, read only by `FileManager.
    # _drain_tasks` once `done` is true. Kept here, not threaded through
    # `TaskEngine.drain()`'s own return value, so the engine itself never
    # needs to know anything about `ops.py`'s own result shapes.
    on_done: Callable[["Task"], None] | None = field(default=None, repr=False, compare=False)


class TaskEngine:
    """Runs filesystem batches off the dispatch thread -- see the module
    doc for the full story. One engine per `FileManager`, one private
    event-loop thread shared by every job it ever runs; `_ensure_loop`
    starts that thread the first time `run` is actually called, not in
    `__init__`, so a session that never copies/moves/duplicates/trashes
    anything never pays for a thread it has no use for."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        # Every `Task` this engine has ever started, from `run()` until
        # `drain()` hands it back: `_pending` while its own `work` hasn't
        # returned yet, `_done` from then until the next `drain()` call.
        # `idle()` -- a test's own "wait for the real work, then deliver
        # its wake" helper (`conftest.settle_tasks`) -- is exactly "both
        # are empty".
        self._pending: list[Task] = []
        self._done: list[Task] = []

    def _ensure_loop(self) -> asyncio.AbstractEventLoop:
        """The private loop every job's own coroutine runs on, started
        once and kept running (`run_forever`) for as long as this engine
        exists -- a daemon thread, so it never keeps the process alive on
        its own once every other thread has exited."""
        with self._lock:
            if self._loop is not None:
                return self._loop
            ready = threading.Event()
            loop_box: list[asyncio.AbstractEventLoop] = []

            def _run() -> None:
                loop = asyncio.new_event_loop()
                asyncio.set_event_loop(loop)
                loop_box.append(loop)
                ready.set()
                loop.run_forever()

            threading.Thread(target=_run, name="quadrafiles-tasks", daemon=True).start()
            ready.wait()
            self._loop = loop_box[0]
            return self._loop

    def run(
        self,
        waker,
        label: str,
        work: Callable[[Task, Callable[[int, int], None]], Any],
        *,
        items_total: int = 0,
        bytes_total: int = 0,
    ) -> Task:
        """Starts `work(task, report)` on a worker thread for a fresh
        `Task` (`label`, `items_total`/`bytes_total` -- a future progress
        UI's own display text), and returns that `Task` right away: this
        call never blocks on `work` itself. `report(items_done,
        bytes_done)` is the thread-safe, coalescing callable `work` should
        call as often as it likes (even from a thread other than the one
        `work` itself runs on, e.g. a `shutil.copyfileobj` callback) --
        `quadraui.aio.progress`'s own doc covers the coalescing contract in
        full. `work` checks `task.cancel` between entries on its own;
        nothing here sets it (#198's own job).

        Whatever `work` returns lands on `task.result`; an exception it
        raises is caught here and lands on `task.error` instead (the
        batch reports its own failure, the same `_search_worker` doc's
        "it doesn't kill the app" story) -- either way `task.done` is set
        and `waker.post(TASK_WAKE)` fires exactly once, from the engine's
        own loop thread. `FileManager._drain_tasks` (on the dispatch
        thread) is what actually calls `task.on_done` once it sees this
        task back from `drain()`."""
        loop = self._ensure_loop()
        task = Task(label=label, items_total=items_total, bytes_total=bytes_total)
        with self._lock:
            self._pending.append(task)

        def _apply_progress(value: tuple[int, int]) -> None:
            items_done, bytes_done = value
            task.items_done = items_done
            task.bytes_done = bytes_done

        async def _job() -> None:
            report = _progress(waker, _apply_progress)

            def _report(items_done: int, bytes_done: int) -> None:
                report((items_done, bytes_done))

            try:
                task.result = await asyncio.to_thread(work, task, _report)
            except Exception as exc:  # the batch reports its own failure; see the module doc
                task.error = str(exc) or type(exc).__name__
            finally:
                task.done = True
                with self._lock:
                    self._pending.remove(task)
                    self._done.append(task)
                waker.post(TASK_WAKE)

        asyncio.run_coroutine_threadsafe(_job(), loop)
        return task

    def drain(self) -> list[Task]:
        """Every task that finished since the last `drain()` call --
        `FileManager._drain_tasks`'s own tail call, always on the dispatch
        thread."""
        with self._lock:
            done, self._done = self._done, []
        return done

    def running(self) -> list[Task]:
        """A thread-safe snapshot of every `Task` whose own `work` hasn't
        returned yet -- `chrome.status_leaf`'s own gauge segment and
        `overlays.tasks_overlay_items`'s own Show Tasks list (#197), both
        read this fresh every frame/overlay-open rather than touching
        `_pending` itself, which only ever mutates under `self._lock`
        (appended by `run()` on the dispatch thread, removed by `_job`'s
        own `finally` on this engine's loop thread). The `Task` objects
        themselves are still live and still mutating (`items_done`/
        `bytes_done`, from whichever thread `work`'s own `report` calls
        land on) -- fine for a read-only display, the same "read a plain
        int off a live object with no lock" story `Task`'s own doc already
        tells for `report`."""
        with self._lock:
            return list(self._pending)

    def has_pending(self) -> bool:
        """Some job's own `work` hasn't returned yet --
        `conftest.settle_tasks`'s own "wait for the real work to finish,
        then deliver its wake" poll condition, the one thing a test
        (running on the dispatch thread itself, same as the real app) can
        safely check about a job running on this engine's own thread(s).
        `False` the instant every outstanding `work` call has returned,
        even if its own `Task` hasn't been drained (`drain()`) yet --
        that drain is exactly what posting and stepping the wake this
        helper sends right after is for."""
        with self._lock:
            return bool(self._pending)


def _human_eta(seconds: float) -> str:
    """`"7s"` / `"3m"` / `"3m 20s"` / `"1h 20m"` -- `progress_summary`'s
    own duration text. Rounds down to whole seconds; this app's jobs run
    for seconds to low minutes, never long enough that sub-second
    precision or a days component would mean anything to a glance at the
    status line."""
    total = max(0, int(seconds))
    if total < 60:
        return f"{total}s"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m" if secs == 0 else f"{minutes}m {secs}s"
    hours, mins = divmod(minutes, 60)
    return f"{hours}h" if mins == 0 else f"{hours}h {mins}m"


def progress_summary(task: Task) -> str:
    """`"N%"`, or `"N% · ETA <human>"` once a rate is measurable --
    `chrome.status_leaf`'s own gauge segment and `overlays.
    tasks_overlay_items`'s own per-job detail text both call this, so the
    percent/ETA math lives exactly once (#197). No ETA at all until
    `task.items_done` and the elapsed time since `task.started` are both
    positive -- the first `report()` call of a batch, or a batch with no
    `items_total` of its own (`bytes_total`-only progress, not yet
    reported by any caller in this app), has no rate to extrapolate from
    yet."""
    if task.items_total <= 0:
        return "working…"
    percent = min(100, round(100 * task.items_done / task.items_total))
    remaining = task.items_total - task.items_done
    if task.items_done <= 0 or remaining <= 0:
        return f"{percent}%"
    elapsed = time.monotonic() - task.started
    if elapsed <= 0:
        return f"{percent}%"
    rate = task.items_done / elapsed
    if rate <= 0:
        return f"{percent}%"
    return f"{percent}% · ETA {_human_eta(remaining / rate)}"


def start_folder_size_task(engine: TaskEngine, waker, path: Path) -> Task:
    """Starts a background recursive byte count of `path` on `engine` --
    the Get Info/Properties panel's own live folder size (#90), unlike
    the shallow direct-children-only count the preview pane's own
    `preview_content.folder_summary_lines` and the details grid's own
    `Kind`/`Contains` column already show. A plain `os.walk` (symlinked
    subdirectories are never followed -- `os.walk`'s own default, same
    "don't risk a cycle" choice every other tree walk in this app already
    makes) rather than `ops.recursive_size`'s own separate function: this
    is the one and only caller, so the walk lives right here next to the
    `Task`/`report` plumbing it needs, instead of a thin wrapper in
    `ops.py` that would just call back into this module anyway. `report`
    is called once per directory level (its own entries all counted
    together), not once per file -- a folder with thousands of small
    files would otherwise coalesce most of those calls away for nothing
    (`Task`'s own doc on `report`'s coalescing contract) while still
    costing one Python-level call per file. `task.cancel` is checked the
    same way every other job's own `work` callable here does, even though
    nothing in this app's own UI offers a Cancel for this particular job
    yet -- `TaskEngine.run`'s own contract leaves every `Task` with a
    working `cancel` regardless, so honoring it costs nothing and keeps
    this job consistent with every sibling that already does. A
    permission error on an individual file (`stat()` raising) is skipped
    rather than failing the whole walk -- the same "best-effort size, not
    an all-or-nothing read" story the shallow folder-summary count already
    tells for its own per-child `size_bytes`; a directory the walk itself
    can't read (`os.walk`'s own `onerror`) is silently dropped from the
    total for the same reason."""

    def work(task: Task, report: Callable[[int, int], None]) -> int:
        total = 0
        count = 0
        for root, _dirs, files in os.walk(path, onerror=lambda exc: None):
            if task.cancel.is_set():
                break
            for name in files:
                try:
                    total += os.lstat(os.path.join(root, name)).st_size
                except OSError:
                    continue
                count += 1
            report(count, total)
        return total

    return engine.run(waker, "Get Info size", work, items_total=0)
