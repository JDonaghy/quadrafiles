"""Console entry point: `quadrafiles [PATH] [--tui|--native|--dump|--headless|
--reload] [--nerd-fonts|--no-nerd-fonts]`, plus `--install-desktop-entry` /
`--uninstall-desktop-entry` (Linux).

With no mode flag the app opens a native window when this quadraui build has
a native backend, else runs in the terminal. `--headless` is the old debug
run (scripted keys, prints the final screen).

The only platform-specific line is the `run_*` call — the same `FileManager`
descriptor code drives every backend.
"""

from __future__ import annotations

import inspect
import os
import platform
import shutil
import sys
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
    """Whether this host matches the manylinux target quadraui's PyPI wheels
    ship the `gtk` feature for (quadraui#3081): x86_64 or aarch64, glibc
    2.39+. `run_native` existing says nothing on that target -- the method is
    always present -- so a missing GTK feature there means the GTK 4 *runtime*
    is absent, not that a rebuild is needed."""
    if sys.platform != "linux" or platform.machine() not in ("x86_64", "AMD64", "aarch64", "arm64"):
        return False
    libc, version = platform.libc_ver()
    if libc != "glibc" or not version:
        return False
    try:
        major, minor = (int(p) for p in version.split(".")[:2])
    except ValueError:
        return False
    return (major, minor) >= (2, 39)


def _native_unavailable_message() -> str:
    """No native backend built into this install (`_NATIVE_BACKEND is None`)."""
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
    if sys.platform == "darwin":
        why = (
            "this quadraui install has no macOS native backend. Reinstall "
            "from PyPI (`pip install -U quadraui`; wheels from 0.25.0 include "
            "it) or build quadraui from source with the `macos` feature."
        )
    elif sys.platform == "win32":
        why = "this quadraui build has no `win` native backend; build quadraui from source with the `win` feature."
    elif sys.platform == "linux":
        why = (
            "the Linux GTK wheels need glibc 2.39+ on x86_64/aarch64 and a "
            "GTK 4.10+ runtime; on other systems build quadraui from source "
            "with the `gtk` feature."
        )
    else:
        why = f"build quadraui from source with the `{_NATIVE_FEATURE}` feature."
    return (
        "quadrafiles: --native needs quadraui built with a native backend, "
        "but the installed build is terminal-only.\n"
        f"{why}\n"
        "Source builds: see https://github.com/JDonaghy/quadraui "
        f"(maturin, `--features {_NATIVE_FEATURE}`).\n"
        "Or run in the terminal with --tui.\n"
    )


# --- app identity / desktop integration -------------------------------------

APP_ID = "io.github.jdonaghy.quadrafiles"  # GApplication id == .desktop name == StartupWMClass
ICON_NAME = "quadrafiles"
_ICON_SIZES = (16, 32, 48, 64, 128, 256, 512)


def _supports_kwarg(func, name: str) -> bool:
    """Whether `func` (a PyO3 method) accepts keyword `name`, read from its
    `__text_signature__`; False when it can't be inspected."""
    sig = getattr(func, "__text_signature__", None)
    if not sig:
        try:
            return name in inspect.signature(func).parameters
        except (TypeError, ValueError):
            return False
    return name in sig


def _native_identity_kwargs(run_native) -> dict:
    """The window's identity: `icon` (Dock/Cmd-Tab on macOS, taskbar/Alt-Tab
    on Windows, window icon on GTK; without it a pip-installed app shows the
    Python interpreter's icon) on every backend whose `run_native` takes it,
    and `app_id`/`icon_name` (taskbar icon + .desktop matching) on GTK only,
    since macOS and Windows ignore both."""
    kwargs = {}
    icon = Path(__file__).parent / "assets" / "quadrafiles-256.png"
    if icon.is_file() and _supports_kwarg(run_native, "icon"):
        # Bytes, not {"Path": ...}: on Windows the path form left the default
        # window icon in place, the bytes form shows the real one.
        kwargs["icon"] = {"Bytes": icon.read_bytes()}
    if _NATIVE_BACKEND != "gtk":
        return kwargs
    if _supports_kwarg(run_native, "app_id"):
        kwargs["app_id"] = APP_ID
    if _supports_kwarg(run_native, "icon_name"):
        kwargs["icon_name"] = ICON_NAME
    return kwargs


def _data_home() -> Path:
    xdg = os.environ.get("XDG_DATA_HOME")
    return Path(xdg) if xdg else Path.home() / ".local" / "share"


def _desktop_entry_text() -> str:
    exe = shutil.which("quadrafiles") or f"{sys.executable} -m quadrafiles"
    return (
        "[Desktop Entry]\n"
        "Type=Application\n"
        "Name=Quadrafiles\n"
        "GenericName=File Manager\n"
        "Comment=A Finder-style file manager built on quadraui\n"
        f"Exec={exe} %f\n"
        f"Icon={ICON_NAME}\n"
        "Terminal=false\n"
        "Categories=System;FileTools;FileManager;\n"
        "MimeType=inode/directory;\n"
        f"StartupWMClass={APP_ID}\n"
    )


def _desktop_paths(data: Path) -> list[Path]:
    paths = [data / "applications" / f"{APP_ID}.desktop"]
    paths += [data / "icons" / "hicolor" / f"{n}x{n}" / "apps" / f"{ICON_NAME}.png" for n in _ICON_SIZES]
    paths.append(data / "icons" / "hicolor" / "scalable" / "apps" / f"{ICON_NAME}.svg")
    return paths


def install_desktop_entry(data_home: Path | None = None) -> int:
    """Linux: install the icon set and a .desktop file under the XDG data dir."""
    if sys.platform != "linux":
        sys.stderr.write("quadrafiles: --install-desktop-entry is only supported on Linux.\n")
        return 2
    data = data_home or _data_home()
    assets = Path(__file__).parent / "assets"
    svg = assets / "quadrafiles.svg"
    if not svg.exists():
        sys.stderr.write("quadrafiles: icon assets are missing from this install.\n")
        return 1
    scalable = data / "icons" / "hicolor" / "scalable" / "apps"
    scalable.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(svg, scalable / f"{ICON_NAME}.svg")
    png_written = 0
    for n in _ICON_SIZES:
        src = assets / f"quadrafiles-{n}.png"
        if src.exists():
            dest = data / "icons" / "hicolor" / f"{n}x{n}" / "apps"
            dest.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest / f"{ICON_NAME}.png")
            png_written += 1
    apps = data / "applications"
    apps.mkdir(parents=True, exist_ok=True)
    (apps / f"{APP_ID}.desktop").write_text(_desktop_entry_text())
    print(f"Installed {APP_ID}.desktop and icons under {data}")
    return 0


def uninstall_desktop_entry(data_home: Path | None = None) -> int:
    if sys.platform != "linux":
        sys.stderr.write("quadrafiles: --uninstall-desktop-entry is only supported on Linux.\n")
        return 2
    removed = 0
    for path in _desktop_paths(data_home or _data_home()):
        try:
            path.unlink()
            removed += 1
        except FileNotFoundError:
            pass
    print(f"Removed {removed} quadrafiles desktop file(s).")
    return 0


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


def _run_tui(fm: FileManager, flags: set[str], choosedir: str | None) -> int:
    fm.enable_fs_watch()  # external edits show up with no Refresh
    # Nerd Font glyphs unless the user turned them off (View > Use Nerd Font
    # Icons, remembered) or the terminal is known to lack them; `--nerd-fonts`/
    # `--no-nerd-fonts` force it for one run (see `detect_nerd_fonts`).
    if "--nerd-fonts" in flags:
        nerd = True
    elif "--no-nerd-fonts" in flags:
        nerd = False
    else:
        nerd = detect_nerd_fonts(saved=fm._settings.nerd_fonts)
    fm.set_nerd_fonts(nerd)
    fm._gui_session = False  # #92: Open in Editor/Open in Terminal's TUI-subshell half
    _wrap_quit(fm)  # real terminal: raw mode, live redraw on key events
    fm.start_live_title()
    fm.request_startup_focus()  # arrow keys work from frame one, not only after a click
    try:
        fm.app.run_tui()
    except _Quit:
        pass
    finally:
        # Ctrl-C, or any exit `_request_quit` never saw: write whatever
        # change the settings debounce is still holding back.
        fm._flush_settings()
        _write_choosedir(choosedir, fm.cursor.path)
    return 0


def _run_native(fm: FileManager, choosedir: str | None) -> int | None:
    """Opens the native window. Returns the exit code, or `None` when this
    host turned out unable to run the built backend (`UnsupportedError`) and
    nothing was shown -- the caller decides whether to fall back."""
    fm.enable_fs_watch()
    _wrap_quit(fm)  # OS window: AppKit / GTK / Win32 per the built feature
    fm.live_title = True  # `run_native(title=...)` sets the initial one
    # Only safe to flip right here, right before the one call that actually
    # opens a real native window -- see `FileManager.native_window_chrome`/
    # `native_tray`'s own docs for why this reads the *built* backend.
    fm.native_window_chrome = _NATIVE_BACKEND == "macos"
    # On a `gtk` build, only opt into the tray when a StatusNotifierWatcher
    # is reachable (stock GNOME has none); see `native_chrome.py`.
    fm.native_tray = _NATIVE_BACKEND in ("gtk", "macos", "win") and (
        _NATIVE_BACKEND != "gtk" or _gtk_tray_watcher_reachable()
    )
    fm.native_icons = os_icons_enabled()
    fm.pixel_badges = _NATIVE_BACKEND in ("gtk", "macos", "win")  # #94: real OS file icons
    if fm.pixel_badges:
        from .views import details

        details.use_native_column_weights()  # Finder-like Name/Kind widths
    fm._apply_native_theme()  # the engine default theme otherwise shows through
    fm.native_titlebar_search = _NATIVE_BACKEND == "macos"  # #219: title-bar-band search field
    # Drawn Windows title bar (menu + drag gap + window buttons): built and
    # tested headless, but quadraui 0.26.0's Windows window keeps its OS
    # caption even with `client_side_titlebar=True` (a bare quadraui app does
    # too: caption style still set, 31px non-client area), so enabling it now
    # would show two sets of window buttons. Flip on once that works upstream.
    fm.client_side_titlebar = False
    fm._gui_session = True  # #92: Open in Terminal spawns the OS terminal app
    try:
        run_native = fm.app.run_native
        # `client_side_titlebar` only means anything on `macos` (ignored
        # elsewhere); `app_id`/`icon_name` only on a gtk build.
        run_native(
            title=fm.window_title,
            client_side_titlebar=fm.native_titlebar_search or fm.client_side_titlebar,
            **_native_identity_kwargs(run_native),
        )
    except _Quit:
        pass
    except UnsupportedError as exc:
        # Built in, but this host can't run it (no GTK 4.10+ runtime, ...).
        sys.stderr.write(f"quadrafiles: {exc}\n")
        return None
    finally:
        # The OS close button returns from `run_native` without going
        # through `_request_quit`: flush the debounced settings.
        fm._flush_settings()
        _write_choosedir(choosedir, fm.cursor.path)
    return 0


_USAGE = """\
usage: quadrafiles [PATH] [options]

A Finder-style file manager: a native window when this install has one, else
the terminal. PATH is the folder to open (default: your home folder).

  --tui                      force the terminal UI
  --native                   force a native window (error if unavailable)
  --nerd-fonts / --no-nerd-fonts
                             glyph icons in the terminal (auto-detected)
  --choosedir FILE           write the final folder to FILE on exit
  --install-desktop-entry    Linux: install the launcher entry and icon
  --uninstall-desktop-entry  Linux: remove them again
  --dump                     print the descriptor tree and exit
  --headless                 debugging: run headless and print the screen
  --version                  print the version and exit
  -h, --help                 show this help and exit
"""


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if "-h" in argv or "--help" in argv:
        sys.stdout.write(_USAGE)
        return 0
    if "--version" in argv:
        from . import __version__

        sys.stdout.write(f"quadrafiles {__version__}\n")
        return 0
    choosedir, argv = _pop_value_flag(argv, "--choosedir")
    args = [a for a in argv if not a.startswith("--")]
    flags = {a for a in argv if a.startswith("--")}

    if "--install-desktop-entry" in flags:
        return install_desktop_entry()
    if "--uninstall-desktop-entry" in flags:
        return uninstall_desktop_entry()

    # No PATH: `FileManager(None)` restores #83's persisted tabs if any are
    # still there, else opens the home folder, as Finder/Explorer do.
    root = Path(args[0]).resolve() if args else None

    if "--dump" in flags:
        _dump_steps(root)
        return 0

    explicit_native = "--native" in flags and "--tui" not in flags
    if explicit_native and _NATIVE_BACKEND is None:
        # `hasattr(QuiApp, "run_native")` can't tell "no native backend"
        # from "built in, but this host can't run it" (quadraui#3081): the
        # *built* feature flag can; the missing-runtime case is caught
        # around the actual call, as `quadraui.UnsupportedError`.
        sys.stderr.write(_native_unavailable_message())
        return 2

    fm = FileManager(root)

    if "--reload" in flags:
        # Watch this module plus the mixin modules it is built from and
        # re-import whichever changed on save, keeping the session's state.
        fm.enable_hot_reload()

    if "--headless" in flags and not ({"--tui", "--native"} & flags):
        _run_headless(fm)  # Python owns the loop; prints the final screen
        return 0

    if "--tui" in flags:
        return _run_tui(fm, flags, choosedir)
    if explicit_native:
        code = _run_native(fm, choosedir)
        return 2 if code is None else code

    # Default: a native window when this build has one, else the terminal.
    if _NATIVE_BACKEND is not None:
        code = _run_native(fm, choosedir)
        if code is not None:
            return code
        sys.stderr.write("quadrafiles: falling back to the terminal UI.\n")
        # The native attempt consumed that QuiApp; start fresh for the TUI.
        fm = FileManager(root)
    return _run_tui(fm, flags, choosedir)


if __name__ == "__main__":
    raise SystemExit(main())
