# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Update All's own step: a Realtek USB adapter whose driver didn't find its firmware file."""
import contextlib
import io
import os
import tempfile
import unittest

from onspec import load_firmware
from onspec.checks import run_checks
from onspec.detect import detect_all
from onspec.detect.errors import scrub_kernel_log
from onspec.detect.network import detect_nics, firmware_not_found
from onspec.profiles import ProfileSet, load_profiles
from onspec.suggest import fix_argv
from tests.helpers import make_probe

NET, DRIVER = "/sys/class/net", "/sys/bus/usb/drivers/r8152"
FILE = "rtl_nic/rtl8153b-2.fw"
LOG = ("r8152 1-1.1:1.0: Direct firmware load for rtl_nic/rtl8153b-2.fw failed with error -2\n"
       "r8152 1-1.1:1.0: unable to load firmware patch rtl_nic/rtl8153b-2.fw (-2)\n"
       "r8152 1-1.1:1.0 enu1u1: renamed from eth0\n")
VERSION = "rtl8153b-2 v2 04/27/23"
INSTALL = ["omarchy-pkg-add", "linux-firmware-realtek"]
UNBIND, BIND = ["sudo", "tee", f"{DRIVER}/unbind"], ["sudo", "tee", f"{DRIVER}/bind"]
PROFILES = ProfileSet(load_profiles(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profiles")))


def adapter(iface="enu1u1", interface="1-1.1:1.0"):
    return {f"{NET}/{iface}/device/uevent": "DEVTYPE=usb_interface\nDRIVER=r8152\n",
            f"{NET}/{iface}/device/../idVendor": "0bda\n", f"{NET}/{iface}/device/../idProduct": "8153\n",
            f"{NET}/{iface}/operstate": "down\n", f"{DRIVER}/{interface}/net/{iface}/ifindex": "2\n"}


def ethtool(version=""):
    return f"driver: r8152\nversion: 7.3.0\nfirmware-version: {version}\n"


def probe_with(files=None, log=LOG, version="", **commands):
    return make_probe({**adapter(), **(files or {})},
                      {"kernel-log": log, "ethtool-info__enu1u1": ethtool(version), **commands})


class Computer:
    """Runs the steps against a fixture: the file appears when the package installs, and the adapter
    reports its version only once its driver took it back with the file there."""
    def __init__(self, probe, fails=(), has_file=True):
        self.probe, self.fails, self.has_file, self.steps = probe, fails, has_file, []

    def _write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text)

    def __call__(self, step, text=None):
        self.steps.append((step, text))
        if step in self.fails:
            return 1
        file = f"{self.probe.root}/usr/lib/firmware/{FILE}"
        if step == INSTALL and self.has_file:
            self._write(file, "firmware")
        if step == BIND and self.steps[-2][0] in (UNBIND, BIND) and os.path.exists(file):
            self._write(f"{self.probe.commands_dir}/ethtool-info__enu1u1.txt", ethtool(VERSION))
        return 0


def load(probe, computer):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = load_firmware.run_load(probe, PROFILES, runner=computer, sleep=lambda s: None)
    return code, out.getvalue()


class DetectTests(unittest.TestCase):
    def test_the_missing_file_is_read_from_the_kernel_log(self):
        self.assertEqual(firmware_not_found(LOG), {"1-1.1:1.0": FILE})
        self.assertEqual(detect_nics(probe_with())[0].missing_firmware, FILE)

    def test_only_a_file_that_was_not_found_counts(self):
        self.assertEqual(firmware_not_found(LOG.replace("(-2)", "(-22)")), {})      # there, but refused
        self.assertEqual(firmware_not_found(LOG.replace(FILE, "../../etc/x.fw")), {})
        self.assertEqual(firmware_not_found(None), {})

    def test_an_adapter_that_reports_a_version_is_missing_nothing(self):
        self.assertIsNone(detect_nics(probe_with(version=VERSION))[0].missing_firmware)     # an older log line

    def test_another_adapters_missing_file_is_not_this_ones(self):
        self.assertIsNone(detect_nics(probe_with(log=LOG.replace("1-1.1:", "2-3:")))[0].missing_firmware)

    def test_the_line_survives_the_snapshot_scrub_and_nothing_else_does(self):
        kept = scrub_kernel_log(LOG + "wlan0: associated with ExampleSSID\n")
        self.assertEqual(firmware_not_found(kept), {"1-1.1:1.0": FILE})
        self.assertNotIn("ExampleSSID", kept)
        self.assertEqual(len(kept.splitlines()), 1)


class RowTests(unittest.TestCase):
    def row(self, probe):
        rows = run_checks(detect_all(probe), PROFILES, {})
        return next(r for r in rows if r.id == "firmware.nic:enu1u1")

    def test_a_missing_file_is_an_update_onspec_installs(self):
        r = self.row(probe_with())
        self.assertEqual((r.brief, r.action, r.expected, r.measured, r.link),
                         ("Update available", "load-firmware", "rtl8153b-2.fw", "not loaded", None))
        self.assertIn("linux-firmware-realtek", r.note)
        self.assertIsNone(fix_argv(r.to_dict()))         # nothing left for the agent

    def test_once_loaded_it_is_up_to_date(self):
        r = self.row(probe_with(version=VERSION, **{
            "pacman-repos": "core linux-firmware-realtek 20261124-1 [installed]\n"
                            "core linux-firmware-whence 20261124-1 [installed]\n"}))
        self.assertEqual((r.brief, r.action, r.measured, r.expected),
                         ("Up to date", None, VERSION, "linux-firmware-realtek 20261124-1"))


class LoadTests(unittest.TestCase):
    def test_installs_the_package_restarts_the_adapter_and_checks(self):
        probe = probe_with()
        computer = Computer(probe)
        code, out = load(probe, computer)
        self.assertEqual(code, 0, out)
        self.assertEqual(computer.steps, [(INSTALL, None), (UNBIND, "1-1.1:1.0"), (BIND, "1-1.1:1.0")])
        self.assertIn(f"now running {VERSION}", out)

    def test_a_file_already_there_only_needs_the_restart(self):
        for end in ("", ".zst", ".xz"):
            probe = probe_with({f"/usr/lib/firmware/{FILE}{end}": "firmware"})
            computer = Computer(probe)
            load(probe, computer)
            self.assertEqual([step for step, _ in computer.steps], [UNBIND, BIND], end)

    def test_a_failed_install_touches_nothing_else(self):
        computer = Computer(probe := probe_with(), fails=(INSTALL,))
        code, out = load(probe, computer)
        self.assertEqual((code, len(computer.steps)), (1, 1))
        self.assertIn("nothing else was changed", out)

    def test_a_package_without_the_file_leaves_the_adapter_alone(self):
        computer = Computer(probe := probe_with(), has_file=False)
        code, out = load(probe, computer)
        self.assertEqual((code, len(computer.steps)), (1, 1))
        self.assertIn("nothing to load", out)

    def test_a_failed_restart_says_how_to_finish(self):
        for fails, steps in (((UNBIND,), [INSTALL, UNBIND]), ((BIND,), [INSTALL, UNBIND, BIND, BIND])):
            computer = Computer(probe := probe_with(), fails=fails)
            code, out = load(probe, computer)
            self.assertEqual((code, [s for s, _ in computer.steps]), (1, steps))
            self.assertIn("plug it back in", out)

    def test_a_version_that_never_shows_is_not_called_done(self):
        probe = probe_with()
        code, out = load(probe, lambda step, text=None, c=Computer(probe): 0 if step == BIND else c(step, text))
        self.assertEqual(code, 1)
        self.assertIn("doesn't report it yet", out)

    def test_nothing_missing_runs_nothing(self):
        computer = Computer(probe := probe_with(version=VERSION))
        code, _ = load(probe, computer)
        self.assertEqual((code, computer.steps), (0, []))

    def test_a_step_gets_its_text_on_standard_input(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "bind")
            self.assertEqual(load_firmware._run(["tee", path], "1-1.1:1.0"), 0)
            with open(path) as f:
                self.assertEqual(f.read(), "1-1.1:1.0")
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(load_firmware._run(["onspec-no-such-program"]), 127)


if __name__ == "__main__":
    unittest.main()
