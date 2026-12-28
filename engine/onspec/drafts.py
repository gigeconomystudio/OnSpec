# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Hardware submission issues to draft profiles, for the GitHub Action that opens a pull request.

Issue text comes from anyone, so nothing in it is copied as it is: each draft is parsed as
TOML, only its kind, name and match keys are kept (checked like any profile), and the file
is written fresh under a name made only of letters, digits and dashes."""
import json
import os
import re
import tomllib
import unicodedata

from onspec import index
from onspec.profiles import KINDS, _profile_errors, load_profiles

SECTION = "### Draft profiles for parts without one"
MAX_NAME = 120
MAX_VALUE = 100


def _section(body):
    start = body.find(SECTION)
    if start < 0:
        return ""
    m = re.search(r"```\n(.*?)\n```", body[start:], re.S)
    return m.group(1) if m else ""


def _printable(text):
    """No tabs, line ends, or characters that hide or reorder text."""
    return text.isprintable() and not any(unicodedata.category(c) in ("Cf", "Co", "Cs") for c in text)


def _plain(value):
    """Match values as profiles write them: text or whole numbers, alone or in a short list."""
    ok = lambda v: (isinstance(v, str) and 0 < len(v) <= MAX_VALUE and _printable(v)) or \
        (isinstance(v, int) and not isinstance(v, bool))
    return ok(value) or (isinstance(value, list) and 0 < len(value) <= 20 and all(ok(v) for v in value))


def drafts_from_issue(body):
    """[{kind, name, match}] for every well-formed draft in the issue; anything odd is dropped."""
    out = []
    for chunk in re.split(r"\n(?=schema = )", _section(body or "")):
        try:
            data = tomllib.loads(chunk)
        except tomllib.TOMLDecodeError:
            continue
        kind, name, match = data.get("kind"), data.get("name"), data.get("match")
        if kind not in KINDS or not isinstance(name, str) or not 0 < len(name) <= MAX_NAME or not _printable(name):
            continue
        if not isinstance(match, dict) or not all(isinstance(k, str) and _plain(v) for k, v in match.items()):
            continue
        draft = {"kind": kind, "name": name, "match": match}
        if _profile_errors("draft", {"schema": 1, **draft}):
            continue
        out.append(draft)
    return out


def write_drafts(drafts, profiles_dir, issue):
    """Write each draft that no profile covers yet, at the path its id gives it (onspec.index); the
    paths written, relative to profiles_dir. A part whose path is taken already has a profile."""
    known = [(p.kind, p.match) for p in load_profiles(profiles_dir)] if os.path.isdir(profiles_dir) else []
    written = []
    for d in drafts:
        rel = index.profile_path(d["kind"], d["match"])
        if rel is None or (d["kind"], d["match"]) in known or os.path.exists(os.path.join(profiles_dir, rel)):
            continue
        known.append((d["kind"], d["match"]))
        os.makedirs(os.path.dirname(os.path.join(profiles_dir, rel)), exist_ok=True)
        lines = ["# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0",
                 f"# Drafted from hardware submission #{int(issue)} (released to the public domain, CC0).",
                 "# Only names the part so far: add its rated specs before or after merging.",
                 "schema = 1", f"kind = {json.dumps(d['kind'])}", f"name = {json.dumps(d['name'])}", "", "[match]"]
        lines += [f"{k} = {json.dumps(v)}" for k, v in d["match"].items()]
        with open(os.path.join(profiles_dir, rel), "w") as f:
            f.write("\n".join(lines) + "\n")
        written.append(rel)
    return written
