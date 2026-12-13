#!/usr/bin/env python3
"""Write the core's sanitizer catalogue (ptorrent_core.sanitizers.RULES) to the app's assets, so the editor's Sanitize step offers exactly the core's expressions.
Run from the repository root:  .venv/bin/python android/tools/gen_sanitizers.py   (a JVM test compares the asset's count and ids with this list)."""
import json
import os

from ptorrent_core import sanitizers

OUT = os.path.join(os.path.dirname(__file__), "..", "PTorrentApp", "app", "src", "main", "assets", "sanitizers.json")
rules = [{k: r[k] for k in ("id", "name", "kind", "description", "names", "regex", "actions", "explain")} for r in sanitizers.RULES]
with open(OUT, "w", encoding="utf-8") as f:
    json.dump(rules, f, ensure_ascii=False, indent=1)
print(f"{len(rules)} rules written to {os.path.normpath(OUT)}")
