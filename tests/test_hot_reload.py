"""Black-box coverage for `FileManager`'s hot reload (`--reload`): the running
app re-imports its watched modules when their source files change, keeps the
session's state across the swap, survives a broken edit with the last good
code, and surfaces a failed reload in the status bar.

Both the watcher/rebind machinery *and* the reload/rollback orchestration
(`App.enable_hot_reload`/`reload`/`reload_if_changed`, plus the
first-render-raises rollback) are `quadraui.app.App`'s own
(`quadraui.app.hot_reload`, exercised exhaustively by quadraui-py's suite).
`FileManager` only supplies `self.app` with bound `view`/`on_event` methods
(so `App.reload()`'s own-instance `__class__` swap lands on `self` with no
render trampoline in between) and its own default watch list
(`_HOT_RELOAD_DEPENDENCY_MODULES`); `FileManager.enable_hot_reload`/
`disable_hot_reload`/`reload`/`reload_if_changed`/`reload_error`/
`reload_count` are thin pass-throughs onto `self.app`'s own. What these
tests pin down is that wiring: the default watch list, the wake event the
watcher thread posts, the bound-method rebind landing on `self`, and the
status-bar surface. All reloads are synchronous (`interval=None`) -- the
thread itself only posts the wake event driven here. The app module's own
file is touched with `os.utime` only -- a reload trigger, never a content
change.
"""

import importlib
import os
import sys
import textwrap
import time
import uuid
from pathlib import Path

import pytest

from quadraui.app.hot_reload import restore_modules

import quadrafiles.app as app_module
import quadrafiles.ops as ops_module
import quadrafiles.views.details as details_module
from quadrafiles import FileManager
from quadrafiles.app import DOWN_KEY, ENTER_KEY, HOT_RELOAD_WAKE, _key_event


def _touch(path: Path) -> None:
    """Bump a file's mtime into the future without changing its content, so
    the watcher's (mtime, size) stamp reports a change no matter the
    filesystem's timestamp granularity or a fast follow-up edit."""
    stamp = max(time.time(), path.stat().st_mtime) + 10
    os.utime(path, (stamp, stamp))


class _TempModule:
    """A throwaway importable module written under `tmp_path` -- the way to
    put a genuinely broken (or edited) module through the watcher without
    touching this repo's own sources."""

    def __init__(self, tmp_path: Path, source: str):
        self.name = "fm_hot_reload_fixture_" + uuid.uuid4().hex[:8]
        self.path = tmp_path / f"{self.name}.py"
        self.path.write_text(textwrap.dedent(source))
        # `importlib.reload` re-resolves the module's spec, so its directory
        # must stay importable for the whole test. The name is unique, so the
        # stale entry is harmless.
        sys.path.insert(0, str(tmp_path))
        self.module = importlib.import_module(self.name)

    def write(self, source: str) -> None:
        self.path.write_text(textwrap.dedent(source))
        _touch(self.path)


@pytest.fixture(autouse=True)
def _restore_the_real_app_module():
    """A successful reload of the real `quadrafiles.app` re-executes the
    module in place, replacing every module-level name (`FileManager`,
    `_Quit`, ...) with fresh objects, while everything that imported from it
    once at startup -- `quadrafiles/__init__`'s re-export, other test
    modules collected earlier -- still holds the originals. That identity
    split leaks past this file: `pytest.raises(_Quit)` in
    test_keys_after_click raises-misses the fresh class and fails the suite.

    Several tests below call `enable_hot_reload()` with no modules at all
    -- the real `--reload` shape, `FileManager`'s own default watch list
    (`_HOT_RELOAD_DEPENDENCY_MODULES`) -- and `App.reload()` re-executes
    *every* watched module on any one of them changing, not just the one
    whose mtime moved. So this snapshots -- and restores -- all of them,
    not just `app_module`: leaving even one unrestored (`places.py`, say)
    means every name a later-collected test module already imported from
    it (`places.VirtualPlace`) keeps comparing against this file's own
    stale reloaded class forever after, while `app_module`'s own (restored)
    code still resolves the same name against the *original* class --
    an `isinstance` check straddling the two silently stops matching
    anything, in a test file nowhere near this one."""
    watched = [*FileManager._HOT_RELOAD_DEPENDENCY_MODULES, app_module.__name__]
    saved = {name: dict(sys.modules[name].__dict__) for name in watched if name in sys.modules}
    yield
    restore_modules(saved)


@pytest.fixture
def fm(sample_tree):
    manager = FileManager(sample_tree)
    yield manager
    manager.disable_hot_reload()  # no watcher thread outlives its test


def test_no_reload_until_a_source_file_changes(fm):
    fm.enable_hot_reload(interval=None)
    assert fm.reload_if_changed() is False
    assert fm.reload_count == 0


def test_reimport_keeps_the_session_and_rebinds_the_class(fm):
    fm.enable_hot_reload(interval=None)
    fm.step(_key_event(ENTER_KEY))  # open the root as a tab (session state)
    old_class = type(fm)

    _touch(Path(app_module.__file__))

    assert fm.reload_if_changed() is True
    assert fm.reload_error is None
    assert type(fm) is not old_class, "the class never swapped to the reloaded one"
    assert [n.name for n in fm.open] == [fm.root.name], "open tabs lost"
    assert fm.cursor is fm.root, "cursor lost"
    fm.step(_key_event(DOWN_KEY))  # the reloaded code drives the app fine
    # (opening the root handed key focus to its grid -- focus follows the
    # open -- so Down selects that listing's first row, not the tree)
    assert fm.selected_file.name == "alpha"


def test_an_edit_to_a_mixin_module_hot_reloads_too(fm):
    """`FileManager` inherits `_OpsMixin` from `ops.py` (one of the modules
    #60 split out of this one) -- watching it alongside `app_module`,
    dependency first per `enable_hot_reload`'s own doc, proves `--reload`
    still hot-swaps an edit to a *moved* module, not just to `app.py`
    itself: `reload()` re-executes every watched module (`ops.py` first, so
    `app.py`'s `class FileManager(_OpsMixin, ...)` statement picks up the
    fresh one), then rebinds `self.__class__` to the freshly-defined
    `FileManager`."""
    saved_ops = dict(ops_module.__dict__)
    try:
        fm.enable_hot_reload(ops_module, app_module, interval=None)
        fm.step(_key_event(ENTER_KEY))  # open the root as a tab (session state)
        old_class = type(fm)

        _touch(Path(ops_module.__file__))

        assert fm.reload_if_changed() is True
        assert fm.reload_error is None
        assert type(fm) is not old_class, "the class never swapped to the reloaded one"
        assert [n.name for n in fm.open] == [fm.root.name], "open tabs lost"

        # `_new_folder` lives on `_OpsMixin`; still callable on the reloaded
        # class, and it still finds its usual collaborators
        # (`_add_child`/`_set_selected_file`/`_start_rename`, all `app.py`'s
        # own) through the same reloaded instance.
        fm._new_folder()
        assert fm.edit_mode == "rename"
        assert fm.rename_target is not None and fm.rename_target.name == "untitled folder"
    finally:
        restore_modules({ops_module.__name__: saved_ops})


def test_the_default_watch_list_hot_reloads_a_moved_module_too(fm):
    """The actual `--reload` shape (`cli.py`, `app.py`'s own `__main__`) calls
    `enable_hot_reload()` with no modules at all -- the default has to cover
    the mixin modules `FileManager` is built from, not just `app.py` itself,
    or an edit to `ops.py` would silently stop hot-swapping under a real
    `--reload` session."""
    saved_ops = dict(ops_module.__dict__)
    try:
        fm.enable_hot_reload(interval=None)  # no modules: the CLI's own call
        fm.step(_key_event(ENTER_KEY))  # open the root as a tab (session state)
        old_class = type(fm)

        _touch(Path(ops_module.__file__))

        assert fm.reload_if_changed() is True
        assert fm.reload_error is None
        assert type(fm) is not old_class, "the class never swapped to the reloaded one"
        assert [n.name for n in fm.open] == [fm.root.name], "open tabs lost"

        # `_new_folder` lives on `_OpsMixin` (`ops.py`); still callable and
        # still finds its `app.py` collaborators through the reloaded
        # instance, proving the default watch list picked the edit up.
        fm._new_folder()
        assert fm.edit_mode == "rename"
        assert fm.rename_target is not None and fm.rename_target.name == "untitled folder"
    finally:
        restore_modules({ops_module.__name__: saved_ops})


def test_the_default_watch_list_hot_reloads_an_edit_to_a_views_module(fm):
    """`chrome.py`/`details.py`/`overlays.py` hold the render code `view()`
    composes every frame -- moved out of `app.py` into `quadrafiles.views`,
    where `enable_hot_reload()`'s default watch list must still cover them
    (`_HOT_RELOAD_DEPENDENCY_MODULES`'s own doc). Touching `details.py`'s
    mtime alone -- not `app.py`'s -- and asserting the reload fires proves
    `details` is genuinely in the watched set: `app.py`'s own `from .views
    import details` is a plain already-imported-module lookup, not a
    re-execution, so a reload driven only by `app.py`'s mtime would pass
    even with `details` missing from the list, masking this exact
    regression."""
    fm.enable_hot_reload(interval=None)  # no modules: the CLI's own call
    watched = {m.__name__ for m in fm.app._watcher.modules}
    assert "quadrafiles.views.chrome" in watched
    assert "quadrafiles.views.details" in watched

    _touch(Path(details_module.__file__))

    assert fm.reload_if_changed() is True
    assert fm.reload_error is None


def test_a_successful_reload_shows_a_live_counter_in_the_status_bar(fm):
    fm.enable_hot_reload(interval=None)
    assert "reloads" not in fm.app.screen()

    _touch(Path(app_module.__file__))
    assert fm.reload_if_changed() is True

    assert "reloads: 1" in fm.app.screen()


def test_a_broken_edit_keeps_the_last_good_code_and_surfaces_the_error(fm, tmp_path):
    helper = _TempModule(tmp_path, "VALUE = 1\n")
    fm.enable_hot_reload(app_module, helper.module, interval=None)
    fm.step(_key_event(ENTER_KEY))

    helper.write("def broken(:\n")

    assert fm.reload_if_changed() is False
    assert type(fm.reload_error).__name__ == "SyntaxError"
    assert "reload failed" in fm.app.screen(), "status bar never showed the failure"
    fm.step(_key_event(DOWN_KEY))  # the last good code still drives
    # (the root tab's grid holds key focus -- focus follows the open -- so
    # Down moves its row selection, not the tree cursor)
    assert fm.selected_file.name == "alpha"

    helper.write("VALUE = 2\n")  # a later good save clears the error
    assert fm.reload_if_changed() is True
    assert fm.reload_error is None


def test_the_watcher_threads_wake_event_triggers_the_reload(fm):
    fm.enable_hot_reload(interval=None)  # the wake path, minus the thread
    _touch(Path(app_module.__file__))

    # A `User` payload is in-process-only and never survives the wire
    # (`push_event` rejects it) -- it reaches the loop through the waker,
    # exactly as the watcher thread posts it.
    fm.app.qui.waker().post(HOT_RELOAD_WAKE)
    fm.app.step()

    assert fm.reload_count == 1
    assert fm.reload_error is None


def test_a_first_render_that_raises_rolls_back_to_the_last_good_code(fm):
    fm.enable_hot_reload(interval=None)
    old_class = type(fm)
    _touch(Path(app_module.__file__))
    assert fm.reload() is True  # class swapped; rollback armed for one frame

    # Break the view `self.app` actually calls each render (`App._view`,
    # the bound method `App.reload()` just rebound `self` onto). This dies
    # with the rollback: `App.reload()`'s own rollback closure puts `_view`
    # (and `self.__class__`) back to what they were before this reload, so
    # the broken lambda assigned here is gone by the time this returns.
    fm.app._view = lambda: (_ for _ in ()).throw(ZeroDivisionError())
    fm.step(_key_event(DOWN_KEY))  # the first frame with the new code raises

    assert type(fm.reload_error).__name__ == "ZeroDivisionError"
    assert fm.reload_count == 0
    assert type(fm) is old_class
    fm.step(_key_event(ENTER_KEY))  # the rolled-back code still drives
    assert fm.open and fm.app.screen(), "the rolled-back code no longer drives the app"


def test_the_watcher_thread_notices_an_edit_and_the_pump_reloads(fm, tmp_path):
    """The real `--reload` shape: a background thread notices the file change
    and the next pump of the event loop does the reload. Polls with a
    deadline instead of sleeping a fixed interval, so it is no flakier than
    the watcher thread itself."""
    helper = _TempModule(tmp_path, "VALUE = 1\n")
    fm.enable_hot_reload(helper.module, interval=0.05)
    helper.write("VALUE = 2\n")

    deadline = time.time() + 3
    while fm.reload_count == 0:
        assert time.time() < deadline, "watcher thread never posted its wake"
        fm.app.step()  # each pump drains waker-posted events
        time.sleep(0.05)

    assert fm.reload_error is None
    assert helper.module.VALUE == 2


def test_a_wake_the_backend_loses_does_not_stall_the_watch(fm, tmp_path, monkeypatch):
    """Regression (originally against this app's own `_watch_loop`, now
    against `App`'s own `_PollThread`/`_handle_event`): a watcher thread
    that only posts once per distinct change, and latches until the
    watcher re-arms, leaves the watch permanently mute if a wake the
    backend drops or delivers while the handler cannot reload (observed
    live: a --reload native window stopped picking up saves mid-session) --
    the reload that re-arms the watcher never ran, so no further wake is
    ever posted. Patched on `fm.app` (not `fm`): `App._handle_event` calls
    its own `reload_if_changed` directly on the wake path, never
    `FileManager`'s pass-through. Simulate that lost first wake, then
    assert the thread posts again and the next pump applies the edit."""
    helper = _TempModule(tmp_path, "VALUE = 1\n")
    fm.enable_hot_reload(helper.module, interval=0.05)
    real = fm.app.reload_if_changed
    drop = [True]

    def lose_the_first_wake():
        if drop[0]:
            drop[0] = False
            return False  # consumed without a reload: watcher never re-armed
        return real()

    monkeypatch.setattr(fm.app, "reload_if_changed", lose_the_first_wake)
    helper.write("VALUE = 2\n")

    deadline = time.time() + 3
    while fm.reload_count == 0:
        assert time.time() < deadline, "a lost wake stalled the watch forever"
        fm.app.step()  # each pump drains waker-posted events
        time.sleep(0.05)

    assert fm.reload_error is None
    assert helper.module.VALUE == 2


def test_enable_disable_cycle_starts_and_stops_the_watcher_thread(fm):
    fm.enable_hot_reload(interval=0.05)
    assert fm.app._poller is not None
    fm.disable_hot_reload()
    assert fm.app._poller is None
