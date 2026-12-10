"""Persisted app settings (#83): the last open tabs and their folders, each
folder's own remembered sort/view, the sidebar/preview ratios and
visibility, and the two global View toggles (`show_hidden`/
`show_extensions`) -- one JSON file in the platform's own config dir,
loaded once at startup (`app.py`'s `FileManager.__init__`) and written back
whenever any of it changes.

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
    # Tri-state, same as `FileManager._sidebar_override`: `None` means "no
    # override yet, follow the viewport width" rather than "hidden".
    sidebar_visible: bool | None = None

    show_hidden: bool = False
    show_extensions: bool = True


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


def _settings_from_dict(raw: dict) -> Settings:
    folders: dict[str, FolderView] = {}
    raw_folders = raw.get("folders")
    if isinstance(raw_folders, dict):
        for key, value in raw_folders.items():
            if isinstance(key, str) and isinstance(value, dict):
                folders[key] = FolderView(
                    sort_col=int(value.get("sort_col", 0)),
                    sort_reverse=bool(value.get("sort_reverse", False)),
                    view_mode=str(value.get("view_mode", "list")),
                    sort_user_set=bool(value.get("sort_user_set", False)),
                )
    sidebar_visible = raw.get("sidebar_visible")
    return Settings(
        tabs=[str(t) for t in raw.get("tabs", []) if isinstance(t, str)],
        active_tab=int(raw.get("active_tab", 0)),
        folders=folders,
        ratio=float(raw.get("ratio", 0.2)),
        preview_ratio=float(raw.get("preview_ratio", 0.65)),
        preview_visible=bool(raw.get("preview_visible", False)),
        sidebar_visible=bool(sidebar_visible) if sidebar_visible is not None else None,
        show_hidden=bool(raw.get("show_hidden", False)),
        show_extensions=bool(raw.get("show_extensions", True)),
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
            }
            for path, view in settings.folders.items()
        },
        "ratio": settings.ratio,
        "preview_ratio": settings.preview_ratio,
        "preview_visible": settings.preview_visible,
        "sidebar_visible": settings.sidebar_visible,
        "show_hidden": settings.show_hidden,
        "show_extensions": settings.show_extensions,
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
