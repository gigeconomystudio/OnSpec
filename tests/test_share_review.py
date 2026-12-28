# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sharing, as Omarchy's marketplace review asked: Send files exactly the preview the person
saw; the note never travels in a program's arguments; automatic sharing sends the full
configuration and says so. OnSpec only prepares what is sent: the panel publishes it (tests/test_panel_engine.py)."""
import io
import json
import os
import subprocess
import tempfile
import unittest
import urllib.parse
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from onspec.profiles import ProfileSet
from onspec.submit import build_submission
from tests import REPO as ROOT
from tests.test_submit import KNOWN_BOARD, machine

FIXTURE = os.path.join(ROOT, "tests", "fixtures", "rog-strix-b550-i")
ONSPEC = os.path.join(ROOT, "bin", "onspec")
RESULTS = [{"id": "memory.speed", "status": "pass", "measured": "3600 MT/s"}]


class StateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = tmp.name
        for patch in (mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp.name}),
                      mock.patch("onspec.submit.RELAY_URL", "")):
            patch.start()
            self.addCleanup(patch.stop)


def sub(**kw):
    return build_submission(machine(), ProfileSet([KNOWN_BOARD]), RESULTS, "0.1.0", **kw)


class ReviewedPayloadTests(StateTest):
    def test_send_files_exactly_the_preview_the_person_saw(self):
        from onspec.submit import load_preview, preview
        shown = sub()
        back = load_preview(preview(shown, has_gh=lambda: False)["token"])
        self.assertEqual((back.title, back.fields, back.body, back.ids, back.unknown),
                         (shown.title, shown.fields, shown.body, shown.ids, shown.unknown))

    def test_the_share_page_shows_every_part_of_what_send_files(self):
        from onspec.submit import finalize, preview
        shown = preview(sub(), has_gh=lambda: True)
        filed = finalize(shown["token"], "a note", has_gh=lambda: True)
        on_page = {"title": shown["title"], "parts": shown["fields"]["parts"], "notes": "a note",
                   **{s["heading"]: s["text"] for s in shown["sections"]}}
        self.assertEqual(filed["title"], on_page["title"])
        from onspec.submit import HEADINGS
        for key, text in filed["payload"]["fields"].items():
            self.assertEqual(text, on_page[key if key in ("parts", "notes") else HEADINGS[key]], key)
        self.assertEqual([s["heading"] for s in shown["sections"]],
                         ["Draft profiles for parts without one", "Check results", "OnSpec version"])

    def test_a_changed_missing_or_wrong_preview_is_refused(self):
        from onspec.state import state_dir
        from onspec.submit import load_preview, preview
        token = preview(sub(), has_gh=lambda: False)["token"]
        self.assertIsNone(load_preview("0" * 64))
        self.assertIsNone(load_preview(""))
        self.assertIsNone(load_preview("é" * 64))
        path = state_dir() / "share-preview.json"
        path.write_text(path.read_text().replace("RTX 3090", "RTX 4090"))
        self.assertIsNone(load_preview(token))
        path.unlink()
        self.assertIsNone(load_preview(token))

    def test_the_saved_preview_is_readable_only_by_its_owner(self):
        from onspec.state import state_dir
        from onspec.submit import preview
        path = state_dir() / "share-preview.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("{}")
        os.chmod(path, 0o644)
        preview(sub(), has_gh=lambda: False)
        self.assertEqual(os.stat(path).st_mode & 0o777, 0o600)

    def test_the_note_is_cleaned_and_capped(self):
        from onspec.submit import NOTE_LIMIT, with_note
        got = with_note(sub(), "  the fan on secrethost is loud " + "x" * 5000, secrets={"secrethost"})
        self.assertNotIn("secrethost", got.fields["notes"] + got.body)
        self.assertLessEqual(len(got.fields["notes"]), NOTE_LIMIT)
        self.assertIn("the fan on", got.body)

    def test_an_empty_note_changes_nothing(self):
        from onspec.submit import with_note
        shown = sub()
        self.assertEqual(with_note(shown, "  \n ").body, shown.body)

    def test_the_note_is_one_json_line_on_stdin(self):
        from onspec.submit import read_note
        self.assertEqual(read_note(io.StringIO('"two\\nlines"\n')), "two\nlines")
        for bad in ("not json\n", "", "123\n", '{"a": 1}\n'):
            self.assertEqual(read_note(io.StringIO(bad)), "", bad)

    def run_onspec(self, *args, stdin=""):
        env = dict(os.environ, XDG_STATE_HOME=self.state)
        done = subprocess.run([ONSPEC, "submit", "--fixture", FIXTURE, *args], input=stdin,
                              capture_output=True, text=True, env=env, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_final_takes_the_previews_token_and_the_note_from_stdin(self):
        shown = self.run_onspec("--json")
        got = self.run_onspec("--final", "--token", shown["token"], "--note-stdin", stdin='"looks fine"\n')["outgoing"]
        self.assertEqual(got["title"], shown["title"])
        self.assertIn("looks fine", got["body"])
        self.assertEqual(got["via"], "form")                # a saved snapshot is never filed by gh or the relay
        query = urllib.parse.parse_qs(urllib.parse.urlparse(got["form_url"]).query)
        self.assertEqual((query["title"], query["notes"]), ([shown["title"]], ["looks fine"]))

    def test_a_stale_preview_asks_for_a_new_one(self):
        self.run_onspec("--json")
        self.assertEqual(self.run_onspec("--final", "--token", "f" * 64, "--note-stdin", stdin='""\n'), {"stale": True})
        self.assertEqual(self.run_onspec("--sent", "--token", "f" * 64), {"ok": False})

    def test_sent_marks_the_previews_parts_shared(self):
        shown = self.run_onspec("--json")
        self.assertEqual(self.run_onspec("--sent", "--token", shown["token"]), {"ok": True})
        self.assertEqual(self.run_onspec("--json")["unknown"], 0)


class AutomaticSharingTests(StateTest):
    def test_the_panels_automatic_sharing_sends_the_full_configuration(self):
        from onspec import cli
        seen = []
        with mock.patch("onspec.submit.auto_outgoing", lambda s, **kw: seen.append(s) or {"send": False}), \
                mock.patch("sys.stdout", io.StringIO()):
            cli.main(["submit", "--fixture", FIXTURE, "--auto"])
        with mock.patch("sys.stdout", io.StringIO()) as out:
            cli.main(["submit", "--fixture", FIXTURE, "--json"])
        shown = json.loads(out.getvalue())
        self.assertEqual((seen[0].title, seen[0].fields), (shown["title"], shown["fields"]))   # what Share shows
        self.assertIn("matches", seen[0].fields["parts"])              # parts with a profile go too
        self.assertIn("memory.speed", seen[0].fields["results"])       # and the check results


class RelayAddressTests(unittest.TestCase):
    """The engine names the relay and its endpoints; the panel, which sends, keeps its own copy of
    the address, and the relay answers only its own paths. All three have to agree."""
    def read(self, *path):
        with open(os.path.join(ROOT, *path)) as f:
            return f.read()

    def test_the_panel_sends_to_the_relay_the_engine_names(self):
        import re
        from onspec import submit
        base = re.search(r'relayBase: "([^"]+)"', self.read("qml", "Publisher.qml")).group(1)
        self.assertEqual(base + "submit", submit.RELAY_URL)

    def test_every_endpoint_the_engine_uses_is_one_the_panel_and_the_relay_accept(self):
        import re
        from onspec import submit, suggest
        used = {submit.outgoing(sub(), has_gh=lambda: False, relay=True)["relay"],
                re.search(r'"relay": "([a-z]+)"', self.read("engine", "onspec", "suggest.py")).group(1)}
        panel = set(json.loads(re.search(r"var RELAYS = (\[[^\]]*\])", self.read("qml", "Model.js")).group(1)))
        relay = set(re.findall(r'"/([a-z]+)": "', self.read("relay", "src", "worker.js")))
        self.assertEqual(used, panel)
        self.assertEqual(used, relay)


class NothingLeavesTests(StateTest):
    """Every `onspec submit` and `onspec suggest` path, run as an agent could: none starts gh to file,
    curl, a browser, or opens a connection. Only the panel publishes (qml/Publisher.qml)."""
    maxDiff = None
    # the version's commit; is gh signed in; is a package installed (the live check, for `suggest --list`)
    ALLOWED = (["git", "-C"], ["gh", "auth", "status"], ["pacman", "-Q", "--"])

    def test_no_submit_or_suggest_command_reaches_github_the_relay_or_a_browser(self):
        import socket
        import webbrowser
        from onspec import cli
        from tests.test_submit import consent
        started, real_popen = [], subprocess.Popen

        def popen(argv, *a, **k):
            started.append([str(x) for x in (argv if isinstance(argv, (list, tuple)) else [argv])])
            return real_popen(argv, *a, **k)

        def refuse(*a, **k):
            started.append(["<connection or browser>", *map(str, a)])
            raise OSError("refused by the test")

        consent()
        for patch in (mock.patch("subprocess.Popen", popen), mock.patch("os.execvp", refuse),
                      mock.patch.object(socket.socket, "connect", refuse), mock.patch.object(socket, "getaddrinfo", refuse),
                      mock.patch.object(webbrowser, "open", refuse)):
            patch.start()
            self.addCleanup(patch.stop)

        def run(*argv, stdin=""):
            out = io.StringIO()
            with mock.patch("sys.stdin", io.StringIO(stdin)), redirect_stdout(out), redirect_stderr(io.StringIO()):
                try:
                    cli.main(list(argv))
                except SystemExit:
                    pass
            return out.getvalue()

        token = json.loads(run("submit", "--fixture", FIXTURE, "--json"))["token"]
        for argv, stdin in ((("submit", "--fixture", FIXTURE), ""),
                            (("submit", "--fixture", FIXTURE, "--auto"), ""),
                            (("submit", "--fixture", FIXTURE, "--final", "--token", token, "--note-stdin"), '"hi"\n'),
                            (("submit", "--fixture", FIXTURE, "--sent", "--token", token), ""),
                            (("submit", "--auto-share", "off"), ""),
                            (("suggest", "--list"), ""),
                            (("suggest", "--preview", "0123456789ab", "--json"), ""),
                            (("suggest", "--discard", "0123456789ab"), "")):
            run(*argv, stdin=stdin)
        import inspect
        from onspec.probe import COMMANDS                  # the hardware probe's fixed, read-only commands
        probe = {build(*["x"] * len(inspect.signature(build).parameters))[0] for build in COMMANDS.values()}
        self.assertEqual([argv for argv in started if argv[0] not in probe
                          and not any(argv[:len(a)] == a for a in self.ALLOWED)], [])
