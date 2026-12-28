# 班级叫号器 · NEXT（v3.0.06）

> **接替维护说明**：上游 [github-xiaoli/class-call-system](https://github.com/github-xiaoli/class-call-system)
> 已于 2026-12-04 归档并停止维护（最后版本 v3.1.0）。本仓库接替它的后续维护：
> 基于 v3.1.0 的代码继续开发，插件系统 / 主题 / 课程表插件 / 安装器 / 教师手册等均在本分支内演进。
> 上游历史版本仍可浏览与下载，欢迎一起用、一起改。

局域网班级叫号系统：网页叫号 + TTS 语音播报 + mDNS 局域网访问 + 远程监控对讲 + 远程控制 + 文件传输。

## 下载与安装

- **安装版（推荐）**：[Releases · v3.0.06](https://github.com/NUOSTARPLAN/class-call-system-NEXT-classcallerNEXT--On-PC-fromOYCOMO-/releases/tag/v3.0.06)
  里下载 `ClassCaller-Como-Setup-v3.0.06.exe`（约 100 MB；这是 GitHub 附件上的英文文件名，
  下载到手里显示的中文名是「班级叫号器.como_安装包_v3.0.06.exe」），双击运行。安装向导 5 步：
  欢迎 → 许可协议（GNU GPL v3 中文全文）→ 安装位置（默认 `C:\Program Files\班级叫号器`）→ 安装 → 完成。
  装完桌面和开始菜单都有快捷方式，之后可在「控制面板 → 卸载程序」里卸载（卸载时可选保留 `data` 数据）。
- **校验安装包**：以 Release 附件里的 `0-SHA256.txt` 为准
  （PowerShell：`Get-FileHash .\ClassCaller-Como-Setup-v3.0.06.exe -Algorithm SHA256`，结果应与它一致）。
- 【正式版】3.0.06（接替 3.0.05：课程表桌面浮窗修复）
  - 修复安装版点「打开悬浮窗」没反应：完整安装包自带 Tk 运行时（tkinter/Tcl/Tk）；源码目录另带 2.0.0/coursetable_tk/ 随 OTA 下发，v3.0.03/v3.0.04/v3.0.05 升级后也能打开浮窗
  - 启动握手：等浮窗画出第一帧才提示成功；缺组件/初始化失败/进程提前退出会给出明确中文原因并写入 data/plugin_data/coursetable/window.log
  - 置顶：首帧后及每次刷新时重申置顶；重复点击会唤醒已有浮窗并置于最前；单实例互斥 + 固定会合文件，主程序重启后也能找到旧窗口
  - 开机自启保留完整参数（课程表/设置/偏好/状态/主题）；支持多显示器负坐标与工作区四角定位；浮窗跟随主程序主题
  - 课程表插件升级到 1.3.0；新增 22 项浮窗回归测试，全套 458 项通过（跳过 2 项），13 个插件可信校验通过
  - 兼容：更新仓库与 Release 地址不变，继续读取 releases/latest/download/channels.json；v3.0.03 及以上可自动检测升级；v3.0.01/v3.0.02 需手动安装包或手动 OTA 一次
  - 详细说明见 [`docs/v3.0.06-课程表悬浮窗修复说明.md`](docs/v3.0.06-课程表悬浮窗修复说明.md)。
  **Compat:** v3.0.03/v3.0.04/v3.0.05 auto-update to v3.0.06; v3.0.01/v3.0.02 need manual installer/OTA once; OTA includes vendored Tk runtime so the floating timetable window works after upgrade.
- **教师图文手册**：仓库内 [`docs/使用说明-教师版.pdf`](docs/使用说明-教师版.pdf)
  （19 页 A4）/ [`docs/教师使用手册.html`](docs/教师使用手册.html)，程序内也有 `/help` 页面。


- **⚠️ 手机/平板连不上？先看这份**：[`docs/环境与设备限制.md`](docs/环境与设备限制.md)
  —— 把「改程序解决不了的问题」全部写清楚了：安卓/鸿蒙不解析 `.local`、iPhone 白屏（自签证书 /
  第三方浏览器 / 完全信任设置）、校园 AP 屏蔽多播、DHCP 换 IP、防火墙按网络类型生效，等等。

安装包自带 Python 3.12 运行环境（含 Tk 图形组件），目标机不需要另外装 Python。安装包支持往同一目录重复安装
（升级），`data/` 里的名单、叫号记录、配对密码会原样保留。

## 目录结构（OTA 友好）

- `version.json`：当前版本号与启动信息；OTA 更新时替换新版本目录并更新 version。
- `<版本号>/`：该版本的代码（不含程序数据）。当前版本：`2.0.0/`（版本号见 `version.json`：`3.0.06`）。
- `data/`：程序数据（配置、名条、密码、证书、上传文件等），**OTA 更新时保留不删除**。
- `start.bat`：启动器，读取 `version.json` 选择版本目录启动。
- `启动-隐藏窗口.vbs`：隐藏窗口启动（用于开机自启，不弹黑窗）。
- `build_tools/prepare_portable.ps1`：准备便携版 Python 运行环境。

## 运行

双击 `start.bat`（或 `启动-隐藏窗口.vbs`）。本机访问 `http://127.0.0.1:8000`。

排障入口（2.0.30 起）：

- `/plain`：不含脚本的极简页，能打开就说明网络与服务正常（白屏时先用它）
- `/api/health`：纯 JSON，返回你连到的服务器 IP、协议、客户端 IP、UA
- `/cert`：手机装证书引导页（iOS 白屏就靠它），另有 `/cert.mobileconfig`、`/cert.crt`
- `/logs`：实时运行日志，可一键导出 txt（稳定版主页不显示入口，直接输网址可进）

## 插件热重载

- **改插件代码不用重启程序**（2.1.02 起，2.1.03 修复）：每个插件的路由挂在它自己的「虚拟路由表」（内部 Flask 子应用）上，
  宿主 url_map 里只留一条 `/x/<插件id>/…` 的兜底规则——重载时把旧模块和旧路由整体摘掉再重新
  `register()`，新页面立刻生效。
- **自动监听**：后台线程每 2 秒比对插件目录的 mtime + 大小，改 `main.py` 约 2 秒内自动重载；
  管理页顶部的「♻ 自动热重载」可以关掉它，卡片上的「♻ 热重载」和「🔄 刷新」始终能手动触发。
- **装/升级插件包也是热重载**：安装或覆盖升级后直接换掉内存里的旧版本，不再提示「需重启」；
  重载是「先建后拆」：新代码注册成功才换路由表，**保存到一半或语法写错时旧版本继续服务**，插件不会被禁用；
  错误写进 `data/plugin_data/<id>/plugin.log`，把文件改对再保存一次就会自动重试。
- 只改 `templates/`、`static/` 连重载都不需要，刷新浏览器即可（样式或脚本没变就强刷一次）。
  写插件的细节见 [`PLUGIN-API.md`](PLUGIN-API.md)（1.3 节「加载与调试」）、装插件见 [`PLUGINS.md`](PLUGINS.md)。

## 课程表插件新功能

- **多档案**（1.2.0 新增）：默认课程表仍是 `data/schedule.json`，可以另外新建多份档案（存到 `data/schedules/<名字>.json`）
  并在课程表页面一键切换；插件设置里的「课程表档案」决定主页卡片和悬浮窗用哪一份（留空 = 默认）。
- **节假日与调休**：按日期标记「国庆节（放假）」或「国庆调休（按周四上课）」这类安排，今日列表、
  本节状态、下一节提示都会跟着变（对应 `schedule.json` 里的 `exceptions`）。
- **自定义配色**：除「跟随主程序 / 浅色 / 深色」外可选「自定义」，单独调 7 个颜色
  （背景、文字、次要文字、主色、分隔线、卡片底、光晕）；主页卡片照旧显示「本节剩余 / 课间倒计时」。
- 插件页 `/x/coursetable/` 看今天的课表，一键打开桌面悬浮窗（农历节气、进度条、置顶可拖动、紧凑模式、
  滚轮调透明度、开机自启），界面细节见 [`2.0.0/COURSETABLE.md`](2.0.0/COURSETABLE.md)。

## 许可证

本项目以 **MIT 许可证** 发布（`Copyright (C) 2026 github-xiaoli · 本仓库由 github-NUOSTARPLAN 接替维护`），
可自由使用、修改、再分发、商用，只需保留版权与许可声明。

- 许可证全文见 [`LICENSE`](LICENSE)；SPDX 标识：`MIT`。
- 版权、授权依据与第三方组件说明见 [`NOTICE`](NOTICE)。
- **历史沿革**：本仓库基于上游 `github-xiaoli/class-call-system` 在 2026-12-04 及以前
  以 `GPL-3.0-or-later` 发布的代码；著作权人已出具书面授权（签署件见
  [`著作权许可授权声明.pdf`](著作权许可授权声明.pdf)，文字版副本见
  [`docs/著作权许可授权声明-打印版.txt`](docs/著作权许可授权声明-打印版.txt)），
  本仓库据此按 MIT 再许可。已按 GPL 取得历史版本副本的人，其权利不受影响；
  历史许可原文保留在 [`LICENSE-GPL-3.0-or-later.txt`](LICENSE-GPL-3.0-or-later.txt)。

> 安装包里的 Python 运行时与第三方库仍按各自许可证分发，详见 `NOTICE`。
