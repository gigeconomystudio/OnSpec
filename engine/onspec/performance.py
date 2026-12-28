# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Whether a part runs at its rating. Each performance check carries a judgement beside its
status: "met", "below", "unread" (not read yet), "unused" (the part isn't in use), or none when
there is no rating to compare with. A status never changes for it: history and shares rest on those.
Firmware is not performance: a current version doesn't say a part runs right."""
from onspec.model import Status

ROWS = ("memory.speed", "memory.slots", "memory.fclk",
        "cpu.power_limits", "cpu.boost", "cpu.cstates", "cpu.freq_driver",
        "gpu.pcie_link", "gpu.rebar", "gpu.power_limit", "gpu.clock", "gpu.memory_channels", "gpu.thunderbolt",
        "cooling.cpu_temp", "cooling.fan:", "battery.health",
        "storage.link", "storage.health", "storage.trim",
        "display.plugged_in", "display.mode", "network.wired")
FROM_STATUS = {Status.PASS: "met", Status.WARN: "below", Status.FAIL: "below", Status.CANT_VERIFY: "unread"}


def is_row(check_id):
    """Is this check about how a part performs?"""
    return check_id.startswith(ROWS)


def judge(results):
    """Fill in the judgement a check didn't make itself, from its status."""
    for r in results:
        if r.performance is None and is_row(r.id):
            r.performance = FROM_STATUS.get(r.status)
