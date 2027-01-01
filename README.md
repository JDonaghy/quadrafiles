<p align="center">
  <img src="https://raw.githubusercontent.com/JDonaghy/quadrafiles/main/src/quadrafiles/assets/quadrafiles.svg" alt="quadrafiles logo" width="128">
</p>

# quadrafiles

A Finder-style **file manager** for the terminal and the desktop, written in Python.
It is the flagship demo of [**quadraui**](https://github.com/JDonaghy/quadraui), a
cross-backend UI toolkit: one set of Python descriptors drives a terminal UI and a
native window on macOS, Windows and Linux (GTK). *Prototype in your terminal, ship a
native GUI for free.* quadrafiles is a real, usable file manager, but its main job is to
show what quadraui can do, and to find what it can't yet.

## Screenshots

**Native window** (the same app, same code):

| Icons | List |
|---|---|
| ![Icons view, native](https://raw.githubusercontent.com/JDonaghy/quadrafiles/main/docs/showcase/native-icons.png) | ![List view, native](https://raw.githubusercontent.com/JDonaghy/quadrafiles/main/docs/showcase/native-list.png) |
| **Columns** | **Gallery with inspector** |
| ![Columns view, native](https://raw.githubusercontent.com/JDonaghy/quadrafiles/main/docs/showcase/native-columns.png) | ![Gallery view, native](https://raw.githubusercontent.com/JDonaghy/quadrafiles/main/docs/showcase/native-gallery.png) |

**Terminal** (`quadrafiles --tui`, nothing but a terminal and Python):

| List | Gallery with inspector |
|---|---|
| ![List view, terminal](https://raw.githubusercontent.com/JDonaghy/quadrafiles/main/docs/showcase/list.svg) | ![Gallery view, terminal](https://raw.githubusercontent.com/JDonaghy/quadrafiles/main/docs/showcase/gallery.svg) |

## Install

```bash
pipx install quadrafiles        # or: uv tool install quadrafiles
# or into an environment:
pip install quadrafiles
```

Python 3.10 or newer. quadraui ships prebuilt wheels, so there is no Rust toolchain to
install.

### What runs where

| Platform | Terminal (`--tui`) | Native window (`--native`) |
|---|---|---|
| **Linux** x86_64 / aarch64, glibc 2.39+ | yes | yes, via GTK. Needs a GTK 4.10+ runtime (`libgtk-4-1` on Debian/Ubuntu, `gtk4` on Fedora). Lightly tested. |
| **Windows** | yes | yes (Win32). Lightly tested. |
| **macOS** (Apple silicon and Intel) | yes | yes (AppKit), from the universal2 wheel. |
| Other Linux (older glibc, musl) | yes | build quadraui from source with the `gtk` feature |

Without a native backend, `quadrafiles` starts in the terminal instead and says so.

**Linux terminal-only binary.** Each GitHub release also attaches
`quadrafiles-tui-<version>-linux-x86_64` and `...-linux-aarch64`: a single file that always
starts the terminal UI and needs no Python and no GTK. Download it, `chmod +x` it and run
it. It needs glibc 2.39 or newer (Ubuntu 24.04, Debian 13, Fedora 40, Mint 22 or later).

**Windows installer.** Each GitHub release also attaches `Quadrafiles-<version>-setup.exe`:
a per-user installer (no admin prompt) that adds a Start-menu entry and an optional desktop
shortcut, plus `quadrafiles-tui.exe` for the terminal UI. It is not code-signed, so
SmartScreen shows "Windows protected your PC" on first run: click "More info", then "Run
anyway". `pipx install quadrafiles` avoids that.

**macOS `.dmg`.** Each GitHub release also attaches a `Quadrafiles-<version>.dmg`. It is
ad-hoc signed, not notarized, so macOS blocks a downloaded copy on first launch. After
dragging it to Applications, clear the quarantine flag once and open it as normal:

```bash
xattr -dr com.apple.quarantine /Applications/Quadrafiles.app
```

(Or use System Settings, Privacy & Security, "Open Anyway".) `pipx install quadrafiles`
has no such prompt.

## Run

```bash
quadrafiles                 # a native window if available, else the terminal UI
quadrafiles ~/Downloads     # start in a folder
quadrafiles --tui           # force the terminal UI
quadrafiles --native        # force a native window (error if unavailable)
```

With no folder it opens your home directory. Other flags: `--reload` (hot-reload the
app's own source while developing), `--nerd-fonts` / `--no-nerd-fonts` (glyph icons in
the terminal, for one run), `--dump` (print the
descriptor tree).

**Nerd Font icons in the terminal.** The terminal UI paints Nerd Font glyphs by default
(except in Apple Terminal, the Linux console and a native Windows console, which lack the
symbols) and falls back to plain Unicode icons where you turn them off. If the icons show as
empty boxes, choose View > Use Nerd Font Icons to switch them off; the choice is remembered
and applies the next time you start quadrafiles. `--nerd-fonts` / `--no-nerd-fonts` or
`QUADRAFILES_NERD_FONTS=1|0` override it for one run, and `"nerd_fonts"` in `settings.json`
holds the saved choice (remove it to go back to the default).

**Linux desktop entry and icon.** To get a launcher entry and the taskbar icon:

```bash
quadrafiles --install-desktop-entry     # writes under $XDG_DATA_HOME
quadrafiles --uninstall-desktop-entry
```

## Features

- **Four views:** Icons, List, Columns and Gallery (large preview over a filmstrip, with
  Finder's inspector pane), switchable from the toolbar or the View menu, and remembered
  per folder.
- **Finder-style chrome:** a menu bar, a toolbar with Back/Forward, the folder title,
  view switcher, Sort By, Tag, Share and a "…" menu, a places sidebar, an optional Path
  Bar, and a status bar.
- **Tabs:** each with its own Back/Forward history.
- **Search:** an always-visible search field with live results from a background scan,
  each with a Where column. On macOS it can also search This Mac through Spotlight.
- **Selection and file operations:** multi-select (click, Shift and Ctrl/Cmd ranges),
  rename (F2), new folder, duplicate, copy/cut/paste, copy as pathname, drag and drop,
  Get Info, Open With, and Move to Trash with undo/redo. Deletion always goes through the
  trash; there is no hard delete.
- **Quick Look:** press Space for a preview overlay, then arrows to browse.
- **Context menus** on files, on empty space, and on column headers.
- **Sortable, resizable, reorderable columns** in List view.
- **Finder-like details:** the OS's own places in the sidebar, the system light/dark
  theme, hidden-file toggle, tooltips, and a window title and tray icon on native.
- **Local filesystems only.** Settings (tabs, layout, per-folder view) persist between runs.

## Keyboard shortcuts

Each action has one chord for the platform it runs on. The native macOS column is `Cmd`
where noted; everywhere else (Windows, Linux, terminal) uses `Ctrl`/`Alt`. Press `F1` in
the app for the full list for your session.

| Action | macOS | Windows / Linux / terminal |
|---|---|---|
| Open | `Cmd+O`, `Cmd+Down` | `Enter` |
| Enclosing folder | `Cmd+Up` | `Alt+Up` |
| Back / Forward | `Cmd+[` / `Cmd+]` | `Alt+Left` / `Alt+Right` (`[` / `]` anywhere) |
| Quick Look | `Space` | `Space` |
| View as Icons / List / Columns / Gallery | `Cmd+1` .. `Cmd+4` | `Ctrl+1` .. `Ctrl+4` (native only) |
| New tab / Close tab | `Cmd+T` / `Cmd+W` | `Ctrl+T` / `Ctrl+W` |
| Next / previous tab | `Cmd+Shift+]` / `Cmd+Shift+[` | `Ctrl+Tab` / `Ctrl+Shift+Tab` (terminal: `Ctrl+PageDown` / `Ctrl+PageUp`, `Alt+1`..`Alt+9` jumps) |
| New folder | `Cmd+Shift+N` | `Ctrl+Shift+N` (terminal: `F7`) |
| Rename | `F2` | `F2` |
| Get Info | `Cmd+I` | `Alt+Enter` |
| Move to Trash | `Cmd+Backspace`, `Delete` | `Delete` |
| Copy / Cut / Paste | `Cmd+C` / `Cmd+X` / `Cmd+V` | `Ctrl+C` / `Ctrl+X` / `Ctrl+V` |
| Duplicate | `Cmd+D` | context menu |
| Copy as Pathname | `Cmd+Alt+C` | context menu |
| Undo / Redo | `Cmd+Z` / `Cmd+Shift+Z` | `Ctrl+Z` / `Ctrl+Y` |
| Find | `Cmd+F` | `Ctrl+F` |
| Filter the current list | `/` | `/` |
| Go to Folder | `Cmd+Shift+G` | `Ctrl+L` |
| Go to Home / Desktop / Documents / Downloads | `Cmd+Shift+H` / `D` / `O`, `Cmd+Alt+L` | (sidebar) |
| Refresh | | `F5` (terminal also `Ctrl+R`) |
| Show hidden files | `Alt+.` | `Alt+.` |
| Context menu from the keyboard | | `Shift+F10` |
| Help / Quit | `F1` / `Cmd+Q` | `F1` / `Ctrl+Q` |

## Same code, two backends

quadrafiles builds one tree of descriptors from its state on every frame. Only the last
call differs per backend. A condensed version of what `app.py` and `cli.py` do:

```python
from quadraui.app import App, Text

class Demo:
    def __init__(self):
        self.app = App(80, 24, view=self.render, on_event=self.handle, quit_keys=True)

    def render(self, ctx=None):          # rebuilt every frame from plain attributes
        return Text("one set of descriptors", id="demo:hello")

    def handle(self, event):             # mutate state here; render() reflects it
        pass

demo = Demo()
demo.app.run_tui()                       # in a terminal ...
# demo.app.run_native(title="Demo")      # ... or as a native window, same code
```

## How it is built

`src/quadrafiles/app.py` holds the whole app: a `FileManager` owns a quadraui `App`, a
lazily scanned node model, a `render()` callback that returns the layout tree, and an
event handler. `views/` holds the per-view descriptor builders, `keymap.py` the
shortcut table, and `cli.py` the console entry. Design rules worth knowing: descriptors
are immutable once inserted, a handler never calls back into the running app, there are
no backend branches in the render path, and destructive operations only go through the
trash. [`docs/VISION.md`](docs/VISION.md) explains what the app is for and what it aims
at.

The app is about 10,000 lines of Python (version 1.0.11), counting code only: no blank
lines, comments or docstrings, which roughly double the raw line count. The tests add
about 9,700 more. `python scripts/count_loc.py` recounts both; update the figures here
now and then.

## Limitations

- **Tags and the share sheet are macOS-only.** Tags (and the Tag toolbar button) need
  macOS; the share sheet is the macOS native one.
- **OS file icons are opt-in and experimental.** The default is per-type badges on every
  backend (images still show their own picture). Set `QUADRAFILES_OS_ICONS=1` on a native
  backend to try real OS icons.
- **Windows and Linux native are lightly tested.** The terminal UI and macOS are the
  most exercised paths.
- **Terminal icons need a Nerd Font** for the file-type glyphs; without one you get plain
  Unicode symbols.
- The terminal search field is drawn text, not a full text box: you can type and use
  Backspace, but not move the cursor or select.
- Local filesystems only. No network shares, no cloud providers, no hard delete.

## Development

See [`CONTRIBUTING.md`](CONTRIBUTING.md) for environment setup and the black-box test
workflow, and [`CHANGELOG.md`](CHANGELOG.md) for what changed. Gaps found in quadraui
itself are filed on the [quadraui tracker](https://github.com/JDonaghy/quadraui/issues).

## License

MIT
