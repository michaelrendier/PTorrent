"""RedPages made by the scout."""
import collections

import pytest

from ptorrent_core import redpages as rp


def _profile(**flags):
    return {"scouted_at": "2026-12-07T00:00:00Z", "flags": flags, "robots": {"status": 200, "disallow": ["/x/"]}, "api": [], "sitemaps": [], "feeds": [], "stopped": None,
            "user_agent": "PTorrent/1 (somebody@example.org)", "politeness": {"delay_s": 5.0, "delay_source": "BASE", "delay_evidence": "nothing stated", "parallel": 1}}


def _use(*pairs):
    return {"addresses": {"https://a/1"}, "uses": set(pairs), "status": collections.Counter(OK=1), "old_names": set()}


def test_page_states_licence_crawling_api_and_easier_sites_without_personal_strings():
    profiles = {"strict.org": _profile(copy_restriction="u: It must not be copied"), "open.org": _profile(licence_stated="u: CC BY-SA 4.0")}
    src = {"strict.org": _use(("Physics", "WAVES")), "open.org": _use(("Physics", "WAVES"))}
    alt = rp.easier("strict.org", src, profiles)
    assert [a[0] for a in alt] == ["open.org"] and rp.easier("open.org", src, profiles) == []
    t = rp.page("strict.org", profiles["strict.org"], src["strict.org"], alt)
    lines = t.splitlines()
    assert lines[0] == "# strict.org" and "site scout" in lines[2]
    for part in ("## Licensing and use policy", "must not be copied", "## Polite crawling", "## API and bulk access", "## Easier to use instead", "[[open.org]]", "Do not seed"):
        assert part in t, part
    assert "example.org" not in t and "User-Agent: PTorrent" not in t


def test_people_text_survives_an_update_and_hand_pages_are_left_alone(tmp_path):
    p = tmp_path / "a.org.md"
    rp.write_page(str(p), "# a.org\nold")
    p.write_text(p.read_text() + "my note\n")
    rp.write_page(str(p), "# a.org\nnew")
    assert "new" in p.read_text() and "old" not in p.read_text() and "my note" in p.read_text()
    h = tmp_path / "Home.md"
    h.write_text("hand written")
    with pytest.raises(ValueError):
        rp.write_page(str(h), "x")
    assert h.read_text() == "hand written"
