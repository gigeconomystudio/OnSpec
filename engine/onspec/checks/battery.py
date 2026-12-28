# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Battery: how much of its design capacity a laptop's battery still holds."""
from onspec.checks.base import Status, gauge, result

WORN_PERCENT = 80       # the usual point at which makers call a battery worn


def _row(battery, title):
    cid = f"battery.health:{battery.name}"
    cycles = f"{battery.cycles} cycle{'' if battery.cycles == 1 else 's'}" if battery.cycles else None
    health = battery.health_percent
    if health is None:
        if cycles is None:
            return result(cid, title, Status.NA, why="The battery's capacity is not reported here.")
        return result(cid, title, Status.INFO, measured=cycles, brief=cycles,
                      why="The battery reports how often it was charged, but not its capacity.")
    kw = dict(measured=", ".join(x for x in (f"{health}% of design", cycles) if x),
              expected=f"at least {WORN_PERCENT}% of design", brief=f"{health}%",
              gauge=gauge(health, WORN_PERCENT))
    if health < WORN_PERCENT:
        return result(cid, title, Status.WARN,
                      why="The battery is worn: a full charge holds much less than when it was new.",
                      fix="Batteries wear with use, and no setting brings the capacity back. If it no longer "
                          "lasts long enough, have it replaced with the maker's own part.", **kw)
    return result(cid, title, Status.PASS, why="A full charge still holds most of what it did when new.", **kw)


def checks(hw, profiles, confirmed):
    several = len(hw.batteries) > 1
    return [_row(b, f"Battery {i}" if several else "Battery") for i, b in enumerate(hw.batteries, 1)]
