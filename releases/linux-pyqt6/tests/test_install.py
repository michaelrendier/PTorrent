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


def test_desktop_entries_are_written_and_autostart_opens_the_tray_only(tmp_path):
    run(tmp_path)
    menu = (tmp_path / ".local/share/applications/ptorrent.desktop").read_text()
    auto = (tmp_path / ".config/autostart/ptorrent-tray.desktop").read_text()
    assert "Exec=/repo/.venv/bin/python -m ptorrent_qt\n" in menu and "--minimized" not in menu
    assert "Exec=/repo/.venv/bin/python -m ptorrent_qt --minimized\n" in auto and "X-GNOME-Autostart-enabled=true" in auto
    assert menu.startswith("[Desktop Entry]\nType=Application")


def test_no_autostart_flag_skips_only_the_login_entry(tmp_path):
    run(tmp_path, autostart=False)
    assert (tmp_path / ".local/share/applications/ptorrent.desktop").exists() and not (tmp_path / ".config/autostart").exists()


def test_a_changed_desktop_entry_is_kept_as_a_backup(tmp_path):
    run(tmp_path)
    f = tmp_path / ".local/share/applications/ptorrent.desktop"
    f.write_text("[Desktop Entry]\nName=old\n")
    run(tmp_path)
    assert len(list(f.parent.glob("ptorrent.desktop.bak-*"))) == 1 and "old" not in f.read_text()
