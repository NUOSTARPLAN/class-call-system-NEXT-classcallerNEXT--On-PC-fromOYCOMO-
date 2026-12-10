# 班级叫号器 · NEXT（v2.1.01）

> **接替维护说明**：上游 [github-xiaoli/class-call-system](https://github.com/github-xiaoli/class-call-system)
> 已于 2026-12-04 归档并停止维护（最后版本 v3.1.0）。本仓库接替它的后续维护：
> 基于 v3.1.0 的代码继续开发，插件系统 / 主题 / 课程表插件 / 安装器 / 教师手册等均在本分支内演进。
> 上游历史版本仍可浏览与下载，欢迎一起用、一起改。

局域网班级叫号系统：网页叫号 + TTS 语音播报 + mDNS 局域网访问 + 远程监控对讲 + 远程控制 + 文件传输。

## 下载与安装

- **安装版（推荐）**：[本仓库 Releases](https://github.com/NUOSTARPLAN/class-call-system-NEXT-classcallerNEXT--On-PC-fromOYCOMO-/releases)
  里下载 `班级叫号器.como_安装包_v2.1.01.exe`（约 102 MB），双击运行。安装向导 5 步：
  欢迎 → 许可协议（GNU GPL v3 中文全文）→ 安装位置（默认 `C:\Program Files\班级叫号器`）→ 安装 → 完成。
  装完桌面和开始菜单都有快捷方式，之后可在「控制面板 → 卸载程序」里卸载（卸载时可选保留 `data` 数据）。
- **教师图文手册**：仓库内 [`docs/使用说明-教师版.pdf`](docs/使用说明-教师版.pdf)
  （16 页 A4）/ [`docs/教师使用手册.html`](docs/教师使用手册.html)，程序内也有 `/help` 页面。


- **⚠️ 手机/平板连不上？先看这份**：[`docs/环境与设备限制.md`](docs/环境与设备限制.md)
  —— 把「改程序解决不了的问题」全部写清楚了：安卓/鸿蒙不解析 `.local`、iPhone 白屏（自签证书 /
  第三方浏览器 / 完全信任设置）、校园 AP 屏蔽多播、DHCP 换 IP、防火墙按网络类型生效，等等。

安装包自带 Python 3.13 运行环境，目标机不需要另外装 Python。安装包支持往同一目录重复安装
（升级），`data/` 里的名单、叫号记录、配对密码会原样保留。

## 目录结构（OTA 友好）

- `version.json`：当前版本号与启动信息；OTA 更新时替换新版本目录并更新 version。
- `<版本号>/`：该版本的代码（不含程序数据）。当前版本：`2.0.0/`（版本号见 `version.json`：`2.1.01`）。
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

