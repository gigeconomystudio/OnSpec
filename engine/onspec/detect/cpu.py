# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""CPU, motherboard and platform detection."""
import json
import re

from onspec.model import Board, Cpu, CpuLimits, Platform

CPU = "/sys/devices/system/cpu"
DMI = "/sys/class/dmi/id"


def _strip(text):
    if text is None:
        return None
    text = text.strip()
    return text or None


def _int(text):
    try:
        return int(text.strip())
    except (AttributeError, ValueError):
        return None


def _cpuinfo_first_block(probe):
    text = probe.read("/proc/cpuinfo") or ""
    fields = {}
    for line in text.split("\n\n")[0].splitlines():
        key, sep, value = line.partition(":")
        if sep:
            fields.setdefault(key.strip(), value.strip())
    return fields


# ARM processors name their maker by number (/proc/cpuinfo's "CPU implementer").
ARM_MAKERS = {0x41: "ARM", 0x51: "Qualcomm", 0x61: "Apple"}


def _arm_maker(info):
    try:
        return ARM_MAKERS.get(int(info.get("CPU implementer", ""), 16))
    except ValueError:
        return None


def _arm_number(info, field, base):
    try:
        return int(info.get(field, ""), base)
    except ValueError:
        return None


def _apple_soc(probe):
    """An Apple chip's number from the device tree ("apple,t8103" is 0x8103), or None."""
    text = (probe.read("/sys/firmware/devicetree/base/compatible") or "").replace("\0", "\n")
    m = re.search(r"^apple,t([0-9a-f]{4})$", text, re.M)
    return int(m[1], 16) if m else None


def _arm_clusters(probe):
    """[(cores, top MHz)] per kind of core, slowest first. Cores are one kind when their part numbers match."""
    kinds = {}
    for block in (probe.read("/proc/cpuinfo") or "").split("\n\n"):
        number, part = re.search(r"^processor\s*: (\d+)", block, re.M), re.search(r"^CPU part\s*: (\S+)", block, re.M)
        if number and part:
            kinds.setdefault(part[1], []).append(_int(number[1]))
    out = []
    for cpus in kinds.values():
        khz = _int(probe.read(f"{CPU}/cpu{cpus[0]}/cpufreq/cpuinfo_max_freq"))
        out.append((len(cpus), khz // 1000 if khz else None))
    return sorted(out, key=lambda c: c[1] or 0)


def detect_cpu(probe):
    info = _cpuinfo_first_block(probe)
    arm = _arm_maker(info) is not None
    boost = {"1": True, "0": False}.get(_strip(probe.read(f"{CPU}/cpufreq/boost")))
    if boost is None:       # intel_pstate has no cpufreq/boost; its no_turbo says the opposite
        boost = {"0": True, "1": False}.get(_strip(probe.read(f"{CPU}/intel_pstate/no_turbo")))
    clusters = _arm_clusters(probe) if arm else []
    khz = _int(probe.read(f"{CPU}/cpu0/cpufreq/cpuinfo_max_freq"))
    states = []
    for path in probe.glob(f"{CPU}/cpu0/cpuidle/state*/name"):
        m = re.search(r"/state(\d+)/name$", path)
        name = _strip(probe.read(path))
        if m and name:
            states.append((int(m[1]), name))
    return Cpu(
        vendor=info.get("vendor_id") or _arm_maker(info),
        # An ARM processor's counterparts: its architecture (8) and its first core's part number.
        family=_arm_number(info, "CPU architecture", 10) if arm else _int(info.get("cpu family")),
        model=_arm_number(info, "CPU part", 16) if arm else _int(info.get("model")),
        name=info.get("model name"),
        microcode=info.get("microcode"),
        flags=frozenset(info.get("flags", "").split()),
        freq_driver=_strip(probe.read(f"{CPU}/cpu0/cpufreq/scaling_driver")),
        boost=boost,
        cstates=[name for _, name in sorted(states)],
        acpi_cppc=probe.exists(f"{CPU}/cpu0/acpi_cppc"),
        soc=_apple_soc(probe) if _arm_maker(info) == "Apple" else None,
        cores=sum(n for n, _ in clusters) if clusters else _int(info.get("cpu cores")),
        threads=None if clusters else _int(info.get("siblings")),
        clusters=clusters,
        max_mhz=max((mhz or 0 for _, mhz in clusters), default=0) or (khz // 1000 if khz else None),
    )


def _watts(value):
    ok = isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0
    return round(value) if ok else None


def _intel_limits(probe):
    """The larger of the long and short power limits the board set (kernel RAPL)."""
    limits = []
    for path in probe.glob("/sys/class/powercap/intel-rapl:0/constraint_*_name"):
        if _strip(probe.read(path)) in ("long_term", "short_term"):
            microwatts = _int(probe.read(path.replace("_name", "_power_limit_uw")))
            if microwatts:
                limits.append(microwatts / 1e6)
    return CpuLimits(power_w=round(max(limits))) if limits else None


def detect_cpu_limits(probe, cpu):
    if cpu.vendor == "GenuineIntel":
        return _intel_limits(probe)
    if cpu.vendor != "AuthenticAMD":
        return None
    try:
        return amd_limits(json.loads(probe.run("zensmu-limits") or ""))
    except ValueError:
        return None


def amd_limits(data):
    """ZenSMU's "pbo get" answer as limits; None when it holds no power limit."""
    try:
        status = data.get("status") or {}
        power = _watts(data["active_limits"]["ppt_w"])
        tdp, scalar = (status.get("fused") or {}).get("tdp_w"), status.get("scalar")
    except (AttributeError, KeyError, TypeError, ValueError):
        return None
    return CpuLimits(power_w=power, tdp_w=_watts(tdp), scalar=_watts(scalar)) if power else None


def _product(probe):
    """An ARM computer's own name, from its device tree: "Apple MacBook Air (M1, 2020)" where the
    board's name is the maker's code for it (J313). The maker's name isn't said twice."""
    text = (probe.read("/sys/firmware/devicetree/base/model") or "").strip("\x00 \n")
    if not text or not text.isprintable() or len(text) > 80:
        return None
    vendor = (_strip(probe.read(f"{DMI}/board_vendor")) or "").split()
    if vendor and text.startswith(vendor[0] + " "):
        text = text[len(vendor[0]) + 1:]
    return text or None


FILLER = {"to be filled by o.e.m.", "system product name", "system version", "default string",
          "not applicable", "none", ""}
# what a board maker leaves where a name should be, in the many spellings firmware has for it
_FILLER = re.compile(r"unknown|o\.e\.m|default|invalid|type\d|\bsku\b|not (specified|applicable|available)|"
                     r"system (product|version|name)|^n/?a$|^x\.x", re.I)
_NAME_WORD = re.compile(r"[A-Za-z]{3}")


def _family(probe):
    """A laptop's sold name, "ThinkPad X1 Carbon Gen 10"; never the filler a board maker left in its place.
    The version field holds the name on some laptops and a revision ("1.0", "-CF") on most boards, so it
    counts only when it reads as a name: two words or more, and not a revision."""
    for name in ("product_family", "product_version"):
        text = _strip(probe.read(f"{DMI}/{name}")) or ""
        if (text.lower() in FILLER or _FILLER.search(text) or not text.isprintable() or len(text) > 80
                or not _NAME_WORD.search(text)):
            continue
        if name == "product_version" and (len(text.split()) < 2 or text.lower().startswith("rev")):
            continue
        return text
    return None


def _machine(probe):
    """The computer's model number as its firmware gives it, never a placeholder: a maker's machine
    type is its first four characters, and a consumer laptop's board name is a code of its own."""
    text = _strip(probe.read(f"{DMI}/product_name")) or ""
    if text.lower() in FILLER or _FILLER.search(text) or not text.isprintable() or len(text) > 40:
        return None
    return text


def _sku(probe):
    """The firmware's system code, never a placeholder ("SKU", "Default string")."""
    text = _strip(probe.read(f"{DMI}/product_sku")) or ""
    if text.lower() in FILLER or text.lower() == "sku" or _FILLER.search(text) or not text.isprintable() \
            or not 0 < len(text) <= 40:
        return None
    return text


def detect_board(probe):
    return Board(
        vendor=_strip(probe.read(f"{DMI}/board_vendor")),
        name=_strip(probe.read(f"{DMI}/board_name")),
        product=_product(probe),
        family=_family(probe),
        machine=_machine(probe),
        sku=_sku(probe),
        bios_version=_strip(probe.read(f"{DMI}/bios_version")),
        bios_date=_strip(probe.read(f"{DMI}/bios_date")),
    )


def _meminfo(probe, key):
    m = re.search(rf"^{key}:\s+(\d+)\s*kB", probe.read("/proc/meminfo") or "", re.M)
    return int(m[1]) if m else None


def detect_platform(probe):
    secure_boot = None
    sb_files = probe.glob("/sys/firmware/efi/efivars/SecureBoot-*")
    if len(sb_files) == 1:
        data = probe.read_bytes(sb_files[0])
        if data is not None and len(data) >= 5:
            secure_boot = data[4] == 1
    return Platform(
        uefi=probe.exists("/sys/firmware/efi") if probe.exists("/sys/firmware") else None,
        secure_boot=secure_boot,
        tpm_version=_int(probe.read("/sys/class/tpm/tpm0/tpm_version_major")),
        kvm=probe.exists("/dev/kvm"),
        iommu=bool(probe.glob("/sys/class/iommu/*")),
        mem_total_kb=_meminfo(probe, "MemTotal"),
        swap_total_kb=_meminfo(probe, "SwapTotal"),
        kernel=_strip(probe.read("/proc/sys/kernel/osrelease")),
        boot_id=_strip(probe.read("/proc/sys/kernel/random/boot_id")),
        chassis_type=_int(probe.read(f"{DMI}/chassis_type")),
        old_microcode={"Not affected": False, "Vulnerable": True}.get(
            _strip(probe.read(f"{CPU}/vulnerabilities/old_microcode"))),
    )
