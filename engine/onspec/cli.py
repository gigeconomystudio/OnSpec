# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Command line entry point."""
import argparse
import dataclasses
import datetime
import json
import os
import sys

from onspec import __version__, pages, verify
from onspec.checks import bar_counts, run_checks, summarize
from onspec.detect import detect_all
from onspec.history import load_boots, notification, record_boot
from onspec.inventory import inventory
from onspec.plans import list_plans
from onspec.probe import Probe
from onspec.profiles import ProfileSet, load_profiles
from onspec.state import load_confirmed, auto_off, load_share
from onspec.submit import unknown_parts

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
PROFILES_DIR = os.path.join(REPO, "profiles")
BOOTS_IN_REPORT = 30


def build_parser():
    parser = argparse.ArgumentParser(
        prog="onspec",
        description="Before you overclock, make sure you're OnSpec.")
    parser.add_argument("--version", action="version",
                        version=f"onspec {__version__}")
    sub = parser.add_subparsers(dest="command")
    prof = sub.add_parser("profiles", help="work with hardware profiles")
    prof_sub = prof.add_subparsers(dest="profiles_command", required=True)
    val = prof_sub.add_parser("validate", help="check profile files for mistakes")
    val.add_argument("dir", nargs="?", default=PROFILES_DIR)
    val.add_argument("--placed", action="store_true",
                     help="also check each file sits at the path its id gives it (always, for OnSpec's own)")
    dbs = sub.add_parser("database", help="the profile database: fetch it, or build one to publish")
    dbs_sub = dbs.add_subparsers(dest="database_command", required=True)
    dbs_sub.add_parser("fetch", help="fetch the profiles for this computer's parts")
    bld = dbs_sub.add_parser("build", help="build a signed database from a folder of profiles")
    bld.add_argument("dir", help="the profiles, each at the path its id gives it")
    bld.add_argument("--out", required=True, metavar="DIR", help="where to write it")
    bld.add_argument("--version", required=True, metavar="V", help="year.month.day.serial, such as 2026.12.23.1")
    bld.add_argument("--names", metavar="FILE", help="name-only parts, one key<TAB>name line each")
    bld.add_argument("--expires", required=True, metavar="DAY", help="its last good day, such as 2027-01-27; no OnSpec takes it after")
    dbs_sub.add_parser("key", help="print the public key for the secret key in ONSPEC_DATABASE_KEY")
    chk = sub.add_parser("check", help="check this computer against its hardware's ratings")
    chk.add_argument("--json", action="store_true", help="print the report as JSON")
    source = chk.add_mutually_exclusive_group()
    source.add_argument("--fixture", metavar="DIR", help="read a saved snapshot instead of this computer")
    source.add_argument("--record", action="store_true",
                        help="add this start of the computer to the change log, once, and notify if a check moved")
    chk.add_argument("--profiles", metavar="DIR", default=PROFILES_DIR, help=argparse.SUPPRESS)
    hist = sub.add_parser("history", help="show what changed at each start of the computer")
    hist.add_argument("--boots", action="store_true", help="the per-boot change log (the default)")
    hist.add_argument("--json", action="store_true", help="print the log as JSON")
    snap = sub.add_parser("snapshot", help="save a sanitized copy of what OnSpec reads, for bug reports")
    snap.add_argument("dir")
    conf = sub.add_parser("confirm", help="confirm a check only you can see (such as a monitor menu setting)")
    conf.add_argument("--undo", action="store_true", help="take a confirmation back")
    conf.add_argument("check_id")
    sub.add_parser("setup", help="install the tools OnSpec can read more with (and FCLK on a Ryzen)")
    sub.add_parser("load-firmware", help="install firmware a network adapter's driver didn't find, and load it "
                                         "(Update All)")
    sbm = sub.add_parser("submit", help="show what Share Spec sends to OnSpec's hardware database (sends nothing)")
    sbm.add_argument("--json", action="store_true", help="show what would be sent, for the panel; sends nothing")
    sbm.add_argument("--note", default="", help="anything that looked wrong")
    # The panel's Send, which files the issue itself: add the note, then say it went. Neither sends.
    sbm.add_argument("--final", action="store_true", help=argparse.SUPPRESS)
    sbm.add_argument("--sent", action="store_true", help=argparse.SUPPRESS)
    sbm.add_argument("--note-stdin", action="store_true", help=argparse.SUPPRESS)
    sbm.add_argument("--token", default="", help=argparse.SUPPRESS)
    sbm.add_argument("--auto", action="store_true",
                     help="for the panel: parts never shared before, ready for it to share automatically (sends nothing)")
    sbm.add_argument("--auto-share", choices=("off",),
                     help="turn automatic sharing off (only OnSpec's panel can turn it on)")
    sbm.add_argument("--fixture", metavar="DIR", help=argparse.SUPPRESS)
    drf = sub.add_parser("drafts", help="write draft profiles from a hardware issue (the GitHub Action uses this)")
    drf.add_argument("body", help="a file holding the issue's text")
    drf.add_argument("--issue", type=int, required=True, help="the issue's number")
    drf.add_argument("--profiles", default=PROFILES_DIR, help=argparse.SUPPRESS)
    fx = sub.add_parser("fix", help="start your own AI agent on one firmware row (the panel's Fix With Agent)")
    fx.add_argument("check_id", nargs="?", help="the row's id, as onspec check --json gives it")
    fx.add_argument("--all", action="store_true", help="every update only the maker can install")
    sg = sub.add_parser("suggest", help="what an agent found for Fix With Agent: kept for the person, who shares it from the panel")
    sg.add_argument("--answer", metavar="FILE", help="save the agent's ONSPEC SOURCE block (a file, or - for standard input)")
    sg.add_argument("--part", default="", help="with --answer: the part's name, as OnSpec shows it")
    sg.add_argument("--match", default="", help="with --answer: OnSpec's USB id for it, such as \"usb 1c75:0288\"")
    sg.add_argument("--list", action="store_true", help="print the saved drafts as JSON")
    sg.add_argument("--discard", metavar="ID", help="forget a draft")
    # The panel's Share how: the report its Send files. It sends nothing.
    sg.add_argument("--preview", metavar="ID", help=argparse.SUPPRESS)
    sg.add_argument("--json", action="store_true", help="print the result as JSON")
    wch = sub.add_parser("watch", help="check profile sources and makers' newest versions (the daily Action uses this)")
    wch.add_argument("--apply", action="store_true", help="write new versions and checked dates into the profiles")
    wch.add_argument("--pr-body", metavar="FILE", help="write the pull request's text here when something changed")
    wch.add_argument("--issue-body", metavar="FILE", help="write the issue's text here (empty when nothing needs a person)")
    wch.add_argument("--auto", metavar="FILE",
                     help="with --apply: write yes here when the change may merge itself (only newer versions and dates)")
    wch.add_argument("--profiles", default=PROFILES_DIR, help=argparse.SUPPRESS)
    sub.add_parser("link", help="put onspec on PATH: a link in ~/.local/bin (the panel does this)")
    vfy = sub.add_parser("verify", help="say whether this OnSpec is unmodified code published on GitHub")
    vfy.add_argument("--json", action="store_true", help="the same as JSON")
    upd = sub.add_parser("update", help="update OnSpec from GitHub with Omarchy's plugin update")
    upd.add_argument("--check", action="store_true", help="only say, as JSON, whether a newer OnSpec is on GitHub")
    upd.add_argument("--notify", action="store_true",
                     help="with --check: a desktop notification, once, for a newer released version")
    return parser


def _json_default(value):
    if isinstance(value, (set, frozenset)):
        return sorted(value)
    raise TypeError(f"cannot serialise {type(value).__name__}")


def matched_profiles(hw, profiles):
    found = [profiles.for_cpu(hw.cpu), profiles.for_board(hw.board)]
    found += [profiles.for_dimm(d) for d in hw.dimms]
    found += [profiles.for_gpu(g) for g in hw.gpus]
    found += [profiles.for_gpu_card(g) for g in hw.gpus]
    found += [profiles.for_display(d) for d in hw.displays]
    found += [profiles.for_drive(d) for d in hw.drives]
    found += [profiles.for_nic(n) for n in hw.nics]
    found += [profiles.for_usb(u.usb_id) for u in hw.firmware.usb or []]
    found += [profiles.for_fwupd(d) for d in hw.firmware.fwupd or []]
    found += [profiles.for_acpi(h) for h in hw.firmware.acpi or []]
    unique = []
    for p in found:
        if p is not None and p not in unique:
            unique.append(p)
    return unique


def _record(probe, hw, results, now):
    """The log is extra: no trouble with it may cost the user their check."""
    try:
        entry = record_boot(hw, results, now)
        news = notification(entry) if entry else None
        if news:
            probe.run("notify", *news)
    except Exception as e:
        if os.environ.get("ONSPEC_DEBUG") == "1":
            raise
        print(f"onspec: the change log was not updated: {type(e).__name__}: {e}", file=sys.stderr)
    try:
        from onspec import announce
        announce.announce([r.to_dict() for r in results],
                          lambda headline, text: probe.run("notify", headline, text) is not None)
    except Exception as e:
        if os.environ.get("ONSPEC_DEBUG") == "1":
            raise
        print(f"onspec: firmware updates were not announced: {type(e).__name__}: {e}", file=sys.stderr)


# The layout of `check --json` and `history --json`; it goes up when a key is removed or changes meaning.
JSON_FORMAT = 1


def current_profiles(profiles_dir, live=True):
    """The profiles, with newer firmware versions GitHub already has (onspec.newest) for OnSpec's own,
    on this computer only: a saved snapshot is judged the same way on every machine."""
    loaded, commit = load_profiles(profiles_dir), None
    if live and os.path.realpath(profiles_dir) == os.path.realpath(PROFILES_DIR):
        from onspec import newest
        data = newest.load()
        applied = newest.apply(loaded, profiles_dir, data)
        if any(a is not b for a, b in zip(applied, loaded)):
            commit = newest.short_commit(data.get("commit"))
        loaded = applied
        from onspec import database
        if database.published():        # turned off: the profiles OnSpec came with, whatever is cached
            loaded = database.merged(loaded, profiles_dir, database.cache_dir())
    return ProfileSet(loaded, newest_commit=commit)


def database_version():
    """The fetched profile database's version on this computer, or None: OnSpec's own profiles only."""
    from onspec import database
    return database.version(database.cache_dir()) if database.published() else None


def database_expired():
    """Is the fetched database past the last good day its manifest named? It is still used."""
    from onspec import database
    return database.published() and database.expired(database.cache_dir())


def build_report(probe, profiles_dir, record=False, profiles=None):
    profiles = profiles or current_profiles(profiles_dir, live=probe.live)
    hw = detect_all(probe, profiles.midi_identity_ids(), profiles.monitor_version_ids(), profiles.zensmu_tried)
    results = run_checks(hw, profiles, load_confirmed())
    warn, fail = bar_counts(results)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    needed = _setup_needed(probe, profiles) if probe.live else []
    if record:
        _record(probe, hw, results, now)
        _announce_tools(probe, needed)
    return {
        "format": JSON_FORMAT,
        "onspec_version": __version__,
        "database": database_version() if probe.live else None,       # the profile database's version
        "database_expired": database_expired() if probe.live else False,    # past its last good day
        "code": verify.local_state(REPO) if probe.live else None,     # a fixture isn't this checkout
        "generated_at": now,
        "boot_id": hw.platform.boot_id,
        "hardware": dataclasses.asdict(hw),
        "profiles": [{"kind": p.kind, "file": os.path.relpath(p.path, profiles_dir), "name": p.name}
                     for p in matched_profiles(hw, profiles)],
        "inventory": pages.finish(inventory(hw, profiles), results),      # before results: it shortens their titles
        "unknown_parts": unknown_parts(hw, profiles, load_share()["shared"] if probe.live else ()),
        "setup": needed,
        "results": [r.to_dict() for r in results],
        "summary": summarize(results),
        "bar": {"warn": warn, "fail": fail},
        "boots": load_boots(BOOTS_IN_REPORT) if probe.live else [],
        "plans": list_plans([r.to_dict() for r in results]) if probe.live else [],   # a check notices updates
    }


def _announce_tools(probe, needed):
    from onspec.setup import announce_tools
    try:
        announce_tools(needed, lambda headline, text: probe.run("notify", headline, text) is not None)
    except Exception as e:
        if os.environ.get("ONSPEC_DEBUG") == "1":
            raise
        print(f"onspec: missing tools were not announced: {type(e).__name__}: {e}", file=sys.stderr)


def _setup_needed(probe, profiles):
    from onspec.setup import read_state, setup_needed
    try:
        return setup_needed(read_state(probe, tried=profiles.zensmu_tried))
    except OSError:
        return []


def cmd_check(args):
    if args.fixture:
        probe = Probe(root=os.path.join(args.fixture, "fs"), commands_dir=os.path.join(args.fixture, "cmd"))
    else:
        probe = Probe()
        from onspec import database
        if args.record and database.published() and database.first_run(database.cache_dir()):
            try:
                refresh_database(probe)       # the panel's first check: this report already uses it
            except (database.Refused, OSError) as e:      # never the check's problem
                print(f"onspec: the profile database was not fetched: {e}", file=sys.stderr)
    report = build_report(probe, args.profiles, args.record)
    if args.json:
        print(json.dumps(report, indent=1, default=_json_default, ensure_ascii=False))
    else:
        from onspec.render import render_text
        sys.stdout.write(render_text(report))
    return 0


def cmd_history(args):
    from onspec.render import render_boots
    boots = load_boots()
    if args.json:
        print(json.dumps({"format": JSON_FORMAT, "boots": boots}, indent=1, ensure_ascii=False))
    else:
        sys.stdout.write(render_boots(boots))
    return 0


def cmd_snapshot(args):
    from onspec.snapshot import take_snapshot
    if os.path.exists(args.dir) and (not os.path.isdir(args.dir) or os.listdir(args.dir)):
        print(f"onspec: {args.dir} is not empty; choose a new directory", file=sys.stderr)
        return 1
    profiles = current_profiles(PROFILES_DIR)
    take_snapshot(args.dir, midi_ids=profiles.midi_identity_ids(), monitor_ids=profiles.monitor_version_ids(),
                  zensmu_tried=profiles.zensmu_tried)
    print(f"Snapshot written to {args.dir} (personal data removed; please look it over before sharing).")
    return 0


def cmd_confirm(args):
    from onspec.state import set_confirmed
    set_confirmed(args.check_id, not args.undo)
    print(f"{'Removed' if args.undo else 'Confirmed'}: {args.check_id}")
    return 0


def cmd_fix(args):
    import shutil
    from onspec.suggest import fix_all_argv, fix_argv
    if bool(args.all) == bool(args.check_id):
        print("Give one row's id, or --all.")
        return 2
    report = build_report(Probe(), PROFILES_DIR)
    if args.all:
        argv = fix_all_argv(report["results"])
    else:
        argv = fix_argv(next((r for r in report["results"] if r["id"] == args.check_id), None))
    if argv is None:
        print("Nothing here for an agent to update." if args.all else "That row has nothing for an agent to fix.")
        return 1
    if not shutil.which(argv[0]):
        print("Omarchy's agent launcher isn't here. Give your AI agent this task:\n\n" + argv[1])
        return 1
    os.execvp(argv[0], argv)


def _report_version():
    from onspec.submit import version_line
    code = verify.local_state(REPO)
    return version_line(__version__, code["commit"], current_profiles(PROFILES_DIR).newest_commit,
                        len(code["changed"]))


def _live_rows():
    return build_report(Probe(), PROFILES_DIR)["results"]


def _save_draft(path, part, match, as_json=False):
    from onspec.plans import save_plan
    text = sys.stdin.read() if path == "-" else open(path).read()
    plan, problem = save_plan(text, part, match, _live_rows())
    if as_json:
        print(json.dumps({"saved": bool(plan), "id": plan["id"] if plan else "", "error": problem or ""}))
    elif plan:
        print(("Saved. When the person has updated the part, OnSpec notices by itself and offers to share how. "
               if plan["report"]["before"] else
               "Saved, but OnSpec can't read this part's version, so it can't tell when it's updated; "
               "the person keeps your steps on OnSpec's panel. ") + "Don't install anything yourself.")
    else:
        print(f"Not saved: {problem}")
    return 0 if plan else 1


def cmd_suggest(args):
    """Fix With Agent's drafts: saved by the agent, shared by the person from the panel."""
    from onspec import plans
    actions = [bool(args.answer), args.list, bool(args.discard), bool(args.preview)]
    if sum(actions) != 1 or (args.answer and not args.part):
        print("Use one of: --answer FILE --part NAME, --list, --discard ID.", file=sys.stderr)
        return 2
    if args.answer:
        return _save_draft(args.answer, args.part, args.match, args.json)
    if args.list:
        print(json.dumps(plans.list_plans(_live_rows())))
        return 0
    if args.discard:
        return 0 if plans.discard_plan(args.discard) else 1
    got = plans.preview_plan(args.preview, _report_version())
    print(json.dumps(got or {"error": "Only an update OnSpec has seen can be shared."}))
    return 0 if got else 1


def cmd_setup():
    from onspec.detect.fclk import detect_fclk
    from onspec.detect.smu import fclk_reading
    from onspec.setup import read_state, run_setup
    return run_setup(read_state(Probe(), tried=current_profiles(PROFILES_DIR).zensmu_tried), fclk=lambda: detect_fclk(Probe()), smu=lambda: fclk_reading(Probe())[1])


def cmd_load_firmware():
    from onspec.load_firmware import run_load
    return run_load(Probe(), current_profiles(PROFILES_DIR))


def cmd_verify(args):
    status = verify.verify_status(REPO)
    if args.json:
        print(json.dumps({**status, "version": __version__}))
        return status["exit"]
    if status["error"] == "not-git":
        print(f"OnSpec {__version__}: can't verify: this folder isn't a git checkout.")
        return status["exit"]
    if status["error"]:
        print(f"OnSpec {__version__}: can't verify: git couldn't read this checkout. Check that git is installed.")
        return status["exit"]
    head, changed = f"OnSpec {__version__} ({status['commit']})", status["changed"]
    if changed:
        print(f"{head}: {len(changed)} file{'s' if len(changed) != 1 else ''} changed:")
        for path in changed:
            print(f"  {path}")
        if status["published"] is False:
            print("GitHub's main doesn't have this commit either.")
    elif status["published"] is True:
        print(f"{head}: unmodified, published on GitHub's main.")
    elif status["published"] is False:
        print(f"{head}: unmodified, but GitHub's main doesn't have this commit.")
    else:
        print(f"{head}: unmodified; couldn't reach GitHub to confirm the commit.")
    return status["exit"]


def cmd_submit(args):
    """Share Spec. OnSpec only prepares the submission: the panel's Send files it (qml/Publisher.qml)."""
    from onspec.sanitize import collect_secrets
    from onspec.submit import auto_outgoing, build_submission, finalize, mark_sent, preview, read_note, show
    if args.auto_share:
        auto_off()
        print("Automatic sharing is off.")
        return 0
    if args.sent:                          # the panel filed it: its parts no longer count as new
        print(json.dumps({"ok": mark_sent(args.token)}))
        return 0
    if args.fixture:
        probe = Probe(root=os.path.join(args.fixture, "fs"), commands_dir=os.path.join(args.fixture, "cmd"))
    else:
        probe = Probe()
    note = read_note(sys.stdin) if args.note_stdin else args.note
    # A saved snapshot is never filed by gh or the relay: at most the browser form.
    offline = {"has_gh": (lambda: False), "relay": False} if args.fixture else {}
    if args.final:                         # Send: exactly the preview the person saw, with their note
        out = finalize(args.token, note, collect_secrets(probe), **offline)
        print(json.dumps({"outgoing": out} if out else {"stale": True}))
        return 0
    profiles = current_profiles(PROFILES_DIR, live=not args.fixture)
    hw = detect_all(probe, profiles.midi_identity_ids(), profiles.monitor_version_ids(), profiles.zensmu_tried)
    results = run_checks(hw, profiles, set() if args.fixture else load_confirmed())
    code = verify.local_state(REPO)
    sub = build_submission(hw, profiles, results, __version__, code["commit"], collect_secrets(probe), note=note,
                           shared=load_share()["shared"], changed=len(code["changed"]))
    if args.auto:
        print(json.dumps(auto_outgoing(sub, **offline)))
        return 0
    if args.json:
        print(json.dumps(preview(sub)))
        return 0
    return show(sub)


def _keep_newest(status):
    """GitHub's newer firmware versions, for check to use before OnSpec is updated (onspec.newest).
    Offline or unreadable: what was kept stays. Never in the way of the panel's answer. True when
    the versions kept changed, so the panel checks again at once."""
    from onspec import newest
    try:
        before = newest.load().get("facts") or {}
        if status.get("available"):
            data = newest.collect(REPO, PROFILES_DIR)
            newest.save(data) if data is not None else newest.clear()
        elif not status.get("error"):
            newest.clear()
        return (newest.load().get("facts") or {}) != before
    except Exception as e:
        print(f"onspec: newer firmware versions were not kept: {type(e).__name__}: {e}", file=sys.stderr)
        return False


def _refresh_database_daily():
    """With the update check, at most once a day: fetch the database for this computer's parts as
    they are now. True when what's cached changed. Never in the way of the panel's answer."""
    from onspec import database
    try:
        cache = database.cache_dir()
        if not database.published() or not database.due(cache):
            return False
        before = database.cached(cache)
        refresh_database(Probe())
        return database.cached(cache) != before
    except Exception as e:
        print(f"onspec: the profile database was not refreshed: {type(e).__name__}: {e}", file=sys.stderr)
        return False


def cmd_update(args):
    import subprocess
    from onspec import update
    if args.check:
        status = update.update_status(REPO)
        status["newer_versions"] = _keep_newest(status)
        if _refresh_database_daily():
            status["newer_versions"] = True       # the panel checks again with what arrived
        if args.notify:
            try:
                probe = Probe()
                update.announce_release(status, __version__,
                                        lambda headline, text: probe.run("notify", headline, text) is not None)
            except Exception as e:      # the panel still needs its answer
                print(f"onspec: the new version was not announced: {type(e).__name__}: {e}", file=sys.stderr)
        print(json.dumps(status))
        return 0
    try:
        code = subprocess.run(update.update_command()).returncode
        from onspec import database
        if code == 0 and database.published():
            # The updated OnSpec's own fetch; whether it worked doesn't change the update's result.
            subprocess.run([sys.executable, os.path.join(REPO, "bin", "onspec"), "database", "fetch"])
        return code
    except OSError:
        print("omarchy-plugin-update was not found.", file=sys.stderr)
        return 127


def _database_secret():
    """The database's secret signing key, from the environment (never a file in the repository)."""
    try:
        secret = bytes.fromhex(os.environ.get("ONSPEC_DATABASE_KEY", ""))
    except ValueError:
        secret = b""
    if len(secret) != 32:
        print("Set ONSPEC_DATABASE_KEY to the database's secret key (64 hex digits).", file=sys.stderr)
        return None
    return secret


def refresh_database(probe):
    """Fetch the database's shards for the parts this computer has; its version. Raises
    database.Refused. The only place OnSpec goes online for profiles: a plugin's first check, its
    update check (at most once a day), the Update button and `onspec database fetch`."""
    from onspec import database
    profiles = current_profiles(PROFILES_DIR)
    build_report(probe, PROFILES_DIR, profiles=profiles)        # asks for every part this computer has
    return database.fetch(profiles.asked, database.cache_dir(),
                          database.http_get(database.DATABASE_URL, __version__,
                                            manifest_base=database.DATABASE_MANIFEST_URL),
                          bytes.fromhex(database.DATABASE_KEY))


def cmd_database(args):
    from onspec import database, ed25519, index
    if args.database_command == "fetch":
        if not database.published():
            print("The profile database is turned off (ONSPEC_DATABASE=off). "
                  "OnSpec is using the profiles it came with.", file=sys.stderr)
            return 1
        try:
            print(f"Profile database {refresh_database(Probe())}")
        except (database.Refused, OSError) as e:
            print(f"The profile database was not updated: {e}.", file=sys.stderr)
            return 1
        return 0
    secret = _database_secret()
    if secret is None:
        return 1
    if args.database_command == "key":
        print(ed25519.public_key(secret).hex())
        return 0
    names = {}
    if args.names:
        with open(args.names, encoding="utf-8") as f:
            names = index.read_records(f.read())
    try:
        manifest = database.build(args.dir, args.out, args.version, secret, names=names, expires=args.expires)
    except ValueError as e:
        print(e, file=sys.stderr)
        return 1
    print(f"Profile database {manifest['version']}: {len(manifest['shards'])} shards")
    return 0


def cmd_profiles_validate(args):
    from onspec.profiles import load_profiles, validate_profiles
    own = os.path.realpath(args.dir) == os.path.realpath(PROFILES_DIR)
    errors = validate_profiles(args.dir, placed=args.placed or own)
    for error in errors:
        print(error)
    if errors:
        return 1
    print(f"{len(load_profiles(args.dir))} profiles OK")
    return 0


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _dispatch(parser, args)
    except Exception as e:  # one line for people, a traceback for developers
        if os.environ.get("ONSPEC_DEBUG") == "1":
            raise
        print(f"onspec: internal error: {type(e).__name__}: {e}", file=sys.stderr)
        return 2


def _dispatch(parser, args):
    if args.command == "check":
        return cmd_check(args)
    if args.command == "profiles":
        return cmd_profiles_validate(args)
    if args.command == "history":
        return cmd_history(args)
    if args.command == "snapshot":
        return cmd_snapshot(args)
    if args.command == "confirm":
        return cmd_confirm(args)
    if args.command == "setup":
        return cmd_setup()
    if args.command == "load-firmware":
        return cmd_load_firmware()
    if args.command == "submit":
        return cmd_submit(args)
    if args.command == "update":
        return cmd_update(args)
    if args.command == "verify":
        return cmd_verify(args)
    if args.command == "database":
        return cmd_database(args)
    if args.command == "drafts":
        from onspec.drafts import drafts_from_issue, write_drafts
        with open(args.body) as f:
            written = write_drafts(drafts_from_issue(f.read()), args.profiles, args.issue)
        for path in written:
            print(path)
        return 0
    if args.command == "fix":
        return cmd_fix(args)
    if args.command == "suggest":
        return cmd_suggest(args)
    if args.command == "watch":
        from onspec import watch
        report = watch.run_watch(args.profiles)
        changed = watch.apply_changes(args.profiles, report) if args.apply else []
        if args.pr_body and changed:
            with open(args.pr_body, "w") as f:
                f.write(watch.pr_body(report) + "\n")
        if args.issue_body:
            with open(args.issue_body, "w") as f:
                f.write(watch.issue_body(report))
        if args.auto:
            with open(args.auto, "w") as f:
                f.write("yes\n" if changed and watch.auto_mergeable(report) else "")
        print(json.dumps({k: len(v) for k, v in report.items()}))
        return 0
    if args.command == "link":
        from onspec.link import link_command
        got = link_command(os.path.join(REPO, "bin", "onspec"))
        if got == "skipped":
            print("~/.local/bin/onspec is something else; left it alone.")
        return 0
    parser.print_help()
    return 0
