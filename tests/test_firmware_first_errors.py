# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""PCIe errors a workstation's firmware reports itself ("firmware first"): the kernel logs them as
{N}[Hardware Error] blocks, many errors to a block, never as the usual "AER: Corrected error" line.
The fixture is a real boot of a Threadripper PRO workstation with a marginal graphics slot."""
import os
import unittest

from onspec.checks.errors import checks as errors_rows
from onspec.detect import detect_all
from onspec.detect.errors import scrub_kernel_log
from onspec.model import KernelErrors, Status
from onspec.profiles import ProfileSet
from tests import REPO
from tests.helpers import make_probe

with open(os.path.join(REPO, "tests", "fixtures", "firmware-first-pcie.log")) as f:
    TIMED = f.read()
PLAIN = "".join(line.split(" kernel: ", 1)[1] for line in TIMED.splitlines(keepends=True))


def read(plain, timed=None):
    commands = {"kernel-log": plain}
    if timed:
        commands["kernel-log-timed"] = timed
    return detect_all(make_probe(commands=commands))


class FirmwareFirstTests(unittest.TestCase):
    def test_each_error_in_a_block_is_counted(self):
        errors = read(PLAIN).errors
        self.assertEqual(errors, KernelErrors(pcie_corrected=5))      # four in block 1, one of block 2: no machine check

    def test_each_is_an_event_with_its_time_and_the_device_it_names(self):
        events = read(PLAIN, TIMED).errors.events
        self.assertEqual([e["kind"] for e in events], ["pcie_corrected"] * 5)
        self.assertEqual(events[0]["at"], "2026-12-26T20:26:46")
        self.assertEqual([e["lines"][0].split("device_id: ")[1] for e in events],
                         ["0000:41:00.0", "0000:41:00.1", "0000:41:00.0", "0000:41:00.1", "0000:40:01.1"])

    def test_an_error_the_hardware_did_not_correct_is_not_called_corrected(self):
        for kind in ("recoverable", "fatal"):
            errors = read(PLAIN.replace("type: corrected", f"type: {kind}")).errors
            self.assertEqual((errors.pcie, errors.pcie_corrected), (5, 0), kind)

    def test_a_block_about_something_else_is_not_a_pcie_error(self):
        other = PLAIN.replace("section_type: PCIe error", "section_type: memory error")
        self.assertEqual((read(other).errors.pcie, read(other).errors.pcie_corrected), (0, 0))

    def test_the_page_says_so(self):
        hw = read(PLAIN, TIMED)
        row = next(r for r in errors_rows(hw, ProfileSet([]), set()) if r.id == "errors.pcie_corrected")
        self.assertEqual(row.status, Status.INFO)                 # corrected on the way: listed, not a fault
        self.assertTrue(row.measured.startswith("5 events, last 26 Dec 20:26"), row.measured)
        self.assertIn("device_id: 0000:40:01.1", row.note)        # the kernel's own lines name the device

    def test_a_saved_computer_counts_the_same(self):
        self.assertEqual(read(scrub_kernel_log(PLAIN)).errors, KernelErrors(pcie_corrected=5))


if __name__ == "__main__":
    unittest.main()
