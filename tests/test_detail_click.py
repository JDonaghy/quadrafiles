"""F2 black-box tests: a single click on a details-table row selects it and
loads the preview, never the OS's default app for it -- only a double-click,
Enter once the table has *keyboard* focus, or the context menu's Open does
that (`o` used to be a bare-letter alias for Enter; #70 removed it, along
with every other plain-letter command, so a keyboard-only session's own
type-to-select is never shadowed). A real click gives the `DataTable`
widget engine focus too, and once it has that, Enter still opens (the
engine rewrites it into its own `RowActivated`) -- the installed quadraui
build's `DataTable` claims every unmodified printable key itself first,
for its own Finder-style type-to-jump, which is exactly the behaviour a
bare `o` used to compete with. On a folder row, a single click selects it
the same way; only a double-click drills in (mirrors the details pane in
Finder/Explorer).

Driven with real synthesized clicks at painted coordinates, not hand-built
`DataTable` events -- the whole point here is the real click/double-click
distinction the installed quadraui build now reports (see `conftest.py`'s
`click`/`double_click` doc)."""

from conftest import click as _click
from conftest import double_click as _double_click
from conftest import find_row as _find_row
from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def test_single_click_on_a_file_row_selects_and_previews_without_opening(sample_tree):
    (sample_tree / "readme.txt").write_text("zzqMARKERzz")
    fm = FileManager(sample_tree, width=120, height=30)
    _open_root_tab(fm)
    fm._toggle_preview()  # hidden by default; this test is specifically about its content

    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)

    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"
    assert "zzqMARKERzz" in fm.app.screen(), f"preview missing content:\n{fm.app.screen()}"
    assert fm.actions.opened == [], "a single click must never queue an OS open"


def test_double_click_on_a_file_row_opens_it_with_the_os(sample_tree):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree, width=120, height=30)
    _open_root_tab(fm)

    x, y = _find_row(fm, "readme.txt")
    _double_click(fm, x, y)

    assert fm.actions.opened == [str(sample_tree / "readme.txt")]


def test_enter_opens_the_row_a_click_just_focused_and_selected(sample_tree):
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree, width=120, height=30)
    _open_root_tab(fm)

    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)  # select -- and give the table real focus
    assert fm.actions.opened == []

    fm.step(_key_event(ENTER_KEY))

    assert fm.actions.opened == [str(sample_tree / "readme.txt")]


def test_single_click_on_a_folder_row_selects_without_drilling_in(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    _open_root_tab(fm)

    x, y = _find_row(fm, "alpha/")
    _click(fm, x, y)

    assert len(fm.open) == 1 and fm.open[0].name != "alpha", "a single click must not drill in"
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"


def test_double_click_on_a_folder_row_drills_in(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    _open_root_tab(fm)

    x, y = _find_row(fm, "alpha/")
    _double_click(fm, x, y)

    assert fm.open[fm.active_tab].name == "alpha"


def test_bare_o_no_longer_opens_the_cursor_row(sample_tree):
    """#70: `o` was a plain, Python-dispatched alias for Enter -- one of the
    bare letters removed so a keyboard-only session's type-to-select (the
    installed quadraui build's own `DataTable`/`Tree` type-to-jump) is
    never shadowed by this app's own commands. Enter still opens
    (`test_enter_opens_the_row_a_click_just_focused_and_selected` covers
    the real-engine-focus path; `_on_key`'s own "Enter" branch covers this
    app-level-focus one) -- only `o` is gone."""
    (sample_tree / "readme.txt").write_text("hello")
    fm = FileManager(sample_tree, width=120, height=30)
    _open_root_tab(fm)

    # Down, three times: alpha/, beta/, readme.txt -- alphabetical order,
    # no real click involved, so the table never gets engine focus here.
    for _ in range(3):
        fm.step(_key_event({"Named": "Down"}))
    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"

    fm.step(_key_event({"Char": "o"}))
    assert fm.actions.opened == [], "a bare 'o' must not have opened anything"
