"""The user's display settings: ``<engine>/ptorrent.settings`` (the engine directory is ``~/.ptorrent``), with a default copy always on hand.

Two files, both JSON, both in the engine directory:
  * ``ptorrent.settings``          what the user chose (theme, …);
  * ``ptorrent.settings.default``  the shipped defaults, written the first time and rewritten from the built-in values if it is ever deleted.
If ``ptorrent.settings`` is missing it is restored from the default copy. If it is unreadable or not an object it is **kept** as
``ptorrent.settings.bad-<time>`` (nothing is deleted, Prime Directive #2) and replaced by the default. Unknown keys are preserved; a bad value is refused, not guessed.
"""
import json
import os
import tempfile
import time

from .netaddr import AddressError, normalize_address

THEMES = ("red-blue", "darker-blue", "darker-red", "light")
DEFAULTS = {"version": 1, "theme": "red-blue",
            "presence_passive_after_s": 300,         # focused but no input for this long, or not focused: PASSIVE (yellow)
            "presence_offline_after_s": 300,         # no heartbeat from the page for this long: OFFLINE (red)
            "my_address": "",
            "auto_seed": False}                      # True: a job that finishes with an artifact starts SEEDING at once; False (default): seed by hand, right-click ▸ Seed                        # where friends' daemons reach this one: ip:port, host:port or https://name (empty = not set)
NAME, DEFAULT_NAME = "ptorrent.settings", "ptorrent.settings.default"


class SettingsError(ValueError):
    status = 400


def _validate(key, value):
    if key == "theme" and value not in THEMES:
        raise SettingsError(f"theme must be one of {', '.join(THEMES)}")
    if key in ("presence_passive_after_s", "presence_offline_after_s"):
        if isinstance(value, bool) or not isinstance(value, int) or not 30 <= value <= 604800:
            raise SettingsError(f"{key} must be a whole number of seconds from 30 to 604800 (a week)")
    if key == "my_address" and value != "":
        try:
            normalize_address(value)
        except AddressError as ex:
            raise SettingsError(str(ex))
    if key == "auto_seed" and not isinstance(value, bool):
        raise SettingsError("auto_seed must be true or false")
    if key == "version":
        raise SettingsError("version is not settable")


class Settings:
    def __init__(self, engine_dir: str):
        self.dir = os.path.expanduser(engine_dir)
        self.path, self.default_path = os.path.join(self.dir, NAME), os.path.join(self.dir, DEFAULT_NAME)

    def _write(self, path, doc):
        os.makedirs(self.dir, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.dir, prefix=".settings-", suffix=".part")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(doc, f, indent=2, sort_keys=True); f.write("\n")
        os.replace(tmp, path)

    @staticmethod
    def _load(path):
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        if not isinstance(d, dict):
            raise ValueError("not an object")
        return d

    def defaults(self) -> dict:
        """The default copy; rewritten from the built-in values if it is missing or damaged (a damaged one is kept aside)."""
        try:
            d = self._load(self.default_path)
            if all(k in d for k in DEFAULTS):
                return d
            d = {**DEFAULTS, **d}                       # a default copy written by an older version: the new keys are added, nothing is kept aside
            self._write(self.default_path, d)
            return d
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            self._keep_aside(self.default_path)
        self._write(self.default_path, DEFAULTS)
        return dict(DEFAULTS)

    def _keep_aside(self, path):
        try:
            os.replace(path, f"{path}.bad-{time.strftime('%Y%m%d-%H%M%S')}")
        except OSError:
            pass

    def get(self) -> dict:
        d = self.defaults()
        try:
            cur = self._load(self.path)
        except FileNotFoundError:
            self._write(self.path, d); return dict(d)
        except (OSError, ValueError):
            self._keep_aside(self.path); self._write(self.path, d); return dict(d)
        out = {**d, **cur}
        if out.get("theme") not in THEMES:                          # a hand-edited bad theme falls back to the default's, the file is left as the user wrote it
            out["theme"] = d["theme"]
        return out

    def patch(self, patch) -> dict:
        if not isinstance(patch, dict) or not patch:
            raise SettingsError("an object of settings to change is required")
        for k, v in patch.items():
            _validate(k, v)
        cur = self.get(); cur.update(patch)
        self._write(self.path, cur)
        return cur

    def reset(self) -> dict:
        """Back to the default copy (the previous file is kept aside)."""
        d = self.defaults()
        if os.path.exists(self.path):
            self._keep_aside(self.path)
        self._write(self.path, d)
        return dict(d)
