# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Sound: does Linux use each sound device, and why not when it doesn't."""
from onspec.checks.base import Status, result


def _device(s, hw):
    cid, title = f"sound.device:{s.bus_id}", f"{s.name or 'Sound device'}: used by Linux"
    if s.card or (s.driver and not s.cards_listed):
        named = s.driver and s.driver != "a driver"
        return result(cid, title, Status.PASS, measured=f"in use ({s.driver})" if named else "in use",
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
    return [_device(s, hw) for s in hw.sound]
