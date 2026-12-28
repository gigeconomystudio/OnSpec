# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Checks: compare what was detected with what the hardware is rated for."""
from onspec.checks import (battery, cooling, cpu, devices, display, errors, firmware, gpu, memory, network, platform,
                           sound, storage)
from onspec.checks.base import board_fix
from onspec.model import Status
from onspec.performance import judge

MODULES = [memory, cpu, platform, errors, firmware, gpu, cooling, battery, storage, display, network, sound, devices]


def run_checks(hw, profiles, confirmed):
    results = []
    for module in MODULES:
        results.extend(module.checks(hw, profiles, confirmed))
    judge(results)
    return results


def summarize(results):
    counts = {str(s): 0 for s in Status}
    for r in results:
        counts[str(r.status)] += 1
    return counts


def bar_counts(results):
    counts = summarize(results)
    return counts["warn"], counts["fail"]


__all__ = ["bar_counts", "board_fix", "run_checks", "summarize"]
