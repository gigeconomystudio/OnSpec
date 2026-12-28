# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import subprocess
import unittest

from onspec.midi import PAUSE, TRIES, identity

REPLY = "F0 7E 7F 06 02 00 20 6B 02 00 08 00 0F 01 00 01 F7\n"
BUSY = (1, "", 'cannot open port "hw:3,0,0": Device or resource busy')


class IdentityTests(unittest.TestCase):
    def ask(self, *answers):
        """The reply, how often the port was asked, and the pauses between."""
        left, pauses, asked = list(answers), [], []

        def run(argv, **_kw):
            asked.append(argv)
            answer = left.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return subprocess.CompletedProcess(argv, *answer)
        return identity("hw:3,0,0", run, pauses.append), len(asked), pauses

    def test_a_port_another_check_holds_is_asked_again(self):
        self.assertEqual(self.ask(BUSY, BUSY, (0, REPLY, "")), (REPLY, 3, [PAUSE, PAUSE]))

    def test_a_music_app_that_keeps_it_is_not_waited_for_long(self):
        reply, asked, pauses = self.ask(*[BUSY] * TRIES)
        self.assertEqual((reply, asked), (None, TRIES))
        self.assertLessEqual(sum(pauses), 3)

    def test_anything_else_is_not_asked_again(self):
        for answer in ((0, REPLY, ""), (0, "", ""), (1, "", "No such device"), FileNotFoundError(),
                       subprocess.TimeoutExpired("amidi", 10)):
            self.assertEqual(self.ask(answer)[1:], (1, []), answer)
