"""#43 unit coverage: the Windows and Linux halves of `default_sections`.

`places.py` is pure and framework-free (no `quadraui`, no running app), so
this drives `_windows_sections`/`_linux_sections` straight -- real drive
letters and `/proc/mounts` lines can't be made to exist on a Linux test
runner, so every OS call each function makes goes through its own
module-level seam (`_windows_drive_letters`, `_win_volume_label`,
`_win_drive_type`, `/proc/mounts` itself) that a test monkeypatches or
writes a fixture file for instead."""

from pathlib import Path

from quadrafiles import places
from quadrafiles.places import (
    PlaceSection,
    _gtk_bookmarks,
    _linux_sections,
    _mac_sections,
    _proc_mounts,
    _windows_sections,
    _xdg_user_dirs,
    default_sections,
)


def _home(tmp_path: Path) -> Path:
    home = tmp_path / "home" / "alex"
    home.mkdir(parents=True)
    return home


def _names(sections: list[PlaceSection]) -> list[str]:
    return [p.label for s in sections for p in s.places]


def _section(sections: list[PlaceSection], title: str) -> PlaceSection | None:
    return next((s for s in sections if s.title == title), None)


# --- Windows ----------------------------------------------------------------


def test_drive_label_uses_the_real_volume_label_not_a_hardcoded_one(tmp_path, monkeypatch):
    home = _home(tmp_path)
    monkeypatch.setattr(places, "_windows_drive_letters", lambda: ["C", "D"])
    monkeypatch.setattr(places, "_win_volume_label", lambda root: {"C:\\": "", "D:\\": "Data"}[root])
    monkeypatch.setattr(places, "_win_drive_type", lambda root: 3)  # DRIVE_FIXED

    this_pc = _section(_windows_sections(home), "This PC")
    assert this_pc is not None
    assert [p.label for p in this_pc.places] == ["Local Disk (C:)", "Data (D:)"]


def test_a_remote_drive_type_lands_in_its_own_network_section(tmp_path, monkeypatch):
    home = _home(tmp_path)
    monkeypatch.setattr(places, "_windows_drive_letters", lambda: ["C", "Z"])
    monkeypatch.setattr(places, "_win_volume_label", lambda root: {"C:\\": "", "Z:\\": "Share"}[root])
    monkeypatch.setattr(places, "_win_drive_type", lambda root: {"C:\\": 3, "Z:\\": places._DRIVE_REMOTE}[root])

    sections = _windows_sections(home)
    this_pc = _section(sections, "This PC")
    network = _section(sections, "Network locations")
    assert [p.label for p in this_pc.places] == ["Local Disk (C:)"]
    assert network is not None
    assert [p.label for p in network.places] == ["Share (Z:)"]


def test_no_remote_drives_means_no_network_section(tmp_path, monkeypatch):
    home = _home(tmp_path)
    monkeypatch.setattr(places, "_windows_drive_letters", lambda: ["C"])
    monkeypatch.setattr(places, "_win_volume_label", lambda root: "")
    monkeypatch.setattr(places, "_win_drive_type", lambda root: 3)

    assert _section(_windows_sections(home), "Network locations") is None


def test_onedrive_section_appears_when_a_synced_folder_exists(tmp_path, monkeypatch):
    home = _home(tmp_path)
    onedrive = home / "OneDrive"
    onedrive.mkdir()
    monkeypatch.setattr(places, "_windows_drive_letters", lambda: [])

    sections = _windows_sections(home)
    onedrive_section = _section(sections, "OneDrive")
    assert onedrive_section is not None
    assert onedrive_section.places[0].path == onedrive


def test_no_onedrive_folder_means_no_onedrive_section(tmp_path, monkeypatch):
    home = _home(tmp_path)
    monkeypatch.setattr(places, "_windows_drive_letters", lambda: [])

    assert _section(_windows_sections(home), "OneDrive") is None


def test_home_is_a_quick_access_place_but_gallery_has_no_place(tmp_path, monkeypatch):
    # "Gallery" is Windows 11's own live aggregated photo view, not a
    # folder -- there is no `Place` for it to be, by design (see
    # `_windows_sections`'s own doc).
    home = _home(tmp_path)
    monkeypatch.setattr(places, "_windows_drive_letters", lambda: [])

    quick_access = _section(_windows_sections(home), "Quick access")
    assert quick_access is not None
    labels = [p.label for p in quick_access.places]
    assert "Home" in labels
    assert "Gallery" not in labels


# --- macOS ----------------------------------------------------------------


def test_home_folder_is_a_locations_place_not_a_favorites_one(tmp_path):
    # Finder parity (#182): the home folder sits under Locations, next to
    # the boot disk and other volumes -- not under Favorites next to
    # Applications/Desktop/Documents/Downloads.
    home = _home(tmp_path)
    sections = _mac_sections(home)

    favorites = _section(sections, "Favorites")
    locations = _section(sections, "Locations")
    assert favorites is not None
    assert home.name not in [p.label for p in favorites.places]

    assert locations is not None
    assert home.name in [p.label for p in locations.places]
    assert next(p for p in locations.places if p.label == home.name).path == home


# --- Linux --------------------------------------------------------------------


def test_xdg_user_dirs_overrides_the_english_default_folder_name(tmp_path, monkeypatch):
    home = _home(tmp_path)
    (home / ".config").mkdir()
    bureau = home / "Bureau"
    bureau.mkdir()
    (home / ".config" / "user-dirs.dirs").write_text(
        'XDG_DESKTOP_DIR="$HOME/Bureau"\nXDG_DOWNLOAD_DIR="$HOME/Downloads"\n'
    )
    dirs = _xdg_user_dirs(home)
    assert dirs["DESKTOP"] == bureau

    monkeypatch.setattr(places, "_proc_mounts", lambda: [])
    places_section = _section(_linux_sections(home), "Places")
    assert places_section is not None
    desktop = next(p for p in places_section.places if p.label == "Desktop")
    assert desktop.path == bureau


def test_missing_user_dirs_file_falls_back_to_the_english_default(tmp_path):
    home = _home(tmp_path)
    assert _xdg_user_dirs(home) == {}


def test_xdg_user_dirs_ignores_commented_out_and_header_lines(tmp_path):
    home = _home(tmp_path)
    (home / ".config").mkdir()
    (home / ".config" / "user-dirs.dirs").write_text(
        "\n".join([
            '# Format is XDG_xxx_DIR="$HOME/yyy", where yyy is a path',
            '# XDG_DESKTOP_DIR="$HOME/Old"',
            'XDG_DOWNLOAD_DIR="$HOME/Downloads"',
        ])
    )
    dirs = _xdg_user_dirs(home)
    assert "DESKTOP" not in dirs
    assert "xxx" not in dirs
    assert dirs["DOWNLOAD"] == home / "Downloads"


def test_xdg_user_dirs_drops_a_folder_disabled_back_to_home(tmp_path):
    home = _home(tmp_path)
    (home / ".config").mkdir()
    (home / ".config" / "user-dirs.dirs").write_text('XDG_DESKTOP_DIR="$HOME/"\n')
    assert "DESKTOP" not in _xdg_user_dirs(home)


def test_gtk_bookmarks_are_read_and_labeled(tmp_path):
    home = _home(tmp_path)
    (home / ".config" / "gtk-3.0").mkdir(parents=True)
    pinned = home / "Projects"
    pinned.mkdir()
    missing = home / "gone"
    (home / ".config" / "gtk-3.0" / "bookmarks").write_text(
        f"{pinned.as_uri()} My Projects\n{missing.as_uri()}\n",
        encoding="utf-8",
    )
    bookmarks = _gtk_bookmarks(home)
    assert [p.label for p in bookmarks] == ["My Projects"]
    assert bookmarks[0].path == pinned


def test_no_bookmarks_file_means_no_bookmarks_section(tmp_path, monkeypatch):
    home = _home(tmp_path)
    monkeypatch.setattr(places, "_proc_mounts", lambda: [])
    assert _section(_linux_sections(home), "Bookmarks") is None


def test_proc_mounts_skips_pseudo_filesystems_and_system_prefixes(tmp_path):
    real = tmp_path / "mnt" / "usb"
    real.mkdir(parents=True)
    fake_proc_mounts = tmp_path / "proc_mounts"
    fake_proc_mounts.write_text("\n".join([
        "proc /proc proc rw 0 0",
        "tmpfs /run tmpfs rw 0 0",
        f"/dev/sdb1 {real} vfat rw 0 0",
        "/dev/sda1 / ext4 rw 0 0",
    ]))

    mounts = _proc_mounts(fake_proc_mounts)
    assert [p.path for p in mounts] == [real]


def test_proc_mounts_skips_home_btrfs_subvolume(tmp_path):
    # Fedora Workstation's default layout: btrfs mounts `/home` as its own
    # subvolume. That shouldn't surface as a "Devices" entry next to
    # "Computer" the way GIO's own sidebar-feeding filter agrees.
    fake_proc_mounts = tmp_path / "proc_mounts"
    fake_proc_mounts.write_text("\n".join([
        "/dev/sda1 / btrfs rw 0 0",
        "/dev/sda1 /home btrfs rw 0 0",
        "/dev/sda1 /var btrfs rw 0 0",
        "/dev/sda1 /var/log btrfs rw 0 0",
        "/dev/sda1 /usr/local btrfs rw 0 0",
        "tank/opt /opt zfs rw 0 0",
        "tank/srv /srv zfs rw 0 0",
        "tank/tmp /tmp zfs rw 0 0",
    ]))

    mounts = _proc_mounts(fake_proc_mounts)
    assert mounts == []


def test_default_sections_dispatches_linux_on_a_non_mac_non_windows_platform(tmp_path, monkeypatch):
    home = _home(tmp_path)
    monkeypatch.setattr(places, "_proc_mounts", lambda: [])
    sections = default_sections(platform="linux", home=home)
    assert _section(sections, "Places") is not None
    assert _section(sections, "Quick access") is None
