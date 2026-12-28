# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import io
import json
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

from onspec.cli import main
from onspec.detect import detect_all
from onspec.probe import Probe, RecordingProbe
from onspec.sanitize import collect_secrets, sanitize_text, sanitize_tree
from onspec.snapshot import minimise_commands, take_snapshot
from tests.helpers import make_probe

MAC = "02:00:00:00:00:01"
UUID = "01234567-89ab-4cde-8f01-23456789abcd"
DRIVE_OBJ = "/org/freedesktop/UDisks2/drives/Samsung_SSD_990_PRO_4TB_TESTSERIAL0001"


def tmpdir(test):
    d = tempfile.mkdtemp(prefix="onspec-snap-")
    test.addCleanup(shutil.rmtree, d, True)
    return d


def v(t, d):
    return {"type": t, "data": d}


def edid_with_serial():
    b = bytearray(128)
    b[0:8] = bytes([0, 255, 255, 255, 255, 255, 255, 0])
    b[8], b[9] = 0x4C, 0x2D                      # "SAM"
    b[10], b[11] = 0xEC, 0x71
    b[12:16] = (0x30303030).to_bytes(4, "little")   # numeric serial
    b[54:57], b[57] = b"\x00\x00\x00", 0xFF        # serial-number descriptor
    b[59:72] = b"MONSERIAL0001\n  "
    b[72:75], b[75] = b"\x00\x00\x00", 0xFC        # name descriptor
    b[77:90] = b"Odyssey G8\n  "
    b[126] = 1                                   # one extension block follows
    b[127] = (-sum(b[:127])) % 256
    return bytes(b) + b"\x70" + b"DISPLAYID-SERIAL-HERE".ljust(127, b"\x00")


def stand_in():
    """A synthetic 'live' machine: files and commands, with personal data in them."""
    nvme = "/sys/class/nvme/nvme0"
    bridge = "/sys/devices/pci0000:00/0000:00:01.2"
    udisks = {"type": "a{oa{sa{sv}}}", "data": [{
        DRIVE_OBJ: {"org.freedesktop.UDisks2.Drive": {"Model": v("s", "Samsung SSD 990 PRO 4TB"),
                                                      "Serial": v("s", "TESTSERIAL0001"),
                                                      "Id": v("s", "Samsung-SSD-990-PRO-4TB-TESTSERIAL0001")},
                    "org.freedesktop.UDisks2.NVMe.Controller": {"SmartCriticalWarning": v("as", []),
                                                                "SmartTemperature": v("q", 319)}},
        "/org/freedesktop/UDisks2/block_devices/nvme0n1p2": {
            "org.freedesktop.UDisks2.Block": {"IdLabel": v("s", "Erics Photos")},
            "org.freedesktop.UDisks2.Filesystem": {"MountPoints": v("aay", [[47, 104, 111, 109, 101]])}},
    }]}
    smart = {"type": "a{sv}", "data": [{"percent_used": v("y", 0), "media_errors": v("t", 0),
                                         "avail_spare": v("y", 100), "spare_thresh": v("y", 10),
                                         "wctemp": v("q", 355)}]}
    mons = [{"name": "HDMI-A-1", "make": "Samsung Electric Company", "model": "Odyssey G8",
             "serial": "MONSERIAL0001", "description": "Samsung Electric Company Odyssey G8 MONSERIAL0001",
             "width": 3840, "height": 2160, "refreshRate": 120.0, "vrr": False, "disabled": False,
             "availableModes": ["3840x2160@120.00Hz"], "hardwareDetails": {"hdr": True, "vrrCapable": True}}]
    iw = (f"Connected to {MAC.lower()} (on wlp6s0)\n\tSSID: ExampleSSID\n\tfreq: 5200.0\n"
          "\trx bitrate: 1441.3 MBit/s\n\ttx bitrate: 2161.3 MBit/s\n")
    files = {
        "/proc/cpuinfo": "vendor_id\t: AuthenticAMD\ncpu family\t: 25\nmodel\t\t: 33\n",
        "/proc/sys/kernel/random/boot_id": UUID + "\n",
        "/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c": b"\x06\x00\x00\x00\x00",
        "/sys/class/drm/card1-HDMI-A-1/edid": edid_with_serial(),
        "/sys/bus/i2c/drivers/ee1004/8-0050/eeprom": bytes(325) + b"\x12\x34\x56\x78" + bytes(183),
        f"{nvme}/model": "Samsung SSD 990 PRO 4TB\n", f"{nvme}/firmware_rev": "8B2QJXD7\n",
        f"{nvme}/device/current_link_speed": "16.0 GT/s PCIe\n", f"{nvme}/device/current_link_width": "4\n",
        f"{nvme}/device/max_link_speed": "16.0 GT/s PCIe\n", f"{nvme}/device/max_link_width": "4\n",
        f"{nvme}/device/parent": bridge + "\n",
        f"{bridge}/max_link_speed": "16.0 GT/s PCIe\n", f"{bridge}/max_link_width": "4\n",
        "/sys/class/net/wlp6s0/device/vendor": "0x8086\n", "/sys/class/net/wlp6s0/device/device": "0x2723\n",
        "/sys/class/net/wlp6s0/wireless/x": "", "/sys/class/net/wlp6s0/operstate": "up\n",
        "/sys/class/net/enp10s0f3u4u3/device/uevent": "DRIVER=r8152\n",
        "/sys/class/net/enp10s0f3u4u3/idVendor": "0bda\n", "/sys/class/net/enp10s0f3u4u3/idProduct": "8153\n",
        "/sys/class/net/enp10s0f3u4u3/operstate": "up\n", "/sys/class/net/enp10s0f3u4u3/speed": "1000\n",
        "/sys/class/hwmon/hwmon1/name": "k10temp\n", "/sys/class/hwmon/hwmon1/temp1_input": "50000\n",
        "/dev/kvm": "",
        "/sys/class/net/wg-grandmas-house/operstate": "unknown\n",
    }
    commands = {"udisks-objects": json.dumps(udisks),
                "udisks-smart__" + DRIVE_OBJ.replace("/", "_"): json.dumps(smart),
                "hyprctl-monitors": json.dumps(mons), "iw-link__wlp6s0": iw,
                "fstrim-timer": "enabled\n",
                "fwupd-remotes": json.dumps({"Remotes": [
                    {"Id": "lvfs", "Mtime": 1797882311, "FilenameCache": "/home/alice/.cache/fwupd/lvfs.xml.zst"},
                    {"Id": "vendor-private", "Mtime": 1797800000, "Username": "alice", "Password": "REMOTEPASS9",
                     "MetadataUri": "https://alice:REMOTETOKEN9@fw.example.com/firmware.xml.gz"}]}),
                "udevadm-dmi": "E: MEMORY_DEVICE_0_SIZE=34359738368\nE: MEMORY_DEVICE_0_SERIAL_NUMBER=ABC12345\n"}
    return make_probe(files, commands)


SECRETS = ["TESTSERIAL0001", "MONSERIAL0001", "ExampleSSID", "ABC12345"]


def all_text(root):
    chunks = []
    for dirpath, dirnames, filenames in os.walk(root):
        chunks += dirnames + filenames
        for name in filenames:
            with open(os.path.join(dirpath, name), "rb") as f:
                chunks.append(f.read().decode("utf-8", errors="replace"))
    return "\n".join(chunks)


class SanitizeTests(unittest.TestCase):
    def test_sanitize_text(self):
        text = f"MONSERIAL0001 and {MAC} and {UUID} and ExampleSSID then MONSERIAL0001"
        out = sanitize_text(text, ["MONSERIAL0001", "ExampleSSID"])
        for s in ("MONSERIAL0001", MAC, UUID, "ExampleSSID"):
            self.assertNotIn(s, out)
        self.assertEqual(out.count("REDACTED-1"), 2)
        self.assertIn("REDACTED-2", out)
        self.assertIn("00:00:00:00:00:00", out)
        self.assertIn("00000000-0000-0000-0000-000000000000", out)

    def test_sanitize_tree_renames_files(self):
        d = tmpdir(self)
        name = "udisks-smart___org_freedesktop_UDisks2_drives_Samsung_SSD_990_PRO_4TB_TESTSERIAL0001.txt"
        os.makedirs(os.path.join(d, "cmd"))
        with open(os.path.join(d, "cmd", name), "w") as f:
            f.write("serial TESTSERIAL0001\n")
        with open(os.path.join(d, "cmd", "edid.bin"), "wb") as f:
            f.write(b"\xff\x00\xfe binary")
        sanitize_tree(d, ["TESTSERIAL0001"])
        files = os.listdir(os.path.join(d, "cmd"))
        self.assertIn(name.replace("TESTSERIAL0001", "REDACTED-1"), files)
        with open(os.path.join(d, "cmd", name.replace("TESTSERIAL0001", "REDACTED-1"))) as f:
            self.assertEqual(f.read(), "serial REDACTED-1\n")
        with open(os.path.join(d, "cmd", "edid.bin"), "rb") as f:
            self.assertEqual(f.read(), b"\xff\x00\xfe binary")

    def test_hyprctl_description_is_sanitized(self):
        text = json.dumps([{"serial": "MONSERIAL0001",
                            "description": "Samsung Electric Company Odyssey G8 MONSERIAL0001"}])
        out = json.loads(sanitize_text(text, ["MONSERIAL0001"]))
        self.assertEqual(out[0]["serial"], "REDACTED-1")
        self.assertEqual(out[0]["description"], "Samsung Electric Company Odyssey G8 REDACTED-1")

    def test_placeholders_and_short_values_dropped(self):
        p = make_probe({"/proc/sys/kernel/hostname": "examplehost\n",
                        "/sys/class/dmi/id/board_serial": "Default string\n",
                        "/sys/class/dmi/id/product_serial": "To be filled by O.E.M.\n",
                        "/sys/class/dmi/id/chassis_serial": "0\n",
                        "/sys/class/dmi/id/product_uuid": "00000000\n",
                        "/sys/class/nvme/nvme0/serial": "TESTSERIAL0001  \n"},
                       {"hyprctl-monitors": json.dumps([{"serial": "MONSERIAL0001"}]),
                        "iw-link__wlp6s0": "Connected to x\n\tSSID: ExampleSSID\n"})
        os.makedirs(os.path.join(p.root, "sys/class/net/wlp6s0/wireless"))
        secrets = collect_secrets(p)
        for s in ("examplehost", "TESTSERIAL0001", "MONSERIAL0001", "ExampleSSID"):
            self.assertIn(s, secrets)
        for s in ("Default string", "To be filled by O.E.M.", "0", "", "00000000"):
            self.assertNotIn(s, secrets)


class SnapshotTests(unittest.TestCase):
    def test_recording_probe_round_trip(self):
        live = stand_in()
        rec = RecordingProbe(live)
        before = detect_all(rec)
        dest = tmpdir(self)
        rec.write(dest)
        replay = Probe(root=os.path.join(dest, "fs"), commands_dir=os.path.join(dest, "cmd"))
        self.assertEqual(detect_all(replay), before)
        self.assertEqual(before.drives[0].smart["percent_used"], 0)
        self.assertEqual(before.nics[0].vendor_id, "0bda")

    def test_take_snapshot_has_no_personal_data(self):
        live = stand_in()
        dest = os.path.join(tmpdir(self), "snap")
        take_snapshot(dest, probe=live, secrets=SECRETS + ["examplehost"])
        text = all_text(dest)
        for s in SECRETS + [MAC.lower(), UUID, "Erics Photos", "Samsung-SSD-990-PRO-4TB-TESTSERIAL0001"]:
            self.assertNotIn(s, text)
        with open(os.path.join(dest, "meta.json")) as f:
            meta = json.load(f)
        self.assertEqual(set(meta), {"onspec_version", "captured_at", "note"})
        self.assertEqual(meta["note"], "sanitized")
        with open(os.path.join(dest, "fs/sys/class/drm/card1-HDMI-A-1/edid"), "rb") as f:
            edid = f.read()
        self.assertEqual(edid[:12], edid_with_serial()[:12])
        self.assertEqual(edid[12:16], bytes(4))
        self.assertEqual(sum(edid) % 256, 0)
        self.assertEqual(len(edid), 128)
        self.assertNotIn("wg-grandmas-house", text)
        with open(os.path.join(dest, "fs/sys/bus/i2c/drivers/ee1004/8-0050/eeprom"), "rb") as f:
            spd = f.read()
        self.assertEqual((len(spd), spd[325:329]), (512, bytes(4)))
        replay = Probe(root=os.path.join(dest, "fs"), commands_dir=os.path.join(dest, "cmd"))
        hw = detect_all(replay)
        self.assertEqual(hw.drives[0].smart["avail_spare"], 100)
        self.assertEqual(hw.displays[0].model, "Odyssey G8")
        self.assertEqual((hw.displays[0].edid_mfg, hw.displays[0].edid_name), ("SAM", "Odyssey G8"))
        self.assertEqual(hw.nics[1].wifi["rx_mbps"], 1441.3)
        for remote in ("REMOTEPASS9", "REMOTETOKEN9", "vendor-private", "alice", "FilenameCache"):
            self.assertNotIn(remote, text)
        self.assertEqual(hw.firmware.fwupd_catalog, "2026-12-21")

    def test_cli_refuses_non_empty_dir(self):
        d = tmpdir(self)
        open(os.path.join(d, "x"), "w").close()
        err = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(err):
            self.assertEqual(main(["snapshot", d]), 1)
        self.assertIn("not empty", err.getvalue())



ESRT = "7e5534a3-2069-414b-90b6-3e365d2ccd09"     # a UEFI capsule's firmware class GUID: names a model


class FirmwareClassGuidTests(unittest.TestCase):
    def test_listed_firmware_guids_survive_other_uuids_do_not(self):
        out = sanitize_text(f"{UUID} and {ESRT.upper()}", [], keep=[ESRT])
        self.assertNotIn(UUID, out)
        self.assertIn(ESRT.upper(), out)

    def test_snapshot_keeps_capsule_guids_only(self):
        capsule = {"Name": "UEFI Device Firmware", "Version": "1.3.16.0", "Plugin": "uefi_capsule",
                   "Flags": ["updatable", "supported"], "Guid": [ESRT]}
        other = {"Name": "Dock", "Version": "1", "Plugin": "dfu", "Flags": [], "Guid": [UUID]}
        probe = make_probe(files={"/proc/sys/kernel/random/boot_id": UUID + "\n"},
                           commands={"fwupd-devices": json.dumps({"Devices": [capsule, other]})})
        dest = tmpdir(self)
        with redirect_stdout(io.StringIO()):
            take_snapshot(dest, probe=probe, secrets=[])
        text = all_text(dest)
        self.assertIn(ESRT.upper(), text)
        self.assertNotIn(UUID, text)


if __name__ == "__main__":
    unittest.main()


class MidiIdentitySnapshotTests(unittest.TestCase):
    REPLY = "F0 7E 7F 06 02 00 20 6B 02 00 08 00 0F 01 00 01 F7"

    def test_a_snapshot_keeps_only_the_identity_reply(self):
        kept = minimise_commands({"midi-identity__hw_3_0_0.txt": self.REPLY + "\n17 bytes read\n"})
        self.assertEqual(kept, {"midi-identity__hw_3_0_0.txt": self.REPLY + "\n"})
        live = make_probe(files={"/proc/asound/card3/usbid": "1c75:0288\n", "/proc/asound/card3/midi0": "x\n"},
                          commands={"midi-identity__hw_3_0_0": self.REPLY + "\n"})
        dest = os.path.join(tmpdir(self), "snap")
        take_snapshot(dest, probe=live, secrets=[], midi_ids={"1c75:0288"})
        replay = Probe(root=os.path.join(dest, "fs"), commands_dir=os.path.join(dest, "cmd"))
        self.assertEqual(detect_all(replay, {"1c75:0288"}).firmware.midi, {"1c75:0288": "0F 01 00 01"})
