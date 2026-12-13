"""#205 (slice 1 of #98): pure, framework-free coverage for the data model a
dynamic-columns UI needs -- none of it wired into `app.py`/`views.details`
yet (that's #206/#207's own scope). Two halves, mirroring `test_fs_watch.py`/
`test_settings.py`'s own split between the two modules:

- `fs.py`: the per-entry metadata the new column types read -- `Node.ctime`/
  `.permissions` (populated by `load_children`/`_copy_entry_to`, like
  `mtime` already is) and `date_added` (a standalone, lazily-called
  function, deliberately *not* a `Node` field -- see its own doc for why).
- `settings.py`: the persisted global column order/hidden-set
  (`Settings.column_order`/`.hidden_columns`) and the optional per-folder
  override (`FolderView.column_order`/`.hidden_columns`), plus the
  `resolved_column_order`/`resolved_hidden_columns` fallback that picks
  between them.
"""

from __future__ import annotations

import stat as stat_module
import sys
from pathlib import Path

import pytest

from quadrafiles.fs import Node, _copy_entry_to, build_root, date_added, load_children
from quadrafiles.settings import (
    COLUMN_IDS,
    DEFAULT_COLUMN_ORDER,
    DEFAULT_HIDDEN_COLUMNS,
    FolderView,
    Settings,
    load_settings,
    resolved_column_order,
    resolved_hidden_columns,
    save_settings,
)

# --- fs.py: per-entry metadata -----------------------------------------


def test_load_children_sets_ctime_and_permissions_on_every_entry(sample_tree: Path):
    root = build_root(sample_tree)
    by_name = {c.name: c for c in root.children}

    for name in ("alpha", "beta", "readme.txt"):
        node = by_name[name]
        assert node.ctime is not None
        assert node.permissions is not None


def test_permissions_string_matches_stat_filemode(sample_tree: Path):
    root = build_root(sample_tree)
    readme = next(c for c in root.children if c.name == "readme.txt")

    assert readme.permissions == stat_module.filemode((sample_tree / "readme.txt").stat().st_mode)


def test_permissions_string_distinguishes_a_directory_from_a_file(sample_tree: Path):
    root = build_root(sample_tree)
    by_name = {c.name: c for c in root.children}

    assert by_name["alpha"].permissions.startswith("d")
    assert by_name["readme.txt"].permissions.startswith("-")


def test_ctime_and_permissions_survive_an_unreadable_entry(sample_tree: Path, monkeypatch):
    """Same "degrade instead of raising" contract `_safe_size`/`_safe_mtime`
    already have: an entry that vanishes mid-scan (simulated here by making
    every `stat()` call fail) just leaves the new fields `None`, same as
    the two existing ones already do -- the whole listing doesn't fail."""
    import quadrafiles.fs as fs

    real_stat = Path.stat

    def flaky_stat(self, *args, **kwargs):
        if self.name == "readme.txt":
            raise OSError("gone")
        return real_stat(self, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", flaky_stat)
    node = fs.Node(name="readme.txt", path=sample_tree / "readme.txt", is_dir=False)
    assert fs._safe_ctime(node.path) is None
    assert fs._safe_permissions(node.path) is None


def test_copy_entry_to_also_sets_ctime_and_permissions(sample_tree: Path, tmp_path: Path):
    root = build_root(sample_tree)
    source = next(c for c in root.children if c.name == "readme.txt")
    dest = tmp_path / "copy.txt"

    copied = _copy_entry_to(source, dest, parent=None)

    assert copied.ctime is not None
    assert copied.permissions is not None


def test_date_added_is_none_off_darwin(sample_tree: Path, monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert date_added(sample_tree / "readme.txt") is None


def test_date_added_is_none_when_mdls_is_missing(sample_tree: Path, monkeypatch):
    """Best-effort: on a real Mac with no `/usr/bin/mdls` (unusual, but not
    impossible -- a minimal install, a sandboxed CI runner), this degrades
    to "nothing to show" instead of raising."""
    monkeypatch.setattr(sys, "platform", "darwin")
    assert date_added(sample_tree / "readme.txt") is None


def test_date_added_parses_mdls_raw_output_on_darwin(sample_tree: Path, monkeypatch):
    import subprocess

    import quadrafiles.fs as fs

    class _FakeResult:
        returncode = 0
        stdout = "2024-01-02 03:04:05 +0000"

    def fake_run(argv, **kwargs):
        assert argv[0] == fs._MDLS_BIN
        assert argv[-1] == str(sample_tree / "readme.txt")
        return _FakeResult()

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", fake_run)

    added = date_added(sample_tree / "readme.txt")
    assert added is not None
    assert added > 0


def test_date_added_is_none_for_mdls_null(sample_tree: Path, monkeypatch):
    import subprocess

    class _FakeResult:
        returncode = 0
        stdout = "(null)"

    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: _FakeResult())

    assert date_added(sample_tree / "readme.txt") is None


# --- settings.py: persisted column order/visibility --------------------


def test_default_settings_order_and_hidden_set_cover_every_known_column_id():
    settings = Settings()
    assert settings.column_order == DEFAULT_COLUMN_ORDER
    assert settings.hidden_columns == DEFAULT_HIDDEN_COLUMNS
    assert set(settings.column_order) == set(COLUMN_IDS)
    assert settings.hidden_columns <= set(COLUMN_IDS)
    # Name is never one of these -- it's fixed, not a toggle/reorder target.
    assert "name" not in settings.column_order
    assert "name" not in settings.hidden_columns


def test_folder_view_defaults_to_no_column_override():
    view = FolderView()
    assert view.column_order is None
    assert view.hidden_columns is None


def test_resolved_column_order_falls_back_to_global_with_no_folder_override():
    settings = Settings(column_order=("kind", "size"))
    assert resolved_column_order(settings, "/anywhere") == ("kind", "size")


def test_resolved_column_order_prefers_a_folder_override():
    settings = Settings(
        column_order=("kind", "size"),
        folders={"/a": FolderView(column_order=("permissions", "created"))},
    )
    assert resolved_column_order(settings, "/a") == ("permissions", "created")
    assert resolved_column_order(settings, "/b") == ("kind", "size")


def test_resolved_hidden_columns_falls_back_to_global_with_no_folder_override():
    settings = Settings(hidden_columns=frozenset({"tags"}))
    assert resolved_hidden_columns(settings, "/anywhere") == frozenset({"tags"})


def test_resolved_hidden_columns_prefers_a_folder_override_even_when_empty():
    """An empty override (every column shown) must still win over the
    global hidden set -- `None` is the only "no override" sentinel, not an
    empty collection (see `FolderView.hidden_columns`'s own doc)."""
    settings = Settings(
        hidden_columns=frozenset({"tags", "kind"}),
        folders={"/a": FolderView(hidden_columns=frozenset())},
    )
    assert resolved_hidden_columns(settings, "/a") == frozenset()


def test_save_then_load_roundtrips_global_and_per_folder_column_settings(tmp_path: Path):
    path = tmp_path / "settings.json"
    original = Settings(
        column_order=("kind", "size", "modified"),
        hidden_columns=frozenset({"tags", "permissions"}),
        folders={
            "/a": FolderView(column_order=("created", "date_added"), hidden_columns=frozenset({"kind"})),
            "/b": FolderView(),  # no override at all -- both stay `None`
        },
    )

    save_settings(original, path)
    loaded, error = load_settings(path)

    assert error is None
    assert loaded == original
    assert loaded.folders["/b"].column_order is None
    assert loaded.folders["/b"].hidden_columns is None


def test_load_settings_defaults_column_fields_for_a_file_predating_them(tmp_path: Path):
    """A settings.json written before #205 existed has no `column_order`/
    `hidden_columns` keys at all -- loading it must fall back to today's
    defaults, not raise or silently drop every column."""
    path = tmp_path / "settings.json"
    path.write_text('{"tabs": ["/x"], "show_hidden": true}', encoding="utf-8")

    settings, error = load_settings(path)

    assert error is None
    assert settings.column_order == DEFAULT_COLUMN_ORDER
    assert settings.hidden_columns == DEFAULT_HIDDEN_COLUMNS


def test_load_settings_ignores_non_string_entries_in_column_lists(tmp_path: Path):
    path = tmp_path / "settings.json"
    path.write_text(
        '{"column_order": ["kind", 1, "size"], "hidden_columns": ["tags", null, 2]}',
        encoding="utf-8",
    )

    settings, error = load_settings(path)

    assert error is None
    assert settings.column_order == ("kind", "size")
    assert settings.hidden_columns == frozenset({"tags"})
