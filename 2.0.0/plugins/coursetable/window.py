# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 OYCOMO
# SPDX-License-Identifier: MIT
"""课程表悬浮窗 · tkinter 窗口 + 命令行

两种跑法，用的是同一份代码：

  1. **插件拉起子进程**（推荐）：插件页面点「打开悬浮窗」→ `main.py` 用
     `pythonw window.py --settings <插件设置> --prefs <窗口偏好>` 起一个子进程，
     Flask 不会被 tkinter 的 mainloop 卡住；
  2. **单独运行**：`python 2.0.0/coursetable.py`（薄壳转发到这里），或者直接
     `python 2.0.0/plugins/coursetable/window.py`，`coursetable.bat` 走的就是这条。

命令行：

    python window.py                # 打开悬浮窗
    python window.py --check        # 只打印今天的状态/课程解析（排查用）
    python window.py --demo         # 用内置示例课程表预览
    python window.py --settings X   # 指定插件设置 JSON（插件拉起时传）
    python window.py --prefs Y      # 指定窗口位置/透明度 JSON
    python window.py --status S     # 启动后把就绪/失败状态写回 S（插件据此提示）
    python window.py --config C     # 指定主程序 config.json（跟随主题配色）
    python window.py --data-dir D   # 换 data 目录（测试用）

窗口交互（和独立版一致）：左键拖动、右键菜单（置顶/锁定/不透明度/紧凑模式/
开机自启/重新载入/打开数据目录/退出）、滚轮调不透明度。
"""
import argparse
import datetime as dt
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))


# ---------------------------------------------------------------------------
# 加载同目录的 core.py
# ---------------------------------------------------------------------------
def load_core():
    """按文件路径加载 core.py（插件目录不是包，不能直接 import）。"""
    name = "coursetable_core"
    if name in sys.modules:
        return sys.modules[name]
    path = os.path.join(HERE, "core.py")
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise ImportError("无法加载 %s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


core = load_core()


# ---------------------------------------------------------------------------
# Windows 小工具：DPI 感化 / 圆角 / 开机自启
# ---------------------------------------------------------------------------
def enable_dpi_awareness():
    """让窗口按物理像素渲染：不然 125%/150% 缩放下系统会把整窗拉伸，字会发虚。"""
    try:
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)   # per-monitor
        except Exception:
            ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def _round_window(hwnd, width, height, radius=18):
    """把窗口裁成圆角（Windows）。失败就算了，不影响使用。"""
    try:
        import ctypes
        gdi32 = ctypes.windll.gdi32
        user32 = ctypes.windll.user32
        rgn = gdi32.CreateRoundRectRgn(0, 0, width + 1, height + 1, radius, radius)
        if rgn:
            user32.SetWindowRgn(hwnd, rgn, True)
    except Exception:
        pass


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "ClassCallerTimetable"
_MUTEX_NAME = r"Local\ClassCallerTimetableWindow"
_MUTEX_HANDLE = None
_TK_READY = False
_TK_DLL_HANDLES = []


def _ensure_tkinter():
    """让 tkinter 可用：优先用运行环境自带的 Tk，缺失时用随 OTA 下发的 `coursetable_tk/`。

    安装版升级（OTA）只替换 `2.0.0/` 源码，不会改 `payload/python`；v3.0.05 及
    更早版本的运行时没有 tkinter，所以 v3.0.06 在 `2.0.0/coursetable_tk/` 自带一份 Tk 运行时。
    """
    global _TK_READY
    if _TK_READY:
        return
    if os.environ.get("CCS_WINDOW_FORCE_VENDOR_TK") != "1":
        try:
            import tkinter  # noqa: F401
            _TK_READY = True
            return
        except ImportError:
            pass
    vendor = os.path.join(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "coursetable_tk")
    if os.path.isdir(vendor):
        if sys.platform == "win32":
            try:
                _TK_DLL_HANDLES.append(os.add_dll_directory(vendor))
            except Exception:
                pass
        tcl_root = os.path.join(vendor, "tcl")
        os.environ["TCL_LIBRARY"] = os.path.join(tcl_root, "tcl8.6")
        os.environ["TK_LIBRARY"] = os.path.join(tcl_root, "tk8.6")
        if vendor not in sys.path:
            sys.path.insert(0, vendor)
    import tkinter  # noqa: F401
    _TK_READY = True


def _now_text():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def read_status_file(path):
    """读父/子进程之间的状态文件；不存在或坏了返回 None。"""
    if not path:
        return None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def _rendezvous_path():
    """固定位置的"当前窗口在哪"文件：应用重启后旧窗口还在时，新进程靠它找到旧窗口。"""
    base = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
    return os.path.join(base, "ClassCaller", "coursetable-window.json")


def write_status(path, state, message="", extra=None, mirror=True):
    """原子写入启动状态（先写临时文件再 os.replace），父进程轮询这个文件。"""
    if not path:
        return False
    payload = {"state": state, "pid": os.getpid(), "message": message,
               "time": _now_text()}
    if isinstance(extra, dict):
        payload.update(extra)
    def _atomic(target):
        folder = os.path.dirname(os.path.abspath(target))
        os.makedirs(folder, exist_ok=True)
        tmp = "%s.%d.tmp" % (target, os.getpid())
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, target)

    ok = False
    try:
        _atomic(path)
        ok = True
    except Exception:
        pass
    if mirror:
        try:
            rv = _rendezvous_path()
            if os.path.normcase(os.path.abspath(rv)) != os.path.normcase(os.path.abspath(path)):
                _atomic(rv)
        except Exception:
            pass
    return ok


def _launch_arguments(argv=None):
    """本次正常启动的参数（开机自启时原样复用）；去掉只用于排查的开关。"""
    tokens = list(sys.argv[1:] if argv is None else argv)
    return [t for t in tokens if t not in ("--check", "--demo")]


def _wake_existing_window(status_path=None, wait=1.5):
    """已有实例时，把它重新提到最前（Windows），并返回要写回的状态。"""
    deadline = time.monotonic() + max(0.0, float(wait))
    data = None
    hwnd = 0

    def _valid(data):
        try:
            h = int((data or {}).get("hwnd") or 0)
        except Exception:
            return 0
        if not h or sys.platform != "win32":
            return 0
        try:
            import ctypes
            user32 = ctypes.windll.user32
            if not user32.IsWindow(h):
                return 0
            buf = ctypes.create_unicode_buffer(128)
            user32.GetWindowTextW(h, buf, 128)
            return h if buf.value == "课程表" else 0
        except Exception:
            return 0

    while True:
        # 优先本次的状态文件；应用重启后旧状态已被清掉，就查固定的会合文件。
        for cand_path in (status_path, _rendezvous_path()):
            cand = read_status_file(cand_path)
            hwnd = _valid(cand)
            if hwnd:
                data = cand
                break
        if hwnd:
            break
        if time.monotonic() >= deadline:
            break
        time.sleep(0.05)
    pid = (data or {}).get("pid")
    message = "悬浮窗已经在运行了（若桌面上没看到，请稍候再点一次）"
    if hwnd and sys.platform == "win32":
        try:
            import ctypes
            user32 = ctypes.windll.user32
            if user32.IsWindow(hwnd):
                user32.ShowWindow(hwnd, 4)          # SW_SHOWNOACTIVATE
                user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x53)  # TOPMOST, 不改位置大小
                message = "悬浮窗已经在运行了，已为你置于最前"
        except Exception:
            pass
    return {"state": "already_running", "pid": pid, "hwnd": hwnd,
            "message": message, "time": _now_text()}


def _acquire_single_instance(status_path=None):
    """Windows 命名互斥体保证只有一个悬浮窗；已有实例时唤起它并返回 False。"""
    global _MUTEX_HANDLE
    if sys.platform != "win32":
        return True
    try:
        import ctypes
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateMutexW.restype = ctypes.c_void_p
        k32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = k32.CreateMutexW(None, False, _MUTEX_NAME)
        if not handle:
            return True
        if ctypes.get_last_error() == 183:          # ERROR_ALREADY_EXISTS
            try:
                k32.CloseHandle(handle)
            except Exception:
                pass
            wake = _wake_existing_window(status_path)
            write_status(status_path, wake["state"], wake["message"],
                         {"pid": wake.get("pid"), "hwnd": wake.get("hwnd", 0)}, mirror=False)
            return False
        _MUTEX_HANDLE = handle
        return True
    except Exception:
        return True                              # 互斥体不可用时不阻止正常打开


def _friendly_window_error(exc):
    """把启动异常翻成用户能看懂的中文提示（尤其缺 Tk 运行时）。"""
    text = str(exc) or exc.__class__.__name__
    low = text.lower()
    if isinstance(exc, ImportError) and ("tkinter" in low or "_tkinter" in low):
        return ("当前运行环境缺少 Tk 图形组件（tkinter），无法打开悬浮窗。"
                "请使用 v3.0.06 完整安装包安装或修复安装，不要只复制源码。")
    if exc.__class__.__name__ == "TclError":
        return ("Tk 图形组件初始化失败（%s）。"
                "请使用 v3.0.06 完整安装包修复安装。" % text[:160])
    return "打不开悬浮窗：%s" % text[:240]


def autostart_command(args=None):
    """开机自启命令：优先 pythonw（不弹黑窗），并带上本次启动的课程表/设置/状态参数。"""
    exe = sys.executable
    if os.path.basename(exe).lower() == "python.exe":
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(cand):
            exe = cand
    if args is None:
        args = _launch_arguments()
    return subprocess.list2cmdline([exe, os.path.abspath(__file__)] + list(args))


def is_autostart():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, RUN_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart(enabled, args=None):
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_command(args))
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


def resolve_window_position(prefs, width, height, corner="右上角",
                            work_area=None, virtual_screen=None):
    """算出窗口左上角坐标（纯函数，便于测试）。

    - 首次打开按 corner 放在主屏工作区；
    - 记住的旧坐标只要求落在"所有显示器拼成的虚拟桌面"内，副屏负坐标也保留；
    - 显示器被拔掉/分辨率变小时把窗口拉回可见范围。
    """
    wx, wy, ww, wh = work_area or (0, 0, 1920, 1040)
    vx, vy, vw, vh = virtual_screen or (wx, wy, ww, wh)
    x = prefs.get("x") if isinstance(prefs, dict) else None
    y = prefs.get("y") if isinstance(prefs, dict) else None
    if x is None or y is None:
        if corner == "左上角":
            x, y = wx + 40, wy + 60
        elif corner == "左下角":
            x, y = wx + 40, wy + wh - height - 80
        elif corner == "右下角":
            x, y = wx + ww - width - 40, wy + wh - height - 80
        else:
            x, y = wx + ww - width - 40, wy + 60
    try:
        x, y = int(x), int(y)
    except Exception:
        x, y = wx + ww - width - 40, wy + 60
    max_x = vx + max(0, vw - width)
    max_y = vy + max(0, vh - height)
    x = max(vx, min(x, max_x))
    y = max(vy, min(y, max_y))
    return x, y


# ---------------------------------------------------------------------------
# 悬浮窗
# ---------------------------------------------------------------------------
class FloatingBoard(object):
    """无边框、置顶、可拖动的课程表窗口。"""

    WIDTH = 430
    PAD = 18

    def __init__(self, schedule, palette, prefs, prefs_path=None, lunar=None,
                 settings=None, status_path=None, launch_args=None):
        _ensure_tkinter()
        import tkinter as tk
        enable_dpi_awareness()
        self.tk = tk
        self.schedule = schedule
        self.palette = palette
        self.prefs = prefs if isinstance(prefs, dict) else {}
        self.prefs_path = prefs_path or core.PREFS_PATH
        self.settings = core.merge_settings(settings)
        self.lunar = lunar if lunar is not None else core._LUNAR
        self.status_path = status_path
        self.launch_args = list(launch_args) if launch_args is not None \
            else _launch_arguments()
        self._drag = None
        self._last_sig = None
        self._path = schedule.source if os.path.isfile(schedule.source) else core.SCHEDULE_PATH
        try:
            self._mtime = os.path.getmtime(self._path)
        except OSError:
            self._mtime = 0

        height = self._measure_height()
        self.root = tk.Tk()
        try:
            self.root.tk.call("tk", "scaling", 96.0 / 72.0)
        except Exception:
            pass
        self.root.title("课程表")
        self.root.overrideredirect(True)
        self._topmost = bool(self.prefs.get(
            "topmost", self.settings.get("window_topmost", True)))
        self.root.attributes("-topmost", self._topmost)
        try:
            alpha = self.prefs.get("alpha")
            if alpha is None:
                alpha = self.settings.get("window_alpha", 95) / 100.0
            self.root.attributes("-alpha", float(alpha))
        except Exception:
            pass
        self.root.configure(bg=palette["bg"])
        self.canvas = tk.Canvas(self.root, width=self.WIDTH, height=height,
                                bg=palette["bg"], highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        self._apply_geometry(self.prefs)
        self._bind_events()
        self._build_menu()
        self.tick()
        # 首帧已画完、窗口已映射，才向父进程报"就绪"。
        try:
            self.root.update_idletasks()
            self.root.update()
        except Exception:
            pass
        self._assert_topmost()
        self._write_status("ready", "已打开悬浮窗")

    # -- 窗口 ---------------------------------------------------------
    def _compact(self):
        """紧凑模式：只看日期/时钟 + 当前课/倒计时，不列今日课程。"""
        return bool(self.prefs.get("compact", self.settings.get("compact", False)))

    def _measure_height(self):
        if self._compact():
            return 212
        rows = max(1, min(len(self.schedule.day_courses(dt.date.today())), 8))
        return 264 + rows * 24

    def _corner_xy(self, width, height):
        """按「窗口位置」设置算初始坐标（只有没记住旧位置时才用）。"""
        corner = str(self.settings.get("window_corner") or "右上角")
        return resolve_window_position({}, width, height, corner,
                                       self._work_area(), self._virtual_screen())

    def _work_area(self):
        """主屏工作区（不含任务栏）；取不到时退回 Tk 的屏幕尺寸。"""
        if sys.platform == "win32":
            try:
                import ctypes
                from ctypes import wintypes
                rect = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(
                        48, 0, ctypes.byref(rect), 0):     # SPI_GETWORKAREA
                    w, h = rect.right - rect.left, rect.bottom - rect.top
                    if w > 0 and h > 0:
                        return (rect.left, rect.top, w, h)
            except Exception:
                pass
        return (0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight())

    def _virtual_screen(self):
        """所有显示器拼成的虚拟桌面 (x, y, 宽, 高)；副屏在主屏左侧时 x 为负。"""
        if sys.platform == "win32":
            try:
                import ctypes
                user32 = ctypes.windll.user32
                vx, vy = user32.GetSystemMetrics(76), user32.GetSystemMetrics(77)
                vw, vh = user32.GetSystemMetrics(78), user32.GetSystemMetrics(79)
                if vw > 0 and vh > 0:
                    return (vx, vy, vw, vh)
            except Exception:
                pass
        return self._work_area()

    def _apply_geometry(self, prefs):
        w, h = self.WIDTH, self._measure_height()
        corner = str(self.settings.get("window_corner") or "右上角")
        x, y = resolve_window_position(prefs, w, h, corner,
                                       self._work_area(), self._virtual_screen())
        self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.root.update_idletasks()
        hwnd = self._hwnd()
        if hwnd:
            _round_window(hwnd, w, h, 18)
            self._assert_topmost()

    def _assert_topmost(self):
        """把窗口重新提到置顶带最上层。

        仅靠 Tk 的 `-topmost` 在启动时可能被后创建的全屏置顶窗口（壁纸/工具）盖住；
        Windows 下显式 SetWindowPos(HWND_TOPMOST) 并在 tick 中定期重申。
        用户关闭"窗口置顶"后不再调用。
        """
        if not getattr(self, "_topmost", False):
            return
        try:
            self.root.lift()
        except Exception:
            pass
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = self._hwnd()
                if hwnd:
                    # HWND_TOPMOST=-1, SWP_NOSIZE|SWP_NOMOVE|SWP_NOACTIVATE|SWP_SHOWWINDOW=0x53
                    ctypes.windll.user32.SetWindowPos(hwnd, -1, 0, 0, 0, 0, 0x53)
            except Exception:
                pass

    def _write_status(self, state, message, extra=None):
        payload = {"hwnd": self._hwnd()}
        if isinstance(extra, dict):
            payload.update(extra)
        return write_status(self.status_path, state, message, payload)

    def _hwnd(self):
        try:
            import ctypes
            wid = self.root.winfo_id()
            return ctypes.windll.user32.GetParent(wid) or wid
        except Exception:
            return 0

    def _bind_events(self):
        c = self.canvas
        c.bind("<Button-1>", self._on_press)
        c.bind("<B1-Motion>", self._on_drag)
        c.bind("<ButtonRelease-1>", self._on_release)
        c.bind("<Button-3>", self._on_menu)
        c.bind("<MouseWheel>", self._on_wheel)
        self.root.bind("<Escape>", lambda e: None)

    def _on_press(self, event):
        if self.prefs.get("locked"):
            return
        self._drag = (event.x_root - self.root.winfo_x(),
                      event.y_root - self.root.winfo_y())

    def _on_drag(self, event):
        if not self._drag or self.prefs.get("locked"):
            return
        dx, dy = self._drag
        self.root.geometry("+%d+%d" % (event.x_root - dx, event.y_root - dy))

    def _on_release(self, event):
        if not self._drag:
            return
        self._drag = None
        self._save_prefs()

    def _on_wheel(self, event):
        """滚轮调不透明度（上=更实，下=更透）。"""
        cur = float(self.prefs.get("alpha", self.settings.get("window_alpha", 95) / 100.0))
        step = 0.05 if getattr(event, "delta", 0) > 0 else -0.05
        self._set_alpha(int(round(max(0.4, min(1.0, cur + step)) * 100)))

    def _on_menu(self, event):
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            try:
                self.menu.grab_release()
            except Exception:
                pass

    def _build_menu(self):
        tk = self.tk
        self.menu = tk.Menu(self.root, tearoff=0)
        self._topmost_var = tk.BooleanVar(value=bool(self.prefs.get(
            "topmost", self.settings.get("window_topmost", True))))
        self._lock_var = tk.BooleanVar(value=bool(self.prefs.get("locked", False)))
        self.menu.add_checkbutton(label="窗口置顶", variable=self._topmost_var,
                                  command=self._toggle_topmost)
        self.menu.add_checkbutton(label="锁定位置", variable=self._lock_var,
                                  command=self._toggle_lock)
        alpha_menu = tk.Menu(self.menu, tearoff=0)
        for pct in (100, 95, 85, 75, 60):
            alpha_menu.add_command(label="%d%%" % pct,
                                   command=lambda p=pct: self._set_alpha(p))
        self.menu.add_cascade(label="不透明度", menu=alpha_menu)
        self.menu.add_separator()
        self._compact_var = tk.BooleanVar(value=self._compact())
        self.menu.add_checkbutton(label="紧凑模式（只看当前/下一节）",
                                  variable=self._compact_var,
                                  command=self._toggle_compact)
        self._auto_var = tk.BooleanVar(value=is_autostart())
        self.menu.add_checkbutton(label="开机自启", variable=self._auto_var,
                                  command=self._toggle_autostart)
        self.menu.add_separator()
        self.menu.add_command(label="重新载入课程表", command=self.reload_schedule)
        self.menu.add_command(label="打开数据目录", command=self._open_data_dir)
        self.menu.add_command(label="退出", command=self.quit)

    # -- 菜单动作 -----------------------------------------------------
    def _toggle_topmost(self):
        self._topmost = bool(self._topmost_var.get())
        self.prefs["topmost"] = self._topmost
        self.root.attributes("-topmost", self._topmost)
        if self._topmost:
            self._assert_topmost()
        self._save_prefs()

    def _toggle_compact(self):
        self.prefs["compact"] = bool(self._compact_var.get())
        self._save_prefs()
        self._fit_height()
        self._last_sig = None
        self._draw()

    def _toggle_autostart(self):
        want = bool(self._auto_var.get())
        if not set_autostart(want, self.launch_args):
            self._auto_var.set(is_autostart())
            try:
                from tkinter import messagebox
                messagebox.showwarning("课程表", "写入开机自启失败（可能被安全软件拦截）")
            except Exception:
                pass
        self.prefs["autostart"] = bool(self._auto_var.get())
        self._save_prefs()

    def _toggle_lock(self):
        self.prefs["locked"] = bool(self._lock_var.get())
        self._save_prefs()

    def _set_alpha(self, pct):
        self.prefs["alpha"] = pct / 100.0
        try:
            self.root.attributes("-alpha", self.prefs["alpha"])
        except Exception:
            pass
        self._save_prefs()

    def reload_schedule(self):
        try:
            self.schedule = core.Schedule.load(self._path)
            self.palette = core.current_palette(self.settings)
            self.root.configure(bg=self.palette["bg"])
            self.canvas.configure(bg=self.palette["bg"])
            self._last_sig = None
            self.tick()
        except core.ScheduleError as exc:
            self._draw_error(str(exc))

    def _open_data_dir(self):
        try:
            os.startfile(core.DATA_DIR)
        except Exception:
            pass

    def _save_prefs(self):
        try:
            self.root.update_idletasks()
            self.prefs["x"] = self.root.winfo_x()
            self.prefs["y"] = self.root.winfo_y()
            core.save_prefs(self.prefs, self.prefs_path)
        except Exception:
            pass

    # -- 绘制 ---------------------------------------------------------
    def _sig(self):
        """签名：不变就不重绘，省 CPU。"""
        now = dt.datetime.now()
        try:
            mtime = os.path.getmtime(self._path)
        except OSError:
            mtime = 0
        return (now.year, now.month, now.day, now.hour, now.minute, now.second,
                mtime, self.palette.get("accent"))

    def _interval_ms(self):
        try:
            seconds = max(1, int(self.settings.get("refresh_sec") or 1))
        except Exception:
            seconds = 1
        return seconds * 1000

    def tick(self):
        self._assert_topmost()
        try:
            sig = self._sig()
            if sig != self._last_sig:
                self._last_sig = sig
                self._reload_if_changed()
                self._draw()
        except Exception as exc:      # 界面不能因为一次绘制失败就崩
            self._draw_error(str(exc))
        self.root.after(self._interval_ms(), self.tick)

    def _reload_if_changed(self):
        try:
            mtime = os.path.getmtime(self._path)
        except OSError:
            return
        if self._mtime != mtime:
            self._mtime = mtime
            try:
                self.schedule = core.Schedule.load(self._path)
            except core.ScheduleError:
                pass
            self._fit_height()

    def _fit_height(self):
        h = self._measure_height()
        if int(self.canvas["height"]) != h:
            x, y = self.root.winfo_x(), self.root.winfo_y()
            x, y = resolve_window_position({"x": x, "y": y}, self.WIDTH, h, "",
                                           self._work_area(), self._virtual_screen())
            self.canvas.configure(height=h)
            self.root.geometry("%dx%d+%d+%d" % (self.WIDTH, h, x, y))
            self.root.update_idletasks()
            _round_window(self._hwnd(), self.WIDTH, h, 18)

    def _text(self, x, y, text, size=11, color=None, anchor="w", bold=False,
              family="Microsoft YaHei UI"):
        try:
            size = max(6, int(round(float(size))))   # Tk 只接受整数磅值
        except Exception:
            size = 11
        font = (family, size, "bold" if bold else "normal")
        return self.canvas.create_text(x, y, text=text, anchor=anchor, fill=color,
                                       font=font)

    def _draw(self):
        p = self.palette
        c = self.canvas
        c.delete("all")
        now = dt.datetime.now()
        today = now.date()
        w = self.WIDTH
        pad = self.PAD
        h = int(self.canvas["height"])
        compact = self._compact()

        # 卡片底：顶部主色条 + 内侧描边
        c.create_rectangle(0, 0, w, 3, fill=p["accent"], outline="")
        for x1, y1, x2, y2 in ((1, 1, w - 1, 1), (1, h - 1, w - 1, h - 1),
                               (1, 1, 1, h - 1), (w - 1, 1, w - 1, h - 1)):
            c.create_line(x1, y1, x2, y2, fill=p["line"])

        # ---- 日期 / 农历 / 节气 / 节日 ----
        self._text(pad, 18, "%d年%d月%d日 %s" % (today.year, today.month, today.day,
                                                 core.WEEKDAYS[today.weekday()]),
                   size=11, color=p["fg"], bold=True)
        bits, _lunar = core.lunar_line(today, self.settings, provider=self.lunar)
        if bits:
            self._text(pad, 36, bits, size=8.5, color=p["muted"])

        # ---- 时钟 ----
        self._text(pad, 72, "%02d:%02d:%02d" % (now.hour, now.minute, now.second),
                   size=27, color=p["accent"], bold=True, family="Consolas")
        c.create_line(pad, 96, w - pad, 96, fill=p["line"])

        # ---- 当前状态：本节剩余 / 课间倒计时 ----
        ph = self.schedule.phase(now)
        week = ph["week"]
        week_txt = ""
        if week and week >= 1:
            week_txt = "第 %d 周" % week
        elif week == 0:
            week_txt = "未开学"
        self._text(pad, 112, ph["label"], size=9, color=p["muted"])
        if week_txt:
            self._text(w - pad, 112, week_txt, size=9, color=p["muted"], anchor="e")

        self._draw_status(ph, 132)

        if compact:
            return

        # ---- 今日课程 ----
        c.create_line(pad, 212, w - pad, 212, fill=p["line"])
        courses = ph["courses"]
        self._text(pad, 226, "今日课程", size=9, color=p["muted"])
        if courses:
            self._text(w - pad, 226, "%d 节" % len(courses), size=9,
                       color=p["muted"], anchor="e")
        y = 240
        if not courses:
            self._text(pad, y, "今天没有课 ✦", size=10, color=p["muted"])
        for course in courses[:8]:
            self._draw_course(course, y, ph)
            y += 24

        foot = self._footer_text(ph)
        if foot:
            self._text(pad, h - 12, foot, size=8.5, color=p["muted"])

    def _draw_status(self, ph, y):
        """状态块：课程名 + 时间地点 + 剩余/倒计时 + 进度条。"""
        p = self.palette
        c = self.canvas
        pad = self.PAD
        w = self.WIDTH
        title, sub, remain, right = core.status_texts(ph, self.settings)

        self._text(pad, y, title, size=14, color=p["fg"], bold=True)
        if sub:
            self._text(pad, y + 21, sub, size=8.5, color=p["muted"])
        if remain:
            self._text(pad, y + 43, remain, size=11, color=p["accent"], bold=True)
        if right:
            self._text(w - pad, y + 43, right, size=9, color=p["muted"], anchor="e")

        progress = ph["progress"]
        if progress is not None:
            c.create_rectangle(pad, y + 58, w - pad, y + 64, fill=p["row"], outline="")
            bw = (w - pad * 2) * max(0.0, min(1.0, progress))
            if bw > 1:
                c.create_rectangle(pad, y + 58, pad + bw, y + 64,
                                   fill=p["accent"], outline="")

    def _draw_course(self, course, y, ph):
        p = self.palette
        c = self.canvas
        pad = self.PAD
        w = self.WIDTH
        now = ph["now"]
        sec = now.hour * 3600 + now.minute * 60 + now.second
        is_now = (ph["current"] is course)
        is_past = (course.end * 60 <= sec)

        if is_now:
            c.create_rectangle(pad - 6, y - 11, w - pad + 6, y + 11,
                               fill=p["row"], outline=p["accent"], width=1)
            c.create_rectangle(pad - 6, y - 11, pad - 2, y + 11,
                               fill=p["accent"], outline="")
        self._text(pad + 2, y, "%s-%s" % (course.start_text, course.end_text),
                   size=8.5, color=p["muted"], family="Consolas")
        color = p["fg"] if (is_now or not is_past) else p["muted"]
        self._text(pad + 100, y, course.name, size=10, color=color,
                   bold=is_now or not is_past)
        if course.room:
            self._text(w - pad - 2, y, course.room, size=8.5,
                       color=p["muted"], anchor="e")

    def _footer_text(self, ph):
        """底部一行：再看一节（不发散：只有 schedule 可用，测试可直接调）。"""
        return core.next_hint(self.schedule, ph)

    def _draw_error(self, message):
        p = self.palette
        self.canvas.delete("all")
        self._text(self.PAD, 24, "课程表读取失败", size=12, color=p["accent"], bold=True)
        self._text(self.PAD, 50, str(message)[:120], size=9, color=p["muted"])
        self._text(self.PAD, 76, "右键 → 重新载入课程表，或检查 data/schedule.json",
                   size=9, color=p["muted"])

    # -- 生命周期 -----------------------------------------------------
    def quit(self):
        self._save_prefs()
        self._write_status("closed", "悬浮窗已退出")
        try:
            self.root.destroy()
        except Exception:
            pass

    def run(self):
        self.root.mainloop()


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------
def print_check(schedule, settings=None):
    """`--check` 打印的排查信息（插件化前后输出保持一致）。"""
    today = dt.date.today()
    now = dt.datetime.now()
    lunar = core._LUNAR.of(today)
    term = core.solar_term_on(today)
    fest, kind = core.festival_on(today, lunar)
    print("日期：%d-%02d-%02d %s" % (today.year, today.month, today.day,
                                    core.WEEKDAYS[today.weekday()]))
    print("农历：%s" % (lunar.text() if lunar else "（不可用，需要 .NET 或 lunardate）"))
    print("农历来源：%s" % core._LUNAR.backend)
    print("节气：%s" % (term or "—"))
    print("节日：%s%s" % (fest or "—", "（%s）" % kind if kind else ""))
    ph = schedule.phase(now)
    print("教学周：%s" % (ph["week"] if ph["week"] is not None else "未设置 term.start"))
    print("状态：%s" % ph["label"])
    if ph["current"] is not None:
        c = ph["current"]
        print("当前课：%s（%s-%s %s %s）" % (c.name, c.start_text, c.end_text,
                                          c.room, c.teacher))
        print("本节剩余：%s（进度 %d%%）" % (core.format_remaining(ph["remain_sec"]),
                                        int(round((ph["progress"] or 0) * 100))))
    elif ph["target"] is not None:
        c = ph["target"]
        when = "今天" if ph["days_ahead"] == 0 else (
            "明天" if ph["days_ahead"] == 1 else "%d 天后" % ph["days_ahead"])
        print("下一节：%s %s %s %s（还有 %s）" % (when, c.start_text, c.name, c.room,
                                          core.format_countdown(ph["remain_sec"])))
    print("今日课程（%d 节）：" % len(ph["courses"]))
    for c in ph["courses"]:
        mark = " ← 现在" if ph["current"] is c else ""
        print("  %s-%s  %s %s %s%s" % (c.start_text, c.end_text, c.name,
                                       c.room, c.teacher, mark))
    if not ph["courses"]:
        print("  （今天没有课）")


def main(argv=None):
    parser = argparse.ArgumentParser(description="课程表桌面悬浮窗")
    parser.add_argument("--check", action="store_true", help="只打印解析结果，不开窗口")
    parser.add_argument("--demo", action="store_true", help="使用内置示例课程表")
    parser.add_argument("--schedule", default=None, help="课程表 JSON 路径")
    parser.add_argument("--settings", default=None, help="插件设置 JSON 路径")
    parser.add_argument("--prefs", default=None, help="窗口位置/透明度偏好 JSON 路径")
    parser.add_argument("--status", default=None, help="启动状态文件（插件据此确认就绪）")
    parser.add_argument("--config", default=None, help="主程序 config.json（跟随主题配色）")
    parser.add_argument("--data-dir", default=None, help="覆盖默认的 data 目录")
    args = parser.parse_args(argv)

    if args.data_dir:
        core.configure(data_dir=args.data_dir)
    if args.config:
        core.configure(config_path=args.config)
    schedule_path = args.schedule or core.SCHEDULE_PATH
    prefs_path = args.prefs or core.PREFS_PATH
    settings = core.load_settings(args.settings) if args.settings \
        else dict(core.DEFAULT_SETTINGS)
    status_path = args.status
    launch_args = _launch_arguments(sys.argv[1:] if argv is None else argv)

    if args.demo:
        schedule = core.Schedule.from_dict(core.demo_schedule(), source="(demo)")
    else:
        core.ensure_data_files()
        try:
            schedule = core.Schedule.load(schedule_path)
        except core.ScheduleError as exc:
            print("[错误] %s" % exc, file=sys.stderr)
            if args.check:
                return 2
            schedule = core.Schedule.from_dict(core.demo_schedule(), source="(demo)")

    if args.check:
        print_check(schedule, settings)
        return 0

    # 单实例：已有悬浮窗时把它唤到最前，自己不再开第二个。
    if not _acquire_single_instance(status_path):
        return 0
    # 已开启开机自启时，用本次启动的参数刷新注册表（修复旧版不带参数的自启项）。
    if is_autostart():
        set_autostart(True, launch_args)

    try:
        board = FloatingBoard(schedule, core.current_palette(settings),
                              core.load_prefs(prefs_path), prefs_path=prefs_path,
                              settings=settings, status_path=status_path,
                              launch_args=launch_args)
    except Exception as exc:
        message = _friendly_window_error(exc)
        print("[错误] %s" % message, file=sys.stderr)
        write_status(status_path, "error", message)
        return 1
    board.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
