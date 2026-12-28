# Licensing

OnSpec is licensed under **PolyForm Noncommercial 1.0.0** (see `LICENSE`):
anyone may use, modify and share it for non-commercial purposes; commercial
use needs a separate licence from the owner (Gig Economy). It is
"source-available", not "open source".

## Goal

The owner's goal: OnSpec must **not be bound by the licences of the software
below it**, and must stay free to **replace or rewrite any of those tools
later** and to sell commercial licences. Everything here serves that.

## Rules

1. **No third-party code in this repository.** Nothing vendored, copied,
   ported or translated from another project. The engine imports only the
   Python standard library (enforced by `tests/test_licensing.py`).
2. **Other software is used only across a process or system boundary**:
   run as a separate program, called over D-Bus, read from kernel files
   (sysfs, procfs), or loaded as a host that runs our plugin. These uses
   don't make OnSpec a derivative work, so those programs' licences (GPL
   included) put no conditions on OnSpec's own code.
3. **We never redistribute other programs.** Users install them from Arch's
   repositories or the AUR through the Set up step; we don't ship their
   binaries or source. (Redistributing GPL software would bring its source
   obligations, for that software only.)
4. **Every external program is called from one place**: the `COMMANDS` table
   in `engine/onspec/probe.py`, with its output turned into OnSpec's own
   data model by one detector. No tool-specific format appears in the JSON
   report or the profile schema. Replacing a tool means changing one entry
   and one parser.
5. **Rewrites are clean-room.** If we replace a tool with our own code,
   write it from public specifications, hardware documentation and observed
   behaviour, not by reading and translating that tool's source. MIT/BSD
   code may be adapted only with its copyright notice kept, and is best
   avoided anyway; GPL/LGPL code is never copied.
6. **Kernel code is the one exception that can't be ours alone.** A Linux
   kernel module that uses the kernel's internal interfaces must be
   GPL-2.0 compatible. If OnSpec ever needs its own driver (for example to
   replace `ryzen_smu`), it lives in a **separate repository under GPL-2.0**,
   and OnSpec talks to it only through its sysfs or device files. Only that
   driver is GPL; OnSpec stays PolyForm.
7. **Profile data is written in our own words.** Facts (a part's rated
   speed, a PCI ID, a BIOS menu path) aren't owned by anyone, but text copied
   from manufacturer pages or manuals is. Cite the source URL; don't paste
   their wording. Don't import other databases wholesale (for example the
   Linux Hardware Database or `pci.ids`); matching on the same IDs is fine,
   copying their data is not.
8. **Contributions need a contributor licence agreement** that lets the
   owner include them in commercial licences, before any outside pull
   request or hardware submission is accepted.

## Dependencies and how they are used

Licences as reported by the installed Arch packages on the development desktop (2026-12-18).

| Software | Licence | How OnSpec uses it | Binds OnSpec? |
|---|---|---|---|
| Python 3 + standard library | PSF-2.0 | interpreter running the engine | No |
| Quickshell | LGPL-3.0-only | Omarchy's shell; loads our QML plugin | No |
| Qt 6 Declarative | LGPL-3.0 / GPL-3.0 / commercial | used by Quickshell to run our QML | No |
| Omarchy | MIT | host desktop; its `omarchy-*` helper commands are run by the Set up step and to send notifications | No (keep its notice on any code copied from it) |
| Hyprland (`hyprctl`) | BSD-3-Clause | run as a program | No |
| systemd (`udevadm`, `busctl`, `systemctl`, `journalctl`) | LGPL-2.1+ / GPL-2.0+ / others | run as programs | No |
| util-linux (`findmnt`) | mixed GPL/LGPL/BSD | run as a program | No |
| iw | per Arch: GPL | run as a program | No |
| fwupd (`fwupdmgr`) | LGPL-2.1-or-later | run as a program | No |
| pacman | GPL-2.0-or-later | run as a program (reads the local repo database) | No |
| ethtool | GPL-2.0-only | not run: OnSpec asks the kernel itself (network adapters' firmware version) | No |
| pciutils (`lspci`) | GPL-2.0-only | run as a program (built-in graphics' and network adapters' names from the PCI database) | No |
| usbutils (`lsusb`) | per Arch: GPL-2.0-only, GPL-2.0-or-later, GPL-3.0-only, LGPL-2.1-or-later, MIT | run as a program (the Bluetooth adapter's name from the USB database) | No |
| alsa-utils (`amidi`) | GPL-2.0-or-later | run as a program (a MIDI device's firmware version) | No |
| ModemManager (`mmcli`) | per Arch: GPL-2.0-or-later | run as a program (a modem's state and firmware) | No |
| udisks2 | GPL-2.0+ / LGPL-2.0+ | called over D-Bus via `busctl` | No |
| stress-ng | GPL-2.0-or-later | run as a program (tests) | No |
| NVIDIA driver (`nvidia-smi`) | NVIDIA proprietary | run as a program | No |
| ZenSMU | MIT | run as a program (reads FCLK and the CPU's power limit); installed by Set up from the AUR | No |
| `ryzen_smu` kernel driver (ZenSMU's fork) | GPL-2.0 | kernel driver; ZenSMU talks to it, not OnSpec | No |
| Linux kernel (sysfs, procfs, hwmon, efivars) | GPL-2.0 with syscall note | files read from userspace | No |

## Replacement paths already known

- **FCLK:** ZenSMU today; AMD's own overclocking driver (AOD, expected
  around Linux 7.5) or an OnSpec-owned GPL driver later (rule 6).
- **Stress tests:** `stress-ng` today; an OnSpec-owned load and
  verification routine could replace it (clean-room, rule 5).
- **Drive health:** udisks2 today; reading NVMe SMART directly needs root,
  so udisks stays unless a non-root path appears.
