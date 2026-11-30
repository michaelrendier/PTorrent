# Prime Directive list builder

Creates and keeps up to date the lists behind Cody's three Prime Directive corpora, and writes them as `.ptorrent` files that PTorrent crawls slowly (5 s per host, robots honoured).

| | What it is | Size |
|---|---|---|
| **Prime Directive I: Foundations** | the **analytical mind**: the mathematical and scientific lineage as text. The mathematics has to be correct | small (cap 1,500 seeds) |
| **Prime Directive II: Meaning** | the **thinking mind**: philosophy and literature as lived narrative. The philosophy need not be correct | small (cap 1,500 seeds) |
| **Prime Directive III: Ptolemy's War Corpus** | the history of warfare and conquest, **the cost of war** (human: deaths, casualties, refugees, famine; economic: spending, damage) and what victims and survivors said. Ptolemy is a librarian: no weapon-making manuals | **huge**: tens of thousands of seeds, split into parts of 10,000 |

PD I and PD II are kept apart and never merged. The Stanford Encyclopedia of Philosophy is not in any `.ptorrent` (it is a personal reading copy).

## Run it

From the repository root, with the repository's `.venv`:

```sh
.venv/bin/python -m aggregators.prime_directives.pd_lists build      # first full run (hours: 5 s between requests); safe to stop and run again
.venv/bin/python -m aggregators.prime_directives.pd_lists update     # re-fetch failures, anything older than 30 days and anything new, then re-assemble
.venv/bin/python -m aggregators.prime_directives.pd_lists status     # what is done; every failure with its reason
.venv/bin/python -m aggregators.prime_directives.pd_lists assemble   # rewrite the .ptorrent files from what is already fetched (no network)
.venv/bin/python -m aggregators.prime_directives.pd_lists import OLD_DIR   # bring in an older harvest.json / expand.json / cats.json / enum2.json
```

For a long run, give it its own unit so it survives the terminal and cannot take the desktop down:

```sh
systemd-run --user --unit=pd-lists -p MemoryMax=1G -p Nice=10 -p IOSchedulingClass=idle \
  -p StandardOutput=append:$HOME/.local/share/ptorrent/prime_directives/run.log -p StandardError=append:$HOME/.local/share/ptorrent/prime_directives/run.log \
  $PWD/.venv/bin/python -u -m aggregators.prime_directives.pd_lists build
```

Options: `--data DIR` (default `~/.local/share/ptorrent/prime_directives`, or `PD_DATA`), `--max-age-days 30`, `--depth 3` and `--cat-cap 3000` (the category trees), `--part-size 10000`, `--skip lists,expand,categories,catfilter,verify`. `PD_DELAY` sets the seconds between requests (default 5).

## Steps

| Step | Reads | Writes (under `--data`) |
|------|-------|-------------------------|
| `lists` | the PD III Wikipedia list pages, the "Lists of massacres" sub-lists and the COST pages (`sources.PD3_LISTS`) | `harvest.json` |
| `expand` | the PD I and PD II pages (`sources.PD1_PAGES`, `PD2_PAGES`) | `expand.json` |
| `categories` | Wikipedia category trees (`sources.CATEGORY_ROOTS`), breadth-first, depth and count capped, only subcategories whose name is about war, atrocity, testimony or cost | `categories.json` |
| `catfilter` | the categories of each list-page title; keeps war and cost articles, drops people and the rest | `cats.json`, `filtered.json` |
| `verify` | `testimony_seeds.txt` and `cost_of_war_seeds.txt`: each URL is requested once (5 s per host); only a 2xx is included | `verified.json` |
| `assemble` | everything above, plus `enumerated.json` (USHMM sitemap articles) | `out/pd1_foundations.ptorrent`, `out/pd2_meaning.ptorrent`, `out/pd3_war_001.ptorrent` … |

PD III order inside the files: verified testimony and cost sources first, then the cost-of-war articles, then the history. Every `.ptorrent` is checked with the core's own parser before it is written. Nothing is written into `ptorrents/`: copy a finished file there, or add it as a job in the web face (File ▸ Add .ptorrent as a job), when you are ready.

## What was wrong before (2026-11-30), and the fix

| Defect | Fix |
|--------|-----|
| The chained shell watchers used `pgrep -f build_list.py`, which matches the watcher's own command line, so `expand.py` and `catfilter.py` never ran | one orchestrator, one `flock` on `pd.lock` (a second run refuses, naming the pid), every step in order |
| 16 of 152 list pages (sieges, camps, ethnic cleansing, conflicts in Africa and Asia ...) returned **0 titles with no error**: the page is a bullet list and only tables were read; an empty page was stored as success and never retried | tables, else bullets, in one API call; a page that is still empty is `empty` (a failure), shown by `status` and retried on every run. After the fix "List of sieges" gave 1,906 titles |
| `catfilter` read only the first page of category results (no `continue`), so a title with many categories could be wrongly dropped | `continue` is followed everywhere (tests `test_catfilter_follows_continue`, `test_category_walk_follows_continue_…`) |
| Results lived in a session scratchpad | durable `--data` directory; `import` brings the old results in |
| Three API calls per page, a 2.5 s delay measured after each request, no `maxlag` | one call per page, 5 s measured from the previous request, `maxlag`, `Retry-After` honoured, give up after 8 tries |
| No script produced the `.ptorrent` files | `assemble` |

## Tests

```sh
.venv/bin/python -m pytest aggregators/prime_directives/tests -q     # offline: a fake Wikipedia API; nothing touches the network
```

Sources and licences: article titles come from Wikipedia's public API (CC BY-SA; the text is fetched by the `.ptorrent` crawl, politely, for local reading). Candidate testimony and cost sources are public pages; robots.txt is honoured by the core's crawler and a paywall or login page is a stop.
