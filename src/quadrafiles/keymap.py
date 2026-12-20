"""One command table every chord in the app comes from: an id, a label, a
handler, an enabled predicate, and the real accelerators that fire it,
tagged by which host context sends them. `app.py`'s `__init__` registers
every `Accel` here through `QuiApp.register_accelerator` (C15); `_menu_bar`
(`views/chrome.py`) reads a command's `Accel` for the resolved `context()`
back out as a menu item's own `key_equivalent`, so a menu's shortcut hint
and the chord that actually fires it can never drift apart; `app.py`'s help
overlay (`?`/F1) lists every command's own `tui` chords the same way.

Three contexts, matching the table in the issue this module was written
for: `MAC` (a `run_native()` AppKit window), `WIN_LINUX` (a `run_native()`
GTK/Win32 window), `TUI` (`run_tui()`, on every host OS -- see the module
doc's "TUI degradation" note: a terminal binds Cmd-chords itself, so the
TUI column never uses one, even on macOS). `context()` resolves from
`_NATIVE_BACKEND`, the same *built* feature flag `cli.py`/`app.py` already
read for native-only chrome decisions (`native_window_chrome`,
`native_tray`) -- not the host OS, and not which `run_*()` a caller ends up
choosing (this app has no way to know that before `register_accelerator`
needs an answer, in `__init__`, ahead of either run call). A TUI session on
an actual macOS/Windows native build therefore still shows/registers this
module's `WIN_LINUX`/`TUI`-context chords only through the ordinary lenient
registration below, same as a true `WIN_LINUX` host would -- the one
documented gap this simplification leaves is that such a session's *menu*
would still show the native-context hint text if it painted a menu bar at
all (it doesn't try to: a real terminal run never opens one).

Accelerator registration is lenient, same as it always has been in this
app (see the pre-existing `ACCELERATORS` list this module replaces): every
`Accel` below is registered unconditionally, wrapped in a backend-rejects-
this-chord `try`/`except` by the caller, regardless of which `context()`
the chord is tagged for. A real keyboard never sends a chord the active
backend doesn't understand (no physical Cmd key off macOS, no terminal
that forwards Cmd at all -- see the TUI-degradation note again), so an
inapplicable registration just never fires; `context()` only matters for
*display* (the menu's `key_equivalent`, the help overlay's TUI column) and
for the two exceptions called out on `COPY_ACCEL_ID`/`CUT_ACCEL_ID`'s own
doc.

Universal `KeyBinding` variants (`quadraui.wire.KeyBinding`'s bare
`Literal['Copy', 'Paste', 'Find', 'Close', 'Undo', 'Redo', 'Quit', ...]`
forms, confirmed against the installed build: resolve to `Ctrl+<letter>`
off a real native backend, the host's own `Cmd`/`Ctrl` convention on one)
are used wherever one fits the command's own real-world meaning -- `Copy`,
`Paste`, `Find`, `Close` (for Close Tab), `Undo`, `Redo`, `Quit`. They are
not used for `New Folder` (Finder/Explorer/Nautilus's own chord there is
Cmd/Ctrl-Shift-N, not the plain `New` a universal variant would resolve
to), `New Tab` (Cmd/Ctrl-T, not `New`'s Cmd/Ctrl-N), or `Open` (this app's
"activate the selected row", not the "show a file-open dialog" a universal
`Open` means) -- those stay per-OS `Literal` chords, matching the table the
issue this module implements wrote out cell by cell.

Seven of those eight migrated verbs (every one but `Close`, kept as its own
hand-written "Close Tab" -- see `_label_for`'s own doc) get their
`Command.label` from `_label_for`, which reads quadraui's own
`describe_key_binding` (quadraui#3505) rather than a hand-written string,
so a command's label can never drift from what the shipped `KeyBinding`
variant is documented to mean.

Commands whose feature has not landed in this app yet (multi-select/Mark,
Select All, opening the menu bar itself rather than a row's context menu)
are simply absent here, not wired to an inert chord -- see the issue's own
"Commands whose feature has not landed yet" rule. "Quick Look" (#81) is
not on that list, but it has no row here either, and never will: it is a
bare Space, and this module's own "No row here binds a bare letter, digit
or space" rule (below) still holds -- `app.py`'s `FileManager._type_select`
claims it directly instead (`FileManager._toggle_quick_look`), the same way
type-to-select itself already claims every other bare printable key.
"Cut" is *not* on that list any more either: `fm:accel:cut` below gives it
the OS-native chord off a mac-native build (Cmd-X, matching `fm:accel:
copy`'s own `cmd+c`) and the universal `ctrl+x` elsewhere -- the TUI
column uses the same `ctrl+x`, no real terminal keyboard sending a Cmd-
anything (the module's own "TUI degradation" note). `fm:accel:paste`
already handles both halves: a pending Cut moves the clipboard's own
nodes into the target folder on the next Paste instead of copying them
(`ops._OpsMixin._paste`'s own doc) -- there is no separate "Paste as
Move" command.
"Redo" is *not* on that list any more either: `fm:accel:redo` below gives
it the universal `Redo` `KeyBinding` on MAC (Finder's own Cmd-Shift-Z,
matching `fm:accel:undo`'s own `Undo` there) but a literal `ctrl+y` on
WIN_LINUX/TUI, since the universal variant resolves to Ctrl-Shift-Z off a
native backend too -- not the Ctrl-Y every other app, and this app's own
TUI column, actually use.
"Go to Folder" (#76) is *not* on that list any more: `fm:accel:goto_folder`
below gives it Finder's own Cmd-Shift-G on a mac-native build, Explorer's
own address-bar chord (Ctrl-L) off it -- the TUI column uses the same
Ctrl-L rather than a Cmd-chord no real terminal keyboard sends, per the
module's own "TUI degradation" convention the issue this table implements
spells out for this exact command. "Show hidden" (#75) is *not* on that
list any more either: `fm:accel:show_hidden` below gives it Alt-. in every
context, rather than Finder's own Cmd-Shift-. -- a terminal's Ctrl-H is Backspace
on most of them, so this app doesn't use it either. Next/Prev tab is *not*
on that list: tab switching already exists (`app.py`'s own `TabActivated`
handling, `_close_tab`'s `active_tab` bookkeeping), so `fm:accel:next_tab`/
`fm:accel:prev_tab` below just give it a chord; `fm:accel:select_tab`
wires the TUI column's Alt-1..9 the same way -- nine accelerator ids under
one `Command`, since each selects a different tab rather than stepping
one over (see that `Command`'s own doc on why its `run` is a no-op).

No row here binds a bare letter, digit or space, and none should: every
such key reaching `app.py`'s `_on_key` with the details table focused is
Finder/Explorer type-to-select, handled the same way for every folder
size by `FileManager._type_select`'s own Python buffer (see its own doc)
-- jumping the list to the first/next name starting with whatever's been
typed. Same reason `Command.tui`'s own doc gives for never claiming a
bare `Enter`/`Backspace` as a global accelerator here. A future command
that wants one of those keys needs a modifier instead, or type-to-select
loses the letter the same way the rename/filter box would lose it."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:
    from .app import FileManager

try:
    # The *built* native backend, if any -- "macos" / "gtk" / "win" / `None`
    # for a terminal-only build. Not the host OS: see the module doc.
    from quadraui._quadraui import _NATIVE_BACKEND
except ImportError:  # pragma: no cover - defensive, see `app.py`'s own doc
    _NATIVE_BACKEND = None

try:
    # quadraui#3505 (shipped `ba45d6d0`, first on PyPI as 0.21.0): the
    # engine's own short English name for a universal `KeyBinding` --
    # `describe_key_binding("Copy") == "Copy"`,
    # `describe_key_binding("MoveToTrash") == "Move to Trash"`, `None` for
    # a `Literal` chord. See `_label_for`'s own doc for why this module
    # uses it.
    from quadraui import describe_key_binding
except ImportError:  # pragma: no cover - defensive, see `_NATIVE_BACKEND` above
    describe_key_binding = None

MAC = "mac"
WIN_LINUX = "win_linux"
TUI = "tui"


def context() -> str:
    """Which column of the issue's table this process is -- re-reads
    `_NATIVE_BACKEND` fresh every call (a plain module attribute, not
    cached into anything), so a test can monkeypatch
    `quadrafiles.keymap._NATIVE_BACKEND` to simulate a host other than the
    one this interpreter actually runs on, same trick `cli.py`'s own
    `_NATIVE_BACKEND`-driven `native_window_chrome`/`native_tray` already
    rely on for the same "built feature, not host OS" reason."""
    if _NATIVE_BACKEND == "macos":
        return MAC
    if _NATIVE_BACKEND in ("gtk", "win"):
        return WIN_LINUX
    return TUI


# The universal `KeyBinding` names this table uses -- see the module doc.
# Passed to `register_accelerator`/a menu's `key_equivalent` as a bare
# string rather than wrapped in `{"Literal": ...}`.
_UNIVERSAL = frozenset({"Copy", "Cut", "Paste", "Find", "Close", "Undo", "Redo", "Quit"})

# What the installed quadraui build's own generic (non-native) renderer
# shows for each universal name -- confirmed empirically against the
# pinned build (`QuiApp.screen()` on a `menu_bar` item whose
# `key_equivalent` is that bare name) rather than guessed, since this
# module has no way to ask the engine for it outside a real render. Used
# only by `display()`, for the help overlay's own plain-text rows; a menu
# item's `key_equivalent` hands the engine the universal name itself and
# lets it render the right text for whichever backend is actually live.
_UNIVERSAL_DISPLAY = {
    "Copy": "Ctrl+C",
    # Same "Ctrl+<letter>" pattern `Copy`'s own entry already confirmed
    # empirically, not independently re-confirmed against a native build
    # (none runs headless in this environment) -- the one entry here that
    # is an assumption rather than a measurement.
    "Cut": "Ctrl+X",
    "Paste": "Ctrl+V",
    "Find": "Ctrl+F",
    "Close": "Ctrl+W",
    "Undo": "Ctrl+Z",
    # The universal `Redo` `KeyBinding` itself resolves to Ctrl+Shift+Z off
    # a native backend (`<C-S-z>` in quadraui's own `accelerator.rs`), not
    # Ctrl+Y -- `fm:accel:redo`'s own `Accel`s route WIN_LINUX/TUI through a
    # literal `ctrl+y` instead, so this entry is only ever reached if
    # something calls `display("Redo")` directly for the MAC-only universal
    # chord; kept accurate for that case rather than removed.
    "Redo": "Ctrl+Shift+Z",
    "Quit": "Ctrl+Q",
}

_MOD_NAMES = {"cmd": "Cmd", "ctrl": "Ctrl", "shift": "Shift", "alt": "Alt"}


def _label_for(universal_name: str) -> str:
    """The `Command.label` for a command whose own accelerator chord *is*
    one of `_UNIVERSAL`'s names and whose real-world label already matches
    what that chord means (`Copy`, `Cut`, `Paste`, `Find`, `Undo`, `Redo`,
    `Quit` below) -- sourced from quadraui's own `describe_key_binding`
    (quadraui#3505) instead of a hand-written string, so the label can
    never drift from what the shipped `KeyBinding` variant is documented
    to mean. `Close` is deliberately not one of these: `fm:accel:close_tab`
    means "Close Tab", not the bare "Close" `describe_key_binding` would
    give back, so that command keeps its own hand-written label (see its
    own doc for why the chord is still the bare universal `Close`). Falls
    back to `universal_name` itself if an older build has no such function
    (defensive, not expected against the pinned `pyproject.toml` version)."""
    if describe_key_binding is None:
        return universal_name
    return describe_key_binding(universal_name) or universal_name


def binding(chord: str) -> dict | str:
    """The `register_accelerator`/`key_equivalent` `"binding"` value for one
    chord string from an `Accel` -- a bare universal name verbatim, else a
    `{"Literal": ...}`."""
    return chord if chord in _UNIVERSAL else {"Literal": chord}


def display(chord: str) -> str:
    """Human-readable text for one chord -- the help overlay's own
    plain-text rows. A menu's shortcut hint never calls this: it hands the
    engine the same `binding()` value through `key_equivalent` and lets the
    engine's own renderer produce the text, which is how `Ctrl+Shift+N`/
    `Shift+Super+N`-style capitalization was confirmed in the first place."""
    if chord in _UNIVERSAL:
        return _UNIVERSAL_DISPLAY[chord]
    *mods, key = chord.split("+")
    parts = [_MOD_NAMES.get(mod, mod) for mod in mods]
    parts.append(key.upper() if len(key) == 1 else key)
    return "+".join(parts)


def _always_enabled(fm: "FileManager") -> bool:
    return True


@dataclass(frozen=True)
class Accel:
    """One real accelerator: its stable `register_accelerator` id, the
    chord or universal name that fires it, and which context(s) a real
    keyboard actually sends it in (display/menu-selection only -- see the
    module doc on why registration itself does not gate on this)."""

    id: str
    chord: str
    contexts: tuple[str, ...]


@dataclass(frozen=True)
class Command:
    """One entry in the table: `run(fm)` is what firing it does, `enabled(fm)`
    whether it should (a disabled command still shows in the help overlay,
    greyed out is a menu-item concern this app's menu does separately via
    `"disabled"`). `accelerators` are the chords this app registers with
    the engine and that a menu's `key_equivalent` points at; `tui` is the
    help overlay's own TUI-column text -- deliberately separate from
    `accelerators`, since some of it (`Enter`, `Backspace`, the
    already-registered `Delete`/`F2`) must *not* be re-registered here (an
    unmodified `Enter`/`Backspace` claimed as a global accelerator would
    steal the very keystroke the rename/filter box commits/erases with --
    see `app.py`'s own `ACCELERATORS`-equivalent doc on exactly that
    failure mode) even though it is still worth listing for `?`/F1.
    `LITERAL_CHAR_ACCEL_IDS`'s own three ids are the one deliberate
    exception: they *are* registered bare printable globals, with
    `app.py`'s `_handle` carved open to let the character through to an
    open box instead of running the command -- see that dict's own doc."""

    id: str
    label: str
    run: Callable[["FileManager"], None]
    enabled: Callable[["FileManager"], bool] = field(default=_always_enabled)
    accelerators: tuple[Accel, ...] = ()
    tui: tuple[str, ...] = ()

    def accel_for(self, ctx: str) -> Accel | None:
        """The accelerator this command fires through in context `ctx`, for
        a menu item's own `key_equivalent` -- `None` if it has none there
        (nothing to show)."""
        for accel in self.accelerators:
            if ctx in accel.contexts:
                return accel
        return None

    def tui_display(self) -> str:
        """The help overlay's own TUI-column text: every `tui` chord,
        human-formatted and comma-joined, or an em dash for a command with
        none (Forward has no bare key the way Back's `Backspace` is)."""
        return ", ".join(display(chord) for chord in self.tui) or "—"


COMMANDS: tuple[Command, ...] = (
    Command(
        "fm:accel:open",
        "Open",
        run=lambda fm: fm._open_table_selection_or_cursor(),
        accelerators=(
            Accel("fm:accel:open_mac_down", "cmd+Down", (MAC,)),
            Accel("fm:accel:open_mac_o", "cmd+o", (MAC,)),
        ),
        tui=("Enter",),
    ),
    Command(
        # #92: the TUI's own stand-in for `fm:accel:open`'s GUI default-app
        # Open when there's no GUI session around to hand it to (over SSH,
        # headless Linux) -- native already has a working default-app Open,
        # so this is TUI-only, no MAC/WIN_LINUX accelerator (the module
        # doc's "TUI degradation" rule).
        "fm:accel:open_in_editor",
        "Open in Editor",
        run=lambda fm: fm._open_in_editor(fm._delete_candidate()),
        enabled=lambda fm: fm._delete_candidate() is not None,
        accelerators=(Accel("fm:accel:open_in_editor", "ctrl+alt+e", (TUI,)),),
        tui=("ctrl+alt+e",),
    ),
    Command(
        # A subshell in the active tab's own folder on a TUI session (once
        # quadraui can suspend one for it), or the desktop's own terminal
        # app -- a separate OS window -- on native. The TUI chord is
        # `ctrl+alt+s`, not `ctrl+alt+t`: a terminal session is already
        # running inside a real terminal emulator, and `ctrl+alt+t` is the
        # "open a new terminal window" global shortcut on GNOME and
        # several other Linux desktops, so it is commonly swallowed by the
        # window manager/terminal emulator before this app's own raw-mode
        # input ever sees it. `run_native`'s own window never has that
        # problem (it isn't itself a terminal), so WIN_LINUX/MAC keep the
        # more discoverable `ctrl+alt+t`/`cmd+alt+t`. `ctrl+alt+grave`
        # (backtick) was tried first and reverted: quadraui's plus-style
        # chord parser (`accelerator.rs`) has no alias for `grave` and keeps
        # it as the literal key name `"grave"`, but a real backtick press
        # arrives as `Key::Char('`')`, so the two can never compare equal --
        # the chord was permanently dead. `ctrl+alt+s` is a plain letter
        # chord no mainstream desktop reserves, and a letter key is never
        # ambiguous the way `grave`'s multi-character name is.
        "fm:accel:open_in_terminal",
        "Open in Terminal",
        run=lambda fm: fm._open_in_terminal(),
        accelerators=(
            Accel("fm:accel:open_in_terminal_mac", "cmd+alt+t", (MAC,)),
            Accel("fm:accel:open_in_terminal_win_linux", "ctrl+alt+t", (WIN_LINUX,)),
            Accel("fm:accel:open_in_terminal_tui", "ctrl+alt+s", (TUI,)),
        ),
        tui=("ctrl+alt+s",),
    ),
    Command(
        "fm:accel:enclosing_folder",
        "Enclosing Folder",
        run=lambda fm: fm._go_up(),
        accelerators=(
            Accel("fm:accel:enclosing_folder_mac", "cmd+Up", (MAC,)),
            Accel("fm:accel:enclosing_folder_alt", "alt+Up", (WIN_LINUX, TUI)),
        ),
        # No bare `Left` here: once the grid holds real engine focus
        # (quadraui#3207), `Left` is always its own column cursor first --
        # see `app.py`'s `_on_key` doc on the same point for Up/Down/Right.
        tui=("alt+Up",),
    ),
    Command(
        "fm:accel:back",
        "Back",
        run=lambda fm: fm._go_back(),
        accelerators=(
            Accel("fm:accel:back_mac", "cmd+[", (MAC,)),
            Accel("fm:accel:back_alt", "alt+Left", (WIN_LINUX, TUI)),
            # Bare `[`, every context: registered last so `accel_for`
            # (menu/help text) still prefers `cmd+[`/`alt+Left` above --
            # see `LITERAL_CHAR_ACCEL_IDS`'s own doc for why a bare
            # printable chord is safe to register globally here, unlike
            # most of this table.
            Accel("fm:accel:back_bracket", "[", (MAC, WIN_LINUX, TUI)),
        ),
        tui=("Backspace", "alt+Left", "["),
    ),
    Command(
        "fm:accel:forward",
        "Forward",
        run=lambda fm: fm._go_forward(),
        accelerators=(
            Accel("fm:accel:forward_mac", "cmd+]", (MAC,)),
            Accel("fm:accel:forward_alt", "alt+Right", (WIN_LINUX, TUI)),
            Accel("fm:accel:forward_bracket", "]", (MAC, WIN_LINUX, TUI)),
        ),
        tui=("alt+Right", "]"),
    ),
    Command(
        "fm:accel:filter",
        "Filter",
        run=lambda fm: fm._start_filter(),
        # Bare `/`, every context -- see `LITERAL_CHAR_ACCEL_IDS`'s own doc.
        accelerators=(Accel("fm:accel:filter", "/", (MAC, WIN_LINUX, TUI)),),
        tui=("/",),
    ),
    Command(
        "fm:accel:trash",
        "Move to Trash",
        run=lambda fm: fm._request_delete_many(fm._selection_candidates()),
        enabled=lambda fm: bool(fm._selection_candidates()),
        accelerators=(
            # A standard Mac keyboard's key labelled "delete" sends
            # Backspace -- forward-Delete needs fn -- so Finder's own trash
            # chord is Cmd-Backspace, not the bare `Delete` below; listed
            # first so a MAC context's `accel_for` (the menu/help text)
            # shows it rather than `Delete`.
            Accel("fm:accel:trash_mac", "cmd+Backspace", (MAC,)),
            Accel("fm:accel:delete", "Delete", (MAC, WIN_LINUX, TUI)),
        ),
        tui=("Delete",),
    ),
    Command(
        "fm:accel:new_folder",
        "New Folder",
        run=lambda fm: fm._new_folder(),
        accelerators=(
            Accel("fm:accel:new_folder_cmd", "cmd+shift+n", (MAC,)),
            Accel("fm:accel:new_folder", "ctrl+shift+n", (WIN_LINUX,)),
            Accel("fm:accel:new_folder_f7", "F7", (TUI,)),
        ),
        tui=("F7",),
    ),
    Command(
        "fm:accel:get_info",
        "Get Info",
        run=lambda fm: fm._request_get_info_many(fm._selection_candidates()),
        enabled=lambda fm: bool(fm._selection_candidates()),
        accelerators=(
            Accel("fm:accel:get_info_cmd", "cmd+i", (MAC,)),
            # `ctrl+i` predates this table (the issue's own column for Get
            # Info is Alt-Enter, not Ctrl-I) -- kept registered under its
            # historical id for backward compatibility; `contexts=()` means
            # no menu/help-overlay column ever shows it.
            Accel("fm:accel:get_info", "ctrl+i", ()),
            Accel("fm:accel:get_info_alt_enter", "alt+Enter", (WIN_LINUX, TUI)),
        ),
        tui=("alt+Enter",),
    ),
    Command(
        "fm:accel:rename",
        "Rename",
        run=lambda fm: fm._start_rename(fm._delete_candidate()),
        enabled=lambda fm: fm._delete_candidate() is not None,
        accelerators=(Accel("fm:accel:rename", "F2", (MAC, WIN_LINUX, TUI)),),
        tui=("F2",),
    ),
    Command(
        "fm:accel:new_tab",
        "New Tab",
        run=lambda fm: fm._open(),
        accelerators=(
            Accel("fm:accel:new_tab_mac", "cmd+t", (MAC,)),
            Accel("fm:accel:new_tab", "ctrl+t", (WIN_LINUX, TUI)),
        ),
        tui=("ctrl+t",),
    ),
    Command(
        "fm:accel:close_tab",
        # Not `_label_for("Close")`: this command means "Close Tab", not
        # the bare "Close" `describe_key_binding` would give back for the
        # universal chord below -- see `_label_for`'s own doc.
        "Close Tab",
        run=lambda fm: fm._close_tab(fm.active_tab),
        accelerators=(Accel("fm:accel:close_tab", "Close", (MAC, WIN_LINUX, TUI)),),
        tui=("Close",),
    ),
    Command(
        "fm:accel:next_tab",
        "Next Tab",
        run=lambda fm: fm._next_tab(),
        accelerators=(
            Accel("fm:accel:next_tab_mac", "cmd+shift+]", (MAC,)),
            Accel("fm:accel:next_tab", "ctrl+Tab", (WIN_LINUX,)),
            Accel("fm:accel:next_tab_pagedown", "ctrl+PageDown", (TUI,)),
        ),
        tui=("ctrl+PageDown",),
    ),
    Command(
        "fm:accel:prev_tab",
        "Previous Tab",
        run=lambda fm: fm._prev_tab(),
        accelerators=(
            Accel("fm:accel:prev_tab_mac", "cmd+shift+[", (MAC,)),
            Accel("fm:accel:prev_tab", "ctrl+shift+Tab", (WIN_LINUX,)),
            Accel("fm:accel:prev_tab_pageup", "ctrl+PageUp", (TUI,)),
        ),
        tui=("ctrl+PageUp",),
    ),
    Command(
        "fm:accel:refresh",
        "Refresh",
        run=lambda fm: fm._refresh(),
        accelerators=(
            Accel("fm:accel:refresh_f5", "F5", (WIN_LINUX, TUI)),
            Accel("fm:accel:refresh_ctrl_r", "ctrl+r", (TUI,)),
        ),
        tui=("F5", "ctrl+r"),
    ),
    Command(
        "fm:accel:duplicate",
        "Duplicate",
        run=lambda fm: fm._duplicate_many(fm._selection_candidates()),
        enabled=lambda fm: bool(fm._selection_candidates()),
        accelerators=(Accel("fm:accel:duplicate", "cmd+d", (MAC,)),),
    ),
    Command(
        "fm:accel:search",
        _label_for("Find"),
        run=lambda fm: fm._start_search(),
        accelerators=(
            Accel("fm:accel:search", "ctrl+f", ()),  # kept registered; superseded by the universal Find below
            Accel("fm:accel:search_cmd", "Find", (MAC, WIN_LINUX, TUI)),
        ),
        tui=("Find",),
    ),
    Command(
        "fm:accel:goto_folder",
        "Go to Folder",
        # #76: swap the active tab's crumbs for a one-row path field --
        # `FileManager._start_goto`'s own doc.
        run=lambda fm: fm._start_goto(),
        accelerators=(
            # Finder's own "Go to Folder…" chord on a mac-native build;
            # Explorer/every browser's own address-bar chord off it, which
            # doubles as the TUI column too -- no terminal keyboard sends a
            # Cmd-anything, same reasoning the module doc's "TUI
            # degradation" note already gives for every other mac-only row
            # in this table.
            Accel("fm:accel:goto_folder_mac", "cmd+shift+g", (MAC,)),
            Accel("fm:accel:goto_folder", "ctrl+l", (WIN_LINUX, TUI)),
        ),
        tui=("ctrl+l",),
    ),
    Command(
        "fm:accel:copy",
        _label_for("Copy"),
        run=lambda fm: fm._copy_many(fm._selection_candidates()),
        enabled=lambda fm: bool(fm._selection_candidates()),
        accelerators=(
            # `ctrl+c` stays registered under its own historical id for a
            # non-mac context (the WIN_LINUX/TUI copy chord); on an actual
            # mac-native build `app.py`'s registration loop skips it
            # outright -- see `COPY_ACCEL_ID`'s own doc -- so only the
            # universal `Copy` below (`cmd+c` there) fires, which is the
            # "Ctrl-C no longer also copies on macOS native" fix.
            Accel("fm:accel:copy", "ctrl+c", (WIN_LINUX, TUI)),
            Accel("fm:accel:copy_cmd", "Copy", (MAC, WIN_LINUX, TUI)),
        ),
        tui=("Copy",),
    ),
    Command(
        "fm:accel:cut",
        _label_for("Cut"),
        run=lambda fm: fm._cut_many(fm._selection_candidates()),
        enabled=lambda fm: bool(fm._selection_candidates()),
        accelerators=(
            # Same split `fm:accel:copy` already uses, for the same reason
            # (`CUT_ACCEL_ID`'s own doc): `ctrl+x` for a non-mac context,
            # dropped outright on an actual mac-native build so only the
            # universal `Cut` below (`cmd+x` there) fires.
            Accel("fm:accel:cut", "ctrl+x", (WIN_LINUX, TUI)),
            Accel("fm:accel:cut_cmd", "Cut", (MAC, WIN_LINUX, TUI)),
        ),
        tui=("ctrl+x",),
    ),
    Command(
        "fm:accel:paste",
        _label_for("Paste"),
        run=lambda fm: fm._paste(),
        enabled=lambda fm: bool(fm._clipboard),
        accelerators=(
            Accel("fm:accel:paste", "ctrl+v", ()),  # kept registered; superseded by the universal Paste below
            Accel("fm:accel:paste_cmd", "Paste", (MAC, WIN_LINUX, TUI)),
        ),
        tui=("Paste",),
    ),
    Command(
        "fm:accel:copy_as_pathname",
        "Copy as Pathname",
        # #191: writes the path string itself, not the file, to the real
        # OS clipboard -- `ops._OpsMixin._copy_as_pathname_many`'s own doc.
        run=lambda fm: fm._copy_as_pathname_many(fm._selection_candidates()),
        enabled=lambda fm: bool(fm._selection_candidates()),
        accelerators=(
            # Finder's own Option-Cmd-C, mac-native only: Explorer's own
            # "Copy as path" (Shift-right-click) has no accelerator of its
            # own either, and no real terminal keyboard sends an Option/
            # Alt-Cmd chord for a `TUI` row to degrade to.
            Accel("fm:accel:copy_as_pathname_mac", "cmd+alt+c", (MAC,)),
        ),
    ),
    Command(
        "fm:accel:undo",
        _label_for("Undo"),
        run=lambda fm: fm._undo(),
        enabled=lambda fm: bool(fm.undo_stack),
        accelerators=(Accel("fm:accel:undo", "Undo", (MAC, WIN_LINUX, TUI)),),
        tui=("Undo",),
    ),
    Command(
        "fm:accel:redo",
        _label_for("Redo"),
        # Rename, new folder, duplicate, paste, and move to trash all push
        # an `UndoEntry`; `fm._redo()` pops the most recent one this (or the
        # toast's own Undo button) just undid and re-applies it.
        run=lambda fm: fm._redo(),
        enabled=lambda fm: bool(fm.redo_stack),
        accelerators=(
            # The universal `Redo` `KeyBinding` resolves to Cmd-Shift-Z on a
            # mac-native build -- Finder's own Redo chord -- but to
            # Ctrl-Shift-Z off one, not the Ctrl-Y every other app on
            # Windows/Linux (and this app's own TUI column) uses. So MAC
            # keeps the universal variant; WIN_LINUX/TUI get a literal
            # `ctrl+y` instead, the same per-context split `fm:accel:copy`
            # already uses for its own "universal resolves wrong off
            # mac" case.
            Accel("fm:accel:redo_cmd", "Redo", (MAC,)),
            Accel("fm:accel:redo", "ctrl+y", (WIN_LINUX, TUI)),
        ),
        tui=("ctrl+y",),
    ),
    Command(
        "fm:accel:show_hidden",
        "Show Hidden Files",
        run=lambda fm: fm._toggle_show_hidden(),
        # One chord in every context, unlike most of this table: no real
        # keyboard sends a native Cmd-chord for this app's own invented
        # toggle (there is no OS convention to match the way Cmd/Ctrl-C
        # already is one for Copy), so there's nothing context-specific to
        # give it.
        accelerators=(Accel("fm:accel:show_hidden", "alt+.", (MAC, WIN_LINUX, TUI)),),
        tui=("alt+.",),
    ),
    # The View menu's mode switcher (#49, #129): Finder's own Cmd-1..4
    # ("as Icons"/"as List"/"as Columns"/"as Gallery"), Ctrl-1..4 off
    # macOS. No `tui` chord for any of the four: a terminal binds no Cmd
    # key of its own and Ctrl-1..4 has no ANSI/terminal convention the way
    # Ctrl-C/Ctrl-F do (same reasoning `fm:accel:open`'s own mac-only
    # `cmd+Down`/`cmd+o` already follows) -- the View menu itself, reached
    # by its own Alt-mnemonic, is how a TUI session picks a mode.
    Command(
        "fm:accel:view_as_icons",
        "View as Icons",
        run=lambda fm: fm._set_view_mode("icons"),
        accelerators=(
            Accel("fm:accel:view_as_icons_mac", "cmd+1", (MAC,)),
            Accel("fm:accel:view_as_icons_win", "ctrl+1", (WIN_LINUX,)),
        ),
    ),
    Command(
        "fm:accel:view_as_list",
        "View as List",
        run=lambda fm: fm._set_view_mode("list"),
        accelerators=(
            Accel("fm:accel:view_as_list_mac", "cmd+2", (MAC,)),
            Accel("fm:accel:view_as_list_win", "ctrl+2", (WIN_LINUX,)),
        ),
    ),
    Command(
        "fm:accel:view_as_columns",
        "View as Columns",
        run=lambda fm: fm._set_view_mode("columns"),
        accelerators=(
            Accel("fm:accel:view_as_columns_mac", "cmd+3", (MAC,)),
            Accel("fm:accel:view_as_columns_win", "ctrl+3", (WIN_LINUX,)),
        ),
    ),
    Command(
        "fm:accel:view_as_gallery",
        "View as Gallery",
        run=lambda fm: fm._set_view_mode("gallery"),
        accelerators=(
            Accel("fm:accel:view_as_gallery_mac", "cmd+4", (MAC,)),
            Accel("fm:accel:view_as_gallery_win", "ctrl+4", (WIN_LINUX,)),
        ),
    ),
    Command(
        # #207's own menu-driven reorder: Finder's real header drag has no
        # stand-in on the pinned engine yet (`overlays.column_menu_items`'s
        # own doc on `quadrauiJDonaghy/quadraui#3101`), so these two move
        # whichever column `Model.sort_col` currently names one slot
        # toward the start/end of the active tab's own column order
        # (`FileManager._move_column`). One chord in every context, same
        # as `fm:accel:show_hidden` above -- this app's own invented
        # action, no OS convention to match.
        "fm:accel:column_move_left",
        "Move Column Left",
        run=lambda fm: fm._move_column(-1),
        enabled=lambda fm: fm._can_move_column(-1),
        accelerators=(Accel("fm:accel:column_move_left", "ctrl+alt+Left", (MAC, WIN_LINUX, TUI)),),
        tui=("ctrl+alt+Left",),
    ),
    Command(
        "fm:accel:column_move_right",
        "Move Column Right",
        run=lambda fm: fm._move_column(1),
        enabled=lambda fm: fm._can_move_column(1),
        accelerators=(Accel("fm:accel:column_move_right", "ctrl+alt+Right", (MAC, WIN_LINUX, TUI)),),
        tui=("ctrl+alt+Right",),
    ),
    Command(
        "fm:accel:menu",
        "Context Menu",
        run=lambda fm: fm._request_context_menu(fm._selection_candidates()),
        accelerators=(Accel("fm:accel:menu", "shift+F10", (WIN_LINUX, TUI)),),
        tui=("shift+F10", "Menu"),
    ),
    Command(
        "fm:accel:quit",
        _label_for("Quit"),
        run=lambda fm: fm._request_quit(),
        accelerators=(Accel("fm:accel:quit", "Quit", (MAC, WIN_LINUX, TUI)),),
        tui=("Quit",),
    ),
    Command(
        "fm:accel:help",
        "Keyboard Shortcuts",
        run=lambda fm: fm._show_help(),
        # `F1` only -- not also `?`, the issue's other suggested trigger:
        # `?` is a printable character (Shift-/), and a bare printable
        # claimed as a global accelerator can never be typed into the
        # rename/filter box again (see `Command.tui`'s own doc on exactly
        # that failure mode for `Enter`/`Backspace`). `F1` is a named key,
        # so it is safe the same way `F2`/`F5`/`F7` already are.
        accelerators=(Accel("fm:accel:help", "F1", (MAC, WIN_LINUX, TUI)),),
        tui=("F1",),
    ),
    # The Go menu's own well-known-folder jumps (#85): Finder's real
    # chords on a mac-native build (Shift-Cmd-H/D/O/L, confirmed against
    # Finder's own Go menu), nothing on WIN_LINUX/TUI -- Explorer/Nautilus
    # have no standard-keyboard equivalent the way Ctrl-C/Ctrl-F already
    # are for Copy/Find, so there's nothing context-specific to give those
    # two columns (same reasoning `fm:accel:duplicate`'s own mac-only
    # `cmd+d` already follows). `run`/`enabled` resolve `Path.home()` fresh
    # on every call rather than once at import time, since `$HOME` can
    # change between a test's own monkeypatches and a real session's.
    Command(
        "fm:accel:go_home",
        "Home",
        run=lambda fm: fm._go_to_known_folder(Path.home()),
        accelerators=(Accel("fm:accel:go_home", "cmd+shift+h", (MAC,)),),
    ),
    Command(
        "fm:accel:go_desktop",
        "Desktop",
        run=lambda fm: fm._go_to_known_folder(Path.home() / "Desktop"),
        enabled=lambda fm: (Path.home() / "Desktop").is_dir(),
        accelerators=(Accel("fm:accel:go_desktop", "cmd+shift+d", (MAC,)),),
    ),
    Command(
        "fm:accel:go_documents",
        "Documents",
        run=lambda fm: fm._go_to_known_folder(Path.home() / "Documents"),
        enabled=lambda fm: (Path.home() / "Documents").is_dir(),
        accelerators=(Accel("fm:accel:go_documents", "cmd+shift+o", (MAC,)),),
    ),
    Command(
        "fm:accel:go_downloads",
        "Downloads",
        run=lambda fm: fm._go_to_known_folder(Path.home() / "Downloads"),
        enabled=lambda fm: (Path.home() / "Downloads").is_dir(),
        accelerators=(Accel("fm:accel:go_downloads", "cmd+alt+l", (MAC,)),),
    ),
    Command(
        "fm:accel:select_tab",
        "Select Tab",
        # Nine real chords, one `Command` -- unlike every other row in
        # this table, each of the nine fires a *different* tab index, and
        # `Command.run` takes no payload beyond `fm`, so a shared `run`
        # here could never tell the nine apart. `run` is therefore a
        # no-op; `_on_accelerator` (`app.py`) dispatches each of these
        # nine ids straight off `TAB_NUMBER_ACCEL_INDEX` below instead, the
        # one place in the whole pipeline that needs to.
        run=lambda fm: None,
        accelerators=tuple(
            Accel(f"fm:accel:select_tab_{n}", f"alt+{n}", (TUI,)) for n in range(1, 10)
        ),
        tui=tuple(f"alt+{n}" for n in range(1, 10)),
    ),
)

# `fm:accel:select_tab_N`'s own id -> its 0-based tab index -- the one
# lookup `_on_accelerator` needs ahead of `COMMAND_BY_ACCEL_ID` below, since
# every one of these nine ids shares a single (no-op) `Command.run`; see
# that `Command`'s own doc.
TAB_NUMBER_ACCEL_INDEX: dict[str, int] = {f"fm:accel:select_tab_{n}": n - 1 for n in range(1, 10)}

# Every `Command` above, by its own canonical `id` -- `views/chrome.py`'s
# `_menu_bar` looks a command up this way to build a menu item's own
# `key_equivalent` for the resolved `context()`.
BY_ID: dict[str, Command] = {cmd.id: cmd for cmd in COMMANDS}


def key_equivalent(command_id: str, ctx: str | None = None) -> dict | None:
    """A menu item's own `"key_equivalent"` for `command_id` in context
    `ctx` (default: `context()`) -- an `Accelerator` dict the engine
    renders into the right text itself (confirmed against the installed
    build: `{"Literal": "ctrl+shift+n"}` paints `"Ctrl+Shift+N"`), or
    `None` if that command has no chord in this context to show."""
    command = BY_ID.get(command_id)
    if command is None:
        return None
    accel = command.accel_for(ctx if ctx is not None else context())
    if accel is None:
        return None
    return {"id": accel.id, "binding": binding(accel.chord), "scope": "Global"}


# Every accelerator id any `Command` above owns, back to that `Command` --
# `app.py`'s `_on_accelerator` looks up the `UiEvent::Accelerator` id the
# engine hands back through this rather than a hand-written `elif` chain,
# so a new chord never needs a second place taught about its id.
COMMAND_BY_ACCEL_ID: dict[str, Command] = {
    accel.id: cmd for cmd in COMMANDS for accel in cmd.accelerators
}

# The engine checks a registered `Global`-scope accelerator ahead of the
# focused widget's own key handling, which is exactly what lets these three
# bare chords -- unlike every other printable key this table could have
# bound -- reach `_on_accelerator` instead of the details grid's own
# type-to-jump (confirmed empirically: a plain unaccelerated `[`/`]`/`/`
# never reaches `app.py` at all once the grid holds real focus, quadraui#3207).
# The same engine-first check also fires while the filter/rename/search box
# is open (real focus on `fm:no-focus` then, nothing left to claim the key
# ahead of it -- `app.py`'s `_NO_FOCUS_ID` doc), which would otherwise make
# these three characters untypable into that box -- exactly the failure
# mode `Command.tui`'s own doc already warns a bare printable global
# accelerator causes for `Enter`/`Backspace`/`Left`. `app.py`'s own
# `_handle` carves out these three ids by id, inserting the character into
# the open box instead of running the command, rather than dropping them
# silently the way every other accelerator is while the box is open.
LITERAL_CHAR_ACCEL_IDS: dict[str, str] = {
    "fm:accel:back_bracket": "[",
    "fm:accel:forward_bracket": "]",
    "fm:accel:filter": "/",
}

# X1/X2 ("Back"/"Forward" on a five-button mouse) -- a raw `MouseDown`
# button name, not a keyboard chord, so it never goes through
# `register_accelerator`/`Accel` above; `app.py`'s `_dispatch` looks the
# wire button name up here and runs the same `Command` a keyboard chord or
# the Go menu already would, so Back/Forward still has exactly one
# implementation regardless of which input reached it. Most terminals
# never forward a side-button press at all (this module's own TUI-
# degradation note), so this table is really only reachable off a native
# build -- the keyboard chords above stay the TUI path.
MOUSE_NAV_BUTTON_COMMAND_ID: dict[str, str] = {
    "X1": "fm:accel:back",
    "X2": "fm:accel:forward",
}

# `COPY_ACCEL_ID`: `app.py`'s registration loop drops this one id outright
# when `context() == MAC` -- the one case in this table where *registering*
# (not just displaying) actually needs to tell contexts apart, because an
# AppKit-native `register_accelerator("ctrl+c")` really does bind Ctrl-C to
# the same action as Cmd-C there, unlike every other dual mac/non-mac chord
# pair in this table, which never overlap physically on any one real
# keyboard. The gap this leaves: a mac-native *build* run with `--tui`
# would also lose its Ctrl-C-copies TUI chord, since `app.py` cannot yet
# tell "which `context()`" apart from "which `run_*()` the caller is about
# to choose" this early (`__init__`, before either run call) -- see the
# module doc's own context() note.
COPY_ACCEL_ID = "fm:accel:copy"

# `CUT_ACCEL_ID`: `app.py`'s registration loop drops this one id outright
# too, on an actual mac-native build -- the exact same AppKit
# `register_accelerator("ctrl+x")`-binds-to-Cmd-X-anyway collision
# `COPY_ACCEL_ID`'s own doc already describes, just for Cut's own
# ctrl+x/cmd+x pair instead of Copy's ctrl+c/cmd+c.
CUT_ACCEL_ID = "fm:accel:cut"
