# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The parts no other detector covers: Bluetooth, keyboard, trackpad, camera, sound, USB-C ports and
whatever is plugged in over USB.

Rows about these can be shared, so only what names a model is read. A Bluetooth keyboard or headset
often carries its owner's name ("Sam's AirPods"): its bus is read first, and its name never is."""
import os
import re

from onspec.detect.firmware import _only_billboard, _release
from onspec.detect.gpu import _chip_name
from onspec.model import Part

INPUT, USB = "/sys/class/input", "/sys/bus/usb/devices"
BUILT_IN_BUSES = ("0011", "0018", "001c")       # i8042 (a laptop's own keyboard), I2C and SPI
POINTER, DIRECT, BUTTONPAD = 1, 2, 4            # linux/input-event-codes.h: INPUT_PROP_*, as bits
# Chips a device tree names, by what a person calls them.
DEVICE_TREE = (
    (r"ti,tas5770l", "speakers"), (r"cirrus,cs42l8[34]", "headphones"),
    (r"apple,t\d+-aop-audio", "microphones"),
    (r"apple,t\d+-isp", "camera"), (r"apple,t\d+-aop-als", "light_sensor"),
    (r"apple,mesa-fingerprint", "fingerprint"), (r"apple,t\d+-ane", "neural_engine"),
    (r"apple,t\d+-avd", "video_decoder"), (r"apple,sep", "secure_enclave"),
)
TOUCH_ID = ("fingerprint", "secure_enclave")     # the sensor, and the chip that checks its fingers
# The few places those chips sit, rather than every device on the board (a Mac lists hundreds).
DEVICE_TREE_PATHS = ("i2c/devices/*", "spi/devices/*") + tuple(
    f"platform/devices/{name}" for name in ("*.isp", "*.ane", "*.avd", "*.sep", "als.*", "audio.*"))
# USB sound has its USB row; a Mac's own cards are the speakers, headphones and microphones above.
OTHER_ROWS_SOUND = ("USB-Audio", "macaudio", "aop_audio", "apple_dcp")
CARD = re.compile(r"^\s*(\d+) \[[^\]]*\]: (\S+) - (.+)$", re.M)
COMPANY = re.compile(r",? (Inc\. and subsidiaries|Corporation|Inc\.|Corp\.)(?= )")


def _text(probe, path):
    return (probe.read(path) or "").strip()


def _field(uevent, key):
    m = re.search(rf"^{key}=(\S+)$", uevent, re.M)
    return m[1] if m else None


def _driver(probe, dev):
    """What Part says of the driver running a device: its name and, when it has one, its own version."""
    uevent = _text(probe, f"{dev}/uevent")
    name = _field(uevent, "DRIVER")
    if not name:
        return {}
    if _field(uevent, "HID_ID") and not name.startswith("hid"):
        name = f"hid-{name}"        # keyboards' and trackpads' drivers leave it out: "apple" is hid-apple
    module = f"{dev}/driver/module"
    version = _text(probe, f"{module}/version")
    return {"driver": name, "driver_version": version if re.fullmatch(r"[\w.+:~-]{1,30}", version) else None,
            "own_module": "O" in _text(probe, f"{module}/taint")}


def _device_tree(probe):
    found = {}
    for pattern in DEVICE_TREE_PATHS:
        for dev in probe.glob(f"/sys/bus/{pattern}"):
            uevent = _text(probe, f"{dev}/uevent")
            compatible = _field(uevent, "OF_COMPATIBLE_0") or ""
            kind = next((k for p, k in DEVICE_TREE if re.fullmatch(p, compatible)), None)
            if kind:          # two speaker amplifiers are one pair of speakers
                found[kind] = found.get(kind) or _driver(probe, dev)
    # Omarchy's Mac support records at each start whether Touch ID can be used here (omarchy-mac-touchid-status).
    state = _text(probe, "/run/omarchy-mac/touchid") if "fingerprint" in found else ""
    state = state if re.fullmatch(r"[a-z0-9:-]{1,40}", state) else None
    return [Part(kind, state=state if kind in TOUCH_ID else None, **driver) for kind, driver in found.items()]


def _bluetooth(probe):
    out = []
    for path in probe.glob("/sys/class/bluetooth/hci*"):
        if not re.fullmatch(r"hci\d+", os.path.basename(path)):
            continue          # hci0:11 is a connection, not an adapter
        uevent = _text(probe, f"{path}/device/uevent")
        slot = _field(uevent, "PCI_SLOT_NAME")
        name = _chip_name(probe, slot, "") if slot else None
        driver = _driver(probe, f"{path}/device") or {"driver": "bluetooth"}
        asked = driver["driver"] == "hci_bcm4377"
        firmware = probe.run("bluetooth-version", os.path.basename(path)) if asked else None
        out.append(Part("bluetooth", COMPANY.sub("", name) if name else None, firmware=firmware, **driver))
    return out


def _inputs(probe):
    out = []
    for path in probe.glob(f"{INPUT}/input*"):
        if _text(probe, f"{path}/id/bustype") not in BUILT_IN_BUSES:
            continue
        try:
            properties = int(_text(probe, f"{path}/properties") or "0", 16)
        except ValueError:
            properties = 0
        if probe.glob(f"{path}/input*::capslock"):
            kind = "keyboard"
        elif properties & POINTER and properties & BUTTONPAD:
            kind = "trackpad"
        elif properties & DIRECT:
            kind = "touchscreen"
        else:
            continue
        out.append(Part(kind, _text(probe, f"{path}/name") or None,
                        **(_driver(probe, f"{path}/device") or {"driver": "input"})))
    return out


def _cameras(probe):
    """USB cameras (a laptop's own is usually one); each may offer several streams, the first at index 0."""
    out = []
    for path in probe.glob("/sys/class/video4linux/video*"):
        driver = _driver(probe, f"{path}/device")
        if driver.get("driver") == "uvcvideo" and _text(probe, f"{path}/index") == "0":
            out.append(Part("camera", _text(probe, f"{path}/name") or None, **driver))
    return out


def _sound(probe):
    return [Part("sound", name.strip(), **(_driver(probe, f"/sys/class/sound/card{n}/device") or {"driver": card}))
            for n, card, name in CARD.findall(probe.read("/proc/asound/cards") or "") if card not in OTHER_ROWS_SOUND]


def _usb_c(probe):
    ports = [p for p in probe.glob("/sys/class/typec/port*") if re.fullmatch(r"port\d+", os.path.basename(p))]
    if not ports:
        return []
    return [Part("usb_c", count=len(ports), used=sum(1 for p in ports if probe.exists(f"{p}-partner")),
                 **(_driver(probe, f"{ports[0]}/device") or {"driver": "typec"}))]


def _usb_driver(probe, dev):
    """A USB device has a driver for each of its jobs: sound and buttons, say. Named together."""
    found = {d["driver"]: d for d in (_driver(probe, i) for i in probe.glob(f"{dev}:*")) if d}
    if len(found) < 2:
        return next(iter(found.values()), {})
    return {"driver": " + ".join(sorted(found)), "own_module": any(d["own_module"] for d in found.values())}


def _usb(probe):
    """Everything plugged in or wired over USB, hubs included; the computer's own root hubs are not parts."""
    out = {}
    for path in probe.glob(f"{USB}/*/idVendor"):
        dev = os.path.dirname(path)
        cls = _text(probe, f"{dev}/bDeviceClass").lower()
        if os.path.basename(dev).startswith("usb") or cls == "e0":      # e0: the Bluetooth adapter
            continue
        ident = f"{_text(probe, path)}:{_text(probe, f'{dev}/idProduct')}".lower()
        if ident in out:
            out[ident].count += 1
            continue
        maker, product = _text(probe, f"{dev}/manufacturer"), _text(probe, f"{dev}/product")
        # "Anker Innovations Limited" makes the "Anker USB-C Hub Device": its first word says it already.
        said = not maker or maker.split()[0].lower() in product.lower().split()
        name = product if said else COMPANY.sub("", f"{maker} {product}").strip()
        bcd = _text(probe, f"{dev}/bcdDevice").lower()
        release = _release(bcd) or (bcd if re.fullmatch(r"[0-9a-f]{4}", bcd) else None)       # "00a4" isn't decimal
        billboard = _only_billboard(probe, dev)
        out[ident] = Part("hub" if cls == "09" else "usb", name or None, usb_id=ident,
                          release=None if billboard else release, billboard=billboard,
                          **_usb_driver(probe, dev))
    return list(out.values())


def _management(probe):
    from onspec.detect.gpu import management_displays
    return [Part("management_display", name, **_driver(probe, f"/sys/bus/pci/devices/{bus_id}"))
            for bus_id, name in management_displays(probe)]


def detect_parts(probe):
    return (_inputs(probe) + _device_tree(probe) + _cameras(probe) + _sound(probe) + _bluetooth(probe)
            + _management(probe) + _usb_c(probe) + _usb(probe))
