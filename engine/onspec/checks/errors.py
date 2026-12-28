# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Errors page: what the kernel has logged about failing hardware since the computer started.

One row for each kind of part looked for, there on a clean day too ("none logged"), so the page
says what was checked. A report counts once however many lines it took, and says when it happened.
The advice follows the evidence: one report on its own is often a one-off."""
import datetime

from onspec.checks.base import NOT_READ, Status, result

APPLE_DIAGNOSTICS = "https://support.apple.com/en-us/102550"
MAC_ERRORS_FIX = ("Install your system updates and restart. If errors return, run Apple Diagnostics: shut down, hold the power "
                  "button until Options appears, let go, then hold Command-D until the Mac restarts.")
MAC_MEMORY_NOTE = "A Mac doesn't tell Linux about memory errors, so those can't be listed."
ONE_OFF_FIX = ("One report on its own is often a one-off: there is nothing to do now. If it returns after a restart, "
               "reseat the part and check its power cables.")
REPEAT_FIX = ("Reseat the part and check its power cables. If errors return, load the BIOS defaults; "
              "after that, suspect the part.")
MANY = 100        # corrected link errors: past this they point at one slot, not at chance

# (kind, title): the rows of a PC and of a Mac, in the page's order
PC = (("cpu_memory", "Processor or memory"), ("pcie", "PCIe links"),
      ("pcie_corrected", "PCIe links, corrected on the way"), ("drive", "Drives"), ("graphics", "Graphics card"))
MAC = (("chip", "Apple chip"), ("drive", "Drive"), ("graphics", "Graphics"), ("display", "Display controller"),
       ("controller", "Built-in controllers"))
OWN_WORDS = ("cpu_memory", "pcie", "pcie_corrected")     # kinds whose lines name only hardware, never an app or a file


def _when(at):
    try:
        return datetime.datetime.strptime(at, "%Y-%m-%dT%H:%M:%S").strftime("%-d %b %H:%M")
    except (TypeError, ValueError):
        return None


def _measured(events):
    if not events:
        return "none logged"
    when = _when(events[-1].get("at"))
    count = f"{len(events)} event{'' if len(events) == 1 else 's'}"
    return count + (f", {'last ' if len(events) > 1 else ''}{when}" if when else "")


def _said(kind, events):
    """The kernel's own lines for the latest report, where they hold nothing private."""
    if kind not in OWN_WORDS or not events:
        return None
    return "The kernel's report: " + " / ".join(line[:200] for line in events[-1]["lines"][:8])


def _notes(*notes):
    return " ".join(n for n in notes if n) or None


def checks(hw, profiles, confirmed):
    e = hw.errors
    if e is None:
        return [result("errors.log", "Hardware errors logged", Status.INFO, measured=NOT_READ,
                       why="The system log could not be read, so logged errors can't be listed.")]
    mac = hw.cpu.vendor == "Apple"
    of = {}
    for event in e.events:
        of.setdefault(event["kind"], []).append(event)
    out = []
    for kind, title in (MAC if mac else PC):
        events, cid = of.get(kind, []), f"errors.{kind}"
        count = _measured(events).split(",")[0]
        extra = MAC_MEMORY_NOTE if kind == "chip" else None
        if not events:
            out.append(result(cid, title, Status.PASS, measured="none logged", expected="none", note=extra,
                              why="Nothing in the system log since the computer started points at this part."))
        elif kind == "pcie_corrected":
            out.append(result(cid, title, Status.INFO, measured=_measured(events), expected="none", brief=count,
                              why="The link noticed a damaged message and sent it again. Nothing was lost.",
                              note=_notes("PCIe corrects these on the way; a few are normal.",
                                          "This many usually points at one slot, riser or cable: reseat the card on "
                                          "that link." if len(events) >= MANY else None, _said(kind, events))))
        elif mac:
            out.append(result(cid, title, Status.WARN, measured=_measured(events), expected="none", brief=count,
                              why="Since it started, the Mac has logged a failure of this part. A fault in Linux's "
                                  "driver can cause one too.",
                              fix=("Back up your files first. " if kind == "drive" else "") + MAC_ERRORS_FIX,
                              note=extra, source=APPLE_DIAGNOSTICS))
        else:
            out.append(result(cid, title, Status.WARN, measured=_measured(events), expected="none", brief=count,
                              why="Since it started, the computer has logged errors that point at this part or its seating.",
                              fix=ONE_OFF_FIX if len(events) == 1 else REPEAT_FIX, note=_said(kind, events)))
    if of.get("graphics_app"):
        events = of["graphics_app"]
        out.append(result("errors.graphics_app", "Graphics faults from apps", Status.INFO, measured=_measured(events),
                          why="Faults like these are usually an app's mistake, not the card's."))
    if of.get("crashed_before"):
        out.append(result("errors.crashed_before", "Failed start or crash before this start", Status.INFO,
                          measured=_measured(of["crashed_before"]),
                          why="The Mac's power chip recorded a failed start or a crash before this start."))
    if all(r.status == Status.PASS for r in out):
        out[0].brief = "None logged"
    return out
