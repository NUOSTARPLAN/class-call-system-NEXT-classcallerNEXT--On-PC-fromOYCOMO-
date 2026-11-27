# -*- coding: utf-8 -*-
"""把全局单例（账号库路径）钉住，避免测试模块互相干扰。

`accounts.set_db_path()` 是模块级全局量，任何模块改了它，都会影响同进程里
后面跑的其它模块（曾经导致 test_login 全片 500）。这里提供一个统一的
上下文管理器，谁用谁钉住，退出时还原。
"""
import os

import accounts


def app_db_path():
    """测试专用库文件（固定位置，便于复现）。"""
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), ".shared_app.db")


class pinned_db(object):
    """with pinned_db(): ... 期间强制使用指定库，退出后还原原值。"""

    def __init__(self, path=None):
        self.path = path or app_db_path()
        self._old = None

    def __enter__(self):
        self._old = accounts.db_path()
        accounts.set_db_path(self.path)
        accounts.init_db()
        return self.path

    def __exit__(self, *exc):
        if self._old:
            accounts.set_db_path(self._old)
        return False