"""Keep the application alive when a slot raises, and keep the failure.

PyQt6 calls qFatal (aborts the process) for any uncaught Python exception inside a slot unless ``sys.excepthook`` is replaced. The hook installed here writes the
traceback to stderr and appends it to ``~/.ptorrent/qt-errors.log`` and carries on: a failure is data, not a reason to lose the user's open windows.
"""
import os
import sys
import time
import traceback

LOG = os.path.expanduser("~/.ptorrent/qt-errors.log")
collected = []


def hook(etype, value, tb):
    text = "".join(traceback.format_exception(etype, value, tb))
    collected.append(text)
    print("ptorrent_qt: an exception was raised in a slot (the window carries on):\n" + text, file=sys.stderr)
    try:
        os.makedirs(os.path.dirname(LOG), exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(f"--- {time.strftime('%Y-%m-%d %H:%M:%S')} ---\n{text}\n")
    except OSError:
        pass


def install():
    sys.excepthook = hook
