"""#219 headless coverage: the search field moved into the real title-bar
band on a native-caps profile, via the generic App engine's own leaf-dict
`"title_bar": true` key (quadraui#3353/#3374). `FileManager.
native_titlebar_search` -- `app.py`'s own doc -- is the opt-in flag that
drives it: `False` (the permanent TUI state, and every other backend's
too) leaves `views/chrome.py`'s per-tab `address_bar`/`address_bar_segments`
exactly as they were before #219, which the rest of the suite (`test_chrome.
py`, `test_navigation.py`, `test_search.py`) already pins down; `True`
drops the field from that row and places one window-wide copy
(`chrome.title_bar_search_leaf`) beside the menu bar instead, via `app.py`'s
own `_render`.

This suite drives the headless `TuiBackend` directly setting the flag by
hand, the same way `tests/test_os_icons.py` sets `native_icons` -- a real
`run_native()` session sets it itself, only on `macos`, only once
`client_side_titlebar=True` (`cli.py`'s own wiring). What this suite cannot
cover: `Backend::titlebar_control_inset` is always the empty rect on the
headless backend (`quadraui-py`'s own `QuiApp.titlebar_control_inset()`
doc), so the leading-edge carve the `"title_bar": true` key triggers is a
no-op here regardless -- matching AppKit's traffic lights pixel-for-pixel
needs a real macOS window and a human looking at it (see this PR's own
description for the manual-verification story)."""

from pathlib import Path

from quadrafiles import FileManager
from quadrafiles.views.details import _SPACE_MD
from quadrafiles.views import chrome

SEARCH_GLYPH = "⌕"


def _menu_bar_row(fm: FileManager) -> str:
    return fm.app.screen().splitlines()[0]


def _address_bar_row(fm: FileManager) -> str:
    return fm.app.screen().splitlines()[1]


def test_native_titlebar_search_defaults_off(sample_tree):
    """`FileManager` never sets this itself -- only `cli.py`'s own
    `__main__`, right before `run_native()`, as the flag's own doc on
    `app.py` says."""
    fm = FileManager(sample_tree, width=60, height=20)
    assert fm.native_titlebar_search is False


def test_default_profile_keeps_the_search_field_in_the_address_bar_row(sample_tree):
    """The TUI profile's own layout: unchanged by #219. The search field
    paints on the address-bar row (row 1), not the menu-bar row (row 0)."""
    fm = FileManager(sample_tree, width=60, height=20)
    assert SEARCH_GLYPH not in _menu_bar_row(fm)
    assert SEARCH_GLYPH in _address_bar_row(fm)


def test_native_profile_moves_the_search_field_to_the_title_bar_row(sample_tree):
    """Flip the opt-in flag: the search field now paints on the menu-bar
    row (standing in for the real title-bar band) and is gone from the
    address-bar row below it -- the acceptance bar's "not in the row
    below" half."""
    fm = FileManager(sample_tree, width=60, height=20)
    fm.native_titlebar_search = True
    fm.app.step()
    # The unified title row is two cells tall and centres its content, so the
    # field lands on its second line; either way it is above the pane.
    title_rows = "\n".join(fm.app.screen().splitlines()[:2])
    assert SEARCH_GLYPH in title_rows
    assert SEARCH_GLYPH not in fm.app.screen().splitlines()[2]


def test_native_profile_search_field_still_opens_the_search_box_on_click(sample_tree, h):
    """The field that moved is still live, not just repainted text:
    clicking it where it now paints starts the same `fm.edit_mode ==
    "search"` a click on the old address-bar placement always did."""
    fm = FileManager(sample_tree, width=60, height=20)
    fm.native_titlebar_search = True
    fm.app.step()
    ui = h(fm)
    ui.click_text(f"{SEARCH_GLYPH} Search")
    assert fm.edit_mode == "search"


def test_title_bar_search_leaf_wraps_its_wire_dict_in_title_bar_true(sample_tree):
    """Structural check straight off the built `Node` (`tests/
    test_menu_bar.py`'s own `node.build(node.id, {})` convention): the
    sibling `"title_bar": true` key sits right beside the one widget-kind
    key the generic App engine's wire schema allows alongside it
    (quadraui#3353/#3374's own `wire.pyi` entry), not a different node
    shape."""
    fm = FileManager(sample_tree, width=60, height=20)
    leaf = chrome.title_bar_search_leaf(fm)
    wire = leaf.build(leaf.id, {})
    assert wire["title_bar"] is True
    assert "status_bar" in wire
    assert wire["status_bar"]["right_segments"]


def test_render_wraps_the_leading_row_child_in_title_bar_true(sample_tree):
    """The engine's own leading-edge carve (`carve_titlebar_leading_edge`)
    only ever lands on a `Row`'s *first* child -- `Row` itself can't carry
    the `"title_bar": true` marker, it's a leaf-only wire key -- so
    `_render` must wrap whichever leaf it places there, not just the
    trailing search leaf, or a client-side-titlebar window (macOS) paints
    the in-window menu bar under AppKit's own traffic lights. Pins the
    leading child of `_render`'s own top-row `Row` (`menu_leaf`) rather
    than the trailing one (`chrome.title_bar_search_leaf`, already covered
    by `test_title_bar_search_leaf_wraps_its_wire_dict_in_title_bar_true`
    above)."""
    fm = FileManager(sample_tree, width=60, height=20)
    fm.native_titlebar_search = True
    fm.app.step()

    top_leaf = fm._render().children["items"][0]
    # Finder-style unified title row: toolbar strip, (zero-width) menu bar,
    # search, gutter -- every leaf `title_bar`-marked, the toolbar leading.
    leading, menu, trailing, gutter = top_leaf.children["items"]

    assert leading.id == f"fm:addr:{fm.active_tab}:toolbar"
    assert leading.build(leading.id, {})["title_bar"] is True
    assert menu.build(menu.id, {})["title_bar"] is True
    assert trailing.build(trailing.id, {})["title_bar"] is True
    # The trailing gutter keeps the field off the window's right edge.
    assert gutter.layout["size"] == {"Fixed": int(_SPACE_MD)}


def test_address_bar_row_drops_the_search_leaf_entirely_when_native_titlebar_search(sample_tree):
    """`chrome.address_bar`'s own `Row` has one fewer child once the flag
    is set -- the search `StatusBar` (`fm:addr:{index}:search`) is not
    just hidden, it is never built at all, so it can never also win a
    stray click meant for the title-bar copy. Holds for both address
    styles: the Finder-style toolbar (strip + search) and the old crumb bar
    (nav + crumbs + search)."""
    fm = FileManager(sample_tree, width=60, height=20)
    index = fm.active_tab
    folder = fm.cursor

    for style, with_search in (("finder", 2), ("crumbs", 3)):
        fm.native_titlebar_search = False
        fm.address_style = style
        # The terminal's Finder-style toolbar is a hoisted full-width row
        # now (`chrome.hoisted_toolbar`), built by `toolbar_bar`, not left in
        # the listing pane's own address row.
        without_flag = (
            chrome.toolbar_bar(fm, index, folder) if style == "finder" else chrome.address_bar(fm, index, folder)
        )
        assert len(without_flag.children["items"]) == with_search, style
        assert any(child.id == f"fm:addr:{index}:search" for child in without_flag.children["items"]), style

        fm.native_titlebar_search = True
        with_flag = chrome.address_bar(fm, index, folder)
        if style == "finder":
            # The whole toolbar moved up into the title-bar row
            # (`chrome.unified_toolbar`): nothing is left in the pane row.
            assert with_flag.children["items"] == [], style
            continue
        assert len(with_flag.children["items"]) == with_search - 1, style
        assert not any(child.id == f"fm:addr:{index}:search" for child in with_flag.children["items"]), style


def test_address_bar_segments_drops_the_search_field_from_right_segments(sample_tree):
    """`address_bar_segments` (the search-tab `StatusBar` shape, and the
    plain-folder-tab shape `test_navigation.py` already checks) empties
    `right_segments` under the same flag -- the scope toggle itself (This
    Mac | folder) stays put; only the field moves."""
    fm = FileManager(sample_tree, width=60, height=20)
    folder = fm.cursor

    without_flag = chrome.address_bar_segments(fm, folder)
    assert without_flag["right_segments"]

    fm.native_titlebar_search = True
    with_flag = chrome.address_bar_segments(fm, folder)
    assert with_flag["right_segments"] == []
    assert with_flag["left_segments"] == without_flag["left_segments"]


def test_unified_toolbar_moves_the_buttons_into_the_title_row_and_frees_the_pane_row(sample_tree):
    """Finder's layout on a native macOS window: Back/Forward, the title and
    the dropdowns share the title-bar row with the search field, and the
    in-pane toolbar row collapses to nothing -- but a search tab / Go to
    Folder still get their own in-pane row."""
    from quadrafiles.views import details

    fm = FileManager(sample_tree, width=120, height=24)
    assert chrome.unified_toolbar(fm) is False
    row_before = details.hoisted_toolbar_px(fm)  # the terminal's toolbar is a hoisted full-width row
    assert row_before > 0

    fm.native_titlebar_search = True
    assert chrome.unified_toolbar(fm) is True
    assert details.toolbar_px(fm) == 0
    assert details.title_row_px(fm) == 2 * details._fixed_size_px(fm._chrome_line_height, fm._line_height)

    fm.edit_mode = "goto"
    assert chrome.unified_toolbar(fm) is False
    assert details.toolbar_px(fm) > 0
