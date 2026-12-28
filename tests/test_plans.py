# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Fix With Agent, as Omarchy's marketplace review asked: the agent only finds the update and
explains it. OnSpec keeps what it found, notices on its own when the person has updated the part,
and lets them share how from the panel's Share page. Nothing the agent wrote is ever run."""
import os
import stat
import tempfile
import unittest
from unittest import mock

PART, MATCH = "Arturia KeyStep", "usb 1c75:0288"
ROW = {"id": "firmware.usb:1c75:0288", "category": "firmware", "title": PART, "measured": "1.0.1",
       "brief": "Update available"}
ROWS = [ROW, {"id": "firmware.board", "category": "firmware", "title": "ROG STRIX B550-I GAMING", "measured": "4304"}]

SOURCE = """Here is what I found.

ONSPEC SOURCE
part: Arturia KeyStep
match: usb 1c75:0288
kind: maker-download
url: https://www.arturia.com/support/keystep
version: 1.1.0.28
before: 0.9
after: 9.9
result: updated
platform: Linux
steps:
1. Download the firmware from Arturia's KeyStep page.
2. Send it to the KeyStep with amidi.
fix: Arturia's KeyStep page has the firmware; send it to the KeyStep with amidi.
checked-by: Claude Opus 5.5
confirmed: yes
END
"""


class PlanTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp.name})
        patch.start()
        self.addCleanup(patch.stop)

    def save(self, text=SOURCE, part=PART, match=MATCH, rows=ROWS):
        from onspec.plans import save_plan
        return save_plan(text, part, match, rows)

    def read(self, measured):
        from onspec.plans import list_plans
        return list_plans([dict(ROW, measured=measured)])


class SavingTests(PlanTest):
    def test_a_draft_is_kept_privately_for_the_person(self):
        from onspec.plans import plan_file, plans_dir
        plan, problem = self.save()
        self.assertIsNone(problem)
        self.assertRegex(plan["id"], r"^[0-9a-f]{12}$")
        self.assertEqual(stat.S_IMODE(os.stat(plan_file(plan["id"])).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(plans_dir()).st_mode), 0o700)
        self.assertEqual(plan["state"], "waiting")
        self.assertEqual(plan["check_id"], "firmware.usb:1c75:0288")
        r = plan["report"]
        self.assertEqual((r["before"], r["result"], r["after"]), ("1.0.1", "not-updated", ""))

    def test_hidden_characters_are_refused(self):
        from onspec.plans import HIDDEN_PROBLEM
        for bad in ("\u202e", "\u200b", "\x1b[2J"):
            for line in ("fix: Arturia's", "2. Send it", "version: 1.1.0.28"):
                text = SOURCE.replace(line, line + bad, 1)
                self.assertEqual(self.save(text), (None, HIDDEN_PROBLEM), (bad, line))

    def test_no_part_on_this_computer_is_refused(self):
        self.assertEqual(self.save(rows=ROWS[1:]), (None, "OnSpec has no firmware row for this part on this computer."))

    def test_a_second_draft_for_a_part_replaces_the_first(self):
        from onspec.plans import list_plans
        self.save()
        self.save(SOURCE.replace("version: 1.1.0.28", "version: 1.1.0.29"))
        got = list_plans()
        self.assertEqual([p["version"] for p in got], ["1.1.0.29"])

    def test_nothing_runs_or_sends_from_here(self):
        from onspec import plans
        self.assertFalse(hasattr(plans, "run_plan") or hasattr(plans, "send_plan"))

    def test_discard_and_bad_ids(self):
        from onspec.plans import discard_plan, list_plans, load_plan
        plan, _ = self.save()
        for bad in ("../../etc/passwd", "0123", "", None, "0123456789AB"):
            self.assertIsNone(load_plan(bad))
            self.assertFalse(discard_plan(bad))
        self.assertTrue(discard_plan(plan["id"]))
        self.assertEqual(list_plans(), [])


class NoticingTests(PlanTest):
    def test_onspec_notices_the_update(self):
        from onspec.plans import list_plans
        self.save()
        got = self.read("1.1.0.28")[0]
        self.assertEqual((got["state"], got["before"], got["after"]), ("updated", "1.0.1", "1.1.0.28"))
        self.assertEqual(list_plans()[0]["state"], "updated")        # kept on disk

    def test_the_same_version_keeps_it_waiting(self):
        self.save()
        self.assertEqual(self.read("1.0.1")[0]["state"], "waiting")

    def test_an_unreadable_version_never_counts_as_updated(self):
        self.save()
        for measured in ("unknown", "not read yet", "", None):
            self.assertEqual(self.read(measured)[0]["state"], "waiting")

    def test_without_a_reading_at_save_it_can_never_be_updated(self):
        for unread in ("unknown", "not read yet"):
            self.save(rows=[dict(ROW, measured=unread)])
            self.assertEqual(self.read("2.0")[0]["state"], "waiting", unread)

    def test_cosmetic_differences_are_not_an_update(self):
        self.save(rows=[dict(ROW, measured="8B2QJXD7")])
        self.assertEqual(self.read(" 8b2qjxd7")[0]["state"], "waiting")

    def test_a_missing_part_keeps_its_draft_waiting(self):
        from onspec.plans import list_plans
        self.save()
        self.assertEqual(list_plans([])[0]["state"], "waiting")


class SharingTests(PlanTest):
    """Share how: OnSpec only builds the report; the panel's Send button is what publishes it."""
    def updated(self):
        plan, _ = self.save()
        self.read("1.1.0.28")
        return plan["id"]

    def test_only_an_updated_draft_can_be_previewed(self):
        from onspec.plans import preview_plan
        plan, _ = self.save()
        self.assertIsNone(preview_plan(plan["id"], "0.1.0", has_gh=lambda: True))
        self.assertIsNone(preview_plan("0123456789ab", "0.1.0", has_gh=lambda: True))

    def test_the_preview_shows_onspecs_versions(self):
        from onspec.plans import preview_plan
        got = preview_plan(self.updated(), "0.1.0", has_gh=lambda: True)
        self.assertEqual(got["title"], "Update source: Arturia KeyStep")
        self.assertIn("1.0.1 → 1.1.0.28", got["body"])
        self.assertEqual(got["via"], "gh")

    def test_what_the_panel_sends_is_exactly_what_it_shows(self):
        from onspec import suggest
        from onspec.plans import load_plan, preview_plan
        pid = self.updated()
        got = preview_plan(pid, "0.1.0", has_gh=lambda: False)
        out = got["outgoing"]
        self.assertEqual((out["title"], out["body"]), (got["title"], got["body"]))
        report = load_plan(pid)["report"]
        self.assertEqual(out, suggest.outgoing(report, "0.1.0", has_gh=lambda: False))
        self.assertEqual((report["before"], report["after"], report["result"]), ("1.0.1", "1.1.0.28", "updated"))

    def test_onspec_itself_cannot_send_a_report(self):
        from onspec import plans
        for name in ("send_previewed", "STALE"):
            self.assertFalse(hasattr(plans, name), name)


class ReviewFixTests(PlanTest):
    def test_more_invisible_characters_are_refused_in_every_field(self):
        from onspec.plans import HIDDEN_PROBLEM
        for bad in ("\ufe0f", "\U000e0100", "\u034f", "\u3164", "\u2800", "\ue000", "\u00a0", "\U000effff"):
            for line in ("part: Arturia KeyStep", "url: https://www.arturia.com/support/keystep",
                         "checked-by: Claude Opus 5.5", "fix: Arturia's"):
                text = SOURCE.replace(line, line + bad + "x", 1)       # mid-text: a line's ends are trimmed
                self.assertEqual(self.save(text), (None, HIDDEN_PROBLEM), (hex(ord(bad)), line))

    def test_accented_letters_are_fine(self):
        plan, problem = self.save(SOURCE.replace("checked-by: Claude Opus 5.5", "checked-by: Ren\u00e9e's agent"))
        self.assertIsNone(problem)

    def test_another_part_on_the_same_port_is_not_an_update(self):
        rows = [{"id": "firmware.display:DP-1", "category": "firmware", "title": "Monitor A", "measured": "1001.0"}]
        text = SOURCE.replace("part: Arturia KeyStep", "part: Monitor A").replace("match: usb 1c75:0288", "match: ")
        plan, problem = self.save(text, part="Monitor A", match="", rows=rows)
        self.assertIsNone(problem)
        from onspec.plans import list_plans
        other = [dict(rows[0], title="Monitor B", measured="M2T104")]
        self.assertEqual(list_plans(other)[0]["state"], "waiting")
        same = [dict(rows[0], measured="1002.0")]
        self.assertEqual(list_plans(same)[0]["state"], "updated")
