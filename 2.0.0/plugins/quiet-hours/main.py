# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 xiaoli
# SPDX-License-Identifier: GPL-3.0-or-later
"""静默时段 —— 功能插件（GPL-3.0-or-later）

在设定的一段时间里禁止叫号：午休、放学后、考试中……

    * windows 用逗号分隔多段："12:10-13:20, 22:00-07:30"；end < start 视为跨零点；
    * 命中时返回 {"cancel": True, "reason": ...}，主程序把它原样回给前端；
    * 叫号请求里带 force=true（前端勾选了「强行叫号」）时，按 allow_admin 决定放行；
    * GET /x/quiet-hours/status 随时查当前状态（排查用，本插件没有导航按钮）。

容错原则：windows 写错了只告警一次、当作没配置，绝不抛异常；钩子整体再包一层
try/except，保证这个插件永远不会把叫号本身搞挂。
"""
import re
import time

from flask import Blueprint, jsonify

DEFAULT_REASON = "现在是静默时段，暂不叫号"

#: 段与段之间的分隔符：中英文逗号、分号、顿号
_SPLIT_RE = re.compile(r"[,，;；、]+")
#: HH:MM-HH:MM（容忍全角冒号、各种横线、段内空格）
_WINDOW_RE = re.compile(
    r"^(\d{1,2})\s*[:：]\s*(\d{1,2})\s*(?:-|~|—|–|－|至|到)\s*"
    r"(\d{1,2})\s*[:：]\s*(\d{1,2})$")

#: 只告警一次的"坏配置"（值是上次告警时的 windows 原文）
_WARNED_RAW = {"value": None}
#: 同一分钟内同类日志只写一条：拦截（veto）/ 放行（pass）
_LAST_LOG = {}


# ---------------------------------------------------------------------------
# 时间解析
# ---------------------------------------------------------------------------
def _now_minute():
    """当前时刻的「当天第几分钟」（0–1439）。"""
    now = time.localtime()
    return now.tm_hour * 60 + now.tm_min


def _parse(raw):
    """把 "12:10-13:20, 22:00-07:30" 解析成 [{'start','end','text'}]。

    返回 (windows, bad)；写坏的段进 bad，不抛异常。
    """
    windows, bad = [], []
    for piece in _SPLIT_RE.split(str(raw or "")):
        piece = piece.strip()
        if not piece:
            continue
        text = re.sub(r"\s+", "", piece)
        m = _WINDOW_RE.match(text)
        start = end = None
        if m:
            h1, m1, h2, m2 = (int(x) for x in m.groups())
            if 0 <= h1 <= 23 and 0 <= m1 <= 59 and 0 <= h2 <= 23 and 0 <= m2 <= 59:
                start, end = h1 * 60 + m1, h2 * 60 + m2
        if start is None:
            bad.append(piece[:24])
            continue
        windows.append({
            "start": start,
            "end": end,
            "text": "%02d:%02d-%02d:%02d" % (start // 60, start % 60,
                                             end // 60, end % 60),
        })
    return windows, bad


def _windows(ctx):
    """读设置并解析；坏写法只告警一次（换了内容再写错会再告警一次）。"""
    raw = str(ctx.setting("windows", "") or "")
    windows, bad = _parse(raw)
    if bad:
        if _WARNED_RAW["value"] != raw:
            _WARNED_RAW["value"] = raw
            ctx.warn("静默时段写法有误，已忽略：%s（正确写法：12:10-13:20, 22:00-07:30）"
                     % "、".join(bad[:4]))
    else:
        _WARNED_RAW["value"] = None
    return windows, bad, raw


def _match(windows, minute):
    """当前分钟落在哪个静默段里？没有就返回 None。"""
    for win in windows:
        start, end = win["start"], win["end"]
        if start == end:
            return win                  # 00:00-00:00 这种当全天
        if start < end:
            if start <= minute <= end:   # 结束时刻也算在内，符合"到 13:20"
                return win
        elif minute >= start or minute <= end:   # 跨天：22:00-07:30
            return win
    return None


def _log_once(ctx, kind, message):
    """同一分钟内同类的日志只写一条，避免刷屏。"""
    stamp = time.strftime("%Y-%m-%d %H:%M")
    if _LAST_LOG.get(kind) == stamp:
        return
    _LAST_LOG[kind] = stamp
    ctx.log(message)


def _truthy(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "y")
    return bool(value)


# ---------------------------------------------------------------------------
# 钩子
# ---------------------------------------------------------------------------
def _make_hooks(ctx):
    def on_before(payload):
        """call.before：命中静默时段就返回 {"cancel": True, "reason": ...}。"""
        try:
            data = dict(payload or {})
            windows, _bad, _raw = _windows(ctx)
            if not windows:
                return None
            now_min = _now_minute()
            hit = _match(windows, now_min)
            if hit is None:
                return None
            if _truthy(data.get("force")) and _truthy(ctx.setting("allow_admin", True)):
                _log_once(ctx, "pass", "静默时段 %s 内强行叫号，已放行（%s 号 %s）"
                          % (hit["text"], data.get("number", ""), data.get("name", "")))
                return None
            reason = str(ctx.setting("reason", "") or "").strip()[:80] or DEFAULT_REASON
            _log_once(ctx, "veto", "拦截叫号：%s（%s 号 %s）— %s"
                      % (hit["text"], data.get("number", ""), data.get("name", ""), reason))
            return {"cancel": True, "reason": reason}
        except Exception as exc:
            # 兜底：这个插件自己出问题就放行，不能挡住叫号
            try:
                ctx.warn("静默时段钩子异常（本次放行）：%s" % exc)
            except Exception:
                pass
            return None

    return on_before


# ---------------------------------------------------------------------------
# 状态接口（无导航按钮，直接访问 /x/quiet-hours/status）
# ---------------------------------------------------------------------------
def _make_blueprint(ctx):
    bp = Blueprint("ccp_quiet_hours", __name__)

    @bp.route("/status")
    def status_api():
        windows, bad, _raw = _windows(ctx)
        hit = _match(windows, _now_minute())
        return jsonify({
            "ok": True,
            "active": bool(hit),
            "window": hit["text"] if hit else "",
            "windows": [win["text"] for win in windows],
            "now": time.strftime("%H:%M"),
            "reason": (str(ctx.setting("reason", "") or "").strip()[:80]
                       or DEFAULT_REASON) if hit else "",
            "allow_admin": _truthy(ctx.setting("allow_admin", True)),
            "bad": bad,
        })

    @bp.route("/")
    def page():
        """没有专门页面：直接跳到状态 JSON，省得老师看到 404。"""
        windows, bad, _raw = _windows(ctx)
        return jsonify({
            "ok": True,
            "hint": "静默时段插件：这里是状态接口，设置请到「插件管理 → 静默时段 → 设置」",
            "active": bool(_match(windows, _now_minute())),
            "windows": [win["text"] for win in windows],
            "now": time.strftime("%H:%M"),
            "bad": bad,
        })

    return bp


# ---------------------------------------------------------------------------
# register
# ---------------------------------------------------------------------------
def register(ctx):
    on_before = _make_hooks(ctx)
    ctx.hook("call.before", on_before)
    ctx.blueprint(_make_blueprint(ctx))

    windows, bad, _raw = _windows(ctx)
    if windows:
        ctx.log("静默时段已就绪：%s（强制放行：%s）"
                % ("、".join(win["text"] for win in windows),
                   "允许" if _truthy(ctx.setting("allow_admin", True)) else "不允许"))
    elif bad:
        ctx.log("静默时段未生效：配置里没有合法时段")
    else:
        ctx.log("静默时段已就绪：未设置时段，不会拦截叫号")