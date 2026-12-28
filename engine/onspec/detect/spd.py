# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""DDR4 SPD decoding: the module's own standard (JEDEC) speed and its rated
XMP 2.0 profile, read through the ee1004 driver's sysfs files."""
import json
import os

from onspec.model import Spd
from onspec.state import locked, state_dir

MEMO = "spd-silent.json"
BOOT = "/proc/sys/kernel/random/boot_id"

_STEP = 200 / 3   # DDR4 speed grades are multiples of 66.67 MT/s


def _signed(byte):
    return byte - 256 if byte > 127 else byte


def _mts(tck_ps):
    if tck_ps <= 0:
        return None
    return int(round(2_000_000 / tck_ps / _STEP) * _STEP)


def decode_spd(data):
    """Return (jedec_mts, xmp_mts, part_number) for a DDR4 SPD image."""
    if not data or len(data) < 512 or data[2] != 0x0C:
        return None, None, None
    jedec = _mts(data[18] * 125 + _signed(data[125]))
    xmp = None
    if data[0x180:0x182] == b"\x0c\x4a" and data[0x182] & 1:
        xmp = _mts(data[0x18C] * 125 + _signed(data[0x1AF]))
    part = data[329:349].decode("ascii", errors="replace").strip("\x00 ") or None
    return jedec, xmp, part


def decode_timings(data):
    """("18-22-22-42", 1.35): the rated XMP 2.0 profile's CL-tRCD-tRP-tRAS in clocks, and its volts."""
    if not data or len(data) < 512 or data[2] != 0x0C or data[0x180:0x182] != b"\x0c\x4a" or not data[0x182] & 1:
        return None, None
    tck = data[0x18C] * 125 + _signed(data[0x1AF])
    if tck <= 0:
        return None, None
    ps = [data[at] * 125 + _signed(data[fine]) for at, fine in ((0x191, 0x1AE), (0x192, 0x1AD), (0x193, 0x1AC))]
    ps.append((((data[0x194] & 0x0F) << 8) | data[0x195]) * 125)
    # JEDEC's rounding: up to the next whole clock, forgiving 2.5 % of one.
    clocks = [-int(-(p / tck - 0.025) // 1) for p in ps]
    volts = (data[0x189] >> 7) + (data[0x189] & 0x7F) / 100
    return "-".join(map(str, clocks)), volts if 1 <= volts <= 2 else None


def _boot(probe):
    return (probe.read(BOOT) or "").strip() or None if getattr(probe, "live", False) else None


TRIES = 3      # misses in a row before a chip is left alone: a real chip can miss a read or two


def _misses(boot):
    """{chip: reads in a row that failed} during this boot."""
    try:
        kept = json.loads((state_dir() / MEMO).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(kept, dict) or kept.get("boot") != boot or not isinstance(kept.get("misses"), dict):
        return {}
    return {k: v for k, v in kept["misses"].items() if isinstance(v, int)}


def _remember(boot, change):
    """change: {chip: True when it answered, False when it didn't}."""
    path = state_dir() / MEMO
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with locked(path):
            misses = _misses(boot)
            for chip, answered in change.items():
                if answered:
                    misses.pop(chip, None)
                else:
                    misses[chip] = misses.get(chip, 0) + 1
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"boot": boot, "misses": dict(sorted(misses.items()))}, indent=1) + "\n")
            os.replace(tmp, path)
    except OSError:
        pass


def detect_spds(probe):
    """Every data chip the kernel lists. The kernel can list one where no memory chip answers, and
    each failed read makes it log a line, so a chip that missed three reads in a row is left alone
    until a restart: sticks can't change without one. A real chip can miss a read (a board's own
    controller shares the bus), so one that answers again has its misses forgotten."""
    boot = _boot(probe)
    misses = _misses(boot) if boot else {}
    spds, change = [], {}
    for path in probe.glob("/sys/bus/i2c/drivers/ee1004/*-*/eeprom"):
        address = os.path.basename(os.path.dirname(path))
        left_alone = misses.get(address, 0) >= TRIES
        data = None if left_alone else probe.read_bytes(path)
        if boot and not left_alone and (data is None or address in misses):
            change[address] = data is not None
        jedec, xmp, part = decode_spd(data)
        timings, volts = decode_timings(data)
        spds.append(Spd(address=address, jedec_mts=jedec, xmp_mts=xmp, part_number=part,
                        timings=timings, volts=volts))
    if change:
        _remember(boot, change)
    return spds
