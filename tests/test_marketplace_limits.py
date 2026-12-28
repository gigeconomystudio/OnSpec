# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""The Omarchy marketplace scans every file of a plugin's commit that could be code or settings, and
refuses a repository with more of them than it can scan whole. The plugin stays well inside that."""
import os
import re
import unittest

from tests import REPO

SKIPPED = {".github", "coverage", "docs", "fixtures", "node_modules", "spec", "specs", "test", "tests"}
SCANNED = {".bash", ".cjs", ".desktop", ".fish", ".js", ".lua", ".mjs", ".pl", ".py", ".qml", ".rb", ".service",
           ".sh", ".sudoers", ".toml", ".yaml", ".yml", ".zsh"}
MOST_FILES, MOST_BYTES, MOST_IN_ONE = 1000, 8 * 1024 * 1024, 512 * 1024      # the marketplace's limits


def scanned():
    """(path, size) of each file the marketplace's scan counts."""
    for folder, folders, files in os.walk(REPO):
        folders[:] = [d for d in folders if d not in (".git", "__pycache__", ".superpowers") and d.lower() not in SKIPPED]
        for name in files:
            path = os.path.join(folder, name)
            if os.path.islink(path):
                continue
            ext = os.path.splitext(name)[1].lower() if not name.startswith(".") or name.count(".") > 1 else ""
            if (ext in SCANNED or "." not in name or os.access(path, os.X_OK)
                    or re.search("install|setup", name, re.I) or (folder == REPO and name.lower().startswith("readme"))):
                yield os.path.relpath(path, REPO), os.path.getsize(path)


class ScanLimitTests(unittest.TestCase):
    def test_the_plugin_is_a_small_part_of_what_the_marketplace_will_scan(self):
        files = list(scanned())
        self.assertLess(len(files), MOST_FILES // 2, "files the marketplace's scan counts")
        self.assertLess(sum(size for _, size in files), MOST_BYTES // 2)
        self.assertEqual([path for path, size in files if size > MOST_IN_ONE], [])

    def test_the_makers_model_lists_are_not_in_the_plugin(self):
        self.assertFalse(os.path.isdir(os.path.join(REPO, "models")))     # they are in OnSpec-models, and the database


if __name__ == "__main__":
    unittest.main()
