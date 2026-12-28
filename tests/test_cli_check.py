# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from onspec import __version__
from onspec.cli import main
from onspec.model import CheckResult, Status
from onspec.render import render_text
from tests import REPO
from tests.helpers import write_fixture

FIXTURE = os.path.join(REPO, "tests", "fixtures", "rog-strix-b550-i")

KEYS = {"format", "database", "database_expired", "code", "plans", "boots", "inventory", "unknown_parts", "setup", "onspec_version", "generated_at", "boot_id", "hardware", "profiles", "results", "summary", "bar"}


def run_cli(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class CheckCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onspec-cli-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, {"XDG_STATE_HOME": os.path.join(self.tmp, "state")})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.fixture = write_fixture(os.path.join(self.tmp, "fixture"))
        self.profiles = os.path.join(self.tmp, "profiles")
        os.makedirs(self.profiles)

    def test_fixture_report_has_no_code(self):
        code, out, err = run_cli("check", "--json", "--fixture", self.fixture, "--profiles", self.profiles)
        self.assertEqual(code, 0, err)
        self.assertIsNone(json.loads(out)["code"])     # a fixture run never reads the developer's own checkout

    def test_empty_machine_reports_without_crashing(self):
        code, out, err = run_cli("check", "--json", "--fixture", self.fixture, "--profiles", self.profiles)
        self.assertEqual(code, 0, err)
        report = json.loads(out)
        bad = [(r["id"], r["status"]) for r in report["results"]
               if r["status"] not in ("not_applicable", "cant_verify", "info")]
        self.assertEqual(bad, [])
        self.assertEqual(report["bar"], {"warn": 0, "fail": 0})
        code, text, _ = run_cli("check", "--fixture", self.fixture, "--profiles", self.profiles)
        self.assertEqual(code, 0)
        self.assertIn("0 failed, 0 warnings", text)

    def test_json_keys(self):
        _, out, _ = run_cli("check", "--json", "--fixture", self.fixture, "--profiles", self.profiles)
        report = json.loads(out)
        self.assertEqual(set(report), KEYS)
        self.assertEqual(report["onspec_version"], __version__)
        self.assertEqual(report["format"], 1)
        self.assertTrue(report["generated_at"].endswith("+00:00"))
        self.assertEqual(set(report["summary"]), {str(s) for s in Status})

    def test_plan_command_is_gone(self):
        with self.assertRaises(SystemExit) as gone:
            run_cli("plan", "--list")
        self.assertNotEqual(gone.exception.code, 0)

    def test_suggest_takes_one_action(self):
        for argv in (("suggest",), ("suggest", "--list", "--discard", "0123456789ab"),
                     ("suggest", "--answer", "-")):
            code, _, _ = run_cli(*argv)
            self.assertEqual(code, 2, argv)

    def test_previewing_a_draft_that_is_not_updated_is_refused(self):
        code, out, _ = run_cli("suggest", "--preview", "0123456789ab", "--json")
        self.assertEqual((code, json.loads(out)), (1, {"error": "Only an update OnSpec has seen can be shared."}))

    def test_no_onspec_command_sends_a_report(self):
        for argv in (("suggest", "--send"), ("suggest", "--token", "x"), ("submit", "--send"),
                     ("submit", "--send", "--token", "x")):
            with self.assertRaises(SystemExit) as gone, redirect_stderr(io.StringIO()):
                main(list(argv))
            self.assertEqual(gone.exception.code, 2, argv)

    def test_suggest_help_shows_the_agent_only_how_to_save(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            main(["suggest", "--help"])
        self.assertIn("--answer", out.getvalue())
        for hidden in ("--preview", "--send", "--token", "--final", "--sent"):
            self.assertNotIn(hidden, out.getvalue())

    def test_submit_help_hides_the_panels_steps(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            main(["submit", "--help"])
        for hidden in ("--send", "--token", "--final", "--sent", "--note-stdin"):
            self.assertNotIn(hidden, out.getvalue())

    def test_no_text_says_the_agent_installs_or_reports(self):
        for path in ("i18n/en.json", "qml/CheckRow.qml"):
            with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), path)) as f:
                text = f.read()
            for stale in ("updates what only", "reports how", "installs it if it can"):
                self.assertNotIn(stale, text, path)

    def test_internal_error_exit_2(self):
        with mock.patch("onspec.cli.detect_all", side_effect=RuntimeError("boom")):
            code, out, err = run_cli("check", "--fixture", self.fixture)
        self.assertEqual(code, 2)
        self.assertIn("boom", err)
        self.assertNotIn("Traceback", err)
        self.assertEqual(len(err.strip().splitlines()), 1)


class RenderTests(unittest.TestCase):
    def test_text_symbols(self):
        results = [CheckResult(f"memory.x{i}", "memory", f"Check {s}", s, measured="m", why=f"why {s}",
                               fix="do this" if s == Status.WARN else None,
                               note="a note" if s == Status.INFO else None)
                   for i, s in enumerate(Status)]
        report = {"results": [r.to_dict() for r in results],
                  "summary": {str(s): 1 for s in Status}}
        text = render_text(report)
        for symbol in ("✓", "!", "✗", "i", "?", "–"):
            self.assertTrue(any(line.startswith(f"| {symbol} ") for line in text.splitlines()), symbol)
        self.assertIn("do this", text)
        self.assertIn("a note", text)
        self.assertNotIn("why pass", text)
        passing = CheckResult("memory.speed", "memory", "Speed", Status.PASS, note="prove it")
        passing_text = render_text({"results": [passing.to_dict()], "summary": {str(s): 0 for s in Status}})
        self.assertIn("Note: prove it", passing_text)
        self.assertIn("1 failed, 1 warnings, 1 can't verify", text.splitlines()[-1])


if __name__ == "__main__":
    unittest.main()


class TableTests(unittest.TestCase):
    def report(self, *results):
        return {"results": [r.to_dict() for r in results],
                "summary": {str(s): 0 for s in Status}}

    def test_firmware_has_its_own_heading(self):
        r = CheckResult("firmware.bios", "firmware", "BIOS", Status.PASS, measured="4304", expected="4304")
        self.assertIn("Firmware", render_text(self.report(r), width=100).splitlines())

    def test_table_has_spec_and_running_columns(self):
        r = CheckResult("memory.speed", "memory", "Memory speed", Status.PASS,
                        measured="3600 MT/s", expected="up to 3600 MT/s")
        text = render_text(self.report(r), width=100)
        header = next(line for line in text.splitlines() if "Running at" in line)
        self.assertIn("Spec", header)
        row = next(line for line in text.splitlines() if "Memory speed" in line)
        self.assertIn("3600 MT/s", row)
        self.assertIn("up to 3600 MT/s", row)
        self.assertTrue(row.startswith("|") and row.rstrip().endswith("|"))
        self.assertTrue(any(line.startswith("+-") for line in text.splitlines()))

    def test_notes_are_numbered_below_the_table(self):
        r = CheckResult("cpu.boost", "cpu", "CPU boost", Status.WARN, measured="off", expected="on",
                        why="Boost is off.", fix="Enable it.")
        text = render_text(self.report(r), width=100)
        row = next(line for line in text.splitlines() if "CPU boost" in line)
        self.assertIn("[1]", row)
        self.assertIn("[1] Boost is off.", text)
        self.assertIn("Fix: Enable it.", text)

    def test_long_cells_wrap_to_width(self):
        r = CheckResult("display.mode:HDMI-A-1", "display", "A very long display title " * 3, Status.INFO,
                        measured="3840×2160 at 120 Hz " * 3, expected="240 Hz")
        text = render_text(self.report(r), width=80)
        self.assertTrue(all(len(line) <= 80 for line in text.splitlines()), text)


class SpecColumnTests(unittest.TestCase):
    def test_every_passing_check_states_its_spec(self):
        from tests import REPO
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"XDG_STATE_HOME": tempfile.mkdtemp()}):
            main(["check", "--json", "--fixture", os.path.join(REPO, "tests", "fixtures", "rog-strix-b550-i")])
        missing = [r["id"] for r in json.loads(out.getvalue())["results"]
                   if r["status"] == "pass" and not r.get("expected")]
        self.assertEqual(missing, [])


class KeyStepTests(unittest.TestCase):
    def test_desktop_reads_the_keysteps_firmware(self):
        from tests import REPO
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"XDG_STATE_HOME": tempfile.mkdtemp()}):
            main(["check", "--json", "--fixture", os.path.join(REPO, "tests", "fixtures", "rog-strix-b550-i")])
        r = next(r for r in json.loads(out.getvalue())["results"] if r["id"] == "firmware.usb:1c75:0288")
        self.assertEqual((r["measured"], r["brief"]), ("1.0.1.15", "Update available"))


class FirmwareTableTests(unittest.TestCase):
    def report(self, *results):
        return {"results": [r.to_dict() for r in results], "summary": {str(s): 0 for s in Status}}

    def test_firmware_is_a_device_installed_newest_table(self):
        rs = [CheckResult("firmware.vbios:x", "firmware", "RTX 3090 (on the card)", Status.INFO,
                          measured="94.02.59.00.5B", expected="F3 (94.02.59.00.B6)", brief="Update available"),
              CheckResult("firmware.bios", "firmware", "BIOS", Status.PASS, measured="4304", expected="4304",
                          brief="Up to date"),
              CheckResult("firmware.usb:1c75:0288", "firmware", "Arturia KeyStep", Status.INFO,
                          measured="unknown", expected="1.1.0.28", brief="Not checked"),
              CheckResult("firmware.usb:1b1c:1b9e", "firmware", "Corsair M65", Status.INFO,
                          measured="unknown", brief="Not checked"),
              CheckResult("memory.speed", "memory", "Memory speed", Status.PASS, measured="3600", expected="3600")]
        lines = render_text(self.report(*rs), width=120).splitlines()
        header = [line for line in lines if line.startswith("|   |")]
        self.assertEqual([[c.strip() for c in h.split("|")[2:5]] for h in header],
                         [["Device", "Installed", "Newest"], ["Check", "Spec", "Running at"]])
        cells = {line.split("|")[2].strip(): [c.strip() for c in line.split("|")[3:5]] for line in lines
                 if line.startswith("| ") and not line.startswith("|   |")}
        self.assertEqual(cells["RTX 3090 (on the card)"], ["94.02.59.00.5B", "F3 (94.02.59.00.B6), from its maker"])
        self.assertEqual(cells["BIOS"], ["4304", "Up to date"])
        self.assertEqual(cells["Arturia KeyStep"], ["unknown", "1.1.0.28, not checked"])
        self.assertEqual(cells["Corsair M65"], ["unknown", "Not checked"])


class HeadingsInTheTerminalTests(unittest.TestCase):
    """onspec check prints what the panel shows: each part's heading, then its rows, firmware last."""
    @classmethod
    def setUpClass(cls):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"XDG_STATE_HOME": tempfile.mkdtemp(), "ONSPEC_DATABASE": "off"}):
            main(["check", "--json", "--fixture", FIXTURE])
        cls.report = json.loads(out.getvalue())
        cls.lines = render_text(cls.report, width=120).splitlines()

    def at(self, text):
        return next(i for i, line in enumerate(self.lines) if line.startswith(text))

    def test_a_part_is_named_with_its_specs_and_verdict(self):
        i = self.at("Gigabyte AORUS GeForce RTX 3090 XTREME 24G")
        self.assertEqual(self.lines[i], "Gigabyte AORUS GeForce RTX 3090 XTREME 24G: running right, 1 update available")
        self.assertEqual(self.lines[i + 1], "NVIDIA GeForce RTX 3090 · PCIe 4.0 ×16 · 370 W")
        self.assertEqual(self.lines[self.at("Graphics") + 1], self.lines[i])

    def test_rows_are_short_and_firmware_comes_last(self):
        power, firmware = self.at("| ✓ | Power limit "), self.at("| i | Firmware (on the card)")
        self.assertLess(power, firmware)
        self.assertLess(firmware, self.at("Cooling"))
        self.assertFalse(any("Graphics card power limit" in line for line in self.lines))

    def test_a_firmware_row_under_its_part_says_installed_and_newest(self):
        cells = [c.strip() for c in self.lines[self.at("| i | Firmware (on the card)")].split("|")[2:5]]
        self.assertEqual(cells[0], "Firmware (on the card)")
        self.assertIn("F3", cells[1])
        self.assertIn("94.02.59.00.5B", cells[2])

    def test_what_a_heading_says_is_not_a_row(self):
        self.assertFalse(any("Processor cores" in line or "Installed memory" in line for line in self.lines))
        self.assertIn("12 cores · 24 threads", self.lines)

    def test_the_firmware_table_is_still_the_whole_list(self):
        start = self.at("|   | Device ")
        table = self.lines[start:self.lines.index("", start)]
        self.assertTrue(any("| Gigabyte AORUS GeForce RTX 3090" in line for line in table))
        self.assertTrue(any("| Samsung SSD 990 PRO 4TB" in line for line in table))

    def test_every_verdict_reads_as_the_panel_does(self):
        from onspec.render import VERDICTS
        with open(os.path.join(REPO, "i18n", "en.json")) as f:
            words = json.load(f)
        for state, text in VERDICTS.items():
            said = words["block." + state]
            self.assertEqual(text, said if isinstance(said, str) else
                             (said["one"].replace("%1", "{}"), said["other"].replace("%1", "{}")), state)

    def test_a_report_without_parts_prints_as_it_always_did(self):
        bare = {k: v for k, v in self.report.items() if k != "inventory"}
        self.assertIn("| Graphics card power limit", render_text(bare, width=120))
        self.assertNotIn("XTREME 24G: running right", render_text(bare, width=120))


class JsonDocumentedTests(unittest.TestCase):
    """The README's "JSON output" section names every top-level key and every result field."""
    def test_readme_documents_the_json(self):
        import dataclasses
        from onspec.model import CheckResult
        from tests import REPO
        with open(os.path.join(REPO, "README.md")) as f:
            text = f.read()
        self.assertIn("## JSON output", text)
        section = text.split("## JSON output", 1)[1].split("\n## ", 1)[0]
        fields = {f.name for f in dataclasses.fields(CheckResult)}
        missing = sorted(k for k in KEYS | fields | {str(s) for s in Status} if f"`{k}`" not in section)
        self.assertEqual(missing, [])
