# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 xiaoli
# SPDX-License-Identifier: GPL-3.0-or-later
"""作息时间表 —— 插件市场示例（GPL-3.0-or-later）

一处配置（`08:00-08:45,08:55-09:40,...`），两个出口：

  * 页面 `/x/bell-schedule/`：今天第几节、现在上课/课间/放学、
    距离下课或下一节开始的倒计时，外加整张作息表；
  * 主页卡片：「第 N 节 · 距下课 xx 分钟」。

全部服务端算，模板里没有一个 `<script>`——上课铃这种事不需要前端框架。

容错是重点：作息是老师手填的，写错一段（少个横杠、9:70、结束早于开始、
两段重叠）只跳过那一段并写一条告警日志，不会让整张表变空、更不会让页面 500。
"""
import re

from flask import Blueprint

#: 默认作息：上午 4 节 + 下午 2 节
DEFAULT_PERIODS = ("08:00-08:45,08:55-09:40,10:00-10:45,"
                   "10:55-11:40,14:00-14:45,14:55-15:40")

#: 段与段的分隔符：中英文逗号 / 分号 / 顿号 / 换行都认
_SPLIT_RE = re.compile(r"[,，;；、\n]+")
#: 一段里抓两个时间："08:00-08:45"、"8:00 ~ 8:45"、"08:00—08:45"、"08:00至08:45"
_PAIR_RE = re.compile(
    r"(\d{1,2}\s*[:：]\s*\d{2})\s*(?:-|~|—|–|－|至|到)\s*(\d{1,2}\s*[:：]\s*\d{2})")
_TIME_RE = re.compile(r"^(\d{1,2})\s*[:：]\s*(\d{2})$")

_WEEKDAYS = "一二三四五六日"
#: 已经告警过的内容（同一段写错只在日志里刷一次，免得每次渲染都写）
_WARNED = set()

#: 表格里每行的状态 → 中文
_ROW_TEXT = {"done": "已结束", "current": "进行中",
             "next": "下一节", "todo": "未开始"}


# ---------------------------------------------------------------------------
# 工具
# ---------------------------------------------------------------------------
def _warn_once(log, message):
    """同一条告警只报一次（进程内记忆），避免刷爆插件日志。"""
    if log is None:
        return
    key = str(message)[:120]
    if key in _WARNED:
        return
    _WARNED.add(key)
    try:
        log(key)
    except Exception:
        pass


def _minutes(text):
    """"8:05" → 485（当天第几分钟）；不合法返回 None。"""
    match = _TIME_RE.match(str(text or "").strip())
    if not match:
        return None
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        return None
    return hour * 60 + minute


def _hhmm(minutes):
    minutes = int(minutes)
    return "%02d:%02d" % (minutes // 60, minutes % 60)


def _span_text(seconds):
    """把秒数说成人话：「45 分钟」「1 小时 05 分钟」「不到 1 分钟」。"""
    seconds = int(max(0, round(seconds)))
    if seconds >= 3600:
        hours, rest = divmod(seconds, 3600)
        return "%d 小时 %02d 分钟" % (hours, rest // 60)
    if seconds >= 60:
        return "%d 分钟" % (seconds // 60)
    return "不到 1 分钟"


# ---------------------------------------------------------------------------
# 解析作息
# ---------------------------------------------------------------------------
def parse_periods(raw, log=None):
    """把配置串解析成作息列表（按开始时间排好、去掉重叠段）。

    返回 [{index, start, end, start_text, end_text, span}]，
    start/end 是"当天第几分钟"（分钟数，方便直接和 now 比大小）。
    解析不出来的段落**跳过并告警**，绝不抛异常。
    """
    rows = []
    for piece in _SPLIT_RE.split(str(raw or "")):
        seg = piece.strip()
        if not seg:
            continue
        match = _PAIR_RE.search(seg)
        if not match:
            _warn_once(log, "已忽略看不懂的作息段「%s」：应写成 08:00-08:45" % seg[:40])
            continue
        start = _minutes(match.group(1))
        end = _minutes(match.group(2))
        if start is None or end is None:
            _warn_once(log, "已忽略时间不合法的作息段「%s」：小时 0-23、分钟 0-59"
                            % seg[:40])
            continue
        if end <= start:
            _warn_once(log, "已忽略结束不晚于开始的作息段「%s」" % seg[:40])
            continue
        rows.append({"start": start, "end": end})

    rows.sort(key=lambda r: (r["start"], r["end"]))
    out = []
    for row in rows:
        if out and row["start"] < out[-1]["end"]:
            _warn_once(log, "已忽略与 %s-%s 重叠的作息段 %s-%s"
                            % (_hhmm(out[-1]["start"]), _hhmm(out[-1]["end"]),
                               _hhmm(row["start"]), _hhmm(row["end"])))
            continue
        out.append(row)

    for index, row in enumerate(out, 1):
        row["index"] = index
        row["start_text"] = _hhmm(row["start"])
        row["end_text"] = _hhmm(row["end"])
        row["span"] = _span_text((row["end"] - row["start"]) * 60)
        row["state"] = ""
        row["state_text"] = ""
    return out


# ---------------------------------------------------------------------------
# 当前状态
# ---------------------------------------------------------------------------
def build_state(ctx, log=None):
    """算出现在"第几节 / 什么状态 / 还剩多久"，页面和卡片共用。"""
    periods = parse_periods(ctx.setting("periods", DEFAULT_PERIODS), log)
    now = ctx.now()
    now_seconds = now.hour * 3600 + now.minute * 60 + now.second
    now_text = "%s 周%s" % (now.strftime("%Y-%m-%d %H:%M:%S"),
                           _WEEKDAYS[now.weekday()])

    state = {
        "valid": bool(periods),
        "periods": periods,
        "count": len(periods),
        "now_text": now_text,
        "status": "empty",
        "status_text": "还没配置",
        "lesson": "",
        "countdown": "",
        "headline": "作息表还没配置",
        "detail": "在「插件」页的作息时间表设置里，按 "
                  "08:00-08:45,08:55-09:40 的格式填几段",
    }
    if not periods:
        return state

    # 逐段打招呼：已结束 / 进行中 / 还没开始
    current = None
    upcoming = None
    for row in periods:
        begin, finish = row["start"] * 60, row["end"] * 60
        if now_seconds >= finish:
            row["state"] = "done"
        elif now_seconds < begin:
            if upcoming is None:
                upcoming = row
                row["state"] = "next"
            else:
                row["state"] = "todo"
        else:
            current = row
            row["state"] = "current"

    for row in periods:
        row["state_text"] = _ROW_TEXT.get(row["state"], "")

    if current is not None:
        left = current["end"] * 60 - now_seconds
        state.update({
            "status": "class",
            "status_text": "上课中",
            "lesson": "第 %d 节" % current["index"],
            "countdown": "距下课 %s" % _span_text(left),
            "headline": "第 %d 节 · 距下课 %s" % (current["index"], _span_text(left)),
            "detail": "%s – %s" % (current["start_text"], current["end_text"]),
        })
    elif upcoming is not None:
        left = upcoming["start"] * 60 - now_seconds
        started = any(row["state"] == "done" for row in periods)
        if started:
            state.update({
                "status": "break",
                "status_text": "课间",
                "lesson": "第 %d 节" % upcoming["index"],
                "countdown": "距上课 %s" % _span_text(left),
                "headline": "课间 · 距上课 %s" % _span_text(left),
                "detail": "第 %d 节 %s 开始"
                          % (upcoming["index"], upcoming["start_text"]),
            })
        else:
            state.update({
                "status": "before",
                "status_text": "还没上课",
                "lesson": "第 1 节",
                "countdown": "距第一节 %s" % _span_text(left),
                "headline": "还没上课 · 距第一节 %s" % _span_text(left),
                "detail": "第一节 %s 开始" % upcoming["start_text"],
            })
    else:
        last = periods[-1]
        state.update({
            "status": "after",
            "status_text": "放学",
            "lesson": "",
            "countdown": "今天的课都上完了",
            "headline": "放学 · 今天的课都上完了",
            "detail": "最后一节 %s – %s" % (last["start_text"], last["end_text"]),
        })
    return state


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------
def register(ctx):
    bp = Blueprint("ccp_bell_schedule", __name__)

    ctx.nav("作息", "/x/bell-schedule/", icon="🔔", order=30)
    ctx.style("bell.css")

    if ctx.setting("show_widget", True):
        def state():
            """卡片渲染时现算（每次打开主页都是新的倒计时）。"""
            try:
                return build_state(ctx, log=ctx.warn)
            except Exception as exc:    # 算不出来也别让主页跟着坏
                ctx.warn("作息时间表计算失败：%s" % exc)
                return {"headline": "作息时间表暂时算不出来",
                        "detail": "插件日志里有详细原因"}

        ctx.widget(template="widget.html", title="作息时间表", order=25,
                   state=state)

    @bp.route("/")
    def page():
        return ctx.render("page.html", state=build_state(ctx, log=ctx.warn))

    ctx.blueprint(bp)

    count = len(parse_periods(ctx.setting("periods", DEFAULT_PERIODS), ctx.warn))
    ctx.log("作息时间表已就绪（%d 节）" % count)
