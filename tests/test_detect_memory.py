# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import unittest

from onspec.detect.memory import detect_dimms
from onspec.detect.spd import decode_spd, decode_timings, detect_spds
from tests.helpers import make_probe


def udevadm(devices):
    lines = ["P: /devices/virtual/dmi/id", "E: MEMORY_ARRAY_NUM_DEVICES=2"]
    for n, d in enumerate(devices):
        for key, value in d.items():
            lines.append(f"E: MEMORY_DEVICE_{n}_{key}={value}")
    return "\n".join(lines) + "\n"


DESKTOP_DIMM = {"LOCATOR": "DIMM_A1", "SIZE": "34359738368", "TYPE": "DDR4",
              "MANUFACTURER": "Corsair", "PART_NUMBER": "CMW64GX4M2D3600C18",
              "SPEED_MTS": "3600", "CONFIGURED_SPEED_MTS": "3600"}


def spd_bytes(xmp=True, size=512, dram_type=0x0C):
    b = bytearray(size)
    if size < 512:
        return bytes(b)
    b[2] = dram_type
    b[18] = 8
    b[125] = 0xC2
    if xmp:
        b[0x180:0x183] = b"\x0c\x4a\x01"
    b[0x18C] = 5
    b[0x1AF] = 0xBB
    b[329:349] = b"CMW64GX4M2D3600C18\x00\x00"
    return bytes(b)


class DimmTests(unittest.TestCase):
    def test_dimms_desktop(self):
        b1 = dict(DESKTOP_DIMM, LOCATOR="DIMM_B1")
        dimms = detect_dimms(make_probe(commands={"udevadm-dmi": udevadm([DESKTOP_DIMM, b1])}))
        self.assertEqual(len(dimms), 2)
        d = dimms[0]
        self.assertEqual((d.locator, d.size_bytes, d.type, d.manufacturer, d.part_number,
                          d.speed_mts, d.configured_mts),
                         ("DIMM_A1", 34359738368, "DDR4", "Corsair", "CMW64GX4M2D3600C18",
                          3600, 3600))
        self.assertEqual(dimms[1].locator, "DIMM_B1")

    def test_dimms_four_mixed(self):
        devs = [dict(DESKTOP_DIMM, LOCATOR=f"D{i}", CONFIGURED_SPEED_MTS=str(s))
                for i, s in enumerate([3200, 3200, 2933, 2933])]
        dimms = detect_dimms(make_probe(commands={"udevadm-dmi": udevadm(devs)}))
        self.assertEqual([d.configured_mts for d in dimms], [3200, 3200, 2933, 2933])

    def test_empty_slots_skipped(self):
        devs = [DESKTOP_DIMM, {"LOCATOR": "DIMM_A2"}]
        self.assertEqual(len(detect_dimms(make_probe(commands={"udevadm-dmi": udevadm(devs)}))), 1)

    def test_no_udevadm_output(self):
        self.assertEqual(detect_dimms(make_probe()), [])


class SpdTests(unittest.TestCase):
    def test_spd_desktop(self):
        self.assertEqual(decode_spd(spd_bytes()), (2133, 3600, "CMW64GX4M2D3600C18"))

    def test_rated_timings_and_voltage(self):
        """The rated profile of a real Corsair CMW64GX4M2D3600C18, sold as 18-22-22-42 at 1.35 V."""
        data = bytearray(spd_bytes())
        data[0x180:0x1B0] = bytes.fromhex("0c4a01200000000000a3000005ffff0300506262 10ba1d3011f00a200800b0202d00000000000000"
                                          "00bf94cde4e4febb")
        self.assertEqual(decode_timings(bytes(data)), ("18-22-22-42", 1.35))
        self.assertEqual(decode_timings(spd_bytes(xmp=False)), (None, None))
        self.assertEqual(decode_timings(None), (None, None))

    def test_spd_without_xmp(self):
        self.assertEqual(decode_spd(spd_bytes(xmp=False)), (2133, None, "CMW64GX4M2D3600C18"))

    def test_spd_truncated_or_not_ddr4(self):
        self.assertEqual(decode_spd(spd_bytes(size=256)), (None, None, None))
        self.assertEqual(decode_spd(spd_bytes(dram_type=0x0B)), (None, None, None))
        self.assertEqual(decode_spd(None), (None, None, None))

    def test_zero_clock_period_is_unknown(self):
        b = bytearray(spd_bytes())
        b[0x18C] = 0
        b[0x1AF] = 0
        self.assertEqual(decode_spd(bytes(b))[1], None)

    def test_detect_spds(self):
        base = "/sys/bus/i2c/drivers/ee1004"
        p = make_probe({f"{base}/8-0050/eeprom": spd_bytes(), f"{base}/8-0051/eeprom": spd_bytes()})
        spds = detect_spds(p)
        self.assertEqual([s.address for s in spds], ["8-0050", "8-0051"])
        self.assertEqual((spds[0].jedec_mts, spds[0].xmp_mts), (2133, 3600))


if __name__ == "__main__":
    unittest.main()
