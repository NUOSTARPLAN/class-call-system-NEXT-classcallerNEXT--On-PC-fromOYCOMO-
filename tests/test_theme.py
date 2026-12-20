# -*- coding: utf-8 -*-
"""主题插件系统（theme.py）的测试。

覆盖四块：
  1) 发现与校验：内置主题能被列出；清单不合格的插件被跳过而不报错
  2) 注入：HTML 响应被加上 <link> 与 data-theme，且幂等
  3) 接口：列表 / 切换（管理员）/ 未知主题 400 / 资源 404
  4) 安全：资源路径不能穿越出插件目录；非 HTML 响应不被注入
"""
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
sys.path.insert(0, os.path.join(HERE, "stubs"))
sys.path.insert(0, APP_DIR)

import accounts  # noqa: E402
import security  # noqa: E402
import theme     # noqa: E402

accounts.set_db_path(os.path.join(accounts.DATA_DIR, "app.db"))

import app as app_module  # noqa: E402

LOCAL = {"REMOTE_ADDR": "127.0.0.1"}


def _write_plugin(root, pid, manifest, css="body{}"):
    folder = os.path.join(root, pid)
    os.makedirs(folder, exist_ok=True)
    with open(os.path.join(folder, "plugin.json"), "w", encoding="utf-8") as f:
        if isinstance(manifest, str):
            f.write(manifest)
        else:
            json.dump(manifest, f, ensure_ascii=False)
    if css is not None:
        with open(os.path.join(folder, "theme.css"), "w", encoding="utf-8") as f:
            f.write(css)
    return folder


ADMIN_USER = "theme_admin"
ADMIN_PWD = "theme_admin_pw"


def ensure_admin():
    """上游 2.0.30+ 取消内置管理员，测试里显式建一个并设为可用。"""
    accounts.init_db()
    if accounts.count_users() == 0:
        accounts.create_user(ADMIN_USER, ADMIN_PWD, role="admin", must_change=False)
    admin = accounts.first_admin() if hasattr(accounts, "first_admin") else accounts.get_user(ADMIN_USER)
    if admin is None:
        return None
    accounts.set_password(admin["id"], ADMIN_PWD, must_change=False)
    accounts.set_status(admin["id"], accounts.STATUS_ACTIVE)
    accounts.revoke_user_sessions(admin["id"])
    return admin


class DiscoveryTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="theme-plugins-")
        self.plugins_dir = os.path.join(self.tmp, "plugins")
        os.makedirs(self.plugins_dir, exist_ok=True)
        self._old = theme.DATA_DIR
        theme.DATA_DIR = self.tmp          # 扫描 DATA_DIR/plugins
        theme.list_plugins(refresh=True)

    def tearDown(self):
        theme.DATA_DIR = self._old
        theme.list_plugins(refresh=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_builtin_themes_are_listed(self):
        ids = [p["id"] for p in theme.list_plugins(refresh=True)]
        # 内置主题按 order 排序；fur-full 已按要求删除；新增 cinnabar（浅色红）与 midnight-rose（黑底粉）
        self.assertEqual(ids, ["office-light", "fur-restrained",
                               "poolside", "nightpack", "bloomcat",
                               "cinnabar", "midnight-rose"])
        self.assertNotIn("fur-full", ids)
        self.assertIsNone(theme.get_plugin("fur-full"))
        plug = theme.get_plugin("fur-restrained")
        self.assertTrue(plug["builtin"])
        self.assertTrue(plug["css_path"].endswith("theme.css"))
        self.assertEqual(
            plug["description"],
            "深色玻璃拟态 + 暖琥珀主色 + 毛绒渐变与爪印点缀，长时间投影也耐看。")
        self.assertNotIn("克制版", plug["description"])

    def test_user_plugin_from_data_dir(self):
        _write_plugin(self.plugins_dir, "my-theme", {
            "name": "我的主题", "css": "theme.css",
            "preview": {"bg": "#000000", "accent": "#ff0000"},
        })
        plug = theme.get_plugin("my-theme")
        self.assertIsNotNone(plug)
        self.assertFalse(plug["builtin"])
        self.assertEqual(plug["preview"]["accent"], "#ff0000")

    def test_missing_css_is_skipped(self):
        _write_plugin(self.plugins_dir, "broken-css", {"name": "缺 CSS"}, css=None)
        self.assertIsNone(theme.get_plugin("broken-css"))

    def test_bad_json_is_skipped(self):
        _write_plugin(self.plugins_dir, "broken-json", "{not json")
        self.assertIsNone(theme.get_plugin("broken-json"))

    def test_bad_id_is_ignored(self):
        # 目录名带大写/点/空格都不合法
        for bad in ("Bad Name", "a.b", "../evil"):
            os.makedirs(os.path.join(self.plugins_dir, bad), exist_ok=True)
        ids = [p["id"] for p in theme.list_plugins(refresh=True)]
        self.assertNotIn("Bad Name", ids)
        self.assertNotIn("a.b", ids)

    def test_js_manifest_without_file_is_dropped(self):
        _write_plugin(self.plugins_dir, "no-js", {"name": "无脚本", "js": "missing.js"})
        plug = theme.get_plugin("no-js")
        self.assertIsNotNone(plug)
        self.assertEqual(plug["js"], "")

    def test_invalid_preview_colors_are_dropped(self):
        _write_plugin(self.plugins_dir, "bad-color", {
            "name": "颜色有问题",
            "preview": {"bg": "red; background:url(x)", "accent": "#ff0"},
        })
        plug = theme.get_plugin("bad-color")
        self.assertEqual(plug["preview"], {"accent": "#ff0"})


class InjectTest(unittest.TestCase):

    HTML = ('<!DOCTYPE html><html lang="zh-CN"><head><title>x</title></head>'
            '<body>hi</body></html>')

    def test_inject_adds_link_and_attribute(self):
        plug = theme.get_plugin("fur-restrained")
        out = theme.inject(self.HTML, plug)
        self.assertIn('data-theme="fur-restrained"', out)
        self.assertIn('/theme/fur-restrained.css', out)
        self.assertIn("</head>", out)

    def test_inject_is_idempotent(self):
        plug = theme.get_plugin("fur-restrained")
        once = theme.inject(self.HTML, plug)
        twice = theme.inject(once, plug)
        self.assertEqual(once, twice)
        self.assertEqual(once.count("/theme/fur-restrained.css"), 1)

    def test_js_theme_adds_script_tag(self):
        # 内置主题都不带 theme.js 了；用临时插件目录验证「带 JS 的主题」注入路径。
        tmp = tempfile.mkdtemp(prefix="theme-js-")
        old = theme.DATA_DIR
        try:
            theme.DATA_DIR = tmp
            folder = _write_plugin(os.path.join(tmp, "plugins"), "js-theme", {
                "name": "带脚本的主题", "js": "theme.js",
            })
            with open(os.path.join(folder, "theme.js"), "w", encoding="utf-8") as f:
                f.write("/* js */")
            theme.list_plugins(refresh=True)
            plug = theme.get_plugin("js-theme")
            self.assertIsNotNone(plug)
            self.assertEqual(plug["js"], "theme.js")
            out = theme.inject(self.HTML, plug)
            self.assertIn("/theme/js-theme/theme.js", out)
            self.assertIn('data-theme="js-theme"', out)
        finally:
            theme.DATA_DIR = old
            theme.list_plugins(refresh=True)
            shutil.rmtree(tmp, ignore_errors=True)

    def test_no_plug_returns_html(self):
        self.assertEqual(theme.inject(self.HTML, None), self.HTML)


class ApiTest(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.app = app_module.app
        cls.app.config["TESTING"] = True
        app_module.wizard_done = lambda: True
        security.set_https_available(False)
        ensure_admin()

    def setUp(self):
        ensure_admin()
        self.client = self.app.test_client()
        self._old_theme = str(app_module.get_config().get("theme") or "")
        theme.set_active("")

    def tearDown(self):
        theme.set_active(self._old_theme)

    # --- 列表 ---------------------------------------------------------
    def test_list_requires_login_or_returns_ok_for_local(self):
        r = self.client.get("/api/theme/list", environ_base=LOCAL)
        self.assertEqual(r.status_code, 200)
        data = r.get_json()
        ids = [t["id"] for t in data["themes"]]
        for pid in ("office-light", "fur-restrained",
                    "poolside", "nightpack", "bloomcat"):
            self.assertIn(pid, ids)
        self.assertNotIn("fur-full", ids)
        self.assertEqual(data["active"], "")

    def test_remote_without_login_is_rejected(self):
        r = self.client.get("/api/theme/list", environ_base={"REMOTE_ADDR": "192.168.1.50"})
        self.assertIn(r.status_code, (401, 403))

    # --- 切换 ---------------------------------------------------------
    def test_select_theme_saves_config(self):
        r = self.client.post("/api/theme/select", json={"id": "fur-restrained"},
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(app_module.get_config().get("theme"), "fur-restrained")
        self.assertEqual(r.get_json()["theme"], "fur-restrained")

    def test_select_unknown_theme_is_400(self):
        r = self.client.post("/api/theme/select", json={"id": "no-such-theme"},
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 400)

    def test_select_removed_theme_is_400(self):
        """已删除的内置主题 fur-full 不能再被选中。"""
        r = self.client.post("/api/theme/select", json={"id": "fur-full"},
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(app_module.get_config().get("theme"), "")

    def test_select_empty_resets(self):
        theme.set_active("fur-restrained")
        r = self.client.post("/api/theme/select", json={"id": ""}, environ_base=LOCAL)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(app_module.get_config().get("theme"), "")

    # --- 页面注入 -----------------------------------------------------
    def test_page_is_themed_when_active(self):
        theme.set_active("fur-restrained")
        r = self.client.get("/", environ_base=LOCAL)
        html = r.get_data(as_text=True)
        self.assertIn('data-theme="fur-restrained"', html)
        self.assertIn("/theme/fur-restrained.css", html)

    def test_json_is_not_themed(self):
        theme.set_active("fur-restrained")
        r = self.client.get("/api/health", environ_base=LOCAL)
        self.assertNotIn(b"data-theme", r.data)

    # --- 资源 ---------------------------------------------------------
    def test_css_route_serves_stylesheet(self):
        r = self.client.get("/theme/fur-restrained.css")
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/css", r.headers.get("Content-Type", ""))
        self.assertIn(b'data-theme="fur-restrained"', r.data)

    def test_theme_css_is_public_without_login(self):
        """登录页是匿名可见的，它的皮肤也必须匿名可取。

        曾经这里被"页面登录闸门"302 到 /login，浏览器把 HTML 当 CSS 丢掉，
        结果登录页永远是原生样式。
        """
        r = self.client.get("/theme/fur-restrained.css",
                            environ_base={"REMOTE_ADDR": "203.0.113.9"})
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/css", r.headers.get("Content-Type", ""))

    def test_login_page_renders_theme_for_anonymous(self):
        theme.set_active("fur-restrained")
        r = self.client.get("/login", environ_base={"REMOTE_ADDR": "203.0.113.9"})
        html = r.get_data(as_text=True)
        self.assertIn('data-theme="fur-restrained"', html)
        self.assertIn("/theme/fur-restrained.css", html)

    def test_unknown_theme_css_is_404(self):
        r = self.client.get("/theme/nope.css")
        self.assertEqual(r.status_code, 404)

    def test_removed_theme_assets_are_404(self):
        self.assertEqual(self.client.get("/theme/fur-full.css").status_code, 404)
        self.assertEqual(self.client.get("/theme/fur-full/theme.js").status_code, 404)

    def test_traversal_is_blocked(self):
        plug = theme.get_plugin("fur-restrained")
        self.assertIsNone(theme._safe_join(plug["folder"], "../../app.py"))
        self.assertIsNone(theme._safe_join(plug["folder"], "/etc/passwd"))
        r = self.client.get("/theme/fur-restrained/..%2F..%2Fapp.py")
        self.assertIn(r.status_code, (404, 400))


# ---------------------------------------------------------------------------
# 主题包导入 / 删除 / 权限
# ---------------------------------------------------------------------------
def _zip(files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _valid_files(pid="ext-test", css='html[data-theme="ext-test"] body{background:#fff}'):
    return {
        "plugin.json": json.dumps({"schema": 1, "id": pid, "name": "外部测试主题",
                                   "css": "theme.css", "version": "0.1.0"},
                                  ensure_ascii=False),
        "theme.css": css,
    }


class PackageTest(unittest.TestCase):
    """导入/删除主题包。全部在临时 data 目录里进行，不碰仓库 data/。"""

    @classmethod
    def setUpClass(cls):
        cls.app = app_module.app
        cls.app.config["TESTING"] = True
        app_module.wizard_done = lambda: True
        security.set_https_available(False)
        accounts.init_db()

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="theme-import-")
        self._old_data_dir = theme.DATA_DIR
        theme.DATA_DIR = self.tmp
        theme.list_plugins(refresh=True)

        self.client = self.app.test_client()
        self._old_theme = str(app_module.get_config().get("theme") or "")
        theme.set_active("")

        # 管理员与一个普通老师
        ensure_admin()
        self.teacher, err = accounts.create_user("theme_teacher", "pass1234",
                                                 must_change=False)

    def tearDown(self):
        theme.set_active(self._old_theme)
        theme.DATA_DIR = self._old_data_dir
        theme.list_plugins(refresh=True)
        shutil.rmtree(self.tmp, ignore_errors=True)

    # --- 小工具 ---
    def login_admin(self):
        r = self.client.post("/api/auth/login",
                             json={"username": ADMIN_USER, "password": ADMIN_PWD},
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 200)
        return r

    def login_teacher(self):
        r = self.client.post("/api/auth/login",
                             json={"username": "theme_teacher", "password": "pass1234"},
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 200)
        return r

    def post_zip(self, files, overwrite=False):
        data = {"file": (io.BytesIO(_zip(files)), "theme.zip")}
        if overwrite:
            data["overwrite"] = "1"
        return self.client.post("/api/theme/import", data=data,
                                content_type="multipart/form-data",
                                environ_base=LOCAL)

    # --- 导入成功 ---
    def test_admin_imports_package(self):
        self.login_admin()
        r = self.post_zip(_valid_files())
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        body = r.get_json()
        self.assertEqual(body["theme"]["id"], "ext-test")
        self.assertFalse(body["replaced"])
        plug = theme.get_plugin("ext-test")
        self.assertIsNotNone(plug)
        self.assertFalse(plug["builtin"])
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "plugins", "ext-test", "theme.css")))

    def test_imported_theme_can_be_selected_and_served(self):
        self.login_admin()
        self.post_zip(_valid_files())
        theme.set_active("ext-test")
        r = self.client.get("/theme/ext-test.css")
        self.assertEqual(r.status_code, 200)
        self.assertIn(b"ext-test", r.data)
        html = self.client.get("/", environ_base=LOCAL).get_data(as_text=True)
        self.assertIn('data-theme="ext-test"', html)

    def test_trailing_folder_is_accepted(self):
        files = {"mytheme/" + k: v for k, v in
                 _valid_files("mytheme").items()}
        self.login_admin()
        r = self.post_zip(files)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertIsNotNone(theme.get_plugin("mytheme"))

    # --- 导入失败的各种包 ---
    def test_rejects_path_traversal(self):
        files = _valid_files()
        files["../evil.css"] = "body{}"
        self.login_admin()
        r = self.post_zip(files)
        self.assertEqual(r.status_code, 400)
        self.assertIn("不接受", r.get_json()["error"])

    def test_rejects_absolute_path(self):
        files = _valid_files()
        files["/etc/passwd"] = "x"
        self.login_admin()
        self.assertEqual(self.post_zip(files).status_code, 400)

    def test_rejects_disallowed_extension(self):
        files = _valid_files()
        files["payload.exe"] = "MZ"
        self.login_admin()
        r = self.post_zip(files)
        self.assertEqual(r.status_code, 400)
        self.assertIn(".exe", r.get_json()["error"])

    def test_rejects_missing_css(self):
        files = _valid_files()
        del files["theme.css"]
        self.login_admin()
        r = self.post_zip(files)
        self.assertEqual(r.status_code, 400)
        self.assertIn("theme.css", r.get_json()["error"])

    def test_rejects_bad_json(self):
        files = {"plugin.json": "{not json", "theme.css": "body{}"}
        self.login_admin()
        self.assertEqual(self.post_zip(files).status_code, 400)

    def test_rejects_newer_schema(self):
        files = {"plugin.json": json.dumps({"schema": 9, "id": "future",
                                            "css": "theme.css"}),
                 "theme.css": "body{}"}
        self.login_admin()
        r = self.post_zip(files)
        self.assertEqual(r.status_code, 400)
        self.assertIn("格式版本", r.get_json()["error"])

    def test_rejects_bad_id(self):
        files = _valid_files("Bad_ID")
        self.login_admin()
        self.assertEqual(self.post_zip(files).status_code, 400)

    def test_not_a_zip(self):
        self.login_admin()
        r = self.client.post("/api/theme/import",
                             data={"file": (io.BytesIO(b"not a zip"), "x.zip")},
                             content_type="multipart/form-data",
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 400)

    def test_existing_id_needs_overwrite(self):
        self.login_admin()
        self.assertEqual(self.post_zip(_valid_files()).status_code, 200)
        second = self.post_zip(_valid_files())
        self.assertEqual(second.status_code, 400)
        self.assertIn("已存在", second.get_json()["error"])
        third = self.post_zip(_valid_files(), overwrite=True)
        self.assertEqual(third.status_code, 200)
        self.assertTrue(third.get_json()["replaced"])

    # --- 权限 ---
    def test_teacher_can_import_but_js_is_stripped(self):
        files = _valid_files()
        files["plugin.json"] = json.dumps({"schema": 1, "id": "ext-test",
                                           "name": "带脚本的主题",
                                           "css": "theme.css", "js": "theme.js"},
                                          ensure_ascii=False)
        files["theme.js"] = "document.title='pwned';"
        self.login_teacher()
        r = self.post_zip(files)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        plug = theme.get_plugin("ext-test")
        self.assertIsNotNone(plug)
        self.assertEqual(plug["js"], "", "普通用户导入应剥离脚本，只留样式")

    def test_admin_import_keeps_js(self):
        files = _valid_files()
        files["plugin.json"] = json.dumps({"schema": 1, "id": "ext-admin",
                                           "name": "管理员带脚本",
                                           "css": "theme.css", "js": "theme.js"},
                                          ensure_ascii=False)
        files["theme.js"] = "/* ok */"
        self.login_admin()
        r = self.post_zip(files)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        plug = theme.get_plugin("ext-admin")
        self.assertEqual(plug["js"], "theme.js")

    def test_teacher_can_switch_theme(self):
        self.login_teacher()
        r = self.client.post("/api/theme/select", json={"id": "office-light"},
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(app_module.get_config().get("theme"), "office-light")

    def test_teacher_can_delete_custom_theme(self):
        self.login_admin()
        self.post_zip(_valid_files())
        self.client.post("/api/auth/logout", environ_base=LOCAL)
        self.login_teacher()
        r = self.client.post("/api/theme/delete", json={"id": "ext-test"},
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertIsNone(theme.get_plugin("ext-test"))

    # --- 删除 ---
    def test_delete_builtin_is_rejected(self):
        self.login_admin()
        r = self.client.post("/api/theme/delete", json={"id": "office-light"},
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 400)
        self.assertIsNotNone(theme.get_plugin("office-light"))

    def test_delete_custom_removes_and_resets_active(self):
        self.login_admin()
        self.post_zip(_valid_files())
        theme.set_active("ext-test")
        r = self.client.post("/api/theme/delete", json={"id": "ext-test"},
                             environ_base=LOCAL)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertIsNone(theme.get_plugin("ext-test"))
        self.assertFalse(os.path.isdir(os.path.join(self.tmp, "plugins", "ext-test")))
        self.assertEqual(theme.active_id(), "", "删掉当前主题应退回原生样式")



if __name__ == "__main__":
    unittest.main()
