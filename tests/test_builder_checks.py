# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The checks a PC builder makes: factory power limits, memory slots, where
the monitor is plugged in, logged errors, missing drivers, BIOS and firmware."""
import json
import unittest

from onspec.checks import run_checks
from onspec.detect import detect_all
from onspec.detect.errors import scrub_kernel_log
from onspec.model import (Cpu, CpuLimits, Dimm, Display, Gpu, Hardware, KernelErrors, PciDevice,
                          Platform, Status)
from onspec.profiles import ProfileSet
from tests.helpers import make_probe

RYZEN = Cpu(vendor="AuthenticAMD", family=25, model=33)
INTEL = Cpu(vendor="GenuineIntel", family=6, model=183)


def check(hw, cid, profiles=()):
    found = [r for r in run_checks(hw, ProfileSet(list(profiles)), set()) if r.id == cid]
    assert len(found) == 1, (cid, found)
    return found[0]


class PowerLimitTests(unittest.TestCase):
    def limits(self, cpu=RYZEN, chassis=3, **kw):
        hw = Hardware(cpu=cpu, cpu_limits=CpuLimits(**kw) if kw else None, platform=Platform(chassis_type=chassis))
        return check(hw, "cpu.power_limits")

    def test_pbo_is_a_warning(self):
        r = self.limits(power_w=200, tdp_w=105, scalar=10)
        self.assertEqual((r.status, r.measured, r.expected), (Status.WARN, "200 W", "142 W max, 105 W rated"))
        self.assertEqual(r.gauge, {"value": 200, "spec": 142, "limit": True})
        self.assertIn("PBO", r.why)
        self.assertIn("Precision Boost Overdrive", r.fix)
        self.assertEqual(r.brief, "200 W, not 142")

    def test_a_placeholder_limit_still_shows_its_number_and_bar(self):
        r = self.limits(power_w=1000, tdp_w=105, scalar=10)
        self.assertEqual((r.status, r.measured, r.expected, r.brief),
                         (Status.WARN, "1000 W", "142 W max, 105 W rated", "1000 W, not 142"))
        self.assertEqual(r.gauge, {"value": 1000, "spec": 142, "limit": True})
        self.assertIn("no limit", r.note)
        self.assertIn("boost scalar is 10", r.note)
        self.assertIn("Precision Boost Overdrive", r.fix)

    def test_factory_limits_of_every_desktop_class_pass(self):
        for tdp, ppt in ((65, 88), (105, 142), (120, 162), (170, 230)):
            r = self.limits(power_w=ppt, tdp_w=tdp)
            self.assertEqual((r.status, r.expected), (Status.PASS, f"{ppt} W max, {tdp} W rated"), tdp)

    def test_lowered_limit_is_below_spec(self):
        self.assertEqual(self.limits(power_w=88, tdp_w=105).status, Status.WARN)

    def test_unreadable_offers_set_up(self):
        r = self.limits()
        self.assertEqual((r.status, r.action), (Status.CANT_VERIFY, "setup"))

    def test_not_judged_where_the_rule_does_not_hold(self):
        self.assertEqual(self.limits(chassis=10, power_w=80, tdp_w=45).status, Status.NA)      # laptop
        self.assertEqual(self.limits(power_w=54, tdp_w=45).status, Status.INFO)                # mobile part
        self.assertEqual(self.limits(power_w=142, tdp_w=None).status, Status.INFO)
        self.assertEqual(self.limits(cpu=Cpu(vendor="AuthenticAMD", family=21)).status, Status.NA)
        vm = Cpu(vendor="AuthenticAMD", family=25, flags=frozenset({"hypervisor"}))
        self.assertEqual(self.limits(cpu=vm).status, Status.NA)

    def test_intel_limits_removed_by_the_board(self):
        self.assertEqual(self.limits(cpu=INTEL, power_w=4095).status, Status.WARN)
        self.assertEqual(self.limits(cpu=INTEL, power_w=253).status, Status.PASS)
        self.assertEqual(self.limits(cpu=INTEL).status, Status.NA)

    def test_detected_from_zensmu_and_from_the_kernel(self):
        pbo = {"active_limits": {"ppt_w": 1000.0, "tdc_a": 1000.0, "edc_a": 180.0},
               "status": {"scalar": 10.0, "fused": {"tdp_w": 105, "ppt_w": None}}}
        amd = {"/proc/cpuinfo": "vendor_id\t: AuthenticAMD\ncpu family\t: 25\nmodel\t\t: 33\n"}
        got = detect_all(make_probe(files=amd, commands={"zensmu-limits": json.dumps(pbo)}), zensmu_tried=lambda cpu: True).cpu_limits
        self.assertEqual((got.power_w, got.tdp_w, got.scalar), (1000, 105, 10))
        for broken in ("", "[]", "{}", '{"active_limits": 3}', '{"active_limits": {"ppt_w": "x"}}'):
            self.assertIsNone(detect_all(make_probe(files=amd, commands={"zensmu-limits": broken}), zensmu_tried=lambda cpu: True).cpu_limits)
        rapl = "/sys/class/powercap/intel-rapl:0/constraint_"
        intel = {"/proc/cpuinfo": "vendor_id\t: GenuineIntel\ncpu family\t: 6\nmodel\t\t: 183\n",
                 rapl + "0_name": "long_term\n", rapl + "0_power_limit_uw": "125000000\n",
                 rapl + "1_name": "short_term\n", rapl + "1_power_limit_uw": "253000000\n"}
        self.assertEqual(detect_all(make_probe(files=intel)).cpu_limits.power_w, 253)


def sticks(*places, kind="DDR4"):
    return [Dimm(locator=loc, bank=bank, size_bytes=2**34, type=kind) for loc, bank in places]


class SlotTests(unittest.TestCase):
    def slots(self, dimms, slots=4):
        return check(Hardware(dimms=dimms, dimm_slots=slots), "memory.slots")

    def test_both_channels(self):
        for places in ((("DIMM_A2", "BANK 1"), ("DIMM_B2", "BANK 3")),
                       (("ChannelA-DIMM1", "BANK 0"), ("ChannelB-DIMM1", "BANK 1")),
                       (("DIMM 1", "P0 CHANNEL A"), ("DIMM 1", "P0 CHANNEL B")),
                       (("Controller0-ChannelA-DIMM0", "BANK 0"), ("Controller1-ChannelA-DIMM0", "BANK 0"))):
            r = self.slots(sticks(*places))
            self.assertEqual((r.status, r.measured), (Status.PASS, "2 sticks, 2 channels"), places)

    def test_both_sticks_in_one_channel(self):
        r = self.slots(sticks(("DIMM_A1", "BANK 0"), ("DIMM_A2", "BANK 1")))
        self.assertEqual((r.status, r.measured), (Status.WARN, "2 sticks, 1 channel"))
        self.assertIn("A2 and B2", r.fix)

    def test_not_judged(self):
        self.assertEqual(self.slots([]).status, Status.NA)
        self.assertEqual(self.slots(sticks(("DIMM_A2", None))).status, Status.INFO)          # one stick
        self.assertEqual(self.slots(sticks(("DIMM 0", "BANK 0"), ("DIMM 1", "BANK 1"))).status, Status.INFO)
        self.assertEqual(self.slots(sticks(("A", "BANK 0"), ("B", "BANK 1"), kind="LPDDR5")).status, Status.NA)

    def test_detects_bank_and_slot_count(self):
        dmi = ("E: MEMORY_ARRAY_NUM_DEVICES=4\nE: MEMORY_DEVICE_0_LOCATOR=DIMM 1\n"
               "E: MEMORY_DEVICE_0_BANK_LOCATOR=P0 CHANNEL A\nE: MEMORY_DEVICE_0_SIZE=17179869184\n")
        hw = detect_all(make_probe(commands={"udevadm-dmi": dmi}))
        self.assertEqual((hw.dimm_slots, hw.dimms[0].bank), (4, "P0 CHANNEL A"))


CARD = Gpu("0000:08:00.0", vendor_id="10de", name="RTX")
IGPU = Gpu("0000:0a:00.0", vendor_id="1002", vram_mib=512)


class MonitorTests(unittest.TestCase):
    def plugged(self, gpus, *buses, chassis=3):
        hw = Hardware(gpus=gpus, platform=Platform(chassis_type=chassis),
                      displays=[Display(f"DP-{i}", gpu_bus_id=b) for i, b in enumerate(buses)])
        return check(hw, "display.plugged_in").status

    def test_where_the_monitor_is_plugged_in(self):
        card, igpu = CARD.bus_id, IGPU.bus_id
        self.assertEqual(self.plugged([CARD], card), Status.PASS)
        self.assertEqual(self.plugged([CARD, IGPU], card), Status.PASS)
        self.assertEqual(self.plugged([CARD, IGPU], igpu), Status.WARN)
        self.assertEqual(self.plugged([CARD, IGPU], card, igpu), Status.INFO)

    def test_not_judged(self):
        self.assertEqual(self.plugged([IGPU], IGPU.bus_id), Status.NA)
        self.assertEqual(self.plugged([CARD, IGPU], IGPU.bus_id, chassis=10), Status.NA)
        self.assertEqual(self.plugged([CARD]), Status.NA)
        self.assertEqual(self.plugged([CARD, IGPU], None), Status.NA)

    def test_detects_the_card_behind_a_connector(self):
        probe = make_probe(files={"/sys/class/drm/card1-DP-1/edid": b"", "/sys/class/drm/card1/device/uevent":
                                  "DRIVER=nvidia\nPCI_SLOT_NAME=0000:08:00.0\n"},
                           commands={"hyprctl-monitors": '[{"name": "DP-1", "width": 1, "height": 1}]'})
        self.assertEqual(detect_all(probe).displays[0].gpu_bus_id, "0000:08:00.0")


LOG = """MCE: In-kernel MCE decoding enabled.
pcieport 0000:00:07.1: AER: enabled with IRQ 30
[UFW BLOCK] IN=wlan0 OUT= MAC=02:00:00:00:00:01 SRC=192.0.2.7 DST=192.0.2.9 I/O error, dev sda
I/O error, dev sdb, sector 100 op 0x0:(READ)
NVRM: Xid (PCI:0000:08:00): 31, pid=123, name=App, MMU Fault
"""
BAD = """mce: [Hardware Error]: Machine check events logged
pcieport 0000:00:01.1: AER: Uncorrectable (Fatal) error message received from 0000:01:00.0
pcieport 0000:00:01.1: AER: Correctable error message received from 0000:01:00.0
I/O error, dev nvme0n1, sector 2048 op 0x0:(READ) flags 0x80700
NVRM: Xid (PCI:0000:08:00): 79, pid='<unknown>', name=<unknown>, GPU has fallen off the bus.
"""

# Lines a healthy MacBook Air (M1) logs, and two that only look like failures.
MAC_LOG = """apple-dcp 231c00000.dcp: RTKit: syslog message: UPPipe.cpp:3767: IOMFB read_pmu_data_sync: pmu ram read error (e00800d8)
macsmc 23e400000.smc: RTKit: syslog message: charger.cpp:3203: Not charging:400001
nvme-apple 27bcc0000.nvme: RTKit: syslog message: cmd.c:6546:  boot mode normal
nvme-apple 27bcc0000.nvme: I/O 5(aq:0) timeout in state 1: completion polled
apple_soc_edac 200100000.error-handler: monitoring 2 error sources
apple-dcp 271c00000.dcp: RTKit: co-processor has crashed
apple-dcp 271c00000.dcp: unusable external display processor has crashed
"""
MAC_BAD = """apple_soc_edac 200100000.error-handler: hardware error: sep source 1 (IRQ 40)
EDAC DEVICE0: UE: 200100000.error-handler instance: soc0 block: error0 count: 1 'sep source 1'
nvme-apple 27bcc0000.nvme: RTKit crashed; unable to recover without a reboot
nvme-apple 27bcc0000.nvme: RTKit: co-processor has crashed
nvme-apple 27bcc0000.nvme: I/O 12(aq:0) timeout: resetting controller CC=0x00460001 CSTS=0x00000001 CQ=3/1 status=0x0000 cid=12
aurora 206400000.gpu: RTKit: co-processor has crashed
aurora 206400000.gpu: GPU firmware crashed, failing all jobs
aurora 206400000.gpu: ** GPU timeout nya~!!!!! **
aurora 206400000.gpu: GPU fault nya~!!!!!
apple-dcp 231c00000.dcp: RTKit: co-processor has crashed
apple-dcp 231c00000.dcp: DCP has crashed
macsmc 23e400000.smc: RTKit: co-processor crashed without a readable log
macsmc 23e400000.smc: RTKit: co-processor crashed; crashlog written after 100 ms
macsmc-reboot macsmc-reboot: PMU logged 1 boot error(s) and 0 panic(s)
"""


class ErrorLogTests(unittest.TestCase):
    def read(self, text):
        return detect_all(make_probe(commands={"kernel-log": text} if text is not None else {}))

    def test_sorts_real_errors_from_noise(self):
        self.assertEqual(self.read(LOG).errors, KernelErrors(graphics_app=1))
        self.assertEqual(self.read(BAD).errors, KernelErrors(cpu_memory=1, pcie=1, pcie_corrected=1, drive=1,
                                                             graphics=1))
        self.assertIsNone(self.read(None).errors)

    def rows(self, text, mac=False):
        hw = self.read(text)
        if mac:
            hw.cpu = Cpu(vendor="Apple")
        return {r.id: r for r in run_checks(hw, ProfileSet([]), set()) if r.category == "errors"}

    def test_a_clean_log_lists_what_was_looked_for(self):
        rows = self.rows("")
        self.assertEqual(list(rows), ["errors.cpu_memory", "errors.pcie", "errors.pcie_corrected", "errors.drive",
                                      "errors.graphics"])
        for r in rows.values():
            self.assertEqual((r.status, r.measured, r.expected, r.quiet), (Status.PASS, "none logged", "none", False), r.id)
        self.assertEqual([r.brief for r in rows.values()][0], "None logged")       # what the home tile says
        self.assertEqual(self.rows("", mac=True).keys(), {"errors.chip", "errors.drive", "errors.graphics",
                                                          "errors.display", "errors.controller"})

    def test_each_kind_has_its_own_row(self):
        rows = self.rows(BAD)
        for cid, title in (("errors.cpu_memory", "Processor or memory"), ("errors.pcie", "PCIe links"),
                           ("errors.drive", "Drives"), ("errors.graphics", "Graphics card")):
            self.assertEqual((rows[cid].title, rows[cid].status, rows[cid].measured, rows[cid].brief),
                             (title, Status.WARN, "1 event", "1 event"), cid)
        self.assertEqual((rows["errors.pcie_corrected"].status, rows["errors.pcie_corrected"].measured), (Status.INFO, "1 event"))
        self.assertIn("a few are normal", rows["errors.pcie_corrected"].note)
        self.assertFalse(any(r.id.startswith("platform.errors") for r in run_checks(self.read(BAD), ProfileSet([]), set())))

    def test_one_report_is_one_event_however_many_lines_it_takes(self):
        report = """mce: [Hardware Error]: Machine check events logged
[Hardware Error]: Uncorrected, software containable error.
[Hardware Error]: CPU:1 (19:21:2) MC19_STATUS[-|UE|-|AddrV|-|SyndV|CECC|Deferred|-|Scrub]: 0xa5e353f7cfb84840
[Hardware Error]: Error Addr: 0x0000000000000000
[Hardware Error]: IPID: 0x0000000000000000, Syndrome: 0x0000000000000000
[Hardware Error]: Bank 19 is reserved.
[Hardware Error]: cache level: RESV, tx: INSN
"""
        one = self.rows(report)["errors.cpu_memory"]
        self.assertEqual(one.measured, "1 event")
        self.assertIn("often a one-off", one.fix)
        self.assertNotIn("Reseat the part", one.fix.split(". ")[0])
        self.assertIn("Bank 19 is reserved.", one.note)           # the kernel's own words, on opening the row
        two = self.rows(report + "usb 1-1: new device\nwlan0: associated\nnvme0: ok\n" + report)["errors.cpu_memory"]
        self.assertEqual(two.measured, "2 events")
        self.assertTrue(two.fix.startswith("Reseat"))

    def test_an_event_says_when(self):
        timed = "".join(f"2026-12-26T14:17:55-06:00 somehost kernel: {line}\n" for line in
                        ("mce: [Hardware Error]: Machine check events logged", "[Hardware Error]: Bank 19 is reserved."))
        hw = detect_all(make_probe(commands={"kernel-log": "mce: [Hardware Error]: Machine check events logged\n"
                                             "[Hardware Error]: Bank 19 is reserved.\n", "kernel-log-timed": timed}))
        row = next(r for r in run_checks(hw, ProfileSet([]), set()) if r.id == "errors.cpu_memory")
        self.assertEqual(row.measured, "1 event, 26 Dec 14:17")
        self.assertNotIn("somehost", json.dumps(row.to_dict()))

    def test_many_corrected_link_errors_point_at_the_slot(self):
        aer = ("pcieport 0000:40:01.1: AER: Correctable error message received from 0000:41:00.0\n"
               "nvidia 0000:41:00.0: PCIe Bus Error: severity=Correctable, type=Data Link Layer, (Receiver ID)\n"
               "nvidia 0000:41:00.0:   device [10de:2204] error status/mask=00000040/0000a000\n"
               "nvidia 0000:41:00.0:    [ 6] BadTLP\n")
        row = self.rows(aer * 571)["errors.pcie_corrected"]
        self.assertEqual((row.status, row.measured), (Status.INFO, "571 events"))
        self.assertIn("slot", row.note)
        self.assertNotIn("slot", self.rows(aer * 3)["errors.pcie_corrected"].note)

    def test_an_apps_graphics_fault_is_a_note_not_an_error(self):
        rows = self.rows(LOG)
        self.assertEqual(rows["errors.graphics"].status, Status.PASS)
        self.assertEqual((rows["errors.graphics_app"].status, rows["errors.graphics_app"].measured), (Status.INFO, "1 event"))
        self.assertNotIn("errors.graphics_app", self.rows(""))
        self.assertNotIn("name=App", json.dumps([r.to_dict() for r in rows.values()]))     # an app's name stays in the log

    def test_a_log_that_cant_be_read_says_so(self):
        rows = self.rows(None)
        self.assertEqual([(r.id, r.status, r.measured) for r in rows.values()], [("errors.log", Status.INFO, "couldn't be read")])

    def test_a_macs_failures_are_counted_once_each(self):
        self.assertEqual(self.read(MAC_LOG).errors, KernelErrors())
        self.assertEqual(self.read(MAC_BAD).errors, KernelErrors(chip=1, drive=2, graphics=1, graphics_app=2, display=1,
                                                                 controller=1, crashed_before=1))
        kept = scrub_kernel_log(MAC_LOG + MAC_BAD)
        self.assertNotIn("0000.", kept)
        self.assertEqual(self.read(kept).errors, self.read(MAC_BAD).errors)

    def test_a_mac_gets_a_macs_advice(self):
        rows = self.rows(MAC_BAD, mac=True)
        for cid in ("errors.chip", "errors.drive", "errors.graphics", "errors.display", "errors.controller"):
            self.assertEqual(rows[cid].status, Status.WARN, cid)
            self.assertIn("Apple Diagnostics", rows[cid].fix)
            for pc in ("BIOS", "Reseat", "cables"):
                self.assertNotIn(pc, rows[cid].fix)
        self.assertTrue(rows["errors.drive"].fix.startswith("Back up"))
        self.assertFalse(rows["errors.display"].fix.startswith("Back up"))
        self.assertIn("memory errors", rows["errors.chip"].note)
        self.assertEqual(rows["errors.crashed_before"].status, Status.INFO)
        healthy = self.rows(MAC_LOG, mac=True)
        self.assertTrue(all(r.status == Status.PASS for r in healthy.values()))
        self.assertNotIn("Apple", self.rows(BAD)["errors.drive"].fix)

    def test_events_survive_a_snapshot(self):
        report = "mce: [Hardware Error]: Machine check events logged\n[Hardware Error]: Bank 19 is reserved.\n"
        text = report + "usb: x\nusb: y\nusb: z\n" + report
        self.assertEqual(self.rows(scrub_kernel_log(text))["errors.cpu_memory"].measured, "2 events")

    def test_a_snapshot_never_holds_the_timed_log(self):
        from onspec.snapshot import minimise_commands
        kept = minimise_commands({"kernel-log.txt": "x\n", "kernel-log-timed.txt": "2026-12-26T14:17:55-06:00 somehost kernel: x\n"})
        self.assertNotIn("kernel-log-timed.txt", kept)

    def test_snapshots_keep_no_log_text(self):
        kept = scrub_kernel_log(LOG + BAD)
        for private in ("02:00:00", "192.0.2", "name=App", "sector 2048"):
            self.assertNotIn(private, kept)
        self.assertEqual(self.read(kept).errors, self.read(LOG + BAD).errors)


class DriverTests(unittest.TestCase):
    def probe(self, cls, driver):
        dev = "/sys/bus/pci/devices/0000:07:00.0"
        files = {f"{dev}/class": cls + "\n", f"{dev}/vendor": "0x8086\n", f"{dev}/device": "0x15f3\n"}
        if driver:
            files[f"{dev}/driver/.keep"] = ""
        return make_probe(files=files)

    def test_missing_driver(self):
        hw = detect_all(self.probe("0x020000", False))
        self.assertEqual(hw.undriven, [PciDevice("0000:07:00.0", "network device", "8086", "15f3")])
        r = check(hw, "platform.drivers")
        self.assertEqual((r.status, r.measured), (Status.WARN, "network device (8086:15f3)"))
        self.assertFalse(r.quiet)

    def test_the_device_is_named_and_said_what_it_is(self):
        dev = "/sys/bus/pci/devices/0000:26:00.0"
        files = {f"{dev}/class": "0x020000\n", f"{dev}/vendor": "0x8086\n", f"{dev}/device": "0x15f3\n"}
        row = '26:00.0 "Ethernet controller" "Intel Corporation" "Ethernet Controller I225-V" -r03 -p00 "" ""\n'
        hw = detect_all(make_probe(files=files, commands={"lspci-device__0000_26_00.0": row}))
        self.assertEqual(hw.undriven[0].name, "Intel Ethernet Controller I225-V")
        r = check(hw, "platform.drivers")
        self.assertEqual(r.measured, "Intel Ethernet Controller I225-V (network device, 8086:15f3)")
        self.assertIn("network device", r.why)
        self.assertIn("If you don't use it", r.fix)
        self.assertNotIn("doesn't work", r.why)          # nothing says a device nobody plugged into is broken

    def test_a_device_the_pci_list_doesnt_know_keeps_its_numbers(self):
        dev = "/sys/bus/pci/devices/0000:26:00.0"
        files = {f"{dev}/class": "0x020000\n", f"{dev}/vendor": "0x1022\n", f"{dev}/device": "0x1487\n"}
        row = '26:00.0 "Ethernet controller" "Advanced Micro Devices, Inc. [AMD]" "Device 1487" -r00 -p00 "" ""\n'
        for commands in ({"lspci-device__0000_26_00.0": row}, {}):
            hw = detect_all(make_probe(files=files, commands=commands))
            self.assertIsNone(hw.undriven[0].name)
            self.assertEqual(check(hw, "platform.drivers").measured, "network device (1022:1487)")

    def test_fine_or_not_judged(self):
        self.assertEqual(check(detect_all(self.probe("0x020000", True)), "platform.drivers").status, Status.PASS)
        self.assertEqual(check(detect_all(self.probe("0x060000", False)), "platform.drivers").status, Status.PASS)
        self.assertEqual(check(detect_all(make_probe()), "platform.drivers").status, Status.NA)


class GaugeTests(unittest.TestCase):
    def test_every_gauge_has_usable_numbers(self):
        hw = Hardware(cpu=RYZEN, dimms=[Dimm("DIMM_A1", size_bytes=2**34, type="DDR4", speed_mts=3600, configured_mts=2133)],
                      cpu_limits=CpuLimits(power_w=142, tdp_w=105))
        gauges = {r.id: r.gauge for r in run_checks(hw, ProfileSet([]), set()) if r.gauge}
        self.assertEqual(gauges["memory.speed"], {"value": 2133, "spec": 3600, "limit": False})
        self.assertEqual(gauges["cpu.power_limits"], {"value": 142, "spec": 142, "limit": True})


if __name__ == "__main__":
    unittest.main()
