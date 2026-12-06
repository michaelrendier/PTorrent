"""Wikimedia login (OAuth 2 preferred, bot password fallback): off by default, secrets private, credentials only to Wikipedia."""
import os

import pytest

from ptorrent_core.wikimedia_login import WikimediaLogin, LoginError

CID = "0123456789abcdef0123456789abcdef"
SEC = "S3cretS3cretS3cretS3cret"
WP = "https://en.wikipedia.org/w/api.php?x=1"


class Fake:
    def __init__(self, answers):
        self.answers, self.calls = list(answers), []
    def __call__(self, url, data, opener=None, timeout=20.0):
        self.calls.append((url, dict(data)))
        return self.answers.pop(0)


def test_off_by_default_and_view_never_returns_a_secret(tmp_path):
    lg = WikimediaLogin(str(tmp_path), post=Fake([]))
    v = lg.view()
    assert v["enabled"] is False and v["method"] == "oauth2" and "oauth" in v["explanation"]["which"].lower() and "2,000" in v["explanation"]["why"]
    lg.save({"client_id": CID, "client_secret": SEC})
    v = lg.view()
    assert v["secret_set"] and SEC not in str(v) and v["enabled"] is False
    assert oct(os.stat(lg.path).st_mode & 0o777) == "0o600"
    assert lg.headers_for(WP) == {}                                         # saved but not switched on: nothing is sent


def test_switching_on_needs_the_credentials_for_the_method(tmp_path):
    lg = WikimediaLogin(str(tmp_path), post=Fake([]))
    with pytest.raises(LoginError):
        lg.save({"enabled": True})
    with pytest.raises(LoginError):
        lg.save({"method": "bot_password", "enabled": True, "client_id": CID, "client_secret": SEC})
    for bad in ({"client_id": "nope"}, {"client_secret": "short"}, {"method": "password"}, {"bot_user": "nobot"}, {"bot_password": "has space has space 16"}):
        with pytest.raises(LoginError):
            lg.save(bad)


def test_oauth2_bearer_only_to_wikipedia_https_and_cached_until_expiry(tmp_path):
    t = [1000.0]
    f = Fake([{"access_token": "tok1", "expires_in": 3600}, {"access_token": "tok2", "expires_in": 3600}])
    lg = WikimediaLogin(str(tmp_path), post=f, clock=lambda: t[0])
    lg.save({"client_id": CID, "client_secret": SEC, "enabled": True})
    assert lg.headers_for(WP) == {"Authorization": "Bearer tok1"} and lg.headers_for(WP) == {"Authorization": "Bearer tok1"} and len(f.calls) == 1
    assert f.calls[0][1]["grant_type"] == "client_credentials" and f.calls[0][1]["client_id"] == CID
    for other in ("https://example.org/", "https://commons.wikimedia.org/w/api.php", "http://en.wikipedia.org/w/api.php", "https://wikipedia.org.evil.example/"):
        assert lg.headers_for(other) == {}, other
    t[0] += 3600 - 29                                                       # inside the 30 s renewal margin
    assert lg.headers_for(WP) == {"Authorization": "Bearer tok2"} and len(f.calls) == 2


def test_bot_password_logs_in_with_a_token_first_and_keeps_the_session(tmp_path):
    f = Fake([{"query": {"tokens": {"logintoken": "LT+\\"}}}, {"login": {"result": "Success"}}])
    lg = WikimediaLogin(str(tmp_path), post=f)
    lg.save({"method": "bot_password", "bot_user": "Someone@task", "bot_password": "p" * 24, "enabled": True})
    op = lg.opener_for(WP)
    assert op is not None and lg.opener_for(WP) is op and len(f.calls) == 2
    assert f.calls[1][1]["action"] == "login" and f.calls[1][1]["lgtoken"] == "LT+\\" and f.calls[1][1]["lgname"] == "Someone@task"
    assert lg.opener_for("https://example.org/") is None and lg.headers_for(WP) == {}


def test_refusals_say_why_without_a_secret_and_test_reports(tmp_path):
    f = Fake([{"query": {"tokens": {"logintoken": "x"}}}, {"login": {"result": "Failed"}}])
    lg = WikimediaLogin(str(tmp_path), post=f)
    with pytest.raises(LoginError):
        lg.test()                                                           # nothing saved
    lg.save({"method": "bot_password", "bot_user": "Someone@task", "bot_password": "p" * 24})
    r = lg.test()
    assert r["ok"] is False and "Failed" in r["error"] and "p" * 24 not in str(r)
    g = WikimediaLogin(str(tmp_path / "o"), post=Fake([{}]))
    g.save({"client_id": CID, "client_secret": SEC})
    assert g.test()["ok"] is False


def test_changing_settings_forgets_the_session_and_forget_removes_the_file(tmp_path):
    f = Fake([{"access_token": "a", "expires_in": 3600}, {"access_token": "b", "expires_in": 3600}])
    lg = WikimediaLogin(str(tmp_path), post=f)
    lg.save({"client_id": CID, "client_secret": SEC, "enabled": True})
    lg.headers_for(WP)
    lg.save({"enabled": True})                                              # any save: next call logs in afresh
    assert lg.headers_for(WP) == {"Authorization": "Bearer b"}
    lg.forget()
    assert not os.path.exists(lg.path) and lg.view()["enabled"] is False


def test_http_client_adds_the_bearer_only_for_wikipedia(tmp_path):
    from ptorrent_core.net import HttpClient
    lg = WikimediaLogin(str(tmp_path), post=Fake([{"access_token": "tok", "expires_in": 3600}]))
    lg.save({"client_id": CID, "client_secret": SEC, "enabled": True})
    c = HttpClient("Mozilla/5.0 x", login=lg)
    assert c._headers(WP, [], None)["Authorization"] == "Bearer tok"
    assert "Authorization" not in c._headers("https://en.wikipedia.org/wiki/X", [], None)          # an article page answers 400 to a token
    assert "Authorization" not in c._headers("https://mast.stsci.edu/", [], None)
    assert "Authorization" not in HttpClient("Mozilla/5.0 x")._headers("https://en.wikipedia.org/wiki/X", [], None)


def test_only_api_addresses_carry_the_login(tmp_path):
    lg = WikimediaLogin(str(tmp_path), post=Fake([]))
    lg.save({"client_id": CID, "client_secret": SEC, "enabled": True})
    for api in ("https://en.wikipedia.org/w/api.php?a=1", "https://en.wikipedia.org/w/rest.php/v1/page/X", "https://en.wikipedia.org/api/rest_v1/page/summary/X"):
        assert lg.active(api), api
    for page in ("https://en.wikipedia.org/wiki/Steiner_chain", "https://en.wikipedia.org/", "https://en.wikipedia.org/w/index.php?title=X"):
        assert not lg.active(page), page


def test_the_login_stays_on_the_project_the_consumer_was_registered_for(tmp_path):
    lg = WikimediaLogin(str(tmp_path), post=Fake([]))
    lg.save({"client_id": CID, "client_secret": SEC, "enabled": True})
    de = "https://de.wikipedia.org/w/api.php"
    assert lg.view()["project"] == "en.wikipedia.org" and lg.active(WP) and not lg.active(de)
    lg.save({"project": "*"})
    assert lg.active(de) and lg.active(WP)
    lg.save({"project": "de.wikipedia.org"})
    assert lg.active(de) and not lg.active(WP)
    with pytest.raises(LoginError):
        lg.save({"project": "example.org"})
