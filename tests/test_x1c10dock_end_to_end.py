# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""End to end on a sanitized snapshot of a ThinkPad X1 Carbon Gen 10 with an OWC Thunderbolt Dock 96W:
every firmware row has a verdict, the dock and the retimer each one row with what fwupd reads."""
import datetime
import os
import shutil
import tempfile
import unittest
from unittest import mock

from tests import REPO
from tests.test_b550i_end_to_end import check

FIXTURE = os.path.join(REPO, "tests", "fixtures", "x1c10dock")
WAITING = set()      # every firmware row has a verdict


class X1c10DockTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="onspec-e2e-")
        self.addCleanup(shutil.rmtree, tmp, True)
        for patcher in (mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp}),
                        mock.patch("onspec.checks.firmware.today", lambda: datetime.date(2026, 12, 21))):
            patcher.start()
            self.addCleanup(patcher.stop)
        _, self.rows = check(FIXTURE)
        self.firmware = {k: r for k, r in self.rows.items() if r["category"] == "firmware"}

    def test_no_unexplained_not_checked_rows(self):
        unchecked = {k for k, r in self.firmware.items() if r["brief"] == "Not checked"}
        self.assertEqual(unchecked, WAITING)

    def test_the_dock_shows_its_thunderbolt_firmware(self):
        dock = self.firmware["firmware.usb:1e91:de4a"]
        self.assertEqual((dock["measured"], dock["brief"]), ("38.0", "Check by hand"))
        self.assertTrue(dock["link"].startswith("https://eshop.macsales.com/"))
        self.assertFalse(any(r["title"] == "USB3.0 Hub" for r in self.firmware.values()))

    def test_the_camera_bridge_has_no_update_of_its_own(self):
        bridge = self.firmware["firmware.usb:8086:0b63"]
        self.assertEqual((bridge["status"], bridge["brief"]), ("pass", "No updates published"))
        self.assertEqual(bridge["measured"], "not read yet")
        self.assertIsNone(bridge.get("expected"))
        self.assertNotIn("Computer Vision", bridge.get("expected") or "")

    def test_lenovos_vision_firmware_is_the_lattice_chips(self):
        chip = self.firmware["firmware.acpi:latt2021"]
        self.assertEqual(chip["title"], "Lattice presence-detection chip (Lenovo Computer Vision)")
        self.assertEqual((chip["brief"], chip["measured"]), ("Check by hand", "not read yet"))
        self.assertEqual(chip["expected"], "Lenovo Computer Vision Firmware 1.40.605.1122 (0027/1122)")
        self.assertEqual(chip["link"], "https://download.lenovo.com/pccbbs/mobiles/n3acv43w.html")
        self.assertEqual(sum(1 for r in self.firmware.values() if "Computer Vision" in (r.get("expected") or "")), 1)

    def test_the_retimer_is_one_row_judged_by_fwupds_catalog(self):
        retimer = [r for r in self.firmware.values() if r["title"] == "Intel USB4 retimer"]
        self.assertEqual([(r["measured"], r["brief"]) for r in retimer], [("1.3.16.0", "Up to date")])
        self.assertFalse(any(r["title"] in ("USB4 Retimer", "Lenovo UEFI device firmware")
                             for r in self.firmware.values()))

    def test_the_modem_is_judged_by_lenovos_package(self):
        modem = self.firmware["firmware.wwan:wwan0"]
        self.assertEqual((modem["measured"], modem["brief"]), ("81600.0000.00.29.23.06_TM", "Up to date"))


class ReportProfilesTests(unittest.TestCase):
    def test_the_report_lists_profiles_found_through_fwupd(self):
        report, _ = check(FIXTURE)
        self.assertIn("Intel USB4 retimer", [p["name"] for p in report["profiles"]])

    def test_the_report_lists_profiles_found_through_acpi(self):
        report, _ = check(FIXTURE)
        self.assertIn("Lattice presence-detection chip (Lenovo Computer Vision)",
                      [p["name"] for p in report["profiles"]])


class WifiRatingTests(unittest.TestCase):
    def test_the_ax211_is_rated(self):
        _, rows = check(FIXTURE)
        self.assertEqual(rows["network.wifi:wlp0s20f3"]["expected"], "up to 2402 Mb/s")


class IntelBoostEndToEndTests(unittest.TestCase):
    def test_boost_is_read_on_the_laptop(self):
        _, rows = check(FIXTURE)
        self.assertEqual((rows["cpu.boost"]["status"], rows["cpu.boost"]["measured"]), ("pass", "on"))


class FccLockEndToEndTests(unittest.TestCase):
    def test_the_laptops_modem_is_fcc_locked(self):
        _, rows = check(FIXTURE)
        self.assertEqual(rows["network.wwan:wwan0"]["measured"], "off: FCC-locked")

