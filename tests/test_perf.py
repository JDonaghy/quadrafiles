"""Black-box perf coverage for large folders (#74): a huge folder's own
details-table render cost must not scale with its entry count. Before
this, every frame re-sorted and re-formatted *every* row (a 10,000-file
folder cost ~0.5s per `Down` keystroke on a fast machine, dramatically
worse on a slow/networked one) -- `views.details._row_list` memoizes the
sorted/filtered row list per (folder, its children list's own identity,
sort, filter), and `views.details.grid_leaf` sends the engine only the
visible window (`TreeTableControllerDescriptor.items_window`), answering `RowsRequested` as
it scrolls (`FileManager._on_rows_requested`) instead of painting the
whole collection every frame.

`slow` (see `pyproject.toml`): every test here builds a real 10,000-file
tree, so the suite excludes this module by default (`pytest -q`); run it
explicitly with `pytest -m slow tests/test_perf.py` or `pytest -m ""`.
Thresholds are deliberately generous -- comfortably below what the
pre-#74 code took (seconds, not milliseconds) but well above what a slow
CI box might need even with the fix in place -- so this catches a real
regression back to "every frame touches every row" without flaking on
timing alone."""

import time
from pathlib import Path

import pytest

from quadrafiles import FileManager
from quadrafiles.fs import Node
from quadrafiles.views import details as _details

N_FILES = 10_000


@pytest.fixture
def huge_tree(tmp_path: Path) -> Path:
    """`tmp_path` with `N_FILES` empty files directly inside it -- no
    subfolders, so every one of them is a plain-file row the details
    table has to format (`human_size`/`human_mtime`/`human_kind`), the
    worst case for the per-row cost this module guards against."""
    for i in range(N_FILES):
        (tmp_path / f"file_{i:06d}.txt").write_text("")
    return tmp_path


@pytest.mark.slow
def test_first_frame_and_down_key_stay_fast(huge_tree, h):
    """The acceptance bar (#74): first frame comfortably under the
    pre-fix cost, and a `Down` keystroke -- the thing that used to cost
    ~0.5s/key on a 10,000-file folder -- stays cheap too, median across
    many presses so one slow outlier (a GC pause, a scheduler hiccup)
    can't flake this."""
    fm = FileManager(huge_tree, width=120, height=30, sections=[])

    t0 = time.perf_counter()
    ui = h(fm)
    first_frame_ms = (time.perf_counter() - t0) * 1000
    assert first_frame_ms < 400, f"first frame took {first_frame_ms:.1f}ms"

    down_ms = []
    for _ in range(40):
        t0 = time.perf_counter()
        ui.press("Down")
        down_ms.append((time.perf_counter() - t0) * 1000)
    down_ms.sort()
    median = down_ms[len(down_ms) // 2]
    assert median < 50, f"median Down took {median:.1f}ms (all: {down_ms})"


@pytest.mark.slow
def test_grid_leaf_only_builds_the_visible_window(huge_tree):
    """`grid_leaf`'s own row builder must run at most visible-count +
    overscan times per frame, never once per entry in the real
    collection -- directly on its returned descriptor, with no engine
    involved, so this fails loudly (a huge `len(rows)`) rather than just
    slowly if virtualization ever gets lost."""
    fm = FileManager(huge_tree, width=120, height=30, sections=[])
    leaf = _details.grid_leaf(fm, fm.active_tab, fm.cursor)
    # `grid_leaf`'s "list" branch is a typed `TreeTable` node now, not a
    # raw dict -- `.build(leaf.id, {})` is the same wire dict a real render
    # would have produced for it.
    table = leaf.build(leaf.id, {})["tree_table_controller"]
    assert len(table["nodes"]) < 200, f"grid_leaf built {len(table['nodes'])} rows for {N_FILES} entries"
    assert table["items_window"] == {"start": 0, "total": N_FILES}


@pytest.mark.slow
def test_visible_children_is_memoized(huge_tree):
    """Calling `_visible_children` twice for the same folder/sort/filter
    -- exactly what handling one event and then painting its result does
    every keystroke -- sorts and filters once, not twice: the second call
    gets back the very same list object, not an equal-but-freshly-sorted
    one."""
    fm = FileManager(huge_tree, width=120, height=30, sections=[])
    first = fm._visible_children(fm.cursor)
    second = fm._visible_children(fm.cursor)
    assert first is second, "sort/filter result should be cached, not recomputed every call"


@pytest.mark.slow
def test_fs_watch_stays_cheap_on_a_huge_unchanged_folder(huge_tree):
    """`enable_fs_watch`'s own per-tick cost (#74): checking a huge,
    unchanged folder must not pay a `stat()` per entry -- the exact cost
    that used to make the watcher itself a source of freezes on a slow or
    very large folder."""
    fm = FileManager(huge_tree, width=120, height=30, sections=[])
    fm.enable_fs_watch(interval=None)

    t0 = time.perf_counter()
    changed = fm.fs_watch_if_changed()
    elapsed_ms = (time.perf_counter() - t0) * 1000

    assert changed is False
    assert elapsed_ms < 200, f"fs_watch_if_changed took {elapsed_ms:.1f}ms on {N_FILES} unchanged entries"


def test_fs_watch_ignores_dotfile_churn_within_the_full_stat_limit(tmp_path):
    """Below `fs._FULL_STAT_WATCH_LIMIT`, the per-entry full signature stays
    the sole judge of "changed" (#74 review): the cheap (dir mtime, entry
    count) quick signature changes on a dotfile add/remove too (`fs.
    _folder_quick_signature`'s own doc), but a small folder can afford the
    full per-entry pass every tick, exactly as it could before this issue's
    virtualization work existed, so that churn must not read as a change
    the way it already doesn't above the limit."""
    (tmp_path / "readme.txt").write_text("hello")
    fm = FileManager(tmp_path, width=120, height=30, sections=[])
    fm.enable_fs_watch(interval=None)
    assert fm.fs_watch_if_changed() is False  # baseline

    (tmp_path / ".DS_Store").write_text("junk")

    assert fm.fs_watch_if_changed() is False, "a dotfile add alone should not trigger a visible refresh"


# A folder just over `_details._DEFAULT_GRID_WINDOW_ROWS` -- big enough that
# `grid_leaf` actually engages `items_window` (see its own doc: a folder
# that fits in one window skips it entirely), small enough to build
# instantly, so the wiring test below needs no `slow` marker.
_WINDOWED_FILES = _details._DEFAULT_GRID_WINDOW_ROWS + 50


@pytest.fixture
def windowed_tree(tmp_path: Path) -> Path:
    for i in range(_WINDOWED_FILES):
        (tmp_path / f"file_{i:03d}.txt").write_text("")
    return tmp_path


def test_rows_requested_updates_the_window_for_the_next_frame(windowed_tree):
    """`FileManager._on_rows_requested`'s own wiring: a raw `RowsRequested`
    for the active grid's own id -- the engine's own ask for more rows,
    independent of any mouse click or real engine focus -- is dispatched
    the same way every other top-level event is (`App._handle`), and
    changes what `grid_leaf` sends on the very next frame."""
    fm = FileManager(windowed_tree, width=120, height=30, sections=[])
    # `grid_leaf`'s "list" branch is a typed `TreeTable` node now, not a
    # raw dict -- `.build(leaf.id, {})` is the same wire dict a real render
    # would have produced for it.
    leaf = _details.grid_leaf(fm, fm.active_tab, fm.cursor)
    first = leaf.build(leaf.id, {})["tree_table_controller"]
    assert first["items_window"] == {"start": 0, "total": _WINDOWED_FILES}

    fm.app.push_event({"RowsRequested": {"id": "fm:grid:0", "start": 40, "count": 60}})
    fm.app.step()

    leaf = _details.grid_leaf(fm, fm.active_tab, fm.cursor)
    second = leaf.build(leaf.id, {})["tree_table_controller"]
    assert second["items_window"] == {"start": 40, "total": _WINDOWED_FILES}
    assert len(second["nodes"]) == 60


def test_rows_requested_sticks_even_with_a_row_selected_far_away(windowed_tree):
    """A selection sitting inside the *first* default window must not pull
    the engine's own later `RowsRequested` scroll back onto it on the next
    render (#74 review): `views.details._grid_window` only re-centers when
    the selection itself has changed since the window was last built, never
    just because it now falls outside that window -- otherwise scrolling a
    large folder away from a selected row would snap straight back every
    frame, which is the whole point of virtualizing it."""
    fm = FileManager(windowed_tree, width=120, height=30, sections=[])
    _details.grid_leaf(fm, fm.active_tab, fm.cursor)  # seed the default window

    node = fm._visible_children(fm.cursor)[5]
    fm.step({"TreeTableController": ["fm:grid:0", {"RowSelected": {"id": fm._row_id(node)}}]})
    _details.grid_leaf(fm, fm.active_tab, fm.cursor)  # record focus_idx=5 next to the window

    # Scroll far past the selection -- the engine's own ask, independent of
    # the still-selected row 5.
    fm.app.push_event({"RowsRequested": {"id": "fm:grid:0", "start": 120, "count": 30}})
    fm.app.step()

    leaf = _details.grid_leaf(fm, fm.active_tab, fm.cursor)
    after_scroll = leaf.build(leaf.id, {})["tree_table_controller"]
    assert after_scroll["items_window"]["start"] == 120, (
        "the requested window should stick instead of snapping back onto the unchanged selection"
    )


# A folder big enough that an O(rows x selected) membership check (every
# row's own `__eq__` against every selected node) would be obviously
# quadratic, small enough to build and render instantly with the fix in
# place -- no `slow` marker needed. A Ctrl/Cmd+A "select everything" on a
# folder this size, with that check in place, runs `Node.__eq__` -- the
# dataclass-generated one, comparing ~11 fields including
# `parent`/`children` -- tens of millions of times per frame.
_SELECT_ALL_FILES = 2_000


@pytest.fixture
def select_all_tree(tmp_path: Path) -> Path:
    for i in range(_SELECT_ALL_FILES):
        (tmp_path / f"file_{i:05d}.txt").write_text("")
    return tmp_path


def _count_node_eq_calls(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Wraps `Node.__eq__` with a counter and returns a one-element list
    holding the running count -- a list so the wrapper closure and the
    test body share the same mutable cell."""
    calls = [0]
    original_eq = Node.__eq__

    def counting_eq(self: Node, other: object) -> bool:
        calls[0] += 1
        return original_eq(self, other)

    monkeypatch.setattr(Node, "__eq__", counting_eq)
    return calls


def test_grid_leaf_selection_highlight_does_not_compare_every_row_pairwise(
    select_all_tree, monkeypatch: pytest.MonkeyPatch
):
    """`grid_leaf`'s multi-selection highlight must build its
    `selected_indices` from an identity set, not a per-row `in
    fm.selected_files` -- the latter calls `Node.__eq__` once per (row,
    selected node) pair, an O(n^2) blowup on a folder this size that's the
    exact shape a Ctrl/Cmd+A select-all hung on."""
    fm = FileManager(select_all_tree, width=120, height=30, sections=[])
    children = fm._visible_children(fm.cursor)
    fm.model.selected_files = list(children)  # a full "select everything"

    calls = _count_node_eq_calls(monkeypatch)
    _details.grid_leaf(fm, fm.active_tab, fm.cursor)
    assert calls[0] < 5 * _SELECT_ALL_FILES, (
        f"grid_leaf ran Node.__eq__ {calls[0]} times for "
        f"{_SELECT_ALL_FILES} rows x selected -- looks quadratic"
    )


def test_selection_candidates_does_not_compare_every_row_pairwise(select_all_tree, monkeypatch: pytest.MonkeyPatch):
    """`_selection_candidates` (read by the context menu, Get Info,
    Duplicate, Copy and Move to Trash) has the same O(n^2) shape if its
    "is this selected node still listed" check uses `in` on the listed
    nodes instead of an identity set."""
    fm = FileManager(select_all_tree, width=120, height=30, sections=[])
    children = fm._visible_children(fm.cursor)
    fm.model.selected_files = list(children)

    calls = _count_node_eq_calls(monkeypatch)
    candidates = fm._selection_candidates()
    assert len(candidates) == _SELECT_ALL_FILES
    assert calls[0] < 5 * _SELECT_ALL_FILES, (
        f"_selection_candidates ran Node.__eq__ {calls[0]} times for "
        f"{_SELECT_ALL_FILES} rows x selected -- looks quadratic"
    )
