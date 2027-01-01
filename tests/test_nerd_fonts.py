"""Black-box coverage for nerd-font glyphs in the TUI: sidebar places paint
their plain-Unicode fallback by default and their codicon once nerd fonts
are on, and `detect_nerd_fonts` guesses from the terminal's environment
(Ghostty/kitty/WezTerm bundle the symbols) with an env override."""

from quadrafiles.app import FileManager, Place, PlaceSection, _key_event, detect_nerd_fonts


def _fm(root) -> FileManager:
    sections = [PlaceSection("Favorites", (Place("Home", root, "account", "⌂"),))]
    return FileManager(root, width=100, height=20, sections=sections)


def _sidebar_line(fm: FileManager) -> str:
    return next(line for line in fm.app.screen().splitlines() if "Home" in line)


def test_sidebar_place_paints_its_fallback_without_nerd_fonts(sample_tree):
    fm = _fm(sample_tree)
    assert "⌂ Home" in _sidebar_line(fm)


def test_sidebar_place_paints_its_codicon_with_nerd_fonts(sample_tree):
    fm = _fm(sample_tree)
    fm.set_nerd_fonts(True)
    fm.step(_key_event({"Char": "z"}))  # an unbound key: just a repaint
    line = _sidebar_line(fm)
    assert "⌂" not in line
    glyph = line[line.index("Home") - 2]
    assert 0xE000 <= ord(glyph) <= 0xF8FF, f"expected a PUA codicon glyph, got {glyph!r} in {line!r}"


def test_detect_nerd_fonts_from_the_terminal_environment():
    assert detect_nerd_fonts({"TERM_PROGRAM": "ghostty"})
    assert detect_nerd_fonts({"TERM": "xterm-kitty"})
    assert detect_nerd_fonts({"TERM_PROGRAM": "WezTerm"})
    assert detect_nerd_fonts({"GHOSTTY_RESOURCES_DIR": "/x"})
    assert not detect_nerd_fonts({"TERM_PROGRAM": "Apple_Terminal", "TERM": "xterm-256color"})


def test_detect_nerd_fonts_env_override_wins():
    assert detect_nerd_fonts({"QUADRAFILES_NERD_FONTS": "1", "TERM_PROGRAM": "Apple_Terminal"})
    assert not detect_nerd_fonts({"QUADRAFILES_NERD_FONTS": "0", "TERM_PROGRAM": "ghostty"})


def test_detect_nerd_fonts_reads_the_pre_rename_variable_as_a_fallback():
    assert detect_nerd_fonts({"QUADRAUI_FILES_NERD_FONTS": "1", "TERM_PROGRAM": "Apple_Terminal"})
    assert not detect_nerd_fonts(
        {"QUADRAFILES_NERD_FONTS": "0", "QUADRAUI_FILES_NERD_FONTS": "1", "TERM_PROGRAM": "Apple_Terminal"}
    )


def test_nerd_fonts_default_on_in_the_terminal_except_where_known_to_lack_them():
    plain = {"TERM": "xterm-256color"}
    assert detect_nerd_fonts(plain, platform="linux")  # WSL counts as Linux
    assert detect_nerd_fonts({"TERM_PROGRAM": "WindowsTerminal"}, platform="linux")
    assert not detect_nerd_fonts(plain, platform="win32")  # a native Windows console
    assert not detect_nerd_fonts({"TERM": "linux"}, platform="linux")  # the bare Linux console


def test_a_saved_choice_beats_the_default_and_the_env_var_beats_the_saved_choice():
    env = {"TERM": "xterm-256color"}
    assert not detect_nerd_fonts(env, saved=False, platform="linux")
    assert detect_nerd_fonts({"TERM": "linux"}, saved=True, platform="linux")
    assert detect_nerd_fonts({**env, "QUADRAFILES_NERD_FONTS": "1"}, saved=False, platform="linux")
    assert not detect_nerd_fonts({**env, "QUADRAFILES_NERD_FONTS": "0"}, saved=True, platform="linux")


def test_view_menu_toggle_remembers_the_choice(tmp_path):
    from quadrafiles.settings import load_settings

    path = tmp_path / "settings.json"
    fm = FileManager(tmp_path, width=100, height=20, sections=[], settings_path=path)
    assert fm._settings.nerd_fonts is None
    assert fm.nerd_fonts_wanted is False  # this headless run paints fallbacks

    fm.step({"MenuActivated": "view:nerd_fonts"})  # first use: turn them on
    assert fm._settings.nerd_fonts is True and fm.nerd_fonts_wanted is True
    assert "next time" in fm.message
    fm.step({"MenuActivated": "view:nerd_fonts"})  # ...and off again
    assert fm._settings.nerd_fonts is False
    fm._flush_settings()

    assert load_settings(path)[0].nerd_fonts is False


def test_view_menu_offers_the_toggle_in_the_terminal_but_not_on_a_native_window(tmp_path):
    from quadrafiles.views.chrome import MENU_VIEW_NERD_FONTS_ID

    def menu_ids(fm) -> list[str]:
        def find(node):
            if getattr(node, "id", None) == "fm:menubar":
                return node
            for group in node.children.values():
                for child in group if isinstance(group, list) else [group]:
                    if hasattr(child, "children") and (found := find(child)):
                        return found
            return None

        bar = find(fm._render())
        wire = bar.build(bar.id, {})["menu_bar"]["items"]
        return [i.get("id") for m in wire for i in m["submenu"]]

    fm = FileManager(tmp_path, width=100, height=20, sections=[], settings_path=tmp_path / "s.json")
    assert MENU_VIEW_NERD_FONTS_ID in menu_ids(fm)
    fm.pixel_badges = True
    assert MENU_VIEW_NERD_FONTS_ID not in menu_ids(fm)
