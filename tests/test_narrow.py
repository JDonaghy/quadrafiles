"""Issue #72 black-box coverage: compact chrome at 80x24 -- at least 15
file rows, a status line with counts and free space instead of debug
noise -- and the sidebar/tab-strip behavior a wider viewport still gets.
"""

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event


def _accel(accel_id: str) -> dict:
    """A real `Accelerator` event for `accel_id` -- the chord path
    `keymap.COMMANDS` registers, same shape `test_navigation.py`'s own
    `_accel` helper builds."""
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def test_80x24_fits_at_least_15_file_rows(tmp_path):
    for i in range(30):
        (tmp_path / f"file{i:02d}.txt").touch()
    fm = FileManager(tmp_path, width=80, height=24, sections=[])
    _open_root_tab(fm)

    screen = fm.app.screen()
    shown = sum(1 for i in range(30) if f"file{i:02d}.txt" in screen)
    assert shown >= 15, f"only {shown} file rows fit at 80x24:\n{screen}"


def test_status_line_has_counts_and_free_space_not_debug_noise(tmp_path):
    for i in range(5):
        (tmp_path / f"file{i:02d}.txt").touch()
    fm = FileManager(tmp_path, width=80, height=24, sections=[])
    _open_root_tab(fm)

    screen = fm.app.screen()
    assert "items" in screen, f"no item count on the status line:\n{screen}"
    assert "available" in screen, f"no free-space figure on the status line:\n{screen}"
    assert "%" not in screen, f"sidebar-ratio percentage still on screen:\n{screen}"
    assert "tab 1/1" not in screen, f"tab N/M debug noise still on screen:\n{screen}"


def test_sidebar_auto_hides_narrow_and_shows_wide(tmp_path):
    (tmp_path / "alpha").mkdir()
    narrow = FileManager(tmp_path, width=80, height=24, sections=[])
    wide = FileManager(tmp_path, width=120, height=40, sections=[])

    assert narrow.sidebar_visible is False, "sidebar should auto-hide below ~100 columns"
    assert wide.sidebar_visible is True, "sidebar should show at 120 columns"

    narrow_border = next((line for line in narrow.app.screen().splitlines() if "╭" in line), None)
    wide_border = next((line for line in wide.app.screen().splitlines() if "╭" in line), None)
    assert narrow_border is not None and narrow_border.index("╭") == 1, (
        f"narrow viewport should still border the (full-width) grid pane:\n{narrow.app.screen()}"
    )
    assert wide_border is not None and wide_border.index("╭") == 1, (
        f"wide viewport should border the sidebar pane first:\n{wide.app.screen()}"
    )


def test_sidebar_still_toggles_off_and_on_while_narrow(tmp_path):
    fm = FileManager(tmp_path, width=80, height=24, sections=[])
    assert fm.sidebar_visible is False  # auto-hidden below ~100 columns

    fm._toggle_sidebar()
    assert fm.sidebar_visible is True, "toggling should still be able to show it while narrow"

    fm._toggle_sidebar()
    assert fm.sidebar_visible is False


def test_tab_strip_appears_only_once_a_second_tab_opens(tmp_path, h):
    fm = FileManager(tmp_path, width=120, height=40, sections=[])
    ui = h(fm)
    _open_root_tab(fm)

    assert ui.find_all(role="tab_bar") == [], "a one-tab window shouldn't paint a tab strip"

    fm.step(_accel("fm:accel:new_tab"))

    assert len(fm.open) == 2
    assert len(ui.find_all(role="tab_bar")) == 1, "a second tab should bring the strip back"
