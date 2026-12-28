# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json
import unittest

from onspec.detect.network import detect_nics
from onspec.detect.storage import detect_drives
from tests.helpers import make_probe


def v(t, d):
    return {"type": t, "data": d}


def nvme_files(n, model, parent="/sys/devices/pci0000:00/0000:00:01.2"):
    base = f"/sys/class/nvme/nvme{n}"
    return {f"{base}/model": model + "   \n", f"{base}/firmware_rev": "8B2QJXD7\n",
            f"{base}/device/current_link_speed": "16.0 GT/s PCIe\n",
            f"{base}/device/current_link_width": "4\n",
            f"{base}/device/max_link_speed": "16.0 GT/s PCIe\n",
            f"{base}/device/max_link_width": "4\n",
            f"{base}/device/parent": parent + "\n",
            f"{parent}/max_link_speed": "16.0 GT/s PCIe\n",
            f"{parent}/max_link_width": "4\n"}


def udisks(models):
    objs = {}
    for i, model in enumerate(models):
        objs[f"/org/freedesktop/UDisks2/drives/Drive_{i}"] = {
            "org.freedesktop.UDisks2.Drive": {"Model": v("s", model)},
            "org.freedesktop.UDisks2.NVMe.Controller": {"SmartCriticalWarning": v("as", [])},
        }
    objs["/org/freedesktop/UDisks2/block_devices/nvme0n1"] = {
        "org.freedesktop.UDisks2.Block": {}}
    return json.dumps({"type": "a{oa{sa{sv}}}", "data": [objs]})


SMART = json.dumps({"type": "a{sv}", "data": [{
    "percent_used": v("y", 0), "media_errors": v("t", 0), "avail_spare": v("y", 100),
    "spare_thresh": v("y", 10), "wctemp": v("q", 355)}]})


class StorageTests(unittest.TestCase):
    def test_nvme_desktop(self):
        p = make_probe(nvme_files(0, "Samsung SSD 990 PRO 4TB"), {
            "udisks-objects": udisks(["Samsung SSD 990 PRO 4TB"]),
            "udisks-smart___org_freedesktop_UDisks2_drives_Drive_0": SMART,
            "fstrim-timer": "enabled\n",
            "findmnt-root": "rw,noatime,compress=zstd:3,ssd,space_cache=v2\n"})
        drives = detect_drives(p)
        self.assertEqual(len(drives), 1)
        d = drives[0]
        self.assertEqual((d.name, d.kind, d.model, d.firmware), ("nvme0", "nvme",
                         "Samsung SSD 990 PRO 4TB", "8B2QJXD7"))
        self.assertEqual((d.link.cur_gen, d.link.cur_width, d.link.expected_gen), (4, 4, 4))
        self.assertEqual(d.smart, {"percent_used": 0, "media_errors": 0, "avail_spare": 100,
                                   "spare_thresh": 10, "critical_warning": 0, "wctemp": 355})
        self.assertAlmostEqual(d.warn_temp_c, 81.85)
        self.assertIs(d.trim, True)

    def test_critical_warning_counts_flags(self):
        objs = json.loads(udisks(["M"]))
        ctrl = objs["data"][0]["/org/freedesktop/UDisks2/drives/Drive_0"]["org.freedesktop.UDisks2.NVMe.Controller"]
        ctrl["SmartCriticalWarning"] = v("as", ["spare", "temperature"])
        p = make_probe(nvme_files(0, "M"), {"udisks-objects": json.dumps(objs),
                                            "udisks-smart___org_freedesktop_UDisks2_drives_Drive_0": SMART})
        self.assertEqual(detect_drives(p)[0].smart["critical_warning"], 2)

    def test_two_drives_one_without_smart(self):
        files = nvme_files(0, "Samsung SSD 990 PRO 4TB")
        files.update(nvme_files(1, "WD_BLACK SN850X 2TB"))
        p = make_probe(files, {"udisks-objects": udisks(["Samsung SSD 990 PRO 4TB"]),
                               "udisks-smart___org_freedesktop_UDisks2_drives_Drive_0": SMART})
        drives = detect_drives(p)
        self.assertEqual([d.name for d in drives], ["nvme0", "nvme1"])
        self.assertIsNotNone(drives[0].smart)
        self.assertIsNone(drives[1].smart)
        self.assertIsNone(drives[1].warn_temp_c)

    def test_identical_drives_matched_by_block_device(self):
        files = nvme_files(0, "Samsung SSD 990 PRO 4TB")
        files.update(nvme_files(1, "Samsung SSD 990 PRO 4TB"))
        objs = json.loads(udisks(["Samsung SSD 990 PRO 4TB", "Samsung SSD 990 PRO 4TB"]))
        o = objs["data"][0]
        dev = lambda s: v("ay", list(s.encode()) + [0])
        # udisks orders drives by serial: Drive_0 is nvme1, Drive_1 is nvme0
        o["/org/freedesktop/UDisks2/block_devices/nvme1n1"] = {"org.freedesktop.UDisks2.Block": {
            "Device": dev("/dev/nvme1n1"), "Drive": v("o", "/org/freedesktop/UDisks2/drives/Drive_0")}}
        o["/org/freedesktop/UDisks2/block_devices/nvme0n1"] = {"org.freedesktop.UDisks2.Block": {
            "Device": dev("/dev/nvme0n1"), "Drive": v("o", "/org/freedesktop/UDisks2/drives/Drive_1")}}
        worn = SMART.replace('"percent_used": {"type": "y", "data": 0}', '"percent_used": {"type": "y", "data": 50}')
        p = make_probe(files, {"udisks-objects": json.dumps(objs),
                               "udisks-smart___org_freedesktop_UDisks2_drives_Drive_0": worn,
                               "udisks-smart___org_freedesktop_UDisks2_drives_Drive_1": SMART})
        drives = {d.name: d for d in detect_drives(p)}
        self.assertEqual(drives["nvme0"].smart["percent_used"], 0)
        self.assertEqual(drives["nvme1"].smart["percent_used"], 50)

    def test_identical_drives_without_block_info_get_no_smart(self):
        files = nvme_files(0, "M")
        files.update(nvme_files(1, "M"))
        p = make_probe(files, {"udisks-objects": udisks(["M", "M"]),
                               "udisks-smart___org_freedesktop_UDisks2_drives_Drive_0": SMART,
                               "udisks-smart___org_freedesktop_UDisks2_drives_Drive_1": SMART})
        self.assertEqual([d.smart for d in detect_drives(p)], [None, None])

    def test_a_drives_size_is_read(self):
        files = {**nvme_files(0, "Samsung SSD 990 PRO 4TB"), "/sys/class/nvme/nvme0/nvme0n1/size": "7814037168\n",
                 "/sys/block/sda/queue/rotational": "0\n", "/sys/block/sda/device/model": "Samsung SSD 870\n",
                 "/sys/block/sda/removable": "0\n", "/sys/block/sda/size": "1000215216\n"}
        self.assertEqual([(d.name, d.size_bytes) for d in detect_drives(make_probe(files))],
                         [("nvme0", 4000787030016), ("sda", 512110190592)])

    def test_a_drive_saved_before_sizes_were_read_has_none(self):
        for size in (None, "0\n", "x\n"):
            files = nvme_files(0, "Samsung SSD 990 PRO 4TB")
            if size:
                files["/sys/class/nvme/nvme0/nvme0n1/size"] = size
            self.assertIsNone(detect_drives(make_probe(files))[0].size_bytes, size)

    def test_sata_drive(self):
        p = make_probe({"/sys/block/sda/queue/rotational": "0\n",
                        "/sys/block/sda/device/model": "Samsung SSD 870\n",
                        "/sys/block/sda/device/rev": "SVT02B6Q\n",
                        "/sys/block/sda/removable": "0\n",
                        "/sys/block/loop0/queue/rotational": "0\n"},
                       {"findmnt-root": "rw,discard\n"})
        drives = detect_drives(p)
        self.assertEqual([(d.name, d.kind, d.link, d.smart) for d in drives],
                         [("sda", "sata", None, None)])
        self.assertIs(drives[0].trim, True)

    def test_card_reader_skipped(self):
        p = make_probe({"/sys/block/sdb/queue/rotational": "1\n",
                        "/sys/block/sdb/removable": "1\n",
                        "/sys/block/sdb/device/model": "MassStorageClass\n"})
        self.assertEqual(detect_drives(p), [])

    def test_no_udisks(self):
        d = detect_drives(make_probe(nvme_files(0, "M")))[0]
        self.assertIsNone(d.smart)
        self.assertIsNone(d.trim)

    def test_garbage_udisks(self):
        p = make_probe(nvme_files(0, "M"), {"udisks-objects": "Failed to connect to bus"})
        self.assertIsNone(detect_drives(p)[0].smart)


NET = "/sys/class/net"
IW = """Connected to 00:11:22:33:44:55 (on wlp6s0)
\tSSID: HomeNet
\tfreq: 5200.0
\tRX: 1234 bytes (5 packets)
\tsignal: -52 dBm
\trx bitrate: 1441.3 MBit/s 80MHz HE-MCS 11 HE-NSS 2 HE-GI 0 HE-DCM 0
\ttx bitrate: 2161.3 MBit/s 160MHz HE-MCS 10 HE-NSS 2 HE-GI 0 HE-DCM 0
"""


def nic_files():
    return {
        f"{NET}/enp7s0/device/vendor": "0x8086\n", f"{NET}/enp7s0/device/device": "0x15f3\n",
        f"{NET}/enp7s0/device/uevent": "DRIVER=igc\nPCI_ID=8086:15F3\n",
        f"{NET}/enp7s0/speed": "-1\n", f"{NET}/enp7s0/operstate": "down\n",
        f"{NET}/enp10s0f3u4u3/device/uevent": "DRIVER=r8152\nINTERFACE=255/255/0\n",
        # live, device/.. is the USB device directory; in a fixture it is the iface dir
        f"{NET}/enp10s0f3u4u3/idVendor": "0bda\n", f"{NET}/enp10s0f3u4u3/idProduct": "8153\n",
        f"{NET}/enp10s0f3u4u3/speed": "1000\n", f"{NET}/enp10s0f3u4u3/operstate": "up\n",
        f"{NET}/wlp6s0/device/vendor": "0x8086\n", f"{NET}/wlp6s0/device/device": "0x2723\n",
        f"{NET}/wlp6s0/device/uevent": "DRIVER=iwlwifi\n",
        f"{NET}/wlp6s0/wireless/x": "", f"{NET}/wlp6s0/operstate": "up\n",
        f"{NET}/lo/operstate": "unknown\n",
    }


class NetworkTests(unittest.TestCase):
    def test_nics_desktop(self):
        nics = {n.name: n for n in detect_nics(make_probe(nic_files(), {"iw-link__wlp6s0": IW}))}
        self.assertEqual(sorted(nics), ["enp10s0f3u4u3", "enp7s0", "wlp6s0"])
        igc = nics["enp7s0"]
        self.assertEqual((igc.kind, igc.bus, igc.vendor_id, igc.device_id, igc.driver, igc.state),
                         ("wired", "pci", "8086", "15f3", "igc", "down"))
        self.assertIsNone(igc.speed_mbps)
        usb = nics["enp10s0f3u4u3"]
        self.assertEqual((usb.bus, usb.vendor_id, usb.device_id, usb.driver, usb.speed_mbps),
                         ("usb", "0bda", "8153", "r8152", 1000))
        wifi = nics["wlp6s0"]
        self.assertEqual(wifi.kind, "wifi")
        self.assertEqual(wifi.wifi, {"freq_mhz": 5200.0, "rx_mbps": 1441.3, "tx_mbps": 2161.3})

    def test_wifi_has_no_ssid_or_bssid(self):
        wifi = [n for n in detect_nics(make_probe(nic_files(), {"iw-link__wlp6s0": IW}))
                if n.kind == "wifi"][0]
        self.assertNotIn("HomeNet", repr(wifi))
        self.assertNotIn("00:11:22", repr(wifi))

    def test_no_iw(self):
        wifi = [n for n in detect_nics(make_probe(nic_files())) if n.kind == "wifi"][0]
        self.assertIsNone(wifi.wifi)
        self.assertIsNone(detect_nics(make_probe(nic_files(), {"iw-link__wlp6s0": "Not connected.\n"}))[2].wifi)


    def test_a_pci_adapter_reads_its_card_makers_subsystem(self):
        files = dict(nic_files(), **{f"{NET}/wlp6s0/device/subsystem_vendor": "0x8086\n",
                                     f"{NET}/wlp6s0/device/subsystem_device": "0x0090\n"})
        nics = {n.name: n for n in detect_nics(make_probe(files))}
        self.assertEqual(nics["wlp6s0"].subsystem_id, "8086:0090")
        self.assertIsNone(nics["enp7s0"].subsystem_id)          # not read: none in the snapshot
        self.assertIsNone(nics["enp10s0f3u4u3"].subsystem_id)   # USB has none


class NetworkModelTests(unittest.TestCase):
    """An adapter's own name, so two adapters on one driver aren't both "Wi-Fi adapter (iwlwifi)"."""

    def test_a_pci_adapter_is_named_from_the_pci_database(self):
        files = nic_files()
        files[f"{NET}/wlp6s0/device/uevent"] = "DRIVER=iwlwifi\nPCI_SLOT_NAME=0000:06:00.0\n"
        row = '06:00.0 "Network controller" "Intel Corporation" "Wi-Fi 6 AX200" -r1a "Intel Corporation" "Wi-Fi 6 AX200NGW"\n'
        nics = {n.name: n for n in detect_nics(make_probe(files, {"lspci-device__0000_06_00.0": row}))}
        self.assertEqual(nics["wlp6s0"].model, "Intel Wi-Fi 6 AX200")
        self.assertIsNone(nics["enp7s0"].model)       # no slot in the snapshot: not asked

    def test_a_pci_adapter_the_database_does_not_know_has_no_model(self):
        files = nic_files()
        files[f"{NET}/wlp6s0/device/uevent"] = "DRIVER=iwlwifi\nPCI_SLOT_NAME=0000:06:00.0\n"
        row = '06:00.0 "Network controller" "Intel Corporation" "Device 2723"\n'
        nics = {n.name: n for n in detect_nics(make_probe(files, {"lspci-device__0000_06_00.0": row}))}
        self.assertIsNone(nics["wlp6s0"].model)

    def test_a_slot_that_is_not_a_pci_address_is_never_passed_to_lspci(self):
        files = nic_files()
        files[f"{NET}/wlp6s0/device/uevent"] = "DRIVER=iwlwifi\nPCI_SLOT_NAME=-s 0; x\n"
        self.assertIsNone({n.name: n for n in detect_nics(make_probe(files))}["wlp6s0"].model)

    def test_a_usb_adapter_is_named_by_its_maker_and_product(self):
        files = nic_files()
        files[f"{NET}/enp10s0f3u4u3/manufacturer"] = "Realtek\n"
        files[f"{NET}/enp10s0f3u4u3/product"] = "USB 10/100/1000 LAN\n"
        nics = {n.name: n for n in detect_nics(make_probe(files))}
        self.assertEqual(nics["enp10s0f3u4u3"].model, "Realtek USB 10/100/1000 LAN")


class ThunderboltNetworkTests(unittest.TestCase):
    """Networking over a Thunderbolt cable: a service of the link, not a USB or PCI adapter."""
    def files(self):
        base = f"{NET}/thunderbolt0"
        return {f"{base}/device/uevent": "DEVTYPE=thunderbolt_service\nDRIVER=thunderbolt-net\n"
                                         "MODALIAS=tbsvc:knetworkp00000001v00000001r00000001\n",
                f"{base}/device/key": "network\n", f"{base}/device/prtcid": "1\n",
                f"{base}/speed": "40000\n", f"{base}/operstate": "up\n"}

    def test_it_is_read_as_a_thunderbolt_service(self):
        nic = detect_nics(make_probe(self.files()))[0]
        self.assertEqual((nic.name, nic.kind, nic.bus, nic.vendor_id, nic.device_id, nic.driver, nic.speed_mbps),
                         ("thunderbolt0", "wired", "thunderbolt", "network", "1", "thunderbolt-net", 40000))


if __name__ == "__main__":
    unittest.main()
