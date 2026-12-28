# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The standard in docs/panels.md, held against every saved computer."""
import glob
import io
import json
import os
import re
import tempfile
import tomllib
import unittest
from contextlib import redirect_stdout
from unittest import mock

from onspec.checks import firmware
from onspec.checks.base import is_version
from onspec.cli import main
from onspec.detect.apple_gpu import HEAD, parse
from onspec.detect.gpu import APPLE_CHIPS
from onspec.model import Cpu, Dimm, Display, Hardware, Nic
from onspec.profiles import ProfileSet, load_profiles
from onspec.snapshot import minimise_commands
from tests import REPO

FIXTURES = sorted(os.path.dirname(p) for p in glob.glob(os.path.join(REPO, "tests", "fixtures", "*", "meta.json")))
NEEDED = {"memory.modules", "memory.swap", "cpu.cores", "platform.uefi",
          "platform.secure_boot", "platform.tpm", "platform.virtualization", "platform.iommu",
          "firmware.bios", "firmware.wifi"}


def report(fixture):
    out = io.StringIO()
    with redirect_stdout(out), mock.patch.dict(os.environ, {"XDG_STATE_HOME": tempfile.mkdtemp(),
                                                            "ONSPEC_DATABASE": "off"}):
        main(["check", "--json", "--fixture", fixture])
    return json.loads(out.getvalue())


class EveryPageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reports = {os.path.basename(f): report(f) for f in FIXTURES}

    def rows(self):
        for name, r in self.reports.items():
            for row in r["results"]:
                if row["status"] != "not_applicable":
                    yield name, row

    def test_there_are_computers_to_check(self):
        self.assertGreaterEqual(len(self.reports), 3)

    def test_nothing_measured_is_unknown_or_blank(self):
        bad = [(n, r["id"], r["measured"]) for n, r in self.rows()
               if not r["measured"] or re.search(r"\bunknown\b", r["measured"], re.I)]
        self.assertEqual(bad, [])

    def test_nothing_says_linux_cannot_read_it(self):
        said = re.compile(r"not readable on Linux|Linux (can't|cannot|can not) read", re.I)
        self.assertEqual([(n, r["id"]) for n, r in self.rows()
                          if said.search(" ".join(str(r[k]) for k in ("measured", "why", "note", "fix")))], [])

    def test_what_every_page_needs_is_there(self):
        for name, r in self.reports.items():
            shown = {row["id"] for row in r["results"] if row["status"] != "not_applicable"}
            self.assertEqual(NEEDED - shown, set(), name)
            if name != "x1c10dock":        # saved before snapshots kept the graphics driver
                self.assertTrue(any(i.startswith("gpu.driver") for i in shown), name)
            self.assertTrue(any(i.startswith("firmware.storage:") for i in shown), name)
            self.assertTrue(any(i.startswith("storage.health:") for i in shown), name)

    def parts(self):
        for name, r in self.reports.items():
            for part in r["inventory"]:
                yield name, part, {row["id"]: row for row in r["results"]}

    def test_every_part_says_what_it_is(self):
        pages = {"memory", "cpu", "gpu", "battery", "storage", "display", "platform", "network", "sound"}
        for name, part, _ in self.parts():
            self.assertIn(part.get("page"), pages, (name, part["kind"], part["name"]))
            if not part.get("all"):
                self.assertTrue(part["title"].strip(), (name, part))
            self.assertLessEqual(len(part["specs"]), 5, (name, part["title"]))
            for text in [part["title"]] + part["specs"]:
                self.assertNotRegex(text, r"(?i)\bunknown\b|\?|\bNone\b", (name, part["title"]))

    def test_a_parts_rows_are_real_and_its_alone(self):
        for name, r in self.reports.items():
            shown = {row["id"] for row in r["results"] if row["status"] != "not_applicable" and not row["quiet"]}
            listed = [i for part in r["inventory"] for i in part["rows"]]
            self.assertEqual(sorted(listed), sorted(set(listed)), name)
            self.assertEqual(set(listed) - shown, set(), name)

    def test_every_row_of_a_paged_part_is_under_a_heading_or_said_by_one(self):
        for name, r in self.reports.items():
            listed = {i for part in r["inventory"] for i in part["rows"] + [part.get("heading")]}
            pages = {part["page"] for part in r["inventory"]}
            loose = [row["id"] for row in r["results"] if row["category"] in pages and row["id"] not in listed
                     and row["status"] != "not_applicable" and not row["quiet"]]
            self.assertEqual(loose, [], name)

    def test_a_verdict_never_says_more_than_its_rows(self):
        from onspec.pages import ASKS
        for name, part, rows in self.parts():
            own = [rows[i] for i in part["rows"]]
            state = part["verdict"]["state"]
            trouble = [r["id"] for r in own if r["status"] in ("warn", "fail")
                       or (r["status"] == "cant_verify" and (r["action"] in ASKS or r["performance"] == "unread"))
                       or r["performance"] == "below"]
            if state == "right":
                self.assertEqual(trouble, [], (name, part["title"]))
                self.assertTrue(any(r["performance"] == "met" for r in own), (name, part["title"]))
            if any(r["status"] in ("warn", "fail") for r in own):
                self.assertEqual(state, "fix", (name, part["title"]))

    def test_firmware_alone_never_makes_a_part_run_right(self):
        for name, part, rows in self.parts():
            if all(i.startswith("firmware.") for i in part["rows"]):
                self.assertIsNone(part["verdict"]["state"], (name, part["title"]))

    def test_firmware_is_last_under_a_part_unless_it_needs_fixing(self):
        for name, part, rows in self.parts():
            calm = [i.startswith("firmware.") for i in part["rows"] if rows[i]["status"] not in ("warn", "fail")]
            self.assertEqual(calm, sorted(calm), (name, part["title"], part["rows"]))

    def test_no_heading_holds_a_serial_number(self):
        from onspec.probe import Probe
        from onspec.sanitize import collect_secrets
        for fixture in FIXTURES:
            name = os.path.basename(fixture)
            probe = Probe(root=os.path.join(fixture, "fs"), commands_dir=os.path.join(fixture, "cmd"))
            secrets = [s for s in collect_secrets(probe) if s]
            said = json.dumps([[p["title"], p["specs"]] for p in self.reports[name]["inventory"]]
                              + [r["short"] for r in self.reports[name]["results"]])
            self.assertEqual([s for s in secrets if s in said], [], name)

    def test_every_computer_has_an_errors_page_that_says_what_was_looked_for(self):
        for name, r in self.reports.items():
            rows = [x for x in r["results"] if x["category"] == "errors"]
            self.assertGreaterEqual(len(rows), 4, name)
            self.assertFalse(any(x["quiet"] for x in rows), name)
            self.assertTrue(all(x["measured"] for x in rows), name)
            self.assertFalse(any(x["id"] == "platform.errors" for x in r["results"]), name)
            from onspec.render import render_text
            self.assertIn("Errors", render_text(r, 100).splitlines(), name)

    def test_a_row_is_quiet_only_when_nothing_is_wrong(self):
        quiet = [(n, r["id"], r["status"]) for n, r in self.rows() if r["quiet"]]
        self.assertTrue(quiet)
        self.assertEqual([q for q in quiet if q[1] not in ("platform.drivers",) or q[2] != "pass"], [])

    def test_a_quiet_row_is_not_printed_until_there_is_something_to_say(self):
        from onspec.render import render_text
        r = json.loads(json.dumps(next(iter(self.reports.values()))))
        self.assertNotIn("Devices without a driver", render_text(r, 100))
        next(x for x in r["results"] if x["id"] == "platform.drivers")["quiet"] = False
        self.assertIn("Devices without a driver", render_text(r, 100))

    def test_a_warning_says_what_to_do(self):
        self.assertEqual([(n, r["id"]) for n, r in self.rows() if r["status"] in ("warn", "fail") and not r["fix"]], [])


class NoUnknownFirmwareTests(unittest.TestCase):
    def test_a_computer_that_reads_nothing_still_says_why(self):
        hw = Hardware(cpu=Cpu(vendor="AuthenticAMD", name="CPU"), displays=[Display("DP-1", model="Monitor")],
                      nics=[Nic("wlan0", "wifi", "pci"), Nic("eth0", "wired", "pci"), Nic("wwan0", "wwan", "pci"),
                            Nic("eth1", "wired", "usb", ethtool_read=True)])
        rows = [r for r in firmware.checks(hw, ProfileSet([]), {}) if r.status != "not_applicable"]
        self.assertGreaterEqual(len(rows), 5)
        for r in rows:
            self.assertTrue(r.measured and "unknown" not in r.measured, r.id)
            self.assertFalse(is_version(r.measured), r.id)        # a reason is never taken for a version


class AppleChipTests(unittest.TestCase):
    """Every M-series chip Linux names has a profile with Apple's own numbers."""

    @classmethod
    def setUpClass(cls):
        cls.profiles = ProfileSet(load_profiles(os.path.join(REPO, "profiles")))

    def test_each_chip_is_found_by_its_number(self):
        for code, name in APPLE_CHIPS.items():
            p = self.profiles.for_cpu(Cpu(vendor="Apple", family=8, model=None, soc=int(code[1:], 16)))
            self.assertIsNotNone(p, code)
            self.assertEqual(p.name, f"Apple {name}")
            self.assertTrue({"cores", "gpu_cores", "neural_cores", "memory_gb"} <= set(p.facts), name)

    def test_the_chips_number_comes_before_its_cores(self):
        ultra = Cpu(vendor="Apple", family=8, model=0x28, soc=0x6002)       # its cores say M1 Max
        self.assertEqual(self.profiles.for_cpu(ultra).name, "Apple M1 Ultra")

    def test_every_number_is_from_apples_own_pages(self):
        for path in glob.glob(os.path.join(REPO, "profiles", "cpu", "apple", "*.toml")):
            with open(path, "rb") as f:
                for key, fact in tomllib.load(f)["facts"].items():
                    self.assertRegex(fact["source"], r"^https://(support|www)\.apple\.com/", f"{path} {key}")


class AppleGraphicsTests(unittest.TestCase):
    def answer(self, *masks, variant="G"):
        import struct
        return (struct.pack(HEAD, 0, 13, ord(variant), 0x11, 0x8103, 1, len(masks), 8, 1278000)
                + struct.pack(f"<{len(masks)}Q", *masks)).ljust(1024, b"\0")

    def test_switched_on_cores_are_counted(self):
        self.assertEqual(parse(self.answer(0xFF)), {"cores": 8, "generation": "G13G", "max_mhz": 1278})
        self.assertEqual(parse(self.answer(0x7F))["cores"], 7)
        self.assertEqual(parse(self.answer(0xFF, 0xFF, 0x3F, 0xFF, variant="C"))["cores"], 30)

    def test_an_answer_that_makes_no_sense_is_none(self):
        self.assertIsNone(parse(bytes(1024)))
        self.assertIsNone(parse(self.answer(0)))


class SerialNumberTests(unittest.TestCase):
    TEXT = ("E: MEMORY_DEVICE_0_SIZE=1024\nE: MEMORY_DEVICE_0_MANUFACTURER=Corsair\n"
            "E: MEMORY_DEVICE_0_SERIAL_NUMBER=%s\n")

    def dimm(self, serial):
        from onspec.detect.memory import detect_dimms
        return detect_dimms(mock.Mock(run=lambda key: self.TEXT % serial))[0]

    def test_a_real_one_is_shown_and_a_placeholder_is_not(self):
        self.assertEqual(self.dimm("1A2B3C4D").serial, "1A2B3C4D")
        for filler in ("00000000", "0x00000000", "Not Specified", "FFFFFFFF"):
            self.assertIsNone(self.dimm(filler).serial)

    def test_a_snapshot_never_holds_one(self):
        kept = minimise_commands({"udevadm-dmi.txt": self.TEXT % "1A2B3C4D"})["udevadm-dmi.txt"]
        self.assertIn("Corsair", kept)
        self.assertNotIn("1A2B3C4D", kept)

    def test_the_row_says_it_stays_here(self):
        from onspec.checks import memory
        hw = Hardware(dimms=[Dimm(size_bytes=2**34, manufacturer="Corsair", type="DDR4", serial="1A2B3C4D")])
        row = memory._installed(hw, ProfileSet([]))
        self.assertEqual(row.measured, "Corsair DDR4 16 GB, serial 1A2B3C4D")
        self.assertIn("never shares", row.note)
