# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Share my hardware: what `onspec submit` sends, and that nothing leaves without a yes."""
import io
import os
import shutil
import unittest
import urllib.parse
from contextlib import redirect_stdout

from onspec.model import Board, Cpu, Display, Drive, Firmware, Gpu, Hardware, Nic, Status, UsbDevice
from onspec.profiles import Profile, ProfileSet
from onspec.submit import RELEASE, REPO, build_submission, show
from tests import REPO as ROOT

def setUpModule():
    import tempfile
    from unittest import mock
    global _STATE, _PATCH
    _STATE = tempfile.TemporaryDirectory()
    _PATCH = mock.patch.dict(os.environ, {"XDG_STATE_HOME": _STATE.name})
    _PATCH.start()
    global _NO_RELAY
    _NO_RELAY = mock.patch("onspec.submit.RELAY_URL", "")      # tests never reach the real relay
    _NO_RELAY.start()


def consent():
    """What the panel's notice ("Keep on") and its switch do: only the panel can turn sharing on."""
    from onspec.state import consent_file
    consent_file().parent.mkdir(parents=True, exist_ok=True)
    consent_file().write_text("")


def tearDownModule():
    _PATCH.stop()
    _NO_RELAY.stop()
    _STATE.cleanup()


KNOWN_BOARD = Profile("board.toml", "board", "ASUS ROG STRIX B550-I GAMING",
                      {"vendor": "ASUSTeK COMPUTER INC.", "name": "ROG STRIX B550-I GAMING"})


def machine():
    return Hardware(cpu=Cpu(vendor="AuthenticAMD", family=25, model=33, name="AMD Ryzen 9 5900X"),
                    board=Board("ASUSTeK COMPUTER INC.", "ROG STRIX B550-I GAMING", "4304"),
                    gpus=[Gpu(bus_id="0000:08:00.0", vendor_id="10de", device_id="2204", name="RTX 3090",
                              subsystem_id="1458:4041")],
                    drives=[Drive(name="nvme0", kind="nvme", model="Samsung SSD 990 PRO 4TB", firmware="8B2QJXD7")],
                    displays=[Display(connector="DP-1", model="Odyssey G8", edid_mfg="SAM", edid_product=0x71ec)],
                    nics=[Nic(name="enp10s0", kind="wired", bus="usb", vendor_id="0bda", device_id="8153",
                              driver="r8152")],
                    firmware=Firmware(usb=[UsbDevice("1-1", "1c75", "0288", "Arturia", "KeyStep 32")]))


def submission(secrets=(), results=()):
    return build_submission(machine(), ProfileSet([KNOWN_BOARD]), list(results), version="0.1.0",
                            commit="abc1234", secrets=set(secrets))


class BuildTests(unittest.TestCase):
    def test_unknown_parts_get_a_draft_profile_with_their_ids(self):
        sub = submission()
        self.assertIn('kind = "network"', sub.fields["profiles"])
        self.assertIn('usb = ["0bda:8153"]', sub.fields["profiles"])
        self.assertIn('edid = ["sam:71ec"]', sub.fields["profiles"])
        self.assertIn('pci = ["10de:2204"]', sub.fields["profiles"])
        self.assertIn('subsystem = ["1458:4041"]', sub.fields["profiles"])
        self.assertIn('model = ["Samsung SSD 990 PRO 4TB"]', sub.fields["profiles"])
        self.assertIn('kind = "device"', sub.fields["profiles"])
        self.assertIn('usb = ["1c75:0288"]', sub.fields["profiles"])
        self.assertNotIn('kind = "board"', sub.fields["profiles"])

    def test_built_in_graphics_are_drafted_by_chip_with_the_pci_databases_name(self):
        hw = machine()
        hw.gpus = [Gpu(bus_id="0000:00:02.0", vendor_id="8086", device_id="a721", subsystem_id="17aa:230e",
                       chip_name="Intel Raptor Lake-P [UHD Graphics]", driver="i915")]
        sub = build_submission(hw, ProfileSet([KNOWN_BOARD]), [], version="0.1.0", commit="abc1234", secrets=set())
        self.assertIn('name = "Intel Raptor Lake-P [UHD Graphics]"', sub.fields["profiles"])
        self.assertIn('pci = ["8086:a721"]', sub.fields["profiles"])
        self.assertNotIn("17aa:230e", sub.fields["profiles"])     # a chip profile, for every laptop

    def test_a_network_adapter_is_drafted_under_its_own_name_when_it_has_one(self):
        hw = machine()
        hw.nics = [Nic(name="wlp6s0", kind="wifi", bus="pci", vendor_id="8086", device_id="2723", driver="iwlwifi",
                       model="Intel Wi-Fi 6 AX200"),
                   Nic(name="wlp7s0", kind="wifi", bus="pci", vendor_id="8086", device_id="51f0", driver="iwlwifi")]
        sub = build_submission(hw, ProfileSet([KNOWN_BOARD]), [], version="0.1.0", commit="abc1234", secrets=set())
        self.assertIn('name = "Intel Wi-Fi 6 AX200"', sub.fields["profiles"])
        self.assertIn('name = "Wi-Fi adapter (iwlwifi)"', sub.fields["profiles"])

    def test_known_parts_are_listed_as_confirmations(self):
        parts = submission().fields["parts"]
        self.assertIn("ROG STRIX B550-I GAMING: matches ASUS ROG STRIX B550-I GAMING", parts)
        self.assertIn("Wired network adapter (r8152): no profile yet", parts)

    def test_title_counts_the_unknown_parts(self):
        self.assertEqual(submission().title, "Hardware: 6 parts without a profile (ROG STRIX B550-I GAMING)")

    def test_results_and_version_are_included(self):
        from onspec.checks.base import result
        sub = submission(results=[result("memory.speed", "Memory speed", Status.PASS, measured="3600 MT/s",
                                         expected="3600 MT/s")])
        self.assertIn("pass memory.speed: 3600 MT/s (spec 3600 MT/s)", sub.fields["results"])
        self.assertEqual(sub.fields["version"], "OnSpec 0.1.0 (abc1234)")

    def test_firmware_versions_from_github_are_named_with_their_commit(self):
        sub = build_submission(machine(), ProfileSet([KNOWN_BOARD], newest_commit="1a2b3c4"), [], "0.1.0", "abc1234")
        self.assertEqual(sub.fields["version"],
                         "OnSpec 0.1.0 (abc1234), with firmware versions from GitHub at 1a2b3c4")

    def test_changed_files_are_counted_not_named(self):
        from onspec.submit import version_line
        self.assertEqual(version_line("0.5.4", "2675e71", changed=1), "OnSpec 0.5.4 (2675e71), 1 file changed")
        self.assertEqual(version_line("0.5.4", "2675e71", changed=2), "OnSpec 0.5.4 (2675e71), 2 files changed")
        self.assertEqual(version_line("0.5.4", "2675e71", "1a2b3c4", changed=2),
                         "OnSpec 0.5.4 (2675e71), 2 files changed, with firmware versions from GitHub at 1a2b3c4")
        self.assertEqual(version_line("0.5.4", "2675e71", changed=0), "OnSpec 0.5.4 (2675e71)")
        sub = build_submission(machine(), ProfileSet([KNOWN_BOARD]), [], "0.5.4", "2675e71", changed=3)
        self.assertEqual(sub.fields["version"], "OnSpec 0.5.4 (2675e71), 3 files changed")

    def test_secrets_never_leave(self):
        hw = machine()
        hw.drives[0].model = "Samsung SSD SERIAL9999"
        sub = build_submission(hw, ProfileSet([]), [], version="0.1.0", commit=None, secrets={"SERIAL9999"})
        self.assertNotIn("SERIAL9999", sub.body)
        self.assertIn(RELEASE, sub.body)
        self.assertIn("- [x] " + RELEASE, sub.body)


class ShowTests(unittest.TestCase):
    """`onspec submit` in a terminal shows the report and sends nothing: only the panel's Send publishes."""
    def show(self):
        out = io.StringIO()
        with redirect_stdout(out):
            rc = show(submission())
        return rc, out.getvalue()

    def test_shows_everything_and_sends_nothing(self):
        rc, out = self.show()
        self.assertEqual(rc, 0)
        self.assertIn("Wired network adapter (r8152)", out)
        self.assertIn("Nothing was sent.", out)
        self.assertIn("Share Spec", out)

    def test_points_to_the_filled_in_form(self):
        _, out = self.show()
        url = urllib.parse.urlparse(next(w for w in out.split() if w.startswith("https://github.com/")))
        query = urllib.parse.parse_qs(url.query)
        self.assertEqual(url.path, f"/{REPO}/issues/new")
        self.assertEqual(query["template"], ["hardware.yml"])
        self.assertIn("usb = [\"0bda:8153\"]", query["profiles"][0])

    def test_onspec_itself_has_no_way_to_send(self):
        import onspec.submit
        for name in ("send", "deliver", "auto_share", "_send", "_relay", "_run", "_open"):
            self.assertFalse(hasattr(onspec.submit, name), name)


class FormTests(unittest.TestCase):
    def test_issue_form_has_the_fields_and_a_required_agreement(self):
        with open(os.path.join(ROOT, ".github", "ISSUE_TEMPLATE", "hardware.yml")) as f:
            form = f.read()
        for field in ("id: parts", "id: profiles", "id: results", "id: version"):
            self.assertIn(field, form)
        agreement = form[form.index("type: checkboxes"):]
        self.assertIn(RELEASE, agreement)
        self.assertIn("required: true", agreement)


class NameTests(unittest.TestCase):
    def test_usb_names_dont_repeat_the_maker(self):
        hw = Hardware(firmware=Firmware(usb=[UsbDevice("1-1", "1c75", "0288", "Arturia", "Arturia KeyStep 32")]))
        self.assertIn("device: Arturia KeyStep 32: no profile yet",
                      build_submission(hw, ProfileSet([]), [], "0.1.0").fields["parts"])


class ReleaseTests(unittest.TestCase):
    def test_hardware_is_released_to_the_public_domain(self):
        self.assertEqual(RELEASE, "I release this hardware submission to the public domain (CC0 1.0)")


class PanelShareTests(unittest.TestCase):
    """The panel's Share page: a preview to show, then Send, with no terminal."""
    def test_a_note_goes_in_as_anything_else(self):
        sub = build_submission(machine(), ProfileSet([]), [], "0.1.0", note="The BIOS row looks wrong")
        self.assertEqual(sub.fields["notes"], "The BIOS row looks wrong")
        self.assertIn("### Anything else", sub.body)
        self.assertNotIn("notes", submission().fields)

    def test_outgoing_is_everything_the_panel_sends(self):
        from onspec.submit import form_url, outgoing, relay_payload
        sub = build_submission(machine(), ProfileSet([]), [], "0.1.0", note="hello")
        got = outgoing(sub, has_gh=lambda: True)
        self.assertEqual(got, {"title": sub.title, "body": sub.body, "labels": [], "via": "gh", "relay": "submit",
                               "payload": relay_payload(sub), "form_url": form_url(sub)})
        query = urllib.parse.parse_qs(urllib.parse.urlparse(got["form_url"]).query)
        self.assertEqual(query["notes"], ["hello"])

    def test_without_gh_or_a_relay_the_panel_opens_the_form(self):
        from onspec.submit import outgoing
        self.assertEqual(outgoing(submission(), has_gh=lambda: False)["via"], "form")

    def test_preview_is_json_for_the_panel(self):
        from onspec.submit import preview
        got = preview(submission(), has_gh=lambda: False)
        self.assertEqual(set(got), {"title", "fields", "sections", "release", "unknown", "gh", "relay", "auto", "noticed", "token"})
        self.assertEqual((got["release"], got["unknown"], got["gh"]), (RELEASE, 6, False))


class AutoShareTests(unittest.TestCase):
    """New hardware is shared automatically until the person turns it off; nothing is sent twice.
    OnSpec only prepares it: the panel sends it, then tells OnSpec it went."""
    def setUp(self):
        import tempfile
        from unittest import mock
        self.tmp = tempfile.TemporaryDirectory()
        patcher = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp.name})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def sub(self):
        from onspec.state import load_share
        return build_submission(machine(), ProfileSet([KNOWN_BOARD]), [], "0.1.0", shared=load_share()["shared"])

    def auto(self, gh=True):
        from onspec.submit import auto_outgoing
        return auto_outgoing(self.sub(), has_gh=lambda: gh)

    def test_nothing_is_prepared_until_the_notice_has_been_seen(self):
        from onspec.state import load_share
        self.assertEqual((load_share()["auto"], load_share()["noticed"]), (True, False))
        self.assertEqual(self.auto(), {"send": False, "new": 6, "reason": "notice"})

    def test_choosing_either_way_counts_as_seeing_the_notice(self):
        from onspec.state import auto_off, load_share
        auto_off()
        self.assertTrue(load_share()["noticed"])
        self.assertEqual(self.auto()["reason"], "off")

    def test_on_by_default_and_prepares_new_parts_once_they_are_sent(self):
        from onspec.state import load_share
        from onspec.submit import mark_sent, outgoing
        self.assertTrue(load_share()["auto"])
        consent()          # "Keep on" in the notice
        got = self.auto()
        self.assertEqual((got["send"], got["new"]), (True, 6))
        self.assertEqual(got["outgoing"], outgoing(self.sub(), has_gh=lambda: True))
        self.assertEqual(self.auto()["new"], 6)              # not sent yet: still new
        self.assertTrue(mark_sent(got["token"]))
        self.assertEqual(self.auto(), {"send": False, "new": 0, "reason": ""})

    def test_turned_off_prepares_nothing(self):
        from onspec.state import auto_off
        auto_off()
        self.assertEqual(self.auto(), {"send": False, "new": 6, "reason": "off"})

    def test_without_gh_or_a_relay_it_waits_for_the_share_button(self):
        consent()
        self.assertEqual(self.auto(gh=False), {"send": False, "new": 6, "reason": "no-gh"})

    def test_shared_parts_no_longer_count_as_new(self):
        from onspec.state import load_share
        from onspec.submit import mark_sent, unknown_parts
        consent()
        mark_sent(self.auto()["token"])
        self.assertEqual(unknown_parts(machine(), ProfileSet([KNOWN_BOARD]), load_share()["shared"]), 0)
        self.assertEqual(unknown_parts(machine(), ProfileSet([KNOWN_BOARD])), 6)

    def test_sending_from_the_share_page_counts_as_shared(self):
        from onspec.state import load_share
        from onspec.submit import mark_sent, preview
        consent()
        token = preview(self.sub(), has_gh=lambda: True)["token"]
        self.auto()                                           # automatic sharing keeps its own copy
        self.assertTrue(mark_sent(token))
        self.assertEqual(len(load_share()["shared"]), 6)

    def test_no_onspec_command_can_turn_automatic_sharing_on(self):
        import contextlib
        from onspec.cli import main
        with self.assertRaises(SystemExit) as refused, contextlib.redirect_stderr(io.StringIO()):
            main(["submit", "--auto-share", "on"])
        self.assertEqual(refused.exception.code, 2)
        self.assertEqual(self.auto()["reason"], "notice")      # nothing marked the notice as seen

    def test_turning_it_off_takes_the_panels_consent_back(self):
        from onspec.state import auto_off, consent_file, load_share
        consent()
        self.assertTrue(self.auto()["send"])
        auto_off()
        self.assertFalse(consent_file().exists())
        self.assertEqual((load_share()["auto"], self.auto()["reason"]), (False, "off"))
        consent()                                             # the panel's switch, on again
        self.assertEqual(self.auto()["reason"], "sending")    # on again: the first share is still on its way

    def test_on_is_never_copied_out_of_the_consent_file(self):
        from onspec.state import consent_file, load_share, mark_shared
        consent()
        mark_shared({"usb:x"})
        consent_file().unlink()
        self.assertEqual(self.auto()["reason"], "off")

    def test_an_earlier_keep_on_still_counts(self):
        from onspec.state import _share_file, load_share
        _share_file().parent.mkdir(parents=True, exist_ok=True)
        _share_file().write_text('{"auto": true, "noticed": true, "shared": []}')
        self.assertEqual((load_share()["auto"], load_share()["noticed"]), (True, True))
        self.assertTrue(self.auto()["send"])

    def test_a_send_while_automatic_sharing_is_still_filing_the_same_parts_is_stale(self):
        # The panel is told a share went only after GitHub answers; a Send in between must not file twice.
        from onspec.submit import finalize, preview
        consent()
        self.assertTrue(self.auto()["send"])                  # being filed: not yet reported as sent
        token = preview(self.sub(), has_gh=lambda: True)["token"]
        self.assertIsNone(finalize(token, "", has_gh=lambda: True))

    def test_automatic_sharing_does_not_file_the_same_parts_twice_at_once(self):
        consent()
        self.assertTrue(self.auto()["send"])
        again = self.auto()
        self.assertEqual((again["send"], again["reason"]), (False, "sending"))

    def test_a_share_that_never_reported_back_can_be_sent_again_later(self):
        import os as _os
        import time as _time
        from onspec.submit import _held_file
        consent()
        held = _held_file(self.auto()["token"])
        old = _time.time() - 3600
        _os.utime(held, (old, old))
        self.assertTrue(self.auto()["send"])

    def test_a_share_page_send_after_automatic_sharing_is_stale(self):
        from onspec.submit import finalize, mark_sent, preview
        consent()
        token = preview(self.sub(), has_gh=lambda: True)["token"]
        mark_sent(self.auto()["token"])                       # automatic sharing filed the same parts
        self.assertIsNone(finalize(token, "", has_gh=lambda: True))
        self.assertIsNotNone(finalize(preview(self.sub(), has_gh=lambda: True)["token"], "", has_gh=lambda: True))

    def other(self):
        """A different submission of the same parts, as a later check or another preview makes."""
        return build_submission(machine(), ProfileSet([KNOWN_BOARD]), [{"status": "pass", "id": "a.b"}], "0.1.0")

    def test_a_send_counts_even_if_the_preview_changed_while_it_was_filed(self):
        from onspec.state import load_share
        from onspec.submit import finalize, mark_sent, preview
        token = preview(self.sub(), has_gh=lambda: True)["token"]
        self.assertIsNotNone(finalize(token, "", has_gh=lambda: True))      # the panel is filing it
        preview(self.other(), has_gh=lambda: True)                           # a new preview meanwhile
        self.assertTrue(mark_sent(token))
        self.assertEqual(len(load_share()["shared"]), 6)

    def test_automatic_sharing_counts_even_if_it_ran_again_while_filing(self):
        from onspec.state import load_share
        from onspec.submit import auto_outgoing, mark_sent
        consent()
        token = self.auto()["token"]
        auto_outgoing(self.other(), has_gh=lambda: True)                     # another check meanwhile
        self.assertTrue(mark_sent(token))
        self.assertEqual(len(load_share()["shared"]), 6)

    def test_a_filed_submission_is_only_marked_once(self):
        from onspec.submit import finalize, mark_sent, preview
        token = preview(self.sub(), has_gh=lambda: True)["token"]
        finalize(token, "", has_gh=lambda: True)
        preview(self.other(), has_gh=lambda: True)
        self.assertTrue(mark_sent(token))
        self.assertFalse(mark_sent(token))                                   # the held copy is gone

    def test_a_wrong_token_marks_nothing(self):
        from onspec.state import load_share
        from onspec.submit import mark_sent, preview
        preview(self.sub(), has_gh=lambda: True)
        for token in ("0" * 64, "", "é", None):
            self.assertFalse(mark_sent(token))
        self.assertEqual(load_share()["shared"], set())

    def test_preview_says_whether_automatic_sharing_is_on(self):
        from onspec.state import auto_off
        from onspec.submit import preview
        got = preview(submission(), has_gh=lambda: True)
        self.assertEqual((got["auto"], got["noticed"]), (True, False))
        auto_off()
        self.assertFalse(preview(submission(), has_gh=lambda: True)["auto"])


class RelayTests(unittest.TestCase):
    """Without gh, submissions go through OnSpec's relay: no GitHub account needed."""
    def setUp(self):
        import onspec.state
        self._shared = onspec.state.load_share()["shared"]
        consent()

    def sub(self):
        return build_submission(machine(), ProfileSet([KNOWN_BOARD]), [], "0.1.0", shared=set())

    def test_without_gh_the_panel_uses_the_relay(self):
        from unittest import mock
        from onspec.submit import outgoing
        with mock.patch("onspec.submit.RELAY_URL", "https://relay.example/submit"):
            got = outgoing(self.sub(), has_gh=lambda: False)
        self.assertEqual((got["via"], got["relay"]), ("relay", "submit"))
        self.assertEqual(set(got["payload"]), {"title", "fields", "release"})
        self.assertEqual(got["payload"]["release"], RELEASE)

    def test_the_relay_payload_is_what_the_relay_accepts(self):
        import subprocess
        import json as _json
        from onspec.submit import relay_payload
        if not shutil.which("node"):
            self.skipTest("needs Node")
        script = ("import { validate } from './relay/src/validate.js';"
                  "let s='';process.stdin.on('data',d=>s+=d).on('end',()=>console.log(JSON.stringify(validate(JSON.parse(s)))))")
        done = subprocess.run(["node", "--input-type=module", "-e", script], cwd=ROOT, capture_output=True, text=True,
                              input=_json.dumps(relay_payload(self.sub())))
        self.assertEqual(done.stdout.strip(), "null", done.stderr)


class ThunderboltNetworkSubmitTests(unittest.TestCase):
    def test_networking_over_thunderbolt_is_shared_with_its_service_id(self):
        hw = Hardware(nics=[Nic(name="thunderbolt0", kind="wired", bus="thunderbolt", vendor_id="network",
                                device_id="1", driver="thunderbolt-net")])
        sub = build_submission(hw, ProfileSet([]), [], "0.1.0")
        self.assertIn('thunderbolt = ["network:1"]', sub.fields["profiles"])
        self.assertIn("Wired network adapter (thunderbolt-net): no profile yet", sub.fields["parts"])
