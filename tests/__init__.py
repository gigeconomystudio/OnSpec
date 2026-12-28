# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Test package: puts the engine on sys.path."""
import os
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENGINE = os.path.join(REPO, "engine")
if ENGINE not in sys.path:
    sys.path.insert(0, ENGINE)

os.environ.setdefault("ONSPEC_DATABASE", "off")     # no test goes online for the profile database
