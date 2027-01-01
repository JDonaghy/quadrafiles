"""A big folder on a slow filesystem (a Windows drive seen from WSL) is stat'ed
from a thread pool; the result must be identical to the plain loop."""

from quadrafiles import fs


def _listing(root):
    node = fs.build_root(root)
    fs.load_children(node)
    return [(c.name, c.is_dir, c.size_bytes, c.mtime, c.permissions) for c in node.children]


def test_parallel_stat_gives_the_same_listing_as_the_serial_loop(tmp_path, monkeypatch):
    for i in range(200):
        (tmp_path / f"f{i:03}.txt").write_text("x" * i)
    for i in range(10):
        (tmp_path / f"d{i}").mkdir()
    (tmp_path / "broken").symlink_to(tmp_path / "missing")

    monkeypatch.setattr(fs, "_SLOW_STAT_SECONDS", float("inf"))  # never fan out
    serial = _listing(tmp_path)
    monkeypatch.setattr(fs, "_SLOW_STAT_SECONDS", 0.0)  # always fan out
    parallel = _listing(tmp_path)

    assert parallel == serial
    assert len(serial) == 211
    assert next(row for row in serial if row[0] == "broken")[2:] == (None, None, None)
