# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A network adapter's driver and firmware version, asked of its driver directly (the kernel's
ETHTOOL_GDRVINFO, what `ethtool -i` sends). Read-only, and needs no password and no package."""
import ctypes
import fcntl
import socket
import struct

SIOCETHTOOL = 0x8946
ETHTOOL_GDRVINFO = 3
DRVINFO_SIZE = 196           # struct ethtool_drvinfo in linux/ethtool.h
DRIVER, FIRMWARE = slice(4, 36), slice(68, 100)
IFNAMSIZ = 16


def _text(raw):
    return raw.split(b"\0")[0].decode("utf-8", errors="replace").strip()


def driver_info(iface, ioctl=fcntl.ioctl):
    """The lines of `ethtool -i` OnSpec reads, or None when the driver doesn't answer."""
    name = iface.encode()
    if len(name) >= IFNAMSIZ:
        return None
    info = ctypes.create_string_buffer(struct.pack("=I", ETHTOOL_GDRVINFO), DRVINFO_SIZE)
    request = struct.pack("16sP16x", name, ctypes.addressof(info))
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            ioctl(s, SIOCETHTOOL, request)
    except OSError:
        return None
    return f"driver: {_text(info.raw[DRIVER])}\nfirmware-version: {_text(info.raw[FIRMWARE])}\n"
