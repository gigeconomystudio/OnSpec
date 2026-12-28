# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A workstation processor: its own name in the title, every memory channel it has, and a factory
power limit its profile gives because the socket's isn't the desktop one."""
import unittest

from onspec.checks import run_checks
from onspec.inventory import inventory
from onspec.model import Cpu, CpuLimits, Dimm, Hardware, Platform, Status
from onspec.profiles import Fact, Profile, ProfileSet

URL = "https://www.amd.com/example"
WX = Cpu(vendor="AuthenticAMD", family=25, model=8, name="AMD Ryzen Threadripper PRO 5975WX 32-Cores",
         cores=32, threads=64)


def series(**facts):
    return Profile("c.toml", "cpu", "AMD Ryzen Threadripper PRO 5000 WX-Series (Zen 3, Chagall)",
                   {"vendor": "AuthenticAMD", "family": 25, "models": [8]},
                   facts={k: Fact(k, v, "claimed", URL) for k, v in facts.items()})


def check(hw, cid, *profiles):
    found = [r for r in run_checks(hw, ProfileSet(list(profiles)), set()) if r.id == cid]
    assert len(found) == 1, (cid, found)
    return found[0]


def sticks(letters, mts=2933):
    return [Dimm(locator=f"DIMM_{c}1", bank=f"P0 CHANNEL {c}", size_bytes=2**35, type="DDR4", configured_mts=mts)
            for c in letters]


class TitleTests(unittest.TestCase):
    def test_the_title_is_the_processors_own_name_not_its_series(self):
        cpu = next(p for p in inventory(Hardware(cpu=WX), ProfileSet([series()])) if p["kind"] == "cpu")
        self.assertEqual(cpu["title"], "AMD Ryzen Threadripper PRO 5975WX")     # "32 cores" is in its specs
        self.assertEqual(cpu["profile"], "AMD Ryzen Threadripper PRO 5000 WX-Series (Zen 3, Chagall)")


    def test_a_desktop_chips_core_count_is_left_to_the_specs_too(self):
        for raw, title in (("AMD Ryzen 9 5900X 12-Core Processor", "AMD Ryzen 9 5900X"),
                           ("AMD Ryzen 7 7800X3D 8-Core Processor", "AMD Ryzen 7 7800X3D"),
                           ("13th Gen Intel(R) Core(TM) i7-1360P", "13th Gen Intel(R) Core(TM) i7-1360P"),
                           ("Apple M1", "Apple M1")):
            hw = Hardware(cpu=Cpu(vendor="x", name=raw))
            self.assertEqual(next(p for p in inventory(hw, ProfileSet([])) if p["kind"] == "cpu")["title"], title)


class ChannelTests(unittest.TestCase):
    def slots(self, letters, *profiles):
        return check(Hardware(cpu=WX, dimms=sticks(letters), dimm_slots=8), "memory.slots", *profiles)

    def test_half_the_processors_channels_is_a_warning(self):
        r = self.slots("ABCD", series(memory_channels=8))
        self.assertEqual((r.status, r.measured, r.expected), (Status.WARN, "4 sticks, 4 channels", "8 channels"))
        self.assertEqual(r.brief, "4 of 8 channels")
        self.assertIn("8 memory channels", r.why)
        self.assertIn("4 more", r.fix)
        self.assertEqual(r.source, URL)

    def test_every_channel_filled_passes(self):
        r = self.slots("ABCDEFGH", series(memory_channels=8))
        self.assertEqual((r.status, r.measured, r.expected), (Status.PASS, "8 sticks, 8 channels", "8 channels"))

    def test_enough_sticks_in_too_few_channels_says_to_move_them(self):
        dimms = sticks("ABCD") + [Dimm(locator=f"DIMM_{c}2", bank=f"P0 CHANNEL {c}", size_bytes=2**35, type="DDR4")
                                  for c in "ABCD"]
        r = check(Hardware(cpu=WX, dimms=dimms, dimm_slots=16), "memory.slots", series(memory_channels=8))
        self.assertEqual((r.status, r.measured), (Status.WARN, "8 sticks, 4 channels"))
        self.assertIn("move", r.fix)

    def test_without_the_fact_the_rule_is_the_old_one(self):
        r = self.slots("ABCD", series())
        self.assertEqual((r.status, r.expected), (Status.PASS, "2 or more channels"))
        self.assertEqual(self.slots("ABCD").status, Status.PASS)

    def test_a_board_that_hides_its_channels_is_still_not_judged(self):
        dimms = [Dimm(locator=f"DIMM {i}", bank=f"BANK {i}", size_bytes=2**35, type="DDR4") for i in range(4)]
        r = check(Hardware(cpu=WX, dimms=dimms), "memory.slots", series(memory_channels=8))
        self.assertEqual(r.status, Status.INFO)


class BandwidthTests(unittest.TestCase):
    """Each channel moves 8 bytes a transfer: channels x MT/s x 8 is the most the memory can carry."""
    def slots(self, letters, *profiles, mts=2933):
        return check(Hardware(cpu=WX, dimms=sticks(letters, mts), dimm_slots=8), "memory.slots", *profiles)

    def test_half_the_channels_below_the_rated_speed_is_46_percent(self):
        r = self.slots("ABCD", series(memory_channels=8, max_memory_mts=3200))
        self.assertEqual(r.gauge, {"value": 93.9, "spec": 204.8, "limit": False})
        self.assertIn("46%", r.why)

    def test_the_row_leads_with_the_speed_the_memory_runs_at_against_the_rated_one(self):
        """The owner reads how fast the memory is, how fast it could be, and what closes the gap."""
        r = self.slots("ABCD", series(memory_channels=8, max_memory_mts=3200))
        self.assertEqual(r.title, "Memory bandwidth")
        self.assertEqual((r.status, r.brief), (Status.WARN, "46% of rated memory bandwidth"))
        self.assertEqual(r.measured, "93.9 GB/s (4 of 8 channels at 2933 MT/s)")
        self.assertEqual(r.expected, "204.8 GB/s (8 channels at 3200 MT/s)")
        self.assertIn("large amounts of data", r.why)
        self.assertIn("4 more", r.fix)
        self.assertIn("187.7 GB/s", r.fix)              # what filling the channels alone reaches
        self.assertIn("3200 MT/s", r.fix)               # and what the rest of the gap needs

    def test_every_channel_filled_with_slower_memory_names_the_speed_as_the_gap(self):
        r = self.slots("ABCDEFGH", series(memory_channels=8, max_memory_mts=3200))
        self.assertEqual((r.status, r.measured), (Status.PASS, "187.7 GB/s (8 of 8 channels at 2933 MT/s)"))
        self.assertIn("3200 MT/s", r.note)

    def test_full_speed_says_so(self):
        r = self.slots("ABCDEFGH", series(memory_channels=8, max_memory_mts=3200), mts=3200)
        self.assertEqual((r.status, r.measured, r.note), (Status.PASS, "204.8 GB/s (8 of 8 channels at 3200 MT/s)", None))

    def test_every_channel_at_the_rated_speed_is_all_of_it(self):
        r = self.slots("ABCDEFGH", series(memory_channels=8, max_memory_mts=3200), mts=3200)
        self.assertEqual((r.status, r.gauge), (Status.PASS, {"value": 204.8, "spec": 204.8, "limit": False}))

    def test_without_a_rating_the_row_still_says_what_the_memory_can_carry(self):
        r = self.slots("ABCD")
        self.assertEqual((r.status, r.gauge), (Status.PASS, None))
        self.assertIn("93.9 GB/s", r.note)

    def test_no_figure_when_the_speed_was_not_read(self):
        r = check(Hardware(cpu=WX, dimms=sticks("ABCD", None), dimm_slots=8), "memory.slots",
                  series(memory_channels=8, max_memory_mts=3200))
        self.assertEqual((r.status, r.gauge, r.note), (Status.WARN, None, None))
        self.assertIn("50%", r.why)


class PowerTests(unittest.TestCase):
    def limits(self, *profiles, **kw):
        hw = Hardware(cpu=WX, cpu_limits=CpuLimits(**kw), platform=Platform(chassis_type=3))
        return check(hw, "cpu.power_limits", *profiles)

    def test_the_profiles_limit_is_the_factory_one(self):
        r = self.limits(series(power_limit_w=280), power_w=280, tdp_w=24)     # this chip reports 24 W of itself
        self.assertEqual((r.status, r.measured, r.expected), (Status.PASS, "280 W", "280 W max"))
        self.assertEqual(r.gauge, {"value": 280, "spec": 280, "limit": True})
        self.assertEqual(r.source, URL)

    def test_more_than_the_profiles_limit_is_a_warning(self):
        r = self.limits(series(power_limit_w=280), power_w=1000, tdp_w=24)
        self.assertEqual((r.status, r.brief), (Status.WARN, "1000 W, not 280"))
        self.assertNotIn("24 W", r.why)
        self.assertIn("280 W", r.why)

    def test_less_than_the_profiles_limit_is_a_warning(self):
        self.assertEqual(self.limits(series(power_limit_w=280), power_w=200, tdp_w=24).status, Status.WARN)

    def test_without_the_fact_an_implausible_rating_is_not_judged(self):
        self.assertEqual(self.limits(series(), power_w=280, tdp_w=24).status, Status.INFO)


if __name__ == "__main__":
    unittest.main()
