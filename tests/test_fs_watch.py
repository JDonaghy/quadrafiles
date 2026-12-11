"""Black-box coverage for live filesystem watching: an external change to the
active tab's own folder (another process adding, removing, or rewriting an
entry -- Finder, a terminal, `rm`/`mv`, ...) shows up without the user
pressing `r`. Also covers #93's own extension of that: every other folder
visible on screen right now (an expanded outline level, an open Miller
column, the preview pane's own folder summary) gets the same treatment, and
every *inactive* tab catches up the moment it's activated instead of being
polled while out of sight.

Mirrors `test_hot_reload.py`'s shape: `enable_fs_watch(interval=None)` is the
synchronous path exercised directly here, and a couple of tests cover the
real background-thread wiring (`interval=...`) and the wake event it posts
through the waker. The watcher itself (`_FolderSnapshot`) only stats one
folder's own listing -- no OS-level watcher, no new dependency."""

import os
import shutil
import time
from pathlib import Path

import pytest

from conftest import row_id
from quadrafiles import FileManager
from quadrafiles.app import DOWN_KEY, ENTER_KEY, FS_WATCH_WAKE, MENU_VIEW_COLUMNS_ID, RIGHT_KEY, _key_event
from quadrafiles.fs import _VisibleFolderWatch


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers, same shape `test_navigation.py`'s own
    `_accel` helper builds."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _touch(path: Path) -> None:
    """Bump a file's mtime into the future without changing its content, so
    the watcher's (mtime, size) stamp reports a change no matter the
    filesystem's timestamp granularity or a fast follow-up edit."""
    stamp = max(time.time(), path.stat().st_mtime) + 10
    os.utime(path, (stamp, stamp))


@pytest.fixture
def fm(sample_tree):
    manager = FileManager(sample_tree, width=120, height=30)
    yield manager
    manager.disable_fs_watch()  # no watcher thread outlives its test


def test_no_change_until_the_active_folder_actually_changes(fm):
    fm.enable_fs_watch(interval=None)
    assert fm.fs_watch_if_changed() is False


def test_an_external_file_added_to_the_active_folder_is_picked_up(fm, sample_tree):
    fm.enable_fs_watch(interval=None)

    (sample_tree / "new_from_outside.txt").write_text("hi")

    assert fm.fs_watch_if_changed() is True
    assert "new_from_outside.txt" in fm.app.screen()


def test_an_external_delete_is_picked_up_and_clears_a_stale_selection(fm, sample_tree):
    fm.enable_fs_watch(interval=None)
    fm.step(_key_event(DOWN_KEY))  # select the first row ("alpha")
    assert fm.selected_file is not None

    shutil.rmtree(sample_tree / "alpha")

    assert fm.fs_watch_if_changed() is True
    assert "alpha" not in [n.name for n in fm.cursor.children]
    assert fm.selected_file is None, "the selection survived the folder it pointed at being deleted"


def test_an_external_content_rewrite_is_also_a_change(fm, sample_tree):
    fm.enable_fs_watch(interval=None)
    _touch(sample_tree / "readme.txt")

    assert fm.fs_watch_if_changed() is True
    assert fm.cursor.load_error is False
    screen = fm.app.screen()
    assert "readme.txt" in screen
    assert "reloaded" in fm.message


def test_the_watcher_threads_wake_event_triggers_a_refresh(fm, sample_tree):
    fm.enable_fs_watch(interval=None)  # the wake path, minus the thread
    (sample_tree / "new_from_outside.txt").write_text("hi")

    # A `User` payload is in-process-only (`push_event` rejects it); it
    # reaches the loop through the waker, exactly as the watcher thread
    # posts it.
    fm.app.qui.waker().post(FS_WATCH_WAKE)
    fm.app.step()

    assert "new_from_outside.txt" in fm.app.screen()


def test_the_watcher_thread_notices_an_external_change_and_the_pump_refreshes(fm, sample_tree):
    fm.enable_fs_watch(interval=0.05)

    (sample_tree / "new_from_outside.txt").write_text("hi")

    deadline = time.time() + 3
    while "new_from_outside.txt" not in fm.app.screen():
        assert time.time() < deadline, "watcher thread never posted its wake"
        fm.app.step()  # each pump drains waker-posted events
        time.sleep(0.05)


def test_switching_tabs_moves_the_watch_to_the_new_active_folder(fm, sample_tree):
    fm.enable_fs_watch(interval=None)
    fm.step(_key_event(DOWN_KEY))   # select "alpha"
    fm.step(_key_event(ENTER_KEY))  # drill into it: cursor.path is now .../alpha
    assert fm.cursor.path == sample_tree / "alpha"

    # The very first check against the newly-active folder always reports a
    # change (it hasn't been baselined yet) -- consume that one first.
    fm.fs_watch_if_changed()

    (sample_tree / "alpha" / "added_after_drilling_in.txt").write_text("hi")
    assert fm.fs_watch_if_changed() is True
    assert "added_after_drilling_in.txt" in fm.app.screen()


def test_enclosing_folder_goes_up_and_the_watch_does_not_clear_that_selection(sample_tree):
    """A navigation (Up/Back/breadcrumb) pre-selects the folder just left --
    see `tests/test_navigation.py`'s own coverage of that. With the watch
    running, the first tick against the newly-active folder must not read
    as "changed" (it was never watched before) and silently drop that
    selection via a spurious `_refresh()`."""
    fm = FileManager(sample_tree / "alpha", width=120, height=30)
    fm.enable_fs_watch(interval=None)

    fm.step(_accel("fm:accel:enclosing_folder_alt"))

    assert fm.cursor.path == sample_tree
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"

    assert fm.fs_watch_if_changed() is False
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"


def test_enable_disable_cycle_starts_and_stops_the_watcher_thread(fm):
    fm.enable_fs_watch(interval=0.05)
    assert fm._fw_thread is not None
    fm.disable_fs_watch()
    assert fm._fw_thread is None


def test_fs_watch_if_changed_without_enabling_first_raises(fm):
    with pytest.raises(RuntimeError):
        fm.fs_watch_if_changed()


# --- #93: every visible folder, not just the active one ---------------------


def test_an_external_add_inside_a_nested_expanded_outline_level_shows_up_on_a_poll(tmp_path):
    """Two outline levels deep (#132's own disclosure triangles nest): the
    active tab's own cursor (the root) never notices this edit -- it
    touches neither the root's own listing nor its immediate child
    `alpha`'s, only `alpha/nested`'s own, two levels down -- so this only
    passes through `_visible_watch_targets`'s own recursive walk
    (`fs._expanded_descendants`), not the cursor's existing full-fidelity
    watch (`FileManager._fw_watcher`, unrelated to #93)."""
    (tmp_path / "alpha").mkdir()
    (tmp_path / "alpha" / "nested").mkdir()
    (tmp_path / "alpha" / "nested" / "deep.txt").write_text("deep")
    fm = FileManager(tmp_path, width=140, height=30, sections=[])
    try:
        fm.step(_key_event(DOWN_KEY))  # selects "alpha" (the only entry)
        fm.step(_key_event(RIGHT_KEY))  # expand alpha
        fm.step(_key_event(DOWN_KEY))  # selects "nested"
        fm.step(_key_event(RIGHT_KEY))  # expand nested
        assert "deep.txt" in fm.app.screen()
        fm.enable_fs_watch(interval=None)

        (tmp_path / "alpha" / "nested" / "new_from_outside.txt").write_text("hi")

        assert fm.fs_watch_if_changed() is True
        assert "new_from_outside.txt" in fm.app.screen()
    finally:
        fm.disable_fs_watch()


def test_a_file_added_to_an_inactive_tabs_folder_appears_once_that_tab_is_activated(fm, sample_tree):
    """`beta` opened in its own tab, then left for the root tab: while
    `beta`'s tab sits inactive it is not polled at all (#93's own "refresh
    on activation, not by polling"), but switching back to it must still
    catch an edit made while it was out of sight."""
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": row_id(fm, "beta")}}]})
    fm.step(_accel("fm:accel:new_tab"))  # beta, in its own tab (now active)
    assert fm.active_tab == 1 and fm.cursor.name == "beta"
    fm.enable_fs_watch(interval=None)
    fm.step({"TabBar": ["fm:tabs", {"TabActivated": {"index": 0}}]})  # back to the root tab
    assert fm.active_tab == 0

    (sample_tree / "beta" / "new_from_outside.txt").write_text("hi")

    fm.step({"TabBar": ["fm:tabs", {"TabActivated": {"index": 1}}]})  # reactivate beta's tab

    assert fm.active_tab == 1
    assert "new_from_outside.txt" in fm.app.screen()


def test_an_external_add_inside_the_previewed_folder_refreshes_its_summary(tmp_path):
    """The preview pane's own folder-summary target (#84/#93): selecting a
    folder two levels under the cursor (so the cursor's own existing
    full-fidelity watch can't be what's noticing this) and adding a file
    inside it externally must update the summary's "N items"/name list --
    not just `Node.children` itself, which `_reload_node` always
    refreshes, but also the preview pane's own cached leaf
    (`FileManager._preview_leaf`), which stays stale unless the reload
    path explicitly rebuilds it (see `_reload_node`'s own doc)."""
    (tmp_path / "alpha").mkdir()
    (tmp_path / "alpha" / "nested").mkdir()
    (tmp_path / "alpha" / "nested" / "deep.txt").write_text("deep")
    fm = FileManager(tmp_path, width=140, height=30, sections=[])
    try:
        fm.preview_visible = True
        fm.step(_key_event(DOWN_KEY))  # selects "alpha"
        fm.step(_key_event(RIGHT_KEY))  # expand alpha
        fm.step(_key_event(DOWN_KEY))  # selects (and previews) "nested"
        assert fm.selected_file is not None and fm.selected_file.name == "nested"
        assert "1 item" in fm.app.screen()
        fm.enable_fs_watch(interval=None)

        (tmp_path / "alpha" / "nested" / "new_from_outside.txt").write_text("hi")

        assert fm.fs_watch_if_changed() is True
        assert "new_from_outside.txt" in fm.app.screen()
        assert "2 items" in fm.app.screen()
    finally:
        fm.disable_fs_watch()


def test_an_external_add_inside_an_open_column_shows_up_on_a_poll(tmp_path):
    """Columns view (#50): the active cursor's own column (column 0)
    notices nothing here -- the edit is two columns deep, inside
    `alpha/inner`'s own column, not `alpha`'s -- so this only passes
    through `_visible_watch_targets`'s own `columns._column_folders`
    branch."""
    (tmp_path / "alpha").mkdir()
    (tmp_path / "alpha" / "inner").mkdir()
    (tmp_path / "alpha" / "inner" / "f.txt").write_text("x")
    fm = FileManager(tmp_path, width=140, height=30, sections=[])
    try:
        fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})
        fm.step({"List": ["fm:col:0", {"SelectionChanged": {"idx": 0}}]})  # select alpha
        fm.step({"List": ["fm:col:1", {"SelectionChanged": {"idx": 0}}]})  # select inner
        assert fm.selected_file is not None and fm.selected_file.name == "inner"
        fm.enable_fs_watch(interval=None)

        (tmp_path / "alpha" / "inner" / "new_from_outside.txt").write_text("hi")

        assert fm.fs_watch_if_changed() is True
        assert "new_from_outside.txt" in fm.app.screen()
    finally:
        fm.disable_fs_watch()


def test_an_edit_to_an_expanded_level_keeps_a_nested_expanded_level_open(tmp_path):
    """Regression (#93 review): `alpha` and `alpha/nested` are both
    expanded, then an external edit lands directly inside `alpha` (not
    `nested`) -- exactly the `_reload_node` call that replaces every one
    of `alpha`'s own children with brand-new, `expanded=False` `Node`s.
    Without carrying `nested`'s own `expanded`/`children` across that
    reload, `alpha/nested` would silently collapse even though nothing
    ever touched it directly."""
    (tmp_path / "alpha").mkdir()
    (tmp_path / "alpha" / "nested").mkdir()
    (tmp_path / "alpha" / "nested" / "deep.txt").write_text("deep")
    fm = FileManager(tmp_path, width=140, height=30, sections=[])
    try:
        fm.step(_key_event(DOWN_KEY))  # selects "alpha" (the only entry)
        fm.step(_key_event(RIGHT_KEY))  # expand alpha
        fm.step(_key_event(DOWN_KEY))  # selects "nested"
        fm.step(_key_event(RIGHT_KEY))  # expand nested
        assert "deep.txt" in fm.app.screen()
        fm.enable_fs_watch(interval=None)

        (tmp_path / "alpha" / "sibling.txt").write_text("hi")  # edits alpha itself

        assert fm.fs_watch_if_changed() is True
        screen = fm.app.screen()
        assert "sibling.txt" in screen
        assert "deep.txt" in screen, "the nested outline level silently collapsed on reload"

        alpha = next(c for c in fm.cursor.children if c.name == "alpha")
        nested = next(c for c in alpha.children if c.name == "nested")
        assert nested.expanded is True
    finally:
        fm.disable_fs_watch()


def test_edits_to_an_expanded_level_and_its_nested_level_in_one_poll_both_show_up(tmp_path):
    """`alpha` and `alpha/nested` both expanded, both edited before a
    single poll: the nested level's own new file must still show, and
    stay shown on a later poll with nothing new on disk."""
    (tmp_path / "alpha").mkdir()
    (tmp_path / "alpha" / "nested").mkdir()
    (tmp_path / "alpha" / "nested" / "deep.txt").write_text("deep")
    fm = FileManager(tmp_path, width=140, height=30, sections=[])
    try:
        fm.step(_key_event(DOWN_KEY))  # selects "alpha"
        fm.step(_key_event(RIGHT_KEY))  # expand alpha
        fm.step(_key_event(DOWN_KEY))  # selects "nested"
        fm.step(_key_event(RIGHT_KEY))  # expand nested
        assert "deep.txt" in fm.app.screen()
        fm.enable_fs_watch(interval=None)

        (tmp_path / "alpha" / "sibling.txt").write_text("hi")
        (tmp_path / "alpha" / "nested" / "nested_new.txt").write_text("hi")

        assert fm.fs_watch_if_changed() is True
        screen = fm.app.screen()
        assert "sibling.txt" in screen
        assert "nested_new.txt" in screen, "nested level left stale by the ancestor's reload"
        assert "deep.txt" in screen

        alpha = next(c for c in fm.cursor.children if c.name == "alpha")
        nested = next(c for c in alpha.children if c.name == "nested")
        assert nested.expanded is True
        assert {c.name for c in nested.children} == {"deep.txt", "nested_new.txt"}
        fm.fs_watch_if_changed()
        assert "nested_new.txt" in fm.app.screen()
    finally:
        fm.disable_fs_watch()


def test_edits_to_two_open_columns_in_one_poll_both_show_up(tmp_path):
    """Columns view: `alpha`'s and `alpha/inner`'s own columns both
    change before one poll; the deeper column must show its new file."""
    (tmp_path / "alpha").mkdir()
    (tmp_path / "alpha" / "inner").mkdir()
    (tmp_path / "alpha" / "inner" / "f.txt").write_text("x")
    fm = FileManager(tmp_path, width=160, height=30, sections=[])
    try:
        fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})
        fm.step({"List": ["fm:col:0", {"SelectionChanged": {"idx": 0}}]})  # select alpha
        fm.step({"List": ["fm:col:1", {"SelectionChanged": {"idx": 0}}]})  # select inner
        assert fm.selected_file is not None and fm.selected_file.name == "inner"
        fm.enable_fs_watch(interval=None)

        (tmp_path / "alpha" / "sibling.txt").write_text("hi")
        (tmp_path / "alpha" / "inner" / "inner_new.txt").write_text("hi")

        assert fm.fs_watch_if_changed() is True
        screen = fm.app.screen()
        assert "sibling.txt" in screen
        assert "inner_new.txt" in screen, "deeper column left stale by the ancestor's reload"
        alpha = next(c for c in fm.cursor.children if c.name == "alpha")
        inner = next(c for c in alpha.children if c.name == "inner")
        assert {c.name for c in inner.children} == {"f.txt", "inner_new.txt"}
    finally:
        fm.disable_fs_watch()


def test_an_edit_that_reloads_a_selected_rows_folder_rebinds_the_selection(tmp_path):
    """Regression (#93 review): in columns view, the column chain reads
    `fm.selected_file`'s own `parent` pointers (`views/columns.py`'s
    `_column_chain`). An external edit to the *parent* column's own
    folder (not the selected row's own folder) replaces every one of its
    children with fresh `Node`s (`_reload_node`) -- `selected_file` must
    follow onto the new object with the same path, not keep pointing at
    the orphaned old one that `alpha.children` no longer holds."""
    (tmp_path / "alpha").mkdir()
    (tmp_path / "alpha" / "inner").mkdir()
    (tmp_path / "alpha" / "inner" / "f.txt").write_text("x")
    fm = FileManager(tmp_path, width=140, height=30, sections=[])
    try:
        fm.step({"MenuActivated": MENU_VIEW_COLUMNS_ID})
        fm.step({"List": ["fm:col:0", {"SelectionChanged": {"idx": 0}}]})  # select alpha
        fm.step({"List": ["fm:col:1", {"SelectionChanged": {"idx": 0}}]})  # select inner
        old_inner = fm.selected_file
        assert old_inner is not None and old_inner.name == "inner"
        fm.enable_fs_watch(interval=None)

        (tmp_path / "alpha" / "sibling.txt").write_text("hi")  # edits alpha, not "inner"

        assert fm.fs_watch_if_changed() is True
        alpha = next(c for c in fm.cursor.children if c.name == "alpha")
        assert fm.selected_file is not old_inner, "selection still points at the orphaned Node"
        assert fm.selected_file is not None and fm.selected_file.name == "inner"
        assert any(c is fm.selected_file for c in alpha.children)
        assert fm.selected_files == [fm.selected_file]
    finally:
        fm.disable_fs_watch()


def test_visible_folder_watch_caps_its_watched_set_and_drops_the_oldest(tmp_path):
    """`_VisibleFolderWatch` (#93) never grows past `maxsize`: once a
    folder beyond that cap gets touched, the least-recently-touched one
    (never the one just added) is the one dropped."""
    watch = _VisibleFolderWatch(maxsize=2)
    first, second, third = tmp_path / "a", tmp_path / "b", tmp_path / "c"
    for folder in (first, second, third):
        folder.mkdir()

    watch.snapshot(first)
    watch.snapshot(second)
    assert set(watch._signatures) == {first, second}

    watch.snapshot(third)  # over the cap -- "first" is the oldest, untouched since

    assert set(watch._signatures) == {second, third}
