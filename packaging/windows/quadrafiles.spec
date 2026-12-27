# PyInstaller spec for the Windows build: one folder holding
#   quadrafiles.exe      windowed, opens the native window (Start menu / desktop)
#   quadrafiles-tui.exe  console, always the terminal UI
# Build it with `packaging/windows/build.ps1`, which sets the version and
# checks that quadraui carries the Windows native backend; Inno Setup
# (`installer.iss`) then wraps the folder into `Quadrafiles-<version>-setup.exe`.

import os

from PyInstaller.utils.hooks import collect_data_files

repo_root = os.path.abspath(os.path.join(SPECPATH, "..", ".."))
ICON = os.path.join(SPECPATH, "quadrafiles.ico")

# `app.py` reads `_NATIVE_BACKEND` straight from the compiled extension; the
# extension's own data files ship beside it. quadrafiles' own assets (the
# window icon passed to `run_native`) are package data, not imports.
HIDDEN = ["quadraui._quadraui"]
DATAS = collect_data_files("quadraui") + collect_data_files("quadrafiles")
# The pytest plugin and the hot-reloader are dev-only.
EXCLUDES = ["quadraui.testing", "pytest", "_pytest", "tkinter"]


def analysis(script):
    return Analysis(
        [os.path.join(SPECPATH, script)],
        pathex=[os.path.join(repo_root, "src")],
        hiddenimports=HIDDEN,
        datas=DATAS,
        excludes=EXCLUDES,
        noarchive=False,
    )


gui = analysis("gui_launcher.py")
tui = analysis("tui_launcher.py")

gui_exe = EXE(PYZ(gui.pure), gui.scripts, [], exclude_binaries=True,
              name="quadrafiles", console=False, icon=ICON)
tui_exe = EXE(PYZ(tui.pure), tui.scripts, [], exclude_binaries=True,
              name="quadrafiles-tui", console=True, icon=ICON)

COLLECT(
    gui_exe, gui.binaries, gui.datas,
    tui_exe, tui.binaries, tui.datas,
    name="quadrafiles",
)
