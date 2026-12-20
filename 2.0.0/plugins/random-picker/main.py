# -*- coding: utf-8 -*-
"""随机点名 —— 功能插件示例（GPL-3.0-or-later）

演示的东西：
  * register(ctx) 里注册导航按钮、主页卡片、蓝图、静态资源
  * ctx.settings / ctx.store / ctx.roster / ctx.calls / ctx.say
  * 用 ctx.render 渲染自带模板，页面模板里能拿到 {{ plugin }} / {{ settings }}
"""
import random
import time

from flask import Blueprint, jsonify

STATE_KEY = "picker"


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


def _now_text():
    return time.strftime("%H:%M:%S")


def _load_state(ctx):
    data = ctx.store.get(STATE_KEY, {}) or {}
    if data.get("day") != _today():
        data = {"day": _today(), "picked": [], "history": [], "round": 1}
        ctx.store.set(STATE_KEY, data)
    data.setdefault("picked", [])
    data.setdefault("history", [])
    data.setdefault("round", 1)
    return data


def _save_state(ctx, data):
    data["history"] = data.get("history", [])[:60]
    ctx.store.set(STATE_KEY, data)
    return data


def _base_pool(ctx):
    """按"抽选范围"过滤后的候选名单（还没去掉本轮抽过的）。"""
    roster = ctx.roster.all()
    if str(ctx.setting("pool", "全班")) == "今天没叫过":
        try:
            called = set(str(r.get("number")) for r in ctx.calls.today())
        except Exception:
            called = set()
        roster = [it for it in roster if str(it.get("number")) not in called]
    return roster


def _candidates(ctx, state):
    roster = _base_pool(ctx)
    picked = set(str(x) for x in state.get("picked", []))
    if ctx.setting("avoid_repeat", True):
        roster = [it for it in roster if str(it.get("number")) not in picked]
    return roster


def register(ctx):
    bp = Blueprint("ccp_random_picker", __name__)

    ctx.nav("随机点名", "/x/random-picker/", icon="🎲", order=10)
    # when=：设置里关掉"主页显示卡片"后立刻生效，不用重启
    ctx.widget(template="widget.html", title="随机点名", order=20,
               when=lambda: ctx.setting("show_widget", True))
    ctx.style("picker.css")
    ctx.script("picker.js")

    def public_state():
        state = _load_state(ctx)
        total = len(_base_pool(ctx))
        left = len(_candidates(ctx, state))
        last = (state.get("history") or [{}])[0]
        return {
            "ok": True,
            "day": state["day"],
            "round": state["round"],
            "total": total,
            "left": left,
            "picked": len(state.get("picked") or []),
            "last": last,
            "history": state.get("history")[:20],
        }

    @bp.route("/")
    def page():
        return render_page(ctx, "page.html", state=public_state())

    @bp.route("/state")
    def state_api():
        return jsonify(public_state())

    @bp.route("/draw", methods=["POST"])
    def draw_api():
        roster = ctx.roster.all()
        if not roster:
            return jsonify({"ok": False,
                            "error": "名单是空的，先到「名条管理」导入学生"}), 400
        state = _load_state(ctx)
        new_round = False
        cands = _candidates(ctx, state)
        if not cands and ctx.setting("avoid_repeat", True):
            # 一轮抽完了：清空本轮记录再抽
            state["picked"] = []
            state["round"] = int(state.get("round") or 1) + 1
            new_round = True
            cands = _candidates(ctx, state)
        if not cands:
            return jsonify({"ok": False,
                            "error": "没有可抽的人了（「今天没叫过」的范围已经空啦）"}), 400

        picked = random.choice(cands)
        number = str(picked.get("number") or "")
        name = str(picked.get("name") or "")
        state["picked"] = list(state.get("picked") or []) + [number]
        record = {"number": number, "name": name, "time": _now_text(),
                  "round": state["round"]}
        state["history"] = [record] + list(state.get("history") or [])
        _save_state(ctx, state)

        if ctx.setting("speak", False):
            try:
                ctx.say("请 %s 同学回答" % (name or number))
            except Exception as exc:
                ctx.warn("语音播报失败：%s" % exc)

        total = len(_base_pool(ctx))
        left = len(_candidates(ctx, state))
        return jsonify({"ok": True, "number": number, "name": name,
                        "round": state["round"], "new_round": new_round,
                        "left": left, "total": total,
                        "picked": len(state["picked"]),
                        "history": state["history"][:20]})

    @bp.route("/reset", methods=["POST"])
    def reset_api():
        state = _load_state(ctx)
        state["picked"] = []
        state["history"] = []
        state["round"] = 1
        _save_state(ctx, state)
        ctx.log("已重置本轮抽选")
        return jsonify({"ok": True, "state": public_state()})

    ctx.blueprint(bp)
    ctx.log("随机点名已就绪（范围：%s，不重复：%s）"
            % (ctx.setting("pool", "全班"),
               "是" if ctx.setting("avoid_repeat", True) else "否"))
