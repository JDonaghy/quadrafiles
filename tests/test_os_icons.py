"""Coverage for real OS file icons/thumbnails on native: `icons.py`'s
`IconCache` gating/caching/queueing, and the icon grid tile
(`details.icon_grid_table`) wiring its `image` field from it.

No released `quadraui` implements `icon_for_path`/`thumbnail_for_path` --
`FileManager.icon_cache` is the seam a test replaces with a stub
`IconService` to exercise the wiring this app makes once that primitive
exists, the same `fm.actions.run_in_terminal = ...` monkeypatch convention
`test_shell_integration.py` already uses for its own not-yet-released
primitive. `test_...without_quadraui_support...` below covers today's
actual fallback, against the real installed `quadraui`, which has no such
methods at all.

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
    theme lookup no released quadraui exposes yet."""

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


def test_icon_grid_render_pass_never_calls_the_icon_service(sample_tree):
    """The render-only pass (`resolve=False`) never touches `IconService`
    at all, even with a real icon available and `native_icons` on: a cache
    miss is queued, answered with the codicon-only fallback, and left for
    an explicit `resolve_pending` call -- never one made from inside a
    render -- to actually fetch. This is the reentrant-borrow hazard a
    synchronous call from here would hit once a backend actually
    implements `icon_for_path`/`thumbnail_for_path`."""
    fm = FileManager(sample_tree, width=120, height=30)
    stub = _StubIconService()
    fm.icon_cache = IconCache(stub)
    fm.native_icons = True

    items = _icons_grid_items(fm, resolve=False)

    readme = _item_for(items, "readme.txt")
    assert "image" not in readme
    assert stub.icon_calls == []  # queued, not fetched, during the render-only pass

    assert fm.icon_cache.resolve_pending() is True
    assert stub.icon_calls  # now actually fetched
    assert fm.icon_cache.resolve_pending() is False  # nothing left queued


def test_after_event_never_resolves_a_queued_icon(sample_tree):
    """`FileManager._after_event` runs after every dispatched event, but
    deliberately never calls `icon_cache.resolve_pending` itself: that
    would be a call into `qui` from handler context, the reentrant-borrow
    hazard `app.py`'s own module doc forbids (`icons.py`'s own module doc
    has the full story -- there is no safe call site for it yet). A queued
    miss stays queued until something outside this app's own dispatch
    (today, only a test) calls `resolve_pending` directly."""
    fm = FileManager(sample_tree, width=120, height=30)
    stub = _StubIconService()
    fm.icon_cache = IconCache(stub)
    fm.native_icons = True
    _icons_grid_items(fm, resolve=False)  # queues readme.txt/alpha's own icon misses
    assert stub.icon_calls == []

    fm.step({"MenuActivated": MENU_VIEW_ICONS_ID})  # any dispatched event runs `_after_event`; idempotent, already "as Icons"

    assert stub.icon_calls == []  # still queued: _after_event never drains it
    assert fm.icon_cache.resolve_pending() is True  # only an explicit call does
    assert stub.icon_calls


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


def test_icon_cache_against_the_real_installed_quadraui_returns_none(sample_tree):
    """Today's actual fallback (no stub): `_BackendIconService` probes a
    real `qui` handle for `icon_for_path`/`thumbnail_for_path`, finds
    neither, and returns `None` -- never raises `AttributeError` into the
    render path."""
    fm = FileManager(sample_tree, width=120, height=30)
    assert isinstance(fm.icon_cache, IconCache)
    assert isinstance(fm.icon_cache._service, _BackendIconService)
    some_file = fm._visible_children(fm.cursor)[0]

    assert fm.icon_cache.icon_for(some_file) is None
    assert fm.icon_cache.thumbnail_for(some_file) is None

    fm.native_icons = True  # even with the native caps flag on
    items = _icons_grid_items(fm)
    assert all("image" not in item for item in items if not item["id"].endswith("photo.png"))
