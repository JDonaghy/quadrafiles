"""Coverage for #83: `settings.py` is pure and framework-free, like
`favorites.py` -- driven straight for the load/save/corrupt-file logic --
then the running app (`FileManager`, headless) for the actual restore: open
tabs, a folder's own remembered sort, and the corrupt-file status message."""

import sys
import time

from quadrafiles import FileManager
from quadrafiles.app import SEARCH_WAKE, TRAY_MENU_QUIT_ID, PlaceSection, VirtualPlace
from quadrafiles.settings import (
    FolderView,
    Settings,
    _config_dir,
    load_settings,
    save_settings,
    settings_path,
)

from conftest import click, find_row, sample_sections

# --- settings.py: pure unit coverage ----------------------------------------


def test_config_dir_follows_each_platform_own_convention(tmp_path):
    assert _config_dir("darwin", tmp_path) == tmp_path / "Library" / "Application Support" / "quadrafiles"
    assert _config_dir("win32", tmp_path) == tmp_path / "AppData" / "Roaming" / "quadrafiles"
    assert _config_dir("linux", tmp_path) == tmp_path / ".config" / "quadrafiles"


def test_settings_path_is_this_platform_own_config_dir_plus_the_filename(tmp_path):
    assert settings_path(sys.platform, tmp_path) == _config_dir(sys.platform, tmp_path) / "settings.json"


def test_load_settings_is_defaults_for_a_missing_file(tmp_path):
    settings, error = load_settings(tmp_path / "settings.json")
    assert settings == Settings()
    assert error is None


def test_save_then_load_roundtrips_everything(tmp_path):
    path = tmp_path / "config" / "settings.json"  # parent doesn't exist yet
    original = Settings(
        tabs=["/a", "/b"],
        active_tab=1,
        folders={"/a": FolderView(sort_col=1, sort_reverse=True, view_mode="icons")},
        ratio=0.3,
        preview_ratio=0.5,
        preview_visible=True,
        sidebar_visible=False,
        show_hidden=True,
        show_extensions=False,
    )

    save_settings(original, path)
    loaded, error = load_settings(path)

    assert loaded == original
    assert error is None


def test_load_settings_reports_a_corrupt_file_and_falls_back_to_defaults(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("{not json", encoding="utf-8")

    settings, error = load_settings(path)

    assert settings == Settings()
    assert error is not None
    assert str(path) in error


def test_load_settings_reports_a_non_object_json_file_as_corrupt(tmp_path):
    path = tmp_path / "settings.json"
    path.write_text("[1, 2, 3]", encoding="utf-8")

    settings, error = load_settings(path)

    assert settings == Settings()
    assert error is not None


def test_save_settings_writes_atomically_leaving_no_temp_file_behind(tmp_path):
    path = tmp_path / "settings.json"
    save_settings(Settings(ratio=0.4), path)

    assert path.exists()
    assert list(path.parent.glob(".settings-*.tmp")) == []


# --- the running app: open-tabs/sort restore, corrupt-file status ----------


def test_sort_and_a_second_tab_survive_a_quit_and_restart(sample_tree, tmp_path):
    settings_file = tmp_path / "settings.json"
    sections = sample_sections(sample_tree)
    alpha = sample_tree / "alpha"

    fm = FileManager(alpha, sections=sections, settings_path=settings_file)
    fm._on_header_clicked(1)  # Size column
    fm._new_tab(fm.cursor)  # a second tab on the same folder
    assert len(fm.open) == 2
    fm._request_quit()  # flushes #83's settings right away

    restarted = FileManager(sections=sections, settings_path=settings_file)

    assert [str(n.path) for n in restarted.open] == [str(alpha), str(alpha)]
    assert restarted.sort_col == 1


def test_a_change_inside_the_debounce_window_survives_a_tray_quit(sample_tree, tmp_path):
    """A sort change made right after another write is held back by
    `_mark_settings_dirty`'s debounce; quitting through the tray's own Quit
    item (not Ctrl-Q) must still write it before the app exits."""
    settings_file = tmp_path / "settings.json"
    sections = sample_sections(sample_tree)

    fm = FileManager(sample_tree, sections=sections, settings_path=settings_file)
    fm._settings_last_save = time.monotonic()  # a write just happened
    fm._on_header_clicked(1)  # Size column -- inside the debounce window
    assert load_settings(settings_file)[0].folders.get(str(sample_tree), FolderView()).sort_col != 1

    fm.step({"ContextMenuItemActivated": TRAY_MENU_QUIT_ID})

    assert fm._quit_requested is True
    restarted = FileManager(sections=sections, settings_path=settings_file)
    assert restarted.sort_col == 1


def test_a_change_inside_the_debounce_window_survives_closing_the_native_window(sample_tree, monkeypatch):
    """The OS close button just returns from `run_native` -- no
    `_request_quit` -- so `cli.main` itself must write the change the
    debounce held back."""
    from quadrafiles import cli
    import quadraui

    built: list[FileManager] = []

    class Recording(FileManager):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            built.append(self)

    def _close_window(self, *args, **kwargs):
        fm = built[0]
        fm._settings_last_save = time.monotonic()  # a write just happened
        fm._on_header_clicked(1)  # Size column -- inside the debounce window

    monkeypatch.setattr(cli, "FileManager", Recording)
    monkeypatch.setattr(cli, "_NATIVE_BACKEND", "gtk")
    monkeypatch.setattr(quadraui.QuiApp, "run_native", _close_window)

    assert cli.main([str(sample_tree), "--native"]) == 0

    built[0].disable_fs_watch()
    settings_file = built[0]._settings_path
    assert load_settings(settings_file)[0].folders[str(sample_tree)].sort_col == 1


def test_a_corrupt_settings_file_starts_with_defaults_and_shows_a_status_message(sample_tree, tmp_path):
    settings_file = tmp_path / "settings.json"
    settings_file.write_text("not json at all", encoding="utf-8")

    fm = FileManager(sample_tree, sections=sample_sections(sample_tree), settings_path=settings_file)

    assert "corrupt" in fm.message.lower()
    assert fm.show_hidden is False
    assert fm.model.ratio == 0.2  # the stored default (`fm.ratio` is floored by MIN_SIDEBAR_CELLS)


def test_revisiting_an_already_saved_folder_does_not_force_sort_user_set(sample_tree, tmp_path):
    """#164 regression: arriving at a folder that already has a saved
    `FolderView` (every real folder gets one, `_sync_settings_snapshot`'s
    own doc) must not flip `sort_user_set` on just because an entry exists
    -- that would make a Recents/tag listing opened right after stop
    preserving its own run order and sort by Name instead."""
    settings_file = tmp_path / "settings.json"
    sections = sample_sections(sample_tree)
    alpha = sample_tree / "alpha"
    beta = sample_tree / "beta"

    fm = FileManager(alpha, sections=sections, settings_path=settings_file)
    assert fm.sort_user_set is False
    fm._navigate(fm._node_for(beta))  # visit a second folder (saves one for alpha)
    fm._go_back()  # back to alpha: restores alpha's own (unsorted) saved entry

    assert fm.sort_user_set is False


def test_revisiting_a_folder_keeps_recents_order_after_the_saved_view_restores(sample_tree, tmp_path):
    """Same scenario as above, but through an actual Recents listing
    (`search._virtual_preserves_order`) rather than reading the flag
    directly."""
    settings_file = tmp_path / "settings.json"
    alpha = sample_tree / "alpha"
    beta = sample_tree / "beta"
    recents_place = VirtualPlace("Recents", "recents", "history", "↻")
    sections = [*sample_sections(sample_tree), PlaceSection("Favorites2", (recents_place,))]
    paths = [str(sample_tree / "readme.txt"), str(alpha / "notes.txt")]

    fm = FileManager(
        alpha,
        sections=sections,
        settings_path=settings_file,
        recents_query=lambda: paths,
    )
    fm._navigate(fm._node_for(beta))  # visit a second folder (saves one for alpha)
    fm._go_back()  # back to alpha: restores alpha's own saved entry

    click(fm, *find_row(fm, "Recents"))
    virtual = fm.cursor.virtual
    assert virtual is not None
    deadline = time.time() + 5
    while not virtual.done:
        assert time.time() < deadline, "virtual-listing worker never finished"
        time.sleep(0.01)
    fm.app.qui.waker().post(SEARCH_WAKE)
    fm.app.step()

    results = [c.name for c in fm._visible_children(fm.cursor)]
    assert results == ["readme.txt", "notes.txt"]  # run order, not alphabetical


def test_load_settings_ignores_a_file_with_wrong_shaped_folders(tmp_path):
    """`folders` surviving as valid JSON but the wrong type -- a list, a
    bare string, or a value that isn't a dict for one entry -- must be
    ignored like any other corrupt file, not raise and crash startup."""
    for bad in ('{"folders": [1]}', '{"folders": "x"}', '{"folders": {"/a": 1}}'):
        path = tmp_path / "settings.json"
        path.write_text(bad, encoding="utf-8")

        settings, error = load_settings(path)

        assert settings == Settings()
        assert error is None


def test_view_mode_and_ratios_survive_a_restart(sample_tree, tmp_path):
    settings_file = tmp_path / "settings.json"
    sections = sample_sections(sample_tree)

    fm = FileManager(sample_tree, sections=sections, settings_path=settings_file)
    fm._set_view_mode("icons")
    fm.ratio = 0.35
    fm.preview_visible = True
    fm._toggle_show_hidden()
    fm._request_quit()

    restarted = FileManager(sections=sections, settings_path=settings_file)

    assert restarted.view_mode == "icons"
    assert restarted.ratio == 0.35
    assert restarted.preview_visible is True
    assert restarted.show_hidden is True


def test_toolbar_and_inspector_choices_survive_a_restart(sample_tree, tmp_path):
    settings_file = tmp_path / "settings.json"
    sections = sample_sections(sample_tree)

    fm = FileManager(sample_tree, sections=sections, settings_path=settings_file)
    assert (fm.show_path_bar, fm.gallery_inspector_visible, fm.address_style) == (False, True, "finder")
    fm.show_path_bar = True
    fm.gallery_inspector_visible = False
    fm.address_style = "crumbs"
    fm._request_quit()

    restarted = FileManager(sections=sections, settings_path=settings_file)

    assert restarted.show_path_bar is True
    assert restarted.gallery_inspector_visible is False
    assert restarted.address_style == "crumbs"


def test_an_unknown_address_style_falls_back_to_the_finder_toolbar(sample_tree, tmp_path):
    import json

    settings_file = tmp_path / "settings.json"
    settings_file.write_text(json.dumps({"address_style": "ribbon"}))

    fm = FileManager(sample_tree, settings_path=settings_file)

    assert fm.address_style == "finder"
