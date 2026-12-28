# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The panel's display logic (qml/Model.js), run with node when it is there."""
import json
import os
import shutil
import subprocess
import unittest

from tests import REPO

ISSUE = "https://github.com/gigeconomystudio/OnSpec/issues/12"

NODE = shutil.which("node")
# What onspec hands the panel to send: never a command, only the issue and where it may go.
OUT = {"title": "Hardware: 1 part", "body": "### Parts\n\nx", "labels": [], "via": "gh", "relay": "submit",
       "payload": {"title": "Hardware: 1 part", "fields": {}, "release": "r"},
       "form_url": "https://github.com/gigeconomystudio/OnSpec/issues/new?template=hardware.yml"}


def call(function, *args):
    with open(os.path.join(REPO, "qml", "Model.js")) as f:
        source = f.read().replace(".pragma library", "")
    script = f"{source}\nprocess.stdout.write(JSON.stringify({function}(...{json.dumps(args)})))"
    done = subprocess.run([NODE, "-e", script], capture_output=True, text=True)
    if done.returncode:
        raise AssertionError(done.stderr)
    return json.loads(done.stdout)


def row(rid, status, **kw):
    return {"id": rid, "category": rid.split(".")[0], "title": rid, "status": status, "measured": None,
            "expected": None, "why": "", "fix": None, "note": None, "action": None, **kw}


def report(*rows):
    count = {s: sum(r["status"] == s for r in rows) for s in ("pass", "warn", "fail", "cant_verify")}
    return {"results": list(rows), "summary": count, "inventory": []}


@unittest.skipUnless(NODE, "node is not installed")
class ModelTests(unittest.TestCase):
    def test_parse_report(self):
        good = report(row("cpu.boost", "pass"))
        self.assertEqual(call("parseReport", json.dumps(good)), {"ok": True, "report": good})
        for bad in ("", "not json", "null", "[]", "{}", '{"results": 3}', '{"results": [], "summary": null}'):
            self.assertEqual(call("parseReport", bad), {"ok": False, "report": None}, bad)

    def test_bar_state_and_badge(self):
        ok, warn = report(row("a.x", "pass"), row("a.y", "cant_verify")), report(row("a.x", "warn"))
        fail = report(row("a.x", "warn"), row("a.y", "fail"), row("a.z", "fail"))
        self.assertEqual(call("barState", ok, ""), "ok")
        self.assertEqual(call("barState", warn, ""), "warn")
        self.assertEqual(call("barState", fail, ""), "fail")
        self.assertEqual(call("barState", None, ""), "unknown")
        self.assertEqual(call("barState", ok, "it broke"), "unknown")
        self.assertEqual([call("badge", r, "") for r in (ok, warn, fail, None)], [0, 1, 2, 0])
        self.assertEqual(call("badge", fail, "it broke"), 0)

    def test_summary_key(self):
        ok = report(row("a.x", "pass"))
        self.assertEqual(call("summaryKey", ok, "", False), "ok")
        self.assertEqual(call("summaryKey", ok, "", True), "checking")
        self.assertEqual(call("summaryKey", ok, "confirm", False), "ok")
        self.assertEqual(call("summaryKey", None, "timeout", False), "error")
        self.assertEqual(call("summaryKey", None, "", False), "none")
        self.assertEqual(call("summaryKey", report(), "", False), "empty")
        self.assertEqual(call("summaryKey", report(row("a.x", "not_applicable")), "", False), "empty")
        self.assertEqual(call("summaryKey", report(row("a.x", "fail")), "", False), "fail")

    def test_failed_confirmation_keeps_the_result(self):
        warn = report(row("a.x", "warn"))
        self.assertEqual((call("barState", warn, "confirm"), call("badge", warn, "confirm")), ("warn", 1))

    def test_a_quiet_row_is_not_listed(self):
        got = report(row("platform.drivers", "pass", quiet=True), row("platform.uefi", "pass"))
        self.assertEqual([r["id"] for r in call("detailRows", got, "platform")], ["platform.uefi"])
        self.assertEqual(call("tiles", report(row("platform.drivers", "pass", quiet=True))), [])

    def test_the_errors_tile_is_there_on_a_clean_day_too(self):
        clean = report(row("platform.uefi", "pass"), row("errors.cpu_memory", "pass", brief="None logged"),
                       row("errors.drive", "pass"), row("firmware.bios", "pass"))
        tiles = call("tiles", clean)
        self.assertEqual([t["key"] for t in tiles], ["platform", "errors", "firmware"])        # beside System
        self.assertEqual((tiles[1]["state"], tiles[1]["brief"]), ("pass", "None logged"))
        bad = report(row("errors.cpu_memory", "warn", brief="1 event"), row("errors.drive", "pass"))
        self.assertEqual([(t["key"], t["state"], t["brief"]) for t in call("tiles", bad)], [("errors", "warn", "1 event")])

    def test_firmware_tile_comes_after_system(self):
        got = call("tiles", report(row("firmware.bios", "pass"), row("network.wired", "info"),
                                   row("platform.uefi", "pass"), row("cpu.boost", "pass")))
        self.assertEqual([t["key"] for t in got], ["cpu", "platform", "firmware", "network"])

    def test_an_update_shows_on_a_passing_firmware_tile(self):
        got = call("tiles", report(row("firmware.bios", "pass"),
                                   row("firmware.vbios", "info", brief="Update available")))
        self.assertEqual((got[0]["key"], got[0]["state"], got[0]["brief"]), ("firmware", "update", "Update available"))
        warn = call("tiles", report(row("firmware.cpu", "warn", brief="Old microcode"),
                                    row("firmware.vbios", "info", brief="Update available")))
        self.assertEqual(warn[0]["state"], "warn")

    def test_share_count(self):
        self.assertEqual(call("shareCount", {"unknown_parts": 3}), 3)
        self.assertEqual((call("shareCount", {}), call("shareCount", None)), (0, 0))

    def test_parse_share(self):
        good = {"title": "Hardware: 1 part", "fields": {"parts": "- network: x: no profile yet"}, "unknown": 1,
                "sections": [{"heading": "Check results", "text": "pass a.b: 1"}]}
        self.assertEqual(call("parseShare", json.dumps(good)), {"ok": True, "share": good})
        # the rest of the report shows as text; anything else in it is dropped, never shown as markup
        odd = dict(good, sections=[{"heading": "Check results", "text": "x"}, {"heading": 1}, "no", None])
        self.assertEqual(call("parseShare", json.dumps(odd))["share"]["sections"],
                         [{"heading": "Check results", "text": "x"}])
        self.assertEqual(call("parseShare", json.dumps(dict(good, sections="no")))["share"]["sections"], [])
        for bad in ("", "nope", "{}", '{"title": 1}'):
            self.assertEqual(call("parseShare", bad), {"ok": False, "share": None}, bad)

    def test_only_onspec_links_open_from_sharing(self):
        form = "https://github.com/gigeconomystudio/OnSpec/issues/new?template=hardware.yml&title=x"
        self.assertEqual(call("parseOutgoing", dict(OUT, form_url=form))["form_url"], form)
        self.assertEqual(call("issueFromGh", f"Creating issue\n{ISSUE}\n"), ISSUE)
        self.assertEqual(call("parseRelay", json.dumps({"sent": True, "url": ISSUE})), {"sent": True, "url": ISSUE})
        for bad in ("https://evil.example/gigeconomystudio/OnSpec/issues/new?x", "file:///etc/passwd",
                    "https://github.com/gigeconomystudio/OnSpec/issues/1 ", "javascript:alert(1)"):
            self.assertEqual(call("parseOutgoing", dict(OUT, form_url=bad))["form_url"], "", bad)
            self.assertEqual(call("parseRelay", json.dumps({"sent": True, "url": bad})), {"sent": True, "url": ""}, bad)
            if not bad.endswith(" "):          # gh's own output ends in a newline
                self.assertEqual(call("issueFromGh", bad), "", bad)
        self.assertEqual(call("parseRelay", "x"), {"sent": False, "url": ""})
        self.assertEqual(call("parseRelay", '{"sent": "yes"}'), {"sent": False, "url": ""})

    def test_parse_outgoing(self):
        self.assertEqual(call("parseOutgoing", OUT), OUT)
        self.assertEqual(call("parseOutgoing", dict(OUT, via="ftp"))["via"], "form")
        for bad in (None, "x", [], dict(OUT, title=""), dict(OUT, title=5), dict(OUT, body=None),
                    dict(OUT, relay="../admin"), dict(OUT, labels=["bug"]), dict(OUT, labels="update-source"),
                    dict(OUT, payload=[]), dict(OUT, payload=None)):
            self.assertIsNone(call("parseOutgoing", bad), bad)

    def test_parse_final(self):
        self.assertEqual(call("parseFinal", json.dumps({"outgoing": OUT})), {"stale": False, "outgoing": OUT})
        self.assertEqual(call("parseFinal", '{"stale": true}'), {"stale": True, "outgoing": None})
        for bad in ("", "x", "{}", json.dumps({"outgoing": dict(OUT, relay="x")})):
            self.assertEqual(call("parseFinal", bad), {"stale": False, "outgoing": None}, bad)

    def test_every_page_is_a_table(self):
        self.assertEqual(call("columns", "firmware"), ["firmware.device", "firmware.installed", "firmware.newest"])
        self.assertEqual(call("columns", "memory"), ["table.check", "table.measured", "table.rated"])
        row = {"category": "memory", "status": "pass", "measured": "3600 MT/s", "expected": "up to 3600 MT/s"}
        self.assertEqual(call("cells", row), {"installed": "3600 MT/s", "newest": "up to 3600 MT/s", "update": False})
        bare = {"category": "platform", "status": "info", "measured": "", "expected": None}
        self.assertEqual(call("cells", bare), {"installed": "–", "newest": "–", "update": False})
        fw = {"category": "firmware", "status": "info", "brief": "Update available", "measured": "1.0",
              "expected": "2.0"}
        self.assertEqual(call("cells", fw), call("firmwareCells", fw))

    def test_the_notice_shows_until_a_choice_is_made(self):
        self.assertTrue(call("needsNotice", {"sent": False, "new": 3, "url": "", "reason": "notice"}))
        self.assertFalse(call("needsNotice", {"sent": False, "new": 3, "url": "", "reason": "off"}))
        self.assertFalse(call("needsNotice", None))

    def test_fix_with_ai_is_offered_on_firmware_rows_linux_cant_update_itself(self):
        row = {"id": "firmware.usb:1c75:0288", "category": "firmware", "brief": "Check by hand"}
        self.assertTrue(call("fixable", row))
        self.assertTrue(call("fixable", dict(row, brief="Not checked")))
        self.assertTrue(call("fixable", dict(row, brief="Update available")))
        self.assertFalse(call("fixable", dict(row, brief="Update available", action="update-firmware")))
        self.assertFalse(call("fixable", dict(row, brief="Up to date")))
        self.assertFalse(call("fixable", dict(row, category="memory")))
        self.assertFalse(call("fixable", None))

    def test_status_line_names_upgrades_and_settings_to_confirm(self):
        report = {"results": [{"category": "firmware", "brief": "Update available", "status": "info"},
                              {"category": "firmware", "brief": "Update available", "status": "info"},
                              {"category": "display", "status": "cant_verify", "action": "confirm"},
                              {"category": "memory", "status": "cant_verify", "action": "setup"},
                              {"category": "memory", "status": "pass"}]}
        self.assertEqual(call("statusLine", report),
                         [{"key": "maker", "count": 2, "part": "firmware"},
                          {"key": "confirm", "count": 1, "part": "display"},
                          {"key": "unread", "count": 1, "part": "memory"}])
        self.assertEqual(call("statusLine", {"results": [{"category": "memory", "status": "pass"}]}), [])
        self.assertEqual(call("statusLine", None), [])

    def below_report(self, *extra):
        r = report(row("display.mode:a", "info"), row("display.hdr:a", "info"), row("gpu.rebar", "pass"), *extra)
        r["inventory"] = [{"kind": "display", "page": "display", "rows": [], "verdict": {"state": "below", "count": 1}},
                          {"kind": "gpu", "page": "gpu", "rows": [], "verdict": {"state": "right", "count": 0}, "updates": 1}]
        return r

    def test_the_home_screen_counts_parts_below_their_rating(self):
        r = self.below_report()
        self.assertEqual(call("statusLine", r), [{"key": "below", "count": 1, "part": "display"}])
        self.assertEqual(call("belowCount", r), 1)
        tiles = {t["key"]: t["state"] for t in call("tiles", r)}
        self.assertEqual((tiles["display"], tiles["gpu"]), ("below", "pass"))     # an update on a part's page is the Firmware tile's

    def test_something_to_fix_outranks_below(self):
        tiles = {t["key"]: t["state"] for t in call("tiles", self.below_report(row("display.x", "warn")))}
        self.assertEqual(tiles["display"], "warn")
        asked = {t["key"]: t["state"] for t in call("tiles", self.below_report(row("display.x", "cant_verify", action="confirm")))}
        self.assertEqual(asked["display"], "ask")

    def test_below_comes_after_updates_in_the_status_line(self):
        r = self.below_report(row("firmware.a", "info", brief="Update available"))
        self.assertEqual([g["key"] for g in call("statusLine", r)], ["maker", "below"])

    def test_no_parts_list_no_below(self):
        self.assertEqual(call("belowCount", report(row("cpu.boost", "pass"))), 0)
        self.assertEqual(call("belowCount", None), 0)

    def test_the_home_screen_has_words_for_below(self):
        with open(os.path.join(REPO, "i18n", "en.json")) as f:
            words = json.load(f)
        self.assertEqual(words["status.below"], {"one": "%1 Part Below Its Rating", "other": "%1 Parts Below Their Rating"})
        self.assertEqual(words["verdict.okBelow"], {"one": "Nothing to fix. %1 part runs below its rating.",
                                                    "other": "Nothing to fix. %1 parts run below their rating."})

    def test_each_update_says_who_installs_it(self):
        row = {"category": "firmware", "brief": "Update available", "status": "info", "measured": "1", "expected": "2"}
        for change, how, update in (({"action": "update-firmware"}, "linux", True), ({"action": "update-system"}, "linux", True),
                                    ({"action": "load-firmware"}, "linux", True), ({}, "maker", True), ({"brief": "Not offered"}, "notOffered", False),
                                    ({"brief": "Up to date", "status": "pass"}, "", False)):
            got = call("cells", dict(row, **change))
            self.assertEqual((got["how"], got["update"]), (how, update), change)

    def test_only_what_linux_installs_counts_as_an_upgrade(self):
        row = {"category": "firmware", "brief": "Update available", "status": "info"}
        report = {"results": [row, dict(row), dict(row, action="update-firmware"), dict(row, brief="Not offered")]}
        self.assertEqual(call("statusLine", report), [{"key": "upgrades", "count": 1, "part": "firmware"},
                                                      {"key": "maker", "count": 2, "part": "firmware"}])
        self.assertEqual(call("installable", report), {"count": 1, "command": "omarchy-update-firmware"})

    def test_firmware_a_driver_did_not_find_is_installed_first_and_not_by_the_agent(self):
        nic = {"id": "firmware.nic:enu1u1", "category": "firmware", "brief": "Update available", "action": "load-firmware"}
        self.assertFalse(call("fixable", nic))
        self.assertEqual(call("installable", {"results": [nic]}), {"count": 1, "command": "onspec load-firmware"})
        both = {"results": [{"action": "update-firmware"}, {"action": "update-system"}, nic]}
        self.assertEqual(call("installable", both),
                         {"count": 3, "command": "onspec load-firmware; omarchy-update; omarchy-update-firmware"})

    def test_installable_updates(self):
        report = {"results": [{"action": "update-firmware"}, {"action": "update-system"},
                              {"action": "update-firmware"}, {"action": "setup"}, {}]}
        self.assertEqual(call("installable", report), {"count": 3, "command": "omarchy-update; omarchy-update-firmware"})
        self.assertEqual(call("installable", {"results": [{"action": "update-firmware"}]}),
                         {"count": 1, "command": "omarchy-update-firmware"})
        self.assertEqual(call("installable", {"results": []}), {"count": 0, "command": ""})
        self.assertEqual(call("installable", None), {"count": 0, "command": ""})

    def test_setup_count(self):
        self.assertEqual(call("setupNeeded", {"setup": ["ethtool", "ZenSMU"]}), ["ethtool", "ZenSMU"])
        self.assertEqual(call("setupNeeded", {"setup": "x"}), [])
        self.assertEqual(call("setupNeeded", {}), [])
        self.assertEqual(call("setupNeeded", None), [])

    def test_found_words_leave_out_a_version_nobody_found(self):
        plan = {"version": "1.1", "before": "1.0", "host": "a.com"}
        self.assertEqual(call("foundWords", plan), {"key": "found.body", "args": ["1.0", "1.1", "a.com"]})
        self.assertEqual(call("foundWords", dict(plan, before="")),
                         {"key": "found.unreadable", "args": ["1.1", "a.com"]})
        self.assertEqual(call("foundWords", dict(plan, version="")),
                         {"key": "found.body.unknown", "args": ["1.0", "a.com"]})
        self.assertEqual(call("foundWords", dict(plan, version="", before="")),
                         {"key": "found.unreadable.unknown", "args": ["a.com"]})

    def gpu_report(self, **part):
        rows = [row("gpu.rebar", "pass", short="Resizable BAR"), row("gpu.driver", "info"),
                row("firmware.vbios:x", "pass", title="Card (on the card)", short="Firmware (on the card)")]
        r = report(*rows)
        r["inventory"] = [{"kind": "gpu", "name": "Chip", "page": "gpu", "title": "Card", "specs": ["24 GB"],
                           "rows": ["gpu.rebar", "firmware.vbios:x"], "verdict": {"state": "right", "count": 0},
                           "updates": 0, **part}]
        return r

    def test_a_pages_rows_are_grouped_under_its_parts(self):
        blocks = call("blocks", self.gpu_report(), "gpu")
        self.assertEqual([(b["part"] and b["part"]["title"], [r["id"] for r in b["rows"]]) for b in blocks],
                         [("Card", ["gpu.rebar", "firmware.vbios:x"]), (None, ["gpu.driver"])])

    def test_a_report_from_before_headings_draws_the_plain_table(self):
        old = self.gpu_report()
        for key in ("page", "title", "specs", "rows", "verdict", "updates"):
            del old["inventory"][0][key]
        self.assertEqual(call("blocks", old, "gpu"), [])
        self.assertEqual(call("blocks", self.gpu_report(), "storage"), [])
        self.assertEqual(call("blocks", None, "gpu"), [])
        self.assertEqual(call("blocks", {"results": []}, "gpu"), [])

    def test_a_row_the_report_does_not_hold_is_skipped(self):
        blocks = call("blocks", self.gpu_report(rows=["gpu.gone", "gpu.rebar", 7, None]), "gpu")
        self.assertEqual([r["id"] for r in blocks[0]["rows"]], ["gpu.rebar"])

    def test_rows_a_heading_says_or_that_do_not_apply_are_not_listed(self):
        r = self.gpu_report(rows=["gpu.rebar", "gpu.cores", "gpu.na", "gpu.quiet"], heading="gpu.cores")
        r["results"] += [row("gpu.cores", "info", in_heading=True), row("gpu.na", "not_applicable"),
                         row("gpu.quiet", "pass", quiet=True)]
        blocks = call("blocks", r, "gpu")
        self.assertEqual([[x["id"] for x in b["rows"]] for b in blocks], [["gpu.rebar"], ["gpu.driver"]])

    def test_a_part_with_nothing_to_list_still_has_its_heading(self):
        blocks = call("blocks", self.gpu_report(rows=[]), "gpu")
        self.assertEqual((blocks[0]["part"]["title"], blocks[0]["rows"]), ("Card", []))

    def test_what_a_verdict_says(self):
        said = {state: call("verdictWords", {"verdict": {"state": state, "count": 2}})
                for state in ("fix", "check", "below", "unread", "right", "unused", "unrated")}
        self.assertEqual(said, {s: {"key": "block." + s, "count": 2} for s in said})
        for none in ({"verdict": {"state": None, "count": 0}}, {"verdict": {"state": "new", "count": 0}}, {}, None):
            self.assertIsNone(call("verdictWords", none))

    def test_every_verdict_has_text(self):
        with open(os.path.join(REPO, "i18n", "en.json")) as f:
            words = json.load(f)
        self.assertEqual({k: words["block." + k] for k in ("below", "unread", "right", "unused", "unrated")},
                         {"below": "Below its rating", "unread": "Not fully checked", "right": "Running right",
                          "unused": "Not in use", "unrated": "No rating to compare yet"})
        self.assertEqual(words["block.fix"], {"one": "%1 thing to fix", "other": "%1 things to fix"})
        self.assertEqual(words["block.check"], {"one": "%1 thing to check", "other": "%1 things to check"})
        self.assertEqual(words["block.updates"], {"one": "%1 update available", "other": "%1 updates available"})
        self.assertEqual([words["block.all." + k] for k in ("storage", "memory", "display")],
                         ["All drives", "All memory", "All monitors"])
        self.assertEqual([words["col." + k] for k in ("check", "now", "should")], ["Check", "Now", "Should be"])

    def test_a_row_under_a_heading_uses_its_short_title(self):
        full = row("storage.link:a", "pass", title="Fast One: PCIe link", short="PCIe link")
        self.assertEqual(call("rowTitle", full, True), "PCIe link")
        self.assertEqual(call("rowTitle", full, False), "Fast One: PCIe link")
        self.assertEqual(call("rowTitle", row("gpu.rebar", "pass", title="Resizable BAR"), True), "Resizable BAR")

    def test_a_page_with_headings_has_its_own_columns(self):
        self.assertEqual(call("columns", "gpu", True), ["col.check", "col.now", "col.should"])
        self.assertEqual(call("columns", "gpu", False), ["table.check", "table.measured", "table.rated"])
        self.assertEqual(call("columns", "firmware", True), ["firmware.device", "firmware.installed", "firmware.newest"])

    def test_a_heading_is_titled_by_its_part_or_for_all_of_them(self):
        self.assertEqual(call("blockTitle", {"title": "Card"}), {"text": "Card"})
        self.assertEqual(call("blockTitle", {"all": True, "page": "storage", "title": ""}), {"key": "block.all.storage"})
        self.assertEqual(call("blockTitle", {"title": "", "name": "Chip"}), {"text": "Chip"})

    def test_devices_fold_their_hubs_into_one_row(self):
        rows = [row("devices.usb:1", "info"), row("devices.usb:2", "info", fold="hubs"), row("devices.keyboard", "info"),
                row("devices.usb:3", "info", fold="hubs")]
        closed = call("withFold", rows, False, "2 hubs", "Why.")
        self.assertEqual([r["id"] for r in closed], ["devices.usb:1", "devices.keyboard", "devices.fold"])
        self.assertEqual((closed[-1]["title"], closed[-1]["why"], closed[-1]["status"], closed[-1]["category"]),
                         ("2 hubs", "Why.", "info", "devices"))
        opened = call("withFold", rows, True, "2 hubs", "Why.")
        self.assertEqual([r["id"] for r in opened],
                         ["devices.usb:1", "devices.keyboard", "devices.fold", "devices.usb:2", "devices.usb:3"])
        self.assertEqual(call("folded", rows)["hubs"], [rows[1], rows[3]])

    def test_a_page_with_nothing_to_fold_is_left_alone(self):
        rows = [row("devices.usb:1", "info"), row("cpu.boost", "pass")]
        self.assertEqual(call("withFold", rows, False, "x", "y"), rows)
        self.assertEqual(call("withFold", [], True, "x", "y"), [])

    def test_the_fold_row_has_text(self):
        with open(os.path.join(REPO, "i18n", "en.json")) as f:
            words = json.load(f)
        self.assertEqual(words["devices.fold"], {"one": "%1 USB hub or dock chip", "other": "%1 USB hubs and dock chips"})
        self.assertIn("driver", words["devices.fold.why"])

    def test_found_words_all_have_text(self):
        with open(os.path.join(REPO, "i18n", "en.json")) as f:
            words = json.load(f)
        for key in ("found.body", "found.unreadable", "found.body.unknown", "found.unreadable.unknown"):
            self.assertIn(key, words)
            self.assertNotIn("?", words[key])

    def test_plans_for_the_panel(self):
        waiting = {"id": "0123456789ab", "part": "Arturia KeyStep", "state": "waiting", "version": "1.1.0.28",
                   "before": "1.0.1", "after": "", "url": "https://www.arturia.com/support/keystep"}
        updated = dict(waiting, id="ba9876543210", part="Dock", state="updated", after="1.1.0.28",
                       url="https://www.anker.com/update")
        bad = [dict(waiting, id="../x"), dict(waiting, state="plan"), dict(waiting, state="report"),
               dict(waiting, state="sent"), dict(waiting, part=5), "x", None]
        got = call("plans", {"plans": [waiting, updated] + bad})
        self.assertEqual([(p["id"], p["state"], p["host"], p["after"]) for p in got],
                         [("0123456789ab", "waiting", "www.arturia.com", ""),
                          ("ba9876543210", "updated", "www.anker.com", "1.1.0.28")])
        self.assertEqual((call("plans", {}), call("plans", None)), ([], []))

    def test_parse_update_share(self):
        good = {"id": "0123456789ab", "title": "Update source: Dock", "body": "### Part\n\nDock", "via": "relay",
                "outgoing": dict(OUT, title="Update source: Dock", body="### Part\n\nDock", labels=["update-source"],
                                 via="relay", relay="suggest")}
        got = call("parseUpdateShare", json.dumps(good))
        self.assertTrue(got["ok"])
        self.assertEqual((got["share"]["title"], got["share"]["via"], got["share"]["outgoing"]),
                         ("Update source: Dock", "relay", good["outgoing"]))
        for bad in ("", "nope", json.dumps(dict(good, outgoing=None)), json.dumps(dict(good, body=5)),
                    json.dumps(dict(good, outgoing=dict(good["outgoing"], labels=["x"]))),
                    json.dumps(dict(good, title="Something else")),           # shown must be what's sent
                    json.dumps(dict(good, outgoing=dict(good["outgoing"], body="other"))),
                    json.dumps({"error": "Only an update OnSpec has seen can be shared."})):
            self.assertFalse(call("parseUpdateShare", bad)["ok"], bad)
        self.assertEqual(call("parseUpdateShare", json.dumps(dict(good, outgoing=dict(good["outgoing"], via="ftp"))))
                         ["share"]["via"], "form")

    def test_parse_auto(self):
        ready = {"send": True, "new": 2, "token": "T", "outgoing": OUT}
        self.assertEqual(call("parseAuto", json.dumps(ready)),
                         {"sent": False, "new": 2, "url": "", "reason": "", "send": True, "token": "T", "outgoing": OUT})
        self.assertEqual(call("parseAuto", json.dumps({"send": False, "new": 3, "reason": "notice"})),
                         {"sent": False, "new": 3, "url": "", "reason": "notice", "send": False, "token": "",
                          "outgoing": None})
        for bad in (dict(ready, token=""), dict(ready, outgoing=dict(OUT, relay="x"))):
            self.assertFalse(call("parseAuto", json.dumps(bad))["send"], bad)
        self.assertEqual(call("parseAuto", "x"), {"sent": False, "new": 0, "url": "", "reason": "failed", "send": False,
                                                  "token": "", "outgoing": None})

    def test_parse_update(self):
        good = {"available": True, "behind": 3, "changes": ["a"], "error": ""}
        self.assertEqual(call("parseUpdate", json.dumps(good)), dict(good, newerVersions=False))
        self.assertTrue(call("parseUpdate", json.dumps(dict(good, newer_versions=True)))["newerVersions"])
        self.assertFalse(call("parseUpdate", json.dumps(dict(good, newer_versions="yes")))["newerVersions"])
        none = {"available": False, "behind": 0, "changes": [], "error": "failed", "newerVersions": False}
        for bad in ("", "x", "[]"):
            self.assertEqual(call("parseUpdate", bad), none, bad)

    def test_theme_orange(self):
        self.assertEqual(call("themeOrange", 'yellow = "#e0af68"\norange = "#eb927b"\n', "#c4a35a"), "#eb927b")
        self.assertEqual(call("themeOrange", 'yellow = "#e0af68"\n', "#c4a35a"), "#c4a35a")

    def test_firmware_cells(self):
        def cells(**kw):
            return call("firmwareCells", row("firmware.x", kw.pop("status", "info"), **kw))
        self.assertEqual(cells(measured="94.02.59.00.5B", expected="F3 (94.02.59.00.B6)", brief="Update available"),
                         {"installed": "94.02.59.00.5B", "newest": "F3 (94.02.59.00.B6)", "update": True, "how": "maker"})
        self.assertEqual(cells(status="pass", measured="4304", expected="4304", brief="Up to date"),
                         {"installed": "4304", "newest": "Up to date", "update": False, "how": ""})
        self.assertEqual(cells(measured="unknown", expected="1.1.0.28", brief="Not checked")["newest"],
                         "1.1.0.28, not checked")
        self.assertEqual(cells(measured="1.12", expected="1.12", brief="Not checked")["newest"], "Not checked")
        self.assertEqual(cells(measured="4304", expected="4304", brief="Recheck")["newest"], "4304, recheck")
        self.assertEqual(cells(status="not_applicable")["installed"], "–")

    def test_one_tile_per_part_in_a_fixed_order(self):
        got = call("tiles", report(
            row("network.wired", "info", brief="1000 Mb/s"), row("storage.health", "pass", brief="0% worn"),
            row("memory.speed", "pass", brief="3600 MT/s"), row("memory.fclk", "cant_verify", action="setup"),
            row("cpu.boost", "pass"), row("cpu.power_limits", "warn", brief="1000 W, not 142"),
            row("gpu.rebar", "not_applicable"), row("display.mode", "info", brief="120 Hz"),
            row("display.checklist", "cant_verify", action="confirm"), row("odd.thing", "fail", measured="bad")))
        self.assertEqual([(t["key"], t["state"], t["brief"], t["ask"]) for t in got],
                         [("memory", "ask", "", "setup"), ("cpu", "warn", "1000 W, not 142", None),
                          ("storage", "pass", "0% worn", None), ("display", "ask", "", "confirm"),
                          ("network", "info", "1000 Mb/s", None), ("odd", "fail", "bad", None)])
        self.assertEqual((call("tiles", report()), call("tiles", None)), ([], []))

    def test_problems_name_the_parts(self):
        got = report(row("cpu.a", "warn"), row("gpu.b", "fail"), row("memory.c", "cant_verify"), row("cpu.d", "warn"))
        self.assertEqual(call("problems", got), ["cpu", "gpu"])

    def test_rows_put_attention_first(self):
        got = call("detailRows", report(row("cpu.a", "pass"), row("cpu.b", "cant_verify"), row("cpu.c", "warn"),
                                        row("cpu.d", "not_applicable"), row("gpu.e", "fail")), "cpu")
        self.assertEqual([r["id"] for r in got], ["cpu.c", "cpu.b", "cpu.a"])
        self.assertEqual(call("detailRows", None, "cpu"), [])

    def test_parts_sit_behind_their_tile(self):
        got = {**report(), "inventory": [{"kind": "board", "name": "B"}, {"kind": "cpu", "name": "C"}]}
        self.assertEqual([p["name"] for p in call("parts", got, "platform")], ["B"])
        self.assertEqual([p["name"] for p in call("parts", got, "cpu")], ["C"])
        self.assertEqual(call("parts", None, "cpu"), [])

    def test_a_part_with_its_own_row_moves_onto_that_row(self):
        wifi = {"kind": "network", "name": "Intel Wi-Fi 6E AX211", "profile": "Intel Wi-Fi 6E AX211",
                "check": "network.wifi:wlp0s20f3"}
        spare = {"kind": "network", "name": "Spare port", "profile": None, "check": "network.wired:eth1"}
        got = {**report(row("network.wifi:wlp0s20f3", "info")), "inventory": [wifi, spare]}
        self.assertEqual([p["name"] for p in call("parts", got, "network")], ["Spare port"])   # no row: stays on top
        self.assertEqual(call("rowPart", got, got["results"][0]), wifi)
        self.assertIsNone(call("rowPart", got, row("network.unused_faster", "info")))
        self.assertIsNone(call("rowPart", None, got["results"][0]))

    def test_a_part_with_several_rows_is_named_once_on_its_first(self):
        screen = {"kind": "display", "name": "CSOT panel", "profile": "CSOT panel",
                  "checks": ["display.mode:eDP-1", "display.vrr:eDP-1", "display.hdr:eDP-1"]}
        got = {**report(row("display.mode:eDP-1", "info"), row("display.vrr:eDP-1", "warn"),
                        row("display.hdr:eDP-1", "info")), "inventory": [screen]}
        self.assertEqual(call("parts", got, "display"), [])
        first = call("detailRows", got, "display")[0]
        self.assertEqual(first["id"], "display.vrr:eDP-1")              # attention first: named there
        self.assertEqual(call("rowPart", got, first), screen)
        self.assertIsNone(call("rowPart", got, got["results"][0]))

    def test_the_version_label(self):
        self.assertEqual(call("versionLabel", {"onspec_version": "0.4.5"}), "v0.4.5")
        for report in (None, {}, {"onspec_version": ""}, {"onspec_version": 5}):
            self.assertEqual(call("versionLabel", report), "")
        changed = {"onspec_version": "0.5.4", "code": {"commit": "2675e71", "changed": ["a"], "error": ""}}
        self.assertEqual(call("versionLabel", changed, "modified"), "v0.5.4 · modified")
        qml_list = {"onspec_version": "0.5.4", "code": {"changed": {"length": 1, "0": "a"}}}   # QML's lists aren't Arrays
        self.assertEqual(call("versionLabel", qml_list, "modified"), "v0.5.4 · modified")
        for code in (None, {"commit": "2675e71", "changed": [], "error": ""}, {"changed": "a"}):
            self.assertEqual(call("versionLabel", {"onspec_version": "0.5.4", "code": code}, "modified"), "v0.5.4")
        self.assertEqual(call("versionLabel", {"onspec_version": "0.5.4"}, "modified"), "v0.5.4")

    def test_where_a_parts_ratings_come_from(self):
        self.assertEqual(call("ratedBy", {"name": "RTX 3090", "profile": "NVIDIA GeForce RTX 3090"}),
                         "NVIDIA GeForce RTX 3090")
        enclosure = {"kind": "thunderbolt", "name": "Intel Module 2 PD 85W", "profile": None, "rated": "Thunderbolt 3"}
        self.assertEqual(call("ratedBy", enclosure), "Thunderbolt 3")         # its generation's, not a profile's
        self.assertIsNone(call("ratedBy", {"name": "Spare port", "profile": None}))
        self.assertIsNone(call("ratedBy", None))
        self.assertEqual(call("unratedKey", {"name": "16 GB unified memory", "built_in": True}), "detail.builtIn")
        self.assertEqual(call("unratedKey", {"name": "Spare port"}), "detail.noProfile")

    def test_graphics_parts_are_named_on_their_rows(self):
        card = {"kind": "gpu", "name": "NVIDIA GeForce RTX 3090", "profile": "NVIDIA GeForce RTX 3090",
                "checks": ["gpu.pcie_link:a", "gpu.rebar:a", "gpu.power_limit:a", "gpu.driver:a"]}
        box = {"kind": "thunderbolt", "name": "Intel Module 2 PD 85W", "profile": None, "rated": "Thunderbolt 3",
               "checks": ["gpu.thunderbolt:0-1"]}
        iris = {"kind": "gpu", "name": "Intel Iris Xe Graphics", "profile": "Intel Iris Xe Graphics",
                "checks": ["gpu.driver:b"]}
        got = {**report(row("gpu.pcie_link:a", "pass"), row("gpu.rebar:a", "info"), row("gpu.power_limit:a", "pass"),
                        row("gpu.driver:a", "info"), row("gpu.thunderbolt:0-1", "pass"), row("gpu.driver:b", "info")),
               "inventory": [card, box, iris]}
        self.assertEqual(call("parts", got, "gpu"), [])                     # nothing above the table
        named = [(r["id"], (call("rowPart", got, r) or {}).get("name")) for r in call("detailRows", got, "gpu")]
        self.assertEqual([n for n in named if n[1]], [("gpu.pcie_link:a", "NVIDIA GeForce RTX 3090"),
                                                      ("gpu.thunderbolt:0-1", "Intel Module 2 PD 85W"),
                                                      ("gpu.driver:b", "Intel Iris Xe Graphics")])

    def test_moving_between_tiles(self):
        for index, dx, dy, want in ((-1, 1, 0, 0), (0, 1, 0, 1), (0, -1, 0, 0), (1, 0, 1, 5), (5, 0, -1, 1),
                                    (3, 0, 1, 6), (6, 1, 0, 6), (6, 0, 1, 6)):
            self.assertEqual(call("stepTile", 7, index, dx, dy, 4), want, (index, dx, dy))

    def test_change_log(self):
        change = {"label": "CPU power limit", "from": "142 W", "to": "1000 W", "state": "below"}
        quiet, loud = {"at": "c", "changes": []}, {"at": "b", "changes": [change, change], "kernel": "7", "gpu_driver": None}
        data = {**report(), "boots": [quiet, loud, None, {"at": "x"}]}
        self.assertEqual(call("boots", data), [quiet, loud])
        self.assertEqual(call("lastChange", data), {"at": "b", "change": change})
        for none in (None, report(), {**report(), "boots": [quiet]}):
            self.assertIsNone(call("lastChange", none))
        self.assertEqual(call("changeWords", change), {"key": "fromTo", "words": ["142 W", "1000 W"]})
        self.assertEqual(call("changeWords", {"from": None, "to": "X"})["key"], "added")
        self.assertEqual(call("changeWords", {"from": "X", "to": None}), {"key": "removed", "words": ["X"]})
        self.assertEqual(call("bootVersions", loud), [{"key": "kernel", "version": "7"}])

    def test_the_log_line_is_below_the_last_tiles(self):
        def step(index, dx, dy, line=True):
            return call("stepHome", 8, index, dx, dy, 4, line)
        self.assertEqual([step(-1, 0, 1), step(1, 0, 1), step(5, 0, 1), step(8, 0, 1), step(8, 1, 0), step(8, 0, -1)],
                         [0, 5, 8, 8, 8, 7])
        self.assertEqual([step(5, 0, 1, False), step(7, 1, 0)], [5, 7])

    def test_gauge(self):
        reach = call("gauge", {"value": 3600, "spec": 3600, "limit": False})
        self.assertAlmostEqual(reach["fill"], 0.8)
        self.assertAlmostEqual(call("gauge", {"value": 34, "spec": 85, "limit": True})["fill"], 0.32)
        # Far past the spec the line moves back, so the bar keeps its proportions.
        over = call("gauge", {"value": 400, "spec": 100, "limit": True})
        self.assertEqual((over["fill"], over["mark"]), (1, 0.25))
        for broken in (None, {}, {"value": "x", "spec": 2}, {"value": 1, "spec": 0}, {"value": -4, "spec": 2}):
            self.assertIsNone(call("gauge", broken), broken)

    def test_theme_green(self):
        self.assertEqual(call("themeGreen", 'red = "#f00000"\ngreen = "#9ece6a"\nbright_green = "#b9f27c"', "#111111"),
                         "#9ece6a")
        for other in ("", "green = rebeccapurple", 'bright_green = "#b9f27c"'):
            self.assertEqual(call("themeGreen", other, "#111111"), "#111111")

    def test_notes(self):
        self.assertEqual(call("notes", row("a.b", "warn", why="W", note="N", fix="F")),
                         [{"kind": "why", "text": "W"}, {"kind": "note", "text": "N"}, {"kind": "fix", "text": "F"}])
        confirm = row("d.c", "cant_verify", why="W", fix="onspec confirm d.c", action="confirm")
        self.assertEqual(call("notes", confirm), [{"kind": "why", "text": "W"}])
        self.assertEqual(call("notes", row("a.b", "pass")), [])

    def test_attention_rows_start_open(self):
        self.assertEqual([call("startsOpen", row("a.b", s, why="W"))
                          for s in ("fail", "warn", "cant_verify", "info", "pass")],
                         [True, True, True, False, False])
        self.assertFalse(call("startsOpen", row("a.b", "warn")))
