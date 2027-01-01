"""T3b black-box tests: OS-theme match, the global keybindings, notifications,
and the overlay guard -- driven headlessly through `FileManager.step`, same
as the other suites (see `app.py`'s module doc).
"""

from conftest import activate_child as _activate_child

from quadraui import InvalidDescriptorError

from quadrafiles import FileManager, ops
from quadrafiles.app import DELETE_KEY, DOWN_KEY, ENTER_KEY, QuiApp, _key_event

F2_KEY = {"Named": {"F": 2}}
CTRL_F_EVENT = {
    "KeyPressed": {
        "key": {"Char": "f"},
        "modifiers": {"shift": False, "ctrl": True, "alt": False, "meta": False},
        "repeat": False,
    }
}


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


# --- OS theme match -----------------------------------------------------


def test_dark_system_theme_paints_the_vscode_dark_palette(sample_tree, monkeypatch):
    monkeypatch.setenv("COLORFGBG", "15;0")  # light-on-dark -> system is dark
    fm = FileManager(sample_tree, width=60, height=20)
    assert fm.app.qui.theme()["background"] == {"r": 30, "g": 30, "b": 30, "a": 255}
    # Prove it actually painted, not just that `theme()` reads the override
    # back (`cell_colors`'s own doc): cell (12, 10) sits inside the
    # details grid, below `sample_tree`'s own three rows, so it's plain
    # theme-driven background with nothing else painted over it at this
    # width/height.
    _fg, bg = fm.app.qui.cell_colors(12, 10)
    assert bg == (30, 30, 30), f"background not repainted dark: {bg}"


def test_light_system_theme_paints_the_vscode_light_palette(sample_tree, monkeypatch):
    monkeypatch.setenv("COLORFGBG", "0;15")  # dark-on-light -> system is light
    fm = FileManager(sample_tree, width=60, height=20)
    assert fm.app.qui.theme()["background"] == {"r": 255, "g": 255, "b": 255, "a": 255}
    _fg, bg = fm.app.qui.cell_colors(12, 10)
    assert bg == (255, 255, 255), f"background not repainted light: {bg}"


def test_unsupported_system_theme_falls_back_to_the_backend_default(sample_tree, monkeypatch):
    """No `$COLORFGBG` -- `system_theme()` raises `Unsupported` (e.g. a TUI
    session outside any terminal that sets it) -- leaves the installed
    theme's own default untouched rather than raising out of `__init__`."""
    monkeypatch.delenv("COLORFGBG", raising=False)
    fm = FileManager(sample_tree, width=60, height=20)
    assert fm.app.qui.theme()["background"] not in (
        {"r": 30, "g": 30, "b": 30, "a": 255},
        {"r": 255, "g": 255, "b": 255, "a": 255},
    )


def test_light_theme_status_bar_colors_differ_from_dark(sample_tree, monkeypatch):
    """The status bar isn't painted from `set_theme`'s palette (it needs its
    own explicit fg/bg) -- `_apply_system_theme` must still pick a light
    pair for it under a light OS theme, not leave it on the dark triple
    regardless. Checked on the painted bottom-left status cell, same
    `cell_colors` proof-of-paint `test_dark_system_theme_...` uses above."""
    monkeypatch.setenv("COLORFGBG", "15;0")  # system is dark
    dark = FileManager(sample_tree, width=60, height=20)
    _fg_dark, bg_dark = dark.app.qui.cell_colors(0, 19)

    monkeypatch.setenv("COLORFGBG", "0;15")  # system is light
    light = FileManager(sample_tree, width=60, height=20)
    _fg_light, bg_light = light.app.qui.cell_colors(0, 19)

    assert bg_dark != bg_light, f"status bar background didn't change: {bg_dark}"
    assert light._status_bg == {"r": 243, "g": 243, "b": 243, "a": 255}
    assert dark._status_bg == {"r": 38, "g": 38, "b": 40, "a": 255}


SYSTEM_THEME_CHANGED_TO_LIGHT = {
    "SystemThemeChanged": {
        "dark": False,
        "accent": None,
        "high_contrast": False,
        "reduce_motion": False,
    }
}


def test_system_theme_changed_event_repaints_the_body_and_status_bar(sample_tree, monkeypatch):
    """A `SystemThemeChanged` event (dark -> light) swaps the VS Code
    palette and the status-bar triple, proved the same way the startup
    dark/light tests above do: the painted body cell (theme-driven) and
    the painted status-bar cell (not theme-driven, picked separately --
    see `_STATUS_DARK_FG`'s own doc) both actually repaint, not just
    `fm.app.qui.theme()`'s/`fm._status_bg`'s own readback."""
    monkeypatch.setenv("COLORFGBG", "15;0")  # system starts dark
    fm = FileManager(sample_tree, width=60, height=20)
    _fg, body_bg_before = fm.app.qui.cell_colors(12, 1)
    _fg, status_bg_before = fm.app.qui.cell_colors(0, 19)
    assert fm.app.qui.theme()["background"] == {"r": 30, "g": 30, "b": 30, "a": 255}

    fm.step(SYSTEM_THEME_CHANGED_TO_LIGHT)

    assert fm.app.qui.theme()["background"] == {"r": 255, "g": 255, "b": 255, "a": 255}
    assert fm._status_bg == {"r": 243, "g": 243, "b": 243, "a": 255}
    _fg, body_bg_after = fm.app.qui.cell_colors(12, 1)
    _fg, status_bg_after = fm.app.qui.cell_colors(0, 19)
    assert body_bg_after != body_bg_before, "body didn't repaint light"
    assert status_bg_after != status_bg_before, "status bar didn't repaint light"


def test_system_theme_changed_applies_live_through_the_real_run_loop(sample_tree, monkeypatch):
    """The acceptance bar for F4b: unlike `fm.step()` above (which calls
    `QuiApp.step()` itself from top-level code), this drives the app through
    `QuiApp.run()` -- the same queued-event/deferred-action pump `run_tui()`'s
    and `run_native()`'s own loops use internally (see `run`'s own doc) --
    with no call back to top-level code in between. `_dispatch`'s
    `SystemThemeChanged` branch must queue the palette switch on the
    deferred `self.actions.set_theme` handle rather than calling
    `self.app.qui.set_theme()` directly (which `run`'s internal dispatch would
    reject as a reentrant borrow), so this is the one path that actually
    proves a real `run_tui()`/`run_native()` session -- which never hands
    control back to this app's own top-level code -- repaints live on a
    real OS theme switch."""
    monkeypatch.setenv("COLORFGBG", "15;0")  # system starts dark
    fm = FileManager(sample_tree, width=60, height=20)
    assert fm.app.qui.theme()["background"] == {"r": 30, "g": 30, "b": 30, "a": 255}
    _fg, body_bg_before = fm.app.qui.cell_colors(12, 1)
    _fg, status_bg_before = fm.app.qui.cell_colors(0, 19)

    fm.app.push_event(SYSTEM_THEME_CHANGED_TO_LIGHT)
    still_running = fm.app.run(max_steps=1)

    assert still_running
    assert fm.app.qui.theme()["background"] == {"r": 255, "g": 255, "b": 255, "a": 255}
    assert fm._status_bg == {"r": 243, "g": 243, "b": 243, "a": 255}
    _fg, body_bg_after = fm.app.qui.cell_colors(12, 1)
    _fg, status_bg_after = fm.app.qui.cell_colors(0, 19)
    assert body_bg_after != body_bg_before, "body didn't repaint light"
    assert status_bg_after != status_bg_before, "status bar didn't repaint light"


# --- focus ring -----------------------------------------------------------


def test_focus_ring_is_off_by_default(sample_tree):
    """`Style.focus_ring_width` must come up at `0` regardless of whether
    the OS theme read succeeds -- see `_apply_focus_ring_style`'s own doc
    on why this isn't folded into `_set_theme`."""
    fm = FileManager(sample_tree, width=60, height=20)
    assert fm.app.qui.style()["focus_ring_width"] == 0


def test_focus_ring_is_off_by_default_even_without_a_system_theme(sample_tree, monkeypatch):
    """Same as above, but with `system_theme()` unsupported (no
    `$COLORFGBG`) -- the one path where `_set_theme` itself never runs."""
    monkeypatch.delenv("COLORFGBG", raising=False)
    fm = FileManager(sample_tree, width=60, height=20)
    assert fm.app.qui.style()["focus_ring_width"] == 0


def test_dark_theme_accent_fg_is_not_stark_white(sample_tree, monkeypatch):
    """`Theme::focus_ring_color()` (quadraui) tracks `accent_fg` by default,
    so painting it pure white would paint a stark white ring wherever one
    ever shows -- this app's own palette must pick something themed
    instead, even with the ring off by default (a future per-widget
    override, or a user turning it back on, should not land back on
    white)."""
    monkeypatch.setenv("COLORFGBG", "15;0")  # system is dark
    fm = FileManager(sample_tree, width=60, height=20)
    assert fm.app.qui.theme()["accent_fg"] != {"r": 255, "g": 255, "b": 255, "a": 255}


def test_light_theme_accent_fg_is_not_stark_white(sample_tree, monkeypatch):
    monkeypatch.setenv("COLORFGBG", "0;15")  # system is light
    fm = FileManager(sample_tree, width=60, height=20)
    assert fm.app.qui.theme()["accent_fg"] != {"r": 255, "g": 255, "b": 255, "a": 255}


# --- keybindings (C15) ---------------------------------------------------


def test_ctrl_f_accelerator_opens_the_search_box(sample_tree):
    fm = FileManager(sample_tree)
    fm.step(CTRL_F_EVENT)
    assert fm.edit_mode == "search"  # Finder's Find (#56); `/` is the live filter
    assert "⌕ ▏" in fm.app.screen()  # the address bar's field has the keyboard


def test_f2_accelerator_opens_the_rename_box_for_the_cursored_folder(sample_tree):
    fm = FileManager(sample_tree)
    fm.step(_key_event(DOWN_KEY))  # cursor onto "alpha"
    fm.step(_key_event(F2_KEY))
    assert fm.edit_mode == "rename"
    assert fm.rename_target is not None and fm.rename_target.name == "alpha"
    assert "Rename" in fm.app.screen()


def test_registered_accelerators_are_ignored_while_the_edit_box_is_open(sample_tree):
    """An accelerator firing mid-edit must not reroute the box onto a
    different target, and must not leak its own key into the buffer either
    -- same suppression the equivalent plain key already gets from
    `_handle_edit_key` (see `ACCELERATORS`'s own doc)."""
    fm = FileManager(sample_tree)
    fm.step(_key_event(ENTER_KEY))  # open the root folder as a details tab
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(F2_KEY))  # start renaming the cursored node
    renaming = fm.rename_target
    text_before = fm.edit_text
    assert fm.edit_mode == "rename"

    fm.step(CTRL_F_EVENT)  # must not switch the box into "filter" mid-rename

    assert fm.edit_mode == "rename"
    assert fm.rename_target is renaming
    assert fm.edit_text == text_before, "the ctrl+f chord must not have landed as a typed 'f'"
    assert "f" not in fm.filter_text


def test_typing_a_bare_f_into_the_open_search_box_is_not_swallowed(sample_tree):
    """Only the *chord* `ctrl+f`/`cmd+f` is a registered global accelerator
    (see `ACCELERATORS`'s own doc) -- a bare `f` keystroke must still reach
    the Find box (#56) as ordinary typed text once it's open."""
    fm = FileManager(sample_tree)
    fm.step(CTRL_F_EVENT)  # open the Find box
    assert fm.edit_mode == "search"

    fm.step(_key_event({"Char": "f"}))

    assert fm.edit_text == "f"


def test_accelerator_registration_rejecting_one_chord_does_not_raise(sample_tree, monkeypatch):
    """A backend that rejects a chord it doesn't recognize (`cmd+f` off
    macOS, say) must not take `FileManager.__init__` down with it, and must
    not stop the rest of the list from registering either."""
    original = QuiApp.register_accelerator

    def flaky(self, descriptor):
        if descriptor["id"] == "fm:accel:search_cmd":
            raise InvalidDescriptorError("this backend doesn't know this chord")
        return original(self, descriptor)

    monkeypatch.setattr(QuiApp, "register_accelerator", flaky)

    fm = FileManager(sample_tree)  # must not raise

    # The other accelerators registered fine despite the one rejection.
    fm.step(CTRL_F_EVENT)
    assert fm.edit_mode == "search"


# --- layout spacing --------------------------------------------------------


def test_body_padding_shifts_the_trees_own_border_right_on_tui(tmp_path):
    """`fm:split`'s left-edge `padding` rounds up to exactly one whole TUI
    column (`_quantise_cols`'s own doc, against `_PANE_PADDING_PX`). With
    no divider in play on that edge, the unambiguous proof is the tree's
    own `TreeStyle.bordered` border: it paints its top-left corner at
    column 0 with no padding, so a column-1 corner here fails hard without
    the padding key, unlike a column-count assertion a rounding difference
    in the rasteriser could satisfy by coincidence."""
    (tmp_path / "alpha").mkdir()
    fm = FileManager(tmp_path, width=80, height=20)

    screen = fm.app.screen()
    border_line = next((line for line in screen.splitlines() if "╭" in line), None)
    assert border_line is not None, f"no tree border corner painted on screen:\n{screen}"
    assert border_line.index("╭") == 1, (
        f"tree border corner didn't shift right by fm:split's padding:\n{border_line!r}"
    )


# --- overlay guard --------------------------------------------------------


def test_delete_and_f2_accelerators_are_dropped_while_the_confirm_dialog_is_open(sample_tree, monkeypatch):
    """Pressing `Delete` again while the trash-confirm dialog is already up
    must not overwrite `_delete_target` and queue a second dialog; `F2`
    must not open a rename box behind it either. `SKIP_DELETE_CONFIRM`
    (#91) already skips the dialog outright on this suite's own host --
    force it back on, the only way left to reach the guard this test is
    actually about."""
    monkeypatch.setattr(ops, "SKIP_DELETE_CONFIRM", False)
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")

    fm.step(_key_event(DELETE_KEY))
    target = fm._delete_target
    assert target is not None and target.name == "readme.txt"

    fm.step(_key_event(DELETE_KEY))  # re-entry attempt
    assert fm._delete_target is target, "a second Delete must not touch the pending target"

    fm.step(_key_event(F2_KEY))  # would open a rename box behind the dialog
    assert fm.edit_mode is None, "F2 must not open a rename box while the dialog is open"
    assert fm.rename_target is None

    screen = fm.app.screen()
    assert ops.DELETE_VERB in screen and "readme.txt" in screen


# --- notifications ---------------------------------------------------------


def test_completed_trash_sends_a_notification_without_raising(sample_tree):
    """Fire-and-forget (see `send_notification`'s own doc): there's nothing
    to assert on besides "the whole delete flow still completes"."""
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")

    fm.step(_key_event(DELETE_KEY))
    fm.step(_key_event(ENTER_KEY))  # confirm the default "Delete" button

    assert not (sample_tree / "readme.txt").exists()


def test_rename_box_shows_a_hint_on_how_to_confirm_or_cancel(tmp_path):
    """The rename box lives on the status bar's row, away from the file; it
    says what it is and how to leave it."""
    (tmp_path / "a.txt").write_text("x")
    fm = FileManager(tmp_path, width=100, height=20, settings_path=tmp_path / "settings.json")
    fm.step(_key_event(DOWN_KEY))
    fm.step(_key_event(F2_KEY))
    last = fm.app.screen().splitlines()[-1]
    assert "Rename: a.txt" in last
    assert "Enter to confirm, Esc to cancel" in last
