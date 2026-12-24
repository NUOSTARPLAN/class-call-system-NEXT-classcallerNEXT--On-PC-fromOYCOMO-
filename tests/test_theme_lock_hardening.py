# -*- coding: utf-8 -*-
"""v3.0.05: Windows file lock must never destroy the old theme or falsely clear active."""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "2.0.0"))
import theme  # noqa: E402


def _package(version, css_color="#111111", extra="v1"):
    files = {
        "plugin.json": json.dumps({"id": "locktheme", "name": "Lock Test",
                                   "version": version, "css": "theme.css"}),
        "theme.css": "html[data-theme=\"locktheme\"] { --primary: %s; }" % css_color,
        "extra.txt": extra,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, text in files.items():
            zf.writestr(name, text)
    return buf.getvalue()


@unittest.skipUnless(os.name == "nt", "Windows share-mode locking regression")
class ThemeLockHardeningTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="cc-theme-lock-")
        self.old_data = theme.DATA_DIR
        self.old_get = theme._config_getter
        self.old_save = theme._config_saver
        self.cfg = {"theme": ""}
        theme.DATA_DIR = self.tmp
        theme.init(lambda: self.cfg, lambda c: self.cfg.update(c))
        theme.list_plugins(refresh=True)

    def tearDown(self):
        theme.DATA_DIR = self.old_data
        theme._config_getter = self.old_get
        theme._config_saver = self.old_save
        theme.list_plugins(refresh=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def root(self):
        return os.path.join(self.tmp, "plugins")

    def read(self, path):
        with open(path, "rb") as f:
            return f.read()

    def test_overwrite_and_delete_hold_lock_then_rollback_or_complete(self):
        theme.import_package(_package("1.0", "#111111", "old"))
        theme.set_active("locktheme")
        folder = os.path.join(self.root(), "locktheme")
        css = os.path.join(folder, "theme.css")
        manifest = os.path.join(folder, "plugin.json")
        old_css, old_manifest, old_extra = self.read(css), self.read(manifest), self.read(os.path.join(folder, "extra.txt"))

        # Lock a file within the old package: replacing any file/dir must fail atomically.
        with open(css, "rb"):
            with self.assertRaises(ValueError):
                theme.import_package(_package("2.0", "#222222", "new"), overwrite=True)
            self.assertEqual(theme.active_id(), "locktheme")
            self.assertEqual(theme.get_plugin("locktheme")["version"], "1.0")
            self.assertEqual(self.read(css), old_css)
            self.assertEqual(self.read(manifest), old_manifest)
            self.assertEqual(self.read(os.path.join(folder, "extra.txt")), old_extra)
            self.assertEqual(sorted(os.listdir(self.root())), ["locktheme"])

        plug, replaced = theme.import_package(_package("2.0", "#222222", "new"), overwrite=True)
        self.assertTrue(replaced)
        self.assertEqual(plug["version"], "2.0")
        self.assertEqual(theme.get_plugin("locktheme")["version"], "2.0")
        self.assertEqual(theme.active_id(), "locktheme")
        self.assertIn(b"#222222", self.read(css))
        self.assertEqual(self.read(os.path.join(folder, "extra.txt")), b"new")
        self.assertEqual(sorted(os.listdir(self.root())), ["locktheme"])

        # Delete under lock: old package and active stay intact.
        with open(css, "rb"):
            with self.assertRaises(ValueError):
                theme.delete_package("locktheme")
            self.assertEqual(theme.active_id(), "locktheme")
            self.assertIsNotNone(theme.get_plugin("locktheme"))
            self.assertIn(b"#222222", self.read(css))
            self.assertEqual(sorted(os.listdir(self.root())), ["locktheme"])

        self.assertEqual(theme.delete_package("locktheme"), "locktheme")
        self.assertEqual(theme.active_id(), "")
        self.assertIsNone(theme.get_plugin("locktheme"))
        self.assertEqual(os.listdir(self.root()), [])

    @unittest.skipUnless(os.name == "nt", "Windows cleanup locking regression")
    def test_cleanup_of_moved_trash_failure_is_not_reported_as_delete_failure(self):
        theme.import_package(_package("1.0"))
        theme.set_active("locktheme")
        real_rmtree = shutil.rmtree

        def refuse(path, *a, **kw):
            if os.path.basename(path).startswith((".import-old-", ".delete-")):
                raise PermissionError("simulated cleanup lock")
            return real_rmtree(path, *a, **kw)

        with mock.patch.object(theme.shutil, "rmtree", side_effect=refuse):
            plug, _ = theme.import_package(_package("2.0", "#222222", "new"), overwrite=True)
            self.assertEqual(plug["version"], "2.0")
            self.assertEqual(theme.active_id(), "locktheme")
            theme.delete_package("locktheme")
            self.assertEqual(theme.active_id(), "")
        # Hidden tombstones are ignored by plugin discovery; normal cleanup succeeds.
        self.assertIsNone(theme.get_plugin("locktheme"))


if __name__ == "__main__":
    unittest.main()
