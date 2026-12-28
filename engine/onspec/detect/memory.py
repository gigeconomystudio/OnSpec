# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Memory modules from the firmware's DMI table, as systemd-udev exposes it
(readable without root)."""
import re

from onspec.model import Dimm

_LINE = re.compile(r"^E: MEMORY_DEVICE_(\d+)_([A-Z_]+)=(.*)$")


def _int(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _said(value):
    """A field the firmware filled with a placeholder says nothing."""
    return None if (value or "").strip().lower() in ("", "not specified", "unknown", "none") else value


def _serial(value):
    """A module's serial number; many boards report zeros instead of reading it."""
    value = _said(value)
    return value if value and value.strip("0fFxX ") else None


def detect_dimms(probe):
    devices = {}
    for line in (probe.run("udevadm-dmi") or "").splitlines():
        m = _LINE.match(line.strip())
        if m:
            devices.setdefault(int(m[1]), {})[m[2]] = m[3].strip()
    dimms = []
    for n in sorted(devices):
        d = devices[n]
        if "SIZE" not in d:
            continue
        dimms.append(Dimm(
            locator=d.get("LOCATOR"),
            bank=_said(d.get("BANK_LOCATOR")),
            size_bytes=_int(d.get("SIZE")),
            type=d.get("TYPE"),
            manufacturer=d.get("MANUFACTURER"),
            part_number=_said(d.get("PART_NUMBER")),
            speed_mts=_int(d.get("SPEED_MTS")),
            configured_mts=_int(d.get("CONFIGURED_SPEED_MTS")),
            serial=_serial(d.get("SERIAL_NUMBER")),
        ))
    return dimms


def detect_dimm_slots(probe):
    """How many memory slots the board has."""
    m = re.search(r"^E: MEMORY_ARRAY_NUM_DEVICES=(\d+)$", probe.run("udevadm-dmi") or "", re.M)
    return int(m[1]) if m else None
