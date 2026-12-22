"""F6 black-box coverage: codicon markers in the sidebar and the
details pane. The TUI backend defaults `nerd_fonts_enabled` off (its own
conservative default -- see `app.py`'s `_nerd_fonts_enabled` doc), so every
other suite in this repo exercises the ASCII-fallback half of these markers
(no marker at all -- the row's own Kind cell already says what it is)
without ever turning a Nerd Font on. This file is the one place that flips
it, to cover the glyph half too.

The bottom half of this file (#250) covers the other half of real OS file
icons/thumbnails (#94/#217): `tests/test_os_icons.py` exercises
`IconCache`'s own gating/caching against a stub `IconService`; these tests
go through `_BackendIconService` against the real installed quadraui
(0.22.0, quadraui#3103/#3568) instead, to prove the real backend path
itself -- real PNG bytes for a common file type where the host has an
icon theme, a clean fallback to the existing codicon glyph when the
backend reports `UnsupportedError`."""

import struct

import quadraui
import sys

import pytest

from quadrafiles import FileManager
from quadrafiles.app import (
    _CODICON_CODE_GLYPH,
    _CODICON_FILE_GLYPH,
    _CODICON_FOLDER_GLYPH,
    _CODICON_JSON_GLYPH,
    _CODICON_MD_GLYPH,
    _CODICON_MEDIA_GLYPH,
    _CODICON_PDF_GLYPH,
    _CODICON_ZIP_GLYPH,
    DOWN_KEY,
    ENTER_KEY,
    MENU_VIEW_GALLERY_ID,
    MENU_VIEW_ICONS_ID,
    Place,
    PlaceSection,
    _key_event,
)
from quadrafiles.fs import Node
from quadrafiles.icons import _BackendIconService, raster_image_dimensions
from quadrafiles.views import details, gallery

# A minimal, intentionally-incomplete PNG: just enough of the signature +
# `IHDR` chunk (`preview_content._png_dimensions`'s own doc) for the
# width/height `raster_image_dimensions` reads -- `PNG_DIMENSIONS`,
# `len(data) < 24`, is the only bound that parser checks, so nothing past
# byte 24 (a real chunk CRC, `IDAT`, `IEND`...) has to be valid, or even
# present, for this.
_PNG_WIDTH, _PNG_HEIGHT = 42, 24
_MINIMAL_PNG = (
    b"\x89PNG\r\n\x1a\n"
    + struct.pack(">I", 13)
    + b"IHDR"
    + struct.pack(">II", _PNG_WIDTH, _PNG_HEIGHT)
)


def _enable_nerd_fonts(fm: FileManager) -> None:
    """Flips the backend's own nerd-fonts flag and this app's one-time
    cached read of it (see `FileManager.__init__`'s own doc on why it's
    cached rather than read live from `_render`) -- both top-level calls,
    safe outside a handler/render dispatch, same as `register_accelerator`."""
    fm.app.qui.set_nerd_fonts(True)
    fm._nerd_fonts_enabled = fm.app.qui.nerd_fonts_enabled()


def test_details_row_shows_a_folder_icon_even_without_nerd_fonts(tmp_path):
    """#181: the details grid's list view (`_list_leaf`'s own `TreeTable`)
    used to bake its per-row marker into the Name cell's plain text, gated
    on `nerd_fonts_enabled` -- off by default here, so a folder row painted
    no icon at all, unlike the sidebar's own place rows (real `Icon`
    fields, unconditional) or Finder itself. `_tree_icon` now gives every
    row a real `Icon`, the same way, so `FOLDER_ICON`'s own ASCII
    `fallback` ("/") shows up right alongside the chevron even with no
    Nerd Font installed -- this is the regression screenshot in #181 was
    filed against."""
    root = tmp_path / "root"
    root.mkdir()
    (root / "alpha").mkdir()
    fm = FileManager(root, width=120, height=20)
    fm.step(_key_event(ENTER_KEY))  # open the root tab

    assert "▸ / alpha" in fm.app.screen()


def test_sidebar_place_row_shows_its_codicon_once_nerd_fonts_are_on(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    (root / "alpha").mkdir()
    fm = FileManager(
        root, width=120, height=20,
        sections=[PlaceSection("Favorites", (Place("Root", root, "folder"),))],
    )
    assert "▪ Root" in fm.app.screen(), "plain-Unicode fallback by default"

    _enable_nerd_fonts(fm)
    fm.step(_key_event(DOWN_KEY))  # forces a repaint

    assert f"{_CODICON_FOLDER_GLYPH} Root" in fm.app.screen()


def test_details_row_shows_the_file_codicon_once_nerd_fonts_are_on(tmp_path):
    # A fixed, short root name -- see the previous test's own doc on why.
    root = tmp_path / "root"
    root.mkdir()
    (root / "alpha").mkdir()
    (root / "readme.txt").write_text("hello")
    fm = FileManager(root, width=120, height=20)
    fm.step(_key_event(ENTER_KEY))  # open the root tab
    assert "readme.txt" in fm.app.screen()

    _enable_nerd_fonts(fm)
    # A details-row selection forces the repaint this assertion needs. (The
    # grid holds real engine key focus from frame one -- see `app.py`'s
    # `FileManager._focus_grid` -- so this Down moves the row selection,
    # not the tree cursor; either repaints, and no tooltip is involved.)
    fm.step(_key_event(DOWN_KEY))

    assert f"{_CODICON_FILE_GLYPH} readme.txt" in fm.app.screen()
    assert f"{_CODICON_FOLDER_GLYPH} alpha" in fm.app.screen()


def test_details_rows_get_type_specific_codicons_once_nerd_fonts_are_on(tmp_path):
    """The per-row marker says what kind of file each row is (`_codicon_glyph`),
    not just "file": media for images/audio/video, the dedicated PDF, zip,
    JSON and Markdown glyphs, code by extension, and the plain file glyph
    only for what genuinely is one. One row of each, one screen assertion
    per row."""
    # A fixed, short root name -- see the first test's own doc on why.
    root = tmp_path / "root"
    root.mkdir()
    (root / "app.py").write_text("print()")
    (root / "data.json").write_text("{}")
    (root / "doc.pdf").write_bytes(b"%PDF-1.4\n")
    (root / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (root / "app.zip").write_bytes(b"PK\x03\x04")
    (root / "README.md").write_text("# hi")
    (root / "plain.txt").write_text("hello")
    fm = FileManager(root, width=160, height=24)
    fm.step(_key_event(ENTER_KEY))  # open the root tab; key focus lands in its grid
    assert "app.py" in fm.app.screen()

    _enable_nerd_fonts(fm)
    fm.step(_key_event(DOWN_KEY))  # a row selection, to force the repaint

    screen = fm.app.screen()
    for glyph, name in (
        (_CODICON_CODE_GLYPH, "app.py"),
        (_CODICON_JSON_GLYPH, "data.json"),
        (_CODICON_PDF_GLYPH, "doc.pdf"),
        (_CODICON_MEDIA_GLYPH, "logo.png"),
        (_CODICON_ZIP_GLYPH, "app.zip"),
        (_CODICON_MD_GLYPH, "README.md"),
        (_CODICON_FILE_GLYPH, "plain.txt"),
    ):
        assert f"{glyph} {name}" in screen, f"no {name!r} marker painted"


def test_untyped_files_still_get_the_plain_file_codicon(tmp_path):
    # No extension at all: `mimetypes` can't place "Makefile"-style names,
    # and the honest marker for them is the plain file glyph (see
    # `_codicon_glyph`'s own doc) -- same label honesty the Kind column has.
    root = tmp_path / "root"
    root.mkdir()
    (root / "Makefile").write_text("all:")
    fm = FileManager(root, width=120, height=20)
    fm.step(_key_event(ENTER_KEY))

    _enable_nerd_fonts(fm)
    fm.step(_key_event(DOWN_KEY))

    assert f"{_CODICON_FILE_GLYPH} Makefile" in fm.app.screen()


def _icon_grid_tile(fm: FileManager, name: str) -> dict:
    """The raw `IconGridItem` dict for `name`, after switching `fm` to "as
    Icons" and draining any cache miss the first render pass queued (same
    two-pass `resolve_pending` dance `tests/test_os_icons.py`'s own
    `_icons_grid_items` uses) -- the one thing that dict carries that
    `screen()` can't show (`item["image"]`'s own raw bytes)."""
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    folder = fm.cursor
    children = fm._visible_children(folder)

    def _build() -> dict:
        node = details.icon_grid_table(fm, folder, fm.active_tab, children=children, selected_idx=None)
        items = node.build(node.id, {})["icon_grid"]["items"]
        (item,) = [it for it in items if it["id"].endswith(name)]
        return item

    item = _build()
    if fm.icon_cache.resolve_pending():
        item = _build()
    return item


@pytest.mark.skipif(
    sys.platform == "darwin",
    reason="quadraui#3652: on macOS a second main-thread icon_for_path call blocks ~10s and returns nothing",
)
def test_backend_icon_service_gets_real_image_bytes_for_a_common_file_type(sample_tree):
    """#250/#217: `_BackendIconService` calls quadraui's real
    `icon_for_path` (quadraui#3103/#3568, shipped 0.22.0) with no stub.
    What a host actually has an icon theme entry for varies by platform,
    so this probes the real call directly first (the same lookup
    `icon_grid_table` would make through `IconCache`) to know what to
    expect, then confirms the grid tile wires that exact result through
    to `item["image"]`'s raw bytes -- real OS icon bytes when the host's
    backend has one for a plain text file, the existing codicon glyph
    left alone (no `image` key at all) when it reports nothing available
    (`None`, or a caught `QuadrauiError`/`UnsupportedError`)."""
    readme = sample_tree / "readme.txt"
    expected = _BackendIconService().icon_for_path(readme, is_dir=False)
    if expected is None:
        pytest.skip("host backend has no icon available for a plain text file")
    assert isinstance(expected, bytes)
    assert expected[:8] == b"\x89PNG\r\n\x1a\n"  # a real decoded bitmap, not a placeholder

    fm = FileManager(sample_tree, width=120, height=30)
    fm.native_icons = True  # the opt-in flag a real run_native() session sets
    fm._request_icons = lambda: None  # this test drives `resolve_pending` itself (the manual seam)

    item = _icon_grid_tile(fm, "readme.txt")

    assert item["image"]["source"] == {"Bytes": list(expected)}
    # The codicon fallback is still there -- TUI always paints `icon`,
    # never `image` (`IconGridItem.image`'s own wire doc).
    assert item["icon"] == {"codicon": "file", "fallback": " ", "color": None}


def test_backend_icon_service_falls_back_to_the_codicon_glyph_when_unsupported(sample_tree, monkeypatch):
    """A backend build with no platform services at all raises
    `UnsupportedError` from quadraui's real `icon_for_path`/
    `thumbnail_for_path` -- `_BackendIconService` catches it and returns
    `None`, the same as "nothing available", so the tile keeps its
    existing codicon glyph and never surfaces the exception into the
    render path. Forced deterministically here (rather than relying on a
    host that happens to lack an icon theme) by monkeypatching the two
    module-level quadraui calls `_BackendIconService` makes."""

    def _raise(path: str, size_px: int):
        raise quadraui.UnsupportedError("no platform services on this build")

    monkeypatch.setattr("quadrafiles.icons._quadraui_icon_for_path", _raise)
    monkeypatch.setattr("quadrafiles.icons._quadraui_thumbnail_for_path", _raise)

    fm = FileManager(sample_tree, width=120, height=30)
    fm.native_icons = True

    item = _icon_grid_tile(fm, "readme.txt")

    assert "image" not in item
    assert item["icon"] == {"codicon": "file", "fallback": " ", "color": None}


# --- #268: `intrinsic_size`, read from a raster image's own header -------


def _node_named(fm: FileManager, name: str) -> Node:
    return next(c for c in fm._visible_children(fm.cursor) if c.name == name)


def test_raster_image_dimensions_reads_the_png_header_without_decoding(sample_tree):
    (sample_tree / "logo.png").write_bytes(_MINIMAL_PNG)
    fm = FileManager(sample_tree, width=120, height=30)

    node = _node_named(fm, "logo.png")

    assert raster_image_dimensions(node) == (_PNG_WIDTH, _PNG_HEIGHT)


def test_raster_image_dimensions_is_none_for_a_non_raster_file(sample_tree):
    node = _node_named(FileManager(sample_tree, width=120, height=30), "readme.txt")

    assert raster_image_dimensions(node) is None


def test_icon_grid_tile_image_carries_intrinsic_size(sample_tree):
    """#268: `icons.image_wire_for` -- what `details.icon_grid_table`
    builds every raster tile's own `item["image"]` from -- now also fills
    in `intrinsic_size`, so a GUI backend can lay the tile out before it
    has decoded the real pixels itself (JDonaghy/quadraui#3618 is what
    goes wrong without one)."""
    (sample_tree / "logo.png").write_bytes(_MINIMAL_PNG)
    fm = FileManager(sample_tree, width=120, height=30)

    item = _icon_grid_tile(fm, "logo.png")

    assert item["image"]["intrinsic_size"] == [_PNG_WIDTH, _PNG_HEIGHT]


def test_gallery_thumbnail_image_carries_intrinsic_size(sample_tree):
    """#268: the filmstrip's own typed `Image` leaf (`views.gallery.
    _thumb_tile`), not just the icon grid's raw wire dict above."""
    (sample_tree / "logo.png").write_bytes(_MINIMAL_PNG)
    fm = FileManager(sample_tree, width=120, height=30)
    node = _node_named(fm, "logo.png")
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": fm._row_id(node)}}]})
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})

    index = next(i for i, c in enumerate(fm._visible_children(fm.cursor)) if c.name == "logo.png")
    scroll = gallery.filmstrip_leaf(fm)  # the typed `Scroll(Row(Column(Image, Text)))` tree, unbuilt
    row = scroll.children["content"]
    tile = row.children["items"][index]  # no spacer ahead of it here: few enough files that nothing's windowed out
    media = tile.children["items"][0]
    wire = media.build(media.id, {})

    assert wire["image"]["intrinsic_size"] == [_PNG_WIDTH, _PNG_HEIGHT]


def test_preview_pane_image_carries_intrinsic_size(sample_tree):
    """#268: the side preview pane's own `Image` leaf (`views.details.
    preview_leaf`), the same renderer the gallery's own large preview
    reuses (`views.gallery._gallery_body`)."""
    (sample_tree / "logo.png").write_bytes(_MINIMAL_PNG)
    fm = FileManager(sample_tree, width=120, height=30)
    node = _node_named(fm, "logo.png")

    leaf = details.preview_leaf(node, capacity=10)
    wire = leaf.build(leaf.id, {})

    assert wire["image"]["intrinsic_size"] == [_PNG_WIDTH, _PNG_HEIGHT]
