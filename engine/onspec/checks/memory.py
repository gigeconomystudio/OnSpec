# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Memory speed against the lower of the CPU's and the kit's ratings, the slots
the sticks are in, FCLK against 1:1 with the memory clock, and swap."""
import re

from onspec.checks.base import NOT_READ, Status, board_fix, gauge, join_notes, profile_fact, result, smu_unread

TITLE = "Memory runs at its rated speed"
FALLBACK = "Rated profile could not be read; using the speed the firmware reports."
FCLK_TOLERANCE_MHZ = 5


def configured_mts(hw):
    speeds = [d.configured_mts for d in hw.dimms if d.configured_mts]
    return min(speeds) if speeds else None


def _kit_rating(hw, profiles):
    """(rating, source, notes) for the installed kit."""
    # Mixed kits can only all run at the slowest module's rating.
    notes, rated, source, unrated = [], [], None, False
    for dimm in hw.dimms:
        profile = profiles.for_dimm(dimm)
        f, note = profile_fact(profiles, profile, "rated_mts", hw) if profile else (None, None)
        if f is not None:
            rated.append(int(f.value))
            source = source or f.source
        else:
            unrated = True
            if note and note not in notes:
                notes.append(note)
    if rated and not unrated:
        return min(rated), source, notes
    xmp = [s.xmp_mts for s in hw.spds if s.xmp_mts]
    if xmp:
        return min(xmp + rated), source if rated else None, notes
    speeds = [d.speed_mts for d in hw.dimms if d.speed_mts]
    if speeds:
        return min(speeds + rated), None, notes + [FALLBACK]
    if rated:
        return min(rated), source, notes
    return None, None, notes


def profile_name(hw):
    """What the board maker calls the kit's rated profile."""
    amd = hw.cpu.vendor == "AuthenticAMD"
    if (hw.board.vendor or "").upper().startswith("ASUS") and amd:
        return "D.O.C.P."
    if amd and any((d.type or "").upper().startswith("DDR5") for d in hw.dimms):
        return "EXPO"
    return "XMP"


def module_type(hw, dimm):
    """The module's type as sold. Firmware tables have no code for LPDDR4X, which is what Apple's M1 uses."""
    return "LPDDR4X" if hw.cpu.vendor == "Apple" and dimm.type == "LPDDR4" else dimm.type


def memory_type(hw):
    """The installed memory's type in a profile key's spelling ("lpddr5"), when all sticks agree."""
    types = {(d.type or "").strip().lower().replace(" ", "") for d in hw.dimms}
    return types.pop() if len(types) == 1 and "" not in types else None


def cpu_memory_limit(hw, profiles):
    """(fact, community note) for the CPU's top memory speed. CPU makers rate each memory type
    differently (Intel 12th gen: DDR4-3200, DDR5-4800, LPDDR5-5200), so a fact for the installed
    type, max_memory_mts_lpddr5, comes before the plain max_memory_mts."""
    cpu_profile = profiles.for_cpu(hw.cpu)
    kind = memory_type(hw)
    if kind:
        f, note = profile_fact(profiles, cpu_profile, f"max_memory_mts_{kind}", hw)
        if f is not None or note is not None:
            return f, note
    return profile_fact(profiles, cpu_profile, "max_memory_mts", hw)


def _fixed_by_maker(hw):
    """Memory whose speed the user can't raise in the firmware: soldered LPDDR, or any laptop's."""
    return hw.platform.laptop or any((d.type or "").upper().startswith("LPDDR") for d in hw.dimms)


def jedec_mts(hw):
    speeds = [s.jedec_mts for s in hw.spds if s.jedec_mts]
    return min(speeds) if speeds else None


def _speed(hw, profiles):
    if not hw.dimms:
        return result("memory.speed", TITLE, Status.NA, why="No memory modules were reported.")
    configured = configured_mts(hw)
    kit, source, notes = _kit_rating(hw, profiles)
    cpu_fact, cpu_note = cpu_memory_limit(hw, profiles)
    cpu = int(cpu_fact.value) if cpu_fact else None
    notes.append(cpu_note)
    if configured is None and kit is None and all(d.in_chip for d in hw.dimms):
        maker = hw.cpu.vendor or "the maker"
        return result("memory.speed", "Memory speed", Status.INFO, measured=f"Set by {maker}",
                      why=f"The memory is built in to the processor's package and runs at the speed {maker} set. "
                          "There is nothing to turn on or adjust.",
                      note="This computer doesn't report the speed, so OnSpec can't show it.")
    if configured is None or kit is None:
        return result("memory.speed", TITLE, Status.CANT_VERIFY,
                      measured=f"{configured} MT/s" if configured else NOT_READ,
                      why="The memory speed or its rating could not be read.",
                      note=join_notes(*notes))
    lower = min(kit, cpu) if cpu else kit
    kw = dict(measured=f"{configured} MT/s", source=source, brief=f"{configured} MT/s",
              gauge=gauge(configured, kit))
    jedec = jedec_mts(hw)
    factory = jedec is not None and kit > jedec   # rated profile above JEDEC: a factory overclock
    name = profile_name(hw)
    if factory and configured == kit:
        kw["measured"] = f"{configured} MT/s ({name} factory overclock)"
    rated_why = (f"Your RAM runs its factory overclock profile ({name}, rated {kit} MT/s; JEDEC default "
                 f"{jedec} MT/s). OnSpec counts this as on spec." if factory
                 else "Your RAM runs at its rated speed.")
    if configured < lower and source is None and not hw.spds and _fixed_by_maker(hw):
        # Only the firmware's "up to" speed is known, the CPU's limit for this memory isn't, and
        # there is no rated profile to switch on: soldered memory and most laptops run what the maker set.
        soldered = any((d.type or "").upper().startswith("LPDDR") for d in hw.dimms)
        why = ("The memory is soldered to the board and runs at the speed the computer's maker set."
               if soldered else "Laptops run memory at the speed their maker set; there is no profile to turn on.")
        if cpu is None:
            return result("memory.speed", TITLE, Status.INFO, measured=f"{configured} MT/s",
                          brief=f"{configured} MT/s", why=why,
                          note=join_notes(f"The firmware says the chips can run up to {kit} MT/s. OnSpec doesn't "
                                          "know this CPU's memory limit yet, which often sets a lower speed.",
                                          cpu_note))
        # Below both the CPU's limit and the chips' speed, with no setting to raise it: say what each allows.
        kind = (memory_type(hw) or "this memory").upper()
        return result("memory.speed", TITLE, Status.INFO, measured=f"{configured} MT/s",
                      expected=f"up to {lower} MT/s", brief=f"{configured} MT/s", why=why,
                      source=cpu_fact.source, gauge=gauge(configured, lower),
                      note=f"The CPU runs {kind} up to {cpu} MT/s and the chips up to {kit} MT/s; this computer "
                           f"runs them at {configured} MT/s. Only a firmware update from its maker could change that.")
    if configured < lower:
        if factory and configured <= jedec:
            why = (f"Your RAM runs at its JEDEC default. Its factory overclock profile ({name}, rated "
                   f"{kit} MT/s) is available and counts as on spec; turn it on to get the speed you paid for.")
        else:
            why = "Your RAM runs below its rated speed, leaving rated performance unused."
        kw["brief"] = f"{configured}, not {kit}"
        return result("memory.speed", TITLE, Status.WARN,
                      expected=f"up to {kit} MT/s" if kit > lower else f"{lower} MT/s", why=why,
                      fix=board_fix(hw, profiles, "docp",
                                    f"Enable the memory's rated profile ({name}) in the BIOS or UEFI setup. "
                                    "It is the kit's own rating, not an overclock."),
                      note=join_notes(*notes), **kw)
    if configured <= lower:
        if cpu is not None and cpu < kit:
            # The CPU, not the memory, sets the speed: judge against the CPU's limit.
            kind = (memory_type(hw) or "this memory").upper()
            rated_why = (f"Your RAM runs at the CPU's top speed for {kind} ({cpu} MT/s). The memory itself "
                         f"is rated up to {kit} MT/s, but this CPU can't run it faster.")
            kw.update(source=cpu_fact.source, gauge=gauge(configured, cpu))
            notes = [n for n in notes if n != FALLBACK]
        return result("memory.speed", TITLE, Status.PASS, expected=f"{lower} MT/s",
                      why=rated_why, note=join_notes(*notes), **kw)
    if configured <= kit:
        note = (f"Above the CPU's guaranteed memory speed ({cpu} MT/s), within the kit's "
                f"rating ({kit} MT/s). If the computer crashes or freezes, try the CPU's guaranteed speed first.")
        return result("memory.speed", TITLE, Status.PASS, expected=f"up to {kit} MT/s",
                      why=rated_why, note=join_notes(note, *notes), **kw)
    return result("memory.speed", TITLE, Status.INFO, expected=f"up to {kit} MT/s",
                  why="Running above the kit's rating: that is an overclock, which OnSpec does not judge.",
                  note=join_notes(*notes), **kw)


def _fclk(hw, profiles):
    title = "Infinity Fabric clock matches memory (1:1)"
    cpu_profile = profiles.for_cpu(hw.cpu)
    f, note = profile_fact(profiles, cpu_profile, "fclk_1to1_max_mts", hw)
    fallback = False
    if f is None and note is not None:
        # Owner decision 2026-12-18: until the 1:1 limit is confirmed, judge FCLK
        # up to the CPU's official memory speed, which runs 1:1.
        f, _ = profile_fact(profiles, cpu_profile, "max_memory_mts", hw)
        fallback = f is not None
    if f is None:
        return result("memory.fclk", title, Status.NA, note=note,
                      why="This CPU has no FCLK rule in its profile.")
    configured = configured_mts(hw)
    if hw.fclk_mhz is not None and configured is None:
        return result("memory.fclk", title, Status.CANT_VERIFY, measured=f"{hw.fclk_mhz} MHz",
                      why="The memory speed could not be read, so FCLK can't be compared with it.")
    if hw.fclk_mhz is None:
        return smu_unread("memory.fclk", title, hw, "FCLK can only be read through the SMU.")
    if configured > int(f.value):
        return result("memory.fclk", title, Status.INFO, measured=f"{hw.fclk_mhz} MHz",
                      why=(f"Memory runs above {f.value} MT/s, above the speed OnSpec can judge yet "
                           "for this CPU; the FCLK ratio is not judged there." if fallback else
                           f"Memory runs above {f.value} MT/s, past this CPU's 1:1 range; "
                           "the FCLK ratio is not judged there."), source=f.source, note=note,
                      gauge=gauge(hw.fclk_mhz, configured // 2))
    expected = configured // 2
    kw = dict(measured=f"{hw.fclk_mhz} MHz", expected=f"{expected} MHz", source=f.source, note=note,
              gauge=gauge(hw.fclk_mhz, expected))
    if abs(hw.fclk_mhz - expected) <= FCLK_TOLERANCE_MHZ:
        return result("memory.fclk", title, Status.PASS,
                      why="FCLK runs at half the memory transfer rate, the fastest pairing.", **kw)
    return result("memory.fclk", title, Status.WARN,
                  why="FCLK out of step with memory adds latency.",
                  fix=board_fix(hw, profiles, "fclk",
                                "Set FCLK to half the memory transfer rate in the BIOS."), **kw)


def _channel(dimm):
    """Which memory channel a stick sits in, from the slot names boards use:
    "DIMM_A2", "ChannelA-DIMM1", or "DIMM 1" in bank "P0 CHANNEL A"."""
    text = f"{dimm.locator or ''} {dimm.bank or ''}"
    controller = re.search(r"Controller(\d+)", text, re.I)
    m = re.search(r"CHANNEL[ _-]?([A-P])", text, re.I) or re.search(r"\bDIMM[ _-]?([A-P])\d*\b", text, re.I)
    return (controller[1] if controller else "", m[1].upper()) if m else None


def _slots(hw, profiles):
    cid, title = "memory.slots", "Memory in the right slots"
    dimms = hw.dimms
    if not dimms or any((d.type or "").upper().startswith("LPDDR") for d in dimms):
        return result(cid, title, Status.NA, why="Only judged for memory in slots.")
    if len(dimms) == 1:
        return result(cid, title, Status.INFO, measured="1 stick",
                      why="One stick uses one memory channel.",
                      note="A second matching stick would double the memory's bandwidth.")
    channels = {_channel(d) for d in dimms}
    if None in channels:
        return result(cid, title, Status.INFO, measured=f"{len(dimms)} sticks",
                      why="This board doesn't say which slots share a channel, so OnSpec can't judge it.")
    n = len(channels)
    measured = f"{len(dimms)} sticks, {n} channel{'s' if n > 1 else ''}"
    if n == 1:
        return result(cid, title, Status.WARN, measured=measured, expected="2 channels", brief="Wrong slots",
                      why="The sticks share one channel, which halves the memory's bandwidth.",
                      fix="Turn the computer off and move one stick: boards usually want two sticks in "
                          "slots A2 and B2. The motherboard manual shows which.")
    cpu_profile = profiles.for_cpu(hw.cpu)
    rated, _note = profile_fact(profiles, cpu_profile, "memory_channels", hw)
    carries = _gb_per_s(n, configured_mts(hw))
    if rated is None:
        return result(cid, title, Status.PASS, measured=measured, expected="2 or more channels",
                      why="The CPU can read several sticks at once.",
                      note=f"The memory can carry up to {carries} GB/s." if carries else None)
    want = int(rated.value)
    fastest, _note = profile_fact(profiles, cpu_profile, "max_memory_mts", hw)
    most = _gb_per_s(want, int(fastest.value)) if fastest is not None else None
    if carries and most:
        return _bandwidth(cid, dimms, n, want, configured_mts(hw), int(fastest.value), carries, most, rated.source)
    share = round(100 * n / want)
    kw = dict(measured=measured, expected=f"{want} channels", source=rated.source)
    if n >= want:
        return result(cid, title, Status.PASS, why=f"Every one of this CPU's {want} memory channels has a stick.", **kw)
    why = (f"This CPU has {want} memory channels and reads them all at once. With {n} in use, "
           f"the memory moves about {share}% of the data it could.")
    return result(cid, title, Status.WARN, brief=f"{n} of {want} channels", why=why,
                  fix=_fill(dimms, want), **kw)


def _fill(dimms, want):
    if len(dimms) >= want:
        return (f"Turn the computer off and move the sticks so each of the {want} channels has one. "
                "The motherboard manual shows which slots.")
    return (f"The rated memory speed needs a stick in every channel: {want - len(dimms)} more, matching "
            "the ones installed. The motherboard manual shows which slots.")


def _bandwidth(cid, dimms, n, want, mts, rated_mts, carries, most, source):
    """How much data the memory can move a second against what the processor is rated for: the owner
    reads the speed they get, the speed they could have, and what closes the gap."""
    title = "Memory bandwidth"
    share = round(100 * carries / most)
    kw = dict(measured=f"{carries} GB/s ({n} of {want} channels at {mts} MT/s)",
              expected=f"{most} GB/s ({want} channels at {rated_mts} MT/s)", source=source,
              gauge=gauge(carries, most))
    slower = (f"The rest of the way to {most} GB/s is the memory's speed: this CPU is rated for "
              f"{rated_mts} MT/s memory, and this memory runs at {mts}.") if mts < rated_mts else None
    if n >= want:
        return result(cid, title, Status.PASS, note=slower,
                      why=f"Every one of this CPU's {want} memory channels has a stick, so it reads them all at once.", **kw)
    filled = _gb_per_s(want, mts)
    if len(dimms) >= want:
        fix = (f"Turn the computer off and move the sticks so each of the {want} channels has one: that gives "
               f"{filled} GB/s. The motherboard manual shows which slots.")
    else:
        fix = (f"A stick in each of the {want} channels ({want - len(dimms)} more, matching the ones installed) "
               f"gives {filled} GB/s. The motherboard manual shows which slots.")
    if slower:
        fix += f" The full {most} GB/s also needs {rated_mts} MT/s memory."
    return result(cid, title, Status.WARN, brief=f"{share}% of rated memory bandwidth", fix=fix,
                  why=f"This CPU reads {want} memory channels at once and is rated for {most} GB/s. With {n} filled "
                      f"at {mts} MT/s the memory can carry {carries} GB/s, about {share}% of that. Work that moves "
                      "large amounts of data (large models, simulation, rendering) runs slower for it; "
                      "light work won't show it.", **kw)


def _gb_per_s(channels, mts):
    """The most the memory can carry: each channel moves 8 bytes a transfer."""
    return round(channels * mts * 8 / 1000, 1) if channels and mts else None


def _swap(hw):
    kb = hw.platform.swap_total_kb
    if kb is None:
        measured = NOT_READ
    elif kb == 0:
        measured = "none"
    else:
        measured = f"{kb / 1048576:.0f} GB swap"
    return result("memory.swap", "Swap", Status.INFO, measured=measured,
                  why="Swap is a personal choice; shown for reference.")


def rated_parts(hw, profiles):
    """What the memory is rated for, a piece each: its speed, timings and voltage; those not known left out."""
    kit, _, _ = _kit_rating(hw, profiles)
    spd = next((s for s in hw.spds if s.timings), None)
    rated = [f"{kit} MT/s" if kit else None, spd and spd.timings, spd and spd.volts and f"{spd.volts:.2f} V"]
    return [x for x in rated if x]


def _installed(hw, profiles):
    """The memory itself: maker, size, serial numbers, and the speed and timings it is rated for."""
    cid, title, dimms = "memory.modules", "Installed memory", hw.dimms
    if not any(d.size_bytes for d in dimms):
        return result(cid, title, Status.NA, why="The memory's size and maker were not reported.")
    total = f"{sum(d.size_bytes or 0 for d in dimms) // 2**30} GB"
    maker = " / ".join(dict.fromkeys(d.manufacturer for d in dimms if d.manufacturer))
    kinds = " / ".join(dict.fromkeys(module_type(hw, d) for d in dimms if d.type))
    serials = [d.serial for d in dimms if d.serial]
    measured = " ".join(x for x in (maker, kinds, total) if x)
    if serials:
        measured += f", serial {' / '.join(serials)}"
    if all(d.in_chip for d in dimms):
        rate, note = profile_fact(profiles, profiles.for_cpu(hw.cpu), "memory_gbps", hw)
        return result(cid, title, Status.INFO, measured=measured, note=note, source=rate.source if rate else None,
                      expected=(" or ".join(map(str, rate.value)) + " GB/s") if rate else None,
                      why="The memory is built in to the processor's package, shared by the processor and the graphics.")
    kit, source, _ = _kit_rating(hw, profiles)
    spd = next((s for s in hw.spds if s.timings), None)
    return result(cid, title, Status.INFO, measured=measured, source=source,
                  expected=", ".join(rated_parts(hw, profiles)) or None,
                  why="The memory in this computer" + (", and the speed, timings (CL-tRCD-tRP-tRAS) and voltage "
                                                       "it is rated for." if spd else "."),
                  note=("Serial numbers are shown only on this computer: OnSpec never shares them." if serials else
                        "This computer's firmware doesn't report the memory's serial numbers."))


def checks(hw, profiles, confirmed):
    out = [_installed(hw, profiles), _speed(hw, profiles), _slots(hw, profiles)]
    if hw.cpu.vendor == "AuthenticAMD":     # Infinity Fabric is AMD's; other CPUs have no such clock
        out.append(_fclk(hw, profiles))
    return out + [_swap(hw)]
