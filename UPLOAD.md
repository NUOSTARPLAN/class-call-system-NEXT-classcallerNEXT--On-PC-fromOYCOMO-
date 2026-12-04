# 上传到 GitHub 之前

这个目录已经是「可以直接 `git init` 推上去」的状态：
已剔除本地数据、缓存、日志、密钥；安装器构建源码补齐在 `build_tools/installer/`。

## 一、怎么推

```bash
cd <这个目录>
git init -b main
git add -A
git commit -m "班级叫号器 2.0.37：插件系统 / 主题 / 课程表插件 / 安装器 / 教师手册"
git remote add origin https://github.com/<你的账号>/<仓库名>.git
git push -u origin main
```

仓库建议设为 **Public**（GPL-3.0-or-later 要求分发时提供源码）。

## 二、推之前请自己再确认三件事

1. **`portal/worker/.dev.vars` 已换成 `.dev.vars.example`**（占位符），真密码没有进包。
   如果你真的要部署那个 Cloudflare Worker，请 `npx wrangler secret put MASTER_PWD` 设置自己的密码。
2. `data/`（名单、账号库、日志、备份）**没有**在这个目录里，也不该上传。
3. `screenshots/` 与 `docs/manual-img/` 里是演示数据（软件自带示例/我造的假数据），
   如果里面有真实班级名单，请在推之前替换掉。

## 三、这个目录里有什么（相对 `.001` 的差异）

| 处理 | 说明 |
|---|---|
| 排除 `.git/` | 全新的提交历史 |
| 排除 `data/` | 运行数据：账号库、名单、日志、备份 |
| 排除 `__pycache__/`、`*.pyc`、`*.log`、`debug.log` | 缓存与日志 |
| 排除 `tests/theme-import-*` | 上游测试遗留的临时目录 |
| `.dev.vars` → `.dev.vars.example` | 避免把密码提交到公开仓库 |
| 新增 `.gitignore` 条目 | `.dev.vars`、`*.pfx`、`.tmp/`、`python/`、`.output*/` 等；并放行 `2.0.0/plugins/catalog/*.zip` |
| 新增 `build_tools/installer/` | 安装器/卸载器的 C# 源码与打包脚本（原来只在本地 `.tmp` 里） |

## 四、推上去之后建议做的

1. 在 GitHub 仓库设置里填 About、Topics（`flask` `classroom` `windows` `plugins`）
2. 打个 tag：`git tag v2.0.37 && git push --tags`，Release 里附上
   `.001._pack/班级叫号器.como_安装包_v2.0.37.exe`（102 MB，超过 GitHub 100 MB 单文件限制，改用 Release 附件或压缩分卷）
3. 打开 Actions（`.github/workflows/ci.yml` 会在 push 后跑 267 例测试）
4. 想把安装包也纳入 CI：把 `build_tools/installer/` 里的脚本接进 CI 的 `package` job（那里现在是占位）
