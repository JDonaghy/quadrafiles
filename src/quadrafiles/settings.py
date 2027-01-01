"""Persisted app settings (#83): the last open tabs and their folders, each
folder's own remembered sort/view, the sidebar/preview ratios and
visibility, the two global View toggles (`show_hidden`/`show_extensions`),
and the details grid's own column order/visibility (#205/#98) -- global
(`Settings.column_order`/`.hidden_columns`) with an optional per-folder
override (`FolderView.column_order`/`.hidden_columns`,
`resolved_column_order`/`resolved_hidden_columns`) -- one JSON file in the
platform's own config dir, loaded once at startup (`app.py`'s
`FileManager.__init__`) and written back whenever any of it changes.

Framework-free, like `favorites.py` -- no `quadraui` import. Unlike
`favorites.py` (always `~/.config`, no platform split -- see that module's
own doc), this file's own home follows each platform's own convention for
*application settings* rather than XDG's cross-platform one: `~/Library/
Application Support` on macOS, `%APPDATA%` on Windows, `$XDG_CONFIG_HOME`
(or `~/.config`) everywhere else. Safe-ops rule: this module only ever
reads/writes its own JSON file; it never touches a browsed folder."""

from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

_SETTINGS_FILENAME = "settings.json"


def _config_dir(platform: str | None = None, home: Path | None = None) -> Path:
    """This platform's own application-settings directory, `quadrafiles`'
    own subfolder of it -- `places.default_sections`'s own `platform`/
    `home` parameter pair, so a test can pick either without monkeypatching
    `sys.platform`/`Path.home`/`os.environ` globally."""
    platform = platform or sys.platform
    # An explicit `home` pins the whole path under it; only the real home
    # directory defers to the environment's own override (`APPDATA` /
    # `XDG_CONFIG_HOME`), so a caller-supplied `home` is never silently
    # replaced by whatever this machine's environment happens to set.
    use_env = home is None
    home = home or Path.home()
    if platform == "darwin":
        return home / "Library" / "Application Support" / "quadrafiles"
    if platform == "win32":
        base = os.environ.get("APPDATA") if use_env else None
        return Path(base) / "quadrafiles" if base else home / "AppData" / "Roaming" / "quadrafiles"
    base = os.environ.get("XDG_CONFIG_HOME") if use_env else None
    return Path(base) / "quadrafiles" if base else home / ".config" / "quadrafiles"


def settings_path(platform: str | None = None, home: Path | None = None) -> Path:
    """Where this machine's settings file lives. Its own seam
    (`FileManager(settings_path=...)`) so a test points it at a tmp file
    instead -- the same story `favorites.favorites_path` already has."""
    return _config_dir(platform, home) / _SETTINGS_FILENAME


# Every details-grid column besides Name (#205/#98's own "Name (fixed)"):
# always shown, always first, never reorderable, so it carries no id here
# at all -- `column_order`/`hidden_columns` (on `Settings` and, optionally,
# on `FolderView` below) only ever name one of these seven. The order
# they're listed in here doubles as `DEFAULT_COLUMN_ORDER`'s own order --
# Size, Modified, Kind first (matching the three fixed columns
# `views.details` already paints after Name today), then the four new
# column types this slice adds the backing metadata for (`fs.Node.ctime`/
# `.permissions`, `fs.date_added`, and `tags`'s already-existing Finder
# color tags), each starting hidden (`DEFAULT_HIDDEN_COLUMNS`) until a
# header menu/View Options checks one on (#207).
COLUMN_IDS: tuple[str, ...] = ("size", "modified", "kind", "created", "date_added", "tags", "permissions")

# Finder's own list order: Date Modified, Size, Kind (then the optional ones).
DEFAULT_COLUMN_ORDER: tuple[str, ...] = ("modified", "size", "kind", "created", "date_added", "tags", "permissions")
DEFAULT_HIDDEN_COLUMNS: frozenset[str] = frozenset({"created", "date_added", "tags", "permissions"})


@dataclass
class FolderView:
    """One folder's own remembered sort/view (Finder's per-folder "View
    Options"), keyed by its own path (as `str`) in `Settings.folders`."""

    sort_col: int = 0
    sort_reverse: bool = False
    view_mode: str = "list"
    # Whether the user actually set `sort_col`/`sort_reverse` on this folder
    # by clicking a header (`FileManager.sort_user_set`, #164), rather than
    # just inheriting whatever sort was active when this entry was last
    # saved (`_sync_settings_snapshot` saves one on every real navigation,
    # not just a header click). Restoring this instead of always forcing
    # `True` is what lets a Recents/tag listing keep preserving its own
    # order (`search._virtual_preserves_order`) after visiting an ordinary
    # folder that never had its sort touched by hand.
    sort_user_set: bool = False

    # This folder's own column order/visibility override (Finder shows/
    # orders columns per-folder where it remembers a folder at all, #98's
    # own "Visibility and order persist per folder where Finder does,
    # otherwise globally" rule) -- `None` on both means "no override here,
    # follow `Settings.column_order`/`.hidden_columns`", the same
    # not-yet-touched-vs-an-explicit-choice tri-state `Settings.
    # sidebar_visible`'s own doc already uses, just per-folder instead of
    # global. `resolved_column_order`/`resolved_hidden_columns` below are
    # the one place that fallback is actually applied -- nothing else in
    # this module (or `fs.py`) needs to know this folder-vs-global split
    # exists.
    column_order: tuple[str, ...] | None = None
    hidden_columns: frozenset[str] | None = None


@dataclass
class Settings:
    """Exactly what gets written to `settings.json` -- every field here has
    the same default a brand new `Model`/`FileManager` already starts
    with, so a missing file (first run) and a freshly-constructed
    `Settings()` describe the same state."""

    # Open tabs, in order, each a folder path (`str`) -- a search/virtual
    # (Recents/tag) tab persists as the real folder underneath it instead
    # (its own `Node.path`, see `app.py`'s `_sync_settings_snapshot`), so
    # restoring one just reopens that folder rather than resurrecting a
    # live search or a Spotlight query.
    tabs: list[str] = field(default_factory=list)
    active_tab: int = 0

    # Per-folder sort/view, keyed by folder path (`str`).
    folders: dict[str, FolderView] = field(default_factory=dict)

    ratio: float = 0.2
    preview_ratio: float = 0.65
    preview_visible: bool = False
    gallery_inspector_visible: bool = True
    show_path_bar: bool = False
    address_style: str = "finder"
    # Tri-state, same as `FileManager._sidebar_override`: `None` means "no
    # override yet, follow the viewport width" rather than "hidden".
    sidebar_visible: bool | None = None

    show_hidden: bool = False
    show_extensions: bool = True

    # Nerd Font icons in the terminal (`View > Use Nerd Font Icons`). Tri-state:
    # `None` means "follow the terminal guess" (`theme.detect_nerd_fonts`), an
    # explicit `True`/`False` is the user's remembered choice. The
    # `--nerd-fonts`/`--no-nerd-fonts` flags and `$QUADRAFILES_NERD_FONTS` still
    # win for one run without changing what is saved.
    nerd_fonts: bool | None = None

    # Global column order/visibility (#205/#98): every folder without its
    # own `FolderView.column_order`/`.hidden_columns` override follows
    # these -- see `resolved_column_order`/`resolved_hidden_columns`.
    column_order: tuple[str, ...] = field(default_factory=lambda: DEFAULT_COLUMN_ORDER)
    hidden_columns: frozenset[str] = field(default_factory=lambda: DEFAULT_HIDDEN_COLUMNS)


def resolved_column_order(settings: Settings, folder: str) -> tuple[str, ...]:
    """The column order actually in effect for `folder` (its own path as
    `str`, the same key `Settings.folders` itself uses): that folder's own
    `FolderView.column_order` override when it has one recorded, else
    `Settings.column_order` -- the one place this module applies the
    per-folder-vs-global fallback `FolderView.column_order`'s own doc
    describes, so nothing else needs to re-derive it."""
    view = settings.folders.get(folder)
    if view is not None and view.column_order is not None:
        return view.column_order
    return settings.column_order


def resolved_hidden_columns(settings: Settings, folder: str) -> frozenset[str]:
    """The hidden-column set actually in effect for `folder` -- same
    per-folder-else-global fallback as `resolved_column_order`, just for
    `FolderView.hidden_columns`/`Settings.hidden_columns`."""
    view = settings.folders.get(folder)
    if view is not None and view.hidden_columns is not None:
        return view.hidden_columns
    return settings.hidden_columns


def load_settings(path: Path | None = None) -> tuple[Settings, str | None]:
    """`(settings, error)`: `settings` is always usable -- defaults on a
    missing file (first run; `error` is `None`, there is nothing to warn
    about) or on one that exists but won't parse into this shape (hand-
    edited, truncated by a crash mid-write, a future version's field this
    build doesn't know, ...), in which case `error` names what to show the
    user (`app.py`'s own startup status message) rather than raising and
    losing the whole session before it starts."""
    path = path or settings_path()
    try:
        raw_text = path.read_text(encoding="utf-8")
    except OSError:
        return Settings(), None
    try:
        raw = json.loads(raw_text)
        if not isinstance(raw, dict):
            raise ValueError("not a JSON object")
        settings = _settings_from_dict(raw)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        return Settings(), f"Ignored corrupt settings file ({path}): {exc}"
    return settings, None


ADDRESS_STYLES = ("finder", "crumbs")


def _address_style(value: object) -> str:
    """`value` if it names a known address-bar style, else the default --
    a hand-edited or future-version value degrades instead of raising."""
    return value if value in ADDRESS_STYLES else "finder"


def _str_list(value: object) -> list[str] | None:
    """`value` coerced to a list of its `str` elements (dropping any
    other-typed one), or `None` when `value` itself isn't a list at all --
    a missing key, an explicit `null`, or a hand-edited scalar. The same
    "degrade instead of raising on a malformed value" contract every other
    `_settings_from_dict` field here already follows -- callers tell
    "wasn't a list" (`None`) apart from "was an empty list" (`[]`, a real,
    deliberate "no columns" choice) exactly so a per-folder override's own
    `None`-means-no-override tri-state (`FolderView.column_order`'s own
    doc) isn't confused with that."""
    if not isinstance(value, list):
        return None
    return [v for v in value if isinstance(v, str)]


def _settings_from_dict(raw: dict) -> Settings:
    folders: dict[str, FolderView] = {}
    raw_folders = raw.get("folders")
    if isinstance(raw_folders, dict):
        for key, value in raw_folders.items():
            if isinstance(key, str) and isinstance(value, dict):
                folder_column_order = _str_list(value.get("column_order"))
                folder_hidden_columns = _str_list(value.get("hidden_columns"))
                folders[key] = FolderView(
                    sort_col=int(value.get("sort_col", 0)),
                    sort_reverse=bool(value.get("sort_reverse", False)),
                    view_mode=str(value.get("view_mode", "list")),
                    sort_user_set=bool(value.get("sort_user_set", False)),
                    column_order=None if folder_column_order is None else tuple(folder_column_order),
                    hidden_columns=None if folder_hidden_columns is None else frozenset(folder_hidden_columns),
                )
    sidebar_visible = raw.get("sidebar_visible")
    column_order = _str_list(raw.get("column_order"))
    hidden_columns = _str_list(raw.get("hidden_columns"))
    return Settings(
        tabs=[str(t) for t in raw.get("tabs", []) if isinstance(t, str)],
        active_tab=int(raw.get("active_tab", 0)),
        folders=folders,
        ratio=float(raw.get("ratio", 0.2)),
        preview_ratio=float(raw.get("preview_ratio", 0.65)),
        preview_visible=bool(raw.get("preview_visible", False)),
        gallery_inspector_visible=bool(raw.get("gallery_inspector_visible", True)),
        show_path_bar=bool(raw.get("show_path_bar", False)),
        address_style=_address_style(raw.get("address_style")),
        sidebar_visible=bool(sidebar_visible) if sidebar_visible is not None else None,
        show_hidden=bool(raw.get("show_hidden", False)),
        show_extensions=bool(raw.get("show_extensions", True)),
        nerd_fonts=raw["nerd_fonts"] if isinstance(raw.get("nerd_fonts"), bool) else None,
        column_order=DEFAULT_COLUMN_ORDER if column_order is None else tuple(column_order),
        hidden_columns=DEFAULT_HIDDEN_COLUMNS if hidden_columns is None else frozenset(hidden_columns),
    )


def _settings_to_dict(settings: Settings) -> dict:
    return {
        "tabs": settings.tabs,
        "active_tab": settings.active_tab,
        "folders": {
            path: {
                "sort_col": view.sort_col,
                "sort_reverse": view.sort_reverse,
                "view_mode": view.view_mode,
                "sort_user_set": view.sort_user_set,
                "column_order": None if view.column_order is None else list(view.column_order),
                "hidden_columns": None if view.hidden_columns is None else sorted(view.hidden_columns),
            }
            for path, view in settings.folders.items()
        },
        "ratio": settings.ratio,
        "preview_ratio": settings.preview_ratio,
        "preview_visible": settings.preview_visible,
        "gallery_inspector_visible": settings.gallery_inspector_visible,
        "show_path_bar": settings.show_path_bar,
        "address_style": settings.address_style,
        "sidebar_visible": settings.sidebar_visible,
        "show_hidden": settings.show_hidden,
        "show_extensions": settings.show_extensions,
        "nerd_fonts": settings.nerd_fonts,
        "column_order": list(settings.column_order),
        "hidden_columns": sorted(settings.hidden_columns),
    }


def save_settings(settings: Settings, path: Path | None = None) -> None:
    """Persist `settings`, atomically: written to a sibling temp file
    first, then `os.replace`d onto `path`, so a crash or power loss
    mid-write can never leave a half-written file a later `load_settings`
    would have to reject as corrupt. Swallows any failure (a read-only
    config dir, a temp file that can't be created, ...) the same way
    `favorites.save_favorites` already does -- persistence is a
    convenience, never worth surfacing a dialog for when the disk won't
    cooperate. `app.py`'s own `FileManager._flush_settings` is the only
    caller, and only ever debounced -- see that method's own doc."""
    path = path or settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(prefix=".settings-", suffix=".tmp", dir=str(path.parent))
    except OSError:
        return
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(_settings_to_dict(settings), f)
            f.write("\n")
        os.replace(tmp_name, path)
    except OSError:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
