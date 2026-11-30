"""``python -m ptorrentd.enroll --image qr.png``: join a PTorrent daemon from a PICTURE of its QR code, on a machine with no camera.

The picture may have come by a messenger (a phone photographs the QR and sends it to itself), by a network copy or on a USB stick. The code inside is the one-time invite
(ten minutes, once). This tool reads the picture (zxing-cpp), asks the daemon to enrol this machine as a device (a six-digit authenticator code too, if the owner turned that on),
keeps the device's own credential in ``<engine>/device_credential.json`` (mode 600), and waits for a trusted device to approve it. Mozilla user agent on the request.
"""
import argparse
import getpass
import json
import os
import socket
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from . import qr

USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64; rv:1.0) PTorrent/1.0 device-enrol"


class EnrolError(RuntimeError):
    pass


def parse_invite(text: str):
    """``(base, code, daemon_id)`` from the link a QR carries: ``<page address>#enroll=<code>&daemon=<id>``."""
    u = urllib.parse.urlsplit(text.strip())
    q = urllib.parse.parse_qs(u.fragment)
    if u.scheme not in ("http", "https") or not u.netloc or not q.get("enroll"):
        raise EnrolError("that QR code is not a PTorrent invite")
    base = urllib.parse.urlunsplit((u.scheme, u.netloc, u.path if u.path.endswith("/") else u.path + "/", "", ""))
    return base, q["enroll"][0], (q.get("daemon") or [""])[0]


def _post(url, doc, timeout=20):
    req = urllib.request.Request(url, data=json.dumps(doc).encode(), method="POST", headers={"Content-Type": "application/json", "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(100_000))
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read(10_000)).get("detail") or e.reason
        except ValueError:
            msg = e.reason
        raise EnrolError(f"{msg} (HTTP {e.code})") from None
    except (urllib.error.URLError, OSError) as e:
        raise EnrolError(f"cannot reach the daemon: {getattr(e, 'reason', e)}") from None


def save_credential(engine_dir, cred):
    d = os.path.expanduser(engine_dir)
    if not os.path.isdir(d):
        raise EnrolError(f"{d} does not exist: PTorrent creates it only with your permission (run again with --create-dir)")
    p = os.path.join(d, "device_credential.json")
    fd, tmp = tempfile.mkstemp(dir=d, prefix=".tmp-")
    with os.fdopen(fd, "w") as f:
        json.dump(cred, f, indent=2)
    os.chmod(tmp, 0o600)
    os.replace(tmp, p)
    return p


def enroll_from_image(image, engine_dir="~/.ptorrent", name="", otp="", kind="desktop", wait=True, create_dir=False, poll_s=3.0, max_wait_s=600, ask_otp=None):
    with open(image, "rb") as f:
        text = qr.decode(f.read())
    base, code, daemon = parse_invite(text)
    d = os.path.expanduser(engine_dir)
    if create_dir:
        os.makedirs(d, mode=0o700, exist_ok=True)
    body = {"code": code, "name": name or socket.gethostname() or "device", "kind": kind}
    if otp:
        body["otp"] = otp
    try:
        r = _post(base + "api/device_enroll", body)
    except EnrolError as e:
        if "six-digit" in str(e) and not otp and ask_otp:
            body["otp"] = ask_otp()
            r = _post(base + "api/device_enroll", body)
        else:
            raise
    cred = {"daemon": base, "daemon_id": r.get("daemon_id", daemon), "device_id": r["device_id"], "token": r["token"], "enrolled": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    path = save_credential(engine_dir, cred)
    out = {"device_id": r["device_id"], "status": "pending", "credential_file": path, "daemon": base}
    if wait:
        t0 = time.time()
        while time.time() - t0 < max_wait_s:
            s = _post(base + "api/device_enroll_status", {"id": r["device_id"], "token": r["token"]})
            if s["status"] != "pending":
                out["status"] = s["status"]
                break
            time.sleep(poll_s)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(prog="python -m ptorrentd.enroll", description="Join a PTorrent daemon from a picture of its QR code.")
    ap.add_argument("--image", required=True, help="a picture file (PNG, JPEG, ...) with the QR code")
    ap.add_argument("--name", default="", help="a name for this device (default: the host name)")
    ap.add_argument("--otp", default="", help="the six-digit authenticator code, if the owner turned that on (asked for if needed)")
    ap.add_argument("--engine", default="~/.ptorrent", help="where this device keeps its credential (default ~/.ptorrent)")
    ap.add_argument("--kind", default="desktop", choices=["desktop", "browser", "phone", "daemon"])
    ap.add_argument("--create-dir", action="store_true", help="permission to create the engine directory if it does not exist")
    ap.add_argument("--no-wait", action="store_true", help="do not wait for approval")
    a = ap.parse_args(argv)
    try:
        r = enroll_from_image(a.image, a.engine, a.name, a.otp, a.kind, wait=not a.no_wait, create_dir=a.create_dir,
                              ask_otp=(lambda: getpass.getpass("Six-digit authenticator code: ")) if sys.stdin.isatty() else None)
    except (EnrolError, qr.QrError, OSError) as e:
        print(f"enrol: {e}", file=sys.stderr)
        return 1
    print(json.dumps(r, indent=2))
    return 0 if r["status"] in ("active", "pending") else 2


if __name__ == "__main__":
    sys.exit(main())
