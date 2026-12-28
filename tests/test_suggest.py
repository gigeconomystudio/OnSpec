# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Suggest a source: a prompt for the person's own AI assistant, which finds the official update,
helps install it and reports how; its pasted answer; and sending that."""
import unittest

from onspec import suggest
from onspec.suggest import outgoing, parse_answer, prompt, relay_payload, SOURCE_RELEASE

PART, MATCH = "Arturia KeyStep", "usb 1c75:0288"

ANSWER = """Sure! Here's the report.

```
ONSPEC SOURCE
part: Arturia KeyStep
match: usb 1c75:0288
kind: maker-download
url: https://www.arturia.com/support/downloads-manuals/product/keystep
version: 1.1.0.28
before: 1.0.1
after: 1.1.0.28
result: updated
platform: Windows
steps:
1. Installed MIDI Control Center 1.23 from the same page.
2. Connected the KeyStep by USB and chose Device > Firmware Update.
3. Picked keystep_Firmware_Update__1_0_28.led from the page's download.
fix: MIDI Control Center (Windows or macOS) from Arturia's KeyStep page installs it: Device > Firmware Update.
checked-by: ChatGPT GPT-5
confirmed: yes
END
```
Let me know if you need anything else."""


def answer(**change):
    text = ANSWER
    for key, value in change.items():
        key = key.replace("_", "-")
        line = next(x for x in text.splitlines() if x.startswith(key + ":"))
        text = text.replace(line, f"{key}: {value}")
    return text


class PromptTests(unittest.TestCase):
    def test_the_prompt_names_the_part_and_the_rules(self):
        text = prompt(PART, MATCH, installed="1.0.1")
        for needed in ("part: Arturia KeyStep", "match: usb 1c75:0288", "1.0.1", "official", "Never guess",
                       "confirmed:", "END", "AUR", "fwupd", "steps:", "fix:",
                       "stop", "power", "onspec suggest --answer", "ONSPEC SOURCE"):
            self.assertIn(needed, text)

    def test_the_agent_finds_and_explains_only(self):
        rows = [UpdateAllTests.GPU, UpdateAllTests.NIC]
        for text in (prompt(PART, MATCH, installed="1.0.1"), suggest.prompt_all(rows)):
            for needed in ("ONSPEC SOURCE", "onspec suggest --answer", "Don't install", "notices by itself"):
                self.assertIn(needed, text)
            for banned in ("ONSPEC PLAN", "onspec plan", "--send", "--token", "type yes", "commands:"):
                self.assertNotIn(banned, text)

    def test_without_a_usb_id_the_match_line_is_blank(self):
        self.assertIn("match: \n", prompt("Wired adapter", ""))


class AnswerTests(unittest.TestCase):
    def test_a_confirmed_report_is_read(self):
        got, problem = parse_answer(ANSWER, PART, MATCH)
        self.assertIsNone(problem)
        self.assertEqual(got, {
            "part": PART, "match": MATCH, "kind": "maker-download",
            "url": "https://www.arturia.com/support/downloads-manuals/product/keystep",
            "version": "1.1.0.28", "before": "1.0.1", "after": "1.1.0.28", "result": "updated",
            "platform": "Windows",
            "steps": ["Installed MIDI Control Center 1.23 from the same page.",
                      "Connected the KeyStep by USB and chose Device > Firmware Update.",
                      "Picked keystep_Firmware_Update__1_0_28.led from the page's download."],
            "fix": "MIDI Control Center (Windows or macOS) from Arturia's KeyStep page installs it: "
                   "Device > Firmware Update.",
            "checked_by": "ChatGPT GPT-5"})

    def test_an_unconfirmed_answer_is_refused(self):
        _, problem = parse_answer(answer(confirmed="no"), PART, MATCH)
        self.assertIn("couldn't confirm", problem)

    def test_an_answer_for_another_part_is_refused(self):
        _, problem = parse_answer(answer(part="Arturia KeyStep 37"), PART, MATCH)
        self.assertIn("different part", problem)
        _, problem = parse_answer(answer(match="usb 1c75:0289"), PART, MATCH)
        self.assertIn("different part", problem)

    def test_bad_answers_are_refused(self):
        for change in ({"url": "http://insecure.example/fw"}, {"url": "https://a b"}, {"kind": "forum"},
                       {"checked_by": ""}, {"result": "maybe"}, {"fix": ""}, {"fix": "x" * 600},
                       {"after": ""}, {"version": "```"}):
            _, problem = parse_answer(answer(**change), PART, MATCH)
            self.assertIsNotNone(problem, change)
        self.assertIsNotNone(parse_answer("no block here", PART, MATCH)[1])

    def test_a_report_that_did_not_update_is_still_useful(self):
        got, problem = parse_answer(answer(result="not-updated", after=""), PART, MATCH)
        self.assertIsNone(problem)
        self.assertEqual((got["result"], got["after"]), ("not-updated", ""))

    def test_no_published_updates_needs_no_version_or_steps(self):
        text = answer(kind="none-published", version="", after="", result="already-newest")
        text = text.replace(text[text.index("steps:"):text.index("fix:")], "steps:\n")
        got, problem = parse_answer(text, PART, MATCH)
        self.assertIsNone(problem)
        self.assertEqual((got["version"], got["steps"]), ("", []))


class OutgoingTests(unittest.TestCase):
    """What the panel's Send publishes for an update report: OnSpec builds it and never sends it."""
    def setUp(self):
        self.got, _ = parse_answer(ANSWER, PART, MATCH)

    def test_the_issue_the_panel_files(self):
        out = outgoing(self.got, "OnSpec 0.2.0", has_gh=lambda: True)
        self.assertEqual((out["title"], out["labels"], out["via"]), ("Update source: Arturia KeyStep", ["update-source"], "gh"))
        body = out["body"]
        self.assertIn("```\nhttps://www.arturia.com/support/downloads-manuals/product/keystep\n```", body)
        self.assertIn("updated, 1.0.1 → 1.1.0.28, on Windows", body)
        self.assertIn("1. Installed MIDI Control Center", body)
        self.assertIn("ChatGPT GPT-5", body)
        self.assertIn(SOURCE_RELEASE, body)

    def test_the_relay_payload_without_gh(self):
        out = outgoing(self.got, "OnSpec 0.2.0", has_gh=lambda: False)
        self.assertEqual((out["relay"], out["payload"]), ("suggest", relay_payload(self.got, "OnSpec 0.2.0")))
        self.assertEqual(out["payload"]["release"], SOURCE_RELEASE)
        self.assertTrue(out["form_url"].startswith(
            "https://github.com/gigeconomystudio/OnSpec/issues/new?template=update-source.yml"))

    def test_onspec_itself_has_no_way_to_send(self):
        from onspec import suggest
        for name in ("send_suggestion", "_relay"):
            self.assertFalse(hasattr(suggest, name), name)


class FixTests(unittest.TestCase):
    ROW = {"id": "firmware.usb:1c75:0288", "category": "firmware", "title": "Arturia KeyStep", "measured": "unknown",
           "expected": "1.1.0.28", "fix": "Use MIDI Control Center.", "link": "https://www.arturia.com/x",
           "brief": "Check by hand"}

    def test_the_agent_gets_the_row_as_one_argument(self):
        from onspec.suggest import fix_argv
        argv = fix_argv(self.ROW)
        self.assertEqual(argv[0], "omarchy-agent-prompt")
        self.assertEqual(len(argv), 2)
        for needed in ("Arturia KeyStep (usb 1c75:0288)", "unknown (OnSpec can't read it yet)", "1.1.0.28",
                       "Use MIDI Control Center.", "https://www.arturia.com/x"):
            self.assertIn(needed, argv[1])

    def test_a_version_linux_cannot_read_is_not_given_as_one(self):
        from onspec.suggest import fix_argv
        argv = fix_argv(dict(self.ROW, measured="not read yet"))
        self.assertIn("unknown (OnSpec can't read it yet)", argv[1])

    def test_only_firmware_rows_that_need_work(self):
        from onspec.suggest import fix_argv
        self.assertIsNone(fix_argv(dict(self.ROW, brief="Up to date")))
        self.assertIsNone(fix_argv(dict(self.ROW, category="memory")))
        self.assertIsNotNone(fix_argv(dict(self.ROW, brief="Update available")))
        self.assertIsNotNone(fix_argv(dict(self.ROW, brief="Not checked")))
        self.assertIsNone(fix_argv(dict(self.ROW, brief="Update available", action="update-system")))


class UpdateAllTests(unittest.TestCase):
    GPU = {"id": "firmware.gpu:0", "category": "firmware", "title": "Gigabyte AORUS GeForce RTX 3090",
           "measured": "94.02.59.00.5B", "expected": "F3 (94.02.59.00.B6)", "fix": "Gigabyte's updater runs on Windows.",
           "link": "https://www.gigabyte.com/x", "brief": "Update available"}
    NIC = {"id": "firmware.nic:enp9s0", "category": "firmware", "title": "Intel Ethernet Controller I225-V",
           "measured": "1.57", "expected": "1.94", "fix": "Intel says the NVM update comes from the board maker.",
           "brief": "Update available"}
    KEYSTEP = {"id": "firmware.usb:1c75:0288", "category": "firmware", "title": "Arturia KeyStep",
               "measured": "unknown", "expected": "1.1.0.28", "brief": "Check by hand"}
    FWUPD = {"id": "firmware.fwupd:x", "category": "firmware", "title": "Some SSD", "brief": "Update available",
             "action": "update-firmware"}

    def test_one_agent_task_covers_every_upgrade_only_the_maker_can_install(self):
        from onspec.suggest import fix_all_argv
        argv = fix_all_argv([self.GPU, self.KEYSTEP, self.NIC, self.FWUPD, dict(self.GPU, brief="Up to date", id="z")])
        self.assertEqual(argv[0], "omarchy-agent-prompt")
        self.assertEqual(len(argv), 2)
        task = argv[1]
        self.assertIn("2 parts", task)
        for text in ("Gigabyte AORUS GeForce RTX 3090", "94.02.59.00.5B", "F3 (94.02.59.00.B6)", "https://www.gigabyte.com/x",
                     "Intel Ethernet Controller I225-V", "1.94"):
            self.assertIn(text, task)
        self.assertNotIn("Arturia KeyStep", task)        # "Check by hand" isn't a known upgrade
        self.assertNotIn("Some SSD", task)               # Omarchy's own firmware update installs that one
        self.assertIn("ONSPEC SOURCE", task)
        self.assertIn("onspec suggest --answer", task)
        self.assertIn("one file per part", task)

    def test_nothing_to_hand_the_agent(self):
        from onspec.suggest import fix_all_argv
        self.assertIsNone(fix_all_argv([self.KEYSTEP, self.FWUPD]))
        self.assertIsNone(fix_all_argv([]))
