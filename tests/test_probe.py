# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import unittest

from onspec import probe as probe_mod
from onspec.probe import Probe, fixture_name
from tests.helpers import make_probe


class ProbeTests(unittest.TestCase):
    def test_read_from_fixture(self):
        p = make_probe({"/proc/cpuinfo": "x"})
        self.assertEqual(p.read("/proc/cpuinfo"), "x")
        self.assertIsNone(p.read("/proc/missing"))

    def test_glob_strips_root(self):
        p = make_probe({"/sys/class/hwmon/hwmon0/name": "a",
                        "/sys/class/hwmon/hwmon1/name": "b"})
        self.assertEqual(p.glob("/sys/class/hwmon/hwmon*/name"),
                         ["/sys/class/hwmon/hwmon0/name",
                          "/sys/class/hwmon/hwmon1/name"])

    def test_run_reads_command_fixture(self):
        p = make_probe(commands={"iw-link__wlp6s0": "Connected"})
        self.assertEqual(p.run("iw-link", "wlp6s0"), "Connected")
        self.assertIsNone(p.run("iw-link", "wlan9"))

    def test_live_run_missing_binary_returns_none(self):
        probe_mod.COMMANDS["nope"] = lambda: ["onspec-definitely-missing-binary"]
        self.addCleanup(probe_mod.COMMANDS.pop, "nope")
        self.assertIsNone(Probe().run("nope"))

    def test_live_run_survives_non_utf8_output(self):
        probe_mod.COMMANDS["bytes"] = lambda: ["python3", "-c",
                                               "import sys; sys.stdout.buffer.write(b'\\xff ok')"]
        self.addCleanup(probe_mod.COMMANDS.pop, "bytes")
        self.assertIn("ok", Probe().run("bytes"))

    def test_fixture_name(self):
        self.assertEqual(fixture_name("udisks-smart", ("/org/x/drives/A B",)),
                         "udisks-smart___org_x_drives_A_B.txt")

    def test_fixture_pci_parent(self):
        p = make_probe({"/sys/bus/pci/devices/0000:08:00.0/parent":
                        "/sys/devices/pci0000:00/0000:00:03.1"})
        self.assertEqual(p.pci_parent("/sys/bus/pci/devices/0000:08:00.0"),
                         "/sys/devices/pci0000:00/0000:00:03.1")
        self.assertIsNone(p.pci_parent("/sys/bus/pci/devices/0000:09:00.0"))


class EmptyDirectoryTests(unittest.TestCase):
    def test_empty_directories_survive_git(self):
        """git drops empty directories, so a snapshot keeps a placeholder in each."""
        import os
        import tempfile
        from onspec.probe import Probe, RecordingProbe
        from tests.helpers import make_probe
        inner = make_probe(files={"/sys/class/net/wlan0/operstate": "up\n"})
        os.makedirs(os.path.join(inner.root, "sys/class/net/wlan0/wireless"))
        rec = RecordingProbe(inner)
        self.assertTrue(rec.exists("/sys/class/net/wlan0/wireless"))
        with tempfile.TemporaryDirectory() as dest:
            rec.write(dest)
            kept = os.path.join(dest, "fs/sys/class/net/wlan0/wireless")
            self.assertEqual(os.listdir(kept), [".keep"])
            replay = Probe(root=os.path.join(dest, "fs"), commands_dir=os.path.join(dest, "cmd"))
            self.assertEqual(replay.glob("/sys/class/net/wlan0/wireless/*"), [])


if __name__ == "__main__":
    unittest.main()
