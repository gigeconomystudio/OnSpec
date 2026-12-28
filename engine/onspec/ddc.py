# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A Samsung monitor's firmware version, asked over the monitor cable's control channel (DDC/CI). The request is
the one Samsung's own firmware answers with its version; it reads and changes nothing. Its neighbours change
settings, so only this one is ever sent, and only to a monitor whose profile says it answers."""
import fcntl
import functools
import glob
import operator
import os
import re
import time

I2C_SLAVE = 0x0703
EDID, CONTROL = 0x50, 0x37      # a monitor's two addresses: who it is, and its controls
REQUEST = bytes([0x51, 0x82, 0xC3, 0x00, 0x7E])
HEADER = bytes([0x6E, 0x94, 0xC3, 0x00])
LENGTH = 18                     # "M-B8532GGZA-1012.0"
TRIES, PAUSE = 3, 0.1           # another program may be talking to the monitor; DDC/CI asks for 50 ms


def version(reply):
    """The version in a reply whose header, checksum and form are all right, else None. The Neo G8 puts one
    more byte in front, and counts it in the checksum."""
    start = reply.find(HEADER)
    end = start + len(HEADER) + LENGTH
    if start not in (0, 1) or len(reply) <= end:
        return None
    if functools.reduce(operator.xor, reply[:end], 0x50) != reply[end]:
        return None
    m = re.fullmatch(rb"M-[A-Z0-9]+-([0-9]+\.[0-9]+)", reply[start + len(HEADER):end].rstrip(b"\0 "))
    return m[1].decode() if m else None


def _ask(bus, address, request, length, pause=0.0):
    fd = os.open(bus, os.O_RDWR | os.O_CLOEXEC)
    try:
        fcntl.ioctl(fd, I2C_SLAVE, address)
        os.write(fd, request)
        time.sleep(pause)
        return os.read(fd, length)
    finally:
        os.close(fd)


def buses(connector, root="/sys/class/drm"):
    """The control channels a connector could be on: its own when the driver says, else all its graphics card's."""
    for path in sorted(glob.glob(f"{root}/card*-{glob.escape(connector)}")):
        own = os.path.basename(os.path.realpath(f"{path}/ddc"))
        card = f"{root}/{os.path.basename(path).split('-')[0]}"
        found = [own] if own.startswith("i2c-") else [
            os.path.basename(p) for p in glob.glob(f"{path}/i2c-*") + glob.glob(f"{card}/device/i2c-*")]
        for name in sorted(set(found)):
            if re.fullmatch(r"i2c-[0-9]+", name):
                yield f"{path}/edid", f"/dev/{name}"


def monitor_version(connector, find=buses, ask=_ask):
    """The version of the monitor on a connector, or None: no access to the channel, or no answer."""
    for edid_path, bus in find(connector):
        try:
            with open(edid_path, "rb") as f:
                edid = f.read(128)
            if len(edid) < 128 or ask(bus, EDID, b"\0", 128) != edid:
                continue            # another monitor's channel, or nothing on it
        except OSError:
            continue
        for _ in range(TRIES):
            try:
                found = version(ask(bus, CONTROL, REQUEST, 24, PAUSE))
            except OSError:
                found = None
            if found:
                return found
            time.sleep(PAUSE)
        return None
    return None
