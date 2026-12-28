# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fix With Agent, as Omarchy's marketplace review asked. The person's own agent only finds the
maker's official update and explains it to them; it installs nothing. What it found (an ONSPEC
SOURCE block) is kept by `onspec suggest --answer` in $XDG_STATE_HOME/onspec/plans, owner-only,
with OnSpec's own reading of the part's version. The person updates the part themselves. When a
later check reads a different, known version, the draft becomes "updated" with OnSpec's before
and after, and the panel offers Share how. Nothing the agent wrote is ever run by OnSpec."""
import hashlib
import json
import os
import re
import time
import unicodedata

from onspec import submit, suggest
from onspec.state import state_dir

ID = re.compile(r"[0-9a-f]{12}")
HIDDEN_PROBLEM = "The report contains hidden or control characters, so OnSpec can't show it safely."
NO_ROW = "OnSpec has no firmware row for this part on this computer."


def plans_dir():
    return state_dir() / "plans"


def plan_file(pid):
    return plans_dir() / f"{pid}.json"


def _known(version):
    from onspec.checks.base import is_version
    return is_version(version)


def _row_for(rows, part, match):
    """The firmware row this draft is for, on this computer, or None."""
    usb = re.fullmatch(r"usb ([0-9a-f]{4}:[0-9a-f]{4})", (match or "").lower())
    for row in rows or []:
        if not isinstance(row, dict) or row.get("category") != "firmware":
            continue
        if usb and row.get("id") == f"firmware.usb:{usb[1]}":
            return row
        if not usb and (row.get("title") or "").casefold() == (part or "").casefold():
            return row
    return None


BLANK_LOOKING = set("\u115f\u1160\u2800\u3164\uffa0")     # letters and symbols that draw as nothing


def _hidden(text):
    """Anything but visible letters, numbers, punctuation, symbols and plain spaces (and newlines,
    which separate steps): control, formatting, private-use, unassigned and combining characters
    could make what the person sees differ from what is published."""
    for c in unicodedata.normalize("NFC", text):
        if c in "\n ":
            continue
        if c in BLANK_LOOKING or unicodedata.category(c)[0] not in "LNPS":
            return True
    return False


def _write(plan):
    plans_dir().mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(plans_dir(), 0o700)
    fd = os.open(plan_file(plan["id"]), os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(plan, f, sort_keys=True)


def save_plan(text, part, match, rows):
    """Keep what the agent found for the person: (plan, None) or (None, why not)."""
    row = _row_for(rows, part, match)
    if row is None:
        return None, NO_ROW
    fields = suggest._block(text)
    if fields is None:
        return None, "No ONSPEC SOURCE … END block was found."
    if any(_hidden(v) for v in fields.values()):
        return None, HIDDEN_PROBLEM
    fields["after"] = ""                       # only OnSpec says what changed, once it reads it
    if fields.get("result") not in ("already-newest", "not-updated"):
        fields["result"] = "not-updated"
    report, problem = suggest.check_fields(fields, part, match)
    if report is None:
        return None, problem
    report["before"] = row["measured"].strip() if _known(row.get("measured")) else ""   # OnSpec's reading
    title = row.get("title") or ""
    for old in list_plans():
        if load_plan(old["id"]).get("check_id") == row["id"]:
            discard_plan(old["id"])
    plan = {"check_id": row["id"], "title": title, "report": report, "state": "waiting", "saved": time.time()}
    plan["id"] = hashlib.sha256(json.dumps(plan, sort_keys=True).encode()).hexdigest()[:12]
    _write(plan)
    return plan, None


def load_plan(pid):
    if not isinstance(pid, str) or not ID.fullmatch(pid):
        return None
    try:
        with open(plan_file(pid)) as f:
            plan = json.load(f)
    except (OSError, ValueError):
        return None
    return plan if isinstance(plan, dict) and plan.get("id") == pid else None


def discard_plan(pid):
    if load_plan(pid) is None:
        return False
    plan_file(pid).unlink()
    return True


def _notice(plan, rows):
    """A waiting draft becomes updated when OnSpec reads a new, known version of its part."""
    if plan.get("state") != "waiting" or not rows:
        return False
    before = plan["report"].get("before", "")
    row = next((r for r in rows if isinstance(r, dict) and r.get("id") == plan.get("check_id")), None)
    if row and (row.get("title") or "").casefold() != (plan.get("title") or "").casefold():
        row = None                              # another part on the same port or slot
    now = row.get("measured") if row else None
    if not _known(before) or not _known(now) or now.strip().casefold() == before.strip().casefold():
        return False
    plan["state"] = "updated"
    plan["report"].update(after=now.strip(), result="updated")
    _write(plan)
    return True


def list_plans(rows=None):
    """What the panel shows: one entry per draft, oldest first. With this check's rows, a draft
    whose part now reads a new version becomes "updated"."""
    try:
        names = sorted(os.listdir(plans_dir()))
    except OSError:
        return []
    plans = []
    for name in names:
        plan = load_plan(name[:-5]) if name.endswith(".json") else None
        if not plan or plan.get("state") not in ("waiting", "updated"):
            continue
        _notice(plan, rows)
        r = plan["report"]
        plans.append({"id": plan["id"], "part": r["part"], "state": plan["state"], "version": r["version"],
                      "before": r["before"], "after": r["after"], "url": r["url"], "saved": plan.get("saved", 0)})
    return sorted(plans, key=lambda p: p["saved"])


def preview_plan(pid, version, has_gh=submit._gh_signed_in):
    """Share how: the exact public issue for an update OnSpec has seen, and what the panel's Send
    files. None for anything else. OnSpec never sends it."""
    plan = load_plan(pid)
    if not plan or plan.get("state") != "updated":
        return None
    out = suggest.outgoing(plan["report"], version, has_gh)
    return {"id": pid, "title": out["title"], "body": out["body"], "via": out["via"], "outgoing": out}
