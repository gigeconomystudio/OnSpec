# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A part's page: what the part is, then whether it runs right, its firmware last (docs/panels.md).
The parts list says which rows are about each part (inventory.py); this orders them, gives the part its
verdict, and shortens row titles that would repeat the heading above them."""
import re

from onspec.model import Status
from onspec.performance import is_row

UPDATE = "Update available"
ASKS = ("setup", "confirm")         # what only the person can settle
# a network row under its adapter's heading: the heading names the adapter and its interface
LINKS = {"network.wired:": "Link", "network.wifi:": "Link", "network.wwan:": "Link",
         "network.unused_faster": "Faster port, not in use", "battery.health:": "Health"}
FIRMWARE_KINDS = re.compile(r"\((on the card|loaded at boot)\)$")


def _to_fix(r):
    return r.status in (Status.FAIL, Status.WARN)


def _to_check(r):
    return r.status == Status.CANT_VERIFY and r.action in ASKS


def verdict(rows):
    """Does the part run right? The first rule that matches; firmware being current says nothing here."""
    for state, counted in (("fix", [r for r in rows if _to_fix(r)]),
                           ("check", [r for r in rows if _to_check(r)]),
                           ("below", [r for r in rows if r.performance == "below"]),
                           ("unread", [r for r in rows if r.performance == "unread"])):
        if counted:
            return {"state": state, "count": len(counted)}
    for state in ("met", "unused"):
        if any(r.performance == state for r in rows):
            return {"state": "right" if state == "met" else state, "count": 0}
    return {"state": "unrated" if any(is_row(r.id) for r in rows) else None, "count": 0}


def updates(rows):
    return sum(r.brief == UPDATE and r.status == Status.INFO for r in rows)


def _rank(r):
    if r.status == Status.FAIL:
        return 0
    if r.status == Status.WARN:
        return 1
    if _to_check(r):
        return 2
    if r.category == "firmware":
        return 5
    return 3 if is_row(r.id) else 4


def order(rows):
    """Ids as the block lists them: what to fix, what to check, how it performs, the rest, firmware."""
    return [r.id for r in sorted(rows, key=_rank)]


def _short(r, names):
    """A row's title under its part's heading, without the part's name said again."""
    title = r.title
    if r.id in LINKS or r.id.startswith(tuple(k for k in LINKS if k.endswith(":"))):
        return next(text for key, text in LINKS.items() if r.id.startswith(key))
    if r.category == "firmware":
        kind = FIRMWARE_KINDS.search(title)
        if kind:
            return f"Firmware {kind[0]}"
        if r.id == "firmware.fwupd:battery" or title in names:
            return "Firmware"
        for name in names:             # "<the board> BIOS", "<the processor> microcode"
            if name and title.startswith(f"{name} "):
                return title[len(name) + 1:][:1].upper() + title[len(name) + 2:]
        return title
    for name in names:
        if name and title.startswith(f"{name}: "):
            title = title[len(name) + 2:]
            break
    else:
        if r.category == "display" and ": " in title:      # named by the monitor's own short name
            title = title.split(": ", 1)[1]
    for said in ("Graphics card ", "CPU ", "Memory "):        # the heading already says which part
        if title.startswith(said):
            title = title[len(said):]
    return title[:1].upper() + title[1:]


def _shown(r):
    return r.status != Status.NA and not r.quiet and not r.in_heading


def _block(entry, rows):
    entry.update(rows=order(rows), verdict=verdict(rows), updates=updates(rows))
    names = (entry.get("model"), entry.get("name"), entry.get("title"))
    for r in rows:
        r.short = _short(r, names)
    return entry


def finish(entries, results):
    """Each part with a page gets its rows in order, its verdict and its update count. A page's rows about
    no one part join its only part's block, or a last block for all of them when there are several."""
    by_id = {r.id: r for r in results}
    paged = [e for e in entries if e.get("page")]
    claimed = {i for e in paged for i in e["rows"] + [e.get("heading")]}
    for e in paged:
        if e.get("heading") in by_id:
            by_id[e["heading"]].in_heading = True
    out = list(entries)
    for page in dict.fromkeys(e["page"] for e in paged):
        parts = [e for e in paged if e["page"] == page]
        rest = [r for r in results if r.category == page and r.id not in claimed and _shown(r)]
        for entry in parts:
            rows = [by_id[i] for i in entry["rows"] if i in by_id and _shown(by_id[i])]
            _block(entry, rows + (rest if len(parts) == 1 else []))
        if rest and len(parts) > 1:
            out.append(_block({"kind": parts[0]["kind"], "name": "", "page": page, "all": True, "title": "",
                               "specs": []}, rest))
    return out
