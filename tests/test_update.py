# -*- coding: utf-8 -*-
"""OTA 更新模块（update.py）回滚与启动健康检查的测试。

分四块：
  1) 版本号比较：v 前缀 / 多段 / 预发布后缀
  2) 回滚记录：安装前写 rollback.json；启动成功写 boot_ok.json
  3) 启动健康检查：未 boot_ok 计数；连续 3 次自动回退并写 last_rollback.json
  4) 回退接口：状态查询、管理员权限、非法目录拒绝

所有用例都在临时目录里跑（patch ROOT_DIR / DATA_DIR / BASE_DIR），不碰真实 data/。
"""
import json
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
sys.path.insert(0, APP_DIR)

import update  # noqa: E402
from flask import Flask  # noqa: E402


class Sandbox(object):
    """隔离的程序根目录：两个带 app.py 的版本目录 + data 目录。"""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="ota-update-")
        self.data = os.path.join(self.root, "data")
        os.makedirs(self.data)
        for version in ("2.1.0", "2.0.0", "1.9.0"):
            folder = os.path.join(self.root, version)
            os.makedirs(folder)
            with open(os.path.join(folder, "app.py"), "w", encoding="utf-8") as f:
                f.write("# fake app\n")
        # 无 app.py 的目录：回退时必须拒绝
        os.makedirs(os.path.join(self.root, "9.9.9"))
        self.write_version("2.1.0")
        self._old = (update.ROOT_DIR, update.DATA_DIR, update.BASE_DIR)
        update.ROOT_DIR = self.root
        update.DATA_DIR = self.data
        update.BASE_DIR = os.path.join(self.root, "2.1.0")

    def write_version(self, version):
        with open(os.path.join(self.root, "version.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"app_name": "班级叫号器", "version": version}, f,
                      ensure_ascii=False)

    def read_version(self):
        with open(os.path.join(self.root, "version.json"), "r",
                  encoding="utf-8") as f:
            return json.load(f).get("version")

    def update_path(self, name):
        return os.path.join(self.data, "update", name)

    def cleanup(self):
        update.ROOT_DIR, update.DATA_DIR, update.BASE_DIR = self._old
        shutil.rmtree(self.root, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.box = Sandbox()
        self.addCleanup(self.box.cleanup)


class VersionTest(Base):
    """版本号比较。"""

    def test_parse_basic(self):
        self.assertEqual(update._parse_ver("2.0.10"), (2, 0, 10))
        self.assertEqual(update._parse_ver("v2.0.1"), (2, 0, 1))
        self.assertEqual(update._parse_ver("2.0.0"), (2,))
        self.assertEqual(update._parse_ver(""), ())

    def test_parse_beta_suffix(self):
        self.assertEqual(update._parse_ver("v2.0.10-beta"), (2, 0, 10))
        # 预发布后缀里的数字按段解析（沿用现有实现），只保证比较方向正确
        self.assertTrue(update._is_newer("2.0.10-beta.2", "2.0.9"))

    def test_is_newer(self):
        self.assertTrue(update._is_newer("2.0.10", "2.0.9"))
        self.assertFalse(update._is_newer("2.0.9", "2.0.10"))
        self.assertFalse(update._is_newer("2.0.0", "2.0"))
        self.assertTrue(update._is_newer("v2.1", "2.0.99"))


class UpdateSourceTest(unittest.TestCase):
    """更新检测必须查当前维护仓库，不能退回已归档的旧上游。"""
    NEW_REPO = "NUOSTARPLAN/class-call-system-NEXT-classcallerNEXT--On-PC-fromOYCOMO-"
    OLD_REPO = "github-xiaoli/class-call-system"

    def test_repo_constants_point_to_maintained_repo(self):
        self.assertEqual(update.GITHUB_REPO, self.NEW_REPO)
        self.assertEqual(update.GITHUB_API, "https://api.github.com/repos/" + self.NEW_REPO)
        self.assertEqual(update.GITHUB_WEB, "https://github.com/" + self.NEW_REPO)
        self.assertNotEqual(update.GITHUB_REPO, self.OLD_REPO)

    def test_channels_urls_use_new_repo_and_maintenance_branch(self):
        self.assertEqual(update.GITHUB_CHANNELS_BRANCH, "CCS-COMO-V3.0.0.1")
        self.assertEqual(len(update.CHANNELS_JSON_URLS), 4)
        branch = update.GITHUB_CHANNELS_BRANCH
        for url in update.CHANNELS_JSON_URLS:
            self.assertNotIn(self.OLD_REPO, url)
            self.assertIn(self.NEW_REPO, url)
            self.assertIn("/" + branch + "/channels.json", url.replace("@", "/"))
        expected_raw = "https://raw.githubusercontent.com/%s/%s/channels.json" % (self.NEW_REPO, branch)
        self.assertEqual(update.CHANNELS_JSON_URLS[0], expected_raw)
        self.assertIn("cdn.jsdelivr.net/gh/%s@%s/channels.json" % (self.NEW_REPO, branch),
                      update.CHANNELS_JSON_URLS[1])
        self.assertEqual(update.CHANNELS_JSON_URLS[2], "https://gh-proxy.com/" + expected_raw)
        self.assertEqual(update.CHANNELS_JSON_URLS[3], "https://ghfast.top/" + expected_raw)

    def test_load_channels_keeps_highest_version_from_each_mirror(self):
        zip_new = "https://github.com/%s/releases/download/v3.0.02/classcaller-3.0.02.zip" % self.NEW_REPO
        newest = {"stable": {"version": "3.0.02", "tag": "v3.0.02", "zip_url": zip_new,
                             "channel": "stable", "notes": "new"}}
        older = {"stable": {"version": "3.0.01", "tag": "v3.0.01", "zip_url": "old-url",
                            "channel": "stable", "notes": "old"}}
        saved_cache = dict(update._CH_CACHE)
        update._CH_CACHE.update({"data": None, "time": 0.0})
        try:
            calls = []

            def fake_http(url, timeout=6, retries=1):
                calls.append(url)
                # 第一路镜像故意返回旧缓存，其余返回新清单。
                data = older if len(calls) == 1 else newest
                return json.dumps(data, ensure_ascii=False)

            with mock.patch.object(update, "_http_get", side_effect=fake_http):
                merged = update._load_channels()
            self.assertEqual(len(calls), 4)
            self.assertEqual(merged["stable"]["version"], "3.0.02")
            self.assertEqual(merged["stable"]["tag"], "v3.0.02")
            self.assertEqual(merged["stable"]["zip_url"], zip_new)
        finally:
            update._CH_CACHE.update(saved_cache)

    def test_find_latest_prefers_channels_without_hitting_api(self):
        info = {"version": "3.0.02", "channel": "stable", "tag": "v3.0.02",
                "zip_asset": "classcaller-3.0.02.zip", "zip_url": "https://example.invalid/new.zip",
                "info_url": "https://example.invalid/release-info.json", "notes": "hello"}
        with mock.patch.object(update, "_load_channels", return_value={"stable": info}), \
                mock.patch.object(update, "_find_latest_api") as api_mock:
            result = update._find_latest("stable")
        api_mock.assert_not_called()
        self.assertEqual(result["version"], "3.0.02")
        self.assertEqual(result["zip_url"], info["zip_url"])

    def test_find_latest_falls_back_to_maintained_repo_api(self):
        info = {"version": "3.0.02", "channel": "stable", "tag": "v3.0.02",
                "zip_asset": "classcaller-3.0.02.zip", "zip_url": "https://example.invalid/new.zip",
                "info_url": "https://example.invalid/release-info.json", "notes": "hello"}
        with mock.patch.object(update, "_load_channels", return_value=None), \
                mock.patch.object(update, "_find_latest_api", return_value=info) as api_mock:
            result = update._find_latest("stable")
        api_mock.assert_called_once_with("stable")
        self.assertEqual(result["version"], "3.0.02")
        self.assertEqual(update.GITHUB_API, "https://api.github.com/repos/" + self.NEW_REPO)

    def test_github_api_proxy_also_uses_new_repo(self):
        calls = []

        def fake_http(url, timeout=15, retries=1):
            calls.append(url)
            if len(calls) == 1:
                raise OSError("direct connection failed")
            return json.dumps([{"tag_name": "v3.0.02"}])

        with mock.patch.object(update, "_http_get", side_effect=fake_http):
            result = update._github_api("/releases?per_page=50")
        expected = "/repos/" + self.NEW_REPO + "/releases?per_page=50"
        self.assertEqual(calls, ["https://api.github.com" + expected,
                                 "https://gh-proxy.com/https://api.github.com" + expected])
        self.assertEqual(result, [{"tag_name": "v3.0.02"}])
        self.assertNotIn(self.OLD_REPO, " ".join(calls))


class RollbackRecordTest(Base):
    """安装前写回滚记录 / 启动成功写 boot_ok。"""

    def test_record_rollback_writes_json(self):
        update._record_rollback("2.1.0")
        path = self.box.update_path("rollback.json")
        self.assertTrue(os.path.isfile(path))
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["from"], "2.1.0")
        self.assertEqual(data["to"], "2.1.0")
        self.assertTrue(os.path.isfile(os.path.join(data["dir"], "app.py")))
        self.assertIn("ts", data)

    def test_record_rollback_clears_old_boot_ok(self):
        update.mark_boot_ok()
        self.assertTrue(os.path.isfile(self.box.update_path("boot_ok.json")))
        update._record_rollback("2.1.1")
        self.assertFalse(os.path.isfile(self.box.update_path("boot_ok.json")))

    def test_mark_boot_ok_writes_and_clears_count(self):
        update._write_boot_fail(2)
        data = update.mark_boot_ok()
        self.assertEqual(data["version"], "2.1.0")
        self.assertTrue(os.path.isfile(self.box.update_path("boot_ok.json")))
        self.assertFalse(os.path.isfile(self.box.update_path("boot_fail.count")))


class BootHealthTest(Base):
    """启动健康检查：连续 3 次失败自动回退。"""

    def _write_rollback(self, old="2.0.0", new="2.1.0"):
        update._write_json_file(self.box.update_path("rollback.json"), {
            "from": old, "to": new,
            "dir": os.path.join(self.box.root, old),
            "ts": 1.0, "time": "2026-12-02 20:00:00",
        })

    def test_no_rollback_is_healthy(self):
        result = update.check_boot_health()
        self.assertTrue(result["checked"])
        self.assertFalse(result["rolled_back"])
        self.assertEqual(result["boot_fail"], 0)

    def test_boot_ok_clears_count(self):
        self._write_rollback()
        update._write_boot_fail(2)
        with open(self.box.update_path("boot_ok.json"), "w", encoding="utf-8") as f:
            f.write("{}")
        result = update.check_boot_health()
        self.assertFalse(result["rolled_back"])
        self.assertEqual(result["boot_fail"], 0)
        self.assertFalse(os.path.isfile(self.box.update_path("boot_fail.count")))

    def test_fail_count_increments(self):
        self._write_rollback()
        r1 = update.check_boot_health()
        self.assertEqual(r1["boot_fail"], 1)
        self.assertFalse(r1["rolled_back"])
        r2 = update.check_boot_health()
        self.assertEqual(r2["boot_fail"], 2)
        self.assertFalse(r2["rolled_back"])
        self.assertEqual(self.box.read_version(), "2.1.0")

    def test_three_failures_roll_back(self):
        self._write_rollback()
        update.check_boot_health()
        update.check_boot_health()
        r3 = update.check_boot_health()
        self.assertTrue(r3["rolled_back"])
        self.assertEqual(r3["version"], "2.0.0")
        self.assertEqual(self.box.read_version(), "2.0.0")
        # 计数清零、回滚记录清除
        self.assertFalse(os.path.isfile(self.box.update_path("boot_fail.count")))
        self.assertFalse(os.path.isfile(self.box.update_path("rollback.json")))
        # 上次回退信息供 UI 提示
        with open(self.box.update_path("last_rollback.json"), "r",
                  encoding="utf-8") as f:
            last = json.load(f)
        self.assertTrue(last["auto"])
        self.assertEqual(last["from"], "2.1.0")
        self.assertEqual(last["to"], "2.0.0")

    def test_stale_record_is_cleared_without_counting(self):
        """只下载/解压、未真正切版本：启动时不能算失败。"""
        update._record_rollback("2.2.0", prepared=True)
        result = update.check_boot_health()
        self.assertFalse(result["rolled_back"])
        self.assertEqual(result["boot_fail"], 0)
        self.assertFalse(os.path.isfile(self.box.update_path("rollback.json")))

    def test_rollback_uses_record_dir_when_version_has_no_dir(self):
        """开发环境：version.json 版本号没有同名目录时，仍能按记录目录回退。"""
        self.box.write_version("2.0.37")
        update._write_json_file(self.box.update_path("rollback.json"), {
            "from": "2.0.37", "to": "2.1.0",
            "dir": os.path.join(self.box.root, "2.0.0"), "ts": 1.0,
        })
        update.check_boot_health()
        update.check_boot_health()
        result = update.check_boot_health()
        self.assertTrue(result["rolled_back"])
        self.assertEqual(result["version"], "2.0.0")
        self.assertEqual(self.box.read_version(), "2.0.0")

    def test_invalid_old_dir_clears_record(self):
        update._write_json_file(self.box.update_path("rollback.json"), {
            "from": "9.9.9", "to": "2.1.0",
            "dir": os.path.join(self.box.root, "9.9.9"), "ts": 1.0,
        })
        for _ in range(2):
            update.check_boot_health()
        result = update.check_boot_health()
        self.assertFalse(result["rolled_back"])
        self.assertEqual(self.box.read_version(), "2.1.0")
        self.assertFalse(os.path.isfile(self.box.update_path("rollback.json")))

    def test_status_reports_versions_and_last_rollback(self):
        self._write_rollback()
        status = update.get_rollback_status()
        self.assertEqual(status["current"], "2.1.0")
        self.assertEqual(status["previous"], "2.0.0")
        versions = [v["version"] for v in status["versions"]]
        self.assertIn("2.0.0", versions)
        self.assertIn("1.9.0", versions)
        self.assertNotIn("9.9.9", versions)      # 没有 app.py 的目录不列出
        self.assertIsNone(status["last_rollback"])


# ---------------------------------------------------------------------------
# 回退接口
# ---------------------------------------------------------------------------
class ApiTest(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = Flask(__name__)
        cls.app.config["TESTING"] = True
        cls.app.register_blueprint(update.update_bp)

    def setUp(self):
        super(ApiTest, self).setUp()
        self.client = self.app.test_client()
        self._old_auth = sys.modules.get("auth")
        self._old_login = sys.modules.get("login")
        self._old_accounts = sys.modules.get("accounts")
        auth = types.ModuleType("auth")
        auth.check_access = lambda: None
        sys.modules["auth"] = auth
        login = types.ModuleType("login")
        login.current_user = lambda: {"id": "1", "username": "admin",
                                      "is_admin": True}
        sys.modules["login"] = login
        self.login = login
        # 审计桩：绝不能写真实 data/app.db
        self.audits = []
        accounts = types.ModuleType("accounts")
        accounts.audit = lambda action, **kw: self.audits.append((action, kw))
        sys.modules["accounts"] = accounts

    def tearDown(self):
        for name, old in (("auth", self._old_auth), ("login", self._old_login),
                          ("accounts", self._old_accounts)):
            sys.modules.pop(name, None)
            if old is not None:
                sys.modules[name] = old
        super(ApiTest, self).tearDown()

    def _as_teacher(self):
        self.login.current_user = lambda: {"id": "2", "username": "teacher",
                                           "is_admin": False}

    def test_status_ok(self):
        r = self.client.get("/api/update/rollback/status")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["current"], "2.1.0")
        self.assertIn("versions", data)

    def test_rollback_to_valid_dir(self):
        r = self.client.post("/api/update/rollback", json={"to": "2.0.0"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["need_restart"])
        self.assertEqual(data["message"], "已切换，请重启程序")
        self.assertEqual(self.box.read_version(), "2.0.0")
        self.assertEqual(self.audits[0][0], "update_rollback")

    def test_rollback_requires_admin(self):
        self._as_teacher()
        r = self.client.post("/api/update/rollback", json={"to": "2.0.0"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.box.read_version(), "2.1.0")

    def test_rollback_rejects_missing_dir(self):
        r = self.client.post("/api/update/rollback", json={"to": "3.3.3"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.box.read_version(), "2.1.0")

    def test_rollback_rejects_dir_without_app(self):
        r = self.client.post("/api/update/rollback", json={"to": "9.9.9"})
        self.assertEqual(r.status_code, 400)
        self.assertIn("app.py", r.get_json()["error"])

    def test_rollback_rejects_same_version(self):
        r = self.client.post("/api/update/rollback", json={"to": "2.1.0"})
        self.assertEqual(r.status_code, 400)

    def test_rollback_rejects_traversal(self):
        r = self.client.post("/api/update/rollback", json={"to": "../evil"})
        self.assertEqual(r.status_code, 400)


if __name__ == "__main__":
    unittest.main()
