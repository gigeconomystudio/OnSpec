# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Asking a Samsung monitor for its firmware version: what is sent, to whom, and which answers count."""
import os
import tempfile
import unittest
from unittest import mock

from onspec import ddc

REPLY = bytes.fromhex("6f6e94c3004d2d423835333247475a412d313031322e3002")      # a Neo G8's, 2026-12-25
MINE, OTHER = bytes(range(128)), bytes(128)


class VersionTests(unittest.TestCase):
    def test_a_real_reply(self):
        self.assertEqual(ddc.version(REPLY), "1012.0")

    def test_a_reply_without_the_extra_byte(self):
        body = REPLY[1:-1]
        check = 0x50
        for b in body:
            check ^= b
        self.assertEqual(ddc.version(body + bytes([check])), "1012.0")

    def test_anything_damaged_is_no_version(self):
        for i in range(len(REPLY)):
            damaged = bytearray(REPLY)
            damaged[i] ^= 0x01
            self.assertIsNone(ddc.version(bytes(damaged)), i)
        for other in (b"", bytes(24), b"\xff" * 24, REPLY[:-1]):
            self.assertIsNone(ddc.version(other))


class AskTests(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.edid = os.path.join(d.name, "edid")
        with open(self.edid, "wb") as f:
            f.write(MINE)
        sleep = mock.patch.object(ddc.time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        self.sent = []

    def ask(self, replies, edids):
        replies = iter(replies)

        def ask(bus, address, request, length, pause=0.0):
            self.sent.append((bus, address, request))
            found = edids[bus] if address == ddc.EDID else next(replies)
            if isinstance(found, OSError):
                raise found
            return found
        return ddc.monitor_version("HDMI-A-1", find=lambda c: [(self.edid, b) for b in edids], ask=ask)

    def test_only_the_monitor_with_this_edid_is_asked(self):
        found = self.ask([REPLY], {"a": PermissionError(), "b": OTHER, "c": MINE})
        self.assertEqual(found, "1012.0")
        self.assertEqual([s for s in self.sent if s[1] == ddc.CONTROL], [("c", 0x37, bytes.fromhex("5182c3007e"))])

    def test_a_muddled_answer_is_asked_again_a_few_times(self):
        self.assertEqual(self.ask([bytes(24), OSError(), REPLY], {"a": MINE}), "1012.0")
        self.sent.clear()
        self.assertIsNone(self.ask([bytes(24)] * 9, {"a": MINE}))
        self.assertEqual(len([s for s in self.sent if s[1] == ddc.CONTROL]), ddc.TRIES)

    def test_no_access_is_no_version(self):
        self.assertIsNone(self.ask([], {"a": PermissionError()}))


class BusTests(unittest.TestCase):
    def test_the_connectors_own_channel_or_else_the_cards(self):
        with tempfile.TemporaryDirectory() as root:
            for d in ("card1-HDMI-A-1", "card1-DP-1", "card1/device/i2c-3", "card1/device/i2c-4", "i2c-9"):
                os.makedirs(os.path.join(root, d))
            os.symlink(os.path.join(root, "i2c-9"), os.path.join(root, "card1-DP-1", "ddc"))
            self.assertEqual([b for _, b in ddc.buses("DP-1", root)], ["/dev/i2c-9"])
            self.assertEqual([b for _, b in ddc.buses("HDMI-A-1", root)], ["/dev/i2c-3", "/dev/i2c-4"])
            self.assertEqual(list(ddc.buses("*", root)), [])


class DetectTests(unittest.TestCase):
    def test_only_a_monitor_whose_profile_names_it_is_asked(self):
        from onspec.detect.display import _firmware
        probe = mock.Mock()
        probe.run.return_value = "1012.0"
        info = {"mfg": "SAM", "product": 0x71EC}
        self.assertIsNone(_firmware(probe, "HDMI-A-1", info, set()))
        self.assertIsNone(_firmware(probe, "HDMI-A-1", {}, {"sam:71ec"}))
        probe.run.assert_not_called()
        self.assertEqual(_firmware(probe, "HDMI-A-1", info, {"sam:71ec"}), "1012.0")
        probe.run.assert_called_once_with("monitor-version", "HDMI-A-1")


if __name__ == "__main__":
    unittest.main()
