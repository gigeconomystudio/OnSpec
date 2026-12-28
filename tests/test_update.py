# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The panel's Update button: whether GitHub has a newer OnSpec, and how it updates."""
import unittest

from onspec.update import PLUGIN_ID, update_command, update_status


def git(answers):
    """A fake git: answers by the first words after `git -C DIR`."""
    calls = []

    def run(argv):
        calls.append(argv)
        key = " ".join(argv[3:5])
        for prefix, (code, out) in answers.items():
            if key.startswith(prefix):
                return code, out
        return 0, ""
    run.calls = calls
    return run


class StatusTests(unittest.TestCase):
    def test_up_to_date(self):
        run = git({"rev-parse HEAD": (0, "aaa\n"), "rev-parse FETCH_HEAD": (0, "aaa\n")})
        self.assertEqual(update_status("/p", run=run, is_git=lambda d: True),
                         {"available": False, "behind": 0, "changes": [], "error": ""})
        self.assertEqual(run.calls[0][3:], ["fetch", "--quiet", "origin", "HEAD"])

    def test_newer_on_github(self):
        run = git({"rev-parse HEAD": (0, "aaa\n"), "rev-parse FETCH_HEAD": (0, "bbb\n"),
                   "rev-list --count": (0, "3\n"), "log --format=%s": (0, "Share page\nREADME\nRoadmap\n")})
        self.assertEqual(update_status("/p", run=run, is_git=lambda d: True),
                         {"available": True, "behind": 3, "changes": ["Share page", "README", "Roadmap"],
                          "error": "", "version": ""})

    def test_local_commits_ahead_are_not_an_update(self):
        run = git({"rev-parse HEAD": (0, "aaa\n"), "rev-parse FETCH_HEAD": (0, "bbb\n"),
                   "rev-list --count": (0, "0\n")})
        self.assertFalse(update_status("/p", run=run, is_git=lambda d: True)["available"])

    def test_offline(self):
        run = git({"fetch --quiet": (128, "")})
        self.assertEqual(update_status("/p", run=run, is_git=lambda d: True),
                         {"available": False, "behind": 0, "changes": [], "error": "offline"})

    def test_not_installed_from_git(self):
        got = update_status("/p", run=git({}), is_git=lambda d: False)
        self.assertEqual((got["available"], got["error"]), (False, "not-git"))


class CommandTests(unittest.TestCase):
    def test_update_uses_omarchys_plugin_update(self):
        self.assertEqual(update_command(), ["omarchy-plugin-update", PLUGIN_ID, "--yes"])
        self.assertEqual(PLUGIN_ID, "gigeconomystudio.onspec")


NEWER = {"rev-parse HEAD": (0, "aaa\n"), "rev-parse FETCH_HEAD": (0, "bbb\n"), "rev-list --count": (0, "4\n"),
         "log --format=%s": (0, "OnSpec 0.4.0\n"), "show FETCH_HEAD:manifest.json": (0, '{"version": "0.4.0"}')}


class Sender:
    def __init__(self, ok=True):
        self.sent, self.ok = [], ok

    def __call__(self, headline, text):
        self.sent.append((headline, text))
        return self.ok


class ReleaseNoticeTests(unittest.TestCase):
    """A newer OnSpec on GitHub: one desktop notification per version, for people who don't open the panel."""
    def setUp(self):
        import os, shutil, tempfile
        tmp = tempfile.mkdtemp(prefix="onspec-release-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.path = os.path.join(tmp, "onspec", "release-announced.json")

    def status(self, answers=NEWER):
        return update_status("/p", run=git(answers), is_git=lambda d: True)

    def test_the_status_names_the_version_on_github(self):
        self.assertEqual(self.status()["version"], "0.4.0")
        self.assertEqual(self.status({**NEWER, "show FETCH_HEAD:manifest.json": (128, "")})["version"], "")

    def test_a_new_release_is_announced_once(self):
        from onspec.update import announce_release
        send = Sender()
        self.assertEqual(announce_release(self.status(), "0.3.0", send, self.path), "0.4.0")
        self.assertEqual(send.sent, [("OnSpec 0.4.0 is available", "Open OnSpec and press Update.")])
        self.assertIsNone(announce_release(self.status(), "0.3.0", send, self.path))
        self.assertEqual(len(send.sent), 1)

    def test_two_bars_at_once_send_one_notice(self):
        # Every monitor's bar runs its own check at login: two at once must not both notify.
        import threading, time
        from onspec.update import announce_release
        sent = []
        def slow(headline, text):
            sent.append(headline)
            time.sleep(0.3)
            return True
        status = self.status()
        runs = [threading.Thread(target=announce_release, args=(status, "0.3.0", slow, self.path)) for _ in range(2)]
        for t in runs:
            t.start()
        for t in runs:
            t.join()
        self.assertEqual(sent, ["OnSpec 0.4.0 is available"])

    def test_unreleased_commits_are_not_news(self):
        from onspec.update import announce_release
        send = Sender()
        same = self.status({**NEWER, "show FETCH_HEAD:manifest.json": (0, '{"version": "0.3.0"}')})
        self.assertIsNone(announce_release(same, "0.3.0", send, self.path))
        self.assertEqual(send.sent, [])

    def test_nothing_on_github_sends_nothing(self):
        from onspec.update import announce_release
        send = Sender()
        offline = update_status("/p", run=git({"fetch --quiet": (128, "")}), is_git=lambda d: True)
        self.assertIsNone(announce_release(offline, "0.3.0", send, self.path))
        self.assertEqual(send.sent, [])

    def test_a_notification_that_didnt_go_is_tried_again(self):
        from onspec.update import announce_release
        announce_release(self.status(), "0.3.0", Sender(ok=False), self.path)
        send = Sender()
        announce_release(self.status(), "0.3.0", send, self.path)
        self.assertEqual(len(send.sent), 1)

    def test_a_damaged_state_file_counts_as_nothing_announced(self):
        import os
        from onspec.update import announce_release
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, "w") as f:
            f.write("{not json")
        send = Sender()
        announce_release(self.status(), "0.3.0", send, self.path)
        self.assertEqual(len(send.sent), 1)

    def test_check_notify_sends_through_the_notifier(self):
        import io, os, shutil, tempfile
        from contextlib import redirect_stdout
        from unittest import mock
        from onspec.cli import main
        tmp = tempfile.mkdtemp(prefix="onspec-release-cli-")
        self.addCleanup(shutil.rmtree, tmp, True)
        sent = []
        fake = mock.Mock()
        fake.run.side_effect = lambda key, *args: sent.append((key,) + args) or ""
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}), \
             mock.patch("onspec.update.update_status", return_value=self.status()), \
             mock.patch("onspec.cli.Probe", return_value=fake), mock.patch("onspec.cli.__version__", "0.3.0"), \
             redirect_stdout(io.StringIO()) as out:
            self.assertEqual(main(["update", "--check", "--notify"]), 0)
        self.assertEqual(sent, [("notify", "OnSpec 0.4.0 is available", "Open OnSpec and press Update.")])
        self.assertTrue(__import__("json").loads(out.getvalue())["available"])
