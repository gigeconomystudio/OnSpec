# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
import io
import os
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest import mock

from onspec import state
from onspec.cli import main

CID = "display.checklist:SAM:71ec:black_level"


class StateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="onspec-state-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        patcher = mock.patch.dict(os.environ, {"XDG_STATE_HOME": self.tmp})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_state_dir_not_created_on_read(self):
        self.assertEqual(state.state_dir(), __import__("pathlib").Path(self.tmp) / "onspec")
        self.assertEqual(state.load_confirmed(), set())
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "onspec")))

    def test_confirm_and_undo(self):
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["confirm", CID]), 0)
        self.assertIn(CID, state.load_confirmed())
        with redirect_stdout(io.StringIO()):
            self.assertEqual(main(["confirm", "--undo", CID]), 0)
        self.assertNotIn(CID, state.load_confirmed())

    def test_corrupt_file_reads_empty(self):
        os.makedirs(os.path.join(self.tmp, "onspec"))
        with open(os.path.join(self.tmp, "onspec", "confirmations.json"), "w") as f:
            f.write("{nope")
        self.assertEqual(state.load_confirmed(), set())


if __name__ == "__main__":
    unittest.main()
