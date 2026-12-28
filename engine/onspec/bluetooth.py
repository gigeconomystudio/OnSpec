# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A Broadcom Bluetooth chip's firmware version, asked of the chip itself with Bluetooth's standard
"Read Local Version Information". Read-only: the kernel lets any program send it, with no password."""
import re
import socket
import struct
import time

COMMAND, EVENT, COMMAND_COMPLETE = 1, 4, 0x0E
READ_LOCAL_VERSION = 0x1001
BROADCOM = 15                # Broadcom's number in the Bluetooth SIG's list of companies
SOL_HCI, HCI_FILTER = 0, 2
TIMEOUT = 2


def version(packet):
    """The version in the chip's reply, laid out as Linux's btbcm driver decodes it. None: another
    packet, an error, or another maker's chip."""
    if len(packet) < 15 or packet[:2] != bytes([EVENT, COMMAND_COMPLETE]):
        return None
    opcode, status, _hci, revision, _lmp, maker, sub = struct.unpack_from("<HBBHBHH", packet, 4)
    if opcode != READ_LOCAL_VERSION or status or maker != BROADCOM:
        return None
    return f"{sub >> 13:03}.{sub >> 8 & 0x1F:03}.{sub & 0xFF:03} build {revision & 0xFFF:04}"


def chip_version(adapter, open_socket=socket.socket):
    """hci0's firmware version, or None when it is off or doesn't answer."""
    m = re.fullmatch(r"hci(\d+)", adapter)
    if not m:
        return None
    try:
        with open_socket(socket.AF_BLUETOOTH, socket.SOCK_RAW, socket.BTPROTO_HCI) as s:
            s.settimeout(TIMEOUT)
            # Only the replies to this one command, whoever sent it.
            s.setsockopt(SOL_HCI, HCI_FILTER, struct.pack("=IIIHxx", 1 << EVENT, 1 << COMMAND_COMPLETE, 0, READ_LOCAL_VERSION))
            s.bind((int(m[1]),))
            s.send(struct.pack("<BHB", COMMAND, READ_LOCAL_VERSION, 0))
            end = time.monotonic() + TIMEOUT
            while time.monotonic() < end:
                packet = s.recv(260)
                if len(packet) >= 6 and struct.unpack_from("<H", packet, 4)[0] == READ_LOCAL_VERSION:
                    return version(packet)
    except (OSError, AttributeError):        # AttributeError: a Python built without Bluetooth
        return None
    return None
