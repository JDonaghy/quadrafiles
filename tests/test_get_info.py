"""Get Info / Properties (#90): the non-modal panel docked in the preview
column -- `test_file_ops.py` used to cover the old modal dialog this
replaces; its "nothing selected" guard is the one behavior carried over
unchanged, so it moved here with everything else. Driven headlessly
through `FileManager.step`/the `h` harness, same black-box convention
every other view's own test file here follows."""

from conftest import let_double_click_window_pass, pointer, settle_tasks

from quadrafiles import FileManager
from quadrafiles.app import DOWN_KEY, ENTER_KEY, _key_event
from quadrafiles.fmt import human_size


def _accel(accel_id: str) -> dict:
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _open_get_info(fm: FileManager) -> None:
    fm.step(_accel("fm:accel:get_info_cmd"))


def test_get_info_with_nothing_selected_reports_a_message_and_does_not_raise(sample_tree):
    fm = FileManager(sample_tree)

    _open_get_info(fm)

    assert "select something" in fm.message
    assert fm._info_visible is False, "no panel should open with nothing selected"


def test_get_info_shows_the_panel_and_the_list_stays_interactive(sample_tree, h):
    """The issue's own acceptance bar: opening the panel never steals real
    engine focus away from the details grid, so Down still moves the
    selection -- and the panel, following it, repaints with the new
    selection's own Name on the very next frame."""
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file.name == "alpha"

    _open_get_info(fm)

    screen = ui.screen()
    assert "Properties" in screen or "Info" in screen
    assert "Kind: Folder" in screen
    assert fm.table_focus is True, "the details grid must keep real engine focus"

    fm.step(_key_event(DOWN_KEY))

    assert fm.selected_file.name == "beta", "Down didn't reach the grid -- focus was stolen"
    screen = ui.screen()
    assert "Name: beta" in screen, f"panel didn't follow the new selection:\n{screen}"


def test_get_info_combined_summary_for_a_multi_selection(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    pointer(ui, "alpha")
    let_double_click_window_pass()
    pointer(ui, "beta", ctrl=True)
    assert len(fm.selected_files) == 2

    _open_get_info(fm)

    screen = ui.screen()
    assert "2 items selected" in screen, f"no combined summary:\n{screen}"
    assert "Kind: 2 folders" in screen


def test_folder_size_counts_grandchildren_once_background_sizing_finishes(sample_tree, h):
    """A folder whose own `len(children)` is one entry still reports a
    recursive total that includes a grandchild, once the background
    count (#90) finishes -- the issue's own fix for the old dialog's
    direct-children-only size."""
    nested = sample_tree / "alpha" / "nested"
    nested.mkdir()
    (nested / "deep.txt").write_bytes(b"x" * 100)
    total = (sample_tree / "alpha" / "notes.txt").stat().st_size + 100

    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file.name == "alpha"

    _open_get_info(fm)

    assert "counting" in ui.screen(), f"expected a live-counting placeholder:\n{ui.screen()}"

    settle_tasks(fm)

    screen = ui.screen()
    assert f"Size: {human_size(total)}" in screen, f"recursive total missing:\n{screen}"


def test_editing_name_and_enter_renames_the_file(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file.name == "readme.txt"

    _open_get_info(fm)
    ui.click_text("Name:")

    assert fm.edit_mode == "rename"
    assert fm.rename_target is not None and fm.rename_target.name == "readme.txt"

    fm.edit_text = "notes.md"
    fm.step(_key_event(ENTER_KEY))

    assert (sample_tree / "notes.md").exists()
    assert not (sample_tree / "readme.txt").exists()
    assert "Name: notes.md" in ui.screen()


def test_a_long_where_wraps_across_more_than_one_line(sample_tree, h):
    deep = sample_tree
    for part in ("a_very_long_folder_name", "another_long_folder_name", "and_yet_another_one_here"):
        deep = deep / part
        deep.mkdir()
    (deep / "leaf.txt").write_text("x")

    fm = FileManager(deep, width=120, height=30)
    ui = h(fm)
    fm.step(_key_event(DOWN_KEY))
    assert fm.selected_file.name == "leaf.txt"

    _open_get_info(fm)

    screen = ui.screen()
    where_lines = [part for part in str(deep).split("/") if part]
    assert any(where_lines[-1] in line for line in screen.splitlines()), (
        f"Where never painted at all:\n{screen}"
    )
    # The full path is far wider than the preview column -- it must have
    # landed on more than one screen row, not been silently clipped to one.
    matching_rows = [y for y, line in enumerate(screen.splitlines()) if any(p in line for p in where_lines)]
    assert len(set(matching_rows)) > 1, f"Where didn't wrap onto more than one line:\n{screen}"
