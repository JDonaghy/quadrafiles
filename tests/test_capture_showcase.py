"""#82 black-box coverage for `scripts/capture_showcase.py`: runs the real
CLI end to end (`python capture_showcase.py --out <tmp>`), the same way a
developer regenerating `docs/showcase/` would, and checks every tour step
wrote a non-empty SVG that actually shows content from the fixed demo
folder -- not a blank or garbled frame."""

import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
SCRIPT = REPO_ROOT / "scripts" / "capture_showcase.py"

sys.path.insert(0, str(REPO_ROOT / "scripts"))
import capture_showcase as cs  # noqa: E402


def _run_cli(out_dir: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), "--out", str(out_dir)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=300,
        env={**__import__("os").environ, "PYTHONUTF8": "1"},
    )


def test_cli_writes_one_svg_per_tour_step(tmp_path):
    result = _run_cli(tmp_path)

    assert result.returncode == 0, result.stderr
    for step in cs.TOUR:
        svg_path = tmp_path / f"{step.name}.svg"
        assert svg_path.exists(), f"missing {svg_path} -- stderr:\n{result.stderr}"
        text = svg_path.read_text(encoding="utf-8")
        assert text.startswith("<svg")
        assert text.rstrip().endswith("</svg>")


def test_each_step_svg_shows_real_demo_content(tmp_path):
    """Every step's frame must name at least one real file/folder from the
    demo tree -- proof the capture painted the live app, not an empty or
    crashed one. (Not *every* name: the context-menu step's own overlay
    legitimately covers most of the grid -- see `capture_showcase._context_
    menu`'s own doc.)"""
    _run_cli(tmp_path)

    for step in cs.TOUR:
        svg_text = (tmp_path / f"{step.name}.svg").read_text(encoding="utf-8")
        shown = [name for name in cs.DEMO_NAMES if name in svg_text]
        assert shown, f"{step.name}.svg names none of {cs.DEMO_NAMES}"


def test_browse_step_shows_every_top_level_entry(tmp_path):
    """The very first, un-obscured frame is the one screenshot that should
    show the whole demo folder at a glance."""
    _run_cli(tmp_path)

    svg_text = (tmp_path / "browse.svg").read_text(encoding="utf-8")
    for name in (*cs.DEMO_FOLDER_CHILDREN, *cs.DEMO_FILES):
        assert name in svg_text, f"{name!r} missing from browse.svg"


def test_tour_neither_reads_nor_writes_the_real_settings_file(tmp_path):
    """The tour's quick-look step opens the preview pane; if that were saved
    to this machine's own settings file, the next run's browse frame would
    restore it and lose rows. A pre-seeded settings file under the config
    home is left byte-for-byte alone, and its layout is not applied."""
    import os

    config_home = tmp_path / "config"
    real_settings = config_home / "quadrafiles" / "settings.json"
    real_settings.parent.mkdir(parents=True)
    seeded = '{"preview_visible": true, "ratio": 0.6}'
    real_settings.write_text(seeded, encoding="utf-8")
    out_dir = tmp_path / "out"
    env = {
        **os.environ,
        "HOME": str(tmp_path),
        "USERPROFILE": str(tmp_path),  # Windows' home
        "XDG_CONFIG_HOME": str(config_home),
        "PYTHONUTF8": "1",
    }

    for _ in range(2):
        result = subprocess.run(
            [sys.executable, str(SCRIPT), "--out", str(out_dir)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=300,
            env=env,
        )
        assert result.returncode == 0, result.stderr

    assert real_settings.read_text(encoding="utf-8") == seeded
    svg_text = (out_dir / "browse.svg").read_text(encoding="utf-8")
    assert "No file selected." not in svg_text  # no restored preview pane
    for name in (*cs.DEMO_FOLDER_CHILDREN, *cs.DEMO_FILES):
        assert name in svg_text, f"{name!r} missing from browse.svg"


def test_quick_look_step_shows_the_previewed_files_content(tmp_path):
    """The preview pane's whole point: the selected file's own text shows up
    next to the listing, not just its name."""
    _run_cli(tmp_path)

    svg_text = (tmp_path / "quick-look.svg").read_text(encoding="utf-8")
    assert "remember the milk" in svg_text  # Notes.txt's content


def test_run_tour_is_importable_and_returns_the_written_paths(tmp_path):
    """`run_tour` is this script's own public, non-CLI entry point -- used
    directly by anything that wants the paths back without shelling out."""
    written = cs.run_tour(tmp_path, width=90, height=24)

    assert [p.name for p in written] == [f"{step.name}.svg" for step in cs.TOUR]
    for path in written:
        assert path.exists() and path.stat().st_size > 0


@pytest.mark.parametrize("name", [step.name for step in cs.TOUR])
def test_frame_to_svg_is_well_formed_xml(tmp_path, name):
    """`frame_to_svg` itself, isolated from the CLI/tour plumbing: given a
    live `QuiApp`, it returns well-formed XML -- parseable by `minidom`,
    which would reject an unescaped `<`/`&`/`>` from painted text (a
    breadcrumb's `›`, the preview header's `×`) leaking into the markup."""
    from xml.dom import minidom

    from quadraui.testing import harness

    from quadrafiles.app import FileManager

    demo_dir = tmp_path / "demo"
    demo_dir.mkdir()
    cs.build_demo_tree(demo_dir)
    fm = FileManager(demo_dir, width=90, height=24, sections=[])
    h = harness(fm.app)
    try:
        step = next(s for s in cs.TOUR if s.name == name)
        step.action(fm, h)
        svg = cs.frame_to_svg(fm.app.qui)
    finally:
        h.close()

    minidom.parseString(svg)  # raises on malformed XML
