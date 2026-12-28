# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Headings on hardware the saved computers don't have: what the branch's review found."""
import json
import os
import tempfile
import unittest
from dataclasses import replace

from onspec.checks import run_checks
from onspec.detect.cpu import detect_board
from onspec.inventory import inventory
from onspec.model import Battery, Display, Gpu, Hardware, Nic, Status
from onspec.pages import finish
from onspec.profiles import ProfileSet, load_profiles
from tests import REPO
from tests.helpers import make_probe
from tests.test_checks_storage_display_network import g8, g8_profile, run

PROFILES = ProfileSet(load_profiles(os.path.join(REPO, "profiles")))


def report(hw, profiles=PROFILES):
    results = run_checks(hw, profiles, set())
    return finish(inventory(hw, profiles), results), {r.id: r for r in results}


class BoardNameTests(unittest.TestCase):
    def family(self, family, version):
        d = "/sys/class/dmi/id"
        return detect_board(make_probe({f"{d}/board_vendor": "Micro-Star\n", f"{d}/board_name": "MAG B550 TOMAHAWK\n",
                                        f"{d}/product_family": family + "\n", f"{d}/product_version": version + "\n"})).family

    def test_a_revision_or_a_placeholder_is_never_the_computers_name(self):
        for family, version in (("To be filled by O.E.M.", "1.0"), ("Default string", "-CF"), ("Unknown", "Unknown"),
                                ("Type1Family", "SKU"), ("INVALID", "O.E.M."), ("", "Rev 1.xx"), ("Not Specified", "x.x")):
            self.assertIsNone(self.family(family, version), (family, version))

    def test_a_sold_name_still_is(self):
        self.assertEqual(self.family("ThinkPad X1 Carbon Gen 10", "ThinkPad X1 Carbon Gen 10"), "ThinkPad X1 Carbon Gen 10")
        self.assertEqual(self.family("Default string", "ThinkPad T14 Gen 3"), "ThinkPad T14 Gen 3")
        self.assertEqual(self.family("Latitude", "1.0"), "Latitude")


class MonitorTests(unittest.TestCase):
    def neo(self, connector="DP-1", **kw):
        return Display(connector=connector, make="Samsung Electric Company", model="Odyssey G85NB", edid_mfg="SAM",
                       edid_product=0x71EC, **{**dict(width=3840, height=2160, refresh_hz=240.0, best_refresh_hz=240.0), **kw})

    def test_two_of_one_model_share_their_checklist_in_the_all_block(self):
        parts, rows = report(Hardware(displays=[self.neo("DP-1"), self.neo("DP-2")]))
        checklist = [i for i in rows if i.startswith("display.checklist:")]
        self.assertTrue(checklist)
        first, second, everything = [p for p in parts if p["page"] == "display"]
        self.assertTrue(everything["all"])
        for part in (first, second):
            self.assertEqual(set(part["rows"]) & set(checklist), set())
            self.assertNotEqual(part["verdict"]["state"], "check")
        self.assertTrue(set(checklist) <= set(everything["rows"]))

    def test_a_monitor_with_no_name_gets_its_own_heading(self):
        nameless = Display(connector="HDMI-A-1", width=1920, height=1080, refresh_hz=60.0)
        parts, rows = report(Hardware(displays=[self.neo(), nameless]))
        named, other = [p for p in parts if p["page"] == "display" and not p.get("all")]
        self.assertEqual(other["title"], "Unrecognized monitor")
        self.assertIn("display.mode:HDMI-A-1", other["rows"])
        self.assertNotIn("display.mode:HDMI-A-1", named["rows"])

    def test_the_resolution_is_the_monitors_own_not_the_mode_it_is_in(self):
        parts, _ = report(Hardware(displays=[self.neo(width=2560, height=1440)]))
        self.assertIn("3840×2160", parts[0]["specs"])
        self.assertNotIn("2560×1440", parts[0]["specs"])
        unrated, _ = report(Hardware(displays=[self.neo(width=2560, height=1440)]), ProfileSet([]))
        self.assertFalse(any("×" in s for s in unrated[0]["specs"]))        # not known: left out

    def test_a_monitor_set_under_its_rating_runs_below_it_and_can_be_kept(self):
        slow = replace(g8(), refresh_hz=60.0, best_refresh_hz=240.0)
        mode = run([g8_profile()], displays=[slow])["display.mode:HDMI-A-1"]
        self.assertEqual((mode.status, mode.performance, mode.action), (Status.INFO, "below", "keep"))
        self.assertIn("set to 60 Hz", mode.note)
        kept = run([g8_profile()], displays=[slow], confirmed={mode.choice})["display.mode:HDMI-A-1"]
        self.assertEqual((kept.status, kept.performance), (Status.PASS, "met"))
        near = replace(g8(), refresh_hz=239.76, best_refresh_hz=239.76)
        self.assertEqual(run([g8_profile()], displays=[near])["display.mode:HDMI-A-1"].performance, "met")


class OtherPartTests(unittest.TestCase):
    def test_built_in_graphics_dont_list_the_memory_the_bios_lends_them(self):
        parts, _ = report(Hardware(gpus=[Gpu(bus_id="0000:06:00.0", vendor_id="1002", device_id="1638", vram_mib=512)]))
        self.assertFalse(any("GB" in s for p in parts if p["page"] == "gpu" for s in p["specs"]))

    def test_a_battery_that_names_itself_unknown_is_just_a_battery(self):
        for maker, model in (("unknown", "Unknown"), ("Unknown", None), ("LGC", "unknown")):
            parts, _ = report(Hardware(batteries=[Battery("BAT0", 90, 10, maker, model, 57.0)]))
            self.assertNotIn("nknown", parts[0]["title"], (maker, model))
        self.assertEqual(parts[0]["title"], "LGC")

    def test_two_wifi_adapters_share_their_firmware_row_in_the_all_block(self):
        nics = [Nic("wlan0", "wifi", "pci", "8086", "2723", "iwlwifi", "up", None),
                Nic("wlan1", "wifi", "usb", "0bda", "8812", "rtw88", "up", None)]
        parts, rows = report(Hardware(nics=nics))
        claimed = [i for p in parts for i in p["rows"]]
        self.assertEqual(sorted(claimed), sorted(set(claimed)))

    def test_a_slow_wired_link_says_the_other_end_may_be_the_limit(self):
        from onspec.profiles import Profile
        from tests.test_checks_storage_display_network import claimed
        profile = Profile("n.toml", "network", "I225-V", {"pci": ["8086:15f3"]}, facts={"max_mbps": claimed("max_mbps", 2500)})
        row = run([profile], nics=[Nic("eth0", "wired", "pci", "8086", "15f3", "igc", "up", 1000)])["network.wired:eth0"]
        self.assertEqual(row.performance, "below")
        self.assertIn("router or switch", row.note)
        self.assertIn("Keep", row.note)


class ShareNameTests(unittest.TestCase):
    """A share names a laptop the way it is sold, beside its maker's model number."""
    def share(self, family):
        from onspec.model import Board
        from onspec.submit import build_submission
        hw = Hardware(board=Board(vendor="LENOVO", name="21AH00CCUS", family=family))
        return build_submission(hw, ProfileSet([]), [], "1.0.0")

    def test_the_sold_name_goes_with_the_model_number(self):
        sub = self.share("ThinkPad T14 Gen 3")
        self.assertIn("- board: ThinkPad T14 Gen 3, 21AH00CCUS: no profile yet", sub.fields["parts"])
        self.assertIn('name = "ThinkPad T14 Gen 3, 21AH00CCUS"', sub.fields["profiles"])     # the draft profile's name
        self.assertIn('name = "21AH00CCUS"', sub.fields["profiles"])                          # what it matches by: unchanged
        self.assertIn("ThinkPad T14 Gen 3, 21AH00CCUS", sub.title)

    def test_without_one_the_share_is_as_before(self):
        sub = self.share(None)
        self.assertIn("- board: 21AH00CCUS: no profile yet", sub.fields["parts"])
        self.assertEqual(sub.ids, self.share("ThinkPad T14 Gen 3").ids)        # the same part either way


class CardMakerTests(unittest.TestCase):
    """A card without a profile of its own is still named for who made the card, not only the chip.
    Who that is comes from the makers' list in OnSpec-models, which the database carries: no list in code."""
    LISTED = {"38/3842": ("EVGA", ["3842"]), "10/1043": ("ASUS", ["1043"]), "1d/1da2": ("Sapphire", ["1da2", "174b"])}

    @classmethod
    def setUpClass(cls):
        cls.listed = tempfile.mkdtemp(prefix="onspec-makers-")
        for path, (name, ids) in cls.LISTED.items():
            os.makedirs(os.path.dirname(os.path.join(cls.listed, "gpu", "maker", path)), exist_ok=True)
            with open(os.path.join(cls.listed, "gpu", "maker", path + ".toml"), "w") as f:
                f.write(f'schema = 1\nkind = "gpu"\nname = "{name}"\n[match]\nmaker = {json.dumps(ids)}\n')
        cls.MAKERS = ProfileSet(load_profiles(os.path.join(REPO, "profiles")) + load_profiles(cls.listed))

    def title(self, profiles=None, **over):
        fields = dict(bus_id="0000:01:00.0", vendor_id="10de", device_id="2206", name="NVIDIA GeForce RTX 3080",
                      vram_mib=10240, subsystem_id="3842:3897")
        fields.update(over)
        parts, _ = report(Hardware(gpus=[Gpu(**fields)]), profiles or self.MAKERS)
        return [p["title"] for p in parts if p["page"] == "gpu"][0]

    def test_the_cards_maker_leads_the_chips_model(self):
        self.assertEqual(self.title(), "EVGA GeForce RTX 3080")
        self.assertEqual(self.title(subsystem_id="1043:87b0"), "ASUS GeForce RTX 3080")
        self.assertEqual(self.title(vendor_id="1002", device_id="73bf", name=None, subsystem_id="1DA2:e438",
                                    chip_name="AMD Navi 21 [Radeon RX 6800/6800 XT / 6900 XT]", vram_mib=16384),
                         "Sapphire Radeon RX 6800/6800 XT / 6900 XT")
        self.assertEqual(self.title(subsystem_id="174b:e438"), "Sapphire GeForce RTX 3080")    # its second id

    def test_the_chip_makers_own_card_and_an_unknown_maker_keep_the_chips_name(self):
        self.assertEqual(self.title(subsystem_id="10de:1467"), "NVIDIA GeForce RTX 3080")
        self.assertEqual(self.title(subsystem_id="17aa:3a5c"), "NVIDIA GeForce RTX 3080")     # a laptop's maker made no card
        self.assertEqual(self.title(subsystem_id=None), "NVIDIA GeForce RTX 3080")

    def test_without_the_list_the_chips_name_stands(self):
        self.assertEqual(self.title(profiles=PROFILES), "NVIDIA GeForce RTX 3080")

    def test_a_card_with_a_profile_keeps_its_profiles_name(self):
        self.assertEqual(self.title(device_id="2204", name="NVIDIA GeForce RTX 3090", subsystem_id="1458:4041"),
                         "Gigabyte AORUS GeForce RTX 3090 XTREME 24G")

    def test_a_maker_is_a_profile_like_any_other(self):
        from onspec import index
        from onspec.profiles import validate_profiles
        match = {"maker": ["1da2", "174b"]}
        keys = index.keys("gpu", match)
        self.assertEqual(keys, ["gpu:maker:1da2", "gpu:maker:174b"])
        for key in keys:
            kind, back = index.match_from_key(key)
            self.assertEqual((kind, index.keys(kind, back)), ("gpu", [key]))
        self.assertEqual(index.profile_path("gpu", match), "gpu/maker/1d/1da2.toml")
        self.assertEqual(validate_profiles(self.listed, placed=True), [])
        ps = self.MAKERS
        card = Gpu(bus_id="x", vendor_id="10de", device_id="2206", subsystem_id="3842:3897")
        self.assertEqual(ps.for_card_maker(card).name, "EVGA")
        self.assertIn("gpu:maker:3842", ps.asked)                    # so the database is asked for it
        self.assertIsNone(ps.for_gpu(card))                          # a maker is never taken for a chip's profile
        self.assertIsNone(ps.for_gpu_card(card))


if __name__ == "__main__":
    unittest.main()
