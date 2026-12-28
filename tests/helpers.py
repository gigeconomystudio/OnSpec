# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Synthetic fixtures for tests."""
import os
import shutil
import tempfile
import weakref

from onspec.probe import Probe


def write_fixture(dest, files=None, commands=None):
    """Write a fixture directory: files under fs/, command outputs under cmd/."""
    for path, content in (files or {}).items():
        full = os.path.join(dest, "fs", path.lstrip("/"))
        os.makedirs(os.path.dirname(full), exist_ok=True)
        mode = "wb" if isinstance(content, bytes) else "w"
        with open(full, mode) as f:
            f.write(content)
    os.makedirs(os.path.join(dest, "fs"), exist_ok=True)
    os.makedirs(os.path.join(dest, "cmd"), exist_ok=True)
    for name, content in (commands or {}).items():
        with open(os.path.join(dest, "cmd", name + ".txt"), "w") as f:
            f.write(content)
    return dest


def make_probe(files=None, commands=None):
    """Return a fixture Probe over a temporary directory (removed with the probe)."""
    tmp = tempfile.mkdtemp(prefix="onspec-test-")
    write_fixture(tmp, files, commands)
    probe = Probe(root=os.path.join(tmp, "fs"), commands_dir=os.path.join(tmp, "cmd"))
    probe.tmp = tmp
    weakref.finalize(probe, shutil.rmtree, tmp, True)
    return probe
