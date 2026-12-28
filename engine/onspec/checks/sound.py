# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sound: does Linux use each sound device, and why not when it doesn't."""
from onspec.checks.base import Status, result
from onspec.checks.firmware import usb_versions


def usb_id(s):
    """A USB sound device's id, "194f:0303": what its row under Devices would be listed by."""
    return f"{s.vendor_id}:{s.device_id}" if s.bus == "usb" and s.vendor_id and s.device_id else None


def _on_usb(s, hw, profiles, versions):
    """(its profile's name, its version) for a USB sound device: it has this row and none under Devices."""
    ident = usb_id(s)
    part = next((p for p in hw.parts if ident and p.usb_id == ident), None)
    profile = profiles.for_usb(ident) if ident else None
    # what the Firmware page shows for it, even when that is no number yet: its USB release isn't its firmware's
    version = versions[ident] if ident in versions else (f"release {part.release}" if part and part.release else None)
    return (profile.name if profile else None), version


def _device(s, hw, profiles, versions):
    sold, version = _on_usb(s, hw, profiles, versions)
    cid, title = f"sound.device:{s.bus_id}", f"{sold or s.name or 'Sound device'}: used by Linux"
    if s.card or (s.driver and not s.cards_listed):
        named = s.driver and s.driver != "a driver"
        return result(cid, title, Status.PASS,
                      measured=", ".join(t for t in (f"in use ({s.driver})" if named else "in use", version) if t),
                      expected="in use", why="Linux has a sound card for it, so programs can play or record through it.")
    if s.skipped:
        on_usb = ", ".join(u.name for u in hw.sound if u.bus == "usb" and u.name)
        return result(cid, title, Status.INFO, measured="left off by Linux",
                      why="Linux's sound driver leaves this controller off on purpose: on this board nothing is "
                          "connected to it." + (f" The sound here is on USB: {on_usb}." if on_usb else
                                                " Boards like this carry their sound on USB."))
    if s.driver:
        return result(cid, title, Status.INFO, measured="driver loaded, no sound card",
                      why="Linux's driver took this controller and found nothing on it to play through.")
    return result(cid, title, Status.WARN, measured="no driver", expected="in use", brief="Driver missing",
                  why="Linux has loaded no driver for this sound device, so nothing plugged into it can be used. "
                      "The part itself may be fine.",
                  fix="If you don't use it, there is nothing to do. If you do: update the system and restart, "
                      "and if it stays, search the web for the name and number shown here "
                      f"({s.vendor_id}:{s.device_id}).")


def checks(hw, profiles, confirmed):
    versions = usb_versions(hw, profiles) if any(usb_id(s) for s in hw.sound) else {}
    return [_device(s, hw, profiles, versions) for s in hw.sound]
