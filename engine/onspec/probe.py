# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The one place OnSpec reads the system from: the live machine or a fixture.

Every external program OnSpec runs is listed in COMMANDS (docs/licensing.md,
rule 4). A fixture is a directory with fs/ (a copy of the files read) and
cmd/ (the output of each command, named by fixture_name).
"""
import glob as globlib
import os
import re
import subprocess
import sys

from onspec.bluetooth import chip_version
from onspec.ddc import monitor_version
from onspec.ethtool import driver_info
from onspec.midi import identity, request

COMMANDS = {
    "udevadm-dmi": lambda: ["udevadm", "info", "-p", "/sys/devices/virtual/dmi/id"],
    "nvidia-smi": lambda: [
        "nvidia-smi",
        "--query-gpu=pci.bus_id,name,driver_version,vbios_version,"
        "power.default_limit,power.limit,pcie.link.gen.max,"
        "pcie.link.width.max,pcie.link.width.current,memory.total",
        "--format=csv,noheader,nounits"],
    "hyprctl-monitors": lambda: ["hyprctl", "monitors", "all", "-j"],
    "iw-link": lambda dev: ["iw", "dev", dev, "link"],
    "udisks-objects": lambda: [
        "busctl", "--system", "--json=short", "call", "org.freedesktop.UDisks2",
        "/org/freedesktop/UDisks2", "org.freedesktop.DBus.ObjectManager",
        "GetManagedObjects"],
    "udisks-smart": lambda obj: [
        "busctl", "--system", "--json=short", "call", "org.freedesktop.UDisks2",
        obj, "org.freedesktop.UDisks2.NVMe.Controller", "SmartGetAttributes",
        "a{sv}", "0"],
    "fstrim-timer": lambda: ["systemctl", "is-enabled", "fstrim.timer"],
    "findmnt-root": lambda: ["findmnt", "-no", "OPTIONS", "/"],
    "zensmu-telemetry": lambda: ["zensmu", "--json", "telemetry"],
    "zensmu-limits": lambda: ["zensmu", "--json", "pbo", "get"],
    "kernel-log": lambda: ["journalctl", "-k", "-b", "-q", "-o", "cat", "--no-pager"],
    # the same log with each line's time: asked only when it holds an error, and never kept in a snapshot
    "kernel-log-timed": lambda: ["journalctl", "-k", "-b", "-q", "-o", "short-iso", "--no-pager"],
    "fwupd-updates": lambda: ["fwupdmgr", "get-updates", "--json", "--no-unreported-check",
                              "--no-metadata-check"],    # never goes online
    "fwupd-devices": lambda: ["fwupdmgr", "get-devices", "--json", "--no-unreported-check"],
    "fwupd-remotes": lambda: ["fwupdmgr", "get-remotes", "--json"],     # when the catalog was downloaded
    "mmcli-modem": lambda: ["mmcli", "-m", "any", "--output-json"],     # a mobile broadband modem's firmware
    "pacman-repos": lambda: ["env", "LC_ALL=C", "pacman", "-Sl"],   # the local repo database; never goes online
    "lspci-device": lambda bus: ["lspci", "-mm", "-s", bus],     # a device's name from the PCI database
    "lsusb-device": lambda usb_id: ["lsusb", "-d", usb_id],     # a device's name from the USB database
    "midi-identity": request,       # run by READERS' identity, which waits for a busy port
    "apple-gpu": lambda: [sys.executable, "-I", os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                                             "detect", "apple_gpu.py")],
    "notify": lambda headline, text: [
        "omarchy-notification-send", "--app-name", "OnSpec", "-g", "\U000F08A8", "-u", "normal",
        headline, text, "--exec", "omarchy-shell", "gigeconomystudio.onspec", "open"],
}

# Read by OnSpec's own code; recorded in a fixture's cmd/ like a command's output.
READERS = {
    "ethtool-info": driver_info,
    "midi-identity": identity,              # sent only to a device whose profile names it
    "monitor-version": monitor_version,     # asked only of a monitor whose profile names it
    "bluetooth-version": chip_version,      # asked only of an Apple Silicon Mac's chip
}

_PCI_ADDR = re.compile(r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-9a-f]$")


def fixture_name(key, args):
    """File name under cmd/ for a command and its arguments."""
    if not args:
        return key + ".txt"
    return key + "__" + re.sub(r"[^A-Za-z0-9._-]", "_", "_".join(args)) + ".txt"


SAYS_WHY = ("zensmu-telemetry", "zensmu-limits")    # tools whose failure is an answer: "not on this processor"


def _refusal(done):
    """The one line of JSON a tool refused with, or "" when it failed without one."""
    for line in reversed(f"{done.stdout or ''}\n{done.stderr or ''}".splitlines()):
        if line.strip().startswith("{"):
            return line.strip()
    return ""


class Probe:
    """Reads files and runs commands, live (root="/") or from a fixture."""

    def __init__(self, root="/", commands_dir=None):
        self.root = os.path.abspath(root)
        self.commands_dir = commands_dir

    @property
    def live(self):
        return self.commands_dir is None

    def _real(self, path):
        if self.root == "/":
            return path
        return os.path.join(self.root, path.lstrip("/"))

    def read_bytes(self, path):
        try:
            with open(self._real(path), "rb") as f:
                return f.read()
        except OSError:
            return None

    def read(self, path):
        data = self.read_bytes(path)
        if data is None:
            return None
        return data.decode("utf-8", errors="replace")

    def exists(self, path):
        return os.path.exists(self._real(path))

    def glob(self, pattern):
        matches = globlib.glob(self._real(pattern))
        if self.root != "/":
            matches = ["/" + os.path.relpath(m, self.root) for m in matches]
        return sorted(matches)

    def run(self, key, *args):
        if self.commands_dir is not None:      # a fixture never runs a command, even when a test calls it live
            try:
                with open(os.path.join(self.commands_dir, fixture_name(key, args))) as f:
                    return f.read()
            except OSError:
                return None
        if key in READERS:
            return READERS[key](*args)
        build = COMMANDS.get(key)
        if build is None:
            return None
        try:
            done = subprocess.run(build(*args), capture_output=True, text=True,
                                  errors="replace", timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            return None
        if done.returncode != 0:
            return _refusal(done) if key in SAYS_WHY else None
        return done.stdout

    def pci_parent(self, dev_path):
        if not self.live:
            text = self.read(dev_path.rstrip("/") + "/parent")
            return text.strip() if text else None
        try:
            parent = os.path.dirname(os.path.realpath(dev_path))
        except OSError:
            return None
        return parent if _PCI_ADDR.match(os.path.basename(parent)) else None


class RecordingProbe:
    """Wraps a Probe and remembers everything read through it, so the same
    reads can be replayed later from a fixture directory (see write)."""

    def __init__(self, inner):
        self.inner = inner
        self.files = {}       # path -> bytes
        self.dirs = set()     # paths that must exist (directories, devices)
        self.commands = {}    # fixture file name -> output

    @property
    def live(self):
        return self.inner.live

    def read_bytes(self, path):
        data = self.inner.read_bytes(path)
        if data is not None:
            self.files[path] = data
        return data

    def read(self, path):
        data = self.read_bytes(path)
        return None if data is None else data.decode("utf-8", errors="replace")

    def exists(self, path):
        found = self.inner.exists(path)
        if found:
            self.dirs.add(path)
        return found

    def glob(self, pattern):
        matches = self.inner.glob(pattern)
        self.dirs.update(matches)
        return matches

    def run(self, key, *args):
        out = self.inner.run(key, *args)
        if out is not None:
            self.commands[fixture_name(key, args)] = out
        return out

    def pci_parent(self, dev_path):
        parent = self.inner.pci_parent(dev_path)
        if parent:
            self.files[dev_path.rstrip("/") + "/parent"] = (parent + "\n").encode()
            self.dirs.add(parent)
        return parent

    def write(self, dest):
        """Write fs/ and cmd/ under dest, laid out as a fixture Probe expects."""
        fs = os.path.abspath(os.path.join(dest, "fs"))
        cmd = os.path.join(dest, "cmd")
        os.makedirs(fs, exist_ok=True)
        os.makedirs(cmd, exist_ok=True)

        def target(path):
            full = os.path.normpath(os.path.join(fs, path.lstrip("/")))
            return full if full.startswith(fs + os.sep) else None

        for path, data in sorted(self.files.items()):
            full = target(path)
            if full is None:
                continue
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, "wb") as f:
                f.write(data)
        for path in sorted(self.dirs):
            full = target(path)
            if full is not None and not os.path.exists(full):
                os.makedirs(full, exist_ok=True)
        # git drops empty directories, and their presence can be the signal
        # (a network interface's "wireless" directory, for example).
        for here, dirs, files in os.walk(fs):
            if not dirs and not files:
                open(os.path.join(here, ".keep"), "w").close()
        for name, text in sorted(self.commands.items()):
            with open(os.path.join(cmd, name), "w") as f:
                f.write(text)
