# -*- coding: utf-8 -*-
"""功能插件系统（plugin_system.py）的测试。

分七块：
  1) 清单校验：id/版本/api/权限/钩子/设置 schema/nav/依赖
  2) 发现：只收 feature、坏插件被标记但不拖垮整站、用户目录覆盖内置
  3) 设置：默认值、类型校验、落盘、未知键
  4) 生命周期：启动全量加载、启停即生效、钩子顺序与隔离、自动禁用、定时任务
  5) 界面：导航/卡片（含 when 条件）、页面注入幂等
  6) 安装：zip 结构/路径穿越/符号链接/可执行文件/主题包/覆盖/卸载
  7) 市场：本地 catalog、SHA-256 校验、安装

所有用例都在临时目录里跑（configure_paths），不碰真实的 data/。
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

import plugin_system as ps  # noqa: E402
from flask import Flask        # noqa: E402


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def write_plugin(root, pid, manifest=None, main_src=None, extra=None):
    """在 root 下造一个插件目录。manifest 里的字段会覆盖默认值。"""
    folder = os.path.join(root, pid)
    os.makedirs(folder, exist_ok=True)
    man = {"id": pid, "name": pid, "version": "1.0.0", "type": "feature", "api": 1}
    if manifest:
        man.update(manifest)
    if man.get("_no_id"):
        man.pop("_no_id")
        man.pop("id")
    with open(os.path.join(folder, "plugin.json"), "w", encoding="utf-8") as f:
        json.dump(man, f, ensure_ascii=False)
    if main_src is None:
        main_src = "def register(ctx):\n    ctx.log('hello')\n"
    with open(os.path.join(folder, "main.py"), "w", encoding="utf-8") as f:
        f.write(main_src)
    for name, text in (extra or {}).items():
        path = os.path.join(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True) if os.path.dirname(path) else None
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return folder


def make_zip(files):
    """把 {路径: 文本} 打成 zip 字节。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


MANIFEST_MIN = '{"id": "%s", "name": "测试插件", "version": "1.0.0", "type": "feature"}'
MAIN_MIN = "def register(ctx):\n    ctx.log('hi')\n"


class Sandbox(object):
    """一套隔离的"程序根 + 内置插件目录 + data 目录"。"""

    def __init__(self):
        self.root = tempfile.mkdtemp(prefix="pluginsys-")
        self.app_dir = os.path.join(self.root, "2.0.0")
        self.builtin = os.path.join(self.app_dir, "plugins")
        self.user = os.path.join(self.root, "data", "plugins")
        self.data = os.path.join(self.root, "data")
        os.makedirs(self.builtin)
        os.makedirs(self.data)
        with open(os.path.join(self.root, "version.json"), "w", encoding="utf-8") as f:
            json.dump({"version": "2.0.29"}, f)
        ps.configure_paths(base_dir=self.app_dir, data_dir=self.data)
        ps.reset_caches()
        ps.stop_scheduler()
        self.roster = [{"number": "1", "name": "甲"}, {"number": "2", "name": "乙"}]
        self.calls = [{"time": time.strftime("%Y-%m-%d") + " 09:00:00",
                       "number": "1", "name": "甲"}]
        self.config = {"theme": ""}
        self.spoken = []
        self.notes = []
        ps.init(get_config=lambda: dict(self.config),
                save_config=self._save_config,
                get_roster=lambda: list(self.roster),
                save_roster=self._save_roster,
                get_calls=lambda: list(self.calls),
                speak=lambda text, cfg: self.spoken.append(text),
                notify=lambda text, level="info": self.notes.append(text),
                audit=lambda *a, **k: None)

    def _save_config(self, cfg):
        self.config = dict(cfg)

    def _save_roster(self, roster):
        self.roster = list(roster)

    def fake_login(self, admin=True, logged_in=True):
        # 记住真的 login 模块，测试结束要还回去（否则会污染其它测试）
        if "_orig_login" not in self.__dict__:
            self._orig_login = sys.modules.get("login")
        fake = types.ModuleType("login")
        if not logged_in:
            fake.current_user = lambda: None
        elif admin:
            fake.current_user = lambda: {"id": "1", "username": "admin",
                                         "is_admin": True}
        else:
            fake.current_user = lambda: {"id": "2", "username": "teacher",
                                         "is_admin": False}
        sys.modules["login"] = fake
        return fake

    def build_app(self, load=True, admin=True, logged_in=True):
        self.fake_login(admin=admin, logged_in=logged_in)
        app = Flask(__name__, template_folder=os.path.join(APP_DIR, "templates"))
        app.config["TESTING"] = True
        app.register_blueprint(ps.plugin_bp)
        ps.bootstrap(app, load_enabled=load)
        return app

    def cleanup(self):
        try:
            ps.stop_scheduler()
        except Exception:
            pass
        ps.reset_caches()
        for name in list(sys.modules):
            if name.startswith("ccplugin_"):
                sys.modules.pop(name, None)
        # 把真的 login 模块放回去（stub 只在单个用例里有效）
        sys.modules.pop("login", None)
        original = self.__dict__.get("_orig_login")
        if original is not None:
            sys.modules["login"] = original
        shutil.rmtree(self.root, ignore_errors=True)


class Base(unittest.TestCase):
    def setUp(self):
        self.box = Sandbox()
        self.addCleanup(self.box.cleanup)

    # 常用简写
    def write(self, pid, **kw):
        return write_plugin(self.box.builtin, pid, **kw)

    def discovered(self):
        return ps.discover(refresh=True)


# ---------------------------------------------------------------------------
# 1) 清单校验
# ---------------------------------------------------------------------------
class ManifestTest(Base):

    def _manifest(self, pid="demo", **over):
        folder = self.write(pid, manifest=over or None)
        return ps.parse_manifest(folder, pid)

    def test_minimal_normalised(self):
        m = self._manifest()
        self.assertEqual(m["id"], "demo")
        self.assertEqual(m["type"], "feature")
        self.assertEqual(m["entry"], "main.py")
        self.assertEqual(m["access"], "user")
        self.assertEqual(m["priority"], 100)
        self.assertFalse(m["default_enabled"])
        self.assertEqual(m["permissions"], [])
        self.assertEqual(m["settings"], [])

    def test_id_must_match_dir(self):
        folder = self.write("demo", manifest={"id": "other"})
        with self.assertRaises(ps.PluginError):
            ps.parse_manifest(folder, "demo")

    def test_bad_id(self):
        folder = self.write("Demo", manifest={"id": "Demo"})
        with self.assertRaises(ps.PluginError):
            ps.parse_manifest(folder, "Demo")

    def test_api_too_new(self):
        with self.assertRaises(ps.PluginError) as ctx:
            self._manifest(api=99)
        self.assertIn("API", str(ctx.exception))

    def test_bad_version(self):
        with self.assertRaises(ps.PluginError):
            self._manifest(version="v1")

    def test_missing_entry_file(self):
        folder = write_plugin(self.box.builtin, "demo")
        os.remove(os.path.join(folder, "main.py"))
        with self.assertRaises(ps.PluginError) as ctx:
            ps.parse_manifest(folder, "demo")
        self.assertIn("入口文件", str(ctx.exception))

    def test_unknown_permission(self):
        with self.assertRaises(ps.PluginError) as ctx:
            self._manifest(permissions=["roster:read", "root:shell"])
        self.assertIn("未知权限", str(ctx.exception))

    def test_unknown_hook(self):
        with self.assertRaises(ps.PluginError):
            self._manifest(hooks=["call.before", "no.such.event"])

    def test_settings_schema(self):
        m = self._manifest(settings=[
            {"key": "a", "type": "bool", "default": True},
            {"key": "b", "type": "int", "default": 3, "min": 1, "max": 5},
            {"key": "c", "type": "select", "options": ["x", "y"], "default": "y"},
            {"key": "d", "type": "text", "default": "hi\n"},
        ])
        self.assertEqual([s["key"] for s in m["settings"]], ["a", "b", "c", "d"])
        self.assertEqual(m["settings"][2]["default"], "y")

    def test_settings_bad_key(self):
        with self.assertRaises(ps.PluginError):
            self._manifest(settings=[{"key": "Bad-Key", "type": "str"}])

    def test_settings_bad_default(self):
        with self.assertRaises(ps.PluginError):
            self._manifest(settings=[{"key": "n", "type": "int", "default": 99,
                                      "max": 5}])

    def test_settings_duplicate_key(self):
        with self.assertRaises(ps.PluginError):
            self._manifest(settings=[{"key": "a"}, {"key": "a"}])

    def test_select_without_options(self):
        with self.assertRaises(ps.PluginError):
            self._manifest(settings=[{"key": "s", "type": "select"}])

    def test_nav_url_must_be_absolute(self):
        with self.assertRaises(ps.PluginError):
            self._manifest(nav={"label": "x", "url": "http://evil.example/"})

    def test_nav_defaults(self):
        m = self._manifest(nav={"label": "面板"})
        self.assertEqual(m["nav"]["url"], "/x/demo/")
        self.assertEqual(m["nav"]["order"], 100)

    def test_requires_app_version(self):
        with self.assertRaises(ps.PluginError) as ctx:
            self._manifest(requires={"app": ">=9.0.0"})
        self.assertIn("主程序版本", str(ctx.exception))

    def test_requires_app_version_ok(self):
        m = self._manifest(requires={"app": ">=2.0.1"})
        self.assertEqual(m["requires"]["app"], ">=2.0.1")

    def test_theme_type_skipped_by_discovery(self):
        folder = self.write("mytheme", manifest={"css": "theme.css",
                                                 "type": "theme"})
        with open(os.path.join(folder, "theme.css"), "w", encoding="utf-8") as f:
            f.write("body{}")
        self.assertNotIn("mytheme", self.discovered())

    def test_version_compare(self):
        self.assertTrue(ps._check_version(">=2.0.20", "2.0.29"))
        self.assertFalse(ps._check_version(">=2.1.0", "2.0.29"))
        self.assertTrue(ps._check_version("!=2.0.1,>=2.0.5", "2.0.29"))
        self.assertTrue(ps._check_version("", "2.0.29"))


# ---------------------------------------------------------------------------
# 2) 发现
# ---------------------------------------------------------------------------
class DiscoveryTest(Base):

    def test_finds_feature_plugins(self):
        self.write("alpha")
        self.write("beta")
        found = self.discovered()
        self.assertEqual(sorted(found), ["alpha", "beta"])
        self.assertFalse(found["alpha"]["broken"])

    def test_user_dir_wins(self):
        self.write("alpha", manifest={"name": "内置版"})
        write_plugin(self.box.user, "alpha", manifest={"name": "用户版"})
        found = self.discovered()
        self.assertEqual(found["alpha"]["manifest"]["name"], "用户版")
        self.assertFalse(found["alpha"]["builtin"])

    def test_broken_plugin_is_marked(self):
        folder = self.write("bad", manifest={"api": 999})
        found = self.discovered()
        self.assertTrue(found["bad"]["broken"])
        self.assertIn("API", found["bad"]["error"])
        info = ps.plugin_info("bad")
        self.assertTrue(info["broken"])
        self.assertFalse(info["enabled"])

    def test_ignores_non_plugin_dirs(self):
        os.makedirs(os.path.join(self.box.builtin, "not-a-plugin"))
        with open(os.path.join(self.box.builtin, "README.md"), "w") as f:
            f.write("hi")
        self.assertEqual(self.discovered(), {})

    def test_default_enabled_state(self):
        self.write("on", manifest={"default_enabled": True})
        self.write("off")
        self.assertTrue(ps.is_enabled("on"))
        self.assertFalse(ps.is_enabled("off"))


# ---------------------------------------------------------------------------
# 3) 设置
# ---------------------------------------------------------------------------
class SettingsTest(Base):

    def setUp(self):
        super(SettingsTest, self).setUp()
        self.write("demo", manifest={"settings": [
            {"key": "flag", "type": "bool", "default": True},
            {"key": "num", "type": "int", "default": 3, "min": 1, "max": 5},
            {"key": "mode", "type": "select", "options": ["a", "b"], "default": "a"},
            {"key": "tags", "type": "multiselect", "options": ["x", "y"],
             "default": ["x"]},
            {"key": "color", "type": "color", "default": "#112233"},
            {"key": "name", "type": "str", "default": "", "maxlen": 5},
        ]})

    def test_defaults(self):
        values = ps.read_settings("demo")
        self.assertEqual(values["flag"], True)
        self.assertEqual(values["num"], 3)
        self.assertEqual(values["tags"], ["x"])
        self.assertEqual(values["color"], "#112233")

    def test_write_and_reload(self):
        saved = ps.write_settings("demo", {"num": 5, "mode": "b"})
        self.assertEqual(saved["num"], 5)
        self.assertEqual(ps.read_settings("demo")["mode"], "b")
        path = os.path.join(ps.data_dir_for("demo"), "settings.json")
        self.assertTrue(os.path.isfile(path))

    def test_invalid_value_rejected(self):
        with self.assertRaises(ps.PluginError) as ctx:
            ps.write_settings("demo", {"num": 99})
        self.assertIn("不能大于", str(ctx.exception))

    def test_unknown_keys_ignored(self):
        saved = ps.write_settings("demo", {"nope": 1})
        self.assertNotIn("nope", saved)

    def test_string_truncated(self):
        saved = ps.write_settings("demo", {"name": "一二三四五六七八"})
        self.assertEqual(len(saved["name"]), 5)

    def test_bad_color(self):
        with self.assertRaises(ps.PluginError):
            ps.write_settings("demo", {"color": "red"})

    def test_bad_select(self):
        with self.assertRaises(ps.PluginError):
            ps.write_settings("demo", {"mode": "zzz"})

    def test_corrupt_file_falls_back(self):
        path = os.path.join(ps.data_dir_for("demo"), "settings.json")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write("{not json")
        self.assertEqual(ps.read_settings("demo")["num"], 3)

    def test_store_roundtrip(self):
        ps._write_store("demo", {"k": 1})
        self.assertEqual(ps.read_store("demo"), {"k": 1})


# ---------------------------------------------------------------------------
# 4) 生命周期 / 钩子
# ---------------------------------------------------------------------------
HOST_MAIN = """
import json
from flask import Blueprint, jsonify
CALLS = []

def register(ctx):
    ctx.nav("面板", "/x/%(pid)s/", icon="🧩")
    ctx.hook("call.after", on_call)

    @ctx.route("/")
    def page():
        return "page of %(pid)s"

def on_call(record):
    CALLS.append(record)
"""


class LifecycleTest(Base):

    def test_bootstrap_imports_even_disabled(self):
        self.write("alpha", main_src=HOST_MAIN % {"pid": "alpha"},
                   manifest={"default_enabled": False,
                             "permissions": ["ui:inject"]})
        box = self.box
        ps.bootstrap_ok = None
        app = box.build_app()
        info = ps.plugin_info("alpha")
        self.assertTrue(info["loaded"])
        self.assertFalse(info["enabled"])
        self.assertTrue([n for n in app.blueprints if n.startswith("ccp_alpha")])

    def test_enable_disable_live(self):
        self.write("alpha", main_src=HOST_MAIN % {"pid": "alpha"},
                   manifest={"permissions": ["ui:inject"]})
        self.box.build_app()
        self.assertFalse(ps.is_enabled("alpha"))
        ps.set_enabled("alpha", True)
        self.assertTrue(ps.is_enabled("alpha"))
        self.assertEqual(ps.nav_items(True)[0]["label"], "面板")
        ps.set_enabled("alpha", False)
        self.assertFalse(ps.is_enabled("alpha"))
        self.assertEqual(ps.nav_items(True), [])

    def test_disabled_plugin_routes_404(self):
        self.write("alpha", main_src=HOST_MAIN % {"pid": "alpha"},
                   manifest={"permissions": ["ui:inject"]})
        app = self.box.build_app()
        c = app.test_client()
        self.assertEqual(c.get("/x/alpha/").status_code, 404)
        ps.set_enabled("alpha", True)
        self.assertEqual(c.get("/x/alpha/").status_code, 200)
        ps.set_enabled("alpha", False)
        self.assertEqual(c.get("/x/alpha/").status_code, 404)

    def test_unknown_plugin_path_404(self):
        app = self.box.build_app()
        c = app.test_client()
        self.assertEqual(c.get("/x/nope/whatever").status_code, 404)

    def test_hook_order_by_priority(self):
        order = []
        src = ("def register(ctx):\n"
               "    ctx.hook('call.after', lambda r: _mark('%(n)s'))\n"
               "def _mark(name):\n"
               "    __import__('json').dumps(name)\n")
        # 用共享模块记录顺序：通过 ctx.store 不太方便，这里用文件
        marker = os.path.join(self.box.data, "order.txt")
        src = ("def register(ctx):\n"
               "    def on(rec):\n"
               "        open(%r, 'a', encoding='utf-8').write(%r)\n"
               "    ctx.hook('call.after', on)\n") 
        self.write("late", main_src=src % (marker, "late\n"),
                   manifest={"priority": 200})
        self.write("early", main_src=src % (marker, "early\n"),
                   manifest={"priority": 10})
        self.box.build_app()
        ps.set_enabled("early", True)
        ps.set_enabled("late", True)
        ps.dispatch("call.after", {"number": "1"})
        with open(marker, "r", encoding="utf-8") as f:
            self.assertEqual(f.read(), "early\nlate\n")

    def test_hook_error_isolated(self):
        boom = ("def register(ctx):\n"
                "    ctx.hook('call.after', lambda r: 1 / 0)\n")
        good = ("def register(ctx):\n"
                "    ctx.hook('call.after', lambda r: r.update(seen=True))\n")
        self.write("boom", main_src=boom, manifest={"priority": 1})
        self.write("good", main_src=good, manifest={"priority": 2})
        self.box.build_app()
        ps.set_enabled("boom", True)
        ps.set_enabled("good", True)
        result = ps.dispatch("call.after", {"number": "1"})
        self.assertTrue(result["payload"].get("seen"))
        self.assertEqual(len(result["errors"]), 1)
        self.assertEqual(ps.plugin_info("boom")["errors"], 1)
        self.assertTrue(ps.is_enabled("boom"))       # 一次错误还不至于禁用

    def test_auto_disable_after_many_errors(self):
        boom = ("def register(ctx):\n"
                "    ctx.hook('call.after', lambda r: 1 / 0)\n")
        self.write("boom", main_src=boom)
        self.box.build_app()
        ps.set_enabled("boom", True)
        for _ in range(ps.MAX_ERRORS + 1):
            ps.dispatch("call.after", {"number": "1"})
        self.assertFalse(ps.is_enabled("boom"))

    def test_call_before_veto(self):
        src = ("def register(ctx):\n"
               "    def guard(payload):\n"
               "        if payload.get('number') == '9':\n"
               "            return {'cancel': True, 'reason': '不叫 9 号'}\n"
               "        return {'note': '附加备注'}\n"
               "    ctx.hook('call.before', guard)\n")
        self.write("guard", main_src=src,
                   manifest={"priority": 5, "permissions": ["calls:veto"]})
        self.box.build_app()
        ps.set_enabled("guard", True)
        res = ps.dispatch("call.before", {"number": "9"})
        self.assertTrue(res["vetoed"])
        self.assertEqual(res["reason"], "不叫 9 号")
        res2 = ps.dispatch("call.before", {"number": "1"})
        self.assertFalse(res2["vetoed"])
        self.assertEqual(res2["payload"]["note"], "附加备注")

    def test_timer_job_runs(self):
        marker = os.path.join(self.box.data, "tick.txt")
        src = ("def register(ctx):\n"
               "    def tick():\n"
               "        open(%r, 'a', encoding='utf-8').write('t')\n"
               "    ctx.every(0.2, tick, name='tick')\n") % marker
        self.write("timer", main_src=src, manifest={"default_enabled": True})
        self.box.build_app()
        time.sleep(1.6)
        self.assertTrue(os.path.isfile(marker))
        ps.set_enabled("timer", False)
        size = os.path.getsize(marker)
        time.sleep(1.0)
        self.assertEqual(os.path.getsize(marker), size)   # 禁用后不再跑

    def test_app_ready_hook(self):
        marker = os.path.join(self.box.data, "ready.txt")
        src = ("def register(ctx):\n"
               "    ctx.hook('app.ready', lambda p: open(%r, 'w').write('ok'))\n") % marker
        self.write("ready", main_src=src, manifest={"default_enabled": True})
        self.box.build_app()
        self.assertTrue(os.path.isfile(marker))

    def test_permission_enforced(self):
        src = ("def register(ctx):\n"
               "    ctx._probe = []\n"
               "    try:\n"
               "        ctx.roster.all()\n"
               "        ctx._probe.append('allowed')\n"
               "    except Exception as exc:\n"
               "        ctx._probe.append(type(exc).__name__)\n"
               "    try:\n"
               "        ctx.say('hi')\n"
               "    except Exception as exc:\n"
               "        ctx._probe.append(type(exc).__name__)\n")
        self.write("noperm", main_src=src)
        self.box.build_app()
        rt = ps._runtimes["noperm"]
        self.assertEqual(rt.ctx._probe, ["PluginPermissionError",
                                         "PluginPermissionError"])

    def test_permission_granted(self):
        src = ("def register(ctx):\n"
               "    ctx.roster.all()\n"
               "    ctx.say('hello')\n"
               "    ctx.notify('t', 'm')\n")
        self.write("yes", main_src=src,
                   manifest={"permissions": ["roster:read", "tts:speak", "notify"]})
        self.box.build_app()
        self.assertEqual(self.box.spoken, ["hello"])
        self.assertTrue(self.box.notes)

    def test_call_before_needs_veto_permission(self):
        src = "def register(ctx):\n    ctx.hook('call.before', lambda p: None)\n"
        self.write("vetoless", main_src=src)
        self.box.build_app()
        info = ps.plugin_info("vetoless")
        self.assertFalse(info["loaded"])
        self.assertIn("calls:veto", info["last_error"] + ps.read_log("vetoless"))

    def test_config_permissions(self):
        src = ("def register(ctx):\n"
               "    try:\n"
               "        ctx.update_config({'x': 1})\n"
               "    except Exception as exc:\n"
               "        ctx.log(type(exc).__name__)\n")
        self.write("cfg", main_src=src)
        self.box.build_app()
        self.assertNotIn("x", self.box.config)

    def test_logs_written(self):
        self.write("loggy", main_src="def register(ctx):\n    ctx.warn('注意')\n")
        self.box.build_app()
        text = ps.read_log("loggy")
        self.assertIn("注意", text)
        self.assertTrue(ps.get_manifest("loggy"))


# ---------------------------------------------------------------------------
# 5) 界面：导航 / 卡片 / 注入
# ---------------------------------------------------------------------------
class UiTest(Base):

    def test_nav_filters_admin_only(self):
        self.write("a", main_src=("def register(ctx):\n"
                                  "    ctx.nav('用户', '/x/a/', order=5)\n"
                                  "    ctx.nav('管理', '/x/a/m', order=1, admin_only=True)\n"),
                   manifest={"permissions": ["ui:inject"]})
        self.box.build_app()
        ps.set_enabled("a", True)
        self.assertEqual([n["label"] for n in ps.nav_items(False)], ["用户"])
        self.assertEqual([n["label"] for n in ps.nav_items(True)], ["管理", "用户"])

    def test_widget_template_and_when(self):
        src = ("def register(ctx):\n"
               "    ctx.widget(template='w.html', title='卡片', order=1,\n"
               "               when=lambda: ctx.setting('show', True))\n")
        self.write("w", main_src=src,
                   manifest={"permissions": ["ui:inject"],
                             "settings": [{"key": "show", "type": "bool",
                                           "default": True}]},
                   extra={"templates/w.html": "<b>{{ plugin.name }}</b>"})
        self.box.build_app()
        ps.set_enabled("w", True)
        items = ps.widget_items("index", True)
        self.assertEqual(len(items), 1)
        self.assertIn("w", items[0]["html"])
        ps.write_settings("w", {"show": False})
        self.assertEqual(ps.widget_items("index", True), [])

    def test_widget_requires_permission(self):
        self.write("np", main_src="def register(ctx):\n    ctx.widget(html='x')\n")
        self.box.build_app()
        info = ps.plugin_info("np")
        self.assertFalse(info["loaded"])
        self.assertIn("ui:inject", info["last_error"] + ps.read_log("np"))

    def test_inject_idempotent(self):
        html = "<html><head><title>t</title></head><body>x</body></html>"
        once = ps.inject_assets(html, logged_in=True, is_admin=False)
        self.assertIn("/static/plugsys.js", once)
        self.assertIn("plugsys-boot", once)
        self.assertEqual(ps.inject_assets(once, logged_in=True), once)

    def test_inject_anonymous_has_no_nav(self):
        self.write("a", main_src=HOST_MAIN % {"pid": "a"},
                   manifest={"permissions": ["ui:inject"]})
        app = self.box.build_app()
        ps.set_enabled("a", True)
        c = app.test_client()
        app_module = None
        # 直接调注入函数即可，避免依赖真实页面
        html = ps.inject_assets("<html><head></head><body></body></html>",
                                logged_in=False, is_admin=False)
        self.assertIn('"logged_in": false', html)

    def test_asset_route_serves_plugin_files(self):
        self.write("a", main_src=HOST_MAIN % {"pid": "a"},
                   manifest={"permissions": ["ui:inject"]},
                   extra={"static/a.css": "body{color:red}"})
        app = self.box.build_app()
        ps.set_enabled("a", True)
        c = app.test_client()
        r = c.get("/x/a/_assets/static/a.css")
        self.assertEqual(r.status_code, 200)
        self.assertIn("color:red", r.get_data(as_text=True))
        self.assertEqual(c.get("/x/a/_assets/../../app.py").status_code, 404)

    def test_admin_access_plugin(self):
        self.write("adm", main_src=HOST_MAIN % {"pid": "adm"},
                   manifest={"access": "admin",
                             "permissions": ["ui:inject"]})
        app = self.box.build_app()
        ps.set_enabled("adm", True)
        c_admin = app.test_client()
        self.assertEqual(c_admin.get("/x/adm/").status_code, 200)

        # 换成普通老师再建一个 app（同一进程内 _app 会被替换，这里只验证 gate 逻辑）
        self.box.fake_login(admin=False)
        gate = ps.plugin_gate()
        from flask import Flask as _F
        app2 = _F(__name__)
        with app2.test_request_context("/x/adm/"):
            self.assertEqual(ps.plugin_gate()[1], 403)


# ---------------------------------------------------------------------------
# 6) 安装 / 卸载
# ---------------------------------------------------------------------------
def pkg(pid="demo", extra=None, manifest=None, main=MAIN_MIN, top=None):
    man = {"id": pid, "name": "测试插件", "version": "1.0.0",
           "type": "feature", "api": 1}
    man.update(manifest or {})
    files = {}
    prefix = (top + "/") if top else ""
    files[prefix + "plugin.json"] = json.dumps(man, ensure_ascii=False)
    if main is not None:
        files[prefix + "main.py"] = main
    for name, text in (extra or {}).items():
        files[prefix + name] = text
    return make_zip(files)


class InstallTest(Base):

    def test_install_root_manifest(self):
        result = ps.install_package(pkg())
        self.assertEqual(result["id"], "demo")
        self.assertFalse(result["replaced"])
        self.assertIn("demo", self.discovered())
        self.assertTrue(os.path.isdir(os.path.join(self.box.data, "plugins", "demo")))

    def test_install_top_folder(self):
        result = ps.install_package(pkg(top="demo-1.0.0"))
        self.assertEqual(result["id"], "demo")

    def test_reject_traversal(self):
        raw = make_zip({"plugin.json": json.dumps({"id": "x", "version": "1.0.0"}),
                        "../evil.py": "print(1)"})
        with self.assertRaises(ps.PluginError):
            ps.install_package(raw)

    def test_reject_absolute_path(self):
        raw = make_zip({"plugin.json": json.dumps({"id": "x"}),
                        "/etc/passwd": "x"})
        with self.assertRaises(ps.PluginError):
            ps.install_package(raw)

    def test_reject_symlink(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("plugin.json", json.dumps({"id": "x", "version": "1.0.0"}))
            zf.writestr("main.py", "def register(ctx): pass\n")
            info = zipfile.ZipInfo("link.py")
            info.external_attr = (0o120777 << 16)
            zf.writestr(info, "target")
        with self.assertRaises(ps.PluginError):
            ps.install_package(buf.getvalue())

    def test_reject_executable(self):
        raw = make_zip({"plugin.json": json.dumps({"id": "x", "version": "1.0.0"}),
                        "main.py": "def register(ctx): pass\n",
                        "payload.exe": "MZ"})
        with self.assertRaises(ps.PluginError):
            ps.install_package(raw)

    def test_reject_pyc(self):
        raw = make_zip({"plugin.json": json.dumps({"id": "x", "version": "1.0.0"}),
                        "main.py": "def register(ctx): pass\n",
                        "__pycache__/main.cpython-310.pycache": "x"})
        with self.assertRaises(ps.PluginError):
            ps.install_package(raw)

    def test_reject_missing_manifest(self):
        with self.assertRaises(ps.PluginError):
            ps.install_package(make_zip({"main.py": MAIN_MIN}))

    def test_reject_theme_package(self):
        raw = make_zip({"plugin.json": json.dumps({"id": "t", "version": "1.0.0",
                                                   "type": "theme",
                                                   "css": "theme.css"}),
                        "theme.css": "body{}"})
        with self.assertRaises(ps.PluginError) as ctx:
            ps.install_package(raw)
        self.assertIn("主题", str(ctx.exception))

    def test_existing_needs_overwrite(self):
        ps.install_package(pkg())
        with self.assertRaises(ps.PluginError):
            ps.install_package(pkg())
        result = ps.install_package(pkg(main=MAIN_MIN.replace("hi", "v2")),
                                    overwrite=True)
        self.assertTrue(result["replaced"])

    def test_install_requires_dependency(self):
        raw = pkg(manifest={"requires": {"plugins": ["other>=1.0.0"]}})
        with self.assertRaises(ps.PluginError) as ctx:
            ps.install_package(raw)
        self.assertIn("依赖", str(ctx.exception))

    def test_uninstall_user_plugin(self):
        ps.install_package(pkg())
        self.assertTrue(ps.uninstall("demo"))
        self.assertEqual(self.discovered(), {})

    def test_uninstall_builtin_refused(self):
        self.write("builtin-one")
        with self.assertRaises(ps.PluginError):
            ps.uninstall("builtin-one")

    def test_uninstall_keeps_data_by_default(self):
        ps.install_package(pkg())
        ps.write_settings("demo", {})
        data_dir = ps.data_dir_for("demo")
        self.assertTrue(os.path.isdir(data_dir))
        ps.uninstall("demo")
        self.assertTrue(os.path.isdir(data_dir))

    def test_uninstall_purge_data(self):
        ps.install_package(pkg())
        ps._write_store("demo", {"a": 1})
        data_dir = ps.data_dir_for("demo")
        ps.uninstall("demo", purge_data=True)
        self.assertFalse(os.path.isdir(data_dir))

    def test_install_disabled_by_default(self):
        result = ps.install_package(pkg())
        self.assertFalse(result["enabled"])
        self.assertFalse(ps.is_enabled("demo"))

    def test_install_enabled_when_default_enabled(self):
        result = ps.install_package(pkg(manifest={"default_enabled": True}))
        self.assertTrue(result["enabled"])


# ---------------------------------------------------------------------------
# 7) 市场
# ---------------------------------------------------------------------------
class RegistryTest(Base):
    """远程注册表地址（/api/plugins/registry）——只存配置，不联网。"""

    def test_default_empty(self):
        app = self.box.build_app()
        data = app.test_client().get("/api/plugins/registry").get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["url"], "")

    def test_save_and_read(self):
        app = self.box.build_app()
        c = app.test_client()
        r = c.post("/api/plugins/registry",
                   json={"url": "https://example.com/plugins.json"})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.box.config.get("plugin_registry_url"),
                         "https://example.com/plugins.json")
        self.assertEqual(c.get("/api/plugins/registry").get_json()["url"],
                         "https://example.com/plugins.json")

    def test_reject_bad_url(self):
        app = self.box.build_app()
        c = app.test_client()
        for bad in ("ftp://x/y.json", "example.com/list.json", "javascript:alert(1)"):
            r = c.post("/api/plugins/registry", json={"url": bad})
            self.assertEqual(r.status_code, 400, bad)
        self.assertEqual(self.box.config.get("plugin_registry_url", ""), "")

    def test_clear(self):
        app = self.box.build_app()
        c = app.test_client()
        c.post("/api/plugins/registry", json={"url": "https://a.example/x.json"})
        c.post("/api/plugins/registry", json={"url": ""})
        self.assertEqual(self.box.config.get("plugin_registry_url", "x"), "")

    def test_requires_admin(self):
        app = self.box.build_app(admin=False)
        r = app.test_client().post("/api/plugins/registry",
                                   json={"url": "https://a.example/x.json"})
        self.assertEqual(r.status_code, 403)


class CatalogTest(Base):

    def setUp(self):
        super(CatalogTest, self).setUp()
        self.catalog_dir = os.path.join(self.box.builtin, "catalog")
        os.makedirs(self.catalog_dir, exist_ok=True)
        src = write_plugin(self.catalog_dir, "shopitem",
                           manifest={"name": "货架插件", "default_enabled": True})
        self.zip_name = "shopitem-1.0.0.zip"
        zip_path = os.path.join(self.catalog_dir, self.zip_name)
        with zipfile.ZipFile(zip_path, "w") as zf:
            for name in ("plugin.json", "main.py"):
                zf.write(os.path.join(src, name), "shopitem/" + name)
        import hashlib
        with open(zip_path, "rb") as f:
            self.digest = hashlib.sha256(f.read()).hexdigest()
        self.entry = {
            "id": "shopitem", "name": "货架插件", "version": "1.0.0",
            "description": "来自市场的插件", "author": "test", "icon": "🛒",
            "tags": ["测试"], "permissions": ["ui:inject"],
            "file": "plugins/catalog/" + self.zip_name,
            "sha256": self.digest,
            "size": os.path.getsize(zip_path),
        }
        with open(os.path.join(self.box.builtin, "catalog.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"schema": 1, "plugins": [self.entry]}, f, ensure_ascii=False)
        ps._catalog_cache.update(at=0.0, items=None)

    def test_catalog_lists(self):
        items = ps.catalog(refresh=True)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "shopitem")
        self.assertFalse(items[0]["installed"])

    def test_install_from_catalog(self):
        result = ps.install_from_catalog("shopitem")
        self.assertEqual(result["id"], "shopitem")
        self.assertIn("shopitem", self.discovered())
        self.assertTrue(ps.catalog(refresh=True)[0]["installed"])

    def test_sha_mismatch(self):
        self.entry["sha256"] = "0" * 64
        with open(os.path.join(self.box.builtin, "catalog.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"schema": 1, "plugins": [self.entry]}, f, ensure_ascii=False)
        ps._catalog_cache.update(at=0.0, items=None)
        with self.assertRaises(ps.PluginError) as ctx:
            ps.install_from_catalog("shopitem")
        self.assertIn("校验", str(ctx.exception))

    def test_catalog_unknown_id(self):
        with self.assertRaises(ps.PluginError):
            ps.install_from_catalog("nope")

    def test_catalog_rejects_outside_path(self):
        self.entry["file"] = "../../etc/passwd"
        with open(os.path.join(self.box.builtin, "catalog.json"), "w",
                  encoding="utf-8") as f:
            json.dump({"schema": 1, "plugins": [self.entry]}, f, ensure_ascii=False)
        ps._catalog_cache.update(at=0.0, items=None)
        with self.assertRaises(ps.PluginError):
            ps.install_from_catalog("shopitem")


if __name__ == "__main__":
    unittest.main(verbosity=2)