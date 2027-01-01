"""#79 black-box coverage for the one-row rename box (`views.chrome.edit_leaf`,
`FileManager._start_rename`/`_handle_edit_key`/`_commit_edit`): F2 preselects
the stem rather than the whole name, Tab commits and advances to the next
row, and a duplicate-name/invalid-character rename keeps the box open with
an inline error instead of closing over nothing."""

from conftest import activate_child as _activate_file

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event
from quadrafiles.views import chrome

ESCAPE_KEY = {"Named": "Escape"}
TAB_KEY = {"Named": "Tab"}
F2_KEY = {"Named": {"F": 2}}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _select_file(fm: FileManager, name: str) -> None:
    """Selects `name` in the active tab's details table without activating
    it -- `activate_child`'s `RowActivated` opens a folder row rather than
    just selecting it (the real double-click/Enter-on-a-folder behavior),
    which would navigate straight past the row a rename test needs to stay
    on."""
    folder = fm.open[fm.active_tab]
    node = next(c for c in fm._visible_children(folder) if c.name == name)
    fm.step({"TreeTableController": [f"fm:grid:{fm.active_tab}", {"RowSelected": {"id": fm._row_id(node)}}]})


def _wire_selection(fm: FileManager) -> tuple[str, int, int | None]:
    """`chrome.edit_leaf`'s own `TextField` right now: its full `value`
    plus `(cursor, selection_anchor)` in byte offsets, straight off the
    wire descriptor -- the same inspection
    `test_f2_rename_with_a_non_ascii_name_paints_the_caret_at_the_end`
    (`tests/test_search_rename.py`) already uses for the no-selection
    caret case."""
    node = chrome.edit_field(fm)
    wire = node.build(node.id, {})
    field = wire["text_field"]
    return field["value"], field["cursor"], field.get("selection_anchor")


def test_f2_on_a_file_selects_the_stem_not_the_extension(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    assert fm.edit_mode == "rename"
    assert fm.edit_text == "readme.txt"

    value, cursor, anchor = _wire_selection(fm)
    prefix = "Rename: "
    assert value == f"{prefix}readme.txt"
    start = len(prefix.encode("utf-8"))
    end = start + len("readme".encode("utf-8"))
    # Order doesn't matter -- only that the selected byte range covers
    # exactly "readme", not ".txt".
    assert {cursor, anchor} == {start, end}


def test_f2_on_a_folder_selects_the_whole_name(sample_tree):
    """A folder has no extension (`ops._name_stem_suffix`'s own "directories
    have no extension" rule) -- the whole name is the stem, so the whole
    name is selected, same as Finder."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _select_file(fm, "alpha")

    fm.step(_key_event(F2_KEY))
    value, cursor, anchor = _wire_selection(fm)
    prefix = "Rename: "
    assert value == f"{prefix}alpha"
    start = len(prefix.encode("utf-8"))
    end = start + len("alpha".encode("utf-8"))
    assert {cursor, anchor} == {start, end}


def test_typing_drops_the_stem_selection(sample_tree):
    """Once the buffer no longer matches the name `_start_rename` seeded it
    with, there's nothing left to preselect -- the field falls back to a
    plain end-of-buffer caret, same as the no-selection case always was."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    fm.step(_key_event({"Char": "x"}))
    assert fm.edit_text == "readme.txtx"

    _, cursor, anchor = _wire_selection(fm)
    assert anchor is None
    assert cursor == len(f"Rename: {fm.edit_text}".encode("utf-8"))


def test_tab_commits_the_rename_and_opens_the_box_on_the_next_row(sample_tree):
    """Explorer convention: Tab commits the row being renamed and moves
    straight into renaming whatever row is now directly below it."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _select_file(fm, "alpha")  # dirs sort first: alpha, beta, readme.txt

    fm.step(_key_event(F2_KEY))
    for _ in range(len("alpha")):
        fm.step(_key_event({"Named": "Backspace"}))
    fm.step(_key_event({"Char": "a"}))
    fm.step(_key_event({"Char": "a"}))
    fm.step(_key_event({"Char": "a"}))  # "aaa" -- still sorts right before "beta"
    fm.step(_key_event(TAB_KEY))

    assert not (sample_tree / "alpha").exists()
    assert (sample_tree / "aaa").is_dir()

    assert fm.edit_mode == "rename"
    assert fm.edit_text == "beta"
    assert fm.rename_target is not None
    assert fm.rename_target.name == "beta"
    assert fm.selected_file is fm.rename_target


def test_tab_on_the_last_row_just_commits(sample_tree):
    """No row below "readme.txt" (the last one, dirs-first sort) to advance
    into -- Tab still commits the rename, it just doesn't reopen the box."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_file(fm, "readme.txt")

    fm.step(_key_event(F2_KEY))
    for _ in range(len("readme.txt")):
        fm.step(_key_event({"Named": "Backspace"}))
    for ch in "zzz.txt":
        fm.step(_key_event({"Char": ch}))
    fm.step(_key_event(TAB_KEY))

    assert fm.edit_mode is None
    assert not (sample_tree / "readme.txt").exists()
    assert (sample_tree / "zzz.txt").exists()


def test_renaming_to_an_existing_sibling_name_keeps_the_box_open(sample_tree):
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _select_file(fm, "alpha")

    fm.step(_key_event(F2_KEY))
    for _ in range(len("alpha")):
        fm.step(_key_event({"Named": "Backspace"}))
    for ch in "beta":
        fm.step(_key_event({"Char": ch}))
    fm.step(_key_event(ENTER_KEY))

    # Rejected: the box stays open with an inline error, and both
    # directories are untouched.
    assert fm.edit_mode == "rename"
    assert fm.edit_text == "beta"
    assert fm.edit_error
    assert "already exists" in fm.edit_error
    assert "already exists" in fm.app.screen()
    assert (sample_tree / "alpha").is_dir()
    assert (sample_tree / "beta").is_dir()

    # Esc from there still cancels cleanly.
    fm.step(_key_event(ESCAPE_KEY))
    assert fm.edit_mode is None
    assert fm.edit_error is None
    assert (sample_tree / "alpha").is_dir()
    assert (sample_tree / "beta").is_dir()
