# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The per-boot change log: one entry per start of the computer, with what
changed since the start before. Kept in $XDG_STATE_HOME/onspec/boots.json:

  values   the last known value of each setting
  results  the last judgement of each check: {below, status, measured}
  boots    the entries, oldest first
"""
import contextlib
import dataclasses
import fcntl
import json
import os

from onspec.model import Status
from onspec.state import state_dir
from onspec.values import stable_values

ON_SPEC = (Status.PASS, Status.INFO)
BELOW = (Status.WARN, Status.FAIL)
# Titles say how it should be; a change needs the name of the thing.
RESULT_LABELS = {"memory.slots": "Memory slots", "firmware.cpu": "CPU microcode",
                 "cpu.cstates": "CPU deep idle states", "platform.uefi": "UEFI mode",
                 "display.plugged_in": "Monitor plugged into the graphics card"}


def _file():
    return state_dir() / "boots.json"


def _valid(data):
    return (isinstance(data, dict) and isinstance(data.get("boots"), list)
            and all(isinstance(b, dict) and isinstance(b.get("changes"), list) and b.get("boot_id")
                    for b in data["boots"])
            and all(isinstance(data.get(k), dict) and all(isinstance(v, dict) for v in data[k].values())
                    for k in ("values", "results")))


def _read():
    """The log, None when there is none yet, or ValueError when it is damaged."""
    try:
        data = json.loads(_file().read_text())
    except FileNotFoundError:
        return None
    if not _valid(data):
        raise ValueError("not a change log")
    return data


def load_boots(limit=None):
    """Entries, newest first."""
    try:
        data = _read()
    except (OSError, ValueError):
        return []
    return data["boots"][::-1][:limit] if data else []


@contextlib.contextmanager
def _lock():
    """One check at a time: each monitor's bar runs its own."""
    state_dir().mkdir(parents=True, exist_ok=True)
    with open(state_dir() / "boots.lock", "w") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def _write(data):
    tmp = _file().with_suffix(".tmp")
    with open(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, _file())


def _kind(key):
    """"gpu" for both part:gpu:<name> and gpu:<name>:<setting>; None for the rest."""
    words = key.split(":")
    return None if len(words) == 1 else words[1] if words[0] == "part" else words[0]


def _part(key):
    """The part a setting belongs to: part:gpu:X#1 for gpu:X#1:driver."""
    return "part:" + key.rsplit(":", 1)[0]


def _change(label, old, new, check=None, update=False):
    return {"label": label, "from": old, "to": new, "state": None, "check": check, "update": update}


def _compare_values(old, new):
    """(changes, what to remember): a value that was not read keeps its last one."""
    changes, keep = [], dict(new)
    old_kinds = {_kind(k) for k in old if k.startswith("part:")}
    new_kinds = {_kind(k) for k in new if k.startswith("part:")}
    for key, value in new.items():
        if key in old:
            if old[key]["value"] != value["value"]:
                changes.append(_change(value["label"], old[key]["value"], value["value"],
                                       value["check"], value["update"]))
        elif key.startswith("part:") and _kind(key) in old_kinds:
            changes.append(_change(value["label"], None, value["value"]))
    for key, value in old.items():
        if key in new:
            continue
        # One part gone while others of its kind are there: removed. All gone: not read.
        if _kind(key) in new_kinds:
            if key.startswith("part:"):
                changes.append(_change(value["label"], value["value"], None))
                continue
            if _part(key) not in new:
                continue
        keep[key] = value
    return changes, keep


def _judge(results):
    return {r.id: {"below": r.status in BELOW, "status": str(r.status), "measured": r.measured, "title": r.title}
            for r in results if r.status in ON_SPEC + BELOW and r.category != "cooling"}


def _compare_results(old, new, changes):
    """Mark the changes that moved a check, and add the moved checks no value explains."""
    for cid, now in new.items():
        was = old.get(cid)
        if was is None or (was["status"] == now["status"] or not (was["below"] or now["below"])):
            continue
        state = "below" if now["below"] else "on"
        found = [c for c in changes if c["check"] == cid]
        if not found:
            label = f"{now['title']} errors" if cid.startswith("errors.") else RESULT_LABELS.get(cid, now["title"])
            found = [_change(label, was["measured"], now["measured"])]
            changes += found
        for c in found:
            c["state"] = state


def _compare(last, values, results, now, hw):
    changes, keep = _compare_values(last["values"], values) if last else ([], values)
    judged = _judge(results)
    seen = {r.id for r in results}
    remembered = {}
    if last:
        _compare_results(last["results"], judged, changes)
        remembered = {cid: r for cid, r in last["results"].items() if cid in seen}
    changes.sort(key=lambda c: {"below": 0, "on": 1}.get(c["state"], 2))
    moved = any(c["state"] for c in changes)
    entry = {
        "boot_id": hw.platform.boot_id, "at": now, "kernel": hw.platform.kernel,
        "gpu_driver": next((g.driver_version for g in hw.gpus if g.driver_version), None),
        "first": not last,
        "changes": [{k: c[k] for k in ("label", "from", "to", "state")} for c in changes],
        "cause": [f"{c['label']} {c['from']} → {c['to']}" for c in changes if moved and c["update"]],
    }
    return entry, keep, {**remembered, **judged}


def record_boot(hw, results, now):
    """Add this boot to the log. None when it is there already."""
    if not hw.platform.boot_id:
        return None
    values = {k: dataclasses.asdict(v) for k, v in stable_values(hw).items()}
    with _lock():
        try:
            last = _read()
        except ValueError:
            os.replace(_file(), str(_file()) + ".bad")
            last = None
        boots = last["boots"] if last else []
        if any(b["boot_id"] == hw.platform.boot_id for b in boots):
            return None
        entry, values, judged = _compare(last, values, results, now, hw)
        _write({"values": values, "results": judged, "boots": boots + [entry]})
    return entry


def change_text(change):
    if change["from"] is None:
        return f"{change['label']}: {change['to']} added"
    if change["to"] is None:
        return f"{change['label']}: {change['from']} removed"
    return f"{change['label']}: {change['from']} → {change['to']}"


def notification(entry):
    """(headline, text) when a check moved; a change that moved none is only logged."""
    moved = [c for c in entry["changes"] if c["state"]]
    if not moved:
        return None
    below = [c for c in moved if c["state"] == "below"]
    lines = [change_text(c) for c in below or moved]
    if entry["cause"]:
        lines.append("Likely cause: " + ", ".join(entry["cause"]))
    return ("Now below spec" if below else "Now back on spec"), "\n".join(lines)
