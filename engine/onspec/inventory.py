# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The parts OnSpec found, in plain words, with the profile each one matched."""
import re
from collections import Counter

from onspec.checks.base import profile_fact
from onspec.checks.display import edid_key
from onspec.checks.memory import module_type, rated_parts
from onspec.checks.network import faster_unused
from onspec.checks.gpu import (TB_RATED_GBPS, _link_text, built_in, is_discrete, ordered, thunderbolt_id, thunderbolt_kind,
                               thunderbolt_link)

MOST_SPECS = 5


def _row(kind, name, detail, profile, checks=()):
    """checks: the ids of the check rows about this part alone; the panel names it on them."""
    row = {"kind": kind, "name": name, "detail": detail, "profile": profile.name if profile else None}
    if checks:
        row["check"], row["checks"] = checks[0], list(checks)     # check: the first, as before
    return row


def _heading(row, page, title, specs, rows, said=None):
    """What the part's page opens with: its name, a few specs, and the ids of the rows about it, its
    firmware last. A spec OnSpec doesn't know is left out, never guessed. pages.finish orders the rows
    and drops any the checks didn't make."""
    row.update(page=page, title=title, specs=[s for s in specs if s][:MOST_SPECS], rows=list(rows))
    if said:
        row["heading"] = said       # the check whose words an opened heading shows, in place of a row of its own
    return row


def _size(size_bytes):
    """A drive's size as its maker counts it: "4 TB", "512 GB"."""
    if not size_bytes:
        return None
    if size_bytes >= 1e12:
        return f"{size_bytes / 1e12:.2f}".rstrip("0").rstrip(".") + " TB"
    return f"{round(size_bytes / 1e9)} GB"


def _top_link(gen, width):
    return _link_text(gen, width) if gen and width else None


CHIP_MAKERS = ("NVIDIA ", "AMD ", "Intel ")


def _by_card_maker(gpu, name, profiles):
    """"EVGA GeForce RTX 3080" for a card with no profile of its own: its maker, then the chip's model.
    The makers are profiles (gpu/maker, listed in OnSpec-models), so the database carries them: a laptop's maker and the
    chip's own aren't among them. The series (ROG, TUF, FTW3) takes the card's own profile."""
    maker = profiles.for_card_maker(gpu) if name and is_discrete(gpu) else None
    if not maker:
        return name
    inner = re.search(r"\[([^\]]+)\]", name)             # "AMD Navi 21 [Radeon RX 6800]": the model is in brackets
    model = inner[1] if inner else next((name[len(c):] for c in CHIP_MAKERS if name.startswith(c)), name)
    return f"{maker.name} {model}"


def _graphics_heading(row, gpu, ids, profiles):
    card = None if gpu.soc else profiles.for_gpu_card(gpu)
    title = card.name if card else _by_card_maker(gpu, row["name"], profiles)
    link = gpu.link if is_discrete(gpu) else None
    firmware = ["firmware.apple:gpu"] if gpu.soc else [f"firmware.vbios:{gpu.bus_id}", f"firmware.gpu_boot:{gpu.bus_id}"]
    return _heading(row, "gpu", title, [
        row["name"] if title != row["name"] else None,
        # a card's own memory; built-in graphics borrow the computer's, by a BIOS setting
        f"{round(gpu.vram_mib / 1024)} GB" if is_discrete(gpu) and (gpu.vram_mib or 0) >= 1024 else None,
        _top_link(gpu.nv_gen_max or link.max_gen, gpu.nv_width_max or link.max_width) if link else None,
        f"{gpu.power_default_w:.0f} W" if gpu.power_default_w else None,
    ], list(ids) + firmware)


def _drive(drive, profiles, alone):
    profile = profiles.for_drive(drive)
    row = _row("storage", drive.model or "Unrecognized drive", f"firmware {drive.firmware}" if drive.firmware else "",
               profile)
    link = drive.link if drive.slotted else None
    rows = [f"storage.link:{drive.name}", f"storage.health:{drive.name}"] + (["storage.trim"] if alone else [])
    return _heading(row, "storage", profile.name if profile else row["name"], [
        _size(drive.size_bytes),
        _top_link(link.max_gen, link.max_width) if link else None,
        "Hard disk" if drive.rotational else None,
    ], rows + [f"firmware.storage:{drive.name}"])


def _memory(hw, profiles):
    """One row per distinct module: "2 × 32 GB CMW64GX4M2D3600C18". Memory in the processor's
    package is no module: "16 GB unified memory", Apple's name for it."""
    if hw.dimms and all(d.in_chip and d.size_bytes for d in hw.dimms):
        first = hw.dimms[0]
        kind = module_type(hw, first)
        row = _row("memory", f"{sum(d.size_bytes for d in hw.dimms) // 2**30} GB unified memory",
                   " ".join(x for x in (first.manufacturer, kind) if x), None, ["memory.modules"])
        row["built_in"] = True
        return [_heading(row, "memory", row["name"], [first.manufacturer, kind], [], "memory.modules")]
    modules = Counter((d.part_number, d.size_bytes, d.manufacturer, d.type, d.speed_mts)
                      for d in hw.dimms if d.part_number or d.size_bytes)
    rows = []
    for (part, size, maker, kind, speed), count in modules.items():
        dimm = next(d for d in hw.dimms if d.part_number == part and d.size_bytes == size)
        amount = f"{count} × {size // 2**30} GB" if size else f"{count} ×"
        detail = " ".join(x for x in (maker, kind, f"rated {speed} MT/s" if speed else None) if x)
        profile = profiles.for_dimm(dimm)
        row = _row("memory", f"{amount} {part or ''}".strip(), detail, profile, ["memory.modules"])
        # one kit: its rated timings and voltage are the page's; several: each says only its own size and speed
        rated = rated_parts(hw, profiles) if len(modules) == 1 else [f"{speed} MT/s" if speed else None]
        rows.append(_heading(row, "memory", profile.name if profile else row["name"],
                             [amount if size else None, kind] + rated, [], "memory.modules"))
    return rows


def _graphics(hw, profiles):
    """Each card and built-in graphics, named on its rows, and the Thunderbolt enclosure carrying a card
    after it. Named as NVIDIA's driver names it, else by its profile (the chip's, else the card's), else
    by the PCI database."""
    rows, enclosures = [], set()
    for gpu, ids, tb in ordered(hw):
        profile = profiles.for_cpu(hw.cpu) if gpu.soc else profiles.for_gpu(gpu) or profiles.for_gpu_card(gpu)
        where = gpu.driver or (f"{gpu.vendor_id}:{gpu.device_id}" if gpu.vendor_id and gpu.device_id else None)
        name = gpu.name or (profile.name if profile and not gpu.soc else None) or gpu.chip_name or \
            (where and f"{'Built-in graphics' if built_in(gpu) else 'Graphics card'} ({where})")
        if name:
            row = _row("gpu", name, f"driver {gpu.driver_version}" if gpu.driver_version else "", profile, ids)
            rows.append(_graphics_heading(row, gpu, ids, profiles))
        if tb is not None and tb.name not in enclosures:
            enclosures.add(tb.name)
            row = _row("thunderbolt", tb.label, thunderbolt_link(tb), None, [thunderbolt_id(tb)])
            row["rated"] = thunderbolt_kind(tb)      # its ratings are its generation's
            rated = TB_RATED_GBPS.get(tb.generation)
            rows.append(_heading(row, "gpu", tb.label, [thunderbolt_kind(tb), f"{rated} Gb/s" if rated else None],
                                 [thunderbolt_id(tb)]))
    return rows


def _rated(hw, profiles, profile, key, text):
    """A spec from the part's profile, "240 Hz"; None when its makers' rating isn't known."""
    fact, _ = profile_fact(profiles, profile, key, hw)
    return text.format(fact.value) if fact is not None else None


def _display_heading(row, d, hw, profiles, profile, alone, shared):
    size = f"{d.size_in} in" if d.size_in and f'{d.size_in}"' not in row["name"] else None
    # two monitors of one model share one checklist: it is said once, for all of them
    checklist = [] if shared else \
        [f"display.checklist:{edid_key(d)}:{item['id']}" for item in (profile.checklist if profile else [])]
    native = _rated(hw, profiles, profile, "native", "{}")
    own = [f"display.{r}:{d.connector}" for r in ("mode", "vrr", "hdr")]
    firmware = [f"firmware.display:{d.connector}"] + (["firmware.apple:display"] if d.connector.startswith("eDP") else [])
    return _heading(row, "display", row["name"], [
        size, native.replace("x", "×") if native else None,       # the monitor's own, not the mode it is in
        _rated(hw, profiles, profile, "max_refresh_hz", "{} Hz"),
    ], (["display.plugged_in"] if alone else []) + own + checklist + firmware)


NIC_KINDS = {"wifi": ("Wi-Fi", "wifi"), "wwan": ("Mobile broadband", "wwan")}


def _battery(battery, first):
    """A battery is rated by what it was built to hold: there is no maker's page to compare it with."""
    maker, model = (None if (x or "").strip().lower() in ("", "unknown", "n/a") else x.strip()
                    for x in (battery.maker, battery.model))
    name = f"{maker} {model or ''}".strip() if maker else "Battery"
    row = _row("battery", name, "", None)
    row["rated"] = "its own design capacity"
    return _heading(row, "battery", name, [f"{battery.design_wh:g} Wh design" if battery.design_wh else None],
                    [f"battery.health:{battery.name}"] + (["firmware.fwupd:battery"] if first else []))


SYSTEM_FIRMWARE = ("firmware.bios", "firmware.apple:system", "firmware.apple:boot", "firmware.apple:m1n1",
                   "firmware.fwupd:embedded-controller", "firmware.fwupd:intel-management-engine",
                   "firmware.fwupd:intel-usb4-retimer")


def _board_title(board, profile):
    """The computer's sold name: its profile's, else the name its firmware gives beside the maker's model number."""
    if profile:
        return profile.name
    return board.sold


def _cpu_title(name):
    """The processor's own name, which a profile covering a whole series can't give, without the core
    count AMD's chips append ("12-Core Processor", "64-Cores"): the specs say it."""
    return re.sub(r"\s+\d+-Cores?(\s+Processor)?$", "", name)


def inventory(hw, profiles):
    rows = []
    if hw.cpu.name:
        cpu, profile = hw.cpu, profiles.for_cpu(hw.cpu)
        rows.append(_heading(_row("cpu", cpu.name, "", profile, ["cpu.cores"]), "cpu",
                             _cpu_title(cpu.name),
                             [f"{cpu.cores} cores" if cpu.cores else None, f"{cpu.threads} threads" if cpu.threads else None,
                              f"up to {cpu.max_mhz / 1000:.2f} GHz" if cpu.max_mhz else None],
                             ["firmware.cpu"], "cpu.cores"))
    if hw.board.name:
        bios = f"BIOS {hw.board.bios_version}" if hw.board.bios_version else ""
        profile = profiles.for_board(hw.board)
        row = _row("board", hw.board.shown, ", ".join(x for x in (hw.board.vendor, bios) if x), profile)
        rows.append(_heading(row, "platform", _board_title(hw.board, profile), [], SYSTEM_FIRMWARE))
    rows += _memory(hw, profiles)
    rows += _graphics(hw, profiles)
    rows += [_drive(drive, profiles, len(hw.drives) == 1) for drive in hw.drives]
    keys = [edid_key(d) for d in hw.displays]
    for d in hw.displays:
        profile = profiles.for_display(d)
        # The profile's name, from the maker's documents: the EDID's model can be a bare product
        # code ("0x1411"), and its maker code can name someone else ("CSO" is registered to Caltech).
        name, detail = (profile.name, d.connector) if profile else \
            (d.model or "Unrecognized monitor", ", ".join(x for x in (d.make, d.connector) if x))
        row = _row("display", name, detail or "", profile,
                   [f"display.{row}:{d.connector}" for row in ("mode", "vrr", "hdr")])
        rows.append(_display_heading(row, d, hw, profiles, profile, len(hw.displays) == 1,
                                     keys.count(edid_key(d)) > 1))
    faster, _ = faster_unused(hw, profiles)
    unused = faster[0][0] if faster else None        # its row is the "faster port unused" one
    for nic in hw.nics:
        profile = profiles.for_nic(nic)
        kind = {"wifi": "Wi-Fi", "wwan": "Mobile broadband"}.get(nic.kind, "Wired network")
        row = {"wifi": "wifi", "wwan": "wwan"}.get(nic.kind, "wired")
        entry = _row("network", profile.name if profile else f"{kind} adapter ({nic.driver or nic.name})",
                     f"{kind}, {nic.name}", profile, [f"network.{row}:{nic.name}"])
        link = "network.unused_faster" if nic is unused else f"network.{row}:{nic.name}"
        firmware = "firmware.wifi" if nic.kind == "wifi" else f"firmware.{'wwan' if nic.kind == 'wwan' else 'nic'}:{nic.name}"
        one_wifi = sum(n.kind == "wifi" for n in hw.nics) == 1       # the one Wi-Fi firmware row is that adapter's
        rows.append(_heading(entry, "network", entry["name"],
                             [kind.replace(" network", ""), _rated(hw, profiles, profile, "max_mbps", "up to {} Mb/s")],
                             [link] + ([firmware] if nic.kind != "wifi" or one_wifi else [])))
    rows += _sound(hw)
    rows += [_battery(b, i == 0) for i, b in enumerate(hw.batteries)]
    return rows


def _sound(hw):
    """Each sound device, the ones programs can play through first."""
    cards = {g.bus_id.rsplit(".", 1)[0] for g in hw.gpus if g.bus_id}
    out = []
    for s in sorted(hw.sound, key=lambda s: (not (s.card or s.driver), s.bus != "usb", s.bus_id)):
        cid = f"sound.device:{s.bus_id}"
        where = ("USB" if s.bus == "usb" else
                 "HDMI and DisplayPort sound" if s.bus_id.rsplit(".", 1)[0] in cards else "PCI")
        name = s.name or "Sound device"
        out.append(_heading(_row("sound", name, where, None, [cid]), "sound", name, [where, s.codec], [cid]))
    return out
