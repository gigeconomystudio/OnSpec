# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Enforces docs/licensing.md: stdlib only, licence headers, licence file."""
import ast
import os
import sys
import unittest

from tests import REPO

SPDX = "# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0"


def python_files():
    for top in ("engine", "tests"):
        for dirpath, dirnames, filenames in os.walk(os.path.join(REPO, top)):
            dirnames[:] = [d for d in dirnames if d not in ("fixtures", "__pycache__")]
            for name in filenames:
                if name.endswith(".py"):
                    yield os.path.join(dirpath, name)


class LicensingTests(unittest.TestCase):
    def test_engine_imports_only_stdlib(self):
        allowed = set(sys.stdlib_module_names) | {"onspec", "tests"}
        bad = []
        for path in python_files():
            with open(path) as f:
                tree = ast.parse(f.read(), path)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    names = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.level == 0:
                    names = [node.module or ""]
                else:
                    continue
                for name in names:
                    if name.split(".")[0] not in allowed:
                        bad.append(f"{os.path.relpath(path, REPO)}: {name}")
        self.assertEqual(bad, [])

    def test_spdx_headers(self):
        files = list(python_files()) + [os.path.join(REPO, "bin", "onspec")]
        missing = []
        for path in files:
            with open(path) as f:
                lines = f.read().splitlines()
            if lines and lines[0].startswith("#!"):
                lines = lines[1:]
            if not lines or lines[0] != SPDX:
                missing.append(os.path.relpath(path, REPO))
        self.assertEqual(missing, [])

    def test_license_file(self):
        with open(os.path.join(REPO, "LICENSE")) as f:
            text = f.read()
        self.assertIn("PolyForm Noncommercial License 1.0.0", text)
        self.assertIn("Required Notice: Copyright Gig Economy", text)


if __name__ == "__main__":
    unittest.main()


class PrivacyGuardTests(unittest.TestCase):
    """The repository is public: no real MAC address may be committed."""
    FAKE_MACS = {"00:00:00:00:00:00", "02:00:00:00:00:01", "00:11:22:33:44:55"}

    def test_no_real_mac_addresses_in_tracked_files(self):
        import re
        import subprocess
        files = subprocess.run(["git", "-C", REPO, "ls-files"], capture_output=True,
                               text=True).stdout.splitlines()
        mac = re.compile(r"\b(?:[0-9a-f]{2}:){5}[0-9a-f]{2}\b", re.I)
        found = []
        for rel in files:
            path = os.path.join(REPO, rel)
            if not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                text = f.read().decode("latin-1")
            for m in mac.findall(text):
                if m.lower() not in self.FAKE_MACS:
                    found.append(rel)
        self.assertEqual(sorted(set(found)), [])
