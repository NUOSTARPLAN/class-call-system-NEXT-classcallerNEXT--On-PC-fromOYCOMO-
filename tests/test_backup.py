# -*- coding: utf-8 -*-
"""数据备份模块（backup.py）的测试。

分五块：
  1) 备份内容与排除项：logs / backups / update 不进包
  2) 每日自动备份：同一天只备份一次
  3) 滚动保留：只留最近 3 份
  4) 恢复流程：先自动 pre-restore，再写 restore.pending，启动时覆盖
  5) 导出整包：含 data/ 与 version.json；接口权限

所有用例都在临时目录里跑（patch ROOT_DIR / DATA_DIR），不碰真实 data/。
"""
import io
import json
import os
import shutil
import sys
import tempfile
import time
import types
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
sys.path.insert(0, APP_DIR)

import backup  # noqa: E402
from flask import Flask  # noqa: E402


class Sandbox(object):
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="cc-backup-")
        self.data = os.path.join(self.root, "data")
        os.makedirs(self.data)
        os.makedirs(os.path.join(self.data, "logs"))
        os.makedirs(os.path.join(self.data, "sounds"))
        with open(os.path.join(self.data, "config.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"port": 8000}, f)
        with open(os.path.join(self.data, "logs", "app.log"), "w",
                  encoding="utf-8") as f:
            f.write("log line\n")
        with open(os.path.join(self.data, "sounds", "beep.wav"), "wb") as f:
            f.write(b"RIFF0000")
        with open(os.path.join(self.root, "version.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"version": "2.1.0"}, f)
        self._old = (backup.ROOT_DIR, backup.DATA_DIR, backup.BASE_DIR)
        backup.ROOT_DIR = self.root
        backup.DATA_DIR = self.data
        backup.BASE_DIR = os.path.join(self.root, "2.1.0")
        # 让每次备份文件名可预测且互不重名
        self._seq = 0
        self._old_ts = backup._timestamp
        backup._timestamp = self._next_ts

    def _next_ts(self):
        self._seq += 1
        # 用真实日期做前缀（ensure_daily_backup 按当天日期判断），序号保证不重名
        return time.strftime("%Y%m%d") + "-%06d" % self._seq

    def cleanup(self):
        backup._timestamp = self._old_ts
        backup.ROOT_DIR, backup.DATA_DIR, backup.BASE_DIR = self._old
        shutil.rmtree(self.root, ignore_errors=True)

    def path(self, *parts):
        return os.path.join(self.data, *parts)


class Base(unittest.TestCase):
    def setUp(self):
        self.box = Sandbox()
        self.addCleanup(self.box.cleanup)


class CreateTest(Base):
    def test_create_backup_contains_data_and_excludes(self):
        name = backup.create_backup("unit")
        self.assertTrue(name.startswith("backup-"))
        self.assertIn("unit", name)
        path = self.box.path("backups", name)
        self.assertTrue(os.path.isfile(path))
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
        self.assertIn("config.json", names)
        self.assertIn("sounds/beep.wav", names)
        self.assertNotIn("logs/app.log", names)
        self.assertFalse(any(n.startswith("backups/") for n in names))
        self.assertFalse(any(n.startswith("update/") for n in names))

    def test_list_backups_fields(self):
        backup.create_backup("a")
        items = backup.list_backups()
        self.assertEqual(len(items), 1)
        for key in ("name", "size", "mtime"):
            self.assertIn(key, items[0])
        self.assertGreater(items[0]["size"], 0)

    def test_rolling_keeps_three(self):
        for i in range(5):
            backup.create_backup("n%d" % i)
        items = backup.list_backups()
        self.assertEqual(len(items), 3)
        # 最新的一份（第 5 次）还在，最早的两份被删
        names = [it["name"] for it in items]
        self.assertTrue(any("n4" in n for n in names))
        self.assertFalse(any("n0" in n for n in names))
        self.assertFalse(any("n1" in n for n in names))

    def test_sqlite_db_is_snapshotted(self):
        """app.db 用 SQLite backup API 打包，包里的库可直接打开。"""
        import sqlite3
        db = self.box.path("app.db")
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE t (x INTEGER)")
        conn.execute("INSERT INTO t VALUES (42)")
        conn.commit()
        conn.close()

        name = backup.create_backup("db")
        with zipfile.ZipFile(self.box.path("backups", name)) as zf:
            self.assertIn("app.db", zf.namelist())
            payload = zf.read("app.db")
        tmp_db = self.box.path("check.db")
        with open(tmp_db, "wb") as f:
            f.write(payload)
        conn = sqlite3.connect(tmp_db)
        try:
            self.assertEqual(conn.execute("SELECT x FROM t").fetchone()[0], 42)
        finally:
            conn.close()

    def test_ensure_daily_backup_once_per_day(self):
        self.assertTrue(backup.ensure_daily_backup())
        self.assertFalse(backup.ensure_daily_backup())
        self.assertEqual(len(backup.list_backups()), 1)

    def test_manual_backup_does_not_block_daily(self):
        backup.create_backup("manual")
        self.assertTrue(backup.ensure_daily_backup())
        self.assertEqual(len(backup.list_backups()), 2)


class RestoreTest(Base):
    def test_restore_pending_then_apply(self):
        name = backup.create_backup("origin")
        # 备份后再改数据，恢复应该回到备份时的内容
        with open(self.box.path("config.json"), "w", encoding="utf-8") as f:
            json.dump({"port": 9999}, f)

        result = backup.restore_backup(name)
        self.assertEqual(result["name"], name)
        self.assertTrue(result["pre"].startswith("backup-"))
        pending = self.box.path("update", "restore.pending")
        self.assertTrue(os.path.isfile(pending))
        with open(pending, "r", encoding="utf-8") as f:
            data = json.load(f)
        self.assertEqual(data["name"], name)
        self.assertEqual(data["pre"], result["pre"])

        applied = backup.apply_pending_restore()
        self.assertTrue(applied["applied"])
        self.assertEqual(applied["name"], name)
        with open(self.box.path("config.json"), "r", encoding="utf-8") as f:
            self.assertEqual(json.load(f)["port"], 8000)
        self.assertFalse(os.path.isfile(pending))
        self.assertTrue(os.path.isfile(self.box.path("update", "restore.done.json")))

    def test_restore_rejects_unknown_name(self):
        with self.assertRaises(ValueError):
            backup.restore_backup("backup-nope.zip")

    def test_restore_rejects_traversal(self):
        with self.assertRaises(ValueError):
            backup.restore_backup("../backup-20260101-000000.zip")

    def test_apply_without_pending_is_noop(self):
        result = backup.apply_pending_restore()
        self.assertFalse(result["applied"])
        self.assertEqual(result["reason"], "no_pending")

    def test_restore_sqlite_db(self):
        """app.db 按快照恢复，且旧 -wal/-shm 不残留。"""
        import sqlite3
        db = self.box.path("app.db")

        def set_value(value):
            conn = sqlite3.connect(db)
            try:
                conn.execute("CREATE TABLE IF NOT EXISTS t (x INTEGER)")
                conn.execute("DELETE FROM t")
                conn.execute("INSERT INTO t VALUES (?)", (value,))
                conn.commit()
            finally:
                conn.close()

        set_value(1)
        name = backup.create_backup("db")
        set_value(2)
        # 造两个假的 WAL/SHM 文件，恢复后必须被清掉
        for suffix in ("-wal", "-shm"):
            with open(db + suffix, "wb") as f:
                f.write(b"stale")
        backup.restore_backup(name)
        backup.apply_pending_restore()
        conn = sqlite3.connect(db)
        try:
            self.assertEqual(conn.execute("SELECT x FROM t").fetchone()[0], 1)
        finally:
            conn.close()
        self.assertFalse(os.path.exists(db + "-wal"))
        self.assertFalse(os.path.exists(db + "-shm"))

    def test_restore_oldest_backup_still_possible(self):
        """恢复最旧的一份：pre-restore 备份不能把要恢复的目标挤掉，且仍只留 3 份。"""
        names = [backup.create_backup("n%d" % i) for i in range(3)]
        result = backup.restore_backup(names[0])
        self.assertEqual(result["name"], names[0])
        self.assertEqual(len(backup.list_backups()), 3)
        applied = backup.apply_pending_restore()
        self.assertTrue(applied["applied"])

    def test_restore_keeps_backups_and_update_untouched(self):
        """备份包里即使有 backups/update 也不会覆盖当前运行状态。"""
        name = backup.create_backup("origin")
        zip_path = self.box.path("backups", name)
        # 往备份包里塞一条 backups/old.zip（模拟历史包），恢复时必须忽略
        with zipfile.ZipFile(zip_path, "a") as zf:
            zf.writestr("backups/old.zip", b"old")
            zf.writestr("update/restore.pending", b"{}")
        backup.restore_backup(name)
        backup.apply_pending_restore()
        self.assertFalse(os.path.exists(self.box.path("backups", "old.zip")))


class ExportTest(Base):
    def test_export_bundle_content(self):
        path = backup.export_bundle()
        self.addCleanup(lambda: os.path.isfile(path) and os.remove(path))
        self.assertTrue(os.path.isfile(path))
        with zipfile.ZipFile(path) as zf:
            names = zf.namelist()
        self.assertIn("data/config.json", names)
        self.assertIn("data/sounds/beep.wav", names)
        self.assertIn("version.json", names)
        self.assertFalse(any(n.startswith("data/logs/") for n in names))
        self.assertFalse(any(n.startswith("data/backups/") for n in names))


class ApiTest(Base):
    @classmethod
    def setUpClass(cls):
        cls.app = Flask(__name__)
        cls.app.config["TESTING"] = True
        cls.app.register_blueprint(backup.backup_bp)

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

    def test_list_create_restore_flow(self):
        r = self.client.get("/api/backup/list")
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["backups"], [])

        r = self.client.post("/api/backup/create", json={})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        name = r.get_json()["name"]
        self.assertEqual(len(r.get_json()["backups"]), 1)
        self.assertEqual(self.audits[0][0], "backup_create")

        r = self.client.post("/api/backup/restore", json={"name": name})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()["need_restart"])

    def test_export_route_serves_zip(self):
        r = self.client.get("/api/backup/export")
        self.assertEqual(r.status_code, 200)
        self.assertIn("application/zip", r.headers.get("Content-Type", ""))
        with zipfile.ZipFile(io.BytesIO(r.data)) as zf:
            names = zf.namelist()
        self.assertIn("data/config.json", names)
        self.assertIn("version.json", names)

    def test_restore_unknown_is_400(self):
        r = self.client.post("/api/backup/restore", json={"name": "backup-x.zip"})
        self.assertEqual(r.status_code, 400)

    def test_non_admin_rejected(self):
        self.login.current_user = lambda: {"id": "2", "username": "t",
                                           "is_admin": False}
        for path in ("/api/backup/list",):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 403)
        r = self.client.post("/api/backup/create", json={})
        self.assertEqual(r.status_code, 403)


if __name__ == "__main__":
    unittest.main()
