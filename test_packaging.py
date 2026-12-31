import tempfile
import unittest
from pathlib import Path

from lint_packaging import check


class PackagingTest(unittest.TestCase):
    def test_installed_commands(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "src").mkdir()
            modules = ["git_auto_updater", "git_multi_updater", "git_updater_core"]
            for name in modules + ["unshipped_example"]:
                (root / "src" / (name + ".py")).write_text("def main(): pass", encoding="utf-8")
            setup = "setup(package_dir={'': 'src'}, py_modules=%r, entry_points={'console_scripts': %r})"
            entries = ["git-auto-updater = git_auto_updater:main", "git-multi-updater=git_multi_updater:main"]
            manifest = root / "setup.py"
            manifest.write_text(setup % (modules, entries), encoding="utf-8")
            check(root)
            manifest.write_text(setup % (modules[:-1], entries), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "git_updater_core"):
                check(root)
            manifest.write_text(setup % (modules, entries[:1]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "git-multi-updater"):
                check(root)
