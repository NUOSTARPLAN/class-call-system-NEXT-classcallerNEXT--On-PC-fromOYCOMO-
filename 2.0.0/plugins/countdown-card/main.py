# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 xiaoli
# SPDX-License-Identifier: GPL-3.0-or-later
"""倒计时卡片 —— 内置功能插件（GPL-3.0-or-later）

在主页放一张大字卡片：插件设置里填一个目标时间，卡片就显示
「还有 12 天 03 小时」「还有 45 分钟」这类文案；目标时间留空或已过期，
只给一句友好提示（「未设置目标时间」/「目标时间已过」），不做复杂逻辑。

实现要点：

  * 卡片是服务端渲染的静态 HTML，剩余时间用纯 Python 算，不需要任何 JS；
  * 但卡片每次打开主页都要重新算，而 `ctx.widget(**extra)` 里的变量是
    注册时定下的静态字典，所以这里把 `state()` **函数**塞进 extra，
    模板里用 `{% set s = state() %}` 现算（见 templates/widget.html）；
  * 目标时间容忍几种常见写法，详见 parse_target() 的说明。

这个插件只用 `ui:inject`：既不读名单也不读叫号记录，更不联网。
"""
import datetime
import re

#: "2026-06-07 09:00" / "2026-6-7 9:00" / "2026-06-07"（当天 00:00）
_FULL_RE = re.compile(
    r"^(\d{4})-(\d{1,2})-(\d{1,2})(?:[ ](\d{1,2}):(\d{2})(?::(\d{2}))?)?$")
#: "06-07 09:00" / "06-07"（自动补当年/次年）
_SHORT_RE = re.compile(
    r"^(\d{1,2})-(\d{1,2})(?:[ ](\d{1,2}):(\d{2})(?::(\d{2}))?)?$")
#: 只写时间的 "09:00"：今天这个点，过了就算明天
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{2})(?::(\d{2}))?$")


# ---------------------------------------------------------------------------
# 目标时间解析
# ---------------------------------------------------------------------------
def _normalize(text):
    """把常见写法归一成 "YYYY-MM-DD HH:MM"，方便下面三个正则统一匹配。

    认得：2026/6/7、2026.6.7、2026年6月7日、2026-06-07T09:00、全角冒号。
    """
    out = str(text or "").strip()
    for src, dst in (("年", "-"), ("月", "-"), ("日", " "),
                     ("/", "-"), (".", "-"), ("：", ":"), ("T", " ")):
        out = out.replace(src, dst)
    return re.sub(r"\s+", " ", out).strip()


def parse_target(text, now):
    """解析目标时间，返回 (datetime 或 None, 状态)。

    状态：
      * ``unset``   没有填（留空）；
      * ``ok``      解析成功；
      * ``invalid`` 看不懂 / 日期不存在（如 6 月 32 日）。
    """
    raw = _normalize(text)
    if not raw:
        return None, "unset"

    match = _FULL_RE.match(raw)
    if match:
        parts = (int(match.group(1)), int(match.group(2)), int(match.group(3)),
                 int(match.group(4) or 0), int(match.group(5) or 0),
                 int(match.group(6) or 0))
        try:
            return datetime.datetime(*parts), "ok"
        except ValueError:
            return None, "invalid"

    match = _SHORT_RE.match(raw)
    if match:
        month, day = int(match.group(1)), int(match.group(2))
        hour = int(match.group(3) or 0)
        minute = int(match.group(4) or 0)
        second = int(match.group(5) or 0)
        # 自动补年：今年的这一天还没到就用今年，否则用明年
        for year in (now.year, now.year + 1):
            try:
                cand = datetime.datetime(year, month, day, hour, minute, second)
            except ValueError:
                continue
            if cand >= now:
                return cand, "ok"
        return None, "invalid"

    match = _TIME_RE.match(raw)
    if match:
        hour, minute = int(match.group(1)), int(match.group(2))
        second = int(match.group(3) or 0)
        try:
            cand = now.replace(hour=hour, minute=minute, second=second,
                               microsecond=0)
        except ValueError:
            return None, "invalid"
        if cand <= now:                 # 今天的这个点已经过了 → 算明天
            cand = cand + datetime.timedelta(days=1)
        return cand, "ok"

    return None, "invalid"


# ---------------------------------------------------------------------------
# 剩余时间 → 文案
# ---------------------------------------------------------------------------
def _split(delta):
    """timedelta 拆成 (天, 小时, 分钟, 秒)，向下取整，不出现负数。"""
    total = int(delta.total_seconds())
    if total < 0:
        total = 0
    days, rest = divmod(total, 86400)
    hours, rest = divmod(rest, 3600)
    minutes, seconds = divmod(rest, 60)
    return days, hours, minutes, seconds


def build_state(ctx):
    """算出这一屏卡片要显示的两行字：大字 big + 一行说明 sub。"""
    now = ctx.now()
    target, status = parse_target(ctx.setting("target", ""), now)
    label = str(ctx.setting("label", "") or "").strip()
    show_seconds = bool(ctx.setting("show_seconds", True))

    if status == "unset":
        return {
            "big": "未设置目标时间",
            "sub": "在「插件」页的倒计时设置里填一个目标时间，例如 2026-06-07 09:00",
            "tone": "muted",
        }
    if status == "invalid" or target is None:
        return {
            "big": "目标时间看不懂",
            "sub": "请写成 2026-06-07 09:00 或 06-07 09:00，"
                   "现在是「%s」" % str(ctx.setting("target", ""))[:40],
            "tone": "warn",
        }

    when_text = target.strftime("%Y-%m-%d %H:%M")
    sub = ("%s · %s" % (label, when_text)) if label else when_text

    delta = target - now
    if delta.total_seconds() <= 0:
        return {"big": "目标时间已过", "sub": sub + "（已经过去啦）", "tone": "over"}

    days, hours, minutes, seconds = _split(delta)
    if days > 0:
        big = "还有 %d 天 %02d 小时" % (days, hours)
    elif hours > 0:
        big = ("还有 %d 小时 %02d 分 %02d 秒" % (hours, minutes, seconds)
               if show_seconds else "还有 %d 小时 %02d 分钟" % (hours, minutes))
    elif minutes > 0:
        big = ("还有 %d 分 %02d 秒" % (minutes, seconds)
               if show_seconds else "还有 %d 分钟" % minutes)
    elif show_seconds:
        big = "还有 %d 秒" % seconds
    else:
        big = "还有不到 1 分钟"
    # 最后 1 小时换个颜色，提醒"快到了"
    tone = "soon" if days == 0 and hours < 1 else "ok"
    return {"big": big, "sub": sub, "tone": tone}


# ---------------------------------------------------------------------------
# 注册
# ---------------------------------------------------------------------------
def register(ctx):
    def state():
        """模板调用它现算（卡片每次渲染都是新的）。"""
        try:
            return build_state(ctx)
        except Exception as exc:        # 卡片算不出来也不能拖垮主页
            ctx.warn("倒计时计算失败：%s" % exc)
            return {"big": "倒计时暂时算不出来",
                    "sub": "插件日志里有详细原因", "tone": "warn"}

    # 卡片标题取自设置（注册时读一次，改完设置请重启软件生效）
    title = str(ctx.setting("title", "倒计时") or "").strip() or "倒计时"
    ctx.style("countdown.css")
    ctx.widget(template="widget.html", title=title, order=10, state=state)
    ctx.log("倒计时卡片已就绪（目标时间：%s）"
            % (str(ctx.setting("target", "") or "") or "未设置"))
