"""#76 black-box coverage: the address bar is a `Breadcrumbs` primitive that
collapses from the left and never elides the current folder, plus "Go to
Folder" (Ctrl-L, or a click on the crumbs' own empty trailing space) --
the crumbs swap for a one-row path field, Tab completes a folder name,
Enter navigates, Escape restores the crumbs, and a path that doesn't
resolve to a real folder shows an inline error instead of closing."""

import os
from pathlib import Path

import pytest

from conftest import crumb_address_bar

from quadrafiles import FileManager


@pytest.fixture
def deep_tree(tmp_path: Path) -> Path:
    """Six nested folders under `tmp_path`, long enough names that an
    80-column bar can't show every crumb -- the issue's own "6 levels
    deep at 80 columns" acceptance case."""
    folder = tmp_path
    for name in ("documents", "pictures", "downloads", "archive", "projects", "deep-tree"):
        folder = folder / name
        folder.mkdir()
    return folder


def _crumbs_text(ui) -> str:
    """The address row's own `Breadcrumbs` half, with the always-visible
    search field (pinned to the bar's own right edge, `chrome.address_bar`'s
    own doc) cut off -- trailing whitespace from the crumbs' own padding
    is otherwise indistinguishable from the gap before that field."""
    line = ui.screen().splitlines()[1]
    return line[: line.index("⌕")].rstrip()


def test_deep_path_at_80_columns_ends_with_the_current_folder(deep_tree, h):
    fm = crumb_address_bar(FileManager(deep_tree, width=80, height=30))
    ui = h(fm)
    crumbs = _crumbs_text(ui)
    assert crumbs.endswith("deep-tree")
    # Something had to collapse for six levels of these names to fit 80
    # columns at all -- the overflow token, not a silently dropped crumb.
    assert "…" in crumbs


def test_clicking_the_second_to_last_crumb_goes_up_one_level(deep_tree, h):
    fm = crumb_address_bar(FileManager(deep_tree, width=80, height=30))
    ui = h(fm)
    ui.click_text("projects")
    assert fm.cursor.path == deep_tree.parent
    assert fm.cursor.name == "projects"


def test_ctrl_l_tab_completes_a_folder_name_and_enter_navigates(tmp_path, h):
    (tmp_path / "alpha").mkdir()
    fm = crumb_address_bar(FileManager(tmp_path, width=120, height=30))
    ui = h(fm)

    ui.press("l", ctrl=True)
    assert fm.edit_mode == "goto"
    assert fm.edit_text == str(tmp_path)
    fm.edit_text = ""  # start the field fresh for this test's own completion

    ui.type(f"{tmp_path}{os.sep}al")
    ui.press("Tab")
    assert fm.edit_text == f"{tmp_path}{os.sep}alpha{os.sep}"

    ui.press("Enter")
    assert fm.edit_mode is None
    assert fm.cursor.path == tmp_path / "alpha"


def test_escape_restores_the_crumbs_without_navigating(deep_tree, h):
    fm = crumb_address_bar(FileManager(deep_tree, width=80, height=30))
    ui = h(fm)
    before = fm.cursor.path

    ui.press("l", ctrl=True)
    ui.type("/nowhere/useful")
    ui.press("Escape")

    assert fm.edit_mode is None
    assert fm.cursor.path == before
    assert _crumbs_text(ui).endswith("deep-tree")


def test_a_missing_path_shows_an_inline_error_and_stays_open(tmp_path, h):
    # Wide enough for the whole error on any host: macOS's `/private/var/...`
    # temp paths are far longer than Linux's `/tmp/...`, and the message
    # quotes the full path.
    fm = crumb_address_bar(FileManager(tmp_path, width=240, height=30))
    ui = h(fm)

    ui.press("l", ctrl=True)
    fm.edit_text = str(tmp_path / "does-not-exist")
    ui.press("Enter")

    assert fm.edit_mode == "goto"  # still open -- Enter on a bad path doesn't close it
    assert fm.edit_error is not None
    assert fm.cursor.path == tmp_path  # never navigated
    assert fm.edit_error in ui.screen()
    assert "can't find" in fm.edit_error


def test_a_path_that_resolves_to_a_file_shows_a_not_a_folder_error(tmp_path, h):
    (tmp_path / "readme.txt").write_text("hello")
    fm = crumb_address_bar(FileManager(tmp_path, width=120, height=30))
    ui = h(fm)

    ui.press("l", ctrl=True)
    fm.edit_text = str(tmp_path / "readme.txt")
    ui.press("Enter")

    assert fm.edit_mode == "goto"  # still open -- Enter on a file doesn't close it
    assert fm.edit_error is not None
    assert "not a folder" in fm.edit_error
    assert fm.cursor.path == tmp_path  # never navigated


def test_clicking_the_crumbs_own_empty_trailing_space_opens_go_to_folder(tmp_path, h):
    (tmp_path / "alpha").mkdir()
    fm = crumb_address_bar(FileManager(tmp_path, width=120, height=30))
    ui = h(fm)
    line = ui.screen().splitlines()[1]
    search_x = line.find("⌕")
    assert search_x > 0

    # `search_x - 1` is still the search field's own one-column left
    # margin (clicking it opens the search field, not "Go to Folder"),
    # and the crumb text itself starts a few columns further left than
    # that -- `search_x - 3` sits in the middle of the breadcrumbs' own
    # empty trailing space either side leaves.
    ui.click_at(float(search_x - 3), 1.0)

    assert fm.edit_mode == "goto"
    assert fm.edit_text == str(tmp_path)


def test_a_click_on_the_crumbs_empty_space_is_dropped_while_renaming(tmp_path, h):
    """`chrome.address_bar`'s `on_edit_request` is a node callback
    `App._dispatch` runs ahead of `_handle` (the module doc's own note), so
    it never gets `_handle`'s "drop it while `edit_mode` is set" guard for
    free -- it has to check `edit_mode` itself, the same way
    `on_search_click` already does a few lines above it. F2 opens the
    rename box first; the crumbs are still on screen underneath it (the
    rename box is a bottom panel, not a swap of the address bar), so a
    click on their own empty trailing space must not steal `edit_mode`
    into "goto" out from under the rename in progress."""
    (tmp_path / "alpha").mkdir()
    fm = crumb_address_bar(FileManager(tmp_path, width=120, height=30))
    ui = h(fm)

    ui.press("Down")  # cursor onto "alpha"
    ui.press("F2")
    assert fm.edit_mode == "rename"
    renaming = fm.rename_target
    assert renaming is not None and renaming.name == "alpha"

    line = ui.screen().splitlines()[1]
    search_x = line.find("⌕")
    assert search_x > 0
    # See the sibling test's own comment on why this is `- 3`, not `- 5`.
    ui.click_at(float(search_x - 3), 1.0)

    assert fm.edit_mode == "rename"
    assert fm.rename_target is renaming
