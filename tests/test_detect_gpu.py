# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import unittest

from onspec.detect.gpu import detect_gpus
from onspec.detect.pci import bar_max_mib, read_link
from tests.helpers import make_probe

DEV = "/sys/bus/pci/devices/0000:08:00.0"
BRIDGE = "/sys/devices/pci0000:00/0000:00:03.1"
RESOURCE = ("0x00000000fb000000 0x00000000fbffffff 0x0000000000040200\n"
            "0x0000007800000000 0x0000007fffffffff 0x000000000014220c\n"
            "0x0000000000000000 0x0000000000000000 0x0000000000000000\n")
NV_ROW = ("00000000:08:00.0, NVIDIA GeForce RTX 3090, 620.85.02, 94.02.59.00.5B, "
          "370.00, 370.00, 4, 16, 16\n")


def gpu_files(**over):
    files = {f"{DEV}/class": "0x030000\n", f"{DEV}/vendor": "0x10de\n",
             f"{DEV}/device": "0x2204\n",
             f"{DEV}/current_link_speed": "2.5 GT/s PCIe\n", f"{DEV}/current_link_width": "16\n",
             f"{DEV}/max_link_speed": "16.0 GT/s PCIe\n", f"{DEV}/max_link_width": "16\n",
             f"{DEV}/parent": BRIDGE + "\n",
             f"{BRIDGE}/max_link_speed": "16.0 GT/s PCIe\n", f"{BRIDGE}/max_link_width": "16\n",
             f"{DEV}/resource": RESOURCE}
    files.update(over)
    return files


class PciTests(unittest.TestCase):
    def test_read_link(self):
        link = read_link(make_probe(gpu_files()), DEV)
        self.assertEqual((link.cur_gen, link.cur_width, link.max_gen, link.max_width,
                          link.port_max_gen, link.port_max_width), (1, 16, 4, 16, 4, 16))
        self.assertEqual((link.expected_gen, link.expected_width), (4, 16))

    def test_expected_uses_slower_end(self):
        files = gpu_files(**{f"{BRIDGE}/max_link_speed": "8.0 GT/s PCIe\n",
                             f"{BRIDGE}/max_link_width": "4\n"})
        link = read_link(make_probe(files), DEV)
        self.assertEqual((link.expected_gen, link.expected_width), (3, 4))

    def test_link_unknown(self):
        link = read_link(make_probe(), DEV)
        self.assertIsNone(link.expected_gen)
        self.assertIsNone(link.cur_gen)

    def test_bar_max(self):
        self.assertEqual(bar_max_mib(make_probe(gpu_files()), DEV), 32768)
        self.assertIsNone(bar_max_mib(make_probe(), DEV))


class GpuTests(unittest.TestCase):
    def test_gpu_desktop(self):
        gpus = detect_gpus(make_probe(gpu_files(), {"nvidia-smi": NV_ROW}))
        self.assertEqual(len(gpus), 1)
        g = gpus[0]
        self.assertEqual((g.bus_id, g.vendor_id, g.device_id), ("0000:08:00.0", "10de", "2204"))
        self.assertEqual(g.name, "NVIDIA GeForce RTX 3090")
        self.assertEqual((g.driver_version, g.vbios), ("620.85.02", "94.02.59.00.5B"))
        self.assertEqual((g.power_default_w, g.power_limit_w), (370.0, 370.0))
        self.assertEqual((g.nv_gen_max, g.nv_width_max), (4, 16))
        self.assertEqual(g.bar_max_mib, 32768)
        self.assertEqual((g.link.expected_gen, g.link.cur_gen), (4, 1))

    def test_nvidia_memory_is_read(self):
        row = NV_ROW.rstrip("\n") + ", 24576\n"
        g = detect_gpus(make_probe(gpu_files(), {"nvidia-smi": row}))[0]
        self.assertEqual((g.vram_mib, g.name, g.power_default_w), (24576, "NVIDIA GeForce RTX 3090", 370.0))

    def test_an_answer_saved_before_memory_was_asked_for_still_parses(self):
        g = detect_gpus(make_probe(gpu_files(), {"nvidia-smi": NV_ROW}))[0]
        self.assertEqual((g.vram_mib, g.name, g.vbios), (None, "NVIDIA GeForce RTX 3090", "94.02.59.00.5B"))

    def test_nvidia_memory_that_is_not_a_number_is_left_out(self):
        row = NV_ROW.rstrip("\n") + ", [N/A]\n"
        self.assertIsNone(detect_gpus(make_probe(gpu_files(), {"nvidia-smi": row}))[0].vram_mib)

    def test_nvidia_smi_garbage(self):
        row = NV_ROW.replace("370.00, 370.00", "[N/A], [Not Supported]")
        g = detect_gpus(make_probe(gpu_files(), {"nvidia-smi": row}))[0]
        self.assertIsNone(g.power_default_w)
        self.assertIsNone(g.power_limit_w)
        self.assertEqual(g.nv_gen_max, 4)
        g = detect_gpus(make_probe(gpu_files(), {"nvidia-smi": "NVIDIA-SMI has failed because it couldn't communicate\n"}))[0]
        self.assertIsNone(g.name)
        self.assertIsNone(g.nv_gen_max)
        self.assertEqual(g.bar_max_mib, 32768)

    def test_amd_vram(self):
        files = gpu_files(**{f"{DEV}/vendor": "0x1002\n", f"{DEV}/mem_info_vram_total": str(16 * 2**30)})
        g = detect_gpus(make_probe(files))[0]
        self.assertEqual((g.vendor_id, g.vram_mib, g.name), ("1002", 16384, None))

    def test_non_gpu_ignored_and_no_gpu(self):
        files = {"/sys/bus/pci/devices/0000:01:00.0/class": "0x010802\n"}
        self.assertEqual(detect_gpus(make_probe(files)), [])
        self.assertEqual(detect_gpus(make_probe()), [])


IGPU = "/sys/bus/pci/devices/0000:00:02.0"
LSPCI_A721 = ('00:02.0 "VGA compatible controller" "Intel Corporation" "Raptor Lake-P [UHD Graphics]" '
              '-r04 -p00 "Lenovo" "Device 230e"\n')


def igpu_files(**over):
    files = {f"{IGPU}/class": "0x030000\n", f"{IGPU}/vendor": "0x8086\n", f"{IGPU}/device": "0xa721\n"}
    files.update(over)
    return files


class BuiltInGraphicsTests(unittest.TestCase):
    def test_named_from_the_pci_database(self):
        g = detect_gpus(make_probe(igpu_files(), {"lspci-device__0000_00_02.0": LSPCI_A721}))[0]
        self.assertEqual(g.chip_name, "Intel Raptor Lake-P [UHD Graphics]")
        self.assertIsNone(g.name)            # name stays NVIDIA's own: it marks a card

    def test_a_chip_the_database_doesnt_know_has_no_name(self):
        row = '00:02.0 "VGA compatible controller" "Intel Corporation" "Device a721" -r04 -p00 "" ""\n'
        self.assertIsNone(detect_gpus(make_probe(igpu_files(), {"lspci-device__0000_00_02.0": row}))[0].chip_name)
        self.assertIsNone(detect_gpus(make_probe(igpu_files()))[0].chip_name)

    def test_i915_clock_top_and_cap(self):
        files = igpu_files(**{f"{IGPU}/drm/card1/gt_RP0_freq_mhz": "1450\n",
                              f"{IGPU}/drm/card1/gt_max_freq_mhz": "1100\n"})
        g = detect_gpus(make_probe(files))[0]
        self.assertEqual((g.clock_top_mhz, g.clock_cap_mhz), (1450, 1100))

    def test_xe_clock_top_and_cap(self):
        files = igpu_files(**{f"{IGPU}/tile0/gt0/freq0/rp0_freq": "1250\n",
                              f"{IGPU}/tile0/gt0/freq0/max_freq": "1250\n"})
        g = detect_gpus(make_probe(files))[0]
        self.assertEqual((g.clock_top_mhz, g.clock_cap_mhz), (1250, 1250))

    def test_no_clock_files(self):
        g = detect_gpus(make_probe(igpu_files()))[0]
        self.assertEqual((g.clock_top_mhz, g.clock_cap_mhz), (None, None))


if __name__ == "__main__":
    unittest.main()
