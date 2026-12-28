# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Makers whose firmware reports a product name, not a machine type: matched by that name."""
import importlib.machinery
import importlib.util
import os
import tempfile
import unittest

from onspec import index
from onspec.model import Board
from onspec.profiles import ProfileSet, load_profiles, validate_profiles
from tests import REPO

loader = importlib.machinery.SourceFileLoader("import_framework", os.path.join(REPO, "tools", "import-framework"))
framework = importlib.util.module_from_spec(importlib.util.spec_from_loader("import_framework", loader))
loader.exec_module(framework)

BY_PRODUCT = '''schema = 1
kind = "board"
name = "Framework Laptop 13 (AMD Ryzen 7040 Series)"
[match]
vendor = "Framework"
products = ["Laptop 13 (AMD Ryzen 7040Series)", "Laptop 13 (AMD Ryzen 7040 Series)"]
'''
SOURCE = '''
        "Laptop" => Some(Platform::Laptop13IntelGen11),
        "Laptop (12th Gen Intel Core)" => Some(Platform::Laptop13IntelGen12),
        "Laptop 13 (AMD Ryzen 7040Series)" => Some(Platform::Laptop13Amd7080),
        "Laptop 13 (AMD Ryzen 7040 Series)" => Some(Platform::Laptop13Amd7080),
        "Laptop 16 (AMD Ryzen AI 300 Series)" => Some(Platform::Laptop16AmdAi300),
        "Desktop (AMD Ryzen AI Max 300 Series)" => Some(Platform::DesktopAmdAiMax300),
        _ => Some(Platform::UnknownSystem),
'''


def folder(files):
    d = tempfile.mkdtemp(prefix="onspec-products-")
    for name, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
        with open(os.path.join(d, name), "w") as f:
            f.write(text)
    return d


class MatchByProductTests(unittest.TestCase):
    PATH = "board/framework/product/laptop-13-amd-ryzen-7040-series.toml"

    def test_a_model_is_found_by_the_product_name_its_firmware_reports(self):
        d = folder({self.PATH: BY_PRODUCT})
        self.assertEqual(validate_profiles(d, placed=True), [])
        ps = ProfileSet(load_profiles(d))
        for product in ("Laptop 13 (AMD Ryzen 7040Series)", "laptop 13 (amd ryzen 7040 series) "):
            board = Board(vendor="Framework", name="FRANMDCP07", machine=product)
            self.assertEqual(ps.for_board(board).name, "Framework Laptop 13 (AMD Ryzen 7040 Series)", product)
        self.assertIsNone(ps.for_board(Board(vendor="Framework", name="FRANMZCP07", machine="Laptop 16 (AMD Ryzen 7040 Series)")))
        self.assertIsNone(ps.for_board(Board(vendor="Other", name="X", machine="Laptop 13 (AMD Ryzen 7040Series)")))
        self.assertIsNone(ps.for_board(Board(vendor="Framework", name="FRANMDCP07")))
        self.assertEqual(ps._unkeyed["board"], [])

    def test_its_keys_and_its_place(self):
        match = {"vendor": "Framework", "products": ["Laptop 13 (AMD Ryzen 7040Series)", "Laptop 13 (AMD Ryzen 7040 Series)"]}
        keys = index.keys("board", match)
        self.assertEqual(keys, ["boardproduct:framework:laptop 13 (amd ryzen 7040series)",
                                "boardproduct:framework:laptop 13 (amd ryzen 7040 series)"])
        for key in keys:
            kind, back = index.match_from_key(key)
            self.assertEqual((kind, index.keys(kind, back)), ("board", [key]))
        self.assertEqual(index.profile_path("board", match), self.PATH)


class FrameworkTests(unittest.TestCase):
    def setUp(self):
        self.models = dict(framework.models(SOURCE))

    def test_each_model_with_every_spelling_its_firmware_uses(self):
        self.assertEqual(self.models["Laptop 13 (AMD Ryzen 7040 Series)"],
                         ["Laptop 13 (AMD Ryzen 7040 Series)", "Laptop 13 (AMD Ryzen 7040Series)"])
        self.assertEqual(self.models["Laptop 16 (AMD Ryzen AI 300 Series)"], ["Laptop 16 (AMD Ryzen AI 300 Series)"])
        self.assertEqual(self.models["Desktop (AMD Ryzen AI Max 300 Series)"], ["Desktop (AMD Ryzen AI Max 300 Series)"])

    def test_the_first_laptops_get_the_size_and_generation_their_firmware_leaves_out(self):
        self.assertEqual(self.models["Laptop 13 (11th Gen Intel Core)"], ["Laptop"])
        self.assertEqual(self.models["Laptop 13 (12th Gen Intel Core)"], ["Laptop (12th Gen Intel Core)"])
        self.assertEqual(len(self.models), 5)

    def test_each_becomes_a_valid_profile_in_its_place(self):
        d = tempfile.mkdtemp(prefix="onspec-products-")
        written = framework.write(framework.models(SOURCE), d)
        self.assertEqual(len(written), 5)
        self.assertEqual(validate_profiles(d, placed=True), [])
        ps = ProfileSet(load_profiles(d))
        self.assertEqual(ps.for_board(Board(vendor="Framework", name="FRANBMCP03", machine="Laptop")).name,
                         "Framework Laptop 13 (11th Gen Intel Core)")
        with open(written[0]) as f:
            self.assertIn(framework.SOURCE_URL, f.read())

    def test_the_shipped_list(self):
        ps = ProfileSet(load_profiles(os.path.join(REPO, "models")))
        board = Board(vendor="Framework", name="FRANMZCP07", machine="Laptop 16 (AMD Ryzen 7040 Series)")
        self.assertEqual(ps.for_board(board).name, "Framework Laptop 16 (AMD Ryzen 7040 Series)")
        self.assertEqual(validate_profiles(os.path.join(REPO, "models"), placed=True), [])


class AppleTests(unittest.TestCase):
    PAGE = """<h1>Identify your MacBook Pro model</h1>
<h2 class="gb-header">MacBook Pro (16-inch, 2019)</h2><p class="gb-paragraph"><b>Year introduced:</b> 2019</p>
<p class="gb-paragraph"><b>Model Identifier: </b>MacBookPro16,1, MacBookPro16,4</p>
<h2 class="gb-header">MacBook Pro (13-inch, M1,&nbsp;2020)</h2><p><b>Model Identifier:</b> MacBookPro17,1</p>
<h2 class="gb-header">MacBook Pro (14-inch, M5)</h2><p><b>Model Identifier: </b>Mac17,2</p>
<h2 class="gb-header">MacBook Pro (14-inch, M5, Nano)</h2><p><b>Model Identifier: </b>Mac17,2</p>
<h2 class="gb-header">Learn more</h2><p>No identifier here.</p>"""

    def setUp(self):
        loader = importlib.machinery.SourceFileLoader("import_apple", os.path.join(REPO, "tools", "import-apple"))
        self.apple = importlib.util.module_from_spec(importlib.util.spec_from_loader("import_apple", loader))
        loader.exec_module(self.apple)

    def test_each_model_and_its_identifiers(self):
        found = dict(self.apple.models([self.PAGE]))
        self.assertEqual(found["MacBook Pro (16-inch, 2019)"], ["MacBookPro16,1", "MacBookPro16,4"])
        self.assertEqual(found["MacBook Pro (13-inch, M1, 2020)"], ["MacBookPro17,1"])
        self.assertNotIn("Learn more", found)

    def test_an_identifier_two_models_share_is_named_as_either(self):
        found = dict(self.apple.models([self.PAGE]))
        self.assertEqual(found["MacBook Pro (14-inch, M5) or MacBook Pro (14-inch, M5, Nano)"], ["Mac17,2"])

    def test_an_intel_mac_is_found_by_the_identifier_its_firmware_reports(self):
        d = tempfile.mkdtemp(prefix="onspec-products-")
        written = self.apple.write(self.apple.models([self.PAGE]), d)
        self.assertEqual(len(written), 3)
        self.assertEqual(validate_profiles(d, placed=True), [])
        ps = ProfileSet(load_profiles(d))
        board = Board(vendor="Apple Inc.", name="Mac-E1008331FDC96864", machine="MacBookPro16,1")
        self.assertEqual(ps.for_board(board).name, "Apple MacBook Pro (16-inch, 2019)")

    def test_the_shipped_list(self):
        ps = ProfileSet(load_profiles(os.path.join(REPO, "models")))
        board = Board(vendor="Apple Inc.", name="Mac-937A206F2EE63C01", machine="MacBookPro15,1")
        self.assertEqual(ps.for_board(board).name, "Apple MacBook Pro (15-inch, 2018) or MacBook Pro (15-inch, 2019)")


class NameInTheFirmwareTests(unittest.TestCase):
    """Dell and HP put the sold name in the product name itself: no list is needed to show it."""
    def test_a_product_name_that_reads_as_a_name_is_the_sold_name(self):
        for vendor, board, product, sold in (
                ("Dell Inc.", "07MHG4", "Latitude 7420", "Latitude 7420, 07MHG4"),
                ("HP", "880D", "HP EliteBook 840 G8 Notebook PC", "HP EliteBook 840 G8 Notebook PC, 880D"),
                ("Dell Inc.", "0NW7H8", "XPS 13 9310", "XPS 13 9310, 0NW7H8")):
            self.assertEqual(Board(vendor=vendor, name=board, machine=product).sold, sold)

    def test_a_code_is_not_a_name(self):
        for product in ("82JU", "21CCS8FQ00", "MS-7C91", "MacBookPro16,1", "B550", None, "ROG STRIX B550-I GAMING"):
            board = Board(vendor="X", name="ROG STRIX B550-I GAMING", machine=product)
            self.assertEqual(board.sold, "ROG STRIX B550-I GAMING", product)

    def test_a_computer_that_names_itself_whole_is_not_named_twice(self):
        mac = Board(vendor="Apple Inc.", name="J313", product="MacBook Air (M1, 2020)", machine="MacBook Air (M1)",
                    family="MacBook Air")
        self.assertEqual(mac.sold, "MacBook Air (M1, 2020)")

    def test_an_asus_laptop_is_named_once_without_its_firmwares_filler(self):
        for board, product, family, sold in (
                ("X515EA", "VivoBook_ASUSLaptop X515EA_X515EA", "VivoBook", "VivoBook X515EA"),
                ("M3500QA", "Vivobook_ASUSLaptop M3500QA_M3500QA", "Vivobook", "Vivobook M3500QA"),
                ("GA402RJ", "ROG Zephyrus G14 GA402RJ_GA402RJ", "ROG Zephyrus G14", "ROG Zephyrus G14 GA402RJ"),
                ("UX3402ZA", "Zenbook UX3402ZA_UX3402ZA", "Zenbook", "Zenbook UX3402ZA"),
                ("FX506HM", "ASUS TUF Gaming F15 FX506HM_FX506HM", "ASUS TUF Gaming F15", "ASUS TUF Gaming F15 FX506HM"),
                ("X751LB", "X751LB", None, "X751LB")):
            b = Board(vendor="ASUSTeK COMPUTER INC.", name=board, machine=product, family=family)
            self.assertEqual(b.sold, sold, product)

    def test_a_sold_name_that_holds_the_model_number_does_not_repeat_it(self):
        self.assertEqual(Board(vendor="X", name="G5 5590", machine="Dell G5 5590").sold, "Dell G5 5590")

    def test_a_computer_built_for_running_models_names_itself(self):
        # what owners report these read as; none is from a maker's list
        for vendor, board, product, sold in (
                ("NVIDIA", "P4242", "NVIDIA_DGX_Spark", "NVIDIA DGX Spark, P4242"),
                ("HP", "8D1D", "HP Z2 Mini G1a Workstation Desktop PC", "HP Z2 Mini G1a Workstation Desktop PC, 8D1D"),
                ("Framework", "FRANMFCP04", "Desktop (AMD Ryzen AI Max 300 Series)",
                 "Desktop (AMD Ryzen AI Max 300 Series), FRANMFCP04")):
            self.assertEqual(Board(vendor=vendor, name=board, machine=product).sold, sold)

    def test_the_firmwares_family_still_comes_first(self):
        board = Board(vendor="LENOVO", name="21AH00CCUS", machine="21AH00CCUS", family="ThinkPad T14 Gen 3")
        self.assertEqual(board.sold, "ThinkPad T14 Gen 3, 21AH00CCUS")
        self.assertEqual(Board(vendor="Dell Inc.", name="07MHG4", machine="Latitude 7420", family="Latitude").sold,
                         "Latitude 7420, 07MHG4")       # the fuller of the two


class DriverPackCatalogTests(unittest.TestCase):
    DELL = """<?xml version="1.0"?><DriverPackManifest xmlns="openmanage/cm/dm"><DriverPackage><SupportedSystems>
<Brand key="4" prefix="LAT"><Display lang="en"><![CDATA[Latitude]]></Display>
<Model systemID="0A36" name="Latitude 7420"><Display lang="en"><![CDATA[7420]]></Display></Model>
<Model systemID="0A37" name="Latitude 7420"/><Model systemID="08B8" name="Latitude 3300"/>
<Model systemID="08B8" name="Latitue 3300"/></Brand>
<Brand key="9" prefix="X"><Display lang="en"><![CDATA[Dell Pro Max Desktops]]></Display>
<Model systemID="0D5F" name="FCT2250"/></Brand></SupportedSystems></DriverPackage></DriverPackManifest>"""
    HP = """<NewDataSet><HPClientDriverPackCatalog><ProductOSDriverPackList>
<ProductOSDriverPack><SystemId>880d</SystemId><SystemName>HP EliteBook 840 G8 Notebook PC</SystemName></ProductOSDriverPack>
<ProductOSDriverPack><SystemId>83b2</SystemId><SystemName>HP EliteBook 840 G5 Notebook PC</SystemName></ProductOSDriverPack>
<ProductOSDriverPack><SystemId>83B2,8846</SystemId><SystemName>HP EliteBook 850 G5 Notebook PC</SystemName></ProductOSDriverPack>
</ProductOSDriverPackList></HPClientDriverPackCatalog></NewDataSet>"""

    def setUp(self):
        loader = importlib.machinery.SourceFileLoader("import_packs", os.path.join(REPO, "tools", "import-driver-packs"))
        self.packs = importlib.util.module_from_spec(importlib.util.spec_from_loader("import_packs", loader))
        loader.exec_module(self.packs)

    def test_dell_models_with_their_system_codes(self):
        found = dict(self.packs.dell(self.DELL))
        self.assertEqual(found["Dell Latitude 7420"], ["0A36", "0A37"])
        self.assertEqual(found["Dell FCT2250"], ["0D5F"])
        self.assertEqual(len(found), 2)                 # a code two names claim names neither

    def test_hp_models_with_their_board_codes(self):
        found = dict(self.packs.hp(self.HP))
        self.assertEqual(found, {"HP EliteBook 840 G8 Notebook PC": ["880D"], "HP EliteBook 850 G5 Notebook PC": ["8846"]})

    def test_a_dell_is_found_by_its_firmwares_system_code_and_an_hp_by_its_board(self):
        d = tempfile.mkdtemp(prefix="onspec-products-")
        self.assertEqual(len(self.packs.write("Dell Inc.", self.packs.dell(self.DELL), d, "dell")), 2)
        self.assertEqual(len(self.packs.write("HP", self.packs.hp(self.HP), d, "hp")), 2)
        self.assertEqual(validate_profiles(d, placed=True), [])
        ps = ProfileSet(load_profiles(d))
        dell = Board(vendor="Dell Inc.", name="07MHG4", machine="Latitude 7420", sku="0A37")
        self.assertEqual(ps.for_board(dell).name, "Dell Latitude 7420")
        self.assertEqual(ps.for_board(Board(vendor="HP", name="880D", machine="HP EliteBook 840 G8 Notebook PC")).name,
                         "HP EliteBook 840 G8 Notebook PC")
        self.assertIsNone(ps.for_board(Board(vendor="Dell Inc.", name="0A36XY", machine="Latitude 9999")))
        self.assertIsNone(ps.for_board(Board(vendor="HP", name="83B2")))

    def test_the_system_code_is_read_from_the_firmware_never_a_placeholder(self):
        from onspec.detect.cpu import detect_board
        from tests.helpers import make_probe
        d = "/sys/class/dmi/id"
        files = {f"{d}/board_vendor": "Dell Inc.\n", f"{d}/board_name": "07MHG4\n", f"{d}/product_sku": "0A36\n"}
        self.assertEqual(detect_board(make_probe(files)).sku, "0A36")
        for filler in ("SKU", "To be filled by O.E.M.", "Default string", ""):
            files[f"{d}/product_sku"] = filler + "\n"
            self.assertIsNone(detect_board(make_probe(files)).sku, filler)

    def test_the_shipped_lists(self):
        ps = ProfileSet(load_profiles(os.path.join(REPO, "models")))
        self.assertEqual(ps.for_board(Board(vendor="Dell Inc.", name="07MHG4", sku="0A36")).name, "Dell Latitude 7420")
        self.assertEqual(ps.for_board(Board(vendor="HP", name="8D1D")).name, "HP Z2 Mini G1a Workstation Desktop PC")
        self.assertIsNone(ps.for_board(Board(vendor="HP", name="880D")))      # four models share it: the firmware says which


if __name__ == "__main__":
    unittest.main()
