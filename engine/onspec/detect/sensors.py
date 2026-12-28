# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Temperatures and fan speeds from the kernel's hwmon drivers."""
import os
import time
from dataclasses import replace

from onspec.model import Sensor


def detect_sensors(probe):
    sensors = []
    for name_path in probe.glob("/sys/class/hwmon/hwmon*/name"):
        base = os.path.dirname(name_path)
        chip = (probe.read(name_path) or "").strip() or os.path.basename(base)
        inputs = probe.glob(f"{base}/temp*_input") + probe.glob(f"{base}/fan*_input")
        for path in inputs:
            stem = os.path.basename(path)[:-len("_input")]
            try:
                raw = float((probe.read(path) or "").strip())
            except ValueError:
                continue
            kind = "temp" if stem.startswith("temp") else "fan"
            label = (probe.read(f"{base}/{stem}_label") or "").strip() or stem
            crit = None
            if kind == "temp":
                try:
                    crit = float((probe.read(f"{base}/{stem}_crit") or "").strip()) / 1000 or None
                except ValueError:
                    crit = None
            sensors.append(Sensor(chip=chip, label=label, kind=kind,
                                  value=raw / 1000 if kind == "temp" else raw, crit=crit))
    return sensors


CPU_CHIPS = ("k10temp", "coretemp")
NEAR_LIMIT_C = 10       # this close to the chip's limit, a reading is taken again
NO_LIMIT_C = 85         # the ceiling for a chip that reports no limit of its own
SETTLE_SECONDS = 1.5    # a burst's heat is gone from the sensor within about a second


def _near_limit(sensor):
    if sensor.kind != "temp" or sensor.chip not in CPU_CHIPS:
        return False
    return sensor.value >= (sensor.crit or NO_LIMIT_C + NEAR_LIMIT_C) - NEAR_LIMIT_C


def _cpu_times(probe):
    """(busy, total, cpus) from the kernel's counters, or None."""
    text = probe.read("/proc/stat") or ""
    first = text.split("\n", 1)[0].split()
    try:
        times = [int(x) for x in first[1:]]
    except ValueError:
        return None
    if not first or first[0] != "cpu" or len(times) < 5:
        return None
    cpus = sum(1 for line in text.splitlines() if line.startswith("cpu") and line[3:4].isdigit())
    return sum(times) - times[3] - times[4], sum(times), cpus       # all but idle and waiting on a disk


def settled(probe, sensors, rest=time.sleep):
    """The check's own burst of work can push a laptop CPU to its limit for a second, and a
    sensor read during it says the cooling is failing. When a CPU reading is near its limit,
    rest and read again, and keep the lower temperature: a CPU that is hot stays hot.

    Returns the sensors and, when it rested, how many cores' worth of work the rest of the
    computer did meanwhile (this process was asleep): what tells a busy computer from one
    whose cooling is failing. None when it didn't rest or the counters can't be read."""
    if not any(_near_limit(s) for s in sensors):
        return sensors, None
    before = _cpu_times(probe)
    rest(SETTLE_SECONDS)
    after = _cpu_times(probe)
    busy = None
    if before and after and after[1] > before[1] and after[2]:
        busy = round((after[0] - before[0]) / (after[1] - before[1]) * after[2], 2)
    again = {(s.chip, s.label, s.kind): s.value for s in detect_sensors(probe)}
    return [replace(s, value=min(s.value, again.get((s.chip, s.label, s.kind), s.value)))
            if s.kind == "temp" and s.chip in CPU_CHIPS else s for s in sensors], busy
