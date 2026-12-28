# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Lookup keys, profile paths, compact records and shards: what lets the database grow."""
import os
import time
import unittest

from onspec import index
from onspec.model import Gpu, Nic
from onspec.profiles import Profile, ProfileSet, load_profiles
from tests import REPO


class KeyTests(unittest.TestCase):
    def test_every_id_a_profile_names_is_a_key(self):
        self.assertEqual(index.keys("gpu", {"pci": ["10DE:2204", "10de:2205"], "subsystem": ["1458:4041"]}),
                         ["gpu:pci:10de:2204", "gpu:pci:10de:2205"])
        self.assertEqual(index.keys("cpu", {"vendor": "AuthenticAMD", "family": 25, "models": [33, 80]}),
                         ["cpu:AuthenticAMD:25:33", "cpu:AuthenticAMD:25:80"])
        self.assertEqual(index.keys("board", {"vendor": "LENOVO", "name": "21HES9MD00"}),
                         ["board:lenovo:21hes9md00"])
        self.assertEqual(index.keys("device", {"usb": ["291a:8392"], "acpi": ["LATT2021"]}),
                         ["device:usb:291a:8392", "device:acpi:latt2021"])
        self.assertEqual(index.keys("network", {"thunderbolt": ["network:1"]}), ["network:thunderbolt:network:1"])
        self.assertEqual(index.keys("memory", {"part_number": [" CMW64GX4M2D3600C18 "]}),
                         ["memory:part_number:cmw64gx4m2d3600c18"])

    def test_a_whole_number_written_with_a_decimal_point_keys_the_same(self):
        # TOML reads `family = 25.0` as a float, and 25.0 == 25 matched before profiles were keyed.
        self.assertEqual(index.keys("cpu", {"vendor": "AuthenticAMD", "family": 25.0, "models": [33.0]}),
                         ["cpu:AuthenticAMD:25:33"])

    def test_a_match_that_is_not_shaped_right_has_no_keys(self):
        self.assertIsNone(index.keys("gpu", {"pci": "10de:2204"}))
        self.assertIsNone(index.keys("cpu", {"vendor": "x", "family": 6}))
        self.assertIsNone(index.keys("nonsense", {}))


class KeyBackTests(unittest.TestCase):
    def test_a_key_says_which_part_it_is(self):
        self.assertEqual(index.match_from_key("device:usb:27c6:6594"), ("device", {"usb": ["27c6:6594"]}))
        self.assertEqual(index.match_from_key("cpu:GenuineIntel:6:186"),
                         ("cpu", {"vendor": "GenuineIntel", "family": 6, "models": [186]}))
        self.assertEqual(index.match_from_key("board:lenovo:21hes9md00"),
                         ("board", {"vendor": "lenovo", "name": "21hes9md00"}))
        self.assertEqual(index.match_from_key("network:thunderbolt:network:1"),
                         ("network", {"thunderbolt": ["network:1"]}))

    def test_every_shipped_profiles_keys_come_back_as_the_same_key(self):
        for p in load_profiles(os.path.join(REPO, "profiles")):
            for key in index.keys(p.kind, p.match):
                kind, match = index.match_from_key(key)
                self.assertEqual((kind, index.keys(kind, match)), (p.kind, [key]))

    def test_what_is_not_a_key_is_nothing(self):
        for bad in ("", "gpu", "gpu:usb:1:2", "spaceship:usb:1:2", "cpu:x:six:1", "device:usb:", "board:lenovo"):
            self.assertIsNone(index.match_from_key(bad), bad)


class PathTests(unittest.TestCase):
    def test_a_profiles_path_is_its_first_id(self):
        cases = [
            ("gpu", {"pci": ["8086:a721"]}, "gpu/pci/8086/a721.toml"),
            ("gpu", {"pci": ["10de:2204"], "subsystem": ["1458:4041"]}, "gpu/pci/10de/2204_1458-4041.toml"),
            ("device", {"usb": ["27C6:6594"]}, "device/usb/27c6/6594.toml"),
            ("device", {"acpi": ["LATT2021"]}, "device/acpi/la/latt2021.toml"),
            ("device", {"fwupd": ["THUNDERBOLT\\VEN_8087&DEV_15EE"]},
             "device/fwupd/th/thunderbolt-ven-8087-dev-15ee.toml"),
            ("network", {"pci": ["8086:2723"]}, "network/pci/8086/2723.toml"),
            ("network", {"thunderbolt": ["network:1"]}, "network/thunderbolt/network/1.toml"),
            ("cpu", {"vendor": "AuthenticAMD", "family": 25, "models": [33]}, "cpu/authenticamd/25-33.toml"),
            ("board", {"vendor": "ASUSTeK COMPUTER INC.", "name": "ROG STRIX B550-I GAMING"},
             "board/asustek-computer-inc/rog-strix-b550-i-gaming.toml"),
            ("memory", {"part_number": ["M425R1GB4DB0-CWMOL"]}, "memory/m4/m425r1gb4db0-cwmol.toml"),
            ("display", {"edid": ["SAM:71ec"]}, "display/edid/sam/71ec.toml"),
            ("storage", {"model": ["Samsung SSD 990 PRO 4TB"]}, "storage/sa/samsung-ssd-990-pro-4tb.toml"),
        ]
        for kind, match, path in cases:
            self.assertEqual(index.profile_path(kind, match), path)

    def test_a_card_and_a_chip_whose_id_looks_like_one_get_different_paths(self):
        card = index.profile_path("network", {"pci": ["8086:51f0"], "subsystem": ["8086:0090"]})
        odd = index.profile_path("network", {"pci": ["8086:51f0-8086-0090"]})
        self.assertEqual(card, "network/pci/8086/51f0_8086-0090.toml")
        self.assertNotEqual(card, odd)

    def test_a_path_never_leaves_its_folder(self):
        path = index.profile_path("storage", {"model": ["../../etc/passwd"]})
        self.assertEqual(path, "storage/et/etc-passwd.toml")
        self.assertIsNone(index.profile_path("storage", {"model": ["///"]}))

    def test_every_shipped_profile_sits_at_its_path(self):
        root = os.path.join(REPO, "profiles")
        for p in load_profiles(root):
            self.assertEqual(os.path.relpath(p.path, root), index.profile_path(p.kind, p.match), p.name)


class PlacedTests(unittest.TestCase):
    GOOD = 'schema = 1\nkind = "device"\nname = "Thing"\n\n[match]\nusb = ["1234:5678"]\n'

    def write(self, rel):
        import tempfile
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.dirname(os.path.join(tmp.name, rel)))
        with open(os.path.join(tmp.name, rel), "w") as f:
            f.write(self.GOOD)
        return tmp.name

    def test_validate_names_where_a_misplaced_profile_belongs(self):
        from onspec.profiles import validate_profiles
        root = self.write("device/thing.toml")
        self.assertEqual(validate_profiles(root), [])
        self.assertEqual(validate_profiles(root, placed=True),
                         ["device/thing.toml: belongs at device/usb/1234/5678.toml (a profile's path is its id)"])
        self.assertEqual(validate_profiles(self.write("device/usb/1234/5678.toml"), placed=True), [])

    def test_the_command_checks_placement(self):
        import contextlib
        import io
        from onspec.cli import main
        out = io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            code = main(["profiles", "validate", "--placed", self.write("device/thing.toml")])
        self.assertEqual(code, 1)
        self.assertIn("belongs at device/usb/1234/5678.toml", out.getvalue())


class RecordTests(unittest.TestCase):
    def test_records_are_one_line_per_part_and_read_back(self):
        text = index.write_records({"device:usb:27c6:6594": "Goodix fingerprint reader",
                                    "gpu:pci:8086:a721": "Intel Raptor Lake-P graphics"})
        self.assertEqual(text, "device:usb:27c6:6594\tGoodix fingerprint reader\n"
                               "gpu:pci:8086:a721\tIntel Raptor Lake-P graphics\n")
        self.assertEqual(index.read_records(text)["gpu:pci:8086:a721"], "Intel Raptor Lake-P graphics")

    def test_a_name_cannot_break_out_of_its_line(self):
        with self.assertRaises(ValueError):
            index.write_records({"device:usb:1:2": "two\nlines"})
        with self.assertRaises(ValueError):
            index.write_records({"device:usb\t1:2": "name"})

    def test_bad_lines_are_skipped_when_reading(self):
        got = index.read_records("# comment\n\nno-tab-here\ndevice:usb:1:2\tA part\n\tnameless\n")
        self.assertEqual(got, {"device:usb:1:2": "A part"})

    def test_a_key_always_lands_in_the_same_one_of_4096_shards(self):
        self.assertEqual(index.shard("gpu:pci:8086:a721"), index.shard("gpu:pci:8086:a721"))
        self.assertRegex(index.shard("gpu:pci:8086:a721"), r"^[0-9a-f]{3}$")
        self.assertGreater(len({index.shard(f"device:usb:{i:04x}:0001") for i in range(4096)}), 2000)


def many(count):
    return [Profile(f"{i}.toml", "gpu", f"Card {i}", {"pci": [f"{i >> 16:04x}:{i & 0xffff:04x}"]})
            for i in range(count)]


class LookupTests(unittest.TestCase):
    def test_lookup_goes_by_key(self):
        chip = Profile("a.toml", "gpu", "Chip", {"pci": ["10de:2204"]})
        card = Profile("b.toml", "gpu", "Card", {"pci": ["10de:2204"], "subsystem": ["1458:4041"]})
        ps = ProfileSet(many(50) + [card, chip])
        gpu = Gpu(bus_id="0", vendor_id="10DE", device_id="2204", subsystem_id="1458:4041")
        self.assertIs(ps.for_gpu(gpu), chip)
        self.assertIs(ps.for_gpu_card(gpu), card)

    def test_the_first_of_two_profiles_for_one_part_still_wins(self):
        first = Profile("a.toml", "gpu", "First", {"pci": ["10de:2204"]})
        second = Profile("b.toml", "gpu", "Second", {"pci": ["10de:2204"]})
        gpu = Gpu(bus_id="0", vendor_id="10de", device_id="2204")
        self.assertIs(ProfileSet([first, second]).for_gpu(gpu), first)

    def test_a_profile_whose_match_is_not_shaped_right_is_still_found_as_before(self):
        odd = Profile("o.toml", "network", "Odd", {"pci": ("8086:2723",)})
        nic = Nic(name="wlan0", kind="wifi", bus="pci", vendor_id="8086", device_id="2723")
        self.assertIs(ProfileSet([odd]).for_nic(nic), odd)

    def test_100000_profiles_cost_a_lookup_no_more_than_100(self):
        ps = ProfileSet(many(100_000) + [Profile("x.toml", "gpu", "Last", {"pci": ["ffff:ffff"]})])
        gpu = Gpu(bus_id="0", vendor_id="ffff", device_id="ffff")
        start = time.perf_counter()
        for _ in range(2000):
            self.assertEqual(ps.for_gpu(gpu).name, "Last")
        self.assertLess(time.perf_counter() - start, 1.0)     # a scan of 100,000 would take minutes

    def test_100000_records_read_in_well_under_a_second(self):
        text = index.write_records({f"device:usb:{i >> 16:04x}:{i & 0xffff:04x}": f"Part {i}"
                                    for i in range(100_000)})
        start = time.perf_counter()
        self.assertEqual(len(index.read_records(text)), 100_000)
        self.assertLess(time.perf_counter() - start, 1.0)


if __name__ == "__main__":
    unittest.main()
