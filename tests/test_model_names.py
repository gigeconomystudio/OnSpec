# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""A maker's list of model names: one profile per model, found by the machine type its firmware reports."""
import os
import tempfile
import unittest

from onspec import index
from onspec.model import Board
from onspec.profiles import ProfileSet, load_profiles, validate_profiles
from tests import REPO

BY_TYPE = '''schema = 1
kind = "board"
name = "Lenovo ThinkPad X1 Carbon Gen 10"
[match]
vendor = "LENOVO"
types = ["21CB", "21CC"]
'''
EXACT = '''schema = 1
kind = "board"
name = "Lenovo ThinkPad X1 Carbon Gen 10, 21CCS8FQ00"
[match]
vendor = "LENOVO"
name = "21CCS8FQ00"
'''
def profiles(files):
    d = tempfile.mkdtemp(prefix="onspec-names-")
    for name, text in files.items():
        os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
        with open(os.path.join(d, name), "w") as f:
            f.write(text)
    return d


class MatchByTypeTests(unittest.TestCase):
    def test_a_model_is_found_by_its_machine_type(self):
        d = profiles({"board/lenovo/x1.toml": BY_TYPE})
        self.assertEqual(validate_profiles(d), [])
        ps = ProfileSet(load_profiles(d))
        for name in ("21CCS8FQ00", "21cbcto1ww", "21CC"):
            self.assertEqual(ps.for_board(Board(vendor="LENOVO", name=name)).name, "Lenovo ThinkPad X1 Carbon Gen 10", name)
        self.assertIsNone(ps.for_board(Board(vendor="LENOVO", name="21CDS00000")))
        self.assertIsNone(ps.for_board(Board(vendor="LENOVO", name="21C")))
        self.assertIsNone(ps.for_board(Board(vendor="Dell Inc.", name="21CC0000")))

    def test_a_profile_for_the_exact_model_comes_first(self):
        ps = ProfileSet(load_profiles(profiles({"board/lenovo/a-x1.toml": BY_TYPE, "board/lenovo/z-21cc.toml": EXACT})))
        self.assertEqual(ps.for_board(Board(vendor="LENOVO", name="21CCS8FQ00")).name, "Lenovo ThinkPad X1 Carbon Gen 10, 21CCS8FQ00")
        self.assertEqual(ps.for_board(Board(vendor="LENOVO", name="21CCS00000")).name, "Lenovo ThinkPad X1 Carbon Gen 10")

    def test_it_is_found_by_key_not_by_reading_every_profile(self):
        self.assertEqual(index.keys("board", {"vendor": "LENOVO", "types": ["21CB", "21CC"]}),
                         ["boardtype:lenovo:21cb", "boardtype:lenovo:21cc"])
        ps = ProfileSet(load_profiles(profiles({"board/lenovo/x1.toml": BY_TYPE})))
        self.assertEqual(ps._unkeyed["board"], [])
        self.assertEqual(index.profile_path("board", {"vendor": "LENOVO", "types": ["21CB", "21CC"]}), "board/lenovo/type/21cb.toml")

    def test_a_board_needs_a_name_or_types(self):
        bad = BY_TYPE.replace('types = ["21CB", "21CC"]', 'types = "21CC"')
        self.assertTrue(validate_profiles(profiles({"board/lenovo/x1.toml": bad})))
        self.assertTrue(validate_profiles(profiles({"board/lenovo/x1.toml": BY_TYPE.replace('types = ["21CB", "21CC"]\n', "")})))


class StarterSetTests(unittest.TestCase):
    """The makers' lists of model names are in OnSpec-models and reach a computer through the database,
    where it fetches only its own. The plugin's starter set (profiles/) stays small: every check reads all of it."""
    def test_the_lists_stay_out_of_the_starter_set(self):
        self.assertFalse(os.path.isdir(os.path.join(REPO, "profiles", "board", "lenovo", "type")))
        self.assertLess(len(load_profiles(os.path.join(REPO, "profiles"))), 200)


class ProductNameTests(unittest.TestCase):
    """A consumer laptop's board has a code of its own; its machine type is in the product name."""
    def test_the_machine_type_is_read_from_the_product_name_too(self):
        from onspec.detect.cpu import detect_board
        from tests.helpers import make_probe
        d = "/sys/class/dmi/id"
        board = detect_board(make_probe({f"{d}/board_vendor": "LENOVO\n", f"{d}/board_name": "LNVNB161216\n",
                                         f"{d}/product_name": "82JU\n", f"{d}/product_version": "Legion 5 15ACH6H\n"}))
        self.assertEqual((board.name, board.machine, board.shown), ("LNVNB161216", "82JU", "LNVNB161216"))
        legion = BY_TYPE.replace("ThinkPad X1 Carbon Gen 10", "Legion 5 15ACH6H").replace('["21CB", "21CC"]', '["82JU"]')
        ps = ProfileSet(load_profiles(profiles({"board/lenovo/type/82ju.toml": legion})))
        self.assertEqual(ps.for_board(board).name, "Lenovo Legion 5 15ACH6H")
        self.assertIsNone(ps.for_board(Board(vendor="LENOVO", name="LNVNB161216", machine="To be filled by O.E.M.")))
        filler = detect_board(make_probe({f"{d}/board_vendor": "LENOVO\n", f"{d}/board_name": "LNVNB161216\n",
                                          f"{d}/product_name": "System Product Name\n"}))
        self.assertIsNone(filler.machine)


if __name__ == "__main__":
    unittest.main()
