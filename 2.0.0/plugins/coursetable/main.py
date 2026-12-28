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
import threading
import time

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
#: 串行化"启动+等待就绪"，避免连点并发拉起两个子进程
_WINDOW_LAUNCH_LOCK = threading.RLock()
WINDOW_STATUS_NAME = "window-status.json"
WINDOW_LOG_NAME = "window.log"
DEFAULT_WINDOW_READY_TIMEOUT = 12.0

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
def _window_ready_timeout():
    raw = os.environ.get("CCS_WINDOW_READY_TIMEOUT", "")
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return DEFAULT_WINDOW_READY_TIMEOUT
    return val if 0.1 <= val <= 120 else DEFAULT_WINDOW_READY_TIMEOUT


def _window_data_dir(ctx=None):
    """插件私有数据目录：放 settings/prefs/窗口状态与日志。"""
    if ctx is not None:
        try:
            d = ctx.data_dir
            if d:
                return d
        except Exception:
            pass
    return os.path.join(core.DATA_DIR, "plugin_data", "coursetable")


def _window_status_path(ctx=None):
    return os.path.join(_window_data_dir(ctx), WINDOW_STATUS_NAME)


def window_command(ctx=None):
    """拼出拉起悬浮窗的命令行：优先 pythonw（不弹黑框）。

    除课程表/偏好外还传窗口状态文件（父进程据此确认"真的画出来了"）
    和主程序数据目录里的 config.json（让浮窗跟随主题配色）。
    注意不要把插件私有目录当作 --data-dir：那会让浮窗找不到主程序配置。
    """
    exe = sys.executable
    if os.path.basename(exe).lower() == "python.exe":
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(cand):
            exe = cand
    data_dir = _window_data_dir(ctx)
    app_data_dir = os.path.dirname(os.path.dirname(data_dir))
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
        "--status", os.path.join(data_dir, WINDOW_STATUS_NAME),
        "--config", os.path.join(app_data_dir, "config.json"),
    ]


def _read_window_status(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _log_tail(path, limit=200):
    """取悬浮窗日志最后一行，作为启动失败时的补充说明。"""
    try:
        with open(path, "rb") as f:
            try:
                f.seek(-4096, os.SEEK_END)
            except OSError:
                f.seek(0)
            text = f.read().decode("utf-8", "replace")
    except Exception:
        return ""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return ""
    return lines[-1][:limit]


def _open_window_log(path):
    """以追加方式打开日志；超过 256KB 先轮转成 window.log.old。"""
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.getsize(path) > 256 * 1024:
            try:
                os.replace(path, path + ".old")
            except OSError:
                pass
    except OSError:
        pass
    return open(path, "ab", buffering=0)


def _format_window_status(status, proc):
    """把子进程写的状态文件翻译成 (started, message)；不匹配返回 None。"""
    if not isinstance(status, dict):
        return None
    state = status.get("state")
    if state == "ready":
        pid = status.get("pid")
        if pid is not None and pid != proc.pid:
            return None
        return True, str(status.get("message") or "已打开悬浮窗")
    if state == "already_running":
        try:
            proc.wait(timeout=1.0)
        except Exception:
            pass
        return False, str(status.get("message") or "悬浮窗已经在运行了")
    if state == "error":
        try:
            proc.wait(timeout=1.0)
        except Exception:
            pass
        return False, "打开悬浮窗失败：%s" % str(status.get("message") or "未知错误")
    return None


def launch_window(ctx=None, timeout=None):
    """用子进程打开桌面悬浮窗，并等它确认窗口已创建。返回 (是否成功, 给用户看的说明)。

    Flask 线程不跑 tkinter 的 mainloop，但会短暂等待子进程写回状态文件：
    - ready：窗口真的创建并完成首帧绘制后才算成功；
    - error：缺 Tk、脚本异常等把中文原因带回页面；
    - 子进程没写状态就退出：报退出码 + 日志最后一行，不再假装"已打开"。
    """
    wait = _window_ready_timeout() if timeout is None else max(0.0, float(timeout))
    with _WINDOW_LAUNCH_LOCK:
        proc = WINDOW_PROC.get("proc")
        if proc is not None and proc.poll() is None:
            return False, "悬浮窗已经在运行了"
        cmd = window_command(ctx)
        try:
            status_path = cmd[cmd.index("--status") + 1]
        except ValueError:
            status_path = _window_status_path(ctx)
        log_path = os.path.join(os.path.dirname(status_path), WINDOW_LOG_NAME)
        try:
            os.remove(status_path)
        except OSError:
            pass
        logf = None
        try:
            logf = _open_window_log(log_path)
            logf.write(("\n--- %s launch: %s ---\n" % (
                time.strftime("%Y-%m-%d %H:%M:%S"),
                " ".join(cmd))).encode("utf-8", "replace"))
            popen_kwargs = dict(
                cwd=PLUGIN_DIR, close_fds=True, stdin=subprocess.DEVNULL,
                stdout=logf, stderr=subprocess.STDOUT,
            )
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            if creationflags:
                popen_kwargs["creationflags"] = creationflags
            proc = subprocess.Popen(cmd, **popen_kwargs)
            WINDOW_PROC["proc"] = proc
        except Exception as exc:
            WINDOW_PROC["proc"] = None
            return False, "打开悬浮窗失败：%s" % exc
        finally:
            if logf is not None:
                try:
                    logf.close()
                except Exception:
                    pass
        deadline = time.monotonic() + wait
        while True:
            result = _format_window_status(_read_window_status(status_path), proc)
            if result is not None:
                return result
            rc = proc.poll()
            if rc is not None:
                # 子进程可能刚写完状态就退出，最后再读一次
                result = _format_window_status(_read_window_status(status_path), proc)
                if result is not None:
                    return result
                detail = _log_tail(log_path)
                message = "打开悬浮窗失败：悬浮窗进程已退出（退出码 %s）" % rc
                if detail:
                    message += "；" + detail
                return False, message
            if time.monotonic() >= deadline:
                return True, "悬浮窗已启动，但还没有收到就绪确认；请稍候查看桌面"
            time.sleep(0.05)


#: 悬浮窗只能在跑本程序的那台机器上开（本机浏览器直连，不走代理/公网隧道）
_PROXY_HEADER_NAMES = (
    "Forwarded", "X-Forwarded-For", "X-Real-IP", "X-Forwarded-Host",
    "X-Forwarded-Proto", "Via",
)


def _login_boundary_module():
    """取真正的 login 模块（本机 Host 白名单/代理头判定）。

    正常运行时直接 import login；测试或嵌入环境里 sys.modules["login"] 可能是
    只有 current_user 的替身，这时按路径加载同目录的真 login.py 作边界判定，
    绝不能用替身绕过 Host 校验。
    """
    try:
        import login as mod
        if hasattr(mod, "_local_host_header_allowed"):
            return mod
    except Exception:
        pass
    app_dir = os.path.dirname(os.path.dirname(PLUGIN_DIR))
    path = os.path.join(app_dir, "login.py")
    name = "_coursetable_login_boundary"
    mod = sys.modules.get(name)
    if mod is not None:
        return mod
    try:
        spec = importlib.util.spec_from_file_location(name, path)
        if spec is None or spec.loader is None:
            return None
        mod = importlib.util.module_from_spec(spec)
        sys.modules[name] = mod
        spec.loader.exec_module(mod)
        return mod
    except Exception:
        sys.modules.pop(name, None)
        return None


def _is_local():
    """窗口是"桌面窗口"，只有本机能开；从别的电脑或经公网隧道打开会被拒绝。

    复用登录模块的本机判定：回环/本机网卡地址 + Host 白名单 + 无代理头 +
    非公网隧道端口。导入失败时保守拒绝（fail-closed）。
    """
    try:
        addr = str(request.remote_addr or "")
        if not addr:
            return False
        for name in _PROXY_HEADER_NAMES:
            if name in request.headers:
                return False
        _login = _login_boundary_module()
        if _login is None or not _login._local_host_header_allowed():
            return False
        try:
            import security as _security
            public_check = getattr(_security, "is_public_request", None)
            if callable(public_check) and public_check():
                return False
        except Exception:
            pass
        if addr in ("127.0.0.1", "::1", "::ffff:127.0.0.1") or addr.startswith("127."):
            return True
        _names, ips = _login._machine_host_identities()
        return addr in (ips or ())
    except Exception:
        return False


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
