"""F6 black-box coverage: codicon markers in the sidebar and the
details pane. The TUI backend defaults `nerd_fonts_enabled` off (its own
conservative default -- see `app.py`'s `_nerd_fonts_enabled` doc), so every
other suite in this repo exercises the ASCII-fallback half of these markers
(no marker at all -- the row's own Kind cell already says what it is)
without ever turning a Nerd Font on. This file is the one place that flips
it, to cover the glyph half too."""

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
    Place,
    PlaceSection,
    _key_event,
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
