"""Black-box coverage for Cut/Move: the in-app clipboard's own Cut mode
(`Model.clipboard_cut`, `ops._OpsMixin._cut`/`_cut_many`/`_move_one`), and
the dimmed-row rendering a pending Cut puts on `views.details`'s own
`cut_paths` until it's pasted -- plus (#191) the real OS clipboard's own
file-list mirror on Copy/Paste and Copy as Pathname's plain-text write,
both through `QuiAppActions`. Driven headlessly through `FileManager.step`,
same as the rest of this suite -- see `conftest.py`'s module doc.

The installed `quadraui` build's own headless/TUI backend always raises
`Unsupported` out of `clipboard_write_file_list` (no native file-list
clipboard channel exists on any backend yet -- `ops._OpsMixin._write_os_
clipboard_file_list`'s own doc) and always returns `None`, never raises,
out of `clipboard_read_file_list` (no channel to read either). The tests
below that need a *populated* OS clipboard to assert the read-first
behavior therefore monkeypatch `clipboard_read_file_list` on `type(fm.
actions)` directly -- the same "patch the native class, not the instance"
convention `tests/test_cli.py`'s own `monkeypatch.setattr(quadraui.QuiApp,
"run_native", ...)` already uses, since the real binding has no per-
instance `__dict__` to patch into."""

from conftest import find_row as _find_row
from conftest import settle_tasks

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event

ESCAPE_KEY = {"Named": "Escape"}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _select(ui, name: str) -> None:
    ui.find(role="tree_table_controller").row(name).click()


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers (same shape `test_file_ops.py`'s own
    `_accel` helper builds)."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _names(fm: FileManager) -> list[str]:
    return sorted(c.name for c in (fm.open[fm.active_tab].children or []))


# --- Cut / Paste (Move) -----------------------------------------------------


def test_cut_then_paste_moves_the_file_between_folders(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:cut_cmd"))
    assert fm.model.clipboard_cut is True

    fm._navigate(fm._node_for(sample_tree / "alpha"))
    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)

    assert not (sample_tree / "readme.txt").exists(), "Cut must remove the original"
    assert (sample_tree / "alpha" / "readme.txt").read_text() == "hello"
    assert fm.model.clipboard_cut is False
    assert fm._clipboard == [], "a landed Cut empties the clipboard"


def test_cut_row_paints_dimmed_before_the_paste(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:cut_cmd"))

    cut_x, cut_y = _find_row(fm, "readme.txt")
    plain_x, plain_y = _find_row(fm, "beta")
    cut_fg, _bg = fm.app.qui.cell_colors(int(cut_x), int(cut_y))
    plain_fg, _bg = fm.app.qui.cell_colors(int(plain_x), int(plain_y))
    assert cut_fg != plain_fg, "a pending Cut's own row should paint dimmer than an ordinary one"


def test_cut_many_moves_every_selected_item(sample_tree, h):
    (sample_tree / "one.txt").write_text("1")
    (sample_tree / "two.txt").write_text("2")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    fm._cut_many([fm._node_for(sample_tree / "one.txt"), fm._node_for(sample_tree / "two.txt")])

    fm._navigate(fm._node_for(sample_tree / "alpha"))
    fm._paste()
    settle_tasks(fm)

    assert not (sample_tree / "one.txt").exists()
    assert not (sample_tree / "two.txt").exists()
    assert (sample_tree / "alpha" / "one.txt").read_text() == "1"
    assert (sample_tree / "alpha" / "two.txt").read_text() == "2"


def test_a_copy_after_a_cut_clears_the_cut_flag(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:cut_cmd"))
    assert fm.model.clipboard_cut is True

    fm.step(_accel("fm:accel:copy_cmd"))
    assert fm.model.clipboard_cut is False

    fm._navigate(fm._node_for(sample_tree / "alpha"))
    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)

    assert (sample_tree / "readme.txt").exists(), "a Copy, not a Cut, landed last -- the original stays put"
    assert (sample_tree / "alpha" / "readme.txt").exists()


def test_cut_with_nothing_selected_reports_a_message_and_does_not_raise(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:cut_cmd"))

    assert "select something" in fm.message
    assert fm.model.clipboard_cut is False


def test_escape_clears_a_pending_cut(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")
    fm.step(_accel("fm:accel:cut_cmd"))
    assert fm.model.clipboard_cut is True

    fm.step(_key_event(ESCAPE_KEY))

    assert fm.model.clipboard_cut is False
    assert fm._clipboard == []
    assert (sample_tree / "readme.txt").exists(), "Escape clears the cut, it doesn't paste it"


def test_clear_cut_drops_the_pending_cut_without_pasting(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")
    fm.step(_accel("fm:accel:cut_cmd"))

    fm._clear_cut()

    assert fm.model.clipboard_cut is False
    assert fm._clipboard == []
    assert (sample_tree / "readme.txt").exists()


# --- OS clipboard interop (#191) ---------------------------------------------


def test_copy_mirrors_the_selection_onto_the_os_clipboard_as_a_file_list(sample_tree, h, monkeypatch):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")
    written: list[list[str]] = []
    monkeypatch.setattr(
        type(fm.actions), "clipboard_write_file_list", lambda self, paths: written.append(paths), raising=False
    )

    fm.step(_accel("fm:accel:copy_cmd"))

    assert written == [[str(sample_tree / "readme.txt")]]


def test_cut_does_not_mirror_onto_the_os_clipboard(sample_tree, h, monkeypatch):
    """Only Copy writes through -- this build's `clipboard_write_file_list`
    has no "effect" argument to mark a pending move, so Cut stays purely
    in-app (`ops._OpsMixin._write_os_clipboard_file_list`'s own doc)."""
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")
    written: list[list[str]] = []
    monkeypatch.setattr(
        type(fm.actions), "clipboard_write_file_list", lambda self, paths: written.append(paths), raising=False
    )

    fm.step(_accel("fm:accel:cut_cmd"))

    assert written == []


def test_copy_does_not_crash_when_the_os_clipboard_write_is_unsupported(sample_tree, h):
    """The real headless backend always raises `Unsupported` out of
    `clipboard_write_file_list` (module doc above) -- Copy must still
    land in the in-app clipboard, unaffected, with nothing in `fm.message`
    to say the OS-clipboard half failed (it's a silent best-effort extra,
    not the whole action)."""
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    fm.step(_accel("fm:accel:copy_cmd"))

    assert [n.name for n in fm._clipboard] == ["readme.txt"]
    assert fm.message == "copied readme.txt"


def test_paste_prefers_a_file_list_copied_in_a_native_file_manager_window(sample_tree, h, monkeypatch):
    """A file copied in a real Finder/Explorer window (never typed into
    this app at all, so `fm._clipboard` is empty) still pastes in here --
    `ops._OpsMixin._os_clipboard_nodes` takes priority over the in-app
    buffer whenever there's no pending Cut (`_paste`'s own doc)."""
    (sample_tree / "from_os.txt").write_text("from the OS clipboard")
    fm = FileManager(sample_tree)
    h(fm)
    _open_root_tab(fm)
    fm._navigate(fm._node_for(sample_tree / "alpha"))
    monkeypatch.setattr(
        type(fm.actions),
        "clipboard_read_file_list",
        lambda self: [str(sample_tree / "from_os.txt")],
        raising=False,
    )

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)

    assert (sample_tree / "from_os.txt").exists(), "a Copy, pastes a copy, never removes the OS-side original"
    assert (sample_tree / "alpha" / "from_os.txt").read_text() == "from the OS clipboard"


def test_paste_falls_back_to_the_in_app_buffer_when_the_os_clipboard_is_empty(sample_tree, h):
    """The ordinary case every other test in this file already exercises:
    the real headless backend's own `clipboard_read_file_list` returns
    `None` (module doc above), so `_paste` falls straight back to `fm.
    _clipboard` -- this just pins down that the fallback is reached, not
    only the in-app clipboard's own copy/move mechanics."""
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")
    fm.step(_accel("fm:accel:copy_cmd"))
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)

    assert (sample_tree / "alpha" / "readme.txt").read_text() == "hello"


def test_a_pending_cut_always_wins_over_the_os_clipboard(sample_tree, h, monkeypatch):
    """A pending Cut is purely in-app state (its own dimmed row, no OS-
    clipboard mirror at all -- `test_cut_does_not_mirror_onto_the_os_
    clipboard` above) -- `_paste`'s own doc on why it always outranks
    whatever the real OS clipboard happens to be holding."""
    (sample_tree / "cut_me.txt").write_text("cut")
    (sample_tree / "from_os.txt").write_text("os")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "cut_me.txt")
    fm.step(_accel("fm:accel:cut_cmd"))
    monkeypatch.setattr(
        type(fm.actions),
        "clipboard_read_file_list",
        lambda self: [str(sample_tree / "from_os.txt")],
        raising=False,
    )

    fm._navigate(fm._node_for(sample_tree / "alpha"))
    fm.step(_accel("fm:accel:paste_cmd"))
    settle_tasks(fm)

    assert not (sample_tree / "cut_me.txt").exists(), "the pending Cut moved, not the OS clipboard's own file"
    assert (sample_tree / "alpha" / "cut_me.txt").exists()
    assert (sample_tree / "from_os.txt").exists(), "never touched -- it lost to the pending Cut"


def test_copy_as_pathname_writes_the_absolute_path_as_plain_text(sample_tree, h, monkeypatch):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")
    written: list[str] = []
    monkeypatch.setattr(
        type(fm.actions), "clipboard_write_text", lambda self, text: written.append(text), raising=False
    )

    fm.step(_accel("fm:accel:copy_as_pathname_mac"))

    assert written == [str(sample_tree / "readme.txt")]
    assert "readme.txt" in fm.message
    assert fm._clipboard == [], "Copy as Pathname never touches the in-app Copy/Paste buffer"


def test_copy_as_pathname_many_joins_every_path_with_a_newline(sample_tree, h, monkeypatch):
    (sample_tree / "one.txt").write_text("1")
    (sample_tree / "two.txt").write_text("2")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    written: list[str] = []
    monkeypatch.setattr(
        type(fm.actions), "clipboard_write_text", lambda self, text: written.append(text), raising=False
    )

    fm._copy_as_pathname_many([fm._node_for(sample_tree / "one.txt"), fm._node_for(sample_tree / "two.txt")])

    assert written == [f"{sample_tree / 'one.txt'}\n{sample_tree / 'two.txt'}"]
    assert "2 paths" in fm.message


def test_copy_as_pathname_with_nothing_selected_reports_a_message_and_does_not_raise(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step(_accel("fm:accel:copy_as_pathname_mac"))

    assert "select something" in fm.message


def test_copy_as_pathname_reports_a_message_when_the_os_clipboard_is_unsupported(sample_tree, h, monkeypatch):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _select(ui, "readme.txt")

    def _raise(self, text):
        from quadraui import InternalError

        raise InternalError("clipboard_write_text: Unsupported")

    monkeypatch.setattr(type(fm.actions), "clipboard_write_text", _raise, raising=False)

    fm.step(_accel("fm:accel:copy_as_pathname_mac"))

    assert "clipboard" in fm.message
