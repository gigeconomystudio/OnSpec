# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Firmware on a laptop that fwupd updates in many parts (ThinkPad X1 Carbon Gen 10):
the BIOS among many UEFI capsules, the Embedded Controller and others, a stale
fwupd catalog, a USB device fwupd lists twice, and built-in graphics."""
import json
import unittest
from unittest import mock

from onspec.checks import run_checks
from onspec.detect.firmware import detect_firmware
from onspec.model import Board, Firmware, FwupdDevice, Gpu, Hardware, Status, UsbDevice
from onspec.profiles import Fact, Profile, ProfileSet
from tests.helpers import make_probe
from tests.test_checks_firmware import TODAY

BOARD = Board(vendor="LENOVO", name="21CCS8FQ00", bios_version="N3AET91W (1.56 )")


def capsule(name, version, vendor="Lenovo", supported=True, update=None):
    return FwupdDevice(name=name, vendor=vendor, version=version, plugin="uefi_capsule",
                       supported=supported, update=update, updatable=True)


THINKPAD = [capsule("Battery", "1.9.2"), capsule("Embedded Controller", "0.1.26"),
            capsule("Intel Management Engine", "1.42.2872"),
            capsule("System Firmware", "0.1.56", update="0.1.58"),
            capsule("UEFI Device Firmware", "70151", vendor=None, supported=False),
            capsule("UEFI Device Firmware", "1.3.16.0")]


def rows(fw=None, catalog=None, profiles=(), **hw):
    firmware = Firmware(fwupd=THINKPAD if fw is None else fw, fwupd_catalog=catalog)
    found = run_checks(Hardware(board=BOARD, firmware=firmware, **hw), ProfileSet(list(profiles)), set())
    return {r.id: r for r in found if r.category == "firmware"}


class FirmwareLaptopTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("onspec.checks.firmware.today", lambda: TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_bios_row_follows_system_firmware_not_the_first_capsule(self):
        r = rows()["firmware.bios"]
        self.assertEqual((r.status, r.brief, r.expected), (Status.INFO, "Update available", "0.1.58"))

    def test_other_catalog_capsules_get_their_own_rows(self):
        found = rows()
        titles = {r.title for r in found.values()}
        self.assertIn("Embedded Controller", titles)
        self.assertIn("Intel Management Engine", titles)
        self.assertIn("Battery", titles)
        self.assertIn("Lenovo UEFI device firmware", titles)
        self.assertFalse(any(t.startswith("Secure Boot:") and "Controller" in t for t in titles))
        self.assertFalse(any(r.measured == "70151" for r in found.values()))    # unknown to the catalog
        self.assertFalse(any(r.title == "System Firmware" for r in found.values()))   # that is the BIOS row

    def test_old_catalog_turns_up_to_date_into_recheck(self):
        r = next(r for r in rows(catalog="2026-10-10").values() if r.title == "Embedded Controller")
        self.assertEqual((r.status, r.brief, r.action), (Status.INFO, "Recheck", "update-firmware"))
        self.assertIn("2026-10-10", r.note)

    def test_fresh_catalog_stays_up_to_date(self):
        r = next(r for r in rows(catalog="2026-12-19").values() if r.title == "Embedded Controller")
        self.assertEqual((r.status, r.brief), (Status.PASS, "Up to date"))

    def test_offered_update_stands_even_with_an_old_catalog(self):
        self.assertEqual(rows(catalog="2026-10-10")["firmware.bios"].brief, "Update available")

    def test_usb_device_listed_twice_uses_the_one_the_catalog_knows(self):
        fw = [FwupdDevice(name="Prometheus", vendor="Synaptics", version="10.01.4445936",
                          plugin="synaptics_prometheus", usb_id="06cb:00fc", supported=True, updatable=True),
              FwupdDevice(name="Prometheus (IOTA Config)", vendor="Synaptics", version="0010",
                          plugin="synaptics_prometheus", usb_id="06cb:00fc", supported=False, updatable=True)]
        usb = [UsbDevice(path="3-9", vendor_id="06cb", product_id="00fc")]
        firmware = Firmware(fwupd=fw, usb=usb, fwupd_catalog="2026-12-19")
        found = run_checks(Hardware(board=BOARD, firmware=firmware), ProfileSet([]), set())
        r = next(x for x in found if x.id == "firmware.usb:06cb:00fc")
        self.assertEqual((r.measured, r.brief), ("10.01.4445936", "Up to date"))

    def test_built_in_graphics_have_no_on_the_card_row(self):
        iris = Gpu(bus_id="0000:00:02.0", vendor_id="8086", device_id="46a6", subsystem_id="17aa:22e7")
        card = Profile("gpu/iris.toml", "gpu", "Intel Iris Xe Graphics",
                       {"pci": ["8086:46a6"], "subsystem": ["17aa:22e7"]})
        found = rows(gpus=[iris], profiles=[card])
        self.assertNotIn("firmware.vbios:0000:00:02.0", found)


class CatalogDetectTests(unittest.TestCase):
    def test_reads_when_the_lvfs_catalog_was_downloaded(self):
        remotes = {"Remotes": [{"Id": "lvfs", "Enabled": True, "Mtime": 1797882311},
                               {"Id": "lvfs-testing", "Enabled": False, "Mtime": 0}]}
        fw = detect_firmware(make_probe(commands={"fwupd-remotes": json.dumps(remotes)}))
        self.assertEqual(fw.fwupd_catalog, "2026-12-21")

    def test_a_snapshot_keeps_only_the_lvfs_id_and_catalog_time(self):
        from onspec.snapshot import minimise_commands
        remotes = {"Remotes": [
            {"Id": "lvfs", "Enabled": True, "Mtime": 1797882311, "Title": "Linux Vendor Firmware Service",
             "MetadataUri": "https://cdn.fwupd.org/downloads/firmware.xml.zst",
             "FilenameCache": "/home/alice/.cache/fwupd/remotes.d/lvfs/firmware.xml.zst"},
            {"Id": "vendor-private", "Enabled": True, "Mtime": 1797800000, "Username": "alice",
             "Password": "hunter2", "MetadataUri": "https://alice:s3cr3t-token@fw.example.com/firmware.xml.gz"}]}
        kept = minimise_commands({"fwupd-remotes.txt": json.dumps(remotes)})["fwupd-remotes.txt"]
        self.assertEqual(json.loads(kept), {"Remotes": [{"Id": "lvfs", "Mtime": 1797882311}]})
        fw = detect_firmware(make_probe(commands={"fwupd-remotes": kept}))
        self.assertEqual(fw.fwupd_catalog, "2026-12-21")

    def test_a_snapshot_keeps_nothing_of_an_unreadable_remotes_answer(self):
        from onspec.snapshot import minimise_commands
        for text in ("Password: hunter2", '{"Remotes": "x"}', "[]", ""):
            kept = minimise_commands({"fwupd-remotes.txt": text})["fwupd-remotes.txt"]
            self.assertEqual(json.loads(kept), {"Remotes": []}, text)

    def test_no_catalog_answer_is_none(self):
        self.assertIsNone(detect_firmware(make_probe()).fwupd_catalog)
        self.assertIsNone(detect_firmware(make_probe(commands={"fwupd-remotes": "garbage"})).fwupd_catalog)



MMCLI = json.dumps({"modem": {"generic": {
    "manufacturer": "mtk", "model": "MBIM [14C3:4D75]", "revision": "81600.0000.00.29.23.06_TM\r\nF09",
    "hardware-revision": "V1.0.6", "equipment-identifier": "350000000000001",
    "own-numbers": ["+15555550123"], "sim": "/org/freedesktop/ModemManager1/SIM/0"},
    "3gpp": {"imei": "350000000000001", "operator-name": "Carrier"}}})
WWAN = "/sys/class/net/wwan0"
PCI = "/sys/devices/pci0000:00/0000:00:1c.0/0000:08:00.0"


def modem_probe(mmcli=MMCLI):
    files = {f"{WWAN}/uevent": "DEVTYPE=wwan\nINTERFACE=wwan0\n", f"{WWAN}/operstate": "down\n",
             f"{WWAN}/device/../../vendor": "0x14c3\n", f"{WWAN}/device/../../device": "0x4d75\n"}
    return make_probe(files, {"mmcli-modem": mmcli} if mmcli else {})


class ModemTests(unittest.TestCase):
    def test_a_wwan_interface_is_a_modem_not_a_wired_port(self):
        from onspec.detect.network import detect_nics
        nic = next(n for n in detect_nics(modem_probe()) if n.name == "wwan0")
        self.assertEqual((nic.kind, nic.bus, nic.vendor_id, nic.device_id), ("wwan", "pci", "14c3", "4d75"))
        self.assertEqual(nic.firmware, "81600.0000.00.29.23.06_TM")

    def test_modem_without_modemmanager_has_no_version(self):
        from onspec.detect.network import detect_nics
        self.assertIsNone(next(n for n in detect_nics(modem_probe(None)) if n.name == "wwan0").firmware)

    def test_modem_gets_a_firmware_row_and_no_wired_row(self):
        from onspec.model import Nic
        modem = Nic(name="wwan0", kind="wwan", bus="pci", vendor_id="14c3", device_id="4d75",
                    firmware="81600.0000.00.29.23.06_TM")
        found = rows(fw=[], nics=[modem])
        r = found["firmware.wwan:wwan0"]
        self.assertEqual((r.title, r.measured, r.brief), ("Mobile broadband modem", "81600.0000.00.29.23.06_TM",
                                                          "Not checked"))
        self.assertNotIn("firmware.nic:wwan0", found)

    def test_snapshot_keeps_only_the_modems_identity_and_version(self):
        from onspec.snapshot import minimise_commands
        kept = minimise_commands({"mmcli-modem.txt": MMCLI})["mmcli-modem.txt"]
        self.assertNotIn("350000000000001", kept)
        self.assertNotIn("+15555550123", kept)
        self.assertNotIn("Carrier", kept)
        self.assertIn("81600.0000.00.29.23.06_TM", kept)


class UsbVersionTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("onspec.checks.firmware.today", lambda: TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def found(self, fwupd, usb):
        firmware = Firmware(fwupd=fwupd, usb=usb, fwupd_catalog="2026-12-19")
        return {r.id: r for r in run_checks(Hardware(board=BOARD, firmware=firmware), ProfileSet([]), set())
                if r.category == "firmware"}

    def test_dock_fwupd_knows_by_thunderbolt_id_is_one_row_with_its_version(self):
        dock = FwupdDevice(name="Thunderbolt Dock 96W", vendor="Other World Computing", version="38.00",
                           plugin="thunderbolt", updatable=True)
        usb = [UsbDevice(path="3-1.4.8", vendor_id="1e91", product_id="de4a", maker="Other World Computing",
                         product="Thunderbolt Dock 96W", release="17.46")]
        found = self.found([dock], usb)
        self.assertEqual(found["firmware.usb:1e91:de4a"].measured, "38.00")
        self.assertEqual(sum(1 for r in found.values() if "Thunderbolt Dock 96W" in r.title), 1)

    def test_usb_release_number_is_a_note_not_the_firmware(self):
        usb = [UsbDevice(path="3-8", vendor_id="8086", product_id="0b63", maker="MCHP", product="USB Bridge",
                         release="10.02")]
        r = self.found([], usb)["firmware.usb:8086:0b63"]
        self.assertEqual(r.measured, "USB release 10.02")
        self.assertIn("USB release number is 10.02", r.note)

    def test_detect_reads_the_usb_release_number(self):
        base = "/sys/bus/usb/devices/3-8"
        p = make_probe({f"{base}/idVendor": "8086\n", f"{base}/idProduct": "0b63\n", f"{base}/bcdDevice": "1002\n",
                        f"{base}/manufacturer": "MCHP\n", f"{base}/product": "USB Bridge\n"})
        self.assertEqual(detect_firmware(p).usb[0].release, "10.02")


SOURCE = "https://example.com/firmware"
DOCK_USB = UsbDevice(path="3-1.4.8", vendor_id="1e91", product_id="de4a", maker="Other World Computing",
                     product="Thunderbolt Dock 96W", release="17.46")
DOCK_HUB = FwupdDevice(name="USB3.0 Hub", vendor="Intel", version="38.0", plugin="intel_usb4", updatable=True,
                       instance_ids=("TBT-005ADE49",))
RETIMER = FwupdDevice(name="USB4 Retimer", vendor=None, version="10.00", plugin="thunderbolt", updatable=True,
                      instance_ids=("THUNDERBOLT\\VEN_8087&DEV_15EE",))
DJ_USB = UsbDevice(path="1-2", vendor_id="2b73", product_id="0041", maker="AlphaTheta Corporation",
                   product="DDJ-FLX10", release="1.14")


def fact(key, value, status="claimed"):
    return Fact(key=key, value=value, status=status, source=SOURCE, checked=TODAY)


def device(name, match, **facts):
    return Profile(path=f"device/{name}.toml", kind="device", name=name, match=match,
                   facts={k: fact(k, v) for k, v in facts.items()})


DOCK = device("OWC Thunderbolt Dock 96W", {"usb": ["1e91:de4a"], "fwupd": ["TBT-005ade49"]}, latest_firmware="38.0")
DJ = device("AlphaTheta DDJ-FLX10", {"usb": ["2b73:0041"]}, installed_version_from="usb-release",
            latest_firmware="1.14")


def fw_rows(usb=(), fwupd=(), profiles=()):
    firmware = Firmware(usb=list(usb), fwupd=list(fwupd))
    found = run_checks(Hardware(board=BOARD, firmware=firmware), ProfileSet(list(profiles)), set())
    return [r for r in found if r.category == "firmware"]


class FwupdMatchTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("onspec.checks.firmware.today", lambda: TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def row(self, rows, rid):
        return next(r for r in rows if r.id == rid)

    def test_fwupd_id_gives_usb_row_its_version(self):
        r = self.row(fw_rows([DOCK_USB], [DOCK_HUB], [DOCK]), "firmware.usb:1e91:de4a")
        self.assertEqual((r.measured, r.brief, r.title), ("38.0", "Up to date", "OWC Thunderbolt Dock 96W"))
        self.assertNotIn("USB release number", r.note or "")

    def test_fwupd_id_offers_fwupds_update(self):
        hub = FwupdDevice(**{**DOCK_HUB.__dict__, "update": "39.0", "supported": True})
        r = self.row(fw_rows([DOCK_USB], [hub], [DOCK]), "firmware.usb:1e91:de4a")
        self.assertEqual((r.brief, r.expected, r.action), ("Update available", "39.0", "update-firmware"))

    def test_maker_tool_part_still_shows_what_fwupd_reads(self):
        tool = Profile(path=DOCK.path, kind="device", name=DOCK.name, match=DOCK.match,
                       facts={"firmware_updates": fact("firmware_updates", "maker-tool")})
        rows = fw_rows([DOCK_USB], [DOCK_HUB], [tool])
        r = self.row(rows, "firmware.usb:1e91:de4a")
        self.assertEqual((r.measured, r.brief), ("38.0", "Check by hand"))
        self.assertFalse(any(r.title == "USB3.0 Hub" for r in rows))

    def test_maker_tool_part_shows_its_makers_newest_version(self):
        newest = fact("latest_firmware", "0027/1122")
        newest.label = "Lenovo Computer Vision Firmware 1.40.605.1122"
        tool = Profile(path=DOCK.path, kind="device", name=DOCK.name, match=DOCK.match,
                       facts={"firmware_updates": fact("firmware_updates", "maker-tool"), "latest_firmware": newest})
        r = self.row(fw_rows([DOCK_USB], [], [tool]), "firmware.usb:1e91:de4a")
        self.assertEqual((r.measured, r.expected, r.brief),
                         ("not read yet", "Lenovo Computer Vision Firmware 1.40.605.1122 (0027/1122)",
                          "Check by hand"))

    def test_fwupd_id_claims_device_once(self):
        rows = fw_rows([DOCK_USB], [DOCK_HUB], [DOCK])
        self.assertFalse(any(r.title == "USB3.0 Hub" for r in rows), [r.title for r in rows])
        self.assertEqual(len([r for r in rows if r.measured == "38.0"]), 1)

    def test_fwupd_only_part_titled_from_profile(self):
        by_bios = Profile(path="device/r.toml", kind="device", name="ThinkPad X1 Carbon Gen 10 USB4 retimer",
                          match={"fwupd": ["THUNDERBOLT\\VEN_8087&DEV_15EE"]},
                          facts={"firmware_updates": fact("firmware_updates", "bios")})
        rows = [r for r in fw_rows(fwupd=[RETIMER], profiles=[by_bios]) if r.title == by_bios.name]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0].id, "firmware.fwupd:thinkpad-x1-carbon-gen-10-usb4-retimer")
        self.assertIn("BIOS", rows[0].why)
        newest = device("Retimer", {"fwupd": ["THUNDERBOLT\\VEN_8087&DEV_15EE"]}, latest_firmware="10.00")
        r = next(r for r in fw_rows(fwupd=[RETIMER], profiles=[newest]) if r.title == "Retimer")
        self.assertEqual((r.measured, r.brief), ("10.00", "Up to date"))
        self.assertFalse(any(r.title == "USB4 Retimer" for r in fw_rows(fwupd=[RETIMER], profiles=[newest])))

    def test_usb_release_as_version(self):
        r = self.row(fw_rows([DJ_USB], profiles=[DJ]), "firmware.usb:2b73:0041")
        self.assertEqual((r.measured, r.brief), ("1.14", "Up to date"))
        self.assertNotIn("USB release number", r.note or "")
        newer = device("AlphaTheta DDJ-FLX10", DJ.match, installed_version_from="usb-release", latest_firmware="1.15")
        r = self.row(fw_rows([DJ_USB], profiles=[newer]), "firmware.usb:2b73:0041")
        self.assertEqual((r.brief, r.expected), ("Update available", "1.15"))

    def test_a_release_in_hex_is_compared_as_far_as_it_goes(self):
        mouse = UsbDevice(path="3-1", vendor_id="1b1c", product_id="1b9e", release="1.12", release_hex="1.18")
        for newest, brief in (("1.18.42", "Up to date"), ("1.18", "Up to date"), ("1.19.2", "Update available"),
                              ("1.180.1", "Update available")):
            p = device("Mouse", {"usb": ["1b1c:1b9e"]}, installed_version_from="usb-release-hex", latest_firmware=newest)
            r = self.row(fw_rows([mouse], profiles=[p]), "firmware.usb:1b1c:1b9e")
            self.assertEqual((r.measured, r.expected, r.brief), ("1.18", newest, brief))
            self.assertEqual("last number isn't compared" in (r.note or ""), newest == "1.18.42")

    def test_usb_release_missing_stays_unknown(self):
        bare = UsbDevice(**{**DJ_USB.__dict__, "release": None})
        r = self.row(fw_rows([bare], profiles=[DJ]), "firmware.usb:2b73:0041")
        self.assertEqual(r.brief, "Check by hand")

    def test_unconfirmed_usb_release_is_only_a_note(self):
        weak = Profile(path=DJ.path, kind="device", name=DJ.name, match=DJ.match,
                       facts={"installed_version_from": fact("installed_version_from", "usb-release", "observed"),
                              "latest_firmware": fact("latest_firmware", "1.14")})
        r = self.row(fw_rows([DJ_USB], profiles=[weak]), "firmware.usb:2b73:0041")
        self.assertEqual(r.brief, "Check by hand")

    def test_fwupd_reading_beats_usb_release(self):
        dj_fwupd = FwupdDevice(name="DDJ-FLX10", vendor="AlphaTheta Corporation", version="1.13", plugin="dfu",
                               usb_id="2b73:0041", updatable=True)
        r = self.row(fw_rows([DJ_USB], [dj_fwupd], [DJ]), "firmware.usb:2b73:0041")
        self.assertEqual(r.measured, "1.13")


RETIMER_CAPSULE = FwupdDevice(name="UEFI Device Firmware", vendor="Lenovo", version="1.3.16.0", plugin="uefi_capsule",
                              supported=True, updatable=True, instance_ids=("7E5534A3-2069-414B-90B6-3E365D2CCD09",))


class OnePartManyReadingsTests(unittest.TestCase):
    """A part fwupd sees twice (a retimer: its UEFI capsule and its Thunderbolt view) is one row."""
    def setUp(self):
        patcher = mock.patch("onspec.checks.firmware.today", lambda: TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_the_catalog_known_reading_speaks_for_the_part(self):
        retimer = Profile(path="device/r.toml", kind="device", name="ThinkPad X1 Carbon Gen 10 USB4 retimer",
                          match={"fwupd": ["7e5534a3-2069-414b-90b6-3e365d2ccd09", "THUNDERBOLT\\VEN_8087&DEV_15EE"]})
        rows = fw_rows(fwupd=THINKPAD[:4] + [RETIMER, RETIMER_CAPSULE], profiles=[retimer])
        mine = [r for r in rows if r.title == retimer.name]
        self.assertEqual(len(mine), 1, [r.title for r in rows])
        self.assertEqual((mine[0].measured, mine[0].brief), ("1.3.16.0", "Up to date"))
        self.assertFalse(any(r.measured in ("10.00",) or "UEFI device firmware" in r.title for r in rows))


class ReviewFixTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch("onspec.checks.firmware.today", lambda: TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def dock_rows(self, *readings):
        rows = fw_rows([DOCK_USB], list(readings), [DOCK])
        return [r for r in rows if r.title == DOCK.name]

    def test_a_part_fwupd_reads_twice_is_one_row(self):
        by_usb = FwupdDevice(name="Thunderbolt Dock 96W", vendor="OWC", version="38.00", plugin="thunderbolt",
                             usb_id="1e91:de4a", updatable=True)
        self.assertEqual(len(self.dock_rows(by_usb, DOCK_HUB)), 1)
        twin = FwupdDevice(**{**DOCK_HUB.__dict__, "name": "USB4 hub"})
        self.assertEqual(len(self.dock_rows(DOCK_HUB, twin)), 1)

    def test_the_catalog_known_reading_speaks_for_a_usb_part(self):
        known = FwupdDevice(**{**DOCK_HUB.__dict__, "supported": True, "version": "38.0", "update": "39.0"})
        rows = self.dock_rows(FwupdDevice(**{**DOCK_HUB.__dict__, "version": "1.0"}), known)
        self.assertEqual([(r.measured, r.expected) for r in rows], [("38.0", "39.0")])


class GenericRetimerTests(unittest.TestCase):
    """The retimer chip is Intel's, in many laptops: its row is named for the chip, not one laptop."""
    def setUp(self):
        patcher = mock.patch("onspec.checks.firmware.today", lambda: TODAY)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_shipped_retimer_profile_is_named_for_the_chip(self):
        import os
        from onspec.profiles import load_profiles
        from tests import REPO
        profiles = [p for p in load_profiles(os.path.join(REPO, "profiles")) if p.kind == "device"]
        rows = fw_rows(fwupd=[RETIMER], profiles=profiles)
        retimer = [r for r in rows if r.measured == "10.00"]
        self.assertEqual([r.title for r in retimer], ["Intel USB4 retimer"])
        self.assertNotIn("lenovo", (retimer[0].fix or "").lower())


class PlainNoteTests(unittest.TestCase):
    def test_an_unconfirmed_usb_release_note_is_plain(self):
        from onspec.checks.base import profile_fact
        p = Profile("d.toml", "device", "DDJ", {"usb": ["2b73:0041"]},
                    facts={"installed_version_from": Fact("installed_version_from", "usb-release", "observed", "https://x", confirmations=1)})
        _, note = profile_fact(ProfileSet([p]), p, "installed_version_from")
        self.assertNotIn("usb-release", note)
        self.assertIn("its USB release number is its firmware version", note)
        self.assertIn("1 of 3 confirmations", note)


AVAILABLE = "/usr/share/ModemManager/fcc-unlock.available.d/14c3:4d75"
ENABLED = "/etc/ModemManager/fcc-unlock.d/14c3:4d75"
LOCKED = json.dumps({"modem": {"generic": {"manufacturer": "mtk", "model": "MBIM [14C3:4D75]",
                                           "revision": "81600.0000.00.29.23.06_TM", "state": "disabled",
                                           "power-state": "low", "equipment-identifier": "350000000000000",
                                           "own-numbers": ["+15550000000"]}}})


class FccLockTests(unittest.TestCase):
    """Lenovo ships its modems FCC-locked: ModemManager won't switch one on until an unlock runs."""
    def probe(self, *extra, mmcli=LOCKED, operstate="down"):
        files = {f"{WWAN}/uevent": "DEVTYPE=wwan\nINTERFACE=wwan0\n", f"{WWAN}/operstate": f"{operstate}\n",
                 f"{WWAN}/device/../../vendor": "0x14c3\n", f"{WWAN}/device/../../device": "0x4d75\n"}
        return make_probe({**files, **{path: "" for path in extra}}, {"mmcli-modem": mmcli})

    def modem(self, *extra, mmcli=LOCKED, operstate="down"):
        from onspec.detect.network import detect_nics
        return next(n for n in detect_nics(self.probe(*extra, mmcli=mmcli, operstate=operstate)) if n.name == "wwan0")

    def test_the_modems_state_and_its_unlock_are_read(self):
        nic = self.modem(AVAILABLE)
        self.assertEqual((nic.modem_state, nic.fcc_unlock), ("disabled", "off"))
        self.assertEqual(self.modem(AVAILABLE, ENABLED).fcc_unlock, "on")
        self.assertIsNone(self.modem().fcc_unlock)          # ModemManager has no unlock for it

    def test_the_snapshot_keeps_the_state_and_nothing_personal(self):
        from onspec.detect.network import scrub_modem
        kept = scrub_modem(LOCKED)
        self.assertIn('"state": "disabled"', kept)
        self.assertNotIn("350000000000000", kept)
        self.assertNotIn("+1555", kept)

    def test_a_locked_modem_says_so_and_how_to_unlock_it(self):
        from onspec.checks import run_checks
        from onspec.model import Hardware
        r = next(x for x in run_checks(Hardware(nics=[self.modem(AVAILABLE)]), ProfileSet([]), set())
                 if x.id == "network.wwan:wwan0")
        self.assertEqual(r.measured, "off: FCC-locked")
        for needed in ("fcc-unlock.d/14c3:4d75", "tinyxxd", "systemctl restart ModemManager", "lenovo-wwan-unlock"):
            self.assertIn(needed, r.fix)

    def test_a_connected_modem_says_connected_though_its_link_state_is_unknown(self):
        from onspec.checks import run_checks
        from onspec.model import Hardware
        connected = LOCKED.replace('"state": "disabled"', '"state": "connected"').replace('"low"', '"on"')
        nic = self.modem(AVAILABLE, ENABLED, mmcli=connected, operstate="unknown")
        r = next(x for x in run_checks(Hardware(nics=[nic]), ProfileSet([]), set()) if x.id == "network.wwan:wwan0")
        self.assertEqual(r.measured, "connected")

    def test_a_blocked_radio_is_not_called_fcc_locked(self):
        from onspec.checks import run_checks
        from onspec.model import Hardware
        blocked = {"/sys/class/rfkill/rfkill1/type": "wwan\n", "/sys/class/rfkill/rfkill1/soft": "1\n",
                   "/sys/class/rfkill/rfkill1/hard": "0\n"}
        files = {f"{WWAN}/uevent": "DEVTYPE=wwan\nINTERFACE=wwan0\n", f"{WWAN}/operstate": "down\n",
                 f"{WWAN}/device/../../vendor": "0x14c3\n", f"{WWAN}/device/../../device": "0x4d75\n",
                 AVAILABLE: "", **blocked}
        from onspec.detect.network import detect_nics
        nic = next(n for n in detect_nics(make_probe(files, {"mmcli-modem": LOCKED})) if n.name == "wwan0")
        r = next(x for x in run_checks(Hardware(nics=[nic]), ProfileSet([]), set()) if x.id == "network.wwan:wwan0")
        self.assertEqual((r.measured, r.fix), ("not connected", None))

    def test_the_lock_is_called_likely_and_its_link_can_be_remade(self):
        from onspec.checks import run_checks
        from onspec.model import Hardware
        r = next(x for x in run_checks(Hardware(nics=[self.modem(AVAILABLE)]), ProfileSet([]), set())
                 if x.id == "network.wwan:wwan0")
        self.assertIn("probably", r.why)
        self.assertIn("sudo ln -sf ", r.fix)

    def test_a_modem_switched_off_by_choice_is_just_not_connected(self):
        from onspec.checks import run_checks
        from onspec.model import Hardware
        r = next(x for x in run_checks(Hardware(nics=[self.modem(AVAILABLE, ENABLED)]), ProfileSet([]), set())
                 if x.id == "network.wwan:wwan0")
        self.assertEqual((r.measured, r.fix), ("not connected", None))


if __name__ == "__main__":
    unittest.main()
