"""``python -m ptorrent_qt``: open the PTorrent window. The daemon must be installed and running (``install.py``); if nothing answers, say so and stop."""
import sys

from .client import Daemon
from .qt import PApplication


def main(argv=None):
    app = PApplication(argv if argv is not None else sys.argv)
    from .face import PTorrentFace
    d = Daemon()
    if not d.alive():
        print(f"no daemon answers at {d.base}. Install and start it: python releases/linux-pyqt6/install.py", file=sys.stderr)
        return 2
    w = PTorrentFace(daemon=d)
    from . import tray
    if tray.available():
        w._tray = tray.TrayController(w, app)       # closing the window now hides it; only the tray's Exit stops the daemon
    else:
        print("no system tray here: closing the window closes the app; the daemon keeps running (systemctl --user stop ptorrentd to stop it)", file=sys.stderr)
    w.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
