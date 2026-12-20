"""T3 black-box test: the TUI preview pane's real-pixel image path
(`views/details.py`'s `preview_leaf`), headlessly, now that a `Harness`-based
test can force the headless backend to report Kitty-graphics support
(JDonaghy/quadraui#3339, shipped in quadraui 0.18.0 -- already inside this
repo's pin, see `pyproject.toml`).

Remainder of #177: that PR shipped `preview_leaf`'s `Image` node (the same
descriptor on every backend, per this repo's own "no backend-specific
branches in the render path" rule), but its own black-box check was blocked
because the headless backend had no way to report or simulate Kitty-graphics
capability -- every selection rendered the same `_image_fallback_text`
placeholder no matter what. `QuiApp.backend_caps()['kitty_graphics']` is now
forceable via the `QUADRAUI_TUI_GRAPHICS` environment variable, read once at
`QuiApp` construction time (so it must be set *before* `FileManager(...)`
builds its `quadraui.app.App`/`QuiApp`, not after).

Forcing `kitty_graphics` alone is not enough to reach the real-pixel tier:
`quadraui::tui::cell_surface`'s image channel (Kitty graphics, and the
truecolor half-block mosaic underneath it) is gated on a truecolor terminal
too (`COLORTERM=truecolor`/`24bit`, read the same way a real terminal's
environment would be) -- without it, an image always falls back to its
`fallback_text` regardless of Kitty support. Both env vars together are
this suite's stand-in for "a real Kitty or Ghostty window".

`screen()`'s plain-text dump deliberately blanks any cell covered by a
Kitty-graphics placement (`quadraui::tui::testing::TuiVtDriver::screen`'s own
doc: "a cell inside a registered opaque rect contributes a single blank
space instead of its real symbol()") so raw placeholder codepoints never leak
into a `screen_contains` needle search by accident. That means the on-screen
proof that the thumbnail path ran isn't the placeholder text appearing --
it's the old `_image_fallback_text` placeholder (`"· image/png"`) *not*
appearing, together with `cell_colors` reporting the placeholder cells' real
paint: `quadraui::tui::kitty_graphics::placeholder_fg_color(id)` packs the
placed image's 24-bit id into the foreground RGB (`(id>>16&0xff, id>>8&0xff,
id&0xff)`). This app's own `FileManager` never places more than one image
before the one test selects, so that id is always `1` -- `(0, 0, 1)`."""

import struct
import zlib
from pathlib import Path

from conftest import activate_child as _activate_child

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event

# `quadraui::tui::kitty_graphics::placeholder_fg_color(1)` -- the first (and,
# in every test below, only) image a fresh `FileManager`'s app instance ever
# places gets Kitty-graphics id 1, packed into the foreground colour of every
# cell its placeholder occupies.
_FIRST_IMAGE_PLACEHOLDER_FG = (0, 0, 1)


def _write_tiny_png(path: Path, color: tuple[int, int, int] = (255, 0, 0)) -> None:
    """A real, decodable 2x2 PNG, same recipe as `test_preview.py`'s own
    helper -- valid enough for quadraui's image decoder to accept, so this
    reaches the real-pixel tiers rather than an undecodable-image fallback."""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    sig = b"\x89PNG\r\n\x1a\n"
    ihdr = struct.pack(">IIBBBBB", 2, 2, 8, 2, 0, 0, 0)
    row = b"\x00" + bytes(color) * 2
    idat = zlib.compress(row * 2)
    path.write_bytes(sig + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b""))


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))
    fm._toggle_preview()


def _any_cell_has_fg(fm: FileManager, fg: tuple[int, int, int]) -> bool:
    lines = fm.app.screen().splitlines()
    for y, line in enumerate(lines):
        for x in range(len(line)):
            cell_fg, _cell_bg = fm.app.qui.cell_colors(x, y)
            if cell_fg == fg:
                return True
    return False


def test_kitty_capable_terminal_paints_the_thumbnail_not_the_text_placeholder(sample_tree, monkeypatch):
    """A simulated Kitty-capable, truecolor terminal reaches `preview_leaf`'s
    real-pixel tier for a raster image: the old size/mime placeholder is
    gone (painted over by the image), and the placeholder cells it leaves in
    its place carry the image's own Kitty-graphics id colour -- proof the
    thumbnail path ran, not just that the preview pane is merely blank for
    some unrelated reason."""
    monkeypatch.setenv("QUADRAUI_TUI_GRAPHICS", "kitty")
    monkeypatch.setenv("COLORTERM", "truecolor")
    png_path = sample_tree / "photo.png"
    _write_tiny_png(png_path)
    fm = FileManager(sample_tree)
    assert fm.app.qui.backend_caps()["kitty_graphics"] is True
    _open_root_tab(fm)

    _activate_child(fm, "photo.png")

    screen = fm.app.screen()
    assert "image/png" not in screen, f"expected the fallback placeholder to be replaced by the thumbnail:\n{screen}"
    assert _any_cell_has_fg(fm, _FIRST_IMAGE_PLACEHOLDER_FG), (
        f"expected a Kitty-graphics placeholder cell (fg {_FIRST_IMAGE_PLACEHOLDER_FG}) "
        f"somewhere on screen:\n{screen}"
    )


def test_no_capability_terminal_keeps_todays_text_placeholder(sample_tree, monkeypatch):
    """No regression: a terminal that confirms neither Kitty-graphics
    support nor truecolor (today's default headless backend) still shows
    the existing size/mime placeholder -- the same text
    `test_preview.py::test_selecting_a_binary_file_shows_a_size_and_type_placeholder`
    already checks for a binary file."""
    monkeypatch.delenv("QUADRAUI_TUI_GRAPHICS", raising=False)
    monkeypatch.delenv("COLORTERM", raising=False)
    png_path = sample_tree / "photo.png"
    _write_tiny_png(png_path)
    fm = FileManager(sample_tree)
    assert fm.app.qui.backend_caps()["kitty_graphics"] is False
    _open_root_tab(fm)

    _activate_child(fm, "photo.png")

    screen = fm.app.screen()
    size = f"{png_path.stat().st_size} B"
    assert size in screen, f"preview missing size placeholder:\n{screen}"
    assert "image/png" in screen, f"preview missing type placeholder:\n{screen}"
    assert not _any_cell_has_fg(fm, _FIRST_IMAGE_PLACEHOLDER_FG), (
        f"did not expect a Kitty-graphics placeholder cell without a Kitty-capable terminal:\n{screen}"
    )
