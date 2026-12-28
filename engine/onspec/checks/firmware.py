# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Firmware: one row per part, with its installed version, whether it is the
newest, and what that was judged against: the part's profile, fwupd's catalog,
or the package database. Updating is the user's choice, so an update is
information; only firmware known to damage a part is a failure."""
import dataclasses
import datetime
import os
import re

from onspec.checks.base import (IN_ITS_MENU, NOT_INSTALLED, NOT_LOADED, NOT_READ, UNREADABLE, USB_RELEASE_TEXT,
                                Status, join_notes, older, profile_fact, result)
from onspec.checks.display import display_name, is_built_in
from onspec.checks.gpu import is_discrete
from onspec.detect.cpu import ARM_MAKERS
from onspec.load_firmware import PACKAGE as REALTEK_PACKAGE
from onspec.profiles import MIDI_IDENTITY, SAMSUNG_DDC, USB_RELEASE, USB_RELEASE_HEX

today = datetime.date.today
RECHECK_DAYS = 90
CATALOG_STALE_DAYS = 14         # fwupd refreshes daily when asked; two weeks old means nobody has
CATALOG_FIX = "Update All (Update → Firmware in Omarchy's menu) downloads fwupd's newest catalog and checks again."
UPDATE, RECHECK, CURRENT, NOT_CHECKED = "Update available", "Recheck", "Up to date", "Not checked"
BY_HAND, NONE_PUBLISHED, NOT_OFFERED = "Check by hand", "No updates published", "Not offered"
SECURE_BOOT_PLUGINS = ("uefi_kek", "uefi_db", "uefi_pk")
MICROSOFT_NEWEST = "2023"          # the certificates replacing those that expire in 2026
ORDER = {UPDATE: 0, RECHECK: 1, NOT_CHECKED: 3}       # the rest (2) between: updates first, unknowns last
CATALOG_COVERED = ("nvme",)     # the drive rows cover these
SECURE_BOOT_TITLED = SECURE_BOOT_PLUGINS + ("uefi_dbx",)
LINUX_FIRMWARE = re.compile(r"^linux-firmware(?!-whence$)(-[a-z0-9]+)?$")     # whence: only the licences
NVIDIA_UTILS = re.compile(r"^nvidia(-[0-9a-z]+)?-utils$")
MAKER_FIX = "Check the maker's app or support page."
LINUX_FIRMWARE_DRIVERS = ("r8152",)     # their firmware is a file from linux-firmware, loaded at start
LOAD_FIX = "Press Update All, or run: onspec load-firmware"
PACKAGE_DB_FIX = "OnSpec couldn't read the package database (pacman), so it can't compare."
FWUPD_FIX = "The Set up button at the top installs fwupd, which checks for BIOS updates (or: omarchy-pkg-add fwupd)."
APPLE_FIX = ("Apple's firmware is updated from macOS: start macOS and install its updates. The boot "
             "loader shown here comes with system updates.")
APPLE_BOOT = re.compile(r"^(aura|uboot-aurora|uboot-asahi|m1n1|m1n1-aurora)$")
APPLE_BOOT_NOTE = ("This is the boot loader Linux starts with. Its project also publishes test releases: leave those "
                   "until your system updates offer them. Apple's own firmware is separate, and is updated from macOS.")
NO_LINUX_UPDATE = "No update for Linux"
APPLE_SOURCE = "https://support.apple.com/guide/mac-help/how-do-i-get-firmware-updates-mchlp2609/mac"
APPLE_DRIVE_FIX = "Start macOS and install its updates. Back up first: Linux and macOS share this drive."
APPLE_MACOS_FIX = "Start macOS and install its updates: Apple's firmware comes with them."
APPLE_WIFI_FIX = ("This Mac's Wi-Fi firmware is Apple's own, copied from macOS when Linux was installed; "
                  "system updates don't change it, and updating macOS doesn't change the copy Linux uses.")
BIOS_FIX = ("Get it from the board maker's support page. An update resets your BIOS settings, "
            "so write them down first, and run OnSpec afterwards.")


def _expected(fact):
    return f"{fact.label} ({fact.value})" if fact.label else str(fact.value)


def _verdict(cid, title, installed, *, fact=None, note=None, offered=None, current=False, expected=None,
             fix=MAKER_FIX, update_fix=None, source=None, current_why="Nothing newer is waiting.", action=None,
             installs=None, catalog=None, unread=UNREADABLE):
    measured = installed or unread          # unread: why there is no version, or the next best thing
    kw = dict(measured=measured, source=source, action=action)
    if offered and str(offered) == installed:
        offered = None              # fwupd offering the version already installed is no update
    if fact is not None and fact.checked:
        note = join_notes(note, f"OnSpec last compared this with the maker's newest version on {fact.checked}.")
    not_checked = dict(brief=NOT_CHECKED, why="OnSpec can't tell whether this is the newest version.", fix=fix,
                       note=note)
    if offered:
        kw["action"] = action or installs        # installs: how Omarchy installs an offered update
        return result(cid, title, Status.INFO, expected=str(offered), brief=UPDATE,
                      why="A newer version is available.", fix=update_fix, note=note, **kw)
    if fact is not None:
        kw.update(expected=_expected(fact), source=fact.source)
        value = str(fact.value)
        if not installed:
            return result(cid, title, Status.INFO, brief=BY_HAND, fix=fix, note=note,
                          why="OnSpec hasn't worked out how to read the installed version yet; compare it with the newest shown.", **kw)
        if installed == value or older(value, installed) is True:
            if fact.checked and (today() - fact.checked).days > RECHECK_DAYS:
                return result(cid, title, Status.INFO, brief=RECHECK, why="This matches OnSpec's newest version.",
                              note=join_notes(f"OnSpec's record of the newest version is from {fact.checked}; "
                                              "it may be out of date.", note), **kw)
            return result(cid, title, Status.PASS, brief=CURRENT, why="This is the newest version OnSpec knows of.",
                          note=note, **kw)
        compare = None if older(installed, value) is True else "These versions don't compare; check which is newer."
        return result(cid, title, Status.INFO, brief=UPDATE, why="A newer version is available.",
                      fix=update_fix, note=join_notes(compare, note), **kw)
    if current:
        age = _catalog_age(catalog)
        if age is not None and age > CATALOG_STALE_DAYS:
            kw["action"] = action or installs
            return result(cid, title, Status.INFO, brief=RECHECK, expected=expected, why=current_why,
                          fix=CATALOG_FIX, note=join_notes(f"fwupd's catalog on this computer is from {catalog} "
                                                           f"({age} days old), so a newer version may be out.", note),
                          **kw)
        return result(cid, title, Status.PASS, brief=CURRENT, expected=expected, why=current_why, note=note, **kw)
    return result(cid, title, Status.INFO, **kw, **not_checked)


def _how_it_updates(cid, title, profile, profiles, hw, fix):
    """A result from a profile that says how the part updates rather than its newest version; or a
    community note when that is only reported so far; or None."""
    if profile is None:
        return None
    how, note = profile_fact(profiles, profile, "firmware_updates", hw)
    if how is None:
        return note           # an unconfirmed report: shown as a note on the usual row
    if how.value == "bios":
        return _with_the_bios(cid, title, profiles, hw, how, note)
    if how.value == "none":
        return result(cid, title, Status.PASS, brief=NONE_PUBLISHED, source=how.source, note=note,
                      measured=UNREADABLE, why="Its maker publishes no firmware updates for it.")
    if how.value == "maker-tool":
        newest, newest_note = profile_fact(profiles, profile, "latest_firmware", hw)
        if newest is not None:
            return result(cid, title, Status.INFO, brief=BY_HAND, source=how.source, fix=fix,
                          note=join_notes(note, newest_note), measured=UNREADABLE, expected=_expected(newest),
                          why="OnSpec hasn't worked out how to read the installed version yet; its maker's updater shows it. "
                              "The newest is from its maker's site.")
        return result(cid, title, Status.INFO, brief=BY_HAND, source=how.source, note=join_notes(note, newest_note),
                      fix=fix, measured=UNREADABLE,
                      why="Its maker shows the installed and newest versions only in its own updater.")
    return None


def _with_the_bios(cid, title, profiles, hw, how, note):
    """Firmware the board maker ships inside BIOS updates is as new as the BIOS is."""
    bios = hw.board.bios_version
    newest, _ = profile_fact(profiles, profiles.for_board(hw.board), "latest_bios", hw)
    kw = dict(measured=f"with BIOS {bios}" if bios else UNREADABLE, source=how.source, note=note,
              expected=f"the newest BIOS ({newest.value})" if newest else None)
    if not bios or newest is None:
        return result(cid, title, Status.INFO, brief=NOT_CHECKED, fix="See the BIOS row.",
                      why="It's updated with the BIOS, and OnSpec doesn't know this board's newest BIOS.", **kw)
    if older(bios, str(newest.value)) is True:
        return result(cid, title, Status.INFO, brief=UPDATE, fix=BIOS_FIX,
                      why="It's updated with the BIOS, and a newer BIOS is out.", **kw)
    return result(cid, title, Status.PASS, brief=CURRENT,
                  why="It's updated with the BIOS, and this is the newest BIOS.", **kw)


def _package_state(packages, pattern):
    """(offered newest version or None, current, what was compared) for the installed packages matching pattern."""
    found = [p for p in packages or [] if pattern.match(p.name)]
    if not found:
        return None, False, None
    behind = [p for p in found if p.installed != p.newest and older(p.installed, p.newest) is not False]
    shown = min(found, key=lambda p: len(p.name))          # linux-firmware itself, before its parts
    return (behind[0].newest if behind else None), not behind, f"{shown.name} {shown.newest}"


def _catalog_age(catalog):
    """Days since fwupd downloaded its catalog, or None when unknown."""
    try:
        return (today() - datetime.date.fromisoformat(catalog)).days
    except (TypeError, ValueError):
        return None


def _system_firmware(devices):
    """The BIOS among fwupd's UEFI capsules: laptops list the Embedded Controller, battery and more beside it."""
    capsules = [d for d in devices or [] if d.plugin == "uefi_capsule"]
    return next((d for d in capsules if d.name == "System Firmware"), capsules[0] if capsules else None)


def _fwupd_current(d):
    """fwupd's catalog knows the device, and its list of updates was read."""
    return bool(d and d.supported and d.updates_known)


def _apple_silicon(hw):
    return hw.cpu.vendor == "Apple"


def _apple_boot(cid, title, version, packages):
    """The boot loader Linux starts a Mac with: packages, put in place by system updates and run from the
    next start. None where it isn't a package here."""
    offered, current, compared = _package_state(packages, APPLE_BOOT)
    if compared is None:
        return None
    loader = next((p for p in packages if p.name == "aura"), None)
    release = re.match(r"\d+(\.\d+)*([a-z]+\d+(\.\d+)*)?", loader.installed) if loader else None
    if current and release and re.match(r"aura ", version) \
            and not re.match(rf"aura {re.escape(release[0])}(?![.\d])", version):
        return result(cid, title, Status.INFO, measured=version, expected=f"{compared}, after a restart",
                      brief="Restart to finish", why="The newer boot loader is installed and starts with the computer.",
                      fix="Restart the computer.", note=APPLE_BOOT_NOTE)
    return _verdict(cid, title, version, offered=offered, current=current, expected=compared, note=APPLE_BOOT_NOTE,
                    current_why="This is the newest boot loader your system updates offer.",
                    update_fix="Update the system with the charger plugged in, and restart.", installs="update-system")


def _bios(hw, profiles):
    board = profiles.for_board(hw.board)
    named = (board.name if board else None) or hw.board.shown
    apple = (hw.board.vendor or "").startswith("Apple")
    cid, title = "firmware.bios", f"{named} {'firmware' if apple else 'BIOS'}" if named else "BIOS"
    version = hw.board.bios_version
    if not version:
        return result(cid, title, Status.NA, why="The BIOS version could not be read.")
    boot = _apple_boot(cid, title, version, hw.firmware.packages) if apple else None
    if boot is not None:
        return boot
    fact, note = profile_fact(profiles, board, "latest_bios", hw)
    capsule = _system_firmware(hw.firmware.fwupd)
    no_fwupd = hw.firmware.fwupd is None and fact is None and not apple
    return _verdict(cid, title, version, fact=fact, note=note, update_fix=BIOS_FIX,
                    offered=capsule.update if capsule else None, current=_fwupd_current(capsule),
                    expected=version, current_why="fwupd's catalog has nothing newer.",
                    fix=APPLE_FIX if apple else FWUPD_FIX if no_fwupd else "Compare with the board maker's support page.",
                    action="setup" if no_fwupd else None, installs="update-firmware",
                    catalog=hw.firmware.fwupd_catalog)


def _cpu(hw):
    cid = "firmware.cpu"
    title = f"{hw.cpu.name or 'Processor'} microcode"
    if hw.cpu.vendor in ARM_MAKERS.values():
        return result(cid, title, Status.NA, why="This processor takes no microcode updates.")
    name = {"AuthenticAMD": "amd-ucode", "GenuineIntel": "intel-ucode"}.get(hw.cpu.vendor)
    packages = hw.firmware.packages
    package = next((p for p in packages or [] if p.name == name), None)
    if hw.cpu.vendor == "GenuineIntel" and hw.platform.old_microcode:
        return result(cid, title, Status.WARN, measured=package.installed if package else "out of date",
                      expected="up to date", brief="Old microcode",
                      why="Microcode updates fix CPU faults, including unstable voltage.",
                      fix="Update the system (it installs intel-ucode), restart, and update the BIOS.")
    if package is None:
        fix = PACKAGE_DB_FIX if packages is None else (f"Install {name}: omarchy-pkg-add {name}" if name else MAKER_FIX)
        return _verdict(cid, title, None, fix=fix, unread=NOT_READ if packages is None or not name else NOT_INSTALLED)
    offered, current, _ = _package_state([package], re.compile(re.escape(package.name)))
    return _verdict(cid, title, package.installed, offered=offered, current=current, expected=package.newest,
                    update_fix="Update the system and restart.", installs="update-system")


def _linux_firmware(cid, title, installed, packages):
    offered, current, compared = _package_state(packages, LINUX_FIRMWARE)
    fix = PACKAGE_DB_FIX if packages is None else "Update the system; it ships with linux-firmware."
    if not installed:           # the driver doesn't say which it loaded: name the package it loads from
        loads = min((p for p in packages or [] if LINUX_FIRMWARE.match(p.name)), key=lambda p: len(p.name), default=None)
        installed = f"{loads.name} {loads.installed}" if loads else None
    return _verdict(cid, title, installed, offered=offered, current=current, expected=compared,
                    update_fix="Update the system and restart.", fix=fix, installs="update-system",
                    unread=NOT_READ if packages is None else UNREADABLE)


WITH_MACOS = "Comes with macOS"
APPLE_PARTS = (("system", "Apple system firmware"), ("boot", "Apple boot firmware"), ("gpu", "Graphics firmware"),
               ("display", "Display controller firmware"), ("camera", "Camera firmware"))


def _apple(hw):
    """A Mac's own firmware. Apple ships it with macOS and lists no versions to compare with."""
    out = [result(f"firmware.apple:{part}", title, Status.INFO, measured=hw.firmware.apple[part], brief=WITH_MACOS,
                  why="Apple updates this from macOS, and publishes no list to compare it with.", fix=APPLE_MACOS_FIX)
           for part, title in APPLE_PARTS if part in hw.firmware.apple]
    if "m1n1" in hw.firmware.apple:
        out.append(result("firmware.apple:m1n1", "m1n1 boot loader (first stage)", Status.INFO,
                          measured=hw.firmware.apple["m1n1"], brief="Set at install",
                          why="It starts Linux on a Mac. It was put in place when Linux was installed, and system "
                              "updates change only the second stage, on the firmware row above."))
    return out


BROADCOM_ID = re.compile(r"\d\d-[0-9a-f]{8}")


def _wifi_version(nic, logged):
    """The version the driver reports now (ethtool). The kernel log's is used when it is the same
    firmware, as it can say more, or when the driver reports none. Broadcom's driver reports only an ID,
    so a logged version that came without one is still the better answer."""
    if not nic.firmware or (logged and nic.firmware.split()[0] in logged):
        return logged
    if logged and "(" not in logged and BROADCOM_ID.fullmatch(nic.firmware):
        return logged
    return nic.firmware


def _apple_radio(cid, title, installed):
    """An Apple Silicon Mac's Wi-Fi or Bluetooth: its driver loads the copy made when Linux was installed."""
    return result(cid, title, Status.INFO, measured=installed or UNREADABLE, expected="no update for Linux",
                  brief=NO_LINUX_UPDATE, why="Linux uses the copy of Apple's firmware made when it was installed. "
                  "OnSpec knows of no supported way to update that copy, so there is nothing to do.",
                  note="Updating macOS or the system doesn't change it.")


def _wireless(hw, profiles):
    fw, out = hw.firmware, []
    wifi = next((n for n in hw.nics if n.kind == "wifi"), None)
    if wifi is not None:
        profile = profiles.for_nic(wifi)
        title = profile.name if profile else "Wi-Fi adapter"
        installed = _wifi_version(wifi, fw.wifi)
        if _apple_silicon(hw):
            out.append(_apple_radio("firmware.wifi", title, installed))
        elif (hw.board.vendor or "").startswith("Apple"):
            out.append(_verdict("firmware.wifi", title, installed, fix=APPLE_WIFI_FIX))
        else:
            out.append(_linux_firmware("firmware.wifi", title, installed, fw.packages))
    radio = next((p for p in hw.parts if p.kind == "bluetooth"), None)
    if _apple_silicon(hw) and radio is not None and not fw.bluetooth:
        out.append(_apple_radio("firmware.bluetooth", radio.name or "Bluetooth", radio.firmware))
    if fw.bluetooth:
        adapter = profiles.for_usb(fw.bluetooth_usb_id)
        title = (adapter.name if adapter else None) or fw.bluetooth_adapter or "Bluetooth"
        out.append(_linux_firmware("firmware.bluetooth", title, fw.bluetooth, fw.packages))
    return out


def _gpus(hw, profiles):
    out = []
    for gpu in hw.gpus:
        if gpu.soc:
            continue          # part of the processor: its firmware is the computer's own
        chip = profiles.for_gpu(gpu)
        name = gpu.name or (chip.name if chip else None) or gpu.chip_name or "Graphics"
        if gpu.vendor_id == "10de":
            offered, current, compared = _package_state(hw.firmware.packages, NVIDIA_UTILS)
            fix = PACKAGE_DB_FIX if hw.firmware.packages is None else "Update the system; it ships with the NVIDIA driver."
            out.append(_verdict(f"firmware.gpu_boot:{gpu.bus_id}", f"{name} (loaded at boot)",
                                gpu.driver_version, offered=offered, current=current, expected=compared,
                                update_fix="Update the system and restart.", fix=fix, installs="update-system"))
        else:
            out.append(_linux_firmware(f"firmware.gpu_boot:{gpu.bus_id}", f"{name} (loaded at boot)",
                                       None, hw.firmware.packages))
        card = profiles.for_gpu_card(gpu)
        if card is None and not gpu.vbios:
            continue          # integrated graphics, or a card whose own firmware can't be read
        fact, note = profile_fact(profiles, card, "latest_firmware", hw)
        if not is_discrete(gpu) and not gpu.vbios and fact is None and note is None:
            continue          # built into the CPU: its firmware comes with the system's
        fix = (card.fixes.get("firmware") if card else None) or "Compare with the card maker's support page."
        out.append(_verdict(f"firmware.vbios:{gpu.bus_id}", f"{card.name if card else name} (on the card)",
                            gpu.vbios, fact=fact, note=note, fix=fix, update_fix=fix))
    return out


def _drive_in_fwupd(d, devices):
    for dev in devices or []:
        if dev.plugin == "nvme" and (dev.version == d.firmware or (dev.name and d.model
                                                                     and dev.name.lower() in d.model.lower())):
            return dev
    return None


def _drives(hw, profiles):
    out = []
    for d in hw.drives:
        cid, title = f"firmware.storage:{d.name}", d.model or d.name
        profile = profiles.for_drive(d)
        bad, bad_note = profile_fact(profiles, profile, "bad_firmware", hw)
        fact, note = profile_fact(profiles, profile, "latest_firmware", hw)
        if bad is not None and d.firmware in (bad.value or []):
            out.append(result(cid, title, Status.FAIL, measured=d.firmware, source=bad.source,
                              why="This firmware version is known to damage the drive.",
                              fix="Update the drive's firmware now.", note=join_notes(bad_note, note)))
            continue
        known = _drive_in_fwupd(d, hw.firmware.fwupd)
        if _apple_silicon(hw) and (d.model or "").startswith("APPLE SSD") and fact is None and not known:
            out.append(result(cid, title, Status.INFO, measured=d.firmware or UNREADABLE, expected="with macOS updates",
                              brief=WITH_MACOS, source=APPLE_SOURCE, fix=APPLE_DRIVE_FIX, note=join_notes(bad_note, note),
                              why="Apple includes a Mac's firmware updates in macOS updates and publishes no "
                                  "version to compare."))
            continue
        out.append(_verdict(cid, title, d.firmware, fact=fact, note=join_notes(bad_note, note),
                            offered=known.update if known else None, current=_fwupd_current(known),
                            expected=d.firmware, current_why="fwupd's catalog has nothing newer.",
                            update_fix="omarchy update firmware", fix="Compare with the drive maker's support page.",
                            installs="update-firmware", catalog=hw.firmware.fwupd_catalog))
    return out


def _nics(hw, profiles):
    out = []
    for nic in hw.nics:
        if nic.kind != "wired":
            continue
        if nic.bus == "thunderbolt":
            continue    # networking over a Thunderbolt cable has no firmware of its own: the Thunderbolt
                        # controller and retimer it runs on have their own rows
        profile = profiles.for_nic(nic)
        fact, note = profile_fact(profiles, profile, "latest_firmware", hw)
        if not nic.firmware:
            note = join_notes("This adapter doesn't report a firmware version to Linux.", note)
        maker_fix = profile.fixes.get("firmware") if profile else None
        fix = maker_fix or "Compare with the adapter or board maker's support page."
        if nic.missing_firmware:
            out.append(result(f"firmware.nic:{nic.name}", profile.name if profile else "Wired adapter", Status.INFO,
                              measured=NOT_LOADED, expected=os.path.basename(nic.missing_firmware), brief=UPDATE,
                              why="Its driver looked for this firmware file when the adapter started and didn't "
                                  "find it, so the adapter runs on what it was made with.",
                              note=f"It comes in the {REALTEK_PACKAGE} package.", fix=LOAD_FIX,
                              action="load-firmware"))
            continue
        if fact is None and nic.firmware and nic.driver in LINUX_FIRMWARE_DRIVERS:
            out.append(_linux_firmware(f"firmware.nic:{nic.name}", profile.name if profile else "Wired adapter",
                                       nic.firmware, hw.firmware.packages))
            continue
        from_board = _from_the_board_maker(f"firmware.nic:{nic.name}", profile, profiles, hw, nic.firmware, fact, note, fix)
        if from_board is not None:
            out.append(from_board)
            continue
        out.append(_verdict(f"firmware.nic:{nic.name}", profile.name if profile else "Wired adapter",
                            nic.firmware, fact=fact, note=note, fix=fix, update_fix=maker_fix))
    return out


def _from_the_board_maker(cid, profile, profiles, hw, installed, newest, note, fix):
    """An adapter soldered to the board whose firmware only the board's maker may hand out: a newer
    version somewhere else is no update for this computer. None when the usual row says it better."""
    how, how_note = profile_fact(profiles, profile, "firmware_updates", hw)
    if not installed or how is None or how.value != "board-maker":
        return None
    if newest is not None and older(installed, str(newest.value)) is not True:
        return None
    offered, offered_note = profile_fact(profiles, profiles.for_board(hw.board), "network_firmware_updates", hw)
    none = offered is not None and offered.value == "none"
    return result(cid, profile.name, Status.INFO, brief=NOT_OFFERED if none else BY_HAND, measured=installed,
                  expected=_expected(newest) if newest else None, source=offered.source if none else how.source,
                  fix=fix, note=join_notes(note, how_note, offered_note),
                  why=("A newer version exists, but this" if newest else "This")
                      + " adapter's firmware has to come from the board's maker"
                      + (", which offers none for this board." if none else ": look on its support page."))


def _modems(hw, profiles):
    out = []
    for nic in hw.nics:
        if nic.kind != "wwan":
            continue
        profile = profiles.for_nic(nic)
        fact, note = profile_fact(profiles, profile, "latest_firmware", hw)
        if not nic.firmware:
            note = join_notes("ModemManager didn't report the modem's firmware.", note)
        fix = ((profile.fixes.get("firmware") if profile else None)
               or "Check the computer maker's support page for a WWAN (modem) firmware update.")
        out.append(_verdict(f"firmware.wwan:{nic.name}", profile.name if profile else "Mobile broadband modem",
                            nic.firmware, fact=fact, note=note, fix=fix, update_fix=fix))
    return out


def _displays(hw, profiles):
    out = []
    for d in hw.displays:
        profile = profiles.for_display(d)
        fact, note = profile_fact(profiles, profile, "latest_firmware", hw)
        if fact is None and note is None and is_built_in(d):
            continue    # a built-in screen has no menu or firmware of its own; the system firmware covers it
        reads, reads_note = profile_fact(profiles, profile, "installed_version_from", hw)
        installed = d.firmware if reads is not None and reads.value == SAMSUNG_DDC else None
        note = join_notes(note, reads_note)
        out.append(_verdict(f"firmware.display:{d.connector}", profile.name if profile else display_name(d), installed,
                            fact=fact, note=note, fix="Compare with the version in the monitor's own menu.",
                            unread=IN_ITS_MENU))
    return out


def _usb_name(dev):
    """The product name, with the maker in front unless it already says it ("USB Audio" is not enough)."""
    if not dev.product:
        return f"USB device {dev.usb_id}"
    if dev.maker and dev.maker.lower() not in dev.product.lower():
        return f"{dev.maker} {dev.product}"
    return dev.product


MIDI_READ_NOTE = ("OnSpec read this from the device over MIDI. The MIDI standard leaves the version's layout "
                  "to each maker, and this one doesn't document it, so if it looks wrong, check it in the "
                  "maker's app.")
SHORT_NOTE = ("Its USB connection gives only the first two numbers of the version. They match the newest; the last "
              "number isn't compared.")
MIDI_SILENT_NOTE = ("OnSpec asks it for its version over MIDI, and it didn't answer. Close any music app that's "
                    "using it, or install alsa-utils (omarchy-pkg-add alsa-utils), then check again.")


def decode_version(hex_bytes, reversed_):
    """MIDI identity version bytes "0F 01 00 01" as a version, last byte first when reversed_: "1.0.1.15"."""
    if not hex_bytes:
        return None
    numbers = [str(int(b, 16)) for b in hex_bytes.split()]
    return ".".join(reversed(numbers) if reversed_ else numbers)


def _usb(hw, profiles):
    fw = hw.firmware
    nic_ids = {f"{n.vendor_id}:{n.device_id}" for n in hw.nics if n.bus == "usb"}
    by_usb = {}
    for d in fw.fwupd or []:
        if d.usb_id and (d.usb_id not in by_usb or (d.supported and not by_usb[d.usb_id].supported)):
            by_usb[d.usb_id] = d
    out, seen, claimed = [], set(nic_ids), set()     # a USB network adapter has its own row
    for dev in fw.usb or []:
        if dev.usb_id in seen:
            continue
        seen.add(dev.usb_id)
        profile = profiles.for_usb(dev.usb_id)
        owned = [d for d in fw.fwupd or [] if profile is not None and profiles.for_fwupd(d) is profile]
        found = [d for d in (by_usb.get(dev.usb_id), *owned, _fwupd_by_name(dev, fw.fwupd)) if d is not None]
        known = next((d for d in found if d.supported), found[0] if found else None)
        claimed.update(id(d) for d in found)      # every reading of this part: one row
        installed, short = known.version if known else None, False      # short: only a version's first numbers
        reads, reads_note = profile_fact(profiles, profile, "installed_version_from", hw)
        if installed is None and reads is not None and reads.value == USB_RELEASE:
            installed = dev.release
        elif installed is None and reads is not None and reads.value == USB_RELEASE_HEX:
            installed, short = dev.release_hex, True
        elif installed is None and reads is not None and reads.value in MIDI_IDENTITY:
            installed = decode_version((fw.midi or {}).get(dev.usb_id), reads.value == "midi-identity-reversed")
            reads_note = join_notes(reads_note, MIDI_READ_NOTE if installed else MIDI_SILENT_NOTE)
        if known is None and dev.release and installed is None and reads is None:
            note_release = (f"Its USB release number is {dev.release}; makers often, but not always, "
                            "use it for the firmware version.")
        else:
            note_release = None
        name = (profile.name if profile else None) or (known.name if known else None) or _usb_name(dev)
        fact, note = profile_fact(profiles, profile, "latest_firmware", hw)
        note = join_notes(note, reads_note, note_release)
        fix = (profile.fixes.get("firmware") if profile else None) or MAKER_FIX
        described = None if (known and known.update) else _how_it_updates(
            f"firmware.usb:{dev.usb_id}", name, profile, profiles, hw, fix)
        if isinstance(described, str):
            note, described = join_notes(note, described), None
        if described is not None:
            out.append(_showing(described, installed))
            continue
        newest = fact
        if short and installed and fact is not None and str(fact.value).startswith(f"{installed}."):
            fact, note = dataclasses.replace(fact, value=installed), join_notes(SHORT_NOTE, note)
        out.append(_verdict(f"firmware.usb:{dev.usb_id}", name, installed,
                            fact=fact, note=note, offered=known.update if known else None,
                            current=_fwupd_current(known), fix=fix, update_fix=fix,
                            expected=known.version if known else None,
                            current_why="fwupd's catalog has nothing newer.", installs="update-firmware",
                            catalog=fw.fwupd_catalog,
                            unread=f"{USB_RELEASE_TEXT}{dev.release}" if dev.release and reads is None else UNREADABLE))
        if newest is not fact:
            out[-1] = dataclasses.replace(out[-1], expected=_expected(newest))
    return out, seen | claimed


def _fwupd_by_name(dev, devices):
    """A device fwupd lists under another id (a dock's Thunderbolt id), found by its maker and name."""
    if not dev.maker or not dev.product:
        return None
    return next((d for d in devices or [] if not d.usb_id and d.name == dev.product
                 and (d.vendor or "").lower() == dev.maker.lower()), None)


def _slug(text):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-") or "device"


def _reading(profile, profiles, devices):
    """Of a part's fwupd readings, the one fwupd's catalog knows (it can say what's newest), else the first."""
    mine = [d for d in devices if profiles.for_fwupd(d) is profile]
    return next((d for d in mine if d.supported), mine[0])


def _fwupd(hw, profiles, usb_rows):
    out, used, parts = [], set(), set()
    devices = hw.firmware.fwupd or []
    bios = _system_firmware(devices)
    for d in devices:
        if d.plugin in CATALOG_COVERED or (d.usb_id and d.usb_id in usb_rows) or d is bios or id(d) in usb_rows:
            continue
        profile = profiles.for_fwupd(d)
        if profile is not None:
            if id(profile) in parts:
                continue                  # another of its readings has its row
            parts.add(id(profile))
            out.append(_fwupd_part(hw, profiles, profile, _reading(profile, profiles, devices), used))
            continue
        if not (d.updatable or d.supported):
            continue
        if d.plugin == "uefi_capsule" and not d.supported:
            continue      # a capsule fwupd's catalog doesn't know: an unnamed number nobody can compare
        name = d.name or f"{d.vendor or 'Unknown'} device"
        if d.plugin == "uefi_capsule" and name == "UEFI Device Firmware":
            name = f"{d.vendor} UEFI device firmware" if d.vendor else "UEFI device firmware"
        slug, n = _slug(name), 2
        while slug in used:
            slug, n = f"{_slug(name)}-{n}", n + 1
        used.add(slug)
        title = f"Secure Boot: {name}" if d.plugin in SECURE_BOOT_TITLED else name
        if d.plugin in SECURE_BOOT_PLUGINS and d.vendor and not d.update:
            out.append(_certificate(f"firmware.fwupd:{slug}", title, d))
            continue
        out.append(_verdict(f"firmware.fwupd:{slug}", title, d.version, offered=d.update, current=_fwupd_current(d),
                            expected=d.version, update_fix="omarchy update firmware",
                            current_why="fwupd's catalog has nothing newer.", installs="update-firmware",
                            catalog=hw.firmware.fwupd_catalog))
    return out


def _showing(r, installed):
    """A row that says how a part updates still shows the version Linux read, when it read one."""
    return dataclasses.replace(r, measured=installed) if installed and r.measured in ("unknown", UNREADABLE) else r


def _fwupd_part(hw, profiles, profile, d, used):
    """A part only fwupd sees (a laptop's USB4 retimer), named and judged by its profile."""
    slug, n = _slug(profile.name), 2
    while slug in used:
        slug, n = f"{_slug(profile.name)}-{n}", n + 1
    used.add(slug)
    cid, title = f"firmware.fwupd:{slug}", profile.name
    fix = profile.fixes.get("firmware") or MAKER_FIX
    described = None if d.update else _how_it_updates(cid, title, profile, profiles, hw, fix)
    note = None
    if isinstance(described, str):
        note, described = described, None
    if described is not None:
        return _showing(described, d.version)
    fact, fact_note = profile_fact(profiles, profile, "latest_firmware", hw)
    return _verdict(cid, title, d.version, fact=fact, note=join_notes(fact_note, note), offered=d.update,
                    current=_fwupd_current(d), expected=d.version, fix=fix, update_fix="omarchy update firmware",
                    current_why="fwupd's catalog has nothing newer.", installs="update-firmware",
                    catalog=hw.firmware.fwupd_catalog)


def _acpi(hw, profiles):
    """Parts only the ACPI tables name (no driver claims them, no bus lists them), one row each for those
    with a profile: the tables name hundreds of parts, nearly all of them the board's own."""
    out, seen = [], set()
    for hid in hw.firmware.acpi or []:
        profile = profiles.for_acpi(hid)
        if profile is None or id(profile) in seen:
            continue
        seen.add(id(profile))
        cid, fix = f"firmware.acpi:{hid.lower()}", profile.fixes.get("firmware") or MAKER_FIX
        described = _how_it_updates(cid, profile.name, profile, profiles, hw, fix)
        note = None
        if isinstance(described, str):
            note, described = described, None
        if described is not None:
            out.append(described)
            continue
        fact, fact_note = profile_fact(profiles, profile, "latest_firmware", hw)
        out.append(_verdict(cid, profile.name, None, fact=fact, note=join_notes(fact_note, note), fix=fix,
                            update_fix=fix))
    return out


def _certificate(cid, title, d):
    """Microsoft's Secure Boot certificates are current from 2023; a board maker's own keys have no newer one."""
    if (d.vendor or "").lower() != "microsoft":
        return result(cid, title, Status.PASS, brief=CURRENT, measured=d.version, expected=d.version,
                      why="This is the board maker's own key, and it has published no newer one.")
    behind = older(d.version or "", MICROSOFT_NEWEST) is True
    return result(cid, title, Status.INFO if behind else Status.PASS, brief=UPDATE if behind else CURRENT,
                  measured=d.version, expected=MICROSOFT_NEWEST,
                  why=("Microsoft's 2011 certificates expire in 2026; 2023 replaces them." if behind
                       else "This is Microsoft's 2023 certificate, which replaces those expiring in 2026."),
                  fix="omarchy update firmware" if behind else None, action="update-firmware" if behind else None)


def usb_versions(hw, profiles):
    """{usb id: what its row here says is installed} for the Devices page, so the two can't disagree:
    "firmware 1.18", "release 0.04" when that is all there is, or "" when there is no number to show."""
    out = {}
    for r in _usb(hw, profiles)[0]:
        text = str(r.measured or "")
        if text.startswith(USB_RELEASE_TEXT):
            text = f"release {text[len(USB_RELEASE_TEXT):]}"
        else:
            text = f"firmware {text}" if re.match(r"v?[0-9]", text) else ""
        out[r.id.split(":", 1)[1]] = text
    return out


def checks(hw, profiles, confirmed):
    usb_rows, usb_ids = _usb(hw, profiles)
    found = ([_bios(hw, profiles)] + _apple(hw) + [_cpu(hw)] + _wireless(hw, profiles) + _gpus(hw, profiles)
             + _drives(hw, profiles) + _nics(hw, profiles) + _modems(hw, profiles) + _displays(hw, profiles)
             + usb_rows + _acpi(hw, profiles)
             + _fwupd(hw, profiles, usb_ids))
    found = [_with_link(r) for r in found]
    return sorted(found, key=lambda r: ORDER.get(r.brief, 2))     # stable: the order above within each group


URL_IN_TEXT = re.compile(r"https://[^\s)]+")


def _with_link(r):
    """A row Linux can't update gets the maker's page for its How to update button."""
    if r.brief not in (UPDATE, BY_HAND) or r.action:
        return r
    found = URL_IN_TEXT.search(r.fix or "")
    link = found[0].rstrip(".,;") if found else (r.source if (r.source or "").startswith("https://") else None)
    return dataclasses.replace(r, link=link)
