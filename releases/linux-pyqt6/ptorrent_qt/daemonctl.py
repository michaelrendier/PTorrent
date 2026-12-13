"""Stop the daemon the way the installer seated it: ``systemctl --user stop ptorrentd`` (not ``disable``: it is back at the next login).
A daemon started by hand is not ours to kill: that case is reported and left running."""
import subprocess

UNIT = "ptorrentd"


def _sc(*args, runner=None):
    if runner:
        return runner(["systemctl", "--user", *args])
    p = subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True, timeout=30)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


def managed(runner=None):
    """True when systemd's user manager runs the unit."""
    rc, out, _ = _sc("is-active", UNIT, runner=runner)
    return rc == 0 and out == "active"


def stop(runner=None):
    """(stopped?, message)."""
    if not managed(runner):
        return False, "the daemon is not running as the systemd user service ptorrentd (started by hand?): it was left running"
    rc, _, err = _sc("stop", UNIT, runner=runner)
    if rc:
        return False, f"systemctl --user stop {UNIT} failed: {err}"
    return True, "daemon stopped: seeds are no longer served"
