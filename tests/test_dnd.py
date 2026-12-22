"""#53/#251 black-box tests: drag-and-drop's OS drop-in half (a file dragged
in from outside the window, `quadraui::UiEvent::FilesDropped`, copies into
the current folder) and its in-app half (a details-grid row, or the
multi-selection, dragged onto a folder row, a sidebar place or a tab moves
or copies it there -- the platform copy modifier instead of a move). Driven
headlessly through `FileManager.step`/a `quadraui.testing.Harness`'s own
raw `MouseDown`/`MouseMoved`/`MouseUp` dispatch, same as every other
file-op test (`app.py`'s module doc).

The quadraui 0.23.0 pin (#261) lands a fix for `quadraui_binding_core::
hit::widget_row_at`'s missing `quadraui::TreeTableModel` branch -- the
widget type every `TreeTable()`/`"tree_table_controller"` node decodes
into, and the one `views/details.py`'s own grid is built from -- so a
`MouseDown`/`MouseUp` drag starting on a real details-grid row now
resolves `DragStarted`'s `indices` correctly, and the three tests below
that drop onto an already-supported target widget kind (a
`TreeTableModel` row, with or without the platform copy modifier, or a
sidebar `TreeView` place) now pass for real instead of staying `xfail`.

One in-app case stays `xfail(strict=True)` (`_BLOCKED_ON_UPSTREAM`):
dropping onto `chrome.tab_bar`'s `TabBar` widget. `widget_row_at` has
branches for `quadraui::TreeTable`, `DataTable`, `ListView`, `TreeView`,
`IconGrid` and now `TreeTableModel`, but none for `TabBar` -- a drag
that starts on a details-grid row resolves its `indices` fine now, but
`Dropped`'s `target_idx` for a `TabBar` drop target always comes back
`None`, so `test_drag_row_onto_another_tab_moves_it_into_that_tabs_folder`
still can't move anything. Filed upstream as quadraui#3583; stays
`xfail(strict=True)` so a future fix flips it to an unexpected pass that
fails the suite, forcing someone to drop the mark rather than silently
staying blind to it landing. The other two tests (an invalid drop
target is a no-op) pass today regardless -- `_on_rows_dropped` bails out
on the same empty/unresolved drag either way -- but are the same
assertions a real fix must keep holding, so they are not marked.

A second, narrower in-app gap surfaced once a real drag's `indices`
started resolving at all (#258): `DragGestureWireEvent::DragStarted`'s
own doc says `indices` is "`id`'s full current multi-selection when the
pressed row is already part of it, else just the pressed row" -- but on
the installed build, a `TreeTableModel` row drag only ever reports the
single pressed row, even when it's ctrl/cmd-selected alongside others.
`test_drag_a_multi_selection_onto_a_folder_moves_every_selected_row`
below asserts the documented (wider) behavior, so it stays
`xfail(strict=True)` under `_BLOCKED_ON_UPSTREAM_MULTI_SELECT` against
today's actual (narrower) one -- `TreeTableModelState`'s own
`selected_rows_in_state` (or
whatever reads its multi-selection back for `drag_source_indices`)
appears not to be consulted for this widget kind. Reported upstream on
JDonaghy/quadraui as its own issue (#258's own follow-up)."""

import sys
from pathlib import Path

import pytest
from conftest import NO_MODS, let_double_click_window_pass, pointer, settle_tasks
from quadraui.testing import Harness

from quadrafiles import FileManager

_BLOCKED_ON_UPSTREAM = pytest.mark.xfail(
    strict=True,
    reason=(
        "quadraui_binding_core::hit::widget_row_at has no TabBar branch, "
        "so a drop onto a tab never resolves a drag target_idx"
    ),
)

_BLOCKED_ON_UPSTREAM_MULTI_SELECT = pytest.mark.xfail(
    strict=True,
    reason=(
        "a TreeTableModel row drag's own DragStarted.indices only ever "
        "reports the pressed row, not the full multi-selection the wire "
        "doc promises -- TreeTableModelState's own selected_rows_in_state "
        "(or whatever feeds drag_source_indices) isn't consulted for this "
        "widget kind"
    ),
)


def _names(fm: FileManager) -> list[str]:
    return sorted(c.name for c in (fm.open[fm.active_tab].children or []))


def _files_dropped(paths: list[Path]) -> dict:
    return {"FilesDropped": {"paths": [str(p) for p in paths], "position": {"x": 1.0, "y": 1.0}}}


def test_files_dropped_copies_into_the_current_folder(sample_tree, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "incoming.txt"
    outside.write_text("from outside")
    fm = FileManager(sample_tree)

    fm.step(_files_dropped([outside]))
    settle_tasks(fm)

    assert "incoming.txt" in _names(fm)
    assert (sample_tree / "incoming.txt").read_text() == "from outside"
    assert outside.exists(), "an OS drop always copies in, never moves the source"


def test_files_dropped_copies_a_whole_folder(sample_tree, tmp_path_factory):
    outside_dir = tmp_path_factory.mktemp("outside") / "incoming"
    outside_dir.mkdir()
    (outside_dir / "a.txt").write_text("a")
    fm = FileManager(sample_tree)

    fm.step(_files_dropped([outside_dir]))
    settle_tasks(fm)

    assert "incoming" in _names(fm)
    assert (sample_tree / "incoming" / "a.txt").read_text() == "a"


def test_files_dropped_lands_in_whichever_folder_is_open(sample_tree, tmp_path_factory):
    outside = tmp_path_factory.mktemp("outside") / "incoming.txt"
    outside.write_text("from outside")
    fm = FileManager(sample_tree)
    fm._navigate(fm._node_for(sample_tree / "alpha"))

    fm.step(_files_dropped([outside]))
    settle_tasks(fm)

    assert (sample_tree / "alpha" / "incoming.txt").read_text() == "from outside"
    assert not (sample_tree / "incoming.txt").exists()


def test_files_dropped_with_a_vanished_path_is_a_no_op_not_an_error(sample_tree, tmp_path_factory):
    gone = tmp_path_factory.mktemp("outside") / "ghost.txt"  # never created
    fm = FileManager(sample_tree)

    fm.step(_files_dropped([gone]))

    assert "nothing to drop" in fm.message
    assert _names(fm) == sorted(c.name for c in (fm.root.children or []))


# --- in-app row drag/drop (#251) ---------------------------------------------


def _drag(ui: Harness, start: tuple[float, float], end: tuple[float, float], *, modifiers: dict = NO_MODS) -> None:
    """A press-move-release at painted coordinates, same shape `Harness.
    drag_at` sends, but with real modifiers (`drag_at` has no parameter for
    them) -- the arming `MouseDown`'s own modifiers are what a
    `DragGestureWireEvent::Dropped` freezes and reports back, which this
    suite's own platform-copy-modifier test needs to set."""
    ui.dispatch({"MouseDown": {"position": {"x": start[0], "y": start[1]}, "button": "Left", "modifiers": modifiers}})
    ui.dispatch({"MouseMoved": {"position": {"x": end[0], "y": end[1]}, "buttons": {"left": True}}})
    ui.dispatch({"MouseUp": {"position": {"x": end[0], "y": end[1]}, "button": "Left"}})


def test_drag_row_onto_folder_row_moves_it_in(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)

    _drag(ui, ui.locate_all("readme.txt")[0], ui.locate_all("alpha")[0])
    settle_tasks(fm)

    assert not (sample_tree / "readme.txt").exists()
    assert (sample_tree / "alpha" / "readme.txt").exists()


def test_drag_row_with_the_platform_copy_modifier_copies_instead_of_moving(sample_tree, h):
    fm = FileManager(sample_tree)
    ui = h(fm)
    copy_modifiers = {**NO_MODS, "alt" if sys.platform == "darwin" else "ctrl": True}

    _drag(ui, ui.locate_all("readme.txt")[0], ui.locate_all("alpha")[0], modifiers=copy_modifiers)
    settle_tasks(fm)

    assert (sample_tree / "readme.txt").exists(), "a copy drag leaves the source where it was"
    assert (sample_tree / "alpha" / "readme.txt").exists()


def test_drag_row_onto_sidebar_place_moves_it_there(sidebar_fm, h):
    fm = sidebar_fm
    root = fm.cursor.path
    ui = h(fm)

    _drag(ui, ui.locate_all("readme.txt")[0], ui.locate_all("Alpha")[0])
    settle_tasks(fm)

    assert not (root / "readme.txt").exists()
    assert (root / "alpha" / "readme.txt").exists()


@_BLOCKED_ON_UPSTREAM
def test_drag_row_onto_another_tab_moves_it_into_that_tabs_folder(sample_tree, h):
    deep = sample_tree / "alpha" / "deep"
    deep.mkdir()
    fm = FileManager(sample_tree)
    fm._new_tab(fm._node_for(deep))
    fm.active_tab = 0
    ui = h(fm)

    # "deep" names a tab header the active tab's own grid never paints a
    # row for (only "alpha"/"beta"/"readme.txt" are root-level rows) --
    # unambiguous, unlike a tab opened on a root-level folder would be.
    _drag(ui, ui.locate_all("readme.txt")[0], ui.locate_all("deep")[0])
    settle_tasks(fm)

    assert not (sample_tree / "readme.txt").exists()
    assert (deep / "readme.txt").exists()


def test_drag_row_inside_a_scrolled_window_resolves_against_the_painted_slice(tmp_path, h):
    """#258: `views/details.py`'s `flat_rows` is built from `windowed_
    children` -- the virtualized slice a large folder's own grid actually
    paints, per `_grid_window` -- on the assumption that a real drag's
    resolved `indices`/`target_idx` are themselves slice-relative (row 0
    is whatever `windowed_children[0]` is, not `ordered_children[0]`).
    Forces a non-zero window start via a raw `RowsRequested` (the same
    shape `tests/test_perf.py`/`tests/test_list_tree_grid_events.py` use
    to move the window) over 95 folders + 60 files -- big enough that the
    real engine's own "scroll the clicked row into view" reflow (fired as
    a side effect of a real `MouseDown`'s ordinary click/select semantics,
    confirmed against the installed build -- not anything this app's own
    code decides) lands on a *different*, still non-zero window start
    (71) rather than collapsing back to the trivial start=0 a small folder
    would.

    Which row ends up dragged is itself a casualty of that same reflow --
    `DragGestureWireEvent::DragStarted`'s own `indices` is captured against
    the window live at press time, but `FileManager._rows_for_drag`
    resolves it against `fm._drag_rows` fresh at drop time (its own doc's
    "stale drag" tolerance), and the reflow lands between the two. That is
    an orthogonal, already-documented gap -- not this test's concern. What
    this test pins down is the drop *target*: dropping squarely onto
    `folder_94` (relocated for real, post-reflow, the way a user's own
    cursor would be) must resolve to `folder_94` and only `folder_94`. If
    a resolved `target_idx` were absolute into the full 155-row listing
    instead of relative to the 48-row painted slice, `0 <= target_idx <
    len(flat_rows)` would fail (`folder_94`'s absolute row is 94, flat_
    rows has only 48 entries) and this would silently no-op instead."""
    for i in range(95):
        (tmp_path / f"folder_{i:02d}").mkdir()
    for i in range(60):
        (tmp_path / f"file_{i:02d}.txt").write_text(str(i))
    fm = FileManager(tmp_path, width=120, height=30, sections=[])

    fm.app.push_event({"RowsRequested": {"id": "fm:grid:0", "start": 80, "count": 30}})
    fm.app.step()
    ui = h(fm)

    start = ui.locate_all("file_00.txt")[0]
    ui.dispatch({"MouseDown": {"position": {"x": start[0], "y": start[1]}, "button": "Left", "modifiers": NO_MODS}})
    assert fm.model.grid_window[1] == 71, "the reflow should have landed on a non-zero (and non-original) start"

    # Re-locate for real, post-reflow -- the window just moved out from
    # under the original coordinates, exactly as it would for a real user
    # mid-drag.
    end = ui.locate_all("folder_94")[0]
    ui.dispatch({"MouseMoved": {"position": {"x": end[0], "y": end[1]}, "buttons": {"left": True}}})
    ui.dispatch({"MouseUp": {"position": {"x": end[0], "y": end[1]}, "button": "Left"}})
    settle_tasks(fm)

    dropped = list((tmp_path / "folder_94").iterdir())
    assert len(dropped) == 1, "exactly one row should have landed inside folder_94, not a no-op"


@_BLOCKED_ON_UPSTREAM_MULTI_SELECT
def test_drag_a_multi_selection_onto_a_folder_moves_every_selected_row(sample_tree, h):
    """#258: `DragGestureWireEvent::DragStarted`'s own `indices` is
    documented as the pressed leaf's full current multi-selection when
    the pressed row is already part of it (`drag_source_indices`, the
    quadraui `wire.pyi` doc) -- this pins that end-to-end through
    `_rows_for_drag`/`_on_rows_dropped` for a real `TreeTableModel` row
    drag, not just the single-row case the rest of this module covers.
    `beta` and `readme.txt` are ctrl-clicked into one multi-selection,
    then the drag starts on `readme.txt` (already selected) and drops
    onto `alpha`. Stays `xfail` (module doc above): on the installed
    build, only `readme.txt` (the pressed row) actually moves -- `beta`
    is silently left behind."""
    fm = FileManager(sample_tree)
    ui = h(fm)

    pointer(ui, "beta")
    let_double_click_window_pass()
    pointer(ui, "readme.txt", ctrl=True)
    assert {n.name for n in fm.selected_files} == {"beta", "readme.txt"}
    let_double_click_window_pass()

    _drag(ui, ui.locate_all("readme.txt")[0], ui.locate_all("alpha")[0])
    settle_tasks(fm)

    assert not (sample_tree / "readme.txt").exists()
    assert not (sample_tree / "beta").exists()
    assert (sample_tree / "alpha" / "readme.txt").exists()
    assert (sample_tree / "alpha" / "beta").is_dir()


def test_drop_onto_a_non_folder_row_is_a_no_op(sample_tree, h):
    (sample_tree / "other.txt").write_text("other")
    fm = FileManager(sample_tree)
    ui = h(fm)

    _drag(ui, ui.locate_all("readme.txt")[0], ui.locate_all("other.txt")[0])
    settle_tasks(fm)

    assert (sample_tree / "readme.txt").exists()
    assert (sample_tree / "other.txt").exists()


def test_drop_onto_the_source_folder_itself_is_a_no_op(sidebar_fm, h):
    fm = sidebar_fm
    root = fm.cursor.path
    ui = h(fm)

    _drag(ui, ui.locate_all("readme.txt")[0], ui.locate_all("Root")[0])
    settle_tasks(fm)

    assert (root / "readme.txt").exists()


def _after_event_calls(fm: FileManager, action) -> int:
    """How many times `action` (some real-UI dispatch) makes `fm` run
    `_after_event` -- its own tail-call count, not anything it does once
    run, since the drag-index resolution gap this module's own doc
    describes means a real drop's visible side effects (the file actually
    moving) are unavailable to assert on here. Shadows the bound method
    with a counting wrapper on the instance, restored after."""
    calls = 0
    real = fm._after_event

    def counting() -> None:
        nonlocal calls
        calls += 1
        real()

    fm._after_event = counting
    try:
        action()
    finally:
        del fm._after_event
    return calls


def test_sidebar_drop_calls_after_event_same_as_a_grid_row_drop(sample_tree, sidebar_fm, h):
    """(#259) `views/sidebar.py`'s own `on_drop` must tail-call `fm.
    _after_event()` itself, same as `views/details.py`'s grid-row `on_drop`
    and `views/chrome.py`'s tab `on_drop` already do -- a typed node's own
    callback (this module's doc above, `_after_event`'s own doc) is never
    routed through `_handle`'s fallback dispatch, so a drop target that
    skips the call misses the native-chrome prime, the window-title
    resync and the quit check every other dispatch path gets. Compares
    `_after_event`'s own call count across a details-grid-row drop and a
    sidebar-place drop of the same shape (same drag, same unresolved-
    index gap, two fresh `FileManager`s over the same `sample_tree`)
    rather than asserting a fixed number, so this stays correct however
    many `_after_event` calls a single drag's raw `MouseDown`/
    `MouseMoved`/`MouseUp` sequence happens to produce on this engine
    build."""
    grid_fm = FileManager(sample_tree)
    grid_ui = h(grid_fm)
    grid_calls = _after_event_calls(
        grid_fm, lambda: _drag(grid_ui, grid_ui.locate_all("readme.txt")[0], grid_ui.locate_all("alpha")[0])
    )

    fm = sidebar_fm
    ui = h(fm)
    sidebar_calls = _after_event_calls(
        fm, lambda: _drag(ui, ui.locate_all("readme.txt")[0], ui.locate_all("Alpha")[0])
    )

    assert sidebar_calls == grid_calls


# --- `_drop_is_no_op`/`_on_rows_dropped` direct coverage (#251) -------------
#
# `test_drag_folder_row_onto_its_own_descendant_tab_does_nothing` below is
# the tab-target shape: that drag's `DragGestureWireEvent::target_idx`
# still never resolves on the installed quadraui build (quadraui#3583,
# the module doc above), so this calls `_on_rows_dropped` directly instead
# of going through the black-box `_drag` harness. `_drop_is_no_op` is
# covered directly too, ahead of/independent from any drag resolution.


def test_drop_is_no_op_refuses_a_folder_dropped_onto_its_own_descendant(sample_tree):
    from quadrafiles.ops import _drop_is_no_op

    fm = FileManager(sample_tree)
    deep = sample_tree / "alpha" / "deep"
    deep.mkdir()
    deep_node = fm._node_for(deep)
    # Take `alpha` from `deep`'s own parent chain, not a second `_node_for`
    # lookup: walking down to `deep` re-reads any ancestor directory whose
    # mtime moved (the system temp dir on macOS is constantly rewritten by
    # other processes), replacing its child nodes, and `_drop_is_no_op`
    # compares ancestors by identity.
    alpha = deep_node.parent
    assert alpha is not None and alpha.name == "alpha"

    assert _drop_is_no_op([alpha], deep_node), "deep is inside alpha; this would feed copytree its own output"
    assert _drop_is_no_op([alpha], alpha), "a folder dropped onto itself"


def test_drag_folder_row_onto_its_own_descendant_tab_does_nothing(sample_tree):
    """The exact shape of `test_drag_row_onto_another_tab_moves_it_into_
    that_tabs_folder` above, but dragging `alpha` itself onto a tab open on
    `alpha/deep` -- `_drop_move_or_copy` must never see this pair, or a
    move/copy would hand `copytree`/`Path.rename` a destination inside its
    own source. Calls `_on_rows_dropped` directly (`_rows_for_drag`'s own
    `source_id`/`indices` resolution, exercised separately above) since
    the drag-index resolution it would otherwise go through never resolves
    on the installed quadraui build (quadraui#3583)."""
    deep = sample_tree / "alpha" / "deep"
    deep.mkdir()
    fm = FileManager(sample_tree)
    alpha = fm._node_for(sample_tree / "alpha")
    deep_node = fm._node_for(deep)
    fm._drag_rows = {"src": [alpha]}

    fm._on_rows_dropped("src", [0], deep_node, NO_MODS)
    settle_tasks(fm)

    assert (sample_tree / "alpha").exists()
    assert not (sample_tree / "alpha" / "deep" / "alpha").exists()
