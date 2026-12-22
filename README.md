# quadrafiles

A cross-backend **file manager** built on [quadraui](https://github.com/JDonaghy/quadraui)'s
Python bindings. One set of descriptors drives the whole UI; the **same Python code**
runs in your terminal (TUI) and as a **native desktop window** — only the final `run_*`
call differs per platform. The flagship *"prototype in your terminal, ship a native GUI
for free"* demo.

Seeded from quadraui-py's `examples/file_manager.py` and grown into a standalone app.

## Run

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"          # pulls the pinned quadraui wheel from PyPI (prebuilt, no Rust)
quadrafiles                   # headless: Python drives the loop, prints the final screen
quadrafiles ~/some/dir --tui  # real terminal
quadrafiles ~/some/dir --native   # native OS window (macOS/Windows wheels; Linux too on x86_64/glibc 2.39+, else TUI-only)
quadrafiles ~/some/dir --tui --reload  # hot-reload edits to the app's own source
quadrafiles ~/some/dir --dump # descriptor dump
```

### Running native on macOS

From the repo root, `.venv/bin/quadrafiles ~/Downloads --native` opens the native window
(`--tui` gives the terminal version of the same app). Several things only exist natively
(OS file icons/thumbnails, the title-bar search field, window chrome), so judge visual
changes in both. A Linux wheel may be TUI-only; from a terminal the app menu reads "Python"
(see below).

### As a macOS app

`--native` from a terminal runs as an unbundled script: the app menu reads "Python"
(Homebrew's `Python.app` names the process), and since macOS 14 a terminal that won't
yield focus (Ghostty) keeps its own menu bar in front. A real `.app` bundle fixes both:

```bash
sh scripts/build-macos-app.sh           # dist/Quadrafiles.app (PyInstaller)
sh scripts/build-macos-app.sh --dmg     # + dist/Quadrafiles-<version>.dmg
open "dist/Quadrafiles.app"          # opens on ~; or: open -a "dist/Quadrafiles.app" --args ~/src
```

The bundle has its own privacy grants, so the first look at Desktop/Documents/Downloads
asks for permission. The build is ad-hoc signed and only runs on the Mac that built it.
To run it on other Macs, set `CODESIGN_IDENTITY="Developer ID Application: …"`; with
`--dmg` and `APPLE_ID`/`APPLE_TEAM_ID`/`APPLE_APP_SPECIFIC_PASSWORD` also set, the
script notarizes and staples the `.dmg` itself. The quadraui wheel is arm64-only, so
the app is too. A tag push (`v*`) builds this the same way on `macos-latest` and
attaches the `.dmg` to the GitHub release (`.github/workflows/release.yml`); see that
file for the signing secrets it looks for.

The virtualenv is not optional: `quadraui` is only ever installed into it (never
into the system Python), so `pytest` must run with that env active —

```bash
. .venv/bin/activate && pytest -q
```

That command also works in a bare checkout, with nothing provisioned, because
`.venv/bin/activate` is **tracked in git** as a bootstrap: sourcing it resolves an
environment that can import `quadraui` + `pytest` and puts it first on `PATH`, the way a
real activate script would. Equivalently, `scripts/test.sh` runs the suite directly and
forwards its arguments to `pytest`:

```bash
sh scripts/test.sh                       # whole suite, -q
sh scripts/test.sh tests/test_actions.py # one file
```

Both go through `scripts/bootstrap-env.sh`, which uses the active environment when it can
already import `quadraui`, falls back to an in-tree `.venv`, and otherwise creates a
virtualenv shared across worktrees and keyed by the pinned quadraui version (a prebuilt
wheel install — seconds, no Rust compile). Provisioning a real in-tree
virtualenv (`python3.12 -m venv .venv`, as under [Run](#run)) overwrites the bootstrap
with the generated activate script, which is fine — a provisioned venv needs no
bootstrap. `git` then reports `.venv/bin/activate` as modified until
`git checkout .venv/bin/activate` restores it; nothing else under `.venv/` is tracked.

## Status / roadmap

| Tranche | Scope | State |
|---|---|---|
| **T0** | File-list tabs + navigation (lazy-loaded, cross-backend) | ✅ seeded baseline |
| **Sidebar** | Finder/Explorer/Nautilus places sidebar; Explorer-style tabs with history, address bar, open-in-place | ✅ macOS TUI; native + Windows/Linux verification pending (#42, #43) |
| **T1** | Open / reveal / move-to-trash, context menu, delete-confirm dialog, undo toast | ✅ all backends ([known limits](#known-limits)) |
| **T2** | Filter/search box, F2 rename, column sort + resize | ✅ all backends ([known limits](#known-limits)) |
| **Preview** | Read-only preview pane for the selected file | ✅ all backends |
| **T3** | OS-theme match, keybindings, notifications | ✅ all backends |
| **Hover tooltips** | Delayed show/auto-dismiss pointer-hover tooltips on the sidebar and details rows | ✅ all backends; native manual verification pending |
| **T4** | Window title + dirty-dot + tray + cursor shapes (native) | ✅ landed; native manual verification pending |
| **Search** | Always-visible search field in the address bar (`⌘F`/click); live search tab over subfolders, or This Mac via Spotlight on macOS, with a Where column (#56) | ✅ TUI; native + Spotlight manual verification pending |
| **Finder parity** | Finder-style toolbar (folder title, View/Sort By/Tag/Share/"..." dropdowns; opt-in Path Bar), Gallery view with per-type tiles and an inspector pane, async OS icons on native, first-item auto-selection, global spacing | ✅ TUI; native manual verification pending |
| **Menu bar** | A real menu bar (`Alt+<letter>`/click, arrow nav, Esc) -- File > New Folder/New Tab/Find…, View > Hide/Show Sidebar, Hide/Show Preview | ✅ TUI; native macOS fixed upstream, awaiting a quadraui release (JDonaghy/quadraui#2560, see [known limits](#known-limits)) |

Hover tooltips work on every backend, TUI, headless and native alike. They're driven by
the app's own delayed-show/auto-dismiss timers through `QuiAppWaker.post_after`, which
`run_native` swaps onto the live GTK/AppKit/Win32 backend before handing control to its
event loop — see `app.py`'s "chrome: hover tooltips" section doc.

## Testing — black-box is the acceptance bar

Every behavior-changing PR ships a **black-box test** that drives the running app
(headless TUI backend) and asserts on its rendered `screen()` — see `tests/`. That
suite is the CI oracle, and `scripts/test.sh` is the entry point CI runs. Native-backend
behavior (the window/tray and native file ops) is verified manually.

## Known limits

`QuiApp` holds its one mutable borrow for the whole dispatch of an event, so a handler
or render callback cannot call back into it — the overlay surfaces (`show_overlay`'s
`"message_dialog"` / `"context_menu"` / `"toast"` kinds) and the OS actions
(`open_path` / `reveal_in_file_manager` / `move_to_trash` / `restore_from_trash`) are
reached through the deferred-action handle `QuiApp.actions()` returns instead.
`FileManager` obtains that handle once in `__init__` and the handler calls it directly;
every pump — `QuiApp.step`, `run_tui()`, and `run_native()`'s GTK/AppKit/Win32 loops —
drains the queue right after the dispatch that filled it, so the dialog, menu, toast and
OS calls land on **every** backend from the same unchanged Python.

The toast's **Undo** button restores the trashed path for real, via
`restore_from_trash`. It is one-shot per delete: a second restore of the same path finds
nothing in the trash and fails *inside* the pump, where the app cannot catch it, so a
repeat click is refused ("nothing left to undo") instead of queued. On **macOS** there
is no programmatic trash-restore API to delegate to, so the button is not offered there
at all (`UNDO_SUPPORTED` in `app.py`) — a host capability, not a backend branch.

A right-click on a details row selects it and opens its own context menu, and a
right-click on the grid's own empty space (below/between rows) opens the same menu
with nothing selected. The sidebar tree has no equivalent yet — `Menu`/`Shift+F10` are
still the only way to open a context menu there, or anywhere from the keyboard alone.

The menu bar is a real, interactive menu bar in every sense that matters —
open/close, hover-to-switch, `Alt+<letter>` mnemonics, arrow-key navigation, Esc to
close — on the TUI. Open/close state is entirely engine-internal; this app never
tracks it and never sees anything but `MenuActivated` once a real leaf item (not a
parent with its own submenu) is chosen. A `Tab` stop in its own right now (the
installed quadraui build's `MenuBar` is a widget-contract widget), so `Alt+<letter>`
only opens a menu once the strip itself already has focus — the first `Tab` of a
fresh session, ahead of the sidebar/details pane.

On native macOS, the `install_menu_bar` path is supposed to hoist a `menu_bar` leaf
into the real `NSApp.mainMenu` for free, with no macOS-specific call site required.
At quadraui 0.11.0, a `menu_bar` leaf nested inside a `split` (the shape this app
uses, to pin it to one row the same way the toolbar used to be) never installed there:
the system menu bar showed only AppKit's own unbundled-script boilerplate (`Python`,
File, Edit, View, Window, Help — View's own generic `Show Tab Bar`/`Enter Full
Screen`, not ours), filed as JDonaghy/quadraui#2560. That landed in quadraui 0.12.0 —
not independently re-verified here against a real macOS window (native behavior is
manual-verification-only, see "Testing" above), but the exact symptom this paragraph
used to describe.
Launching from some terminal emulators (seen
with Ghostty) hits a separate, broader problem first — the app never activates as the
foreground process at all (JDonaghy/quadraui#2561, same class of bug as #1333). The
[app bundle](#as-a-macos-app) sidesteps it: LaunchServices activates a bundled app.

The left pane is the host OS's own sidebar (Finder's Favorites/iCloud/Locations on
macOS, Explorer's Quick access/This PC on Windows, Nautilus's places on Linux), even in
the TUI. Picking a place shows it in the current tab. The tabs browse like Explorer's:
opening a folder navigates in place, each tab keeps its own Back/Forward history
(Backspace/`[` and `]`), the opt-in Path Bar's (View > Show Path Bar) breadcrumbs jump to any
ancestor, `t` opens a new tab and `w` closes one. Arrow keys act on whichever pane has
key focus (the list by default; Tab switches). In the list, Right opens the selected
folder and Left goes up, selecting the folder you came from. With no PATH the app opens
on the home folder. See [`docs/VISION.md`](docs/VISION.md) for the intended UX.

In the TUI, codicon glyphs (sidebar places, grid markers) need Nerd Font
symbols. `--tui` turns them on automatically in terminals that bundle them (Ghostty,
kitty, WezTerm; detected through tmux too); force it with `--nerd-fonts` /
`--no-nerd-fonts` or `QUADRAFILES_NERD_FONTS=1`/`0`. Without them, sidebar places
show plain-Unicode symbols (`⌂` home, `↓` Downloads, `▤` volumes...).

With a Nerd Font available, each grid row leads its name with a type-specific
codicon marker (media, PDF, zip, JSON, Markdown, source code, folder), matching
the Kind column.

Every tab's address bar ends in an always-visible **search field** (`⌕ Search`), the
equivalent of Finder's toolbar search. Click it, or press `⌘F`/`Ctrl+F` (or File > Find…),
and type. Search is live: the first letter opens a **search tab** listing every match below
the folder you were browsing, each with a **Where** column, and it updates as you type.
Enter keeps the results and gives the keyboard back to the list. Esc ends the search and
closes the tab. On macOS the tab's address bar toggles between that folder and **This Mac**
(Spotlight's `mdfind`). Both match names only, and skip dotfiles. Results stream in from
a background search (it stops at 1,000). Opening a folder result browses into it, and Back
returns to the results. `r` re-runs the search and `w` closes the tab. The field is drawn
text, not a full text box, because quadraui's `text_input` is always bordered and three
rows tall: you can type and Backspace, but you can't move the cursor or select text in it.

Press `/` for a live filter box over the active details table (Esc clears it, Enter
keeps it applied and closes the box), `F2` to inline-rename the selected row (Enter commits a real rename on disk, Esc cancels), and click a details
column header (Name/Size/Modified/Kind) to sort by it, click again to reverse — the active
header shows a `▲`/`▼` marker. A rename is rejected (with a status-bar message, not a
crash) if the typed name contains a path separator or starts with `.`: this app's model
never lists dotfiles, so renaming onto one would just make the entry vanish on the next
refresh.

A single click on a details-table row selects it and loads it into the **preview
pane**; opening it with the OS's default app (or, for a folder, drilling in) needs a
double-click, Enter/`o` once the table has focus, or the context menu's Open — a plain
click never opens anything, so browsing the listing doesn't fire off an app per row. The
preview pane is a third region to the right of the details table behind its own
resizable divider: a one-line header names the selected file (with its size and modified
time, space permitting) and carries a `×` close control; below it, text content renders
read-only, pinned to the file's head, while binary or unreadable files show a short
`N bytes · <type>` placeholder instead. Press `p` (or click the header's `×`) to hide the
pane and give its width back to the details table; press `p` again to bring it back at
the same divider ratio.

## quadraui dependency

quadraui-py is released on PyPI as `quadraui`; this app pins it exactly (see
`pyproject.toml`, currently 0.10.1). Bump the version to pick up new quadraui features.

## License

MIT
