"""Black-box coverage for #92's shell integration: Open in Editor hands
`$EDITOR`/`$PAGER` the selected file through `QuiAppActions.
run_in_terminal`, Open in Terminal does the same for a subshell in a TUI
session (or spawns the desktop's own terminal app on a native/GUI one,
`FileManager._gui_session`), and `--choosedir FILE` writes the folder the
app quit from.

`run_in_terminal` is a terminal-suspend primitive the real TUI backend
implements, but the installed `quadraui`'s headless testing backend still
raises `QuadrauiError` for (`ops.py`'s own module comment) -- same as a
real native/GUI session would, per 0.19.0's own changelog entry ("TUI is
the one real implementation; every other backend keeps the Unsupported
default"). `test_open_in_editor_runs_editor_through_run_in_terminal` and
`test_open_in_terminal_runs_a_subshell_through_run_in_terminal` below
monkeypatch it straight onto the per-test `_NoDesktopActions` wrapper
(`conftest.py`) to exercise the call this app makes against a backend that
does support it. `test_open_in_editor_without_quadraui_support_shows_a_
message_not_a_crash` covers today's actual fallback, against the real
installed `quadraui`, whose headless backend has the method but can't
run it. `test_open_in_editor_does_not_refresh_until_the_terminal_refresh_
wake_is_delivered` and `test_open_in_terminal_does_not_refresh_until_the_
terminal_refresh_wake_is_delivered` cover the other half of that same
deferred timing: `run_in_terminal` only *queues* the real suspend-and-run,
so `_open_in_editor`/`_open_in_terminal` can't refresh the folder listing
right where they call it -- they post `ops.TERMINAL_REFRESH_WAKE` instead,
and only `FileManager._handle`'s own branch for it (delivered on the
*next* dispatch, the same "queue a disk effect, then force one more
dispatch" shape `_begin_replace`'s own `REPLACE_WAKE` already uses) is
what actually reloads the folder -- never a typed node's own callback, nor
anything inside the same dispatch that queued it, which is the whole
point: a real `run_tui()`/`run_native()` session dispatches every event
straight through this same fallback or a typed node's own callback, never
through `FileManager.step` (test/headless-only), so the refresh has to
land somewhere both paths actually reach.

The context menu's own "Open in Editor" item (`overlays.context_menu_
items`) runs `_open_in_editor` directly, file rows only -- a folder never
gets the item at all. `_open_selected_file` (Enter/double-click/the
context menu's own "Open") routes a text file to `_open_in_editor` instead
of `_open_with_os` whenever `FileManager._gui_session is False` (the real
`--tui` session's own default); anything else -- a binary file, or a
session that never set `_gui_session` to `False` at all (every other test
in this suite, `--dump`, `--native`) -- keeps going through `_open_with_os`,
unchanged."""

import os

import pytest

from conftest import activate_child as _activate_child
from conftest import pointer

from quadrafiles import FileManager, cli
from quadrafiles.app import ENTER_KEY, _key_event


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- same shape `test_
    navigation.py`'s own `_accel` helper builds."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _key_press(key: dict, *, ctrl: bool = False, alt: bool = False, shift: bool = False, cmd: bool = False) -> dict:
    """A real `KeyPressed` event with modifiers -- same shape `test_keys_
    after_click.py`'s own `_press` helper builds. Unlike `_accel` above,
    this goes through quadraui's own chord parser (the engine resolves it
    into the matching `Accelerator`, same as a real keyboard press would),
    so it is the one way this suite can actually catch a chord that
    registers but never fires against a real key -- `ctrl+alt+grave` used
    to register fine and still never matched a real backtick press, a gap
    `_accel`'s faked event can't see."""
    return {
        "KeyPressed": {
            "key": key,
            "modifiers": {"shift": shift, "ctrl": ctrl, "alt": alt, "cmd": cmd},
            "repeat": False,
        }
    }


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def test_open_in_editor_runs_editor_through_run_in_terminal(sample_tree, monkeypatch):
    monkeypatch.setenv("EDITOR", "myeditor --flag")
    calls = []
    fm = FileManager(sample_tree)
    fm.actions.run_in_terminal = calls.append
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")

    fm.step(_accel("fm:accel:open_in_editor"))

    assert calls == [["myeditor", "--flag", str(sample_tree / "readme.txt")]]
    assert "readme.txt" in fm.app.screen()  # kept rendering, no crash


def test_open_in_editor_does_not_refresh_until_the_terminal_refresh_wake_is_delivered(sample_tree, monkeypatch):
    """A real `run_in_terminal` call only queues the suspend-and-run; the
    stub below writes the file `$EDITOR` would have from *inside* the
    queued call itself, so it lands on disk during the same drain a real
    editor's exit would -- same moment, not simulated by wrapping `step`.
    `_open_in_editor` posts `ops.TERMINAL_REFRESH_WAKE` right after queuing
    (not a direct `self._refresh()` call), so the folder listing this app
    actually renders from must still be stale immediately after that one
    `fm.step()` call returns -- `_refresh()` reloads it from disk, and
    nothing in this app's own dispatch has called it yet. Only once a
    second dispatch delivers the posted wake (`fm.app.step()` with nothing
    new pushed, the same "pump the pending wake" call `test_file_tasks.
    py`'s own `REPLACE_WAKE` tests make) does `FileManager._handle`'s own
    branch for it actually reload -- the new file shows up on screen only
    then, proving the refresh happens after the real run, not inside the
    handler that queued it."""
    monkeypatch.setenv("EDITOR", "myeditor")
    written = sample_tree / "written-by-editor.txt"
    fm = FileManager(sample_tree)

    def run_editor_right_now(argv):
        written.write_text("saved by $EDITOR")  # the real backend's own drain would do this

    fm.actions.run_in_terminal = run_editor_right_now
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")

    fm.step(_accel("fm:accel:open_in_editor"))

    assert written.exists()  # the "editor" really did run already
    assert "written-by-" not in fm.app.screen()  # but the stale listing hasn't been reloaded yet

    fm.app.step()  # delivers the posted TERMINAL_REFRESH_WAKE, nothing new pushed

    assert "written-by-" in fm.app.screen()  # prefix: the scrollbar gutter can ellipsize the tail


def test_open_in_terminal_does_not_refresh_until_the_terminal_refresh_wake_is_delivered(sample_tree, monkeypatch):
    """Same timing as `_open_in_editor`'s own test above, for the subshell
    half (#92's `ctrl+alt+s`/`ctrl+alt+grave` chord): a real subshell could
    have created/deleted/renamed anything in the folder it ran in, so the
    stub below creates a file from inside the queued call, standing in for
    whatever the real subshell would have left behind."""
    monkeypatch.setenv("SHELL", "/bin/zsh")
    created = sample_tree / "made-by-shell.txt"
    fm = FileManager(sample_tree)

    def run_subshell_right_now(argv):
        created.write_text("made by the subshell")

    fm.actions.run_in_terminal = run_subshell_right_now
    _open_root_tab(fm)

    fm.step(_key_press({"Char": "s"}, ctrl=True, alt=True))

    assert created.exists()
    assert "made-by-shell.txt" not in fm.app.screen()

    fm.app.step()  # delivers the posted TERMINAL_REFRESH_WAKE

    assert "made-by-shell.txt" in fm.app.screen()


def test_open_in_editor_without_quadraui_support_shows_a_message_not_a_crash(sample_tree, monkeypatch):
    monkeypatch.setenv("EDITOR", "myeditor")
    fm = FileManager(sample_tree)  # real backend: has run_in_terminal, but raises QuadrauiError on it (headless)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")

    fm.step(_accel("fm:accel:open_in_editor"))

    assert "quadraui backend can't suspend the terminal" in fm.message
    assert fm.app.screen()  # still rendering, not crashed


def test_open_in_editor_needs_editor_or_pager_set(sample_tree, monkeypatch):
    monkeypatch.delenv("EDITOR", raising=False)
    monkeypatch.delenv("PAGER", raising=False)
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")

    fm.step(_accel("fm:accel:open_in_editor"))

    assert "EDITOR" in fm.message and "PAGER" in fm.message


def test_open_in_editor_disabled_with_nothing_selected(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:open_in_editor"))

    assert "select something" in fm.message


def test_open_in_editor_on_a_package_bundle_declines_instead_of_opening_the_folder(sample_tree, monkeypatch):
    """A macOS-style package (`MyApp.app`) reads `node.is_dir` as `False`
    (`fs._entry_is_dir`'s own carve-out) but `node.path.is_dir()` is still
    `True` -- `_open_in_editor` must check the latter, or it hands
    `$EDITOR`/`$PAGER` a directory the same way a plain folder would."""
    monkeypatch.setenv("EDITOR", "myeditor")
    bundle = sample_tree / "MyApp.app"
    (bundle / "Contents").mkdir(parents=True)
    calls = []
    fm = FileManager(sample_tree)
    fm.actions.run_in_terminal = calls.append
    _open_root_tab(fm)
    _activate_child(fm, "MyApp.app")

    fm.step(_accel("fm:accel:open_in_editor"))

    assert calls == []
    assert "folder" in fm.message


def test_open_in_terminal_runs_a_subshell_through_run_in_terminal(sample_tree, monkeypatch):
    """Presses the real `ctrl+alt+s` chord, not a faked `Accelerator`
    event -- `_key_press`'s own doc on why that's the one way this test
    can catch a registered chord that a real key press never actually
    matches."""
    monkeypatch.setenv("SHELL", "/bin/zsh")
    calls = []
    fm = FileManager(sample_tree)
    fm.actions.run_in_terminal = calls.append
    _open_root_tab(fm)

    fm.step(_key_press({"Char": "s"}, ctrl=True, alt=True))

    assert calls == [["/bin/zsh"]]


def test_open_in_terminal_on_native_spawns_the_os_terminal_app_instead(sample_tree, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "quadrafiles.ops.subprocess.Popen",
        lambda argv, **kwargs: calls.append((argv, kwargs)),
    )
    monkeypatch.setattr("quadrafiles.ops.shutil.which", lambda name: f"/usr/bin/{name}")
    fm = FileManager(sample_tree)
    fm._gui_session = True  # cli.py's own --native branch sets this
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:open_in_terminal_win_linux"))

    assert len(calls) == 1
    argv, kwargs = calls[0]
    assert kwargs["cwd"] == str(sample_tree)


def test_open_in_editor_in_context_menu_for_a_file(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")

    assert "Open in Editor" in ui.screen()


def test_open_in_editor_not_offered_in_context_menu_for_a_folder(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    pointer(ui, "alpha", button="Right")

    assert "Open in Editor" not in ui.screen()


def test_open_in_editor_context_menu_item_runs_the_editor(sample_tree, h, monkeypatch):
    monkeypatch.setenv("EDITOR", "myeditor")
    calls = []
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.run_in_terminal = calls.append
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")
    fm.step({"ContextMenuItemActivated": "open_in_editor"})

    assert calls == [["myeditor", str(sample_tree / "readme.txt")]]


def test_open_in_editor_on_a_folder_shows_a_message_not_a_pager_error(sample_tree, h, monkeypatch):
    monkeypatch.setenv("PAGER", "less")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    pointer(ui, "alpha")  # a plain left click: selects it, same as `_delete_candidate` reads

    fm.step(_accel("fm:accel:open_in_editor"))

    assert "folder" in fm.message
    assert "Open in Editor only opens files" in fm.message


def test_no_gui_session_open_on_a_text_file_uses_the_editor(sample_tree, h, monkeypatch):
    # `_open_selected_file`'s own no-GUI-session default, reached through
    # the context menu's "Open" item -- same dispatch path a real
    # `ContextMenuItemActivated` event takes (`_on_menu_item`'s `"open"`
    # branch).
    monkeypatch.setenv("EDITOR", "myeditor")
    calls = []
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.run_in_terminal = calls.append
    fm._gui_session = False  # cli.py's own --tui branch sets this
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")
    fm.step({"ContextMenuItemActivated": "open"})

    assert calls == [["myeditor", str(sample_tree / "readme.txt")]]
    assert fm.actions.opened == [], "a no-GUI session must not hand a text file to open_path"


def test_no_gui_session_open_on_a_text_file_via_row_activation_uses_the_editor(sample_tree, monkeypatch):
    # The default details-table view (`_list_leaf`'s own `on_activate`,
    # the row-activation path Enter/double-click take through
    # `TreeTableController/RowActivated`) must route through `_open_
    # selected_file` the same way the context menu's "Open" item does
    # above, not straight to `_open_with_os`.
    monkeypatch.setenv("EDITOR", "myeditor")
    calls = []
    fm = FileManager(sample_tree)
    fm.actions.run_in_terminal = calls.append
    fm._gui_session = False  # cli.py's own --tui branch sets this
    _open_root_tab(fm)

    _activate_child(fm, "readme.txt")

    assert calls == [["myeditor", str(sample_tree / "readme.txt")]]
    assert fm.actions.opened == [], "a no-GUI session must not hand a text file to open_path"


def test_no_gui_session_open_on_a_binary_file_still_uses_open_path(sample_tree, h):
    (sample_tree / "data.bin").write_bytes(b"\x00\x01binary\xff")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._gui_session = False  # cli.py's own --tui branch sets this
    _open_root_tab(fm)

    pointer(ui, "data.bin", button="Right")
    fm.step({"ContextMenuItemActivated": "open"})

    assert fm.actions.opened == [str(sample_tree / "data.bin")]


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="no named pipes on this platform (Windows)")
def test_no_gui_session_open_on_a_fifo_still_uses_open_path(sample_tree, h):
    """`_looks_like_text_file` must rule out a non-regular-file node (a
    named pipe here) before ever trying to read it -- opening a FIFO for
    read with no writer on the other end blocks forever, which would hang
    this UI-thread method rather than falling back to `_open_with_os`."""
    os.mkfifo(sample_tree / "a-pipe")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm._gui_session = False  # cli.py's own --tui branch sets this
    _open_root_tab(fm)

    pointer(ui, "a-pipe", button="Right")
    fm.step({"ContextMenuItemActivated": "open"})

    assert fm.actions.opened == [str(sample_tree / "a-pipe")]


def test_gui_session_unset_open_on_a_text_file_still_uses_open_path(sample_tree, h):
    # Every other test in this suite leaves `_gui_session` at its default
    # (`None`, set by `FileManager.__init__`) -- only `cli.py`'s own
    # `--tui` branch ever sets it to `False`, so a direct construction like
    # this one keeps today's `_open_with_os` default, unchanged.
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")
    fm.step({"ContextMenuItemActivated": "open"})

    assert fm.actions.opened == [str(sample_tree / "readme.txt")]


def test_choosedir_writes_the_last_folder_on_quit(sample_tree, tmp_path):
    out = tmp_path / "chosen-folder.txt"
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "alpha")

    # The real write happens in `cli.main`'s own `--tui`/`--native`
    # `finally` blocks, exercised directly here -- a real `run_tui()`
    # needs a real terminal this suite doesn't have.
    cli._write_choosedir(str(out), fm.cursor.path)

    assert out.read_text().strip() == str(fm.cursor.path)


def test_choosedir_none_is_a_no_op(sample_tree, tmp_path):
    missing = tmp_path / "never-written"
    cli._write_choosedir(None, sample_tree)
    assert not missing.exists()


def test_pop_value_flag_extracts_choosedir_and_leaves_the_rest():
    value, rest = cli._pop_value_flag(["--tui", "--choosedir", "/tmp/out", "/some/path"], "--choosedir")
    assert value == "/tmp/out"
    assert rest == ["--tui", "/some/path"]


def test_pop_value_flag_absent_returns_none_and_unchanged_argv():
    argv = ["--tui", "/some/path"]
    value, rest = cli._pop_value_flag(argv, "--choosedir")
    assert value is None
    assert rest == argv
