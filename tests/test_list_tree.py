"""Black-box coverage for the disclosure-triangle details grid (#132/#144,
#175): the list view's own details grid *is* a `quadraui.app.TreeTable`,
Finder's actual list view -- not an opt-in alternate mode -- so a folder's
own row can expand in place (▸/▾, Right/Left, a lazy `has_children` hint
feeding `ChildrenRequested`) with folders-first, per-level sorting, while
Enter still navigates into a folder the same way it always has.
`fs.Node.expanded` is the one piece of state this app keeps of its own
across renders; everything else (which row holds the engine's own cursor,
scroll) lives in the widget itself.

Keyboard-driven, the same convention `tests/test_grid_arrows.py` already
established: `FileManager.__init__` gives the grid real engine focus from
the start, so a plain `fm.step(_key_event(...))` reaches it with no
`FocusChanged`/click needed first."""

from pathlib import Path

from quadrafiles import FileManager
from quadrafiles.app import DOWN_KEY, ENTER_KEY, LEFT_KEY, RIGHT_KEY, _key_event


def _make_outline_tree(root: Path) -> None:
    """`alpha` (a folder with a file and a nested subfolder of its own),
    `beta` (an empty folder) and a top-level file -- enough depth to
    exercise expand/collapse, lazy loading and navigation without
    exercising anything `_make_tree` (`conftest.py`'s own two-folder
    fixture) wasn't built for."""
    (root / "alpha").mkdir()
    (root / "alpha" / "inside.txt").write_text("hi")
    (root / "alpha" / "nested").mkdir()
    (root / "alpha" / "nested" / "deep.txt").write_text("deep")
    (root / "beta").mkdir()
    (root / "readme.txt").write_text("hello")


def test_right_expands_the_selected_folder_with_indented_children_and_a_down_chevron(tmp_path):
    _make_outline_tree(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)

    fm.step(_key_event(DOWN_KEY))  # folders sort first -- this selects alpha
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"
    # `/` is `FOLDER_ICON`'s own ASCII fallback (#181's own real `Icon`
    # field, painted before the chevron's own text) -- unconditional, same
    # as every other view that already paints `FOLDER_ICON`/`FILE_ICON`.
    assert "▸ / alpha" in fm.app.screen(), "a collapsed folder should paint a right-pointing chevron"

    fm.step(_key_event(RIGHT_KEY))

    screen = fm.app.screen()
    assert "▾ / alpha" in screen, "expanding should flip the chevron"
    lines = screen.splitlines()
    alpha_line = next(line for line in lines if "alpha" in line)
    inside_line = next(line for line in lines if "inside.txt" in line)
    nested_line = next(line for line in lines if "nested" in line)
    assert inside_line.index("inside.txt") > alpha_line.index("alpha"), "a child row should be indented"
    assert nested_line.index("nested") > alpha_line.index("alpha")
    assert fm.cursor.subdirs()[0].expanded is True


def test_left_collapses_an_expanded_folder(tmp_path):
    _make_outline_tree(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(RIGHT_KEY))
    assert "inside.txt" in fm.app.screen()

    fm.step(_key_event(LEFT_KEY))

    assert "inside.txt" not in fm.app.screen()
    assert "▸ / alpha" in fm.app.screen()
    assert fm.cursor.subdirs()[0].expanded is False


def test_enter_still_navigates_into_the_folder_without_needing_to_expand_it_first(tmp_path):
    _make_outline_tree(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)
    fm.step(_key_event(DOWN_KEY))  # alpha, never expanded
    assert fm.cursor.subdirs()[0].expanded is False

    fm.step(_key_event(ENTER_KEY))

    assert fm.cursor.name == "alpha", "the address should have changed"
    screen = fm.app.screen()
    assert "inside.txt" in screen and "nested" in screen


def test_children_load_lazily_and_only_once(tmp_path):
    _make_outline_tree(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)
    fm.step(_key_event(DOWN_KEY))
    alpha = fm.cursor.subdirs()[0]
    assert alpha.children is None, "a lazy branch starts unread"

    fm.step(_key_event(RIGHT_KEY))  # first expand -- ChildrenRequested, not ToggleExpand

    assert alpha.children is not None
    assert {c.name for c in alpha.children} == {"inside.txt", "nested"}

    loaded_children = alpha.children
    fm.step(_key_event(LEFT_KEY))
    fm.step(_key_event(RIGHT_KEY))  # already loaded now -- ToggleExpand, no re-read

    assert alpha.children is loaded_children


def test_size_sort_reorders_within_the_expanded_level_only_and_keeps_folders_first(tmp_path):
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "small.txt").write_bytes(b"x" * 5)
    (tmp_path / "sub" / "big.txt").write_bytes(b"x" * 5000)
    (tmp_path / "aaa_top.txt").write_bytes(b"x")
    (tmp_path / "zzz_top_big.txt").write_bytes(b"x" * 20000)
    fm = FileManager(tmp_path, width=100, height=30)
    fm.step(_key_event(DOWN_KEY))  # sub (folders sort first)
    fm.step(_key_event(RIGHT_KEY))  # expand it

    from quadrafiles.views.details import _visible_column_ids

    # Column 0 is Name; the rest follow the (user-orderable) column order, so
    # look Size up instead of assuming where it sits -- a fixed index was
    # really sorting by Modified, which only passed because the files were
    # created in size order.
    fm.sort_col = 1 + _visible_column_ids(None, None).index("size")
    fm.sort_reverse = False

    # "big.txt" is also a substring of "zzz_top_big.txt" -- split each
    # line's own Name cell on whitespace and match the whole first token
    # instead of a bare substring search, so the two can't be confused.
    names = {"sub", "small.txt", "big.txt", "aaa_top.txt", "zzz_top_big.txt"}
    order = []
    for line in fm.app.screen().splitlines():
        for token in line.replace("▾", " ").replace("▸", " ").split():
            if token in names:
                order.append(token)
                break
    # `sub` stays first (folders-first) even though some of its own files
    # are smaller than the top-level files; its own two children sort by
    # size ascending among themselves, and so do the top-level files --
    # but the two groups are never interleaved with each other.
    assert order == ["sub", "small.txt", "big.txt", "aaa_top.txt", "zzz_top_big.txt"]


def test_selecting_a_row_inside_an_expanded_folder_updates_the_preview(tmp_path):
    _make_outline_tree(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)
    fm.step(_key_event(DOWN_KEY))  # alpha
    fm.step(_key_event(RIGHT_KEY))  # expand it
    fm.step(_key_event(DOWN_KEY))  # move onto alpha's own first child

    assert fm.selected_file is not None
    assert fm.selected_file.parent is not None and fm.selected_file.parent.name == "alpha"
    assert fm.selected_file.name in fm.app.screen()


def test_a_truly_empty_folder_paints_the_placeholder_with_no_chevron(tmp_path):
    fm = FileManager(tmp_path, width=100, height=30)  # tmp_path itself has nothing in it

    screen = fm.app.screen()
    assert "(empty folder)" in screen
    # Only the grid's own rows: the toolbar's dropdown buttons ("Sort ▾")
    # paint a chevron of their own on the row above it.
    grid = "\n".join(line for line in screen.splitlines() if "▾ ]" not in line)
    assert "▸" not in grid and "▾" not in grid


def test_list_view_has_chevrons_from_the_start_no_mode_switch_needed(tmp_path):
    """The whole point of #175: there is no separate "as Outline" mode to
    switch into any more -- a plain `FileManager` already paints the
    disclosure triangles the old `View > as Outline` used to be the only
    way to get."""
    _make_outline_tree(tmp_path)
    fm = FileManager(tmp_path, width=100, height=30)

    assert fm.view_mode == "list"
    assert "▸ / alpha" in fm.app.screen()
    fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file is not None and fm.selected_file.name == "alpha"
