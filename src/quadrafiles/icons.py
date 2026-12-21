"""Real OS file icons/thumbnails on native backends.

Two different pictures, two different stories:

* A **thumbnail** -- a real decoded preview of the file's own bytes. For a
  raster image this needs no OS help at all: `quadraui.app.nodes.Image`
  already decodes straight from a path (`gallery.py`'s filmstrip ships this)
  and degrades itself per-backend (Kitty-protocol graphics, a half-block
  mosaic, or `fallback_text`) -- `image_wire_for` below gives
  `views/details.py`'s icon grid the same `Image` wire dict for the same
  raster MIME types, no new quadraui capability required.
* A **real OS icon/thumbnail** -- the exact bitmap Finder/Explorer paint
  for a folder, a file of this type, or a non-raster file's own generated
  preview (a PDF's first page, a video's poster frame), from the
  platform's own icon theme/shell API. `quadraui.icon_for_path(path,
  size_px)`/`thumbnail_for_path(path, size_px)` (quadraui#3103/#3568,
  shipped 0.22.0) are the real thing now: GTK icon-theme/freedesktop
  thumbnail-cache lookups on Linux, NSWorkspace/qlmanage on macOS,
  SHGetFileInfoW on Windows, returned as raw PNG `bytes` (or `None` for a
  type the host genuinely has no icon/preview for). Both are
  module-level functions, not `QuiApp` methods -- they take no `qui`
  handle at all, so `_BackendIconService` calls them directly rather than
  probing a live one. `_BackendIconService` also catches `QuadrauiError`
  (`UnsupportedError` on a build with no platform services at all, same
  convention `ops.py`'s own `_run_in_terminal` uses for
  `run_in_terminal`), so a host with no icon theme/shell API at all still
  gets `None` back, not an exception -- the caller keeps painting the
  existing codicon exactly as if nothing had been asked.

`IconService` is the seam a test replaces with a stub (see
`tests/test_os_icons.py`) to exercise `IconCache`'s gating/caching without
a real backend call. `FileManager.icon_cache` wraps whichever service is
installed; nothing here is reached for either call unless
`FileManager.native_icons` is set (an opt-in flag `native_window_chrome`/
`native_tray` already follow, see `native_chrome.py`'s own doc) -- a real
per-platform icon or OS-generated thumbnail is wasted work on the
headless TUI backend `self.app` always talks to, even once `run_native`
has moved this app's own descriptors onto a real window. A raster file's
own direct decode (`image_wire_for`, no `IconCache` involved) carries no
such gate: the `Image` widget already decides per-backend whether it has
real pixels to paint, the same way `gallery.py`'s filmstrip already relies
on it.

`IconCache.icon_for`/`thumbnail_for` never call the installed `IconService`
themselves -- they are read from `views/details.py`'s `icon_grid_table`
*inside* `render()`, and `app.py`'s own module doc forbids any call back
into `QuiApp` from there (the reentrant-borrow panic). A cache miss is
queued instead and answered with `None` (today's codicon-only fallback).

`IconCache.resolve_pending` is what actually calls the service and fills
the cache -- but nothing in this running app's own dispatch calls it yet.
Not for the reentrant-borrow reason render/`_handle`/`_dispatch` calls
into `qui` have -- `icon_for_path`/`thumbnail_for_path` take no `qui`
handle, so there's no borrow to collide with calling them from a handler
-- but both release the GIL specifically because they may shell out
(`qlmanage`/`gio`) or touch disk, and this app has no off-main-thread call
path to hand that to yet (`QuiApp`/`QuiAppActions` are `#[unsendable]`,
the same wall `ops.py`'s own module doc describes for `self.actions`) --
calling either synchronously from a handler would stall the one thread
painting every frame for however long the lookup takes. `resolve_pending`
stays the seam `tests/test_os_icons.py`/`tests/test_icons.py` call
directly, and is where a real wiring (a worker thread posting the result
back through a `QuiAppWaker`) lands once this app adds one.

Even with real bitmaps available from `icon_for_path`/`thumbnail_for_path`,
the list view's own Name cell (`views/details.py`'s `TreeTable` row) cannot
show either result: `quadraui`'s own tree-table row shape only takes an
`Icon` (a codicon or a single Unicode glyph, plus an ASCII fallback) for
its `icon` field -- there is no `Image`-bearing field on a list row the
way `IconGridItem`'s own `image` is one on a grid tile. Real OS
icons/thumbnails show in the icon grid only, until quadraui adds one."""

from __future__ import annotations

import mimetypes
from collections import OrderedDict
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional, Protocol, runtime_checkable

from quadraui import QuadrauiError
from quadraui import icon_for_path as _quadraui_icon_for_path
from quadraui import thumbnail_for_path as _quadraui_thumbnail_for_path

from .fs import Node, _safe_mtime
from .preview_content import image_dimensions

#: `quadraui.app.nodes.ImageSourceSpec`: a filesystem path, raw encoded
#: bytes, or an already-tagged wire `ImageSource` dict.
ImageSourceSpec = Any

#: `image/*` MIME types `Image` cannot decode -- same exclusion
#: `views/details.py`'s own `_RASTER_IMAGE_EXCLUDED_MIME` uses for the
#: preview pane.
_RASTER_IMAGE_EXCLUDED_MIME = {"image/svg+xml"}


def raster_image_mime(node: Node) -> str | None:
    """The guessed MIME type for `node` if it's a file `Image` can decode
    straight from its own path (any `image/*` MIME type except
    `_RASTER_IMAGE_EXCLUDED_MIME`), else `None` -- the single
    `mimetypes.guess_type` call `is_raster_image` and any caller that also
    needs the MIME type (`views/details.py`'s `preview_leaf`) share, so
    neither has to call `mimetypes.guess_type` a second time to get back
    what this already computed."""
    if node.is_dir:
        return None
    mime, _encoding = mimetypes.guess_type(node.name)
    if mime is not None and mime.startswith("image/") and mime not in _RASTER_IMAGE_EXCLUDED_MIME:
        return mime
    return None


def is_raster_image(node: Node) -> bool:
    """Whether `node` is a file `Image` can decode straight from its own
    path (any `image/*` MIME type except `_RASTER_IMAGE_EXCLUDED_MIME`) --
    the same test `gallery.py`'s filmstrip already makes for its own
    thumbnails. Callers that also need the MIME type itself (not just the
    bool) should call `raster_image_mime` directly instead, to avoid
    re-running `mimetypes.guess_type`."""
    return raster_image_mime(node) is not None


@lru_cache(maxsize=4096)
def _cached_image_dimensions(path_str: str, mtime: float | None) -> tuple[int, int] | None:
    """`preview_content.image_dimensions`, memoized by `(path, mtime)` --
    the same "a header-only read rerun every frame freezes a large folder"
    reasoning `views/details.py`'s own `_cached_date_added` already applies:
    without this, every gallery/icon-grid tile's `Image` would re-read its
    own file's header bytes from disk on every single render, not just
    once per file. Keyed by `mtime` too, so a file replaced in place (same
    path, new bytes) gets a fresh read instead of a stale cached size."""
    return image_dimensions(Path(path_str))


def raster_image_dimensions(node: Node) -> tuple[int, int] | None:
    """`node`'s own pixel `(width, height)`, read from its header bytes
    only -- never a full decode (`preview_content.image_dimensions`'s own
    doc) -- for `node.path`'s own Image node to pass as `intrinsic_size`.
    `None` for anything `is_raster_image` does not cover, or whose header
    none of `image_dimensions`' per-format readers recognise -- the same
    "no `Image` leaf to size at all" contract `is_raster_image`'s other
    callers already follow; `Image` paints the same either way, just
    without a size hint to lay out before it decodes the real pixels
    itself (JDonaghy/quadraui#3618 is what goes wrong without one: the
    backend guesses a square aspect instead and stretches the real decode
    to fit it)."""
    if not is_raster_image(node):
        return None
    return _cached_image_dimensions(str(node.path), _safe_mtime(node.path))


def _image_source_wire(source: ImageSourceSpec) -> dict:
    """`ImageSourceSpec` -> the wire `ImageSource` tagged dict -- the same
    convention `quadraui.app.nodes._image_source_wire` uses for the typed
    `Image` leaf (not imported from there: private, and this module has no
    other reason to reach into `quadraui.app.nodes`): a plain `str` is a
    filesystem path, `bytes`/`bytearray` the raw encoded bytes of an image
    file already read into memory, and an already-tagged dict passes
    through unchanged."""
    if isinstance(source, dict):
        return source
    if isinstance(source, (bytes, bytearray)):
        return {"Bytes": list(source)}
    return {"Path": str(source)}


def image_wire(
    source: ImageSourceSpec,
    *,
    widget_id: str,
    fallback_text: str,
    intrinsic_size: tuple[int, int] | None = None,
) -> dict:
    """A raw wire `Image` dict for `IconGridItem.image` -- `source` is
    whatever an `IconService` call or a raster file's own path returns.
    `fallback_text` is what every backend/terminal that cannot paint real
    pixels for this tile shows instead (the same codicon the tile's `icon`
    field already carries) -- see `Image`'s own wire doc on why this is
    required, not optional. `intrinsic_size` is `source`'s own pixel
    `(width, height)` if already known (`image_wire_for`'s own
    `raster_image_dimensions` call) -- omitted for an OS-service `source`
    this module never reads a header for itself."""
    wire: dict = {
        "id": widget_id,
        "source": _image_source_wire(source),
        "fit": "Contain",
        "fallback_text": fallback_text,
    }
    if intrinsic_size is not None:
        wire["intrinsic_size"] = list(intrinsic_size)
    return wire


def image_wire_for(node: Node, *, widget_id: str, fallback_text: str) -> Optional[dict]:
    """A raw wire `Image` dict for `IconGridItem.image` -- a real decoded
    thumbnail of `node`'s own bytes, or `None` for anything `is_raster_image`
    does not cover. Carries `raster_image_dimensions(node)` as its own
    `intrinsic_size`, same as every other `Image` this app builds straight
    from a raster file's own path (`gallery.py`'s filmstrip/large preview,
    `views/details.py`'s side preview)."""
    if not is_raster_image(node):
        return None
    return image_wire(
        str(node.path),
        widget_id=widget_id,
        fallback_text=fallback_text,
        intrinsic_size=raster_image_dimensions(node),
    )


@runtime_checkable
class IconService(Protocol):
    """The seam `IconCache` fetches through -- a stub in tests,
    `_BackendIconService` (probing `qui`) in the running app. Both calls
    return `None` for "no icon/thumbnail available", never raise."""

    def icon_for_path(self, path: Path, *, is_dir: bool) -> Optional[ImageSourceSpec]: ...

    def thumbnail_for_path(self, path: Path, mtime: float | None) -> Optional[ImageSourceSpec]: ...


#: Requested bitmap size, in pixels, for `_BackendIconService.icon_for_path`
#: -- a small per-type marker, the same ballpark a tile's own codicon
#: glyph paints at, not a full preview.
_ICON_SIZE_PX = 64

#: Requested bitmap size, in pixels, for
#: `_BackendIconService.thumbnail_for_path` -- a real content preview
#: (a PDF's first page, a video's poster frame), shown larger than a
#: per-type icon so it's actually worth having over the plain codicon.
_THUMBNAIL_SIZE_PX = 256


class _BackendIconService:
    """Calls quadraui's module-level `icon_for_path`/`thumbnail_for_path`
    (quadraui#3103/#3568, shipped 0.22.0) directly -- see the module doc.
    Neither takes a `qui` handle, so this class needs none either; both
    return raw PNG `bytes` on a host whose platform has a real
    icon/thumbnail for the request, `None` for "nothing available" (an
    extension the host's icon theme has no entry for, or a non-raster
    file no backend can preview), and `QuadrauiError` (`UnsupportedError`
    on a build with no platform services at all) is caught and turned
    into the same `None` -- never raised into `IconCache`. This class is
    never called from this app's own dispatch (see the module doc on why
    there is no call site wired for that yet); it is reached directly by
    `tests/test_os_icons.py` (via a stub `IconService`) and
    `tests/test_icons.py` (against the real installed quadraui)."""

    def icon_for_path(self, path: Path, *, is_dir: bool) -> Optional[ImageSourceSpec]:
        try:
            return _quadraui_icon_for_path(str(path), _ICON_SIZE_PX)
        except QuadrauiError:
            return None

    def thumbnail_for_path(self, path: Path, mtime: float | None) -> Optional[ImageSourceSpec]:
        try:
            return _quadraui_thumbnail_for_path(str(path), _THUMBNAIL_SIZE_PX)
        except QuadrauiError:
            return None


def _type_key(path: Path, is_dir: bool) -> str:
    """Cache key for `icon_for_path`: every file of the same kind shares
    one OS icon (Finder/Explorer paint every `*.py` file the same), so
    this buckets the same way `views/details.py`'s own `_codicon_glyph`
    already does -- `"dir"` for a directory, else the lowercased
    extension (`""` for an extension-less file)."""
    if is_dir:
        return "dir"
    name = path.name.lower()
    return name.rpartition(".")[2] if "." in name else ""


#: Upper bound on `IconCache._thumbs`: a folder with thousands of files
#: (an "as Icons" view with no `items_window` counterpart to windowed-load
#: it, `views/details.py::icon_grid_table`'s own doc) would otherwise grow
#: this dict for as long as the session lasts. Icons need no such cap --
#: `_type_key` already buckets by extension, so the whole cache tops out at
#: however many distinct file kinds exist on disk, never one entry per file.
_MAX_CACHED_THUMBS = 2000


class IconCache:
    """Caches `IconService` results in front of `FileManager`: icons per
    `_type_key` (folders, and every file sharing one extension, never need
    re-fetching), thumbnails per `(path, mtime)` (a file replaced in place
    gets a fresh fetch), the latter capped at `_MAX_CACHED_THUMBS`, oldest
    (least-recently resolved) entry dropped first once that cap is
    exceeded -- the same `OrderedDict` eviction `fs._VisibleFolderWatch`
    already uses.

    `icon_for`/`thumbnail_for` are read from inside `render()`
    (`views/details.py::icon_grid_table`) and must never call `self.
    _service` themselves -- see the module doc's reentrant-borrow note. A
    cache miss is recorded in `_pending_icons`/`_pending_thumbs` instead
    and answered with `None`; `resolve_pending` is what actually calls
    `_service` and fills the cache for a later render to read -- but
    nothing in `FileManager`'s own dispatch calls it today, since this
    app has no off-main-thread call path yet for the blocking I/O either
    real call may do (see the module doc). It is exercised directly by
    `tests/test_os_icons.py`/`tests/test_icons.py` and is where a real
    wiring lands once a call path exists."""

    def __init__(self, service: IconService) -> None:
        self._service = service
        self._icons: dict[str, Optional[ImageSourceSpec]] = {}
        self._thumbs: "OrderedDict[tuple[str, Optional[float]], Optional[ImageSourceSpec]]" = OrderedDict()
        self._pending_icons: dict[str, Node] = {}
        self._pending_thumbs: dict[tuple[str, Optional[float]], Node] = {}

    def icon_for(self, node: Node) -> Optional[ImageSourceSpec]:
        key = _type_key(node.path, node.is_dir)
        if key in self._icons:
            return self._icons[key]
        self._pending_icons[key] = node
        return None

    def thumbnail_for(self, node: Node) -> Optional[ImageSourceSpec]:
        # A cached `None` (no OS-generated thumbnail for this exact
        # `(path, mtime)`) is treated the same as a real result and never
        # re-fetched -- fine for `icon_for` (a whole file kind really has
        # no icon, or it does), but every non-raster file goes through
        # here whenever `native_icons` is set, so each one burns one
        # `_MAX_CACHED_THUMBS` slot on a `None` that a backend which
        # starts supporting `thumbnail_for_path` mid-session would never
        # get a chance to replace until the file's own `mtime` changes.
        if node.is_dir:
            return None
        key = (str(node.path), node.mtime)
        if key in self._thumbs:
            self._thumbs.move_to_end(key)
            return self._thumbs[key]
        self._pending_thumbs[key] = node
        return None

    def resolve_pending(self) -> bool:
        """Fetch every cache miss `icon_for`/`thumbnail_for` queued since
        the last call, through the real `IconService`. Nothing in this
        app's own dispatch calls this today -- see the module/class doc
        on why there is no call path wired for it yet. Returns whether
        anything was actually queued, so a caller can tell a fetch just
        landed without re-reading the cache itself; nothing here reacts
        to that on its own, since a later render already reads
        `_icons`/`_thumbs` directly."""
        if not self._pending_icons and not self._pending_thumbs:
            return False
        for key, node in self._pending_icons.items():
            self._icons[key] = self._service.icon_for_path(node.path, is_dir=node.is_dir)
        self._pending_icons.clear()
        for key, node in self._pending_thumbs.items():
            self._thumbs[key] = self._service.thumbnail_for_path(node.path, node.mtime)
            self._thumbs.move_to_end(key)
        self._pending_thumbs.clear()
        while len(self._thumbs) > _MAX_CACHED_THUMBS:
            self._thumbs.popitem(last=False)
        return True
