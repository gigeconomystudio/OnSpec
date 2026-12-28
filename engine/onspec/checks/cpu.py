# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""CPU power management: boost, the frequency driver, and idle states."""
from onspec.checks.base import Status, board_fix, gauge, join_notes, profile_fact, result, smu_unread

RYZEN_FAMILY = 23
SOCKET_POWER = 1.35         # AMD desktop sockets allow 1.35 times the chip's TDP: 105 W gives 142 W
SMALLEST_DESKTOP_TDP_W = 65
UNLIMITED_W = 1000          # boards write 1000 W, 4095 W or similar to mean "no limit"
ZEN3_FAMILY = 25   # Zen 3 and later always support CPPC; older parts only when firmware exposes it


def _boost(hw, profiles):
    title = "CPU boost is on"
    if hw.cpu.boost is None:
        return result("cpu.boost", title, Status.NA, why="Boost state is not exposed here.")
    if hw.cpu.boost:
        return result("cpu.boost", title, Status.PASS, measured="on", expected="on",
                      why="The CPU can reach its rated boost clocks.")
    if hw.cpu.vendor == "GenuineIntel":
        generic = ("Turn Intel Turbo Boost back on: echo 0 | sudo tee /sys/devices/system/cpu/intel_pstate/no_turbo "
                   "(something on this computer may have turned it off), or enable Turbo Boost in the BIOS.")
        fix = board_fix(hw, profiles, "turbo", generic)
    else:
        fix = board_fix(hw, profiles, "cpb", "Enable Core Performance Boost in the BIOS.")
    return result("cpu.boost", title, Status.WARN, measured="off", expected="on",
                  why="With boost off the CPU never reaches its rated clocks.", fix=fix)


def _driver(hw, profiles):
    title = "CPU uses its modern frequency driver"
    driver = hw.cpu.freq_driver
    cpu = hw.cpu
    amd_cppc = "cppc" in cpu.flags or cpu.acpi_cppc or (cpu.family or 0) >= ZEN3_FAMILY
    if cpu.vendor == "AuthenticAMD" and amd_cppc:
        want, fix_id, generic = "amd-pstate", "cppc", "Enable CPPC in the BIOS (AMD CBS)."
    elif hw.cpu.vendor == "GenuineIntel":
        want, fix_id, generic = "intel_pstate", "hwp", "Enable Intel Speed Shift (HWP) in the BIOS."
    else:
        return result("cpu.freq_driver", title, Status.NA, measured=driver,
                      why="Only judged on Ryzen and Intel processors." if driver else
                      "No modern driver applies to this CPU.")
    if driver and driver.startswith(want):
        return result("cpu.freq_driver", title, Status.PASS, measured=driver, expected=want,
                      why="The CPU picks its own clocks quickly and efficiently.")
    return result("cpu.freq_driver", title, Status.WARN, measured=driver or "none", expected=want,
                  why="The older driver reacts slower and can cost performance.",
                  fix=board_fix(hw, profiles, fix_id, generic))


def _cstates(hw, profiles):
    title = "CPU deep idle states available"
    states = hw.cpu.cstates
    if not states:
        return result("cpu.cstates", title, Status.NA, why="Idle states are not exposed here.")
    measured = " ".join(states)
    arm = "WFI" in states             # ARM's lightest idle state, as C1 is x86's
    if any(s not in ("POLL", "C1", "WFI") for s in states):
        return result("cpu.cstates", title, Status.PASS, measured=measured,
                      expected="deeper than WFI" if arm else "C2 or deeper",
                      why="Idle cores can sleep, leaving power and heat headroom for boost.")
    return result("cpu.cstates", title, Status.WARN, measured=measured, expected="C2 or deeper",
                  why="Without deep idle states, idle cores waste the headroom boost needs.",
                  fix=board_fix(hw, profiles, "cstates", "Enable Global C-State Control in the BIOS."))


def _power_limits(hw, profiles):
    cid, title = "cpu.power_limits", "CPU runs at its factory power limits"
    cpu, limits = hw.cpu, hw.cpu_limits
    if cpu.vendor == "GenuineIntel":
        return _intel_power(cid, title, hw, profiles)
    if (cpu.vendor != "AuthenticAMD" or (cpu.family or 0) < RYZEN_FAMILY or "hypervisor" in cpu.flags
            or hw.platform.laptop):
        return result(cid, title, Status.NA, why="Only judged on Ryzen and Intel computers; "
                                                 "laptop makers set their own limits.")
    if limits is None:
        return smu_unread(cid, title, hw, "The CPU's power limit can only be read through the SMU.")
    measured = f"{limits.power_w} W"
    # A profile gives the factory limit where the desktop rule (1.35 times the TDP the chip reports)
    # doesn't hold: workstation sockets allow the TDP itself, and some chips report a wrong TDP.
    rated, _note = profile_fact(profiles, profiles.for_cpu(cpu), "power_limit_w", hw)
    if rated is not None:
        factory, expected, sold = int(rated.value), f"{int(rated.value)} W max", f"up to {int(rated.value)} W"
    elif limits.tdp_w is None or limits.tdp_w < SMALLEST_DESKTOP_TDP_W:
        return result(cid, title, Status.INFO, measured=measured,
                      why="OnSpec doesn't know the factory limit of this kind of CPU.")
    else:
        factory = round(limits.tdp_w * SOCKET_POWER)
        expected = f"{factory} W max, {limits.tdp_w} W rated"
        sold = f"at {limits.tdp_w} W and may draw up to {factory} W"
    kw = dict(measured=measured, expected=expected, gauge=gauge(limits.power_w, factory, limit=True),
              source=rated.source if rated is not None else None)
    if limits.power_w > factory * 1.05:
        scalar = (f"The boost scalar is {limits.scalar}; stock is 1." if (limits.scalar or 1) > 1 else None)
        setting = (f"{limits.power_w} W is the board's way of saying no limit; this CPU can't draw that much."
                   if limits.power_w >= UNLIMITED_W else None)
        return result(cid, title, Status.WARN, note=join_notes(setting, scalar),
                      brief=f"{measured}, not {factory}",
                      why=f"This CPU is rated {sold} from the factory. "
                          "The board allows more. "
                          "That is automatic overclocking (PBO): more heat for a little more speed.",
                      fix=board_fix(hw, profiles, "pbo",
                                    "Set Precision Boost Overdrive (PBO) to Disabled in the BIOS."), **kw)
    if limits.power_w < factory * 0.95:
        return result(cid, title, Status.WARN, brief=f"{measured}, not {factory}",
                      why="The power limit is set below the factory value, which costs speed under heavy load.",
                      fix="If you didn't choose an Eco Mode, load the BIOS defaults for the CPU's power limit.", **kw)
    return result(cid, title, Status.PASS, brief=measured,
                  why="The CPU boosts within the limits it was sold with.", **kw)


def _intel_power(cid, title, hw, profiles):
    limits = hw.cpu_limits
    if limits is None:
        return result(cid, title, Status.NA, why="The CPU's power limits are not exposed here.")
    if limits.power_w >= UNLIMITED_W:
        return result(cid, title, Status.WARN, measured="no limit", expected="Intel's limit for this CPU",
                      brief="No power limit",
                      why="The board removed the CPU's power limit: more heat and stress than Intel specifies.",
                      fix=board_fix(hw, profiles, "pbo", "Choose \"Intel Default Settings\" in the BIOS."))
    return result(cid, title, Status.PASS, measured=f"{limits.power_w} W", expected="a limit is set",
                  brief=f"{limits.power_w} W", why="The board keeps a power limit on the CPU.")


def _ghz(mhz):
    return f", up to {mhz / 1000:.2f} GHz" if mhz else ""


def _cores(hw, profiles):
    """What the processor is made of, against what its maker sells."""
    cid, title, cpu = "cpu.cores", "Processor cores", hw.cpu
    if not cpu.cores:
        return result(cid, title, Status.NA, why="The number of cores is not exposed here.")
    sold, note = profile_fact(profiles, profiles.for_cpu(cpu), "cores", hw)
    options = [str(v) for v in sold.value] if sold else []
    if cpu.clusters:
        counts = [n for n, _ in reversed(cpu.clusters)]          # the maker names the fastest kind first
        named = next((o for o in options if [int(w) for w in o.split() if w.isdigit()] == counts), None)
        shape = named or (" + ".join(map(str, counts)) if len(counts) > 1 else None)
        measured = f"{cpu.cores} cores" + (f": {shape}" if shape else "")
    else:
        measured = f"{cpu.cores} cores" + (f", {cpu.threads} threads" if cpu.threads and cpu.threads != cpu.cores else "")
    return result(cid, title, Status.INFO, measured=measured + _ghz(cpu.max_mhz),
                  expected=" or ".join(options) or None, source=sold.source if sold else None, note=note,
                  why="What Linux sees of this processor" + (", beside the versions its maker sells." if options else "."))


def checks(hw, profiles, confirmed):
    return [_cores(hw, profiles), _power_limits(hw, profiles), _boost(hw, profiles), _driver(hw, profiles), _cstates(hw, profiles)]
