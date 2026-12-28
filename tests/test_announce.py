# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Each new firmware update is announced once: again only for a newer version, or after the part was updated."""
import json
import os
import shutil
import tempfile
import unittest

from onspec.announce import announce, pending


def row(rid, version, brief="Update available", title=None, category="firmware"):
    return {"id": rid, "category": category, "title": title or rid, "brief": brief, "expected": version}


class Sender:
    def __init__(self, works=True):
        self.sent, self.works = [], works

    def __call__(self, headline, text):
        self.sent.append((headline, text))
        return self.works


class AnnounceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.mkdtemp(prefix="onspec-announce-")
        self.addCleanup(shutil.rmtree, tmp, True)
        self.path = os.path.join(tmp, "onspec", "announced.json")

    def test_pending_is_only_firmware_updates(self):
        results = [row("firmware.a", "2"), row("firmware.b", "1", brief="Up to date"),
                   row("memory.speed", "3600", category="memory")]
        self.assertEqual(pending(results), {"firmware.a": {"title": "firmware.a", "version": "2", "shown": "2"}})

    def test_new_update_announced_once(self):
        send = Sender()
        results = [row("firmware.dock", "39.0", title="OWC Thunderbolt Dock 96W")]
        self.assertEqual(announce(results, send, self.path), ["OWC Thunderbolt Dock 96W"])
        self.assertEqual(send.sent, [("Firmware update available", "OWC Thunderbolt Dock 96W: 39.0")])
        self.assertEqual(announce(results, send, self.path), [])
        self.assertEqual(len(send.sent), 1)

    def test_several_updates_in_one_notification(self):
        send = Sender()
        announce([row("firmware.a", "2", title="A"), row("firmware.b", "3", title="B")], send, self.path)
        self.assertEqual(send.sent, [("2 firmware updates available", "A: 2\nB: 3")])

    def test_newer_version_announced_again(self):
        send = Sender()
        announce([row("firmware.dj", "1.14")], send, self.path)
        announce([row("firmware.dj", "1.15")], send, self.path)
        self.assertEqual([t for _, t in send.sent], ["firmware.dj: 1.14", "firmware.dj: 1.15"])

    def test_updated_part_drops_out(self):
        send = Sender()
        announce([row("firmware.dj", "1.14")], send, self.path)
        announce([row("firmware.dj", "1.14", brief="Up to date")], send, self.path)
        with open(self.path) as f:
            self.assertEqual(json.load(f), {})
        announce([row("firmware.dj", "1.14")], send, self.path)
        self.assertEqual(len(send.sent), 2)

    def test_corrupt_state_is_treated_as_empty(self):
        os.makedirs(os.path.dirname(self.path))
        for junk in ("{not json", "[]", '{"firmware.a": 5}'):
            with open(self.path, "w") as f:
                f.write(junk)
            send = Sender()
            announce([row("firmware.a", "2")], send, self.path)
            self.assertEqual(len(send.sent), 1, junk)

    def test_failed_send_is_retried(self):
        failing = Sender(works=False)
        announce([row("firmware.a", "2")], failing, self.path)
        self.assertFalse(os.path.exists(self.path))
        send = Sender()
        announce([row("firmware.a", "2")], send, self.path)
        self.assertEqual(len(send.sent), 1)

    def test_nothing_new_sends_nothing(self):
        send = Sender()
        self.assertEqual(announce([row("firmware.a", "1", brief="Up to date")], send, self.path), [])
        self.assertEqual(send.sent, [])


class ReviewFixAnnounceTests(unittest.TestCase):
    setUp = AnnounceTests.setUp

    def test_two_checks_at_once_send_one_notice(self):
        import threading, time
        sent = []
        def slow(headline, text):
            sent.append(headline)
            time.sleep(0.3)
            return True
        results = [row("firmware.bios", "1.2")]
        runs = [threading.Thread(target=announce, args=(results, slow, self.path)) for _ in range(2)]
        for t in runs:
            t.start()
        for t in runs:
            t.join()
        self.assertEqual(sent, ["Firmware update available"])

    def test_unplugged_and_back_is_not_news(self):
        send = Sender()
        update = [row("firmware.dj", "1.15")]
        for results in (update, [], update, [row("firmware.dj", "", brief="Not checked")], update):
            announce(results, send, self.path)
        self.assertEqual(len(send.sent), 1)

    def test_up_to_date_forgets(self):
        send = Sender()
        announce([row("firmware.dj", "1.15")], send, self.path)
        announce([row("firmware.dj", "1.15", brief="Up to date")], send, self.path)
        announce([row("firmware.dj", "1.15")], send, self.path)
        self.assertEqual(len(send.sent), 2)


class AnnounceStateTests(unittest.TestCase):
    setUp = AnnounceTests.setUp

    def test_a_label_edit_is_not_news(self):
        send = Sender()
        announce([row("firmware.wwan", "Lenovo package 3.0.4.10 (81600.29.23.06)")], send, self.path)
        announce([row("firmware.wwan", "Lenovo package 3.0.4.11 (81600.29.23.06)")], send, self.path)
        self.assertEqual(len(send.sent), 1)
        announce([row("firmware.wwan", "Lenovo package 3.0.5.0 (81600.29.23.07)")], send, self.path)
        self.assertEqual(len(send.sent), 2)

    def test_saving_doesnt_trip_over_another_runs_temp_file(self):
        os.makedirs(os.path.join(os.path.dirname(self.path), "announced.tmp"))
        announce([row("firmware.a", "2")], Sender(), self.path)
        self.assertTrue(os.path.exists(self.path))
