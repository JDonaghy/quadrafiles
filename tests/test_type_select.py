"""#73 black-box coverage: Finder/Explorer type-to-select in the details
list -- typing a name's first letters jumps the selection to the first
match (case-insensitive, natural display order); a space continues an
in-progress buffer rather than ever opening Quick Look (`keymap.py`'s own
"not landed yet" list -- there is nothing for it to open).

`quadraui`'s own `DataTable` already ships a built-in typeahead
(`primitives::data_table.rs`'s `Key::Char` arm) that claims an unmodified
printable key -- and the prefix jump it gives -- before `_handle` ever
sees one, for any folder small enough to fit in one window
(`items_window` unset). `test_an_ordinary_small_folder_...` below covers
that pre-existing path. It has two gaps this app's own code can only
close once a folder is big enough to virtualize (#74, `grid_leaf`'s own
doc): repeating one letter just extends its buffer character-by-character
there (`"b"` -> `"bb"`), never cycling through every row starting with
that one letter the way Finder/Explorer's own type-ahead does, and its
debounce window is a fixed ~500ms, not this app's own ~1s. There is
currently no way to disable the engine's own native buffer for a small
folder without forcing `items_window` on, which regresses Shift/Ctrl-click
multi-selection (`tests/test_multi_select.py`) -- see `FileManager.
_type_select`'s own doc and this issue's own `BLOCKED_ON_UPSTREAM` note.
Every other test below drives a folder big enough to virtualize, so it
exercises `FileManager._type_select`'s own Python buffer instead -- the
one place the full Explorer-style cycling and ~1s window actually run."""

import time

from quadrafiles import FileManager
from quadrafiles.views.details import _DEFAULT_GRID_WINDOW_ROWS

_NAMES = ("alpha", "beta", "bravo", "big data", "charlie")


def _make_small_tree(tmp_path):
    """Just the five names (#73's own acceptance example) -- natural,
    case-insensitive Name order (the details table's default sort) is
    alpha, beta, big data, bravo, charlie: "big" sorts before "bravo"
    ('i' < 'r'). Plain files, not folders, so the "directories first"
    half of `_sort_key` never interferes with that order. Small enough
    that `grid_leaf` never virtualizes it (#74) -- the engine's own
    native typeahead handles every key here, not `FileManager.
    _type_select` (see this module's own doc)."""
    for name in _NAMES:
        (tmp_path / name).write_text("")
    return tmp_path


def _make_virtualized_tree(tmp_path):
    """The same five names, plus enough filler files sorting after all of
    them ("zzz_..." -- 'z' is well past 'c') to push the folder over
    `_DEFAULT_GRID_WINDOW_ROWS` -- big enough that `grid_leaf` virtualizes
    it (#74), which is what actually disables the engine's own native
    typeahead (`items_window` set) and routes every key typed into
    `FileManager._type_select`'s own Python buffer instead. The five
    target names keep indices 0..4, exactly as in `_make_small_tree`."""
    _make_small_tree(tmp_path)
    for i in range(_DEFAULT_GRID_WINDOW_ROWS + 10):
        (tmp_path / f"zzz_{i:04d}").write_text("")
    return tmp_path


def test_an_ordinary_small_folder_already_gets_prefix_jump_from_the_engine(tmp_path, h):
    """Pre-existing behaviour (not introduced by #73): the engine's own
    `DataTable` typeahead already resolves "br" to "bravo" for a folder
    that fits in one window."""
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


def test_space_continues_the_buffer_and_never_opens_quick_look(tmp_path, h):
    fm = FileManager(_make_virtualized_tree(tmp_path), width=120, height=30)
    ui = h(fm)

    ui.type("big d")  # the space between "big" and "d" is part of the buffer

    assert fm.selected_file.name == "big data"
    # Quick Look hasn't landed in this app (keymap.py's own "not landed"
    # list) -- nothing for a bare Space to have opened, but it also must
    # not have been swallowed as a fresh ("") buffer of its own.
    assert fm._typeahead_buffer == "big d"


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
