# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""What ZenSMU can read on this processor, by its own answer.

OnSpec doesn't keep a list of processors ZenSMU supports: it asks, and the tool says. A refusal
("unsupported_pm_table") is a different thing from the tool not being installed, or its driver not
being loaded, and only the last two are something Set up can change.

Where OnSpec itself has tried ZenSMU is a fact of the processor's profile (zensmu = "tried",
ProfileSet.zensmu_tried, docs/zensmu-trials.md). It doesn't gate anything: Set up says so before
installing ZenSMU on a processor without it.

ZenSMU is run as a separate program (docs/licensing.md, rule 2)."""
import json
import os
import shutil

from onspec.detect.cpu import amd_limits
from onspec.detect.fclk import _find
from onspec.model import Smu
from onspec.state import locked, state_dir

OK, ABSENT, NO_DRIVER, UNSUPPORTED, FAILED = "ok", "absent", "no_driver", "unsupported", "failed"
DRIVER = "/sys/kernel/ryzen_smu_drv"
MEMO = "smu-refused.json"
SETUP_HELPS = (ABSENT, NO_DRIVER)       # what installing ZenSMU or its driver can change


def _tool_id():
    """Which ZenSMU is installed, without running it: a new one may read what this one refused."""
    try:
        info = os.stat(shutil.which("zensmu") or "")
    except OSError:
        return None
    return f"{info.st_mtime_ns}-{info.st_size}"


def _whose(probe):
    """What a remembered refusal belongs to: this processor and this ZenSMU."""
    names = [line.split(":", 1)[1].strip() for line in (probe.read("/proc/cpuinfo") or "").splitlines()
             if line.startswith("model name")]
    return {"cpu": names[0] if names else "", "tool": _tool_id()}


def _refused(probe):
    """The refusals remembered for this processor and this ZenSMU: {key: what it said}."""
    if not getattr(probe, "live", False):
        return {}
    try:
        kept = json.loads((state_dir() / MEMO).read_text())
    except (OSError, ValueError):
        return {}
    if not isinstance(kept, dict) or {k: kept.get(k) for k in ("cpu", "tool")} != _whose(probe):
        return {}
    return kept["refused"] if isinstance(kept.get("refused"), dict) else {}


def _remember(probe, key, said):
    """Every read goes to the processor's management unit, so a refused one isn't repeated on each
    check: it is asked again only when ZenSMU or the processor changes."""
    if not getattr(probe, "live", False):
        return
    path = state_dir() / MEMO
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with locked(path):
            kept = {**_whose(probe), "refused": {**_refused(probe), key: said}}
            tmp = path.with_suffix(".tmp")
            tmp.write_text(json.dumps(kept, indent=1) + "\n")
            os.replace(tmp, path)
    except OSError:
        pass


def ask(probe, key):
    """(the answer, its state, what the tool said when it refused)."""
    refused = _refused(probe)
    if key in refused:
        return None, UNSUPPORTED, refused[key]
    data, state, said = _ask(probe, key)
    if state == UNSUPPORTED:
        _remember(probe, key, said)
    return data, state, said


def _ask(probe, key):
    out = probe.run(key)
    if out is None:
        return None, ABSENT, None
    try:
        data = json.loads(out)
    except ValueError:
        data = None
    if isinstance(data, dict) and data.get("ok") is not False:
        return data, OK, None
    kind, said = (data.get("kind"), data.get("error")) if isinstance(data, dict) else (None, None)
    said = " ".join(said.split())[:160] if isinstance(said, str) and said.strip() else None
    if isinstance(kind, str) and kind.startswith("unsupported"):
        return None, UNSUPPORTED, said
    return None, FAILED if probe.exists(DRIVER) else NO_DRIVER, said


def fclk_reading(probe):
    """(FCLK in MHz, state, what the tool said). An answer with no FCLK in it is a refusal too."""
    data, state, said = ask(probe, "zensmu-telemetry")
    mhz = _find(data) if state == OK else None
    if state == OK and mhz is None:
        state = UNSUPPORTED
        _remember(probe, "zensmu-telemetry", said)
    return mhz, state, said


def read(probe, cpu, tried=None):       # tried: kept for callers; the tool's answer decides
    """(FCLK, the power limits, Smu) on an AMD processor; (None, None, None) where ZenSMU doesn't apply."""
    if cpu.vendor != "AuthenticAMD":
        return None, None, None
    mhz, fclk, said = fclk_reading(probe)
    data, state, said_limits = ask(probe, "zensmu-limits")
    limits = amd_limits(data) if state == OK else None
    if state == OK and limits is None:
        state = UNSUPPORTED
        _remember(probe, "zensmu-limits", None)
    return mhz, limits, Smu(fclk=fclk, limits=state, said=said or said_limits)
