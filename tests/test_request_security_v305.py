# -*- coding: utf-8 -*-
"""v3.0.05: CSRF/origin protection for unsafe Flask requests."""
import os
import sys
import unittest
from unittest import mock

from flask import Flask, jsonify, request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "2.0.0"))
import request_security  # noqa: E402
import security  # noqa: E402


class WriteOriginTest(unittest.TestCase):
    def setUp(self):
        app = Flask(__name__)
        app.before_request(request_security.check_write_origin)

        @app.route("/write", methods=["GET", "POST", "PUT", "PATCH", "DELETE"])
        def write():
            return jsonify(ok=True)

        self.client = app.test_client()
        self.base = "http://127.0.0.1:8000"

    def status(self, method="POST", **headers):
        return self.client.open("/write", method=method, base_url=self.base,
                                headers=headers).status_code

    def test_same_origin_and_non_browser_clients_allowed(self):
        self.assertEqual(self.status(), 200)
        self.assertEqual(self.status(Origin=self.base), 200)
        self.assertEqual(self.status(Referer=self.base + "/settings?tab=theme"), 200)
        self.assertEqual(self.status(Origin=self.base, Referer=self.base + "/",
                                     **{"Sec-Fetch-Site": "same-origin"}), 200)
        for method in ("PUT", "PATCH", "DELETE"):
            self.assertEqual(self.status(method=method, Origin=self.base), 200)

    def test_cross_origin_forms_are_rejected(self):
        for origin in ("http://evil.example", "https://127.0.0.1:8000",
                       "http://127.0.0.1:9999", "null", "http://user@127.0.0.1:8000",
                       "http://127.0.0.1:8000/path"):
            self.assertEqual(self.status(Origin=origin), 403, origin)
        for referer in ("http://evil.example/page", "https://127.0.0.1:8000/x",
                        "http://127.0.0.1:8001/x"):
            self.assertEqual(self.status(Referer=referer), 403, referer)

    def test_browser_fetch_metadata_is_enforced(self):
        self.assertEqual(self.status(**{"Sec-Fetch-Site": "cross-site"}), 403)
        self.assertEqual(self.status(**{"Sec-Fetch-Site": "same-site"}), 403)
        self.assertEqual(self.status(**{"Sec-Fetch-Site": "none"}), 200)
        self.assertEqual(self.status(Origin="http://evil.example",
                                     Referer="http://evil.example/x"), 403)

    def test_safe_methods_are_not_blocked(self):
        self.assertEqual(self.status("GET", Origin="http://evil.example",
                                     **{"Sec-Fetch-Site": "cross-site"}), 200)

    def test_invalid_host_is_rejected_for_unsafe_methods(self):
        for host in ("bad host", "127.0.0.1:notaport", "user@127.0.0.1:8000"):
            self.assertEqual(self.status(Origin=self.base, Host=host), 403, host)

    def test_trusted_tls_proxy_origin_and_forwarded_host(self):
        with mock.patch.object(security, "is_secure_request", return_value=True), \
                mock.patch.object(security, "forwarded_host", return_value="school.example"):
            headers = {"Origin": "https://school.example", "Host": "127.0.0.1:8000"}
            self.assertEqual(self.status(**headers), 200)
            self.assertEqual(self.status(Origin="http://school.example", Host="127.0.0.1:8000"), 403)
            self.assertEqual(self.status(Origin="https://evil.example", Host="127.0.0.1:8000"), 403)


ws_app = Flask(__name__)


class WebSocketOriginTest(unittest.TestCase):
    def _allowed(self, origin=None, token=None, **headers):
        hdrs = dict(headers)
        if origin is not None:
            hdrs["Origin"] = origin
        if token is not None:
            hdrs["X-Auth-Token"] = token
        with ws_app.test_request_context("/ws/remote", base_url="http://127.0.0.1:8000",
                                         headers=hdrs) as ctx:
            from flask import request
            return request_security.websocket_origin_allowed()

    def test_same_origin_and_matching_proxy_origin_allowed(self):
        self.assertTrue(self._allowed("http://127.0.0.1:8000"))
        with mock.patch.object(security, "is_secure_request", return_value=True), \
                mock.patch.object(security, "forwarded_host", return_value="school.example"):
            self.assertTrue(self._allowed("https://school.example"))

    def test_cross_origin_null_and_missing_without_token_rejected(self):
        for origin in ("http://evil.example", "https://evil.example", "null",
                       "http://127.0.0.1:8001", "https://127.0.0.1:8000"):
            self.assertFalse(self._allowed(origin), origin)
        self.assertFalse(self._allowed())

    def test_missing_origin_native_client_requires_valid_device_token(self):
        with mock.patch("auth.verify_token", return_value=True) as verify:
            self.assertTrue(self._allowed(token="valid"))
        verify.assert_called_once_with("valid")
        with mock.patch("auth.verify_token", return_value=False):
            self.assertFalse(self._allowed(token="bad"))
        # A token never makes a cross-origin browser handshake acceptable.
        with mock.patch("auth.verify_token", return_value=True):
            self.assertFalse(self._allowed("http://evil.example", token="valid"))

    def test_guard_closes_before_handler_has_side_effects(self):
        class WS:
            def __init__(self):
                self.sent = []
                self.closed = []
            def send(self, data):
                self.sent.append(data)
            def close(self, *args):
                self.closed.append(args)

        touched = []
        guarded = request_security.guard_websocket(lambda ws: touched.append(True))
        ws = WS()
        with ws_app.test_request_context("/ws/remote", base_url="http://127.0.0.1:8000",
                                         headers={"Origin": "https://evil.example"}):
            guarded(ws)
        self.assertEqual(touched, [])
        self.assertTrue(ws.closed and ws.closed[0][0] == 1008)
        with ws_app.test_request_context("/ws/remote", base_url="http://127.0.0.1:8000",
                                         headers={"Origin": "http://127.0.0.1:8000"}):
            guarded(WS())
        self.assertEqual(touched, [True])


if __name__ == "__main__":
    unittest.main()
