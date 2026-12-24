# -*- coding: utf-8 -*-
"""fsapi v3.0.05 真实路径校验回归测试。

全部用例只操作 tempfile 建立的沙箱：把 fsapi._DATA_DIR 指向沙箱的 data，
不接触真实 data/ 或真实的 Program Files。覆盖：
  * 正常 data 内文件浏览/下载/上传、复制/移动/重命名/删除与 mkdir；含重名副本。
  * junction / 符号链接 / 8.3 短名别名访问 data：读写删全部拒绝且无副作用。
  * Program Files 别名：写操作被真实路径黑名单拦截，原有只读语义保留。
  * 目录树内嵌 junction 时复制、移动、删除整棵树被拒绝。
  * 指向 data 文件的硬链接别名：下载/复制/移动/重命名/删除被拒绝，列表不暴露。
  * 悬空 junction / 悬空文件链接的目标不被跟随写入。
  * 错误响应不含沙箱或秘密路径；所有拒绝路径无副作用。

Windows 上 junction 用 `cmd /c mklink /J` 创建；symlink 无权限时按 skip 处理。
"""
import ctypes
import io
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from flask import Flask

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import fsapi  # noqa: E402


class FSRealPathV305Tests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="ccs_fsapi_v305_")
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)
        self.data_dir = os.path.join(self.root, "data")
        self.allowed = os.path.join(self.root, "allowed")
        self.pf_sub = os.path.join(self.root, "Program Files", "CCS Demo")
        self.auth_path = os.path.join(self.data_dir, "auth.json")
        self.auth_text = '{"auth_secret": "SECRET_AUTH_fsapi_v305"}'
        self.hello_path = os.path.join(self.allowed, "hello.txt")
        self.hello_bytes = b"hello normal fsapi v305\n"
        self.pf_keep = os.path.join(self.pf_sub, "keep.txt")
        self.pf_keep_bytes = b"program files keep\n"

        os.makedirs(os.path.join(self.data_dir, "nested"), exist_ok=True)
        os.makedirs(os.path.join(self.allowed, "sub"), exist_ok=True)
        os.makedirs(self.pf_sub, exist_ok=True)
        self._write(self.auth_path, self.auth_text)
        self._write(os.path.join(self.data_dir, "config.json"), '{"k": "v"}')
        self._write(os.path.join(self.data_dir, "nested", "key.pem"), "PRIVATE KEY FAKE")
        self._write(self.hello_path, self.hello_bytes)
        self._write(self.pf_keep, self.pf_keep_bytes)

        self.patchers = [
            mock.patch.object(fsapi, "check_access", return_value=None),
            mock.patch.object(fsapi, "_DATA_DIR", self.data_dir),
            mock.patch.object(fsapi, "_APP_DIR", os.path.join(self.root, "app")),
        ]
        for patcher in self.patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

        self.app = Flask(__name__)
        self.app.config["TESTING"] = True
        self.app.register_blueprint(fsapi.fs_bp)
        self.client = self.app.test_client()

    # ------------------------------------------------------------------ 工具
    @staticmethod
    def _write(path, content):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if isinstance(content, str):
            content = content.encode("utf-8")
        with open(path, "wb") as fh:
            fh.write(content)

    @staticmethod
    def _snapshot(root):
        snap = {}
        if not os.path.exists(root):
            return snap
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames.sort()
            filenames.sort()
            rel = os.path.relpath(dirpath, root)
            snap[("dir", rel)] = ()
            for name in filenames:
                fp = os.path.join(dirpath, name)
                with open(fp, "rb") as fh:
                    snap[("file", os.path.relpath(fp, root))] = fh.read()
        return snap

    def _remove_link(self, link):
        # 只删除目录项本身：对 junction / 目录符号链接优先 rmdir，不递归。
        for remove in (os.rmdir, os.unlink):
            try:
                if not os.path.lexists(link):
                    return
                remove(link)
                return
            except OSError:
                continue

    def _make_junction(self, link, target):
        if os.name != "nt":
            self.skipTest("NTFS junction 测试需要 Windows")
        os.makedirs(os.path.dirname(link), exist_ok=True)
        try:
            proc = subprocess.run(
                ["cmd", "/c", "mklink", "/J", link, target],
                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            self.skipTest("mklink /J 不可用: %r" % (exc,))
        if proc.returncode != 0 or not os.path.lexists(link):
            self.skipTest("mklink /J 失败 rc=%s" % proc.returncode)
        self.addCleanup(self._remove_link, link)

    def _make_symlink(self, link, target, is_dir):
        os.makedirs(os.path.dirname(link), exist_ok=True)
        try:
            os.symlink(target, link, target_is_directory=is_dir)
        except (OSError, NotImplementedError, AttributeError) as exc:
            # Windows 非管理员/未开开发者模式时常见：客户端没有所需的特权
            self.skipTest("符号链接不可用: %r" % (exc,))
        self.addCleanup(self._remove_link, link)

    def _short_path(self, path):
        if os.name != "nt":
            return None
        try:
            from ctypes import wintypes
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            func = kernel32.GetShortPathNameW
            func.argtypes = [wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD]
            func.restype = wintypes.DWORD
            buf = ctypes.create_unicode_buffer(32768)
            n = func(path, buf, len(buf))
            if n == 0 or n > len(buf):
                return None
            short = buf.value
            if os.path.normcase(os.path.normpath(short)) == os.path.normcase(os.path.normpath(path)):
                return None
            if "~" not in short:
                return None
            return short
        except Exception:
            return None

    def _json(self, response, status, ok=None):
        self.assertEqual(response.status_code, status)
        data = response.get_json(silent=True)
        self.assertIsInstance(data, dict)
        if ok is not None:
            self.assertEqual(data.get("ok"), ok)
        return data

    def _assert_no_leak(self, response, *extra):
        text = response.get_data(as_text=True)
        needles = [self.root, self.data_dir, self.allowed,
                   "SECRET_AUTH_fsapi_v305", "TOP_SECRET_SENTINEL_DIR_V305"]
        needles.extend(extra)
        for needle in needles:
            if not needle:
                continue
            for variant in {needle, needle.replace("\\", "/"), needle.replace("\\", "\\\\")}:
                self.assertNotIn(variant, text)

    def _list(self, path):
        return self.client.get("/api/fs/list", query_string={"path": path})

    def _mkdir(self, path, name):
        return self.client.post("/api/fs/mkdir", json={"path": path, "name": name})

    def _rename(self, path, new_name):
        return self.client.post("/api/fs/rename", json={"path": path, "new_name": new_name})

    def _copy(self, path, dest_dir):
        return self.client.post("/api/fs/copy", json={"path": path, "dest_dir": dest_dir})

    def _move(self, path, dest_dir):
        return self.client.post("/api/fs/move", json={"path": path, "dest_dir": dest_dir})

    def _delete(self, paths):
        return self.client.post("/api/fs/delete", json={"paths": list(paths)})

    def _upload(self, dest_dir, files, field="files"):
        if not isinstance(files, list):
            files = [files]
        return self.client.post(
            "/api/fs/upload",
            data={"path": dest_dir, field: files},
            content_type="multipart/form-data",
        )

    def _download(self, path, method="GET"):
        if method == "POST":
            return self.client.post("/api/fs/download", data={"path": path})
        return self.client.get("/api/fs/download", query_string={"path": path})

    def _item_names(self, path):
        r = self._list(path)
        data = self._json(r, 200, True)
        return {item["name"] for item in data["items"]}, data

    # ------------------------------------------------------------ 正常功能
    def test_normal_crud_download_upload(self):
        r = self.client.get("/api/fs/drives")
        data = self._json(r, 200, True)
        self.assertIsInstance(data["drives"], list)

        names, listing = self._item_names(self.allowed)
        self.assertIn("hello.txt", names)
        self.assertIn("sub", names)
        self.assertEqual(listing["parent"], self.root)
        hello_item = [x for x in listing["items"] if x["name"] == "hello.txt"][0]
        self.assertFalse(hello_item["is_dir"])
        self.assertEqual(hello_item["size"], len(self.hello_bytes))
        self.assertEqual(hello_item["path"], self.hello_path)

        # mkdir：正常创建、重名 400
        new_dir = os.path.join(self.allowed, "新建文件夹")
        r = self._mkdir(self.allowed, "新建文件夹")
        self._json(r, 200, True)
        self.assertTrue(os.path.isdir(new_dir))
        r = self._mkdir(self.allowed, "新建文件夹")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "已存在同名项目")

        # 多文件上传：一次两个同名文件，第二个自动成为副本
        r = self._upload(self.allowed, [
            (io.BytesIO(b"first upload"), "note.txt"),
            (io.BytesIO(b"second upload"), "note.txt"),
        ])
        data = self._json(r, 200, True)
        self.assertEqual((data["saved"], data["failed"]), (2, 0))
        with open(os.path.join(self.allowed, "note.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"first upload")
        with open(os.path.join(self.allowed, "note - 副本(1).txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"second upload")

        # 兼容单文件字段名 file
        r = self._upload(self.allowed, (io.BytesIO(b"legacy upload"), "legacy.txt"), field="file")
        data = self._json(r, 200, True)
        self.assertEqual((data["saved"], data["failed"]), (1, 0))
        self.assertTrue(os.path.isfile(os.path.join(self.allowed, "legacy.txt")))

        # 上传文件名里的路径穿越被 basename 清洗，不会跑出目标目录
        r = self._upload(self.allowed, (io.BytesIO(b"stay inside"), "../../escaped.txt"))
        data = self._json(r, 200, True)
        self.assertEqual(data["saved"], 1)
        self.assertTrue(os.path.isfile(os.path.join(self.allowed, "escaped.txt")))
        self.assertFalse(os.path.lexists(os.path.join(self.root, "escaped.txt")))

        # 下载 GET 查询串与 POST 表单均可，内容完整
        for method in ("GET", "POST"):
            r = self._download(self.hello_path, method)
            self.assertEqual(r.status_code, 200)
            self.assertEqual(r.get_data(), self.hello_bytes)
            self.assertIn("attachment", r.headers.get("Content-Disposition", ""))
            r.close()
        r = self._download(os.path.join(self.allowed, "nosuch.txt"))
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "文件不存在")

        # copy 文件到 sub，再复制一次自动改副本名
        sub = os.path.join(self.allowed, "sub")
        r = self._copy(self.hello_path, sub)
        data = self._json(r, 200, True)
        copied = os.path.join(sub, "hello.txt")
        self.assertEqual(data["dest"], copied)
        with open(copied, "rb") as fh:
            self.assertEqual(fh.read(), self.hello_bytes)
        r = self._copy(self.hello_path, sub)
        data = self._json(r, 200, True)
        copied2 = os.path.join(sub, "hello - 副本(1).txt")
        self.assertEqual(data["dest"], copied2)
        self.assertTrue(os.path.isfile(copied2))

        # rename → move
        renamed = os.path.join(sub, "renamed.txt")
        r = self._rename(copied2, "renamed.txt")
        self._json(r, 200, True)
        self.assertFalse(os.path.exists(copied2))
        self.assertTrue(os.path.isfile(renamed))
        moved = os.path.join(self.allowed, "renamed.txt")
        r = self._move(renamed, self.allowed)
        data = self._json(r, 200, True)
        self.assertEqual(data["dest"], moved)
        self.assertFalse(os.path.exists(renamed))
        self.assertTrue(os.path.isfile(moved))
        r = self._rename(self.hello_path, "hello-renamed.txt")
        self._json(r, 200, True)
        r = self._rename(os.path.join(self.allowed, "hello-renamed.txt"), "hello.txt")
        self._json(r, 200, True)

        # delete：存在的删除，不存在的 skipped，不存在的路径不回传
        r = self._delete([moved, os.path.join(self.allowed, "legacy.txt"),
                          os.path.join(self.allowed, "no-such-file.txt")])
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (2, 1))
        self.assertFalse(os.path.exists(moved))

        # 目录复制、移动、递归删除
        src_dir = os.path.join(self.allowed, "srcdir")
        self._write(os.path.join(src_dir, "a.txt"), b"a")
        self._write(os.path.join(src_dir, "inner", "b.txt"), b"b")
        r = self._copy(src_dir, sub)
        self._json(r, 200, True)
        copied_dir = os.path.join(sub, "srcdir")
        with open(os.path.join(copied_dir, "inner", "b.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"b")
        r = self._move(copied_dir, self.allowed)
        data = self._json(r, 200, True)
        moved_dir = data["dest"]
        self.assertEqual(moved_dir, os.path.join(self.allowed, "srcdir - 副本(1)"))
        self.assertFalse(os.path.exists(copied_dir))
        self.assertTrue(os.path.isfile(os.path.join(moved_dir, "a.txt")))
        r = self._delete([src_dir, moved_dir, sub, new_dir])
        data = self._json(r, 200, True)
        self.assertEqual(data["deleted"], 4)
        self.assertFalse(os.path.exists(src_dir))
        self.assertFalse(os.path.exists(sub))

        # 沙箱 data 全程未被正常 CRUD 影响
        self.assertEqual(self._snapshot(self.data_dir), {
            ("dir", "."): (), ("dir", "nested"): (),
            ("file", "auth.json"): self.auth_text.encode("utf-8"),
            ("file", "config.json"): b'{"k": "v"}',
            ("file", os.path.join("nested", "key.pem")): b"PRIVATE KEY FAKE",
        })

    # ---------------------------------------------------- junction 读 data
    def test_junction_to_data_blocks_reads_and_hides_alias(self):
        alias = os.path.join(self.allowed, "j_data")
        self._make_junction(alias, self.data_dir)
        before = self._snapshot(self.data_dir)

        blocked_lists = [self.data_dir, alias, os.path.join(alias, "nested")]
        if os.name == "nt":
            blocked_lists.append(self.data_dir.upper())
        for path in blocked_lists:
            r = self._list(path)
            data = self._json(r, 403, False)
            self.assertEqual(data["error"], "该目录不允许访问")
            self._assert_no_leak(r)

        for path in (self.auth_path, os.path.join(alias, "auth.json"),
                     os.path.join(alias, "nested", "key.pem")):
            for method in ("GET", "POST"):
                r = self._download(path, method)
                data = self._json(r, 403, False)
                self.assertEqual(data["error"], "该目录不允许下载")
                self._assert_no_leak(r)

        # 正常父目录列表不暴露指向 data 的 junction 别名
        names, _ = self._item_names(self.allowed)
        self.assertNotIn("j_data", names)
        self.assertIn("hello.txt", names)

        # 即使 junction 指向 data 的父目录，列表也不能把 data 目录项带出来
        alias_root = os.path.join(self.allowed, "j_root")
        self._make_junction(alias_root, self.root)
        names, _ = self._item_names(alias_root)
        self.assertNotIn("data", names)
        self.assertIn("allowed", names)

        self.assertEqual(before, self._snapshot(self.data_dir))

    # ------------------------------------------------ junction 写/改/删 data
    def test_junction_to_data_blocks_all_mutations(self):
        alias = os.path.join(self.allowed, "j_data")
        self._make_junction(alias, self.data_dir)
        before = self._snapshot(self.data_dir)

        # mkdir / upload：目标目录通过 junction 解析进 data → 403
        for base, name in ((alias, "newdir"), (os.path.join(alias, "nested"), "newdir2")):
            r = self._mkdir(base, name)
            data = self._json(r, 403, False)
            self.assertEqual(data["error"], "该目录不允许新建")
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(base, name)))

        for idx, base in enumerate((alias, os.path.join(alias, "nested"))):
            fname = "pwn%d.txt" % idx
            r = self._upload(base, (io.BytesIO(b"pwned"), fname))
            data = self._json(r, 403, False)
            self.assertEqual(data["error"], "目标目录不允许上传")
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(base, fname)))

        # rename：源在 data 内或源就是指向 data 的 junction 本身，拒绝
        r = self._rename(os.path.join(alias, "auth.json"), "hacked.txt")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "系统目录不允许重命名")
        self._assert_no_leak(r)
        self.assertFalse(os.path.lexists(os.path.join(alias, "hacked.txt")))
        r = self._rename(alias, "j_data_renamed")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "系统目录不允许重命名")
        self._assert_no_leak(r)
        self.assertTrue(os.path.lexists(alias))
        self.assertFalse(os.path.lexists(os.path.join(self.allowed, "j_data_renamed")))

        # copy / move：源在 data 内（文件或整个目录）→ 400，不产生副本
        for op in (self._copy, self._move):
            r = op(os.path.join(alias, "auth.json"), self.allowed)
            data = self._json(r, 400, False)
            self.assertEqual(data["error"], "系统目录不允许操作")
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(self.allowed, "auth.json")))

            r = op(alias, self.allowed)
            data = self._json(r, 400, False)
            self.assertEqual(data["error"], "系统目录不允许操作")
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(self.allowed, "j_data - 副本(1)")))

        # copy / move：目标目录通过 junction 解析进 data → 403，不写入
        for op in (self._copy, self._move):
            for dest in (alias, os.path.join(alias, "nested")):
                r = op(self.hello_path, dest)
                data = self._json(r, 403, False)
                self.assertEqual(data["error"], "目标目录不允许写入")
                self._assert_no_leak(r)
                self.assertFalse(os.path.lexists(os.path.join(dest, "hello.txt")))

        # delete：逐个跳过（200 + deleted=0），文件和 link 都不能被删
        targets = [os.path.join(alias, "auth.json"), alias,
                   os.path.join(alias, "nested", "key.pem")]
        r = self._delete(targets)
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (0, len(targets)))
        self._assert_no_leak(r)
        self.assertTrue(os.path.isfile(os.path.join(alias, "auth.json")))
        self.assertTrue(os.path.isdir(os.path.join(alias, "nested")))
        self.assertTrue(os.path.lexists(alias))

        self.assertEqual(before, self._snapshot(self.data_dir))
        self.assertFalse(os.path.lexists(os.path.join(self.allowed, "hacked.txt")))
        self.assertFalse(os.path.lexists(os.path.join(self.allowed, "newdir")))

    # ------------------------------------------------- Program Files 黑名单
    def test_program_files_alias_blocks_writes_but_reads_still_work(self):
        before = self._snapshot(self.pf_sub)
        alias = os.path.join(self.allowed, "pf_alias")
        self._make_junction(alias, self.pf_sub)

        # 原语义：Program Files 只限制写，读取（含经 junction）仍按原行为放行
        for path in (self.pf_sub, alias):
            r = self._list(path)
            data = self._json(r, 200, True)
            self.assertIn("keep.txt", {x["name"] for x in data["items"]})
        r = self._download(os.path.join(alias, "keep.txt"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_data(), self.pf_keep_bytes)
        r.close()

        # mkdir / upload 经 junction 解析后包含 Program Files 组件 → 403
        r = self._mkdir(alias, "newdir")
        data = self._json(r, 403, False)
        self.assertEqual(data["error"], "该目录不允许新建")
        self._assert_no_leak(r)
        self.assertFalse(os.path.lexists(os.path.join(self.pf_sub, "newdir")))

        r = self._upload(alias, (io.BytesIO(b"pwn"), "pwn.txt"))
        data = self._json(r, 403, False)
        self.assertEqual(data["error"], "目标目录不允许上传")
        self._assert_no_leak(r)
        self.assertFalse(os.path.lexists(os.path.join(self.pf_sub, "pwn.txt")))

        # rename 源在 Program Files 内、或源是指向它的 junction 本身 → 400
        r = self._rename(os.path.join(alias, "keep.txt"), "renamed.txt")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "系统目录不允许重命名")
        self._assert_no_leak(r)
        r = self._rename(alias, "pf_moved")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "系统目录不允许重命名")
        self._assert_no_leak(r)
        self.assertTrue(os.path.lexists(alias))
        self.assertFalse(os.path.lexists(os.path.join(self.allowed, "pf_moved")))

        # copy / move：从 Program Files 复制/移出 → 400；移入/复制入 → 403
        for op in (self._copy, self._move):
            r = op(os.path.join(alias, "keep.txt"), self.allowed)
            data = self._json(r, 400, False)
            self.assertEqual(data["error"], "系统目录不允许操作")
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(self.allowed, "keep.txt")))

            r = op(self.hello_path, alias)
            data = self._json(r, 403, False)
            self.assertEqual(data["error"], "目标目录不允许写入")
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(self.pf_sub, "hello.txt")))

        # delete 逐个跳过
        targets = [os.path.join(alias, "keep.txt"), alias]
        r = self._delete(targets)
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (0, len(targets)))
        self._assert_no_leak(r)

        # 直接路径同样被拦截（junction 不是唯一入口）
        r = self._mkdir(self.pf_sub, "direct_new")
        self._json(r, 403, False)
        r = self._upload(self.pf_sub, (io.BytesIO(b"x"), "direct.txt"))
        self._json(r, 403, False)

        self.assertEqual(before, self._snapshot(self.pf_sub))
        self.assertTrue(os.path.lexists(alias))

    # ---------------------------------------------------- 8.3 短名
    @unittest.skipUnless(os.name == "nt", "8.3 短名测试需要 Windows")
    def test_short_name_aliases_cannot_bypass_realpath_checks(self):
        short_data = self._short_path(self.data_dir)
        if not short_data:
            self.skipTest("当前卷未启用 8.3 短名（GetShortPathNameW 无短别名）")
        short_pf = self._short_path(self.pf_sub)
        self.assertNotEqual(short_data.lower(), self.data_dir.lower())
        before_data = self._snapshot(self.data_dir)
        before_pf = self._snapshot(self.pf_sub)

        # 通过 data 的 8.3 短路径读：list / download 拒绝
        r = self._list(short_data)
        self._json(r, 403, False)
        self._assert_no_leak(r)
        short_auth = os.path.join(short_data, "auth.json")
        for method in ("GET", "POST"):
            r = self._download(short_auth, method)
            data = self._json(r, 403, False)
            self.assertEqual(data["error"], "该目录不允许下载")
            self._assert_no_leak(r)

        # 短路径写/改/删全部拒绝
        r = self._mkdir(short_data, "short_new")
        data = self._json(r, 403, False)
        self.assertEqual(data["error"], "该目录不允许新建")
        self._assert_no_leak(r)
        self.assertFalse(os.path.lexists(os.path.join(self.data_dir, "short_new")))

        r = self._upload(short_data, (io.BytesIO(b"pwn"), "short_pwn.txt"))
        data = self._json(r, 403, False)
        self._assert_no_leak(r)
        self.assertFalse(os.path.lexists(os.path.join(self.data_dir, "short_pwn.txt")))

        for op in (self._copy, self._move):
            r = op(short_auth, self.allowed)
            data = self._json(r, 400, False)
            self.assertEqual(data["error"], "系统目录不允许操作")
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(self.allowed, "auth.json")))

            r = op(self.hello_path, short_data)
            data = self._json(r, 403, False)
            self.assertEqual(data["error"], "目标目录不允许写入")
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(self.data_dir, "hello.txt")))

        r = self._rename(short_auth, "short_renamed.txt")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "系统目录不允许重命名")
        self._assert_no_leak(r)
        self.assertFalse(os.path.lexists(os.path.join(self.data_dir, "short_renamed.txt")))

        r = self._delete([short_auth])
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (0, 1))
        self._assert_no_leak(r)

        # Program Files 的 8.3 短路径同样命中真实路径黑名单
        if short_pf:
            self.assertNotEqual(short_pf.lower(), self.pf_sub.lower())
            r = self._mkdir(short_pf, "pf_short_new")
            self._json(r, 403, False)
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(self.pf_sub, "pf_short_new")))

            r = self._upload(short_pf, (io.BytesIO(b"pwn"), "pf_short_pwn.txt"))
            self._json(r, 403, False)
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(self.pf_sub, "pf_short_pwn.txt")))

            for op in (self._copy, self._move):
                r = op(os.path.join(short_pf, "keep.txt"), self.allowed)
                data = self._json(r, 400, False)
                self.assertEqual(data["error"], "系统目录不允许操作")
                self._assert_no_leak(r)
                self.assertFalse(os.path.lexists(os.path.join(self.allowed, "keep.txt")))

                r = op(self.hello_path, short_pf)
                data = self._json(r, 403, False)
                self.assertEqual(data["error"], "目标目录不允许写入")
                self._assert_no_leak(r)
                self.assertFalse(os.path.lexists(os.path.join(self.pf_sub, "hello.txt")))

            r = self._delete([os.path.join(short_pf, "keep.txt"), short_pf])
            data = self._json(r, 200, True)
            self.assertEqual((data["deleted"], data["skipped"]), (0, 2))
            self._assert_no_leak(r)

        self.assertEqual(before_data, self._snapshot(self.data_dir))
        self.assertEqual(before_pf, self._snapshot(self.pf_sub))

    # ---------------------------------------------------- 符号链接
    def test_symlink_aliases_to_data_rejected(self):
        alias = os.path.join(self.allowed, "s_data")
        self._make_symlink(alias, self.data_dir, True)
        file_link = os.path.join(self.allowed, "s_auth.json")
        self._make_symlink(file_link, self.auth_path, False)
        before = self._snapshot(self.data_dir)

        r = self._list(alias)
        data = self._json(r, 403, False)
        self.assertEqual(data["error"], "该目录不允许访问")
        self._assert_no_leak(r)
        for path in (file_link, os.path.join(alias, "auth.json")):
            for method in ("GET", "POST"):
                r = self._download(path, method)
                data = self._json(r, 403, False)
                self.assertEqual(data["error"], "该目录不允许下载")
                self._assert_no_leak(r)

        names, _ = self._item_names(self.allowed)
        self.assertNotIn("s_data", names)
        self.assertNotIn("s_auth.json", names)

        r = self._mkdir(alias, "newdir")
        self._json(r, 403, False)
        self.assertFalse(os.path.lexists(os.path.join(self.data_dir, "newdir")))
        r = self._upload(alias, (io.BytesIO(b"pwn"), "pwn.txt"))
        self._json(r, 403, False)
        self.assertFalse(os.path.lexists(os.path.join(self.data_dir, "pwn.txt")))
        for op in (self._copy, self._move):
            r = op(file_link, self.allowed)
            self._json(r, 400, False)
            self.assertFalse(os.path.lexists(os.path.join(self.allowed, "s_auth.json - 副本(1).json")))
            r = op(self.hello_path, alias)
            self._json(r, 403, False)
            self.assertFalse(os.path.lexists(os.path.join(self.data_dir, "hello.txt")))
        r = self._rename(file_link, "s_auth_renamed.json")
        self._json(r, 400, False)
        r = self._rename(alias, "s_data_renamed")
        self._json(r, 400, False)
        r = self._delete([file_link, alias])
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (0, 2))
        self.assertTrue(os.path.lexists(file_link))
        self.assertTrue(os.path.lexists(alias))
        self.assertEqual(before, self._snapshot(self.data_dir))

    # ----------------------------------------------- 目录树里的嵌套链接
    def test_directory_tree_with_nested_junction_rejected(self):
        tree = os.path.join(self.allowed, "tree")
        self._write(os.path.join(tree, "keep.txt"), b"tree keep")
        self._write(os.path.join(tree, "inner", "note.txt"), b"tree note")
        self._make_junction(os.path.join(tree, "nested"), self.data_dir)
        sub = os.path.join(self.allowed, "sub")
        before = self._snapshot(self.data_dir)

        r = self._copy(tree, sub)
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "源目录包含链接，不允许操作")
        self._assert_no_leak(r)
        self.assertFalse(os.path.lexists(os.path.join(sub, "tree")))

        r = self._move(tree, sub)
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "源目录包含链接，不允许操作")
        self._assert_no_leak(r)
        self.assertFalse(os.path.lexists(os.path.join(sub, "tree")))
        self.assertTrue(os.path.isfile(os.path.join(tree, "keep.txt")))

        r = self._delete([tree])
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (0, 1))
        self._assert_no_leak(r)
        self.assertTrue(os.path.isfile(os.path.join(tree, "keep.txt")))
        self.assertTrue(os.path.lexists(os.path.join(tree, "nested")))

        # 通过树里的链接直接读/复制/删 data 同样拒绝
        r = self._download(os.path.join(tree, "nested", "auth.json"))
        self._json(r, 403, False)
        r = self._copy(os.path.join(tree, "nested", "auth.json"), sub)
        self._json(r, 400, False)
        self.assertFalse(os.path.lexists(os.path.join(sub, "auth.json")))
        r = self._delete([os.path.join(tree, "nested", "auth.json")])
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (0, 1))
        self.assertEqual(before, self._snapshot(self.data_dir))

    # --------------------------------------------------------- 悬空 junction
    @unittest.skipUnless(os.name == "nt", "悬空 junction 测试需要 Windows")
    def test_dangling_junction_target_not_followed(self):
        ghost = os.path.join(self.root, "ghost_target")
        os.makedirs(ghost)
        dangling = os.path.join(self.allowed, "dangling_dir")
        self._make_junction(dangling, ghost)
        os.rmdir(ghost)
        self.assertTrue(os.path.lexists(dangling))
        self.assertFalse(os.path.exists(dangling))
        self.assertFalse(os.path.exists(ghost))

        # mkdir 写目标就是悬空 junction：按同名项目 400，不重建外部目录
        r = self._mkdir(self.allowed, "dangling_dir")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "已存在同名项目")
        self.assertFalse(os.path.lexists(ghost))

        # 把悬空 junction 当父目录上传/复制/移动：不是目录，400
        r = self._upload(dangling, (io.BytesIO(b"pwn"), "x.txt"))
        self._json(r, 400, False)
        self.assertFalse(os.path.lexists(ghost))
        r = self._copy(self.hello_path, dangling)
        self._json(r, 400, False)
        self.assertFalse(os.path.lexists(ghost))

        # 同名 filename 上传：自动避开悬空链接，写到允许目录的副本名
        r = self._upload(self.allowed, (io.BytesIO(b"safe alternate"), "dangling_dir"))
        data = self._json(r, 200, True)
        self.assertEqual(data["saved"], 1)
        alternate = os.path.join(self.allowed, "dangling_dir - 副本(1)")
        with open(alternate, "rb") as fh:
            self.assertEqual(fh.read(), b"safe alternate")
        self.assertTrue(os.path.lexists(dangling))
        self.assertFalse(os.path.exists(dangling))
        self.assertFalse(os.path.lexists(ghost))

        # 复制/移动目标同名处有悬空 junction：同样改名副本，不跟随
        ghost2 = os.path.join(self.root, "ghost_copy_target")
        os.makedirs(ghost2)
        dangling2 = os.path.join(self.allowed, "victim.txt")
        self._make_junction(dangling2, ghost2)
        os.rmdir(ghost2)
        src = os.path.join(self.allowed, "sub", "victim.txt")
        self._write(src, b"normal source")
        r = self._copy(src, self.allowed)
        data = self._json(r, 200, True)
        self.assertEqual(data["dest"], os.path.join(self.allowed, "victim - 副本(1).txt"))
        self.assertTrue(os.path.isfile(os.path.join(self.allowed, "victim - 副本(1).txt")))
        r = self._move(src, self.allowed)
        data = self._json(r, 200, True)
        self.assertEqual(data["dest"], os.path.join(self.allowed, "victim - 副本(2).txt"))
        self.assertTrue(os.path.isfile(os.path.join(self.allowed, "victim - 副本(2).txt")))
        self.assertFalse(os.path.exists(src))
        self.assertFalse(os.path.lexists(ghost2))

        # rename 到悬空链接同名处：400，不覆盖/不跟随
        r = self._rename(self.hello_path, "victim.txt")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "已存在同名项目")
        self.assertTrue(os.path.isfile(self.hello_path))
        self.assertFalse(os.path.lexists(ghost2))

        # delete 悬空链接本身（exists=False）跳过，目录项仍保留
        r = self._delete([dangling2])
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (0, 1))
        self.assertTrue(os.path.lexists(dangling2))
        self.assertFalse(os.path.lexists(ghost2))

    # ----------------------------------------------------- 悬空文件 symlink
    def test_dangling_file_symlink_target_not_followed(self):
        ghost_dir = os.path.join(self.root, "symlink_ghost")
        os.makedirs(ghost_dir)
        ghost = os.path.join(ghost_dir, "made.txt")
        link = os.path.join(self.allowed, "made.txt")
        self._make_symlink(link, ghost, False)
        self.assertTrue(os.path.lexists(link))
        self.assertFalse(os.path.exists(ghost))

        r = self._mkdir(self.allowed, "made.txt")
        self._json(r, 400, False)
        self.assertFalse(os.path.lexists(ghost))

        r = self._upload(self.allowed, (io.BytesIO(b"safe data"), "made.txt"))
        data = self._json(r, 200, True)
        self.assertEqual(data["saved"], 1)
        alternate = os.path.join(self.allowed, "made - 副本(1).txt")
        with open(alternate, "rb") as fh:
            self.assertEqual(fh.read(), b"safe data")
        self.assertFalse(os.path.lexists(ghost))
        self.assertTrue(os.path.lexists(link))

        src = os.path.join(self.allowed, "sub", "made.txt")
        self._write(src, b"copy source")
        r = self._copy(src, self.allowed)
        data = self._json(r, 200, True)
        self.assertNotEqual(data["dest"], link)
        self.assertTrue(os.path.isfile(data["dest"]))
        self.assertFalse(os.path.lexists(ghost))

        r = self._rename(self.hello_path, "made.txt")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "已存在同名项目")
        self.assertTrue(os.path.isfile(self.hello_path))
        self.assertFalse(os.path.lexists(ghost))

    # ---------------------------------------------------------- 硬链接
    def test_hardlink_alias_to_data_file_rejected(self):
        link = os.path.join(self.allowed, "auth_hardlink.txt")
        try:
            os.link(self.auth_path, link)
        except (OSError, NotImplementedError, AttributeError) as exc:
            self.skipTest("当前文件系统不支持硬链接: %r" % (exc,))
        self.assertGreaterEqual(os.stat(link).st_nlink, 2)
        before = self._snapshot(self.data_dir)

        # 列表看不到硬链接别名
        names, _ = self._item_names(self.allowed)
        self.assertNotIn("auth_hardlink.txt", names)
        self.assertIn("hello.txt", names)

        # 下载 GET/POST：403
        for method in ("GET", "POST"):
            r = self._download(link, method)
            data = self._json(r, 403, False)
            self.assertEqual(data["error"], "该目录不允许下载")
            self._assert_no_leak(r)

        # copy / move / rename / delete 全部拒绝且不改动链接或 data
        sub = os.path.join(self.allowed, "sub")
        for op in (self._copy, self._move):
            r = op(link, sub)
            data = self._json(r, 400, False)
            self.assertEqual(data["error"], "系统目录不允许操作")
            self._assert_no_leak(r)
            self.assertFalse(os.path.lexists(os.path.join(sub, "auth_hardlink.txt")))
        r = self._rename(link, "auth_hardlink_renamed.txt")
        data = self._json(r, 400, False)
        self.assertEqual(data["error"], "系统目录不允许重命名")
        self._assert_no_leak(r)
        self.assertTrue(os.path.isfile(link))
        r = self._delete([link])
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (0, 1))
        self._assert_no_leak(r)
        self.assertTrue(os.path.isfile(link))

        # 上传同名文件：不覆盖硬链接，选择副本名写全新 inode
        r = self._upload(self.allowed, (io.BytesIO(b"new separate inode"), "auth_hardlink.txt"))
        data = self._json(r, 200, True)
        self.assertEqual(data["saved"], 1)
        alternate = os.path.join(self.allowed, "auth_hardlink - 副本(1).txt")
        with open(alternate, "rb") as fh:
            self.assertEqual(fh.read(), b"new separate inode")
        with open(link, "rb") as fh:
            self.assertEqual(fh.read(), self.auth_text.encode("utf-8"))
        with open(self.auth_path, "rb") as fh:
            self.assertEqual(fh.read(), self.auth_text.encode("utf-8"))
        self.assertEqual(before, self._snapshot(self.data_dir))

    # ------------------------------------------------------- 错误不泄露
    def test_error_responses_do_not_leak_absolute_paths(self):
        sentinel = "TOP_SECRET_SENTINEL_DIR_V305"
        missing = os.path.join(self.root, sentinel, "missing.txt")
        before = self._snapshot(self.data_dir)
        before_pf = self._snapshot(self.pf_sub)

        error_cases = [
            self._list(missing),
            self._download(missing),
            self._upload(missing, (io.BytesIO(b"x"), "x.txt")),
            self._mkdir(missing, "x"),
            self._copy(missing, self.allowed),
            self._move(missing, self.allowed),
            self._copy(self.hello_path, missing),
            self._move(self.hello_path, missing),
            self._rename(missing, "x"),
            self._list(self.data_dir),
            self._download(self.auth_path),
            self._upload(self.data_dir, (io.BytesIO(b"x"), "x.txt")),
            self._mkdir(self.data_dir, "x"),
            self._copy(self.auth_path, self.allowed),
            self._move(self.auth_path, self.allowed),
            self._copy(self.hello_path, self.data_dir),
            self._move(self.hello_path, self.data_dir),
            self._rename(self.auth_path, "x"),
            self._mkdir(self.pf_sub, "x"),
            self._upload(self.pf_sub, (io.BytesIO(b"x"), "x.txt")),
            self._copy(self.pf_keep, self.allowed),
            self._move(self.pf_keep, self.allowed),
            self._copy(self.hello_path, self.pf_sub),
            self._move(self.hello_path, self.pf_sub),
            self._rename(self.pf_keep, "x"),
        ]
        for r in error_cases:
            self.assertIn(r.status_code, (400, 403))
            self.assertFalse(r.get_json(silent=True).get("ok"))
            self._assert_no_leak(r, missing, sentinel)

        r = self._delete([self.auth_path, missing])
        data = self._json(r, 200, True)
        self.assertEqual((data["deleted"], data["skipped"]), (0, 2))
        self._assert_no_leak(r, missing, sentinel)

        # 非法 JSON 字段类型也不抛出带路径的异常，不产生写入
        r = self.client.post("/api/fs/mkdir", json={"path": [self.allowed], "name": "bad"})
        self._json(r, 400, False)
        self._assert_no_leak(r, self.allowed)
        r = self.client.post("/api/fs/delete", json={"paths": [{"bad": self.auth_path}]})
        data = self._json(r, 200, True)
        self.assertEqual(data["deleted"], 0)
        self._assert_no_leak(r)

        self.assertFalse(os.path.lexists(os.path.join(self.root, sentinel)))
        self.assertEqual(before, self._snapshot(self.data_dir))
        self.assertEqual(before_pf, self._snapshot(self.pf_sub))


if __name__ == "__main__":
    unittest.main(verbosity=2)
