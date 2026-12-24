# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 github-xiaoli · 本仓库由 github-NUOSTARPLAN 接替维护
# SPDX-License-Identifier: MIT
# 本程序以 MIT 许可证发布，详见同目录 LICENSE 与 NOTICE。
"""功能插件系统（本地新增，MIT）

和 `theme.py`（主题插件）分工：

    主题插件  type = "theme"    只有 CSS/JS，给页面换皮，任何登录用户可切换
    功能插件  type = "feature"  有 Python 代码，能给程序加接口、页面、卡片、自动化

两者共用同一批目录（`data/plugins/<id>/` 优先于 `2.0.0/plugins/<id>/`），
按 `plugin.json` 里的 `type` 分流，互不干扰。功能插件的代码只在**管理员**
导入 + 启用后才会被 import——普通老师无法往服务器里塞代码。

一、目录结构

    data/plugins/<id>/            用户/市场装的插件（OTA 更新不会删）
    2.0.0/plugins/<id>/           随程序发布的内置插件
    data/plugin_data/<id>/        插件私有数据：settings.json、日志、缓存
    data/plugins_state.json       启用状态与安装元信息

    <id>/
      plugin.json     必需，清单（见下）
      main.py         必需（清单 entry 可改名），导出 register(ctx)
      templates/      可选，Jinja 模板（widget / 插件页面用）
      static/         可选，前端资源（经 /x/<id>/_assets/ 访问）
      其它文件         可选

二、plugin.json

    {
      "id": "random-picker",            // 必须与目录名一致
      "name": "随机点名",
      "version": "1.0.0",
      "type": "feature",
      "api": 1,                          // 插件 API 版本，> 1 会被拒装
      "entry": "main.py",
      "author": "DeepSeek", "license": "MIT",
      "description": "从名单里随机抽人回答，可避开已抽过的同学",
      "icon": "🎲",                       // emoji 或 static/ 里的图片名
      "permissions": ["roster:read", "ui:inject"],
      "hooks": ["call.after"],            // 仅声明，方便用户审查
      "nav": {"label": "随机点名", "url": "/x/random-picker/", "icon": "🎲",
              "admin_only": false, "order": 100},
      "settings": [
        {"key": "avoid_repeat", "type": "bool", "label": "不重复抽同一人",
         "default": true},
        {"key": "pool", "type": "select", "label": "抽选范围",
         "options": ["全班", "今天叫过"], "default": "全班"}
      ],
      "priority": 100,                    // 钩子顺序，小的先跑
      "access": "user",                   // 插件路由：user=登录即可 / admin=仅管理员
      "default_enabled": false,           // 首次发现时是否启用
      "requires": {                       // 版本/依赖约束（可选），不满足则不启用
        "app": ">=2.0.30",                // 主程序版本
        "python": ">=3.10",               // Python 版本
        "plugins": ["call-stats>=1.0.0", "quiet-hours"]   // 依赖的其他插件
      },
      "sha256": "…"                       // 可选：发布包 zip 或"排除自身的目录树"哈希
    }

    版本约束写法见 _ver_satisfies()：>= <= > < ==（缺省 ==），可逗号组合，留空=任意。
    已安装插件的目录树哈希用 plugins/trusted.json（build_tools/gen_plugin_trusted.py
    生成），因为“放在目录里、又用来校验该目录”的哈希无法自洽。

三、main.py

    from flask import jsonify

    def register(ctx):
        ctx.nav("随机点名", "/x/random-picker/", icon="🎲")
        ctx.widget(template="widget.html")       # 主页卡片
        ctx.hook("call.after", on_call)          # 事件
        ctx.every(60, tick)                       # 定时任务
        ctx.blueprint(bp)                         # /x/random-picker/...

四、安全边界（重要）

  * 功能插件**以主程序权限运行**，等价于"能改整个程序的代码"。只有管理员能
    导入/启用；界面上会明示权限清单，装之前请自己看一眼源码。
  * 权限（permissions）不是沙箱，而是"契约 + 审查清单"：ctx 提供的敏感能力
    （读名单、读叫号记录、联网、改配置、TTS、桌面通知）都会检查声明，未声明
    直接抛错，避免"偷偷用"；但插件理论上仍可以用 `import os` 绕过——这是
    Python 进程内插件的固有代价，不是 bug。
  * 插件包导入做了这些校验：zip 大小/总量/文件数上限、路径穿越与符号链接、
    扩展名白名单（禁止 exe/dll/pyd/bat/ps1 等可执行二进制）、清单合法性、
    id 与目录一致、api/app 版本约束；落地先解压到临时目录再原子替换。
  * 一个插件崩了不会拖垮整站：注册、钩子、定时任务、路由都各自 try/except，
    连续出错超过阈值会自动禁用并在管理页标红。
  * 禁用 = 停止调用（钩子/卡片/按钮/定时任务/路由 404），代码仍在内存里；
    要彻底移除请卸载（删目录）。改代码后需要"重启软件"才对 `main.py` 生效。

五、依赖、更新与重启（2.0.31 起）

  * 依赖不满足的插件**不会被 import/启用**：/api/plugins/list 与 /plugins 页会
    给出中文原因（“需要先安装 call-stats ≥1.0.0”“需要程序 ≥2.0.31，当前 2.0.30”）。
    启动时按拓扑序加载，保证被依赖的插件先 register。
  * GET  /api/plugins/updates    检查 catalog.json（+远程 registry）里的新版本
    POST /api/plugins/update/<id> 校验 → 备份 → 原子替换 → 保留设置；失败回滚
  * **真·热重载**：插件路由不再直接挂到 Flask 的 url_map 上，而是每个插件一个
    独立的"虚拟路由表"（内部 Flask 子应用）。宿主只保留两条 `/x/<pid>/...`
    兜底路由，请求到达时再按当前内存里的蓝图分发。这样：
      * 插件代码、路由、钩子、卡片、样式都能在运行中替换，不用重启程序；
      * 新增页面/接口也能立刻访问（Flask 3 的"首个请求后不能加路由"不再挡路）；
      * `POST /api/plugins/reload` 手动重载，后台监听线程发现插件目录变化
        自动重载（`plugin_hot_reload` 配置可关）。
"""
import hashlib
import io
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import traceback
import zipfile
from collections import deque

# ---------------------------------------------------------------------------
# API 版本与清单白名单
# ---------------------------------------------------------------------------
API_VERSION = 1

#: 插件类型
PLUGIN_TYPES = ("feature", "theme")

#: 能力声明。ctx 里每个敏感方法都会检查，未声明直接抛 PluginPermissionError
PERMISSIONS = {
    "roster:read": "读取学生名单",
    "roster:write": "修改学生名单",
    "calls:read": "读取叫号记录",
    "calls:veto": "拦截/取消叫号",
    "tts:speak": "调用本机语音播报",
    "notify": "弹出桌面通知",
    "net": "访问网络（向外部发请求）",
    "config:read": "读取程序设置",
    "config:write": "修改程序设置",
    "ui:inject": "在主界面添加按钮/卡片/脚本",
}

#: 事件钩子。声明在清单里只是为了让人一眼看出插件会插手什么
HOOKS = {
    "app.ready": "程序就绪（插件加载完成）",
    "call.before": "叫号前（可修改参数，返回 cancel 可拦截）",
    "call.after": "叫号成功后（拿到完整记录）",
    "message.after": "文本消息发出后",
    "roster.changed": "名单变化（增/删/清空/导入）",
    "config.changed": "程序设置保存后",
    "shutdown": "程序退出前",
}

SETTING_TYPES = ("bool", "int", "float", "str", "text", "select",
                 "multiselect", "color", "secret")

_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{0,39}$")
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{3,8}$")
_SEMVER_RE = re.compile(r"^\d+(\.\d+)*$")

MAX_ERRORS = 20                # 连续出错多少次自动禁用
MAX_LOG_LINES = 400            # 内存里保留的日志行数
LOG_FILE_MAX = 256 * 1024      # data/plugin_data/<id>/plugin.log 上限

# 安装包限制
MAX_PACKAGE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024
MAX_FILES = 500
MANIFEST_MAX = 128 * 1024

#: 允许的扩展名（功能插件比主题多 .py/.html 等；**禁止**可执行二进制）
ALLOWED_EXT = {
    ".py", ".pyw", ".json", ".html", ".htm", ".css", ".js", ".map",
    ".md", ".txt", ".csv", ".yml", ".yaml", ".ini", ".toml",
    ".png", ".jpg", ".jpeg", ".gif", ".webp", ".svg", ".ico", ".bmp",
    ".woff", ".woff2", ".ttf", ".otf", ".wav", ".mp3",
}
_FORBIDDEN_EXT = {".exe", ".dll", ".pyd", ".so", ".bat", ".cmd", ".com",
                  ".ps1", ".vbs", ".jsa", ".scr", ".msi", ".lnk", ".jar"}
_BAD_NAME_CHARS = set(':*?"<>|')

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
DATA_DIR = os.path.join(ROOT_DIR, "data")


def configure_paths(base_dir=None, data_dir=None):
    """测试/嵌入用：改插件搜索目录。生产环境不用调。"""
    global BASE_DIR, ROOT_DIR, DATA_DIR
    if base_dir:
        BASE_DIR = os.path.abspath(base_dir)
        ROOT_DIR = os.path.dirname(BASE_DIR)
    if data_dir:
        DATA_DIR = os.path.abspath(data_dir)
    reset_caches()


def reset_caches():
    """测试用：清掉发现缓存、已加载运行时、市场缓存。"""
    global _discovered, _hook_chain_cache, _app_version_cache
    with _LOCK:
        _discovered = None
        _hook_chain_cache = None
        _app_version_cache = None
        try:
            _runtimes.clear()
        except NameError:
            pass
        try:
            _catalog_cache.update(at=0.0, items=None)
        except NameError:
            pass
        try:
            _restart_flags.clear()
        except NameError:
            pass
        try:
            _TPL_ENVS.clear()
        except NameError:
            pass
        try:
            _RUNTIME_LOCKS.clear()
        except NameError:
            pass


# ---------------------------------------------------------------------------
# 异常
# ---------------------------------------------------------------------------
class PluginError(Exception):
    """清单/安装/生命周期层面的错误，消息可以直接给用户看。"""


class PluginPermissionError(PluginError):
    """插件调用了没在 permissions 里声明的能力。"""


class PluginDisabled(PluginError):
    """插件当前被禁用。"""


# ---------------------------------------------------------------------------
# 运行时状态（内存）
# ---------------------------------------------------------------------------
_LOCK = threading.RLock()
_discovered = None            # id -> {id, folder, manifest, broken, error, builtin}
_runtimes = {}                # id -> PluginRuntime（已导入或待导入）
_hook_chain_cache = None
_app_version_cache = None
_host = {}                    # app.py 注入的回调
_app = None                   # Flask app，bootstrap() 里赋值
_TPL_ENVS = {}                # (pid, 模板子目录) -> (目录 mtime_ns, Jinja Environment)
_scheduler = None             # 定时任务线程
_stop_event = threading.Event()
_restart_flags = {}           # id -> 中文原因：插件目录换了但内存里没有 runtime 时用它

NAV_ORDER_STEP = 10


# ---------------------------------------------------------------------------
# 主机桥（app.py 注入，避免反向 import 造成循环依赖）
# ---------------------------------------------------------------------------
def init(get_config=None, save_config=None, get_roster=None, save_roster=None,
         get_calls=None, speak=None, notify=None, audit=None):
    """注入宿主能力。所有参数都是可选的，缺哪个对应 ctx 方法就不可用。"""
    for name, fn in (("get_config", get_config), ("save_config", save_config),
                     ("get_roster", get_roster), ("save_roster", save_roster),
                     ("get_calls", get_calls), ("speak", speak),
                     ("notify", notify), ("audit", audit)):
        if callable(fn):
            _host[name] = fn


def _host_call(name, *args, **kwargs):
    fn = _host.get(name)
    if not callable(fn):
        return None
    return fn(*args, **kwargs)


# ---------------------------------------------------------------------------
# 路径
# ---------------------------------------------------------------------------
def user_root():
    """用户插件目录（导入/市场安装只能落在这里）。"""
    return os.path.join(DATA_DIR, "plugins")


def builtin_root():
    """随程序发布的内置插件目录。"""
    return os.path.join(BASE_DIR, "plugins")


def plugin_roots():
    return [user_root(), builtin_root()]


def data_dir_for(pid):
    """插件私有数据目录：settings.json / plugin.log / 缓存。"""
    return os.path.join(DATA_DIR, "plugin_data", pid)


def state_path():
    return os.path.join(DATA_DIR, "plugins_state.json")


def _safe_join(base, rel, want_file=True):
    """把 rel 拼到 base 下，越界返回 None（防目录穿越）。"""
    if not rel or not isinstance(rel, str):
        return None
    if "\x00" in rel:
        return None
    rel = rel.replace("\\", "/").lstrip("/")
    target = os.path.realpath(os.path.join(base, rel))
    root = os.path.realpath(base)
    if target == root or not target.startswith(root + os.sep):
        return None
    if want_file and not os.path.isfile(target):
        return None
    return target


def _ensure_dir(path):
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


# ---------------------------------------------------------------------------
# 版本
# ---------------------------------------------------------------------------
def app_version():
    global _app_version_cache
    if _app_version_cache is None:
        version = ""
        try:
            with open(os.path.join(ROOT_DIR, "version.json"), "r", encoding="utf-8") as f:
                version = str(json.load(f).get("version") or "")
        except Exception:
            version = ""
        _app_version_cache = version
    return _app_version_cache


def _ver_tuple(text):
    nums = re.findall(r"\d+", str(text or ""))[:3]
    if not nums:
        return (0,)
    return tuple(int(n) for n in nums)


def _check_version(spec, current):
    """支持 ">=2.0.20"、"2.0.29"、"!=2.0.1,>=2.0.5" 这种简单约束。"""
    if not spec:
        return True
    cur = _ver_tuple(current)
    for piece in str(spec).split(","):
        piece = piece.strip()
        if not piece:
            continue
        m = re.match(r"^(>=|<=|==|!=|>|<)?\s*(.+)$", piece)
        if not m:
            return False
        op, ver = m.group(1) or ">=", m.group(2).strip()
        want = _ver_tuple(ver)
        size = max(len(cur), len(want))
        a = tuple(list(cur) + [0] * (size - len(cur)))
        b = tuple(list(want) + [0] * (size - len(want)))
        ok = {">=": a >= b, "<=": a <= b, "==": a == b, "!=": a != b,
              ">": a > b, "<": a < b}[op]
        if not ok:
            return False
    return True


# ---------------------------------------------------------------------------
# 依赖声明里的版本约束
#
# 移植自 update.py 的 _parse_ver，但**不 import update.py**：那个模块有自己的
# DATA_DIR / 全局状态，被测试或嵌入方 patch 之后会牵连插件系统；版本比较是纯
# 函数，放在本模块更稳，也不会造成循环依赖。
# ---------------------------------------------------------------------------
_VER_SPEC_RE = re.compile(r"^\s*(>=|<=|==|!=|>|<|=)?\s*v?(\d+(?:\.\d+)*)\s*$")


def _ver_nums(text):
    """把 "2.0.31" / "v1.2" / "3.12.1rc1" 抠成数字元组；读不出来返回 ()。"""
    nums = re.findall(r"\d+", str(text or ""))
    return tuple(int(n) for n in nums[:4]) if nums else ()


def _ver_cmp(a, b):
    """比较两个版本号，返回 -1 / 0 / 1（短的一方补 0）。"""
    left, right = _ver_nums(a), _ver_nums(b)
    size = max(len(left), len(right), 1)
    left = left + (0,) * (size - len(left))
    right = right + (0,) * (size - len(right))
    return (left > right) - (left < right)


def _ver_gt(a, b):
    """a 是否严格高于 b（更新检查用）。"""
    return _ver_cmp(a, b) > 0


def _ver_satisfies(spec, ver):
    """判断版本 ver 是否满足约束 spec。

    支持 `>=` `<=` `>` `<` `==`；不写运算符按 `==` 处理；逗号分隔多个约束时
    必须全部满足；spec 为空（或只有逗号/空格）表示"任意版本都满足"。
    写法不认识、版本号读不出来时一律按"不满足"处理（宁可拒绝，别放行）。
    """
    spec = str(spec or "").strip()
    if not spec:
        return True
    if not _ver_nums(ver):
        return False
    for piece in re.split(r"[,，]", spec):
        piece = piece.strip()
        if not piece:
            continue
        m = _VER_SPEC_RE.match(piece)
        if not m:
            return False
        op = m.group(1) or "=="
        cmp = _ver_cmp(ver, m.group(2))
        ok = {">=": cmp >= 0, "<=": cmp <= 0, ">": cmp > 0,
              "<": cmp < 0, "==": cmp == 0, "!=": cmp != 0, "=": cmp == 0}[op]
        if not ok:
            return False
    return True


def _pretty_spec(spec):
    """把 ">=1.0.0" 写成给人看的 "≥1.0.0"（提示文案用）。"""
    text = str(spec or "").strip()
    return (text.replace(">=", "≥").replace("<=", "≤")
            .replace("==", "=").replace("!=", "≠"))


def _python_version():
    return "%d.%d.%d" % sys.version_info[:3]


def _app_req_issue(app_req):
    """主程序版本不满足时的中文原因：需要程序 ≥2.0.31，当前 2.0.30。"""
    return "需要程序 %s，当前 %s" % (_pretty_spec(app_req), app_version() or "未知")


def _py_req_issue(py_req):
    return "需要 Python %s，当前 %s" % (_pretty_spec(py_req), _python_version())


def _split_requirement(text):
    """把 "call-stats>=1.0.0" 拆成 ("call-stats", ">=1.0.0")；写法不对返回 ("", "")。"""
    m = re.match(r"^([a-z0-9][a-z0-9_-]*)\s*(.*)$", str(text or "").strip())
    if not m:
        return "", ""
    return m.group(1), m.group(2).strip()


def _spec_suffix(spec):
    return (" " + _pretty_spec(spec)) if spec else ""


def _dependency_issues_for(manifest, found, stack=None):
    """算出某个清单的依赖问题（中文列表，空列表=都满足）。

    * 程序版本 / Python 版本；
    * 依赖插件未安装、清单损坏、版本不满足；
    * 依赖插件自己也有依赖问题时算"未就绪"（递归，栈里出现过就是循环依赖）。
    """
    stack = list(stack or [])
    issues = []
    requires = (manifest or {}).get("requires") or {}
    app_req = str(requires.get("app") or "").strip()
    if app_req and not _ver_satisfies(app_req, app_version() or "0"):
        issues.append(_app_req_issue(app_req))
    py_req = str(requires.get("python") or "").strip()
    if py_req and not _ver_satisfies(py_req, _python_version()):
        issues.append(_py_req_issue(py_req))
    for text in requires.get("plugins") or []:
        dep, spec = _split_requirement(text)
        if not dep:
            issues.append("依赖写法不对：%r" % (text,))
            continue
        entry = found.get(dep)
        if not entry:
            issues.append("需要先安装 %s%s" % (dep, _spec_suffix(spec)))
            continue
        if entry.get("broken"):
            issues.append("依赖 %s 不可用（清单有问题）" % dep)
            continue
        dep_version = entry["manifest"]["version"]
        if not _ver_satisfies(spec, dep_version):
            issues.append("需要 %s %s，当前 %s"
                          % (dep, _pretty_spec(spec) or "任意版本", dep_version))
            continue
        if dep in stack:
            issues.append("插件依赖出现循环：%s" % " → ".join(stack + [dep]))
            continue
        sub = _dependency_issues_for(entry["manifest"], found, stack + [dep])
        if sub:
            issues.append("依赖 %s 未就绪（%s）" % (dep, sub[0]))
    return issues


def _dependency_reports(found):
    """id -> 依赖问题列表（发现阶段一次性算好，供 /api/plugins/list 使用）。"""
    reports = {}
    for pid, entry in (found or {}).items():
        if entry.get("broken") or not entry.get("manifest"):
            reports[pid] = []
        else:
            reports[pid] = _dependency_issues_for(entry["manifest"], found, [pid])
    return reports


# ---------------------------------------------------------------------------
# 启用状态
# ---------------------------------------------------------------------------
def load_state():
    try:
        with open(state_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_state(state):
    _ensure_dir(DATA_DIR)
    tmp = state_path() + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
    os.replace(tmp, state_path())


def state_of(pid):
    """单个插件的状态（含默认值）。"""
    st = load_state().get(pid)
    return st if isinstance(st, dict) else {}


def _patch_state(pid, **kw):
    with _LOCK:
        st = load_state()
        item = st.get(pid)
        item = dict(item) if isinstance(item, dict) else {}
        item.update(kw)
        st[pid] = item
        _save_state(st)
        return item


def is_enabled(pid):
    entry = discover().get(pid)
    if not entry or entry.get("broken") or entry.get("dep_issues"):
        return False          # 依赖不满足的插件一律视为未启用
    st = state_of(pid)
    if "enabled" in st:
        return bool(st["enabled"])
    return bool(entry["manifest"].get("default_enabled", False))


# ---------------------------------------------------------------------------
# 清单解析与校验
# ---------------------------------------------------------------------------
def _text(data, key, limit, default=""):
    val = data.get(key)
    if val is None:
        return default
    return str(val).strip()[:limit]


def _load_manifest_json(folder, path=None):
    path = path or os.path.join(folder, "plugin.json")
    if not os.path.isfile(path):
        raise PluginError("缺少 plugin.json")
    try:
        if os.path.getsize(path) > MANIFEST_MAX:
            raise PluginError("plugin.json 过大")
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except PluginError:
        raise
    except Exception as exc:
        raise PluginError("plugin.json 不是合法的 UTF-8 JSON：%s" % exc)
    if not isinstance(raw, dict):
        raise PluginError("plugin.json 必须是对象")
    return raw


def _type_of(folder, raw):
    """判定插件类型：清单写了就听，没写就看有没有 theme.css。"""
    ptype = str(raw.get("type") or "").strip().lower()
    if not ptype:
        ptype = "theme" if (raw.get("css") or
                            os.path.isfile(os.path.join(folder, "theme.css"))) else "feature"
    return ptype


def parse_manifest(folder, pid, raw=None, strict=True):
    """读并规范化 plugin.json。不合格抛 PluginError（消息可直接给用户看）。

    strict=False（发现阶段用）：程序/Python 版本不满足时**不**抛错，只在清单里
    留下 requires，由 discover() 算成 dep_issues，让插件"可见但不可启用"，
    这样管理页能显示"依赖未满足：…"而不是把插件当成坏插件。安装/升级
    （strict=True）仍然直接拒收。
    """
    if raw is None:
        raw = _load_manifest_json(folder)

    if pid is not None and not _ID_RE.match(str(pid)):
        raise PluginError("插件目录名不合法：只能小写字母/数字/-/_，2–32 位")
    declared_id = str(raw.get("id") or "").strip()
    if declared_id and pid and declared_id != pid:
        raise PluginError("清单里的 id（%s）与目录名（%s）不一致" % (declared_id, pid))
    pid = pid or declared_id
    if not pid or not _ID_RE.match(pid):
        raise PluginError("插件 id 不合法：只能小写字母/数字/-/_，2–32 位，"
                          "且以字母或数字开头")

    ptype = _type_of(folder, raw)
    if ptype not in PLUGIN_TYPES:
        raise PluginError("type 只能是 %s" % " / ".join(PLUGIN_TYPES))

    try:
        api = int(raw.get("api", API_VERSION))
    except Exception:
        raise PluginError("api 必须是数字")
    if api < 1:
        raise PluginError("api 至少为 1")
    if api > API_VERSION:
        raise PluginError("插件需要 API v%d，本程序只支持到 v%d（请升级程序）"
                          % (api, API_VERSION))

    version = _text(raw, "version", 24, "1.0.0")
    if not re.match(r"^\d+(\.\d+){0,3}([+-][0-9A-Za-z.-]+)?$", version):
        raise PluginError("version 必须是 1.0.0 这种格式：%r" % version)

    entry = _text(raw, "entry", 64, "main.py") or "main.py"
    if ptype == "feature":
        if "/" in entry or "\\" in entry or not entry.endswith(".py"):
            raise PluginError("entry 只能是插件目录里的单个 .py 文件")
        if not os.path.isfile(os.path.join(folder, entry)):
            raise PluginError("入口文件不存在：%s" % entry)

    permissions = []
    for item in raw.get("permissions") or []:
        perm = str(item or "").strip()
        if perm not in PERMISSIONS:
            raise PluginError("未知权限：%r（可用：%s）"
                              % (perm, " / ".join(sorted(PERMISSIONS))))
        if perm not in permissions:
            permissions.append(perm)

    hooks = []
    for item in raw.get("hooks") or []:
        hook = str(item or "").strip()
        if hook not in HOOKS:
            raise PluginError("未知事件：%r（可用：%s）"
                              % (hook, " / ".join(sorted(HOOKS))))
        if hook not in hooks:
            hooks.append(hook)

    settings = _parse_settings(raw.get("settings"))

    nav = None
    raw_nav = raw.get("nav")
    if isinstance(raw_nav, dict):
        url = str(raw_nav.get("url") or ("/x/%s/" % pid)).strip()
        if not url.startswith("/") or url.startswith("//"):
            raise PluginError("nav.url 必须是站内绝对路径（以 / 开头）")
        nav = {
            "label": str(raw_nav.get("label") or raw.get("name") or pid).strip()[:20],
            "url": url[:200],
            "icon": str(raw_nav.get("icon") or "🧩").strip()[:8],
            "order": int(raw_nav.get("order") or 100),
            "admin_only": bool(raw_nav.get("admin_only")),
            "target": "_blank" if str(raw_nav.get("target") or "") == "_blank" else "",
        }
    elif raw_nav:
        raise PluginError("nav 必须是对象")

    access = str(raw.get("access") or "user").strip().lower()
    if access not in ("user", "admin"):
        raise PluginError("access 只能是 user 或 admin")

    try:
        priority = int(raw.get("priority", 100))
    except Exception:
        raise PluginError("priority 必须是数字")
    priority = max(0, min(1000, priority))

    requires = raw.get("requires") or {}
    if not isinstance(requires, dict):
        requires = {}                 # 老清单写错类型时按"没有依赖"处理，保持兼容
    app_req = str(requires.get("app") or "").strip()
    py_req = str(requires.get("python") or "").strip()
    plugins_req = requires.get("plugins") or []
    if isinstance(plugins_req, str):
        plugins_req = [plugins_req]
    if not isinstance(plugins_req, list):
        raise PluginError("requires.plugins 必须是数组")
    dep_ids = []
    for item in plugins_req:
        dep, _spec = _split_requirement(item)
        if not dep:
            raise PluginError("requires.plugins 写法不对：%r（示例：call-stats>=1.0.0）"
                              % (item,))
        dep_ids.append(str(item).strip())
    if strict:
        if app_req and not _ver_satisfies(app_req, app_version() or "0"):
            raise PluginError("主程序版本不满足：%s" % _app_req_issue(app_req))
        if py_req and not _ver_satisfies(py_req, _python_version()):
            raise PluginError("Python 版本不满足：%s" % _py_req_issue(py_req))
    declared_sha = str(raw.get("sha256") or "").strip().lower()
    if declared_sha and not re.match(r"^[0-9a-f]{64}$", declared_sha):
        raise PluginError("sha256 必须是 64 位十六进制字符串")

    icon = _text(raw, "icon", 64, "🧩")
    return {
        "id": pid,
        "name": _text(raw, "name", 60, pid) or pid,
        "version": version,
        "type": ptype,
        "api": api,
        "entry": entry,
        "author": _text(raw, "author", 40),
        "license": _text(raw, "license", 40),
        "homepage": _text(raw, "homepage", 200),
        "description": _text(raw, "description", 300),
        "icon": icon,
        "permissions": permissions,
        "hooks": hooks,
        "settings": settings,
        "nav": nav,
        "access": access,
        "priority": priority,
        "default_enabled": bool(raw.get("default_enabled", False)),
        "requires": {"app": app_req, "python": py_req, "plugins": dep_ids},
        "sha256": declared_sha,
        "folder": os.path.abspath(folder),
        "builtin": os.path.abspath(folder).startswith(os.path.abspath(BASE_DIR) + os.sep),
    }


def _parse_settings(raw):
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise PluginError("settings 必须是数组")
    out = []
    seen = set()
    for idx, item in enumerate(raw):
        where = "settings[%d]" % idx
        if not isinstance(item, dict):
            raise PluginError("%s 必须是对象" % where)
        key = str(item.get("key") or "").strip()
        if not _KEY_RE.match(key):
            raise PluginError("%s.key 不合法：%r" % (where, key))
        if key in seen:
            raise PluginError("设置项重复：%s" % key)
        seen.add(key)
        stype = str(item.get("type") or "str").strip().lower()
        if stype not in SETTING_TYPES:
            raise PluginError("%s.type 不支持：%r" % (where, stype))
        spec = {
            "key": key,
            "type": stype,
            "label": str(item.get("label") or key).strip()[:40],
            "hint": str(item.get("hint") or "").strip()[:200],
            "group": str(item.get("group") or "").strip()[:40],
            "secret": stype == "secret",
        }
        if stype in ("select", "multiselect"):
            options = item.get("options") or []
            if not isinstance(options, list) or not options:
                raise PluginError("%s.options 必须是非空数组" % where)
            spec["options"] = [str(o)[:40] for o in options][:50]
        for num in ("min", "max", "step", "maxlen"):
            if item.get(num) is not None:
                try:
                    spec[num] = float(item[num]) if num in ("min", "max", "step") \
                        else int(item[num])
                except Exception:
                    raise PluginError("%s.%s 必须是数字" % (where, num))
        if item.get("pattern"):
            spec["pattern"] = str(item["pattern"])[:200]
        if "default" in item:
            try:
                spec["default"] = coerce_setting(spec, item["default"])
            except PluginError as exc:
                raise PluginError("%s.default 不合法：%s" % (where, exc))
        else:
            spec["default"] = _empty_value(spec)
        out.append(spec)
    return out


def _empty_value(spec):
    stype = spec["type"]
    if stype == "bool":
        return False
    if stype == "int":
        return int(spec.get("min") or 0)
    if stype == "float":
        return float(spec.get("min") or 0)
    if stype in ("select",):
        return spec["options"][0]
    if stype == "multiselect":
        return []
    return ""


def coerce_setting(spec, value):
    """按 schema 校验/转换一个值；不合格抛 PluginError。"""
    stype = spec["type"]
    if stype == "bool":
        if isinstance(value, str):
            return value.strip().lower() in ("1", "true", "yes", "on")
        return bool(value)
    if stype in ("int", "float"):
        try:
            num = int(value) if stype == "int" else float(value)
        except Exception:
            raise PluginError("不是%s" % ("整数" if stype == "int" else "数字"))
        if spec.get("min") is not None and num < spec["min"]:
            raise PluginError("不能小于 %s" % _num_text(spec["min"]))
        if spec.get("max") is not None and num > spec["max"]:
            raise PluginError("不能大于 %s" % _num_text(spec["max"]))
        return num
    if stype == "select":
        text = str(value)
        if text not in spec.get("options", []):
            raise PluginError("只能是：%s" % " / ".join(spec.get("options", [])))
        return text
    if stype == "multiselect":
        if not isinstance(value, (list, tuple)):
            raise PluginError("必须是数组")
        allowed = set(spec.get("options", []))
        return [str(v) for v in value if str(v) in allowed][:50]
    if stype == "color":
        text = str(value or "").strip()
        if not _HEX_RE.match(text):
            raise PluginError("颜色要写成 #rgb / #rrggbb")
        return text
    # str / text / secret
    text = "" if value is None else str(value)
    maxlen = spec.get("maxlen") or (5000 if stype == "text" else 200)
    if len(text) > maxlen:
        text = text[:maxlen]
    pattern = spec.get("pattern")
    if pattern:
        try:
            ok = re.match(pattern, text)
        except re.error:
            ok = True
        if not ok:
            raise PluginError("格式不符合要求")
    return text


def _num_text(num):
    return str(int(num)) if float(num).is_integer() else str(num)


# ---------------------------------------------------------------------------
# 发现
# ---------------------------------------------------------------------------
def discover(refresh=False):
    """扫描两个插件根目录，返回 id -> entry（含损坏条目，便于界面提示）。"""
    global _discovered
    with _LOCK:
        if _discovered is not None and not refresh:
            return _discovered
        found = {}
        for root in plugin_roots():
            if not os.path.isdir(root):
                continue
            try:
                names = sorted(os.listdir(root))
            except OSError:
                continue
            for name in names:
                if name in found or not _ID_RE.match(name):
                    continue
                folder = os.path.join(root, name)
                if not os.path.isdir(folder):
                    continue
                if not os.path.isfile(os.path.join(folder, "plugin.json")):
                    continue            # 不是插件目录（比如 plugins/README.md）
                try:
                    raw = _load_manifest_json(folder)
                    if _type_of(folder, raw) != "feature":
                        continue          # 主题交给 theme.py，别当成坏插件
                    # 发现阶段用宽松模式：版本约束不满足不算"坏插件"，只记 dep_issues
                    manifest = parse_manifest(folder, name, raw, strict=False)
                except PluginError as exc:
                    found[name] = {"id": name, "folder": os.path.abspath(folder),
                                   "broken": True, "error": str(exc),
                                   "manifest": None, "builtin": False}
                    continue
                except Exception as exc:      # 读盘失败等
                    found[name] = {"id": name, "folder": os.path.abspath(folder),
                                   "broken": True, "error": "读取失败：%s" % exc,
                                   "manifest": None, "builtin": False}
                    continue
                if manifest["type"] != "feature":
                    continue                  # 主题交给 theme.py
                found[name] = {"id": name, "folder": manifest["folder"],
                               "manifest": manifest, "broken": False,
                               "error": "", "builtin": manifest["builtin"],
                               "dep_issues": []}

        # 依赖检查：放在整个发现结果上做，才能判断"依赖插件是否存在/版本够不够"
        reports = _dependency_reports(found)
        for pid, entry in found.items():
            entry["dep_issues"] = reports.get(pid) or []

        _discovered = found
        # 同步 runtime：清单变了就地更新；目录被换掉/删除则丢弃。
        # 丢弃时必须走 _teardown（调 unregister、清 sys.modules、停插件线程），
        # 否则插件起的后台线程会一直活着。teardown 要读磁盘，放到锁外做。
        stale = []
        for pid, entry in found.items():
            rt = _runtimes.get(pid)
            if entry.get("broken"):
                stale.append(_runtimes.pop(pid, None))
                continue
            if rt is None:
                continue
            if os.path.abspath(rt.folder) != os.path.abspath(entry["folder"]):
                stale.append(_runtimes.pop(pid, None))
            else:
                rt.manifest = entry["manifest"]
        for pid in list(_runtimes):
            if pid not in found or found[pid].get("broken"):
                stale.append(_runtimes.pop(pid, None))
        _invalidate_hook_cache()
        result = _discovered
    for rt in stale:
        if rt is not None:
            try:
                _teardown(rt)
                rt.log("插件目录已变化，已停止运行")
            except Exception:
                pass
    return result


# 重载候选版本的清单只对当前线程可见：register(ctx) 里调用 ctx.settings /
# render_plugin_template / get_manifest 时应看到新清单，但在候选代码真正
# 加载成功之前，不能把新清单写进全局发现缓存（否则旧版本已被“改名”）。
_RELOAD_SCOPE = threading.local()


def entry_of(pid):
    pid = str(pid or "")
    candidate = getattr(_RELOAD_SCOPE, "entry", None)
    if candidate is not None and candidate.get("id") == pid:
        return candidate
    return discover().get(pid)


def get_manifest(pid):
    entry = entry_of(pid)
    return entry["manifest"] if entry and not entry.get("broken") else None


# ---------------------------------------------------------------------------
# 日志
# ---------------------------------------------------------------------------
def log_path(pid):
    return os.path.join(data_dir_for(pid), "plugin.log")


def _append_log_file(pid, line):
    try:
        _ensure_dir(data_dir_for(pid))
        path = log_path(pid)
        try:
            if os.path.isfile(path) and os.path.getsize(path) > LOG_FILE_MAX:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    tail = f.readlines()[-200:]
                with open(path, "w", encoding="utf-8") as f:
                    f.writelines(tail)
        except Exception:
            pass
        with open(path, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def read_log(pid, limit=200):
    lines = []
    try:
        with open(log_path(pid), "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()[-int(limit):]
    except Exception:
        lines = []
    return "".join(lines)


def clear_log(pid):
    try:
        os.remove(log_path(pid))
    except Exception:
        pass


# ---------------------------------------------------------------------------
# 插件私有存储（settings.json / store.json）
# ---------------------------------------------------------------------------
_STORE_LOCK = threading.RLock()


def _read_json_file(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return default


def _write_json_file(path, data):
    _ensure_dir(os.path.dirname(path))
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def read_settings(pid):
    """插件设置：默认值 + 磁盘值（坏值退回默认）。"""
    manifest = get_manifest(pid)
    values = {}
    if not manifest:
        return values
    for spec in manifest["settings"]:
        values[spec["key"]] = spec["default"]
    raw = _read_json_file(os.path.join(data_dir_for(pid), "settings.json"), {})
    if isinstance(raw, dict):
        for spec in manifest["settings"]:
            if spec["key"] in raw:
                try:
                    values[spec["key"]] = coerce_setting(spec, raw[spec["key"]])
                except PluginError:
                    pass
    return values


def write_settings(pid, values, merge=True):
    """校验并保存设置；任一字段不合格抛 PluginError（消息含字段名）。"""
    manifest = get_manifest(pid)
    if not manifest:
        raise PluginError("插件不存在：%s" % pid)
    specs = dict((s["key"], s) for s in manifest["settings"])
    current = read_settings(pid) if merge else \
        dict((s["key"], s["default"]) for s in manifest["settings"])
    errors = []
    for key, value in (values or {}).items():
        spec = specs.get(key)
        if not spec:
            continue                      # 未知键忽略（前端可能带多余字段）
        try:
            current[key] = coerce_setting(spec, value)
        except PluginError as exc:
            errors.append("%s：%s" % (spec.get("label") or key, exc))
    if errors:
        raise PluginError("；".join(errors))
    with _STORE_LOCK:
        _write_json_file(os.path.join(data_dir_for(pid), "settings.json"), current)
    return current


def read_store(pid):
    data = _read_json_file(os.path.join(data_dir_for(pid), "store.json"), {})
    return data if isinstance(data, dict) else {}


def _write_store(pid, data):
    with _STORE_LOCK:
        _write_json_file(os.path.join(data_dir_for(pid), "store.json"), data)


# ---------------------------------------------------------------------------
# 运行时
# ---------------------------------------------------------------------------
class PluginRuntime(object):
    """一个已发现插件的内存状态（可能还没 import）。"""

    def __init__(self, manifest):
        self.manifest = manifest
        self.id = manifest["id"]
        self.folder = manifest["folder"]
        self.module = None
        self.ctx = None
        self.loaded = False
        self.enabled = False
        self.needs_restart = False
        self.restart_reason = ""
        self.loaded_version = ""      # 真正 import 进内存的那一版（磁盘可能已更新）
        self.errors = 0
        self.streak = 0
        self.last_error = ""
        self.loaded_at = 0.0
        self.logs = deque(maxlen=MAX_LOG_LINES)
        self.hooks = {}
        self.jobs = []
        self.nav = []
        self.widgets = []
        self.styles = []
        self.scripts = []
        self.blueprints = []
        #: 虚拟路由：每个插件一个独立 Flask 子应用，蓝图挂在这里而不是宿主上。
        #: 重载时整个换掉，Flask 3 的"首个请求后不能加路由"限制就绕开了。
        #: 注意：这是「正在构建/刚构建完」的那一张表，请求线程**不要**直接读它
        #: （重载窗口里可能为 None）。
        self.router_app = None
        #: 对外服务的路由表快照。只在这个字段上做整体赋值（原子替换）：
        #: 重载时先拿旧快照继续服务，新表建好后再一次性换过来，请求线程永远
        #: 读不到 None。这是「先建后拆」双缓冲的关键。
        self.router_snapshot = None
        #: 热重载统计
        self.last_reload = 0.0
        self.reload_count = 0
        #: 当前内存里这版代码对应的目录指纹（启用前用来判断"文件是否已更新"）
        self.loaded_fp = ""
        #: 最近一次重载失败的原因（成功时清空）；自动重载失败后靠它去重/退避
        self.last_reload_error = ""

    # -- 日志 ---------------------------------------------------------
    def log(self, message, level="info"):
        stamp = time.strftime("%m-%d %H:%M:%S")
        line = "[%s] %-5s %s" % (stamp, level.upper(), message)
        self.logs.append(line)
        _append_log_file(self.id, line)
        if level in ("error", "warn"):
            try:
                print("[插件:%s] %s" % (self.id, message))
            except Exception:
                pass

    def tail(self, limit=100):
        return list(self.logs)[-int(limit):]


def _runtime_for(pid):
    entry = entry_of(pid)
    if not entry or entry.get("broken"):
        return None
    rt = _runtimes.get(pid)
    if rt is None:
        rt = PluginRuntime(entry["manifest"])
        rt.enabled = is_enabled(pid)
        _runtimes[pid] = rt
    return rt


def _mark_restart(pid, reason):
    """标记"要重启才生效"。

    插件代码已经 import 进内存时记在 runtime 上；目录被换成用户版后 runtime
    会被 discover() 丢弃（内置→用户覆盖），这种情况退化成模块级标记。
    """
    reason = str(reason or "插件代码已更新，重启程序后生效")[:200]
    rt = _runtimes.get(pid)
    if rt is not None and rt.loaded:
        rt.needs_restart = True
        rt.restart_reason = reason
        return
    # 没加载过就不需要重启；走到这里说明调用方确认过"之前是加载过的"
    # （例如内置插件被用户版覆盖，runtime 已经被 discover() 丢掉）。
    with _LOCK:
        _restart_flags[pid] = reason


def restart_info(pid):
    """返回 (restart_required, 中文原因)，供 /api/plugins/list 使用。"""
    rt = _runtimes.get(pid)
    manifest = get_manifest(pid)
    if rt is not None:
        if rt.needs_restart:
            return True, rt.restart_reason or "插件代码已更新，重启程序后生效"
        if rt.loaded and rt.loaded_version and manifest and \
                rt.loaded_version != manifest["version"]:
            return True, ("插件目录已更新到 v%s（当前运行的是 v%s），重启程序后生效"
                          % (manifest["version"], rt.loaded_version))
    reason = _restart_flags.get(pid)
    if reason:
        return True, reason
    return False, ""


# ---------------------------------------------------------------------------
# ctx：插件能看到的全部 API
# ---------------------------------------------------------------------------
class PluginAPI(object):
    """传给 `register(ctx)` 的对象。所有敏感方法都会检查清单声明的权限。"""

    def __init__(self, runtime, module=None):
        self._rt = runtime
        self._module = module

    # -- 基本信息 -----------------------------------------------------
    @property
    def id(self):
        return self._rt.id

    @property
    def name(self):
        return self._rt.manifest["name"]

    @property
    def version(self):
        return self._rt.manifest["version"]

    @property
    def manifest(self):
        return self._rt.manifest

    @property
    def folder(self):
        return self._rt.folder

    @property
    def data_dir(self):
        path = data_dir_for(self._rt.id)
        _ensure_dir(path)
        return path

    @property
    def permissions(self):
        return list(self._rt.manifest["permissions"])

    def has(self, permission):
        return permission in self._rt.manifest["permissions"]

    def _require(self, permission):
        if permission not in self._rt.manifest["permissions"]:
            raise PluginPermissionError(
                "插件 %s 没有声明权限 %s（在 plugin.json 的 permissions 里加上）"
                % (self._rt.id, permission))

    # -- 日志 ---------------------------------------------------------
    def log(self, message, level="info"):
        self._rt.log(str(message)[:1000], level=level)

    def debug(self, message):
        self._rt.log(str(message)[:1000], level="debug")

    def warn(self, message):
        self._rt.log(str(message)[:1000], level="warn")

    def error(self, message):
        self._rt.log(str(message)[:1000], level="error")

    # -- 设置 / 私有存储 ----------------------------------------------
    @property
    def settings(self):
        return read_settings(self._rt.id)

    def setting(self, key, default=None):
        return read_settings(self._rt.id).get(key, default)

    def save_settings(self, values, merge=True):
        data = write_settings(self._rt.id, values, merge=merge)
        self._rt.log("设置已更新：%s" % ", ".join(sorted((values or {}).keys())))
        return data

    class _Store(object):
        def __init__(self, api):
            self._api = api

        def get(self, key, default=None):
            return read_store(self._api.id).get(str(key), default)

        def set(self, key, value):
            data = read_store(self._api.id)
            data[str(key)] = value
            _write_store(self._api.id, data)
            return value

        def update(self, values):
            data = read_store(self._api.id)
            data.update(values or {})
            _write_store(self._api.id, data)
            return data

        def delete(self, key):
            data = read_store(self._api.id)
            data.pop(str(key), None)
            _write_store(self._api.id, data)

        def all(self):
            return read_store(self._api.id)

    @property
    def store(self):
        return PluginAPI._Store(self)

    # -- 界面扩展 -----------------------------------------------------
    def nav(self, label, url=None, icon="🧩", order=100, admin_only=False,
            target=""):
        """在顶部工具栏加一个按钮。"""
        self._require("ui:inject")
        url = str(url or ("/x/%s/" % self._rt.id))
        if not url.startswith("/") or url.startswith("//"):
            raise PluginError("nav url 必须是站内绝对路径")
        item = {
            "plugin": self._rt.id,
            "label": str(label).strip()[:20] or self._rt.manifest["name"],
            "url": url[:200],
            "icon": str(icon or "🧩")[:8],
            "order": int(order),
            "admin_only": bool(admin_only),
            "target": "_blank" if str(target or "") == "_blank" else "",
        }
        self._rt.nav.append(item)
        _invalidate_hook_cache()
        return item

    def widget(self, html=None, template=None, title="", order=100,
               page="index", admin_only=False, when=None, **extra):
        """在主页（或指定页面）插一张卡片。html 与 template 二选一。

        when：可选的无参回调，返回 False 时这张卡片不显示。用它可以让
        "在设置里关掉卡片" 立刻生效，而不用重启（注册只发生一次）。
        """
        self._require("ui:inject")
        if not html and not template:
            raise PluginError("widget 需要 html 或 template")
        if when is not None and not callable(when):
            raise PluginError("widget 的 when 必须是可调用对象")
        item = {
            "plugin": self._rt.id,
            "html": html,
            "template": template,
            "title": str(title)[:40],
            "order": int(order),
            "page": str(page or "index"),
            "admin_only": bool(admin_only),
            "when": when,
            "extra": dict(extra),
        }
        self._rt.widgets.append(item)
        return item

    def style(self, rel):
        """把插件里的 CSS 挂到所有页面（需要 ui:inject）。"""
        self._require("ui:inject")
        url = self.asset(rel)
        if url not in self._rt.styles:
            self._rt.styles.append(url)
        return url

    def script(self, rel):
        """把插件里的 JS 挂到所有页面（需要 ui:inject）。"""
        self._require("ui:inject")
        url = self.asset(rel)
        if url not in self._rt.scripts:
            self._rt.scripts.append(url)
        return url

    def asset(self, rel):
        """插件静态文件 URL（/x/<id>/_assets/<rel>）。

        路径相对插件根目录；找不到时自动再试 `static/<rel>`，所以
        `ctx.style("picker.css")` 和 `ctx.style("static/picker.css")` 都行。
        """
        rel = str(rel or "").replace("\\", "/").lstrip("/")
        if not rel:
            raise PluginError("asset 路径不能为空")
        candidates = [rel]
        if not rel.startswith("static/"):
            candidates.append("static/" + rel)
        for cand in candidates:
            if _safe_join(self._rt.folder, cand):
                return "/x/%s/_assets/%s" % (self._rt.id, cand)
        raise PluginError("静态文件不存在：%s" % rel)

    def render(self, template_name, **context):
        return render_plugin_template(self._rt.id, template_name, **context)

    # -- 路由 ---------------------------------------------------------
    def blueprint(self, bp, url_prefix=None):
        """注册插件蓝图（挂在插件的虚拟路由表里，不直接进宿主 url_map）。

        为什么不用 `app.register_blueprint`：Flask 3 处理过第一个请求后就不许
        再注册路由。插件热重载要求"运行中换代码、换页面"，所以每个插件有自己
        的 `router_app`（一个只用于 URL 匹配的 Flask 子应用），宿主持有
        `/x/<pid>/` 与 `/x/<pid>/<path:subpath>` 两条兜底路由，收到请求后
        按**当前**路由表分发。重载时把 router_app 整个换掉即可。
        """
        if _app is None:
            raise PluginError("程序尚未初始化，无法注册蓝图")
        prefix = str(url_prefix or ("/x/%s" % self._rt.id)).rstrip("/")
        if not prefix.startswith("/x/%s" % self._rt.id):
            raise PluginError("插件路由必须挂在 /x/%s 下" % self._rt.id)
        # 每个插件有自己的 router_app，蓝图名只要在本插件内唯一即可；不能跨插件
        # 比较（两个插件都叫 "main" 是很正常的事）。
        for item in self._rt.blueprints:
            if item["name"] == bp.name:
                raise PluginError("蓝图 %r 已注册过" % bp.name)
        app = self._rt.router_app
        if app is None:
            from flask import Flask
            app = Flask("ccp_router_%s" % self._rt.id.replace("-", "_"))
            app.config.update(TESTING=False, PROPAGATE_EXCEPTIONS=True)
            # 插件里用 session 时不能因为没设密钥就 500；沿用宿主密钥，插件页面
            # 与主程序共享同一个会话 cookie（插件本来就在同一个域下）。
            try:
                app.secret_key = _app.secret_key
            except Exception:
                pass
            # 宿主给每个请求生成的 CSP nonce 通过 environ 传进来，挂到子应用的 g 上，
            # 这样插件模板里的 `nonce="{{ csp_nonce }}"` / ctx.nonce() 仍然可用。
            app.before_request(_plugin_request_setup)
            self._rt.router_app = app
        try:
            app.register_blueprint(bp, url_prefix=prefix)
        except Exception as exc:
            raise PluginError("注册插件路由失败：%s" % exc)
        self._rt.blueprints.append({"name": bp.name, "prefix": prefix})
        return bp

    def route(self, rule, methods=("GET",), endpoint=None):
        """语法糖：ctx.route("/picked") 直接建一条 /x/<id>/picked 路由。

        用法：
            @ctx.route("/picked", methods=["GET"])
            def picked():
                return ctx.render("picked.html")
        """
        from flask import Blueprint
        name = "ccp_%s_%s" % (self._rt.id.replace("-", "_"),
                              (endpoint or rule.strip("/").replace("/", "_") or "root")[:30])
        bp = Blueprint(name, __name__)
        registered = {"bp": None}

        def deco(fn):
            bp.add_url_rule(rule, endpoint=endpoint or fn.__name__, view_func=fn,
                            methods=[m.upper() for m in methods])
            if registered["bp"] is None:
                self.blueprint(bp)
                registered["bp"] = bp
            return fn
        return deco

    # -- 事件 / 定时 ---------------------------------------------------
    def hook(self, event, fn):
        register_hook(self._rt, event, fn)
        return fn

    def on(self, event):
        """装饰器写法：@ctx.on("call.after")"""
        def deco(fn):
            register_hook(self._rt, event, fn)
            return fn
        return deco

    def every(self, seconds, fn, name=""):
        seconds = max(1.0, float(seconds))
        self._rt.jobs.append({
            "name": str(name or getattr(fn, "__name__", ""))[:40],
            "interval": seconds,
            "next": time.time() + seconds,
            "fn": fn,
        })
        _ensure_scheduler()
        return fn

    # -- 宿主能力 -----------------------------------------------------
    @property
    def config(self):
        self._require("config:read")
        return dict(_host_call("get_config") or {})

    def update_config(self, patch):
        self._require("config:write")
        cfg = dict(_host_call("get_config") or {})
        cfg.update(patch or {})
        _host_call("save_config", cfg)
        return cfg

    class _Roster(object):
        def __init__(self, api):
            self._api = api

        def all(self):
            self._api._require("roster:read")
            return list(_host_call("get_roster") or [])

        def count(self):
            return len(self.all())

        def add(self, number, name):
            self._api._require("roster:write")
            number, name = str(number).strip(), str(name).strip()
            if not number or not name:
                raise PluginError("学号和姓名都不能为空")
            roster = list(_host_call("get_roster") or [])
            for item in roster:
                if str(item.get("number")) == number:
                    item["name"] = name
                    break
            else:
                roster.append({"number": number, "name": name})
            _host_call("save_roster", roster)
            return roster

        def remove(self, number):
            self._api._require("roster:write")
            roster = [it for it in (_host_call("get_roster") or [])
                      if str(it.get("number")) != str(number)]
            _host_call("save_roster", roster)
            return roster

    class _Calls(object):
        def __init__(self, api):
            self._api = api

        def recent(self, limit=20):
            self._api._require("calls:read")
            items = list(_host_call("get_calls") or [])
            return items[-max(1, int(limit)):][::-1]

        def all(self):
            self._api._require("calls:read")
            return list(_host_call("get_calls") or [])

        def today(self):
            prefix = time.strftime("%Y-%m-%d")
            return [r for r in self.all() if str(r.get("time", "")).startswith(prefix)]

        def stats(self):
            items = self.all()
            today = [r for r in items if str(r.get("time", "")).startswith(
                time.strftime("%Y-%m-%d"))]
            by_number = {}
            for rec in items:
                key = (str(rec.get("number") or ""), str(rec.get("name") or ""))
                by_number[key] = by_number.get(key, 0) + 1
            top = sorted(by_number.items(), key=lambda kv: -kv[1])[:10]
            return {
                "total": len(items),
                "today": len(today),
                "students": len(by_number),
                "top": [{"number": k[0], "name": k[1], "count": v} for k, v in top],
            }

    @property
    def roster(self):
        return PluginAPI._Roster(self)

    @property
    def calls(self):
        return PluginAPI._Calls(self)

    def say(self, text):
        """让本机用语音读一句话（叫号同一个 TTS 引擎）。"""
        self._require("tts:speak")
        text = str(text or "").strip()[:500]
        if not text:
            return False
        _host_call("speak", text, dict(_host_call("get_config") or {}))
        return True

    def notify(self, title, message="", level="info"):
        """桌面通知气泡。"""
        self._require("notify")
        text = ("[%s] %s" % (title, message)).strip()
        _host_call("notify", text[:300], level)
        return True

    def http_get_json(self, url, timeout=5, headers=None):
        """GET 一个 JSON（需要 net 权限）。只允许 http/https，响应上限 2MB。"""
        self._require("net")
        import urllib.request
        text = str(url or "").strip()
        if not re.match(r"^https?://", text, re.I):
            raise PluginError("只支持 http/https 地址")
        req = urllib.request.Request(text, headers=dict(headers or {}))
        req.add_header("User-Agent", "ClassCaller-Plugin/%s" % self._rt.id)
        with urllib.request.urlopen(req, timeout=max(1, min(30, float(timeout)))) as resp:
            raw = resp.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024:
            raise PluginError("响应过大（>2MB）")
        return json.loads(raw.decode("utf-8", "replace"))

    def http_post_json(self, url, payload, timeout=5, headers=None):
        """POST 一个 JSON（需要 net 权限）。"""
        self._require("net")
        import urllib.request
        text = str(url or "").strip()
        if not re.match(r"^https?://", text, re.I):
            raise PluginError("只支持 http/https 地址")
        body = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(text, data=body, method="POST")
        req.add_header("Content-Type", "application/json; charset=utf-8")
        req.add_header("User-Agent", "ClassCaller-Plugin/%s" % self._rt.id)
        for key, val in (headers or {}).items():
            req.add_header(str(key), str(val))
        with urllib.request.urlopen(req, timeout=max(1, min(30, float(timeout)))) as resp:
            raw = resp.read(256 * 1024)
        try:
            return json.loads(raw.decode("utf-8", "replace"))
        except Exception:
            return {"raw": raw.decode("utf-8", "replace")[:2000]}

    # -- 杂项 ---------------------------------------------------------
    def current_user(self):
        try:
            import login
            return login.current_user()
        except Exception:
            return None

    def nonce(self):
        """当前请求的 CSP nonce（widget 里写内联 <script> 要用）。"""
        try:
            from flask import g
            return getattr(g, "csp_nonce", "")
        except Exception:
            return ""

    def audit(self, action, detail=""):
        user = self.current_user() or {}
        try:
            _host_call("audit", "plugin_" + str(action)[:40],
                       user_id=user.get("id", ""),
                       username=user.get("username", ""),
                       target=self._rt.id, ip="", detail=str(detail)[:200])
        except Exception:
            pass

    @staticmethod
    def now():
        import datetime as _dt
        return _dt.datetime.now()

    @staticmethod
    def today():
        import datetime as _dt
        return _dt.date.today()

    def __repr__(self):
        return "<PluginAPI %s v%s>" % (self._rt.id, self._rt.manifest["version"])


# ---------------------------------------------------------------------------
# 钩子注册与派发
# ---------------------------------------------------------------------------
def _registered_blueprints():
    try:
        return set(_app.blueprints.keys())
    except Exception:
        return set()


def _invalidate_hook_cache():
    global _hook_chain_cache
    _hook_chain_cache = None


def register_hook(rt, event, fn):
    if event not in HOOKS:
        raise PluginError("未知事件：%r（可用：%s）"
                          % (event, " / ".join(sorted(HOOKS))))
    if event == "call.before" and "calls:veto" not in rt.manifest["permissions"]:
        # 能拦叫号 = 能让课堂听不到叫号，属于敏感能力，必须显式声明
        raise PluginPermissionError(
            "插件 %s 想在叫号前插手，需要在 plugin.json 的 permissions 里加 "
            "calls:veto" % rt.id)
    if not callable(fn):
        raise PluginError("钩子必须是可调用对象")
    rt.hooks.setdefault(event, []).append(fn)
    _invalidate_hook_cache()
    return fn


def _hook_chain(event):
    global _hook_chain_cache
    if _hook_chain_cache is None:
        chain = {}
        for rt in list(_runtimes.values()):
            for ev, fns in rt.hooks.items():
                for fn in fns:
                    chain.setdefault(ev, []).append(
                        (rt.manifest["priority"], rt.id, rt, fn))
        for ev in chain:
            chain[ev].sort(key=lambda item: (item[0], item[1]))
        _hook_chain_cache = chain
    return list(_hook_chain_cache.get(event, []))


def dispatch(event, payload=None):
    """按优先级依次调用插件钩子。

    返回 {"payload", "vetoed", "reason", "plugin", "errors"}：
      * 钩子返回 dict 会合并进 payload（可改参数）；
      * 钩子返回 False，或返回 {"cancel": True, "reason": "..."} 表示否决；
      * 单个钩子抛异常只记日志，不影响其它插件和主流程。
    """
    payload = dict(payload or {})
    result = {"payload": payload, "vetoed": False, "reason": "",
              "plugin": "", "errors": []}
    for _priority, pid, rt, fn in _hook_chain(event):
        if not rt.enabled or not rt.loaded:
            continue
        try:
            ret = fn(payload)
        except Exception as exc:
            rt.streak += 1
            _note_error(rt, "事件 %s" % event, exc)
            result["errors"].append("%s: %s" % (pid, exc))
            continue
        rt.streak = 0
        if ret is False:
            result.update(vetoed=True, plugin=pid)
        elif isinstance(ret, dict):
            if ret.get("cancel"):
                result.update(vetoed=True, plugin=pid,
                              reason=str(ret.get("reason") or ""))
            payload.update({k: v for k, v in ret.items()
                            if k not in ("cancel", "reason")})
    return result


def _note_error(rt, where, exc):
    rt.errors += 1
    rt.last_error = "%s：%s" % (where, exc)
    rt.log("%s 失败：%s\n%s" % (where, exc, traceback.format_exc(limit=3)),
           level="error")
    if rt.streak >= MAX_ERRORS and rt.enabled:
        rt.log("连续出错 %d 次，已自动禁用" % rt.streak, level="error")
        try:
            disable(rt.id, reason="连续出错 %d 次，已自动禁用" % rt.streak)
        except Exception:
            pass


# ---------------------------------------------------------------------------
# 定时任务
# ---------------------------------------------------------------------------
def _ensure_scheduler():
    global _scheduler
    with _LOCK:
        if _scheduler is not None and _scheduler.is_alive():
            return
        _stop_event.clear()
        _scheduler = threading.Thread(target=_scheduler_loop,
                                      name="plugin-timer", daemon=True)
        _scheduler.start()


def _scheduler_loop():
    while not _stop_event.is_set():
        try:
            time.sleep(0.5)
        except Exception:
            return
        now = time.time()
        for rt in list(_runtimes.values()):
            if not rt.enabled or not rt.loaded or not rt.jobs:
                continue
            for job in list(rt.jobs):
                if now < job["next"]:
                    continue
                job["next"] = now + job["interval"]
                try:
                    job["fn"]()
                    rt.streak = 0
                except Exception as exc:
                    rt.streak += 1
                    _note_error(rt, "定时任务 %s" % (job["name"] or "?"), exc)


def stop_scheduler():
    _stop_event.set()


# ---------------------------------------------------------------------------
# 模板渲染（插件自己的 templates/）
# ---------------------------------------------------------------------------
def render_plugin_template(pid, template_name, **context):
    entry = entry_of(pid)
    if not entry or entry.get("broken"):
        raise PluginError("插件不存在：%s" % pid)
    if _app is None:
        raise PluginError("程序尚未初始化，无法渲染插件模板")
    from jinja2 import ChoiceLoader, FileSystemLoader
    where = os.path.dirname(str(template_name).replace("\\", "/"))
    name = os.path.basename(str(template_name))
    tpl_dir = os.path.join(entry["folder"], "templates", where)
    if not os.path.isdir(tpl_dir):
        raise PluginError("模板目录不存在：templates/%s" % where)
    # 按「插件 + 模板目录 + mtime」缓存 Environment：以前每次渲染都 overlay 出一个
    # 新 Environment，模板缓存全废，主页卡片每刷新一次就要重新读盘编译一遍。
    try:
        stamp = os.stat(tpl_dir).st_mtime_ns
    except OSError:
        stamp = 0
    key = (pid, where)
    cached = _TPL_ENVS.get(key)
    if cached is not None and cached[0] == stamp:
        env = cached[1]
    else:
        env = _app.jinja_env.overlay(
            loader=ChoiceLoader([FileSystemLoader(tpl_dir),
                                 _app.jinja_env.loader]))
        _TPL_ENVS[key] = (stamp, env)
    ctx = {"plugin": entry["manifest"], "settings": read_settings(pid),
           "id": pid}
    try:
        from flask import g
        ctx["csp_nonce"] = getattr(g, "csp_nonce", "")
        ctx["current_user"] = None
        import login
        ctx["current_user"] = login.current_user()
    except Exception:
        pass
    ctx.update(context)
    return env.get_template(name).render(**ctx)


# ---------------------------------------------------------------------------
# 生命周期
# ---------------------------------------------------------------------------
def _import_entry(rt, entry=None):
    """import 插件入口文件并调用 register(ctx)。

    只负责「把这一版代码装进 rt」，不碰 rt.loaded / rt.enabled / rt.router_snapshot
    ——由调用方（load 或 reload_plugin）决定什么时候对外生效。
    """
    if entry is None:
        entry = entry_of(rt.id) or {}
    dep_issues = list(entry.get("dep_issues") or [])
    if dep_issues:
        # 依赖不满足的插件不 import：register() 里很可能直接用到依赖插件的能力
        raise PluginError("依赖未满足：%s" % "；".join(dep_issues))

    import importlib.util
    entry_file = _safe_join(rt.folder, rt.manifest["entry"])
    if not entry_file:
        raise PluginError("入口文件不存在：%s" % rt.manifest["entry"])
    mod_name = "ccplugin_%s" % rt.id.replace("-", "_")
    spec = importlib.util.spec_from_file_location(mod_name, entry_file)
    if spec is None or spec.loader is None:
        raise PluginError("无法加载 %s" % rt.manifest["entry"])
    module = importlib.util.module_from_spec(spec)
    sys.modules[mod_name] = module
    spec.loader.exec_module(module)
    ctx = PluginAPI(rt, module)
    rt.module = module
    rt.ctx = ctx
    register = getattr(module, "register", None)
    if not callable(register):
        raise PluginError("main.py 里没有 register(ctx) 函数")
    register(ctx)


def load(pid):
    """import 插件代码并调用 register(ctx)。已加载则直接返回。"""
    rt = _runtime_for(pid)
    if rt is None:
        entry = entry_of(pid)
        if entry and entry.get("broken"):
            raise PluginError(entry["error"])
        raise PluginError("插件不存在：%s" % pid)
    if rt.loaded:
        return rt
    started = time.time()
    rt.needs_restart = False        # 重新加载前先清掉旧标记（register 里可能再打上）
    rt.restart_reason = ""
    rt.router_app = None
    try:
        _import_entry(rt)
        rt.loaded = True
        rt.loaded_at = time.time()
        rt.loaded_version = rt.manifest["version"]
        _restart_flags.pop(rt.id, None)      # 新代码已经进来了，重启标记作废
        # 加载 ≠ 启用：禁用状态的插件也在启动时 import（Flask 3 不允许请求开始后
        # 再加路由），但钩子/卡片/按钮/定时任务都会被跳过，/x/<id>/ 一律 404。
        rt.enabled = is_enabled(rt.id)
        rt.streak = 0
        rt.router_snapshot = rt.router_app     # 建好了才对外发布
        try:
            rt.loaded_fp = _plugin_fingerprint(rt.folder)
        except Exception:
            rt.loaded_fp = ""
        if rt.jobs:
            _ensure_scheduler()
        rt.log("已加载 v%s（%.0f ms，%d 个钩子 / %d 个定时任务 / %d 条路由，%s）"
               % (rt.manifest["version"], (time.time() - started) * 1000,
                  sum(len(v) for v in rt.hooks.values()), len(rt.jobs),
                  len(rt.blueprints), "启用" if rt.enabled else "禁用"))
        return rt
    except Exception as exc:
        rt.log("加载失败：%s" % exc, level="error")
        _teardown(rt, keep_log=True)
        if isinstance(exc, PluginError):
            raise
        raise PluginError("加载失败：%s" % exc)


def _clear_plugin_bytecode(folder):
    """清掉插件目录里的 __pycache__，避免同秒同大小的旧 .pyc 被误用。"""
    try:
        for root, dirs, _files in os.walk(folder):
            if "__pycache__" in dirs:
                shutil.rmtree(os.path.join(root, "__pycache__"), ignore_errors=True)
                dirs.remove("__pycache__")
    except Exception:
        pass


def _purge_plugin_modules(rt):
    """把插件目录里加载过的 Python 模块从 sys.modules 里清掉。

    插件常用 `load_core()` 这种手法把同目录的 core.py 注册成独立模块名；只
    删 `ccplugin_<id>` 的话，重载后 core 还是旧代码。这里按文件路径反查，
    凡是 `__file__` 落在插件目录下的模块一并移除。
    """
    folder = os.path.abspath(rt.folder)
    prefix = folder + os.sep
    self_name = "ccplugin_%s" % rt.id.replace("-", "_")
    removed = 0
    for name, module in list(sys.modules.items()):
        try:
            if name == self_name:
                sys.modules.pop(name, None)
                removed += 1
                continue
            path = getattr(module, "__file__", None)
            if not path:
                continue
            path = os.path.abspath(path)
            if path == folder or path.startswith(prefix):
                sys.modules.pop(name, None)
                removed += 1
        except Exception:
            continue
    # 清掉 __pycache__：同一秒内改文件且大小不变时，.pyc 的 mtime 校验会误判
    # 缓存有效，加载到的还是旧代码。热重载场景宁可多编译一次。
    _clear_plugin_bytecode(folder)
    return removed


def _clear_registrations(rt):
    """把插件在内存里登记过的东西全清掉（钩子/定时/卡片/路由声明）。"""
    rt.hooks = {}
    rt.jobs = []
    rt.nav = []
    rt.widgets = []
    rt.styles = []
    rt.scripts = []
    rt.blueprints = []
    _invalidate_hook_cache()


def _detach(rt, keep_log=False):
    """拆掉插件的模块与注册，但**故意保留** router_snapshot。

    热重载用它：旧的路由表继续对外服务（视图函数还引用着旧模块的 globals，
    Python 不会回收），等新代码 import + register 成功后再整体替换快照。
    这样重载窗口里插件页面不会 404，坏保存也能退回旧版本继续用。
    """
    if rt.module is not None:
        try:
            unregister = getattr(rt.module, "unregister", None)
            if callable(unregister) and rt.ctx is not None:
                unregister(rt.ctx)
        except Exception as exc:
            rt.log("unregister 抛错：%s" % exc, level="warn")
    _clear_registrations(rt)
    rt.router_app = None
    rt.ctx = None
    rt.module = None
    _purge_plugin_modules(rt)


def _teardown(rt, keep_log=False):
    """彻底清理（卸载/加载失败/目录被删时用），连快照一起丢弃。"""
    _detach(rt, keep_log=keep_log)
    rt.router_snapshot = None
    rt.loaded = False
    rt.enabled = False


def unload(pid):
    rt = _runtimes.get(pid)
    if rt is None:
        return False
    _teardown(rt)
    rt.log("已卸载")
    return True


def enable(pid, persist=True):
    """启用（必要时先加载）。返回 runtime。"""
    entry = entry_of(pid)
    if not entry:
        raise PluginError("插件不存在：%s" % pid)
    if entry.get("broken"):
        raise PluginError(entry["error"])
    dep_issues = list(entry.get("dep_issues") or [])
    if dep_issues:
        raise PluginError("依赖未满足：%s" % "；".join(dep_issues))
    rt = _runtime_for(pid)
    if rt is None:
        raise PluginError("插件无法初始化：%s" % pid)
    if not rt.loaded:
        load(pid)
    elif rt.loaded_fp:
        # 禁用期间文件被改过：启用前先把新代码换进来，别让用户看到旧版本
        try:
            if _plugin_fingerprint(rt.folder) != rt.loaded_fp:
                reload_plugin(pid, "启用前检测到文件已更新")
                rt = _runtimes.get(pid) or rt
        except Exception as exc:
            rt.log("启用前检查文件更新失败：%s" % exc, level="warn")
    rt.enabled = True
    rt.streak = 0
    if persist:
        _patch_state(pid, enabled=True, enabled_at=time.strftime("%Y-%m-%d %H:%M:%S"))
        rt.log("已启用")
    if rt.jobs:
        _ensure_scheduler()
    return rt


def disable(pid, reason="", persist=True):
    rt = _runtimes.get(pid)
    if persist:
        _patch_state(pid, enabled=False, disabled_reason=str(reason or "")[:200])
    if rt is None:
        return False
    rt.enabled = False
    rt.log("已禁用%s" % ("：%s" % reason if reason else ""), level="warn")
    return True


def set_enabled(pid, enabled, actor=""):
    if enabled:
        enable(pid)
    else:
        disable(pid, reason=actor and ("由 %s 禁用" % actor) or "")
    required, reason = restart_info(pid)
    return {"id": pid, "enabled": bool(enabled),
            "needs_restart": required,
            "restart_required": required,
            "restart_reason": reason}


#: 每个插件一把可重入锁：同一插件的重载串行化（监听线程 vs 管理员点按钮 vs
#: 插件升级），不同插件之间互不阻塞。
_RUNTIME_LOCKS = {}
_RUNTIME_LOCKS_GUARD = threading.Lock()


def _runtime_lock(pid):
    with _RUNTIME_LOCKS_GUARD:
        lock = _RUNTIME_LOCKS.get(pid)
        if lock is None:
            lock = threading.RLock()
            _RUNTIME_LOCKS[pid] = lock
        return lock


def _scan_reload_entry(pid):
    """只读取指定插件的最新清单，不修改全局发现缓存或任何 runtime。"""
    if not _ID_RE.match(pid):
        return None
    for root in plugin_roots():
        if not os.path.isdir(root):
            continue
        folder = os.path.join(root, pid)
        if not os.path.isdir(folder):
            continue
        if not os.path.isfile(os.path.join(folder, "plugin.json")):
            continue
        try:
            raw = _load_manifest_json(folder)
            if _type_of(folder, raw) != "feature":
                continue
            manifest = parse_manifest(folder, pid, raw, strict=False)
        except PluginError as exc:
            return {"id": pid, "folder": os.path.abspath(folder),
                    "broken": True, "error": str(exc),
                    "manifest": None, "builtin": False, "dep_issues": []}
        except Exception as exc:
            return {"id": pid, "folder": os.path.abspath(folder),
                    "broken": True, "error": "读取失败：%s" % exc,
                    "manifest": None, "builtin": False, "dep_issues": []}
        if manifest["type"] != "feature":
            continue
        return {"id": pid, "folder": manifest["folder"],
                "manifest": manifest, "broken": False, "error": "",
                "builtin": manifest["builtin"], "dep_issues": []}
    return None


def _reload_candidate_entry(pid):
    """为候选版本生成完整发现条目；失败时不提交给全局发现缓存。"""
    baseline = discover()
    entry = _scan_reload_entry(pid)
    if entry is None:
        raise PluginError("插件不存在：%s" % pid)
    if entry.get("broken"):
        raise PluginError(entry.get("error") or "重新读取插件清单失败")
    found = dict(baseline)
    found[pid] = entry
    reports = _dependency_reports(found)
    entry["dep_issues"] = reports.get(pid) or []
    return entry


def _save_plugin_modules(rt):
    """保存插件入口及目录内子模块的 sys.modules 映射，供失败时原样放回。"""
    saved = {}
    folder = os.path.abspath(rt.folder)
    prefix = folder + os.sep
    self_name = "ccplugin_%s" % rt.id.replace("-", "_")
    for name, module in list(sys.modules.items()):
        try:
            if name == self_name:
                saved[name] = module
                continue
            path = getattr(module, "__file__", None)
            if not path:
                continue
            path = os.path.abspath(path)
            if path == folder or path.startswith(prefix):
                saved[name] = module
        except Exception:
            continue
    return saved


def _retire_loaded_runtime(rt):
    """停用并摘除一个 runtime 的注册；不清 sys.modules，避免误删新版模块。"""
    if rt is None:
        return
    if rt.module is not None:
        try:
            unregister = getattr(rt.module, "unregister", None)
            if callable(unregister) and rt.ctx is not None:
                unregister(rt.ctx)
        except Exception as exc:
            rt.log("unregister 抛错：%s" % exc, level="warn")
    _clear_registrations(rt)
    rt.router_app = None
    rt.router_snapshot = None
    rt.ctx = None
    rt.module = None


def _commit_reload_runtime(pid, old_rt, candidate, entry):
    """一次性发布新 runtime 与新清单；调用前候选代码必须已完整加载。"""
    global _discovered
    with _LOCK:
        current = discover()
        found = {}
        for key, value in current.items():
            found[key] = dict(value) if isinstance(value, dict) else value
        found[pid] = entry
        reports = _dependency_reports(found)
        for key, value in found.items():
            if isinstance(value, dict):
                value["dep_issues"] = reports.get(key) or []
        _discovered = found
        _runtimes[pid] = candidate
        if old_rt is not None:
            old_rt.enabled = False
            old_rt.loaded = False
        _invalidate_hook_cache()


def reload_plugin(pid, reason="手动重载", actor=""):
    """运行中重新加载一个插件：先完整构建候选版本，成功后才原子切换。

    与早期实现的区别（2.1.03）：
      * **先建后切**：旧模块、ctx、钩子、定时任务和路由表在候选版本 import +
        register 全部成功前保持原样，重载窗口里旧版本继续完整工作；
      * **失败回滚**：新代码有语法错误、清单损坏、缺 register 或 register 抛错时，
        只清理候选版本并放回旧模块，旧版本不会变成只剩路由壳的空状态；
      * **并发串行**：同一插件同时只允许一个重载（自动监听与管理页按钮撞车也不会
        重复注册蓝图/钩子）。
    """
    pid = str(pid or "")
    with _runtime_lock(pid):
        old_rt = _runtimes.get(pid)
        was_enabled = bool(old_rt.enabled) if old_rt is not None else is_enabled(pid)
        was_loaded = bool(old_rt and old_rt.loaded)
        old_count = old_rt.reload_count if old_rt is not None else 0
        started = time.time()
        candidate = None
        candidate_entry = None
        saved_modules = {}
        try:
            candidate_entry = _reload_candidate_entry(pid)
            candidate = PluginRuntime(candidate_entry["manifest"])
            if old_rt is not None:
                candidate.logs = deque(old_rt.logs, maxlen=MAX_LOG_LINES)
                candidate.errors = old_rt.errors
                # 先摘下旧模块，确保新版能重新 import 入口与同目录子模块。
                saved_modules = _save_plugin_modules(old_rt)
                _purge_plugin_modules(old_rt)
            _clear_plugin_bytecode(candidate.folder)
            previous_entry = getattr(_RELOAD_SCOPE, "entry", None)
            _RELOAD_SCOPE.entry = candidate_entry
            try:
                _import_entry(candidate, entry=candidate_entry)
            finally:
                _RELOAD_SCOPE.entry = previous_entry
            # 候选版本至此已完整可用；以下字段只属于新 runtime，尚未对外发布。
            candidate.router_snapshot = candidate.router_app
            candidate.loaded_at = time.time()
            candidate.loaded_version = candidate.manifest["version"]
            candidate.enabled = was_enabled
            candidate.streak = 0
            candidate.last_error = ""
            candidate.last_reload_error = ""
            candidate.needs_restart = False
            candidate.restart_reason = ""
            try:
                candidate.loaded_fp = _plugin_fingerprint(candidate.folder)
            except Exception:
                candidate.loaded_fp = ""
            candidate.last_reload = time.time()
            candidate.reload_count = old_count + 1
            candidate.loaded = True
            _commit_reload_runtime(pid, old_rt, candidate, candidate_entry)
        except Exception as exc:
            # 只清理候选；old_rt 从未被 detach，跳过这一步也能原样继续服务。
            if candidate is not None:
                try:
                    _retire_loaded_runtime(candidate)
                except Exception:
                    pass
                try:
                    _purge_plugin_modules(candidate)
                except Exception:
                    pass
            # 把重载前保存在内存里的旧模块映射放回去，插件对自身/同目录模块的
            # 后续 import 仍拿到旧对象，而不是候选留下的半成品或 ModuleNotFound。
            if saved_modules:
                sys.modules.update(saved_modules)
            msg = str(exc) if isinstance(exc, PluginError) else "加载失败：%s" % exc
            target_rt = old_rt
            if target_rt is None and candidate_entry is not None:
                # 首次加载失败没有旧实例可保留，留一个未加载的 runtime 记录错误。
                target_rt = PluginRuntime(candidate_entry["manifest"])
                target_rt.enabled = was_enabled
                _runtimes[pid] = target_rt
            if target_rt is not None:
                target_rt.last_error = msg[:300]
                target_rt.last_reload_error = msg[:300]
                target_rt.log("热重载失败：%s" % msg, level="error")
                if old_rt is not None and was_loaded:
                    target_rt.log("已继续使用重载前的旧版本（修复后保存即可自动重试）",
                                  level="warn")
            if isinstance(exc, PluginError):
                raise
            raise PluginError("加载失败：%s" % exc)

        # 提交点之后旧实例已不在服务；停掉它的 unregister/注册表，但绝不 purge
        # sys.modules（里面装的是刚落成的新版模块）。
        _restart_flags.pop(pid, None)
        _retire_loaded_runtime(old_rt)
        if candidate.jobs and candidate.enabled:
            _ensure_scheduler()
        # 同步监听记录，避免手动重载后监听线程再自动重载一次
        try:
            fp_now = _plugin_fingerprint(candidate.folder)
            if fp_now:
                _WATCH["seen"][pid] = {"fp": fp_now, "stable": 0, "loaded": fp_now}
        except Exception:
            pass
        candidate.log("已热重载（%s，第 %d 次）" % (reason, candidate.reload_count))
        return plugin_info(pid)


# ---------------------------------------------------------------------------
# 自动热重载：监听插件目录 mtime+size 变化
# ---------------------------------------------------------------------------
_WATCH = {
    "thread": None,
    "stop": None,
    "seen": {},            # pid -> {"fp","stable","loaded","failed_fp","attempts","next_try"}
    "dirs": set(),         # 上一轮扫描到的插件目录（只用来判断"结构变了"）
    "interval": 2.0,
    "enabled": True,
    "auto": True,          # 测试/嵌入可关掉自动启动
    "started_at": 0.0,
}


def _plugin_fingerprint(folder):
    """目录指纹：文件名 + 大小 + mtime（跳过 __pycache__/.git/临时文件）。"""
    digest = hashlib.sha1()
    skip_dirs = {"__pycache__", ".git", "node_modules", ".idea", ".vscode"}
    try:
        for root, dirs, files in os.walk(folder):
            dirs[:] = sorted(d for d in dirs if d not in skip_dirs)
            for name in sorted(files):
                if name.endswith((".pyc", ".pyo", ".tmp", ".swp")) or name.startswith("~"):
                    continue
                path = os.path.join(root, name)
                try:
                    st = os.stat(path)
                except OSError:
                    continue
                rel = os.path.relpath(path, folder).replace("\\", "/")
                digest.update(("%s:%d:%d\n" % (rel, st.st_size,
                                                st.st_mtime_ns)).encode("utf-8", "replace"))
    except Exception:
        return ""
    return digest.hexdigest()


def hot_reload_state():
    """给管理页/接口看的自动重载状态。"""
    return {
        "enabled": bool(_WATCH["enabled"]),
        "running": bool(_WATCH["thread"] and _WATCH["thread"].is_alive()),
        "interval": _WATCH["interval"],
        "watched": len(_WATCH["seen"]),
        "started_at": _WATCH["started_at"],
    }


def _watch_config_enabled():
    try:
        cfg = _host_call("get_config") or {}
        value = cfg.get("plugin_hot_reload", True)
        return bool(value)
    except Exception:
        return True


def _scan_plugin_dirs():
    """只扫目录结构（不解析清单），用于发现新增/删除的插件目录。"""
    found = set()
    for root in plugin_roots():
        try:
            names = os.listdir(root)
        except OSError:
            continue
        for name in names:
            if not _ID_RE.match(name):
                continue
            folder = os.path.join(root, name)
            if os.path.isdir(folder) and os.path.isfile(os.path.join(folder, "plugin.json")):
                found.add(name)
    return found


def _watch_loop(stop_event):
    # 第一轮只记录基线，不触发重载
    baseline = {}
    for pid, entry in discover().items():
        if entry.get("broken"):
            continue
        baseline[pid] = _plugin_fingerprint(entry["folder"])
    _WATCH["seen"] = {pid: {"fp": fp, "stable": 0, "loaded": fp,
                            "failed_fp": "", "attempts": 0, "next_try": 0.0}
                      for pid, fp in baseline.items()}
    _WATCH["dirs"] = _scan_plugin_dirs()
    while not stop_event.is_set():
        try:
            if _WATCH["enabled"]:
                # 只有"目录结构变了"才重新发现；坏插件/主题插件目录也算结构的一部分，
                # 不能用 seen 反推（否则会每 2 秒全量重扫一次）。
                dirs = _scan_plugin_dirs()
                if dirs != _WATCH.get("dirs"):
                    _WATCH["dirs"] = dirs
                    discover(refresh=True)
                    known = set(_WATCH["seen"].keys())
                    for pid in sorted(dirs - known):
                        entry = entry_of(pid)
                        if not entry or entry.get("broken"):
                            continue
                        fp = _plugin_fingerprint(entry["folder"])
                        # 只登记、不自动启用：往 data/plugins 里丢一个目录不应该
                        # 等于"执行代码"，必须由管理员在插件页明确启用。
                        _WATCH["seen"][pid] = {"fp": fp, "stable": 0, "loaded": fp,
                                               "failed_fp": "", "attempts": 0,
                                               "next_try": 0.0}
                        # 明确落盘为"未启用"：manifest 里的 default_enabled 只用于
                        # 安装包/首次启动，不该让"往目录里丢一份代码"直接生效。
                        try:
                            _patch_state(pid, enabled=False,
                                         disabled_reason="新发现的插件目录，等待管理员启用")
                        except Exception:
                            pass
                        print("[插件] 发现新插件目录 %s（未启用；到插件页启用后生效）" % pid)
                    for pid in known - dirs:
                        _WATCH["seen"].pop(pid, None)

                for pid, entry in list(discover().items()):
                    if entry.get("broken"):
                        continue
                    rec = _WATCH["seen"].get(pid)
                    fp = _plugin_fingerprint(entry["folder"])
                    if not fp:
                        continue
                    if rec is None:
                        _WATCH["seen"][pid] = {"fp": fp, "stable": 0, "loaded": fp,
                                               "failed_fp": "", "attempts": 0,
                                               "next_try": 0.0}
                        continue
                    # 禁用状态不 import：管理员禁用插件后，改文件不应该又跑一遍代码。
                    # 只记录指纹；等管理员重新启用时 enable() 会检测到变化并重载。
                    if not is_enabled(pid):
                        rec["fp"] = fp
                        rec["stable"] = 0
                        rec["failed_fp"] = ""
                        rec["attempts"] = 0
                        rec["next_try"] = 0.0
                        continue
                    if fp != rec["fp"]:
                        # 文件还在变，先记下等它稳定；文件变了也清掉失败记录，允许重试
                        rec["fp"] = fp
                        rec["stable"] = 0
                        rec["failed_fp"] = ""
                        rec["attempts"] = 0
                        rec["next_try"] = 0.0
                        continue
                    rec["stable"] += 1
                    if rec["stable"] >= 2 and fp != rec.get("loaded"):
                        # 同一份坏代码不要无限重试：失败后等文件再次变化
                        if rec.get("failed_fp") == fp:
                            continue
                        if time.time() < float(rec.get("next_try") or 0):
                            continue
                        try:
                            reload_plugin(pid, "文件变化自动热重载")
                            rec["loaded"] = fp
                            rec["stable"] = 0
                            rec["failed_fp"] = ""
                            rec["attempts"] = 0
                            rec["next_try"] = 0.0
                        except Exception as exc:
                            rec["attempts"] = int(rec.get("attempts") or 0) + 1
                            rec["failed_fp"] = fp
                            rec["stable"] = 0
                            # 指数退避：2s→4s→…→60s；文件再变会清零
                            rec["next_try"] = time.time() + min(
                                60.0, 2.0 ** min(6, rec["attempts"]))
                            print("[插件] 自动热重载 %s 失败（旧版本继续服务）：%s"
                                  % (pid, exc))
        except Exception:
            pass
        stop_event.wait(_WATCH["interval"])


def start_watcher():
    """启动后台监听线程（幂等）。配置 plugin_hot_reload=false 时只观察不重载。"""
    if not _WATCH.get("auto", True):
        return
    if _WATCH["thread"] is not None and _WATCH["thread"].is_alive():
        return
    stop_event = threading.Event()
    _WATCH["stop"] = stop_event
    _WATCH["enabled"] = _watch_config_enabled()
    _WATCH["started_at"] = time.time()
    thread = threading.Thread(target=_watch_loop, args=(stop_event,),
                              name="plugin-hot-reload", daemon=True)
    _WATCH["thread"] = thread
    thread.start()


def stop_watcher():
    stop = _WATCH["stop"]
    if stop is not None:
        stop.set()
    thread = _WATCH["thread"]
    if thread is not None and thread.is_alive():
        thread.join(timeout=2.0)
    _WATCH["thread"] = None
    _WATCH["stop"] = None


def set_hot_reload(enabled):
    """打开/关闭自动热重载（手动 /api/plugins/reload 始终可用）。"""
    _WATCH["enabled"] = bool(enabled)
    try:
        cfg = dict(_host_call("get_config") or {})
        cfg["plugin_hot_reload"] = bool(enabled)
        _host_call("save_config", cfg)
    except Exception:
        pass
    if enabled and (_WATCH["thread"] is None or not _WATCH["thread"].is_alive()):
        start_watcher()
    return hot_reload_state()


def status_of(pid):
    entry = entry_of(pid)
    rt = _runtimes.get(pid)
    required, reason = restart_info(pid)
    return {
        "id": pid,
        "exists": bool(entry),
        "broken": bool(entry and entry.get("broken")),
        "error": (entry or {}).get("error", ""),
        "enabled": is_enabled(pid),
        "loaded": bool(rt and rt.loaded),
        "needs_restart": required,
        "restart_required": required,
        "restart_reason": reason,
        "dep_issues": list((entry or {}).get("dep_issues") or []),
        "errors": int(rt.errors) if rt else 0,
        "last_error": (rt.last_error if rt else ""),
    }


# ---------------------------------------------------------------------------
# 对外快照
# ---------------------------------------------------------------------------
def _folder_label(folder):
    try:
        rel = os.path.relpath(folder, ROOT_DIR).replace("\\", "/")
        return rel
    except Exception:
        return folder


def plugin_info(pid, include_settings=True):
    entry = entry_of(pid)
    if not entry:
        return None
    rt = _runtimes.get(pid)
    st = state_of(pid)
    if entry.get("broken"):
        return {
            "id": pid, "name": pid, "version": "", "type": "feature",
            "description": "", "author": "", "icon": "⚠️", "builtin": False,
            "broken": True, "error": entry.get("error", ""),
            "enabled": False, "loaded": False, "needs_restart": False,
            "restart_required": False, "restart_reason": "",
            "dependency_ok": True, "dep_issues": [],
            "errors": 0, "last_error": "",
            "permissions": [], "hooks": [], "access": "user", "priority": 100,
            "nav": None, "default_enabled": False, "requires": {},
            "folder": _folder_label(entry["folder"]),
            "installed_at": st.get("installed_at", ""),
            "source": st.get("source", "user"),
            "settings_schema": [], "settings": {},
        }
    manifest = entry["manifest"]
    dep_issues = list(entry.get("dep_issues") or [])
    restart_required, restart_reason = restart_info(pid)
    info = {
        "id": pid,
        "name": manifest["name"],
        "version": manifest["version"],
        "type": manifest["type"],
        "api": manifest["api"],
        "description": manifest["description"],
        "author": manifest["author"],
        "license": manifest["license"],
        "homepage": manifest["homepage"],
        "icon": manifest["icon"],
        "builtin": bool(manifest["builtin"]),
        "broken": False,
        "error": "",
        "enabled": is_enabled(pid),
        "loaded": bool(rt and rt.loaded),
        "needs_restart": restart_required,
        "restart_required": restart_required,
        "restart_reason": restart_reason,
        "dependency_ok": not dep_issues,
        "dep_issues": dep_issues,
        "errors": int(rt.errors) if rt else 0,
        "last_error": rt.last_error if rt else "",
        "last_reload": rt.last_reload if rt else 0.0,
        "reload_count": rt.reload_count if rt else 0,
        "permissions": [{"key": k, "label": PERMISSIONS.get(k, k)}
                        for k in manifest["permissions"]],
        "hooks": list(manifest["hooks"]),
        "access": manifest["access"],
        "priority": manifest["priority"],
        "nav": manifest["nav"],
        "default_enabled": manifest["default_enabled"],
        "requires": manifest["requires"],
        "folder": _folder_label(manifest["folder"]),
        "installed_at": st.get("installed_at", ""),
        "source": st.get("source", "builtin" if manifest["builtin"] else "user"),
        "settings_schema": manifest["settings"],
    }
    if include_settings:
        info["settings"] = read_settings(pid)
    return info


def list_plugins(include_settings=True, refresh=False):
    discover(refresh=refresh)
    items = [plugin_info(pid, include_settings) for pid in discover()]
    items = [it for it in items if it]
    items.sort(key=lambda it: (it["broken"], not it["enabled"],
                               not it["builtin"], it["name"]))
    return items


def nav_items(is_admin=True):
    """启用的插件注册的导航按钮（已按 order 排序）。"""
    out = []
    for rt in list(_runtimes.values()):
        if not rt.enabled or not rt.loaded:
            continue
        for item in rt.nav:
            if item["admin_only"] and not is_admin:
                continue
            out.append(dict(item))
    out.sort(key=lambda item: (item["order"], item["label"]))
    return out


def widget_items(page="index", is_admin=True):
    """某页面上要显示的插件卡片（HTML 已渲染）。"""
    out = []
    for rt in list(_runtimes.values()):
        if not rt.enabled or not rt.loaded:
            continue
        for item in rt.widgets:
            if item["page"] != page:
                continue
            if item["admin_only"] and not is_admin:
                continue
            when = item.get("when")
            if when is not None:
                try:
                    if not when():
                        continue
                except Exception as exc:
                    rt.streak += 1
                    _note_error(rt, "卡片显示条件", exc)
                    continue
            try:
                if item["template"]:
                    html = render_plugin_template(rt.id, item["template"],
                                                  **item["extra"])
                else:
                    html = item["html"] or ""
            except Exception as exc:
                rt.streak += 1
                _note_error(rt, "卡片渲染", exc)
                html = ('<p class="hint">插件 %s 的卡片渲染失败：%s</p>'
                        % (rt.id, str(exc)[:200]))
            out.append({
                "id": rt.id,
                "name": rt.manifest["name"],
                "title": item["title"] or rt.manifest["name"],
                "icon": rt.manifest["icon"],
                "html": html,
                "order": item["order"],
            })
    out.sort(key=lambda item: (item["order"], item["id"]))
    return out


# ---------------------------------------------------------------------------
# 页面注入
# ---------------------------------------------------------------------------
_MARK = "data-plugsys"

_PLUGSYS_CSS = "/static/plugsys.css"
_PLUGSYS_JS = "/static/plugsys.js"


def _boot_payload(logged_in, is_admin, page=""):
    payload = {
        "v": 1,
        "logged_in": bool(logged_in),
        "is_admin": bool(is_admin),
        "nav": nav_items(is_admin) if logged_in else [],
        "page": page,
        "app_version": app_version(),
    }
    has_widgets = bool(logged_in and widget_items(page or "index", is_admin))
    payload["has_widgets"] = has_widgets
    return payload


def _static_ver(name):
    """给 /static/plugsys.* 加 mtime 版本号，改完 CSS/JS 用户刷新就能拿到。"""
    try:
        return str(int(os.path.getmtime(os.path.join(BASE_DIR, "static", name))))
    except Exception:
        return "0"


def inject_assets(html, logged_in=False, is_admin=False, page="", nonce=""):
    """把插件系统的前端资源与启动配置插进 <head>；幂等。"""
    if not html or _MARK in html:
        return html
    parts = ['<link rel="stylesheet" href="%s?v=%s" %s>'
             % (_PLUGSYS_CSS, _static_ver("plugsys.css"), _MARK)]
    if logged_in:
        for rt in list(_runtimes.values()):
            if not rt.enabled or not rt.loaded:
                continue
            for url in rt.styles:
                parts.append('<link rel="stylesheet" href="%s">' % url)
    payload = json.dumps(_boot_payload(logged_in, is_admin, page),
                         ensure_ascii=False).replace("</", "<\\/")
    parts.append('<script type="application/json" id="plugsys-boot">%s</script>'
                 % payload)
    parts.append('<script src="%s?v=%s" defer%s></script>'
                 % (_PLUGSYS_JS, _static_ver("plugsys.js"),
                    (' nonce="%s"' % nonce) if nonce else ""))
    if logged_in:
        for rt in list(_runtimes.values()):
            if not rt.enabled or not rt.loaded:
                continue
            for url in rt.scripts:
                parts.append('<script src="%s" defer%s></script>'
                             % (url, (' nonce="%s"' % nonce) if nonce else ""))
    head = "".join(parts)
    if "</head>" in html:
        return html.replace("</head>", head + "</head>", 1)
    if "<body" in html:
        return html.replace("<body", head + "<body", 1)
    return html


def _guess_page(path):
    path = str(path or "/").rstrip("/") or "/"
    if path == "/":
        return "index"
    return path.strip("/").split("/")[0]


def apply_to_response(resp):
    """after_request：给 HTML 注入插件前端资源。出错绝不影响页面。"""
    try:
        if resp.mimetype != "text/html":
            return resp
        if getattr(resp, "direct_passthrough", False) or resp.is_streamed:
            return resp
        logged_in, is_admin = False, False
        try:
            import login
            user = login.current_user()
            logged_in = user is not None
            is_admin = bool(user and user.get("is_admin"))
        except Exception:
            pass
        nonce = ""
        try:
            from flask import g, request
            nonce = getattr(g, "csp_nonce", "")
            page = _guess_page(request.path)
        except Exception:
            page = ""
        html = resp.get_data(as_text=True)
        new = inject_assets(html, logged_in=logged_in, is_admin=is_admin,
                            page=page, nonce=nonce)
        if new != html:
            resp.set_data(new)
            resp.headers["Content-Length"] = str(len(new.encode("utf-8")))
    except Exception:
        pass
    return resp


def _plugin_request_setup():
    """子应用的 before_request：把宿主 request.environ 里带过来的上下文挂到 g。"""
    from flask import g, request
    try:
        g.csp_nonce = request.environ.get("ccp.csp_nonce", "")
    except Exception:
        pass


def _dispatch_plugin(pid, subpath=""):
    """宿主兜底路由：把 /x/<pid>/... 交给插件自己的虚拟路由表处理。

    为什么走 **WSGI 子请求**而不是 `adapter.match()` + 手动调 view：

    早期实现只借了子应用的 url_map 做匹配，视图函数还是在宿主的请求上下文里
    执行。结果是 `current_app`、`request`、`url_for`、`request.endpoint` 全是
    宿主的，插件模板里一句 `url_for('bp.index')` 就 BuildError 500；蓝图上的
    `before_request` / `after_request` / `errorhandler` 更是一条都不会跑（插件
    以为自己在鉴权，实际全放行）。这里把 `request.environ` 复制一份交给子应用
    的 `wsgi_app`，Flask 的那套语义（含严格斜杠 308、OPTIONS、session、g、
    错误处理）就都回来了。

    并发安全：只读 `rt.router_snapshot` 这个快照字段；重载期间旧快照继续对外
    服务，新表建好后整体替换，所以请求线程不会看到半成品，也不会被拆表打断。
    """
    from flask import abort, g, request
    from werkzeug.wrappers import Response as WSGIResponse
    rt = _runtimes.get(pid)
    router_app = getattr(rt, "router_snapshot", None) if rt is not None else None
    if router_app is None or not rt.enabled:
        abort(404)
    environ = dict(request.environ)
    # 插件的蓝图是带 `/x/<pid>` 前缀注册的（见 PluginAPI.blueprint），所以
    # PATH_INFO / SCRIPT_NAME 原样保留即可，路由表与浏览器地址一致。
    environ["ccp.csp_nonce"] = getattr(g, "csp_nonce", "")
    # 宿主的 werkzeug.request 对象不要带进子应用，让它按新 environ 自己建。
    environ.pop("werkzeug.request", None)
    # 子应用的 308/redirect 用 environ 里的 Host，天然就是用户浏览器访问的地址，
    # 不会再出现 Location: http://localhost/... 的问题；查询串也原样保留。
    return WSGIResponse.from_app(router_app, environ)


def _redirect_plugin_root(pid):
    """`/x/<pid>`（不带斜杠）→ `/x/<pid>/`，保持 Flask 原来的 strict_slashes 行为。"""
    from flask import redirect, request
    target = "/x/%s/" % pid
    if request.query_string:
        target += "?" + request.query_string.decode("utf-8", "replace")
    return redirect(target, code=308)


def _install_plugin_dispatch(flask_app):
    """在宿主上装兜底路由（幂等）。必须在处理第一个请求之前调用。"""
    methods = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]
    rules = (
        ("/x/<pid>", "_plg_redirect", _redirect_plugin_root, None, methods),
        ("/x/<pid>/", "_plg_dispatch_root", _dispatch_plugin, {"subpath": ""}, methods),
        ("/x/<pid>/<path:subpath>", "_plg_dispatch", _dispatch_plugin, None, methods),
    )
    for rule, endpoint, view, defaults, meths in rules:
        if endpoint in flask_app.view_functions:
            continue
        try:
            flask_app.add_url_rule(rule, endpoint=endpoint, view_func=view,
                                   defaults=defaults, methods=meths)
        except Exception as exc:
            print("[插件] 安装插件兜底路由失败：%s" % exc)


def plugin_gate():
    """before_request：/x/<id>/ 下的一切都要"插件存在且已启用"。

    安全闸门必须是 fail-closed：这里一旦抛异常（清单读不到、login 模块异常、
    jsonify 出错），一律拒绝，绝不"出错就放行"。
    """
    from flask import has_request_context, jsonify, request
    if not has_request_context():
        return None
    path = request.path or ""
    if not path.startswith("/x/"):
        return None
    pid = path[3:].split("/", 1)[0]
    try:
        entry = entry_of(pid)
        rt = _runtimes.get(pid)
        if not entry or entry.get("broken"):
            return ("", 404)
        if not (rt and rt.loaded and rt.enabled):
            return jsonify({"ok": False, "error": "插件已禁用：%s" % pid}), 404
        access = ((entry.get("manifest") or {}).get("access") or "user")
        if access == "admin":
            import login
            user = login.current_user()
            if not user:
                return jsonify({"ok": False, "need_login": True,
                                "error": "请先登录"}), 401
            if not user.get("is_admin"):
                return jsonify({"ok": False, "error": "需要管理员权限"}), 403
        return None
    except Exception as exc:
        try:
            rt = _runtimes.get(pid)
            if rt is not None:
                rt.log("访问控制检查异常（已拒绝请求）：%s" % exc, level="error")
            else:
                print("[插件] 访问控制检查异常（已拒绝请求）：%s" % exc)
        except Exception:
            pass
        return jsonify({"ok": False, "error": "插件访问控制异常"}), 500


# ---------------------------------------------------------------------------
# 安装包
# ---------------------------------------------------------------------------
def _norm_member(name):
    n = str(name or "").replace("\\", "/").strip()
    while n.startswith("./"):
        n = n[2:]
    if not n or n.startswith("/") or re.match(r"^[a-zA-Z]:", n):
        return None
    parts = [p for p in n.split("/") if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        return None
    if any(p.startswith(".") for p in parts):
        return None
    if any(set(p) & _BAD_NAME_CHARS for p in parts):
        return None
    ext = os.path.splitext(parts[-1])[1].lower()
    if ext in _FORBIDDEN_EXT:
        return None
    if ext not in ALLOWED_EXT:
        return None
    return "/".join(parts)


def _zip_entries(zf):
    entries = []
    total = 0
    for info in zf.infolist():
        if info.is_dir():
            continue
        rel = _norm_member(info.filename)
        if rel is None:
            raise PluginError("插件包含有不接受的文件：%s" % info.filename)
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise PluginError("插件包不允许符号链接：%s" % info.filename)
        if info.file_size > MAX_PACKAGE_BYTES:
            raise PluginError("单个文件过大：%s" % info.filename)
        total += info.file_size
        if total > MAX_TOTAL_BYTES:
            raise PluginError("解压后超过 %d MB"
                              % (MAX_TOTAL_BYTES // 1024 // 1024))
        if len(entries) >= MAX_FILES:
            raise PluginError("文件数量超过 %d 个" % MAX_FILES)
        entries.append((info, rel))
    if not entries:
        raise PluginError("插件包是空的")
    return entries


def _package_root(entries):
    rels = [rel for _info, rel in entries]
    if "plugin.json" in rels:
        return ""
    tops = {rel.split("/", 1)[0] for rel in rels if "/" in rel}
    if len(tops) == 1:
        top = next(iter(tops))
        if (top + "/plugin.json") in rels:
            return top + "/"
    raise PluginError("插件包里找不到 plugin.json（应放在压缩包根目录，"
                      "或唯一的顶层文件夹内）")


def _check_requires(manifest):
    """安装/升级前检查依赖（插件 + Python + 程序版本）；不满足抛 PluginError。"""
    issues = _dependency_issues_for(manifest, discover())
    if issues:
        raise PluginError("依赖未满足：%s" % "；".join(issues))
    return True


def _sha256_bytes(raw):
    return hashlib.sha256(raw).hexdigest()


def _check_package_sha256(raw, manifest, folder=None):
    """比对 plugin.json 里声明的 sha256，返回实际命中的哈希（没写就是 ""）。

    plugin.json 自己也在插件目录里，所以"对本目录的哈希"必须排除 plugin.json
    自身（_tree_sha256(..., exclude=("plugin.json",))）。为了兼容"发布包 zip
    哈希"的写法，zip 文件的 SHA-256 也对：任一匹配即通过。
    """
    declared = str((manifest or {}).get("sha256") or "").strip().lower()
    if not declared:
        return ""
    zip_hash = _sha256_bytes(raw)
    tree_hash = _tree_sha256(folder, exclude=("plugin.json",)) if folder else ""
    if declared in (zip_hash, tree_hash):
        return declared
    raise PluginError("校验失败：plugin.json 记录的 sha256 与插件包不一致"
                      "（记录 %s…，zip %s…，目录树 %s…）"
                      % (declared[:12], zip_hash[:12], (tree_hash or "—")[:12]))


def _extract_package(raw):
    """把插件包解到临时目录并解析清单，返回 (临时目录, 清单)。

    临时目录开在 data/plugins 下（与目标同一分区，后面 os.replace 才原子）；
    调用方负责清理，失败时这里已经清干净。
    """
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
    except Exception:
        raise PluginError("不是有效的 zip 文件")
    _ensure_dir(user_root())
    tmp = tempfile.mkdtemp(prefix=".install-", dir=user_root())
    try:
        with zf:
            entries = _zip_entries(zf)
            root = _package_root(entries)
            for info, rel in entries:
                dest = _safe_join(tmp, rel[len(root):], want_file=False)
                if not dest:
                    raise PluginError("非法路径：%s" % rel)
                parent = os.path.dirname(dest)
                if parent:
                    os.makedirs(parent, exist_ok=True)
                with open(dest, "wb") as out:
                    out.write(zf.read(info))
        return tmp, parse_manifest(tmp, None)
    except Exception:
        shutil.rmtree(tmp, ignore_errors=True)
        raise


def install_package(raw, overwrite=False, source="upload"):
    """校验收到的 zip 并安装到 data/plugins/<id>/。返回安装结果 dict。"""
    if not raw:
        raise PluginError("空文件")
    if len(raw) > MAX_PACKAGE_BYTES:
        raise PluginError("插件包超过 %d MB" % (MAX_PACKAGE_BYTES // 1024 // 1024))

    tmp, manifest = _extract_package(raw)
    pid = manifest["id"]
    try:
        if manifest["type"] != "feature":
            raise PluginError("这是主题包（type=theme），"
                              "请到「设置 → 界面主题」里导入")
        _check_package_sha256(raw, manifest, tmp)
        _check_requires(manifest)

        target = os.path.join(user_root(), pid)
        replaced = os.path.isdir(target)
        if replaced and not overwrite:
            raise PluginError("已存在同名插件 %s；如果要升级请勾选“覆盖同名插件”"
                              % pid)
        previous = _runtimes.get(pid)
        prev_loaded = bool(previous is not None and previous.loaded)
        prev_enabled = bool(previous is not None and previous.enabled)
        if replaced:
            backup = target + ".old-%d" % int(time.time())
            os.replace(target, backup)
            try:
                os.replace(tmp, target)
                tmp = ""
            finally:
                shutil.rmtree(backup, ignore_errors=True)
        else:
            os.replace(tmp, target)
            tmp = ""
    finally:
        if tmp and os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)

    discover(refresh=True)
    _patch_state(pid, source=str(source)[:20],
                 installed_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                 installed_version=manifest["version"])

    result = {"id": pid, "name": manifest["name"], "version": manifest["version"],
              "replaced": replaced, "enabled": False, "needs_restart": False,
              "warning": ""}
    # 真热重载：文件已经换到磁盘，直接把内存里的旧版本替换掉，不用重启程序
    try:
        info = reload_plugin(pid, reason="安装/覆盖后热重载")
        result["enabled"] = bool(info and info.get("enabled"))
        if not result["enabled"]:
            result["warning"] = "安装成功；插件当前处于禁用状态"
    except Exception as exc:
        result["warning"] = "安装成功，但热重载失败：%s" % exc
        result["needs_restart"] = True
        if prev_enabled:
            _patch_state(pid, enabled=False, last_error=str(exc)[:200])
    return result


def uninstall(pid, purge_data=False):
    entry = entry_of(pid)
    if not entry:
        raise PluginError("插件不存在：%s" % pid)
    if entry.get("broken"):
        raise PluginError(entry.get("error") or "插件损坏")
    if entry["manifest"]["builtin"]:
        raise PluginError("内置插件不能卸载（可以禁用）")
    folder = os.path.realpath(entry["folder"])
    root = os.path.realpath(user_root())
    if not folder.startswith(root + os.sep):
        raise PluginError("只能卸载 data/plugins 下的插件")
    disable(pid, reason="已卸载")
    unload(pid)
    sys.modules.pop("ccplugin_%s" % pid.replace("-", "_"), None)
    shutil.rmtree(folder, ignore_errors=True)
    with _LOCK:
        st = load_state()
        st.pop(pid, None)
        _save_state(st)
    _runtimes.pop(pid, None)
    if purge_data:
        shutil.rmtree(data_dir_for(pid), ignore_errors=True)
    discover(refresh=True)
    return pid


# ---------------------------------------------------------------------------
# 完整性校验
#
# 目录树哈希算法固定（改算法 = 改可信清单，两边必须同步）：
#   1. 递归遍历插件目录，跳过 __pycache__、点号开头的隐藏文件/目录、
#      .pyc/.pyo（这些是运行期产物，和插件内容无关）；
#   2. 每个文件取相对路径，统一用 "/" 分隔；
#   3. 全部相对路径按字符串排序（保证跨机器、跨遍历顺序一致）；
#   4. 逐文件算 SHA-256（小写十六进制）；
#   5. 依次拼接 "相对路径\0文件哈希\n" 成一段 UTF-8 字节串，再整体算 SHA-256。
#
# 为什么不把树哈希写进 plugin.json：plugin.json 自己也在目录里，写进去就
# 变成"哈希包含自己的哈希"，永远对不上。所以：
#   * 已安装插件的树哈希（含 plugin.json）统一放 plugins/trusted.json，
#     由 build_tools/gen_plugin_trusted.py 生成；
#   * plugin.json 里的可选 sha256 用"排除自身"的树哈希（或发布包 zip 哈希），
#     安装/升级时校验，见 _check_package_sha256()。
# ---------------------------------------------------------------------------
def _tree_sha256(folder, exclude=()):
    """目录树整体 SHA-256（算法见上）。目录不存在/读不了返回空串。

    exclude：要从哈希里排除的相对路径（如 ("plugin.json",)）。plugin.json 里
    写自己的树哈希时必须排除自己，否则"哈希包含自己的哈希"，永远对不上。
    """
    folder = os.path.abspath(folder or "")
    if not os.path.isdir(folder):
        return ""
    skip = set(str(x).replace("\\", "/") for x in (exclude or ()))
    files = []
    for dirpath, dirnames, filenames in os.walk(folder):
        dirnames[:] = sorted(d for d in dirnames
                             if d != "__pycache__" and not d.startswith("."))
        for name in sorted(filenames):
            if name.startswith(".") or name.endswith((".pyc", ".pyo")):
                continue
            full = os.path.join(dirpath, name)
            if not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, folder).replace(os.sep, "/")
            if rel in skip:
                continue
            files.append((rel, full))
    files.sort(key=lambda item: item[0])
    digest = hashlib.sha256()
    for rel, full in files:
        file_hash = hashlib.sha256()
        try:
            with open(full, "rb") as f:
                for chunk in iter(lambda: f.read(1024 * 1024), b""):
                    file_hash.update(chunk)
        except OSError:
            continue
        digest.update(rel.encode("utf-8") + b"\x00" +
                      file_hash.hexdigest().encode("ascii") + b"\n")
    return digest.hexdigest()


def trusted_path():
    """内置插件的可信清单（树哈希）。"""
    return os.path.join(builtin_root(), "trusted.json")


def load_trusted():
    """读 plugins/trusted.json，返回 {id: {version, tree_sha256, ...}}。"""
    data = _read_json_file(trusted_path(), {})
    if not isinstance(data, dict):
        return {}
    out = {}
    for key, val in data.items():
        if isinstance(val, dict):
            out[str(key)] = val
    return out


def verify_installed(pid):
    """自检：把已安装插件的目录树哈希与 trusted.json 比对。

    返回 {id, expected, actual, match, version, source, message}；
    trusted.json 里没有该插件时 match=None（"无法校验"，不是失败）。
    """
    entry = entry_of(pid)
    if not entry:
        # 手动拷进目录、还没刷新到发现缓存里的插件，这里补一次全量发现
        entry = discover(refresh=True).get(str(pid or ""))
    if not entry:
        raise PluginError("插件不存在：%s" % pid)
    if entry.get("broken"):
        raise PluginError(entry.get("error") or "插件损坏")
    actual = _tree_sha256(entry["folder"])
    info = load_trusted().get(str(pid)) or {}
    expected = str(info.get("tree_sha256") or "").strip().lower()
    result = {
        "id": pid,
        "version": entry["manifest"]["version"],
        "expected": expected,
        "actual": actual,
        "source": "trusted.json",
        "match": None,
        "message": "",
    }
    if not expected:
        result["message"] = ("没有可信哈希记录，无法校验"
                             "（运行 build_tools/gen_plugin_trusted.py 生成）")
        return result
    result["match"] = (actual == expected)
    if result["match"]:
        result["message"] = "完整性校验通过"
    else:
        result["message"] = ("完整性校验失败：目录树哈希与 trusted.json 不一致，"
                             "插件文件可能被改动过")
    return result


# ---------------------------------------------------------------------------
# 插件市场（本地 catalog.json + 可选远程 registry）
# ---------------------------------------------------------------------------
_catalog_cache = {"at": 0.0, "items": None}
_CATALOG_TTL = 300.0


def local_catalog_path():
    return os.path.join(BASE_DIR, "plugins", "catalog.json")


def _normalise_catalog_item(raw):
    if not isinstance(raw, dict):
        return None
    pid = str(raw.get("id") or "").strip().lower()
    if not _ID_RE.match(pid):
        return None
    item = {
        "id": pid,
        "name": str(raw.get("name") or pid)[:60],
        "version": str(raw.get("version") or "1.0.0")[:24],
        "description": str(raw.get("description") or "")[:300],
        "author": str(raw.get("author") or "")[:40],
        "icon": str(raw.get("icon") or "🧩")[:8],
        "tags": [str(t)[:20] for t in (raw.get("tags") or [])][:8],
        "permissions": [str(p) for p in (raw.get("permissions") or [])
                        if str(p) in PERMISSIONS],
        "file": str(raw.get("file") or "")[:300],
        "url": str(raw.get("url") or "")[:300],
        "sha256": str(raw.get("sha256") or "").strip().lower()[:64],
        "size": int(raw.get("size") or 0),
        "homepage": str(raw.get("homepage") or "")[:200],
        "notes": str(raw.get("notes") or raw.get("changelog") or "")[:600],
    }
    if not item["file"] and not item["url"]:
        return None
    return item


def catalog(refresh=False):
    """插件市场列表：本地 catalog.json（+ 可选的远程 registry）。"""
    now = time.time()
    if not refresh and _catalog_cache["items"] is not None and \
            now - _catalog_cache["at"] < _CATALOG_TTL:
        items = _catalog_cache["items"]
    else:
        items = []
        raw = _read_json_file(local_catalog_path(), [])
        if isinstance(raw, dict):
            raw = raw.get("plugins") or []
        if isinstance(raw, list):
            for entry in raw:
                item = _normalise_catalog_item(entry)
                if item:
                    item["source"] = "local"
                    items.append(item)
        remote_url = ""
        try:
            cfg = dict(_host_call("get_config") or {})
            remote_url = str(cfg.get("plugin_registry_url") or "").strip()
        except Exception:
            remote_url = ""
        if remote_url:
            try:
                import urllib.request
                req = urllib.request.Request(remote_url)
                req.add_header("User-Agent", "ClassCaller-Registry/1")
                with urllib.request.urlopen(req, timeout=5) as resp:
                    data = json.loads(resp.read(1024 * 1024).decode("utf-8", "replace"))
                if isinstance(data, dict):
                    data = data.get("plugins") or []
                for entry in data if isinstance(data, list) else []:
                    item = _normalise_catalog_item(entry)
                    if not item or any(it["id"] == item["id"] for it in items):
                        continue
                    item["source"] = "remote"
                    items.append(item)
            except Exception:
                pass
        _catalog_cache.update(at=now, items=items)

    out = []
    for item in items:
        copy_item = dict(item)
        copy_item["installed"] = entry_of(item["id"]) is not None
        copy_item["enabled"] = is_enabled(item["id"]) if copy_item["installed"] else False
        copy_item["permissions_text"] = [PERMISSIONS.get(p, p)
                                         for p in item["permissions"]]
        out.append(copy_item)
    return out


def _catalog_item(pid):
    """市场里某个 id 的最新条目（本地优先，其次远程）。"""
    pid = str(pid or "").strip()
    for candidate in catalog():
        if candidate["id"] == pid:
            return candidate
    return None


def _fetch_catalog_package(item):
    """读取/下载市场条目对应的 zip 字节（本地 file 或远程 url）。"""
    if item.get("file"):
        path = item["file"]
        if not os.path.isabs(path):
            path = os.path.join(BASE_DIR, path)
        path = os.path.realpath(path)
        if not path.startswith(os.path.realpath(BASE_DIR) + os.sep):
            raise PluginError("市场条目的文件路径越界")
        if not os.path.isfile(path):
            raise PluginError("市场文件缺失：%s" % item["file"])
        with open(path, "rb") as f:
            return f.read()
    import urllib.request
    url = item.get("url") or ""
    if not re.match(r"^https?://", url, re.I):
        raise PluginError("市场条目地址不合法")
    req = urllib.request.Request(url)
    req.add_header("User-Agent", "ClassCaller-Registry/1")
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = resp.read(MAX_PACKAGE_BYTES + 1)
    if len(raw) > MAX_PACKAGE_BYTES:
        raise PluginError("插件包过大")
    return raw


def _check_catalog_sha256(raw, item):
    """比对 catalog.json 里记的 zip SHA-256；返回实际哈希。"""
    expected = str((item or {}).get("sha256") or "").strip().lower()
    actual = _sha256_bytes(raw)
    if expected and actual != expected:
        raise PluginError("校验失败：文件 SHA-256 与市场记录不一致"
                          "（期望 %s…，实际 %s…）" % (expected[:12], actual[:12]))
    return actual


def install_from_catalog(cid, overwrite=False):
    item = _catalog_item(cid)
    if item is None:
        raise PluginError("市场里没有这个插件：%s" % cid)
    raw = _fetch_catalog_package(item)
    _check_catalog_sha256(raw, item)
    return install_package(raw, overwrite=overwrite, source="market")


# ---------------------------------------------------------------------------
# 更新检查与升级
# ---------------------------------------------------------------------------
def check_updates():
    """检查已装插件有没有新版本（catalog.json + 远程 registry）。

    返回 [{id, name, current, latest, notes, size, source, builtin}]，没有更新返回 []。
    """
    found = discover()
    latest = {}
    for item in catalog():
        latest[item["id"]] = item
    out = []
    for pid, entry in found.items():
        if entry.get("broken"):
            continue
        item = latest.get(pid)
        if not item:
            continue
        current = entry["manifest"]["version"]
        if not _ver_gt(item["version"], current):
            continue
        out.append({
            "id": pid,
            "name": entry["manifest"]["name"],
            "current": current,
            "latest": item["version"],
            "notes": item.get("notes", ""),
            "size": int(item.get("size") or 0),
            "source": item.get("source", "local"),
            "builtin": bool(entry["manifest"]["builtin"]),
        })
    out.sort(key=lambda it: it["id"])
    return out


def _plugin_data_backup_root():
    return os.path.join(DATA_DIR, "plugin_backups")


def _backup_plugin_data(pid):
    """备份 data/plugin_data/<id>/（settings.json、store.json、日志）。

    返回备份目录；没东西可备份时返回 ""。升级只动插件目录，数据目录本来
    就不删；这里备份是为了"替换失败时连同数据一起还原"。
    """
    src = data_dir_for(pid)
    if not os.path.isdir(src):
        return ""
    stamp = time.strftime("%Y%m%d-%H%M%S")
    dest = os.path.join(_plugin_data_backup_root(), "%s-%s" % (pid, stamp))
    try:
        _ensure_dir(os.path.dirname(dest))
        shutil.copytree(src, dest)
        return dest
    except Exception:
        return ""


def _restore_plugin_data(pid, backup):
    if not backup or not os.path.isdir(backup):
        return False
    target = data_dir_for(pid)
    try:
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(backup, target)
        return True
    except Exception:
        return False


def _drop_plugin_data_backup(backup):
    """升级成功后删掉临时备份（失败回滚时才需要它）。"""
    if backup and os.path.isdir(backup):
        shutil.rmtree(backup, ignore_errors=True)


def update_plugin(pid):
    """把已装插件升级到市场里的最新版本，失败回滚到原目录。

    流程：定位/下载 zip → 校验 sha256 → 备份 data/plugin_data/<id> →
          原子替换插件目录（先解压到临时目录再 os.replace）→ 保留用户设置。
    注意：已经 import 进内存的代码无法热替换，升级后标 restart_required，
    由管理员点"立即重启程序"（POST /api/app/restart，app.py 里实现）。
    """
    pid = str(pid or "").strip()
    entry = entry_of(pid)
    if not entry:
        raise PluginError("插件不存在：%s" % pid)
    if entry.get("broken"):
        raise PluginError(entry.get("error") or "插件损坏，不能升级")
    current = entry["manifest"]["version"]
    item = _catalog_item(pid)
    if item is None:
        raise PluginError("市场里没有 %s 的更新信息" % pid)
    latest = item["version"]
    if not _ver_gt(latest, current):
        raise PluginError("已是最新版本（%s）" % current)

    raw = _fetch_catalog_package(item)
    _check_catalog_sha256(raw, item)
    tmp, manifest = _extract_package(raw)
    target = os.path.join(user_root(), pid)
    old_dir = ""
    data_backup = ""
    try:
        if manifest["id"] != pid:
            raise PluginError("更新包里的插件 id（%s）与要升级的 %s 不一致"
                              % (manifest["id"], pid))
        if manifest["type"] != "feature":
            raise PluginError("更新包不是功能插件（type=%s）" % manifest["type"])
        _check_package_sha256(raw, manifest, tmp)
        _check_requires(manifest)
        if not _ver_gt(manifest["version"], current):
            raise PluginError("更新包版本 %s 不高于当前版本 %s"
                              % (manifest["version"], current))

        previous = _runtimes.get(pid)
        prev_loaded = bool(previous is not None and previous.loaded)
        prev_enabled = (bool(previous.enabled) if previous is not None
                        else is_enabled(pid))

        # 1) 备份插件私有数据（settings.json 等）
        data_backup = _backup_plugin_data(pid)
        # 2) 原子替换目录：旧目录先挪开，临时目录再换上去；任一步失败都还原
        if os.path.isdir(target):
            old_dir = target + ".old-%d" % int(time.time())
            os.replace(target, old_dir)
        try:
            os.replace(tmp, target)
            tmp = ""
        except Exception as exc:
            if old_dir and os.path.isdir(old_dir):
                shutil.rmtree(target, ignore_errors=True)
                os.replace(old_dir, target)
                old_dir = ""
            raise PluginError("替换插件目录失败：%s" % exc)
    except Exception:
        # 回滚：插件目录 + 私有数据都恢复原状
        if tmp and os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)
        if old_dir and os.path.isdir(old_dir):
            if os.path.isdir(target):
                shutil.rmtree(target, ignore_errors=True)
            try:
                os.replace(old_dir, target)
            except Exception:
                pass
        _restore_plugin_data(pid, data_backup)
        discover(refresh=True)
        raise

    # 3) 成功：清掉旧目录与临时备份，数据目录不动（settings 天然保留）
    if old_dir and os.path.isdir(old_dir):
        shutil.rmtree(old_dir, ignore_errors=True)
    _drop_plugin_data_backup(data_backup)
    discover(refresh=True)
    _patch_state(pid, source="market",
                 installed_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                 installed_version=manifest["version"])

    result = {
        "id": pid,
        "name": manifest["name"],
        "version": manifest["version"],
        "previous": current,
        "replaced": True,
        "enabled": bool(prev_enabled),
        "needs_restart": False,
        "warning": "",
    }
    # 真热重载：升级包已落盘，直接换掉内存里的旧版本
    try:
        info = reload_plugin(pid, reason="升级到 v%s 后热重载" % manifest["version"])
        result["enabled"] = bool(info and info.get("enabled"))
    except Exception as exc:
        result["warning"] = "已升级到 v%s，但热重载失败：%s" % (
            manifest["version"], exc)
        result["needs_restart"] = True
        if prev_enabled:
            _patch_state(pid, enabled=False, last_error=str(exc)[:200])
    return result


# ---------------------------------------------------------------------------
# Flask 路由（管理页 + 管理接口 + 插件静态资源）
# ---------------------------------------------------------------------------
from flask import Blueprint, jsonify, redirect, render_template, request, send_file  # noqa: E402
from werkzeug.exceptions import MethodNotAllowed, NotFound  # noqa: E402

plugin_bp = Blueprint("plugsys", __name__)


def _admin_json():
    """管理接口用：返回 (user, error_response)。"""
    try:
        import login
        user = login.current_user()
    except Exception:
        user = None
    if not user:
        return None, (jsonify({"ok": False, "need_login": True,
                               "error": "请先登录"}), 401)
    if not user.get("is_admin"):
        return user, (jsonify({"ok": False, "error": "需要管理员权限"}), 403)
    return user, None


def _audit(user, action, detail, target=""):
    try:
        _host_call("audit", action, user_id=(user or {}).get("id", ""),
                   username=(user or {}).get("username", ""),
                   target=target, ip="", detail=detail)
    except Exception:
        pass


@plugin_bp.route("/plugins")
def page_plugins():
    """插件管理页（仅管理员）。"""
    try:
        import login
        user = login.current_user()
    except Exception:
        user = None
    if user is None:
        return redirect("/login?next=/plugins")
    if not user.get("is_admin"):
        return render_template("plugins_denied.html"), 403
    return render_template("plugins.html",
                           initial_plugins=list_plugins(),
                           app_version=app_version(),
                           api_version=API_VERSION)


@plugin_bp.route("/api/plugins/list")
def api_plugins_list():
    _user, err = _admin_json()
    if err:
        return err
    return jsonify({
        "ok": True,
        "api_version": API_VERSION,
        "app_version": app_version(),
        "plugins": list_plugins(),
        "permissions": PERMISSIONS,
        "hooks": HOOKS,
        "user_dir": _folder_label(user_root()),
        "builtin_dir": _folder_label(builtin_root()),
        "hot_reload": hot_reload_state(),
    })


@plugin_bp.route("/api/plugins/reload", methods=["POST"])
def api_plugins_reload():
    """管理员：运行中重载一个插件（真热重载，不用重启程序）。"""
    user, err = _admin_json()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    pid = str(data.get("id") or "").strip()
    if not pid:
        return jsonify({"ok": False, "error": "缺少插件 id"}), 400
    try:
        info = reload_plugin(pid, reason="管理员手动重载")
    except PluginError as exc:
        return jsonify({"ok": False, "error": str(exc),
                        "plugin": plugin_info(pid)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": "重载失败：%s" % exc,
                        "plugin": plugin_info(pid)}), 500
    _audit(user, "plugin_reload", "热重载 %s" % pid, pid)
    return jsonify({"ok": True, "plugin": info,
                    "message": "已重载 %s（不用重启程序）" % pid})


@plugin_bp.route("/api/plugins/hot-reload", methods=["GET", "POST"])
def api_plugins_hot_reload():
    """管理员：查看/开关"文件变化自动热重载"。"""
    user, err = _admin_json()
    if err:
        return err
    if request.method == "GET":
        return jsonify({"ok": True, "hot_reload": hot_reload_state()})
    data = request.get_json(silent=True) or {}
    state = set_hot_reload(bool(data.get("enabled")))
    _audit(user, "plugin_hot_reload",
           "自动热重载：%s" % ("开" if state["enabled"] else "关"), "plugins")
    return jsonify({"ok": True, "hot_reload": state})


@plugin_bp.route("/api/plugins/nav")
def api_plugins_nav():
    """任何登录用户：自己该看到的插件按钮。"""
    try:
        import login
        user = login.current_user()
    except Exception:
        user = None
    is_admin = bool(user and user.get("is_admin"))
    return jsonify({"ok": True, "is_admin": is_admin,
                    "items": nav_items(is_admin) if user else []})


@plugin_bp.route("/api/plugins/widgets")
def api_plugins_widgets():
    try:
        import login
        user = login.current_user()
    except Exception:
        user = None
    if not user:
        return jsonify({"ok": False, "need_login": True, "error": "请先登录"}), 401
    page = str(request.args.get("page") or "index")[:40]
    return jsonify({"ok": True,
                    "items": widget_items(page, bool(user.get("is_admin")))})


@plugin_bp.route("/api/plugins/toggle", methods=["POST"])
def api_plugins_toggle():
    user, err = _admin_json()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    pid = str(data.get("id") or "").strip()
    want = bool(data.get("enabled"))
    try:
        result = set_enabled(pid, want)
    except PluginError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": "操作失败：%s" % exc}), 500
    _audit(user, "plugin_enable" if want else "plugin_disable",
           "%s %s" % ("启用" if want else "禁用", pid), pid)
    return jsonify({"ok": True, "result": result, "plugin": plugin_info(pid)})


@plugin_bp.route("/api/plugins/settings", methods=["GET", "POST"])
def api_plugins_settings():
    user, err = _admin_json()
    if err:
        return err
    if request.method == "GET":
        pid = str(request.args.get("id") or "").strip()
        manifest = get_manifest(pid)
        if not manifest:
            return jsonify({"ok": False, "error": "插件不存在：%s" % pid}), 404
        return jsonify({"ok": True, "id": pid, "schema": manifest["settings"],
                        "values": read_settings(pid)})

    data = request.get_json(silent=True) or {}
    pid = str(data.get("id") or "").strip()
    values = data.get("values")
    if not isinstance(values, dict):
        return jsonify({"ok": False, "error": "values 必须是对象"}), 400
    try:
        saved = write_settings(pid, values)
    except PluginError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    rt = _runtimes.get(pid)
    if rt is not None:
        rt.log("设置已保存：%s" % ", ".join(sorted(values.keys()))[:200])
    _audit(user, "plugin_settings", "修改插件设置：%s" % ", ".join(sorted(values.keys())), pid)
    return jsonify({"ok": True, "values": saved})


@plugin_bp.route("/api/plugins/import", methods=["POST"])
def api_plugins_import():
    """导入插件包（管理员）。multipart: file + overwrite=1。"""
    user, err = _admin_json()
    if err:
        return err
    f = request.files.get("file")
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "没有收到文件"}), 400
    overwrite = str(request.form.get("overwrite") or "").lower() in ("1", "true", "yes")
    try:
        result = install_package(f.read(), overwrite=overwrite, source="upload")
    except PluginError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": "导入失败：%s" % exc}), 500
    _audit(user, "plugin_import", "导入插件 %s v%s%s"
           % (result["id"], result["version"], "（覆盖）" if result["replaced"] else ""),
           result["id"])
    return jsonify({"ok": True, "result": result, "plugin": plugin_info(result["id"])})


@plugin_bp.route("/api/plugins/uninstall", methods=["POST"])
def api_plugins_uninstall():
    user, err = _admin_json()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    pid = str(data.get("id") or "").strip()
    purge = bool(data.get("purge_data"))
    try:
        uninstall(pid, purge_data=purge)
    except PluginError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    _audit(user, "plugin_uninstall",
           "卸载插件 %s%s" % (pid, "（含数据）" if purge else ""), pid)
    return jsonify({"ok": True, "id": pid})


@plugin_bp.route("/api/plugins/updates")
def api_plugins_updates():
    """检查更新（管理员）：已装插件 vs catalog.json / 远程 registry。"""
    _user, err = _admin_json()
    if err:
        return err
    items = check_updates()
    cfg = dict(_host_call("get_config") or {})
    return jsonify({"ok": True, "count": len(items), "items": items,
                    "registry_url": str(cfg.get("plugin_registry_url") or "")})


@plugin_bp.route("/api/plugins/update/<pid>", methods=["POST"])
def api_plugins_update(pid):
    """升级单个插件到市场最新版（管理员）。失败回滚并返回中文原因。"""
    user, err = _admin_json()
    if err:
        return err
    try:
        result = update_plugin(pid)
    except PluginError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": "升级失败：%s" % exc}), 500
    _audit(user, "plugin_update",
           "升级插件 %s %s→%s" % (result["id"], result.get("previous", ""),
                                  result["version"]), result["id"])
    return jsonify({"ok": True, "result": result,
                    "plugin": plugin_info(result["id"])})


@plugin_bp.route("/api/plugins/integrity")
def api_plugins_integrity():
    """完整性自检（管理员）：目录树哈希 vs plugins/trusted.json。"""
    _user, err = _admin_json()
    if err:
        return err
    pid = str(request.args.get("id") or "").strip()
    if not pid:
        return jsonify({"ok": False, "error": "缺少 id 参数"}), 400
    try:
        result = verify_installed(pid)
    except PluginError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 404
    payload = {"ok": True}
    payload.update(result)
    return jsonify(payload)


@plugin_bp.route("/api/plugins/logs")
def api_plugins_logs():
    _user, err = _admin_json()
    if err:
        return err
    pid = str(request.args.get("id") or "").strip()
    if not entry_of(pid):
        return jsonify({"ok": False, "error": "插件不存在：%s" % pid}), 404
    try:
        limit = int(request.args.get("limit") or 200)
    except Exception:
        limit = 200
    rt = _runtimes.get(pid)
    return jsonify({"ok": True, "id": pid,
                    "text": read_log(pid, max(1, min(2000, limit))),
                    "memory": rt.tail(200) if rt else []})


@plugin_bp.route("/api/plugins/logs/clear", methods=["POST"])
def api_plugins_logs_clear():
    _user, err = _admin_json()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    pid = str(data.get("id") or "").strip()
    clear_log(pid)
    return jsonify({"ok": True, "id": pid})


@plugin_bp.route("/api/plugins/catalog")
def api_plugins_catalog():
    _user, err = _admin_json()
    if err:
        return err
    refresh = str(request.args.get("refresh") or "") in ("1", "true", "yes")
    items = catalog(refresh=refresh)
    return jsonify({"ok": True, "items": items,
                    "registry_url": str((_host_call("get_config") or {})
                                        .get("plugin_registry_url") or "")})


@plugin_bp.route("/api/plugins/install", methods=["POST"])
def api_plugins_install():
    """从市场安装（管理员）。"""
    user, err = _admin_json()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    pid = str(data.get("id") or "").strip()
    overwrite = bool(data.get("overwrite"))
    try:
        result = install_from_catalog(pid, overwrite=overwrite)
    except PluginError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": "安装失败：%s" % exc}), 500
    _audit(user, "plugin_install_market",
           "从市场安装 %s v%s" % (result["id"], result["version"]), result["id"])
    return jsonify({"ok": True, "result": result, "plugin": plugin_info(result["id"])})


@plugin_bp.route("/api/plugins/registry", methods=["GET", "POST"])
def api_plugins_registry():
    """插件市场远程注册表地址（管理员）。

    为空时只用随程序发布的 `2.0.0/plugins/catalog.json`；填了 http(s) 地址会额外拉取，
    与本地条目合并（同 id 以本地为准）。注册表属于出站请求，只在管理员显式操作时发生。
    """
    user, err = _admin_json()
    if err:
        return err
    cfg = dict(_host_call("get_config") or {})
    if request.method == "GET":
        return jsonify({"ok": True, "url": str(cfg.get("plugin_registry_url") or "")})
    data = request.get_json(silent=True) or {}
    url = str(data.get("url") or "").strip()
    if url and not re.match(r"^https?://", url, re.I):
        return jsonify({"ok": False,
                        "error": "注册表地址必须以 http:// 或 https:// 开头"}), 400
    if len(url) > 300:
        return jsonify({"ok": False, "error": "地址太长（最多 300 字符）"}), 400
    cfg["plugin_registry_url"] = url
    _host_call("save_config", cfg)
    _catalog_cache.update(at=0.0, items=None)
    _audit(user, "plugin_registry",
           "设置插件市场注册表：%s" % (url or "(清空)"), "registry")
    return jsonify({"ok": True, "url": url, "items": catalog(refresh=True)})


#: `/x/<pid>/_assets/` 只发真正的静态资源，不能把 main.py / 配置 / 日志当附件读走。
ASSET_EXT_ALLOWED = {
    ".css", ".js", ".mjs", ".map", ".png", ".jpg", ".jpeg", ".gif", ".svg",
    ".webp", ".ico", ".bmp", ".woff", ".woff2", ".ttf", ".otf", ".eot",
    ".mp3", ".wav", ".ogg", ".mp4", ".webm",
}


@plugin_bp.route("/x/<pid>/_assets/<path:rel>")
def api_plugin_asset(pid, rel):
    """插件自带的静态资源（css/js/图片/字体/音视频）。"""
    entry = entry_of(pid)
    if not entry or entry.get("broken"):
        return ("", 404)
    ext = os.path.splitext(str(rel or ""))[1].lower()
    if ext not in ASSET_EXT_ALLOWED:
        return ("", 404)
    path = _safe_join(entry["folder"], rel)
    if not path or not os.path.isfile(path):
        return ("", 404)
    return send_file(path, conditional=True)


# ---------------------------------------------------------------------------
# 启动 / 关闭
# ---------------------------------------------------------------------------
def _load_order(found):
    """拓扑序：被依赖的插件排在前面（环已经由依赖报告拦下，这里只防死循环）。"""
    order = []
    seen = set()

    def visit(pid):
        if pid in seen:
            return
        seen.add(pid)
        entry = found.get(pid) or {}
        if entry.get("broken"):
            return
        for text in (entry.get("manifest") or {}).get("requires", {}).get("plugins") or []:
            dep, _spec = _split_requirement(text)
            if dep and dep in found:
                visit(dep)
        order.append(pid)

    for pid in found:
        visit(pid)
    return order


def bootstrap(flask_app, load_enabled=True):
    """在 app.py 里调用一次：接管钩子、导入全部插件、按状态决定启用哪些。

    为什么连"禁用"的插件也要 import：Flask 3 处理过第一个请求后就不允许再
    注册路由，而插件页面/接口都是启动时一次性挂上去的。所以策略是
    **启动时全量加载、启用状态只做运行时开关**：
      * 禁用：钩子不调用、卡片/按钮不显示、定时任务不跑、/x/<id>/ 返回 404；
      * 启用/禁用随时切换，不用重启；
      * 卸载才能真正让代码消失（卸载后路由变 404，重启后彻底移除）。

    依赖不满足的插件**不 import**（register 里可能直接调用依赖插件），
    加载顺序按拓扑序，保证被依赖的先 register。
    """
    global _app
    _app = flask_app
    try:
        flask_app.before_request(plugin_gate)
    except Exception:
        pass
    try:
        flask_app.after_request(apply_to_response)
    except Exception:
        pass
    # 热重载：宿主只保留 /x/<pid>/... 两条兜底路由，插件蓝图挂虚拟路由表
    _install_plugin_dispatch(flask_app)
    found = discover(refresh=True)
    loaded = 0
    blocked = 0
    if load_enabled:
        for pid in _load_order(found):
            entry = found.get(pid) or {}
            if entry.get("broken"):
                continue
            dep_issues = list(entry.get("dep_issues") or [])
            if dep_issues:
                blocked += 1
                print("[插件] %s 依赖未满足，暂不加载：%s"
                      % (pid, "；".join(dep_issues)))
                continue
            try:
                load(pid)
                loaded += 1
            except Exception as exc:
                print("[插件] %s 加载失败：%s" % (pid, exc))
                if is_enabled(pid):
                    _patch_state(pid, enabled=False,
                                 last_error=str(exc)[:200])
    try:
        dispatch("app.ready", {"app": flask_app, "version": app_version()})
    except Exception:
        pass
    # 自动热重载监听（可被配置 plugin_hot_reload=false 关掉；手动重载始终可用）
    try:
        start_watcher()
    except Exception as exc:
        print("[插件] 启动热重载监听失败：%s" % exc)
    result = status()
    result["imported"] = loaded
    result["blocked"] = blocked
    result["hot_reload"] = hot_reload_state()
    return result


def shutdown():
    """退出前：通知插件 + 停掉定时/热重载线程。"""
    try:
        dispatch("shutdown", {})
    except Exception:
        pass
    try:
        stop_watcher()
    except Exception:
        pass
    stop_scheduler()


def status():
    entries = discover()
    return {
        "api": API_VERSION,
        "total": len(entries),
        "enabled": len([pid for pid in entries if is_enabled(pid)]),
        "loaded": len([rt for rt in _runtimes.values() if rt.loaded]),
        "broken": len([e for e in entries.values() if e.get("broken")]),
        "blocked": len([e for e in entries.values()
                        if e.get("dep_issues") and not e.get("broken")]),
        "restart_required": len([pid for pid in entries
                                 if restart_info(pid)[0]]),
        "app_version": app_version(),
        "hot_reload": hot_reload_state(),
    }
