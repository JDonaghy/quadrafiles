"""#91 black-box tests: per-OS delete conventions -- Explorer's own
"Delete"/"Recycle Bin" wording vs. Finder/Nautilus's own "Move to
Trash"/"Trash", and skipping the confirm dialog once Undo is a
trustworthy safety net (`ops.SKIP_DELETE_CONFIRM`). All driven headlessly
through `FileManager.step`, same as the rest of this suite (see
`conftest.py`'s module doc); the fake trash dir (`conftest._FakeTrash`,
#58) stands in for the real OS Trash/Recycle Bin.

A browsable Trash/Recycle Bin place with Put Back (this issue's other
half) needs a `list_trash()`-shaped action quadraui doesn't expose yet --
see the PR this file shipped with for that gap. Nothing here tests it."""

from conftest import activate_child as _activate_child

from quadrafiles import FileManager, ops
from quadrafiles.app import DELETE_KEY, ENTER_KEY, MENU_KEY, _key_event
from quadrafiles.views import overlays


def _open_root_tab(fm: FileManager) -> None:
    fm.step(_key_event(ENTER_KEY))


ESCAPE_KEY = {"Named": "Escape"}


def test_skip_delete_confirm_mirrors_undo_supported() -> None:
    """The issue's own rule: a host only ever skips the confirm dialog once
    Undo is a trustworthy safety net there -- `SKIP_DELETE_CONFIRM` is
    `UNDO_SUPPORTED`'s exact synonym until quadraui adds restore support on
    macOS too (JDonaghy/quadraui#3096), at which point both read `True`
    everywhere and the dialog disappears on every host, not just Windows/
    Linux."""
    assert ops.SKIP_DELETE_CONFIRM is ops.UNDO_SUPPORTED


def test_delete_on_a_simulated_macos_host_with_undo_available_skips_the_dialog(
    monkeypatch, sample_tree
):
    """On a simulated macOS host where `restore_from_trash` already works
    (the post-#3096 world `SKIP_DELETE_CONFIRM`'s own doc describes),
    Delete trashes `readme.txt` straight away -- no confirm dialog -- and
    the file actually lands in the fake trash dir (#58)."""
    monkeypatch.setattr(ops, "UNDO_SUPPORTED", True)
    monkeypatch.setattr(ops, "SKIP_DELETE_CONFIRM", True)
    fm = FileManager(sample_tree)
    _open_root_tab(fm)
    _activate_child(fm, "readme.txt")

    fm.step(_key_event(DELETE_KEY))

    screen = fm.app.screen()
    assert f"to the {ops.TRASH_NOUN}?" not in screen, "no confirm dialog should have shown"
    assert not (sample_tree / "readme.txt").exists(), "file wasn't actually trashed"
    trashed_names = [p.name for p in fm.actions._trash._dir.iterdir()]
    assert any(name.endswith("readme.txt") for name in trashed_names), trashed_names
    assert f"Moved to {ops.TRASH_NOUN}" in screen


def test_windows_wording_says_delete_and_recycle_bin(monkeypatch, sample_tree):
    """A simulated Windows host (#91): the context menu's own trash item
    reads "Delete", not "Move to Trash", and the toast/notification call
    the destination the "Recycle Bin", not the "Trash" -- Explorer's own
    words, distinct from Finder/Nautilus's."""
    monkeypatch.setattr(ops, "DELETE_VERB", "Delete")
    monkeypatch.setattr(ops, "TRASH_NOUN", "Recycle Bin")
    monkeypatch.setattr(ops, "SKIP_DELETE_CONFIRM", True)  # Windows trusts the Undo toast; macOS (the dev host) asks first
    monkeypatch.setattr(ops, "UNDO_SUPPORTED", True)
    fm = FileManager(sample_tree)
    fm.step(_key_event({"Named": "Down"}))  # cursor onto the first row (alpha)

    fm.step(_key_event(MENU_KEY))
    menu_screen = fm.app.screen()
    assert "Delete" in menu_screen
    assert "Move to Trash" not in menu_screen
    fm.step(_key_event(ESCAPE_KEY))

    fm2 = FileManager(sample_tree)
    _open_root_tab(fm2)
    _activate_child(fm2, "readme.txt")
    fm2.step(_key_event(DELETE_KEY))  # `SKIP_DELETE_CONFIRM` pinned on above -> no dialog

    toast_screen = fm2.app.screen()
    assert "Moved to Recycle Bin" in toast_screen
    assert "Moved to Trash" not in toast_screen


def test_context_menu_items_many_uses_delete_verb_for_its_own_label(monkeypatch):
    """`overlays.context_menu_items_many`'s own multi-row label (#48) picks
    the same per-OS wording a single-row menu does -- checked directly
    against the pure builder, same way `tests/test_context_menu.py` already
    covers its sibling labels, rather than driving a multi-select UI just
    for this one string."""
    monkeypatch.setattr(ops, "DELETE_VERB", "Delete")
    many = overlays.context_menu_items_many(None, [object(), object()])
    trash_item = next(item for item in many if item["id"] == "trash")
    assert trash_item["label"]["spans"][0]["text"] == "Delete 2 Items"

    monkeypatch.setattr(ops, "DELETE_VERB", "Move to Trash")
    many = overlays.context_menu_items_many(None, [object(), object()])
    trash_item = next(item for item in many if item["id"] == "trash")
    assert trash_item["label"]["spans"][0]["text"] == "Move 2 Items to Trash"
