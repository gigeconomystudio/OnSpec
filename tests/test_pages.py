# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A part's page: its verdict, the order of its rows, and the block for what's about all of them."""
import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from onspec.checks.base import result
from onspec.cli import main
from onspec.model import Status
from onspec.pages import finish, order, updates, verdict
from onspec.performance import judge
from tests import REPO

DESKTOP = os.path.join(REPO, "tests", "fixtures", "rog-strix-b550-i")


def rows(*made):
    out = list(made)
    judge(out)
    return out


def said(*made):
    return verdict(rows(*made))


PASS = result("gpu.rebar", "Resizable BAR", Status.PASS)
FIRMWARE = result("firmware.vbios:x", "Card (on the card)", Status.PASS, brief="Up to date")


class VerdictTests(unittest.TestCase):
    def test_something_failing_or_warning_is_to_fix(self):
        got = said(PASS, result("gpu.pcie_link", "t", Status.WARN), result("storage.health:a", "t", Status.FAIL))
        self.assertEqual(got, {"state": "fix", "count": 2})

    def test_what_only_the_person_can_settle_is_to_check(self):
        got = said(PASS, result("memory.fclk", "t", Status.CANT_VERIFY, action="setup"),
                   result("display.checklist:a", "t", Status.CANT_VERIFY, action="confirm"))
        self.assertEqual(got, {"state": "check", "count": 2})

    def test_a_part_running_under_its_rating_is_below(self):
        got = said(PASS, result("display.mode:a", "t", Status.INFO, performance="below"))
        self.assertEqual(got, {"state": "below", "count": 1})

    def test_a_reading_not_made_yet_is_not_fully_checked(self):
        self.assertEqual(said(PASS, result("gpu.pcie_link", "t", Status.CANT_VERIFY)), {"state": "unread", "count": 1})

    def test_meeting_every_rating_is_running_right(self):
        self.assertEqual(said(PASS, result("gpu.driver", "t", Status.INFO)), {"state": "right", "count": 0})

    def test_a_part_not_in_use_says_so(self):
        self.assertEqual(said(result("network.wired:a", "t", Status.INFO, performance="unused")),
                         {"state": "unused", "count": 0})

    def test_performance_rows_with_no_rating_have_none_to_compare(self):
        self.assertEqual(said(result("display.mode:a", "t", Status.INFO)), {"state": "unrated", "count": 0})

    def test_no_performance_rows_no_verdict(self):
        self.assertEqual(said(result("gpu.driver", "t", Status.INFO)), {"state": None, "count": 0})
        self.assertEqual(said(), {"state": None, "count": 0})

    def test_firmware_up_to_date_says_nothing_about_performance(self):
        self.assertEqual(said(FIRMWARE), {"state": None, "count": 0})

    def test_an_update_never_changes_the_verdict(self):
        update = result("firmware.vbios:x", "t", Status.INFO, brief="Update available")
        self.assertEqual(said(PASS, update), {"state": "right", "count": 0})
        self.assertEqual(updates(rows(PASS, update, FIRMWARE)), 1)

    def test_firmware_that_fails_is_to_fix(self):
        bad = result("firmware.storage:a", "t", Status.FAIL)
        self.assertEqual(said(PASS, bad), {"state": "fix", "count": 1})
        self.assertEqual(order(rows(PASS, bad))[0], "firmware.storage:a")

    def test_the_first_rule_that_matches_wins(self):
        everything = (result("gpu.pcie_link", "t", Status.WARN), result("memory.fclk", "t", Status.CANT_VERIFY, action="setup"),
                      result("display.mode:a", "t", Status.INFO, performance="below"),
                      result("storage.link:a", "t", Status.CANT_VERIFY), PASS)
        self.assertEqual([said(*everything[i:])["state"] for i in range(5)], ["fix", "check", "below", "unread", "right"])


class OrderTests(unittest.TestCase):
    def test_performance_then_the_rest_then_firmware(self):
        got = order(rows(FIRMWARE, result("gpu.driver", "t", Status.INFO), PASS, result("gpu.pcie_link", "t", Status.WARN)))
        self.assertEqual(got, ["gpu.pcie_link", "gpu.rebar", "gpu.driver", "firmware.vbios:x"])

    def test_what_to_check_comes_before_what_runs_right(self):
        got = order(rows(PASS, result("memory.fclk", "t", Status.CANT_VERIFY, action="setup"),
                         result("storage.health:a", "t", Status.FAIL), result("gpu.pcie_link", "t", Status.WARN)))
        self.assertEqual(got, ["storage.health:a", "gpu.pcie_link", "memory.fclk", "gpu.rebar"])

    def test_rows_of_one_kind_keep_the_order_they_came_in(self):
        a, b, c = (result(f"gpu.{n}", "t", Status.PASS) for n in ("power_limit", "rebar", "pcie_link"))
        self.assertEqual(order(rows(a, b, c)), ["gpu.power_limit", "gpu.rebar", "gpu.pcie_link"])


def drive(n):
    return {"kind": "storage", "name": f"Fast {n}", "page": "storage", "title": f"Fast {n}", "specs": [],
            "rows": [f"storage.link:nvme{n}", f"storage.health:nvme{n}", f"firmware.storage:nvme{n}"]}


def drive_rows(n):
    return [result(f"storage.link:nvme{n}", f"Fast {n}: PCIe link", Status.PASS),
            result(f"storage.health:nvme{n}", f"Fast {n}: health", Status.PASS),
            result(f"firmware.storage:nvme{n}", f"Fast {n}", Status.PASS)]


TRIM = result("storage.trim", "Weekly SSD trimming", Status.WARN)


class FinishTests(unittest.TestCase):
    def test_two_drives_get_a_block_for_what_is_about_both(self):
        results = rows(*drive_rows(0), *drive_rows(1), TRIM, result("storage.other", "t", Status.NA))
        a, b, both = finish([drive(0), drive(1)], results)
        self.assertEqual((both["all"], both["page"], both["kind"], both["rows"]), (True, "storage", "storage", ["storage.trim"]))
        self.assertEqual((both["verdict"], both["title"], both["specs"]), ({"state": "fix", "count": 1}, "", []))
        self.assertEqual(a["verdict"], {"state": "right", "count": 0})
        self.assertNotIn("all", a)

    def test_one_drive_takes_what_no_part_claimed_into_its_own_block(self):
        only, = finish([drive(0)], rows(*drive_rows(0), TRIM))
        self.assertEqual(only["rows"], ["storage.trim", "storage.link:nvme0", "storage.health:nvme0", "firmware.storage:nvme0"])
        self.assertEqual(only["verdict"], {"state": "fix", "count": 1})

    def test_firmware_never_goes_to_the_block_for_all(self):
        stray = result("firmware.storage:nvme7", "Stray", Status.WARN)
        entries = finish([drive(0), drive(1)], rows(*drive_rows(0), *drive_rows(1), stray))
        self.assertEqual(len(entries), 2)

    def test_a_row_the_checks_did_not_make_is_dropped(self):
        only, = finish([drive(0)], rows(*drive_rows(0)[:2]))
        self.assertEqual(only["rows"], ["storage.link:nvme0", "storage.health:nvme0"])

    def test_rows_that_do_not_apply_or_have_nothing_to_report_are_dropped(self):
        results = rows(result("storage.link:nvme0", "Fast 0: PCIe link", Status.NA),
                       result("storage.health:nvme0", "Fast 0: health", Status.PASS, quiet=True),
                       result("firmware.storage:nvme0", "Fast 0", Status.PASS))
        only, = finish([drive(0)], results)
        self.assertEqual((only["rows"], only["verdict"]["state"]), (["firmware.storage:nvme0"], None))

    def test_updates_are_counted_on_the_part(self):
        made = drive_rows(0)
        made[2].status, made[2].brief = Status.INFO, "Update available"
        only, = finish([drive(0)], rows(*made))
        self.assertEqual((only["updates"], only["verdict"]["state"]), (1, "right"))

    def test_rows_drop_the_parts_name_under_its_heading(self):
        results = rows(*drive_rows(0), TRIM)
        finish([drive(0)], results)
        self.assertEqual([r.short for r in results], ["PCIe link", "Health", "Firmware", "Weekly SSD trimming"])

    def test_a_graphics_cards_rows_are_short(self):
        results = rows(result("gpu.pcie_link", "Graphics card PCIe link", Status.PASS),
                       result("gpu.power_limit", "Graphics card power limit", Status.PASS),
                       result("firmware.vbios:x", "Gigabyte Card (on the card)", Status.PASS),
                       result("firmware.gpu_boot:x", "NVIDIA Chip (loaded at boot)", Status.PASS))
        card = {"kind": "gpu", "name": "NVIDIA Chip", "page": "gpu", "title": "Gigabyte Card", "specs": [],
                "rows": [r.id for r in results]}
        finish([card], results)
        self.assertEqual([r.short for r in results],
                         ["PCIe link", "Power limit", "Firmware (on the card)", "Firmware (loaded at boot)"])

    def test_what_the_heading_says_is_not_listed_under_it(self):
        cores = result("cpu.cores", "Processor cores", Status.INFO)
        boost = result("cpu.boost", "CPU boost is on", Status.PASS)
        cpu = {"kind": "cpu", "name": "A processor", "page": "cpu", "title": "A processor", "specs": [],
               "heading": "cpu.cores", "rows": []}
        only, = finish([cpu], rows(cores, boost))
        self.assertEqual((only["rows"], cores.in_heading, boost.in_heading), (["cpu.boost"], True, False))

    def test_a_processors_rows_are_short(self):
        results = rows(result("cpu.boost", "CPU boost is on", Status.PASS),
                       result("cpu.power_limits", "CPU runs at its factory power limits", Status.PASS),
                       result("firmware.cpu", "A processor microcode", Status.PASS))
        cpu = {"kind": "cpu", "name": "A processor", "page": "cpu", "title": "A processor", "specs": [],
               "rows": ["firmware.cpu"]}
        finish([cpu], results)
        self.assertEqual([r.short for r in results], ["Boost is on", "Runs at its factory power limits", "Microcode"])

    def test_a_part_without_a_page_is_left_as_it_was(self):
        cpu = {"kind": "cpu", "name": "A processor", "detail": "", "profile": None}
        self.assertEqual(finish([dict(cpu)], rows(PASS)), [cpu])


class ReportTests(unittest.TestCase):
    def setUp(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch.dict(os.environ, {"XDG_STATE_HOME": tempfile.mkdtemp(),
                                                                "ONSPEC_DATABASE": "off"}):
            main(["check", "--json", "--fixture", DESKTOP])
        self.report = json.loads(out.getvalue())

    def part(self, kind):
        return next(p for p in self.report["inventory"] if p["kind"] == kind)

    def test_the_saved_desktops_graphics_card_runs_right_with_an_update_waiting(self):
        gpu = self.part("gpu")
        self.assertEqual((gpu["verdict"], gpu["updates"]), ({"state": "right", "count": 0}, 1))
        self.assertEqual(gpu["rows"], ["gpu.pcie_link", "gpu.rebar", "gpu.power_limit", "gpu.driver",
                                       "firmware.vbios:0000:08:00.0", "firmware.gpu_boot:0000:08:00.0"])

    def test_the_saved_desktops_drive(self):
        ssd = self.part("storage")
        self.assertEqual((ssd["verdict"], ssd["updates"]), ({"state": "right", "count": 0}, 0))
        self.assertEqual(ssd["rows"], ["storage.link:nvme0", "storage.health:nvme0", "storage.trim", "firmware.storage:nvme0"])
        short = {r["id"]: r["short"] for r in self.report["results"]}
        self.assertEqual((short["storage.link:nvme0"], short["storage.trim"], short["cooling.cpu_temp"]),
                         ("PCIe link", "Weekly SSD trimming", None))


if __name__ == "__main__":
    unittest.main()
