"""Black-box coverage for the address row's own `‹`/`›` Back/Forward
buttons -- the mouse path Back/Forward have now that there is no toolbar
row to carry them -- plus the X1/X2 mouse buttons, which reach the same
two actions from anywhere in the window, not just the address row."""

from conftest import activate_child as _activate_child

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event


def _modifiers() -> dict:
    return {"shift": False, "ctrl": False, "alt": False, "cmd": False}


def _mouse_down(fm: FileManager, button: str, x: float, y: float) -> None:
    """A bare `MouseDown` for `button` at `(x, y)` -- no matching `MouseUp`
    needed, since X1/X2 fire straight off the press (`app.py`'s own
    `_dispatch` doc on why: a real five-button mouse's side buttons are
    a momentary click, same as Back/Forward already are everywhere else
    they appear in this app)."""
    fm.step({"MouseDown": {"position": {"x": x, "y": y}, "button": button, "modifiers": _modifiers()}})


def test_clicking_the_back_button_returns_to_the_previous_folder(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)
    _activate_child(fm, "alpha")
    assert fm.cursor.name == "alpha"

    ui.click_text("‹")

    assert fm.cursor.path == sample_tree


def test_the_back_button_is_dimmed_with_no_history(sample_tree, h, monkeypatch):
    # Pin the system theme: with no `$COLORFGBG` (a bare CI runner) the app
    # never applies its own palette, so the engine's default muted colour
    # paints instead of `fm._muted_fg`; a terminal that sets it hides that.
    monkeypatch.setenv("COLORFGBG", "15;0")
    fm = FileManager(sample_tree, width=120, height=30)
    ui = h(fm)

    x, y = ui.locate_all("‹")[0]
    fg, _bg = fm.app.qui.cell_colors(int(x), int(y))
    muted = fm._muted_fg
    assert fg == (muted["r"], muted["g"], muted["b"]), (
        "the back button should paint dimmed with nothing to go back to"
    )

    # Dimmed also means not clickable: nothing to go back to, so this must
    # not raise or silently navigate anywhere.
    ui.click_text("‹")
    assert fm.cursor.path == sample_tree


def test_a_mouse_down_with_button_x1_goes_back_from_anywhere_in_the_window(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    h(fm)
    _activate_child(fm, "alpha")
    assert fm.cursor.name == "alpha"

    # Deep inside the details grid, nowhere near the address row's own
    # `‹`/`›` buttons -- the whole point of X1 is that it doesn't need
    # the pointer anywhere specific.
    _mouse_down(fm, "X1", 40.0, 15.0)

    assert fm.cursor.path == sample_tree


def test_a_mouse_down_with_button_x2_goes_forward(sample_tree, h):
    fm = FileManager(sample_tree, width=120, height=30)
    h(fm)
    _activate_child(fm, "alpha")
    fm._go_back()
    assert fm.cursor.path == sample_tree

    _mouse_down(fm, "X2", 40.0, 15.0)

    assert fm.cursor.name == "alpha"


def test_no_extra_row_is_added_at_80x24(tmp_path):
    for i in range(30):
        (tmp_path / f"file{i:02d}.txt").touch()
    fm = FileManager(tmp_path, width=80, height=24, sections=[])
    fm.step(_key_event(ENTER_KEY))

    screen = fm.app.screen()
    shown = sum(1 for i in range(30) if f"file{i:02d}.txt" in screen)
    assert shown >= 15, f"only {shown} file rows fit at 80x24 with the nav buttons added:\n{screen}"
    assert "‹" in screen and "›" in screen, f"nav buttons missing from the address row:\n{screen}"
