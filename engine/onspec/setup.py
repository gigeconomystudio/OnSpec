# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The one-time Set up step: installs the tools OnSpec reads more with, and on a
Ryzen what reading FCLK and the CPU's power limit needs.

OnSpec itself never runs as root. This runs Omarchy's own package helpers in a
terminal the user can see, after saying what they install and asking; those
helpers ask for the password themselves."""
import json
import os
import pathlib
import shutil
import subprocess
from dataclasses import dataclass, field

from onspec.detect.cpu import detect_cpu, detect_platform
from onspec.detect.smu import SETUP_HELPS, UNSUPPORTED, fclk_reading
from onspec.detect.network import detect_nics
from onspec.detect.storage import has_ssd, read_trim
from onspec.state import locked, state_dir

ZENSMU = "zensmu-bin"
ZENSMU_PACKAGES = ("zensmu-bin", "zensmu", "zensmu-git")   # they conflict with each other
FIRST_RYZEN_FAMILY = 23

# OnSpec's default tools: (command, package, what OnSpec reads with it, what the computer must have for it
# to be of use, or None for every computer). README.md lists the same ones.
TOOLS = (
    ("fwupdmgr", "fwupd", "update checks for the BIOS, drives, Secure Boot and some USB devices", None),
    ("lspci", "pciutils", "names of graphics and network parts", None),
    ("lsusb", "usbutils", "names of USB devices and the Bluetooth adapter", None),
    ("iw", "iw", "the Wi-Fi link speed", "wifi"),
    ("udisksctl", "udisks2", "NVMe drive health", "nvme"),
    ("amidi", "alsa-utils", "MIDI device firmware versions", "midi"),
    ("mmcli", "modemmanager", "a mobile broadband modem's state and firmware", "wwan"),
)
SERVICES = {"modemmanager": "ModemManager.service"}     # packages that read nothing until their service is on


@dataclass
class State:
    supported: bool                # a Ryzen this computer really has, not a virtual machine's
    fclk_mhz: int | None
    kernel_headers: str | None     # the running kernel's headers package
    missing: tuple                 # of dkms, the headers and zensmu-bin
    other_driver: bool             # ryzen_smu-dkms-git is installed
    secure_boot: bool
    tools: tuple = ()              # of (package, what it unlocks), missing and useful here
    refresh_off: bool = False      # fwupd's daily catalog refresh (fwupd-refresh.timer) isn't on
    trim_off: bool = False         # there is an SSD, and nothing trims it
    smu: str = "absent"            # what ZenSMU answered when asked for FCLK (detect/smu.py)
    zensmu_tried: bool = True      # OnSpec's own record has ZenSMU tried on this processor (its profile)


@dataclass
class Plan:
    lines: list = field(default_factory=list)
    steps: list = field(default_factory=list)
    zensmu: bool = False           # ZenSMU is set up, so FCLK is read afterwards


def _installed(package):
    try:
        return subprocess.run(["pacman", "-Q", "--", package], capture_output=True).returncode == 0
    except OSError:
        return False


def _zensmu_on_path():
    return shutil.which("zensmu") is not None


REFRESH_TIMER = "fwupd-refresh.timer"
REFRESH_STEP = ["sudo", "systemctl", "enable", "--now", REFRESH_TIMER]
REFRESH_NAME = "fwupd catalog refresh"
TRIM_TIMER = "fstrim.timer"
TRIM_STEP = ["sudo", "systemctl", "enable", "--now", TRIM_TIMER]
TRIM_NAME = "weekly SSD trimming"


def _switches(state):
    """The system's own timers Set up would turn on here: (name, what it says, step)."""
    out = []
    if state.refresh_off:
        out.append((REFRESH_NAME, f"  - turn on fwupd's daily catalog refresh ({REFRESH_TIMER}), so checks see new firmware",
                    REFRESH_STEP))
    if state.trim_off:
        out.append((TRIM_NAME, f"  - turn on weekly SSD trimming ({TRIM_TIMER}), which may keep the drive fast as it fills up",
                    TRIM_STEP))
    return out


def _refresh_enabled():
    try:
        done = subprocess.run(["systemctl", "is-enabled", REFRESH_TIMER], capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        return True           # can't tell: don't offer to change it
    return done.stdout.strip() == "enabled"


def _has_command(command):
    return shutil.which(command) is not None


def missing_tools(probe, has_command=_has_command):
    kinds = {nic.kind for nic in detect_nics(probe)}
    if probe.glob("/sys/class/nvme/nvme*"):
        kinds.add("nvme")
    if probe.glob("/proc/asound/card*/midi*"):
        kinds.add("midi")
    return tuple((package, why) for command, package, why, kind in TOOLS
                 if (kind is None or kind in kinds) and not has_command(command))


def read_state(probe, installed=_installed, on_path=_zensmu_on_path, has_command=_has_command,
               refresh_enabled=_refresh_enabled, tried=None):
    """tried: has ZenSMU been tried on this processor, a bool or ProfileSet.zensmu_tried. Set up
    offers it either way, and says so where it hasn't."""
    cpu = detect_cpu(probe)
    tried = tried(cpu) if callable(tried) else bool(tried)
    fclk_mhz, smu, _said = fclk_reading(probe)
    have_zensmu = any(installed(p) for p in ZENSMU_PACKAGES) or on_path()
    release = (probe.read("/proc/sys/kernel/osrelease") or "").strip()
    base = (probe.read(f"/usr/lib/modules/{release}/pkgbase") or "").strip() if release else ""
    headers = f"{base}-headers" if base else None
    missing = [p for p in ("dkms", headers) if p and not installed(p)]
    if not have_zensmu:
        missing.append(ZENSMU)
    return State(supported=(cpu.vendor == "AuthenticAMD" and (cpu.family or 0) >= FIRST_RYZEN_FAMILY
                            and "hypervisor" not in cpu.flags),
                 fclk_mhz=fclk_mhz, smu=smu, zensmu_tried=tried, kernel_headers=headers, missing=tuple(missing),
                 other_driver=installed("ryzen_smu-dkms-git"),
                 secure_boot=detect_platform(probe).secure_boot is True,
                 tools=missing_tools(probe, has_command), refresh_off=not refresh_enabled(),
                 trim_off=read_trim(probe)[0] is False and has_ssd(probe))


def _zensmu_wanted(state):
    """ZenSMU is worth setting up where it or its driver is missing, not where it has already said
    it doesn't read this processor."""
    return state.supported and state.fclk_mhz is None and state.smu in SETUP_HELPS


def setup_needed(state):
    """One name per thing Set up would install here: what the panel's Set up button counts."""
    return ([package for package, _why in state.tools] + (["ZenSMU"] if _zensmu_wanted(state) else [])
            + [name for name, _line, _step in _switches(state)])


def announce_tools(needed, send, path=None):
    """Omarchy's plugin add can't install packages, so the first check says what Set up would install:
    one notification, and another only when something not named before is missing (a new OnSpec's new
    tool). send(headline, text) answers whether it was delivered; if not, it's tried next time."""
    path = pathlib.Path(path or state_dir() / "tools-announced.json")
    if not needed:
        return
    with locked(path):
        try:
            told = json.loads(path.read_text())
        except (OSError, ValueError):
            told = []
        told = [x for x in told if isinstance(x, str)] if isinstance(told, list) else []
        if set(needed) <= set(told):
            return
        if not send("OnSpec can check more of this computer",
                    f"Open OnSpec and press Set up to add: {', '.join(needed)}"):
            return
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(sorted({*told, *needed}), indent=1) + "\n")
        os.replace(tmp, path)


def _with_switches(plan, state):
    """The timers to turn on, last: fwupd's comes after fwupd itself if Set up installs it."""
    for _name, line, step in _switches(state):
        plan.lines.append(line)
        plan.steps.append(step)
    return plan


def plan_setup(state):
    zensmu = _zensmu_wanted(state)
    if not zensmu and not state.tools and _switches(state):
        return _with_switches(Plan(["OnSpec can turn on what this computer is missing.", "", "This will:"]), state)
    if not zensmu and not state.tools:
        if not state.supported:
            return Plan(["OnSpec has every tool it can use here. (Reading FCLK is only for AMD Ryzen computers, "
                         "not virtual machines.) There is nothing to install."])
        if state.fclk_mhz is None:
            return Plan(["ZenSMU is installed, but it doesn't read this processor yet, so FCLK and the CPU's "
                         "power limit stay unread for now. There is nothing to install."
                         if state.smu == UNSUPPORTED else
                         "ZenSMU is installed, but it gave no reading. \"zensmu doctor\" says what is wrong. "
                         "There is nothing to install."])
        return Plan([f"FCLK already reads {state.fclk_mhz} MHz, and OnSpec has every tool it can use. "
                     "There is nothing to install."])
    official = [p for p, _why in state.tools] + ([p for p in state.missing if p != ZENSMU] if zensmu else [])
    lines = ["OnSpec can check more of this computer with a few more tools.", "", "This will install:"]
    lines += [f"  - {package}, for {why}" for package, why in state.tools]
    steps = [["omarchy-pkg-add", *official]] if official else []
    for service in [SERVICES[package] for package, _why in state.tools if package in SERVICES]:
        lines.append(f"  - and turn on {service}, which it works through")
        steps.append(["sudo", "systemctl", "enable", "--now", service])
    if not zensmu:
        return _with_switches(Plan(lines, steps), state)
    driver_tools = [p for p in state.missing if p != ZENSMU]
    if driver_tools:
        lines.append(f"  - {' and '.join(driver_tools)}, to build a driver for your kernel")
    if ZENSMU in state.missing:
        lines.append(f"  - {ZENSMU} (ZenSMU, from the AUR), which reads the Infinity Fabric clock (FCLK) "
                     "and the CPU's power limit, with its ryzen_smu driver")
        steps.append(["omarchy-pkg-aur-add", ZENSMU])
    else:
        lines.append("  - ZenSMU's ryzen_smu driver (ZenSMU itself is already installed)")
        steps.append(["sudo", "zensmu", "driver", "install"])
    if not state.zensmu_tried:
        lines += ["", "OnSpec hasn't tried ZenSMU on this processor. ZenSMU reads the processor's own",
                  "management unit, and it may not read this one: OnSpec asks it once and keeps its answer.",
                  "Save your work first."]
    lines += ["", "ZenSMU can also change CPU settings. OnSpec only uses it to read.",
              "It is made by someone else; OnSpec is not connected to it.",
              "It loads its driver at every start. To undo that: sudo zensmu driver uninstall"]
    if state.kernel_headers is None:
        lines += ["", "The headers for the running kernel could not be identified, and the driver needs them.",
                  "If you updated since the last start, restart first and run Set up again."]
    if state.other_driver:
        lines += ["", "You already have ryzen_smu-dkms-git. ZenSMU uses that driver and leaves it as it is."]
    if state.secure_boot:
        lines += ["", "Secure Boot is on, so the driver will not load until its signing key is enrolled.",
                  "\"zensmu driver status\" shows how."]
    plan = Plan(lines, steps, zensmu=True)
    if _switches(state):     # with the other installs, before ZenSMU's notes
        at = next((i for i in range(3, len(lines)) if lines[i] == ""), len(lines))
        plan = _with_switches(Plan(lines[:at], steps, zensmu=True), state)
        plan.lines += lines[at:]
    return plan


def _run(step):
    try:
        return subprocess.run(step).returncode
    except OSError:
        print(f"{step[0]} was not found or could not be started.")
        return 127


def run_setup(state, ask=input, runner=_run, fclk=None, smu=None):
    plan = plan_setup(state)
    print("\n".join(plan.lines))
    if not plan.steps:
        return 0
    print()
    installs = any(step not in (REFRESH_STEP, TRIM_STEP) for step in plan.steps)   # or only turns timers on
    try:
        answer = ask("Install now? [y/N] " if installs else "Turn it on now? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        print("Nothing was installed." if installs else "Nothing was changed.")
        return 0
    for step in plan.steps:
        print(f"\n> {' '.join(step)}", flush=True)
        if runner(step) != 0:
            print("\nThat step failed, so Set up stopped there. The messages above say why.")
            return 1
    if not plan.zensmu:
        print("\nDone. Run Re-check to see what OnSpec reads now.")
        return 0
    value = fclk()
    if value is None and smu is not None and smu() == UNSUPPORTED:
        print("\nInstalled. ZenSMU doesn't read this processor yet, so FCLK and the CPU's power limit "
              "stay unread for now. There is nothing else to set up; a newer ZenSMU may read it.")
        return 0
    if value is None:
        print("\nInstalled, but FCLK still can't be read. A restart may be needed. "
              "\"zensmu driver status\" shows what is missing.")
        return 1
    print(f"\nDone. FCLK reads {value} MHz.")
    return 0
