# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Hardware other than the desktop: laptops, Intel CPUs, built-in graphics,
soldered memory and built-in screens. Modelled on a ThinkPad X1 Carbon Gen 10."""
import unittest

from onspec.checks import run_checks
from onspec.checks.display import display_name
from onspec.model import (Board, Cpu, Dimm, Display, Gpu, Hardware, PciLink, Platform, Sensor, Status,
                          ThunderboltDevice)
from onspec.profiles import Fact, Profile, ProfileSet
from tests.helpers import make_probe
from onspec.detect.sensors import detect_sensors

INTEL = Cpu(vendor="GenuineIntel", family=6, model=154, name="12th Gen Intel(R) Core(TM) i7-1280P")
LENOVO = Board(vendor="LENOVO", name="21CCS8FQ00", bios_version="N3AET91W (1.56 )")
LAPTOP = Platform(uefi=True, chassis_type=10, swap_total_kb=0)
DESKTOP = Platform(uefi=True, chassis_type=3, swap_total_kb=0)


def lpddr5(n=8):
    return [Dimm(locator=f"Controller{i // 4}-Channel{'ABCD'[i % 4]}", bank=f"BANK {i % 4}",
                 type="LPDDR5", part_number="K3LKCKC0BM-MGCP", speed_mts=6400, configured_mts=5200)
            for i in range(n)]


def iris_xe(**over):
    g = Gpu(bus_id="0000:00:02.0", vendor_id="8086", device_id="46a6", bar_max_mib=3584,
            link=PciLink(max_width=255), driver="i915", subsystem_id="17aa:22e7")
    for k, v in over.items():
        setattr(g, k, v)
    return g


def egpu(**over):
    """The ThinkPad's RTX 3090, in a Thunderbolt 3 enclosure: the enclosure's controller gives it PCIe 3.0 ×4."""
    g = Gpu(bus_id="0000:22:00.0", vendor_id="10de", device_id="2204", name="NVIDIA GeForce RTX 3090",
            driver_version="620.85.02", subsystem_id="1043:87d9", power_default_w=390.0, power_limit_w=390.0,
            link=PciLink(cur_gen=1, cur_width=4, max_gen=4, max_width=16, port_max_gen=3, port_max_width=4),
            nv_gen_max=3, nv_width_max=16, bar_max_mib=256, driver="nvidia", external=True)
    for k, v in over.items():
        setattr(g, k, v)
    return g


def enclosure(**over):
    tb = ThunderboltDevice("0-1", vendor_name="Intel", device_name="Module 2 PD 85W", generation=3,
                           lane_gbps=20.0, lanes=2, authorized=True, pci=["0000:22:00.0", "0000:36:00.0"])
    for k, v in over.items():
        setattr(tb, k, v)
    return tb


def built_in_panel(**over):
    d = Display(connector="eDP-1", make="California Institute of Technology", model="0x1411",
                edid_mfg="CSO", edid_product=5137, width=3840, height=2400, refresh_hz=60.0)
    for k, v in over.items():
        setattr(d, k, v)
    return d


INTEL_ARK = "https://www.intel.com/content/www/us/en/products/sku/226253/intel-core-i71280p-processor-24m-cache-up-to-4-80-ghz/specifications.html"


def i7_1280p(**limits):
    facts = {k: Fact(k, v, "claimed", INTEL_ARK, 0) for k, v in limits.items()}
    return Profile("cpu/i7-1280p.toml", "cpu", "Intel Core i7-1280P",
                   {"vendor": "GenuineIntel", "family": 6, "models": [154]}, facts=facts)


def run(profiles=(), **over):
    base = dict(cpu=INTEL, board=LENOVO, platform=LAPTOP)
    base.update(over)
    return {r.id: r for r in run_checks(Hardware(**base), ProfileSet(list(profiles)), set())}


class SolderedMemoryTests(unittest.TestCase):
    def test_cpu_limit_for_the_memory_type_decides(self):
        cpu = i7_1280p(max_memory_mts_lpddr5=5200, max_memory_mts_ddr5=4800, max_memory_mts=3200)
        r = run([cpu], dimms=lpddr5())["memory.speed"]
        self.assertEqual((r.status, r.expected, r.source), (Status.PASS, "5200 MT/s", INTEL_ARK))
        self.assertIn("CPU's top speed for LPDDR5", r.why)
        self.assertIn("6400", r.why)
        self.assertEqual(r.gauge, {"value": 5200, "spec": 5200, "limit": False})

    def test_below_the_cpu_limit_still_warns(self):
        sticks = [Dimm(locator="DIMM A", type="DDR5", speed_mts=5600, configured_mts=4000)]
        r = run([i7_1280p(max_memory_mts_ddr5=4800)], dimms=sticks, platform=DESKTOP)["memory.speed"]
        self.assertEqual(r.status, Status.WARN)

    def test_plain_limit_is_used_when_no_type_specific_one(self):
        r = run([i7_1280p(max_memory_mts=5200)], dimms=lpddr5())["memory.speed"]
        self.assertEqual((r.status, r.expected), (Status.PASS, "5200 MT/s"))

    def test_soldered_below_a_known_cpu_limit_says_so(self):
        sticks = [Dimm(locator="Controller0-ChannelA", type="LPDDR5", speed_mts=6400, configured_mts=4800)]
        r = run([i7_1280p(max_memory_mts_lpddr5=5200)], dimms=sticks)["memory.speed"]
        self.assertEqual((r.status, r.expected, r.source), (Status.INFO, "up to 5200 MT/s", INTEL_ARK))
        self.assertIsNone(r.fix)
        self.assertNotIn("doesn't know", r.note)
        self.assertIn("5200", r.note)
        self.assertIn("4800", r.note)

    def test_lpddr_below_chip_speed_is_info_without_bios_advice(self):
        r = run(dimms=lpddr5())["memory.speed"]
        self.assertEqual(r.status, Status.INFO)
        self.assertEqual(r.measured, "5200 MT/s")
        self.assertIsNone(r.fix)
        self.assertNotIn("D.O.C.P", r.why + (r.note or ""))
        self.assertIn("6400", r.note)
        self.assertNotIn("normal", r.note)     # no claim without the CPU's limit to back it

    def test_laptop_sodimm_with_only_firmware_speed_is_info(self):
        sticks = [Dimm(locator="DIMM A", type="DDR5", speed_mts=5600, configured_mts=5200)]
        r = run(dimms=sticks)["memory.speed"]
        self.assertEqual(r.status, Status.INFO)
        self.assertIsNone(r.fix)

    def test_desktop_below_firmware_speed_still_warns(self):
        sticks = [Dimm(locator="DIMM_A2", type="DDR4", speed_mts=3600, configured_mts=2133)]
        r = run(dimms=sticks, platform=DESKTOP)["memory.speed"]
        self.assertEqual(r.status, Status.WARN)

    def test_lpddr_at_chip_speed_passes(self):
        sticks = [Dimm(locator="Controller0-ChannelA", type="LPDDR5", speed_mts=5200, configured_mts=5200)]
        self.assertEqual(run(dimms=sticks)["memory.speed"].status, Status.PASS)


class IntelTests(unittest.TestCase):
    def test_no_infinity_fabric_row_on_intel(self):
        self.assertNotIn("memory.fclk", run(dimms=lpddr5()))

    def test_infinity_fabric_row_stays_on_amd(self):
        amd = Cpu(vendor="AuthenticAMD", family=25, model=33)
        self.assertIn("memory.fclk", run(cpu=amd, platform=DESKTOP))


class BuiltInGraphicsTests(unittest.TestCase):
    def test_integrated_gpu_has_no_card_rows(self):
        r = run(gpus=[iris_xe()])
        self.assertEqual(sorted(k for k in r if k.startswith("gpu.")), ["gpu.driver"])

    def test_discrete_gpu_without_link_still_cant_verify(self):
        g = Gpu(bus_id="0000:01:00.0", vendor_id="10de", device_id="2204", name="RTX", link=PciLink())
        self.assertEqual(run(gpus=[g])["gpu.pcie_link"].status, Status.CANT_VERIFY)


class ExternalGraphicsTests(unittest.TestCase):
    def thinkpad(self, profiles=(), **over):
        return run(profiles, **{"gpus": [iris_xe(), egpu()], "thunderbolt": [enclosure()], **over})

    def test_built_in_graphics_get_only_rows_that_apply(self):
        r = self.thinkpad()
        mine = sorted(k for k in r if k.startswith("gpu.") and k.endswith(":0000:00:02.0"))
        self.assertEqual(mine, ["gpu.driver:0000:00:02.0"])
        self.assertEqual((r["gpu.driver:0000:00:02.0"].status, r["gpu.driver:0000:00:02.0"].measured),
                         (Status.INFO, "i915"))
        self.assertNotIn("gpu.pcie_link", run(gpus=[iris_xe()]))

    def test_the_card_comes_first_and_names_its_driver(self):
        ids = [k for k in self.thinkpad() if k.startswith("gpu.")]
        self.assertEqual(ids, ["gpu.pcie_link:0000:22:00.0", "gpu.rebar:0000:22:00.0",
                               "gpu.power_limit:0000:22:00.0", "gpu.driver:0000:22:00.0",
                               "gpu.thunderbolt:0-1", "gpu.driver:0000:00:02.0"])
        self.assertEqual(self.thinkpad()["gpu.driver:0000:22:00.0"].measured, "nvidia 620.85.02")

    def test_the_enclosures_link_explains_the_cards_pcie_3_x4(self):
        r = self.thinkpad()["gpu.thunderbolt:0-1"]
        self.assertEqual((r.title, r.status, r.measured, r.expected),
                         ("Thunderbolt link", Status.PASS, "Thunderbolt 3, 40 Gb/s", "40 Gb/s"))
        self.assertIn("PCIe 3.0 ×4", r.why)
        self.assertIn("not a fault", r.why)
        self.assertEqual(r.gauge, {"value": 40, "spec": 40, "limit": False})

    def test_the_cards_link_passes_at_what_the_enclosure_gives(self):
        r = self.thinkpad()["gpu.pcie_link:0000:22:00.0"]
        self.assertEqual((r.status, r.measured, r.expected), (Status.PASS, "PCIe 3.0 ×4", "PCIe 3.0 ×4"))
        self.assertIn("enclosure", r.why)

    def test_a_half_speed_link_warns(self):
        r = self.thinkpad(thunderbolt=[enclosure(lane_gbps=10.0)])["gpu.thunderbolt:0-1"]
        self.assertEqual((r.status, r.measured), (Status.WARN, "Thunderbolt 3, 20 Gb/s"))
        self.assertIn("40 Gb/s", r.fix)

    def test_older_thunderbolt_is_shown_not_judged(self):
        r = self.thinkpad(thunderbolt=[enclosure(generation=2, lane_gbps=20.0, lanes=1)])["gpu.thunderbolt:0-1"]
        self.assertEqual((r.status, r.measured, r.expected), (Status.INFO, "Thunderbolt 2, 20 Gb/s", None))

    def test_an_enclosure_without_a_card_has_no_row(self):
        self.assertNotIn("gpu.thunderbolt:0-1", self.thinkpad(thunderbolt=[enclosure(pci=["0000:36:00.0"])]))

    def test_resizable_bar_off_in_an_enclosure_on_a_laptop_is_not_bios_advice(self):
        r = self.thinkpad()["gpu.rebar:0000:22:00.0"]
        self.assertEqual((r.status, r.measured), (Status.INFO, "off (256 MB window)"))
        self.assertNotIn("BIOS in", r.fix)
        self.assertNotIn("Enable", r.fix)
        self.assertIn("no BIOS setting", r.fix)
        self.assertIn("PCIe 3.0 ×4", r.fix)

    def test_resizable_bar_on_a_desktop_keeps_the_bios_advice(self):
        r = self.thinkpad(platform=DESKTOP)["gpu.rebar:0000:22:00.0"]
        self.assertEqual(r.status, Status.WARN)
        self.assertEqual(r.fix, "Enable Above 4G Decoding and Resizable BAR in the BIOS.")
        r = run(platform=DESKTOP, gpus=[egpu(external=False, link=PciLink(cur_gen=4, cur_width=16, max_gen=4,
                                                                           max_width=16))])["gpu.rebar"]
        self.assertEqual((r.status, r.fix), (Status.WARN, "Enable Above 4G Decoding and Resizable BAR in the BIOS."))


class CoolingTests(unittest.TestCase):
    def test_cpu_limit_comes_from_the_sensor_when_no_profile(self):
        hot = Sensor("coretemp", "Package id 0", "temp", 90.0, crit=100.0)
        r = run(sensors=[hot])["cooling.cpu_temp"]
        self.assertEqual((r.status, r.expected), (Status.PASS, "below 95 °C"))
        self.assertEqual(run(sensors=[Sensor("coretemp", "Package id 0", "temp", 97.0, crit=100.0)])
                         ["cooling.cpu_temp"].status, Status.WARN)

    def test_laptop_hot_fix_talks_about_vents_not_coolers(self):
        r = run(sensors=[Sensor("coretemp", "Package id 0", "temp", 99.0, crit=100.0)])["cooling.cpu_temp"]
        self.assertIn("vents", r.fix)
        self.assertNotIn("cooler", r.fix)

    def test_one_row_per_fan_without_the_acpi_duplicate(self):
        fans = [Sensor("acpi_fan", "fan1", "fan", 0.0), Sensor("thinkpad", "fan1", "fan", 5583.0),
                Sensor("thinkpad", "fan2", "fan", 5588.0)]
        found = run(sensors=fans)
        rows = [r for r in found.values() if r.id.startswith("cooling.fan")]
        self.assertEqual([(r.title, r.measured, r.status) for r in rows],
                         [("ThinkPad fan 1", "5583 RPM", Status.PASS), ("ThinkPad fan 2", "5588 RPM", Status.PASS)])

    def test_acpi_fan_alone_is_shown(self):
        found = run(sensors=[Sensor("acpi_fan", "fan1", "fan", 2400.0)])
        self.assertEqual(found["cooling.fan:acpi_fan/fan1"].title, "ACPI fan 1")

    def test_sensor_detect_reads_critical_limit(self):
        p = make_probe({"/sys/class/hwmon/hwmon8/name": "coretemp\n",
                        "/sys/class/hwmon/hwmon8/temp1_input": "64000\n",
                        "/sys/class/hwmon/hwmon8/temp1_label": "Package id 0\n",
                        "/sys/class/hwmon/hwmon8/temp1_crit": "100000\n"})
        self.assertEqual(detect_sensors(p)[0].crit, 100.0)


class BuiltInScreenTests(unittest.TestCase):
    def test_built_in_panel_with_a_code_for_a_model_is_named_plainly(self):
        self.assertEqual(display_name(built_in_panel()), "Built-in display")
        r = run(displays=[built_in_panel()])
        self.assertEqual(r["display.mode:eDP-1"].title, "Built-in display: mode")

    def test_real_model_names_are_kept(self):
        self.assertEqual(display_name(built_in_panel(model="Odyssey G85NB", connector="DP-1")), "Odyssey G85NB")
        self.assertEqual(display_name(built_in_panel(model="0x71EC", connector="DP-1", edid_name="Odyssey G8")),
                         "Odyssey G8")
        self.assertEqual(display_name(built_in_panel(model=None, connector="DP-1")), "DP-1")

    def test_built_in_panel_gets_no_firmware_row(self):
        self.assertNotIn("firmware.display:eDP-1", run(displays=[built_in_panel()]))


class EnclosureMonitorTests(unittest.TestCase):
    """On a laptop, a card in a Thunderbolt enclosure should drive the monitors it is for."""
    def plugged(self, *buses, gpus=None, platform=LAPTOP):
        displays = [built_in_panel(gpu_bus_id="0000:00:02.0")] + [
            Display(f"DP-{i}", model="LG HDR 4K", gpu_bus_id=b) for i, b in enumerate(buses, 2)]
        return run(gpus=gpus or [iris_xe(), egpu()], thunderbolt=[enclosure()], displays=displays,
                   platform=platform)["display.plugged_in"]

    def test_a_monitor_on_the_card_passes(self):
        r = self.plugged("0000:22:00.0")
        self.assertEqual((r.status, r.measured), (Status.PASS, "yes"))

    def test_a_monitor_on_the_laptops_port_warns(self):
        r = self.plugged("0000:00:02.0")
        self.assertEqual((r.status, r.measured), (Status.WARN, "no, into the laptop"))
        self.assertIn("Thunderbolt", r.why)
        self.assertIn("graphics card", r.fix)

    def test_one_on_each_is_information(self):
        self.assertEqual(self.plugged("0000:22:00.0", "0000:00:02.0").status, Status.INFO)

    def test_the_laptops_own_screen_is_not_judged(self):
        self.assertEqual(self.plugged().status, Status.NA)

    def test_a_laptop_without_an_enclosure_is_not_judged(self):
        built_in_card = egpu(external=False)
        self.assertEqual(self.plugged("0000:00:02.0", gpus=[iris_xe(), built_in_card]).status, Status.NA)


class LetInTests(unittest.TestCase):
    """Linux keeps a Thunderbolt device's PCIe shut until it is let in."""
    def test_a_device_not_let_in_warns_and_says_how(self):
        r = run(thunderbolt=[enclosure(authorized=False, pci=[])])["platform.thunderbolt"]
        self.assertEqual((r.status, r.measured), (Status.WARN, "Intel Module 2 PD 85W not let in"))
        self.assertIn("boltctl enroll", r.fix)

    def test_devices_let_in_pass(self):
        r = run(thunderbolt=[enclosure()])["platform.thunderbolt"]
        self.assertEqual((r.status, r.measured), (Status.PASS, "yes"))

    def test_no_thunderbolt_devices_no_row(self):
        self.assertNotIn("platform.thunderbolt", run())


if __name__ == "__main__":
    unittest.main()
