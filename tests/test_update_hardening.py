# -*- coding: utf-8 -*-
"""v3.0.04 regression tests for update/OTA hardening."""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
sys.path.insert(0, APP_DIR)
import update  # noqa: E402


class VersionAndChannelTest(unittest.TestCase):
    def test_prerelease_is_older_than_same_core_release(self):
        self.assertFalse(update._is_newer("2.0.10-beta.2", "2.0.10"))
        self.assertTrue(update._is_newer("2.0.10", "2.0.10-beta.2"))
        self.assertFalse(update._is_newer("2.0.10-beta", "2.0.10"))
        self.assertTrue(update._is_newer("2.0.10-rc.1", "2.0.10-beta.2"))
        self.assertTrue(update._is_newer("2.0.10-beta.10", "2.0.10-beta.2"))
        self.assertFalse(update._is_newer("2.0.10-beta.2", "2.0.10-beta.10"))
        self.assertTrue(update._is_newer("2.0.11-beta.1", "2.0.10"))
        self.assertFalse(update._is_newer("2.0.10", "2.0.10+build.9"))
        self.assertFalse(update._is_newer("2.0.10+build.9", "2.0.10"))

    def test_channel_rank_uses_newer_visible_stable(self):
        channels = {
            "dev": {"version": "3.0.03", "channel": "dev", "tag": "v3.0.03"},
            "stable": {"version": "3.0.04", "channel": "stable", "tag": "v3.0.04",
                       "zip_url": "https://example/stable.zip"},
        }
        with mock.patch.object(update, "_load_channels", return_value=channels), \
                mock.patch.object(update, "_find_latest_api") as api:
            got = update._find_latest("dev")
            beta = update._find_latest("beta")
            stable = update._find_latest("stable")
        api.assert_not_called()
        self.assertEqual(got["version"], "3.0.04")
        self.assertEqual(got["channel"], "stable")
        self.assertEqual(beta["version"], "3.0.04")
        # stable 只收 stable，不会被 dev 的版本反向覆盖。
        self.assertEqual(stable["version"], "3.0.04")

    def test_missing_channel_in_manifest_falls_back_to_api(self):
        sentinel = {"version": "3.0.04", "tag": "v3.0.04", "zip_url": "u"}
        with mock.patch.object(update, "_load_channels", return_value={"beta": {"version": "3.0.04"}}), \
                mock.patch.object(update, "_find_latest_api", return_value=sentinel) as api:
            got = update._find_latest("stable")
        api.assert_called_once_with("stable")
        self.assertIs(got, sentinel)

    def test_env_metadata_is_preserved(self):
        channels = {"stable": {"version": "3.0.04", "channel": "stable", "tag": "v3.0.04",
                               "env_asset": "env-3.0.04.zip", "env_tag": "v3.0.04",
                               "env_files": 12, "env_bytes": 345, "env_sha256": "a" * 64}}
        with mock.patch.object(update, "_load_channels", return_value=channels):
            got = update._find_latest("stable")
        self.assertEqual(got["env_asset"], "env-3.0.04.zip")
        self.assertEqual(got["env_bytes"], 345)
        self.assertEqual(got["env_sha256"], "a" * 64)

    def test_download_candidates_always_append_direct_fallback(self):
        bases = ["https://p1/", "https://p2/", "https://p3/", "https://p4/",
                 "https://p5/", "https://p6/", "https://p7/"]
        got = update._download_candidates(bases)
        self.assertEqual(got, bases[:6] + [""])
        self.assertEqual(update._download_candidates(got), bases[:6] + [""])


class InstallZipSafetyTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ota-hardening-")
        self.old_root = update.ROOT_DIR
        update.ROOT_DIR = self.root

    def tearDown(self):
        update.ROOT_DIR = self.old_root
        shutil.rmtree(self.root, ignore_errors=True)

    def _zip(self, top):
        fd, path = tempfile.mkstemp(suffix=".zip", dir=self.root)
        os.close(fd)
        with zipfile.ZipFile(path, "w") as z:
            z.writestr(top + "/app.py", "# fake app\n")
        return path

    def test_rejects_path_traversal_version(self):
        zp = self._zip("3.0.04")
        outside = os.path.join(os.path.dirname(self.root), "outside-v304")
        with self.assertRaises(RuntimeError):
            update._install_zip(zp, "../outside-v304")
        self.assertFalse(os.path.exists(outside))
        os.remove(zp)

    def test_rejects_missing_requested_version_dir(self):
        zp = self._zip("9.9.9")
        with self.assertRaises(RuntimeError):
            update._install_zip(zp, "3.0.04")
        self.assertFalse(os.path.isdir(os.path.join(self.root, "9.9.9")))
        os.remove(zp)

    def test_valid_zip_installs_to_version_dir(self):
        zp = self._zip("3.0.04")
        version, _ = update._install_zip(zp, "3.0.04")
        self.assertEqual(version, "3.0.04")
        self.assertTrue(os.path.isfile(os.path.join(self.root, "3.0.04", "app.py")))
        os.remove(zp)


class EnvChecksumTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ota-env-")
        self.old = (update.ROOT_DIR, update.DATA_DIR)
        update.ROOT_DIR = self.root
        update.DATA_DIR = os.path.join(self.root, "data")

    def tearDown(self):
        update.ROOT_DIR, update.DATA_DIR = self.old
        shutil.rmtree(self.root, ignore_errors=True)

    def test_env_sha256_mismatch_removes_download(self):
        def fake_download(url, dest, *a, **kw):
            with open(dest, "wb") as f:
                f.write(b"corrupted")
        info = {"env_asset": "env.zip", "env_url": "https://example.invalid/env.zip",
                "env_sha256": "0" * 64, "tag": "v3.0.04"}
        with mock.patch.object(update, "_cdn_speedtest", return_value=[""]), \
                mock.patch.object(update, "_download", side_effect=fake_download):
            with self.assertRaises(RuntimeError):
                update._download_env(info, "3.0.04")
        cache = os.path.join(self.root, "data", "update_cache")
        self.assertFalse(os.path.exists(os.path.join(cache, "env_3.0.04.zip")))


class UploadRetryUiTest(unittest.TestCase):
    def test_failed_upload_clears_busy_state_in_both_copies(self):
        here = os.path.dirname(HERE)
        for rel in ("2.0.0/static/update.js", "portal/pages/static/update.js"):
            text = open(os.path.join(here, rel), encoding="utf-8").read()
            self.assertIn("catch (e) { setBusy(false); unlockUI();", text, rel)


if __name__ == "__main__":
    unittest.main()
