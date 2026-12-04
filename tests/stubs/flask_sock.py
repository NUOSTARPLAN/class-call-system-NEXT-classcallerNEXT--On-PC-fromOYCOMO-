# -*- coding: utf-8 -*-
"""flask_sock 的最小替身。

只用于在没有 WebSocket 依赖的环境里导入 app.py 做集成测试：
Sock(app).route(path) 只记录路由，不建立真正的 socket 服务。
"""


class Sock(object):
    def __init__(self, app=None):
        self.app = app
        self.routes = {}

    def route(self, path):
        def decorator(func):
            self.routes[path] = func
            return func
        return decorator
