# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Firmware versions Linux can see: USB devices, fwupd's device list, firmware
that ships as packages, and the Wi-Fi and Bluetooth firmware the drivers loaded.

Nothing here goes online. Packages come from the local repo database, which
is as fresh as the last system update."""
import datetime
import json
import os
import re

from onspec.model import Firmware, FirmwarePackage, FwupdDevice, UsbDevice

USB = "/sys/bus/usb/devices"
ACPI = "/sys/bus/acpi/devices"
ACPI_ID = re.compile(r"^[A-Z0-9]{3,4}[0-9A-F]{4}$")   # a PNP or ACPI hardware id, "PNP0C0A", "LATT2021"
SKIP_CLASSES = {"09", "11", "e0"}     # hubs, billboards, wireless (the Bluetooth row covers it)
FWUPD_FLAGS = ("updatable", "supported")
_USB_ID = re.compile(r"^(?:USB|BLOCK)\\(?:VID|VEN)_([0-9A-F]{4})&(?:PID|DEV)_([0-9A-F]{4})", re.I)
PACKAGES = re.compile(r"^(amd-ucode|intel-ucode|linux-firmware(-[a-z0-9]+)?|nvidia(-[0-9a-z]+)?-utils"
                      r"|aura|uboot-aurora|uboot-asahi|m1n1|m1n1-aurora)$")     # an Apple Silicon Mac's boot loader
_PACKAGE_LINE = re.compile(r"^(\S+) (\S+) (\S+) \[installed(?:: (\S+))?\]$")
WIFI = re.compile(r"^iwlwifi \S+: loaded firmware version (\S+)")
# Broadcom's driver, on Macs: "brcmfmac: brcmf_c_preinit_dcmds: Firmware: BCM4378/3 wl0: May 13 2023 … version 18.20.383 FWID 01-b37727a5"
BROADCOM = re.compile(r"^brcmfmac: \S+ Firmware: \S+ wl\d+: .*\bversion (\S+)(?:.* FWID (\S+))?")
BLUETOOTH = re.compile(r"^Bluetooth: hci\d+: Firmware Version: (\S+)")


def _text(probe, path):
    value = (probe.read(path) or "").strip()
    return value or None


def _release(bcd):
    """bcdDevice "1002" as the release number it encodes in binary-coded decimal, "10.02"."""
    if not bcd or not re.fullmatch(r"[0-9]{4}", bcd):
        return None
    return f"{int(bcd[:2])}.{bcd[2:]}"


def _release_hex(bcd):
    """bcdDevice "0112" as the two numbers its bytes hold, "1.18": some makers don't use decimal."""
    if not bcd or not re.fullmatch(r"[0-9a-fA-F]{4}", bcd):
        return None
    return f"{int(bcd[:2], 16)}.{int(bcd[2:], 16)}"


def _only_billboard(probe, dev):
    """A dock's USB Billboard chip, which only says what the dock is. Its release number is that chip's,
    never the dock's firmware."""
    classes = {(_text(probe, p) or "").lower() for p in probe.glob(f"{dev}/*:*/bInterfaceClass")}
    return classes == {"11"}


def detect_usb(probe):
    paths = probe.glob(f"{USB}/*/idVendor")
    if not paths:
        return None
    out = []
    for path in paths:
        dev = os.path.dirname(path)
        name = os.path.basename(dev)
        if name.startswith("usb") or (_text(probe, f"{dev}/bDeviceClass") or "").lower() in SKIP_CLASSES:
            continue
        vendor, product = _text(probe, f"{dev}/idVendor"), _text(probe, f"{dev}/idProduct")
        if not vendor or not product:
            continue
        out.append(UsbDevice(path=name, vendor_id=vendor.lower(), product_id=product.lower(),
                             maker=_text(probe, f"{dev}/manufacturer"), product=_text(probe, f"{dev}/product"),
                             release=None if _only_billboard(probe, dev) else _release(_text(probe, f"{dev}/bcdDevice")),
                             release_hex=_release_hex(_text(probe, f"{dev}/bcdDevice"))))
    return out


# A maker's suffix in the USB database's names: "Intel Corp." is Intel.
_MAKER_SUFFIX = re.compile(r",? (Corp\.|Corporation|Inc\.|Co\., ?Ltd\.?|Ltd\.?|Semiconductor Corp\.)(?= |$)")


def detect_bluetooth_adapter(probe):
    """(USB id, name) of the Bluetooth adapter: a wireless-class USB device. Named as it names itself,
    else as the USB database (lsusb) names it; (None, None) without one."""
    for path in probe.glob(f"{USB}/*/bDeviceClass"):
        dev = os.path.dirname(path)
        if os.path.basename(dev).startswith("usb") or (_text(probe, path) or "").lower() != "e0":
            continue
        vendor, product = _text(probe, f"{dev}/idVendor"), _text(probe, f"{dev}/idProduct")
        if not vendor or not product:
            continue
        usb_id = f"{vendor}:{product}".lower()
        maker, own = _text(probe, f"{dev}/manufacturer"), _text(probe, f"{dev}/product")
        if own:
            return usb_id, own if not maker or maker.lower() in own.lower() else f"{maker} {own}"
        m = re.search(rf"ID {usb_id} (.+)$", (probe.run("lsusb-device", usb_id) or "").strip(), re.I | re.M)
        return usb_id, (_MAKER_SUFFIX.sub("", m[1]).strip() if m else None)
    return None, None


def detect_acpi(probe):
    """The ACPI hardware ids the firmware lists as present, "LATT2021", once each. A part no driver
    claims and that isn't on USB, like the Lattice chip behind a ThinkPad's camera bridge, is known
    only by its id here. The ids name models, never units."""
    paths = probe.glob(f"{ACPI}/*/hid")
    if not paths:
        return None
    out = set()
    for path in paths:
        hid = (_text(probe, path) or "").upper()
        status = _text(probe, f"{os.path.dirname(path)}/status")      # _STA; none means present
        if ACPI_ID.match(hid) and (status is None or (status.isdigit() and int(status) & 1)):
            out.add(hid)
    return sorted(out)


def _usb_id(instance_ids):
    for ident in instance_ids or []:
        m = _USB_ID.search(str(ident))
        if m:
            return f"{m[1]}:{m[2]}".lower()
    return None


# Instance ids that name a model, never a unit or a port: a Thunderbolt vendor+device, or a USB one.
MODEL_ID = re.compile(r"^(TBT-[0-9A-F]{8}|THUNDERBOLT\\VEN_[0-9A-F]{4}&DEV_[0-9A-F]{4}"
                      r"|USB\\VID_[0-9A-F]{4}&PID_[0-9A-F]{4}"
                      r"|[0-9A-F]{8}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{4}-[0-9A-F]{12})$", re.I)
CAPSULE = "uefi_capsule"     # a UEFI capsule's only id is its firmware class GUID, which names a model


def model_ids(instance_ids):
    """fwupd's instance ids that name a model, upper-cased, in order; the rest can carry serials or ports."""
    out = []
    for ident in instance_ids or []:
        ident = str(ident).upper()
        if MODEL_ID.match(ident) and ident not in out:
            out.append(ident)
    return tuple(out)


def _device_ids(d):
    """A device's model-level ids: its instance ids, and for a UEFI capsule its firmware class GUID."""
    return model_ids(list(d.get("InstanceIds") or []) + (list(d.get("Guid") or []) if d.get("Plugin") == CAPSULE else []))


def _fwupd_list(text):
    try:
        devices = json.loads(text or "")["Devices"]
    except (KeyError, TypeError, ValueError):
        return None
    return [d for d in devices if isinstance(d, dict)] if isinstance(devices, list) else None


def _key(d):
    """How an update finds its device: fwupd's device id, else the name."""
    return d.get("DeviceId") or ("name", d.get("Name"))


def parse_updates(text):
    """{device key: newest version} from fwupd, or None when it gave no answer."""
    devices = _fwupd_list(text)
    if devices is None:
        return None
    out = {}
    for d in devices:
        try:
            out[_key(d)] = str(d["Releases"][0].get("Version") or "")
        except (AttributeError, IndexError, KeyError, TypeError):
            continue
    return out


def detect_fwupd(probe):
    devices = _fwupd_list(probe.run("fwupd-devices"))
    if devices is None:
        return None
    updates = parse_updates(probe.run("fwupd-updates"))
    out = []
    for d in devices:
        if not d.get("Version") or not d.get("Plugin"):
            continue
        flags = d.get("Flags") or []
        update = (updates or {}).get(_key(d)) or None
        out.append(FwupdDevice(name=d.get("Name") or None, vendor=d.get("Vendor") or None,
                               version=str(d["Version"]), plugin=str(d["Plugin"]),
                               usb_id=_usb_id(d.get("InstanceIds")), supported="supported" in flags,
                               update=None if update == str(d["Version"]) else update,
                               updatable="updatable" in flags, updates_known=updates is not None,
                               instance_ids=_device_ids(d)))
    return out


def fwupd_ids(text):
    """fwupd's device ids, which a serial number can feed, renamed device0, device1…"""
    return {d["DeviceId"]: f"device{i}" for i, d in enumerate(_fwupd_list(text) or []) if d.get("DeviceId")}


def _scrubbed_id(d, ids):
    return {"DeviceId": ids[d["DeviceId"]]} if d.get("DeviceId") in (ids or {}) else {}


def scrub_fwupd_updates(text, ids=None):
    """Only the device id, name and newest version of each update."""
    out = [{**_scrubbed_id(d, ids), "Name": d.get("Name"),
            "Releases": [{"Version": str((d.get("Releases") or [{}])[0].get("Version") or "")}]}
           for d in _fwupd_list(text) or [] if d.get("Releases")]
    return json.dumps({"Devices": out})


def scrub_fwupd_devices(text, ids=None):
    """Only what detect_fwupd reads: fwupd's own output holds serial numbers."""
    out = []
    for d in _fwupd_list(text) or []:
        usb_id = _usb_id(d.get("InstanceIds"))
        vid, pid = usb_id.upper().split(":") if usb_id else (None, None)
        out.append({**_scrubbed_id(d, ids), "Name": d.get("Name"), "Vendor": d.get("Vendor"),
                    "Version": d.get("Version"),
                    "Plugin": d.get("Plugin"), "Flags": [f for f in d.get("Flags") or [] if f in FWUPD_FLAGS],
                    "InstanceIds": list(dict.fromkeys(([f"USB\\VID_{vid}&PID_{pid}"] if usb_id else [])
                                                      + list(_device_ids(d))))})
    return json.dumps({"Devices": out})


def _package_lines(text):
    for line in (text or "").splitlines():
        m = _PACKAGE_LINE.match(line.strip())
        if m and PACKAGES.match(m[2]):
            yield line.strip(), m


def detect_packages(probe):
    text = probe.run("pacman-repos")
    if text is None:
        return None
    found = {}
    for _, m in _package_lines(text):
        # pacman takes a package from the first repo that has it; -Sl lists repos in that order.
        found.setdefault(m[2], FirmwarePackage(name=m[2], installed=m[4] or m[3], newest=m[3]))
    return list(found.values())


def scrub_packages(text):
    return "".join(line + "\n" for line, _ in _package_lines(text))


def loaded_firmware(text):
    """(Wi-Fi version, Bluetooth version) the drivers logged; the last one wins."""
    wifi = bluetooth = None
    for line in (text or "").splitlines():
        m = WIFI.search(line)
        if m:
            wifi = m[1]
        m = BROADCOM.search(line)
        if m:
            wifi = f"{m[1]} ({m[2]})" if m[2] else m[1]
        m = BLUETOOTH.search(line)
        if m:
            bluetooth = m[1]
    return wifi, bluetooth


def _lvfs_mtime(text):
    """When fwupd last downloaded LVFS's catalog (seconds since 1970), from `fwupdmgr get-remotes --json`."""
    try:
        remotes = json.loads(text or "").get("Remotes")
        lvfs = next(r for r in remotes if isinstance(r, dict) and r.get("Id") == "lvfs")
        mtime = int(lvfs.get("Mtime") or 0)
    except (ValueError, AttributeError, StopIteration, TypeError):
        return None
    return mtime if mtime > 0 else None


def scrub_fwupd_remotes(text):
    """Only LVFS's id and download time: other remotes can hold a username, password or token."""
    mtime = _lvfs_mtime(text)
    return json.dumps({"Remotes": [{"Id": "lvfs", "Mtime": mtime}] if mtime else []})


def detect_catalog(probe):
    """The day fwupd last downloaded LVFS's catalog, which "nothing newer" is judged against."""
    mtime = _lvfs_mtime(probe.run("fwupd-remotes"))
    if mtime is None:
        return None
    return datetime.datetime.fromtimestamp(mtime, datetime.timezone.utc).date().isoformat()


_HEX_LINE = re.compile(r"^\s*[0-9A-Fa-f]{2}(\s+[0-9A-Fa-f]{2})*\s*$")


def hex_bytes(text):
    """The bytes of amidi's dump, in order, upper-case: only lines that are nothing but hex bytes
    (a line such as "17 bytes read" is not)."""
    return [b.upper() for line in (text or "").splitlines() if _HEX_LINE.match(line) for b in line.split()]


def parse_identity(text):
    """The four version bytes of the first complete MIDI identity reply in amidi's dump, "0F 01 00 01", or None.

    The reply: F0 7E <device> 06 02 <maker: 1 byte, or 3 when the first is 00> <family: 2> <model: 2>
    <version: 4> F7."""
    data = hex_bytes(text)
    for i in range(len(data)):
        if data[i:i + 2] != ["F0", "7E"] or data[i + 3:i + 5] != ["06", "02"]:
            continue
        maker = 3 if data[i + 5:i + 6] == ["00"] else 1
        start = i + 5 + maker + 4
        if data[start + 4:start + 5] == ["F7"] and len(data[start:start + 4]) == 4:
            return " ".join(data[start:start + 4])
    return None


def detect_midi(probe, midi_ids):
    """{usb id: version bytes or None} for the sound cards whose USB id a profile says to ask over MIDI."""
    if not midi_ids:
        return None
    out = {}
    for path in probe.glob("/proc/asound/card*/usbid"):
        card = os.path.dirname(path)
        usb_id = (probe.read(path) or "").strip().lower()
        number = os.path.basename(card)[len("card"):]
        if usb_id not in midi_ids or not number.isdigit() or not probe.exists(f"{card}/midi0"):
            continue
        out[usb_id] = parse_identity(probe.run("midi-identity", f"hw:{number},0,0"))
    return out


TREE = "/sys/firmware/devicetree/base"
# What a Mac's device tree says of its own firmware. The first group is text, the second three numbers.
APPLE_TEXT = {"system": "chosen/asahi,system-fw-version", "boot": "chosen/asahi,iboot1-version",
              "m1n1": "chosen/asahi,m1n1-stage1-version"}
APPLE_NUMBERS = {"gpu": "soc/gpu@*/apple,firmware-version", "display": "soc/dcp@*/apple,firmware-version",
                 "camera": "soc/isp@*/apple,firmware-version"}


def detect_apple(probe):
    """{part: version} for the firmware of an Apple Silicon Mac's own parts."""
    out = {}
    for part, path in APPLE_TEXT.items():
        text = (probe.read(f"{TREE}/{path}") or "").strip("\0 \n")
        if text and text.isprintable() and len(text) <= 60:
            out[part] = text
    for part, pattern in APPLE_NUMBERS.items():
        for path in probe.glob(f"{TREE}/{pattern}")[:1]:
            data = probe.read_bytes(path) or b""
            if len(data) >= 8:
                out[part] = ".".join(str(int.from_bytes(data[i:i + 4], "big")) for i in range(0, min(len(data), 12), 4))
    return out


def detect_firmware(probe, midi_ids=()):
    wifi, bluetooth = loaded_firmware(probe.run("kernel-log"))
    bt_id, bt_name = detect_bluetooth_adapter(probe)
    return Firmware(usb=detect_usb(probe), fwupd=detect_fwupd(probe), packages=detect_packages(probe),
                    wifi=wifi, bluetooth=bluetooth, bluetooth_usb_id=bt_id, bluetooth_adapter=bt_name,
                    fwupd_catalog=detect_catalog(probe), apple=detect_apple(probe),
                    acpi=detect_acpi(probe), midi=detect_midi(probe, set(midi_ids)))
