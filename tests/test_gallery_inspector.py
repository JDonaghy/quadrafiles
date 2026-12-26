"""Finder-parity Gallery inspector (`views/inspector.py`): the right-hand
column beside the large preview that names the selected file, shows its
Kind - Size, an Information section, its Tag and an action footer. Every
test drives the running app headlessly and asserts on the painted screen
(the repo's acceptance bar); the inspector replaces the side preview in
Gallery, is hidden below 100 columns (where the one-line name header comes
back), and yields to Get Info."""

import struct
import zlib
from pathlib import Path

from conftest import click as _click
from conftest import find_row as _find_row

from quadrafiles import FileManager
from quadrafiles.app import _key_event
from quadrafiles.views import inspector
from quadrafiles.app import _NullTagReader
from quadrafiles.views.chrome import MENU_VIEW_GALLERY_ID, MENU_VIEW_PREVIEW_ID


def _accel(accel_id: str) -> dict:
    return {"Accelerator": [accel_id, {"shift": False, "ctrl": False, "alt": False, "cmd": False}]}


def _write_png(path: Path, width: int = 3, height: int = 2) -> None:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    raw = b"".join(b"\x00" + b"\xff\x00\x00" * width for _ in range(height))
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    )


def _gallery(root: Path, *, width: int = 140, height: int = 34, select: str | None = None, **kwargs) -> FileManager:
    fm = FileManager(root, width=width, height=height, **kwargs)
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    if select is not None:
        node = next(c for c in fm._visible_children(fm.cursor) if c.name == select)
        fm._set_selected_file(node)
        fm.step({"MouseMoved": {"position": {"x": 0.0, "y": 0.0}, "buttons": {}}})
    return fm


def test_a_text_file_shows_name_kind_size_and_information(tmp_path):
    (tmp_path / "notes.txt").write_text("hello")
    fm = _gallery(tmp_path, select="notes.txt", tag_reader=_NullTagReader())
    screen = fm.app.screen()

    assert inspector.shown(fm)
    assert "Information" in screen
    assert "Created" in screen and "Modified" in screen
    assert "Plain Text - 5 B" in screen, "the muted Kind - Size line under the name"
    assert "Dimensions" not in screen, "only a raster image has pixel dimensions"
    assert "Tags" not in screen, "no tag support on this platform: the Tags section stays off"


def test_a_raster_image_shows_its_pixel_dimensions(tmp_path):
    _write_png(tmp_path / "pic.png", width=3, height=2)
    fm = _gallery(tmp_path, select="pic.png")

    screen = fm.app.screen()
    assert "Dimensions" in screen
    assert "3\u00d72" in screen


def test_a_long_name_wraps_across_rows_instead_of_truncating(tmp_path):
    name = "IMG_20210609_124237_a_really_long_name.jpg"
    (tmp_path / name).write_text("x")
    fm = _gallery(tmp_path, select=name)

    lines = fm.app.screen().splitlines()
    first = next((i for i, line in enumerate(lines) if "IMG_2021" in line and i < 20), None)
    assert first is not None, f"the wrapped name's first row must be painted:\n{fm.app.screen()}"
    # The inspector column is the right-hand ~40 columns: the name continues on
    # the rows below the first one (wrapped), and its tail survives.
    column = "\n".join(line[-42:] for line in lines[first : first + 4])
    assert ".jpg" in column, f"the extension must survive the wrap:\n{column}"
    assert "\u2026" not in column, "a name that fits in 3 rows is wrapped, never ellipsized"
    assert "IMG_20210609_124237_a_really_long_name.jpg" not in column, "it must be split over rows"


def test_a_multi_selection_shows_the_item_count(tmp_path):
    for n in ("a.txt", "b.txt", "c.txt"):
        (tmp_path / n).write_text("x")
    fm = _gallery(tmp_path, select="a.txt")
    nodes = fm._visible_children(fm.cursor)
    fm._set_selection(nodes[:3])
    fm.step({"MouseMoved": {"position": {"x": 0.0, "y": 0.0}, "buttons": {}}})

    assert "3 items" in fm.app.screen()


class _StubTagReader:
    def __init__(self, tags: dict | None = None):
        self.tags = dict(tags or {})

    def get(self, path):
        return self.tags.get(path)

    def set(self, path, color):
        self.tags[path] = color


def test_the_tag_row_shows_the_colour_or_an_add_tags_prompt(tmp_path):
    (tmp_path / "red.txt").write_text("x")
    (tmp_path / "plain.txt").write_text("x")
    reader = _StubTagReader({tmp_path / "red.txt": "Red"})
    fm = _gallery(tmp_path, select="red.txt", tag_reader=reader)
    screen = fm.app.screen()
    assert "Tags" in screen and "\u25cf Red" in screen

    node = next(c for c in fm._visible_children(fm.cursor) if c.name == "plain.txt")
    fm._set_selected_file(node)
    fm.step({"MouseMoved": {"position": {"x": 0.0, "y": 0.0}, "buttons": {}}})
    assert "Add Tags" in fm.app.screen()


def test_a_narrow_window_hides_the_inspector_and_the_name_header_returns(tmp_path):
    (tmp_path / "readme.txt").write_text("hello")
    fm = _gallery(tmp_path, width=80, select="readme.txt")

    assert not inspector.shown(fm)
    screen = fm.app.screen()
    assert "Information" not in screen
    assert "readme.txt \u2014 5 B" in screen, "the one-line name header stands in for the inspector"


def test_the_header_gives_a_long_name_the_whole_pane_width(tmp_path):
    name = "a_fairly_long_but_reasonable_file_name_for_the_header.txt"
    (tmp_path / name).write_text("hello")
    fm = _gallery(tmp_path, width=90, select=name)

    assert f"{name} \u2014 5 B" in fm.app.screen(), "no ellipsis while the pane has room"


def test_get_info_takes_the_pane_over_the_inspector(tmp_path):
    (tmp_path / "readme.txt").write_text("hello")
    fm = _gallery(tmp_path, select="readme.txt")
    assert inspector.shown(fm)

    fm.step(_accel("fm:accel:get_info_cmd"))

    assert fm.info_panel_open and not inspector.shown(fm)
    assert "Information" not in fm.app.screen()


def test_hide_show_preview_toggles_the_inspector_in_gallery_and_the_preview_elsewhere(tmp_path):
    (tmp_path / "readme.txt").write_text("hello")
    fm = _gallery(tmp_path, select="readme.txt", tag_reader=_NullTagReader())
    assert fm.gallery_inspector_visible and not fm.preview_visible

    fm.step({"MenuActivated": MENU_VIEW_PREVIEW_ID})  # View > Hide Preview

    assert not fm.gallery_inspector_visible and not fm.preview_visible
    assert "Information" not in fm.app.screen()
    assert "readme.txt \u2014 5 B" in fm.app.screen(), "header returns once the inspector is off"

    fm.step({"MenuActivated": MENU_VIEW_PREVIEW_ID})  # View > Show Preview
    assert fm.gallery_inspector_visible and "Information" in fm.app.screen()

    fm.step({"MenuActivated": "view:list"})  # leave gallery: the item is the side preview again
    fm.step({"MenuActivated": MENU_VIEW_PREVIEW_ID})
    assert fm.preview_visible and fm.gallery_inspector_visible


def test_the_view_menu_names_the_inspector_toggle_hide_then_show_preview(tmp_path):
    (tmp_path / "readme.txt").write_text("hello")
    fm = _gallery(tmp_path, select="readme.txt")

    x, y = _find_row(fm, "View")
    _click(fm, x, y)
    assert "Hide Preview" in fm.app.screen(), "the inspector is showing, so the item hides it"
    fm.step(_key_event({"Named": "Escape"}))
    fm.step({"MenuActivated": MENU_VIEW_PREVIEW_ID})

    x, y = _find_row(fm, "View")
    _click(fm, x, y)
    assert "Show Preview" in fm.app.screen()


def test_the_inspector_choice_is_remembered_across_a_restart(tmp_path):
    (tmp_path / "readme.txt").write_text("hello")
    fm = _gallery(tmp_path, select="readme.txt")
    fm.step({"MenuActivated": MENU_VIEW_PREVIEW_ID})
    fm._flush_settings()

    again = FileManager(tmp_path, width=140, height=34, settings_path=fm._settings_path)
    assert again.gallery_inspector_visible is False


def test_show_more_adds_where_and_permissions(tmp_path):
    (tmp_path / "readme.txt").write_text("hello")
    fm = _gallery(tmp_path, select="readme.txt")
    assert "Permissions" not in fm.app.screen()

    x, y = _find_row(fm, "Show More")
    _click(fm, x, y)

    screen = fm.app.screen()
    assert "Permissions" in screen and "Where" in screen and "Show Less" in screen


def test_the_selected_tile_stays_visible_beside_the_inspector(tmp_path):
    names = [f"file_{i:02d}.txt" for i in range(30)]
    for name in names:
        (tmp_path / name).write_text("x")
    fm = _gallery(tmp_path, width=120, height=30, select=names[25])

    assert names[25] in fm.app.screen().splitlines()[-4], "the selected tile's label must be on the strip"


# --- footer -------------------------------------------------------------------


def test_the_footer_has_more_always_and_markup_only_for_an_image(tmp_path):
    _write_png(tmp_path / "pic.png")
    (tmp_path / "readme.txt").write_text("hello")
    fm = _gallery(tmp_path, select="readme.txt")
    assert "More\u2026" in fm.app.screen()
    assert "Markup" not in fm.app.screen()
    assert "Rotate" not in fm.app.screen(), "Rotate Left rewrites the image in place: deliberately absent"

    node = next(c for c in fm._visible_children(fm.cursor) if c.name == "pic.png")
    fm._set_selected_file(node)
    fm.step({"MouseMoved": {"position": {"x": 0.0, "y": 0.0}, "buttons": {}}})
    assert "Markup" in fm.app.screen() and "More\u2026" in fm.app.screen()
    assert "Rotate" not in fm.app.screen()


def test_clicking_more_opens_the_selections_context_menu(tmp_path):
    (tmp_path / "readme.txt").write_text("hello")
    fm = _gallery(tmp_path, select="readme.txt")

    x, y = _find_row(fm, "More\u2026")
    _click(fm, x, y)

    screen = fm.app.screen()
    assert "Open in Editor" in screen or "Duplicate" in screen, f"the right-click menu must be up:\n{screen}"
    assert fm._menu_target is not None and fm._menu_target.name == "readme.txt"


def test_clicking_markup_opens_the_image_in_preview_on_macos(tmp_path, monkeypatch):
    _write_png(tmp_path / "pic.png")
    fm = _gallery(tmp_path, select="pic.png")
    monkeypatch.setattr(inspector.sys, "platform", "darwin")
    monkeypatch.setattr(
        fm, "_list_open_with_handlers", lambda node: [{"id": "com.apple.TextEdit", "name": "TextEdit"}, {"id": "com.apple.Preview", "name": "Preview"}]
    )

    x, y = _find_row(fm, "Markup")
    _click(fm, x, y)

    assert fm.actions.opened_with == [(str(tmp_path / "pic.png"), "com.apple.Preview")]
    assert fm.actions.opened == []


def test_clicking_markup_opens_the_default_app_elsewhere(tmp_path, monkeypatch):
    _write_png(tmp_path / "pic.png")
    fm = _gallery(tmp_path, select="pic.png")
    monkeypatch.setattr(inspector.sys, "platform", "linux")

    x, y = _find_row(fm, "Markup")
    _click(fm, x, y)

    assert fm.actions.opened == [str(tmp_path / "pic.png")]
    assert fm.actions.opened_with == []


def test_columns_view_ends_in_the_inspector_for_a_selected_file_on_a_native_window(sample_tree):
    """Finder's Columns view ends in a preview column for the selected file; a
    native window (`pixel_badges`) shows the inspector there. The TUI keeps its
    plain side preview, and nothing selected means no extra column."""
    fm = FileManager(sample_tree, width=160, height=34)
    fm.view_mode = "columns"
    fm.pixel_badges = True
    fm.app.step()
    assert not inspector.shown(fm)  # nothing selected yet
    fm._select_detail(fm._row_id(next(c for c in fm.cursor.children if not c.is_dir)))
    fm.app.step()
    assert inspector.shown(fm)
    assert "Information" in fm.app.screen()

    fm.pixel_badges = False
    fm.app.step()
    assert not inspector.shown(fm)


def test_a_file_selected_in_a_deeper_column_is_what_the_inspector_and_actions_target(sample_tree):
    """Selecting a file inside a folder opened in a deeper column must make
    *that file* the target of the inspector, Get Info and Rename -- not the
    browsed folder (it was missing from the rows the selection looked in)."""
    fm = FileManager(sample_tree, width=160, height=34)
    fm.view_mode = "columns"
    fm.pixel_badges = True
    folder = next(c for c in fm.cursor.children if c.name == "alpha")
    from quadrafiles.fs import ensure_loaded

    ensure_loaded(folder)
    inner = next(c for c in fm._visible_children(folder) if not c.is_dir)
    fm._set_selected_file(inner)
    fm.app.step()
    assert fm._selection_candidates() == [inner]
    assert fm._delete_candidate() is inner
    assert inspector._selected_nodes(fm) == [inner]


def test_leaving_columns_with_a_deep_selection_selects_the_listed_ancestor(sample_tree):
    from quadrafiles.fs import ensure_loaded

    fm = FileManager(sample_tree, width=160, height=34)
    fm.view_mode = "columns"
    alpha = next(c for c in fm.cursor.children if c.name == "alpha")
    ensure_loaded(alpha)
    fm._set_selected_file(alpha.children[0])
    fm._set_view_mode("gallery")
    assert fm.selected_file is alpha
    assert inspector._selected_nodes(fm) == [alpha]
