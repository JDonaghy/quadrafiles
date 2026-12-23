"""Per-type file icons/badges for the gallery filmstrip and the inspector.

`details._file_kind`/`_codicon_glyph` classify a file into eight kinds and
paint one Private-Use-Area glyph -- fine for a one-cell list marker, but a
filmstrip tile is four rows tall and a terminal without Nerd Fonts paints
that glyph as a blank. This module draws a recognisably *different* badge per
type out of plain box-drawing characters (no icon font needed): a tabbed
folder, an app, a disk image, an archive, an image, and a generic page
carrying the file's own extension ("PDF", "ZIP", "DMG", "?" for a file with
none -- Finder's own "?" document).

It deliberately does not touch `details._file_kind`/`_TREE_ICON_BY_KIND`: the
list/icon views and their tests depend on that classification. `badge_kind`
here is a richer, tile-only one.

`thumb_media` is the one entry point the filmstrip/inspector call: a real
decoded `Image` for a raster file, an OS-provided icon/thumbnail `Image` when
`fm.native_icons` is set and the (async) icon cache already has one, else the
badge. It picks by `fm.native_icons`, never by sniffing the backend, so the
same descriptor code runs on every backend. Every leaf it returns carries the
caller's `widget_id`, which is what `gallery.thumb_node_for_widget` resolves a
click against.

`fm` is a live `FileManager`, duck-typed like every other `views/*.py`."""

from __future__ import annotations

from quadraui.app import Image

from ..fs import Node as FsNode
from ..icons import is_raster_image, raster_image_dimensions
from . import badge_png, details

# (shape, label, color_key). `shape` picks the border style/outline,
# `label` the short text in the badge's middle, `color_key` the accent.
Badge = tuple[str, str, str]

_ARCHIVE_EXTS = {"zip", "tar", "gz", "tgz", "bz2", "xz", "7z", "rar", "zst", "jar"}
_DISK_EXTS = {"dmg", "pkg", "iso", "img"}
_AUDIO_EXTS = {"mp3", "wav", "flac", "aac", "ogg", "m4a", "aiff", "opus"}
_VIDEO_EXTS = {"mp4", "mov", "mkv", "avi", "webm", "m4v", "wmv"}
_TEXT_EXTS = {"txt", "rtf", "log", "csv", "tsv", "ini", "cfg", "conf"}
_DOC_EXTS = {"pdf", "doc", "docx", "pages", "odt", "epub", "key", "ppt", "pptx", "xls", "xlsx", "numbers"}
_IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "bmp", "tif", "tiff", "webp", "heic", "heif", "svg", "ico"}

#: Accent colours per `color_key` (RGBA dicts, the wire colour shape every
#: other span in this app uses). Mid-tone so they read on both a dark and a
#: light terminal/theme.
_ACCENTS: dict[str, dict] = {
    "folder": {"r": 90, "g": 160, "b": 235, "a": 255},
    "app": {"r": 160, "g": 120, "b": 230, "a": 255},
    "disk": {"r": 150, "g": 150, "b": 160, "a": 255},
    "archive": {"r": 225, "g": 160, "b": 70, "a": 255},
    "image": {"r": 90, "g": 190, "b": 130, "a": 255},
    "audio": {"r": 230, "g": 100, "b": 150, "a": 255},
    "video": {"r": 220, "g": 90, "b": 90, "a": 255},
    "code": {"r": 80, "g": 190, "b": 200, "a": 255},
    "doc": {"r": 235, "g": 110, "b": 100, "a": 255},
    "text": {"r": 170, "g": 175, "b": 185, "a": 255},
    "generic": {"r": 170, "g": 175, "b": 185, "a": 255},
}

# Border character sets: (top-left, top-right, bottom-left, bottom-right,
# horizontal, vertical). Shapes differ by outline so two badges are told
# apart even in a colourless terminal.
_BORDERS: dict[str, tuple[str, str, str, str, str, str]] = {
    "doc": ("┌", "┐", "└", "┘", "─", "│"),
    "app": ("╭", "╮", "╰", "╯", "─", "│"),
    "disk": ("╭", "╮", "╰", "╯", "┄", "┆"),
    "archive": ("┏", "┓", "┗", "┛", "━", "┃"),
    "image": ("╔", "╗", "╚", "╝", "═", "║"),
}
_SHAPE_BORDER = {
    "doc": "doc",
    "text": "doc",
    "code": "doc",
    "audio": "doc",
    "video": "doc",
    "generic": "doc",
    "app": "app",
    "disk": "disk",
    "archive": "archive",
    "image": "image",
}


def _ext(node: FsNode) -> str:
    name = node.name.lower()
    return name.rpartition(".")[2] if "." in name.lstrip(".") else ""


def badge_kind(node: FsNode) -> Badge:
    """`(shape, label, color_key)` for `node`. `label` is the upper-cased
    extension capped at four characters, `""` for a folder, `"?"` for an
    extensionless file of no known kind (Finder's own unknown-document
    mark), and `"APP"` for an application bundle."""
    ext = _ext(node)
    if node.is_dir:
        if ext == "app":
            return ("app", "APP", "app")
        return ("folder", "", "folder")
    label = ext.upper()[:4] if ext else "?"
    if ext in _DISK_EXTS:
        return ("disk", label, "disk")
    if ext in _ARCHIVE_EXTS:
        return ("archive", label, "archive")
    if ext in _IMAGE_EXTS:
        return ("image", label, "image")
    if ext in _AUDIO_EXTS:
        return ("audio", label, "audio")
    if ext in _VIDEO_EXTS:
        return ("video", label, "video")
    if ext in _DOC_EXTS:
        return ("doc", label, "doc")
    if ext in _TEXT_EXTS:
        return ("text", label, "text")
    if ext in details._CODE_EXTS or ext in ("json", "md", "markdown"):
        return ("code", label, "code")
    if ext == "app":
        return ("app", "APP", "app")
    return ("generic", label, "generic")


def badge_lines(shape: str, label: str, rows: int) -> list[str]:
    """The badge as plain text lines, exactly `rows` of them (`rows >= 3`),
    each as wide as the badge itself (callers centre them in the tile)."""
    rows = max(3, rows)
    if shape == "folder":
        lines = ["╭───╮" + " " * 5, "│   ╰" + "─" * 4 + "╮"]
        lines.extend("│" + " " * 8 + "│" for _ in range(rows - 3))
        lines.append("╰" + "─" * 8 + "╯")
        return lines
    tl, tr, bl, br, h, v = _BORDERS[_SHAPE_BORDER.get(shape, "doc")]
    inner = 6
    lines = [tl + h * inner + tr]
    middle = rows - 2
    label_row = (middle - 1) // 2 if middle > 1 else 0
    for i in range(middle):
        text = label.center(inner) if i == label_row else " " * inner
        lines.append(v + text + v)
    lines.append(bl + h * inner + br)
    return lines


def badge_width(shape: str) -> int:
    return 10 if shape == "folder" else 8


def _span(text: str, fg: dict | None, bg: dict | None = None, bold: bool = False) -> dict:
    return {"text": text, "fg": fg, "bg": bg, "bold": bold}


def badge_leaf(
    fm,
    node: FsNode,
    *,
    rows: int,
    widget_id: str,
    selected: bool = False,
    image_px: int,
    max_chars: int | None = None,
) -> dict:
    """The badge as a raw `text_display` leaf `image_px` tall. The leaf
    shrinks to the badge's own width and the tile `Column` that holds it
    (`align: center`, `gallery._thumb_tile`) centres it -- leading spaces
    would be trimmed by the engine's wrapping, so none are used. Pinned to the
    head (`auto_scroll: False`) like every other `text_display` here, and
    carries `widget_id` so a click on the icon selects the tile. `max_chars`
    cuts each line to the columns a half-scrolled tile still shows (see
    `gallery._thumb_tile`: the engine re-wraps a line wider than that)."""
    shape, label, color_key = badge_kind(node)
    accent = _ACCENTS[color_key]
    lines = []
    for text in badge_lines(shape, label, rows):
        if max_chars is not None:
            text = text[: max(1, max_chars)]
        lines.append({"spans": [_span(text.rstrip() or " ", accent, bold=selected)]})
    return {
        "id": widget_id,
        "size": {"Fixed": image_px},
        "text_display": {"id": widget_id, "lines": lines, "auto_scroll": False, "scroll_offset": 0},
    }


def thumb_media(
    fm,
    node: FsNode,
    *,
    rows: int,
    image_px: int,
    widget_id: str,
    selected: bool = False,
    max_chars: int | None = None,
):
    """The media half of a tile (or the inspector header's picture):
    a decoded raster `Image`, else (native only, `fm.native_icons`) an OS
    thumbnail/icon `Image` once the async cache has resolved one, else the
    box-drawing badge."""
    shape, label, _color = badge_kind(node)
    fallback = badge_lines(shape, label, rows)[0].strip()
    if is_raster_image(node):
        return Image(
            str(node.path),
            id=widget_id,
            fit="Contain",
            fallback_text=fallback,
            intrinsic_size=raster_image_dimensions(node),
            size={"Fixed": image_px},
        )
    if fm.native_icons:
        source = fm.icon_cache.thumbnail_for(node) or fm.icon_cache.icon_for(node)
        if source is not None:
            return Image(
                source,
                id=widget_id,
                fit="Contain",
                fallback_text=fallback,
                size={"Fixed": image_px},
            )
    if fm.pixel_badges:
        # A generated PNG: the text badge re-wraps into pieces on a pixel
        # backend (see `views/badge_png.py`).
        accent = _ACCENTS[badge_kind(node)[2]]
        return Image(
            badge_png.badge_png(shape, label, (accent["r"], accent["g"], accent["b"])),
            id=widget_id,
            fit="Contain",
            fallback_text=fallback,
            size={"Fixed": image_px},
        )
    return badge_leaf(
        fm,
        node,
        rows=rows,
        widget_id=widget_id,
        selected=selected,
        image_px=image_px,
        max_chars=max_chars,
    )
