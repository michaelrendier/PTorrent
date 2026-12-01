"""Presence: ONLINE (green), PASSIVE (yellow), OFFLINE (red) (Cody 2026-12-01).

  * ONLINE   the app is open AND in use: its window is focused and the researcher touched it within ``presence_passive_after_s`` (default 300 s).
  * PASSIVE  the app is open but not in use: another window has focus, or no input for ``presence_passive_after_s``.
  * OFFLINE  the app is not open: this daemon heard no heartbeat from the page for ``presence_offline_after_s`` (default 300 s = 5 minutes).
The page sends a heartbeat every 30 s and whenever focus changes. The light at the top right shows the state and a click cycles it: red → yellow → green → AUTOMATIC → red … A colour picked
that way is a lock (OFFLINE to appear offline while working); automatic follows the rules above. Friends ask THIS daemon for the state, so a locked or computed OFFLINE is what they see."""
import threading
import time

LABELS = {"online": "ONLINE", "passive": "PASSIVE", "offline": "OFFLINE"}
COLORS = {"online": "green", "passive": "yellow", "offline": "red"}
CYCLE = ("offline", "passive", "online", None)        # None = automatic


class PresenceError(ValueError):
    status = 400


class Presence:
    def __init__(self, settings, clock=time.time):
        self.settings, self.clock = settings, clock
        self.beat = None                                 # time of the last heartbeat
        self.focused, self.idle_s = False, 0.0
        self.manual = None
        self._lock = threading.Lock()

    def heartbeat(self, focused, idle_s=0) -> dict:
        if not isinstance(focused, bool) or isinstance(idle_s, bool) or not isinstance(idle_s, (int, float)) or idle_s < 0:
            raise PresenceError("focused (true/false) and idle_s (seconds, 0 or more) are required")
        with self._lock:
            self.beat, self.focused, self.idle_s = self.clock(), focused, float(idle_s)
        return self.status()

    def computed(self) -> str:
        cfg = self.settings.get()
        with self._lock:
            if self.beat is None or self.clock() - self.beat > cfg["presence_offline_after_s"]:
                return "offline"
            if not self.focused or self.idle_s > cfg["presence_passive_after_s"]:
                return "passive"
            return "online"

    def set_manual(self, mode) -> dict:
        if mode is not None and mode not in LABELS:
            raise PresenceError("mode must be online, passive, offline or null (automatic)")
        self.manual = mode
        return self.status()

    def cycle(self) -> dict:
        """The click on the light: red → yellow → green → automatic → red."""
        i = CYCLE.index(self.manual)
        return self.set_manual(CYCLE[(i + 1) % len(CYCLE)])

    def status(self) -> dict:
        comp = self.computed()
        state = self.manual or comp
        return {"state": state, "label": LABELS[state], "color": COLORS[state], "mode": "manual" if self.manual else "auto", "computed": comp,
                "last_beat_s": None if self.beat is None else round(self.clock() - self.beat, 1)}
