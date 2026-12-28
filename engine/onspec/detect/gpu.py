# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Graphics cards: PCI facts from sysfs, plus NVIDIA's own report."""
import os
import re
import shlex

from onspec.detect.pci import bar_max_mib, pci_id, read_link
from onspec.detect.thunderbolt import removable
from onspec.model import Gpu

FIELDS = ("bus_id", "name", "driver_version", "vbios", "power_default_w",
          "power_limit_w", "nv_gen_max", "nv_width_max", "nv_width_cur")
LATER = ("memory_mib",)     # asked for since; a computer saved before has an answer without them


def _number(text, kind=float):
    try:
        return kind(float(text))
    except (TypeError, ValueError):
        return None


def _nvidia_rows(probe):
    rows = {}
    for line in (probe.run("nvidia-smi") or "").splitlines():
        parts = [p.strip() for p in line.split(",")]
        if not len(FIELDS) <= len(parts) <= len(FIELDS + LATER) or ":" not in parts[0]:
            continue
        row = dict(zip(FIELDS + LATER, parts))
        rows[row["bus_id"][-12:].lower()] = row
    return rows


def _driver(probe, dev):
    m = re.search(r"^DRIVER=(\S+)", probe.read(f"{dev}/uevent") or "", re.M)
    return m[1] if m else None


VENDORS = {"8086": "Intel", "1002": "AMD", "10de": "NVIDIA"}
# The chip's top graphics clock and the top Linux allows now: Intel's i915 and xe drivers.
CLOCK_FILES = (("drm/card*/gt_RP0_freq_mhz", "drm/card*/gt_max_freq_mhz"),
               ("tile0/gt0/freq0/rp0_freq", "tile0/gt0/freq0/max_freq"))


def _chip_name(probe, bus_id, vendor_id):
    """The PCI database's name for the chip, as lspci gives it; None when the database doesn't know it."""
    try:
        fields = shlex.split((probe.run("lspci-device", bus_id) or "").strip())
    except ValueError:
        return None
    if len(fields) < 4 or not fields[3] or fields[3].startswith("Device "):
        return None
    maker = VENDORS.get(vendor_id) or fields[2]
    return f"{maker} {fields[3]}"


def _clocks(probe, dev):
    for top_file, cap_file in CLOCK_FILES:
        for top_path in probe.glob(f"{dev}/{top_file}"):
            cap_path = os.path.join(os.path.dirname(top_path), os.path.basename(cap_file))
            top, cap = _number(probe.read(top_path), int), _number(probe.read(cap_path), int)
            if top:
                return top, cap
    return None, None


# Apple names each chip's graphics in the device tree by the chip's code: "apple,agx-t8103" is the M1's.
APPLE_CHIPS = {"t8103": "M1", "t6000": "M1 Pro", "t6001": "M1 Max", "t6002": "M1 Ultra",
               "t8112": "M2", "t6020": "M2 Pro", "t6021": "M2 Max", "t6022": "M2 Ultra",
               "t8122": "M3", "t6030": "M3 Pro", "t6031": "M3 Max", "t6034": "M3 Max", "t6032": "M3 Ultra",
               "t8132": "M4", "t6040": "M4 Pro", "t6041": "M4 Max",
               "t8142": "M5", "t6050": "M5 Pro", "t6051": "M5 Max", "t6052": "M5 Ultra", "t8152": "M6"}


def _soc_gpus(probe):
    """Graphics built into an ARM chip, which sit on no PCI bus: found by the device tree's name
    for them on the graphics device itself."""
    found, told = {}, None
    for path in sorted(probe.glob("/sys/class/drm/card*/device/uevent")):
        text = probe.read(path) or ""
        m = re.search(r"^OF_COMPATIBLE_\d+=apple,agx-(t\d{4})$", text, re.M)
        where = re.search(r"^OF_FULLNAME=(\S+)$", text, re.M)
        if not m or not where or where.group(1) in found:
            continue
        chip = APPLE_CHIPS.get(m.group(1))
        if told is None:
            told = dict(re.findall(r"(\w+)=(\w+)", probe.run("apple-gpu") or ""))
        driver = re.search(r"^DRIVER=(\S+)$", text, re.M)
        found[where.group(1)] = Gpu(bus_id=where.group(1).rsplit("/", 1)[-1],
                                    chip_name=f"Apple {chip} graphics" if chip else f"Apple graphics ({m.group(1)})",
                                    driver=driver.group(1) if driver else None, soc=True,
                                    cores=_number(told.get("cores"), int), generation=told.get("generation"),
                                    max_mhz=_number(told.get("max_mhz"), int))
    return list(found.values())


# Makers of server boards' management controllers, whose display output is for a remote console.
MANAGEMENT_MAKERS = {"1a03"}        # ASPEED


def management_displays(probe):
    """(bus id, the PCI database's name) of each management controller's display output."""
    out = []
    for cls_path in sorted(probe.glob("/sys/bus/pci/devices/*/class")):
        dev = os.path.dirname(cls_path)
        vendor_id = pci_id(probe.read(f"{dev}/vendor"))
        if (probe.read(cls_path) or "").strip().startswith("0x03") and vendor_id in MANAGEMENT_MAKERS:
            out.append((os.path.basename(dev), _chip_name(probe, os.path.basename(dev), vendor_id)))
    return out


def detect_gpus(probe):
    nvidia = _nvidia_rows(probe)
    gpus = []
    for cls_path in probe.glob("/sys/bus/pci/devices/*/class"):
        if not (probe.read(cls_path) or "").strip().startswith("0x03"):
            continue
        dev = os.path.dirname(cls_path)
        bus_id = os.path.basename(dev)
        if pci_id(probe.read(f"{dev}/vendor")) in MANAGEMENT_MAKERS:
            continue            # a management controller's display output: listed under Devices (detect/parts.py)
        vram = probe.read(f"{dev}/mem_info_vram_total")
        row = nvidia.get(bus_id[-12:].lower(), {})
        vendor_id = pci_id(probe.read(f"{dev}/vendor"))
        top, cap = _clocks(probe, dev)
        sub_vendor, sub_device = pci_id(probe.read(f"{dev}/subsystem_vendor")), pci_id(probe.read(f"{dev}/subsystem_device"))
        gpus.append(Gpu(
            bus_id=bus_id,
            vendor_id=vendor_id,
            device_id=pci_id(probe.read(f"{dev}/device")),
            name=row.get("name") or None,
            driver_version=row.get("driver_version") or None,
            vbios=row.get("vbios") or None,
            subsystem_id=f"{sub_vendor}:{sub_device}".lower() if sub_vendor and sub_device else None,
            power_default_w=_number(row.get("power_default_w")),
            power_limit_w=_number(row.get("power_limit_w")),
            link=read_link(probe, dev),
            nv_gen_max=_number(row.get("nv_gen_max"), int),
            nv_width_max=_number(row.get("nv_width_max"), int),
            bar_max_mib=bar_max_mib(probe, dev),
            vram_mib=_number(vram, int) // 2**20 if _number(vram, int) else _number(row.get("memory_mib"), int),
            driver=_driver(probe, dev),
            external=removable(probe, dev),
            chip_name=None if row.get("name") else _chip_name(probe, bus_id, vendor_id),
            clock_top_mhz=top,
            clock_cap_mhz=cap,
        ))
    return gpus + _soc_gpus(probe)
