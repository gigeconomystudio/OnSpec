# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The system as a whole: logged errors, drivers and platform features. BIOS
and firmware are the firmware module's. Secure Boot, virtualization, IOMMU and
TPM are choices (owner decision): those are information only."""

from onspec.checks.base import Status, board_fix, on_off, result


def _optional_fix(hw, profiles, setting_id):
    board = profiles.for_board(hw.board)
    return board.fixes.get(setting_id) if board else None


def _drivers(hw):
    cid, title = "platform.drivers", "Devices without a driver"
    if hw.undriven is None:
        return result(cid, title, Status.NA, why="The device list could not be read.")
    said = {s.bus_id for s in hw.sound}                     # a sound device is on the Sound page
    undriven = [d for d in hw.undriven if d.bus_id not in said]
    if not undriven:
        return result(cid, title, Status.PASS, measured="none", expected="none", quiet=True,
                      why="Storage, network, graphics, sound and USB devices all have one.")
    names = ", ".join(f"{d.name} ({d.kind}, {d.vendor_id}:{d.device_id})" if getattr(d, "name", None)
                      else f"{d.kind} ({d.vendor_id}:{d.device_id})" for d in undriven)
    kinds = ", ".join(dict.fromkeys(d.kind for d in undriven))
    return result(cid, title, Status.WARN, measured=names, expected="none", brief="Driver missing",
                  why=f"Linux has loaded no driver for this part ({kinds}), so anything connected through it "
                      "can't be used. The part itself may be fine.",
                  fix="If you don't use it (a board's built-in sound when your speakers are on USB, say), "
                      "there is nothing to do. If you do: update the system and restart, and if it stays, "
                      "search the web for the name and number shown here.")


def _let_in(hw):
    """Linux keeps a Thunderbolt device's PCIe shut until it is let in: until then the graphics card,
    network adapter or drive inside it doesn't appear."""
    cid, title = "platform.thunderbolt", "Thunderbolt devices let in"
    waiting = [tb.label for tb in hw.thunderbolt if tb.authorized is False]
    if not waiting:
        return result(cid, title, Status.PASS, measured="yes", expected="yes",
                      why="Linux has connected the devices inside each Thunderbolt device: "
                          f"{', '.join(tb.label for tb in hw.thunderbolt)}.")
    return result(cid, title, Status.WARN, measured=f"{', '.join(waiting)} not let in", expected="yes",
                  brief="Not let in",
                  why="Linux keeps a Thunderbolt device's PCIe connection shut until you let it in, so a "
                      "graphics card, network adapter or drive inside it doesn't appear.",
                  fix="If you trust the device: boltctl list shows its uuid; boltctl enroll <uuid> lets it in "
                      "and remembers it, so it is let in whenever it's plugged in.")


def checks(hw, profiles, confirmed):
    p = hw.platform
    out = []
    if p.uefi is None:
        out.append(result("platform.uefi", "Booted in UEFI mode", Status.CANT_VERIFY,
                          why="Firmware information could not be read."))
    elif p.uefi:
        out.append(result("platform.uefi", "Booted in UEFI mode", Status.PASS, measured="UEFI", expected="UEFI", brief="UEFI mode",
                          why="Modern features such as Resizable BAR need UEFI."))
    else:
        out.append(result("platform.uefi", "Booted in UEFI mode", Status.WARN, measured="legacy",
                          expected="UEFI", why="Legacy boot (CSM) blocks Resizable BAR and other features.",
                          fix=board_fix(hw, profiles, "csm", "Turn off CSM and boot in UEFI mode.")))
    out.append(result("platform.secure_boot", "Secure Boot", Status.INFO, measured=on_off(p.secure_boot),
                      why="A personal choice; shown for reference."))
    out.append(result("platform.virtualization", "CPU virtualization (for VMs)", Status.INFO,
                      measured=on_off(p.kvm), why="Needed only if you run virtual machines.",
                      fix=None if p.kvm else _optional_fix(hw, profiles, "svm")))
    out.append(result("platform.iommu", "IOMMU", Status.INFO, measured=on_off(p.iommu),
                      why="Needed only for device passthrough to virtual machines.",
                      fix=None if p.iommu else _optional_fix(hw, profiles, "iommu")))
    out.append(result("platform.tpm", "TPM", Status.INFO,
                      measured=f"TPM {p.tpm_version}.0" if p.tpm_version else "none",
                      why="Used for disk encryption and some software; shown for reference."))
    return [_drivers(hw)] + ([_let_in(hw)] if hw.thunderbolt else []) + out
