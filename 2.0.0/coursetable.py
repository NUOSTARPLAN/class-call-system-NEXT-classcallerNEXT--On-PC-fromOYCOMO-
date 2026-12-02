# -*- coding: utf-8 -*-
# 班级叫号器 · 课程表悬浮窗（独立入口 / 兼容薄壳）
# SPDX-License-Identifier: GPL-3.0-or-later
"""课程表桌面悬浮窗 —— 兼容入口（薄壳）

实现已经并进插件系统，真正的代码在 `2.0.0/plugins/coursetable/`：

    core.py     纯逻辑（农历/节气、周次解析、状态机、示例数据、设置默认值）
    window.py   tkinter 悬浮窗 + 命令行
    main.py     插件入口（主页卡片 / 插件页面 / 子进程开窗口）

这个文件只做两件事，一条断言都不用改：

  1. 让 `coursetable.bat`（以及习惯手敲 `python 2.0.0/coursetable.py`）照旧能用；
  2. 让 `tests/test_coursetable.py` 里那批老用例照旧通过——所以下面把
     `LunarDate` / `Schedule` / `parse_weeks` / `format_*` / `FloatingBoard` 等
     名字原样转发出来，连 `_LUNAR` 都留了一份"本模块自己的"：测试替换
     `coursetable._LUNAR` 时，`festival_on()` 读到的就是替换后的对象。

用法没变：

    python coursetable.py            # 打开悬浮窗
    python coursetable.py --check    # 只打印今天的日期/课程解析结果（排查用）
    python coursetable.py --demo     # 用内置示例课程表预览

数据文件也没变：`data/schedule.json`（课程表）、`data/coursetable.json`（窗口位置等）。
插件目录被删掉时，这里会打一行中文错误并以退出码 2 退出。
"""
import importlib.util
import os
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PLUGIN_DIR = os.path.join(APP_DIR, "plugins", "coursetable")


def _load(name, filename):
    """按文件路径加载插件里的模块（插件目录不是包，不能直接 import）。"""
    path = os.path.join(PLUGIN_DIR, filename)
    module_name = "coursetable_%s" % name
    if module_name in sys.modules:
        return sys.modules[module_name]
    if not os.path.isfile(path):
        raise ImportError("找不到插件里的实现：%s（课程表插件可能被卸载了）" % path)
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise ImportError("无法加载 %s" % path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


try:
    _core = _load("core", "core.py")
    _window = _load("window", "window.py")
except ImportError as exc:      # 插件目录被挪走：给一句人话，别甩一大片 traceback
    if __name__ == "__main__":
        sys.stderr.write("[错误] %s\n" % exc)
        raise SystemExit(2)
    raise

# --- 纯逻辑转发（老名字一个不少） ---------------------------------------
LunarDate = _core.LunarDate
LunarProvider = _core.LunarProvider
Course = _core.Course
Schedule = _core.Schedule
ScheduleError = _core.ScheduleError
parse_weeks = _core.parse_weeks
format_remaining = _core.format_remaining
format_countdown = _core.format_countdown
solar_term_table = _core.solar_term_table
solar_term_on = _core.solar_term_on
demo_schedule = _core.demo_schedule
ensure_data_files = _core.ensure_data_files
load_prefs = _core.load_prefs
current_palette = _core.current_palette
PALETTES = _core.PALETTES
WEEKDAYS = _core.WEEKDAYS
WEEKDAYS_SHORT = _core.WEEKDAYS_SHORT
_normalize_lunar = _core._normalize_lunar

# --- 界面转发 -----------------------------------------------------------
FloatingBoard = _window.FloatingBoard
enable_dpi_awareness = _window.enable_dpi_awareness
is_autostart = _window.is_autostart
set_autostart = _window.set_autostart
autostart_command = _window.autostart_command
print_check = _window.print_check

#: 本模块自己的农历来源。`festival_on()` 会用它，所以测试里
#: `coursetable._LUNAR = FakeLunar()` 依然有效。
_LUNAR = _core.LunarProvider()


def festival_on(date, lunar=None):
    """转发到插件实现，农历来源用本模块的 `_LUNAR`（见上面说明）。"""
    return _core.festival_on(date, lunar, provider=_LUNAR)


def main(argv=None):
    """命令行原样转给插件里的 window.py。"""
    return _window.main(argv)


def __getattr__(name):
    """没显式转发的名字，按核心 → 窗口的顺序找一遍，保证兼容面够宽。"""
    for module in (_core, _window):
        try:
            return getattr(module, name)
        except AttributeError:
            continue
    raise AttributeError("模块 %r 没有属性 %r" % (__name__, name))


if __name__ == "__main__":
    sys.exit(main())
