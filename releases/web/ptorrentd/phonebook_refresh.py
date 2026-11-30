"""Regular phonebook re-verification, run by the daemon (Cody 2026-11-30: "the daemon should trigger a regular update").

Every ``interval`` seconds (default 900 = 15 min) the daemon looks for phonebook entries that are **due**: never verified, status ``UNKNOWN``, or last verified more than
``max_age_days`` (default 7) ago. It verifies at most ``batch`` of them per pass (default 20), never-verified first, then the oldest, so a 400-entry phonebook is fully re-checked in
about two days at one request per entry and no host is hit in a burst. Each entry is checked by the engine's own ``phonebook_verify(key)`` (a HEAD request, 8 s timeout, recorded
as a PHONEBOOK_VERIFY custody transaction), so the result is exactly what the Verify now button produces. ``interval`` 0 switches the schedule off.

This is a web-layer scheduler over the core's verb; the core is unchanged. The core's rule that any HTTP error is ``DEAD`` (``STALE`` is never produced there) is a separate open item in TODO.md.
"""
import threading
import time


class PhonebookRefresher:
    def __init__(self, engine, interval=900, batch=20, max_age_days=7, today=None, verify=None):
        self.engine = engine
        self.interval, self.batch, self.max_age_days = int(interval), int(batch), int(max_age_days)
        self.today = today or (lambda: time.strftime("%Y-%m-%d", time.gmtime()))
        self.verify = verify or engine.phonebook_verify               # injectable, so tests need no network
        self._lock = threading.Lock()
        self.state = {"last_run": None, "last_checked": 0, "last_error": None, "runs": 0, "checked_total": 0}

    @staticmethod
    def _days(a: str, b: str) -> int:
        from datetime import date
        return (date.fromisoformat(b) - date.fromisoformat(a)).days

    def due(self) -> list:
        """Keys due for verification, never-verified first, then oldest last_verified."""
        today, rows = self.today(), self.engine.db.query("SELECT key, verify_status, last_verified FROM phonebook")
        out = []
        for r in rows:
            lv = (r["last_verified"] or "")[:10]
            if not lv or r["verify_status"] == "UNKNOWN":
                out.append(("", r["key"]))
                continue
            try:
                if self._days(lv, today) >= self.max_age_days:
                    out.append((lv, r["key"]))
            except ValueError:
                out.append(("", r["key"]))                            # an unreadable date is treated as never verified
        out.sort()
        return [k for _, k in out]

    def tick(self) -> dict:
        """One pass. Does nothing if a pass is still running or the schedule is off. Never raises (a failed entry is counted and the pass goes on)."""
        if self.interval <= 0 or not self._lock.acquire(blocking=False):
            return {"skipped": True}
        try:
            keys, checked = self.due()[: self.batch], 0
            for k in keys:
                try:
                    self.verify(k)
                    checked += 1
                except Exception as ex:                               # one bad entry must not stop the rest, and nothing is hidden: the error is kept in the status
                    self.state["last_error"] = f"{k}: {type(ex).__name__}: {ex}"[:300]
            self.state.update(last_run=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), last_checked=checked, runs=self.state["runs"] + 1,
                              checked_total=self.state["checked_total"] + checked)
            return {"checked": checked}
        finally:
            self._lock.release()

    def status(self) -> dict:
        return {"enabled": self.interval > 0, "interval_seconds": self.interval, "batch": self.batch, "max_age_days": self.max_age_days,
                "due": len(self.due()) if self.interval > 0 else None, **self.state}
