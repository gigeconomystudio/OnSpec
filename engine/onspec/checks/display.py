# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Monitors. Refresh rate, VRR and HDR are personal choices (owner decision),
so these are information only; checklist items need the user's confirmation."""
import re

from onspec.checks.base import Status, gauge, profile_fact, result
from onspec.checks.gpu import is_discrete


BUILT_IN = ("eDP", "LVDS", "DSI")


def is_built_in(d):
    """A laptop's or tablet's own screen, wired straight to the graphics chip."""
    return d.connector.split("-")[0] in BUILT_IN


def display_name(d):
    """A readable name: the model, unless the compositor only knows a product code ("0x1411")."""
    model = (d.model or "").strip()
    if model and not re.fullmatch(r"0x[0-9a-fA-F]+", model):
        return model
    if d.edid_name:
        return d.edid_name
    if is_built_in(d):
        return "Built-in display"
    return model or d.connector


def edid_key(d):
    if not d.edid_mfg or d.edid_product is None:
        return None
    return f"{d.edid_mfg}:{d.edid_product:04x}"


def _mode(d, hw, profile, profiles, confirmed):
    measured = f"{d.width}×{d.height} at {d.refresh_hz:.0f} Hz"
    note = fix = source = None
    f, community = profile_fact(profiles, profile, "max_refresh_hz", hw)
    expected = f"up to {f.value} Hz" if f is not None else None
    best = d.best_refresh_hz if d.best_refresh_hz is not None else d.refresh_hz
    if f is not None and float(f.value) > best + 1:       # 239.76 Hz is 240
        note = f"This monitor is rated for {f.value} Hz; this connection offers up to {best:.0f} Hz."
        fix = profile.fixes.get("rated_modes")
        source = f.source
    elif f is not None and round(d.refresh_hz) < float(f.value) - 1:
        # the connection offers the rating and a slower mode is chosen: below it all the same
        note = f"This monitor is rated for {f.value} Hz; it is set to {d.refresh_hz:.0f} Hz."
        fix = f"Choose {f.value} Hz in the display settings, or press Keep if this is on purpose."
        source = f.source
    if note:
        # below the rating on purpose: "Keep 120 Hz", saved for this monitor model at this rate, so a
        # cable moved to another port keeps it and a different rate shows again
        hz = f"{d.refresh_hz:.0f}"
        choice = f"display.keep:{edid_key(d) or d.connector}@{hz}"
        if choice in confirmed:
            return result(f"display.mode:{d.connector}", f"{display_name(d)}: mode", Status.PASS,
                          measured=measured, why=f"You keep it at {hz} Hz on purpose.", expected=expected,
                          brief=f"{hz} Hz", action="unkeep", choice=choice, performance="met",
                          gauge=gauge(round(d.refresh_hz), float(f.value)))
        return result(f"display.mode:{d.connector}", f"{display_name(d)}: mode", Status.INFO,
                      measured=measured, why="Refresh rate is your choice; shown for reference.",
                      note=note, fix=fix, source=source, expected=expected, brief=f"{hz} Hz",
                      action="keep", choice=choice, performance="below",
                      gauge=gauge(round(d.refresh_hz), float(f.value)))
    return result(f"display.mode:{d.connector}", f"{display_name(d)}: mode", Status.INFO,
                  measured=measured, why="Refresh rate is your choice; shown for reference.",
                  note=note or community, fix=fix, source=source, expected=expected,
                  brief=f"{d.refresh_hz:.0f} Hz", performance="met" if f is not None else None,
                  gauge=gauge(round(d.refresh_hz), float(f.value) if f is not None else None))


def _vrr(d):
    if d.vrr_capable and d.vrr_on:
        measured = "on"
    elif d.vrr_capable:
        measured = "available but off"
    else:
        measured = "not available"
    return result(f"display.vrr:{d.connector}", f"{display_name(d)}: variable refresh (VRR)",
                  Status.INFO, measured=measured, why="A personal choice; shown for reference.")


def _hdr(d):
    return result(f"display.hdr:{d.connector}", f"{display_name(d)}: HDR", Status.INFO,
                  measured="available" if d.hdr_capable else "not available",
                  why="A personal choice; shown for reference.")


# Monitors of one model share their checklist: its ids name the model, because
# saved confirmations must survive moving a cable.
def _checklist(d, profile, confirmed):
    key = edid_key(d)
    out = []
    for item in profile.checklist:
        cid = f"display.checklist:{key}:{item['id']}"
        title = f"{profile.name}: {item['id'].replace('_', ' ')}"
        if cid in confirmed:
            out.append(result(cid, title, Status.PASS, measured="confirmed by you",
                              why=item["text"], source=item.get("source"), action="unconfirm"))
        else:
            out.append(result(cid, title, Status.CANT_VERIFY, measured="needs your confirmation",
                              why=item["text"], fix=f"onspec confirm {cid}", source=item.get("source"),
                              action="confirm"))
    return out


def _plugged_in(hw):
    """On a desktop with a graphics card, the monitor belongs in the card; on a laptop, a card in a
    Thunderbolt enclosure should drive the monitors besides the laptop's own screen."""
    cid, title = "display.plugged_in", "Monitor plugged into the graphics card"
    laptop = hw.platform.laptop
    cards = {g.bus_id for g in hw.gpus if is_discrete(g) and (g.external or not laptop)}
    known = [d for d in hw.displays if d.gpu_bus_id and not (laptop and is_built_in(d))]
    if not cards or not known:
        return result(cid, title, Status.NA, why="Only judged on desktops with a graphics card, and on laptops "
                                                 "with a monitor and a card in a Thunderbolt enclosure.")
    elsewhere = [display_name(d) for d in known if d.gpu_bus_id not in cards]
    if not elsewhere:
        return result(cid, title, Status.PASS, measured="yes", expected="yes",
                      why="The graphics card draws the picture and sends it straight to the monitor.")
    if laptop:
        why = ("A game the card draws has to come back over Thunderbolt to reach the laptop's port, which "
               "slows it and takes room on the link the card needs.")
        if len(elsewhere) < len(known):
            return result(cid, title, Status.INFO, measured=f"not {', '.join(elsewhere)}", expected="yes",
                          why=f"One monitor uses the laptop's own port. Fine for a second screen. {why}")
        return result(cid, title, Status.WARN, measured="no, into the laptop", expected="yes",
                      brief="Wrong port", why=why,
                      fix="Move the monitor's cable from the laptop to a port on the graphics card in its "
                          "enclosure.")
    if len(elsewhere) < len(known):
        return result(cid, title, Status.INFO, measured=f"not {', '.join(elsewhere)}", expected="yes",
                      why="One monitor uses the motherboard's port. Fine for a second screen; slower for games.")
    return result(cid, title, Status.WARN, measured="no, into the motherboard", expected="yes",
                  brief="Wrong port",
                  why="The graphics card you paid for isn't driving the monitor.",
                  fix="Move the monitor's cable from the motherboard to a port on the graphics card.")


def checks(hw, profiles, confirmed):
    out, listed = [_plugged_in(hw)], set()
    for d in hw.displays:
        profile = profiles.for_display(d)
        out += [_mode(d, hw, profile, profiles, confirmed), _vrr(d), _hdr(d)]
        if profile is not None and edid_key(d) not in listed:
            listed.add(edid_key(d))
            out += _checklist(d, profile, confirmed)
    return out
