# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Devices: the parts with no rating to compare, so that everything in the computer is listed.
Information only: a driver being there doesn't say the part works, so no row passes or fails."""
import re
from collections import Counter

from onspec.checks.base import Status, result
from onspec.checks.firmware import usb_versions
from onspec.checks.sound import usb_id

TITLES = {"keyboard": "Keyboard", "trackpad": "Trackpad", "touchscreen": "Touchscreen", "speakers": "Speakers",
          "headphones": "Headphone jack", "microphones": "Microphones", "camera": "Camera",
          "light_sensor": "Ambient light sensor", "fingerprint": "Fingerprint reader",
          "neural_engine": "Neural Engine", "video_decoder": "Video decoder", "secure_enclave": "Secure Enclave",
          "sound": "Sound", "bluetooth": "Bluetooth", "usb_c": "USB-C ports",
          "management_display": "Remote management display"}
MANAGEMENT = ("The board's management controller has a display output of its own, so the computer's screen can "
              "be seen from a remote console. It is not a graphics card, and nothing is drawn with it.")
HAS_DRIVER = "Linux has a driver for it. OnSpec lists it but doesn't test it."
NO_DRIVER = "No driver is running for it, so it can't be used."
TOUCH_ID = {     # by the first word of what Omarchy's Mac support recorded: (measured, why, fix)
    "unsupported": ("not supported yet", "Omarchy's Mac support doesn't turn Touch ID on for this Mac yet. There is "
                    "nothing to fix here: when that changes, it comes with a system update.",
                    None),
    "available": ("not set up", "This Mac can use Touch ID, once you turn it on.",
                  "Run: omarchy-setup-security-fingerprint"),
    "ready": ("ready", HAS_DRIVER, None),
}
PLUGGED_IN = "It is connected over USB. OnSpec lists it but doesn't test it."


KERNEL_DRIVER = "The driver is part of Linux and has no version of its own: it is as new as the kernel, "


def _versions(part, kernel, firmware=None):
    """What can be said of a part's versions: its firmware's when known, then its driver's."""
    out = [f"firmware {firmware}"] if firmware else []
    if part.driver:
        short = re.match(r"\d+(\.\d+)+", kernel or "")
        if part.driver_version:
            out.append(f"{part.driver} driver {part.driver_version}")
        elif short and not part.own_module:
            out.append(f"{part.driver} driver, Linux {short[0]}")
        else:
            out.append(f"{part.driver} driver")
    return ", ".join(out)


def _about(why, part, kernel):
    built_in = part.driver and kernel and not part.driver_version and not part.own_module
    return f"{why} {KERNEL_DRIVER}{kernel}." if built_in else why


def _usb(part, profiles, on_firmware_page, kernel):
    has_firmware_row = part.usb_id in on_firmware_page
    version = on_firmware_page.get(part.usb_id, f"release {part.release}" if part.release else "")
    profile = profiles.for_usb(part.usb_id)
    name = (profile.name if profile else None) or part.name or f"USB device {part.usb_id}"
    # a hub at work, or a dock's chip OnSpec has no name for: listed, but folded into one line (docs/panels.md)
    fold = "hubs" if (part.kind == "hub" and part.driver) or (part.billboard and not profile) else None
    return result(f"devices.usb:{part.usb_id}", name, Status.INFO, why=_about(PLUGGED_IN, part, kernel),
                  note=None if has_firmware_row or not profile else profile.fixes.get("firmware"), fold=fold,
                  measured=", ".join(t for t in ("" if part.count == 1 else f"{part.count} connected",
                                                 version,
                                                 _versions(part, kernel)) if t) or "connected")


def checks(hw, profiles, confirmed):
    nics = {f"{n.vendor_id}:{n.device_id}" for n in hw.nics if n.bus == "usb"}      # on the Network page
    on_firmware_page = usb_versions(hw, profiles)
    kernel = hw.platform.kernel
    firmware = {"camera": hw.firmware.apple.get("camera")}
    on_sound_page = {s.card_name for s in hw.sound if s.card_name}
    sound_on_usb = {usb_id(s) for s in hw.sound} - {None}                # each has its row on the Sound page
    parts = [p for p in hw.parts if not (p.kind == "sound" and p.name in on_sound_page) and p.usb_id not in sound_on_usb]
    total, seen, out = Counter(p.kind for p in parts), Counter(), []
    for part in parts:
        if part.usb_id:
            if part.usb_id not in nics:
                out.append(_usb(part, profiles, on_firmware_page, kernel))
            continue
        seen[part.kind] += 1
        several = total[part.kind] > 1
        cid = f"devices.{part.kind}" + (f":{seen[part.kind]}" if several else "")
        title = TITLES[part.kind] + (f" {seen[part.kind]}" if several else "")
        why, fix = _about(HAS_DRIVER, part, kernel) if part.driver else NO_DRIVER, None
        if part.kind == "management_display":
            why = MANAGEMENT if part.driver else f"{MANAGEMENT} {NO_DRIVER}"
        name = part.name or (hw.firmware.bluetooth_adapter if part.kind == "bluetooth" else None)
        if name:
            title += f": {name}"
        versions = _versions(part, kernel, part.firmware or (firmware.get(part.kind) if part.driver == "apple-isp" else None))
        touch_id = TOUCH_ID.get((part.state or "").split(":")[0])
        if touch_id:
            measured, why, fix = touch_id
        elif part.kind == "usb_c":
            measured = f"{part.count} port{'' if part.count == 1 else 's'}, {part.used} in use, {versions}"
        elif not part.driver:
            measured = "no driver"
        else:
            measured = versions
        out.append(result(cid, title, Status.INFO, measured=measured, why=why, fix=fix))
    if out:
        out[0].brief = f"{len(out)} listed"
    return out
