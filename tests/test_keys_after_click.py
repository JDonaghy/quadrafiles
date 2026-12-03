"""Keys keep working after a mouse click focuses the sidebar -- mostly. A
click gives the sidebar tree real engine focus, and from then on the
installed quadraui build resolves navigation keys (Up/Down/Enter) into its
own `Tree`-scoped events (`_on_sidebar_selection_changed`'s own doc), which
this app translates back into the same effects the plain-key path has. A
bare, unmodified printable character is different: `Tree`'s own
`Interactive::handle` (same story `DataTable`'s does for the details grid,
see `test_detail_click.py`'s module doc) claims it first for its own
type-to-jump, matching or not, and never emits anything this app's
registered handler ever sees -- not even as the tree-scoped `KeyPressed`
this module used to describe. There is currently no way for this app to opt
a `Tree`/`DataTable` out of that per-instance -- but Quit is no longer a
bare letter (`q` is unbound, #70): it is the chorded `Ctrl-Q`/`fm:accel:quit`
accelerator, matched by the engine ahead of any widget's own type-ahead (see
`test_ctrl_q_quits_even_after_a_sidebar_click_focuses_the_tree`), so it is
*not* swallowed the way a bare letter used to be."""

import pytest

from conftest import click as _click
from quadrafiles import FileManager
from quadrafiles.app import _Quit, _wrap_quit

NO_MODS = {"shift": False, "ctrl": False, "alt": False, "cmd": False}
CTRL_Q = {"shift": False, "ctrl": True, "alt": False, "cmd": False}


def _press(fm: FileManager, key: dict, modifiers: dict = NO_MODS) -> None:
    fm.app.push_event({"KeyPressed": {"key": key, "modifiers": modifiers, "repeat": False}})
    fm.app.step()


def _accel(fm: FileManager, accel_id: str) -> None:
    """A real `Accelerator` event for `accel_id`, same shape
    `test_navigation.py`'s own `_accel` helper builds."""
    fm.app.push_event({"Accelerator": [accel_id, NO_MODS]})
    fm.app.step()


def _click_sidebar_row(fm: FileManager, label: str) -> None:
    """Click the sidebar row labelled `label`, located on the painted screen."""
    for y, line in enumerate(fm.app.screen().splitlines()):
        x = line.find(label)
        if 0 <= x < 30:  # the sidebar is the leftmost pane
            _click(fm, float(x + 1), float(y))
            return
    raise AssertionError(f"no sidebar row {label!r} on screen:\n{fm.app.screen()}")


def test_ctrl_q_quits_from_a_fresh_unclicked_session(sidebar_fm):
    """The baseline: `Ctrl-Q` is a registered accelerator (`fm:accel:quit`,
    #70), matched by the engine before `_handle` ever sees a plain
    `KeyPressed`, so `_wrap_quit`'s own handler sees the resulting
    `_quit_requested` and raises straight away."""
    fm = sidebar_fm
    _wrap_quit(fm)

    with pytest.raises(_Quit):
        _press(fm, {"Char": "q"}, CTRL_Q)


def test_ctrl_q_quits_even_after_a_sidebar_click_focuses_the_tree(sidebar_fm):
    """Unlike the bare, unmodified letter this app used to quit on (`q`,
    removed by #70 -- a plain character the sidebar `Tree`'s own
    type-to-jump could swallow once a click gave it real engine focus, the
    module doc's own limit), a chorded accelerator is matched by the
    engine ahead of any widget's own key handling, so `Ctrl-Q` still quits
    here."""
    fm = sidebar_fm
    _wrap_quit(fm)
    _click_sidebar_row(fm, "Alpha")
    assert fm.cursor.name == "alpha"

    with pytest.raises(_Quit):
        _press(fm, {"Char": "q"}, CTRL_Q)


def test_navigation_keys_reach_the_app_after_a_sidebar_click(sidebar_fm):
    fm = sidebar_fm
    _click_sidebar_row(fm, "Alpha")
    assert fm.table_focus is False

    _press(fm, {"Named": "Up"})  # previous place: Root

    assert fm.cursor.path == fm.sections[0].places[0].path
    _press(fm, {"Named": "Enter"})  # hands key focus to the list
    assert fm.table_focus is True


def test_arrow_keys_land_on_the_new_tabs_grid_after_a_tab_switch(sidebar_fm):
    """`FileManager._focus_grid` reseeds real engine focus onto
    whichever grid `active_tab` points at now -- every site that changes
    it (`_new_tab` included) runs through the same `active_tab` setter --
    so a tab opened via Ctrl-T is immediately navigable by arrow keys,
    with no click needed to give its own `fm:grid:<tab>` real focus first,
    same as tab 0 gets from `FileManager.__init__`."""
    fm = sidebar_fm
    _press(fm, {"Named": "Down"})  # select alpha on tab 0
    assert fm.selected_file.name == "alpha"

    _accel(fm, "fm:accel:new_tab")  # opens alpha in a new tab, switches to it

    assert fm.active_tab == 1
    assert fm.cursor.name == "alpha"
    assert fm.selected_file is None, "a freshly opened tab starts with nothing selected"

    _press(fm, {"Named": "Down"})

    assert fm.selected_file is not None and fm.selected_file.name == "notes.txt", (
        "Down should have moved the new tab's own selection, not tab 0's"
    )
