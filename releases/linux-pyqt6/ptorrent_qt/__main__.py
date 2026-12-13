"""``python -m ptorrent_qt``: open the PTorrent window. The daemon must be installed and running (``install.py``); if nothing answers, say so and stop."""
import sys

from .client import Daemon
from .qt import PApplication


def main(argv=None):
    argv = list(argv if argv is not None else sys.argv)
    minimized = "--minimized" in argv
    argv = [a for a in argv if a != "--minimized"]
    from . import diagnostics
    diagnostics.install()                               # a raising slot is logged and survived, not fatal
    app = PApplication(argv)
    from .face import PTorrentFace
    d = Daemon()
    if not d.alive():
        print(f"no daemon answers at {d.base}. Install and start it: python releases/linux-pyqt6/install.py", file=sys.stderr)
        return 2
    w = PTorrentFace(daemon=d)
    app.aboutToQuit.connect(w.shutdown)                 # every thread ends before the interpreter does
    from . import tray
    if tray.available():
        w._tray = tray.TrayController(w, app)       # closing the window now hides it; only the tray's Exit stops the daemon
    else:
        print("no system tray here: closing the window closes the app; the daemon keeps running (systemctl --user stop ptorrentd to stop it)", file=sys.stderr)
    if minimized and getattr(w, "_tray", None):
        w.events.start()                             # tray only: the window opens from the icon
        for t, ms in ((w.beat, 30000), (w.files, 30000)):
            t.start(ms)
    else:
        w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
