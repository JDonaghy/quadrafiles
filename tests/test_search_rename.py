"""T2 black-box tests: the bottom-panel filter box, F2 inline rename, and
details-table column sort -- all driven headlessly through `FileManager.step`
(push-and-dispatch plus the deferred-action drain, same as the other suites;
see `app.py`'s module doc)."""

import pytest
from conftest import activate_child as _activate_file
from conftest import click as _click
from conftest import find_row as _find_row

from quadrafiles import FileManager
from quadrafiles.app import DELETE_KEY, ENTER_KEY, UNDO_SUPPORTED, _key_event, ensure_loaded
from quadrafiles.views import chrome

ESCAPE_KEY = {"Named": "Escape"}
BACKSPACE_KEY = {"Named": "Backspace"}
F2_KEY = {"Named": {"F": 2}}


def _char_event(ch: str) -> dict:
    """A plain-character keystroke, exactly what a real `--tui` session
    sends for typed text (crossterm has no separate `CharTyped` variant --
    see `app.py`'s `_handle_edit_key` doc)."""
    return _key_event({"Char": ch})


def _type(fm: FileManager, text: str) -> None:
    for ch in text:
        fm.step(_char_event(ch))


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _open_filter(fm: FileManager) -> None:
    """The real `/` keystroke: `fm:accel:filter` (`keymap.py`) is a
    registered global accelerator, matched by the engine ahead of the
    grid's own real focus (always on from frame one, `app.py`'s
    `FileManager._focus_grid`) and its type-to-jump, so `/` reaches
    `_start_filter` the same way on a keyboard-only session as after a
    real row click -- see `test_filter_after_a_row_click_still_opens`."""
    fm.step(_key_event({"Char": "/"}))


def _listing(fm: FileManager) -> list[str]:
    folder = fm.open[fm.active_tab]
    return [c.name for c in fm._visible_children(folder)]


# --- filter/search ------------------------------------------------------


def test_typing_into_the_filter_narrows_the_listing_live(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    assert sorted(_listing(fm)) == ["alpha", "beta", "readme.txt"]

    _open_filter(fm)
    assert fm.edit_mode == "filter"

    _type(fm, "re")
    assert _listing(fm) == ["readme.txt"]
    assert "readme.txt" in fm.app.screen()
    # The filter narrows the details table's own rows only -- checked
    # against the table's row texts rather than a bare screen substring, so
    # this can't pass for the wrong reason if "alpha" ever showed up
    # elsewhere on screen (a tmp path, a breadcrumb, a status message).
    row_texts = ui.find(role="tree_table_controller").row_texts
    assert not any("alpha" in t for t in row_texts), row_texts
    assert "Filter: re" in fm.app.screen()


def test_escape_clears_the_filter_and_restores_the_full_listing(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    _open_filter(fm)
    _type(fm, "re")
    assert _listing(fm) == ["readme.txt"]

    fm.step(_key_event(ESCAPE_KEY))
    assert fm.edit_mode is None
    assert fm.filter_text == ""
    assert sorted(_listing(fm)) == ["alpha", "beta", "readme.txt"]
    assert "alpha" in fm.app.screen()  # the filtered-out row is back on screen


def test_enter_closes_the_filter_box_but_keeps_the_query_applied(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    _open_filter(fm)
    _type(fm, "al")
    fm.step(_key_event(ENTER_KEY))

    assert fm.edit_mode is None
    assert fm.filter_text == "al"
    assert _listing(fm) == ["alpha"]
    assert "filter:" in fm.app.screen().lower()


def test_backspace_narrows_the_filter_buffer(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    _open_filter(fm)
    _type(fm, "readmex")
    assert _listing(fm) == []  # no match

    fm.step(_key_event(BACKSPACE_KEY))
    assert fm.edit_text == "readme"
    assert _listing(fm) == ["readme.txt"]
    assert "readme.txt" in fm.app.screen()


# --- F2 rename -----------------------------------------------------------


def test_f2_renames_the_selected_file_on_disk_and_in_the_listing(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    assert fm.edit_mode == "rename"
    assert fm.edit_text == "readme.txt"
    assert "Rename: readme.txt" in fm.app.screen()

    # Replace the extension: backspace off ".txt", type ".md".
    for _ in range(4):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, ".md")
    fm.step(_key_event(ENTER_KEY))

    assert fm.edit_mode is None
    assert not (sample_tree / "readme.txt").exists()
    assert (sample_tree / "readme.md").exists()
    assert (sample_tree / "readme.md").read_text() == "hello"
    assert "readme.md" in _listing(fm)
    assert "readme.md" in fm.app.screen()


def test_f2_escape_cancels_the_rename_leaving_the_file_untouched(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    _type(fm, "xxx")
    fm.step(_key_event(ESCAPE_KEY))

    assert fm.edit_mode is None
    assert (sample_tree / "readme.txt").exists()
    assert "readme.txt" in _listing(fm)
    assert "readme.txt" in fm.app.screen()


def test_f2_rename_with_a_path_separator_is_rejected_not_raised(sample_tree):
    """A slash in the typed name would make `Path.with_name` raise
    `ValueError` if unguarded -- the real crash this file manager must
    never hit on a plausible keystroke (see `app.py`'s `_invalid_rename_name`
    doc). It must be reported inline, with the box still open (#79), not
    escape the handler."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    for _ in range(len("readme.txt")):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, "sub/name")
    fm.step(_key_event(ENTER_KEY))  # must not raise out of the handler

    assert fm.edit_mode == "rename"  # rejected: stays open with an inline error
    assert "separator" in fm.edit_error
    assert (sample_tree / "readme.txt").exists()
    assert "readme.txt" in _listing(fm)
    assert "separator" in fm.app.screen()

    fm.step(_key_event(ESCAPE_KEY))
    assert fm.edit_mode is None
    assert (sample_tree / "readme.txt").exists()


def test_f2_rename_to_a_bare_dot_is_rejected_not_raised(sample_tree):
    """`Path("x").with_name(".")` raises `ValueError` too -- same guard,
    different plausible keystroke."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    for _ in range(len("readme.txt")):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, ".")
    fm.step(_key_event(ENTER_KEY))  # must not raise out of the handler

    assert fm.edit_mode == "rename"  # rejected: stays open with an inline error
    assert fm.edit_error
    assert (sample_tree / "readme.txt").exists()
    assert "readme.txt" in _listing(fm)


def test_f2_rename_to_a_hidden_name_warns_then_renames_on_confirm(sample_tree, h):
    """#75: a leading dot no longer rejects outright -- `Model.show_hidden`
    can show the result, so this warns ('will be hidden') and waits
    instead, same shape `_request_delete`'s own Cancel/Delete confirm
    already has. The rename box stays open (and the file untouched) until
    the dialog resolves; "Use \".\"" is what actually commits it."""
    fm = FileManager(sample_tree)
    ui = h(fm)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    for _ in range(len("readme.txt")):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, ".hidden")
    fm.step(_key_event(ENTER_KEY))

    # Still mid-rename -- Enter put up the warning dialog rather than
    # committing or rejecting outright.
    assert fm.edit_mode == "rename"
    assert (sample_tree / "readme.txt").exists()
    assert not (sample_tree / ".hidden").exists()
    assert "will be hidden" in fm.app.screen()

    # A real click, not a direct `_on_dialog_resolved` call: only the
    # engine's own click handling actually removes the dialog overlay.
    ui.click_text('Use "."')

    assert fm.edit_mode is None
    assert not (sample_tree / "readme.txt").exists()
    assert (sample_tree / ".hidden").exists()
    # Show Hidden Files is off by default -- the renamed entry must drop
    # out of the listing along with it. Scoped to the grid's own *painted
    # rows*, not its whole descriptor or the whole screen: the status
    # bar's own "renamed to .hidden" message legitimately names it too,
    # and `selected_id`/`selected_ids` (the list view's own
    # `TreeTableController`, #175) would too -- `.text` walks every
    # string-bearing list field in the wire descriptor, selection ids
    # included, not just what's actually drawn (`quadraui.testing`'s own
    # `_collect_text`).
    assert fm.show_hidden is False
    assert not any(".hidden" in row for row in ui.find(role="tree_table_controller").row_texts)


def test_f2_rename_to_a_hidden_name_cancel_leaves_the_box_open(sample_tree):
    """"Cancel" on the hidden-rename warning is "keep editing", not
    "discard the rename" -- unlike Escape (`_cancel_edit`)."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    for _ in range(len("readme.txt")):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, ".hidden")
    fm.step(_key_event(ENTER_KEY))
    fm._on_dialog_resolved("cancel_hidden_rename")

    assert fm.edit_mode == "rename"
    assert fm.edit_text == ".hidden"
    assert (sample_tree / "readme.txt").exists()


def test_f2_renaming_a_folder_updates_children_paths_too(sample_tree):
    fm = FileManager(sample_tree)
    alpha = next(c for c in fm.cursor.children if c.name == "alpha")
    ensure_loaded(alpha)  # load "notes.txt" so its cached path is checkable below
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": fm._row_id(alpha)}}]})  # select alpha
    assert fm.selected_file is alpha

    fm.step(_key_event(F2_KEY))
    assert fm.edit_mode == "rename"
    assert fm.edit_text == "alpha"
    for _ in range(5):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, "gamma")
    fm.step(_key_event(ENTER_KEY))

    assert not (sample_tree / "alpha").exists()
    assert (sample_tree / "gamma" / "notes.txt").exists()
    assert alpha.name == "gamma"
    assert alpha.path == sample_tree / "gamma"
    # The child's cached path was fixed up too, not left pointing at the
    # now-missing "alpha" directory.
    gamma = alpha
    assert gamma.children is not None
    child = gamma.children[0]
    assert child.path == sample_tree / "gamma" / "notes.txt"


def test_f2_rename_with_a_non_ascii_name_paints_the_caret_at_the_end(sample_tree):
    """`TextField.selection` is `(cursor, anchor)` in **byte** offsets, not
    characters (quadraui's own `TextField` doc) -- a buffer with a non-ASCII
    character must still pin the caret past its last byte, not its last
    *character*, or the painted caret lands short of where typing actually
    appends (`edit_leaf`'s own doc)."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    for _ in range(len("readme.txt")):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, "café")  # "é" is one character, two UTF-8 bytes
    assert fm.edit_text == "café"

    node = chrome.edit_field(fm)
    wire = node.build(node.id, {})
    text = f"Rename: {fm.edit_text}"
    assert wire["text_field"]["cursor"] == len(text.encode("utf-8"))
    assert wire["text_field"]["cursor"] != len(text)  # the character count is wrong


def test_f2_rename_moves_the_row_to_its_new_sorted_position(sample_tree):
    """A rename that changes sort order must be reflected immediately, not
    just the name in place: `_rename` replaces `parent.children` with a
    freshly sorted list (rather than sorting the existing one in place) so
    `views.details._row_list`'s memoized cache -- keyed on `id(folder.
    children)` -- actually invalidates. `alpha` (a dir) renamed to `zzz`
    still sorts before the `readme.txt` file (dirs always come first,
    `fs._sort_key`), but alphabetically after `beta` now."""
    fm = FileManager(sample_tree)
    assert _listing(fm) == ["alpha", "beta", "readme.txt"]
    alpha = next(c for c in fm.cursor.children if c.name == "alpha")
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": fm._row_id(alpha)}}]})  # select alpha
    assert fm.selected_file is alpha

    fm.step(_key_event(F2_KEY))
    for _ in range(len("alpha")):
        fm.step(_key_event(BACKSPACE_KEY))
    _type(fm, "zzz")
    fm.step(_key_event(ENTER_KEY))

    assert _listing(fm) == ["beta", "zzz", "readme.txt"]


# --- non-key events during an open filter/rename box ----------------------


@pytest.mark.skipif(not UNDO_SUPPORTED, reason="no programmatic trash restore on this host (macOS)")
def test_toast_undo_still_works_while_the_filter_box_is_open(sample_tree):
    """Trash a file, open the filter box before clicking the undo toast's
    button -- `_handle_edit_key` must let the non-key `ToastActionClicked`
    event fall through to the normal dispatch rather than swallowing it the
    way it swallows a keystroke."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")
    fm.step(_key_event(DELETE_KEY))
    fm.step(_key_event(ENTER_KEY))  # confirm the trash; the undo toast appears
    assert not (sample_tree / "readme.txt").exists()

    _open_filter(fm)  # open the filter box while the toast is still up
    assert fm.edit_mode == "filter"

    fm.step({"ToastActionClicked": "undo"})

    assert (sample_tree / "readme.txt").exists(), "Undo should still work while filtering"
    assert fm.edit_mode == "filter"  # the box itself is untouched by the click


def test_double_clicking_a_filtered_row_opens_it_without_closing_the_box_first(sample_tree):
    """A `TreeTableController`/`RowActivated` (a double click or Enter --
    there is no separate double-click report) is a non-key event too, so
    the natural "find and open" flow -- type a filter, then double-click
    the matching row -- works without first pressing Enter to close the
    box."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    _open_filter(fm)
    _type(fm, "al")
    assert _listing(fm) == ["alpha"]

    alpha_row = next(c for c in fm._visible_children(fm.cursor) if c.name == "alpha")
    fm.step({"TreeTableController": ["fm:grid:0", {"RowActivated": {"id": fm._row_id(alpha_row)}}]})

    assert fm.edit_mode == "filter"  # the double-click didn't close the box
    assert any(f.name == "alpha" for f in fm.open)  # but it did drill in


# --- a real click, then the edit box's own keyboard ------------------------
#
# A click on a details-table row moves the engine's own keyboard focus onto
# the table (not just this app's `table_focus` bookkeeping), the same
# click-to-focus every tab stop gets. Reaching these two cases needs that
# real engine focus, which `_activate_file`'s hand-built `RowActivated`
# never sets up -- so they drive the click through `conftest.click` at
# painted coordinates, same as `tests/test_detail_click.py`.
#
# A plain printable character reaching the grid with real engine focus
# goes to `FileManager._type_select`'s own Python buffer
# (`test_type_select.py`'s own module doc) once it has real engine focus
# -- true of the grid from frame one now (quadraui#3207, `app.py`'s
# `FileManager._focus_grid`), not just after a click. Both `F2` and `/`
# are registered global accelerators (`keymap.py`'s `COMMANDS`,
# `LITERAL_CHAR_ACCEL_IDS`), matched by the engine ahead of that focus, so
# neither is at risk of the type-to-jump claiming it first, click or no
# click. `app.py`'s `edit_mode` property setter is what keeps the grid's
# focus from reaching into an *open* box: it drops real engine focus to
# nothing at all for as long as `edit_mode` is set, so a letter typed into
# an already-open rename/filter box always reaches `_handle_edit_key`.


def test_f2_rename_after_a_row_click_still_takes_every_typed_letter(sample_tree):
    """`F2` is a registered accelerator, so it still opens the rename box
    after a real row click; `edit_mode`'s own setter then drops real
    engine focus to nothing for as long as the box stays open
    (`_NO_FOCUS_ID`'s own doc), so every letter typed afterward reaches
    `_handle_edit_key` same as a keyboard-only session always has -- no
    narrower, click-only drop any more. See this module's own "a real
    click" section doc."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)
    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"

    fm.step(_key_event(F2_KEY))
    assert fm.edit_mode == "rename"
    for _ in range(4):
        fm.step(_key_event(BACKSPACE_KEY))
    assert fm.edit_text == "readme"
    _type(fm, ".md")
    assert fm.edit_text == "readme.md", "typed letters should have reached the box"
    fm.step(_key_event(ENTER_KEY))

    assert fm.edit_mode is None, "Enter must commit the rename, not open the file"
    assert fm.actions.opened == []
    assert (sample_tree / "readme.md").exists()
    assert not (sample_tree / "readme.txt").exists()


def test_filter_after_a_row_click_still_opens(sample_tree):
    """`/` (`fm:accel:filter`) is a registered accelerator too, so a prior
    row click's real engine focus on the table doesn't stop it: the
    engine matches the accelerator ahead of the grid's own focus, same as
    `F2` above."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    x, y = _find_row(fm, "readme.txt")
    _click(fm, x, y)
    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"

    fm.step(_char_event("/"))

    assert fm.edit_mode == "filter"
    _type(fm, "re")
    assert sorted(_listing(fm)) == ["readme.txt"]


# --- column sort -----------------------------------------------------------


def test_clicking_a_header_sorts_the_table_and_clicking_again_reverses_it(sample_tree):
    """The header's own ▲/▼ marker doesn't currently repaint for a
    non-Name column once this grid is nested in `FileManager`'s real
    chrome -- a known upstream gap (`BLOCKED_ON_UPSTREAM` on this issue),
    see `test_kind_column.py`'s own sort test for the full writeup -- so
    this only asserts the reorder itself (`_listing`/the screen's own row
    order) and `fm.sort_col`/`sort_reverse`, not the painted marker."""
    # `sample_tree`'s "alpha"/"beta" sort identically by name and by size
    # (both directories, size None) -- distinct file sizes give a Size-column
    # sort an unambiguous order to assert on.
    (sample_tree / "small.bin").write_bytes(b"x")
    (sample_tree / "big.bin").write_bytes(b"x" * 1000)

    from quadrafiles.views.details import _visible_column_ids

    # Column 0 is Name; Size's index follows the (reorderable) column order.
    size_col = 1 + _visible_column_ids(None, None).index("size")
    fm = FileManager(sample_tree)
    _open_root_tab(fm)

    fm.step({"TreeTableController": ["fm:grid:0", {"SortChanged": {"col": size_col, "ascending": True}}]})
    ascending = _listing(fm)
    assert ascending.index("small.bin") < ascending.index("big.bin")
    screen = fm.app.screen()
    assert screen.index("small.bin") < screen.index("big.bin")
    assert fm.sort_col == size_col and fm.sort_reverse is False

    fm.step({"TreeTableController": ["fm:grid:0", {"SortChanged": {"col": size_col, "ascending": True}}]})
    descending = _listing(fm)
    assert descending.index("big.bin") < descending.index("small.bin")
    assert descending == list(reversed(ascending))
    screen = fm.app.screen()
    assert screen.index("big.bin") < screen.index("small.bin")
    assert fm.sort_col == size_col and fm.sort_reverse is True
