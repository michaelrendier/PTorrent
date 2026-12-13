"""install.py against a throwaway HOME: folders, modes, the unit, and that an old unit is kept, never deleted. systemctl is not run."""
import os
import stat
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import install  # noqa: E402


def run(home, **kw):
    out = []
    install.apply(str(home), python="/repo/.venv/bin/python", web="/repo/releases/web", systemctl=False, log=out.append, **kw)
    return out


def test_makes_folders_and_unit(tmp_path):
    run(tmp_path)
    for d in (".ptorrent", "Downloads/PTorrent", "Downloads/PTorrent/seeds", ".config/ptorrent"):
        assert (tmp_path / d).is_dir(), d
    assert stat.S_IMODE((tmp_path / ".config/ptorrent").stat().st_mode) == 0o700
    u = (tmp_path / ".config/systemd/user/ptorrentd.service").read_text()
    assert "ExecStart=/repo/.venv/bin/python -m ptorrentd --engine %h/.ptorrent --port 8801" in u
    assert "--keep-token" in u and "PTOL_MAIL_FROM" not in u and "michaelrendier" not in u


def test_second_run_changes_nothing(tmp_path):
    run(tmp_path)
    out = run(tmp_path)
    assert any(l.startswith("unit unchanged") for l in out)
    assert not list((tmp_path / ".config/systemd/user").glob("*.bak-*"))


def test_different_unit_is_kept_not_deleted(tmp_path):
    unit = tmp_path / ".config/systemd/user/ptorrentd.service"
    unit.parent.mkdir(parents=True)
    unit.write_text("[Service]\nExecStart=/old\n")
    run(tmp_path)
    baks = list(unit.parent.glob("ptorrentd.service.bak-*"))
    assert len(baks) == 1 and "/old" in baks[0].read_text()
    assert "/repo/.venv/bin/python" in unit.read_text()


def test_existing_engine_dir_content_untouched(tmp_path):
    (tmp_path / ".ptorrent").mkdir()
    (tmp_path / ".ptorrent/ptorrent.db").write_text("keep")
    run(tmp_path)
    assert (tmp_path / ".ptorrent/ptorrent.db").read_text() == "keep"


def test_dry_run_writes_nothing(tmp_path):
    run(tmp_path, dry_run=True)
    assert not any(tmp_path.iterdir())
