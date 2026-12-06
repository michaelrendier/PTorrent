"""Wikipedia API client for the Prime Directive list builders: polite, resumable, honest about failures.

* Minimum ``DELAY`` seconds between requests (default 5.0: the Prime Directive build standard of 5 s per host; ``PD_DELAY`` overrides), measured from the previous request, not slept after it.
* Sends ``maxlag`` so the servers can tell a bot to wait; honours ``Retry-After`` on HTTP 429 and on a maxlag answer; gives up (raises) after ``RETRIES`` tries instead of hanging.
* The Wikipedia User-Agent Protocol string (ptorrent_core/useragent.py): who is asking and why, no browser string.
* Every failure is raised, never swallowed: the caller records it with its reason.
"""
import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request

import sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "core", "python"))
from ptorrent_core import useragent
UA = useragent.wikipedia()                  # Wikipedia User-Agent Protocol: clientname/version (contact; purpose) library/version, no browser string
DELAY = float(os.environ.get("PD_DELAY", "5.0"))
RETRIES = 8
_last = [0.0]
_clock, _sleep = time.time, time.sleep                      # replaceable in tests


LOGIN = None                                  # a wikimedia_login.WikimediaLogin, set by the command line; None (tests, imports) = anonymous


def _headers(url):
    h = {"User-Agent": useragent.wikipedia(url), "Accept": "application/json"}
    if LOGIN is not None:
        h.update(LOGIN.headers_for(url))
    return h


class WpError(RuntimeError):
    pass


def _wait():
    gap = DELAY - (_clock() - _last[0])
    if gap > 0:
        _sleep(gap)


def api(**p):
    p.update(format="json", formatversion="2", maxlag="5")
    url = "https://en.wikipedia.org/w/api.php?" + urllib.parse.urlencode(p)
    req = urllib.request.Request(url, headers=_headers(url))
    opener = LOGIN.opener_for(url) if LOGIN is not None else None
    for attempt in range(RETRIES):
        _wait()
        try:
            with (opener.open(req, timeout=40) if opener else urllib.request.urlopen(req, timeout=40)) as f:
                _last[0] = _clock()
                d = json.loads(f.read())
        except urllib.error.HTTPError as e:
            _last[0] = _clock()
            if e.code not in (429, 503):
                raise WpError(f"HTTP {e.code} for {p.get('titles') or p.get('page')}") from None
            wait = int(e.headers.get("Retry-After", "0") or 0) or 60 * (attempt + 1)
            print(f"  HTTP {e.code}, waiting {wait}s", flush=True)
            _sleep(wait)
            continue
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            _last[0] = _clock()
            print(f"  network error ({e}), retrying", flush=True)
            _sleep(10 * (attempt + 1))
            continue
        err = d.get("error")
        if err and err.get("code") == "maxlag":
            print("  servers lagged, waiting 10s", flush=True)
            _sleep(10)
            continue
        if err:
            raise WpError(f"{err.get('code')}: {err.get('info', '')[:80]}")
        return d
    raise WpError("gave up after repeated rate limiting or network errors")
