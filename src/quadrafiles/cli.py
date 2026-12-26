"""Console entry point: `quadrafiles [PATH] [--tui|--native|--dump|--reload]
[--nerd-fonts|--no-nerd-fonts]`.

The only platform-specific line is the `run_*` call — the same `FileManager`
descriptor code drives every backend.
"""

from __future__ import annotations

import platform
import sys
from importlib import metadata
from pathlib import Path

from quadraui import UnsupportedError

from .app import (
    os_icons_enabled,
    FileManager,
    _NATIVE_BACKEND,
    _gtk_tray_watcher_reachable,
    detect_nerd_fonts,
    _Quit,
    _dump_steps,
    _run_headless,
    _wrap_quit,
)

_NATIVE_FEATURE = {"darwin": "macos", "win32": "win"}.get(sys.platform, "gtk")


def _linux_wheel_ships_gtk() -> bool:
    """Whether this host matches the manylinux target quadraui's PyPI wheel
    always ships the `gtk` feature for (quadraui#3081): x86_64, glibc 2.39+.
    `run_native` existing (`hasattr`) says nothing on that target -- the
    method is always present -- so a build genuinely missing the feature
    there (e.g. an unfeatured source build) still needs a *different* fix
    than everywhere else: install the GTK 4 runtime, not rebuild."""
    if sys.platform != "linux" or platform.machine() not in ("x86_64", "AMD64"):
        return False
    libc, version = platform.libc_ver()
    if libc != "glibc" or not version:
        return False
    try:
        major, minor = (int(p) for p in version.split(".")[:2])
    except ValueError:
        return False
    return (major, minor) >= (2, 39)


def _quadraui_requirement() -> str:
    """The pinned `quadraui @ git+...` requirement this install was built
    from, so the rebuild hint names the exact commit."""
    try:
        for req in metadata.requires("quadrafiles") or []:
            if "@" in req and req.split("@", 1)[0].strip() == "quadraui":
                return req.split(";")[0].strip()
    except metadata.PackageNotFoundError:
        pass
    return "quadraui @ git+https://github.com/JDonaghy/quadraui.git@<pin>#subdirectory=quadraui-py"


def _native_unavailable_message() -> str:
    """`--native` with no native backend built into this install
    (`_NATIVE_BACKEND is None`). On x86_64 Linux with glibc 2.39+ the
    published wheel always ships the `gtk` feature (quadraui#3081), so
    landing here on that target means the GTK 4 *runtime* itself is
    missing, not the feature -- the fix is installing it, not a rebuild.
    Everywhere else (other architectures, older glibc, or a source build
    with no matching Cargo feature passed to maturin) a rebuild is the
    only way to get the feature compiled in at all."""
    if _linux_wheel_ships_gtk():
        return (
            "quadrafiles: --native needs GTK 4 installed on this machine; "
            "the quadraui wheel for this platform ships the gtk backend, "
            "but no working GTK 4.10+ runtime was found.\n"
            "Install it and re-run:\n\n"
            "    sudo apt install libgtk-4-1    # Debian/Ubuntu\n"
            "    sudo dnf install gtk4          # Fedora\n\n"
            "or run in the terminal with --tui.\n"
        )
    return (
        "quadrafiles: --native needs quadraui built with a native backend, "
        "but the installed build is terminal-only.\n"
        "Rebuild it with the native feature for this platform:\n\n"
        f'    MATURIN_PEP517_ARGS="--features {_NATIVE_FEATURE}" pip install '
        f'--force-reinstall --no-deps --no-cache-dir "{_quadraui_requirement()}"\n\n'
        "or run in the terminal with --tui.\n"
    )


def _pop_value_flag(argv: list[str], name: str) -> tuple[str | None, list[str]]:
    """Removes `name` and the value right after it from `argv`, if `name`
    is there at all -- `None` and `argv` unchanged otherwise. `main`'s own
    `args`/`flags` split below assumes every remaining element either is a
    bare `--flag` or is `PATH`, so `--choosedir FILE` (the one flag here
    that takes a value) is pulled out first."""
    if name not in argv:
        return None, argv
    i = argv.index(name)
    rest = argv[:i] + argv[i + 1 :]
    if i >= len(rest):
        return None, rest
    return rest[i], rest[:i] + rest[i + 1 :]


def _write_choosedir(choosedir: str | None, folder: Path) -> None:
    """`--choosedir FILE` (#92): writes the active tab's own folder to
    `FILE` on quit, so a shell wrapper around `quadrafiles --choosedir
    ... --tui` can `cd` there once this process exits -- this app has no
    way to `cd` its caller's own shell itself. Best-effort: a bad path
    (unwritable parent, no permission) is swallowed rather than crashing
    on exit, same tolerance `_flush_settings`'s own file gets."""
    if choosedir is None:
        return
    try:
        Path(choosedir).write_text(f"{folder}\n")
    except OSError:
        pass


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    choosedir, argv = _pop_value_flag(argv, "--choosedir")
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}
    # No PATH: `FileManager(None)` restores #83's persisted tabs if any are
    # still there, else opens the home folder, as Finder/Explorer do.
    root = Path(args[0]).resolve() if args else None

    if "--dump" in flags:
        _dump_steps(root)
        return 0

    if "--native" in flags and "--tui" not in flags and _NATIVE_BACKEND is None:
        # `hasattr(QuiApp, "run_native")` can't tell "no native backend"
        # apart from "backend built in, but this host can't run it" since
        # quadraui#3081: the method always exists on Linux now. The *built*
        # feature flag still can -- a host that's merely missing the GTK 4
        # runtime (not the feature) is caught below instead, around the
        # actual call, as `quadraui.UnsupportedError`.
        sys.stderr.write(_native_unavailable_message())
        return 2

    fm = FileManager(root)

    if "--reload" in flags:
        # Watch this module plus the mixin modules it is built from and
        # re-import whichever changed on save, keeping the running
        # session's state -- see `FileManager.enable_hot_reload`'s default.
        fm.enable_hot_reload()

    if "--tui" in flags or "--native" in flags:
        # A real interactive session: external edits to the active folder
        # show up with no Refresh. Not wired for --dump/headless, which
        # never run long enough for a background poll to matter.
        fm.enable_fs_watch()

    if "--tui" in flags:
        # Nerd Font glyphs if the terminal can paint them (`--nerd-fonts`/
        # `--no-nerd-fonts` to force it; see `detect_nerd_fonts`).
        if "--nerd-fonts" in flags:
            nerd = True
        elif "--no-nerd-fonts" in flags:
            nerd = False
        else:
            nerd = detect_nerd_fonts()
        fm.set_nerd_fonts(nerd)
        fm._gui_session = False  # #92: Open in Editor/Open in Terminal's TUI-subshell half
        _wrap_quit(fm)  # real terminal: raw mode, live redraw on key events
        fm.start_live_title()
        try:
            fm.app.run_tui()
        except _Quit:
            pass
        finally:
            # Ctrl-C, or any exit `_request_quit` never saw: write whatever
            # change the settings debounce is still holding back.
            fm._flush_settings()
            _write_choosedir(choosedir, fm.cursor.path)
    elif "--native" in flags:
        _wrap_quit(fm)  # OS window: AppKit / GTK / Win32 per the built feature
        fm.live_title = True  # `run_native(title=...)` sets the initial one
        # Only safe to flip right here, right before the one call that
        # actually opens a real native window -- see `FileManager.
        # native_window_chrome`/`native_tray`'s own docs for why this reads
        # the *built* backend (`_NATIVE_BACKEND`), not the host OS.
        fm.native_window_chrome = _NATIVE_BACKEND == "macos"
        # On a `gtk` build, only opt into the tray when
        # `_gtk_tray_watcher_reachable()` finds an `org.kde.
        # StatusNotifierWatcher` on the session bus: `GtkBackend::tray()`
        # returns `None` every time one isn't reachable (stock GNOME, no
        # AppIndicator extension), and the failure of the queued
        # `set_tray_icon`/`set_tray_tooltip`/`set_tray_menu` only surfaces
        # once `run_native`'s own event-flush applies them -- too late to
        # keep that from taking the whole session down (see
        # `native_chrome.py`'s own tray-bullet doc).
        fm.native_tray = _NATIVE_BACKEND in ("gtk", "macos", "win") and (
            _NATIVE_BACKEND != "gtk" or _gtk_tray_watcher_reachable()
        )
        fm.native_icons = os_icons_enabled()
        fm.pixel_badges = _NATIVE_BACKEND in ("gtk", "macos", "win")  # #94: real OS file icons
        if fm.pixel_badges:
            from .views import details

            details.use_native_column_weights()  # Finder-like Name/Kind widths
        fm._apply_native_theme()  # the engine default theme otherwise shows through (no OS theme event arrives)
        fm.native_titlebar_search = _NATIVE_BACKEND == "macos"  # #219: title-bar-band search field
        fm._gui_session = True  # #92: Open in Terminal spawns the OS terminal app, not a TUI subshell
        try:
            # `client_side_titlebar` only means anything on `macos` (ignored
            # elsewhere, `run_native`'s own doc) -- passing it unconditionally
            # keeps this one call in sync with `native_titlebar_search` above
            # rather than duplicating the same `_NATIVE_BACKEND == "macos"`
            # check a second time.
            fm.app.run_native(title=fm.window_title, client_side_titlebar=fm.native_titlebar_search)
        except _Quit:
            pass
        except UnsupportedError as exc:
            # The feature is built in (`_NATIVE_BACKEND` was not `None`
            # above) but this particular host can't actually run it -- no
            # GTK 4.10+ runtime, a non-x86_64 machine, or a glibc older
            # than 2.39. quadraui's own message already carries install
            # instructions; print it plainly, no traceback.
            sys.stderr.write(f"quadrafiles: {exc}\n")
            return 2
        finally:
            # The OS close button returns from `run_native` without going
            # through `_request_quit`: write whatever change the settings
            # debounce is still holding back.
            fm._flush_settings()
            _write_choosedir(choosedir, fm.cursor.path)
    else:
        _run_headless(fm)  # Python owns the loop; prints the final screen
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
