# -*- coding: utf-8 -*-
"""课程表悬浮窗模块（coursetable.py）的测试。

只测纯逻辑（农历/节气/节日、周次解析、课程筛选），不启动 GUI。
"""
import datetime as dt
import os
import sys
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


class StatusTest(unittest.TestCase):

    def setUp(self):
        self.s = _sched()
        self.monday = dt.date(2026, 9, 7)

    def test_current_course(self):
        cur, nxt = self.s.status(self.monday, dt.time(8, 30))
        self.assertEqual(cur.name, "高等数学")
        self.assertEqual(nxt.name, "大学英语")

    def test_between_courses(self):
        cur, nxt = self.s.status(self.monday, dt.time(9, 45))
        self.assertIsNone(cur)
        self.assertEqual(nxt.name, "大学英语")

    def test_after_last_course(self):
        cur, nxt = self.s.status(self.monday, dt.time(21, 0))
        self.assertIsNone(cur)
        self.assertIsNone(nxt)

    def test_sorted_by_time(self):
        names = [c.name for c in self.s.courses_on(self.monday)]
        self.assertEqual(names, ["高等数学", "大学英语", "程序设计"])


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


if __name__ == "__main__":
    unittest.main()
