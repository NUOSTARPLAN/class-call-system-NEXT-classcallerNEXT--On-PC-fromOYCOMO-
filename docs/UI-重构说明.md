# CCS V3.0.01 · UI 组件化重构说明（方案 B）

- 项目：班级叫号器（CCS）
- 版本：**V3.0.01（本地开发版，未发布、未推送、未重打安装包）**
- 日期：2026-12-18
- 范围：设计系统 + 模板组件化迁移 + 统一抽屉 + 6 套主题 token 化 + 对比度/响应式审计 + 回归测试
- 结论：**7 个主题、桌面 18 个页面、3 主题 × 10 档宽度 × 2 页的响应式矩阵全部通过；对比度审计 0 不达标；unittest 326 项通过。** 另有一组"所有页面 × 小屏"的加测 **18 页 × 7 档 = 126 张**也已全量通过（0 横向溢出，见 §6.4）。

> **后续变更（2026-12-19）**：按要求已删除内置主题 **fur-full（奶油兽人 · Cream Furry）**，现内置主题为 5 套（office-light / nightpack / poolside / bloomcat / fur-restrained）。本文中涉及 fur-full 的表格行、7 主题统计与截图均为重构当时的历史记录，保留用于追溯，不代表当前内置主题清单。

---

## 1. 设计系统（2.0.0/static/css/）

```
static/css/
  tokens.css      设计令牌（唯一配色来源；旧 10 个核心 token 全部保留）
  base.css        reset / 字体 / focus-visible / 滚动条 / 文件选择器 / 减少动效 / 触屏基础
  components.css  按钮、面板/卡片、badge、弹窗、表单、toast、进度、表格、mini 按钮…
  layout.css      顶栏、品牌区、page-wrap/wrap、统一左侧抽屉、边缘把手、响应式断点
  pages/          13 个页面级样式：index, login, plugins, roster, settings, files, account,
                  admin, monitor-remote, update, logs, entry（cert/activate/pair 共用）
```

三层层级：**tokens（值）→ base/components/layout（跨页零件）→ pages（仅页面特有布局）**。
`base/components/layout` 已由测试约束为**零裸 hex 颜色**（只用 `var(--…)`）；主题只需改 token + 自己的装饰 chrome。

### 1.1 令牌分组（tokens.css，205 行）

- 核心色板（旧名不变）：`--primary / --primary-dark / --danger / --bg / --card / --text / --muted / --border / --radius / --shadow`
- 文字语义：`--on-primary / --text-strong / --text-2 / --text-3 / --placeholder / --link`
- 面与线：`--surface-2 / --surface-3 / --surface-3-hover / --input-bg / --input-border / --table-head-bg / --code-bg / --modal-bg / --card-inset / --selection-bg / --overlay`
- 状态：`--success-* / --warn-* / --danger-* / --primary-soft*`（soft 底 + text 字 + border 边，三件套成对使用）
- 主题 chrome：`--topbar-* / --drawer-* / --edge-tab-* / --entry-gradient / --brand-icon-bg / --login-*`
- 其他：字号/间距/圆角 `--r-*`/阴影/层级 `--z-*`/动效/素材黑边等

**v3 对比度调整的默认 token**：`--muted #64748b → #5c6c82`（原在 `--bg #f1f5f9` 上仅 4.34）；`--drawer-muted #8b96ad → var(--muted)`（原白底仅 2.97）；`--primary-ring` 改为 `#2563eb`；ghost 按钮增加浅色面覆盖。

### 1.2 复用零件

`.btn / .btn.primary / .btn.danger / .btn.ghost / .btn.small / .btn.big / .btn.icon-only`、`.panel / .card`、`.badge` 系列、`.modal-mask / .modal`、表单（input/select/textarea/checkbox/unit/form-grid/.card>label）、`.toast`、`.msg`、进度条、`.table-wrap / table`、`.hidden-input` 等。

### 1.3 Jinja 组件（2.0.0/templates/）

| 文件 | 作用 |
|---|---|
| `_assets.html` | 统一引入 tokens/base/components/layout 四件套（`?v=3.0.01`） |
| `_icons.html` | SVG 图标精灵（沿用） |
| `_drawer.html` | **唯一的左侧抽屉**（遮罩、面板、关闭按钮、应用列表、边缘热区/把手）；`drawer_mode='index'` 时多出首页的"外网地址 / 局域网 / 老师名称" |
| `_shell.html` | 子页通用壳：`_icons` + `_drawer` + `shell.js?…`（**defer**，等 DOM 存在再执行） |
| `_shell_legacy.html` | 旧壳备份，仅历史回退用（当前无页面 include） |

---

## 2. 模板逐页迁移

**21 个业务模板已迁移**（都 include `_assets.html`、无内联 `<style>`）：

`index`、`login`、`plugins`、`roster`、`settings`（总设置）、`settings_personal`、`settings_network`、`settings_control`、`settings_tunnel`、`account`、`admin`、`files`、`monitor`、`remote`、`update`、`password`、`plugins_denied`、`logs`、`cert`、`activate`、`pair`

- 有顶栏的页面都有左上角抽屉开关 `#btn-apps`。
- 使用 `_shell.html` 的页面：roster/account/admin/files/monitor/remote/update/password/plugins/plugins_denied/logs 等；index 与设置 5 页自己 include `_drawer.html` + 底部 `shell.js`。已去掉与 `_shell.html` 重复的 `_icons.html` include。
- `logs` 独立暗色皮肤变量改私有前缀 `--logs-*`，不再撞通用 token；`plugsys` 里旧的 `pls-dark` / `markDrawerTheme` 主题 hack 已删除，插件页跟随主题。
- 入口页 `cert` / `activate` / `pair` 的内联样式归并到 `pages/entry.css`（token 驱动；深色主题可读）。

**有意保留的独立页面（不是"漏迁"）**：

- `help.html`：A4 打印版教师手册（自带纸张/封面/目录/分页 `@page` 排版，自带 `.help-top` 返回条与纸张配色），不套应用外壳。v3 只做了两处：版本号引用改 3.0.01；新增 `@media screen and (max-width:640px)`，手机上宽表格改为自身内部横向滚动、图宽 100%，**打印与桌面样式完全不变**。
- `wizard.html`：首次设置向导（一次性"森林场景"画布动画 + 独立 `wizard.css`，仅 `wizard_done=false` 时显示），保留独立皮肤。未纳入常规主题矩阵。
- `style.css` / `_shell_legacy.html` 仍保留，供上述独立页/兼容引用。

### 2.1 模板迁移中修掉的结构/功能缺陷

| 问题 | 修复 |
|---|---|
| `settings_personal / network / control / tunnel / settings` 都有 `<div class="card">` 提前闭合（历史问题），导致主题卡、复选框、字段掉出白卡，在深色主题下直接压到背景图上 | 按意图重排闭合：`wrap > card > 全部字段`，`sub-save` 留在 wrap 内；`tunnel` 页补回单次 `<body>/<html>` 闭合、脚本移到 body 末尾；删除个性化页重复 `<hr>` 与空 `.form-grid` |
| 内网服务 / 监控和远控等页直接写在 `.card` 下的 `<label>` 没有样式，字段挤成一行 | settings.css 增加 `.card > label`（纵向 field：13px、text-2、gap 5px），`.card label` 恢复旧版 400 字重；`.card > label.checkbox` 横向 |
| 未写 `type` 属性的 `<input>`（如主机名）套不到表单样式，显示成原生灰框 | components.css 输入选择器加入 `input:not([type])` |
| `_shell.html` 在 `<body>` 开头同步加载 `shell.js`，DOM 尚未解析 → `#btn-apps`/`#app-drawer` 取到 null，**所有用 _shell 的页面抽屉按钮点了没反应** | `_shell.html` 的 script 加 `defer`；index / 设置页本来就在底部加载，不受影响 |
| `plugins.html` 有 `#btn-apps` 却没有抽屉/控制器；`plugins_denied.html` 同上且没图标；`password.html` 没抽屉 | 均改为 `{% include "_shell.html" %}`（password 用 shell 替换自带 `_icons` include） |
| 抽屉只有 CSS 状态，`aria-hidden` 永远 true、键盘还能 Tab 进不可见菜单 | `shell.js` 统一 `syncA11y()`：开 → `aria-hidden=false` + 解除 `inert` + `aria-expanded=true`；关 → 反向；给按钮补 `aria-controls="app-drawer"`；从抽屉内关闭时焦点还给开关按钮 |

---

## 3. 统一左侧抽屉 / 开关

`static/shell.js`（91 行，唯一控制器）：

- **左缘 hover 保留**：`mousemove` 且 `clientX <= 16` 打开；离开 `>340px` 停 220ms 后自动收起；只在 `matchMedia("(hover: hover) and (pointer: fine)")` 为真时启用（触屏不绑 hover）。
- **新增开关按钮**：每个带顶栏的页面左上角 `<button id="btn-apps" class="btn ghost icon-only" aria-label="应用列表">`，点一下开、再点一下关。
- 其他入口/关闭：左缘把手 `#edge-tab`、遮罩 `#drawer-mask`、抽屉内"关闭" `#drawer-close`、`Esc`；子页"返回主页" `#sub-back`；按 `location.pathname` 自动高亮当前应用。
- 无障碍：见 §2.1 末行；CDP 实测开/关状态、焦点恢复均正确。
- 抽屉外观全由 `--drawer-*` token 驱动，深色主题下不再固定浅色；`di-v a` 改成 `--primary-soft-text`（原先沿用默认深蓝在暗抽屉上约 3.1:1）。

---

## 4. 6 套主题迁移（历史记录：其中 fur-full 已按要求删除）

统一结构：`html[data-theme="…"]{ …token 块… }` + `/* chrome */` 装饰块（全部带主题前缀）；深色主题声明 `color-scheme: dark`；不再写旧外壳（`.sub-top/.sub-back/.wrap/.sub-save/.drawer-*/.app-item/.badge` 等）覆盖，也不再写 `!important` 压成浅色的皮肤。旧私有变量（`--np-* / --ps-* / --bc-*` 等）全部移除或改为标准 token。

| 主题 | 中文名 | 模式 | theme.css 行数（旧→新） | 保留的外观 / 修复 |
|---|---|---|---|---|
| office-light | 晨白 | 浅色 | 401 → 311 | 冷白纸面、细边框、蓝色主按钮与原圆角阴影；暗色主题的通用对比度问题，本主题主要修复 ghost/表格等公共缺口 |
| nightpack | 夜行 | 深色 | 216 → 300 | 暖棕照片背景 + 琥珀主色 + 半透明深色卡（.80）；抽屉/顶栏/胶囊 token 化；原"子页浅色补丁"删除后设置、名条、插件统一夜色 |
| poolside | 池畔/深海 | 深色 | 231 → 299 | 深蓝渐变+水面图、青色主色、玻璃卡（.80）；chrome 背景/登录/抽奖等装饰原样保留 |
| bloomcat | 花间 | 浅色 | 223 → 337 | 奶油粉白底+猫爪/花朵装饰、半透明白卡（.72）；玻璃卡在亮图上的小字修正（见下） |
| fur-restrained | 夜绒 | 深色 | 443 → 374 | 午夜蓝丝绒 + 琥珀/金边、毛绒装饰；统一手机/远控等所有页面皮肤，去掉重复设置页补丁 |
| fur-full | 奶油兽人 | 浅色 | 497 → 534 | 奶油暖底 + 珊瑚主色、兽耳/尾巴/贴图等全套 chrome 保留原样 |

逐主题完整记录（token 对照、chrome 清单、对比度取舍）在 `报告/主题迁移/theme-*-migration.md`。报告里还列出了 6 个主题迁移时提出的残留关注点（如 `.pl-update-bar b`、`.di-v a`、默认抽屉 muted 等），这些在收尾轮**已全部处理**：见 §5 修复清单。

### 4.1 对比度修复（收尾轮）

- ghost 按钮在浅色卡片/抽屉内原为"白字 + rgba 黑"：`.panel/.page-wrap/.modal/.card/.wrap/.app-drawer .btn.ghost` 统一改为 `--surface-3` 底 + `--text` 字（含 hover）。
- 默认 `--muted` 压深到 `#5c6c82`；`--drawer-muted` 跟随 `--muted`。默认主题设置页 hint、`%` 单位、抽屉小字全过线。
- bloomcat：`--muted #6b5d75 → #5a4b64`（半透明卡 + 亮图采样原 3.69 → 4.84 最坏样本）；`--drawer-muted` 跟随。
- fur-full：`--muted #80685c → #796055`（亮暖底采样原 4.35 → 4.86）；`--drawer-muted` 跟随。
- 插件页更新提示强调字 `--primary-dark → --primary-soft-text`（原在 primary-soft 上约 3.8）。
- 抽屉信息链接改用 `--primary-soft-text`（主题各自给亮/暗版本）。
- active 主题卡的名称/描述曾因被**底部 sticky 保存条**盖住而被采样成"保存"按钮的蓝/橙底：这些不是配色缺陷，审计工具新增遮挡检测后把它们单列 `occluded`，并另外**滚动到主题卡可见位置复测**（§6.3）全部通过。

---

## 5. 响应式与触屏

- 断点：≤1024（平板/折叠屏展开）、≤900（顶栏压成两行 + 可横滑动作条；全屏叫号改单列）、≤720（**首页普通模式改单列**）、≤640（表单/设置 grid 单列、手机 padding）、≤400（超窄字号）。
- **首页 ≤720px 改单列**：原先 390px 仍按 `1.25fr 1fr` 两栏，叫号区/名单/记录挤到 160px 窄条断行、内容被内部裁剪。现在按 叫号→名单→记录 纵向排列，280–430px 均正常。
- 插件页在 ≤600/320/280 的旧溢出（`.hidden-input` 绝对定位、卡片固定最小宽）由 components/plugins.css 的 `.hidden-input` 与卡片收缩规则修掉。
- 这轮加测（18 页 × 7 档小屏）又发现并修复：
  - `/settings/tunnel` 390/320/280：内联 `style="display:flex"` 的"保存并登录/重新登录/退出 GitHub 登录"一行不换行，卡片被撑到 400px → `@media ≤640` 对 `.wrap .card [style*="display:flex"]` 加 `flex-wrap: wrap`；
  - `/remote` 320/280：全宽大按钮 `.btn.big` 继承 `.btn{white-space:nowrap}`，长文案"打开/关闭电脑屏幕键盘(OSK)"不换行溢出 → `.btn.big{white-space:normal;line-height:1.35}`；
  - `/update` 280：`input[type=file]` 固有宽度超出 → base.css 加 `max-width:100%`；
  - `/cert` 320/280：长按钮文字同样 nowrap → `.cert-page .btn{white-space:normal;overflow-wrap:anywhere;line-height:1.4}`；
  - `/help` ≤430：打印手册的毫米单位表格最小内容宽 463px → 仅屏幕 ≤640 时 `table{display:block;width:100%;overflow-x:auto}`、`td code{white-space:normal;overflow-wrap:anywhere}`、图宽 100%（打印/桌面不受影响）。
- 触屏（`@media (pointer: coarse)`，不影响桌面截图与布局）：`.btn` 最低 44px、`.btn.small` 40px、`.btn.icon-only` 44×44、弹窗/抽屉关闭按钮 ≥40px、抽屉项 ≥48px；左缘把手宽 24px（悬停热区在触屏隐藏）；插件开关 52×32（滑块 24）；主题删除按钮 30×30。

---

## 6. 验证证据

所有验证台在 `本地验证目录/`（脚本可直接复跑，见 §8）。测试站点是仓库 `2.0.0/` + 10 人名单/4 条记录/启用 3 个插件/`wizard_done` 的真实 Flask 服务（127.0.0.1:8311）。

### 6.1 单测

- 最终全量：**Ran 326 tests in 36.3s — OK**（2026-12-19 开机后最终复跑，`report/unittest-final.log`；首跑 48.8s 同样 OK；上一轮 320 + 本轮新增 6 项契约测试）。
- `tests/test_ui_system.py` 共 **21** 项：design tokens 10 核心+语义 token、四件套存在、组件零裸 hex、主题 token 契约、深色 `color-scheme`、大括号配平；21 个迁移页 include `_assets`/无内联 style/有 btn-apps；统一抽屉 targets；shell.js 保留 hover+toggle；旧抽屉 JS/dark hack 已删；**新增**：`_shell.html` defer、有开关按钮的页必须有抽屉和控制器、aria/inert/focus 同步、5 个设置页卡片真正包住全部 `id="set-*"` 字段且 div 配平、首页 720px 单列规则、coarse-pointer 触控规则存在。

### 6.2 桌面截图与全主题矩阵（1440×900，真实浏览器 CDP）

- 最终 `shots/after/`：**main 35 张**（7 主题 × `/`、`/plugins`、`/login`、`/settings/personal`、`/roster`）+ **all 18 张**（默认主题 18 页）+ **resp 60 张**（3 主题 × 2 页 × 10 档宽度），合计 113 个唯一文件。
- **overflow = 0**（`shots/after/_metrics_main.json` / `_metrics_all.json` / `_metrics_resp.json`）。
- `/login` 现在截到的是**真登录页**（此前本机免登录会重定向回首页，旧 main 里的 7 张 login 是首页副本）。`capture.py` / `contrast_audit.py` 在请求 `/login` 时临时把 `data/config.json` 的 `local_auto_login=false`，拍完立即还原；实测标题「登录 · 班级叫号器」、URL `/login`。登录页 7 主题的 after 截图已覆盖旧的假登录图。
- 基线 `shots/before/`（109 张）保留用于对比；基线也有同样的"login 被重定向"历史局限（见 §7）。

### 6.3 WCAG 对比度审计

脚本 `tools/contrast_audit.py`：对每个"含直接文本"的元素取 computed color/font-size/weight（**4.5:1 普通文字，3:1 大字**）；背景按混合法：
实色→按祖先 background-color 合成；全不透明渐变→各 stop 取最差；半透明卡/照片/纹理→截取元素外圈 3px 环的像素中位色；含 `aria-hidden=true` 的隐藏元素不审；**被 sticky 保存条/抽屉/弹窗遮住的元素不拿来当失败**，单列 `occluded`。

| 主题 | 重构前：不达标 / 检查 (7 个可比页面) | 重构后：不达标 / 检查 | 备注 occluded |
|---|---:|---:|---:|
| default | 13 / 366 | **0 / 364** | 16 |
| office-light | 7 / 497 | **0 / 501** | 17 |
| nightpack | 39 / 497 | **0 / 501** | 16 |
| poolside | 41 / 366 | **0 / 364** | 16 |
| bloomcat | 42 / 497 | **0 / 501** | 16 |
| fur-restrained | 16 / 497 | **0 / 501** | 16 |
| fur-full | 77 / 366 | **0 / 364** | 17 |
| **合计** | **235 / 3086** | **0 / 3096** | 114 |

- 页面：`/`、`/plugins`、`/roster`、`/settings/personal`、`/files`、`/admin`、`/update`。
- 含登录页：after 7 主题 × 真实登录页（每主题 7 个文本节点）**0 不达标** → 全 8 页口径 **0 / 3145**。
- **为什么 before 的 login 单独列出**：基线采集时本机免登录未关，`/login` 被重定向到首页，before 的 login 数据其实是首页副本（574 个检查、54 条 bad），不能当登录页基线；所以对比表只比较 7 个"真实可比页面"。after 已修好采集并补测真实登录页 0 条。
- after 的最低通过比值是 bloomcat 首页 4.47:1、4.67:1（`need 4.5/3.0`），其余 ≥4.6；无擦边未达标项。
- 被遮挡项（每主题 16–17 个，其中 `settings/personal` 10–11 个）：`contrast-settings-scrolled.json` —— 7 主题滚到主题卡可见（scrollY=460）后 `/settings/personal` 每主题 42 个文本节点、仅剩 2 个 occluded，**0 不达标**。其余 occluded（各页 1 个）是视口外/边缘把手等非正文。
- **抽屉打开态**：7 主题 ×（`/`、`/plugins`），每主题 265 个文本节点（其中约 155–156 个被抽屉或遮罩挡住 → occluded），可见节点参与计算后 **0 不达标**（`contrast-drawer.json`）。修复前默认主题抽屉有 5 条不达标（`di-k` muted 2.97、老师名称 label 2.97、底部版本 2.97、ghost 保存按钮 1.38），现已修。

**对比度修复前典型问题（基线 `baseline-ux-audit.md`）**：nightpack/poolside 设置·名条文字直接压在插画上最低约 1.0–1.5；nightpack 插件页被固定浅色覆盖而"丢主题"；fur-full 多处白字/灰字；badge.ok 白字 3.30 等。重构后由 token + 组件对与主题 chrome 一起消除。

### 6.4 响应式 / 全设备

- **resp 矩阵**（after，默认/nightpack/office-light × `/`、`/plugins` × 10 档 1920×1080、1366×768、1024×768、834×1112、768×1024、600×900、430×932、390×844、320×700、280×653）：**60/60 张 overflow=false**。基线同矩阵有 12 条 `/plugins` 溢出（320/280 三主题卡片被裁 + 600/430/390 default/office-light 隐形横向滚动）。
- **加测**（`shots/extra-resp/`）：默认主题 × **18 个页面** × 7 档（834×1112、768×1024、600×900、430×932、390×844、320×700、280×653）= **126 张**。
  - 首轮：114 张通过、12 条溢出（tunnel 390/320/280、help 430/390/320/280、remote 320/280、update 280、cert 320/280）→ 修复见 §5。
  - 修复后回测：上述 5 个页面 × 4 档（430/390/320/280）**20/20 overflow=false**。
  - **最终全量复跑（2026-12-19）：`done 126 shots in 293s; overflow pages: 0`** —— `_metrics_resp.json` 126 条（18 页 × 7 档）全部 `over=false`、0 error；日志 `report/extra-resp-run.log`，截图 `shots/extra-resp/`（126 张）。13 个非证书/登录页在窄屏下均为有效页面（`/cert` 为证书页、`/login` 为真实登录页）。
- 手工目检：default 首页 390/280 单列、600/768/834 两栏合理；plugins 390 卡片式正常；tunnel 280 按钮换行；help 390 封面与手册可读；cert 320 按钮换行；update 280 不再横向滚动。

### 6.5 主题观感复核

- main 35 张 after 为 7 主题 × 5 页最终证据；`shots/before/` 对应 35 张可并排比较（注意 before 的 login 是首页副本）。
- 6 个主题各自的迁移记录列出了保留的 bg.jpg / 渐变 / 装饰（猫爪、毛绒、耳朵、栅格、圆角、阴影、玻璃透明度等）与 token 表；各主题 `--primary/--bg/--text/--radius` 等核心外观值保持原值或按对比度最小幅度修正（修正项逐条列在 §4.1 和各报告）。
- 单测 `test_theme_contract` 保证每个主题核心 10 token 仍在自己的 `html[data-theme]` 块内声明。

---

## 7. 已知限制 / 未做事项

- **未发布、未推送**（用户要求）；未重打安装包、未上传 GitHub Release。
- `version.json = 3.0.01`；`channels.json` 三通道、`release-info.json` 的 version/tag/zip_url/zip_asset 已指向 3.0.01 并写入 v3.0.01 发布说明（**当前只是本地元数据，GitHub 上尚未有 v3.0.01 附件**）；README 标题/当前版本改 3.0.01，下载区保留最后已发布的 v2.1.03 链接并加了"尚未发布"提示；`help.html` 与 `docs/教师使用手册.html` 的版本字样已改 3.0.01。**`docs/教师使用说明.pdf` 未重新导出**（如需发布再导）。
- `plugins/*/theme.css` 里仍有各主题自己的装饰性颜色（这是主题的本体，理应保留）；`pages/logs.css` 是独立暗色皮肤，仍用 `--logs-*` 私有色；`help/wizard` 自带样式亦未 token 化（见 §2）。
- 基线 `before` 的 `/login` 截图是首页副本（上述）；基线 `_metrics_main/all` 未单独保留（只有 `_metrics.json` 合并响应式），before 溢出结论来自 `baseline-ux-audit.md` 的逐图记录与 before 截图，不从缺失的 metrics 推断。
- 触屏放大规则（`(pointer: coarse)`）在 headless 桌面鼠标模式下不会触发，只做了静态契约测试与样式审查，未在真机触屏上实测手感；触屏截图/尺寸需真机或启用 touch emulation 复核。
- `wizard.html` 未截图（当前数据 `wizard_done=true`，路由会重定向回首页）；它的结构本轮未改。

---

## 8. 复跑 / 验证台

工作目录：`本地验证目录`；便携 Python：`build/installer_build/payload/python/python.exe`（设置 `PYTHONUTF8=1`）。

```bash
# 1) 全量单测（仓库根 仓库）
python -m unittest discover -s tests -q

# 2) 启动验证台（另开一个终端/后台；数据在 shotroot/data，不会被 sync 覆盖）
python tools/sync_shotroot.py
python tools/serve_shotroot.py 8311

# 3) 截图 + 溢出指标（CQT_BROWSER_ARGS 已由 capture.py 默认设置）
python tools/capture.py --out shots/after --suite main
python tools/capture.py --out shots/after --suite all
python tools/capture.py --out shots/after --suite resp
# 加测全页面小屏（全量 126 张；作废首轮 metrics）
python tools/capture.py --out shots/extra-resp --suite resp --themes "" \
  --pages / /plugins /login /roster /settings/personal /settings/network /settings/control \
          /settings/tunnel /settings /help /files /monitor /remote /admin /update /account /logs /cert \
  --sizes 834x1112 768x1024 600x900 430x932 390x844 320x700 280x653

# 4) 对比度（npm-free，真实 CDP + PIL/NumPy 像素取样）
python tools/contrast_audit.py --out report/contrast-after.json --detail report/contrast-after-detail.json
python tools/contrast_audit.py --out report/contrast-drawer.json --detail report/contrast-drawer-detail.json --open-drawer --pages / /plugins
python tools/contrast_audit.py --out report/contrast-settings-scrolled.json --detail report/contrast-settings-scrolled-detail.json --pages /settings/personal --scroll-y 460
```

- `/login` 抓取：capture/audit 在路径为 `/login` 时临时写 `local_auto_login=false` 并立刻还原（`shotroot/data/config.json`）；如果中途中断请手动把改回 `true`。
- 改模板后必须重启 `serve_shotroot.py`（Jinja 模板缓存），仅改 CSS/JS 会自动生效；改 `version.json` 后也要重启并用 `sync_shotroot.py`（root version.json 需手工 cp 或已随本机同步）。
- 截图后端 `edge_cdp.Browser(headless=True)` 默认参数已带 `--no-sandbox --disable-dev-shm-usage`；长任务每 12 张换浏览器，偶发 `ConnectionResetError` 会自动重试一次。
- 备份：`本地验证目录/backup/templates`、`backup/static`（重构前）；原始 2.1.03 完整 payload 在 `build/installer_build/payload/2.1.03/`（可作对比参照，但非 git）。
- 本机无 `git.exe`（PATH 中没有），未做任何 commit；没有 `git diff` 依据，改动清单以本说明 + 文件系统为准。

---

## 9. 改动文件清单（相对 `仓库/`）

**新增**
- `2.0.0/static/css/{tokens,base,components,layout}.css`
- `2.0.0/static/css/pages/{index,login,files,monitor-remote,update,account,admin,plugins,settings,roster,logs,entry}.css`
- `2.0.0/templates/{_assets,_drawer,_shell}.html`（`_icons.html` 沿用）
- `2.0.0/static/shell.js`（重写为唯一抽屉控制器）
- `tests/test_ui_system.py`（21 项）
- `docs/UI-重构说明.md`（本文件）

**修改（2.0.0）**
- 模板 21 个：见 §2 列表
- `static/css` 之外：`static/app.js`、`static/settings.js`（移除旧抽屉代码；保留其他逻辑）、`static/plugsys.css` / `static/plugsys.js`（删主题 hack）
- 6 个 `plugins/<id>/theme.css`（见 §4）
- `templates/help.html`（仅版本字样 + 手机表格滚动）

**修改（仓库根）**
- `version.json`、`channels.json`、`release-info.json`、`README.md`、`docs/教师使用手册.html`
- `tests/test_ui_system.py`（新增 ShellRuntimeAndLayoutTest 6 项）
（`2.0.0/plugin_system.py` 的 "2.1.03" 是历史注释，有意未动。）

**证据 / 报告（`本地验证目录/`，本次另归档到 `本地验收归档/`）**
- `report/contrast-{before,after,after-detail,drawer,drawer-detail,settings-scrolled,settings-scrolled-detail}.json`、`contrast-*-run.log`、`unittest-final.log`
- `report/baseline-ux-audit.md`、`report/theme-*-migration.md`、`report/theme-tokens-draft.md`
- `shots/before/`、`shots/after/`、`shots/extra-resp/`
- `tools/*.py` 验证脚本

---

## 10. 收尾验证记录（2026-12-19 开机后完成）

1. `shots/extra-resp/` 全量复跑：**`done 126 shots in 293s; overflow pages: 0`**，`_metrics_resp.json` 126 条（18 页 × 7 档）全部 `over=false`、0 error。
2. 全量单测最终复跑：**`Ran 326 tests in 36.330s — OK`**（`report/unittest-final.log`）。
3. `shotroot/data/config.json` 的 `local_auto_login` 已还原为 `true`；临时截图服务器已停止。
4. 证据归档 `本地验收归档/` 已刷新为最终版（含本说明、全部报告/日志、before/after/extra-resp 截图、验证脚本）。
5. **仍按用户要求：未发布、未推送、未重打安装包、未重导教师手册 PDF。** 如用户确认发布，再执行打包/上传流程（见 `installer/make_github_release.py` 与工作区 AGENTS 的发布说明）。

---

## 11. 第二轮用户反馈修复（2026-12-19 下午）

用户在运行副本 `本地运行副本`（http://127.0.0.1:8000/）试用了 V3.0.01 后提出以下问题，均已在 **本地运行副本 + `版本副本` + `仓库` 三份代码中同步修复**。

### 11.1 插件独立页面跟随主题 + 统一抽屉

- 原因一：`coursetable / random-picker / call-stats / webhook-notify` 四个 `templates/page.html` 仍是旧版 `/static/style.css` 与旧顶栏，没有 `#btn-apps` / `_drawer`。
- 原因二：`/x/<id>/` 经 `plugin_system._dispatch_plugin()` 返回的是 **streamed** WSGI 响应，宿主 `theme.apply_to_response` 与 `plugin_system.apply_to_response` 对 `resp.is_streamed` 直接 return，导致插件页从未注入 `data-theme` / `theme.css` / 插件 CSS·JS / `plugsys-boot`。
- 修复：
  - 四个插件模板改 `{% include "_assets.html" %}` + `{% include "_shell.html" %}` + `<header class="topbar topbar-sub">`（`#btn-apps` + `#sub-back` + `.sub-title`，保留原右侧导出/设置入口）；删除旧 `style.css`。四个插件 CSS（coursetable.css / picker.css / stats.css / webhook.css）全部迁移到 tokens（无写死 hex，状态色用 `color-mix`，共用 `.panel-head/.admin-table` 规则限定在 `body.plugin-page` 下）。
  - 四个插件 `main.py` 增加 `render_page(ctx, template, **kw)`：先 `ctx.render(...)`，再顺序调用 `theme.inject(html, theme.get_plugin(theme.active_id()))` 和 `plugin_system.inject_assets(html, logged_in, is_admin, page="x", nonce=ctx.nonce())`（两者幂等），返回 HTML 字符串；各 page 视图改用它。未改后端业务逻辑。
  - `coursetable/core.py` 删除 `PALETTES["fur-full"]`；`build_tools/gen_plugin_trusted.py` 重新生成可信清单（11 个插件；`--check` 通过）。
- 验证：6 主题 × 4 页（/help、/x/coursetable/、/x/random-picker/、/x/call-stats/）冒烟：正确 `data-theme` + `/theme/<id>.css`，点击 `#btn-apps` 后 body 加 `drawer-open`、`aria-expanded=true`、`aria-hidden=false`、16 个 .app-item；`/x/webhook-notify/` 实际 data 未启用（默认 404）；新建临时 data 启用后 test_client 200 且注入完整。插件页 3 页 × 6 档宽度（1440/1024/768/430/390/320）无横向溢出（agent 实测）。
- `tests/test_ui_system.py` 的迁移页清单未加入插件页（插件目录的模板独立渲染）；现有 unittest 覆盖见 §11.5。

### 11.2 `/help` 跟随主题 + 统一抽屉

- `2.0.0/templates/help.html`：删除 676 行中的内联 `<style>`，改为 `_assets.html` + `/static/css/pages/help.css?v=3.0.01`；body 后 `{% include "_shell.html" %}`；移除旧 `.help-top`，新增 `<header class="topbar topbar-sub">`（`#btn-apps`、`#sub-back`、标题“使用说明”、培训提示 `.help-tip`）。封面 `.brand` 改名 `.cover-brand` 避免撞全局品牌样式；帮助中主题清单删去“奶油兽人/6 套→5 套”。
- 新增 `2.0.0/static/css/pages/help.css`（~497 行）：屏幕样式全部改用 `--h-*` → 设计 token；纸面为 `var(--bg) + linear-gradient(var(--card),var(--card))` 不透明叠层，深色主题也是可读实底。边框/警告色用 `color-mix` 从 `--text`/`--warn` 派生。
- 打印：保留 `@page A4`、封面/目录分页、`page-break`、`@media print` 原纸白配色，隐藏 topbar/抽屉；手机 ≤640 表格内部滚动与图宽 100% 保留。
- 验证：6 主题截图均显示主题底色 + 抽屉开关（默认/夜行 390×844 目检通过）；每主题对比度全部通过（见 §11.5）。

### 11.3 主题：删除 fur-full；“Midnight Plush”简介去词

- **删除** `2.0.0/plugins/fur-full/`（plugin.json、theme.css、theme.js）整目录；`plugins/trusted.json` 重生成后不再含 fur-full（11 个插件：5 主题 + 6 功能插件）。
- 保留 `fur-restrained`（夜绒 · Midnight Plush）；description 改为：**“深色玻璃拟态 + 暖琥珀主色 + 毛绒渐变与爪印点缀，长时间投影也耐看。”**（plugin.json、theme.py 示例、plugins/README.md、docs/教师使用手册.html 同步；theme.css 只改顶部注释、不改规则/颜色）。实测 `/api/theme/list` 返回 5 个内置主题，无 fur-full，fur-restrained 简介不含“克制版”。
- 测试：`tests/test_theme.py` 内置列表断言改为精确 5 个，JS 注入改用临时插件 `js-theme`，新增 `test_select_removed_theme_is_400` / `test_removed_theme_assets_are_404`；`tests/test_ui_system.py` THEMES 去掉 fur-full。
- 文档：plugins/README.md、COURSETABLE.md、docs/教师使用手册.html、docs/UI-重构说明.md（上方已注历史记录）、channels.json/release-info.json 的 3.0.01 notes（6 套→5 套并注明已移除）已同步；`docs/manual-img/07-theme.png` 与教师手册 PDF 是旧二进制（未重截/重导，待发布时处理）。

### 11.4 主页两处 UI

- **叫号记录刷新按钮右对齐**：`index.html` 把 `#btn-refresh-calls` 与 `#btn-clear-calls` 包进 `<div class="records-actions">`（位于 h2 之后）；`index.css` 新增 `.records-actions{display:flex;align-items:center;justify-content:flex-end;flex-wrap:wrap;gap:8px;margin-left:auto;min-width:0;max-width:100%}`。实测 1440/768/390/280：动作组右缘 == 面板内容右缘（1440: both 1310；768: 723；390: 351；280: 241），刷新在左、清空记录在右、同高 29px、间距 8px；280 时换到第二行仍整体靠右；学生名单搜索框不受影响。id/监听未变。
- **小键盘清除键 C → Clean**：`<button data-k="clear" class="fn">C</button>` 改文案为 `Clean`（`data-k`、`class`、键盘 Esc/c 行为不变）；新增 `.numpad button.fn[data-k="clear"]{font-size:17px;letter-spacing:-.2px;line-height:1.1;white-space:nowrap}`（全屏 20px / 矮屏 17px / ≤400px 16px）。实测 6 主题 1440 截图完整显示；4 个宽度 `scrollWidth==clientWidth`（1440: 95/95 普通；280: 65/65；无溢出）。
- 6 主题首页截图（astro `shots/round2/`）已复核：见 `_contact_home.png`。

### 11.5 第二轮验证（针对本轮改动）

- **unittest：`Ran 328 tests in 35.310s — OK`**（326 → 新增 2 个移除主题负向测试；`report/unittest-round2-final.log`）。
- **可信哈希**：`build_tools/gen_plugin_trusted.py --check` → 11 个插件最新（各本地代码副本同源）。
- **对比度**（6 主题 × 12 页 = `/`、`/plugins`、`/roster`、`/settings/personal`、`/login`、`/files`、`/admin`、`/update`、`/help`、`/x/coursetable/`、`/x/random-picker/`、`/x/call-stats/`；1440×900）：**0 不达标 / 6345 checked / occluded 122** → `report/round2-contrast.json`。首轮本轮发现的 3 条（default /help `.help-tip` 4.47、office-light coursetable `.hint b` 4.47、bloomcat coursetable 主色块白字 3.68）已修：help-tip 改用 `--topbar-text`；`.`plugin-page .hint b` 用 `--text-2`；coursetable `current_palette()` 新增 `accent_fg`，按 accent 相对亮度在 `#ffffff/#111827` 中选对比更高者（普通 `PALETTE_KEYS` 不变），模板色块使用 `palette.accent_fg`。复测 `round2-contrast` 6 主题全部 `0 below threshold`。
- **截图/响应式**：`shots/round2/` 12 张（6 主题 × 首页/help，1440×900）+ `shots/round2-plugins/` 18 张（6 主题 × 3 个插件页，1440×900），均无 overflow；`shots/round2-resp/` 70 张（default+nightpack × 首页/help/3 插件页 × 7 档 834→280）**overflow=0**（`shots/round2-resp/_metrics_resp.json`，`report/round2-resp-capture.log`）。
- **抽屉/主题链路冒烟**：`report/round2-smoke.json` —— 6 主题 × 4 新页（24 组合）：非默认主题 `data-theme` 与 `/theme/<id>.css` 存在，点击 `#btn-apps` 后 `drawer-open|true|false`，抽屉 x=0、16 个应用项；默认主题无 theme link 属预期。
- 运行中的 backup 副本已用修复后代码重启：8000/9443/9444 在听，`/api/theme/list` 5 套主题，首页/help/3 插件页均返回新 HTML（drawer/theme/help.css/Clean 标记齐全）。

### 11.6 HTTPS 9443 “响应时间过长”诊断结论（研究，未改安全行为）

- **服务端没有超时**：Python 探针 TLS1.2/1.3 全通，30 次串行 + 12 并发全部 200；`curl -k https://127.0.0.1:9443/` 0.026s 200；应用日志 11:35:22 自检“安全服务 ok”，之后无 TLS/secure 错误。证书 CN=本机主机名，SAN 含 127.0.0.1、localhost、LAN IP 等，链完整，未要求客户端证书。当前 WinHTTP direct、系统代理关闭、无代理环境变量、无代理扩展、无 HSTS。
- **真实 Chrome 159 隔离 profile 实测**：`https://127.0.0.1:9443/` → `net::ERR_CERT_AUTHORITY_INVALID`（“您的连接不是私密连接”，因为签发根是应用自建根 `data/ca.crt` 未被信任；**不是超时**）；`http://127.0.0.1:9443/`（明文 HTTP 打到 TLS 端口）→ `net::ERR_CONNECTION_RESET` /“无法访问此网站 / 连接已重置”。
- **用户默认 Chrome profile 的只读记录**：11:47:50 的导航是 **`http://127.0.0.1:9443/`（漏了 s）**；site_engagement 也只新增 `http://127.0.0.1:9443,*`（11:47:53），无成功 https:9443 标签；omnibox 里同时出现过 https/http/无协议多种输入和 Google 搜索候选。结论：实际原因高度为 **协议漏写成 http**（或在地址栏把输入交给了搜索/候选）——**服务端并不慢**。用户所说“响应时间过长”未能逐字复现，但实际可复现错误为上述两个。
- **旁路发现并已随重启修复的证书缺陷**：向导 /api/wizard/step 改名 `mdns_hostname=新主机名` 后没有调用 `refresh_cert_if_needed()`，接续 hostname/finish 也因名字已相同 / need_mdns=False 跳过，旧证书 SAN 不含 新主机名。**本次正常重启时 `ensure_ssl_context()` 已自动补签**：日志 `12:47:03 [HTTPS] 证书已更新（含当前 IP），https 重启后生效`；新 `data/ssl.crt`/线上证书 SAN DNS 含 `本机主机名, 本机主机名.local, 新主机名, 新主机名.local, localhost`，IP `127.0.0.1, 局域网地址`。建议以后修向导代码（`app.py` 2087–2091 / 2248–2255 调 refresh_cert_if_needed 并处理重启），本轮未改。
- **另一个只读发现**：`security.set_https_available()` 从未被 `app.py` 调用，导致 `_cc_force_https_pages`/`require_secure` 实际未启用；属既有安全加固接线问题，**本轮未改**（启用会影响远程 HTTP 入口，需先修证书链路并单独验证）。
- **给用户的操作建议**：本机日常直接用已验证正常的 `http://127.0.0.1:8000/`；要访问 HTTPS 请完整粘贴 `https://127.0.0.1:9443/`（不要省略 `https://`）；首次看到证书警告是自签根不受信任，可“高级→继续前往”临时进入，或在“当前用户→受信任的根证书颁发机构”安装 `data/ca.crt` 后彻底重启 Chrome；`https://新主机名.local:9443/` 现已由重启后的新证书覆盖，但仍需信任 `ca.crt`。诊断原始截图/脚本在 `本地验证目录/https-diag/`、`https_probe.py` 等。

---

## 12. 第三轮：新增两套主题（2026-12-19 傍晚）

用户要求再尝试两套主题：浅色一套配红色系、深色一套配粉色系。已完成并同步到 本地运行副本、`版本副本`、`仓库`。**内置主题现为 7 套**：office-light、fur-restrained、poolside、nightpack、bloomcat、cinnabar、midnight-rose（+ 原生默认）。

### 12.1 朱砂 · Cinnabar（`cinnabar`，order 33，浅色 + 红色系）

- 文件：`2.0.0/plugins/cinnabar/{plugin.json,theme.css}`（theme.css 539 行，92 个 token 覆盖 + 74 条 chrome；纯 CSS、无外链/脚本）。
- 简介：暖白宣纸底、朱砂红主色与金线深朱顶栏：像一册摊开的笺纸，明亮庄重，课堂投影清晰不刺眼。
- 核心配色：`--bg #fbf3e9`、`--card #fffaf4`（不透明笺纸白）、`--text #2b1c16`、`--primary #b02a1b`、`--primary-dark #8a1c10`、`--primary-soft #fdece5`、`--primary-soft-text #9b2013`、`--accent-bright #e07a36`；`--danger #7c1f35` 深酒红与主色区分；success/warn 暖调重配；radius 12。
- Chrome：宣纸底纹（极淡网格颗粒 + 顶部朱砂/柿橙柔光）、深朱砂渐变顶栏 + 金线 + 品牌前「朱」字小印章、面板暖影/书签头/标题朱点、朱砂渐变主按钮、横幅朱砂条与闪动、登录卡朱砂顶边/淡水印、键帽压痕、名单选中红条、抽屉/滚动条/入口页/旧向导轻兼容、reduced-motion。
- `preview`：bg `#fbf3e9` / panel `#fffaf4` / accent `#b02a1b` / text `#2b1c16`。

### 12.2 夜玫 · Midnight Rose（`midnight-rose`，order 34，深色 + 黑底 + 粉色系）

- 文件：`2.0.0/plugins/midnight-rose/{plugin.json,theme.css}`（theme.css 460 行，93 个 token 覆盖；4 个自包含 data:image/svg+xml 四瓣小花装饰；纯 CSS、无外链/脚本）。
- 简介：近黑丝绒底 + 玫瑰粉主色 + 细碎微光花瓣：暗场里醒目但不刺眼，夜间投影也从容。
- 核心配色：`--bg #0b0710`（近黑微紫）、`--card rgba(26,16,27,.88)`（合成 #180f1a）、`--text #fdeef6`、`--primary #f472b6`、`--primary-dark #e2579c`、`--on-primary #24091a`、`--text-2 #e8cbdb`、`--muted #c4a3b4`、`--placeholder #ab8ba1`、`--link #ff9cc9`；danger/success/warn 全重配暗底亮字（danger #ff6b81、success #34d399/#7eecc0、warn #fbbf24/#fcd970）；radius 18；`color-scheme: dark`。
- Chrome：三团粉/微紫径向柔光 + 四层星点、黑玻璃顶栏 + 粉细线 + `.brand::before` 四瓣玫瑰标、面板/卡片顶部粉白内高光 + blur、登录卡玫瑰胸针、粉渐变主按钮/登录按钮、横幅粉玻璃小花 flash、深黑粉边数字屏/丝绒键帽、名单记录瓦片 + 选中粉渐变 + hover 小花、抽屉近黑丝绒左粉条、主题卡渐变选中环、reduced-motion。
- `preview`：bg `#0b0710` / panel `#180f1a` / accent `#f472b6` / text `#fdeef6`。

### 12.3 配套集成

- `2.0.0/plugins/coursetable/core.py` 的 `PALETTES` 新增：
  - `cinnabar`: bg `#fffaf4`, fg `#2b1c16`, muted `#6a5243`, accent `#b02a1b`, line `#ecdccc`, row `#faf2e7`, glow `#fdece5`
  - `midnight-rose`: bg `#160e18`, fg `#fdeef6`, muted `#c4a3b4`, accent `#f472b6`, line `#3a2234`, row `#211422`, glow `#4a2038`
  （`_accent_text` 自动为 cinnabar 主色选白字、为 midnight-rose 主色选深墨字。）
- `plugins/trusted.json` 重新生成：**13 个插件**（7 主题 + 6 功能插件），`--check` 通过。
- `tests/test_theme.py` 内置列表断言改为 7 个（按 order），新增主题跟随列表；`tests/test_ui_system.py` THEMES 加 `cinnabar`/`midnight-rose`，深色 color-scheme 测试加入 midnight-rose。**unittest：Ran 328 tests in 36.618s — OK**（`report/unittest-round3-themes.log`）。
- 文档：`plugins/README.md` 主题表加两行、`2.0.0/templates/help.html` 与 `docs/教师使用手册.html` 主题清单“7 套…朱砂、夜玫”、`2.0.0/COURSETABLE.md` 配色表加两行、`channels.json`/`release-info.json` 的 3.0.01 notes 更新为 7 套并注明新增；均同步到三份代码。
- 旧 `docs/manual-img/07-theme.png` 与教师手册 PDF 仍是旧截图（未重截/重导）；旧向导 wizard 独立皮肤未包含在主题审计范围内（cinnabar 仅做与原主题同范围的轻兼容）。

### 12.4 新主题验证

- **对比度**（真实截图 WCAG AA；两主题 × 12 页 = `/`、`/plugins`、`/roster`、`/settings/personal`、`/login`、`/files`、`/admin`、`/update`、`/help`、`/x/coursetable/`、`/x/random-picker/`、`/x/call-stats/`；1440×900）：
  - cinnabar：**0 不达标 / 995 checked / occluded 20**
  - midnight-rose：**0 不达标 / 1132 checked / occluded 20**
  - 报告：`report/round3-contrast.json` + `-detail.json` / `round3-contrast-run.log`。
  - 静态自查（agent）：cinnabar 59 组对比全部通过（最差 5.26）、midnight-rose 84 组全过（最差 5.18）。
- **截图**（1440×900）：`shots/round3/` —— 两主题 × 全部 21 页 = **42 张，overflow=0**（含 login、help、3 个插件独立页、settings 全 5 页）。另生成 `_contact_cinnabar.png` / `_contact_midnight-rose.png` 总览。
- **响应式**：`shots/round3-resp/` —— 两主题 ×（首页、plugins、help、coursetable）× 10 档宽度（1920×1080 → 280×653）= **80 张，overflow=0，0 error**（`_metrics_resp.json` 80 条；`report/round3-resp-capture.log`）。首页在 280/390 等单列正常、Clean 键完整显示。
- Chrome 目检：cinnabar 首页朱砂红顶栏 + 印章/朱点/纸纹/书签头、白卡不透明、Clean 仍是酒红 danger 色与主色可区分；midnight-rose 首页黑底 + 玫瑰粉顶栏/主按钮/键位高亮/选中条，正文粉白清晰；登录页、help、插件页、设置页与暗/亮色卡片均统一。
- 新主题已存在于 shotroot `/api/theme/list`（7 套），`cinnabar`、`midnight-rose` 排序在最后。用户运行实例在最后同步完成后重启生效（见 AGENTS/进度）。
