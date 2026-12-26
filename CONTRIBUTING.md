# Contributing

quadrafiles is a test bed for [quadraui](https://github.com/JDonaghy/quadraui) as much as
a file manager. Read [`docs/VISION.md`](docs/VISION.md) first. Gaps in the engine go on the
quadraui tracker; app-level work goes on this repo's issues.

## Setup

```bash
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"      # pulls the pinned quadraui wheel from PyPI (no Rust needed)
quadrafiles ~/some/dir --tui # try it
```

The virtualenv is not optional: `quadraui` is only installed into it, never into the system
Python, so `pytest` must run with that environment active.

### The tracked bootstrap `activate`

`.venv/bin/activate` is tracked in git as a bootstrap. Sourcing it resolves an environment
that can import `quadraui` and `pytest` and puts it first on `PATH`, so a bare checkout can
run `. .venv/bin/activate && pytest -q`. `scripts/test.sh` does the same and forwards its
arguments to `pytest`:

```bash
sh scripts/test.sh                       # whole suite
sh scripts/test.sh tests/test_actions.py # one file
```

Both go through `scripts/bootstrap-env.sh`, which uses the active environment if it can
already import `quadraui`, falls back to an in-tree `.venv`, and otherwise creates a
virtualenv shared across worktrees and keyed by the pinned quadraui version. Creating a
real `.venv` overwrites the bootstrap; `git checkout .venv/bin/activate` restores it.
Nothing else under `.venv/` is tracked.

## Tests

Black-box is the acceptance bar. Every behaviour-changing change ships a test that drives
the running app on the headless TUI backend and asserts on `screen()` /
`screen_contains()` (see `tests/conftest.py`). The full suite takes several minutes, so run
the files for your change (`pytest tests/test_<area>.py`) and shard the rest in CI.

Native-backend behaviour (window title, tray, native dialogs, OS-level open/reveal/trash)
cannot be asserted headless. Wire it, add a headless no-op assertion, and describe how you
verified it by hand in the PR.

## Design rules

- Descriptors are immutable once inserted; to change what is shown, rebuild it in `render()`.
- Never call back into the running `QuiApp` from a handler or render callback.
- The same descriptor code runs on every backend: no backend branches in the render path.
- Destructive operations go through the trash; local filesystem only.

## Screenshots and icons

- Regenerate the terminal showcase SVGs with `python scripts/capture_showcase.py --out docs/showcase`.
  Native screenshots (`docs/showcase/native-*.png`) are captured by hand.
- Regenerate icons from `src/quadrafiles/assets/quadrafiles.svg` with
  `python packaging/make_icons.py` (needs `rsvg-convert`), then copy the PNGs into
  `src/quadrafiles/assets/` so they ship in the wheel.

## macOS app bundle

```bash
sh scripts/build-macos-app.sh           # dist/Quadrafiles.app (PyInstaller)
sh scripts/build-macos-app.sh --dmg     # plus a .dmg
```

The bundle is ad-hoc signed and only runs on the Mac that built it. Set `CODESIGN_IDENTITY`
(and `APPLE_ID` / `APPLE_TEAM_ID` / `APPLE_APP_SPECIFIC_PASSWORD` for notarization) to
distribute it. A `v*` tag push builds it in CI (`.github/workflows/release.yml`).
