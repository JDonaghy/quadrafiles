# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

## [1.0.12] - 2027-01-01

### Fixed
- The list view stopped at the 100th entry of a bigger folder: neither the mouse wheel nor the arrow keys could go further. It now keeps rows loaded ahead of the scroll position and the selection, so a folder of any size scrolls to the end.

### Added
- The list view has a scrollbar.

### Changed
- A little less work on every keystroke and wheel notch in a big folder (the filename-collision scan is cached), which matters most on slower machines.

## [1.0.11] - 2027-01-01

### Changed
- The terminal UI now paints Nerd Font icons by default, instead of only in Ghostty, kitty and WezTerm (so Windows Terminal and other terminals get them). Apple Terminal, the Linux console and a native Windows console keep the plain-Unicode icons, as before.

### Added
- View > Use Nerd Font Icons (terminal only) turns the icons off or on and remembers the choice in `settings.json` (`"nerd_fonts"`); it applies the next time you start quadrafiles. `--nerd-fonts`, `--no-nerd-fonts` and `QUADRAFILES_NERD_FONTS` still override it for one run.

## [1.0.10] - 2027-01-01

### Added
- File > Quit (Ctrl-Q / ⌘Q), for Windows and Linux users who look for it in the File menu.

### Changed
- The terminal's toolbar is now a full-width row above the panes, as on Windows and Linux windows. Gallery's inspector used to squeeze it into the left pane and drop the view buttons. Tab now passes through the toolbar on its way from the menu bar to the sidebar.

### Fixed
- Opening a folder with thousands of files was very slow on a slow filesystem (a Windows drive seen from WSL took about 30 s for 5,000 files). Each entry is now stat'ed once instead of up to seven times, and on a slow filesystem the calls run in parallel: the same folder lists in about a second.

## [1.0.9] - 2027-01-01

### Added
- A single-file, terminal-only Linux binary (`quadrafiles-tui-<version>-linux-x86_64` and `-aarch64`), built by `release-linux.yml` and attached to each release. No Python or GTK needed.

### Changed
- The rename (and filter) box at the bottom of the window now shows a hint: "Enter to confirm, Esc to cancel".

### Fixed
- Right-clicking a file inside an expanded folder in List view opened the empty-space menu (New Folder, Sort By, no Rename) instead of the file's menu. Clicking such a row now selects it too.

## [1.0.8] - 2026-12-31

### Changed
- Requires quadraui 0.27.0: toolbar tooltips in the macOS title band now appear below the button instead of over the folder title, and Columns view paints a horizontal scrollbar when the columns overflow.

## [1.0.7] - 2026-12-30

### Changed
- README screenshots regenerated from the current build (native and terminal).
- README states the size of the code base (about 10,000 lines of Python), with `scripts/count_loc.py` to recount it.

## [1.0.6] - 2026-12-29

### Fixed
- The app exited on the first keystroke in the search field when View > Show Path Bar was on (the Path Bar and the search tab's address bar shared one element id, which the native renderer rejects).

## [1.0.5] - 2026-12-29

### Changed
- macOS title-band toolbar: tighter spacing between the view buttons, and Back and Forward are the same size.

## [1.0.4] - 2026-12-28

### Changed
- Requires quadraui 0.26.0 (fixes macOS scroll direction, adds the toolbar button `rect`, tree-table `cell_padding_x` and window controls).
- Toolbar dropdowns open under the clicked button (its reported bounds) instead of guessing from the pointer.
- Native column gaps use the engine's cell padding instead of padding text with spaces.

## [1.0.3] - 2026-12-27

### Fixed
- Native windows: the menu row has vertical padding, so the labels are no longer cramped.

## [1.0.2] - 2026-12-27

### Added
- Windows installer (`Quadrafiles-<version>-setup.exe`, per-user, built by `release-windows.yml`)
  with a console `quadrafiles-tui.exe`.

### Fixed
- TUI: arrow keys now work from startup without a first click.
- Windows: right-aligned columns no longer run into the next column.

## [1.0.1] - 2026-12-27

### Fixed
- The window/Dock/taskbar icon: a pip-installed app showed the Python interpreter's icon on
  macOS and Windows because the app icon was never passed to quadraui. It is now passed on
  every native backend.

## [1.0.0] - 2026-12-26

### Added
- Finder-style file manager that runs in the terminal and as a native window from the
  same Python code on quadraui: Icons, List, Columns and Gallery (with inspector) views,
  tabs with per-tab history, places sidebar, menu bar, icon toolbar, optional Path Bar.
- Live search with a Where column (Spotlight on macOS), Quick Look, Get Info, Open With,
  multi-select, drag and drop, copy/cut/paste, rename, new folder, duplicate, Move to
  Trash with undo/redo.
- Application icon (`src/quadrafiles/assets/quadrafiles.svg`), PNG sizes, a Windows
  `.ico`, a macOS `.icns`, and a monochrome symbolic variant.
- `--install-desktop-entry` / `--uninstall-desktop-entry` on Linux, and a GTK application
  id and icon name so desktops match the window to its launcher.
- Terminal toolbar that drops buttons gracefully as the window narrows instead of cutting
  one in half.
- Refreshed showcase capture script covering every view, and a README and CONTRIBUTING
  guide for PyPI.

### Changed
- Bare `quadrafiles` opens a native window when this install has a native backend, else
  the terminal UI (falling back with a message if the native window cannot start).
  `--headless` is now the old debug run.
- Per-platform native-support hints in error messages (macOS reinstall advice, Windows
  source build, Linux glibc and GTK requirements).
- Declared support for Python 3.13 and 3.14.
- Requires `quadraui==0.25.0`, the first release with a macOS (universal2) wheel, so
  `pip install quadrafiles` gives a native window on macOS, Windows and Linux.

### Removed
- The dead row-hover tooltip subsystem (tree/details pointer-hover timers, `tooltip_payload`, `hover_tooltips_enabled`): the engine no longer reports row hits, so it never showed anything. Toolbar and other widgets' own `tooltip` fields are unaffected.

### Fixed
- A back-button colour test no longer depends on `$COLORFGBG`, which failed on CI.
