# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 OYCOMO
# SPDX-License-Identifier: MIT
"""叫号推送 —— 功能插件（GPL-3.0-or-later）

把「叫号成功」这件事推到群机器人，老师不用盯着教室电脑也能收到通知：

    * 企业微信 / 钉钉 / 飞书 群机器人的 text 消息，或「通用 JSON」（整条记录 POST 出去）；
    * 文本消息（/api/message）可选一起推；
    * 页面 /x/webhook-notify/ 看状态、发测试消息、清空最近记录。

设计原则：钩子只做「尽力而为」的推送。地址没填、网络不通、对方返回错误，都只写
日志 + 记一条失败记录，**绝不抛异常**——推送失败不能影响叫号本身。

    def register(ctx):
        ctx.nav(...)                 # 顶部工具栏按钮
        ctx.style("webhook.css")     # 自带样式
        ctx.hook("call.after", ...)  # 叫号后推送
        ctx.hook("message.after", ...)
        ctx.blueprint(bp)            # /x/webhook-notify/...
"""
import re
import time
from urllib.parse import urlencode

from flask import Blueprint, jsonify, redirect, request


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


STORE_KEY = "records"           # ctx.store 里存最近推送记录的键
MAX_RECORDS = 20               # 页面/存储里保留多少条
PAGE_URL = "/x/webhook-notify/"
FORMATS = ["通用 JSON", "企业微信", "钉钉", "飞书"]
DEFAULT_TEMPLATE = "{number}号 {name} 请到 {teacher} 办公室 {note}"
NOT_CONFIGURED = "未配置 Webhook 地址"

#: 进程内小状态：未配置只告警一次，避免每次叫号都刷日志
_STATE = {"warned_unconfigured": False}


# ---------------------------------------------------------------------------
# 小工具
# ---------------------------------------------------------------------------
def _now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _short(text, limit=200):
    """压成一行并截断，日志/表格里好看一点。"""
    text = " ".join(str(text or "").split())
    return text[:limit]


def _mask_url(url):
    """页面上只露协议+域名，机器人 token 不摊在浏览器里。"""
    text = str(url or "").strip()
    if not text:
        return ""
    m = re.match(r"^([a-z][a-z0-9+.\-]*://[^/?#]+)", text, re.I)
    if not m:
        return text[:24] + "…"
    return m.group(1) + "/…"


def _truthy(value):
    if isinstance(value, str):
        return value.strip().lower() in ("1", "true", "yes", "on", "y")
    return bool(value)


# ---------------------------------------------------------------------------
# 文本与请求体
# ---------------------------------------------------------------------------
def _render_text(ctx, record):
    """按「文本模板」生成要推送的文字；模板写坏了就退回默认模板。"""
    values = {
        "number": str(record.get("number") or ""),
        "name": str(record.get("name") or ""),
        "teacher": str(record.get("teacher") or ""),
        "note": str(record.get("note") or ""),
        "time": str(record.get("time") or _now()),
    }
    tpl = str(ctx.setting("template", "") or "").strip() or DEFAULT_TEMPLATE
    try:
        text = tpl.format(**values)
    except (KeyError, IndexError, ValueError):
        # 占位符写错（{foo}、{}、{n:bad}）不该让叫号报错，退回默认模板
        text = DEFAULT_TEMPLATE.format(**values)
    return _short(text, 500)


def _build_body(fmt, text, record, event):
    """按「消息格式」组装请求体。"""
    if fmt in ("企业微信", "钉钉"):
        return {"msgtype": "text", "text": {"content": text}}
    if fmt == "飞书":
        return {"msg_type": "text", "content": {"text": text}}
    return {
        "event": str(event or "call"),
        "time": str(record.get("time") or ""),
        "number": str(record.get("number") or ""),
        "name": str(record.get("name") or ""),
        "teacher": str(record.get("teacher") or ""),
        "note": str(record.get("note") or ""),
        "phrase": str(record.get("phrase") or ""),
        "text": text,
    }


def _business_error(fmt, resp):
    """群机器人习惯 HTTP 200 + errcode/code 表示失败，单独挑出来。"""
    if not isinstance(resp, dict):
        return ""
    if fmt in ("企业微信", "钉钉"):
        code = resp.get("errcode")
        if code not in (None, 0, "0"):
            return _short("errcode=%s %s" % (code, resp.get("errmsg") or ""), 200)
    if fmt == "飞书":
        code = resp.get("code")
        if code not in (None, 0, "0"):
            return _short("code=%s %s" % (code, resp.get("msg") or ""), 200)
    return ""


def _push(ctx, text, record, event="call"):
    """真正发出去。返回 (ok, error)；网络/配置异常全部在这里吃掉。"""
    url = str(ctx.setting("url", "") or "").strip()
    if not url:
        return False, NOT_CONFIGURED
    _STATE["warned_unconfigured"] = False

    fmt = str(ctx.setting("format", "通用 JSON") or "通用 JSON")
    try:
        timeout = int(ctx.setting("timeout", 5) or 5)
    except Exception:
        timeout = 5
    timeout = max(2, min(20, timeout))

    body = _build_body(fmt, text, record, event)
    try:
        resp = ctx.http_post_json(url, body, timeout=timeout)
    except Exception as exc:
        err = _short(exc, 200) or exc.__class__.__name__
        ctx.warn("推送失败（%s）：%s" % (fmt, err))
        return False, err

    err = _business_error(fmt, resp)
    if err:
        ctx.warn("推送被拒绝（%s）：%s" % (fmt, err))
        return False, err
    ctx.log("已推送（%s）：%s" % (fmt, _short(text, 120)))
    return True, ""


# ---------------------------------------------------------------------------
# 最近推送记录（ctx.store）
# ---------------------------------------------------------------------------
def _load_records(ctx):
    data = ctx.store.get(STORE_KEY, [])
    if not isinstance(data, list):
        data = []
    out = []
    for item in data[:MAX_RECORDS]:
        if not isinstance(item, dict):
            continue
        out.append({
            "time": str(item.get("time") or ""),
            "ok": bool(item.get("ok")),
            "error": str(item.get("error") or ""),
            "text": str(item.get("text") or ""),
        })
    return out


def _add_record(ctx, ok, error, text):
    try:
        items = _load_records(ctx)
        items.insert(0, {"time": _now(), "ok": bool(ok),
                         "error": _short(error, 300), "text": _short(text, 300)})
        ctx.store.set(STORE_KEY, items[:MAX_RECORDS])
    except Exception as exc:
        # 记录写不进去也只是少一条日志，不能影响叫号
        try:
            ctx.warn("写推送记录失败：%s" % exc)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 钩子
# ---------------------------------------------------------------------------
def _warn_unconfigured(ctx):
    if _STATE["warned_unconfigured"]:
        return
    _STATE["warned_unconfigured"] = True
    ctx.warn("还没有配置 Webhook 地址，叫号不会推送（到「插件管理 → 叫号推送 → 设置」里填）")


def _make_hooks(ctx):
    def on_call(record):
        """叫号成功后推送（url 为空直接返回，只记一次「未配置」）。"""
        try:
            data = dict(record or {})
            if not str(ctx.setting("url", "") or "").strip():
                _warn_unconfigured(ctx)
                return
            text = _render_text(ctx, data)
            ok, err = _push(ctx, text, data, "call")
            _add_record(ctx, ok, err, text)
        except Exception as exc:
            # 兜底：钩子里的任何意外都不许冒泡到主流程
            try:
                ctx.warn("叫号推送钩子异常（已忽略）：%s" % exc)
            except Exception:
                pass

    def on_message(record):
        """文本消息推送（需要打开「文本消息也推送」）。"""
        try:
            data = dict(record or {})
            if not _truthy(ctx.setting("send_messages", False)):
                return
            if not str(ctx.setting("url", "") or "").strip():
                _warn_unconfigured(ctx)
                return
            text = _short(data.get("phrase") or data.get("text")
                          or data.get("message") or "", 500)
            if not text:
                return
            ok, err = _push(ctx, text, data, "message")
            _add_record(ctx, ok, err, text)
        except Exception as exc:
            try:
                ctx.warn("消息推送钩子异常（已忽略）：%s" % exc)
            except Exception:
                pass

    return on_call, on_message


# ---------------------------------------------------------------------------
# 页面与接口
# ---------------------------------------------------------------------------
def _back(ok, message):
    """表单提交后回到插件页面，用查询参数带一句提示（模板里不写内联 JS）。"""
    query = urlencode({"ok": "1" if ok else "0", "msg": message})
    return redirect("%s?%s" % (PAGE_URL, query), code=303)


def _make_blueprint(ctx):
    bp = Blueprint("ccp_webhook_notify", __name__)

    @bp.route("/")
    def page():
        values = ctx.settings
        user = ctx.current_user() or {}
        records = _load_records(ctx)
        return render_page(
            ctx, "page.html",
            records=records,
            configured=bool(str(values.get("url") or "").strip()),
            masked_url=_mask_url(values.get("url")),
            is_admin=bool(user.get("is_admin")),
            formats=FORMATS,
            flash_ok=request.args.get("ok") != "0",
            flash=request.args.get("msg", ""),
        )

    @bp.route("/test", methods=["POST"])
    def test_api():
        """用当前设置发一条测试消息；表单提交回页面，其它情况返回 JSON。"""
        is_form = bool(request.form.get("next"))
        sample = {
            "number": "1",
            "name": "张三",
            "teacher": "王老师",
            "note": "（测试）",
            "time": _now(),
            "phrase": "这是一条测试消息",
        }
        text = "【测试】" + _render_text(ctx, sample)
        ok, err = False, ""
        try:
            ok, err = _push(ctx, text, sample, "test")
        except Exception as exc:
            err = _short(exc, 200)
        _add_record(ctx, ok, err, text)
        if is_form:
            return _back(ok, "测试消息已发送" if ok else ("发送失败：%s" % (err or "未知错误")))
        return jsonify({"ok": bool(ok), "error": err, "text": text})

    @bp.route("/clear", methods=["POST"])
    def clear_api():
        """清空最近推送记录。"""
        removed = len(_load_records(ctx))
        try:
            ctx.store.set(STORE_KEY, [])
        except Exception as exc:
            if request.form.get("next"):
                return _back(False, "清空失败：%s" % exc)
            return jsonify({"ok": False, "error": str(exc)})
        ctx.log("已清空推送记录（%d 条）" % removed)
        if request.form.get("next"):
            return _back(True, "已清空 %d 条推送记录" % removed)
        return jsonify({"ok": True, "cleared": removed})

    @bp.route("/save", methods=["POST"])
    def save_api():
        """页面上的设置表单：只有管理员能保存。"""
        user = ctx.current_user() or {}
        if not user.get("is_admin"):
            return _back(False, "只有管理员可以修改推送设置")
        values = {
            "url": request.form.get("url", ""),
            "format": request.form.get("format", "通用 JSON"),
            "template": request.form.get("template", ""),
            "send_messages": _truthy(request.form.get("send_messages")),
            "timeout": request.form.get("timeout", "5"),
        }
        try:
            ctx.save_settings(values)
        except Exception as exc:
            return _back(False, "保存失败：%s" % exc)
        try:
            ctx.audit("webhook_save_settings", "更新叫号推送设置")
        except Exception:
            pass
        return _back(True, "设置已保存")

    return bp


# ---------------------------------------------------------------------------
# register
# ---------------------------------------------------------------------------
def register(ctx):
    ctx.nav("叫号推送", PAGE_URL, icon="📮", order=40)
    ctx.style("webhook.css")

    on_call, on_message = _make_hooks(ctx)
    ctx.hook("call.after", on_call)
    ctx.hook("message.after", on_message)
    ctx.blueprint(_make_blueprint(ctx))

    values = ctx.settings
    ctx.log("叫号推送已就绪（格式：%s，地址：%s，文本消息：%s）"
            % (values.get("format") or "通用 JSON",
               "已配置" if str(values.get("url") or "").strip() else "未配置",
               "推送" if values.get("send_messages") else "不推送"))
