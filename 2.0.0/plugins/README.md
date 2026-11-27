# 主题插件目录

这里放**随程序发布的内置主题**。你自己装的主题请放到程序根目录的
`data/plugins/<id>/`（同样格式，同 id 会覆盖内置版本，且不会被 OTA 更新覆盖）。

一个主题就是一个目录：

```
plugins/
└─ 我的主题/
   ├─ plugin.json      必需：清单
   ├─ theme.css        必需：样式
   ├─ theme.js         可选：装饰脚本（清单里写 "js": "theme.js"）
   └─ 其他图片/字体     可选：经 /theme/<id>/<文件名> 访问
```

## plugin.json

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
| `css` | 否 | 缺省 `theme.css`；文件不存在则整个插件被跳过 |
| `js` | 否 | 文件不存在时忽略 JS，CSS 照常生效 |
| `preview` | 否 | 设置页四个色块，只接受 `#rgb`/`#rrggbb`/`#rrggbbaa`，其他值会被丢掉 |
| `order` | 否 | 排序，小的在前，缺省 100 |

目录名就是插件 id：**只能是小写字母、数字、`-`、`_`**，2–32 个字符。

## 主题怎么生效

程序会在每个 HTML 页面的 `</head>` 前插入：

```html
<link rel="stylesheet" href="/theme/<id>.css?v=<css 的 mtime>">
<script src="/theme/<id>/theme.js?v=<mtime>" defer></script>
```

并给 `<html>` 加上 `data-theme="<id>"`。所以**样式请写在这个前缀下面**，
这样卸载主题时不会残留、多主题之间也不会互相污染：

```css
html[data-theme="我的主题"] body { background: #fff; }
```

`/theme/` 与 `/static/` 一样是匿名的：登录页、首次设置向导都能用到皮肤。

## 几条约束

* **不会有 Python 执行**：主题只有静态文件，服务端不会 import 插件目录里的代码。
* **走 CSP**：`script-src 'self'`，所以 JS 必须是插件目录里的独立文件，不能内联。
* **同源信任**：主题 JS 和站点同源，等于管理员级权限；装别人给的主题前先看一眼源码。
* **切换需要管理员**：设置页里点选，写入 `data/config.json` 的 `theme` 字段，并记审计。
* 卸载 = 删目录；如果当前主题被删掉，程序会自动退回原生样式（不会白屏）。

## 现有的两套（示例）

| id | 名字 | 风格 |
|---|---|---|
| `office-light` | 晨白 · Office Light | 浅色办公风：白卡片 + 浅灰蓝底 + 单一蓝色主色，无纹理；正式场合/投影首选 |
| `fur-restrained` | 夜绒 · Midnight Plush | 深色玻璃 + 暖琥珀 + 少量爪印点缀，夜间耐看 |
| `fur-full` | 奶油兽人 · Cream Furry | 奶油底 + 糖果渐变 + 看板猫，点按钮溅爪印 |

抄一份改颜色是最快的上手方式。

---

# 主题包标准（Theme Package Standard v1）

外部主题以 **一个 zip 文件** 交付，程序在「设置 → 界面主题 → 导入主题包」里校验并安装。
这份标准同时是"能不能装"的判据：不满足的文件会被**整包拒绝**（不会装一半）。

## 1. 包的形状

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

## 2. plugin.json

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
| `preview` | 否 | 四个色块，只接受 `#rgb` / `#rrggbb` / `#rrggbbaa`，非法值被丢弃 |
| `order` | 否 | 整数，越小越靠前，缺省 100 |

## 3. 允许的文件类型

```
.css .js .map .json .md .txt
.png .jpg .jpeg .gif .webp .svg .ico
.woff .woff2 .ttf .otf
```

其余扩展名（`.exe` `.bat` `.py` `.dll` `.html`…）出现即整包拒绝。

## 4. 硬性限额

| 项 | 上限 |
|---|---|
| 上传 zip | 8 MB |
| 解压后总量 | 32 MB |
| 文件数量 | 300 个 |
| 单个文件 | 8 MB |
| `plugin.json` | 64 KB |

## 5. 安全校验（服务端逐条执行）

| 检查 | 不通过时 |
|---|---|
| 是合法 zip | 拒绝 |
| 无绝对路径（`/x`、`C:\x`） | 拒绝 |
| 无 `..` 路径段 | 拒绝 |
| 无隐藏文件/目录（`.` 开头） | 拒绝 |
| 无 `: * ? " < > \|` 等非法字符 | 拒绝 |
| 无符号链接 | 拒绝 |
| 扩展名在白名单 | 拒绝 |
| `plugin.json` 为 UTF-8 JSON 对象 | 拒绝 |
| `schema ≤ 1`、id 合法、css 存在 | 拒绝 |
| 目标 id 已存在 | 拒绝，除非勾选"覆盖同名主题" |

安装流程：先解压到 `data/plugins/.import-<随机>/`，全部校验通过后**原子替换**到
`data/plugins/<id>/`；中途失败不会留下半个主题。

## 6. 运行规则（装好之后）

- 程序在每个 HTML 页面的 `</head>` 前插入 `<link href="/theme/<id>.css?v=<mtime>">`（有 js 再加 `<script defer>`），
  并给 `<html>` 加 `data-theme="<id>"`。**样式必须写在这个前缀下**。
- 主题里的 Python **不会被执行**；JS 走站点 CSP（`script-src 'self'`，不能内联）。
- 主题 JS 与站点同源 = 管理员级权限，因此**导入/删除仅限管理员**，普通登录用户只能切换已有主题。
- 卸载：设置页删除，或直接删 `data/plugins/<id>/`。当前主题被删会自动退回原生样式。

## 7. 建议

- 自测：切换后把 `/`、`/login`、`/admin`、`/files` 各看一遍（这四页的组件最全）。
- 深色主题记得同时覆盖 `.login-body`（登录页）与 `.modal`（弹窗）。
- 分发时请保留 `license` 字段；主题是独立作品，许可自选，但**不能改变主程序的 GPL 义务**。

