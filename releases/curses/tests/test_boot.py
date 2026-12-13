"""Option C: find a daemon, or offer to start one. Everything that would change the system (systemctl, spawning, signalling) is injected and FAKED here: the logic
is tested, nothing is started or killed. (A real end-to-end private start is a manual check, listed in releases/curses/BRANCH.md.)"""
import json
import os
import subprocess

import pytest

from conftest import free_port
from ptorrent_gui import boot
from ptorrent_gui.daemon import Daemon


class Run:
    """A fake subprocess.run: records commands, answers from a table of (command prefix -> (returncode, stdout, stderr))."""

    def __init__(self, table=None):
        self.cmds, self.table = [], table or {}

    def __call__(self, cmd, **kw):
        self.cmds.append(list(cmd))
        for k, (rc, out, err) in self.table.items():
            if " ".join(cmd).startswith(k):
                return subprocess.CompletedProcess(cmd, rc, out, err)
        return subprocess.CompletedProcess(cmd, 0, "", "")


def which_yes(_): return "/usr/bin/systemctl"
def which_no(_): return None


def down_daemon():
    return Daemon(f"http://127.0.0.1:{free_port()}", token="t" * 43)


def test_the_unit_text_uses_the_given_paths_and_no_dev_extras():
    u = boot.UNIT_TEMPLATE.format(port=8801, web="/repo/releases/web", python="/repo/.venv/bin/python")
    assert "ExecStart=/repo/.venv/bin/python -m ptorrentd --engine %h/.ptorrent --port 8801" in u and "--keep-token" in u
    assert "PTOL_MAIL_FROM" not in u and "WantedBy=default.target" in u


def test_systemd_state_reads_the_unit():
    assert boot.systemd_state(Run({"systemctl --user is-active": (0, "active\n", "")}), which_yes) == "active"
    assert boot.systemd_state(Run({"systemctl --user is-active": (3, "inactive\n", ""), "systemctl --user cat": (0, "[Unit]", "")}), which_yes) == "inactive"
    assert boot.systemd_state(Run({"systemctl --user is-active": (4, "", ""), "systemctl --user cat": (1, "", "no such unit")}), which_yes) == "not-installed"
    assert boot.systemd_state(Run(), which_no) == "no-systemd"


def test_seat_makes_folders_and_the_unit_keeps_an_old_unit_and_runs_systemctl(tmp_path):
    run = Run()
    log = boot.seat(str(tmp_path), 8801, "/py", "/web", run)
    for d in (".ptorrent", "Downloads/PTorrent/seeds", ".config/ptorrent"):
        assert (tmp_path / d).is_dir()
    assert oct((tmp_path / ".config/ptorrent").stat().st_mode & 0o777) == "0o700"
    assert ["systemctl", "--user", "enable", "--now", "ptorrentd"] in run.cmds and any("wrote unit" in l for l in log)
    up = tmp_path / ".config/systemd/user/ptorrentd.service"
    up.write_text("[Service]\nExecStart=/old\n")
    boot.seat(str(tmp_path), 8801, "/py", "/web", Run())
    assert len(list(up.parent.glob("ptorrentd.service.bak-*"))) == 1 and "/old" not in up.read_text()
    assert any("unit unchanged" in l for l in boot.seat(str(tmp_path), 8801, "/py", "/web", Run()))


def test_seat_refuses_to_pretend_when_systemctl_fails(tmp_path):
    with pytest.raises(boot.BootError, match="daemon-reload failed"):
        boot.seat(str(tmp_path), 8801, "/py", "/web", Run({"systemctl --user daemon-reload": (1, "", "no bus")}))


def test_seat_dry_run_writes_nothing(tmp_path):
    boot.seat(str(tmp_path / "h"), 8801, "/py", "/web", Run(), dry_run=True)
    assert not (tmp_path / "h").exists()


def test_a_running_daemon_is_just_used(daemon):
    o = boot.ensure(daemon, mode="no")
    assert o.daemon is daemon and o.started is None


def test_a_daemon_that_refuses_the_token_is_never_replaced(daemon):
    o = boot.ensure(Daemon(daemon.base, token="x" * 43), mode="private")
    assert o.daemon is None and "refuses this token" in o.reason and "Nothing was started" in o.reason


def test_mode_no_cancel_and_no_python_give_reasons(monkeypatch, tmp_path):
    monkeypatch.setattr(boot, "PRIVATE_INFO", str(tmp_path / "none.json"))
    d = down_daemon()
    assert "(--start-daemon no)" in boot.ensure(d, mode="no", run=Run(), which=which_no, python="/py").reason
    o = boot.ensure(d, mode="ask", choose=lambda *a: None, run=Run(), which=which_no, python="/py")
    assert o.daemon is None and o.reason == "cancelled"
    monkeypatch.setattr(boot, "daemon_python", lambda **k: None)
    o = boot.ensure(d, mode="private", run=Run(), which=which_no)
    assert o.daemon is None and "requirements" in o.reason


def test_the_offer_lists_what_is_possible_and_the_choice_is_obeyed(monkeypatch, tmp_path):
    monkeypatch.setattr(boot, "PRIVATE_INFO", str(tmp_path / "none.json"))
    seen = {}

    def choose(title, text, options):
        seen["options"] = options
        return 0
    run = Run({"systemctl --user is-active": (3, "inactive\n", ""), "systemctl --user cat": (0, "[Unit]", ""), "systemctl --user start": (0, "", "")})
    monkeypatch.setattr(boot, "wait_for", lambda *a, **k: False)               # nothing will answer: we only look at what was asked and run
    o = boot.ensure(down_daemon(), mode="ask", choose=choose, run=run, which=which_yes, python="/py", wait=0.1)
    assert seen["options"][0].startswith("Start the installed service") and seen["options"][-1] == "Quit" and len(seen["options"]) == 4
    assert ["systemctl", "--user", "start", "ptorrentd"] in run.cmds
    assert o.daemon is None and "did not answer" in o.reason                    # started, but nothing answered: said, not hidden


def test_a_forced_mode_that_is_not_possible_says_so(monkeypatch, tmp_path):
    monkeypatch.setattr(boot, "PRIVATE_INFO", str(tmp_path / "none.json"))
    run = Run({"systemctl --user is-active": (3, "inactive", ""), "systemctl --user cat": (1, "", "")})
    o = boot.ensure(down_daemon(), mode="service", run=run, which=which_yes, python="/py")
    assert o.daemon is None and "not possible here" in o.reason


class FakeProc:
    pid = 424242


def test_private_start_builds_the_units_command_and_records_it(tmp_path):
    seen = {}

    def spawn(cmd, **kw):
        seen["cmd"], seen["kw"] = cmd, kw
        return FakeProc()
    info = boot.start_private(str(tmp_path / "eng"), 8801, str(tmp_path / "cfg" / "token"), "/py", "/web", create=True, spawn=spawn,
                              info_path=str(tmp_path / "p.json"), log_path=str(tmp_path / "log"))
    cmd = seen["cmd"]
    assert cmd[:3] == ["/py", "-m", "ptorrentd"] and "--keep-token" in cmd and "--create-dir" in cmd
    assert cmd[cmd.index("--port") + 1] == "8801" and cmd[cmd.index("--token-file") + 1] == str(tmp_path / "cfg" / "token")
    assert seen["kw"]["cwd"] == "/web" and seen["kw"]["start_new_session"] is True and seen["kw"]["stdin"] == subprocess.DEVNULL     # detached: it outlives this terminal
    rec = json.load(open(tmp_path / "p.json"))
    assert rec["pid"] == 424242 and rec["base"] == "http://127.0.0.1:8801" and info == rec
    assert oct(os.stat(tmp_path / "p.json").st_mode & 0o777) == "0o600" and oct(os.stat(tmp_path / "cfg").st_mode & 0o777) == "0o700"
    assert "--create-dir" not in boot_cmd(tmp_path, spawn_collect=True)


def boot_cmd(tmp_path, spawn_collect=False):
    seen = {}
    boot.start_private(str(tmp_path / "e2"), 8802, str(tmp_path / "cfg" / "token"), "/py", "/web", create=False, spawn=lambda c, **k: (seen.update(cmd=c), FakeProc())[1],
                       info_path=str(tmp_path / "p2.json"), log_path=str(tmp_path / "log2"))
    return seen["cmd"]


def test_stop_private_signals_only_the_recorded_pid_and_waits():
    sent, state = [], {"alive": True, "n": 0}

    def alive(pid):
        state["n"] += 1
        return state["alive"] and state["n"] < 4                                  # it exits a moment after the signal
    assert boot.stop_private({"pid": 4242}, 5, kill=lambda p, s: sent.append((p, s)), alive=alive, sleep=lambda s: None) is True
    assert [p for p, _ in sent] == [4242] and sent[0][1] == boot.signal.SIGTERM
    sent.clear()
    assert boot.stop_private({"pid": 4242}, 0.01, kill=lambda p, s: sent.append(p), alive=lambda p: True, sleep=lambda s: None) is False       # it will not die: reported
    assert boot.stop_private({"pid": 4242}, 1, kill=lambda p, s: sent.append(p), alive=lambda p: False) is True and sent == [4242]       # already gone: no signal sent
    assert boot.stop_private({}, 1, kill=lambda p, s: sent.append("never")) is True and "never" not in sent
    assert boot.stop_private({"pid": "nope"}, 1, kill=lambda p, s: sent.append("never")) is True


def test_a_recorded_private_daemon_is_reused_by_the_next_terminal(monkeypatch, tmp_path, daemon):
    p = tmp_path / "private.json"
    tf = tmp_path / "tok"
    tf.write_text(daemon.token)
    p.write_text(json.dumps({"pid": os.getpid(), "port": 1, "token_file": str(tf), "engine": "x", "base": daemon.base}))   # a live pid (ours) and a daemon that answers
    monkeypatch.setattr(boot, "PRIVATE_INFO", str(p))
    o = boot.ensure(down_daemon(), mode="no", run=Run(), which=which_no)
    assert o.daemon is not None and o.started == "private" and o.daemon.base == daemon.base
    p.write_text(json.dumps({"pid": 2 ** 22 + 12345, "port": 1, "token_file": str(tf), "engine": "x", "base": daemon.base}))        # a recorded pid that is gone: not reused
    assert boot.ensure(down_daemon(), mode="no", run=Run(), which=which_no).daemon is None
