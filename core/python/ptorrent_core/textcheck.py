"""Is this text really text?  Used on every fetched page and again on the whole payload before a job finishes (2026-12-05: Livy was cut at 2,000,000 bytes and its still-compressed
remains were saved and marked OK)."""
from __future__ import annotations

import re

MAX_UNREADABLE = 0.01          # ASSIGNED: more than 1 % replacement or control characters is not a text page (the damaged pages measured 21 % and 43 %)
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f]")
_XML_CHARSET = re.compile(rb"""^\s*<\?xml[^>]*encoding=["']([A-Za-z0-9._-]+)["']""")


def problem(text: str) -> str:
    """"" when the text is readable, else why not."""
    if not text:
        return ""
    bad = text.count("�") + len(_CONTROL.findall(text))
    if "\x00" in text:
        return "binary data (NUL bytes), not text"
    if bad > MAX_UNREADABLE * len(text):
        return f"unreadable: {bad:,} of {len(text):,} characters are not text"
    return ""


def decode(body: bytes, content_type: str = "") -> str:
    """Decode with the character set the server or the XML declaration names, else UTF-8."""
    m = re.search(r"charset=([A-Za-z0-9._-]+)", content_type or "", re.I)
    x = _XML_CHARSET.match(body[:200])
    for name in (m.group(1) if m else None, x.group(1).decode() if x else None):
        if name:
            try:
                return body.decode(name, "replace")
            except LookupError:
                pass
    return body.decode("utf-8", "replace")
