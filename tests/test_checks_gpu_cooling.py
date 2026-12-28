# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import unittest

from onspec.checks import run_checks
from onspec.model import Board, Cpu, Dimm, Gpu, Hardware, PciLink, Sensor, Status
from onspec.profiles import Fact, Profile, ProfileSet

BOARD = Board(vendor="ASUSTeK COMPUTER INC.", name="ROG STRIX B550-I GAMING", bios_version="4304")
CPU = Cpu(vendor="AuthenticAMD", family=25, model=33)


def desktop_gpu(**over):
    g = Gpu(bus_id="0000:08:00.0", vendor_id="10de", device_id="2204", name="NVIDIA GeForce RTX 3090",
            driver_version="620.85.02", power_default_w=370.0, power_limit_w=370.0,
            link=PciLink(cur_gen=1, cur_width=16, max_gen=4, max_width=16, port_max_gen=4, port_max_width=16),
            nv_gen_max=4, nv_width_max=16, bar_max_mib=32768)
    for k, v in over.items():
        setattr(g, k, v)
    return g


def board_profile(fixes=None, ignore=None, status="observed", confirmations=1):
    bios = []
    if ignore is not None:
        bios = [{"version": "4304", "facts": {"ignore_sensors": Fact(
            "ignore_sensors", ignore, status, "Ryzen 9 5900X desktop, 2026-12-18", confirmations)}}]
    return Profile("b.toml", "board", "Strix", {"vendor": BOARD.vendor, "name": BOARD.name},
                   fixes=fixes or {}, bios=bios)


def cpu_profile(tjmax):
    return Profile("c.toml", "cpu", "5900X", {"vendor": "AuthenticAMD", "family": 25, "models": [33]},
                   facts={"tjmax_c": Fact("tjmax_c", tjmax, "claimed", "https://amd.com", 1)})


def run(profiles=(), **hw):
    hw.setdefault("board", BOARD)
    hw.setdefault("cpu", CPU)
    return {r.id: r for r in run_checks(Hardware(**hw), ProfileSet(list(profiles)), set())}


def tctl(c):
    return Sensor("k10temp", "Tctl", "temp", c)


class GpuTests(unittest.TestCase):
    def test_gpu_desktop_passes(self):
        r = run(gpus=[desktop_gpu()])
        self.assertEqual((r["gpu.pcie_link"].status, r["gpu.pcie_link"].measured), (Status.PASS, "PCIe 4.0 ×16"))
        self.assertEqual((r["gpu.rebar"].status, r["gpu.rebar"].measured), (Status.PASS, "on (32 GB window)"))
        self.assertEqual((r["gpu.power_limit"].status, r["gpu.power_limit"].measured),
                         (Status.PASS, "370 W (card default 370 W)"))

    def test_gpu_x8_warns(self):
        g = desktop_gpu(link=PciLink(cur_gen=1, cur_width=8, max_gen=4, max_width=16, port_max_gen=4, port_max_width=16))
        r = run(gpus=[g])["gpu.pcie_link"]
        self.assertEqual((r.status, r.measured, r.expected), (Status.WARN, "PCIe 4.0 ×8", "PCIe 4.0 ×16"))
        self.assertEqual(r.fix, "Make sure the card is in the CPU's main x16 slot and fully seated; check riser cables.")

    def test_nvidia_low_generation_warns(self):
        self.assertEqual(run(gpus=[desktop_gpu(nv_gen_max=3)])["gpu.pcie_link"].status, Status.WARN)

    def test_amd_idle_downclock_is_info(self):
        g = desktop_gpu(vendor_id="1002", name=None, nv_gen_max=None, power_default_w=None,
                      power_limit_w=None, vram_mib=16384)
        r = run(gpus=[g])
        self.assertEqual(r["gpu.pcie_link"].status, Status.INFO)
        self.assertEqual(r["gpu.pcie_link"].note,
                         "Graphics cards slow their link at idle to save power.")
        self.assertEqual(r["gpu.power_limit"].status, Status.NA)
        self.assertEqual(r["gpu.rebar"].status, Status.PASS)

    def test_rebar_off_warns_with_board_fix(self):
        r = run([board_profile(fixes={"rebar": "BIOS → Advanced → PCI Subsystem → Re-Size BAR"})],
                gpus=[desktop_gpu(bar_max_mib=256)])["gpu.rebar"]
        self.assertEqual((r.status, r.fix), (Status.WARN, "BIOS → Advanced → PCI Subsystem → Re-Size BAR"))

    def test_power_limit_lowered_warns(self):
        r = run(gpus=[desktop_gpu(power_limit_w=300.0)])["gpu.power_limit"]
        self.assertEqual(r.status, Status.WARN)
        self.assertEqual(r.why, "The power limit is lowered below the card's own default.")

    def test_integrated_gpu_gets_no_card_rows(self):
        g = Gpu(bus_id="0000:0a:00.0", vendor_id="1002", device_id="1638", vram_mib=512, bar_max_mib=256,
                link=PciLink(), driver="amdgpu")
        r = run(gpus=[g])
        self.assertEqual([k for k in r if k.startswith("gpu.")], ["gpu.driver"])     # built in: no card
        self.assertEqual((r["gpu.driver"].status, r["gpu.driver"].measured), (Status.INFO, "amdgpu"))

    def test_driver_row_without_the_drivers_name(self):
        self.assertEqual(run(gpus=[desktop_gpu()])["gpu.driver"].measured, "version 620.85.02")
        self.assertEqual(run(gpus=[desktop_gpu(driver="nvidia")])["gpu.driver"].measured, "nvidia 620.85.02")
        self.assertEqual(run(gpus=[desktop_gpu(driver_version=None)])["gpu.driver"].status, Status.NA)

    def test_unnamed_gpu_with_a_link_is_still_judged(self):
        g = Gpu(bus_id="0000:0a:00.0", vendor_id="1002", device_id="73bf", bar_max_mib=256,
                link=PciLink(cur_gen=4, cur_width=16, max_gen=4, max_width=16))
        self.assertEqual(run(gpus=[g])["gpu.rebar"].status, Status.NA)
        self.assertEqual(run(gpus=[g])["gpu.pcie_link"].status, Status.PASS)

    def test_two_gpus_get_suffixed_ids(self):
        r = run(gpus=[desktop_gpu(), desktop_gpu(bus_id="0000:09:00.0")])
        self.assertIn("gpu.rebar:0000:08:00.0", r)
        self.assertIn("gpu.rebar:0000:09:00.0", r)
        self.assertNotIn("gpu.rebar", r)

    def test_no_gpu(self):
        r = run()
        self.assertEqual(r["gpu.pcie_link"].status, Status.NA)


def intel_igpu(**over):
    g = Gpu(bus_id="0000:00:02.0", vendor_id="8086", device_id="a721", link=PciLink(), driver="i915")
    for k, v in over.items():
        setattr(g, k, v)
    return g


def stick(locator, bank=None, kind="DDR5"):
    return Dimm(locator=locator, bank=bank, type=kind, size_bytes=8 * 2**30, part_number="M425R1GB4DB0-CWMOL",
                speed_mts=5600, configured_mts=5200)


IRIS = Profile("g.toml", "gpu", "Intel Iris Xe / UHD Graphics (Raptor Lake-P)", {"pci": ["8086:a721"]},
               facts={"single_channel_as": Fact("single_channel_as", "Intel UHD Graphics", "claimed",
                                                "https://www.intel.com", 0)})


class BuiltInGraphicsTests(unittest.TestCase):
    def test_clock_capped_below_the_chips_top_warns(self):
        r = run(gpus=[intel_igpu(clock_top_mhz=1450, clock_cap_mhz=1100)])["gpu.clock"]
        self.assertEqual((r.status, r.measured, r.expected), (Status.WARN, "1100 MHz", "1450 MHz"))
        self.assertTrue(r.fix)

    def test_clock_at_the_chips_top_passes(self):
        r = run(gpus=[intel_igpu(clock_top_mhz=1450, clock_cap_mhz=1450)])["gpu.clock"]
        self.assertEqual((r.status, r.measured), (Status.PASS, "1450 MHz"))

    def test_no_clock_row_without_clock_files(self):
        self.assertNotIn("gpu.clock", run(gpus=[intel_igpu()]))

    def test_one_stick_turns_iris_xe_into_uhd(self):
        r = run([IRIS], gpus=[intel_igpu()], dimms=[stick("Controller0-ChannelA-DIMM0")])["gpu.memory_channels"]
        self.assertEqual((r.status, r.measured, r.expected), (Status.WARN, "1 channel", "2 channels"))
        self.assertIn("Intel UHD Graphics", r.why)
        self.assertTrue(r.fix)

    def test_one_stick_without_the_makers_rule_is_info(self):
        r = run(gpus=[intel_igpu()], dimms=[stick("Controller0-ChannelA-DIMM0")])["gpu.memory_channels"]
        self.assertEqual((r.status, r.measured), (Status.INFO, "1 channel"))

    def test_two_channels_pass(self):
        dimms = [stick("Controller0-ChannelA-DIMM0"), stick("Controller1-ChannelA-DIMM0")]
        r = run([IRIS], gpus=[intel_igpu()], dimms=dimms)["gpu.memory_channels"]
        self.assertEqual((r.status, r.measured), (Status.PASS, "2 channels"))

    def test_two_sticks_in_slots_without_channel_names_count_as_two(self):
        r = run([IRIS], gpus=[intel_igpu()], dimms=[stick("DIMM 0"), stick("DIMM 1")])["gpu.memory_channels"]
        self.assertEqual(r.status, Status.PASS)

    def test_two_sticks_sharing_a_channel_warn(self):
        dimms = [stick("ChannelA-DIMM0"), stick("ChannelA-DIMM1")]
        r = run([IRIS], gpus=[intel_igpu()], dimms=dimms)["gpu.memory_channels"]
        self.assertEqual((r.status, r.measured), (Status.WARN, "1 channel"))

    def test_soldered_lpddr_and_cards_get_no_channel_row(self):
        self.assertNotIn("gpu.memory_channels",
                         run([IRIS], gpus=[intel_igpu()], dimms=[stick("A", kind="LPDDR5")]))
        self.assertNotIn("gpu.memory_channels", run(gpus=[desktop_gpu()], dimms=[stick("ChannelA-DIMM0")]))


class CoolingTests(unittest.TestCase):
    def test_vrm_observed_on_desktop_is_info(self):
        sensors = [Sensor("asusec", "VRM HS", "fan", 0.0), tctl(45.0)]
        r = run([board_profile(ignore=["asusec/VRM", "asusec/VRM HS"])], sensors=sensors)["cooling.fans_stopped"]
        self.assertEqual((r.status, r.measured), (Status.INFO, "VRM HS"))
        self.assertIn("unconfirmed", r.note)
        self.assertIn("VRM HS reads unreliably on BIOS 4304", r.note)

    def test_unreliable_fans_are_one_sentence_naming_only_fans(self):
        sensors = [Sensor("asusec", "VRM HS", "fan", 0.0), Sensor("asusec", "VRM", "temp", 0.0), tctl(45.0)]
        r = run([board_profile(ignore=["asusec/VRM", "asusec/VRM HS"])], sensors=sensors)["cooling.fans_stopped"]
        self.assertEqual(r.note.count("Reported by the community"), 1)
        self.assertNotIn("asusec/VRM is", r.note)

    def test_confirmed_ignore_skips_silently(self):
        sensors = [Sensor("asusec", "VRM HS", "fan", 0.0), Sensor("nct6798", "CPU_FAN", "fan", 1200.0), tctl(45.0)]
        found = run([board_profile(ignore=["asusec/VRM HS"], confirmations=3)], sensors=sensors)
        r = found["cooling.fan:nct6798/CPU_FAN"]
        self.assertEqual((r.status, r.title, r.measured), (Status.PASS, "CPU_FAN", "1200 RPM"))
        self.assertIsNone(r.note)
        self.assertNotIn("cooling.fans_stopped", found)

    def test_cpu_fan_stopped_while_hot_warns(self):
        r = run(sensors=[Sensor("nct6798", "CPU_FAN", "fan", 0.0), tctl(72.0)])["cooling.fan:nct6798/CPU_FAN"]
        self.assertEqual(r.status, Status.WARN)
        self.assertIn("CPU_FAN reads 0 RPM while the CPU is at 72 °C.", r.note)

    def test_empty_cpu_opt_header_is_not_a_cpu_fan(self):
        r = run(sensors=[Sensor("asusec", "CPU_Opt", "fan", 0.0), tctl(65.0)])["cooling.fans_stopped"]
        self.assertEqual((r.status, r.measured), (Status.INFO, "CPU_Opt"))

    def test_cpu_fan_stopped_while_cool_is_info(self):
        r = run(sensors=[Sensor("nct6798", "CPU_FAN", "fan", 0.0), tctl(45.0)])["cooling.fan:nct6798/CPU_FAN"]
        self.assertEqual((r.status, r.measured), (Status.INFO, "0 RPM"))
        self.assertIn("may be stopped by design", r.why)

    def test_no_fans_na(self):
        self.assertEqual(run(sensors=[tctl(45.0)])["cooling.fans"].status, Status.NA)

    def test_cpu_hot_uses_profile_tjmax(self):
        self.assertEqual(run([cpu_profile(90)], sensors=[tctl(87.0)])["cooling.cpu_temp"].status, Status.WARN)
        self.assertEqual(run([cpu_profile(90)], sensors=[tctl(84.0)])["cooling.cpu_temp"].status, Status.PASS)
        self.assertEqual(run(sensors=[tctl(86.0)])["cooling.cpu_temp"].status, Status.WARN)

    def test_a_hot_cpu_that_is_working_hard_is_not_a_fault(self):
        r = run(sensors=[tctl(96.0)], cpu_busy_cores=1.3)["cooling.cpu_temp"]
        self.assertEqual((r.status, r.measured, r.fix), (Status.INFO, "96 °C", None))
        self.assertIn("working hard", r.why)

    def test_a_hot_cpu_with_nothing_running_warns(self):
        r = run(sensors=[tctl(96.0)], cpu_busy_cores=0.05)["cooling.cpu_temp"]
        self.assertEqual(r.status, Status.WARN)
        self.assertIn("almost nothing running", r.why)
        self.assertTrue(r.fix)

    def test_a_hot_cpu_with_its_load_unknown_warns_as_before(self):
        r = run(sensors=[tctl(96.0)])["cooling.cpu_temp"]
        self.assertEqual(r.status, Status.WARN)
        self.assertIn("If the computer is idle", r.why)

    def test_intel_package_sensor_and_none(self):
        r = run(sensors=[Sensor("coretemp", "Package id 0", "temp", 50.0)])["cooling.cpu_temp"]
        self.assertEqual((r.status, r.measured), (Status.PASS, "50 °C"))
        self.assertEqual(run()["cooling.cpu_temp"].status, Status.NA)


if __name__ == "__main__":
    unittest.main()
