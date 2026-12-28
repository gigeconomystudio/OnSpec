# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Graphics: each card's PCIe link, Resizable BAR, power limit and driver, and the Thunderbolt
link of an enclosure carrying one. Built-in graphics get the driver row, their top clock, and
whether the memory they share runs in two channels."""
from onspec.checks.base import Status, board_fix, gauge, profile_fact, result
from onspec.checks.memory import _channel

LINK_WHY = "The graphics card's slot connection is slower than both the card and the slot support."
LINK_FIX = "Make sure the card is in the CPU's main x16 slot and fully seated; check riser cables."
IDLE_NOTE = "Graphics cards slow their link at idle to save power."
REBAR_FIX = "Enable Above 4G Decoding and Resizable BAR in the BIOS."
# A card in a Thunderbolt enclosure on a laptop: the enclosure is plugged in after the computer starts,
# and laptops have no BIOS switch for it. %s: the enclosure's PCIe link, such as "PCIe 3.0 ×4".
EGPU_REBAR_FIX = ("Laptops have no BIOS setting for a card in a Thunderbolt enclosure: Linux sizes its "
                  "memory window when the enclosure is plugged in. Through Thunderbolt's %s link "
                  "the gain is small.")
CLOCK_FIX = ("Something lowered the graphics' top clock: a power tool's setting (TLP's INTEL_GPU_MAX_FREQ_ON_AC "
             "and _ON_BAT) or a script writing to the graphics' max_freq file. Remove it and restart; "
             "Linux starts with no cap.")
TB_NAMES = {1: "Thunderbolt", 2: "Thunderbolt 2", 3: "Thunderbolt 3", 4: "USB4"}
TB_RATED_GBPS = {3: 40, 4: 40}      # Thunderbolt 3, and USB4 as Thunderbolt 4 and eGPU enclosures use it


def _link_text(gen, width):
    return f"PCIe {gen if gen else '?'}.0 ×{width if width else '?'}"


def _pcie(cid, gpu):
    title = "Graphics card PCIe link"
    nvidia = gpu.nv_gen_max is not None
    gen = gpu.nv_gen_max if nvidia else gpu.link.cur_gen
    width = gpu.link.cur_width
    want_gen, want_width = gpu.link.expected_gen, gpu.link.expected_width
    measured = _link_text(gen, width)
    if not is_discrete(gpu) and gpu.link.cur_gen is None and gpu.link.cur_width is None:
        return result(cid, title, Status.NA,
                      why="These graphics are built into the CPU, so there is no slot connection to check.")
    if None in (gen, width, want_gen, want_width):
        return result(cid, title, Status.CANT_VERIFY, measured=measured,
                      why="The link speed could not be read.")
    expected = _link_text(want_gen, want_width)
    full = ("The card talks to the CPU as fast as its enclosure allows." if gpu.external
            else "The card talks to the CPU at full speed.")
    # Bandwidth doubles with each generation, so this is how much of the link is in use.
    bar = gauge(width * 2 ** gen, want_width * 2 ** want_gen)
    if width < want_width or (gen < want_gen and nvidia):
        return result(cid, title, Status.WARN, measured=measured, expected=expected,
                      why=LINK_WHY, fix=LINK_FIX, gauge=bar)
    if gen < want_gen:
        return result(cid, title, Status.INFO, measured=measured, expected=expected,
                      why="The link runs slower right now.", note=IDLE_NOTE, brief=measured)
    return result(cid, title, Status.PASS, measured=measured, expected=expected,
                  why=full, gauge=bar, brief=measured)


def is_discrete(gpu):
    return gpu.nv_gen_max is not None or gpu.name is not None or (gpu.vram_mib or 0) >= 2048


def built_in(gpu):
    """Graphics built into the CPU: no card, so no slot link, Resizable BAR or power limit of its own."""
    return not is_discrete(gpu) and gpu.link.cur_gen is None and gpu.link.cur_width is None


def enclosure(hw, gpu):
    """The Thunderbolt device carrying this card, or None."""
    return next((tb for tb in hw.thunderbolt if gpu.bus_id in tb.pci), None)


def _enclosure_link(gpu):
    """The PCIe link an enclosure gives its card, "PCIe 3.0 ×4", or None."""
    gen, width = gpu.link.port_max_gen, gpu.link.port_max_width
    return _link_text(gen, width) if gen and width else None


def _rebar(cid, gpu, hw, profiles):
    title = "Resizable BAR"
    if not is_discrete(gpu):
        return result(cid, title, Status.NA, why="Applies to discrete graphics cards only.")
    if gpu.bar_max_mib is None:
        return result(cid, title, Status.CANT_VERIFY, why="The card's memory window could not be read.")
    egpu = gpu.external and hw.platform.laptop
    if gpu.bar_max_mib > 256:
        size = (f"{gpu.bar_max_mib // 1024} GB" if gpu.bar_max_mib >= 1024 else f"{gpu.bar_max_mib} MB")
        return result(cid, title, Status.PASS, measured=f"on ({size} window)", expected="on",
                      why="The CPU can reach all of the card's memory at once.")
    why = ("Without Resizable BAR the CPU sees the card's memory through a small window, "
           "which costs performance in many games.")
    if egpu:        # nothing to switch on: shown, not judged
        return result(cid, title, Status.INFO, measured="off (256 MB window)", expected="on", why=why,
                      fix=EGPU_REBAR_FIX % (_enclosure_link(gpu) or "PCIe"))
    return result(cid, title, Status.WARN, measured="off (256 MB window)", expected="on", why=why,
                  fix=board_fix(hw, profiles, "rebar", REBAR_FIX))


def _power(cid, gpu):
    title = "Graphics card power limit"
    limit, default = gpu.power_limit_w, gpu.power_default_w
    if limit is None or default is None:
        return result(cid, title, Status.NA, why="Only NVIDIA cards report their power limit here.")
    measured = f"{limit:.0f} W (card default {default:.0f} W)"
    bar = gauge(round(limit), round(default))
    if limit < default - 0.5:
        return result(cid, title, Status.WARN, measured=measured, expected=f"{default:.0f} W", gauge=bar,
                      why="The power limit is lowered below the card's own default.",
                      fix="Reset the power limit (nvidia-smi -pl, or the tool that lowered it).")
    return result(cid, title, Status.PASS, measured=measured, expected=f"{default:.0f} W",
                  why="The card may draw the power it was designed for.", gauge=bar)


def _driver(cid, gpu):
    title = "Graphics driver"
    version = gpu.driver_version and (gpu.driver_version if gpu.driver else f"version {gpu.driver_version}")
    measured = " ".join(x for x in (gpu.driver, version) if x)
    if not measured:
        return result(cid, title, Status.NA, why="The driver could not be read.")
    return result(cid, title, Status.INFO, measured=measured,
                  why="The driver Linux runs these graphics with.")


def _clock(cid, gpu):
    title = "Graphics top clock"
    top, cap = gpu.clock_top_mhz, gpu.clock_cap_mhz
    if cap is None:
        return result(cid, title, Status.CANT_VERIFY, expected=f"{top} MHz",
                      why="The top clock Linux allows could not be read.")
    kw = dict(measured=f"{cap} MHz", expected=f"{top} MHz", brief=f"{cap} MHz", gauge=gauge(cap, top))
    if cap < top:
        return result(cid, title, Status.WARN, why="The graphics are held below the top clock the chip is "
                      "made for, so they slow down under load.", fix=CLOCK_FIX, **kw)
    return result(cid, title, Status.PASS, why="The graphics may run up to the chip's own top clock.", **kw)


def _in_slots(hw):
    """Memory in slots that built-in graphics share: soldered LPDDR is always spread over its channels."""
    return bool(hw.dimms) and not any((d.type or "").upper().startswith("LPDDR") for d in hw.dimms)


def _memory_channels(cid, gpu, hw, profiles):
    title = "Graphics memory channels"
    channels = {_channel(d) for d in hw.dimms}
    if None in channels:            # slots that don't name their channel: laptops give each slot its own
        n, measured = len(hw.dimms), f"{len(hw.dimms)} sticks"
    else:
        n = len(channels)
        measured = f"{n} channel{'s' if n > 1 else ''}"
    if n > 1:
        return result(cid, title, Status.PASS, measured=measured, expected="2 channels",
                      why="The graphics share the main memory, and can read both channels at once.")
    fact, note = profile_fact(profiles, profiles.for_gpu(gpu), "single_channel_as", hw)
    fix = ("Add a second stick, matching the first, if the computer has a free slot." if len(hw.dimms) == 1
           else "Move one stick to the other channel's slot; the maker's manual shows which.")
    if fact is not None:
        return result(cid, title, Status.WARN, measured=measured, expected="2 channels", source=fact.source,
                      brief="1 channel", fix=fix,
                      why=f"With memory in one channel, the maker runs these graphics as {fact.value}, "
                          f"with half the memory bandwidth.")
    return result(cid, title, Status.INFO, measured=measured, expected="2 channels", note=note, fix=fix,
                  why="The graphics share the main memory: with one channel they get half its bandwidth.")


def thunderbolt_id(tb):
    return f"gpu.thunderbolt:{tb.name}"


def thunderbolt_kind(tb):
    """"Thunderbolt 3", "USB4": what the device's link is."""
    return TB_NAMES.get(tb.generation, "Thunderbolt")


def thunderbolt_link(tb):
    """"Thunderbolt 3, 40 Gb/s": the link as measured."""
    return f"{thunderbolt_kind(tb)}, {tb.gbps:g} Gb/s" if tb.gbps else thunderbolt_kind(tb)


def _thunderbolt(tb, gpu):
    cid, title = thunderbolt_id(tb), "Thunderbolt link"
    kind, measured = thunderbolt_kind(tb), thunderbolt_link(tb)
    pcie = _enclosure_link(gpu)
    why = (f"{kind} carries the card's PCIe connection as {pcie}, so that is the card's full speed "
           "in this enclosure, not a fault." if pcie else
           f"{kind} carries the card's PCIe connection, narrower than a desktop's graphics slot.")
    rated = TB_RATED_GBPS.get(tb.generation)
    if not rated or not tb.gbps:
        return result(cid, title, Status.INFO, measured=measured, why=why)
    expected, bar = f"{rated} Gb/s", gauge(round(tb.gbps), rated)
    if tb.gbps < rated:
        return result(cid, title, Status.WARN, measured=measured, expected=expected, gauge=bar,
                      brief=f"{tb.gbps:g} Gb/s",
                      why=f"The link runs slower than {kind}'s {rated} Gb/s, which slows the card. {why}",
                      fix=f"Use a cable rated {rated} Gb/s, plugged straight into one of the computer's "
                          "Thunderbolt or USB4 ports.")
    return result(cid, title, Status.PASS, measured=measured, expected=expected, gauge=bar, why=why)


def ordered(hw):
    """The graphics as the page lists them, cards first, each with its rows' ids and the
    Thunderbolt device carrying it (or None)."""
    many = len(hw.gpus) > 1
    for gpu in sorted(hw.gpus, key=built_in):
        suffix = f":{gpu.bus_id}" if many else ""
        if built_in(gpu):
            rows = [f"gpu.{row}{suffix}" for row, shown in (("cores", gpu.cores), ("clock", gpu.clock_top_mhz),
                                                            ("memory_channels", _in_slots(hw))) if shown]
        else:
            rows = [f"gpu.{row}{suffix}" for row in ("pcie_link", "rebar", "power_limit")]
        yield gpu, rows + [f"gpu.driver{suffix}"], enclosure(hw, gpu)


def _cores(cid, gpu, hw, profiles):
    """An Apple chip's switched-on graphics cores: the same chip is sold with different counts."""
    sold, note = profile_fact(profiles, profiles.for_cpu(hw.cpu), "gpu_cores", hw)
    extra = ", ".join(x for x in (gpu.generation, f"up to {gpu.max_mhz} MHz" if gpu.max_mhz else None) if x)
    return result(cid, "Graphics cores", Status.INFO,
                  measured=f"{gpu.cores} cores" + (f" ({extra})" if extra else ""),
                  expected=(" or ".join(map(str, sold.value)) + " cores") if sold else None,
                  source=sold.source if sold else None, note=note,
                  why="How many graphics cores are switched on in this chip"
                      + (", beside the versions its maker sells." if sold else "."))


def checks(hw, profiles, confirmed):
    if not hw.gpus:
        return [result(cid, title, Status.NA, why="No graphics card found.")
                for cid, title in (("gpu.pcie_link", "Graphics card PCIe link"),
                                   ("gpu.rebar", "Resizable BAR"),
                                   ("gpu.power_limit", "Graphics card power limit"))]
    out = []
    for gpu, ids, tb in ordered(hw):
        if not built_in(gpu):
            out += [_pcie(ids[0], gpu), _rebar(ids[1], gpu, hw, profiles), _power(ids[2], gpu)]
        for cid in ids[:-1] if built_in(gpu) else ():
            if cid.startswith("gpu.cores"):
                out.append(_cores(cid, gpu, hw, profiles))
            elif cid.startswith("gpu.clock"):
                out.append(_clock(cid, gpu))
            else:
                out.append(_memory_channels(cid, gpu, hw, profiles))
        out.append(_driver(ids[-1], gpu))
        if tb is not None:
            out.append(_thunderbolt(tb, gpu))
    return out
