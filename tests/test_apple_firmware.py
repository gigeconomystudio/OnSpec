# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Where each part of an Apple Silicon Mac gets its firmware: every row says how, or that nothing can be done."""
import unittest
from unittest import mock

from onspec import bluetooth
from onspec.checks import devices, firmware
from onspec.detect.firmware import detect_packages
from onspec.detect.parts import detect_parts
from onspec.model import Board, Cpu, Drive, Firmware, FirmwarePackage, Hardware, Nic, Part, PciLink, Status
from onspec.profiles import Fact, Profile, ProfileSet
from onspec.suggest import fix_argv
from tests.helpers import make_probe

RUNNING = "aura 1.0.0b18-gbddf4541 / U-Boot 2026.07-g84382f65f672-dirty"
AURA, NEWER = "1.0.0b18.r20261203-2", "1.0.0b23.3.r20270102-1"


def mac(running=RUNNING, installed=AURA, newest=None, vendor="Apple", packages=None, **kw):
    if packages is None:
        packages = [FirmwarePackage("aura", installed, newest or installed)]
    return Hardware(cpu=Cpu(vendor=vendor), board=Board("Apple Inc.", "J313", running),
                    firmware=Firmware(packages=packages, **kw.pop("firmware", {})), **kw)


def rows(hw, profiles=()):
    return {r.id: r for r in firmware.checks(hw, ProfileSet(list(profiles)), {})}


class BootLoaderTests(unittest.TestCase):
    def test_the_newest_the_system_offers_is_up_to_date(self):
        r = rows(mac())["firmware.bios"]
        self.assertEqual((r.status, r.brief, r.measured, r.expected, r.action),
                         (Status.PASS, "Up to date", RUNNING, f"aura {AURA}", None))
        self.assertIn("test releases", r.note)

    def test_a_newer_package_is_installed_by_update_all(self):
        r = rows(mac(newest=NEWER))["firmware.bios"]
        self.assertEqual((r.brief, r.expected, r.action), ("Update available", NEWER, "update-system"))
        self.assertIn("charger", r.fix)

    def test_an_installed_one_that_has_not_started_needs_a_restart(self):
        r = rows(mac(installed=NEWER))["firmware.bios"]
        self.assertEqual((r.status, r.brief, r.fix), (Status.INFO, "Restart to finish", "Restart the computer."))
        self.assertIsNone(fix_argv(r.to_dict()))
        self.assertEqual(rows(mac("aura 1.0.0b23.3 / U-Boot 2026.07", installed=NEWER))["firmware.bios"].brief, "Up to date")
        self.assertEqual(rows(mac("aura 1.0.0b23 / U-Boot 2026.07", installed=NEWER))["firmware.bios"].brief,
                         "Restart to finish")

    def test_another_boot_loader_is_not_told_to_restart(self):
        r = rows(mac("U-Boot 2026.07", packages=[FirmwarePackage("m1n1", "1.6-1", "1.6-1")]))["firmware.bios"]
        self.assertEqual((r.brief, r.expected), ("Up to date", "m1n1 1.6-1"))

    def test_without_its_package_it_is_not_judged(self):
        self.assertEqual(rows(mac(packages=[]))["firmware.bios"].brief, "Not checked")

    def test_its_packages_are_read(self):
        got = detect_packages(make_probe(commands={"pacman-repos": f"omarchy aura {AURA} [installed]\nomarchy aurora-audio 4-1 [installed]\n"}))
        self.assertEqual([p.name for p in got], ["aura"])


class ApplesOwnPartsTests(unittest.TestCase):
    WIFI = Nic("wlan0", "wifi", "pci", "14e4", "4425", firmware="01-b37727a5")
    DRIVE = Drive("nvme0", "nvme", "APPLE SSD AP1024Q", "561.100.", PciLink())

    def test_wifi_and_bluetooth_say_there_is_nothing_to_do(self):
        r = rows(mac(nics=[self.WIFI], parts=[Part("bluetooth", "Broadcom BRCM4378", "hci_bcm4377",
                                                         firmware="004.001.252 build 3351")]))
        self.assertEqual([(r[k].measured, r[k].brief) for k in ("firmware.wifi", "firmware.bluetooth")],
                         [("01-b37727a5", "No update for Linux"), ("004.001.252 build 3351", "No update for Linux")])
        self.assertIsNone(fix_argv(r["firmware.wifi"].to_dict()))      # nothing for an agent to find

    def test_a_drive_that_gives_no_version_says_why(self):
        r = rows(mac(drives=[Drive("nvme0", "nvme", "APPLE SSD AP1024Q", None, PciLink())]))["firmware.storage:nvme0"]
        self.assertEqual(r.measured, "not read yet")

    def test_the_built_in_drive_is_updated_from_macos(self):
        r = rows(mac(drives=[self.DRIVE]))["firmware.storage:nvme0"]
        self.assertEqual((r.status, r.brief, r.measured), (Status.INFO, "Comes with macOS", "561.100."))
        self.assertTrue(r.source.startswith("https://support.apple.com/"))

    def test_a_drive_known_to_be_damaged_by_its_firmware_still_fails(self):
        bad = Profile("p", "storage", "Drive", {"model": ["APPLE SSD AP1024Q"]},
                      {"bad_firmware": Fact("bad_firmware", ["561.100."], "claimed", "https://example.com")})
        self.assertEqual(rows(mac(drives=[self.DRIVE]), [bad])["firmware.storage:nvme0"].status, Status.FAIL)

    def test_an_intel_macs_parts_keep_their_usual_rows(self):
        r = rows(mac(vendor="GenuineIntel", packages=[], nics=[self.WIFI], drives=[self.DRIVE],
                     parts=[Part("bluetooth", "x", "btusb")]))
        self.assertEqual((r["firmware.wifi"].brief, r["firmware.storage:nvme0"].brief), ("Not checked", "Not checked"))
        self.assertNotIn("firmware.bluetooth", r)


class BluetoothVersionTests(unittest.TestCase):
    REPLY = bytes.fromhex("040e0c01011000" "0c174d0c0f00fc81")

    def test_broadcoms_reply_is_decoded(self):
        self.assertEqual(bluetooth.version(self.REPLY), "004.001.252 build 3351")

    def test_errors_other_makers_and_other_packets_are_none(self):
        failed, intel = bytearray(self.REPLY), bytearray(self.REPLY)
        failed[6], intel[11] = 1, 2
        for packet in (bytes(failed), bytes(intel), self.REPLY[:9], b"\x04\x0f" + self.REPLY[2:]):
            self.assertIsNone(bluetooth.version(packet))

    # A Python built without Bluetooth, as on GitHub's runners, lacks these two.
    @mock.patch.multiple("onspec.bluetooth.socket", create=True, AF_BLUETOOTH=31, BTPROTO_HCI=1)
    def test_it_sends_only_the_read_and_takes_silence_as_no_version(self):
        s = mock.MagicMock()
        s.__enter__.return_value = s
        s.recv.return_value = self.REPLY
        self.assertEqual(bluetooth.chip_version("hci0", lambda *_: s), "004.001.252 build 3351")
        s.send.assert_called_once_with(b"\x01\x01\x10\x00")
        s.recv.side_effect = TimeoutError
        self.assertIsNone(bluetooth.chip_version("hci0", lambda *_: s))
        s.send.side_effect = OSError                                   # Bluetooth is off
        self.assertIsNone(bluetooth.chip_version("hci0", lambda *_: s))

    def test_a_python_without_bluetooth_reads_no_version(self):
        with mock.patch.object(bluetooth, "socket", mock.Mock(spec=["socket", "SOCK_RAW"])):
            self.assertIsNone(bluetooth.chip_version("hci0"))

    def test_only_a_macs_chip_is_asked(self):
        for driver, expected in (("hci_bcm4377", "1.2.3"), ("btusb", None)):
            probe = make_probe({"/sys/class/bluetooth/hci0/device/uevent": f"DRIVER={driver}\n"},
                               commands={"bluetooth-version__hci0": "1.2.3"})
            self.assertEqual(detect_parts(probe)[0].firmware, expected)


class TouchIdTests(unittest.TestCase):
    SENSOR = {"/sys/bus/spi/devices/spi1.0/uevent": "OF_COMPATIBLE_0=apple,mesa-fingerprint\n",
              "/sys/bus/platform/devices/242400000.sep/uevent": "OF_COMPATIBLE_0=apple,sep\n"}

    def row(self, state):
        files = {**self.SENSOR, **({"/run/omarchy-mac/touchid": state} if state else {})}
        found = {r.id: r for r in devices.checks(Hardware(parts=detect_parts(make_probe(files))), ProfileSet([]), {})}
        self.assertEqual(found["devices.fingerprint"].measured, found["devices.secure_enclave"].measured)
        return found["devices.fingerprint"]

    def test_what_omarchy_recorded_is_said(self):
        self.assertEqual([self.row(s).measured for s in ("unsupported:m1-family\n", "available\n", "ready\n")],
                         ["not supported yet", "not set up", "ready"])
        self.assertIsNone(self.row("unsupported:m1-family\n").fix)
        self.assertIn("omarchy-setup-security-fingerprint", self.row("available\n").fix)

    def test_an_unknown_or_missing_record_falls_back_to_the_driver(self):
        for state in (None, "failed\n", "not a state $(id)\n"):
            self.assertEqual(self.row(state).measured, "no driver", state)


class HubTests(unittest.TestCase):
    def test_a_hubs_firmware_advice_shows_where_it_has_no_firmware_row(self):
        hub = Profile("p", "device", "Hub", {"usb": ["2109:2817"]}, fixes={"firmware": "Ask its maker."})
        part = Part("hub", "Hub", "usb", "2109:2817")
        r = devices.checks(Hardware(parts=[part]), ProfileSet([hub]), {})[0]
        self.assertEqual((r.title, r.note), ("Hub", "Ask its maker."))


if __name__ == "__main__":
    unittest.main()
