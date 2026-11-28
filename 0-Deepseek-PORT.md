# 上游更新分析 & 本地改造移植报告

- 上游仓库：`github-xiaoli/class-call-system`（本次 `git clone` 到 `D:\0DeepSeekAI\.001`）
- 对比区间：`044f629`（2026-11-19 21:43，即本地 `.000` 导入的基线）→ `7f02fe1`（2026-11-26 21:22，**2.0.36**）
- 规模：**105 个文件，+17,929 / −816**；其中 `2.0.0/` 代码 **74 个文件，+13,036 / −788**
- 本次分支：`local-port`（在 2.0.36 上重放我们的东西）

---

## 一、上游这 8 天做了什么

### 1. 公网访问：从"自己搭隧道"变成"内置微软 Dev Tunnels"

| 新文件 | 行数 | 作用 |
|---|---|---|
| `tunnel.py` | 654 | 命名隧道管理：固定 URL、30 天有效期 + 自动续期；devtunnel.exe 必须装 ASCII 路径（中文路径直接崩） |
| `autologin.py` | 348 | GitHub 设备码登录全程自动化（踩了 4 个页面坑，注释里写得很细） |
| `edge_cdp.py` | 470 | 用 Edge 的 CDP 驱动浏览器填表/点按钮，零第三方依赖（不用 Selenium） |
| `creds.py` | 302 | 教室端每天拉一次加密令牌（AES-256-GCM + 激活码派生密钥），免去每台机都登录 |
| `security.py`（改） | +48 | **公网口（默认 9444）独立闸门**：这个端口上永远不算本机、必须登录；只信任回环代理头 |

配套配置：`public_enabled` / `public_port` / `tunnel_id` / `tunnel_*` / `creds_*` 等 17 个键。

### 2. 弱网画质：自适应码率

| 新文件 | 行数 | 作用 |
|---|---|---|
| `abr.py` | 704 | 按客户端回执算 RTT/排队延迟/有效吞吐，分别调帧率和质量；延迟预算（监控 5s / 远控 0.5s） |

配套配置：`abr_enabled` / `video_window` / `monitor_audio_rate` / `latency_budget_*`。

### 3. 网络与运维

| 新文件 | 行数 | 作用 |
|---|---|---|
| `netif.py` | 330 | 用 `GetAdaptersAddresses` 替换 PowerShell 枚举网卡（教室内常被组策略限制 PowerShell，一失败就把虚拟网卡也广播出去） |
| `runlog.py` | 273 | 运行日志环形缓冲 + 文件，新增 `/logs` 页面可实时看/导出 |
| — | — | 新增 `/plain` `/ping` `/cert` `/cert.crt` `/cert.mobileconfig` `/manual` 等排障页 |

### 4. 设置页整体重构

原来的"一个设置弹窗"拆成了独立子页：`/settings/network`、`/settings/control`、`/settings/personal`、`/settings/tunnel`，配套 `settings.js`、`shell.js`、`_shell.html`、`roster.html`、`logs.html`。每页自带内联 CSS。

### 5. 安全策略变化（重要）

- **不再内置 `OYCOMO/OYCOMO` 管理员**：`accounts.init_db()` 不再播种默认账号，首启由向导/本机管理页建号（注释写明"公网暴露等于公开管理员"）。
- 本机免登录改为取 `accounts.first_admin()`。
- 公网口与局域网口两套判定，公网口一律要求登录。

### 6. 版本

`2.0.30`（mDNS 重写 / 日志 / 证书页）→ `2.0.31`（说明书随代码）→ `2.0.34`（延迟预算）→ `2.0.35`（画质优先修复）→ `2.0.36`（自动登录 + 隧道命名 + 向导修复）。

---

## 二、我们原来的东西：哪些已经被上游吸收了

> 结论：**安全/账号这套基本已经在上游了**，不需要再移植一遍。

| 我们的改造 | 上游现状 | 处理 |
|---|---|---|
| `accounts.py`（SQLite 账号/会话/审计 + scrypt） | 已在内核里，且扩到 739 行（多了 first_admin/validate_password 等） | 不移植 |
| `login.py`（会话 Cookie、固定口令重置、改密闸门） | 已在内核里，扩到 578 行 | 不移植 |
| `security.py`（强制 HTTPS、CSP/HSTS、限速、受信代理、`local_auto_login`） | 已在内核里，扩到 666 行（+ 公网口） | 不移植 |
| `fsapi` 的 `data/` 读写封禁（`_is_secret`/`_path_parts`） | **已在内核里**（第 47/57/71/111/268 行） | 不移植 |
| `trusted_proxies` / `api_rate_limit` / `call_min_interval` / `local_auto_login` | 都已是上游配置项 | 不移植 |
| `require_https` / `http_bind` / `secure_port_force` 三个键 | 上游重构后没有对应位置（用"公网口 + 强制登录"替代） | 不移植（记录在此） |

---

## 三、本次真正移植的内容

| 项 | 文件 | 说明 |
|---|---|---|
| **主题插件系统** | `2.0.0/theme.py`（340 行） | 原样移植；只依赖 flask + auth/login/accounts，无循环导入 |
| **6 套主题** | `2.0.0/plugins/`（office-light / fur-restrained / fur-full / poolside / nightpack / bloomcat + README） | 原样移植；每套额外补了「新版设置页外壳」样式（`.sub-top` / `.set-group` / `.sub-save` / `.drawer-*` / `.app-item`） |
| **app.py 接线** | 5 处 | `import theme`、注册蓝图、`_PUBLIC_PREFIXES` / 公网口白名单 / `WIZARD_EXEMPT` 加 `/theme/`、`DEFAULT_CONFIG["theme"]`、`theme.init()`、`_apply_theme` after_request |
| **设置页 UI** | `templates/settings_personal.html` + `static/settings.js` | 「界面主题」区块：卡片式选择 + 导入 zip + 删除自定义主题（内联 CSS 与页面风格一致） |
| **课程表悬浮窗** | `2.0.0/coursetable.py`（v1.1.0）+ `.bat` + `COURSETABLE.md` + `screenshots/` | 独立模块，零改动可用（配色会自动跟随 `theme`） |
| **start.bat 修复** | 根目录 `start.bat` | 三级查找 `<版本>/app.py` → 根 `app.py` → 任意 `*\app.py`；Python 优先级 `python\` → `.venv\` → PATH |
| **功能插件系统** | `2.0.0/plugin_system.py` + `plugins/`（5 内置 + `catalog/` 市场） + `templates/plugins*.html` + `static/plugsys.*` + `static/plugins-page.js` | 与 `.000` 同一份实现；`app.py` 只做 10 处接线（见下） |
| **测试** | `tests/test_theme.py`（41 例）、`tests/test_coursetable.py`（43 例）、`tests/test_plugins.py`（77 例） | 适配了上游"无内置管理员"：测试自己建 `theme_admin` / `first_admin()` |

**没有移植**：旧 fork 里 `index.html` 的设置弹窗（上游已改子页）、其余 9 个测试文件（针对旧结构，上游用 `build/qa_*.py` 覆盖同类行为）。

---

### 3.1 功能插件系统在上游版上的接线（9 处）

| 位置 | 改了什么 |
|---|---|
| 导入区 | `import plugin_system` |
| 蓝图 | `app.register_blueprint(plugin_system.plugin_bp)` |
| `_SECURE_PAGES` | 加入 `/plugins`（远程访问强制 HTTPS，和 `/admin` 一致） |
| `log_call()` 之后 | `_plugin_notify()` + `plugin_system.init(...)`（把配置/名单/记录/TTS/通知/审计注入插件系统） |
| `/api/call` | 叫号前 `dispatch("call.before")`（可拦截为 403），成功后 `dispatch("call.after")` |
| `/api/message` | 发出后 `dispatch("message.after")` |
| `/api/roster*` 与 `/api/csv/import` | 增/改/删/清空/导入后 `dispatch("roster.changed")` |
| `/api/settings` | 保存后 `dispatch("config.changed")`；`main()` 的 `finally` 里 `plugin_system.shutdown()` |
| 模块末尾 / 前端 | `plugin_system.bootstrap(app)`；`index.html` 加 `#plugin-widgets`；`app.js` 处理 `403 blocked` 时确认后 `force` 重试 |
| `settings_personal.html` | 新增「功能插件」区块：管理员显示「🧩 打开插件管理」入口（非管理员只显示说明） |

**实机验收（上游 2.0.36，端口 8100，启用 bloomcat 主题）**

| 页面 | 结果 |
|---|---|
| `/plugins` | 5 个内置插件卡片（含权限徽章、启停开关、设置/日志/详情）、市场 2 个条目、导入区 |
| `/` | 顶栏出现「随机点名 / 叫号统计 / 🧩 插件」；主界面底部三张卡片（倒计时 / 随机点名 / 今日叫号） |
| `/x/random-picker/` | 抽选、记录列表、重置均正常 |
| `/x/call-stats/` | 今日/累计计数、按小时柱状图、排行榜、CSV 导出 |
| `/settings/personal` | 新增「功能插件」区块：管理员看到「🧩 打开插件管理」，老师看到说明文案 |

**过程中修的一个上游差异**：上游的深色/背景图主题会把 `.panel`、`.hint`、`code`、`.btn` 设成
半透明或浅色，插件管理页因此几乎不可读。已把 `/plugins` 固定成**不跟随主题的中性浅色皮肤**
（显式背景/文字/按钮颜色 + 系统字体栈），主界面卡片仍然跟随主题。

**老师权限矩阵（`theme_teacher` 账号，`local_auto_login=false` 下实测）**

| 请求 | 结果 |
|---|---|
| `GET /plugins` | 403（中文 403 页） |
| `GET /api/plugins/list` | 403 JSON |
| `POST /api/plugins/toggle` | 403 JSON |
| `GET /api/plugins/nav` | 200（`is_admin: false`，只返回非管理员按钮） |
| `GET /x/random-picker/`、`/x/call-stats/` | 200（`access: "user"`，老师可用） |

实测（`Flask.test_client` + 本机自动登录 + `wizard_done=true`）：

| 请求 | 结果 |
|---|---|
| `GET /plugins` | 200，含 `pl-initial`、`plugsys.js`、插件市场区块 |
| `GET /api/plugins/list` | 200，5 个插件 |
| `GET /api/plugins/widgets?page=index` | 200，3 张卡片 |
| `GET /x/random-picker/` | 200 |
| `GET /x/random-picker/state` | 200 |
| `GET /` | 200，顶栏出现「随机点名 / 叫号统计」 |

---

### 3.2 图标（v1 鲸 + 信号弧）

`2.0.0/static/icon.svg` / `icon.png`（192）/ `icon-512.png` / `favicon.ico`（16–256 多尺寸）
已替换为 `icon-proposals/v1-whale-signal-arc`（在 `.000` 里设计方案，两边同步应用）；
并删掉 `data/icon.ico` 让 `desktop.py` 从新 `icon.png` 重新生成托盘图标。
安装器与桌面快捷方式引用的是 `data/icon.ico`，因此首次启动后自动跟着换。

### 3.3 OTA 升级演练（版本目录切换，不联网）

| 步骤 | 结果 |
|---|---|
| `version.json` 改 `2.0.37-sim` + 复制一份 `2.0.37-sim/` | `start.bat check` 指向新目录 |
| 新目录启动（共享 `data/`） | 6 插件全加载；内置来自新目录、市场插件仍来自 `data/plugins`；设置/开关保留；插件页面 200 |
| 切回 `2.0.36`、删模拟目录 | `start.bat check` 回到 `2.0.0\app.py` |

### 3.4 合并上游 2.0.37（2026-11-28）

| 项 | 内容 |
|---|---|
| 基点 | `7f02fe1`（2.0.36 初版，11-26）→ `origin/main = e1be16a`（2.0.37 + 门户迭代，11-28） |
| 差距 | 10 个提交 / 40 个文件 / +4294 −617 |
| 上游新东西 | `portal/`（Cloudflare Worker + D1 + Pages PWA）、`webrtc.py` 同级的 `webrpc.py`、`portal_client.py`；云端 P2P 门户、机器管理、多老师并发/信令保活、旧实例接管、`/logout`、全局 error.log |
| 冲突 | 6 个：`app.py`、`static/app.js`、`static/settings.js`、`templates/index.html`、`templates/settings_personal.html`、`version.json` |
| 解法 | **以上游为底**（`git checkout --theirs`），再用脚本把我们的改动逐块贴回去（27 处），全部用 LF 写出（之前我们的文件是 CRLF，才导致整文件冲突） |
| 回滚点 | 分支 `local-port-before-2.0.37` / tag `backup-before-2.0.37`（= `dd53048`） |

**合并时被测试抓出来的两个漏点**（重要，说明"接线清单"要跟着主线走）：

1. `_apply_theme` 这个 `after_request` 钩子忘了贴 → 主题 CSS 完全不注入；
   测试 `test_page_is_themed_when_active` 立刻失败。
2. `/theme/` 没加进 `_PUBLIC_PREFIXES` 与 `WIZARD_EXEMPT` → 未登录时 `/theme/xxx.css` 被 302 到登录页；
   测试 `test_theme_css_is_public_without_login` 抓出来。

**为新 UI 做的两处适配**：

- 2.0.37 把主界面导航改成了**左侧应用抽屉**（`#app-drawer .drawer-list`），顶栏只剩账号/全屏。
  插件按钮改为插进抽屉（`plugsys.js`）：抽屉存在就用抽屉，老版本（`.000`）自动回退到顶栏按钮。
  之前插顶栏时"作息"按钮会被右边裁掉。
- 上游深色/背景图主题下，统计卡片的浅色块 + 白色标签看不见 → `call-stats` 的标签颜色写死。
- 上游应用抽屉在深色主题下是「半透明深色 + 白字」，叠在浅色面板上就看不见 → **保留半透明外观**，由 `plugsys.js` 按抽屉底色亮度加 `.pls-dark`，只在该状态下换文字颜色：地址值用浅蓝 `#9cc5ff`、悬停项用浅粉 `#ffc2d8`、高亮项用深蓝（上游浅色底）；浅色主题完全不变；
  同时给 `plugsys.css/js` 的注入链接加了 `?v=<mtime>`，改完 CSS 用户刷新即生效（不用清缓存）。

**验收**

| 项 | 结果 |
|---|---|
| 测试 | `test_theme + test_coursetable + test_plugins` → **166 例 OK** |
| 页面 | `/`、`/plugins`、`/settings/personal`、`/settings/tunnel`、`/x/random-picker/`、`/x/call-stats/`、`/api/portal/status` 全部 200 |
| 主题 | 首页注入 `data-theme="poolside"` ✅ |
| 插件 | `app_version=2.0.37`，6 个插件（4 启用）全部加载，0 错误 |
| 抽屉 | 无头浏览器 dump-dom 确认 4 个插件条目（随机点名 / 叫号统计 / 作息 / 🧩 插件）已插入 |
| 截图 | `screenshots/plugin-admin.png`、`plugin-widgets.png`、`plugin-settings-entry.png`、`plugin-random-picker.png` 已更新为 2.0.37 |

---

## 四、验证

```
cd .001\tests
..\..\.000\.venv\Scripts\python.exe -m unittest test_theme test_coursetable test_plugins
→ Ran 161 tests ... OK
```

冒烟（Flask test client，本机、已建管理员、主题=poolside）：

| 请求 | 结果 |
|---|---|
| `POST /api/theme/select {"id":"poolside"}` | 200 |
| `GET /` | 200，含 `data-theme="poolside"` + `/theme/poolside.css` |
| `GET /settings/personal` | 200，同样注入（新设置页也能换肤） |
| `GET /login` | 200，同样注入（登录页匿名可见） |
| `GET /theme/poolside.css` | 200 `text/css` |
| `GET /api/theme/list` | 200 |

---

## 五、怎么用

```bat
cd D:\0DeepSeekAI\.001
start.bat                     :: 启动（已含修复）
:: 浏览器打开 http://127.0.0.1:8000/settings/personal → 最下面「界面主题」
2.0.0\coursetable.bat         :: 课程表悬浮窗（可选）
```

主题包导入标准见 `2.0.0/plugins/README.md`（schema 1 / 扩展名白名单 / 限额 / 9 条安全校验）。

---

## 六、后续可选

1. 把「界面主题」也放进 `/settings/control`（给老师用的那一页），目前只在「个性化」；
2. 上游新增了 `/settings/tunnel`，可考虑给主题页加一个"跟随公网/局域网分别记一套主题"的开关；
3. 上游的 `runlog` 已能记日志，主题切换/导入动作目前只进 SQLite 审计表，可再写一条 runlog。
