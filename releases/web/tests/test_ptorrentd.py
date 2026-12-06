"""ptorrentd against a real Engine in a temporary directory, called over HTTP with urllib (no network beyond 127.0.0.1).

Run from the branch root:  .venv/bin/python -m pytest releases/web/tests -q
"""
import json
import re
import os
import socket
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

import cherrypy
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))      # releases/web on the path: import ptorrentd
from ptorrentd import auth  # noqa: E402
from ptorrentd.app import build_app, configure_server  # noqa: E402

PAGES_ORIGIN = "https://michaelrendier.github.io"
MINIMAL_CORPUS = {"ptorrent_version": "1.2", "type": "corpus", "name": "Wave mechanics", "bin": "monad_waves.bin",
                  "primary_tags": ["PHYSICS"], "color": "cyan", "description": "test job, never started",
                  "crawl": {"seeds": [{"tag": "WAVES", "url": "https://en.wikipedia.org/wiki/Wave_equation"}]}}


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


@pytest.fixture(scope="module")
def server():
    port, token = _free_port(), auth.new_token()
    tmp = tempfile.mkdtemp(prefix="ptorrentd-test-")
    configure_server(port, threads=4)
    engine, _ = build_app(tmp, port, token)
    cherrypy.engine.start()
    cherrypy.engine.wait(cherrypy.engine.states.STARTED)
    yield {"base": f"http://127.0.0.1:{port}", "token": token, "engine": engine}
    cherrypy.engine.exit()


def http(srv, path, body=None, method=None, token=True, headers=None):
    h = dict(headers or {})
    if token:
        h[auth.TOKEN_HEADER] = srv["token"]
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        h["Content-Type"] = "application/json"
    req = urllib.request.Request(srv["base"] + path, data=data, headers=h, method=method)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()


def rpc(srv, method, params=None, rid=1):
    st, _, raw = http(srv, "/api/rpc", {"jsonrpc": "2.0", "id": rid, "method": method, "params": params or {}})
    assert st == 200
    return json.loads(raw)


# ── who may call ─────────────────────────────────────────────────────────────────────────────────────────────────────
def test_no_token_is_401(server):
    st, _, raw = http(server, "/api/rpc", {"jsonrpc": "2.0", "id": 1, "method": "snapshot"}, token=False)
    assert st == 401 and json.loads(raw)["error"].startswith("401")


def test_wrong_token_is_401(server):
    st, _, _ = http(server, "/api/rpc", {"jsonrpc": "2.0", "id": 1, "method": "snapshot"}, token=False,
                    headers={auth.TOKEN_HEADER: "x" * 43})
    assert st == 401


def test_foreign_origin_is_403(server):
    st, _, _ = http(server, "/api/rpc", {"jsonrpc": "2.0", "id": 1, "method": "snapshot"},
                    headers={"Origin": "https://evil.example"})
    assert st == 403


def test_pages_origin_gets_exact_cors_header(server):
    st, h, _ = http(server, "/api/rpc", {"jsonrpc": "2.0", "id": 1, "method": "snapshot"}, headers={"Origin": PAGES_ORIGIN})
    assert st == 200 and h.get("Access-Control-Allow-Origin") == PAGES_ORIGIN


def test_preflight_needs_no_token_and_runs_nothing(server):
    seq0 = server["engine"].snapshot()["events_seq"]
    st, h, _ = http(server, "/api/rpc", method="OPTIONS", token=False,
                    headers={"Origin": PAGES_ORIGIN, "Access-Control-Request-Method": "POST"})
    assert st == 204
    assert h.get("Access-Control-Allow-Private-Network") == "true"
    assert auth.TOKEN_HEADER in h.get("Access-Control-Allow-Headers", "")
    assert server["engine"].snapshot()["events_seq"] == seq0


# ── JSON-RPC over the schema ─────────────────────────────────────────────────────────────────────────────────────────
def test_snapshot_shape(server):
    r = rpc(server, "snapshot")["result"]
    assert set(r) >= {"jobs", "phonebook", "chain", "identity", "events_seq"}
    assert r["chain"]["valid"] is True


def test_every_query_method_is_reachable(server):
    from ptorrentd.app import load_schema
    m = load_schema()["x-methods"]
    no_arg_queries = [k for k, v in m.items() if not k.startswith("_") and v["kind"] == "query" and not v["params"]]
    assert no_arg_queries                                             # snapshot, config, chain_verify, wizard_questionnaire ...
    for name in no_arg_queries:
        assert "result" in rpc(server, name), name


def test_unknown_method(server):
    assert rpc(server, "rm_rf")["error"]["code"] == -32601


def test_private_attribute_is_not_a_method(server):
    assert rpc(server, "_emit", {"kind": "X", "payload": {}})["error"]["code"] == -32601


def test_bad_params_rejected_before_the_core_runs(server):
    assert rpc(server, "job", {"nope": 1})["error"]["code"] == -32602


def test_core_error_carries_its_code(server):
    e = rpc(server, "job", {"job_id": "does-not-exist"})["error"]
    assert e["code"] == -32000 and e["data"]["error"] == "E_NOTFOUND"


def test_parse_error(server):
    req = urllib.request.Request(server["base"] + "/api/rpc", data=b"{not json", method="POST",
                                 headers={auth.TOKEN_HEADER: server["token"], "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as r:
        assert json.loads(r.read())["error"]["code"] == -32700


def test_batch_and_notification(server):
    st, _, raw = http(server, "/api/rpc", [{"jsonrpc": "2.0", "id": 1, "method": "chain_verify"},
                                           {"jsonrpc": "2.0", "method": "config"},            # notification: no reply
                                           {"jsonrpc": "2.0", "id": 3, "method": "nope"}])
    out = json.loads(raw)
    assert st == 200 and [o["id"] for o in out] == [1, 3] and "error" in out[1]


def test_get_on_rpc_is_405(server):
    assert http(server, "/api/rpc")[0] == 405


# ── events (SSE), replay by seq ──────────────────────────────────────────────────────────────────────────────────────
def _sse(server, path, headers=None):
    st, h, raw = http(server, path, headers=headers)
    assert st == 200 and h["Content-Type"].startswith("text/event-stream")
    evs = []
    for block in raw.decode().split("\n\n"):
        lines = dict(l.split(": ", 1) for l in block.splitlines() if ": " in l and not l.startswith(":"))
        if "id" in lines:
            evs.append((int(lines["id"]), lines["event"], json.loads(lines["data"])))
    return evs


def test_add_emits_events_and_replay_resumes(server):
    r = rpc(server, "add", {"ptorrent": MINIMAL_CORPUS, "start": False})["result"]
    assert r["job_id"]
    evs = _sse(server, "/api/events?once=1")
    assert evs and [e[0] for e in evs] == sorted(e[0] for e in evs)              # ids strictly increasing
    assert any(kind == "JOB_ADDED" for _, kind, _ in evs)
    mid = evs[len(evs) // 2][0]
    tail = _sse(server, "/api/events?once=1", headers={"Last-Event-ID": str(mid)})
    assert [e[0] for e in tail] == [e[0] for e in evs if e[0] > mid]                # replay from seq, no gap, no repeat


def test_sse_accepts_token_in_query(server):
    st, _, _ = http(server, f"/api/events?once=1&token={server['token']}", token=False)
    assert st == 200


# ── files (Range) and selfcheck ──────────────────────────────────────────────────────────────────────────────────────
def test_files_range_206(server):
    data = bytes(range(256)) * 64
    art = server["engine"].artifacts.acquire(data, kind="test", job_id="t", producer_orcid="", file_name="blob.bin")
    st, _, raw = http(server, f"/api/files/{art.file_hash}")
    assert st == 200 and raw == data
    st, h, raw = http(server, f"/api/files/{art.file_hash}", headers={"Range": "bytes=100-199"})
    assert st == 206 and raw == data[100:200] and h["Content-Range"] == f"bytes 100-199/{len(data)}"


def test_files_unknown_is_404(server):
    assert http(server, "/api/files/" + "0" * 64)[0] == 404


@pytest.mark.parametrize("j,face", [(0.5, "half"), (2.0, "one"), (0.1, "inf"), (float("nan"), "undefined")])
def test_selfcheck_sigma_matches_core(server, j, face):
    body = {"kind": "sigma", "j": j if j == j else "nan", "face": face}
    st, _, raw = http(server, "/api/selfcheck", body)
    out = json.loads(raw)
    assert st == 200 and out["core"] == face and out["agree"] is True


def test_sse_unnamed_mode_omits_event_lines_but_keeps_kind(server):
    rpc(server, "add", {"ptorrent": dict(MINIMAL_CORPUS, name="unnamed-mode job"), "start": False})
    st, _, raw = http(server, "/api/events?once=1&named=0")
    text = raw.decode()
    assert st == 200 and "\nevent:" not in text and not text.startswith("event:")
    kinds = [json.loads(l[6:])["kind"] for l in text.splitlines() if l.startswith("data: ")]
    assert "JOB_ADDED" in kinds


# ── the seeder's profile: stays on this device, validated, per-field public flags ────────────────────────────────────
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def test_profile_roundtrip_and_public_view(server):
    doc = {"name": "Ada Researcher", "discipline": ["astronomy", "number theory"], "institution": "Example U",
           "orcid": "0000-0002-1825-0097", "emails": ["ada@example.org"], "social": ["https://github.com/ada"],
           "public": {"emails": False}}
    st, _, raw = http(server, "/api/profile", doc)
    assert st == 200 and json.loads(raw)["orcid"] == "0000-0002-1825-0097"
    st, _, raw = http(server, "/api/profile")
    assert json.loads(raw)["emails"] == ["ada@example.org"]
    st, _, raw = http(server, "/api/profile_public")
    pub = json.loads(raw)
    assert pub["name"] == "Ada Researcher" and "emails" not in pub          # the email stays on the device


@pytest.mark.parametrize("bad", [{"orcid": "0000-0002-1825-0098"}, {"emails": ["not-an-email"]},
                                 {"social": ["javascript:alert(1)"]}, {"name": "x" * 201}, {"discipline": "astronomy"}])
def test_profile_rejects_bad_input(server, bad):
    st, _, raw = http(server, "/api/profile", bad)
    assert st == 400


def test_profile_needs_the_token(server):
    assert http(server, "/api/profile", token=False)[0] == 401
    assert http(server, "/api/profile_public", token=False)[0] == 401


def test_avatar_accepts_images_only(server):
    assert http(server, "/api/avatar", method="POST", headers={"Content-Type": "application/octet-stream"})[0] in (400, 411)
    req = urllib.request.Request(server["base"] + "/api/avatar", data=b"<html>not an image</html>", method="POST",
                                 headers={auth.TOKEN_HEADER: server["token"], "Content-Type": "application/octet-stream"})
    with pytest.raises(urllib.error.HTTPError) as e:
        urllib.request.urlopen(req, timeout=10)
    assert e.value.code == 400
    req = urllib.request.Request(server["base"] + "/api/avatar", data=PNG, method="POST",
                                 headers={auth.TOKEN_HEADER: server["token"], "Content-Type": "application/octet-stream"})
    assert urllib.request.urlopen(req, timeout=10).status == 200
    st, h, raw = http(server, "/api/avatar")
    assert st == 200 and h["Content-Type"] == "image/png" and raw == PNG and h["X-Content-Type-Options"] == "nosniff"


# ── ORCID sign-in over HTTP (a fake ORCID: orcid_login._post_form is replaced; test values only, never real credentials) ──
O_CID, O_SECRET, O_REDIRECT, O_IID = "APP-TESTTESTTEST0001", "00000000-test-test-test-000000000000", "https://127.0.0.1/PTorrent", "0000-0002-1825-0097"


@pytest.fixture
def orcid(server, monkeypatch):
    from ptorrentd import orcid_login
    monkeypatch.delenv("ORCID_CLIENT_ID", raising=False)             # the developer's real credentials must never reach a test
    monkeypatch.delenv("ORCID_CLIENT_SECRET", raising=False)
    calls = []
    import fake_orcid
    sign = fake_orcid.install(monkeypatch)

    def fake_post(url, data, timeout=15.0):
        calls.append((url, dict(data)))
        return sign({"access_token": "TOKEN-MUST-NOT-LEAK", "orcid": O_IID, "name": "Josiah Carberry"}, data["client_id"])
    monkeypatch.setattr(orcid_login, "_post_form", fake_post)
    http(server, "/api/orcid_settings", method="DELETE")
    http(server, "/api/orcid_forget", {})
    return calls


def test_orcid_endpoints_need_the_token(server):
    for path in ("orcid_settings", "orcid_status", "orcid_begin", "orcid_complete", "orcid_forget"):
        assert http(server, f"/api/{path}", token=False)[0] == 401


def test_orcid_settings_roundtrip_never_returns_the_secret(server, orcid):
    st, _, raw = http(server, "/api/orcid_settings", {"client_id": O_CID, "client_secret": O_SECRET, "redirect_uri": O_REDIRECT})
    assert st == 200 and O_SECRET.encode() not in raw
    st, _, raw = http(server, "/api/orcid_settings")
    assert json.loads(raw) == {"client_id": O_CID, "secret_set": True, "redirect_uri": O_REDIRECT, "source": "settings"}
    assert O_SECRET.encode() not in raw
    assert http(server, "/api/orcid_settings", {"client_id": "bad"})[0] == 400


def test_orcid_begin_needs_settings_and_post(server, orcid):
    assert http(server, "/api/orcid_begin", {})[0] == 400
    assert http(server, "/api/orcid_begin", method="GET")[0] == 405


def test_orcid_full_sign_in_over_http(server, orcid):
    http(server, "/api/orcid_settings", {"client_id": O_CID, "client_secret": O_SECRET, "redirect_uri": O_REDIRECT})
    st, _, raw = http(server, "/api/orcid_begin", {})
    q = urllib.parse.parse_qs(urllib.parse.urlsplit(json.loads(raw)["authorize_url"]).query)
    assert st == 200 and q["redirect_uri"] == [O_REDIRECT] and O_SECRET.encode() not in raw
    state = q["state"][0]
    assert json.loads(http(server, "/api/orcid_status")[2])["state"] == "NONE"
    st, _, raw = http(server, "/api/orcid_complete", {"code": "ABC123", "state": state})
    out = json.loads(raw)
    assert st == 200 and out["state"] == "VERIFIED" and out["orcid"] == O_IID and "TOKEN-MUST-NOT-LEAK" not in raw.decode()
    assert O_SECRET not in raw.decode() and len(orcid) == 1 and "id_token" not in raw.decode()
    cur = server["engine"].identity.current()                                                         # the core checked ORCID's signature itself
    assert cur.is_verified and cur.orcid == O_IID and cur.method == "orcid_openid"
    assert json.loads(http(server, "/api/orcid_status")[2])["orcid"] == O_IID
    assert http(server, "/api/orcid_complete", {"code": "ABC123", "state": state})[0] == 400        # replay
    assert len(orcid) == 1                                                                           # ... never reached ORCID


def test_orcid_forged_state_and_junk_bodies_are_400(server, orcid):
    http(server, "/api/orcid_settings", {"client_id": O_CID, "client_secret": O_SECRET, "redirect_uri": O_REDIRECT})
    for body in ({"code": "ABC123", "state": "x" * 43}, {"code": "ABC123"}, {}, [], "text"):
        assert http(server, "/api/orcid_complete", body)[0] == 400
    assert orcid == [] and json.loads(http(server, "/api/orcid_status")[2])["state"] == "NONE"


def test_a_profile_post_cannot_make_the_identity_verified(server, orcid):
    http(server, "/api/profile", {"name": "Mallory", "orcid": O_IID, "state": "VERIFIED", "method": "orcid_oauth"})
    assert json.loads(http(server, "/api/orcid_status")[2])["state"] == "NONE"


# ── profile country (Cody 2026-11-29): an ISO 3166-1 drop-down; the Unicode flag is derived, never stored ─────────────────────────
def test_profile_country_gets_its_unicode_flag_which_is_never_stored(server):
    st, _, raw = http(server, "/api/profile", {"name": "Ada", "country": "DE"})
    got = json.loads(raw)
    assert st == 200 and got["country"] == "DE" and got["country_flag"] == "\U0001F1E9\U0001F1EA"
    stored = json.load(open(os.path.join(server["engine"].roots.base, "profile.settings"), encoding="utf-8"))
    assert stored["country"] == "DE" and "country_flag" not in stored                           # derived each time, so it can never disagree with the code
    st, _, raw = http(server, "/api/profile")
    assert json.loads(raw)["country_flag"] == "\U0001F1E9\U0001F1EA"
    http(server, "/api/profile", {"name": "Ada", "country": "JP"})
    assert json.loads(http(server, "/api/profile")[2])["country_flag"] == "\U0001F1EF\U0001F1F5"       # change the country, the flag follows


@pytest.mark.parametrize("bad", ["de", "XX", "USA", "Germany", "D", "1A"])
def test_profile_rejects_a_country_that_is_not_an_iso_code(server, bad):
    assert http(server, "/api/profile", {"name": "Ada", "country": bad})[0] == 400


def test_profile_country_is_shared_with_peers_by_default_and_can_be_hidden(server):
    http(server, "/api/profile", {"name": "Ada", "country": "NL"})
    pub = json.loads(http(server, "/api/profile_public")[2])
    assert pub["country"] == "NL" and pub["country_flag"] == "\U0001F1F3\U0001F1F1"
    http(server, "/api/profile", {"name": "Ada", "country": "NL", "public": {"country": False}})
    pub = json.loads(http(server, "/api/profile_public")[2])
    assert "country" not in pub and "country_flag" not in pub


def test_a_profile_saved_before_the_country_field_still_loads(server):
    p = os.path.join(server["engine"].roots.base, "profile.settings")
    old = json.load(open(p, encoding="utf-8")); old.pop("country", None)
    json.dump(old, open(p, "w", encoding="utf-8"))
    got = json.loads(http(server, "/api/profile")[2])
    assert got["country"] == "" and got["country_flag"] == ""


def test_the_page_country_list_is_the_cores_list():
    from ptorrent_core.countries import COUNTRIES
    js = open(os.path.join(os.path.dirname(__file__), "..", "site", "js", "countries.js"), encoding="utf-8").read()
    codes = __import__("re").search(r'CODES = "([A-Z ]+)"\.split', js).group(1).split(" ")
    assert sorted(codes) == sorted(COUNTRIES) and len(codes) == 249


# ── the .ptorrent library over HTTP ────────────────────────────────────────────────────────────────────────────────────────────────
LIB_DOC = {"ptorrent_version": "1.2", "type": "dataset", "name": "Library test", "description": "d", "color": "gold", "primary_tags": ["X"]}


def test_library_endpoints_need_the_token(server):
    for path in ("library_list", "library_file?name=x.ptorrent"):
        assert http(server, f"/api/{path}", token=False)[0] == 401
    assert http(server, "/api/library_file", {"name": "x.ptorrent", "doc": LIB_DOC}, token=False)[0] == 401


def test_library_save_open_modify_save_keeps_history(server):
    st, _, raw = http(server, "/api/library_file", {"name": "http-test.ptorrent", "doc": LIB_DOC})
    assert st == 200 and json.loads(raw)["saved"] is True
    rows = json.loads(http(server, "/api/library_list")[2])
    assert "http-test.ptorrent" in [r["name"] for r in rows["files"]] and rows["directory"].endswith("ptorrents")
    got = json.loads(http(server, "/api/library_file?name=http-test.ptorrent")[2])
    assert got["doc"] == LIB_DOC and got["valid"] is True
    assert http(server, "/api/library_file", {"name": "http-test.ptorrent", "doc": {**LIB_DOC, "name": "edited"}})[0] == 409        # no silent overwrite
    st, _, raw = http(server, "/api/library_file", {"name": "http-test.ptorrent", "doc": {**LIB_DOC, "name": "edited"}, "overwrite": True})
    out = json.loads(raw)
    assert st == 200 and out["replaced"] and os.path.exists(os.path.join(server["engine"].roots.base, "ptorrent-history", out["previous_version"]))
    assert json.loads(http(server, "/api/library_file?name=http-test.ptorrent")[2])["doc"]["name"] == "edited"


@pytest.mark.parametrize("name", ["..%2Fescape.ptorrent", "a%2Fb.ptorrent", "%2Fetc%2Fpasswd", ".hidden.ptorrent", "nodot", "x.json"])
def test_library_refuses_unsafe_names_over_http(server, name):
    assert http(server, f"/api/library_file?name={name}")[0] == 400
    decoded = urllib.parse.unquote(name)
    assert http(server, "/api/library_file", {"name": decoded, "doc": LIB_DOC})[0] == 400


def test_library_refuses_what_the_core_refuses_and_junk_bodies(server):
    assert http(server, "/api/library_file", {"name": "bad.ptorrent", "doc": {"type": "corpus", "name": "no bin"}})[0] == 400
    for body in ([], "text", {"name": "x.ptorrent"}, {"doc": LIB_DOC}):
        assert http(server, "/api/library_file", body)[0] == 400
    assert http(server, "/api/library_file?name=missing.ptorrent")[0] == 404
    assert http(server, "/api/library_file?job=nope")[0] == 404
    assert http(server, "/api/library_file", method="DELETE")[0] == 405


def test_library_lists_job_files(server):
    r = json.loads(http(server, "/api/rpc", {"jsonrpc": "2.0", "id": 1, "method": "add", "params": {"ptorrent": {**LIB_DOC, "name": "From a job"}}})[2])
    job_id = r["result"]["job_id"]
    rows = json.loads(http(server, "/api/library_list")[2])
    assert job_id in [j["job"] for j in rows["jobs"]]
    assert json.loads(http(server, f"/api/library_file?job={job_id}")[2])["doc"]["name"] == "From a job"


def test_persistent_token_is_reused_only_when_the_file_is_safe(tmp_path):
    from ptorrentd import auth
    f = tmp_path / "tok"
    t = auth.new_token(); f.write_text(t + "\n"); os.chmod(f, 0o600)
    assert auth.persistent_token(str(f)) == t                                   # ours, 0600, well formed: reused
    os.chmod(f, 0o644); assert auth.persistent_token(str(f)) != t               # readable by others: not trusted
    os.chmod(f, 0o600); f.write_text("short\n"); assert auth.persistent_token(str(f)) != "short"
    f.write_text("x" * 43 + "!"); assert auth.persistent_token(str(f)) != "x" * 43 + "!"
    os.remove(f); os.symlink(str(tmp_path / "tok2"), f); assert len(auth.persistent_token(str(f))) == 43   # a link or a missing file: fresh
    assert auth.persistent_token(str(tmp_path / "none")) != auth.persistent_token(str(tmp_path / "none"))


BASE = "https://203.0.113.9/PTorrent/"

# ── over HTTP: a device credential opens the API; the two enrolment doors need no session token; everything else still does ──


def hj(srv, path, body=None, token=None, method=None):
    s, h, b = http(srv, path, body, method=method, token=False, headers={"X-PTorrent-Token": token} if token else None)
    try: return s, json.loads(b)
    except ValueError: return s, b


def test_http_enrol_approve_and_use_a_device_credential(server):
    s, inv = hj(server, "/api/devices_api", {"action": "invite", "base": BASE}, token=server["token"]); assert s == 200 and inv["svg"].startswith("<svg")
    code = re.search(r"#enroll=([^&]+)", inv["url"]).group(1)
    assert hj(server, "/api/devices_api")[0] == 401                                              # no credential: refused
    s, r = hj(server, "/api/device_enroll", {"code": code, "name": "My phone", "kind": "phone"}); assert s == 200 and r["status"] == "pending"
    dev, tok = r["device_id"], r["token"]
    assert hj(server, "/api/devices_api", token=tok)[0] == 401                                   # pending: no access
    assert hj(server, "/api/rpc", {"jsonrpc": "2.0", "id": 1, "method": "snapshot", "params": {}}, token=tok)[0] == 401
    assert hj(server, "/api/device_enroll_status", {"id": dev, "token": tok})[1]["status"] == "pending"
    assert hj(server, "/api/device_enroll_status", {"id": dev, "token": "x" * 43})[0] == 403
    assert hj(server, "/api/devices_api", {"action": "approve", "id": dev}, token=tok)[0] == 401    # a pending device is not trusted: it cannot approve itself
    s, L = hj(server, "/api/devices_api", {"action": "approve", "id": dev}, token=server["token"]); assert s == 200 and L["you"] == "host"
    s, L = hj(server, "/api/devices_api", token=tok); assert s == 200 and L["you"] == dev
    assert hj(server, "/api/rpc", {"jsonrpc": "2.0", "id": 1, "method": "snapshot", "params": {}}, token=tok)[0] == 200
    s, _ = hj(server, "/api/devices_api", {"action": "revoke", "id": dev}, token=server["token"]); assert s == 200
    assert hj(server, "/api/devices_api", token=tok)[0] == 401                                   # revoked at once


def test_http_enrolment_doors_are_post_only_and_code_gated(server):
    assert hj(server, "/api/device_enroll", {"code": "nope" * 5, "name": "x"})[0] == 403
    assert hj(server, "/api/device_enroll", method="GET")[0] in (405, 401)
    assert hj(server, "/api/library_list")[0] == 401                                             # the exemption is exactly two paths
    assert hj(server, "/api/device_enroll/../library_list", {"a": 1})[0] in (401, 404)


def test_http_network_status_is_local_until_asked(server, monkeypatch):
    from ptorrentd import app as A
    monkeypatch.setattr(A, "detect_public_ip", lambda: "93.184.216.77")
    s, n = hj(server, "/api/network_status", token=server["token"]); assert s == 200 and n["public"] == ""    # nothing contacted yet
    s, n = hj(server, "/api/network_status", {"detect": True}, token=server["token"]); assert n["public"] == "93.184.216.77" and n["suggestions"][0] == "https://93.184.216.77/PTorrent/"


def test_profile_lives_in_the_engine_directory_and_migrates_the_old_place(tmp_path):
    from ptorrentd.profile import Profile
    png = b"\x89PNG\r\n\x1a\n" + b"x" * 40
    p = Profile(str(tmp_path)); p.save({"name": "Ada"}); p.set_avatar(png)
    assert (tmp_path / "profile.settings").is_file() and (tmp_path / "avatar.png").is_file() and not (tmp_path / "profile").exists()
    assert oct(os.stat(tmp_path / "profile.settings").st_mode & 0o777) == "0o600"
    # an engine from before: profile/profile.json + profile/avatar.png
    old = tmp_path / "old"; (old / "profile").mkdir(parents=True)
    (old / "profile" / "profile.json").write_text(json.dumps({"name": "Grace", "avatar": "avatar.png"}))
    (old / "profile" / "avatar.png").write_bytes(png)
    q = Profile(str(old))
    assert q.load()["name"] == "Grace" and q.avatar() and (old / "profile.settings").is_file() and (old / "profile" / "profile.json").exists()   # copied, old kept
    q.save({"name": "Grace H"}); assert Profile(str(old)).load()["name"] == "Grace H"
    (old / "profile" / "profile.json").write_text(json.dumps({"name": "STALE"})); assert Profile(str(old)).load()["name"] == "Grace H"           # the new file wins


def test_http_totp_setup_gates_enrolment_and_qr_endpoints(server):
    import base64, time
    from ptorrentd import totp as T
    tok = server["token"]
    s, st = hj(server, "/api/totp_api", token=tok); assert s == 200 and st["enabled"] is False
    s, inv = hj(server, "/api/devices_api", {"action": "invite", "base": BASE}, token=tok)
    assert inv["png"].startswith("data:image/png;base64,")
    png = base64.b64decode(inv["png"].split(",", 1)[1])
    req = urllib.request.Request(server["base"] + "/api/qr_decode", data=png, method="POST", headers={auth.TOKEN_HEADER: tok, "Content-Type": "application/octet-stream"})
    assert json.loads(urllib.request.urlopen(req, timeout=10).read())["text"] == inv["url"]               # the logo QR reads back as its own link
    assert hj(server, "/api/qr_decode", {"x": 1})[0] == 401                                                  # not without a session
    s, b = hj(server, "/api/totp_api", {"action": "begin"}, token=tok)
    assert s == 200 and b["uri"].startswith("otpauth://totp/PTorrent%3A") and b["png"].startswith("data:image/png;base64,")
    key = base64.b32decode(b["secret"]); now = int(time.time() // 30)
    assert hj(server, "/api/totp_api", {"action": "confirm", "code": "000000"}, token=tok)[0] == 403
    s, r = hj(server, "/api/totp_api", {"action": "confirm", "code": T.hotp(key, now)}, token=tok)
    assert s == 200 and len(r["recovery_codes"]) == 8
    code = re.search(r"#enroll=([^&]+)", inv["url"]).group(1)
    s, _ = hj(server, "/api/device_enroll", {"code": code, "name": "Phone", "kind": "phone"}); assert s == 403           # six digits missing
    s, inv2 = hj(server, "/api/devices_api", {"action": "invite", "base": BASE}, token=tok)
    code2 = re.search(r"#enroll=([^&]+)", inv2["url"]).group(1)
    s, _ = hj(server, "/api/device_enroll", {"code": code2, "name": "Phone", "otp": T.hotp(key, now + 1)}); assert s == 200
    s, inv3 = hj(server, "/api/devices_api", {"action": "invite", "base": BASE}, token=tok)
    code3 = re.search(r"#enroll=([^&]+)", inv3["url"]).group(1)
    s, _ = hj(server, "/api/device_enroll", {"code": code3, "name": "Again", "otp": T.hotp(key, now + 1)}); assert s == 403   # the same digits cannot be used twice
    s, _ = hj(server, "/api/device_enroll", {"code": code3, "name": "Rec", "otp": r["recovery_codes"][0]}); assert s == 200  # a recovery code works once
    assert hj(server, "/api/totp_api", {"action": "disable", "code": "123456"}, token=tok)[0] in (403, 429)
    s, _ = hj(server, "/api/totp_api", {"action": "disable", "code": r["recovery_codes"][1]}, token=tok); assert s == 200
    assert hj(server, "/api/totp_api", token=tok)[1]["enabled"] is False


def test_enrol_from_a_picture_file_like_a_messenger_photo(server, tmp_path):
    import base64, io
    from PIL import Image
    from ptorrentd import enroll as E
    tok = server["token"]
    s, inv = hj(server, "/api/devices_api", {"action": "invite", "base": server["base"] + "/"}, token=tok)
    img = Image.open(io.BytesIO(base64.b64decode(inv["png"].split(",", 1)[1])))
    pic = tmp_path / "IMG_0001.jpg"; img.resize((img.width // 3, img.height // 3)).save(pic, "JPEG", quality=50)       # what a messenger leaves of the photo
    eng = tmp_path / ".ptorrent"; eng.mkdir()
    with pytest.raises(E.EnrolError, match="does not exist"):
        E.enroll_from_image(str(pic), str(tmp_path / "nowhere"), name="Desk PC", wait=False)
    s, inv = hj(server, "/api/devices_api", {"action": "invite", "base": server["base"] + "/"}, token=tok)
    img = Image.open(io.BytesIO(base64.b64decode(inv["png"].split(",", 1)[1]))); img.resize((img.width // 3, img.height // 3)).save(pic, "JPEG", quality=50)
    r = E.enroll_from_image(str(pic), str(eng), name="Desk PC", wait=False)
    assert r["status"] == "pending" and r["daemon"] == server["base"] + "/"
    cred = json.load(open(eng / "device_credential.json")); assert oct(os.stat(eng / "device_credential.json").st_mode & 0o777) == "0o600"
    assert hj(server, "/api/device_enroll_status", {"id": cred["device_id"], "token": cred["token"]})[1]["status"] == "pending"
    hj(server, "/api/devices_api", {"action": "approve", "id": cred["device_id"]}, token=tok)
    assert hj(server, "/api/devices_api", token=cred["token"])[0] == 200                                                    # the stored credential works
    with pytest.raises(E.EnrolError, match="unknown, used or expired"):
        E.enroll_from_image(str(pic), str(eng), wait=False)                                                                  # the same picture cannot be used twice
    with pytest.raises(E.EnrolError, match="not a PTorrent invite"):
        E.parse_invite("https://example.org/#other=1")


def test_handoff_info_endpoint_gives_the_creation_page_the_stream_code(server):
    s, h, b = http(server, "/api/handoff_info"); d = json.loads(b)
    assert s == 200 and d["version"] == "1" and "def stream(" in d["helper_source"] and "handoff.run(" in d["shim_template"] and d["spec"].endswith("ptorrent-handoff-v1.md")
    assert http(server, "/api/handoff_info", token=False)[0] == 401


def test_contact_fields_are_never_public_only_verified(tmp_path):
    from ptorrentd.profile import Profile
    p = Profile(str(tmp_path))
    p.save({"name": "Ada", "orcid": "0000-0002-1825-0097", "emails": ["ada@example.org"], "school_emails": ["ada@uni.example.edu"], "phones": ["+49 30 1234567"],
            "public": {"emails": True, "school_emails": True, "phones": False}})
    pub, ver = p.public_view(), p.verified_view()
    assert not any(k in pub for k in ("emails", "school_emails", "phones"))                 # even "share" on emails does not make it public
    assert ver["emails"] == ["ada@example.org"] and ver["school_emails"] == ["ada@uni.example.edu"] and "phones" not in ver   # phones not ticked
    assert p.load()["missing_required"] == [] and Profile(str(tmp_path / "x")).load()["missing_required"] == ["emails"]
    for bad in ({"phones": ["call me"]}, {"school_emails": ["nope"]}):
        with pytest.raises(Exception):
            p.save(bad)
    assert p.load()["introduce"] is True and p.save({"introduce": False})["introduce"] is False


def test_introductions_are_behind_a_verified_orcid(server, monkeypatch):
    monkeypatch.delenv("PTOL_MAIL_FROM", raising=False)                                          # never let a test send real mail, whatever the shell has set
    from ptorrent_core.identity import Identity, VERIFIED
    from ptorrentd.introductions import Introductions
    eng = server["engine"]
    A = {"name": "Ada", "orcid": "0000-0002-1825-0097", "verified": True, "emails": ["ada@a.org"]}
    B = {"name": "Bo", "orcid": "0000-0001-5109-3700", "verified": True, "emails": ["bo@b.org"]}
    doc = Introductions(eng.roots.base, env={}).queue(A, B, "t", "ab" * 32)
    saved = eng.identity._id
    try:
        eng.identity._id = Identity()                                                           # anonymous
        st, _, raw = http(server, "/api/introductions_api")
        j = json.loads(raw)
        assert st == 200 and j["introductions"] == [] and j["orcid_required"] is True and "mail" in j      # no addresses are shown
        st, _, _ = http(server, "/api/introductions_api", {"send": doc["id"]})
        assert st == 403
        eng.identity._id = Identity(state=VERIFIED, orcid="0000-0002-1825-0097")                # verified
        st, _, raw = http(server, "/api/introductions_api")
        assert st == 200 and [r["id"] for r in json.loads(raw)["introductions"]] == [doc["id"]] and "orcid_required" not in json.loads(raw)
        st, _, raw = http(server, "/api/introductions_api", {"send": doc["id"]})
        assert st == 400 and "mailer is not ready" in json.loads(raw)["detail"]                 # past the ORCID gate; stops at the mailer (no PTOL_MAIL_FROM in the test env)
    finally:
        eng.identity._id = saved


def test_phonebook_schedule_endpoint(server):
    st, _, raw = http(server, "/api/phonebook_schedule")
    j = json.loads(raw)
    assert st == 200 and j["enabled"] is True and j["interval_seconds"] == 900 and j["batch"] == 20 and j["max_age_days"] == 7 and "due" in j
    assert http(server, "/api/phonebook_schedule", {"nothing": 1})[0] == 400
    assert http(server, "/api/phonebook_schedule", token=False)[0] in (401, 403)             # behind the session token like every /api call


def test_requeue_is_an_rpc_verb(server):
    eng = server["engine"]
    jid = rpc(server, "add", {"ptorrent": MINIMAL_CORPUS, "start": False})["result"]["job_id"]
    eng._jobs[jid].status = "DONE"
    r = rpc(server, "requeue", {"job_id": jid, "reason": "test"})
    assert r["result"]["status"] == "QUEUED"
    assert rpc(server, "requeue", {"job_id": "nope"})["error"]


def test_seed_move_endpoint(server, tmp_path):
    eng = server["engine"]
    jid = rpc(server, "add", {"ptorrent": {**MINIMAL_CORPUS, "name": "Mover", "bin": "mv.bin"}, "start": False})["result"]["job_id"]
    st, _, raw = http(server, f"/api/seed_move?job={jid}")
    assert st == 200 and json.loads(raw)["state"] == "idle"
    st, _, raw = http(server, "/api/seed_move", {"job": jid, "dest": str(tmp_path / "d"), "create": True})
    assert st == 409 and "none of this job's files" in json.loads(raw)["detail"]                              # nothing to move yet: a clear refusal, not an error page
    assert http(server, "/api/seed_move", {"job": "nope", "dest": "/tmp"})[0] == 404
    assert http(server, f"/api/seed_move?job={jid}", token=False)[0] in (401, 403)


def test_presence_endpoint_heartbeat_and_light_click(server):
    st, _, raw = http(server, "/api/presence_api"); assert st == 200 and json.loads(raw)["state"] == "offline"          # nothing open yet
    st, _, raw = http(server, "/api/presence_api", {"action": "heartbeat", "focused": True, "idle_s": 0}); assert json.loads(raw)["color"] == "green"
    st, _, raw = http(server, "/api/presence_api", {"action": "heartbeat", "focused": False, "idle_s": 0}); assert json.loads(raw)["label"] == "PASSIVE"
    seen = [json.loads(http(server, "/api/presence_api", {"action": "cycle"})[2]) for _ in range(4)]
    assert [x["label"] for x in seen] == ["OFFLINE", "PASSIVE", "ONLINE", "PASSIVE"] and seen[-1]["mode"] == "auto"      # red, yellow, green, then automatic (which is passive here)
    assert http(server, "/api/presence_api", {"action": "heartbeat", "focused": "yes"})[0] == 400
    assert http(server, "/api/presence_api", token=False)[0] == 401


def test_peer_route_is_open_but_only_to_signed_calls_and_has_no_cors(server):
    st, hd, raw = http(server, "/peer/presence", {}, token=False, headers={"Origin": "https://michaelrendier.github.io"})
    assert st == 401 and json.loads(raw)["detail"] == "unsigned" and "Access-Control-Allow-Origin" not in hd           # a web page cannot call it
    assert http(server, "/peer/nope", {}, token=False)[0] == 404
    assert http(server, "/peer/presence", token=False, method="GET")[0] == 405
    assert http(server, "/peer/request", {"v": 1}, token=False)[0] == 400
    big = http(server, "/peer/message", {"x": "y" * 70000}, token=False)[0]
    assert big in (413, 401)


def test_friends_and_chat_endpoints_report_what_is_missing(server):
    st, _, raw = http(server, "/api/friends_api"); me = json.loads(raw)["me"]
    assert st == 200 and me["fingerprint"] and "problem" in me                                                         # no email / no address in a fresh profile: says so
    st, _, raw = http(server, "/api/friends_api", {"action": "add", "email": "bob@lab.example.org", "address": "100.64.0.9"})
    assert st == 409 and "profile" in json.loads(raw)["detail"]
    assert http(server, "/api/friends_api", {"action": "approve", "id": "f-nope"})[0] == 404
    assert http(server, "/api/friends_api", {"action": "dance"})[0] == 400
    assert http(server, "/api/chat_api?friend=f-nope")[0] == 404
    assert http(server, "/api/friends_api", token=False)[0] == 401


def test_email_link_needs_no_session_token_but_its_own(server):
    st, hd, raw = http(server, "/api/email_confirm?token=" + "x" * 43, token=False)
    assert st == 410 and b"already used or has expired" in raw and "text/html" in hd["Content-Type"]
    assert http(server, "/api/email_confirm?token=short", token=False)[0] == 400
    assert http(server, "/api/email_api", token=False)[0] == 401                                                       # everything else still needs the token
    st, _, raw = http(server, "/api/email_api", {"action": "start", "email": "nobody@example.org"})
    assert st == 409 and "not in your profile" in json.loads(raw)["detail"]


def test_signature_headers_are_read_whatever_their_capitalisation(tmp_path):
    from ptorrentd.peers import Peers
    from ptorrentd.presence import Presence
    from ptorrentd.profile import Profile
    from ptorrentd.settings import Settings
    mk = lambda who: Peers(str(tmp_path / who), Profile(str(tmp_path / who)), Presence(Settings(str(tmp_path / who))), Settings(str(tmp_path / who)))
    a, b = mk("a"), mk("b")
    for p, who in ((a, "a"), (b, "b")):
        Profile(str(tmp_path / who)).save({"name": who, "emails": [f"{who}@x.org"]}); Settings(str(tmp_path / who)).patch({"my_address": f"http://10.0.0.{1 if who == 'a' else 2}:8801"})
    net = {"http://10.0.0.1:8801": a, "http://10.0.0.2:8801": b}
    def t(url, headers, body, timeout):
        base, _, name = url.rpartition("/peer/")
        st, out = net[base].serve(name, {k.title().replace("Pt", "Pt"): v for k, v in headers.items()}, body)      # X-Pt-Key, as a real daemon sees it
        return st, json.dumps(out).encode()
    a.transport = b.transport = t
    a.add("b@x.org", address="http://10.0.0.2:8801"); b.approve(Peers.fid_for("a@x.org"))
    assert a._post("http://10.0.0.2:8801", "presence", {})["state"] in ("online", "passive", "offline")


def test_auto_seed_setting_reaches_the_engine(server):
    """Settings ▸ Auto-seed: POST settings_file {auto_seed} sets the engine's flag (manual by default)."""
    eng = server["engine"]
    assert eng.auto_seed is False                                                    # shipped default: manual
    st, _, raw = http(server, "/api/settings_file", {"auto_seed": True}, method="POST")
    assert st == 200 and json.loads(raw)["auto_seed"] is True and eng.auto_seed is True
    st, _, raw = http(server, "/api/settings_file", {"auto_seed": "yes"}, method="POST")
    assert st == 400 and eng.auto_seed is True                                       # a bad value changes nothing
    st, _, raw = http(server, "/api/settings_file", {"auto_seed": False}, method="POST")
    assert st == 200 and eng.auto_seed is False


def test_wikimedia_login_endpoints_need_the_token(server):
    for path in ("wikimedia_login", "wikimedia_login_test"):
        assert http(server, f"/api/{path}", token=False)[0] == 401


def test_wikimedia_login_is_off_by_default_never_returns_a_secret_and_tests_for_real(server, monkeypatch):
    from ptorrent_core import wikimedia_login as wl
    calls = []
    monkeypatch.setattr(wl, "_post", lambda url, data, opener=None, timeout=20.0: (calls.append((url, dict(data))), {"access_token": "T", "expires_in": 3600})[1])
    http(server, "/api/wikimedia_login", method="DELETE")
    st, _, raw = http(server, "/api/wikimedia_login")
    v = json.loads(raw)
    assert st == 200 and v["enabled"] is False and v["secret_set"] is False and "OAuth" in v["explanation"]["which"] and "2,000" in v["explanation"]["why"]
    cid, sec = "0123456789abcdef0123456789abcdef", "S3cretS3cretS3cretS3cret"
    st, _, raw = http(server, "/api/wikimedia_login", {"method": "oauth2", "client_id": cid, "client_secret": sec, "enabled": True})
    assert st == 200 and sec.encode() not in raw
    st, _, raw = http(server, "/api/wikimedia_login")
    assert sec.encode() not in raw and json.loads(raw)["secret_set"] is True and json.loads(raw)["enabled"] is True
    assert http(server, "/api/wikimedia_login", {"client_id": "bad"})[0] == 400
    st, _, raw = http(server, "/api/wikimedia_login_test", {})
    assert st == 200 and json.loads(raw)["ok"] is True and calls and calls[0][1]["grant_type"] == "client_credentials"
    assert http(server, "/api/wikimedia_login_test", method="GET")[0] == 405
    http(server, "/api/wikimedia_login", method="DELETE")
    assert json.loads(http(server, "/api/wikimedia_login")[2])["enabled"] is False


def test_a_queued_job_whose_data_is_already_on_disk_says_so(tmp_path):
    from ptorrentd.downloads import Downloads

    class PF:
        name = "Some Corpus"
        raw = {"bin": "monad_some.bin", "txt": "some.txt"}

    class J:
        pf, status, progress = PF(), "QUEUED", {}

    class E:
        _jobs = {"j1": J()}

    d = Downloads(str(tmp_path / "engine"), E(), default_dir=str(tmp_path / "dl"))
    seeds = tmp_path / "dl" / "seeds"
    seeds.mkdir(parents=True)
    (seeds / "some.txt").write_text("[A] https://example.org/")
    assert d.status()["jobs"]["j1"]["on_disk"] == []                     # the address list alone is not data
    (seeds / "monad_some.bin").write_bytes(b"x" * 10)
    got = d.status()["jobs"]["j1"]["on_disk"]
    assert [(g["size"], g["kind"]) for g in got] == [(10, "data")]
    PF.raw = {"output": "some.peval"}
    (seeds / "some.peval").write_text("{}")
    assert [g["kind"] for g in d.status()["jobs"]["j1"]["on_disk"]] == ["result"]     # an evaluation result is not the data
    PF.raw = {"bin": "monad_some.bin", "txt": "some.txt"}
    (seeds / "Some Corpus").mkdir()
    (seeds / "Some Corpus" / "some-corpus.txt").write_text("text")
    (seeds / "Some Corpus" / "half.part").write_text("zz")
    got = d.status()["jobs"]["j1"]["on_disk"]
    assert len(got) == 2 and got[1]["files"] == 1 and got[1]["size"] == 4
    (seeds / "monad_some.bin").unlink()
    assert len(d.status()["jobs"]["j1"]["on_disk"]) == 1                 # looked for afresh every time
