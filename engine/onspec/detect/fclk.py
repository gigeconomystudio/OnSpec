# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Infinity Fabric clock (FCLK), read through ZenSMU when it is installed.

ZenSMU is run as a separate program (docs/licensing.md, rule 2)."""
import json
import re

STEP_MHZ = 100 / 3      # FCLK is set in these steps; the live reading wobbles around one
_KEY = re.compile(r"^fclk(_?mhz)?$", re.I)


def _find(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if _KEY.match(str(key)) and isinstance(value, (int, float)) \
                    and not isinstance(value, bool):
                return round(round(value / STEP_MHZ) * STEP_MHZ)
        for value in node.values():
            found = _find(value)
            if found is not None:
                return found
    elif isinstance(node, list):
        for value in node:
            found = _find(value)
            if found is not None:
                return found
    return None


def detect_fclk(probe):
    try:
        return _find(json.loads(probe.run("zensmu-telemetry") or ""))
    except ValueError:
        return None
