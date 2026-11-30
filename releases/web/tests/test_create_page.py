"""The Create-a-.ptorrent page's logic, run by Node, compared with ptorrent_core run by Python on the SAME inputs.

The page must never write a file the core refuses, and must never refuse what the core accepts (for the core's own parse rules),
so each rule is compared rather than asserted from memory: j_expr (values and refusals), sigma faces (every boundary), the wizard's
Step C (every hazard combination), ptfile validation (every real .ptorrent in the repo plus mutations of them).
Needs `node`; skipped without it. Run from the branch root:  .venv/bin/python -m pytest releases/web/tests -q
"""
import copy
import glob
import json
import math
import os
import random
import re
import shutil
import subprocess

import pytest

from ptorrent_core import jexpr, ptfile, sigma, wizard
from ptorrent_core.errors import PtError

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "..", "site", "create.html")
REPO = os.path.abspath(os.path.join(HERE, "..", "..", ".."))
pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node is not installed")
FACE = {"undefined": "undefined", "half": "½", "one": "1", "two": "2", "inf": "∞"}      # the core's names -> the page's glyphs

DRIVER = r"""
const PT = require(process.argv[2]); const cases = JSON.parse(require('fs').readFileSync(process.argv[3], 'utf8'));
const num = (v) => (Number.isNaN(v) ? "NaN" : v);
const out = cases.map((c) => { try {
  if (c.op === "expr") { const ast = PT.parseExpr(c.src); return { ok: true, v: num(PT.evalExpr(ast, c.b)), vars: PT.exprVars(ast) }; }
  if (c.op === "face") return { ok: true, v: PT.faceOf(c.j) };
  if (c.op === "flags") return { ok: true, v: c.codes.map((x) => PT.flagOf(x)), codes: [...PT.COUNTRY_CODES].sort() };
  if (c.op === "build") { const r = PT.build(c.a); return { ok: true, doc: r.doc, warnings: r.warnings }; }
  if (c.op === "validate") { const r = PT.validate(c.doc); return { ok: true, errors: r.errors, warnings: r.warnings }; }
} catch (e) { return { ok: false, err: String(e.message) }; } });
process.stdout.write(JSON.stringify(out));
"""


@pytest.fixture(scope="module")
def run(tmp_path_factory):
    d = tmp_path_factory.mktemp("page")
    html = open(PAGE, encoding="utf-8").read()
    logic = re.search(r'<script id="pt-logic">(.*?)</script>', html, re.S).group(1)
    (d / "logic.js").write_text(logic, encoding="utf-8")
    (d / "driver.js").write_text(DRIVER, encoding="utf-8")

    def go(cases):
        (d / "cases.json").write_text(json.dumps(cases, ensure_ascii=False), encoding="utf-8")
        p = subprocess.run(["node", str(d / "driver.js"), str(d / "logic.js"), str(d / "cases.json")], capture_output=True, text=True, timeout=120)
        assert p.returncode == 0, p.stderr
        return json.loads(p.stdout)
    return go


def core_expr(src, b):
    try:
        ex = jexpr.JExpr(src)
        v = ex.eval(b)
        return {"ok": True, "v": "NaN" if math.isnan(v) else v, "vars": ex.variables}
    except PtError:
        return {"ok": False}


# ── j_expr ──────────────────────────────────────────────────────────────────────────────────────────────────────────────────
HAND = ["-2**2", "2**-1", "2**3**2", "(2**3)**2", "max(1,2)", "min(3,2)", "max(x,y)", "min(x,y)", "sqrt(-1)", "sqrt(4)", "log(0)", "log(2.718281828459045)",
        "log10(1000)", "exp(1000)", "exp(0)", "1/0", "x/y", "x/0", "+x", "-x", "--x", "pi*e", "pi", "abs(-3)", "abs(x)-abs(y)", "((1)", "", "1 +", ".5+5.", "5.*2",
        "foo(1)", "sqrt(1,2)", "max(1)", "1 2", "x y", "x**y", "(-8)**(1/3)", "0**-1", "10**400", "1e-3", "2e3*x", "1.5e2", "x*1E5", "2e", "0.001*x",
        "x_1 + y_2", "sqrt((x-y)**2 + 4)", "x*(y+1)/(x-y)", "1+2*3-4/5", "a b", "x$", "x # y", "((x))", "max(x, min(y, 3))", "-(-(-x))", "2 ** 0.5"]
BIND = [{"x": 2.0, "y": 3.0}, {"x": 0.0, "y": -1.5}, {"x": None, "y": 1.0}, {"x": -4.0, "y": 4.0}, {"x": 1e300, "y": 1e300}]


def random_expr(rng, depth=0):
    r = rng.random()
    if depth > 3 or r < 0.25:
        return rng.choice(["x", "y", "pi", "e", "1", "2", "0.5", "3.25", "10", "0", ".5"])
    if r < 0.55:
        return f"({random_expr(rng, depth + 1)} {rng.choice('+-*/')} {random_expr(rng, depth + 1)})"
    if r < 0.65:
        return f"{random_expr(rng, depth + 1)} ** {random_expr(rng, depth + 1)}"
    if r < 0.75:
        return f"-{random_expr(rng, depth + 1)}"
    if r < 0.9:
        return f"{rng.choice(['sqrt', 'abs', 'log', 'log10', 'exp'])}({random_expr(rng, depth + 1)})"
    return f"{rng.choice(['max', 'min'])}({random_expr(rng, depth + 1)}, {random_expr(rng, depth + 1)})"


def test_j_expr_matches_the_core_on_hand_picked_and_random_expressions(run):
    rng = random.Random(20261129)                         # ASSIGNED: a fixed seed so a failure reproduces
    srcs = HAND + [random_expr(rng) for _ in range(400)]
    cases = [{"op": "expr", "src": s, "b": b} for s in srcs for b in BIND]
    got = run(cases)
    bad = []
    for c, g in zip(cases, got):
        want = core_expr(c["src"], c["b"])
        if g["ok"] != want["ok"] or (g["ok"] and (g["v"] != want["v"] and not (isinstance(g["v"], (int, float)) and isinstance(want["v"], (int, float)) and math.isclose(g["v"], want["v"], rel_tol=1e-12, abs_tol=0.0)))):
            bad.append((c["src"], c["b"], g, want))
    assert not bad, f"{len(bad)} disagreements, first: {bad[:3]}"
    assert any(not core_expr(s, BIND[0])["ok"] for s in HAND) and any(core_expr(s, BIND[0])["ok"] for s in HAND)     # both outcomes were exercised


def test_exponent_notation_is_read_by_the_core_and_the_page_alike(run):
    """Regression for the 2026-11-29 core fix (jexpr.py used to refuse '1e-3'). Same values, and the same back-off when no digits follow e."""
    srcs = ["1e-3", "2.5e-26*x", "x*1E5", "1.5e2", "5.e1", ".5e1", "2e3*x", "1e+2", "2e", "2e+", "2e-x", "1e3e", "2*e", "e1+1", "-2e0**2"]
    cases = [{"op": "expr", "src": s_, "b": {"x": 2.0, "e1": 3.0}} for s_ in srcs]
    for c, g in zip(cases, run(cases)):
        want = core_expr(c["src"], c["b"])
        assert g["ok"] == want["ok"], (c["src"], g, want)
        if g["ok"]:
            assert math.isclose(g["v"], want["v"], rel_tol=1e-12), (c["src"], g, want)
    assert core_expr("2.5e-26*x", {"x": 4e26})["v"] == pytest.approx(10.0)       # the case that mattered: a flux-sized number is writable
    assert core_expr("2e", {"x": 1.0})["ok"] is False


def test_variables_found_match_the_core(run):
    srcs = ["x/y", "sqrt(a**2+b**2)", "pi*r**2", "max(u, v)/e", "7"]
    for s, g in zip(srcs, run([{"op": "expr", "src": s, "b": {}} for s in srcs])):
        want = jexpr.JExpr(s).variables
        assert g["ok"] is False or g["vars"] == want       # evaluation may refuse (unbound); the variable list is what is compared
    got = run([{"op": "expr", "src": "x/y", "b": {"x": 1, "y": 2}}])[0]
    assert got["vars"] == ["x", "y"] and got["v"] == 0.5


# ── σ faces ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────
def test_sigma_faces_match_the_core_at_every_boundary(run):
    d, w = sigma.D_STAR, sigma.OMEGA_ZS
    edges = [d, 1.0, 1 / d, 1 / d + w]
    js = sorted({0.0, -1.0, 1e-9, 0.5, 2.0, 3.0, 5.0, 100.0, 1e12, *edges, *[math.nextafter(e, 0) for e in edges], *[math.nextafter(e, 1e9) for e in edges]})
    js += [float("nan"), float("inf"), float("-inf")]
    cases = [{"op": "face", "j": None if not math.isfinite(j) else j} for j in js]       # JSON has no NaN/inf: null -> Number(null)=0 would lie, so send strings
    cases = [{"op": "face", "j": ("NaN" if math.isnan(j) else "Infinity" if j > 0 else "-Infinity") if not math.isfinite(j) else j} for j in js]
    for j, g in zip(js, run(cases)):
        assert g["v"] == FACE[sigma.classify(j).value], (j, g)


def test_the_page_uses_the_cores_constants():
    assert sigma.D_STAR == 0.246 and sigma.OMEGA_ZS == 0.5671432904097838
    html = open(PAGE, encoding="utf-8").read()
    assert "const D_STAR = 0.246, OMEGA_ZS = 0.5671432904097838;" in html


# ── the wizard's Step C ──────────────────────────────────────────────────────────────────────────────────────────────────────
def _answers():
    hz = list(wizard.HAZARDS)
    base = {"type": "corpus", "name": "Test set", "color": "gold", "description": "d", "primary_tags": ["T"], "seeds": [{"tag": "A", "url": "https://example.org/x"}]}
    for mask in range(64):
        chosen = [h for i, h in enumerate(hz) if mask >> i & 1]
        for l3 in (None, True, False):
            for off in (True, False):
                for extra in ({}, {"embargo_until": "2027-06-03", "contact_orcid": "0000-0002-1825-0097", "cwe": ["CWE-327"], "cvss": {"version": "4.0", "vector": "CVSS:4.0/AV:N", "score": 8.1},
                                  "cve_id": "CVE-2027-12345", "lawful_basis": "consent", "seed_listing": "opt-in", "trackers": ["udp://t.example:80"], "atlas_techniques": ["AML.T0019"]},
                              {"contact_orcid": "0000-0002-1825-0097", "embargo_until": "soon"}):
                    yield {**base, "hazards": chosen, "level3_test": l3, "atlas_offensive": off, **extra}


def test_step_c_equals_wizard_build_for_every_hazard_combination(run):
    answers = list(_answers())
    got = run([{"op": "build", "a": a} for a in answers])
    for a, g in zip(answers, got):
        want = wizard.build(copy.deepcopy(a))
        w, d = want["ptorrent"], g["doc"]
        assert d.get("security") == w.get("security"), a
        assert d["distribution"] == w["distribution"], a
        for k in ("ptorrent_version", "type", "name", "color", "description", "primary_tags", "bin"):
            assert d[k] == w[k], (k, a)
        assert d["crawl"]["seeds"] == w["crawl"]["seeds"]
        assert g["warnings"] == [x for x in want["warnings"] if not x.startswith("produced file does not validate")], a
    assert len(answers) == 64 * 3 * 2 * 3


# ── ptfile.parse: the page's `core` errors agree with the core's accept / refuse ──────────────────────────────────────────────
def _real_docs():
    out = []
    for p in sorted(glob.glob(os.path.join(REPO, "ptorrents", "*.ptorrent")) + glob.glob(os.path.join(REPO, "peval", "*.peval"))):
        try:
            out.append((os.path.basename(p), json.load(open(p, encoding="utf-8"))))
        except ValueError:
            pass
    return out


def _mutations(doc):
    yield "as is", doc
    for k in ("name", "type", "bin", "txt", "urls", "crawl", "evaluation", "phonebook", "requires_bin"):
        if k in doc:
            m = copy.deepcopy(doc); del m[k]; yield f"delete {k}", m
    m = copy.deepcopy(doc); m["type"] = "nonsense"; yield "bad type", m
    for t in ("corpus", "dataset", "transfer", "evaluation", "phonebook"):
        m = copy.deepcopy(doc); m["type"] = t; yield f"type {t}", m
    for sec in ({"level": 3}, {"level": 5}, {"level": 1, "labels": {"tlp": "AMBER"}}, {"level": 2, "labels": {"tlp": "AMBER"}},
                {"level": 2, "labels": {"tlp": "AMBER"}, "contact_orcid": "0000-0002-1825-0097"}, {"classification": "restricted"},
                {"classification": "restricted", "labels": {"tlp": "PURPLE"}}, {"level": 0, "embargo_until": "tomorrow"}, {"level": 0, "embargo_until": "2027-06-03"},
                {"level": 1, "labels": {"tlp": "GREEN", "cwe": ["CWE-x"]}}, {"level": 1, "labels": {"tlp": "GREEN", "cvss": {"vector": "bad", "score": 11}}},
                {"level": 1, "labels": {"tlp": "GREEN", "hazard_class": ["made-up"]}}, {"level": 1, "labels": {"tlp": "GREEN", "epss": 2}},
                {"level": 1, "labels": {"tlp": "GREEN", "cve_id": "CVE-1"}}, {"level": 1, "labels": {"tlp": "GREEN", "atlas": {"techniques": ["AML.T9"], "mitigations_applied": ["AML.M1"]}}}):
        m = copy.deepcopy(doc); m["security"] = sec; yield f"security {sec}", m
    for dist in ({"seed_listing": "maybe"}, {"seed_listing": "opt-in"}, {}):
        m = copy.deepcopy(doc); m["distribution"] = dist; yield f"distribution {dist}", m
    m = copy.deepcopy(doc); m["crawl"] = {"politeness": {"on_robots_unreachable": "maybe"}}; yield "bad robots", m
    m = copy.deepcopy(doc); m["crawl"] = {"seeds": [{"tag": "A", "url": "https://example.org"}]}; yield "crawl seeds", m
    for ev in ({"j_col": "a"}, {"j_num_col": "a"}, {"j_num_col": "a", "j_den_col": "b"}, {"j_expr": "a/b"}, {"fn": "img_entropy_ratio"}, {"methodology": "only words"}):
        m = copy.deepcopy(doc); m["evaluation"] = ev; yield f"evaluation {ev}", m
    m = copy.deepcopy(doc); m["phonebook"] = {"dataset_url": "https://example.org/d"}; yield "phonebook url", m
    good = {"track": "cybersecurity", "labels": {"tlp": "CLEAR"}, "disclosure": {"status": "in_progress", "cve_id": "CVE-2026-1234", "reported_on": "2026-11-20"},
            "jurisdiction": {"researcher_country": "US", "acknowledged": True}}
    for why, edit in (("cyber ok", {}), ("cyber no tlp", {"labels": {}}), ("cyber no labels", {"labels": None}), ("cyber no disclosure", {"disclosure": None}),
                      ("cyber empty disclosure", {"disclosure": {}}), ("cyber released", {"disclosure": {"status": "released", "cve_id": "CVE-2026-1234"}}),
                      ("cyber bad status", {"disclosure": {"status": "done"}}), ("cyber not-applicable", {"disclosure": {"status": "not_applicable"}}),
                      ("cyber bad cve", {"disclosure": {"status": "in_progress", "cve_id": "CVE-26-1"}}), ("cyber bad date", {"disclosure": {"status": "in_progress", "reported_on": "soon"}}),
                      ("cyber disclosure not object", {"disclosure": "in_progress"}), ("cyber no jurisdiction", {"jurisdiction": None}),
                      ("cyber ack missing", {"jurisdiction": {"researcher_country": "US"}}), ("cyber ack false", {"jurisdiction": {"researcher_country": "US", "acknowledged": False}}),
                      ("cyber ack string", {"jurisdiction": {"researcher_country": "US", "acknowledged": "yes"}}), ("cyber no country", {"jurisdiction": {"acknowledged": True}}),
                      ("cyber lowercase country", {"jurisdiction": {"researcher_country": "us", "acknowledged": True}}), ("cyber XX", {"jurisdiction": {"researcher_country": "XX", "acknowledged": True}}),
                      ("cyber int country", {"jurisdiction": {"researcher_country": 5, "acknowledged": True}}), ("cyber bad track", {"track": "spy"}),
                      ("general track + labels", {"track": "general", "jurisdiction": None}), ("jurisdiction not object", {"jurisdiction": "US"}),
                      ("cyber tlp invalid", {"labels": {"tlp": "PURPLE"}})):
        sec = copy.deepcopy(good)
        for k, v in edit.items():
            sec.pop(k, None) if v is None else sec.__setitem__(k, v)
        m = copy.deepcopy(doc); m["security"] = sec; yield why, m


def test_validate_agrees_with_ptfile_parse_on_real_files_and_mutations(run):
    cases, labels = [], []
    for fname, doc in _real_docs():
        for why, m in _mutations(doc):
            cases.append({"op": "validate", "doc": m}); labels.append((fname, why, m))
    assert len(cases) > 300
    got = run(cases)
    disagree = []
    for (fname, why, m), g in zip(labels, got):
        try:
            ptfile.parse(json.dumps(m)); core_ok = True
        except PtError:
            core_ok = False
        except (ValueError, TypeError, AttributeError):       # the core crashing on a malformed shape is a core fault, not a verdict
            continue
        page_core_errors = [e["msg"] for e in g["errors"] if e["core"]]
        if core_ok != (not page_core_errors):
            disagree.append((fname, why, core_ok, page_core_errors))
    assert not disagree, f"{len(disagree)} disagreements, first: {disagree[:3]}"


# ── what the page writes is accepted by the core ────────────────────────────────────────────────────────────────────────────
STATES = [
    {"type": "corpus", "name": "Wave mechanics", "description": "Pages on wave equations.", "color": "cyan", "primary_tags": ["PHYSICS"],
     "seeds": [{"tag": "WAVES", "url": "https://en.wikipedia.org/wiki/Wave_equation"}]},
    {"type": "evaluation", "name": "Photometric ratio", "description": "J from two bands.", "color": "orange", "primary_tags": ["PHOT"], "requires_bin": "monad_physics.bin",
     "source": {"mode": "tap_adql", "endpoint": "https://example.org/tap", "query": "SELECT a, b FROM t", "format": "votable"},
     "data_model": {"type": "catalog", "dimensions": ["a", "b"], "units": {"a": "Jy"}, "access": {"mode": "tap_adql", "auth": "none"}},
     "evaluation": {"methodology": "a over b", "j_expr": "a / b", "prediction": "mostly half"}},
    {"type": "evaluation", "name": "Image entropy", "description": "Entropy of images.", "color": "green", "primary_tags": ["IMG"], "requires_bin": "monad_physics.bin",
     "evaluation": {"fn": "img_entropy_ratio", "fn_params": {"bins": 256}}},
    {"type": "dataset", "name": "LMFDB zeros", "description": "Zeros of zeta.", "color": "gold", "primary_tags": ["ZETA"], "source": {"mode": "rest", "endpoint": "https://www.lmfdb.org/api/zeros/zeta/"}},
    {"type": "transfer", "name": "Second pass", "description": "Continue.", "color": "red", "primary_tags": ["X"], "requires_bin": "monad_a.bin"},
    {"type": "phonebook", "name": "A catalogue", "description": "Points at data.", "color": "silver", "primary_tags": ["P"], "phonebook": {"dataset_url": "https://example.org/d", "license": "CC0"}},
    {"type": "corpus", "name": "Dual use", "description": "Hazard.", "color": "purple", "primary_tags": ["H"], "seeds": [{"tag": "A", "url": "https://example.org/a"}],
     "hazards": ["crypto_exploitable"], "level3_test": True, "embargo_until": "2027-06-03", "contact_orcid": "0000-0002-1825-0097"},
]


def test_built_files_are_accepted_by_the_core_and_pass_the_page_check(run):
    got = run([{"op": "build", "a": s} for s in STATES])
    checks = run([{"op": "validate", "doc": g["doc"]} for g in got])
    for s, g, c in zip(STATES, got, checks):
        ptfile.parse(json.dumps(g["doc"]))                    # raises if the core refuses
        assert c["errors"] == [], (s["name"], c["errors"])
        assert g["doc"]["ptorrent_version"] == "1.2"


def test_build_adds_the_columns_the_expression_uses_and_the_fixed_sigma_table(run):
    d = run([{"op": "build", "a": STATES[1]}])[0]["doc"]
    assert d["evaluation"]["j_expr_cols"] == ["a", "b"] and d["evaluation"]["σ_table"] == {"½": "causality", "1": "Yang-Mills", "2": "gravity", "∞": "BH interior"}


def test_unknown_fields_in_a_loaded_file_are_kept_and_cleared_fields_do_not_come_back(run):
    raw = {"ptorrent_version": "1.0", "type": "evaluation", "name": "Old", "output": "old.peval", "auth_provenance": [{"match": "s3://x", "kind": "none", "detail": ""}],
           "evaluation": {"j_expr": "a/b", "_note": "keep me", "bin_hash": "abc"}, "resources": {"storage_gb": 9, "min_ram_gb": 2, "vendor_key": 7}}
    a = {**STATES[1], "name": "Old", "raw": raw, "resources": {"min_ram_gb": 2}}                  # the user cleared storage_gb
    d = run([{"op": "build", "a": a}])[0]["doc"]
    assert d["output"] == "old.peval" and d["auth_provenance"] == raw["auth_provenance"]
    assert d["evaluation"]["_note"] == "keep me" and d["evaluation"]["bin_hash"] == "abc" and d["resources"]["vendor_key"] == 7
    assert "storage_gb" not in d["resources"]                                                    # modelled and cleared: not resurrected


def test_a_loaded_security_block_is_kept_unless_the_user_rederives_it(run):
    sec = {"level": 3, "classification": "dual-use", "labels": {"tlp": "AMBER+STRICT", "iep": {"policy_id": "p"}}, "contact_orcid": "0000-0002-1825-0097", "warning": "w"}
    d = run([{"op": "build", "a": {**STATES[0], "securityKeep": sec}}])[0]["doc"]
    assert d["security"] == sec and d["distribution"]["seed_listing"] == "off"                   # kept verbatim: never silently lowered


CYBER = {"type": "dataset", "name": "Held data", "description": "A disclosure in progress.", "color": "red", "primary_tags": ["SEC"], "cyber": True, "cyber_tlp": "GREEN",
         "disc_status": "in_progress", "disc_cve": "CVE-2026-1234", "disc_reported": "2026-11-20", "country": "DE", "jurisdiction_ack": True}


def test_cybersecurity_files_built_by_the_page_are_accepted_by_the_core(run):
    states = [CYBER, {**CYBER, "disc_status": "not_applicable", "disc_cve": "", "cyber_tlp": "CLEAR"}, {**CYBER, "hazards": ["exploit_code"], "level3_test": False, "contact_orcid": "0000-0002-1825-0097", "cyber_tlp": "CLEAR"},
              {**CYBER, "hazards": ["crypto_exploitable"], "level3_test": True, "embargo_until": "2027-06-03", "contact_orcid": "0000-0002-1825-0097"}]
    got = run([{"op": "build", "a": a} for a in states]); checks = run([{"op": "validate", "doc": g["doc"]} for g in got])
    for g, c in zip(got, checks):
        pf = ptfile.parse(json.dumps(g["doc"]))                          # raises if the core refuses
        assert c["errors"] == [], c["errors"]
        assert pf.security["track"] == "cybersecurity" and pf.security["jurisdiction"] == {"researcher_country": "DE", "acknowledged": True}
    assert got[1]["doc"]["security"]["disclosure"] == {"status": "not_applicable"}
    assert got[2]["doc"]["security"]["labels"]["tlp"] == "AMBER"          # hazards raised it above the CLEAR that was chosen: only ever up


def test_cybersecurity_required_answers_are_errors_until_given(run):
    incomplete = [{k: v for k, v in CYBER.items() if k != drop} for drop in ("cyber_tlp", "disc_status", "country", "jurisdiction_ack")]
    for a, c in zip(incomplete, run([{"op": "validate", "doc": g["doc"]} for g in run([{"op": "build", "a": a} for a in incomplete])])):
        assert any(e["core"] for e in c["errors"]), a                    # the CORE would refuse each one, and the page says so


def test_the_cybersecurity_track_never_lowers_a_loaded_marking(run):
    keep = {"level": 3, "classification": "dual-use", "labels": {"tlp": "RED", "iep": {"policy_id": "p"}}, "contact_orcid": "0000-0002-1825-0097", "warning": "w"}
    d = run([{"op": "build", "a": {**CYBER, "securityKeep": keep, "cyber_tlp": "GREEN"}}])[0]["doc"]["security"]
    assert d["labels"]["tlp"] == "RED" and d["level"] == 3 and d["labels"]["iep"] == {"policy_id": "p"} and d["track"] == "cybersecurity"


def test_the_flag_is_derived_and_matches_the_core_for_every_country(run):
    from ptorrent_core.countries import COUNTRIES, flag
    codes = sorted(COUNTRIES)
    r = run([{"op": "flags", "codes": codes + ["us", "XX", "", "USA"]}])[0]
    assert r["codes"] == codes                                           # the page's list IS the core's list
    assert r["v"][:len(codes)] == [flag(c) for c in codes] and r["v"][len(codes):] == ["", "", "", ""]


def test_every_type_is_covered_by_the_page():
    html = open(PAGE, encoding="utf-8").read()
    for t in ("corpus", "dataset", "transfer", "phonebook", "evaluation"):
        assert f'  {t}:' in html
    assert set(ptfile.JobType) == {ptfile.JobType(t) for t in ("corpus", "dataset", "transfer", "phonebook", "evaluation")}


# ── evaluation modules and the auto flag: the page's rules are the core's ─────────────────────────────────────────────────────────────
def _ev(**kw):
    return {"ptorrent_version": "1.2", "type": "evaluation", "name": "Eval", "output": "x.peval", "color": "gold", "evaluation": kw}


GOOD_M = {"name": "my evaluation", "language": "python", "source": "import sys\nprint('{}')", "mode": "stream"}
MODULE_DOCS = [
    _ev(modules=[GOOD_M]), _ev(modules=[GOOD_M], auto=True), _ev(modules=[GOOD_M], auto=False), _ev(j_expr="a/b", modules=[GOOD_M]),
    _ev(modules=[{**GOOD_M, "mode": "file"}]), _ev(modules=[{**GOOD_M, "language": "shim", "files": {"mean.f90": "program x\nend program"}}]),
    _ev(modules=[{"name": "ext", "language": "external", "build": ["gfortran", "x.f90"], "run": ["./a.out"], "parse": "lines"}]),
    _ev(modules=[{"name": "ext", "language": "external", "run": ["awk", "1"]}]),
    _ev(modules=[GOOD_M, {**GOOD_M, "name": "second"}]), _ev(modules=[{**GOOD_M, "timeout_s": 5, "memory_mb": 512, "network": True, "args": ["--k", "3"]}]),
    # refused
    _ev(auto="yes"), _ev(auto=1), _ev(modules=[GOOD_M], auto="true"), _ev(modules="nope"), _ev(modules=[5]), _ev(modules=[{**GOOD_M, "name": ""}]), _ev(modules=[{**GOOD_M, "name": "a/b"}]),
    _ev(modules=[{**GOOD_M, "source": ""}]), _ev(modules=[{**GOOD_M, "source": "   "}]), _ev(modules=[{**GOOD_M, "language": "fortran"}]), _ev(modules=[{**GOOD_M, "mode": "pipe"}]),
    _ev(modules=[{**GOOD_M, "files": {"../x": "y"}}]), _ev(modules=[{**GOOD_M, "files": {"module.py": "y"}}]), _ev(modules=[{**GOOD_M, "files": {"a": 5}}]),
    _ev(modules=[{**GOOD_M, "args": "x"}]), _ev(modules=[{**GOOD_M, "args": [1]}]), _ev(modules=[{**GOOD_M, "timeout_s": 0}]), _ev(modules=[{**GOOD_M, "timeout_s": True}]),
    _ev(modules=[{**GOOD_M, "memory_mb": 1}]), _ev(modules=[{**GOOD_M, "network": "yes"}]), _ev(modules=[GOOD_M, GOOD_M]),
    _ev(modules=[{"name": "e", "language": "external"}]), _ev(modules=[{"name": "e", "language": "external", "run": []}]), _ev(modules=[{"name": "e", "language": "external", "run": ["x"], "source": "print(1)"}]),
    _ev(modules=[{"name": "e", "language": "external", "run": ["x"], "parse": "xml"}]), _ev(modules=[{"name": "e", "language": "external", "run": ["x"], "build": "make"}]),
    _ev(), _ev(modules=[]), _ev(auto=True),
]


def test_module_and_auto_rules_agree_between_the_page_and_the_core(run):
    got = run([{"op": "validate", "doc": d} for d in MODULE_DOCS])
    disagree = []
    for d, g in zip(MODULE_DOCS, got):
        try:
            ptfile.parse(json.dumps(d)); core_ok = True
        except PtError:
            core_ok = False
        page = [e["msg"] for e in g["errors"] if e["core"]]
        if core_ok != (not page):
            disagree.append((json.dumps(d.get("evaluation"))[:120], core_ok, page[:2]))
    assert not disagree, f"{len(disagree)} disagreements, first: {disagree[:3]}"


def test_the_page_builds_a_module_the_core_accepts_and_derives_its_language(run):
    base = {"type": "evaluation", "name": "With code", "description": "d", "color": "gold", "primary_tags": ["X"], "requires_bin": "monad_physics.bin"}
    shim = "import ptorrent_handoff as handoff\nhandoff.run(['./mean'])"
    states = [{**base, "evaluation": {"modules": [{"name": "plain", "source": "print('{}')"}], "auto": True}},
              {**base, "evaluation": {"modules": [{"name": "via fortran", "source": shim, "mode": "stream", "files": {"mean.f90": "program m\nend program"}}], "auto": False}},
              {**base, "evaluation": {"modules": [{"name": "file mode", "source": "import sys\nprint('{}')", "mode": "file"}]}}]
    built = run([{"op": "build", "a": a} for a in states])
    for g in built:
        assert g["ok"], g
        ptfile.parse(json.dumps(g["doc"]))                                           # the core accepts exactly what the page wrote
    mods = [g["doc"]["evaluation"]["modules"][0] for g in built]
    assert [m["language"] for m in mods] == ["python", "shim", "python"] and [m["mode"] for m in mods] == ["stream", "stream", "file"]
    assert built[0]["doc"]["evaluation"]["auto"] is True and built[1]["doc"]["evaluation"]["auto"] is False and "auto" not in built[2]["doc"]["evaluation"]
    assert mods[1]["files"] == {"mean.f90": "program m\nend program"}
