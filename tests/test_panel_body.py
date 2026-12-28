# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The panel's keyboard cursor, with Omarchy's own components, headless."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

from tests import REPO

SHELL_DIR = os.path.join(os.environ.get("OMARCHY_PATH", "/usr/share/omarchy"), "shell")
QML = """
import QtQuick
import QtTest
import Quickshell
ShellRoot {
  id: root
  property var body
  property int step: 0
  property var seen: []
  property var asked: []
  FloatingWindow {
    implicitWidth: 620; implicitHeight: 600
    Item { id: host; anchors.fill: parent }
  }
  TestCase { id: pointer; when: false }
  Timer {
    interval: 120; repeat: true; running: true
    onTriggered: {
      if (root.step === 0) {
        root.body = Qt.createComponent(@BODY@).createObject(host, { report: @REPORT@, openPart: "cpu" })
        root.body.anchors.fill = host
        root.body.confirmRequested.connect(function(id, undo) { root.asked.push([id, undo]) })
      } else if (root.step === 2) {
        pointer.mouseMove(host, 200, 500)      // twice on one row below the table's header:
        pointer.mouseMove(host, 204, 504)      // the first move primes the gate, the second picks it
        root.seen.push(root.body.cursorId)
      } else if (root.step > 2 && root.step <= 14) {
        root.body.moveRequested(0, 1)
      } else if (root.step === 16) {
        root.seen.push(root.body.cursorId)
        root.body.textKey("a", 0)          // closed row: its button isn't shown
        root.body.activateRequested(0)
        root.body.textKey("a", 0)
        pointer.mouseMove(host, 220, 300)
        pointer.mouseMove(host, 230, 290)
        root.seen.push(root.body.cursorId)
        console.log("SEEN " + JSON.stringify({ seen: root.seen, asked: root.asked }))
        Qt.quit()
      }
      root.step++
    }
  }
}
"""


NAVIGATE = """
import QtQuick
import Quickshell
ShellRoot {
  id: root
  property var seen: []
  property int dismissals: 0
  Item { id: host; width: 620; height: 600 }
  Timer {
    interval: 200; running: true
    onTriggered: {
      var body = Qt.createComponent(@BODY@).createObject(host, { report: @REPORT@ })
      body.dismissed.connect(function() { root.dismissals += 1 })
      var note = function() { root.seen.push([body.page, body.tileIndex, body.cursorId, root.dismissals]) }
      body.moveRequested(1, 0); body.moveRequested(1, 0); note()      // the second tile
      body.activateRequested(0); body.moveRequested(0, 1); note()     // its first check
      body.closeRequested(); note()                                   // back, on the same tile
      body.activateRequested(0)
      body.report = { results: [], summary: { warn: 0, fail: 0 }, inventory: [] }; note()   // the part is gone
      body.closeRequested(); note()
      console.log("SEEN " + JSON.stringify(root.seen))
      Qt.quit()
    }
  }
}
"""


LOG = """
import QtQuick
import Quickshell
ShellRoot {
  id: root
  property var seen: []
  property int dismissals: 0
  Item { id: host; width: 620; height: 600 }
  Timer {
    interval: 200; running: true
    onTriggered: {
      var body = Qt.createComponent(@BODY@).createObject(host, { report: @REPORT@ })
      body.dismissed.connect(function() { root.dismissals += 1 })
      var note = function() { root.seen.push([body.page, body.tileIndex, root.dismissals]) }
      body.moveRequested(0, 1); body.moveRequested(0, 1); note()      // a tile, then the line under it
      body.activateRequested(0); note()
      body.moveRequested(0, 1); body.activateRequested(0); note()     // only scrolls
      body.closeRequested(); note()
      body.textKey("c", 0); note()
      var bare = Object.assign({}, body.report); delete bare.boots
      body.report = bare; note()                                      // the log is gone
      body.textKey("c", 0); note()
      console.log("SEEN " + JSON.stringify(root.seen))
      Qt.quit()
    }
  }
}
"""


HEADINGS = """
import QtQuick
import Quickshell
ShellRoot {
  id: root
  property var body: null
  property var visited: []
  FloatingWindow {
    implicitWidth: 620; implicitHeight: 900
    Item { id: host; anchors.fill: parent }
  }
  function walk(item, out) {
    for (var i = 0; i < item.children.length; i++) { out.push(item.children[i]); walk(item.children[i], out) }
    return out
  }
  function shown(item) { for (var i = item; i; i = i.parent) if (!i.visible) return false; return item.width > 0 && item.height > 0 }
  Timer {
    interval: 200; running: true; repeat: true
    onTriggered: {
      if (!root.body) {
        root.body = Qt.createComponent(@BODY@).createObject(host, { report: @REPORT@, openPart: @EXTRA@.page })
        root.body.anchors.fill = host
        for (var i = 0; i < 8; i++) { root.body.moveRequested(0, 1); root.visited.push(root.body.cursorId) }
        if (@EXTRA@.open) { root.body.cursorId = "heading:0"; root.body.activateRequested(0) }
        if (@EXTRA@.activate) { root.body.cursorId = @EXTRA@.activate; root.body.activateRequested(0) }
        return                      // laid out by the next tick
      }
      var body = root.body
      var all = walk(body, []).filter(shown)
      var headings = all.filter(function(o) { return o.objectName === "partHeading" })
      console.log("SEEN " + JSON.stringify({
        visited: root.visited, page: body.page,
        texts: all.filter(function(o) { return o.wrapMode !== undefined && o.text }).map(function(o) { return o.text }),
        headings: headings.map(function(h) { return { title: h.title, specs: h.specs, verdict: h.verdict, updates: h.updates, open: h.open } }),
        rows: all.filter(function(o) { return o.result !== undefined && o.cells !== undefined }).map(function(o) { return o.result.id }) }))
      Qt.quit()
    }
  }
}
"""


def play(qml, report, extra=None):
    """Run a QML script against PanelBody with Omarchy's components; its SEEN value."""
    with tempfile.TemporaryDirectory() as work:
        for item in os.listdir(SHELL_DIR):
            if item != "shell.qml":
                os.symlink(os.path.join(SHELL_DIR, item), os.path.join(work, item))
        with open(os.path.join(work, "shell.qml"), "w") as f:
            f.write(qml.replace("@BODY@", json.dumps("file://" + os.path.join(REPO, "qml", "PanelBody.qml")))
                    .replace("@REPORT@", json.dumps(report)).replace("@EXTRA@", json.dumps(extra or {})))
        env = dict(os.environ, QT_QPA_PLATFORM="offscreen", QT_QUICK_BACKEND="software", QT_QPA_PLATFORMTHEME="")
        done = subprocess.run(["timeout", "20", "quickshell", "-p", work, "--no-color"],
                              capture_output=True, text=True, env=env)
    log = done.stdout + done.stderr
    lines = [x.split("SEEN ", 1)[1] for x in log.splitlines() if "SEEN " in x]
    if not lines:
        raise AssertionError(log)
    return json.loads(lines[0])


def check_row(rid, status="info"):
    return {"id": rid, "category": rid.split(".")[0], "title": rid, "status": status, "measured": "x",
            "expected": "y", "why": "Because.", "fix": None, "note": None, "action": "confirm"}


@unittest.skipUnless(shutil.which("quickshell") and os.path.isdir(SHELL_DIR), "needs Omarchy's shell")
class PanelBodyTests(unittest.TestCase):
    def test_a_resting_pointer_does_not_steal_the_keyboard_cursor(self):
        rows = [check_row(f"cpu.r{i}") for i in range(30)]
        report = {"results": rows, "summary": {"warn": 0, "fail": 0}, "inventory": []}
        got = play(QML, report)
        hovered, after_keys, after_pointer = (int(x.rsplit("r", 1)[1]) if x else None for x in got["seen"])
        self.assertIsNotNone(hovered, "moving the pointer picks the row under it")
        self.assertEqual(after_keys, hovered + 12)
        self.assertEqual(got["asked"], [[f"cpu.r{hovered + 12}", False]])
        self.assertNotEqual(after_pointer, after_keys, "a pointer that moves takes over again")

    def test_the_change_log_opens_from_the_line_and_the_key(self):
        rows = [check_row("memory.a", "pass"), check_row("cpu.b", "pass")]
        boots = [{"at": "2026-12-20T08:00:00+00:00", "kernel": "7", "gpu_driver": "590", "first": False, "cause": ["<b>x</b>"],
                  "changes": [{"label": "Drive", "from": None, "to": "X", "state": None}]},
                 {"at": "nonsense", "first": True, "changes": [], "cause": []}]
        got = play(LOG, {"results": rows, "summary": {"warn": 0, "fail": 0}, "inventory": [], "boots": boots})
        self.assertEqual(got, [["", 2, 0], ["changes", 2, 0], ["changes", 2, 0], ["", 2, 0], ["changes", 2, 0],
                               ["", 2, 0], ["", 2, 0]])

    def test_tiles_open_and_escape_goes_back_before_closing(self):
        rows = [check_row("memory.a", "pass"), check_row("cpu.b", "pass"), check_row("cpu.c", "warn")]
        got = play(NAVIGATE, {"results": rows, "summary": {"warn": 1, "fail": 0}, "inventory": []})
        self.assertEqual(got, [["", 1, "", 0], ["cpu", 1, "cpu.c", 0], ["", 1, "", 0],
                               ["", 1, "", 0], ["", 1, "", 1]])


def card_report(**part):
    """A graphics page with one card: two rows of its own, its firmware, and a row about no one part."""
    rows = [dict(check_row("gpu.rebar", "pass"), title="Resizable BAR", short="Resizable BAR", action=None),
            dict(check_row("gpu.power_limit", "pass"), title="Graphics card power limit", short="Power limit", action=None),
            dict(check_row("firmware.vbios:x", "info"), title="Card (on the card)", short="Firmware (on the card)",
                 brief="Update available", action=None),
            dict(check_row("gpu.driver"), title="Graphics driver", action=None)]
    card = {"kind": "gpu", "name": "Chip", "detail": "", "profile": "Chip profile", "checks": ["gpu.rebar"],
            "page": "gpu", "title": "Gigabyte Card", "specs": ["Chip", "24 GB", "PCIe 4.0 ×16"],
            "rows": ["gpu.rebar", "gpu.power_limit", "firmware.vbios:x"], "verdict": {"state": "right", "count": 0},
            "updates": 1, **part}
    return {"results": rows, "summary": {"warn": 0, "fail": 0}, "inventory": [card]}


@unittest.skipUnless(shutil.which("quickshell") and os.path.isdir(SHELL_DIR), "needs Omarchy's shell")
class HeadingTests(unittest.TestCase):
    """A part's page opens with what the part is, then how it runs."""
    def test_a_part_page_opens_with_the_parts_heading(self):
        got = play(HEADINGS, card_report(), {"page": "gpu"})
        self.assertEqual(got["headings"], [{"title": "Gigabyte Card", "specs": "Chip · 24 GB · PCIe 4.0 ×16",
                                            "verdict": "✓ Running right", "updates": "1 update available", "open": False}])
        self.assertEqual(got["rows"], ["gpu.rebar", "gpu.power_limit", "firmware.vbios:x", "gpu.driver"])

    def test_the_keyboard_reaches_the_heading_then_its_rows(self):
        got = play(HEADINGS, card_report(), {"page": "gpu"})
        self.assertEqual(got["visited"][:5], ["heading:0", "gpu.rebar", "gpu.power_limit", "firmware.vbios:x", "gpu.driver"])
        self.assertEqual(got["visited"][5:], ["gpu.driver"] * 3)

    def test_rows_under_a_heading_do_not_say_the_part_again(self):
        texts = play(HEADINGS, card_report(), {"page": "gpu"})["texts"]
        self.assertIn("Power limit", texts)
        self.assertIn("Firmware (on the card)", texts)
        self.assertNotIn("Graphics card power limit", texts)
        self.assertEqual([t for t in texts if t in ("Check", "Now", "Should be")], ["Check", "Now", "Should be"])
        self.assertNotIn("Measured", texts)
        self.assertEqual([t for t in texts if "Rated specs" in t], [])      # the heading says it when opened

    def test_an_opened_heading_says_where_its_ratings_come_from(self):
        got = play(HEADINGS, card_report(), {"page": "gpu", "open": True})
        self.assertIs(got["headings"][0]["open"], True)
        self.assertIn("Rated specs: Chip profile", got["texts"])

    def test_an_opened_heading_says_what_its_own_check_found(self):
        report = card_report(heading="gpu.cores")
        report["results"].append(dict(check_row("gpu.cores"), title="Graphics cores", measured="8 cores, serial X1",
                                      expected="7 or 8 cores", why="How many are switched on.", note="Only here.",
                                      in_heading=True, action=None))
        got = play(HEADINGS, report, {"page": "gpu", "open": True})
        for line in ("8 cores, serial X1", "Rated: 7 or 8 cores", "How many are switched on.", "Note: Only here."):
            self.assertIn(line, got["texts"])
        self.assertNotIn("gpu.cores", got["rows"])
        closed = play(HEADINGS, report, {"page": "gpu"})["texts"]
        self.assertNotIn("8 cores, serial X1", closed)

    def test_devices_shows_hubs_only_when_asked(self):
        rows = [dict(check_row("devices.usb:1"), action=None), dict(check_row("devices.usb:2"), fold="hubs", action=None),
                dict(check_row("devices.usb:3"), fold="hubs", action=None)]
        report = {"results": rows, "summary": {"warn": 0, "fail": 0}, "inventory": []}
        got = play(HEADINGS, report, {"page": "devices"})
        self.assertEqual(got["rows"], ["devices.usb:1", "devices.fold"])
        self.assertIn("2 USB hubs and dock chips", got["texts"])
        self.assertEqual(got["visited"][:3], ["devices.usb:1", "devices.fold", "devices.fold"])
        opened = play(HEADINGS, report, {"page": "devices", "activate": "devices.fold"})
        self.assertEqual(opened["rows"], ["devices.usb:1", "devices.fold", "devices.usb:2", "devices.usb:3"])

    def test_a_report_from_before_headings_draws_the_page_as_it_was(self):
        old = card_report()
        for key in ("page", "title", "specs", "rows", "verdict", "updates"):
            del old["inventory"][0][key]
        old["results"] = [r for r in old["results"] if r["category"] == "gpu"]
        got = play(HEADINGS, old, {"page": "gpu"})
        self.assertEqual((got["headings"], got["page"]), ([], "gpu"))
        self.assertEqual(got["visited"][:3], ["gpu.rebar", "gpu.power_limit", "gpu.driver"])
        self.assertIn("Graphics card power limit", got["texts"])
        self.assertIn("Measured", got["texts"])

    def test_a_part_with_no_rows_still_shows(self):
        bare = card_report(rows=[], verdict={"state": None, "count": 0}, updates=0)
        bare["results"] = []
        got = play(HEADINGS, bare, {"page": "gpu"})
        self.assertEqual((got["page"], [h["title"] for h in got["headings"]], got["headings"][0]["verdict"]),
                         ("gpu", ["Gigabyte Card"], ""))


OVERFLOW = """
import QtQuick
import Quickshell
ShellRoot {
  id: root
  property var problems: []
  property var body: null
  property int index: -1
  readonly property var pages: body ? body.tiles.map(function(t) { return t.key }) : []
  FloatingWindow {
    implicitWidth: 620; implicitHeight: 4000
    Item { id: host; anchors.fill: parent }
  }
  function walk(item, out) {
    for (var i = 0; i < item.children.length; i++) { out.push(item.children[i]); walk(item.children[i], out) }
    return out
  }
  function rect(item, ref) { var p = item.mapToItem(ref, 0, 0); return { x: p.x, y: p.y, w: item.width, h: item.height } }
  function shown(item) { for (var i = item; i; i = i.parent) if (!i.visible) return false; return item.width > 0 && item.height > 0 }
  function inspect(page) {
    var all = walk(body, [])
    var rows = all.filter(function(o) { return o.result !== undefined && o.cells !== undefined })
    rows.forEach(function(row) {
      var name = page + "/" + row.result.id
      var items = walk(row, []).filter(shown)
      var texts = items.filter(function(o) { return o.wrapMode !== undefined && o.text })
      var lines = items.filter(function(o) { return o.color !== undefined && o.width === 1 && o.height > 2 && o.wrapMode === undefined })
      texts.forEach(function(t) {
        if (t.contentWidth > t.width + 1) problems.push(name + ": text wider than its cell: " + t.text)
        var a = rect(t, row)
        lines.forEach(function(l) {
          var b = rect(l, row)
          if (b.x > a.x && b.x < a.x + Math.min(a.w, t.contentWidth) && b.y < a.y + a.h && a.y < b.y + b.h)
            problems.push(name + ": a column line crosses: " + t.text)
        })
      })
    })
  }
  Timer {
    interval: 150; repeat: true; running: true
    onTriggered: {
      if (!root.body) {
        root.body = Qt.createComponent(@BODY@).createObject(host, Object.assign({ report: @REPORT@ }, @EXTRA@))
        root.body.anchors.fill = host
        return
      }
      if (root.index >= 0) root.inspect(root.pages[root.index])
      root.index++
      if (root.index >= root.pages.length) {
        console.log("SEEN " + JSON.stringify({ pages: root.pages, problems: root.problems }))
        Qt.quit()
        return
      }
      var open = {}
      root.body.report.results.forEach(function(r) { open[r.id] = true })
      root.body.openPart = root.pages[root.index]
      root.body.toggledRows = open
    }
  }
}
"""


@unittest.skipUnless(shutil.which("quickshell") and os.path.isdir(SHELL_DIR), "needs Omarchy's shell")
class OverflowTests(unittest.TestCase):
    def test_no_text_runs_past_its_column_on_any_page(self):
        out = subprocess.run([os.path.join(REPO, "bin", "onspec"), "check", "--json", "--fixture",
                              os.path.join(REPO, "tests", "fixtures", "rog-strix-b550-i")], capture_output=True, text=True)
        got = play(OVERFLOW, json.loads(out.stdout))
        self.assertGreaterEqual(len(got["pages"]), 8, got["pages"])
        self.assertEqual(got["problems"], [])


ROW_PARTS = """
import QtQuick
import Quickshell
ShellRoot {
  id: root
  property var body: null
  FloatingWindow {
    implicitWidth: 620; implicitHeight: 1200
    Item { id: host; anchors.fill: parent }
  }
  function walk(item, out) {
    for (var i = 0; i < item.children.length; i++) { out.push(item.children[i]); walk(item.children[i], out) }
    return out
  }
  function shown(item) { for (var i = item; i; i = i.parent) if (!i.visible) return false; return item.width > 0 && item.height > 0 }
  function texts(item) { return walk(item, []).filter(shown).filter(function(o) { return o.wrapMode !== undefined && o.text }).map(function(o) { return o.text }) }
  Timer {
    interval: 200; repeat: true; running: true
    onTriggered: {
      if (!root.body) {
        root.body = Qt.createComponent(@BODY@).createObject(host, { report: @REPORT@, openPart: "network" })
        root.body.anchors.fill = host
        return
      }
      var all = walk(root.body, [])
      var rows = {}, inRows = {}
      all.filter(function(o) { return o.result !== undefined && o.cells !== undefined && shown(o) }).forEach(function(row) {
        rows[row.result.id] = texts(row)
        texts(row).forEach(function(t) { inRows[t] = true })
      })
      var above = texts(root.body).filter(function(t) { return !inRows[t] })
      console.log("SEEN " + JSON.stringify({ rows: rows, above: above }))
      Qt.quit()
    }
  }
}
"""


@unittest.skipUnless(shutil.which("quickshell") and os.path.isdir(SHELL_DIR), "needs Omarchy's shell")
class RowPartTests(unittest.TestCase):
    def test_each_network_device_is_named_on_its_own_row(self):
        wifi = {"kind": "network", "name": "Intel Wi-Fi 6E AX211", "detail": "Wi-Fi, wlp0s20f3",
                "profile": "Intel Wi-Fi 6E AX211", "check": "network.wifi:wlp0s20f3"}
        wired = {"kind": "network", "name": "Wired network adapter (thunderbolt-net)", "detail": "Wired network, thunderbolt0",
                 "profile": None, "check": "network.wired:thunderbolt0"}
        rows = [check_row("network.wired:thunderbolt0"), check_row("network.wifi:wlp0s20f3")]
        got = play(ROW_PARTS, {"results": rows, "summary": {"warn": 0, "fail": 0}, "inventory": [wired, wifi]})
        self.assertIn("Intel Wi-Fi 6E AX211", got["rows"]["network.wifi:wlp0s20f3"])
        self.assertIn("Rated specs: Intel Wi-Fi 6E AX211", got["rows"]["network.wifi:wlp0s20f3"])
        self.assertIn("Wired network adapter (thunderbolt-net)", got["rows"]["network.wired:thunderbolt0"])
        self.assertIn("No rated specs for this part yet", got["rows"]["network.wired:thunderbolt0"])
        self.assertFalse([t for t in got["above"] if "AX211" in t or "thunderbolt-net" in t or "rated specs" in t.lower()],
                         got["above"])


BANNER = """
import QtQuick
import Quickshell
import qs.Commons
ShellRoot {
  id: root
  property var body: null
  FloatingWindow {
    implicitWidth: 620; implicitHeight: 900
    Item { id: host; anchors.fill: parent }
  }
  function walk(item, out) {
    for (var i = 0; i < item.children.length; i++) { out.push(item.children[i]); walk(item.children[i], out) }
    return out
  }
  function shown(item) { for (var i = item; i; i = i.parent) if (!i.visible) return false; return item.width > 0 }
  Timer {
    interval: 300; repeat: true; running: true
    onTriggered: {
      if (!root.body) {
        root.body = Qt.createComponent(@BODY@).createObject(host, Object.assign({ report: @REPORT@ }, @EXTRA@))
        root.body.anchors.fill = host
        return
      }
      var all = walk(root.body, []).filter(shown)
      var top = function(o) { return o.mapToItem(root.body, 0, 0).y < 220 }
      var lines = {}, clipped = [], places = {}
      all.filter(top).forEach(function(o) {
        if (o.lineCount === undefined || !o.text) return
        lines[o.text] = o.lineCount
        var at = o.mapToItem(root.body, 0, 0)
        places[o.text] = { x: Math.round(at.x), y: Math.round(at.y), right: Math.round(at.x + o.contentWidth),
                           width: Math.round(root.body.width) }
        if (o.contentWidth > o.width + 1) clipped.push(o.text)
      })
      var buttons = all.filter(function(o) { return o.tooltipText !== undefined && o.text && o.iconText }).filter(top)
      var outside = buttons
        .filter(function(b) { var p = b.mapToItem(root.body, 0, 0); return p.x < 0 || p.x + b.width > root.body.width + 1 })
        .map(function(b) { return b.text })
      var rows = {}
      buttons.forEach(function(b) { rows[Math.round(b.mapToItem(root.body, 0, 0).y)] = true })
      console.log("SEEN " + JSON.stringify({ lines: lines, clipped: clipped, outside: outside, places: places,
                                             buttons: buttons.map(function(b) { return b.text }),
                                             widths: buttons.map(function(b) { return Math.round(b.width) }),
                                             rows: Object.keys(rows).length }))
      Qt.quit()
    }
  }
}
"""

SENTENCE = "Everything checked runs the way its makers rated it."


def desktop(**change):
    out = subprocess.run([os.path.join(REPO, "bin", "onspec"), "check", "--json", "--fixture",
                          os.path.join(REPO, "tests", "fixtures", "rog-strix-b550-i")], capture_output=True, text=True)
    report = json.loads(out.stdout)
    report.update(change)
    return report


@unittest.skipUnless(shutil.which("quickshell") and os.path.isdir(SHELL_DIR), "needs Omarchy's shell")
class BannerTests(unittest.TestCase):
    def test_verdict_on_top_and_equal_buttons_in_one_row(self):
        got = play(BANNER, desktop(setup=[]))
        self.assertEqual(got["lines"].get("OnSpec"), 1, got)
        self.assertEqual(got["lines"].get(SENTENCE), 1, got)           # the sentence has the full width
        self.assertEqual(got["buttons"], ["Share Spec", "Re-check"], got)
        self.assertEqual(got["rows"], 1, got)
        self.assertEqual(len(set(got["widths"])), 1, got)               # every button the same size
        # how many depends on the makers' newest versions, which the daily watch raises by itself
        self.assertTrue(any(re.fullmatch(r"[1-9][0-9]* Needs? Maker's Tool", line) for line in got["lines"]), got)
        self.assertEqual(got["clipped"], [], got)
        self.assertEqual(got["outside"], [], got)

    def test_the_version_sits_in_the_top_right(self):
        got = play(BANNER, desktop(setup=[], onspec_version="9.8.7"))
        version, title = got["places"].get("v9.8.7"), got["places"]["OnSpec"]
        self.assertIsNotNone(version, got["places"])
        self.assertGreater(version["right"], version["width"] * 0.85, version)     # at the right edge
        self.assertLess(version["y"], title["y"] + 20, (version, title))            # level with the title
        self.assertEqual(got["clipped"], [], got)

    def test_four_buttons_stay_equal_and_inside(self):
        report = desktop(setup=["ethtool", "ZenSMU"])
        next(r for r in report["results"] if r["id"] == "firmware.storage:nvme0").update(
            status="info", brief="Update available", expected="9B2QJXD7", action="update-firmware")
        got = play(BANNER, report)
        self.assertIn("Update All", got["buttons"], got)
        self.assertEqual(len(got["buttons"]), 4, got)
        self.assertEqual(len(set(got["widths"])), 1, got)
        self.assertEqual(got["clipped"], [], got)
        self.assertEqual(got["outside"], [], got)

    def test_nothing_left_to_do_says_so(self):
        report = desktop(setup=[])
        for r in report["results"]:
            if r.get("brief") == "Update available" or r.get("status") == "cant_verify":
                r.update(brief="Up to date", status="pass", action=None)
        got = play(BANNER, report)
        self.assertIn("YOU ARE UP TO DATE!", got["lines"], got)
        self.assertEqual(got["buttons"], ["Share Spec", "Re-check"], got)
        self.assertEqual(len(set(got["widths"])), 1, got)


PLANS = BANNER.replace("var top = function(o) { return o.mapToItem(root.body, 0, 0).y < 220 }",
                       "var top = function(o) { return true }") \
              .replace("return o.tooltipText !== undefined && o.text && o.iconText",
                       "return o.tooltipText !== undefined && o.text")


@unittest.skipUnless(shutil.which("quickshell") and os.path.isdir(SHELL_DIR), "needs Omarchy's shell")
class PlanCardTests(unittest.TestCase):
    """Fix With Agent: the agent finds the update; the person updates the part; OnSpec notices and
    the person shares how. The panel never runs anything the agent wrote."""
    WAITING = {"id": "0123456789ab", "part": "Arturia KeyStep", "state": "waiting", "version": "1.1.0.28",
               "before": "1.0.1", "after": "", "url": "https://www.arturia.com/support/keystep"}
    UPDATED = {"id": "ba9876543210", "part": "Anker 575 dock", "state": "updated", "version": "A83C3",
               "before": "A83C1", "after": "A83C3", "url": "https://www.anker.com/update"}

    def test_found_and_updated_cards(self):
        got = play(PLANS, desktop(setup=[], plans=[self.WAITING, self.UPDATED]))
        for text in ("Your agent found the update: Arturia KeyStep", "You updated it: Anker 575 dock"):
            self.assertIn(text, got["lines"], got)
        self.assertTrue(any("1.0.1 → 1.1.0.28, from www.arturia.com" in t for t in got["lines"]), got)
        self.assertTrue(any("A83C1 → A83C3" in t for t in got["lines"]), got)
        self.assertEqual(got["buttons"].count("Share how"), 1, got)
        self.assertEqual(got["buttons"].count("Forget it"), 2, got)
        self.assertEqual(got["outside"], [], got)

    def test_a_part_onspec_cannot_read_says_so(self):
        got = play(PLANS, desktop(setup=[], plans=[dict(self.WAITING, before="")]))
        self.assertTrue(any("can't read this part's version" in t for t in got["lines"]), got)
        self.assertFalse(any("notices by itself" in t for t in got["lines"]), got)

    def test_no_plans_no_cards(self):
        got = play(PLANS, desktop(setup=[], plans=[]))
        self.assertNotIn("Share how", got["buttons"], got)
        self.assertNotIn("Forget it", got["buttons"], got)

    def test_the_share_page_shows_the_exact_update_report(self):
        lines = [f"line {i}: step text" for i in range(14)] + ["long " + "x" * 300]
        share = {"id": "ba9876543210", "title": "Update source: Anker 575 dock", "body": "\n".join(lines),
                 "via": "gh", "token": "a" * 64}
        got = play(PLANS, desktop(setup=[]), {"openPart": "share", "shareKind": "update", "shareState": "ready",
                                             "share": share})
        self.assertIn("Update source: Anker 575 dock", got["lines"], got)
        shown = "\n".join(got["lines"])
        for line in lines:
            self.assertIn(line, shown)
        self.assertIn("Send", got["buttons"], got)
        self.assertNotIn("Anything look wrong? (optional)", got["lines"], got)
        self.assertIn("Share how you updated it", got["lines"], got)
        self.assertEqual(got["outside"], [], got)
        self.assertEqual(got["clipped"], [], got)
