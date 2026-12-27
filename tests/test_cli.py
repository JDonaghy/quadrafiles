"""The console entry point's `--native` guards.

Two distinct failure modes, since quadraui#3081 shipped the GTK backend in
the Linux wheels: `run_native` now always *exists* there (`hasattr` can't
tell "no native backend" apart from "backend built in, but this host can't
run it"), so the CLI has to tell them apart a different way --
`_NATIVE_BACKEND is None` for the first, catching `quadraui.UnsupportedError`
around the actual `run_native` call for the second.

A third, #265: `_NATIVE_BACKEND == "gtk"` with no `org.kde.
StatusNotifierWatcher` reachable on the session bus -- `GtkBackend::tray()`
returns `None` every time there, but the failure of the queued
`set_tray_icon`/`set_tray_tooltip`/`set_tray_menu` only surfaces once
`run_native`'s own event-flush applies them, which otherwise kills the
whole session on startup rather than raising something a `try`/`except`
around the `run_native` call itself could catch.
"""

import quadraui

import pytest
from pathlib import Path

from quadrafiles import cli
from quadrafiles.app import _key_event


def test_native_with_no_built_in_backend_prints_the_rebuild_hint(sample_tree, monkeypatch, capsys):
    """`_NATIVE_BACKEND is None` off the Linux-wheel-ships-GTK target (e.g.
    a source build with no matching Cargo feature): the fix is a rebuild,
    not an install."""
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", None)
    monkeypatch.setattr(cli, "_linux_wheel_ships_gtk", lambda: False)

    assert cli.main([str(sample_tree), "--native"]) == 2

    err = capsys.readouterr().err
    assert "terminal-only" in err
    assert f"--features {cli._NATIVE_FEATURE}" in err
    assert "@<pin>" not in err
    assert "git+" not in err
    assert "--tui" in err


def test_the_macos_hint_points_at_the_pypi_wheel(sample_tree, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", None)
    monkeypatch.setattr(cli, "_linux_wheel_ships_gtk", lambda: False)
    monkeypatch.setattr(cli.sys, "platform", "darwin")
    assert "pip install -U quadraui" in cli._native_unavailable_message()


def test_the_wheel_target_check_accepts_aarch64(monkeypatch):
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.setattr(cli.platform, "machine", lambda: "aarch64")
    monkeypatch.setattr(cli.platform, "libc_ver", lambda: ("glibc", "2.39"))
    assert cli._linux_wheel_ships_gtk()
    monkeypatch.setattr(cli.platform, "libc_ver", lambda: ("glibc", "2.35"))
    assert not cli._linux_wheel_ships_gtk()


def _spy_modes(monkeypatch):
    calls = []
    monkeypatch.setattr(quadraui.QuiApp, "run_tui", lambda self, *a, **k: calls.append("tui"))
    monkeypatch.setattr(quadraui.QuiApp, "run_native", lambda self, *a, **k: calls.append(("native", k)))
    return calls


def test_bare_invocation_opens_the_terminal_ui_without_a_native_backend(sample_tree, monkeypatch):
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", None)
    calls = _spy_modes(monkeypatch)
    assert cli.main([str(sample_tree)]) == 0
    assert calls == ["tui"]


def test_bare_invocation_opens_a_native_window_when_the_backend_exists(sample_tree, monkeypatch):
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", "win")
    calls = _spy_modes(monkeypatch)
    assert cli.main([str(sample_tree)]) == 0
    assert [c[0] for c in calls] == ["native"]
    assert "app_id" not in calls[0][1]  # only passed on gtk


def test_bare_invocation_falls_back_to_the_terminal_when_native_cannot_run(sample_tree, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", "gtk")
    calls = []

    def _unsupported(self, *a, **k):
        raise quadraui.UnsupportedError("no GTK 4.10+ runtime")

    monkeypatch.setattr(quadraui.QuiApp, "run_native", _unsupported)
    monkeypatch.setattr(quadraui.QuiApp, "run_tui", lambda self, *a, **k: calls.append("tui"))
    assert cli.main([str(sample_tree)]) == 0
    assert calls == ["tui"]
    assert "falling back" in capsys.readouterr().err


def test_headless_flag_keeps_the_debug_run(sample_tree, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", "gtk")
    calls = _spy_modes(monkeypatch)
    assert cli.main([str(sample_tree), "--headless"]) == 0
    assert calls == []
    assert "folder=" in capsys.readouterr().out


def test_gtk_native_passes_app_id_and_icon_name_when_supported(sample_tree, monkeypatch):
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", "gtk")
    monkeypatch.setattr(cli, "_gtk_tray_watcher_reachable", lambda: False)
    calls = _spy_modes(monkeypatch)
    monkeypatch.setattr(cli, "_supports_kwarg", lambda f, name: name in ("app_id", "icon_name"))
    assert cli.main([str(sample_tree), "--native"]) == 0
    kwargs = calls[0][1]
    assert kwargs["app_id"] == cli.APP_ID and kwargs["icon_name"] == cli.ICON_NAME


def test_gtk_native_skips_identity_kwargs_the_build_lacks(sample_tree, monkeypatch):
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", "gtk")
    monkeypatch.setattr(cli, "_gtk_tray_watcher_reachable", lambda: False)
    calls = _spy_modes(monkeypatch)
    monkeypatch.setattr(cli, "_supports_kwarg", lambda f, name: False)
    assert cli.main([str(sample_tree), "--native"]) == 0
    assert "app_id" not in calls[0][1] and "icon_name" not in calls[0][1]


@pytest.mark.parametrize("backend", ["macos", "win", "gtk"])
def test_native_window_gets_the_app_icon_on_every_backend(sample_tree, monkeypatch, backend):
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", backend)
    monkeypatch.setattr(cli, "_gtk_tray_watcher_reachable", lambda: False)
    calls = _spy_modes(monkeypatch)
    monkeypatch.setattr(cli, "_supports_kwarg", lambda f, name: name == "icon")
    assert cli.main([str(sample_tree), "--native"]) == 0
    icon = calls[0][1]["icon"]["Path"]
    assert icon.endswith("quadrafiles-512.png") and Path(icon).stat().st_size > 0


def test_install_and_uninstall_desktop_entry(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "platform", "linux")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert cli.main(["--install-desktop-entry"]) == 0
    desktop = tmp_path / "applications" / f"{cli.APP_ID}.desktop"
    text = desktop.read_text()
    assert "Exec=" in text and "Icon=quadrafiles" in text
    assert f"StartupWMClass={cli.APP_ID}" in text
    assert (tmp_path / "icons/hicolor/scalable/apps/quadrafiles.svg").read_text().lstrip().startswith("<")
    assert (tmp_path / "icons/hicolor/256x256/apps/quadrafiles.png").stat().st_size > 0
    assert cli.main(["--uninstall-desktop-entry"]) == 0
    assert not desktop.exists()
    assert not (tmp_path / "icons/hicolor/scalable/apps/quadrafiles.svg").exists()


def test_desktop_entry_refuses_politely_off_linux(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(cli.sys, "platform", "darwin")
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    assert cli.main(["--install-desktop-entry"]) == 2
    assert "only supported on Linux" in capsys.readouterr().err
    assert list(tmp_path.iterdir()) == []


def test_native_with_backend_built_but_unsupported_at_runtime_exits_cleanly(sample_tree, monkeypatch, capsys):
    """`_NATIVE_BACKEND` names a built feature (so the early guard passes),
    but the actual `run_native()` call raises `quadraui.UnsupportedError`
    (e.g. no GTK 4.10+ runtime on this particular host). The CLI prints that
    exception's own message and exits non-zero -- no traceback."""
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", "gtk")

    def _raise_unsupported(self, *args, **kwargs):
        raise quadraui.UnsupportedError("no GTK 4.10+ runtime found; install libgtk-4-1 (apt) or gtk4 (dnf)")

    monkeypatch.setattr(quadraui.QuiApp, "run_native", _raise_unsupported)

    assert cli.main([str(sample_tree), "--native"]) == 2

    err = capsys.readouterr().err
    assert "no GTK 4.10+ runtime found" in err
    assert "Traceback" not in err


def test_native_skips_the_tray_on_gtk_with_no_status_notifier_watcher(sample_tree, monkeypatch):
    """#265: with no watcher reachable, `cli.main` must never flip
    `fm.native_tray` on for a `gtk` build -- faking `run_native` to
    actually dispatch a key event through the real `FileManager` (rather
    than monkeypatching it away entirely, like the two tests above)
    reproduces the exact flush that crashed the real app: `_prime_native_chrome`
    runs on the first dispatch of whichever loop is pumping events, so if
    `native_tray` were still `True` here this `fm.step` call would raise
    the same `InternalError: set_tray_icon: Unsupported` the bug report
    hit, since the headless `TuiBackend` this test actually drives has no
    tray either."""
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", "gtk")
    monkeypatch.setattr(cli, "_gtk_tray_watcher_reachable", lambda: False)
    captured: dict[str, object] = {}
    real_file_manager = cli.FileManager

    def _capturing_file_manager(*args, **kwargs):
        fm = real_file_manager(*args, **kwargs)
        captured["fm"] = fm
        return fm

    monkeypatch.setattr(cli, "FileManager", _capturing_file_manager)

    def _fake_run_native(self, *args, **kwargs):
        captured["fm"].step(_key_event({"Named": "Down"}))

    monkeypatch.setattr(quadraui.QuiApp, "run_native", _fake_run_native)

    assert cli.main([str(sample_tree), "--native"]) == 0
    assert captured["fm"].native_tray is False


def test_native_unavailable_message_recommends_installing_gtk_on_the_wheel_target(monkeypatch):
    """On the exact host the Linux wheel ships GTK for (x86_64, glibc
    2.39+), the no-built-in-backend message points at installing the GTK 4
    runtime, not a source rebuild -- that target never needs one."""
    monkeypatch.setattr(cli, "_linux_wheel_ships_gtk", lambda: True)

    msg = cli._native_unavailable_message()

    assert "GTK 4" in msg
    assert "apt install libgtk-4-1" in msg
    assert "dnf install gtk4" in msg
    assert "MATURIN_PEP517_ARGS" not in msg


def test_help_and_version_print_and_exit_without_starting_the_app(capsys):
    from quadrafiles import __version__, cli

    assert cli.main(["--help"]) == 0
    assert "usage: quadrafiles" in capsys.readouterr().out
    assert cli.main(["-h"]) == 0
    assert cli.main(["--version"]) == 0
    assert __version__ in capsys.readouterr().out
