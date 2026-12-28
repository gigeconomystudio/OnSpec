# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import unittest

from onspec.detect.cpu import detect_board, detect_cpu, detect_platform
from tests.helpers import make_probe

CPUINFO = """processor\t: 0
vendor_id\t: AuthenticAMD
cpu family\t: 25
model\t\t: 33
model name\t: AMD Ryzen 9 5900X 12-Core Processor
microcode\t: 0xa201213
flags\t\t: fpu vme cppc svm
 
processor\t: 1
vendor_id\t: AuthenticAMD
"""

CPU = "/sys/devices/system/cpu"


class CpuTests(unittest.TestCase):
    def test_cpu_desktop(self):
        p = make_probe({
            "/proc/cpuinfo": CPUINFO,
            f"{CPU}/cpu0/cpufreq/scaling_driver": "amd-pstate-epp\n",
            f"{CPU}/cpufreq/boost": "1\n",
            f"{CPU}/cpu0/cpuidle/state0/name": "POLL\n",
            f"{CPU}/cpu0/cpuidle/state1/name": "C1\n",
            f"{CPU}/cpu0/cpuidle/state2/name": "C2\n",
            f"{CPU}/cpu0/acpi_cppc/highest_perf": "166\n",
        })
        cpu = detect_cpu(p)
        self.assertEqual(cpu.vendor, "AuthenticAMD")
        self.assertEqual((cpu.family, cpu.model), (25, 33))
        self.assertEqual(cpu.name, "AMD Ryzen 9 5900X 12-Core Processor")
        self.assertEqual(cpu.microcode, "0xa201213")
        self.assertIn("cppc", cpu.flags)
        self.assertEqual(cpu.freq_driver, "amd-pstate-epp")
        self.assertIs(cpu.boost, True)
        self.assertEqual(cpu.cstates, ["POLL", "C1", "C2"])
        self.assertIs(cpu.acpi_cppc, True)

    def test_cstates_sorted_numerically(self):
        files = {f"{CPU}/cpu0/cpuidle/state{i}/name": f"S{i}" for i in range(11)}
        self.assertEqual(detect_cpu(make_probe(files)).cstates[-2:], ["S9", "S10"])

    def test_cpu_missing_everything(self):
        cpu = detect_cpu(make_probe())
        self.assertIsNone(cpu.vendor)
        self.assertIsNone(cpu.family)
        self.assertIsNone(cpu.boost)
        self.assertEqual(cpu.cstates, [])
        self.assertIs(cpu.acpi_cppc, False)
        self.assertEqual(cpu.flags, frozenset())


class BoardTests(unittest.TestCase):
    def test_board_desktop(self):
        d = "/sys/class/dmi/id"
        p = make_probe({f"{d}/board_vendor": "ASUSTeK COMPUTER INC.\n",
                        f"{d}/board_name": "ROG STRIX B550-I GAMING\n",
                        f"{d}/bios_version": "4304\n",
                        f"{d}/bios_date": "08/19/2026\n"})
        b = detect_board(p)
        self.assertEqual((b.vendor, b.name, b.bios_version, b.bios_date),
                         ("ASUSTeK COMPUTER INC.", "ROG STRIX B550-I GAMING",
                          "4304", "08/19/2026"))


class ModelNameTests(unittest.TestCase):
    """A laptop's sold name: its maker's model number alone doesn't say what the computer is."""
    def board(self, **files):
        d = "/sys/class/dmi/id"
        return detect_board(make_probe({f"{d}/board_vendor": "LENOVO\n", f"{d}/board_name": "21CCS8FQ00\n",
                                        **{f"{d}/{k}": v + "\n" for k, v in files.items()}}))

    def test_the_family_is_the_sold_name(self):
        b = self.board(product_family="ThinkPad X1 Carbon Gen 10", product_version="ThinkPad X1 Carbon Gen 10")
        self.assertEqual(b.family, "ThinkPad X1 Carbon Gen 10")
        self.assertEqual(b.shown, "21CCS8FQ00")        # what shares and saved values name it by doesn't change

    def test_the_version_stands_in_for_a_missing_family(self):
        self.assertEqual(self.board(product_version="ThinkPad T14 Gen 3").family, "ThinkPad T14 Gen 3")
        self.assertEqual(self.board(product_family="Default string", product_version="ThinkPad T14 Gen 3").family,
                         "ThinkPad T14 Gen 3")

    def test_a_makers_placeholder_is_never_a_name(self):
        for filler in ("To be filled by O.E.M.", "To Be Filled By O.E.M.", "System Product Name", "System Version",
                       "Default string", "Not Applicable", "None", "", "   "):
            b = self.board(product_family=filler, product_version=filler)
            self.assertIsNone(b.family, filler)
            self.assertEqual(b.shown, "21CCS8FQ00", filler)

    def test_a_computer_saved_before_this_was_read_keeps_its_board_name(self):
        self.assertEqual((self.board().family, self.board().shown), (None, "21CCS8FQ00"))


class PlatformTests(unittest.TestCase):
    SB = "/sys/firmware/efi/efivars/SecureBoot-8be4df61-93ca-11d2-aa0d-00e098032b8c"

    def test_platform_secure_boot_off(self):
        p = make_probe({self.SB: b"\x06\x00\x00\x00\x00",
                        "/sys/class/tpm/tpm0/tpm_version_major": "2\n",
                        "/dev/kvm": "",
                        "/sys/class/iommu/ivhd0/x": "",
                        "/proc/meminfo": "MemTotal:       65000000 kB\nSwapTotal:       8388604 kB\n",
                        "/proc/sys/kernel/osrelease": "7.3.6-17-omarchy\n",
                        "/proc/sys/kernel/random/boot_id": "abc\n"})
        pl = detect_platform(p)
        self.assertIs(pl.uefi, True)
        self.assertIs(pl.secure_boot, False)
        self.assertEqual(pl.tpm_version, 2)
        self.assertIs(pl.kvm, True)
        self.assertIs(pl.iommu, True)
        self.assertEqual((pl.mem_total_kb, pl.swap_total_kb), (65000000, 8388604))
        self.assertEqual(pl.kernel, "7.3.6-17-omarchy")
        self.assertEqual(pl.boot_id, "abc")

    def test_secure_boot_on(self):
        self.assertIs(detect_platform(make_probe({self.SB: b"\x06\x00\x00\x00\x01"})).secure_boot, True)

    def test_no_efivars_and_no_efi(self):
        pl = detect_platform(make_probe({"/sys/firmware/efi/x": ""}))
        self.assertIs(pl.uefi, True)
        self.assertIsNone(pl.secure_boot)
        pl = detect_platform(make_probe({"/sys/firmware/acpi/x": ""}))
        self.assertIs(pl.uefi, False)
        pl = detect_platform(make_probe())
        self.assertIsNone(pl.uefi)
        self.assertIs(pl.kvm, False)
        self.assertIs(pl.iommu, False)
        self.assertIsNone(pl.tpm_version)
        self.assertIsNone(pl.mem_total_kb)


class IntelBoostTests(unittest.TestCase):
    """intel_pstate has no cpufreq/boost: it says no_turbo instead (0 means boost is on)."""
    def test_no_turbo_0_is_boost_on(self):
        self.assertIs(detect_cpu(make_probe({f"{CPU}/intel_pstate/no_turbo": "0\n"})).boost, True)

    def test_no_turbo_1_is_boost_off(self):
        self.assertIs(detect_cpu(make_probe({f"{CPU}/intel_pstate/no_turbo": "1\n"})).boost, False)

    def test_cpufreq_boost_is_read_first(self):
        files = {f"{CPU}/cpufreq/boost": "1\n", f"{CPU}/intel_pstate/no_turbo": "1\n"}
        self.assertIs(detect_cpu(make_probe(files)).boost, True)

    def test_neither_is_unknown(self):
        self.assertIsNone(detect_cpu(make_probe({})).boost)


if __name__ == "__main__":
    unittest.main()
