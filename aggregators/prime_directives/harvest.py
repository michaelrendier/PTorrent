"""Turn one Wikipedia list page into article titles. One API call per page; tables and bullets are both read.

The old builder read only ``wikitable`` rows, so a list written as bullets (List of sieges, List of Nazi concentration camps, List of conflicts in Africa ...) returned ZERO titles
with no error and was never retried. Here: tables first; if they give nothing the bullet list is used; a page that still gives nothing is recorded as ``empty`` (a failure that is
shown and retried), never as success.
"""
import re
import urllib.parse

from . import wp

SKIP = re.compile(r"^(File|Category|Help|Template|Wikipedia|Portal|Special|Talk|Template_talk|Draft|User|Book|MediaWiki|Module):", re.I)
YEARISH = re.compile(r"[\d_–-]+(_BC|_BCE|_AD|_CE)?")
TABLE = re.compile(r'(?s)<table[^>]*class="[^"]*wikitable[^"]*"[^>]*>(.*?)</table>')
ANYTABLE = re.compile(r"(?s)<table.*?</table>")
HREF = re.compile(r'href="/wiki/([^"#?]+)"')


def _ok(h: str) -> bool:
    return not (SKIP.match(h) or YEARISH.fullmatch(h) or h.startswith("Cite_"))


def from_tables(html: str) -> list:
    out = []
    for tb in TABLE.findall(html):
        for row in re.findall(r"(?s)<tr[^>]*>(.*?)</tr>", tb):
            cells = re.findall(r"(?s)<t[dh][^>]*>(.*?)</t[dh]>", row)
            for c in cells[:3]:                                   # the name is in one of the first three cells
                hit = next((urllib.parse.unquote(h) for h in HREF.findall(c) if _ok(urllib.parse.unquote(h))), None)
                if hit:
                    out.append(hit)
                    break
    return out


def from_bullets(html: str) -> list:
    html = ANYTABLE.sub("", html)                                 # navboxes and data tables are not the list
    out = []
    for li in re.findall(r"(?s)<li[^>]*>(.*?)</li>", html):
        hit = next((urllib.parse.unquote(h) for h in HREF.findall(li) if _ok(urllib.parse.unquote(h))), None)
        if hit:
            out.append(hit)
    return out


def titles(page: str, mode: str = "tables_then_bullets") -> dict:
    """``{status: ok|empty, method, titles}``; raises wp.WpError on any fetch failure (the caller records the reason)."""
    d = wp.api(action="parse", page=page, prop="text", redirects=1)
    html = d["parse"]["text"]
    if mode == "union":
        t = list(dict.fromkeys(from_tables(html) + from_bullets(html)))
        return {"status": "ok" if t else "empty", "method": "union", "titles": t}
    t = from_tables(html)
    if t:
        return {"status": "ok", "method": "tables", "titles": t}
    t = from_bullets(html)
    return {"status": "ok" if t else "empty", "method": "bullets", "titles": t}
