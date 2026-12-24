# -*- coding: utf-8 -*-
"""v3.0.05 Web 写请求跨站保护与敏感接口鉴权回归测试。"""
import json
import os
import shutil
import sys
import tempfile
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
sys.path.insert(0, os.path.join(HERE, "stubs"))
sys.path.insert(0, APP_DIR)

import accounts  # noqa: E402
import login     # noqa: E402
import security  # noqa: E402
import remote    # noqa: E402

accounts.set_db_path(os.path.join(accounts.DATA_DIR, "app.db"))

import app as app_module  # noqa: E402

ADMIN = {"id": 1, "username": "admin", "is_admin": True, "role": "admin",
         "status": accounts.STATUS_ACTIVE}
TEACHER = {"id": 2, "username": "teacher", "is_admin": False, "role": "teacher",
           "status": accounts.STATUS_ACTIVE}
NON_LOCAL = {"REMOTE_ADDR": "198.51.100.77"}


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = app_module.app
        cls.app.config["TESTING"] = True
        cls._old_wd = getattr(app_module, "wizard_done", None)
        app_module.wizard_done = lambda: True
        cls._old_https = security.https_available()
        security.set_https_available(False)

    @classmethod
    def tearDownClass(cls):
        if cls._old_wd is not None:
            app_module.wizard_done = cls._old_wd
        security.set_https_available(cls._old_https)

    def setUp(self):
        self.client = self.app.test_client()
        self.tmp = tempfile.mkdtemp(prefix="web-auth-v305-")
        app_module.wizard_done = lambda: True
        security.set_https_available(False)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def call(self, method, path, user=None, **kw):
        # 其他测试可能 reload 过 login；同时覆盖 app/auth 可能持有的模块对象。
        mods = {id(login): login, id(app_module.login): app_module.login}
        cur = sys.modules.get("login")
        if cur is not None:
            mods[id(cur)] = cur
        patchers = [mock.patch.object(m, "current_user", return_value=user)
                    for m in mods.values()]
        for p in patchers:
            p.start()
        try:
            return self.client.open(path, method=method, **kw)
        finally:
            for p in reversed(patchers):
                p.stop()

    def post(self, path, user=None, **kw):
        return self.call("POST", path, user=user, **kw)


class WriteOriginTest(Base):
    def setUp(self):
        super().setUp()
        self.calls = os.path.join(self.tmp, "calls.json")
        self.log = os.path.join(self.tmp, "calls.log")
        with open(self.calls, "w", encoding="utf-8") as f:
            json.dump([{"number": 7, "name": "保留"}], f, ensure_ascii=False)
        with open(self.log, "w", encoding="utf-8") as f:
            f.write("keep\n")
        self.p1 = mock.patch.object(app_module, "CALLS_PATH", self.calls)
        self.p2 = mock.patch.object(app_module, "LOG_PATH", self.log)
        self.p3 = mock.patch.object(app_module, "_desktop", None)
        self.p1.start(); self.p2.start(); self.p3.start()

    def tearDown(self):
        self.p3.stop(); self.p2.stop(); self.p1.stop()
        super().tearDown()

    def kept(self):
        with open(self.calls, encoding="utf-8") as f:
            return json.load(f) == [{"number": 7, "name": "保留"}]

    def test_same_origin_allowed(self):
        r = self.post("/api/calls/clear", ADMIN,
                      headers={"Origin": "http://localhost",
                               "Sec-Fetch-Site": "same-origin"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        with open(self.calls, encoding="utf-8") as f:
            self.assertEqual(json.load(f), [])

    def test_evil_origin(self):
        r = self.post("/api/calls/clear", ADMIN,
                      headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.kept())

    def test_evil_referer(self):
        r = self.post("/api/calls/clear", ADMIN,
                      headers={"Referer": "http://evil.example/form"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.kept())

    def test_fetch_cross(self):
        r = self.post("/api/calls/clear", ADMIN,
                      headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.kept())

    def test_fetch_same_site(self):
        r = self.post("/api/calls/clear", ADMIN,
                      headers={"Sec-Fetch-Site": "same-site"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.kept())

    def test_null_origin(self):
        r = self.post("/api/calls/clear", ADMIN, headers={"Origin": "null"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.kept())

    def test_port_mismatch(self):
        r = self.post("/api/calls/clear", ADMIN, base_url="http://localhost:8000",
                      headers={"Origin": "http://localhost:9000"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.kept())

    def test_scheme_mismatch(self):
        r = self.post("/api/calls/clear", ADMIN, headers={"Origin": "https://localhost"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.kept())

    def test_both_checked(self):
        r = self.post("/api/calls/clear", ADMIN,
                      headers={"Origin": "http://localhost",
                               "Referer": "http://evil.example/x"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(self.kept())

    def test_referer_default_port(self):
        r = self.post("/api/calls/clear", ADMIN,
                      headers={"Referer": "http://localhost:80/a/b?c=1#d"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def test_headerless(self):
        r = self.post("/api/calls/clear", ADMIN)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def test_safe_get(self):
        r = self.call("GET", "/api/health", headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 200)

    def test_restart_no_schedule(self):
        with mock.patch.object(app_module, "_restart_app") as m:
            r = self.post("/api/restart", ADMIN, headers={"Origin": "http://evil.example"})
        self.assertEqual(r.status_code, 403)
        m.assert_not_called()


class AuthTest(Base):
    def test_settings(self):
        self.assertEqual(self.call("GET", "/api/settings").status_code, 401)
        self.assertEqual(self.call("GET", "/api/settings", TEACHER).status_code, 403)
        with mock.patch.object(app_module, "get_config",
                               return_value=dict(app_module.DEFAULT_CONFIG)):
            r = self.call("GET", "/api/settings", ADMIN)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def test_sound_traversal(self):
        with mock.patch.object(app_module, "SOUNDS_DIR", self.tmp), \
                mock.patch.object(app_module, "save_config") as s:
            r = self.post("/api/settings", ADMIN,
                          json={"custom_sound_file": "../config.json"},
                          headers={"Origin": "http://localhost"})
        self.assertEqual(r.status_code, 400)
        s.assert_not_called()

    def test_sound_valid(self):
        with open(os.path.join(self.tmp, "ding.wav"), "wb") as f:
            f.write(b"RIFF")
        with mock.patch.object(app_module, "SOUNDS_DIR", self.tmp), \
                mock.patch.object(app_module, "get_config",
                                  return_value=dict(app_module.DEFAULT_CONFIG)), \
                mock.patch.object(app_module, "save_config") as s, \
                mock.patch.object(app_module.plugin_system, "dispatch") as d:
            r = self.post("/api/settings", ADMIN,
                          json={"custom_sound_file": "ding.wav"},
                          headers={"Origin": "http://localhost"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(s.call_args[0][0]["custom_sound_file"], "ding.wav")
        d.assert_called()

    def test_restart(self):
        self.assertEqual(self.post("/api/restart").status_code, 401)
        self.assertEqual(self.post("/api/restart", TEACHER).status_code, 403)

    def test_message(self):
        self.assertEqual(self.post("/api/message", json={"text": "x"}).status_code, 401)
        with mock.patch.object(app_module._play_queue, "put") as put, \
                mock.patch.object(app_module.plugin_system, "dispatch"):
            r = self.post("/api/message", TEACHER, json={"text": "x"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        put.assert_called_once()

    def test_calls_read(self):
        with mock.patch.object(app_module, "CALLS_PATH",
                               os.path.join(self.tmp, "calls.json")):
            self.assertEqual(self.call("GET", "/api/calls").status_code, 401)
            self.assertEqual(self.call("GET", "/api/calls", TEACHER).status_code, 200)

    def test_calls_clear(self):
        self.assertEqual(self.post("/api/calls/clear").status_code, 401)
        calls = os.path.join(self.tmp, "calls.json")
        log = os.path.join(self.tmp, "calls.log")
        with mock.patch.object(app_module, "CALLS_PATH", calls), \
                mock.patch.object(app_module, "LOG_PATH", log), \
                mock.patch.object(app_module, "_desktop", None):
            r = self.post("/api/calls/clear", TEACHER)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def test_roster(self):
        with mock.patch.object(app_module, "ROSTER_PATH",
                               os.path.join(self.tmp, "roster.json")):
            self.assertEqual(self.call("GET", "/api/roster").status_code, 401)
            self.assertEqual(self.call("GET", "/api/roster", TEACHER).status_code, 200)
            self.assertEqual(self.call("GET", "/api/roster", ADMIN).status_code, 200)
            with mock.patch.object(app_module.plugin_system, "dispatch"):
                r = self.post("/api/roster", TEACHER,
                              json={"number": "1", "name": "x"})
                self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
                r = self.post("/api/roster", ADMIN,
                              json={"number": "2", "name": "y"})
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))

    def test_tunnel(self):
        for p in ("/api/tunnel/auto_status", "/api/tunnel/job"):
            self.assertEqual(self.call("GET", p).status_code, 401, p)
            self.assertEqual(self.call("GET", p, TEACHER).status_code, 403, p)

    def test_profile_teacher(self):
        self.assertEqual(self.post("/api/profile/teacher",
                                   json={"teacher": "x"}).status_code, 401)
        cfg = dict(app_module.DEFAULT_CONFIG)
        cfg["port"] = 12345
        with mock.patch.object(app_module, "get_config", return_value=cfg), \
                mock.patch.object(app_module, "save_config") as save, \
                mock.patch.object(app_module.plugin_system, "dispatch") as dispatch:
            r = self.post("/api/profile/teacher", TEACHER,
                          json={"teacher": "  " + "a" * 50 + " "})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["teacher"], "a" * 40)
        saved = save.call_args[0][0]
        self.assertEqual(saved["teacher"], "a" * 40)
        self.assertEqual(saved["port"], 12345)
        dispatch.assert_called_once()

    def test_profile_teacher_rejects_other_fields(self):
        with mock.patch.object(app_module, "save_config") as save:
            for payload in ({"teacher": "x", "port": 1}, {"teacher": 123}, {}):
                r = self.post("/api/profile/teacher", TEACHER, json=payload)
                self.assertEqual(r.status_code, 400, payload)
        save.assert_not_called()

    def test_remote_stop(self):
        with mock.patch.object(remote, "_desktop", None), \
                mock.patch.object(remote, "_remote_active", True), \
                mock.patch.object(remote, "_last_activity", time.time()), \
                mock.patch.object(remote, "_close_osk"):
            r = self.post("/api/remote/stop", environ_base=NON_LOCAL)
            self.assertEqual(r.status_code, 401)
            self.assertTrue(remote._remote_active)
            r = self.post("/api/remote/stop", TEACHER, environ_base=NON_LOCAL)
            self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
            self.assertFalse(remote._remote_active)


if __name__ == "__main__":
    unittest.main()
