# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 OYCOMO
# SPDX-License-Identifier: MIT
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
import json
import os
import subprocess
import sys

from flask import Blueprint, jsonify, request

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# 独立页面渲染：补齐宿主对「流式子响应」跳过的注入
# ---------------------------------------------------------------------------
def render_page(ctx, template_name, **context):
    """渲染插件独立页，并补上主题与插件前端资源。

    宿主 /x/<id>/ 是 WSGI 子请求，返回的是流式响应，app.py 的 theme.apply_to_response
    与 plugin_system.apply_to_response 都会跳过它：不补的话页面拿不到
    data-theme / theme.css，也拿不到本插件的 CSS/JS 与抽屉里的插件入口。
    这里复用宿主同一套注入函数（两者都是幂等的），以后宿主改成缓冲响应也不会重复注入。
    """
    html = ctx.render(template_name, **context)
    try:
        import theme as _theme
        _pid = _theme.active_id()
        _plug = _theme.get_plugin(_pid) if _pid else None
        if _plug:
            html = _theme.inject(html, _plug)
    except Exception:
        pass
    try:
        import plugin_system as _ps
        _user = ctx.current_user() or {}
        html = _ps.inject_assets(
            html, logged_in=bool(_user), is_admin=bool(_user.get("is_admin")),
            page="x", nonce=ctx.nonce())
    except Exception:
        pass
    return html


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
        schedule = core.load_profile(ctx.setting("profile", ""))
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
    profile = ""
    if ctx is not None:
        try:
            profile = str(ctx.setting("profile", "") or "")
        except Exception:
            profile = ""
    try:
        schedule_path = core.profile_path(profile)
    except core.ScheduleError:
        schedule_path = core.SCHEDULE_PATH
    return [
        exe, os.path.join(PLUGIN_DIR, "window.py"),
        "--schedule", schedule_path,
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
        profile = ctx.setting("profile", "") or ""
        return render_page(ctx, "page.html", snap=snap, error=error,
                           paths=core.paths(),
                           profiles=core.list_profiles(),
                           active_profile=profile,
                           calendar_raw=_read_calendar_text(),
                           palette=core.current_palette(ctx.settings),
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
            schedule = core.load_profile(ctx.setting("profile", ""))
        except core.ScheduleError as exc:
            return jsonify({"ok": False, "error": str(exc)})
        snap = core.build_snapshot(schedule, settings=ctx.settings)
        return jsonify({"ok": True, "snapshot": core.public_snapshot(snap),
                        "source": schedule.source})

    # -- 多档案 -------------------------------------------------------
    @bp.route("/profiles")
    def profiles_api():
        return jsonify({"ok": True, "profiles": core.list_profiles(),
                        "active": ctx.setting("profile", "") or ""})

    @bp.route("/profiles/switch", methods=["POST"])
    def profile_switch():
        data = request.get_json(silent=True) or {}
        name = str(data.get("id") or "").strip()
        try:
            path = core.profile_path(name)
        except core.ScheduleError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        if not path or not os.path.isfile(path):
            return jsonify({"ok": False, "error": "这个档案还没有课程表文件"}), 400
        ctx.save_settings({"profile": name}, merge=True)
        ctx.log("切换到课程表档案：%s" % (name or "默认"))
        return jsonify({"ok": True, "active": name})

    @bp.route("/profiles/create", methods=["POST"])
    def profile_create():
        data = request.get_json(silent=True) or {}
        name = str(data.get("name") or "").strip()
        copy_from = str(data.get("copy_from") or "").strip()
        try:
            path = core.profile_path(name)
        except core.ScheduleError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        if not name:
            return jsonify({"ok": False, "error": "请填档案名"}), 400
        if os.path.exists(path):
            return jsonify({"ok": False, "error": "同名档案已存在"}), 409
        try:
            src_path = core.profile_path(copy_from)
        except core.ScheduleError:
            src_path = core.SCHEDULE_PATH
        if not os.path.isfile(src_path):
            src_path = core.SCHEDULE_PATH
        try:
            os.makedirs(core.SCHEDULES_DIR, exist_ok=True)
            with open(src_path, "r", encoding="utf-8") as f:
                content = f.read()
            with open(path, "w", encoding="utf-8") as f:
                f.write(content)
        except Exception as exc:
            return jsonify({"ok": False, "error": "创建失败：%s" % exc}), 500
        ctx.log("新建课程表档案：%s（复制自 %s）" % (name, copy_from or "默认"))
        return jsonify({"ok": True, "id": name, "profiles": core.list_profiles()})

    @bp.route("/profiles/delete", methods=["POST"])
    def profile_delete():
        data = request.get_json(silent=True) or {}
        name = str(data.get("id") or "").strip()
        if not name:
            return jsonify({"ok": False, "error": "默认档案不能删除"}), 400
        try:
            path = core.profile_path(name)
        except core.ScheduleError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        try:
            if os.path.isfile(path):
                os.remove(path)
        except Exception as exc:
            return jsonify({"ok": False, "error": "删除失败：%s" % exc}), 500
        if (ctx.setting("profile", "") or "") == name:
            ctx.save_settings({"profile": ""}, merge=True)
        ctx.log("删除课程表档案：%s" % name)
        return jsonify({"ok": True, "profiles": core.list_profiles()})

    # -- 节假日 / 调休 ------------------------------------------------
    @bp.route("/calendar", methods=["GET", "POST"])
    def calendar_api():
        if request.method == "GET":
            return jsonify({"ok": True, "path": core.CALENDAR_PATH,
                            "text": _read_calendar_text()})
        data = request.get_json(silent=True) or {}
        text = data.get("text")
        if text is None:
            return jsonify({"ok": False, "error": "缺少 text"}), 400
        try:
            parsed = json.loads(text) if text.strip() else {}
        except Exception as exc:
            return jsonify({"ok": False, "error": "不是合法 JSON：%s" % exc}), 400
        try:
            core.Calendar.from_dict(parsed)
        except core.CalendarError as exc:
            return jsonify({"ok": False, "error": str(exc)}), 400
        try:
            os.makedirs(core.DATA_DIR, exist_ok=True)
            with open(core.CALENDAR_PATH, "w", encoding="utf-8") as f:
                f.write(text if text.strip() else "{}")
        except Exception as exc:
            return jsonify({"ok": False, "error": "保存失败：%s" % exc}), 500
        ctx.log("更新节假日/调休规则")
        return jsonify({"ok": True, "path": core.CALENDAR_PATH})

    @bp.route("/palette")
    def palette_api():
        return jsonify({"ok": True, "palette": core.current_palette(ctx.settings),
                        "presets": {k: v for k, v in core.PALETTES.items() if k},
                        "modes": list(core.PALETTE_MODES)})

    ctx.blueprint(bp)
    ctx.log("课程表悬浮窗已就绪（课程表：%s）" % core.SCHEDULE_PATH)


def _read_calendar_text():
    """读 data/calendar.json 原文；不存在时给一份带示例注释的空模板。"""
    try:
        with open(core.CALENDAR_PATH, "r", encoding="utf-8") as f:
            return f.read()
    except FileNotFoundError:
        return ('{\n'
                '  "holidays": [{"date": "2026-10-01", "name": "国庆节", "days": 7}],\n'
                '  "makeups": [{"date": "2026-10-10", "name": "国庆调休", "follow": 4}],\n'
                '  "rules": [\n'
                '    {"name": "元旦", "month": 1, "day": 1, "days": 1},\n'
                '    {"name": "劳动节", "month": 5, "day": 1, "days": 5},\n'
                '    {"name": "清明节", "term": "清明", "days": 1},\n'
                '    {"name": "中秋节", "lunar": [8, 15], "days": 1}\n'
                '  ]\n'
                '}\n')
    except Exception:
        return "{}"
