# -*- coding: utf-8 -*-
"""v3.0.05 登录 / 激活 / 凭证存储安全回归测试。

覆盖：
  A. 本机免登录的 Host 边界：伪造 Host（DNS rebinding）与任何代理头都不得
     自动成为管理员；localhost / 127.0.0.1 / [::1] 及合法配置名正常。
  B. /api/auth/activate 与 /api/auth/activate_token 失败限速（429 + Retry-After）、
     成功后清零、锁定期不继续延长；旧无盐 sha256 激活口令透明升级为慢哈希；
     qr_code / qr_token 明文不再落盘，旧 auth.json 读取时迁移清洗。
  C. 账户口令慢哈希（scrypt/PBKDF2 + 随机盐）、旧 sha256 登录成功后迁移、
     创建 / 改密 / 登录全部走统一实现；Cookie HttpOnly / SameSite=Strict /
     HTTPS 下 Secure、HTTP 本机不加 Secure。

所有数据都放在临时目录，绝不读写真实 data/。
"""
import base64
import copy
import hashlib
import json
import os
import sys
import tempfile
import time
import unittest

from flask import Flask
from cryptography.hazmat.primitives.asymmetric import ec

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import accounts  # noqa: E402
import auth  # noqa: E402
import login  # noqa: E402
import security  # noqa: E402


def _b64u(n):
    return base64.urlsafe_b64encode(n.to_bytes(32, "big")).decode("ascii").rstrip("=")


def _make_jwk():
    priv = ec.generate_private_key(ec.SECP256R1())
    nums = priv.public_key().public_numbers()
    return {"kty": "EC", "crv": "P-256", "x": _b64u(nums.x), "y": _b64u(nums.y)}


def _is_slow_hash(value):
    return isinstance(value, str) and (
        value.startswith("scrypt$") or value.startswith("pbkdf2$"))


class _Sandbox(unittest.TestCase):
    """隔离数据库、auth.json、config.json 与各类内存限速器。"""

    @classmethod
    def setUpClass(cls):
        cls.jwk = _make_jwk()

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="ccs-auth-v305-")
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = os.path.join(self.tmp.name, "data")
        os.makedirs(self.data_dir)
        self.db_path = os.path.join(self.data_dir, "app.db")
        self.auth_path = os.path.join(self.data_dir, "auth.json")
        self.config_path = os.path.join(self.data_dir, "config.json")
        self._write_json(self.config_path, {
            "port": 8000,
            "secure_port": 9443,
            "public_port": 9444,
            "local_auto_login": True,
            "trusted_proxies": ["127.0.0.1", "::1"],
        })

        self._old = {
            "db_path": accounts._db_path,
            "auth_DATA_DIR": auth.DATA_DIR,
            "auth_AUTH_PATH": auth.AUTH_PATH,
            "auth_CONFIG_PATH": auth.CONFIG_PATH,
            "login_CONFIG_PATH": login._CONFIG_PATH,
            "login_CACHE": copy.deepcopy(login._CACHE),
            "login_HOST_CACHE": copy.deepcopy(login._HOST_CACHE),
            "security_https": security._https_available,
            "security_https_port": security._secure_port,
            "security_public": security._public_port,
            "security_proxies": list(security._trusted_proxies),
        }
        self.addCleanup(self._restore_globals)

        accounts.set_db_path(self.db_path)
        accounts.init_db()
        auth.DATA_DIR = self.data_dir
        auth.AUTH_PATH = self.auth_path
        auth.CONFIG_PATH = self.config_path
        login._CONFIG_PATH = self.config_path
        login._CACHE.update({"value": None, "mtime": 0.0})
        login._HOST_CACHE.update({"at": 0.0, "names": frozenset(), "ips": frozenset()})
        security.set_trusted_proxies(["127.0.0.1", "::1"])
        security.set_https_available(False, 0)
        security.set_public_port(9444)
        self._clear_limiters()

        self.app = Flask(__name__)
        self.app.config["TESTING"] = True
        self.app.register_blueprint(login.login_bp)
        self.app.register_blueprint(auth.auth_bp)
        self.client = self.app.test_client()

    def _restore_globals(self):
        old = self._old
        self._clear_limiters()
        accounts.set_db_path(old["db_path"])
        auth.DATA_DIR = old["auth_DATA_DIR"]
        auth.AUTH_PATH = old["auth_AUTH_PATH"]
        auth.CONFIG_PATH = old["auth_CONFIG_PATH"]
        login._CONFIG_PATH = old["login_CONFIG_PATH"]
        login._CACHE.clear()
        login._CACHE.update(old["login_CACHE"])
        login._HOST_CACHE.clear()
        login._HOST_CACHE.update(old["login_HOST_CACHE"])
        security.set_https_available(old["security_https"], old["security_https_port"])
        security.set_public_port(old["security_public"])
        raw = [item[1] for item in old["security_proxies"] if len(item) > 1]
        security.set_trusted_proxies(raw)

    @staticmethod
    def _clear_limiters():
        for limiter in (security.ACTIVATION_LIMITER, login.LOGIN_LIMITER,
                        login.RESET_LIMITER):
            with limiter._lock:
                limiter._items.clear()

    @staticmethod
    def _write_json(path, obj):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(obj, f, ensure_ascii=False, indent=2)

    def _read_text(self, path):
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def _read_json(self, path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)


class LocalAutoLoginHostTest(_Sandbox):
    def setUp(self):
        super(LocalAutoLoginHostTest, self).setUp()
        user, err = accounts.ensure_admin("admin", "AdminPass#2026", "管理员")
        self.assertIsNotNone(user, err)
        self.admin_id = user["id"]

    def _session(self, host, remote="127.0.0.1", headers=None,
                 base_url="http://127.0.0.1:8000"):
        h = {"Host": host}
        h.update(headers or {})
        return self.client.get(
            "/api/auth/session", base_url=base_url, headers=h,
            environ_base={"REMOTE_ADDR": remote})

    def assertAuto(self, resp):
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertTrue(data.get("logged_in"), data)
        self.assertTrue(data.get("local_admin"), data)
        self.assertEqual(data["user"]["username"], "admin")
        self.assertTrue(data.get("local"), data)

    def assertNoAuto(self, resp):
        self.assertEqual(resp.status_code, 200)
        data = resp.get_json()
        self.assertFalse(data.get("logged_in"), data)
        self.assertFalse(data.get("local_admin"), data)
        self.assertIsNone(data.get("user"), data)

    def test_loopback_hosts_auto_login(self):
        self.assertAuto(self._session("localhost:8000"))
        self.assertAuto(self._session("127.0.0.1:8000"))
        self.assertAuto(self._session("LOCALHOST:8000"))
        # 默认测试客户端：Host localhost、SERVER_PORT 80（默认端口可省略）
        self.assertAuto(self.client.get(
            "/api/auth/session", environ_base={"REMOTE_ADDR": "127.0.0.1"}))
        self.assertAuto(self._session(
            "[::1]:8000", remote="::1", base_url="http://[::1]:8000"))

    def test_rebound_host_cannot_auto_login(self):
        for host in (
            "evil.example",
            "evil.example:8000",
            "localhost.evil.example:8000",
            "127.0.0.1.evil.example:8000",
            "localhost@evil.example:8000",
            "127.0.0.1.nip.io:8000",
            "[::1].evil.example:8000",
            "localhost:8000, evil.example",
            " localhost:8000",
            "",
        ):
            with self.subTest(host=host):
                self.assertNoAuto(self._session(host))
        # Host 为回环名但 remote_addr 不是回环：仍不自动登录
        self.assertNoAuto(self._session("localhost:8000", remote="192.168.1.50"))

    def test_proxy_headers_always_reject_auto_login(self):
        cases = (
            {"X-Forwarded-For": "203.0.113.9"},
            {"X-Real-IP": "203.0.113.9"},
            {"Forwarded": "for=203.0.113.9;proto=http"},
            {"X-Forwarded-Host": "evil.example"},
            {"X-Forwarded-Proto": "https"},
            {"Via": "1.1 nginx"},
            {"X-Forwarded-Host": ""},
        )
        for extra in cases:
            with self.subTest(extra=extra):
                self.assertNoAuto(self._session("localhost:8000", headers=extra))

    def test_port_and_public_port_boundary(self):
        # base_url 的 SERVER_PORT=8000，Host 却写 9999：端口不匹配
        self.assertNoAuto(self._session("localhost:9999"))
        self.assertNoAuto(self._session("127.0.0.1:9999"))
        self.assertNoAuto(self._session("[::1]:9999", remote="::1",
                                        base_url="http://[::1]:8000"))
        # 非默认监听端口下，Host 省略端口不合法
        self.assertNoAuto(self._session("localhost"))
        self.assertNoAuto(self._session("127.0.0.1"))
        # 畸形端口
        self.assertNoAuto(self._session("localhost:abc"))
        self.assertNoAuto(self._session("localhost:8000:80"))
        self.assertNoAuto(self._session("localhost:"))
        self.assertNoAuto(self._session("localhost:080000"))
        # 公网专用端口（隧道口）永不本机免登
        self.assertNoAuto(self._session(
            "127.0.0.1:9444", base_url="http://127.0.0.1:9444"))
        # 隧道口上把 Host 伪装成普通本机口 / 普通口上写公网口，都不放行
        self.assertNoAuto(self._session(
            "localhost:8000", base_url="http://127.0.0.1:9444"))
        self.assertNoAuto(self._session(
            "localhost:9444", base_url="http://127.0.0.1:8000"))

    def test_security_rate_limit_exemption_uses_same_host_boundary(self):
        def trusted(host):
            with self.app.test_request_context(
                    "/api/roster", base_url="http://127.0.0.1:8000",
                    headers={"Host": host},
                    environ_base={"REMOTE_ADDR": "127.0.0.1"}):
                return security._peer_is_trusted_local()
        self.assertTrue(trusted("localhost:8000"))
        self.assertTrue(trusted("127.0.0.1:8000"))
        self.assertFalse(trusted("evil.example:8000"))
        with self.app.test_request_context(
                "/api/roster", base_url="http://127.0.0.1:8000",
                headers={"Host": "localhost:8000", "X-Forwarded-For": "203.0.113.9"},
                environ_base={"REMOTE_ADDR": "127.0.0.1"}):
            self.assertFalse(security._peer_is_trusted_local())

    def test_auth_management_is_local_requires_loopback_host(self):
        # 即使 remote_addr 是回环，绑定到攻击者域名的主机也不能管理密码
        resp = self.client.get(
            "/api/auth/passwords", base_url="http://127.0.0.1:8000",
            headers={"Host": "evil.example:8000"},
            environ_base={"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(resp.status_code, 403, resp.get_data(as_text=True))
        resp = self.client.post(
            "/api/auth/qr_create", base_url="http://127.0.0.1:8000",
            headers={"Host": "evil.example:8000"},
            json={"minutes": 30},
            environ_base={"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(resp.status_code, 403, resp.get_data(as_text=True))
        resp = self.client.get(
            "/api/auth/passwords", base_url="http://127.0.0.1:8000",
            headers={"Host": "localhost:8000", "X-Forwarded-Host": "evil.example"},
            environ_base={"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(resp.status_code, 403, resp.get_data(as_text=True))
        # 合法 localhost 仍可访问
        resp = self.client.get(
            "/api/auth/passwords", base_url="http://127.0.0.1:8000",
            headers={"Host": "localhost:8000"},
            environ_base={"REMOTE_ADDR": "127.0.0.1"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))


class ActivationSecurityTest(_Sandbox):
    BASE = "http://127.0.0.1:8000"
    LOCAL_IP = "127.0.0.1"

    def _local(self, path, payload):
        return self.client.post(
            path, base_url=self.BASE, headers={"Host": "127.0.0.1:8000"},
            json=payload, environ_base={"REMOTE_ADDR": self.LOCAL_IP})

    def _create_code(self, code, **extra):
        payload = {"password": code, "name": "测试口令", "note": "",
                   "activate_minutes": 30, "valid_days": 30}
        payload.update(extra)
        resp = self._local("/api/auth/create", payload)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))

    def _activate(self, code, ip="198.51.100.20", jwk=None):
        return self.client.post(
            "/api/auth/activate", base_url=self.BASE,
            headers={"Host": "127.0.0.1:8000"},
            json={"password": code, "public_key": jwk or self.jwk},
            environ_base={"REMOTE_ADDR": ip})

    def _activate_token(self, token, ip="198.51.100.40"):
        return self.client.post(
            "/api/auth/activate_token", base_url=self.BASE,
            headers={"Host": "127.0.0.1:8000"},
            json={"token": token, "public_key": self.jwk},
            environ_base={"REMOTE_ADDR": ip})

    def _create_qr(self):
        resp = self._local("/api/auth/qr_create", {
            "minutes": 30, "valid_days": 365, "name": "手机配对", "note": ""})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        return resp.get_json()

    def _ip_item(self, ip):
        return security.ACTIVATION_LIMITER._items.get("activate:ip:%s" % ip)

    def _expire_lockout(self, ip):
        limiter = security.ACTIVATION_LIMITER
        item = self._ip_item(ip)
        self.assertIsNotNone(item)
        with limiter._lock:
            item["first"] -= (limiter.window + 10)
            item["until"] = 0

    def test_activate_uses_salted_slow_hash_and_success_resets(self):
        code = "Code#2026-A"
        self._create_code(code)
        raw = self._read_text(self.auth_path)
        self.assertNotIn(code, raw)
        self.assertNotIn(hashlib.sha256(code.encode("utf-8")).hexdigest(), raw)
        rec = json.loads(raw)["passwords"][0]
        self.assertTrue(_is_slow_hash(rec["hash"]), rec["hash"])
        self.assertTrue(accounts.verify_password(rec["hash"], code))
        self.assertFalse(accounts.verify_password(rec["hash"], code + "x"))

        # 同样口令的两次记录盐不同、哈希不同
        self._create_code(code, name="第二份")
        records = self._read_json(self.auth_path)["passwords"]
        self.assertEqual(len(records), 2)
        self.assertNotEqual(records[0]["hash"], records[1]["hash"])
        self.assertNotIn(code, self._read_text(self.auth_path))

        # 7 次失败后正确码仍可成功（8 次上限），成功后限速键清零
        ip = "198.51.100.20"
        for _ in range(7):
            resp = self._activate("WrongCode#1", ip=ip)
            self.assertEqual(resp.status_code, 401, resp.get_data(as_text=True))
        self.assertIsNotNone(self._ip_item(ip))
        resp = self._activate(code, ip=ip)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        data = resp.get_json()
        self.assertTrue(data.get("ok"))
        self.assertIsNone(self._ip_item(ip))
        self.assertEqual(security.ACTIVATION_LIMITER.retry_after(
            auth._activation_credential_key("code", code)), 0)
        saved = self._read_json(self.auth_path)
        target = [p for p in saved["passwords"] if p.get("used")]
        self.assertEqual(len(target), 1)
        self.assertEqual(target[0]["device_id"], data["device_id"])
        self.assertIn(data["device_id"], saved["devices"])
        self.assertNotIn(code, self._read_text(self.auth_path))

    def test_activate_failures_lock_with_429_and_retry_after(self):
        code = "Correct#Code9"
        self._create_code(code)
        ip = "198.51.100.21"
        for i in range(8):
            resp = self._activate("BadGuess#%02d" % i, ip=ip)
            self.assertEqual(resp.status_code, 401, (i, resp.get_data(as_text=True)))
        item = self._ip_item(ip)
        self.assertIsNotNone(item)
        count_before = item["count"]
        until_before = item["until"]
        self.assertEqual(count_before, 8)
        self.assertGreater(until_before, time.time())

        # 第 9 次（正确码也一样）在验证前直接 429，带 Retry-After，且不延长锁定
        for bad in ("WrongAgain#1", code):
            resp = self._activate(bad, ip=ip)
            self.assertEqual(resp.status_code, 429, resp.get_data(as_text=True))
            self.assertGreater(int(resp.headers.get("Retry-After", "0")), 0)
            self.assertTrue(resp.get_json().get("rate_limited"))
            self.assertGreater(resp.get_json().get("retry_after"), 0)
        item = self._ip_item(ip)
        self.assertEqual(item["count"], count_before)
        self.assertEqual(item["until"], until_before)
        # 锁定期间没有生成设备，正确口令记录保持未使用
        self.assertEqual(self._read_json(self.auth_path).get("devices", {}), {})
        self.assertEqual(len(self._read_json(self.auth_path)["passwords"]), 1)

        # 模拟 15 分钟锁定到期/窗口过期后，正确码可正常激活并清零
        self._expire_lockout(ip)
        resp = self._activate(code, ip=ip)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        self.assertIsNone(self._ip_item(ip))

    def test_qr_create_persists_no_plaintext_secret(self):
        d = self._create_qr()
        token, code = d["token"], d["code"]
        self.assertEqual(len(code), 8)
        self.assertGreaterEqual(len(token), 24)
        raw = self._read_text(self.auth_path)
        self.assertNotIn(token, raw)
        self.assertNotIn(code, raw)
        self.assertNotIn(hashlib.sha256(code.encode("utf-8")).hexdigest(), raw)
        saved = json.loads(raw)["passwords"]
        self.assertEqual(len(saved), 1)
        rec = saved[0]
        for forbidden in ("qr_code", "qr_token"):
            self.assertNotIn(forbidden, rec)
            self.assertNotIn("\"%s\"" % forbidden, raw)
        self.assertTrue(_is_slow_hash(rec["hash"]))
        self.assertTrue(accounts.verify_password(rec["hash"], code))
        self.assertEqual(rec["qr_token_hash"], auth._qr_token_hash(token))
        # 备用配对码仍可激活（不用二维码 token）
        resp = self._activate(code, ip="198.51.100.22")
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        self.assertIn(resp.get_json()["device_id"],
                      self._read_json(self.auth_path)["devices"])

    def test_activate_token_rate_limit_lock_and_recovery(self):
        d = self._create_qr()
        token = d["token"]
        ip = "198.51.100.23"
        for i in range(8):
            resp = self._activate_token("wrong-token-%02d" % i, ip=ip)
            self.assertEqual(resp.status_code, 401, (i, resp.get_data(as_text=True)))
        item = self._ip_item(ip)
        self.assertIsNotNone(item)
        self.assertEqual(item["count"], 8)
        until_before = item["until"]
        resp = self._activate_token(token, ip=ip)
        self.assertEqual(resp.status_code, 429, resp.get_data(as_text=True))
        self.assertGreater(int(resp.headers.get("Retry-After", "0")), 0)
        item = self._ip_item(ip)
        self.assertEqual(item["count"], 8)
        self.assertEqual(item["until"], until_before)
        self.assertEqual(self._read_json(self.auth_path).get("devices", {}), {})

        self._expire_lockout(ip)
        resp = self._activate_token(token, ip=ip)
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        data = resp.get_json()
        self.assertTrue(data.get("ok"))
        self.assertIsNone(self._ip_item(ip))
        saved = self._read_json(self.auth_path)
        self.assertIn(data["device_id"], saved["devices"])
        rec = saved["passwords"][0]
        self.assertTrue(rec["used"])
        # 一次性：再次使用同一 token 失败且不在磁盘留下原文
        resp = self._activate_token(token, ip="198.51.100.24")
        self.assertEqual(resp.status_code, 401)
        self.assertNotIn(token, self._read_text(self.auth_path))

    def test_activate_token_success_resets_and_regenerates(self):
        d1 = self._create_qr()
        d2 = self._create_qr()
        raw = self._read_text(self.auth_path)
        for secret in (d1["token"], d1["code"], d2["token"], d2["code"]):
            self.assertNotIn(secret, raw)
        saved = json.loads(raw)["passwords"]
        self.assertEqual(len(saved), 1, "重新生成应作废旧二维码票")
        # 旧票失效 401，新票正常
        resp = self._activate_token(d1["token"], ip="198.51.100.25")
        self.assertEqual(resp.status_code, 401)
        # 失败 1 次后成功，IP 计数清零
        resp = self._activate_token(d2["token"], ip="198.51.100.25")
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        self.assertIsNone(self._ip_item("198.51.100.25"))
        saved = self._read_json(self.auth_path)
        self.assertEqual(len(saved["devices"]), 1)
        self.assertNotIn(d2["token"], self._read_text(self.auth_path))

    def test_legacy_auth_json_is_migrated_on_load(self):
        now = time.time()
        legacy_code = "LegacyCode1"
        legacy_pw_hash = hashlib.sha256(legacy_code.encode("utf-8")).hexdigest()
        qr_code_a, qr_tok_a = "LEGACY88", "legacy-token-secret-A"
        qr_code_b, qr_tok_b = "QRBACKUP", "legacy-token-secret-B"
        legacy = {
            "passwords": [
                {
                    "id": "legacy-pw", "hash": legacy_pw_hash,
                    "name": "旧普通口令", "note": "",
                    "created_at": now, "activate_until": now + 3600,
                    "valid_days": 30, "used": False, "device_id": None,
                    "revoked": False,
                },
                {
                    "id": "legacy-qr-a",
                    "hash": hashlib.sha256(qr_code_a.encode("utf-8")).hexdigest(),
                    "name": "旧扫码 A", "note": "",
                    "created_at": now, "activate_until": now + 3600,
                    "valid_days": 365, "used": False, "device_id": None,
                    "revoked": False, "qr_token": qr_tok_a,
                    "qr_until": now + 3600, "qr_code": qr_code_a,
                },
                {
                    "id": "legacy-qr-b",
                    "hash": hashlib.sha256(qr_code_b.encode("utf-8")).hexdigest(),
                    "name": "旧扫码 B", "note": "",
                    "created_at": now, "activate_until": now + 3600,
                    "valid_days": 365, "used": False, "device_id": None,
                    "revoked": False, "qr_token": qr_tok_b,
                    "qr_until": now + 3600, "qr_code": qr_code_b,
                },
            ],
            "devices": {},
        }
        self._write_json(self.auth_path, legacy)

        loaded = auth.load_auth()
        raw = self._read_text(self.auth_path)
        for secret in (qr_tok_a, qr_tok_b, qr_code_a, qr_code_b):
            self.assertNotIn(secret, raw)
        self.assertNotIn("qr_code", raw)
        self.assertNotIn("\"qr_token\"", raw)
        # 普通口令的无盐 sha256 没有明文可用于加载时升级，先保留旧哈希兼容校验
        self.assertIn(legacy_pw_hash, raw)
        on_disk = json.loads(raw)
        by_id = {p["id"]: p for p in on_disk["passwords"]}
        # 普通旧口令无法在加载时迁移（没有明文），成功后升级
        self.assertEqual(by_id["legacy-pw"]["hash"], legacy_pw_hash)
        # 旧扫码记录的 code 明文可用 → 加载时已升级为慢哈希
        for pid, code, token in (("legacy-qr-a", qr_code_a, qr_tok_a),
                                 ("legacy-qr-b", qr_code_b, qr_tok_b)):
            rec = by_id[pid]
            self.assertTrue(_is_slow_hash(rec["hash"]), pid)
            self.assertTrue(accounts.verify_password(rec["hash"], code), pid)
            self.assertNotEqual(rec["hash"], hashlib.sha256(
                code.encode("utf-8")).hexdigest())
            self.assertEqual(rec["qr_token_hash"], auth._qr_token_hash(token))
            self.assertNotIn("qr_code", rec)
            self.assertNotIn("qr_token", rec)
        self.assertEqual(len(auth._qr_items(loaded)), 2)

        # 旧普通口令：错误拒绝且不误迁移；正确后升级
        resp = self._activate("WrongLegacy#1", ip="198.51.100.30")
        self.assertEqual(resp.status_code, 401)
        by_id = {p["id"]: p for p in self._read_json(self.auth_path)["passwords"]}
        self.assertEqual(by_id["legacy-pw"]["hash"], legacy_pw_hash)
        resp = self._activate(legacy_code, ip="198.51.100.30")
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        by_id = {p["id"]: p for p in self._read_json(self.auth_path)["passwords"]}
        self.assertTrue(_is_slow_hash(by_id["legacy-pw"]["hash"]))
        self.assertTrue(accounts.verify_password(
            by_id["legacy-pw"]["hash"], legacy_code))
        self.assertNotIn(legacy_pw_hash, self._read_text(self.auth_path))
        self.assertNotIn(legacy_code, self._read_text(self.auth_path))

        # 旧二维码 token 仍能激活（迁移只改存储形式，不改兼容性）
        resp = self._activate_token(qr_tok_a, ip="198.51.100.30")
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        # 旧扫码备用码也仍能激活另一张
        resp = self._activate(qr_code_b, ip="198.51.100.30")
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        raw = self._read_text(self.auth_path)
        for secret in (qr_tok_a, qr_tok_b, qr_code_a, qr_code_b, legacy_code):
            self.assertNotIn(secret, raw)


class AccountPasswordSecurityTest(_Sandbox):
    OLD_PASSWORD = "OldPass#2026"
    NEW_PASSWORD = "NewPass#2026"

    def _hash_of(self, uid):
        conn = accounts._connect()
        try:
            row = conn.execute("SELECT pwd_hash FROM users WHERE id = ?",
                               (uid,)).fetchone()
            return row["pwd_hash"]
        finally:
            conn.close()

    def _make_legacy_user(self, username="legacyuser"):
        user, err = accounts.create_user(
            username, "Temporary#2026", role=accounts.ROLE_TEACHER,
            display_name="旧账户")
        self.assertIsNotNone(user, err)
        legacy = hashlib.sha256(self.OLD_PASSWORD.encode("utf-8")).hexdigest()
        conn = accounts._connect()
        try:
            conn.execute("UPDATE users SET pwd_hash = ? WHERE id = ?",
                         (legacy, user["id"]))
            conn.commit()
        finally:
            conn.close()
        return user["id"], legacy

    def test_hash_helper_is_salted_slow_and_rejects_wrong_password(self):
        h1 = accounts.hash_password("SamePass#2026")
        h2 = accounts.hash_password("SamePass#2026")
        self.assertNotEqual(h1, h2)
        if hasattr(hashlib, "scrypt"):
            self.assertTrue(h1.startswith("scrypt$"))
            self.assertTrue(h2.startswith("scrypt$"))
        else:
            self.assertTrue(h1.startswith("pbkdf2$"))
        for h in (h1, h2):
            self.assertNotIn("SamePass#2026", h)
            self.assertTrue(accounts.verify_password(h, "SamePass#2026"))
            self.assertFalse(accounts.verify_password(h, "WrongPass#2026"))
            self.assertTrue(accounts.needs_rehash(h) is False)
        self.assertTrue(accounts.needs_rehash(
            hashlib.sha256(b"SamePass#2026").hexdigest()))

    def test_verify_login_migrates_legacy_sha256_only_after_success(self):
        uid, legacy = self._make_legacy_user()
        user, err = accounts.verify_login("legacyuser", "WrongPass#1")
        self.assertIsNone(user)
        self.assertEqual(err, "用户名或密码错误")
        self.assertEqual(self._hash_of(uid), legacy)
        user, err = accounts.verify_login("legacyuser", self.OLD_PASSWORD)
        self.assertIsNotNone(user)
        self.assertIsNone(err)
        new_hash = self._hash_of(uid)
        self.assertNotEqual(new_hash, legacy)
        self.assertTrue(_is_slow_hash(new_hash))
        self.assertNotIn(self.OLD_PASSWORD, new_hash)
        self.assertTrue(accounts.verify_password(new_hash, self.OLD_PASSWORD))
        self.assertFalse(accounts.verify_password(new_hash, "WrongPass#1"))

    def test_create_and_set_password_use_slow_hash(self):
        user, err = accounts.create_user(
            "freshuser", "FreshPass#2026", role=accounts.ROLE_TEACHER)
        self.assertIsNotNone(user, err)
        created_hash = self._hash_of(user["id"])
        self.assertTrue(_is_slow_hash(created_hash))
        self.assertTrue(accounts.verify_password(created_hash, "FreshPass#2026"))
        ok, err = accounts.set_password(user["id"], self.NEW_PASSWORD)
        self.assertTrue(ok, err)
        changed_hash = self._hash_of(user["id"])
        self.assertNotEqual(changed_hash, created_hash)
        self.assertTrue(_is_slow_hash(changed_hash))
        self.assertTrue(accounts.verify_password(changed_hash, self.NEW_PASSWORD))
        self.assertFalse(accounts.verify_password(changed_hash, "FreshPass#2026"))

    def test_login_and_change_password_api_migrate_and_rotate(self):
        uid, legacy = self._make_legacy_user()
        ip = "198.51.100.60"
        base = "http://localhost:8000"
        headers = {"Host": "localhost:8000"}

        def post(path, payload):
            return self.client.post(
                path, base_url=base, headers=headers, json=payload,
                environ_base={"REMOTE_ADDR": ip})

        resp = post("/api/auth/login", {
            "username": "legacyuser", "password": "WrongPass#1"})
        self.assertEqual(resp.status_code, 401)
        self.assertEqual(self._hash_of(uid), legacy)
        self.assertEqual(login.LOGIN_LIMITER.retry_after(ip), 0)

        resp = post("/api/auth/login", {
            "username": "legacyuser", "password": self.OLD_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        set_cookie = " | ".join(resp.headers.getlist("Set-Cookie"))
        self.assertIn("cqt_sid=", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Strict", set_cookie)
        self.assertNotIn("Secure", set_cookie)  # HTTP 本机登录必须可用
        migrated = self._hash_of(uid)
        self.assertTrue(_is_slow_hash(migrated))
        self.assertNotEqual(migrated, legacy)

        resp = post("/api/auth/change-pwd", {
            "old_password": self.OLD_PASSWORD, "new_password": self.NEW_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        rotated = self._hash_of(uid)
        self.assertTrue(_is_slow_hash(rotated))
        self.assertNotEqual(rotated, migrated)
        self.assertTrue(accounts.verify_password(rotated, self.NEW_PASSWORD))
        self.assertFalse(accounts.verify_password(rotated, self.OLD_PASSWORD))
        self.assertNotIn(self.NEW_PASSWORD, rotated)
        # 改密后旧密码不能登录，新密码可以
        resp = post("/api/auth/login", {
            "username": "legacyuser", "password": self.OLD_PASSWORD})
        self.assertEqual(resp.status_code, 401)
        resp = post("/api/auth/login", {
            "username": "legacyuser", "password": self.NEW_PASSWORD})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))

    def test_https_login_sets_secure_cookie(self):
        user, err = accounts.create_user(
            "teacher1", "TeaPass#2026", role=accounts.ROLE_TEACHER)
        self.assertIsNotNone(user, err)
        resp = self.client.post(
            "/api/auth/login", base_url="https://localhost:9443",
            headers={"Host": "localhost:9443"},
            json={"username": "teacher1", "password": "TeaPass#2026"},
            environ_base={"REMOTE_ADDR": "198.51.100.61"})
        self.assertEqual(resp.status_code, 200, resp.get_data(as_text=True))
        set_cookie = " | ".join(resp.headers.getlist("Set-Cookie"))
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=Strict", set_cookie)
        self.assertIn("Secure", set_cookie)


if __name__ == "__main__":
    unittest.main(verbosity=2)
