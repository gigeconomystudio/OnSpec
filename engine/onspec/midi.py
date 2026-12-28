# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A MIDI device's reply to the Universal Identity Request, a read-only query. One program at a time can
hold the port, and each monitor's bar runs its own OnSpec, so a busy port is asked again for a moment."""
import os
import subprocess
import time

TRIES, PAUSE = 6, 0.5           # one check holds the port for about a second; a music app keeps it


def request(port):
    return ["amidi", "-p", port, "-S", "F0 7E 7F 06 01 F7", "-d", "-t", "1"]


def identity(port, run=subprocess.run, sleep=time.sleep):
    """amidi's dump of the reply, or None: no amidi, no such port, or the port stayed busy."""
    for attempt in range(TRIES):
        if attempt:
            sleep(PAUSE)
        try:
            done = run(request(port), capture_output=True, text=True, errors="replace", timeout=10,
                       env={**os.environ, "LC_ALL": "C"})
        except (OSError, subprocess.TimeoutExpired):
            return None
        if done.returncode == 0:
            return done.stdout
        if "busy" not in done.stderr:
            return None
    return None
