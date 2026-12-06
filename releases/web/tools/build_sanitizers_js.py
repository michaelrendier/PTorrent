"""Write releases/web/site/js/sanitizers.js from core/python/ptorrent_core/sanitizers.py (one source for the rules).  Run from the repository root."""
import json
import os
import sys

root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, os.path.join(root, "core", "python"))


def text() -> str:
    from ptorrent_core.sanitizers import RULES
    return "// GENERATED from core/python/ptorrent_core/sanitizers.py by releases/web/tools/build_sanitizers_js.py: do not edit here.\nconst SANITIZERS = " + json.dumps(RULES, ensure_ascii=False, indent=1) + ";\n"


if __name__ == "__main__":
    with open(os.path.join(root, "releases", "web", "site", "js", "sanitizers.js"), "w", encoding="utf-8") as f:
        f.write(text())
