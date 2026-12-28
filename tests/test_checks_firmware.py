# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Firmware tile: one row per part, judged by its profile, fwupd's catalog
or the package database."""
import datetime
import unittest
from unittest import mock

from onspec.checks import run_checks
from onspec.checks.base import COMMUNITY
from onspec.model import (Board, Cpu, Display, Drive, Firmware, FirmwarePackage, FwupdDevice, Gpu, Hardware, Nic,
                          Platform, Status, UsbDevice)
from onspec.profiles import Fact, Profile, ProfileSet

URL = "https://example.invalid/support"
TODAY = datetime.date(2026, 12, 20)
RECENT = datetime.date(2026, 12, 19)
GPU_BUS = "0000:08:00.0"
RYZEN = Cpu(vendor="AuthenticAMD", family=25, model=33, name="AMD Ryzen 9 5900X 12-Core Processor")


def latest(value, key="latest_firmware", checked=RECENT, label=None, status="claimed", confirmations=1):
    return {key: Fact(key, value, status, URL if status == "claimed" else "a forum", confirmations, checked, label)}


def profile(kind, match, facts=None, fixes=None, name="Part"):
    return Profile(f"{kind}.toml", kind, name, match, facts=facts or {}, fixes=fixes or {})


def pkg(name, installed, newest=None):
    return FirmwarePackage(name, installed, newest or installed)


def rows(hw, profiles=()):
    return {r.id: r for r in run_checks(hw, ProfileSet(list(profiles)), set()) if r.category == "firmware"}


def row(hw, cid, profiles=()):
    found = rows(hw, profiles)
    assert cid in found, (cid, sorted(found))
    return found[cid]


def gpu(**kw):
    base = dict(bus_id=GPU_BUS, vendor_id="10de", device_id="2204", name="NVIDIA GeForce RTX 3090",
                driver_version="620.85.02", vbios="94.02.59.00.5B", subsystem_id="1458:4041")
    return Gpu(**(base | kw))


class FirmwareTestCase(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("onspec.checks.firmware.today", lambda: TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)


class BiosTests(FirmwareTestCase):
    def bios(self, version, value="4304", checked=RECENT):
        board = profile("board", {"vendor": "V", "name": "N"}, latest(value, "latest_bios", checked))
        return row(Hardware(board=Board("V", "N", version)), "firmware.bios", [board])

    def test_bios_on_the_newest_version_passes(self):
        r = self.bios("4304")
        self.assertEqual((r.status, r.measured, r.expected, r.source), (Status.PASS, "4304", "4304", URL))
        self.assertEqual(self.bios("4400").status, Status.PASS)          # newer than the profile knows

    def test_older_bios_is_an_update(self):
        r = self.bios("3607")
        self.assertEqual((r.status, r.brief, r.expected), (Status.INFO, "Update available", "4304"))
        self.assertIn("resets your BIOS settings", r.fix)
        self.assertEqual(self.bios("F16b", "F17").brief, "Update available")

    def test_bios_record_older_than_90_days_asks_for_a_recheck(self):
        r = self.bios("4304", checked=datetime.date(2026, 9, 1))
        self.assertEqual((r.status, r.brief), (Status.INFO, "Recheck"))
        self.assertIn("2026-09-01", r.note)
        self.assertEqual(self.bios("4304", checked=datetime.date(2026, 9, 21)).status, Status.PASS)   # 90 days

    def test_bios_without_a_profile_is_not_checked(self):
        r = row(Hardware(board=Board("V", "N", "1.0")), "firmware.bios")
        self.assertEqual((r.status, r.measured, r.brief), (Status.INFO, "1.0", "Not checked"))
        self.assertIn("can't tell", r.why)

    def test_bios_unknown_is_not_applicable(self):
        self.assertEqual(row(Hardware(), "firmware.bios").status, Status.NA)


class CardTests(FirmwareTestCase):
    CARD = profile("gpu", {"pci": ["10de:2204"], "subsystem": ["1458:4041"]},
                   latest("94.02.59.00.B6", label="F3"), {"firmware": "Use Gigabyte's updater."}, name="AORUS")

    def test_vbios_behind_the_card_profile(self):
        r = row(Hardware(gpus=[gpu()]), f"firmware.vbios:{GPU_BUS}", [self.CARD])
        self.assertEqual((r.status, r.brief, r.expected, r.measured),
                         (Status.INFO, "Update available", "F3 (94.02.59.00.B6)", "94.02.59.00.5B"))
        self.assertIn("don't compare", r.note)
        self.assertEqual(r.title, "AORUS (on the card)")
        self.assertEqual(r.fix, "Use Gigabyte's updater.")

    def test_vbios_on_the_newest_passes(self):
        r = row(Hardware(gpus=[gpu(vbios="94.02.59.00.B6")]), f"firmware.vbios:{GPU_BUS}", [self.CARD])
        self.assertEqual(r.status, Status.PASS)

    def test_vbios_without_a_card_profile_is_not_checked(self):
        r = row(Hardware(gpus=[gpu()]), f"firmware.vbios:{GPU_BUS}")
        self.assertEqual((r.status, r.measured), (Status.INFO, "94.02.59.00.5B"))
        self.assertEqual(r.fix, "Compare with the card maker's support page.")
        self.assertEqual(r.title, "NVIDIA GeForce RTX 3090 (on the card)")

    def test_nvidia_boot_firmware_follows_nvidia_utils(self):
        cid = f"firmware.gpu_boot:{GPU_BUS}"
        current = Firmware(packages=[pkg("nvidia-utils", "620.85.02-2")])
        behind = Firmware(packages=[pkg("nvidia-utils", "620.85.02-2", "620.90.01-1")])
        self.assertEqual(row(Hardware(gpus=[gpu()], firmware=current), cid).status, Status.PASS)
        r = row(Hardware(gpus=[gpu()], firmware=behind), cid)
        self.assertEqual((r.status, r.brief, r.measured, r.expected),
                         (Status.INFO, "Update available", "620.85.02", "620.90.01-1"))

    def test_other_graphics_follow_linux_firmware(self):
        amd = gpu(vendor_id="1002", device_id="73bf", name="Radeon", driver_version=None, vbios=None)
        r = row(Hardware(gpus=[amd], firmware=Firmware(packages=[pkg("linux-firmware-amdgpu", "1", "2")])),
                f"firmware.gpu_boot:{GPU_BUS}")
        self.assertEqual(r.brief, "Update available")


class PackageRowTests(FirmwareTestCase):
    def test_microcode_package_current_passes(self):
        r = row(Hardware(cpu=RYZEN, firmware=Firmware(packages=[pkg("amd-ucode", "20261124-1")])), "firmware.cpu")
        self.assertEqual((r.status, r.measured), (Status.PASS, "20261124-1"))
        self.assertEqual(r.title, "AMD Ryzen 9 5900X 12-Core Processor microcode")

    def test_microcode_package_behind_is_an_update(self):
        hw = Hardware(cpu=RYZEN, firmware=Firmware(packages=[pkg("amd-ucode", "20261124-1", "20261201-1")]))
        self.assertEqual(row(hw, "firmware.cpu").brief, "Update available")

    def test_intel_microcode_linux_knows_is_old_warns(self):
        intel = Cpu(vendor="GenuineIntel", family=6, model=183, name="Intel Core i7")
        hw = Hardware(cpu=intel, platform=Platform(old_microcode=True),
                      firmware=Firmware(packages=[pkg("intel-ucode", "1")]))
        r = row(hw, "firmware.cpu")
        self.assertEqual(r.status, Status.WARN)
        self.assertIn("intel-ucode", r.fix)

    def test_no_package_database_means_not_checked(self):
        r = row(Hardware(cpu=RYZEN), "firmware.cpu")
        self.assertEqual((r.status, r.measured, r.brief), (Status.INFO, "couldn't be read", "Not checked"))

    def test_missing_microcode_package_is_not_checked(self):
        r = row(Hardware(cpu=RYZEN, firmware=Firmware(packages=[])), "firmware.cpu")
        self.assertEqual((r.status, r.measured), (Status.INFO, "not installed"))

    def test_wifi_and_bluetooth_follow_linux_firmware(self):
        wifi = Nic(name="wlp6s0", kind="wifi", bus="pci", vendor_id="8086", device_id="2723")
        fw = Firmware(wifi="77.3cda2a2c.0", bluetooth="193-33.24",
                      packages=[pkg("linux-firmware", "1"), pkg("linux-firmware-intel", "1", "2")])
        found = rows(Hardware(nics=[wifi], firmware=fw))
        self.assertEqual((found["firmware.wifi"].brief, found["firmware.wifi"].measured),
                         ("Update available", "77.3cda2a2c.0"))
        self.assertEqual(found["firmware.bluetooth"].brief, "Update available")
        fw.packages = [pkg("linux-firmware", "1"), pkg("linux-firmware-intel", "2")]
        found = rows(Hardware(nics=[wifi], firmware=fw))
        self.assertEqual((found["firmware.wifi"].status, found["firmware.bluetooth"].status), (Status.PASS, Status.PASS))

    def test_wifi_shows_the_firmware_the_driver_reports(self):
        def measured(reported, logged):
            wifi = Nic(name="wlan0", kind="wifi", bus="pci", vendor_id="14e4", device_id="4425", firmware=reported)
            return rows(Hardware(nics=[wifi], firmware=Firmware(wifi=logged)))["firmware.wifi"].measured
        full = "18.20.383.15.7.8.150 (01-b37727a5)"
        self.assertEqual(measured("01-b37727a5", full), full)              # the same firmware: the log says more
        self.assertEqual(measured("77.3cda2a2c.0 cc-a0-77.ucode", "77.3cda2a2c.0"), "77.3cda2a2c.0")
        self.assertEqual(measured("01-b37727a5", None), "01-b37727a5")     # the log can't be read
        self.assertEqual(measured("01-00000000", full), "01-00000000")     # they differ: the driver's is current
        self.assertEqual(measured(None, full), full)
        self.assertEqual(measured("01-b37727a5", "18.20.383"), "18.20.383")   # a log line without the ID
        self.assertEqual(measured("78.0", "77.0"), "78.0")
        self.assertEqual(measured(None, None), "couldn't be read")

    def test_no_wifi_adapter_no_wifi_row(self):
        self.assertNotIn("firmware.wifi", rows(Hardware(firmware=Firmware(wifi="77"))))
        self.assertNotIn("firmware.bluetooth", rows(Hardware(firmware=Firmware())))

    def test_a_package_newer_than_its_repo_is_current(self):
        hw = Hardware(cpu=RYZEN, firmware=Firmware(packages=[pkg("amd-ucode", "20261201-1", "20261124-1")]))
        self.assertEqual(row(hw, "firmware.cpu").status, Status.PASS)


def drive(fw="8B2QJXD7"):
    return Drive(name="nvme0", kind="nvme", model="Samsung SSD 990 PRO 4TB", firmware=fw)


def ssd(**facts):
    out = {}
    for key, value in facts.items():
        out |= latest(value, key, checked=RECENT if key.startswith("latest_") else None)
    return profile("storage", {"model": ["Samsung SSD 990 PRO 4TB"]}, out, name="990 PRO")


class DriveTests(FirmwareTestCase):
    def test_drive_on_the_newest_passes(self):
        r = row(Hardware(drives=[drive()]), "firmware.storage:nvme0", [ssd(latest_firmware="8B2QJXD7")])
        self.assertEqual((r.status, r.title), (Status.PASS, "Samsung SSD 990 PRO 4TB"))

    def test_bad_drive_firmware_fails(self):
        r = row(Hardware(drives=[drive()]), "firmware.storage:nvme0",
                [ssd(bad_firmware=["8B2QJXD7"], latest_firmware="9B2QJXD7")])
        self.assertEqual((r.status, r.why, r.fix), (Status.FAIL, "This firmware version is known to damage the drive.",
                                                    "Update the drive's firmware now."))

    def test_newer_drive_firmware_is_an_update(self):
        r = row(Hardware(drives=[drive()]), "firmware.storage:nvme0", [ssd(latest_firmware="9B2QJXD7")])
        self.assertEqual((r.status, r.brief, r.expected), (Status.INFO, "Update available", "9B2QJXD7"))

    def test_drive_without_a_profile_is_not_checked(self):
        r = row(Hardware(drives=[drive()]), "firmware.storage:nvme0")
        self.assertEqual((r.status, r.measured), (Status.INFO, "8B2QJXD7"))


AUDIOBOX = UsbDevice("3-4.2.1.4", "194f", "0303", "PreSonus", "AudioBox USB 96")
KEYSTEP = UsbDevice("3-4.2.1.1.1", "1c75", "0288", "Arturia", "Arturia KeyStep 32")


def fwupd(name, version, plugin="dfu", usb_id=None, supported=False, update=None, vendor=None, updatable=True):
    return FwupdDevice(name, vendor, version, plugin, usb_id, supported, update, updatable)


class UsbAndFwupdTests(FirmwareTestCase):
    def test_usb_device_known_to_fwupd_and_current(self):
        fw = Firmware(usb=[AUDIOBOX], fwupd=[fwupd("AudioBox USB 96", "1.12", usb_id="194f:0303", supported=True)])
        r = row(Hardware(firmware=fw), "firmware.usb:194f:0303")
        self.assertEqual((r.status, r.measured, r.title), (Status.PASS, "1.12", "AudioBox USB 96"))

    def test_usb_device_with_an_fwupd_update(self):
        fw = Firmware(usb=[AUDIOBOX], fwupd=[fwupd("AudioBox USB 96", "1.12", usb_id="194f:0303", update="1.14")])
        r = row(Hardware(firmware=fw), "firmware.usb:194f:0303")
        self.assertEqual((r.status, r.brief, r.expected), (Status.INFO, "Update available", "1.14"))

    def test_usb_device_unknown_to_fwupd_points_to_the_makers_app(self):
        keystep = profile("device", {"usb": ["1c75:0288"]}, latest("1.1.0.28"),
                          {"firmware": "Use MIDI Control Center."}, name="Arturia KeyStep")
        r = row(Hardware(firmware=Firmware(usb=[KEYSTEP], fwupd=[])), "firmware.usb:1c75:0288", [keystep])
        self.assertEqual((r.status, r.measured, r.expected, r.fix, r.title),
                         (Status.INFO, "not read yet", "1.1.0.28", "Use MIDI Control Center.", "Arturia KeyStep"))

    def test_unprofiled_usb_device_uses_its_product_name(self):
        r = row(Hardware(firmware=Firmware(usb=[KEYSTEP], fwupd=[])), "firmware.usb:1c75:0288")
        self.assertEqual((r.title, r.fix), ("Arturia KeyStep 32", "Check the maker's app or support page."))
        bare = UsbDevice("3-9", "045b", "0209")
        self.assertEqual(row(Hardware(firmware=Firmware(usb=[bare])), "firmware.usb:045b:0209").title,
                         "USB device 045b:0209")

    def test_generic_usb_names_carry_the_maker(self):
        a, b = UsbDevice("3-4.4", "3302", "56d9", "TTGK", "USB Audio"), UsbDevice("3-6", "0bda", "4ef0", "Generic", "USB Audio")
        found = rows(Hardware(firmware=Firmware(usb=[a, b, AUDIOBOX])))
        self.assertEqual([found[f"firmware.usb:{d.usb_id}"].title for d in (a, b, AUDIOBOX)],
                         ["TTGK USB Audio", "Generic USB Audio", "PreSonus AudioBox USB 96"])
        corsair = UsbDevice("3-7", "1b1c", "1b9e", "Corsair", "CORSAIR M65 RGB ULTRA Gaming Mouse")
        self.assertEqual(row(Hardware(firmware=Firmware(usb=[corsair])), "firmware.usb:1b1c:1b9e").title,
                         "CORSAIR M65 RGB ULTRA Gaming Mouse")

    def test_identical_usb_devices_give_one_row(self):
        twin = UsbDevice("3-5", "194f", "0303", "PreSonus", "AudioBox USB 96")
        ids = [cid for cid in rows(Hardware(firmware=Firmware(usb=[AUDIOBOX, twin]))) if cid.startswith("firmware.usb")]
        self.assertEqual(ids, ["firmware.usb:194f:0303"])

    def test_usb_nic_is_not_listed_twice(self):
        dongle = UsbDevice("4-4.3", "0bda", "8153", "Realtek", "USB 10/100/1000 LAN")
        nic = Nic(name="enp10s0f3u4u3", kind="wired", bus="usb", vendor_id="0bda", device_id="8153")
        found = rows(Hardware(nics=[nic], firmware=Firmware(usb=[dongle])))
        self.assertNotIn("firmware.usb:0bda:8153", found)
        self.assertIn("firmware.nic:enp10s0f3u4u3", found)

    def test_no_fwupd_means_usb_rows_are_not_checked(self):
        r = row(Hardware(firmware=Firmware(usb=[AUDIOBOX], fwupd=None)), "firmware.usb:194f:0303")
        self.assertEqual((r.status, r.measured), (Status.INFO, "not read yet"))

    def test_fwupd_without_a_name_uses_the_vendor(self):
        reader = fwupd(None, "2958", "genesys_gl32xx", usb_id="05e3:0764", vendor="Genesys")
        r = row(Hardware(firmware=Firmware(fwupd=[reader])), "firmware.fwupd:genesys-device")
        self.assertEqual((r.title, r.measured, r.status), ("Genesys device", "2958", Status.INFO))

    def test_fwupd_device_on_a_usb_row_is_not_repeated(self):
        reader = fwupd(None, "2958", "genesys_gl32xx", usb_id="05e3:0764", vendor="Genesys")
        found = rows(Hardware(firmware=Firmware(usb=[UsbDevice("4-4.2.2", "05e3", "0764")], fwupd=[reader])))
        self.assertIn("firmware.usb:05e3:0764", found)
        self.assertEqual(found["firmware.usb:05e3:0764"].measured, "2958")
        self.assertNotIn("firmware.fwupd:genesys-device", found)

    def test_secure_boot_entries_are_named_so(self):
        dbx = fwupd("UEFI dbx", "20260707", "uefi_dbx", supported=True)
        r = row(Hardware(firmware=Firmware(fwupd=[dbx])), "firmware.fwupd:uefi-dbx")
        self.assertEqual((r.title, r.status), ("Secure Boot: UEFI dbx", Status.PASS))

    def test_parts_fwupd_cannot_update_are_left_out(self):
        fw = Firmware(fwupd=[fwupd("TPM", "3.95.2.5", "tpm", updatable=False),
                             fwupd("UEFI CA", "2023", "uefi_db", supported=True, updatable=False)])
        self.assertEqual([cid for cid in rows(Hardware(firmware=fw)) if cid.startswith("firmware.fwupd")],
                         ["firmware.fwupd:uefi-ca"])

    def test_bios_and_drive_are_not_repeated_from_fwupd(self):
        fw = Firmware(fwupd=[fwupd("System Firmware", "17156", "uefi_capsule", supported=True),
                             fwupd("SSD 990 PRO 4TB", "8B2QJXD7", "nvme", usb_id="144d:a80c", supported=True)])
        self.assertEqual([cid for cid in rows(Hardware(firmware=fw)) if cid.startswith("firmware.fwupd")], [])

    def test_unusable_fact_gives_a_community_note(self):
        box = profile("device", {"usb": ["194f:0303"]}, latest("1.12", status="observed"), name="AudioBox")
        fw = Firmware(usb=[AUDIOBOX], fwupd=[fwupd("AudioBox USB 96", "1.12", usb_id="194f:0303")])
        r = row(Hardware(firmware=fw), "firmware.usb:194f:0303", [box])
        self.assertEqual((r.status, r.measured), (Status.INFO, "1.12"))
        self.assertTrue(r.note.startswith(COMMUNITY), r.note)


class BoardMakerFirmwareTests(unittest.TestCase):
    """Firmware only the board's maker may hand out: a version seen elsewhere is no update here."""

    def nic(self, installed, board_facts=None, newest="1.94"):
        from onspec.model import Board
        from onspec.profiles import Fact
        latest = {"latest_firmware": Fact("latest_firmware", newest, "claimed", "https://dell.example")} if newest else {}
        nic = Profile(path="n", kind="network", name="I225-V", match={"pci": ["8086:15f3"]}, facts={**latest,
            "firmware_updates": Fact("firmware_updates", "board-maker", "claimed", "https://intel.example")})
        board = Profile(path="b", kind="board", name="Board", match={"vendor": "V", "name": "B"}, facts=board_facts or {})
        hw = Hardware(board=Board(vendor="V", name="B"), nics=[
            Nic("enp7s0", "wired", "pci", vendor_id="8086", device_id="15f3", firmware=installed)])
        return next(r for r in run_checks(hw, ProfileSet([nic, board]), set()) if r.id == "firmware.nic:enp7s0")

    def test_a_board_whose_maker_offers_none(self):
        from onspec.profiles import Fact
        r = self.nic("1.57", {"network_firmware_updates": Fact("network_firmware_updates", "none", "claimed", "https://asus.example")})
        self.assertEqual((r.status, r.brief, r.expected, r.source), (Status.INFO, "Not offered", "1.94", "https://asus.example"))
        self.assertIn("offers none for this board", r.why)

    def test_no_known_newest_version_is_needed_to_say_so(self):
        from onspec.profiles import Fact
        r = self.nic("1.57", {"network_firmware_updates": Fact("network_firmware_updates", "none", "claimed", "https://asus.example")},
                     newest=None)
        self.assertEqual((r.brief, r.measured, r.expected), ("Not offered", "1.57", None))
        self.assertNotIn("newer version", r.why)

    def test_any_other_board_is_checked_by_hand(self):
        self.assertEqual(self.nic("1.57").brief, "Check by hand")

    def test_the_newest_is_still_up_to_date(self):
        self.assertEqual(self.nic("1.94").brief, "Up to date")


class DisplayAndNicTests(FirmwareTestCase):
    def test_monitor_shows_the_newest_with_its_menu_hint(self):
        g8 = profile("display", {"edid": ["SAM:71ec"]}, latest("1012.0"), name="Odyssey Neo G8")
        d = Display(connector="HDMI-A-1", model="Odyssey G8", edid_mfg="SAM", edid_product=0x71EC)
        r = row(Hardware(displays=[d]), "firmware.display:HDMI-A-1", [g8])
        self.assertEqual((r.status, r.measured, r.expected, r.fix),
                         (Status.INFO, "in the monitor's own menu", "1012.0", "Compare with the version in the monitor's own menu."))

    def test_a_monitor_that_answers_is_compared(self):
        from onspec.profiles import Fact
        for status, installed, expected in (("confirmed", "1012.0", ("1012.0", "Up to date")),
                                            ("confirmed", "1009.2", ("1009.2", "Update available")),
                                            ("confirmed", None, ("in the monitor's own menu", "Check by hand")),
                                            ("observed", "1012.0", ("in the monitor's own menu", "Check by hand"))):
            facts = {**latest("1012.0"), "installed_version_from": Fact(
                "installed_version_from", "samsung-ddc", status, "https://samsung.example", 0)}
            g8 = profile("display", {"edid": ["SAM:71ec"]}, facts, name="Odyssey Neo G8")
            d = Display(connector="HDMI-A-1", edid_mfg="SAM", edid_product=0x71EC, firmware=installed)
            r = row(Hardware(displays=[d]), "firmware.display:HDMI-A-1", [g8])
            self.assertEqual((r.measured, r.brief), expected, (status, installed))

    def test_wired_nic_whose_driver_does_not_answer_asks_for_no_setup(self):
        nic = Nic(name="enp7s0", kind="wired", bus="pci", vendor_id="8086", device_id="15f3")
        r = row(Hardware(nics=[nic]), "firmware.nic:enp7s0")
        self.assertEqual((r.status, r.action), (Status.INFO, None))
        self.assertIn("doesn't report a firmware version", r.note)
        self.assertEqual(r.title, "Wired adapter")

    def test_wired_nic_that_reports_no_version_has_nothing_to_set_up(self):
        nic = Nic(name="enp7s0", kind="wired", bus="pci", vendor_id="8086", device_id="15f3", ethtool_read=True)
        r = row(Hardware(nics=[nic]), "firmware.nic:enp7s0")
        self.assertIsNone(r.action)
        self.assertEqual(r.note, "This adapter doesn't report a firmware version to Linux.")

    def test_bios_without_fwupd_offers_set_up(self):
        board = Board("V", "N", "1.0")
        r = row(Hardware(board=board), "firmware.bios")
        self.assertEqual(r.action, "setup")
        self.assertIn("The Set up button at the top installs fwupd", r.fix)
        r = row(Hardware(board=board, firmware=Firmware(fwupd=[])), "firmware.bios")
        self.assertIsNone(r.action)
        self.assertEqual(r.fix, "Compare with the board maker's support page.")

    def test_wired_nic_on_the_newest_passes(self):
        i225 = profile("network", {"pci": ["8086:15f3"]}, latest("2.13"), name="Intel I225-V")
        nic = Nic(name="enp7s0", kind="wired", bus="pci", vendor_id="8086", device_id="15f3", firmware="2.13")
        r = row(Hardware(nics=[nic]), "firmware.nic:enp7s0", [i225])
        self.assertEqual((r.status, r.title), (Status.PASS, "Intel I225-V"))


class WholeMachineTests(FirmwareTestCase):
    def test_every_id_is_unique(self):
        fw = Firmware(usb=[AUDIOBOX, KEYSTEP, UsbDevice("3-5", "194f", "0303")],
                      fwupd=[fwupd("AudioBox USB 96", "1.12", usb_id="194f:0303"),
                             fwupd("UEFI dbx", "1", "uefi_dbx", supported=True),
                             fwupd("UEFI dbx", "1", "uefi_dbx", supported=True)],
                      packages=[pkg("amd-ucode", "1")], wifi="77", bluetooth="193")
        hw = Hardware(cpu=RYZEN, board=Board("V", "N", "4304"), gpus=[gpu()], drives=[drive()],
                      nics=[Nic(name="wlp6s0", kind="wifi", bus="pci"), Nic(name="enp7s0", kind="wired", bus="pci")],
                      displays=[Display(connector="HDMI-A-1", model="G8")], firmware=fw)
        ids = [r.id for r in run_checks(hw, ProfileSet([]), set())]
        self.assertEqual(len(ids), len(set(ids)), sorted(ids))

    def test_old_checks_are_gone(self):
        ids = {r.id for r in run_checks(Hardware(board=Board("V", "N", "1"), drives=[drive()]), ProfileSet([]), set())}
        for old in ("platform.bios", "platform.firmware", "platform.microcode", "storage.firmware:nvme0"):
            self.assertNotIn(old, ids)


class ThunderboltNetworkFirmwareTests(unittest.TestCase):
    def test_networking_over_thunderbolt_has_no_firmware_row(self):
        nic = Nic(name="thunderbolt0", kind="wired", bus="thunderbolt", vendor_id="network", device_id="1",
                  driver="thunderbolt-net", ethtool_read=True)
        self.assertNotIn("firmware.nic:thunderbolt0", rows(Hardware(nics=[nic])))


if __name__ == "__main__":
    unittest.main()


class ReviewFixTests(FirmwareTestCase):
    """Fixes from the whole-branch review."""

    def test_an_update_is_matched_to_its_own_device(self):
        a = fwupd("Mouse", "1", "logitech", supported=True, update="2")
        b = fwupd("Mouse", "2", "logitech", supported=True)
        found = rows(Hardware(firmware=Firmware(fwupd=[a, b])))
        self.assertEqual((found["firmware.fwupd:mouse"].brief, found["firmware.fwupd:mouse-2"].status),
                         ("Update available", Status.PASS))

    def test_an_update_equal_to_the_installed_version_is_no_update(self):
        dev = fwupd("Mouse", "2", "logitech", supported=True, update="2")
        self.assertEqual(row(Hardware(firmware=Firmware(fwupd=[dev])), "firmware.fwupd:mouse").status, Status.PASS)

    def test_unknown_updates_are_not_up_to_date(self):
        dbx = fwupd("UEFI dbx", "20260707", "uefi_dbx", supported=True)
        dbx.updates_known = False
        r = row(Hardware(firmware=Firmware(fwupd=[dbx])), "firmware.fwupd:uefi-dbx")
        self.assertEqual((r.status, r.brief), (Status.INFO, "Not checked"))

    def test_a_bios_update_from_fwupd_shows_on_the_bios_row(self):
        capsule = fwupd("System Firmware", "0.1.59", "uefi_capsule", supported=True, update="0.1.60")
        r = row(Hardware(board=Board("LENOVO", "21K5", "N3XET59W"), firmware=Firmware(fwupd=[capsule])), "firmware.bios")
        self.assertEqual((r.brief, r.expected), ("Update available", "0.1.60"))
        capsule.update = None
        r = row(Hardware(board=Board("LENOVO", "21K5", "N3XET59W"), firmware=Firmware(fwupd=[capsule])), "firmware.bios")
        self.assertEqual(r.status, Status.PASS)

    def test_a_drive_update_from_fwupd_shows_on_the_drive_row(self):
        nvme = fwupd("SSD 990 PRO 4TB", "8B2QJXD7", "nvme", usb_id="144d:a80c", supported=True, update="9B2QJXD7")
        r = row(Hardware(drives=[drive()], firmware=Firmware(fwupd=[nvme])), "firmware.storage:nvme0")
        self.assertEqual((r.brief, r.expected), ("Update available", "9B2QJXD7"))

    def test_other_graphics_have_a_name_and_no_card_row_without_a_vbios(self):
        amd = gpu(vendor_id="1002", device_id="15bf", name=None, driver_version=None, vbios=None, subsystem_id=None)
        found = rows(Hardware(gpus=[amd]))
        self.assertEqual(found[f"firmware.gpu_boot:{GPU_BUS}"].title, "Graphics (loaded at boot)")
        self.assertNotIn(f"firmware.vbios:{GPU_BUS}", found)
        chip = profile("gpu", {"pci": ["1002:15bf"]}, name="AMD Radeon 780M")
        self.assertEqual(row(Hardware(gpus=[amd]), f"firmware.gpu_boot:{GPU_BUS}", [chip]).title,
                         "AMD Radeon 780M (loaded at boot)")

    def test_unreadable_package_database_is_not_an_install_hint(self):
        r = row(Hardware(cpu=RYZEN), "firmware.cpu")
        self.assertNotIn("Install", r.fix)
        self.assertIn("package database", r.fix)

    def test_every_row_says_its_status_in_words(self):
        fw = Firmware(usb=[AUDIOBOX], fwupd=[fwupd("UEFI dbx", "1", "uefi_dbx", supported=True)],
                      packages=[pkg("amd-ucode", "1", "2")])
        found = rows(Hardware(cpu=RYZEN, firmware=fw))
        self.assertEqual({cid: r.brief for cid, r in found.items() if r.status != Status.NA},
                         {"firmware.cpu": "Update available", "firmware.usb:194f:0303": "Not checked",
                          "firmware.fwupd:uefi-dbx": "Up to date"})

    def test_updates_come_first_and_not_checked_last(self):
        fw = Firmware(usb=[AUDIOBOX], fwupd=[fwupd("UEFI dbx", "1", "uefi_dbx", supported=True)],
                      packages=[pkg("amd-ucode", "1", "2")])
        briefs = [r.brief for r in run_checks(Hardware(cpu=RYZEN, firmware=fw), ProfileSet([]), set())
                  if r.category == "firmware" and r.status != Status.NA]
        self.assertEqual(briefs, ["Update available", "Up to date", "Not checked"])

    def test_profile_rows_say_when_the_newest_was_checked(self):
        board = profile("board", {"vendor": "V", "name": "N"}, latest("4304", "latest_bios"))
        r = row(Hardware(board=Board("V", "N", "4304")), "firmware.bios", [board])
        self.assertIn("2026-12-19", r.note)


class TableTitleTests(FirmwareTestCase):
    """The Firmware page is a table of devices: titles name the device, not "…: firmware"."""
    def test_the_bios_row_names_the_board(self):
        board = Board("ASUSTeK COMPUTER INC.", "ROG STRIX B550-I GAMING", "4304")
        self.assertEqual(row(Hardware(board=board), "firmware.bios").title, "ROG STRIX B550-I GAMING BIOS")
        named = profile("board", {"vendor": board.vendor, "name": board.name}, name="ASUS ROG STRIX B550-I GAMING")
        self.assertEqual(row(Hardware(board=board), "firmware.bios", [named]).title,
                         "ASUS ROG STRIX B550-I GAMING BIOS")
        self.assertEqual(row(Hardware(board=Board(bios_version="1.0")), "firmware.bios").title, "BIOS")

    def test_a_monitor_with_a_profile_is_named_by_it(self):
        g8 = Display(connector="HDMI-A-1", model="Odyssey G8", edid_mfg="SAM", edid_product=0x71ec)
        named = profile("display", {"edid": ["SAM:71ec"]}, name="Samsung Odyssey Neo G8 32\"")
        self.assertEqual(row(Hardware(displays=[g8]), "firmware.display:HDMI-A-1", [named]).title,
                         "Samsung Odyssey Neo G8 32\"")

    def test_the_bluetooth_row_names_the_adapter(self):
        fw = Firmware(bluetooth="193-33.24", bluetooth_usb_id="8087:0029", bluetooth_adapter="Intel AX200 Bluetooth")
        self.assertEqual(row(Hardware(firmware=fw), "firmware.bluetooth").title, "Intel AX200 Bluetooth")
        named = profile("device", {"usb": ["8087:0029"]}, name="Intel Wi-Fi 6 AX200 Bluetooth")
        self.assertEqual(row(Hardware(firmware=fw), "firmware.bluetooth", [named]).title,
                         "Intel Wi-Fi 6 AX200 Bluetooth")

    def test_titles_name_the_device(self):
        hw = Hardware(drives=[drive()], displays=[Display(connector="DP-1", model="Odyssey G8")],
                      nics=[Nic(name="wlan0", kind="wifi", bus="pci", driver="iwlwifi")],
                      firmware=Firmware(wifi="77.3", bluetooth="193-33.24",
                                        usb=[UsbDevice("1-1", "194f", "0303", "PreSonus", "AudioBox USB 96")]))
        titles = {r.title for r in rows(hw).values()}
        for title in ("Samsung SSD 990 PRO 4TB", "Odyssey G8", "Wi-Fi adapter", "Bluetooth",
                      "PreSonus AudioBox USB 96"):
            self.assertIn(title, titles)
        self.assertFalse([t for t in titles if "firmware" in t], titles)


AURA = UsbDevice("1-8", "0b05", "1939", "AsusTek Computer Inc.", "AURA LED Controller")


def aura_profile():
    return profile("device", {"usb": ["0b05:1939"]},
                   {"firmware_updates": Fact("firmware_updates", "bios", "claimed", URL, 1, RECENT)},
                   name="ASUS AURA lighting")


def board_profile():
    return profile("board", {"vendor": "ASUS", "name": "N"}, latest("4304", "latest_bios"))


class ResearchRuleTests(FirmwareTestCase):
    """What OnSpec can say once a part's newest version, or how it updates, is known."""
    def secure_boot(self, name, version, vendor, plugin="uefi_kek"):
        d = fwupd(name, version, plugin, vendor=vendor)
        return row(Hardware(firmware=Firmware(fwupd=[d])), "firmware.fwupd:" + name.lower().replace(" ", "-"))

    def test_microsofts_2023_certificates_are_current(self):
        r = self.secure_boot("KEK CA", "2023", "Microsoft")
        self.assertEqual((r.status, r.brief), (Status.PASS, "Up to date"))

    def test_a_microsoft_2011_certificate_is_behind(self):
        r = self.secure_boot("KEK CA", "2011", "Microsoft")
        self.assertEqual((r.status, r.brief, r.expected), (Status.INFO, "Update available", "2023"))

    def test_the_board_makers_own_key_is_current(self):
        r = self.secure_boot("SW Key CA", "2011", "ASUS", "uefi_db")
        self.assertEqual((r.status, r.brief), (Status.PASS, "Up to date"))
        self.assertIn("board maker's own", r.why)

    def test_firmware_that_ships_in_the_bios_follows_the_bios(self):
        hw = Hardware(board=Board("ASUS", "N", "4304"), firmware=Firmware(usb=[AURA], fwupd=[]))
        r = row(hw, "firmware.usb:0b05:1939", [aura_profile(), board_profile()])
        self.assertEqual((r.status, r.brief, r.measured, r.expected),
                         (Status.PASS, "Up to date", "with BIOS 4304", "the newest BIOS (4304)"))
        hw = Hardware(board=Board("ASUS", "N", "3602"), firmware=Firmware(usb=[AURA], fwupd=[]))
        r = row(hw, "firmware.usb:0b05:1939", [aura_profile(), board_profile()])
        self.assertEqual((r.status, r.brief), (Status.INFO, "Update available"))
        self.assertIn("BIOS", r.fix)
        r = row(hw, "firmware.usb:0b05:1939", [aura_profile()])          # the board's newest BIOS isn't known
        self.assertEqual((r.status, r.brief), (Status.INFO, "Not checked"))

    def test_parts_without_published_firmware_say_so(self):
        reader = profile("device", {"usb": ["05e3:0764"]},
                         {"firmware_updates": Fact("firmware_updates", "none", "claimed", URL, 1, RECENT)},
                         name="Card reader")
        dev = UsbDevice("3-4.1", "05e3", "0764", None, "USB Storage")
        r = row(Hardware(firmware=Firmware(usb=[dev], fwupd=[])), "firmware.usb:05e3:0764", [reader])
        self.assertEqual((r.status, r.brief), (Status.PASS, "No updates published"))
        self.assertEqual(r.measured, "not read yet")      # not "unknown" or a blank

    def test_parts_updated_only_in_the_makers_tool_are_checked_by_hand(self):
        mouse = profile("device", {"usb": ["1b1c:1b9e"]},
                        {"firmware_updates": Fact("firmware_updates", "maker-tool", "claimed", URL, 1, RECENT)},
                        {"firmware": "Corsair's web updater."}, name="Mouse")
        dev = UsbDevice("3-2", "1b1c", "1b9e", "Corsair", "M65")
        r = row(Hardware(firmware=Firmware(usb=[dev], fwupd=[])), "firmware.usb:1b1c:1b9e", [mouse])
        self.assertEqual((r.status, r.brief, r.fix), (Status.INFO, "Check by hand", "Corsair's web updater."))

    def test_a_known_newest_with_an_unreadable_installed_version_is_checked_by_hand(self):
        keystep = profile("device", {"usb": ["1c75:0288"]}, latest("1.1.0.28"), name="Arturia KeyStep")
        r = row(Hardware(firmware=Firmware(usb=[KEYSTEP], fwupd=[])), "firmware.usb:1c75:0288", [keystep])
        self.assertEqual((r.brief, r.expected), ("Check by hand", "1.1.0.28"))

    def test_realtek_usb_adapter_firmware_follows_linux_firmware(self):
        nic = Nic(name="enp10s0", kind="wired", bus="usb", vendor_id="0bda", device_id="8153", driver="r8152",
                  firmware="rtl8153b-2 v2 04/27/23", ethtool_read=True)
        hw = Hardware(nics=[nic], firmware=Firmware(packages=[pkg("linux-firmware-realtek", "20261124-1")]))
        r = row(hw, "firmware.nic:enp10s0")
        self.assertEqual((r.status, r.brief, r.expected), (Status.PASS, "Up to date", "linux-firmware-realtek 20261124-1"))
        hw.firmware.packages = [pkg("linux-firmware-realtek", "20261124-1", "20261218-1")]
        self.assertEqual(row(hw, "firmware.nic:enp10s0").brief, "Update available")


class InstallAndLinkTests(FirmwareTestCase):
    """What the panel's Install updates button and each row's How to update button get."""
    def test_an_fwupd_update_installs_with_omarchys_firmware_update(self):
        fw = Firmware(usb=[AUDIOBOX], fwupd=[fwupd("AudioBox USB 96", "1.12", usb_id="194f:0303", update="1.14")])
        r = row(Hardware(firmware=fw), "firmware.usb:194f:0303")
        self.assertEqual((r.action, r.link), ("update-firmware", None))

    def test_a_package_update_installs_with_omarchys_system_update(self):
        hw = Hardware(cpu=RYZEN, firmware=Firmware(packages=[pkg("amd-ucode", "20261124-1", "20261218-1")]))
        r = row(hw, "firmware.cpu")
        self.assertEqual((r.brief, r.action), ("Update available", "update-system"))

    def test_current_rows_install_nothing(self):
        hw = Hardware(cpu=RYZEN, firmware=Firmware(packages=[pkg("amd-ucode", "20261124-1")]))
        self.assertIsNone(row(hw, "firmware.cpu").action)

    def test_a_maker_only_update_links_to_the_makers_page(self):
        card = profile("gpu", {"pci": ["10de:2204"], "subsystem": ["1458:4041"]}, latest("94.02.59.00.B6"),
                       {"firmware": "Gigabyte's support page (https://www.gigabyte.com/support) has it."})
        r = row(Hardware(gpus=[gpu()]), f"firmware.vbios:{GPU_BUS}", [card])
        self.assertEqual((r.brief, r.action, r.link), ("Update available", None, "https://www.gigabyte.com/support"))

    def test_without_a_link_in_the_fix_the_source_is_used(self):
        keystep = profile("device", {"usb": ["1c75:0288"]}, latest("1.1.0.28"), name="Arturia KeyStep")
        r = row(Hardware(firmware=Firmware(usb=[KEYSTEP], fwupd=[])), "firmware.usb:1c75:0288", [keystep])
        self.assertEqual((r.brief, r.link), ("Check by hand", URL))

    def test_up_to_date_rows_have_no_link(self):
        board = profile("board", {"vendor": "V", "name": "N"}, latest("4304", "latest_bios"))
        r = row(Hardware(board=Board("V", "N", "4304")), "firmware.bios", [board])
        self.assertIsNone(r.link)

    def test_a_wired_adapter_behind_says_where_the_update_comes_from(self):
        i225 = profile("network", {"pci": ["8086:15f3"]}, latest("1.94"), {"firmware": "Ask the board maker."},
                       name="Intel I225-V")
        nic = Nic(name="enp7s0", kind="wired", bus="pci", vendor_id="8086", device_id="15f3", firmware="1.57")
        r = row(Hardware(nics=[nic]), "firmware.nic:enp7s0", [i225])
        self.assertEqual((r.brief, r.fix), ("Update available", "Ask the board maker."))

    def test_an_unconfirmed_how_it_updates_still_shows_as_a_note(self):
        kb = profile("device", {"usb": ["320f:5000"]},
                     {"firmware_updates": Fact("firmware_updates", "none", "observed", "a search", 1, RECENT)},
                     name="Keyboard")
        dev = UsbDevice("3-3", "320f", "5000", None, "RGB Keyboard")
        r = row(Hardware(firmware=Firmware(usb=[dev], fwupd=[])), "firmware.usb:320f:5000", [kb])
        self.assertEqual(r.brief, "Not checked")
        self.assertTrue((r.note or "").startswith(COMMUNITY), r.note)


def midi_keystep(value="midi-identity-reversed"):
    reads = {"installed_version_from": Fact("installed_version_from", value, "confirmed", URL, 1)}
    return profile("device", {"usb": ["1c75:0288"]}, {**latest("1.1.0.28"), **reads},
                   {"firmware": "Use MIDI Control Center."}, name="Arturia KeyStep")


class MidiReadingTests(unittest.TestCase):
    def test_decode_version_reads_the_bytes_in_order(self):
        from onspec.checks.firmware import decode_version
        self.assertEqual(decode_version("0F 01 00 01", True), "1.0.1.15")
        self.assertEqual(decode_version("0F 01 00 01", False), "15.1.0.1")
        self.assertIsNone(decode_version(None, True))

    def test_a_keystep_read_over_midi_is_compared_with_the_newest(self):
        hw = Hardware(firmware=Firmware(usb=[KEYSTEP], fwupd=[], midi={"1c75:0288": "0F 01 00 01"}))
        r = row(hw, "firmware.usb:1c75:0288", [midi_keystep()])
        self.assertEqual((r.measured, r.brief), ("1.0.1.15", "Update available"))
        self.assertIn("leaves the version's layout to each maker", r.note)

    def test_a_keystep_that_does_not_answer_stays_by_hand(self):
        hw = Hardware(firmware=Firmware(usb=[KEYSTEP], fwupd=[], midi={"1c75:0288": None}))
        r = row(hw, "firmware.usb:1c75:0288", [midi_keystep()])
        self.assertEqual(r.brief, "Check by hand")
        self.assertIn("it didn't answer", r.note)
        self.assertNotIn("leaves the version's layout", r.note)

    def test_fwupd_wins_over_a_midi_reading(self):
        hw = Hardware(firmware=Firmware(usb=[KEYSTEP], fwupd=[fwupd("KeyStep", "1.12", usb_id="1c75:0288")],
                                        midi={"1c75:0288": "0F 01 00 01"}))
        self.assertEqual(row(hw, "firmware.usb:1c75:0288", [midi_keystep()]).measured, "1.12")

    def test_a_silent_keystep_is_not_pointed_at_its_usb_release_number(self):
        silent = UsbDevice(path="3-4.2.1.1.1", vendor_id="1c75", product_id="0288", maker="Arturia",
                           product="Arturia KeyStep 32", release="2.00")
        hw = Hardware(firmware=Firmware(usb=[silent], fwupd=[], midi={"1c75:0288": None}))
        r = row(hw, "firmware.usb:1c75:0288", [midi_keystep()])
        self.assertNotIn("USB release number", r.note)
