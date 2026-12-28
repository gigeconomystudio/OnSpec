# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Which of a computer's values the change log compares."""
import unittest

from onspec.model import (Board, Cpu, CpuLimits, Dimm, Display, Drive, Gpu, Hardware, Nic, PciLink, Platform,
                          ThunderboltDevice)
from onspec.values import stable_values


def texts(hw):
    return {k: v.value for k, v in stable_values(hw).items()}


class StableValueTests(unittest.TestCase):
    def test_nothing_read_gives_no_unknowns(self):
        got = stable_values(Hardware())
        self.assertNotIn("None", " ".join(v.value for v in got.values()))
        self.assertEqual(set(got), {"platform.virtualization", "platform.iommu"})

    def test_settings(self):
        hw = Hardware(
            cpu=Cpu(name="Ryzen", microcode="0x1", boost=True, freq_driver="amd-pstate-epp"),
            cpu_limits=CpuLimits(power_w=142), board=Board(name="B550-I", bios_version="4304"),
            platform=Platform(kernel="7.3.6", secure_boot=False, tpm_version=2),
            dimms=[Dimm(part_number="P", size_bytes=2**35, configured_mts=3600)] * 2,
            fclk_mhz=1800)
        got = stable_values(hw)
        self.assertEqual((got["memory.speed"].value, got["memory.speed"].check), ("3600 MT/s", "memory.speed"))
        self.assertEqual(got["memory.modules"].value, "2 × 32 GB P")
        self.assertEqual((got["cpu.power"].value, got["cpu.power"].check), ("142 W", "cpu.power_limits"))
        self.assertEqual((got["bios"].value, got["bios"].update), ("4304", True))
        self.assertTrue(got["kernel"].update)
        self.assertEqual(got["platform.secure_boot"].value, "off")
        self.assertEqual(got["cpu.boost"].value, "on")
        self.assertFalse([k for k in got if "fclk" in k])

    def test_mixed_memory_speeds(self):
        hw = Hardware(dimms=[Dimm(configured_mts=3600), Dimm(configured_mts=2133), Dimm()])
        self.assertEqual(texts(hw)["memory.speed"], "2133 / 3600 MT/s")

    def test_graphics_card(self):
        card = Gpu(bus_id="0000:07:00.0", name="RTX 3090", driver_version="590.1", vbios="94", power_limit_w=370.0,
                   nv_gen_max=4, bar_max_mib=32768, link=PciLink(cur_gen=1, cur_width=16))
        got = stable_values(Hardware(gpus=[card]))
        self.assertEqual(got["part:gpu:RTX 3090#1"].value, "RTX 3090")
        self.assertEqual(got["gpu:RTX 3090#1:link"].value, "PCIe 4.0 ×16")
        self.assertEqual((got["gpu:RTX 3090#1:rebar"].value, got["gpu:RTX 3090#1:rebar"].check), ("on", "gpu.rebar"))
        self.assertTrue(got["gpu:RTX 3090#1:driver"].update)

    def test_thunderbolt_enclosure(self):
        tb = ThunderboltDevice("0-1", vendor_name="Intel", device_name="Module 2 PD 85W", generation=3,
                               lane_gbps=20.0, lanes=2, authorized=True)
        got = stable_values(Hardware(thunderbolt=[tb]))
        self.assertEqual(got["part:thunderbolt:Intel Module 2 PD 85W#1"].value, "Intel Module 2 PD 85W")
        link = got["thunderbolt:Intel Module 2 PD 85W#1:link"]
        self.assertEqual((link.value, link.check), ("Thunderbolt 3, 40 Gb/s", "gpu.thunderbolt:0-1"))

    def test_a_link_that_slows_down_at_idle_is_not_logged(self):
        card = Gpu(bus_id="0000:07:00.0", vendor_id="1002", device_id="73bf", link=PciLink(cur_gen=1, cur_width=16))
        self.assertEqual(texts(Hardware(gpus=[card]))["gpu:1002:73bf#1:link"], "×16")

    def test_result_ids_with_two_cards(self):
        cards = [Gpu(bus_id=b, name="X", power_limit_w=100) for b in ("a", "b")]
        got = stable_values(Hardware(gpus=cards))
        self.assertEqual(got["gpu:X#1:power"].check, "gpu.power_limit:a")
        self.assertEqual(got["gpu:X#2:power"].check, "gpu.power_limit:b")

    def test_identical_drives_stay_apart(self):
        drives = [Drive(name=f"nvme{i}", kind="nvme", model="990 PRO", firmware=f"F{i}",
                        link=PciLink(cur_gen=4, cur_width=4)) for i in (0, 1)]
        got = stable_values(Hardware(drives=drives))
        self.assertEqual(got["storage:990 PRO#1:firmware"].value, "F0")
        self.assertEqual(got["storage:990 PRO#2:firmware"].value, "F1")
        self.assertEqual(got["storage:990 PRO#2:link"].check, "storage.link:nvme1")

    def test_display_and_network(self):
        hw = Hardware(displays=[Display("HDMI-A-1", model="G8", width=3840, height=2160, refresh_hz=119.88),
                                Display("DP-1", model="Off")],
                      nics=[Nic("wlp6s0", "wifi", "pci", state="up"), Nic("enp7s0", "wired", "pci", state="down")])
        got = texts(hw)
        self.assertEqual(got["display:G8#1:mode"], "3840×2160 at 120 Hz")
        self.assertEqual(got["display:G8#1:connection"], "HDMI-A-1")
        self.assertNotIn("display:Off#1:mode", got)
        self.assertEqual(got["network"], "Wi-Fi (wlp6s0)")
        self.assertNotIn("network", texts(Hardware(nics=[Nic("enp7s0", "wired", "pci", state="down")])))


    def test_a_connected_modem_is_network_in_use(self):
        # A modem's link reports "unknown" while it's up: ModemManager's state says it's in use.
        modem = Nic("wwan0", "wwan", "pci", state="unknown", modem_state="connected")
        self.assertEqual(texts(Hardware(nics=[modem]))["network"], "Mobile broadband (wwan0)")


if __name__ == "__main__":
    unittest.main()
