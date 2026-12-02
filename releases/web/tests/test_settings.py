"""~/.ptorrent/ptorrent.settings (ptorrentd/settings.py): a default copy is always on hand; a deleted or damaged file is restored and never silently lost."""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from ptorrentd.settings import DEFAULTS, THEMES, Settings, SettingsError  # noqa: E402


def test_first_run_writes_settings_and_default(tmp_path):
    s = Settings(str(tmp_path))
    assert s.get()["theme"] == "red-blue"
    assert json.loads((tmp_path / "ptorrent.settings").read_text()) == DEFAULTS and json.loads((tmp_path / "ptorrent.settings.default").read_text()) == DEFAULTS


def test_the_four_themes_and_a_bad_one_refused(tmp_path):
    s = Settings(str(tmp_path))
    assert THEMES == ("red-blue", "darker-blue", "darker-red", "light")
    for t in THEMES:
        assert s.patch({"theme": t})["theme"] == t and Settings(str(tmp_path)).get()["theme"] == t
    with pytest.raises(SettingsError):
        s.patch({"theme": "neon"})
    with pytest.raises(SettingsError):
        s.patch({"version": 9})
    assert s.get()["theme"] == "light"                                       # a refused change changed nothing


def test_deleted_settings_come_back_from_the_default(tmp_path):
    s = Settings(str(tmp_path)); s.patch({"theme": "darker-red"})
    os.remove(tmp_path / "ptorrent.settings")
    assert s.get()["theme"] == "red-blue" and (tmp_path / "ptorrent.settings").exists()


def test_deleted_default_is_rewritten(tmp_path):
    s = Settings(str(tmp_path)); s.get()
    os.remove(tmp_path / "ptorrent.settings.default")
    s.get()
    assert json.loads((tmp_path / "ptorrent.settings.default").read_text()) == DEFAULTS


def test_damaged_files_are_kept_aside_not_destroyed(tmp_path):
    s = Settings(str(tmp_path)); s.get()
    (tmp_path / "ptorrent.settings").write_text("{ not json")
    (tmp_path / "ptorrent.settings.default").write_text("[1,2]")
    assert s.get()["theme"] == "red-blue"
    aside = sorted(p.name for p in tmp_path.iterdir() if ".bad-" in p.name)
    assert len(aside) == 2 and any(a.startswith("ptorrent.settings.default.bad-") for a in aside)
    assert (tmp_path / aside[0]).read_text() in ("{ not json", "[1,2]")


def test_hand_edited_bad_theme_falls_back_without_rewriting_the_file(tmp_path):
    s = Settings(str(tmp_path)); s.get()
    (tmp_path / "ptorrent.settings").write_text(json.dumps({"version": 1, "theme": "neon", "keep": 1}))
    assert s.get()["theme"] == "red-blue" and s.get()["keep"] == 1
    assert json.loads((tmp_path / "ptorrent.settings").read_text())["theme"] == "neon"


def test_reset_keeps_the_old_file_aside(tmp_path):
    s = Settings(str(tmp_path)); s.patch({"theme": "darker-blue"})
    assert s.reset()["theme"] == "red-blue"
    assert any(p.name.startswith("ptorrent.settings.bad-") for p in tmp_path.iterdir())


def test_auto_seed_defaults_to_manual_and_only_takes_true_or_false(tmp_path):
    s = Settings(str(tmp_path))
    assert DEFAULTS["auto_seed"] is False and s.get()["auto_seed"] is False          # shipped default: seed by hand
    assert s.patch({"auto_seed": True})["auto_seed"] is True and Settings(str(tmp_path)).get()["auto_seed"] is True
    for bad in ("yes", 1, None):
        with pytest.raises(SettingsError):
            s.patch({"auto_seed": bad})
    assert s.reset()["auto_seed"] is False                                           # reset goes back to manual
