# -*- coding: utf-8 -*-
"""reload_plugin 双缓冲回归：候选失败不得拆掉仍在服务旧实例。"""
import json
import os
import sys
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

try:
    from tests.test_plugins import Base, write_plugin
except ImportError:
    from test_plugins import Base, write_plugin

import plugin_system as ps  # noqa: E402


MAIN_TEMPLATE = '''
from flask import Blueprint

VERSION = "__VERSION__"
hook_calls = 0
job_calls = 0

def on_call(payload):
    global hook_calls
    hook_calls += 1
    return {"hook_version": VERSION, "hook_calls": hook_calls}

def tick():
    global job_calls
    job_calls += 1

def register(ctx):
    bp = Blueprint("ccp_reload_probe", __name__)
    @bp.route("/")
    def index():
        return VERSION
    @bp.route("/stats")
    def stats():
        return "%s:%d:%d" % (VERSION, hook_calls, job_calls)
    ctx.blueprint(bp)
    ctx.hook("call.after", on_call)
    ctx.every(0.15, tick, name="tick-" + VERSION)
    ctx.nav("探针 " + VERSION, "/x/probe/", icon="P")
    ctx.widget(html="<b>" + VERSION + "</b>", title="probe")
    ctx.style("probe.css")
    ctx.script("probe.js")
'''

PARTIAL_REGISTER_BAD = '''
from flask import Blueprint

def bad_hook(payload):
    return {"hook_version": "bad"}

def bad_tick():
    raise AssertionError("候选定时任务不应被调度")

def register(ctx):
    bp = Blueprint("ccp_reload_probe", __name__)
    @bp.route("/")
    def page():
        return "bad"
    ctx.blueprint(bp)
    ctx.hook("call.after", bad_hook)
    ctx.every(0.15, bad_tick, name="bad-tick")
    ctx.nav("bad-nav", "/x/probe/", icon="B")
    ctx.widget(html="bad-widget", title="bad")
    ctx.style("probe.css")
    ctx.script("probe.js")
    raise RuntimeError("register boom")
'''


class ReloadHardeningBase(Base):
    PID = "probe"

    def setUp(self):
        super(ReloadHardeningBase, self).setUp()
        # Sandbox 每次都 stop_scheduler() 并新建运行时；等上一个循环真正退出，
        # 避免新插件的 _ensure_scheduler() 看见旧线程还活着而直接返回。
        old = ps._scheduler
        if old is not None and old.is_alive() and ps._stop_event.is_set():
            old.join(1.5)

    def _main(self, version):
        return MAIN_TEMPLATE.replace("__VERSION__", version)

    def _manifest(self, folder, version="1.0.0", **extra):
        man = {"id": self.PID, "name": "重载探针", "version": version,
               "type": "feature", "api": 1,
               "permissions": ["ui:inject"], "default_enabled": True}
        man.update(extra)
        with open(os.path.join(folder, "plugin.json"), "w", encoding="utf-8") as f:
            json.dump(man, f, ensure_ascii=False)
        return man

    def _write_main(self, folder, src):
        with open(os.path.join(folder, "main.py"), "w", encoding="utf-8") as f:
            f.write(src)

    def _write_version(self, folder, label, version="2.0.0"):
        self._write_main(folder, self._main(label))
        self._manifest(folder, version=version)

    def _new_plugin(self):
        folder = write_plugin(
            self.box.builtin, self.PID,
            manifest={"name": "重载探针", "version": "1.0.0",
                      "permissions": ["ui:inject"], "default_enabled": True},
            main_src=self._main("v1"),
            extra={"probe.css": "body{}", "probe.js": "window.probe = 1;"})
        app = self.box.build_app()
        ps.set_enabled(self.PID, True)
        return folder, app, app.test_client()

    def _stats(self, client):
        resp = client.get("/x/%s/stats" % self.PID)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        version, hooks, jobs = resp.get_data(as_text=True).split(":")
        return version, int(hooks), int(jobs)

    def _wait_until(self, predicate, timeout=3.5):
        end = time.time() + timeout
        while time.time() < end:
            if predicate():
                return True
            time.sleep(0.03)
        return False

    def _assert_old_runtime_serving(self, old_rt, old_module, old_ctx, client,
                                    old_hook, old_job, fields):
        # plugin_info 对外必须与旧实例真实状态一致，而不是“只剩壳仍是 True”。
        info = ps.plugin_info(self.PID)
        self.assertTrue(info["enabled"], info)
        self.assertTrue(info["loaded"], info)
        self.assertEqual(info["version"], "1.0.0", info)
        self.assertEqual(info["last_error"], old_rt.last_error)
        self.assertEqual(old_rt.last_reload_error, old_rt.last_error)
        self.assertIs(ps._runtimes[self.PID], old_rt)
        self.assertTrue(old_rt.loaded)
        self.assertTrue(old_rt.enabled)
        self.assertEqual(old_rt.manifest["version"], "1.0.0")
        self.assertIs(old_rt.module, old_module)
        self.assertIs(old_rt.ctx, old_ctx)
        for name, value in fields.items():
            self.assertIs(getattr(old_rt, name), value, name)
        self.assertEqual(old_rt.hooks["call.after"], [old_hook])
        self.assertEqual([job["fn"] for job in old_rt.jobs], [old_job])
        self.assertIs(sys.modules["ccplugin_probe"], old_module)

        # 旧路由仍由旧快照/旧模块的视图函数提供服务。
        self.assertIs(old_rt.router_snapshot, fields["router_snapshot"])
        self.assertEqual(client.get("/x/probe/").get_data(as_text=True), "v1")
        self.assertEqual(self._stats(client)[0], "v1")
        self.assertEqual(client.get("/x/probe/new").status_code, 404)

        # 旧 hook 仍只有一份，能执行并修改 payload；候选 hook 不残留。
        chain = ps._hook_chain("call.after")
        self.assertEqual([(item[1], item[3]) for item in chain],
                         [(self.PID, old_hook)])
        before = old_module.hook_calls
        result = ps.dispatch("call.after", {})
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["payload"].get("hook_version"), "v1")
        self.assertEqual(old_module.hook_calls, before + 1)
        self.assertEqual(self._stats(client)[1], before + 1)

        # 周期任务仍由调度线程执行（不是只留下一个静态 job 字典）。
        jobs_before = self._stats(client)[2]
        self.assertTrue(self._wait_until(
            lambda: self._stats(client)[2] > jobs_before),
            "失败重载后旧插件的周期任务停止了")

    def _runtime_fields(self, rt):
        return {name: getattr(rt, name) for name in
                ("hooks", "jobs", "nav", "widgets", "styles", "scripts",
                 "blueprints", "router_app", "router_snapshot")}

    def test_syntax_error_keeps_old_hooks_jobs_registrations_and_routes(self):
        folder, _app, client = self._new_plugin()
        old_rt = ps._runtimes[self.PID]
        old_module, old_ctx = old_rt.module, old_rt.ctx
        old_hook = old_rt.hooks["call.after"][0]
        old_job = old_rt.jobs[0]["fn"]
        fields = self._runtime_fields(old_rt)
        self.assertTrue(self._wait_until(lambda: self._stats(client)[2] >= 1))
        old_loaded_at, old_count, old_fp = (old_rt.loaded_at, old_rt.reload_count,
                                             old_rt.loaded_fp)

        self._write_main(folder, "def register(ctx):\n    return (\n")
        with self.assertRaises(ps.PluginError) as ctx:
            ps.reload_plugin(self.PID, "故意写成语法错误")
        self.assertIn("加载失败", str(ctx.exception))
        self.assertIn("加载失败", ps.plugin_info(self.PID)["last_error"])

        self._assert_old_runtime_serving(old_rt, old_module, old_ctx, client,
                                         old_hook, old_job, fields)
        # 失败只记元数据，不换 runtime、不动加载指纹/次数/时间。
        self.assertEqual(old_rt.loaded_at, old_loaded_at)
        self.assertEqual(old_rt.reload_count, old_count)
        self.assertEqual(old_rt.loaded_fp, old_fp)
        self.assertEqual(len(old_rt.nav), 1)
        self.assertEqual(len(old_rt.widgets), 1)
        self.assertEqual(len(old_rt.styles), 1)
        self.assertEqual(len(old_rt.scripts), 1)
        self.assertEqual(len(old_rt.blueprints), 1)

    def test_success_replaces_all_registrations_once_and_new_job_runs(self):
        folder, _app, client = self._new_plugin()
        old_rt = ps._runtimes[self.PID]
        old_module = old_rt.module
        old_hook = old_rt.hooks["call.after"][0]
        old_job = old_rt.jobs[0]["fn"]
        self.assertTrue(self._wait_until(lambda: self._stats(client)[2] >= 1))
        self.assertEqual(ps.dispatch("call.after", {})["payload"]["hook_version"], "v1")

        self._write_version(folder, "v2")
        info = ps.reload_plugin(self.PID, "升级到 v2")
        self.assertEqual(info["id"], self.PID)
        self.assertTrue(info["loaded"])
        self.assertTrue(info["enabled"])
        self.assertEqual(info["version"], "2.0.0")

        new_rt = ps._runtimes[self.PID]
        self.assertIsNot(new_rt, old_rt)
        self.assertIsNot(new_rt.module, old_module)
        self.assertIs(sys.modules["ccplugin_probe"], new_rt.module)
        self.assertTrue(new_rt.loaded)
        self.assertTrue(new_rt.enabled)
        self.assertEqual(new_rt.loaded_version, "2.0.0")
        self.assertEqual(new_rt.manifest["version"], "2.0.0")
        self.assertEqual(new_rt.reload_count, 1)
        self.assertEqual(new_rt.last_reload_error, "")
        self.assertEqual(new_rt.last_error, "")
        for field in ("hooks", "jobs", "nav", "widgets", "styles", "scripts",
                      "blueprints"):
            self.assertEqual(len(getattr(new_rt, field)), 1, field)
        self.assertEqual(client.get("/x/probe/").get_data(as_text=True), "v2")
        self.assertEqual(client.get("/x/probe/new").status_code, 404)

        # 旧实例已停：钩子/任务/声明都撤掉，不能新旧各跑一次。
        self.assertIsNotNone(old_rt)
        self.assertFalse(old_rt.loaded)
        self.assertFalse(old_rt.enabled)
        self.assertEqual(old_rt.hooks, {})
        self.assertEqual(old_rt.jobs, [])
        self.assertEqual(old_rt.nav, [])
        self.assertEqual(old_rt.widgets, [])
        self.assertEqual(old_rt.styles, [])
        self.assertEqual(old_rt.scripts, [])
        self.assertEqual(old_rt.blueprints, [])
        self.assertIsNone(old_rt.router_app)
        self.assertIsNone(old_rt.router_snapshot)
        self.assertIsNone(old_rt.module)
        self.assertIsNone(old_rt.ctx)

        new_hook = new_rt.hooks["call.after"][0]
        new_job = new_rt.jobs[0]["fn"]
        self.assertIsNot(new_hook, old_hook)
        self.assertIsNot(new_job, old_job)
        chain = ps._hook_chain("call.after")
        self.assertEqual([(item[1], item[3]) for item in chain],
                         [(self.PID, new_hook)])
        result = ps.dispatch("call.after", {})
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["payload"]["hook_version"], "v2")
        self.assertEqual(self._stats(client), ("v2", 1, self._stats(client)[2]))
        # 旧模块没有被再调用；新周期任务确实运行起来。
        self.assertEqual(old_module.hook_calls, 1)
        # 给提交瞬间已在执行的旧任务一个收尾窗口，此后旧任务计数必须不再增长。
        time.sleep(0.1)
        old_job_calls = old_module.job_calls
        jobs_before = self._stats(client)[2]
        self.assertTrue(self._wait_until(
            lambda: self._stats(client)[2] > jobs_before),
            "成功重载后新插件的周期任务没有运行")
        self.assertEqual(old_module.job_calls, old_job_calls)
        # 再调用一次 dispatch 仍只有一次新调用，确认没有缓存旧链。
        self.assertEqual(ps.dispatch("call.after", {})["payload"]["hook_version"], "v2")
        self.assertEqual(self._stats(client)[1], 2)
        self.assertIs(ps._runtimes[self.PID], new_rt)

    def test_repeated_failures_at_every_stage_then_success(self):
        folder, _app, client = self._new_plugin()
        old_rt = ps._runtimes[self.PID]
        old_module, old_ctx = old_rt.module, old_rt.ctx
        old_hook = old_rt.hooks["call.after"][0]
        old_job = old_rt.jobs[0]["fn"]
        fields = self._runtime_fields(old_rt)
        self.assertTrue(self._wait_until(lambda: self._stats(client)[2] >= 1))

        stages = [
            ("syntax", lambda: self._write_main(
                folder, "def register(ctx):\n    x = [\n"), "加载失败"),
            # 新版清单本身合法，只有代码加载失败：新清单也不能提前“发布”。
            ("missing_register", lambda: (
                self._manifest(folder, version="2.0.0"),
                self._write_main(folder, "VALUE = 1\n")),
             "register"),
            ("register_raises_after_partial", lambda: self._write_main(
                folder, PARTIAL_REGISTER_BAD), "register boom"),
            ("dependency_missing", lambda: self._manifest(
                folder, version="1.0.0", requires={"plugins": ["not-installed>=1.0.0"]}),
             "依赖"),
        ]
        for label, write_bad, expected in stages:
            write_bad()
            with self.subTest(stage=label):
                with self.assertRaises(ps.PluginError) as ctx:
                    ps.reload_plugin(self.PID, "坏版本 " + label)
                self.assertIn(expected, str(ctx.exception))
                info = ps.plugin_info(self.PID)
                self.assertTrue(info["loaded"], info)
                self.assertTrue(info["enabled"], info)
                self.assertEqual(info["version"], "1.0.0", info)
                self.assertIn(expected, info["last_error"])
                self.assertEqual(old_rt.last_error, old_rt.last_reload_error)
                self.assertIs(ps._runtimes[self.PID], old_rt)
                self._assert_old_runtime_serving(old_rt, old_module, old_ctx, client,
                                                 old_hook, old_job, fields)

        # 清单文件被写坏/暂时缺失也不得拆旧实例；修复后还能正常重载。
        with open(os.path.join(folder, "plugin.json"), "w", encoding="utf-8") as f:
            f.write("{broken json")
        with self.assertRaises(ps.PluginError):
            ps.reload_plugin(self.PID, "坏清单")
        self._assert_old_runtime_serving(old_rt, old_module, old_ctx, client,
                                         old_hook, old_job, fields)
        os.remove(os.path.join(folder, "plugin.json"))
        with self.assertRaises(ps.PluginError):
            ps.reload_plugin(self.PID, "清单暂时缺失")
        self._assert_old_runtime_serving(old_rt, old_module, old_ctx, client,
                                         old_hook, old_job, fields)
        self.assertEqual(ps.get_manifest(self.PID)["version"], "1.0.0")

        self._write_version(folder, "v2")
        info = ps.reload_plugin(self.PID, "连续失败后修复")
        self.assertTrue(info["loaded"])
        self.assertTrue(info["enabled"])
        self.assertEqual(info["version"], "2.0.0")
        self.assertEqual(info["last_error"], "")
        self.assertEqual(ps._runtimes[self.PID].last_reload_error, "")
        new_rt = ps._runtimes[self.PID]
        self.assertIsNot(new_rt, old_rt)
        self.assertIsNot(new_rt.module, old_module)
        self.assertTrue(new_rt.reload_count == 1)
        self.assertEqual([(item[1], item[3]) for item in ps._hook_chain("call.after")],
                         [(self.PID, new_rt.hooks["call.after"][0])])
        self.assertEqual(client.get("/x/probe/").get_data(as_text=True), "v2")
        self.assertEqual(ps.dispatch("call.after", {})["payload"]["hook_version"], "v2")
        self.assertEqual(self._stats(client)[:2], ("v2", 1))
        jobs_before = self._stats(client)[2]
        self.assertTrue(self._wait_until(
            lambda: self._stats(client)[2] > jobs_before))


if __name__ == "__main__":
    unittest.main(verbosity=2)
