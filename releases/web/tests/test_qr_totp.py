"""QR codes with the logo (ptorrentd/qr.py) and six-digit authenticator codes (ptorrentd/totp.py)."""
import base64
import io
import os
import re
import sys
import urllib.parse

import pytest
from PIL import Image

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrentd import qr, totp  # noqa: E402
from ptorrentd.totp import Totp, TotpError  # noqa: E402

URL = "https://100.127.152.4/PTorrent/#enroll=Abcdefghijklmnopqrstuv&daemon=0123456789abcdef"


# ── QR with the logo ──
def test_logo_qr_decodes_to_exactly_the_text():
    png = qr.qr_png(URL)
    assert png[:8] == b"\x89PNG\r\n\x1a\n" and qr.decode(png) == URL


def test_logo_is_really_in_the_middle_and_small():
    img = Image.open(io.BytesIO(qr.qr_png(URL))).convert("RGB")
    w = img.width; c = img.getpixel((w // 2, w // 2)); 
    cx = [img.getpixel((x, w // 2)) for x in range(int(w * .40), int(w * .60))]
    assert any(p[2] > 200 and p[0] < 60 for p in cx)                                                  # the blue circle is there
    assert qr.LOGO_FRACTION <= 0.22


@pytest.mark.parametrize("fmt,q", [("JPEG", 40), ("JPEG", 85), ("PNG", None)])
def test_still_reads_after_a_phone_photo_style_squeeze(fmt, q):
    img = Image.open(io.BytesIO(qr.qr_png(URL)))
    small = img.resize((img.width // 3, img.height // 3), Image.BILINEAR)                           # shrunk as a messenger does
    buf = io.BytesIO(); small.save(buf, fmt, **({"quality": q} if q else {}))
    assert qr.decode(buf.getvalue()) == URL


def test_reads_rotated_and_on_a_larger_photo_with_margins():
    img = Image.open(io.BytesIO(qr.qr_png(URL))).rotate(90, expand=True)
    canvas = Image.new("RGB", (img.width * 2, img.height * 2), (200, 200, 200)); canvas.paste(img, (img.width // 2, img.height // 2))
    buf = io.BytesIO(); canvas.save(buf, "PNG")
    assert qr.decode(buf.getvalue()) == URL


@pytest.mark.parametrize("bad", [b"", b"not a picture", None, b"\x89PNG\r\n\x1a\n" + b"x" * 20])
def test_decode_refuses_non_pictures(bad):
    with pytest.raises(qr.QrError):
        qr.decode(bad)


def test_picture_without_a_code_and_oversize_are_refused():
    buf = io.BytesIO(); Image.new("RGB", (300, 300), "white").save(buf, "PNG")
    with pytest.raises(qr.QrError, match="no QR code"):
        qr.decode(buf.getvalue())
    with pytest.raises(qr.QrError):
        qr.decode(b"x" * (qr.MAX_IMAGE_BYTES + 1))
    with pytest.raises(qr.QrError):
        qr.qr_png("x" * 701)


# ── authenticator codes ──
SECRET = b"12345678901234567890"                                                                       # RFC 6238 appendix B (SHA-1)


@pytest.mark.parametrize("t,code", [(59, "287082"), (1111111109, "081804"), (1111111111, "050471"), (1234567890, "005924"), (2000000000, "279037"), (20000000000, "353130")])
def test_rfc6238_vectors(t, code):
    assert totp.hotp(SECRET, t // 30) == code


def test_uri_is_what_google_authenticator_reads():
    u = totp.uri("JBSWY3DPEHPK3PXP", "yoga")
    p = urllib.parse.urlparse(u); q = urllib.parse.parse_qs(p.query)
    assert p.scheme == "otpauth" and p.netloc == "totp" and urllib.parse.unquote(p.path) == "/PTorrent:yoga"
    assert q == {"secret": ["JBSWY3DPEHPK3PXP"], "issuer": ["PTorrent"], "algorithm": ["SHA1"], "digits": ["6"], "period": ["30"]}


class Clock:
    t = 1_900_000_000.0
    def __call__(self): return self.t


@pytest.fixture
def tp(tmp_path):
    c = Clock(); return Totp(str(tmp_path), clock=c), c, tmp_path


def code_now(tp_, c, delta=0):
    secret = base64.b32decode(tp_._read()["secret"]); return totp.hotp(secret, int(c.t // 30) + delta)


def setup(tp_, c):
    tp_.begin("yoga"); return tp_.confirm(code_now(tp_, c))["recovery_codes"]


def test_not_enabled_until_a_valid_code_confirms_it(tp):
    t, c, tmp = tp
    assert t.status() == {"enabled": False, "pending": False, "recovery_left": 0} and t.verify("anything") is True       # off: nothing is asked
    b = t.begin("yoga"); assert re.fullmatch(r"[A-Z2-7]{32}", b["secret"]) and t.status()["pending"] is True and not t.enabled
    with pytest.raises(TotpError) as e: t.confirm("000000")
    assert e.value.status == 403 and not t.enabled
    r = t.confirm(code_now(t, c)); assert t.enabled and len(r["recovery_codes"]) == 8
    assert oct(os.stat(t.path).st_mode & 0o777) == "0o600"
    with pytest.raises(TotpError) as e: t.begin("yoga")                                                                  # cannot silently replace an active one
    assert e.value.status == 409


def test_code_works_once_and_window_is_one_step(tp):
    t, c, tmp = tp; setup(t, c); c.t += 30
    good = code_now(t, c)
    assert t.verify(good) is True
    assert t.verify(good) is False                                                                                       # replay refused
    c.t += 30; assert t.verify(code_now(t, c, -1)) is False                                                              # the step already used (and earlier ones) stay used
    assert t.verify(code_now(t, c, +1)) is True                                                                          # a phone clock a little fast
    c.t += 300; assert t.verify(code_now(t, c, -3)) is False                                                             # too old


def test_wrong_codes_lock_checking_for_a_minute(tp):
    t, c, tmp = tp; setup(t, c); c.t += 30
    for _ in range(totp.MAX_FAILS): assert t.verify("111111") is False
    with pytest.raises(TotpError) as e: t.verify(code_now(t, c))
    assert e.value.status == 429                                                                                          # even the right code is not checked while locked
    c.t += totp.LOCK_S + 1; assert t.verify(code_now(t, c)) is True


def test_recovery_codes_work_once_and_only_hashes_are_kept(tp):
    t, c, tmp = tp; rec = setup(t, c)
    stored = open(t.path).read()
    assert all(r.replace("-", "") not in stored for r in rec) and "recovery" in stored
    assert t.verify(rec[0]) is True and t.verify(rec[0]) is False and t.status()["recovery_left"] == 7
    assert t.verify(rec[1].upper()) is True                                                                               # case-insensitive


def test_disable_needs_a_code_and_removes_the_secret(tp):
    t, c, tmp = tp; rec = setup(t, c)
    with pytest.raises(TotpError) as e: t.disable("000000")
    assert e.value.status == 403 and t.enabled
    t.disable(rec[0]); assert not t.enabled and not os.path.exists(t.path)
