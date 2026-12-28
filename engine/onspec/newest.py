# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Newer firmware versions from GitHub's profiles, before OnSpec itself is updated.

The panel's update check (at login and every 6 hours) already fetches GitHub's OnSpec into the
plugin's clone. Its profiles are read from there as data, checked by this OnSpec's own validator,
and their newer `latest_*` facts kept in the state folder for `onspec check` to use. Nothing new
is downloaded or sent, and no fetched code runs."""
import dataclasses
import datetime
import hashlib
import json
import os
import pathlib
import re
import subprocess
import tempfile
import tomllib

from onspec.profiles import _fact_errors, _facts, _profile_errors
from onspec.state import locked, state_dir

FIELDS = ("value", "status", "source", "confirmations", "checked", "label")
REPO = pathlib.Path(__file__).resolve().parents[2]       # this OnSpec's checkout


def _git(argv):
    try:
        done = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return 1, ""
    return done.returncode, done.stdout


def _file(repo=None):
    """One file per checkout: the installed plugin's and a developer's own never mix."""
    where = os.path.realpath(repo or REPO)
    return state_dir() / f"newest-{hashlib.sha256(where.encode()).hexdigest()[:12]}.json"


def _latest(data):
    facts = data.get("facts") if isinstance(data, dict) else None
    return {k: v for k, v in (facts or {}).items() if k.startswith("latest_") and isinstance(v, dict)}


def collect(directory, profiles_dir, run=_git):
    """{"commit", "facts": {relative path: {key: fact}}} for the fetched profiles' latest_* facts
    that differ from the installed ones, each with the installed value it replaces ("was"); None
    when GitHub isn't simply ahead (a checkout someone develops in keeps its own profiles)."""
    git = ["git", "-C", str(directory)]
    code, commit = run(git + ["rev-parse", "--verify", "FETCH_HEAD^{commit}"])
    commit = commit.strip()
    if code != 0 or not commit or run(git + ["merge-base", "--is-ancestor", "HEAD", commit])[0] != 0:
        return None           # read once: a second bar's fetch can't change it halfway
    code, listing = run(git + ["ls-tree", "-r", "-z", "--name-only", commit, "--", "profiles"])
    if code != 0:
        return None
    found = {}
    for path in listing.split("\0"):
        if not path.startswith("profiles/") or not path.endswith(".toml"):
            continue
        rel = path[len("profiles/"):]
        try:
            newer = _newer(rel, run(git + ["show", f"{commit}:{path}"]), profiles_dir)
        except (OSError, tomllib.TOMLDecodeError, TypeError, ValueError, AttributeError):
            continue          # not installed yet, or unreadable: one file never stops the rest
        if newer:
            found[rel] = newer
    return {"commit": commit, "facts": found}


def _newer(rel, shown, profiles_dir):
    code, text = shown
    if code != 0:
        return {}
    fetched = tomllib.loads(text)
    if _profile_errors(rel, fetched):
        return {}
    with open(os.path.join(profiles_dir, rel), "rb") as f:
        installed = _latest(tomllib.load(f))
    newer = {}
    for key, fact in _latest(fetched).items():
        if key not in installed or fact.get("value") == installed[key].get("value"):
            continue
        if not all(_plain(fact.get(k)) for k in ("value", "source", "label")) \
                or not _plain(installed[key].get("value")):
            continue          # what JSON can't keep, this OnSpec doesn't compare
        kept = {k: fact.get(k) for k in FIELDS}
        kept["confirmations"] = int(fact.get("confirmations") or 0)
        if isinstance(fact.get("checked"), datetime.date):
            kept["checked"] = fact["checked"].isoformat()
        kept["was"] = installed[key]["value"]
        newer[key] = kept
    return newer


def _plain(value):
    return value is None or (isinstance(value, (str, int, float)) and not isinstance(value, bool))


def save(data, path=None):
    path = pathlib.Path(path or _file())
    with locked(path):
        fd, tmp = tempfile.mkstemp(prefix=".newest-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(fd, "w") as f:
                f.write(json.dumps(data, indent=1, sort_keys=True) + "\n")
            os.replace(tmp, path)
        except BaseException:
            pathlib.Path(tmp).unlink(missing_ok=True)
            raise


def clear(path=None):
    pathlib.Path(path or _file()).unlink(missing_ok=True)


def load(path=None):
    try:
        data = json.loads(pathlib.Path(path or _file()).read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def short_commit(commit):
    """The saved commit as git shortens it, "1a2b3c4", or "unknown" when it isn't one."""
    commit = str(commit or "")
    return commit[:7] if re.fullmatch(r"[0-9a-f]{7,64}", commit) else "unknown"


def _fact(key, raw):
    """A Fact from saved data, or None when it isn't one this OnSpec would accept."""
    if not isinstance(raw, dict) or not key.startswith("latest_"):
        return None
    raw = dict(raw)
    try:
        if raw.get("checked") is not None:
            raw["checked"] = datetime.date.fromisoformat(raw["checked"])
        raw.pop("was", None)
        if raw.get("label") is None:
            raw.pop("label", None)
        if _fact_errors("newest", key, raw):
            return None
        return _facts({key: raw}).get(key)
    except (TypeError, ValueError, AttributeError):
        return None


def apply(profiles, profiles_dir, data):
    """The profiles, with a newer latest_* fact from data where the same file still has the
    value it replaced: once OnSpec is updated, its own (as new or newer) wins."""
    facts = data.get("facts") if isinstance(data, dict) else None
    if not isinstance(facts, dict) or not facts:
        return profiles
    out = []
    for p in profiles:
        newer = facts.get(os.path.relpath(p.path, profiles_dir))
        if isinstance(newer, dict):
            replaced = {k: f for k, f in ((k, _fact(k, raw)) for k, raw in newer.items())
                        if f is not None and k in p.facts and isinstance(newer[k], dict)
                        and "was" in newer[k] and newer[k]["was"] == p.facts[k].value}
            if replaced:
                p = dataclasses.replace(p, facts={**p.facts, **replaced})
        out.append(p)
    return out
