"""Pure, framework-free preview-pane content (#84): a folder's own item-
count/size/first-children summary, a code file's syntax-highlighted
spans (pygments, the optional `preview` extra -- `None` when it isn't
installed or no lexer matches the file's name, so the caller's own
plain-text path stays the fallback either way), an archive's (zip/tar)
entry list, and the Kind/Size/Created/Modified(/Dimensions, for an
image) metadata block painted under whichever of those a preview
resolves to.

No quadraui import, same as `fmt.py`/`fs.py`: every function here takes
a `Node` (or primitive values) and returns plain strings or
`theme._styled_text`-shaped span lists -- no rendering, no event wiring,
no callbacks, unit-testable with no running `FileManager`.

`quadrafiles.app` re-exports every public name here; tests import them
from there too, same convention `fmt.py`/`fs.py` already follow.
"""

from __future__ import annotations

import os
import struct
import tarfile
import zipfile
from pathlib import Path

from .fmt import human_kind, human_mtime, human_size
from .fs import Node, load_children

try:  # pygments is the optional `preview` extra, not a hard dependency
    from pygments import lex as _pygments_lex
    from pygments.lexers import get_lexer_for_filename as _get_lexer_for_filename
    from pygments.styles import get_style_by_name as _get_style_by_name
    from pygments.util import ClassNotFound as _LexerNotFound

    PYGMENTS_AVAILABLE = True
except ImportError:
    PYGMENTS_AVAILABLE = False


def _styled(text: str, fg: dict | None = None) -> dict:
    """One `StyledText` with a single span -- `theme._styled_text`'s own
    shape, plus an explicit `fg` for a syntax-highlighted token. Kept
    local (not imported from `theme`) so this module stays quadraui-free."""
    return {"spans": [{"text": text, "fg": fg, "bg": None}]}


def _cap_rows(rows: list[dict], capacity: int) -> list[dict]:
    """Caps `rows` to `capacity`, trading the last kept row for a
    "truncated" marker when there's more than that to show -- the same
    truncation convention `views.details.preview_lines` already uses for
    an overlong text file, reused here for a folder listing or an
    archive's own entry list."""
    capacity = max(1, capacity)
    if len(rows) <= capacity:
        return rows
    if capacity == 1:
        return rows[:1]
    return rows[: capacity - 1] + [_styled("… (truncated)")]


# --- folder summary ---------------------------------------------------------


FOLDER_PREVIEW_MAX_CHILDREN = 20  # the issue's own "first ~20 children" cap


def _item_count_text(count: int) -> str:
    return "1 item" if count == 1 else f"{count} items"


_listing_cache: tuple[tuple[str, int, bool], list[Node]] | None = None


def folder_listing(node: Node, *, show_hidden: bool = False) -> list[Node]:
    """`node`'s immediate children for the preview pane, without loading
    them into the model: an already-loaded `node.children` is reused as-is,
    otherwise a shallow one-level scan goes into a detached copy of `node`,
    so `node.children` stays `None` and the list view's lazy-expand path
    (`children is None` -> ChildrenRequested) still sees it as unread. The
    last detached scan is memoized on (path, directory mtime, show_hidden),
    so re-rendering the same selection doesn't re-read the folder every
    frame, while an added/removed entry (which bumps the mtime) does."""
    global _listing_cache
    if not node.is_dir:
        return []
    if node.children is not None:
        return node.children
    try:
        mtime_ns = node.path.stat().st_mtime_ns
    except OSError:
        return []
    key = (str(node.path), mtime_ns, show_hidden)
    if _listing_cache is not None and _listing_cache[0] == key:
        return _listing_cache[1]
    detached = Node(name=node.name, path=node.path, is_dir=True)
    load_children(detached, show_hidden=show_hidden)
    children = detached.children or []
    _listing_cache = (key, children)
    return children


def folder_summary_lines(node: Node, *, show_hidden: bool = False) -> list[dict]:
    """"N items", the folder's own shallow size (the sum of its direct
    file children's already-known `size_bytes` -- computed lazily here,
    on demand, never recursively into a subfolder), and the first
    `FOLDER_PREVIEW_MAX_CHILDREN` child names, read via `folder_listing`
    (which never loads children into the model node itself)."""
    children = folder_listing(node, show_hidden=show_hidden)
    rows = [_styled(_item_count_text(len(children)))]
    file_sizes = [c.size_bytes for c in children if not c.is_dir and c.size_bytes is not None]
    if file_sizes:
        rows.append(_styled(f"Size: {human_size(sum(file_sizes))}"))
    shown = children[:FOLDER_PREVIEW_MAX_CHILDREN]
    if shown:
        rows.append(_styled(""))
        rows.extend(_styled(child.name) for child in shown)
        remaining = len(children) - len(shown)
        if remaining > 0:
            rows.append(_styled(f"… and {remaining} more"))
    return rows


# --- archives (zip, tar) -----------------------------------------------------

_ZIP_EXTENSIONS = (".zip",)
_TAR_EXTENSIONS = (".tar", ".tar.gz", ".tgz", ".tar.bz2", ".tbz2", ".tar.xz", ".txz")


def archive_kind(name: str) -> str | None:
    """`"zip"`/`"tar"` by `name`'s own extension, or `None` for anything
    else -- the quick, no-I/O check `preview_lines` makes before ever
    trying to actually open the file as an archive."""
    lower = name.lower()
    if lower.endswith(_ZIP_EXTENSIONS):
        return "zip"
    if lower.endswith(_TAR_EXTENSIONS):
        return "tar"
    return None


def archive_entry_names(path: Path, kind: str, *, limit: int | None = None) -> list[str] | None:
    """Every entry path inside the zip/tar archive at `path`, or `None`
    on anything that isn't actually a readable archive of that `kind`
    (corrupt file, a `.zip`-named file that isn't really one) -- the
    caller falls back to the ordinary binary-file size/type placeholder
    then, same as any other unreadable file.

    `zipfile.namelist()` only reads the central directory, so the zip
    path is always cheap regardless of `limit`. A tar has no such index:
    `TarFile.getnames()` walks (and for a compressed tar, decompresses)
    every member to build its list, which can freeze the UI for minutes
    on a multi-GB archive since this runs synchronously on every
    selection change. So the tar path iterates the archive's own stream
    (`for member in tf`) and stops as soon as `limit` names have been
    collected, reading only as far into the archive as the preview can
    ever show."""
    try:
        if kind == "zip":
            with zipfile.ZipFile(path) as zf:
                names = zf.namelist()
                return names if limit is None else names[:limit]
        with tarfile.open(path) as tf:
            names = []
            for member in tf:
                names.append(member.name)
                if limit is not None and len(names) >= limit:
                    break
            return names
    except (OSError, zipfile.BadZipFile, tarfile.TarError, EOFError):
        return None


def archive_entry_lines(path: Path, kind: str, *, capacity: int) -> list[dict] | None:
    """`archive_entry_names`, styled and capped to `capacity` rows -- or
    `None` when the archive couldn't be read at all. Asks for one more
    name than `capacity` so `_cap_rows` can tell "exactly `capacity`
    entries" apart from "more than that", without ever reading further
    into the archive than that one extra member."""
    names = archive_entry_names(path, kind, limit=capacity + 1)
    if names is None:
        return None
    if not names:
        return [_styled("(empty archive)")]
    return _cap_rows([_styled(name) for name in names], capacity)


# --- metadata block: Kind / Size / Created / Modified / Dimensions ----------


def metadata_lines(node: Node, *, dimensions: tuple[int, int] | None = None) -> list[dict]:
    """Kind/Size-or-item-count/Modified/Created(/Dimensions) -- the same
    vocabulary `app.py`'s own Get Info dialog (`FileManager.
    _request_get_info`) already uses, reused rather than duplicated, for
    the metadata block painted under the preview pane's own content.
    `[]` on a `stat()` failure (a file that vanished between selection
    and render) rather than raising -- the preview's own content already
    handles that case with its own placeholder; the metadata block
    simply has nothing to add."""
    try:
        st = node.path.stat()
    except OSError:
        return []
    if node.is_dir:
        size_line = f"Contains: {_item_count_text(len(folder_listing(node)))}"
    else:
        size_line = f"Size: {human_size(st.st_size)}"
    created = getattr(st, "st_birthtime", st.st_ctime)
    lines = [
        _styled(f"Kind: {human_kind(node.name, node.is_dir)}"),
        _styled(size_line),
        _styled(f"Modified: {human_mtime(st.st_mtime)}"),
        _styled(f"Created: {human_mtime(created)}"),
    ]
    if dimensions is not None:
        lines.append(_styled(f"Dimensions: {dimensions[0]} × {dimensions[1]}"))
    return lines


# --- image dimensions: header-only, no decode, no extra dependency ---------
#
# Parses just enough of each format's own header to read width/height --
# never a full decode (that's `quadraui.app.Image`'s own job on whichever
# backend paints the real picture); Pillow/PIL is not a dependency this
# app carries anywhere else, so this stays a handful of `struct.unpack`
# calls rather than pulling one in just for a Dimensions line.


def _png_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 24 or data[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    width, height = struct.unpack(">II", data[16:24])
    return width, height


def _gif_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 10 or data[:6] not in (b"GIF87a", b"GIF89a"):
        return None
    width, height = struct.unpack("<HH", data[6:10])
    return width, height


def _bmp_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 26 or data[:2] != b"BM":
        return None
    width, height = struct.unpack("<ii", data[18:26])
    return width, abs(height)


def _jpeg_dimensions(data: bytes) -> tuple[int, int] | None:
    if len(data) < 4 or data[:2] != b"\xff\xd8":
        return None
    i = 2
    while i + 4 <= len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD9:
            i += 2
            continue
        seg_len = struct.unpack(">H", data[i + 2 : i + 4])[0]
        if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
            if i + 9 > len(data):
                return None
            height, width = struct.unpack(">HH", data[i + 5 : i + 9])
            return width, height
        i += 2 + seg_len
    return None


_IMAGE_DIMENSION_READERS = (_png_dimensions, _gif_dimensions, _bmp_dimensions, _jpeg_dimensions)


def image_dimensions(path: Path, *, max_bytes: int = 64 * 1024) -> tuple[int, int] | None:
    """Best-effort `(width, height)` from `path`'s own header bytes --
    `None` on a read error or a format none of the small per-format
    parsers above recognise; the metadata block simply omits the
    Dimensions line then, same as any other field it can't fill in."""
    try:
        with path.open("rb") as f:
            data = f.read(max_bytes)
    except OSError:
        return None
    for reader in _IMAGE_DIMENSION_READERS:
        dims = reader(data)
        if dims is not None:
            return dims
    return None


# --- code: syntax highlighting (pygments), with a 16-color TUI fallback ----

_PYGMENTS_STYLE = "default"

# Approximate RGB for the 16 base ANSI colors (the standard VGA/xterm
# palette) -- what a syntax color snaps to when the live terminal hasn't
# confirmed truecolor support (`supports_truecolor`), so highlighting still
# reads as *some* color distinction on a 16-color TUI rather than vanishing
# into the theme's default foreground.
_ANSI_16_RGB = (
    (0, 0, 0), (128, 0, 0), (0, 128, 0), (128, 128, 0),
    (0, 0, 128), (128, 0, 128), (0, 128, 128), (192, 192, 192),
    (128, 128, 128), (255, 0, 0), (0, 255, 0), (255, 255, 0),
    (0, 0, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255),
)


def _nearest_ansi16(rgb: tuple[int, int, int]) -> tuple[int, int, int]:
    return min(_ANSI_16_RGB, key=lambda c: sum((a - b) ** 2 for a, b in zip(c, rgb)))


def supports_truecolor(env: dict[str, str] | None = None) -> bool:
    """Whether the live terminal can paint full 24-bit RGB -- `$COLORTERM`
    (`truecolor`/`24bit`) says so outright, or `$TERM` naming the
    `direct`-color terminfo variant some terminals set instead (e.g.
    `xterm-direct`); everything else degrades to the nearest of the 16
    base ANSI colors. A terminal can't be asked directly, same reason
    `theme.detect_nerd_fonts` is a guess too -- a native/pixel backend
    never needs this at all, since it's always truecolor."""
    env = os.environ if env is None else env
    colorterm = env.get("COLORTERM", "").strip().lower()
    if colorterm in ("truecolor", "24bit"):
        return True
    return "direct" in env.get("TERM", "").strip().lower()


def _hex_to_rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return int(value[0:2], 16), int(value[2:4], 16), int(value[4:6], 16)


def _token_fg(color_hex: str | None, *, truecolor: bool) -> dict | None:
    if not color_hex:
        return None  # theme-default, same as every other uncolored span
    rgb = _hex_to_rgb(color_hex)
    if not truecolor:
        rgb = _nearest_ansi16(rgb)
    r, g, b = rgb
    return {"r": r, "g": g, "b": b, "a": 255}


def highlighted_lines(text: str, filename: str, *, truecolor: bool = True) -> list[dict] | None:
    """One span-list row per line of `text`, colored by pygments' own
    lexer guess for `filename` (by name/extension pattern, the same
    "don't sniff the content" guess `mimetypes.guess_type` already makes
    elsewhere in this app) and its `default` style -- or `None` when
    pygments isn't installed (the optional `preview` extra) or no lexer
    recognises `filename`, so the caller's own plain `_styled_text` rows
    stay the fallback either way. `truecolor=False` (the TUI, on a
    terminal `supports_truecolor` says isn't one) snaps every token's
    color to the nearest of the 16 base ANSI colors instead of the
    pygments style's own full RGB."""
    if not PYGMENTS_AVAILABLE:
        return None
    try:
        lexer = _get_lexer_for_filename(filename, stripnl=False)
    except _LexerNotFound:
        return None
    style = _get_style_by_name(_PYGMENTS_STYLE)
    rows: list[list[dict]] = [[]]
    for token_type, value in _pygments_lex(text, lexer):
        fg = _token_fg(style.style_for_token(token_type).get("color"), truecolor=truecolor)
        parts = value.split("\n")
        for i, part in enumerate(parts):
            if part:
                rows[-1].append({"text": part, "fg": fg, "bg": None})
            if i < len(parts) - 1:
                rows.append([])
    return [{"spans": spans or [{"text": "", "fg": None, "bg": None}]} for spans in rows]
