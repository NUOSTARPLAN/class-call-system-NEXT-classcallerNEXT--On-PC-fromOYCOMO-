# -*- coding: utf-8 -*-
"""v3.0.05: all WebSockets are origin-guarded and /api/call authenticates first."""
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "stubs"))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "2.0.0"))

import app as app_module  # noqa: E402
import remote  # noqa: E402
import security  # noqa: E402


class WebSocketRoutesTest(unittest.TestCase):
    def test_every_websocket_route_is_guarded(self):
        expected = {
            "/ws/remote": remote.ws_remote,
            "/ws/remote/input": remote.ws_remote_input,
            "/ws/monitor/camera": app_module.ws_monitor_camera,
            "/ws/monitor/audio": app_module.ws_monitor_audio,
            "/ws/monitor/intercom": app_module.ws_monitor_intercom,
        }
        routes = app_module.sock.routes
        self.assertEqual(set(expected), set(expected) & set(routes))
        for path, original in expected.items():
            self.assertIs(routes[path].__wrapped__, original, path)


class CallAuthOrderTest(unittest.TestCase):
    def test_anonymous_call_rejected_before_plugin_or_rate_limit(self):
        app = app_module.app
        app.config["TESTING"] = True
        old = app_module.wizard_done
        app_module.wizard_done = lambda: True
        old_https = security.https_available()
        security.set_https_available(False)
        try:
            with mock.patch.object(app_module.login, "current_user", return_value=None), \
                    mock.patch.object(security, "is_public_request", return_value=False), \
                    mock.patch.object(app_module, "check_access",
                                      return_value=("unauthorized", 401)) as check, \
                    mock.patch.object(app_module.plugin_system, "dispatch") as dispatch, \
                    mock.patch.object(app_module, "log_call") as log_call, \
                    mock.patch.object(security.CALL_LIMITER, "take") as take:
                r = app.test_client().post("/api/call", json={"number": "7"})
            self.assertEqual(r.status_code, 401)
            check.assert_called_once()
            dispatch.assert_not_called()
            log_call.assert_not_called()
            take.assert_not_called()
        finally:
            app_module.wizard_done = old
            security.set_https_available(old_https)


if __name__ == "__main__":
    unittest.main()
