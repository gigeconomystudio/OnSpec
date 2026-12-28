# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A laptop's battery: how much of its design capacity it still holds."""
import os
import tempfile
import unittest
from unittest import mock

from onspec.checks import battery
from onspec.detect.battery import detect_batteries
from onspec.model import Battery, Hardware, Status
from onspec.profiles import ProfileSet
from onspec.snapshot import take_snapshot
from tests import REPO
from tests.helpers import make_probe
from tests.test_b550i_end_to_end import check

SUPPLY = "/sys/class/power_supply"


def supply(name, **values):
    return {f"{SUPPLY}/{name}/{k}": f"{v}\n" for k, v in values.items()}


def bat(name="BAT0", **over):
    return supply(name, **{"type": "Battery", "present": 1, "energy_full_design": 57000000,
                           "energy_full": 46140000, "cycle_count": 300, **over})


def rows(*batteries):
    return battery.checks(Hardware(batteries=list(batteries)), ProfileSet([]), {})


class DetectTests(unittest.TestCase):
    def test_reads_health_and_cycles(self):
        got = detect_batteries(make_probe({**bat(), **supply("AC", type="Mains")}))
        self.assertEqual(got, [Battery("BAT0", health_percent=81, cycles=300, design_wh=57.0)])

    def test_reads_who_made_it_and_what_it_was_built_to_hold(self):
        got, = detect_batteries(make_probe(bat(manufacturer="LGC", model_name="5B10W13973")))
        self.assertEqual((got.maker, got.model, got.design_wh), ("LGC", "5B10W13973", 57.0))

    def test_a_battery_that_counts_charge_gets_watt_hours_from_its_voltage(self):
        files = supply("BAT0", type="Battery", charge_full_design=4382000, charge_full=4207000, voltage_min_design=11400000)
        self.assertEqual(detect_batteries(make_probe(files))[0].design_wh, 50.0)

    def test_a_blank_maker_is_left_out(self):
        got, = detect_batteries(make_probe(bat(manufacturer="", model_name="  ")))
        self.assertEqual((got.maker, got.model), (None, None))

    def test_charge_is_used_where_energy_is_not_reported(self):
        files = supply("BAT0", type="Battery", charge_full_design=4382000, charge_full=4207000)
        self.assertEqual(detect_batteries(make_probe(files)), [Battery("BAT0", health_percent=96)])

    def test_a_mouses_battery_is_not_the_computers(self):
        self.assertEqual(detect_batteries(make_probe(bat("hidpp_battery_0", scope="Device"))), [])

    def test_an_empty_bay_is_not_a_battery(self):
        self.assertEqual(detect_batteries(make_probe(bat("BAT1", present=0))), [])

    def test_zeros_and_nonsense_are_unknown(self):
        for over in ({"energy_full": 0}, {"energy_full_design": 0}, {"energy_full": "x"}):
            got = detect_batteries(make_probe(bat(cycle_count=0, **over)))
            self.assertEqual((got[0].health_percent, got[0].cycles), (None, None), over)       # many laptops report 0 cycles for "not counted"


class CheckTests(unittest.TestCase):
    def test_no_battery_no_row(self):
        self.assertEqual(rows(), [])

    def test_at_the_limit_passes_and_below_it_warns(self):
        ok, = rows(Battery("BAT0", 80, 300))
        self.assertEqual((ok.id, ok.title, ok.status), ("battery.health:BAT0", "Battery", Status.PASS))
        self.assertEqual((ok.measured, ok.expected), ("80% of design, 300 cycles", "at least 80% of design"))
        low, = rows(Battery("BAT0", 79, 1))
        self.assertEqual((low.status, low.measured), (Status.WARN, "79% of design, 1 cycle"))
        self.assertTrue(low.fix)

    def test_a_new_battery_can_hold_more_than_its_design(self):
        self.assertEqual(rows(Battery("BAT0", 104))[0].status, Status.PASS)

    def test_unreadable_health_is_not_judged(self):
        self.assertEqual(rows(Battery("BAT0"))[0].status, Status.NA)
        r, = rows(Battery("BAT0", cycles=12))
        self.assertEqual((r.status, r.measured), (Status.INFO, "12 cycles"))

    def test_two_batteries_are_told_apart(self):
        self.assertEqual([r.title for r in rows(Battery("BAT0", 90), Battery("BAT1", 70))], ["Battery 1", "Battery 2"])


class LaptopTests(unittest.TestCase):
    def row(self, fixture):
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": tempfile.mkdtemp()}):
            _, found = check(os.path.join(REPO, "tests", "fixtures", fixture))
        return [(r["status"], r["measured"]) for k, r in found.items() if k.startswith("battery.")]

    def test_the_thinkpad(self):
        self.assertEqual(self.row("x1c10dock"), [("pass", "81% of design, 300 cycles")])

    def test_the_macbook(self):
        self.assertEqual(self.row("macbook-air-m1"), [("pass", "96% of design, 20 cycles")])

    def test_the_desktop_has_no_battery_row(self):
        self.assertEqual(self.row("rog-strix-b550-i"), [])


class SnapshotTests(unittest.TestCase):
    def test_other_devices_batteries_and_serial_numbers_stay_out(self):
        files = {**bat(serial_number="4242"), **bat("hid-SERIAL77-battery", scope="Device")}
        dest = tempfile.mkdtemp()
        take_snapshot(dest, probe=make_probe(files), secrets=[])
        base = os.path.join(dest, "fs", SUPPLY.lstrip("/"))
        self.assertEqual(os.listdir(base), ["BAT0"])
        self.assertNotIn("serial_number", os.listdir(os.path.join(base, "BAT0")))


if __name__ == "__main__":
    unittest.main()
