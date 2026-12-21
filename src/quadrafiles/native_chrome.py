"""Native window chrome (C13): the window title that tracks the current
path (and, while a search tab is open, its query), the dirty-dot /
represented-filename proxy icon a pending rename sets, and the tray icon +
menu where the backend has one -- plus the tray PNG built in code rather
than checked in as a binary asset.

`_NativeChromeMixin` is one of `FileManager`'s base classes (see `app.py`'s
own class statement); `window_title`/`start_live_title`/`_sync_window_title`/
`_prime_native_chrome` run with a `self` that is a live `FileManager`
instance, same as if they were defined directly on that class.
`quadrafiles.app` re-exports every public name here; tests keep importing
them from there.

Each of the calls these methods make has a different safety story on the
backend this app's own `self.app` always talks to (the headless
`TuiBackend` -- see `app.py`'s module doc's reentrancy note for why
`run_native` moving the app's descriptors/handlers onto a real GTK/AppKit/
Win32 window doesn't change which backend `self.app` itself queries, but
*does* change which backend a deferred action queued through `self.actions`
is drained against -- that queue is replayed by whichever loop, `run_tui`
or `run_native`, is actually pumping events when the handler fills it):

  * `set_title` -- always safe. Every backend implements `WindowControl::
    set_title` (the TUI one via OSC 0/2), so `_sync_window_title` calls it
    unconditionally on every navigation.
  * `set_document_edited` / `set_represented_filename` -- only `MacBackend`
    overrides either; every other backend (TUI included, even running on
    a Mac) inherits `WindowControl`'s default `BackendError::Unsupported`,
    surfaced as `InternalError` -- and that error, raised while draining a
    handler's queued deferred action, would tear down the whole
    `run_tui`/`run_native` loop, not just no-op the one call. There is no
    `backend_caps()` name that distinguishes this (`"window_control"` is
    `True` on every backend, TUI included, since `set_title` does work
    there). So these two are gated on `self.native_window_chrome`, an
    opt-in flag this app never sets itself -- only `cli.py`/`app.py`'s own
    `__main__` block sets it, and only right before a `run_native()` call
    where `_NATIVE_BACKEND == "macos"` (the *built* feature, not the host
    OS: a `--features gtk` build run on macOS must not set this).
  * `set_tray_icon` / `set_tray_tooltip` / `set_tray_menu` -- `Backend::
    tray` returns `None` permanently on `TuiBackend` (a terminal has no
    notification-area concept at all -- see `tests/test_window_tray.py`'s
    own caps tests, kept exactly for that reason), but `self.app.
    backend_caps()` always reads *that* dormant headless backend, even
    once `run_native` has moved this app's descriptors onto a real window
    -- `self.app` itself never queries any other backend (same reentrancy
    note as above), so `backend_caps()["tray"]` can never usefully gate
    this. Gated on `self.native_tray` instead, an opt-in flag exactly like
    `native_window_chrome`'s, set `True` where `_NATIVE_BACKEND` names any
    of the three native backends (all of which declare `tray: True`) --
    except on a `gtk` build where `_gtk_tray_watcher_reachable()` (#265)
    says no `org.kde.StatusNotifierWatcher` answers the session bus: GTK's
    own `Backend::tray()` returns `None` there every time, and the failure
    of a queued `set_tray_icon`/`set_tray_tooltip`/`set_tray_menu` only
    surfaces once `run_native`'s own event-flush applies it, too late for
    the `try`/`except` below to help -- `cli.py` reads that probe before
    ever flipping this flag, so a watcher-less GTK desktop never queues the
    tray at all. Queued through `self.actions` from `_prime_native_chrome`,
    called once from the first `_handle` dispatch of a run loop that set
    the flag -- not from `__init__`, which only ever owns the dormant
    headless backend and so could never make the tray appear regardless of
    what it called.

`app.py`'s own divider-drag `set_cursor` calls are the fourth native-chrome
call C13 covers; that one stays in `_dispatch` (dispatch/keymap territory,
not moved here) -- see that module's own doc for the same safety story.
"""

from __future__ import annotations

import struct
import subprocess
import zlib
from pathlib import Path

from quadraui import QuadrauiError

from .search import _search_of
from .theme import _styled_text


def _window_title(path: Path) -> str:
    """`~/Documents — quadrafiles`-style window title for `path`: `~`
    relative to the user's home directory when `path` is under it (the
    bare home directory itself renders as `~`, not `~/`), the full path
    otherwise."""
    home = Path.home()
    if path == home:
        label = "~"
    else:
        try:
            label = f"~/{path.relative_to(home)}"
        except ValueError:
            label = str(path)
    return f"{label} — quadrafiles"


def _tray_icon_png() -> bytes:
    """A minimal valid 1x1 opaque-white PNG -- just enough bytes for
    `set_tray_icon`'s `ImageSource` decoder to accept, built in code rather
    than checked in as a binary asset. The real glyph a packaged app would
    want is an OS-level concern (an `.ico`/`.icns`/themed SVG this project
    does not ship) outside this demo's scope."""
    sig = b"\x89PNG\r\n\x1a\n"

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0)  # 1x1, 8-bit RGBA
    idat = zlib.compress(b"\x00\xff\xff\xff\xff", 9)  # filter byte + one opaque white pixel
    return sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


def _gtk_tray_watcher_reachable(timeout: float = 1.0) -> bool:
    """Best-effort probe for whether an `org.kde.StatusNotifierWatcher` is
    reachable on the session bus before `cli.py` opts a GTK build into
    `native_tray` (#265). `quadraui::gtk`'s `Backend::tray()` registers with
    that watcher on every call and honestly returns `None` when none is
    running (e.g. stock GNOME with no AppIndicator extension) -- but
    `backend_caps()["tray"]` stays `True` regardless, and `_prime_native_chrome`'s
    `set_tray_icon`/`set_tray_tooltip`/`set_tray_menu` calls only *queue*;
    the actual attempt runs later, inside `run_native`'s own event-flush,
    too late for any `try`/`except` here to catch -- a GTK `run_native`
    session with no watcher would otherwise die on startup with
    `InternalError: set_tray_icon: Unsupported`. Shelling out to
    `dbus-send` (shipped by the same `dbus` package that provides the
    session bus this checks, so a desktop with no `dbus-send` binary has no
    session bus to query either) rather than adding a D-Bus client
    dependency for one boolean. Any inconclusive outcome -- the binary
    missing, the call timing out, a non-zero exit, unexpected output --
    answers `True` (attempt the tray, same as before this probe existed)
    rather than guessing a tray that might genuinely be there is absent."""
    try:
        result = subprocess.run(
            [
                "dbus-send",
                "--session",
                "--dest=org.freedesktop.DBus",
                "--type=method_call",
                "--print-reply=literal",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus.NameHasOwner",
                "string:org.kde.StatusNotifierWatcher",
            ],
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (OSError, subprocess.SubprocessError):
        return True
    if result.returncode != 0:
        return True
    tokens = result.stdout.split()
    return tokens[-1] != "false" if tokens else True


TRAY_MENU_OPEN_HOME_ID = "fm:tray:open_home"
TRAY_MENU_QUIT_ID = "fm:tray:quit"


def _tray_menu_items() -> list[dict]:
    """The tray icon's click menu: `Open home` (via `open_path`, the OS's
    own file manager/app for it, same as this app's own context-menu
    `Open`) and `Quit`."""
    return [
        {"id": TRAY_MENU_OPEN_HOME_ID, "label": _styled_text("Open home")},
        {"id": TRAY_MENU_QUIT_ID, "label": _styled_text("Quit")},
    ]


class _NativeChromeMixin:
    """`FileManager`'s native-chrome methods -- see the module doc above."""

    @property
    def window_title(self) -> str:
        """The title this app last set (or, before any event, the one
        `__init__` set at construction) -- `cli.py`'s/this module's own
        `__main__`'s public read of `_title_cache`, so a `run_native()`
        caller doesn't have to reach into a private attribute to derive its
        own `title=` argument from the start path."""
        return self._title_cache

    def start_live_title(self) -> None:
        """Turn on window/terminal titling and send the current title. Call
        from top-level code right before `run_tui()` -- like
        `register_accelerator` in `__init__`, it calls `self.app.qui`
        directly, which a handler cannot (`App` itself has no `set_title`
        of its own; `self.app.qui` is the underlying `QuiApp` it wraps).
        `TuiBackend::set_title` writes straight to stdout, so a closed or
        console-less stdout can make it fail; a cosmetic call must not
        stop the app from starting."""
        self.live_title = True
        try:
            self.app.qui.set_title(self._title_cache)
        except QuadrauiError:
            pass

    def _sync_window_title(self) -> None:
        """Window title (C13), called from `_handle` after every event:
        if the cursored folder changed since the last call, updates the
        cached title and, once `live_title` is on, queues a `set_title`
        (safe on every backend) and, where `native_window_chrome` says it's safe (see
        that attribute's own doc), a `set_represented_filename` for the
        same folder. A plain equality check against the cached title
        rather than tracking `self.cursor` itself, so this fires exactly
        when the *displayed* title would actually change (not, e.g., on
        every keystroke that leaves the cursor on the same node)."""
        search = _search_of(self.cursor)
        title = f"Search: {search.query} — quadrafiles" if search is not None else _window_title(self.cursor.path)
        if title == self._title_cache:
            return
        self._title_cache = title
        if not self.live_title:
            return
        self.actions.set_title(title)
        if self.native_window_chrome:
            self.actions.set_represented_filename(str(self.cursor.path))

    def _prime_native_chrome(self) -> None:
        """One-time native-chrome setup, called from the top of `_handle` on
        the first dispatch of whichever run loop set `native_window_chrome`/
        `native_tray` (`__init__` can't do this itself -- see this module's
        own docstring for why `self.app`/`self.actions` there could never
        reach a real window or tray).

        A represented-filename proxy icon for the *start* folder, where
        `native_window_chrome` says that's safe -- `_sync_window_title`
        only ever queues one when the cursor actually moves, which the
        start folder by definition hasn't done yet.

        A tray icon, tooltip and menu, where `native_tray` says the live
        backend has one. Wrapped the same defensive way as
        `register_accelerator` in `__init__`: a backend that declares a
        tray but rejects one of the three calls anyway should not break
        the run loop its own first dispatch is part of."""
        if self._native_chrome_primed:
            return
        self._native_chrome_primed = True
        if self.native_window_chrome:
            self.actions.set_represented_filename(str(self.cursor.path))
        if self.native_tray:
            try:
                self.actions.set_tray_icon({"Bytes": _tray_icon_png()})
                self.actions.set_tray_tooltip("quadrafiles")
                self.actions.set_tray_menu(_tray_menu_items())
            except QuadrauiError:
                pass
