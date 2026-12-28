# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Network adapters: information only (owner decision). Every adapter gets a row: what it is
under Check, its link under Measured, its rated speed under Rated."""
from onspec.checks.base import Status, join_notes, profile_fact, result

LEGACY_MBPS = 54        # the fastest rate housekeeping packets are sent at


def _band(freq):
    if freq is None:
        return "?"
    if freq < 3000:
        return "2.4"
    return "5" if freq < 5925 else "6"


def _rated(nic, hw, profiles):
    profile = profiles.for_nic(nic)
    f, note = profile_fact(profiles, profile, "max_mbps", hw)
    return profile, (int(f.value) if f else None), note


def _row(rid, title, measured, rated, note, brief=None):
    return result(rid, title, Status.INFO, measured=measured,
                  expected=f"up to {rated} Mb/s" if rated else None,
                  why="Shown for reference.", note=note, brief=brief)


SLOW_FIX = ("If the router or switch is rated for more, try another cable, then another of its ports. "
            "If it isn't, that is the limit: press Keep.")


def _wired(nic, rated, note, confirmed):
    """A wired adapter's row, and whether its link reaches the adapter's rating."""
    rid, title = f"network.wired:{nic.name}", f"Wired network ({nic.name})"
    if nic.state != "up":
        row = _row(rid, title, "not connected", rated, note)
        row.performance = "unused"
        return row
    measured = f"{nic.speed_mbps} Mb/s" if nic.speed_mbps else "no speed reported"
    row = _row(rid, title, measured, rated, note, measured)
    if not rated or not nic.speed_mbps:
        return row
    if nic.speed_mbps >= rated:
        row.performance = "met"
        return row
    # slower than the adapter can go: often a cable or a switch port, sometimes on purpose. "Keep" is saved
    # for this adapter model at this speed, as a monitor's refresh rate is (checks/display.py)
    row.choice = f"network.keep:{nic.vendor_id}:{nic.device_id}@{nic.speed_mbps}"
    if row.choice in confirmed:
        row.status, row.performance, row.action = Status.PASS, "met", "unkeep"
        row.why = f"You keep it at {nic.speed_mbps} Mb/s on purpose."
        return row
    row.performance, row.action, row.fix = "below", "keep", SLOW_FIX
    row.note = join_notes(f"This adapter is rated for {rated} Mb/s; the link runs at {nic.speed_mbps} Mb/s. A link is as fast as its "
                          "slower end: if the router or switch port is rated for less, nothing is wrong and you can press Keep.",
                          note)
    return row


def faster_unused(hw, profiles):
    """Wired ports left unused that are rated faster than the wired link in use: each with its profile,
    rating and known issues, and that link's speed. The first has the "faster port unused" row."""
    wired = [n for n in hw.nics if n.kind == "wired"]
    active = max((n.speed_mbps or 0 for n in wired if n.state == "up"), default=0)
    faster = []
    for nic in wired:
        if nic.state == "up":
            continue
        profile, rated, _ = _rated(nic, hw, profiles)
        if rated and rated > active:
            issue, _ = profile_fact(profiles, profile, "known_issues", hw)
            faster.append((nic, profile, rated, issue))
    return faster, active


def checks(hw, profiles, confirmed):
    wired = [n for n in hw.nics if n.kind == "wired"]
    faster, active = faster_unused(hw, profiles)
    shown_as_faster = faster[0][0] if faster else None

    out = []
    for nic in wired:
        if nic is shown_as_faster:          # its own row says it's the faster port, unused
            continue
        _, rated, note = _rated(nic, hw, profiles)
        out.append(_wired(nic, rated, note, confirmed))
    if faster:
        nic, profile, rated, issue = faster[0]
        out.append(result("network.unused_faster",
                          f"Faster network port unused: {profile.name} ({nic.name})", Status.INFO,
                          measured="not connected", expected=f"up to {rated} Mb/s",
                          why="A faster port on this computer is not in use.",
                          performance="unused",
                          note=join_notes(f"In use: {active} Mb/s." if active else None,
                                          issue.value if issue else None)))
    else:
        out.append(result("network.unused_faster", "Faster network port unused", Status.NA,
                          why="No faster unused wired port is known."))
    for nic in hw.nics:
        if nic.kind != "wifi":
            continue
        _, rated, note = _rated(nic, hw, profiles)
        w = nic.wifi
        if not w:
            measured = "not connected"
        else:
            rx, tx = w.get("rx_mbps") or 0, w.get("tx_mbps") or 0
            # iw reports the rate of the last packet received: a beacon at an old basic rate
            # (54 Mb/s or less) says nothing about a link that sends far faster.
            rates = f"send {tx:.0f} Mb/s" if rx <= LEGACY_MBPS < tx else f"receive {rx:.0f} / send {tx:.0f} Mb/s"
            measured = f"{_band(w.get('freq_mhz'))} GHz, {rates}"
        out.append(_row(f"network.wifi:{nic.name}", f"Wi-Fi ({nic.name})", measured, rated, note,
                        f"Wi-Fi {_band(w.get('freq_mhz'))} GHz" if w else None))
    for nic in hw.nics:
        if nic.kind != "wwan":
            continue
        _, rated, note = _rated(nic, hw, profiles)
        row = _row(f"network.wwan:{nic.name}", f"Mobile broadband ({nic.name})",
                   "connected" if nic.in_use else "not connected", rated, note)
        if not nic.in_use and nic.modem_state == "disabled" and nic.fcc_unlock == "off":
            row.measured = "off: FCC-locked"
            row.why = ("The modem is off and ModemManager's unlock for it isn't turned on, so it's probably "
                       "FCC-locked: computer makers ship these modems locked, and ModemManager won't switch one "
                       "on until an unlock runs. If you turned its radio off yourself, turn it back on instead.")
            ident = f"{nic.vendor_id}:{nic.device_id}"
            row.fix = (f"Turn on ModemManager's unlock for it (some unlock scripts need xxd): "
                       f"omarchy-pkg-add tinyxxd; "
                       f"sudo ln -sf /usr/share/ModemManager/fcc-unlock.available.d/{ident} "
                       f"/etc/ModemManager/fcc-unlock.d/{ident}; sudo systemctl restart ModemManager. "
                       "On a Lenovo, its own lenovo-wwan-unlock (AUR) does the same and also applies "
                       "Lenovo's transmit-power limits.")
        out.append(row)
    return out
