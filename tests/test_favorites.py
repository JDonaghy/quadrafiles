"""Coverage for #163's pinned sidebar favorites: `favorites.py` is pure and
framework-free, like `places.py` -- driven straight for the persistence/merge
logic -- then the running app (`FileManager`, headless TUI backend) for the
two context menus: a folder's own "Add to Sidebar" (toggling to "Remove from
Sidebar" once pinned) and a pinned sidebar row's own "Remove from Sidebar"."""

import json
from pathlib import Path

import pytest

from conftest import pointer, sample_sections
from quadrafiles import FileManager
from quadrafiles.app import ENTER_KEY, _key_event
from quadrafiles.favorites import (
    add_favorite,
    is_favorite,
    load_favorites,
    merge_favorites,
    remove_favorite,
)
from quadrafiles.places import Place, PlaceSection

ESCAPE_KEY = {"Named": "Escape"}

# --- favorites.py: pure unit coverage ---------------------------------------


def test_load_favorites_is_empty_for_a_missing_file(tmp_path):
    assert load_favorites(tmp_path / "favorites.json") == []


def test_add_then_load_roundtrips_a_pinned_folder(tmp_path):
    favorites_json = tmp_path / "config" / "favorites.json"  # parent doesn't exist yet
    pinned = tmp_path / "Projects"
    pinned.mkdir()

    add_favorite(pinned, favorites_json)

    assert load_favorites(favorites_json) == [pinned]


def test_adding_the_same_folder_twice_does_not_duplicate_it(tmp_path):
    favorites_json = tmp_path / "favorites.json"
    pinned = tmp_path / "Projects"
    pinned.mkdir()

    add_favorite(pinned, favorites_json)
    add_favorite(pinned, favorites_json)

    assert load_favorites(favorites_json) == [pinned]


def test_remove_favorite_unpins_it(tmp_path):
    favorites_json = tmp_path / "favorites.json"
    pinned = tmp_path / "Projects"
    pinned.mkdir()
    add_favorite(pinned, favorites_json)

    remove_favorite(pinned, favorites_json)

    assert load_favorites(favorites_json) == []


def test_removing_an_unpinned_folder_is_a_no_op(tmp_path):
    favorites_json = tmp_path / "favorites.json"
    pinned = tmp_path / "Projects"
    pinned.mkdir()

    assert remove_favorite(pinned, favorites_json) == []
    assert not favorites_json.exists(), "nothing was ever pinned, so nothing should be written"


def test_a_deleted_pinned_folder_is_dropped_on_load(tmp_path):
    favorites_json = tmp_path / "favorites.json"
    gone = tmp_path / "gone"
    gone.mkdir()
    add_favorite(gone, favorites_json)
    gone.rmdir()

    assert load_favorites(favorites_json) == []


def test_malformed_json_reads_back_as_no_favorites(tmp_path):
    favorites_json = tmp_path / "favorites.json"
    favorites_json.write_text("not json")

    assert load_favorites(favorites_json) == []


def test_merge_favorites_appends_to_the_first_section_only(tmp_path):
    root = tmp_path / "home"
    root.mkdir()
    pinned = tmp_path / "Projects"
    pinned.mkdir()
    sections = [
        PlaceSection("Favorites", (Place("Root", root, "folder"),)),
        PlaceSection("Locations", ()),
    ]

    merged = merge_favorites(sections, [pinned])

    assert [p.label for p in merged[0].places] == ["Root", "Projects"]
    assert merged[1].title == "Locations"


def test_merge_favorites_skips_a_folder_already_shown_there(tmp_path):
    root = tmp_path / "home"
    root.mkdir()
    sections = [PlaceSection("Favorites", (Place("Root", root, "folder"),))]

    merged = merge_favorites(sections, [root])

    assert [p.label for p in merged[0].places] == ["Root"]


def test_merge_favorites_is_a_no_op_with_nothing_pinned(tmp_path):
    root = tmp_path / "home"
    root.mkdir()
    sections = [PlaceSection("Favorites", (Place("Root", root, "folder"),))]

    assert merge_favorites(sections, []) == sections


def test_is_favorite(tmp_path):
    pinned = tmp_path / "Projects"
    assert is_favorite(pinned, [pinned]) is True
    assert is_favorite(pinned, []) is False


# --- FileManager: the two context menus --------------------------------------


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


def _sidebar_text(fm: FileManager) -> str:
    """The sidebar column of the painted screen -- it's the leftmost pane,
    same 24-column slice `tests/test_sidebar.py`'s own helper uses at this
    same `width=120` the fixture below pins."""
    return "\n".join(line[:24] for line in fm.app.screen().splitlines())


def _right_click_sidebar(ui, fm: FileManager, label: str) -> None:
    """A real right-click on sidebar row `label`, confined to the sidebar's
    own column -- `label` may also be painted in the details grid once it's
    pinned there too, so this can't just reuse `conftest.pointer`'s
    `locate_all`, which would find that occurrence first."""
    for y, line in enumerate(fm.app.screen().splitlines()):
        x = line.find(label)
        if 0 <= x < 24:
            position = {"x": float(x + 1), "y": float(y)}
            modifiers = {"shift": False, "ctrl": False, "alt": False, "cmd": False}
            ui.dispatch({"MouseDown": {"position": position, "button": "Right", "modifiers": modifiers}})
            ui.dispatch({"MouseUp": {"position": position, "button": "Right"}})
            return
    raise AssertionError(f"no sidebar row {label!r}:\n{fm.app.screen()}")


@pytest.fixture
def fm_with_favorites(sample_tree: Path, tmp_path: Path) -> FileManager:
    """A `FileManager` on `sample_tree`, `sample_sections` in its sidebar
    (same fixed "Favorites" section -- Root, Alpha -- `tests/test_sidebar.py`'s
    own `sidebar_fm` uses), and its favorites config pointed at a tmp file so
    a pin/unpin never touches a real `~/.config/quadrafiles/favorites.json`."""
    favorites_json = tmp_path / "config" / "favorites.json"
    return FileManager(
        sample_tree,
        width=120,
        height=30,
        sections=sample_sections(sample_tree),
        favorites_path=favorites_json,
    )


def test_a_folders_context_menu_offers_add_to_sidebar(fm_with_favorites, h):
    fm = fm_with_favorites
    ui = h(fm)
    _open_root_tab(fm)

    pointer(ui, "beta", button="Right")

    assert "Add to Sidebar" in fm.app.screen()
    assert "Remove from Sidebar" not in fm.app.screen()


def test_a_files_context_menu_has_no_sidebar_item(fm_with_favorites, h):
    fm = fm_with_favorites
    ui = h(fm)
    _open_root_tab(fm)

    pointer(ui, "readme.txt", button="Right")

    assert "Add to Sidebar" not in fm.app.screen()
    assert "Remove from Sidebar" not in fm.app.screen()


def test_add_to_sidebar_pins_the_folder_and_shows_it_in_the_sidebar(fm_with_favorites, h, sample_tree):
    fm = fm_with_favorites
    ui = h(fm)
    _open_root_tab(fm)

    pointer(ui, "beta", button="Right")
    fm.step({"ContextMenuItemActivated": "add_to_sidebar"})
    fm.step(_key_event(ESCAPE_KEY))  # close the (still-open, now stale) menu overlay

    assert fm._favorite_paths == [sample_tree / "beta"]
    assert json.loads(fm._favorites_path.read_text()) == [str(sample_tree / "beta")]
    assert "beta" in _sidebar_text(fm)
    assert fm._menu_target is None


def test_right_clicking_a_non_pinned_sidebar_row_does_nothing(fm_with_favorites, h):
    fm = fm_with_favorites
    ui = h(fm)

    _right_click_sidebar(ui, fm, "Root")  # a platform/fixed place, never pinned

    assert "Remove from Sidebar" not in fm.app.screen()
    assert fm._menu_target is None


def test_right_clicking_a_section_header_does_nothing(fm_with_favorites, h):
    fm = fm_with_favorites
    ui = h(fm)

    _right_click_sidebar(ui, fm, "Favorites")

    assert "Remove from Sidebar" not in fm.app.screen()
    assert fm._menu_target is None


def test_a_pinned_sidebar_row_offers_remove_from_sidebar(fm_with_favorites, h, sample_tree):
    fm = fm_with_favorites
    ui = h(fm)
    _open_root_tab(fm)
    pointer(ui, "beta", button="Right")
    fm.step({"ContextMenuItemActivated": "add_to_sidebar"})
    fm.step(_key_event(ESCAPE_KEY))

    _right_click_sidebar(ui, fm, "beta")

    assert "Remove from Sidebar" in fm.app.screen()


def test_remove_from_sidebar_unpins_the_folder(fm_with_favorites, h, sample_tree):
    fm = fm_with_favorites
    ui = h(fm)
    _open_root_tab(fm)
    pointer(ui, "beta", button="Right")
    fm.step({"ContextMenuItemActivated": "add_to_sidebar"})
    fm.step(_key_event(ESCAPE_KEY))
    _right_click_sidebar(ui, fm, "beta")

    fm.step({"ContextMenuItemActivated": "remove_from_sidebar"})
    fm.step(_key_event(ESCAPE_KEY))

    assert fm._favorite_paths == []
    assert json.loads(fm._favorites_path.read_text()) == []
    assert "beta" not in _sidebar_text(fm)
    assert fm._menu_target is None


def test_pinning_a_folder_already_a_default_place_does_not_duplicate_it(fm_with_favorites, h, sample_tree):
    """"Root" is already a `Place` `sample_sections` built in -- pinning it
    again from its own folder context menu shouldn't add a second row for
    the same path."""
    fm = fm_with_favorites
    ui = h(fm)

    fm._add_favorite(sample_tree)

    favorites_section = fm.sections[0]
    assert [p.path for p in favorites_section.places].count(sample_tree) == 1
