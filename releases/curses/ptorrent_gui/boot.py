"""Finding a daemon, and (option C, decided with Cody 2026-12-13) offering to start one when none answers.

The curses face is a client of ``ptorrentd``. It never holds an ``Engine``: two engines on one engine directory must never run at once. If no daemon answers it offers:

  * **service**: start the systemd user unit ``ptorrentd`` if it is installed but stopped;
  * **seat**: install it as a systemd user service (folders, unit, enable and start): what ``releases/linux-pyqt6/install.py`` does, without any desktop entries;
  * **private**: start ``python -m ptorrentd`` as a detached child with the same arguments the unit uses (same port, same token file), recorded in
    ``~/.config/ptorrent/curses-private.json`` so the next terminal reuses it; on quit the face asks whether to stop it (stopping ends seeding).

It refuses (and says why) when a daemon answers but rejects the token, or when the port is held by something that is not ptorrentd.
Everything that touches the system takes an injectable ``run`` / ``which`` / ``spawn`` so the logic is tested without starting anything.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import time

from .daemon import Daemon

HERE = os.path.dirname(os.path.abspath(__file__))
REPO_WEB = os.path.normpath(os.path.join(HERE, "..", "..", "web"))
REPO_ROOT = os.path.normpath(os.path.join(HERE, "..", "..", ".."))
PRIVATE_INFO = os.path.expanduser("~/.config/ptorrent/curses-private.json")
UNIT = "ptorrentd"
MODES = ("ask", "service", "seat", "private", "no")

UNIT_TEMPLATE = """[Unit]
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


class BootError(Exception):
    pass


def daemon_python(repo_root: str = REPO_ROOT, run=subprocess.run) -> str | None:
    """A Python that can import cherrypy (the daemon's only heavy dependency): the repo's own .venv first, then the running interpreter."""
    for py in (os.path.join(repo_root, ".venv", "bin", "python"), sys.executable):
        if py and os.path.exists(py):
            try:
                if run([py, "-c", "import cherrypy, ptorrent_core"], capture_output=True, timeout=30).returncode == 0:
                    return py
            except Exception:  # noqa: BLE001
                continue
    return None


def port_of(base: str) -> int:
    from urllib.parse import urlsplit
    return urlsplit(base).port or 8801


def free_port(preferred: int) -> int:
    for p in (preferred, 0):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", p))
            return s.getsockname()[1]
        except OSError:
            continue
        finally:
            s.close()
    return preferred


def unit_path(home: str) -> str:
    return os.path.join(home, ".config", "systemd", "user", UNIT + ".service")


def systemd_state(run=subprocess.run, which=shutil.which) -> str:
    """'active', 'inactive', 'not-installed' or 'no-systemd' for the user unit."""
    if not which("systemctl"):
        return "no-systemd"
    try:
        r = run(["systemctl", "--user", "is-active", UNIT], capture_output=True, text=True, timeout=15)
        out = (r.stdout or "").strip()
        if out == "active":
            return "active"
        r2 = run(["systemctl", "--user", "cat", UNIT], capture_output=True, text=True, timeout=15)
        return "inactive" if r2.returncode == 0 else "not-installed"
    except Exception:  # noqa: BLE001
        return "no-systemd"


def seat(home: str, port: int, python: str, web: str = REPO_WEB, run=subprocess.run, dry_run: bool = False) -> list[str]:
    """Folders + the user unit + ``systemctl --user daemon-reload`` and ``enable --now``. Returns the lines to show. An existing, different unit is kept as ``.bak-<time>``."""
    log: list[str] = []
    for d, mode in ((".ptorrent", 0o755), ("Downloads/PTorrent", 0o755), ("Downloads/PTorrent/seeds", 0o755), (".config/ptorrent", 0o700)):
        path = os.path.join(home, d)
        had = os.path.isdir(path)
        log.append(("exists  " if had else "make    ") + path)
        if not dry_run:
            os.makedirs(path, exist_ok=True)
            if d == ".config/ptorrent":
                os.chmod(path, mode)
    text = UNIT_TEMPLATE.format(port=port, web=web, python=python)
    up = unit_path(home)
    old = open(up).read() if os.path.exists(up) else None
    if old == text:
        log.append("unit unchanged " + up)
    else:
        if old is not None:
            bak = f"{up}.bak-{time.strftime('%Y%m%d-%H%M%S')}"
            log.append("kept the old unit as " + bak)
            if not dry_run:
                shutil.copy2(up, bak)
        log.append("wrote unit " + up)
        if not dry_run:
            os.makedirs(os.path.dirname(up), exist_ok=True)
            with open(up, "w") as f:
                f.write(text)
    if not dry_run:
        for cmd in (["systemctl", "--user", "daemon-reload"], ["systemctl", "--user", "enable", "--now", UNIT]):
            r = run(cmd, capture_output=True, text=True, timeout=60)
            log.append(f"{' '.join(cmd)} -> {r.returncode} {(r.stderr or '').strip()}")
            if r.returncode:
                raise BootError(f"{' '.join(cmd)} failed: {(r.stderr or '').strip()}")
    return log


def start_service(run=subprocess.run) -> None:
    r = run(["systemctl", "--user", "start", UNIT], capture_output=True, text=True, timeout=60)
    if r.returncode:
        raise BootError(f"systemctl --user start {UNIT} failed: {(r.stderr or '').strip()}")


def private_info() -> dict | None:
    try:
        with open(PRIVATE_INFO, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) and isinstance(d.get("pid"), int) else None
    except (OSError, ValueError):
        return None


def pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def start_private(engine_dir: str, port: int, token_file: str, python: str, web: str = REPO_WEB, create: bool = False,
                  spawn=subprocess.Popen, info_path: str | None = None, log_path: str | None = None) -> dict:
    """Start ``ptorrentd`` as a detached child (it outlives this terminal) and record it. Returns the info dict (pid, port, token_file, engine, base)."""
    engine_dir, token_file = os.path.expanduser(engine_dir), os.path.expanduser(token_file)
    os.makedirs(os.path.dirname(token_file), mode=0o700, exist_ok=True)
    cmd = [python, "-m", "ptorrentd", "--engine", engine_dir, "--port", str(port), "--token-file", token_file, "--keep-token",
           "--ptorrent-dir", os.path.expanduser("~/Downloads/PTorrent"), "--download-dir", os.path.expanduser("~/Downloads/PTorrent")]
    if create:
        cmd.append("--create-dir")
    log = open(log_path or os.path.expanduser("~/.config/ptorrent/curses-private.log"), "ab")
    proc = spawn(cmd, cwd=web, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
    info = {"pid": proc.pid, "port": port, "token_file": token_file, "engine": engine_dir, "base": f"http://127.0.0.1:{port}", "started": time.strftime("%Y-%m-%dT%H:%M:%S")}
    path = info_path or PRIVATE_INFO
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(info, f)
    os.chmod(path, 0o600)
    return info


def stop_private(info: dict, wait_s: float = 8.0, kill=os.kill, alive=None, sleep=time.sleep) -> bool:
    """SIGTERM the private daemon and wait. True if it is gone. Only ever the one this face recorded (``info['pid']``). ``kill``/``alive``/``sleep`` are injectable."""
    alive = alive or pid_alive
    pid = info.get("pid")
    if not isinstance(pid, int) or not alive(pid):
        return True
    try:
        kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        return True
    end = time.monotonic() + wait_s
    while time.monotonic() < end:
        if not alive(pid):
            return True
        sleep(0.1)
    return not alive(pid)


def wait_for(d: Daemon, seconds: float = 30.0) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if d.probe() == "ok":
            return True
        time.sleep(0.5)
    return False


def explain_down(d: Daemon, state: str) -> str:
    return f"No daemon answers at {d.base}. The systemd user unit is {state}."


class Outcome:
    """What :func:`ensure` did: ``daemon`` (or None), ``started`` ('service'|'seat'|'private'|None), ``info`` for a private one, ``reason`` when it gave up."""

    def __init__(self, daemon=None, started=None, info=None, reason=""):
        self.daemon, self.started, self.info, self.reason = daemon, started, info, reason


def ensure(d: Daemon, mode: str = "ask", choose=None, say=print, home: str | None = None, engine_dir: str = "~/.ptorrent",
           run=subprocess.run, which=shutil.which, spawn=subprocess.Popen, python: str | None = None, web: str = REPO_WEB, wait: float = 30.0) -> Outcome:
    """Make sure ``d`` answers. ``choose(title, text, options) -> index|None`` asks the user (None = cancelled); ``mode`` pre-answers it for non-interactive use."""
    home = home or os.path.expanduser("~")
    p = d.probe()
    if p == "ok":
        return Outcome(d)
    if p == "unauthorized":
        return Outcome(reason=f"A daemon answers at {d.base} but refuses this token ({d.token_file}). Set PTORRENT_TOKEN or --token-file to the token of that daemon. Nothing was started.")
    # a private daemon recorded by an earlier terminal?
    info = private_info()
    if info and pid_alive(info["pid"]):
        d2 = Daemon(info["base"], token_file=info["token_file"])
        if wait_for(d2, 5):
            return Outcome(d2, "private", info)
    state = systemd_state(run, which)
    py = python or daemon_python(run=run)
    port = port_of(d.base)
    opts = []
    if state == "inactive":
        opts.append(("service", f"Start the installed service (systemctl --user start {UNIT})"))
    if state in ("not-installed", "inactive") and py:
        opts.append(("seat", "Install it as a systemd user service and start it (it then runs at every login)"))
    if py:
        opts.append(("private", "Start a private daemon now (a detached child process; it keeps running when this terminal closes)"))
    if not opts:
        why = "no Python with cherrypy was found: install the requirements (`pip install -r requirements.txt` in the repository's .venv)" if py is None else "no way to start it here"
        return Outcome(reason=explain_down(d, state) + " " + why)
    chosen = mode
    if mode == "no":
        return Outcome(reason=explain_down(d, state) + " (--start-daemon no)")
    if mode == "ask":
        i = choose(explain_down(d, state), "Start one?", [t for _, t in opts] + ["Quit"]) if choose else None
        if i is None or i >= len(opts):
            return Outcome(reason="cancelled")
        chosen = opts[i][0]
    elif chosen not in [k for k, _ in opts]:
        return Outcome(reason=f"--start-daemon {chosen} is not possible here (options: {', '.join(k for k, _ in opts) or 'none'})")
    try:
        if chosen == "service":
            start_service(run)
        elif chosen == "seat":
            for line in seat(home, port, py, web, run):
                say(line)
        elif chosen == "private":
            eng = os.path.expanduser(engine_dir)
            create = not os.path.isdir(eng)
            if create and choose is not None and mode == "ask":
                if choose(f"Create {eng}?", "The engine directory does not exist; the daemon needs it for settings, keys and the chain.", ["Create it", "Quit"]) != 0:
                    return Outcome(reason="cancelled")
            port = free_port(port)
            info = start_private(eng, port, d.token_file, py, web, create=create, spawn=spawn)
            d = Daemon(info["base"], token_file=info["token_file"])
            if not wait_for(d, wait):
                return Outcome(reason=f"the private daemon (pid {info['pid']}) did not answer within {int(wait)} s: see ~/.config/ptorrent/curses-private.log", info=info, started="private")
            return Outcome(d, "private", info)
    except BootError as ex:
        return Outcome(reason=str(ex))
    if not wait_for(d, wait):
        return Outcome(reason=f"started ({chosen}) but the daemon did not answer within {int(wait)} s: journalctl --user -u {UNIT}")
    return Outcome(d, chosen)
