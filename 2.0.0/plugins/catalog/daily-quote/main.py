# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 xiaoli
# SPDX-License-Identifier: GPL-3.0-or-later
"""每日一句 —— 插件市场示例（GPL-3.0-or-later）

一张主页卡片，一句话。挑法必须是**确定性**的：同一自然日里怎么刷新、
重启几次，看到的都是同一句（老师投影时不会"闪"成别的）。

算法很土但够用：
    年内第几天 = ctx.now() 的第几天（1..366）
    第几条     = (年内第几天 - 1) % 语录条数
    "第 N 周"  = (年内第几天 - 1) // 7 + 1

卡片纯服务端渲染：没有脚本、没有接口、没有导航按钮（`register` 里只挂卡片）。
"""

#: 一句都没填时的兜底，避免卡片空白
DEFAULT_QUOTES = (
    "今天的努力，是明天的底气。",
    "把简单的事做好，就是不简单。",
    "慢一点没关系，别停下来。",
    "每天进步一点点，一年就是一大步。",
    "你只管认真，剩下的交给时间。",
    "书山有路勤为径，学海无涯苦作舟。",
)


def quote_list(ctx):
    """把设置里的多行文本切成语录列表（去掉空行和首尾空白）。"""
    raw = str(ctx.setting("quotes", "") or "")
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    items = [line.strip() for line in raw.split("\n")]
    items = [line for line in items if line]
    if not items:                       # 用户清空了设置 → 用内置兜底
        items = list(DEFAULT_QUOTES)
    return items


def build_state(ctx):
    """算出今天这一屏：语录 + 第几条 + 日期 + 第几周。"""
    now = ctx.now()
    day_no = int(now.timetuple().tm_yday)       # 年内第几天：1 = 1 月 1 日
    quotes = quote_list(ctx)
    index = (day_no - 1) % len(quotes)          # 同一天 → 同一个 index
    week = (day_no - 1) // 7 + 1                # 不真算周次，按年内天数折成"第 N 周"
    date_text = now.strftime("%Y-%m-%d")

    parts = ["第 %d 周" % week]
    if bool(ctx.setting("show_date", True)):
        parts.insert(0, date_text)

    return {
        "quote": quotes[index],
        "date_text": date_text,
        "day_no": day_no,
        "week": week,
        "footer": " · ".join(parts),
        "count": len(quotes),
    }


def register(ctx):
    def state():
        """卡片渲染时现算（跨零点打开主页会自动换一句）。"""
        try:
            return build_state(ctx)
        except Exception as exc:
            ctx.warn("每日一句计算失败：%s" % exc)
            return {"quote": "今天这句先欠着，明天再来看看。",
                    "footer": "", "count": 0, "day_no": 0,
                    "date_text": "", "week": 0}

    ctx.style("quote.css")
    ctx.widget(template="widget.html", title="每日一句", order=40, state=state)
    ctx.log("每日一句已就绪（%d 条语录）" % len(quote_list(ctx)))
