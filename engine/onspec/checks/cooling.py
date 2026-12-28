# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Cooling: CPU temperature against its limit, and fans that read stopped."""
import re

from onspec.checks.base import COMMUNITY, Status, gauge, join_notes, profile_fact, result

DEFAULT_CEILING_C = 85
CPU_FAN_HOT_C = 60
BUSY_CORES = 0.5       # this much other work while a hot reading settled: the computer is busy, not failing
DESKTOP_HOT_FIX = "Check the cooler is seated and its fan spins; clean dust filters."
LAPTOP_HOT_FIX = ("Keep the vents clear (not on a bed or lap), make sure the fan spins, and clean dust from "
                  "the vents. If it stays hot at idle, the maker's service can renew the thermal paste.")


def cpu_sensor(hw):
    for chip, label in (("k10temp", "Tctl"), ("coretemp", "Package id 0")):
        for s in hw.sensors:
            if s.chip == chip and s.label == label and s.kind == "temp":
                return s
    return None


def _cpu_temp(hw, profiles):
    title = "CPU temperature"
    sensor = cpu_sensor(hw)
    if sensor is None:
        return result("cooling.cpu_temp", title, Status.NA, why="No CPU temperature sensor found.")
    f, note = profile_fact(profiles, profiles.for_cpu(hw.cpu), "tjmax_c", hw)
    if f:
        ceiling = float(f.value) - 5
    elif sensor.crit and 60 <= sensor.crit <= 125:
        # The CPU's own critical limit (Intel reports TjMax here); laptops run near it by design.
        ceiling = sensor.crit - 5
    else:
        ceiling = DEFAULT_CEILING_C
    kw = dict(measured=f"{sensor.value:.0f} °C", expected=f"below {ceiling:.0f} °C",
              source=f.source if f else None, note=note, brief=f"{sensor.value:.0f} °C",
              gauge=gauge(round(sensor.value), round(ceiling), limit=True))
    if sensor.value > ceiling:
        busy = hw.cpu_busy_cores
        if busy is not None and busy >= BUSY_CORES:
            return result("cooling.cpu_temp", title, Status.INFO,
                          why="The CPU is hot because it is working hard right now, which is expected under "
                              "load. Check again when the computer is idle.", **kw)
        why = ("The CPU is running hot with almost nothing running. Its cooling needs attention."
               if busy is not None else
               "The CPU is running hot. If the computer is idle, its cooling needs attention.")
        return result("cooling.cpu_temp", title, Status.WARN, why=why,
                      fix=LAPTOP_HOT_FIX if hw.platform.laptop else DESKTOP_HOT_FIX, **kw)
    return result("cooling.cpu_temp", title, Status.PASS, why="The CPU is within its limits.", **kw)


def is_cpu_fan(fan):
    """The CPU cooler's fan; optional headers (CPU_Opt, often empty) don't count."""
    label = fan.label.upper()
    return "CPU" in label and "OPT" not in label


CHIP_NAMES = {"thinkpad": "ThinkPad", "acpi_fan": "ACPI", "dell_smm": "Dell", "asus": "ASUS"}


def fan_name(fan):
    """What to call a fan: a board's header name as printed ("CPU_FAN"), or "ThinkPad fan 1"
    for a driver's generic "fan1"."""
    m = re.fullmatch(r"fan(\d+)", fan.label)
    if not m:
        return fan.label
    return f"{CHIP_NAMES.get(fan.chip, fan.chip)} fan {m[1]}"


def _fans(hw, profiles):
    """One row per spinning fan and per CPU fan; fans at 0 RPM that aren't the CPU's share one row,
    so a desktop's empty headers don't each take a line."""
    board = profiles.for_board(hw.board)
    bios = hw.board.bios_version
    ignore = profiles.fact(board, "ignore_sensors", bios)
    skip, unreliable = set(), []
    if ignore is not None and isinstance(ignore.value, list):
        if ignore.usable:
            skip = set(ignore.value)
        else:
            fan_ids = {f"{s.chip}/{s.label}" for s in hw.sensors if s.kind == "fan"}
            unreliable = [n for n in ignore.value if n in fan_ids]     # only fans belong on these rows
    fans = [s for s in hw.sensors if s.kind == "fan" and f"{s.chip}/{s.label}" not in skip]
    if any(f.chip != "acpi_fan" for f in fans):
        # ACPI's fan device repeats a fan another driver reports, often as 0 RPM (ThinkPads).
        fans = [f for f in fans if f.chip != "acpi_fan"]
    if not fans:
        return [result("cooling.fans", "Fans", Status.NA, why="No fan speeds are reported here.")]

    def community(names):
        if not names:
            return None
        if len(names) == 1:
            return f"{COMMUNITY}{names[0]} reads unreliably on BIOS {bios}."
        return f"{COMMUNITY}{', '.join(names[:-1])} and {names[-1]} read unreliably on BIOS {bios}."

    cpu = cpu_sensor(hw)
    out, stopped = [], []
    for fan in fans:
        if fan.value <= 0 and not is_cpu_fan(fan):
            stopped.append(fan)
            continue
        name, key = fan_name(fan), f"{fan.chip}/{fan.label}"
        rpm = f"{fan.value:.0f} RPM"
        note = community([name] if key in unreliable else [])
        kw = dict(measured=rpm, brief=rpm)
        if fan.value > 0:
            out.append(result(f"cooling.fan:{key}", name, Status.INFO if note else Status.PASS,
                              why="The fan spins.", note=note, **kw))
        elif cpu is not None and cpu.value >= CPU_FAN_HOT_C:
            out.append(result(f"cooling.fan:{key}", name, Status.WARN,
                              why="A stopped CPU fan on a warm CPU means cooling has failed.",
                              fix=("Listen for the fan under load; if it never spins, the laptop needs service."
                                   if hw.platform.laptop else
                                   "Check the CPU fan is plugged into the CPU_FAN header and spins."),
                              note=join_notes(f"{name} reads 0 RPM while the CPU is at {cpu.value:.0f} °C.", note),
                              **kw))
        else:
            out.append(result(f"cooling.fan:{key}", name, Status.INFO,
                              why="It reads 0 RPM: it may be stopped by design while the CPU is cool.", note=note,
                              **kw))
    if stopped:
        names = [fan_name(f) for f in stopped]
        out.append(result("cooling.fans_stopped", "Fans not spinning", Status.INFO, measured=", ".join(names),
                          brief=f"{len(names)} stopped",
                          why="These read 0 RPM: stopped by design, or nothing is plugged into the header.",
                          note=community([fan_name(f) for f in stopped if f"{f.chip}/{f.label}" in unreliable])))
    return out


def checks(hw, profiles, confirmed):
    return [_cpu_temp(hw, profiles)] + _fans(hw, profiles)
