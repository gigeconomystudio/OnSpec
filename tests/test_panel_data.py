# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What the Omarchy panel needs from the engine: row actions and the parts list."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from onspec.cli import main
from onspec.inventory import inventory
from onspec.model import Dimm, Gpu, Hardware
from onspec.profiles import ProfileSet
from tests import REPO

FIXTURE = os.path.join(REPO, "tests", "fixtures", "rog-strix-b550-i")
CHECKLIST = "display.checklist:SAM:71ec:black_level"


class PanelDataTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = mock.patch.dict(os.environ, {"XDG_STATE_HOME": tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_json(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(list(args)), 0)
        return json.loads(out.getvalue())

    def profiles_missing_one(self):
        """The shipped profiles without the keyboard's: every part in the snapshot has one now."""
        import shutil
        import tempfile
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp)
        shutil.copytree(os.path.join(REPO, "profiles"), os.path.join(tmp, "profiles"))
        os.remove(os.path.join(tmp, "profiles", "device", "usb", "320f", "5000.toml"))
        return os.path.join(tmp, "profiles")

    def test_report_counts_parts_without_a_profile(self):
        report = self.run_json("check", "--json", "--fixture", FIXTURE, "--profiles", self.profiles_missing_one())
        self.assertEqual(report["unknown_parts"], 1)

    def test_submit_previews_as_json(self):
        with mock.patch("onspec.cli.PROFILES_DIR", self.profiles_missing_one()):
            got = self.run_json("submit", "--json", "--fixture", FIXTURE)
        self.assertEqual(got["unknown"], 1)
        self.assertIn("parts", got["fields"])

    def test_automatic_sharing_can_be_turned_off(self):
        def switch(value):
            with redirect_stdout(io.StringIO()):
                self.assertEqual(main(["submit", "--auto-share", value]), 0)
        self.assertTrue(self.run_json("submit", "--json", "--fixture", FIXTURE)["auto"])
        switch("off")
        self.assertFalse(self.run_json("submit", "--json", "--fixture", FIXTURE)["auto"])
        self.assertEqual(self.run_json("submit", "--auto", "--fixture", FIXTURE)["reason"], "off")

    def test_a_saved_snapshot_never_files_an_issue(self):
        from unittest import mock
        import subprocess
        real_run = subprocess.run

        def no_gh(argv, *a, **k):    # gh never runs, so nothing can reach GitHub even if this test fails
            if argv[0] == "gh":
                raise AssertionError("ran gh")
            return real_run(argv, *a, **k)
        with mock.patch("onspec.submit._gh_signed_in", return_value=True), \
             mock.patch("subprocess.run", side_effect=no_gh):
            self.assertFalse(self.run_json("submit", "--auto", "--fixture", FIXTURE)["send"])

    def test_update_is_a_command(self):
        import subprocess
        out = subprocess.run([os.path.join(REPO, "bin", "onspec"), "update", "--help"], capture_output=True, text=True)
        self.assertEqual(out.returncode, 0)
        self.assertIn("--check", out.stdout)

    def test_submit_is_a_command(self):
        import subprocess
        out = subprocess.run([os.path.join(REPO, "bin", "onspec"), "--help"], capture_output=True, text=True).stdout
        self.assertIn("submit", out)

    def test_actions(self):
        report = self.run_json("check", "--json", "--fixture", FIXTURE)
        actions = {r["id"]: r["action"] for r in report["results"] if r["action"]}
        self.assertEqual(actions, {"memory.fclk": "setup", "cpu.power_limits": "setup", CHECKLIST: "confirm",
                                   "display.mode:HDMI-A-1": "keep"})

    def test_setup_is_offered_only_when_fclk_is_unreadable(self):
        from onspec.checks.memory import _fclk
        from onspec.model import Cpu
        from onspec.profiles import load_profiles
        profiles = ProfileSet(load_profiles(os.path.join(REPO, "profiles")))
        hw = Hardware(cpu=Cpu(vendor="AuthenticAMD", family=25, model=33), fclk_mhz=1800)
        r = _fclk(hw, profiles)
        self.assertEqual((str(r.status), r.action, r.measured), ("cant_verify", None, "1800 MHz"))

    def test_confirmed_item_can_be_undone(self):
        with redirect_stdout(io.StringIO()):
            main(["confirm", CHECKLIST])
        report = self.run_json("check", "--json", "--fixture", FIXTURE)
        row = next(r for r in report["results"] if r["id"] == CHECKLIST)
        self.assertEqual((row["status"], row["action"]), ("pass", "unconfirm"))

    def test_inventory(self):
        rows = self.run_json("check", "--json", "--fixture", FIXTURE)["inventory"]
        kinds = [r["kind"] for r in rows]
        self.assertEqual(sorted(set(kinds), key=kinds.index),
                         ["cpu", "board", "memory", "gpu", "storage", "display", "network", "sound"])
        by_kind = {r["kind"]: r for r in rows}
        self.assertIn("5900X", by_kind["cpu"]["name"])
        self.assertIn("BIOS 4304", by_kind["board"]["detail"])
        self.assertEqual(kinds.count("memory"), 1)
        self.assertTrue(by_kind["memory"]["name"].startswith("2 × 32 GB"), by_kind["memory"]["name"])
        for kind in ("cpu", "board", "memory", "gpu", "storage", "display"):
            self.assertTrue(by_kind[kind]["profile"], kind)

    def test_each_network_part_names_its_row(self):
        from onspec.model import Nic
        nics = [Nic(name="eth0", kind="ethernet", bus="pci"), Nic(name="wlan0", kind="wifi", bus="pci"),
                Nic(name="wwan0", kind="wwan", bus="pci")]
        rows = inventory(Hardware(nics=nics), ProfileSet([]))
        self.assertEqual([r["check"] for r in rows], ["network.wired:eth0", "network.wifi:wlan0", "network.wwan:wwan0"])

    def test_a_display_names_its_rows_and_uses_its_profiles_name(self):
        from onspec.model import Display
        from onspec.profiles import load_profiles
        from tests import REPO
        hw = Hardware(displays=[Display("eDP-1", make="California Institute of Technology", model="0x1411",
                                        edid_mfg="CSO", edid_product=0x1411)])
        got = inventory(hw, ProfileSet(load_profiles(os.path.join(REPO, "profiles"))))[0]
        self.assertEqual(got["checks"], ["display.mode:eDP-1", "display.vrr:eDP-1", "display.hdr:eDP-1"])
        self.assertEqual(got["name"], got["profile"])
        self.assertNotIn("California", got["detail"])

    def test_each_graphics_part_names_its_rows(self):
        from onspec.checks import run_checks
        from onspec.profiles import load_profiles
        from tests.test_portable_hardware import LAPTOP, egpu, enclosure, iris_xe
        hw = Hardware(platform=LAPTOP, gpus=[iris_xe(), egpu()], thunderbolt=[enclosure()])
        profiles = ProfileSet(load_profiles(os.path.join(REPO, "profiles")))
        rows = inventory(hw, profiles)
        ids = {r.id for r in run_checks(hw, profiles, set())}
        self.assertEqual([(r["kind"], r["name"]) for r in rows],
                         [("gpu", "NVIDIA GeForce RTX 3090"), ("thunderbolt", "Intel Module 2 PD 85W"),
                          ("gpu", "Intel Iris Xe Graphics")])      # as the page lists them
        card, box, iris = rows
        self.assertEqual(iris["checks"], ["gpu.driver:0000:00:02.0"])
        self.assertEqual(iris["profile"], "Intel Iris Xe Graphics")
        self.assertEqual(card["checks"], ["gpu.pcie_link:0000:22:00.0", "gpu.rebar:0000:22:00.0",
                                          "gpu.power_limit:0000:22:00.0", "gpu.driver:0000:22:00.0"])
        self.assertEqual((card["profile"], card["detail"]), ("NVIDIA GeForce RTX 3090", "driver 620.85.02"))
        self.assertEqual((box["checks"], box["detail"], box["profile"], box["rated"]),
                         (["gpu.thunderbolt:0-1"], "Thunderbolt 3, 40 Gb/s", None, "Thunderbolt 3"))
        for row in rows:
            self.assertTrue(set(row["checks"]) <= ids, row)
        # the enclosure is a part of the Graphics page with its own heading, after the card it carries
        self.assertEqual((box["page"], box["title"], box["specs"], box["rows"]),
                         ("gpu", "Intel Module 2 PD 85W", ["Thunderbolt 3", "40 Gb/s"], ["gpu.thunderbolt:0-1"]))
        self.assertNotIn("gpu.thunderbolt:0-1", card["rows"])

    def test_a_graphics_part_without_name_or_profile_is_named_by_its_driver(self):
        from onspec.model import PciLink
        rows = inventory(Hardware(gpus=[Gpu("0000:00:02.0", "8086", "a780", driver="i915", link=PciLink()),
                                        Gpu("0000:01:00.0", "10de", "2684", driver="nouveau",
                                            link=PciLink(cur_gen=4, cur_width=16))]), ProfileSet([]))
        self.assertEqual([r["name"] for r in rows], ["Graphics card (nouveau)", "Built-in graphics (i915)"])

    def test_built_in_graphics_without_a_profile_take_the_pci_databases_name(self):
        from onspec.model import PciLink
        g = Gpu("0000:00:02.0", "8086", "a721", driver="i915", link=PciLink(),
                chip_name="Intel Raptor Lake-P [UHD Graphics]")
        self.assertEqual(inventory(Hardware(gpus=[g]), ProfileSet([]))[0]["name"],
                         "Intel Raptor Lake-P [UHD Graphics]")

    def test_one_graphics_card_alone_has_unsuffixed_rows(self):
        from tests.test_checks_gpu_cooling import desktop_gpu
        row = inventory(Hardware(gpus=[desktop_gpu()]), ProfileSet([]))[0]
        self.assertEqual(row["checks"], ["gpu.pcie_link", "gpu.rebar", "gpu.power_limit", "gpu.driver"])

    def test_graphics_and_storage_say_what_they_are(self):
        inv = self.run_json("check", "--json", "--fixture", FIXTURE)["inventory"]
        gpu = next(p for p in inv if p["kind"] == "gpu")
        self.assertEqual((gpu["title"], gpu["page"]), ("Gigabyte AORUS GeForce RTX 3090 XTREME 24G", "gpu"))
        self.assertEqual(gpu["specs"], ["NVIDIA GeForce RTX 3090", "PCIe 4.0 ×16", "370 W"])   # saved before memory was read
        self.assertEqual(gpu["rows"][:4], ["gpu.pcie_link", "gpu.rebar", "gpu.power_limit", "gpu.driver"])
        self.assertEqual(gpu["rows"][-2:], ["firmware.vbios:0000:08:00.0", "firmware.gpu_boot:0000:08:00.0"])
        ssd = next(p for p in inv if p["kind"] == "storage")
        self.assertEqual((ssd["title"], ssd["page"], ssd["specs"]), ("Samsung 990 PRO 4TB", "storage", ["PCIe 4.0 ×4"]))
        self.assertEqual(set(ssd["rows"]), {"storage.link:nvme0", "storage.health:nvme0", "storage.trim",
                                            "firmware.storage:nvme0"})
        self.assertEqual(ssd["rows"][-1], "firmware.storage:nvme0")

    def test_what_the_parts_list_said_before_is_still_there(self):
        inv = self.run_json("check", "--json", "--fixture", FIXTURE)["inventory"]
        gpu = next(p for p in inv if p["kind"] == "gpu")
        self.assertEqual((gpu["name"], gpu["check"]), ("NVIDIA GeForce RTX 3090", "gpu.pcie_link"))
        self.assertEqual(gpu["checks"], ["gpu.pcie_link", "gpu.rebar", "gpu.power_limit", "gpu.driver"])
        self.assertEqual(next(p for p in inv if p["kind"] == "storage")["name"], "Samsung SSD 990 PRO 4TB")

    def drives(self, *drives):
        return [p for p in inventory(Hardware(drives=list(drives)), ProfileSet([])) if p["kind"] == "storage"]

    def test_each_of_two_drives_has_only_its_own_rows(self):
        from onspec.model import Drive
        a, b = self.drives(Drive("nvme0", "nvme", "Fast One"), Drive("nvme1", "nvme", "Fast Two"))
        self.assertEqual(a["rows"], ["storage.link:nvme0", "storage.health:nvme0", "firmware.storage:nvme0"])
        self.assertEqual(b["rows"], ["storage.link:nvme1", "storage.health:nvme1", "firmware.storage:nvme1"])

    def test_a_drive_alone_has_the_trimming_row(self):
        from onspec.model import Drive
        only, = self.drives(Drive("nvme0", "nvme", "Fast One"))
        self.assertIn("storage.trim", only["rows"])

    def test_a_drive_with_no_name_still_gets_a_heading(self):
        from onspec.model import Drive
        only, = self.drives(Drive("nvme0", "nvme"))
        self.assertEqual((only["title"], only["specs"], only["profile"]), ("Unrecognized drive", [], None))

    def test_a_drives_size_leads_its_specs_in_makers_units(self):
        from onspec.model import Drive, PciLink
        sized = [Drive("nvme0", "nvme", "A", size_bytes=4000787030016, link=PciLink(4, 4, 4, 4, 4, 4)),
                 Drive("sda", "sata", "B", size_bytes=512110190592),
                 Drive("sdb", "sata", "C", size_bytes=1920383410176),
                 Drive("sdc", "sata", "D", size_bytes=18000207937536, rotational=True)]
        self.assertEqual([p["specs"] for p in self.drives(*sized)],
                         [["4 TB", "PCIe 4.0 ×4"], ["512 GB"], ["1.92 TB"], ["18 TB", "Hard disk"]])

    def test_each_of_two_graphics_cards_has_its_own_firmware_rows(self):
        from tests.test_checks_gpu_cooling import desktop_gpu
        from dataclasses import replace
        one, two = desktop_gpu(), replace(desktop_gpu(), bus_id="0000:09:00.0")
        rows = [p["rows"] for p in inventory(Hardware(gpus=[one, two]), ProfileSet([])) if p["kind"] == "gpu"]
        self.assertEqual([[r for r in ids if r.startswith("firmware.")] for ids in rows],
                         [[f"firmware.vbios:{one.bus_id}", f"firmware.gpu_boot:{one.bus_id}"],
                          ["firmware.vbios:0000:09:00.0", "firmware.gpu_boot:0000:09:00.0"]])
        self.assertTrue(all(r.endswith(one.bus_id) for r in rows[0]), rows[0])

    def test_a_card_with_memory_says_how_much(self):
        from tests.test_checks_gpu_cooling import desktop_gpu
        from dataclasses import replace
        row = inventory(Hardware(gpus=[replace(desktop_gpu(), vram_mib=24576)]), ProfileSet([]))[0]
        self.assertIn("24 GB", row["specs"])
        self.assertEqual(row["title"], row["name"])            # no card profile: the chip's name is the title,
        self.assertNotIn(row["name"], row["specs"])            # and isn't said twice

    def test_nothing_in_a_heading_is_unknown(self):
        from onspec.model import Drive
        hw = Hardware(gpus=[Gpu("0000:01:00.0", "10de", "ffff")], drives=[Drive("nvme0", "nvme")])
        for part in inventory(hw, ProfileSet([])):
            text = " ".join([part["title"]] + part["specs"])
            self.assertNotRegex(text.lower(), r"unknown|\?|none", part)

    def part(self, fixture, kind):
        report = self.run_json("check", "--json", "--fixture", os.path.join(REPO, "tests", "fixtures", fixture))
        return next(p for p in report["inventory"] if p["kind"] == kind), {r["id"]: r for r in report["results"]}

    def test_the_processor_page_opens_with_the_processor(self):
        cpu, results = self.part("rog-strix-b550-i", "cpu")
        self.assertEqual((cpu["title"], cpu["page"], cpu["heading"]), ("AMD Ryzen 9 5900X", "cpu", "cpu.cores"))
        self.assertEqual(cpu["specs"], ["12 cores", "24 threads"])
        self.assertEqual(cpu["rows"], ["cpu.power_limits", "cpu.boost", "cpu.freq_driver", "cpu.cstates", "firmware.cpu"])
        self.assertEqual(cpu["verdict"], {"state": "check", "count": 1})         # its power limits need Set up
        self.assertTrue(results["cpu.cores"]["in_heading"])
        self.assertEqual(results["firmware.cpu"]["short"], "Microcode")

    def test_an_apple_chip_says_its_top_speed(self):
        cpu, _ = self.part("macbook-air-m1", "cpu")
        self.assertEqual((cpu["title"], cpu["specs"]), ("Apple M1", ["8 cores", "up to 3.20 GHz"]))
        self.assertEqual(cpu["verdict"]["state"], "right")

    def test_the_memory_page_opens_with_the_kit(self):
        kit, results = self.part("rog-strix-b550-i", "memory")
        self.assertEqual((kit["title"], kit["page"], kit["heading"]),
                         ("Corsair Vengeance RGB Pro 64GB (2 x 32GB) DDR4-3600 CL18", "memory", "memory.modules"))
        self.assertEqual(kit["specs"], ["2 × 32 GB", "DDR4", "3600 MT/s", "18-22-22-42", "1.35 V"])
        self.assertEqual(kit["rows"], ["memory.fclk", "memory.speed", "memory.slots", "memory.swap"])
        self.assertEqual(kit["verdict"], {"state": "check", "count": 1})
        self.assertTrue(results["memory.modules"]["in_heading"])
        self.assertEqual((results["memory.speed"]["short"], results["memory.slots"]["short"]),
                         ("Runs at its rated speed", "In the right slots"))

    def test_memory_built_in_to_the_chip_has_no_rating_to_compare(self):
        mem, _ = self.part("macbook-air-m1", "memory")
        self.assertEqual((mem["title"], mem["specs"]), ("16 GB unified memory", ["Hynix", "LPDDR4X"]))
        self.assertEqual(mem["verdict"]["state"], "unrated")
        self.assertNotRegex(" ".join([mem["title"]] + mem["specs"]).lower(), "unknown")

    def test_a_laptops_soldered_memory(self):
        mem, _ = self.part("x1c10dock", "memory")
        self.assertEqual(mem["specs"][:3], ["8 × 4 GB", "LPDDR5", "6400 MT/s"])
        self.assertEqual(mem["verdict"]["state"], "right")

    def test_two_kits_share_a_block_for_all_memory(self):
        from onspec.checks import run_checks
        from onspec.pages import finish
        hw = Hardware(dimms=[Dimm(locator="A1", size_bytes=2**34, part_number="ONE", type="DDR4", speed_mts=3200),
                             Dimm(locator="B1", size_bytes=2**33, part_number="TWO", type="DDR4", speed_mts=3200)])
        results = run_checks(hw, ProfileSet([]), set())
        entries = [e for e in finish(inventory(hw, ProfileSet([])), results) if e["kind"] == "memory"]
        self.assertEqual([(e.get("all", False), e["title"]) for e in entries],
                         [(False, "1 × 16 GB ONE"), (False, "1 × 8 GB TWO"), (True, "")])
        self.assertEqual([e["rows"] for e in entries[:2]], [[], []])
        self.assertTrue(set(entries[2]["rows"]) >= {"memory.speed", "memory.swap"} or entries[2]["rows"])
        self.assertNotIn("memory.modules", entries[2]["rows"])

    def test_serial_numbers_never_reach_a_heading(self):
        hw = Hardware(dimms=[Dimm(locator="A1", size_bytes=2**34, part_number="ONE", type="DDR4", speed_mts=3200,
                                  manufacturer="Maker", serial="SERIAL123")])
        for part in inventory(hw, ProfileSet([])):
            self.assertNotIn("SERIAL123", json.dumps(part))

    def parts(self, fixture, kind, *args):
        report = self.run_json("check", "--json", "--fixture", os.path.join(REPO, "tests", "fixtures", fixture), *args)
        return [p for p in report["inventory"] if p["kind"] == kind], {r["id"]: r for r in report["results"]}

    def test_the_display_page_opens_with_the_monitor(self):
        (g8,), results = self.parts("rog-strix-b550-i", "display")
        self.assertEqual((g8["title"], g8["page"]), ('Samsung Odyssey Neo G8 32" (G85NB, S32BG85x)', "display"))
        self.assertEqual(g8["specs"], ["3840×2160", "240 Hz"])              # its size is in its name already
        self.assertEqual(g8["rows"], ["display.checklist:SAM:71ec:black_level", "display.plugged_in", "display.mode:HDMI-A-1",
                                      "display.vrr:HDMI-A-1", "display.hdr:HDMI-A-1", "firmware.display:HDMI-A-1"])
        self.assertEqual(g8["verdict"], {"state": "check", "count": 1})    # its black level is the person's to confirm
        self.assertEqual([results[i]["short"] for i in g8["rows"]],
                         ["Black level", "Monitor plugged into the graphics card", "Mode", "Variable refresh (VRR)", "HDR",
                          "Firmware"])

    def test_a_monitor_kept_under_its_rated_refresh_is_below_until_kept(self):
        from onspec.checks import run_checks
        from onspec.pages import finish
        from onspec.profiles import load_profiles
        from tests.test_checks_storage_display_network import g8
        profiles = ProfileSet(load_profiles(os.path.join(REPO, "profiles")))
        hw = Hardware(displays=[g8()])
        said = []
        for confirmed in ({"display.checklist:SAM:71ec:black_level"},
                          {"display.checklist:SAM:71ec:black_level", "display.keep:SAM:71ec@120"}):
            entries = finish(inventory(hw, profiles), run_checks(hw, profiles, confirmed))
            said.append(next(e for e in entries if e["kind"] == "display")["verdict"])
        self.assertEqual(said, [{"state": "below", "count": 1}, {"state": "right", "count": 0}])

    def test_a_laptops_own_screen(self):
        (screen,), _ = self.parts("x1c10dock", "display")
        self.assertEqual(screen["title"], 'CSOT MNE007ZA1-4 14" 3840×2400 panel')
        (mac,), results = self.parts("macbook-air-m1", "display")
        self.assertIn("firmware.apple:display", mac["rows"])
        self.assertEqual(results["firmware.apple:display"]["short"], "Display controller firmware")

    def test_the_network_page_names_each_adapter(self):
        adapters, results = self.parts("rog-strix-b550-i", "network")
        self.assertEqual([(a["title"], a["specs"], a["rows"], a["verdict"]["state"]) for a in adapters], [
            ("Realtek RTL8153B USB gigabit adapter", ["Wired", "up to 1000 Mb/s"],
             ["network.wired:enp10s0f3u4u3", "firmware.nic:enp10s0f3u4u3"], "right"),
            ("Intel Ethernet Controller I225-V (2.5GbE)", ["Wired", "up to 2500 Mb/s"],
             ["network.unused_faster", "firmware.nic:enp7s0"], "unused"),
            ("Intel Wi-Fi 6 AX200", ["Wi-Fi", "up to 2402 Mb/s"], ["network.wifi:wlp6s0", "firmware.wifi"], None)])
        self.assertEqual([results[i]["short"] for i in ("network.wired:enp10s0f3u4u3", "network.unused_faster",
                                                        "network.wifi:wlp6s0", "firmware.wifi")],
                         ["Link", "Faster port, not in use", "Link", "Firmware"])

    def test_a_modem_has_its_block(self):
        adapters, _ = self.parts("x1c10dock", "network")
        modem = adapters[-1]
        self.assertEqual((modem["specs"][0], modem["rows"]), ("Mobile broadband", ["network.wwan:wwan0", "firmware.wwan:wwan0"]))
        self.assertIsNone(modem["verdict"]["state"])

    def test_the_battery_page_opens_with_the_battery(self):
        (bat,), results = self.parts("x1c10dock", "battery")
        self.assertEqual((bat["title"], bat["page"], bat["specs"]), ("Battery", "battery", ["57 Wh design"]))
        self.assertEqual(bat["rows"], ["battery.health:BAT0", "firmware.fwupd:battery"])
        self.assertEqual((bat["verdict"]["state"], bat["profile"], bat["rated"]), ("right", None, "its own design capacity"))
        self.assertEqual([results[i]["short"] for i in bat["rows"]], ["Health", "Firmware"])
        self.assertEqual(self.parts("rog-strix-b550-i", "battery")[0], [])

    def test_a_battery_that_names_itself(self):
        from onspec.model import Battery
        hw = Hardware(batteries=[Battery("BAT0", 90, 10, "LGC", "5B10W13973", 57.0), Battery("BAT1", 90, 10),
                                 Battery("macsmc-battery", 96, 20, None, "bq20z451", 50.0)])
        got = [(p["title"], p["specs"], p["rows"]) for p in inventory(hw, ProfileSet([])) if p["kind"] == "battery"]
        self.assertEqual(got, [("LGC 5B10W13973", ["57 Wh design"], ["battery.health:BAT0", "firmware.fwupd:battery"]),
                               ("Battery", [], ["battery.health:BAT1"]),
                               # a model with no maker beside it is its gauge chip's, not a name it is sold by
                               ("Battery", ["50 Wh design"], ["battery.health:macsmc-battery"])])

    def test_the_system_page_opens_with_the_computer(self):
        (board,), results = self.parts("x1c10dock", "board")
        self.assertEqual((board["title"], board["page"]), ("Lenovo ThinkPad X1 Carbon Gen 10, 21CCS8FQ00", "platform"))
        firmware = [i for i in board["rows"] if i.startswith("firmware.")]
        self.assertEqual(firmware, ["firmware.bios", "firmware.fwupd:embedded-controller",
                                    "firmware.fwupd:intel-management-engine", "firmware.fwupd:intel-usb4-retimer"])
        self.assertEqual(board["rows"][:2], ["platform.uefi", "platform.secure_boot"])
        self.assertEqual([results[i]["short"] for i in firmware],
                         ["BIOS", "Embedded Controller", "Intel Management Engine", "Intel USB4 retimer"])
        self.assertIsNone(board["verdict"]["state"])           # nothing here is about performance

    def test_a_macs_system_page(self):
        (mac,), results = self.parts("macbook-air-m1", "board")
        self.assertEqual(mac["title"], "MacBook Air (M1, 2020)")
        self.assertEqual([i for i in mac["rows"] if i.startswith("firmware.")],
                         ["firmware.bios", "firmware.apple:system", "firmware.apple:boot", "firmware.apple:m1n1"])
        self.assertEqual(results["firmware.bios"]["short"], "Firmware")
        self.assertEqual(results["firmware.apple:m1n1"]["short"], "m1n1 boot loader (first stage)")     # its own spelling

    def test_a_laptop_without_a_profile_is_titled_by_its_sold_name(self):
        from onspec.model import Board
        named = Hardware(board=Board("LENOVO", "21XX", family="ThinkPad Z1"))
        self.assertEqual(inventory(named, ProfileSet([]))[0]["title"], "ThinkPad Z1, 21XX")
        self.assertEqual(inventory(named, ProfileSet([]))[0]["name"], "21XX")
        plain = Hardware(board=Board("ASUS", "B550-I"))
        self.assertEqual(inventory(plain, ProfileSet([]))[0]["title"], "B550-I")

    def test_a_firmware_row_sits_under_one_part_only(self):
        for fixture in ("rog-strix-b550-i", "x1c10dock", "macbook-air-m1"):
            report = self.run_json("check", "--json", "--fixture", os.path.join(REPO, "tests", "fixtures", fixture))
            listed = [i for p in report["inventory"] for i in p.get("rows", []) if i.startswith("firmware.")]
            self.assertEqual(sorted(listed), sorted(set(listed)), fixture)

    def test_inventory_leaves_out_unnamed_parts(self):
        self.assertEqual(inventory(Hardware(), ProfileSet([])), [])
        rows = inventory(Hardware(gpus=[Gpu("0000:01:00.0")], dimms=[Dimm(locator="A1")]), ProfileSet([]))
        self.assertEqual(rows, [])
