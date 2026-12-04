# 安装器构建（不需要 NSIS / PyInstaller / 7-Zip）

安装包是「C# 启动器 + 内嵌 zip 载荷」，用 Windows 自带的 .NET Framework 4.x `csc.exe` 编译：

- `Setup.cs` —— 五步向导安装器（`requireAdministrator`），内嵌 `payload.zip` 与 `uninstall.exe`
- `Uninstall.cs` —— 卸载器，由安装器写入安装目录，并注册到「控制面板 → 卸载程序」
- `admin.manifest` / `user.manifest` —— 前者正式包（提权）、后者 `/TEST` 测试包（不提权）
- `compile.sh` —— 调 `csc.exe` 编译上面两个 exe
- `build_exe_step1.py` —— 组装便携 Python 运行时（`python/`）
- `build_exe_step2.py` —— 暂存程序文件；版本目录名取自 `version.json`（如 `2.0.37/`）
- `build_exe_step3.py` —— 打 `payload.zip`

## 构建步骤

```bash
# 0) 准备（只需一次）
export CC_PY_BASE="C:/Python312"            # 基础解释器目录（含 python.exe / Lib / DLLs）
export CC_VENV_SITE="$CC_PY_BASE/Lib/site-packages"   # 或者某个装好依赖的 venv

# 1) 便携运行时 → build/installer_build/payload/python
python build_tools/installer/build_exe_step1.py

# 2) 暂存程序文件 → build/installer_build/payload/<version>/
python build_tools/installer/build_exe_step2.py

# 3) 打载荷
SKIP_CSC=1 python build_tools/installer/build_exe_step3.py

# 4) 编译 exe（csc 在 bash 下更稳）
bash build_tools/installer/compile.sh
```

产物在 `build/installer_build/out/`：

| 文件 | 说明 |
|---|---|
| `Setup.exe` | 正式安装包（提权，装到 `C:\Program Files\班级叫号器`） |
| `Setup-test.exe` | 测试包（`asInvoker`，配 `/TEST` 装到用户目录） |
| `uninstall.exe` | 卸载器（已内嵌进 Setup.exe） |

## 常用开关

```
Setup.exe                     向导安装
Setup.exe /S                  静默安装（默认目录、建桌面快捷方式、不启动）
Setup.exe /S /D=D:\目录        指定目录静默安装
Setup.exe /X=D:\目录           只解压，不写快捷方式/注册表
Setup-test.exe /TEST /S /D=…  免提权测试安装（装到 %LOCALAPPDATA%\Programs）
```

构建产物目录 `build/installer_build/` 已在 `.gitignore` 里，不会误提交。

## 权限模型（安装时由 `2.0.0/acl.py` 落实）

| 路径 | 权限 |
|---|---|
| `data\` | `Users:(OI)(CI)M`（名单/日志/上传/插件数据/更新包都要写） |
| 安装根目录 | `Users:M` 仅此层（OTA 要新建版本目录、改 `version.json`） |
| `python\`、`<版本号>\` | 只读（`Users:(OI)(CI)RX`），防止替换程序等管理员启动而提权 |
| `version.json` | `Users:M`（OTA 换版本要写） |