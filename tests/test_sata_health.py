# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A SATA drive's health, from what udisks2 already publishes about it (no root, no extra call)."""
import json
import unittest

from onspec.checks import run_checks
from onspec.detect import detect_all
from onspec.model import Status
from onspec.profiles import ProfileSet
from tests.helpers import make_probe

ATA = "org.freedesktop.UDisks2.Drive.Ata"
PATH = "/org/freedesktop/UDisks2/drives/WDC_WUH722424ALE604_X"


def v(t, d):
    return {"type": t, "data": d}


def machine(ata=None, listed=True, **changes):
    smart = {"SmartSupported": v("b", True), "SmartEnabled": v("b", True), "SmartUpdated": v("t", 1798411541),
             "SmartFailing": v("b", False), "SmartPowerOnSeconds": v("t", 439200),
             "SmartTemperature": v("d", 298.0), "SmartNumAttributesFailing": v("i", 0),
             "SmartNumBadSectors": v("x", 0)}
    smart.update({k: v("x", val) if not isinstance(val, bool) else v("b", val) for k, val in changes.items()})
    objs = {PATH: {"org.freedesktop.UDisks2.Drive": {"Model": v("s", "WDC  WUH722424ALE604")}},
            "/org/freedesktop/UDisks2/block_devices/sda": {"org.freedesktop.UDisks2.Block": {
                "Drive": v("o", PATH), "Device": v("ay", list(b"/dev/sda\0"))}}}
    if ata is not False:
        objs[PATH][ATA] = smart
    files = {"/sys/block/sda/queue/rotational": "1\n", "/sys/block/sda/device/model": "WDC  WUH722424AL\n",
             "/sys/block/sda/device/rev": "WHA2\n", "/sys/block/sda/removable": "0\n",
             "/sys/block/sda/size": "46875541504\n"}
    commands = {"udisks-objects": json.dumps({"type": "a{oa{sa{sv}}}", "data": [objs]})} if listed else {}
    hw = detect_all(make_probe(files=files, commands=commands))
    results = {r.id: r for r in run_checks(hw, ProfileSet([]), set())}
    return hw.drives[0], results["storage.health:sda"]


class SataHealthTests(unittest.TestCase):
    def test_a_healthy_hard_disk_passes_and_says_what_was_read(self):
        d, r = machine()
        self.assertEqual((r.status, r.measured), (Status.PASS, "no failure reported, 0 bad sectors, 5 days powered on"))
        self.assertEqual(d.ata, {"failing": False, "bad_sectors": 0, "failing_attributes": 0,
                                 "power_on_seconds": 439200, "temp_k": 298.0})

    def test_it_carries_its_whole_model_name(self):
        """The kernel's name for a SATA drive stops at sixteen letters."""
        d, r = machine()
        self.assertEqual(d.model, "WDC WUH722424ALE604")
        self.assertIn("WDC WUH722424ALE604", r.title)

    def test_a_drive_that_says_it_is_failing_fails(self):
        _d, r = machine(SmartFailing=True)
        self.assertEqual((r.status, r.brief), (Status.FAIL, "Failing"))
        self.assertIn("Back up", r.fix)

    def test_bad_sectors_are_a_warning(self):
        _d, r = machine(SmartNumBadSectors=8)
        self.assertEqual((r.status, r.brief), (Status.WARN, "8 bad sectors"))
        self.assertIn("backups", r.fix)

    def test_a_reading_not_taken_yet_is_said_plainly(self):
        _d, r = machine(SmartUpdated=0)
        self.assertEqual(r.status, Status.CANT_VERIFY)
        self.assertIn("not been read yet", r.why)
        self.assertNotIn("udisks2 not running", r.why)

    def test_a_drive_with_health_reporting_switched_off_says_so(self):
        _d, r = machine(SmartEnabled=False)
        self.assertEqual(r.status, Status.CANT_VERIFY)
        self.assertIn("switched off", r.why)

    def test_without_udisks_the_old_answer_stands(self):
        d, r = machine(listed=False)
        self.assertEqual((d.ata, d.model, r.status), (None, "WDC  WUH722424AL", Status.CANT_VERIFY))


if __name__ == "__main__":
    unittest.main()
