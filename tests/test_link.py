# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""onspec on PATH: a link in ~/.local/bin, made by the panel, never over someone else's onspec."""
import os
import tempfile
import unittest

from onspec.link import link_command


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.bin = os.path.join(self.tmp.name, "bin")
        self.target = os.path.join(self.tmp.name, "plugin", "bin", "onspec")
        os.makedirs(os.path.dirname(self.target))
        open(self.target, "w").close()
        self.link = os.path.join(self.bin, "onspec")

    def test_makes_the_folder_and_the_link(self):
        self.assertEqual(link_command(self.target, self.bin), "linked")
        self.assertEqual(os.readlink(self.link), self.target)

    def test_running_again_changes_nothing(self):
        link_command(self.target, self.bin)
        self.assertEqual(link_command(self.target, self.bin), "already")

    def test_replaces_a_link_to_another_onspec_or_a_dangling_one(self):
        os.makedirs(self.bin)
        os.symlink("/gone/onspec/bin/onspec", self.link)
        self.assertEqual(link_command(self.target, self.bin), "linked")
        self.assertEqual(os.readlink(self.link), self.target)

    def test_never_touches_someone_elses_onspec(self):
        os.makedirs(self.bin)
        with open(self.link, "w") as f:
            f.write("#!/bin/sh\necho mine\n")
        self.assertEqual(link_command(self.target, self.bin), "skipped")
        self.assertEqual(open(self.link).read(), "#!/bin/sh\necho mine\n")
        os.remove(self.link)
        os.symlink("/usr/bin/true", self.link)
        self.assertEqual(link_command(self.target, self.bin), "skipped")
        self.assertEqual(os.readlink(self.link), "/usr/bin/true")
