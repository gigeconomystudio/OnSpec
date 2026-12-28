# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Helpers shared by the check modules."""
import re

from onspec.model import CheckResult, Status

COMMUNITY = "Reported by the community (unconfirmed): "
MIDI_READING = "it answers MIDI's identity request with its firmware version"
PLAIN = {("installed_version_from", "samsung-ddc"): "it gives its firmware version over its cable",
         ("installed_version_from", "usb-release"): "its USB release number is its firmware version",
         ("installed_version_from", "midi-identity"): MIDI_READING,
         ("installed_version_from", "midi-identity-reversed"): MIDI_READING}


def board_fix(hw, profiles, setting_id, generic):
    """The board profile's instruction for a BIOS setting, else generic advice."""
    board = profiles.for_board(hw.board)
    if board is not None and board.fixes.get(setting_id):
        return board.fixes[setting_id]
    return generic


def profile_fact(profiles, profile, key, hw=None):
    """(usable fact or None, community note or None) for one profile fact."""
    bios = hw.board.bios_version if hw is not None else None
    f = profiles.fact(profile, key, bios)
    if f is None:
        return None, None
    if f.usable:
        return f, None
    claim = PLAIN.get((key, f.value)) or f"{key.replace('_', ' ')} {f.value}"
    return None, f"{COMMUNITY}{profile.name}: {claim} ({f.confirmations} of 3 confirmations)."


def _version_key(text):
    return [int(p) if p.isdigit() else p.lower() for p in re.findall(r"\d+|[A-Za-z]+", text or "")]


def older(a, b):
    """True when version a is older than b, False when not, None when the two don't compare."""
    try:
        return _version_key(a) < _version_key(b)
    except TypeError:
        return None


# What a row says it measured when it couldn't: always why, never "unknown" (docs/panels.md).
UNREADABLE = "not read yet"     # OnSpec hasn't worked out how; Linux may well be able to
NOT_READ, NOT_INSTALLED = "couldn't be read", "not installed"
NOT_LOADED, NEEDS_ZENSMU = "not loaded", "needs ZenSMU"
IN_ITS_MENU = "in the monitor's own menu"
USB_RELEASE_TEXT = "USB release "        # a release number that may or may not be the firmware's
_NO_VERSION = ("", "unknown", "not readable on Linux", UNREADABLE, NOT_READ, NOT_INSTALLED, NOT_LOADED, NEEDS_ZENSMU, IN_ITS_MENU)


def is_version(text):
    """Whether a row's measured text is a version Linux read, not the reason there is none."""
    return isinstance(text, str) and text.strip() not in _NO_VERSION and not text.startswith(USB_RELEASE_TEXT)


def join_notes(*notes):
    notes = [n for n in notes if n]
    return " ".join(notes) if notes else None


def result(check_id, title, status, **kw):
    return CheckResult(id=check_id, category=check_id.split(".")[0], title=title,
                       status=status, **kw)


def smu_unread(check_id, title, hw, why):
    """The row for a reading ZenSMU didn't give, by the tool's own answer (detect/smu.py). Set up is
    offered only where it would change something: the tool or its driver missing."""
    smu = hw.smu
    state = getattr(smu, "fclk" if check_id == "memory.fclk" else "limits", None) or "absent"
    said = f" It says: {smu.said.rstrip('.')}." if smu and smu.said else ""
    if state == "unsupported":
        return result(check_id, title, Status.CANT_VERIFY, measured=UNREADABLE,
                      why="ZenSMU is installed, but it doesn't read this processor yet." + said,
                      note="There is nothing to set up. A newer ZenSMU may read it.")
    if state == "failed":
        return result(check_id, title, Status.CANT_VERIFY, measured=NOT_READ,
                      why="ZenSMU is installed, but it gave no reading." + said,
                      note="Run \"zensmu doctor\" in a terminal to see what is wrong.")
    if state == "no_driver":
        return result(check_id, title, Status.CANT_VERIFY, measured=NOT_LOADED, action="setup",
                      why="ZenSMU is installed, but its driver (ryzen_smu) isn't loaded." + said,
                      note="Use the Set up button at the top to install the driver. If you just did, restart.")
    return result(check_id, title, Status.CANT_VERIFY, measured=NEEDS_ZENSMU, why=why,
                  note="Needs ZenSMU: use the Set up button at the top.", action="setup")


def gauge(value, spec, limit=False):
    """Numbers for a bar: how far value is towards spec, or under it (limit)."""
    if value is None or not spec:
        return None
    return {"value": value, "spec": spec, "limit": limit}


def on_off(value):
    return {True: "on", False: "off"}.get(value, NOT_READ)


__all__ = ["COMMUNITY", "Status", "board_fix", "gauge", "join_notes", "older", "on_off", "profile_fact", "result"]
