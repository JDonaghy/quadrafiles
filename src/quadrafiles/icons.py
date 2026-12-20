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
  platform's own icon theme/shell API. `quadraui` exposes the seam
  (`icon_for_path`/`thumbnail_for_path`) but every in-tree backend still
  raises `QuadrauiError` from it -- the actual GTK icon-theme/macOS
  `NSWorkspace`/Windows `SHGetFileInfo` wiring behind it is separate,
  still-open follow-on work upstream. `_BackendIconService` is a `getattr`
  probe against `qui` (`FileManager.app.qui`, the object `backend_caps()`/
  `waker()` already live on) that also catches that `QuadrauiError`, the
  same convention `ops.py`'s own `_run_in_terminal` uses for
  `run_in_terminal` -- another seam that exists everywhere now but still
  only actually runs on one backend. Until a backend implements it, every
  lookup there returns `None` and the caller keeps painting the existing
  codicon, exactly as before this module existed.

`IconService` is the seam a test replaces with a stub (see
`tests/test_os_icons.py`) to exercise `IconCache`'s gating/caching without
a real backend call. `FileManager.icon_cache` wraps whichever service is
installed; nothing here is reached for either call unless
`FileManager.native_icons` is set (an opt-in flag `native_window_chrome`/
`native_tray` already follow, see `native_chrome.py`'s own doc) -- querying
`self.app.qui` for a real per-platform icon or OS-generated thumbnail makes
no sense on the headless TUI backend `self.app` always talks to, even once
`run_native` has moved this app's own descriptors onto a real window (same
reentrancy story `native_chrome.py` tells for `native_tray`). A raster
file's own direct decode (`image_wire_for`, no `IconCache` involved) carries
no such gate: the `Image` widget already decides per-backend whether it has
real pixels to paint, the same way `gallery.py`'s filmstrip already relies
on it.

`IconCache.icon_for`/`thumbnail_for` never call the installed `IconService`
themselves -- they are read from `views/details.py`'s `icon_grid_table`
*inside* `render()`, and `app.py`'s own module doc forbids any call back
into `QuiApp` from there (the reentrant-borrow panic). A cache miss is
queued instead and answered with `None` (today's codicon-only fallback);
`IconCache.resolve_pending` -- called from `FileManager._after_event`,
never from render -- is what actually calls the service and fills the
cache, so the *next* render (the one `_after_event`'s caller always
triggers) is what shows a freshly resolved image. This still runs on the
one thread `self.app.qui` may ever be touched from, not a separate worker:
`QuiApp`/`QuiAppActions` are `#[unsendable]`, the same wall `ops.py`'s own
module doc already describes for `self.actions` -- there is no actual
per-path I/O to hand to a thread pool, since the lookup itself is the call
into `qui`.

Even once a backend actually implements `icon_for_path`/`thumbnail_for_path`,
the list view's own Name cell (`views/details.py`'s `TreeTable` row) cannot
show either result: `quadraui`'s own tree-table row shape only takes an
`Icon` (a codicon or a single Unicode glyph, plus an ASCII fallback) for
its `icon` field -- there is no `Image`-bearing field on a list row the
way `IconGridItem`'s own `image` is one on a grid tile. Real OS
icons/thumbnails show in the icon grid only, until quadraui adds one."""

from __future__ import annotations

import mimetypes
from collections import OrderedDict
from pathlib import Path
from typing import Any, Optional, Protocol, runtime_checkable

from quadraui import QuadrauiError

from .fs import Node

#: `quadraui.app.nodes.ImageSourceSpec`: a filesystem path, raw encoded
#: bytes, or an already-tagged wire `ImageSource` dict.
ImageSourceSpec = Any

#: `image/*` MIME types `Image` cannot decode -- same exclusion
#: `views/details.py`'s own `_RASTER_IMAGE_EXCLUDED_MIME` uses for the
#: preview pane.
_RASTER_IMAGE_EXCLUDED_MIME = {"image/svg+xml"}


def is_raster_image(node: Node) -> bool:
    """Whether `node` is a file `Image` can decode straight from its own
    path (any `image/*` MIME type except `_RASTER_IMAGE_EXCLUDED_MIME`) --
    the same test `gallery.py`'s filmstrip already makes for its own
    thumbnails."""
    if node.is_dir:
        return False
    mime, _encoding = mimetypes.guess_type(node.name)
    return mime is not None and mime.startswith("image/") and mime not in _RASTER_IMAGE_EXCLUDED_MIME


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


def image_wire(source: ImageSourceSpec, *, widget_id: str, fallback_text: str) -> dict:
    """A raw wire `Image` dict for `IconGridItem.image` -- `source` is
    whatever an `IconService` call or a raster file's own path returns.
    `fallback_text` is what every backend/terminal that cannot paint real
    pixels for this tile shows instead (the same codicon the tile's `icon`
    field already carries) -- see `Image`'s own wire doc on why this is
    required, not optional."""
    return {
        "id": widget_id,
        "source": _image_source_wire(source),
        "fit": "Contain",
        "fallback_text": fallback_text,
    }


def image_wire_for(node: Node, *, widget_id: str, fallback_text: str) -> Optional[dict]:
    """A raw wire `Image` dict for `IconGridItem.image` -- a real decoded
    thumbnail of `node`'s own bytes, or `None` for anything `is_raster_image`
    does not cover."""
    if not is_raster_image(node):
        return None
    return image_wire(str(node.path), widget_id=widget_id, fallback_text=fallback_text)


@runtime_checkable
class IconService(Protocol):
    """The seam `IconCache` fetches through -- a stub in tests,
    `_BackendIconService` (probing `qui`) in the running app. Both calls
    return `None` for "no icon/thumbnail available", never raise."""

    def icon_for_path(self, path: Path, *, is_dir: bool) -> Optional[ImageSourceSpec]: ...

    def thumbnail_for_path(self, path: Path, mtime: float | None) -> Optional[ImageSourceSpec]: ...


class _BackendIconService:
    """Probes `qui` for `icon_for_path`/`thumbnail_for_path` -- see the
    module doc. Both names exist on every backend's `qui`, but every
    in-tree backend still raises `QuadrauiError` when called (the actual
    GTK/macOS/Windows wiring is separate, still-open follow-on work), so a
    plain `getattr` probe alone cannot tell apart "not callable" from
    "callable but still unsupported here" -- returns `None` for both
    either way."""

    def __init__(self, qui: Any) -> None:
        self._qui = qui

    def icon_for_path(self, path: Path, *, is_dir: bool) -> Optional[ImageSourceSpec]:
        fetch = getattr(self._qui, "icon_for_path", None)
        if fetch is None:
            return None
        try:
            return fetch(str(path))
        except QuadrauiError:
            return None

    def thumbnail_for_path(self, path: Path, mtime: float | None) -> Optional[ImageSourceSpec]:
        fetch = getattr(self._qui, "thumbnail_for_path", None)
        if fetch is None:
            return None
        try:
            return fetch(str(path))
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
    and answered with `None`; `resolve_pending` -- called from
    `FileManager._after_event`, after every event this app dispatches, so
    never from inside render -- is what actually calls `_service` and
    fills the cache for the next render to read."""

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
        the last call, through the real `IconService` -- the only place
        that call is safe to make (see the module/class doc). Returns
        whether anything was actually queued, so a caller can tell a fetch
        just landed without re-reading the cache itself; nothing here
        reacts to that on its own, since the next render already reads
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
