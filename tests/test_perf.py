"""Black-box perf coverage for large folders (#74): a huge folder's own
details-table render cost must not scale with its entry count. Before
this, every frame re-sorted and re-formatted *every* row (a 10,000-file
folder cost ~0.5s per `Down` keystroke on a fast machine, dramatically
worse on a slow/networked one) -- `views.details._row_list` memoizes the
sorted/filtered row list per (folder, its children list's own identity,
sort, filter), and `views.details.grid_leaf` sends the engine only the
visible window (`DataTable.items_window`), answering `RowsRequested` as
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
    table = leaf["data_table"]
    assert len(table["rows"]) < 200, f"grid_leaf built {len(table['rows'])} rows for {N_FILES} entries"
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
    first = _details.grid_leaf(fm, fm.active_tab, fm.cursor)["data_table"]
    assert first["items_window"] == {"start": 0, "total": _WINDOWED_FILES}

    fm.app.push_event({"RowsRequested": {"id": "fm:grid:0", "start": 40, "count": 60}})
    fm.app.step()

    second = _details.grid_leaf(fm, fm.active_tab, fm.cursor)["data_table"]
    assert second["items_window"] == {"start": 40, "total": _WINDOWED_FILES}
    assert len(second["rows"]) == 60
