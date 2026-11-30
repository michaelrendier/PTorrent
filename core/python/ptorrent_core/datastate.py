"""Where a data set is in its life on this machine (Cody 2026-11-30; rules in RedPages/ENGINE_RULES.txt).

DOWNLOADED -> EVALUATING -> USED | FAILED. The LOCAL EVALUATOR ENGINE marks the data USED when every evaluation module the .ptorrent declares has run over it and finished.
The local engine keeps the data (USED is what makes discarding possible; discarding is a separate, deliberate step: DISCARDED). The in situ engine never downloads a data set,
so it has no state here: it uses each piece and discards it at once.
A FAILED evaluation stays on record (``module_runs``); a new evaluation starts from FAILED or USED again.
"""
from __future__ import annotations

from ._util import now_iso
from .errors import PtErr, PtError

STATES = ("DOWNLOADED", "EVALUATING", "USED", "FAILED", "DISCARDED")
ALLOWED = {
    None: {"DOWNLOADED"},
    "DOWNLOADED": {"EVALUATING", "DISCARDED"},
    "EVALUATING": {"USED", "FAILED"},
    "USED": {"EVALUATING", "DISCARDED"},
    "FAILED": {"EVALUATING", "DISCARDED"},
    "DISCARDED": {"DOWNLOADED"},               # fetched again
}


class DataState:
    def __init__(self, db):
        self.db = db

    def get(self, job_id: str) -> dict | None:
        r = self.db.query_one("SELECT job_id,state,updated,detail FROM data_state WHERE job_id=?", (job_id,))
        return dict(r) if r else None

    def state(self, job_id: str):
        r = self.get(job_id)
        return r["state"] if r else None

    def set(self, job_id: str, state: str, detail: str = "") -> dict:
        if state not in STATES:
            raise PtError(PtErr.E_PARSE, f"unknown data state {state!r}")
        cur = self.state(job_id)
        if cur == state:
            self.db.execute("UPDATE data_state SET updated=?, detail=? WHERE job_id=?", (now_iso(), detail, job_id))
        elif state not in ALLOWED.get(cur, set()):
            raise PtError(PtErr.E_PARSE, f"a data set cannot go from {cur} to {state}")
        else:
            self.db.execute("INSERT INTO data_state(job_id,state,updated,detail) VALUES(?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET "
                            "state=excluded.state, updated=excluded.updated, detail=excluded.detail", (job_id, state, now_iso(), detail))
        return self.get(job_id)

    def listing(self) -> list[dict]:
        return [dict(r) for r in self.db.query("SELECT job_id,state,updated,detail FROM data_state ORDER BY job_id")]
