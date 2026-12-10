"""User-pinned sidebar favorites (#163): a small persisted list of folders
the user chose to pin, via a folder context menu's "Add to Sidebar" /
"Remove from Sidebar" pair (`app.py`'s `_add_favorite`/`_remove_favorite`),
merged into the platform's own first `places.py` section -- Finder's
"Favorites", Explorer's "Quick access", Nautilus's "Places" -- the same
section each platform's own file manager lets a user drag a folder into.

Framework-free, like `places.py` -- no `quadraui` import. Safe-ops rule:
this module only ever reads/writes its own JSON config file; it never
touches the pinned folders themselves (no create/move/delete), so pinning
and unpinning can never trip the trash-only destructive-ops rule."""

from __future__ import annotations

import json
import os
from pathlib import Path

from .places import Place, PlaceSection

# `places._gtk_bookmarks` already uses this same pair for a user-curated
# folder shortcut (GTK's own bookmark file) -- reused here rather than
# picked fresh, since it's already proven to resolve against the installed
# quadraui build's curated codicon subset (`Place`'s own doc on
# JDonaghy/quadraui#2449).
_FAVORITE_CODICON = "flag"
_FAVORITE_FALLBACK = "⚑"


def _config_dir() -> Path:
    """`$XDG_CONFIG_HOME/quadrafiles` if set, else `~/.config/quadrafiles` --
    the same XDG base-directory rule every platform's own config lives
    under (not just Linux's; there's no per-OS favorites location to
    diverge on the way `places.py`'s sidebar sections do, since pinning
    has no platform-specific behavior to anchor one on)."""
    base = os.environ.get("XDG_CONFIG_HOME")
    return Path(base) / "quadrafiles" if base else Path.home() / ".config" / "quadrafiles"


def favorites_path() -> Path:
    """Where the pinned-favorites list lives on this machine. Its own seam
    (passed as `FileManager(favorites_path=...)` / every function below's
    own `path` parameter) so a test can point it at a tmp file instead of
    monkeypatching `Path.home`/`os.environ` globally."""
    return _config_dir() / "favorites.json"


def load_favorites(path: Path | None = None) -> list[Path]:
    """Ordered list of pinned folder paths. A missing file, an unreadable
    one, or malformed/non-list JSON all read back as "no favorites yet"
    rather than raising -- the same posture `places.py`'s own config
    readers (`_gtk_bookmarks`, `_xdg_user_dirs`) take toward a file that
    might not exist or might be hand-edited into something odd. A pinned
    path that no longer exists on this machine (an unmounted drive, a
    deleted folder) is dropped silently, same "degrades to not shown"
    `places._existing` applies to every other `Place`."""
    path = path or favorites_path()
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(raw, list):
        return []
    paths: list[Path] = []
    for entry in raw:
        if isinstance(entry, str) and Path(entry).is_dir():
            paths.append(Path(entry))
    return paths


def save_favorites(paths: list[Path], path: Path | None = None) -> None:
    """Persist `paths`, in order, creating `~/.config/quadrafiles` (or
    `path`'s own parent) if this is the first favorite ever pinned.
    Swallows a write failure (a read-only home, a config dir that can't be
    created, ...) -- pinning is a convenience, not worth surfacing a
    dialog for when it can't be saved."""
    path = path or favorites_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps([str(p) for p in paths]) + "\n", encoding="utf-8")
    except OSError:
        pass


def add_favorite(folder: Path, path: Path | None = None) -> list[Path]:
    """Pin `folder`: load the current list, append `folder` unless it's
    already there, save, and return the resulting list either way --
    re-adding an already-pinned folder is a no-op read, not a duplicate
    row, so a double click (or the same folder offered from both the
    folder-context-menu and -- once it's pinned -- the sidebar-row-context-
    menu) can't desync the two."""
    favorites = load_favorites(path)
    if folder not in favorites:
        favorites.append(folder)
        save_favorites(favorites, path)
    return favorites


def remove_favorite(folder: Path, path: Path | None = None) -> list[Path]:
    """Unpin `folder`. A no-op (and nothing re-saved) if it wasn't pinned
    to begin with."""
    favorites = load_favorites(path)
    if folder not in favorites:
        return favorites
    favorites = [f for f in favorites if f != folder]
    save_favorites(favorites, path)
    return favorites


def merge_favorites(sections: list[PlaceSection], favorites: list[Path]) -> list[PlaceSection]:
    """`sections` with `favorites` merged into the *first* one -- Finder's
    own "Favorites", Explorer's own "Quick access", Nautilus's own
    "Places" -- the section each platform's own file manager lets a user
    drag a folder into, so a pinned folder lands next to the platform's
    own defaults rather than in a section of its own. A favorite that's
    already shown there (one of the platform's own defaults, or pinned
    twice) is skipped rather than duplicated; a favorite that no longer
    exists on this machine is skipped too, same as `load_favorites`
    already drops it on the read side -- this second check is for a
    caller that built `favorites` some other way (a test). `sections`
    itself is never mutated (every `PlaceSection`/`Place` is frozen) --
    this returns a new list, reusing every section but the first one
    as-is. The first section can carry a `VirtualPlace` row too (#164's
    own Recents, merged into Favorites) -- that one has no `.path` at all,
    so it's skipped here rather than counted as "already shown there"."""
    if not favorites or not sections:
        return sections
    first = sections[0]
    existing_paths = {place.path for place in first.places if isinstance(place, Place)}
    pinned = tuple(
        Place(folder.name or str(folder), folder, _FAVORITE_CODICON, _FAVORITE_FALLBACK)
        for folder in favorites
        if folder not in existing_paths and folder.is_dir()
    )
    if not pinned:
        return sections
    merged_first = PlaceSection(first.title, first.places + pinned)
    return [merged_first, *sections[1:]]


def is_favorite(folder: Path, favorites: list[Path]) -> bool:
    """Whether `folder` is already pinned -- `app.py`'s own folder context
    menu reads this to decide between offering "Add to Sidebar" and
    "Remove from Sidebar" on the very same item id pair a pinned sidebar
    row's own context menu uses."""
    return folder in favorites
