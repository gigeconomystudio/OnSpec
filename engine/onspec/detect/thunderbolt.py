# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Thunderbolt and USB4 devices from sysfs, and the PCI devices each one carries.

Linux doesn't link a Thunderbolt device to the PCI devices it carries, so they are matched by
place: a PCI device behind a port for plug-in devices is "removable", and each Thunderbolt
device adds a PCIe switch (an upstream and a downstream port) on the way to it. The number of
removable bridges above a device says how many cables away it is, and the route in a Thunderbolt
device's name says the same of it. Reads sysfs only."""
import os
import re

from onspec.model import ThunderboltDevice

TB = "/sys/bus/thunderbolt/devices"
PCI = "/sys/bus/pci/devices"


def _text(probe, path):
    text = probe.read(path)
    return " ".join(text.split()) if text and text.strip() else None


def _number(text, kind=float):
    m = re.match(r"\s*([\d.]+)", text or "")
    try:
        return kind(float(m[1])) if m else None
    except ValueError:
        return None


def removable(probe, dev_path):
    return (probe.read(f"{dev_path.rstrip('/')}/removable") or "").strip() == "removable"


def _cables(probe, dev_path):
    """How many Thunderbolt devices a PCI device sits behind, from the removable bridges above it."""
    bridges, parent, seen = 0, probe.pci_parent(dev_path), set()
    while parent and parent not in seen and removable(probe, parent):
        seen.add(parent)
        bridges += 1
        parent = probe.pci_parent(parent)
    return (bridges + 1) // 2


def _devices(probe):
    out = []
    for path in probe.glob(f"{TB}/*"):
        name = os.path.basename(path)
        uevent = probe.read(f"{path}/uevent") or ""
        if not re.fullmatch(r"\d+-[0-9a-f]+", name) or name.endswith("-0"):
            continue        # domains, retimers, a computer's services and the computer's own ports
        if not re.search(r"^DEVTYPE=thunderbolt_device$", uevent, re.M) \
                or re.search(r"^USB4_TYPE=host$", uevent, re.M):
            continue        # another computer on the cable (thunderbolt_xdomain) isn't a device
        authorized = _number(probe.read(f"{path}/authorized"), int)
        out.append(ThunderboltDevice(
            name=name,
            vendor_name=_text(probe, f"{path}/vendor_name"),
            device_name=_text(probe, f"{path}/device_name"),
            generation=_number(probe.read(f"{path}/generation"), int),
            lane_gbps=_number(probe.read(f"{path}/rx_speed")),
            lanes=_number(probe.read(f"{path}/rx_lanes"), int),
            authorized=None if authorized is None else authorized > 0))
    return out


def detect_thunderbolt(probe):
    devices = _devices(probe)
    connected = [d for d in devices if d.authorized]
    if not connected:
        return devices
    for cls_path in probe.glob(f"{PCI}/*/class"):
        dev = os.path.dirname(cls_path)
        if (probe.read(cls_path) or "").strip().startswith("0x0604") or not removable(probe, dev):
            continue        # bridges are the devices' own switches
        cables = _cables(probe, dev)
        there = [d for d in connected if d.depth == cables]
        owner = there[0] if len(there) == 1 else connected[0] if len(connected) == 1 else None
        if owner is not None:
            owner.pci.append(os.path.basename(dev))
    return devices
