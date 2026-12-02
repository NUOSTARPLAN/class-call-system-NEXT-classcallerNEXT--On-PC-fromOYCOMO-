# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 xiaoli
# SPDX-License-Identifier: GPL-3.0-or-later
"""课程表悬浮窗 —— 内置功能插件（GPL-3.0-or-later）

原来的 `2.0.0/coursetable.py` 是个独立小工具（桌面上浮一块置顶小板子）。并入
插件系统之后，能力一个没少，还多了三处入口：

  * **顶栏按钮**「📅 课程表」→ 插件页面 `/x/coursetable/`（今日课表 + 状态 + 打开窗口）；
  * **主页卡片**：本节剩余 / 课间倒计时（设置里可以关掉）；
  * **桌面悬浮窗**：点页面上的「🖥 打开悬浮窗」，本插件用**子进程**跑
    `window.py`（tkinter），不会阻塞 Flask。

实现要点：

  * 纯逻辑全在同目录 `core.py`（从老 `coursetable.py` 原样搬过来），
    单测不需要开窗口、不需要起子进程；
  * 卡片/页面/悬浮窗共用 `core.status_texts()` 与 `core.build_snapshot()`，
    三处话术不会各说各的；
  * 数据仍是 `data/schedule.json`；窗口位置记在插件私有目录
    `data/plugin_data/coursetable/window.json`，设置是 `settings.json`。

权限：只用 `ui:inject`（顶栏按钮 / 卡片 / 样式）。不读名单、不读叫号记录、不联网。
**起子进程不在权限清单里**：`permissions` 只约束 `ctx.*` 那批能力，`subprocess`
是插件作为普通 Python 代码直接用的；要加一个 `spawn` 权限的话得先改
`plugin_system.PERMISSIONS`，那是主程序的事，本插件没有擅自新增权限名。
"""
import importlib.util
import os
import subprocess
import sys

from flask import Blueprint, jsonify, request

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# 加载同目录的 core.py（插件目录不是包，不能直接 import）
# ---------------------------------------------------------------------------
def load_core():
    name = "coursetable_core"
    if name in sys.modules:
        return sys.modules[name]
    path = os.path.join(PLUGIN_DIR, "core.py")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("无法加载 %s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


core = load_core()

#: 已拉起的窗口进程（单例：连点两次「打开悬浮窗」不会再开第二个）
WINDOW_PROC = {"proc": None}

#: 悬浮窗只能在跑本程序的那台机器上开
_LOCAL_HOSTS = ("127.0.0.1", "::1", "localhost", "")


# ---------------------------------------------------------------------------
# 数据
# ---------------------------------------------------------------------------
def current_snapshot(ctx):
    """读课程表算一屏数据；课程表有问题时返回带说明的"空壳"。"""
    try:
        schedule = core.Schedule.load()
    except core.ScheduleError as exc:
        return core.fallback_snapshot(str(exc)), str(exc)
    return core.build_snapshot(schedule, settings=ctx.settings), ""


def widget_snapshot(ctx):
    """主页卡片用：每次取卡片现算一次，坏掉也只影响这张卡片。"""
    try:
        snap, _error = current_snapshot(ctx)
        return snap
    except Exception as exc:        # 卡片算不出来也不能拖垮主页
        ctx.warn("课程表卡片计算失败：%s" % exc)
        return core.fallback_snapshot("卡片暂时算不出来，详见插件日志")


# ---------------------------------------------------------------------------
# 独立窗口（子进程）
# ---------------------------------------------------------------------------
def window_command(ctx=None):
    """拼出拉起悬浮窗的命令行：优先 pythonw（不弹黑框）。"""
    exe = sys.executable
    if os.path.basename(exe).lower() == "python.exe":
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(cand):
            exe = cand
    data_dir = ""
    if ctx is not None:
        try:
            data_dir = ctx.data_dir
        except Exception:
            data_dir = ""
    data_dir = data_dir or core.DATA_DIR
    return [
        exe, os.path.join(PLUGIN_DIR, "window.py"),
        "--schedule", core.SCHEDULE_PATH,
        "--settings", os.path.join(data_dir, "settings.json"),
        "--prefs", os.path.join(data_dir, "window.json"),
    ]


def launch_window(ctx=None):
    """用子进程打开桌面悬浮窗。返回 (是否新开, 给用户看的说明)。

    注意：只负责"拉起来"，不等待、不读输出——Flask 的请求线程一秒都不该被
    tkinter 的 mainloop 占住。窗口自己退出时由 gc 回收 Popen 对象。
    """
    proc = WINDOW_PROC.get("proc")
    if proc is not None and proc.poll() is None:
        return False, "悬浮窗已经在运行了"
    cmd = window_command(ctx)
    try:
        WINDOW_PROC["proc"] = subprocess.Popen(
            cmd, cwd=PLUGIN_DIR, close_fds=True,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as exc:
        WINDOW_PROC["proc"] = None
        return False, "打开悬浮窗失败：%s" % exc
    return True, "已打开悬浮窗（如果没看到，检查是不是被最小化到别的桌面）"


def _is_local():
    """窗口是"桌面窗口"，只有本机能开；从别的电脑点按钮会得到一句中文提示。"""
    try:
        addr = str(request.remote_addr or "")
    except Exception:
        return False
    return addr in _LOCAL_HOSTS or addr.startswith("127.")


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------
def register(ctx):
    bp = Blueprint("ccp_coursetable", __name__)

    ctx.nav("课程表", "/x/coursetable/", icon="📅", order=30)
    # when=：设置里关掉「在主页显示卡片」后立刻生效，不用重启
    ctx.widget(template="widget.html", title="课程表", order=30,
               when=lambda: ctx.setting("show_widget", True),
               snapshot=lambda: widget_snapshot(ctx))
    ctx.style("coursetable.css")
    ctx.script("coursetable.js")

    @bp.route("/")
    def page():
        snap, error = current_snapshot(ctx)
        return ctx.render("page.html", snap=snap, error=error,
                          paths=core.paths(),
                          refresh_sec=int(ctx.setting("refresh_sec", 1) or 1))

    @bp.route("/state")
    def state_api():
        """页面轮询用：返回同一份 snapshot 的 JSON 版。"""
        try:
            snap, error = current_snapshot(ctx)
        except Exception as exc:
            ctx.warn("课程表状态计算失败：%s" % exc)
            return jsonify({"ok": False, "error": str(exc)})
        payload = {"ok": bool(snap.get("ok")), "snapshot": core.public_snapshot(snap)}
        if error:
            payload["error"] = error
        return jsonify(payload)

    @bp.route("/window", methods=["POST"])
    def window_api():
        if not _is_local():
            return jsonify({"ok": False,
                            "message": "悬浮窗只能在运行本程序的那台电脑上打开"}), 403
        started, message = launch_window(ctx)
        if started:
            ctx.log(message)
        else:
            ctx.warn(message)
        return jsonify({"ok": started, "message": message})

    @bp.route("/check")
    def check_api():
        """把 `--check` 那套信息放到网页上看（排查用，不依赖 tkinter）。"""
        try:
            schedule = core.Schedule.load()
        except core.ScheduleError as exc:
            return jsonify({"ok": False, "error": str(exc)})
        snap = core.build_snapshot(schedule, settings=ctx.settings)
        return jsonify({"ok": True, "snapshot": core.public_snapshot(snap),
                        "source": schedule.source})

    ctx.blueprint(bp)
    ctx.log("课程表悬浮窗已就绪（课程表：%s）" % core.SCHEDULE_PATH)
