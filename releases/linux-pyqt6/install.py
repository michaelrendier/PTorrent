#!/usr/bin/env python3
"""Install PTorrent for one Linux user: folders, the daemon as a systemd user service, then the setup wizard on first start.

    python install.py [--dry-run] [--home DIR] [--no-systemctl] [--linger] [--port N]

What it does (all under the user's home, no root):
  1. makes ``~/.ptorrent`` (the engine), ``~/Downloads/PTorrent`` (+ ``seeds``) and ``~/.config/ptorrent`` (mode 700, holds the token file);
  2. writes ``~/.config/systemd/user/ptorrentd.service`` from this checkout's own paths (an existing, different unit is KEPT as
     ``ptorrentd.service.bak-<time>``: nothing is deleted);
  3. writes the menu entry ``~/.local/share/applications/ptorrent.desktop`` and the login entry ``~/.config/autostart/ptorrent-tray.desktop`` (the tray icon, started
     minimized, which keeps the daemon in view; ``--no-autostart`` skips it);
  4. ``systemctl --user daemon-reload`` and ``enable --now ptorrentd``;
  5. waits for the daemon to answer. The setup wizard (role, network) is the GUI's first window, a client of the daemon's ``wizard_api``.

``--linger`` also runs ``loginctl enable-linger`` so the daemon runs without a login session (a system setting, so it is opt-in).
The daemon is 127.0.0.1 only. Standard library only: runs with any python3, the daemon itself runs from the repo ``.venv``.
"""
import argparse
import os
import shutil
import subprocess
import sys
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
WEB = os.path.join(REPO, "releases", "web")
UNIT = "ptorrentd.service"
DESKTOP = """[Desktop Entry]
Type=Application
Name=PTorrent
Comment=Find, fetch, evaluate and share research datasets
Exec={python} -m ptorrent_qt{args}
Path={pkg}
Terminal=false
Categories=Network;FileTransfer;Science;
{extra}"""

TEMPLATE = """[Unit]
Description=PTorrent daemon (ptorrentd), 127.0.0.1:{port}
After=network-online.target

[Service]
WorkingDirectory={web}
ExecStart={python} -m ptorrentd --engine %h/.ptorrent --port {port} --token-file %h/.config/ptorrent/ptorrentd.token --keep-token --ptorrent-dir %h/Downloads/PTorrent --download-dir %h/Downloads/PTorrent
Restart=on-failure
RestartSec=5
MemoryMax=1G
Nice=5

[Install]
WantedBy=default.target
"""


def venv_python(repo=REPO):
    p = os.path.join(repo, ".venv", "bin", "python")
    return p if os.path.exists(p) else None


def desktop_files(home, python, pkg=HERE):
    """(path, text) of the menu entry and the login autostart entry. The autostart one opens the tray only (``--minimized``): the tray is what keeps the daemon's seeds in view."""
    return [(os.path.join(home, ".local", "share", "applications", "ptorrent.desktop"), DESKTOP.format(python=python, args="", pkg=pkg, extra="")),
            (os.path.join(home, ".config", "autostart", "ptorrent-tray.desktop"), DESKTOP.format(python=python, args=" --minimized", pkg=pkg, extra="X-GNOME-Autostart-enabled=true\n"))]


def plan(home, port=8801, python=None, web=WEB):
    """The actions, as data: folders to make and the unit text. Nothing is touched."""
    py = python or venv_python()
    return {"dirs": [(os.path.join(home, ".ptorrent"), 0o755), (os.path.join(home, "Downloads", "PTorrent"), 0o755),
                     (os.path.join(home, "Downloads", "PTorrent", "seeds"), 0o755), (os.path.join(home, ".config", "ptorrent"), 0o700)],
            "unit_path": os.path.join(home, ".config", "systemd", "user", UNIT),
            "unit": TEMPLATE.format(port=port, web=web, python=py or "PYTHON-NOT-FOUND"), "python": py,
            "desktop": desktop_files(home, py or "PYTHON-NOT-FOUND")}


def apply(home, port=8801, python=None, web=WEB, dry_run=False, systemctl=True, linger=False, autostart=True, log=print):
    p = plan(home, port, python, web)
    if not p["python"]:
        raise SystemExit("no .venv found: create it first (see INSTALL.md), the daemon runs from the repository's own virtual environment")
    done = []
    for d, mode in p["dirs"]:
        had = os.path.isdir(d)
        log(f"{'exists ' if had else 'make   '} {d}")
        if not dry_run:
            os.makedirs(d, exist_ok=True)
            if not had:
                os.chmod(d, mode)
            elif mode == 0o700:
                os.chmod(d, mode)                                   # the token folder must never be group/world readable
        done.append(d)
    up = p["unit_path"]
    old = None
    if os.path.exists(up):
        with open(up) as f:
            old = f.read()
    if old == p["unit"]:
        log(f"unit unchanged  {up}")
    else:
        if old is not None:
            bak = f"{up}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
            log(f"keep the old unit as {bak}")
            if not dry_run:
                shutil.copy2(up, bak)
        log(f"write unit      {up}")
        if not dry_run:
            os.makedirs(os.path.dirname(up), exist_ok=True)
            with open(up, "w") as f:
                f.write(p["unit"])
    for path, text in p["desktop"]:
        if os.path.basename(os.path.dirname(path)) == "autostart" and not autostart:
            continue
        same = os.path.exists(path) and open(path).read() == text
        log(f"{'unchanged' if same else 'write    '} {path}")
        if not dry_run and not same:
            if os.path.exists(path):
                shutil.copy2(path, f"{path}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with open(path, "w") as f:
                f.write(text)
    if systemctl and not dry_run:
        for cmd in (["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", "ptorrentd"]):
            r = subprocess.run(cmd, capture_output=True, text=True)
            log(f"{' '.join(cmd)} -> {r.returncode} {r.stderr.strip()}")
            if r.returncode:
                raise SystemExit(f"{' '.join(cmd)} failed: {r.stderr.strip()}")
        if linger:
            r = subprocess.run(["loginctl", "enable-linger", os.environ.get("USER", "")], capture_output=True, text=True)
            log(f"loginctl enable-linger -> {r.returncode} {r.stderr.strip()}")
        if not wait_for(port):
            raise SystemExit(f"the daemon did not answer on 127.0.0.1:{port} within 30 s: journalctl --user -u ptorrentd")
        log("daemon is answering; start the app (python -m ptorrent_qt) and the setup wizard opens on first run")
    return p


def wait_for(port, seconds=30):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2).close()
            return True
        except urllib.error.HTTPError:
            return True                                             # it answered (401/404 is an answer)
        except OSError:
            time.sleep(1)
    return False


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--home", default=os.path.expanduser("~"))
    ap.add_argument("--no-systemctl", action="store_true")
    ap.add_argument("--linger", action="store_true")
    ap.add_argument("--no-autostart", action="store_true", help="do not start the tray icon at login")
    ap.add_argument("--port", type=int, default=8801)
    a = ap.parse_args(argv)
    apply(a.home, a.port, dry_run=a.dry_run, systemctl=not a.no_systemctl, linger=a.linger, autostart=not a.no_autostart)


if __name__ == "__main__":
    main()
