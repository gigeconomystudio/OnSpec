# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The daily watch, run by a scheduled GitHub Action, never on anyone's computer.

It opens every source link in the profiles, and for each newest-version fact with a
watch recipe ([facts.X.watch]: url and a pattern whose first group is the version) it
reads the maker's page. A new version is written into the profile for a pull request;
a page that stopped matching, a broken link, or a newest version nobody can watch and
nobody has checked lately goes into one issue for a person."""
import dataclasses
import datetime
import os
import re
import tomllib
import urllib.error
import urllib.request

from onspec.profiles import _files

USER_AGENT = "OnSpec-watch/1 (+https://github.com/gigeconomystudio/OnSpec)"
REDATE_DAYS = 30      # a confirmed version gets a fresh checked date at most this often
STALE_DAYS = 90       # the panel says "Recheck" after this many days; flag them first
BROKEN = {404, 410}
MAX_BYTES = 2_000_000


@dataclasses.dataclass
class Fetched:
    status: int       # HTTP status, or 0 when the site could not be reached
    text: str


def fetch(url):
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "text/html,*/*"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            return Fetched(response.status, response.read(MAX_BYTES).decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        return Fetched(e.code, "")
    except (urllib.error.URLError, OSError, ValueError):
        return Fetched(0, "")


def _facts(data):
    """(where, key, fact) for every fact table in a profile, its BIOS entries' included."""
    for key, fact in (data.get("facts") or {}).items():
        yield "", key, fact
    for entry in data.get("bios") or []:
        for key, fact in (entry.get("facts") or {}).items():
            yield f"BIOS {entry.get('version')}", key, fact


def run_watch(profiles_dir, fetcher=None, today=None):
    fetcher = fetcher or fetch
    today = today or datetime.date.today()
    report = {k: [] for k in ("changed", "confirmed", "lost", "broken", "blocked", "stale")}
    pages = {}

    def get(url):
        if url not in pages:
            pages[url] = fetcher(url)
        return pages[url]

    def unreachable(rel, url, fact_name, checked=None):
        """checked: when a person last compared a source link by hand. A site that refuses the
        robot isn't news while that is recent; a watch recipe passes none, so it is always news."""
        page = get(url)
        if page.status in BROKEN:
            report["broken"].append({"file": rel, "fact": fact_name, "url": url, "status": page.status})
        elif page.status != 200:
            recent = isinstance(checked, datetime.date) and (today - checked).days <= STALE_DAYS
            if not recent:
                entry = {"file": rel, "fact": fact_name, "url": url, "status": page.status}
                if isinstance(checked, datetime.date):
                    entry["checked"] = checked.isoformat()
                report["blocked"].append(entry)
        return page.status != 200

    for path in _files(profiles_dir):
        rel = os.path.relpath(path, profiles_dir)
        try:
            with open(path, "rb") as f:
                data = tomllib.load(f)
        except (OSError, tomllib.TOMLDecodeError):
            continue
        for where, key, fact in _facts(data):
            if not isinstance(fact, dict):
                continue
            name = f"{key} ({where})" if where else key
            source = fact.get("source")
            watch = fact.get("watch")
            checked = fact.get("checked")
            if isinstance(source, str) and source.startswith(("http://", "https://")):
                # A recipe's checked date is the robot's, written as it confirms: no hand check.
                unreachable(rel, source, name, None if isinstance(watch, dict) else checked)
            if not isinstance(watch, dict):
                if key.startswith("latest_") and isinstance(checked, datetime.date) \
                        and (today - checked).days > STALE_DAYS:
                    report["stale"].append({"file": rel, "fact": name, "checked": checked.isoformat()})
                continue
            if where or unreachable(rel, watch["url"], name):
                continue                       # recipes are for profile-wide facts only
            text = get(watch["url"]).text
            found = re.search(watch["pattern"], text)
            if not found:
                report["lost"].append({"file": rel, "fact": key, "url": watch["url"]})
            elif found.group(1) != str(fact.get("value")):
                shown = {m.group(1) for m in re.finditer(watch["pattern"], text)}
                report["changed"].append({"file": rel, "fact": key, "old": str(fact.get("value")),
                                          "new": found.group(1), "url": watch["url"],
                                          "only": shown == {found.group(1)}})
            elif not isinstance(checked, datetime.date) or (today - checked).days > REDATE_DAYS:
                report["confirmed"].append({"file": rel, "fact": key, "value": found.group(1)})
    return report


PLAIN_VERSION = re.compile(r"[0-9]{1,12}(\.[0-9]{1,12})*")


def newer_version(old, new):
    """Whether new is plainly a newer version than old: both dotted numbers with as many parts,
    compared as numbers. Anything else ("F4", "1.3b", "1.2" → "1.2.1") isn't plain: a person looks."""
    old, new = str(old or ""), str(new or "")
    if not (PLAIN_VERSION.fullmatch(old) and PLAIN_VERSION.fullmatch(new)) or old.count(".") != new.count("."):
        return False
    return tuple(map(int, new.split("."))) > tuple(map(int, old.split(".")))


def auto_mergeable(report):
    """The robot may merge its own change: at least one newer version, and every edit a newer
    latest_* version, the only one its page shows (a page listing several, a beta among them, is
    for a person to read), or a checked date. Dates alone wait in the pull request, so OnSpec
    doesn't offer an update every day for them. Anything else waits for a person."""
    changed = report.get("changed", [])
    return bool(changed) and all(c["fact"].startswith("latest_") and c.get("only")
                                 and newer_version(c["old"], c["new"]) for c in changed)


def _toml_string(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def _set_in_section(lines, header, settings):
    """Sets key = value lines inside one [header] table, adding any that are missing."""
    start = next(i for i, line in enumerate(lines) if line.strip() == f"[{header}]")
    end = next((i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith("[")), len(lines))
    for key, value in settings.items():
        for i in range(start + 1, end):
            if re.match(rf"\s*{re.escape(key)}\s*=", lines[i]):
                lines[i] = f"{key} = {value}\n"
                break
        else:
            lines.insert(start + 1, f"{key} = {value}\n")
            end += 1


def apply_changes(profiles_dir, report, today=None):
    """Writes new versions and fresh checked dates into the profiles; comments stay as they were.
    Returns the files changed."""
    today = (today or datetime.date.today()).isoformat()
    edits = {}
    for c in report["changed"]:
        edits.setdefault(c["file"], []).append((c["fact"], {"value": _toml_string(c["new"]), "checked": today}))
    for c in report["confirmed"]:
        edits.setdefault(c["file"], []).append((c["fact"], {"checked": today}))
    for rel, changes in edits.items():
        path = os.path.join(profiles_dir, rel)
        with open(path) as f:
            lines = f.readlines()
        for fact, settings in changes:
            _set_in_section(lines, f"facts.{fact}", settings)
        with open(path, "w") as f:
            f.writelines(lines)
    return sorted(edits)


def issue_body(report):
    """The text of the one open issue that asks a person to look; empty when nothing needs one."""
    parts = []
    if report["lost"]:
        parts.append("### Pages that no longer show a version\n\nThe maker's page changed shape; "
                     "fix the profile's watch pattern or url.\n")
        parts += [f"- `profiles/{x['file']}` {x['fact']}: {x['url']}" for x in report["lost"]]
    if report["broken"]:
        parts.append("\n### Broken links\n")
        parts += [f"- `profiles/{x['file']}` {x['fact']}: {x['url']} ({x['status']})" for x in report["broken"]]
    if report["stale"]:
        parts.append("\n### Newest versions to check by hand\n\nNo watch recipe, and last checked more than "
                     f"{STALE_DAYS} days ago.\n")
        parts += [f"- `profiles/{x['file']}` {x['fact']}: checked {x['checked']}" for x in report["stale"]]
    if report["blocked"]:
        parts.append("\n### Sites that refused the robot today\n\nNot broken: check each one in a browser. "
                     "When its fact still matches the page, set `checked = YYYY-MM-DD` on that fact: the "
                     f"site is left out of this issue for {STALE_DAYS} days.\n")
        parts += [f"- `profiles/{x['file']}` {x['fact']}: {x['url']} ({x['status'] or 'unreachable'}"
                  + (f"; last checked by hand {x['checked']}" if x.get("checked") else "") + ")"
                  for x in report["blocked"]]
    return "\n".join(parts).strip()


def pr_body(report):
    lines = ["Makers' pages show newer versions than the profiles do.", ""]
    lines += [f"- `profiles/{c['file']}` {c['fact']}: {c['old']} → **{c['new']}** ({c['url']})"
              for c in report["changed"]]
    if report["confirmed"]:
        lines += ["", "Still the newest, so their checked dates move to today:", ""]
        lines += [f"- `profiles/{c['file']}` {c['fact']}: {c['value']}" for c in report["confirmed"]]
    lines += ["", "Open each link and check the version before merging."]
    return "\n".join(lines)
