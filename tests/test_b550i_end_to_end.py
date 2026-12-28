# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""End to end on a sanitized snapshot of a desktop (Ryzen 9 5900X, ROG STRIX
B550-I, RTX 3090, 64 GB DDR4-3600, Odyssey Neo G8, 990 PRO 4TB)."""
import datetime
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from onspec.cli import main
from tests import REPO

FIXTURE = os.path.join(REPO, "tests", "fixtures", "rog-strix-b550-i")
CPU_NOTE = ("Above the CPU's guaranteed memory speed (3200 MT/s), within the kit's "
            "rating (3600 MT/s). If the computer crashes or freezes, try the CPU's guaranteed speed first.")


def check(fixture):
    out = io.StringIO()
    with redirect_stdout(out):
        code = main(["check", "--json", "--fixture", fixture])
    assert code == 0
    report = json.loads(out.getvalue())
    return report, {r["id"]: r for r in report["results"]}


class DesktopTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onspec-e2e-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp})
        patcher.start()
        self.addCleanup(patcher.stop)
        today = mock.patch("onspec.checks.firmware.today", lambda: datetime.date(2026, 12, 20))
        today.start()
        self.addCleanup(today.stop)

    def status(self, results, cid):
        return results[cid]["status"]

    def test_desktop_report(self):
        report, r = check(FIXTURE)
        self.assertEqual(self.status(r, "memory.speed"), "pass")
        self.assertEqual(r["memory.speed"]["note"], CPU_NOTE)
        # ZenSMU was not installed when the fixture was captured
        self.assertEqual(self.status(r, "memory.fclk"), "cant_verify")
        for cid in ("gpu.pcie_link", "gpu.rebar", "gpu.power_limit", "cpu.boost",
                    "cpu.freq_driver", "cpu.cstates", "platform.uefi", "storage.health:nvme0",
                    "storage.link:nvme0", "storage.trim", "memory.slots", "display.plugged_in",
                    "errors.cpu_memory", "errors.pcie", "errors.pcie_corrected", "errors.drive", "errors.graphics", "platform.drivers",
                    "firmware.cpu", "firmware.wifi", "firmware.bluetooth", "firmware.gpu_boot:0000:08:00.0",
                    "firmware.fwupd:uefi-dbx"):
            self.assertEqual(self.status(r, cid), "pass", cid)
        self.assertEqual(self.status(r, "display.mode:HDMI-A-1"), "info")
        self.assertIn("240", r["display.mode:HDMI-A-1"]["note"])
        self.assertEqual(self.status(r, "display.checklist:SAM:71ec:black_level"), "cant_verify")
        self.assertEqual(self.status(r, "network.unused_faster"), "info")
        self.assertEqual(self.status(r, "cooling.fans_stopped"), "info")
        self.assertIn("unconfirmed", r["cooling.fans_stopped"]["note"])
        self.assertEqual(report["bar"], {"warn": 0, "fail": 0})
        self.assertEqual({p["kind"] for p in report["profiles"]},
                         {"cpu", "board", "memory", "gpu", "display", "storage", "network", "device"})

    def test_rows_the_robot_watches_follow_their_profiles(self):
        """The daily watch may raise these versions on main by itself: their rows are judged against
        whatever the profile says now, so a newer release never breaks the tests it must pass."""
        import tomllib
        _, r = check(FIXTURE)
        for cid, profile, fact, installed in (
                ("firmware.bios", "board/asustek-computer-inc/rog-strix-b550-i-gaming.toml", "latest_bios", "4304"),
                ("firmware.storage:nvme0", "storage/sa/samsung-ssd-990-pro-4tb.toml", "latest_firmware", "8B2QJXD7")):
            with open(os.path.join(REPO, "profiles", profile), "rb") as f:
                newest = str(tomllib.load(f)["facts"][fact]["value"])
            self.assertIn(newest, r[cid]["expected"], cid)
            self.assertEqual((r[cid]["status"], r[cid]["brief"]),
                             ("pass", "Up to date") if newest == installed else ("info", "Update available"), cid)

    def test_desktop_firmware(self):
        _, r = check(FIXTURE)
        vbios = r["firmware.vbios:0000:08:00.0"]
        self.assertEqual((vbios["status"], vbios["brief"], vbios["expected"]),
                         ("info", "Update available", "F3 (94.02.59.00.B6)"))
        box = r["firmware.usb:194f:0303"]
        self.assertEqual((box["status"], box["measured"]), ("info", "1.12"))
        self.assertIn("unconfirmed", box["note"])
        self.assertIn("MIDI Control Center", r["firmware.usb:1c75:0288"]["fix"])
        self.assertIn("board's maker", r["firmware.nic:enp7s0"]["fix"])

    def test_black_level_confirmed_passes(self):
        cid = "display.checklist:SAM:71ec:black_level"
        with redirect_stdout(io.StringIO()):
            main(["confirm", cid])
        _, r = check(FIXTURE)
        self.assertEqual(self.status(r, cid), "pass")

    def test_pbo_left_on_in_the_bios(self):
        fixture = os.path.join(self.tmp, "rog-strix-b550-i")
        shutil.copytree(FIXTURE, fixture)
        with open(os.path.join(fixture, "cmd", "zensmu-limits.txt"), "w") as f:
            json.dump({"active_limits": {"ppt_w": 1000.0}, "status": {"scalar": 10.0, "fused": {"tdp_w": 105}}}, f)
        report, r = check(fixture)
        self.assertEqual(self.status(r, "cpu.power_limits"), "warn")
        self.assertIn("XFR Enhancement", r["cpu.power_limits"]["fix"])
        self.assertEqual(report["bar"], {"warn": 1, "fail": 0})

    def test_desktop_bios_reset_scenario(self):
        fixture = os.path.join(self.tmp, "rog-strix-b550-i")
        shutil.copytree(FIXTURE, fixture)
        path = os.path.join(fixture, "cmd", "udevadm-dmi.txt")
        with open(path) as f:
            text = f.read()
        self.assertEqual(text.count("CONFIGURED_SPEED_MTS=3600"), 2)
        with open(path, "w") as f:
            f.write(text.replace("CONFIGURED_SPEED_MTS=3600", "CONFIGURED_SPEED_MTS=2133"))
        report, r = check(fixture)
        self.assertEqual(self.status(r, "memory.speed"), "warn")
        self.assertIn("D.O.C.P.", r["memory.speed"]["fix"])
        self.assertEqual(report["bar"]["warn"], 1)


if __name__ == "__main__":
    unittest.main()
