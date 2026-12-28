# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Each part is listed once, on the page it belongs to: a USB sound device on Sound, and a server
board's remote-management display chip under Devices, not beside the graphics cards."""
import os
import unittest

from onspec.checks import run_checks
from onspec.detect import detect_all
from onspec.model import Firmware, Hardware, Part, SoundDevice, UsbDevice
from onspec.profiles import ProfileSet, load_profiles
from tests import REPO
from tests.helpers import make_probe
from tests.test_model_names import profiles as folder

PCI = "/sys/bus/pci/devices"
BOX = '''schema = 1
kind = "device"
name = "PreSonus AudioBox USB 96"
[match]
usb = ["194f:0303"]
'''


def rows(hw, profiles=None):
    return {r.id: r for r in run_checks(hw, profiles or ProfileSet([]), set())}


class UsbSoundTests(unittest.TestCase):
    HW = dict(sound=[SoundDevice("card4", "usb", "AudioBox USB 96", "194f", "0303", "USB-Audio", "U96")],
              parts=[Part("usb", "AudioBox USB 96", usb_id="194f:0303", driver="snd-usb-audio", release="1.12"),
                     Part("usb", "A mouse", usb_id="046d:c084", driver="usbhid", release="7.03")])

    def test_a_usb_sound_device_is_on_the_sound_page_only(self):
        got = rows(Hardware(**self.HW))
        self.assertIn("sound.device:card4", got)
        self.assertNotIn("devices.usb:194f:0303", got)
        self.assertIn("devices.usb:046d:c084", got)                 # the rest of USB stays under Devices

    def test_its_sound_row_carries_what_the_devices_row_said(self):
        row = rows(Hardware(**self.HW))["sound.device:card4"]
        self.assertEqual(row.measured, "in use (USB-Audio), release 1.12")

    def test_its_sound_row_has_its_profiles_name(self):
        named = ProfileSet(load_profiles(folder({"device/usb/194f/0303.toml": BOX})))
        self.assertEqual(rows(Hardware(**self.HW), named)["sound.device:card4"].title,
                         "PreSonus AudioBox USB 96: used by Linux")

    def test_a_version_the_firmware_page_cant_read_yet_is_not_replaced_by_the_usb_release(self):
        """A keyboard whose firmware is asked over MIDI: until it answers, there is no number to show.
        Its USB release number is not its firmware's version, and the Devices row never showed it."""
        hw = Hardware(sound=[SoundDevice("card3", "usb", "Arturia KeyStep 32", "1c75", "0288", "USB-Audio", "K32")],
                      parts=[Part("usb", "Arturia KeyStep 32", usb_id="1c75:0288", driver="snd-usb-audio", release="2.00")],
                      firmware=Firmware(usb=[UsbDevice("3-4.2", "1c75", "0288", "Arturia", "Arturia KeyStep 32", "2.00")], fwupd=[]))
        shipped = ProfileSet(load_profiles(os.path.join(REPO, "profiles")))
        got = rows(hw, shipped)
        self.assertEqual(got["firmware.usb:1c75:0288"].measured, "not read yet")
        self.assertEqual((got["sound.device:card3"].title, got["sound.device:card3"].measured),
                         ("Arturia KeyStep: used by Linux", "in use (USB-Audio)"))

    def test_a_usb_device_that_is_no_sound_card_is_untouched(self):
        hw = Hardware(sound=[], parts=self.HW["parts"])
        self.assertIn("devices.usb:194f:0303", rows(hw))


class ManagementDisplayTests(unittest.TestCase):
    """A server board's management controller has a display output of its own, for a remote console."""
    FILES = {f"{PCI}/0000:28:00.0/class": "0x030000\n", f"{PCI}/0000:28:00.0/vendor": "0x1a03\n",
             f"{PCI}/0000:28:00.0/device": "0x2000\n", f"{PCI}/0000:28:00.0/uevent": "DRIVER=ast\n",
             f"{PCI}/0000:41:00.0/class": "0x030000\n", f"{PCI}/0000:41:00.0/vendor": "0x10de\n",
             f"{PCI}/0000:41:00.0/device": "0x2204\n"}
    COMMANDS = {"lspci-device__0000_28_00.0":
                '28:00.0 "VGA compatible controller" "ASPEED Technology, Inc." "ASPEED Graphics Family" -r52 "" ""\n'}

    def setUp(self):
        self.hw = detect_all(make_probe(files=self.FILES, commands=self.COMMANDS))

    def test_it_is_not_a_graphics_card(self):
        self.assertEqual([g.bus_id for g in self.hw.gpus], ["0000:41:00.0"])

    def test_it_is_listed_under_devices_with_its_driver(self):
        [part] = [p for p in self.hw.parts if p.kind == "management_display"]
        self.assertEqual((part.name, part.driver), ("ASPEED Technology, Inc. ASPEED Graphics Family", "ast"))
        got = rows(self.hw)
        row = got["devices.management_display"]
        self.assertEqual(row.title, "Remote management display: ASPEED Technology, Inc. ASPEED Graphics Family")
        self.assertIn("ast driver", row.measured)
        self.assertIn("remote", row.why)

    def test_no_graphics_rows_are_written_for_it(self):
        self.assertEqual([i for i in rows(self.hw) if "28:00.0" in i], [])

    def test_a_computer_without_one_lists_none(self):
        files = {k: v for k, v in self.FILES.items() if "28:00.0" not in k}
        self.assertEqual([p for p in detect_all(make_probe(files=files)).parts if p.kind == "management_display"], [])


if __name__ == "__main__":
    unittest.main()
