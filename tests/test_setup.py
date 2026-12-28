# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The one-time Set up step: what it installs, says and refuses to do."""
import io
import os
import unittest
from unittest import mock
from contextlib import redirect_stdout

from onspec.setup import State, _run, plan_setup, read_state, run_setup
from tests.helpers import make_probe

HEADERS = "linux-omarchy-headers"


def state(**kw):
    base = dict(supported=True, fclk_mhz=None, kernel_headers=HEADERS, missing=("dkms", "zensmu-bin"),
                other_driver=False, secure_boot=False)
    base.update(kw)
    return State(**base)


class PlanTests(unittest.TestCase):
    def test_fresh_machine(self):
        plan = plan_setup(state(missing=("dkms", HEADERS, "zensmu-bin")))
        self.assertEqual(plan.steps, [["omarchy-pkg-add", "dkms", HEADERS],
                                      ["omarchy-pkg-aur-add", "zensmu-bin"]])
        text = "\n".join(plan.lines)
        self.assertIn("ZenSMU can also change CPU settings. OnSpec only uses it to read.", text)
        self.assertNotIn("Secure Boot", text)

    def test_only_what_is_missing(self):
        self.assertEqual(plan_setup(state(missing=("zensmu-bin",))).steps,
                         [["omarchy-pkg-aur-add", "zensmu-bin"]])

    def test_installed_but_unreadable_builds_the_driver(self):
        self.assertEqual(plan_setup(state(missing=())).steps,
                         [["sudo", "zensmu", "driver", "install"]])
        self.assertEqual(plan_setup(state(missing=("dkms",))).steps,
                         [["omarchy-pkg-add", "dkms"], ["sudo", "zensmu", "driver", "install"]])

    def test_nothing_to_do(self):
        self.assertEqual(plan_setup(state(supported=False)).steps, [])
        self.assertEqual(plan_setup(state(fclk_mhz=1800)).steps, [])

    def test_warnings(self):
        text = "\n".join(plan_setup(state(other_driver=True, secure_boot=True)).lines)
        self.assertIn("ryzen_smu-dkms-git", text)
        self.assertIn("Secure Boot is on", text)


    def test_says_what_else_comes_with_it(self):
        text = "\n".join(plan_setup(state()).lines)
        self.assertIn("loads its driver at every start", text)
        self.assertIn("sudo zensmu driver uninstall", text)

    def test_unknown_kernel_headers_are_mentioned(self):
        self.assertIn("restart", "\n".join(plan_setup(state(kernel_headers=None)).lines))
        self.assertNotIn("restart", "\n".join(plan_setup(state()).lines))


class RunTests(unittest.TestCase):
    def run_it(self, plan_state, answer, codes=(), after=None):
        ran, codes = [], list(codes)

        def runner(step):
            ran.append(step)
            return codes.pop(0) if codes else 0
        out = io.StringIO()
        with redirect_stdout(out):
            code = run_setup(plan_state, ask=lambda _prompt: answer, runner=runner, fclk=lambda: after)
        return code, ran, out.getvalue()

    def test_default_answer_installs_nothing(self):
        for answer in ("", "n", "what"):
            code, ran, out = self.run_it(state(), answer)
            self.assertEqual((code, ran), (0, []))
            self.assertIn("Nothing was installed.", out)

    def test_runs_steps_and_reports_fclk(self):
        code, ran, out = self.run_it(state(), "y", after=1800)
        self.assertEqual(code, 0)
        self.assertEqual(len(ran), 2)
        self.assertIn("FCLK reads 1800 MHz", out)

    def test_stops_at_first_failure(self):
        code, ran, out = self.run_it(state(), "y", codes=[1])
        self.assertEqual((code, len(ran)), (1, 1))
        self.assertIn("That step failed", out)

    def test_installed_but_still_unreadable(self):
        code, _, out = self.run_it(state(), "yes", after=None)
        self.assertEqual(code, 1)
        self.assertIn("zensmu driver status", out)

    def test_nothing_to_do_never_asks(self):
        def ask(_):
            raise AssertionError("asked")
        with redirect_stdout(io.StringIO()):
            self.assertEqual(run_setup(state(fclk_mhz=1800), ask=ask, runner=None, fclk=None), 0)


class MissingHelperTests(unittest.TestCase):
    def test_names_the_missing_command(self):
        out = io.StringIO()
        with redirect_stdout(out), mock.patch("onspec.setup.subprocess.run", side_effect=FileNotFoundError):
            self.assertEqual(_run(["omarchy-pkg-add", "dkms"]), 127)
        self.assertIn("omarchy-pkg-add was not found", out.getvalue())


class ReadStateTests(unittest.TestCase):
    def cpu(self, family=25, vendor="AuthenticAMD", flags="sse"):
        return make_probe(files={"/proc/cpuinfo":
            f"vendor_id\t: {vendor}\ncpu family\t: {family}\nmodel\t\t: 33\nflags\t\t: {flags}\n"})

    def test_only_real_ryzens_are_supported(self):
        for probe, want in ((self.cpu(), True), (self.cpu(family=23), True), (self.cpu(family=21), False),
                            (self.cpu(vendor="GenuineIntel", family=6), False),
                            (self.cpu(flags="sse hypervisor"), False)):
            got = read_state(probe, installed=lambda pkg: False, on_path=lambda: False)
            self.assertEqual(got.supported, want)

    def test_any_zensmu_counts_as_installed(self):
        for pkg in ("zensmu", "zensmu-git", "zensmu-bin"):
            got = read_state(self.cpu(), installed=lambda p, pkg=pkg: p == pkg, on_path=lambda: False)
            self.assertEqual(got.missing, ("dkms",), pkg)
        self.assertEqual(read_state(self.cpu(), installed=lambda p: False, on_path=lambda: True).missing, ("dkms",))

    def test_reads_cpu_kernel_and_packages(self):
        probe = make_probe(files={
            "/proc/cpuinfo": "vendor_id\t: AuthenticAMD\ncpu family\t: 25\nmodel\t\t: 33\n",
            "/proc/sys/kernel/osrelease": "7.3.6-17-omarchy\n",
            "/usr/lib/modules/7.3.6-17-omarchy/pkgbase": "linux-omarchy\n"})
        got = read_state(probe, installed=lambda pkg: pkg == HEADERS, on_path=lambda: False)
        self.assertTrue(got.supported)
        self.assertEqual(got.kernel_headers, HEADERS)
        self.assertEqual(got.missing, ("dkms", "zensmu-bin"))
        self.assertIsNone(got.fclk_mhz)

    def test_unknown_kernel_package(self):
        got = read_state(make_probe(files={}), installed=lambda pkg: False, on_path=lambda: False)
        self.assertFalse(got.supported)
        self.assertIsNone(got.kernel_headers)
        self.assertEqual(got.missing, ("dkms", "zensmu-bin"))


ETHTOOL = ("ethtool", "wired adapter firmware versions")
FWUPD = ("fwupd", "update checks for the BIOS, drives, Secure Boot and some USB devices")


class ToolPlanTests(unittest.TestCase):
    """Set up also installs the tools OnSpec can read more with, whichever are missing."""
    def test_tools_install_in_one_step_and_say_what_they_unlock(self):
        plan = plan_setup(state(fclk_mhz=1800, tools=(ETHTOOL, FWUPD)))
        self.assertEqual(plan.steps, [["omarchy-pkg-add", "ethtool", "fwupd"]])
        self.assertFalse(plan.zensmu)
        text = "\n".join(plan.lines)
        self.assertIn("ethtool, for wired adapter firmware versions", text)
        self.assertIn("fwupd, for update checks for the BIOS", text)
        self.assertNotIn("ZenSMU", text)

    def test_tools_are_offered_on_any_computer(self):
        plan = plan_setup(state(supported=False, tools=(FWUPD,)))
        self.assertEqual(plan.steps, [["omarchy-pkg-add", "fwupd"]])
        self.assertNotIn("ZenSMU", "\n".join(plan.lines))

    def test_tools_share_the_package_step_with_zensmus_driver_tools(self):
        plan = plan_setup(state(tools=(ETHTOOL,)))
        self.assertEqual(plan.steps, [["omarchy-pkg-add", "ethtool", "dkms"], ["omarchy-pkg-aur-add", "zensmu-bin"]])
        self.assertTrue(plan.zensmu)
        self.assertIn("ZenSMU, from the AUR), which reads the Infinity Fabric clock (FCLK) and the CPU's power limit",
                      "\n".join(plan.lines))

    def test_nothing_missing_says_so(self):
        for s in (state(supported=False), state(fclk_mhz=1800)):
            self.assertIn("There is nothing to install.", "\n".join(plan_setup(s).lines))


class ToolRunTests(unittest.TestCase):
    run_it = RunTests.run_it

    def test_tools_only_never_report_fclk(self):
        code, ran, out = self.run_it(state(fclk_mhz=1800, tools=(ETHTOOL,)), "y", after=None)
        self.assertEqual((code, ran), (0, [["omarchy-pkg-add", "ethtool"]]))
        self.assertIn("Done.", out)
        self.assertNotIn("FCLK", out)


class ToolStateTests(unittest.TestCase):
    def machine(self, wired=True, wifi=True, **extra):
        files = {"/proc/cpuinfo": "vendor_id\t: GenuineIntel\ncpu family\t: 6\nmodel\t\t: 151\n"}
        if wired:
            files["/sys/class/net/eth0/device/vendor"] = "0x8086\n"
        if wifi:
            files["/sys/class/net/wlan0/device/vendor"] = "0x8086\n"
            files["/sys/class/net/wlan0/wireless/uevent"] = ""
        return make_probe(files={**files, **extra.get("files", {})})

    def tools(self, probe, present=()):
        got = read_state(probe, installed=lambda p: False, on_path=lambda: False,
                         has_command=lambda c: c in present)
        return tuple(package for package, _why in got.tools)

    def test_only_missing_tools_that_apply(self):
        always = ("fwupd", "pciutils", "usbutils")
        self.assertEqual(self.tools(self.machine()), always + ("iw",))
        self.assertEqual(self.tools(self.machine(), present=("fwupdmgr", "lspci", "lsusb")), ("iw",))
        self.assertEqual(self.tools(self.machine(wired=False)), always + ("iw",))
        self.assertEqual(self.tools(self.machine(wired=False, wifi=False)), always)
        self.assertEqual(self.tools(self.machine(), present=("fwupdmgr", "iw", "lspci", "lsusb")), ())

    def test_drive_midi_and_modem_tools_only_where_there_is_one(self):
        for path, package in (("/sys/class/nvme/nvme0/model", "udisks2"),
                              ("/proc/asound/card3/midi0", "alsa-utils"),
                              ("/sys/class/net/wwan0/device/vendor", "modemmanager")):
            files = {path: "0x14c3\n"}
            if "wwan" in path:
                files["/sys/class/net/wwan0/uevent"] = "DEVTYPE=wwan\n"
            probe = self.machine(wired=False, wifi=False, files=files)
            self.assertEqual(self.tools(probe, present=("fwupdmgr", "lspci", "lsusb")), (package,), path)

    def test_a_modem_managers_service_is_turned_on_after_it_is_installed(self):
        plan = plan_setup(state(supported=False, tools=(("modemmanager", "a modem's firmware"),)))
        self.assertEqual(plan.steps, [["omarchy-pkg-add", "modemmanager"],
                                      ["sudo", "systemctl", "enable", "--now", "ModemManager.service"]])
        self.assertIn("ModemManager.service", "\n".join(plan.lines))

    def test_the_readme_lists_every_tool(self):
        import os
        from onspec.setup import TOOLS
        from tests import REPO
        with open(os.path.join(REPO, "README.md")) as f:
            text = f.read()
        for _command, package, _why, _kind in TOOLS:
            self.assertIn(f"| `{package}` |", text)


class AnnounceToolsTests(unittest.TestCase):
    """The first check after installing says once that tools are missing: Omarchy's plugin add can't install any."""
    def setUp(self):
        import tempfile
        self.path = os.path.join(tempfile.mkdtemp(), "tools-announced.json")
        self.sent = []

    def tell(self, needed, delivered=True):
        from onspec.setup import announce_tools
        return announce_tools(needed, lambda *news: self.sent.append(news) or delivered, self.path)

    def test_told_once_and_again_only_for_a_new_tool(self):
        self.tell(["ethtool", "usbutils"])
        self.assertIn("ethtool, usbutils", self.sent[0][1])
        self.tell(["ethtool", "usbutils"])
        self.tell(["ethtool"])
        self.assertEqual(len(self.sent), 1)
        self.tell(["ethtool", "iw"])
        self.assertEqual(len(self.sent), 2)

    def test_nothing_missing_says_nothing(self):
        self.tell([])
        self.assertEqual(self.sent, [])

    def test_a_notification_that_was_not_delivered_is_tried_again(self):
        self.tell(["ethtool"], delivered=False)
        self.tell(["ethtool"])
        self.assertEqual(len(self.sent), 2)


class SetupNeededTests(unittest.TestCase):
    """What the panel's top-level Set up button counts: one name per thing Set up would install."""
    def test_tools_and_zensmu(self):
        from onspec.setup import setup_needed
        got = setup_needed(state(tools=(("ethtool", "wired"), ("fwupd", "updates"))))
        self.assertEqual(got, ["ethtool", "fwupd", "ZenSMU"])

    def test_zensmu_only_when_fclk_cant_be_read_on_a_ryzen(self):
        from onspec.setup import setup_needed
        self.assertEqual(setup_needed(state(fclk_mhz=1800, tools=(("iw", "wifi"),))), ["iw"])
        self.assertEqual(setup_needed(state(supported=False)), [])

    def test_nothing_needed(self):
        from onspec.setup import setup_needed
        self.assertEqual(setup_needed(state(fclk_mhz=1800)), [])


REFRESH = ["sudo", "systemctl", "enable", "--now", "fwupd-refresh.timer"]


class RefreshTests(unittest.TestCase):
    """fwupd's own daily catalog refresh: without it, checks compare against an old catalog."""
    def test_refresh_off_adds_step(self):
        from onspec.setup import setup_needed
        plan = plan_setup(state(fclk_mhz=1800, refresh_off=True))
        self.assertEqual(plan.steps, [REFRESH])
        self.assertIn("fwupd-refresh.timer", "\n".join(plan.lines))
        self.assertEqual(setup_needed(state(fclk_mhz=1800, refresh_off=True)), ["fwupd catalog refresh"])

    def test_refresh_on_no_step(self):
        self.assertEqual(plan_setup(state(fclk_mhz=1800, refresh_off=False)).steps, [])

    def test_fwupd_missing_installs_then_enables(self):
        plan = plan_setup(state(fclk_mhz=1800, refresh_off=True, tools=(("fwupd", "updates"),)))
        self.assertEqual(plan.steps, [["omarchy-pkg-add", "fwupd"], REFRESH])

    def test_refresh_comes_after_zensmu(self):
        plan = plan_setup(state(refresh_off=True))
        self.assertEqual(plan.steps[-1], REFRESH)
        self.assertTrue(plan.zensmu)
        lines = plan.lines
        at = next(i for i, line in enumerate(lines) if "fwupd-refresh.timer" in line)
        self.assertGreater(at, lines.index("This will install:"))
        self.assertLess(at, next(i for i, line in enumerate(lines) if line.startswith("ZenSMU can also")))
        self.assertTrue(lines[at - 1].startswith("  - "))

    def test_read_state_asks_whether_the_timer_is_on(self):
        probe = make_probe(files={})
        on = read_state(probe, installed=lambda p: False, on_path=lambda: False, refresh_enabled=lambda: True)
        off = read_state(probe, installed=lambda p: False, on_path=lambda: False, refresh_enabled=lambda: False)
        self.assertEqual((on.refresh_off, off.refresh_off), (False, True))


class TrimmingTests(unittest.TestCase):
    """Weekly SSD trimming: Set up turns on the system's own timer for it."""
    STEP = ["sudo", "systemctl", "enable", "--now", "fstrim.timer"]

    def test_turned_on_by_set_up(self):
        from onspec.setup import setup_needed
        s = state(fclk_mhz=1800, trim_off=True, refresh_off=True)
        self.assertEqual(plan_setup(s).steps, [REFRESH, self.STEP])
        self.assertIn("fstrim.timer", "\n".join(plan_setup(s).lines))
        self.assertEqual(setup_needed(s), ["fwupd catalog refresh", "weekly SSD trimming"])

    def test_only_offered_for_an_ssd_that_is_not_trimmed(self):
        nvme = {"/sys/class/nvme/nvme0/model": "SSD\n"}
        hard = {"/sys/block/sda/queue/rotational": "1\n", "/sys/block/sda/device/model": "HDD\n"}
        for files, timer, options, want in ((nvme, "disabled\n", "rw", True), (nvme, "enabled\n", "rw", False),
                                            (nvme, "disabled\n", "rw,discard=async", False),
                                            (hard, "disabled\n", "rw", False)):
            probe = make_probe(files=files, commands={"fstrim-timer": timer, "findmnt-root": options})
            got = read_state(probe, installed=lambda p: False, on_path=lambda: False, refresh_enabled=lambda: True)
            self.assertEqual(got.trim_off, want, (files, timer, options))


class TimerOnlyWordingTests(unittest.TestCase):
    def test_turning_on_the_timer_alone_isnt_an_install(self):
        import io
        from contextlib import redirect_stdout
        asked, out = [], io.StringIO()
        with redirect_stdout(out):
            run_setup(state(fclk_mhz=1800, refresh_off=True), ask=lambda q: asked.append(q) or "n")
        self.assertEqual(asked, ["Turn it on now? [y/N] "])
        self.assertIn("Nothing was changed.", out.getvalue())
        self.assertNotIn("installed", out.getvalue())
