# -*- coding: utf-8 -*-
"""叫号统计 —— 功能插件示例（GPL-3.0-or-later）

演示的东西：
  * 用钩子（call.after / message.after）被动收集数据，不改主程序一行代码
  * 自己的私有存储（ctx.store）记"今日次数/小时分布"，不受主程序 500 条记录上限影响
  * ctx.blueprint 提供页面 / JSON / CSV 导出
  * 服务端渲染卡片（widget）与页面（ctx.render）
"""
import csv
import io
import time

from flask import Blueprint, Response, jsonify

STATE_KEY = "stats"


# ---------------------------------------------------------------------------
# 独立页面渲染：补齐宿主对「流式子响应」跳过的注入
# ---------------------------------------------------------------------------
def render_page(ctx, template_name, **context):
    """渲染插件独立页，并补上主题与插件前端资源。

    宿主 /x/<id>/ 是 WSGI 子请求，返回的是流式响应，app.py 的 theme.apply_to_response
    与 plugin_system.apply_to_response 都会跳过它：不补的话页面拿不到
    data-theme / theme.css，也拿不到本插件的 CSS/JS 与抽屉里的插件入口。
    这里复用宿主同一套注入函数（两者都是幂等的），以后宿主改成缓冲响应也不会重复注入。
    """
    html = ctx.render(template_name, **context)
    try:
        import theme as _theme
        _pid = _theme.active_id()
        _plug = _theme.get_plugin(_pid) if _pid else None
        if _plug:
            html = _theme.inject(html, _plug)
    except Exception:
        pass
    try:
        import plugin_system as _ps
        _user = ctx.current_user() or {}
        html = _ps.inject_assets(
            html, logged_in=bool(_user), is_admin=bool(_user.get("is_admin")),
            page="x", nonce=ctx.nonce())
    except Exception:
        pass
    return html


def _today():
    return time.strftime("%Y-%m-%d")


def _blank(day):
    return {"day": day, "today": 0, "today_messages": 0, "total": 0,
            "hours": {}, "last": None, "updated": ""}


def _load(ctx):
    data = ctx.store.get(STATE_KEY, {}) or {}
    if data.get("day") != _today():
        # 换天：保留 total，重置当日
        data = {"day": _today(), "today": 0, "today_messages": 0,
                "total": int(data.get("total") or 0),
                "hours": {}, "last": data.get("last"), "updated": ""}
        ctx.store.set(STATE_KEY, data)
    for key, val in _blank(_today()).items():
        data.setdefault(key, val)
    return data


def _save(ctx, data):
    data["updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
    ctx.store.set(STATE_KEY, data)
    return data


def _bump(ctx, kind, record=None):
    data = _load(ctx)
    if kind == "message":
        data["today_messages"] = int(data.get("today_messages") or 0) + 1
        if not ctx.setting("count_messages", False):
            _save(ctx, data)
            return data
    data["today"] = int(data.get("today") or 0) + 1
    data["total"] = int(data.get("total") or 0) + 1
    if record:
        data["last"] = {"number": str(record.get("number") or ""),
                        "name": str(record.get("name") or ""),
                        "time": str(record.get("time") or "")}
    stamp = (record or {}).get("time") or time.strftime("%Y-%m-%d %H:%M:%S")
    hour = str(stamp)[11:13] or "00"
    hours = dict(data.get("hours") or {})
    hours[hour] = int(hours.get(hour) or 0) + 1
    data["hours"] = hours
    return _save(ctx, data)


def _hour_rows(ctx, data):
    """6:00–22:00 每小时一根柱子。"""
    hours = data.get("hours") or {}
    rows = []
    peak = max([int(v) for v in hours.values()] or [1])
    for hour in range(6, 23):
        key = "%02d" % hour
        count = int(hours.get(key) or 0)
        rows.append({"hour": key, "count": count,
                     "pct": int(round(count * 100.0 / peak)) if peak else 0})
    return rows


def _top_students(ctx, limit):
    """按次数排行的学生（用主程序的叫号记录，最多 500 条）。"""
    try:
        calls = ctx.calls.all()
    except Exception:
        calls = []
    counter = {}
    for rec in calls:
        if str(rec.get("kind") or "") == "message":
            continue
        key = (str(rec.get("number") or ""), str(rec.get("name") or ""))
        counter[key] = counter.get(key, 0) + 1
    ranked = sorted(counter.items(), key=lambda kv: (-kv[1], kv[0][0]))
    return [{"number": k[0], "name": k[1], "count": v} for k, v in ranked[:limit]]


def register(ctx):
    bp = Blueprint("ccp_call_stats", __name__)

    ctx.nav("叫号统计", "/x/call-stats/", icon="📊", order=20)
    ctx.style("stats.css")

    def build():
        data = _load(ctx)
        top_n = int(ctx.setting("top_n", 8) or 8)
        return {
            "today": int(data.get("today") or 0),
            "today_messages": int(data.get("today_messages") or 0),
            "total": int(data.get("total") or 0),
            "last": data.get("last") or {},
            "hours": _hour_rows(ctx, data),
            "top": _top_students(ctx, top_n),
            "updated": data.get("updated") or "",
            "day": data.get("day") or _today(),
        }

    # 卡片每次渲染时现算（state 传函数，模板里 state() 调用），
    # 这样"主页显示卡片"这个设置改完立刻生效，不用重启。
    ctx.widget(template="widget.html", title="今日叫号", order=30,
               when=lambda: ctx.setting("show_widget", True), state=build)

    @bp.route("/")
    def page():
        return render_page(ctx, "page.html", stats=build())

    @bp.route("/data")
    def data_api():
        return jsonify({"ok": True, "stats": build()})

    @bp.route("/export.csv")
    def export_csv():
        try:
            calls = ctx.calls.all()
        except Exception:
            calls = []
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["时间", "学号", "姓名", "老师", "备注", "叫号语"])
        for rec in calls:
            writer.writerow([rec.get("time", ""), rec.get("number", ""),
                             rec.get("name", ""), rec.get("teacher", ""),
                             rec.get("note", ""), rec.get("phrase", "")])
        body = "\ufeff" + buf.getvalue()
        ctx.log("导出叫号记录 %d 条" % len(calls))
        return Response(body, mimetype="text/csv; charset=utf-8", headers={
            "Content-Disposition": 'attachment; filename="calls-%s.csv"' % _today(),
        })

    def on_call(record):
        _bump(ctx, "call", record or {})

    def on_message(record):
        _bump(ctx, "message", record or {})

    ctx.hook("call.after", on_call)
    ctx.hook("message.after", on_message)
    ctx.blueprint(bp)
    ctx.log("叫号统计已就绪（今日 %d 次，累计 %d 次）"
            % (_load(ctx).get("today", 0), _load(ctx).get("total", 0)))
