# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The settings the per-boot change log compares.

Only values that stay put: no clock speeds, temperatures or fan speeds. One
that could not be read is left out, so it never looks like a change."""
from collections import Counter
from dataclasses import dataclass

from onspec.checks.gpu import thunderbolt_id, thunderbolt_link


@dataclass
class Value:
    label: str
    value: str
    check: str | None = None    # the id of the result this value explains
    update: bool = False        # BIOS, kernel or driver: a likely cause of other changes


def _on_off(flag):
    return None if flag is None else ("on" if flag else "off")


def _numbered(parts, name):
    """(part, "name#1") for each part, so that identical parts stay apart."""
    seen = Counter()
    for part in parts:
        text = name(part)
        if text:
            seen[text] += 1
            yield part, text, f"{text}#{seen[text]}"


def _memory(hw, add):
    speeds = sorted({d.configured_mts for d in hw.dimms if d.configured_mts})
    add("memory.speed", "Memory speed", " / ".join(map(str, speeds)) + " MT/s" if speeds else None,
        check="memory.speed")
    modules = Counter((d.size_bytes, d.part_number) for d in hw.dimms if d.size_bytes)
    add("memory.modules", "Memory", ", ".join(
        f"{n} × {size // 2**30} GB {part or ''}".strip() for (size, part), n in modules.items()) or None)


def _system(hw, add):
    cpu, limits, system = hw.cpu, hw.cpu_limits, hw.platform
    add("cpu.name", "Processor", cpu.name)
    add("cpu.power", "CPU power limit", f"{limits.power_w} W" if limits and limits.power_w else None,
        check="cpu.power_limits")
    add("cpu.boost", "CPU boost", _on_off(cpu.boost), check="cpu.boost")
    add("cpu.driver", "CPU frequency driver", cpu.freq_driver, check="cpu.freq_driver")
    add("cpu.microcode", "CPU microcode", cpu.microcode)
    add("board", "Motherboard", hw.board.shown)
    add("bios", "BIOS", hw.board.bios_version, update=True)
    add("kernel", "Kernel", system.kernel, update=True)
    add("platform.secure_boot", "Secure Boot", _on_off(system.secure_boot))
    add("platform.tpm", "TPM", str(system.tpm_version) if system.tpm_version else None)
    add("platform.virtualization", "CPU virtualization", _on_off(system.kvm))
    add("platform.iommu", "IOMMU", _on_off(system.iommu))


def _gpu_link(gpu):
    width = gpu.link.cur_width
    if not width:
        return None
    # Only NVIDIA tells the link's top speed; the current one drops at idle.
    return f"PCIe {gpu.nv_gen_max}.0 ×{width}" if gpu.nv_gen_max else f"×{width}"


def _gpus(hw, add):
    def name(gpu):
        return gpu.name or (f"{gpu.vendor_id}:{gpu.device_id}" if gpu.vendor_id and gpu.device_id else None)
    for gpu, text, part in _numbered(hw.gpus, name):
        key, suffix = f"gpu:{part}", f":{gpu.bus_id}" if len(hw.gpus) > 1 else ""
        add(f"part:{key}", "Graphics card", text)
        add(f"{key}:driver", "Graphics driver", gpu.driver_version, update=True)
        add(f"{key}:vbios", "Graphics card BIOS", gpu.vbios)
        add(f"{key}:rebar", "Resizable BAR", _on_off(None if gpu.bar_max_mib is None else gpu.bar_max_mib > 256),
            check=f"gpu.rebar{suffix}")
        add(f"{key}:link", "Graphics card PCIe link", _gpu_link(gpu), check=f"gpu.pcie_link{suffix}")
        add(f"{key}:power", "Graphics card power limit",
            f"{gpu.power_limit_w:.0f} W" if gpu.power_limit_w else None, check=f"gpu.power_limit{suffix}")


def _thunderbolt(hw, add):
    for tb, text, part in _numbered(hw.thunderbolt, lambda t: t.label):
        key = f"thunderbolt:{part}"
        add(f"part:{key}", "Thunderbolt device", text)
        add(f"{key}:link", f"{text}: link", thunderbolt_link(tb) if tb.gbps else None, check=thunderbolt_id(tb))


def _drives(hw, add):
    for drive, text, part in _numbered(hw.drives, lambda d: d.model):
        key, link = f"storage:{part}", drive.link
        add(f"part:{key}", "Drive", text)
        add(f"{key}:firmware", f"{text}: firmware", drive.firmware, check=f"firmware.storage:{drive.name}")
        add(f"{key}:link", f"{text}: PCIe link",
            f"PCIe {link.cur_gen}.0 ×{link.cur_width}" if link and link.cur_gen and link.cur_width else None,
            check=f"storage.link:{drive.name}")


def _displays(hw, add):
    for display, text, part in _numbered(hw.displays, lambda d: d.model):
        key = f"display:{part}"
        add(f"part:{key}", "Monitor", text)
        add(f"{key}:mode", f"{text}: mode", f"{display.width}×{display.height} at {display.refresh_hz:.0f} Hz"
            if display.width and display.height and display.refresh_hz else None)
        add(f"{key}:connection", f"{text}: connection", display.connector)


def stable_values(hw):
    values = {}

    def add(key, label, value, **kw):
        if value:
            values[key] = Value(label, value, **kw)
    for group in (_memory, _system, _gpus, _thunderbolt, _drives, _displays):
        group(hw, add)
    kinds = {"wifi": "Wi-Fi", "wired": "Wired", "wwan": "Mobile broadband"}
    add("network", "Network in use", ", ".join(
        f"{kinds.get(n.kind, n.kind)} ({n.name})" for n in sorted(hw.nics, key=lambda n: n.name) if n.in_use))
    return values
