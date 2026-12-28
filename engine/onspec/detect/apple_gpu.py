# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Asks the graphics driver of an Apple chip how many cores this chip has: Apple sells the same chip
with some switched off, so the chip's name doesn't say. Run as a program of its own, so a driver that
answers oddly can't take OnSpec down: python3 -I apple_gpu.py. One read-only question (the
kernel's DRM_IOCTL_ASAHI_GET_PARAMS, include/uapi/drm/asahi_drm.h), which any user may ask."""
import ctypes
import fcntl
import glob
import os
import re
import struct

GET_PARAMS = 1 << 30 | 24 << 16 | ord("d") << 8 | 0x40
SIZE = 1024
HEAD = "<QIIIIIIII"         # features, generation, variant, revision, chip, dies, clusters, cores each, top kHz


def parse(data):
    """{cores, generation, max_mhz} from the driver's answer, or None when it makes no sense."""
    _, generation, variant, _, _, _, clusters, _, khz = struct.unpack_from(HEAD, data)
    if not 0 < clusters <= 64 or not 0x41 <= variant <= 0x5A:
        return None
    masks = struct.unpack_from(f"<{clusters}Q", data, struct.calcsize(HEAD))
    cores = sum(m.bit_count() for m in masks)
    return {"cores": cores, "generation": f"G{generation}{chr(variant)}", "max_mhz": khz // 1000} if cores else None


def ask(path):
    fd = os.open(path, os.O_RDWR)
    try:
        answer = ctypes.create_string_buffer(SIZE)
        fcntl.ioctl(fd, GET_PARAMS, struct.pack("<IIQQ", 0, 0, ctypes.addressof(answer), SIZE))
        return parse(answer.raw)
    finally:
        os.close(fd)


def main():
    for node in sorted(glob.glob("/sys/class/drm/renderD*")):
        try:
            with open(f"{node}/device/uevent") as f:
                if not re.search(r"^OF_COMPATIBLE_\d+=apple,agx-", f.read(), re.M):
                    continue            # another maker's driver would read the question differently
            found = ask(f"/dev/dri/{os.path.basename(node)}")
        except OSError:
            continue
        if found:
            print(" ".join(f"{k}={v}" for k, v in found.items()))
            return


if __name__ == "__main__":
    main()
