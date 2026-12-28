# What each page must show

The standard every part's page is held to. `tests/test_panel_standard.py` checks it against the saved
computers in `tests/fixtures`. A change that breaks a rule here changes this file too, or it is a bug.

## What a page is for

A page answers two questions, in this order: **what is this part**, and **is it running the way its maker
rated it**. So a page opens with the part itself, then the checks of how it performs, and the part's own
firmware last. Firmware being current doesn't say a part runs right, so it never counts towards that.

```
Gigabyte AORUS GeForce RTX 3090 XTREME 24G                 ✓ Running right
NVIDIA GeForce RTX 3090 · 24 GB · PCIe 4.0 ×16 · 370 W   1 update available
  Check                    Now                 Should be
✓ PCIe link                PCIe 4.0 ×16        PCIe 4.0 ×16
✓ Resizable BAR            on (32 GB window)   on
…
  Firmware (on the card)   94.02.59.00.5B      F3 (94.02.59.00.B6)
```

- **The heading** names the part as sold, then up to five specs. A spec OnSpec doesn't know is left out.
  Opened, it says where the ratings come from, and what the part's own check found (the memory's serial
  numbers show there, on this computer only).
- **One block per part.** Two drives are two blocks. A row about no one part joins the only part's block,
  or a last block ("All drives") when there are several.
- **Rows under a heading don't repeat the part's name:** "PCIe link", not "Samsung SSD 990 PRO 4TB: PCIe link".
- **Order within a block:** what to fix, what only the person can settle, how it performs, the rest, firmware.
- Firmware keeps its own page as the full list, and Cooling and Devices are plain lists: neither names one part.
  Devices folds USB hubs that have a driver, and nameless dock chips, into one row that opens.

### The verdict

Each performance check carries a judgement beside its status (`performance` in the report): `met`, `below`,
`unread` or `unused`. A status never changes for it. The heading says the first of these that is true:

| Heading says | When |
|---|---|
| N things to fix | a row warns or fails (firmware included: a version known to do harm) |
| N things to check | a row waits for Set up or for the person to confirm |
| Below its rating | the part runs under what its maker rates it for, and nothing is broken: a 240 Hz monitor at 120 Hz, a gigabit adapter linked at 100 Mb/s. Keeping it on purpose settles it |
| Not fully checked | a performance reading hasn't been made yet |
| ✓ Running right | at least one performance check met its rating, and none of the above |
| Not in use | the part isn't connected: an unplugged network port |
| No rating to compare yet | it has performance rows but no maker's rating |
| nothing | no performance rows: the System page, or a part with only firmware |

An update waiting is said on its own line under the verdict and never changes it. The home screen agrees
with the pages: it counts parts below their rating, and doesn't say everything runs as rated when one doesn't.
Wi-Fi and mobile links are never judged: their speed is the air's, not the part's.

## Rules for every page

1. **Never "unknown".** The Measured or Installed column shows the value, or why there is none: "not
   read yet", "in the monitor's own menu", "couldn't be read". When Linux
   gives only a USB release number, which may not be the firmware's, the row says "USB release 1.05".
   Never say Linux can't: a version OnSpec can't read is one it hasn't worked out how to read yet.
2. **Name the part.** Brand and model as sold, not a code (`J313`) or a bus address.
3. **Measured is what this computer reports; Rated is what the maker publishes.** A rating is never
   shown as if it had been measured, and a value nobody publishes is left blank, not guessed.
4. **Every rating has a source,** and it is the maker's own page unless the row says otherwise.
5. **Amber and red mean the user can do something.** Those rows say what, in Fix. What can't be judged is information.
6. **An update says who installs it:** Linux, or the maker's tool. Update All runs only the first kind,
   and a version the board's maker doesn't offer isn't counted as an update.
7. **What doesn't apply is hidden,** not shown empty: no microcode row on a Mac, no slots for built-in memory.
   Missing drivers are checked every time and listed only when there are some. Logged hardware errors have
   their own page, there on a clean day too, so it is plain they were looked for. A report counts once however
   many lines it took, says when it happened, and one on its own is advised as a one-off.
8. **Serial numbers stay on this computer.** Snapshots, shares and reports leave them out.

## What each page needs

The heading's specs, then the rows. Firmware named here sits under its part, and on the Firmware page too.

| Page | Heading | Always there | When the computer has it |
|---|---|---|---|
| Memory | the kit: count and size, type, rated speed, timings, voltage | Installed memory (in the heading): brand, type, size; model where it has one; swap | serial numbers, rated speed, timings and voltage, running speed, slots, Infinity Fabric clock |
| CPU | cores, threads, top clock | model, number of cores, top clock (in the heading) | microcode, threads, kinds of core, the versions its maker sells, power limits, boost, frequency driver, idle states |
| Graphics | the card as sold; its chip, memory, top PCIe link, power | model, driver | the card's firmware, Apple graphics cores, PCIe link, Resizable BAR, power limit, top clock, Thunderbolt link |
| Cooling | none: a plain list | | CPU temperature against its limit, each fan |
| Battery | maker and model, design capacity | | its firmware, health against its design, charge cycles |
| Storage | size, top PCIe link | model, health, the drive's firmware | PCIe link, weekly trimming for an SSD |
| Display | size, resolution, rated refresh | | the monitor's firmware, model, mode, variable refresh, HDR, the monitor's own checklist |
| System | the computer or board as sold | UEFI, Secure Boot, TPM, virtualization, IOMMU | devices without a driver, Thunderbolt devices let in, BIOS, embedded controller, management engine, a Mac's system and boot firmware |
| Errors | none: a plain list | one row for each kind of part the kernel's log is searched for: processor or memory, PCIe links, PCIe errors corrected on the way, drives, graphics; on a Mac its chip, drive, graphics, display controller and built-in controllers. Each says "none logged", or how many events and when the last was | graphics faults from apps, a Mac's failed start before this one |
| Firmware | none: the full list | the computer's own, each drive, the Wi-Fi adapter | microcode, Bluetooth, graphics card, wired adapter, modem, monitor, USB devices, Secure Boot keys, a Mac's system, boot, graphics, display and camera firmware |
| Network | kind, top speed | each adapter with its link and firmware | a faster port left unused |
| Sound | how it connects (USB, PCI, a graphics card's HDMI), its codec | each device and whether Linux uses it | a device with no driver; one Linux leaves off on purpose is said, with the reason, and is no warning |
| Devices | none: a plain list | | parts with no rating to compare: keyboard, trackpad, camera, Bluetooth, USB-C ports, USB devices (a USB sound device is on Sound instead), a server board's remote-management display chip, a Mac's built-in parts, and whether each has a driver |

A laptop's Cooling page is missing when Linux reads no fan or CPU temperature, as on a MacBook Air, which has no fan.

## Correct by default

What OnSpec takes as right on a healthy computer, and warns about otherwise: memory at its rated
speed and in the right slots, factory CPU power limits, boost on, deep idle states available, the
card's full PCIe link, Resizable BAR on a desktop, the monitor in the graphics card, weekly trimming
on, a battery above 80 % of its design, drives under 80 % worn, no logged hardware errors, a driver
for every device, and no firmware known to damage a part.
