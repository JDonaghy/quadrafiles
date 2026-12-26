"""Pure, framework-free display formatting: byte counts, "Kind" labels and
last-modified timestamps the way each host OS's own file manager spells
them, not one lexicographically-flat standard. No `quadraui` import and no
`Node` dependency -- every function here takes primitive values, so it's
unit-testable with no filesystem and no running `FileManager` (see
`tests/test_sort.py`).

Every OS-conditional function takes an optional `platform` -- the same
"accept the host string as a parameter, default to `sys.platform`" shape
`places.default_sections` already uses -- so a test can pin "what Finder/
Explorer/Nautilus would show" without mocking `sys.platform` itself. `None`
(the default everywhere) means "ask `sys.platform`".

`quadrafiles.app` re-exports every public name here; tests and `--reload`
keep importing them from there."""

from __future__ import annotations

import calendar
import mimetypes
import sys
from datetime import date, datetime, timedelta

# --- sizes --------------------------------------------------------------

# SI (decimal, 1000-based) units: macOS's Finder and Linux's Nautilus both
# switched to these years ago (lowercase "k" is the correct SI symbol for
# kilo -- only the byte unit itself is capitalized). Windows Explorer never
# followed; it still reports the older 1024-based ("binary"/JEDEC) KB.
_SI_UNITS = ("B", "kB", "MB", "GB", "TB")
_IEC_UNITS = ("B", "KB", "MB", "GB", "TB")


def human_size(n: int | None, *, platform: str | None = None) -> str:
    """Human-readable byte count; "" for directories (`n is None` -- a
    folder's own `Size` column is `human_folder_size`'s job, not this
    one). 1024-based `KB`/`MB`/... on Windows (Explorer), 1000-based
    `kB`/`MB`/... everywhere else (Finder, Nautilus)."""
    if n is None:
        return ""
    platform = platform or sys.platform
    factor = 1024 if platform == "win32" else 1000
    units = _IEC_UNITS if platform == "win32" else _SI_UNITS
    size = float(n)
    i = 0
    while size >= factor and i < len(units) - 1:
        size /= factor
        i += 1
    return f"{int(size)} {units[i]}" if i == 0 else f"{size:.1f} {units[i]}"


def human_folder_size(item_count: int | None, *, platform: str | None = None) -> str:
    """A folder's own `Size` cell: "" on macOS/Windows (Finder and Explorer
    both leave a folder's Size blank unless the user explicitly asks for a
    calculated total -- a recursive walk this app's lazy, one-level-deep
    model never does just to paint a column), "N items"/"1 item" on Linux
    (Nautilus's own convention) -- but only once `item_count` is actually
    known (`None` while the folder hasn't been expanded yet: the caller
    must not force a load just to fill this cell in, see
    `views.details.grid_leaf`'s own call)."""
    platform = platform or sys.platform
    if platform in ("darwin", "win32") or item_count is None:
        return ""
    return "1 item" if item_count == 1 else f"{item_count} items"


# --- Kind -----------------------------------------------------------------

# A directory's own Kind label. Real Finder and Nautilus both just say
# "Folder"; Explorer's Type column says "File folder" instead.
_FOLDER_KIND = {"win32": "File folder"}
_DEFAULT_FOLDER_KIND = "Folder"

# Per-OS overrides for a handful of extensions real file managers give a
# distinctive name beyond what a MIME-type-derived guess would produce --
# e.g. Finder's Kind for a `.py` file is "Python Source", not the generic
# "Python Text" the MIME fallback below would say. Deliberately small: only
# extensions with a verifiable real-OS label go here, everything else
# (including `.py` itself on a platform with no entry below) falls through
# to the generic MIME-derived guess.
_EXT_KIND_OVERRIDES: dict[str, dict[str, str]] = {
    "darwin": {"py": "Python Source"},
    "win32": {"py": "Python File"},
}

# Office/OpenDocument types whose MIME subtype is a long vendor string
# ("vnd.openxmlformats-officedocument.wordprocessingml.document"), which the
# generic rule below would print as nonsense; Finder says "Microsoft Word
# document" and so on.
_MIME_LABELS = {
    "application/msword": "Word Document",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": "Word Document",
    "application/vnd.ms-excel": "Excel Spreadsheet",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": "Excel Spreadsheet",
    "application/vnd.ms-powerpoint": "PowerPoint Presentation",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": "PowerPoint Presentation",
    "application/vnd.oasis.opendocument.text": "OpenDocument Text",
    "application/vnd.oasis.opendocument.spreadsheet": "OpenDocument Spreadsheet",
    "application/vnd.oasis.opendocument.presentation": "OpenDocument Presentation",
}

# Extension -> MIME for the Office/OpenDocument types above. Windows'
# `mimetypes` reads the registry, where these are only registered if Office or
# LibreOffice is installed -- so look them up here first rather than trust
# `mimetypes` to know them on every host.
_OFFICE_EXT_MIME = {
    "doc": "application/msword",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xls": "application/vnd.ms-excel",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
}

# Extensions Finder/Nautilus name explicitly.
_EXT_LABELS = {"deb": "Debian Package", "rpm": "RPM Package", "dmg": "Disk Image", "iso": "Disk Image", "pkg": "Installer Package"}

_MIME_NOUNS = {
    "text": "Text",
    "image": "Image",
    "audio": "Audio",
    "video": "Video",
    "application": "Document",
    "font": "Font",
}


def human_kind(name: str, is_dir: bool, *, platform: str | None = None) -> str:
    """Finder/Explorer/Nautilus-style "Kind" label for one entry named
    `name`. A directory's own label is OS-specific (`_FOLDER_KIND`); a
    file's is a curated per-OS override for a handful of extensions
    (`_EXT_KIND_OVERRIDES`), else a short label derived from the name's
    MIME type -- `Plain Text` (text/plain), `PNG Image` (image/png),
    `PDF Document` (application/pdf). The subtype carries the format and
    the main type the noun (text to Text, image to Image, application to
    Document, ...); a short subtype (png, pdf, zip, json) is upper-cased
    the way file managers print acronyms. Anything `mimetypes` can't
    place -- no extension, an unknown one -- is honestly just a `File`."""
    platform = platform or sys.platform
    if is_dir:
        return _FOLDER_KIND.get(platform, _DEFAULT_FOLDER_KIND)
    ext = name.lower().rpartition(".")[2] if "." in name else ""
    override = _EXT_KIND_OVERRIDES.get(platform, {}).get(ext)
    if override:
        return override
    if ext in _EXT_LABELS:
        return _EXT_LABELS[ext]
    mime = _OFFICE_EXT_MIME.get(ext) or mimetypes.guess_type(name)[0]
    if mime is None:
        return "File"
    if mime in _MIME_LABELS:
        return _MIME_LABELS[mime]
    main, _, subtype = mime.partition("/")
    if subtype.startswith("vnd."):
        # Vendor types ("vnd.debian.binary-package") have no readable short
        # form; honest and tidy beats "Vnd.Debian.Binary Package Document".
        return "Document" if main == "application" else _MIME_NOUNS.get(main, main.title())
    noun = _MIME_NOUNS.get(main, main.title())
    label = subtype.removeprefix("x-").replace("-", " ").title()
    if len(label) <= 4:  # an acronym-sized subtype prints upper-case
        label = label.upper()
    return f"{label} {noun}".strip() if label else noun


# --- Modified -------------------------------------------------------------
#
# Three widening tiers, widest first: "Today at 3:32 PM"/"Yesterday at
# 3:32 PM" (or a locale-appropriate short date for anything older), then
# just the month and day ("Nov 3"), then just the year ("2024"). `human_mtime`
# picks the widest tier that fits `width_chars` -- so a narrow details-grid
# column degrades to a shorter value instead of the engine's own cell
# ellipsising a mid-value truncation. `width_chars=None` (every caller that
# isn't painting a column this narrowing matters for -- Get Info, the
# preview header, a tooltip) always gets the widest tier.


def _period_12h(dt: datetime) -> str:
    hour = dt.hour % 12 or 12
    period = "AM" if dt.hour < 12 else "PM"
    return f"{hour}:{dt.minute:02d} {period}"


def _wide_tier(dt: datetime, today: date) -> str:
    d = dt.date()
    if d == today:
        return f"Today at {_period_12h(dt)}"
    if d == today - timedelta(days=1):
        return f"Yesterday at {_period_12h(dt)}"
    return dt.strftime("%x")  # locale-appropriate short date, e.g. "11/27/26"


def _medium_tier(dt: datetime) -> str:
    return f"{calendar.month_abbr[dt.month]} {dt.day}"


def human_mtime(
    ts: float | None,
    *,
    now: datetime | None = None,
    width_chars: float | None = None,
) -> str:
    """Human-readable last-modified timestamp, narrowed to fit
    `width_chars` (character cells on the TUI, the backend's native unit
    elsewhere) if given -- see this section's own doc for the three
    tiers. "" if unreadable or out of `datetime`'s representable range --
    a pathological `st_mtime` (`OverflowError`/`OSError`/`ValueError`)
    must not break the whole details table it renders inside, same as
    `fs._safe_mtime` is defensive about a bad `stat()`. `now` is only ever
    overridden by a test that wants a fixed "today"; a real caller always
    takes the default (`datetime.now()`)."""
    if ts is None:
        return ""
    try:
        dt = datetime.fromtimestamp(ts)
    except (OverflowError, OSError, ValueError):
        return ""
    today = (now or datetime.now()).date()
    wide = _wide_tier(dt, today)
    if width_chars is None or len(wide) <= width_chars:
        return wide
    medium = _medium_tier(dt)
    if len(medium) <= width_chars:
        return medium
    return str(dt.year)
