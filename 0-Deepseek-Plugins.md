# 功能插件系统（`2.0.37` 版说明书）

> 从 `.000`（2.0.29 时代的分支）搬到上游 **2.0.37** 后的插件说明。代码完全同源
> （`2.0.0/plugin_system.py` 2606 行），差异只在"接到主程序哪几行"和"主题更花哨时
> 管理页怎么保证可读"。安装/使用细节见 [PLUGINS.md](PLUGINS.md)，开发 API 见
> [PLUGIN-API.md](PLUGIN-API.md)，目录与打包标准见 [2.0.0/plugins/README.md](2.0.0/plugins/README.md)。

## 一、它是什么

主题插件只换皮，**功能插件给程序加东西**：页面、接口、主页卡片、顶栏按钮、定时任务，
以及挂在"叫号前 / 叫号后 / 名单变化 / 设置变化"上的钩子。

| 项 | 说明 |
|---|---|
| 插件形态 | `plugin.json`（清单）+ `main.py`（导出 `register(ctx)`）+ 可选 `templates/`、`static/` |
| 存放位置 | 内置：`2.0.0/plugins/<id>/`；用户/市场：`data/plugins/<id>/`（OTA 不删） |
| 私有数据 | `data/plugin_data/<id>/`（`settings.json` / `store.json` / `plugin.log`） |
| 启用状态 | `data/plugins_state.json` |
| 生命周期 | **启动时全量 import + 启用状态做运行时开关**：禁用 = 钩子不调、卡片/按钮不显示、定时任务不跑、`/x/<id>/` 404；开关即时生效，改 `main.py` 才需要重启 |
| 权限 | 10 种：`roster:read/write`、`calls:read/veto`、`tts:speak`、`notify`、`net`、`config:read/write`、`ui:inject`。`ctx` 的敏感方法调用时检查，缺权限抛 `PluginPermissionError`；`call.before` 钩子额外强制要求 `calls:veto` |
| 事件 | 7 个：`app.ready`、`call.before`（可改备注、可 `{"cancel": true}` 拦截）、`call.after`、`message.after`、`roster.changed`、`config.changed`、`shutdown` |
| 界面扩展 | `ctx.nav()` 顶栏按钮、`ctx.widget()` 主页卡片（`when=` 让设置即时生效）、`ctx.blueprint()` 挂在 `/x/<id>/`、`ctx.style()/script()` 全局资源、`ctx.render()` 自带 Jinja 模板 |
| 安装安全 | 管理页上传 zip：限 16 MB / 500 文件 / 解压 64 MB；拒绝路径穿越、符号链接、隐藏文件、`exe/dll/pyd/bat/ps1…`；先解压到临时目录再原子替换 |
| 稳定性 | 注册/钩子/定时任务/卡片渲染各自 try/except；连续出错 20 次自动禁用；加载失败不影响主程序启动 |

## 二、管理页 `/plugins`

只对管理员开放（老师访问得到中文 403 页）：

- 插件卡片：图标、名称、版本、作者、来源（内置/用户/市场）、权限徽章、启停开关；
- 每张卡片：[设置]（按清单 schema 自动生成表单）、[日志]（最近 400 行）、[详情]（目录/权限/钩子/依赖）、[卸载]（内置插件不可卸）；
- 导入区：上传 `.zip` + "覆盖同名插件"；
- **插件市场**：本地 `2.0.0/plugins/catalog.json` + **可选远程注册表**（下方输入框，管理员保存后立刻合并拉取，条目带 `sha256` 校验）；
- 有插件"改了代码/运行中新装"时，顶部出现「🔄 重启软件（有 N 个插件待生效）」；
- 插件自己的导航按钮：2.0.37 起主界面是左侧「应用抽屉」，插件按钮**排在抽屉里**（随机点名 / 叫号统计 / 作息 / 🧩 插件），
  不再往顶栏塞（顶栏已被上游的账号/全屏按钮占满，塞进去会被裁掉）。
- 抽屉里的**高亮项 / 悬停项**原本是「浅色底 + 主题给的白色文字」，深色主题下等于白底白字；
  已在 `static/plugsys.css` 里把这两个状态的前景色改成深色（蓝 / 近黑），正常项仍跟随主题。

> 与 `.000` 的一个差异：上游主题可能是深色/半透明/带背景图，`/plugins` 会变得不可读。
> 所以这一页**固定成中性浅色皮肤**（显式背景、文字、按钮色 + 系统字体栈），不跟随主题；
> 主界面卡片仍然跟随主题。

## 三、装在盒子里的插件

| 插件 | 来源 | 作用 | 权限 |
|---|---|---|---|
| `random-picker` 随机点名 | 内置 | 抽人回答：一轮不重复、可只抽今天没叫过的、可语音播报 | roster:read / calls:read / tts:speak / ui:inject |
| `call-stats` 叫号统计 | 内置 | 今日/累计次数、按小时分布、排行、CSV 导出、主页卡片 | calls:read / ui:inject |
| `webhook-notify` 叫号推送 | 内置 | 推送到企业微信/钉钉/飞书/自定义 JSON，带测试按钮与最近 20 条记录 | net / ui:inject |
| `quiet-hours` 静默时段 | 内置 | 指定时段拦截叫号（支持跨天、多段），`force=true` 可强行叫号 | calls:veto |
| `countdown-card` 倒计时 | 内置 | 主页大字倒计时（考试/放假） | ui:inject |
| `bell-schedule` 作息时间表 | 市场 | 一行配置出整张作息表 + "第 N 节 · 距下课 xx 分钟"卡片 | ui:inject |
| `daily-quote` 每日一句 | 市场 | 按日期确定性取一句语录 | ui:inject |

## 四、接到 2.0.37 的哪几处（12 处）

| 位置 | 改了什么 |
|---|---|
| 导入区 | `import plugin_system` |
| 蓝图 | `app.register_blueprint(plugin_system.plugin_bp)` |
| `_SECURE_PAGES` | 加入 `/plugins`（远程访问强制 HTTPS，与 `/admin` 同级） |
| `_PUBLIC_PREFIXES` / `WIZARD_EXEMPT` | 加入 `/theme/`（登录页/向导页也要能加载主题皮肤） |
| `after_request` | `_apply_theme`：把主题 CSS/JS 注入 HTML（2.0.37 合并时最容易漏的一处） |
| `DEFAULT_CONFIG` | 新增 `"plugin_registry_url": ""`（可选远程市场注册表） |
| `log_call()` 之后 | `_plugin_notify()` + `plugin_system.init(...)`（配置/名单/记录/TTS/通知/审计） |
| `/api/call` | 叫号前 `dispatch("call.before")`（可拦截 403），成功后 `dispatch("call.after")` |
| `/api/message` | 发出后 `dispatch("message.after")` |
| 名条 4 个接口 + CSV 导入 | `dispatch("roster.changed")` |
| `/api/settings` + `main()` 的 `finally` | `dispatch("config.changed")` / `plugin_system.shutdown()` |
| 模块末尾 + 前端 3 个文件 | `plugin_system.bootstrap(app)`；`index.html` 加 `#plugin-widgets`；`app.js` 处理 `403 blocked`；`settings_personal.html` 加「功能插件」入口 |

## 五、实测记录（2026-11-28）

**页面**：`/plugins` 5 内置 + 市场 2 条目；`/` 顶栏 2 个插件按钮 + 3 张卡片；`/x/random-picker/`
抽选/记录/重置；`/x/call-stats/` 计数/柱状图/排行/CSV；`/settings/personal` 插件入口区块。

**老师权限矩阵**（`theme_teacher`，`local_auto_login=false`）：

| 请求 | 结果 |
|---|---|
| `GET /plugins`、`/api/plugins/list`、`POST /api/plugins/toggle`、`POST /api/plugins/registry` | 403 |
| `GET /api/plugins/nav` | 200（`is_admin:false`） |
| `GET /x/random-picker/`、`/x/call-stats/` | 200（`access:"user"`） |

**市场装卸**：`daily-quote` 安装 → 卡片出现（默认禁用）→ 卸载 → 插件消失；`bell-schedule` 保持安装。

**远程注册表**：`GET /api/plugins/registry` 返回空；`POST` 合法 URL 写入配置并立刻刷新市场；
`ftp://`、`example.com/x.json`、`javascript:` 一律 400；清空后回到"只用本地"。

**OTA 升级演练（不联网，模拟版本目录切换）**：

| 步骤 | 结果 |
|---|---|
| 1. 记录状态：5 内置 + 1 市场（`data/plugins/bell-schedule`），`countdown-card` 设置 `target=2027-01-15` | — |
| 2. `version.json` 改成 `2.0.37-sim`，并复制一份 `2.0.37-sim/` 作为"新版本目录" | `start.bat check` → `app.py : ...\2.0.37-sim\app.py` ✅ |
| 3. 用新版本目录启动（同一个 `data/`） | 6 个插件全部加载 ✅ 内置插件来源变成 `2.0.37-sim/plugins/*` ✅ 市场插件仍在 `data/plugins/bell-schedule` ✅ 设置/开关状态全部保留 ✅ `/x/bell-schedule/`、`/x/random-picker/` 均 200 ✅ |
| 4. 切回 `version.json=2.0.36`、删模拟目录 | `start.bat check` → 回到 `2.0.0\app.py` ✅ |

> 2.0.37 合并后同样的演练在 `2.0.37` 上复测通过（见 `0-Deepseek-PORT.md` §3.4）。

**结论**："内置插件随版本目录走、用户插件与插件数据留在 `data/`"这条 OTA 路径成立；
升级不会丢 `data/plugins/<id>/`、`data/plugin_data/<id>/`、`data/plugins_state.json`。

## 六、与 `.000` 的关系

- 两边 `plugin_system.py`、5 个内置插件、测试、`PLUGINS.md` / `PLUGIN-API.md` **逐字节相同**；
- 只有"接线"按各自 `app.py` 的结构贴：`.000` 的设置是 `index.html` 里的弹窗，`.001` 是
  `settings_*.html` 子页（多了一个入口区块）；
- 图标（v1 鲸 + 信号弧）已同时应用到两边 `2.0.0/static/`，并删掉 `data/icon.ico` 让托盘图标重新生成。
