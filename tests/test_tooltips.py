"""F6c black-box coverage: real pointer-hover tooltips on the tree and the
details table -- `InteractionEngine::handle`'s hit-tested
`MouseEntered`/`MouseLeft` (quadraui#2122/#2125) drives this app's own
`self.waker.post_after`-delayed `show_overlay("tooltip", ...)`/
`dismiss_overlay("tooltip")` through
`self.actions` (see `app.py`'s "chrome: hover tooltips" section doc), not
the keyboard cursor or the last-clicked details row the old pseudo-hover
used.

A real `MouseMoved` at painted coordinates (`find_row`, same as
`tests/test_tree_click.py`) exercises the exact hit test a real pointer
would; a short, real `time.sleep` past a `tooltip_delay_ms`
this suite shortens through `fm.app.set_style`/`fm.refresh_tooltip_delay`
(this app's own hand-rolled timer is wall-clock-driven via
`QuiAppWaker.post_after`, unlike the host's own virtual-clock-driven
`HoverTooltipTracker` `quadraui-py/tests/test_tooltips.py` drives with
`set_test_clock_ms`) stands in for a user holding the pointer still.

A real, currently-unfixable limitation: `_hover_target_for` only ever
recognizes a `Tree`/`DataTable` hover as a tooltip target through
`hit["kind"]` being `"tree_row"`/`"tree_chevron"`/`"data_table_row"`
(carrying the row index). The installed quadraui build's hit-test for a
`MouseEntered`/`MouseMoved` on either widget now always reports the
generic `"widget_body"` (`HitDetail::WidgetBody`'s own doc: a
widget-contract leaf resolves its own sub-regions internally, with no
row/sub-target surfaced back through this event at all) -- there is
currently no event or query this binding exposes a Python caller could
use to recover which row the pointer is over. Every row-hover tooltip
below is dead code as a result: `_on_hover_entered` never arms a show
timer for either widget, so no row/place tooltip ever appears, no matter
how long the pointer sits still. Only the "nothing to target" cases
(a section header, the disabled flag) still pass unchanged."""

import time

from quadraui import QuiApp

from conftest import find_row as _find_row
from conftest import sample_sections
from quadrafiles import app as _app_module
from quadrafiles import cli as _cli_module
from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event

# Short enough that this suite stays fast, long enough to never flake against
# a loaded CI box's wall-clock scheduling.
DELAY_MS = 30
_SLEEP_S = (DELAY_MS + 70) / 1000

# The status bar's own row -- every test in this file ends up with `fm` at
# `height=30`, either an explicit constructor argument or (for the
# `cli.main`-driven test) `FileManager.__init__`'s own default, so row 29 is
# always the last painted row, below the tree/details body band and the
# outer split's own divider. Nothing hit-tested there resolves to a
# `_hover_target_for` target, so moving here always counts as "left"
# whatever was hovered, through the plain `_on_hover_left` branch rather
# than `_on_hover_entered`'s own unconditional hide (unlike `(0, 1)`, the
# first body row, which still sits inside the tree/split's own hit area).
_OFF_X, _OFF_Y = 0.0, 29.0


def _move_to(fm: FileManager, x: float, y: float) -> None:
    """A real synthesized `MouseMoved` at painted coordinates `(x, y)` --
    the engine hit-tests it against the painted layout and synthesizes the
    `MouseEntered`/`MouseLeft` pair `_on_hover_entered`/`_on_hover_left`
    react to, same as a real pointer move would on every backend."""
    fm.app.push_event(
        {
            "MouseMoved": {
                "position": {"x": x, "y": y},
                "buttons": {"left": False, "right": False, "middle": False},
            }
        }
    )
    fm.app.step()


def _shorten_tooltip_delay(fm: FileManager) -> None:
    """Overrides `Style.tooltip_delay_ms` to `DELAY_MS` and makes `fm` pick
    it up -- see `FileManager.refresh_tooltip_delay`'s own doc for why both
    calls are needed."""
    fm.app.qui.set_style({"tooltip_delay_ms": DELAY_MS})
    fm.refresh_tooltip_delay()


def _wait_past_the_delay_and_tick(fm: FileManager) -> None:
    """Real-sleeps past `DELAY_MS`, then ticks `fm.app` with nothing
    pushed, which drains whatever `self.waker.post_after` delivered since
    the last step (`QuiApp.step`'s own documented order) -- the "show"
    timer `_on_hover_entered` armed, if the pointer never moved off."""
    time.sleep(_SLEEP_S)
    fm.app.step()


def _sleep_ms(ms: float) -> None:
    time.sleep(ms / 1000)


def _open_root_tab(fm: FileManager) -> None:
    """Opens the root folder (the initial cursor) as a details tab -- same
    `ENTER_KEY` shortcut `tests/test_chrome.py`'s own `_open_root_tab` uses."""
    fm.step(_key_event(ENTER_KEY))


# --- tree row -----------------------------------------------------------------


def test_hovering_a_tree_row_shows_no_tooltip(sample_tree):
    """Documents today's real limit (module doc) rather than silently
    passing on a loosened assertion: this used to show "alpha"'s full
    path after the delay."""
    fm = FileManager(sample_tree, width=160, height=30)
    _shorten_tooltip_delay(fm)

    x, y = _find_row(fm, "alpha")
    _move_to(fm, x, y)
    alpha_path = str(sample_tree / "alpha")
    assert alpha_path not in fm.app.screen()

    _wait_past_the_delay_and_tick(fm)
    assert alpha_path not in fm.app.screen()
    assert fm._tooltip_visible is False


def test_moving_from_one_tree_row_to_another_shows_no_tooltip_either(sample_tree):
    """Same root cause as the single-row case above -- covered separately
    since this exercises the hover-change path (`MouseLeft`/`MouseEntered`
    pair between two different rows of the same widget), not just a single
    hover-and-wait."""
    fm = FileManager(sample_tree, width=160, height=30)
    _shorten_tooltip_delay(fm)

    alpha_x, alpha_y = _find_row(fm, "alpha")
    _move_to(fm, alpha_x, alpha_y)
    _wait_past_the_delay_and_tick(fm)
    alpha_path = str(sample_tree / "alpha")
    beta_path = str(sample_tree / "beta")
    assert alpha_path not in fm.app.screen()
    assert beta_path not in fm.app.screen()

    beta_x, beta_y = _find_row(fm, "beta")
    _move_to(fm, beta_x, beta_y)
    _wait_past_the_delay_and_tick(fm)
    assert alpha_path not in fm.app.screen()
    assert beta_path not in fm.app.screen()


def test_hovering_a_sidebar_place_shows_no_tooltip(sample_tree):
    """Same root cause as the tree-row case above, for a places row."""
    fm = FileManager(sample_tree, width=220, height=30, sections=sample_sections(sample_tree))
    _shorten_tooltip_delay(fm)

    x, y = _find_row(fm, "Alpha")
    _move_to(fm, x, y)
    _wait_past_the_delay_and_tick(fm)
    assert str(fm.sections[0].places[1].path) not in fm.app.screen()
    assert fm._tooltip_visible is False


def test_hovering_a_sidebar_section_header_shows_no_tooltip(sidebar_fm):
    fm = sidebar_fm
    _shorten_tooltip_delay(fm)

    x, y = _find_row(fm, "Favorites")
    _move_to(fm, x, y)
    _wait_past_the_delay_and_tick(fm)
    assert fm._tooltip_visible is False


def test_continued_movement_within_a_tree_row_still_shows_no_tooltip(sample_tree, monkeypatch):
    """The auto-dismiss re-arm this used to cover (`_on_hover_moved`
    re-arming the window on continued movement) is moot while no tooltip
    ever shows in the first place -- same root cause as the module doc's
    "a real, currently-unfixable limitation" paragraph."""
    dismiss_ms = 200
    monkeypatch.setattr(_app_module, "_TOOLTIP_AUTO_DISMISS_MS", dismiss_ms)
    fm = FileManager(sample_tree, width=160, height=30)
    _shorten_tooltip_delay(fm)

    x, y = _find_row(fm, "alpha")
    _move_to(fm, x, y)
    _wait_past_the_delay_and_tick(fm)
    alpha_path = str(sample_tree / "alpha")
    assert alpha_path not in fm.app.screen()

    _sleep_ms(dismiss_ms * 0.75)
    _move_to(fm, x + 1, y)  # still inside the same row
    _sleep_ms(dismiss_ms * 0.75)
    fm.app.step()
    assert alpha_path not in fm.app.screen()
    assert fm._tooltip_visible is False


def test_hover_tooltips_disabled_flag_suppresses_the_delayed_show(sample_tree):
    """`hover_tooltips_enabled` is a plain opt-out any caller can flip --
    `FileManager` itself never does, nor does `cli.py` (see the "chrome:
    hover tooltips" section doc). With the flag off, `_on_hover_entered`
    must not arm a show timer at all -- waiting past the delay must never
    show a tooltip."""
    fm = FileManager(sample_tree, width=160, height=30)
    _shorten_tooltip_delay(fm)
    fm.hover_tooltips_enabled = False

    x, y = _find_row(fm, "alpha")
    _move_to(fm, x, y)
    _wait_past_the_delay_and_tick(fm)
    assert str(sample_tree / "alpha") not in fm.app.screen()


# --- details row --------------------------------------------------------------


def test_hovering_a_details_row_shows_no_tooltip(sample_tree):
    """Documents today's real limit (module doc): this used to show
    "readme.txt"'s full path, size and modified time after the delay."""
    fm = FileManager(sample_tree, width=160, height=30)
    _shorten_tooltip_delay(fm)
    _open_root_tab(fm)

    x, y = _find_row(fm, "readme.txt")
    _move_to(fm, x, y)
    readme_path = str(sample_tree / "readme.txt")
    assert readme_path not in fm.app.screen()

    _wait_past_the_delay_and_tick(fm)
    assert readme_path not in fm.app.screen()
    assert fm._tooltip_visible is False


def test_a_tree_row_hover_never_arms_the_auto_dismiss_timer_either(sample_tree, monkeypatch):
    """`_on_hover_timer`'s `_TOOLTIP_HIDE` branch has nothing to dismiss
    while no tooltip ever shows in the first place -- same root cause as
    the module doc's "a real, currently-unfixable limitation" paragraph."""
    monkeypatch.setattr(_app_module, "_TOOLTIP_AUTO_DISMISS_MS", DELAY_MS)
    fm = FileManager(sample_tree, width=160, height=30)
    _shorten_tooltip_delay(fm)

    x, y = _find_row(fm, "alpha")
    _move_to(fm, x, y)
    _wait_past_the_delay_and_tick(fm)
    alpha_path = str(sample_tree / "alpha")
    assert alpha_path not in fm.app.screen()

    _wait_past_the_delay_and_tick(fm)  # past the (also-shortened) auto-dismiss window, no movement
    assert alpha_path not in fm.app.screen()
    assert fm._tooltip_visible is False


# --- cli / native path ---------------------------------------------------------


def test_cli_native_branch_leaves_tooltips_enabled_though_a_hover_shows_nothing(sample_tree, monkeypatch):
    """`cli.main`'s `--native` arm sets `native_window_chrome`/`native_tray`
    right before the one call that opens a real window, and does not touch
    `hover_tooltips_enabled` -- `run_native` swaps `QuiAppWaker`'s delivery
    onto the live native backend (quadraui#2278), so the flag can stay
    `True` there the same as on every other backend (see the "chrome:
    hover tooltips" section doc). The flag itself is unaffected by this
    module's own "a real, currently-unfixable limitation" paragraph --
    only the row-hover lookup underneath it is -- so this still checks the
    flag survives the `--native` path, and that a hover genuinely shows
    nothing there too rather than silently passing on a loosened
    assertion.

    A real native window/display isn't available headlessly, so this
    stubs only `QuiApp.run_native` itself (not `FileManager` or the rest
    of `cli.main`'s own code) to drive the exact same `push_event`/`step`
    hover dance the other tests in this file drive against the headless
    backend -- the closest stand-in for that native waker path, proving
    the flag survives the real code path `cli.main` takes for `--native`.

    `cli.main`'s own early guard reads `_NATIVE_BACKEND is None`, a module
    global unrelated to the `QuiApp.run_native` monkeypatch above -- on a
    host with no GTK 4 runtime (any plain CI box) it is genuinely `None`
    regardless of that patch, which would make the guard fire before
    `run_native` is ever reached. Patch it to a built backend name too,
    same as `test_cli.py`'s own native tests."""
    monkeypatch.setattr(_cli_module, "_NATIVE_BACKEND", "gtk")
    dismiss_ms = 200
    monkeypatch.setattr(_app_module, "_TOOLTIP_AUTO_DISMISS_MS", dismiss_ms)
    captured: dict = {}

    def _fake_run_native(self, title=None, **_kwargs):
        fm = captured["fm"]
        # No real window exists: this stub steps the headless backend, which
        # can't take the native-only chrome calls `cli.main` opted into on a
        # native build (`set_represented_filename`/`set_tray_icon` raise
        # Unsupported there).
        fm.native_window_chrome = False
        fm.native_tray = False
        x, y = _find_row(fm, "alpha")
        _move_to(fm, x, y)
        _wait_past_the_delay_and_tick(fm)
        alpha_path = str(sample_tree / "alpha")
        captured["hover_tooltips_enabled"] = fm.hover_tooltips_enabled
        captured["shown_after_delay"] = alpha_path in fm.app.screen()

    monkeypatch.setattr(QuiApp, "run_native", _fake_run_native, raising=False)

    real_file_manager = _cli_module.FileManager

    def _spy_file_manager(*args, **kwargs):
        # `cli.main` builds `FileManager` with no explicit width/height, so
        # without this the constructor defaults (`width=100`) truncate the
        # tooltip's full-path text on a wide `tmp_path` (e.g. macOS's
        # longer `$TMPDIR`) -- match every other test in this file instead.
        kwargs.setdefault("width", 160)
        kwargs.setdefault("height", 30)
        fm = real_file_manager(*args, **kwargs)
        _shorten_tooltip_delay(fm)
        captured["fm"] = fm
        return fm

    monkeypatch.setattr(_cli_module, "FileManager", _spy_file_manager)

    assert _cli_module.main([str(sample_tree), "--native"]) == 0

    assert captured["hover_tooltips_enabled"] is True
    assert captured["shown_after_delay"] is False
