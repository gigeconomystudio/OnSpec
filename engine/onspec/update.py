# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The panel's Update button: whether GitHub has a newer OnSpec, and updating
through Omarchy's own plugin update (fetch, fast-forward, validate).

The check goes online once, when asked; nothing here runs on its own. With --notify, a newer
released version also gets one desktop notification, for people who don't open the panel."""
import json
import os
import pathlib
import re
import subprocess
import tempfile

from onspec.state import locked, state_dir

PLUGIN_ID = "gigeconomystudio.onspec"
SHOWN_CHANGES = 5


def _git(argv):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""
    return done.returncode, done.stdout


def _is_git(directory):
    return os.path.exists(os.path.join(directory, ".git"))


def update_status(directory, run=_git, is_git=_is_git):
    """{available, behind (commits), changes (their subjects, newest first), error ("", "offline", "not-git")}."""
    none = {"available": False, "behind": 0, "changes": [], "error": ""}
    if not is_git(directory):
        return {**none, "error": "not-git"}
    git = ["git", "-C", directory]
    if run(git + ["fetch", "--quiet", "origin", "HEAD"])[0] != 0:
        return {**none, "error": "offline"}
    head, fetched = run(git + ["rev-parse", "HEAD"])[1].strip(), run(git + ["rev-parse", "FETCH_HEAD"])[1].strip()
    if not head or head == fetched:
        return none
    try:
        behind = int(run(git + ["rev-list", "--count", "HEAD..FETCH_HEAD"])[1].strip() or 0)
    except ValueError:
        behind = 0
    if behind == 0:                     # only local commits ahead: nothing to take
        return none
    log = run(git + ["log", "--format=%s", f"-{SHOWN_CHANGES}", "HEAD..FETCH_HEAD"])[1]
    return {"available": True, "behind": behind, "changes": [line for line in log.splitlines() if line],
            "error": "", "version": _version_on_github(run, git)}


def _version_on_github(run, git):
    """The version GitHub's OnSpec says it is, from its manifest; "" if it can't be read."""
    code, text = run(git + ["show", "FETCH_HEAD:manifest.json"])
    try:
        version = json.loads(text).get("version") if code == 0 else None
    except (ValueError, AttributeError):
        version = None
    return version if isinstance(version, str) and VERSION.fullmatch(version) else ""


VERSION = re.compile(r"\d+(\.\d+){1,3}")


def _newer(version, current):
    def key(v):
        return tuple(int(x) for x in v.split(".")) if VERSION.fullmatch(v or "") else ()
    return key(version) > key(current)


def _announced_file():
    return state_dir() / "release-announced.json"


def announce_release(status, current, send, path=None):
    """One notification per newer released version (not per commit: work between releases isn't
    news). send(headline, text) answers whether it was delivered; if not, it's tried next time.
    Returns the version announced, or None."""
    version = (status or {}).get("version") or ""
    if not status or not status.get("available") or not _newer(version, current):
        return None
    path = pathlib.Path(path or _announced_file())
    with locked(path):
        try:
            told = json.loads(path.read_text()).get("version")
        except (OSError, ValueError, AttributeError):
            told = None
        if told == version:
            return None
        if not send(f"OnSpec {version} is available", "Open OnSpec and press Update."):
            return None
        fd, tmp = tempfile.mkstemp(prefix=".release-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w") as f:
                f.write(json.dumps({"version": version}) + "\n")
            os.replace(tmp, path)
        except BaseException:
            pathlib.Path(tmp).unlink(missing_ok=True)
            raise
    return version


def update_command():
    """Omarchy's own update: fetch, fast-forward only, validate, roll back on failure."""
    return ["omarchy-plugin-update", PLUGIN_ID, "--yes"]
