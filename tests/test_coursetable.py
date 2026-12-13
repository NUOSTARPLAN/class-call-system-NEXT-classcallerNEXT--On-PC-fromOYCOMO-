# -*- coding: utf-8 -*-
"""课程表悬浮窗模块（coursetable.py）的测试。

只测纯逻辑（农历/节气/节日、周次解析、课程筛选），不启动 GUI。
"""
import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import types
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
sys.path.insert(0, APP_DIR)

import coursetable as ct  # noqa: E402


def _sched(**over):
    data = ct.demo_schedule()
    data["term"]["start"] = "2026-09-07"      # 周一
    data.update(over)
    return ct.Schedule.from_dict(data)


class WeekParseTest(unittest.TestCase):

    def test_all(self):
        self.assertEqual(len(ct.parse_weeks("", 20)), 20)

    def test_range(self):
        self.assertEqual(ct.parse_weeks("1-4", 20), {1, 2, 3, 4})

    def test_list_and_range(self):
        self.assertEqual(ct.parse_weeks("1-3,10,12-13", 20), {1, 2, 3, 10, 12, 13})

    def test_odd_even_cn(self):
        self.assertEqual(ct.parse_weeks("1-6单", 20), {1, 3, 5})
        self.assertEqual(ct.parse_weeks("1-6双", 20), {2, 4, 6})

    def test_odd_even_en(self):
        self.assertEqual(ct.parse_weeks("1-6odd", 20), {1, 3, 5})
        self.assertEqual(ct.parse_weeks("1-6 even", 20), {2, 4, 6})

    def test_bad_spec(self):
        with self.assertRaises(ct.ScheduleError):
            ct.parse_weeks("第几周", 20)


class ScheduleParseTest(unittest.TestCase):

    def test_demo_is_valid(self):
        s = _sched()
        self.assertGreaterEqual(len(s.courses), 10)
        self.assertIn(1, s.periods)

    def test_course_time_from_periods(self):
        s = _sched()
        math = [c for c in s.courses if c.name == "高等数学"][0]
        self.assertEqual(math.start_text, "08:00")
        self.assertEqual(math.end_text, "09:40")

    def test_missing_name(self):
        data = ct.demo_schedule()
        data["courses"] = [{"day": 1, "periods": [1]}]
        with self.assertRaises(ct.ScheduleError):
            ct.Schedule.from_dict(data)

    def test_bad_day(self):
        data = ct.demo_schedule()
        data["courses"] = [{"name": "x", "day": 9, "periods": [1]}]
        with self.assertRaises(ct.ScheduleError):
            ct.Schedule.from_dict(data)

    def test_unknown_period(self):
        data = ct.demo_schedule()
        data["courses"] = [{"name": "x", "day": 1, "periods": [99]}]
        with self.assertRaises(ct.ScheduleError):
            ct.Schedule.from_dict(data)

    def test_bad_time(self):
        data = ct.demo_schedule()
        data["periods"] = [{"no": 1, "start": "8点", "end": "09:00"}]
        with self.assertRaises(ct.ScheduleError):
            ct.Schedule.from_dict(data)


class WeekCalcTest(unittest.TestCase):

    def setUp(self):
        self.s = _sched()

    def test_week_of_start(self):
        self.assertEqual(self.s.week_of(dt.date(2026, 9, 7)), 1)

    def test_week_of_next_week(self):
        self.assertEqual(self.s.week_of(dt.date(2026, 9, 14)), 2)

    def test_week_before_term(self):
        self.assertEqual(self.s.week_of(dt.date(2026, 8, 31)), 0)

    def test_no_courses_before_term(self):
        self.assertEqual(self.s.courses_on(dt.date(2026, 8, 31)), [])

    def test_week_filter_odd_even(self):
        # 周五 1-2 节是"单周"课：第 1 周有、第 2 周没有
        w1 = self.s.courses_on(dt.date(2026, 9, 11))   # 第 1 周周五
        w2 = self.s.courses_on(dt.date(2026, 9, 18))   # 第 2 周周五
        self.assertIn("英语听力", [c.name for c in w1])
        self.assertNotIn("英语听力", [c.name for c in w2])
        self.assertIn("班会", [c.name for c in w2])


class PhaseTest(unittest.TestCase):
    """phase()：把"此刻"翻译成 上课中 / 课间 / 未上课 / 已放学 / 无课。"""

    def setUp(self):
        self.s = _sched()
        self.monday = dt.date(2026, 9, 7)

    def _at(self, hour, minute, date=None):
        d = date or self.monday
        return self.s.phase(dt.datetime.combine(d, dt.time(hour, minute)))

    def test_in_class(self):
        ph = self._at(8, 30)
        self.assertEqual(ph["state"], "in_class")
        self.assertEqual(ph["label"], "正在上课")
        self.assertEqual(ph["target"].name, "高等数学")
        self.assertEqual(round(ph["remain_sec"]), 70 * 60)
        self.assertAlmostEqual(ph["progress"], 0.3, places=2)   # 30/100 分钟

    def test_break_countdown(self):
        ph = self._at(9, 45)          # 高数 09:40 下课，英语 10:00 上课
        self.assertEqual(ph["state"], "break")
        self.assertEqual(ph["label"], "课间休息")
        self.assertEqual(ph["target"].name, "大学英语")
        self.assertEqual(round(ph["remain_sec"]), 15 * 60)
        self.assertAlmostEqual(ph["progress"], 0.25, places=2)

    def test_before_school(self):
        ph = self._at(7, 30)
        self.assertEqual(ph["state"], "before_school")
        self.assertEqual(ph["target"].name, "高等数学")
        self.assertAlmostEqual(ph["remain_sec"], 30 * 60, delta=1)
        self.assertIsNone(ph["progress"])

    def test_after_school_points_to_next_day(self):
        ph = self._at(21, 0)
        self.assertEqual(ph["state"], "after_school")
        self.assertEqual(ph["days_ahead"], 1)
        self.assertEqual(ph["target"].name, "线性代数")     # 周二第一节
        self.assertGreater(ph["remain_sec"], 10 * 3600)

    def test_off_day_has_no_course(self):
        data = ct.demo_schedule()
        data["term"]["start"] = "2026-09-07"
        data["exceptions"] = [{"date": "2026-09-14", "off": True, "note": "校运会"}]
        s = ct.Schedule.from_dict(data)
        ph = s.phase(dt.datetime.combine(dt.date(2026, 9, 14), dt.time(8, 30)))
        self.assertEqual(ph["state"], "no_course")
        self.assertEqual(ph["courses"], [])
        # 停课那天没有课，但会指向下一个有课的日子
        self.assertIsNotNone(ph["target"])

    def test_replacement_courses(self):
        data = ct.demo_schedule()
        data["term"]["start"] = "2026-09-07"
        data["exceptions"] = [{
            "date": "2026-09-14",
            "courses": [{"name": "调课·数学", "start": "08:00", "end": "09:40", "room": "302"}],
        }]
        s = ct.Schedule.from_dict(data)
        courses = s.day_courses(dt.date(2026, 9, 14))
        self.assertEqual([c.name for c in courses], ["调课·数学"])
        self.assertEqual(courses[0].start_text, "08:00")

    def test_courses_sorted_by_time(self):
        names = [c.name for c in self.s.day_courses(self.monday)]
        self.assertEqual(names, ["高等数学", "大学英语", "程序设计"])


class FormatTest(unittest.TestCase):

    def test_remaining(self):
        self.assertEqual(ct.format_remaining(30), "还剩 30 秒")
        self.assertEqual(ct.format_remaining(23 * 60 + 40), "还剩 23 分钟")
        self.assertEqual(ct.format_remaining(3600 + 5 * 60), "还剩 1 小时 05 分")

    def test_countdown(self):
        self.assertEqual(ct.format_countdown(754), "12:34")
        self.assertEqual(ct.format_countdown(3723), "1:02:03")
        self.assertEqual(ct.format_countdown(-5), "00:00")

    def test_countdown_days(self):
        self.assertEqual(ct.format_countdown(86400 + 21 * 60), "1 天 00:21")
        self.assertEqual(ct.format_countdown(2 * 86400 + 3600 + 60), "2 天 01:01")


class FooterTest(unittest.TestCase):
    """底部那一行不能把状态块已经显示的课再说一遍。"""

    def _foot(self, when):
        s = _sched()
        ph = s.phase(when)
        # _footer_text 只用到 self.schedule，不必真的开窗口
        return ph, ct.FloatingBoard._footer_text(types.SimpleNamespace(schedule=s), ph)

    def test_after_school_skips_target(self):
        ph, foot = self._foot(dt.datetime(2026, 9, 7, 22, 0))    # 周一上完了
        self.assertEqual(ph["state"], "after_school")
        self.assertEqual(ph["target"].name, "线性代数")           # 明天第一节
        self.assertIn("体育", foot)                             # 再下一节
        self.assertNotIn("线性代数", foot)

    def test_break_points_to_next_of_target(self):
        ph, foot = self._foot(dt.datetime(2026, 9, 7, 9, 50))    # 数学下了课
        self.assertEqual(ph["state"], "break")
        self.assertEqual(ph["target"].name, "大学英语")
        self.assertIn("程序设计", foot)                          # 下午那节
        self.assertNotIn("大学英语", foot)


class NextCourseTest(unittest.TestCase):

    def test_friday_evening_jumps_to_monday(self):
        s = _sched()
        nxt, days = s.next_course_after(dt.date(2026, 9, 11), 18 * 60)
        self.assertEqual(days, 3)                       # 周五 → 周一
        self.assertEqual(nxt.name, "高等数学")

    def test_same_day_next(self):
        s = _sched()
        nxt, days = s.next_course_after(dt.date(2026, 9, 7), 9 * 60)
        self.assertEqual(days, 0)
        self.assertEqual(nxt.name, "大学英语")


class SolarTermTest(unittest.TestCase):

    def test_24_terms_sorted(self):
        table = ct.solar_term_table(2026)
        self.assertEqual(len(table), 24)
        dates = [d for _n, d in table]
        self.assertEqual(dates, sorted(dates))

    def test_known_windows(self):
        table = dict((n, d) for n, d in ct.solar_term_table(2026))
        self.assertTrue(dt.date(2026, 2, 3) <= table["立春"] <= dt.date(2026, 2, 5))
        self.assertTrue(dt.date(2026, 4, 4) <= table["清明"] <= dt.date(2026, 4, 6))
        self.assertTrue(dt.date(2026, 6, 20) <= table["夏至"] <= dt.date(2026, 6, 22))
        self.assertTrue(dt.date(2026, 11, 21) <= table["小雪"] <= dt.date(2026, 11, 23))
        self.assertTrue(dt.date(2026, 12, 21) <= table["冬至"] <= dt.date(2026, 12, 23))

    def test_term_on(self):
        self.assertEqual(ct.solar_term_on(dt.date(2026, 12, 22)), "冬至")
        self.assertIsNone(ct.solar_term_on(dt.date(2026, 12, 25)))


class FestivalTest(unittest.TestCase):

    def test_solar_festival(self):
        name, kind = ct.festival_on(dt.date(2026, 10, 1), None)
        self.assertEqual((name, kind), ("国庆节", "solar"))

    def test_lunar_festival_needs_lunar(self):
        # 没有农历数据时不应凭空猜
        self.assertEqual(ct.festival_on(dt.date(2026, 2, 17), None), (None, None))

    def test_spring_festival(self):
        lunar = ct.LunarDate(2026, 1, 1, False, solar=dt.date(2026, 2, 17))
        self.assertEqual(ct.festival_on(dt.date(2026, 2, 17), lunar), ("春节", "lunar"))

    def test_new_year_eve(self):
        """腊月最后一天：明天是正月初一 → 除夕。"""
        class FakeLunar(object):
            def of(self, date):
                if date == dt.date(2026, 2, 16):
                    return ct.LunarDate(2026, 12, 30, False, solar=date)
                if date == dt.date(2026, 2, 17):
                    return ct.LunarDate(2026, 1, 1, False, solar=date)
                return None

        old = ct._LUNAR
        ct._LUNAR = FakeLunar()
        try:
            lunar = ct.LunarDate(2026, 12, 30, False, solar=dt.date(2026, 2, 16))
            self.assertEqual(ct.festival_on(dt.date(2026, 2, 16), lunar),
                             ("除夕", "lunar"))
        finally:
            ct._LUNAR = old


class LunarTypeTest(unittest.TestCase):

    def test_text(self):
        ld = ct.LunarDate(2026, 1, 1, False)
        self.assertEqual(ld.text(with_ganzhi=False), "正月初一")

    def test_leap_month(self):
        ld = ct.LunarDate(2023, 2, 1, True)
        self.assertEqual(ld.month_name, "闰二月")

    def test_day_names(self):
        self.assertEqual(ct.LunarDate(2026, 12, 29).day_name, "廿九")
        self.assertEqual(ct.LunarDate(2026, 12, 30).day_name, "三十")

    def test_ganzhi_year(self):
        self.assertEqual(ct.LunarDate(2026, 10, 17).ganzhi_year, "丙午")
        self.assertEqual(ct.LunarDate(2024, 1, 1).ganzhi_year, "甲辰")

    def test_normalize_leap(self):
        # 2023 闰二月：.NET 月号 3 是闰二月，4 实为三月
        ld = ct._normalize_lunar(2023, 3, 1, 3)
        self.assertEqual((ld.month, ld.leap), (2, True))
        ld2 = ct._normalize_lunar(2023, 4, 1, 3)
        self.assertEqual((ld2.month, ld2.leap), (3, False))


class CalendarTest(unittest.TestCase):

    def _cal(self, data):
        return ct.Calendar.from_dict(data)

    def test_specific_holiday_with_days(self):
        cal = self._cal({"holidays": [{"date": "2026-10-01", "name": "国庆节", "days": 3}]})
        self.assertEqual(cal.holiday_on(dt.date(2026, 10, 1)), "国庆节")
        self.assertEqual(cal.holiday_on(dt.date(2026, 10, 3)), "国庆节")
        self.assertEqual(cal.holiday_on(dt.date(2026, 10, 4)), "")

    def test_makeup_follow_weekday(self):
        cal = self._cal({"makeups": [{"date": "2026-10-10", "name": "国庆调休",
                                      "follow": 4}]})
        mk = cal.makeup_on(dt.date(2026, 10, 10))
        self.assertEqual(mk["follow"], 4)
        self.assertEqual(cal.effective_day(dt.date(2026, 10, 10)), 4)
        self.assertIn("按周四上课", cal.label(dt.date(2026, 10, 10)))

    def test_annual_rule(self):
        cal = self._cal({"rules": [{"name": "元旦", "month": 1, "day": 1, "days": 2}]})
        self.assertEqual(cal.holiday_on(dt.date(2027, 1, 1)), "元旦")
        self.assertEqual(cal.holiday_on(dt.date(2027, 1, 2)), "元旦")
        self.assertEqual(cal.holiday_on(dt.date(2027, 1, 3)), "")

    def test_bad_date_raises(self):
        with self.assertRaises(ct.CalendarError):
            self._cal({"holidays": [{"date": "not-a-date"}]})

    def test_bad_follow_raises(self):
        with self.assertRaises(ct.CalendarError):
            self._cal({"makeups": [{"date": "2026-10-10", "follow": 9}]})

    def test_holiday_makes_day_empty(self):
        schedule = ct.Schedule.from_dict({
            "term": {"start": "2026-09-07"},
            "periods": [{"no": 1, "start": "08:00", "end": "08:45"}],
            "courses": [{"name": "数学", "day": 4, "periods": [1]}],
        }, calendar=self._cal({"holidays": [{"date": "2026-09-24", "name": "校庆"}]}))
        self.assertEqual(schedule.day_courses(dt.date(2026, 9, 24)), [])

    def test_makeup_uses_follow_weekday(self):
        # 2026-09-26 是周六，调休按周一（1）上课
        schedule = ct.Schedule.from_dict({
            "term": {"start": "2026-09-07"},
            "periods": [{"no": 1, "start": "08:00", "end": "08:45"}],
            "courses": [{"name": "周一课", "day": 1, "periods": [1]},
                        {"name": "周六课", "day": 6, "periods": [1]}],
        }, calendar=self._cal({"makeups": [{"date": "2026-09-26", "follow": 1}]}))
        names = [c.name for c in schedule.day_courses(dt.date(2026, 9, 26))]
        self.assertEqual(names, ["周一课"])

    def test_load_missing_file_returns_empty(self):
        cal = ct.Calendar.load("E:/definitely-not-there/calendar.json")
        self.assertEqual(cal.holiday_on(dt.date(2026, 10, 1)), "")


class ProfileTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ct-profile-")
        ct.configure(data_dir=self.tmp)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_default_profile_always_listed(self):
        items = ct.list_profiles()
        self.assertEqual(items[0]["id"], "")
        self.assertIn("默认", items[0]["name"])

    def test_create_and_switch_profile(self):
        path = ct.profile_path("高一3班")
        self.assertTrue(path.endswith("高一3班.json"))
        os.makedirs(ct.SCHEDULES_DIR, exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(ct.demo_schedule(), f, ensure_ascii=False)
        items = ct.list_profiles()
        self.assertEqual([i["id"] for i in items], ["", "高一3班"])
        schedule = ct.load_profile("高一3班")
        self.assertTrue(schedule.courses)

    def test_bad_profile_name_rejected(self):
        with self.assertRaises(ct.ScheduleError):
            ct.profile_path("../evil")

    def test_missing_profile_falls_back(self):
        with open(ct.SCHEDULE_PATH, "w", encoding="utf-8") as f:
            json.dump(ct.demo_schedule(), f, ensure_ascii=False)
        schedule = ct.load_profile("不存在")
        self.assertEqual(schedule.source, ct.SCHEDULE_PATH)


class PaletteTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ct-palette-")
        ct.configure(data_dir=self.tmp)
        self.addCleanup(lambda: shutil.rmtree(self.tmp, ignore_errors=True))

    def test_light_and_dark_presets(self):
        light = ct.current_palette({"palette": "浅色"})
        dark = ct.current_palette({"palette": "深色"})
        self.assertEqual(light["bg"], "#ffffff")
        self.assertEqual(dark["bg"], "#111827")
        self.assertNotEqual(light["fg"], dark["fg"])

    def test_custom_colors(self):
        pal = ct.current_palette({"palette": "自定义", "custom_bg": "#123456",
                                  "custom_accent": "#abcdef", "custom_fg": "bad"})
        self.assertEqual(pal["bg"], "#123456")
        self.assertEqual(pal["accent"], "#abcdef")
        self.assertNotEqual(pal["fg"], "bad")     # 非法颜色被忽略

    def test_follow_main_theme(self):
        with open(ct.CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump({"theme": "fur-restrained"}, f)
        pal = ct.current_palette({"palette": "跟随主程序"})
        self.assertEqual(pal["accent"], "#f0b45f")


if __name__ == "__main__":
    unittest.main()
