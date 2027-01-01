"""System theme match, the VS Code-like palette `set_theme` overrides merge
in, the status bar's own light/dark color pairs (`StatusBarSegment` takes
explicit fg/bg, never theme-driven), and Nerd Font detection -- plus
`_styled_text`, the plain uncolored-span wrapper every view builder hands
the theme to paint.

`_ThemeMixin` is one of `FileManager`'s base classes (see `app.py`'s own
class statement); `_apply_system_theme`/`_set_theme`/`set_nerd_fonts` run
with a `self` that is a live `FileManager` instance, same as if they were
defined directly on that class. `quadrafiles.app` re-exports every public
name here; tests keep importing them from there.
"""

from __future__ import annotations

import os
import subprocess
import sys

from quadraui import InternalError


def _styled_text(text: str) -> dict:
    """One `StyledText` with a single uncolored span -- the shape tree `text`,
    data-table cells, and text_display lines all use; the theme picks colors."""
    return {"spans": [{"text": text, "fg": None, "bg": None}]}


NERD_FONTS_ENV = "QUADRAFILES_NERD_FONTS"
# Read when NERD_FONTS_ENV is unset: the variable's name before the app was renamed.
LEGACY_NERD_FONTS_ENV = "QUADRAUI_FILES_NERD_FONTS"


# Terminals known to lack the Nerd Font symbols: Apple's Terminal and the bare
# Linux console. Anywhere else the icons are assumed to paint (a Nerd Font is
# the common choice for a terminal file manager, and the plain-Unicode icons
# are one setting away), the same trade-off vimcode makes.
_NO_NERD_FONT_TERMINALS = ("apple_terminal", "linux")


def detect_nerd_fonts(
    env: dict[str, str] | None = None, *, saved: bool | None = None, platform: str | None = None
) -> bool:
    """Whether to paint Nerd Font glyphs in the terminal. A terminal can't
    report its font, so this is a policy, in order: `$QUADRAFILES_NERD_FONTS`
    (`1`/`0`) for this run; then `saved`, the remembered choice
    (`Settings.nerd_fonts`, set from View > Use Nerd Font Icons); then on,
    except on a native Windows console (Consolas/Cascadia Mono ship without the
    symbols; WSL counts as Linux and gets them) and in terminals known to
    lack them (Apple Terminal, the Linux console)."""
    env = dict(os.environ) if env is None else env
    override = env.get(NERD_FONTS_ENV, env.get(LEGACY_NERD_FONTS_ENV))
    if override is not None:
        return override.strip().lower() not in ("", "0", "false", "no", "off")
    if saved is not None:
        return saved
    if (sys.platform if platform is None else platform) == "win32":
        return False
    if env.get("GHOSTTY_RESOURCES_DIR") or env.get("KITTY_WINDOW_ID") or env.get("WEZTERM_EXECUTABLE"):
        return True
    names = [env.get("TERM_PROGRAM", "").lower()]
    term = env.get("TERM", "").lower()
    return not (names[0] in _NO_NERD_FONT_TERMINALS or term in _NO_NERD_FONT_TERMINALS)


# --- chrome: status bar -------------------------------------------------------
#
# `StatusBarSegment` requires explicit fg + bg (unlike the theme-driven
# `StyledText` spans elsewhere, `set_theme` never touches it) -- so the status
# bar needs its own light/dark pair, picked by `_apply_system_theme` from the
# same `system_theme()` read that chooses between `_VSCODE_DARK_THEME` and
# `_VSCODE_LIGHT_THEME`, stored on the instance (`self._status_fg`/`_bg`/
# `_accent`) rather than as one fixed module-level triple -- otherwise the
# band stayed dark navy regardless of the OS's light/dark preference. The
# accent foreground highlights the cursored folder's name.
_STATUS_DARK_FG = {"r": 220, "g": 220, "b": 230, "a": 255}
# One chrome colour for every non-content surface (title row, toolbar, status
# bar, headers, tab bar) and one content colour for the panes -- see
# `_VSCODE_DARK_THEME`: the palette tokens below all derive from these two, so
# a surface can't drift to its own shade.
_CHROME_DARK = (38, 38, 40)
_CONTENT_DARK = (30, 30, 30)
_CHROME_LIGHT = (243, 243, 243)
_CONTENT_LIGHT = (255, 255, 255)


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


_STATUS_DARK_BG = {"r": _CHROME_DARK[0], "g": _CHROME_DARK[1], "b": _CHROME_DARK[2], "a": 255}
_STATUS_DARK_ACCENT = {"r": 245, "g": 224, "b": 138, "a": 255}

_STATUS_LIGHT_FG = {"r": 40, "g": 40, "b": 40, "a": 255}
_STATUS_LIGHT_BG = {"r": _CHROME_LIGHT[0], "g": _CHROME_LIGHT[1], "b": _CHROME_LIGHT[2], "a": 255}
_STATUS_LIGHT_ACCENT = {"r": 0, "g": 95, "b": 184, "a": 255}

# `TreeTableControllerNode` (the list view's own grid widget, #175) has no
# row-level `decoration` the way a flat `DataTable` row did -- there is no
# wire field to ask the engine to mute a whole row's text for us, so a
# hidden-file row dims itself by stamping this explicit `fg` onto every one
# of its own cell spans instead (`views.details._tree_row_cells`), matching
# `_VSCODE_DARK_THEME`/`_VSCODE_LIGHT_THEME`'s own `"muted_fg"` hex (as RGBA,
# the `StyledSpan.fg` shape needs) rather than `Decoration::Muted`'s resolved
# color -- picked the same light/dark way `_status_colors` is.
_MUTED_DARK_FG = {"r": 157, "g": 157, "b": 157, "a": 255}
_MUTED_LIGHT_FG = {"r": 110, "g": 110, "b": 110, "a": 255}


# --- chrome: OS theme palette -------------------------------------------------
#
# `set_theme` is, like `line_height`/`chrome_line_height` in `FileManager.
# __init__`, only reachable from top-level code: it needs the same exclusive
# borrow on `QuiApp` that `_handle`/`_render` already hold for the whole
# dispatch that would invoke it, so calling it from inside one raises the
# same "already borrowed" error the module doc's reentrancy note describes
# for the overlay/OS calls -- and it is not on the `QuiApp.actions()` handle
# that works around that for those. Called once, from `__init__`, before
# `run_tui`/`run_native` ever takes over: it both "takes effect immediately
# on this app's own live backend" and is separately replayed onto whichever
# real backend a later `run_tui`/`run_native` call constructs, so one call
# there covers every backend.

# A VS Code-like palette, as a `set_theme` override merged onto whichever
# backend's own default theme -- only the handful of `Theme` fields this app's
# own chrome (tree, details grid, tabs) actually paints need a value here;
# every other field keeps the installed theme's own default. The status bar
# is NOT painted from this palette -- `StatusBarSegment` takes its own
# explicit fg/bg, so it is picked separately in `_apply_system_theme` from
# the `_STATUS_DARK_*`/`_STATUS_LIGHT_*` pair, right above.
_VSCODE_DARK_THEME = {
    "background": _hex(_CONTENT_DARK),
    # The engine paints panes/sidebar with `editor_active_background`, the
    # toolbar strip with `board_col_header_bg`: tie both to the two shared
    # colours instead of leaving the engine's own navy defaults.
    "editor_active_background": _hex(_CONTENT_DARK),
    "command_line_bg": _hex(_CONTENT_DARK),
    "board_col_header_bg": _hex(_CHROME_DARK),
    "foreground": "#d4d4d4",
    "surface_bg": _hex(_CHROME_DARK),
    "surface_fg": "#cccccc",
    "accent_bg": "#007acc",
    # Lighter than `accent_bg`, not pure white -- `Theme::focus_ring_color()`
    # (quadraui) tracks this field by default, so a stark white here paints
    # a stark white ring wherever one shows (`_FOCUS_RING_WIDTH`'s own doc
    # covers the "off by default" half; this is the "themed" half).
    "accent_fg": "#4da6ff",
    "selected_bg": "#264f78",
    "selection_bg": "#264f78",
    "hover_bg": "#2a2d2e",
    "hover_fg": "#d4d4d4",
    "header_bg": _hex(_CHROME_DARK),
    "header_fg": "#cccccc",
    "border_fg": "#3c3c3c",
    "separator": "#3c3c3c",
    "muted_fg": "#9d9d9d",
    "tab_bar_bg": _hex(_CHROME_DARK),
    "tab_active_bg": _hex(_CONTENT_DARK),
    "tab_active_fg": "#ffffff",
    "tab_inactive_fg": "#969696",
    "input_bg": "#3c3c3c",
    "scrollbar_thumb": "#424242",
    "scrollbar_track": _hex(_CONTENT_DARK),
}

_VSCODE_LIGHT_THEME = {
    "background": _hex(_CONTENT_LIGHT),
    "editor_active_background": _hex(_CONTENT_LIGHT),
    "command_line_bg": _hex(_CONTENT_LIGHT),
    "board_col_header_bg": _hex(_CHROME_LIGHT),
    "foreground": "#1e1e1e",
    "surface_bg": _hex(_CHROME_LIGHT),
    "surface_fg": "#424242",
    "accent_bg": "#005fb8",
    # Darker than `accent_bg`, not pure white -- see the dark theme's own
    # `accent_fg` doc above.
    "accent_fg": "#0b4f91",
    "selected_bg": "#add6ff",
    "selection_bg": "#add6ff",
    "hover_bg": "#e8e8e8",
    "hover_fg": "#1e1e1e",
    "header_bg": _hex(_CHROME_LIGHT),
    "header_fg": "#424242",
    "border_fg": "#c8c8c8",
    "separator": "#c8c8c8",
    "muted_fg": "#6e6e6e",
    "tab_bar_bg": _hex(_CHROME_LIGHT),
    "tab_active_bg": _hex(_CONTENT_LIGHT),
    "tab_active_fg": "#1e1e1e",
    "tab_inactive_fg": "#6e6e6e",
    "input_bg": "#ffffff",
    "scrollbar_thumb": "#c2c2c2",
    "scrollbar_track": "#f3f3f3",
}


# The focus ring (`Backend::draw_focus_ring`, keyed off `Theme::
# focus_ring_color()`, which tracks `accent_fg` above) paints around
# whichever widget holds keyboard focus. quadraui draws it on by default;
# this app turns it off by default instead, via `Style.focus_ring_width`, a
# `set_style` field -- a width of `0` is the one documented way to suppress
# a `Style` field's own drawing (same convention `border_width`/
# `backdrop_opacity` use) rather than anything keyed off focus-visibility.
# `_ThemeMixin._apply_focus_ring_style` applies it once, at startup.
_FOCUS_RING_WIDTH = 0.0


# Native only: a hairline barely lighter than the content, like Finder's list
# column dividers (the terminal keeps the stronger `separator` above, which is
# what reads as a divider on a character grid).
_NATIVE_SEPARATOR_DARK = "#2c2c2e"
_NATIVE_SEPARATOR_LIGHT = "#e4e4e4"


def _theme_overrides(dark: bool, *, native: bool = False) -> dict:
    """The VS Code-like `set_theme` override dict for `dark` -- shared by
    `_set_theme`'s direct `self.app.set_theme` call and `_dispatch`'s
    deferred `self.actions.set_theme` one, so both apply the exact same
    palette for the same flag."""
    theme = _VSCODE_DARK_THEME if dark else _VSCODE_LIGHT_THEME
    if native:
        theme = {**theme, "separator": _NATIVE_SEPARATOR_DARK if dark else _NATIVE_SEPARATOR_LIGHT}
    probe = os.environ.get("QUADRAFILES_THEME_PROBE")
    if probe:  # debugging aid: "token=#rrggbb,token=#rrggbb" merged over the palette
        theme = dict(theme)
        for pair in probe.split(","):
            token, _, value = pair.partition("=")
            if token.strip() and value.strip():
                theme[token.strip()] = value.strip()
    return theme


def os_prefers_dark() -> bool:
    """macOS: `AppleInterfaceStyle` is "Dark" in dark mode and absent in light.
    Elsewhere (no cheap portable read) dark, the app's own default."""
    import sys

    if sys.platform != "darwin":
        return True
    try:
        out = subprocess.run(
            ["defaults", "read", "-g", "AppleInterfaceStyle"], capture_output=True, text=True, timeout=2
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return True
    return out.strip().lower() == "dark"


def _status_colors(dark: bool) -> tuple[dict, dict, dict]:
    """The `(fg, bg, accent)` status-bar color triple for `dark` -- shared
    by `_set_theme` and `_dispatch`'s `SystemThemeChanged` branch, same
    reasoning as `_theme_overrides`."""
    if dark:
        return _STATUS_DARK_FG, _STATUS_DARK_BG, _STATUS_DARK_ACCENT
    return _STATUS_LIGHT_FG, _STATUS_LIGHT_BG, _STATUS_LIGHT_ACCENT


def _muted_fg_color(dark: bool) -> dict:
    """The RGBA `fg` a hidden-file row's own cell spans stamp themselves
    with for `dark` -- see `_MUTED_DARK_FG`'s own doc on why a span-level
    color stands in for `DataTable`'s old row-level `Decoration::Muted`."""
    return _MUTED_DARK_FG if dark else _MUTED_LIGHT_FG


class _ThemeMixin:
    """`FileManager`'s theme/Nerd-Font methods -- see the module doc above."""

    def _apply_system_theme(self) -> None:
        """OS theme match (C14): read the OS's light/dark preference once at
        startup and merge in the matching VS Code-like palette, and pick the
        matching status-bar colors (`StatusBarSegment` isn't theme-driven,
        see `_STATUS_DARK_FG`'s own doc). Falls back to the backend's own
        default theme and the dark status colors, both untouched, when
        `system_theme()` raises `InternalError` -- `Unsupported`, on the
        headless TUI backend with no `$COLORFGBG` set (see that method's own
        doc).

        Only ever reads the headless driver `self.app.qui` wraps before any
        run loop starts -- `run_tui()`/`run_native()` haven't moved this
        app's state onto a real terminal/window backend yet at
        construction time, so this call's own result is still only the
        TUI-only `$COLORFGBG` heuristic, not the OS's own light/dark
        preference. That is not the last word, though: once a run loop
        hands this app's state to a real terminal/window backend, every
        `SystemThemeChanged` that backend ever reports -- its own first
        read of the OS's actual preference, or a later live switch --
        reaches `_dispatch`'s matching branch, which applies it live via
        the deferred `set_theme` action (see that branch's own doc). This
        call only covers the gap before the first such event arrives, if
        the running backend ever sends one."""
        try:
            info = self.app.qui.system_theme()
        except InternalError:
            return
        self._set_theme(info["dark"])

    def _apply_native_theme(self) -> None:
        """A real native window: apply the app's own palette at startup from
        the OS light/dark setting. Without this the engine's default theme
        (a navy palette) shows through wherever the app paints no colour of
        its own, because no `SystemThemeChanged` ever arrives to apply it
        (the headless `system_theme()` read in `_apply_system_theme` raises).
        Top-level only, like `_set_theme`; a later live OS switch still comes
        through `_dispatch`'s `SystemThemeChanged` branch."""
        dark = os_prefers_dark()
        self._set_theme(dark)  # headless engine + the app's own status/muted colours
        # ...and the live window's engine, which a top-level `set_theme` does not
        # reach: the deferred action is applied on its first dispatch.
        self.actions.set_theme(_theme_overrides(dark, native=True))

    def _set_theme(self, dark: bool) -> None:
        """Merge in the VS Code light/dark palette and pick the matching
        status-bar colors for `dark`, by calling `self.app.qui.set_theme`
        directly (`App` itself has no `set_theme` of its own). Only safe
        to call from top-level code holding no handler-dispatch borrow on
        `self.app.qui` -- i.e. from `__init__` itself, before any run loop
        starts. `_dispatch`'s `SystemThemeChanged` branch cannot reach
        this (the same reentrant-borrow restriction the module doc
        describes for every other `QuiApp` call made mid-dispatch); it
        queues the equivalent change through the deferred
        `self.actions.set_theme` instead."""
        self.app.qui.set_theme(_theme_overrides(dark))
        self._status_fg, self._status_bg, self._status_accent = _status_colors(dark)
        self._muted_fg = _muted_fg_color(dark)

    def _apply_focus_ring_style(self) -> None:
        """Suppress the focus ring by default (`_FOCUS_RING_WIDTH`'s own
        doc). Called once, from `__init__`, same top-level-only story as
        `_set_theme` -- but unlike that method, not gated on
        `_apply_system_theme`'s `system_theme()` read succeeding: this
        app's own light/dark palette is skipped when that call raises
        `InternalError` (no OS preference to read), and suppressing the
        ring should not be skipped along with it."""
        self.app.qui.set_style({"focus_ring_width": _FOCUS_RING_WIDTH})

    def set_nerd_fonts(self, enabled: bool) -> None:
        """Paint codicon glyphs (sidebar places, row markers) instead
        of their plain fallbacks. Top-level only, like `_set_theme` -- call
        before `run_tui()`; quadraui replays it onto the real terminal
        backend. Native backends bundle the codicon font and need no call."""
        self.app.qui.set_nerd_fonts(enabled)
        self._nerd_fonts_enabled = self.app.qui.nerd_fonts_enabled()
