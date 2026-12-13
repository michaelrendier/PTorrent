"""The stdlib daemon client against a real daemon: calls, errors, the event stream, the store, and graceful stopping (nothing outlives stop())."""
import socket
import threading
import time

import pytest

from ptorrent_gui.daemon import Daemon, EventStream, RpcError, Store


def wait(cond, s=8.0):
    end = time.monotonic() + s
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_rpc_get_post_and_errors(daemon):
    assert "jobs" in daemon.rpc("snapshot")
    assert daemon.get("/api/downloads_status")["default"]
    with pytest.raises(RpcError, match="no method"):
        daemon.rpc("nope")
    with pytest.raises(RpcError) as ei:
        Daemon(daemon.base, token="x" * 43).rpc("snapshot")
    assert ei.value.code in (401, 403)


def test_probe_says_ok_unauthorized_or_down(daemon):
    assert daemon.probe() == "ok"
    assert Daemon(daemon.base, token="x" * 43).probe() == "unauthorized"
    s = socket.socket(); s.bind(("127.0.0.1", 0)); p = s.getsockname()[1]; s.close()
    d = Daemon(f"http://127.0.0.1:{p}", token="t")
    assert d.probe() == "down"
    with pytest.raises(RpcError, match="not reachable"):
        d.rpc("snapshot")


def test_the_token_is_read_from_its_file_each_call(tmp_path, daemon):
    f = tmp_path / "t"
    f.write_text("wrong")
    d = Daemon(daemon.base, token_file=str(f))
    assert d.probe() == "unauthorized"
    f.write_text(daemon.token)
    assert d.probe() == "ok"


def test_event_stream_delivers_and_stops_promptly(daemon):
    got, states = [], []
    es = EventStream(daemon, got.append, lambda ok, t: states.append(ok))
    es.start()
    assert wait(lambda: states and states[0] is True)
    daemon.rpc("add", ptorrent={"ptorrent_version": "1.2", "type": "corpus", "bin": "e.bin", "txt": "e.txt", "color": "blue", "primary_tags": ["X"], "name": "Event probe"}, start=False)
    assert wait(lambda: any(e.get("kind") == "JOB_ADDED" for e in got))
    t0 = time.monotonic()
    assert es.stop(6) and not es.is_alive() and time.monotonic() - t0 < 3


def test_event_stream_stops_even_against_a_daemon_that_never_answers():
    srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(5); port = srv.getsockname()[1]
    conns, stop = [], threading.Event()

    def accept():
        srv.settimeout(0.2)
        while not stop.is_set():
            try:
                conns.append(srv.accept()[0])
            except OSError:
                pass
    th = threading.Thread(target=accept, daemon=True); th.start()
    try:
        es = EventStream(Daemon(f"http://127.0.0.1:{port}", token="t"), lambda e: None, lambda ok, t: None)
        es.start()
        assert wait(lambda: bool(conns), 3)
        t0 = time.monotonic()
        assert es.stop(10), "the reader never ended against a silent daemon"
        assert time.monotonic() - t0 < 8
    finally:
        stop.set(); th.join(1)
        for c in conns:
            c.close()
        srv.close()


def test_store_fills_itself_and_stops_every_thread(daemon):
    st = Store(daemon, heartbeat_s=0.5, downloads_s=0.5)
    st.start()
    assert wait(lambda: st.jobs and st.link_ok is True and st.downloads and st.presence)
    assert {j["name"] for j in st.jobs} >= {"Seed me", "Queued one"}
    v = st.version
    daemon.rpc("add", ptorrent={"ptorrent_version": "1.2", "type": "corpus", "bin": "n.bin", "txt": "n.txt", "color": "blue", "primary_tags": ["X"], "name": "Store probe"}, start=False)
    assert wait(lambda: st.version > v and any(j["name"] == "Store probe" for j in st.jobs)), "the store did not follow the event"
    assert st.stop(8) is True
    assert st.alive_threads() == []


def test_act_reports_as_messages_and_is_refused_after_stop(daemon):
    st = Store(daemon, downloads_s=60, heartbeat_s=60)
    st.start()
    assert wait(lambda: st.jobs)
    st.act("vote", lambda d: d.rpc("vote", target="x", value="up"), "voted")
    assert wait(lambda: st.messages)
    ts, text, bad = st.pop_message()
    assert bad and "VERIFIED ORCID" in text
    st.act("ok", lambda d: d.rpc("snapshot"), "fine")
    assert wait(lambda: st.messages)
    assert st.pop_message()[1] == "fine"
    assert st.stop(8)
    assert st.act("late", lambda d: d.rpc("snapshot"), "never") is None
    assert not st.alive_threads()


def test_stop_is_safe_to_call_twice_and_with_actions_in_flight(daemon):
    st = Store(daemon, downloads_s=60, heartbeat_s=60)
    st.start()
    for i in range(10):
        st.act(f"a{i}", lambda d: (time.sleep(0.2), d.rpc("snapshot"))[1])
    assert st.stop(10) is True
    assert st.stop(1) is True
    assert not st.alive_threads()
