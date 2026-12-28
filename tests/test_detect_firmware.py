# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Firmware versions: USB devices, fwupd, firmware packages, the kernel log,
wired network adapters and the graphics card's maker."""
import json
import unittest

from onspec.detect.errors import scrub_kernel_log
from onspec.detect.firmware import detect_firmware, model_ids, parse_identity, scrub_fwupd_devices, scrub_packages
from onspec.detect.gpu import detect_gpus
from onspec.detect.network import detect_nics
from tests.helpers import make_probe

USB = "/sys/bus/usb/devices"


def usb(name, vendor, product, cls="00", maker=None, prod=None):
    files = {f"{USB}/{name}/idVendor": vendor + "\n", f"{USB}/{name}/idProduct": product + "\n",
             f"{USB}/{name}/bDeviceClass": cls + "\n", f"{USB}/{name}/serial": "TESTSERIAL0001\n"}
    if maker:
        files[f"{USB}/{name}/manufacturer"] = maker + "\n"
    if prod:
        files[f"{USB}/{name}/product"] = prod + "\n"
    return files


def fwupd(*devices):
    return json.dumps({"Devices": list(devices)})


AUDIOBOX = {"Name": "AudioBox USB 96", "Vendor": "PreSonus Audio Electronics, Inc.", "Version": "1.12",
            "Plugin": "dfu", "Flags": ["updatable", "is-bootloader"], "Serial": "TESTSERIAL0001",
            "InstanceIds": ["USB\\VID_194F&PID_0303"], "Guid": ["a4f18c82-aa87-5b0e-8feb-c514b2641269"]}
DBX = {"Name": "UEFI dbx", "Vendor": "Microsoft", "Version": "20260707", "Plugin": "uefi_dbx",
       "Flags": ["internal", "updatable", "supported"], "InstanceIds": ["UEFI\\CRT_A1B2"]}
READER = {"Name": None, "Vendor": "Genesys", "Version": "2958", "Plugin": "genesys_gl32xx",
          "Flags": ["updatable"],
          "InstanceIds": ["BLOCK\\VEN_05E3&DEV_0764", "BLOCK\\VEN_05E3&DEV_0764&VER_29&CID_43304053"]}
GPIO = {"Name": "GPIO controller", "Plugin": "gpio", "Flags": []}
FWUPD_DEVICES = fwupd(AUDIOBOX, DBX, READER, GPIO)
FWUPD_UPDATES = fwupd({"Name": "UEFI dbx", "Releases": [{"Version": "20261201"}]})


class UsbTests(unittest.TestCase):
    def test_usb_devices_skip_root_hubs_hubs_billboards_and_bluetooth(self):
        files = usb("3-4.2.1.4", "194f", "0303", maker="PreSonus", prod="AudioBox USB 96")
        files |= usb("usb3", "1d6b", "0002", cls="09") | usb("3-4", "2109", "2822", cls="09")
        files |= usb("3-4.2.5", "2109", "8817", cls="11") | usb("1-5", "8087", "0029", cls="e0")
        fw = detect_firmware(make_probe(files=files))
        self.assertEqual([d.usb_id for d in fw.usb], ["194f:0303"])
        self.assertEqual((fw.usb[0].maker, fw.usb[0].product, fw.usb[0].path),
                         ("PreSonus", "AudioBox USB 96", "3-4.2.1.4"))

    def test_the_bluetooth_adapter_is_named_from_the_usb_database(self):
        files = usb("1-5", "8087", "0029", cls="e0")
        lsusb = "Bus 001 Device 002: ID 8087:0029 Intel Corp. AX200 Bluetooth\n"
        fw = detect_firmware(make_probe(files=files, commands={"lsusb-device__8087_0029": lsusb}))
        self.assertEqual((fw.bluetooth_usb_id, fw.bluetooth_adapter), ("8087:0029", "Intel AX200 Bluetooth"))

    def test_the_bluetooth_adapters_own_name_comes_first(self):
        files = usb("1-5", "0bda", "b85b", cls="e0", maker="Realtek", prod="Bluetooth Radio")
        fw = detect_firmware(make_probe(files=files))
        self.assertEqual(fw.bluetooth_adapter, "Realtek Bluetooth Radio")

    def test_no_bluetooth_adapter(self):
        fw = detect_firmware(make_probe(files=usb("3-1", "1b1c", "1b9e")))
        self.assertEqual((fw.bluetooth_usb_id, fw.bluetooth_adapter), (None, None))

    def test_usb_ids_are_lowercase(self):
        fw = detect_firmware(make_probe(files=usb("3-1", "1B1C", "1B9E")))
        self.assertEqual(fw.usb[0].usb_id, "1b1c:1b9e")


class FwupdTests(unittest.TestCase):
    def setUp(self):
        self.fw = detect_firmware(make_probe(commands={"fwupd-devices": FWUPD_DEVICES,
                                                       "fwupd-updates": FWUPD_UPDATES}))

    def find(self, plugin):
        return next(d for d in self.fw.fwupd if d.plugin == plugin)

    def test_fwupd_devices_with_usb_ids_support_and_updates(self):
        box = self.find("dfu")
        self.assertEqual((box.name, box.version, box.usb_id, box.supported, box.update),
                         ("AudioBox USB 96", "1.12", "194f:0303", False, None))
        dbx = self.find("uefi_dbx")
        self.assertEqual((dbx.supported, dbx.update, dbx.usb_id), (True, "20261201", None))
        reader = self.find("genesys_gl32xx")
        self.assertEqual((reader.name, reader.vendor, reader.usb_id), (None, "Genesys", "05e3:0764"))
        self.assertEqual((box.updatable, dbx.updatable), (True, True))

    def test_devices_fwupd_cannot_update_say_so(self):
        tpm = {"Name": "TPM", "Version": "3.95.2.5", "Plugin": "tpm", "Flags": ["internal"]}
        fw = detect_firmware(make_probe(commands={"fwupd-devices": fwupd(tpm)}))
        self.assertIs(fw.fwupd[0].updatable, False)

    def test_fwupd_devices_without_a_version_are_dropped(self):
        self.assertNotIn("gpio", [d.plugin for d in self.fw.fwupd])

    def test_garbled_fwupd_output_is_none(self):
        self.assertIsNone(detect_firmware(make_probe(commands={"fwupd-devices": "not json"})).fwupd)


class PackageTests(unittest.TestCase):
    def test_packages_from_the_repo_database(self):
        text = ("core amd-ucode 20261124-1 [installed]\n"
                "core linux-firmware-intel 20261201-1 [installed: 20261124-1]\n"
                "extra nvidia-utils 620.85.02-2 [installed]\n"
                "core linux-firmware-marvell 20261124-1\n"
                "extra firefox 140.0-1 [installed]\n")
        fw = detect_firmware(make_probe(commands={"pacman-repos": text}))
        self.assertEqual([(p.name, p.installed, p.newest) for p in fw.packages],
                         [("amd-ucode", "20261124-1", "20261124-1"),
                          ("linux-firmware-intel", "20261124-1", "20261201-1"),
                          ("nvidia-utils", "620.85.02-2", "620.85.02-2")])

    def test_a_package_in_two_repos_follows_the_first_like_pacman(self):
        text = ("omarchy nvidia-utils 620.85.02-2 [installed]\n"
                "extra nvidia-utils 620.73.04-1 [installed: 620.85.02-2]\n")
        fw = detect_firmware(make_probe(commands={"pacman-repos": text}))
        self.assertEqual([(p.name, p.installed, p.newest) for p in fw.packages],
                         [("nvidia-utils", "620.85.02-2", "620.85.02-2")])

    def test_missing_tools_mean_none_not_empty(self):
        fw = detect_firmware(make_probe())
        self.assertEqual((fw.usb, fw.fwupd, fw.packages, fw.wifi, fw.bluetooth), (None, None, None, None, None))


class KernelLogTests(unittest.TestCase):
    LOG = ("iwlwifi 0000:06:00.0: loaded firmware version 77.3cda2a2c.0 cc-a0-77.ucode op_mode iwlmvm\n"
           "Bluetooth: hci0: Firmware Version: 193-33.24\n"
           "wlan0: associated with ExampleSSID\n")

    def test_wifi_and_bluetooth_versions_from_the_kernel_log(self):
        fw = detect_firmware(make_probe(commands={"kernel-log": self.LOG}))
        self.assertEqual((fw.wifi, fw.bluetooth), ("77.3cda2a2c.0", "193-33.24"))

    def test_firmware_lines_survive_the_kernel_log_scrub(self):
        kept = scrub_kernel_log(self.LOG)
        self.assertNotIn("ExampleSSID", kept)
        fw = detect_firmware(make_probe(commands={"kernel-log": kept}))
        self.assertEqual((fw.wifi, fw.bluetooth), ("77.3cda2a2c.0", "193-33.24"))


NET = "/sys/class/net"


class BroadcomWifiTests(unittest.TestCase):
    LOG = ("brcmfmac: brcmf_fw_alloc_request: using brcm/brcmfmac4378b1-pcie for chip BCM4378/3\n"
           "brcmfmac: brcmf_c_preinit_dcmds: Firmware: BCM4378/3 wl0: May 13 2023 07:20:48 "
           "version 18.20.383.15.7.8.150 FWID 01-b37727a5\n")

    def test_version_from_the_kernel_log(self):
        fw = detect_firmware(make_probe(commands={"kernel-log": self.LOG}))
        self.assertEqual(fw.wifi, "18.20.383.15.7.8.150 (01-b37727a5)")

    def test_version_survives_the_kernel_log_scrub(self):
        fw = detect_firmware(make_probe(commands={"kernel-log": scrub_kernel_log(self.LOG)}))
        self.assertEqual(fw.wifi, "18.20.383.15.7.8.150 (01-b37727a5)")


class DriverInfoTests(unittest.TestCase):
    """The kernel call OnSpec makes itself, so no package is needed to read a version."""

    def test_the_answer_reads_like_ethtools(self):
        import ctypes
        import struct
        from onspec.ethtool import driver_info

        def answer(_sock, _request, ifreq):
            name, address = struct.unpack("16sP16x", ifreq)
            self.assertEqual(name.rstrip(b"\0"), b"wlan0")
            self.assertEqual(ctypes.string_at(address, 4), struct.pack("=I", 3))
            ctypes.memmove(address + 4, b"brcmfmac\0", 9)
            ctypes.memmove(address + 68, b"01-b37727a5\0", 12)
        self.assertEqual(driver_info("wlan0", answer), "driver: brcmfmac\nfirmware-version: 01-b37727a5\n")

    def test_no_answer_is_none(self):
        from onspec.ethtool import driver_info

        def refuse(*_):
            raise OSError
        self.assertIsNone(driver_info("eth0", refuse))
        self.assertIsNone(driver_info("a-name-too-long-for-linux", refuse))

    def test_a_fixture_never_asks_the_live_kernel(self):
        from unittest import mock
        from onspec import probe
        with mock.patch.dict(probe.READERS, {"ethtool-info": lambda dev: self.fail("asked the kernel")}):
            self.assertIsNone(make_probe().run("ethtool-info", "eth0"))


class BroadcomWithoutAnIdTests(unittest.TestCase):
    def test_a_line_with_no_id_still_gives_the_version(self):
        line = "brcmfmac: brcmf_c_preinit_dcmds: Firmware: BCM4378/3 wl0: May 13 2023 07:20:48 version 18.20.383\n"
        for text in (line, scrub_kernel_log(line)):
            self.assertEqual(detect_firmware(make_probe(commands={"kernel-log": text})).wifi, "18.20.383")


class BillboardTests(unittest.TestCase):
    def release(self, *classes):
        dev = "/sys/bus/usb/devices/3-4.5"
        files = {f"{dev}/idVendor": "291a\n", f"{dev}/idProduct": "8392\n", f"{dev}/bDeviceClass": "00\n",
                 f"{dev}/bcdDevice": "0001\n"}
        files.update({f"{dev}/3-4.5:1.{n}/bInterfaceClass": f"{c}\n" for n, c in enumerate(classes)})
        return detect_firmware(make_probe(files)).usb[0].release

    def test_a_docks_information_chip_doesnt_give_the_docks_version(self):
        self.assertIsNone(self.release("11"))

    def test_the_release_is_also_read_as_plain_numbers(self):
        from onspec.detect.firmware import _release_hex
        self.assertEqual([_release_hex(b) for b in ("0112", "012a", "1002", "", None, "xyz1")],
                         ["1.18", "1.42", "16.2", None, None, None])

    def test_any_other_device_keeps_its_release(self):
        self.assertEqual((self.release("11", "03"), self.release("08"), self.release()), ("0.01", "0.01", "0.01"))


class NicAndGpuTests(unittest.TestCase):
    def test_wired_and_wifi_firmware_from_ethtool(self):
        files = {f"{NET}/enp7s0/device/vendor": "0x8086\n", f"{NET}/enp7s0/device/device": "0x15f3\n",
                 f"{NET}/wlp6s0/device/vendor": "0x8086\n", f"{NET}/wlp6s0/device/device": "0x2723\n",
                 f"{NET}/wlp6s0/wireless/.keep": ""}
        commands = {"ethtool-info__enp7s0": "driver: igc\nversion: 7.3\nfirmware-version: 2.13.0\n",
                    "ethtool-info__wlp6s0": "driver: iwlwifi\nfirmware-version: 77.0\n"}
        nics = {n.name: n for n in detect_nics(make_probe(files=files, commands=commands))}
        self.assertEqual((nics["enp7s0"].firmware, nics["wlp6s0"].firmware), ("2.13.0", "77.0"))

    def test_intel_igc_nvm_word_is_decoded(self):
        # igc reports "<NVM word 5>:<PHY firmware>" in hex; word 0x1057 is NVM 1.57 (as FreeBSD's igc decodes it)
        files = {f"{NET}/enp7s0/device/vendor": "0x8086\n", f"{NET}/enp7s0/device/device": "0x15f3\n"}
        for raw, want in (("1057:8754", "1.57"), ("1094:8770", "1.94"), ("1079:8770", "1.79")):
            text = f"driver: igc\nfirmware-version: {raw}\n"
            nic = detect_nics(make_probe(files=files, commands={"ethtool-info__enp7s0": text}))[0]
            self.assertEqual(nic.firmware, want, raw)

    def test_other_drivers_keep_their_firmware_string(self):
        files = {f"{NET}/enp7s0/device/vendor": "0x10ec\n", f"{NET}/enp7s0/device/device": "0x8125\n"}
        text = "driver: r8169\nfirmware-version: 1057:8754\n"
        nic = detect_nics(make_probe(files=files, commands={"ethtool-info__enp7s0": text}))[0]
        self.assertEqual(nic.firmware, "1057:8754")

    def test_blank_ethtool_firmware_is_none(self):
        files = {f"{NET}/enp7s0/device/vendor": "0x8086\n", f"{NET}/enp7s0/device/device": "0x15f3\n"}
        for text in ("driver: igc\nfirmware-version: \n", "driver: igc\nfirmware-version: N/A\n"):
            nic = detect_nics(make_probe(files=files, commands={"ethtool-info__enp7s0": text}))[0]
            self.assertIsNone(nic.firmware, text)

    def test_gpu_subsystem_id(self):
        dev = "/sys/bus/pci/devices/0000:08:00.0"
        files = {f"{dev}/class": "0x030000\n", f"{dev}/vendor": "0x10de\n", f"{dev}/device": "0x2204\n",
                 f"{dev}/subsystem_vendor": "0x1458\n", f"{dev}/subsystem_device": "0x4041\n"}
        self.assertEqual(detect_gpus(make_probe(files=files))[0].subsystem_id, "1458:4041")


class ScrubTests(unittest.TestCase):
    def test_fwupd_devices_keep_only_what_detectors_read(self):
        out = json.loads(scrub_fwupd_devices(FWUPD_DEVICES))
        text = json.dumps(out)
        for secret in ("TESTSERIAL0001", "CID_", "a4f18c82", "is-bootloader", "CRT_"):
            self.assertNotIn(secret, text)
        self.assertEqual(set(out["Devices"][0]), {"Name", "Vendor", "Version", "Plugin", "Flags", "InstanceIds"})
        fw = detect_firmware(make_probe(commands={"fwupd-devices": json.dumps(out)}))
        self.assertEqual([(d.plugin, d.usb_id, d.supported) for d in fw.fwupd],
                         [("dfu", "194f:0303", False), ("uefi_dbx", None, True),
                          ("genesys_gl32xx", "05e3:0764", False)])

    def test_packages_keep_only_firmware_lines(self):
        text = "core amd-ucode 1-1 [installed]\nextra firefox 140.0-1 [installed]\n"
        self.assertEqual(scrub_packages(text), "core amd-ucode 1-1 [installed]\n")


if __name__ == "__main__":
    unittest.main()


class ReviewFixDetectTests(unittest.TestCase):
    def test_updates_match_by_device_id(self):
        a = {"DeviceId": "aaa", "Name": "Mouse", "Version": "1", "Plugin": "logitech", "Flags": ["updatable"]}
        b = {"DeviceId": "bbb", "Name": "Mouse", "Version": "2", "Plugin": "logitech", "Flags": ["updatable"]}
        ups = fwupd({"DeviceId": "aaa", "Name": "Mouse", "Releases": [{"Version": "2"}]})
        fw = detect_firmware(make_probe(commands={"fwupd-devices": fwupd(a, b), "fwupd-updates": ups}))
        self.assertEqual([d.update for d in fw.fwupd], ["2", None])

    def test_failed_update_query_means_updates_unknown(self):
        fw = detect_firmware(make_probe(commands={"fwupd-devices": fwupd(DBX)}))
        self.assertIs(fw.fwupd[0].updates_known, False)
        fw = detect_firmware(make_probe(commands={"fwupd-devices": fwupd(DBX), "fwupd-updates": FWUPD_UPDATES}))
        self.assertIs(fw.fwupd[0].updates_known, True)

    def test_scrubbed_device_ids_still_pair_updates_with_devices(self):
        from onspec.snapshot import minimise_commands
        a = {"DeviceId": "realid-TESTSERIAL0001", "Name": "Mouse", "Version": "1", "Plugin": "logitech",
             "Flags": ["updatable"]}
        ups = fwupd({"DeviceId": "realid-TESTSERIAL0001", "Name": "Mouse", "Releases": [{"Version": "2"}]})
        out = minimise_commands({"fwupd-devices.txt": fwupd(a), "fwupd-updates.txt": ups})
        self.assertNotIn("TESTSERIAL0001", out["fwupd-devices.txt"] + out["fwupd-updates.txt"])
        fw = detect_firmware(make_probe(commands={"fwupd-devices": out["fwupd-devices.txt"],
                                                  "fwupd-updates": out["fwupd-updates.txt"]}))
        self.assertEqual(fw.fwupd[0].update, "2")

    def test_pacman_runs_in_the_c_locale(self):
        from onspec.probe import COMMANDS
        self.assertEqual(COMMANDS["pacman-repos"]()[:2], ["env", "LC_ALL=C"])

    def test_pci_instance_ids_are_not_usb_ids(self):
        nvme = {"Name": "SSD", "Version": "1", "Plugin": "nvme", "Flags": [], "InstanceIds": ["NVME\\VEN_144D&DEV_A80C"]}
        fw = detect_firmware(make_probe(commands={"fwupd-devices": fwupd(nvme)}))
        self.assertIsNone(fw.fwupd[0].usb_id)


class EthtoolReadTests(unittest.TestCase):
    """Whether ethtool answered, so a missing version isn't blamed on a missing tool."""
    FILES = {"/sys/class/net/eth0/device/vendor": "0x8086\n", "/sys/class/net/eth0/device/device": "0x15f3\n"}

    def nic(self, commands):
        from onspec.detect.network import detect_nics
        return detect_nics(make_probe(files=self.FILES, commands=commands))[0]

    def test_ethtool_answered_without_a_version(self):
        nic = self.nic({"ethtool-info__eth0": "driver: igc\nfirmware-version: \n"})
        self.assertEqual((nic.firmware, nic.ethtool_read), (None, True))

    def test_no_ethtool(self):
        nic = self.nic({})
        self.assertEqual((nic.firmware, nic.ethtool_read), (None, False))


DOCK_HUB = {"Name": "USB3.0 Hub", "Vendor": "Intel", "Version": "38.0", "Plugin": "intel_usb4",
            "Flags": ["updatable"], "InstanceIds": ["TBT-005ade49"]}
RETIMER = {"Name": "USB4 Retimer", "Version": "10.00", "Plugin": "thunderbolt", "Flags": ["updatable"],
           "InstanceIds": ["THUNDERBOLT\\VEN_8087&DEV_15EE", "TBT-808715ee-retimer0-0:1.1"]}


class InstanceIdTests(unittest.TestCase):
    def test_only_model_level_ids_are_kept(self):
        self.assertEqual(model_ids(["TBT-005ade49", "TBT-808715ee-retimer0-0:1.1", "THUNDERBOLT\\VEN_8087&DEV_15EE",
                                    "USB\\VID_06CB&PID_00FC-cfg", "USB\\VID_06CB&PID_00FC&CFG1_3698&CFG2_0",
                                    "USB\\VID_06CB&PID_00FC"]),
                         ("TBT-005ADE49", "THUNDERBOLT\\VEN_8087&DEV_15EE", "USB\\VID_06CB&PID_00FC"))

    def test_model_ids_of_nothing_is_empty(self):
        self.assertEqual(model_ids(None), ())

    def test_detect_fwupd_keeps_instance_ids(self):
        fw = detect_firmware(make_probe(commands={"fwupd-devices": fwupd(DOCK_HUB, RETIMER)}))
        self.assertEqual([d.instance_ids for d in fw.fwupd],
                         [("TBT-005ADE49",), ("THUNDERBOLT\\VEN_8087&DEV_15EE",)])

    def test_scrub_keeps_model_ids_only(self):
        text = scrub_fwupd_devices(fwupd(DOCK_HUB, RETIMER))
        self.assertNotIn("retimer0", text)
        fw = detect_firmware(make_probe(commands={"fwupd-devices": text}))
        self.assertEqual([d.instance_ids for d in fw.fwupd],
                         [("TBT-005ADE49",), ("THUNDERBOLT\\VEN_8087&DEV_15EE",)])


CAPSULE = {"Name": "UEFI Device Firmware", "Vendor": None, "Version": "1.3.16.0", "Plugin": "uefi_capsule",
           "Flags": ["updatable", "supported"], "Guid": ["7e5534a3-2069-414b-90b6-3e365d2ccd09"]}


class CapsuleIdTests(unittest.TestCase):
    def test_a_capsules_firmware_class_guid_is_its_model_id(self):
        fw = detect_firmware(make_probe(commands={"fwupd-devices": fwupd(CAPSULE, AUDIOBOX)}))
        self.assertEqual(fw.fwupd[0].instance_ids, ("7E5534A3-2069-414B-90B6-3E365D2CCD09",))
        self.assertEqual(fw.fwupd[1].instance_ids, ("USB\\VID_194F&PID_0303",))   # other devices' guids stay out

    def test_scrub_keeps_a_capsules_guid(self):
        fw = detect_firmware(make_probe(commands={"fwupd-devices": scrub_fwupd_devices(fwupd(CAPSULE))}))
        self.assertEqual(fw.fwupd[0].instance_ids, ("7E5534A3-2069-414B-90B6-3E365D2CCD09",))


KEYSTEP_REPLY = "F0 7E 7F 06 02 00 20 6B 02 00 08 00 0F 01 00 01 F7\n"


def midi_card(n, usb_id, midi=True):
    files = {f"/proc/asound/card{n}/usbid": usb_id + "\n"}
    if midi:
        files[f"/proc/asound/card{n}/midi0"] = "Arturia KeyStep 32\n"
    return files


class MidiIdentityTests(unittest.TestCase):
    def test_the_keystep_identity_reply_gives_its_version_bytes(self):
        self.assertEqual(parse_identity(KEYSTEP_REPLY), "0F 01 00 01")
        self.assertEqual(parse_identity("F0 7E 7F 06 02 00 20 6B 02 00\n08 00 0F 01 00 01 F7\n"), "0F 01 00 01")
        self.assertEqual(parse_identity("F0 7E 7F 06 02 41 01 02 03 04 0A 0B 0C 0D F7"), "0A 0B 0C 0D")

    def test_anything_but_a_complete_identity_reply_gives_nothing(self):
        for text in (None, "", "F0 7E 7F 06 02 00 20 6B 02 00 08 00 0F 01 F7",
                     "F0 7E 7F 06 02 00 20 6B 02 00 08 00 0F 01 00 01", "F0 43 10 4C 00 00 7E 00 F7", "garbage"):
            self.assertIsNone(parse_identity(text), text)

    def test_only_the_declared_devices_are_asked(self):
        probe = make_probe(files={**midi_card(3, "1c75:0288"), **midi_card(5, "194f:0303")},
                           commands={"midi-identity__hw_3_0_0": KEYSTEP_REPLY,
                                     "midi-identity__hw_5_0_0": "F0 7E 7F 06 02 41 01 02 03 04 0A 0B 0C 0D F7\n"})
        self.assertEqual(detect_firmware(probe, {"1c75:0288"}).midi, {"1c75:0288": "0F 01 00 01"})
        self.assertIsNone(detect_firmware(probe).midi)

    def test_a_declared_device_that_does_not_answer_is_recorded_as_none(self):
        probe = make_probe(files=midi_card(3, "1c75:0288"))
        self.assertEqual(detect_firmware(probe, {"1c75:0288"}).midi, {"1c75:0288": None})

    def test_a_card_without_midi_is_not_asked(self):
        probe = make_probe(files=midi_card(3, "1c75:0288", midi=False), commands={"midi-identity__hw_3_0_0": KEYSTEP_REPLY})
        self.assertEqual(detect_firmware(probe, {"1c75:0288"}).midi, {})

    def test_a_fixture_probe_never_runs_a_command_even_when_called_live(self):
        """Tests make a fixture probe look live (test_newest); it must still never reach real hardware."""
        from unittest import mock
        from onspec.probe import Probe
        probe = make_probe(files=midi_card(3, "1c75:0288"))
        with mock.patch.object(Probe, "live", new_callable=mock.PropertyMock, return_value=True), \
             mock.patch("onspec.probe.subprocess.run", side_effect=AssertionError("ran a real command")) as ran:
            self.assertEqual(detect_firmware(probe, {"1c75:0288"}).midi, {"1c75:0288": None})
        ran.assert_not_called()
