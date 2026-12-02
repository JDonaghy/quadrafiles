"""The console entry point's `--native` guards.

Two distinct failure modes, since quadraui#3081 shipped the GTK backend in
the Linux wheels: `run_native` now always *exists* there (`hasattr` can't
tell "no native backend" apart from "backend built in, but this host can't
run it"), so the CLI has to tell them apart a different way --
`_NATIVE_BACKEND is None` for the first, catching `quadraui.UnsupportedError`
around the actual `run_native` call for the second.
"""

import quadraui

from quadrafiles import cli


def test_native_with_no_built_in_backend_prints_the_rebuild_hint(sample_tree, monkeypatch, capsys):
    """`_NATIVE_BACKEND is None` off the Linux-wheel-ships-GTK target (e.g.
    a source build with no matching Cargo feature): the fix is a rebuild,
    not an install."""
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", None)
    monkeypatch.setattr(cli, "_linux_wheel_ships_gtk", lambda: False)

    assert cli.main([str(sample_tree), "--native"]) == 2

    err = capsys.readouterr().err
    assert "terminal-only" in err
    assert f'MATURIN_PEP517_ARGS="--features {cli._NATIVE_FEATURE}"' in err
    assert "--no-cache-dir" in err
    assert "quadraui.git@" in err
    assert "--tui" in err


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
