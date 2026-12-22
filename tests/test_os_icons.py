"""Coverage for real OS file icons/thumbnails on native: `icons.py`'s
`IconCache` gating/caching/queueing, and the icon grid tile
(`details.icon_grid_table`) wiring its `image` field from it.

`FileManager.icon_cache` is the seam a test replaces with a stub
`IconService` to exercise `IconCache`'s own gating/caching/queueing in
isolation, the same `fm.actions.run_in_terminal = ...` monkeypatch
convention `test_shell_integration.py` uses for its own primitive --
every test below but the last one installs a stub rather than reaching
the real quadraui backend, so the result is the same on every host this
suite runs on. `tests/test_icons.py` is where the real backend path
itself (`_BackendIconService` against the real installed quadraui 0.22.0,
quadraui#3103/#3568) is covered, both the real-bytes and the
`UnsupportedError`-fallback cases; the last test here only confirms that
the real service is wired in and that nothing raises through it.

`icon_grid_table` never calls `IconCache.icon_for`/`thumbnail_for`'s own
service during the render pass that builds a tile's `image` field -- a
miss there is queued and only answered once something calls
`IconCache.resolve_pending` directly, there being no safe call site for
that inside this app's own dispatch yet (`icons.py`'s own module doc).
`_icons_grid_items` below calls it itself, between two render passes, by
default -- `resolve=False` opts a test out, to assert on the render-only
pass directly.

The list view's own Name cell has no field to carry either call's result
at all (`icons.py`'s own module doc) -- every test here is about the icon
grid ("as Icons") instead, the one place `IconGridItem.image` already
gives a tile a real bitmap slot."""

from quadrafiles.app import FileManager, MENU_VIEW_ICONS_ID, _tray_icon_png
from quadrafiles.icons import IconCache, _BackendIconService
from quadrafiles.views import details


def _icons_grid_items(fm: FileManager, *, resolve: bool = True) -> list[dict]:
    """The raw `IconGridItem` dicts `grid_leaf` would hand the engine for
    the active tab's folder, with `fm` already switched to "as Icons" --
    same call `grid_leaf` itself makes (`details.py`'s own doc: "a tile's
    `icon` field is a real one"), made directly so a test can inspect the
    built dict's `image` field, which carries no text `screen()` could
    ever show. With `resolve` (the default), a cache miss the first pass
    queues is drained (by calling `resolve_pending` directly -- there is
    no safe call site for that inside `FileManager`'s own dispatch yet,
    `icons.py`'s own module doc) and the tiles rebuilt -- `resolve=False`
    stops after the first pass, to assert on the render-only state
    directly."""
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    folder = fm.cursor
    children = fm._visible_children(folder)

    def _build() -> list[dict]:
        node = details.icon_grid_table(
            fm,
            folder,
            fm.active_tab,
            children=children,
            selected_idx=None,
        )
        return node.build(node.id, {})["icon_grid"]["items"]

    items = _build()
    if resolve and fm.icon_cache.resolve_pending():
        items = _build()
    return items


def _item_for(items: list[dict], name: str) -> dict:
    (item,) = [it for it in items if it["id"].endswith(name)]
    return item


class _StubIconService:
    """An `IconService` that always has an icon (never a thumbnail) for
    anything asked -- the "simulated native-caps host" the issue's own
    acceptance note describes, standing in for a real per-platform icon
    theme lookup so `IconCache`'s own gating/caching is exercised the
    same way on every host this suite runs on, regardless of what the
    real backend (`tests/test_icons.py`) happens to have installed."""

    def __init__(self) -> None:
        self.icon_calls: list[str] = []

    def icon_for_path(self, path, *, is_dir):
        self.icon_calls.append(str(path))
        return f"/icons/{'folder' if is_dir else 'file'}.png"

    def thumbnail_for_path(self, path, mtime):
        return None


def test_icon_grid_tile_carries_the_stub_services_icon_with_native_icons_on(sample_tree):
    """The resolved two-pass cycle (`_icons_grid_items`'s own doc): the
    stub's icon shows up once `resolve_pending` has drained the miss the
    first render queued."""
    fm = FileManager(sample_tree, width=120, height=30)
    fm.icon_cache = IconCache(_StubIconService())
    fm.native_icons = True  # the opt-in flag a real `run_native()` session sets

    items = _icons_grid_items(fm)

    readme = _item_for(items, "readme.txt")
    assert readme["image"]["source"] == {"Path": "/icons/file.png"}
    alpha = _item_for(items, "alpha")
    assert alpha["image"]["source"] == {"Path": "/icons/folder.png"}
    # The codicon fallback is still there -- `IconGridItem.image`'s own
    # wire doc: TUI always paints `icon`, never `image`.
    assert readme["icon"] == {"codicon": "file", "fallback": " ", "color": None}


def test_icon_grid_render_pass_never_blocks_on_the_icon_service(sample_tree):
    """The render pass never waits on `IconService`, even with a real icon
    available and `native_icons` on: a cache miss is queued, answered with
    the codicon-only fallback, and fetched by a worker thread -- a service
    call made from inside a render would stall the one thread painting this
    frame for however long the real backend's lookup takes. Proved here by a
    service that blocks until released: the frame still renders, without the
    image, while the lookup is in flight."""
    import threading

    gate = threading.Event()

    class GatedService(_StubIconService):
        def icon_for_path(self, path, *, is_dir):
            assert gate.wait(5), "the test never released the lookup"
            return super().icon_for_path(path, is_dir=is_dir)

    fm = FileManager(sample_tree, width=120, height=30)
    stub = GatedService()
    fm.icon_cache = IconCache(stub)
    fm.native_icons = True

    items = _icons_grid_items(fm, resolve=False)  # returns although the lookup is still blocked

    readme = _item_for(items, "readme.txt")
    assert "image" not in readme
    assert stub.icon_calls == []  # the worker is parked on the gate

    gate.set()
    _wait_for_icons(fm)
    assert stub.icon_calls  # now actually fetched, off the UI thread
    assert "image" in _item_for(_icons_grid_items(fm, resolve=False), "readme.txt")


def _wait_for_icons(fm: FileManager) -> None:
    """Wait for `IconCache.request_async`'s worker batch to land, then
    deliver its `ICON_WAKE` and let one step apply it -- the same dance
    `conftest.settle_tasks` does for a background job's `TASK_WAKE`."""
    import time

    from quadrafiles.app import ICON_WAKE

    deadline = time.time() + 5
    while fm.icon_cache.in_flight() or fm.icon_cache.has_pending():
        assert time.time() < deadline, "icon batch never finished"
        time.sleep(0.01)
    time.sleep(0.05)  # let the worker's own `notify()` post land
    fm.app.qui.waker().post(ICON_WAKE)
    fm.app.step()


class _ThreadRecordingService(_StubIconService):
    def __init__(self) -> None:
        super().__init__()
        self.threads: list[object] = []

    def icon_for_path(self, path, *, is_dir):
        import threading

        self.threads.append(threading.current_thread())
        return super().icon_for_path(path, is_dir=is_dir)


def test_a_queued_icon_is_resolved_off_the_ui_thread_and_a_wake_repaints_it(sample_tree):
    """The real wiring (`FileManager._request_icons` -> `IconCache.
    request_async`): rendering the Icons view queues the misses, a worker
    thread -- never the one painting frames -- calls the service, and the
    posted `ICON_WAKE` makes the next render carry the arrived image."""
    import threading

    fm = FileManager(sample_tree, width=120, height=30)
    stub = _ThreadRecordingService()
    fm.icon_cache = IconCache(stub)
    fm.native_icons = True

    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})  # the render queues + dispatches the misses
    _wait_for_icons(fm)

    assert stub.icon_calls, "the worker must have fetched the queued icons"
    assert all(t is not threading.main_thread() for t in stub.threads), "never on the UI thread"
    items = _icons_grid_items(fm, resolve=False)
    readme = _item_for(items, "readme.txt")
    assert readme["image"]["source"] == {"Path": "/icons/file.png"}


def test_async_requests_dedupe_by_type_key_and_never_refetch_a_cached_one(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    stub = _StubIconService()
    fm.icon_cache = IconCache(stub)
    fm.native_icons = True
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    _wait_for_icons(fm)
    first = len(stub.icon_calls)
    assert first >= 1
    # Every `.txt` shares one type key, every folder another: far fewer
    # lookups than files.
    assert first <= len(list(sample_tree.iterdir()))

    fm.step({"MouseMoved": {"position": {"x": 1.0, "y": 1.0}, "buttons": {}}})  # another render
    _wait_for_icons(fm)

    assert len(stub.icon_calls) == first, "a cached type key must not be fetched again"


def test_no_icon_service_call_without_native_icons(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    stub = _StubIconService()
    fm.icon_cache = IconCache(stub)
    assert fm.native_icons is False

    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    fm.step({"MouseMoved": {"position": {"x": 1.0, "y": 1.0}, "buttons": {}}})

    assert stub.icon_calls == []
    assert fm.icon_cache.has_pending() is False


def test_a_raising_icon_service_is_swallowed_to_no_icon(sample_tree):
    class Boom(_StubIconService):
        def icon_for_path(self, path, *, is_dir):
            raise RuntimeError("no icon theme")

    fm = FileManager(sample_tree, width=120, height=30)
    fm.icon_cache = IconCache(Boom())
    fm.native_icons = True
    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})
    _wait_for_icons(fm)

    items = _icons_grid_items(fm, resolve=False)
    assert "image" not in _item_for(items, "readme.txt"), "a failed lookup leaves the codicon in place"


def test_resolve_pending_stays_the_synchronous_seam(sample_tree):
    fm = FileManager(sample_tree, width=120, height=30)
    stub = _StubIconService()
    fm.icon_cache = IconCache(stub)
    node = fm._visible_children(fm.cursor)[-1]
    assert fm.icon_cache.icon_for(node) is None
    assert fm.icon_cache.resolve_pending() is True
    assert fm.icon_cache.icon_for(node) is not None


def test_icon_grid_tile_stays_codicon_only_on_the_tui_caps_profile(sample_tree):
    """`native_icons` defaults off (set only by `cli.py`/`app.py`'s own
    `__main__`, right before a real `run_native()` call) -- a plain
    `FileManager`, same as every test here but this one, never asks the
    stub for a per-type icon at all, so the tile keeps its codicon-only
    `icon` and no `image` key, exactly the TUI degradation the issue
    asks for."""
    fm = FileManager(sample_tree, width=120, height=30)
    stub = _StubIconService()
    fm.icon_cache = IconCache(stub)
    assert fm.native_icons is False

    items = _icons_grid_items(fm)

    readme = _item_for(items, "readme.txt")
    assert "image" not in readme
    assert stub.icon_calls == []  # never even asked


def test_icon_grid_tile_gets_a_real_thumbnail_for_a_raster_file_no_backend_needed(sample_tree):
    """A raster image file gets a real decoded thumbnail (`Image`, straight
    from its own bytes) whether or not `native_icons` is set and whether
    or not any `IconService` has anything for it -- no quadraui primitive
    needed, same as `gallery.py`'s own filmstrip (#129)."""
    (sample_tree / "photo.png").write_bytes(_tray_icon_png())
    fm = FileManager(sample_tree, width=120, height=30)
    assert fm.native_icons is False

    items = _icons_grid_items(fm)

    photo = _item_for(items, "photo.png")
    assert photo["image"]["source"] == {"Path": str(sample_tree / "photo.png")}
    assert photo["image"]["fallback_text"] == photo["icon"]["fallback"]


def test_icon_cache_installs_the_real_backend_service_by_default(sample_tree):
    """`FileManager.icon_cache` wraps a real `_BackendIconService` out of
    the box (no stub installed) -- what that service actually returns
    for a given file depends on the host's own icon theme/shell API
    (quadraui#3103/#3568, shipped 0.22.0) and is covered directly against
    the real installed quadraui in `tests/test_icons.py` (both the "real
    bytes" and the "backend reports `UnsupportedError`" cases); this test
    only confirms the wiring -- the real service is installed, and
    neither `icon_for`/`thumbnail_for` nor a full grid render raises,
    whatever the host's own backend answers with."""
    fm = FileManager(sample_tree, width=120, height=30)
    assert isinstance(fm.icon_cache, IconCache)
    assert isinstance(fm.icon_cache._service, _BackendIconService)
    some_file = fm._visible_children(fm.cursor)[0]

    fm.icon_cache.icon_for(some_file)  # queues a miss; must not raise
    fm.icon_cache.thumbnail_for(some_file)  # likewise

    fm.native_icons = True  # even with the native caps flag on
    _icons_grid_items(fm)  # a full render + resolve cycle; must not raise
