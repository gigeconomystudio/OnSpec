# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Devices without a driver."""
import os
import re
import shlex

from onspec.detect.pci import pci_id
from onspec.model import PciDevice

# PCI classes a person would miss. Bridges, sensors and the like often have no
# driver and need none.
WANTED = (("0x01", "storage controller"), ("0x02", "network device"), ("0x03", "graphics card"),
          ("0x04", "sound or video device"), ("0x0c03", "USB controller"), ("0x0d", "wireless device"))


_COMPANY = re.compile(r",? (Inc\.?|Corp\.?|Corporation|Co\.,? Ltd\.?|Ltd\.?|Limited|Technology|Technologies)\b.*$")


def _named(probe, bus_id):
    """The PCI list's name for a device, as lspci gives it, with the maker's short name ("AMD" of
    "Advanced Micro Devices, Inc. [AMD]"); None when the list doesn't know the device."""
    try:
        fields = shlex.split((probe.run("lspci-device", bus_id) or "").strip())
    except ValueError:
        return None
    if len(fields) < 4 or not fields[3] or fields[3].startswith("Device "):
        return None
    short = re.search(r"\[([^\]]+)\]\s*$", fields[2])
    maker = short[1] if short else _COMPANY.sub("", fields[2]).strip()
    return f"{maker} {fields[3]}".strip()


def detect_undriven(probe):
    paths = probe.glob("/sys/bus/pci/devices/*/class")
    if not paths:
        return None
    out = []
    for path in paths:
        cls, dev = (probe.read(path) or "").strip(), os.path.dirname(path)
        kind = next((name for prefix, name in WANTED if cls.startswith(prefix)), None)
        if kind and not probe.exists(f"{dev}/driver"):
            out.append(PciDevice(os.path.basename(dev), kind, pci_id(probe.read(f"{dev}/vendor")),
                                 pci_id(probe.read(f"{dev}/device")), _named(probe, os.path.basename(dev))))
    return out
