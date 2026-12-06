#!/usr/bin/env python3
"""Every word of each Prime Directive corpus and how often it occurs (Cody 2026-12-05: "a shortcut to edit the scripting to include or avoid specific things").
Reads the downloaded files as they are (menus and all); changes nothing.  A word is a run of letters of any alphabet, with inner apostrophes or hyphens, case-folded after NFC;
digits are not words.  Writes, per corpus: <name>.words.tsv (word, count, per_million, documents of the corpus it is in) and one index.html.
Usage:  word_stats.py [seeds_dir] [out_dir]"""
import collections
import glob
import html
import os
import re
import sys
import unicodedata

SEEDS = os.path.expanduser(sys.argv[1] if len(sys.argv) > 1 else "~/Downloads/PTorrent/seeds")
OUT = os.path.expanduser(sys.argv[2] if len(sys.argv) > 2 else "~/Downloads/PTorrent/word_lists")
WORD = re.compile(r"[^\W\d_]+(?:['’\-][^\W\d_]+)*")
SETS = (("PD-I_foundations", "Prime Directive I: Foundations", "Prime Directive I: *"),
        ("PD-II_meaning", "Prime Directive II: Meaning", "Prime Directive II: *"),
        ("PD-III_war", "Prime Directive III: War Corpus", "Prime Directive III: *"))
os.makedirs(OUT, exist_ok=True)
cards = []
for key, title, pattern in SETS:
    files = sorted(glob.glob(os.path.join(SEEDS, pattern, "*.txt")))
    count, in_files, tokens, damaged, size = collections.Counter(), collections.Counter(), 0, 0, 0
    for path in files:
        here = collections.Counter()
        with open(path, encoding="utf-8", errors="replace") as f:
            for line in f:
                damaged += line.count("�")
                if "�" in line:
                    continue                                   # a damaged line is not language; it is counted and left in the file
                for w in WORD.findall(unicodedata.normalize("NFC", line)):
                    here[w.casefold().replace("’", "'")] += 1
        size += os.path.getsize(path)
        count.update(here)
        in_files.update(here.keys())
    tokens = sum(count.values())
    rows = sorted(count.items(), key=lambda kv: (-kv[1], kv[0]))
    with open(os.path.join(OUT, f"{key}.words.tsv"), "w", encoding="utf-8") as f:
        f.write("word\tcount\tper_million\tfiles\n")
        for w, c in rows:
            f.write(f"{w}\t{c}\t{c * 1e6 / tokens:.3f}\t{in_files[w]}\n")
    once = sum(1 for c in count.values() if c == 1)
    acc, cover = 0, {}
    for i, (_, c) in enumerate(rows, 1):
        acc += c
        for p in (50, 90):
            if p not in cover and acc >= tokens * p / 100:
                cover[p] = i
    stats = [("files", len(files)), ("size", f"{size / 1e6:,.1f} MB"), ("words in total", f"{tokens:,}"), ("different words", f"{len(rows):,}"), ("seen only once", f"{once:,}"),
             ("words that make half the text", f"{cover.get(50, 0):,}"), ("words that make 90% of it", f"{cover.get(90, 0):,}"), ("unreadable characters skipped", f"{damaged:,}")]
    print(key, dict(stats))
    top = "".join(f"<tr><td>{i}</td><td>{html.escape(w)}</td><td>{c:,}</td><td>{c * 1e6 / tokens:,.1f}</td></tr>" for i, (w, c) in enumerate(rows[:300], 1))
    cards.append(f"<section><h2>{html.escape(title)}</h2><dl>" + "".join(f"<dt>{k}</dt><dd>{v}</dd>" for k, v in stats) +
                 f"</dl><p>Every word: <a href='{key}.words.tsv'>{key}.words.tsv</a></p><div class='box'><table><tr><th>#</th><th>word</th><th>count</th><th>per million</th></tr>{top}</table></div></section>")
with open(os.path.join(OUT, "index.html"), "w", encoding="utf-8") as f:
    f.write("<!doctype html><meta charset='utf-8'><title>Prime Directive word lists</title><style>body{font:15px system-ui;background:#000080;color:#fff;margin:16px}a{color:#ffd23a}"
            "main{display:flex;gap:16px;flex-wrap:wrap}section{flex:1;min-width:320px;border:1px solid #f00;padding:10px}.box{max-height:60vh;overflow:auto}td,th{padding:1px 10px 1px 0;text-align:right}"
            "td:nth-child(2),th:nth-child(2){text-align:left}dl{display:grid;grid-template-columns:auto auto;gap:2px 12px;justify-content:start}dd{margin:0}</style>"
            "<h1>Prime Directive word lists</h1><p>Counted from the downloaded files as they are, menus and markup text included. The table shows the first 300 words; the .tsv files hold all of them.</p><main>" + "".join(cards) + "</main>")
