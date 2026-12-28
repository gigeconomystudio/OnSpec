# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Removes personal data from snapshots before anyone sees them.

collect_secrets is the only code in OnSpec allowed to read serial numbers;
it keeps them in memory just long enough to scrub them, and never writes them."""
import json
import os
import re

PLACEHOLDERS = {"default string", "to be filled by o.e.m.", "0", "none", "not specified",
                "system serial number", "chassis serial number", "0123456789"}
MIN_SECRET_LENGTH = 3
MAC_RE = re.compile(r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", re.I)
UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I)
DMI = "/sys/class/dmi/id"


def _udisks_serials(text):
    try:
        objects = json.loads(text)["data"][0]
    except (TypeError, ValueError, KeyError, IndexError):
        return []
    out = []
    for ifaces in objects.values() if isinstance(objects, dict) else []:
        drive = ifaces.get("org.freedesktop.UDisks2.Drive", {}) if isinstance(ifaces, dict) else {}
        serial = drive.get("Serial", {})
        if isinstance(serial, dict) and isinstance(serial.get("data"), str):
            out.append(serial["data"])
    return out


def _monitor_serials(text):
    try:
        monitors = json.loads(text)
    except (TypeError, ValueError):
        return []
    return [m.get("serial") for m in monitors if isinstance(m, dict) and isinstance(m.get("serial"), str)] \
        if isinstance(monitors, list) else []


def collect_secrets(probe):
    """Personal values on this machine that must never appear in a snapshot."""
    found = [probe.read("/proc/sys/kernel/hostname"), os.environ.get("USER"),
             os.environ.get("LOGNAME")]
    for name in ("product_serial", "board_serial", "chassis_serial", "product_uuid"):
        found.append(probe.read(f"{DMI}/{name}"))
    found += [probe.read(p) for p in probe.glob("/sys/class/nvme/nvme*/serial")]
    found += _udisks_serials(probe.run("udisks-objects"))
    found += _monitor_serials(probe.run("hyprctl-monitors"))
    found += re.findall(r"^E: MEMORY_DEVICE_\d+_(?:SERIAL_NUMBER|ASSET_TAG)=(.+)$",
                        probe.run("udevadm-dmi") or "", re.M)
    for path in probe.glob("/sys/class/net/*/wireless"):
        iface = os.path.basename(os.path.dirname(path))
        found += re.findall(r"^\s*SSID:\s*(.+)$", probe.run("iw-link", iface) or "", re.M)
    secrets = []
    for value in found:
        value = (value or "").strip()
        if len(value) < MIN_SECRET_LENGTH or value.lower() in PLACEHOLDERS or value in secrets:
            continue
        if len(set(value)) == 1:      # "00000000", "XXXXXXXX": firmware filler, not a serial
            continue
        secrets.append(value)
    return secrets


def sanitize_text(text, secrets, keep=()):
    """Serials become REDACTED-n, MACs and UUIDs zeros; keep lists UUIDs that name a model, not a
    computer (UEFI capsules' firmware class GUIDs, which LVFS publishes), and stay."""
    numbered = []
    for s in secrets:
        if s and s not in [x for x, _ in numbered]:
            numbered.append((s, len(numbered) + 1))
    for secret, k in sorted(numbered, key=lambda item: -len(item[0])):
        text = re.sub(re.escape(secret), f"REDACTED-{k}", text, flags=re.I)
    text = MAC_RE.sub("00:00:00:00:00:00", text)
    kept = {k.lower() for k in keep}
    return UUID_RE.sub(lambda m: m[0] if m[0].lower() in kept else "00000000-0000-0000-0000-000000000000", text)


def sanitize_tree(root, secrets, keep=()):
    """Sanitize every text file's content and every file and directory name.
    Binary files (EDID, SPD, firmware variables) are left byte-exact."""
    for dirpath, dirnames, filenames in os.walk(root, topdown=False):
        for name in filenames:
            path = os.path.join(dirpath, name)
            with open(path, "rb") as f:
                data = f.read()
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                text = None
            if text is not None:
                clean = sanitize_text(text, secrets, keep)
                if clean != text:
                    with open(path, "w") as f:
                        f.write(clean)
            new = sanitize_text(name, secrets, keep)
            if new != name:
                os.replace(path, os.path.join(dirpath, new))
        for name in dirnames:
            new = sanitize_text(name, secrets, keep)
            if new != name:
                os.replace(os.path.join(dirpath, name), os.path.join(dirpath, new))
