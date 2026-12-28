# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A memory data chip that doesn't answer is asked once a boot, not on every check: each failed
read makes the kernel log a line ("ee1004 15-0056: Failed to select page 0 (-6)")."""
import os
import tempfile
import unittest
from unittest import mock

from onspec.detect.spd import detect_spds

DIR = "/sys/bus/i2c/drivers/ee1004"
GOOD = bytearray(512)
GOOD[2], GOOD[18], GOOD[125] = 0x0C, 5, 0x39           # DDR4, 0.682 ns: DDR4-2933
GOOD[329:346] = b"36ASF4G72PZ-2G9E2"


class Machine:
    """A live computer whose kernel lists three chips; the one on bus 15 never answers."""
    live = True

    def __init__(self, boot="boot-1", answers=("13-0056", "13-0057")):
        self.boot, self.answers, self.asked = boot, set(answers), []

    def glob(self, pattern):
        return [f"{DIR}/{a}/eeprom" for a in ("13-0056", "13-0057", "15-0056")]

    def read_bytes(self, path):
        self.asked.append(path.split("/")[-2])
        return bytes(GOOD) if path.split("/")[-2] in self.answers else None

    def read(self, path):
        return self.boot + "\n" if path == "/proc/sys/kernel/random/boot_id" else None


class SilentChipTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp.name})
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_chip_that_never_answers_is_left_alone_after_three_tries(self):
        for _ in range(3):
            m = Machine()
            detect_spds(m)
            self.assertEqual(m.asked, ["13-0056", "13-0057", "15-0056"])
        second = Machine()
        spds = detect_spds(second)
        self.assertEqual(second.asked, ["13-0056", "13-0057"])
        self.assertEqual([(s.address, s.jedec_mts) for s in spds],
                         [("13-0056", 2933), ("13-0057", 2933), ("15-0056", None)])       # still listed

    def test_one_missed_read_of_a_real_chip_costs_nothing(self):
        """A board's own controller shares this bus, and a read that collides with it fails."""
        detect_spds(Machine(answers=("13-0056",)))                  # 13-0057 misses once
        detect_spds(Machine(answers=("13-0056",)))                  # and again
        back = Machine()
        self.assertEqual(detect_spds(back)[1].jedec_mts, 2933)      # asked, and it answers
        for _ in range(2):                                          # the two misses were forgotten
            detect_spds(Machine(answers=("13-0056",)))
        again = Machine()
        detect_spds(again)
        self.assertIn("13-0057", again.asked)

    def test_it_is_asked_again_after_a_restart(self):
        for _ in range(3):
            detect_spds(Machine())
        later = Machine(boot="boot-2", answers=("13-0056", "13-0057", "15-0056"))        # new sticks, say
        spds = detect_spds(later)
        self.assertEqual(later.asked, ["13-0056", "13-0057", "15-0056"])
        self.assertEqual(spds[2].jedec_mts, 2933)
        again = Machine(boot="boot-2", answers=("13-0056", "13-0057", "15-0056"))
        detect_spds(again)
        self.assertEqual(again.asked, ["13-0056", "13-0057", "15-0056"])                 # nothing remembered against it

    def test_a_fixture_remembers_nothing(self):
        fixture = Machine()
        fixture.live = False
        detect_spds(fixture)
        after = Machine()
        detect_spds(after)
        self.assertEqual(after.asked, ["13-0056", "13-0057", "15-0056"])
        self.assertEqual(os.listdir(self.tmp.name), ["onspec"])                          # only the live one wrote

    def test_an_unknown_boot_asks_every_time(self):
        for _ in range(2):
            m = Machine(boot="")
            detect_spds(m)
            self.assertEqual(m.asked, ["13-0056", "13-0057", "15-0056"])


if __name__ == "__main__":
    unittest.main()
