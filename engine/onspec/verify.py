# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Whether this OnSpec is the code GitHub published: its commit and changed files, read from git
without going online, and, only when asked (`onspec verify`), whether GitHub's main has the commit.

This catches honest edits and development checkouts, not fakes: a copy can be made to say anything."""
import re
import subprocess

from onspec.update import _is_git

# Published means this repository's main: a fork's, or whatever origin names, isn't.
GITHUB = "https://github.com/gigeconomystudio/OnSpec.git"

# A share's version line, as `submit.version_line` writes it.
SHARED_LINE = re.compile(r"^OnSpec \d+\.\d+\.\d+ \(([0-9a-f]{4,40})\)(, \d+ files? changed)?"
                         r"(, with firmware versions from GitHub at [0-9a-f]{4,40})?$")


def _git(argv):
    """(exit code, output). A file name that isn't UTF-8 must not break the panel's whole report."""
    try:
        done = subprocess.run(argv, capture_output=True, text=True, errors="replace", timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return 127, ""
    return done.returncode, done.stdout


def local_state(directory, run=_git, is_git=_is_git):
    """{"commit": short id or None, "changed": [paths], "error": ""}. Never online. error is "not-git"
    for a folder that isn't a git checkout, "git-failed" for one git couldn't read (git missing, say).

    Changed: what `git status` lists, tracked files changed or deleted and untracked files git
    doesn't ignore (a new file can change what OnSpec does as much as an edited one)."""
    if not is_git(directory):
        return {"commit": None, "changed": [], "error": "not-git"}
    failed = {"commit": None, "changed": [], "error": "git-failed"}
    git = ["git", "-C", directory]
    code, out = run(git + ["rev-parse", "--short", "HEAD"])
    commit = out.strip()
    if code != 0 or not commit:
        return failed
    # --no-optional-locks: a check in the background must never make a commit or an update fail
    code, out = run(git + ["--no-optional-locks", "status", "--porcelain", "-z", "--untracked-files=normal"])
    if code != 0:
        return failed
    return {"commit": commit, "changed": _paths(out), "error": ""}


def _paths(porcelain):
    """Paths from `git status --porcelain -z`: "XY path", and a rename's old path as the next entry."""
    entries, changed = porcelain.split("\0"), []
    skip = False
    for entry in entries:
        if skip:
            skip = False
            continue
        if len(entry) < 4:
            continue
        changed.append(entry[3:])
        skip = entry[0] in "RC" or entry[1] in "RC"
    return changed


def published(directory, commit, run=_git):
    """Does GitHub's main have this commit? None when GitHub can't be reached."""
    git = ["git", "-C", directory]
    if run(git + ["fetch", "--quiet", GITHUB, "main"])[0] != 0:
        return None
    code = run(git + ["merge-base", "--is-ancestor", commit, "FETCH_HEAD"])[0]
    return True if code == 0 else False if code == 1 else None


def verify_status(directory, run=_git, is_git=_is_git):
    """local_state plus "published" (None: git can't tell, or offline) and the command's exit code:
    0 unmodified and published, 1 changed or not on main, 2 can't tell."""
    state = local_state(directory, run=run, is_git=is_git)
    if state["error"]:
        return {**state, "published": None, "exit": 2}
    on_main = published(directory, state["commit"], run=run)
    if state["changed"] or on_main is False:
        code = 1
    else:
        code = 0 if on_main else 2
    return {**state, "published": on_main, "exit": code}


def share_flags(body, on_main):
    """Should a hardware issue get the `modified` label? Yes when its version line says files were
    changed, names no commit, or names one that on_main(commit) doesn't say GitHub's main has
    (False, or None for a commit GitHub doesn't know)."""
    section = re.search(r"^### OnSpec version\s*\n(.*?)(?=^### |\Z)", body, re.M | re.S)
    lines = [l.strip() for l in section.group(1).splitlines()] if section else []
    found = next(filter(None, map(SHARED_LINE.match, lines)), None)
    if not found or found.group(2):
        return True
    return on_main(found.group(1)) is not True
