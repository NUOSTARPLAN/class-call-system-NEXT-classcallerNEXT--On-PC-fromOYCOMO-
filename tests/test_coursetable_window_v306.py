# -*- coding: utf-8 -*-
"""v3.0.06：课程表桌面悬浮窗的启动握手、本机边界与窗口工具回归测试。"""
import importlib.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from unittest import mock

from tests import test_coursetable_plugin as base

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP_DIR = os.path.join(ROOT, "2.0.0")
PLUGIN_DIR = os.path.join(APP_DIR, "plugins", "coursetable")


def load_window_module():
    path = os.path.join(PLUGIN_DIR, "window.py")
    name = "coursetable_window_v306_test"
    mod = sys.modules.get(name)
    if mod is not None:
        return mod
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


class FakeCtx(object):
    def __init__(self, data_dir, profile=""):
        self.data_dir = data_dir
        self._profile = profile

    def setting(self, key, default=None):
        return self._profile if key == "profile" else default


class WindowCommandTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ct-win-cmd-")
        self.addCleanup(shutil.rmtree, self.tmp, True)
        load_window_module()  # ensure core loaded
        # 独立加载插件 main.py（不启动插件系统）
        path = os.path.join(PLUGIN_DIR, "main.py")
        spec = importlib.util.spec_from_file_location("ccp_ct_main_v306", path)
        self.mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.mod)

    def test_command_carries_status_and_main_config(self):
        data = os.path.join(self.tmp, "data")
        plugin_data = os.path.join(data, "plugin_data", "coursetable")
        os.makedirs(plugin_data)
        cmd = self.mod.window_command(FakeCtx(plugin_data))
        self.assertEqual(os.path.abspath(cmd[1]), os.path.join(PLUGIN_DIR, "window.py"))
        for flag in ("--schedule", "--settings", "--prefs", "--status", "--config"):
            self.assertIn(flag, cmd)
        self.assertEqual(cmd[cmd.index("--status") + 1],
                         os.path.join(plugin_data, "window-status.json"))
        self.assertEqual(cmd[cmd.index("--config") + 1],
                         os.path.join(data, "config.json"))
        self.assertNotIn("--data-dir", cmd)
        self.assertEqual(cmd[cmd.index("--settings") + 1],
                         os.path.join(plugin_data, "settings.json"))
        self.assertEqual(cmd[cmd.index("--prefs") + 1],
                         os.path.join(plugin_data, "window.json"))

    def test_command_without_ctx_uses_plugin_data_dir(self):
        cmd = self.mod.window_command(None)
        status = cmd[cmd.index("--status") + 1]
        self.assertEqual(os.path.basename(status), "window-status.json")
        self.assertEqual(os.path.basename(os.path.dirname(status)), "coursetable")
        self.assertEqual(os.path.basename(os.path.dirname(os.path.dirname(status))), "plugin_data")


class LaunchHandshakeTest(base.Base):
    """用真实子进程（小脚本代替 window.py）验证启动握手。"""

    def setUp(self):
        super().setUp()
        self.load_plugin()
        self.mod = self.plugin_module()
        self.work = tempfile.mkdtemp(prefix="ct-launch-")
        self.addCleanup(shutil.rmtree, self.work, True)
        self.status = os.path.join(self.work, "window-status.json")
        self.addCleanup(self._stop_child)

    def _stop_child(self):
        proc = self.mod.WINDOW_PROC.get("proc")
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        self.mod.WINDOW_PROC["proc"] = None

    def _script(self, body):
        path = os.path.join(self.work, "helper.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(textwrap.dedent(body))
        return [sys.executable, path, "--status", self.status]

    def _run(self, body, timeout=3.0):
        self.mod.window_command = lambda ctx=None: self._script(body)
        return self.mod.launch_window(None, timeout=timeout)

    def test_ready_requires_child_confirmation(self):
        ok, msg = self._run("""
            import json, os, sys, time
            status = sys.argv[sys.argv.index("--status") + 1]
            with open(status + ".tmp", "w", encoding="utf-8") as f:
                json.dump({"state": "ready", "pid": os.getpid(), "hwnd": 123,
                           "message": "已打开悬浮窗"}, f, ensure_ascii=False)
            os.replace(status + ".tmp", status)
            time.sleep(30)
        """)
        self.assertTrue(ok, msg)
        self.assertEqual(msg, "已打开悬浮窗")
        self.assertIsNotNone(self.mod.WINDOW_PROC.get("proc"))
        # 已有存活实例：再点一次不再启动第二个子进程
        ok2, msg2 = self.mod.launch_window(None, timeout=1.0)
        self.assertFalse(ok2)
        self.assertIn("已经在运行", msg2)

    def test_error_status_is_returned_verbatim(self):
        ok, msg = self._run("""
            import json, os, sys
            status = sys.argv[sys.argv.index("--status") + 1]
            with open(status, "w", encoding="utf-8") as f:
                json.dump({"state": "error", "pid": os.getpid(),
                           "message": "缺少 tkinter 图形组件"}, f, ensure_ascii=False)
            sys.exit(1)
        """)
        self.assertFalse(ok)
        self.assertIn("缺少 tkinter 图形组件", msg)
        self.assertTrue(msg.startswith("打开悬浮窗失败"))

    def test_crash_without_status_reports_exit_code_and_log_tail(self):
        ok, msg = self._run("""
            import sys
            sys.stderr.write("boom: helper crashed before ready\\n")
            sys.exit(3)
        """)
        self.assertFalse(ok)
        self.assertIn("退出码 3", msg)
        self.assertIn("boom: helper crashed before ready", msg)
        self.assertTrue(os.path.isfile(os.path.join(self.work, "window.log")))

    def test_already_running_status(self):
        ok, msg = self._run("""
            import json, os, sys
            status = sys.argv[sys.argv.index("--status") + 1]
            with open(status, "w", encoding="utf-8") as f:
                json.dump({"state": "already_running", "pid": 424242, "hwnd": 0,
                           "message": "悬浮窗已经在运行了，已为你置于最前"}, f, ensure_ascii=False)
            sys.exit(0)
        """)
        self.assertFalse(ok)
        self.assertIn("已经在运行", msg)
        self.assertIn("置于最前", msg)

    def test_timeout_while_child_alive(self):
        ok, msg = self._run("""
            import time
            time.sleep(30)
        """, timeout=0.3)
        self.assertTrue(ok)
        self.assertIn("还没有收到就绪确认", msg)

    def test_ready_with_other_pid_is_ignored(self):
        ok, msg = self._run("""
            import json, os, sys, time
            status = sys.argv[sys.argv.index("--status") + 1]
            with open(status, "w", encoding="utf-8") as f:
                json.dump({"state": "ready", "pid": 1, "message": "旧窗口"}, f)
            time.sleep(30)
        """, timeout=0.3)
        self.assertTrue(ok)
        self.assertIn("还没有收到就绪确认", msg)


class LocalBoundaryTest(base.Base):
    def setUp(self):
        super().setUp()
        self.load_plugin()
        self.mod = self.plugin_module()
        self.calls = []
        self.mod.launch_window = lambda ctx=None: (self.calls.append(1) or (True, "已打开悬浮窗（测试）"))
        self.client = self.box.client()

    def _post(self, headers=None, environ=None):
        env = {"REMOTE_ADDR": "127.0.0.1", "SERVER_PORT": "8000"}
        env.update(environ or {})
        return self.client.post("/x/coursetable/window", headers=headers or {}, environ_overrides=env)

    def test_direct_loopback_allowed(self):
        resp = self._post(headers={"Host": "localhost:8000"})
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.get_json()["ok"])
        self.assertEqual(len(self.calls), 1)

    def test_proxy_header_rejected_even_from_loopback(self):
        for name in ("X-Forwarded-For", "X-Forwarded-Host", "X-Real-IP", "Forwarded", "Via"):
            resp = self._post(headers={"Host": "localhost:8000", name: "127.0.0.1"})
            self.assertEqual(resp.status_code, 403, name)
        self.assertEqual(self.calls, [])

    def test_foreign_host_rejected(self):
        resp = self._post(headers={"Host": "evil.example:8000"})
        self.assertEqual(resp.status_code, 403)
        self.assertEqual(self.calls, [])

    def test_public_tunnel_port_rejected(self):
        import security
        old = security._public_port
        security._public_port = 9444
        try:
            resp = self._post(headers={"Host": "localhost:9444"},
                              environ={"SERVER_PORT": "9444"})
            self.assertEqual(resp.status_code, 403)
        finally:
            security._public_port = old
        self.assertEqual(self.calls, [])

    def test_lan_ip_of_this_machine_allowed_other_lan_rejected(self):
        fake_login = type("FakeLogin", (), {
            "_local_host_header_allowed": staticmethod(lambda: True),
            "_machine_host_identities": staticmethod(lambda: (set(), {"192.168.50.7"})),
        })
        with mock.patch.object(self.mod, "_login_boundary_module", return_value=fake_login):
            ok = self.client.post("/x/coursetable/window",
                                  headers={"Host": "localhost:8000"},
                                  environ_overrides={"REMOTE_ADDR": "192.168.50.7",
                                                     "SERVER_PORT": "8000"})
            self.assertEqual(ok.status_code, 200)
            bad = self.client.post("/x/coursetable/window",
                                   headers={"Host": "localhost:8000"},
                                   environ_overrides={"REMOTE_ADDR": "192.168.50.8",
                                                      "SERVER_PORT": "8000"})
            self.assertEqual(bad.status_code, 403)


class WindowPureLogicTest(unittest.TestCase):
    def setUp(self):
        self.win = load_window_module()
        self.tmp = tempfile.mkdtemp(prefix="ct-win-pure-")
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_corner_defaults_use_primary_work_area(self):
        work = (0, 0, 1920, 1040)
        self.assertEqual(self.win.resolve_window_position({}, 430, 288, "右上角", work),
                         (1920 - 430 - 40, 60))
        self.assertEqual(self.win.resolve_window_position({}, 430, 288, "左上角", work),
                         (40, 60))
        self.assertEqual(self.win.resolve_window_position({}, 430, 288, "右下角", work),
                         (1920 - 430 - 40, 1040 - 288 - 80))
        self.assertEqual(self.win.resolve_window_position({}, 430, 288, "左下角", work),
                         (40, 1040 - 288 - 80))

    def test_secondary_monitor_negative_coordinates_preserved(self):
        work = (0, 0, 1920, 1040)
        virtual = (-1920, 0, 3840, 1080)
        self.assertEqual(
            self.win.resolve_window_position({"x": -1500, "y": 100}, 430, 288, "", work, virtual),
            (-1500, 100))

    def test_offscreen_saved_position_clamped_into_virtual_screen(self):
        work = (0, 0, 1920, 1040)
        virtual = (0, 0, 1920, 1080)
        self.assertEqual(
            self.win.resolve_window_position({"x": 5000, "y": 900}, 430, 288, "", work, virtual),
            (1920 - 430, 1080 - 288))
        self.assertEqual(
            self.win.resolve_window_position({"x": -1500, "y": -80}, 430, 288, "", work, virtual),
            (0, 0))

    def test_saved_position_clamped_after_height_growth(self):
        work = (0, 0, 1920, 1040)
        virtual = (0, 0, 1920, 1080)
        self.assertEqual(
            self.win.resolve_window_position({"x": 100, "y": 800}, 430, 456, "", work, virtual),
            (100, 1080 - 456))

    def test_status_file_atomic_roundtrip(self):
        path = os.path.join(self.tmp, "status.json")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": self.tmp}):
            self.assertTrue(self.win.write_status(path, "ready", "已打开悬浮窗", {"hwnd": 7}))
            data = self.win.read_status_file(path)
            # 固定会合文件也写了一份，供应用重启后找到仍在运行的旧窗口
            rv = self.win.read_status_file(self.win._rendezvous_path())
            self.assertEqual(data["state"], "ready")
            self.assertEqual(data["message"], "已打开悬浮窗")
            self.assertEqual(data["hwnd"], 7)
            self.assertEqual(data["pid"], os.getpid())
            self.assertEqual([n for n in os.listdir(self.tmp) if n.endswith(".tmp")], [])
            self.assertEqual(rv["hwnd"], 7)

    def test_friendly_error_for_missing_tk(self):
        msg = self.win._friendly_window_error(ModuleNotFoundError("No module named 'tkinter'"))
        self.assertIn("缺少 Tk 图形组件", msg)
        self.assertIn("v3.0.06", msg)
        self.assertIn("boom", self.win._friendly_window_error(RuntimeError("boom")))

    def test_launch_arguments_strip_check_and_demo(self):
        args = ["--schedule", "a.json", "--demo", "--check", "--status", "s.json"]
        self.assertEqual(self.win._launch_arguments(args),
                         ["--schedule", "a.json", "--status", "s.json"])

    def test_autostart_command_keeps_parameters(self):
        args = ["--schedule", r"C:\My Data\schedule.json", "--settings", r"C:\My Data\settings.json",
                "--status", r"C:\My Data\status.json"]
        with mock.patch.object(self.win.sys, "executable", r"C:\FakePython\python.exe"):
            cmd = self.win.autostart_command(args)
        self.assertIn(os.path.abspath(self.win.__file__), cmd)
        self.assertIn("--schedule", cmd)
        self.assertIn(r"C:\My Data\schedule.json", cmd)
        self.assertIn("--status", cmd)

    def test_cli_check_demo_runs_without_creating_window(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = self.win.main(["--check", "--demo"])
        self.assertEqual(rc, 0)
        self.assertIn("日期", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
