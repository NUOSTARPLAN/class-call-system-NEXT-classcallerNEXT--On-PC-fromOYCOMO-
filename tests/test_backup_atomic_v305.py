# -*- coding: utf-8 -*-
"""v3.0.05 备份“整体换名”恢复的原子性与失败回滚回归测试。

重点覆盖：
  1. Windows 下 config.json 被打开时，目录换名失败必须保持整棵新数据树不变；
     关闭句柄后同一份 pending 可以重试成功，并清掉新库遗留的 -wal/-shm。
  2. 换名切换各阶段注入 PermissionError，均回滚到原始目录并保留 pending。
  3. 损坏 zip / 损坏成员 / 路径穿越在安排或提取阶段失败，不触碰原数据。
  4. 成功恢复后 backups/update/logs 原地移入新 data/，旧业务文件完整恢复。

用例全部在临时目录里运行（patch ROOT_DIR / DATA_DIR），不碰真实 data/。
"""
import io
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from unittest import mock


HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import backup  # noqa: E402


ORIGIN_CONFIG = {"port": 8000, "theme": "origin", "note": "旧配置"}
NEW_CONFIG = {"port": 9999, "theme": "new", "note": "新配置"}
DONE_REL = "update/restore.done.json"


def write_bytes(path, payload):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    with open(path, "wb") as f:
        f.write(payload)


def write_json_file(path, obj):
    payload = json.dumps(obj, ensure_ascii=False, indent=2).encode("utf-8")
    write_bytes(path, payload)
    return path


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def read_json_file(path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def snapshot_tree(root):
    """返回 (目录列表, {相对路径: 文件字节})，用于严格比较整棵目录树。"""
    dirs = []
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        filenames.sort()
        for name in dirnames:
            full = os.path.join(dirpath, name)
            dirs.append(os.path.relpath(full, root).replace(os.sep, "/") + "/")
        for name in filenames:
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            files[rel] = read_bytes(full)
    return sorted(dirs), files


class Sandbox(object):
    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="cc-backup-atomic-")
        self.data = os.path.join(self.root, "data")
        os.makedirs(self.data)
        self._old = (backup.ROOT_DIR, backup.DATA_DIR, backup.BASE_DIR)
        backup.ROOT_DIR = self.root
        backup.DATA_DIR = self.data
        backup.BASE_DIR = os.path.join(self.root, "2.0.0")
        self._seq = 0
        self._old_ts = backup._timestamp
        backup._timestamp = self._next_ts

    def _next_ts(self):
        self._seq += 1
        return time.strftime("%Y%m%d") + "-%06d" % self._seq

    def path(self, *parts):
        return os.path.join(self.data, *parts)

    def cleanup(self):
        backup._timestamp = self._old_ts
        backup.ROOT_DIR, backup.DATA_DIR, backup.BASE_DIR = self._old
        last_error = None
        for attempt in range(6):
            try:
                shutil.rmtree(self.root)
                return
            except FileNotFoundError:
                return
            except OSError as exc:
                # Windows 上关闭文件句柄后目录项偶尔延迟释放，短暂重试。
                last_error = exc
                time.sleep(0.05 * (attempt + 1))
        raise last_error


class Base(unittest.TestCase):
    def setUp(self):
        self.box = Sandbox()
        self.addCleanup(self.box.cleanup)

    # ---- 目录与文件快照工具 ----

    def assert_root_clean(self):
        """data 的同级目录不能留下 .cc-restore-* 等临时项。"""
        self.assertEqual(sorted(os.listdir(self.box.root)), ["data"])

    def assert_tree_unchanged(self, before):
        dirs, files = snapshot_tree(self.box.data)
        self.assertEqual(dirs, before[0])
        self.assertEqual(files, before[1])

    def assert_tree_unchanged_except_done(self, before):
        """失败只允许新增/改写 update/restore.done.json，其它字节必须完全一致。"""
        dirs, files = snapshot_tree(self.box.data)
        self.assertEqual(dirs, before[0])
        files_after = dict(files)
        self.assertIn(DONE_REL, files_after)
        done_bytes = files_after.pop(DONE_REL)
        files_before = dict(before[1])
        files_before.pop(DONE_REL, None)
        self.assertEqual(files_after, files_before)
        return json.loads(done_bytes.decode("utf-8"))

    def read_db_from_zip(self, zip_path):
        """解出 zip 内的 app.db 到沙盒临时目录，返回 (meta 字典, 表名集合)。"""
        with zipfile.ZipFile(zip_path) as zf:
            payload = zf.read("app.db")
        with tempfile.TemporaryDirectory(prefix="cc-check-", dir=self.box.root) as tmp:
            db_path = os.path.join(tmp, "app.db")
            write_bytes(db_path, payload)
            conn = sqlite3.connect(db_path)
            try:
                meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
                tables = {
                    row[0] for row in conn.execute(
                        "SELECT name FROM sqlite_master WHERE type='table'"
                    )
                }
            finally:
                conn.close()
        return meta, tables

    def read_live_db(self):
        conn = sqlite3.connect(self.box.path("app.db"))
        try:
            meta = dict(conn.execute("SELECT key, value FROM meta").fetchall())
            tables = {
                row[0] for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }
        finally:
            conn.close()
        return meta, tables

    # ---- 公共夹具 ----

    def make_origin_files(self):
        write_json_file(self.box.path("config.json"), ORIGIN_CONFIG)
        write_bytes(self.box.path("uploads", "old", "nested", "notice.txt"),
                    "旧通知\n".encode("utf-8"))
        write_bytes(self.box.path("sounds", "beep.wav"), b"RIFF-ORIGIN-SOUND")
        write_bytes(self.box.path("legacy", "removed-in-new.txt"),
                    b"origin-only-file\n")
        write_bytes(self.box.path("plugins", "old.plugin"), b"ORIGIN-PLUGIN")
        db_path = self.box.path("app.db")
        conn = sqlite3.connect(db_path)
        try:
            mode = conn.execute("PRAGMA journal_mode=WAL").fetchone()[0]
            self.assertEqual("wal", str(mode).lower())
            conn.execute("CREATE TABLE meta (key TEXT PRIMARY KEY, value TEXT)")
            conn.execute("INSERT INTO meta(key, value) VALUES ('state', 'origin')")
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()

    def write_new_files(self):
        """模拟备份之后业务数据被修改：改旧文件、删旧文件、加新文件。"""
        write_json_file(self.box.path("config.json"), NEW_CONFIG)
        write_bytes(self.box.path("uploads", "old", "nested", "notice.txt"),
                    "新通知\n".encode("utf-8"))
        write_bytes(self.box.path("sounds", "beep.wav"), b"RIFF-NEW-SOUND")
        write_bytes(self.box.path("plugins", "old.plugin"), b"NEW-PLUGIN")
        legacy = self.box.path("legacy", "removed-in-new.txt")
        if os.path.exists(legacy):
            os.remove(legacy)
        write_bytes(self.box.path("added-root.txt"), b"new-root-file\n")
        write_bytes(self.box.path("uploads", "new", "new-note.txt"), b"new-note\n")
        write_bytes(self.box.path("uploads", "new", "新文件.txt"),
                    "新数据\n".encode("utf-8"))

    def mutate_db_new_direct(self):
        conn = sqlite3.connect(self.box.path("app.db"))
        try:
            conn.execute(
                "INSERT OR REPLACE INTO meta(key, value) VALUES ('state', 'new')"
            )
            conn.execute("CREATE TABLE new_only (x INTEGER)")
            conn.execute("INSERT INTO new_only(x) VALUES (7)")
            conn.commit()
        finally:
            conn.close()

    def prepare_pending_restore(self):
        """origin 备份 -> 写新业务文件/改库 -> 写运行状态 -> 安排恢复。"""
        self.make_origin_files()
        origin = backup.create_backup("origin")
        self.write_new_files()
        self.mutate_db_new_direct()
        write_bytes(self.box.path("logs", "app.log"),
                    b"runtime-log-origin\nruntime-log-after-backup\n")
        os.makedirs(self.box.path("logs", "archive"), exist_ok=True)
        write_json_file(self.box.path("update", "update-state.json"),
                        {"channel": "stable", "token": "runtime-update"})
        write_bytes(self.box.path("backups", "runtime-note.txt"),
                    b"runtime-backup-note\n")
        sched = backup.restore_backup(origin)
        return origin, sched


class AtomicRestoreLockTest(Base):
    def _write_new_db_with_crashed_wal_writer(self):
        """用子进程提交 WAL 事务后 os._exit，真实留下 -wal/-shm（模拟崩溃）。"""
        code = "\n".join([
            "import os, sqlite3, sys",
            "conn = sqlite3.connect(sys.argv[1])",
            "conn.execute('PRAGMA journal_mode=WAL')",
            "conn.execute('PRAGMA wal_autocheckpoint=0')",
            "conn.execute(\"INSERT OR REPLACE INTO meta(key, value) "
            "VALUES ('state', 'new')\")",
            "conn.execute('CREATE TABLE new_only (x INTEGER)')",
            "conn.execute('INSERT INTO new_only(x) VALUES (7)')",
            "conn.commit()",
            "os._exit(0)",
        ])
        proc = subprocess.run(
            [sys.executable, "-c", code, self.box.path("app.db")],
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
        )
        self.assertEqual(
            proc.returncode, 0,
            "WAL 子进程失败: %s" % proc.stderr.decode("utf-8", "replace"),
        )

    def test_windows_config_lock_then_retry_success(self):
        # 1) origin 旧内容并备份
        self.make_origin_files()
        origin = backup.create_backup("origin")
        origin_zip = self.box.path("backups", origin)
        meta, tables = self.read_db_from_zip(origin_zip)
        self.assertEqual(meta.get("state"), "origin")
        self.assertNotIn("new_only", tables)

        # 模拟历史包里混入运行状态目录：恢复时必须忽略，不能覆盖当前 logs/backups/update
        with zipfile.ZipFile(origin_zip, "a", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("logs/from_snapshot.log", b"poison-log\n")
            zf.writestr("backups/from_snapshot.zip", b"poison-backup")
            zf.writestr("update/from_snapshot.json", b'{"poison": true}\n')

        # 2) 备份后改业务文件、加新文件、改 app.db（WAL 事务由崩溃进程留下真实侧车文件）
        self.write_new_files()
        self._write_new_db_with_crashed_wal_writer()
        db_path = self.box.path("app.db")
        wal_path = db_path + "-wal"
        shm_path = db_path + "-shm"
        self.assertTrue(os.path.isfile(wal_path))
        self.assertTrue(os.path.isfile(shm_path))
        self.assertGreater(os.path.getsize(wal_path), 0)
        self.assertGreater(os.path.getsize(shm_path), 0)

        # 3) 备份后新增的运行状态（不属于旧备份，恢复后必须原样保留）
        write_bytes(self.box.path("logs", "app.log"),
                    b"runtime-log-line-1\nruntime-log-after-backup\n")
        write_bytes(self.box.path("logs", "runtime", "nested.log"),
                    b"nested-runtime-log\n")
        os.makedirs(self.box.path("logs", "archive"), exist_ok=True)
        write_json_file(self.box.path("update", "update-state.json"),
                        {"channel": "stable", "token": "runtime-update"})
        write_bytes(self.box.path("update", "package.bin"), b"UPDATE-PACKAGE")
        write_bytes(self.box.path("backups", "runtime-note.txt"),
                    b"runtime-backup-note\n")

        # 4) 安排恢复：生成 pre-restore 备份并写 pending
        sched = backup.restore_backup(origin)
        pre = sched["pre"]
        pending_path = self.box.path("update", "restore.pending")
        pending_blob = read_bytes(pending_path)
        pending = json.loads(pending_blob.decode("utf-8"))
        self.assertEqual(sched["name"], origin)
        self.assertEqual(pending["name"], origin)
        self.assertEqual(pending["pre"], pre)
        self.assertIsInstance(pending["ts"], (int, float))
        self.assertTrue(pending["time"])

        # pre-restore 备份必须抓到“新”数据，包括崩溃 WAL 中已提交的事务
        pre_zip = self.box.path("backups", pre)
        pre_meta, pre_tables = self.read_db_from_zip(pre_zip)
        self.assertEqual(pre_meta.get("state"), "new")
        self.assertIn("new_only", pre_tables)
        with zipfile.ZipFile(pre_zip) as zf:
            pre_names = set(zf.namelist())
        self.assertIn("config.json", pre_names)
        self.assertIn("added-root.txt", pre_names)
        self.assertIn("uploads/new/新文件.txt", pre_names)
        self.assertFalse(any(n.endswith("-wal") or n.endswith("-shm")
                             for n in pre_names))
        self.assertFalse(any(n.startswith(("logs/", "backups/", "update/"))
                             for n in pre_names))

        # 确认当前库语义上已是新数据；随后写入标记侧车，确保 apply 时现场确有 -wal/-shm
        live_meta, live_tables = self.read_live_db()
        self.assertEqual(live_meta.get("state"), "new")
        self.assertIn("new_only", live_tables)
        wal_marker = b"NEW-WAL-MUST-NOT-SURVIVE\n"
        shm_marker = b"NEW-SHM-MUST-NOT-SURVIVE\n"
        write_bytes(wal_path, wal_marker)
        write_bytes(shm_path, shm_marker)

        # 5) 记录完整基线（数据树、运行目录 inode/内容、备份 zip 字节）
        backups_dir = self.box.path("backups")
        backups_before = {
            name: read_bytes(os.path.join(backups_dir, name))
            for name in sorted(os.listdir(backups_dir))
        }
        self.assertIn(origin, backups_before)
        self.assertIn(pre, backups_before)
        runtime_files = {
            "logs/app.log": read_bytes(self.box.path("logs", "app.log")),
            "logs/runtime/nested.log": read_bytes(
                self.box.path("logs", "runtime", "nested.log")),
            "update/update-state.json": read_bytes(
                self.box.path("update", "update-state.json")),
            "update/package.bin": read_bytes(
                self.box.path("update", "package.bin")),
        }
        runtime_ids = {}
        for name in backup.EXCLUDE_TOP:
            st = os.stat(self.box.path(name))
            runtime_ids[name] = (st.st_dev, st.st_ino)
        before = snapshot_tree(self.box.data)

        # 6) 保持 config.json 打开调用 apply：必须真实触发 PermissionError，且整树不动
        real_rename = os.rename
        rename_errors = []

        def recording_rename(src, dst):
            try:
                return real_rename(src, dst)
            except Exception as exc:  # 记录真实失败原因，再原样抛出
                rename_errors.append((os.fspath(src), os.fspath(dst), exc))
                raise

        with open(self.box.path("config.json"), "rb") as locked:
            self.assertFalse(locked.closed)
            with mock.patch.object(backup.os, "rename",
                                   side_effect=recording_rename):
                result = backup.apply_pending_restore()
            self.assertFalse(locked.closed)

        self.assertFalse(result["applied"], result)
        self.assertIn("error", result)
        self.assertTrue(result["error"])
        permission_failures = [
            exc for src, _dst, exc in rename_errors
            if isinstance(exc, PermissionError)
            and os.path.abspath(src) == os.path.abspath(self.box.data)
        ]
        self.assertTrue(permission_failures,
                        "未观察到 data -> old 的 PermissionError: %r" % (rename_errors,))

        done_fail = self.assert_tree_unchanged_except_done(before)
        self.assertIs(done_fail["ok"], False)
        self.assertEqual(done_fail["name"], origin)
        self.assertEqual(done_fail["error"], result["error"])
        self.assertIsInstance(done_fail["ts"], (int, float))
        self.assertTrue(done_fail["time"])

        # pending / 新配置 / 新文件 / 新库（含标记 WAL/SHM）/ 运行状态全部未动
        self.assertEqual(read_bytes(pending_path), pending_blob)
        self.assertEqual(read_json_file(self.box.path("config.json")), NEW_CONFIG)
        self.assertTrue(os.path.isfile(self.box.path("added-root.txt")))
        self.assertTrue(os.path.isfile(self.box.path("uploads", "new", "新文件.txt")))
        self.assertFalse(os.path.exists(self.box.path("legacy", "removed-in-new.txt")))
        self.assertEqual(read_bytes(wal_path), wal_marker)
        self.assertEqual(read_bytes(shm_path), shm_marker)
        self.assertEqual(read_json_file(self.box.path("update", "restore.done.json")),
                         done_fail)

        self.assert_root_clean()
        for name in backup.EXCLUDE_TOP:
            self.assertTrue(os.path.isdir(self.box.path(name)))
            st = os.stat(self.box.path(name))
            self.assertEqual((st.st_dev, st.st_ino), runtime_ids[name])
        for rel, payload in runtime_files.items():
            self.assertEqual(read_bytes(self.box.path(*rel.split("/"))), payload)
        self.assertTrue(os.path.isdir(self.box.path("logs", "archive")))
        backups_after_fail = {
            name: read_bytes(os.path.join(backups_dir, name))
            for name in sorted(os.listdir(backups_dir))
        }
        self.assertEqual(backups_after_fail, backups_before)

        # 7) 关闭句柄后直接重试：必须整体成功
        applied = backup.apply_pending_restore()
        self.assertTrue(applied["applied"], applied)
        self.assertEqual(applied["name"], origin)
        self.assertEqual(applied["files"], 6)  # config/nested/sound/legacy/plugin/app.db

        self.assert_root_clean()
        self.assertFalse(os.path.exists(pending_path))
        self.assertFalse(os.path.exists(pending_path + ".tmp"))
        self.assertFalse(os.path.exists(wal_path))
        self.assertFalse(os.path.exists(shm_path))

        done_ok_path = self.box.path("update", "restore.done.json")
        done_ok = read_json_file(done_ok_path)
        self.assertIs(done_ok["ok"], True)
        self.assertEqual(done_ok["name"], origin)
        self.assertEqual(done_ok["files"], 6)
        self.assertIsInstance(done_ok["ts"], (int, float))
        self.assertTrue(done_ok["time"])
        self.assertFalse(os.path.exists(done_ok_path + ".tmp"))

        # backups/update 指向当前（新）DATA_DIR，且文件内容与 inode 未丢失
        self.assertEqual(os.path.realpath(backup._backup_dir()),
                         os.path.realpath(self.box.path("backups")))
        self.assertEqual(os.path.realpath(backup._update_dir()),
                         os.path.realpath(self.box.path("update")))
        backups_final = {
            name: read_bytes(os.path.join(backups_dir, name))
            for name in sorted(os.listdir(backups_dir))
        }
        self.assertEqual(backups_final, backups_before)
        self.assertIn(origin, backups_final)
        self.assertIn(pre, backups_final)
        self.assertTrue(os.path.isfile(os.path.join(backups_dir, origin)))
        self.assertTrue(os.path.isfile(os.path.join(backups_dir, pre)))
        for name in backup.EXCLUDE_TOP:
            st = os.stat(self.box.path(name))
            self.assertEqual((st.st_dev, st.st_ino), runtime_ids[name])
        for rel, payload in runtime_files.items():
            self.assertEqual(read_bytes(self.box.path(*rel.split("/"))), payload)
        self.assertEqual(
            read_json_file(self.box.path("update", "update-state.json")),
            {"channel": "stable", "token": "runtime-update"},
        )
        self.assertTrue(os.path.isdir(self.box.path("logs", "archive")))

        # 包里伪造的 logs/backups/update 条目未覆盖当前运行状态
        self.assertFalse(os.path.exists(
            self.box.path("logs", "from_snapshot.log")))
        self.assertFalse(os.path.exists(
            self.box.path("backups", "from_snapshot.zip")))
        self.assertFalse(os.path.exists(
            self.box.path("update", "from_snapshot.json")))

        # 业务树回到 origin 快照，新加内容全部消失
        self.assertEqual(read_json_file(self.box.path("config.json")), ORIGIN_CONFIG)
        self.assertEqual(
            read_bytes(self.box.path("uploads", "old", "nested", "notice.txt")),
            "旧通知\n".encode("utf-8"),
        )
        self.assertEqual(read_bytes(self.box.path("sounds", "beep.wav")),
                         b"RIFF-ORIGIN-SOUND")
        self.assertEqual(read_bytes(self.box.path("legacy", "removed-in-new.txt")),
                         b"origin-only-file\n")
        self.assertEqual(read_bytes(self.box.path("plugins", "old.plugin")),
                         b"ORIGIN-PLUGIN")
        self.assertFalse(os.path.exists(self.box.path("added-root.txt")))
        self.assertFalse(os.path.exists(self.box.path("uploads", "new")))

        meta_final, tables_final = self.read_live_db()
        self.assertEqual(meta_final.get("state"), "origin")
        self.assertNotIn("new_only", tables_final)


class RenameFailureRollbackTest(Base):
    F_RENAME_DATA_TO_OLD = 0
    F_RENAME_TMP_TO_DATA = 1
    F_MOVE_LOGS = 2
    F_MOVE_BACKUPS = 3
    F_MOVE_UPDATE = 4

    def _inject_failure(self, fail_at):
        real_rename = os.rename
        calls = []

        def flaky_rename(src, dst):
            index = len(calls)
            calls.append((os.fspath(src), os.fspath(dst)))
            if index == fail_at:
                raise PermissionError("注入的 rename 失败 #%d" % index)
            return real_rename(src, dst)

        with mock.patch.object(backup.os, "rename", side_effect=flaky_rename):
            result = backup.apply_pending_restore()
        return result, calls

    def _check_failure_and_retry(self, fail_at):
        origin, _sched = self.prepare_pending_restore()
        pending_path = self.box.path("update", "restore.pending")
        pending_blob = read_bytes(pending_path)
        before = snapshot_tree(self.box.data)
        runtime_files = {
            "logs/app.log": read_bytes(self.box.path("logs", "app.log")),
            "update/update-state.json": read_bytes(
                self.box.path("update", "update-state.json")),
            "backups/runtime-note.txt": read_bytes(
                self.box.path("backups", "runtime-note.txt")),
        }
        origin_zip_blob = read_bytes(self.box.path("backups", origin))

        result, calls = self._inject_failure(fail_at)
        self.assertFalse(result["applied"], result)
        self.assertIn("注入的 rename 失败 #%d" % fail_at, result["error"])
        self.assertGreater(len(calls), fail_at)

        done_fail = self.assert_tree_unchanged_except_done(before)
        self.assertIs(done_fail["ok"], False)
        self.assertEqual(done_fail["name"], origin)
        self.assertEqual(done_fail["error"], result["error"])
        self.assertEqual(read_bytes(pending_path), pending_blob)
        self.assertEqual(read_json_file(self.box.path("config.json")), NEW_CONFIG)
        self.assertTrue(os.path.isfile(self.box.path("added-root.txt")))
        self.assertFalse(os.path.exists(
            self.box.path("legacy", "removed-in-new.txt")))
        for rel, payload in runtime_files.items():
            self.assertEqual(read_bytes(self.box.path(*rel.split("/"))), payload)
        self.assertEqual(read_bytes(self.box.path("backups", origin)),
                         origin_zip_blob)
        self.assert_root_clean()

        # 故障注入撤掉后，同一份 pending 仍可成功恢复（证明确实完整回滚且可重试）
        applied = backup.apply_pending_restore()
        self.assertTrue(applied["applied"], applied)
        self.assertEqual(applied["name"], origin)
        self.assertFalse(os.path.exists(pending_path))
        done_ok = read_json_file(self.box.path("update", "restore.done.json"))
        self.assertIs(done_ok["ok"], True)
        self.assertEqual(done_ok["name"], origin)
        self.assertEqual(read_json_file(self.box.path("config.json")), ORIGIN_CONFIG)
        self.assertFalse(os.path.exists(self.box.path("added-root.txt")))
        self.assertEqual(read_bytes(self.box.path("legacy", "removed-in-new.txt")),
                         b"origin-only-file\n")
        for rel, payload in runtime_files.items():
            self.assertEqual(read_bytes(self.box.path(*rel.split("/"))), payload)
        meta, tables = self.read_live_db()
        self.assertEqual(meta.get("state"), "origin")
        self.assertNotIn("new_only", tables)
        self.assert_root_clean()

    def test_failure_at_rename_data_to_old_rolls_back(self):
        self._check_failure_and_retry(self.F_RENAME_DATA_TO_OLD)

    def test_failure_at_rename_tmp_to_data_rolls_back(self):
        self._check_failure_and_retry(self.F_RENAME_TMP_TO_DATA)

    def test_failure_at_move_logs_rolls_back(self):
        self._check_failure_and_retry(self.F_MOVE_LOGS)

    def test_failure_at_move_backups_rolls_back(self):
        self._check_failure_and_retry(self.F_MOVE_BACKUPS)

    def test_failure_at_move_update_rolls_back(self):
        self._check_failure_and_retry(self.F_MOVE_UPDATE)


class ExtractionFailureTest(Base):
    ILLEGAL_MEMBERS = [
        "../escape.txt",
        "uploads/../../escape.txt",
        "..\\escape.txt",
        "/absolute.txt",
        "C:/drive.txt",
        "C:\\drive.txt",
        "//server/share/escape.txt",
    ]
    APPLY_ESCAPE_TEMPLATES = [
        "../escaped-%d.txt",
        "uploads/../../escaped-%d.txt",
        "..\\escaped-%d.txt",
        "deep/nested/../../../escaped-%d.txt",
    ]

    def test_restore_backup_rejects_corrupt_zip_before_pending(self):
        self.make_origin_files()
        backup.create_backup("origin")
        self.write_new_files()
        bad_name = "backup-20260101-000000-corrupt.zip"
        write_bytes(self.box.path("backups", bad_name), b"NOT-A-ZIP-AT-ALL")
        before = snapshot_tree(self.box.data)

        with self.assertRaises(zipfile.BadZipFile):
            backup.restore_backup(bad_name)

        self.assert_tree_unchanged(before)
        self.assertFalse(os.path.exists(
            self.box.path("update", "restore.pending")))
        self.assertFalse(os.path.exists(
            self.box.path("update", "restore.done.json")))
        self.assert_root_clean()

    def test_apply_corrupt_zip_keeps_original_and_pending(self):
        origin, _sched = self.prepare_pending_restore()
        origin_zip = self.box.path("backups", origin)
        write_bytes(origin_zip, b"PK\x03\x04-corrupted-after-schedule")
        pending_path = self.box.path("update", "restore.pending")
        pending_blob = read_bytes(pending_path)
        before = snapshot_tree(self.box.data)

        result = backup.apply_pending_restore()

        self.assertFalse(result["applied"], result)
        self.assertIn("error", result)
        self.assertTrue(result["error"])
        done_fail = self.assert_tree_unchanged_except_done(before)
        self.assertIs(done_fail["ok"], False)
        self.assertEqual(done_fail["name"], origin)
        self.assertEqual(done_fail["error"], result["error"])
        self.assertEqual(read_bytes(pending_path), pending_blob)
        self.assertEqual(read_json_file(self.box.path("config.json")), NEW_CONFIG)
        self.assertTrue(os.path.isfile(self.box.path("added-root.txt")))
        self.assert_root_clean()

    def test_apply_corrupt_member_after_partial_extract_keeps_original(self):
        self.make_origin_files()
        backup.create_backup("origin")
        self.write_new_files()
        self.mutate_db_new_direct()
        bad_name = "backup-20260101-000001-bad-crc.zip"
        bad_zip = self.box.path("backups", bad_name)
        payload = b"ORIGINAL-PAYLOAD-" * 8
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
            # 第一条合法成员会先被写入暂存区；第二条读取时 CRC 失败。
            zf.writestr("config.json", '{"port": 1234, "poison": true}')
            zf.writestr("uploads/half.bin", payload)
        raw = bytearray(buf.getvalue())
        pos = raw.find(payload)
        self.assertNotEqual(pos, -1)
        raw[pos:pos + len(payload)] = b"X" * len(payload)
        write_bytes(bad_zip, bytes(raw))
        pending_path = write_json_file(
            self.box.path("update", "restore.pending"),
            {"name": bad_name, "pre": "", "ts": time.time(),
             "time": "2026-01-01 00:00:00"},
        )
        pending_blob = read_bytes(pending_path)
        before = snapshot_tree(self.box.data)

        result = backup.apply_pending_restore()

        self.assertFalse(result["applied"], result)
        self.assertIn("crc", result["error"].lower(), result)
        done_fail = self.assert_tree_unchanged_except_done(before)
        self.assertIs(done_fail["ok"], False)
        self.assertEqual(done_fail["name"], bad_name)
        self.assertEqual(read_bytes(pending_path), pending_blob)
        self.assertEqual(read_json_file(self.box.path("config.json")), NEW_CONFIG)
        self.assertFalse(os.path.exists(self.box.path("uploads", "half.bin")))
        self.assert_root_clean()

    def test_restore_backup_rejects_illegal_zip_paths_before_pending(self):
        self.make_origin_files()
        backup.create_backup("origin")
        self.write_new_files()
        for idx, bad_member in enumerate(self.ILLEGAL_MEMBERS):
            with self.subTest(member=bad_member):
                name = "backup-illegal-%d.zip" % idx
                path = self.box.path("backups", name)
                with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
                    zf.writestr("config.json", '{"port": 1}')
                    zf.writestr(bad_member, b"escaped")
                before = snapshot_tree(self.box.data)

                with self.assertRaises(ValueError) as caught:
                    backup.restore_backup(name)

                self.assertIn("非法路径", str(caught.exception))
                self.assert_tree_unchanged(before)
                self.assertFalse(os.path.exists(
                    self.box.path("update", "restore.pending")))
                self.assertFalse(os.path.exists(
                    self.box.path("update", "restore.done.json")))
                self.assert_root_clean()

    def test_apply_rejects_illegal_zip_paths_without_touching_data(self):
        self.make_origin_files()
        backup.create_backup("origin")
        self.write_new_files()
        for idx, template in enumerate(self.APPLY_ESCAPE_TEMPLATES):
            with self.subTest(template=template):
                bad_member = template % idx
                escaped_rel = "escaped-%d.txt" % idx
                name = "backup-apply-bad-%d.zip" % idx
                path = self.box.path("backups", name)
                with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as zf:
                    # 第一条合法成员先写入暂存区，第二条非法路径必须让整次提取失败。
                    zf.writestr("config.json", '{"port": 1, "poison": true}')
                    zf.writestr(bad_member, b"escaped")
                pending_path = write_json_file(
                    self.box.path("update", "restore.pending"),
                    {"name": name, "pre": "", "ts": time.time(),
                     "time": "2026-01-01 00:00:00"},
                )
                pending_blob = read_bytes(pending_path)
                before = snapshot_tree(self.box.data)

                result = backup.apply_pending_restore()

                self.assertFalse(result["applied"], result)
                self.assertIn("非法路径", result["error"])
                done_fail = self.assert_tree_unchanged_except_done(before)
                self.assertIs(done_fail["ok"], False)
                self.assertEqual(done_fail["name"], name)
                self.assertEqual(done_fail["error"], result["error"])
                self.assertEqual(read_bytes(pending_path), pending_blob)
                self.assertEqual(read_json_file(self.box.path("config.json")),
                                 NEW_CONFIG)
                self.assertFalse(os.path.exists(
                    os.path.join(self.box.root, escaped_rel)))
                self.assert_root_clean()


if __name__ == "__main__":
    unittest.main()
