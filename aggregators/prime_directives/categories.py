"""Walk Wikipedia category trees breadth-first, politely, resumably. The big lever for PD III.

Subcategories are followed only if their NAME looks like war, atrocity, testimony or cost (CAT_EVENT) and is not fiction or maintenance (CAT_NOT); depth and the number of categories
are capped (a category tree drifts: Wars -> ... -> everything). Each category is fetched once, with ``continue`` followed until the list is complete (the old filter stopped at the first
page of results and dropped the rest silently). Results are cached, so an interrupted run resumes and an update re-fetches only categories older than ``max_age_days``.
"""
from . import sources, wp


def members(cat: str) -> dict:
    pages, subs, cont = [], [], {}
    while True:
        d = wp.api(action="query", list="categorymembers", cmtitle=cat, cmlimit="500", cmtype="page|subcat", cmnamespace="0|14", **cont)
        for m in d["query"]["categorymembers"]:
            (subs if m.get("ns") == 14 else pages).append(m["title"])
        if "continue" in d:
            cont = d["continue"]
        else:
            return {"pages": pages, "subcats": subs}


def allowed(cat: str) -> bool:
    name = cat.split(":", 1)[-1]
    return bool(sources.CAT_EVENT.search(name)) and not sources.CAT_NOT.search(name)


def walk(cache: dict, save, roots, depth: int, cap: int, fresh, log=print) -> dict:
    """``cache`` = {category: {pages, subcats, fetched, depth}}; ``fresh(entry)`` says whether a cached entry is current; ``save()`` is called after every fetch."""
    queue, seen = [(r, 0) for r in roots], set()
    while queue:
        cat, dp = queue.pop(0)
        if cat in seen:
            continue
        seen.add(cat)
        e = cache.get(cat)
        if not (e and fresh(e)):
            try:
                e = dict(members(cat), depth=dp)
            except wp.WpError as ex:
                cache[cat] = {"pages": [], "subcats": [], "error": str(ex)[:120], "depth": dp}
                save(); log(f"  {cat}: ERROR {ex}")
                continue
            from .pd_lists import now_iso
            e["fetched"] = now_iso(); cache[cat] = e; save()
            log(f"  {cat}: {len(e['pages'])} pages, {len(e['subcats'])} subcategories (depth {dp}, {len(seen)} visited)")
        if dp < depth:
            for s in e.get("subcats", []):
                if s not in seen and len(seen) + len(queue) < cap and allowed(s):
                    queue.append((s, dp + 1))
    return cache
