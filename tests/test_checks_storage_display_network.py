# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import unittest
from dataclasses import replace

from onspec.checks import run_checks
from onspec.checks.network import SLOW_FIX
from onspec.model import Display, Drive, Hardware, Nic, PciLink, Status
from onspec.profiles import Fact, Profile, ProfileSet

URL = "https://example.com"
SMART = {"percent_used": 0, "media_errors": 0, "avail_spare": 100, "spare_thresh": 10,
         "critical_warning": 0, "wctemp": 355}
RATED_FIX = "Use a DisplayPort cable for 240 Hz; HDMI on this monitor tops out lower."


def claimed(key, value):
    return Fact(key, value, "claimed", URL, 1)


def drive(**over):
    d = Drive(name="nvme0", kind="nvme", model="Samsung SSD 990 PRO 4TB", firmware="8B2QJXD7",
              link=PciLink(4, 4, 4, 4, 4, 4), smart=dict(SMART), warn_temp_c=81.85, trim=True)
    for k, v in over.items():
        setattr(d, k, v)
    return d


def storage_profile(**facts):
    return Profile("s.toml", "storage", "990 PRO", {"model": ["Samsung SSD 990 PRO 4TB"]},
                   facts={k: claimed(k, v) for k, v in facts.items()})


def g8():
    return Display(connector="HDMI-A-1", make="Samsung Electric Company", model="Odyssey G8",
                   edid_mfg="SAM", edid_product=0x71EC, edid_name="Odyssey G8", edid_vmax_hz=120,
                   width=3840, height=2160, refresh_hz=120.0, best_refresh_hz=120.0,
                   vrr_on=False, vrr_capable=True, hdr_capable=True)


def g8_profile():
    return Profile("d.toml", "display", "Odyssey G8", {"edid": ["SAM:71ec"]},
                   facts={"max_refresh_hz": claimed("max_refresh_hz", 240)},
                   fixes={"rated_modes": RATED_FIX},
                   checklist=[{"id": "black_level", "text": "Set Black Level to Normal.", "source": URL}])


def nics():
    return [Nic("enp10s0f3u4u3", "wired", "usb", "0bda", "8153", "r8152", "up", 1000),
            Nic("enp7s0", "wired", "pci", "8086", "15f3", "igc", "down", None),
            Nic("wlp6s0", "wifi", "pci", "8086", "2723", "iwlwifi", "up", None,
                {"freq_mhz": 5200.0, "rx_mbps": 1441.3, "tx_mbps": 2161.3})]


def i225_profile(issue=None):
    facts = {"max_mbps": claimed("max_mbps", 2500)}
    if issue:
        facts["known_issues"] = claimed("known_issues", issue)
    return Profile("n.toml", "network", "Intel I225-V", {"pci": ["8086:15f3"]}, facts=facts)


def run(profiles=(), confirmed=frozenset(), **hw):
    return {r.id: r for r in run_checks(Hardware(**hw), ProfileSet(list(profiles)), set(confirmed))}


class StorageTests(unittest.TestCase):
    def test_storage_desktop(self):
        r = run([storage_profile(latest_firmware="8B2QJXD7")], drives=[drive()])
        self.assertEqual((r["storage.link:nvme0"].status, r["storage.link:nvme0"].measured), (Status.PASS, "PCIe 4.0 ×4"))
        self.assertEqual((r["storage.health:nvme0"].status, r["storage.health:nvme0"].measured),
                         (Status.PASS, "0% worn, 0 media errors, 100% spare"))
        self.assertEqual(r["storage.trim"].status, Status.PASS)

    def test_media_errors_fail(self):
        self.assertEqual(run(drives=[drive(smart=dict(SMART, media_errors=3))])["storage.health:nvme0"].status, Status.FAIL)
        self.assertEqual(run(drives=[drive(smart=dict(SMART, critical_warning=1))])["storage.health:nvme0"].status, Status.FAIL)
        self.assertEqual(run(drives=[drive(smart=dict(SMART, avail_spare=5))])["storage.health:nvme0"].status, Status.FAIL)

    def test_wear_80_warns(self):
        self.assertEqual(run(drives=[drive(smart=dict(SMART, percent_used=80))])["storage.health:nvme0"].status, Status.WARN)

    def test_no_smart_cant_verify(self):
        self.assertEqual(run(drives=[drive(smart=None)])["storage.health:nvme0"].status, Status.CANT_VERIFY)
        self.assertEqual(run(drives=[drive(smart=dict(SMART, media_errors=None))])["storage.health:nvme0"].status,
                         Status.CANT_VERIFY)

    def test_nvme_at_gen3_warns(self):
        r = run(drives=[drive(link=PciLink(3, 4, 4, 4, 4, 4))])["storage.link:nvme0"]
        self.assertEqual(r.status, Status.WARN)
        self.assertEqual(r.fix, "Move the drive to an M.2 slot wired to the CPU, or check the slot's mode in the BIOS.")

    def test_trim_off_info(self):
        off = run(drives=[drive(trim=False)])["storage.trim"]
        self.assertEqual((off.status, off.measured, off.brief, off.action), (Status.WARN, "off", "Trimming off", "setup"))
        weekly, live = (run(drives=[drive(trim=True, trim_how=how)])["storage.trim"] for how in ("weekly", "continuous"))
        self.assertEqual((weekly.status, weekly.measured), (Status.PASS, "on, weekly"))
        self.assertEqual((live.status, live.measured), (Status.PASS, "on, continuous"))
        for row in (off, weekly, live):
            self.assertIn("may keep writing fast", row.why)
        self.assertEqual(run()["storage.trim"].status, Status.NA)
        self.assertEqual(run(drives=[drive(trim=False, rotational=True)])["storage.trim"].status, Status.NA)


class DisplayTests(unittest.TestCase):
    def test_display_desktop_infos(self):
        r = run([g8_profile()], displays=[g8()])
        mode = r["display.mode:HDMI-A-1"]
        self.assertEqual((mode.status, mode.measured), (Status.INFO, "3840×2160 at 120 Hz"))
        self.assertIn("rated for 240 Hz", mode.note)
        self.assertIn("up to 120 Hz", mode.note)
        self.assertEqual(mode.fix, RATED_FIX)
        self.assertEqual(mode.expected, "up to 240 Hz")
        self.assertEqual((r["display.vrr:HDMI-A-1"].status, r["display.vrr:HDMI-A-1"].measured),
                         (Status.INFO, "available but off"))
        self.assertEqual(r["display.hdr:HDMI-A-1"].measured, "available")
        for rid, res in r.items():
            if rid.startswith("display."):
                self.assertNotIn(res.status, (Status.WARN, Status.FAIL), rid)

    def test_checklist_needs_confirmation_then_passes(self):
        cid = "display.checklist:SAM:71ec:black_level"
        r = run([g8_profile()], displays=[g8()])[cid]
        self.assertEqual((r.status, r.measured, r.why, r.fix),
                         (Status.CANT_VERIFY, "needs your confirmation", "Set Black Level to Normal.",
                          f"onspec confirm {cid}"))
        self.assertEqual(run([g8_profile()], confirmed={cid}, displays=[g8()])[cid].status, Status.PASS)

    def test_two_of_the_same_monitor_share_one_checklist_row(self):
        results = run_checks(Hardware(displays=[g8(), replace(g8(), connector="DP-1")]),
                             ProfileSet([g8_profile()]), set())
        ids = [r.id for r in results]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(sum(i.startswith("display.checklist") for i in ids), 1)

    def test_a_refresh_below_the_rating_offers_to_keep_it(self):
        mode = run([g8_profile()], displays=[g8()])["display.mode:HDMI-A-1"]
        self.assertEqual((mode.action, mode.choice), ("keep", "display.keep:SAM:71ec@120"))

    def test_a_kept_refresh_is_your_choice(self):
        mode = run([g8_profile()], displays=[g8()], confirmed={"display.keep:SAM:71ec@120"})["display.mode:HDMI-A-1"]
        self.assertEqual((mode.status, mode.action, mode.choice), (Status.PASS, "unkeep", "display.keep:SAM:71ec@120"))
        self.assertEqual(mode.why, "You keep it at 120 Hz on purpose.")
        self.assertIsNone(mode.fix)
        self.assertIsNone(mode.note)

    def test_a_different_refresh_than_the_one_kept_shows_again(self):
        sixty = g8()
        sixty.refresh_hz = 60.0
        mode = run([g8_profile()], displays=[sixty], confirmed={"display.keep:SAM:71ec@120"})["display.mode:HDMI-A-1"]
        self.assertEqual((mode.status, mode.action, mode.choice), (Status.INFO, "keep", "display.keep:SAM:71ec@60"))
        self.assertEqual(mode.fix, RATED_FIX)

    def test_a_monitor_at_its_rating_has_nothing_to_keep(self):
        mode = run(displays=[g8()])["display.mode:HDMI-A-1"]
        self.assertIsNone(mode.action)

    def test_a_monitor_below_its_rated_refresh_runs_below_its_rating(self):
        mode = run([g8_profile()], displays=[g8()])["display.mode:HDMI-A-1"]
        self.assertEqual((mode.status, mode.performance), (Status.INFO, "below"))

    def test_a_kept_refresh_counts_as_met(self):
        mode = run([g8_profile()], displays=[g8()], confirmed={"display.keep:SAM:71ec@120"})["display.mode:HDMI-A-1"]
        self.assertEqual((mode.status, mode.performance), (Status.PASS, "met"))

    def test_a_monitor_at_its_rated_refresh_meets_it(self):
        full = replace(g8(), refresh_hz=240.0, best_refresh_hz=240.0)
        mode = run([g8_profile()], displays=[full])["display.mode:HDMI-A-1"]
        self.assertEqual((mode.status, mode.performance), (Status.INFO, "met"))

    def test_a_monitor_with_no_rating_is_not_judged(self):
        self.assertIsNone(run(displays=[g8()])["display.mode:HDMI-A-1"].performance)

    def test_display_without_profile(self):
        r = run(displays=[g8()])
        self.assertIsNone(r["display.mode:HDMI-A-1"].note)
        self.assertIsNone(r["display.mode:HDMI-A-1"].expected)
        self.assertFalse(any(k.startswith("display.checklist") for k in r))


class NetworkTests(unittest.TestCase):
    def wifi(self, rx, tx):
        n = nics()
        n[2] = replace(n[2], wifi={"freq_mhz": 5200.0, "rx_mbps": rx, "tx_mbps": tx})
        return run([i225_profile()], nics=n)["network.wifi:wlp6s0"].measured

    def test_a_receive_rate_from_a_housekeeping_packet_is_left_out(self):
        # iw reports the rate of the last packet received; a beacon at 6 Mb/s says nothing of the link
        self.assertEqual(self.wifi(6.0, 1089.0), "5 GHz, send 1089 Mb/s")
        self.assertEqual(self.wifi(54.0, 866.7), "5 GHz, send 867 Mb/s")

    def test_a_slow_link_still_shows_both_rates(self):
        self.assertEqual(self.wifi(6.0, 12.0), "5 GHz, receive 6 / send 12 Mb/s")

    def test_network_desktop(self):
        r = run([i225_profile()], nics=nics())
        self.assertEqual(r["network.unused_faster"].status, Status.INFO)
        self.assertIn("2500", r["network.unused_faster"].expected)
        self.assertEqual((r["network.wired:enp10s0f3u4u3"].status, r["network.wired:enp10s0f3u4u3"].measured),
                         (Status.INFO, "1000 Mb/s"))
        self.assertTrue(r["network.wifi:wlp6s0"].measured.startswith("5 GHz"))
        self.assertEqual(r["network.wifi:wlp6s0"].measured, "5 GHz, receive 1441 / send 2161 Mb/s")
        for rid, res in r.items():
            if rid.startswith("network."):
                self.assertNotIn(res.status, (Status.WARN, Status.FAIL), rid)

    def test_rated_speeds_fill_the_spec_column(self):
        ax200 = Profile("w.toml", "network", "Intel AX200", {"pci": ["8086:2723"]},
                        facts={"max_mbps": claimed("max_mbps", 2402)})
        r = run([i225_profile(), ax200], nics=nics())
        unused = r["network.unused_faster"]
        self.assertEqual(unused.title, "Faster network port unused: Intel I225-V (enp7s0)")
        self.assertEqual((unused.expected, unused.measured), ("up to 2500 Mb/s", "not connected"))
        self.assertEqual(r["network.wifi:wlp6s0"].expected, "up to 2402 Mb/s")
        self.assertIsNone(r["network.wifi:wlp6s0"].note)
        self.assertIsNone(r["network.wired:enp10s0f3u4u3"].expected)

    def test_known_issue_included(self):
        r = run([i225_profile("Early I225-V revisions drop the link at 2.5 Gb/s.")], nics=nics())
        self.assertIn("drop the link", r["network.unused_faster"].note)

    def gigabit(self, speed, state="up", confirmed=()):
        profile = Profile("r.toml", "network", "Realtek RTL8153", {"usb": ["0bda:8153"]},
                          facts={"max_mbps": claimed("max_mbps", 1000)})
        nic = Nic("eth0", "wired", "usb", "0bda", "8153", "r8152", state, speed)
        return run([profile], nics=[nic], confirmed=confirmed)["network.wired:eth0"]

    def test_a_wired_adapter_at_its_rated_speed_meets_it(self):
        row = self.gigabit(1000)
        self.assertEqual((row.status, row.performance, row.action), (Status.INFO, "met", None))

    def test_a_wired_adapter_linked_slower_than_rated_is_below_and_can_be_kept(self):
        row = self.gigabit(100)
        self.assertEqual((row.status, row.performance), (Status.INFO, "below"))
        self.assertEqual((row.action, row.choice), ("keep", "network.keep:0bda:8153@100"))
        self.assertIn("1000", row.note)
        self.assertIn("100 Mb/s", row.note)
        self.assertEqual(row.fix, SLOW_FIX)

    def test_a_kept_slower_link_counts_as_met(self):
        row = self.gigabit(100, confirmed={"network.keep:0bda:8153@100"})
        self.assertEqual((row.status, row.performance, row.action), (Status.PASS, "met", "unkeep"))
        self.assertEqual(row.choice, "network.keep:0bda:8153@100")
        self.assertIsNone(row.fix)

    def test_an_unplugged_wired_adapter_is_unused(self):
        nic = Nic("eth0", "wired", "usb", "0bda", "8153", "r8152", "down", None)
        self.assertEqual(run(nics=[nic])["network.wired:eth0"].performance, "unused")

    def test_a_faster_port_left_unused_is_not_in_use(self):
        r = run([i225_profile()], nics=nics())
        self.assertEqual((r["network.unused_faster"].status, r["network.unused_faster"].performance), (Status.INFO, "unused"))
        self.assertIsNone(run(nics=nics())["network.unused_faster"].performance)      # no such port: nothing to say

    def test_a_wired_adapter_without_a_rating_is_not_judged(self):
        self.assertIsNone(run(nics=nics())["network.wired:enp10s0f3u4u3"].performance)

    def test_wifi_is_not_judged(self):
        self.assertIsNone(run([i225_profile()], nics=nics())["network.wifi:wlp6s0"].performance)

    def test_no_faster_unused(self):
        r = run(nics=nics())
        self.assertEqual(r["network.unused_faster"].status, Status.NA)


class EveryAdapterTests(unittest.TestCase):
    """The Network page lists every adapter: what it is under Check, its link under Measured."""
    def laptop(self):
        return [Nic("enp0s13f0u1u4u5", "wired", "usb", "0bda", "8153", "r8152", "down", None),
                Nic("wlp0s20f3", "wifi", "pci", "8086", "51f0", "iwlwifi", "up", None,
                    {"freq_mhz": 5200.0, "rx_mbps": 2402.0, "tx_mbps": 2402.0}),
                Nic("wwan0", "wwan", "pci", "14c3", "4d75", "mtk_t7xx", "down", None)]

    def test_an_unplugged_wired_adapter_and_the_modem_have_rows(self):
        r = run(nics=self.laptop())
        wired, modem = r["network.wired:enp0s13f0u1u4u5"], r["network.wwan:wwan0"]
        self.assertEqual((wired.title, wired.status, wired.measured), ("Wired network (enp0s13f0u1u4u5)", Status.INFO, "not connected"))
        self.assertEqual((modem.title, modem.status, modem.measured), ("Mobile broadband (wwan0)", Status.INFO, "not connected"))
        self.assertIsNone(wired.brief)       # the tile keeps the Wi-Fi link

    def test_a_connected_modem_says_so(self):
        nics = [Nic("wwan0", "wwan", "pci", "14c3", "4d75", "mtk_t7xx", "up", None)]
        self.assertEqual(run(nics=nics)["network.wwan:wwan0"].measured, "connected")

    def test_rows_go_wired_then_wifi_then_modem(self):
        ids = [k for k in run(nics=self.laptop()) if k.startswith("network.") and k != "network.unused_faster"]
        self.assertEqual(ids, ["network.wired:enp0s13f0u1u4u5", "network.wifi:wlp0s20f3", "network.wwan:wwan0"])

    def test_the_faster_unused_port_is_listed_once(self):
        r = run([i225_profile()], nics=nics())
        self.assertNotIn("network.wired:enp7s0", r)
        self.assertIn("enp7s0", r["network.unused_faster"].title)

    def test_a_rated_modem_shows_its_rating(self):
        t700 = Profile("m.toml", "network", "T700", {"pci": ["14c3:4d75"]}, facts={"max_mbps": claimed("max_mbps", 4670)})
        self.assertEqual(run([t700], nics=self.laptop())["network.wwan:wwan0"].expected, "up to 4670 Mb/s")


if __name__ == "__main__":
    unittest.main()
