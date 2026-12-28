# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Drives: identity and PCIe link from sysfs, health from udisks2 over D-Bus
(no root needed), TRIM from the systemd timer and the root mount options."""
import json
import os
import re

from onspec.detect.pci import read_link
from onspec.model import Drive

CTRL = "org.freedesktop.UDisks2.NVMe.Controller"
BLOCK = "org.freedesktop.UDisks2.Block"
DRIVE = "org.freedesktop.UDisks2.Drive"
ATA = "org.freedesktop.UDisks2.Drive.Ata"
SMART_KEYS = ("percent_used", "media_errors", "avail_spare", "spare_thresh", "wctemp")


def _strip(text):
    return text.strip() or None if text else None


def _busctl(text):
    """Payload of `busctl --json=short` output, or None."""
    try:
        return json.loads(text)["data"][0]
    except (TypeError, ValueError, KeyError, IndexError):
        return None


def _value(props, key):
    item = props.get(key) if isinstance(props, dict) else None
    return item.get("data") if isinstance(item, dict) else None


def _block_names(objects):
    """udisks drive object path -> kernel NVMe controller name (nvme0), from
    the drive's block devices (/dev/nvme0n1)."""
    names = {}
    for ifaces in objects.values():
        block = ifaces.get(BLOCK) if isinstance(ifaces, dict) else None
        if not isinstance(block, dict):
            continue
        drive, device = _value(block, "Drive"), _value(block, "Device")
        if not isinstance(drive, str) or not isinstance(device, list):
            continue
        try:
            dev = bytes(device).rstrip(b"\0").decode()
        except (ValueError, TypeError):
            continue
        m = re.match(r"^/dev/(nvme\d+)n\d+$", dev)
        if m:
            names[drive] = m[1]
    return names


def _udisks_controllers(probe):
    """[(object path, model, critical warning flags, kernel name or None)]."""
    objects = _busctl(probe.run("udisks-objects"))
    if not isinstance(objects, dict):
        return []
    names = _block_names(objects)
    found = []
    for path in sorted(objects):
        ifaces = objects[path]
        if not isinstance(ifaces, dict) or CTRL not in ifaces:
            continue
        model = _value(ifaces.get(DRIVE, {}), "Model")
        warnings = _value(ifaces[CTRL], "SmartCriticalWarning")
        found.append((path, (model or "").strip(),
                      len(warnings) if isinstance(warnings, list) else None, names.get(path)))
    return found


def _controller_for(name, model, controllers, sysfs_models):
    """The udisks controller for one sysfs drive: by kernel name, or by model
    when no other drive here shares it (identical drives must not swap)."""
    for c in controllers:
        if c[3] == name:
            return c
    if model and sysfs_models.count(model) == 1:
        same = [c for c in controllers if c[1] == model and c[3] is None]
        if len(same) == 1:
            return same[0]
    return None


def _smart(probe, obj_path, critical_warning):
    attrs = _busctl(probe.run("udisks-smart", obj_path))
    if not isinstance(attrs, dict):
        return None
    smart = {}
    for key in SMART_KEYS:
        value = _value(attrs, key)
        smart[key] = value if isinstance(value, (int, float)) else None
    smart["critical_warning"] = critical_warning
    return smart


def _ata_drives(probe):
    """{kernel name: (model, health or None, why not)} for the SATA drives udisks2 lists. It reads each
    drive's health report itself, now and then, and publishes it: nothing is asked of the drive here."""
    objects = _busctl(probe.run("udisks-objects"))
    if not isinstance(objects, dict):
        return {}
    out = {}
    for ifaces in objects.values():
        block = ifaces.get(BLOCK) if isinstance(ifaces, dict) else None
        drive, device = _value(block, "Drive"), _value(block, "Device")
        found = objects.get(drive) if isinstance(drive, str) else None
        if not isinstance(found, dict) or not isinstance(device, list):
            continue
        try:
            m = re.match(r"^/dev/(sd[a-z]+)$", bytes(device).rstrip(b"\0").decode())
        except (ValueError, TypeError):
            continue
        if not m:
            continue
        model = _value(found.get(DRIVE, {}), "Model")
        ata, health, why = found.get(ATA), None, None
        if isinstance(ata, dict) and _value(ata, "SmartSupported"):
            if not _value(ata, "SmartEnabled"):
                why = "off"
            elif not _value(ata, "SmartUpdated"):
                why = "not yet"
            else:
                health = {"failing": bool(_value(ata, "SmartFailing")),
                          "bad_sectors": _value(ata, "SmartNumBadSectors"),
                          "failing_attributes": _value(ata, "SmartNumAttributesFailing"),
                          "power_on_seconds": _value(ata, "SmartPowerOnSeconds"),
                          "temp_k": _value(ata, "SmartTemperature")}
        out[m[1]] = (" ".join(model.split()) if isinstance(model, str) and model.strip() else None, health, why)
    return out


def has_ssd(probe):
    return bool(probe.glob("/sys/class/nvme/nvme*/model")) or any(
        _strip(probe.read(p)) == "0" and _strip(probe.read(p.replace("/queue/rotational", "/removable"))) != "1"
        for p in probe.glob("/sys/block/sd*/queue/rotational"))


def read_trim(probe):
    """(whether SSDs are trimmed or None, how: "weekly", "continuous" or None)."""
    timer = probe.run("fstrim-timer")
    options = probe.run("findmnt-root")
    if timer is not None and timer.strip() == "enabled":
        return True, "weekly"
    if options is not None and any(o.split("=")[0] == "discard" for o in options.strip().split(",")):
        return True, "continuous"         # "discard", or btrfs's "discard=async"
    if timer is None and options is None:
        return None, None
    return False, None


def _size(probe, paths):
    """A drive's size in bytes: the kernel counts 512-byte sectors whatever the drive's own are."""
    for path in paths:
        text = (probe.read(path) or "").strip()
        if text.isdigit() and int(text) > 0:
            return int(text) * 512
    return None


def detect_drives(probe):
    trim, how = read_trim(probe)
    controllers = _udisks_controllers(probe)
    drives = []
    model_paths = probe.glob("/sys/class/nvme/nvme*/model")
    models = [_strip(probe.read(p)) for p in model_paths]
    for model_path, model in zip(model_paths, models):
        base = os.path.dirname(model_path)
        smart = warn = None
        ctrl = _controller_for(os.path.basename(base), model, controllers, models)
        if ctrl is not None:
            smart = _smart(probe, ctrl[0], ctrl[2])
        if smart and isinstance(smart.get("wctemp"), (int, float)) and smart["wctemp"] > 0:
            warn = round(smart["wctemp"] - 273.15, 2)
        drives.append(Drive(name=os.path.basename(base), kind="nvme", model=model,
                            firmware=_strip(probe.read(f"{base}/firmware_rev")),
                            link=read_link(probe, f"{base}/device"), smart=smart,
                            slotted=probe.exists(f"{base}/device/vendor") or not probe.exists(f"{base}/device/of_node"),
                            warn_temp_c=warn, trim=trim, trim_how=how,
                            size_bytes=_size(probe, sorted(probe.glob(f"{base}/nvme*n1/size")))))
    ata = _ata_drives(probe)
    for rot_path in probe.glob("/sys/block/sd*/queue/rotational"):
        base = os.path.dirname(os.path.dirname(rot_path))
        model = _strip(probe.read(f"{base}/device/model"))
        if _strip(probe.read(rot_path)) not in ("0", "1") or model is None:
            continue
        if _strip(probe.read(f"{base}/removable")) == "1":
            continue          # card readers and USB sticks, not installed drives
        whole, health, unread = ata.get(os.path.basename(base), (None, None, None))
        if whole and whole.replace(" ", "").startswith(model.replace(" ", "")):
            model = whole             # the kernel's name stops at sixteen letters
        drives.append(Drive(name=os.path.basename(base), kind="sata", model=model, ata=health, ata_unread=unread,
                            firmware=_strip(probe.read(f"{base}/device/rev")),
                            trim=trim, trim_how=how, rotational=_strip(probe.read(rot_path)) == "1",
                            size_bytes=_size(probe, [f"{base}/size"])))
    return drives
