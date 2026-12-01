"""#71 black-box + unit coverage: natural (digit-aware) Name sort, Finder-
style relative Modified dates that narrow instead of truncating, per-OS
size units/Kind wording, and no trailing "/" on a folder row.

`fmt.py` and `fs._natural_key`/`_sort_key` are pure and framework-free, so
most of this is plain unit tests on them -- no `FileManager`, no running
app. The headless `FileManager` tests at the bottom are the acceptance
bar's own black-box checks: a real folder of 20 files, a real freshly-
touched file, a real narrow preview-open window."""

import os
import time
from datetime import datetime, timedelta
from pathlib import Path

from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event
from quadrafiles.fmt import human_folder_size, human_kind, human_mtime, human_size
from quadrafiles.fs import Node, _natural_key, _sort_key

# --- fs._natural_key / _sort_key -------------------------------------------


def test_digit_runs_compare_as_numbers_not_characters():
    names = ["file_10", "file_2", "file_1", "file_20"]
    assert sorted(names, key=_natural_key) == ["file_1", "file_2", "file_10", "file_20"]


def test_natural_key_is_case_insensitive():
    assert sorted(["Bravo", "alpha", "Charlie"], key=_natural_key) == ["alpha", "Bravo", "Charlie"]


def test_natural_key_handles_no_digits_and_all_digits_and_mixed():
    # No `TypeError` from comparing a `str` chunk against an `int` one --
    # see `_natural_key`'s own doc on why same-index chunks never mismatch.
    names = ["readme", "10", "file2b", "2files", "a"]
    assert sorted(names, key=_natural_key) == sorted(names, key=_natural_key)  # doesn't raise
    assert sorted(["img2", "img10", "img1"], key=_natural_key) == ["img1", "img2", "img10"]


def _node(name: str, is_dir: bool = False) -> Node:
    return Node(name=name, path=Path(f"/tmp/{name}"), is_dir=is_dir)


def test_sort_key_still_puts_directories_before_files():
    nodes = [_node("file_2.txt"), _node("beta", is_dir=True), _node("alpha", is_dir=True)]
    ordered = sorted(nodes, key=_sort_key)
    assert [n.name for n in ordered] == ["alpha", "beta", "file_2.txt"]


# --- fmt.human_size ---------------------------------------------------------


def test_human_size_is_si_kb_on_mac_and_linux():
    assert human_size(1500, platform="darwin") == "1.5 kB"
    assert human_size(1500, platform="linux") == "1.5 kB"


def test_human_size_is_1024_based_kb_on_windows():
    assert human_size(1536, platform="win32") == "1.5 KB"
    # 1000 B is under the 1024 B threshold Windows uses, so it stays bytes
    # here -- on macOS/Linux's 1000-based SI units, the same 1000 B would
    # already have rolled over to "1.0 kB".
    assert human_size(1000, platform="win32") == "1000 B"
    assert human_size(1000, platform="darwin") == "1.0 kB"


def test_human_size_is_blank_for_none():
    assert human_size(None) == ""


# --- fmt.human_folder_size ---------------------------------------------------


def test_human_folder_size_shows_item_count_only_on_linux():
    assert human_folder_size(3, platform="linux") == "3 items"
    assert human_folder_size(1, platform="linux") == "1 item"
    assert human_folder_size(3, platform="darwin") == ""
    assert human_folder_size(3, platform="win32") == ""


def test_human_folder_size_is_blank_until_the_count_is_known():
    assert human_folder_size(None, platform="linux") == ""


# --- fmt.human_kind ----------------------------------------------------------


def test_human_kind_folder_wording_is_per_os():
    assert human_kind("anything", True, platform="darwin") == "Folder"
    assert human_kind("anything", True, platform="linux") == "Folder"
    assert human_kind("anything", True, platform="win32") == "File folder"


def test_human_kind_has_a_finder_specific_override_for_python_source():
    assert human_kind("script.py", False, platform="darwin") == "Python Source"
    assert human_kind("script.py", False, platform="win32") == "Python File"


def test_human_kind_falls_back_to_a_mime_derived_guess():
    assert human_kind("photo.png", False, platform="linux") == "PNG Image"
    assert human_kind("notes.txt", False, platform="linux") == "Plain Text"
    assert human_kind("mystery.zzz", False, platform="linux") == "File"


# --- fmt.human_mtime ---------------------------------------------------------

_NOON = datetime(2026, 11, 27, 12, 0)


def test_human_mtime_today_and_yesterday():
    today_ts = _NOON.timestamp()
    yesterday_ts = (_NOON - timedelta(days=1)).timestamp()
    assert human_mtime(today_ts, now=_NOON) == "Today at 12:00 PM"
    assert human_mtime(yesterday_ts, now=_NOON) == "Yesterday at 12:00 PM"


def test_human_mtime_older_than_yesterday_is_a_short_date():
    older_ts = (_NOON - timedelta(days=10)).timestamp()
    text = human_mtime(older_ts, now=_NOON)
    assert text not in ("Today at 12:00 PM", "Yesterday at 12:00 PM")
    assert "…" not in text


def test_human_mtime_narrows_when_the_column_is_too_narrow_for_the_wide_tier():
    today_ts = _NOON.timestamp()
    wide = human_mtime(today_ts, now=_NOON)
    assert wide == "Today at 12:00 PM"
    # Too narrow for the wide tier, wide enough for "Nov 27".
    narrowed = human_mtime(today_ts, now=_NOON, width_chars=8)
    assert narrowed == "Nov 27"
    assert len(narrowed) <= 8
    # Too narrow even for "Nov 27" -- falls back to just the year.
    narrowest = human_mtime(today_ts, now=_NOON, width_chars=3)
    assert narrowest == "2026"


def test_human_mtime_is_blank_for_none_and_unreadable_timestamps():
    assert human_mtime(None) == ""
    assert human_mtime(float("inf")) == ""


# --- headless acceptance --------------------------------------------------


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def test_file_2_sorts_right_after_file_1_not_after_file_19(tmp_path, h):
    root = tmp_path / "root"
    root.mkdir()
    for i in range(1, 21):
        (root / f"file_{i}.txt").write_text(str(i))
    fm = FileManager(root, width=140, height=30)
    ui = h(fm)
    _open_root_tab(fm)

    texts = ui.find(role="data_table").row_texts
    index_1 = next(i for i, t in enumerate(texts) if "file_1.txt" in t)
    index_2 = next(i for i, t in enumerate(texts) if "file_2.txt" in t)
    assert index_2 == index_1 + 1, f"file_2 isn't right after file_1:\n{texts}"


def test_a_freshly_touched_file_shows_today(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    fresh = root / "fresh.txt"
    fresh.write_text("hi")
    now = time.time()
    os.utime(fresh, (now, now))
    fm = FileManager(root, width=140, height=20)
    _open_root_tab(fm)

    assert "Today" in fm.app.screen(), f"no 'Today' on screen:\n{fm.app.screen()}"


def test_no_modified_cell_truncates_with_the_preview_open_at_100_columns(tmp_path):
    root = tmp_path / "root"
    root.mkdir()
    for i in range(1, 6):
        (root / f"file_{i}.txt").write_text(str(i))
    (root / "a_folder").mkdir()
    fm = FileManager(root, width=100, height=30)
    _open_root_tab(fm)
    fm.preview_visible = True
    fm.app.step()

    screen = fm.app.screen()
    table_region = [
        line
        for line in screen.splitlines()
        if "│" in line and ("Folder" in line or ".txt" in line or "Modified" in line)
    ]
    assert table_region, f"couldn't find the grid's own rows:\n{screen}"
    for line in table_region:
        assert "…" not in line, f"a Modified cell truncated with '…':\n{screen}"


def test_no_folder_name_ends_in_a_slash(tmp_path, h):
    root = tmp_path / "root"
    root.mkdir()
    (root / "a_folder").mkdir()
    fm = FileManager(root, width=120, height=20)
    ui = h(fm)
    _open_root_tab(fm)

    row = ui.find(role="data_table").row("a_folder")
    assert "a_folder/" not in row.text
    assert "a_folder/" not in ui.screen()
