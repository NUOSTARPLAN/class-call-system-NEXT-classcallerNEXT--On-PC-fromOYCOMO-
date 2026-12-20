# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 OYCOMO
# SPDX-License-Identifier: MIT
"""课程表悬浮窗 · 纯逻辑（插件与独立脚本共用）

这里**没有任何界面代码**：农历/节气/节日、周次与课程解析、`phase()` 状态机、
文案格式化、示例课程表、设置合并，全是可以直接单测的函数。

谁在用：

  * `plugins/coursetable/main.py`    插件入口（主页卡片 / 插件页面 / 拉子进程开窗口）
  * `plugins/coursetable/window.py`  tkinter 悬浮窗 + 命令行（`--check` / `--demo`）
  * `2.0.0/coursetable.py`           兼容薄壳（`coursetable.bat` 走这条）

数据文件（沿用独立运行时的位置，插件化后一个都没变）：

  * `data/schedule.json`      课程表
  * `data/coursetable.json`   窗口位置/透明度等偏好（独立运行时用）
  * `data/config.json`        主程序设置，只读其中的 `theme` 决定配色

路径推导：插件目录是 `2.0.0/plugins/coursetable/`（内置）或
`data/plugins/coursetable/`（用户自己装的），两者往上三级都是程序根，同一套
推导两边都对；兜底顺序是环境变量 `COURSETABLE_DATA_DIR` → 推导出的 `data/`，
测试还能用 `configure(data_dir=...)` 直接换掉。
"""
import datetime as dt
import json
import os
import re
import subprocess

# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------
PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))          # .../plugins/coursetable
APP_DIR = os.path.dirname(os.path.dirname(PLUGIN_DIR))           # .../2.0.0
ROOT_DIR = os.path.dirname(APP_DIR)                              # 程序根（含 data/）


def _default_data_dir():
    env = os.environ.get("COURSETABLE_DATA_DIR")
    if env:
        return os.path.abspath(env)
    return os.path.join(ROOT_DIR, "data")


DATA_DIR = _default_data_dir()
SCHEDULE_PATH = os.path.join(DATA_DIR, "schedule.json")
SCHEDULES_DIR = os.path.join(DATA_DIR, "schedules")
CALENDAR_PATH = os.path.join(DATA_DIR, "calendar.json")
PREFS_PATH = os.path.join(DATA_DIR, "coursetable.json")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")


def configure(data_dir=None, schedule_path=None, prefs_path=None, config_path=None,
              schedules_dir=None, calendar_path=None):
    """换数据目录/文件（测试、嵌入用）。返回最终的 data 目录。"""
    global DATA_DIR, SCHEDULE_PATH, PREFS_PATH, CONFIG_PATH, SCHEDULES_DIR, CALENDAR_PATH
    if data_dir:
        DATA_DIR = os.path.abspath(data_dir)
        SCHEDULE_PATH = os.path.join(DATA_DIR, "schedule.json")
        SCHEDULES_DIR = os.path.join(DATA_DIR, "schedules")
        CALENDAR_PATH = os.path.join(DATA_DIR, "calendar.json")
        PREFS_PATH = os.path.join(DATA_DIR, "coursetable.json")
        CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
    if schedule_path:
        SCHEDULE_PATH = os.path.abspath(schedule_path)
    if prefs_path:
        PREFS_PATH = os.path.abspath(prefs_path)
    if config_path:
        CONFIG_PATH = os.path.abspath(config_path)
    if schedules_dir:
        SCHEDULES_DIR = os.path.abspath(schedules_dir)
    if calendar_path:
        CALENDAR_PATH = os.path.abspath(calendar_path)
    return DATA_DIR


def paths():
    """当前生效的路径（页面/日志里显示用）。"""
    return {"data_dir": DATA_DIR, "schedule": SCHEDULE_PATH,
            "schedules_dir": SCHEDULES_DIR, "calendar": CALENDAR_PATH,
            "prefs": PREFS_PATH, "config": CONFIG_PATH,
            "plugin_dir": PLUGIN_DIR, "root": ROOT_DIR}


WEEKDAYS = ("星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日")
WEEKDAYS_SHORT = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")

LUNAR_MONTHS = ("正", "二", "三", "四", "五", "六", "七", "八", "九", "十", "冬", "腊")
LUNAR_DAYS = (
    "初一", "初二", "初三", "初四", "初五", "初六", "初七", "初八", "初九", "初十",
    "十一", "十二", "十三", "十四", "十五", "十六", "十七", "十八", "十九", "二十",
    "廿一", "廿二", "廿三", "廿四", "廿五", "廿六", "廿七", "廿八", "廿九", "三十",
)
TIANGAN = "甲乙丙丁戊己庚辛壬癸"
DIZHI = "子丑寅卯辰巳午未申酉戌亥"

# 24 节气名（按公历年内顺序，1 月小寒起）
SOLAR_TERMS = (
    "小寒", "大寒", "立春", "雨水", "惊蛰", "春分", "清明", "谷雨",
    "立夏", "小满", "芒种", "夏至", "小暑", "大暑", "立秋", "处暑",
    "白露", "秋分", "寒露", "霜降", "立冬", "小雪", "大雪", "冬至",
)
# 1900 年以来每个节气的累计分钟偏移（经典表）
_S_TERM_INFO = (
    0, 21208, 42467, 63836, 85337, 107014, 128867, 150921, 173149, 195551,
    218072, 240693, 263343, 285989, 308563, 331033, 353350, 375494,
    397447, 419210, 440795, 462224, 483532, 504758,
)
_S_TERM_BASE = dt.datetime(1900, 1, 6, 2, 5)
_MS_PER_YEAR = 31556925974.7

SOLAR_FESTIVALS = {
    (1, 1): "元旦", (2, 14): "情人节", (3, 8): "妇女节", (3, 12): "植树节",
    (4, 1): "愚人节", (5, 1): "劳动节", (5, 4): "青年节", (6, 1): "儿童节",
    (7, 1): "建党节", (8, 1): "建军节", (9, 10): "教师节", (10, 1): "国庆节",
    (12, 24): "平安夜", (12, 25): "圣诞节",
}
LUNAR_FESTIVALS = {
    (1, 1): "春节", (1, 15): "元宵节", (2, 2): "龙抬头", (5, 5): "端午节",
    (7, 7): "七夕", (7, 15): "中元节", (8, 15): "中秋节", (9, 9): "重阳节",
    (12, 8): "腊八节", (12, 23): "小年",
}


# ---------------------------------------------------------------------------
# 农历 / 干支
# ---------------------------------------------------------------------------
class LunarDate(object):
    """农历日期。month 为 1–12 的真实月份，leap 表示闰月。"""

    __slots__ = ("year", "month", "day", "leap", "solar")

    def __init__(self, year, month, day, leap=False, solar=None):
        self.year = year
        self.month = month
        self.day = day
        self.leap = leap
        self.solar = solar

    def __repr__(self):
        return "LunarDate(%d, %d, %d, leap=%s)" % (self.year, self.month, self.day, self.leap)

    def __eq__(self, other):
        return (isinstance(other, LunarDate) and (self.year, self.month, self.day, self.leap)
                == (other.year, other.month, other.day, other.leap))

    @property
    def month_name(self):
        return ("闰" if self.leap else "") + LUNAR_MONTHS[self.month - 1] + "月"

    @property
    def day_name(self):
        return LUNAR_DAYS[self.day - 1]

    @property
    def ganzhi_year(self):
        """干支纪年，如 丙午。"""
        y = self.year
        # 公元 4 年为甲子年
        return TIANGAN[(y - 4) % 10] + DIZHI[(y - 4) % 12]

    @property
    def ganzhi_day(self):
        """日干支（1900-01-01 为甲戌日）。不知道对应公历日时返回空串。"""
        return _ganzhi_of_day(self.solar) if self.solar else ""

    def text(self, with_ganzhi=True):
        base = "%s%s" % (self.month_name, self.day_name)
        return ("%s年 %s" % (self.ganzhi_year, base)) if with_ganzhi else base

    def key(self):
        return (self.month, self.day, self.leap)


def _ganzhi_of_day(date):
    offset = (date - dt.date(1900, 1, 1)).days
    idx = (10 + offset) % 60
    return TIANGAN[idx % 10] + DIZHI[idx % 12]


def _ps_lunar_job(dates):
    """一次问一批日期的农历（比一天调一次快）。返回 {date: (y,m,d,leap)}。"""
    if not dates:
        return {}
    lines = ";".join("$d=[datetime]'%s';$c.GetYear($d);$c.GetMonth($d);"
                     "$c.GetDayOfMonth($d);$c.GetLeapMonth($c.GetYear($d))"
                     % d.strftime("%Y-%m-%d") for d in dates)
    script = "$c=New-Object System.Globalization.ChineseLunisolarCalendar;" + lines
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
            capture_output=True, text=True, timeout=25,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception:
        return {}
    if proc.returncode != 0:
        return {}
    nums = [ln.strip() for ln in (proc.stdout or "").splitlines() if ln.strip()]
    if len(nums) != len(dates) * 4:
        return {}
    out = {}
    for i, d in enumerate(dates):
        try:
            y, m, dd, leap = (int(nums[i * 4 + k]) for k in range(4))
        except Exception:
            continue
        out[d] = _normalize_lunar(y, m, dd, leap, solar=d)
    return out


def _normalize_lunar(year, raw_month, day, leap_index, solar=None):
    """把 .NET 的 1..13 月号换成 1..12 真实月份 + 闰标记。"""
    leap_index = int(leap_index or 0)
    leap = bool(leap_index) and raw_month == leap_index
    # .NET 的月号在闰月之后整体 +1：raw >= 闰月号 都要减回 1
    month = raw_month - 1 if (leap_index and raw_month >= leap_index) else raw_month
    return LunarDate(year, max(1, min(12, month)), day, leap, solar=solar)


class LunarProvider(object):
    """农历来源：.NET（首选）→ lunardate 包（次选）→ 无（只显示公历）。"""

    def __init__(self):
        self._cache = {}
        self._backend = None
        self._lunardate = None

    @property
    def available(self):
        return self._detect() is not None

    @property
    def backend(self):
        return self._detect() or "none"

    def _detect(self):
        if self._backend:
            return self._backend if self._backend != "none" else None
        try:
            mod = __import__("lunardate")
            self._lunardate = mod
            self._backend = "lunardate"
            return self._backend
        except Exception:
            pass
        got = _ps_lunar_job([dt.date.today()])
        self._backend = "dotnet" if got else "none"
        if got:
            self._cache.update(got)
            return self._backend
        return None

    def of(self, date):
        """返回 LunarDate 或 None。"""
        date = dt.date(date.year, date.month, date.day)
        if date in self._cache:
            return self._cache[date]
        lunar = None
        if self._detect() == "lunardate" and self._lunardate is not None:
            try:
                ld = self._lunardate.LunarDate.fromSolarDate(date.year, date.month, date.day)
                lunar = LunarDate(ld.year, ld.month, ld.day,
                                  bool(getattr(ld, "isLeapMonth", False)), solar=date)
            except Exception:
                lunar = None
        if lunar is None:
            got = _ps_lunar_job([date])
            lunar = got.get(date)
        if lunar is not None:
            self._cache[date] = lunar
        return lunar


_LUNAR = LunarProvider()


# ---------------------------------------------------------------------------
# 节气 / 节日
# ---------------------------------------------------------------------------
def solar_term_table(year):
    """返回该年 24 个节气 (名称, 日期) 列表，按公历顺序。"""
    out = []
    base = _S_TERM_BASE
    for i, name in enumerate(SOLAR_TERMS):
        ms = _MS_PER_YEAR * (year - 1900) + _S_TERM_INFO[i] * 60000.0
        moment = base + dt.timedelta(milliseconds=ms)
        out.append((name, moment.date()))
    return out


def solar_term_on(date):
    """当天是节气就返回名称（如 "小雪"），否则 None。"""
    for name, day in solar_term_table(date.year):
        if day == date:
            return name
    return None


def festival_on(date, lunar=None, provider=None):
    """当天节日名（公历 / 农历都算）。返回 (名称, 类别) 或 (None, None)。

    provider：农历来源，缺省用模块级的 `_LUNAR`。薄壳 `2.0.0/coursetable.py`
    会把自己模块里的 `_LUNAR` 传进来，这样测试替换 `coursetable._LUNAR` 依然有效。
    """
    solar = SOLAR_FESTIVALS.get((date.month, date.day))
    if solar:
        return solar, "solar"
    if lunar is not None:
        if lunar.leap:
            return None, None
        # 除夕：腊月最后一天 = 明天是正月初一
        lunar_fest = LUNAR_FESTIVALS.get((lunar.month, lunar.day))
        if lunar_fest:
            return lunar_fest, "lunar"
        source = provider if provider is not None else _LUNAR
        lunar_tomorrow = source.of(date + dt.timedelta(days=1))
        if lunar_tomorrow is not None and lunar.month == 12 and \
                lunar_tomorrow.month == 1 and lunar_tomorrow.day == 1:
            return "除夕", "lunar"
    return None, None


# ---------------------------------------------------------------------------
# 节假日 / 调休日历
# ---------------------------------------------------------------------------
class CalendarError(ValueError):
    pass


class Calendar(object):
    """节假日与调休规则。

    数据文件 `data/calendar.json`：

        {
          "holidays": [
            {"date": "2026-10-01", "name": "国庆节", "days": 7},
            {"date": "2027-01-01", "name": "元旦", "days": 1}
          ],
          "makeups": [
            {"date": "2026-10-10", "name": "国庆调休", "follow": 4}
          ],
          "rules": [
            {"name": "国庆节", "month": 10, "day": 1, "days": 7},
            {"name": "清明节", "term": "清明", "days": 1},
            {"name": "中秋节", "lunar": [8, 15], "days": 1},
            {"name": "劳动节", "month": 5, "day": 1, "days": 5}
          ]
        }

    * `holidays`：具体日期的放假（含连续 days 天）
    * `makeups`：调休上课日；`follow` = 按星期几上课（1=周一 … 7=周日），
      不写就用当天自己的星期
    * `rules`：每年重复的规则，支持 `month/day`（公历）、`term`（节气，如清明）、
      `lunar [月, 日]`（农历，如中秋）
    """

    def __init__(self, holidays=None, makeups=None, rules=None, source=""):
        self.holidays = holidays or []          # [(date, name)]
        self.makeups = makeups or []            # [(date, name, follow)]
        self.rules = rules or []                # [(name, matcher)]
        self.source = source
        self._cache = {}

    @classmethod
    def load(cls, path=None):
        path = path or CALENDAR_PATH
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            return cls(source=path)
        except Exception as exc:
            raise CalendarError("节假日文件不是合法 JSON：%s" % exc)
        return cls.from_dict(data, source=path)

    @classmethod
    def from_dict(cls, data, source=""):
        if not isinstance(data, dict):
            raise CalendarError("节假日文件根节点必须是对象")
        holidays = []
        for idx, item in enumerate(data.get("holidays") or []):
            where = "holidays[%d]" % idx
            if not isinstance(item, dict):
                raise CalendarError("%s 必须是对象" % where)
            try:
                start = dt.date.fromisoformat(str(item.get("date")))
            except Exception:
                raise CalendarError("%s.date 不是合法日期（YYYY-MM-DD）" % where)
            try:
                days = max(1, int(item.get("days") or 1))
            except Exception:
                raise CalendarError("%s.days 必须是正整数" % where)
            name = str(item.get("name") or "放假")[:40]
            for k in range(days):
                holidays.append((start + dt.timedelta(days=k), name))
        makeups = []
        for idx, item in enumerate(data.get("makeups") or []):
            where = "makeups[%d]" % idx
            if not isinstance(item, dict):
                raise CalendarError("%s 必须是对象" % where)
            try:
                day = dt.date.fromisoformat(str(item.get("date")))
            except Exception:
                raise CalendarError("%s.date 不是合法日期（YYYY-MM-DD）" % where)
            follow = item.get("follow")
            if follow is not None:
                try:
                    follow = int(follow)
                except Exception:
                    raise CalendarError("%s.follow 必须是 1–7" % where)
                if not 1 <= follow <= 7:
                    raise CalendarError("%s.follow 必须在 1–7" % where)
            makeups.append((day, str(item.get("name") or "调休上课")[:40], follow))
        rules = []
        for idx, item in enumerate(data.get("rules") or []):
            where = "rules[%d]" % idx
            if not isinstance(item, dict):
                raise CalendarError("%s 必须是对象" % where)
            name = str(item.get("name") or "").strip()
            if not name:
                raise CalendarError("%s 缺少 name" % where)
            try:
                days = max(1, int(item.get("days") or 1))
            except Exception:
                raise CalendarError("%s.days 必须是正整数" % where)
            matcher = {"days": days}
            if item.get("term"):
                matcher["term"] = str(item["term"])[:10]
            elif item.get("lunar") is not None:
                lunar = item["lunar"]
                if not (isinstance(lunar, (list, tuple)) and len(lunar) == 2):
                    raise CalendarError("%s.lunar 必须是 [月, 日]" % where)
                matcher["lunar"] = (int(lunar[0]), int(lunar[1]))
            else:
                try:
                    matcher["month"] = int(item.get("month"))
                    matcher["day"] = int(item.get("day"))
                except Exception:
                    raise CalendarError("%s 需要 month/day、term 或 lunar" % where)
                if not (1 <= matcher["month"] <= 12 and 1 <= matcher["day"] <= 31):
                    raise CalendarError("%s 的 month/day 超出范围" % where)
            rules.append((name, matcher))
        return cls(holidays=holidays, makeups=makeups, rules=rules, source=source)

    # -- 查询 ---------------------------------------------------------
    def _rule_hit(self, date, matcher):
        """规则是否命中某天（含 days 连续天数）。"""
        if "term" in matcher:
            if solar_term_on(date) != matcher["term"]:
                return False
            return True
        if "lunar" in matcher:
            for k in range(matcher.get("days", 1)):
                lunar = _LUNAR.of(date - dt.timedelta(days=k))
                if lunar is None or lunar.leap:
                    continue
                if (lunar.month, lunar.day) == matcher["lunar"]:
                    return True
            return False
        try:
            start = dt.date(date.year, matcher["month"], matcher["day"])
        except ValueError:
            return False              # 2 月 29 日等不存在的日期
        for k in range(matcher.get("days", 1)):
            if date == start + dt.timedelta(days=k):
                return True
        return False

    def holiday_on(self, date):
        """当天是否放假；返回节日名或空串。"""
        key = ("h", date)
        if key in self._cache:
            return self._cache[key]
        name = ""
        for day, label in self.holidays:
            if day == date:
                name = label
                break
        if not name:
            for label, matcher in self.rules:
                if self._rule_hit(date, matcher):
                    name = label
                    break
        self._cache[key] = name
        return name

    def makeup_on(self, date):
        """当天是否调休上课；返回 {"name", "follow"} 或 None。"""
        for day, name, follow in self.makeups:
            if day == date:
                return {"name": name, "follow": follow}
        return None

    def label(self, date):
        """页面/悬浮窗上显示的一行标记：放假 / 调休 / 空。"""
        name = self.holiday_on(date)
        if name:
            return "%s（放假）" % name
        mk = self.makeup_on(date)
        if mk:
            if mk.get("follow"):
                return "%s（按周%s上课）" % (
                    mk["name"], ("一二三四五六日"[mk["follow"] - 1]))
            return "%s（上课）" % mk["name"]
        return ""

    def effective_day(self, date):
        """当天实际按星期几的课表上课（调休时用 follow）。"""
        mk = self.makeup_on(date)
        if mk and mk.get("follow"):
            return mk["follow"]
        return date.isoweekday()


def load_calendar(path=None):
    """读日历；文件不存在时返回空日历（不影响课程表使用）。"""
    try:
        return Calendar.load(path)
    except CalendarError:
        raise
    except Exception:
        return Calendar()


# ---------------------------------------------------------------------------
# 课程表数据
# ---------------------------------------------------------------------------
class ScheduleError(ValueError):
    pass


def parse_weeks(spec, total_weeks=30):
    """解析周次规格，返回周号集合。

    支持："1-16"、"1-8,10-16"、"1-16单"、"1-16双"、"单"/"双"、"odd"/"even"、
    以及空串（= 全周）。
    """
    text = str(spec or "").strip().lower()
    if not text or text in ("all", "*", "全部"):
        return set(range(1, total_weeks + 1))
    even_only = False
    odd_only = False
    if text.endswith("单") or text.endswith("odd"):
        odd_only = True
        text = re.sub(r"(单|odd)$", "", text).strip(" ,，")
    elif text.endswith("双") or text.endswith("even"):
        even_only = True
        text = re.sub(r"(双|even)$", "", text).strip(" ,，")
    if not text:
        weeks = set(range(1, total_weeks + 1))
    else:
        weeks = set()
        for part in re.split(r"[,，、\s]+", text):
            if not part:
                continue
            m = re.match(r"^(\d+)\s*-\s*(\d+)$", part)
            if m:
                a, b = int(m.group(1)), int(m.group(2))
                if a > b:
                    a, b = b, a
                weeks.update(range(a, b + 1))
                continue
            if part.isdigit():
                weeks.add(int(part))
                continue
            raise ScheduleError("无法识别的周次：%s" % part)
    limit = max(int(total_weeks or 30), max(weeks) if weeks else 1)
    weeks = {w for w in weeks if 1 <= w <= limit}
    if odd_only:
        weeks = {w for w in weeks if w % 2 == 1}
    if even_only:
        weeks = {w for w in weeks if w % 2 == 0}
    return weeks


def _minutes(hhmm):
    m = re.match(r"^(\d{1,2}):(\d{2})$", str(hhmm or "").strip())
    if not m:
        raise ScheduleError("时间格式应为 HH:MM：%r" % hhmm)
    h, mi = int(m.group(1)), int(m.group(2))
    if not (0 <= h < 24 and 0 <= mi < 60):
        raise ScheduleError("时间超出范围：%r" % hhmm)
    return h * 60 + mi


def format_remaining(seconds):
    """把剩余秒数说成人话：还剩 23 分钟 / 还剩 40 秒 / 还剩 1 小时 05 分。"""
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return "还剩 %d 秒" % sec
    minutes = sec // 60
    if minutes < 60:
        return "还剩 %d 分钟" % minutes
    return "还剩 %d 小时 %02d 分" % (minutes // 60, minutes % 60)


def format_countdown(seconds):
    """倒计时：12:34（不足 1 小时）、1:02:03（不足 1 天）、1 天 00:21（更久）。"""
    sec = max(0, int(round(seconds)))
    days, rem = divmod(sec, 86400)
    if days:
        hours, rem = divmod(rem, 3600)
        minutes = rem // 60
        return "%d 天 %02d:%02d" % (days, hours, minutes)
    hours, rem = divmod(rem, 3600)
    minutes, ss = divmod(rem, 60)
    if hours:
        return "%d:%02d:%02d" % (hours, minutes, ss)
    return "%02d:%02d" % (minutes, ss)


class Course(object):
    def __init__(self, name, room, teacher, day, periods, weeks, start, end, raw=None):
        self.name = name
        self.room = room
        self.teacher = teacher
        self.day = day
        self.periods = periods
        self.weeks = weeks
        self.start = start          # 分钟数
        self.end = end
        self.raw = raw or {}

    @property
    def start_text(self):
        return "%02d:%02d" % divmod(self.start, 60)

    @property
    def end_text(self):
        return "%02d:%02d" % divmod(self.end, 60)

    def __repr__(self):
        return "Course(%s %s-%s)" % (self.name, self.start_text, self.end_text)


def _build_course(item, periods, total, where):
    """把一条课程 JSON 变成 Course；where 用于报错定位（courses[3] / 调课 等）。"""
    if not isinstance(item, dict):
        raise ScheduleError("%s 必须是对象" % where)
    name = str(item.get("name") or "").strip()
    if not name:
        raise ScheduleError("%s 缺少 name" % where)
    try:
        day = int(item.get("day") or 1)
    except Exception:
        raise ScheduleError("%s 的 day 必须是 1–7" % where)
    if not 1 <= day <= 7:
        raise ScheduleError("%s 的 day 必须在 1–7" % where)
    plist = item.get("periods") or []
    if isinstance(plist, int):
        plist = [plist]
    nums = []
    for p in plist:
        try:
            nums.append(int(p))
        except Exception:
            raise ScheduleError("%s 的 periods 必须是节次号数组" % where)
    if not nums:
        if item.get("start") and item.get("end"):
            st, en = _minutes(item["start"]), _minutes(item["end"])
        else:
            raise ScheduleError("%s 既没给 periods 也没给 start/end" % where)
        periods_used = []
    else:
        miss = [n for n in nums if n not in periods]
        if miss:
            raise ScheduleError("%s 引用了未定义的节次：%s" % (where, miss))
        st = min(periods[n][0] for n in nums)
        en = max(periods[n][1] for n in nums)
        periods_used = nums
    weeks = parse_weeks(item.get("weeks"), total)
    return Course(name, str(item.get("room") or ""), str(item.get("teacher") or ""),
                  day, periods_used, weeks, st, en, item)


class Schedule(object):
    """课程表：学期起始周 + 节次时间 + 课程列表 + 临时调课/停课 + 节假日日历。"""

    def __init__(self, term=None, periods=None, courses=None, source="",
                 exceptions=None, calendar=None):
        self.term = term or {}
        self.periods = periods or {}
        self.courses = courses or []
        self.source = source
        self.exceptions = exceptions or {}
        self.calendar = calendar

    # -- 载入 ---------------------------------------------------------
    @classmethod
    def load(cls, path=None, calendar=None):
        path = path or SCHEDULE_PATH
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            raise ScheduleError("找不到课程表文件：%s" % path)
        except Exception as exc:
            raise ScheduleError("课程表不是合法 JSON：%s" % exc)
        if calendar is None:
            calendar = load_calendar()
        return cls.from_dict(data, source=path, calendar=calendar)

    @classmethod
    def from_dict(cls, data, source="", calendar=None):
        if not isinstance(data, dict):
            raise ScheduleError("课程表根节点必须是对象")
        term = data.get("term") or {}
        start = term.get("start")
        if start:
            try:
                term["start_date"] = dt.date.fromisoformat(str(start))
            except Exception:
                raise ScheduleError("term.start 不是合法日期（YYYY-MM-DD）：%r" % start)
        total = int(term.get("weeks") or 20)

        periods = {}
        for item in data.get("periods") or []:
            if not isinstance(item, dict):
                raise ScheduleError("periods 里的元素必须是对象")
            try:
                no = int(item.get("no"))
            except Exception:
                raise ScheduleError("节次缺少 no 字段")
            periods[no] = (_minutes(item.get("start")), _minutes(item.get("end")))

        courses = [
            _build_course(item, periods, total, "courses[%d]" % idx)
            for idx, item in enumerate(data.get("courses") or [])
        ]

        exceptions = {}
        for idx, item in enumerate(data.get("exceptions") or []):
            where = "exceptions[%d]" % idx
            if not isinstance(item, dict):
                raise ScheduleError("%s 必须是对象" % where)
            try:
                day = dt.date.fromisoformat(str(item.get("date")))
            except Exception:
                raise ScheduleError("%s.date 不是合法日期（YYYY-MM-DD）" % where)
            entry = {"off": bool(item.get("off")), "note": str(item.get("note") or ""),
                     "courses": None}
            raw = item.get("courses")
            if raw is not None:
                if not isinstance(raw, list):
                    raise ScheduleError("%s.courses 必须是数组" % where)
                built = [_build_course(c, periods, total, "%s.courses[%d]" % (where, j))
                         for j, c in enumerate(raw)]
                entry["courses"] = sorted(built, key=lambda c: (c.start, c.name))
            exceptions[day] = entry

        courses.sort(key=lambda c: (c.day, c.start, c.name))
        return cls(term=term, periods=periods, courses=courses, source=source,
                   exceptions=exceptions, calendar=calendar)

    # -- 查询 ---------------------------------------------------------
    def week_of(self, date):
        """返回该日期在学期里的周号（1 起）；没有学期起始日则返回 None。"""
        start = self.term.get("start_date")
        if not start:
            return None
        # 周一为起点：把起始日对齐到当周周一
        aligned = start - dt.timedelta(days=start.weekday())
        delta = (date - aligned).days
        if delta < 0:
            return 0
        return delta // 7 + 1

    def courses_on(self, date):
        """按星期与周次筛出的课（**不含**临时调课/停课，供内部与调试用）。"""
        return self._courses_on_day(date, date.isoweekday())

    def _courses_on_day(self, date, weekday):
        """按指定星期几（1–7）筛课；调休上课时用它把周末当周一/周五用。"""
        week = self.week_of(date)
        out = []
        if week is not None and week < 1:
            return []                 # 学期还没开始
        for c in self.courses:
            if c.day != weekday:
                continue
            if week is not None and week not in c.weeks:
                continue
            out.append(c)
        out.sort(key=lambda c: (c.start, c.name))
        return out

    def day_courses(self, date):
        """当天实际要上的课：应用节假日/调休 + exceptions（停课 / 调课）后排序。"""
        if self.calendar is not None:
            if self.calendar.holiday_on(date):
                return []
            makeup = self.calendar.makeup_on(date)
            if makeup is not None:
                follow = makeup.get("follow") or date.isoweekday()
                base = self._courses_on_day(date, follow)
                ex = self.exceptions.get(date)
                if ex and ex.get("courses") is not None:
                    return list(ex["courses"])
                if ex and ex.get("off"):
                    return []
                return base
        ex = self.exceptions.get(date)
        if ex:
            if ex.get("off"):
                return []
            if ex.get("courses") is not None:
                return list(ex["courses"])
        return self.courses_on(date)

    def next_course_after(self, date, now_min, days=7):
        """从 (date, now_min) 之后找下一节课，返回 (course, 相差天数)。"""
        for k in range(0, days + 1):
            d = date + dt.timedelta(days=k)
            for c in self.day_courses(d):
                if k == 0 and c.start <= now_min:
                    continue
                return c, k
        return None, None

    def phase(self, now=None):
        """把"此刻"算成一组可直接画图的状态。

        返回 dict：
            state        in_class / break / before_school / after_school / no_course
            courses      今天的课（已应用调课）
            current      正在上的课（没有则 None）
            next         今天接下来的第一节（没有则 None）
            prev         今天刚上完的最后一节（用于算课间进度）
            target       该展示的课（当前课，或下一节课）
            days_ahead   target 距今几天（0=今天，1=明天…）
            remain_sec   距离 target 结束 / 开始 的秒数
            progress     0..1（当前课进度，或课间/倒计时的填充比例）
            week         教学周
            label        状态文案
        """
        now = now or dt.datetime.now()
        date = now.date()
        sec_day = now.hour * 3600 + now.minute * 60 + now.second
        min_day = sec_day / 60.0
        courses = self.day_courses(date)

        current = upcoming = prev = None
        for c in courses:
            if c.start <= min_day < c.end:
                current = c
            elif c.start > min_day and upcoming is None:
                upcoming = c
            if c.end <= min_day:
                prev = c

        out = {"now": now, "date": date, "courses": courses, "week": self.week_of(date),
               "current": current, "next": upcoming, "prev": prev,
               "state": "", "label": "", "target": None, "days_ahead": 0,
               "remain_sec": 0, "progress": None}

        if current is not None:
            total = max(1, current.end - current.start) * 60.0
            out.update(state="in_class", label="正在上课", target=current,
                       remain_sec=max(0, current.end * 60 - sec_day),
                       progress=max(0.0, min(1.0, (sec_day - current.start * 60) / total)))
            return out

        if upcoming is not None:
            out.update(state="break" if prev is not None else "before_school",
                       label="课间休息" if prev is not None else "还没上课",
                       target=upcoming,
                       remain_sec=max(0, upcoming.start * 60 - sec_day))
            if prev is not None:
                span = max(1, upcoming.start - prev.end) * 60.0
                out["progress"] = max(0.0, min(1.0, 1.0 - out["remain_sec"] / span))
            return out

        nxt, days = self.next_course_after(date, min_day)
        out.update(state="after_school" if courses else "no_course",
                   label="今天的课上完了" if courses else "今天没有课",
                   target=nxt, days_ahead=days or 0)
        if nxt is not None:
            target_dt = dt.datetime.combine(
                date + dt.timedelta(days=days),
                dt.time(nxt.start // 60, nxt.start % 60))
            out["remain_sec"] = max(0.0, (target_dt - now).total_seconds())
        return out


# ---------------------------------------------------------------------------
# 示例课程表（首次运行写盘）
# ---------------------------------------------------------------------------
def demo_schedule():
    return {
        "term": {"name": "2026 秋季学期", "start": _recent_monday(), "weeks": 20},
        "periods": [
            {"no": 1, "start": "08:00", "end": "08:45"},
            {"no": 2, "start": "08:55", "end": "09:40"},
            {"no": 3, "start": "10:00", "end": "10:45"},
            {"no": 4, "start": "10:55", "end": "11:40"},
            {"no": 5, "start": "14:00", "end": "14:45"},
            {"no": 6, "start": "14:55", "end": "15:40"},
            {"no": 7, "start": "16:00", "end": "16:45"},
            {"no": 8, "start": "16:55", "end": "17:40"},
        ],
        "courses": [
            {"name": "高等数学", "teacher": "王老师", "room": "301", "day": 1, "periods": [1, 2]},
            {"name": "大学英语", "teacher": "李老师", "room": "205", "day": 1, "periods": [3, 4]},
            {"name": "程序设计", "teacher": "张老师", "room": "机房A", "day": 1, "periods": [5, 6]},
            {"name": "线性代数", "teacher": "赵老师", "room": "302", "day": 2, "periods": [1, 2]},
            {"name": "体育", "teacher": "刘老师", "room": "操场", "day": 2, "periods": [7, 8]},
            {"name": "数据结构", "teacher": "陈老师", "room": "机房B", "day": 3, "periods": [3, 4]},
            {"name": "毛概", "teacher": "孙老师", "room": "101", "day": 3, "periods": [5, 6]},
            {"name": "操作系统", "teacher": "周老师", "room": "303", "day": 4, "periods": [1, 2]},
            {"name": "大学物理", "teacher": "吴老师", "room": "205", "day": 4, "periods": [5, 6]},
            {"name": "英语听力", "teacher": "李老师", "room": "语音室", "day": 5,
             "periods": [1, 2], "weeks": "1-16单"},
            {"name": "班会", "teacher": "王老师", "room": "301", "day": 5, "periods": [7],
             "weeks": "1-16双"},
        ],
        # 临时停课 / 调课（格式见 2.0.0/COURSETABLE.md）：
        # [{"date": "2026-12-01", "off": true, "note": "校运会"},
        #  {"date": "2026-12-02", "courses": [
        #      {"name": "调课·数学", "start": "08:00", "end": "09:40", "room": "301"}]}]
        "exceptions": [],
    }


def _recent_monday():
    today = dt.date.today()
    monday = today - dt.timedelta(days=today.weekday())
    # 往前推几周，让示例里"当前周"看起来自然
    return (monday - dt.timedelta(days=7 * 5)).isoformat()


def ensure_data_files():
    os.makedirs(DATA_DIR, exist_ok=True)
    if not os.path.isfile(SCHEDULE_PATH):
        with open(SCHEDULE_PATH, "w", encoding="utf-8") as f:
            json.dump(demo_schedule(), f, ensure_ascii=False, indent=2)
    return SCHEDULE_PATH


# ---------------------------------------------------------------------------
# 多档案课程表：data/schedule.json 是"默认"，data/schedules/<名字>.json 是其他
# ---------------------------------------------------------------------------
PROFILE_RE = re.compile(r"^[A-Za-z0-9_\-\u4e00-\u9fa5]{1,32}$")


def profile_path(name):
    """档案名 → 文件路径。空名字 = 默认的 schedule.json。"""
    name = str(name or "").strip()
    if not name:
        return SCHEDULE_PATH
    if not PROFILE_RE.match(name):
        raise ScheduleError("档案名只能用中文、字母、数字、下划线或短横线（1–32 字）")
    return os.path.join(SCHEDULES_DIR, name + ".json")


def list_profiles():
    """返回 [{"id","name","path","exists"}]，第一个永远是默认档案。"""
    out = [{"id": "", "name": "默认（schedule.json）",
            "path": SCHEDULE_PATH, "exists": os.path.isfile(SCHEDULE_PATH)}]
    try:
        names = sorted(os.listdir(SCHEDULES_DIR))
    except OSError:
        names = []
    for name in names:
        if not name.lower().endswith(".json"):
            continue
        pid = name[:-5]
        if not PROFILE_RE.match(pid):
            continue
        path = os.path.join(SCHEDULES_DIR, name)
        out.append({"id": pid, "name": pid, "path": path, "exists": True})
    return out


def load_profile(name, calendar=None):
    """按档案名载入课程表；档案不存在时退回默认档案。"""
    path = profile_path(name)
    if not os.path.isfile(path):
        path = SCHEDULE_PATH
    if calendar is None:
        calendar = load_calendar()
    return Schedule.load(path, calendar=calendar)



# ---------------------------------------------------------------------------
# 主题配色（跟随主程序的 data/config.json → theme）
# ---------------------------------------------------------------------------
PALETTES = {
    "": dict(bg="#ffffff", fg="#16213a", muted="#6b7a90", accent="#2563eb",
             line="#e4e9f1", row="#f8fafc", glow="#dbeafe"),
    "light": dict(bg="#ffffff", fg="#16213a", muted="#6b7a90", accent="#2563eb",
                  line="#e4e9f1", row="#f8fafc", glow="#dbeafe"),
    "dark": dict(bg="#111827", fg="#f3f4f6", muted="#9ca3af", accent="#60a5fa",
                 line="#374151", row="#1f2937", glow="#1e3a8a"),
    "office-light": dict(bg="#ffffff", fg="#16213a", muted="#6b7a90", accent="#2563eb",
                         line="#e4e9f1", row="#f8fafc", glow="#dbeafe"),
    "fur-restrained": dict(bg="#131a27", fg="#e8edf9", muted="#93a1bb", accent="#f0b45f",
                           line="#2a3346", row="#1b2434", glow="#3a2f1a"),
    "poolside": dict(bg="#08202f", fg="#eaf6ff", muted="#9dc4d8", accent="#22d3ee",
                     line="#123a4f", row="#0d2a3b", glow="#0e4256"),
    "nightpack": dict(bg="#201410", fg="#f8ece5", muted="#bfa294", accent="#f59e0b",
                      line="#3a2620", row="#2a1a14", glow="#3d2a14"),
    "bloomcat": dict(bg="#fffdfb", fg="#33283f", muted="#7c6f86", accent="#3b82f6",
                     line="#f0e7ef", row="#f7f4ff", glow="#e8efff"),
    "cinnabar": dict(bg="#fffaf4", fg="#2b1c16", muted="#6a5243", accent="#b02a1b",
                     line="#ecdccc", row="#faf2e7", glow="#fdece5"),
    "midnight-rose": dict(bg="#160e18", fg="#fdeef6", muted="#c4a3b4", accent="#f472b6",
                          line="#3a2234", row="#211422", glow="#4a2038"),
}

PALETTE_MODES = ("跟随主程序", "浅色", "深色", "自定义")
PALETTE_KEYS = ("bg", "fg", "muted", "accent", "line", "row", "glow")


def _hex_lum(value):
    """#rgb/#rrggbb 的相对亮度；不是合法 hex 时返回 None。"""
    h = str(value or "").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    if len(h) != 6:
        return None
    try:
        parts = [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]
    except ValueError:
        return None
    lin = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def _accent_text(accent):
    """"主色"色块（背景是 palette.accent，不随主题主按钮走）上的文字色。
    不能用 var(--on-primary)：bloomcat 的 accent #3b82f6 配白字只有 3.68。
    这里在白/深墨之间选对比度更高的一个，自定义 accent 也适用。
    """
    l = _hex_lum(accent)
    if l is None:
        return "#ffffff"
    white = 1.05 / (l + 0.05)
    dark = (l + 0.05) / (0.0098 + 0.05)     # #111827 的相对亮度约 0.0098
    return "#ffffff" if white >= dark else "#111827"


def current_palette(settings=None):
    """取一套颜色。

    优先级：设置里的界面配色（浅色/深色/自定义）→ 主程序当前主题 → 浅色默认。
    """
    s = merge_settings(settings)
    mode = s.get("palette") or "跟随主程序"
    if mode == "浅色":
        out = dict(PALETTES["light"])
        out["accent_fg"] = _accent_text(out["accent"])
        return out
    if mode == "深色":
        out = dict(PALETTES["dark"])
        out["accent_fg"] = _accent_text(out["accent"])
        return out
    if mode == "自定义":
        base = dict(PALETTES["light"])
        for key in PALETTE_KEYS:
            value = str(s.get("custom_" + key) or "").strip()
            if re.match(r"^#[0-9a-fA-F]{3,8}$", value):
                base[key] = value
        base["accent_fg"] = _accent_text(base["accent"])
        return base
    name = ""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            name = str(json.load(f).get("theme") or "")
    except Exception:
        name = ""
    out = dict(PALETTES.get(name) or PALETTES[""])
    out["accent_fg"] = _accent_text(out["accent"])
    return out


# ---------------------------------------------------------------------------
# 设置默认值（plugin.json 的 settings schema 里也写了一份；这里再写一遍是为了
# 让"窗口脚本单独跑"时不依赖插件系统）
# ---------------------------------------------------------------------------
#: 状态区显示什么
STATUS_MODES = ("自动切换", "本节剩余", "课间倒计时")
#: 窗口初始位置
WINDOW_CORNERS = ("右上角", "左上角", "右下角", "左下角", "记住上次位置")

DEFAULT_SETTINGS = {
    "show_lunar": True,
    "show_solar_term": True,
    "show_calendar": True,
    "show_mode": "自动切换",
    "show_widget": True,
    "compact": False,
    "refresh_sec": 1,
    "window_corner": "右上角",
    "window_alpha": 95,
    "window_topmost": True,
    # 多档案：空 = 默认的 data/schedule.json；其他值 = data/schedules/<名字>.json
    "profile": "",
    # 配色：跟随主程序 / 浅色 / 深色 / 自定义
    "palette": "跟随主程序",
    "custom_bg": "#ffffff",
    "custom_fg": "#16213a",
    "custom_muted": "#6b7a90",
    "custom_accent": "#2563eb",
    "custom_line": "#e4e9f1",
    "custom_row": "#f8fafc",
    "custom_glow": "#dbeafe",
}


def merge_settings(settings=None):
    """把插件设置（可能缺键、类型不对）并到默认值上，返回值都是"安全"类型。"""
    out = dict(DEFAULT_SETTINGS)
    if not isinstance(settings, dict):
        return out
    for key, default in DEFAULT_SETTINGS.items():
        if key not in settings or settings[key] is None:
            continue
        value = settings[key]
        try:
            if isinstance(default, bool):
                out[key] = bool(value)
            elif isinstance(default, int):
                out[key] = int(value)
            elif isinstance(default, str):
                out[key] = str(value)
            else:
                out[key] = value
        except (TypeError, ValueError):
            continue
    if out["show_mode"] not in STATUS_MODES:
        out["show_mode"] = DEFAULT_SETTINGS["show_mode"]
    if out["window_corner"] not in WINDOW_CORNERS:
        out["window_corner"] = DEFAULT_SETTINGS["window_corner"]
    if out["palette"] not in PALETTE_MODES:
        out["palette"] = DEFAULT_SETTINGS["palette"]
    out["refresh_sec"] = max(1, min(60, out["refresh_sec"]))
    out["window_alpha"] = max(40, min(100, out["window_alpha"]))
    return out


def load_settings(path):
    """读设置 JSON（插件 settings.json 就是这个形状）；读不到返回默认值。"""
    if not path:
        return dict(DEFAULT_SETTINGS)
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return dict(DEFAULT_SETTINGS)
    return merge_settings(data if isinstance(data, dict) else {})


def load_prefs(path=None):
    """窗口偏好（位置/透明度）：`data/coursetable.json` 或插件私有 window.json。"""
    path = path or PREFS_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_prefs(data, path=None):
    """写窗口偏好；失败就算了（记不住窗口位置不影响使用）。"""
    path = path or PREFS_PATH
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        return True
    except Exception:
        return False


# ---------------------------------------------------------------------------
# 文案（卡片 / 页面 / 悬浮窗共用一套话术）
# ---------------------------------------------------------------------------
def status_texts(ph, settings=None):
    """状态块的四个字段：(标题, 副标题, 剩余文案, 右侧小字)。

    悬浮窗、主页卡片、插件页面都用这里的结果，保证三处显示一致。
    """
    s = merge_settings(settings)
    state = ph.get("state") or ""
    target = ph.get("target")
    title, sub, remain, right = "", "", "", ""

    def when_text(days):
        return {0: "今天", 1: "明天"}.get(days, "%d 天后" % days)

    if state == "in_class" and target is not None:
        title = target.name
        sub = "%s - %s" % (target.start_text, target.end_text)
        extra = " · ".join(x for x in (target.room, target.teacher) if x)
        if extra:
            sub += "  ·  " + extra
        remain = format_remaining(ph.get("remain_sec") or 0)
        right = "%d%%" % int(round((ph.get("progress") or 0) * 100))
    elif state in ("break", "before_school") and target is not None:
        title = target.name
        sub = "%s %s 开始" % (when_text(ph.get("days_ahead") or 0), target.start_text)
        if target.room:
            sub += "  ·  " + target.room
        remain = "还有 " + format_countdown(ph.get("remain_sec") or 0)
        prev = ph.get("prev")
        if state == "break" and prev is not None:
            right = "课间 %d 分钟" % max(1, int(round(target.start - prev.end)))
        else:
            right = "%s 上课" % target.start_text
    elif target is not None:
        title = target.name
        sub = " · ".join(x for x in (target.room, target.teacher) if x)
        if not sub and ph.get("week"):
            sub = "第 %d 周" % ph["week"]
        remain = "还有 " + format_countdown(ph.get("remain_sec") or 0)
        right = "%s %s" % (when_text(ph.get("days_ahead") or 0), target.start_text)
    else:
        title = "今天没有课 ✦"

    # 「显示内容」设置：只留本节剩余 / 只留课间倒计时
    if remain and target is not None:
        mode = str(s.get("show_mode") or "")
        if mode == "本节剩余":
            remain = format_remaining(ph.get("remain_sec") or 0)
        elif mode == "课间倒计时":
            remain = format_countdown(ph.get("remain_sec") or 0)
    return title, sub, remain, right


def next_hint(schedule, ph):
    """底部那行「下一节 / 再下一节」：不能把状态块已经显示的课再说一遍。"""
    date = ph["date"]
    if ph.get("state") == "in_class":
        nxt = ph.get("next")
        if nxt is None:
            return "今天没有更多课了"
        return "下一节  %s  %s%s" % (nxt.start_text, nxt.name,
                                   ("  " + nxt.room) if nxt.room else "")
    target = ph.get("target")
    if target is None:
        return ""
    days_ahead = ph.get("days_ahead") or 0
    base = date + dt.timedelta(days=days_ahead)
    nxt, days = schedule.next_course_after(base, target.start)
    if nxt is None:
        return ""
    days += days_ahead
    when = "今天" if days == 0 else ("明天" if days == 1 else "%d 天后" % days)
    return "再下一节  %s %s  %s%s" % (when, nxt.start_text, nxt.name,
                                  ("  " + nxt.room) if nxt.room else "")


def lunar_line(date, settings=None, provider=None):
    """「农历… · 节气 · 节日」这一行（按设置取舍），返回 (文字, LunarDate 或 None)。"""
    s = merge_settings(settings)
    source = provider if provider is not None else _LUNAR
    lunar = None
    bits = []
    if s.get("show_lunar"):
        try:
            lunar = source.of(date)
        except Exception:
            lunar = None
        if lunar is not None:
            bits.append("农历" + lunar.text(with_ganzhi=False))
    if s.get("show_solar_term"):
        term = solar_term_on(date)
        if term:
            bits.append(term)
        fest, _kind = festival_on(date, lunar, provider=source)
        if fest and fest != term:
            bits.append(fest)
    return " · ".join(bits), lunar


def week_text(week):
    """教学周文案：第 3 周 / 未开学 / 未设置开学日期。"""
    if week is None:
        return "未设置开学日期"
    if week < 1:
        return "未开学"
    return "第 %d 周" % week


def build_snapshot(schedule, now=None, settings=None, provider=None):
    """把"此刻"整理成一屏可直接渲染的数据（卡片 / 页面 / 悬浮窗共用）。

    纯函数：只依赖传进来的 schedule / now / settings，农历来源可注入（单测免开
    子进程）。返回 dict，模板里按名字取即可。
    """
    now = now or dt.datetime.now()
    date = now.date()
    s = merge_settings(settings)
    ph = schedule.phase(now)
    title, sub, remain, right = status_texts(ph, s)
    lunar_text, lunar = lunar_line(date, s, provider=provider)

    courses = []
    sec_now = now.hour * 3600 + now.minute * 60 + now.second
    for course in ph.get("courses") or []:
        courses.append({
            "name": course.name,
            "room": course.room,
            "teacher": course.teacher,
            "start": course.start_text,
            "end": course.end_text,
            "is_now": course is ph.get("current"),
            "is_past": course.end * 60 <= sec_now,
        })
    progress = ph.get("progress")
    pct = None
    if progress is not None:
        pct = int(round(max(0.0, min(1.0, progress)) * 100))
    calendar_label = ""
    if s.get("show_calendar") and getattr(schedule, "calendar", None) is not None:
        try:
            calendar_label = schedule.calendar.label(date)
        except Exception:
            calendar_label = ""
    return {
        "ok": True,
        "now": now,
        "date": date,
        "today_text": "%d年%d月%d日 %s" % (date.year, date.month, date.day,
                                          WEEKDAYS[date.weekday()]),
        "clock_text": "%02d:%02d:%02d" % (now.hour, now.minute, now.second),
        "week": ph.get("week"),
        "week_text": week_text(ph.get("week")),
        "state": ph.get("state") or "",
        "state_label": ph.get("label") or "",
        "headline": title or "今天没有课 ✦",
        "subline": sub,
        "remain_text": remain,
        "right_text": right,
        "progress": progress,
        "progress_pct": pct,
        "courses": courses,
        "course_count": len(courses),
        "lunar_text": lunar_text,
        "lunar": lunar,
        "calendar_label": calendar_label,
        "footer_text": next_hint(schedule, ph),
        "mode": s["show_mode"],
        "settings": s,
    }


def fallback_snapshot(message="课程表还没准备好"):
    """课程表读不出来时给卡片/页面用的一份"空壳"数据，避免整页报错。"""
    return {
        "ok": False,
        "now": dt.datetime.now(),
        "date": dt.date.today(),
        "today_text": "",
        "clock_text": "",
        "week": None,
        "week_text": "",
        "state": "no_course",
        "state_label": "暂时没有课程表",
        "headline": "课程表还没准备好",
        "subline": "",
        "remain_text": "",
        "right_text": "",
        "progress": None,
        "progress_pct": None,
        "courses": [],
        "course_count": 0,
        "lunar_text": "",
        "lunar": None,
        "calendar_label": "",
        "footer_text": str(message or "")[:160],
        "mode": DEFAULT_SETTINGS["show_mode"],
        "settings": dict(DEFAULT_SETTINGS),
    }


def public_snapshot(snap):
    """转成能直接 jsonify 的 dict（去掉 datetime / LunarDate 对象）。"""
    snap = snap or {}
    out = {}
    for key, value in snap.items():
        if key in ("now", "date", "lunar"):
            continue
        if isinstance(value, dict):
            out[key] = dict(value)
        elif isinstance(value, (list, tuple)):
            out[key] = list(value)
        else:
            out[key] = value
    date = snap.get("date")
    now = snap.get("now")
    out["date_text"] = date.isoformat() if hasattr(date, "isoformat") else ""
    out["time_text"] = now.strftime("%H:%M:%S") if hasattr(now, "strftime") else ""
    return out
