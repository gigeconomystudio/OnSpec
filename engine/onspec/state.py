# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""OnSpec's own state on this computer: $XDG_STATE_HOME/onspec."""
import contextlib
import fcntl
import json
import os
import pathlib


def state_dir():
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(os.path.expanduser("~"), ".local", "state")
    return pathlib.Path(base) / "onspec"


@contextlib.contextmanager
def locked(path):
    """Hold path's lock: each monitor's bar runs its own OnSpec, so a read, a notification and the
    save that records it must not interleave with another's."""
    path = pathlib.Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path.parent / f".{path.name}.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _confirmations_file():
    return state_dir() / "confirmations.json"


def load_confirmed():
    try:
        data = json.loads(_confirmations_file().read_text())
    except (OSError, ValueError):
        return set()
    return {x for x in data if isinstance(x, str)} if isinstance(data, list) else set()


def set_confirmed(check_id, on):
    ids = load_confirmed()
    if on:
        ids.add(check_id)
    else:
        ids.discard(check_id)
    path = _confirmations_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(sorted(ids), indent=1) + "\n")
    os.replace(tmp, path)


# Share my hardware: on unless the person turns it off, but only once they've seen the one-time
# notice and chosen (noticed); the parts already shared, by part ID. Only the panel turns it on:
# its notice ("Keep on") and its switch write the consent file themselves (qml/Engine.qml). No
# onspec command can, so nothing an agent runs can start sharing; onspec can only turn it off.
def _share_file():
    return state_dir() / "share.json"


def consent_file():
    return state_dir() / "auto-share-consent"


def load_share():
    try:
        data = json.loads(_share_file().read_text())
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    shared = data.get("shared")
    # A "Keep on" saved by an earlier OnSpec, before consent moved to the panel, still counts.
    consented = consent_file().is_file() or (data.get("auto") is True and data.get("noticed") is True)
    noticed = consented or data.get("noticed") is True
    return {"auto": consented or not noticed, "noticed": noticed, "consented": consented,
            "shared": {x for x in shared if isinstance(x, str)} if isinstance(shared, list) else set()}


def _save_share(share):
    path = _share_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    # Only "off" is stored here: "on" lives in the panel's consent file alone.
    data = {"noticed": share["noticed"], "shared": sorted(share["shared"])}
    if not share["auto"]:
        data["auto"] = False
    tmp.write_text(json.dumps(data, indent=1) + "\n")
    os.replace(tmp, path)


def auto_off():
    """Turn automatic sharing off: the notice counts as seen, and the panel's consent is taken back."""
    consent_file().unlink(missing_ok=True)
    share = load_share()
    share["auto"] = False
    share["noticed"] = True
    _save_share(share)


def mark_shared(ids):
    share = load_share()
    share["shared"] |= set(ids)
    _save_share(share)
