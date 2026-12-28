# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fix With Agent: OnSpec hands a firmware row to the person's own coding agent (Omarchy's
`omarchy agent prompt`). The agent only finds the maker's official update and explains it to the
person; it installs nothing. What it found is saved as a draft (onspec/plans.py). The person
updates the part, OnSpec notices the new version itself, and the person shares how from the
panel's Share page. OnSpec only builds that report: the panel's Send publishes it, through gh or
the relay, like a hardware submission."""
import re
import urllib.parse

from onspec import submit
from onspec.checks.base import is_version

SOURCE_RELEASE = "I release this suggestion to the public domain (CC0 1.0)"
KINDS = {
    "maker-page": "The maker's page that lists the newest firmware",
    "maker-download": "The maker's updater or firmware download",
    "linux-package": "A Linux package that updates it (Arch repository or AUR)",
    "fwupd": "fwupd's catalog (LVFS)",
    "maker-repo": "The maker's own code repository (GitHub, GitLab…)",
    "none-published": "The maker says no firmware updates exist for it",
}
RESULTS = ("updated", "already-newest", "not-updated")
KEYS = ("part", "match", "kind", "url", "version", "before", "after", "result", "platform", "steps", "fix",
        "checked-by", "confirmed")
LIMITS = {"part": 120, "match": 20, "version": 60, "before": 60, "after": 60, "platform": 60, "fix": 500,
          "checked-by": 80}
MAX_STEPS, STEP_LIMIT = 12, 200
URL = re.compile(r"https://[^\s<>\"'`]{4,400}")
MATCH = re.compile(r"(usb [0-9a-f]{4}:[0-9a-f]{4})?")
FORM = "https://github.com/gigeconomystudio/OnSpec/issues/new?template=update-source.yml"


def prompt(part, match, installed=None, newest=None, fix=None, link=None):
    known = ["- OnSpec reads its installed firmware as: " + (installed or "unknown (OnSpec can't read it yet)")]
    if newest:
        known.append(f"- OnSpec's record of the newest version: {newest}")
    if fix:
        known.append(f"- OnSpec's current advice: {fix}")
    if link:
        known.append(f"- A page OnSpec points to: {link}")
    return f"""You are helping OnSpec, a hardware checker on this Omarchy (Arch Linux) computer, keep a part's firmware up to date. The person clicked Fix With Agent. Your job is to find the update and explain it. Don't install, flash or change anything yourself, and don't publish anything: the person does the update, and OnSpec notices by itself when it's done.

The part:
- {part}{f" ({match})" if match else ""}
{chr(10).join(known)}

Do this:
1. Read the installed version yourself if you can (lsusb -v, fwupdmgr get-devices, ethtool -i, the part's own Linux tool). Reading is fine; change nothing.
2. Find the newest firmware from an official source only: the maker's own website, the maker's own code repository, the Arch repositories or the AUR, or fwupd's catalog (LVFS). Not forums, resellers, wikis or download mirrors. Open the page and check it is for this exact part. Never guess a link, a file or a version.
3. Explain to the person, here in this window, how to update it the official way: numbered steps, and the exact commands they would type (Omarchy's helpers for packages, omarchy-pkg-add or omarchy-pkg-aur-add; omarchy-update-firmware for fwupd; or the maker's own Linux tool), with the maker's warnings (keep the computer and the part on power and connected until it finishes). Don't install anything yourself; the person does the update. If the only official updater runs on Windows or macOS, or anything is unclear, stop and say what's needed instead; don't improvise.
4. Write what you found to a file, filled in exactly like this, and nothing else in the file:

ONSPEC SOURCE
part: {part}
match: {match}
kind: (one of: {", ".join(KINDS)})
url: (the official page)
version: (the newest version, exactly as the page writes it; blank if none)
before: (the installed version now; blank if unknown)
result: (blank; or already-newest if it is already the newest; or not-updated if Linux can't update it)
platform: (where the update runs: Linux, or what it needs instead: Windows, macOS, a USB stick, the device's own menu)
steps:
1. (the steps you gave the person, in plain words, one line each; up to {MAX_STEPS})
fix: (one or two sentences the next person can follow to update this part)
checked-by: (your name and model)
confirmed: (yes only if you opened the official page and it is for this exact part)
END

5. Save it: onspec suggest --answer <that file> --part "{part}"{f' --match "{match}"' if match else ""}
   Then tell the person what it printed, and that once they've updated the part, OnSpec notices by itself and offers to share how, so nobody with this part has to work it out again.
"""


def _block(text, header="ONSPEC SOURCE"):
    m = re.search(rf"^\s*{re.escape(header)}\s*$(.*?)^\s*END\s*$", text or "", re.M | re.S)
    if not m:
        return None
    fields, current = {}, None
    for line in m[1].splitlines():
        line = line.rstrip()
        key = re.match(r"^\s*([a-z-]+):\s?(.*)$", line)
        if key and key[1] in KEYS + ("commands",) and not (current == "commands" and key[1] not in KEYS):
            current = key[1]
            fields[current] = key[2].strip()
        elif current in ("steps", "commands") and line.strip():
            fields[current] = (fields[current] + "\n" + line.strip()).strip()
    return fields


def parse_answer(text, part, match=""):
    """(the report's fields, None) or (None, why it can't be sent)."""
    f = _block(text)
    if f is None:
        return None, "No ONSPEC SOURCE … END block was found."
    return check_fields(f, part, match)


def check_fields(f, part, match=""):
    """A report block's fields, checked: (the report, None) or (None, why not)."""
    if f.get("confirmed", "").lower() != "yes":
        return None, "The agent couldn't confirm an official source, so there's nothing to send."
    if f.get("part", "").casefold() != part.casefold() or f.get("match", "").lower() != (match or "").lower():
        return None, "This report is for a different part."
    for key, limit in LIMITS.items():
        if len(f.get(key, "")) > limit:
            return None, f"{key} is too long."
    if any("```" in v for v in f.values()):
        return None, "The report can't contain code fences."
    if f.get("kind") not in KINDS:
        return None, "kind must be one of: " + ", ".join(KINDS)
    if not URL.fullmatch(f.get("url", "")):
        return None, "url must be one https link."
    if f.get("result") not in RESULTS:
        return None, "result must be one of: " + ", ".join(RESULTS)
    if f["result"] == "updated" and not f.get("after"):
        return None, "An update needs the version after it."
    if not f.get("fix"):
        return None, "fix is required: how the next person updates this part."
    if not f.get("checked-by"):
        return None, "checked-by is required: the agent's name and model."
    if not MATCH.fullmatch(f.get("match", "")):
        return None, "match must be OnSpec's USB id or blank."
    steps = [re.sub(r"^\d+[.)]\s*", "", s) for s in f.get("steps", "").splitlines() if s.strip()]
    if len(steps) > MAX_STEPS or any(len(s) > STEP_LIMIT for s in steps):
        return None, f"Up to {MAX_STEPS} steps, each up to {STEP_LIMIT} characters."
    return {"part": f["part"], "match": f.get("match", ""), "kind": f["kind"], "url": f["url"],
            "version": f.get("version", ""), "before": f.get("before", ""), "after": f.get("after", ""),
            "result": f["result"], "platform": f.get("platform", ""), "steps": steps, "fix": f["fix"],
            "checked_by": f["checked-by"]}, None


def _outcome(s):
    versions = f", {s['before'] or '?'} → {s['after']}" if s["after"] else (f", from {s['before']}" if s["before"] else "")
    return f"{s['result']}{versions}" + (f", on {s['platform']}" if s["platform"] else "")


def issue_body(s, version):
    fenced = lambda text: f"```\n{text}\n```"
    steps = "\n".join(f"{i}. {step}" for i, step in enumerate(s["steps"], 1)) or "(none)"
    sections = [("Part", s["part"]), ("OnSpec's id for it", s["match"] or "_No response_"),
                ("What the link is", KINDS[s["kind"]]), ("Link", fenced(s["url"])),
                ("Newest version it shows", s["version"] or "_No response_"),
                ("What happened", _outcome(s)), ("Steps", fenced(steps)), ("Fix for OnSpec", fenced(s["fix"])),
                ("Checked by", s["checked_by"]), ("OnSpec version", version)]
    return "\n\n".join(f"### {h}\n\n{v}" for h, v in sections) + f"\n\n### Public domain\n\n- [x] {SOURCE_RELEASE}\n"


def title_of(s):
    return f"Update source: {s['part']}"


def relay_payload(s, version):
    return {"release": SOURCE_RELEASE, "version": version,
            "source": {k: s[k] for k in ("part", "match", "kind", "url", "version", "before", "after", "result",
                                         "platform", "steps", "fix", "checked_by")}}


def form_url(s):
    query = {"title": f"Update source: {s['part']}", "device": s["part"], "url": s["url"],
             "version": s["version"], "how": s["fix"]}
    if s["match"]:
        query["match"] = s["match"]
    return FORM + "&" + urllib.parse.urlencode(query, quote_via=urllib.parse.quote)


def outgoing(s, version, has_gh=submit._gh_signed_in, relay=None):
    """Everything the panel's Send needs to file the update report `s`, and nothing it could run."""
    return {"title": title_of(s), "body": issue_body(s, version), "labels": ["update-source"],
            "via": submit.via(has_gh, relay), "relay": "suggest", "payload": relay_payload(s, version),
            "form_url": form_url(s)}


NEEDS_WORK = ("Update available", "Check by hand", "Not checked")


def fix_argv(row):
    """The command that starts the person's own agent on one firmware row, or None if it needs nothing.
    The task is one argument, never passed through a shell."""
    if not row or row.get("category") != "firmware" or row.get("brief") not in NEEDS_WORK:
        return None
    if row.get("action") in ("update-firmware", "update-system", "load-firmware"):
        return None           # the panel's Update All button does these
    usb = re.fullmatch(r"firmware\.usb:([0-9a-f]{4}:[0-9a-f]{4})", row.get("id") or "")
    measured = row.get("measured")
    return ["omarchy-agent-prompt",
            prompt(row.get("title") or "this part", f"usb {usb[1]}" if usb else "",
                   installed=measured if is_version(measured) else None,
                   newest=row.get("expected"), fix=row.get("fix"), link=row.get("link"))]


def _known(row):
    """What OnSpec knows about one row, for the agent: (part, match, lines)."""
    usb = re.fullmatch(r"firmware\.usb:([0-9a-f]{4}:[0-9a-f]{4})", row.get("id") or "")
    measured = row.get("measured")
    lines = ["  installed: " + (measured if is_version(measured) else "unknown (OnSpec can't read it yet)")]
    for label, key in (("newest", "expected"), ("advice", "fix"), ("page", "link")):
        if row.get(key):
            lines.append(f"  {label}: {row[key]}")
    return row.get("title") or "this part", f"usb {usb[1]}" if usb else "", lines


def prompt_all(rows):
    """onspec fix --all: one task for every upgrade only the maker's own updater can install."""
    parts = []
    for i, row in enumerate(rows, 1):
        part, match, lines = _known(row)
        parts.append(f"{i}. {part}{f' ({match})' if match else ''}\n" + "\n".join(lines))
    return f"""You are helping OnSpec, a hardware checker on this Omarchy (Arch Linux) computer, bring its firmware up to date. The person asked about every such part. Your job is to find the update and explain it. Don't install, flash or change anything yourself, and don't publish anything: the person does the update, and OnSpec notices by itself when it's done.

OnSpec found newer firmware for {len(rows)} parts that only their makers' own updaters can install:

{chr(10).join(parts)}

For each part:
1. Read the installed version yourself if you can (lsusb -v, fwupdmgr get-devices, ethtool -i, the part's own Linux tool). Reading is fine; change nothing.
2. Find the newest firmware from an official source only: the maker's own website, the maker's own code repository, the Arch repositories or the AUR, or fwupd's catalog (LVFS). Not forums, resellers, wikis or download mirrors. Open the page and check it is for this exact part. Never guess a link, a file or a version.
3. Explain to the person, here in this window, how to update it the official way: numbered steps, and the exact commands they would type (Omarchy's helpers for packages, omarchy-pkg-add or omarchy-pkg-aur-add; omarchy-update-firmware for fwupd; or the maker's own Linux tool), with the maker's warnings (keep the computer and the part on power and connected until it finishes). Don't install anything yourself; the person does the update. If the only official updater runs on Windows or macOS, or anything is unclear, stop and say what's needed instead; don't improvise.
4. Write what you found for each part to its own file (one file per part), filled in exactly like this, and nothing else in the file:

ONSPEC SOURCE
part: (the part's name, exactly as listed above)
match: (its usb id as listed above, or blank)
kind: (one of: {", ".join(KINDS)})
url: (the official page)
version: (the newest version, exactly as the page writes it; blank if none)
before: (the installed version now; blank if unknown)
result: (blank; or already-newest if it is already the newest; or not-updated if Linux can't update it)
platform: (where the update runs: Linux, or what it needs instead: Windows, macOS, a USB stick, the device's own menu)
steps:
1. (the steps you gave the person, in plain words, one line each; up to {MAX_STEPS})
fix: (one or two sentences the next person can follow to update this part)
checked-by: (your name and model)
confirmed: (yes only if you opened the official page and it is for this exact part)
END

5. Save each one: onspec suggest --answer <that file> --part "<the part's name>" [--match "<its usb id>"]

When every part is done, tell the person, part by part, how to update it and what still needs them. Once they've updated a part, OnSpec notices by itself and offers to share how, so nobody with that part has to work it out again.
"""


def fix_all_argv(rows):
    """onspec fix --all: every "Update available" row that only the maker can install, or None."""
    todo = [r for r in rows or [] if r and r.get("brief") == "Update available" and fix_argv(r)]
    return ["omarchy-agent-prompt", prompt_all(todo)] if todo else None
