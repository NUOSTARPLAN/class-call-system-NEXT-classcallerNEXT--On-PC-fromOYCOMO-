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
    python window.py --data-dir D   # 换 data 目录（测试用）

窗口交互（和独立版一致）：左键拖动、右键菜单（置顶/锁定/不透明度/紧凑模式/
开机自启/重新载入/打开数据目录/退出）、滚轮调不透明度。
"""
import argparse
import datetime as dt
import importlib.util
import os
import sys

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


def autostart_command():
    """开机自启命令：优先 pythonw（不弹黑窗）。"""
    exe = sys.executable
    if os.path.basename(exe).lower() == "python.exe":
        cand = os.path.join(os.path.dirname(exe), "pythonw.exe")
        if os.path.isfile(cand):
            exe = cand
    return '"%s" "%s"' % (exe, os.path.abspath(__file__))


def is_autostart():
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, RUN_NAME)
            return bool(val)
    except Exception:
        return False


def set_autostart(enabled):
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, RUN_KEY, 0,
                                winreg.KEY_SET_VALUE) as k:
            if enabled:
                winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_command())
            else:
                try:
                    winreg.DeleteValue(k, RUN_NAME)
                except FileNotFoundError:
                    pass
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 悬浮窗
# ---------------------------------------------------------------------------
class FloatingBoard(object):
    """无边框、置顶、可拖动的课程表窗口。"""

    WIDTH = 430
    PAD = 18

    def __init__(self, schedule, palette, prefs, prefs_path=None, lunar=None,
                 settings=None):
        import tkinter as tk
        enable_dpi_awareness()
        self.tk = tk
        self.schedule = schedule
        self.palette = palette
        self.prefs = prefs if isinstance(prefs, dict) else {}
        self.prefs_path = prefs_path or core.PREFS_PATH
        self.settings = core.merge_settings(settings)
        self.lunar = lunar if lunar is not None else core._LUNAR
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
        self.root.attributes("-topmost", bool(self.prefs.get(
            "topmost", self.settings.get("window_topmost", True))))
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
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        if corner == "左上角":
            return 40, 60
        if corner == "左下角":
            return 40, max(0, sh - height - 80)
        if corner == "右下角":
            return max(0, sw - width - 40), max(0, sh - height - 80)
        return max(0, sw - width - 40), 60          # 右上角（含"记住上次位置"的兜底）

    def _apply_geometry(self, prefs):
        x, y = prefs.get("x"), prefs.get("y")
        w, h = self.WIDTH, self._measure_height()
        if x is None or y is None:
            x, y = self._corner_xy(w, h)
        # 防止上次记的坐标跑到屏幕外
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(0, min(int(x), max(0, sw - w)))
        y = max(0, min(int(y), max(0, sh - h)))
        self.root.geometry("%dx%d+%d+%d" % (w, h, x, y))
        self.root.update_idletasks()
        hwnd = self._hwnd()
        if hwnd:
            _round_window(hwnd, w, h, 18)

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
        self.prefs["topmost"] = bool(self._topmost_var.get())
        self.root.attributes("-topmost", self.prefs["topmost"])
        self._save_prefs()

    def _toggle_compact(self):
        self.prefs["compact"] = bool(self._compact_var.get())
        self._save_prefs()
        self._fit_height()
        self._last_sig = None
        self._draw()

    def _toggle_autostart(self):
        want = bool(self._auto_var.get())
        if not set_autostart(want):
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
    parser.add_argument("--data-dir", default=None, help="覆盖默认的 data 目录")
    args = parser.parse_args(argv)

    if args.data_dir:
        core.configure(data_dir=args.data_dir)
    schedule_path = args.schedule or core.SCHEDULE_PATH
    prefs_path = args.prefs or core.PREFS_PATH
    settings = core.load_settings(args.settings) if args.settings \
        else dict(core.DEFAULT_SETTINGS)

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

    try:
        board = FloatingBoard(schedule, core.current_palette(settings),
                              core.load_prefs(prefs_path), prefs_path=prefs_path,
                              settings=settings)
    except Exception as exc:
        print("[错误] 打不开悬浮窗：%s" % exc, file=sys.stderr)
        print("需要可用的 tkinter（Python 安装时勾选 tcl/tk）。", file=sys.stderr)
        return 1
    board.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
