# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Devices tile: every part with no rating to compare is still listed."""
import os
import tempfile
import unittest
from unittest import mock

from onspec.checks import devices
from onspec.detect.parts import detect_parts
from onspec.model import Firmware, Hardware, Nic, Part, Platform, Status
from onspec.profiles import ProfileSet, load_profiles
from onspec.snapshot import take_snapshot
from tests import REPO
from tests.helpers import make_probe

INPUT, USB = "/sys/class/input", "/sys/bus/usb/devices"
PROFILES = ProfileSet(load_profiles(os.path.join(REPO, "profiles")))


def device(n, name, bus, properties="0", caps=False):
    files = {f"{INPUT}/input{n}/name": name + "\n", f"{INPUT}/input{n}/id/bustype": bus + "\n",
             f"{INPUT}/input{n}/properties": properties + "\n"}
    if caps:
        files[f"{INPUT}/input{n}/input{n}::capslock/brightness"] = "0\n"
    return files


def chip(path, compatible, driver=None):
    return {f"/sys/bus/{path}/uevent": (f"DRIVER={driver}\n" if driver else "")
            + f"OF_COMPATIBLE_0={compatible}\nOF_COMPATIBLE_N=1\n"}


def usb(port, ident, maker="", product="", cls="00"):
    vendor, model = ident.split(":")
    return {f"{USB}/{port}/idVendor": vendor + "\n", f"{USB}/{port}/idProduct": model + "\n",
            f"{USB}/{port}/bDeviceClass": cls + "\n", f"{USB}/{port}/manufacturer": maker + "\n",
            f"{USB}/{port}/product": product + "\n"}


def found(files, **commands):
    return detect_parts(make_probe(files, commands))


def rows(parts, **hw):
    return {r.id: r for r in devices.checks(Hardware(parts=parts, **hw), PROFILES, {})}


class DetectTests(unittest.TestCase):
    def test_an_empty_computer_lists_nothing(self):
        self.assertEqual(found({}), [])
        self.assertEqual(rows([]), {})

    def test_the_built_in_keyboard_trackpad_and_touchscreen(self):
        got = found({**device(0, "Apple SPI Keyboard", "001c", caps=True), **device(1, "Apple SPI Trackpad", "001c", "85"),
                     **device(2, "Apple SPI Trackpad Force Click", "001c"), **device(3, "ELAN Touchscreen", "0018", "2")})
        self.assertEqual([(p.kind, p.name) for p in got],
                         [("keyboard", "Apple SPI Keyboard"), ("trackpad", "Apple SPI Trackpad"),
                          ("touchscreen", "ELAN Touchscreen")])

    def test_a_bluetooth_devices_name_is_never_read_or_kept(self):
        files = {**device(0, "AT Translated Set 2 keyboard", "0011", caps=True),
                 **device(5, "Sam Example's Keyboard", "0005", caps=True),
                 "/sys/class/bluetooth/hci0/device/uevent": "DRIVER=btusb\n",
                 "/sys/class/bluetooth/hci0:11/uevent": "DEVTYPE=link\n"}
        got = found(files)
        self.assertEqual([(p.kind, p.name) for p in got],
                         [("keyboard", "AT Translated Set 2 keyboard"), ("bluetooth", None)])
        with tempfile.TemporaryDirectory() as dest:
            take_snapshot(dest, make_probe(files), secrets=())
            for here, _, names in os.walk(dest):
                for name in names:
                    with open(os.path.join(here, name), "rb") as f:
                        self.assertNotIn(b"Sam Example", f.read(), name)

    def test_a_macs_chips_go_by_what_they_do(self):
        got = found({**chip("i2c/devices/1-0031", "ti,tas5770l", "tas2770"), **chip("i2c/devices/2-0034", "ti,tas5770l", "tas2770"),
                     **chip("i2c/devices/2-0048", "cirrus,cs42l83", "cs42l83"), **chip("i2c/devices/0-0038", "apple,cd321x", "tps6598x"),
                     **chip("spi/devices/spi1.0", "apple,mesa-fingerprint"),
                     **chip("platform/devices/22a000000.isp", "apple,t8103-isp", "apple-isp"),
                     **chip("platform/devices/audio.2.auto", "apple,t8103-aop-audio", "snd_soc_apple_aop")})
        self.assertEqual({p.kind: p.driver for p in got},
                         {"speakers": "tas2770", "headphones": "cs42l83", "fingerprint": None, "camera": "apple-isp",
                          "microphones": "snd_soc_apple_aop"})
        self.assertEqual(len(got), 5)          # two amplifiers, one pair of speakers

    def test_a_usb_camera_is_one_part_however_many_streams_it_has(self):
        video = "/sys/class/video4linux"
        files = {}
        for n, driver, index in ((0, "uvcvideo", 0), (1, "uvcvideo", 1), (10, "apple-scaler", 0)):
            files.update({f"{video}/video{n}/name": "Integrated Camera\n", f"{video}/video{n}/index": f"{index}\n",
                          f"{video}/video{n}/device/uevent": f"DRIVER={driver}\n"})
        self.assertEqual([(p.kind, p.name) for p in found(files)], [("camera", "Integrated Camera")])

    def test_sound_cards_without_another_row(self):
        cards = (" 0 [PCH            ]: HDA-Intel - HDA Intel PCH\n                      HDA Intel PCH at 0x603f270000 irq 180\n"
                 " 1 [DDJFLX10       ]: USB-Audio - DDJ-FLX10\n                      AlphaTheta at usb-1, high speed\n")
        self.assertEqual([(p.kind, p.name) for p in found({"/proc/asound/cards": cards})], [("sound", "HDA Intel PCH")])

    def test_usb_c_ports_and_how_many_are_in_use(self):
        got = found({"/sys/class/typec/port0/data_role": "[host] device\n", "/sys/class/typec/port1/data_role": "host [device]\n",
                     "/sys/class/typec/port0-partner/uevent": "\n"})
        self.assertEqual([(p.kind, p.count, p.used) for p in got], [("usb_c", 2, 1)])

    def test_a_pci_bluetooth_adapter_is_named_by_the_pci_database(self):
        got = found({"/sys/class/bluetooth/hci0/device/uevent": "DRIVER=hci_bcm4377\nPCI_SLOT_NAME=0000:01:00.1\n"},
                    **{"lspci-device__0000_01_00.1": '01:00.1 "Network controller" "Broadcom Inc. and subsidiaries" '
                                                     '"BRCM4378 Bluetooth Controller" -r03 "Apple Inc." "Device 4378"\n'})
        self.assertEqual([p.name for p in got], ["Broadcom BRCM4378 Bluetooth Controller"])


class RowTests(unittest.TestCase):
    def test_usb_parts_hubs_included_but_not_root_hubs_or_bluetooth(self):
        got = found({**usb("usb1", "1d6b:0002", "Linux", "xHCI Host Controller", "09"),
                     **usb("1-1", "2109:2817", "VIA Labs, Inc.", "USB2.0 Hub", "09"),
                     **usb("1-1.5", "291a:8365", "Anker Innovations Limited", "Anker USB-C Hub Device", "11"),
                     **usb("1-2", "8087:0029", cls="e0"), **usb("1-3", "046d:c52b"), **usb("1-4", "046d:c52b")})
        r = rows(got)
        self.assertEqual({k: (v.title, v.measured) for k, v in r.items()},
                         {"devices.usb:2109:2817": ("VIA Labs USB 2.0 hub", "connected"),
                          "devices.usb:291a:8365": ("Anker 543 USB-C Hub (6-in-1, Slim)", "connected"),
                          "devices.usb:046d:c52b": ("USB device 046d:c52b", "2 connected")})

    def test_hubs_and_nameless_dock_chips_fold_into_one_line(self):
        parts = [Part("hub", "USB2.0 Hub", "hub", "05e3:0608"),             # a hub at work: nothing to say of it
                 Part("hub", "Broken Hub", None, "05e3:0609"),              # no driver: that is worth a row
                 Part("usb", "VIA Labs USB Billboard Device", None, "2109:8817", billboard=True),
                 Part("usb", "Anker USB-C Hub Device", None, "291a:8392", billboard=True),      # a dock OnSpec knows
                 Part("usb", "A mouse", "usbhid", "046d:c52b"), Part("keyboard", driver="atkbd")]
        self.assertEqual([r.fold for r in rows(parts).values()], ["hubs", None, "hubs", None, None, None])

    def test_a_dock_chip_is_recognized_when_found(self):
        got = found({**usb("1-1.5", "2109:8817", "VIA Labs, Inc.", "USB Billboard Device", "11"), **usb("1-3", "046d:c52b"),
                     f"{USB}/1-1.5/1-1.5:1.0/bInterfaceClass": "11\n", f"{USB}/1-3/1-3:1.0/bInterfaceClass": "03\n"})
        self.assertEqual([(p.usb_id, p.billboard) for p in got], [("2109:8817", True), ("046d:c52b", False)])

    def test_a_usb_network_adapter_stays_on_the_network_page(self):
        part = Part("usb", "Realtek USB LAN", "usb", "0bda:8153")
        self.assertEqual(rows([part], nics=[Nic("enu1", "wired", "usb", "0bda", "8153")]), {})

    def test_rows_are_information_and_a_missing_driver_is_said(self):
        r = rows([Part("fingerprint"), Part("camera", "Front", "uvcvideo"), Part("camera", "Back", "uvcvideo"),
                  Part("bluetooth", driver="btusb")], firmware=Firmware(bluetooth_adapter="Intel AX200 Bluetooth"))
        self.assertEqual({v.status for v in r.values()}, {Status.INFO})
        self.assertEqual({k: (v.title, v.measured) for k, v in r.items()},
                         {"devices.fingerprint": ("Fingerprint reader", "no driver"),
                          "devices.camera:1": ("Camera 1: Front", "uvcvideo driver"),
                          "devices.camera:2": ("Camera 2: Back", "uvcvideo driver"),
                          "devices.bluetooth": ("Bluetooth: Intel AX200 Bluetooth", "btusb driver")})
        self.assertIn("can't be used", r["devices.fingerprint"].why)
        self.assertEqual(r["devices.fingerprint"].brief, "4 listed")

    def test_a_drivers_version_is_its_own_or_the_kernels(self):
        isp = "/sys/bus/platform/devices/22a000000.isp"
        cases = (({}, "firmware 13.5.0, apple-isp driver, Linux 7.3.0", True),
                 ({f"{isp}/driver/module/version": "2.1\n"}, "firmware 13.5.0, apple-isp driver 2.1", False),
                 ({f"{isp}/driver/module/taint": "OE\n"}, "firmware 13.5.0, apple-isp driver", False))   # built outside Linux
        for files, measured, kernels in cases:
            parts = found({**chip("platform/devices/22a000000.isp", "apple,t8103-isp", "apple-isp"), **files})
            r = rows(parts, platform=Platform(kernel="7.3.0-11-1-ARCH"), firmware=Firmware(apple={"camera": "13.5.0"}))
            self.assertEqual(r["devices.camera"].measured, measured)
            self.assertEqual("7.3.0-11-1-ARCH" in r["devices.camera"].why, kernels)

    def test_a_usb_device_names_its_release_and_every_driver(self):
        files = {**usb("1-2", "2b73:0041", product="Deck"), f"{USB}/1-2/bcdDevice": "0114\n",
                 f"{USB}/1-2:1.0/uevent": "DRIVER=snd-usb-audio\n", f"{USB}/1-2:1.1/uevent": "DRIVER=snd-usb-audio\n",
                 f"{USB}/1-2:1.5/uevent": "DRIVER=usbhid\n",
                 **usb("1-1", "2109:2817", cls="09"), f"{USB}/1-1/bcdDevice": "00a4\n", f"{USB}/1-1:1.0/uevent": "DRIVER=hub\n"}
        r = rows(found(files), platform=Platform(kernel="7.3.0"))
        self.assertEqual(r["devices.usb:2b73:0041"].measured, "release 1.14, snd-usb-audio + usbhid driver, Linux 7.3.0")
        self.assertEqual(r["devices.usb:2109:2817"].measured, "release 00a4, hub driver, Linux 7.3.0")

    def test_a_version_is_the_one_the_firmware_page_gives(self):
        from onspec.checks import firmware
        part = Part("usb", "Mouse", "usbhid", "1b1c:1b9e", release="1.12")
        for said, shown in (("1.18", "firmware 1.18, usbhid driver"), ("USB release 1.12", "release 1.12, usbhid driver"),
                            ("with BIOS 4304", "usbhid driver"), ("not read yet", "usbhid driver")):
            row = firmware.result("firmware.usb:1b1c:1b9e", "Mouse", Status.INFO, measured=said)
            with mock.patch.object(firmware, "_usb", return_value=([row], set())):
                self.assertEqual(rows([part])["devices.usb:1b1c:1b9e"].measured, shown)

    def test_the_real_driver_of_a_keyboard_and_a_sound_card(self):
        got = found({**device(0, "Keys", "0011", caps=True), f"{INPUT}/input0/device/uevent": "DRIVER=atkbd\n",
                     **device(1, "Pad", "001c", "5"), f"{INPUT}/input1/device/uevent": "DRIVER=magicmouse\nHID_ID=001C:0:0\n",
                     "/proc/asound/cards": " 1 [PCH            ]: HDA-Intel - HDA Intel PCH\n",
                     "/sys/class/sound/card1/device/uevent": "DRIVER=snd_hda_intel\n"})
        self.assertEqual([p.driver for p in got], ["atkbd", "hid-magicmouse", "snd_hda_intel"])

    def test_every_kind_has_a_title(self):
        from onspec.detect.parts import DEVICE_TREE
        self.assertLessEqual({kind for _, kind in DEVICE_TREE}, set(devices.TITLES))


if __name__ == "__main__":
    unittest.main()
