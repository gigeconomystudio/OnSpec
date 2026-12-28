# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""PCI Express link state and BAR sizes from sysfs."""
import re

from onspec.model import PciLink

GT_TO_GEN = {2.5: 1, 5.0: 2, 8.0: 3, 16.0: 4, 32.0: 5, 64.0: 6}


def _gen(text):
    m = re.match(r"\s*([\d.]+)\s*GT/s", text or "")
    return GT_TO_GEN.get(float(m[1])) if m else None


def _width(text):
    try:
        width = int((text or "").strip())
    except ValueError:
        return None
    return width or None


def pci_id(text):
    """'0x10de\\n' -> '10de' (lower-case hex, no prefix)."""
    if not text:
        return None
    text = text.strip().lower()
    return text[2:] if text.startswith("0x") else text or None


def read_link(probe, dev_path):
    dev_path = dev_path.rstrip("/")
    parent = probe.pci_parent(dev_path)
    return PciLink(
        cur_gen=_gen(probe.read(f"{dev_path}/current_link_speed")),
        cur_width=_width(probe.read(f"{dev_path}/current_link_width")),
        max_gen=_gen(probe.read(f"{dev_path}/max_link_speed")),
        max_width=_width(probe.read(f"{dev_path}/max_link_width")),
        port_max_gen=_gen(probe.read(f"{parent}/max_link_speed")) if parent else None,
        port_max_width=_width(probe.read(f"{parent}/max_link_width")) if parent else None,
    )


def bar_max_mib(probe, dev_path):
    largest = 0
    for line in (probe.read(f"{dev_path.rstrip('/')}/resource") or "").splitlines():
        parts = line.split()
        if len(parts) < 2:
            continue
        try:
            start, end = int(parts[0], 16), int(parts[1], 16)
        except ValueError:
            continue
        if end > start:
            largest = max(largest, end - start + 1)
    return largest // 2**20 if largest else None
