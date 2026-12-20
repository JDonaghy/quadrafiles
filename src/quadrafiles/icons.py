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
queued instead and answered with `None` (today's codicon-only fallback).

`IconCache.resolve_pending` is what actually calls the service and fills
the cache -- but nothing in this running app calls it. `_BackendIconService`
reaches `qui` directly (`self._qui.icon_for_path(...)`), and *every*
reachable point in this app's own dispatch (`_handle`, `_dispatch`,
`_after_event`, and the engine callbacks that call `_after_event` straight
from `_menu_bar_activate`/`_on_status_segment_click`) runs while `QuiApp`
holds its one mutable borrow for the dispatch -- the same reentrant-borrow
hazard the module doc already forbids for a call made from render. The one
escape hatch this app has for that borrow, the deferred `self.actions`
handle (`QuiAppActions`, queued and drained outside the borrow -- see
`app.py`'s own module doc), has no `icon_for_path`/`thumbnail_for_path` of
its own to queue onto; the pinned quadraui release exposes neither name
anywhere reachable from Python except the forbidden direct `qui` call. So
there is no call site in this app, today, where resolving a queued miss is
actually safe -- blocked on quadraui#3568 exposing a deferred form.
`resolve_pending` stays as the seam `tests/test_os_icons.py` calls
directly (simulating whatever safe call site a future `self.actions`
addition would give this app) and as what a real wiring lands on once
that exists; this still runs on the one thread `self.app.qui` may ever be
touched from, not a separate worker, even once wired: `QuiApp`/
`QuiAppActions` are `#[unsendable]`, the same wall `ops.py`'s own module
doc already describes for `self.actions` -- there is no actual per-path
I/O to hand to a thread pool, since the lookup itself is the call into
`qui`.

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
    module doc. Neither name is on the pinned quadraui's Python `qui`
    object at all today (`tests/test_os_icons.py`'s own
    "against_the_real_installed_quadraui" test confirms this), so the
    `getattr` probe returns `None` for both right now; once a backend
    exposes them, every in-tree backend is still expected to raise
    `QuadrauiError` until its own GTK/macOS/Windows icon-theme wiring
    lands (separate, still-open follow-on work), which a plain `getattr`
    probe alone cannot tell apart from "not callable at all" -- returns
    `None` for both either way. This class is never called from this
    app's own dispatch (see the module doc on why there is no safe call
    site for that yet); it is only reached directly by
    `tests/test_os_icons.py`."""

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
    and answered with `None`; `resolve_pending` is what actually calls
    `_service` and fills the cache for a later render to read -- but
    nothing in `FileManager`'s own dispatch calls it today, since no
    point in that dispatch is safe to call `_service` from either (see
    the module doc). It is exercised directly by `tests/test_os_icons.py`
    and is where a real wiring lands once a safe call site exists."""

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
        on why there is no safe call site for it yet. Returns whether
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
