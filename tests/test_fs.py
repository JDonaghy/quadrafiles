

def test_an_entry_that_cannot_be_stat_ed_is_listed_instead_of_crashing(tmp_path, monkeypatch):
    """WSL's /mnt/c holds files like DumpStack.log.tmp that raise
    PermissionError on stat; one such entry must not break its folder."""
    from pathlib import Path

    from quadrafiles import fs

    (tmp_path / "ok.txt").write_text("x")
    (tmp_path / "locked.sys").write_text("x")
    real = Path.is_dir

    def is_dir(self, *a, **k):
        if self.name == "locked.sys":
            raise PermissionError(13, "Permission denied")
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "is_dir", is_dir)
    root = fs.build_root(tmp_path)
    fs.load_children(root)
    assert not root.load_error
    assert {c.name for c in root.children} == {"ok.txt", "locked.sys"}
