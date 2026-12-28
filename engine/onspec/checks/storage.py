# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Drives: PCIe link, health (SMART) and TRIM (firmware is the firmware module's)."""
from onspec.checks.base import Status, gauge, result

WEAR_WARN_PERCENT = 80


def _link(d):
    cid, title = f"storage.link:{d.name}", f"{d.model or d.name}: PCIe link"
    link = d.link
    if not d.slotted:
        return result(cid, title, Status.NA, why="This drive is built in to the computer, not on a PCIe slot.")
    if None in (link.cur_gen, link.cur_width, link.expected_gen, link.expected_width):
        return result(cid, title, Status.CANT_VERIFY, why="The drive's link speed could not be read.")
    measured = f"PCIe {link.cur_gen}.0 ×{link.cur_width}"
    expected = f"PCIe {link.expected_gen}.0 ×{link.expected_width}"
    bar = gauge(link.cur_width * 2 ** link.cur_gen, link.expected_width * 2 ** link.expected_gen)
    if link.cur_gen < link.expected_gen or link.cur_width < link.expected_width:
        return result(cid, title, Status.WARN, measured=measured, expected=expected,
                      why="The drive runs slower than both it and its slot support.", gauge=bar,
                      fix="Move the drive to an M.2 slot wired to the CPU, or check the slot's mode in the BIOS.")
    return result(cid, title, Status.PASS, measured=measured, expected=expected,
                  why="The drive runs at full speed.", gauge=bar)


def _on_for(seconds):
    hours = seconds / 3600
    if hours < 48:
        return f"{round(hours)} hours"
    days = hours / 24
    return f"{round(days)} days" if days < 730 else f"{days / 365:.1f} years"


def _ata_health(d, cid, title):
    """A SATA drive: its own verdict, and the sectors it has had to give up on."""
    h = d.ata
    if h is None:
        why = {"off": "Health reporting is switched off on this drive, so there is nothing to read.",
               "not yet": "The drive's health report has not been read yet since the computer started."}.get(
                   d.ata_unread, "The drive's health report could not be read (udisks2 not running?).")
        return result(cid, title, Status.CANT_VERIFY, why=why)
    bad = h["bad_sectors"] if isinstance(h["bad_sectors"], int) and h["bad_sectors"] > 0 else 0
    measured = ("failure reported" if h["failing"] else "no failure reported") + f", {bad} bad sectors"
    if isinstance(h["power_on_seconds"], int) and h["power_on_seconds"] > 0:
        measured += f", {_on_for(h['power_on_seconds'])} powered on"
    expected = "no failure reported, 0 bad sectors"
    if h["failing"]:
        return result(cid, title, Status.FAIL, measured=measured, expected=expected, brief="Failing",
                      why="The drive itself reports that it is failing. Data on it is at risk.",
                      fix="Back up this drive now and plan to replace it.")
    if bad or (isinstance(h["failing_attributes"], int) and h["failing_attributes"] > 0):
        return result(cid, title, Status.WARN, measured=measured, expected=expected,
                      brief=f"{bad} bad sectors" if bad else "Health measure past its limit",
                      why="The drive has had to give up on parts of its surface. That often grows.",
                      fix="Keep backups current and plan a replacement.")
    return result(cid, title, Status.PASS, measured=measured, expected=expected,
                  why="The drive reports good health.")


def _health(d):
    cid, title = f"storage.health:{d.name}", f"{d.model or d.name}: health"
    if d.kind == "sata":
        return _ata_health(d, cid, title)
    s = d.smart
    keys = ("percent_used", "media_errors", "avail_spare", "spare_thresh", "critical_warning")
    if s is None or any(not isinstance(s.get(k), (int, float)) for k in keys):
        return result(cid, title, Status.CANT_VERIFY,
                      why="The drive's health report could not be read (udisks2 not running?).")
    measured = f"{s['percent_used']}% worn, {s['media_errors']} media errors, {s['avail_spare']}% spare"
    bar = gauge(s["percent_used"], WEAR_WARN_PERCENT, limit=True)
    if s["critical_warning"] != 0 or s["media_errors"] > 0 or s["avail_spare"] < s["spare_thresh"]:
        return result(cid, title, Status.FAIL, measured=measured, brief="Failing",
                      why="The drive reports damage. Data on it is at risk.",
                      fix="Back up this drive now and plan to replace it.")
    if s["percent_used"] >= WEAR_WARN_PERCENT:
        return result(cid, title, Status.WARN, measured=measured, gauge=bar, brief="Nearly worn out",
                      why="The drive is near the end of its rated write life.",
                      fix="Keep backups current and plan a replacement.")
    return result(cid, title, Status.PASS, measured=measured, why="The drive reports good health.",
                  gauge=bar, brief=f"{s['percent_used']}% worn",
                  expected=f"under {WEAR_WARN_PERCENT}% worn, 0 media errors, spare above {s['spare_thresh']}%")


TRIMMING = ("Trimming tells an SSD which blocks no longer hold files, so it can clear them ahead of time. That may "
            "keep writing fast as the drive fills up, and may help it last longer. It doesn't touch your files.")


def _trim(hw):
    cid, title = "storage.trim", "Weekly SSD trimming"
    ssds = [d for d in hw.drives if not d.rotational]
    if not ssds:
        return result(cid, title, Status.NA, why="Only for SSDs, and none was found.")
    trim = ssds[0].trim
    if trim is None:
        return result(cid, title, Status.CANT_VERIFY, why="TRIM settings could not be read.")
    if trim:
        return result(cid, title, Status.PASS, expected="on", why=TRIMMING,
                      measured=f"on, {ssds[0].trim_how}" if ssds[0].trim_how else "on")
    return result(cid, title, Status.WARN, measured="off", expected="on", brief="Trimming off", action="setup",
                  why=f"{TRIMMING} It is turned off here.",
                  fix="Press Set up, or run: sudo systemctl enable --now fstrim.timer")


def checks(hw, profiles, confirmed):
    out = []
    for d in hw.drives:
        if d.kind == "nvme" and d.link is not None:
            out.append(_link(d))
        out.append(_health(d))
    return out + [_trim(hw)]
