# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""qml/Engine.qml against stand-in engines, run headless in Quickshell when it
is installed: good answers, failures, garbage, hangs, confirming and recovery."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from tests import REPO

QUICKSHELL = shutil.which("quickshell")
ISSUE = "https://github.com/gigeconomystudio/OnSpec/issues/12"
# What `onspec` hands the panel to file: the issue, never a command.
OUT = {"title": "Hardware: 1 part", "body": "### Parts\n\nx; $(touch pwned)", "labels": [], "via": "@VIA@",
       "relay": "submit", "payload": {"title": "Hardware: 1 part", "fields": {"parts": "x"}, "release": "r"},
       "form_url": "https://github.com/gigeconomystudio/OnSpec/issues/new?template=hardware.yml&title=x"}
# A stand-in for `onspec submit`: logs its arguments and stdin; a preview carries token T1.
# With STALE set, the first Send answers that the preview changed.
SHARE = r"""printf 'ARGS %s\n' "$*" >> "@LOG@"
case " $* " in
  *" --json "*) echo '{"title": "Hardware: 1 part", "fields": {"parts": "x"}, "token": "T1"}' ;;
  *" --final "*)
    IFS= read -r note; printf 'STDIN %s\n' "$note" >> "@LOG@"
    if [ -n "@STALE@" ] && [ ! -e "@LOG@.once" ]; then touch "@LOG@.once"; echo '{"stale": true}'
    else echo '{"outgoing": @OUT@}'; fi ;;
  *" --sent "*) echo '{"ok": true}' ;;
esac
""".replace("@OUT@", json.dumps(OUT))
SHARE_UPDATE = r"""printf 'ARGS %s\n' "$*" >> "@LOG@"
case " $* " in
  *" suggest --preview "*) echo '{"id": "0123456789ab", "title": "Update source: Arturia KeyStep", "body": "b", "outgoing": @OUT@}' ;;
esac
""".replace("@OUT@", json.dumps(dict(OUT, title="Update source: Arturia KeyStep", body="b", labels=["update-source"],
                                    relay="suggest")))
# Stand-ins for gh, curl and xdg-open: they log what they were given (stdin to a file of its own).
GH = r"""printf 'GH %s\n' "$*" >> "@LOG@"; cat > "@LOG@.gh"; @WAIT@
printf 'GH done\n' >> "@LOG@"; [ "@CODE@" = 0 ] && echo "@ISSUE@"; exit @CODE@
"""
CURL = r"""printf 'CURL %s\n' "$*" >> "@LOG@"; cat > "@LOG@.curl"; echo '@ANSWER@'
"""
OPENER = r"""printf 'OPEN %s\n' "$*" >> "@LOG@"
"""
GOOD = '{"results": [{"id": "a.x", "category": "a", "status": "warn"}], "summary": {"warn": 1, "fail": 0}}'
SHELL = """
import QtQuick
import Quickshell
ShellRoot {
  id: root
  property var engine
  property var programs: @PROGRAMS@
  property int at: -1
  property var seen: []
  Component.onCompleted: {
    var c = Qt.createComponent(@ENGINE@)
    engine = c.createObject(root, { timeoutMs: 1500 })
    next()
  }
  function next() {
    at += 1
    if (at >= programs.length) { console.log("SEEN " + JSON.stringify(seen)); Qt.quit(); return }
    engine.program = programs[at].program
    if (programs[at].terminal) engine.terminal = programs[at].terminal
    for (var key of ["gh", "curl", "opener"]) if (programs[at][key]) engine[key] = programs[at][key]
    for (var name in (programs[at].set || {})) engine[name] = programs[at].set[name]
    if (programs[at].alsoCheck) engine.check()      // a check, so automatic sharing, alongside the step
    if (programs[at].installUpdates !== undefined) engine.installUpdates(programs[at].installUpdates)
    else if (programs[at].confirm) engine.confirm(programs[at].confirm, programs[at].undo === true)
    else if (programs[at].share !== undefined) engine.sharePreview()
    else if (programs[at].shareUpdate !== undefined) engine.shareUpdate(programs[at].shareUpdate)
    else if (programs[at].discard !== undefined) engine.discardPlan(programs[at].discard)
    else if (programs[at].autoShare !== undefined) engine.setAutoShare(programs[at].autoShare)
    else engine.check()
    settle.restart()
  }
  Timer {
    id: settle
    interval: 150
    onTriggered: {
      var step = programs[at]
      // Send pressed as soon as the preview shows, whatever else is running
      if (step.eager && engine.shareState === "ready" && !step.asked) {
        step.asked = true
        engine.shareSend(step.share || "")
        restart()
        return
      }
      if (engine.busy || engine.sharing || engine.shareState === "loading" || engine.shareState === "sending") {
        restart(); return
      }
      if ((step.share !== undefined || step.shareUpdate) && engine.shareState === "ready" && !step.asked) {
        step.asked = true
        engine.shareSend(step.share || "")
        restart()
        return
      }
      var entry = { error: engine.error, warn: engine.report ? engine.report.summary.warn : null }
      if (step.share !== undefined || step.shareUpdate !== undefined) { entry.share = engine.shareState; entry.url = engine.shareUrl }
      if (step.auto) entry.auto = { sent: engine.autoShared.sent, url: engine.autoShared.url }
      seen.push(entry)
      root.next()
    }
  }
}
"""


@unittest.skipUnless(QUICKSHELL, "quickshell is not installed")
class PanelEngineTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name

    def program(self, name, body):
        path = os.path.join(self.tmp, name)
        with open(path, "w") as f:
            f.write("#!/bin/bash\n" + body)
        os.chmod(path, 0o755)
        return path

    def play(self, *steps):
        work = os.path.join(self.tmp, "config")
        os.makedirs(work, exist_ok=True)
        with open(os.path.join(work, "shell.qml"), "w") as f:
            f.write(SHELL.replace("@PROGRAMS@", json.dumps(steps))
                    .replace("@ENGINE@", json.dumps("file://" + os.path.join(REPO, "qml", "Engine.qml"))))
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QT_QPA_PLATFORMTHEME="",
                   XDG_STATE_HOME=os.path.join(self.tmp, "state"),
                   # The engine runs `onspec link` on load: keep it away from the real ~/.local/bin, or
                   # running the tests from another checkout re-points the user's onspec at that copy.
                   HOME=os.path.join(self.tmp, "home"))
        done = subprocess.run(["timeout", "30", QUICKSHELL, "-p", work, "--no-color"],
                              capture_output=True, text=True, env=env)
        log = done.stdout + done.stderr
        lines = [x.split("SEEN ", 1)[1] for x in log.splitlines() if "SEEN " in x]
        self.assertTrue(lines, log)
        return json.loads(lines[0])

    def test_failures_clear_the_old_answer_and_recover(self):
        good = self.program("it's good", f"echo '{GOOD}'")
        got = self.play({"program": good},
                        {"program": self.program("fails", f"echo '{GOOD}'; exit 2")},
                        {"program": good},
                        {"program": self.program("garbage", "echo hello")},
                        {"program": self.program("hangs", "exec sleep 20")},
                        {"program": os.path.join(self.tmp, "missing")},
                        {"program": self.program("stubborn", "trap '' TERM; while :; do sleep 0.1; done")},
                        {"program": good})
        ok, failed = {"error": "", "warn": 1}, {"error": "failed", "warn": None}
        self.assertEqual(got, [ok, failed, ok, failed, {"error": "timeout", "warn": None}, failed,
                               {"error": "timeout", "warn": None}, ok])

    def checks_logged(self, **settings):
        log = os.path.join(self.tmp, "log")
        good = self.program("good", f"printf '%s\\n' \"$1\" >> '{log}'; echo '{GOOD}'")
        self.play({"program": good, "set": settings}, {"program": good, "set": {"checkTickMs": 3600000}})
        with open(log) as f:
            return [line for line in f.read().splitlines() if line == "check"]

    def test_weekly_tick_checks_again(self):
        # a tick that finds the last check older than checkEvery checks again, with no one opening the panel
        self.assertGreater(len(self.checks_logged(checkTickMs=40, checkEvery=0)), 2)

    def test_weekly_tick_leaves_a_recent_check_alone(self):
        self.assertEqual(len(self.checks_logged(checkTickMs=40, checkEvery=3600)), 2)

    def test_weekly_defaults(self):
        with open(os.path.join(REPO, "qml", "Engine.qml")) as f:
            text = f.read()
        self.assertTrue("property int checkEvery: 7 * 24 * 3600" in text, "a week")
        self.assertTrue("property int checkTickMs: 3600 * 1000" in text, "an hour")

    def test_confirm_passes_the_id_whole_and_checks_again(self):
        log = os.path.join(self.tmp, "log")
        good = self.program("good", f"line=$(printf '%s|' \"$@\"); printf '%s\\n' \"$line\" >> '{log}'; echo '{GOOD}'")
        broken = self.program("broken", "exit 1")
        got = self.play({"program": good, "confirm": "a.b:$(touch x); c"},
                        {"program": good, "confirm": "a.b", "undo": True},
                        {"program": broken, "confirm": "a.b"},
                        {"program": good},
                        {"program": os.path.join(self.tmp, "missing"), "confirm": "a.b"})
        self.assertEqual(got[2:], [{"error": "confirm", "warn": 1}, {"error": "", "warn": 1},
                                   {"error": "confirm", "warn": 1}])
        # one write per line: the update check on load runs at the same time and logs too
        with open(log) as f:
            self.assertEqual([line for line in f.read().splitlines() if not line.startswith("update|")],
                             ["confirm|--|a.b:$(touch x); c|", "check|--json|--record|",
                              "confirm|--undo|--|a.b|", "check|--json|--record|", "check|--json|--record|"])

    def test_the_update_check_on_load_also_notifies_a_new_release(self):
        log = os.path.join(self.tmp, "log")
        good = self.program("good", f"line=$(printf '%s|' \"$@\"); printf '%s\\n' \"$line\" >> '{log}'; echo '{GOOD}'")
        self.play({"program": good}, {"program": good})
        with open(log) as f:
            self.assertIn("update|--check|--notify|", f.read().splitlines())

    def checks_after_update(self, newer):
        log = os.path.join(self.tmp, "log")
        update = json.dumps({"available": True, "behind": 1, "changes": [], "error": "", "newer_versions": newer})
        prog = self.program("prog", f"""printf '%s\\n' "$1" >> '{log}'
if [ "$1" = update ]; then echo '{update}'; else sleep 0.5; echo '{GOOD}'; fi""")
        self.play({"program": prog})
        with open(log) as f:
            return [line for line in f.read().splitlines() if line == "check"]

    def test_newer_firmware_versions_from_the_update_check_are_checked_at_once(self):
        """Even when they arrive while a check runs: that check read the old ones."""
        self.assertEqual(len(self.checks_after_update(True)), 2)
        os.remove(os.path.join(self.tmp, "log"))
        self.assertEqual(len(self.checks_after_update(False)), 1)

    def test_update_all_runs_only_omarchys_own_updates(self):
        import time
        log = os.path.join(self.tmp, "log")
        logger = f"line=$(printf '%s|' \"$@\"); printf '%s\\n' \"$line\" >> '{log}'; echo '{GOOD}'"
        good = self.program("good it's", logger)       # a quote in the path must stay one word
        terminal = self.program("terminal", logger.replace("line=", "line=terminal:"))
        self.play(*({"program": good, "terminal": terminal, "installUpdates": command} for command in (
            "omarchy-update; omarchy-update-firmware", "onspec load-firmware; omarchy-update", "",
            "rm -rf ~; omarchy-update", "onspec load-firmware && id")))
        for _ in range(50):
            if os.path.exists(log) and open(log).read().count("terminal:") >= 2:
                break
            time.sleep(0.1)
        time.sleep(0.3)
        with open(log) as f:
            got = [line for line in f.read().splitlines() if line.startswith(("terminal:", "fix|"))]
        quoted = "'" + good.replace("'", "'\\''") + "'"
        self.assertEqual(sorted(got), sorted(["terminal:omarchy-update; omarchy-update-firmware|",
                                              f"terminal:{quoted} load-firmware; omarchy-update|"]))

    def test_plan_buttons_only_reach_onspec_with_a_valid_id(self):
        import time
        log = os.path.join(self.tmp, "log")
        logger = f"line=$(printf '%s|' \"$@\"); printf '%s\\n' \"$line\" >> '{log}'; echo '{GOOD}'"
        good = self.program("good it's", logger)
        terminal = self.program("terminal", logger.replace("line=", "line=terminal:"))
        steps = [{"program": good, "terminal": terminal, "discard": "0123456789ab"},
                 {"program": good, "terminal": terminal, "shareUpdate": "0123456789ab"}]
        for bad in ("../../x1234567", "0123456789ab; rm -rf ~", "0123456789AB", "", "0123456789abc"):
            steps += [{"program": good, "terminal": terminal, key: bad} for key in ("discard", "shareUpdate")]
        self.play(*steps)
        for _ in range(50):
            if os.path.exists(log) and open(log).read().count("suggest") >= 2:
                break
            time.sleep(0.1)
        time.sleep(0.3)
        with open(log) as f:
            lines = f.read().splitlines()
        self.assertEqual(sorted(line for line in lines if "suggest" in line),
                         ["suggest|--discard|0123456789ab|", "suggest|--preview|0123456789ab|--json|"])
        self.assertEqual([line for line in lines if line.startswith("terminal:")], [])

    def senders(self, log, gh=0, relay='{"sent": true, "url": "@ISSUE@"}', wait=":"):
        return {"gh": self.program("gh", GH.replace("@LOG@", log).replace("@CODE@", str(gh)).replace("@ISSUE@", ISSUE)
                                   .replace("@WAIT@", wait)),
                "curl": self.program("curl", CURL.replace("@LOG@", log).replace("@ANSWER@", relay.replace("@ISSUE@", ISSUE))),
                "opener": self.program("opener", OPENER.replace("@LOG@", log))}

    def lines(self, log, done=False):
        with open(log) as f:          # the panel's own update check runs too: keep what sharing did
            return [line for line in f.read().splitlines() if not line.startswith("ARGS update")
                    and (done or line != "GH done")]

    def test_share_how_files_the_shown_report_from_the_panel_and_forgets_the_draft(self):
        log = os.path.join(self.tmp, "update.log")
        program = self.program("update", SHARE_UPDATE.replace("@LOG@", log).replace("@VIA@", "gh"))
        got = self.play(dict(self.senders(log), program=program, shareUpdate="0123456789ab"))
        self.assertEqual((got[0]["share"], got[0]["url"]), ("sent", ISSUE))
        self.wait_for(log, "--discard")
        self.assertEqual(self.lines(log), [
            "ARGS suggest --preview 0123456789ab --json",
            "GH issue create --repo gigeconomystudio/OnSpec --title=Update source: Arturia KeyStep "
            "--label=update-source --body-file -",
            "ARGS suggest --discard 0123456789ab"])
        with open(log + ".gh") as f:
            self.assertEqual(f.read(), "b")

    def wait_for(self, log, text):
        import time
        for _ in range(50):
            if text in open(log).read():
                return
            time.sleep(0.1)

    def share(self, stale="", via="gh", **senders):
        log = os.path.join(self.tmp, "share.log")
        for old in (log, log + ".once", log + ".gh", log + ".curl"):
            if os.path.exists(old):
                os.unlink(old)
        program = self.program("share", SHARE.replace("@LOG@", log).replace("@STALE@", stale).replace("@VIA@", via))
        got = self.play(dict(self.senders(log, **senders), program=program,
                             share="fan's loud;\n$(touch pwned) \"quoted\""))
        self.wait_for(log, "--sent") if got[0]["share"] == "sent" else None
        return got, self.lines(log)

    def test_send_files_from_the_panel_with_the_note_only_on_stdin(self):
        got, log = self.share()
        self.assertEqual((got[0]["share"], got[0]["url"]), ("sent", ISSUE))
        self.assertEqual([line for line in log if not line.startswith("STDIN")], [
            "ARGS submit --json", "ARGS submit --final --token T1 --note-stdin",
            "GH issue create --repo gigeconomystudio/OnSpec --title=Hardware: 1 part --body-file -",
            "ARGS submit --sent --token T1"])
        self.assertEqual(json.loads(log[2].split("STDIN ", 1)[1]), "fan's loud;\n$(touch pwned) \"quoted\"")
        with open(os.path.join(self.tmp, "share.log.gh")) as f:
            self.assertEqual(f.read(), OUT["body"])
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "pwned")))

    def test_without_gh_the_panel_posts_to_the_relay_bounded(self):
        got, log = self.share(gh=1)
        self.assertEqual((got[0]["share"], got[0]["url"]), ("sent", ISSUE))
        curl = next(line for line in log if line.startswith("CURL"))
        self.assertTrue(curl.startswith("CURL -q "), curl)        # a ~/.curlrc can't change the answer
        for part in ("--proto =https", "--max-time 30", "--max-filesize 65536", "--data-binary @-",
                     "https://onspec-submit.gigeconomystudio.workers.dev/submit"):
            self.assertIn(part, curl)
        with open(os.path.join(self.tmp, "share.log.curl")) as f:
            self.assertEqual(json.load(f), OUT["payload"])
        got, log = self.share(via="relay")
        self.assertEqual([line[:4] for line in log if line[:4] in ("GH i", "CURL")], ["CURL"])

    def test_a_gh_that_cannot_start_falls_back_to_the_relay(self):
        log = os.path.join(self.tmp, "share.log")
        program = self.program("share", SHARE.replace("@LOG@", log).replace("@STALE@", "").replace("@VIA@", "gh"))
        got = self.play(dict(self.senders(log), gh=os.path.join(self.tmp, "missing-gh"), program=program, share=""))
        self.assertEqual((got[0]["share"], got[0]["url"]), ("sent", ISSUE))
        self.assertTrue([line for line in self.lines(log) if line.startswith("CURL")])

    def test_when_neither_works_the_filled_in_form_opens(self):
        got, log = self.share(gh=1, relay='{"sent": false}')
        self.assertEqual((got[0]["share"], got[0]["url"]), ("opened", OUT["form_url"]))
        self.assertIn("OPEN " + OUT["form_url"], log)
        import time
        time.sleep(0.5)                                         # --sent would be a detached process
        self.assertNotIn("ARGS submit --sent --token T1", self.lines(os.path.join(self.tmp, "share.log")))

    def test_a_changed_preview_is_shown_again_instead_of_sent(self):
        got, log = self.share(stale="yes")
        self.assertEqual(got[0]["share"], "ready")             # a fresh preview, waiting for Send
        self.assertEqual([line for line in log if line.startswith(("ARGS", "GH", "CURL"))],
                         ["ARGS submit --json", "ARGS submit --final --token T1 --note-stdin", "ARGS submit --json"])

    def test_only_the_panel_turns_automatic_sharing_on(self):
        import time
        log = os.path.join(self.tmp, "switch.log")
        program = self.program("switch", f"printf 'ARGS %s\\n' \"$*\" >> '{log}'; echo '{GOOD}'")
        consent = os.path.join(self.tmp, "state", "onspec", "auto-share-consent")
        self.play({"program": program, "autoShare": True})
        for _ in range(20):
            if os.path.exists(consent):
                break
            time.sleep(0.1)
        self.assertTrue(os.path.isfile(consent))
        self.assertEqual(os.stat(consent).st_mode & 0o777, 0o600)
        self.assertFalse([line for line in self.lines(log) if "--auto-share" in line])
        self.play({"program": program, "autoShare": False})
        self.wait_for(log, "--auto-share")
        self.assertIn("ARGS submit --auto-share off", self.lines(log))

    def test_automatic_sharing_files_from_the_panel_without_opening_anything(self):
        log = os.path.join(self.tmp, "auto.log")
        ready = json.dumps({"send": True, "new": 1, "token": "TA", "outgoing": dict(OUT, via="gh")})
        program = self.program("auto", f"""printf 'ARGS %s\\n' "$*" >> "{log}"
case " $* " in
  *" check "*) echo '{json.dumps(dict(json.loads(GOOD), unknown_parts=1))}' ;;
  *" --auto "*) echo '{ready}' ;;
  *" --sent "*) echo '{{"ok": true}}' ;;
esac
""")
        got = self.play(dict(self.senders(log), program=program, auto=True))
        self.assertEqual(got[0]["auto"], {"sent": True, "url": ISSUE})
        self.wait_for(log, "--sent")
        self.assertIn("ARGS submit --sent --token TA", self.lines(log))
        os.unlink(log)
        got = self.play(dict(self.senders(log, gh=1, relay='{"sent": false}'), program=program, auto=True))
        self.assertEqual(got[0]["auto"], {"sent": False, "url": ""})
        import time
        time.sleep(0.5)                                         # --sent and xdg-open would be detached
        self.assertFalse([line for line in self.lines(log) if line.startswith("OPEN") or "--sent" in line])

    def test_a_share_page_onspec_cannot_start_fails_instead_of_hanging(self):
        got = self.play({"program": os.path.join(self.tmp, "missing"), "share": ""})
        self.assertEqual(got[0]["share"], "failed")

    def test_a_send_onspec_cannot_start_fails_instead_of_hanging(self):
        log = os.path.join(self.tmp, "share.log")
        # the preview shows, then this onspec can no longer start: Send's --final can't run
        once = SHARE.replace("@LOG@", log).replace("@STALE@", "").replace("@VIA@", "gh").replace(
            "*\" --json \"*) echo", "*\" --json \"*) chmod -x \"$0\"; echo")
        self.assertIn('chmod -x "$0"', once)
        got = self.play(dict(self.senders(log), program=self.program("share", once), share=""))
        self.assertEqual(got[0]["share"], "failed")
        self.assertFalse([line for line in self.lines(log) if line.startswith("GH")])

    def test_send_during_automatic_sharing_waits_for_it_then_goes(self):
        log = os.path.join(self.tmp, "both.log")
        ready = json.dumps({"send": True, "new": 1, "token": "TA", "outgoing": dict(OUT, via="gh")})
        program = self.program("both", f"""printf 'ARGS %s\\n' "$*" >> "{log}"
case " $* " in
  *" check "*) echo '{json.dumps(dict(json.loads(GOOD), unknown_parts=1))}' ;;
  *" --auto "*) echo '{ready}' ;;
  *" --json "*) sleep 0.5; echo '{{"title": "Hardware: 1 part", "fields": {{"parts": "x"}}, "token": "T1"}}' ;;
  *" --final "*) IFS= read -r note; echo '{{"outgoing": {json.dumps(dict(OUT, via="gh"))}}}' ;;
  *" --sent "*) echo '{{"ok": true}}' ;;
esac
""")
        got = self.play(dict(self.senders(log, wait="sleep 1.5"), program=program, share="", eager=True,
                             alsoCheck=True, auto=True))
        self.assertEqual(got[0]["share"], "sent")
        lines = self.lines(log, done=True)
        self.assertLess(lines.index("GH done"), lines.index("ARGS submit --final --token T1 --note-stdin"), lines)

    def test_a_gh_that_hangs_is_stopped_and_the_relay_files_it(self):
        log = os.path.join(self.tmp, "share.log")
        program = self.program("share", SHARE.replace("@LOG@", log).replace("@STALE@", "").replace("@VIA@", "gh"))
        got = self.play(dict(self.senders(log, wait="exec sleep 20"), program=program, share="",
                             set={"ghTimeoutMs": 500}))
        self.assertEqual((got[0]["share"], got[0]["url"]), ("sent", ISSUE))
        self.assertTrue([line for line in self.lines(log) if line.startswith("CURL")])

    def test_share_how_that_opens_the_form_keeps_the_draft(self):
        import time
        log = os.path.join(self.tmp, "update.log")
        program = self.program("update", SHARE_UPDATE.replace("@LOG@", log).replace("@VIA@", "gh"))
        got = self.play(dict(self.senders(log, gh=1, relay='{"sent": false}'), program=program,
                             shareUpdate="0123456789ab"))
        self.assertEqual(got[0]["share"], "opened")
        time.sleep(0.5)                                         # --discard would be a detached process
        self.assertFalse([line for line in self.lines(log) if "--discard" in line])
