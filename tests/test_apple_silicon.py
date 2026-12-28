# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""An Apple Silicon Mac (a MacBook Air M1 on Arch Linux ARM), from its sanitized snapshot.
A Mac isn't a PC with parts missing: what doesn't apply to it must say so, not ask to be fixed."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from onspec.cli import main
from tests import REPO

FIXTURE = os.path.join(REPO, "tests", "fixtures", "macbook-air-m1")


def report():
    out = io.StringIO()
    with redirect_stdout(out), mock.patch.dict(os.environ, {"XDG_STATE_HOME": tempfile.mkdtemp(),
                                                            "ONSPEC_DATABASE": "off"}):
        main(["check", "--json", "--fixture", FIXTURE])
    return json.loads(out.getvalue())


class AppleSiliconTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = report()
        cls.rows = {r["id"]: r for r in cls.report["results"]}

    def test_nothing_on_a_healthy_mac_asks_to_be_fixed_or_cannot_be_verified(self):
        loud = [(r["id"], r["status"]) for r in self.report["results"]
                if r["status"] in ("warn", "fail", "cant_verify")]
        self.assertEqual(loud, [])

    def test_the_computer_goes_by_its_name_not_apples_code_for_it(self):
        board = next(i for i in self.report["inventory"] if i["kind"] == "board")
        self.assertEqual(board["name"], "MacBook Air (M1, 2020)")
        self.assertEqual(self.report["hardware"]["board"]["name"], "J313")       # still what a profile matches

    def test_the_processor_has_a_maker(self):
        self.assertEqual(self.report["hardware"]["cpu"]["vendor"], "Apple")

    def test_there_is_no_microcode_row(self):
        self.assertNotIn("firmware.cpu", [r["id"] for r in self.report["results"]
                                         if r["status"] != "not_applicable"])

    def test_the_built_in_drive_has_no_slot_to_run_slowly_in(self):
        row = self.rows["storage.link:nvme0"]
        self.assertEqual(row["status"], "not_applicable")
        self.assertIn("built in", row["why"])

    def test_built_in_memory_has_no_speed_to_set(self):
        row = self.rows["memory.speed"]
        self.assertEqual((row["status"], row["measured"]), ("info", "Set by Apple"))
        self.assertIn("built in", row["why"])
        self.assertIsNone(row["fix"])

    def test_the_chips_cores_are_counted_beside_what_apple_sells(self):
        cpu, gpu = self.rows["cpu.cores"], self.rows["gpu.cores"]
        self.assertEqual(cpu["measured"], "8 cores: 4 performance + 4 efficiency, up to 3.20 GHz")
        self.assertEqual((gpu["measured"], gpu["expected"]), ("8 cores (G13G, up to 1278 MHz)", "7 or 8 cores"))
        self.assertIn("support.apple.com", gpu["source"])

    def test_the_macs_own_firmware_is_listed(self):
        found = {k: r["measured"] for k, r in self.rows.items() if k.startswith("firmware.apple:")}
        self.assertEqual(found, {"firmware.apple:system": "26.6.2", "firmware.apple:boot": "mBoot-18000.161.10",
                                 "firmware.apple:gpu": "13.5.0", "firmware.apple:display": "13.5.0",
                                 "firmware.apple:camera": "13.5.0", "firmware.apple:m1n1": "v1.6.1-dirty"})
        self.assertEqual(self.rows["firmware.wifi"]["measured"], "18.20.383.15.7.8.150")

    def test_built_in_memory_is_not_called_a_stick(self):
        memory = next(i for i in self.report["inventory"] if i["kind"] == "memory")
        self.assertEqual((memory["name"], memory["detail"]), ("16 GB unified memory", "Hynix LPDDR4X"))
        self.assertTrue(memory["built_in"])
        self.assertNotIn("Not Specified", json.dumps(self.report["inventory"]))

    def test_firmware_advice_is_apples_not_a_pc_boards(self):
        row = self.rows["firmware.bios"]
        self.assertEqual(row["title"], "MacBook Air (M1, 2020) firmware")
        self.assertIn("macOS", row["fix"])
        self.assertIsNone(row["action"])


class AppleSiliconGraphicsTests(unittest.TestCase):
    """The M1's graphics sit on no PCI bus: found by the device tree's name for them."""

    @classmethod
    def setUpClass(cls):
        cls.report = report()
        cls.rows = {r["id"]: r for r in cls.report["results"]}

    def test_the_graphics_are_listed_by_the_chips_name(self):
        gpus = [i for i in self.report["inventory"] if i["kind"] == "gpu"]
        self.assertEqual([g["name"] for g in gpus], ["Apple M1 graphics"])

    def test_they_get_the_driver_row_and_no_card_rows(self):
        self.assertEqual((self.rows["gpu.driver"]["status"], self.rows["gpu.driver"]["measured"]), ("info", "aurora"))
        for card_row in ("gpu.pcie_link", "gpu.rebar", "gpu.power_limit"):
            self.assertNotIn(card_row, self.rows)

    def test_no_row_sends_them_to_linux_firmware(self):
        self.assertEqual([i for i in self.rows if i.startswith("firmware.gpu")], [])

    def test_the_wifi_firmware_is_not_said_to_come_with_linux_firmware(self):
        row = self.rows["firmware.wifi"]
        self.assertNotIn("linux-firmware", json.dumps(row))
        self.assertIn("Updating macOS or the system doesn't change it", row["note"])
        self.assertIsNone(self.rows["firmware.wifi"]["action"])

    def test_the_frequency_driver_is_named_without_calling_it_old(self):
        row = self.rows["cpu.freq_driver"]
        self.assertEqual((row["status"], row["measured"]), ("not_applicable", "apple-cpufreq"))
        self.assertIn("Ryzen and Intel", row["why"])

    def test_idle_states_are_judged_in_arms_terms(self):
        row = self.rows["cpu.cstates"]
        self.assertEqual((row["status"], row["expected"]), ("pass", "deeper than WFI"))


class AppleSiliconShareTests(unittest.TestCase):
    """What a Mac shares must name its parts by real ids: a profile drafted from an empty or
    placeholder id would match other people's parts."""

    @classmethod
    def setUpClass(cls):
        out = io.StringIO()
        # With no profiles at all, as on the day this Mac first shared: every part gets a draft.
        with redirect_stdout(out), mock.patch("onspec.cli.PROFILES_DIR", tempfile.mkdtemp()), \
                mock.patch.dict(os.environ, {"XDG_STATE_HOME": tempfile.mkdtemp(), "ONSPEC_DATABASE": "off"}):
            main(["submit", "--json", "--fixture", FIXTURE])
        cls.share = json.loads(out.getvalue())

    def test_the_processor_is_identified_by_arms_numbers(self):
        cpu = report()["hardware"]["cpu"]
        self.assertEqual((cpu["vendor"], cpu["family"], cpu["model"]), ("Apple", 8, 0x22))
        self.assertIn('vendor = "Apple"\nfamily = 8\nmodels = [34]', self.share["fields"]["profiles"])

    def test_no_draft_is_keyed_on_nothing(self):
        drafts = self.share["fields"]["profiles"]
        for junk in ("Not Specified", "null", "None", "[]"):
            self.assertNotIn(junk, drafts)
        self.assertNotIn('kind = "memory"', drafts)
        self.assertNotIn('kind = "gpu"', drafts)         # no PCI id to match graphics by       # built-in memory has no part number to match

    def test_the_computers_draft_carries_its_name_and_matches_by_apples_code(self):
        self.assertIn('kind = "board"\nname = "MacBook Air (M1, 2020)"\n\n[match]\nvendor = "Apple Inc."\nname = "J313"',
                      self.share["fields"]["profiles"])
        self.assertIn("(MacBook Air (M1, 2020))", self.share["title"])


if __name__ == "__main__":
    unittest.main()
