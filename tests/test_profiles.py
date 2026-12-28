# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import datetime
import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout

from onspec.cli import main
from onspec.model import Board, Cpu, Dimm, Display, Drive, Gpu, Nic
from onspec.profiles import Fact, Profile, ProfileSet, load_profiles, validate_profiles

URL = "https://example.com/spec"

PROFILES = {
    "cpu/r9.toml": '''schema = 1
kind = "cpu"
name = "AMD Ryzen 9 5900X"
[match]
vendor = "AuthenticAMD"
family = 25
models = [33]
[facts.max_boost_mhz]
value = 4800
status = "claimed"
source = "%(url)s"
''',
    "board/strix.toml": '''schema = 1
kind = "board"
name = "ASUS ROG STRIX B550-I GAMING"
[match]
vendor = "ASUSTeK COMPUTER INC."
name = "ROG STRIX B550-I GAMING"
[fixes]
docp = "BIOS: Ai Tweaker, Ai Overclock Tuner, D.O.C.P."
[[bios]]
version = "4304"
[bios.facts.ignore_sensors]
value = ["asusec/VRM"]
status = "observed"
source = "Ryzen 9 5900X desktop, 2026-12-18"
confirmations = 1
''',
    "memory/corsair.toml": '''schema = 1
kind = "memory"
name = "Corsair 64GB DDR4-3600"
[match]
part_number = ["CMW64GX4M2D3600C18"]
[facts.rated_mts]
value = 3600
status = "claimed"
source = "%(url)s"
''',
    "gpu/3090.toml": '''schema = 1
kind = "gpu"
name = "RTX 3090"
[match]
pci = ["10de:2204"]
''',
    "display/g8.toml": '''schema = 1
kind = "display"
name = "Odyssey G8"
[match]
edid = ["SAM:71ec"]
[[checklist]]
id = "black_level"
text = "Set Black Level to Normal."
source = "%(url)s"
''',
    "storage/990.toml": '''schema = 1
kind = "storage"
name = "990 PRO"
[match]
model = ["Samsung SSD 990 PRO 4TB"]
''',
    "network/i225.toml": '''schema = 1
kind = "network"
name = "Intel I225-V"
[match]
pci = ["8086:15f3"]
''',
    "network/r8153.toml": '''schema = 1
kind = "network"
name = "Realtek RTL8153"
[match]
usb = ["0bda:8153"]
''',
}


def write_profiles(test, files):
    d = tempfile.mkdtemp(prefix="onspec-profiles-")
    test.addCleanup(shutil.rmtree, d, True)
    for rel, text in files.items():
        os.makedirs(os.path.join(d, os.path.dirname(rel)), exist_ok=True)
        with open(os.path.join(d, rel), "w") as f:
            f.write(text % {"url": URL})
    return d


SHIPPED = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "profiles")


class MatchTests(unittest.TestCase):
    def setUp(self):
        self.ps = ProfileSet(load_profiles(write_profiles(self, PROFILES)))

    def test_match_each_kind(self):
        ps = self.ps
        self.assertEqual(ps.for_cpu(Cpu(vendor="AuthenticAMD", family=25, model=33)).name, "AMD Ryzen 9 5900X")
        self.assertIsNone(ps.for_cpu(Cpu(vendor="AuthenticAMD", family=25, model=80)))
        self.assertEqual(ps.for_board(Board(vendor="ASUSTeK COMPUTER INC.", name="ROG STRIX B550-I GAMING")).kind, "board")
        self.assertIsNone(ps.for_board(Board(vendor="ASUSTeK COMPUTER INC.", name="TUF GAMING B550M-PLUS")))
        self.assertEqual(ps.for_dimm(Dimm(part_number="CMW64GX4M2D3600C18 ")).kind, "memory")
        self.assertIsNone(ps.for_dimm(Dimm(part_number=None)))
        self.assertEqual(ps.for_gpu(Gpu(bus_id="0000:08:00.0", vendor_id="10de", device_id="2204")).name, "RTX 3090")
        self.assertIsNone(ps.for_gpu(Gpu(bus_id="x", vendor_id="1002", device_id="73bf")))
        self.assertEqual(ps.for_display(Display(connector="HDMI-A-1", edid_mfg="SAM", edid_product=0x71EC)).name, "Odyssey G8")
        self.assertIsNone(ps.for_display(Display(connector="DP-1")))
        self.assertEqual(ps.for_drive(Drive(name="nvme0", kind="nvme", model="Samsung SSD 990 PRO 4TB")).name, "990 PRO")
        self.assertEqual(ps.for_nic(Nic(name="enp7s0", kind="wired", bus="pci", vendor_id="8086", device_id="15f3")).name, "Intel I225-V")
        self.assertEqual(ps.for_nic(Nic(name="u", kind="wired", bus="usb", vendor_id="0bda", device_id="8153")).name, "Realtek RTL8153")
        self.assertIsNone(ps.for_nic(Nic(name="u", kind="wired", bus="pci", vendor_id="0bda", device_id="8153")))

    def test_bios_facts(self):
        board = self.ps.for_board(Board(vendor="ASUSTeK COMPUTER INC.", name="ROG STRIX B550-I GAMING"))
        self.assertEqual(self.ps.fact(board, "ignore_sensors", "4304").value, ["asusec/VRM"])
        self.assertIsNone(self.ps.fact(board, "ignore_sensors", "3802"))
        self.assertIsNone(self.ps.fact(board, "ignore_sensors"))
        self.assertEqual(board.fixes["docp"], "BIOS: Ai Tweaker, Ai Overclock Tuner, D.O.C.P.")

    def test_fact_and_checklist(self):
        mem = self.ps.for_dimm(Dimm(part_number="CMW64GX4M2D3600C18"))
        self.assertEqual(self.ps.fact(mem, "rated_mts").value, 3600)
        self.assertIsNone(self.ps.fact(mem, "nope"))
        self.assertIsNone(self.ps.fact(None, "rated_mts"))
        g8 = self.ps.for_display(Display(connector="x", edid_mfg="SAM", edid_product=0x71EC))
        self.assertEqual(g8.checklist[0]["id"], "black_level")


class FactTests(unittest.TestCase):
    def test_observed_fact_not_usable_below_three(self):
        self.assertIs(Fact("k", 1, "observed", "me", 1).usable, False)
        self.assertIs(Fact("k", 1, "observed", "me", 3).usable, True)
        self.assertIs(Fact("k", 1, "claimed", URL, 0).usable, True)
        self.assertIs(Fact("k", 1, "confirmed", URL, 5).usable, True)


BAD = {
    "a.toml": 'schema = 1\nkind = "memory"\nname = "x"\n[match]\npart_number = ["A"]\n[facts.rated_mts]\nvalue = 1\nstatus = "claimed"\n',
    "b.toml": 'schema = 1\nkind = "memory"\nname = "x"\n[match]\npart_number = ["B"]\n[facts.rated_mts]\nvalue = 1\nstatus = "rumour"\nsource = "%(url)s"\n',
    "c.toml": 'schema = 1\nkind = "memory"\nname = "x"\n[match]\npart_number = ["C"]\n[facts.rated_mts]\nvalue = 1\nstatus = "claimed"\nsource = "my friend"\n',
    "d.toml": 'schema = 1\nkind = "psu"\nname = "x"\n[match]\nmodel = ["D"]\n',
}


class ValidateTests(unittest.TestCase):
    def test_validate_errors(self):
        errors = validate_profiles(write_profiles(self, BAD))
        self.assertEqual(len(errors), 4, errors)
        for name, word in (("a.toml", "source"), ("b.toml", "status"), ("c.toml", "URL"), ("d.toml", "kind")):
            self.assertTrue(any(e.startswith(name) and word in e for e in errors), (name, errors))

    def test_validate_more_errors(self):
        files = {"e.toml": 'schema = 1\nkind = "gpu"\nname = "x"\n[match]\ncolour = ["red"]\n',
                 "f.toml": 'schema = 1\nkind = "gpu"\nname = "x"\n',
                 "g.toml": 'this is not toml = = =\n',
                 "h.toml": 'schema = 1\nkind = "board"\nname = "x"\n[match]\nvendor = "A"\nname = "B"\n[[bios]]\nversion = "1"\n[bios.facts.x]\nvalue = 1\nstatus = "observed"\n'}
        errors = validate_profiles(write_profiles(self, files))
        for name in files:
            self.assertTrue(any(e.startswith(name) for e in errors), (name, errors))

    def test_validate_wrong_types(self):
        files = {"i.toml": 'schema = 1\nkind = "memory"\nname = "x"\nfacts = "oops"\n[match]\npart_number = ["A"]\n',
                 "j.toml": 'schema = 1\nkind = "memory"\nname = "x"\n[match]\npart_number = "CMW"\n',
                 "k.toml": 'schema = 1\nkind = "display"\nname = "x"\nchecklist = [{text = "t", source = "https://x"}]\n[match]\nedid = ["SAM:71ec"]\n'}
        d = write_profiles(self, files)
        errors = validate_profiles(d)
        for name in files:
            self.assertTrue(any(e.startswith(name) for e in errors), (name, errors))
        self.assertEqual(load_profiles(d), [])

    def test_valid_profiles(self):
        self.assertEqual(validate_profiles(write_profiles(self, PROFILES)), [])

    def test_cli_validate(self):
        d = write_profiles(self, PROFILES)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["profiles", "validate", d]), 0)
        self.assertIn("8 profiles OK", out.getvalue())
        bad = write_profiles(self, BAD)
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(main(["profiles", "validate", bad]), 1)
        self.assertIn("d.toml", out.getvalue())


DEVICE = 'schema = 1\nkind = "device"\nname = "AudioBox"\n[match]\nusb = ["194f:0303"]\n'
LATEST = '[facts.latest_firmware]\nvalue = "1.12"\nstatus = "claimed"\nsource = "%(url)s"\n'


class FirmwareProfileTests(unittest.TestCase):
    def errors(self, text):
        return validate_profiles(write_profiles(self, {"device/a.toml": text}))

    def test_latest_facts_need_a_checked_date(self):
        self.assertTrue(any("checked" in e for e in self.errors(DEVICE + LATEST)))

    def test_checked_must_be_a_date(self):
        self.assertTrue(any("checked" in e for e in self.errors(DEVICE + LATEST + 'checked = "soon"\n')))

    def test_dated_latest_fact_is_valid(self):
        self.assertEqual(self.errors(DEVICE + LATEST + "checked = 2026-12-20\n"), [])

    def test_fact_keeps_checked_and_label(self):
        d = write_profiles(self, {"device/a.toml": DEVICE + LATEST + 'checked = 2026-12-20\nlabel = "F3"\n'})
        f = load_profiles(d)[0].facts["latest_firmware"]
        self.assertEqual((f.checked, f.label), (datetime.date(2026, 12, 20), "F3"))

    def test_device_kind_matches_by_usb(self):
        ps = ProfileSet(load_profiles(write_profiles(self, {"device/a.toml": DEVICE})))
        self.assertEqual(ps.for_usb("194F:0303").name, "AudioBox")
        self.assertIsNone(ps.for_usb("1b1c:1b9e"))

    def test_card_profile_needs_subsystem_and_chip_profile_ignores_cards(self):
        card = ('schema = 1\nkind = "gpu"\nname = "AORUS"\n[match]\npci = ["10de:2204"]\n'
                'subsystem = ["1458:4041"]\n')
        files = {"gpu/a-card.toml": card, "gpu/b-chip.toml": PROFILES["gpu/3090.toml"]}
        d = write_profiles(self, files)
        self.assertEqual(validate_profiles(d), [])
        ps = ProfileSet(load_profiles(d))
        gpu = Gpu("0000:08:00.0", vendor_id="10de", device_id="2204", subsystem_id="1458:4041")
        self.assertEqual(ps.for_gpu(gpu).name, "RTX 3090")
        self.assertEqual(ps.for_gpu_card(gpu).name, "AORUS")
        other = Gpu("x", vendor_id="10de", device_id="2204", subsystem_id="1458:4043")
        self.assertIsNone(ps.for_gpu_card(other))
        self.assertIsNone(ps.for_gpu_card(Gpu("x", vendor_id="10de", device_id="2204")))



DOCK = 'schema = 1\nkind = "device"\nname = "Dock"\n[match]\nfwupd = ["tbt-005ade49"]\n'


class FwupdMatchProfileTests(unittest.TestCase):
    def test_fwupd_match_key_is_valid_for_device_and_network(self):
        files = {"device/dock.toml": DOCK,
                 "network/modem.toml": 'schema = 1\nkind = "network"\nname = "M"\n[match]\npci = ["14c3:4d75"]\n'
                                       'fwupd = ["USB\\\\VID_14C3&PID_4D75"]\n',
                 "cpu/c.toml": 'schema = 1\nkind = "cpu"\nname = "C"\n[match]\nvendor = "V"\nfamily = 6\nmodels = [1]\n'
                               'fwupd = ["TBT-00000000"]\n'}
        errors = validate_profiles(write_profiles(self, files))
        self.assertEqual(len(errors), 2, errors)       # network rows don't take fwupd's reading yet
        for name in ("cpu/c.toml", "network/modem.toml"):
            self.assertTrue(any(e.startswith(name) and "unknown match keys" in e for e in errors), errors)

    def test_fwupd_match_must_be_list_of_strings(self):
        bad = DOCK.replace('["tbt-005ade49"]', '"tbt-005ade49"')
        errors = validate_profiles(write_profiles(self, {"device/dock.toml": bad}))
        self.assertTrue(any("match.fwupd must be a list of strs" in e for e in errors), errors)

    def test_for_fwupd_matches_case_insensitively(self):
        from onspec.model import FwupdDevice
        ps = ProfileSet(load_profiles(write_profiles(self, {"device/dock.toml": DOCK})))
        hub = FwupdDevice(name="USB3.0 Hub", vendor="Intel", version="38.0", plugin="intel_usb4",
                          instance_ids=("TBT-005ADE49",))
        self.assertEqual(ps.for_fwupd(hub).name, "Dock")
        self.assertIsNone(ps.for_fwupd(FwupdDevice(name="x", vendor=None, version="1", plugin="p")))

    def test_installed_version_from_only_usb_release(self):
        fact = ('[facts.installed_version_from]\nvalue = "%s"\nstatus = "observed"\n'
                'source = "https://github.com/gigeconomystudio/OnSpec/issues/5"\n')
        good = 'schema = 1\nkind = "device"\nname = "D"\n[match]\nusb = ["2b73:0041"]\n' + fact % "usb-release"
        self.assertEqual(validate_profiles(write_profiles(self, {"device/d.toml": good})), [])
        errors = validate_profiles(write_profiles(self, {"device/d.toml": good.replace("usb-release", "bcd")}))
        self.assertTrue(any('fact installed_version_from must be "usb-release"' in e for e in errors), errors)


class MidiIdentityProfileTests(unittest.TestCase):
    FACT = ('schema = 1\nkind = "device"\nname = "%(name)s"\n[match]\nusb = ["%(usb)s"]\n'
            '[facts.installed_version_from]\nvalue = "%(value)s"\nstatus = "%(status)s"\n'
            'source = "https://github.com/mhugo/sysex"\nconfirmations = 1\n')

    def profile(self, value, usb="1C75:0288", status="confirmed", name="K"):
        return (self.FACT % {"name": name, "usb": usb, "value": value, "status": status}).replace("%", "%%")

    def test_installed_version_from_takes_the_midi_values(self):
        for value in ("midi-identity", "midi-identity-reversed"):
            self.assertEqual(validate_profiles(write_profiles(self, {"device/k.toml": self.profile(value)})), [])
        errors = validate_profiles(write_profiles(self, {"device/k.toml": self.profile("vendor-sysex")}))
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("installed_version_from", errors[0])

    def test_midi_identity_ids_lists_only_declared_devices(self):
        files = {"device/k.toml": self.profile("midi-identity-reversed"),
                 "device/d.toml": self.profile("usb-release", usb="2b73:0041", name="D"),
                 "device/x.toml": 'schema = 1\nkind = "device"\nname = "X"\n[match]\nusb = ["194f:0303"]\n'}
        ps = ProfileSet(load_profiles(write_profiles(self, files)))
        self.assertEqual(ps.midi_identity_ids(), {"1c75:0288"})

    def test_midi_identity_ids_skips_unusable_facts(self):
        files = {"device/k.toml": self.profile("midi-identity", status="observed")}
        self.assertEqual(ProfileSet(load_profiles(write_profiles(self, files))).midi_identity_ids(), set())


class FwupdIdValidationTests(unittest.TestCase):
    def test_an_id_fwupd_never_keeps_is_an_error(self):
        files = {"device/d.toml": 'schema = 1\nkind = "device"\nname = "D"\n[match]\nfwupd = ["TBT-005ade49-dock0-0:1.1"]\n'}
        errors = validate_profiles(write_profiles(self, files))
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("TBT-005ade49-dock0-0:1.1", errors[0])

    def test_model_level_ids_are_fine(self):
        files = {"device/d.toml": 'schema = 1\nkind = "device"\nname = "D"\n[match]\n'
                 'fwupd = ["TBT-005ade49", "THUNDERBOLT\\\\VEN_8087&DEV_15EE", "7e5534a3-2069-414b-90b6-3e365d2ccd09"]\n'}
        self.assertEqual(validate_profiles(write_profiles(self, files)), [])


class NicSubsystemTests(unittest.TestCase):
    """One PCI id, several Wi-Fi modules: the subsystem says which, as for graphics cards."""
    def profiles(self):
        generic = Profile("g.toml", "network", "Wi-Fi adapter (iwlwifi)", {"pci": ["8086:51f0"]})
        ax211 = Profile("a.toml", "network", "Intel Wi-Fi 6E AX211", {"pci": ["8086:51f0"], "subsystem": ["8086:0090"]})
        return ProfileSet([ax211, generic])

    def nic(self, sub):
        from onspec.model import Nic
        return Nic("wlp0s20f3", "wifi", "pci", "8086", "51f0", "iwlwifi", "up", subsystem_id=sub)

    def test_the_subsystem_picks_the_module(self):
        self.assertEqual(self.profiles().for_nic(self.nic("8086:0090")).name, "Intel Wi-Fi 6E AX211")

    def test_another_module_gets_the_chip_profile(self):
        self.assertEqual(self.profiles().for_nic(self.nic("8086:0094")).name, "Wi-Fi adapter (iwlwifi)")
        self.assertEqual(self.profiles().for_nic(self.nic(None)).name, "Wi-Fi adapter (iwlwifi)")

    def test_subsystem_is_a_network_match_key(self):
        files = {"network/a.toml": 'schema = 1\nkind = "network"\nname = "A"\n[match]\npci = ["8086:51f0"]\nsubsystem = ["8086:0090"]\n'}
        self.assertEqual(validate_profiles(write_profiles(self, files)), [])


class ThunderboltNetworkProfileTests(unittest.TestCase):
    def test_a_thunderbolt_service_matches_by_key_and_protocol(self):
        tb = Profile("t.toml", "network", "Thunderbolt networking (thunderbolt-net)", {"thunderbolt": ["network:1"]})
        ps = ProfileSet([tb])
        nic = Nic(name="thunderbolt0", kind="wired", bus="thunderbolt", vendor_id="network", device_id="1")
        self.assertEqual(ps.for_nic(nic).name, "Thunderbolt networking (thunderbolt-net)")
        self.assertIsNone(ps.for_nic(Nic(name="u", kind="wired", bus="usb", vendor_id="network", device_id="1")))

    def test_thunderbolt_is_a_valid_network_match_key(self):
        files = {"network/t.toml": 'schema = 1\nkind = "network"\nname = "T"\n[match]\nthunderbolt = ["network:1"]\n'}
        self.assertEqual(validate_profiles(write_profiles(self, files)), [])


class ShippedCpuTests(unittest.TestCase):
    def test_the_threadripper_pro_5000_series_has_its_ratings(self):
        """One profile for the series: its five processors share the socket, the limits and the memory."""
        p = ProfileSet(load_profiles(SHIPPED)).for_cpu(Cpu(vendor="AuthenticAMD", family=25, model=8))
        self.assertEqual(p.name, "AMD Ryzen Threadripper PRO 5000 WX-Series (Zen 3, Chagall)")
        got = {k: (f.value, f.status) for k, f in p.facts.items()}
        self.assertEqual(got, {"max_memory_mts": (3200, "claimed"), "tjmax_c": (95, "claimed"),
                               "memory_channels": (8, "claimed"), "power_limit_w": (280, "claimed")})
        self.assertTrue(all(f.source.startswith("https://www.amd.com/") for f in p.facts.values()))

if __name__ == "__main__":
    unittest.main()
