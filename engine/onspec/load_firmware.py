# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Update All's own step: firmware a Realtek USB network adapter's driver asked for and didn't find.

The r8152 driver loads the firmware from a file each time it starts an adapter; nothing is written
to the adapter for good. So the update is the file's package, then the driver let go of that one
adapter and take it back, which makes it ask again. OnSpec never runs as root: the package helper
and sudo ask for the password themselves, in the terminal the panel opened."""
import subprocess
import time

from onspec.detect.network import R8152, detect_nics, usb_interface

PACKAGE = "linux-firmware-realtek"
FIRMWARE = "/usr/lib/firmware"
WAIT_SECONDS = 15


def _run(step, text=None):
    """A step's exit code. text goes to its standard input; sudo reads the password from the terminal."""
    try:
        return subprocess.run(step, input=text, text=True,
                              stdout=subprocess.DEVNULL if text is not None else None).returncode
    except OSError:
        print(f"{step[0]} was not found or could not be started.")
        return 127


def _on_disk(probe, file):
    return any(probe.exists(f"{FIRMWARE}/{file}{end}") for end in ("", ".zst", ".xz"))


def _restart(interface, runner):
    """Let go of one adapter and take it back: whether the driver has it again."""
    print(f"\n> restart the adapter (r8152, USB {interface})", flush=True)
    if runner(["sudo", "tee", f"{R8152}/unbind"], interface) != 0:
        return False
    return any(runner(["sudo", "tee", f"{R8152}/bind"], interface) == 0 for _ in range(2))


def _loaded(probe, interface, sleep):
    """The version the adapter reports once its driver has loaded the file, or None."""
    for _ in range(WAIT_SECONDS):
        nic = next((n for n in detect_nics(probe) if n.driver == "r8152"
                    and usb_interface(probe, n.name) == interface), None)
        if nic is not None and nic.firmware:
            return nic.firmware
        sleep(1)
    return None


def run_load(probe, profiles, runner=_run, sleep=time.sleep):
    waiting = []
    for nic in detect_nics(probe):
        if nic.missing_firmware:
            profile = profiles.for_nic(nic)
            waiting.append((profile.name if profile else nic.model or nic.name, nic.missing_firmware,
                            usb_interface(probe, nic.name)))
    if not waiting:
        print("No network adapter here is missing its firmware. There is nothing to install.")
        return 0
    print("Firmware to load:")
    for name, file, _interface in waiting:
        print(f"  - {name}: {file}, from {PACKAGE}")
    print("\nKeep the adapter connected. Its network connection drops for a few seconds.")
    if not all(_on_disk(probe, file) for _name, file, _interface in waiting):
        step = ["omarchy-pkg-add", PACKAGE]
        print(f"\n> {' '.join(step)}", flush=True)
        if runner(step) != 0:
            print("\nThe package did not install, so nothing else was changed. The messages above say why. "
                  "If it was not found, update the system first (Update → Omarchy).")
            return 1
    failed = False
    for name, file, interface in waiting:
        if not _on_disk(probe, file):
            print(f"\n{name}: {PACKAGE} doesn't have {file}, so there is nothing to load.")
            failed = True
        elif not _restart(interface, runner):
            print(f"\n{name}: the adapter could not be restarted. The firmware is installed: "
                  "unplug the adapter and plug it back in, or restart the computer, to load it.")
            failed = True
        else:
            version = _loaded(probe, interface, sleep)
            print(f"\n{name}: now running {version}." if version else
                  f"\n{name}: the firmware is installed, but the adapter doesn't report it yet. "
                  "Restart the computer, then check again.")
            failed = failed or not version
    return 1 if failed else 0
