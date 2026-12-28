# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The profiles that ship in the repository must all be valid and sourced."""
import os
import unittest

from onspec.profiles import load_profiles, validate_profiles
from tests import REPO

PROFILES = os.path.join(REPO, "profiles")


class ShippedProfileTests(unittest.TestCase):
    def test_shipped_profiles_valid(self):
        self.assertEqual(validate_profiles(PROFILES), [])
        files = sum(name.endswith(".toml") for _, _, names in os.walk(PROFILES) for name in names)
        self.assertEqual(len(load_profiles(PROFILES)), files)     # none skipped as broken

    def test_every_fact_has_a_source(self):
        for p in load_profiles(PROFILES):
            facts = list(p.facts.values()) + [f for b in p.bios for f in b["facts"].values()]
            for f in facts:
                self.assertTrue(f.source, f"{p.path}: {f.key}")
                self.assertGreaterEqual(f.confirmations, 0, f"{p.path}: {f.key}")
                if f.status == "observed" and f.confirmations >= 3:
                    self.fail(f"{p.path}: {f.key} ships already usable; it must start unconfirmed")


if __name__ == "__main__":
    unittest.main()


class BuiltInGraphicsProfileTests(unittest.TestCase):
    def test_built_in_graphics_profiles_match_the_chip_in_any_makers_laptop(self):
        from onspec.model import Gpu
        from onspec.profiles import ProfileSet, load_profiles
        profiles = ProfileSet(load_profiles(os.path.join(REPO, "profiles")))
        dell = Gpu(bus_id="0000:00:02.0", vendor_id="8086", device_id="46a6", subsystem_id="1028:0b19")
        self.assertEqual(profiles.for_gpu(dell).name, "Intel Iris Xe Graphics")
