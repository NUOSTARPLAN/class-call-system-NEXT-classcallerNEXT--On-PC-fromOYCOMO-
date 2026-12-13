# -*- coding: utf-8 -*-
"""课程表悬浮窗插件（2.0.0/plugins/coursetable/）的测试。

覆盖四块：

  1) 发现与清单：真插件目录能被 `plugin_system` 发现、清单字段/权限/依赖符合约定；
  2) 装载：`register(ctx)` 注册了顶栏按钮 / 主页卡片 / 样式脚本 / 蓝图，日志有记录；
  3) 纯逻辑：core.py 的周次解析、phase 状态机、文案、snapshot（不开窗口、不起子进程）；
  4) 路由：`/x/coursetable/` 200、`/state` 是合法 JSON、`/window` 走子进程（测试里打桩）。

隔离方式：
  * 插件系统的插件根指到真实的 `2.0.0/`（就是要测这个真插件），但 data 目录是临时目录；
  * core.py 的数据目录用 `configure(data_dir=...)` 指到临时目录，**绝不写真实 data/**；
  * 农历来源换成假对象，免得每个用例都去调 PowerShell；
  * `login` 模块用假模块顶着（插件门禁和页面注入都要 import 它）。

只测纯逻辑和 HTTP 路由，不 import app.py、不开 tkinter、不发真实网络请求。
"""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
PLUGIN_DIR = os.path.join(APP_DIR, "plugins", "coursetable")
sys.path.insert(0, APP_DIR)

import plugin_system as ps                     # noqa: E402
from flask import Flask                        # noqa: E402
import coursetable as ct                       # noqa: E402  兼容薄壳（顺带验证转发）

CORE = ct._core

#: 清单里的设置默认值应该和 core.DEFAULT_SETTINGS 完全一致
SETTING_KEYS = ["profile", "show_lunar", "show_solar_term", "show_calendar", "show_mode",
                "show_widget", "compact", "refresh_sec", "window_corner", "window_alpha",
                "window_topmost", "palette", "custom_bg", "custom_fg", "custom_muted",
                "custom_accent", "custom_line", "custom_row", "custom_glow"]


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
class FakeLunar(object):
    """假农历来源：固定返回同一天，测试里不碰 PowerShell。"""

    backend = "fake"

    def of(self, date):
        return CORE.LunarDate(2026, 10, 17, False, solar=date)


def schedule_for_today():
    """造一份"今天一定有一节课"的课程表（00:00-23:59，跨全天）。"""
    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    return {
        "term": {"name": "测试学期", "start": monday.isoformat(), "weeks": 20},
        "periods": [{"no": 1, "start": "00:00", "end": "23:59"}],
        "courses": [{"name": "测试课", "room": "101", "teacher": "测试老师",
                     "day": today.isoweekday(), "periods": [1]}],
        "exceptions": [],
    }


def demo_schedule():
    """固定学期起始日的示例课程表（周一 = 2026-09-07）。"""
    data = CORE.demo_schedule()
    data["term"]["start"] = "2026-09-07"
    return CORE.Schedule.from_dict(data)


class Sandbox(object):
    """一套隔离环境：临时 data 目录 + 真的插件目录 + 假登录用户。"""

    def __init__(self):
        self.tmp = tempfile.mkdtemp(prefix="ct-plugin-")
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.data)
        # core.py 的路径是模块级的：先存下来，清理时还原
        self._saved = {
            "data_dir": CORE.DATA_DIR,
            "schedule": CORE.SCHEDULE_PATH,
            "prefs": CORE.PREFS_PATH,
            "config": CORE.CONFIG_PATH,
            "lunar": CORE._LUNAR,
        }
        CORE.configure(data_dir=self.data)
        CORE._LUNAR = FakeLunar()
        with open(CORE.SCHEDULE_PATH, "w", encoding="utf-8") as f:
            json.dump(schedule_for_today(), f, ensure_ascii=False, indent=2)
        self.empty_data = os.path.join(self.tmp, "empty-data")
        os.makedirs(self.empty_data)

        ps.configure_paths(base_dir=APP_DIR, data_dir=self.data)
        ps.reset_caches()
        ps.stop_scheduler()
        self.config = {"theme": ""}
        ps.init(get_config=lambda: dict(self.config),
                save_config=self._save_config,
                get_roster=lambda: [],
                save_roster=lambda roster: None,
                get_calls=lambda: [],
                speak=lambda text, cfg: None,
                notify=lambda text, level="info": None,
                audit=lambda *a, **k: None)
        self._orig_login = sys.modules.get("login")
        fake = types.ModuleType("login")
        fake.current_user = lambda: {"id": "1", "username": "admin", "is_admin": True}
        sys.modules["login"] = fake
        self.app = Flask(__name__, template_folder=os.path.join(APP_DIR, "templates"))
        self.app.config["TESTING"] = True
        self.app.register_blueprint(ps.plugin_bp)
        ps.bootstrap(self.app, load_enabled=False)

    def _save_config(self, cfg):
        self.config = dict(cfg)

    def client(self):
        return self.app.test_client()

    def cleanup(self):
        try:
            ps.stop_scheduler()
        except Exception:
            pass
        ps.reset_caches()
        for name in list(sys.modules):
            if name.startswith("ccplugin_coursetable"):
                sys.modules.pop(name, None)
        sys.modules.pop("login", None)
        if self._orig_login is not None:
            sys.modules["login"] = self._orig_login
        CORE.configure(data_dir=self._saved["data_dir"],
                       schedule_path=self._saved["schedule"],
                       prefs_path=self._saved["prefs"],
                       config_path=self._saved["config"])
        CORE._LUNAR = self._saved["lunar"]
        shutil.rmtree(self.tmp, ignore_errors=True)


class Base(unittest.TestCase):

    def setUp(self):
        self.box = Sandbox()
        self.addCleanup(self.box.cleanup)

    def load_plugin(self):
        return ps.load("coursetable")

    def plugin_module(self):
        return ps._runtimes["coursetable"].module


# ---------------------------------------------------------------------------
# 1) 发现与清单
# ---------------------------------------------------------------------------
class DiscoveryTest(Base):

    def test_plugin_is_discovered(self):
        found = ps.discover(refresh=True)
        self.assertIn("coursetable", found)
        entry = found["coursetable"]
        self.assertFalse(entry["broken"], entry.get("error"))
        self.assertTrue(entry["builtin"])
        self.assertEqual(entry["dep_issues"], [])

    def test_manifest_fields(self):
        manifest = ps.get_manifest("coursetable")
        self.assertEqual(manifest["id"], "coursetable")
        self.assertEqual(manifest["name"], "课程表悬浮窗")
        self.assertEqual(manifest["type"], "feature")
        self.assertEqual(manifest["version"], "1.2.0")
        self.assertEqual(manifest["api"], 1)
        self.assertEqual(manifest["entry"], "main.py")
        self.assertEqual(manifest["license"], "MIT")
        # 只声明实际用到的 ui:inject（起子进程不是 ctx 能力，不占权限名）
        self.assertEqual(manifest["permissions"], ["ui:inject"])
        self.assertEqual(manifest["hooks"], [])
        self.assertTrue(manifest["default_enabled"])
        self.assertEqual(manifest["access"], "user")

    def test_nav_points_to_plugin_page(self):
        nav = ps.get_manifest("coursetable")["nav"]
        self.assertEqual(nav["label"], "课程表")
        self.assertEqual(nav["url"], "/x/coursetable/")
        self.assertEqual(nav["order"], 30)

    def test_requires_versions(self):
        requires = ps.get_manifest("coursetable")["requires"]
        self.assertEqual(requires["app"], ">=2.0.37")
        self.assertEqual(requires["python"], ">=3.10")
        self.assertTrue(ps._check_version(requires["app"], ps.app_version()))
        self.assertTrue(ps._check_version(requires["python"], "%d.%d" % sys.version_info[:2]))

    def test_settings_schema(self):
        specs = dict((s["key"], s) for s in ps.get_manifest("coursetable")["settings"])
        self.assertEqual([s["key"] for s in ps.get_manifest("coursetable")["settings"]],
                         SETTING_KEYS)
        self.assertEqual(specs["show_mode"]["type"], "select")
        self.assertEqual(specs["show_mode"]["options"], list(CORE.STATUS_MODES))
        self.assertEqual(specs["window_corner"]["type"], "select")
        self.assertEqual(specs["window_corner"]["options"], list(CORE.WINDOW_CORNERS))
        self.assertEqual((specs["refresh_sec"]["min"], specs["refresh_sec"]["max"]),
                         (1.0, 60.0))
        self.assertEqual((specs["window_alpha"]["min"], specs["window_alpha"]["max"]),
                         (40.0, 100.0))

    def test_schema_defaults_match_core(self):
        """清单里的默认值必须和 core.DEFAULT_SETTINGS 一致，否则两处会漂。"""
        specs = dict((s["key"], s) for s in ps.get_manifest("coursetable")["settings"])
        for key, value in CORE.DEFAULT_SETTINGS.items():
            self.assertEqual(specs[key]["default"], value, key)

    def test_plugin_files_exist(self):
        for name in ("plugin.json", "main.py", "core.py", "window.py",
                     "templates/page.html", "templates/widget.html",
                     "static/coursetable.css", "static/coursetable.js"):
            path = os.path.join(PLUGIN_DIR, name.replace("/", os.sep))
            self.assertTrue(os.path.isfile(path), name)


# ---------------------------------------------------------------------------
# 2) 装载
# ---------------------------------------------------------------------------
class LoadTest(Base):

    def test_register_registers_everything(self):
        rt = self.load_plugin()
        self.assertTrue(rt.loaded)
        self.assertTrue(rt.enabled)
        self.assertEqual(len(rt.nav), 1)
        self.assertEqual(len(rt.widgets), 1)
        self.assertEqual(len(rt.styles), 1)
        self.assertEqual(len(rt.scripts), 1)
        self.assertEqual(len(rt.blueprints), 1)
        self.assertEqual(rt.jobs, [])
        self.assertEqual(rt.hooks, {})
        self.assertIn("课程表悬浮窗已就绪", ps.read_log("coursetable"))

    def test_widget_is_conditional(self):
        rt = self.load_plugin()
        widget = rt.widgets[0]
        self.assertEqual(widget["template"], "widget.html")
        self.assertEqual(widget["page"], "index")
        self.assertIsNotNone(widget["when"])
        self.assertTrue(widget["when"]())

    def test_widget_renders_snapshot(self):
        self.load_plugin()
        items = ps.widget_items("index", True)
        ours = [it for it in items if it["id"] == "coursetable"]
        self.assertEqual(len(ours), 1)
        html = ours[0]["html"]
        self.assertIn("测试课", html)
        self.assertIn("ccp-ct", html)
        self.assertIn("/x/coursetable/", html)

    def test_widget_hidden_by_setting(self):
        self.load_plugin()
        ps.write_settings("coursetable", {"show_widget": False})
        items = [it for it in ps.widget_items("index", True) if it["id"] == "coursetable"]
        self.assertEqual(items, [])

    def test_disabled_plugin_returns_404(self):
        self.load_plugin()
        client = self.box.client()
        self.assertEqual(client.get("/x/coursetable/").status_code, 200)
        ps.disable("coursetable")
        self.assertEqual(client.get("/x/coursetable/").status_code, 404)


# ---------------------------------------------------------------------------
# 3) 设置
# ---------------------------------------------------------------------------
class SettingsTest(Base):

    def test_defaults(self):
        values = ps.read_settings("coursetable")
        self.assertEqual(values, CORE.DEFAULT_SETTINGS)

    def test_save_and_read(self):
        saved = ps.write_settings("coursetable", {"show_lunar": False,
                                                  "show_mode": "课间倒计时",
                                                  "refresh_sec": 5})
        self.assertFalse(saved["show_lunar"])
        self.assertEqual(saved["show_mode"], "课间倒计时")
        self.assertEqual(ps.read_settings("coursetable")["refresh_sec"], 5)
        # 没传的键保持原值
        self.assertTrue(ps.read_settings("coursetable")["show_solar_term"])

    def test_bad_value_rejected(self):
        with self.assertRaises(ps.PluginError):
            ps.write_settings("coursetable", {"refresh_sec": 999})

    def test_merge_settings_sanitises(self):
        merged = CORE.merge_settings({"refresh_sec": 0, "window_alpha": 5,
                                      "show_mode": "乱写", "window_corner": "火星"})
        self.assertEqual(merged["refresh_sec"], 1)
        self.assertEqual(merged["window_alpha"], 40)
        self.assertEqual(merged["show_mode"], "自动切换")
        self.assertEqual(merged["window_corner"], "右上角")
        self.assertEqual(merged["show_lunar"], True)


# ---------------------------------------------------------------------------
# 4) 纯逻辑（core.py）
# ---------------------------------------------------------------------------
class PureLogicTest(unittest.TestCase):
    """不碰插件系统、不碰 Flask，只测纯函数。"""

    def setUp(self):
        self.schedule = demo_schedule()
        self.monday = dt.date(2026, 9, 7)

    def at(self, hour, minute, date=None):
        day = date or self.monday
        return dt.datetime.combine(day, dt.time(hour, minute))

    def test_parse_weeks(self):
        self.assertEqual(CORE.parse_weeks("1-4", 20), {1, 2, 3, 4})
        self.assertEqual(CORE.parse_weeks("1-6双", 20), {2, 4, 6})
        self.assertEqual(CORE.parse_weeks("", 20), set(range(1, 21)))
        with self.assertRaises(CORE.ScheduleError):
            CORE.parse_weeks("第几周", 20)

    def test_phase_in_class_and_break(self):
        ph = self.schedule.phase(self.at(8, 30))
        self.assertEqual(ph["state"], "in_class")
        self.assertEqual(ph["target"].name, "高等数学")
        ph = self.schedule.phase(self.at(9, 45))
        self.assertEqual(ph["state"], "break")
        self.assertEqual(ph["target"].name, "大学英语")

    def test_status_texts_modes(self):
        ph = self.schedule.phase(self.at(8, 30))
        title, sub, remain, right = CORE.status_texts(ph)
        self.assertEqual(title, "高等数学")
        self.assertTrue(remain.startswith("还剩"))
        self.assertTrue(right.endswith("%"))

        # 「课间倒计时」：同一时刻改成倒计时格式
        _t, _s, remain2, _r = CORE.status_texts(ph, {"show_mode": "课间倒计时"})
        self.assertRegex(remain2, r"^\d+:\d{2}$|^\d+:\d{2}:\d{2}$")

        # 课间：「本节剩余」把"还有 15:00"换成"还剩 15 分钟"
        ph = self.schedule.phase(self.at(9, 45))
        _t, _s, remain3, _r = CORE.status_texts(ph, {"show_mode": "本节剩余"})
        self.assertEqual(remain3, "还剩 15 分钟")

    def test_next_hint_skips_current_target(self):
        ph = self.schedule.phase(self.at(9, 50))
        hint = CORE.next_hint(self.schedule, ph)
        self.assertIn("程序设计", hint)
        self.assertNotIn("大学英语", hint)

    def test_build_snapshot(self):
        snap = CORE.build_snapshot(self.schedule, self.at(8, 30),
                                   {"show_lunar": True},
                                   provider=FakeLunar())
        self.assertTrue(snap["ok"])
        self.assertEqual(snap["state"], "in_class")
        self.assertEqual(snap["state_label"], "正在上课")
        self.assertEqual(snap["headline"], "高等数学")
        self.assertEqual(snap["week_text"], "第 1 周")
        self.assertEqual(snap["course_count"], 3)
        self.assertIn("农历十月十七", snap["lunar_text"])
        self.assertIn("白露", snap["lunar_text"])        # 2026-09-07 正好是白露
        self.assertEqual([c["name"] for c in snap["courses"]],
                         ["高等数学", "大学英语", "程序设计"])
        self.assertTrue(snap["courses"][0]["is_now"])
        self.assertAlmostEqual(snap["progress"], 0.3, places=2)
        self.assertEqual(snap["progress_pct"], 30)

    def test_snapshot_respects_lunar_toggles(self):
        snap = CORE.build_snapshot(self.schedule, self.at(8, 30),
                                   {"show_lunar": False, "show_solar_term": False},
                                   provider=FakeLunar())
        self.assertEqual(snap["lunar_text"], "")
        snap = CORE.build_snapshot(self.schedule, self.at(8, 30),
                                   {"show_lunar": True, "show_solar_term": False},
                                   provider=FakeLunar())
        self.assertEqual(snap["lunar_text"], "农历十月十七")

    def test_public_snapshot_is_json_safe(self):
        snap = CORE.build_snapshot(self.schedule, self.at(8, 30),
                                   provider=FakeLunar())
        public = CORE.public_snapshot(snap)
        text = json.dumps(public, ensure_ascii=False)      # 不能有 datetime 对象
        self.assertIn("高等数学", text)
        self.assertNotIn("lunar", public)
        self.assertEqual(public["date_text"], "2026-09-07")
        self.assertEqual(public["time_text"], "08:30:00")

    def test_fallback_snapshot(self):
        snap = CORE.fallback_snapshot("找不到课程表文件")
        self.assertFalse(snap["ok"])
        self.assertEqual(snap["courses"], [])
        json.dumps(CORE.public_snapshot(snap), ensure_ascii=False)

    def test_window_command_points_at_plugin_scripts(self):
        """真正拉起窗口的命令行必须指向插件目录里的 window.py。"""
        import importlib.util
        path = os.path.join(PLUGIN_DIR, "main.py")
        spec = importlib.util.spec_from_file_location("ccp_ct_main_probe", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        cmd = module.window_command(None)
        self.assertTrue(os.path.isfile(cmd[1]))
        self.assertEqual(os.path.abspath(cmd[1]),
                         os.path.join(PLUGIN_DIR, "window.py"))
        self.assertIn("--settings", cmd)
        self.assertIn("--prefs", cmd)
        self.assertIn("--schedule", cmd)


# ---------------------------------------------------------------------------
# 5) 路由
# ---------------------------------------------------------------------------
class RouteTest(Base):

    def test_page_200(self):
        self.load_plugin()
        resp = self.box.client().get("/x/coursetable/")
        self.assertEqual(resp.status_code, 200)
        html = resp.get_data(as_text=True)
        self.assertIn("课程表", html)
        self.assertIn("测试课", html)
        self.assertIn("打开悬浮窗", html)

    def test_page_shows_error_without_schedule(self):
        """没有 schedule.json 时页面照样 200，只是给一句中文说明。"""
        self.load_plugin()
        CORE.configure(data_dir=self.box.empty_data)
        resp = self.box.client().get("/x/coursetable/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("课程表还没读出来", resp.get_data(as_text=True))

    def test_state_json(self):
        self.load_plugin()
        resp = self.box.client().get("/x/coursetable/state")
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data["ok"])
        snap = data["snapshot"]
        self.assertEqual(snap["headline"], "测试课")
        self.assertEqual(snap["course_count"], 1)
        self.assertEqual(snap["date_text"], dt.date.today().isoformat())
        self.assertIn("remain_text", snap)
        json.dumps(data, ensure_ascii=False)      # 能直接序列化

    def test_check_api(self):
        self.load_plugin()
        data = self.box.client().get("/x/coursetable/check").get_json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["source"].endswith("schedule.json"))

    def test_open_window_launches_subprocess(self):
        self.load_plugin()
        module = self.plugin_module()
        calls = []

        def fake_launch(ctx=None):
            calls.append(ctx)
            return True, "已打开悬浮窗（测试）"

        module.launch_window = fake_launch
        resp = self.box.client().post("/x/coursetable/window")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.get_json(), {"ok": True, "message": "已打开悬浮窗（测试）"})
        self.assertEqual(len(calls), 1)
        self.assertIn("已打开悬浮窗", ps.read_log("coursetable"))

    def test_open_window_failure_is_reported(self):
        self.load_plugin()
        self.plugin_module().launch_window = lambda ctx=None: (False, "打不开：没装 tkinter")
        resp = self.box.client().post("/x/coursetable/window")
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(resp.get_json()["ok"])
        self.assertIn("tkinter", resp.get_json()["message"])

    def test_open_window_rejected_from_other_host(self):
        self.load_plugin()
        self.plugin_module().launch_window = lambda ctx=None: (True, "不该被调用")
        resp = self.box.client().post("/x/coursetable/window",
                                      environ_overrides={"REMOTE_ADDR": "10.1.2.3"})
        self.assertEqual(resp.status_code, 403)
        self.assertFalse(resp.get_json()["ok"])

    def test_static_assets_are_served(self):
        self.load_plugin()
        client = self.box.client()
        for rel in ("static/coursetable.css", "static/coursetable.js"):
            resp = client.get("/x/coursetable/_assets/%s" % rel)
            self.assertEqual(resp.status_code, 200, rel)
            self.assertGreater(len(resp.get_data()), 100, rel)
            resp.close()


# ---------------------------------------------------------------------------
# 6) 兼容薄壳 2.0.0/coursetable.py
# ---------------------------------------------------------------------------
class ShellTest(unittest.TestCase):
    """老入口只做转发：老名字都在，`_LUNAR` 还能被测试替换。"""

    def test_old_names_are_forwarded(self):
        for name in ("LunarDate", "LunarProvider", "Course", "Schedule",
                     "ScheduleError", "parse_weeks", "format_remaining",
                     "format_countdown", "solar_term_table", "solar_term_on",
                     "festival_on", "demo_schedule", "ensure_data_files",
                     "load_prefs", "current_palette", "FloatingBoard",
                     "enable_dpi_awareness", "is_autostart", "set_autostart",
                     "print_check", "main"):
            self.assertTrue(hasattr(ct, name), name)
        self.assertIs(ct.Schedule, CORE.Schedule)
        self.assertIs(ct.FloatingBoard, ct._window.FloatingBoard)

    def test_shell_has_its_own_lunar_provider(self):
        self.assertIsNot(ct._LUNAR, CORE._LUNAR)
        old = ct._LUNAR
        ct._LUNAR = FakeLunar()
        try:
            name, kind = ct.festival_on(dt.date(2026, 11, 25),
                                        CORE.LunarDate(2026, 10, 17, False))
            # 农历十月十七不是节日；但"除夕"判断会去问 provider——替换必须生效
            self.assertEqual((name, kind), (None, None))
            self.assertIs(ct._LUNAR, ct.festival_on.__globals__["_LUNAR"])
        finally:
            ct._LUNAR = old

    def test_shell_footer_text_still_works(self):
        """老测试的调法：FloatingBoard._footer_text(假 self, ph)。"""
        schedule = demo_schedule()
        ph = schedule.phase(dt.datetime(2026, 9, 7, 9, 50))
        fake_self = types.SimpleNamespace(schedule=schedule)
        self.assertIn("程序设计", ct.FloatingBoard._footer_text(fake_self, ph))


if __name__ == "__main__":
    unittest.main()
