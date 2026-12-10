"""#73 black-box coverage: Finder/Explorer type-to-select in the details
list -- typing a name's first letters jumps the selection to the first
match (case-insensitive, natural display order); a space continues an
in-progress buffer rather than ever opening Quick Look (`keymap.py`'s own
"not landed yet" list -- there is nothing for it to open).

The list view's own `TreeTableController` (#132/#175) has no native
typeahead of its own at all, unlike the flat `DataTable` the list view
used to be -- every printable key reaches `_handle`'s plain-`KeyPressed`
fallback and `FileManager._type_select`'s own Python buffer, for a small
folder exactly the same as a folder big enough to virtualize (#74). There
is no small/big distinction left to cover separately; every test below
exercises `_type_select` the same way.

One upstream gap this app's own code cannot close: a bare Space on a
*non-branch* (file) row is swallowed by the `TreeTableController` widget
itself -- no `ToggleExpand` wire event, no plain `KeyPressed` either, so
`_handle` never even sees it to hand to `_type_select`
(`BLOCKED_ON_UPSTREAM` on this issue). `test_space_continues_the_buffer_
and_never_opens_quick_look` below documents the resulting (degraded, not
crashing) behaviour: the space is dropped from the buffer rather than
continuing it."""

import time

from quadrafiles import FileManager
from quadrafiles.views.details import _DEFAULT_GRID_WINDOW_ROWS

_NAMES = ("alpha", "beta", "bravo", "big data", "charlie")


def _make_small_tree(tmp_path):
    """Just the five names (#73's own acceptance example) -- natural,
    case-insensitive Name order (the details table's default sort) is
    alpha, beta, big data, bravo, charlie: "big" sorts before "bravo"
    ('i' < 'r'). Plain files, not folders, so the "directories first"
    half of `_sort_key` never interferes with that order."""
    for name in _NAMES:
        (tmp_path / name).write_text("")
    return tmp_path


def _make_virtualized_tree(tmp_path):
    """The same five names, plus enough filler files sorting after all of
    them ("zzz_..." -- 'z' is well past 'c') to push the folder over
    `_DEFAULT_GRID_WINDOW_ROWS` -- big enough that `grid_leaf` virtualizes
    it (#74). The five target names keep indices 0..4, exactly as in
    `_make_small_tree`; `_type_select` behaves identically either way (see
    this module's own doc), so most tests below just use this fixture."""
    _make_small_tree(tmp_path)
    for i in range(_DEFAULT_GRID_WINDOW_ROWS + 10):
        (tmp_path / f"zzz_{i:04d}").write_text("")
    return tmp_path


def test_an_ordinary_small_folder_gets_the_same_prefix_jump_as_a_big_one(tmp_path, h):
    """`_type_select` doesn't care whether the folder is big enough to
    virtualize -- an ordinary small folder resolves "br" to "bravo" the
    same way `test_typing_a_prefix_selects_the_first_match` below does for
    a big one."""
    fm = FileManager(_make_small_tree(tmp_path), width=120, height=30)
    ui = h(fm)
    assert fm.table_focus, "the list should have key focus from the start"

    ui.type("br")

    assert fm.selected_file is not None and fm.selected_file.name == "bravo"


def test_typing_a_prefix_selects_the_first_match(tmp_path, h):
    fm = FileManager(_make_virtualized_tree(tmp_path), width=120, height=30)
    ui = h(fm)
    assert fm.table_focus, "the list should have key focus from the start"

    ui.type("br")

    assert fm.selected_file is not None and fm.selected_file.name == "bravo"


def test_after_the_timeout_a_new_letter_starts_a_fresh_buffer(tmp_path, h):
    fm = FileManager(_make_virtualized_tree(tmp_path), width=120, height=30)
    ui = h(fm)

    ui.type("br")
    assert fm.selected_file.name == "bravo"

    # Past the ~1s buffer window (`app._TYPEAHEAD_TIMEOUT_S`): "c" alone,
    # not "brc" -- no name starts with that.
    time.sleep(1.1)
    ui.press("c")

    assert fm.selected_file.name == "charlie"


def test_repeating_one_letter_cycles_through_its_matches(tmp_path, h):
    fm = FileManager(_make_virtualized_tree(tmp_path), width=120, height=30)
    ui = h(fm)

    ui.press("b")
    assert fm.selected_file.name == "beta"

    ui.press("b")
    assert fm.selected_file.name == "big data"

    ui.press("b")
    assert fm.selected_file.name == "bravo"


def test_space_on_a_selected_file_row_is_silently_swallowed_upstream(tmp_path, h):
    """Documents a known upstream gap (`BLOCKED_ON_UPSTREAM` on this
    issue), not this app's own intended behaviour: Finder/Explorer
    continue an in-progress type-ahead buffer across a Space rather than
    ever treating it as a fresh ("") buffer of its own, and that is still
    what `FileManager._type_select` itself implements -- but the installed
    quadraui build's own `TreeTableController` widget claims a bare Space
    on a selected *non-branch* row for its own (here, no-op) `ToggleExpand`
    handling before it ever becomes a plain `KeyPressed`, so the space
    never reaches `_type_select` at all: typing "big d" lands on "big
    data" anyway (the unique "big" prefix already got there), but with
    the space silently dropped from the buffer rather than kept in it."""
    fm = FileManager(_make_virtualized_tree(tmp_path), width=120, height=30)
    ui = h(fm)

    ui.type("big d")  # the space between "big" and "d" never reaches the buffer (see above)

    assert fm.selected_file.name == "big data"
    assert fm._typeahead_buffer == "bigd"


def test_a_lone_space_with_no_buffer_is_a_no_op(tmp_path, h):
    fm = FileManager(_make_virtualized_tree(tmp_path), width=120, height=30)
    ui = h(fm)

    ui.press(" ")

    assert fm.selected_file is None
    assert fm._typeahead_buffer == ""


def test_preview_follows_a_type_selected_row(tmp_path, h):
    fm = FileManager(_make_virtualized_tree(tmp_path), width=140, height=30)
    ui = h(fm)
    fm._toggle_preview()

    ui.type("br")

    assert fm.selected_file.name == "bravo"
    assert ui.contains("bravo"), f"preview never followed the typed selection:\n{ui.screen()}"
