# 插件总览：主题插件与功能插件

本目录 `2.0.0/plugins/` 放**随程序发布的内置插件**。你自己装的插件放在程序根目录的
`data/plugins/<id>/`，两处出现同名 id 时**以 `data/plugins/` 为准**（可以覆盖内置版本，
而且不会被 OTA 更新覆盖）。

内置插件是随程序发布的文件：**只能禁用，不能卸载**。

想只看"怎么用"，请读 [`PLUGINS.md`](../../PLUGINS.md)；写插件请看 [`PLUGIN-API.md`](../../PLUGIN-API.md)。

---

## 1. 两类插件

| | 主题插件 | 功能插件 |
|---|---|---|
| 清单里的 `type` | `"theme"` | `"feature"` |
| 目录里有什么 | `theme.css`（可选 `theme.js`、图片、字体） | `main.py` + 可选 `templates/`、`static/` |
| 能做什么 | 换皮（改颜色、背景、字体） | 加接口、加页面、加主页卡片、挂事件钩子、定时任务 |
| 谁管理 | `theme.py`（设置 → 界面主题） | `plugin_system.py`（主页 → 🧩 插件 → `/plugins`） |
| 会不会执行插件里的代码 | **不会**，只引入 CSS/JS | **会**，以主程序权限 import `main.py` |
| 谁能装 | 登录用户就能导入（非管理员导入的包里 `js` 会被剥掉，只留样式）；**切换**主题所有登录用户都可以 | 仅管理员能导入/启用 |
| 装在哪 | `data/plugins/<id>/` 或 `2.0.0/plugins/<id>/` | 同上 |

两者共用同一批目录，靠 `plugin.json` 里的 `type` 分流：

- 清单写了 `type` 就按它；没写时，**有 `theme.css`（或清单里有 `css`）就当主题，否则当功能插件**。
- `theme.py` 扫描目录时**不看 `type`**，只要求"有 `plugin.json` 且声明的 `css` 文件存在"。
- `plugin_system.py` 只认 `type == "feature"`，其余目录直接跳过——所以**主题插件不会出现在 `/plugins` 页面**。
- 反过来说：功能插件目录里**不要放 `theme.css`**，否则它也会被当成主题列进"界面主题"。

## 2. 目录分布

```
程序根/
├─ data/
│  ├─ plugins/<id>/            用户装的插件（导入 / 市场安装都落在这里）
│  ├─ plugin_data/<id>/        插件私有数据：settings.json、store.json、plugin.log
│  └─ plugins_state.json       启用状态与安装元信息（启用时间、来源、安装版本）
└─ 2.0.0/
   └─ plugins/<id>/            内置插件（随程序发布）
```

插件 id 就是目录名，规则一样：**只能小写字母、数字、`-`、`_`，2–32 个字符，
且以字母或数字开头**。

---

## 3. 主题插件（换皮）

### 3.1 目录结构

```
plugins/
└─ 我的主题/                        ← 目录名 = 主题 id（必须全小写）
   ├─ plugin.json      必需：清单
   ├─ theme.css        必需：样式（清单里的 css 可改名）
   ├─ theme.js         可选：装饰脚本（清单里写 "js": "theme.js"）
   └─ 其他图片/字体     可选：经 /theme/<id>/<文件名> 访问
```

### 3.2 plugin.json

```json
{
  "name": "显示用名字",
  "version": "1.0.0",
  "description": "一句话说明，会显示在设置页",
  "author": "你",
  "css": "theme.css",
  "js": "theme.js",
  "preview": {"bg": "#0a0e16", "panel": "#151c2a",
              "accent": "#f0b45f", "text": "#e8edf9"},
  "order": 10
}
```

| 字段 | 必需 | 说明 |
|---|---|---|
| `name` | 否 | 缺省用目录名 |
| `version` | 否 | ≤20 字，仅展示 |
| `description` | 否 | ≤200 字，显示在设置页 |
| `author` | 否 | ≤40 字，仅展示 |
| `css` | 否 | 缺省 `theme.css`；**文件不存在则整个主题被跳过** |
| `js` | 否 | 文件不存在时忽略 JS，CSS 照常生效 |
| `preview` | 否 | 四个色块 `bg`/`panel`/`accent`/`text`，只接受 `#` + 3–8 位十六进制（实际用 `#rgb` / `#rrggbb` / `#rrggbbaa`），其他值会被丢掉 |
| `order` | 否 | 排序，小的在前，缺省 100 |

### 3.3 主题怎么生效

程序在每个 HTML 页面的 `</head>` 前插入：

```html
<link rel="stylesheet" href="/theme/<id>.css?v=<css 的 mtime>">
<script src="/theme/<id>/theme.js?v=<mtime>" defer></script>
```

并给 `<html>` 加上 `data-theme="<id>"`。所以**样式请写在这个前缀下面**，这样卸载主题时
不会残留，多主题之间也不会互相污染：

```css
html[data-theme="我的主题"] body { background: #fff; }
```

`/theme/` 与 `/static/` 一样是**匿名**的：登录页、首次设置向导也能用到皮肤。

### 3.4 几条约束

- **不会有 Python 执行**：主题只有静态文件，服务端不会 import 插件目录里的代码。
- **走 CSP**：`script-src 'self'`，JS 必须是插件目录里的独立文件，不能内联。
- **同源信任**：主题 JS 和站点同源，等于管理员级权限；装别人给的主题前先看一眼源码。
- **切换**：任何登录用户都可以（`POST /api/theme/select`），只是写一行配置
  `data/config.json` 的 `theme` 字段并记审计；导入主题包会引入可执行 JS，那条线才卡权限。
- 卸载 = 删目录；当前主题被删掉时程序自动退回原生样式（不会白屏）。

### 3.5 现有内置主题

| id | 名字 | 风格 |
|---|---|---|
| `office-light` | 晨白 · Office Light | 浅色办公风：白卡片 + 浅灰蓝底 + 单一蓝色主色，无纹理无兽耳，正式场合/投影首选 |
| `fur-restrained` | 夜绒 · Midnight Plush | 克制版 furry：深色玻璃 + 暖琥珀主色 + 毛绒渐变与爪印点缀 |
| `fur-full` | 奶油兽人 · Cream Furry | 重度 furry：奶油底 + 糖果渐变顶栏 + 看板猫水印，点按钮溅爪印（带 `theme.js`） |
| `poolside` | 泳池 · Poolside | 深海蓝：水下泳池插画背景 + 青蓝玻璃卡片，背景固定不滚动 |
| `nightpack` | 夜行 · Night Pack | 暖调夜景插画背景 + 琥珀暗色玻璃卡片 |
| `bloomcat` | 花间 · Bloom Cat | 明亮花猫插画背景 + 白玻璃卡片 + 蓝色主色 + 珊瑚点缀 |

抄一份改颜色是最快的上手方式。

### 3.6 主题包标准（Theme Package Standard v1）

外部主题以**一个 zip 文件**交付，在「设置 → 界面主题 → 导入主题包」里校验并安装。
这份标准同时是"能不能装"的判据：不满足的文件会被**整包拒绝**（不会装一半）。

**（1）包的形状**

```
my-theme.zip
├─ plugin.json          ← 必需，必须在根目录
├─ theme.css            ← 必需（或由清单 css 指定的同名文件）
├─ theme.js             ← 可选（清单 js 指定；没有则只上样式）
├─ img/bg.png           ← 可选：图片
└─ fonts/x.woff2        ← 可选：字体
```

也接受"唯一顶层文件夹"的包法（macOS 压缩常见）：

```
my-theme.zip
└─ my-theme/
   ├─ plugin.json
   └─ theme.css
```

> 顶层文件夹名会被当作 id，因此**必须全小写**。

**（2）plugin.json**

```json
{
  "schema": 1,
  "id": "my-theme",
  "name": "我的主题",
  "version": "1.0.0",
  "description": "一句话说明（会显示在设置页）",
  "author": "你的名字",
  "license": "GPL-3.0-or-later",
  "homepage": "https://example.com/my-theme",
  "min_app_version": "2.0.0",
  "css": "theme.css",
  "js": "",
  "preview": {"bg": "#ffffff", "panel": "#f5f5f5", "accent": "#2563eb", "text": "#111111"},
  "order": 50
}
```

| 字段 | 必填 | 规则 |
|---|---|---|
| `schema` | 否 | 缺省 1；**大于 1 会被拒绝**（程序只认这一版格式） |
| `id` | 否 | 全小写字母/数字/`-`/`_`，2–32 位，字母数字开头；缺省用顶层文件夹名 |
| `name` | 否 | ≤60 字，缺省用 id |
| `version` | 否 | ≤20 字，建议语义化版本 |
| `description` | 否 | ≤200 字 |
| `author` / `license` / `homepage` | 否 | ≤40 字，仅作展示 |
| `min_app_version` | 否 | 仅提示用（当前不做强制拦截） |
| `css` | 否 | 缺省 `theme.css`，**必须真实存在**，否则整包拒绝 |
| `js` | 否 | 声明了但文件缺失 → 只忽略 JS，CSS 照常装 |
| `preview` | 否 | 四个色块，只接受 `#` + 3–8 位十六进制（`#rgb` / `#rrggbb` / `#rrggbbaa`），非法值被丢弃 |
| `order` | 否 | 整数，越小越靠前，缺省 100 |

**（3）允许的文件类型**

```
.css .js .map .json .md .txt
.png .jpg .jpeg .gif .webp .svg .ico
.woff .woff2 .ttf .otf
```

其余扩展名（`.exe` `.bat` `.py` `.dll` `.html`…）出现即整包拒绝。

**（4）硬性限额**

| 项 | 上限 |
|---|---|
| 上传 zip | 8 MB |
| 解压后总量 | 32 MB |
| 文件数量 | 300 个 |
| 单个文件 | 8 MB |
| `plugin.json` | 64 KB |

（功能插件的限额更大，见第 5 节。）

**（5）安全校验（服务端逐条执行）**

| 检查 | 不通过时 |
|---|---|
| 是合法 zip | 拒绝 |
| 无绝对路径（`/x`、`C:\x`） | 拒绝 |
| 无 `..` 路径段 | 拒绝 |
| 无隐藏文件/目录（`.` 开头） | 拒绝 |
| 无 Windows 文件名非法字符（冒号、星号、问号、引号、尖括号、竖线） | 拒绝 |
| 无符号链接 | 拒绝 |
| 扩展名在白名单 | 拒绝 |
| `plugin.json` 为 UTF-8 JSON 对象 | 拒绝 |
| `schema ≤ 1`、id 合法、css 存在 | 拒绝 |
| 目标 id 已存在 | 拒绝，除非勾选"覆盖同名主题" |

安装流程：先解压到 `data/plugins/.import-<随机>/`，全部校验通过后**原子替换**到
`data/plugins/<id>/`；中途失败不会留下半个主题。

**（6）运行规则（装好之后）**

- 每个 HTML 页面的 `</head>` 前插入 `<link href="/theme/<id>.css?v=<mtime>">`（有 js 再加 `<script defer>`），
  并给 `<html>` 加 `data-theme="<id>"`。**样式必须写在这个前缀下**。
- 主题里的 Python **不会被执行**；JS 走站点 CSP（`script-src 'self'`，不能内联）。
- 主题 JS 与站点同源 = 管理员级权限，所以**非管理员导入的主题包会被剥掉 `js` 字段**（只上样式）；
  内置主题不能删，`data/plugins/` 下的用户主题可以删。切换主题任何登录用户都可以。
- 卸载：设置页删除，或直接删 `data/plugins/<id>/`。当前主题被删会自动退回原生样式。

**（7）建议**

- 自测：切换后把 `/`、`/login`、`/admin`、`/files` 各看一遍（这四页的组件最全）。
- 深色主题记得同时覆盖 `.login-body`（登录页）与 `.modal`（弹窗）。
- 分发时请保留 `license` 字段；主题是独立作品，许可自选，但**不能改变主程序的 GPL 义务**。

---

## 4. 功能插件（加功能）

### 4.1 目录结构

```
data/plugins/<id>/
├─ plugin.json        必需：清单
├─ main.py            必需（清单 entry 可改名），导出 register(ctx)
├─ templates/         可选：Jinja 模板（widget / 插件页面用）
├─ static/            可选：前端资源（经 /x/<id>/_assets/ 访问）
└─ 其它文件            可选
```

### 4.2 register(ctx) 约定

`main.py` 里必须有一个 `register(ctx)` 函数，插件被启用时调用一次，`ctx` 是
`plugin_system.PluginAPI` 实例。能在 `register()` 里做的事：

| 想做 | 调用 |
|---|---|
| 顶部工具栏加按钮 | `ctx.nav(...)` |
| 主页加卡片 | `ctx.widget(...)` |
| 挂 CSS / JS / 静态资源 | `ctx.style(...)` / `ctx.script(...)` / `ctx.asset(...)` |
| 加自己的页面和接口 | `ctx.blueprint(bp)` 或 `ctx.route(...)` |
| 监听事件 | `ctx.hook(...)` / `@ctx.on(...)` |
| 定时任务 | `ctx.every(seconds, fn)` |
| 读写设置、私有存储 | `ctx.settings` / `ctx.setting()` / `ctx.store` |
| 调宿主能力（名单、叫号、TTS、通知、网络、配置） | `ctx.roster` / `ctx.calls` / `ctx.say()` / `ctx.notify()` / `ctx.http_get_json()` / `ctx.update_config()` |

可选：`main.py` 里再导出一个 `unregister(ctx)`，卸载/重载时会被调用（用于收尾，异常会被记日志但不影响卸载）。

### 4.3 最小示例

`data/plugins/hello/plugin.json`：

```json
{
  "id": "hello", "name": "打招呼", "version": "1.0.0", "type": "feature",
  "api": 1, "entry": "main.py", "icon": "👋",
  "permissions": ["ui:inject"], "access": "user", "default_enabled": true
}
```

`data/plugins/hello/main.py`（12 行）：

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

`data/plugins/hello/templates/page.html`：

```html
<h1>{{ plugin.name }}</h1>
<p>插件 id：{{ id }} · {{ note }}</p>
```

装好后主页顶栏会出现「👋 打招呼」，点进去就是 `/x/hello/`。
（内置的 `random-picker`、`call-stats`、`quiet-hours`、`webhook-notify` 都是完整范例，直接抄结构最省事。
要在插件里"开个桌面窗口/外部程序"可以看 `coursetable/`：`main.py` 只负责 `subprocess.Popen`，窗口代码单独放在 `window.py`。）

### 4.4 plugin.json 字段表

| 字段 | 类型 | 缺省 | 规则 |
|---|---|---|---|
| `id` | 字符串 | 目录名 | **必须与目录名一致**；`^[a-z0-9][a-z0-9_-]{0,31}$`（小写字母/数字/`-`/`_`，2–32 位，字母或数字开头） |
| `name` | 字符串 | `id` | ≤60 字 |
| `version` | 字符串 | `"1.0.0"` | ≤24 字；形如 `1.0.0`（`1`、`1.2`、`1.2.3.4` 均可，可带 `-`/`+` 后缀） |
| `type` | 字符串 | 见第 1 节判定规则 | `feature` / `theme` |
| `api` | 整数 | `1` | 必须 ≥1 且 ≤ 本程序支持的 `API_VERSION`（当前 **1**），否则拒装 |
| `entry` | 字符串 | `"main.py"` | 功能插件：只能是插件根目录里的单个 `.py`，且必须存在 |
| `author` | 字符串 | `""` | ≤40 字 |
| `license` | 字符串 | `""` | ≤40 字（建议写 `GPL-3.0-or-later`） |
| `homepage` | 字符串 | `""` | ≤200 字 |
| `description` | 字符串 | `""` | ≤300 字，显示在管理页 |
| `icon` | 字符串 | `"🧩"` | ≤64 字；emoji，或 `static/` 里的图片名 |
| `permissions` | 数组 | `[]` | 只能填第 6 节列的 10 个权限名之一；重复项自动去重；写错直接报错 |
| `hooks` | 数组 | `[]` | 只能填 `app.ready`/`call.before`/`call.after`/`message.after`/`roster.changed`/`config.changed`/`shutdown`；**只是声明给人审查**，真正挂钩子要 `ctx.hook()` |
| `nav` | 对象 | 不写 | `{label, url, icon, order, admin_only, target}`；**只用于管理页展示**，顶栏按钮仍要 `ctx.nav()` |
| `settings` | 数组 | `[]` | 设置项 schema（类型/默认值/校验），详见 `PLUGIN-API.md` |
| `priority` | 整数 | `100` | 钩子顺序，小的先跑；自动夹到 0–1000 |
| `access` | 字符串 | `"user"` | `user` = 登录即可访问插件路由；`admin` = 仅管理员 |
| `default_enabled` | 布尔 | `false` | 首次发现且没有保存过状态时，是否默认启用 |
| `requires` | 对象 | `{}` | `{"app": ">=2.0.20", "plugins": ["call-stats >=1.0.0"]}`；`app` 不满足**在发现阶段就判为损坏**；`plugins` 只在安装时检查 |

`nav` 子字段：

| 子字段 | 缺省 | 说明 |
|---|---|---|
| `label` | `name` | ≤20 字 |
| `url` | `/x/<id>/` | 必须是以 `/` 开头、且不以 `//` 开头的站内绝对路径 |
| `icon` | `🧩` | ≤8 字（emoji） |
| `order` | `100` | 小的在前 |
| `admin_only` | `false` | 只给管理员看 |
| `target` | `""` | 填 `_blank` 新窗口打开 |

---

## 5. 打包、安装与卸载

### 5.1 zip 形状

根目录放 `plugin.json`：

```
random-picker-1.0.0.zip
├─ plugin.json
├─ main.py
├─ templates/page.html
└─ static/picker.css
```

或"唯一顶层目录"包法（macOS 压缩常见）：

```
random-picker-1.0.0.zip
└─ random-picker/
   ├─ plugin.json
   └─ main.py
```

顶层目录名只是包装，**装好后的目录名 = 清单里的 `id`**。

### 5.2 服务端校验（`install_package()`）

| 项 | 上限 / 规则 |
|---|---|
| zip 大小 | ≤16 MB |
| 单个文件 | ≤16 MB |
| 解压后总量 | ≤64 MB |
| 文件数 | ≤500 |
| `plugin.json` | ≤128 KB，必须是 UTF-8 JSON 对象 |
| 路径 | 不许绝对路径、盘符、`..`、以 `.` 开头的隐藏文件，不许含 Windows 文件名非法字符（冒号、星号、问号、引号、尖括号、竖线） |
| 符号链接 | 拒绝 |
| 扩展名 | 必须在白名单（见下）；`.exe .dll .pyd .so .bat .cmd .com .ps1 .vbs .jsa .scr .msi .lnk .jar` 明确禁止，其它不在白名单的也一样拒绝 |
| 清单 | 按 4.4 的表逐条校验；`type` 必须是 `feature`（`theme` 会提示去「设置 → 界面主题」导入） |
| 依赖 | `requires.plugins` 里的插件必须已安装且版本满足 |
| 同名 | `data/plugins/<id>/` 已存在时必须勾"覆盖同名插件"，否则拒绝 |

允许的扩展名：

```
.py .pyw .json .html .htm .css .js .map .md .txt .csv .yml .yaml .ini .toml
.png .jpg .jpeg .gif .webp .svg .ico .bmp .woff .woff2 .ttf .otf .wav .mp3
```

打包提示：**不要带 `__pycache__/`（`.pyc` 不在白名单，会让整包被拒）**，也不要带 `.git/`、
`.DS_Store` 这类以 `.` 开头的文件。

### 5.3 安装与卸载

- 安装：先解压到 `data/plugins/.install-<随机>/`，全部校验通过后原子替换到
  `data/plugins/<id>/`；同名时旧目录先改名成 `<id>.old-<时间戳>`，成功即删。
  装完写 `data/plugins_state.json`（来源、安装时间、安装版本、是否启用）。
- 装完是开是关，看清单的 `default_enabled`：`false`（缺省）装完是关的，要回 `/plugins` 打开；
  `true` 则**当场启用**（安装函数会读 `default_enabled` 并写进 `data/plugins_state.json`）。
  内置的 `random-picker`、`call-stats`、`countdown-card`、`bell-schedule` 都是 `true`，
  `quiet-hours`、`webhook-notify` 是 `false`。
- 覆盖升级一个**已加载**的插件时，代码不会热更新：管理页会显示"需重启生效"，重启后才是新版本。
- 卸载：只删 `data/plugins/<id>/`；`data/plugin_data/<id>/` 默认保留（管理页勾"同时删除数据"才清）。
- **内置插件不能卸载**（可以禁用）。

### 5.4 市场

- 本地目录：`2.0.0/plugins/catalog.json`（可写 `{"plugins": [...]}` 或直接写数组）。
- 可选远程注册表：配置项 `plugin_registry_url` 指向一个返回同格式 JSON 的地址；同名时**本地条目优先**。
- 条目里写了 `sha256` 就必须匹配（下载后校验，不一致直接拒装）。
- 列表缓存 300 秒，"刷新市场"会强制重取。

条目的具体字段见 `PLUGIN-API.md` 的"发布到市场"。

### 5.5 依赖声明、更新、完整性与重启（2.0.31 起）

**依赖声明**（`plugin.json` 的可选字段）：

```json
"requires": {
  "app": ">=2.0.30",
  "python": ">=3.10",
  "plugins": ["call-stats>=1.0.0", "quiet-hours"]
}
```

- 版本约束支持 `>=` `<=` `>` `<` `==`（不写按 `==`），可用逗号组合（同时满足）；留空 = 任意版本。
- 依赖不满足的插件**不会被 import、也不会启用**：`/api/plugins/list` 与 `/plugins`
  页会显示中文原因，例如"需要先安装 call-stats ≥1.0.0""需要程序 ≥2.0.31，当前 2.0.30"。
- 启动时按拓扑序加载，被依赖的插件先 `register()`；没写 `requires` 的老插件行为不变。
- 依赖版本装够了、但插件已在运行：重新启用即可（路由仍要重启才能注册，见下）。

**更新检查**：

- `GET /api/plugins/updates` 比对已装版本与 `catalog.json`（+ 远程 registry）里的最新版，
  返回 `[{id, name, current, latest, notes}]`；`notes` 就是 catalog 条目的 `notes` / `changelog`。
- `POST /api/plugins/update/<id>`：定位/下载 zip → 校验 `sha256` → 备份
  `data/plugin_data/<id>/` → 原子替换插件目录 → 保留用户设置；任一步失败回滚到原目录并返回中文错误。

**完整性校验**：

- `catalog.json` 条目的 `sha256` 是 **zip 文件**的哈希，市场安装/升级时比对。
- `plugin.json` 也可以写 `sha256`：发布包 zip 的哈希，或者"排除 plugin.json 自身"的
  目录树哈希（自己哈希自己不可能，所以必须排除），安装/导入时任一匹配即通过：
  `ps._tree_sha256(folder, exclude=("plugin.json",))`。
- 已安装插件的**目录树哈希**（含 plugin.json，能发现清单被改）放在 `plugins/trusted.json`，
  不在插件目录里，由 `build_tools/gen_plugin_trusted.py` 生成；
  `GET /api/plugins/integrity?id=<id>` 自检。
- 目录树哈希算法：相对路径统一 `/` 并排序 → 逐文件 SHA-256 → 把
  `"路径\0文件哈希\n"` 拼起来再整体 SHA-256；**跳过 `__pycache__`、隐藏文件、`.pyc/.pyo`**。
- 改了内置插件文件后要重跑 `python build_tools/gen_plugin_trusted.py`，否则自检会报"哈希不一致"。

**重启提示**：

- `GET /api/plugins/list` 每项带 `restart_required` + `restart_reason`（中文）；插件页显示黄色
  "需重启生效"徽标和"立即重启程序"按钮，按钮调用 `POST /api/app/restart`（由 `app.py` 提供）。
- 只有"代码已 import 进内存"的插件才需要重启：新装（运行中才装的）插件、覆盖升级、
  改过 `main.py` 都会提示；纯设置改动/启停不需要重启。

---

## 6. 安全边界（重要）

- 功能插件**以主程序权限运行**，等价于"能改整个程序的代码"。只有管理员能导入/启用；
  管理页会明示权限清单，装之前请自己看一眼源码。
- 权限（`permissions`）**不是沙箱**，而是"契约 + 审查清单"：`ctx` 提供的敏感能力
  （读名单、读叫号记录、联网、改配置、TTS、桌面通知）调用时会检查声明，未声明直接抛
  `PluginPermissionError`，避免"偷偷用"；但插件理论上仍可以用 `import os` 绕过——这是
  Python 进程内插件的固有代价，不是 bug。
- 插件包导入做了这些校验：zip 大小/总量/文件数上限、路径穿越与符号链接、扩展名白名单
  （禁止 exe/dll/pyd/bat/ps1 等可执行二进制）、清单合法性、id 与目录一致、api/app 版本约束；
  落地先解压到临时目录再原子替换。
- 一个插件崩了不会拖垮整站：注册、钩子、定时任务、路由都各自 try/except，连续出错超过
  20 次会自动禁用并在管理页标红。
- 禁用 = 停止调用（钩子/卡片/按钮/定时任务/路由一律 404），**代码仍在内存里**；
  要彻底移除请卸载（删目录）。改代码后需要"重启软件"才对 `main.py` 生效。

---

## 7. 目录速查（内置插件）

| 目录 | 类型 | 是什么 |
|---|---|---|
| `office-light/` | 主题 | 晨白 · Office Light，浅色办公风 |
| `fur-restrained/` | 主题 | 夜绒 · Midnight Plush，深色玻璃 + 暖琥珀 |
| `fur-full/` | 主题 | 奶油兽人 · Cream Furry，奶油底 + 糖果渐变（带 JS 特效） |
| `poolside/` | 主题 | 泳池 · Poolside，深海蓝插画背景 |
| `nightpack/` | 主题 | 夜行 · Night Pack，夜景插画 + 琥珀暗色 |
| `bloomcat/` | 主题 | 花间 · Bloom Cat，明亮花猫插画背景 |
| `random-picker/` | 功能 | 🎲 随机点名：随机抽人、一轮不重复、可只抽今天没叫过的、可语音播报；主页卡片 + 独立页面 + 私有存储 |
| `call-stats/` | 功能 | 📊 叫号统计：今日/累计次数、按小时分布、学生排行、导出 CSV；主页卡片（用 `call.after` / `message.after` 钩子被动收集） |
| `quiet-hours/` | 功能 | 🤫 静默时段：在设定时间段里拦截叫号，支持跨天；`force=true` 时可按设置放行；`GET /x/quiet-hours/status` 查状态（`call.before` 否决的完整示例） |
| `countdown-card/` | 功能 | ⏳ 倒计时：主页大字卡片，显示距目标时间还有多久 |
| `coursetable/` | 功能 | 📅 课程表悬浮窗：主页卡片显示「本节剩余 / 课间倒计时」，插件页面看今日课表，一键拉起桌面悬浮窗（tkinter 子进程，不阻塞 Flask）；农历节气可关（`ui:inject` + 子进程的例子） |
| `webhook-notify/` | 功能 | 📮 叫号推送：把叫号结果 POST 到企业微信/钉钉/飞书机器人或任意 HTTP JSON 接口（`net` 权限示例） |

共 **6 个主题 + 6 个功能插件**。

另有 `catalog/` 目录，放**插件市场里的示例包**：既有源码目录
（`catalog/bell-schedule/` 作息时间表、`catalog/daily-quote/` 每日一句），也有打好的
`catalog/<id>-<version>.zip`——`2.0.0/plugins/catalog.json` 的市场条目指向的就是这些 zip。
源码目录比正常插件多了一层，**程序不会自动发现**；要装请走
「🧩 插件 → 插件市场 → 安装」，或自己把源码目录打成 zip 导入。

## 8. 相关文档

| 文档 | 给谁看 |
|---|---|
| [`PLUGIN-API.md`](../../PLUGIN-API.md) | 写插件的人：`ctx` 全部方法、钩子 payload、设置 schema、测试与发布 |
| [`PLUGINS.md`](../../PLUGINS.md) | 老师/管理员：怎么装、怎么开、权限是什么意思、出问题怎么查 |
| `2.0.0/theme.py` 顶部 docstring | 主题机制的源码级说明 |
| `2.0.0/plugin_system.py` 顶部 docstring | 功能插件机制的源码级说明 |
