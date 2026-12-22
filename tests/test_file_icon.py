"""Per-type file badges (`views/file_icon.py`) -- the filmstrip tile's (and
inspector's) picture for anything that isn't a decodable raster image: a
folder, app, disk image, archive, document... each drawn with box-drawing
characters in its own outline and carrying its own extension ("PDF", "ZIP",
"DMG", "?" for an extensionless file), so the tiles in the strip are no
longer one identical blank glyph."""

from pathlib import Path

from quadrafiles import FileManager
from quadrafiles.fs import Node
from quadrafiles.views import file_icon
from quadrafiles.views.chrome import MENU_VIEW_GALLERY_ID


def _node(name: str, *, is_dir: bool = False) -> Node:
    return Node(name=name, path=Path("/nowhere") / name, is_dir=is_dir)


def test_badge_kind_classifies_common_names():
    cases = {
        "report.pdf": ("doc", "PDF"),
        "archive.zip": ("archive", "ZIP"),
        "backup.tar": ("archive", "TAR"),
        "installer.dmg": ("disk", "DMG"),
        "photo.jpeg": ("image", "JPEG"),
        "song.mp3": ("audio", "MP3"),
        "clip.mov": ("video", "MOV"),
        "main.py": ("code", "PY"),
        "notes.txt": ("text", "TXT"),
        "README": ("generic", "?"),
        "weird.qzx": ("generic", "QZX"),
        "verylongextension.abcdefgh": ("generic", "ABCD"),
    }
    for name, (shape, label) in cases.items():
        got_shape, got_label, _color = file_icon.badge_kind(_node(name))
        assert (got_shape, got_label) == (shape, label), name


def test_folders_and_app_bundles_have_their_own_shapes():
    assert file_icon.badge_kind(_node("sub", is_dir=True)) == ("folder", "", "folder")
    assert file_icon.badge_kind(_node("Alacritty.app", is_dir=True))[:2] == ("app", "APP")
    assert file_icon.badge_kind(_node("Thing.app"))[:2] == ("app", "APP"), "a bundle listed as a file too"


def test_badge_lines_are_the_requested_height_and_distinct_per_shape():
    shapes = {}
    for shape in ("folder", "doc", "app", "disk", "archive", "image"):
        lines = file_icon.badge_lines(shape, "ABC" if shape != "folder" else "", 4)
        assert len(lines) == 4, shape
        shapes[shape] = tuple(lines)
    assert len(set(shapes.values())) == len(shapes), "every shape must draw differently"


def _tile_fixture(root: Path) -> None:
    (root / "a.pdf").write_text("x")
    (root / "b.zip").write_text("x")
    (root / "c.dmg").write_text("x")
    (root / "noext").write_text("x")
    (root / "sub").mkdir()
    (root / "X.app").mkdir()


def test_the_filmstrip_paints_a_distinct_badge_per_type(tmp_path):
    _tile_fixture(tmp_path)
    fm = FileManager(tmp_path, width=200, height=30, sections=[])
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    screen = fm.app.screen()

    for label in ("PDF", "ZIP", "DMG", "APP", "?"):
        assert label in screen, f"{label!r} badge missing:\n{screen}"
    assert "\u256d\u2500\u2500\u2500\u256e" in screen, "the folder's tab outline must be painted"
    # Outlines differ: heavy (archive) and rounded (disk/app) both show.
    assert "\u250f" in screen and "\u256d" in screen


class _StubIconService:
    def __init__(self):
        self.calls = 0

    def icon_for_path(self, path, *, is_dir):
        self.calls += 1
        return b"icon-bytes"

    def thumbnail_for_path(self, path, mtime):
        return None


def _find_images(node, out):
    if isinstance(node, dict):
        if "image" in node:
            out.append(node["image"])
        for v in node.values():
            _find_images(v, out)
    elif isinstance(node, list):
        for v in node:
            _find_images(v, out)
    return out


def test_native_icons_use_an_image_once_the_cache_has_one(tmp_path):
    import threading
    import time

    from quadrafiles.app import ICON_WAKE
    from quadrafiles.icons import IconCache

    (tmp_path / "a.pdf").write_text("x")
    fm = FileManager(tmp_path, width=200, height=30, sections=[])
    service = _StubIconService()
    fm.icon_cache = IconCache(service)
    fm.native_icons = True
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    node = fm._visible_children(fm.cursor)[0]

    # The first frame has no icon yet: the badge stands in while a worker
    # (never the UI thread) fetches it...
    assert "PDF" in fm.app.screen()
    deadline = time.time() + 5
    while fm.icon_cache.in_flight() or fm.icon_cache.has_pending():
        assert time.time() < deadline
        time.sleep(0.01)
    assert service.calls >= 1
    # ...and once it has landed, the tile is an Image.
    time.sleep(0.05)
    fm.app.qui.waker().post(ICON_WAKE)
    fm.app.step()
    media = file_icon.thumb_media(
        fm, node, rows=4, image_px=64, widget_id="fm:gallery:thumb:0:0"
    )
    wire = media.build("fm:gallery:thumb:0:0", {})
    assert "image" in wire, "a resolved OS icon must replace the badge"


def test_without_native_icons_the_badge_is_always_used_and_the_service_untouched(tmp_path):
    from quadrafiles.icons import IconCache

    (tmp_path / "a.pdf").write_text("x")
    fm = FileManager(tmp_path, width=200, height=30, sections=[])
    service = _StubIconService()
    fm.icon_cache = IconCache(service)
    assert fm.native_icons is False
    fm.step({"MenuActivated": MENU_VIEW_GALLERY_ID})
    fm.icon_cache.resolve_pending()

    assert "PDF" in fm.app.screen()
    assert service.calls == 0
