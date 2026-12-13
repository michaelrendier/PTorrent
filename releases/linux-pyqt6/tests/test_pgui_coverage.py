"""Every P-name this face uses must exist in PtolemyDesktop's Pharos/PGui.py (the shim). If one is missing this test says which: add it to PGui,
in the same change. Skipped (not passed) when PtolemyDesktop is not on this machine: PTorrent never requires it."""
import os
import sys

import pytest

PTOL = os.environ.get("PTOL_DESKTOP", os.path.expanduser("~/Projects/ThePlace/PtolemyDesktop"))
pytestmark = pytest.mark.skipif(not os.path.exists(os.path.join(PTOL, "Pharos", "PGui.py")), reason="PtolemyDesktop not found (set PTOL_DESKTOP)")


def test_every_widget_name_is_in_pgui(monkeypatch):
    monkeypatch.setenv("PTOLEMY_PHAROS", "0")
    monkeypatch.syspath_prepend(PTOL)
    from Pharos import PGui
    from ptorrent_qt.qt import WIDGETS
    missing = [p for p in WIDGETS if not hasattr(PGui, p)]
    assert not missing, f"add to Pharos/PGui.py: {missing}"
