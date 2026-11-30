"""Build site/img/ptolemy-seal.svg: the Pharos Interface seal in both states, stacked in ONE SVG (Cody 2026-11-30).

Sources (Ptolemy2/images/Pharos/, byte-identical to PtolemyDesktop/images/Pharos/):
  nav-seal.svg       resting state: the tribal blades around the triangle and red eye
  nav-seal-over.svg  mouseover state: the blades again, plus the blue fretwork ring, the red inner ring and the solid red centre
Pharos/Interface.py swaps them on hover (displayEnter / displayLeave); here both are drawn, the over-state on top of the resting state.

Both files use the same element ids (svg4128, path9888, base, defs4130 …) and 35 filters each, so every id in each layer is prefixed ("rest-", "over-") and every
reference to it (url(#id), href="#id") is rewritten with it; otherwise the second layer's filters would silently replace the first's.
The result is a vector file with viewBox 0 0 200 200 and width/height 100 %: it fills whatever box it is given, scaled by percentage, aspect ratio kept (xMidYMid meet), never stretched.

    python tools/build_seal.py [SRC_DIR] [OUT_FILE]
"""
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/Projects/ThePlace/Ptolemy2/images/Pharos")
OUT = sys.argv[2] if len(sys.argv) > 2 else os.path.join(HERE, "..", "site", "img", "ptolemy-seal.svg")


def inner(path: str, prefix: str) -> str:
    s = open(path, encoding="utf-8").read()
    s = re.sub(r"<\?xml[^>]*\?>|<!--.*?-->", "", s, flags=re.S)
    m = re.search(r"<svg\b[^>]*>(.*)</svg>\s*$", s, flags=re.S)
    if not m:
        raise SystemExit(f"{path}: no <svg> element")
    body = m.group(1)
    body = re.sub(r"<metadata\b.*?</metadata>", "", body, flags=re.S)                 # editor metadata, no drawing
    body = re.sub(r"<sodipodi:namedview\b[^>]*?(?:/>|>.*?</sodipodi:namedview>)", "", body, flags=re.S)        # may contain child <inkscape:grid/> elements
    ids = set(re.findall(r'\bid="([^"]+)"', body))
    for i in sorted(ids, key=len, reverse=True):                                        # longest first: "path1" must not eat "path10"
        body = body.replace(f'id="{i}"', f'id="{prefix}{i}"')
        body = body.replace(f"url(#{i})", f"url(#{prefix}{i})")
        body = re.sub(rf'((?:xlink:)?href)="#{re.escape(i)}"', rf'\1="#{prefix}{i}"', body)
    return body


def main():
    rest = inner(os.path.join(SRC, "nav-seal.svg"), "rest-")
    over = inner(os.path.join(SRC, "nav-seal-over.svg"), "over-")
    out = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<!-- PTorrent: Ptolemy Seeder. The Pharos Interface seal, resting and mouseover states stacked. Built by tools/build_seal.py from\n'
           '     Ptolemy2/images/Pharos/nav-seal.svg and nav-seal-over.svg (Cody Michael Allison). Do not edit by hand. -->\n'
           '<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" xmlns:inkscape="http://www.inkscape.org/namespaces/inkscape"\n'
           '     xmlns:sodipodi="http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd" width="100%" height="100%" viewBox="0 0 200 200" preserveAspectRatio="xMidYMid meet">\n'
           '<title>PTorrent: Ptolemy Seeder</title>\n'
           f'<g id="seal-rest">{rest}</g>\n<g id="seal-over">{over}</g>\n</svg>\n')
    os.makedirs(os.path.dirname(os.path.abspath(OUT)), exist_ok=True)
    open(OUT, "w", encoding="utf-8").write(out)
    print(f"wrote {os.path.abspath(OUT)} ({len(out):,} bytes; ids rest={len(re.findall(r'id=.rest-', out))} over={len(re.findall(r'id=.over-', out))})")


if __name__ == "__main__":
    main()
