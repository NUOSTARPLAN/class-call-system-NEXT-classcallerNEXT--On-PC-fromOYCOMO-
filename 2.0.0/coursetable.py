# -*- coding: utf-8 -*-
# 班级叫号器 · 课程表悬浮窗（独立模块）
# SPDX-License-Identifier: GPL-3.0-or-later
"""课程表桌面悬浮窗（独立模块，可单独拷到上游原版使用）

界面：
    2026年11月25日 星期三 · 农历十月十七 · 小雪
    21:03:50
    ─────────────────────────────
    今日课程                     第 13 周
    08:00-09:40  高等数学  301
    10:00-11:40  大学英语  205   ← 当前（进度条）
    14:00-15:40  程序设计  机房A

设计原则：
  * **不 import 本项目的 app.py**，只读 `data/` 里的两个 JSON，可以整个文件拷到
    上游原版（github-xiaoli/class-call-system）的 `2.0.0/` 目录下直接用；
  * 农历/干支走 Windows 自带的 .NET `ChineseLunisolarCalendar`（PowerShell 调用，
    结果按天缓存），拿不到就退回可选的 `lunardate` 包，再不行只显示公历；
  * 节气用 1900 基准 + 24 节气偏移表算，误差 ±1 天内；
  * 桌面窗口用 tkinter（Python 自带），无边框、置顶、圆角、可拖动、可调透明度。

用法：
    python coursetable.py            # 打开悬浮窗
    python coursetable.py --check    # 只打印今天的日期/课程解析结果（排查用）
    python coursetable.py --demo     # 用内置示例课程表预览

数据文件（首次运行自动生成示例）：
    data/schedule.json      课程表（格式见 README）
    data/coursetable.json   窗口位置/透明度等偏好
"""

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import threading
import time

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
DATA_DIR = os.path.join(ROOT_DIR, "data")
SCHEDULE_PATH = os.path.join(DATA_DIR, "schedule.json")
PREFS_PATH = os.path.join(DATA_DIR, "coursetable.json")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")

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
                lunar = LunarDate(ld.year, ld.month, ld.day, bool(getattr(ld, "isLeapMonth", False)))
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


def festival_on(date, lunar=None):
    """当天节日名（公历 / 农历都算）。返回 (名称, 类别) 或 (None, None)。"""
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
        lunar_tomorrow = _LUNAR.of(date + dt.timedelta(days=1))
        if lunar_tomorrow is not None and lunar.month == 12 and \
                lunar_tomorrow.month == 1 and lunar_tomorrow.day == 1:
            return "除夕", "lunar"
    return None, None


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
    """课程表：学期起始周 + 节次时间 + 课程列表 + 临时调课/停课。"""

    def __init__(self, term=None, periods=None, courses=None, source="",
                 exceptions=None):
        self.term = term or {}
        self.periods = periods or {}
        self.courses = courses or []
        self.source = source
        self.exceptions = exceptions or {}

    # -- 载入 ---------------------------------------------------------
    @classmethod
    def load(cls, path=SCHEDULE_PATH):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except FileNotFoundError:
            raise ScheduleError("找不到课程表文件：%s" % path)
        except Exception as exc:
            raise ScheduleError("课程表不是合法 JSON：%s" % exc)
        return cls.from_dict(data, source=path)

    @classmethod
    def from_dict(cls, data, source=""):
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
                   exceptions=exceptions)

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
        week = self.week_of(date)
        day = date.isoweekday()
        out = []
        if week is not None and week < 1:
            return []                 # 学期还没开始
        for c in self.courses:
            if c.day != day:
                continue
            if week is not None and week not in c.weeks:
                continue
            out.append(c)
        out.sort(key=lambda c: (c.start, c.name))
        return out

    def day_courses(self, date):
        """当天实际要上的课：应用 exceptions（停课 / 调课）后按时间排序。"""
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
            {"name": "英语听力", "teacher": "李老师", "room": "语音室", "day": 5, "periods": [1, 2], "weeks": "1-16单"},
            {"name": "班会", "teacher": "王老师", "room": "301", "day": 5, "periods": [7], "weeks": "1-16双"},
        ],
        # 临时停课 / 调课（格式见 COURSETABLE.md）：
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
# 主题配色（跟随主程序的 data/config.json → theme）
# ---------------------------------------------------------------------------
PALETTES = {
    "": dict(bg="#ffffff", fg="#16213a", muted="#6b7a90", accent="#2563eb",
             line="#e4e9f1", row="#f8fafc", glow="#dbeafe"),
    "office-light": dict(bg="#ffffff", fg="#16213a", muted="#6b7a90", accent="#2563eb",
                         line="#e4e9f1", row="#f8fafc", glow="#dbeafe"),
    "fur-restrained": dict(bg="#131a27", fg="#e8edf9", muted="#93a1bb", accent="#f0b45f",
                           line="#2a3346", row="#1b2434", glow="#3a2f1a"),
    "fur-full": dict(bg="#fffaf4", fg="#3f2e29", muted="#9d8378", accent="#ff7d57",
                     line="#ffe2d2", row="#fff4ec", glow="#ffe6d8"),
    "poolside": dict(bg="#08202f", fg="#eaf6ff", muted="#9dc4d8", accent="#22d3ee",
                     line="#123a4f", row="#0d2a3b", glow="#0e4256"),
    "nightpack": dict(bg="#201410", fg="#f8ece5", muted="#bfa294", accent="#f59e0b",
                      line="#3a2620", row="#2a1a14", glow="#3d2a14"),
    "bloomcat": dict(bg="#fffdfb", fg="#33283f", muted="#7c6f86", accent="#3b82f6",
                     line="#f0e7ef", row="#f7f4ff", glow="#e8efff"),
}


def current_palette():
    name = ""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            name = str(json.load(f).get("theme") or "")
    except Exception:
        name = ""
    return PALETTES.get(name) or PALETTES[""]


# ---------------------------------------------------------------------------
# 桌面悬浮窗（tkinter）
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
        from ctypes import wintypes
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


class FloatingBoard(object):
    """无边框、置顶、可拖动的课程表窗口。"""

    WIDTH = 430
    PAD = 18

    def __init__(self, schedule, palette, prefs, prefs_path=PREFS_PATH,
                 lunar=None):
        import tkinter as tk
        enable_dpi_awareness()
        self.tk = tk
        self.schedule = schedule
        self.palette = palette
        self.prefs = prefs
        self.prefs_path = prefs_path
        self.lunar = lunar if lunar is not None else _LUNAR
        self._drag = None
        self._last_sig = None
        self._path = schedule.source if os.path.isfile(schedule.source) else SCHEDULE_PATH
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
        self.root.attributes("-topmost", bool(prefs.get("topmost", True)))
        try:
            self.root.attributes("-alpha", float(prefs.get("alpha", 1.0)))
        except Exception:
            pass
        self.root.configure(bg=palette["bg"])
        self.canvas = tk.Canvas(self.root, width=self.WIDTH, height=height,
                                bg=palette["bg"], highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)

        self._apply_geometry(prefs)
        self._bind_events()
        self._build_menu()
        self.tick()

    # -- 窗口 ---------------------------------------------------------
    def _measure_height(self):
        """紧凑模式只留"日期 + 时钟 + 当前课/倒计时"；普通模式再列出今日课程。"""
        if self.prefs.get("compact"):
            return 212
        rows = max(1, min(len(self.schedule.day_courses(dt.date.today())), 8))
        return 264 + rows * 24

    def _apply_geometry(self, prefs):
        x, y = prefs.get("x"), prefs.get("y")
        w, h = self.WIDTH, self._measure_height()
        if x is None or y is None:
            sw = self.root.winfo_screenwidth()
            x, y = sw - w - 40, 60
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
        cur = float(self.prefs.get("alpha", 1.0))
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
        self._topmost_var = tk.BooleanVar(value=bool(self.prefs.get("topmost", True)))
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
        self._compact_var = tk.BooleanVar(value=bool(self.prefs.get("compact", False)))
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
            self.schedule = Schedule.load()
            self.palette = current_palette()
            self.root.configure(bg=self.palette["bg"])
            self.canvas.configure(bg=self.palette["bg"])
            self._last_sig = None
            self.tick()
        except ScheduleError as exc:
            self._draw_error(str(exc))

    def _open_data_dir(self):
        try:
            os.startfile(DATA_DIR)
        except Exception:
            pass

    def _save_prefs(self):
        try:
            self.root.update_idletasks()
            self.prefs["x"] = self.root.winfo_x()
            self.prefs["y"] = self.root.winfo_y()
            os.makedirs(os.path.dirname(self.prefs_path), exist_ok=True)
            with open(self.prefs_path, "w", encoding="utf-8") as f:
                json.dump(self.prefs, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    # -- 绘制 ---------------------------------------------------------
    def _sig(self):
        """签名：不变就不重绘，省 CPU。"""
        now = dt.datetime.now()
        try:
            mtime = os.path.getmtime(SCHEDULE_PATH)
        except OSError:
            mtime = 0
        return (now.year, now.month, now.day, now.hour, now.minute, now.second,
                mtime, self.palette.get("accent"))

    def tick(self):
        try:
            sig = self._sig()
            if sig != self._last_sig:
                self._last_sig = sig
                self._reload_if_changed()
                self._draw()
        except Exception as exc:      # 界面不能因为一次绘制失败就崩
            self._draw_error(str(exc))
        self.root.after(1000, self.tick)

    def _reload_if_changed(self):
        try:
            mtime = os.path.getmtime(self._path)
        except OSError:
            return
        if self._mtime != mtime:
            self._mtime = mtime
            try:
                self.schedule = Schedule.load(self._path)
            except ScheduleError:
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
        compact = bool(self.prefs.get("compact"))

        # 卡片底：顶部主色条 + 内侧描边
        c.create_rectangle(0, 0, w, 3, fill=p["accent"], outline="")
        for x1, y1, x2, y2 in ((1, 1, w - 1, 1), (1, h - 1, w - 1, h - 1),
                               (1, 1, 1, h - 1), (w - 1, 1, w - 1, h - 1)):
            c.create_line(x1, y1, x2, y2, fill=p["line"])

        # ---- 日期 / 农历 / 节气 / 节日 ----
        lunar = self.lunar.of(today)
        self._text(pad, 18, "%d年%d月%d日 %s" % (today.year, today.month, today.day,
                                                 WEEKDAYS[today.weekday()]),
                   size=11, color=p["fg"], bold=True)
        bits = []
        if lunar is not None:
            bits.append("农历" + lunar.text(with_ganzhi=False))
        term = solar_term_on(today)
        if term:
            bits.append(term)
        fest, _kind = festival_on(today, lunar)
        if fest and fest != term:
            bits.append(fest)
        if bits:
            self._text(pad, 36, " · ".join(bits), size=8.5, color=p["muted"])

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
        state = ph["state"]
        target = ph["target"]
        title, sub, remain, right = "", "", "", ""

        def meta_of(course, fields):
            return " · ".join(x for x in fields if x)

        if state == "in_class":
            title = target.name
            sub = "%s - %s" % (target.start_text, target.end_text)
            extra = meta_of(target, (target.room, target.teacher))
            if extra:
                sub += "  ·  " + extra
            remain = format_remaining(ph["remain_sec"])
            right = "%d%%" % int(round((ph["progress"] or 0) * 100))
        elif state in ("break", "before_school"):
            when = {0: "今天", 1: "明天"}.get(ph["days_ahead"],
                                              "%d 天后" % ph["days_ahead"])
            title = target.name
            sub = "%s %s 开始" % (when, target.start_text)
            extra = meta_of(target, (target.room,))
            if extra:
                sub += "  ·  " + extra
            remain = "还有 " + format_countdown(ph["remain_sec"])
            prev = ph["prev"]
            if state == "break" and prev is not None:
                right = "课间 %d 分钟" % max(1, int(round(target.start - prev.end)))
            else:
                right = "%s 上课" % target.start_text
        elif target is not None:
            when = {1: "明天"}.get(ph["days_ahead"], "今天") if ph["days_ahead"] <= 1 \
                else "%d 天后" % ph["days_ahead"]
            title = target.name
            sub = meta_of(target, (target.room, target.teacher)) or "第 %d 周" % ph["week"]
            remain = "还有 " + format_countdown(ph["remain_sec"])
            right = "%s %s" % (when, target.start_text)
        else:
            title = "今天没有课 ✦"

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
        """底部一行：再看一节。"""
        date = ph["date"]
        if ph["state"] == "in_class":
            nxt = ph["next"]
            if nxt is None:
                return "今天没有更多课了"
            return "下一节  %s  %s%s" % (nxt.start_text, nxt.name,
                                       ("  " + nxt.room) if nxt.room else "")
        target = ph["target"]
        if target is None:
            return ""
        base = date + dt.timedelta(days=ph["days_ahead"])
        nxt, days = self.schedule.next_course_after(base, target.start)
        if nxt is None:
            return ""
        days += ph["days_ahead"]
        when = "今天" if days == 0 else ("明天" if days == 1 else "%d 天后" % days)
        return "再下一节  %s %s  %s%s" % (when, nxt.start_text, nxt.name,
                                      ("  " + nxt.room) if nxt.room else "")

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


def load_prefs(path=PREFS_PATH):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


# ---------------------------------------------------------------------------
# 命令行
# ---------------------------------------------------------------------------
def _print_check(schedule):
    today = dt.date.today()
    now = dt.datetime.now()
    lunar = _LUNAR.of(today)
    term = solar_term_on(today)
    fest, kind = festival_on(today, lunar)
    print("日期：%d-%02d-%02d %s" % (today.year, today.month, today.day,
                                    WEEKDAYS[today.weekday()]))
    print("农历：%s" % (lunar.text() if lunar else "（不可用，需要 .NET 或 lunardate）"))
    print("农历来源：%s" % _LUNAR.backend)
    print("节气：%s" % (term or "—"))
    print("节日：%s%s" % (fest or "—", "（%s）" % kind if kind else ""))
    ph = schedule.phase(now)
    print("教学周：%s" % (ph["week"] if ph["week"] is not None else "未设置 term.start"))
    print("状态：%s" % ph["label"])
    if ph["current"] is not None:
        c = ph["current"]
        print("当前课：%s（%s-%s %s %s）" % (c.name, c.start_text, c.end_text,
                                          c.room, c.teacher))
        print("本节剩余：%s（进度 %d%%）" % (format_remaining(ph["remain_sec"]),
                                        int(round((ph["progress"] or 0) * 100))))
    elif ph["target"] is not None:
        c = ph["target"]
        when = "今天" if ph["days_ahead"] == 0 else (
            "明天" if ph["days_ahead"] == 1 else "%d 天后" % ph["days_ahead"])
        print("下一节：%s %s %s %s（还有 %s）" % (when, c.start_text, c.name, c.room,
                                          format_countdown(ph["remain_sec"])))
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
    parser.add_argument("--schedule", default=SCHEDULE_PATH, help="课程表 JSON 路径")
    args = parser.parse_args(argv)

    if args.demo:
        schedule = Schedule.from_dict(demo_schedule(), source="(demo)")
    else:
        ensure_data_files()
        try:
            schedule = Schedule.load(args.schedule)
        except ScheduleError as exc:
            print("[错误] %s" % exc, file=sys.stderr)
            if args.check:
                return 2
            schedule = Schedule.from_dict(demo_schedule(), source="(demo)")

    if args.check:
        _print_check(schedule)
        return 0

    try:
        board = FloatingBoard(schedule, current_palette(), load_prefs())
    except Exception as exc:
        print("[错误] 打不开悬浮窗：%s" % exc, file=sys.stderr)
        print("需要可用的 tkinter（Python 安装时勾选 tcl/tk）。", file=sys.stderr)
        return 1
    board.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
