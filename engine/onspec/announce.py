# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Firmware updates, announced once each: one desktop notification when a check finds updates
OnSpec hasn't told the person about. A newer version of the same part is news again, and so is
an update for a part that was updated in between. Nothing leaves the computer."""
import json
import os
import pathlib
import re
import tempfile

from onspec.state import locked, state_dir

UPDATE = "Update available"
SETTLED = ("Up to date", "No updates published")


def _file():
    return state_dir() / "announced.json"


LABELLED = re.compile(r"^.+ \(([^()]+)\)$")     # "Lenovo package 3.0.4.10 (81600.29.23.06)"


def _version(expected):
    """The version itself, without the maker's label: a label edit isn't a new update."""
    text = str(expected or "")
    m = LABELLED.match(text)
    return m.group(1) if m else text


def pending(results):
    """{row id: {"title", "version", "shown"}} for every firmware row with an update on offer."""
    return {r["id"]: {"title": r.get("title") or r["id"], "version": _version(r.get("expected")),
                      "shown": str(r.get("expected") or "")}
            for r in results if r.get("category") == "firmware" and r.get("brief") == UPDATE}


def _load(path):
    try:
        data = json.loads(pathlib.Path(path).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str)}


def _save(path, data):
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".announced-", suffix=".tmp", dir=path.parent)   # one per run
    try:
        with os.fdopen(fd, "w") as f:
            f.write(json.dumps(data, indent=1, sort_keys=True) + "\n")
        os.replace(tmp, path)
    except BaseException:
        pathlib.Path(tmp).unlink(missing_ok=True)
        raise


def announce(results, send, path=None):
    """Sends one notification for updates not announced before; returns their titles.
    send(headline, text) answers whether it was delivered: if not, they are tried again next time."""
    path = path or _file()
    with locked(path):
        return _announce(results, send, path)


def _announce(results, send, path):
    told = _load(path)
    now = pending(results)
    new = [(rid, u) for rid, u in now.items() if told.get(rid) != u["version"]]
    if new:
        headline = "Firmware update available" if len(new) == 1 else f"{len(new)} firmware updates available"
        if not send(headline, "\n".join(f"{u['title']}: {u['shown']}" for _, u in new)):
            return []
    # Forget an update only once its part says it's current: a part unplugged, or not judged this
    # time (fwupd slow at login), keeps its entry, so its update isn't news when it's back.
    settled = {r["id"] for r in results if r.get("category") == "firmware" and r.get("brief") in SETTLED}
    remembered = {rid: v for rid, v in told.items() if rid not in settled}
    remembered.update({rid: u["version"] for rid, u in now.items()})
    if remembered != told:
        _save(path, remembered)
    return [u["title"] for _, u in new]
