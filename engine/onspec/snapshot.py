# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sanitized snapshots: everything OnSpec read on this machine, replayable as
a test fixture or attached to a bug report.

Two layers keep personal data out: command output is first cut down to the
fields the detectors use (so labels, mount points and IDs never get in) and
EDID and SPD serial numbers are blanked, then every text file and every name is
scrubbed of the secrets collect_secrets finds."""
import datetime
import json
import os
import re

from onspec import __version__
from onspec.detect import detect_all
from onspec.detect.battery import SUPPLIES
from onspec.detect.errors import scrub_kernel_log
from onspec.detect.network import scrub_modem
from onspec.detect.firmware import (fwupd_ids, hex_bytes, scrub_fwupd_devices, scrub_fwupd_remotes,
                                   scrub_fwupd_updates, scrub_packages)
from onspec.probe import Probe, RecordingProbe, fixture_name
from onspec.sanitize import UUID_RE, collect_secrets, sanitize_tree

CTRL = "org.freedesktop.UDisks2.NVMe.Controller"
BLOCK = "org.freedesktop.UDisks2.Block"
DRIVE = "org.freedesktop.UDisks2.Drive"
SMART_KEYS = ("percent_used", "media_errors", "avail_spare", "spare_thresh", "wctemp")
MONITOR_KEYS = ("name", "make", "model", "width", "height", "refreshRate", "vrr", "disabled",
                "availableModes", "hardwareDetails")
DIMM_FIELDS = ("LOCATOR", "BANK_LOCATOR", "SIZE", "TYPE", "MANUFACTURER", "PART_NUMBER", "SPEED_MTS",
               "CONFIGURED_SPEED_MTS")


def _udisks(commands, out):
    """Keep NVMe controllers only, renamed drive0, drive1… (object paths hold serials)."""
    try:
        objects = json.loads(commands["udisks-objects.txt"])["data"][0]
    except (KeyError, TypeError, ValueError, IndexError):
        return {}
    pruned, renamed = {}, {}
    controllers = [p for p in sorted(objects) if isinstance(objects[p], dict) and CTRL in objects[p]]
    for i, path in enumerate(controllers):
        new = f"/org/freedesktop/UDisks2/drives/drive{i}"
        renamed[fixture_name("udisks-smart", (path,))] = fixture_name("udisks-smart", (new,))
        ifaces = objects[path]
        pruned[new] = {DRIVE: {k: v for k, v in ifaces.get(DRIVE, {}).items() if k == "Model"},
                       CTRL: {k: v for k, v in ifaces[CTRL].items() if k == "SmartCriticalWarning"}}
    for path in sorted(objects):
        block = objects[path].get(BLOCK) if isinstance(objects[path], dict) else None
        drive = block.get("Drive", {}).get("data") if isinstance(block, dict) else None
        if drive in controllers and isinstance(block.get("Device"), dict):
            new_drive = f"/org/freedesktop/UDisks2/drives/drive{controllers.index(drive)}"
            pruned[f"/org/freedesktop/UDisks2/block_devices/block{len(pruned)}"] = {
                BLOCK: {"Device": block["Device"], "Drive": {"type": "o", "data": new_drive}}}
    out["udisks-objects.txt"] = json.dumps({"type": "a{oa{sa{sv}}}", "data": [pruned]})
    return renamed


def _smart(text):
    try:
        attrs = json.loads(text)["data"][0]
    except (TypeError, ValueError, KeyError, IndexError):
        return None
    return json.dumps({"type": "a{sv}", "data": [{k: attrs[k] for k in SMART_KEYS if k in attrs}]})


def _monitors(text):
    try:
        monitors = json.loads(text)
    except ValueError:
        return None
    return json.dumps([{k: m.get(k) for k in MONITOR_KEYS if k in m}
                       for m in monitors if isinstance(m, dict)], indent=1)


def scrub_edid(data):
    """Blank an EDID's serial numbers (bytes 12-15 and any 0xFF descriptor),
    then fix the checksum. Everything the detectors read is kept."""
    if not data or len(data) < 128 or data[:8] != b"\x00\xff\xff\xff\xff\xff\xff\x00":
        return data
    b = bytearray(data)
    b[12:16] = bytes(4)
    for offset in (54, 72, 90, 108):
        if b[offset:offset + 3] == b"\x00\x00\x00" and b[offset + 3] == 0xFF:
            b[offset + 5:offset + 18] = b"\x0a" + b"\x20" * 12
    b = b[:128]                 # extension blocks (DisplayID, CTA) can carry serials too
    b[126] = 0
    b[127] = (-sum(b[:127])) % 256
    return bytes(b)


def scrub_spd(data):
    """Blank a DDR4 module's serial number (bytes 325-328)."""
    if not data or len(data) < 329:
        return data
    return data[:325] + bytes(4) + data[329:]


def minimise_files(files):
    """Cut personal data out of binary files that a text scrub cannot reach."""
    out = {}
    for path, data in files.items():
        if path.endswith("/edid"):
            data = scrub_edid(data)
        elif "/ee1004/" in path and path.endswith("/eeprom"):
            data = scrub_spd(data)
        out[path] = data
    return out


def minimise_commands(commands):
    """Cut each command's output down to what the detectors read."""
    out = {}
    renamed = _udisks(commands, out)
    ids = fwupd_ids(commands.get("fwupd-devices.txt"))
    for name, text in commands.items():
        if name == "udisks-objects.txt":
            continue
        if name.startswith("udisks-smart__"):
            smart = _smart(text)
            if name in renamed and smart is not None:
                out[renamed[name]] = smart
        elif name == "hyprctl-monitors.txt":
            out[name] = _monitors(text) or "[]"
        elif name.startswith("iw-link__"):
            out[name] = "".join(line + "\n" for line in text.splitlines()
                                if re.match(r"^(Connected|Not connected|\s*(freq|rx bitrate|tx bitrate):)", line))
        elif name == "udevadm-dmi.txt":
            fields = "|".join(DIMM_FIELDS)
            out[name] = "".join(line + "\n" for line in text.splitlines()
                                if re.match(rf"^E: MEMORY_(DEVICE_\d+_({fields})|ARRAY_NUM_DEVICES)=", line))
        elif name == "kernel-log-timed.txt":
            continue              # the log itself, with the computer's name on every line
        elif name == "kernel-log.txt":
            out[name] = scrub_kernel_log(text)
        elif name == "fwupd-updates.txt":
            out[name] = scrub_fwupd_updates(text, ids)
        elif name == "fwupd-devices.txt":
            out[name] = scrub_fwupd_devices(text, ids)
        elif name == "fwupd-remotes.txt":
            out[name] = scrub_fwupd_remotes(text)
        elif name == "pacman-repos.txt":
            out[name] = scrub_packages(text)
        elif name == "mmcli-modem.txt":
            out[name] = scrub_modem(text)
        elif name.startswith("midi-identity__"):
            data = hex_bytes(text)
            out[name] = " ".join(data) + "\n" if data else ""
        elif name.startswith("monitor-version__"):
            out[name] = text if re.fullmatch(r"[0-9]+\.[0-9]+", text.strip()) else ""
        elif name.startswith("ethtool-info__"):
            out[name] = "".join(line + "\n" for line in text.splitlines()
                                if re.match(r"^(driver|firmware-version):", line))
        else:
            out[name] = text
    return out


def drop_virtual_interfaces(recorder):
    """Keep only network interfaces backed by a device: VPN, bridge and
    container interface names are often chosen by the user."""
    prefix = "/sys/class/net/"
    paths = list(recorder.files) + list(recorder.dirs)
    real = {p[len(prefix):].split("/")[0] for p in paths
            if p.startswith(prefix) and p[len(prefix):].split("/")[1:2] == ["device"]}

    def keep(path):
        return not path.startswith(prefix) or path[len(prefix):].split("/")[0] in real
    recorder.files = {p: d for p, d in recorder.files.items() if keep(p)}
    recorder.dirs = {p for p in recorder.dirs if keep(p)}
    recorder.commands = {n: t for n, t in recorder.commands.items()
                         if not n.startswith(("iw-link__", "ethtool-info__"))
                         or n.split("__", 1)[1][:-4] in real}


def drop_other_supplies(recorder, hw):
    """Keep only the computer's own batteries: a mouse's or headset's is often named by its serial number."""
    prefix = SUPPLIES + "/"
    own = {b.name for b in hw.batteries}

    def keep(path):
        return not path.startswith(prefix) or path[len(prefix):].split("/")[0] in own
    recorder.files = {p: d for p, d in recorder.files.items() if keep(p)}
    recorder.dirs = {p for p in recorder.dirs if keep(p)}


def _capsule_guids(hw):
    """UEFI capsules' firmware class GUIDs: model-level ids that profiles match, kept in snapshots."""
    return [i for d in (hw.firmware.fwupd or []) if d.plugin == "uefi_capsule"
            for i in d.instance_ids if UUID_RE.fullmatch(i)]


def take_snapshot(dest, probe=None, secrets=None, midi_ids=(), monitor_ids=(), zensmu_tried=None):
    probe = probe or Probe()
    recorder = RecordingProbe(probe)
    hw = detect_all(recorder, midi_ids, monitor_ids, zensmu_tried)
    recorder.commands = minimise_commands(recorder.commands)
    recorder.files = minimise_files(recorder.files)
    drop_virtual_interfaces(recorder)
    drop_other_supplies(recorder, hw)
    os.makedirs(dest, exist_ok=True)
    recorder.write(dest)
    with open(os.path.join(dest, "meta.json"), "w") as f:
        json.dump({"onspec_version": __version__,
                   "captured_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                   "note": "sanitized"}, f, indent=1)
        f.write("\n")
    sanitize_tree(dest, collect_secrets(probe) if secrets is None else secrets, keep=_capsule_guids(hw))
