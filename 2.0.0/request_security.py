# -*- coding: utf-8 -*-
"""跨站写请求来源校验（CSRF / 跨站表单防护）。

浏览器对跨站写请求会附带 Origin（表单 POST 也可能带 Referer 和
Sec-Fetch-Site）。这里只拒绝能明确判定为跨站的请求；不带任何浏览器来源
头的旧客户端、测试与服务器到服务器 Webhook 保持兼容。

本模块只校验“来源是否与当前 Host 同源”，不替代登录鉴权，也不替代
local 自动登录入口的 Host 校验（DNS rebinding 的 Host 边界在 login.py）。
"""

import functools
import functools
import json
from urllib.parse import urlsplit

from flask import jsonify, request


UNSAFE_METHODS = frozenset(("POST", "PUT", "PATCH", "DELETE"))
_DEFAULT_PORTS = {"http": 80, "https": 443}


def _normalise_host(host):
    host = (host or "").strip().lower()
    if host.endswith("."):
        host = host[:-1]
    return host


def _origin_tuple(scheme, hostname, port):
    scheme = (scheme or "").lower()
    if scheme not in _DEFAULT_PORTS:
        return None
    host = _normalise_host(hostname)
    if not host:
        return None
    if port is None:
        port = _DEFAULT_PORTS[scheme]
    if not isinstance(port, int) or port < 1 or port > 65535:
        return None
    return (scheme, host, port)


def _request_origin():
    """返回当前请求 Host 的规范 origin；Host 非法时返回 None。"""
    scheme = (request.scheme or "").lower()
    # 反向代理/隧道在边缘终止 TLS 时，WSGI 看到的是 http；仅当对端是
    # 已配置的受信代理时才采信 X-Forwarded-Proto（与 security 模块一致）。
    # 否则浏览器发来的 https Origin 会被误判为跨源，正常保存设置全部 403。
    raw_host = request.host or ""
    if scheme != "https" or raw_host:
        try:
            import security
            if scheme != "https" and security.is_secure_request():
                scheme = "https"
            # 受信隧道/反代可能把 Host 改为回环监听地址，同时用
            # X-Forwarded-Host 给出浏览器实际访问的主机名。只信 security
            # 已认定对端受信的请求头，不能直接采信任意客户端伪造的值。
            fwd_host = security.forwarded_host()
            if fwd_host:
                raw_host = fwd_host
        except Exception:
            pass
    if not raw_host or any(ch.isspace() for ch in raw_host):
        return None
    try:
        parsed = urlsplit("%s://%s" % (scheme, raw_host))
        if parsed.username is not None or parsed.password is not None:
            return None
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            return None
        return _origin_tuple(parsed.scheme, parsed.hostname, parsed.port)
    except (TypeError, ValueError):
        return None


def _parse_origin_header(value):
    """解析 Origin（必须只含 scheme://host[:port]，不接受 null/多值）。"""
    if not value or value != value.strip() or any(ch.isspace() for ch in value):
        return None
    if value.lower() == "null":
        return None
    try:
        parsed = urlsplit(value)
        if parsed.username is not None or parsed.password is not None:
            return None
        if parsed.path not in ("", "/") or parsed.query or parsed.fragment:
            return None
        return _origin_tuple(parsed.scheme, parsed.hostname, parsed.port)
    except (TypeError, ValueError):
        return None


def _parse_referer(value):
    """从 Referer 提取 origin；允许路径/查询/片段，但必须为 http(s) URL。"""
    if not value or value != value.strip() or any(ch.isspace() for ch in value):
        return None
    try:
        parsed = urlsplit(value)
        if parsed.username is not None or parsed.password is not None:
            return None
        return _origin_tuple(parsed.scheme, parsed.hostname, parsed.port)
    except (TypeError, ValueError):
        return None


def _forbidden(message):
    return jsonify({"ok": False, "error": message}), 403


def check_write_origin():
    """Flask before_request：拒绝来源明确跨站的非安全方法请求。

    - Origin 存在：必须与当前 Host 同源（scheme/host/port 均一致）。
    - Referer 存在：其 origin 同样必须同源。
    - Sec-Fetch-Site：只接受 same-origin / none；same-site 也拒绝，
      因为同站不同源（例如另一个子域或端口）仍可发起跨源写请求。
    - 三者都缺失：兼容旧浏览器、自动化脚本、外部 Webhook 的无头调用。
      这类请求无法由中间件与普通非浏览器客户端区分，仍须依赖各接口
      自己的登录/Token/签名校验。
    """
    if (request.method or "").upper() not in UNSAFE_METHODS:
        return None

    target = _request_origin()
    if target is None:
        return _forbidden("无法校验请求来源，已拒绝该写操作")

    fetch_site = (request.headers.get("Sec-Fetch-Site") or "").strip().lower()
    if fetch_site and fetch_site not in ("same-origin", "none"):
        return _forbidden("已拒绝跨站写请求")

    if "Origin" in request.headers:
        if _parse_origin_header(request.headers.get("Origin", "")) != target:
            return _forbidden("已拒绝跨站写请求：Origin 与当前站点不同源")

    if "Referer" in request.headers:
        if _parse_referer(request.headers.get("Referer", "")) != target:
            return _forbidden("已拒绝跨站写请求：Referer 与当前站点不同源")

    return None


def websocket_origin_allowed():
    """Validate the handshake Origin for browser WebSockets.

    SameSite cookies do not stop a sibling subdomain from opening a WebSocket
    to this server. Browsers therefore must present an Origin that exactly
    matches the request target. Non-browser clients that do not send Origin
    are accepted only when they authenticate with a paired device token.
    An Origin header is checked even when a token is present.
    """
    target = _request_origin()
    origin = request.headers.get("Origin")
    if origin is None:
        token = (request.headers.get("X-Auth-Token")
                 or request.args.get("token") or "")
        if not token:
            return False
        try:
            import auth
            return bool(auth.verify_token(token))
        except Exception:
            return False
    parsed = _parse_origin_header(origin)
    return target is not None and parsed is not None and parsed == target


def guard_websocket(handler):
    """Reject disallowed WebSocket handshakes before any handler side effect."""
    @functools.wraps(handler)
    def wrapped(ws, *args, **kwargs):
        if not websocket_origin_allowed():
            try:
                ws.send(json.dumps({"ok": False, "error": "WebSocket 来源校验失败"},
                                   ensure_ascii=False))
            except Exception:
                pass
            try:
                ws.close(1008, "origin not allowed")
            except Exception:
                try:
                    ws.close()
                except Exception:
                    pass
            return None
        return handler(ws, *args, **kwargs)
    return wrapped


def login_or_device_required(fn):
    """会话或旧设备令牌二选一；匿名（包括本机匿名）不放行。

    旧设备令牌只接受 X-Auth-Token / ?token 且必须通过 auth.verify_token，
    不回退到 check_access 的本机匿名放行。login 提供同名装饰器时优先使用，
    以保持各路由的鉴权语义一致。
    """
    try:
        import login
        helper = getattr(login, "login_or_device_required", None)
        if callable(helper):
            return helper(fn)
    except Exception:
        pass

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            import login
            if login.current_user() is not None:
                return fn(*args, **kwargs)
        except Exception:
            pass
        token = (request.headers.get("X-Auth-Token")
                 or request.args.get("token") or "")
        if token:
            try:
                import auth
                if auth.verify_token(token):
                    return fn(*args, **kwargs)
            except Exception:
                pass
        return jsonify({"ok": False, "need_login": True,
                        "error": "请先登录"}), 401
    return wrapper
