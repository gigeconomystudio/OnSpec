# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""check --record and history, on the desktop's snapshot played as a live computer."""
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

from onspec.cli import main
from onspec.probe import COMMANDS, Probe
from tests import REPO

FIXTURE = os.path.join(REPO, "tests", "fixtures", "rog-strix-b550-i")


class Computer(Probe):
    """The snapshot, but live: the log is written and notifications are kept."""
    live = True
    sent = []

    def __init__(self, boot="1", configured="3600", bios=None):
        super().__init__(root=os.path.join(FIXTURE, "fs"), commands_dir=os.path.join(FIXTURE, "cmd"))
        self.boot, self.configured, self.bios = boot, configured, bios

    def read(self, path):
        if path.endswith("boot_id"):
            return self.boot
        if self.bios and path.endswith("bios_version"):
            return self.bios
        return super().read(path)

    def pci_parent(self, dev_path):
        text = self.read(dev_path.rstrip("/") + "/parent")
        return text.strip() if text else None

    def run(self, key, *args):
        if key == "notify":
            self.sent.append(args)
            return ""
        with mock.patch.object(Computer, "live", False):
            out = super().run(key, *args)
        return out.replace("CONFIGURED_SPEED_MTS=3600", "CONFIGURED_SPEED_MTS=" + self.configured) if out else out


def spec_news():
    """Notifications about checks moving; firmware updates are announced on their own."""
    return [n for n in Computer.sent if "spec" in n[0]]


def run(*argv):
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = main(list(argv))
    return code, out.getvalue(), err.getvalue()


class HistoryCommandTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onspec-log-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp})
        patcher.start()
        self.addCleanup(patcher.stop)
        Computer.sent = []

    def start(self, *flags, **kw):
        with mock.patch("onspec.cli.Probe", lambda: Computer(**kw)):
            code, out, err = run("check", "--json", *(flags or ("--record",)))
        self.assertEqual(code, 0, err)
        return json.loads(out), err

    def test_a_bios_update_that_resets_the_memory(self):
        report, _ = self.start(boot="1")
        self.assertEqual(len(report["boots"]), 1)
        report, _ = self.start(boot="2", configured="2133", bios="9999")
        self.start(boot="2", configured="2133", bios="9999")
        newest = report["boots"][0]
        self.assertEqual([(c["label"], c["state"]) for c in newest["changes"]],
                         [("Memory speed", "below"), ("BIOS", None)])
        self.assertEqual(len(spec_news()), 1)
        self.assertIn("2133 MT/s", spec_news()[0][1])
        _, text, _ = run("history", "--boots")
        self.assertIn("! Memory speed: 3600 MT/s → 2133 MT/s", text)
        self.assertIn("Likely cause: BIOS 4304 → 9999", text)
        self.assertIn("log started", text)
        _, out, _ = run("history", "--json")
        self.assertEqual(len(json.loads(out)["boots"]), 2)
        self.assertEqual(json.loads(out)["format"], 1)

    def test_the_same_again_is_one_quiet_line(self):
        self.start(boot="1")
        self.start(boot="2")
        self.assertEqual(spec_news(), [])
        self.assertIn("nothing changed", run("history")[1].splitlines()[0])

    def test_only_record_writes(self):
        self.start("--json")
        self.assertEqual(os.listdir(self.tmp), [])
        self.assertIn("No change log yet", run("history")[1])
        with self.assertRaises(SystemExit), redirect_stderr(io.StringIO()):
            main(["check", "--record", "--fixture", FIXTURE])
        self.assertEqual(json.loads(run("check", "--json", "--fixture", FIXTURE)[1])["boots"], [])

    def test_a_log_that_cannot_be_written_does_not_cost_the_check(self):
        with open(os.path.join(self.tmp, "onspec"), "w"):
            pass      # a file where the folder should be
        report, err = self.start()
        self.assertTrue(report["results"])
        self.assertIn("change log was not updated", err)

    def test_notification_text_is_never_an_option(self):
        argv = COMMANDS["notify"]("Now below spec", "--exec evil")
        self.assertEqual(argv[argv.index("Now below spec") + 1], "--exec evil")
        self.assertEqual(argv[-4:], ["--exec", "omarchy-shell", "gigeconomystudio.onspec", "open"])



class AnnounceCommandTests(unittest.TestCase):
    setUp, start = HistoryCommandTests.setUp, HistoryCommandTests.start

    def test_record_announces_firmware_updates(self):
        self.start(boot="1")
        firmware = [n for n in Computer.sent if "irmware" in n[0]]
        self.assertEqual(len(firmware), 1, Computer.sent)
        self.assertIn("GeForce RTX 3090", firmware[0][1])
        self.start(boot="2")
        self.assertEqual(len([n for n in Computer.sent if "irmware" in n[0]]), 1)

    def test_without_record_nothing_is_announced(self):
        self.start("--json")
        self.assertEqual(Computer.sent, [])


    def test_announcing_runs_even_when_the_log_fails(self):
        with mock.patch("onspec.cli.record_boot", side_effect=OSError("disk full")):
            _, err = self.start(boot="1")
        self.assertEqual(len([n for n in Computer.sent if "irmware" in n[0]]), 1, Computer.sent)
        self.assertIn("change log was not updated", err)

    def test_a_failed_announcement_says_so(self):
        with mock.patch("onspec.announce.announce", side_effect=OSError("no state dir")):
            _, err = self.start(boot="1")
        self.assertIn("firmware updates were not announced", err)
        self.assertNotIn("change log", err)


if __name__ == "__main__":
    unittest.main()
