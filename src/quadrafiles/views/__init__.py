"""View builders for `quadrafiles`'s single `App(view=...)` entry point.

`FileManager._render`/`_render_frame` (`app.py`) compose the whole frame
from these per-region builders every call, the way `quadraui.app.App`'s own
`view()` contract expects. Each sibling module owns one region's
descriptors, moved out of `app.py` unchanged:

- `details`: the details `data_table`, its row-selection-driven preview
  (header + content), and the sort/filter/human-readable helpers both lean
  on.
- `chrome`: the menu bar, each tab's address bar, the tab strip and the
  status bar (including its filter/rename edit-box stand-in).
- `overlays`: the payload builders behind a context menu, a tooltip and
  Get Info's/the trash confirm's tag-picker submenu -- the pieces of those
  that are pure descriptor construction, as distinct from the handler
  methods (still on `FileManager`) that decide *when* to show one.
- `sidebar`: the places sidebar's two-level `Tree` node (section headers,
  then one row per place).

A builder returns a typed `quadraui.app` node (`Split`, `StatusBar`,
`Tree`, ...) wherever one covers every field the descriptor needs, and a
raw wire dict -- `view()`'s own documented escape hatch for anywhere a
node doesn't exist or doesn't cover a needed field -- otherwise:
`data_table`, `menu_bar`, `tab_bar` and `image` have no typed node yet,
and this app's two `text_display` leaves both need `auto_scroll`/
`scroll_offset`, which the installed `quadraui.app.TextDisplay` builder
doesn't expose."""
