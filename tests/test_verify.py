# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""onspec verify: whether the installed OnSpec is unmodified code that GitHub's main has."""
import io
import json
import unittest
from contextlib import redirect_stdout
from unittest import mock

from onspec import __version__
from onspec.cli import main
from onspec.submit import body_of
from onspec.verify import local_state, published, share_flags, verify_status


def git(answers):
    """A fake git: answers by the first words after `git -C DIR`."""
    calls = []

    def run(argv):
        calls.append(argv)
        key = " ".join(argv[3:])
        for prefix, (code, out) in answers.items():
            if key.startswith(prefix):
                return code, out
        return 0, ""
    run.calls = calls
    return run


STATUS = "--no-optional-locks status --porcelain"
CLEAN = {"rev-parse --short HEAD": (0, "2675e71\n"), STATUS: (0, "")}


def is_git(directory):
    return True


class LocalStateTests(unittest.TestCase):
    def test_clean_checkout(self):
        self.assertEqual(local_state("/p", run=git(CLEAN), is_git=is_git),
                         {"commit": "2675e71", "changed": [], "error": ""})

    def test_changed_files(self):
        run = git({**CLEAN, STATUS: (0, " M engine/onspec/cli.py\0?? notes.txt\0 D README.md\0")})
        self.assertEqual(local_state("/p", run=run, is_git=is_git)["changed"],
                         ["engine/onspec/cli.py", "notes.txt", "README.md"])
        status = [c for c in run.calls if "status" in c][0]
        # never takes the index lock: the panel's check mustn't make a commit or an update fail
        self.assertEqual(status[3:], ["--no-optional-locks", "status", "--porcelain", "-z", "--untracked-files=normal"])

    def test_renames_and_spaces(self):
        run = git({**CLEAN, STATUS: (0, "R  new name.py\0old name.py\0 M a b.txt\0")})
        self.assertEqual(local_state("/p", run=run, is_git=is_git)["changed"], ["new name.py", "a b.txt"])

    def test_not_a_checkout(self):
        none = {"commit": None, "changed": [], "error": "not-git"}
        run = git(CLEAN)
        self.assertEqual(local_state("/p", run=run, is_git=lambda d: False), none)
        self.assertEqual(run.calls, [])

    def test_git_fails_in_a_checkout(self):
        # git missing (127) or refusing the folder (128): a checkout git couldn't read, not "not a checkout"
        failed = {"commit": None, "changed": [], "error": "git-failed"}
        self.assertEqual(local_state("/p", run=git({"rev-parse": (128, "")}), is_git=is_git), failed)
        self.assertEqual(local_state("/p", run=git({"rev-parse": (127, "")}), is_git=is_git), failed)
        self.assertEqual(local_state("/p", run=git({**CLEAN, STATUS: (127, "")}), is_git=is_git), failed)


class RealGitTests(unittest.TestCase):
    def test_a_file_name_that_isnt_utf8_doesnt_break_the_report(self):
        import os
        import subprocess
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            subprocess.run(["git", "init", "-q", d], check=True)
            subprocess.run(["git", "-C", d, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q",
                            "--allow-empty", "-m", "start"], check=True)
            with open(os.path.join(os.fsencode(d), b"bad\xff"), "w"):
                pass
            got = local_state(d)
        self.assertEqual(got["error"], "")
        self.assertEqual(len(got["changed"]), 1)
        self.assertTrue(got["changed"][0].startswith("bad"))


class PublishedTests(unittest.TestCase):
    def test_published_yes_no_offline(self):
        run = git({"merge-base": (0, "")})
        self.assertIs(published("/p", "2675e71", run=run), True)
        # OnSpec's own repository, not origin: a fork's main isn't GitHub's published OnSpec
        self.assertEqual(run.calls[0][3:], ["fetch", "--quiet", "https://github.com/gigeconomystudio/OnSpec.git", "main"])
        self.assertEqual(run.calls[1][3:], ["merge-base", "--is-ancestor", "2675e71", "FETCH_HEAD"])
        self.assertIs(published("/p", "2675e71", run=git({"merge-base": (1, "")})), False)
        self.assertIsNone(published("/p", "2675e71", run=git({"fetch": (128, "")})))


class VerifyStatusTests(unittest.TestCase):
    def status(self, answers, git_dir=True):
        return verify_status("/p", run=git(answers), is_git=lambda d: git_dir)

    def test_verify_status_exit_codes(self):
        got = self.status({**CLEAN, "merge-base": (0, "")})
        self.assertEqual(got, {"commit": "2675e71", "changed": [], "error": "", "published": True, "exit": 0})
        changed = self.status({**CLEAN, STATUS: (0, " M x\0"), "merge-base": (0, "")})
        self.assertEqual((changed["published"], changed["exit"]), (True, 1))
        self.assertEqual(self.status({**CLEAN, "merge-base": (1, "")})["exit"], 1)
        offline = self.status({**CLEAN, "fetch": (128, "")})
        self.assertEqual((offline["published"], offline["exit"]), (None, 2))

    def test_not_a_checkout_never_goes_online(self):
        run = git(CLEAN)
        got = verify_status("/p", run=run, is_git=lambda d: False)
        self.assertEqual((got["published"], got["exit"], got["error"]), (None, 2, "not-git"))
        self.assertEqual(run.calls, [])


def verified(**kw):
    return {"commit": "2675e71", "changed": [], "error": "", "published": True, "exit": 0, **kw}


class VerifyCommandTests(unittest.TestCase):
    def run_verify(self, status, *argv):
        out = io.StringIO()
        with mock.patch("onspec.verify.verify_status", return_value=status), redirect_stdout(out):
            code = main(["verify", *argv])
        return code, out.getvalue()

    def test_unmodified_and_published(self):
        self.assertEqual(self.run_verify(verified()),
                         (0, f"OnSpec {__version__} (2675e71): unmodified, published on GitHub's main.\n"))

    def test_changed_files_are_listed(self):
        code, out = self.run_verify(verified(changed=["engine/onspec/cli.py", "notes.txt"], exit=1))
        self.assertEqual(code, 1)
        self.assertEqual(out, f"OnSpec {__version__} (2675e71): 2 files changed:\n"
                              "  engine/onspec/cli.py\n  notes.txt\n")

    def test_one_file_changed_and_not_on_main(self):
        code, out = self.run_verify(verified(changed=["a.py"], published=False, exit=1))
        self.assertEqual(code, 1)
        self.assertEqual(out, f"OnSpec {__version__} (2675e71): 1 file changed:\n  a.py\n"
                              "GitHub's main doesn't have this commit either.\n")

    def test_not_on_main(self):
        self.assertEqual(self.run_verify(verified(published=False, exit=1)),
                         (1, f"OnSpec {__version__} (2675e71): unmodified, but GitHub's main doesn't have "
                             "this commit.\n"))

    def test_offline(self):
        self.assertEqual(self.run_verify(verified(published=None, exit=2)),
                         (2, f"OnSpec {__version__} (2675e71): unmodified; couldn't reach GitHub to confirm "
                             "the commit.\n"))

    def test_verify_not_a_checkout(self):
        status = {"commit": None, "changed": [], "error": "not-git", "published": None, "exit": 2}
        self.assertEqual(self.run_verify(status),
                         (2, f"OnSpec {__version__}: can't verify: this folder isn't a git checkout.\n"))

    def test_verify_git_failed(self):
        status = {"commit": None, "changed": [], "error": "git-failed", "published": None, "exit": 2}
        self.assertEqual(self.run_verify(status),
                         (2, f"OnSpec {__version__}: can't verify: git couldn't read this checkout. "
                             "Check that git is installed.\n"))

    def test_json(self):
        code, out = self.run_verify(verified(changed=["a.py"], exit=1), "--json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out), {**verified(changed=["a.py"], exit=1), "version": __version__})



def fenced(version):
    """A body as `onspec submit` and the relay write it: each field fenced."""
    return body_of({"parts": "- cpu: X", "version": version})


def plain(version):
    """A body as GitHub's issue form writes an input field: not fenced."""
    return f"### Parts\n\n- cpu: X\n\n### OnSpec version\n\n{version}\n\n### Anything else\n\n_No response_\n"


class ShareFlagsTests(unittest.TestCase):
    def flagged(self, body, on_main=True):
        asked = []
        got = share_flags(body, lambda commit: asked.append(commit) or on_main)
        return got, asked

    def test_clean_published_share_is_not_flagged(self):
        for shape in (fenced, plain):
            self.assertEqual(self.flagged(shape("OnSpec 0.5.4 (2675e71)")), (False, ["2675e71"]))

    def test_changed_files_are_flagged(self):
        for line in ("OnSpec 0.5.4 (2675e71), 2 files changed", "OnSpec 0.5.4 (2675e71), 1 file changed"):
            self.assertTrue(self.flagged(fenced(line))[0], line)

    def test_a_commit_main_doesnt_have_is_flagged(self):
        self.assertTrue(self.flagged(fenced("OnSpec 0.5.4 (2675e71)"), on_main=False)[0])

    def test_unknown_commit_is_labeled(self):
        self.assertTrue(self.flagged(plain("OnSpec 0.5.4 (2675e71)"), on_main=None)[0])

    def test_old_lines(self):
        self.assertEqual(self.flagged(fenced("OnSpec 0.1.0 (87df29e)")), (False, ["87df29e"]))
        line = "OnSpec 0.5.3 (fca96cd), with firmware versions from GitHub at 1a2b3c4"
        self.assertEqual(self.flagged(plain(line)), (False, ["fca96cd"]))

    def test_no_commit_or_no_version_is_flagged(self):
        self.assertEqual(self.flagged(fenced("OnSpec 0.5.4")), (True, []))
        self.assertEqual(self.flagged("### Parts\n\n- cpu: X\n"), (True, []))
        self.assertEqual(self.flagged(plain("OnSpec banana (2675e71)")), (True, []))


if __name__ == "__main__":
    unittest.main()
