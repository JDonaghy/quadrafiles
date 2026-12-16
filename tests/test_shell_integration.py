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
run it."""

from conftest import activate_child as _activate_child

from quadrafiles import FileManager, cli
from quadrafiles.app import ENTER_KEY, _key_event


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- same shape `test_
    navigation.py`'s own `_accel` helper builds."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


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


def test_open_in_terminal_runs_a_subshell_through_run_in_terminal(sample_tree, monkeypatch):
    monkeypatch.setenv("SHELL", "/bin/zsh")
    calls = []
    fm = FileManager(sample_tree)
    fm.actions.run_in_terminal = calls.append
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:open_in_terminal"))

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

    fm.step(_accel("fm:accel:open_in_terminal"))

    assert len(calls) == 1
    argv, kwargs = calls[0]
    assert kwargs["cwd"] == str(sample_tree)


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
