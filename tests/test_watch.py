# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The daily watch: source links still work, and makers' newest versions are still what profiles say."""
import datetime
import os
import tempfile
import textwrap
import tomllib
import unittest

from onspec.profiles import validate_profiles
from onspec.watch import Fetched, apply_changes, run_watch

TODAY = datetime.date(2027, 2, 1)     # 43 days after the profile's checked date

PROFILE = textwrap.dedent('''\
    # SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
    schema = 1
    kind = "device"
    name = "Thing"

    [match]
    usb = ["1234:5678"]

    [facts.latest_firmware]
    value = "1.12"
    status = "claimed"
    source = "https://maker.example/thing/support"
    checked = 2026-12-20

    [facts.latest_firmware.watch]
    url = "https://maker.example/thing/firmware"
    pattern = 'Firmware version ([0-9.]+)'
    ''')


def fetcher(pages):
    """A fake web: url -> (status, text); anything else is a 404."""
    seen = []

    def fetch(url):
        seen.append(url)
        status, text = pages.get(url, (404, ""))
        return Fetched(status, text)
    fetch.seen = seen
    return fetch


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.makedirs(os.path.join(self.tmp.name, "device"))
        self.path = os.path.join(self.tmp.name, "device", "thing.toml")
        self.write(PROFILE)

    def write(self, text):
        with open(self.path, "w") as f:
            f.write(text)

    def run_with(self, firmware_page, support=(200, "ok")):
        return run_watch(self.tmp.name, fetcher({
            "https://maker.example/thing/support": support,
            "https://maker.example/thing/firmware": firmware_page,
        }), today=TODAY)

    def test_a_watch_recipe_is_a_valid_part_of_a_profile(self):
        self.assertEqual(validate_profiles(self.tmp.name), [])

    def test_bad_recipes_are_refused(self):
        for watch in ['url = "http://insecure.example"\npattern = "v([0-9]+)"',
                      'url = "https://x.example"\npattern = "no group"',
                      'url = "https://x.example"\npattern = "([0-9"',
                      'pattern = "v([0-9]+)"']:
            self.write(PROFILE.split("[facts.latest_firmware.watch]")[0] + "[facts.latest_firmware.watch]\n" + watch + "\n")
            self.assertNotEqual(validate_profiles(self.tmp.name), [], watch)

    def test_same_version_means_nothing_to_do_but_the_date_moves(self):
        got = self.run_with((200, "<p>Firmware version 1.12</p>"))
        self.assertEqual(got["changed"], [])
        self.assertEqual([c["file"] for c in got["confirmed"]], ["device/thing.toml"])

    def test_a_new_version_is_reported_and_written(self):
        got = self.run_with((200, "<p>Firmware version 1.14 is out</p>"))
        self.assertEqual(got["changed"], [{"file": "device/thing.toml", "fact": "latest_firmware",
                                           "old": "1.12", "new": "1.14",
                                           "url": "https://maker.example/thing/firmware", "only": True}])
        apply_changes(self.tmp.name, got, today=TODAY)
        with open(self.path, "rb") as f:
            fact = tomllib.load(f)["facts"]["latest_firmware"]
        self.assertEqual((fact["value"], fact["checked"]), ("1.14", TODAY))
        self.assertEqual(fact["watch"]["pattern"], "Firmware version ([0-9.]+)")
        self.assertEqual(validate_profiles(self.tmp.name), [])
        with open(self.path) as f:
            self.assertIn("# SPDX-License-Identifier", f.read())      # comments survive

    def test_confirming_the_same_version_updates_the_checked_date(self):
        got = self.run_with((200, "Firmware version 1.12"))
        apply_changes(self.tmp.name, got, today=TODAY)
        with open(self.path, "rb") as f:
            self.assertEqual(tomllib.load(f)["facts"]["latest_firmware"]["checked"], TODAY)

    def test_a_recent_check_is_left_alone(self):
        got = run_watch(self.tmp.name, fetcher({"https://maker.example/thing/support": (200, "ok"),
                                                "https://maker.example/thing/firmware": (200, "Firmware version 1.12")}),
                        today=datetime.date(2027, 1, 4))
        self.assertEqual(got["confirmed"], [])

    def test_a_page_that_no_longer_matches_needs_a_person(self):
        got = self.run_with((200, "<p>We redesigned our site!</p>"))
        self.assertEqual([x["file"] for x in got["lost"]], ["device/thing.toml"])
        self.assertEqual(got["changed"], [])

    def test_broken_links_are_reported_but_blocked_robots_are_not_broken(self):
        got = self.run_with((200, "Firmware version 1.12"), support=(404, ""))
        self.assertEqual([x["url"] for x in got["broken"]], ["https://maker.example/thing/support"])
        got = self.run_with((403, ""), support=(200, "ok"))
        self.assertEqual([x["url"] for x in got["blocked"]], ["https://maker.example/thing/firmware"])
        self.assertEqual(got["broken"], [])

    def test_unwatched_newest_versions_go_stale_after_90_days(self):
        self.write(PROFILE.split("[facts.latest_firmware.watch]")[0].replace("checked = 2026-12-20",
                                                                             "checked = 2026-09-01"))
        got = run_watch(self.tmp.name, fetcher({"https://maker.example/thing/support": (200, "ok")}), today=TODAY)
        self.assertEqual([(x["file"], x["fact"]) for x in got["stale"]], [("device/thing.toml", "latest_firmware")])

    def test_each_link_is_fetched_once(self):
        fetch = fetcher({"https://maker.example/thing/support": (200, "ok"),
                         "https://maker.example/thing/firmware": (200, "Firmware version 1.12")})
        run_watch(self.tmp.name, fetch, today=TODAY)
        self.assertEqual(sorted(fetch.seen), ["https://maker.example/thing/firmware",
                                              "https://maker.example/thing/support"])

    def test_the_real_profiles_are_watchable(self):
        from tests import REPO
        got = run_watch(os.path.join(REPO, "profiles"), fetcher({}), today=TODAY)
        self.assertEqual(set(got), {"changed", "confirmed", "lost", "broken", "blocked", "stale"})


class WatchTextTests(unittest.TestCase):
    REPORT = {"changed": [{"file": "device/thing.toml", "fact": "latest_firmware", "old": "1.12", "new": "1.14",
                           "url": "https://maker.example/fw"}],
              "confirmed": [], "broken": [], "blocked": [], "stale": [],
              "lost": [{"file": "device/other.toml", "fact": "latest_firmware", "url": "https://maker.example/x"}]}

    def test_the_pull_request_names_each_change_and_asks_for_a_look(self):
        from onspec.watch import pr_body
        text = pr_body(self.REPORT)
        self.assertIn("`profiles/device/thing.toml` latest_firmware: 1.12 → **1.14**", text)
        self.assertIn("Open each link", text)

    def test_the_issue_lists_what_needs_a_person_and_is_empty_when_nothing_does(self):
        from onspec.watch import issue_body
        self.assertIn("`profiles/device/other.toml`", issue_body(self.REPORT))
        empty = {k: [] for k in self.REPORT}
        self.assertEqual(issue_body(empty), "")


class HandCheckedSourceTests(WatchTests):
    """A source that refuses the robot, which a person checked by hand lately, isn't news every week."""
    def support_blocked(self, today, checked="checked = 2026-12-20", recipe=False):
        profile = PROFILE if recipe else PROFILE.split("[facts.latest_firmware.watch]")[0]    # checked by hand
        self.write(profile.replace("checked = 2026-12-20", checked))
        pages = {"https://maker.example/thing/support": (403, ""),
                 "https://maker.example/thing/firmware": (200, "Firmware version 1.12")}
        return run_watch(self.tmp.name, fetcher(pages), today=today)

    def test_a_hand_check_within_90_days_quiets_a_blocked_source(self):
        self.assertEqual(self.support_blocked(TODAY)["blocked"], [])

    def test_a_date_the_robot_writes_does_not_quiet_a_blocked_source(self):
        # A recipe's fact gets its checked date from the robot, not from a person reading the source.
        got = self.support_blocked(TODAY, recipe=True)["blocked"]
        self.assertEqual([x["url"] for x in got], ["https://maker.example/thing/support"])

    def test_an_old_hand_check_brings_it_back(self):
        got = self.support_blocked(datetime.date(2027, 4, 1))["blocked"]
        self.assertEqual([(x["url"], x.get("checked")) for x in got],
                         [("https://maker.example/thing/support", "2026-12-20")])

    def test_a_fact_with_no_hand_check_is_reported(self):
        self.write(textwrap.dedent('''\
            schema = 1
            kind = "cpu"
            name = "Chip"

            [match]
            vendor = "AuthenticAMD"
            family = 25
            models = [33]

            [facts.tjmax_c]
            value = 90
            status = "claimed"
            source = "https://maker.example/chip"
            '''))
        got = run_watch(self.tmp.name, fetcher({"https://maker.example/chip": (0, "")}), today=TODAY)
        self.assertEqual([x["url"] for x in got["blocked"]], ["https://maker.example/chip"])

    def test_a_blocked_watch_recipe_is_still_reported(self):
        got = self.run_with((403, ""), support=(200, "ok"))
        self.assertEqual([x["url"] for x in got["blocked"]], ["https://maker.example/thing/firmware"])

    def test_any_fact_may_carry_a_hand_check_date(self):
        os.makedirs(os.path.join(self.tmp.name, "cpu"))
        with open(os.path.join(self.tmp.name, "cpu", "chip.toml"), "w") as f:
            f.write('schema = 1\nkind = "cpu"\nname = "Chip"\n[match]\nvendor = "AuthenticAMD"\nfamily = 25\n'
                    'models = [33]\n[facts.tjmax_c]\nvalue = 90\nstatus = "claimed"\n'
                    'source = "https://maker.example/chip"\nchecked = 2026-12-21\n')
        self.assertEqual(validate_profiles(self.tmp.name), [])


class BlockedIssueTests(unittest.TestCase):
    def test_the_issue_says_how_to_quiet_a_blocked_site(self):
        from onspec.watch import issue_body
        report = {k: [] for k in ("changed", "confirmed", "lost", "broken", "stale")}
        report["blocked"] = [{"file": "cpu/c.toml", "fact": "tjmax_c", "url": "https://amd.example", "status": 0},
                             {"file": "gpu/g.toml", "fact": "latest_firmware", "url": "https://gb.example",
                              "status": 403, "checked": "2026-09-01"}]
        body = issue_body(report)
        self.assertIn("checked = YYYY-MM-DD", body)
        self.assertIn("https://gb.example (403; last checked by hand 2026-09-01)", body)
        self.assertIn("https://amd.example (unreachable)", body)


class AutoMergeTests(unittest.TestCase):
    """The robot merges its own change only when every edit is a newer version or a checked date."""
    def change(self, old, new, fact="latest_firmware", only=True):
        return {"file": "device/thing.toml", "fact": fact, "old": old, "new": new, "url": "https://m.example",
                "only": only}

    def report(self, changed=(), confirmed=()):
        return {"changed": list(changed), "confirmed": list(confirmed), "lost": [], "broken": [],
                "blocked": [], "stale": []}

    def test_newer_versions(self):
        from onspec.watch import newer_version
        self.assertTrue(newer_version("1.12", "1.13"))
        self.assertTrue(newer_version("1.9", "1.10"))
        self.assertTrue(newer_version("4304", "4402"))
        for old, new in (("1.13", "1.12"), ("1.12", "1.12"), ("F3", "F4"), ("1.2", "1.2.1"), ("1.2b", "1.3"),
                         ("", "1"), ("8B2QJXD7", "8B2QJXD8"), ("1", "\u0662"), ("1", "9" * 5000)):
            self.assertFalse(newer_version(old, new), (old, new))

    def test_only_newer_latest_versions_and_dates_merge_themselves(self):
        from onspec.watch import auto_mergeable
        date = {"file": "device/thing.toml", "fact": "latest_firmware", "value": "1.12"}
        self.assertTrue(auto_mergeable(self.report([self.change("1.12", "1.13")])))
        self.assertTrue(auto_mergeable(self.report([self.change("1.12", "1.13")], [date])))
        self.assertFalse(auto_mergeable(self.report(confirmed=[date])))      # dates alone wait: no daily update
        self.assertFalse(auto_mergeable(self.report([self.change("1.12", "1.13", only=False)])))  # page lists more
        self.assertFalse(auto_mergeable(self.report()))                                   # nothing to merge
        self.assertFalse(auto_mergeable(self.report([self.change("1.13", "1.12")])))      # older
        self.assertFalse(auto_mergeable(self.report([self.change("F3", "F4")])))          # not plain numbers
        self.assertFalse(auto_mergeable(self.report([self.change("1", "2", fact="max_mbps")])))
        self.assertFalse(auto_mergeable(self.report([self.change("1.12", "1.13"), self.change("2", "1")])))


class AutoFlagTests(unittest.TestCase):
    """`onspec watch --apply --auto FILE` says yes in FILE only when the robot may merge its change."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        os.makedirs(os.path.join(self.tmp.name, "device"))
        with open(os.path.join(self.tmp.name, "device", "thing.toml"), "w") as f:
            f.write(PROFILE)

    def run_cli(self, page):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        from onspec.cli import main
        flag = os.path.join(self.tmp.name, "auto")
        pages = {"https://maker.example/thing/firmware": (200, page),
                 "https://maker.example/thing/support": (200, "ok")}
        with mock.patch("onspec.watch.fetch", fetcher(pages)), redirect_stdout(io.StringIO()):
            main(["watch", "--apply", "--auto", flag, "--profiles", self.tmp.name])
        with open(flag) as f:
            return f.read().strip()

    def test_a_newer_version_may_merge_itself(self):
        self.assertEqual(self.run_cli("Firmware version 1.13"), "yes")

    def test_a_page_listing_several_versions_waits_for_a_person(self):
        """Which one is the release (and not a beta) is for a person to read."""
        self.assertEqual(self.run_cli("Firmware version 1.14 beta. Firmware version 1.13"), "")

    def test_an_older_version_waits_for_a_person(self):
        self.assertEqual(self.run_cli("Firmware version 1.11"), "")
