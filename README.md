# OnSpec

Before you overclock, make sure you're OnSpec.

![OnSpec open on an Omarchy desktop: every part checked against its makers' ratings, with two firmware upgrades available](docs/images/desktop.jpg)

![OnSpec's panel next to its firmware table, with each part's installed and newest versions](docs/images/onspec.png)

<sub>Wallpaper: "Liftoff" from Omarchy's Tokyo Night theme (omarchy-themes-backgrounds, MIT licence).</sub>

OnSpec is a panel for the [Omarchy](https://omarchy.org) bar that checks whether your PC runs the way its makers rated it: memory speed and Infinity Fabric clock, CPU power limits, GPU link, built-in graphics' clock and memory channels, cooling, battery health, drive health, display mode, network link, and whether every part's firmware is up to date. Each check says what it found, what the spec is, and how to fix it.

- Reads only. OnSpec never runs as root and never changes a setting. To learn a device's firmware version it may ask the device one standard read-only question its profile names (today, MIDI's identity request to an Arturia KeyStep), and nothing else.
- Hardware facts come from profiles, each with its source: the ones in `profiles/`, and OnSpec's profile database. The panel fetches the database on its first check, then at most once a day, and when you update, and never sends your parts' ids: it downloads a signed list, then, while the database is small, all of it; once it has grown past 256 of its 4,096 shards, only the few shards your parts' ids hash into. Set `ONSPEC_DATABASE=off` in the environment to keep OnSpec to the profiles it came with.
- The **Devices** tile lists the parts that have no rating to compare: Bluetooth, keyboard, trackpad, camera, sound, USB-C ports and whatever is plugged in over USB, and says when Linux has no driver for one. OnSpec doesn't test them, and never reads the name of a Bluetooth keyboard or headset, which is often its owner's.
- `onspec check` prints the same report in a terminal; `onspec setup` installs whichever of [OnSpec's default tools](#what-it-needs) this computer is missing.
- `onspec verify` says whether this OnSpec is unmodified code that GitHub's main has, or lists the files that differ. Shares say how many files were changed, and the panel's version reads "modified" when any were.

## What it checks

OnSpec answers one question: is this computer getting the performance its parts are rated for, or
does a setting need to change? It runs on Arch Linux with Omarchy (Hyprland), on desktops, laptops
and workstations: AMD Ryzen and Threadripper, Intel, and Apple Silicon Macs.

| Part | What OnSpec checks on Linux |
| --- | --- |
| Memory | Is the memory running at its rated speed, or is its XMP or DOCP profile off? Are the sticks in the right slots, and is every memory channel filled? On a Ryzen, does the Infinity Fabric clock (FCLK) match the memory 1:1? |
| Processor | Factory power limits, boost on (Turbo Boost, Core Performance Boost), the modern frequency driver, deep idle states |
| Graphics card | PCIe link speed and width against what the card and its slot can do, Resizable BAR on or off, the card's power limit |
| Drives | NVMe and SATA health and wear, each NVMe drive's PCIe link, weekly SSD trimming (TRIM) |
| Display | Is the monitor plugged into the graphics card? Its mode beside the refresh rate it is rated for, variable refresh (VRR) and HDR |
| Network | Ethernet and Wi-Fi link speed, and a faster network port left unused |
| Cooling | Processor temperature against its limit, and fans that aren't spinning |
| Battery | A laptop battery's health against its design capacity, and its charge cycles |
| System | Errors the hardware itself has logged (processor, memory, PCIe, drives), parts with no driver, UEFI, Secure Boot and TPM |
| Firmware | The installed version beside the newest for the BIOS, processor microcode, graphics card, drives, network adapters, monitors, docks and USB devices, and how to update each from Linux (with fwupd where it works) |

## Try it

Everything happens in Omarchy's own windows; no commands to type.

1. Press **Super + Space** to open the Omarchy menu, then **Setup → Plugins → Add Plugin**.
2. Paste `https://github.com/gigeconomystudio/OnSpec`, confirm, answer **Yes** to enable it,
   and pick a spot on the bar.
3. Click OnSpec's icon on the bar (a clipboard with a tick). It checks this computer as it opens.
4. If OnSpec shows a **Set up** button, click it: it lists the [default tools](#what-it-needs) this
   computer is missing, and Omarchy asks for your password to install them. A notification says so
   once, too.
5. Click **Share**, add anything that looked wrong, and press **Send**. No GitHub account is
   needed: if the GitHub command line (`gh`) is signed in, it's filed from your account;
   otherwise it goes through OnSpec's relay and is filed by OnSpec bot. New parts are also
   shared automatically after each check; turn that off on the Share page.

What Share sends: exactly the preview you saw, which is your parts and their model IDs,
OnSpec's check results and its version, plus your note. Automatic sharing sends the same whole
configuration (without a note) each time OnSpec finds a part it hasn't seen.
Serial numbers, MAC addresses, the computer's name and your username are removed from it first.
OnSpec's relay keeps the IP address that sends or downloads records, so it can block addresses that overuse the system.
Submissions are released to the public domain (CC0).

## Install

From the Omarchy menu (**Setup → Plugins → Add Plugin**, as in Try it above), or:

```
omarchy plugin add https://github.com/gigeconomystudio/OnSpec --enable
~/.config/omarchy/plugins/gigeconomystudio.onspec/bin/onspec setup
```

The second line installs the [default tools](#what-it-needs) this computer is missing: it says which,
asks first, and is the same as the panel's **Set up** button. Omarchy's plugin installer can't install
packages itself.

When the panel first loads it links `~/.local/bin/onspec`, so the `onspec` command works in a
terminal. It never replaces an `onspec` that isn't OnSpec's.

To update, click **Update** in the panel when it offers one, or run
`omarchy plugin update gigeconomystudio.onspec`. Updating also refreshes the profile database. When a new version of OnSpec is released, you
also get one desktop notification about it, so you hear about it without opening the panel.
Clicking the notification opens OnSpec.

## Remove

Omarchy menu → **Setup → Plugins → Remove Plugin → OnSpec**, or:

```
omarchy plugin remove gigeconomystudio.onspec
rm -f ~/.local/bin/onspec              # the command link
rm -rf ~/.local/state/onspec           # check history, confirmations, sharing choices
```

## What it needs

- **Python 3**, which every Omarchy install has. OnSpec uses only Python's standard library.
- **Default tools**, which **Set up** installs with your password when they're missing and this
  computer has a use for them. OnSpec works without them, but reads less. Nothing is installed or
  turned on without your say.

  | Package | What OnSpec reads with it | Installed on |
  |---|---|---|
  | `fwupd` | firmware updates for the BIOS, drives, Secure Boot and some USB devices | every computer |
  | `pciutils` | names of graphics and network parts | every computer |
  | `usbutils` | names of USB devices and the Bluetooth adapter | every computer |
  | `iw` | the Wi-Fi link speed | computers with Wi-Fi |
  | `udisks2` | drive health | computers with an NVMe drive |
  | `alsa-utils` | a MIDI device's firmware version | computers with a MIDI device |
  | `modemmanager` | a mobile broadband modem's state and firmware | computers with a modem |
  | `zensmu-bin` (AUR) | the Infinity Fabric clock and CPU power limits | AMD Ryzen computers |

  Set up also turns on fwupd's daily catalog refresh (`fwupd-refresh.timer`) when it's off, so
  firmware checks compare against current versions, weekly SSD trimming (`fstrim.timer`) when nothing
  trims this computer's SSD, and ModemManager's service when it installs it.
- **Optional:** the GitHub command line (`gh`), signed in, files shared hardware from your own
  GitHub account. Without it, sharing goes through OnSpec's relay.

## When you're behind on firmware

OnSpec tells you when a part's firmware is older than the newest its maker publishes, and
says where the update comes from.

- **Updates Linux can install** (firmware packages, and device firmware through `fwupd`): the
  panel's **Update All** button runs Omarchy's own updates, the same as Update → Omarchy
  and Update → Firmware in Omarchy's menu. They ask for your password, and before any restart.
  Firmware is never installed without that click.
- **Firmware a driver couldn't find:** Realtek's USB network adapters load theirs from a file each
  time they start. When Linux logged that the file is missing, **Update All** installs its package
  (`linux-firmware-realtek`), restarts only that adapter so it loads the file, and checks the
  version it now reports. The adapter's connection drops for a few seconds; the computer doesn't
  restart. `onspec load-firmware` does the same in a terminal.
- **An Apple Silicon Mac:** the boot loader Linux starts with comes with system updates, so **Update All**
  covers it. The drive's firmware is updated from macOS. Wi-Fi and Bluetooth use the copy of Apple's
  firmware made when Linux was installed, and OnSpec knows of no supported way to update it. Each row says so.
- **Updates that need the maker's tool:** counted separately, and never part of Update All. The
  row's **How to update** button opens the maker's page. Many of these tools run only on Windows
  or macOS.
- **Not offered for this board:** a newer version exists, but only the board's maker may hand it
  out, and it doesn't. OnSpec shows it and doesn't count it as an update.
- **Fix With Agent:** on a row OnSpec can't update itself, this button opens your own AI agent
  (Omarchy's agent: Pi, Claude Code, Codex or whichever you've chosen). Your agent finds the
  maker's official update and explains how to install it, in its own window. It installs
  nothing. When you've updated the part, OnSpec notices on its next check and offers
  **Share how**: the exact report, sent only when you press Send. We turn shared reports into
  OnSpec's own updaters, so the next person just presses Update All.

OnSpec's list of newest versions is checked against makers' pages every day. A plainly newer
version goes into OnSpec on GitHub the same day, and your OnSpec picks it up at its next update
check (within 6 hours) and checks again at once, before you update OnSpec itself. Anything less
plain waits for a maintainer, then arrives the same way.

OnSpec checks by itself: after you log in, and every 7 days while the computer stays on (if it
slept through the week, soon after it wakes). When a check finds a firmware update it hasn't
told you about, you get one desktop notification. A newer version of the same part notifies
again. The notification is made on this computer, and nothing is sent.

## JSON output

`onspec check --json` prints the whole report; the panel draws everything from it. Pipe it into
other tools, for example `onspec check --json | jq '.results[] | select(.status == "fail")'`.

Top-level keys:

| Key | What it holds |
|---|---|
| `format` | The layout's version, now `1`. It goes up when a key is removed or changes meaning; new keys can appear without it changing. |
| `onspec_version` | OnSpec's version. |
| `database` | The version of the profile database fetched to this computer, such as `2026.12.23.1`; `null` when OnSpec is using only the profiles it came with. |
| `database_expired` | `true` when that database is past the last good day it named, which means it has not been refreshed for weeks. OnSpec still uses it. |
| `code` | Whether this OnSpec's files differ from its git commit: `commit`, `changed` (the changed files), `error` (`not-git` when it isn't a git checkout, `git-failed` when git couldn't read it). `null` for a fixture. `onspec verify` also asks GitHub whether its main has the commit. |
| `generated_at` | When the check ran, in UTC (ISO 8601). |
| `boot_id` | The kernel's ID for this start of the computer. |
| `summary` | How many results have each status. |
| `bar` | The bar icon's counts: `warn` and `fail`. |
| `results` | One entry per check (below). |
| `hardware` | Everything OnSpec detected: CPU, board and BIOS, memory, GPUs, drives, displays, network adapters, sensors, batteries, firmware, Thunderbolt devices. |
| `inventory` | One line per part: `kind`, `name`, `detail` and the matching `profile`, if any; `checks`, the rows about that part alone; `rated`, for a part rated by its standard rather than a profile (a Thunderbolt enclosure: "Thunderbolt 3"). For the part's page: `page`, the page it is on; `title`, its name as sold; `specs`, up to five; `rows`, the ids of the checks under its heading, in order, its firmware last; `heading`, the check an opened heading shows instead of a row; `verdict`, `{state, count}` with `state` one of `fix`, `check`, `below`, `unread`, `right`, `unused`, `unrated` or `null`; `updates`, how many updates wait for it. An entry with `all` set holds a page's rows about no one part. See [docs/panels.md](docs/panels.md). |
| `profiles` | The hardware profiles that matched: `kind`, `file` and `name`. |
| `unknown_parts` | Parts with no profile that haven't been shared yet. |
| `setup` | Tools Set up would install here (empty when nothing is missing). |
| `boots` | Recent starts of the computer and what changed at each (`onspec history --json` has them all). |
| `plans` | Updates your agent found: `id`, `part`, `state` (`waiting`, or `updated` once OnSpec reads a new version), `version`, `before`, `after`, `url`. |

Each entry in `results`:

| Field | What it holds |
|---|---|
| `id` | The check, such as `memory.speed`. |
| `category` | The part it belongs to, such as `memory`. |
| `title` | The check in a sentence. |
| `status` | One of `pass`, `warn`, `fail`, `info`, `cant_verify` or `not_applicable`. |
| `measured` | What OnSpec read on this computer. |
| `expected` | What the makers rate it for. |
| `why` | Why it matters, in plain words. |
| `fix` | What to do about it, when there's something to do. |
| `note` | More detail, such as a community-reported value. |
| `source` | Where the rating comes from. |
| `action` | What the panel can do: `setup`, `confirm`, `unconfirm`, `keep`, `unkeep`, `update-firmware`, `update-system` or `load-firmware`. |
| `link` | The maker's page with an update Linux can't install. |
| `choice` | What Keep saves: a choice tied to this part and this value. |
| `brief` | A few words for the part's tile, such as "Update available". |
| `gauge` | Numbers for the panel's bar: `value`, `spec`, and `limit` (true when the value should stay under the spec). |
| `quiet` | `true` when a check has nothing to report, so the panel and the terminal leave its row out. |
| `short` | The row's title under its part's heading, without the part's name said again. `null` on a page without headings. |
| `in_heading` | `true` when the part's heading already says what this row would, so it isn't listed beneath it. |
| `fold` | `hubs` for a row the Devices page folds into one line with the other USB hubs and dock chips. |
| `performance` | For a check of how a part performs: `met` (it runs at its rating), `below`, `unread` (not read yet) or `unused` (the part isn't in use). `null` for other checks and where there's no rating to compare with. A part's firmware version is never judged here. |

Fields that don't apply are `null`. `onspec history --json` prints `{"format": 1, "boots": [...]}`.

## Develop

Python 3.11 or newer, standard library only.

```
python3 -m unittest discover -s tests -t .
bin/onspec profiles validate
```

## Reporting a bug

Open an issue at https://github.com/gigeconomystudio/OnSpec/issues with:

- a screenshot of the panel (or the row that looks wrong),
- the output of `onspec check`,
- the output of `onspec verify` (whether your OnSpec is unmodified code from GitHub),
- your Omarchy version (`omarchy version`),
- if you can, a snapshot (below).

### `onspec snapshot`

```
onspec snapshot ~/onspec-snapshot
tar czf onspec-snapshot.tar.gz -C ~ onspec-snapshot
```

This saves a copy of everything OnSpec reads (sysfs files and tool output)
into that folder, with serial numbers, MAC addresses, UUIDs, hostnames and
usernames removed. Look through it before you attach it: it is your
hardware's description, and you decide what you share. With it, your
computer can be reproduced in the tests.

## Pull requests

Welcome. See `CONTRIBUTING.md` for what a pull request needs and the
contributor agreement: contributions are published under PolyForm
Noncommercial.

## Follow

Follow for new versions, and what OnSpec finds on real hardware.

By Gig Economy/Eric Michaud: [gigeconomy.art](https://gigeconomy.art), [X](https://x.com/gigeconomyart),
[Instagram](https://www.instagram.com/gigeconomystudio/) and [SoundCloud](https://soundcloud.com/gigeconomy).

## Licence

PolyForm Noncommercial 1.0.0. See `LICENSE` and `docs/licensing.md`.
