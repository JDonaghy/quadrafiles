"""Black-box coverage for the callbacks #158 wires onto View > as Outline's
own `quadraui.app.TreeTable` (`views.details._outline_leaf`): quadraui
0.17.0/#3291 gave `TreeTableController` multi-selection, striping,
column-resize and row-window/context-menu bindings the flat "list"
`data_table` already had -- this exercises each one actually fires through
the outline grid, not just the flat one `tests/test_multi_select.py`/
`tests/test_context_menu.py`/`tests/test_column_resize.py` already cover."""

from conftest import NO_MODS, let_double_click_window_pass, pointer

from quadrafiles import FileManager
from quadrafiles.views import details as _details
from quadrafiles.views.chrome import MENU_VIEW_OUTLINE_ID


def _outline(fm: FileManager) -> FileManager:
    fm.step({"MenuActivated": MENU_VIEW_OUTLINE_ID})
    return fm


def test_dragging_a_column_divider_in_outline_view_pins_its_width(sample_tree, h):
    fm = _outline(FileManager(sample_tree))
    ui = h(fm)
    assert fm.column_overrides == [None, None, None, None]

    lines = ui.screen_lines()
    header_row = next(i for i, line in enumerate(lines) if "Name" in line and "Kind" in line)
    line = lines[header_row]
    x0 = line.index("│", line.index("Name") + 1)
    y = float(header_row)

    ui.dispatch({"MouseDown": {"position": {"x": x0, "y": y}, "button": "Left", "modifiers": NO_MODS}})
    ui.dispatch({"MouseMoved": {"position": {"x": x0 + 10.0, "y": y}, "buttons": {"left": True}}})
    ui.dispatch({"MouseUp": {"position": {"x": x0 + 10.0, "y": y}, "button": "Left"}})

    assert fm.column_overrides[0] is not None
    assert fm.column_overrides[1:] == [None, None, None]


def test_ctrl_click_multiselects_rows_in_outline_view(sample_tree, h):
    fm = _outline(FileManager(sample_tree))
    ui = h(fm)

    pointer(ui, "alpha")
    let_double_click_window_pass()
    pointer(ui, "beta", ctrl=True)

    assert {n.name for n in fm.selected_files} == {"alpha", "beta"}
    assert "2 of 3 selected" in fm.app.screen()


def test_right_click_on_an_outline_row_selects_it_and_opens_its_context_menu(sample_tree, h):
    fm = _outline(FileManager(sample_tree))
    ui = h(fm)

    pointer(ui, "readme.txt", button="Right")

    assert fm.selected_file is not None and fm.selected_file.name == "readme.txt"
    assert "Open" in ui.screen()


def test_rows_requested_updates_the_outline_grids_own_window(tmp_path):
    """Mirrors `tests/test_perf.py`'s own flat-grid coverage of #74: the
    engine's own `RowsRequested` (pushed directly, the same way a real
    scroll past the loaded edge would) moves `_outline_leaf`'s own
    `items_window` on the next render -- not just the flat "list" grid's."""
    total = _details._DEFAULT_GRID_WINDOW_ROWS + 50
    for i in range(total):
        (tmp_path / f"file_{i:06d}.txt").write_text("")
    fm = _outline(FileManager(tmp_path, width=120, height=30, sections=[]))

    leaf = _details.grid_leaf(fm, fm.active_tab, fm.cursor)
    first = leaf.build(leaf.id, {})["tree_table_controller"]
    assert first["items_window"] == {"start": 0, "total": total}

    fm.app.push_event({"RowsRequested": {"id": "fm:outline:0", "start": 40, "count": 60}})
    fm.app.step()

    leaf = _details.grid_leaf(fm, fm.active_tab, fm.cursor)
    second = leaf.build(leaf.id, {})["tree_table_controller"]
    assert second["items_window"] == {"start": 40, "total": total}
    assert len(second["nodes"]) == 60


def test_rows_requested_for_the_flat_grids_id_is_ignored_while_outline_is_active(tmp_path):
    """The widget-id gate `FileManager._on_rows_requested` applies is
    view-mode aware, not just tab-aware -- a stale request naming the
    other view mode's own id (a view-mode switch landed between the
    engine noticing it needed more rows and this event reaching here)
    must not stomp the active grid's own window."""
    total = _details._DEFAULT_GRID_WINDOW_ROWS + 50
    for i in range(total):
        (tmp_path / f"file_{i:06d}.txt").write_text("")
    fm = _outline(FileManager(tmp_path, width=120, height=30, sections=[]))
    _details.grid_leaf(fm, fm.active_tab, fm.cursor)  # seed the default window

    fm.app.push_event({"RowsRequested": {"id": "fm:grid:0", "start": 40, "count": 60}})
    fm.app.step()

    assert fm.model.grid_window[1:3] == (0, _details._DEFAULT_GRID_WINDOW_ROWS)
