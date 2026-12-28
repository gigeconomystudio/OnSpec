# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import unittest

from onspec.checks import bar_counts, board_fix, run_checks, summarize
from onspec.model import Board, Cpu, Dimm, Hardware, Platform, Spd, Status
from onspec.profiles import Fact, Profile, ProfileSet

CPU_NOTE = ("Above the CPU's guaranteed memory speed (3200 MT/s), within the kit's "
            "rating (3600 MT/s). If the computer crashes or freezes, try the CPU's guaranteed speed first.")
FALLBACK_NOTE = "Rated profile could not be read; using the speed the firmware reports."
DOCP = "BIOS → Ai Tweaker → Ai Overclock Tuner → D.O.C.P."
URL = "https://example.com"

CPU = Cpu(vendor="AuthenticAMD", family=25, model=33, flags=frozenset({"cppc"}),
          freq_driver="amd-pstate-epp", boost=True, cstates=["POLL", "C1", "C2"])
BOARD = Board(vendor="ASUSTeK COMPUTER INC.", name="ROG STRIX B550-I GAMING", bios_version="4304")


def fact(key, value, status="claimed", confirmations=1):
    return Fact(key, value, status, URL if status != "observed" else "Ryzen 9 5900X desktop", confirmations)


def cpu_profile(**facts):
    return Profile("cpu.toml", "cpu", "AMD Ryzen 9 5900X",
                   {"vendor": "AuthenticAMD", "family": 25, "models": [33]},
                   facts={k: v for k, v in facts.items()})


def mem_profile(rated=3600):
    return Profile("mem.toml", "memory", "Corsair", {"part_number": ["CMW64GX4M2D3600C18"]},
                   facts={"rated_mts": fact("rated_mts", rated)})


def board_profile(**fixes):
    return Profile("board.toml", "board", "Strix", {"vendor": BOARD.vendor, "name": BOARD.name},
                   fixes=fixes)


def dimms(*speeds, part="CMW64GX4M2D3600C18", rated=None):
    return [Dimm(locator=f"D{i}", part_number=part, speed_mts=rated or s, configured_mts=s)
            for i, s in enumerate(speeds)]


def hw(**over):
    base = dict(cpu=CPU, board=BOARD, platform=Platform(uefi=True, secure_boot=False, tpm_version=2,
                                                        kvm=True, iommu=True, swap_total_kb=8388604))
    base.update(over)
    return Hardware(**base)


def result(results, check_id):
    return next(r for r in results if r.id == check_id)


class MemoryTests(unittest.TestCase):
    def test_memory_desktop_passes_with_note(self):
        ps = ProfileSet([mem_profile(), cpu_profile(max_memory_mts=fact("max_memory_mts", 3200))])
        r = result(run_checks(hw(dimms=dimms(3600, 3600)), ps, set()), "memory.speed")
        self.assertEqual(r.status, Status.PASS)
        self.assertEqual(r.note, CPU_NOTE)
        self.assertEqual(r.measured, "3600 MT/s")

    def test_memory_fallback_warns_with_board_fix(self):
        ps = ProfileSet([mem_profile(), cpu_profile(max_memory_mts=fact("max_memory_mts", 3200)),
                         board_profile(docp=DOCP)])
        r = result(run_checks(hw(dimms=dimms(2133, 2133)), ps, set()), "memory.speed")
        self.assertEqual(r.status, Status.WARN)
        self.assertEqual(r.fix, DOCP)
        self.assertEqual(r.why, "Your RAM runs below its rated speed, leaving rated performance unused.")

    def test_factory_overclock_named_when_running(self):
        h = hw(dimms=dimms(3600, 3600, part="X"), spds=[Spd("a", 2133, 3600, "X")])
        r = result(run_checks(h, ProfileSet([]), set()), "memory.speed")
        self.assertEqual(r.status, Status.PASS)
        self.assertEqual(r.measured, "3600 MT/s (D.O.C.P. factory overclock)")
        self.assertEqual(r.why, "Your RAM runs its factory overclock profile (D.O.C.P., rated 3600 MT/s; "
                                "JEDEC default 2133 MT/s). OnSpec counts this as on spec.")

    def test_factory_overclock_offered_when_off(self):
        h = hw(dimms=dimms(2133, part="X"), spds=[Spd("a", 2133, 3600, "X")])
        r = result(run_checks(h, ProfileSet([]), set()), "memory.speed")
        self.assertEqual(r.status, Status.WARN)
        self.assertEqual(r.expected, "3600 MT/s")
        self.assertEqual(r.why, "Your RAM runs at its JEDEC default. Its factory overclock profile "
                                "(D.O.C.P., rated 3600 MT/s) is available and counts as on spec; "
                                "turn it on to get the speed you paid for.")

    def test_spec_shown_is_the_kits_rating_above_the_cpus(self):
        ps = ProfileSet([cpu_profile(max_memory_mts=fact("max_memory_mts", 3200))])
        h = hw(dimms=dimms(2133, part="X"), spds=[Spd("a", 2133, 3600, "X")])
        r = result(run_checks(h, ps, set()), "memory.speed")
        self.assertEqual((r.status, r.expected), (Status.WARN, "up to 3600 MT/s"))

    def test_factory_overclock_is_xmp_on_other_boards(self):
        h = hw(board=Board(vendor="Micro-Star International Co., Ltd.", name="B550"),
               dimms=dimms(3600, part="X"), spds=[Spd("a", 2133, 3600, "X")])
        self.assertIn("(XMP, rated 3600 MT/s", result(run_checks(h, ProfileSet([]), set()), "memory.speed").why)

    def test_jedec_kit_is_not_a_factory_overclock(self):
        h = hw(dimms=dimms(3200, part="X"), spds=[Spd("a", 3200, None, "X")])
        r = result(run_checks(h, ProfileSet([]), set()), "memory.speed")
        self.assertEqual(r.why, "Your RAM runs at its rated speed.")

    def test_generic_fix_names_docp_as_baseline(self):
        h = hw(dimms=dimms(2133, part="X"), spds=[Spd("a", 2133, 3600, "X")])
        r = result(run_checks(h, ProfileSet([]), set()), "memory.speed")
        self.assertEqual(r.fix, "Enable the memory's rated profile (D.O.C.P.) in the BIOS or UEFI setup. "
                                "It is the kit's own rating, not an overclock.")

    def test_generic_fix_names_xmp_on_intel(self):
        intel = Cpu(vendor="GenuineIntel", family=6, model=151)
        h = hw(cpu=intel, board=Board(vendor="Micro-Star International Co., Ltd."),
               dimms=dimms(2133, part="X"), spds=[Spd("a", 2133, 3600, "X")])
        r = result(run_checks(h, ProfileSet([]), set()), "memory.speed")
        self.assertIn("(XMP)", r.fix)

    def test_memory_without_profiles_uses_spd(self):
        h = hw(dimms=dimms(3600, 3600, part="UNKNOWN"), spds=[Spd("8-0050", 2133, 3600, "UNKNOWN")])
        r = result(run_checks(h, ProfileSet([]), set()), "memory.speed")
        self.assertEqual(r.status, Status.PASS)
        self.assertIsNone(r.note)

    def test_memory_no_spd_no_profile(self):
        r = result(run_checks(hw(dimms=dimms(2400, part="X")), ProfileSet([]), set()), "memory.speed")
        self.assertEqual(r.status, Status.PASS)
        self.assertEqual(r.note, FALLBACK_NOTE)

    def test_memory_mixed_dimms_uses_slowest(self):
        h = hw(dimms=dimms(3200, 3200, 2933, 2933, part="X"), spds=[Spd("a", 2133, 3200, "X")])
        r = result(run_checks(h, ProfileSet([]), set()), "memory.speed")
        self.assertEqual(r.status, Status.WARN)
        self.assertEqual(r.measured, "2933 MT/s")

    def test_mixed_kits_use_the_lowest_rating(self):
        h = hw(dimms=dimms(3200, 3200, part="X"), spds=[Spd("a", 2133, 3600, "A"), Spd("b", 2133, 3200, "B")])
        self.assertEqual(result(run_checks(h, ProfileSet([]), set()), "memory.speed").status, Status.PASS)

    def test_mixed_kit_profiles_use_the_lowest_rating(self):
        slow = Profile("slow.toml", "memory", "Slow kit", {"part_number": ["SLOW"]},
                       facts={"rated_mts": fact("rated_mts", 3200)})
        h = hw(dimms=dimms(3200, part="CMW64GX4M2D3600C18") + dimms(3200, part="SLOW"))
        r = result(run_checks(h, ProfileSet([mem_profile(), slow]), set()), "memory.speed")
        self.assertEqual(r.status, Status.PASS)

    def test_memory_overclock_is_info(self):
        h = hw(dimms=dimms(3800, part="X"), spds=[Spd("a", 2133, 3600, "X")])
        self.assertEqual(result(run_checks(h, ProfileSet([]), set()), "memory.speed").status, Status.INFO)

    def test_memory_no_dimms(self):
        self.assertEqual(result(run_checks(hw(), ProfileSet([]), set()), "memory.speed").status, Status.NA)

    def test_observed_cpu_fact_cannot_warn(self):
        ps = ProfileSet([mem_profile(),
                         cpu_profile(max_memory_mts=fact("max_memory_mts", 3200, "observed", 1))])
        r = result(run_checks(hw(dimms=dimms(3600, 3600)), ps, set()), "memory.speed")
        self.assertEqual(r.status, Status.PASS)
        self.assertNotIn("guaranteed", r.note)
        self.assertTrue(r.note.startswith("Reported by the community (unconfirmed): "))

    def test_observed_kit_fact_cannot_warn(self):
        p = mem_profile()
        p.facts["rated_mts"] = fact("rated_mts", 4000, "observed", 2)
        h = hw(dimms=dimms(3600), spds=[Spd("a", 2133, 3600, "CMW64GX4M2D3600C18")])
        r = result(run_checks(h, ProfileSet([p]), set()), "memory.speed")
        self.assertEqual(r.status, Status.PASS)
        self.assertIn("Reported by the community (unconfirmed): ", r.note)


class FclkTests(unittest.TestCase):
    PS = ProfileSet([mem_profile(), cpu_profile(fclk_1to1_max_mts=fact("fclk_1to1_max_mts", 3600))])

    def test_fclk_na_without_profile_fact(self):
        r = result(run_checks(hw(dimms=dimms(3600), fclk_mhz=1800), ProfileSet([]), set()), "memory.fclk")
        self.assertEqual(r.status, Status.NA)

    def test_fclk_cant_verify_without_zensmu(self):
        r = result(run_checks(hw(dimms=dimms(3600)), self.PS, set()), "memory.fclk")
        self.assertEqual((r.status, r.measured, r.note), (Status.CANT_VERIFY, "needs ZenSMU", "Needs ZenSMU: use the Set up button at the top."))

    def test_fclk_one_to_one_passes(self):
        r = result(run_checks(hw(dimms=dimms(3600), fclk_mhz=1800), self.PS, set()), "memory.fclk")
        self.assertEqual(r.status, Status.PASS)

    def test_fclk_mismatch_warns(self):
        ps = ProfileSet(self.PS.by_kind["memory"] + self.PS.by_kind["cpu"] + [board_profile(fclk="BIOS → FCLK 1800")])
        r = result(run_checks(hw(dimms=dimms(3600), fclk_mhz=1600), ps, set()), "memory.fclk")
        self.assertEqual(r.status, Status.WARN)
        self.assertEqual(r.fix, "BIOS → FCLK 1800")
        self.assertEqual(r.expected, "1800 MHz")


class FclkFallbackTests(unittest.TestCase):
    """Owner decision 2026-12-18: until the 1:1 limit is confirmed, judge FCLK
    up to the CPU's official memory speed."""
    PS = ProfileSet([mem_profile(), cpu_profile(
        max_memory_mts=fact("max_memory_mts", 3200),
        fclk_1to1_max_mts=fact("fclk_1to1_max_mts", 3600, "observed", 0))])

    def test_fallback_judges_at_official_speed(self):
        r = result(run_checks(hw(dimms=dimms(3200), fclk_mhz=1600), self.PS, set()), "memory.fclk")
        self.assertEqual(r.status, Status.PASS)
        r = result(run_checks(hw(dimms=dimms(3200), fclk_mhz=1400), self.PS, set()), "memory.fclk")
        self.assertEqual(r.status, Status.WARN)

    def test_fallback_above_official_speed_is_info(self):
        r = result(run_checks(hw(dimms=dimms(3600), fclk_mhz=1800), self.PS, set()), "memory.fclk")
        self.assertEqual(r.status, Status.INFO)
        self.assertIn("Reported by the community (unconfirmed): ", r.note)
        self.assertIn("above the speed OnSpec can judge yet", r.why)
        self.assertNotIn("1:1 range", r.why)

    def test_fallback_needs_zensmu(self):
        r = result(run_checks(hw(dimms=dimms(3600)), self.PS, set()), "memory.fclk")
        self.assertEqual((r.status, r.note), (Status.CANT_VERIFY, "Needs ZenSMU: use the Set up button at the top."))


class CpuTests(unittest.TestCase):
    def test_cpu_desktop_all_pass(self):
        results = run_checks(hw(), ProfileSet([]), set())
        for cid in ("cpu.boost", "cpu.freq_driver", "cpu.cstates"):
            self.assertEqual(result(results, cid).status, Status.PASS, cid)

    def test_cpu_misconfigured_warns(self):
        cpu = Cpu(vendor="AuthenticAMD", flags=frozenset({"cppc"}), freq_driver="acpi-cpufreq",
                  boost=False, cstates=["POLL", "C1"])
        results = run_checks(hw(cpu=cpu), ProfileSet([board_profile(cpb="BIOS → CPB")]), set())
        for cid in ("cpu.boost", "cpu.freq_driver", "cpu.cstates"):
            self.assertEqual(result(results, cid).status, Status.WARN, cid)
        self.assertEqual(result(results, "cpu.boost").fix, "BIOS → CPB")

    def test_cpu_unknown_is_na(self):
        results = run_checks(hw(cpu=Cpu()), ProfileSet([]), set())
        for cid in ("cpu.boost", "cpu.freq_driver", "cpu.cstates"):
            self.assertEqual(result(results, cid).status, Status.NA, cid)

    def test_zen3_without_cppc_flag_expects_amd_pstate(self):
        # Zen 3 desktop exposes CPPC through ACPI, not a cpuinfo flag
        cpu = Cpu(vendor="AuthenticAMD", family=25, model=33, freq_driver="amd-pstate-epp", acpi_cppc=True)
        self.assertEqual(result(run_checks(hw(cpu=cpu), ProfileSet([]), set()), "cpu.freq_driver").status, Status.PASS)
        cpu = Cpu(vendor="AuthenticAMD", family=25, model=33, freq_driver="acpi-cpufreq", acpi_cppc=False)
        self.assertEqual(result(run_checks(hw(cpu=cpu), ProfileSet([]), set()), "cpu.freq_driver").status, Status.WARN)

    def test_old_amd_without_cppc_is_na(self):
        cpu = Cpu(vendor="AuthenticAMD", family=23, model=8, freq_driver="acpi-cpufreq")
        self.assertEqual(result(run_checks(hw(cpu=cpu), ProfileSet([]), set()), "cpu.freq_driver").status, Status.NA)

    def test_intel_driver(self):
        cpu = Cpu(vendor="GenuineIntel", freq_driver="intel_pstate")
        self.assertEqual(result(run_checks(hw(cpu=cpu), ProfileSet([]), set()), "cpu.freq_driver").status, Status.PASS)


class PlatformTests(unittest.TestCase):
    def test_platform_infos(self):
        results = run_checks(hw(), ProfileSet([]), set())
        self.assertEqual(result(results, "platform.uefi").status, Status.PASS)
        for cid in ("platform.secure_boot", "platform.virtualization", "platform.iommu", "platform.tpm"):
            self.assertEqual(result(results, cid).status, Status.INFO, cid)
        self.assertEqual(result(results, "memory.swap").measured, "8 GB swap")

    def test_platform_off_gets_board_fix(self):
        p = Platform(uefi=False, kvm=False, iommu=False)
        results = run_checks(hw(platform=p), ProfileSet([board_profile(svm="BIOS → SVM Mode")]), set())
        self.assertEqual(result(results, "platform.uefi").status, Status.WARN)
        self.assertEqual(result(results, "platform.virtualization").status, Status.INFO)
        self.assertEqual(result(results, "platform.virtualization").fix, "BIOS → SVM Mode")
        self.assertEqual(result(results, "memory.swap").measured, "couldn't be read")


class FrameworkTests(unittest.TestCase):
    def test_summarize_and_bar_counts(self):
        results = run_checks(hw(dimms=dimms(2133, part="X"), spds=[Spd("a", 2133, 3600, "X")]),
                             ProfileSet([]), set())
        counts = summarize(results)
        self.assertEqual(set(counts), {str(s) for s in Status})
        self.assertEqual(sum(counts.values()), len(results))
        self.assertEqual(bar_counts(results), (counts["warn"], counts["fail"]))
        self.assertGreaterEqual(counts["warn"], 1)

    def test_board_fix_default(self):
        self.assertEqual(board_fix(hw(), ProfileSet([]), "docp", "generic"), "generic")
        self.assertEqual(board_fix(hw(), ProfileSet([board_profile(docp=DOCP)]), "docp", "g"), DOCP)

    def test_ids_unique(self):
        results = run_checks(hw(dimms=dimms(3600)), ProfileSet([]), set())
        ids = [r.id for r in results]
        self.assertEqual(len(ids), len(set(ids)))


class IntelBoostFixTests(unittest.TestCase):
    def test_intel_boost_off_names_turbo_boost(self):
        from onspec.model import Cpu, Hardware
        from onspec.checks import run_checks
        from onspec.profiles import ProfileSet
        cpu = Cpu(vendor="GenuineIntel", family=6, model=154, name="i7-1280P", freq_driver="intel_pstate", boost=False)
        r = next(x for x in run_checks(Hardware(cpu=cpu), ProfileSet([]), set()) if x.id == "cpu.boost")
        self.assertIn("Turbo Boost", r.fix)
        self.assertIn("intel_pstate/no_turbo", r.fix)
        self.assertNotIn("Core Performance Boost", r.fix)


if __name__ == "__main__":
    unittest.main()
