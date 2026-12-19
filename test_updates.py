import asyncio
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import updates


def git(cwd, *args):
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", *args],
                   cwd=cwd, check=True, capture_output=True)


class Versions(unittest.TestCase):
    def test_compares_numbers_not_text(self):
        self.assertTrue(updates.is_newer("v1.10.0", "1.9.9"))
        self.assertTrue(updates.is_newer("v1.0.1", "1.0.0"))
        self.assertFalse(updates.is_newer("v1.0.0", "1.0.0"))
        self.assertFalse(updates.is_newer("v0.9.0", "1.0.0"))
        self.assertFalse(updates.is_newer("nightly", "1.0.0"))


class UpdateClone(unittest.TestCase):
    def test_moves_forward_to_the_release_and_keeps_local_changes(self):
        with tempfile.TemporaryDirectory() as root:
            origin, clone = Path(root, "origin"), Path(root, "clone")
            origin.mkdir()
            git(origin, "init", "-q", "-b", "main")
            (origin / "a.txt").write_text("1\n")
            git(origin, "add", "a.txt")
            git(origin, "commit", "-q", "-m", "one")
            git(root, "clone", "-q", str(origin), str(clone))
            (origin / "a.txt").write_text("2\n")
            git(origin, "commit", "-q", "-am", "two")
            git(origin, "tag", "-a", "v1.0.1", "-m", "1.0.1")
            (origin / "a.txt").write_text("3\n")
            git(origin, "commit", "-q", "-am", "unreleased")
            (clone / "mine.txt").write_text("keep\n")
            with mock.patch.object(updates, "HOME", clone):
                asyncio.run(updates.update_to("v1.0.1"))
            self.assertEqual((clone / "a.txt").read_text(), "2\n")
            self.assertEqual((clone / "mine.txt").read_text(), "keep\n")

    def test_refuses_without_a_clone(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(updates, "HOME", Path(root)):
            with self.assertRaises(ValueError):
                asyncio.run(updates.update_to("v1.0.1"))


if __name__ == "__main__":
    unittest.main()
