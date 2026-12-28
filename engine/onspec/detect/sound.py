# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sound devices: the controllers on PCI, the sound cards Linux made of them, and USB sound."""
import os
import re

from onspec.detect.devices import _named
from onspec.detect.pci import pci_id
from onspec.model import SoundDevice

AUDIO = ("0x0401", "0x0403")           # PCI classes: audio device, HD audio controller
_CARD = re.compile(r"^\s*(\d+) \[(\S+)\s*\]: (\S+) - (.*)$")
# The HD audio driver keeps a list of controllers with nothing wired to them (a board whose own
# sound is on USB) and says so when it leaves one off. Older kernels call the list a blacklist.
_SKIPPED = "snd_hda_intel {}: Skipping the device on the "


def _cards(probe):
    """{number: (id, kind, name, short name)} from /proc/asound/cards: " 0 [Audio ]: USB-Audio - USB Audio" and,
    on the next line, "Generic USB Audio at usb-0000:29:00.3-6, high speed"."""
    cards, last = {}, None
    for line in (probe.read("/proc/asound/cards") or "").splitlines():
        m = _CARD.match(line)
        if m:
            last = m[1]
            cards[last] = (m[2], m[3], m[4].strip(), m[4].strip())
        elif last and line.strip():
            cards[last] = cards[last][:2] + (line.strip().split(" at ")[0], cards[last][3])
            last = None
    return cards


def _codec(probe, number):
    for path in sorted(probe.glob(f"/proc/asound/card{number}/codec#*")):
        m = re.search(r"^Codec: (.+)$", probe.read(path) or "", re.M)
        if m:
            return m[1].strip()
    return None


def detect_sound(probe):
    log = probe.run("kernel-log") or ""
    on_pci = {}                         # a PCI device -> its sound card's number and its id's path
    # the card sits on the controller, or on a device the driver made under it (a laptop's DSP)
    for pattern in ("/sys/bus/pci/devices/*/sound/card*/id", "/sys/bus/pci/devices/*/*/sound/card*/id"):
        for path in probe.glob(pattern):
            bus_id = path[len("/sys/bus/pci/devices/"):].split("/")[0]
            on_pci.setdefault(bus_id, (os.path.basename(os.path.dirname(path))[4:], path))
    cards, out = _cards(probe), []
    listed = probe.read("/proc/asound/cards") is not None      # an older snapshot doesn't carry the list
    for path in sorted(probe.glob("/sys/bus/pci/devices/*/class")):
        if not (probe.read(path) or "").strip().startswith(AUDIO):
            continue
        dev = os.path.dirname(path)
        bus_id = os.path.basename(dev)
        driver = re.search(r"^DRIVER=(\S+)", probe.read(f"{dev}/uevent") or "", re.M)
        driver = driver[1] if driver else "a driver" if probe.exists(f"{dev}/driver") else None
        number, card_id = on_pci.get(bus_id, (None, None))
        out.append(SoundDevice(bus_id, "pci", _named(probe, bus_id), pci_id(probe.read(f"{dev}/vendor")),
                               pci_id(probe.read(f"{dev}/device")), driver,
                               (probe.read(card_id) or "").strip() or None if card_id else None,
                               _codec(probe, number) if number else None,
                               _SKIPPED.format(bus_id) in log, cards_listed=listed,
                               card_name=cards[number][3] if number in cards else None))
    for number, (card, kind, name, _short) in sorted(cards.items(), key=lambda c: int(c[0])):
        ids = (probe.read(f"/proc/asound/card{number}/usbid") or "").strip().split(":")
        if len(ids) == 2:
            out.append(SoundDevice(f"card{number}", "usb", name, ids[0], ids[1], kind, card))
    return out
