# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Newer firmware versions from GitHub's profiles, before OnSpec itself is updated."""
import datetime
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from onspec import newest
from onspec.profiles import load_profiles

INSTALLED = '''schema = 1
kind = "device"
name = "Thing"

[match]
usb = ["1234:5678"]

[facts.latest_firmware]
value = "1.12"
status = "claimed"
source = "https://maker.example/thing"
checked = 2026-12-01

[facts.firmware_updates]
value = "maker-tool"
status = "claimed"
source = "https://maker.example/thing"
'''
FETCHED = INSTALLED.replace('value = "1.12"', 'value = "1.13"').replace("2026-12-01", "2026-12-21") \
                   .replace('value = "maker-tool"', 'value = "fwupd"')


def git(files, ancestor=True, calls=None):
    """A fake git for the plugin's clone after `git fetch`: FETCH_HEAD is commit bbb, holding files
    {path: text}. Without -z, ls-tree quotes a name with a space, as git does."""
    def run(argv):
        args = argv[3:]
        if calls is not None:
            calls.append(args)
        if args[:2] == ["merge-base", "--is-ancestor"]:
            return (0 if ancestor and args[3] == "bbb" else 1), ""
        if args[:2] == ["rev-parse", "--verify"] and args[2] == "FETCH_HEAD^{commit}":
            return 0, "bbb\n"
        if args[:2] == ["ls-tree", "-r"] and "bbb" in args:
            if "-z" in args:
                return 0, "".join(f"{p}\0" for p in files)
            return 0, "".join((f'"{p}"' if " " in p else p) + "\n" for p in files)
        if args[0] == "show" and args[1].startswith("bbb:"):
            path = args[1].split(":", 1)[1]
            return (0, files[path]) if path in files else (128, "")
        return 128, ""
    return run


class CollectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onspec-newest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.profiles = os.path.join(self.tmp, "profiles")
        os.makedirs(os.path.join(self.profiles, "device"))
        with open(os.path.join(self.profiles, "device", "thing.toml"), "w") as f:
            f.write(INSTALLED)

    def collect(self, files, ancestor=True, calls=None):
        return newest.collect(self.tmp, self.profiles, run=git(files, ancestor, calls))

    def install(self, name, text=INSTALLED):
        with open(os.path.join(self.profiles, "device", name), "w") as f:
            f.write(text)

    def test_only_newer_latest_versions_are_kept(self):
        got = self.collect({"profiles/device/thing.toml": FETCHED})
        self.assertEqual(got["commit"], "bbb")
        self.assertEqual(got["facts"], {"device/thing.toml": {"latest_firmware": {
            "value": "1.13", "status": "claimed", "source": "https://maker.example/thing",
            "confirmations": 0, "checked": "2026-12-21", "label": None, "was": "1.12"}}})

    def test_fetch_head_is_read_once(self):
        calls = []
        self.collect({"profiles/device/thing.toml": FETCHED}, calls=calls)
        self.assertEqual(sum("FETCH_HEAD" in " ".join(c) for c in calls), 1, calls)
        self.assertTrue(any(c[0] == "show" for c in calls), calls)

    def test_a_name_git_would_quote_is_read(self):
        self.install("odd thing.toml")
        got = self.collect({"profiles/device/odd thing.toml": FETCHED})
        self.assertIn("device/odd thing.toml", got["facts"])

    def test_one_bad_file_does_not_stop_the_rest(self):
        self.install("a.toml")
        self.install("b.toml")
        self.install("c.toml")
        bad_count = FETCHED.replace('checked = 2026-12-21', 'checked = 2026-12-21\nconfirmations = "x"', 1)
        a_date = FETCHED.replace('value = "1.13"', 'value = 2026-12-21', 1)
        got = self.collect({"profiles/device/a.toml": bad_count, "profiles/device/b.toml": a_date,
                            "profiles/device/c.toml": FETCHED})
        self.assertEqual(list(got["facts"]), ["device/c.toml"])
        newest.save(got, os.path.join(self.tmp, "state.json"))      # and what it keeps can be saved

    def test_a_checkout_ahead_of_github_keeps_its_own(self):
        self.assertIsNone(self.collect({"profiles/device/thing.toml": FETCHED}, ancestor=False))

    def test_a_profile_the_installed_onspec_rejects_is_skipped(self):
        broken = FETCHED.replace('status = "claimed"', 'status = "maybe"', 1)
        self.assertEqual(self.collect({"profiles/device/thing.toml": broken})["facts"], {})

    def test_nothing_newer_is_an_empty_list(self):
        self.assertEqual(self.collect({"profiles/device/thing.toml": INSTALLED})["facts"], {})


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onspec-newest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        os.makedirs(os.path.join(self.tmp, "device"))
        with open(os.path.join(self.tmp, "device", "thing.toml"), "w") as f:
            f.write(INSTALLED)
        self.installed = load_profiles(self.tmp)

    def fact(self, data):
        got = newest.apply(self.installed, self.tmp, data)
        return got[0].facts["latest_firmware"]

    def newer(self, was="1.12"):
        return {"commit": "bbb", "facts": {"device/thing.toml": {"latest_firmware": {
            "value": "1.13", "status": "claimed", "source": "https://maker.example/thing",
            "confirmations": 0, "checked": "2026-12-21", "label": None, "was": was}}}}

    def test_the_newer_version_replaces_the_installed_one(self):
        fact = self.fact(self.newer())
        self.assertEqual((fact.value, fact.checked), ("1.13", datetime.date(2026, 12, 21)))

    def test_once_onspec_is_updated_its_own_version_wins(self):
        """Kept while 1.11 was installed; OnSpec was updated since, to 1.12 (or GitHub's 1.14)."""
        self.assertEqual(self.fact(self.newer(was="1.11")).value, "1.12")
        data = self.newer()
        del data["facts"]["device/thing.toml"]["latest_firmware"]["was"]
        self.assertEqual(self.fact(data).value, "1.12")

    def test_damaged_or_foreign_data_changes_nothing(self):
        for data in ({}, None, [], {"facts": 3}, {"facts": {"device/thing.toml": 3}},
                     {"facts": {"device/thing.toml": {"latest_firmware": {"value": "9"}}}},       # no source
                     {"facts": {"device/thing.toml": {"max_mbps": {"value": 1, "status": "claimed",
                                                                    "source": "https://x.example"}}}},
                     {"facts": {"../thing.toml": {}}}):
            self.assertEqual(self.fact(data).value, "1.12", data)


class SaveLoadTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onspec-newest-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.path = os.path.join(self.tmp, "onspec", "newest.json")

    def test_saved_then_loaded_then_cleared(self):
        newest.save({"commit": "bbb", "facts": {}}, self.path)
        self.assertEqual(newest.load(self.path), {"commit": "bbb", "facts": {}})
        newest.clear(self.path)
        self.assertEqual(newest.load(self.path), {})

    def test_a_damaged_file_loads_as_nothing(self):
        os.makedirs(os.path.dirname(self.path))
        for text in ("", "not json", "[1]", "\xff"):
            with open(self.path, "w") as f:
                f.write(text)
            self.assertEqual(newest.load(self.path), {})


class UpdateCheckTests(unittest.TestCase):
    """`onspec update --check` keeps the newest versions; up to date, it forgets them; offline, it keeps them."""
    def run_check(self, status, collected=None):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        from onspec.cli import main
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp}), \
             mock.patch("onspec.update.update_status", return_value=status), \
             mock.patch("onspec.newest.collect", return_value=collected), redirect_stdout(io.StringIO()):
            self.assertEqual(main(["update", "--check"]), 0)
            return newest.load()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onspec-newest-cli-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_each_checkout_keeps_its_own(self):
        from onspec.cli import REPO
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp}):
            self.assertEqual(newest._file(), newest._file(REPO))
            self.assertNotEqual(newest._file(REPO), newest._file(os.path.join(self.tmp, "another-checkout")))

    def test_the_panel_is_told_when_the_versions_kept_changed(self):
        import io
        from contextlib import redirect_stdout
        from onspec.cli import main
        ahead = {"available": True, "behind": 2, "changes": [], "error": "", "version": "0.4.4"}
        current = {"available": False, "behind": 0, "changes": [], "error": ""}
        def told(status, collected=None):
            out = io.StringIO()
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp}), \
                 mock.patch("onspec.update.update_status", return_value=dict(status)), \
                 mock.patch("onspec.newest.collect", return_value=collected), redirect_stdout(out):
                main(["update", "--check"])
            return json.loads(out.getvalue())["newer_versions"]
        one = {"commit": "bbb", "facts": {"device/thing.toml": {"latest_firmware": {"value": "1.13"}}}}
        self.assertTrue(told(ahead, one))
        self.assertFalse(told(ahead, dict(one, commit="ccc")))          # same versions, a newer commit
        self.assertTrue(told(current))                                   # forgotten: back to OnSpec's own
        self.assertFalse(told(current))

    def test_github_ahead_saves_then_up_to_date_forgets(self):
        ahead = {"available": True, "behind": 2, "changes": [], "error": "", "version": "0.4.4"}
        data = {"commit": "bbb", "facts": {"device/thing.toml": {}}}
        self.assertEqual(self.run_check(ahead, data), data)
        offline = {"available": False, "behind": 0, "changes": [], "error": "offline"}
        self.assertEqual(self.run_check(offline), data)
        current = {"available": False, "behind": 0, "changes": [], "error": ""}
        self.assertEqual(self.run_check(current), {})


class CheckTests(unittest.TestCase):
    """`onspec check` shows the newer version a firmware row would have after an update."""
    FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "rog-strix-b550-i")

    NEWER = {"commit": "bbb", "facts": {"storage/sa/samsung-ssd-990-pro-4tb.toml": {"latest_firmware": {
        "value": "8B2QJXD8", "status": "claimed",
        "source": "https://semiconductor.samsung.com/consumer-storage/support/tools/",
        "confirmations": 0, "checked": "2026-12-22", "label": None, "was": "8B2QJXD7"}}}}

    def row(self, data=None, live=True, repo=None):
        """The storage firmware row; live: as on this computer, not a saved snapshot."""
        from unittest import mock
        from onspec.cli import PROFILES_DIR, build_report
        from onspec.probe import Probe
        tmp = tempfile.mkdtemp(prefix="onspec-newest-check-")
        self.addCleanup(shutil.rmtree, tmp, True)
        if data is not None:
            with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
                newest.save(data, newest._file(repo))
        probe = Probe(root=os.path.join(self.FIXTURE, "fs"), commands_dir=os.path.join(self.FIXTURE, "cmd"))
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}), \
             mock.patch.object(Probe, "live", new_callable=mock.PropertyMock, return_value=live):
            report = build_report(probe, PROFILES_DIR)
        return next(r for r in report["results"] if r["id"] == "firmware.storage:nvme0")

    def test_a_newer_version_from_github_shows_on_its_row(self):
        self.assertEqual((self.row()["expected"], self.row()["brief"]), ("8B2QJXD7", "Up to date"))
        got = self.row(self.NEWER)
        self.assertEqual(got["expected"], "8B2QJXD8")
        self.assertNotEqual(got["brief"], "Up to date")

    def test_another_checkouts_versions_are_not_used(self):
        self.assertEqual(self.row(self.NEWER, repo=os.path.join(self.FIXTURE, "elsewhere"))["expected"], "8B2QJXD7")

    def test_a_saved_snapshot_ignores_this_computers_newest_versions(self):
        self.assertEqual(self.row(self.NEWER, live=False)["expected"], "8B2QJXD7")

    def profiles(self, data):
        from onspec.cli import PROFILES_DIR, current_profiles
        tmp = tempfile.mkdtemp(prefix="onspec-newest-profiles-")
        self.addCleanup(shutil.rmtree, tmp, True)
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}):
            newest.save(data, newest._file())
            return current_profiles(PROFILES_DIR)

    def test_profiles_using_githubs_versions_name_its_commit(self):
        data = dict(self.NEWER, commit="1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d")
        self.assertEqual(self.profiles(data).newest_commit, "1a2b3c4")

    def test_versions_that_no_longer_apply_are_not_named(self):
        stale = json.loads(json.dumps(self.NEWER))
        stale["commit"] = "1a2b3c4d5e6f708192a3b4c5d6e7f8091a2b3c4d"
        stale["facts"]["storage/sa/samsung-ssd-990-pro-4tb.toml"]["latest_firmware"]["was"] = "8B2QJXD6"
        self.assertIsNone(self.profiles(stale).newest_commit)

    def test_shared_fixes_name_the_commit_too(self):
        from onspec import cli
        from onspec.profiles import ProfileSet
        with mock.patch.object(cli, "current_profiles", return_value=ProfileSet([], newest_commit="1a2b3c4")), \
             mock.patch.object(cli.verify, "local_state",
                               return_value={"commit": "abc1234", "changed": [], "error": ""}):
            self.assertEqual(cli._report_version(),
                             f"OnSpec {cli.__version__} (abc1234), with firmware versions from GitHub at 1a2b3c4")

    def test_a_commit_that_isnt_one_is_named_unknown(self):
        self.assertEqual(self.profiles(dict(self.NEWER, commit="not a commit")).newest_commit, "unknown")


class ShallowCloneTests(unittest.TestCase):
    """A plugin cloned with --depth 1 still finds GitHub's newer versions after its update check's fetch."""
    def sh(self, *argv, cwd=None):
        import subprocess
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "init.defaultBranch=main",
                        *argv], cwd=cwd, check=True, capture_output=True)

    def test_a_shallow_clone_reads_githubs_newer_versions(self):
        if not shutil.which("git"):
            self.skipTest("git isn't installed")
        tmp = tempfile.mkdtemp(prefix="onspec-shallow-")
        self.addCleanup(shutil.rmtree, tmp, True)
        work, origin, plugin = (os.path.join(tmp, d) for d in ("work", "origin.git", "plugin"))
        os.makedirs(os.path.join(work, "profiles", "device"))
        thing = os.path.join(work, "profiles", "device", "thing.toml")
        with open(thing, "w") as f:
            f.write(INSTALLED)
        self.sh("init", "-q", work)
        self.sh("add", "-A", cwd=work)
        for n in range(3):
            self.sh("commit", "-q", "--allow-empty", "-m", f"old {n}", cwd=work)
        self.sh("clone", "-q", "--bare", work, origin)
        self.sh("clone", "-q", "--depth", "1", "file://" + origin, plugin)
        self.assertTrue(os.path.exists(os.path.join(plugin, ".git", "shallow")))
        with open(thing, "w") as f:
            f.write(FETCHED)
        self.sh("commit", "-q", "-am", "newer", cwd=work)
        self.sh("commit", "-q", "--allow-empty", "-m", "and another", cwd=work)
        self.sh("push", "-q", origin, "HEAD:main", cwd=work)
        self.sh("fetch", "--quiet", "origin", "HEAD", cwd=plugin)      # what the update check runs
        got = newest.collect(plugin, os.path.join(plugin, "profiles"))
        self.assertEqual(got["facts"]["device/thing.toml"]["latest_firmware"]["value"], "1.13")


if __name__ == "__main__":
    unittest.main()
