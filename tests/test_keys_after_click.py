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
a `Tree`/`DataTable` out of that per-instance, so a single-letter shortcut
like `q` (`test_q_quits_from_a_fresh_unclicked_session`'s baseline) is
unreachable while the sidebar (or the details grid) has real engine focus;
`Menu`/`Shift+F10`-style chords and named keys are unaffected, see
`ACCELERATORS`'s own doc on why a bare letter was never promoted to one of
those instead."""

import pytest

from conftest import click as _click
from quadrafiles import FileManager
from quadrafiles.app import _Quit, _wrap_quit

NO_MODS = {"shift": False, "ctrl": False, "alt": False, "cmd": False}


def _press(fm: FileManager, key: dict) -> None:
    fm.app.push_event({"KeyPressed": {"key": key, "modifiers": NO_MODS, "repeat": False}})
    fm.app.step()


def _click_sidebar_row(fm: FileManager, label: str) -> None:
    """Click the sidebar row labelled `label`, located on the painted screen."""
    for y, line in enumerate(fm.app.screen().splitlines()):
        x = line.find(label)
        if 0 <= x < 30:  # the sidebar is the leftmost pane
            _click(fm, float(x + 1), float(y))
            return
    raise AssertionError(f"no sidebar row {label!r} on screen:\n{fm.app.screen()}")


def test_q_quits_from_a_fresh_unclicked_session(sidebar_fm):
    """The baseline: `q` is a plain, Python-dispatched `KeyPressed` nothing
    has engine focus to swallow yet, so `_wrap_quit`'s own handler sees it
    and raises straight away."""
    fm = sidebar_fm
    _wrap_quit(fm)

    with pytest.raises(_Quit):
        _press(fm, {"Char": "q"})


def test_q_is_swallowed_by_the_trees_own_typeahead_after_a_click_focuses_it(sidebar_fm):
    """Documents today's real limit (module doc) rather than silently
    passing because the assertion is too loose: `q` quits from a fresh
    session (`test_q_quits_from_a_fresh_unclicked_session`), but once a
    real click gives the sidebar tree engine focus, its own type-to-jump
    claims the key first and this app's registered handler never runs at
    all, so `_Quit` never raises."""
    fm = sidebar_fm
    _wrap_quit(fm)
    _click_sidebar_row(fm, "Alpha")
    assert fm.cursor.name == "alpha"

    _press(fm, {"Char": "q"})  # swallowed -- does not raise `_Quit`


def test_navigation_keys_reach_the_app_after_a_sidebar_click(sidebar_fm):
    fm = sidebar_fm
    _click_sidebar_row(fm, "Alpha")
    assert fm.table_focus is False

    _press(fm, {"Named": "Up"})  # previous place: Root

    assert fm.cursor.path == fm.sections[0].places[0].path
    _press(fm, {"Named": "Enter"})  # hands key focus to the list
    assert fm.table_focus is True
