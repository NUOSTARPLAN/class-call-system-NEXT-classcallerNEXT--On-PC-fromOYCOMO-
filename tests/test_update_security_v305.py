# -*- coding: utf-8 -*-
"""v3.0.05 security regression tests: update TLS verification and admin ACLs."""
import io
import json
import os
import shutil
import ssl
import sys
import tempfile
import types
import unittest
import zipfile
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
sys.path.insert(0, APP_DIR)
import update  # noqa: E402
from flask import Flask  # noqa: E402


class _FakeResponse(object):
    def __init__(self, data=b"", status=200, headers=None):
        self._data = data
        self.status = status
        self.headers = headers or {}

    def read(self, size=-1):
        if size is None or size < 0:
            data, self._data = self._data, b""
            return data
        chunk, self._data = self._data[:size], self._data[size:]
        return chunk

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class TlsVerificationTest(unittest.TestCase):
    """默认 TLS 校验必须开启；证书错误只能重试/失败，不能降级为不校验。"""

    def _capture_default_context(self):
        real_create = ssl.create_default_context
        created = []

        def capture(*args, **kwargs):
            ctx = real_create(*args, **kwargs)
            created.append(ctx)
            return ctx

        return mock.patch("ssl.create_default_context", side_effect=capture), created

    def _assert_verified(self, ctx):
        self.assertIsNotNone(ctx)
        self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
        self.assertNotEqual(ctx.verify_mode, ssl.CERT_NONE)
        self.assertTrue(ctx.check_hostname)

    def test_default_context_verifies_cert_and_hostname(self):
        ctx = update._tls_context()
        self._assert_verified(ctx)
        self.assertTrue(ctx.get_ca_certs())

    def test_http_get_passes_verified_context_to_urlopen(self):
        patcher, created = self._capture_default_context()
        received = []

        def fake_urlopen(req, timeout=None, context=None):
            received.append((req, timeout, context))
            return _FakeResponse(b'{"version": "3.0.05"}')

        with patcher as create_mock, \
                mock.patch("urllib.request.urlopen", side_effect=fake_urlopen):
            got = update._http_get("https://api.github.com/repos/example/releases",
                                   timeout=7, retries=1)

        create_mock.assert_called_once()
        self.assertEqual(len(created), 1)
        self._assert_verified(created[0])
        self.assertEqual(got, '{"version": "3.0.05"}')
        self.assertEqual(len(received), 1)
        req, timeout, ctx = received[0]
        self.assertIs(ctx, created[0])
        self.assertEqual(timeout, 7)
        self.assertEqual(req.full_url,
                         "https://api.github.com/repos/example/releases")

    def test_download_passes_verified_context_to_urlopen(self):
        tmp = tempfile.mkdtemp(prefix="ota-tls-")
        self.addCleanup(shutil.rmtree, tmp, True)
        dest = os.path.join(tmp, "update.zip")
        patcher, created = self._capture_default_context()
        received = []

        def fake_urlopen(req, timeout=None, context=None):
            received.append((req, timeout, context))
            return _FakeResponse(b"payload", status=200,
                                 headers={"Content-Length": "7"})

        with patcher as create_mock, \
                mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                mock.patch.object(update, "_set"):
            got = update._download("https://github.com/example/update.zip",
                                   dest, 0, 50, retries=1)

        create_mock.assert_called_once()
        self._assert_verified(created[0])
        self.assertEqual(got, 7)
        self.assertEqual(received[0][2], created[0])
        with open(dest, "rb") as f:
            self.assertEqual(f.read(), b"payload")

    def test_cert_error_retries_with_verified_context_then_raises(self):
        patcher, created = self._capture_default_context()
        received = []

        def fake_urlopen(req, timeout=None, context=None):
            received.append(context)
            raise ssl.SSLCertVerificationError("certificate verify failed")

        with patcher, \
                mock.patch("urllib.request.urlopen", side_effect=fake_urlopen), \
                mock.patch.object(update.time, "sleep") as sleep_mock:
            with self.assertRaises(ssl.SSLCertVerificationError):
                update._http_get("https://api.github.com/repos/example", retries=2)

        self.assertEqual(len(created), 1)
        self._assert_verified(created[0])
        self.assertEqual(received, [created[0], created[0]])
        sleep_mock.assert_called_once_with(0.4)


class UpdateAdminPermissionTest(unittest.TestCase):
    """所有修改/安装/回退类更新接口要求管理员；只读查询保持登录可用。"""

    HIGH_RISK = (
        ("POST", "/api/update/config"),
        ("POST", "/api/update/start"),
        ("POST", "/api/update/upload"),
        ("POST", "/api/update/install"),
        ("POST", "/api/update/rollback"),
    )

    READ_ONLY = (
        ("GET", "/api/update/config"),
        ("GET", "/api/update/check"),
        ("GET", "/api/update/progress"),
        ("GET", "/api/update/rollback/status"),
    )

    @classmethod
    def setUpClass(cls):
        cls.app = Flask(__name__)
        cls.app.config["TESTING"] = True
        cls.app.register_blueprint(update.update_bp)

    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="ota-sec-")
        self.data = os.path.join(self.root, "data")
        os.makedirs(self.data)
        for version in ("3.0.0", "2.1.0", "2.0.0"):
            folder = os.path.join(self.root, version)
            os.makedirs(folder)
            with open(os.path.join(folder, "app.py"), "w", encoding="utf-8") as f:
                f.write("# fake app\n")
        with open(os.path.join(self.root, "version.json"), "w", encoding="utf-8") as f:
            json.dump({"version": "2.1.0"}, f)

        self._old_paths = (update.ROOT_DIR, update.DATA_DIR, update.BASE_DIR)
        update.ROOT_DIR = self.root
        update.DATA_DIR = self.data
        update.BASE_DIR = os.path.join(self.root, "2.1.0")
        self._old_cfg_getter = update._config_getter
        self.cfg = {"update_channel": "stable", "update_policy": "none"}
        update._config_getter = lambda: dict(self.cfg)

        self._old_modules = {}
        self.saved_configs = []
        self.audits = []
        auth = types.ModuleType("auth")
        auth.check_access = lambda: None
        login = types.ModuleType("login")
        login.current_user = lambda: {"id": "1", "username": "admin",
                                      "is_admin": True}
        accounts = types.ModuleType("accounts")
        accounts.audit = lambda action, **kw: self.audits.append((action, kw))
        app_stub = types.ModuleType("app")

        def fake_get_config():
            return dict(self.cfg)

        def fake_save_config(cfg):
            self.cfg.clear()
            self.cfg.update(cfg)
            self.saved_configs.append(dict(cfg))

        app_stub.get_config = fake_get_config
        app_stub.save_config = fake_save_config
        for name, mod in (("auth", auth), ("login", login),
                          ("accounts", accounts), ("app", app_stub)):
            self._old_modules[name] = sys.modules.get(name)
            sys.modules[name] = mod
        self.login = login
        self.client = self.app.test_client()

    def tearDown(self):
        update.ROOT_DIR, update.DATA_DIR, update.BASE_DIR = self._old_paths
        update._config_getter = self._old_cfg_getter
        for name, old in self._old_modules.items():
            sys.modules.pop(name, None)
            if old is not None:
                sys.modules[name] = old
        shutil.rmtree(self.root, ignore_errors=True)

    def _as_teacher(self):
        self.login.current_user = lambda: {"id": "2", "username": "teacher",
                                           "is_admin": False}

    def _zip_bytes(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("3.0.0/app.py", "# fake app\n")
        return buf.getvalue()

    def _post(self, path, json_body=None):
        if path == "/api/update/upload":
            return self.client.post(
                path,
                data={"file": (io.BytesIO(self._zip_bytes()), "manual.zip")},
                content_type="multipart/form-data")
        return self.client.post(path, json=json_body or {})

    def _high_risk_body(self, path):
        if path == "/api/update/config":
            return {"update_channel": "beta", "update_policy": "check"}
        if path == "/api/update/rollback":
            return {"to": "2.0.0"}
        return {}

    def _read_version(self):
        with open(os.path.join(self.root, "version.json"), "r", encoding="utf-8") as f:
            return json.load(f).get("version")

    def test_teacher_is_denied_every_high_risk_route(self):
        self._as_teacher()
        with mock.patch.object(update, "_start_worker", return_value=True) as start_mock:
            for method, path in self.HIGH_RISK:
                with self.subTest(path=path):
                    r = self._post(path, self._high_risk_body(path))
                    self.assertEqual(r.status_code, 403, r.get_data(as_text=True))
                    data = r.get_json()
                    self.assertFalse(data["ok"])
                    self.assertIn("管理员", data["error"])
        start_mock.assert_not_called()
        self.assertEqual(self.saved_configs, [])
        self.assertEqual(self._read_version(), "2.1.0")
        cache = os.path.join(self.data, "update_cache")
        self.assertFalse(os.path.exists(cache) and os.listdir(cache))

    def test_teacher_can_use_read_only_routes(self):
        self._as_teacher()
        with mock.patch.object(update, "_find_latest", return_value=None), \
                mock.patch.object(update, "_set"), \
                mock.patch.object(update, "_get_prepared",
                                  return_value={"version": "", "path": "",
                                                "python_delta": "",
                                                "deps_missing": []}):
            for method, path in self.READ_ONLY:
                with self.subTest(path=path):
                    r = self.client.get(path)
                    self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
                    self.assertTrue(r.get_json()["ok"])

    def test_admin_can_update_config(self):
        r = self._post("/api/update/config",
                       {"update_channel": "beta", "update_policy": "check"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["update_channel"], "beta")
        self.assertEqual(data["update_policy"], "check")
        self.assertEqual(self.cfg["update_channel"], "beta")
        self.assertEqual(self.saved_configs[-1]["update_policy"], "check")

    def test_admin_can_start_update(self):
        with mock.patch.object(update, "_get_prepared", return_value={}), \
                mock.patch.object(update, "_start_worker", return_value=True) as start_mock:
            r = self._post("/api/update/start", {"channel": "beta"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()["ok"])
        start_mock.assert_called_once_with("ota-prepare", update._do_prepare,
                                           None, None, "beta")

    def test_admin_can_upload_update_package(self):
        with mock.patch.object(update, "_start_worker", return_value=True) as start_mock:
            r = self._post("/api/update/upload")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()["ok"])
        self.assertEqual(start_mock.call_count, 1)
        args = start_mock.call_args[0]
        self.assertEqual(args[0], "ota-upload")
        self.assertIs(args[1], update._do_update)
        self.assertTrue(os.path.isfile(args[3]))
        self.assertEqual(args[2]["version"], "3.0.0")

    def test_admin_can_install_prepared_update(self):
        prepared = {"version": "3.0.0", "path": os.path.join(self.root, "3.0.0"),
                    "python_delta": "", "deps_missing": []}
        with mock.patch.object(update, "_get_prepared", return_value=prepared), \
                mock.patch.object(update, "_get_state", return_value={"running": False}), \
                mock.patch.object(update, "_start_worker", return_value=True) as start_mock:
            r = self._post("/api/update/install")
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertTrue(r.get_json()["ok"])
        start_mock.assert_called_once_with("ota-install", update._do_install)

    def test_admin_can_rollback(self):
        r = self._post("/api/update/rollback", {"to": "2.0.0"})
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertTrue(data["need_restart"])
        self.assertEqual(self._read_version(), "2.0.0")
        self.assertEqual(self.audits[-1][0], "update_rollback")


if __name__ == "__main__":
    unittest.main()
