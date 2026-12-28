# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The computer's own batteries, from the kernel's power supply class."""
import os

from onspec.model import Battery

SUPPLIES = "/sys/class/power_supply"


def _number(probe, path):
    """A positive whole number, or None: drivers report 0 for what the battery doesn't say."""
    try:
        value = int((probe.read(path) or "").strip())
    except ValueError:
        return None
    return value if value > 0 else None


def _health(probe, base):
    for unit in ("energy", "charge"):
        design, full = _number(probe, f"{base}/{unit}_full_design"), _number(probe, f"{base}/{unit}_full")
        if design and full:
            return round(full / design * 100)
    return None


def _design_wh(probe, base):
    """What the battery was built to hold, in watt-hours; from its charge and voltage where it counts charge."""
    energy = _number(probe, f"{base}/energy_full_design")
    if energy:
        return round(energy / 1e6, 1)
    charge, volts = _number(probe, f"{base}/charge_full_design"), _number(probe, f"{base}/voltage_min_design")
    return round(charge * volts / 1e12, 1) if charge and volts else None


def _text(probe, path):
    return (probe.read(path) or "").strip() or None


def detect_batteries(probe):
    """Leaves out a mouse's or headset's battery (scope Device) and an empty battery bay.
    The serial number beside these files is never read."""
    out = []
    for path in probe.glob(f"{SUPPLIES}/*/type"):
        base = os.path.dirname(path)
        if (probe.read(path) or "").strip() != "Battery":
            continue
        if (probe.read(f"{base}/scope") or "").strip() == "Device" or (probe.read(f"{base}/present") or "").strip() == "0":
            continue
        out.append(Battery(os.path.basename(base), health_percent=_health(probe, base),
                           cycles=_number(probe, f"{base}/cycle_count"),
                           maker=_text(probe, f"{base}/manufacturer"), model=_text(probe, f"{base}/model_name"),
                           design_wh=_design_wh(probe, base)))
    return out
