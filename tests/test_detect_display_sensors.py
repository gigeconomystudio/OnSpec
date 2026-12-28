# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import json
import os
import unittest

from onspec.detect import detect_all
from onspec.detect.display import detect_displays, parse_edid
from onspec.detect.fclk import detect_fclk
from onspec.detect.sensors import detect_sensors, settled
from onspec.model import Hardware
from tests.helpers import make_probe


def edid(mfg="SAM", product=0x71EC, name="Odyssey G8", vmax=120, cm=(0, 0)):
    b = bytearray(128)
    b[0:8] = b"\x00\xff\xff\xff\xff\xff\xff\x00"
    code = 0
    for ch in mfg:
        code = (code << 5) | (ord(ch) - 64)
    b[8], b[9] = code >> 8, code & 0xFF
    b[10], b[11] = product & 0xFF, product >> 8
    b[21], b[22] = cm
    b[54:72] = bytes([1] * 18)                     # a detailed timing, not a descriptor
    b[72:75] = b"\x00\x00\x00"
    b[75] = 0xFC
    b[77:90] = (name + "\n").encode().ljust(13, b" ")
    b[90:93] = b"\x00\x00\x00"
    b[93] = 0xFD
    b[95], b[96] = 30, vmax                        # min / max vertical rate (Hz)
    return bytes(b)


def monitor(name, disabled=False, **over):
    m = {"name": name, "make": "Samsung Electric Company", "model": "Odyssey G8",
         "description": "Samsung Electric Company Odyssey G8 SERIAL123",
         "serial": "SERIAL123", "width": 3840, "height": 2160, "refreshRate": 120.0,
         "vrr": False, "disabled": disabled,
         "availableModes": ["3840x2160@60.00Hz", "3840x2160@119.88Hz",
                            "3840x2160@120.00Hz", "1920x1080@240.00Hz"],
         "hardwareDetails": {"backend": "drm", "hdr": True, "vrrCapable": True}}
    m.update(over)
    return m


class EdidTests(unittest.TestCase):
    def test_edid_desktop(self):
        self.assertEqual(parse_edid(edid()), {"mfg": "SAM", "product": 0x71EC,
                                              "name": "Odyssey G8", "vmax": 120, "size_in": None})

    def test_a_screens_size_comes_from_its_width_and_height(self):
        self.assertEqual(parse_edid(edid(cm=(70, 40)))["size_in"], 32)
        self.assertEqual(parse_edid(edid(cm=(29, 18)))["size_in"], 13)
        for cm in ((0, 40), (70, 0)):                  # a projector, or a monitor that doesn't say
            self.assertIsNone(parse_edid(edid(cm=cm))["size_in"], cm)

    def test_a_monitor_carries_its_size(self):
        p = make_probe({"/sys/class/drm/card1-HDMI-A-1/edid": edid(cm=(70, 40))},
                       {"hyprctl-monitors": '[{"name": "HDMI-A-1", "width": 3840, "height": 2160, "refreshRate": 120.0}]'})
        self.assertEqual(detect_displays(p)[0].size_in, 32)

    def test_edid_bad(self):
        self.assertIsNone(parse_edid(edid()[:64]))
        self.assertIsNone(parse_edid(b"\x01" * 128))
        self.assertIsNone(parse_edid(None))


class DisplayTests(unittest.TestCase):
    def test_displays_two_one_disabled(self):
        mons = [monitor("HDMI-A-1"), monitor("DP-2", disabled=True)]
        p = make_probe({"/sys/class/drm/card1-HDMI-A-1/edid": edid()},
                       {"hyprctl-monitors": json.dumps(mons)})
        displays = detect_displays(p)
        self.assertEqual(len(displays), 1)
        d = displays[0]
        self.assertEqual((d.connector, d.make, d.model), ("HDMI-A-1", "Samsung Electric Company",
                                                          "Odyssey G8"))
        self.assertEqual((d.edid_mfg, d.edid_product, d.edid_name, d.edid_vmax_hz),
                         ("SAM", 0x71EC, "Odyssey G8", 120))
        self.assertEqual((d.width, d.height, d.refresh_hz, d.best_refresh_hz), (3840, 2160, 120.0, 120.0))
        self.assertIs(d.vrr_on, False)
        self.assertIs(d.vrr_capable, True)
        self.assertIs(d.hdr_capable, True)
        self.assertNotIn("SERIAL123", repr(d))

    def test_display_without_edid_or_details(self):
        m = monitor("DP-1", hardwareDetails=None, availableModes=None)
        d = detect_displays(make_probe(commands={"hyprctl-monitors": json.dumps([m])}))[0]
        self.assertIsNone(d.edid_mfg)
        self.assertIsNone(d.vrr_capable)
        self.assertIsNone(d.best_refresh_hz)

    def test_no_hyprctl(self):
        self.assertEqual(detect_displays(make_probe()), [])
        self.assertEqual(detect_displays(make_probe(commands={"hyprctl-monitors": "oops"})), [])


class SensorTests(unittest.TestCase):
    def test_sensors_desktop(self):
        h = "/sys/class/hwmon"
        p = make_probe({f"{h}/hwmon1/name": "k10temp\n", f"{h}/hwmon1/temp1_input": "66875\n",
                        f"{h}/hwmon1/temp1_label": "Tctl\n",
                        f"{h}/hwmon2/name": "asusec\n", f"{h}/hwmon2/fan1_input": "0\n",
                        f"{h}/hwmon2/fan1_label": "VRM HS\n",
                        f"{h}/hwmon2/temp2_input": "garbage\n"})
        s = detect_sensors(p)
        self.assertIn(("k10temp", "Tctl", "temp", 66.875), [(x.chip, x.label, x.kind, x.value) for x in s])
        self.assertIn(("asusec", "VRM HS", "fan", 0.0), [(x.chip, x.label, x.kind, x.value) for x in s])
        self.assertEqual(len(s), 2)

    def test_label_falls_back_to_stem(self):
        p = make_probe({"/sys/class/hwmon/hwmon0/name": "nvme\n",
                        "/sys/class/hwmon/hwmon0/temp1_input": "40000\n"})
        self.assertEqual(detect_sensors(p)[0].label, "temp1")


class FclkTests(unittest.TestCase):
    def test_fclk(self):
        p = make_probe(commands={"zensmu-telemetry": json.dumps({"clocks": {"FCLK_MHz": 1800}})})
        self.assertEqual(detect_fclk(p), 1800)
        self.assertIsNone(detect_fclk(make_probe()))
        for live, want in ((1796.6, 1800), (1066.4, 1067), (2033.1, 2033)):     # a live reading wobbles
            p = make_probe(commands={"zensmu-telemetry": json.dumps({"fclk_mhz": live})})
            self.assertEqual(detect_fclk(p), want)
        self.assertIsNone(detect_fclk(make_probe(commands={"zensmu-telemetry": "error: no driver"})))
        self.assertIsNone(detect_fclk(make_probe(commands={"zensmu-telemetry": json.dumps({"fclk": "n/a"})})))


class DetectAllTests(unittest.TestCase):
    def test_detect_all_empty(self):
        hw = detect_all(make_probe())
        self.assertIsInstance(hw, Hardware)
        for name in ("dimms", "spds", "gpus", "drives", "nics", "displays", "sensors"):
            self.assertEqual(getattr(hw, name), [], name)
        self.assertIsNone(hw.fclk_mhz)
        self.assertIsNone(hw.cpu.vendor)



class SettledTests(unittest.TestCase):
    """A check's own burst of work heats a laptop CPU to its limit for a second; the reading
    that counts is the one after a short rest."""
    PKG = "/sys/class/hwmon/hwmon3"

    def probe(self, milli, chip="coretemp", crit="100000\n"):
        files = {f"{self.PKG}/name": chip + "\n", f"{self.PKG}/temp1_input": f"{milli}\n",
                 f"{self.PKG}/temp1_label": "Package id 0\n"}
        if crit:
            files[f"{self.PKG}/temp1_crit"] = crit
        return make_probe(files)

    def rest_then(self, probe, milli, calls):
        def rest(seconds):
            calls.append(seconds)
            with open(os.path.join(probe.root, self.PKG.lstrip("/"), "temp1_input"), "w") as f:
                f.write(f"{milli}\n")
        return rest

    def test_a_spike_near_the_limit_is_read_again_after_a_rest(self):
        p, calls = self.probe(98000), []
        s, _ = settled(p, detect_sensors(p), rest=self.rest_then(p, 54000, calls))
        self.assertEqual([x.value for x in s], [54.0])
        self.assertEqual(len(calls), 1)

    def test_a_cool_reading_is_not_read_again(self):
        p, calls = self.probe(64000), []
        s, _ = settled(p, detect_sensors(p), rest=self.rest_then(p, 30000, calls))
        self.assertEqual([x.value for x in s], [64.0])
        self.assertEqual(calls, [])

    def test_a_cpu_that_stays_hot_stays_hot(self):
        p, calls = self.probe(98000), []
        s, _ = settled(p, detect_sensors(p), rest=self.rest_then(p, 99000, calls))
        self.assertEqual([x.value for x in s], [98.0])

    def test_a_chip_with_no_limit_of_its_own_uses_the_default_ceiling(self):
        p, calls = self.probe(88000, chip="k10temp", crit=None), []
        s, _ = settled(p, detect_sensors(p), rest=self.rest_then(p, 50000, calls))
        self.assertEqual([x.value for x in s], [50.0])


    STAT = "cpu  {busy} 0 0 {idle} 0 0 0 0 0 0\ncpu0 1 0 0 1 0 0 0 0 0 0\ncpu1 1 0 0 1 0 0 0 0 0 0\n" \
           "cpu2 1 0 0 1 0 0 0 0 0 0\ncpu3 1 0 0 1 0 0 0 0 0 0\nintr 5\n"

    def stat(self, probe, busy, idle):
        path = os.path.join(probe.root, "proc")
        os.makedirs(path, exist_ok=True)
        with open(os.path.join(path, "stat"), "w") as f:
            f.write(self.STAT.format(busy=busy, idle=idle))

    def test_the_rest_measures_how_many_cores_other_work_keeps_busy(self):
        p = self.probe(98000)
        self.stat(p, 1000, 9000)

        def rest(seconds):
            self.stat(p, 1150, 9150)       # half of the time on four cores: two cores' worth

        self.assertEqual(settled(p, detect_sensors(p), rest=rest)[1], 2.0)

    def test_a_cool_reading_measures_no_load(self):
        p = self.probe(64000)
        self.stat(p, 1000, 9000)
        self.assertIsNone(settled(p, detect_sensors(p), rest=lambda s: None)[1])

    def test_load_is_unknown_when_the_counters_cannot_be_read(self):
        p = self.probe(98000)
        self.assertIsNone(settled(p, detect_sensors(p), rest=lambda s: None)[1])


if __name__ == "__main__":
    unittest.main()
