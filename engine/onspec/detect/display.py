# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Monitors: what Hyprland is driving, plus identity and limits from EDID.

The monitor serial (in hyprctl's `serial` and `description`, and in EDID) is
never kept."""
import json
import math
import os
import re

from onspec.model import Display

HEADER = b"\x00\xff\xff\xff\xff\xff\xff\x00"


def parse_edid(data):
    if not data or len(data) < 128 or data[:8] != HEADER:
        return None
    code = data[8] << 8 | data[9]
    mfg = "".join(chr(((code >> shift) & 0x1F) + 64) for shift in (10, 5, 0))
    out = {"mfg": mfg, "product": data[10] | data[11] << 8, "name": None, "vmax": None, "size_in": None}
    if data[21] and data[22]:           # width and height in cm; 0 where the monitor doesn't say (a projector)
        out["size_in"] = round(math.hypot(data[21], data[22]) / 2.54)
    for offset in (54, 72, 90, 108):
        d = data[offset:offset + 18]
        if d[0:3] != b"\x00\x00\x00":
            continue
        if d[3] == 0xFC:
            out["name"] = d[5:18].decode("ascii", errors="replace").split("\n")[0].strip() or None
        elif d[3] == 0xFD:
            out["vmax"] = d[6] or None
    return out


def _bool(value):
    return value if isinstance(value, bool) else None


def _best_refresh(modes, width, height):
    rates = []
    for mode in modes if isinstance(modes, list) else []:
        m = re.match(r"^(\d+)x(\d+)@([\d.]+)Hz$", str(mode))
        if m and int(m[1]) == width and int(m[2]) == height:
            rates.append(float(m[3]))
    return max(rates) if rates else None


def _gpu_behind(probe, name):
    """The PCI address of the graphics chip a connector belongs to."""
    for path in probe.glob(f"/sys/class/drm/card*-{name}"):
        card = os.path.basename(path).split("-")[0]
        m = re.search(r"^PCI_SLOT_NAME=(\S+)$", probe.read(f"/sys/class/drm/{card}/device/uevent") or "", re.M)
        if m:
            return m[1]
    return None


def _firmware(probe, name, info, monitor_ids):
    """The monitor's own answer, asked only of one whose EDID id is in monitor_ids."""
    if not info or f"{info['mfg']}:{info['product']:04x}".lower() not in monitor_ids:
        return None
    text = (probe.run("monitor-version", name) or "").strip()
    return text if re.fullmatch(r"[0-9]+\.[0-9]+", text) else None


def detect_displays(probe, monitor_ids=()):
    try:
        monitors = json.loads(probe.run("hyprctl-monitors") or "")
    except ValueError:
        return []
    displays = []
    for m in monitors if isinstance(monitors, list) else []:
        if not isinstance(m, dict) or m.get("disabled") is True or not m.get("name"):
            continue
        name = m["name"]
        info = None
        for path in probe.glob(f"/sys/class/drm/card*-{name}/edid"):
            info = parse_edid(probe.read_bytes(path))
            if info:
                break
        info = info or {}
        hw = m.get("hardwareDetails") if isinstance(m.get("hardwareDetails"), dict) else {}
        width, height = int(m.get("width") or 0), int(m.get("height") or 0)
        displays.append(Display(
            connector=name, make=m.get("make") or None, model=m.get("model") or None,
            edid_mfg=info.get("mfg"), edid_product=info.get("product"),
            edid_name=info.get("name"), edid_vmax_hz=info.get("vmax"), size_in=info.get("size_in"),
            width=width, height=height, refresh_hz=float(m.get("refreshRate") or 0.0),
            best_refresh_hz=_best_refresh(m.get("availableModes"), width, height),
            vrr_on=_bool(m.get("vrr")), vrr_capable=_bool(hw.get("vrrCapable")),
            hdr_capable=_bool(hw.get("hdr")), gpu_bus_id=_gpu_behind(probe, name),
            firmware=_firmware(probe, name, info, monitor_ids)))
    return displays
