# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Human-readable report: one table per category, Spec beside Running at,
with numbered notes below each table."""
import datetime
import shutil
import textwrap

from onspec.history import change_text

SYMBOLS = {"pass": "✓", "warn": "!", "fail": "✗", "info": "i", "cant_verify": "?",
           "not_applicable": "–"}
CATEGORY_NAMES = {"memory": "Memory", "cpu": "CPU", "platform": "Platform", "errors": "Errors", "gpu": "Graphics",
                  "cooling": "Cooling", "battery": "Battery", "storage": "Storage", "display": "Displays",
                  "network": "Network", "sound": "Sound", "firmware": "Firmware", "devices": "Devices"}
HEADERS = ("Check", "Spec", "Running at")
FIRMWARE_HEADERS = ("Device", "Installed", "Newest")   # same widths as HEADERS
LEGEND = "✓ on spec  ! warning  ✗ failed  ? can't verify  i for reference  – n/a"
BOOT_MARKS = {"below": "!", "on": "✓"}
MIN_COL = 10
COMFORT = (36, 16, 22)    # Check, Spec, Running at


def _footnote_lines(r):
    """The explanation printed under the table; none for a plain pass."""
    if r["status"] == "not_applicable":
        return []
    if r["status"] == "pass":
        return [f"Note: {r['note']}"] if r.get("note") else []
    prefix = {"why": "", "note": "Note: ", "fix": "Fix: "}
    return [prefix[k] + r[k] for k in ("why", "note", "fix") if r.get(k)]


def _widths(rows, width):
    """Column widths for Check, Spec, Running at that fit the terminal."""
    natural = [max([len(h)] + [len(row[i]) for row in rows]) for i, h in enumerate(HEADERS)]
    room = width - len("| ✓ | ") - len(" | ") * 2 - len(" |")
    widths = list(natural)
    # Shrink the column furthest above its comfortable width; titles keep the most room.
    while sum(widths) > room and max(widths) > MIN_COL:
        slack = [w - max(c, MIN_COL) for w, c in zip(widths, COMFORT)]
        i = slack.index(max(slack)) if max(slack) > 0 else widths.index(max(widths))
        widths[i] -= 1
    return widths


LINUX_INSTALLS = ("update-firmware", "update-system", "load-firmware")     # Update All runs these


def newest(r):
    """The Firmware table's last column: the newest version, or the verdict in words."""
    brief, expected = r.get("brief") or "", r.get("expected") or ""
    if brief == "Update available":
        return f"{expected}, {'from Linux' if r.get('action') in LINUX_INSTALLS else 'from its maker'}"
    if brief == "Not offered":
        return f"{expected}, not offered for this board" if expected else "Not offered for this board"
    if r["status"] == "pass":
        return "Up to date"
    if brief == "Recheck" or (brief == "Not checked" and expected != r.get("measured")):
        return f"{expected}, {brief.lower()}" if expected else brief
    if brief == "Not checked":
        return brief
    return expected or "–"


def _table(rows, widths, headers=HEADERS):
    rule = "+---+" + "+".join("-" * (w + 2) for w in widths) + "+"
    out = [rule, "|   | " + " | ".join(h.ljust(w) for h, w in zip(headers, widths)) + " |", rule]
    for symbol, *cells in rows:
        wrapped = [textwrap.wrap(c, w, break_on_hyphens=False) or [""] for c, w in zip(cells, widths)]
        for n in range(max(len(c) for c in wrapped)):
            mark = symbol if n == 0 else " "
            out.append(f"| {mark} | " + " | ".join(
                (c[n] if n < len(c) else "").ljust(w) for c, w in zip(wrapped, widths)) + " |")
    out.append(rule)
    return out


# What a part's heading says of it, as the panel does (i18n/en.json block.*): one text, or (one, other).
VERDICTS = {"fix": ("{} thing to fix", "{} things to fix"), "check": ("{} thing to check", "{} things to check"),
            "below": "Below its rating", "unread": "Not fully checked", "right": "Running right",
            "unused": "Not in use", "unrated": "No rating to compare yet"}
ALL_PARTS = {"storage": "All drives", "memory": "All memory", "display": "All monitors", "gpu": "All graphics",
             "network": "All adapters", "sound": "All sound devices"}


def _heading(part):
    """A part's heading: its name with whether it runs right and any update waiting, then its specs."""
    said, verdict = [], part.get("verdict") or {}
    words = VERDICTS.get(verdict.get("state"))
    if isinstance(words, tuple):
        words = words[verdict.get("count") != 1].format(verdict.get("count"))
    if words:
        said.append(words[0].lower() + words[1:])
    if part.get("updates"):
        said.append(f"{part['updates']} update{'' if part['updates'] == 1 else 's'} available")
    title = ALL_PARTS.get(part.get("page"), "All parts") if part.get("all") else part.get("title") or part.get("name") or ""
    lines = [title + (": " + ", ".join(said) if said else "")]
    if part.get("specs"):
        lines.append(" · ".join(part["specs"]))
    return lines


def _blocks(report, category, rows, by_id):
    """A page's rows as the panel groups them: (heading lines, rows) for each part, its rows in the report's
    order, then the rows about no one part. None for a page that is one plain table."""
    parts = [p for p in report.get("inventory") or [] if isinstance(p, dict) and p.get("page") == category
             and isinstance(p.get("rows"), list)]
    if not parts:
        return None
    listed, out = {p.get("heading") for p in parts}, []
    for part in parts:
        own = [by_id[i] for i in part["rows"] if i in by_id and i not in listed and not by_id[i][0].get("in_heading")]
        listed.update(r["id"] for r, _ in own)
        out.append((_heading(part), own))
    rest = [(r, cells) for r, cells in rows if r["id"] not in listed and not r.get("in_heading")]
    return out + ([([], rest)] if rest else [])


def _under_heading(r, cells):
    """A row under its part's heading: its short title, and a firmware row's newest version as its spec."""
    symbol, title, spec, running = cells
    if r["category"] == "firmware":             # its own table reads Device, Installed, Newest
        installed, tag = spec, running[len(newest(r)):]      # the note's number sits after the newest version
        spec, running = newest(r), installed + tag
    return [symbol, r.get("short") or title, spec, running]


def render_text(report, width=None):
    width = width or min(max(shutil.get_terminal_size((100, 24)).columns, 60), 140)
    groups, notes, number, by_id = [], {}, 0, {}
    for r in report["results"]:
        if r.get("quiet"):
            continue
        if not groups or groups[-1][0] != r["category"]:
            groups.append((r["category"], []))
        lines = _footnote_lines(r)
        tag = ""
        if lines:
            number += 1
            notes[id(r)] = (number, lines)
            tag = f" [{number}]"
        if r["category"] == "firmware":
            cells = [r["title"], r.get("measured") or "–", newest(r) + tag]
        else:
            cells = [r["title"], r.get("expected") or "", (r.get("measured") or "") + tag]
        groups[-1][1].append((r, [SYMBOLS.get(r["status"], "?")] + cells))
        by_id[r["id"]] = groups[-1][1][-1]
    widths = _widths([cells[1:] for _, rows in groups for _, cells in rows], width)
    out = []
    for category, rows in groups:
        if out:
            out.append("")
        out.append(CATEGORY_NAMES.get(category, category.title()))
        blocks = _blocks(report, category, rows, by_id)
        tables = [([], rows, False)] if blocks is None else [(h, own, True) for h, own in blocks]
        for heading, own, under in tables:
            out += heading
            if own:
                out += _table([_under_heading(r, cells) if under else cells for r, cells in own], widths,
                              FIRMWARE_HEADERS if category == "firmware" else HEADERS)
            for r, _ in own:
                if id(r) not in notes:
                    continue
                n, lines = notes[id(r)]
                label = f"  [{n}] "
                for i, text in enumerate(lines):
                    out += textwrap.wrap(text, width, initial_indent=label if i == 0 else " " * len(label),
                                         subsequent_indent=" " * len(label))
    s = report["summary"]
    out += ["", LEGEND, f"{s.get('fail', 0)} failed, {s.get('warn', 0)} warnings, "
                        f"{s.get('cant_verify', 0)} can't verify"]
    return "\n".join(out) + "\n"


def _local(at):
    try:
        return datetime.datetime.fromisoformat(at).astimezone().strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return "unknown time"


def render_boots(boots):
    """The per-boot change log, newest first; a quiet boot is one line."""
    if not boots:
        return "No change log yet. OnSpec adds to it once each time the computer starts.\n"
    out = []
    for b in boots:
        news = "log started" if b.get("first") else ("" if b["changes"] else "nothing changed")
        out.append(f"{_local(b.get('at'))}  {news}".rstrip())
        out += [f"  {BOOT_MARKS.get(c['state'], ' ')} {change_text(c)}" for c in b["changes"]]
        if b.get("cause"):
            out.append("    Likely cause: " + ", ".join(b["cause"]))
        if b["changes"]:
            versions = (("kernel", b.get("kernel")), ("graphics driver", b.get("gpu_driver")))
            out.append("    With " + ", ".join(f"{name} {v}" for name, v in versions if v))
    return "\n".join(out) + "\n"
