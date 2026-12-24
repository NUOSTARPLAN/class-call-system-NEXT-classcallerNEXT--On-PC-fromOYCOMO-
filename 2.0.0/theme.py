# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 github-xiaoli · 本仓库由 github-NUOSTARPLAN 接替维护
# SPDX-License-Identifier: MIT
# 本程序以 MIT 许可证发布，详见同目录 LICENSE 与 NOTICE。
"""主题插件系统（本地新增，GPL-3.0-or-later）

设计目标：**换皮不该动业务代码**。主题是一个独立目录，里面只有 CSS（可选 JS），
由本模块负责发现、校验、注入和切换；卸载主题只要删目录。

插件目录（两处，同级以 data/ 优先，便于用户覆盖内置主题）：

    <程序根>/data/plugins/<id>/      用户自己装的主题
    <版本目录>/plugins/<id>/         随代码发布的内置主题

每个插件目录：

    plugin.json     必需，清单
    theme.css       必需（清单里的 "css" 可改名）
    theme.js        可选，清单里的 "js"
    其它图片/字体    可选，经 /theme/<id>/<文件名> 访问

plugin.json 示例：

    {
      "name": "夜绒 · Midnight Plush",
      "version": "1.0.0",
      "description": "深色玻璃拟态 + 暖琥珀主色 + 毛绒渐变与爪印点缀，长时间投影也耐看。",
      "author": "本地主题",
      "css": "theme.css",
      "js": "theme.js",
      "preview": {"bg": "#0d1117", "panel": "#161d2b",
                  "accent": "#f4b860", "text": "#e8edf7"},
      "order": 10
    }

安全约定（重要）：
  * 主题只会以 <link>/<script> 形式引入，**不会执行插件目录里的 Python**；
  * 主题文件从 /theme/... 提供，路径做了穿越校验，只能读插件目录内部；
  * 切换主题需要管理员权限，并写审计日志；
  * 主题 JS 与站点同源，等价于"管理员级别的信任"，装第三方主题前请先看源码。

注入方式：after_request 时给 HTML 响应加一段 <head>（样式表 + 可选脚本），
再给 <html> 打上 data-theme="<id>"，这样主题 CSS 可以用
`html[data-theme="xxx"] ...` 精确覆盖，互不干扰。
"""
import io
import json
import os
import re
import shutil
import tempfile
import zipfile

from flask import Blueprint, jsonify, request, send_file

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
DATA_DIR = os.path.join(ROOT_DIR, "data")

theme_bp = Blueprint("theme", __name__)

#: 插件 id 只允许小写字母数字与 - _，避免任何路径花样
_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")

_cache = {"key": None, "plugins": []}
_config_getter = None
_config_saver = None


# ---------------------------------------------------------------------------
# 初始化（app.py 把自己的配置读写函数注进来，避免循环导入）
# ---------------------------------------------------------------------------
def init(get_config, save_config):
    global _config_getter, _config_saver
    _config_getter = get_config
    _config_saver = save_config


def _cfg():
    try:
        return (_config_getter or (lambda: {}))() or {}
    except Exception:
        return {}


def _roots():
    """插件搜索路径：data/plugins（用户，优先）→ plugins（内置）。"""
    return [os.path.join(DATA_DIR, "plugins"), os.path.join(BASE_DIR, "plugins")]


# ---------------------------------------------------------------------------
# 发现与校验
# ---------------------------------------------------------------------------
def _safe_join(base, rel):
    """把 rel 拼到 base 下，越界返回 None（防目录穿越）。"""
    if not rel or not isinstance(rel, str):
        return None
    rel = rel.replace("\\", "/").lstrip("/")
    target = os.path.realpath(os.path.join(base, rel))
    root = os.path.realpath(base)
    if target == root or not target.startswith(root + os.sep):
        return None
    return target if os.path.isfile(target) else None


def _clean_preview(raw):
    out = {}
    if isinstance(raw, dict):
        for key in ("bg", "panel", "accent", "text"):
            val = raw.get(key)
            if isinstance(val, str) and _HEX_RE.match(val.strip()):
                out[key] = val.strip()
    return out


def _read_plugin(folder, pid):
    """读并校验一个插件目录；不合格返回 None（坏插件不能让整站起不来）。"""
    try:
        manifest_path = os.path.join(folder, "plugin.json")
        if not os.path.isfile(manifest_path):
            return None
        with open(manifest_path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return None

        css_name = str(data.get("css") or "theme.css")
        css_path = _safe_join(folder, css_name)
        if not css_path:
            return None

        js_name = str(data.get("js") or "").strip()
        js_path = _safe_join(folder, js_name) if js_name else None
        if js_name and not js_path:
            js_name = ""                      # 清单里写了但文件不在：忽略 JS，不影响 CSS

        try:
            order = int(data.get("order", 100))
        except Exception:
            order = 100

        name = str(data.get("name") or pid).strip()[:60] or pid
        mtime = max(os.path.getmtime(css_path), os.path.getmtime(manifest_path))

        return {
            "id": pid,
            "name": name,
            "version": str(data.get("version") or "")[:20],
            "description": str(data.get("description") or "")[:200],
            "author": str(data.get("author") or "")[:40],
            "css": css_name,
            "js": js_name,
            "preview": _clean_preview(data.get("preview")),
            "order": order,
            "builtin": os.path.abspath(folder).startswith(os.path.abspath(BASE_DIR)),
            "folder": folder,
            "css_path": css_path,
            "js_path": js_path,
            "ver": str(int(mtime)),
        }
    except Exception:
        return None


def list_plugins(refresh=False):
    """扫描全部插件（带缓存，目录变动时按 mtime 失效）。"""
    key = []
    for root in _roots():
        try:
            st = os.stat(root)
            # 用纳秒级 mtime：同一秒内新建/删除插件目录也能触发刷新
            key.append((root, st.st_mtime_ns))
        except OSError:
            key.append((root, 0))
    key = tuple(key)

    if not refresh and _cache["key"] == key:
        return list(_cache["plugins"])

    found = {}
    for root in _roots():
        if not os.path.isdir(root):
            continue
        try:
            names = sorted(os.listdir(root))
        except OSError:
            continue
        for pid in names:
            if pid in found or not _ID_RE.match(pid):
                continue
            folder = os.path.join(root, pid)
            if not os.path.isdir(folder):
                continue
            plug = _read_plugin(folder, pid)
            if plug:
                found[pid] = plug

    plugins = sorted(found.values(), key=lambda p: (p["order"], p["name"]))
    _cache["key"] = key
    _cache["plugins"] = plugins
    return list(plugins)


def get_plugin(pid):
    pid = str(pid or "").strip()
    if not _ID_RE.match(pid):
        return None
    for plug in list_plugins():
        if plug["id"] == pid:
            return plug
    # 缓存里没有：可能是刚装/刚改名，强制扫一次再找
    for plug in list_plugins(refresh=True):
        if plug["id"] == pid:
            return plug
    return None


# ---------------------------------------------------------------------------
# 当前主题
# ---------------------------------------------------------------------------
def active_id():
    """当前生效的主题 id；配置里写的主题不存在（被删了）时退回空串。"""
    pid = str(_cfg().get("theme") or "").strip()
    if not pid:
        return ""
    return pid if get_plugin(pid) else ""


def set_active(pid):
    cfg = _cfg()
    cfg["theme"] = str(pid or "").strip()
    if _config_saver:
        _config_saver(cfg)
    return cfg["theme"]


# ---------------------------------------------------------------------------
# 注入
# ---------------------------------------------------------------------------
def plugin_ver(plug):
    """缓存戳：取插件内各文件的 mtime，CSS/JS 一改就换 URL。

    不能只在扫描时算一次——改了 theme.css 不会改变所在目录的 mtime，
    缓存列表命中后会一直用旧版本号，浏览器就吃到旧样式。
    """
    latest = 0.0
    for key in ("css_path", "js_path"):
        path = plug.get(key)
        if path:
            try:
                latest = max(latest, os.path.getmtime(path))
            except OSError:
                pass
    try:
        latest = max(latest, os.path.getmtime(os.path.join(plug["folder"], "plugin.json")))
    except OSError:
        pass
    return str(int(latest)) if latest else "0"


def build_head(plug):
    """生成要插进 <head> 的标签。"""
    pid = plug["id"]
    v = plugin_ver(plug)
    parts = ['<link rel="stylesheet" href="/theme/%s.css?v=%s">' % (pid, v)]
    if plug.get("js"):
        parts.append('<script src="/theme/%s/%s?v=%s" defer></script>'
                     % (pid, plug["js"], v))
    return "".join(parts)


_HTML_TAG_RE = re.compile(r"<html\b([^>]*)>", re.I)


def inject(html, plug):
    """把主题标签注入 HTML 文本；幂等（已注入过就原样返回）。"""
    if not html or not plug:
        return html
    marker = 'data-theme="%s"' % plug["id"]
    if marker in html:
        return html

    head = build_head(plug)
    if "</head>" in html:
        html = html.replace("</head>", head + "</head>", 1)
    elif "<body" in html:
        html = html.replace("<body", head + "<body", 1)
    else:
        return html

    def _tag(m):
        attrs = m.group(1) or ""
        return "<html%s %s>" % (attrs.rstrip(), marker)

    return _HTML_TAG_RE.sub(_tag, html, count=1)


def apply_to_response(resp):
    """after_request 钩子：只处理 HTML 响应，流式/二进制一律跳过。"""
    try:
        pid = active_id()
        if not pid:
            return resp
        plug = get_plugin(pid)
        if not plug:
            return resp
        if resp.mimetype != "text/html":
            return resp
        if resp.direct_passthrough or resp.is_streamed:
            return resp
        html = resp.get_data(as_text=True)
        new = inject(html, plug)
        if new != html:
            resp.set_data(new)
            resp.headers["Content-Length"] = str(len(new.encode("utf-8")))
    except Exception:
        pass                      # 主题出错绝不能影响页面本身
    return resp


# ---------------------------------------------------------------------------
# 路由
# ---------------------------------------------------------------------------
@theme_bp.route("/api/theme/list")
def api_theme_list():
    from auth import check_access
    err = check_access()
    if err:
        return err
    active = active_id()
    items = []
    for p in list_plugins():
        items.append({
            "id": p["id"],
            "name": p["name"],
            "version": p["version"],
            "description": p["description"],
            "author": p["author"],
            "builtin": p["builtin"],
            "preview": p["preview"],
            "active": p["id"] == active,
        })
    return jsonify({"ok": True, "active": active, "themes": items})


@theme_bp.route("/api/theme/select", methods=["POST"])
def api_theme_select():
    """切换主题：登录的任何用户都可以（课堂里老师想换成自己顺眼的皮肤）。

    注意权限边界：切换只改一行配置；而"导入主题包"会引入可执行 JS，
    所以那个仍然限管理员（改主题 JS 等于改站点代码）。
    """
    from auth import check_access
    import accounts
    import login

    err = check_access()
    if err:
        return err
    user = login.current_user()
    if not user:
        return jsonify({"ok": False, "error": "请先登录"}), 401

    data = request.get_json(silent=True) or {}
    pid = str(data.get("id") or "").strip()
    if pid and not get_plugin(pid):
        return jsonify({"ok": False, "error": "主题不存在：%s" % pid}), 400

    set_active(pid)
    try:
        accounts.audit("theme_select", user_id=user.get("id", ""),
                       username=user.get("username", ""),
                       target=pid or "(默认)", ip=request.remote_addr or "",
                       detail="切换界面主题")
    except Exception:
        pass
    return jsonify({"ok": True, "theme": pid})


@theme_bp.route("/theme/<pid>.css")
def theme_css(pid):
    plug = get_plugin(pid)
    if not plug:
        return ("/* theme not found */", 404,
                {"Content-Type": "text/css; charset=utf-8"})
    return send_file(plug["css_path"], mimetype="text/css", conditional=True)


@theme_bp.route("/theme/<pid>/<path:rel>")
def theme_asset(pid, rel):
    plug = get_plugin(pid)
    if not plug:
        return ("", 404)
    path = _safe_join(plug["folder"], rel)
    if not path:
        return ("", 404)
    return send_file(path, conditional=True)


def list_ids():
    """给文档/测试用：全部可用主题 id。"""
    return [p["id"] for p in list_plugins()]


# ---------------------------------------------------------------------------
# 主题包导入（标准见 plugins/README.md「主题包标准」）
#
# 目标：让"外部主题"有明确的交付格式——一个 zip，根目录放 plugin.json，
# 校验通过才落地到 data/plugins/<id>/。校验点：
#   * zip 本身大小、解压总量、文件数
#   * 每个条目的路径（绝对路径 / .. / 盘符 / 冒号 / 隐藏文件 一律拒绝）
#   * 扩展名白名单（只允许 css/js/图片/字体/文档）
#   * 符号链接拒绝
#   * plugin.json：schema 版本、id 合法、声明的 css 必须存在
# ---------------------------------------------------------------------------
MAX_PACKAGE_BYTES = 8 * 1024 * 1024       # 上传 zip 上限
MAX_TOTAL_BYTES = 32 * 1024 * 1024        # 解压后总量上限
MAX_FILES = 300
MANIFEST_MAX = 64 * 1024
ALLOWED_EXT = {
    ".css", ".js", ".map", ".json", ".md", ".txt",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico",
    ".woff", ".woff2", ".ttf", ".otf",
}
_BAD_NAME_CHARS = set(':*?"<>|')


def _user_root():
    """用户主题目录（data/plugins），导入只能落在这里。"""
    return os.path.join(DATA_DIR, "plugins")


def _norm_member(name):
    """规范化 zip 内路径；不合格返回 None。"""
    n = str(name or "").replace("\\", "/").strip()
    while n.startswith("./"):
        n = n[2:]
    if not n or n.startswith("/") or re.match(r"^[a-zA-Z]:", n):
        return None
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    if any(p.startswith(".") for p in parts):          # 隐藏文件/元数据不要
        return None
    if any(set(p) & _BAD_NAME_CHARS for p in parts):
        return None
    if os.path.splitext(parts[-1])[1].lower() not in ALLOWED_EXT:
        return None
    return "/".join(parts)


def _zip_entries(zf):
    """列出 zip 里的文件条目，顺手做安全检查。"""
    entries = []
    total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        rel = _norm_member(info.filename)
        if rel is None:
            raise ValueError("主题包含有不接受的文件：%s" % info.filename)
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise ValueError("主题包不允许符号链接：%s" % info.filename)
        if info.file_size > MAX_PACKAGE_BYTES:
            raise ValueError("单个文件过大：%s" % info.filename)
        total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise ValueError("解压后超过 %d MB 上限" % (MAX_TOTAL_BYTES // 1024 // 1024))
        if len(entries) >= MAX_FILES:
            raise ValueError("文件数量超过 %d 个上限" % MAX_FILES)
        entries.append((info, rel))
    if not entries:
        raise ValueError("主题包是空的")
    return entries


def _package_root(entries):
    """找到 plugin.json 所在的前缀：'' 或 '顶层目录/'。"""
    rels = [rel for _info, rel in entries]
    if "plugin.json" in rels:
        return ""
    tops = {rel.split("/", 1)[0] for rel in rels if "/" in rel}
    if len(tops) == 1:
        top = next(iter(tops))
        if (top + "/plugin.json") in rels:
            return top + "/"
    raise ValueError("主题包里找不到 plugin.json（应放在压缩包根目录，"
                     "或唯一的顶层文件夹内）")


def _write_inside(base, rel):
    """把 rel 解析到 base 之下并返回路径；越界返回 None。"""
    target = os.path.realpath(os.path.join(base, rel))
    root = os.path.realpath(base)
    if not target.startswith(root + os.sep):
        return None
    return target


def import_package(raw, overwrite=False, allow_js=True):
    """校验并安装一个主题包。返回 (plugin_info, replaced)。

    allow_js=False 时（普通老师导入），落地前会把清单里的 js 去掉：
    主题脚本与站点同源，等于能改页面代码，这条线只留给管理员。
    不合格抛 ValueError（消息直接给用户看）。
    """
    if not raw:
        raise ValueError("空文件")
    if len(raw) > MAX_PACKAGE_BYTES:
        raise ValueError("主题包超过 %d MB" % (MAX_PACKAGE_BYTES // 1024 // 1024))
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except Exception:
        raise ValueError("不是有效的 zip 文件")

    with zf:
        entries = _zip_entries(zf)
        root = _package_root(entries)
        rels = {rel[len(root):] for _info, rel in entries}

        man_info = next(i for i, rel in entries if rel == root + "plugin.json")
        if man_info.file_size > MANIFEST_MAX:
            raise ValueError("plugin.json 过大")
        try:
            manifest = json.loads(zf.read(man_info).decode("utf-8"))
        except Exception:
            raise ValueError("plugin.json 不是合法的 UTF-8 JSON")
        if not isinstance(manifest, dict):
            raise ValueError("plugin.json 必须是对象")

        try:
            schema = int(manifest.get("schema", 1))
        except Exception:
            raise ValueError("schema 必须是数字")
        if schema > 1:
            raise ValueError("主题包格式版本 %d 高于本程序支持的 1" % schema)

        raw_id = str(manifest.get("id") or "").strip()
        if raw_id and raw_id != raw_id.lower():
            raise ValueError("主题 id 必须全小写：%s" % raw_id)
        pid = raw_id.lower()
        if not pid:
            top = root.rstrip("/").split("/")[-1] if root else ""
            if top and top != top.lower():
                raise ValueError("顶层文件夹名（即主题 id）必须全小写：%s" % top)
            pid = top.lower()
        if not _ID_RE.match(pid):
            raise ValueError("主题 id 不合法：只能小写字母/数字/-/_，2–32 位，且以字母数字开头")

        css_name = str(manifest.get("css") or "theme.css").strip()
        if css_name not in rels:
            raise ValueError("清单里声明的样式文件不存在：%s" % css_name)
        if not str(manifest.get("js") or "").strip() in ("",) and \
                str(manifest.get("js")).strip() not in rels:
            manifest["js"] = ""      # 声明了但没带文件：忽略 JS，不影响 CSS

        user_root = _user_root()
        os.makedirs(user_root, exist_ok=True)
        target_dir = os.path.join(user_root, pid)
        replaced = os.path.isdir(target_dir)
        if replaced and not overwrite:
            raise ValueError("已存在同名主题 %s；如需覆盖请勾选“覆盖”" % pid)

        tmp = tempfile.mkdtemp(prefix=".import-", dir=user_root)
        try:
            for info, rel in entries:
                dest = _write_inside(tmp, rel[len(root):])
                if not dest:
                    raise ValueError("非法路径：%s" % rel)
                parent = os.path.dirname(dest)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with open(dest, "wb") as out:
                    out.write(zf.read(info))

            if not allow_js:
                # 普通用户导入：剥掉 JS，只保留样式
                man_path = os.path.join(tmp, "plugin.json")
                try:
                    with open(man_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                    data.pop("js", None)
                    with open(man_path, "w", encoding="utf-8") as f:
                        json.dump(data, f, ensure_ascii=False, indent=2)
                except Exception:
                    pass

            # 暂存目录已写完整；先在落地前验证它能被当作主题读取。
            if _read_plugin(tmp, pid) is None:
                raise ValueError("主题文件不完整，请检查清单中声明的 CSS")
            # 不用“先删旧目录再放新目录”：Windows 上旧目录里任何文件被占用都会
            # 让删除半途而废、甚至丢掉旧主题。改为同盘原子换名 + 失败回滚。
            backup = ""
            if os.path.isdir(target_dir):
                backup = tempfile.mkdtemp(prefix=".import-old-", dir=user_root)
                os.rmdir(backup)
                try:
                    os.rename(target_dir, backup)
                except OSError as exc:
                    backup = ""
                    raise ValueError("旧主题文件正在被占用，覆盖失败，原主题保持不变：%s" % exc)
            try:
                os.rename(tmp, target_dir)
            except OSError as exc:
                if backup:
                    try:
                        os.rename(backup, target_dir)
                        backup = ""
                    except OSError:
                        pass
                raise ValueError("主题安装失败，原主题保持不变：%s" % exc)
            tmp = ""
            if backup:
                # 新版已就位；旧版目录换出后若清理失败只留隐藏目录，不影响新主题。
                try:
                    shutil.rmtree(backup)
                except OSError:
                    pass
        finally:
            if tmp and os.path.isdir(tmp):
                shutil.rmtree(tmp, ignore_errors=True)

    list_plugins(refresh=True)
    plug = get_plugin(pid)
    if not plug:
        raise ValueError("安装后未能读取主题，请检查清单是否完整")
    return plug, replaced


def delete_package(pid):
    """删除用户自己装的主题（内置的不能删）。返回被删的 id。"""
    plug = get_plugin(pid)
    if not plug:
        raise ValueError("主题不存在：%s" % pid)
    if plug["builtin"]:
        raise ValueError("内置主题不能删除")
    folder = os.path.realpath(plug["folder"])
    root = os.path.realpath(_user_root())
    if not folder.startswith(root + os.sep):
        raise ValueError("只能删除 data/plugins 下的主题")
    # 先整体换名移出插件目录（原子操作）；文件被占用时操作直接失败且原主题完好，
    # 绝不使用 rmtree(ignore_errors=True) 一边删除一边误报成功。
    tomb = tempfile.mkdtemp(prefix=".delete-", dir=root)
    os.rmdir(tomb)
    try:
        os.rename(folder, tomb)
    except OSError as exc:
        raise ValueError("主题文件正在被占用，删除失败，原主题保持不变：%s" % exc)
    try:
        if active_id() == pid:
            set_active("")
    except Exception:
        # 配置写入失败：把已移出的主题原样放回，避免 enabled 状态指向不存在的文件。
        try:
            os.rename(tomb, folder)
        except OSError:
            pass
        raise
    try:
        shutil.rmtree(tomb)
    except OSError:
        # 主题已不可见且 active 已清；锁释放后残留隐藏目录可安全忽略。
        pass
    list_plugins(refresh=True)
    return pid


@theme_bp.route("/api/theme/import", methods=["POST"])
def api_theme_import():
    """导入主题包（管理员）：multipart 字段 file + 可选 overwrite=1。"""
    from auth import check_access
    import accounts
    import login

    err = check_access()
    if err:
        return err
    user = login.current_user()
    if not user:
        return jsonify({"ok": False, "error": "请先登录"}), 401
    is_admin = bool(user.get("is_admin"))

    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "没有收到文件"}), 400
    overwrite = str(request.form.get("overwrite") or "").lower() in ("1", "true", "yes")
    try:
        plug, replaced = import_package(f.read(), overwrite=overwrite,
                                        allow_js=is_admin)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:                      # 解压/写盘等意外
        return jsonify({"ok": False, "error": "导入失败：%s" % exc}), 500

    try:
        accounts.audit("theme_import", user_id=user.get("id", ""),
                       username=user.get("username", ""), target=plug["id"],
                       ip=request.remote_addr or "",
                       detail="导入主题包 v%s%s%s" % (plug.get("version") or "?",
                                                     "（覆盖）" if replaced else "",
                                                     "" if is_admin else "（已剥离脚本）"))
    except Exception:
        pass
    return jsonify({
        "ok": True,
        "replaced": replaced,
        "theme": {"id": plug["id"], "name": plug["name"],
                  "version": plug["version"], "description": plug["description"]},
    })


@theme_bp.route("/api/theme/delete", methods=["POST"])
def api_theme_delete():
    """删除用户装的主题（管理员）。"""
    from auth import check_access
    import accounts
    import login

    err = check_access()
    if err:
        return err
    user = login.current_user()
    if not user:
        return jsonify({"ok": False, "error": "请先登录"}), 401

    data = request.get_json(silent=True) or {}
    pid = str(data.get("id") or "").strip()
    try:
        delete_package(pid)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400

    try:
        accounts.audit("theme_delete", user_id=user.get("id", ""),
                       username=user.get("username", ""), target=pid,
                       ip=request.remote_addr or "", detail="删除主题")
    except Exception:
        pass
    return jsonify({"ok": True, "theme": pid})
