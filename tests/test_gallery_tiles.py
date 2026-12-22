"""Finder-parity filmstrip tiles and gallery spacing (`views/gallery.py`):
centred media over up to two centred label rows that wrap (the extension
survives), a real selection highlight instead of a `>` text marker, every leaf
clickable, and breathing room around the large preview."""

from pathlib import Path

from conftest import click as _click

from quadrafiles import FileManager
from quadrafiles.app import RIGHT_KEY, _key_event
from quadrafiles.views import gallery
from quadrafiles.views.chrome import MENU_VIEW_GALLERY_ID


def _gallery(root: Path, *, width: int = 200, height: int = 30, select: str | None = None) -> FileManager:
    fm = FileManager(root, width=width, height=height, sections=[])
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    if select is not None:
        node = next(c for c in fm._visible_children(fm.cursor) if c.name == select)
        fm._set_selected_file(node)
        fm.step({"MouseMoved": {"position": {"x": 0.0, "y": 0.0}, "buttons": {}}})
    return fm


def _label_rows(fm: FileManager) -> tuple[int, str, str]:
    """`(y, row1, row2)` of the strip's two label rows: the two rows above
    the strip's scrollbar line."""
    lines = fm.app.screen().splitlines()
    return len(lines) - 4, lines[-4], lines[-3]


def _bg(fm: FileManager, x: int, y: int) -> tuple[int, int, int]:
    return fm.app.qui.cell_colors(x, y)[1]


def test_a_long_name_wraps_onto_two_rows_and_keeps_its_extension(tmp_path):
    name = "IMG_20210609_124237.jpg"
    (tmp_path / name).write_text("x")
    fm = _gallery(tmp_path)

    _y, row1, row2 = _label_rows(fm)

    assert "IMG_20210" in row1, row1
    assert ".jpg" in row2, f"the extension must survive on the second row:\n{row2}"
    assert "\u2026" not in row1 + row2


def test_an_absurdly_long_name_is_middle_ellipsized_keeping_the_tail(tmp_path):
    name = "a_really_really_long_file_name_that_needs_more_than_two_rows.jpeg"
    (tmp_path / name).write_text("x")
    fm = _gallery(tmp_path)

    _y, row1, row2 = _label_rows(fm)

    assert "a_really_rea" in row1
    assert "\u2026" in row2 and row2.rstrip().rstrip("\u2502 ").endswith(".jpeg"), row2


def test_labels_are_centred_under_their_icon(tmp_path):
    (tmp_path / "a.pdf").write_text("x")
    fm = _gallery(tmp_path)
    lines = fm.app.screen().splitlines()
    _y, row1, _row2 = _label_rows(fm)
    label_x = row1.index("a.pdf")
    badge_row = next(l for l in reversed(lines) if "PDF" in l)  # the strip's, not the inspector's
    badge_x = badge_row.index("PDF")

    assert abs((label_x + 2) - (badge_x + 1)) <= 1, "label and badge share a centre"


def test_the_selected_tile_is_a_highlighted_bar_not_a_text_marker(tmp_path):
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_text("x")
    fm = _gallery(tmp_path, select="a.txt")
    y, row1, _ = _label_rows(fm)

    assert "\u25b8" not in fm.app.screen(), "the old `>` selection marker is gone"
    ax, bx = row1.index("a.txt"), row1.index("b.txt")
    assert _bg(fm, ax, y) != _bg(fm, bx, y), "the selected label paints on the selection colour"
    # The bar pads the name by a cell either side, not just under the glyphs.
    assert _bg(fm, ax - 1, y) == _bg(fm, ax, y)
    assert _bg(fm, ax + len("a.txt"), y) == _bg(fm, ax, y)


def test_the_highlight_follows_left_and_right(tmp_path):
    for n in ("a.txt", "b.txt", "c.txt"):
        (tmp_path / n).write_text("x")
    fm = _gallery(tmp_path, select="a.txt")
    y, row1, _ = _label_rows(fm)
    xs = {n: row1.index(n) for n in ("a.txt", "b.txt", "c.txt")}
    plain = _bg(fm, xs["c.txt"], y)

    assert _bg(fm, xs["a.txt"], y) != plain
    fm.step(_key_event(RIGHT_KEY))
    assert fm.selected_file.name == "b.txt"
    assert _bg(fm, xs["b.txt"], y) != plain and _bg(fm, xs["a.txt"], y) == plain
    fm.step(_key_event({"Named": "Left"}))
    assert fm.selected_file.name == "a.txt" and _bg(fm, xs["a.txt"], y) != plain


def test_clicking_the_icon_or_either_label_row_selects_the_tile(tmp_path):
    for n in ("a.txt", "b_" + "x" * 30 + ".txt"):
        (tmp_path / n).write_text("x")
    fm = _gallery(tmp_path, select="a.txt")
    y, row1, row2 = _label_rows(fm)
    big_x = row1.index("b_xxx")

    # label row 1
    _click(fm, float(big_x + 1), float(y))
    assert fm.selected_file.name.startswith("b_")

    fm._set_selected_file(next(c for c in fm._visible_children(fm.cursor) if c.name == "a.txt"))
    fm.step({"MouseMoved": {"position": {"x": 0.0, "y": 0.0}, "buttons": {}}})
    y, row1, row2 = _label_rows(fm)
    # label row 2 (the wrapped tail of the long name)
    tail_x = row2.index("xx")
    _click(fm, float(tail_x + 1), float(y + 1))
    assert fm.selected_file.name.startswith("b_")

    fm._set_selected_file(next(c for c in fm._visible_children(fm.cursor) if c.name == "a.txt"))
    fm.step({"MouseMoved": {"position": {"x": 0.0, "y": 0.0}, "buttons": {}}})
    # the icon: the badge's "TXT" row, in b's column
    lines = fm.app.screen().splitlines()
    icon_y = max(i for i, l in enumerate(lines) if "TXT" in l)
    icon_x = max(m for m in range(len(lines[icon_y])) if lines[icon_y].startswith("TXT", m))
    _click(fm, float(icon_x + 1), float(icon_y))
    assert fm.selected_file.name.startswith("b_")


def test_every_tile_leaf_carries_the_thumb_id_prefix(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    fm = _gallery(tmp_path, select="a.txt")

    tile = gallery._thumb_tile(
        fm, fm.selected_file, tab=0, index=0, selected=True, width_px=128, image_px=64, collisions=frozenset()
    )
    children = tile.children["items"]
    assert len(children) == 3, "media + two label rows"
    for child in children:
        ident = child.id if hasattr(child, "id") else child["id"]
        assert ident.startswith(gallery._THUMB_ID_PREFIX), ident


# --- spacing -----------------------------------------------------------------------


def test_a_blank_row_separates_the_preview_from_the_strip_and_the_strip_is_still_painted(tmp_path):
    (tmp_path / "a.txt").write_text("hello world")
    fm = _gallery(tmp_path, width=90, select="a.txt")
    lines = fm.app.screen().splitlines()
    badge_top = next(i for i, l in enumerate(lines) if "\u250c\u2500" in l and i > 10)

    above = lines[badge_top - 1]
    pane = above[above.index("\u2502", 3) :] if "\u2502" in above else above
    assert pane.replace("\u2502", "").strip() == "", f"a blank spacer row above the strip:\n{above!r}"
    assert "a.txt" in "\n".join(lines[badge_top:]), "the strip still paints in full"


def test_the_text_preview_is_indented_from_the_pane_edge(tmp_path):
    (tmp_path / "a.txt").write_text("hello world")
    fm = _gallery(tmp_path, width=90, select="a.txt")
    line = next(l for l in fm.app.screen().splitlines() if "hello world" in l)
    pane_left = line.index("\u2502", line.index("\u2502") + 1) if line.count("\u2502") > 1 else 0
    assert line.index("hello world") - pane_left >= 3, f"the preview text must not touch the pane edge:\n{line}"


def test_a_long_name_header_is_not_truncated_when_the_pane_has_room(tmp_path):
    name = "a_pretty_long_name_that_the_old_budget_would_have_cut_short.txt"
    (tmp_path / name).write_text("hello")
    fm = _gallery(tmp_path, width=90, select=name)  # narrow: no inspector, the header is back

    assert f"{name} \u2014 5 B" in fm.app.screen()


def test_the_strip_has_the_same_height_as_the_preview_budget_assumes(tmp_path):
    """`_FILMSTRIP_ROWS` is computed in one place: image rows + label rows +
    the engine's one extra scroll row."""
    assert gallery._FILMSTRIP_ROWS == gallery._THUMB_IMAGE_ROWS + gallery._THUMB_LABEL_ROWS + 1.0
