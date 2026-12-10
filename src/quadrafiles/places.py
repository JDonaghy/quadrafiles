"""Per-OS sidebar places -> `(Place, PlaceSection)` descriptors.

The sidebar is navigation only, like Finder's: `default_sections` picks
Finder's own default sidebar on macOS, Explorer's on Windows, Nautilus's
elsewhere -- decided by the host OS, not the backend, so the TUI on a Mac
shows Finder's places too. Framework-free -- no `quadraui` import.
`quadrafiles.app` re-exports every public name here; tests keep
importing them from there.
"""

from __future__ import annotations

import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse


@dataclass(frozen=True)
class Place:
    """One sidebar entry: a folder the platform's own file manager pins
    there (Desktop, Downloads, a mounted volume, ...). `codicon` must be in
    quadraui's curated subset (`codicon_names::NAMES` -- ~50 names, no
    home/cloud/drive/download glyphs yet -- JDonaghy/quadraui#2449), so
    some icons are stand-ins. An unknown name only raises on the second
    rendered frame (JDonaghy/quadraui#2450)."""

    label: str
    path: Path
    codicon: str
    # Painted instead of the codicon when nerd fonts are off (the TUI's
    # default): a single-width symbol any terminal font has, so places stay
    # distinguishable at a glance without one.
    fallback: str = "▪"


@dataclass(frozen=True)
class PlaceSection:
    """A titled, collapsible group of `Place`s."""

    title: str
    places: tuple[Place, ...]


def _existing(places: list[Place]) -> tuple[Place, ...]:
    """`places` minus any whose folder doesn't exist on this machine (no
    iCloud, no `~/Music`, an unmounted drive...)."""
    return tuple(p for p in places if p.path.is_dir())


def _mac_volumes() -> list[Place]:
    """Finder's Locations: every volume under `/Volumes`. The boot volume
    shows up there as a symlink back to `/` -- it keeps its own name
    ("Macintosh HD") but browses `/` itself, as Finder's does."""
    volumes: list[Place] = []
    try:
        entries = sorted(Path("/Volumes").iterdir(), key=lambda p: p.name.lower())
    except OSError:
        entries = []
    boot: list[Place] = []
    for entry in entries:
        if entry.name.startswith("."):
            continue
        try:
            is_boot = entry.resolve() == Path("/")
        except OSError:
            continue
        if is_boot:
            boot.append(Place(entry.name, Path("/"), "root-folder", "▣"))
        else:
            volumes.append(Place(entry.name, entry, "database", "▤"))
    if not boot:
        boot.append(Place("Macintosh HD", Path("/"), "root-folder", "▣"))
    return boot + volumes


def _mac_sections(home: Path) -> list[PlaceSection]:
    """Finder's default sidebar (AirDrop/Recents/Tags left out: they are
    searches and services, not folders)."""
    sections = [
        PlaceSection(
            "Favorites",
            _existing([
                Place("Applications", Path("/Applications"), "package", "◆"),
                Place("Desktop", home / "Desktop", "layout", "▭"),
                Place("Documents", home / "Documents", "files", "≡"),
                Place("Downloads", home / "Downloads", "folder", "↓"),
                Place(home.name, home, "account", "⌂"),
            ]),
        ),
        PlaceSection(
            "iCloud",
            _existing([
                Place("iCloud Drive", home / "Library" / "Mobile Documents" / "com~apple~CloudDocs", "sync", "○"),
            ]),
        ),
        PlaceSection("Locations", _existing(_mac_volumes())),
    ]
    return [s for s in sections if s.places]


# Win32's own `GetDriveTypeW` code for a drive mapped to a network share --
# the rest of its return values (removable, fixed, CD-ROM, RAM disk, ...)
# all land in "This PC" the way Explorer's own nav pane does, so only this
# one is checked for.
_DRIVE_REMOTE = 4


def _win_volume_label(root: str) -> str:
    """The real label `GetVolumeInformationW` reports for `root` (e.g.
    `"C:\\\\"`) -- `""` off Windows, before a Win32 call can even be
    attempted, or on any other failure (unmounted/unreadable media), which
    callers treat the same as Explorer's own "no label set" case."""
    try:
        import ctypes

        buf = ctypes.create_unicode_buffer(261)
        ok = ctypes.windll.kernel32.GetVolumeInformationW(  # type: ignore[attr-defined]
            root, buf, len(buf), None, None, None, None, 0
        )
        return buf.value if ok else ""
    except Exception:
        return ""


def _win_drive_type(root: str) -> int:
    """The Win32 `GetDriveTypeW` code for `root` -- `0` (`DRIVE_UNKNOWN`)
    off Windows or on any other failure, so a caller that only ever compares
    against `_DRIVE_REMOTE` degrades to "treat it as local" safely."""
    try:
        import ctypes

        get_drive_type = ctypes.windll.kernel32.GetDriveTypeW  # type: ignore[attr-defined]
        get_drive_type.restype = ctypes.c_uint
        return get_drive_type(root)
    except Exception:
        return 0


def _windows_drive_letters() -> list[str]:
    """Which drive letters exist on this machine -- its own seam so a test
    can inject a fixed set instead of probing real drives."""
    return [letter for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ" if Path(f"{letter}:\\").exists()]


def _onedrive_path(home: Path) -> Path | None:
    """Where this machine's locally-synced OneDrive folder lives, if any --
    `%OneDriveConsumer%`/`%OneDrive%` when set (the sync client sets one of
    these once signed in), else the common `~/OneDrive` default a fresh
    install uses, else `None` so the whole section is left out rather than
    shown empty (there's nothing to pin if OneDrive was never set up)."""
    for var in ("OneDriveConsumer", "OneDrive"):
        value = os.environ.get(var)
        if value and Path(value).is_dir():
            return Path(value)
    fallback = home / "OneDrive"
    return fallback if fallback.is_dir() else None


def _windows_drive_label(letter: str, root: str) -> str:
    """Explorer's own drive row text: `"<label> (<letter>:)"`, or
    `"Local Disk (<letter>:)"` -- Explorer's fallback for *any* unlabeled
    drive, not just the boot one -- when `root` has no volume label."""
    label = _win_volume_label(root)
    return f"{label} ({letter}:)" if label else f"Local Disk ({letter}:)"


def _windows_sections(home: Path) -> list[PlaceSection]:
    """Explorer's navigation pane: Quick access's default pins, OneDrive's
    own pinned folder (if this machine has one synced locally), then This
    PC's drives and, if any drive letter is actually a mapped network
    share, a Network locations section for those. ("Home" and "Gallery"
    are Windows 11's own virtual aggregated views -- a live query over
    recent/frequent files and photos, not a folder a `Place` can point at
    -- so unlike the real pinned folders below, they stay out; the same
    reasoning the Finder sidebar's own doc uses to leave out AirDrop/
    Recents/Tags.)"""
    sections = [
        PlaceSection(
            "Quick access",
            _existing([
                Place("Home", home, "account", "⌂"),
                Place("Desktop", home / "Desktop", "layout", "▭"),
                Place("Downloads", home / "Downloads", "folder", "↓"),
                Place("Documents", home / "Documents", "files", "≡"),
                Place("Pictures", home / "Pictures", "file-media", "▨"),
                Place("Music", home / "Music", "file-media", "♪"),
                Place("Videos", home / "Videos", "file-media", "►"),
            ]),
        ),
    ]

    onedrive = _onedrive_path(home)
    if onedrive is not None:
        sections.append(PlaceSection("OneDrive", (Place("OneDrive", onedrive, "sync", "○"),)))

    local_drives: list[Place] = []
    network_drives: list[Place] = []
    for letter in _windows_drive_letters():
        root = f"{letter}:\\"
        place = Place(_windows_drive_label(letter, root), Path(root), "database", "▤")
        if _win_drive_type(root) == _DRIVE_REMOTE:
            network_drives.append(place)
        else:
            local_drives.append(place)
    sections.append(PlaceSection("This PC", tuple(local_drives)))
    if network_drives:
        sections.append(PlaceSection("Network locations", tuple(network_drives)))

    return [s for s in sections if s.places]


_XDG_DIR_LINE = re.compile(r'\s*XDG_(\w+)_DIR\s*=\s*"(.*)"')


def _xdg_user_dirs(home: Path) -> dict[str, Path]:
    """Parse `~/.config/user-dirs.dirs`, xdg-user-dirs' own file, into
    `{"DESKTOP": Path, ...}`. `xdg-user-dirs-update` writes one
    `XDG_*_DIR="$HOME/Whatever"` assignment per line and localizes the
    folder names themselves (a French desktop gets `$HOME/Bureau`, not
    `$HOME/Desktop`) -- `$HOME` in the value is always this literal
    four-character token, never a real shell expansion, so a plain
    `str.replace` round-trips it. A commented-out override (`#
    XDG_DESKTOP_DIR="..."`) or the file's own header comment is skipped
    outright rather than matched -- `match` only anchors at the start of
    the (stripped) line, it doesn't skip past a leading `#` on its own. A
    folder xdg-user-dirs-update marks disabled (`XDG_FOO_DIR="$HOME/"`)
    resolves right back to `home` itself, so it's dropped too: Nautilus
    hides a user dir that's really just Home under another name. Missing
    file or key means "use this app's own English default", handled by
    the caller, not here."""
    dirs: dict[str, Path] = {}
    try:
        text = (home / ".config" / "user-dirs.dirs").read_text(encoding="utf-8")
    except OSError:
        return dirs
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#"):
            continue
        match = _XDG_DIR_LINE.match(stripped)
        if match is None:
            continue
        key, value = match.groups()
        resolved = Path(value.replace("$HOME", str(home)))
        if resolved == home:
            continue
        dirs[key] = resolved
    return dirs


# `/proc/mounts` lines for these filesystem types are never a volume a user
# would navigate to -- kernel pseudo-filesystems, container/snap overlays,
# and bind-mount noise -- so they're skipped outright rather than filtered
# by mount point.
_PSEUDO_FSTYPES = {
    "proc", "sysfs", "devtmpfs", "devpts", "tmpfs", "cgroup", "cgroup2",
    "pstore", "bpf", "tracefs", "debugfs", "mqueue", "hugetlbfs",
    "securityfs", "autofs", "rpc_pipefs", "configfs", "fusectl",
    "binfmt_misc", "overlay", "squashfs", "efivarfs",
}

# Mount points under these roots are either already covered elsewhere
# (`/media`/`/run/media`, by the per-user directory scan below) or are
# never a real volume a user would navigate to from a file manager. This
# mirrors GIO's `g_unix_mount_is_system_internal` path prefix list, so a
# separate `/var` or `/usr` dataset -- common on Ubuntu-on-ZFS, which
# mounts dozens of datasets like `/var/log` and `/usr/local` -- is skipped
# too, not just an exact `/var` or `/usr` mount.
_SKIP_MOUNT_PREFIXES = (
    "/proc", "/sys", "/dev", "/run", "/snap", "/var", "/usr", "/boot", "/media",
)

# Exact mount points GIO's `g_unix_mount_is_system_internal` also treats as
# system-internal. These are single system directories, not trees that get
# separate sub-mounts the way `/var` and `/usr` do (a ZFS/btrfs install
# mounting a subvolume at e.g. `/home` -- the default on Fedora Workstation
# -- shouldn't turn into a "Devices" entry next to "Computer"), so they're
# matched exactly rather than as prefixes.
_SKIP_MOUNT_PATHS = frozenset({
    "/home", "/opt", "/srv", "/tmp", "/efi", "/root",
})

_MOUNT_OCTAL_ESCAPE = re.compile(r"\\([0-7]{3})")


def _unescape_mount_field(raw: str) -> str:
    """`/proc/mounts` escapes space/tab/newline/backslash in a path as a
    3-digit octal `\\NNN` (same convention `/etc/fstab` uses) -- reverse
    that so a mount point with a space in it reads back correctly."""
    return _MOUNT_OCTAL_ESCAPE.sub(lambda m: chr(int(m.group(1), 8)), raw)


def _proc_mounts(mounts_path: Path = Path("/proc/mounts")) -> list[Place]:
    """Real mounted volumes from `/proc/mounts` -- GIO's own
    `g_unix_mounts_get` reads this same file, and there's no GIO Python
    binding available off a plain `pip install quadraui`, so this parses it
    directly instead. Covers a mount point outside the per-user `/media`/
    `/run/media` directories the caller already scans (an external drive a
    different desktop environment or `udisks` mounted somewhere else, an
    NFS/SMB share, ...). `mounts_path` is its own seam so a test can point
    it at a fixture file instead of monkeypatching `Path.read_text`
    globally."""
    try:
        text = mounts_path.read_text(encoding="utf-8")
    except OSError:
        return []
    places: list[Place] = []
    seen: set[str] = set()
    for line in text.splitlines():
        fields = line.split()
        if len(fields) < 3:
            continue
        _device, raw_mount_point, fstype = fields[0], fields[1], fields[2]
        if fstype in _PSEUDO_FSTYPES:
            continue
        mount_point = _unescape_mount_field(raw_mount_point)
        if mount_point == "/" or mount_point in seen:
            continue
        if mount_point in _SKIP_MOUNT_PATHS:
            continue
        if any(mount_point == p or mount_point.startswith(p + "/") for p in _SKIP_MOUNT_PREFIXES):
            continue
        seen.add(mount_point)
        p = Path(mount_point)
        if p.is_dir():
            places.append(Place(p.name or mount_point, p, "database", "▤"))
    return places


def _gtk_bookmarks(home: Path) -> list[Place]:
    """GTK's own shared bookmark list (`~/.config/gtk-3.0/bookmarks`) --
    the file every GTK file chooser and Nautilus's own sidebar both read
    and write: one `file://` URI per line, optionally followed by a space
    and a user-chosen label to show instead of the folder's own name."""
    try:
        text = (home / ".config" / "gtk-3.0" / "bookmarks").read_text(encoding="utf-8")
    except OSError:
        return []
    places: list[Place] = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        uri, _, label = line.partition(" ")
        if not uri.startswith("file://"):
            continue
        folder = Path(unquote(urlparse(uri).path))
        if folder.is_dir():
            places.append(Place(label.strip() or folder.name, folder, "flag", "⚑"))
    return places


def _linux_sections(home: Path) -> list[PlaceSection]:
    """Nautilus's sidebar: the XDG user folders (localized name and all,
    when `xdg-user-dirs-update` has run), then Bookmarks, then the computer
    itself and whatever's mounted for this user."""
    user = home.name
    xdg = _xdg_user_dirs(home)

    def user_dir(key: str, fallback_name: str) -> Path:
        return xdg.get(key, home / fallback_name)

    mounts: list[Place] = [Place("Computer", Path("/"), "root-folder", "▣")]
    seen_mounts = {Path("/")}
    for base in (Path("/media") / user, Path("/run/media") / user):
        try:
            entries = sorted(base.iterdir(), key=lambda p: p.name.lower())
        except OSError:
            continue
        for e in entries:
            if e.is_dir() and e not in seen_mounts:
                mounts.append(Place(e.name, e, "database", "▤"))
                seen_mounts.add(e)
    for place in _proc_mounts():
        if place.path not in seen_mounts:
            mounts.append(place)
            seen_mounts.add(place.path)

    sections = [
        PlaceSection(
            "Places",
            _existing([
                Place("Home", home, "account", "⌂"),
                Place("Desktop", user_dir("DESKTOP", "Desktop"), "layout", "▭"),
                Place("Documents", user_dir("DOCUMENTS", "Documents"), "files", "≡"),
                Place("Downloads", user_dir("DOWNLOAD", "Downloads"), "folder", "↓"),
                Place("Music", user_dir("MUSIC", "Music"), "file-media", "♪"),
                Place("Pictures", user_dir("PICTURES", "Pictures"), "file-media", "▨"),
                Place("Videos", user_dir("VIDEOS", "Videos"), "file-media", "►"),
            ]),
        ),
        PlaceSection("Bookmarks", tuple(_gtk_bookmarks(home))),
        PlaceSection("Devices", _existing(mounts)),
    ]
    return [s for s in sections if s.places]


def default_sections(platform: str | None = None, home: Path | None = None) -> list[PlaceSection]:
    """The sidebar the host OS's own file manager would show -- Finder's on
    macOS, Explorer's on Windows, Nautilus's elsewhere. Decided by the host
    OS, not the backend: the TUI on a Mac shows Finder's places too."""
    platform = platform or sys.platform
    home = home or Path.home()
    if platform == "darwin":
        return _mac_sections(home)
    if platform == "win32":
        return _windows_sections(home)
    return _linux_sections(home)
