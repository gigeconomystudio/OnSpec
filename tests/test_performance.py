# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Whether a part runs at its rating: a judgement beside each performance check's status."""
import unittest

from onspec.checks.base import result
from onspec.model import Status
from onspec.performance import is_row, judge


class JudgeTests(unittest.TestCase):
    def test_default_follows_status(self):
        rows = [result("gpu.pcie_link", "t", Status.PASS), result("storage.trim", "t", Status.WARN),
                result("memory.fclk", "t", Status.CANT_VERIFY), result("cpu.boost", "t", Status.INFO),
                result("firmware.bios", "t", Status.PASS), result("network.wifi:w0", "t", Status.INFO)]
        judge(rows)
        self.assertEqual([r.performance for r in rows], ["met", "below", "unread", None, None, None])

    def test_a_judgement_a_check_made_is_kept(self):
        r = result("display.mode:DP-1", "t", Status.INFO, performance="below")
        judge([r])
        self.assertEqual(r.performance, "below")

    def test_a_failing_check_is_below(self):
        r = result("storage.health:nvme0", "t", Status.FAIL)
        judge([r])
        self.assertEqual(r.performance, "below")

    def test_what_is_not_about_performance(self):
        for cid in ("firmware.storage:nvme0", "platform.secure_boot", "devices.usb:1-2", "network.wifi:w0",
                    "network.wwan:wwan0", "network.unused_faster", "gpu.driver", "cpu.cores", "memory.modules"):
            self.assertFalse(is_row(cid), cid)
        for cid in ("memory.speed", "gpu.pcie_link:0000:01:00.0", "cooling.fan:cpu", "network.wired:eth0",
                    "display.mode:DP-1", "storage.trim", "battery.health:BAT0"):
            self.assertTrue(is_row(cid), cid)

    def test_the_judgement_is_in_the_report(self):
        r = result("gpu.rebar", "t", Status.PASS)
        judge([r])
        self.assertEqual(r.to_dict()["performance"], "met")


if __name__ == "__main__":
    unittest.main()
