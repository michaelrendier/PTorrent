"""The setup wizard, server side (ptorrentd/wizard.py): Tailscale status and ping (read-only, injectable), address checks, probing the primary machine, the saved choice."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrentd import wizard as W  # noqa: E402

STATUS = {"BackendState": "Running",
          "Self": {"HostName": "yoga", "DNSName": "yoga.tail1234.ts.net.", "TailscaleIPs": ["100.127.152.4", "fd7a:115c:a1e0::5701:98f1"]},
          "Peer": {"nodekey:abc": {"HostName": "x1-carbon", "DNSName": "x1-carbon.tail1234.ts.net.", "TailscaleIPs": ["100.111.56.63"], "Online": True, "OS": "linux"},
                   "nodekey:def": {"HostName": "phone", "DNSName": "phone.tail1234.ts.net.", "TailscaleIPs": ["100.90.1.2"], "Online": False, "OS": "android"}}}


def have(_): return "/usr/bin/tailscale"
def missing(_): return None


def test_status_when_not_installed_and_when_running():
    s = W.tailscale_status(which=missing); assert s == {"installed": False, "state": "NotInstalled", "running": False, "self": None, "peers": []}
    s = W.tailscale_status(runner=lambda c: (0, json.dumps(STATUS), ""), which=have)
    assert s["installed"] and s["running"] and s["self"] == {"name": "yoga.tail1234.ts.net", "short": "yoga", "ip4": "100.127.152.4", "ip6": "fd7a:115c:a1e0::5701:98f1"}
    assert [p["short"] for p in s["peers"]] == ["x1-carbon", "phone"] and s["peers"][0]["online"] and s["peers"][0]["ip4"] == "100.111.56.63"      # online first


def test_status_never_raises_on_garbage_or_logged_out():
    assert W.tailscale_status(runner=lambda c: (1, "not json", ""), which=have)["state"] == "Unknown"
    s = W.tailscale_status(runner=lambda c: (0, json.dumps({"BackendState": "NeedsLogin"}), ""), which=have)
    assert s["installed"] and not s["running"] and s["state"] == "NeedsLogin" and s["self"] is None
    def boom(c): raise OSError("x")
    assert W.tailscale_status(runner=boom, which=have)["state"] == "Unknown"


def test_status_survives_tailscaled_that_has_no_addresses_yet():
    """Found 2026-12-12 in the journal: tailscaled still starting reports "TailscaleIPs": null; the daemon crashed at boot with TypeError until systemd restarted it."""
    early = {"BackendState": "Starting", "Self": {"HostName": "yoga", "DNSName": "yoga.tail1234.ts.net.", "TailscaleIPs": None},
             "Peer": {"nodekey:abc": {"HostName": "x1", "TailscaleIPs": None, "Online": False}}}
    s = W.tailscale_status(runner=lambda c: (0, json.dumps(early), ""), which=have)
    assert s["installed"] and not s["running"] and s["self"]["ip4"] == "" and s["peers"][0]["ip4"] == ""


def test_the_only_commands_run_are_status_and_ping_without_a_shell():
    seen = []
    W.tailscale_status(runner=lambda c: (seen.append(c), (0, "{}", ""))[1], which=have)
    W.tailscale_ping("x1-carbon", runner=lambda c: (seen.append(c), (0, "pong from x1-carbon (100.111.56.63) via DERP(sea) in 58ms", ""))[1], which=have)
    assert seen[0] == ["tailscale", "status", "--json"] and seen[1][:2] == ["tailscale", "ping"] and seen[1][-1] == "x1-carbon" and all(isinstance(x, list) for x in seen)


@pytest.mark.parametrize("bad", ["", " ", None, 5, "a b", "x;rm -rf /", "$(id)", "-c", "--help", "a" * 300, "host\nname", "a`b`"])
def test_ping_targets_are_validated(bad):
    with pytest.raises(W.WizardError):
        W.tailscale_ping(bad, runner=lambda c: (0, "", ""), which=have)


def test_ping_result_reads_direct_or_relay_and_failure():
    d = W.tailscale_ping("100.111.56.63", runner=lambda c: (0, "pong from x1 (100.111.56.63) via DERP(sea) in 58ms\npong from x1 (100.111.56.63) via [2601::1]:41641 in 40ms", ""), which=have)
    assert d["ok"] and d["pongs"] == 2 and d["best_ms"] == 40.0 and d["path"] == "direct"
    d = W.tailscale_ping("x1", runner=lambda c: (0, "pong from x1 (100.1.1.1) via DERP(sea) in 90ms", ""), which=have); assert d["path"] == "relay"
    d = W.tailscale_ping("x1", runner=lambda c: (1, "", "no matching peer"), which=have); assert not d["ok"] and "no matching peer" in d["detail"]
    with pytest.raises(W.WizardError) as e: W.tailscale_ping("x1", which=missing)
    assert e.value.status == 409


def res(ip): return lambda host, port: [(2, 1, 6, "", (ip, 0))]


@pytest.mark.parametrize("addr,ok", [("100.127.152.4", True), ("http://100.111.56.63:8801/", True), ("192.168.1.5", True), ("127.0.0.1:8801", True), ("[fd7a:115c:a1e0::1]", True),
                                     ("8.8.8.8", False), ("http://169.254.169.254/latest/meta-data/", False), ("100.63.0.1", False), ("93.184.216.34", False), ("0.0.0.0", False), ("ftp://100.64.1.1", False),
                                     ("http://user:pw@100.64.1.1/", False), ("http://100.64.1.1/#x", False), ("", False)])
def test_addresses_must_be_the_users_own_places(addr, ok):
    if ok: assert W.check_address(addr, resolver=res("100.64.0.9"))
    else:
        with pytest.raises(W.WizardError): W.check_address(addr, resolver=res("100.64.0.9"))


def test_names_are_resolved_and_every_answer_must_be_allowed():
    assert W.check_address("yoga.tail1234.ts.net", resolver=res("100.127.152.4")) == "http://yoga.tail1234.ts.net/"
    with pytest.raises(W.WizardError) as e: W.check_address("evil.example.org", resolver=res("93.184.216.34"))
    assert e.value.status == 403
    two = lambda h, p: [(2, 1, 6, "", ("100.64.1.1", 0)), (2, 1, 6, "", ("93.184.216.34", 0))]
    with pytest.raises(W.WizardError): W.check_address("mixed.example", resolver=two)                      # one public answer is enough to refuse (rebinding trick)
    def nf(h, p): raise OSError("nope")
    with pytest.raises(W.WizardError) as e: W.check_address("nosuch", resolver=nf)
    assert e.value.status == 404


def test_check_address_normalises_to_a_directory_url():
    assert W.check_address("100.64.1.3:8801/PTorrent", resolver=res("100.64.1.3")) == "http://100.64.1.3:8801/PTorrent/"


def test_probe_recognises_a_ptorrent_page():
    ok = lambda u: (200, "<!doctype html><title>PTorrent</title>")
    p = W.probe("100.64.1.3:8801", fetch=ok, resolver=res("100.64.1.3")); assert p["reachable"] and p["ptorrent"]
    other = lambda u: (200, "<title>Router login</title>")
    p = W.probe("100.64.1.3", fetch=other, resolver=res("100.64.1.3")); assert p["reachable"] and not p["ptorrent"]
    import urllib.error
    def down(u): raise urllib.error.URLError("refused")
    p = W.probe("100.64.1.3", fetch=down, resolver=res("100.64.1.3")); assert not p["reachable"]
    with pytest.raises(W.WizardError): W.probe("8.8.8.8", fetch=ok)                                           # the daemon never fetches arbitrary internet addresses


def test_state_is_private_and_remembers_the_choice(tmp_path):
    s = W.WizardState(str(tmp_path)); assert s.read() == {"completed": False, "role": "", "finished": "", "primary_address": "", "skipped": False}
    r = s.finish("primary"); assert r["completed"] and r["role"] == "primary"
    assert oct(os.stat(s.path).st_mode & 0o777) == "0o600"
    r = s.finish("secondary", "100.127.152.4:8801", skipped=False); assert r["role"] == "secondary" and r["primary_address"] == "http://100.127.152.4:8801/"
    assert s.finish("primary", skipped=True)["completed"] is False                                            # skipping does not mark it finished
    with pytest.raises(W.WizardError): s.finish("boss")
    with pytest.raises(W.WizardError): s.finish("secondary", "8.8.8.8")
    s.reset(); assert s.read()["role"] == ""


def test_listen_setting_and_tailnet_address(tmp_path):
    n = W.NetworkSettings(str(tmp_path)); assert n.read() == {"listen_tailscale": False}
    assert n.set_listen(True) == {"listen_tailscale": True} and oct(os.stat(n.path).st_mode & 0o777) == "0o600" and n.set_listen(False) == {"listen_tailscale": False}
    up = {"running": True, "self": {"ip4": "100.127.152.4", "name": "yoga.tail1234.ts.net", "short": "yoga"}}
    assert W.tailnet_address(up)["ip4"] == "100.127.152.4" and set(W.tailnet_address(up)["names"]) == {"yoga.tail1234.ts.net", "yoga"}
    assert W.tailnet_address({"running": False, "self": up["self"]}) is None and W.tailnet_address({"running": True, "self": None}) is None
    assert W.tailnet_address({"running": True, "self": {"ip4": "8.8.8.8"}}) is None                      # never a non-tailnet address


def test_daemon_listens_on_the_tailnet_only_when_asked_and_only_there(tmp_path):
    class Srv:
        def __init__(self): self.log = []
        def subscribe(self): self.log.append("subscribe")
        def start(self): self.log.append(("start", self.socket_host, self.socket_port))
    made = []
    def factory():
        s = Srv(); made.append(s); return s
    up = {"running": True, "self": {"ip4": "100.127.152.4", "name": "yoga.t.ts.net", "short": "yoga"}}
    allowed = ["http://127.0.0.1:8801"]
    assert W.listen_on_tailnet(str(tmp_path), 8801, 4, allowed, status=up, server_factory=factory) == "" and not made      # off by default
    W.NetworkSettings(str(tmp_path)).set_listen(True)
    assert W.listen_on_tailnet(str(tmp_path), 8801, 4, allowed, status={"running": False, "self": None}, server_factory=factory) == ""     # Tailscale not running: nothing
    W.LISTENING.clear()
    assert W.listen_on_tailnet(str(tmp_path), 8801, 4, allowed, status=up, server_factory=factory) == "100.127.152.4:8801"
    assert made[0].log == ["subscribe", ("start", "100.127.152.4", 8801)] and "http://100.127.152.4:8801" in allowed and "http://yoga:8801" in allowed
    assert "0.0.0.0" not in str(made[0].socket_host)
    W.LISTENING.clear()
