# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Makers whose firmware reports a product name, not a machine type: matched by that name."""
import os
import tempfile
import unittest

from onspec import index
from onspec.model import Board
from onspec.profiles import ProfileSet, load_profiles, validate_profiles
from tests import REPO

BY_PRODUCT = '''schema = 1
kind = "board"
name = "Framework Laptop 13 (AMD Ryzen 7040 Series)"
[match]
vendor = "Framework"
products = ["Laptop 13 (AMD Ryzen 7040Series)", "Laptop 13 (AMD Ryzen 7040 Series)"]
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


class SystemCodeTests(unittest.TestCase):
    """Dell names a model by the system code its firmware reports as the product SKU."""
    def test_the_system_code_is_read_from_the_firmware_never_a_placeholder(self):
        from onspec.detect.cpu import detect_board
        from tests.helpers import make_probe
        d = "/sys/class/dmi/id"
        files = {f"{d}/board_vendor": "Dell Inc.\n", f"{d}/board_name": "07MHG4\n", f"{d}/product_sku": "0A36\n"}
        self.assertEqual(detect_board(make_probe(files)).sku, "0A36")
        for filler in ("SKU", "To be filled by O.E.M.", "Default string", ""):
            files[f"{d}/product_sku"] = filler + "\n"
            self.assertIsNone(detect_board(make_probe(files)).sku, filler)


if __name__ == "__main__":
    unittest.main()
