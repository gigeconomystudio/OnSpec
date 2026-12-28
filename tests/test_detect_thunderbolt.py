# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Thunderbolt and USB4 devices from sysfs, and the PCI devices each one carries. Modelled on a
ThinkPad X1 Carbon Gen 10 with an RTX 3090 in a Thunderbolt 3 enclosure."""
import os
import shutil
import tempfile
import unittest

from onspec.detect import detect_all
from onspec.detect.gpu import detect_gpus
from onspec.detect.thunderbolt import detect_thunderbolt
from onspec.probe import Probe, RecordingProbe
from tests.helpers import make_probe

TB = "/sys/bus/thunderbolt/devices"
PCI = "/sys/bus/pci/devices"
ROOT_PORT = "/sys/devices/pci0000:00/0000:00:07.0"
UPSTREAM = f"{ROOT_PORT}/0000:20:00.0"          # the enclosure's Thunderbolt controller
DOWNSTREAM = f"{UPSTREAM}/0000:21:01.0"


def host(domain):
    return {f"{TB}/{domain}-0/uevent": "DEVTYPE=thunderbolt_device\nUSB4_VERSION=1.0\nUSB4_TYPE=host\n",
            f"{TB}/{domain}-0/vendor_name": "INTEL\n", f"{TB}/{domain}-0/device_name": "Gen12\n",
            f"{TB}/{domain}-0/generation": "4\n", f"{TB}/{domain}-0/authorized": "1\n",
            f"{TB}/domain{domain}/uevent": "DEVTYPE=thunderbolt_domain\n"}


def enclosure(name="0-1", **over):
    files = {f"{TB}/{name}/uevent": "DEVTYPE=thunderbolt_device\nUSB4_TYPE=hub\n",
             f"{TB}/{name}/vendor_name": "Intel\n", f"{TB}/{name}/device_name": "Module 2  PD 85W\n",
             f"{TB}/{name}/generation": "3\n", f"{TB}/{name}/authorized": "1\n",
             f"{TB}/{name}/rx_speed": "20.0 Gb/s\n", f"{TB}/{name}/rx_lanes": "2\n",
             f"{TB}/{name}/vendor": "0x8086\n", f"{TB}/{name}/device": "0x11\n"}
    files.update({f"{TB}/{name}/{k}": v for k, v in over.items()})
    return files


def egpu_pci():
    """The 3090 behind the enclosure's PCIe switch, as fixtures record parents; the built-in Iris Xe."""
    return {
        f"{PCI}/0000:22:00.0/class": "0x030000\n", f"{PCI}/0000:22:00.0/vendor": "0x10de\n",
        f"{PCI}/0000:22:00.0/device": "0x2204\n", f"{PCI}/0000:22:00.0/removable": "removable\n",
        f"{PCI}/0000:22:00.0/uevent": "DRIVER=nvidia\nPCI_ID=10DE:2204\n",
        f"{PCI}/0000:22:00.0/parent": DOWNSTREAM + "\n",
        f"{PCI}/0000:22:00.0/current_link_width": "4\n", f"{PCI}/0000:22:00.0/max_link_width": "16\n",
        f"{PCI}/0000:22:00.0/current_link_speed": "2.5 GT/s PCIe\n",
        f"{PCI}/0000:22:00.0/max_link_speed": "16.0 GT/s PCIe\n",
        f"{DOWNSTREAM}/removable": "removable\n", f"{DOWNSTREAM}/parent": UPSTREAM + "\n",
        f"{DOWNSTREAM}/max_link_speed": "8.0 GT/s PCIe\n", f"{DOWNSTREAM}/max_link_width": "4\n",
        f"{UPSTREAM}/removable": "removable\n", f"{UPSTREAM}/parent": ROOT_PORT + "\n",
        f"{PCI}/0000:36:00.0/class": "0x0c0330\n", f"{PCI}/0000:36:00.0/removable": "removable\n",
        f"{PCI}/0000:36:00.0/parent": f"{UPSTREAM}/0000:21:02.0\n",
        f"{UPSTREAM}/0000:21:02.0/removable": "removable\n", f"{UPSTREAM}/0000:21:02.0/parent": UPSTREAM + "\n",
        f"{PCI}/0000:00:02.0/class": "0x030000\n", f"{PCI}/0000:00:02.0/vendor": "0x8086\n",
        f"{PCI}/0000:00:02.0/device": "0x46a6\n", f"{PCI}/0000:00:02.0/uevent": "DRIVER=i915\n",
    }


def thinkpad(**more):
    files = {**host(0), **host(1), **enclosure(), **egpu_pci(),
             f"{TB}/0-0:1.1/uevent": "DEVTYPE=thunderbolt_retimer\n"}
    files.update(more)
    return files


class ThunderboltTests(unittest.TestCase):
    def test_the_enclosure_is_found_and_hosts_and_retimers_are_not(self):
        found = detect_thunderbolt(make_probe(thinkpad()))
        self.assertEqual([d.name for d in found], ["0-1"])
        tb = found[0]
        self.assertEqual((tb.vendor_name, tb.device_name, tb.generation), ("Intel", "Module 2 PD 85W", 3))
        self.assertEqual((tb.lane_gbps, tb.lanes, tb.gbps, tb.authorized), (20.0, 2, 40.0, True))
        self.assertEqual(tb.label, "Intel Module 2 PD 85W")

    def test_it_carries_the_pci_devices_behind_it(self):
        tb = detect_thunderbolt(make_probe(thinkpad()))[0]
        self.assertEqual(tb.pci, ["0000:22:00.0", "0000:36:00.0"])

    def test_no_thunderbolt_no_devices(self):
        self.assertEqual(detect_thunderbolt(make_probe(egpu_pci())), [])
        self.assertEqual(detect_thunderbolt(make_probe()), [])

    def test_a_computer_on_the_cable_is_not_a_device(self):
        files = thinkpad(**{f"{TB}/0-1/uevent": "DEVTYPE=thunderbolt_xdomain\n"})
        self.assertEqual(detect_thunderbolt(make_probe(files)), [])

    def test_not_authorized_carries_nothing(self):
        files = {**host(0), **enclosure(authorized="0\n")}
        tb = detect_thunderbolt(make_probe(files))[0]
        self.assertEqual((tb.authorized, tb.pci), (False, []))

    def test_daisy_chain_gives_each_device_its_own(self):
        # A dock at 0-1, the enclosure behind it at 0-301: the enclosure's switch sits under the dock's.
        dock_up, dock_down = f"{ROOT_PORT}/0000:20:00.0", f"{ROOT_PORT}/0000:20:00.0/0000:21:04.0"
        egpu_up = f"{dock_down}/0000:3a:00.0"
        egpu_down = f"{egpu_up}/0000:3b:01.0"
        files = {**host(0), **enclosure("0-1", device_name="Dock\n"), **enclosure("0-301"),
                 f"{PCI}/0000:22:00.0/class": "0x0c0330\n", f"{PCI}/0000:22:00.0/removable": "removable\n",
                 f"{PCI}/0000:22:00.0/parent": f"{dock_up}/0000:21:00.0\n",
                 f"{dock_up}/0000:21:00.0/removable": "removable\n", f"{dock_up}/0000:21:00.0/parent": dock_up + "\n",
                 f"{dock_up}/removable": "removable\n", f"{dock_up}/parent": ROOT_PORT + "\n",
                 f"{dock_down}/removable": "removable\n", f"{dock_down}/parent": dock_up + "\n",
                 f"{egpu_up}/removable": "removable\n", f"{egpu_up}/parent": dock_down + "\n",
                 f"{egpu_down}/removable": "removable\n", f"{egpu_down}/parent": egpu_up + "\n",
                 f"{PCI}/0000:3c:00.0/class": "0x030000\n", f"{PCI}/0000:3c:00.0/removable": "removable\n",
                 f"{PCI}/0000:3c:00.0/parent": egpu_down + "\n"}
        found = {d.name: d.pci for d in detect_thunderbolt(make_probe(files))}
        self.assertEqual(found, {"0-1": ["0000:22:00.0"], "0-301": ["0000:3c:00.0"]})

    def test_hardware_has_them(self):
        hw = detect_all(make_probe(thinkpad()))
        self.assertEqual([d.name for d in hw.thunderbolt], ["0-1"])


class ExternalGpuTests(unittest.TestCase):
    def test_a_card_behind_a_plug_in_port_is_external_and_has_its_driver(self):
        gpus = {g.bus_id: g for g in detect_gpus(make_probe(thinkpad()))}
        self.assertTrue(gpus["0000:22:00.0"].external)
        self.assertFalse(gpus["0000:00:02.0"].external)
        self.assertEqual((gpus["0000:22:00.0"].driver, gpus["0000:00:02.0"].driver), ("nvidia", "i915"))

    def test_a_snapshot_records_what_thunderbolt_detection_reads(self):
        rec = RecordingProbe(make_probe(thinkpad()))
        before = detect_thunderbolt(rec)
        dest = tempfile.mkdtemp(prefix="onspec-tb-")
        self.addCleanup(shutil.rmtree, dest, True)
        rec.write(dest)
        replay = Probe(root=os.path.join(dest, "fs"), commands_dir=os.path.join(dest, "cmd"))
        self.assertEqual(detect_thunderbolt(replay), before)


if __name__ == "__main__":
    unittest.main()
