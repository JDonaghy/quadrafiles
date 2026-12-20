"""#99 black-box coverage: the context menu's "Open With" submenu --
`list_handlers` (quadraui#3554)'s own default-first handler list, picking
one calling `open_with` with that selection, and this app's own `--tui`
extra: a non-empty `$EDITOR` gets a trailing entry of its own (#92's TUI
degradation story) since a headless/SSH session usually has no desktop
handlers to list at all. `choose_handler`'s own "Other…" picker has no
coverage here -- it landed as a *blocking* `QuiApp`-only call with no
`QuiAppActions` deferred counterpart, so this app's own handler can't
reach it yet (`overlays.open_with_menu_items`'s own doc)."""

import quadraui
from conftest import pointer

from quadrafiles import FileManager


def _open_root_tab(fm: FileManager) -> None:
    from quadrafiles.app import ENTER_KEY, _key_event

    fm.step(_key_event(ENTER_KEY))


_HANDLERS = [
    {"id": "org.gnome.TextEditor.desktop", "name": "Text Editor", "is_default": True},
    {"id": "org.videolan.VLC.desktop", "name": "VLC", "is_default": False},
]


def test_open_with_lists_handlers_default_first(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.list_handlers = lambda path: list(_HANDLERS)
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")

    screen = fm.app.screen()
    assert "Open With" in screen
    assert screen.index("Open") < screen.index("Open With")


def test_choosing_a_listed_handler_calls_open_with(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.list_handlers = lambda path: list(_HANDLERS)
    calls = []
    fm.actions.open_with = lambda path, handler_id: calls.append((path, handler_id))
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")
    fm.step({"ContextMenuItemActivated": "open_with:org.videolan.VLC.desktop"})

    assert calls == [(str(sample_tree / "readme.txt"), "org.videolan.VLC.desktop")]


def test_default_handler_is_checked_in_the_submenu(sample_tree):
    from quadrafiles.fs import Node
    from quadrafiles.views.overlays import open_with_menu_items

    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    fm.actions.list_handlers = lambda path: list(_HANDLERS)
    node = Node(name="readme.txt", path=sample_tree / "readme.txt", is_dir=False)

    items = open_with_menu_items(fm, node)

    assert [item["id"] for item in items] == [
        "open_with:org.gnome.TextEditor.desktop",
        "open_with:org.videolan.VLC.desktop",
    ]
    assert items[0]["checked"] is True
    assert items[1]["checked"] is False


def test_no_handlers_available_omits_the_submenu_entirely(sample_tree, h):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.list_handlers = lambda path: []
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")

    assert "Open With" not in fm.app.screen()


def test_unsupported_backend_falls_back_to_no_os_handlers(sample_tree, h):
    # `list_handlers` raises `QuadrauiError` on a build/host with no
    # `xdg-mime`/`gio` tooling to shell out to -- `_list_open_with_handlers`
    # must swallow that the same way `ops._run_in_terminal`'s own
    # `QuadrauiError` catches do, not let it crash the context-menu build.
    # Forced deterministically (rather than relying on a host that happens
    # to lack the tooling -- see `test_icons.py`'s own
    # `_backend_icon_service_falls_back...` for the same pattern).
    def _raise(path: str) -> list[dict]:
        raise quadraui.QuadrauiError("no xdg-mime/gio on this build")

    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.list_handlers = _raise
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")

    assert "Open With" not in fm.app.screen()


def test_tui_session_appends_editor_entry_after_the_real_handlers(sample_tree, h, monkeypatch):
    from quadrafiles.fs import Node
    from quadrafiles.views.overlays import open_with_menu_items

    monkeypatch.setenv("EDITOR", "myeditor")
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.list_handlers = lambda path: list(_HANDLERS)
    fm._gui_session = False  # cli.py's own --tui branch sets this
    _open_root_tab(fm)

    # The top-level "Open With" entry itself paints without expanding the
    # submenu -- its own entries (the individual handlers, `$EDITOR`) are
    # a nested submenu the engine only paints once hovered/expanded, same
    # as `test_color_tags.py`'s own "Tags" submenu coverage never asserts
    # on an individual color's own label straight off `screen()` either.
    pointer(ui, "readme.txt", button="Right")
    assert "Open With" in fm.app.screen()

    node = Node(name="readme.txt", path=sample_tree / "readme.txt", is_dir=False)
    items = open_with_menu_items(fm, node)
    assert [item["id"] for item in items] == [
        "open_with:org.gnome.TextEditor.desktop",
        "open_with:org.videolan.VLC.desktop",
        "open_with:$EDITOR",
    ]
    assert items[-1]["label"]["spans"][0]["text"] == "myeditor"


def test_tui_session_with_no_os_handlers_lists_only_the_editor(sample_tree, h, monkeypatch):
    from quadrafiles.fs import Node
    from quadrafiles.views.overlays import open_with_menu_items

    monkeypatch.setenv("EDITOR", "myeditor")
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.list_handlers = lambda path: []
    fm._gui_session = False  # cli.py's own --tui branch sets this
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")
    assert "Open With" in fm.app.screen()

    node = Node(name="readme.txt", path=sample_tree / "readme.txt", is_dir=False)
    items = open_with_menu_items(fm, node)
    assert [item["id"] for item in items] == ["open_with:$EDITOR"]


def test_choosing_the_editor_entry_opens_in_editor_not_open_with(sample_tree, h, monkeypatch):
    monkeypatch.setenv("EDITOR", "myeditor")
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.list_handlers = lambda path: []
    terminal_calls = []
    fm.actions.run_in_terminal = terminal_calls.append
    open_with_calls = []
    fm.actions.open_with = lambda path, handler_id: open_with_calls.append((path, handler_id))
    fm._gui_session = False  # cli.py's own --tui branch sets this
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")
    fm.step({"ContextMenuItemActivated": "open_with:$EDITOR"})

    assert terminal_calls == [["myeditor", str(sample_tree / "readme.txt")]]
    assert open_with_calls == []


def test_folder_rows_get_no_open_with_submenu(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    fm.actions.list_handlers = lambda path: list(_HANDLERS)
    _open_root_tab(fm)

    pointer(ui, "alpha", button="Right")

    assert "Open With" not in fm.app.screen()
