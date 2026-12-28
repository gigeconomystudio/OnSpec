# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The per-boot change log: what counts as a change, and that it survives trouble."""
import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from onspec import history
from onspec.model import (Board, CheckResult, Dimm, Drive, Gpu, Hardware, Platform, Status)

NOW = "2026-12-20T08:00:00+00:00"


def computer(boot, mts=3600, bios="3802", kernel="7.3.6", driver="590", drives=("990 PRO",), gpus=True):
    return Hardware(
        board=Board(bios_version=bios), platform=Platform(boot_id=boot, kernel=kernel),
        dimms=[Dimm(configured_mts=mts)] if mts else [],
        drives=[Drive(name=f"nvme{i}", kind="nvme", model=m) for i, m in enumerate(drives)],
        gpus=[Gpu(bus_id="a", name="RTX 3090", driver_version=driver)] if gpus else [])


def speed(status, measured):
    return CheckResult("memory.speed", "memory", "Memory runs at its rated speed", status, measured=measured)


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onspec-history-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.file = os.path.join(self.tmp, "onspec", "boots.json")

    def boot(self, hw, *results):
        return history.record_boot(hw, list(results), NOW)

    def changes(self, entry):
        return [(c["label"], c["from"], c["to"], c["state"]) for c in entry["changes"]]

    def test_reading_creates_nothing(self):
        self.assertEqual(history.load_boots(), [])
        self.assertFalse(os.path.exists(os.path.dirname(self.file)))

    def test_one_entry_per_boot_newest_first(self):
        first = self.boot(computer("a"))
        self.assertTrue(first["first"])
        self.assertEqual(first["changes"], [])
        self.assertIsNone(self.boot(computer("a", mts=2133)))
        second = self.boot(computer("b"))
        self.assertEqual((second["first"], second["changes"], second["kernel"], second["gpu_driver"]),
                         (False, [], "7.3.6", "590"))
        self.assertEqual([b["boot_id"] for b in history.load_boots()], ["b", "a"])
        self.assertEqual(len(history.load_boots(1)), 1)

    def test_no_boot_id_is_not_logged(self):
        self.assertIsNone(self.boot(computer(None)))

    def test_bios_update_that_resets_the_memory(self):
        self.boot(computer("a"), speed(Status.PASS, "3600 MT/s"))
        entry = self.boot(computer("b", mts=2133, bios="4304"), speed(Status.WARN, "2133 MT/s"))
        self.assertEqual(self.changes(entry), [("Memory speed", "3600 MT/s", "2133 MT/s", "below"),
                                               ("BIOS", "3802", "4304", None)])
        self.assertEqual(entry["cause"], ["BIOS 3802 → 4304"])
        headline, body = history.notification(entry)
        self.assertIn("below spec", headline)
        self.assertIn("Memory speed: 3600 MT/s → 2133 MT/s", body)
        self.assertIn("Likely cause: BIOS 3802 → 4304", body)
        fixed = self.boot(computer("c", bios="4304"), speed(Status.PASS, "3600 MT/s"))
        self.assertEqual(self.changes(fixed), [("Memory speed", "2133 MT/s", "3600 MT/s", "on")])
        self.assertEqual(fixed["cause"], [])
        self.assertIn("back on spec", history.notification(fixed)[0])

    def test_a_kernel_update_alone_is_logged_quietly(self):
        self.boot(computer("a"), speed(Status.PASS, "x"))
        entry = self.boot(computer("b", kernel="7.3.7"), speed(Status.PASS, "x"))
        self.assertEqual(self.changes(entry), [("Kernel", "7.3.6", "7.3.7", None)])
        self.assertEqual(entry["cause"], [])
        self.assertIsNone(history.notification(entry))

    def test_a_result_with_no_logged_value_is_still_a_change(self):
        def errors(status, measured):
            return CheckResult("errors.graphics", "errors", "Graphics card", status, measured=measured)
        self.boot(computer("a"), errors(Status.PASS, "none"))
        entry = self.boot(computer("b", driver="600"), errors(Status.WARN, "2 graphics"))
        self.assertEqual(self.changes(entry)[0], ("Graphics card errors", "none", "2 graphics", "below"))
        self.assertEqual(entry["cause"], ["Graphics driver 590 → 600"])

    def test_unread_values_and_results_are_carried_not_changed(self):
        self.boot(computer("a"), speed(Status.PASS, "3600 MT/s"))
        blind = self.boot(computer("b", mts=None, bios=None, drives=(), gpus=False), speed(Status.CANT_VERIFY, None))
        self.assertEqual(blind["changes"], [])
        self.assertEqual(self.boot(computer("c"), speed(Status.PASS, "3600 MT/s"))["changes"], [])
        entry = self.boot(computer("d", mts=2133), speed(Status.WARN, "2133 MT/s"))
        self.assertEqual(self.changes(entry), [("Memory speed", "3600 MT/s", "2133 MT/s", "below")])

    def test_a_check_that_is_new_or_about_temperature_is_not_a_change(self):
        hot = CheckResult("cooling.cpu_temp", "cooling", "CPU temperature", Status.PASS, measured="50 °C")
        self.boot(computer("a"), hot)
        hot = CheckResult("cooling.cpu_temp", "cooling", "CPU temperature", Status.WARN, measured="95 °C")
        self.assertEqual(self.boot(computer("b"), hot, speed(Status.WARN, "x"))["changes"], [])

    def test_parts_added_and_removed(self):
        self.boot(computer("a"))
        entry = self.boot(computer("b", drives=("990 PRO", "870 EVO")))
        self.assertEqual(self.changes(entry), [("Drive", None, "870 EVO", None)])
        entry = self.boot(computer("c", drives=("870 EVO",)))
        self.assertEqual(self.changes(entry), [("Drive", "990 PRO", None, None)])
        self.assertEqual(self.boot(computer("d", drives=("870 EVO",)))["changes"], [])

    def test_a_damaged_log_is_set_aside(self):
        for text in ("{nope", "[]", '{"boots": 3}', '{"boots": [1], "values": {}, "results": {}}'):
            os.makedirs(os.path.dirname(self.file), exist_ok=True)
            with open(self.file, "w") as f:
                f.write(text)
            self.assertEqual(history.load_boots(), [], text)
            self.assertTrue(self.boot(computer("a"))["first"], text)
            with open(self.file + ".bad") as f:
                self.assertEqual(f.read(), text)

    def test_two_checks_at_once_log_one_entry(self):
        self.boot(computer("a"))
        got, gate = [], threading.Barrier(6)

        def run():
            gate.wait()
            got.append(self.boot(computer("b")))
        threads = [threading.Thread(target=run) for _ in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len([e for e in got if e]), 1)
        self.assertEqual(len(history.load_boots()), 2)

    def test_the_file_is_private(self):
        self.boot(computer("a"))
        self.assertEqual(os.stat(self.file).st_mode & 0o077, 0)
        with open(self.file) as f:
            json.load(f)


if __name__ == "__main__":
    unittest.main()
