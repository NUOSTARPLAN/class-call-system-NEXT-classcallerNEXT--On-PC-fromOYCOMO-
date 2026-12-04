# 插件 API 参考（PLUGIN-API）

面向**写插件的人**。所有内容都来自 `2.0.0/plugin_system.py` 的实现（`API_VERSION = 1`），
字段名、方法名、返回值、权限名都可以在源码里搜到。

- 只想装插件/管插件 → 看 [`PLUGINS.md`](PLUGINS.md)。
- 插件格式与安全边界的概览 → 看 [`2.0.0/plugins/README.md`](2.0.0/plugins/README.md)。
- 完整范例：`2.0.0/plugins/random-picker/`（页面 + 卡片 + 私有存储 + 静态资源）、
  `2.0.0/plugins/call-stats/`（钩子 + 服务端渲染卡片 + CSV 导出）。

---

## 1. 快速开始

### 1.1 最小的三个文件

```
data/plugins/hello/
├─ plugin.json
├─ main.py
└─ templates/
   └─ page.html
```

`plugin.json`：

```json
{
  "id": "hello",
  "name": "打招呼",
  "version": "1.0.0",
  "type": "feature",
  "api": 1,
  "entry": "main.py",
  "author": "你",
  "license": "GPL-3.0-or-later",
  "description": "最小示例：一个按钮 + 一个页面",
  "icon": "👋",
  "permissions": ["ui:inject"],
  "access": "user",
  "default_enabled": true
}
```

`main.py`：

```python
from flask import Blueprint

def register(ctx):
    bp = Blueprint("hello_bp", __name__)

    @bp.route("/")
    def index():
        return ctx.render("page.html", note=ctx.setting("note", "你好"))

    ctx.nav("打招呼", "/x/hello/", icon="👋")
    ctx.blueprint(bp)
    ctx.log("hello 已加载")
```

`templates/page.html`：

```html
<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><title>{{ plugin.name }}</title></head>
<body>
  <h1>{{ plugin.icon }} {{ plugin.name }}</h1>
  <p>插件 id：{{ id }}；设置：{{ note }}</p>
  <p><a href="/">← 返回主页</a></p>
</body>
</html>
```

### 1.2 装到哪

| 位置 | 用途 | 优先级 |
|---|---|---|
| `data/plugins/<id>/` | 自己开发/安装的插件（OTA 不会覆盖） | 高（同名时用它） |
| `2.0.0/plugins/<id>/` | 随程序发布的内置插件 | 低 |

开发时直接把目录放进 `data/plugins/<id>/` 最省事。

### 1.3 加载与调试

1. **放进去之后要重启软件**。插件发现结果缓存在内存里，管理页的「🔄 刷新」只重读
   `data/plugins_state.json` 和清单缓存，**不会重新扫描目录**；只有 `导入 zip` 和
   `重启` 会刷新发现结果。
2. 打开 主页 →「🧩 插件」，找到自己的插件：
   - 清单不合格 → 卡片显示「清单有问题：<错误原文>」，开关是灰的；
   - 加载失败 → 卡片显示「最近错误：…」，`ℹ 详情` 里也有。
3. 日志三处：
   - `📄 日志` 弹窗（读 `data/plugin_data/<id>/plugin.log`，可清空）；
   - `data/plugin_data/<id>/plugin.log`（磁盘文件，超过 256 KB 只保留最后 200 行）；
   - 内存里最近 400 行（`ctx.log` 的即时记录）。
   `warn` / `error` 级别还会 `print` 到启动窗口的控制台。
4. **改了 `main.py` 必须重启软件**（Python 代码已经 import 进内存，替换文件不会热更新）；
   改 `templates/`、`static/` 刷新浏览器即可（样式/脚本可能要强刷）。
5. 想跑自动化测试：见第 9 节。

---

## 2. plugin.json 全字段

只有 `id`（或目录名）是真正必须的；其余都有缺省值。类型为 `feature` 时 `entry` 指向的
`.py` 必须存在。

| 字段 | 类型 | 缺省 | 校验规则 | 示例 |
|---|---|---|---|---|
| `id` | str | 目录名 | 与目录名一致；`^[a-z0-9][a-z0-9_-]{0,31}$`（小写/数字/`-`/`_`，2–32 位，字母或数字开头） | `"random-picker"` |
| `name` | str | `id` | 截断到 60 字 | `"随机点名"` |
| `version` | str | `"1.0.0"` | 截断到 24 字；须匹配 `^\d+(\.\d+){0,3}([+-][0-9A-Za-z.-]+)?$` | `"1.0.0"` |
| `type` | str | 有 `theme.css`/`css` 则 `theme`，否则 `feature` | 只能是 `feature` / `theme` | `"feature"` |
| `api` | int | `1` | ≥1 且 ≤ `API_VERSION`（当前 1），否则拒装 | `1` |
| `entry` | str | `"main.py"` | 只能是不含 `/`、`\` 的单个 `.py`，且文件必须存在 | `"main.py"` |
| `author` | str | `""` | 截断到 40 字 | `"DeepSeek"` |
| `license` | str | `""` | 截断到 40 字 | `"GPL-3.0-or-later"` |
| `homepage` | str | `""` | 截断到 200 字 | `"https://example.com"` |
| `description` | str | `""` | 截断到 300 字 | `"从名单里随机抽人"` |
| `icon` | str | `"🧩"` | 截断到 64 字；emoji 或 `static/` 里的图片名 | `"🎲"` |
| `permissions` | list[str] | `[]` | 每项必须是已知权限名（10 个），否则报错；重复自动去重 | `["roster:read","ui:inject"]` |
| `hooks` | list[str] | `[]` | 每项必须是已知事件名（7 个），否则报错；仅声明，真正挂钩子要 `ctx.hook()` | `["call.after"]` |
| `settings` | list[obj] | `[]` | 必须是数组，每项是一个设置 schema（见第 5 节） | 见第 5 节 |
| `nav` | obj | 不写 | 必须对象；字段见下。**只用于管理页展示** | 见下 |
| `priority` | int | `100` | 必须是数字；自动夹到 0–1000。钩子顺序，小的先跑 | `100` |
| `access` | str | `"user"` | 只能是 `user` / `admin` | `"user"` |
| `default_enabled` | bool | `false` | — | `true` |
| `requires` | obj | `{}` | `app` 是版本约束（不满足→发现阶段即判损坏）；`plugins` 是数组，只在安装时检查 | `{"app": ">=2.0.20"}` |

`nav` 子字段：

| 子字段 | 类型 | 缺省 | 规则 |
|---|---|---|---|
| `label` | str | `name` | 截断到 20 字 |
| `url` | str | `/x/<id>/` | 必须以 `/` 开头且不能以 `//` 开头 |
| `icon` | str | `"🧩"` | 截断到 8 字 |
| `order` | int | `100` | 小的在前 |
| `admin_only` | bool | `false` | 只给管理员看 |
| `target` | str | `""` | 只有 `"_blank"` 有意义 |

版本约束（`requires.app` 与 `requires.plugins` 里每项后面的部分）支持：

```
">=2.0.20"       "2.0.29"（等于 >=2.0.29）      "!=2.0.1,>=2.0.5"
">"  ">="  "<"  "<="  "=="  "!="        # 逗号分隔多条，全部满足才算通过
```

`requires.plugins` 每项写成 `"<依赖 id> <版本约束>"`，例如 `["call-stats >=1.0.0"]`。

**注意**：`nav` 和 `hooks` 写在清单里只是"声明"，方便用户审查；顶栏按钮必须自己调
`ctx.nav()`，钩子必须自己调 `ctx.hook()`，否则不会生效。

---

## 3. `ctx` API 参考

`register(ctx)` 收到的 `ctx` 是 `plugin_system.PluginAPI` 实例。下表的"权限"列表示调用时
会检查 `plugin.json` 的 `permissions`，没声明就抛 `PluginPermissionError`。

### 3.1 基础信息

| 成员 | 类型/签名 | 说明 |
|---|---|---|
| `ctx.id` | `str` | 插件 id |
| `ctx.name` | `str` | 清单里的 `name` |
| `ctx.version` | `str` | 清单里的 `version` |
| `ctx.manifest` | `dict` | 规范化后的清单（含 `id/name/version/type/api/entry/...`，以及内部的 `folder`、`builtin`） |
| `ctx.folder` | `str` | 插件目录的绝对路径（读自带资源时用） |
| `ctx.data_dir` | `str` | 私有数据目录 `data/plugin_data/<id>/`（访问时自动创建） |
| `ctx.permissions` | `list[str]` | 已声明的权限名 |
| `ctx.has(perm)` | `-> bool` | 是否声明了某个权限 |

```python
if ctx.has("tts:speak"):
    ctx.say("准备好了")
```

### 3.2 日志

| 方法 | 说明 |
|---|---|
| `ctx.log(message, level="info")` | 写一行日志；`level` 任意字符串（写入时转大写）。`warn`/`error` 会同时 print 到控制台 |
| `ctx.debug(message)` | `level="debug"` |
| `ctx.warn(message)` | `level="warn"` |
| `ctx.error(message)` | `level="error"` |

单条消息最多 1000 字。日志同时进内存（最近 400 行）和 `data/plugin_data/<id>/plugin.log`。

```python
ctx.log("抽到了 %s" % number)
ctx.warn("名单为空，跳过本次抽选")
```

### 3.3 设置与私有存储

| 成员 | 签名 | 返回 | 说明 |
|---|---|---|---|
| `ctx.settings` | 属性 | `dict` | 全部设置值（清单默认值 + 磁盘值；坏值退回默认） |
| `ctx.setting(key, default=None)` | | 任意 | 取单个设置值 |
| `ctx.save_settings(values, merge=True)` | | `dict` | 校验并保存；`merge=True` 时与原值合并，`False` 时先重置为默认值再覆盖。任一字段不合格抛 `PluginError`（消息含字段 label）。未知键被忽略 |
| `ctx.store.get(key, default=None)` | | 任意 | 读私有存储 |
| `ctx.store.set(key, value)` | | `value` | 写一个键 |
| `ctx.store.update(values)` | | `dict` | 批量写入，返回全量 |
| `ctx.store.delete(key)` | | `None` | 删一个键 |
| `ctx.store.all()` | | `dict` | 全量 |

- 设置存在 `data/plugin_data/<id>/settings.json`，**保存**（和管理页编辑）要求键必须先在清单
  `settings` 里声明过；**读**没声明的键不报错，直接返回你传给 `ctx.setting()` 的默认值。
- 私有存储存在 `data/plugin_data/<id>/store.json`，**任意 JSON 可序列化的值**都行，
  不需要声明、不需要权限，适合放"抽过谁 / 累计计数 / 上次运行时间"。
- 两个文件都是原子写（先写 `.tmp` 再 `os.replace`）。

```python
limit = ctx.setting("top_n", 8)
ctx.save_settings({"top_n": 10})
state = ctx.store.get("state", {})
ctx.store.set("state", {"round": 2})
```

### 3.4 界面扩展

| 方法 | 权限 | 返回 | 说明 |
|---|---|---|---|
| `ctx.nav(label, url=None, icon="🧩", order=100, admin_only=False, target="")` | `ui:inject` | `dict` | 顶栏加一个按钮。`url` 缺省 `/x/<id>/`，必须是站内绝对路径（否则 `PluginError`） |
| `ctx.widget(html=None, template=None, title="", order=100, page="index", admin_only=False, when=None, **extra)` | `ui:inject` | `dict` | 加一张卡片。`html` 与 `template` 二选一（都没有则 `PluginError`）。`when` 是无参回调，返回假值时这张卡片不显示（见 6.2）。`**extra` 作为模板变量传给 `template` |
| `ctx.style(rel)` | `ui:inject` | `str` | 把插件里的 CSS 挂到所有页面，返回 URL；重复调用自动去重 |
| `ctx.script(rel)` | `ui:inject` | `str` | 同上，挂 JS |
| `ctx.asset(rel)` | 无 | `str` | 只算 URL（`/x/<id>/_assets/...`），不注入。文件不存在抛 `PluginError` |
| `ctx.render(template_name, **context)` | 无 | `str` | 用插件自己的 `templates/` 渲染，返回 HTML 字符串 |

`ctx.asset()` / `ctx.style()` / `ctx.script()` 的路径**相对于插件根目录**，找不到时会自动
再试 `static/<rel>`，所以 `"picker.css"` 和 `"static/picker.css"` 都行。

```python
ctx.nav("随机点名", "/x/random-picker/", icon="🎲", order=10)
ctx.widget(template="widget.html", title="随机点名", order=20)
ctx.style("picker.css")      # → /x/random-picker/_assets/static/picker.css
ctx.script("picker.js")
```

- 卡片按 `order` 升序排列（同 order 按插件 id）。
- `page` 缺省 `"index"`（主页）。**当前前端只拉 `page=index`**；想在别的页面放卡片，需要那个
  页面自己去请求 `/api/plugins/widgets?page=<名字>`。
- 卡片模板渲染失败不会影响页面：卡片位置显示"插件 <id> 的卡片渲染失败：…"，并计一次错误。

### 3.5 路由

| 方法 | 签名 | 说明 |
|---|---|---|
| `ctx.blueprint(bp, url_prefix=None)` | `-> bp` | 注册一个 Flask 蓝图，默认挂在 `/x/<id>` 下。`url_prefix` 必须以 `/x/<id>` 开头，否则 `PluginError`；蓝图名已存在也抛错 |
| `ctx.route(rule, methods=("GET",), endpoint=None)` | 装饰器 | 语法糖：一条路由自动建蓝图并挂在 `/x/<id>` 下 |

```python
from flask import Blueprint, jsonify

def register(ctx):
    bp = Blueprint("ccp_demo", __name__)

    @bp.route("/")
    def page():
        return ctx.render("page.html")

    @bp.route("/data")
    def data_api():
        return jsonify({"ok": True, "count": ctx.roster.count()})

    @bp.route("/reset", methods=["POST"])
    def reset_api():
        ctx.store.set("state", {})
        return jsonify({"ok": True})

    ctx.blueprint(bp)
```

等价的 `ctx.route` 写法（更省事，适合接口很少的插件）：

```python
def register(ctx):
    @ctx.route("/picked", methods=["GET", "POST"])
    def picked():
        return jsonify({"ok": True})
```

要点：

- 插件路由必须在 `/x/<id>/...` 下；`/api/` 等主程序路径不让占。
- `ctx.route` 每次调用新建一个蓝图，蓝图名由 `rule` 推导，所以**同一条 rule 不要写两次**
  （要多种方法就写 `methods=["GET","POST"]`）。
- 蓝图名在整个 Flask app 里必须唯一；撞名会得到"蓝图 'x' 已注册过；改代码后请重启软件"。
- `/x/<id>/...` 统一过一道门禁（`plugin_gate()`）：插件不存在/清单损坏 → 404；插件被禁用 → 404
  （JSON：`{"ok": false, "error": "插件已禁用：<id>"}`）；清单一 `"access": "admin"` 时
  非管理员 → 403（JSON：`{"ok": false, "error": "需要管理员权限"}`），未登录 → 401。
  另外主程序还有一层全站登录闸门（先于插件门禁），所以浏览器里未登录访问 `/x/...` 会先被
  跳到 `/login?next=/x/...`。

### 3.6 事件与定时

| 方法 | 签名 | 说明 |
|---|---|---|
| `ctx.hook(event, fn)` | `-> fn` | 注册事件钩子；`event` 必须是 7 个已知事件之一，否则 `PluginError` |
| `ctx.on(event)` | 装饰器 | `@ctx.on("call.after")` 写法 |
| `ctx.every(seconds, fn, name="")` | `-> fn` | 每 `seconds` 秒跑一次（最小 1 秒），在后台线程里跑 |

```python
def on_call(record):
    ctx.log("叫号：%s %s" % (record.get("number"), record.get("name")))

ctx.hook("call.after", on_call)

@ctx.on("roster.changed")
def on_roster(payload):
    ctx.log("名单变成 %s 人" % payload.get("count"))

ctx.every(300, lambda: ctx.log("心跳"), name="heartbeat")
```

定时任务的注意事项：

- 跑在定时线程里，**没有 Flask 请求上下文**：不要在里面用 `ctx.current_user()`、`ctx.nonce()`、
  `flask.request` 之类依赖请求的东西（`current_user()` 会返回 `None`）。
- 抛异常会记一次错误并累加"连续错误"计数；连续 20 次出错插件会被自动禁用。
- 插件被禁用后定时任务不再执行（线程本身还在）。

### 3.7 宿主能力

**程序设置**

| 成员 | 权限 | 返回 | 说明 |
|---|---|---|---|
| `ctx.config` | `config:read` | `dict` | 主程序设置的副本（`data/config.json` 内容，如 `theme`、`volume`、`call_min_interval`…） |
| `ctx.update_config(patch)` | `config:write` | `dict` | 把 `patch` 合并进设置并保存，返回合并后的完整设置 |

`update_config()` **不会**触发 `config.changed` 钩子（那个钩子只在主程序自己的设置接口里派发）。

**名单**

| 成员 | 权限 | 返回 | 说明 |
|---|---|---|---|
| `ctx.roster.all()` | `roster:read` | `list[dict]` | `[{"number": "0701", "name": "张三"}, ...]` |
| `ctx.roster.count()` | `roster:read` | `int` | 人数（内部就是 `len(all())`） |
| `ctx.roster.add(number, name)` | `roster:write` | `list[dict]` | 同学号覆盖姓名，否则追加；返回新名单 |
| `ctx.roster.remove(number)` | `roster:write` | `list[dict]` | 按学号删除；返回新名单 |

`add`/`remove` 都是"读全量 → 改 → 整份写回"，并且会写磁盘（`data/roster.json`）。

**叫号记录**

| 成员 | 权限 | 返回 | 说明 |
|---|---|---|---|
| `ctx.calls.recent(limit=20)` | `calls:read` | `list[dict]` | 最近 `limit` 条，**最新在前** |
| `ctx.calls.all()` | `calls:read` | `list[dict]` | 全部记录（时间正序，最多 500 条——主程序的上限） |
| `ctx.calls.today()` | `calls:read` | `list[dict]` | `time` 以今天日期开头的记录 |
| `ctx.calls.stats()` | `calls:read` | `dict` | `{"total", "today", "students", "top": [{"number","name","count"}]}`，`top` 最多 10 项 |

记录结构（`call.after` 的 payload 也是这个）：

```python
{
  "time": "2026-11-28 09:12:33",   # 本地时间字符串
  "number": "0701",
  "name": "张三",
  "note": "请上来讲第二题",         # 备注，可能为空串
  "teacher": "李老师",
  "teacher_id": "<账号 id>",
  "phrase": "请 0701 张三 同学回答",  # 实际播报的整句
  "num_hl": [2, 6],                 # 学号在 phrase 里的起止下标（可能为 null）
  "teacher_hl": [7, 10],            # 老师名在 phrase 里的起止下标（可能为 null）
  "call_count": 37,                 # 累计第几次叫号
}
```

文本消息（`message.after`）的结构是：

```python
{
  "time": "...", "kind": "message", "number": "消息", "name": "",
  "note": "", "teacher": "...", "teacher_id": "...",
  "phrase": "消息原文", "call_count": None,
}
```

> 注意：`calls.all()` 把"文本消息"也算在记录里（`kind == "message"`，`number` 是 `"消息"`）。
> 统计人数时请自己按 `kind` 过滤（`call-stats` 插件就是这么做的）。

**本机能力**

| 方法 | 权限 | 返回 | 说明 |
|---|---|---|---|
| `ctx.say(text)` | `tts:speak` | `bool` | 用叫号同一个 TTS 引擎读一句（最多 500 字）；空串返回 `False` |
| `ctx.notify(title, message="", level="info")` | `notify` | `True` | 桌面通知气泡；没有桌面组件时只打印到控制台 |

**网络**

| 方法 | 权限 | 返回 | 说明 |
|---|---|---|---|
| `ctx.http_get_json(url, timeout=5, headers=None)` | `net` | 解析后的 JSON | 只允许 `http/https`；响应上限 2 MB；`timeout` 夹到 1–30 秒 |
| `ctx.http_post_json(url, payload, timeout=5, headers=None)` | `net` | JSON 或 `{"raw": "..."}` | 发 `application/json`；读 256 KB；响应不是 JSON 时返回 `{"raw": 前 2000 字}` |

```python
data = ctx.http_get_json("https://example.com/api/roster", timeout=8)
ctx.http_post_json("https://example.com/hook", {"text": "今天叫了 30 次"})
```

**当前用户 / 杂项**

| 方法 | 返回 | 说明 |
|---|---|---|
| `ctx.current_user()` | `dict` 或 `None` | 当前登录用户（`id/username/role/status/is_admin/display_name/...`）；无请求上下文时 `None` |
| `ctx.nonce()` | `str` | 当前请求的 CSP nonce（模板里也用 `{{ csp_nonce }}`） |
| `ctx.audit(action, detail="")` | `None` | 写一条审计，动作名会被加上 `plugin_` 前缀，`target` 是插件 id |
| `ctx.now()` | `datetime.datetime` | 本机当前时间 |
| `ctx.today()` | `datetime.date` | 本机今天 |

```python
user = ctx.current_user() or {}
ctx.audit("export", "导出 %d 条记录" % len(rows))
ctx.log("现在 %s" % ctx.now().strftime("%H:%M:%S"))
```

---

## 4. 事件（HOOKS）

### 4.1 全部 7 个事件

| 事件 | 什么时候触发 | payload | 返回值语义 |
|---|---|---|---|
| `app.ready` | 程序启动、`bootstrap()` 加载完所有已启用插件之后 | `{"app": <Flask app>, "version": "<程序版本>"}` | 无 |
| `call.before` | `/api/call` 校验通过、**播报之前**（每次叫号） | `{"number", "name", "note", "teacher", "teacher_id", "force"}` | dict 合并 / `False` 或 `{"cancel": true, "reason": "..."}` 否决 |
| `call.after` | 叫号成功、记录写盘、播报入队之后 | 完整叫号记录（见 3.7） | 无 |
| `message.after` | 文本消息入队之后 | 文本消息记录（`kind="message"`） | 无 |
| `roster.changed` | 名单增 / 改 / 删 / 清空 / 导入之后 | `{"action": "add/update/delete/clear/import", "number"?: str, "count": int, "mode"?: str}`（`mode` 是导入时前端传的值，缺省 `"append"`，整份替换时是 `"replace"`） | 无 |
| `config.changed` | 主程序「设置」保存之后 | `{"changed": ["volume", "theme", ...]}`（请求体里出现的键名，按字母序） | 无 |
| `shutdown` | 程序退出前（`plugin_system.shutdown()` 里派发） | `{}` | 无 |

> 当前 `app.py` 在启动时调用了 `plugin_system.bootstrap(app)`，但没有调用
> `app.py` 在退出路径（`finally` 段）里会调 `plugin_system.shutdown()`，所以正常退出时会派发；
> 但被 `taskkill` / 断电杀掉时不会。需要可靠落盘的插件请实时写 `ctx.store`，别只依赖 `shutdown`。

### 4.2 dispatch 的语义

钩子按 `(清单 priority, 插件 id)` 升序执行（同插件按注册顺序）。每个钩子的 `payload`
是**同一个可变 dict**：

| 钩子返回 | 效果 |
|---|---|
| `None` | 什么都不做 |
| `dict`（普通） | 其中的键值合并进 `payload`，后面的钩子和主程序都能看到 |
| `dict` 里带 `"cancel": true` | 本次操作被否决，`reason` 作为原因；`cancel`/`reason` 两个键本身不会合并进 payload |
| `False` | 同否决，原因为空串 |
| 抛异常 | 只记日志 + 记一次错误（`streak += 1`），**其它插件和主流程继续** |

`plugin_system.dispatch()` 的返回值：

```python
{
  "payload": {...},      # 合并后的 payload
  "vetoed": True/False,
  "reason": "...",       # 否决原因（可能为空）
  "plugin": "noon-guard",  # 谁否决的
  "errors": ["<pid>: <异常>"],
}
```

注意：**否决不会中断后续钩子**（循环继续），所以别依赖"我否决了别人就看不到"。

### 4.3 例：午休时段拦截叫号

（内置的 `quiet-hours/` 插件就是这类插件的完整实现，支持多段/跨天/`force` 放行，可直接读它的
`main.py`；下面是一个更小的独立示例，id 用 `noon-guard` 以免和内置插件撞名。）

`plugin.json` 片段：

```json
{
  "id": "noon-guard",
  "name": "午休拦截",
  "version": "1.0.0",
  "type": "feature",
  "api": 1,
  "permissions": ["calls:veto"],
  "hooks": ["call.before"],
  "settings": [
    {"key": "start", "type": "str", "label": "开始时间", "default": "12:00",
     "pattern": "^\\d{1,2}:\\d{2}$", "hint": "24 小时制，例如 12:00"},
    {"key": "end", "type": "str", "label": "结束时间", "default": "13:30",
     "pattern": "^\\d{1,2}:\\d{2}$"},
    {"key": "reason", "type": "str", "label": "拦截提示语", "default": "午休时间，暂不叫号"}
  ]
}
```

`main.py`：

```python
def _hm(text, fallback):
    try:
        hh, mm = str(text).split(":")[:2]
        return int(hh), int(mm)
    except Exception:
        return fallback

def register(ctx):
    def block(payload):
        start = _hm(ctx.setting("start", "12:00"), (12, 0))
        end = _hm(ctx.setting("end", "13:30"), (13, 30))
        now = ctx.now()
        if start <= (now.hour, now.minute) < end:
            return {"cancel": True, "reason": ctx.setting("reason", "静默时段")}
        return None

    ctx.hook("call.before", block)
    ctx.log("静默时段：%s – %s" % (ctx.setting("start"), ctx.setting("end")))
```

被拦截时主程序的表现（`app.py` 的实现）：

- 返回 HTTP 403：`{"ok": false, "blocked": true, "plugin": "<id>", "error": "<reason>"}`；
- 仍然会写一条叫号记录，备注是 `（被插件拦截）`（方便事后看"谁想叫被挡了"）。

### 4.4 改参数：只有 `note` 会被回读

`call.before` 合并回来的 payload 里，主程序**只回读 `note`**（并截断到 60 字）：

```python
def stamp(payload):
    return {"note": (payload.get("note") or "") + "·已审核"}

ctx.hook("call.before", stamp)
```

改 `number` / `name` / `teacher` 在 `call.before` 里不会影响本次叫号——姓名和老师名以服务端
名单与登录账号为准，这是有意的安全设计。

---

## 5. 设置项 schema

### 5.1 设置项的字段

| 字段 | 必需 | 说明 |
|---|---|---|
| `key` | **是** | `^[a-z][a-z0-9_]{0,39}$`（小写字母开头，可含数字和下划线）。重复的 key 直接报错 |
| `type` | 否 | 9 种之一，缺省 `"str"` |
| `label` | 否 | 显示名，≤40 字，缺省用 `key` |
| `hint` | 否 | 控件下方的说明，≤200 字 |
| `group` | 否 | 分组名，≤40 字（会解析保存，当前管理页不分组显示） |
| `default` | 否 | 默认值，会按 `type` 校验一遍；不写则用该类型的空值 |
| `min` / `max` | 否 | 只对 `int` / `float` 有效，必须是数字 |
| `step` | 否 | 只对 `int` / `float` 有效，前端数字框的步长（服务端不校验） |
| `maxlen` | 否 | 只对 `str` / `text` / `secret` 有效，整数 |
| `pattern` | 否 | 只对 `str` / `text` / `secret` 有效，Python 正则（`re.match`），≤200 字 |
| `options` | select/multiselect 必需 | 非空数组，每项截断到 40 字，最多 50 个 |

不写 `default` 时的空值：`bool`→`false`、`int`→`min` 或 `0`、`float`→`min` 或 `0.0`、
`select`→`options[0]`、`multiselect`→`[]`、`str`/`text`/`secret`/`color`→`""`。

### 5.2 九种类型

| type | JSON 写法 | 存什么 | 校验（`coerce_setting`） | 管理页控件 |
|---|---|---|---|---|
| `bool` | `{"key":"a","type":"bool","default":true}` | `true`/`false` | 字符串 `"1"/"true"/"yes"/"on"`（忽略大小写）= 真，其余按 `bool()` | 复选框 |
| `int` | `{"type":"int","default":8,"min":3,"max":30,"step":1}` | 整数 | 不能转整数 → "不是整数"；`< min` → "不能小于 N"；`> max` → "不能大于 N" | 数字框（带 min/max/step） |
| `float` | `{"type":"float","default":1.5,"min":0,"max":9.9}` | 浮点数 | 同上（"不是数字"） | 数字框（`step="any"`） |
| `str` | `{"type":"str","default":"全班","maxlen":50}` | 字符串 | 超长**静默截断**（默认上限 200，可用 `maxlen` 改）；`pattern` 不匹配 → "格式不符合要求" | 单行输入框 |
| `text` | `{"type":"text","default":"","maxlen":2000}` | 字符串 | 同 `str`，默认上限 5000 | 多行文本域 |
| `select` | `{"type":"select","options":["全班","今天没叫过"],"default":"全班"}` | 字符串 | 必须是 `options` 之一，否则 "只能是：a / b" | 下拉框 |
| `multiselect` | `{"type":"multiselect","options":["早读","午休"],"default":["午休"]}` | 数组 | 必须是数组；不在 `options` 里的值**静默丢弃**；最多 50 个 | 一组复选框 |
| `color` | `{"type":"color","default":"#2563eb"}` | 字符串 | 必须匹配 `^#` + 3–8 位十六进制，否则 "颜色要写成 #rgb / #rrggbb" | 颜色选择器（浏览器只认 6 位，建议用 `#rrggbb`） |
| `secret` | `{"type":"secret","default":"","hint":"只在这台机器上保存"}` | 字符串 | 同 `str`（默认上限 200） | 密码框 |

关于 `secret`：它只影响**界面显示成密码框**；值是明文保存在
`data/plugin_data/<id>/settings.json` 里，也会通过 `/api/plugins/settings` 明文返回给管理员页面。
**不要用它存真正需要保密的东西。**

`pattern` 里的反斜杠在 JSON 里要写两个：`"pattern": "^\\d{4}$"`。

### 5.3 读取与保存

```python
# 读：缺省值 + 磁盘值，坏值自动退回默认
pool = ctx.setting("pool", "全班")
all_values = ctx.settings

# 写：校验失败会抛 PluginError，消息形如 "排行榜人数：不能大于 30"
try:
    ctx.save_settings({"top_n": 50})
except plugin_system.PluginError as exc:   # 或者 from plugin_system import PluginError
    ctx.warn("保存失败：%s" % exc)
```

主程序的设置接口（`GET/POST /api/plugins/settings`）走的是同一套校验，所以管理页里能保存成功
的值，插件里也一定存得进去。

---

## 6. 模板与前端

### 6.1 `ctx.render()` 的上下文

```python
html = ctx.render("page.html", stats={"today": 12})
```

模板里固定能拿到：

| 变量 | 内容 |
|---|---|
| `plugin` | 规范化后的清单 dict（`plugin.name`、`plugin.icon`、`plugin.version`…） |
| `settings` | 全部设置值（等价于 `ctx.settings`） |
| `id` | 插件 id |
| `csp_nonce` | 当前请求的 CSP nonce |
| `current_user` | 当前登录用户 dict，或 `None` |
| 其它 | 你传给 `ctx.render()` 的关键字参数 |

模板目录解析：`templates/<template_name>`，支持子目录（`ctx.render("sub/x.html")`）。
加载器是"插件 `templates/` 优先，找不到再用主程序的 `templates/`"，所以主程序模板里能用的
filter/全局变量在这里也能用。

### 6.2 卡片：`template` 还是 `html`

```python
ctx.widget(template="widget.html", title="随机点名", order=20)
ctx.widget(html="<p class='hint'>今天已经叫了 12 次</p>", title="提示", order=30)

# when：每次取卡片时现算，返回假值就不显示（用来让"设置里关掉卡片"立刻生效）
ctx.widget(template="widget.html", title="随机点名",
           when=lambda: ctx.setting("show_widget", True))
```

- `template`：用 `ctx.render` 的同一套机制渲染，`**extra` 会作为模板变量传进去。
- `html`：原样插入页面（**注意转义**：自己拼 HTML 时别把用户输入直接塞进去）。
- 两者只能二选一；`title` 显示在卡片标题（缺省用插件名），`icon` 用清单里的。
- `when`：注册只发生一次，但 `register()` 时代码不会重跑；想在运行时决定"这张卡片现在显不显示"，
  就传一个无参回调。它在每次取卡片时被调用，返回假值 → 跳过这张卡；回调抛异常 → 记一次错误
  （`卡片显示条件`）并跳过。
- 卡片最终插在主页 `#plugin-widgets` 容器里，**由前端在页面加载后异步拉取**
  （`/api/plugins/widgets?page=index`），不是服务端直接渲染进 HTML。

### 6.3 页面注入的 HTML / JSON / 事件

`apply_to_response()` 会给每个 HTML 页面在 `</head>` 前插入（只插一次，靠 `data-plugsys` 标记）：

```html
<link rel="stylesheet" href="/static/plugsys.css" data-plugsys>
<!-- ctx.style() 注册的样式，按注册顺序 -->
<link rel="stylesheet" href="/x/<id>/_assets/static/xxx.css">
<script type="application/json" id="plugsys-boot">{"v":1,...}</script>
<script src="/static/plugsys.js" defer></script>
<!-- ctx.script() 注册的脚本，按注册顺序 -->
<script src="/x/<id>/_assets/static/xxx.js" defer></script>
```

`#plugsys-boot` 里的 JSON：

```json
{
  "v": 1,
  "logged_in": true,
  "is_admin": false,
  "nav": [{"plugin": "random-picker", "label": "随机点名", "url": "/x/random-picker/",
           "icon": "🎲", "order": 10, "admin_only": false, "target": ""}],
  "page": "index",
  "has_widgets": true
}
```

`page` 由请求路径推断（`/` → `index`，`/admin` → `admin`，以此类推）。

`static/plugsys.js` 做的事：

1. 把 `nav` 里的按钮追加到顶栏 `.topbar-actions`（没有就找 `.topbar-right`）；
   管理员再多一个「🧩 插件」按钮指向 `/plugins`；
2. 如果页面里有 `#plugin-widgets`，就 `fetch("/api/plugins/widgets?page=index")`，
   把每张卡片包成 `<section class="panel plugin-widget">`（标题 + 内容）插进去，
   然后派发一个自定义事件：

```js
document.dispatchEvent(new CustomEvent("plugsys:widgets", { detail: { count: 3 } }));
```

**你的 JS 一定要监听这个事件再初始化卡片**——卡片是异步插进来的，`DOMContentLoaded` 时还不存在：

```js
function initAll() {
  document.querySelectorAll("[data-ccp-root]").forEach(function (root) {
    if (root.getAttribute("data-ready") === "1") { return; }
    root.setAttribute("data-ready", "1");
    /* ...绑定事件、拉数据... */
  });
}
if (document.readyState === "loading") {
  document.addEventListener("DOMContentLoaded", initAll);
} else {
  initAll();
}
document.addEventListener("plugsys:widgets", initAll);   // ← 关键
```

`plugsys.js` 还挂了 `window.Plugsys = { boot, reloadWidgets(), navItems() }`：
`Plugsys.boot` 是上面的 JSON，`Plugsys.reloadWidgets()` 重新拉一次卡片（重复 `ctx.widget` 场景用）。

### 6.4 CSP 限制（必须遵守）

页面响应头（`security.build_csp`）大致是：

```
default-src 'self';
script-src 'self' 'nonce-<每请求随机>';
style-src 'self' 'unsafe-inline';
img-src 'self' data: blob:;
connect-src 'self' ws: wss:;
media-src 'self' blob:;
font-src 'self' data:;
object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'
```

实际影响：

| 想做 | 行不行 | 怎么改 |
|---|---|---|
| 内联 `<script>...</script>` | ⚠️ 必须带 nonce | `<script nonce="{{ csp_nonce }}">` |
| `onclick="..."` 这类内联事件属性 | ❌ 被执行拦截 | 用 `addEventListener` 绑定 |
| `eval` / `new Function` | ❌ | 换实现 |
| 前端 `fetch` 外站 API | ❌ 被 `connect-src` 拦 | 在**服务端**用 `ctx.http_get_json()` 中转 |
| 直接引外站图片/字体 | ❌ 被拦 | 图片/字体放 `static/`，用 `ctx.asset()` |
| `style="..."` 内联样式 | ✅（`style-src` 有 `'unsafe-inline'`） | — |
| 在 widget 的 `html` 里写 `<script>` | ❌ 不会执行（`innerHTML` 不运行脚本） | 用 `ctx.script()` 挂文件 + 监听 `plugsys:widgets` |

---

## 7. 权限模型

**实现方式：调用时检查声明。** 每个敏感方法内部都有一句
`self._require("<权限名>")`，没声明就抛：

```
PluginPermissionError: 插件 <id> 没有声明权限 <perm>（在 plugin.json 的 permissions 里加上）
```

`PluginPermissionError` 是 `PluginError` 的子类，可以直接 `except PluginError` 兜住。

| 权限 | 声明后能用的 API |
|---|---|
| `roster:read` | `ctx.roster.all()` / `ctx.roster.count()` |
| `roster:write` | `ctx.roster.add()` / `ctx.roster.remove()` |
| `calls:read` | `ctx.calls.recent()` / `all()` / `today()` / `stats()` |
| `calls:veto` | 注册 `call.before` 钩子的前提条件：`ctx.hook("call.before", fn)` 会检查它，没声明直接抛 `PluginPermissionError`（能让叫号失败属于敏感能力） |
| `tts:speak` | `ctx.say()` |
| `notify` | `ctx.notify()` |
| `net` | `ctx.http_get_json()` / `ctx.http_post_json()` |
| `config:read` | `ctx.config` |
| `config:write` | `ctx.update_config()` |
| `ui:inject` | `ctx.nav()` / `ctx.widget()` / `ctx.style()` / `ctx.script()` |

**这不是沙箱。** 插件仍是同进程的 Python 代码，`import os` 就能绕过所有检查。权限清单的作用是
"契约 + 审查清单"：让用户在装之前一眼看出插件会碰什么，同时防止插件"偷偷用"某个能力。

---

## 8. 生命周期

```
发现(discover) → [启用 enable] → import main.py → register(ctx) → 运行
                     ↑                                              │
                     └──────── 禁用 disable（代码仍在内存）──────────┘
                                                                   │
                                                          卸载 uninstall（删目录）
```

| 阶段 | 发生了什么 | 怎么触发 |
|---|---|---|
| 发现 | 扫 `data/plugins/` 和 `2.0.0/plugins/`，跳过非 `feature`，解析并校验清单。坏清单保留成 `broken` 条目（管理页显示错误，不参与加载） | 启动时的 `bootstrap()`；`导入 zip`；`discover(refresh=True)` |
| 启用 | 没加载就先 `import`（模块名 `ccplugin_<id>`，`id` 里的 `-` 换成 `_`），然后调 `register(ctx)`；成功后 `loaded=True, enabled=True` | 管理页开关；`enable(pid)`；启动时对已启用的插件自动执行 |
| 运行 | 钩子、定时任务、`/x/<id>/...` 路由、卡片、顶栏按钮全部生效 | — |
| 禁用 | `enabled=False` 并写状态；钩子不跑、按钮/卡片不出现、`/x/<id>/...` 一律 404（包括静态资源）。**代码仍在内存里**，`register()` 不会重跑 | 管理页开关；`disable(pid)`；连续出错 20 次自动禁用 |
| 卸载 | 先 disable，再 `unload()`（如果 `main.py` 导出了 `unregister(ctx)` 会调用它），从 `sys.modules` 移除，删插件目录，清 `plugins_state.json` 里的条目；`plugin_data/` 默认保留 | 管理页「🗑 卸载」；`uninstall(pid, purge_data=False)` |

> **启动即导入**：`bootstrap()` 会把**所有**发现到的功能插件都 `import` 一遍（不管启用与否），
> 因为 Flask 3 不允许在第一个请求之后 `register_blueprint`。所以「禁用」只保证不会调用它的
> 钩子/卡片/按钮/定时任务、它的 `/x/<id>/` 返回 404，**不保证 import 期的顶层代码没执行**。
> 想彻底不执行，只能卸载。

状态文件 `data/plugins_state.json` 每个插件一条：

```json
{
  "random-picker": {
    "enabled": true,
    "enabled_at": "2026-11-28 09:00:00",
    "source": "upload",              // upload / market（内置插件不写这个字段，界面显示 builtin）
    "installed_at": "2026-11-28 08:59:00",
    "installed_version": "1.0.0",
    "disabled_reason": "",           // 自动禁用时会写原因
    "last_error": ""
  }
}
```

没有 `enabled` 键时，看清单里的 `default_enabled`。

**关于 `needs_restart`（"需重启生效"）**：

- 覆盖安装一个**已经加载**的插件时设置。原因：`main.py` 已经 `import` 进内存，替换磁盘文件
  不会重新执行它，`register()` 里注册的路由/钩子还是旧代码的。
- 成功 `load()` 后清零。
- 会出现这个标记的场景：导入 zip 覆盖旧版；手工替换目录后没重启（这时发现缓存也还是旧的）。
- 结论：**改 `main.py` = 必须重启软件**。改 `templates/`、`static/` 不用。

其他运行时行为：

- 钩子 / 定时任务 / 卡片渲染 / 路由各自 `try/except`，一个插件崩了不影响主流程和其它插件。
- 每次出错 `streak += 1`，成功一次清零；`streak >= 20` 自动禁用，日志写
  "连续出错 20 次，已自动禁用"。
- 定时线程是 daemon 线程，每 0.5 秒扫一遍，最小间隔 1 秒。

---

## 9. 测试

仓库里已经有一套完整测试：`tests/test_plugins.py`（77 个用例，7 组：清单校验 / 发现 / 设置 /
生命周期 / 界面 / 安装 / 市场，全部在临时目录里跑，不碰真实 `data/`）。跑法：

```
.venv\Scripts\python.exe tests\test_plugins.py -v
```

它的套路值得照抄：

- `ps.configure_paths(base_dir=<临时>/2.0.0, data_dir=<临时>/data)` + `ps.reset_caches()`
  把插件目录、`data/`、缓存全部隔离；
- `sys.modules["login"] = 假模块` 冒充登录用户（管理员/老师可切换）；
- 需要宿主能力（名单、叫号、配置、TTS）时，用 `plugin_system.init(get_config=..., get_roster=..., ...)`
  注入假回调；
- 在临时根目录写一个 `version.json`（例如 `{"version": "2.0.29"}`），才能测 `requires.app`；
- **完全不 import `app.py`**，只 import `plugin_system`，启动一个裸 `Flask(__name__)` +
  `bootstrap(app, load_enabled=False)` 就够了。

下面是一个**更小的骨架**（4 个用例，可直接跑），适合给新插件当模板：

放在 `tests/test_my_plugin.py`，运行：

```
.venv\Scripts\python.exe tests\test_my_plugin.py -v
```

```python
# -*- coding: utf-8 -*-
"""功能插件系统（plugin_system.py）的最小测试。

思路：不 import 整个 app.py（太重），只 import plugin_system，用 configure_paths()
把插件目录指到临时目录；login 模块用假的顶上，模拟"已登录的管理员"。
"""
import json
import os
import shutil
import sys
import tempfile
import types
import unittest

# tests/ 的上一级就是程序目录（里面有 2.0.0/）
HERE = os.path.dirname(os.path.abspath(__file__))
APP_DIR = os.path.join(os.path.dirname(HERE), "2.0.0")
sys.path.insert(0, APP_DIR)

# 必须在 import plugin_system 之前塞进去：它在取当前用户时会 import login
fake_login = types.ModuleType("login")
fake_login.current_user = lambda: {"id": "u1", "username": "admin", "is_admin": True}
sys.modules["login"] = fake_login

import plugin_system                       # noqa: E402
from flask import Flask                     # noqa: E402

MANIFEST = {
    "id": "demo", "name": "演示插件", "version": "1.0.0", "type": "feature",
    "api": 1, "entry": "main.py", "permissions": ["ui:inject", "calls:veto"],
    "settings": [{"key": "limit", "type": "int", "label": "上限",
                  "default": 5, "min": 1, "max": 10}],
}

MAIN_PY = '''
from flask import Blueprint

def register(ctx):
    bp = Blueprint("demo_bp", __name__)

    @bp.route("/")
    def index():
        return "hello from %s" % ctx.id

    ctx.blueprint(bp)
    ctx.hook("call.before", lambda p: {"cancel": True, "reason": "静默时段"})
'''


class PluginTest(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="plug-")
        self.base = os.path.join(self.tmp, "2.0.0")
        os.makedirs(os.path.join(self.base, "plugins"))
        self.data = os.path.join(self.tmp, "data")
        plugin_system.configure_paths(base_dir=self.base, data_dir=self.data)
        self._write("demo", MANIFEST, MAIN_PY)
        self.flask = Flask(__name__)
        plugin_system.bootstrap(self.flask, load_enabled=False)

    def tearDown(self):
        plugin_system.stop_scheduler()
        plugin_system.reset_caches()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, pid, manifest, main_py):
        folder = os.path.join(self.data, "plugins", pid)
        os.makedirs(folder, exist_ok=True)
        with open(os.path.join(folder, "plugin.json"), "w", encoding="utf-8") as f:
            json.dump(manifest, f, ensure_ascii=False)
        if main_py is not None:
            with open(os.path.join(folder, "main.py"), "w", encoding="utf-8") as f:
                f.write(main_py)

    def test_broken_manifest_is_reported(self):
        self._write("demo", dict(MANIFEST, id="other"), MAIN_PY)
        entry = plugin_system.discover(refresh=True)["demo"]
        self.assertTrue(entry["broken"])
        self.assertIn("不一致", entry["error"])

    def test_setting_is_coerced_and_limited(self):
        spec = [s for s in plugin_system.get_manifest("demo")["settings"]
                if s["key"] == "limit"][0]
        self.assertEqual(plugin_system.coerce_setting(spec, "7"), 7)
        with self.assertRaises(plugin_system.PluginError):
            plugin_system.coerce_setting(spec, 99)

    def test_hook_can_veto(self):
        plugin_system.enable("demo")
        result = plugin_system.dispatch("call.before", {"number": "01"})
        self.assertTrue(result["vetoed"])
        self.assertEqual(result["reason"], "静默时段")
        self.assertEqual(result["plugin"], "demo")

    def test_route_works_then_404_after_disable(self):
        plugin_system.enable("demo")
        client = self.flask.test_client()
        resp = client.get("/x/demo/")
        self.assertEqual(resp.status_code, 200)
        self.assertIn("hello from demo", resp.get_data(as_text=True))
        plugin_system.disable("demo")
        self.assertEqual(client.get("/x/demo/").status_code, 404)


if __name__ == "__main__":
    unittest.main(verbosity=2)
```

写法要点：

- **`sys.modules["login"] = 假模块` 必须在 `import plugin_system` 之前**，因为
  `ctx.current_user()`、页面注入、门禁都会 `import login`。
- `configure_paths(base_dir=..., data_dir=...)` 换掉插件根目录和 `data/`；`reset_caches()`
  清掉发现缓存、已加载运行时、市场缓存（`tearDown` 里调）。
- `bootstrap(app, load_enabled=False)` 只为注册请求钩子和设置 `_app`（`ctx.blueprint()` 需要有
  Flask app）；要加载插件自己调 `enable(pid)`。
- 清单里**不要写 `requires.app`**：临时目录下没有 `version.json`，程序版本会被当成 `0`，
  版本约束会直接不通过。真要测版本约束，就在 `base_dir` 里放一个
  `version.json`（`{"version": "2.0.20"}`）。
- 如果本机 `%TEMP%` 不可写（某些受限环境），设 `TMPDIR` / `TEMP` 指向可写目录，否则
  `tempfile.mkdtemp()` 会抛 `FileNotFoundError`。

---

## 10. 发布到市场

### 10.1 `catalog.json`

本地市场文件是 `2.0.0/plugins/catalog.json`，顶层可以是数组，也可以是 `{"plugins": [...]}`
（随程序发布的那个文件还带了一个 `"schema": 1`，程序会忽略它）：

```json
{
  "plugins": [
    {
      "id": "random-picker",
      "name": "随机点名",
      "version": "1.0.0",
      "description": "从名单里随机抽人回答，可避开已抽过的同学",
      "author": "DeepSeek",
      "icon": "🎲",
      "tags": ["课堂", "抽人"],
      "permissions": ["roster:read", "calls:read", "ui:inject"],
      "file": "plugins/packages/random-picker-1.0.0.zip",
      "sha256": "9f2c...（64 位小写十六进制）",
      "size": 48213,
      "homepage": "https://example.com/random-picker"
    }
  ]
}
```

| 字段 | 必填 | 规则 |
|---|---|---|
| `id` | **是** | 必须是合法插件 id（同 2 节）；不合法的条目被丢弃。同 id 写两条**不会去重**（界面会出现两张卡片），别这么干 |
| `file` **或** `url` | **是**（二选一，`file` 优先） | 都没有则条目被丢弃 |
| `file` | — | 相对 `2.0.0/` 的路径，必须落在 `2.0.0/` 内部（真实路径校验，越界报"市场条目的文件路径越界"） |
| `url` | — | 只能是 `http/https`，20 秒超时，下载上限 16 MB |
| `sha256` | 否 | 写了就必须匹配（小写十六进制）；不一致报"校验失败：文件 SHA-256 与市场记录不一致" |
| `name` | 否 | ≤60 字，缺省用 id |
| `version` | 否 | ≤24 字，缺省 `1.0.0` |
| `description` | 否 | ≤300 字 |
| `author` | 否 | ≤40 字 |
| `icon` | 否 | ≤8 字，缺省 🧩 |
| `tags` | 否 | 数组，最多 8 个，每个 ≤20 字 |
| `permissions` | 否 | 数组；**只保留 10 个已知权限名**，未知的静默丢弃（和插件清单"未知权限就报错"不同） |
| `size` | 否 | 整数字节数，**仅用于展示**，不参与校验 |
| `homepage` | 否 | ≤200 字 |

行为说明：

- 条目列表缓存 300 秒；`/api/plugins/catalog?refresh=1` 强制重取。
- 配置项 `plugin_registry_url` 可以再加一个远程注册表（同格式；5 秒超时、最多 1 MB）；
  同 id 条目**本地优先**，远程只补充本地没有的。
- 市场安装走的是同一套 `install_package()` 校验，所以包不合规一样会被拒。
- 已安装的条目在管理页显示"已安装"且不能重复装。

### 10.2 zip 命名与打包

```
2.0.0/plugins/packages/random-picker-1.0.0.zip
```

- 命名建议 `<id>-<version>.zip`（`catalog.json` 里 `file` 写相对 `2.0.0/` 的这个路径）。
- 包里**不要有** `__pycache__/`（`.pyc` 不在扩展名白名单，整包会被拒）、`.git/`、
  `.DS_Store` 等以 `.` 开头的路径，也不要符号链接。
- 大小限制：zip ≤16 MB、解压后 ≤64 MB、文件数 ≤500、`plugin.json` ≤128 KB。

### 10.3 算 SHA-256

PowerShell：

```powershell
(Get-FileHash .\random-picker-1.0.0.zip -Algorithm SHA256).Hash.ToLower()
```

Python（Windows / Linux 都行）：

```
python -c "import hashlib,sys;print(hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest())" random-picker-1.0.0.zip
```

把输出（64 位小写十六进制）填到 `catalog.json` 的 `sha256`。

---

## 11. 常见错误对照表

### 清单（`plugin.json`）

| 报错原文 | 原因 | 改法 |
|---|---|---|
| `缺少 plugin.json` | 目录里没有清单 | 放一个 |
| `plugin.json 过大` | 超过 128 KB | 精简（说明写短点） |
| `plugin.json 不是合法的 UTF-8 JSON：…` | 语法错/编码错/带注释 | 用 UTF-8 无 BOM，去掉注释与尾逗号 |
| `plugin.json 必须是对象` | 顶层是数组或字符串 | 改成 `{...}` |
| `插件目录名不合法：只能小写字母/数字/-/_，2–32 位` | 目录名有大写/中文/空格，或长度不对 | 改名 |
| `清单里的 id（a）与目录名（b）不一致` | 两处不同 | 改成一致 |
| `插件 id 不合法：…且以字母或数字开头` | id 以 `-`/`_` 开头 | 改 id |
| `type 只能是 feature / theme` | 写了别的 | 改成这两个之一 |
| `api 必须是数字` / `api 至少为 1` | `api` 写错 | 写 `1` |
| `插件需要 API v2，本程序只支持到 v1（请升级程序）` | 插件用了更新的 API | 降级插件或升级程序 |
| `version 必须是 1.0.0 这种格式：'x'` | 版本写了 `v1.0`、`1.0-beta` 之外的花样 | 用 `1.0.0` |
| `entry 只能是插件目录里的单个 .py 文件` | 写了 `src/main.py` 或非 `.py` | 放根目录，用单个 `.py` |
| `入口文件不存在：main.py` | `entry` 指向的文件不在 | 补文件或改 `entry` |
| `未知权限：'xxx'（可用：…）` | 权限名拼错/自造 | 用第 7 节的 10 个名字之一 |
| `未知事件：'xxx'（可用：…）` | 钩子名拼错 | 用第 4 节的 7 个名字之一 |
| `settings 必须是数组` / `settings[0] 必须是对象` | 结构写错 | 改成对象数组 |
| `settings[0].key 不合法：'x'` | key 大写/以数字开头/太长 | `^[a-z][a-z0-9_]{0,39}$` |
| `设置项重复：x` | 同一 key 出现两次 | 删一个 |
| `settings[0].type 不支持：'xxx'` | 类型不在 9 种里 | 见 5.2 |
| `settings[0].options 必须是非空数组` | select/multiselect 没给 options | 给数组 |
| `settings[0].min 必须是数字` | 写了字符串 | 写数字 |
| `settings[0].default 不合法：…` | 默认值过不了该类型的校验 | 按类型改 |
| `nav.url 必须是站内绝对路径（以 / 开头）` | 写了 `x/` 或 `//evil` | 写 `/x/<id>/` |
| `nav 必须是对象` | 写成了数组/字符串 | 改成对象 |
| `access 只能是 user 或 admin` | 写错 | 二选一 |
| `priority 必须是数字` | 写错 | 写整数（0–1000） |
| `requires.plugins 必须是数组` | 写错 | 改成数组 |
| `需要主程序版本 >=2.1.0，当前 2.0.20` | `requires.app` 不满足 | 改约束或升级程序 |

### 安装包（zip）

| 报错原文 | 原因 | 改法 |
|---|---|---|
| `空文件` | 上传了 0 字节 | 重新打包 |
| `插件包超过 16 MB` | zip 太大 | 精简资源 |
| `不是有效的 zip 文件` | 不是 zip 或已损坏 | 用 zip 重打 |
| `插件包含有不接受的文件：xxx` | 扩展名不在白名单 / 含 `..` / 盘符 / 隐藏文件 / `:` 等字符 | 去掉这些文件 |
| `插件包不允许符号链接：xxx` | 打包时带进了软链接 | 重新打包 |
| `单个文件过大：xxx` | 单个文件 >16 MB | 拆分/压缩 |
| `解压后超过 64 MB` | 解压总量超限 | 精简 |
| `文件数量超过 500 个` | 文件太多 | 合并/删无用文件 |
| `插件包是空的` | zip 里没有文件 | 重新打包 |
| `插件包里找不到 plugin.json（应放在压缩包根目录，或唯一的顶层文件夹内）` | 多包了一层 | 清单放根目录，或只留一个顶层目录 |
| `非法路径：xxx` | 解包时路径越界 | 检查包内路径 |
| `这是主题包（type=theme），请到「设置 → 界面主题」里导入` | 装的是主题 | 走主题导入 |
| `缺少依赖插件：xxx（先安装它）` | `requires.plugins` 的依赖没装 | 先装依赖 |
| `依赖插件 x 需要版本 >=1.2.0，当前 1.0.0` | 依赖版本不够 | 升级依赖 |
| `已存在同名插件 x；如果要升级请勾选"覆盖同名插件"` | 同名已存在 | 勾"覆盖同名插件" |

### 加载与运行

| 报错 / 现象 | 原因 | 改法 |
|---|---|---|
| `main.py 里没有 register(ctx) 函数` | 函数名写错/没定义 | 定义 `def register(ctx)` |
| `加载失败：<异常>` | `main.py` 顶层或 `register()` 里抛异常（语法错、缺依赖、权限没声明…） | 看 `plugin.log` 的完整 traceback（只记 3 层） |
| `插件 <id> 没有声明权限 <perm>（在 plugin.json 的 permissions 里加上）` | 调了没声明的能力 | 在清单里加该权限 |
| `程序尚未初始化，无法注册蓝图` | 在 `bootstrap()` 之前调用了 `ctx.blueprint()` | 只在 `register()` 里注册路由 |
| `插件路由必须挂在 /x/<id> 下` | `url_prefix` 写了别的 | 用默认值或 `/x/<id>/...` |
| `蓝图 'x' 已注册过；改代码后请重启软件` | 蓝图名撞了，或改代码后没重启 | 改名 / 重启 |
| `widget 需要 html 或 template` | 两个都没给 | 给一个 |
| `nav url 必须是站内绝对路径` | `ctx.nav(..., url="x")` | 写 `/x/<id>/` |
| `静态文件不存在：xxx` / `asset 路径不能为空` | `ctx.asset()` 找不到文件 | 检查路径（相对插件根目录或 `static/`） |
| 卡片位置显示"插件 x 的卡片渲染失败：…" | 模板语法错/变量缺 | 本地先 `ctx.render()` 单独测 |
| 插件突然变成"已禁用" | 连续出错 20 次被自动禁用 | 看日志第一条错误，修好再启用 |

### 设置与市场

| 报错原文 | 原因 | 改法 |
|---|---|---|
| `排行榜人数：不能大于 30` | 值超范围（消息是"字段 label：原因"） | 按提示改 |
| `不是整数` / `不是数字` / `必须是数组` | 类型不对 | 传对应类型 |
| `颜色要写成 #rgb / #rrggbb` | 颜色格式错 | 用 `#rrggbb` |
| `格式不符合要求` | 没通过 `pattern` | 按 `hint` 里写的格式填 |
| `插件不存在：x` | id 写错，或插件已被卸载 | 核对 id |
| `市场里没有这个插件：x` | `catalog.json` 里没有该条目（或条目被丢弃） | 检查条目 `id`/`file` |
| `市场文件缺失：plugins/...` | `file` 指向的 zip 不存在 | 放对位置 |
| `市场条目的文件路径越界` | `file` 用了 `../` 跑到 `2.0.0/` 外面 | 改成包内路径 |
| `市场条目地址不合法` | `url` 不是 `http/https` | 改成合法地址 |
| `校验失败：文件 SHA-256 与市场记录不一致` | `sha256` 不对 | 重新算并更新 |
| `内置插件不能卸载（可以禁用）` | 卸载的是 `2.0.0/plugins/` 里的插件 | 用禁用代替 |
| `只能卸载 data/plugins 下的插件` | 同上（路径保护） | 同上 |


> 市场注册表：`GET/POST /api/plugins/registry`（管理员）读写配置项 `plugin_registry_url`，
> 只接受 `http(s)://`，保存后清空市场缓存并按需重新拉取。
