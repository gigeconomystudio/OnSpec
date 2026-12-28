# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""ZenSMU's own answer decides what OnSpec says and offers, not the processor's family."""
import json
import unittest
from unittest import mock

from onspec.checks.cpu import _power_limits
from onspec.checks.memory import _fclk
from onspec.detect import detect_all
from onspec.detect.smu import ABSENT, FAILED, NO_DRIVER, OK, UNSUPPORTED, ask
from onspec.model import Status
from onspec.probe import Probe
from tests.helpers import make_probe
from tests.test_checks_memory_cpu_platform import FclkTests, dimms, hw

REFUSED = json.dumps({"ok": False, "kind": "unsupported_pm_table",
                      "error": "PM table version 0x400005 is not supported on Chagall"})
BROKEN = json.dumps({"ok": False, "kind": "io", "error": "could not open the driver"})
DRIVER = {"/sys/kernel/ryzen_smu_drv/version": "0.4.2\n"}
AMD = {"/proc/cpuinfo": "vendor_id\t: AuthenticAMD\ncpu family\t: 25\nmodel\t\t: 33\n"}
NULLS = json.dumps({"codename": "chagall", "active_limits": {"ppt_w": None, "tdc_a": None},
                    "status": {"scalar": None, "fused": {"tdp_w": None}}})


class AskTests(unittest.TestCase):
    def state(self, answer, files=None):
        commands = {} if answer is None else {"zensmu-telemetry": answer}
        return ask(make_probe(files=files, commands=commands), "zensmu-telemetry")

    def test_each_state(self):
        self.assertEqual(self.state(None), (None, ABSENT, None))
        self.assertEqual(self.state('{"fclk_mhz": 1800}', DRIVER), ({"fclk_mhz": 1800}, OK, None))
        self.assertEqual(self.state(REFUSED, DRIVER),
                         (None, UNSUPPORTED, "PM table version 0x400005 is not supported on Chagall"))
        self.assertEqual(self.state(BROKEN), (None, NO_DRIVER, "could not open the driver"))
        self.assertEqual(self.state(BROKEN, DRIVER), (None, FAILED, "could not open the driver"))
        self.assertEqual(self.state("", DRIVER), (None, FAILED, None))
        self.assertEqual(self.state("error: no driver"), (None, NO_DRIVER, None))

    def test_a_refusal_is_kept_by_the_probe(self):
        """The tool answers on stderr and exits 1; that answer is what tells unsupported from absent."""
        done = mock.Mock(returncode=1, stdout="", stderr="warning: x\n" + REFUSED + "\n")
        with mock.patch("onspec.probe.subprocess.run", return_value=done):
            self.assertEqual(Probe().run("zensmu-telemetry"), REFUSED)
            self.assertIsNone(Probe().run("lspci"))                 # other tools: a failure is no answer
        with mock.patch("onspec.probe.subprocess.run", return_value=mock.Mock(returncode=1, stdout="", stderr="boom")):
            self.assertEqual(Probe().run("zensmu-limits"), "")       # installed, and said nothing usable
        with mock.patch("onspec.probe.subprocess.run", side_effect=OSError):
            self.assertIsNone(Probe().run("zensmu-telemetry"))       # not installed

    def test_detected(self):
        got = detect_all(make_probe(files={**AMD, **DRIVER}, commands={"zensmu-telemetry": REFUSED, "zensmu-limits": NULLS}),
                         zensmu_tried=lambda cpu: True)
        self.assertEqual((got.fclk_mhz, got.cpu_limits), (None, None))
        self.assertEqual((got.smu.fclk, got.smu.limits), (UNSUPPORTED, UNSUPPORTED))    # an answer of nulls is one too
        self.assertIn("Chagall", got.smu.said)
        bare = detect_all(make_probe(files=AMD), zensmu_tried=lambda cpu: True)
        self.assertEqual((bare.smu.fclk, bare.smu.limits), (ABSENT, ABSENT))
        intel = detect_all(make_probe(files={"/proc/cpuinfo": "vendor_id\t: GenuineIntel\ncpu family\t: 6\n"}),
                           zensmu_tried=lambda cpu: True)
        self.assertIsNone(intel.smu)                                 # never asked where it doesn't apply


class RememberedTests(unittest.TestCase):
    """Once ZenSMU has said it doesn't read this processor, OnSpec stops asking it: no SMU read on
    every check, until ZenSMU itself or the processor changes."""
    def setUp(self):
        import tempfile
        self.calls = []
        self.answer = mock.Mock(returncode=1, stdout="", stderr=REFUSED)
        env = mock.patch.dict("os.environ", {"XDG_STATE_HOME": tempfile.mkdtemp()})
        run = mock.patch("onspec.probe.subprocess.run", side_effect=lambda cmd, **kw: self.calls.append(cmd) or self.answer)
        self.tool = mock.patch("onspec.detect.smu._tool_id", return_value="1-100")
        for p in (env, run, self.tool):
            p.start()
            self.addCleanup(p.stop)

    def test_a_refusal_is_asked_once(self):
        from onspec.detect.smu import fclk_reading
        self.assertEqual(fclk_reading(Probe())[1], UNSUPPORTED)
        self.assertEqual(len(self.calls), 1)
        mhz, state, said = fclk_reading(Probe())
        self.assertEqual((mhz, state, len(self.calls)), (None, UNSUPPORTED, 1))
        self.assertIn("Chagall", said)

    def test_a_new_zensmu_is_asked_again(self):
        from onspec.detect.smu import fclk_reading
        fclk_reading(Probe())
        self.tool.stop()
        with mock.patch("onspec.detect.smu._tool_id", return_value="2-200"):
            self.answer = mock.Mock(returncode=0, stdout='{"fclk_mhz": 1800}', stderr="")
            self.assertEqual(fclk_reading(Probe())[:2], (1800, OK))
            self.assertEqual(fclk_reading(Probe())[:2], (1800, OK))     # and a reading is never remembered
        self.tool.start()
        self.assertEqual(len(self.calls), 3)

    def test_other_failures_are_asked_again(self):
        from onspec.detect.smu import fclk_reading
        self.answer = mock.Mock(returncode=1, stdout="", stderr=BROKEN)
        fclk_reading(Probe())
        fclk_reading(Probe())
        self.assertEqual(len(self.calls), 2)

    def test_a_saved_computer_remembers_nothing(self):
        from onspec.detect.smu import fclk_reading
        fclk_reading(Probe())
        probe = make_probe(files=DRIVER, commands={"zensmu-telemetry": '{"fclk_mhz": 1800}'})
        self.assertEqual(fclk_reading(probe)[:2], (1800, OK))


class RowTests(unittest.TestCase):
    def rows(self, **smu):
        from onspec.model import Smu
        from onspec.profiles import ProfileSet
        h = hw(dimms=dimms(3600), smu=Smu(**smu) if smu else None)
        return _fclk(h, FclkTests.PS), _power_limits(h, ProfileSet([]))

    def test_not_installed_offers_set_up(self):
        for rows in (self.rows(), self.rows(fclk=ABSENT, limits=ABSENT)):
            for r in rows:
                self.assertEqual((r.status, r.measured, r.action), (Status.CANT_VERIFY, "needs ZenSMU", "setup"), r.id)

    def test_a_processor_zensmu_doesnt_read_yet_offers_nothing(self):
        for r in self.rows(fclk=UNSUPPORTED, limits=UNSUPPORTED, said="PM table version 0x400005 is not supported on Chagall"):
            self.assertEqual((r.status, r.measured, r.action), (Status.CANT_VERIFY, "not read yet", None), r.id)
            self.assertIn("doesn't read this processor yet", r.why)
            self.assertIn("Chagall", r.why)
            self.assertNotIn("Set up", r.note)

    def test_installed_without_its_driver_offers_set_up(self):
        for r in self.rows(fclk=NO_DRIVER, limits=NO_DRIVER):
            self.assertEqual((r.status, r.measured, r.action), (Status.CANT_VERIFY, "not loaded", "setup"), r.id)
            self.assertIn("driver", r.why)

    def test_a_failed_reading_points_at_the_tools_own_check(self):
        for r in self.rows(fclk=FAILED, limits=FAILED):
            self.assertEqual((r.status, r.measured, r.action), (Status.CANT_VERIFY, "couldn't be read", None), r.id)
            self.assertIn("zensmu doctor", r.note)


class SetupTests(unittest.TestCase):
    def test_set_up_doesnt_offer_what_wouldnt_help(self):
        from onspec.setup import plan_setup, setup_needed
        from tests.test_setup import state
        for smu in (UNSUPPORTED, FAILED):
            self.assertEqual(setup_needed(state(missing=(), smu=smu)), [], smu)
            self.assertEqual(plan_setup(state(missing=(), smu=smu)).steps, [], smu)
        self.assertIn("doesn't read this processor yet", "\n".join(plan_setup(state(missing=(), smu=UNSUPPORTED)).lines))
        self.assertEqual(setup_needed(state(missing=(), smu=NO_DRIVER)), ["ZenSMU"])
        self.assertEqual(setup_needed(state()), ["ZenSMU"])

    def test_the_state_is_read_from_the_tool(self):
        from onspec.setup import read_state
        probe = make_probe(files={**AMD, **DRIVER}, commands={"zensmu-telemetry": REFUSED})
        got = read_state(probe, installed=lambda p: p == "zensmu-bin", on_path=lambda: True,
                         has_command=lambda c: True, refresh_enabled=lambda: True, tried=True)
        self.assertEqual((got.supported, got.fclk_mhz, got.smu), (True, None, UNSUPPORTED))

    def test_installing_where_it_then_cant_read_is_not_an_error(self):
        import contextlib
        import io
        from onspec.setup import run_setup
        from tests.test_setup import state
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = run_setup(state(), ask=lambda _: "y", runner=lambda step: 0, fclk=lambda: None, smu=lambda: UNSUPPORTED)
        self.assertEqual(code, 0)
        self.assertIn("doesn't read this processor yet", out.getvalue())
        self.assertNotIn("restart", out.getvalue())


if __name__ == "__main__":
    unittest.main()


class UntriedProcessorTests(unittest.TestCase):
    """ZenSMU reads the processor's management unit. OnSpec runs it, and offers it, only where the
    processor's profile says it has been tried: a Threadripper froze where it hadn't been."""
    VERMEER = {"/proc/cpuinfo": "vendor_id\t: AuthenticAMD\ncpu family\t: 25\nmodel\t\t: 33\n"}
    CHAGALL = {"/proc/cpuinfo": "vendor_id\t: AuthenticAMD\ncpu family\t: 25\nmodel\t\t: 8\n"}
    TRIED = ('schema = 1\nkind = "cpu"\nname = "A Ryzen"\n[match]\nvendor = "AuthenticAMD"\nfamily = 25\nmodels = [8]\n'
             '[facts.zensmu]\nvalue = "tried"\nstatus = "confirmed"\nsource = "https://example.org/trial"\nconfirmations = 1\n')

    def ran(self, files, **commands):
        probe = make_probe(files={**files, **DRIVER}, commands=commands or {"zensmu-telemetry": '{"fclk_mhz": 1800}'})
        asked = []
        run = probe.run
        probe.run = lambda key, *a: asked.append(key) or run(key, *a)
        return probe, asked

    def profiles(self, text):
        import os
        import tempfile
        from onspec.profiles import ProfileSet, load_profiles
        d = tempfile.mkdtemp(prefix="onspec-smu-")
        os.makedirs(os.path.join(d, "cpu", "authenticamd"))
        with open(os.path.join(d, "cpu", "authenticamd", "25-8.toml"), "w") as f:
            f.write(text)
        return ProfileSet(load_profiles(d))

    def test_the_processors_profile_says_where_it_has_been_tried(self):
        from onspec.detect.cpu import detect_cpu
        from onspec.profiles import ProfileSet, load_profiles
        from tests import REPO
        import os
        shipped = ProfileSet(load_profiles(os.path.join(REPO, "profiles")))
        vermeer, chagall = (detect_cpu(make_probe(files=f)) for f in (self.VERMEER, self.CHAGALL))
        self.assertTrue(shipped.zensmu_tried(vermeer))
        self.assertFalse(shipped.zensmu_tried(chagall))                 # no profile: untried
        self.assertTrue(self.profiles(self.TRIED).zensmu_tried(chagall))    # a data change, no new code
        for weaker in (self.TRIED.replace('"confirmed"', '"observed"').replace("confirmations = 1", "confirmations = 9"),
                       self.TRIED.replace('"tried"', '"refused"'), self.TRIED.split("[facts")[0]):
            self.assertFalse(self.profiles(weaker).zensmu_tried(chagall), weaker[-60:])

    def state(self, probe, **more):
        from onspec.setup import read_state
        return read_state(probe, installed=lambda p: False, on_path=lambda: False,
                          has_command=lambda c: True, refresh_enabled=lambda: True, **more)

    def test_the_tools_own_answer_decides_on_any_ryzen(self):
        from onspec.detect.cpu import detect_cpu
        from onspec.detect.smu import read
        for tried in ({}, {"tried": False}, {"tried": True}):
            probe, asked = self.ran(self.CHAGALL)
            mhz, _limits, smu = read(probe, detect_cpu(probe), **tried)
            self.assertEqual((mhz, smu.fclk), (1800, OK), tried)
            self.assertIn("zensmu-telemetry", asked)
        probe, _asked = self.ran(self.CHAGALL, **{"zensmu-telemetry": REFUSED})
        self.assertEqual(detect_all(probe).smu.fclk, UNSUPPORTED)

    def test_set_up_offers_it_on_an_untried_processor_and_says_it_is_untried(self):
        from onspec.setup import plan_setup, setup_needed
        got = self.state(make_probe(files=self.CHAGALL))
        self.assertFalse(got.zensmu_tried)
        self.assertIn("ZenSMU", setup_needed(got))
        plan = plan_setup(got)
        text = "\n".join(plan.lines)
        self.assertTrue(plan.zensmu)
        self.assertTrue(any("zensmu" in " ".join(step) for step in plan.steps))
        self.assertIn("OnSpec hasn't tried ZenSMU on this processor", text)
        self.assertIn("Save your work first", text)

    def test_set_up_says_nothing_extra_where_it_has_been_tried(self):
        from onspec.setup import plan_setup, setup_needed
        got = self.state(make_probe(files=self.VERMEER), tried=True)
        self.assertTrue(got.zensmu_tried)
        self.assertIn("ZenSMU", setup_needed(got))
        self.assertNotIn("hasn't tried", "\n".join(plan_setup(got).lines))

    def test_a_processor_it_refused_is_still_not_offered_again(self):
        from onspec.setup import plan_setup, setup_needed
        probe, _asked = self.ran(self.CHAGALL, **{"zensmu-telemetry": REFUSED})
        got = self.state(probe)
        self.assertEqual(got.smu, UNSUPPORTED)
        self.assertNotIn("ZenSMU", setup_needed(got))
        self.assertFalse(plan_setup(got).zensmu)
