# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Sound page: every sound device, what Linux does with it, and why when it does nothing.
The fixture is a workstation board whose own sound is on USB: Linux leaves its built-in controller
off on purpose, and says so in its log."""
import unittest

from onspec.checks import run_checks
from onspec.detect import detect_all
from onspec.inventory import inventory
from onspec.model import Status
from onspec.pages import finish
from onspec.profiles import ProfileSet
from tests.helpers import make_probe

PCI = "/sys/bus/pci/devices"
CARDS = (" 0 [Audio          ]: USB-Audio - USB Audio\n"
         "                      Generic USB Audio at usb-0000:29:00.3-6, high speed\n"
         " 1 [NVidia         ]: HDA-Intel - HDA NVidia\n"
         "                      HDA NVidia at 0xf4080000 irq 172\n")
LOG = ("snd_hda_intel 0000:41:00.1: enabling device (0000 -> 0002)\n"
       "snd_hda_intel 0000:2e:00.4: Skipping the device on the denylist\n")


def lspci(bus, maker, name):
    return f'{bus} "Audio device" "{maker}" "{name}" -r00 -p00 "" ""\n'


def machine(log=LOG, onboard_driver=None, usb=True):
    files = {
        f"{PCI}/0000:2e:00.4/class": "0x040300\n", f"{PCI}/0000:2e:00.4/vendor": "0x1022\n",
        f"{PCI}/0000:2e:00.4/device": "0x1487\n",
        f"{PCI}/0000:2e:00.4/uevent": f"DRIVER={onboard_driver}\n" if onboard_driver else "PCI_ID=1022:1487\n",
        f"{PCI}/0000:41:00.0/class": "0x030000\n", f"{PCI}/0000:41:00.0/vendor": "0x10de\n",
        f"{PCI}/0000:41:00.0/device": "0x2204\n", f"{PCI}/0000:41:00.0/driver/.keep": "",
        f"{PCI}/0000:41:00.1/class": "0x040300\n", f"{PCI}/0000:41:00.1/vendor": "0x10de\n",
        f"{PCI}/0000:41:00.1/device": "0x1aef\n", f"{PCI}/0000:41:00.1/uevent": "DRIVER=snd_hda_intel\n",
        f"{PCI}/0000:41:00.1/driver/.keep": "", f"{PCI}/0000:41:00.1/sound/card1/id": "NVidia\n",
        "/proc/asound/card1/codec#0": "Codec: Nvidia GPU 9a HDMI/DP\nAddress: 0\n",
        "/proc/asound/cards": CARDS if usb else "".join(CARDS.splitlines(True)[2:]),
    }
    if onboard_driver:
        files[f"{PCI}/0000:2e:00.4/driver/.keep"] = ""
    if usb:
        files["/proc/asound/card0/usbid"] = "0b05:1984\n"
    commands = {"kernel-log": log,
                "lspci-device__0000_2e_00.4": lspci("2e:00.4", "Advanced Micro Devices, Inc. [AMD]",
                                                    "Starship/Matisse HD Audio Controller"),
                "lspci-device__0000_41_00.1": lspci("41:00.1", "NVIDIA Corporation",
                                                    "GA102 High Definition Audio Controller")}
    return detect_all(make_probe(files=files, commands=commands))


def page(hw):
    profiles = ProfileSet([])
    results = run_checks(hw, profiles, set())
    parts = [p for p in finish(inventory(hw, profiles), results) if p.get("page") == "sound"]
    return parts, {r.id: r for r in results}


class DetectTests(unittest.TestCase):
    def test_every_sound_device_is_found(self):
        got = [(s.bus_id, s.bus, s.name, s.driver, s.card, s.skipped) for s in machine().sound]
        self.assertEqual(got, [
            ("0000:2e:00.4", "pci", "AMD Starship/Matisse HD Audio Controller", None, None, True),
            ("0000:41:00.1", "pci", "NVIDIA GA102 High Definition Audio Controller", "snd_hda_intel", "NVidia", False),
            ("card0", "usb", "Generic USB Audio", "USB-Audio", "Audio", False)])
        usb = machine().sound[2]
        self.assertEqual((usb.vendor_id, usb.device_id), ("0b05", "1984"))
        self.assertEqual(machine().sound[1].codec, "Nvidia GPU 9a HDMI/DP")

    def test_a_card_one_step_below_its_controller_is_found(self):
        """A laptop's sound driver hangs the card on a device of its own, under the controller."""
        dev = f"{PCI}/0000:00:1f.3"
        files = {f"{dev}/class": "0x040380\n", f"{dev}/vendor": "0x8086\n", f"{dev}/device": "0x51c8\n",
                 f"{dev}/uevent": "DRIVER=sof-audio-pci-intel-tgl\n", f"{dev}/driver/.keep": "",
                 f"{dev}/skl_hda_dsp_generic/sound/card0/id": "sofhdadsp\n",
                 "/proc/asound/cards": " 0 [sofhdadsp      ]: sof-hda-dsp - sof-hda-dsp\n"
                                       "                      LENOVO-21CC-ThinkPadX1CarbonGen10\n"}
        hw = detect_all(make_probe(files=files))
        self.assertEqual([(s.bus_id, s.driver, s.card) for s in hw.sound],
                         [("0000:00:1f.3", "sof-audio-pci-intel-tgl", "sofhdadsp")])
        _parts, results = page(hw)
        self.assertEqual(results["sound.device:0000:00:1f.3"].status, Status.PASS)

    def test_a_computer_without_sound_devices_has_none(self):
        self.assertEqual(detect_all(make_probe()).sound, [])


class PageTests(unittest.TestCase):
    def test_each_device_has_its_block_on_the_sound_page(self):
        parts, results = page(machine())
        self.assertEqual([(p["title"], p["specs"]) for p in parts], [
            ("Generic USB Audio", ["USB"]),
            ("NVIDIA GA102 High Definition Audio Controller", ["HDMI and DisplayPort sound", "Nvidia GPU 9a HDMI/DP"]),
            ("AMD Starship/Matisse HD Audio Controller", ["PCI"])])           # what works first
        self.assertEqual([p["rows"] for p in parts],
                         [["sound.device:card0"], ["sound.device:0000:41:00.1"], ["sound.device:0000:2e:00.4"]])

    def test_a_device_linux_uses_passes(self):
        _parts, results = page(machine())
        r = results["sound.device:0000:41:00.1"]
        self.assertEqual((r.status, r.measured), (Status.PASS, "in use (snd_hda_intel)"))
        self.assertEqual(results["sound.device:card0"].status, Status.PASS)

    def test_a_controller_linux_leaves_off_on_purpose_says_why_and_is_no_warning(self):
        _parts, results = page(machine())
        r = results["sound.device:0000:2e:00.4"]
        self.assertEqual((r.status, r.measured), (Status.INFO, "left off by Linux"))
        self.assertIn("nothing is connected to it", r.why)
        self.assertIn("Generic USB Audio", r.why)             # where this board's sound is
        self.assertIsNone(r.fix)
        self.assertNotIn("driver missing", (r.brief or "").lower())

    def test_it_is_not_a_missing_driver_on_the_computer_page(self):
        _parts, results = page(machine())
        r = results["platform.drivers"]
        self.assertEqual((r.status, r.measured), (Status.PASS, "none"))

    def test_without_linuxs_word_for_it_a_sound_device_with_no_driver_is_a_warning(self):
        _parts, results = page(machine(log=""))
        r = results["sound.device:0000:2e:00.4"]
        self.assertEqual((r.status, r.measured, r.brief), (Status.WARN, "no driver", "Driver missing"))
        self.assertIn("update the system", r.fix)
        self.assertEqual(results["platform.drivers"].status, Status.PASS)        # said once, on its own page

    def test_the_old_name_for_linuxs_list_is_read_too(self):
        _parts, results = page(machine(log="snd_hda_intel 0000:2e:00.4: Skipping the device on the blacklist\n"))
        self.assertEqual(results["sound.device:0000:2e:00.4"].status, Status.INFO)

    def test_a_driver_with_no_sound_card_is_said(self):
        """The driver took the controller and found nothing on it to play through."""
        _parts, results = page(machine(log="", onboard_driver="snd_hda_intel"))
        r = results["sound.device:0000:2e:00.4"]
        self.assertEqual((r.status, r.measured), (Status.INFO, "driver loaded, no sound card"))

    def test_a_card_on_the_sound_page_is_not_listed_again_under_devices(self):
        _parts, results = page(machine())
        self.assertEqual([i for i in results if i.startswith("devices.sound")], [])

    def test_no_sound_page_without_sound_devices(self):
        hw = detect_all(make_probe())
        parts, results = page(hw)
        self.assertEqual(parts, [])
        self.assertFalse([i for i in results if i.startswith("sound.")])


if __name__ == "__main__":
    unittest.main()
