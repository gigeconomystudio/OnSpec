# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Parts known only by their ACPI hardware id: no driver claims them and they aren't on USB, like the
Lattice presence-detection chip behind a ThinkPad's camera bridge (LATT2021)."""
import unittest
from unittest import mock

from onspec.checks import run_checks
from onspec.cli import matched_profiles
from onspec.detect.firmware import detect_firmware
from onspec.model import Firmware, Hardware, Status
from onspec.profiles import Fact, Profile, ProfileSet, load_profiles, validate_profiles
from tests.helpers import make_probe
from tests.test_checks_firmware import TODAY
from tests.test_firmware_laptop import BOARD
from tests.test_profiles import write_profiles

ACPI = "/sys/bus/acpi/devices"
LENOVO = "https://download.lenovo.com/pccbbs/mobiles/n3acv43w.html"


def fact(key, value, label=None):
    return Fact(key=key, value=value, status="claimed", source=LENOVO, checked=TODAY, label=label)


LATTICE = Profile(path="device/lattice.toml", kind="device", name="Lattice presence-detection chip",
                  match={"acpi": ["LATT2021"]},
                  fixes={"firmware": f"Lenovo's Computer Vision Firmware for Windows ({LENOVO}) updates it."},
                  facts={"firmware_updates": fact("firmware_updates", "maker-tool"),
                         "latest_firmware": fact("latest_firmware", "0027/1122",
                                                 "Lenovo Computer Vision Firmware 1.40.605.1122")})


def firmware_rows(acpi, profiles=(LATTICE,)):
    hw = Hardware(board=BOARD, firmware=Firmware(acpi=acpi))
    return {r.id: r for r in run_checks(hw, ProfileSet(list(profiles)), set()) if r.category == "firmware"}


class DetectTests(unittest.TestCase):
    def test_present_ids_are_read_once_each_and_absent_ones_skipped(self):
        p = make_probe({f"{ACPI}/LATT2021:00/hid": "LATT2021\n",
                        f"{ACPI}/PNP0C0A:00/hid": "PNP0C0A\n", f"{ACPI}/PNP0C0A:00/status": "31\n",
                        f"{ACPI}/PNP0C0A:01/hid": "PNP0C0A\n",
                        f"{ACPI}/INT3472:00/hid": "INT3472\n", f"{ACPI}/INT3472:00/status": "0\n",
                        f"{ACPI}/odd:00/hid": "not an id\n"})
        self.assertEqual(detect_firmware(p).acpi, ["LATT2021", "PNP0C0A"])

    def test_without_the_acpi_list_nothing_is_known(self):
        self.assertIsNone(detect_firmware(make_probe({})).acpi)


class ProfileTests(unittest.TestCase):
    GOOD = 'schema = 1\nkind = "device"\nname = "L"\n[match]\nacpi = ["%s"]\n'

    def test_an_acpi_id_matches_a_device(self):
        self.assertEqual(validate_profiles(write_profiles(self, {"device/l.toml": self.GOOD % "LATT2021"})), [])
        ps = ProfileSet(load_profiles(write_profiles(self, {"device/l.toml": self.GOOD % "LATT2021"})))
        self.assertEqual(ps.for_acpi("latt2021").name, "L")
        self.assertIsNone(ps.for_acpi("PNP0C0A"))
        self.assertIsNone(ps.for_acpi(None))

    def test_an_instance_path_is_not_an_acpi_id(self):
        errors = validate_profiles(write_profiles(self, {"device/l.toml": self.GOOD % "LATT2021:00"}))
        self.assertTrue(any("match.acpi" in e and "LATT2021:00" in e for e in errors), errors)

    def test_only_devices_match_by_acpi_id(self):
        text = 'schema = 1\nkind = "storage"\nname = "S"\n[match]\nmodel = ["x"]\nacpi = ["LATT2021"]\n'
        errors = validate_profiles(write_profiles(self, {"storage/s.toml": text}))
        self.assertTrue(any("unknown match keys ['acpi']" in e for e in errors), errors)


class CheckTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("onspec.checks.firmware.today", lambda: TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_profiled_acpi_part_gets_its_makers_newest_version(self):
        r = firmware_rows(["LATT2021", "PNP0C0A"])["firmware.acpi:latt2021"]
        self.assertEqual((r.title, r.status, r.brief), ("Lattice presence-detection chip", Status.INFO, "Check by hand"))
        self.assertEqual((r.measured, r.expected),
                         ("not read yet", "Lenovo Computer Vision Firmware 1.40.605.1122 (0027/1122)"))
        self.assertEqual(r.link, LENOVO)

    def test_acpi_ids_without_a_profile_get_no_row(self):
        found = firmware_rows(["PNP0C0A", "INT3472"])
        self.assertFalse(any(k.startswith("firmware.acpi:") for k in found), sorted(found))

    def test_a_part_absent_from_the_tables_gets_no_row(self):
        self.assertNotIn("firmware.acpi:latt2021", firmware_rows(None))
        self.assertNotIn("firmware.acpi:latt2021", firmware_rows([]))

    def test_the_report_lists_it(self):
        hw = Hardware(board=BOARD, firmware=Firmware(acpi=["LATT2021"]))
        self.assertIn(LATTICE, matched_profiles(hw, ProfileSet([LATTICE])))
